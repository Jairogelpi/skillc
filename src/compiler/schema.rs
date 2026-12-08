//! Conformidad de una salida con el ejemplo de `task.md` (comprobación **genérica**).
//!
//! La petición describe la salida con un ejemplo JSON incompleto (líneas `...`). Se toma ese ejemplo como esquema:
//!
//! - un objeto exige todas sus claves (se admiten claves de más);
//! - un número exige un número, un booleano un booleano, un texto un texto;
//! - una lista exige una lista, y si el ejemplo tiene elementos, cada elemento de la salida debe ajustarse al
//!   primero del ejemplo.

use serde_json::Value;

/// Extrae y lee el primer bloque de código `json` de la petición. Quita las líneas `...` y las comas finales que dejan.
#[must_use]
pub fn example_from_task(body: &str) -> Option<Value> {
    let start = body.find("```json")? + "```json".len();
    let len = body[start..].find("```")?;
    let lines: Vec<&str> = body[start..start + len]
        .lines()
        .filter(|l| l.trim() != "...")
        .collect();
    let text = lines.join("\n");
    // Comas finales: `,` seguida (salvo espacios) de `]` o `}`.
    let mut cleaned = String::with_capacity(text.len());
    let chars: Vec<char> = text.chars().collect();
    for (i, &c) in chars.iter().enumerate() {
        if c == ','
            && chars[i + 1..]
                .iter()
                .find(|x| !x.is_whitespace())
                .is_some_and(|x| matches!(x, ']' | '}'))
        {
            continue;
        }
        cleaned.push(c);
    }
    serde_json::from_str(&cleaned).ok()
}

/// Ficheros de salida que pide la petición (regla **genérica** `contract.output_files`): nombres de fichero entre
/// comillas invertidas en la narrativa (`` `report.json` ``) que no son ficheros de entrada.
#[must_use]
pub fn output_files(narrative: &str, inputs: &[String]) -> Vec<String> {
    let mut out: Vec<String> = narrative
        .split('`')
        .skip(1)
        .step_by(2)
        .filter(|t| {
            let t = t.trim();
            !t.is_empty()
                && !t.contains(char::is_whitespace)
                && t.rsplit_once('.').is_some_and(|(stem, ext)| {
                    !stem.is_empty()
                        && !ext.is_empty()
                        && ext.chars().all(|c| c.is_ascii_alphanumeric())
                })
        })
        .map(|t| t.trim().to_owned())
        .filter(|t| !inputs.contains(t))
        .collect();
    out.sort();
    out.dedup();
    out
}

/// Diferencias entre `value` y el esquema `example` (vacío: se ajusta). `path` es la ruta JSON de `value`.
#[must_use]
pub fn conform(value: &Value, example: &Value, path: &str) -> Vec<String> {
    match (example, value) {
        (Value::Object(ex), Value::Object(v)) => ex
            .iter()
            .flat_map(|(k, exv)| match v.get(k) {
                Some(x) => conform(x, exv, &format!("{path}/{k}")),
                None => vec![format!("{path}/{k}: falta")],
            })
            .collect(),
        (Value::Array(ex), Value::Array(v)) => match ex.first() {
            Some(first) => v
                .iter()
                .enumerate()
                .flat_map(|(i, x)| conform(x, first, &format!("{path}/{i}")))
                .take(5)
                .collect(),
            None => vec![],
        },
        (Value::Number(_), Value::Number(_))
        | (Value::Bool(_), Value::Bool(_))
        | (Value::String(_), Value::String(_))
        | (Value::Null, _) => vec![],
        _ => vec![format!("{path}: tipo distinto del ejemplo")],
    }
}
