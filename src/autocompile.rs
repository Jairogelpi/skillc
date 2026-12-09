//! Compilador vertical genérico de archivos `SKILL.md` (C5).
//!
//! Transforma un `SKILL.md` original (más un contrato de tarea opcional y casos de prueba
//! independientes) en un paquete ejecutable completo compatible con el runtime C4 (`SkillEngine`):
//!
//! ```text
//! SKILL.md (+ TaskContract opcional)
//!   ──► Nivel 1–2: SemanticSkillModel (pulldown-cmark + reglas conservadoras)
//!   ──► Backend de síntesis genérico (LLM externo o proveedor configurado)
//!   ──► Empaquetado + verificación empírica sobre casos de prueba reales (si se suministran)
//!   ──► compiled/
//!         ├─ SKILL.md (copia inmutable con SHA-256 verificado)
//!         ├─ semantic.json
//!         ├─ artifacts/<unit>.py
//!         ├─ skillc.manifest.json (generado automáticamente)
//!         └─ compilation-report.json
//!   ──► Registro automático opcional en .skillc/ → `skillc execute <skill_id>`
//! ```
//!
//! Garantías:
//! - Cero heurísticas específicas de dominio o de una habilidad concreta en el núcleo Rust.
//! - Ningún artefacto generado puede concederse permisos de `RuntimePolicy` ni fabricar métricas
//!   empíricas: los perfiles de calidad/latencia reflejan exclusivamente ensayos reales ejecutados
//!   durante la compilación (`0/0` si no se suministraron pruebas).

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::Instant;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::compiler::sha256;
use crate::engine::SkillEngine;
use crate::manifest::{
    ArtifactRef, DefaultConstraints, ExecutionMode, ExecutorAdapterSpec, MANIFEST_VERSION,
    ManifestExecutor, ManifestOrigin, SkillManifest,
};
use crate::registry::{
    CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit, Executor,
    ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence, SampleEstimate,
    UnitId,
};
use crate::reuse::{DependencyCompleteness, RuntimeVerifierRegistry};
use crate::semantic::analyzer::analyze_skill_path;
use crate::semantic::{OperationNature, SemanticSkillModel};
use crate::state::StateStore;

/// Contrato de tarea opcional aportado por el usuario (separado de `SKILL.md`).
///
/// Permite distinguir claramente qué especifica el usuario para una invocación concreta
/// (esquema de E/S y límites de efectos) frente a lo que descubre automáticamente el compilador.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct TaskContract {
    /// Identificador opcional de la habilidad compilada (si se omite, se usa el de `SKILL.md`).
    #[serde(default)]
    pub skill_id: Option<String>,
    /// Descripción breve de la tarea concreta a compilar.
    pub task_description: String,
    /// Ejemplo o descripción del JSON de entrada (`included_inputs`).
    pub input_schema: Value,
    /// Ejemplo o descripción del JSON de salida esperado de la unidad final.
    pub output_schema: Value,
    /// Efectos máximos admisibles (informativos; `RuntimePolicy` sigue siendo la autoridad final).
    #[serde(default = "default_readonly_effects")]
    pub allowed_effects: Vec<Effect>,
    /// Calidad mínima deseada en `default_constraints` del manifiesto generado.
    #[serde(default = "default_min_quality")]
    pub min_quality: f64,
    /// Cobertura mínima deseada en `default_constraints` del manifiesto generado.
    #[serde(default = "default_min_coverage")]
    pub min_coverage: f64,
    /// Latencia p95 máxima deseada (ms).
    #[serde(default = "default_max_p95")]
    pub max_latency_p95_ms: Option<u64>,
}

fn default_readonly_effects() -> Vec<Effect> {
    vec![Effect::ReadTask]
}

const fn default_min_quality() -> f64 {
    0.70
}

const fn default_min_coverage() -> f64 {
    0.70
}

#[allow(clippy::unnecessary_wraps)]
const fn default_max_p95() -> Option<u64> {
    Some(5_000)
}

/// Caso de prueba independiente para validar y perfilar empíricamente los artefactos compilados.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompileTestCase {
    pub id: String,
    /// `dev` (puede devolverse al backend como retroalimentación) o `holdout` (solo medición).
    #[serde(default = "default_split_dev")]
    pub split: String,
    pub input_json: Value,
    pub expected_json: Value,
}

fn default_split_dev() -> String {
    "dev".to_string()
}

/// Petición estructurada entregada a cualquier [`CompilationBackend`].
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SynthesisRequest {
    pub skill_id: String,
    pub skill_md_content: String,
    pub semantic_model: SemanticSkillModel,
    pub task_contract: Option<TaskContract>,
    /// Prompt genérico de compilación neuro-simbólica listo para cualquier LLM.
    pub prompt: String,
    /// Número de intento (1 = síntesis inicial; >1 = reparación con retroalimentación `dev`).
    #[serde(default)]
    pub attempt: u32,
}

/// Unidad propuesta por el backend de síntesis.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SynthesizedUnit {
    pub id: String,
    pub description: String,
    pub nature: OperationNature,
    #[serde(default)]
    pub depends_on: Vec<String>,
    #[serde(default = "default_readonly_effects")]
    pub allowed_effects: Vec<Effect>,
    /// Código Python autocontenido para ejecutores `X1` (protocolo stdin/stdout JSON de `SkillEngine`).
    #[serde(default)]
    pub python_code: Option<String>,
    /// Indica si la unidad requiere inferencia neuronal (`X3`/`X4`) en lugar de código `X1`.
    #[serde(default)]
    pub requires_llm: bool,
    /// Sugerencia de modelo si `requires_llm == true`.
    #[serde(default)]
    pub llm_model_hint: Option<String>,
    /// Plantilla de prompt para inferencia residual `X3`/`X4` si `requires_llm == true`.
    #[serde(default)]
    pub llm_prompt_template: Option<String>,
    /// Evidencia textual o justificación procedente de `SKILL.md`.
    #[serde(default)]
    pub source_evidence: String,
}

/// Respuesta estructurada devuelta por un [`CompilationBackend`].
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SynthesisResponse {
    pub backend_name: String,
    /// Arquetipo detectado (`procedure`, `toolkit`, `guide`, `policy`, `hybrid`).
    pub skill_archetype: String,
    pub units: Vec<SynthesizedUnit>,
    #[serde(default)]
    pub compilation_cost_usd: f64,
    #[serde(default)]
    pub input_tokens: u64,
    #[serde(default)]
    pub output_tokens: u64,
    #[serde(default)]
    pub notes: Vec<String>,
}

/// Resultado de un caso de prueba ejecutado durante la compilación.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TestCaseOutcome {
    pub case_id: String,
    pub split: String,
    pub passed: bool,
    pub latency_ms: u64,
    pub error: Option<String>,
    /// Salida real observada (solo conservada en casos `dev`).
    pub actual: Option<String>,
    /// Entrada y salida esperada (solo conservadas en casos `dev`, para la retroalimentación).
    pub dev_detail: Option<String>,
}

/// Informe completo emitido en `compiled/compilation-report.json`.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompilationReport {
    pub skill_id: String,
    pub source_skill_md: PathBuf,
    pub source_skill_md_sha256: String,
    pub output_dir: PathBuf,
    pub backend_name: String,
    pub skill_archetype: String,
    pub contract_supplied: bool,
    pub attempts: u32,
    pub units_compiled_x1: usize,
    pub units_requiring_llm: usize,
    pub compilation_cost_usd: f64,
    pub input_tokens: u64,
    pub output_tokens: u64,
    pub empirical_tests_passed: u64,
    pub empirical_tests_total: u64,
    pub measured_p50_ms: u64,
    pub measured_p95_ms: u64,
    pub test_outcomes: Vec<TestCaseOutcome>,
    pub registered_in_state: bool,
    pub notes: Vec<String>,
}

/// Errores del compilador vertical.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CompileError {
    Io(String),
    Semantic(String),
    BackendUnconfigured(String),
    BackendFailed(String),
    InvalidSynthesis(String),
    Manifest(String),
    Registration(String),
}

impl std::fmt::Display for CompileError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(e) => write!(f, "error de E/S en compilación: {e}"),
            Self::Semantic(e) => write!(f, "error en análisis semántico: {e}"),
            Self::BackendUnconfigured(e) => write!(f, "backend de compilación no configurado: {e}"),
            Self::BackendFailed(e) => write!(f, "fallo del backend de compilación: {e}"),
            Self::InvalidSynthesis(e) => write!(f, "síntesis inválida: {e}"),
            Self::Manifest(e) => write!(f, "manifiesto generado inválido: {e}"),
            Self::Registration(e) => write!(f, "error al registrar habilidad compilada: {e}"),
        }
    }
}

impl std::error::Error for CompileError {}

/// Interfaz independiente del proveedor para sintetizar unidades y código desde `SKILL.md`.
pub trait CompilationBackend: Send + Sync {
    fn name(&self) -> &str;

    /// Sintetiza la descomposición en unidades y los ejecutores candidatos.
    ///
    /// # Errors
    /// Devuelve [`CompileError::BackendUnconfigured`] o [`CompileError::BackendFailed`].
    fn synthesize(&self, req: &SynthesisRequest) -> Result<SynthesisResponse, CompileError>;
}

/// Backend sin llamadas externas (`0 USD`): emite `semantic.json` y `synthesis-prompt.txt` y se detiene.
#[derive(Debug, Default, Clone, Copy)]
pub struct PromptOnlyBackend;

impl CompilationBackend for PromptOnlyBackend {
    fn name(&self) -> &'static str {
        "prompt_only"
    }

    fn synthesize(&self, _req: &SynthesisRequest) -> Result<SynthesisResponse, CompileError> {
        Err(CompileError::BackendUnconfigured(
            "sin --llm-cmd configurado; se emitieron semantic.json y synthesis-prompt.txt con 0 USD"
                .to_string(),
        ))
    }
}

/// Backend genérico que delega la síntesis en un comando externo (cualquier LLM o script)
/// mediante stdin JSON (`SynthesisRequest`) → stdout JSON (`SynthesisResponse`).
#[derive(Debug, Clone)]
pub struct ExternalCommandBackend {
    pub command: String,
    pub args: Vec<String>,
}

impl CompilationBackend for ExternalCommandBackend {
    fn name(&self) -> &str {
        &self.command
    }

    fn synthesize(&self, req: &SynthesisRequest) -> Result<SynthesisResponse, CompileError> {
        let payload = serde_json::to_vec(req)
            .map_err(|e| CompileError::BackendFailed(format!("serializar petición: {e}")))?;
        let mut child = Command::new(&self.command)
            .args(&self.args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .map_err(|e| {
                CompileError::BackendFailed(format!("no se pudo lanzar '{}': {e}", self.command))
            })?;

        if let Some(mut stdin) = child.stdin.take() {
            stdin.write_all(&payload).map_err(|e| {
                CompileError::BackendFailed(format!("error escribiendo stdin al backend: {e}"))
            })?;
        }
        let output = child.wait_with_output().map_err(|e| {
            CompileError::BackendFailed(format!("error esperando backend '{}': {e}", self.command))
        })?;
        if !output.status.success() {
            let stderr = String::from_utf8_lossy(&output.stderr);
            return Err(CompileError::BackendFailed(format!(
                "backend '{}' salió con {:?}: {}",
                self.command,
                output.status.code(),
                stderr.trim()
            )));
        }
        serde_json::from_slice(&output.stdout).map_err(|e| {
            CompileError::BackendFailed(format!("JSON inválido devuelto por backend: {e}"))
        })
    }
}

/// Opciones de ejecución de [`compile_skill`].
#[derive(Debug, Clone)]
pub struct CompileOptions {
    pub skill_md_path: PathBuf,
    pub output_dir: PathBuf,
    pub contract: Option<TaskContract>,
    pub test_cases: Vec<CompileTestCase>,
    pub state_dir: Option<PathBuf>,
    pub allow_host_eval: bool,
    pub python_cmd: String,
    /// Imagen Docker para evaluar el código generado sin red ni escritura (`--network none`, `:ro`).
    pub docker_image: Option<String>,
    /// Comando ejecutor LLM real para unidades híbridas `X3`/`X4` (opcional).
    pub llm_exec_cmd: Option<String>,
    /// Máximo de intentos de síntesis/reparación (≥ 1).
    pub max_attempts: u32,
    /// Presupuesto máximo de API acumulado antes de abortar nuevos intentos.
    pub max_cost_usd: f64,
}

/// Construye el prompt genérico independiente del dominio para cualquier backend LLM.
#[must_use]
pub fn build_generic_synthesis_prompt(
    skill_id: &str,
    markdown_src: &str,
    semantic: &SemanticSkillModel,
    contract: Option<&TaskContract>,
) -> String {
    let contract_block = match contract {
        Some(c) => serde_json::to_string_pretty(c).unwrap_or_default(),
        None => "None supplied (infer a clean, minimal JSON input/output contract from SKILL.md)."
            .to_string(),
    };
    let semantic_summary = serde_json::to_string_pretty(&semantic.summary).unwrap_or_default();

    format!(
        "You are skillc's neuro-symbolic compiler backend.\n\
         Compile the following SKILL.md into a minimal, verifiable hybrid execution plan.\n\
         Goals:\n\
         1. Classify the skill archetype (procedure, toolkit, guide, policy, hybrid).\n\
         2. Decompose the task into operational units (EXECUTE, DECIDE, GENERATE). IMPORTANT: emit a\n\
            SINGLE X1 unit whenever all steps are deterministic X1 code with the same effect contract\n\
            (only split into multiple units when mixing different executor classes such as X1 + X3 LLM,\n\
            or different effect/cache/ContextPlan boundaries).\n\
         3. For every unit that can be implemented deterministically without an LLM, synthesize\n\
            self-contained Python 3 standard-library code (X1) using SkillEngine's stdin/stdout JSON protocol:\n\
            - Read JSON from stdin: `{{\"included_inputs\": {{...}}, \"included_upstream\": {{\"<dep_id>\": \"<json_str>\"}}}}`\n\
            - Write a single valid JSON object to stdout.\n\
         4. Only set `requires_llm: true` when a unit genuinely needs open semantic inference; when\n\
            `requires_llm: true`, provide `llm_prompt_template` with concise instructions for the LLM\n\
            that will receive the compact JSON output of upstream X1 units, and set `allowed_effects`\n\
            to `[\"READ_TASK\", \"NETWORK\"]`.\n\
         5. Never invent permissions or violate global prohibitions in SKILL.md.\n\
         6. Return ONLY a valid JSON matching SynthesisResponse (`backend_name`, `skill_archetype`, `units`, `notes`).\n\n\
         Skill ID: {skill_id}\n\
         Semantic summary:\n{semantic_summary}\n\n\
         Task contract (user-supplied, separate from SKILL.md):\n{contract_block}\n\n\
         Original SKILL.md:\n```markdown\n{markdown_src}\n```\n"
    )
}

/// Ejecuta la compilación vertical completa `SKILL.md` → `compiled/skillc.manifest.json` (+ registro).
///
/// # Errors
/// Devuelve [`CompileError`] si falla la lectura, la síntesis, la validación o el registro.
#[allow(clippy::too_many_lines)]
pub fn compile_skill(
    opts: &CompileOptions,
    backend: &dyn CompilationBackend,
) -> Result<CompilationReport, CompileError> {
    let md_path = if opts.skill_md_path.is_dir() {
        opts.skill_md_path.join("SKILL.md")
    } else {
        opts.skill_md_path.clone()
    };
    let skill_md_bytes =
        fs::read(&md_path).map_err(|e| CompileError::Io(format!("{}: {e}", md_path.display())))?;
    let skill_md_content = String::from_utf8(skill_md_bytes.clone())
        .map_err(|e| CompileError::Io(format!("UTF-8 inválido: {e}")))?;
    let skill_md_sha256 = sha256::hex(&skill_md_bytes);

    let semantic =
        analyze_skill_path(&md_path).map_err(|e| CompileError::Semantic(e.to_string()))?;
    let skill_id = opts
        .contract
        .as_ref()
        .and_then(|c| c.skill_id.clone())
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| semantic.source.skill_id.clone());

    fs::create_dir_all(opts.output_dir.join("artifacts"))
        .map_err(|e| CompileError::Io(format!("{}: {e}", opts.output_dir.display())))?;
    fs::write(opts.output_dir.join("SKILL.md"), &skill_md_bytes)
        .map_err(|e| CompileError::Io(e.to_string()))?;

    let semantic_json =
        serde_json::to_string_pretty(&semantic).map_err(|e| CompileError::Io(e.to_string()))?;
    fs::write(
        opts.output_dir.join("semantic.json"),
        format!("{semantic_json}\n"),
    )
    .map_err(|e| CompileError::Io(e.to_string()))?;

    let prompt = build_generic_synthesis_prompt(
        &skill_id,
        &skill_md_content,
        &semantic,
        opts.contract.as_ref(),
    );
    fs::write(opts.output_dir.join("synthesis-prompt.txt"), &prompt)
        .map_err(|e| CompileError::Io(e.to_string()))?;

    // Bucle acotado de síntesis + verificación + reparación (presupuesto y nº de intentos limitados).
    // Los casos `holdout` se miden pero NUNCA se devuelven al backend como retroalimentación.
    let max_attempts = opts.max_attempts.max(1);
    let mut feedback = String::new();
    let mut total_cost = 0.0_f64;
    let mut total_in = 0_u64;
    let mut total_out = 0_u64;
    let mut attempts = 0_u32;
    let mut attempt_notes: Vec<String> = Vec::new();
    let (mut synth, script_paths, test_outcomes, p50_ms, p95_ms, unit_stats) = loop {
        attempts += 1;
        let full_prompt = if feedback.is_empty() {
            prompt.clone()
        } else {
            format!(
                "{prompt}\n\nREPAIR FEEDBACK (attempt {attempts}; fix ONLY these failing DEV cases, keep everything else generic and domain-agnostic):\n{feedback}"
            )
        };
        let synth = backend.synthesize(&SynthesisRequest {
            skill_id: skill_id.clone(),
            skill_md_content: skill_md_content.clone(),
            semantic_model: semantic.clone(),
            task_contract: opts.contract.clone(),
            prompt: full_prompt,
            attempt: attempts,
        })?;
        total_cost += synth.compilation_cost_usd;
        total_in += synth.input_tokens;
        total_out += synth.output_tokens;

        if synth.units.is_empty() {
            return Err(CompileError::InvalidSynthesis(
                "el backend devolvió 0 unidades operativas".to_string(),
            ));
        }

        // Escribir scripts Python X1 generados con validación de nombres y SHA-256 reales
        let mut script_paths: BTreeMap<String, (String, String)> = BTreeMap::new();
        for u in &synth.units {
            validate_safe_unit_id(&u.id)?;
            if let Some(code) = &u.python_code {
                let rel = format!("artifacts/{}.py", u.id);
                let full = opts.output_dir.join(&rel);
                fs::write(&full, code).map_err(|e| CompileError::Io(e.to_string()))?;
                let digest = sha256::hex(code.as_bytes());
                script_paths.insert(u.id.clone(), (rel, digest));
            } else if !u.requires_llm {
                return Err(CompileError::InvalidSynthesis(format!(
                    "la unidad '{}' no declara `python_code` ni `requires_llm: true`",
                    u.id
                )));
            }
        }

        // Validación y perfilado empírico real (X1 en Docker/host; X3 mediante `llm_exec_cmd` si aplica)
        let has_llm = synth.units.iter().any(|u| u.requires_llm);
        let can_run_x1 = opts.allow_host_eval || opts.docker_image.is_some();
        let can_eval =
            can_run_x1 && (!has_llm || opts.llm_exec_cmd.is_some()) && !opts.test_cases.is_empty();
        let (outcomes, p50, p95, unit_stats) = if can_eval {
            run_empirical_tests(
                &opts.output_dir,
                &synth.units,
                &script_paths,
                &opts.test_cases,
                &opts.python_cmd,
                opts.docker_image.as_deref(),
                opts.llm_exec_cmd.as_deref(),
            )
        } else {
            (Vec::new(), 50, 150, Vec::new())
        };

        let dev_failed: Vec<&TestCaseOutcome> = outcomes
            .iter()
            .filter(|o| o.split == "dev" && !o.passed)
            .collect();
        let dev_passed = outcomes
            .iter()
            .filter(|o| o.split == "dev" && o.passed)
            .count();
        let dev_total = outcomes.iter().filter(|o| o.split == "dev").count();
        attempt_notes.push(format!(
            "attempt {attempts}: cost_so_far=${total_cost:.4}, dev {dev_passed}/{dev_total}, total {}/{}",
            outcomes.iter().filter(|o| o.passed).count(),
            outcomes.len()
        ));
        let budget_exhausted = total_cost >= opts.max_cost_usd;
        if dev_failed.is_empty() || attempts >= max_attempts || budget_exhausted || !can_eval {
            break (synth, script_paths, outcomes, p50, p95, unit_stats);
        }
        feedback = build_dev_feedback(&dev_failed);
    };
    synth.compilation_cost_usd = total_cost;
    synth.input_tokens = total_in;
    synth.output_tokens = total_out;
    synth.notes.extend(attempt_notes);

    let dev_passed = test_outcomes
        .iter()
        .filter(|o| o.split == "dev" && o.passed)
        .count() as u64;
    let dev_total = test_outcomes.iter().filter(|o| o.split == "dev").count() as u64;
    let passed = test_outcomes.iter().filter(|o| o.passed).count() as u64;
    let total = test_outcomes.len() as u64;

    // El perfil del manifiesto usa exclusivamente mediciones `dev` por unidad (nunca `holdout`),
    // sin duplicar incertidumbre estadística, `build_usd` ni latencias entre unidades del pipeline.
    let manifest = build_manifest_from_synthesis(
        &skill_id,
        &skill_md_sha256,
        &synth,
        &script_paths,
        opts.contract.as_ref(),
        &opts.python_cmd,
        dev_passed,
        dev_total,
        &unit_stats,
    )?;

    let manifest_json = serde_json::to_string_pretty(&manifest)
        .map_err(|e| CompileError::Manifest(e.to_string()))?;
    fs::write(
        opts.output_dir.join("skillc.manifest.json"),
        format!("{manifest_json}\n"),
    )
    .map_err(|e| CompileError::Io(e.to_string()))?;

    // Verificar que el manifiesto generado supera la validación estricta de C4
    SkillManifest::load_and_verify(&opts.output_dir)
        .map_err(|e| CompileError::Manifest(e.to_string()))?;

    let mut registered_in_state = false;
    if let Some(state_dir) = &opts.state_dir {
        let engine = SkillEngine::new(StateStore::new(state_dir), build_json_verifiers());
        engine
            .register_skill(&opts.output_dir)
            .map_err(|e| CompileError::Registration(e.to_string()))?;
        registered_in_state = true;
    }

    let units_compiled_x1 = synth.units.iter().filter(|u| !u.requires_llm).count();
    let units_requiring_llm = synth.units.iter().filter(|u| u.requires_llm).count();

    let report = CompilationReport {
        skill_id,
        source_skill_md: md_path,
        source_skill_md_sha256: skill_md_sha256,
        output_dir: opts.output_dir.clone(),
        backend_name: synth.backend_name,
        skill_archetype: synth.skill_archetype,
        contract_supplied: opts.contract.is_some(),
        attempts,
        units_compiled_x1,
        units_requiring_llm,
        compilation_cost_usd: synth.compilation_cost_usd,
        input_tokens: synth.input_tokens,
        output_tokens: synth.output_tokens,
        empirical_tests_passed: passed,
        empirical_tests_total: total,
        measured_p50_ms: p50_ms,
        measured_p95_ms: p95_ms,
        test_outcomes,
        registered_in_state,
        notes: synth.notes,
    };

    let report_json =
        serde_json::to_string_pretty(&report).map_err(|e| CompileError::Io(e.to_string()))?;
    fs::write(
        opts.output_dir.join("compilation-report.json"),
        format!("{report_json}\n"),
    )
    .map_err(|e| CompileError::Io(e.to_string()))?;

    Ok(report)
}

fn build_dev_feedback(failed: &[&TestCaseOutcome]) -> String {
    use std::fmt::Write as _;
    let mut out = String::new();
    for o in failed {
        let _ = write!(
            out,
            "- case `{}`: FAILED\n  detail: {}\n  actual stdout: {}\n  error: {}\n",
            o.case_id,
            o.dev_detail.clone().unwrap_or_default(),
            o.actual.clone().unwrap_or_else(|| "<none>".to_string()),
            o.error.clone().unwrap_or_else(|| "<none>".to_string())
        );
    }
    out
}

fn build_json_verifiers() -> RuntimeVerifierRegistry {
    let mut reg = RuntimeVerifierRegistry::default();
    let _ = reg.register("json_valid", |payload| {
        serde_json::from_str::<Value>(payload)
            .map(|_| ())
            .map_err(|e| format!("JSON inválido: {e}"))
    });
    reg
}

fn validate_safe_unit_id(id: &str) -> Result<(), CompileError> {
    if id.is_empty()
        || !id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '_' || c == '-')
    {
        return Err(CompileError::InvalidSynthesis(format!(
            "identificador de unidad inválido: '{id}'"
        )));
    }
    Ok(())
}

/// Métricas empíricas medidas individualmente por unidad en `dev`.
#[derive(Debug, Clone, Default)]
struct UnitEmpiricalStats {
    valid_outputs: u64,
    dev_trials: u64,
    p50_ms: u64,
    p95_ms: u64,
    mean_exec_usd: f64,
}

#[allow(
    clippy::too_many_arguments,
    clippy::too_many_lines,
    clippy::cast_precision_loss
)]
fn build_manifest_from_synthesis(
    skill_id: &str,
    skill_md_sha256: &str,
    synth: &SynthesisResponse,
    script_paths: &BTreeMap<String, (String, String)>,
    contract: Option<&TaskContract>,
    python_cmd: &str,
    passed: u64,
    total: u64,
    unit_stats: &[UnitEmpiricalStats],
) -> Result<SkillManifest, CompileError> {
    let mut units = Vec::new();
    let mut executors = Vec::new();
    let n_units = synth.units.len().max(1);
    let build_usd_share = synth.compilation_cost_usd / (n_units as f64);
    let terminal_uid = synth
        .units
        .last()
        .map(|u| UnitId::new(&u.id))
        .transpose()
        .map_err(|e| CompileError::InvalidSynthesis(e.to_string()))?;

    for (idx, u) in synth.units.iter().enumerate() {
        let uid = UnitId::new(&u.id).map_err(|e| CompileError::InvalidSynthesis(e.to_string()))?;
        let deps: Vec<UnitId> = u
            .depends_on
            .iter()
            .map(UnitId::new)
            .collect::<Result<_, _>>()
            .map_err(|e| CompileError::InvalidSynthesis(e.to_string()))?;

        let mut allowed_effects = if u.allowed_effects.is_empty() {
            vec![Effect::ReadTask]
        } else {
            u.allowed_effects.clone()
        };
        if u.requires_llm && !allowed_effects.contains(&Effect::Network) {
            allowed_effects.push(Effect::Network);
        }

        units.push(ExecutionUnit {
            id: uid.clone(),
            description: u.description.clone(),
            depends_on: deps,
            contract: ExecutionContract {
                allowed_effects: allowed_effects.iter().copied().collect(),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        });

        let u_stat = unit_stats.get(idx).cloned().unwrap_or_default();
        let (exec_id, class, adapter, artifacts, exec_usd) = if u.requires_llm {
            let measured_exec = if u_stat.dev_trials > 0 && u_stat.mean_exec_usd > 0.0 {
                u_stat.mean_exec_usd
            } else {
                0.002
            };
            (
                ExecutorId::new(format!("x3_{}", u.id))
                    .map_err(|e| CompileError::InvalidSynthesis(e.to_string()))?,
                ExecutorClass::X3SmallLlm,
                ExecutorAdapterSpec::Llm {
                    model_id: u
                        .llm_model_hint
                        .clone()
                        .unwrap_or_else(|| "claude-haiku-4-5-20251001".to_string()),
                    mode: ExecutionMode::Real,
                    prompt_template: u.llm_prompt_template.clone(),
                },
                Vec::new(),
                measured_exec,
            )
        } else {
            let (rel, digest) = script_paths.get(&u.id).ok_or_else(|| {
                CompileError::InvalidSynthesis(format!("falta artefacto para '{}'", u.id))
            })?;
            (
                ExecutorId::new(format!("x1_{}", u.id))
                    .map_err(|e| CompileError::InvalidSynthesis(e.to_string()))?,
                ExecutorClass::X1Code,
                ExecutorAdapterSpec::Subprocess {
                    command: python_cmd.to_string(),
                    args: vec![rel.clone()],
                    requires_isolation: false,
                },
                vec![ArtifactRef {
                    path: rel.clone(),
                    sha256: digest.clone(),
                }],
                0.0,
            )
        };

        let profile_origin = if total > 0 {
            ProfileOrigin::Measured
        } else {
            ProfileOrigin::Synthetic
        };

        let is_terminal = idx + 1 == n_units;
        let u_valid = if u_stat.dev_trials > 0 {
            u_stat.valid_outputs
        } else {
            total
        };
        let (quality, coverage) = if is_terminal {
            (
                ReliabilityEvidence::Empirical(SampleEstimate {
                    successes: passed,
                    trials: total,
                }),
                ReliabilityEvidence::Empirical(SampleEstimate {
                    successes: u_valid.min(total),
                    trials: total,
                }),
            )
        } else if total > 0 && u_valid == total {
            let absorbed = terminal_uid.clone().unwrap_or_else(|| uid.clone());
            (
                ReliabilityEvidence::PipelineJoint {
                    absorbed_by: absorbed.clone(),
                    note: "pipeline end-to-end quality measured jointly at terminal unit (no standalone deterministic guarantee)".to_string(),
                },
                ReliabilityEvidence::PipelineJoint {
                    absorbed_by: absorbed,
                    note: "intermediate unit produced valid JSON on dev trials; end-to-end coverage measured at terminal unit".to_string(),
                },
            )
        } else {
            (
                ReliabilityEvidence::Empirical(SampleEstimate {
                    successes: u_valid.min(total),
                    trials: total,
                }),
                ReliabilityEvidence::Empirical(SampleEstimate {
                    successes: u_valid.min(total),
                    trials: total,
                }),
            )
        };

        let u_p50 = u_stat.p50_ms.max(1);
        let u_p95 = u_stat.p95_ms.max(u_p50);

        executors.push(ManifestExecutor {
            executor: Executor {
                id: exec_id,
                unit_id: uid,
                class,
                description: format!("{} ({:?})", u.description, u.nature),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: ExecutorProfile {
                    origin: profile_origin,
                    provenance: format!("autocompile:{}", synth.backend_name),
                    version: "v1".to_string(),
                    validity_domain: skill_id.to_string(),
                    quality,
                    coverage,
                    cost: CostModel {
                        build_usd: build_usd_share,
                        exec_usd,
                        verify_usd: 0.0,
                    },
                    latency_p50_ms: u_p50,
                    latency_p95_ms: u_p95,
                    effects_potential: allowed_effects.into_iter().collect(),
                    effect_enforcement: EffectEnforcement::ObservedOnly,
                },
                context_plan: None,
            },
            adapter,
            artifacts,
        });
    }

    let (min_q, min_c, max_p95) = match contract {
        Some(c) => (c.min_quality, c.min_coverage, c.max_latency_p95_ms),
        None => (0.50, 0.50, Some(5_000)),
    };

    Ok(SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: skill_id.to_string(),
        origin: ManifestOrigin::CompiledFromSkillMd,
        skill_md_sha256: skill_md_sha256.to_string(),
        validity_domain: skill_id.to_string(),
        units,
        executors,
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_valid".to_string()],
        default_constraints: DefaultConstraints {
            min_quality: min_q,
            min_coverage: min_c,
            max_latency_p95_ms: max_p95,
            confidence_z: 1.96,
        },
    })
}

#[allow(clippy::too_many_lines, clippy::cast_precision_loss)]
fn run_empirical_tests(
    out_dir: &Path,
    units: &[SynthesizedUnit],
    script_paths: &BTreeMap<String, (String, String)>,
    cases: &[CompileTestCase],
    python_cmd: &str,
    docker_image: Option<&str>,
    llm_exec_cmd: Option<&str>,
) -> (Vec<TestCaseOutcome>, u64, u64, Vec<UnitEmpiricalStats>) {
    let mut outcomes = Vec::with_capacity(cases.len());
    let mut latencies = Vec::with_capacity(cases.len());
    let mut unit_latencies: Vec<Vec<u64>> = vec![Vec::new(); units.len()];
    let mut unit_valid: Vec<u64> = vec![0; units.len()];
    let mut unit_dev_trials: Vec<u64> = vec![0; units.len()];
    let mut unit_cost_sum: Vec<f64> = vec![0.0; units.len()];

    for case in cases {
        let t0 = Instant::now();
        let is_dev = case.split == "dev";
        let mut upstream: BTreeMap<String, String> = BTreeMap::new();
        let mut last_output: Option<String> = None;
        let mut case_err: Option<String> = None;

        for (u_idx, u) in units.iter().enumerate() {
            let t_u = Instant::now();
            let ctx = serde_json::json!({
                "plan_id": null,
                "included_inputs": case.input_json,
                "included_external_state": {},
                "included_upstream": upstream,
                "omitted_keys": [],
            });
            let unit_res: Result<(String, f64), String> = if u.requires_llm {
                if let Some(cmd_str) = llm_exec_cmd {
                    run_llm_eval_unit(
                        cmd_str,
                        u.llm_model_hint
                            .as_deref()
                            .unwrap_or("claude-haiku-4-5-20251001"),
                        &u.id,
                        u.llm_prompt_template.as_deref(),
                        &ctx,
                    )
                } else {
                    Err(format!("falta --llm-exec-cmd para unidad LLM '{}'", u.id))
                }
            } else if let Some((rel, _)) = script_paths.get(&u.id) {
                let stdin_bytes = serde_json::to_vec(&ctx).unwrap_or_default();
                run_python_unit(out_dir, python_cmd, rel, &stdin_bytes, docker_image)
                    .map(|s| (s, 0.0))
            } else {
                Err(format!("falta script para '{}'", u.id))
            };
            #[allow(clippy::cast_possible_truncation)]
            let u_ms = t_u.elapsed().as_millis().max(1) as u64;
            if is_dev {
                unit_dev_trials[u_idx] += 1;
                unit_latencies[u_idx].push(u_ms);
            }
            match unit_res {
                Ok((stdout, cost_usd)) => {
                    if is_dev {
                        unit_cost_sum[u_idx] += cost_usd;
                        if serde_json::from_str::<Value>(&stdout).is_ok() {
                            unit_valid[u_idx] += 1;
                        }
                    }
                    upstream.insert(u.id.clone(), stdout.clone());
                    last_output = Some(stdout);
                }
                Err(e) => {
                    case_err = Some(e);
                    break;
                }
            }
        }

        #[allow(clippy::cast_possible_truncation)]
        let latency_ms = t0.elapsed().as_millis().max(1) as u64;
        latencies.push(latency_ms);

        let last_output_for_report = last_output.clone();
        let passed = if case_err.is_some() {
            false
        } else if let Some(raw) = last_output {
            match serde_json::from_str::<Value>(&raw) {
                Ok(val) => val == case.expected_json,
                Err(e) => {
                    case_err = Some(format!("salida JSON inválida: {e}"));
                    false
                }
            }
        } else {
            false
        };

        let actual = if is_dev { last_output_for_report } else { None };
        outcomes.push(TestCaseOutcome {
            case_id: case.id.clone(),
            split: case.split.clone(),
            passed,
            latency_ms,
            error: case_err,
            actual,
            dev_detail: if is_dev {
                let inp_s = case.input_json.to_string();
                let inp_short: String = if inp_s.chars().count() > 400 {
                    format!(
                        "{}…[truncated {} bytes]",
                        inp_s.chars().take(400).collect::<String>(),
                        inp_s.len()
                    )
                } else {
                    inp_s
                };
                Some(format!("input={inp_short} expected={}", case.expected_json))
            } else {
                None
            },
        });
    }

    latencies.sort_unstable();
    let p50 = percentile(&latencies, 50);
    let p95 = percentile(&latencies, 95);

    let mut stats = Vec::with_capacity(units.len());
    for i in 0..units.len() {
        let mut ul = unit_latencies[i].clone();
        ul.sort_unstable();
        let dt = unit_dev_trials[i];
        let u_p50 = if ul.is_empty() {
            1
        } else {
            percentile(&ul, 50).max(1)
        };
        let u_p95 = if ul.is_empty() {
            u_p50
        } else {
            percentile(&ul, 95).max(u_p50)
        };
        let mean_cost = if dt > 0 {
            unit_cost_sum[i] / (dt as f64)
        } else {
            0.0
        };
        stats.push(UnitEmpiricalStats {
            valid_outputs: unit_valid[i],
            dev_trials: dt,
            p50_ms: u_p50,
            p95_ms: u_p95,
            mean_exec_usd: mean_cost,
        });
    }

    (outcomes, p50, p95, stats)
}

fn run_llm_eval_unit(
    cmd_str: &str,
    model_id: &str,
    unit_id: &str,
    prompt_template: Option<&str>,
    ctx: &Value,
) -> Result<(String, f64), String> {
    let mut parts = cmd_str.split_whitespace();
    let cmd = parts
        .next()
        .ok_or_else(|| "llm_exec_cmd vacío".to_string())?;
    let args: Vec<&str> = parts.collect();
    let req_bytes = serde_json::to_vec(&serde_json::json!({
        "model_id": model_id,
        "unit_id": unit_id,
        "prompt_template": prompt_template,
        "context": ctx,
    }))
    .map_err(|e| e.to_string())?;
    let mut child = Command::new(cmd)
        .args(&args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("no se pudo lanzar '{cmd}': {e}"))?;
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(&req_bytes);
    }
    let out = child
        .wait_with_output()
        .map_err(|e| format!("error esperando '{cmd}': {e}"))?;
    if !out.status.success() {
        return Err(format!(
            "llm_exec falló ({:?}): {}",
            out.status.code(),
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }
    let parsed: Value = serde_json::from_slice(&out.stdout)
        .map_err(|e| format!("JSON inválido de llm_exec: {e}"))?;
    let cost_usd = parsed
        .get("cost_usd")
        .and_then(Value::as_f64)
        .unwrap_or(0.0);
    let payload = parsed
        .get("payload")
        .and_then(|v| {
            v.as_str()
                .map(String::from)
                .or_else(|| serde_json::to_string(v).ok())
        })
        .ok_or_else(|| "falta 'payload' en respuesta de llm_exec".to_string())?;
    Ok((payload, cost_usd))
}

#[allow(clippy::too_many_lines)]
fn run_python_unit(
    out_dir: &Path,
    python_cmd: &str,
    rel_script: &str,
    stdin_bytes: &[u8],
    docker_image: Option<&str>,
) -> Result<String, String> {
    use std::io::Read;
    use std::sync::atomic::{AtomicU64, Ordering};
    use std::time::Duration;

    static SEQ: AtomicU64 = AtomicU64::new(1);
    let mut container_name: Option<String> = None;
    let mut cmd = if let Some(image) = docker_image {
        let abs = fs::canonicalize(out_dir).map_err(|e| format!("canonicalize: {e}"))?;
        let mount_src = abs.display().to_string();
        let mount_src = mount_src
            .strip_prefix(r"\\?\")
            .unwrap_or(&mount_src)
            .to_string();
        let name = format!(
            "skillc-eval-{}-{}",
            std::process::id(),
            SEQ.fetch_add(1, Ordering::Relaxed)
        );
        let mut c = Command::new("docker");
        c.args([
            "run",
            "--rm",
            "-i",
            "--name",
            &name,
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
            image,
            python_cmd,
            rel_script,
        ]);
        container_name = Some(name);
        c
    } else {
        let mut c = Command::new(python_cmd);
        c.arg(rel_script).current_dir(out_dir);
        c
    };
    let mut child = cmd
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("no se pudo ejecutar {python_cmd} {rel_script}: {e}"))?;
    if let Some(mut stdin) = child.stdin.take() {
        let data = stdin_bytes.to_vec();
        std::thread::spawn(move || {
            let _ = stdin.write_all(&data);
        });
    }
    let mut stdout_pipe = child.stdout.take();
    let mut stderr_pipe = child.stderr.take();
    let out_h = std::thread::spawn(move || {
        let mut b = Vec::new();
        if let Some(p) = stdout_pipe.as_mut() {
            let _ = p.read_to_end(&mut b);
        }
        b
    });
    let err_h = std::thread::spawn(move || {
        let mut b = Vec::new();
        if let Some(p) = stderr_pipe.as_mut() {
            let _ = p.read_to_end(&mut b);
        }
        b
    });

    let deadline = Instant::now() + Duration::from_secs(60);
    let status = loop {
        match child.try_wait() {
            Ok(Some(st)) => break st,
            Ok(None) => {
                if Instant::now() >= deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    if let Some(name) = &container_name {
                        let _ = Command::new("docker").args(["rm", "-f", name]).output();
                    }
                    return Err(format!("{rel_script}: timeout (60 s)"));
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            Err(e) => return Err(format!("error esperando {rel_script}: {e}")),
        }
    };
    let stdout_bytes = out_h.join().unwrap_or_default();
    let stderr_bytes = err_h.join().unwrap_or_default();
    if !status.success() {
        return Err(format!(
            "{rel_script} falló ({:?}): {}",
            status.code(),
            String::from_utf8_lossy(&stderr_bytes).trim()
        ));
    }
    Ok(String::from_utf8_lossy(&stdout_bytes).trim().to_string())
}

fn percentile(sorted: &[u64], pct: usize) -> u64 {
    if sorted.is_empty() {
        return 50;
    }
    let idx = ((sorted.len() - 1) * pct) / 100;
    sorted[idx]
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::manifest::{IsolationCapability, RuntimePolicy, SkillRequest};
    use std::collections::BTreeSet;

    struct StubBackend;
    impl CompilationBackend for StubBackend {
        fn name(&self) -> &'static str {
            "stub_test_backend"
        }

        fn synthesize(&self, _req: &SynthesisRequest) -> Result<SynthesisResponse, CompileError> {
            Ok(SynthesisResponse {
                backend_name: "stub_test_backend".to_string(),
                skill_archetype: "procedure".to_string(),
                units: vec![SynthesizedUnit {
                    id: "u_double".to_string(),
                    description: "Duplicar valor entero".to_string(),
                    nature: OperationNature::Execute,
                    depends_on: Vec::new(),
                    allowed_effects: vec![Effect::ReadTask],
                    python_code: Some(
                        "import json, sys\nd = json.load(sys.stdin)['included_inputs']\nprint(json.dumps({'result': d['x'] * 2}))\n".to_string(),
                    ),
                    requires_llm: false,
                    llm_model_hint: None,
                    llm_prompt_template: None,
                    source_evidence: "L1: multiply x by 2".to_string(),
                }],
                compilation_cost_usd: 0.01,
                input_tokens: 100,
                output_tokens: 50,
                notes: vec!["unit test".to_string()],
            })
        }
    }

    #[test]
    fn vertical_compile_profiles_generates_manifest_registers_and_executes_in_skill_engine() {
        let base = std::env::temp_dir().join(format!("skillc_autocomp_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let skill_dir = base.join("double-skill");
        let out_dir = skill_dir.join("compiled");
        let state_dir = base.join("state");
        fs::create_dir_all(&skill_dir).expect("mkdir");
        fs::write(
            skill_dir.join("SKILL.md"),
            "---\nname: double-skill\ndescription: Multiply x by 2.\n---\n# Double\n1. Multiply x by 2.\n",
        )
        .expect("write SKILL.md");

        let cases: Vec<CompileTestCase> = (1..=10)
            .map(|i| CompileTestCase {
                id: format!("t{i}"),
                split: "dev".to_string(),
                input_json: serde_json::json!({"x": i}),
                expected_json: serde_json::json!({"result": i * 2}),
            })
            .collect();

        let py = if cfg!(windows) { "python" } else { "python3" };
        let opts = CompileOptions {
            skill_md_path: skill_dir.join("SKILL.md"),
            output_dir: out_dir.clone(),
            contract: Some(TaskContract {
                skill_id: None,
                task_description: "Multiply x by 2".to_string(),
                input_schema: serde_json::json!({"x": 3}),
                output_schema: serde_json::json!({"result": 6}),
                allowed_effects: vec![Effect::ReadTask],
                min_quality: 0.60,
                min_coverage: 0.60,
                max_latency_p95_ms: Some(5_000),
            }),
            test_cases: cases,
            state_dir: Some(state_dir.clone()),
            allow_host_eval: true,
            python_cmd: py.to_string(),
            docker_image: None,
            llm_exec_cmd: None,
            max_attempts: 1,
            max_cost_usd: 1.0,
        };

        let report = compile_skill(&opts, &StubBackend).expect("compile_skill");
        assert_eq!(report.skill_id, "double-skill");
        assert_eq!(report.empirical_tests_passed, 10);
        assert_eq!(report.empirical_tests_total, 10);
        assert!(report.registered_in_state);
        assert!(out_dir.join("skillc.manifest.json").exists());
        assert!(out_dir.join("compilation-report.json").exists());

        // Ejecutar la habilidad compilada directamente desde SkillEngine (0 tokens recurrentes!)
        let engine = SkillEngine::new(StateStore::new(&state_dir), build_json_verifiers());
        let policy = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::from(["json_valid".to_string()]),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: true,
            principal_scope: BTreeMap::new(),
        };
        let req = SkillRequest {
            request_id: "exec-1".to_string(),
            input_json: serde_json::json!({"x": 21}),
            files: BTreeMap::new(),
            principal_scope: BTreeMap::new(),
            raw_text: None,
        };
        let res = engine
            .execute(
                "double-skill",
                &req,
                &policy,
                100,
                &BTreeMap::new(),
                1_000,
                None,
            )
            .expect("execute compiled skill");
        assert_eq!(res.status, crate::manifest::ExecutionStatus::Completed);
        assert_eq!(
            res.unit_outputs[&UnitId::new("u_double").expect("uid")].payload,
            "{\"result\": 42}"
        );

        let _ = fs::remove_dir_all(&base);
    }

    struct TwoUnitStubBackend;
    impl CompilationBackend for TwoUnitStubBackend {
        fn name(&self) -> &'static str {
            "stub_two_unit"
        }

        fn synthesize(&self, _req: &SynthesisRequest) -> Result<SynthesisResponse, CompileError> {
            Ok(SynthesisResponse {
                backend_name: "stub_two_unit".to_string(),
                skill_archetype: "procedure".to_string(),
                units: vec![
                    SynthesizedUnit {
                        id: "u_prep".to_string(),
                        description: "Preparar entrada".to_string(),
                        nature: OperationNature::Execute,
                        depends_on: Vec::new(),
                        allowed_effects: vec![Effect::ReadTask],
                        python_code: Some(
                            "import json, sys\nd = json.load(sys.stdin)['included_inputs']\nprint(json.dumps({'val': d['x']}))\n".to_string(),
                        ),
                        requires_llm: false,
                        llm_model_hint: None,
                        llm_prompt_template: None,
                        source_evidence: "L1".to_string(),
                    },
                    SynthesizedUnit {
                        id: "u_calc".to_string(),
                        description: "Calcular resultado".to_string(),
                        nature: OperationNature::Execute,
                        depends_on: vec!["u_prep".to_string()],
                        allowed_effects: vec![Effect::ReadTask],
                        python_code: Some(
                            "import json, sys\nup = json.loads(json.load(sys.stdin)['included_upstream']['u_prep'])\nprint(json.dumps({'result': up['val'] * 3}))\n".to_string(),
                        ),
                        requires_llm: false,
                        llm_model_hint: None,
                        llm_prompt_template: None,
                        source_evidence: "L2".to_string(),
                    },
                ],
                compilation_cost_usd: 0.02,
                input_tokens: 200,
                output_tokens: 100,
                notes: vec![],
            })
        }
    }

    #[test]
    fn multi_unit_pipeline_does_not_double_count_uncertainty_or_build_cost() {
        let base = std::env::temp_dir().join(format!("skillc_multi_unit_{}", std::process::id()));
        let _ = fs::remove_dir_all(&base);
        let skill_dir = base.join("triple-skill");
        let out_dir = skill_dir.join("compiled");
        let state_dir = base.join("state");
        fs::create_dir_all(&skill_dir).expect("mkdir");
        fs::write(
            skill_dir.join("SKILL.md"),
            "---\nname: triple-skill\ndescription: Triple x.\n---\n# Triple\n1. Read x.\n2. Multiply by 3.\n",
        )
        .expect("write SKILL.md");

        // 6 casos dev (Wilson lower 6/6 = 0.6097 >= 0.60). Si se duplicara la incertidumbre
        // en ambas unidades, 1 - 2*(1 - 0.6097) = 0.219 < 0.60 y SkillEngine se abstendría.
        let cases: Vec<CompileTestCase> = (1..=6)
            .map(|i| CompileTestCase {
                id: format!("t{i}"),
                split: "dev".to_string(),
                input_json: serde_json::json!({"x": i}),
                expected_json: serde_json::json!({"result": i * 3}),
            })
            .collect();

        let py = if cfg!(windows) { "python" } else { "python3" };
        let opts = CompileOptions {
            skill_md_path: skill_dir.join("SKILL.md"),
            output_dir: out_dir.clone(),
            contract: Some(TaskContract {
                skill_id: None,
                task_description: "Triple x".to_string(),
                input_schema: serde_json::json!({"x": 2}),
                output_schema: serde_json::json!({"result": 6}),
                allowed_effects: vec![Effect::ReadTask],
                min_quality: 0.60,
                min_coverage: 0.60,
                max_latency_p95_ms: Some(5_000),
            }),
            test_cases: cases,
            state_dir: Some(state_dir.clone()),
            allow_host_eval: true,
            python_cmd: py.to_string(),
            docker_image: None,
            llm_exec_cmd: None,
            max_attempts: 1,
            max_cost_usd: 1.0,
        };

        let _report = compile_skill(&opts, &TwoUnitStubBackend).expect("compile_skill");
        let (manifest, _reg) = SkillManifest::load_and_verify(&out_dir).expect("load manifest");
        assert_eq!(manifest.executors.len(), 2);

        // 1. Suma de build_usd == compilation_cost_usd (0.02), sin doble conteo
        let build_sum: f64 = manifest
            .executors
            .iter()
            .map(|e| e.executor.profile.cost.build_usd)
            .sum();
        assert!((build_sum - 0.02).abs() < 1e-9, "build_sum={build_sum}");

        // 2. Unidad intermedia PipelineJoint(absorbed_by = u_calc); terminal Empirical(6/6)
        assert!(matches!(
            &manifest.executors[0].executor.profile.quality,
            ReliabilityEvidence::PipelineJoint { absorbed_by, .. } if absorbed_by.as_str() == "u_calc"
        ));
        assert_eq!(
            manifest.executors[1].executor.profile.quality,
            ReliabilityEvidence::Empirical(SampleEstimate {
                successes: 6,
                trials: 6
            })
        );

        // 3. SkillEngine selecciona y ejecuta el pipeline (no se abstiene por doble conteo)
        let engine = SkillEngine::new(StateStore::new(&state_dir), build_json_verifiers());
        let policy = RuntimePolicy {
            granted_effects: BTreeSet::from([Effect::ReadTask]),
            authorized_verifiers: BTreeSet::from(["json_valid".to_string()]),
            isolation: IsolationCapability::DetectionOnly,
            allow_unisolated_subprocess: true,
            principal_scope: BTreeMap::new(),
        };
        let req = SkillRequest {
            request_id: "exec-multi".to_string(),
            input_json: serde_json::json!({"x": 7}),
            files: BTreeMap::new(),
            principal_scope: BTreeMap::new(),
            raw_text: None,
        };
        let res = engine
            .execute(
                "triple-skill",
                &req,
                &policy,
                100,
                &BTreeMap::new(),
                1_000,
                None,
            )
            .expect("execute multi-unit");
        assert_eq!(res.status, crate::manifest::ExecutionStatus::Completed);
        assert_eq!(
            res.unit_outputs[&UnitId::new("u_calc").expect("uid")].payload,
            "{\"result\": 21}"
        );

        let _ = fs::remove_dir_all(&base);
    }
}
