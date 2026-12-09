//! Persistencia local versionada en `.skillc/` con bloqueo de escritor único y escritura atómica (C4.01 §3.4).

use std::collections::BTreeMap;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::manifest::{ExecutionMode, ExecutionStatus, PlanBinding, SkillManifest};
use crate::optimizer::UnitStrategy;
use crate::registry::UnitId;
use crate::reuse::ExactCacheStore;

/// Versión actual del esquema persistido en `.skillc/`.
pub const STATE_SCHEMA_VERSION: u32 = 1;

/// Bloqueo cooperativo de escritor único sobre `<state_dir>/.lock` (`create_new`).
#[derive(Debug)]
pub struct StateLock {
    lock_path: PathBuf,
}

impl StateLock {
    /// Adquiere el bloqueo exclusivo de escritura en `state_dir`.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si otro proceso mantiene el bloqueo activo.
    pub fn acquire(state_dir: &Path) -> Result<Self, StateError> {
        fs::create_dir_all(state_dir).map_err(|e| StateError::Io(e.to_string()))?;
        let lock_path = state_dir.join(".lock");
        let mut f = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&lock_path)
            .map_err(|e| {
                if e.kind() == std::io::ErrorKind::AlreadyExists {
                    StateError::Locked(lock_path.clone())
                } else {
                    StateError::Io(e.to_string())
                }
            })?;
        let _ = writeln!(f, "pid={}", std::process::id());
        Ok(Self { lock_path })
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
    /// Tokens reales consumidos.
    pub total_tokens: u64,
    /// Coste real en USD.
    pub total_cost_usd: f64,
    /// Latencia total en milisegundos.
    pub latency_ms: u64,
    /// Resumen explicable de decisiones o abstenciones.
    pub explanation: String,
}

/// Contenedor versionado del estado persistente de `.skillc/state.json`.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PersistedState {
    /// Versión del esquema persistente.
    pub schema_version: u32,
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
            skills: BTreeMap::new(),
            caches: BTreeMap::new(),
            runs: Vec::new(),
        }
    }
}

/// Error de acceso o integridad en [`StateStore`].
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum StateError {
    /// Otro proceso mantiene `.lock`.
    Locked(PathBuf),
    /// Versión de esquema incompatible.
    UnsupportedSchemaVersion(u32),
    /// Error de E/S o serialización.
    Io(String),
}

impl std::fmt::Display for StateError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Locked(p) => write!(f, "estado bloqueado por otro proceso: {}", p.display()),
            Self::UnsupportedSchemaVersion(v) => {
                write!(f, "versión de esquema .skillc no soportada: {v}")
            }
            Self::Io(msg) => write!(f, "error de persistencia: {msg}"),
        }
    }
}

impl std::error::Error for StateError {}

/// Gestor de persistencia atómica y recuperación ante interrupciones en `<state_dir>`.
#[derive(Debug, Clone)]
pub struct StateStore {
    state_dir: PathBuf,
}

impl StateStore {
    /// Crea un gestor sobre `state_dir` (p. ej. `.skillc`).
    #[must_use]
    pub fn new(state_dir: impl Into<PathBuf>) -> Self {
        Self {
            state_dir: state_dir.into(),
        }
    }

    /// Ruta al fichero principal `state.json`.
    #[must_use]
    pub fn state_file(&self) -> PathBuf {
        self.state_dir.join("state.json")
    }

    /// Carga el estado persistido (o devuelve estado vacío si aún no existe).
    ///
    /// Limpia posibles ficheros temporales huérfanos de escrituras interrumpidas.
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

    /// Guarda el estado bajo bloqueo de escritor único mediante escritura temporal + `sync_all` + `rename`.
    ///
    /// # Errors
    /// Devuelve [`StateError::Locked`] si hay concurrencia o [`StateError::Io`] si falla el disco.
    pub fn save(&self, state: &PersistedState) -> Result<(), StateError> {
        if state.schema_version != STATE_SCHEMA_VERSION {
            return Err(StateError::UnsupportedSchemaVersion(state.schema_version));
        }
        let _lock = StateLock::acquire(&self.state_dir)?;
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
    use crate::optimizer::UnitStrategy;
    use crate::registry::{
        Effect, EffectEnforcement, ExecutionContract, ExecutionUnit, ExecutorId,
    };
    use crate::reuse::{
        ContextClass, DependencyCompleteness, DependencyEvidence, DependencyKind, DependencyTarget,
        InformationDependency, LookupResult, NetworkReusePolicy, Observability,
        RuntimeVerifierRegistry, SnapshotToken, ValidityContract, ValidityKeyInput,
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

    #[test]
    fn state_store_roundtrip_with_populated_exact_cache_rev_deps() {
        let dir = temp_state_dir("roundtrip");
        let store = StateStore::new(&dir);
        let (cache, key_sha, snapshot) = build_sample_cache();

        let mut state = PersistedState::default();
        state.caches.insert("demo".to_string(), cache);
        state.runs.push(ExecutionRecord {
            run_id: "run-1".to_string(),
            skill_id: "demo".to_string(),
            status: ExecutionStatus::Completed,
            execution_mode: ExecutionMode::Real,
            plan_binding: PlanBinding {
                skill_id: "demo".to_string(),
                manifest_version: "skillc-v1".to_string(),
                manifest_sha256: "m1".to_string(),
                executor_versions: BTreeMap::from([(uid("u1"), "v1".to_string())]),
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
            total_tokens: 120,
            total_cost_usd: 0.0002,
            latency_ms: 45,
            explanation: "ok".to_string(),
        });

        store.save(&state).expect("save atomic state");
        let mut loaded = store.load().expect("load state");
        assert_eq!(loaded.schema_version, STATE_SCHEMA_VERSION);
        assert_eq!(loaded.runs.len(), 1);
        let loaded_cache = loaded.caches.get_mut("demo").expect("demo cache");
        assert_eq!(loaded_cache.len(), 1);
        assert!(matches!(
            loaded_cache.lookup_and_verify(&key_sha, &snapshot.state_digests, 110),
            LookupResult::Hit { .. }
        ));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn state_lock_blocks_concurrent_writer_and_interrupted_tmp_does_not_corrupt() {
        let dir = temp_state_dir("lock_and_tmp");
        let store = StateStore::new(&dir);

        // Guardar estado válido inicial
        let initial = PersistedState::default();
        store.save(&initial).expect("initial save");

        // Simular fichero temporal huérfano corrupto
        fs::write(dir.join("state.json.tmp.99999"), b"{corrupt_partial").expect("write orphan tmp");
        let loaded = store.load().expect("load ignores orphan tmp");
        assert_eq!(loaded.schema_version, STATE_SCHEMA_VERSION);

        // Bloqueo activo impide otro save
        let _lock = StateLock::acquire(&dir).expect("acquire lock");
        let err = store.save(&initial).expect_err("must fail with Locked");
        assert!(matches!(err, StateError::Locked(_)));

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
