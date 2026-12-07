//! Procedencia del texto: de dónde sale y con qué evidencia.
//!
//! Es un eje **independiente** de la calidad del análisis sintáctico ([`SyntaxStatus`](super::SyntaxStatus)):
//! un texto reconstruido puede parsearse sin errores y un texto registrado puede contener errores. Una
//! normalización del parser tampoco cambia la procedencia: corrige la estructura, no el origen del texto.
//!
//! «Ausente» no aparece aquí: no es una propiedad de un texto que existe. Se representa donde falta el texto
//! ([`PayloadContent::Absent`](super::PayloadContent::Absent) e
//! [`InvocationInput::Unavailable`](super::InvocationInput::Unavailable)).

use serde::{Deserialize, Serialize};

use super::LayerId;

/// Procedencia de un texto, con la evidencia concreta de cada nivel.
///
/// Cada variante lleva solo la evidencia que tiene sentido para ese nivel: no se puede construir un
/// «registrado» justificado por un eco de terminal.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "level", rename_all = "snake_case")]
pub enum Provenance {
    /// Copiado literalmente de un campo de la traza.
    Recorded {
        /// Campo de origen, p. ej. `"tool_use.input.command"` o `"acp.title"`.
        field: String,
    },
    /// Reconstruido a partir de otra evidencia de la traza y verificado.
    Reconstructed { method: ReconstructionMethod },
    /// Plausible, pero no verificable con la traza.
    Probable { basis: ProbableBasis },
    /// Obtenido decodificando un fragmento de la capa `parent` (quitando comillas, extrayendo un heredoc...).
    /// Hereda la procedencia del padre: ver [`Invocation::provenance_level`](super::Invocation::provenance_level).
    Derived { parent: LayerId, decoding: Decoding },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ReconstructionMethod {
    /// `OpenHands`: eco del terminal, comparado con el título aplanado (normalizando espacios).
    TerminalEchoVerifiedAgainstTitle,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "basis", rename_all = "snake_case")]
pub enum ProbableBasis {
    /// Título de una sola línea: el aplanado no lo habría alterado, pero no hay otra copia con la que comparar.
    SingleLineTitle,
    /// Título marcado como «con pérdida» que el parser muestra como de una línea (E1.04.02.02).
    LossyTitleWithoutStructureLoss,
    /// Contenido de un script tomado de un `cat > x.py <<EOF` anterior del mismo trial. El fichero pudo cambiar
    /// entre la escritura y la ejecución sin que la traza lo muestre.
    LinkedFileWrite { invocation: String, layer: LayerId },
}

/// Transformación que lleva del fragmento de la capa padre al texto de la capa hija.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Decoding {
    /// El texto es literal (p. ej. el cuerpo de un heredoc con delimitador entre comillas: `<<'EOF'`).
    Verbatim,
    /// `'…'`: se quitan las comillas.
    SingleQuoted,
    /// `"…"`: se quitan las comillas y se resuelven `\$`, `` \` ``, `\"`, `\\` y `\`+salto de línea.
    DoubleQuoted,
    /// `$'…'`: escapes ANSI-C (`\n`, `\t`, `\x41`...).
    AnsiC,
    /// Heredoc sin comillas en el delimitador: se resuelven `\$`, `` \` ``, `\\` y `\`+salto de línea.
    HeredocUnquoted,
    /// Un elemento del argv recuperado con el citado POSIX (`shlex`).
    PosixArgvElement,
}

/// Nivel efectivo de procedencia, una vez resueltas las derivaciones.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProvenanceLevel {
    // El orden de declaración define `Ord`: de más a menos fiable.
    Recorded,
    Reconstructed,
    Probable,
}
