//! Pasos de ejecución: qué artefacto se ejecuta, en qué orden y con qué efectos.

use std::fmt;

use serde::{Deserialize, Serialize};

use super::ArtifactId;
use crate::trace::EffectKind;

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(transparent)]
pub struct StepId(pub String);

impl fmt::Display for StepId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

/// Categoría genérica de una operación. El nombre concreto (`Operation::name`) es un dato.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum OperationCategory {
    /// Lee y decodifica la entrada.
    ReadInput,
    /// Calcula a partir de datos ya cargados.
    Compute,
    /// Resuelve un problema de optimización.
    Optimize,
    /// Comprueba una condición (y puede rechazar).
    Validate,
    /// Escribe una salida.
    WriteOutput,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Operation {
    /// Nombre (dato), p. ej. el de la operación en `results/operations.json`.
    pub name: String,
    pub category: OperationCategory,
    pub effect: EffectKind,
}

/// Un paso: ejecutar un artefacto con el intérprete del entorno.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct ExecutionStep {
    pub id: StepId,
    /// El artefacto que se ejecuta.
    pub run: ArtifactId,
    /// Artefactos que importa (módulos): deben existir, no se ejecutan.
    pub imports: Vec<ArtifactId>,
    pub depends_on: Vec<StepId>,
    /// Ficheros que lee: entradas del contrato o escrituras de pasos de los que depende.
    pub reads: Vec<String>,
    /// Ficheros que escribe: salidas permitidas por el contrato o ficheros temporales.
    pub writes: Vec<String>,
    pub operations: Vec<Operation>,
}
