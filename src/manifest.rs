//! Manifiesto común de habilidad (`skillc.manifest.json`), política del runtime, puente de
//! contratos (`SkillProgram` -> `Executor`) y formato común `SkillRequest` (C4.01-R1).
//!
//! El manifiesto es una representación intermedia ejecutable (manual en C4, generable desde
//! `SKILL.md` + trazas en C5). Declara requisitos, pero **no puede concederse permisos** ni
//! autorizar sus propios verificadores: eso corresponde exclusivamente a [`RuntimePolicy`].

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Component, Path, PathBuf};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::compiler::sha256;
use crate::optimizer::{CascadeSpec, ReuseSpec, UnitStrategy};
use crate::program::{Enforcement, NetworkAccess, SkillProgram};
use crate::registry::{
    CapabilityRegistry, Effect, EffectEnforcement, ExecutionUnit, Executor, ExecutorClass,
    ExecutorId, ExecutorProfile, UnitId,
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
    /// Compilado automáticamente a partir de un archivo `SKILL.md` original (C5 vertical).
    CompiledFromSkillMd,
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
        /// Ruta relativa al JSON de `SkillProgram` (debe figurar en `artifacts` con SHA-256).
        program_path: String,
        /// SHA-256 esperado del `manifest.json` del paquete congelado C1 (opcional; C4.06).
        #[serde(default)]
        expect_manifest_sha256: Option<String>,
    },
    /// Subproceso determinista local (`X1`) o modelo/reglas locales (`X2`).
    Subprocess {
        /// Comando a ejecutar (p. ej. `python3`).
        command: String,
        /// Argumentos fijos del comando (todo fichero local referenciado debe figurar en `artifacts`).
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
        /// Plantilla de prompt opcional generada por el compilador para inferencia residual `X3`/`X4`.
        #[serde(default)]
        prompt_template: Option<String>,
    },
    /// Agente completo o abstención explícita (`X5`).
    AgentX5 {
        /// Indica si existe un harness externo configurado.
        configured: bool,
    },
}

impl ExecutorAdapterSpec {
    /// Nombre canónico corto del tipo de adaptador (para diagnósticos).
    #[must_use]
    pub const fn kind_name(&self) -> &'static str {
        match self {
            Self::CachedX0 { .. } => "cached_x0",
            Self::SkillProgramX1 { .. } => "skill_program_x1",
            Self::Subprocess { .. } => "subprocess",
            Self::Llm { .. } => "llm",
            Self::AgentX5 { .. } => "agent_x5",
        }
    }

    /// Comprueba si este adaptador es compatible con la clase taxonómica `class`.
    #[must_use]
    pub const fn is_compatible_with(&self, class: ExecutorClass) -> bool {
        matches!(
            (class, self),
            (ExecutorClass::X0Cache, Self::CachedX0 { .. })
                | (
                    ExecutorClass::X1Code,
                    Self::SkillProgramX1 { .. } | Self::Subprocess { .. }
                )
                | (ExecutorClass::X2LocalModel, Self::Subprocess { .. })
                | (
                    ExecutorClass::X3SmallLlm | ExecutorClass::X4LargeLlm,
                    Self::Llm { .. }
                )
                | (ExecutorClass::X5Agent, Self::AgentX5 { .. })
        )
    }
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
    /// Calidad conservadora mínima global en `[0.0, 1.0]`.
    pub min_quality: f64,
    /// Cobertura conservadora mínima global en `[0.0, 1.0]`.
    pub min_coverage: f64,
    /// Presupuesto opcional de latencia p95 acumulada (ms).
    pub max_latency_p95_ms: Option<u64>,
    /// Cuantil `z` de Wilson (`> 0.0`).
    pub confidence_z: f64,
}

impl DefaultConstraints {
    /// Valida los rangos numéricos de las restricciones por defecto.
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Structural`] si algún valor es no finito o fuera de rango.
    pub fn validate(&self) -> Result<(), ManifestError> {
        if !self.min_quality.is_finite() || !(0.0..=1.0).contains(&self.min_quality) {
            return Err(ManifestError::Structural(format!(
                "default_constraints.min_quality fuera de [0.0, 1.0]: {}",
                self.min_quality
            )));
        }
        if !self.min_coverage.is_finite() || !(0.0..=1.0).contains(&self.min_coverage) {
            return Err(ManifestError::Structural(format!(
                "default_constraints.min_coverage fuera de [0.0, 1.0]: {}",
                self.min_coverage
            )));
        }
        if !self.confidence_z.is_finite() || self.confidence_z <= 0.0 {
            return Err(ManifestError::Structural(format!(
                "default_constraints.confidence_z debe ser > 0 y finito: {}",
                self.confidence_z
            )));
        }
        Ok(())
    }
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
    /// Ruta de artefacto insegura (absoluta, traversal `..` o symlink fuera del directorio autorizado).
    UnsafeArtifactPath(String),
    /// Un adaptador referencia un fichero ejecutable no cubierto por `artifacts` con SHA-256.
    UnverifiedAdapterArtifact {
        /// Ejecutor afectado.
        executor_id: ExecutorId,
        /// Ruta sin verificación declarada.
        path: String,
    },
    /// Incompatibilidad entre la clase taxonómica (`ExecutorClass`) y el adaptador declarado.
    IncompatibleAdapter {
        /// Ejecutor afectado.
        executor_id: ExecutorId,
        /// Clase declarada en el perfil.
        class: ExecutorClass,
        /// Adaptador declarado.
        adapter: &'static str,
    },
    /// Error estructural en el registro, cascadas, reutilización o restricciones.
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
            Self::UnverifiedAdapterArtifact { executor_id, path } => write!(
                f,
                "el ejecutor '{executor_id}' referencia el artefacto '{path}' sin checksum SHA-256 en artifacts"
            ),
            Self::IncompatibleAdapter {
                executor_id,
                class,
                adapter,
            } => write!(
                f,
                "adaptador '{adapter}' incompatible con la clase {class:?} en ejecutor '{executor_id}'"
            ),
            Self::Structural(msg) => write!(f, "error estructural en manifiesto: {msg}"),
        }
    }
}

impl std::error::Error for ManifestError {}

impl SkillManifest {
    /// Carga y valida estructuralmente el manifiesto y comprueba la integridad de `SKILL.md` y
    /// todos los artefactos referenciados en `skill_dir`.
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] si falla el parseo, la versión, la integridad SHA-256,
    /// la compatibilidad de adaptadores o el DAG.
    pub fn load_and_verify(skill_dir: &Path) -> Result<(Self, CapabilityRegistry), ManifestError> {
        let manifest_path = skill_dir.join("skillc.manifest.json");
        let raw = fs::read_to_string(&manifest_path)
            .map_err(|e| ManifestError::Io(format!("{}: {e}", manifest_path.display())))?;
        let manifest: Self = serde_json::from_str(&raw)
            .map_err(|e| ManifestError::Structural(format!("JSON inválido: {e}")))?;
        let registry = manifest.validate_and_verify_files(skill_dir)?;
        Ok((manifest, registry))
    }

    /// Valida versión, restricciones, compatibilidad adaptador-clase, referencias de cascadas/caché,
    /// DAG, `ContextPlan`, `SKILL.md` y SHA-256 de todos los artefactos en `skill_dir`.
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] ante cualquier discrepancia estructural o de integridad.
    pub fn validate_and_verify_files(
        &self,
        skill_dir: &Path,
    ) -> Result<CapabilityRegistry, ManifestError> {
        self.validate_header()?;
        verify_file_sha256(skill_dir, "SKILL.md", &self.skill_md_sha256)?;

        for mex in &self.executors {
            if !mex.adapter.is_compatible_with(mex.executor.class) {
                return Err(ManifestError::IncompatibleAdapter {
                    executor_id: mex.executor.id.clone(),
                    class: mex.executor.class,
                    adapter: mex.adapter.kind_name(),
                });
            }
            verify_executor_artifacts(skill_dir, mex)?;
        }

        let registry = self.build_validated_registry()?;
        self.validate_cross_references(&registry)?;
        Ok(registry)
    }

    fn validate_header(&self) -> Result<(), ManifestError> {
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
        if self.validity_domain.trim().is_empty() {
            return Err(ManifestError::Structural(
                "validity_domain no puede estar vacío".to_string(),
            ));
        }
        self.default_constraints.validate()
    }

    fn build_validated_registry(&self) -> Result<CapabilityRegistry, ManifestError> {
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

    fn validate_cross_references(
        &self,
        registry: &CapabilityRegistry,
    ) -> Result<(), ManifestError> {
        for mex in &self.executors {
            if let ExecutorAdapterSpec::CachedX0 { backing_executor } = &mex.adapter {
                let backing = registry.executor(backing_executor).ok_or_else(|| {
                    ManifestError::Structural(format!(
                        "CachedX0 '{}' referencia backing_executor inexistente '{}'",
                        mex.executor.id, backing_executor
                    ))
                })?;
                if backing.unit_id != mex.executor.unit_id {
                    return Err(ManifestError::Structural(format!(
                        "CachedX0 '{}' y backing '{}' pertenecen a unidades distintas",
                        mex.executor.id, backing_executor
                    )));
                }
                if backing.class == ExecutorClass::X0Cache {
                    return Err(ManifestError::Structural(format!(
                        "CachedX0 '{}' no puede respaldarse en otro X0Cache '{}'",
                        mex.executor.id, backing_executor
                    )));
                }
            }
        }

        for cascade in &self.cascades {
            let primary = registry.executor(&cascade.primary).ok_or_else(|| {
                ManifestError::Structural(format!(
                    "cascada '{}' referencia primary inexistente '{}'",
                    cascade.id, cascade.primary
                ))
            })?;
            let fallback = registry.executor(&cascade.fallback).ok_or_else(|| {
                ManifestError::Structural(format!(
                    "cascada '{}' referencia fallback inexistente '{}'",
                    cascade.id, cascade.fallback
                ))
            })?;
            if primary.unit_id != cascade.unit_id || fallback.unit_id != cascade.unit_id {
                return Err(ManifestError::Structural(format!(
                    "cascada '{}' mezcla ejecutores de otra unidad",
                    cascade.id
                )));
            }
            if cascade.primary == cascade.fallback {
                return Err(ManifestError::Structural(format!(
                    "cascada '{}' usa el mismo ejecutor como primary y fallback",
                    cascade.id
                )));
            }
        }

        for reuse in &self.reuse_specs {
            let backing = registry.executor(&reuse.backing_executor).ok_or_else(|| {
                ManifestError::Structural(format!(
                    "reuse_spec '{}' referencia backing_executor inexistente '{}'",
                    reuse.id, reuse.backing_executor
                ))
            })?;
            if backing.unit_id != reuse.unit_id {
                return Err(ManifestError::Structural(format!(
                    "reuse_spec '{}' referencia backing_executor de otra unidad",
                    reuse.id
                )));
            }
        }
        Ok(())
    }

    /// Busca la entrada [`ManifestExecutor`] correspondiente a `executor_id`.
    #[must_use]
    pub fn manifest_executor(&self, executor_id: &ExecutorId) -> Option<&ManifestExecutor> {
        self.executors
            .iter()
            .find(|mex| &mex.executor.id == executor_id)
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

fn normalize_rel_key(rel_path: &str) -> String {
    rel_path
        .replace('\\', "/")
        .trim_start_matches("./")
        .to_string()
}

fn looks_like_local_executable_artifact(skill_dir: &Path, token: &str) -> bool {
    if token.is_empty() || token.starts_with('-') {
        return false;
    }
    let lower = token.to_ascii_lowercase();
    let has_script_ext = [
        ".py", ".sh", ".ps1", ".js", ".ts", ".rb", ".bat", ".cmd", ".exe", ".wasm",
    ]
    .iter()
    .any(|ext| lower.ends_with(ext));
    if has_script_ext {
        return true;
    }
    let p = Path::new(token);
    if !p.is_absolute()
        && !p
            .components()
            .any(|c| matches!(c, Component::ParentDir | Component::Prefix(_)))
    {
        return skill_dir.join(p).is_file();
    }
    false
}

fn verify_executor_artifacts(
    skill_dir: &Path,
    mex: &ManifestExecutor,
) -> Result<(), ManifestError> {
    let mut verified_paths = BTreeSet::new();
    for art in &mex.artifacts {
        verify_file_sha256(skill_dir, &art.path, &art.sha256)?;
        verified_paths.insert(normalize_rel_key(&art.path));
    }

    match &mex.adapter {
        ExecutorAdapterSpec::SkillProgramX1 { program_path, .. } => {
            let norm = normalize_rel_key(program_path);
            if !verified_paths.contains(&norm) {
                return Err(ManifestError::UnverifiedAdapterArtifact {
                    executor_id: mex.executor.id.clone(),
                    path: program_path.clone(),
                });
            }
        }
        ExecutorAdapterSpec::Subprocess { command, args, .. } => {
            let mut candidate_tokens = Vec::with_capacity(1 + args.len());
            candidate_tokens.push(command.as_str());
            for a in args {
                candidate_tokens.push(a.as_str());
            }
            for token in candidate_tokens {
                if looks_like_local_executable_artifact(skill_dir, token) {
                    let norm = normalize_rel_key(token);
                    if !verified_paths.contains(&norm) {
                        return Err(ManifestError::UnverifiedAdapterArtifact {
                            executor_id: mex.executor.id.clone(),
                            path: token.to_string(),
                        });
                    }
                }
            }
        }
        ExecutorAdapterSpec::CachedX0 { .. }
        | ExecutorAdapterSpec::Llm { .. }
        | ExecutorAdapterSpec::AgentX5 { .. } => {}
    }
    Ok(())
}

/// Resuelve `rel_path` dentro de `skill_dir`, rechazando rutas absolutas, `..`, prefijos de
/// Windows y enlaces simbólicos/junctions cuyo destino real escape de `skill_dir`.
///
/// # Errors
/// Devuelve [`ManifestError::UnsafeArtifactPath`] o [`ManifestError::Io`].
pub fn resolve_safe_path(skill_dir: &Path, rel_path: &str) -> Result<PathBuf, ManifestError> {
    let p = Path::new(rel_path);
    if rel_path.trim().is_empty()
        || p.is_absolute()
        || p.components().any(|c| {
            matches!(
                c,
                Component::ParentDir | Component::RootDir | Component::Prefix(_)
            )
        })
    {
        return Err(ManifestError::UnsafeArtifactPath(rel_path.to_string()));
    }

    let canon_dir = fs::canonicalize(skill_dir)
        .map_err(|e| ManifestError::Io(format!("{}: {e}", skill_dir.display())))?;
    let candidate = skill_dir.join(p);
    let canon_file = fs::canonicalize(&candidate)
        .map_err(|e| ManifestError::Io(format!("{}: {e}", candidate.display())))?;

    if !canon_file.starts_with(&canon_dir) {
        return Err(ManifestError::UnsafeArtifactPath(format!(
            "{rel_path} (resuelve fuera del directorio autorizado)"
        )));
    }
    if !canon_file.is_file() {
        return Err(ManifestError::UnsafeArtifactPath(format!(
            "{rel_path} (no es un fichero regular)"
        )));
    }
    Ok(canon_file)
}

/// Re-verifica la ruta segura y el SHA-256 de un artefacto justo antes de utilizarlo en runtime.
///
/// # Errors
/// Devuelve [`ManifestError`] si la ruta escapa del directorio o cambió su contenido.
pub fn verify_artifact_before_use(
    skill_dir: &Path,
    artifact: &ArtifactRef,
) -> Result<PathBuf, ManifestError> {
    verify_file_sha256(skill_dir, &artifact.path, &artifact.sha256)
}

fn verify_file_sha256(
    skill_dir: &Path,
    rel_path: &str,
    expected_sha: &str,
) -> Result<PathBuf, ManifestError> {
    let canon_file = resolve_safe_path(skill_dir, rel_path)?;
    let bytes = fs::read(&canon_file)
        .map_err(|e| ManifestError::Io(format!("{}: {e}", canon_file.display())))?;
    let actual = sha256::hex(&bytes);
    if actual != expected_sha {
        return Err(ManifestError::IntegrityMismatch {
            path: rel_path.to_string(),
            expected: expected_sha.to_string(),
            actual,
        });
    }
    Ok(canon_file)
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

/// Política confiable del runtime (separada del manifiesto; C4.01-R1 B).
///
/// Un manifiesto declara requisitos, pero solo [`RuntimePolicy`] determina qué efectos,
/// verificadores, aislamiento y ejecución de subprocesos están realmente concedidos.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RuntimePolicy {
    /// Conjunto de efectos realmente autorizados por el usuario/runtime.
    pub granted_effects: BTreeSet<Effect>,
    /// Verificadores contractuales realmente autorizados por el runtime.
    pub authorized_verifiers: BTreeSet<String>,
    /// Capacidad técnica de prevención disponible en el entorno actual.
    pub isolation: IsolationCapability,
    /// Si es `false` (por defecto), ningún adaptador `Subprocess` se admite sin `ContainerIsolated`.
    #[serde(default)]
    pub allow_unisolated_subprocess: bool,
    /// Ámbito de acceso (`principal_scope`) autorizado en esta sesión.
    pub principal_scope: BTreeMap<String, String>,
}

/// Incumplimiento de política detectado al autorizar un manifiesto o candidato.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PolicyViolation {
    /// El manifiesto o ejecutor solicita un efecto que la política del runtime no concede.
    EffectNotGranted {
        /// Unidad o ejecutor solicitante.
        subject: String,
        /// Efecto denegado.
        effect: Effect,
    },
    /// El manifiesto solicita un verificador no autorizado por el runtime.
    VerifierNotAuthorized(String),
    /// Se exige aislamiento estricto (`Enforced` o `requires_isolation`) sin `ContainerIsolated`.
    IsolationInsufficient {
        /// Unidad o ejecutor afectado.
        subject: String,
    },
    /// Un subproceso no aislado fue denegado porque `allow_unisolated_subprocess == false`.
    UnisolatedSubprocessDenied {
        /// Ejecutor denegado.
        executor_id: ExecutorId,
    },
    /// Una unidad se quedó sin ningún ejecutor admisible tras filtrar por política.
    NoAdmissibleExecutor {
        /// Unidad sin ejecutores admisibles.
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
            Self::IsolationInsufficient { subject } => write!(
                f,
                "'{subject}' exige aislamiento efectivo (ContainerIsolated) no disponible en este entorno"
            ),
            Self::UnisolatedSubprocessDenied { executor_id } => write!(
                f,
                "subproceso no aislado '{executor_id}' denegado por RuntimePolicy"
            ),
            Self::NoAdmissibleExecutor { unit_id } => write!(
                f,
                "la unidad '{unit_id}' no conserva ningún ejecutor admisible bajo RuntimePolicy"
            ),
        }
    }
}

impl std::error::Error for PolicyViolation {}

/// Vista filtrada de un manifiesto tras aplicar [`RuntimePolicy`] (C4.01-R1 B).
///
/// Permite que el optimizador elija alternativas locales admisibles cuando otro candidato
/// (p. ej. un LLM con `Effect::Network`) ha sido filtrado por la política.
#[derive(Debug, Clone)]
pub struct AuthorizedManifestView {
    /// Registro conteniendo únicamente los ejecutores autorizados.
    pub registry: CapabilityRegistry,
    /// Conjunto de ejecutores admitidos.
    pub admissible_executors: BTreeSet<ExecutorId>,
    /// Ejecutores filtrados junto con sus violaciones de política.
    pub excluded_executors: Vec<(ExecutorId, Vec<PolicyViolation>)>,
    /// Cascadas que siguen siendo válidas tras el filtrado.
    pub admissible_cascades: Vec<CascadeSpec>,
    /// Políticas de reutilización que siguen siendo válidas tras el filtrado.
    pub admissible_reuse_specs: Vec<ReuseSpec>,
}

impl RuntimePolicy {
    /// Evalúa qué violaciones presenta un ejecutor candidato frente a esta política.
    #[must_use]
    pub fn check_executor_candidate(&self, mex: &ManifestExecutor) -> Vec<PolicyViolation> {
        let mut violations = Vec::new();
        for eff in &mex.executor.profile.effects_potential {
            if !self.granted_effects.contains(eff) {
                violations.push(PolicyViolation::EffectNotGranted {
                    subject: format!("executor:{}", mex.executor.id),
                    effect: *eff,
                });
            }
        }
        if let ExecutorAdapterSpec::Subprocess {
            requires_isolation, ..
        } = &mex.adapter
        {
            if *requires_isolation && self.isolation < IsolationCapability::ContainerIsolated {
                violations.push(PolicyViolation::IsolationInsufficient {
                    subject: format!("executor:{}", mex.executor.id),
                });
            } else if self.isolation < IsolationCapability::ContainerIsolated
                && !self.allow_unisolated_subprocess
            {
                violations.push(PolicyViolation::UnisolatedSubprocessDenied {
                    executor_id: mex.executor.id.clone(),
                });
            }
        }
        violations
    }

    /// Filtra ejecutores no autorizados sin rechazar innecesariamente la habilidad completa cuando
    /// cada unidad conserva al menos una alternativa admisible (C4.01-R1 B).
    ///
    /// # Errors
    /// Devuelve violaciones bloqueantes si falla un verificador obligatorio, si una unidad exige
    /// `EffectEnforcement::Enforced` sin `ContainerIsolated` o si alguna unidad queda sin candidatos.
    pub fn authorize_and_filter(
        &self,
        manifest: &SkillManifest,
    ) -> Result<AuthorizedManifestView, Vec<PolicyViolation>> {
        let mut blocking = Vec::new();

        for vid in &manifest.requested_verifiers {
            if !self.authorized_verifiers.contains(vid) {
                blocking.push(PolicyViolation::VerifierNotAuthorized(vid.clone()));
            }
        }

        let mut registry = CapabilityRegistry::new();
        for unit in &manifest.units {
            if unit.contract.required_enforcement == EffectEnforcement::Enforced
                && self.isolation < IsolationCapability::ContainerIsolated
            {
                blocking.push(PolicyViolation::IsolationInsufficient {
                    subject: format!("unit:{}", unit.id),
                });
            }
            if let Err(e) = registry.register_unit(unit.clone()) {
                blocking.push(PolicyViolation::IsolationInsufficient {
                    subject: format!("unit:{}: {e}", unit.id),
                });
            }
        }

        let mut admissible_executors = BTreeSet::new();
        let mut excluded_executors = Vec::new();
        for mex in &manifest.executors {
            let v = self.check_executor_candidate(mex);
            if v.is_empty() {
                if registry.register_executor(mex.executor.clone()).is_ok() {
                    admissible_executors.insert(mex.executor.id.clone());
                }
            } else {
                excluded_executors.push((mex.executor.id.clone(), v));
            }
        }

        for unit in &manifest.units {
            let count = registry.executors_for(&unit.id).len();
            if count == 0 {
                blocking.push(PolicyViolation::NoAdmissibleExecutor {
                    unit_id: unit.id.clone(),
                });
            }
        }

        if !blocking.is_empty() {
            return Err(blocking);
        }

        let admissible_cascades = manifest
            .cascades
            .iter()
            .filter(|c| {
                admissible_executors.contains(&c.primary)
                    && admissible_executors.contains(&c.fallback)
            })
            .cloned()
            .collect();
        let admissible_reuse_specs = manifest
            .reuse_specs
            .iter()
            .filter(|r| admissible_executors.contains(&r.backing_executor))
            .cloned()
            .collect();

        Ok(AuthorizedManifestView {
            registry,
            admissible_executors,
            excluded_executors,
            admissible_cascades,
            admissible_reuse_specs,
        })
    }

    /// Comprobación estricta todo-o-nada de todos los requisitos declarados por `manifest`.
    ///
    /// # Errors
    /// Devuelve todas las violaciones encontradas en unidades, ejecutores o verificadores.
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
            {
                violations.push(PolicyViolation::IsolationInsufficient {
                    subject: format!("unit:{}", unit.id),
                });
            }
        }

        for mex in &manifest.executors {
            violations.extend(self.check_executor_candidate(mex));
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

/// Propiedades técnicas efectivamente impuestas por el adaptador/entorno (C4.01-R1 C).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct EnforcedProperties {
    /// El entorno impone técnicamente la restricción de red (`--network none` o filtro).
    pub network_enforced: bool,
    /// El entorno impone técnicamente las rutas de escritura permitidas (solo lectura fuera de ellas).
    pub fs_writes_enforced: bool,
    /// Las postcondiciones declaradas se comprueban efectivamente en runtime.
    pub runtime_postconditions_checked: bool,
}

/// Perfil empírico previamente medido y ligado al SHA-256 de un `SkillProgram` (C4.01-R1 C).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MeasuredProgramProfile {
    /// SHA-256 del `SkillProgram` sobre el que se midió este perfil.
    pub expected_program_sha256: String,
    /// Perfil empírico medido (calidad, cobertura, latencias p50/p95, costes y dominio).
    pub profile: ExecutorProfile,
}

/// Puente de contratos entre la IR de C1 (`SkillProgram`) y `CapabilityRegistry` (`Executor`).
///
/// Nunca fabrica cobertura determinista del 100 %, latencias ni costes inventados: recibe y
/// verifica un [`MeasuredProgramProfile`] ligado al artefacto y traduce con precisión los efectos
/// y el cumplimiento técnico real.
#[derive(Debug, Clone, Copy)]
pub struct ContractBridge;

impl ContractBridge {
    /// Convierte un [`SkillProgram`] congelado de C1 en un [`Executor`] de clase `X1Code`
    /// preservando su perfil empírico medido, traduciendo con precisión sus efectos y calculando
    /// su [`EffectEnforcement`] según las propiedades efectivamente impuestas.
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] si el perfil no corresponde a `program_sha256` o es inválido.
    pub fn skill_program_to_executor(
        program: &SkillProgram,
        program_sha256: &str,
        executor_id: ExecutorId,
        unit_id: UnitId,
        isolation: IsolationCapability,
        enforced: EnforcedProperties,
        measured: MeasuredProgramProfile,
    ) -> Result<Executor, ManifestError> {
        if measured.expected_program_sha256 != program_sha256 {
            return Err(ManifestError::IntegrityMismatch {
                path: format!("skill_program:{}", program.skill_id),
                expected: measured.expected_program_sha256,
                actual: program_sha256.to_string(),
            });
        }
        measured
            .profile
            .validate(&format!("c1_bridge:{}", executor_id.as_str()))
            .map_err(|e| ManifestError::Structural(e.to_string()))?;

        let effects = translate_c1_effects(program);
        let effect_enforcement = derive_c1_enforcement(program, &effects, isolation, enforced);

        let mut profile = measured.profile;
        profile.effects_potential = effects;
        profile.effect_enforcement = effect_enforcement;

        Ok(Executor {
            id: executor_id,
            unit_id,
            class: ExecutorClass::X1Code,
            description: format!("SkillProgram C1 ({})", program.skill_id),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile,
            context_plan: None,
        })
    }
}

fn translate_c1_effects(program: &SkillProgram) -> BTreeSet<Effect> {
    let mut effects = BTreeSet::new();
    let input_paths: BTreeSet<&str> = program
        .contract
        .inputs
        .iter()
        .map(|f| f.path.as_str())
        .chain(program.contract.allowed_reads.iter().map(String::as_str))
        .collect();
    let output_paths: BTreeSet<&str> = program
        .contract
        .outputs
        .iter()
        .map(|f| f.path.as_str())
        .collect();

    if !input_paths.is_empty() {
        effects.insert(Effect::ReadTask);
    }
    if !output_paths.is_empty() {
        effects.insert(Effect::WriteOutput);
    }
    for w in &program.contract.allowed_writes {
        let ws = w.as_str();
        if input_paths.contains(ws) {
            effects.insert(Effect::ModifyInput);
        } else if !output_paths.contains(ws) {
            effects.insert(Effect::ModifyAux);
        }
    }
    if program.contract.scratch_dir.is_some() {
        effects.insert(Effect::ModifyAux);
    }
    if program.contract.network != NetworkAccess::None {
        effects.insert(Effect::Network);
    }
    effects
}

fn derive_c1_enforcement(
    program: &SkillProgram,
    effects: &BTreeSet<Effect>,
    isolation: IsolationCapability,
    enforced: EnforcedProperties,
) -> EffectEnforcement {
    let has_writes = effects.iter().any(|e| {
        matches!(
            e,
            Effect::WriteOutput | Effect::ModifyInput | Effect::ModifyAux
        )
    });
    let has_runtime_post = program
        .contract
        .postconditions
        .iter()
        .any(|c| matches!(c.enforcement, Enforcement::RuntimeCheck { .. }));
    let post_satisfied = program.contract.postconditions.is_empty()
        || (has_runtime_post && enforced.runtime_postconditions_checked);

    let all_enforced = isolation == IsolationCapability::ContainerIsolated
        && enforced.network_enforced
        && (!has_writes || enforced.fs_writes_enforced)
        && post_satisfied;

    if all_enforced {
        EffectEnforcement::Enforced
    } else if has_runtime_post || enforced.fs_writes_enforced || enforced.network_enforced {
        EffectEnforcement::ObservedOnly
    } else {
        EffectEnforcement::Unverified
    }
}

/// Petición común de entrada para cualquier habilidad registrada en `skillc` (C4.01-R1 D).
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
    /// Calcula la huella SHA-256 semántica de la petición (entradas JSON, contenido real de
    /// ficheros, ámbito de permisos y texto), excluyendo `request_id` para permitir reutilización
    /// entre invocaciones semánticamente equivalentes (C4.03).
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Io`] si no puede leer algún fichero de entrada o
    /// [`ManifestError::Structural`] si falla la serialización.
    pub fn semantic_sha256(&self) -> Result<String, ManifestError> {
        #[derive(Serialize)]
        struct SemanticRequest<'a> {
            input_json: &'a Value,
            file_digests: BTreeMap<String, String>,
            principal_scope: &'a BTreeMap<String, String>,
            raw_text: &'a Option<String>,
        }

        let mut file_digests = BTreeMap::new();
        for (name, path) in &self.files {
            let bytes = fs::read(path)
                .map_err(|e| ManifestError::Io(format!("{}: {e}", path.display())))?;
            file_digests.insert(name.clone(), sha256::hex(&bytes));
        }

        let semantic = SemanticRequest {
            input_json: &self.input_json,
            file_digests,
            principal_scope: &self.principal_scope,
            raw_text: &self.raw_text,
        };
        let bytes =
            serde_json::to_vec(&semantic).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }

    /// Calcula la huella SHA-256 canónica de la petición incluyendo `request_id` y el **contenido real** de todos
    /// los ficheros en `self.files` (no solo sus rutas; C4.01-R1 D).
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Io`] si no puede leer algún fichero de entrada o
    /// [`ManifestError::Structural`] si falla la serialización.
    pub fn canonical_sha256(&self) -> Result<String, ManifestError> {
        #[derive(Serialize)]
        struct CanonicalRequest<'a> {
            request_id: &'a str,
            input_json: &'a Value,
            file_digests: BTreeMap<String, String>,
            principal_scope: &'a BTreeMap<String, String>,
            raw_text: &'a Option<String>,
        }

        let mut file_digests = BTreeMap::new();
        for (name, path) in &self.files {
            let bytes = fs::read(path)
                .map_err(|e| ManifestError::Io(format!("{}: {e}", path.display())))?;
            file_digests.insert(name.clone(), sha256::hex(&bytes));
        }

        let canonical = CanonicalRequest {
            request_id: &self.request_id,
            input_json: &self.input_json,
            file_digests,
            principal_scope: &self.principal_scope,
            raw_text: &self.raw_text,
        };
        let bytes =
            serde_json::to_vec(&canonical).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }
}

/// Restricciones concretas de planificación vinculadas al plan seleccionado.
#[derive(Debug, Clone, Copy, PartialEq, Serialize, Deserialize)]
pub struct PlanConstraintsDigestInput {
    /// Horizonte de ejecuciones previstas.
    pub horizon: u64,
    /// Calidad mínima global.
    pub min_quality: f64,
    /// Cobertura mínima global.
    pub min_coverage: f64,
    /// Presupuesto de latencia p95 opcional.
    pub max_latency_p95_ms: Option<u64>,
    /// Cuantil `z` de Wilson.
    pub confidence_z: f64,
}

impl PlanConstraintsDigestInput {
    /// Calcula la huella SHA-256 canónica de las restricciones de planificación.
    ///
    /// # Errors
    /// Devuelve [`ManifestError::Structural`] si falla la serialización.
    pub fn canonical_sha256(&self) -> Result<String, ManifestError> {
        let bytes =
            serde_json::to_vec(self).map_err(|e| ManifestError::Structural(e.to_string()))?;
        Ok(sha256::hex(&bytes))
    }
}

/// Vinculación criptográfica completa de un plan seleccionado (`skillc plan`) a sus condiciones
/// exactas (C4.01-R1 D).
///
/// Si cualquier componente cambia antes de `skillc execute`, el runtime debe revalidar, recalcular
/// o abstenerse.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PlanBinding {
    /// Identificador de la habilidad.
    pub skill_id: String,
    /// Versión del manifiesto.
    pub manifest_version: String,
    /// SHA-256 del manifiesto en el momento de planificar.
    pub manifest_sha256: String,
    /// Estrategia exacta seleccionada por unidad (incluyendo cascadas y cachés).
    pub selected_strategies: BTreeMap<UnitId, UnitStrategy>,
    /// Huella por cada ejecutor involucrado (`executor_id -> sha256(version + perfil + artefactos)`).
    pub executor_fingerprints: BTreeMap<ExecutorId, String>,
    /// SHA-256 de las restricciones concretas de planificación.
    pub constraints_sha256: String,
    /// SHA-256 de la [`RuntimePolicy`] vigente.
    pub policy_sha256: String,
    /// SHA-256 de la [`SkillRequest`] (incluyendo contenido de ficheros de entrada).
    pub request_sha256: String,
    /// Huella del estado externo pertinente en el momento de planificar.
    pub external_state_sha256: String,
}

impl PlanBinding {
    /// Construye un [`PlanBinding`] a partir de fuentes confiables (manifiesto verificado, política
    /// del runtime, petición con contenido de ficheros, restricciones y estrategia seleccionada).
    ///
    /// # Errors
    /// Devuelve [`ManifestError`] si falta algún ejecutor seleccionado o falla el cálculo de huellas.
    pub fn build(
        manifest: &SkillManifest,
        policy: &RuntimePolicy,
        request: &SkillRequest,
        constraints: PlanConstraintsDigestInput,
        selected_strategies: BTreeMap<UnitId, UnitStrategy>,
        external_state_sha256: String,
    ) -> Result<Self, ManifestError> {
        let mut referenced_ids = BTreeSet::new();
        for strategy in selected_strategies.values() {
            match strategy {
                UnitStrategy::Single { executor_id } => {
                    referenced_ids.insert(executor_id.clone());
                }
                UnitStrategy::Cascade {
                    primary, fallback, ..
                } => {
                    referenced_ids.insert(primary.clone());
                    referenced_ids.insert(fallback.clone());
                }
                UnitStrategy::Cached { backing, .. } => {
                    referenced_ids.insert(backing.clone());
                }
            }
        }

        let mut executor_fingerprints = BTreeMap::new();
        for eid in referenced_ids {
            let mex = manifest.manifest_executor(&eid).ok_or_else(|| {
                ManifestError::Structural(format!(
                    "la estrategia seleccionada referencia el ejecutor inexistente '{eid}'"
                ))
            })?;
            let bytes =
                serde_json::to_vec(mex).map_err(|e| ManifestError::Structural(e.to_string()))?;
            executor_fingerprints.insert(eid, sha256::hex(&bytes));
        }

        Ok(Self {
            skill_id: manifest.skill_id.clone(),
            manifest_version: manifest.manifest_version.clone(),
            manifest_sha256: manifest.canonical_sha256()?,
            selected_strategies,
            executor_fingerprints,
            constraints_sha256: constraints.canonical_sha256()?,
            policy_sha256: policy.canonical_sha256()?,
            request_sha256: request.canonical_sha256()?,
            external_state_sha256,
        })
    }

    /// Comprueba si el plan sigue siendo válido frente a las condiciones actuales antes de ejecutar.
    ///
    /// # Errors
    /// Devuelve el motivo exacto de obsolescencia si cambió algún componente vinculado.
    pub fn verify_current(&self, current: &Self) -> Result<(), String> {
        if self.manifest_sha256 != current.manifest_sha256 {
            return Err("el manifiesto cambió desde que se generó el plan".to_string());
        }
        if self.selected_strategies != current.selected_strategies {
            return Err("la estrategia seleccionada no coincide con el plan".to_string());
        }
        if self.executor_fingerprints != current.executor_fingerprints {
            return Err(
                "los perfiles, versiones o artefactos de los ejecutores cambiaron desde el plan"
                    .to_string(),
            );
        }
        if self.constraints_sha256 != current.constraints_sha256 {
            return Err("las restricciones de planificación cambiaron".to_string());
        }
        if self.policy_sha256 != current.policy_sha256 {
            return Err("la política del runtime cambió desde la planificación".to_string());
        }
        if self.request_sha256 != current.request_sha256 {
            return Err(
                "la petición de entrada (o el contenido de sus ficheros) cambió desde el plan"
                    .to_string(),
            );
        }
        if self.external_state_sha256 != current.external_state_sha256 {
            return Err("el estado externo cambió desde la planificación".to_string());
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::program::{
        ArtifactId, Condition, Contract, Environment, ExecutionStep, FileFormat, FileSpec,
        Interpreter, StepId,
    };
    use crate::registry::{
        CostModel, ExecutionContract, ProfileOrigin, ReliabilityEvidence, SampleEstimate,
    };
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

    fn sample_profile(effects: BTreeSet<Effect>) -> ExecutorProfile {
        ExecutorProfile {
            origin: ProfileOrigin::Measured,
            provenance: "dev-eval-v1".to_string(),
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
        }
    }

    fn sample_executor(
        unit_id: &str,
        exec_id: &str,
        effects: BTreeSet<Effect>,
        script_sha: String,
    ) -> ManifestExecutor {
        ManifestExecutor {
            executor: Executor {
                id: eid(exec_id),
                unit_id: uid(unit_id),
                class: ExecutorClass::X1Code,
                description: "codigo determinista".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: sample_profile(effects),
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Subprocess {
                command: "python3".to_string(),
                args: vec!["run.py".to_string()],
                requires_isolation: false,
            },
            artifacts: vec![ArtifactRef {
                path: "run.py".to_string(),
                sha256: script_sha,
            }],
        }
    }

    fn sample_manifest(skill_md_sha256: String, script_sha: String) -> SkillManifest {
        let effects = BTreeSet::from([Effect::ReadTask]);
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
            executors: vec![sample_executor("u1", "x1_demo", effects, script_sha)],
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
    fn manifest_load_and_verify_valid_and_rejects_tamper_traversal_and_unverified_script() {
        let dir = temp_dir("valid_and_tamper");
        let skill_md = b"# Demo Skill\n";
        let script = b"print('ok')\n";
        fs::write(dir.join("SKILL.md"), skill_md).expect("write SKILL.md");
        fs::write(dir.join("run.py"), script).expect("write run.py");
        let skill_sha = sha256::hex(skill_md);
        let script_sha = sha256::hex(script);

        let manifest = sample_manifest(skill_sha.clone(), script_sha.clone());
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&manifest).expect("serialize"),
        )
        .expect("write manifest");

        let (loaded, reg) = SkillManifest::load_and_verify(&dir).expect("valid manifest");
        assert_eq!(loaded.skill_id, "demo-skill");
        assert_eq!(reg.units().len(), 1);

        // Artefacto ejecutable sin checksum en artifacts debe rechazarse
        let mut missing_art = sample_manifest(skill_sha.clone(), script_sha.clone());
        missing_art.executors[0].artifacts.clear();
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&missing_art).expect("serialize"),
        )
        .expect("write");
        let err = SkillManifest::load_and_verify(&dir).expect_err("unverified script");
        assert!(matches!(
            err,
            ManifestError::UnverifiedAdapterArtifact { .. }
        ));

        // Alterar SKILL.md debe fallar por integridad
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&manifest).expect("serialize"),
        )
        .expect("restore manifest");
        fs::write(dir.join("SKILL.md"), b"# Tampered\n").expect("tamper SKILL.md");
        let err = SkillManifest::load_and_verify(&dir).expect_err("tampered SKILL.md");
        assert!(matches!(err, ManifestError::IntegrityMismatch { .. }));

        // Restaurar SKILL.md y probar versión no soportada + ruta traversal
        fs::write(dir.join("SKILL.md"), skill_md).expect("restore");
        let mut bad_ver = sample_manifest(skill_sha.clone(), script_sha.clone());
        bad_ver.manifest_version = "skillc-v99".to_string();
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&bad_ver).expect("serialize"),
        )
        .expect("write");
        assert!(matches!(
            SkillManifest::load_and_verify(&dir).expect_err("bad ver"),
            ManifestError::UnsupportedVersion(_)
        ));

        let mut bad_path = sample_manifest(skill_sha, script_sha);
        bad_path.executors[0].artifacts.push(ArtifactRef {
            path: "../secret.txt".to_string(),
            sha256: "00".to_string(),
        });
        fs::write(
            dir.join("skillc.manifest.json"),
            serde_json::to_vec_pretty(&bad_path).expect("serialize"),
        )
        .expect("write");
        assert!(matches!(
            SkillManifest::load_and_verify(&dir).expect_err("unsafe path"),
            ManifestError::UnsafeArtifactPath(_)
        ));

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn manifest_rejects_incompatible_adapter_class_and_escaping_symlink() {
        let dir = temp_dir("incompat_and_symlink");
        let outside_dir = temp_dir("outside_target");
        let skill_md = b"# Demo\n";
        let script = b"print(1)\n";
        fs::write(dir.join("SKILL.md"), skill_md).expect("write SKILL.md");
        fs::write(dir.join("run.py"), script).expect("write run.py");
        fs::write(outside_dir.join("secret.py"), b"secret").expect("write outside");

        let mut bad_class = sample_manifest(sha256::hex(skill_md), sha256::hex(script));
        bad_class.executors[0].executor.class = ExecutorClass::X3SmallLlm;
        let err = bad_class
            .validate_and_verify_files(&dir)
            .expect_err("X3SmallLlm con Subprocess debe rechazarse");
        assert!(matches!(err, ManifestError::IncompatibleAdapter { .. }));

        // Enlace simbólico (si el SO permite crearlo sin privilegios elevados, se prueba su rechazo)
        let link_path = dir.join("escape.py");
        #[cfg(unix)]
        let symlink_res = std::os::unix::fs::symlink(outside_dir.join("secret.py"), &link_path);
        #[cfg(windows)]
        let symlink_res =
            std::os::windows::fs::symlink_file(outside_dir.join("secret.py"), &link_path);

        if symlink_res.is_ok() {
            let err = resolve_safe_path(&dir, "escape.py")
                .expect_err("symlink fuera del directorio debe rechazarse");
            assert!(matches!(err, ManifestError::UnsafeArtifactPath(_)));
        }

        let _ = fs::remove_dir_all(&dir);
        let _ = fs::remove_dir_all(&outside_dir);
    }

    #[test]
    fn runtime_policy_filters_network_executor_while_keeping_local_alternative() {
        let mut manifest = sample_manifest("abc".to_string(), "def".to_string());
        // Unidad admite red o lectura; hay un ejecutor local (X2) y un LLM con red (X3)
        manifest.units[0] = sample_unit(
            "u1",
            BTreeSet::from([Effect::ReadTask, Effect::Network]),
            EffectEnforcement::ObservedOnly,
        );
        manifest.executors.push(ManifestExecutor {
            executor: Executor {
                id: eid("x3_net"),
                unit_id: uid("u1"),
                class: ExecutorClass::X3SmallLlm,
                description: "LLM remoto".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: sample_profile(BTreeSet::from([Effect::ReadTask, Effect::Network])),
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Llm {
                model_id: "haiku".to_string(),
                mode: ExecutionMode::Real,
                prompt_template: None,
            },
            artifacts: Vec::new(),
        });

        let policy_no_net = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::from(["schema_v1".to_string()]),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: true,
            principal_scope: BTreeMap::new(),
        };

        let view = policy_no_net
            .authorize_and_filter(&manifest)
            .expect("debe conservar la habilidad filtrando solo x3_net");
        assert!(view.admissible_executors.contains(&eid("x1_demo")));
        assert!(!view.admissible_executors.contains(&eid("x3_net")));
        assert_eq!(view.excluded_executors.len(), 1);

        // Si se prohíben subprocesos no aislados en DetectionOnly, x1_demo también se excluye y no quedan candidatos
        let strict_policy = RuntimePolicy {
            allow_unisolated_subprocess: false,
            ..policy_no_net
        };
        let errs = strict_policy
            .authorize_and_filter(&manifest)
            .expect_err("sin candidatos admisibles debe fallar");
        assert!(
            errs.iter()
                .any(|v| matches!(v, PolicyViolation::NoAdmissibleExecutor { .. }))
        );
    }

    #[test]
    fn runtime_policy_blocks_enforced_readonly_unit_without_isolation() {
        let mut manifest = sample_manifest("abc".to_string(), "def".to_string());
        manifest.units[0] = sample_unit(
            "u1",
            BTreeSet::from([Effect::ReadTask]),
            EffectEnforcement::Enforced,
        );
        let policy = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::from(["schema_v1".to_string()]),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: true,
            principal_scope: BTreeMap::new(),
        };
        let errs = policy
            .authorize_and_filter(&manifest)
            .expect_err("Enforced incluso en solo lectura exige ContainerIsolated");
        assert!(
            errs.iter()
                .any(|v| matches!(v, PolicyViolation::IsolationInsufficient { .. }))
        );
    }

    fn sample_c1_program() -> SkillProgram {
        SkillProgram {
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
        }
    }

    #[test]
    fn contract_bridge_translates_effects_precisely_and_preserves_measured_profile() {
        let program = sample_c1_program();

        let measured = MeasuredProgramProfile {
            expected_program_sha256: "sha_prog_1".to_string(),
            profile: sample_profile(BTreeSet::new()),
        };

        // SHA-256 distinto debe rechazarse
        assert!(matches!(
            ContractBridge::skill_program_to_executor(
                &program,
                "sha_wrong",
                eid("c1_x1"),
                uid("u_c1"),
                IsolationCapability::ContainerIsolated,
                EnforcedProperties {
                    network_enforced: true,
                    fs_writes_enforced: true,
                    runtime_postconditions_checked: true,
                },
                measured.clone(),
            ),
            Err(ManifestError::IntegrityMismatch { .. })
        ));

        // ContainerIsolated SIN fs_writes_enforced NO debe producir EffectEnforcement::Enforced
        let exec_partial = ContractBridge::skill_program_to_executor(
            &program,
            "sha_prog_1",
            eid("c1_x1"),
            uid("u_c1"),
            IsolationCapability::ContainerIsolated,
            EnforcedProperties {
                network_enforced: true,
                fs_writes_enforced: false,
                runtime_postconditions_checked: true,
            },
            measured.clone(),
        )
        .expect("bridge ok");
        assert!(
            exec_partial
                .profile
                .effects_potential
                .contains(&Effect::ReadTask)
        );
        assert!(
            exec_partial
                .profile
                .effects_potential
                .contains(&Effect::WriteOutput)
        );
        // allowed_writes contiene SOLO out.json (salida declarada), NO debe añadir ModifyAux ni ModifyInput
        assert!(
            !exec_partial
                .profile
                .effects_potential
                .contains(&Effect::ModifyAux)
        );
        assert!(
            !exec_partial
                .profile
                .effects_potential
                .contains(&Effect::ModifyInput)
        );
        assert_eq!(
            exec_partial.profile.effect_enforcement,
            EffectEnforcement::ObservedOnly
        );
        // Conserva latencias y cobertura empíricas medidas (sin inventar 100 % determinista ni 500/1500 ms)
        assert_eq!(exec_partial.profile.latency_p50_ms, 10);
        assert_eq!(exec_partial.profile.latency_p95_ms, 20);
        assert!(matches!(
            exec_partial.profile.coverage,
            ReliabilityEvidence::Empirical(_)
        ));
    }

    #[test]
    fn skill_request_and_plan_binding_detect_input_file_content_change_with_same_path() {
        let dir = temp_dir("req_content_change");
        let invoice_path = dir.join("invoice.txt");
        fs::write(&invoice_path, b"total=100").expect("write v1");

        let manifest = sample_manifest("msha".to_string(), "ssha".to_string());
        let policy = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::from(["schema_v1".to_string()]),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: true,
            principal_scope: BTreeMap::new(),
        };
        let req = SkillRequest {
            request_id: "req-1".to_string(),
            input_json: serde_json::json!({"currency": "EUR"}),
            files: BTreeMap::from([("invoice".to_string(), invoice_path.clone())]),
            principal_scope: BTreeMap::new(),
            raw_text: None,
        };
        let constraints = PlanConstraintsDigestInput {
            horizon: 100,
            min_quality: 0.90,
            min_coverage: 0.90,
            max_latency_p95_ms: Some(1000),
            confidence_z: 1.96,
        };
        let strategies = BTreeMap::from([(
            uid("u1"),
            UnitStrategy::Single {
                executor_id: eid("x1_demo"),
            },
        )]);

        let plan_v1 = PlanBinding::build(
            &manifest,
            &policy,
            &req,
            constraints,
            strategies.clone(),
            "ext-1".to_string(),
        )
        .expect("plan v1");

        // Cambiar el contenido del fichero manteniendo exactamente la misma ruta y nombre
        fs::write(&invoice_path, b"total=999").expect("write v2");
        let plan_v2 = PlanBinding::build(
            &manifest,
            &policy,
            &req,
            constraints,
            strategies,
            "ext-1".to_string(),
        )
        .expect("plan v2");

        assert_ne!(plan_v1.request_sha256, plan_v2.request_sha256);
        assert!(plan_v1.verify_current(&plan_v2).is_err());

        let _ = fs::remove_dir_all(&dir);
    }
}
