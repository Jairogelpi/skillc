//! Propiedades comprobadas por **perturbación controlada** de las entradas.
//!
//! **Mecanismo genérico** ([`SubgradientProperty`], [`perturb`], [`evaluate`]): modificar una entrada en una
//! dirección `δ`, volver a ejecutar el mismo programa y comprobar una relación entre sus salidas. Aquí, la
//! desigualdad del subgradiente de una función convexa:
//!
//! ```text
//! C(D + δ) − C(D) >= gᵀδ      para todo δ (con +ε y con −ε, y con varias magnitudes)
//! ```
//!
//! donde `C` es un objetivo de la salida y `g` el gradiente que el propio programa comunica. Si `C` es el óptimo de
//! un problema convexo y `g` un subgradiente válido (no tiene por qué ser único), la desigualdad se cumple con
//! cualquier `ε`. Con `+δ` y `−δ` acota `gᵀδ` por los dos lados. La tolerancia suma el redondeo de lo comunicado y
//! una precisión relativa del resolutor.
//!
//! **Instancia específica de la tarea** ([`marginal_price_properties`]): el objetivo es el coste de cada
//! escenario, el gradiente los precios marginales por nudo (o el precio de la reserva) y la entrada la demanda de
//! un conjunto aleatorio de nudos (o el requisito de reserva). Solo existe si [`knowledge`](super::knowledge)
//! encuentra sus citas.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::equivalence::half_unit;
use super::knowledge::Knowledge;
use super::rng::SplitMix64;

/// Qué entrada se perturba.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Selector {
    /// Una columna de varias filas de una tabla (lista de listas).
    Column {
        array: String,
        column: usize,
        rows: Vec<usize>,
    },
    /// Un número en la raíz del documento.
    Key { key: String },
}

/// Dónde está el gradiente comunicado en la salida.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum GradientRef {
    /// Una lista de objetos `{clave, valor}`; la clave de cada fila perturbada es `data[array][fila][key_column]`.
    Keyed {
        list: String,
        key_field: String,
        value_field: String,
        array: String,
        key_column: usize,
    },
    /// Un número.
    Scalar { pointer: String },
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SubgradientProperty {
    pub id: String,
    pub data_file: String,
    pub selector: Selector,
    /// Magnitudes `ε` de la perturbación (cada una con `+` y `−`).
    pub magnitudes: Vec<f64>,
    /// (puntero al objetivo, su gradiente)
    pub objectives: Vec<(String, GradientRef)>,
    /// Precisión relativa admitida al resolutor (declarada, no calibrada).
    pub solver_rel_tol: f64,
}

impl SubgradientProperty {
    /// Nombre de la variante de entrada para `±ε`.
    #[must_use]
    pub fn input_name(&self, eps: f64) -> String {
        format!(
            "{}_{}{}",
            self.id,
            if eps >= 0.0 { "plus" } else { "minus" },
            eps.abs()
        )
    }
}

/// Aplica `delta` a la entrada. Devuelve los datos nuevos y el cambio **real** por fila (tras redondear en `f64`).
#[must_use]
pub fn perturb(
    data: &Value,
    selector: &Selector,
    delta: f64,
) -> Option<(Value, Vec<(usize, f64)>)> {
    let mut out = data.clone();
    let mut actual = Vec::new();
    match selector {
        Selector::Column {
            array,
            column,
            rows,
        } => {
            let table = out.get_mut(array)?.as_array_mut()?;
            for &r in rows {
                let cell = table.get_mut(r)?.as_array_mut()?.get_mut(*column)?;
                let old = cell.as_f64()?;
                let new = old + delta;
                *cell = serde_json::Number::from_f64(new).map(Value::Number)?;
                actual.push((r, new - old));
            }
        }
        Selector::Key { key } => {
            let cell = out.get_mut(key)?;
            let old = cell.as_f64()?;
            let new = old + delta;
            *cell = serde_json::Number::from_f64(new).map(Value::Number)?;
            actual.push((usize::MAX, new - old));
        }
    }
    Some((out, actual))
}

/// Resultado de evaluar una propiedad sobre un candidato.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PropertyEval {
    pub id: String,
    pub pass: bool,
    pub details: Vec<String>,
    /// Mayor violación relativa a la tolerancia (`> 1`: falla).
    pub worst_ratio: f64,
}

fn number(v: &Value, pointer: &str) -> Option<f64> {
    v.pointer(pointer)?.as_f64()
}

fn gradient_dot(
    g: &GradientRef,
    data: &Value,
    report: &Value,
    deltas: &[(usize, f64)],
) -> Result<(f64, f64), String> {
    match g {
        GradientRef::Scalar { pointer } => {
            let x = number(report, pointer).ok_or_else(|| format!("{pointer}: no es un número"))?;
            let (_, d) = deltas.first().copied().unwrap_or((0, 0.0));
            Ok((x * d, d.abs() * half_unit(x)))
        }
        GradientRef::Keyed {
            list,
            key_field,
            value_field,
            array,
            key_column,
        } => {
            let entries = report
                .pointer(list)
                .and_then(Value::as_array)
                .ok_or_else(|| format!("{list}: no es una lista"))?;
            let map: BTreeMap<i64, f64> = entries
                .iter()
                .filter_map(|e| {
                    let k = e.get(key_field)?.as_f64()?;
                    Some((int_key(k), e.get(value_field)?.as_f64()?))
                })
                .collect();
            let rows = data
                .get(array)
                .and_then(Value::as_array)
                .ok_or_else(|| format!("datos: falta `{array}`"))?;
            let (mut dot, mut unc) = (0.0, 0.0);
            for &(r, d) in deltas {
                let key = rows
                    .get(r)
                    .and_then(|row| row.get(*key_column))
                    .and_then(Value::as_f64)
                    .map(int_key)
                    .ok_or_else(|| format!("fila {r} sin clave"))?;
                let g = *map
                    .get(&key)
                    .ok_or_else(|| format!("la salida no tiene valor para la clave {key}"))?;
                dot += g * d;
                unc += d.abs() * half_unit(g);
            }
            Ok((dot, unc))
        }
    }
}

/// Una ejecución perturbada: (ε con signo, su salida si terminó bien, cambio real por fila).
pub type PropertyRun = (f64, Option<Value>, Vec<(usize, f64)>);

/// Clave entera de un número (identificadores escritos como `7` o `7.0`).
#[expect(
    clippy::cast_possible_truncation,
    reason = "identificadores: enteros pequeños; `as` satura"
)]
fn int_key(x: f64) -> i64 {
    x.round() as i64
}

/// Evalúa la desigualdad del subgradiente. `runs`: (ε con signo, salida de esa ejecución, cambios reales).
#[must_use]
pub fn evaluate(
    prop: &SubgradientProperty,
    data: &Value,
    observed: &Value,
    runs: &[PropertyRun],
) -> PropertyEval {
    let mut details = Vec::new();
    let mut pass = true;
    let mut worst: f64 = 0.0;
    for (pointer, grad) in &prop.objectives {
        let Some(c0) = number(observed, pointer) else {
            return PropertyEval {
                id: prop.id.clone(),
                pass: false,
                details: vec![format!("{pointer}: falta")],
                worst_ratio: f64::INFINITY,
            };
        };
        for (eps, report, deltas) in runs {
            let Some(report) = report else {
                pass = false;
                details.push(format!("ε={eps}: la ejecución no produjo salida"));
                continue;
            };
            let Some(c) = number(report, pointer) else {
                pass = false;
                details.push(format!("ε={eps}: {pointer} falta"));
                continue;
            };
            let (dot, grad_unc) = match gradient_dot(grad, data, observed, deltas) {
                Ok(x) => x,
                Err(e) => {
                    pass = false;
                    details.push(format!("ε={eps}: {e}"));
                    continue;
                }
            };
            let tol = half_unit(c0)
                + half_unit(c)
                + prop.solver_rel_tol * (c0.abs() + c.abs())
                + grad_unc;
            let slack = (c - c0) - dot; // debe ser >= −tol
            let ratio = if slack < 0.0 { -slack / tol } else { 0.0 };
            worst = worst.max(ratio);
            if slack < -tol {
                pass = false;
                details.push(format!(
                    "{pointer}, ε={eps}: ΔC = {:.4} < gᵀδ = {dot:.4} − tol {tol:.4} (holgura {slack:.4})",
                    c - c0
                ));
            }
        }
    }
    PropertyEval {
        id: prop.id.clone(),
        pass,
        details,
        worst_ratio: worst,
    }
}

/// Parámetros declarados de la instancia (fijados antes de ejecutar ninguna comprobación).
pub const DEMAND_ROWS: usize = 50;
pub const DEMAND_MAGNITUDES: [f64; 2] = [0.5, 2.0];
pub const RESERVE_MAGNITUDES: [f64; 1] = [1.0];
pub const SOLVER_REL_TOL: f64 = 1e-6;

/// Instancia de la tarea: coherencia de los precios marginales (y del de la reserva) con la sensibilidad del coste.
#[must_use]
pub fn marginal_price_properties(
    k: &Knowledge,
    data: &Value,
    data_file: &str,
    seed: u64,
) -> Vec<SubgradientProperty> {
    let mut out = Vec::new();
    let scenarios = ["base_case", "counterfactual"];
    if k.has(&[
        "price_definition",
        "demand_column",
        "bus_id_column",
        "cost_field",
        "price_list_field",
        "price_value_field",
    ]) {
        let n = data
            .get("bus")
            .and_then(Value::as_array)
            .map_or(0, Vec::len);
        let rows = SplitMix64::new(seed).sample(n, DEMAND_ROWS);
        out.push(SubgradientProperty {
            id: "demand_price".to_owned(),
            data_file: data_file.to_owned(),
            selector: Selector::Column {
                array: "bus".to_owned(),
                column: 2,
                rows,
            },
            magnitudes: DEMAND_MAGNITUDES.to_vec(),
            objectives: scenarios
                .iter()
                .map(|s| {
                    (
                        format!("/{s}/total_cost_dollars_per_hour"),
                        GradientRef::Keyed {
                            list: format!("/{s}/lmp_by_bus"),
                            key_field: "bus".to_owned(),
                            value_field: "lmp_dollars_per_MWh".to_owned(),
                            array: "bus".to_owned(),
                            key_column: 0,
                        },
                    )
                })
                .collect(),
            solver_rel_tol: SOLVER_REL_TOL,
        });
    }
    if k.has(&[
        "price_definition",
        "reserve_requirement_key",
        "cost_field",
        "reserve_price_field",
    ]) {
        out.push(SubgradientProperty {
            id: "reserve_price".to_owned(),
            data_file: data_file.to_owned(),
            selector: Selector::Key {
                key: "reserve_requirement".to_owned(),
            },
            magnitudes: RESERVE_MAGNITUDES.to_vec(),
            objectives: scenarios
                .iter()
                .map(|s| {
                    (
                        format!("/{s}/total_cost_dollars_per_hour"),
                        GradientRef::Scalar {
                            pointer: format!("/{s}/reserve_mcp_dollars_per_MWh"),
                        },
                    )
                })
                .collect(),
            solver_rel_tol: SOLVER_REL_TOL,
        });
    }
    out
}

/// Valores alternativos de un par de parámetros que son los extremos de una línea de los datos (heurística de la
/// tarea, con cita): la primera otra línea, en el orden del fichero, cuyo par de extremos es único.
#[must_use]
pub fn alternative_endpoints(k: &Knowledge, data: &Value, a: i64, b: i64) -> Option<(i64, i64)> {
    if !k.has(&["branch_from_column", "branch_to_column"]) {
        return None;
    }
    let rows = data.get("branch")?.as_array()?;
    let ends: Vec<(i64, i64)> = rows
        .iter()
        .filter_map(|r| Some((int_key(r.get(0)?.as_f64()?), int_key(r.get(1)?.as_f64()?))))
        .collect();
    let same =
        |p: (i64, i64), q: (i64, i64)| (p.0 == q.0 && p.1 == q.1) || (p.0 == q.1 && p.1 == q.0);
    if !ends.iter().any(|&e| same(e, (a, b))) {
        return None; // los valores no son los extremos de una línea
    }
    ends.iter()
        .copied()
        .find(|&e| !same(e, (a, b)) && ends.iter().filter(|&&x| same(x, e)).count() == 1)
}
