//! 05.01 — Candidatos a parámetro en la petición.
//!
//! Reglas **genéricas** (cualquier habilidad cuya petición sea texto):
//!
//! 1. Solo se mira la **narrativa**: el texto anterior al primer bloque de código. Lo que viene después (esquema de
//!    salida y definiciones de campos) es el contrato de salida, y sus números son constantes del contrato (p. ej.
//!    «loading level >= 99%»).
//! 2. Un número es un token aislado: no forma parte de una palabra (`H2O`, `DC-OPF`).
//! 3. Un número al principio de línea seguido de `. ` es un marcador de lista, no un dato.
//! 4. `N%` es un porcentaje: su parámetro admite las codificaciones `p`, `p/100` y `1 + p/100`
//!    ([`binding`](super::binding)).
//! 5. Nombre: la palabra anterior (`bus 64` → `bus`), o `percent`; si se repite, se numera (`bus_1`, `bus_2`).
//! 6. Contexto: las palabras de la frase que lo contiene (sin palabras vacías). Se usa como evidencia de nombre.

use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write as _;

use serde::{Deserialize, Serialize};

use crate::program::{ParamType, ParamValue, Rational};

/// Un número de la petición que puede variar entre invocaciones.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Slot {
    pub name: String,
    pub value: ParamValue,
    /// El número tal como aparece (sin `%`).
    pub number_text: String,
    pub percent: bool,
    /// Rango de bytes del número (sin `%`) en la narrativa.
    pub start: usize,
    pub end: usize,
    pub sentence: usize,
    /// La frase, con los espacios normalizados.
    pub excerpt: String,
    pub context: BTreeSet<String>,
}

impl Slot {
    #[must_use]
    pub fn param_type(&self) -> ParamType {
        match (&self.value, self.percent) {
            (ParamValue::Integer(_), false) => ParamType::Integer {
                min: None,
                max: None,
            },
            _ => ParamType::Number {
                min: None,
                max: None,
            },
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Request {
    pub narrative: String,
    pub slots: Vec<Slot>,
}

const STOPWORDS: &[&str] = &[
    "the", "and", "for", "with", "that", "this", "when", "from", "into", "are", "was", "were",
    "been", "has", "have", "had", "its", "their", "you", "your", "would", "like", "will", "which",
    "what", "than",
];

/// Palabras en minúscula (letras, al menos 3) de un texto, sin palabras vacías.
#[must_use]
pub fn words(text: &str) -> BTreeSet<String> {
    text.split(|c: char| !c.is_alphabetic())
        .filter(|w| w.chars().count() >= 3)
        .map(str::to_lowercase)
        .filter(|w| !STOPWORDS.contains(&w.as_str()))
        .collect()
}

/// Analiza el cuerpo de `task.md` (sin cabecera).
#[must_use]
pub fn analyze(body: &str) -> Request {
    let narrative = body.split("```").next().unwrap_or("").to_owned();
    let sentences = sentence_starts(&narrative);
    let bytes = narrative.as_bytes();
    let mut raw = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let starts_number = bytes[i].is_ascii_digit()
            && (i == 0
                || !(bytes[i - 1].is_ascii_alphanumeric()
                    || matches!(bytes[i - 1], b'_' | b'.' | b'-')));
        if !starts_number {
            i += 1;
            continue;
        }
        let start = i;
        while i < bytes.len() && bytes[i].is_ascii_digit() {
            i += 1;
        }
        if i + 1 < bytes.len() && bytes[i] == b'.' && bytes[i + 1].is_ascii_digit() {
            i += 1;
            while i < bytes.len() && bytes[i].is_ascii_digit() {
                i += 1;
            }
        }
        let end = i;
        let next = bytes.get(end).copied();
        if next.is_some_and(|b| b.is_ascii_alphanumeric() || b == b'_') {
            continue; // parte de una palabra
        }
        let line_start = narrative[..start].rfind('\n').map_or(0, |p| p + 1);
        let at_line_start = narrative[line_start..start].trim().is_empty();
        let after = bytes.get(end + 1).copied();
        if at_line_start && next == Some(b'.') && after.is_none_or(|b| b.is_ascii_whitespace()) {
            continue; // marcador de lista
        }
        raw.push((start, end, next == Some(b'%')));
    }
    let mut slots: Vec<Slot> = raw
        .into_iter()
        .map(|(start, end, percent)| {
            let text = &narrative[start..end];
            let value = if text.contains('.') {
                ParamValue::Number(Rational::parse_decimal(text).unwrap_or(Rational::integer(0)))
            } else {
                text.parse::<i64>().map_or(
                    ParamValue::Number(Rational::integer(0)),
                    ParamValue::Integer,
                )
            };
            let sentence = sentences.iter().rposition(|&s| s <= start).unwrap_or(0);
            let s_end = sentences
                .get(sentence + 1)
                .copied()
                .unwrap_or(narrative.len());
            let excerpt = narrative[sentences[sentence]..s_end]
                .split_whitespace()
                .collect::<Vec<_>>()
                .join(" ");
            let name = if percent {
                "percent".to_owned()
            } else {
                previous_word(&narrative[..start])
            };
            Slot {
                name,
                value,
                number_text: text.to_owned(),
                percent,
                start,
                end,
                sentence,
                context: words(&excerpt),
                excerpt,
            }
        })
        .collect();
    let mut counts: BTreeMap<String, usize> = BTreeMap::new();
    for s in &slots {
        *counts.entry(s.name.clone()).or_default() += 1;
    }
    let mut seen: BTreeMap<String, usize> = BTreeMap::new();
    for s in &mut slots {
        if counts[&s.name] > 1 {
            let k = seen.entry(s.name.clone()).or_default();
            *k += 1;
            s.name = format!("{}_{k}", s.name);
        }
    }
    Request { narrative, slots }
}

impl Request {
    /// La narrativa con cada número sustituido por `{{nombre}}`: el runtime la usará para leer los valores de una
    /// petición nueva.
    #[must_use]
    pub fn template(&self) -> String {
        let mut out = String::new();
        let mut last = 0;
        for s in &self.slots {
            out.push_str(&self.narrative[last..s.start]);
            let _ = write!(out, "{{{{{}}}}}", s.name);
            last = s.end;
        }
        out.push_str(&self.narrative[last..]);
        out
    }
}

fn previous_word(prefix: &str) -> String {
    let trimmed = prefix.trim_end();
    let word: String = trimmed
        .chars()
        .rev()
        .take_while(|c| c.is_alphabetic())
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect();
    if word.is_empty() {
        "value".to_owned()
    } else {
        word.to_lowercase()
    }
}

/// Inicios de frase: el texto empieza una frase, y también tras `.`, `!` o `?` seguidos de espacio, y tras una
/// línea en blanco.
fn sentence_starts(text: &str) -> Vec<usize> {
    let bytes = text.as_bytes();
    let mut starts = vec![0];
    for i in 0..bytes.len() {
        let end_mark = matches!(bytes[i], b'.' | b'!' | b'?')
            && bytes.get(i + 1).is_some_and(u8::is_ascii_whitespace);
        let blank = bytes[i] == b'\n' && bytes.get(i + 1) == Some(&b'\n');
        if end_mark || blank {
            starts.push(i + 1);
        }
    }
    starts.dedup();
    starts
}
