//! 05.02 — Vinculación de los parámetros con apariciones concretas del código.
//!
//! Reglas (todas **genéricas**; se fijaron antes de ejecutar ninguna comprobación):
//!
//! | Regla | Condición | Papel |
//! | :--- | :--- | :--- |
//! | `bind.value_match` | El literal es `T(valor observado)` para una codificación `T` del parámetro (identidad; si es un porcentaje, también `p/100` y `1 + p/100`) | **Necesaria**, nunca suficiente |
//! | `bind.cooccurrence` | En la misma expresión hay un literal de **otro** parámetro de la misma frase de la petición (`f == 64 and t == 1501`, `(64, 1501)`) | Evidencia estructural |
//! | `bind.identifier` | Un nombre que designa el literal (variable, argumento, parámetro) comparte una palabra con la frase de la petición (o con el vocabulario de porcentajes, si lo es) | Evidencia de nombre |
//! | `bind.percent_multiplier` | Codificación `1 + p/100` usada como factor de una multiplicación | Evidencia de uso |
//!
//! Una aparición es [`BindingStatus::Bound`] si cumple `value_match` y al menos una evidencia más, se puede
//! sustituir (no está en un patrón `match` ni negada) y su valor no coincide con el de otro parámetro. Si solo
//! cumple `value_match`, queda [`BindingStatus::Candidate`] y conserva su literal.
//!
//! Un candidato es **parametrizable** si cada parámetro tiene al menos una aparición vinculada y **ninguna**
//! candidata: un literal que coincide sin evidencia podría ser el parámetro, y dejarlo fijo daría un programa que
//! responde a medias. Ante la duda, el compilador se abstiene de ese candidato.

use std::collections::BTreeSet;

use serde::{Deserialize, Serialize};

use super::facts::FileFacts;
use super::request::{Request, Slot};
use crate::program::{
    ArtifactId, BindingStatus, Decision, Evidence, Exposure, Occurrence, ParamValue, Parameter,
    ParameterName, Rational, RuleKind, Transform,
};
use crate::syntax::SourceSpan;

/// Vocabulario genérico de los porcentajes (en inglés, el idioma de las peticiones y del código del corpus).
pub const PERCENT_WORDS: &[&str] = &[
    "percent",
    "percentage",
    "pct",
    "factor",
    "multiplier",
    "scale",
    "ratio",
    "increase",
    "increased",
];

/// Codificaciones admitidas de un parámetro.
#[must_use]
pub fn encodings(slot: &Slot) -> Vec<Transform> {
    let mut out = vec![Transform::Identity];
    if slot.percent {
        let hundredth = Rational::new(1, 100).unwrap_or(Rational::integer(0));
        out.push(Transform::Affine {
            scale: hundredth,
            offset: Rational::integer(0),
        });
        out.push(Transform::Affine {
            scale: hundredth,
            offset: Rational::integer(1),
        });
    }
    out
}

/// Palabras de un identificador: `RATE_MULTIPLIER_CF` → {rate, multiplier}; `lineScale` → {line, scale}.
#[must_use]
pub fn identifier_words(identifier: &str) -> BTreeSet<String> {
    let mut words = BTreeSet::new();
    let mut current = String::new();
    let mut prev_lower = false;
    for c in identifier.chars() {
        let boundary = !c.is_alphabetic() || (c.is_uppercase() && prev_lower);
        if boundary && !current.is_empty() {
            words.insert(std::mem::take(&mut current).to_lowercase());
        }
        if c.is_alphabetic() {
            current.push(c);
        }
        prev_lower = c.is_lowercase();
    }
    if !current.is_empty() {
        words.insert(current.to_lowercase());
    }
    words.retain(|w| w.chars().count() >= 3);
    words
}

/// ¿Comparten palabra? Igualdad, o una es prefijo de la otra con al menos 4 letras (`increase`/`increased`).
#[must_use]
pub fn words_match(a: &BTreeSet<String>, b: &BTreeSet<String>) -> Option<String> {
    for x in a {
        for y in b {
            let (short, long) = if x.len() <= y.len() { (x, y) } else { (y, x) };
            if x == y || (short.len() >= 4 && long.starts_with(short.as_str())) {
                return Some(x.clone());
            }
        }
    }
    None
}

/// Resultado de vincular un candidato.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CandidateBinding {
    pub parameters: Vec<Parameter>,
    pub parameterizable: bool,
    /// Por qué no es parametrizable (vacío si lo es).
    pub reasons: Vec<String>,
}

struct Match<'a> {
    file: &'a str,
    lit: usize,
    slot: usize,
    transform: Transform,
}

/// Vincula los parámetros de la petición con los literales de los ficheros de un candidato.
#[must_use]
#[expect(
    clippy::too_many_lines,
    reason = "las reglas se leen juntas, en el orden de la tabla del módulo"
)]
pub fn bind(request: &Request, files: &[(String, FileFacts)]) -> CandidateBinding {
    // 1. Coincidencias de valor (regla necesaria).
    let mut matches: Vec<Match> = Vec::new();
    for (file, facts) in files {
        for (li, lit) in facts.literals.iter().enumerate() {
            let Some(value) = lit.value() else { continue };
            for (si, slot) in request.slots.iter().enumerate() {
                for t in encodings(slot) {
                    if t.apply(&slot.value).is_some_and(|v| v.same_value(&value)) {
                        matches.push(Match {
                            file,
                            lit: li,
                            slot: si,
                            transform: t,
                        });
                        break; // una codificación por parámetro basta
                    }
                }
            }
        }
    }
    let facts_of = |file: &str| files.iter().find(|(f, _)| f == file).map(|(_, x)| x);
    let mut occurrences: Vec<Vec<Occurrence>> = vec![Vec::new(); request.slots.len()];
    for m in &matches {
        let Some(facts) = facts_of(m.file) else {
            continue;
        };
        let lit = &facts.literals[m.lit];
        let slot = &request.slots[m.slot];
        let ambiguous = matches
            .iter()
            .any(|o| o.file == m.file && o.lit == m.lit && o.slot != m.slot);
        let mut evidence = vec![Evidence::RequestMention {
            excerpt: slot.excerpt.clone(),
        }];
        let mut rules = Vec::new();
        // Coaparición con un literal de otro parámetro de la misma frase.
        if lit.group >= 0 {
            let partner = matches.iter().find(|o| {
                o.file == m.file
                    && o.slot != m.slot
                    && request.slots[o.slot].sentence == slot.sentence
                    && facts.literals[o.lit].group == lit.group
            });
            if let Some(p) = partner {
                evidence.push(Evidence::DataFlow {
                    description: format!(
                        "aparece en la misma expresión que el valor de `{}` ({}); la petición los menciona en la \
                         misma frase",
                        request.slots[p.slot].name, facts.literals[p.lit].text
                    ),
                });
                rules.push("bind.cooccurrence");
            }
        }
        // Nombre que lo designa.
        let mut vocabulary = slot.context.clone();
        if slot.percent {
            vocabulary.extend(PERCENT_WORDS.iter().map(|w| (*w).to_owned()));
        }
        for name in &lit.names {
            if let Some(word) = words_match(&identifier_words(name), &vocabulary) {
                evidence.push(Evidence::IdentifierName {
                    identifier: format!("{name} (palabra «{word}»)"),
                });
                rules.push("bind.identifier");
                break;
            }
        }
        // Factor multiplicativo 1 + p/100.
        let is_increase_factor = matches!(&m.transform, Transform::Affine { offset, .. } if *offset == Rational::integer(1));
        if slot.percent && is_increase_factor && lit.mult {
            evidence.push(Evidence::DataFlow {
                description: "factor `1 + p/100` de una multiplicación".to_owned(),
            });
            rules.push("bind.percent_multiplier");
        }
        let blocked = if !lit.transformable {
            Some("bind.not_transformable")
        } else if lit.negated {
            Some("bind.negated_literal")
        } else if ambiguous {
            Some("bind.ambiguous_value")
        } else {
            None
        };
        let (status, rule) = match (blocked, rules.is_empty()) {
            (Some(b), _) => (BindingStatus::Candidate, b.to_owned()),
            (None, true) => (BindingStatus::Candidate, "bind.value_match_only".to_owned()),
            (None, false) => (
                BindingStatus::Bound,
                format!("bind.value_match+{}", rules.join("+")),
            ),
        };
        if status == BindingStatus::Candidate {
            evidence.truncate(1); // solo la mención: la evidencia no basta
        }
        occurrences[m.slot].push(Occurrence {
            artifact: ArtifactId(m.file.to_owned()),
            span: SourceSpan::new(
                u32::try_from(lit.start).unwrap_or(u32::MAX),
                u32::try_from(lit.end).unwrap_or(u32::MAX),
            ),
            text: lit.text.clone(),
            literal: lit.value().unwrap_or(ParamValue::Integer(0)),
            transform: m.transform.clone(),
            status,
            evidence,
            decision: Decision {
                rule,
                kind: RuleKind::Generic,
            },
        });
    }
    let mut reasons = Vec::new();
    let parameters = request
        .slots
        .iter()
        .zip(occurrences)
        .map(|(slot, occs)| {
            let bound = occs
                .iter()
                .filter(|o| o.status == BindingStatus::Bound)
                .count();
            let candidate = occs
                .iter()
                .filter(|o| o.status == BindingStatus::Candidate)
                .count();
            if bound == 0 {
                reasons.push(format!("`{}`: ninguna aparición vinculada", slot.name));
            }
            if candidate > 0 {
                reasons.push(format!(
                    "`{}`: {candidate} aparición(es) sin evidencia suficiente",
                    slot.name
                ));
            }
            Parameter {
                name: ParameterName(slot.name.clone()),
                ty: slot.param_type(),
                observed: slot.value.clone(),
                exposure: Exposure::Request {
                    slot: slot.name.clone(),
                },
                occurrences: occs,
            }
        })
        .collect();
    CandidateBinding {
        parameterizable: reasons.is_empty(),
        parameters,
        reasons,
    }
}
