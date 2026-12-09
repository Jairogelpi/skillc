//! Interfaz común [`UnitExecutorAdapter`] y adaptadores base (`X1`–`X5`) para el runtime
//! integrado de `skillc` (C4.04).
//!
//! Reglas de seguridad y fiabilidad:
//! - Si `policy.isolation == ContainerIsolated`, ningún adaptador ejecuta `Command::new` en el
//!   host: delega en un runner de contenedor real (`DockerC1RuntimeRunner` vía `skillc-run`, o
//!   `IsolatedSubprocessRunner`) o devuelve [`AdapterError::Unavailable`].
//! - El timeout de subprocesos (`run_child_with_timeout`) escribe `stdin` y drena `stdout`/`stderr`
//!   en hilos concurrentes para evitar interbloqueos por llenado de buffers de tubería. Al expirar
//!   el plazo mata el proceso hijo directo (`child.kill()` + `child.wait()`); nótese que en
//!   sistemas sin grupos de procesos/Job Objects, los procesos descendientes huérfanos podrían no
//!   terminarse automáticamente (en C1 esto lo resuelve el contenedor Docker `--rm`).
//! - Todo artefacto declarado se re-verifica con SHA-256 justo antes de ejecutarse.
//! - Las reproducciones (`LlmAdapter` `Replayed`) se vinculan estrictamente por defecto a unidad,
//!   ejecutor, versión, huella semántica de entrada, `ContextPlan` y ámbito de permisos.

use std::collections::BTreeMap;
use std::fs;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::compiler::sha256;
use crate::manifest::{
    ExecutionMode, ExecutorAdapterSpec, IsolationCapability, ManifestError, ManifestExecutor,
    RuntimePolicy, SkillRequest, verify_artifact_before_use,
};
use crate::program::SkillProgram;
use crate::registry::{Effect, EffectEnforcement, ExecutionUnit, ExecutorId, UnitId};
use crate::runtime::{RunRecord, Status as C1Status};
use crate::state::EffectsAuditSummary;

/// Timeout por defecto (milisegundos) para subprocesos locales (30 s).
pub const DEFAULT_SUBPROCESS_TIMEOUT_MS: u64 = 30_000;

/// Contexto efectivamente materializado para una unidad tras aplicar `ContextPlan` y filtrar
/// únicamente las dependencias declaradas en `unit.depends_on` (C4.03/C4.04).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct MaterializedContext {
    /// Identificador del `ContextPlan` aplicado (`None` si no hay proyección declarada).
    pub plan_id: Option<String>,
    /// Entradas JSON proyectadas (excluyendo campos marcados en `excluded_deps`).
    pub included_inputs: Value,
    /// Huellas de estado externo permitidas para esta unidad/plan.
    pub included_external_state: BTreeMap<String, String>,
    /// Salidas aguas arriba filtradas exclusivamente a `unit.depends_on`.
    pub included_upstream: BTreeMap<UnitId, String>,
    /// Claves/dependencias excluidas por el `ContextPlan`.
    pub omitted_keys: Vec<String>,
}

/// Entrada estructurada que recibe cualquier [`UnitExecutorAdapter`].
#[derive(Debug)]
pub struct UnitExecutionInput<'a> {
    /// Directorio raíz verificado de la habilidad.
    pub skill_dir: &'a Path,
    /// Unidad de ejecución objetivo.
    pub unit: &'a ExecutionUnit,
    /// Entrada del manifiesto (perfil, adaptador y artefactos verificables).
    pub manifest_executor: &'a ManifestExecutor,
    /// Petición de usuario actual.
    pub request: &'a SkillRequest,
    /// Huella semántica de la petición (sin `request_id`).
    pub semantic_request_sha256: &'a str,
    /// Contexto materializado (proyección `ContextPlan` + `depends_on` autorizados).
    pub context: MaterializedContext,
    /// Política confiable vigente del runtime.
    pub policy: &'a RuntimePolicy,
}

/// Salida y telemetría real devuelta por un [`UnitExecutorAdapter`].
#[derive(Debug, Clone, PartialEq)]
pub struct UnitExecutionOutput {
    /// Resultado serializado (texto o JSON).
    pub payload: String,
    /// Modo real de ejecución (`Real`, `Simulated`, `Replayed`, `Unconfigured`).
    pub mode: ExecutionMode,
    /// Tokens realmente incurridos en **esta** ejecución (`0` para local, caché o reproducción).
    pub tokens_used: u64,
    /// Tokens históricos registrados en una respuesta reproducida (`Replayed`).
    pub historical_replayed_tokens: u64,
    /// Coste real incurrido en USD en **esta** ejecución (`0.0` para local, caché o reproducción).
    pub cost_usd: f64,
    /// Coste histórico en USD registrado en una respuesta reproducida (`Replayed`).
    pub historical_replayed_usd: f64,
    /// Latencia medida en milisegundos.
    pub latency_ms: u64,
    /// Indica si la salida provino directamente de la caché exacta `X0`.
    pub cache_hit: bool,
    /// Auditoría de efectos opcional provista por el adaptador (p. ej. `skillc-run` de C1).
    pub effects_audit: Option<EffectsAuditSummary>,
    /// Notas diagnósticas para `explain`.
    pub notes: Vec<String>,
}

/// Error devuelto por un adaptador de ejecución.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum AdapterError {
    /// El adaptador no está configurado o disponible → abstención explícita.
    Unavailable(String),
    /// La política del runtime impide ejecutar este adaptador en el entorno actual.
    PolicyDenied(String),
    /// Falló la re-verificación de integridad SHA-256 de un artefacto antes de ejecutar.
    IntegrityFailed(ManifestError),
    /// Se detectaron efectos fuera del contrato (p. ej. `Status::EffectsViolation` de `skillc-run`).
    EffectsViolation(String),
    /// Error durante la ejecución del adaptador o subproceso.
    ExecutionFailed(String),
    /// Se agotó el presupuesto temporal efectivo.
    Timeout(String),
}

impl std::fmt::Display for AdapterError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Unavailable(m) => write!(f, "adaptador no disponible: {m}"),
            Self::PolicyDenied(m) => write!(f, "ejecución denegada por RuntimePolicy: {m}"),
            Self::IntegrityFailed(e) => write!(f, "integridad de artefacto fallida: {e}"),
            Self::EffectsViolation(m) => write!(f, "infracción de efectos detectada: {m}"),
            Self::ExecutionFailed(m) => write!(f, "fallo de ejecución en adaptador: {m}"),
            Self::Timeout(m) => write!(f, "tiempo de ejecución agotado: {m}"),
        }
    }
}

impl std::error::Error for AdapterError {}

/// Interfaz común que implementan todos los adaptadores de ejecutores (`X1`–`X5`).
pub trait UnitExecutorAdapter: Send + Sync {
    /// Nombre estable del adaptador (para diagnósticos).
    fn name(&self) -> &str;

    /// Indica si este adaptador soporta la especificación `spec`.
    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool;

    /// Indica si este adaptador está **efectivamente disponible** para ejecutar `mex` bajo
    /// `policy` y la petición actual (usado por el optimizador antes de seleccionar).
    fn is_available(
        &self,
        unit_id: &UnitId,
        semantic_key: &str,
        request_id: &str,
        mex: &ManifestExecutor,
        policy: &RuntimePolicy,
    ) -> bool;

    /// Ejecuta la unidad bajo la política vigente.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falta configuración, política, integridad, timeout o fallo.
    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Interfaz inyectable para ejecutar un [`SkillProgram`] de C1 dentro de su entorno aislado
/// (`skillc-run` + Docker de C1) o runner local explícito.
pub trait C1IsolatedRunner: Send + Sync {
    /// Indica si este runner proporciona aislamiento real de contenedor (`ContainerIsolated`).
    fn supports_container_isolation(&self) -> bool;

    /// Ejecuta un `SkillProgram` ya validado y verificado.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falla el contenedor, timeout, efectos o ejecución.
    fn run_program(
        &self,
        program: &SkillProgram,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Interfaz inyectable para ejecutar un `Subprocess` dentro de un contenedor aislado real
/// (`--network none`, sistema de ficheros acotado).
pub trait IsolatedSubprocessRunner: Send + Sync {
    /// Ejecuta `command args` dentro del entorno aislado con `timeout_ms`.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falla el contenedor o se agota el timeout.
    fn run_isolated(
        &self,
        command: &str,
        args: &[String],
        stdin_bytes: &[u8],
        input: &UnitExecutionInput<'_>,
        timeout_ms: u64,
    ) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Conexión real con el binario aislado original `skillc-run` de C1 (C4.04 §1).
///
/// Invoca la interfaz real de `skillc-run`:
/// `skillc-run --artifact <dir> --out <dir> --input <nombre>=<ruta> (--request <fichero> | --param k=v) [--timeout <s>] [--expect-manifest <sha256>]`
/// y lee `<out>/run.json` (`crate::runtime::RunRecord`) para comprobar estado, salidas y efectos.
#[derive(Debug, Clone)]
pub struct DockerC1RuntimeRunner {
    /// Ruta al binario `skillc-run` compilado.
    pub skillc_run_bin: PathBuf,
    /// Directorio del paquete congelado de C1 (p. ej. `data/raw/e1_c1/artifact/C1`).
    pub artifact_dir: PathBuf,
    /// SHA-256 esperado del `manifest.json` del paquete C1 (opcional).
    pub expect_manifest_sha256: Option<String>,
    /// Timeout máximo en segundos pasado a `--timeout`.
    pub timeout_secs: u64,
}

impl DockerC1RuntimeRunner {
    /// Construye la lista exacta de argumentos CLI para `skillc-run` (verificable en pruebas).
    #[must_use]
    pub fn build_cli_args(
        &self,
        out_dir: &Path,
        request_file: Option<&Path>,
        input: &UnitExecutionInput<'_>,
    ) -> Vec<String> {
        let mut args = vec![
            "--artifact".to_string(),
            self.artifact_dir.display().to_string(),
            "--out".to_string(),
            out_dir.display().to_string(),
            "--timeout".to_string(),
            self.timeout_secs.max(1).to_string(),
        ];
        if let Some(sha) = &self.expect_manifest_sha256 {
            args.push("--expect-manifest".to_string());
            args.push(sha.clone());
        }
        for (name, path) in &input.request.files {
            args.push("--input".to_string());
            args.push(format!("{name}={}", path.display()));
        }
        if let Some(req_file) = request_file {
            args.push("--request".to_string());
            args.push(req_file.display().to_string());
        } else if let Value::Object(map) = &input.context.included_inputs {
            for (k, v) in map {
                let val_str = match v {
                    Value::String(s) => s.clone(),
                    other => other.to_string(),
                };
                args.push("--param".to_string());
                args.push(format!("{k}={val_str}"));
            }
        }
        args
    }
}

impl DockerC1RuntimeRunner {
    fn verify_bundle_binding(
        &self,
        input: &UnitExecutionInput<'_>,
    ) -> Result<Option<String>, AdapterError> {
        let bundle_prog_path = self.artifact_dir.join("program.json");
        let bundle_prog_bytes = fs::read(&bundle_prog_path).map_err(|e| {
            AdapterError::ExecutionFailed(format!(
                "no se pudo leer program.json del paquete C1 ({}): {e}",
                bundle_prog_path.display()
            ))
        })?;
        let bundle_prog_sha = sha256::hex(&bundle_prog_bytes);
        let registered_prog_sha = input
            .manifest_executor
            .artifacts
            .iter()
            .find(|a| {
                if let ExecutorAdapterSpec::SkillProgramX1 { program_path, .. } =
                    &input.manifest_executor.adapter
                {
                    a.path.replace('\\', "/").trim_start_matches("./")
                        == program_path.replace('\\', "/").trim_start_matches("./")
                } else {
                    false
                }
            })
            .map(|a| a.sha256.as_str());
        if let Some(expected_prog_sha) = registered_prog_sha {
            if bundle_prog_sha != expected_prog_sha {
                return Err(AdapterError::IntegrityFailed(
                    ManifestError::IntegrityMismatch {
                        path: bundle_prog_path.display().to_string(),
                        expected: expected_prog_sha.to_string(),
                        actual: bundle_prog_sha,
                    },
                ));
            }
        }

        let effective_manifest_sha = self.expect_manifest_sha256.clone().or_else(|| {
            if let ExecutorAdapterSpec::SkillProgramX1 {
                expect_manifest_sha256,
                ..
            } = &input.manifest_executor.adapter
            {
                expect_manifest_sha256.clone()
            } else {
                None
            }
        });
        let bundle_manifest_path = self.artifact_dir.join("manifest.json");
        if bundle_manifest_path.exists() && effective_manifest_sha.is_none() {
            return Err(AdapterError::PolicyDenied(
                "el paquete C1 contiene manifest.json pero no se suministró expect_manifest_sha256"
                    .to_string(),
            ));
        }
        Ok(effective_manifest_sha)
    }
}

impl C1IsolatedRunner for DockerC1RuntimeRunner {
    fn supports_container_isolation(&self) -> bool {
        true
    }

    fn run_program(
        &self,
        program: &SkillProgram,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError> {
        if !self.skillc_run_bin.exists() {
            return Err(AdapterError::Unavailable(format!(
                "binario skillc-run no encontrado en {}",
                self.skillc_run_bin.display()
            )));
        }
        if !self.artifact_dir.exists() {
            return Err(AdapterError::Unavailable(format!(
                "paquete congelado C1 no encontrado en {}",
                self.artifact_dir.display()
            )));
        }

        // C4.06 §3.1: vincular criptográficamente el paquete C1 ejecutado con el programa registrado
        let effective_manifest_sha = self.verify_bundle_binding(input)?;

        let run_tmp = std::env::temp_dir().join(format!(
            "skillc_c1_run_{}_{}",
            std::process::id(),
            input.request.request_id.replace(['/', '\\', ':'], "_")
        ));
        let out_dir = run_tmp.join("out");
        let _ = fs::remove_dir_all(&run_tmp);
        fs::create_dir_all(&out_dir)
            .map_err(|e| AdapterError::ExecutionFailed(format!("al crear out_dir: {e}")))?;

        let req_file = if let Some(raw_text) = &input.request.raw_text {
            let p = run_tmp.join("request.txt");
            fs::write(&p, raw_text).map_err(|e| {
                AdapterError::ExecutionFailed(format!("al escribir request.txt: {e}"))
            })?;
            Some(p)
        } else {
            None
        };

        let mut effective_runner = self.clone();
        effective_runner.expect_manifest_sha256 = effective_manifest_sha;
        let cli_args = effective_runner.build_cli_args(&out_dir, req_file.as_deref(), input);
        let start = Instant::now();
        let mut cmd = Command::new(&self.skillc_run_bin);
        cmd.args(&cli_args);
        let timeout_ms = self.timeout_secs.saturating_mul(1000).saturating_add(5_000);
        let _ = run_child_with_timeout(&mut cmd, &[], timeout_ms, "skillc-run");
        let latency_ms = u64::try_from(start.elapsed().as_millis()).unwrap_or(u64::MAX);

        let run_json_path = out_dir.join("run.json");
        let run_raw = fs::read_to_string(&run_json_path).map_err(|e| {
            let _ = fs::remove_dir_all(&run_tmp);
            AdapterError::ExecutionFailed(format!(
                "skillc-run no generó {}: {e}",
                run_json_path.display()
            ))
        })?;
        let record: RunRecord = serde_json::from_str(&run_raw).map_err(|e| {
            let _ = fs::remove_dir_all(&run_tmp);
            AdapterError::ExecutionFailed(format!("run.json inválido: {e}"))
        })?;

        let audit = audit_from_c1_run(&record);
        let result = match record.status {
            C1Status::Completed => {
                let payload = read_primary_c1_output(&out_dir, program, &run_raw);
                Ok(UnitExecutionOutput {
                    payload,
                    mode: ExecutionMode::Real,
                    tokens_used: 0,
                    historical_replayed_tokens: 0,
                    cost_usd: 0.0,
                    historical_replayed_usd: 0.0,
                    latency_ms,
                    cache_hit: false,
                    effects_audit: Some(audit),
                    notes: vec![format!("skillc_run_c1:{}", program.skill_id)],
                })
            }
            C1Status::EffectsViolation => Err(AdapterError::EffectsViolation(format!(
                "skillc-run detectó infracción de efectos: {:?}",
                audit.violations
            ))),
            C1Status::Timeout => Err(AdapterError::Timeout(format!(
                "skillc-run agotó el tiempo ({} s)",
                self.timeout_secs
            ))),
            C1Status::Rejected
            | C1Status::RefusedArtifact
            | C1Status::RefusedEnvironment
            | C1Status::InvalidInput => Err(AdapterError::PolicyDenied(format!(
                "skillc-run rechazó la ejecución ({:?}): {:?}",
                record.status, record.rejection
            ))),
            C1Status::Failed | C1Status::RejectedByProgram => {
                Err(AdapterError::ExecutionFailed(format!(
                    "skillc-run terminó con {:?} (detail={:?})",
                    record.status, record.detail
                )))
            }
        };

        let _ = fs::remove_dir_all(&run_tmp);
        result
    }
}

fn read_primary_c1_output(
    out_dir: &Path,
    program: &SkillProgram,
    fallback_run_json: &str,
) -> String {
    for out_spec in &program.contract.outputs {
        let p = out_dir.join(&out_spec.path);
        if let Ok(content) = fs::read_to_string(&p) {
            return content.trim().to_string();
        }
    }
    fallback_run_json.to_string()
}

fn audit_from_c1_run(record: &RunRecord) -> EffectsAuditSummary {
    let mut violations = Vec::new();
    let mut observed = Vec::new();
    if let Some(eff) = &record.effects {
        observed.push(format!("written={:?}", eff.written));
        if !eff.unauthorized.is_empty() {
            violations.push(format!("unauthorized_writes={:?}", eff.unauthorized));
        }
        if !eff.modified_inputs.is_empty() {
            violations.push(format!("modified_inputs={:?}", eff.modified_inputs));
        }
        if !eff.deleted.is_empty() {
            violations.push(format!("deleted_files={:?}", eff.deleted));
        }
        if !eff.missing_outputs.is_empty() {
            violations.push(format!("missing_outputs={:?}", eff.missing_outputs));
        }
        if !eff.invalid_outputs.is_empty() {
            violations.push(format!("invalid_outputs={:?}", eff.invalid_outputs));
        }
    }
    let unchecked: Vec<String> = record
        .conditions
        .iter()
        .filter(|c| !matches!(c.verification, crate::runtime::Verification::ThisRun))
        .map(|c| format!("{}: {} ({:?})", c.id, c.statement, c.verification))
        .collect();

    EffectsAuditSummary {
        enforcement_level: EffectEnforcement::Enforced,
        prevented: vec![
            "container_network_none".to_string(),
            "container_readonly_rootfs".to_string(),
            "c1_bundle_sha256_verified".to_string(),
        ],
        observed,
        unchecked,
        violations,
    }
}

/// Runner determinista local para ejecutar artefactos [`SkillProgram`] de C1 en orden topológico
/// cuando `DetectionOnly + allow_unisolated_subprocess` está autorizado.
///
/// **Nunca** se declara como `ContainerIsolated` (`supports_container_isolation() == false`).
#[derive(Debug, Clone)]
pub struct LocalC1ProgramRunner {
    /// Intérprete Python local (p. ej. `"python"` o `"python3"`).
    pub python_bin: String,
    /// Timeout efectivo en milisegundos por paso.
    pub timeout_ms: u64,
}

impl Default for LocalC1ProgramRunner {
    fn default() -> Self {
        Self {
            python_bin: default_python_bin().to_string(),
            timeout_ms: DEFAULT_SUBPROCESS_TIMEOUT_MS,
        }
    }
}

impl C1IsolatedRunner for LocalC1ProgramRunner {
    fn supports_container_isolation(&self) -> bool {
        false
    }

    fn run_program(
        &self,
        program: &SkillProgram,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError> {
        if input.policy.isolation >= IsolationCapability::ContainerIsolated {
            return Err(AdapterError::Unavailable(
                "LocalC1ProgramRunner no provee aislamiento ContainerIsolated".to_string(),
            ));
        }
        if !input.policy.allow_unisolated_subprocess {
            return Err(AdapterError::PolicyDenied(
                "LocalC1ProgramRunner denegado (allow_unisolated_subprocess = false)".to_string(),
            ));
        }

        let order = program.execution_order().map_err(|errs| {
            AdapterError::ExecutionFailed(format!("orden de pasos C1 inválido: {errs:?}"))
        })?;
        let artifact_map: BTreeMap<_, _> = program.artifacts.iter().map(|a| (&a.id, a)).collect();
        let stdin_bytes = serde_json::to_vec(&input.context)
            .map_err(|e| AdapterError::ExecutionFailed(e.to_string()))?;

        let mut last_payload = String::new();
        let mut total_latency_ms = 0u64;
        for step in order {
            let art = artifact_map.get(&step.run).ok_or_else(|| {
                AdapterError::ExecutionFailed(format!("artefacto C1 inexistente: {}", step.run.0))
            })?;
            let script_path = input.skill_dir.join(&art.id.0);
            let mut cmd = Command::new(&self.python_bin);
            cmd.arg("-I").arg(&script_path).current_dir(input.skill_dir);
            let out = run_child_with_timeout(
                &mut cmd,
                &stdin_bytes,
                self.timeout_ms,
                &format!("c1_program:{}:{}", program.skill_id, step.id.0),
            )?;
            total_latency_ms = total_latency_ms.saturating_add(out.latency_ms);
            last_payload = out.payload;
        }

        Ok(UnitExecutionOutput {
            payload: last_payload,
            mode: ExecutionMode::Real,
            tokens_used: 0,
            historical_replayed_tokens: 0,
            cost_usd: 0.0,
            historical_replayed_usd: 0.0,
            latency_ms: total_latency_ms,
            cache_hit: false,
            effects_audit: None,
            notes: vec![format!("c1_local_program:{}", program.skill_id)],
        })
    }
}

/// Adaptador `X1Code` para artefactos compilados de C1 (`ExecutorAdapterSpec::SkillProgramX1`).
pub struct SkillProgramAdapter {
    runner: Option<Box<dyn C1IsolatedRunner>>,
}

impl std::fmt::Debug for SkillProgramAdapter {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SkillProgramAdapter")
            .field("runner_configured", &self.runner.is_some())
            .finish()
    }
}

impl SkillProgramAdapter {
    /// Crea un adaptador sin runner configurado (se abstendrá explícitamente).
    #[must_use]
    pub fn unconfigured() -> Self {
        Self { runner: None }
    }

    /// Crea un adaptador respaldado por un [`C1IsolatedRunner`].
    #[must_use]
    pub fn with_runner(runner: Box<dyn C1IsolatedRunner>) -> Self {
        Self {
            runner: Some(runner),
        }
    }
}

impl UnitExecutorAdapter for SkillProgramAdapter {
    fn name(&self) -> &'static str {
        "skill_program_x1"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::SkillProgramX1 { .. })
    }

    fn is_available(
        &self,
        _unit_id: &UnitId,
        _semantic_key: &str,
        _request_id: &str,
        mex: &ManifestExecutor,
        policy: &RuntimePolicy,
    ) -> bool {
        if !self.supports(&mex.adapter) {
            return false;
        }
        let Some(runner) = &self.runner else {
            return false;
        };
        if policy.isolation >= IsolationCapability::ContainerIsolated {
            runner.supports_container_isolation()
        } else {
            policy.allow_unisolated_subprocess
        }
    }

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::SkillProgramX1 {
            program_path,
            expect_manifest_sha256,
        } = &input.manifest_executor.adapter
        else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a SkillProgramX1".to_string(),
            ));
        };
        let _ = expect_manifest_sha256;

        let Some(runner) = &self.runner else {
            return Err(AdapterError::Unavailable(
                "no hay C1IsolatedRunner configurado para SkillProgramX1".to_string(),
            ));
        };

        if input.policy.isolation >= IsolationCapability::ContainerIsolated
            && !runner.supports_container_isolation()
        {
            return Err(AdapterError::Unavailable(
                "ContainerIsolated exigido pero el C1IsolatedRunner configurado no provee contenedor"
                    .to_string(),
            ));
        }
        if input.policy.isolation < IsolationCapability::ContainerIsolated
            && !input.policy.allow_unisolated_subprocess
        {
            return Err(AdapterError::PolicyDenied(
                "SkillProgramX1 requiere ContainerIsolated o allow_unisolated_subprocess"
                    .to_string(),
            ));
        }

        let prog_file =
            verify_skill_program_artifacts(input.skill_dir, input.manifest_executor, program_path)?;
        let raw = fs::read_to_string(&prog_file)
            .map_err(|e| AdapterError::ExecutionFailed(format!("{}: {e}", prog_file.display())))?;
        let program: SkillProgram = serde_json::from_str(&raw)
            .map_err(|e| AdapterError::ExecutionFailed(format!("SkillProgram inválido: {e}")))?;
        program
            .validate()
            .map_err(|errs| AdapterError::ExecutionFailed(format!("IR C1 inválida: {errs:?}")))?;

        runner.run_program(&program, input)
    }
}

fn verify_skill_program_artifacts(
    skill_dir: &Path,
    mex: &ManifestExecutor,
    program_path: &str,
) -> Result<PathBuf, AdapterError> {
    let mut verified_program_path = None;
    let target_norm = program_path
        .replace('\\', "/")
        .trim_start_matches("./")
        .to_string();
    for art in &mex.artifacts {
        let resolved =
            verify_artifact_before_use(skill_dir, art).map_err(AdapterError::IntegrityFailed)?;
        if art.path.replace('\\', "/").trim_start_matches("./") == target_norm {
            verified_program_path = Some(resolved);
        }
    }
    verified_program_path.ok_or_else(|| {
        AdapterError::IntegrityFailed(ManifestError::UnverifiedAdapterArtifact {
            executor_id: mex.executor.id.clone(),
            path: program_path.to_string(),
        })
    })
}

/// Adaptador `X1Code`/`X2LocalModel` para subprocesos declarados en el manifiesto.
pub struct SubprocessAdapter {
    timeout_ms: u64,
    isolated_runner: Option<Box<dyn IsolatedSubprocessRunner>>,
}

impl std::fmt::Debug for SubprocessAdapter {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("SubprocessAdapter")
            .field("timeout_ms", &self.timeout_ms)
            .field(
                "isolated_runner_configured",
                &self.isolated_runner.is_some(),
            )
            .finish()
    }
}

impl Default for SubprocessAdapter {
    fn default() -> Self {
        Self {
            timeout_ms: DEFAULT_SUBPROCESS_TIMEOUT_MS,
            isolated_runner: None,
        }
    }
}

impl SubprocessAdapter {
    /// Crea un `SubprocessAdapter` con timeout por defecto (30 s) y sin runner de contenedor.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Configura el timeout efectivo en milisegundos.
    #[must_use]
    pub const fn with_timeout_ms(mut self, timeout_ms: u64) -> Self {
        self.timeout_ms = timeout_ms;
        self
    }

    /// Configura el runner de contenedor aislado para `IsolationCapability::ContainerIsolated`.
    #[must_use]
    pub fn with_isolated_runner(mut self, runner: Box<dyn IsolatedSubprocessRunner>) -> Self {
        self.isolated_runner = Some(runner);
        self
    }
}

impl UnitExecutorAdapter for SubprocessAdapter {
    fn name(&self) -> &'static str {
        "subprocess"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::Subprocess { .. })
    }

    fn is_available(
        &self,
        _unit_id: &UnitId,
        _semantic_key: &str,
        _request_id: &str,
        mex: &ManifestExecutor,
        policy: &RuntimePolicy,
    ) -> bool {
        let ExecutorAdapterSpec::Subprocess {
            requires_isolation, ..
        } = &mex.adapter
        else {
            return false;
        };
        if policy.isolation >= IsolationCapability::ContainerIsolated {
            self.isolated_runner.is_some()
        } else {
            !*requires_isolation && policy.allow_unisolated_subprocess
        }
    }

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::Subprocess {
            command,
            args,
            requires_isolation,
        } = &input.manifest_executor.adapter
        else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a Subprocess".to_string(),
            ));
        };

        for art in &input.manifest_executor.artifacts {
            verify_artifact_before_use(input.skill_dir, art)
                .map_err(AdapterError::IntegrityFailed)?;
        }

        let stdin_bytes = serde_json::to_vec(&input.context)
            .map_err(|e| AdapterError::ExecutionFailed(e.to_string()))?;

        if input.policy.isolation >= IsolationCapability::ContainerIsolated {
            let Some(runner) = &self.isolated_runner else {
                return Err(AdapterError::Unavailable(format!(
                    "ContainerIsolated exigido para '{}' pero no hay IsolatedSubprocessRunner configurado",
                    input.manifest_executor.executor.id
                )));
            };
            return runner.run_isolated(command, args, &stdin_bytes, input, self.timeout_ms);
        }

        if *requires_isolation {
            return Err(AdapterError::PolicyDenied(format!(
                "ejecutor '{}' exige aislamiento de contenedor",
                input.manifest_executor.executor.id
            )));
        }
        if !input.policy.allow_unisolated_subprocess {
            return Err(AdapterError::PolicyDenied(format!(
                "subproceso '{}' bloqueado en el host (allow_unisolated_subprocess = false)",
                input.manifest_executor.executor.id
            )));
        }

        let resolved_cmd = if command == "python3" {
            default_python_bin()
        } else {
            command.as_str()
        };
        let mut cmd = Command::new(resolved_cmd);
        cmd.args(args).current_dir(input.skill_dir);
        run_child_with_timeout(
            &mut cmd,
            &stdin_bytes,
            self.timeout_ms,
            &format!("subprocess:{command}"),
        )
    }
}

/// Runner Docker para subprocesos `X1`/`X2` (p. ej. c\u00f3digo generado por el compilador `SKILL.md`).
///
/// Ejecuta `docker run --rm -i --network none --read-only --memory 256m --cpus 1 -v <skill_dir>:/work:ro`
/// dentro de la imagen indicada: sin red, sistema de ficheros ra\u00edz de solo lectura y directorio de la
/// habilidad montado como solo lectura. El c\u00f3digo nunca toca el host fuera del contenedor.
#[derive(Debug, Clone)]
pub struct DockerSubprocessRunner {
    /// Imagen Docker que contiene el int\u00e9rprete (p. ej. con `python3`).
    pub image: String,
}

impl IsolatedSubprocessRunner for DockerSubprocessRunner {
    fn run_isolated(
        &self,
        command: &str,
        args: &[String],
        stdin_bytes: &[u8],
        input: &UnitExecutionInput<'_>,
        timeout_ms: u64,
    ) -> Result<UnitExecutionOutput, AdapterError> {
        let abs = fs::canonicalize(input.skill_dir)
            .map_err(|e| AdapterError::ExecutionFailed(format!("canonicalize skill_dir: {e}")))?;
        let shown = abs.display().to_string();
        let mount_src = shown.strip_prefix(r"\\?\").unwrap_or(&shown).to_string();
        let mut cmd = Command::new("docker");
        cmd.args([
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "--memory",
            "256m",
            "--cpus",
            "1",
            "-v",
            &format!("{mount_src}:/work:ro"),
            "-w",
            "/work",
            &self.image,
            command,
        ]);
        cmd.args(args);
        let mut out = run_child_with_timeout(
            &mut cmd,
            stdin_bytes,
            timeout_ms,
            &format!("docker_subprocess:{command}"),
        )?;
        out.effects_audit = Some(EffectsAuditSummary {
            enforcement_level: EffectEnforcement::Enforced,
            prevented: vec![
                "container_network_none".to_string(),
                "container_readonly_rootfs".to_string(),
                "skill_dir_mounted_readonly".to_string(),
            ],
            observed: Vec::new(),
            unchecked: Vec::new(),
            violations: Vec::new(),
        });
        out.notes.push(format!("docker_image:{}", self.image));
        Ok(out)
    }
}

fn default_python_bin() -> &'static str {
    if cfg!(windows) { "python" } else { "python3" }
}

/// Ejecuta un proceso hijo con timeout efectivo drenando `stdin`, `stdout` y `stderr` en hilos
/// concurrentes para evitar bloqueos cuando el proceso ignora `stdin` o llena buffers de salida
/// (C4.04 §4).
///
/// Limitación documentada: al vencer el plazo se invoca `child.kill()` sobre el proceso hijo
/// directo; en ejecuciones sin contenedor (modo `DetectionOnly`), procesos descendientes creados
/// por el hijo podrían sobrevivir si no se ejecutan dentro de un contenedor Docker (`skillc-run`).
fn run_child_with_timeout(
    cmd: &mut Command,
    stdin_bytes: &[u8],
    timeout_ms: u64,
    note_label: &str,
) -> Result<UnitExecutionOutput, AdapterError> {
    let start = Instant::now();
    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| AdapterError::ExecutionFailed(format!("al lanzar '{note_label}': {e}")))?;

    let stdin_data = stdin_bytes.to_vec();
    let stdin_handle = child.stdin.take().map(|mut stdin| {
        thread::spawn(move || {
            let _ = stdin.write_all(&stdin_data);
            drop(stdin);
        })
    });

    let stdout_handle = child.stdout.take().map(|mut out| {
        thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = out.read_to_end(&mut buf);
            buf
        })
    });

    let stderr_handle = child.stderr.take().map(|mut err| {
        thread::spawn(move || {
            let mut buf = Vec::new();
            let _ = err.read_to_end(&mut buf);
            buf
        })
    });

    let deadline = Duration::from_millis(timeout_ms.max(1));
    let status = wait_with_deadline(&mut child, start, deadline, note_label)?;
    let latency_ms = u64::try_from(start.elapsed().as_millis()).unwrap_or(u64::MAX);

    if let Some(h) = stdin_handle {
        let _ = h.join();
    }
    let stdout_buf = stdout_handle
        .and_then(|h| h.join().ok())
        .unwrap_or_default();
    let stderr_buf = stderr_handle
        .and_then(|h| h.join().ok())
        .unwrap_or_default();

    if !status.success() {
        let stderr = String::from_utf8_lossy(&stderr_buf);
        return Err(AdapterError::ExecutionFailed(format!(
            "'{note_label}' salió con {status}: {}",
            stderr.trim()
        )));
    }

    let payload = String::from_utf8(stdout_buf)
        .map_err(|e| AdapterError::ExecutionFailed(format!("stdout no UTF-8: {e}")))?
        .trim()
        .to_string();

    Ok(UnitExecutionOutput {
        payload,
        mode: ExecutionMode::Real,
        tokens_used: 0,
        historical_replayed_tokens: 0,
        cost_usd: 0.0,
        historical_replayed_usd: 0.0,
        latency_ms,
        cache_hit: false,
        effects_audit: None,
        notes: vec![note_label.to_string()],
    })
}

fn wait_with_deadline(
    child: &mut Child,
    start: Instant,
    deadline: Duration,
    label: &str,
) -> Result<std::process::ExitStatus, AdapterError> {
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return Ok(status),
            Ok(None) => {
                if start.elapsed() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(AdapterError::Timeout(format!(
                        "'{label}' excedió el timeout de {} ms",
                        deadline.as_millis()
                    )));
                }
                thread::sleep(Duration::from_millis(5));
            }
            Err(e) => {
                return Err(AdapterError::ExecutionFailed(format!(
                    "al esperar '{label}': {e}"
                )));
            }
        }
    }
}

/// Calcula la huella SHA-256 canónica de un [`MaterializedContext`] efectivo (C4.06 §3.5).
#[must_use]
pub fn materialized_context_sha256(context: &MaterializedContext) -> String {
    let bytes = serde_json::to_vec(context).unwrap_or_default();
    sha256::hex(&bytes)
}

/// Calcula la clave estricta SHA-256 para vincular una respuesta reproducida (`Replayed`) a
/// unidad, ejecutor, versión, entrada semántica, **contexto materializado efectivo** (plan,
/// entradas proyectadas, estado externo y salidas aguas arriba) y ámbito de permisos (C4.06 §3.5).
#[must_use]
pub fn strict_replay_key(
    unit_id: &UnitId,
    executor_id: &ExecutorId,
    executor_version: &str,
    semantic_request_sha256: &str,
    context_sha256: &str,
    principal_scope: &BTreeMap<String, String>,
) -> String {
    let scope_bytes = serde_json::to_vec(principal_scope).unwrap_or_default();
    let scope_sha = sha256::hex(&scope_bytes);
    let raw = format!(
        "replay-v3|{}|{}|{}|{}|{}|{}",
        unit_id.as_str(),
        executor_id.as_str(),
        executor_version,
        semantic_request_sha256,
        context_sha256,
        scope_sha
    );
    sha256::hex(raw.as_bytes())
}

/// Interfaz inyectable para ejecutar inferencia neuronal real (`X3`/`X4`) en `LlmAdapter`.
pub trait LiveLlmRunner: Send + Sync {
    /// Invoca el modelo sobre el contexto materializado y devuelve payload, tokens y coste real.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falla la invocación o la respuesta no es válida.
    fn run_llm(
        &self,
        model_id: &str,
        prompt_template: Option<&str>,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Ejecutor LLM real mediante comando externo (`stdin` JSON → `stdout` JSON),
/// independiente del proveedor.
#[derive(Debug, Clone)]
pub struct ExternalCommandLlmRunner {
    pub command: String,
    pub args: Vec<String>,
    pub timeout_ms: u64,
}

impl LiveLlmRunner for ExternalCommandLlmRunner {
    fn run_llm(
        &self,
        model_id: &str,
        prompt_template: Option<&str>,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError> {
        let req_json = serde_json::json!({
            "model_id": model_id,
            "unit_id": input.unit.id.as_str(),
            "prompt_template": prompt_template,
            "context": input.context,
        });
        let stdin_bytes = serde_json::to_vec(&req_json)
            .map_err(|e| AdapterError::ExecutionFailed(format!("serializar petición LLM: {e}")))?;
        let mut cmd = Command::new(&self.command);
        cmd.args(&self.args);
        let raw_out = run_child_with_timeout(
            &mut cmd,
            &stdin_bytes,
            self.timeout_ms.max(1_000),
            &format!("live_llm:{model_id}"),
        )?;
        let parsed: Value = serde_json::from_str(&raw_out.payload).map_err(|e| {
            AdapterError::ExecutionFailed(format!("respuesta JSON inválida de live_llm: {e}"))
        })?;
        let payload = parsed
            .get("payload")
            .and_then(|v| {
                v.as_str()
                    .map(String::from)
                    .or_else(|| serde_json::to_string(v).ok())
            })
            .ok_or_else(|| {
                AdapterError::ExecutionFailed("falta campo 'payload' en respuesta live_llm".into())
            })?;
        let in_tok = parsed
            .get("input_tokens")
            .and_then(Value::as_u64)
            .unwrap_or(0);
        let out_tok = parsed
            .get("output_tokens")
            .and_then(Value::as_u64)
            .unwrap_or(0);
        let cost_usd = parsed
            .get("cost_usd")
            .and_then(Value::as_f64)
            .unwrap_or(0.0);

        Ok(UnitExecutionOutput {
            payload,
            mode: ExecutionMode::Real,
            tokens_used: in_tok.saturating_add(out_tok),
            historical_replayed_tokens: 0,
            cost_usd,
            historical_replayed_usd: 0.0,
            latency_ms: raw_out.latency_ms,
            cache_hit: false,
            effects_audit: None,
            notes: vec![format!("live_llm:{model_id}:in={in_tok}:out={out_tok}")],
        })
    }
}

/// Adaptador neuronal (`X3SmallLlm` / `X4LargeLlm`) que distingue explícitamente `Real`,
/// `Replayed`, `Simulated` y `Unconfigured` (C4.04 §6–7).
///
/// En modo `Replayed`, el coste incurrido ahora es `0.0 USD` (y los tokens incurridos `0`); los
/// tokens y costes históricos de la grabación se registran por separado en
/// `historical_replayed_tokens` y `historical_replayed_usd`.
#[derive(Default)]
pub struct LlmAdapter {
    /// Respuestas grabadas vinculadas estrictamente mediante [`strict_replay_key`].
    strict_replays: BTreeMap<String, (String, u64, f64)>,
    /// Compatibilidad legacy por `(unit_id, request_id[, version])`: solo activa si `allow_legacy_fallback`.
    legacy_replays: BTreeMap<String, (String, u64, f64)>,
    /// Si es `false` (por defecto en C4.04), exige vinculación estricta completa.
    allow_legacy_fallback: bool,
    /// Respuestas sintéticas para modo `Simulated`: `"{unit_id}"` → `payload`.
    simulated_responses: BTreeMap<String, String>,
    /// Runner neuronal real opcional para `ExecutionMode::Real` (requiere `Effect::Network` en política).
    live_runner: Option<Box<dyn LiveLlmRunner>>,
}

impl std::fmt::Debug for LlmAdapter {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("LlmAdapter")
            .field("strict_replays", &self.strict_replays.len())
            .field("legacy_replays", &self.legacy_replays.len())
            .field("allow_legacy_fallback", &self.allow_legacy_fallback)
            .field("simulated_responses", &self.simulated_responses.len())
            .field("live_runner_configured", &self.live_runner.is_some())
            .finish()
    }
}

impl LlmAdapter {
    /// Crea un adaptador LLM con vinculación estricta activada (`allow_legacy_fallback = false`).
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Habilita explícitamente compatibilidad legacy (solo para pruebas de migración).
    #[must_use]
    pub const fn with_legacy_fallback(mut self, allow: bool) -> Self {
        self.allow_legacy_fallback = allow;
        self
    }

    /// Conecta un ejecutor neuronal real para `ExecutionMode::Real` (opt-in).
    #[must_use]
    pub fn with_live_runner(mut self, runner: Box<dyn LiveLlmRunner>) -> Self {
        self.live_runner = Some(runner);
        self
    }

    /// Registra una respuesta grabada vinculada estrictamente a unidad, ejecutor, versión,
    /// huella semántica de entrada, **contexto materializado efectivo** (`context_sha256`) y ámbito
    /// de permisos (C4.06 §3.5).
    #[allow(clippy::too_many_arguments)]
    pub fn register_replay_strict(
        &mut self,
        unit_id: &UnitId,
        executor_id: &ExecutorId,
        executor_version: &str,
        semantic_request_sha256: &str,
        context_sha256: &str,
        principal_scope: &BTreeMap<String, String>,
        payload: impl Into<String>,
        historical_tokens: u64,
        historical_cost_usd: f64,
    ) {
        let key = strict_replay_key(
            unit_id,
            executor_id,
            executor_version,
            semantic_request_sha256,
            context_sha256,
            principal_scope,
        );
        self.strict_replays.insert(
            key,
            (payload.into(), historical_tokens, historical_cost_usd),
        );
    }

    /// Registra una respuesta legacy vinculada a `(unit_id, request_key, version)` (requiere `with_legacy_fallback(true)`).
    pub fn register_replay_bound(
        &mut self,
        unit_id: &UnitId,
        request_key: &str,
        executor_version: &str,
        payload: impl Into<String>,
        historical_tokens: u64,
        historical_cost_usd: f64,
    ) {
        self.legacy_replays.insert(
            format!("{}:{request_key}:{executor_version}", unit_id.as_str()),
            (payload.into(), historical_tokens, historical_cost_usd),
        );
    }

    /// Registra una respuesta legacy por `(unit_id, request_id)` (requiere `with_legacy_fallback(true)`).
    pub fn register_replay(
        &mut self,
        unit_id: &UnitId,
        request_id: &str,
        payload: impl Into<String>,
        historical_tokens: u64,
        historical_cost_usd: f64,
    ) {
        self.legacy_replays.insert(
            format!("{}:{request_id}", unit_id.as_str()),
            (payload.into(), historical_tokens, historical_cost_usd),
        );
    }

    /// Registra un *stub* determinista para el modo [`ExecutionMode::Simulated`].
    pub fn register_simulated(&mut self, unit_id: &UnitId, payload: impl Into<String>) {
        self.simulated_responses
            .insert(unit_id.as_str().to_string(), payload.into());
    }

    fn lookup_replay(
        &self,
        unit_id: &UnitId,
        semantic_key: &str,
        context_sha256: &str,
        request_id: &str,
        mex: &ManifestExecutor,
        policy: &RuntimePolicy,
    ) -> Option<&(String, u64, f64)> {
        let skey = strict_replay_key(
            unit_id,
            &mex.executor.id,
            &mex.executor.profile.version,
            semantic_key,
            context_sha256,
            &policy.principal_scope,
        );
        if let Some(hit) = self.strict_replays.get(&skey) {
            return Some(hit);
        }
        if !self.allow_legacy_fallback {
            return None;
        }
        let ver = &mex.executor.profile.version;
        let bound_req = format!("{}:{request_id}:{ver}", unit_id.as_str());
        if let Some(hit) = self.legacy_replays.get(&bound_req) {
            return Some(hit);
        }
        let legacy = format!("{}:{request_id}", unit_id.as_str());
        self.legacy_replays.get(&legacy)
    }
}

impl UnitExecutorAdapter for LlmAdapter {
    fn name(&self) -> &'static str {
        "llm"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::Llm { .. })
    }

    fn is_available(
        &self,
        unit_id: &UnitId,
        semantic_key: &str,
        request_id: &str,
        mex: &ManifestExecutor,
        policy: &RuntimePolicy,
    ) -> bool {
        let ExecutorAdapterSpec::Llm { mode, .. } = &mex.adapter else {
            return false;
        };
        match mode {
            ExecutionMode::Unconfigured => false,
            ExecutionMode::Real => {
                self.live_runner.is_some() && policy.granted_effects.contains(&Effect::Network)
            }
            ExecutionMode::Replayed => {
                !self.strict_replays.is_empty()
                    || (self.allow_legacy_fallback
                        && self
                            .lookup_replay(unit_id, semantic_key, "", request_id, mex, policy)
                            .is_some())
            }
            ExecutionMode::Simulated => self.simulated_responses.contains_key(unit_id.as_str()),
        }
    }

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::Llm {
            model_id,
            mode,
            prompt_template,
        } = &input.manifest_executor.adapter
        else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a Llm".to_string(),
            ));
        };

        match mode {
            ExecutionMode::Unconfigured => Err(AdapterError::Unavailable(format!(
                "adaptador LLM '{model_id}' en modo Unconfigured"
            ))),
            ExecutionMode::Real => {
                if !input.policy.granted_effects.contains(&Effect::Network) {
                    return Err(AdapterError::PolicyDenied(format!(
                        "adaptador LLM real '{model_id}' requiere permiso Effect::Network"
                    )));
                }
                let Some(runner) = &self.live_runner else {
                    return Err(AdapterError::Unavailable(format!(
                        "adaptador LLM real '{model_id}' sin LiveLlmRunner configurado"
                    )));
                };
                runner.run_llm(model_id, prompt_template.as_deref(), input)
            }
            ExecutionMode::Replayed => {
                let ctx_sha = materialized_context_sha256(&input.context);
                let Some((payload, hist_tokens, hist_cost)) = self.lookup_replay(
                    &input.unit.id,
                    input.semantic_request_sha256,
                    &ctx_sha,
                    &input.request.request_id,
                    input.manifest_executor,
                    input.policy,
                ) else {
                    return Err(AdapterError::Unavailable(format!(
                        "sin respuesta grabada estrictamente vinculada al contexto ({ctx_sha}) para '{}' / '{}'",
                        input.unit.id, input.manifest_executor.executor.id
                    )));
                };
                Ok(UnitExecutionOutput {
                    payload: payload.clone(),
                    mode: ExecutionMode::Replayed,
                    tokens_used: 0,
                    historical_replayed_tokens: *hist_tokens,
                    cost_usd: 0.0,
                    historical_replayed_usd: *hist_cost,
                    latency_ms: 0,
                    cache_hit: false,
                    effects_audit: None,
                    notes: vec![format!("llm_replayed:{model_id}")],
                })
            }
            ExecutionMode::Simulated => {
                let Some(payload) = self.simulated_responses.get(input.unit.id.as_str()) else {
                    return Err(AdapterError::Unavailable(format!(
                        "sin stub simulado en LlmAdapter para unidad '{}'",
                        input.unit.id
                    )));
                };
                Ok(UnitExecutionOutput {
                    payload: payload.clone(),
                    mode: ExecutionMode::Simulated,
                    tokens_used: 0,
                    historical_replayed_tokens: 0,
                    cost_usd: 0.0,
                    historical_replayed_usd: 0.0,
                    latency_ms: 0,
                    cache_hit: false,
                    effects_audit: None,
                    notes: vec![format!("llm_simulated:{model_id}")],
                })
            }
        }
    }
}

/// Adaptador `X5Agent`: se abstiene explícitamente si no hay harness externo configurado.
#[derive(Debug, Default)]
pub struct AgentX5Adapter;

impl UnitExecutorAdapter for AgentX5Adapter {
    fn name(&self) -> &'static str {
        "agent_x5"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::AgentX5 { .. })
    }

    fn is_available(
        &self,
        _unit_id: &UnitId,
        _semantic_key: &str,
        _request_id: &str,
        _mex: &ManifestExecutor,
        _policy: &RuntimePolicy,
    ) -> bool {
        false
    }

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::AgentX5 { configured } = &input.manifest_executor.adapter else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a AgentX5".to_string(),
            ));
        };
        if !configured {
            return Err(AdapterError::Unavailable(
                "AgentX5 no configurado: abstención explícita".to_string(),
            ));
        }
        Err(AdapterError::Unavailable(
            "harness externo de AgentX5 no conectado en runtime local".to_string(),
        ))
    }
}
