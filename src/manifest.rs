//! Manifiesto común de habilidad (`skillc.manifest.json`), política del runtime, puente de
//! contratos (`SkillProgram` -> `Executor`) y formato común `SkillRequest` (C4.01).
//!
//! El manifiesto es una representación intermedia ejecutable (manual en C4, generable desde
//! `SKILL.md` + trazas en C5). Declara requisitos, pero **no puede concederse permisos** ni
//! autorizar sus propios verificadores: eso corresponde exclusivamente a [`RuntimePolicy`].

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::compiler::sha256;
use crate::optimizer::{CascadeSpec, ReuseSpec};
use crate::program::{Enforcement, NetworkAccess, SkillProgram};
use crate::registry::{
    CapabilityRegistry, CostModel, Effect, EffectEnforcement, ExecutionUnit, Executor,
    ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence, UnitId,
};

/// Versión actual del esquema de `skillc.manifest.json`.
pub const MANIFEST_VERSION: &str = "skillc-v1";

/// Procedencia del manifiesto (C4 manual vs. C5 generado automáticamente).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ManifestOrigin {
    /// Escrito o adaptado manualmente durante C4.
    #[default]
    Manual,
    /// Generado automáticamente a partir de `SKILL.md` y trazas (C5+).
    GeneratedFromTraces,
}

/// Referencia a un artefacto en disco con su SHA-256 esperado.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ArtifactRef {
    /// Ruta relativa al directorio de la habilidad.
    pub path: String,
    /// Resumen SHA-256 hexadecimal esperado del fichero.
    pub sha256: String,
}

/// Especificación del adaptador de ejecución (`X0`–`X5`) declarada por el manifiesto.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "adapter", rename_all = "snake_case")]
pub enum ExecutorAdapterSpec {
    /// Reutilización exacta `X0` respaldada por otro ejecutor.
    CachedX0 {
        /// Identificador del ejecutor de respaldo.
        backing_executor: ExecutorId,
    },
    /// Artefacto compilado determinista de C1 (`SkillProgram`).
    SkillProgramX1 {
        /// Ruta relativa al JSON de `SkillProgram`.
        program_path: String,
    },
    /// Subproceso determinista local (`X1`) o modelo/reglas locales (`X2`).
    Subprocess {
        /// Comando a ejecutar (p. ej. `python3`).
        command: String,
        /// Argumentos fijos del comando.
        args: Vec<String>,
        /// Si requiere aislamiento de contenedor (prevención) o corre local (sin sandbox).
        requires_isolation: bool,
    },
    /// Adaptador neuronal (`X3` / `X4`), real o simulado.
    Llm {
        /// Identificador del modelo o perfil.
        model_id: String,
        /// Modo de ejecución (`real`, `simulated`, `replayed`, `unconfigured`).
        mode: ExecutionMode,
    },
    /// Agente completo o abstención explícita (`X5`).
    AgentX5 {
        /// Indica si existe un harness externo configurado.
        configured: bool,
    },
}

/// Distingue ejecuciones reales de simulaciones o reproducciones (C4.01 §3.7).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExecutionMode {
    /// Ejecución real (código, modelo local o API neuronal real).
    Real,
    /// Ejecución mediante *stub* o simulador determinista (no cuenta como calidad neuronal real).
    Simulated,
    /// Reproducción de una respuesta previamente grabada.
    Replayed,
    /// Ejecutor no configurado explícitamente.
    #[default]
    Unconfigured,
}

/// Estado explícito final de una ejecución de habilidad (C4.01 §3.6).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ExecutionStatus {
    /// Ejecución y comprobaciones completadas conforme al contrato.
    Completed,
    /// No existe estrategia admisible o falta evidencia suficiente.
    Abstained,
    /// Entrada, manifiesto o permiso inválido antes de ejecutar.
    Rejected,
    /// Fallo interno de un ejecutor durante la ejecución.
    ExecutorFailed,
    /// El resultado no superó el verificador contractual.
    VerificationFailed,
    /// Se detectaron efectos fuera del contrato permitido.
    EffectsViolation,
    /// Se superó el presupuesto temporal (`timeout`).
    Timeout,
}

/// Entrada de ejecutor dentro de `skillc.manifest.json`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ManifestExecutor {
    /// Metadatos y perfil tipado para [`CapabilityRegistry`].
    pub executor: Executor,
    /// Cómo se invoca este ejecutor en runtime.
    pub adapter: ExecutorAdapterSpec,
    /// Artefactos cuyo SHA-256 debe verificarse antes de ejecutar.
    #[serde(default)]
    pub artifacts: Vec<ArtifactRef>,
}

/// Restricciones globales por defecto declaradas en el manifiesto.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct DefaultConstraints {
    /// Calidad conservadora mínima global.
    pub min_quality: f64,
    /// Cobertura conservadora mínima global.
    pub min_coverage: f64,
    /// Presupuesto opcional de latencia p95 acumulada (ms).
    pub max_latency_p95_ms: Option<u64>,
    /// Cuantil `z` de Wilson.
    pub confidence_z: f64,
}

/// Manifiesto ejecutable común (`skillc.manifest.json`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SkillManifest {
    /// Versión del formato (`skillc-v1`).
    pub manifest_version: String,
    /// Identificador estable de la habilidad.
    pub skill_id: String,
    /// Procedencia del manifiesto (manual en C4, generado en C5).
    #[serde(default)]
    pub origin: ManifestOrigin,
    /// SHA-256 esperado del fichero `SKILL.md` hermano.
    pub skill_md_sha256: String,
    /// Dominio de validez exigido a los perfiles.
    pub validity_domain: String,
    /// Unidades de ejecución del DAG.
    pub units: Vec<ExecutionUnit>,
    /// Ejecutores candidatos declarados.
    pub executors: Vec<ManifestExecutor>,
    /// Cascadas candidatas opcionales.
    #[serde(default)]
    pub cascades: Vec<CascadeSpec>,
    /// Políticas candidatas de reutilización exacta.
    #[serde(default)]
    pub reuse_specs: Vec<ReuseSpec>,
    /// Verificadores contractuales solicitados (su autorización real depende de [`RuntimePolicy`]).
    #[serde(default)]
    pub requested_verifiers: Vec<String>,
    /// Restricciones por defecto para `plan` / `execute`.
    pub default_constraints: DefaultConstraints,
}

/// Error de validación o integridad del manifiesto.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ManifestError {
    /// Versión de manifiesto no soportada.
    UnsupportedVersion(String),
    /// Error de E/S al leer el manifiesto o artefactos.
    Io(String),
    /// El `SKILL.md` o un artefacto declarado no coincide con su SHA-256.
    IntegrityMismatch {
        /// Ruta afectada.
        path: String,
        /// Hash esperado.
        expected: String,
        /// Hash real observado.
        actual: String,
    },
    /// Ruta de artefacto insegura (absoluta o traversal `..`).
    UnsafeArtifactPath(String),
    /// Error estructural en el registro o `ContextPlan`.
    Structural(String),
}

impl std::fmt::Display for ManifestError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::UnsupportedVersion(v) => write!(f, "versión de manifiesto no soportada: {v}"),
            Self::Io(msg) => write!(f, "error de E/S en manifiesto: {msg}"),
            Self::IntegrityMismatch {
                path,
                expected,
                actual,
            } => write!(
                f,
                "integridad SHA-256 inválida en '{path}': esperado {expected}, real {actual}"
            ),
            Self::UnsafeArtifactPath(p) => write!(f, "ruta de artefacto insegura: {p}"),
            Self::Structural(msg) => write!(f, "error estructural en manifiesto: {msg}"),
        }
    }
}

impl std::error::Error for ManifestError {}

impl SkillManifest {
    /// Carga y valida estructuralmente el manifiesto y comprueba la integridad de `SKILL.md` y
    /// los artefactos declarados en `skill_dir`.
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] si falla el parseo, la versión, la integridad SHA-256 o el DAG.
    pub fn load_and_verify(skill_dir: &Path) -> Result<(Self, CapabilityRegistry), ManifestError> {
        let manifest_path = skill_dir.join("skillc.manifest.json");
        let raw = fs::read_to_string(&manifest_path)
            .map_err(|e| ManifestError::Io(format!("{}: {e}", manifest_path.display())))?;
        let manifest: Self = serde_json::from_str(&raw)
            .map_err(|e| ManifestError::Structural(format!("JSON inválido: {e}")))?;
        let registry = manifest.validate_and_verify_files(skill_dir)?;
        Ok((manifest, registry))
    }

    /// Valida versión, DAG, `ContextPlan`, `SKILL.md` y SHA-256 de todos los artefactos en `skill_dir`.
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] ante cualquier discrepancia estructural o de integridad.
    pub fn validate_and_verify_files(
        &self,
        skill_dir: &Path,
    ) -> Result<CapabilityRegistry, ManifestError> {
        if self.manifest_version != MANIFEST_VERSION {
            return Err(ManifestError::UnsupportedVersion(
                self.manifest_version.clone(),
            ));
        }
        if self.skill_id.trim().is_empty() {
            return Err(ManifestError::Structural(
                "skill_id no puede estar vacío".to_string(),
            ));
        }

        verify_file_sha256(skill_dir, "SKILL.md", &self.skill_md_sha256)?;
        for mex in &self.executors {
            for art in &mex.artifacts {
                verify_file_sha256(skill_dir, &art.path, &art.sha256)?;
            }
        }

        let mut registry = CapabilityRegistry::new();
        for unit in &self.units {
            registry
                .register_unit(unit.clone())
                .map_err(|e| ManifestError::Structural(e.to_string()))?;
        }
        for mex in &self.executors {
            registry
                .register_executor(mex.executor.clone())
                .map_err(|e| ManifestError::Structural(e.to_string()))?;
            if let Some(plan) = &mex.executor.context_plan {
                let unit = registry
                    .unit(&mex.executor.unit_id)
                    .ok_or_else(|| ManifestError::Structural("unidad inexistente".to_string()))?;
                plan.validate_against_unit(unit)
                    .map_err(ManifestError::Structural)?;
            }
        }
        registry
            .topological_order()
            .map_err(|e| ManifestError::Structural(e.to_string()))?;

        Ok(registry)
    }

    /// Calcula la huella SHA-256 canónica del manifiesto serializado.
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Structural`] si falla la serialización.
    pub fn canonical_sha256(&self) -> Result<String, ManifestError> {
        let bytes =
            serde_json::to_vec(self).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }
}

fn verify_file_sha256(
    skill_dir: &Path,
    rel_path: &str,
    expected_sha: &str,
) -> Result<(), ManifestError> {
    let p = Path::new(rel_path);
    if p.is_absolute()
        || p.components()
            .any(|c| matches!(c, std::path::Component::ParentDir))
    {
        return Err(ManifestError::UnsafeArtifactPath(rel_path.to_string()));
    }
    let full = skill_dir.join(p);
    let bytes =
        fs::read(&full).map_err(|e| ManifestError::Io(format!("{}: {e}", full.display())))?;
    let actual = sha256::hex(&bytes);
    if actual != expected_sha {
        return Err(ManifestError::IntegrityMismatch {
            path: rel_path.to_string(),
            expected: expected_sha.to_string(),
            actual,
        });
    }
    Ok(())
}

/// Capacidad técnica de aislamiento disponible en el entorno de ejecución (C4.01 §3.3).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum IsolationCapability {
    /// Solo verificación en memoria / detección posterior, sin aislamiento de SO.
    DetectionOnly,
    /// Aislamiento mediante contenedor/sandbox de C1 (`--network none`, sistema de ficheros acotado).
    ContainerIsolated,
}

/// Política confiable del runtime (separada del manifiesto; C4.01 §3.2).
///
/// Un manifiesto declara requisitos, pero solo [`RuntimePolicy`] determina qué efectos,
/// verificadores y aislamiento están realmente concedidos.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RuntimePolicy {
    /// Conjunto de efectos realmente autorizados por el usuario/runtime.
    pub granted_effects: BTreeSet<Effect>,
    /// Verificadores contractuales realmente autorizados por el runtime.
    pub authorized_verifiers: BTreeSet<String>,
    /// Capacidad técnica de prevención disponible en el entorno actual.
    pub isolation: IsolationCapability,
    /// Ámbito de acceso (`principal_scope`) autorizado en esta sesión.
    pub principal_scope: BTreeMap<String, String>,
}

/// Incumplimiento de política detectado al autorizar un manifiesto.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PolicyViolation {
    /// El manifiesto solicita un efecto que la política del runtime no concede.
    EffectNotGranted {
        /// Unidad o ejecutor solicitante.
        subject: String,
        /// Efecto denegado.
        effect: Effect,
    },
    /// El manifiesto solicita un verificador no autorizado por el runtime.
    VerifierNotAuthorized(String),
    /// El manifiesto exige aislamiento estricto (`Enforced`) pero el entorno solo ofrece detección.
    IsolationInsufficient {
        /// Unidad solicitante.
        unit_id: UnitId,
    },
}

impl std::fmt::Display for PolicyViolation {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::EffectNotGranted { subject, effect } => {
                write!(
                    f,
                    "efecto {effect:?} solicitado por '{subject}' no concedido por RuntimePolicy"
                )
            }
            Self::VerifierNotAuthorized(v) => {
                write!(f, "verificador '{v}' no autorizado por RuntimePolicy")
            }
            Self::IsolationInsufficient { unit_id } => {
                write!(
                    f,
                    "la unidad '{unit_id}' exige cumplimiento Enforced pero el entorno no tiene aislamiento"
                )
            }
        }
    }
}

impl std::error::Error for PolicyViolation {}

impl RuntimePolicy {
    /// Comprueba si la política del runtime autoriza todos los requisitos declarados por `manifest`.
    ///
    /// # Errors
    /// Devuelve la lista de violaciones si algún efecto, verificador o aislamiento no está concedido.
    pub fn authorize_manifest(&self, manifest: &SkillManifest) -> Result<(), Vec<PolicyViolation>> {
        let mut violations = Vec::new();

        for unit in &manifest.units {
            for eff in &unit.contract.allowed_effects {
                if !self.granted_effects.contains(eff) {
                    violations.push(PolicyViolation::EffectNotGranted {
                        subject: format!("unit:{}", unit.id),
                        effect: *eff,
                    });
                }
            }
            if unit.contract.required_enforcement == EffectEnforcement::Enforced
                && self.isolation < IsolationCapability::ContainerIsolated
                && unit.contract.allowed_effects.iter().any(|e| {
                    matches!(
                        e,
                        Effect::WriteOutput | Effect::ModifyInput | Effect::ModifyAux | Effect::Env
                    )
                })
            {
                violations.push(PolicyViolation::IsolationInsufficient {
                    unit_id: unit.id.clone(),
                });
            }
        }

        for mex in &manifest.executors {
            for eff in &mex.executor.profile.effects_potential {
                if !self.granted_effects.contains(eff) {
                    violations.push(PolicyViolation::EffectNotGranted {
                        subject: format!("executor:{}", mex.executor.id),
                        effect: *eff,
                    });
                }
            }
        }

        for vid in &manifest.requested_verifiers {
            if !self.authorized_verifiers.contains(vid) {
                violations.push(PolicyViolation::VerifierNotAuthorized(vid.clone()));
            }
        }

        if violations.is_empty() {
            Ok(())
        } else {
            Err(violations)
        }
    }

    /// Huella SHA-256 canónica de la política vigente (para vincular planes).
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Structural`] si falla la serialización.
    pub fn canonical_sha256(&self) -> Result<String, ManifestError> {
        let bytes =
            serde_json::to_vec(self).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }
}

/// Puente de contratos entre la IR de C1 (`SkillProgram`) y `CapabilityRegistry` (`Executor`).
///
/// Preserva los contratos originales de C1 sin elevar injustificadamente el nivel de cumplimiento.
#[derive(Debug, Clone, Copy)]
pub struct ContractBridge;

impl ContractBridge {
    /// Convierte un [`SkillProgram`] congelado de C1 en un [`Executor`] de clase `X1Code`
    /// para `unit_id`, conservando sus efectos y sin elevar garantías por encima de `isolation`.
    #[must_use]
    pub fn skill_program_to_executor(
        program: &SkillProgram,
        executor_id: ExecutorId,
        unit_id: UnitId,
        validity_domain: String,
        isolation: IsolationCapability,
        measured_quality: ReliabilityEvidence,
        exec_cost_usd: f64,
    ) -> Executor {
        let mut effects = BTreeSet::from([Effect::ReadTask]);
        if !program.contract.outputs.is_empty() {
            effects.insert(Effect::WriteOutput);
        }
        if !program.contract.allowed_writes.is_empty() {
            effects.insert(Effect::ModifyAux);
        }
        if program.contract.network != NetworkAccess::None {
            effects.insert(Effect::Network);
        }

        // Nunca elevar garantías si falta aislamiento real o si el contrato C1 era solo CompileTime/None.
        let has_runtime_post = program
            .contract
            .postconditions
            .iter()
            .any(|c| matches!(c.enforcement, Enforcement::RuntimeCheck { .. }));
        let effect_enforcement = match isolation {
            IsolationCapability::ContainerIsolated => EffectEnforcement::Enforced,
            IsolationCapability::DetectionOnly => {
                if has_runtime_post {
                    EffectEnforcement::ObservedOnly
                } else {
                    EffectEnforcement::Unverified
                }
            }
        };

        Executor {
            id: executor_id,
            unit_id,
            class: ExecutorClass::X1Code,
            description: format!("SkillProgram C1 ({})", program.skill_id),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: ExecutorProfile {
                origin: ProfileOrigin::Measured,
                provenance: format!("c1_program:{}", program.skill_id),
                version: format!("ir-v{}", program.ir_version),
                validity_domain,
                quality: measured_quality,
                coverage: ReliabilityEvidence::Deterministic {
                    guaranteed_min: 1.0,
                    justification: "SkillProgram determinista sobre entradas dentro de plantilla"
                        .to_string(),
                },
                cost: CostModel {
                    build_usd: 0.0,
                    exec_usd: exec_cost_usd,
                    verify_usd: 0.0001,
                },
                latency_p50_ms: 500,
                latency_p95_ms: 1500,
                effects_potential: effects,
                effect_enforcement,
            },
            context_plan: None,
        }
    }
}

/// Petición común de entrada para cualquier habilidad registrada en `skillc` (C4.01).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SkillRequest {
    /// Identificador único de la petición.
    pub request_id: String,
    /// Carga estructurada JSON (parámetros, consulta o esquema).
    pub input_json: Value,
    /// Ficheros de entrada asociados (`nombre_logico -> ruta`).
    #[serde(default)]
    pub files: BTreeMap<String, PathBuf>,
    /// Ámbito de permisos/identidad del invocador.
    #[serde(default)]
    pub principal_scope: BTreeMap<String, String>,
    /// Texto opcional en lenguaje natural (para compatibilidad con `runtime::request` de C1).
    #[serde(default)]
    pub raw_text: Option<String>,
}

impl SkillRequest {
    /// Calcula la huella SHA-256 canónica de la petición (entradas + rutas + ámbito).
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Structural`] si falla la serialización.
    pub fn canonical_sha256(&self) -> Result<String, ManifestError> {
        let bytes =
            serde_json::to_vec(self).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }
}

/// Vinculación criptográfica de un plan seleccionado (`skillc plan`) a sus condiciones exactas (C4.01 §3.5).
///
/// Si cualquier componente cambia antes de `skillc execute`, el runtime debe revalidar, recalcular o abstenerse.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct PlanBinding {
    /// Identificador de la habilidad.
    pub skill_id: String,
    /// Versión del manifiesto.
    pub manifest_version: String,
    /// SHA-256 del manifiesto en el momento de planificar.
    pub manifest_sha256: String,
    /// Versiones de los ejecutores seleccionados (`unit_id -> version`).
    pub executor_versions: BTreeMap<UnitId, String>,
    /// SHA-256 de la [`RuntimePolicy`] vigente.
    pub policy_sha256: String,
    /// SHA-256 de la [`SkillRequest`].
    pub request_sha256: String,
    /// Huella del estado externo pertinente en el momento de planificar.
    pub external_state_sha256: String,
}

impl PlanBinding {
    /// Comprueba si el plan sigue siendo válido frente a las condiciones actuales antes de ejecutar.
    ///
    /// # Errors
    /// Devuelve el motivo exacto de obsolescencia si cambió algún componente vinculado.
    pub fn verify_current(&self, current: &Self) -> Result<(), String> {
        if self.manifest_sha256 != current.manifest_sha256 {
            return Err("el manifiesto cambió desde que se generó el plan".to_string());
        }
        if self.policy_sha256 != current.policy_sha256 {
            return Err("la política del runtime cambió desde la planificación".to_string());
        }
        if self.request_sha256 != current.request_sha256 {
            return Err("la petición de entrada no coincide con el plan".to_string());
        }
        if self.external_state_sha256 != current.external_state_sha256 {
            return Err("el estado externo cambió desde la planificación".to_string());
        }
        if self.executor_versions != current.executor_versions {
            return Err("las versiones de ejecutores cambiaron desde la planificación".to_string());
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::program::{
        ArtifactId, Condition, Contract, Enforcement, Environment, ExecutionStep, FileFormat,
        FileSpec, Interpreter, NetworkAccess, StepId,
    };
    use crate::registry::{ExecutionContract, SampleEstimate};
    use crate::reuse::DependencyCompleteness;

    fn temp_dir(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("skillc_c4_manifest_{name}_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).expect("crear temp dir");
        dir
    }

    fn uid(id: &str) -> UnitId {
        UnitId::new(id).expect("UnitId válido")
    }

    fn eid(id: &str) -> ExecutorId {
        ExecutorId::new(id).expect("ExecutorId válido")
    }

    fn sample_unit(
        unit_id: &str,
        effects: BTreeSet<Effect>,
        enforcement: EffectEnforcement,
    ) -> ExecutionUnit {
        ExecutionUnit {
            id: uid(unit_id),
            description: "unidad de prueba".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: effects,
                required_enforcement: enforcement,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::VerifiedComplete,
            info_dependencies: Vec::new(),
        }
    }

    fn sample_executor(
        unit_id: &str,
        exec_id: &str,
        effects: BTreeSet<Effect>,
    ) -> ManifestExecutor {
        ManifestExecutor {
            executor: Executor {
                id: eid(exec_id),
                unit_id: uid(unit_id),
                class: ExecutorClass::X1Code,
                description: "codigo determinista".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: ExecutorProfile {
                    origin: ProfileOrigin::Measured,
                    provenance: "test".to_string(),
                    version: "v1".to_string(),
                    validity_domain: "test-domain".to_string(),
                    quality: ReliabilityEvidence::Empirical(SampleEstimate {
                        successes: 99,
                        trials: 100,
                    }),
                    coverage: ReliabilityEvidence::Empirical(SampleEstimate {
                        successes: 100,
                        trials: 100,
                    }),
                    cost: CostModel {
                        build_usd: 0.0,
                        exec_usd: 0.001,
                        verify_usd: 0.0001,
                    },
                    latency_p50_ms: 10,
                    latency_p95_ms: 20,
                    effects_potential: effects,
                    effect_enforcement: EffectEnforcement::ObservedOnly,
                },
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Subprocess {
                command: "python3".to_string(),
                args: vec!["run.py".to_string()],
                requires_isolation: false,
            },
            artifacts: Vec::new(),
        }
    }

    fn sample_manifest(skill_md_sha256: String) -> SkillManifest {
        let mut effects = BTreeSet::new();
        effects.insert(Effect::ReadTask);
        SkillManifest {
            manifest_version: MANIFEST_VERSION.to_string(),
            skill_id: "demo-skill".to_string(),
            origin: ManifestOrigin::Manual,
            skill_md_sha256,
            validity_domain: "test-domain".to_string(),
            units: vec![sample_unit(
                "u1",
                effects.clone(),
                EffectEnforcement::ObservedOnly,
            )],
            executors: vec![sample_executor("u1", "x1_demo", effects)],
            cascades: Vec::new(),
            reuse_specs: Vec::new(),
            requested_verifiers: vec!["schema_v1".to_string()],
            default_constraints: DefaultConstraints {
                min_quality: 0.85,
                min_coverage: 0.90,
                max_latency_p95_ms: Some(2000),
                confidence_z: 1.96,
            },
        }
    }

    #[test]
    fn manifest_load_and_verify_valid_and_rejects_tamper_and_traversal() {
        let dir = temp_dir("valid_and_tamper");
        let skill_md = b"# Demo Skill\n";
        fs::write(dir.join("SKILL.md"), skill_md).expect("write SKILL.md");
        let skill_sha = sha256::hex(skill_md);

        let manifest = sample_manifest(skill_sha.clone());
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&manifest).expect("serialize"),
        )
        .expect("write manifest");

        let (loaded, reg) = SkillManifest::load_and_verify(&dir).expect("valid manifest");
        assert_eq!(loaded.skill_id, "demo-skill");
        assert_eq!(reg.units().len(), 1);

        // Alterar SKILL.md debe fallar por integridad
        fs::write(dir.join("SKILL.md"), b"# Tampered\n").expect("tamper SKILL.md");
        let err = SkillManifest::load_and_verify(&dir).expect_err("tampered SKILL.md");
        assert!(matches!(err, ManifestError::IntegrityMismatch { .. }));

        // Restaurar SKILL.md y probar versión no soportada
        fs::write(dir.join("SKILL.md"), skill_md).expect("restore");
        let mut bad_ver = sample_manifest(skill_sha.clone());
        bad_ver.manifest_version = "skillc-v99".to_string();
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&bad_ver).expect("serialize"),
        )
        .expect("write");
        let err = SkillManifest::load_and_verify(&dir).expect_err("bad version");
        assert!(matches!(err, ManifestError::UnsupportedVersion(_)));

        // Probar ruta traversal insegura en artefacto
        let mut bad_path = sample_manifest(skill_sha);
        bad_path.executors[0].artifacts.push(ArtifactRef {
            path: "../secret.txt".to_string(),
            sha256: "00".to_string(),
        });
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&bad_path).expect("serialize"),
        )
        .expect("write");
        let err = SkillManifest::load_and_verify(&dir).expect_err("unsafe path");
        assert!(matches!(err, ManifestError::UnsafeArtifactPath(_)));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn runtime_policy_blocks_ungranted_effects_verifiers_and_missing_isolation() {
        let mut effects = BTreeSet::new();
        effects.insert(Effect::Network);
        effects.insert(Effect::WriteOutput);
        let mut manifest = sample_manifest("abc".to_string());
        manifest.units[0] = sample_unit("u1", effects.clone(), EffectEnforcement::Enforced);
        manifest.executors[0] = sample_executor("u1", "x1_demo", effects);

        let policy = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::new(),
            isolation: IsolationCapability::DetectionOnly,
            principal_scope: BTreeMap::new(),
        };

        let violations = policy
            .authorize_manifest(&manifest)
            .expect_err("debe bloquear violaciones");
        assert!(violations.iter().any(|v| matches!(
            v,
            PolicyViolation::EffectNotGranted {
                effect: Effect::Network,
                ..
            }
        )));
        assert!(violations.iter().any(|v| matches!(
            v,
            PolicyViolation::EffectNotGranted {
                effect: Effect::WriteOutput,
                ..
            }
        )));
        assert!(violations.iter().any(
            |v| matches!(v, PolicyViolation::VerifierNotAuthorized(name) if name == "schema_v1")
        ));
        assert!(
            violations
                .iter()
                .any(|v| matches!(v, PolicyViolation::IsolationInsufficient { .. }))
        );
    }

    #[test]
    fn contract_bridge_preserves_effects_and_respects_isolation_ceiling() {
        let program = SkillProgram {
            ir_version: 1,
            skill_id: "c1-energy".to_string(),
            parameters: Vec::new(),
            artifacts: Vec::new(),
            steps: vec![ExecutionStep {
                id: StepId("s1".to_string()),
                run: ArtifactId("calc.py".to_string()),
                imports: Vec::new(),
                depends_on: Vec::new(),
                reads: vec!["in.csv".to_string()],
                writes: vec!["out.json".to_string()],
                operations: Vec::new(),
            }],
            contract: Contract {
                inputs: vec![FileSpec {
                    path: "in.csv".to_string(),
                    format: FileFormat::Text,
                }],
                outputs: vec![FileSpec {
                    path: "out.json".to_string(),
                    format: FileFormat::Json,
                }],
                preconditions: Vec::new(),
                postconditions: vec![Condition {
                    id: "post1".to_string(),
                    statement: "ok".to_string(),
                    enforcement: Enforcement::RuntimeCheck {
                        step: StepId("s1".to_string()),
                    },
                }],
                allowed_reads: vec!["in.csv".to_string()],
                allowed_writes: vec!["out.json".to_string()],
                scratch_dir: None,
                network: NetworkAccess::None,
                rejection_exit_code: 2,
            },
            environment: Environment {
                base_image: "ubuntu:24.04".to_string(),
                interpreter: Interpreter {
                    language: crate::syntax::Language::Python,
                    version: "3.12.3".to_string(),
                },
                packages: Vec::new(),
                workdir: "/root".to_string(),
            },
        };

        let exec_det = ContractBridge::skill_program_to_executor(
            &program,
            eid("c1_x1"),
            uid("u_c1"),
            "energy".to_string(),
            IsolationCapability::DetectionOnly,
            ReliabilityEvidence::Empirical(SampleEstimate {
                successes: 10,
                trials: 10,
            }),
            0.0,
        );
        assert!(
            exec_det
                .profile
                .effects_potential
                .contains(&Effect::ReadTask)
        );
        assert!(
            exec_det
                .profile
                .effects_potential
                .contains(&Effect::WriteOutput)
        );
        assert!(
            !exec_det
                .profile
                .effects_potential
                .contains(&Effect::Network)
        );
        assert_eq!(
            exec_det.profile.effect_enforcement,
            EffectEnforcement::ObservedOnly
        );

        let exec_iso = ContractBridge::skill_program_to_executor(
            &program,
            eid("c1_x1"),
            uid("u_c1"),
            "energy".to_string(),
            IsolationCapability::ContainerIsolated,
            ReliabilityEvidence::Empirical(SampleEstimate {
                successes: 10,
                trials: 10,
            }),
            0.0,
        );
        assert_eq!(
            exec_iso.profile.effect_enforcement,
            EffectEnforcement::Enforced
        );
    }

    #[test]
    fn plan_binding_rejects_stale_manifest_policy_request_state_or_executor() {
        let base = PlanBinding {
            skill_id: "demo".to_string(),
            manifest_version: MANIFEST_VERSION.to_string(),
            manifest_sha256: "m1".to_string(),
            executor_versions: BTreeMap::from([(uid("u1"), "v1".to_string())]),
            policy_sha256: "p1".to_string(),
            request_sha256: "r1".to_string(),
            external_state_sha256: "e1".to_string(),
        };
        assert!(base.verify_current(&base).is_ok());

        let mut changed_manifest = base.clone();
        changed_manifest.manifest_sha256 = "m2".to_string();
        assert!(base.verify_current(&changed_manifest).is_err());

        let mut changed_policy = base.clone();
        changed_policy.policy_sha256 = "p2".to_string();
        assert!(base.verify_current(&changed_policy).is_err());

        let mut changed_request = base.clone();
        changed_request.request_sha256 = "r2".to_string();
        assert!(base.verify_current(&changed_request).is_err());

        let mut changed_state = base.clone();
        changed_state.external_state_sha256 = "e2".to_string();
        assert!(base.verify_current(&changed_state).is_err());

        let mut changed_exec = base.clone();
        changed_exec
            .executor_versions
            .insert(uid("u1"), "v2".to_string());
        assert!(base.verify_current(&changed_exec).is_err());
    }
}
