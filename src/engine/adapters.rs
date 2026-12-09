//! Interfaz común [`UnitExecutorAdapter`] y adaptadores base (`X1`–`X5`) para el runtime
//! integrado de `skillc` (C4.02).
//!
//! Reglas de seguridad:
//! - Nunca se ejecuta código no autorizado directamente en el host: cualquier `Subprocess` sin
//!   `IsolationCapability::ContainerIsolated` se deniega salvo que `RuntimePolicy` autorice
//!   explícitamente `allow_unisolated_subprocess`.
//! - Todo artefacto declarado se re-verifica con SHA-256 justo antes de ejecutarse.
//! - Un adaptador no configurado o no disponible devuelve [`AdapterError::Unavailable`], que el
//!   orquestador traduce a abstención explícita (`ExecutionStatus::Abstained`).

use std::collections::BTreeMap;
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Instant;

use crate::manifest::{
    ExecutionMode, ExecutorAdapterSpec, IsolationCapability, ManifestError, ManifestExecutor,
    RuntimePolicy, SkillRequest, verify_artifact_before_use,
};
use crate::program::SkillProgram;
use crate::registry::{ExecutionUnit, UnitId};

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
    /// Salidas ya producidas por unidades aguas arriba en el DAG.
    pub upstream_outputs: &'a BTreeMap<UnitId, String>,
    /// Política confiable vigente del runtime.
    pub policy: &'a RuntimePolicy,
    /// Estado externo observable (huellas/versiones).
    pub external_state: &'a BTreeMap<String, String>,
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
    /// Se agotó el presupuesto temporal.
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

    /// Ejecuta la unidad bajo la política vigente.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falta configuración, política, integridad o falla la ejecución.
    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Interfaz inyectable para ejecutar un [`SkillProgram`] de C1 dentro de su entorno aislado
/// (p. ej. contenedor Docker `skillc-run` de C1) sin acoplar el núcleo a Docker en pruebas.
pub trait C1IsolatedRunner: Send + Sync {
    /// Ejecuta un `SkillProgram` ya validado y verificado.
    ///
    /// # Errors
    /// Devuelve [`AdapterError`] si falla el contenedor o la ejecución.
    fn run_program(
        &self,
        program: &SkillProgram,
        input: &UnitExecutionInput<'_>,
    ) -> Result<UnitExecutionOutput, AdapterError>;
}

/// Adaptador `X1Code` para artefactos compilados de C1 (`ExecutorAdapterSpec::SkillProgramX1`).
///
/// Re-verifica el SHA-256 del artefacto justo antes de cargar `SkillProgram`, exige aislamiento
/// efectivo salvo autorización explícita y delega en un [`C1IsolatedRunner`] configurado.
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
    /// Crea un adaptador sin runner configurado (se abstendrá explícitamente al ejecutarse).
    #[must_use]
    pub fn unconfigured() -> Self {
        Self { runner: None }
    }

    /// Crea un adaptador respaldado por un [`C1IsolatedRunner`] (p. ej. contenedor de C1).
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

    fn execute(&self, input: &UnitExecutionInput<'_>) -> Result<UnitExecutionOutput, AdapterError> {
        let ExecutorAdapterSpec::SkillProgramX1 { program_path } = &input.manifest_executor.adapter
        else {
            return Err(AdapterError::Unavailable(
                "especificación no corresponde a SkillProgramX1".to_string(),
            ));
        };

        if input.policy.isolation < IsolationCapability::ContainerIsolated
            && !input.policy.allow_unisolated_subprocess
        {
            return Err(AdapterError::PolicyDenied(
                "SkillProgramX1 requiere ContainerIsolated o autorización explícita".to_string(),
            ));
        }

        // Re-verificar integridad SHA-256 de todos los artefactos antes de ejecutar
        let mut verified_program_path = None;
        for art in &input.manifest_executor.artifacts {
            let resolved = verify_artifact_before_use(input.skill_dir, art)
                .map_err(AdapterError::IntegrityFailed)?;
            if art.path.replace('\\', "/").trim_start_matches("./")
                == program_path.replace('\\', "/").trim_start_matches("./")
            {
                verified_program_path = Some(resolved);
            }
        }
        let prog_file = verified_program_path.ok_or_else(|| {
            AdapterError::IntegrityFailed(ManifestError::UnverifiedAdapterArtifact {
                executor_id: input.manifest_executor.executor.id.clone(),
                path: program_path.clone(),
            })
        })?;

        let raw = std::fs::read_to_string(&prog_file)
            .map_err(|e| AdapterError::ExecutionFailed(format!("{}: {e}", prog_file.display())))?;
        let program: SkillProgram = serde_json::from_str(&raw)
            .map_err(|e| AdapterError::ExecutionFailed(format!("SkillProgram inválido: {e}")))?;
        program
            .validate()
            .map_err(|errs| AdapterError::ExecutionFailed(format!("IR C1 inválida: {errs:?}")))?;

        let Some(runner) = &self.runner else {
            return Err(AdapterError::Unavailable(format!(
                "no hay C1IsolatedRunner configurado para SkillProgram '{}'",
                program.skill_id
            )));
        };
        runner.run_program(&program, input)
    }
}

/// Adaptador `X1Code`/`X2LocalModel` para subprocesos locales declarados en el manifiesto.
///
/// Nunca ejecuta código directamente en el host si `requires_isolation == true` sin contenedor o
/// si `policy.allow_unisolated_subprocess == false`.
#[derive(Debug, Default)]
pub struct SubprocessAdapter;

impl UnitExecutorAdapter for SubprocessAdapter {
    fn name(&self) -> &'static str {
        "subprocess"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::Subprocess { .. })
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

        if *requires_isolation && input.policy.isolation < IsolationCapability::ContainerIsolated {
            return Err(AdapterError::PolicyDenied(format!(
                "ejecutor '{}' exige aislamiento de contenedor",
                input.manifest_executor.executor.id
            )));
        }
        if input.policy.isolation < IsolationCapability::ContainerIsolated
            && !input.policy.allow_unisolated_subprocess
        {
            return Err(AdapterError::PolicyDenied(format!(
                "subproceso '{}' bloqueado en el host (allow_unisolated_subprocess = false)",
                input.manifest_executor.executor.id
            )));
        }

        // Re-verificar SHA-256 de todos los artefactos declarados justo antes de ejecutar
        for art in &input.manifest_executor.artifacts {
            verify_artifact_before_use(input.skill_dir, art)
                .map_err(AdapterError::IntegrityFailed)?;
        }

        let stdin_payload = serde_json::json!({
            "request_id": input.request.request_id,
            "input_json": input.request.input_json,
            "upstream_outputs": input.upstream_outputs,
        });
        let stdin_bytes = serde_json::to_vec(&stdin_payload)
            .map_err(|e| AdapterError::ExecutionFailed(e.to_string()))?;

        let start = Instant::now();
        let mut child = Command::new(command)
            .args(args)
            .current_dir(input.skill_dir)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| AdapterError::ExecutionFailed(format!("al lanzar '{command}': {e}")))?;

        if let Some(mut stdin) = child.stdin.take() {
            stdin
                .write_all(&stdin_bytes)
                .map_err(|e| AdapterError::ExecutionFailed(format!("al escribir stdin: {e}")))?;
        }

        let output = child
            .wait_with_output()
            .map_err(|e| AdapterError::ExecutionFailed(format!("al esperar '{command}': {e}")))?;
        let latency_ms = u64::try_from(start.elapsed().as_millis()).unwrap_or(u64::MAX);

        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            return Err(AdapterError::ExecutionFailed(format!(
                "subproceso '{command}' salió con {}: {}",
                output.status,
                stderr.trim()
            )));
        }

        let payload = String::from_utf8(output.stdout)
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
            notes: vec![format!("subprocess:{command}")],
        })
    }
}

/// Adaptador neuronal (`X3SmallLlm` / `X4LargeLlm`) que distingue explícitamente `Real`,
/// `Replayed`, `Simulated` y `Unconfigured` (C4.02 G).
#[derive(Debug, Default)]
pub struct LlmAdapter {
    /// Respuestas grabadas para modo `Replayed`: `"{unit_id}:{request_id}"` → `(payload, tokens, cost_usd)`.
    replayed_responses: BTreeMap<String, (String, u64, f64)>,
    /// Respuestas sintéticas para modo `Simulated`: `"{unit_id}"` → `payload`.
    simulated_responses: BTreeMap<String, String>,
}

impl LlmAdapter {
    /// Crea un adaptador LLM sin backend real ni respuestas grabadas (se abstiene en modo `Real` / `Unconfigured`).
    #[must_use]
    pub fn new() -> Self {
        Self::default()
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
}

impl UnitExecutorAdapter for LlmAdapter {
    fn name(&self) -> &'static str {
        "llm"
    }

    fn supports(&self, spec: &ExecutorAdapterSpec) -> bool {
        matches!(spec, ExecutorAdapterSpec::Llm { .. })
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
                let key = format!("{}:{}", input.unit.id.as_str(), input.request.request_id);
                let Some((payload, tokens_used, cost_usd)) = self.replayed_responses.get(&key)
                else {
                    return Err(AdapterError::Unavailable(format!(
                        "sin respuesta grabada en LlmAdapter para '{key}'"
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
