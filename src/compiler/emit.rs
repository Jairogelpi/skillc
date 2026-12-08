//! 05.06 — Emisión de la IR ([`SkillProgram`]) de un candidato.
//!
//! - **Artefactos**: el código **original** de la traza (su SHA-256 y los rangos de las apariciones se refieren a
//!   él). El código transformado se emite aparte (`compiled/code/`) con un registro de construcción
//!   (`build.json`: SHA-256 de origen y compilado, y cada sustitución).
//! - **Pasos**: los ficheros ejecutables en orden (productores, entrada, postproceso), cada uno dependiente del
//!   anterior; los módulos se declaran como importados por todos (conservador: no se analiza qué importa cada uno).
//!   Las escrituras de cada paso son las **observadas** en `R0`. Las lecturas se **declaran**: el fichero de datos
//!   y lo escrito por pasos anteriores (no se observan lecturas).
//! - **Contrato**: entradas y salidas de la petición; solo se permite escribir las salidas; red desactivada;
//!   `/tmp/` como directorio temporal. Las postcondiciones son las comprobaciones que el candidato **superó al
//!   compilar** (`CompileTime`): describen lo comprobado sobre las entradas del plan, no una garantía general.

use super::checks::{CandidateChecks, Outcome, RunResult};
use super::{Candidate, Config, TARGET_LANGUAGE};
use crate::program::{
    Artifact, ArtifactId, ArtifactOrigin, Condition, Contract, Enforcement, Environment,
    ExecutionStep, FileFormat, FileSpec, IR_VERSION, Interpreter, NetworkAccess, Parameter, Sha256,
    SkillProgram, StepId,
};

/// Código de salida declarado para el rechazo. Ningún candidato rechaza peticiones (no hay precondiciones), pero
/// la IR exige un valor distinto de 0.
pub const REJECTION_EXIT_CODE: i32 = 2;

fn format_of(path: &str) -> FileFormat {
    if std::path::Path::new(path)
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("json"))
    {
        FileFormat::Json
    } else {
        FileFormat::Binary
    }
}

/// IR de un candidato.
#[must_use]
pub fn program(
    cfg: &Config,
    cand: &Candidate,
    parameters: &[Parameter],
    data_files: &[String],
    outputs: &[String],
    r0: Option<&RunResult>,
    postconditions: Vec<Condition>,
) -> SkillProgram {
    let artifacts = cand
        .files
        .iter()
        .map(|f| Artifact {
            id: ArtifactId(f.file.clone()),
            language: TARGET_LANGUAGE,
            sha256: Sha256(f.sha256.clone()),
            origins: vec![ArtifactOrigin {
                unit: cand.unit.clone(),
                file: f.file.clone(),
                provenance: f.provenance,
            }],
        })
        .collect();
    let modules: Vec<ArtifactId> = cand
        .files
        .iter()
        .filter(|f| f.role == "module")
        .map(|f| ArtifactId(f.file.clone()))
        .collect();
    let runnable = cand.steps();
    let mut steps: Vec<ExecutionStep> = Vec::new();
    let mut earlier_writes: Vec<String> = Vec::new();
    for (i, f) in runnable.iter().enumerate() {
        let observed = r0
            .and_then(|r| r.steps.iter().find(|s| s.file == f.file))
            .map(|s| s.written.clone());
        let writes = match observed {
            Some(w) => w,
            // Sin observación: el último paso escribe las salidas.
            None if i + 1 == runnable.len() => outputs.to_vec(),
            None => vec![],
        };
        let mut reads = data_files.to_vec();
        reads.extend(
            earlier_writes
                .iter()
                .filter(|w| !reads.contains(w))
                .cloned()
                .collect::<Vec<_>>(),
        );
        steps.push(ExecutionStep {
            id: StepId(format!("step{}_{}", i + 1, f.file)),
            run: ArtifactId(f.file.clone()),
            imports: modules.clone(),
            depends_on: steps.last().map(|s| vec![s.id.clone()]).unwrap_or_default(),
            reads,
            writes: writes.clone(),
            operations: vec![],
        });
        earlier_writes.extend(writes);
    }
    SkillProgram {
        ir_version: IR_VERSION,
        skill_id: cfg.skill_id.clone(),
        parameters: parameters.to_vec(),
        artifacts,
        steps,
        contract: Contract {
            inputs: data_files
                .iter()
                .map(|p| FileSpec {
                    path: p.clone(),
                    format: format_of(p),
                })
                .collect(),
            outputs: outputs
                .iter()
                .map(|p| FileSpec {
                    path: p.clone(),
                    format: format_of(p),
                })
                .collect(),
            preconditions: vec![],
            postconditions,
            allowed_reads: vec![],
            allowed_writes: outputs.to_vec(),
            scratch_dir: Some("/tmp/".to_owned()),
            network: NetworkAccess::None,
            rejection_exit_code: REJECTION_EXIT_CODE,
        },
        environment: Environment {
            base_image: cfg.base_image.clone(),
            interpreter: Interpreter {
                language: TARGET_LANGUAGE,
                version: cfg.interpreter_version.clone(),
            },
            packages: cfg.packages.clone(),
            workdir: cfg.workdir.clone(),
        },
    }
}

/// Enunciado de cada comprobación como postcondición.
const STATEMENTS: &[(&str, &str)] = &[
    (
        "K3",
        "Con los valores observados, el programa compilado termina con código 0, escribe solo las salidas pedidas \
            y reproduce la salida del programa original",
    ),
    (
        "K4",
        "La salida se ajusta al ejemplo JSON de la petición (comprobado con los valores observados)",
    ),
    (
        "K5",
        "Con los valores alternativos del plan, el programa termina bien, se ajusta al esquema y su salida cambia",
    ),
    (
        "K6",
        "Los precios comunicados son coherentes con la sensibilidad del coste a perturbaciones ±ε de la demanda y \
            del requisito de reserva (desigualdad del subgradiente, con la tolerancia declarada)",
    ),
];

/// Postcondiciones: las comprobaciones superadas al compilar.
#[must_use]
pub fn postconditions(checks: &CandidateChecks) -> Vec<Condition> {
    STATEMENTS
        .iter()
        .filter(|(id, _)| {
            checks
                .checks
                .iter()
                .any(|c| c.id == *id && c.outcome == Outcome::Pass)
        })
        .map(|(id, s)| Condition {
            id: (*id).to_owned(),
            statement: (*s).to_owned(),
            enforcement: Enforcement::CompileTime,
        })
        .collect()
}

/// Errores de validación como texto (vacío: la IR es internamente consistente).
#[must_use]
pub fn validation_errors(p: &SkillProgram) -> Vec<String> {
    p.validate()
        .err()
        .map(|es| es.iter().map(ToString::to_string).collect())
        .unwrap_or_default()
}
