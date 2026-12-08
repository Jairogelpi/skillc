//! Hechos de un fichero de Python que produce el frontend (`frontend/pyfacts.py`, sobre el `ast` de `CPython`).
//!
//! Solo describen el código; las decisiones se toman en [`binding`](super::binding).

use serde::{Deserialize, Serialize};

use crate::program::{ParamValue, Rational};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum LiteralKind {
    Int,
    Float,
}

impl LiteralKind {
    #[must_use]
    pub fn python_name(self) -> &'static str {
        match self {
            Self::Int => "int",
            Self::Float => "float",
        }
    }
}

/// Un literal numérico del código.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LiteralFact {
    pub start: usize,
    pub end: usize,
    pub text: String,
    pub kind: LiteralKind,
    /// Expresión raíz que lo contiene (`-1`: ninguna).
    pub group: i64,
    /// Nombres que lo designan (destino de asignación, argumento con nombre, parámetro...).
    pub names: Vec<String>,
    /// Operando de una multiplicación.
    pub mult: bool,
    pub negated: bool,
    pub transformable: bool,
}

impl LiteralFact {
    /// Su valor exacto. `None` para formas que no se interpretan (hexadecimal, exponentes, `.5`).
    #[must_use]
    pub fn value(&self) -> Option<ParamValue> {
        let t = self.text.replace('_', "");
        match self.kind {
            LiteralKind::Int => t.parse::<i64>().ok().map(ParamValue::Integer),
            LiteralKind::Float => Rational::parse_decimal(&t).map(ParamValue::Number),
        }
    }
}

/// Hechos de un fichero.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FileFacts {
    pub sha256: String,
    pub parse_error: Option<String>,
    pub prelude_offset: usize,
    pub literals: Vec<LiteralFact>,
    pub groups: Vec<(i64, i64)>,
}
