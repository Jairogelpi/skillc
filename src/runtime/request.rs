//! R3 — Peticiones nuevas: coincidencia con la plantilla de `request.json` y validación de los parámetros.
//!
//! **Alcance admitido**, sin LLM:
//!
//! - **Petición textual:** tras normalizar los espacios, debe ser la plantilla (`template` + `fixed_text`) con
//!   cada `{{nombre}}` sustituido por un número sin signo (`64`, `12.5`). Cualquier otra diferencia (otra
//!   redacción, otro contrato de salida, un signo) queda **fuera del alcance** y se rechaza.
//! - **Parámetros estructurados:** se **renderizan** en la plantilla y la petición resultante pasa por la misma
//!   coincidencia. Así los dos modos admiten exactamente lo mismo.
//!
//! Después, cada valor se interpreta con el tipo del parámetro en la IR y debe ser admitido por él.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::program::{Exposure, ParamType, ParamValue, Rational, SkillProgram};

/// Lo que el compilador emitió en `request.json` (solo lo que el runtime necesita).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RequestSpec {
    #[serde(default)]
    pub compiler_version: Option<String>,
    pub template: String,
    /// Texto fijo posterior a la narrativa (desde la versión 1.1 del compilador).
    pub fixed_text: String,
    pub outputs: Vec<String>,
    pub data_files: Vec<String>,
}

/// Por qué se rechaza una petición (antes de ejecutar nada).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Rejection {
    /// El texto no sigue la plantilla.
    OutsideTemplate {
        at: usize,
        expected: String,
        found: String,
    },
    /// Un mismo parámetro aparece dos veces con valores distintos.
    Ambiguous {
        parameter: String,
        values: Vec<String>,
    },
    UnknownParameter {
        parameter: String,
    },
    MissingParameter {
        parameter: String,
    },
    DuplicateParameter {
        parameter: String,
    },
    /// El valor no es del tipo del parámetro o el tipo no lo admite.
    InvalidValue {
        parameter: String,
        value: String,
        reason: String,
    },
}

impl std::fmt::Display for Rejection {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::OutsideTemplate {
                at,
                expected,
                found,
            } => write!(
                f,
                "fuera del alcance: en el carácter {at} se esperaba «{expected}» y llega «{found}»"
            ),
            Self::Ambiguous { parameter, values } => {
                write!(f, "ambigua: `{parameter}` toma varios valores {values:?}")
            }
            Self::UnknownParameter { parameter } => {
                write!(f, "parámetro desconocido `{parameter}`")
            }
            Self::MissingParameter { parameter } => write!(f, "falta el parámetro `{parameter}`"),
            Self::DuplicateParameter { parameter } => write!(f, "parámetro repetido `{parameter}`"),
            Self::InvalidValue {
                parameter,
                value,
                reason,
            } => {
                write!(
                    f,
                    "valor no admitido para `{parameter}`: «{value}» ({reason})"
                )
            }
        }
    }
}

impl std::error::Error for Rejection {}

/// Colapsa cada secuencia de espacios (incluidos saltos de línea) en un espacio y recorta los extremos.
#[must_use]
pub fn normalize(text: &str) -> String {
    text.split_whitespace().collect::<Vec<_>>().join(" ")
}

/// Un trozo de la plantilla: texto literal o un hueco con nombre.
#[derive(Debug, Clone, PartialEq, Eq)]
enum Piece {
    Text(String),
    Slot(String),
}

/// Parte la plantilla normalizada en trozos. Solo `{{nombre}}` con un nombre de `names` es un hueco.
fn pieces(pattern: &str, names: &[String]) -> Vec<Piece> {
    let mut out = Vec::new();
    let mut rest = pattern;
    let mut text = String::new();
    while let Some(i) = rest.find("{{") {
        let after = &rest[i + 2..];
        match after.find("}}").map(|j| &after[..j]) {
            Some(name) if names.iter().any(|n| n == name) => {
                text.push_str(&rest[..i]);
                out.push(Piece::Text(std::mem::take(&mut text)));
                out.push(Piece::Slot(name.to_owned()));
                rest = &after[name.len() + 2..];
            }
            _ => {
                text.push_str(&rest[..i + 2]);
                rest = after;
            }
        }
    }
    text.push_str(rest);
    out.push(Piece::Text(text));
    out
}

/// Longitud (en bytes) del número sin signo al principio de `s`: dígitos y, opcionalmente, `.` y más dígitos.
fn number_len(s: &str) -> usize {
    let b = s.as_bytes();
    let mut i = b.iter().take_while(|c| c.is_ascii_digit()).count();
    if i > 0 && b.get(i) == Some(&b'.') && b.get(i + 1).is_some_and(u8::is_ascii_digit) {
        i += 1 + b[i + 1..].iter().take_while(|c| c.is_ascii_digit()).count();
    }
    i
}

fn excerpt(s: &str, at: usize) -> String {
    s.get(at..).unwrap_or("").chars().take(40).collect()
}

/// Nombres de los parámetros expuestos en la petición.
#[must_use]
pub fn slot_names(program: &SkillProgram) -> Vec<String> {
    program
        .parameters
        .iter()
        .filter_map(|p| match &p.exposure {
            Exposure::Request { slot } => Some(slot.clone()),
            Exposure::Fixed { .. } => None,
        })
        .collect()
}

/// Extrae el texto de cada hueco de una petición textual.
///
/// # Errors
///
/// [`Rejection::OutsideTemplate`] si el texto no sigue la plantilla y [`Rejection::Ambiguous`] si un hueco
/// repetido toma valores distintos.
pub fn match_request(
    spec: &RequestSpec,
    names: &[String],
    text: &str,
) -> Result<BTreeMap<String, String>, Rejection> {
    let pattern = normalize(&format!("{}{}", spec.template, spec.fixed_text));
    let request = normalize(text);
    let mut values: BTreeMap<String, String> = BTreeMap::new();
    let mut pos = 0;
    for piece in pieces(&pattern, names) {
        match piece {
            Piece::Text(t) => {
                if !request[pos..].starts_with(&t) {
                    let common = request[pos..]
                        .char_indices()
                        .zip(t.chars())
                        .take_while(|((_, a), b)| a == b)
                        .last()
                        .map_or(0, |((i, a), _)| i + a.len_utf8());
                    return Err(Rejection::OutsideTemplate {
                        at: pos + common,
                        expected: excerpt(&t, common),
                        found: excerpt(&request, pos + common),
                    });
                }
                pos += t.len();
            }
            Piece::Slot(name) => {
                let n = number_len(&request[pos..]);
                if n == 0 {
                    return Err(Rejection::OutsideTemplate {
                        at: pos,
                        expected: format!("un número sin signo ({{{{{name}}}}})"),
                        found: excerpt(&request, pos),
                    });
                }
                let value = request[pos..pos + n].to_owned();
                if let Some(previous) = values.get(&name) {
                    if *previous != value {
                        return Err(Rejection::Ambiguous {
                            parameter: name,
                            values: vec![previous.clone(), value],
                        });
                    }
                }
                values.insert(name, value);
                pos += n;
            }
        }
    }
    if pos != request.len() {
        return Err(Rejection::OutsideTemplate {
            at: pos,
            expected: "fin de la petición".to_owned(),
            found: excerpt(&request, pos),
        });
    }
    Ok(values)
}

/// Petición textual equivalente a unos parámetros estructurados (`nombre=valor`).
///
/// # Errors
///
/// Parámetro desconocido, repetido o ausente.
pub fn render(
    spec: &RequestSpec,
    names: &[String],
    pairs: &[(String, String)],
) -> Result<String, Rejection> {
    let mut values: BTreeMap<&str, &str> = BTreeMap::new();
    for (k, v) in pairs {
        if !names.contains(k) {
            return Err(Rejection::UnknownParameter {
                parameter: k.clone(),
            });
        }
        if values.insert(k, v).is_some() {
            return Err(Rejection::DuplicateParameter {
                parameter: k.clone(),
            });
        }
    }
    if let Some(missing) = names.iter().find(|n| !values.contains_key(n.as_str())) {
        return Err(Rejection::MissingParameter {
            parameter: missing.clone(),
        });
    }
    let mut out = spec.template.clone();
    for (k, v) in values {
        out = out.replace(&format!("{{{{{k}}}}}"), v);
    }
    out.push_str(&spec.fixed_text);
    Ok(out)
}

/// Interpreta el texto de cada parámetro con su tipo de la IR.
///
/// # Errors
///
/// [`Rejection::InvalidValue`] si el texto no es del tipo o el tipo no admite el valor;
/// [`Rejection::MissingParameter`] si falta alguno.
pub fn typed_values(
    program: &SkillProgram,
    texts: &BTreeMap<String, String>,
) -> Result<BTreeMap<String, ParamValue>, Rejection> {
    let mut out = BTreeMap::new();
    for p in &program.parameters {
        let Exposure::Request { slot } = &p.exposure else {
            continue;
        };
        let text = texts.get(slot).ok_or_else(|| Rejection::MissingParameter {
            parameter: slot.clone(),
        })?;
        let invalid = |reason: &str| Rejection::InvalidValue {
            parameter: slot.clone(),
            value: text.clone(),
            reason: reason.to_owned(),
        };
        let value = match p.ty {
            ParamType::Integer { .. } => ParamValue::Integer(
                text.parse::<i64>()
                    .map_err(|_| invalid("se espera un entero"))?,
            ),
            ParamType::Number { .. } => ParamValue::Number(
                Rational::parse_decimal(text).ok_or_else(|| invalid("se espera un número"))?,
            ),
            ParamType::Text => ParamValue::Text(text.clone()),
            ParamType::Boolean => ParamValue::Boolean(match text.as_str() {
                "true" => true,
                "false" => false,
                _ => return Err(invalid("se espera true o false")),
            }),
        };
        if !p.ty.admits(&value) {
            return Err(invalid("fuera del rango del tipo"));
        }
        out.insert(slot.clone(), value);
    }
    Ok(out)
}
