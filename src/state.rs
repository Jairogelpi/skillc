//! Persistencia local versionada en `.skillc/` con bloqueo de escritor único, control de
//! revisiones, recuperación de bloqueos abandonados, escritura atómica y saneamiento de caché
//! al restaurar (C4.01-R1 E–F).

use std::collections::BTreeMap;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

use crate::manifest::{ExecutionMode, ExecutionStatus, PlanBinding, RuntimePolicy, SkillManifest};
use crate::optimizer::UnitStrategy;
use crate::registry::{EffectEnforcement, ExecutorId, UnitId};
use crate::reuse::{ExactCacheStore, RestoreReport};

/// Versión actual del esquema persistido en `.skillc/`.
pub const STATE_SCHEMA_VERSION: u32 = 1;

/// Tiempo por defecto (segundos) tras el cual un `.lock` abandonado puede considerarse obsoleto.
pub const DEFAULT_STALE_LOCK_TIMEOUT_SECS: u64 = 300;

fn now_epoch_secs() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn parse_lock_created_at(content: &str) -> Option<u64> {
    for line in content.lines() {
        if let Some(rest) = line.strip_prefix("created_at=") {
            if let Ok(ts) = rest.trim().parse::<u64>() {
                return Some(ts);
            }
        }
    }
    None
}

/// Bloqueo cooperativo de escritor único sobre `<state_dir>/.lock` (`create_new`).
#[derive(Debug)]
pub struct StateLock {
    lock_path: PathBuf,
}

impl StateLock {
    /// Adquiere el bloqueo exclusivo de escritura en `state_dir` sin recuperación automática de
    /// bloqueos obsoletos.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si otro proceso mantiene el bloqueo activo.
    pub fn acquire(state_dir: &Path) -> Result<Self, StateError> {
        Self::acquire_with_stale_timeout(state_dir, None)
    }

    /// Adquiere el bloqueo exclusivo de escritura en `state_dir`. Si `stale_timeout_secs` es
    /// `Some(secs)` y existe un `.lock` cuya marca `created_at` tiene antigüedad `>= secs`,
    /// recupera el bloqueo abandonado de forma segura y reintenta `create_new(true)`.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si el bloqueo sigue activo o [`StateError::Io`] en fallo de disco.
    pub fn acquire_with_stale_timeout(
        state_dir: &Path,
        stale_timeout_secs: Option<u64>,
    ) -> Result<Self, StateError> {
        fs::create_dir_all(state_dir).map_err(|e| StateError::Io(e.to_string()))?;
        let lock_path = state_dir.join(".lock");

        match Self::try_create(&lock_path) {
            Ok(lock) => Ok(lock),
            Err(StateError::Locked(_)) => {
                if let Some(timeout) = stale_timeout_secs {
                    if let Ok(content) = fs::read_to_string(&lock_path) {
                        if let Some(created_at) = parse_lock_created_at(&content) {
                            let now = now_epoch_secs();
                            if now >= created_at && now - created_at >= timeout {
                                let _ = fs::remove_file(&lock_path);
                                return Self::try_create(&lock_path);
                            }
                        }
                    }
                }
                Err(StateError::Locked(lock_path))
            }
            Err(e) => Err(e),
        }
    }

    fn try_create(lock_path: &Path) -> Result<Self, StateError> {
        let mut f = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(lock_path)
            .map_err(|e| {
                if e.kind() == std::io::ErrorKind::AlreadyExists {
                    StateError::Locked(lock_path.to_path_buf())
                } else {
                    StateError::Io(e.to_string())
                }
            })?;
        let _ = writeln!(f, "pid={}", std::process::id());
        let _ = writeln!(f, "created_at={}", now_epoch_secs());
        let _ = f.sync_all();
        Ok(Self {
            lock_path: lock_path.to_path_buf(),
        })
    }
}

impl Drop for StateLock {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.lock_path);
    }
}

/// Registro persistente de una habilidad registrada con su manifiesto y SHA-256 verificados.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RegisteredSkill {
    /// Ruta de origen de la habilidad.
    pub source_dir: PathBuf,
    /// SHA-256 del manifiesto en el momento de registrar.
    pub manifest_sha256: String,
    /// Manifiesto validado.
    pub manifest: SkillManifest,
}

/// Contabilidad económica desglosada que separa coste incurrido real, coste histórico de una
/// reproducción, coste estimado y coste desconocido tras fallo (C4.04 §5).
#[derive(Debug, Clone, Copy, Default, PartialEq, Serialize, Deserialize)]
pub struct CostAccounting {
    /// Coste real incurrido en USD durante **esta** ejecución (`0.0` en `Replayed`, `Simulated` y `X0`).
    pub incurred_usd: f64,
    /// Coste histórico de API registrado en una respuesta reproducida (`Replayed`).
    pub historical_replayed_usd: f64,
    /// Coste estimado opcional según perfil del ejecutor.
    pub estimated_usd: Option<f64>,
    /// `true` si un adaptador falló y no puede determinarse el coste real incurrido.
    pub unknown_cost: bool,
}

/// Desglose de latencias por fase del runtime integrado (C4.04 §8).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PhaseTimingsMs {
    /// Tiempo consumido materializando `ContextPlan` y dependencias.
    pub context_materialization_ms: u64,
    /// Tiempo consumido consultando y verificando la caché `X0` (incluido TOCTOU).
    pub cache_lookup_ms: u64,
    /// Tiempo consumido en verificadores contractuales (`RuntimeVerifierRegistry`).
    pub verification_ms: u64,
    /// Tiempo acumulado en ejecución de adaptadores (todos los intentos).
    pub execution_ms: u64,
}

/// Auditoría explícita de efectos diferenciando prevención, observación y propiedades no comprobadas (C4.04 §9–10).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EffectsAuditSummary {
    /// Nivel efectivo de cumplimiento logrado en esta ejecución.
    pub enforcement_level: EffectEnforcement,
    /// Efectos prevenidos técnicamente por el entorno (p. ej. contenedor `--network none` de C1).
    pub prevented: Vec<String>,
    /// Efectos comprobados mediante observación antes/después (`runtime::effects`).
    pub observed: Vec<String>,
    /// Propiedades que **no** pudieron comprobarse ni prevenirse en el entorno actual.
    pub unchecked: Vec<String>,
    /// Infracciones detectadas (vacío si todo cumplió el contrato).
    pub violations: Vec<String>,
}

impl Default for EffectsAuditSummary {
    fn default() -> Self {
        Self {
            enforcement_level: EffectEnforcement::Unverified,
            prevented: Vec::new(),
            observed: Vec::new(),
            unchecked: Vec::new(),
            violations: Vec::new(),
        }
    }
}

/// Registro de un intento individual de ejecución (incluidos primarios rechazados y fallbacks; C4.03/C4.04).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecutionAttempt {
    /// Unidad ejecutada.
    pub unit_id: UnitId,
    /// Ejecutor invocado en este intento.
    pub executor_id: ExecutorId,
    /// Papel del intento (`single`, `cascade_primary`, `cascade_fallback`, `cache_hit`, `cache_backing`).
    pub role: String,
    /// Modo real de ejecución del intento (`Real`, `Simulated`, `Replayed`, `Unconfigured`).
    pub mode: ExecutionMode,
    /// Resultado de este intento concreto.
    pub status: ExecutionStatus,
    /// Tokens incurridos en este intento (`0` en `Replayed`/`Simulated`/`X0`).
    pub tokens_used: u64,
    /// Tokens históricos registrados en una reproducción (`Replayed`).
    #[serde(default)]
    pub historical_replayed_tokens: u64,
    /// Coste real incurrido en USD en este intento (compatibilidad; equivale a `cost.incurred_usd`).
    pub cost_usd: f64,
    /// Desglose económico completo (incurrido, histórico, estimado y desconocido).
    #[serde(default)]
    pub cost: CostAccounting,
    /// Latencia medida en milisegundos.
    pub latency_ms: u64,
    /// Indica si este intento fue un acierto de caché `X0`.
    pub cache_hit: bool,
    /// Nota diagnóstica del intento.
    pub note: String,
}

/// Registro persistente de una ejecución (`skillc execute`) para `explain` y `stats`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ExecutionRecord {
    /// Identificador único de la ejecución.
    pub run_id: String,
    /// Habilidad ejecutada.
    pub skill_id: String,
    /// Estado final explícito.
    pub status: ExecutionStatus,
    /// Modo dominante (`Real`, `Simulated`, `Replayed`, `Unconfigured`).
    pub execution_mode: ExecutionMode,
    /// Vinculación del plan ejecutado.
    pub plan_binding: PlanBinding,
    /// Estrategia elegida por unidad.
    pub strategies: BTreeMap<UnitId, UnitStrategy>,
    /// Contabilidad detallada por intento (incluidos intentos fallidos, rechazados y escalados).
    #[serde(default)]
    pub attempts: Vec<ExecutionAttempt>,
    /// Tokens reales incurridos en esta ejecución.
    pub total_tokens: u64,
    /// Coste real incurrido en USD en esta ejecución (equivale a `cost.incurred_usd`).
    pub total_cost_usd: f64,
    /// Desglose económico completo (incurrido, histórico reproducido, estimado y desconocido).
    #[serde(default)]
    pub cost: CostAccounting,
    /// Latencias desglosadas por fase (contexto, caché, verificación, ejecución).
    #[serde(default)]
    pub phase_timings_ms: PhaseTimingsMs,
    /// Auditoría de efectos (prevenidos, observados, no comprobados e infracciones).
    #[serde(default)]
    pub effects_audit: EffectsAuditSummary,
    /// Latencia total acumulada en milisegundos.
    pub latency_ms: u64,
    /// Resumen explicable de decisiones o abstenciones.
    pub explanation: String,
}

/// Contenedor versionado del estado persistente de `.skillc/state.json`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PersistedState {
    /// Versión del esquema persistente.
    pub schema_version: u32,
    /// Revisión monotónica para detección de conflictos y prevención de pérdida de actualizaciones.
    #[serde(default)]
    pub revision: u64,
    /// Habilidades registradas por `skill_id`.
    pub skills: BTreeMap<String, RegisteredSkill>,
    /// Almacén de caché exacta por ámbito/habilidad (`scope_key -> ExactCacheStore`).
    pub caches: BTreeMap<String, ExactCacheStore>,
    /// Historial de ejecuciones registradas.
    pub runs: Vec<ExecutionRecord>,
}

impl Default for PersistedState {
    fn default() -> Self {
        Self {
            schema_version: STATE_SCHEMA_VERSION,
            revision: 0,
            skills: BTreeMap::new(),
            caches: BTreeMap::new(),
            runs: Vec::new(),
        }
    }
}

/// Error de persistencia local en `.skillc/`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum StateError {
    /// Otro proceso mantiene el bloqueo de escritura `.lock`.
    Locked(PathBuf),
    /// Versión de esquema en disco incompatible con esta versión de `skillc`.
    UnsupportedSchemaVersion(u32),
    /// Conflicto optimista de revisión: el estado en disco cambió desde que se leyó.
    RevisionConflict {
        /// Revisión que el llamador esperaba sobrescribir.
        expected: u64,
        /// Revisión real observada en disco bajo bloqueo.
        actual: u64,
    },
    /// Error de E/S o serialización.
    Io(String),
}

impl std::fmt::Display for StateError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Locked(p) => write!(f, "estado bloqueado por otro proceso: {}", p.display()),
            Self::UnsupportedSchemaVersion(v) => write!(
                f,
                "versión de esquema de estado no soportada: {v} (esperada {STATE_SCHEMA_VERSION})"
            ),
            Self::RevisionConflict { expected, actual } => write!(
                f,
                "conflicto de revisión en state.json: esperada {expected}, actual en disco {actual}"
            ),
            Self::Io(msg) => write!(f, "error de persistencia: {msg}"),
        }
    }
}

impl std::error::Error for StateError {}

/// Almacén local atómico en `<state_dir>/state.json` con bloqueo de escritor único y control de
/// revisiones.
#[derive(Debug, Clone)]
pub struct StateStore {
    state_dir: PathBuf,
    stale_lock_timeout_secs: Option<u64>,
}

impl StateStore {
    /// Crea un gestor de estado apuntando a `state_dir` (p. ej. `.skillc`).
    ///
    /// Por seguridad (C4.03), la recuperación automática de bloqueos basada únicamente en antigüedad
    /// está **desactivada por defecto** (`None`), para evitar robar un `.lock` de un proceso aún vivo.
    #[must_use]
    pub fn new(state_dir: impl Into<PathBuf>) -> Self {
        Self {
            state_dir: state_dir.into(),
            stale_lock_timeout_secs: None,
        }
    }

    /// Adquiere un bloqueo de ejecución exclusivo para `skill_id`, serializando ejecuciones
    /// mutantes sobre el mismo ámbito de caché para evitar sobrescrituras concurrentes (C4.03).
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si ya hay una ejecución en curso para `skill_id`.
    pub fn acquire_execution_lock(&self, skill_id: &str) -> Result<StateLock, StateError> {
        fs::create_dir_all(&self.state_dir).map_err(|e| StateError::Io(e.to_string()))?;
        let safe_id: String = skill_id
            .chars()
            .map(|c| {
                if c.is_ascii_alphanumeric() || c == '-' || c == '_' {
                    c
                } else {
                    '_'
                }
            })
            .collect();
        let lock_path = self.state_dir.join(format!(".exec.{safe_id}.lock"));
        StateLock::try_create(&lock_path)
    }

    /// Configura el tiempo (segundos) tras el cual un `.lock` abandonado puede recuperarse.
    /// Pasar `None` desactiva la recuperación automática.
    #[must_use]
    pub const fn with_stale_lock_timeout(mut self, timeout_secs: Option<u64>) -> Self {
        self.stale_lock_timeout_secs = timeout_secs;
        self
    }

    /// Ruta al fichero principal `state.json`.
    #[must_use]
    pub fn state_file(&self) -> PathBuf {
        self.state_dir.join("state.json")
    }

    /// Carga el estado persistido en modo de **solo lectura** (o devuelve estado vacío si aún no
    /// existe). No modifica ficheros en disco ni limpia temporales.
    ///
    /// Para usar cachés persistidas en ejecución, emplear [`Self::load_and_sanitize`].
    ///
    /// # Errors
    /// Devuelve [`StateError`] si el JSON está corrupto o la versión del esquema es incompatible.
    pub fn load(&self) -> Result<PersistedState, StateError> {
        let path = self.state_file();
        if !path.exists() {
            return Ok(PersistedState::default());
        }
        let raw = fs::read_to_string(&path).map_err(|e| StateError::Io(e.to_string()))?;
        let state: PersistedState =
            serde_json::from_str(&raw).map_err(|e| StateError::Io(e.to_string()))?;
        if state.schema_version != STATE_SCHEMA_VERSION {
            return Err(StateError::UnsupportedSchemaVersion(state.schema_version));
        }
        Ok(state)
    }

    /// Carga el estado persistido y sanea todas las instancias de [`ExactCacheStore`] frente a la
    /// [`RuntimePolicy`] vigente (C4.01-R1 F): sustituye verificadores autorizados por los de la
    /// política, descarta entradas manipuladas o revocadas y reconstruye `rev_deps`.
    ///
    /// # Errors
    /// Devuelve [`StateError`] si falla la lectura o la versión del esquema es incompatible.
    pub fn load_and_sanitize(
        &self,
        policy: &RuntimePolicy,
    ) -> Result<(PersistedState, BTreeMap<String, RestoreReport>), StateError> {
        let mut state = self.load()?;
        let mut reports = BTreeMap::new();
        for (scope, cache) in &mut state.caches {
            let report = cache.sanitize_after_restore(&policy.authorized_verifiers);
            reports.insert(scope.clone(), report);
        }
        Ok((state, reports))
    }

    /// Ejecuta un ciclo completo de **lectura → modificación → escritura atómica** protegido bajo
    /// [`StateLock`], evitando pérdida de actualizaciones concurrentes (C4.01-R1 E).
    ///
    /// Incrementa `state.revision` y limpia ficheros `state.json.tmp.*` huérfanos bajo bloqueo.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si otro escritor mantiene el bloqueo activo, o
    /// [`StateError::Io`] / [`StateError::UnsupportedSchemaVersion`] si falla la carga o escritura.
    pub fn update<F, T>(&self, mutate: F) -> Result<T, StateError>
    where
        F: FnOnce(&mut PersistedState) -> T,
    {
        let _lock =
            StateLock::acquire_with_stale_timeout(&self.state_dir, self.stale_lock_timeout_secs)?;
        self.cleanup_orphan_tmps();
        let mut state = self.load()?;
        let output = mutate(&mut state);
        state.revision = state.revision.saturating_add(1);
        self.write_atomic_unlocked(&state)?;
        Ok(output)
    }

    /// Guarda `state` bajo bloqueo de escritor único con comprobación optimista de revisión:
    /// rechaza con [`StateError::RevisionConflict`] si el disco avanzó desde la lectura.
    ///
    /// Al guardar correctamente, incrementa `revision` en disco y limpia temporales huérfanos.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`], [`StateError::RevisionConflict`] o [`StateError::Io`].
    pub fn save(&self, state: &PersistedState) -> Result<u64, StateError> {
        if state.schema_version != STATE_SCHEMA_VERSION {
            return Err(StateError::UnsupportedSchemaVersion(state.schema_version));
        }
        let _lock =
            StateLock::acquire_with_stale_timeout(&self.state_dir, self.stale_lock_timeout_secs)?;
        self.cleanup_orphan_tmps();
        if self.state_file().exists() {
            let on_disk = self.load()?;
            if on_disk.revision != state.revision {
                return Err(StateError::RevisionConflict {
                    expected: state.revision,
                    actual: on_disk.revision,
                });
            }
        }
        let mut next = state.clone();
        next.revision = state.revision.saturating_add(1);
        self.write_atomic_unlocked(&next)?;
        Ok(next.revision)
    }

    fn cleanup_orphan_tmps(&self) {
        if let Ok(entries) = fs::read_dir(&self.state_dir) {
            for entry in entries.flatten() {
                if let Some(name) = entry.file_name().to_str() {
                    if name.starts_with("state.json.tmp.") {
                        let _ = fs::remove_file(entry.path());
                    }
                }
            }
        }
    }

    fn write_atomic_unlocked(&self, state: &PersistedState) -> Result<(), StateError> {
        let tmp_path = self
            .state_dir
            .join(format!("state.json.tmp.{}", std::process::id()));
        let final_path = self.state_file();

        let payload =
            serde_json::to_vec_pretty(state).map_err(|e| StateError::Io(e.to_string()))?;
        {
            let mut file = OpenOptions::new()
                .write(true)
                .create(true)
                .truncate(true)
                .open(&tmp_path)
                .map_err(|e| StateError::Io(e.to_string()))?;
            file.write_all(&payload)
                .map_err(|e| StateError::Io(e.to_string()))?;
            file.sync_all().map_err(|e| StateError::Io(e.to_string()))?;
        }
        fs::rename(&tmp_path, &final_path).map_err(|e| StateError::Io(e.to_string()))?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

    use super::*;
    use crate::manifest::IsolationCapability;
    use crate::optimizer::UnitStrategy;
    use crate::registry::{
        Effect, EffectEnforcement, ExecutionContract, ExecutionUnit, ExecutorId,
    };
    use crate::reuse::{
        ChangeEvent, ContextClass, DependencyCompleteness, DependencyEvidence, DependencyKind,
        DependencyTarget, InformationDependency, LookupResult, MissReason, NetworkReusePolicy,
        Observability, RuntimeVerifierRegistry, SnapshotToken, ValidityContract, ValidityKeyInput,
        VerifiedInsertRequest,
    };

    fn temp_state_dir(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("skillc_c4_state_{name}_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).expect("crear temp state dir");
        dir
    }

    fn uid(id: &str) -> UnitId {
        UnitId::new(id).expect("UnitId válido")
    }

    fn eid(id: &str) -> ExecutorId {
        ExecutorId::new(id).expect("ExecutorId válido")
    }

    fn sample_policy(verifiers: &[&str]) -> RuntimePolicy {
        RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: verifiers.iter().map(|s| (*s).to_string()).collect(),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: false,
            principal_scope: BTreeMap::new(),
        }
    }

    fn build_sample_cache() -> (ExactCacheStore, String, SnapshotToken) {
        let unit = ExecutionUnit {
            id: uid("u1"),
            description: "unidad cacheable".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask]),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::VerifiedComplete,
            info_dependencies: vec![InformationDependency {
                dep_id: "vendors:V-003".to_string(),
                kind: DependencyKind::ExternalState,
                class: ContextClass::Mandatory,
                observability: Observability::Digestable,
                target: DependencyTarget::NegativeLookup {
                    source: "vendors".to_string(),
                    key: "V-003".to_string(),
                },
                evidence: DependencyEvidence::Declared,
            }],
        };

        let contract = ValidityContract {
            key_deps: vec!["vendors:V-003".to_string(), "policies:P-1".to_string()],
            requires_version_digest: true,
            requires_permission_digest: true,
            requires_config_digest: true,
            max_age_secs: Some(60_000),
            network_policy: NetworkReusePolicy::Forbidden,
            enforcement: EffectEnforcement::Enforced,
        };

        let authorized_permissions = BTreeMap::from([("scope".to_string(), "read".to_string())]);
        let key_input = ValidityKeyInput {
            unit_id: uid("u1"),
            executor_id: eid("x3"),
            inputs: BTreeMap::from([("q".to_string(), "h_q".to_string())]),
            versions: BTreeMap::from([("exec".to_string(), "v1".to_string())]),
            external_state: BTreeMap::from([
                ("vendors:V-003".to_string(), "absent".to_string()),
                ("policies:P-1".to_string(), "h1".to_string()),
            ]),
            permissions: authorized_permissions.clone(),
            config: BTreeMap::new(),
            dependencies: BTreeMap::new(),
            domain_contract: BTreeMap::from([("domain".to_string(), "demo".to_string())]),
        };

        let snapshot = SnapshotToken {
            captured_at_epoch_secs: 100,
            state_digests: BTreeMap::from([
                ("vendors:V-003".to_string(), "absent".to_string()),
                ("policies:P-1".to_string(), "h1".to_string()),
            ]),
        };

        let mut reg = RuntimeVerifierRegistry::default();
        reg.register("ok_verifier", |p| {
            if p.contains("ok") {
                Ok(())
            } else {
                Err("invalid".to_string())
            }
        })
        .expect("register verifier");
        let receipt = reg.verify("ok_verifier", "payload_ok").expect("receipt");

        let mut cache = ExactCacheStore::new();
        cache.authorize_verifier("ok_verifier");
        let key_sha = cache
            .insert_verified(VerifiedInsertRequest {
                unit: &unit,
                contract: &contract,
                key_input: &key_input,
                authorized_permissions: &authorized_permissions,
                verification_receipt: receipt,
                payload: "payload_ok".to_string(),
                source_mode: ExecutionMode::Real,
                snapshot: snapshot.clone(),
                created_at_epoch_secs: 100,
                tracked_targets: vec![
                    DependencyTarget::NegativeLookup {
                        source: "vendors".to_string(),
                        key: "V-003".to_string(),
                    },
                    DependencyTarget::RecordKey {
                        source: "policies".to_string(),
                        key: "P-1".to_string(),
                    },
                ],
            })
            .expect("insert into ExactCacheStore");
        (cache, key_sha, snapshot)
    }

    fn sample_run(run_id: &str) -> ExecutionRecord {
        ExecutionRecord {
            run_id: run_id.to_string(),
            skill_id: "demo".to_string(),
            status: ExecutionStatus::Completed,
            execution_mode: ExecutionMode::Real,
            plan_binding: PlanBinding {
                skill_id: "demo".to_string(),
                manifest_version: "skillc-v1".to_string(),
                manifest_sha256: "m1".to_string(),
                selected_strategies: BTreeMap::from([(
                    uid("u1"),
                    UnitStrategy::Single {
                        executor_id: eid("x3"),
                    },
                )]),
                executor_fingerprints: BTreeMap::from([(eid("x3"), "fp1".to_string())]),
                constraints_sha256: "cs1".to_string(),
                policy_sha256: "p1".to_string(),
                request_sha256: "r1".to_string(),
                external_state_sha256: "e1".to_string(),
            },
            strategies: BTreeMap::from([(
                uid("u1"),
                UnitStrategy::Single {
                    executor_id: eid("x3"),
                },
            )]),
            attempts: Vec::new(),
            total_tokens: 120,
            total_cost_usd: 0.0002,
            cost: CostAccounting {
                incurred_usd: 0.0002,
                ..CostAccounting::default()
            },
            phase_timings_ms: PhaseTimingsMs::default(),
            effects_audit: EffectsAuditSummary::default(),
            latency_ms: 45,
            explanation: "ok".to_string(),
        }
    }

    #[test]
    fn state_store_prevents_lost_updates_via_revision_conflict_and_atomic_update() {
        let dir = temp_state_dir("lost_updates");
        let store = StateStore::new(&dir);

        // Estado inicial (rev 0 -> 1)
        let mut s0 = PersistedState::default();
        s0.runs.push(sample_run("run-0"));
        let rev1 = store.save(&s0).expect("save rev 1");
        assert_eq!(rev1, 1);

        // Dos lectores cargan la misma revisión 1
        let mut reader_a = store.load().expect("load A");
        let mut reader_b = store.load().expect("load B");
        reader_a.runs.push(sample_run("run-a"));
        reader_b.runs.push(sample_run("run-b"));

        // El primero guarda (rev 1 -> 2); el segundo debe fallar con RevisionConflict
        let rev2 = store.save(&reader_a).expect("save A");
        assert_eq!(rev2, 2);
        let err = store
            .save(&reader_b)
            .expect_err("el segundo escritor obsoleto debe fallar");
        assert_eq!(
            err,
            StateError::RevisionConflict {
                expected: 1,
                actual: 2
            }
        );

        // update() protege el ciclo completo lectura-modificación-escritura
        store
            .update(|st| st.runs.push(sample_run("run-c")))
            .expect("update C");
        let final_state = store.load().expect("final load");
        assert_eq!(final_state.revision, 3);
        assert_eq!(final_state.runs.len(), 3);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn state_lock_recovers_stale_abandoned_lock_and_cleans_orphan_tmps() {
        let dir = temp_state_dir("stale_lock_and_tmp");
        let store = StateStore::new(&dir).with_stale_lock_timeout(Some(10));

        // Simular un bloqueo abandonado de hace 1000 segundos y un .tmp huérfano
        fs::write(
            dir.join(".lock"),
            format!(
                "pid=999999\ncreated_at={}\n",
                now_epoch_secs().saturating_sub(1000)
            ),
        )
        .expect("write stale lock");
        let orphan_tmp = dir.join("state.json.tmp.999999");
        fs::write(&orphan_tmp, b"{partial").expect("write orphan tmp");

        // update() debe recuperar el lock obsoleto, guardar correctamente y limpiar el .tmp huérfano
        store
            .update(|st| st.runs.push(sample_run("after-crash")))
            .expect("recover stale lock");
        assert!(!orphan_tmp.exists());
        assert_eq!(store.load().expect("load").runs.len(), 1);

        // En cambio, StateStore::new() por defecto NO roba bloqueos por antigüedad (C4.03 P1)
        let default_store = StateStore::new(&dir);
        fs::write(
            dir.join(".lock"),
            format!(
                "pid=999999\ncreated_at={}\n",
                now_epoch_secs().saturating_sub(1000)
            ),
        )
        .expect("write old lock");
        let err_default = default_store
            .update(|st| st.runs.push(sample_run("must-not-steal")))
            .expect_err("por defecto no debe robar bloqueos por antigüedad");
        assert!(matches!(err_default, StateError::Locked(_)));
        let _ = fs::remove_file(dir.join(".lock"));

        // Un bloqueo fresco tampoco debe robarse aunque haya timeout explícito
        let _active_lock = StateLock::acquire(&dir).expect("active lock");
        let err = store
            .update(|st| st.runs.push(sample_run("blocked")))
            .expect_err("lock fresco debe bloquear");
        assert!(matches!(err, StateError::Locked(_)));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn restored_cache_rejects_tampered_payload_revoked_verifier_and_invalidates_after_restart() {
        let dir = temp_state_dir("cache_sanitize_and_invalidate");
        let store = StateStore::new(&dir);
        let (cache, key_sha, snapshot) = build_sample_cache();

        store
            .update(|st| {
                st.caches.insert("demo".to_string(), cache);
            })
            .expect("save cache");

        // 1. Restaurar con política que REVOCA ok_verifier -> entrada descartada
        let revoked_policy = sample_policy(&["other_verifier"]);
        let (mut revoked_state, reports) = store
            .load_and_sanitize(&revoked_policy)
            .expect("sanitize revoked");
        assert_eq!(reports["demo"].dropped_entries, 1);
        assert_eq!(reports["demo"].retained_entries, 0);
        let revoked_cache = revoked_state.caches.get_mut("demo").expect("cache");
        assert!(matches!(
            revoked_cache.lookup_and_verify(&key_sha, &snapshot.state_digests, 110),
            LookupResult::Miss(MissReason::NotFound)
        ));

        // 2. Restaurar con política válida y probar invalidación efectiva tras reinicio (rev_deps reconstruido)
        let valid_policy = sample_policy(&["ok_verifier"]);
        let (mut valid_state, reports_ok) = store
            .load_and_sanitize(&valid_policy)
            .expect("sanitize valid");
        assert_eq!(reports_ok["demo"].retained_entries, 1);
        assert!(reports_ok["demo"].rebuilt_rev_dep_nodes > 0);
        let valid_cache = valid_state.caches.get_mut("demo").expect("cache");
        assert!(matches!(
            valid_cache.lookup_and_verify(&key_sha, &snapshot.state_digests, 110),
            LookupResult::Hit { .. }
        ));
        let invalidated = valid_cache.apply_change(&ChangeEvent::RecordUpdated {
            source: "policies".to_string(),
            key: "P-1".to_string(),
            field: None,
        });
        assert_eq!(invalidated, 1);
        assert!(matches!(
            valid_cache.lookup_and_verify(&key_sha, &snapshot.state_digests, 115),
            LookupResult::Miss(MissReason::NotFound)
        ));

        // 3. Manipular el payload directamente en state.json en disco -> load_and_sanitize debe descartarlo
        let raw = fs::read_to_string(store.state_file()).expect("read json");
        let tampered = raw.replace("payload_ok", "payload_EVIL");
        fs::write(store.state_file(), tampered).expect("write tampered json");
        let (_, reports_tampered) = store
            .load_and_sanitize(&valid_policy)
            .expect("sanitize tampered");
        assert_eq!(reports_tampered["demo"].dropped_entries, 1);
        assert_eq!(reports_tampered["demo"].retained_entries, 0);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn state_store_rejects_incompatible_schema_version() {
        let dir = temp_state_dir("bad_schema");
        let store = StateStore::new(&dir);
        fs::write(
            dir.join("state.json"),
            r#"{"schema_version": 999, "skills": {}, "caches": {}, "runs": []}"#,
        )
        .expect("write bad schema");

        let err = store.load().expect_err("must reject schema 999");
        assert!(matches!(err, StateError::UnsupportedSchemaVersion(999)));

        let _ = fs::remove_dir_all(&dir);
    }
}
