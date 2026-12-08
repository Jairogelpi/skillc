//! Equivalencia **genérica** entre dos salidas JSON, con la tolerancia de su redondeo.
//!
//! - Números: `|a − b| <= semiunidad(a) + semiunidad(b) + 1e-6 · max(|a|, |b|)`. La semiunidad es la mitad del
//!   último decimal escrito: un programa que redondea a 2 decimales no difiere de uno que da 6.
//! - Enteros con enteros: igualdad exacta (identificadores).
//! - Listas de objetos: se ordenan por los campos que son enteros en todos sus elementos (p. ej. un
//!   identificador) antes de comparar, porque dos programas pueden listar lo mismo en distinto orden.
//! - Objetos: mismas claves.

use std::cmp::Ordering;

use serde_json::Value;

/// Mitad de la unidad del último decimal con que se escribe `x` (máximo 9 decimales).
#[must_use]
pub fn half_unit(x: f64) -> f64 {
    let text = format!("{x}");
    let decimals = text
        .split_once('.')
        .map_or(0, |(_, frac)| frac.trim_end_matches('0').len())
        .min(9);
    0.5 * 10f64.powi(-i32::try_from(decimals).unwrap_or(9))
}

fn number_half_unit(n: &serde_json::Number) -> f64 {
    if n.is_i64() || n.is_u64() {
        0.5
    } else {
        half_unit(n.as_f64().unwrap_or(0.0))
    }
}

/// ¿Son iguales dentro de la tolerancia de redondeo?
#[must_use]
pub fn numbers_close(a: &serde_json::Number, b: &serde_json::Number) -> bool {
    if let (Some(x), Some(y)) = (a.as_i64(), b.as_i64()) {
        return x == y;
    }
    let (x, y) = (
        a.as_f64().unwrap_or(f64::NAN),
        b.as_f64().unwrap_or(f64::NAN),
    );
    (x - y).abs() <= number_half_unit(a) + number_half_unit(b) + 1e-6 * x.abs().max(y.abs())
}

fn whole(v: &Value) -> Option<i64> {
    let x = v.as_f64()?;
    #[expect(
        clippy::cast_possible_truncation,
        reason = "solo valores enteros de magnitud representable"
    )]
    (x.fract() == 0.0 && x.abs() < 9.0e15).then_some(x as i64)
}

/// Campos que son números enteros (`1` o `1.0`) en **todos** los elementos de las dos listas: la clave de orden es
/// la misma en ambas aunque un programa escriba `1` y otro `1.0`.
fn key_fields(x: &[Value], y: &[Value]) -> Vec<String> {
    let Some(Value::Object(first)) = x.first().or_else(|| y.first()) else {
        return vec![];
    };
    first
        .keys()
        .filter(|k| {
            x.iter()
                .chain(y)
                .all(|v| v.get(k.as_str()).and_then(whole).is_some())
        })
        .cloned()
        .collect()
}

fn sorted<'a>(list: &'a [Value], keys: &[String]) -> Vec<&'a Value> {
    let mut out: Vec<&Value> = list.iter().collect();
    if !keys.is_empty() {
        let key = |v: &Value| {
            keys.iter()
                .map(|k| v.get(k.as_str()).and_then(whole))
                .collect::<Vec<_>>()
        };
        out.sort_by(|a, b| key(a).cmp(&key(b)).then(Ordering::Equal));
    }
    out
}

/// Equivalencia de dos valores JSON.
#[must_use]
pub fn equivalent(a: &Value, b: &Value) -> bool {
    match (a, b) {
        (Value::Number(x), Value::Number(y)) => numbers_close(x, y),
        (Value::Object(x), Value::Object(y)) => {
            x.len() == y.len()
                && x.iter()
                    .all(|(k, v)| y.get(k).is_some_and(|w| equivalent(v, w)))
        }
        (Value::Array(x), Value::Array(y)) => {
            let keys = if x.iter().chain(y).all(Value::is_object) {
                key_fields(x, y)
            } else {
                vec![]
            };
            x.len() == y.len()
                && sorted(x, &keys)
                    .iter()
                    .zip(sorted(y, &keys))
                    .all(|(v, w)| equivalent(v, w))
        }
        _ => a == b,
    }
}
