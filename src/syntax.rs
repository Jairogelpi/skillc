//! IR sintáctica común (E1.04.02.03).
//!
//! Representación **independiente del parser** de lo que el agente ejecutó: invocaciones, capas de lenguaje
//! anidadas (argv POSIX → PowerShell, bash → Python), árboles de comandos, palabras, redirecciones y payloads.
//! Cada capa conserva su dialecto, la procedencia de su texto y los diagnósticos del análisis.
//!
//! Tres ejes **independientes** que la IR no mezcla:
//!
//! - **Procedencia** ([`Provenance`]): de dónde sale el texto (registrado, reconstruido, probable). Lo ausente no
//!   tiene texto y se representa donde falta ([`PayloadContent::Absent`], [`InvocationInput::Unavailable`]).
//! - **Calidad sintáctica** ([`SyntaxStatus`]): qué entendió el parser, calculada a partir de los
//!   [`Diagnostic`]s, incluidas las normalizaciones.
//! - **Dinamismo**: partes cuyo valor solo se conoce al ejecutar ([`WordPart::Parameter`], `dynamic`).
//!
//! No contiene semántica (qué hace cada comando) ni efectos: eso será la IR semántica.

mod diagnostic;
mod invocation;
mod language;
mod node;
mod provenance;
mod span;

#[cfg(test)]
mod tests;

pub use diagnostic::{Diagnostic, DiagnosticKind, Normalization, Severity};
pub use invocation::{
    Invocation, InvocationInput, Layer, LayerId, LayerSyntax, PythonSummary, SyntaxStatus,
    TerminalInput, TerminalKey, TraceLocation, UnavailableReason, Violation,
};
pub use language::{Dialect, DialectBasis, Language};
pub use node::{
    AbsenceReason, AndOrOp, Assignment, Clause, ClauseRole, Command, Compound, CompoundKind,
    FileOp, Heredoc, Node, NodeKind, Payload, PayloadContent, PayloadKind, Quoting, Redirection,
    RedirectionKind, Word, WordPart,
};
pub use provenance::{Decoding, ProbableBasis, Provenance, ProvenanceLevel, ReconstructionMethod};
pub use span::SourceSpan;
