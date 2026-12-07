//! Lenguaje y dialecto de cada capa.

use serde::{Deserialize, Serialize};

/// Lenguaje de una capa.
///
/// Solo los observados en el corpus (E1.04.02.01-02). Un lenguaje nuevo obliga a añadir una variante y, gracias
/// a los `match` exhaustivos, a revisar todo el código que los distingue.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Language {
    /// bash (Linux o Git Bash).
    Bash,
    /// Un argv unido con citado POSIX, sin semántica de shell (sin tuberías ni redirecciones). Es la capa externa
    /// de Codex en Windows: `powershell.exe -NoProfile -Command '<script>'`.
    PosixArgv,
    PowerShell,
    Python,
}

/// Lenguaje + versión, con la evidencia que la respalda.
///
/// El dialecto importa: un parser más moderno que el intérprete original puede aceptar código que en la traza
/// falló (tree-sitter-powershell acepta `&&`, que Windows PowerShell 5.1 rechaza).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Dialect {
    pub language: Language,
    /// Por ejemplo `"5.1"` (PowerShell) o `"3.12"` (Python). `None` si no se conoce.
    pub version: Option<String>,
    pub basis: DialectBasis,
}

/// Cómo sabemos la versión del dialecto.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum DialectBasis {
    /// El propio intérprete la informó (p. ej. `$PSVersionTable` en la captura).
    Observed,
    /// La documentación del entorno la declara (p. ej. la imagen de `SkillsBench` usa Python 3.12).
    Declared,
    /// Convención sin evidencia directa.
    Assumed,
    /// No se conoce (`version` es `None`).
    Unknown,
}
