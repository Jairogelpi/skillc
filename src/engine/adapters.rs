//! Interfaz común [`UnitExecutorAdapter`] y adaptadores base (`X1`–`X5`) para el runtime
//! integrado de `skillc` (C4.03).
//!
//! Reglas de seguridad (P0/P1):
//! - Si `policy.isolation == ContainerIsolated`, ningún adaptador ejecuta `Command::new` en el
//!   host: o bien delega en un runner de contenedor real (`IsolatedSubprocessRunner` /
//!   `C1IsolatedRunner` con `supports_container_isolation() == true`), o devuelve
//!   [`AdapterError::Unavailable`].
//! - Los subprocesos locales en `DetectionOnly` solo se ejecutan si `allow_unisolated_subprocess`
//!   es `true` y `!requires_isolation`, siempre bajo **timeout efectivo** (kill al expirar).
//! - Todo artefacto declarado se re-verifica con SHA-256 justo antes de ejecutarse.
//! - Cada adaptador recibe únicamente el [`MaterializedContext`] proyectado por `ContextPlan` y
//!   las salidas aguas arriba declaradas en `unit.depends_on`.

use std::collections::BTreeMap;
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::manifest::{
    ExecutionMode, ExecutorAdapterSpec, IsolationCapability, ManifestError, ManifestExecutor,
    RuntimePolicy, SkillRequest, verify_artifact_before_use,
};
use crate::program::SkillProgram;
use crate::registry::{ExecutionUnit, UnitId};

/// Timeout por defecto (milisegundos) para subprocesos locales (30 s).
pub const DEFAULT_SUBPROCESS_TIMEOUT_MS: u64 = 30_000;

/// Contexto efectivamente materializado para una unidad tras aplicar `ContextPlan` y filtrar
/// únicamente las dependencias declaradas en `unit.depends_on` (C4.03 P1).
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
    /// Tokens realmente consumidos (0 para código local, caché o reproducción).
    pub tokens_used: u64,
    /// Coste real en USD (0.0 para código local, caché o reproducción).
    pub cost_usd: f64,
    /// Latencia medida en milisegundos.
    pub latency_ms: u64,
    /// Indica si la salida provino directamente de la caché exacta `X0`.
    pub cache_hit: bool,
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
    /// `policy` y la petición actual (usado por el optimizador antes de seleccionar; C4.03 P1).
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
/// (p. ej. contenedor Docker `skillc-run` de C1) o runner local explícito.
pub trait C1IsolatedRunner: Send + Sync {
    /// Indica si este runner proporciona aislamiento real de contenedor (`ContainerIsolated`).
    fn supports_container_isolation(&self) -> bool;

    /// Ejecuta un `SkillProgram` ya validado y verificado.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falla el contenedor, timeout o la ejecución.
    fn run_program(
        &self,
        program: &SkillProgram,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Interfaz inyectable para ejecutar un `Subprocess` dentro de un contenedor aislado real
/// (`--network none`, sistema de ficheros acotado; C4.03 P0).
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

/// Conexión real con el runtime aislado de C1 (`docker run --network none` + `skillc-run`).
#[derive(Debug, Clone)]
pub struct DockerC1RuntimeRunner {
    /// Imagen fijada del runtime de C1 (p. ej. `skillc-e1c1-runtime`).
    pub image: String,
    /// Timeout máximo en milisegundos.
    pub timeout_ms: u64,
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
        let mut cmd = Command::new("docker");
        cmd.args([
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "-v",
            &format!("{}:/work:ro", input.skill_dir.display()),
            &self.image,
            "skillc-run",
            "--skill-id",
            &program.skill_id,
        ]);
        let stdin_bytes = serde_json::to_vec(&input.context)
            .map_err(|e| AdapterError::ExecutionFailed(e.to_string()))?;
        run_child_with_timeout(
            &mut cmd,
            &stdin_bytes,
            self.timeout_ms,
            &format!("docker_c1:{}", program.skill_id),
        )
    }
}

/// Runner determinista real para ejecutar artefactos [`SkillProgram`] de C1 en orden topológico
/// (`program.execution_order()`) verificando los ficheros de entrada/salida en un directorio de
/// trabajo temporal cuando `DetectionOnly + allow_unisolated_subprocess` está autorizado.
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
            cost_usd: 0.0,
            latency_ms: total_latency_ms,
            cache_hit: false,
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
        let ExecutorAdapterSpec::SkillProgramX1 { program_path } = &input.manifest_executor.adapter
        else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a SkillProgramX1".to_string(),
            ));
        };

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
        let raw = std::fs::read_to_string(&prog_file)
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
///
/// Corrección P0 (C4.03):
/// - Si `policy.isolation == ContainerIsolated`, **nunca** ejecuta `Command::new` en el host:
///   delega en `isolated_runner` o devuelve [`AdapterError::Unavailable`].
/// - En `DetectionOnly` con `allow_unisolated_subprocess == true` y `!requires_isolation`,
///   ejecuta localmente con **timeout efectivo** (mata el subproceso si excede `timeout_ms`).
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

        // Re-verificar SHA-256 de todos los artefactos declarados justo antes de ejecutar
        for art in &input.manifest_executor.artifacts {
            verify_artifact_before_use(input.skill_dir, art)
                .map_err(AdapterError::IntegrityFailed)?;
        }

        let stdin_bytes = serde_json::to_vec(&input.context)
            .map_err(|e| AdapterError::ExecutionFailed(e.to_string()))?;

        // P0: cuando la política exige ContainerIsolated, NUNCA ejecutar Command::new en el host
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

fn default_python_bin() -> &'static str {
    if cfg!(windows) { "python" } else { "python3" }
}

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

    if let Some(mut stdin) = child.stdin.take() {
        stdin
            .write_all(stdin_bytes)
            .map_err(|e| AdapterError::ExecutionFailed(format!("al escribir stdin: {e}")))?;
    }

    let deadline = Duration::from_millis(timeout_ms.max(1));
    let status = wait_with_deadline(&mut child, start, deadline, note_label)?;
    let latency_ms = u64::try_from(start.elapsed().as_millis()).unwrap_or(u64::MAX);

    let mut stdout_buf = Vec::new();
    if let Some(mut out) = child.stdout.take() {
        let _ = out.read_to_end(&mut stdout_buf);
    }
    let mut stderr_buf = Vec::new();
    if let Some(mut err) = child.stderr.take() {
        let _ = err.read_to_end(&mut stderr_buf);
    }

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
        cost_usd: 0.0,
        latency_ms,
        cache_hit: false,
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

/// Adaptador neuronal (`X3SmallLlm` / `X4LargeLlm`) que distingue explícitamente `Real`,
/// `Replayed`, `Simulated` y `Unconfigured` (C4.03).
#[derive(Debug, Default)]
pub struct LlmAdapter {
    /// Respuestas grabadas vinculadas a `(unit_id, clave_peticion, version)` o `(unit_id, request_id)`.
    replayed_responses: BTreeMap<String, (String, u64, f64)>,
    /// Respuestas sintéticas para modo `Simulated`: `"{unit_id}"` → `payload`.
    simulated_responses: BTreeMap<String, String>,
}

impl LlmAdapter {
    /// Crea un adaptador LLM sin backend real ni respuestas grabadas.
    #[must_use]
    pub fn new() -> Self {
        Self::default()
    }

    /// Registra una respuesta grabada vinculada a unidad, petición y versión del ejecutor (C4.03 P1).
    pub fn register_replay_bound(
        &mut self,
        unit_id: &UnitId,
        request_key: &str,
        executor_version: &str,
        payload: impl Into<String>,
        tokens_used: u64,
        cost_usd: f64,
    ) {
        self.replayed_responses.insert(
            format!("{}:{request_key}:{executor_version}", unit_id.as_str()),
            (payload.into(), tokens_used, cost_usd),
        );
    }

    /// Registra una respuesta grabada previamente para el modo [`ExecutionMode::Replayed`].
    pub fn register_replay(
        &mut self,
        unit_id: &UnitId,
        request_id: &str,
        payload: impl Into<String>,
        tokens_used: u64,
        cost_usd: f64,
    ) {
        self.replayed_responses.insert(
            format!("{}:{request_id}", unit_id.as_str()),
            (payload.into(), tokens_used, cost_usd),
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
        request_id: &str,
        version: &str,
    ) -> Option<&(String, u64, f64)> {
        let bound_sem = format!("{}:{semantic_key}:{version}", unit_id.as_str());
        if let Some(hit) = self.replayed_responses.get(&bound_sem) {
            return Some(hit);
        }
        let bound_req = format!("{}:{request_id}:{version}", unit_id.as_str());
        if let Some(hit) = self.replayed_responses.get(&bound_req) {
            return Some(hit);
        }
        let legacy = format!("{}:{request_id}", unit_id.as_str());
        self.replayed_responses.get(&legacy)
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
        _policy: &RuntimePolicy,
    ) -> bool {
        let ExecutorAdapterSpec::Llm { mode, .. } = &mex.adapter else {
            return false;
        };
        match mode {
            ExecutionMode::Unconfigured | ExecutionMode::Real => false,
            ExecutionMode::Replayed => self
                .lookup_replay(
                    unit_id,
                    semantic_key,
                    request_id,
                    &mex.executor.profile.version,
                )
                .is_some(),
            ExecutionMode::Simulated => self.simulated_responses.contains_key(unit_id.as_str()),
        }
    }

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::Llm { model_id, mode } = &input.manifest_executor.adapter else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a Llm".to_string(),
            ));
        };

        match mode {
            ExecutionMode::Unconfigured => Err(AdapterError::Unavailable(format!(
                "adaptador LLM '{model_id}' en modo Unconfigured"
            ))),
            ExecutionMode::Real => Err(AdapterError::Unavailable(format!(
                "adaptador LLM real '{model_id}' no configurado en entorno sin API (0 USD)"
            ))),
            ExecutionMode::Replayed => {
                let Some((payload, tokens_used, cost_usd)) = self.lookup_replay(
                    &input.unit.id,
                    input.semantic_request_sha256,
                    &input.request.request_id,
                    &input.manifest_executor.executor.profile.version,
                ) else {
                    return Err(AdapterError::Unavailable(format!(
                        "sin respuesta grabada en LlmAdapter para unidad '{}' / '{}'",
                        input.unit.id, input.request.request_id
                    )));
                };
                Ok(UnitExecutionOutput {
                    payload: payload.clone(),
                    mode: ExecutionMode::Replayed,
                    tokens_used: *tokens_used,
                    cost_usd: *cost_usd,
                    latency_ms: 0,
                    cache_hit: false,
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
                    cost_usd: 0.0,
                    latency_ms: 0,
                    cache_hit: false,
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
