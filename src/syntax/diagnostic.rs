//! Diagnósticos: errores, limitaciones y correcciones aplicadas durante el análisis sintáctico.

use serde::{Deserialize, Serialize};

use super::SourceSpan;

/// Un hecho sobre el análisis de una capa que el consumidor de la IR debe conocer.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Diagnostic {
    /// Dónde, en el texto de la capa. `None` si afecta a toda la capa.
    pub span: Option<SourceSpan>,
    pub kind: DiagnosticKind,
    /// Qué componente lo produjo, con versión (p. ej. `"tree-sitter-bash 0.25.1"`).
    pub producer: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum DiagnosticKind {
    /// El parser marcó un error (`ERROR`/`MISSING` en tree-sitter, `ParseError` en PowerShell).
    ParseError { message: String },
    /// Texto que ningún nodo cubre sin que el parser marque error (fallo silencioso).
    UncoveredText,
    /// Corrección acotada de un defecto conocido del parser.
    Normalization { normalization: Normalization },
    /// Construcción que la IR no representa todavía. Su texto se conserva en un
    /// [`NodeKind::Unsupported`](super::NodeKind::Unsupported).
    Unsupported { construct: String },
    /// Sintaxis que el dialecto original no acepta (p. ej. `&&` en Windows PowerShell 5.1).
    DialectMismatch { construct: String },
}

/// Defectos medidos de tree-sitter-bash 0.25.1 (E1.04.02.02) y su corrección.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Normalization {
    /// El argumento `-` antes de una redirección no aparecía en el árbol y se restauró.
    RestoredDashBeforeRedirect,
    /// tree-sitter colgaba la redirección de toda la lista/tubería; en bash pertenece al último comando simple.
    RedirectReattachedToLastCommand,
    /// tree-sitter agrupaba `a && b 2>&1 | c` como `(a && b 2>&1) | c`; se reagrupó como `a && (b 2>&1 | c)`.
    PrecedenceRegrouped,
}

/// Gravedad, **derivada** del tipo de diagnóstico (no se guarda: así no puede contradecirlo).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Severity {
    /// Información: la estructura es correcta tras la corrección.
    Info,
    /// Parte de la capa no se representa con detalle.
    Warning,
    /// Parte de la capa no se ha entendido.
    Error,
}

impl DiagnosticKind {
    #[must_use]
    pub fn severity(&self) -> Severity {
        match self {
            Self::Normalization { .. } => Severity::Info,
            Self::Unsupported { .. } | Self::DialectMismatch { .. } => Severity::Warning,
            Self::ParseError { .. } | Self::UncoveredText => Severity::Error,
        }
    }
}
