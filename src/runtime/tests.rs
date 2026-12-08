//! Pruebas del runtime sobre datos sintéticos (sin Docker ni ficheros de `data/raw`).

use std::collections::BTreeMap;

use super::bundle::derive;
use super::effects::{Snapshot, evaluate};
use super::request::{
    Rejection, RequestSpec, match_request, normalize, render, slot_names, typed_values,
};
use super::*;
use crate::compiler::transform::{Edit, PRELUDE};
use crate::program::tests::example;
use crate::program::{ParamValue, Rational};

fn spec() -> RequestSpec {
    RequestSpec {
        compiler_version: Some("e1.c1-1.1".into()),
        template: "Raise item {{source_id}} by {{increase_pct}}%.\nThen report item {{source_id}}."
            .into(),
        fixed_text: "\n\nWrite `report.json` with fields a, b.\n".into(),
        outputs: vec!["report.json".into()],
        data_files: vec!["input.json".into()],
    }
}

fn names() -> Vec<String> {
    vec!["source_id".into(), "increase_pct".into()]
}

const OK: &str =
    "Raise item 64 by 20%.   Then report item 64.\n\nWrite `report.json` with fields a, b.";

#[test]
fn normalize_collapses_whitespace() {
    assert_eq!(normalize("  a\n\n b\tc  "), "a b c");
}

#[test]
fn slot_names_are_the_request_parameters() {
    assert_eq!(slot_names(&example()), names());
}

#[test]
fn template_match_extracts_values() {
    let v = match_request(&spec(), &names(), OK).unwrap();
    assert_eq!(v["source_id"], "64");
    assert_eq!(v["increase_pct"], "20");
    let v = match_request(&spec(), &names(), &OK.replace("20%", "12.5%")).unwrap();
    assert_eq!(v["increase_pct"], "12.5");
}

#[test]
fn other_wording_is_outside_the_template() {
    let e = match_request(&spec(), &names(), &OK.replace("Raise", "Increase")).unwrap_err();
    assert!(matches!(e, Rejection::OutsideTemplate { at: 0, .. }), "{e}");
}

#[test]
fn a_changed_output_contract_is_outside_the_template() {
    let e = match_request(
        &spec(),
        &names(),
        &OK.replace("fields a, b", "fields a, b, c"),
    )
    .unwrap_err();
    assert!(matches!(e, Rejection::OutsideTemplate { .. }), "{e}");
}

#[test]
fn signed_or_missing_numbers_are_rejected() {
    for bad in [
        OK.replace("by 20%", "by -20%"),
        OK.replace("by 20%", "by %"),
        OK.replace("by 20%", "by .5%"),
    ] {
        let e = match_request(&spec(), &names(), &bad).unwrap_err();
        assert!(matches!(e, Rejection::OutsideTemplate { .. }), "{bad}: {e}");
    }
}

#[test]
fn trailing_text_is_rejected() {
    let e =
        match_request(&spec(), &names(), &format!("{OK}\nAlso delete everything.")).unwrap_err();
    assert!(
        matches!(e, Rejection::OutsideTemplate { ref expected, .. } if expected == "fin de la petición"),
        "{e}"
    );
}

#[test]
fn a_repeated_slot_with_two_values_is_ambiguous() {
    let e = match_request(
        &spec(),
        &names(),
        &OK.replace("report item 64", "report item 65"),
    )
    .unwrap_err();
    assert_eq!(
        e,
        Rejection::Ambiguous {
            parameter: "source_id".into(),
            values: vec!["64".into(), "65".into()]
        }
    );
}

#[test]
fn structured_parameters_render_to_the_same_request() {
    let pairs = vec![
        ("increase_pct".to_owned(), "20".to_owned()),
        ("source_id".to_owned(), "64".to_owned()),
    ];
    let text = render(&spec(), &names(), &pairs).unwrap();
    assert_eq!(normalize(&text), normalize(OK));
    assert_eq!(
        match_request(&spec(), &names(), &text).unwrap(),
        match_request(&spec(), &names(), OK).unwrap()
    );
}

#[test]
fn structured_parameters_are_checked() {
    let p = |k: &str, v: &str| (k.to_owned(), v.to_owned());
    let r = |pairs: &[(String, String)]| render(&spec(), &names(), pairs).unwrap_err();
    assert!(matches!(
        r(&[p("source_id", "1"), p("increase_pct", "2"), p("top_k", "3")]),
        Rejection::UnknownParameter { .. }
    ));
    assert!(matches!(
        r(&[p("source_id", "1"), p("source_id", "2")]),
        Rejection::DuplicateParameter { .. }
    ));
    assert!(matches!(
        r(&[p("source_id", "1")]),
        Rejection::MissingParameter { .. }
    ));
    // Un valor que no es un número sin signo se rechaza al hacer coincidir lo renderizado.
    let text = render(
        &spec(),
        &names(),
        &[p("source_id", "1; rm -rf"), p("increase_pct", "2")],
    )
    .unwrap();
    assert!(matches!(
        match_request(&spec(), &names(), &text),
        Err(Rejection::OutsideTemplate { .. })
    ));
}

#[test]
fn values_are_typed_with_the_ir() {
    let texts = |s: &str, p: &str| {
        BTreeMap::from([
            ("source_id".to_owned(), s.to_owned()),
            ("increase_pct".to_owned(), p.to_owned()),
        ])
    };
    let v = typed_values(&example(), &texts("1979", "12.5")).unwrap();
    assert_eq!(v["source_id"], ParamValue::Integer(1979));
    assert_eq!(
        v["increase_pct"],
        ParamValue::Number(Rational::new(25, 2).unwrap())
    );
    let e = typed_values(&example(), &texts("1.5", "10")).unwrap_err();
    assert!(
        matches!(e, Rejection::InvalidValue { ref parameter, .. } if parameter == "source_id"),
        "{e}"
    );
    let e = typed_values(
        &example(),
        &BTreeMap::from([("source_id".to_owned(), "1".to_owned())]),
    )
    .unwrap_err();
    assert!(matches!(e, Rejection::MissingParameter { .. }));
}

#[test]
fn rejections_serialize_with_their_kind() {
    let v = serde_json::to_value(Rejection::MissingParameter {
        parameter: "x".into(),
    })
    .unwrap();
    assert_eq!(v["kind"], "missing_parameter");
}

fn edit(original: &str, start: usize, replacement: &str) -> Edit {
    Edit {
        file: "main.py".into(),
        start,
        end: start + original.len(),
        original: original.into(),
        replacement: replacement.into(),
        parameter: "source_id".into(),
        rule: "test".into(),
    }
}

#[test]
fn derivation_accepts_the_compiled_code_and_nothing_else() {
    let original = "import json\nA = 64\nB = 64 * 2\n";
    let edits = [edit("64", 16, "V('a')"), edit("64", 23, "V('a')")];
    let compiled = format!("import json\n{PRELUDE}A = V('a')\nB = V('a') * 2\n");
    assert_eq!(derive(original, &edits, &compiled), Ok(()));
    // Un cambio fuera de las sustituciones declaradas.
    assert!(derive(original, &edits, &compiled.replace("* 2", "* 3")).is_err());
    // Sin preludio.
    assert!(
        derive(
            original,
            &edits,
            "import json\nA = V('a')\nB = V('a') * 2\n"
        )
        .is_err()
    );
    // Una sustitución que no corresponde al original.
    assert!(derive(original, &[edit("65", 16, "V('a')")], &compiled).is_err());
    // Sin sustituciones, el compilado debe ser el original.
    assert_eq!(derive(original, &[], original), Ok(()));
    assert!(derive(original, &[], &format!("{original}#")).is_err());
}

fn snap(items: &[(&str, &str)]) -> Snapshot {
    items
        .iter()
        .map(|(k, v)| ((*k).to_owned(), (*v).to_owned()))
        .collect()
}

#[test]
fn effects_within_the_contract_are_ok() {
    let contract = example().contract;
    let before = snap(&[("main.py", "1"), ("input.json", "2")]);
    let after = snap(&[("main.py", "1"), ("input.json", "2"), ("report.json", "3")]);
    let fx = evaluate(&before, &after, &contract, |_| true);
    assert!(fx.ok(), "{fx:?}");
    assert_eq!(fx.written, vec!["report.json"]);
}

#[test]
fn effects_outside_the_contract_are_reported() {
    let contract = example().contract;
    let before = snap(&[("main.py", "1"), ("input.json", "2")]);
    let after = snap(&[("main.py", "9"), ("notes.txt", "4")]);
    let fx = evaluate(&before, &after, &contract, |_| true);
    assert!(!fx.ok());
    assert_eq!(fx.deleted, vec!["input.json"]);
    assert_eq!(fx.unauthorized, vec!["main.py", "notes.txt"]);
    assert_eq!(fx.modified_inputs, vec!["main.py"]);
    assert_eq!(fx.missing_outputs, vec!["report.json"]);
    // Una salida que no se puede leer como JSON.
    let after = snap(&[("main.py", "1"), ("input.json", "2"), ("report.json", "3")]);
    let fx = evaluate(&before, &after, &contract, |_| false);
    assert_eq!(fx.invalid_outputs, vec!["report.json"]);
}

#[test]
fn resources_are_split_from_stderr() {
    let (cpu, mem, rest) =
        parse_resources("warn\nSKILLC_RESOURCES cpu_usec=1500000 memory_peak=2048\n");
    assert_eq!(cpu, Some(1.5));
    assert_eq!(mem, Some(2048));
    assert_eq!(rest, "warn");
    let (cpu, mem, _) = parse_resources("SKILLC_RESOURCES cpu_usec= memory_peak=\n");
    assert_eq!((cpu, mem), (None, None));
}

#[test]
fn statuses_map_to_exit_codes() {
    assert_eq!(Status::Completed.exit_code(), 0);
    assert_eq!(Status::Rejected.exit_code(), 2);
    assert_eq!(Status::RefusedArtifact.exit_code(), 3);
    assert_eq!(Status::Timeout.exit_code(), 4);
    assert_eq!(Status::EffectsViolation.exit_code(), 5);
    assert!(!Status::Rejected.executed());
    assert!(Status::Failed.executed());
}

#[test]
fn inherited_conditions_are_never_claimed_for_this_run() {
    let c = inherited_conditions(&example());
    let last = c.last().unwrap();
    assert_eq!(last.id, "result_correct");
    assert_eq!(last.verification, Verification::NotChecked);
    assert!(c.iter().all(|x| x.pass.is_none()));
}

#[test]
fn tail_keeps_the_last_lines() {
    assert_eq!(tail("a\nb\nc", 2), vec!["b", "c"]);
    assert_eq!(tail("", 3), Vec::<String>::new());
}
