//! 05.04 (a) — Plan de ejecuciones: qué variantes de cada candidato se ejecutan, con qué entrada y con qué valores
//! de los parámetros. El compilador **no ejecuta** nada: emite el plan, un ejecutor aislado lo cumple y las
//! comprobaciones ([`checks`](super::checks)) leen los resultados.
//!
//! | Ejecución | Código | Entrada | Parámetros | Para qué | Regla |
//! | :--- | :--- | :--- | :--- | :--- | :--- |
//! | `R0` | original | observada | — | referencia | genérica |
//! | `R1` | compilado | observada | observados | la transformación conserva la salida | genérica |
//! | `R2` | compilado | observada | cada porcentaje a 0 | el parámetro influye en la salida | genérica |
//! | `R3` | compilado | observada | otro par de extremos de línea | ídem | heurística de la tarea (con cita) |
//! | `P…` | compilado | perturbada (±ε) | observados | propiedad del subgradiente | mecanismo genérico, instancia de la tarea |
//!
//! Todas salvo `R0` dependen de `R0` y `R1`: si el candidato compilado no reproduce su propia salida, no se gasta
//! más cómputo en él.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::Logged;
use super::knowledge::Knowledge;
use super::property::{SubgradientProperty, alternative_endpoints, perturb};
use super::request::Request;
use crate::program::{ParamValue, RuleKind};

/// Qué código ejecuta una ejecución.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CodeVariant {
    Original,
    Compiled,
}

/// Para qué sirve una ejecución.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum Purpose {
    Reference,
    Preservation,
    /// Valores distintos de los observados (comprobación de sensibilidad).
    Sensitivity {
        changed: Vec<String>,
        rule: String,
        rule_kind: RuleKind,
    },
    Property {
        property: String,
        eps: f64,
    },
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RunSpec {
    pub id: String,
    pub unit: String,
    pub code: CodeVariant,
    /// Nombre de la variante de entrada (`inputs/<nombre>.json` se monta como el fichero de datos).
    pub input: String,
    /// Valores de los parámetros (variable de entorno `SKILLC_PARAMS`). Los racionales van como texto `"n/d"`,
    /// que `fractions.Fraction` lee exactamente.
    pub params: BTreeMap<String, Value>,
    pub depends_on: Vec<String>,
    pub purpose: Purpose,
}

/// Una variante de los datos de entrada.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct InputVariant {
    pub name: String,
    pub property: Option<String>,
    pub eps: f64,
    /// Cambio real aplicado a cada fila (`usize::MAX`: clave raíz).
    pub deltas: Vec<(usize, f64)>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Plan {
    /// Nombre del fichero de datos en el directorio de trabajo (p. ej. `network.json`).
    pub data_file: String,
    pub inputs: Vec<InputVariant>,
    pub runs: Vec<RunSpec>,
    pub run_timeout_s: u64,
}

/// Nombre de la entrada observada.
pub const OBSERVED: &str = "observed";

/// Valor de un parámetro para `SKILLC_PARAMS`.
#[must_use]
pub fn param_json(v: &ParamValue) -> Value {
    match v {
        ParamValue::Integer(i) => Value::from(*i),
        ParamValue::Number(r) => Value::from(format!("{}/{}", r.numerator(), r.denominator())),
        ParamValue::Text(t) => Value::from(t.clone()),
        ParamValue::Boolean(b) => Value::from(*b),
    }
}

/// Valores observados de todos los parámetros de la petición.
#[must_use]
pub fn observed_params(request: &Request) -> BTreeMap<String, Value> {
    request
        .slots
        .iter()
        .map(|s| (s.name.clone(), param_json(&s.value)))
        .collect()
}

/// Una variante de sensibilidad: (parámetros cambiados, valores de todos, regla, tipo de regla).
pub type SensitivityVariant = (Vec<String>, BTreeMap<String, Value>, String, RuleKind);

/// Variantes de sensibilidad. Las mismas para todos los candidatos.
#[must_use]
pub fn sensitivity_variants(
    request: &Request,
    k: &Knowledge,
    data: &Value,
    log: &mut Vec<Logged>,
) -> Vec<SensitivityVariant> {
    let observed = observed_params(request);
    let mut out = Vec::new();
    // Genérica: un porcentaje a 0 (valor neutro: «aumentar un 0 %» no cambia nada).
    for s in request.slots.iter().filter(|s| s.percent) {
        let mut p = observed.clone();
        p.insert(s.name.clone(), Value::from(0));
        out.push((
            vec![s.name.clone()],
            p,
            "sensitivity.percent_zero".to_owned(),
            RuleKind::Generic,
        ));
        log.push(Logged::new(
            "sensitivity.percent_zero",
            RuleKind::Generic,
            format!("`{}` = 0", s.name),
        ));
    }
    // Heurística de la tarea: dos enteros de la misma frase que son los extremos de una línea de los datos.
    let ints: Vec<_> = request
        .slots
        .iter()
        .filter_map(|s| match s.value {
            ParamValue::Integer(v) if !s.percent => Some((s, v)),
            _ => None,
        })
        .collect();
    for (i, (a, va)) in ints.iter().enumerate() {
        for (b, vb) in &ints[i + 1..] {
            if a.sentence != b.sentence {
                continue;
            }
            match alternative_endpoints(k, data, *va, *vb) {
                Some((x, y)) => {
                    let mut p = observed.clone();
                    p.insert(a.name.clone(), Value::from(x));
                    p.insert(b.name.clone(), Value::from(y));
                    out.push((
                        vec![a.name.clone(), b.name.clone()],
                        p,
                        "sensitivity.alternative_branch".to_owned(),
                        RuleKind::TaskHeuristic,
                    ));
                    log.push(Logged::new(
                        "sensitivity.alternative_branch",
                        RuleKind::TaskHeuristic,
                        format!("`{}`, `{}` = {x}, {y} (otra línea de los datos, de extremos únicos)", a.name, b.name),
                    ));
                }
                None => log.push(Logged::new(
                    "sensitivity.alternative_branch",
                    RuleKind::TaskHeuristic,
                    format!("`{}`, `{}`: sin valor alternativo (faltan citas o no son extremos de una línea)", a.name, b.name),
                )),
            }
        }
    }
    out
}

/// Variantes de la entrada para las propiedades. Devuelve las variantes y sus datos (para escribirlos).
#[must_use]
pub fn property_inputs(props: &[SubgradientProperty], data: &Value) -> Vec<(InputVariant, Value)> {
    let mut out = Vec::new();
    for p in props {
        for &m in &p.magnitudes {
            for eps in [m, -m] {
                if let Some((value, deltas)) = perturb(data, &p.selector, eps) {
                    out.push((
                        InputVariant {
                            name: p.input_name(eps),
                            property: Some(p.id.clone()),
                            eps,
                            deltas,
                        },
                        value,
                    ));
                }
            }
        }
    }
    out
}

/// Plan completo para los candidatos parametrizables.
#[must_use]
pub fn build(
    units: &[String],
    request: &Request,
    sensitivity: &[SensitivityVariant],
    property_inputs: &[InputVariant],
    data_file: &str,
    run_timeout_s: u64,
) -> Plan {
    let observed = observed_params(request);
    let mut runs = Vec::new();
    for unit in units {
        let r0 = format!("{unit}__R0");
        let r1 = format!("{unit}__R1");
        runs.push(RunSpec {
            id: r0.clone(),
            unit: unit.clone(),
            code: CodeVariant::Original,
            input: OBSERVED.to_owned(),
            params: BTreeMap::new(),
            depends_on: vec![],
            purpose: Purpose::Reference,
        });
        runs.push(RunSpec {
            id: r1.clone(),
            unit: unit.clone(),
            code: CodeVariant::Compiled,
            input: OBSERVED.to_owned(),
            params: observed.clone(),
            depends_on: vec![r0.clone()],
            purpose: Purpose::Preservation,
        });
        let deps = vec![r0, r1];
        for (i, (changed, params, rule, kind)) in sensitivity.iter().enumerate() {
            runs.push(RunSpec {
                id: format!("{unit}__S{}", i + 1),
                unit: unit.clone(),
                code: CodeVariant::Compiled,
                input: OBSERVED.to_owned(),
                params: params.clone(),
                depends_on: deps.clone(),
                purpose: Purpose::Sensitivity {
                    changed: changed.clone(),
                    rule: rule.clone(),
                    rule_kind: *kind,
                },
            });
        }
        for inp in property_inputs {
            runs.push(RunSpec {
                id: format!("{unit}__{}", inp.name),
                unit: unit.clone(),
                code: CodeVariant::Compiled,
                input: inp.name.clone(),
                params: observed.clone(),
                depends_on: deps.clone(),
                purpose: Purpose::Property {
                    property: inp.property.clone().unwrap_or_default(),
                    eps: inp.eps,
                },
            });
        }
    }
    let mut inputs = vec![InputVariant {
        name: OBSERVED.to_owned(),
        property: None,
        eps: 0.0,
        deltas: vec![],
    }];
    inputs.extend(property_inputs.iter().cloned());
    Plan {
        data_file: data_file.to_owned(),
        inputs,
        runs,
        run_timeout_s,
    }
}
