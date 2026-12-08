//! 05.04 (b) — Comprobaciones propias del compilador sobre cada candidato.
//!
//! Solo usan lo que el compilador puede ver: la petición, los datos visibles y las salidas de las ejecuciones del
//! [`plan`](super::plan). **Ninguna** usa el oráculo, los verificadores ni los casos reservados.
//!
//! | Id | Comprobación | Regla |
//! | :--- | :--- | :--- |
//! | `K1` | Parametrizable: cada parámetro tiene apariciones vinculadas y ninguna dudosa | genérica |
//! | `K2` | La IR del candidato pasa [`SkillProgram::validate`](crate::program::SkillProgram::validate) (consistencia interna, no corrección) | genérica |
//! | `K3` | `R0` y `R1` terminan con código 0, escriben exactamente las salidas pedidas y `R1` reproduce la salida de `R0` (byte a byte; si no, equivalente con la tolerancia de redondeo, y se anota) | genérica |
//! | `K4` | La salida de `R1` se ajusta al ejemplo de `task.md` | genérica |
//! | `K5` | Con otros valores de los parámetros, el programa termina bien, se ajusta al esquema y su salida **cambia** | genérica (`percent_zero`) y heurística de la tarea (`alternative_branch`) |
//! | `K6` | Propiedades por perturbación (subgradiente): coherencia entre precios y sensibilidad del coste | mecanismo genérico, instancia de la tarea |
//!
//! Una comprobación sin datos para evaluarse queda `skipped` (p. ej. `K6` sin las citas de los SKILL.md).
//! Estado: `not_parameterizable` si falla `K1`; `verified` si ninguna falla; `invalid` en otro caso.

use std::collections::{BTreeMap, BTreeSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::equivalence::equivalent;
use super::plan::{Plan, Purpose, RunSpec};
use super::property::{PropertyRun, SubgradientProperty, evaluate};
use super::schema::conform;

/// Resultado de un paso de una ejecución (lo escribe el ejecutor).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct StepResult {
    pub file: String,
    pub exit_code: i32,
    pub seconds: f64,
    /// Ficheros nuevos o modificados por este paso.
    #[serde(default)]
    pub written: Vec<String>,
}

/// Resultado de una ejecución del plan (lo escribe el ejecutor, `runs/<id>.json`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RunResult {
    pub id: String,
    /// `ok`, `failed`, `timeout` o `skipped` (dependencia fallida).
    pub status: String,
    #[serde(default)]
    pub exit_code: Option<i32>,
    #[serde(default)]
    pub seconds: f64,
    #[serde(default)]
    pub steps: Vec<StepResult>,
    #[serde(default)]
    pub written: Vec<String>,
    #[serde(default)]
    pub deleted: Vec<String>,
    #[serde(default)]
    pub report_sha256: Option<String>,
    #[serde(default)]
    pub detail: Option<String>,
}

/// Una ejecución con su salida principal leída.
#[derive(Debug, Clone)]
pub struct Observed<'a> {
    pub spec: &'a RunSpec,
    pub result: Option<&'a RunResult>,
    pub report: Option<&'a Value>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Outcome {
    Pass,
    Fail,
    Skipped,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CheckResult {
    pub id: String,
    pub outcome: Outcome,
    pub details: Vec<String>,
}

impl CheckResult {
    fn new(id: &str, outcome: Outcome, details: Vec<String>) -> Self {
        Self {
            id: id.to_owned(),
            outcome,
            details,
        }
    }

    fn from_failures(id: &str, failures: Vec<String>, notes: Vec<String>) -> Self {
        let outcome = if failures.is_empty() {
            Outcome::Pass
        } else {
            Outcome::Fail
        };
        Self::new(id, outcome, failures.into_iter().chain(notes).collect())
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Status {
    Verified,
    Invalid,
    NotParameterizable,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CandidateChecks {
    pub unit: String,
    pub status: Status,
    pub checks: Vec<CheckResult>,
    /// Tiempo de `R1` (criterio de desempate de la selección).
    pub r1_seconds: Option<f64>,
}

/// Lo que comparten las comprobaciones de todos los candidatos.
#[derive(Debug)]
pub struct Context<'a> {
    pub plan: &'a Plan,
    pub outputs: &'a [String],
    pub example: Option<&'a Value>,
    pub properties: &'a [SubgradientProperty],
    pub data: &'a Value,
    pub results: &'a BTreeMap<String, RunResult>,
    pub reports: &'a BTreeMap<String, Value>,
}

impl<'a> Context<'a> {
    fn observed(&self, spec: &'a RunSpec) -> Observed<'a> {
        Observed {
            spec,
            result: self.results.get(&spec.id),
            report: self.reports.get(&spec.id),
        }
    }

    /// Problemas de una ejecución que debía terminar bien y escribir exactamente las salidas pedidas.
    fn clean_run(&self, o: &Observed) -> Vec<String> {
        let id = &o.spec.id;
        let Some(r) = o.result else {
            return vec![format!("{id}: sin resultado")];
        };
        let mut out = Vec::new();
        if r.status != "ok" || r.exit_code != Some(0) {
            out.push(format!(
                "{id}: estado {} (código {:?}){}",
                r.status,
                r.exit_code,
                r.detail
                    .as_ref()
                    .map(|d| format!(": {d}"))
                    .unwrap_or_default()
            ));
            return out;
        }
        let written: BTreeSet<&String> = r.written.iter().collect();
        let expected: BTreeSet<&String> = self.outputs.iter().collect();
        if written != expected {
            out.push(format!(
                "{id}: escribe {:?}; la petición pide {:?}",
                r.written, self.outputs
            ));
        }
        if !r.deleted.is_empty() {
            out.push(format!("{id}: borra {:?}", r.deleted));
        }
        if o.report.is_none() {
            out.push(format!("{id}: la salida no es JSON legible"));
        }
        out
    }
}

/// Evalúa las comprobaciones de un candidato. `k1`: motivos por los que no es parametrizable (vacío si lo es);
/// `k2`: errores de validación de su IR.
#[must_use]
#[expect(
    clippy::too_many_lines,
    reason = "K1–K6 en el orden de la tabla del módulo"
)]
pub fn check_candidate(unit: &str, k1: &[String], k2: &[String], ctx: &Context) -> CandidateChecks {
    let mut checks = vec![CheckResult::from_failures("K1", k1.to_vec(), vec![])];
    if !k1.is_empty() {
        return CandidateChecks {
            unit: unit.to_owned(),
            status: Status::NotParameterizable,
            checks,
            r1_seconds: None,
        };
    }
    checks.push(CheckResult::from_failures("K2", k2.to_vec(), vec![]));
    let runs: Vec<Observed> = ctx
        .plan
        .runs
        .iter()
        .filter(|r| r.unit == unit)
        .map(|s| ctx.observed(s))
        .collect();
    let find = |p: fn(&Purpose) -> bool| runs.iter().find(|o| p(&o.spec.purpose));
    let r0 = find(|p| matches!(p, Purpose::Reference));
    let r1 = find(|p| matches!(p, Purpose::Preservation));
    // K3
    let mut k3 = Vec::new();
    let mut k3_notes = Vec::new();
    match (r0, r1) {
        (Some(r0), Some(r1)) => {
            k3.extend(ctx.clean_run(r0));
            k3.extend(ctx.clean_run(r1));
            if k3.is_empty() {
                let same_bytes = r0.result.and_then(|r| r.report_sha256.as_ref())
                    == r1.result.and_then(|r| r.report_sha256.as_ref());
                if !same_bytes {
                    match (r0.report, r1.report) {
                        (Some(a), Some(b)) if equivalent(a, b) => {
                            k3_notes.push(
                                "R1 no es idéntica a R0 byte a byte, pero sí equivalente"
                                    .to_owned(),
                            );
                        }
                        _ => k3.push("la salida de R1 difiere de la de R0".to_owned()),
                    }
                }
            }
        }
        _ => k3.push("faltan R0 o R1 en el plan".to_owned()),
    }
    let k3_ok = k3.is_empty();
    checks.push(CheckResult::from_failures("K3", k3, k3_notes));
    let r1_report = r1.and_then(|o| o.report);
    // K4
    checks.push(match (ctx.example, r1_report) {
        (None, _) => CheckResult::new(
            "K4",
            Outcome::Skipped,
            vec!["la petición no tiene ejemplo JSON".to_owned()],
        ),
        (Some(_), None) => {
            CheckResult::new("K4", Outcome::Fail, vec!["R1 no produjo salida".to_owned()])
        }
        (Some(ex), Some(rep)) => CheckResult::from_failures("K4", conform(rep, ex, ""), vec![]),
    });
    // K5
    let sens: Vec<&Observed> = runs
        .iter()
        .filter(|o| matches!(o.spec.purpose, Purpose::Sensitivity { .. }))
        .collect();
    checks.push(if sens.is_empty() {
        CheckResult::new(
            "K5",
            Outcome::Skipped,
            vec!["no hay valores alternativos".to_owned()],
        )
    } else if !k3_ok {
        CheckResult::new(
            "K5",
            Outcome::Fail,
            vec!["no evaluada: falla K3".to_owned()],
        )
    } else {
        let mut fails = Vec::new();
        let mut notes = Vec::new();
        for o in sens {
            let Purpose::Sensitivity { changed, rule, .. } = &o.spec.purpose else {
                continue;
            };
            let mut f = ctx.clean_run(o);
            if let (Some(ex), Some(rep)) = (ctx.example, o.report) {
                f.extend(conform(rep, ex, &o.spec.id));
            }
            if f.is_empty() {
                if r1_report.is_some_and(|r1| o.report.is_some_and(|x| equivalent(x, r1))) {
                    f.push(format!(
                        "{}: cambiar {changed:?} no cambia la salida ({rule})",
                        o.spec.id
                    ));
                } else {
                    notes.push(format!(
                        "{}: cambiar {changed:?} cambia la salida ({rule})",
                        o.spec.id
                    ));
                }
            }
            fails.extend(f);
        }
        CheckResult::from_failures("K5", fails, notes)
    });
    // K6
    if ctx.properties.is_empty() {
        checks.push(CheckResult::new(
            "K6",
            Outcome::Skipped,
            vec!["ninguna propiedad activada".to_owned()],
        ));
    } else if !k3_ok {
        checks.push(CheckResult::new(
            "K6",
            Outcome::Fail,
            vec!["no evaluada: falla K3".to_owned()],
        ));
    } else {
        let mut fails = Vec::new();
        let mut notes = Vec::new();
        for p in ctx.properties {
            let prop_runs: Vec<PropertyRun> = runs
                .iter()
                .filter_map(|o| match &o.spec.purpose {
                    Purpose::Property { property, eps } if *property == p.id => {
                        let deltas = ctx
                            .plan
                            .inputs
                            .iter()
                            .find(|i| i.name == o.spec.input)
                            .map(|i| i.deltas.clone())
                            .unwrap_or_default();
                        let ok = ctx.clean_run(o).is_empty();
                        Some((*eps, if ok { o.report.cloned() } else { None }, deltas))
                    }
                    _ => None,
                })
                .collect();
            let Some(observed) = r1_report else { continue };
            let ev = evaluate(p, ctx.data, observed, &prop_runs);
            let line = format!(
                "{}: peor razón violación/tolerancia = {:.3}",
                p.id, ev.worst_ratio
            );
            if ev.pass {
                notes.push(line);
            } else {
                fails.push(line);
                fails.extend(ev.details.into_iter().take(6));
            }
        }
        checks.push(CheckResult::from_failures("K6", fails, notes));
    }
    let status = if checks.iter().any(|c| c.outcome == Outcome::Fail) {
        Status::Invalid
    } else {
        Status::Verified
    };
    let r1_seconds = r1.and_then(|o| o.result).map(|r| r.seconds);
    CandidateChecks {
        unit: unit.to_owned(),
        status,
        checks,
        r1_seconds,
    }
}
