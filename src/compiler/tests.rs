//! Pruebas del compilador con entradas **sintéticas** (el texto y el código de terceros no se versionan).

use std::collections::BTreeMap;

use serde_json::{Value, json};

use super::binding::bind;
use super::checks::{CandidateChecks, CheckResult, Outcome, Status};
use super::equivalence::{equivalent, half_unit};
use super::facts::{FileFacts, LiteralFact, LiteralKind};
use super::knowledge::gather;
use super::property::{
    GradientRef, Selector, SubgradientProperty, alternative_endpoints, evaluate, perturb,
};
use super::request::analyze;
use super::rng::SplitMix64;
use super::schema::{conform, example_from_task, output_files};
use super::select::{Selection, select};
use super::transform::{PRELUDE, transform_file};
use crate::program::{BindingStatus, ParamValue};

const TASK: &str = "Analyst brief. Increase the capacity of the line connecting bus 64 to bus 1501 by 20% and \
compare.\nThe data is in \"grid.json\".\n1. Balance at each bus\n2. Limits\nCreate `out.json` like:\n\n```json\n\
{\n  \"cost\": 1.0,\n  \"rows\": [\n    {\"id\": 1, \"v\": 2.5},\n    ...\n  ],\n  \"flag\": true\n}\n```\n\n\
- rows: the three largest (loading >= 99%)\n";

/// Hechos de un fragmento de código: cada `(texto, grupo, nombres, mult)` se busca en orden.
fn facts(code: &str, lits: &[(&str, i64, &[&str], bool)]) -> FileFacts {
    let mut from = 0;
    let literals = lits
        .iter()
        .map(|(text, group, names, mult)| {
            let start = from + code[from..].find(text).expect("literal en el código");
            from = start + text.len();
            LiteralFact {
                start,
                end: start + text.len(),
                text: (*text).to_owned(),
                kind: if text.contains('.') {
                    LiteralKind::Float
                } else {
                    LiteralKind::Int
                },
                group: *group,
                names: names.iter().map(|n| (*n).to_owned()).collect(),
                mult: *mult,
                negated: false,
                transformable: true,
            }
        })
        .collect();
    FileFacts {
        sha256: String::new(),
        parse_error: None,
        prelude_offset: 0,
        literals,
        groups: vec![],
    }
}

#[test]
fn request_slots_only_from_the_narrative() {
    let r = analyze(TASK);
    let names: Vec<_> = r
        .slots
        .iter()
        .map(|s| (s.name.as_str(), s.number_text.as_str(), s.percent))
        .collect();
    // Ni los marcadores de lista ni el 99 % del contrato de salida.
    assert_eq!(
        names,
        [
            ("bus_1", "64", false),
            ("bus_2", "1501", false),
            ("percent", "20", true)
        ]
    );
    assert!(
        r.template()
            .contains("bus {{bus_1}} to bus {{bus_2}} by {{percent}}%")
    );
    assert_eq!(r.slots[0].sentence, r.slots[2].sentence);
}

#[test]
fn outputs_and_example_from_the_request() {
    let r = analyze(TASK);
    assert_eq!(
        output_files(&r.narrative, &["grid.json".to_owned()]),
        ["out.json"]
    );
    let ex = example_from_task(TASK).expect("ejemplo legible pese a `...`");
    let ok = conform(
        &json!({"cost": 3, "rows": [{"id": 2, "v": 1.0}], "flag": false, "extra": 1}),
        &ex,
        "",
    );
    assert_eq!(ok, Vec::<String>::new());
    let missing = conform(
        &json!({"cost": 3, "rows": [{"id": 2}], "flag": "no"}),
        &ex,
        "",
    );
    assert_eq!(
        missing,
        ["/flag: tipo distinto del ejemplo", "/rows/0/v: falta"]
    );
}

#[test]
fn binding_needs_evidence_beyond_the_value() {
    let r = analyze(TASK);
    let code = "if f == 64 and t == 1501:\n    cap = cap * 1.20\n";
    let ff = facts(
        code,
        &[
            ("64", 3, &[], false),
            ("1501", 3, &[], false),
            ("1.20", 4, &["cap"], true),
        ],
    );
    let b = bind(&r, &[("a.py".to_owned(), ff.clone())]);
    assert!(b.parameterizable, "{:?}", b.reasons);
    let rules: Vec<_> = b
        .parameters
        .iter()
        .map(|p| p.occurrences[0].decision.rule.clone())
        .collect();
    assert_eq!(
        rules,
        [
            "bind.value_match+bind.cooccurrence",
            "bind.value_match+bind.cooccurrence",
            "bind.value_match+bind.percent_multiplier"
        ]
    );

    let (out, edits) = transform_file("a.py", code, &ff, &b.parameters)
        .expect("rangos válidos")
        .expect("cambia");
    assert_eq!(edits.len(), 3);
    assert!(out.starts_with(PRELUDE));
    assert!(out.ends_with(
        "if f == _skillc_value(\"bus_1\", 1, 1, 0, 1, \"int\") and t == _skillc_value(\"bus_2\", 1, 1, 0, 1, \"int\"):\n    \
         cap = cap * _skillc_value(\"percent\", 1, 100, 1, 1, \"float\")\n"
    ));

    // El mismo 64 suelto, sin evidencia: queda candidato y el programa no es parametrizable.
    let lone = facts("x = 64\n", &[("64", 1, &["x"], false)]);
    let b = bind(&r, &[("b.py".to_owned(), lone)]);
    assert!(!b.parameterizable);
    assert_eq!(
        b.parameters[0].occurrences[0].status,
        BindingStatus::Candidate
    );
    assert_eq!(
        b.parameters[0].occurrences[0].decision.rule,
        "bind.value_match_only"
    );
}

#[test]
fn binding_by_identifier_name() {
    let r = analyze(TASK);
    let ff = facts(
        "FROM_BUS = 64\nTO_BUS = 1501\nINCREASE = 0.2\n",
        &[
            ("64", 1, &["FROM_BUS"], false),
            ("1501", 2, &["TO_BUS"], false),
            ("0.2", 3, &["INCREASE"], false),
        ],
    );
    let b = bind(&r, &[("c.py".to_owned(), ff)]);
    assert!(b.parameterizable, "{:?}", b.reasons);
    assert!(
        b.parameters
            .iter()
            .all(|p| p.occurrences[0].decision.rule == "bind.value_match+bind.identifier")
    );
    assert_eq!(
        b.parameters[2].occurrences[0].literal,
        ParamValue::Number(crate::program::Rational::new(1, 5).unwrap())
    );
}

#[test]
fn equivalence_tolerates_rounding_and_order() {
    assert!((half_unit(35.25) - 0.005).abs() < 1e-12);
    let a = json!({"rows": [{"id": 2, "v": 1.234_567}, {"id": 1, "v": 3.0}], "n": 3});
    let b = json!({"rows": [{"id": 1.0, "v": 3}, {"id": 2, "v": 1.23}], "n": 3});
    assert!(equivalent(&a, &b));
    assert!(!equivalent(
        &a,
        &json!({"rows": [{"id": 1, "v": 3.0}, {"id": 2, "v": 1.25}], "n": 3})
    ));
    assert!(!equivalent(&json!({"n": 3}), &json!({"n": 4})));
}

#[test]
fn seeded_sample_is_reproducible() {
    let a = SplitMix64::new(7).sample(100, 10);
    assert_eq!(a, SplitMix64::new(7).sample(100, 10));
    assert_ne!(a, SplitMix64::new(8).sample(100, 10));
    assert!(a.windows(2).all(|w| w[0] < w[1]) && a.len() == 10);
    assert_eq!(SplitMix64::new(1).sample(3, 10), [0, 1, 2]);
}

fn linear_property() -> SubgradientProperty {
    SubgradientProperty {
        id: "p".to_owned(),
        data_file: "d.json".to_owned(),
        selector: Selector::Column {
            array: "bus".to_owned(),
            column: 2,
            rows: vec![0, 1],
        },
        magnitudes: vec![0.5],
        objectives: vec![(
            "/cost".to_owned(),
            GradientRef::Keyed {
                list: "/prices".to_owned(),
                key_field: "bus".to_owned(),
                value_field: "price".to_owned(),
                array: "bus".to_owned(),
                key_column: 0,
            },
        )],
        solver_rel_tol: 1e-6,
    }
}

#[test]
fn subgradient_property_detects_a_wrong_sign() {
    // Coste lineal: 10 $/MW en el nudo 7 y 20 $/MW en el nudo 9.
    let data = json!({"bus": [[7, 1, 5.0], [9, 1, 2.0]]});
    let cost = |d: &Value| {
        10.0 * d["bus"][0][2].as_f64().unwrap() + 20.0 * d["bus"][1][2].as_f64().unwrap()
    };
    let p = linear_property();
    let runs: Vec<_> = [0.5, -0.5]
        .into_iter()
        .map(|eps| {
            let (d, deltas) = perturb(&data, &p.selector, eps).unwrap();
            (eps, Some(json!({"cost": cost(&d)})), deltas)
        })
        .collect();
    let good = json!({"cost": cost(&data), "prices": [{"bus": 9, "price": 20.0}, {"bus": 7, "price": 10.0}]});
    assert!(evaluate(&p, &data, &good, &runs).pass);
    let flipped = json!({"cost": cost(&data), "prices": [{"bus": 9, "price": 20.0}, {"bus": 7, "price": -10.0}]});
    let ev = evaluate(&p, &data, &flipped, &runs);
    assert!(!ev.pass && ev.worst_ratio > 1.0, "{ev:?}");
}

#[test]
fn task_knowledge_requires_every_citation() {
    let skill = "price = marginal cost of serving one additional MW of load\n# Column 2 = Pd\n";
    let k = gather(
        "\"lmp_by_bus\"",
        &[("skills/x/SKILL.md".to_owned(), skill.to_owned())],
    );
    assert!(k.has(&["price_definition", "demand_column", "price_list_field"]));
    assert_eq!(k.citations[0].line, 1);
    assert!(!k.has(&["bus_id_column"]));
    assert_eq!(gather("", &[]).citations.len(), 0);
    let data = json!({"branch": [[1, 2], [2, 3], [3, 4], [3, 4]]});
    let k = gather("", &[("s".to_owned(), "int(br[0]) int(br[1])".to_owned())]);
    assert_eq!(alternative_endpoints(&k, &data, 2, 1), Some((2, 3)));
    assert_eq!(alternative_endpoints(&k, &data, 5, 6), None);
}

fn verified(unit: &str, seconds: f64) -> CandidateChecks {
    CandidateChecks {
        unit: unit.to_owned(),
        status: Status::Verified,
        checks: vec![CheckResult {
            id: "K3".to_owned(),
            outcome: Outcome::Pass,
            details: vec![],
        }],
        r1_seconds: Some(seconds),
    }
}

#[test]
fn selection_abstains_or_reports_ambiguity() {
    let mut reports = BTreeMap::new();
    let none = select(&[], &reports);
    assert!(matches!(none, Selection::Abstained { .. }));

    reports.insert("a".to_owned(), json!({"cost": 100.0}));
    reports.insert("b".to_owned(), json!({"cost": 122.5}));
    reports.insert("c".to_owned(), json!({"cost": 100.001}));
    let mut invalid = verified("d", 0.1);
    invalid.status = Status::Invalid;
    let s = select(
        &[
            verified("a", 5.0),
            verified("b", 1.0),
            verified("c", 3.0),
            invalid,
        ],
        &reports,
    );
    let Selection::Selected {
        unit,
        underdetermined,
        clusters,
        ..
    } = s
    else {
        panic!("debe elegir")
    };
    assert!(underdetermined);
    assert_eq!(clusters.len(), 2);
    assert_eq!(
        unit, "c",
        "grupo mayoritario {{a, c}}; dentro, el más rápido"
    );
}
