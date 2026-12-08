//! Runtime mínimo (E1.C1.06): ejecuta un artefacto compilado y congelado sobre peticiones nuevas, **sin LLM** y
//! sin volver a generar código.
//!
//! | Id | Funcionalidad | Dónde |
//! | :--- | :--- | :--- |
//! | R1 | Cargar y validar el `SkillProgram` | [`bundle`] |
//! | R2 | Integridad y procedencia del código (SHA-256 y derivación exacta) | [`bundle`] |
//! | R3 | Recibir y validar parámetros (texto con la plantilla, o estructurados) | [`request`] |
//! | R4 | Entorno aislado: imagen fijada, sin red, permisos mínimos | binario `skillc-run` |
//! | R5 | Ejecutar los pasos en orden de dependencias | binario (`execution_order`) |
//! | R6 | Comprobar efectos y salidas | [`effects`] |
//! | R7 | Errores, rechazos y tiempos máximos | [`Status`] |
//! | R8 | Registro: tokens, latencia, recursos, resultados | [`RunRecord`] |
//!
//! **Lo que el runtime garantiza y lo que no.** Distingue tres clases de condiciones ([`Verification`]): las
//! comprobadas **en esta ejecución** (integridad, alcance de la petición, entorno, códigos de salida, efectos), las
//! comprobadas **al compilar** sobre el caso visible y sus perturbaciones (postcondiciones `CompileTime`: no se
//! repiten aquí) y las **no comprobadas** (la corrección del resultado: no hay oráculo). Si la selección del
//! compilador quedó indeterminada, el registro y la salida lo muestran.

pub mod bundle;
pub mod effects;
pub mod request;

#[cfg(test)]
mod tests;

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::program::{Enforcement, SkillProgram};

/// Versión del runtime.
pub const RUNTIME_VERSION: &str = "e1.c1-runtime-1.0";

/// Resultado de una invocación.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    /// Terminó bien y las salidas se entregaron.
    Completed,
    /// La petición está fuera del alcance admitido o sus valores no son válidos: no se ejecutó nada.
    Rejected,
    /// El artefacto no supera la comprobación de integridad: no se ejecutó nada.
    RefusedArtifact,
    /// El entorno no es el fijado (imagen, intérprete o paquetes): no se ejecutó nada.
    RefusedEnvironment,
    /// Faltan entradas o no se pueden leer: no se ejecutó nada.
    InvalidInput,
    /// El programa terminó con el código de rechazo del contrato.
    RejectedByProgram,
    /// El programa terminó con otro código distinto de 0.
    Failed,
    /// Un paso superó el tiempo máximo.
    Timeout,
    /// El programa terminó bien pero sus efectos incumplen el contrato.
    EffectsViolation,
}

impl Status {
    /// Código de salida de `skillc-run`.
    #[must_use]
    pub fn exit_code(self) -> u8 {
        match self {
            Self::Completed => 0,
            Self::Rejected | Self::InvalidInput => 2,
            Self::RefusedArtifact | Self::RefusedEnvironment => 3,
            Self::RejectedByProgram | Self::Failed | Self::Timeout => 4,
            Self::EffectsViolation => 5,
        }
    }

    /// ¿Se llegaron a ejecutar pasos del programa?
    #[must_use]
    pub fn executed(self) -> bool {
        !matches!(
            self,
            Self::Rejected | Self::RefusedArtifact | Self::RefusedEnvironment | Self::InvalidInput
        )
    }
}

/// Quién comprobó una condición.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Verification {
    /// Comprobada en esta ejecución.
    ThisRun,
    /// Comprobada al compilar, sobre otras entradas; **no** en esta ejecución.
    CompileTime,
    /// Nadie la comprueba.
    NotChecked,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConditionReport {
    pub id: String,
    pub statement: String,
    pub verification: Verification,
    /// Resultado, solo para las comprobadas en esta ejecución.
    pub pass: Option<bool>,
}

/// Condiciones que el artefacto trae de la compilación, y la que nadie comprueba.
#[must_use]
pub fn inherited_conditions(program: &SkillProgram) -> Vec<ConditionReport> {
    let mut out: Vec<ConditionReport> = program
        .contract
        .postconditions
        .iter()
        .map(|c| ConditionReport {
            id: c.id.clone(),
            statement: format!(
                "{} [comprobada al compilar sobre el caso visible y sus perturbaciones; no en esta ejecución]",
                c.statement
            ),
            verification: match c.enforcement {
                Enforcement::CompileTime => Verification::CompileTime,
                Enforcement::RuntimeCheck { .. } => Verification::ThisRun,
                Enforcement::Assumed => Verification::NotChecked,
            },
            pass: None,
        })
        .collect();
    out.push(ConditionReport {
        id: "result_correct".to_owned(),
        statement: "El resultado es correcto para esta petición (no hay oráculo en ejecución)"
            .to_owned(),
        verification: Verification::NotChecked,
        pass: None,
    });
    out
}

/// Un paso ejecutado.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StepRun {
    pub step: String,
    pub file: String,
    pub exit_code: Option<i32>,
    pub timed_out: bool,
    pub wall_seconds: f64,
    /// CPU consumida por el contenedor (cgroup `cpu.stat`), si está disponible.
    pub cpu_seconds: Option<f64>,
    /// Memoria máxima del contenedor (cgroup `memory.peak`), si está disponible.
    pub memory_peak_bytes: Option<u64>,
    pub written: Vec<String>,
    pub stdout_tail: Vec<String>,
    pub stderr_tail: Vec<String>,
}

/// Registro completo de una invocación (`run.json`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RunRecord {
    pub runtime_version: String,
    pub status: Status,
    pub detail: Option<String>,
    pub artifact: Value,
    pub integrity: Vec<bundle::IntegrityCheck>,
    pub request_mode: String,
    pub request_sha256: Option<String>,
    pub rejection: Option<request::Rejection>,
    pub parameters: BTreeMap<String, Value>,
    pub inputs: BTreeMap<String, String>,
    pub environment: Value,
    pub steps: Vec<StepRun>,
    pub effects: Option<effects::Effects>,
    pub outputs_delivered: Vec<String>,
    pub conditions: Vec<ConditionReport>,
    pub metrics: Value,
}

/// Marca con la que el envoltorio del contenedor comunica los recursos del cgroup por la salida de error.
pub const RESOURCE_MARKER: &str = "SKILLC_RESOURCES";

/// Envoltorio `sh` del paso: ejecuta el fichero con el intérprete, lee el cgroup del contenedor y conserva el
/// código de salida. No altera cómo se ejecuta el programa (`python3 <fichero>`, como en la traza).
pub const STEP_WRAPPER: &str = "python3 \"$1\"; c=$?; \
     u=$(sed -n 's/^usage_usec //p' /sys/fs/cgroup/cpu.stat 2>/dev/null); \
     m=$(cat /sys/fs/cgroup/memory.peak 2>/dev/null); \
     echo \"SKILLC_RESOURCES cpu_usec=${u:-} memory_peak=${m:-}\" >&2; exit $c";

/// Separa la línea de recursos de la salida de error: (CPU en segundos, memoria máxima, resto).
#[must_use]
pub fn parse_resources(stderr: &str) -> (Option<f64>, Option<u64>, String) {
    let mut cpu = None;
    let mut mem = None;
    let mut rest = Vec::new();
    for line in stderr.lines() {
        if let Some(fields) = line.strip_prefix(RESOURCE_MARKER) {
            for f in fields.split_whitespace() {
                match f.split_once('=') {
                    Some(("cpu_usec", v)) => cpu = v.parse::<f64>().ok().map(|u| u / 1e6),
                    Some(("memory_peak", v)) => mem = v.parse::<u64>().ok(),
                    _ => {}
                }
            }
        } else {
            rest.push(line);
        }
    }
    (cpu, mem, rest.join("\n"))
}

/// Últimas `n` líneas (recortadas) de un texto.
#[must_use]
pub fn tail(text: &str, n: usize) -> Vec<String> {
    let lines: Vec<&str> = text.lines().collect();
    lines[lines.len().saturating_sub(n)..]
        .iter()
        .map(|l| l.chars().take(300).collect())
        .collect()
}
