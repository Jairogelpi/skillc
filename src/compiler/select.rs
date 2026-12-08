//! 05.05 — Selección con criterios fijados de antemano, o abstención.
//!
//! 1. Solo optan los candidatos `verified` ([`checks`](super::checks)).
//! 2. Se agrupan por **equivalencia de su salida** observada (`R1`, [`equivalent`]): en orden de unidad, cada uno
//!    entra en el primer grupo cuyo representante (el primero que entró) es equivalente, o abre uno nuevo.
//! 3. Más de un grupo: las comprobaciones propias no distinguen entre modelos distintos que la petición admite →
//!    `underdetermined` (ambigüedad de la especificación; se registra, no se resuelve adivinando).
//! 4. Se elige el grupo más numeroso; empate: menor mediana del tiempo de `R1`; empate: el que contiene la unidad
//!    menor. Dentro del grupo: menor tiempo de `R1`; empate: unidad menor.
//! 5. Ningún candidato `verified`: **abstención** (ningún candidato suficientemente válido).
//!
//! No hay ninguna regla que mencione un candidato concreto, ni usa los resultados de ningún verificador.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::checks::{CandidateChecks, Status};
use super::equivalence::equivalent;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Cluster {
    pub members: Vec<String>,
    pub median_r1_seconds: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum Selection {
    Selected {
        unit: String,
        underdetermined: bool,
        clusters: Vec<Cluster>,
        reason: String,
    },
    Abstained {
        reason: String,
    },
}

fn median(mut xs: Vec<f64>) -> f64 {
    if xs.is_empty() {
        return f64::INFINITY;
    }
    xs.sort_by(f64::total_cmp);
    let n = xs.len();
    if n % 2 == 1 {
        xs[n / 2]
    } else {
        f64::midpoint(xs[n / 2 - 1], xs[n / 2])
    }
}

/// Selecciona. `reports`: salida de `R1` por unidad.
#[must_use]
pub fn select(candidates: &[CandidateChecks], reports: &BTreeMap<String, Value>) -> Selection {
    let mut verified: Vec<&CandidateChecks> = candidates
        .iter()
        .filter(|c| c.status == Status::Verified && reports.contains_key(&c.unit))
        .collect();
    verified.sort_by(|a, b| a.unit.cmp(&b.unit));
    if verified.is_empty() {
        return Selection::Abstained {
            reason: format!(
                "ningún candidato suficientemente válido: 0 de {} superan las comprobaciones propias",
                candidates.len()
            ),
        };
    }
    let mut groups: Vec<Vec<&CandidateChecks>> = Vec::new();
    for c in verified {
        let rep = &reports[&c.unit];
        match groups
            .iter_mut()
            .find(|g| equivalent(&reports[&g[0].unit], rep))
        {
            Some(g) => g.push(c),
            None => groups.push(vec![c]),
        }
    }
    let seconds = |c: &CandidateChecks| c.r1_seconds.unwrap_or(f64::INFINITY);
    let clusters: Vec<Cluster> = groups
        .iter()
        .map(|g| Cluster {
            members: g.iter().map(|c| c.unit.clone()).collect(),
            median_r1_seconds: median(g.iter().map(|c| seconds(c)).collect()),
        })
        .collect();
    let best = clusters
        .iter()
        .enumerate()
        .min_by(|(_, a), (_, b)| {
            b.members
                .len()
                .cmp(&a.members.len())
                .then(a.median_r1_seconds.total_cmp(&b.median_r1_seconds))
                .then(a.members[0].cmp(&b.members[0]))
        })
        .map_or(0, |(i, _)| i);
    let chosen = groups[best]
        .iter()
        .min_by(|a, b| seconds(a).total_cmp(&seconds(b)).then(a.unit.cmp(&b.unit)))
        .map(|c| c.unit.clone())
        .unwrap_or_default();
    let underdetermined = clusters.len() > 1;
    let reason = format!(
        "{} candidato(s) verificados en {} grupo(s) de salidas equivalentes; grupo elegido: {} miembro(s), mediana \
         R1 {:.1} s; dentro del grupo, el de menor tiempo de R1",
        clusters.iter().map(|c| c.members.len()).sum::<usize>(),
        clusters.len(),
        clusters[best].members.len(),
        clusters[best].median_r1_seconds
    );
    Selection::Selected {
        unit: chosen,
        underdetermined,
        clusters,
        reason,
    }
}
