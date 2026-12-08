//! IR de programa (E1.C1.04.03): una habilidad compilada, lista para ejecutarse sin un LLM.
//!
//! Es la IR que produce el compilador y consume el runtime. Representa **qué** se ejecuta y **con qué
//! garantías**, no cómo lo dedujo el agente (eso es la IR sintáctica, [`crate::syntax`]). Cinco componentes:
//!
//! | Componente | Tipo | Qué fija |
//! | :--- | :--- | :--- |
//! | Parámetros | [`Parameter`] | Valor tipado, de dónde sale al invocar, y **qué evidencia** liga cada aparición en el código a la petición |
//! | Artefactos | [`Artifact`] | Ficheros de código, lenguaje, SHA-256 y procedencia (traza, fichero, nivel) |
//! | Pasos | [`ExecutionStep`] | Qué artefacto se ejecuta, qué importa, de qué pasos depende, qué lee y escribe, qué operaciones hace |
//! | Contrato | [`Contract`] | Entradas, salidas, precondiciones, lecturas y escrituras permitidas, red, rechazo explícito |
//! | Entorno | [`Environment`] | Imagen base, intérprete y paquetes con versión |
//!
//! **Genérica por diseño:** ningún tipo nombra conceptos de un dominio. Lo específico de una tarea (nombres de
//! parámetros, de operaciones, de ficheros) son **datos** (`String`).
//!
//! **No se confía en la entrada:** una IR deserializada no pasa por los constructores, así que
//! [`SkillProgram::validate`] comprueba todas las invariantes (identificadores únicos, referencias existentes,
//! dependencias sin ciclos, efectos dentro del contrato, evidencia de cada vinculación...).

mod artifact;
mod contract;
mod environment;
mod parameter;
mod step;
mod validate;

#[cfg(test)]
pub(crate) mod tests;

pub use artifact::{Artifact, ArtifactId, ArtifactOrigin, Sha256};
pub use contract::{Condition, Contract, Enforcement, FileFormat, FileSpec, NetworkAccess};
pub use environment::{Environment, Interpreter, Package};
pub use parameter::{
    BindingStatus, Decision, Evidence, Exposure, Occurrence, ParamType, ParamValue, Parameter,
    ParameterName, Rational, RuleKind, Transform,
};
pub use step::{ExecutionStep, Operation, OperationCategory, StepId};
pub use validate::ValidationError;

use serde::{Deserialize, Serialize};

/// Versión del formato. Un cambio incompatible la incrementa; [`SkillProgram::validate`] rechaza las demás.
pub const IR_VERSION: u32 = 1;

/// Una habilidad compilada.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct SkillProgram {
    pub ir_version: u32,
    /// Identificador de la habilidad (dato: p. ej. el nombre de la tarea).
    pub skill_id: String,
    pub parameters: Vec<Parameter>,
    pub artifacts: Vec<Artifact>,
    pub steps: Vec<ExecutionStep>,
    pub contract: Contract,
    pub environment: Environment,
}
