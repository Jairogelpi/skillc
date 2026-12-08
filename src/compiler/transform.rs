//! 05.03 — Transformación automática del código: cada aparición **vinculada** se sustituye por una lectura del
//! parámetro; el resto del fichero no cambia.
//!
//! - Se inserta un **preludio** tras el docstring y los `from __future__`: lee los parámetros de la variable de
//!   entorno `SKILLC_PARAMS` (JSON) y define `_skillc_value`. Los nombres empiezan por un solo `_`: con `__` Python
//!   los «desfiguraría» (*name mangling*) dentro de una clase.
//! - `_skillc_value(nombre, a, b, c, d, tipo)` calcula `valor · a/b + c/d` con `fractions.Fraction` (aritmética
//!   exacta, como [`Rational`](crate::program::Rational)) y lo convierte al tipo del literal. Con el valor observado
//!   el resultado es **exactamente** el literal original: `float(Fraction(6, 5))` es el mismo `float` que `1.2`.
//! - Las ediciones se aplican de atrás hacia delante para que los rangos de bytes sigan siendo válidos.

use serde::{Deserialize, Serialize};

use super::facts::{FileFacts, LiteralKind};
use crate::program::{BindingStatus, Parameter, Transform};

pub const PRELUDE: &str = r#"# --- skillc: parámetros de la invocación (código insertado automáticamente) ---
import json as _skillc_json
import os as _skillc_os
from fractions import Fraction as _SkillcFraction

_skillc_params = _skillc_json.loads(_skillc_os.environ["SKILLC_PARAMS"])


def _skillc_value(name, scale_num, scale_den, offset_num, offset_den, kind):
    v = _SkillcFraction(str(_skillc_params[name])) * _SkillcFraction(scale_num, scale_den) + _SkillcFraction(
        offset_num, offset_den
    )
    if kind == "int":
        if v.denominator != 1:
            raise ValueError(f"skillc: el parámetro {name} debe ser entero")
        return int(v)
    return float(v)


# --- fin del código de skillc ---
"#;

/// Una sustitución aplicada (para el registro de la compilación).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Edit {
    pub file: String,
    pub start: usize,
    pub end: usize,
    pub original: String,
    pub replacement: String,
    pub parameter: String,
    pub rule: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum TransformError {
    /// El texto del rango no es el literal esperado: los hechos no corresponden al fichero.
    StaleSpan { file: String, start: usize },
    /// Un literal está antes del punto de inserción del preludio.
    BeforePrelude { file: String, start: usize },
}

impl std::fmt::Display for TransformError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::StaleSpan { file, start } => {
                write!(f, "{file}@{start}: el rango no contiene el literal")
            }
            Self::BeforePrelude { file, start } => {
                write!(f, "{file}@{start}: literal antes del preludio")
            }
        }
    }
}

impl std::error::Error for TransformError {}

fn replacement(name: &str, transform: &Transform, kind: LiteralKind) -> String {
    let (sn, sd, on, od) = match transform {
        Transform::Identity => (1, 1, 0, 1),
        Transform::Affine { scale, offset } => (
            scale.numerator(),
            scale.denominator(),
            offset.numerator(),
            offset.denominator(),
        ),
    };
    format!(
        "_skillc_value(\"{name}\", {sn}, {sd}, {on}, {od}, \"{}\")",
        kind.python_name()
    )
}

/// Transforma un fichero. Devuelve `None` si no tiene apariciones vinculadas (queda igual).
///
/// # Errors
///
/// [`TransformError`] si un rango no corresponde al texto o cae antes del preludio.
pub fn transform_file(
    file: &str,
    source: &str,
    facts: &FileFacts,
    parameters: &[Parameter],
) -> Result<Option<(String, Vec<Edit>)>, TransformError> {
    let mut edits = Vec::new();
    for p in parameters {
        for occ in p
            .occurrences
            .iter()
            .filter(|o| o.status == BindingStatus::Bound && o.artifact.0 == file)
        {
            let (start, end) = (occ.span.start as usize, occ.span.end as usize);
            if source.get(start..end) != Some(occ.text.as_str()) {
                return Err(TransformError::StaleSpan {
                    file: file.to_owned(),
                    start,
                });
            }
            if start < facts.prelude_offset {
                return Err(TransformError::BeforePrelude {
                    file: file.to_owned(),
                    start,
                });
            }
            let kind = facts
                .literals
                .iter()
                .find(|l| l.start == start)
                .map_or(LiteralKind::Float, |l| l.kind);
            edits.push(Edit {
                file: file.to_owned(),
                start,
                end,
                original: occ.text.clone(),
                replacement: replacement(&p.name.0, &occ.transform, kind),
                parameter: p.name.0.clone(),
                rule: occ.decision.rule.clone(),
            });
        }
    }
    if edits.is_empty() {
        return Ok(None);
    }
    edits.sort_by_key(|e| e.start);
    let mut out = source.to_owned();
    for e in edits.iter().rev() {
        out.replace_range(e.start..e.end, &e.replacement);
    }
    out.insert_str(facts.prelude_offset, PRELUDE);
    Ok(Some((out, edits)))
}
