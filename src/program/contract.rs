//! Contrato: qué promete el programa y qué se le permite hacer.
//!
//! El runtime lo **hace cumplir** con permisos del entorno (red desactivada, sistema de ficheros de solo lectura
//! salvo lo permitido), no solo con comprobaciones dentro del programa.

use serde::{Deserialize, Serialize};

use super::StepId;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FileFormat {
    Json,
    Text,
    Binary,
}

/// Un fichero de entrada o salida, con ruta relativa al directorio de trabajo.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FileSpec {
    pub path: String,
    pub format: FileFormat,
}

/// Quién garantiza una condición.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Enforcement {
    /// Un paso la comprueba al ejecutar (y rechaza si no se cumple).
    RuntimeCheck { step: StepId },
    /// El compilador la comprobó al compilar.
    CompileTime,
    /// Nadie la comprueba: se **supone** (p. ej. porque lo dice el SKILL.md). Queda a la vista como riesgo.
    Assumed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Condition {
    pub id: String,
    /// Enunciado legible (dato).
    pub statement: String,
    pub enforcement: Enforcement,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum NetworkAccess {
    None,
    Allowed,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Contract {
    pub inputs: Vec<FileSpec>,
    pub outputs: Vec<FileSpec>,
    pub preconditions: Vec<Condition>,
    pub postconditions: Vec<Condition>,
    /// Lecturas permitidas (además de los artefactos propios).
    pub allowed_reads: Vec<String>,
    /// Escrituras permitidas en el directorio de trabajo. Debe incluir todas las salidas.
    pub allowed_writes: Vec<String>,
    /// Directorio para ficheros temporales (p. ej. `"/tmp/"`): se permite escribir y leer debajo. Su contenido
    /// no es una salida.
    pub scratch_dir: Option<String>,
    pub network: NetworkAccess,
    /// Código de salida con el que se rechaza una petición que incumple una precondición (distinto de 0, y sin
    /// escribir ninguna salida).
    pub rejection_exit_code: i32,
}
