//! Pruebas de la IR de programa. El ejemplo es deliberadamente **neutro** (no es de ningún dominio): la IR no
//! debe depender de la tarea E1.C1.

use super::*;
use crate::syntax::{Language, ProvenanceLevel, SourceSpan};
use crate::trace::EffectKind;

fn r(num: i64, den: i64) -> Rational {
    Rational::new(num, den).unwrap()
}

fn decision(rule: &str) -> Decision {
    Decision {
        rule: rule.into(),
        kind: RuleKind::Generic,
    }
}

fn occurrence(
    text: &str,
    start: u32,
    literal: ParamValue,
    transform: Transform,
    status: BindingStatus,
) -> Occurrence {
    let evidence = if status == BindingStatus::Bound {
        vec![
            Evidence::IdentifierName {
                identifier: "SOURCE_ID".into(),
            },
            Evidence::RequestMention {
                excerpt: "item 64".into(),
            },
        ]
    } else {
        vec![]
    };
    Occurrence {
        artifact: ArtifactId("main.py".into()),
        span: SourceSpan::new(start, start + u32::try_from(text.len()).unwrap()),
        text: text.into(),
        literal,
        transform,
        status,
        evidence,
        decision: decision("bind.identifier_and_request_mention"),
    }
}

/// Programa de dos pasos: `prepare.py` deja un estado en `/tmp/`, `main.py` lo lee y escribe `report.json`.
#[expect(
    clippy::too_many_lines,
    reason = "un programa completo de ejemplo, literal"
)]
pub(crate) fn example() -> SkillProgram {
    let artifact = |id: &str| Artifact {
        id: ArtifactId(id.into()),
        language: Language::Python,
        sha256: Sha256("a".repeat(64)),
        origins: vec![ArtifactOrigin {
            unit: "trial-0001".into(),
            file: id.into(),
            provenance: ProvenanceLevel::Recorded,
        }],
    };
    let step =
        |id: &str, run: &str, deps: &[&str], reads: &[&str], writes: &[&str]| ExecutionStep {
            id: StepId(id.into()),
            run: ArtifactId(run.into()),
            imports: vec![],
            depends_on: deps.iter().map(|d| StepId((*d).into())).collect(),
            reads: reads.iter().map(|x| (*x).into()).collect(),
            writes: writes.iter().map(|x| (*x).into()).collect(),
            operations: vec![Operation {
                name: format!("{id}_op"),
                category: OperationCategory::Compute,
                effect: EffectKind::NoExternalEffect,
            }],
        };
    SkillProgram {
        ir_version: IR_VERSION,
        skill_id: "example-skill".into(),
        parameters: vec![
            Parameter {
                name: ParameterName("source_id".into()),
                ty: ParamType::Integer {
                    min: Some(0),
                    max: None,
                },
                observed: ParamValue::Integer(64),
                exposure: Exposure::Request {
                    slot: "source_id".into(),
                },
                occurrences: vec![occurrence(
                    "64",
                    100,
                    ParamValue::Integer(64),
                    Transform::Identity,
                    BindingStatus::Bound,
                )],
            },
            Parameter {
                name: ParameterName("increase_pct".into()),
                ty: ParamType::Number {
                    min: Some(Rational::integer(0)),
                    max: None,
                },
                observed: ParamValue::Integer(20),
                exposure: Exposure::Request {
                    slot: "increase_pct".into(),
                },
                // `1 + p/100` escrito como `1.2`.
                occurrences: vec![occurrence(
                    "1.2",
                    200,
                    ParamValue::Number(r(6, 5)),
                    Transform::Affine {
                        scale: r(1, 100),
                        offset: Rational::integer(1),
                    },
                    BindingStatus::Bound,
                )],
            },
            Parameter {
                name: ParameterName("top_k".into()),
                ty: ParamType::Integer {
                    min: Some(1),
                    max: None,
                },
                observed: ParamValue::Integer(3),
                exposure: Exposure::Fixed {
                    reason: "sin garantías para parametrizarlo".into(),
                },
                occurrences: vec![
                    // `TOP = 3`: probablemente el top-k, pero queda como literal.
                    occurrence(
                        "3",
                        300,
                        ParamValue::Integer(3),
                        Transform::Identity,
                        BindingStatus::Candidate,
                    ),
                    // `REF_INDEX = 3`: el mismo número con otro significado.
                    occurrence(
                        "3",
                        400,
                        ParamValue::Integer(3),
                        Transform::Identity,
                        BindingStatus::Rejected,
                    ),
                ],
            },
        ],
        artifacts: vec![artifact("main.py"), artifact("prepare.py")],
        steps: vec![
            step(
                "prepare",
                "prepare.py",
                &[],
                &["input.json"],
                &["/tmp/state.bin"],
            ),
            step(
                "main",
                "main.py",
                &["prepare"],
                &["input.json", "/tmp/state.bin"],
                &["report.json"],
            ),
        ],
        contract: Contract {
            inputs: vec![FileSpec {
                path: "input.json".into(),
                format: FileFormat::Json,
            }],
            outputs: vec![FileSpec {
                path: "report.json".into(),
                format: FileFormat::Json,
            }],
            preconditions: vec![Condition {
                id: "source_exists".into(),
                statement: "el elemento pedido existe en la entrada".into(),
                enforcement: Enforcement::RuntimeCheck {
                    step: StepId("main".into()),
                },
            }],
            postconditions: vec![Condition {
                id: "report_schema".into(),
                statement: "el informe sigue el esquema pedido".into(),
                enforcement: Enforcement::Assumed,
            }],
            allowed_reads: vec![],
            allowed_writes: vec!["report.json".into()],
            scratch_dir: Some("/tmp/".into()),
            network: NetworkAccess::None,
            rejection_exit_code: 2,
        },
        environment: Environment {
            base_image: "ubuntu:24.04".into(),
            interpreter: Interpreter {
                language: Language::Python,
                version: "3.12.3".into(),
            },
            packages: vec![Package {
                name: "numpy".into(),
                version: "2.5.5".into(),
            }],
            workdir: "/root".into(),
        },
    }
}

fn errors_of(p: &SkillProgram) -> Vec<ValidationError> {
    p.validate().expect_err("debería fallar")
}

/// El `&mut` devuelto sale de `p`, no de `name`: con dos referencias de entrada hay que decirlo (lifetime `'a`).
fn param<'a>(p: &'a mut SkillProgram, name: &str) -> &'a mut Parameter {
    p.parameters.iter_mut().find(|x| x.name.0 == name).unwrap()
}

// --- Racionales -------------------------------------------------------------------------------------------------

#[test]
fn rationals_are_normalized_and_exact() {
    assert_eq!(Rational::parse_decimal("1.2"), Rational::new(6, 5));
    assert_eq!(Rational::parse_decimal("-0.05"), Rational::new(-1, 20));
    assert_eq!(Rational::parse_decimal("20"), Some(Rational::integer(20)));
    assert_eq!(Rational::new(3, -6), Some(r(-1, 2)));
    assert_eq!(Rational::new(1, 0), None);
    for bad in ["", ".5", "1e3", "1.2.3", "--1", "abc"] {
        assert_eq!(Rational::parse_decimal(bad), None, "{bad}");
    }
    assert_eq!(r(1, 3).numeric_cmp(r(1, 2)), std::cmp::Ordering::Less);
    assert_eq!(r(6, 5).to_string(), "6/5");
}

#[test]
fn affine_transform_reproduces_the_literal_exactly() {
    let t = Transform::Affine {
        scale: r(1, 100),
        offset: Rational::integer(1),
    };
    // 1 + 20/100 = 1.2 exactamente (en coma flotante, 1 + 0.2 no es exactamente el literal 1.2).
    assert_eq!(
        t.apply(&ParamValue::Integer(20)),
        Some(ParamValue::Number(r(6, 5)))
    );
    assert_eq!(t.apply(&ParamValue::Text("20".into())), None);
    assert!(ParamValue::Integer(5).same_value(&ParamValue::Number(Rational::integer(5))));
}

// --- Serialización -------------------------------------------------------------------------------------------

#[test]
fn valid_example_validates_and_round_trips() {
    let p = example();
    assert_eq!(p.validate(), Ok(()));
    let json = serde_json::to_string_pretty(&p).unwrap();
    let back: SkillProgram = serde_json::from_str(&json).unwrap();
    assert_eq!(back, p);
    assert_eq!(back.validate(), Ok(()));
}

#[test]
fn json_shape_is_tagged_and_snake_case() {
    let v = serde_json::to_value(example()).unwrap();
    assert_eq!(v["parameters"][2]["exposure"]["kind"], "fixed");
    assert_eq!(
        v["parameters"][1]["occurrences"][0]["literal"]["type"],
        "number"
    );
    assert_eq!(
        v["parameters"][1]["occurrences"][0]["literal"]["value"]["den"],
        5
    );
    assert_eq!(
        v["parameters"][0]["occurrences"][0]["evidence"][0]["kind"],
        "identifier_name"
    );
    assert_eq!(v["artifacts"][0]["id"], "main.py"); // newtype transparente
    assert_eq!(
        v["steps"][0]["operations"][0]["effect"],
        "no_external_effect"
    );
    assert_eq!(v["contract"]["network"], "none");
}

#[test]
fn unknown_fields_are_rejected() {
    let mut v = serde_json::to_value(example()).unwrap();
    v["contract"]["network_hosts"] = serde_json::json!(["example.org"]);
    assert!(serde_json::from_value::<SkillProgram>(v).is_err());
}

#[test]
fn deserialized_rationals_must_be_normalized() {
    let mut v = serde_json::to_value(example()).unwrap();
    v["parameters"][1]["occurrences"][0]["literal"]["value"] =
        serde_json::json!({"num": 12, "den": 10});
    let p: SkillProgram = serde_json::from_value(v).unwrap();
    assert!(
        errors_of(&p)
            .iter()
            .any(|e| matches!(e, ValidationError::NotNormalized { .. }))
    );
}

// --- Parámetros y vinculación ------------------------------------------------------------------------------

#[test]
fn bound_occurrence_needs_evidence() {
    let mut p = example();
    param(&mut p, "source_id").occurrences[0].evidence.clear();
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::BoundWithoutEvidence { occurrence: 0, .. }]
    ));
}

#[test]
fn bound_literal_must_match_the_transformed_value() {
    let mut p = example();
    let occ = &mut param(&mut p, "increase_pct").occurrences[0];
    occ.literal = ParamValue::Number(r(13, 10));
    occ.text = "1.3".into();
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::LiteralMismatch { .. }]
    ));
}

#[test]
fn candidates_keep_their_literal_without_evidence() {
    // Una candidata no se sustituye: no exige evidencia ni coherencia con el valor observado.
    let mut p = example();
    param(&mut p, "top_k").occurrences[0].literal = ParamValue::Integer(99);
    assert_eq!(p.validate(), Ok(()));
}

#[test]
fn fixed_parameters_cannot_be_bound() {
    let mut p = example();
    let top = param(&mut p, "top_k");
    top.occurrences[0].status = BindingStatus::Bound;
    top.occurrences[0].evidence.push(Evidence::CrossTrace {
        agreeing: 18,
        total: 18,
    });
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::BoundButFixed { .. }]
    ));
}

#[test]
fn manual_decisions_must_be_recorded() {
    let mut p = example();
    let occ = &mut param(&mut p, "source_id").occurrences[0];
    occ.decision.kind = RuleKind::Manual;
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::ManualWithoutNote { .. }]
    ));
    let occ = &mut param(&mut p, "source_id").occurrences[0];
    occ.evidence.push(Evidence::Manual {
        note: "revisado por el investigador".into(),
    });
    assert_eq!(p.validate(), Ok(()));
}

#[test]
fn observed_value_must_fit_the_type() {
    let mut p = example();
    param(&mut p, "source_id").observed = ParamValue::Integer(-1);
    let errs = errors_of(&p);
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::ObservedNotAdmitted { .. }))
    );
    // Además, 64 ya no es la transformación de -1.
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::LiteralMismatch { .. }))
    );
}

#[test]
fn overlapping_bound_occurrences_are_ambiguous() {
    let mut p = example();
    param(&mut p, "increase_pct").occurrences[0].span = SourceSpan::new(101, 104);
    assert!(
        errors_of(&p)
            .iter()
            .any(|e| matches!(e, ValidationError::OverlappingBindings { .. }))
    );
}

#[test]
fn span_length_must_match_the_text() {
    let mut p = example();
    param(&mut p, "source_id").occurrences[0].span = SourceSpan::new(100, 105);
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::InvalidSpan { .. }]
    ));
}

// --- Identificadores y referencias ----------------------------------------------------------------------------

#[test]
fn duplicates_and_unknown_references_are_all_reported() {
    let mut p = example();
    p.parameters.push(p.parameters[0].clone());
    p.artifacts.push(p.artifacts[0].clone());
    p.steps[1].imports.push(ArtifactId("helpers.py".into()));
    let errs = errors_of(&p);
    let dup = |k: &str| {
        errs.iter()
            .any(|e| matches!(e, ValidationError::Duplicate { kind, .. } if *kind == k))
    };
    assert!(dup("parámetro") && dup("artefacto"));
    assert!(errs.iter().any(
        |e| matches!(e, ValidationError::UnknownArtifact { artifact, .. }
        if artifact.0 == "helpers.py")
    ));
}

#[test]
fn artifacts_need_digest_origin_and_safe_path() {
    let mut p = example();
    p.artifacts[0].sha256 = Sha256("ABC".into());
    p.artifacts[1].origins.clear();
    p.artifacts.push(Artifact {
        id: ArtifactId("../escape.py".into()),
        ..p.artifacts[0].clone()
    });
    let errs = errors_of(&p);
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::MalformedDigest { .. }))
    );
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::MissingOrigin { .. }))
    );
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::InvalidPath { .. }))
    );
}

#[test]
fn wrong_ir_version_is_rejected() {
    let mut p = example();
    p.ir_version = 99;
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::UnsupportedVersion { found: 99 }]
    ));
}

// --- Pasos y orden -----------------------------------------------------------------------------------------

#[test]
fn execution_order_respects_dependencies_deterministically() {
    let mut p = example();
    p.steps.reverse(); // el orden de declaración no importa
    let order: Vec<&str> = p
        .execution_order()
        .unwrap()
        .iter()
        .map(|s| s.id.0.as_str())
        .collect();
    assert_eq!(order, ["prepare", "main"]);
}

#[test]
fn cycles_and_unknown_dependencies_are_detected() {
    let mut p = example();
    p.steps[0].depends_on.push(StepId("main".into()));
    assert!(
        matches!(p.execution_order(), Err(ValidationError::Cycle { steps }) if steps.len() == 2)
    );
    let mut p = example();
    p.steps[1].depends_on.push(StepId("ghost".into()));
    assert!(matches!(
        p.execution_order(),
        Err(ValidationError::UnknownStep { .. })
    ));
}

#[test]
fn reading_another_step_output_requires_depending_on_it() {
    let mut p = example();
    p.steps[1].depends_on.clear();
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::MissingDependency { .. }]
    ));
}

// --- Contrato y efectos ----------------------------------------------------------------------------------------

#[test]
fn writes_and_reads_must_stay_inside_the_contract() {
    let mut p = example();
    p.steps[0].writes.push("results.pkl".into()); // intermedio en el directorio de trabajo
    p.steps[0].reads.push("secrets.txt".into());
    let errs = errors_of(&p);
    assert!(errs.iter().any(
        |e| matches!(e, ValidationError::UnauthorizedWrite { path, .. } if path == "results.pkl")
    ));
    assert!(errs.iter().any(
        |e| matches!(e, ValidationError::UnauthorizedRead { path, .. } if path == "secrets.txt")
    ));
}

#[test]
fn outputs_must_be_allowed_and_written_and_rejection_nonzero() {
    let mut p = example();
    p.contract.outputs.push(FileSpec {
        path: "summary.txt".into(),
        format: FileFormat::Text,
    });
    p.contract.rejection_exit_code = 0;
    let errs = errors_of(&p);
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::OutputNotAllowed { .. }))
    );
    assert!(
        errs.iter()
            .any(|e| matches!(e, ValidationError::OutputNeverWritten { .. }))
    );
    assert!(errs.contains(&ValidationError::ZeroRejectionCode));
}

#[test]
fn runtime_checks_must_name_an_existing_step() {
    let mut p = example();
    p.contract.preconditions[0].enforcement = Enforcement::RuntimeCheck {
        step: StepId("ghost".into()),
    };
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::UnknownStep { .. }]
    ));
}

#[test]
fn packages_are_unique_ignoring_case_and_separators() {
    let mut p = example();
    p.environment.packages.push(Package {
        name: "NumPy".into(),
        version: "1.26.4".into(),
    });
    assert!(matches!(
        errors_of(&p)[..],
        [ValidationError::Duplicate {
            kind: "paquete",
            ..
        }]
    ));
}

#[test]
fn validation_errors_are_std_errors_with_messages() {
    let err: Box<dyn std::error::Error> = Box::new(ValidationError::ZeroRejectionCode);
    assert!(err.to_string().contains("distinto de 0"));
}
