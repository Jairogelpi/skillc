//! Pruebas unitarias y de mutaciones para Context Compiler, Reuse Engine e integración con el optimizador (C3.01.2).

use std::collections::{BTreeMap, BTreeSet};

use crate::optimizer::{
    Decision, OptimizationProblem, RejectionReason, ReuseCostModel, ReuseSpec, UnitStrategy,
    optimize, optimize_exhaustive,
};
use crate::registry::{
    CapabilityRegistry, CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit,
    Executor, ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence,
    SampleEstimate, UnitId,
};

use super::contract::{
    SnapshotToken, ValidityContract, ValidityKeyInput, can_safely_reuse, canonical_validity_key,
};
use super::store::{CacheEntry, ChangeEvent, ExactCacheStore, LookupResult, MissReason};
use super::types::{
    ContextClass, ContextPlan, DependencyCompleteness, DependencyEvidence, DependencyKind,
    DependencyTarget, InformationDependency, Observability, RedundancyEvidence,
};

fn uid(s: &str) -> UnitId {
    UnitId::new(s).expect("UnitId válido")
}

fn eid(s: &str) -> ExecutorId {
    ExecutorId::new(s).expect("ExecutorId válido")
}

fn read_only_contract(req_q: Option<f64>) -> ExecutionContract {
    ExecutionContract {
        allowed_effects: BTreeSet::from([Effect::ReadTask]),
        required_enforcement: EffectEnforcement::Enforced,
        min_quality: req_q,
        min_coverage: Some(0.90),
    }
}

fn sample_unit(id: &str, completeness: DependencyCompleteness) -> ExecutionUnit {
    ExecutionUnit {
        id: uid(id),
        description: "unidad de consulta verificable".to_string(),
        depends_on: Vec::new(),
        contract: read_only_contract(None),
        info_completeness: completeness,
        info_dependencies: vec![
            InformationDependency {
                dep_id: "query.text".to_string(),
                kind: DependencyKind::PrimaryInput,
                target: DependencyTarget::WholeSource {
                    source: "query".to_string(),
                },
                observability: Observability::Digestable,
                class: ContextClass::Mandatory,
                evidence: DependencyEvidence::Declared,
            },
            InformationDependency {
                dep_id: "vendors.row".to_string(),
                kind: DependencyKind::ExternalState,
                target: DependencyTarget::RecordKey {
                    source: "vendors".to_string(),
                    key: "V-001".to_string(),
                },
                observability: Observability::Digestable,
                class: ContextClass::Mandatory,
                evidence: DependencyEvidence::Declared,
            },
        ],
    }
}

fn strict_validity_contract(key_deps: Vec<&str>) -> ValidityContract {
    ValidityContract {
        key_deps: key_deps.into_iter().map(str::to_string).collect(),
        requires_version_digest: true,
        requires_permission_digest: true,
        requires_config_digest: true,
        max_age_secs: Some(3600),
        enforcement: EffectEnforcement::Enforced,
    }
}

fn make_executor(
    id: &str,
    unit_id: &str,
    class: ExecutorClass,
    exec_usd: f64,
    q_succ: u64,
    q_trials: u64,
    plan: Option<ContextPlan>,
) -> Executor {
    Executor {
        id: eid(id),
        unit_id: uid(unit_id),
        class,
        description: id.to_string(),
        output_tags: BTreeSet::new(),
        required_upstream_tags: BTreeSet::new(),
        profile: ExecutorProfile {
            origin: ProfileOrigin::Measured,
            provenance: "c3_test".to_string(),
            version: "1.0.0".to_string(),
            validity_domain: "enterprise_search".to_string(),
            quality: ReliabilityEvidence::Empirical(
                SampleEstimate::new(q_succ, q_trials).expect("sample"),
            ),
            coverage: ReliabilityEvidence::Deterministic {
                guaranteed_min: 1.0,
                justification: "cobertura total".to_string(),
            },
            cost: CostModel {
                build_usd: 0.0,
                exec_usd,
                verify_usd: 0.001,
            },
            latency_p50_ms: 100,
            latency_p95_ms: 200,
            effects_potential: BTreeSet::from([Effect::ReadTask]),
            effect_enforcement: EffectEnforcement::Enforced,
        },
        context_plan: plan,
    }
}

#[test]
fn c2_legacy_empty_dependencies_cannot_enable_x0() {
    // Compatibilidad JSON C2: sin campos de dependencias, deserializa con Unknown y []
    let legacy_json = r#"{
        "id": "u_legacy",
        "description": "unidad heredada de C2",
        "depends_on": [],
        "contract": {
            "allowed_effects": ["READ_TASK"],
            "required_enforcement": "enforced",
            "min_quality": null,
            "min_coverage": null
        }
    }"#;
    let unit: ExecutionUnit = serde_json::from_str(legacy_json).expect("deserializa C2");
    assert_eq!(unit.info_completeness, DependencyCompleteness::Unknown);
    assert_eq!(unit.info_dependencies.len(), 0);

    let contract = strict_validity_contract(vec![]);
    let err = can_safely_reuse(&unit, &contract).expect_err("no debe permitir X0");
    assert!(
        err.iter()
            .any(|r| format!("{r:?}").contains("IncompleteDependencyProof"))
    );
}

#[test]
fn canonical_key_changes_across_all_seven_dimensions() {
    let base = ValidityKeyInput {
        unit_id: uid("u_search"),
        executor_id: eid("x3"),
        inputs: BTreeMap::from([("q".to_string(), "sha_q1".to_string())]),
        versions: BTreeMap::from([("prompt".to_string(), "v1".to_string())]),
        external_state: BTreeMap::from([("corpus".to_string(), "h1".to_string())]),
        permissions: BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]),
        config: BTreeMap::from([("top_k".to_string(), "5".to_string())]),
        dependencies: BTreeMap::from([("up".to_string(), "d1".to_string())]),
        domain_contract: BTreeMap::from([("dom".to_string(), "prod".to_string())]),
    };
    let k0 = canonical_validity_key(&base);
    assert_eq!(k0.len(), 64);
    assert_eq!(k0, canonical_validity_key(&base));

    let mut m1 = base.clone();
    m1.inputs.insert("q".to_string(), "sha_q2".to_string());
    assert_ne!(k0, canonical_validity_key(&m1));

    let mut m2 = base.clone();
    m2.versions.insert("prompt".to_string(), "v2".to_string());
    assert_ne!(k0, canonical_validity_key(&m2));

    let mut m3 = base.clone();
    m3.external_state
        .insert("corpus".to_string(), "h2".to_string());
    assert_ne!(k0, canonical_validity_key(&m3));

    let mut m4 = base.clone();
    m4.permissions
        .insert("scope".to_string(), "tenant_b".to_string());
    assert_ne!(k0, canonical_validity_key(&m4));

    let mut m5 = base.clone();
    m5.config.insert("top_k".to_string(), "10".to_string());
    assert_ne!(k0, canonical_validity_key(&m5));

    let mut m6 = base.clone();
    m6.dependencies.insert("up".to_string(), "d2".to_string());
    assert_ne!(k0, canonical_validity_key(&m6));

    let mut m7 = base;
    m7.domain_contract
        .insert("dom".to_string(), "staging".to_string());
    assert_ne!(k0, canonical_validity_key(&m7));
}

#[test]
fn negative_lookup_and_existence_set_invalidate_when_missing_record_appears() {
    let mut store = ExactCacheStore::new();
    let state_v1 = BTreeMap::from([("vendors_ver".to_string(), "v1".to_string())]);
    let snap = SnapshotToken {
        captured_at_epoch_secs: 100,
        state_digests: state_v1.clone(),
    };

    assert!(store.insert(CacheEntry {
        key: "k_v001".to_string(),
        unit_id: uid("u_vendor"),
        payload: "authorized:V-001".to_string(),
        snapshot: snap.clone(),
        created_at_epoch_secs: 100,
        max_age_secs: None,
        tracked_targets: vec![DependencyTarget::RecordKey {
            source: "vendors".to_string(),
            key: "V-001".to_string(),
        }],
    }));

    assert!(store.insert(CacheEntry {
        key: "k_v003_missing".to_string(),
        unit_id: uid("u_vendor"),
        payload: "not_found:V-003".to_string(),
        snapshot: snap.clone(),
        created_at_epoch_secs: 100,
        max_age_secs: None,
        tracked_targets: vec![DependencyTarget::NegativeLookup {
            source: "vendors".to_string(),
            key: "V-003".to_string(),
        }],
    }));

    assert!(store.insert(CacheEntry {
        key: "k_set".to_string(),
        unit_id: uid("u_vendor"),
        payload: "count:2".to_string(),
        snapshot: snap,
        created_at_epoch_secs: 100,
        max_age_secs: None,
        tracked_targets: vec![DependencyTarget::ExistenceSet {
            source: "vendors".to_string(),
            predicate: "all_authorized".to_string(),
        }],
    }));

    // V-003 pasa a existir en la tabla de proveedores
    let invalidated = store.apply_change(&ChangeEvent::RecordInserted {
        source: "vendors".to_string(),
        key: "V-003".to_string(),
    });
    assert_eq!(invalidated, 2);

    // k_v003_missing y k_set quedan invalidados; k_v001 se conserva
    assert!(matches!(
        store.lookup_and_verify("k_v003_missing", &state_v1, 105),
        LookupResult::Miss(MissReason::NotFound)
    ));
    assert!(matches!(
        store.lookup_and_verify("k_set", &state_v1, 105),
        LookupResult::Miss(MissReason::NotFound)
    ));
    assert!(matches!(
        store.lookup_and_verify("k_v001", &state_v1, 105),
        LookupResult::Hit { .. }
    ));
}

#[test]
fn store_mutations_and_toctou_reverify_are_fail_closed() {
    let mut store = ExactCacheStore::new();
    let state_t0 = BTreeMap::from([("doc:A".to_string(), "sha_a1".to_string())]);
    let snap_t0 = SnapshotToken {
        captured_at_epoch_secs: 1000,
        state_digests: state_t0.clone(),
    };

    // Opaque se rechaza al insertar
    assert!(!store.insert(CacheEntry {
        key: "k_opaque".to_string(),
        unit_id: uid("u1"),
        payload: "x".to_string(),
        snapshot: snap_t0.clone(),
        created_at_epoch_secs: 1000,
        max_age_secs: None,
        tracked_targets: vec![DependencyTarget::Opaque],
    }));

    assert!(store.insert(CacheEntry {
        key: "k_doc".to_string(),
        unit_id: uid("u1"),
        payload: "result_a1".to_string(),
        snapshot: snap_t0,
        created_at_epoch_secs: 1000,
        max_age_secs: Some(60),
        tracked_targets: vec![DependencyTarget::ExactField {
            source: "docs".to_string(),
            key: "A".to_string(),
            field: "body".to_string(),
        }],
    }));

    // Time of Check: acierto válido
    let hit = store.lookup_and_verify("k_doc", &state_t0, 1010);
    let snapshot = match hit {
        LookupResult::Hit { snapshot, .. } => snapshot,
        LookupResult::Miss(r) => panic!("se esperaba hit, recibido {r:?}"),
    };

    // Entre Time of Check y Time of Use cambia doc:A -> TOCTOU debe abstenerse
    let state_t1 = BTreeMap::from([("doc:A".to_string(), "sha_a2".to_string())]);
    assert_eq!(
        store.reverify_before_commit(&snapshot, &state_t1),
        Err(MissReason::StateDigestMismatch {
            dep_id: "doc:A".to_string()
        })
    );
    assert_eq!(store.metrics().toctou_abstentions, 1);

    // Expiración por TTL (1061 - 1000 = 61 > 60) -> Miss(Expired)
    assert!(matches!(
        store.lookup_and_verify("k_doc", &state_t0, 1061),
        LookupResult::Miss(MissReason::Expired)
    ));
}

fn make_profitable_reuse() -> ReuseSpec {
    ReuseSpec {
        id: "cache_profitable".to_string(),
        unit_id: uid("u_q"),
        backing_executor: eid("x3_llm"),
        validity: strict_validity_contract(vec!["query.text", "vendors.row"]),
        hit_rate: SampleEstimate::new(80, 100).expect("hit_rate"),
        hit_quality: ReliabilityEvidence::Empirical(SampleEstimate::new(98, 100).expect("hq")),
        hit_coverage: ReliabilityEvidence::Deterministic {
            guaranteed_min: 1.0,
            justification: "hit".to_string(),
        },
        miss_quality: ReliabilityEvidence::Empirical(SampleEstimate::new(98, 100).expect("mq")),
        miss_coverage: ReliabilityEvidence::Deterministic {
            guaranteed_min: 1.0,
            justification: "miss".to_string(),
        },
        stale_risk: ReliabilityEvidence::Deterministic {
            guaranteed_min: 0.0,
            justification: "enforced".to_string(),
        },
        reuse_cost: ReuseCostModel {
            build_usd: 0.01,
            retrieve_usd: 0.0001,
            validate_usd: 0.0001,
            write_usd: 0.0002,
            hit_verify_usd: 0.0,
            storage_usd_per_run: 0.00005,
            maintenance_usd_per_run: 0.00005,
        },
        hit_latency_p95_ms: 5,
    }
}

#[test]
fn optimizer_selects_cache_when_profitable_and_disables_when_unprofitable() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(sample_unit("u_q", DependencyCompleteness::VerifiedComplete))
        .expect("unit");

    let x3 = make_executor(
        "x3_llm",
        "u_q",
        ExecutorClass::X3SmallLlm,
        0.010,
        98,
        100,
        None,
    );
    reg.register_executor(x3).expect("x3");

    let profitable_reuse = make_profitable_reuse();

    let prob_profitable = OptimizationProblem {
        units: vec![uid("u_q")],
        horizon: 1000,
        min_quality: 0.90,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: Some("enterprise_search".to_string()),
        cascades: Vec::new(),
        reuse_specs: vec![profitable_reuse.clone()],
        interactions: Vec::new(),
    };

    let out_bnb = optimize(&reg, &prob_profitable).expect("bnb");
    let out_exh = optimize_exhaustive(&reg, &prob_profitable).expect("exh");
    match (&out_bnb.decision, &out_exh.decision) {
        (Decision::Selected(pb), Decision::Selected(pe)) => {
            assert_eq!(pb.strategy, pe.strategy);
            assert!((pb.cost.total_usd - pe.cost.total_usd).abs() < 1e-12);
        }
        _ => panic!("ambos deben seleccionar el mismo plan óptimo"),
    }

    match out_bnb.decision {
        Decision::Selected(plan) => {
            assert!(matches!(
                plan.strategy.get(&uid("u_q")),
                Some(UnitStrategy::Cached { cache_id, .. }) if cache_id == "cache_profitable"
            ));
            // Comprobación independiente del coste en el peor extremo del intervalo de Wilson de hit_rate
            let h_low = profitable_reuse.hit_rate.wilson_lower(1.96);
            let h_high = profitable_reuse.hit_rate.wilson_upper(1.96);
            let per_run =
                |h: f64| 0.0001 + 0.0001 + 0.00005 + 0.00005 + (1.0 - h) * (0.010 + 0.0002 + 0.001);
            let expected_total = 0.01 + 1000.0 * per_run(h_low).max(per_run(h_high));
            assert!((plan.cost.total_usd - expected_total).abs() < 1e-12);
        }
        Decision::Abstain(rep) => panic!("se esperaba Selected, abstención: {rep:?}"),
    }

    // Escenario no rentable: hit_rate bajo (10/100) y costes de validación/almacenamiento altos
    let mut unprofitable = profitable_reuse;
    unprofitable.id = "cache_unprofitable".to_string();
    unprofitable.hit_rate = SampleEstimate::new(10, 100).expect("hit_rate");
    unprofitable.reuse_cost.validate_usd = 0.008;
    unprofitable.reuse_cost.storage_usd_per_run = 0.005;

    let prob_unprofitable = OptimizationProblem {
        reuse_specs: vec![unprofitable],
        ..prob_profitable
    };
    let out_no_cache = optimize(&reg, &prob_unprofitable).expect("bnb");
    match out_no_cache.decision {
        Decision::Selected(plan) => {
            assert_eq!(
                plan.strategy.get(&uid("u_q")),
                Some(&UnitStrategy::Single {
                    executor_id: eid("x3_llm")
                })
            );
        }
        Decision::Abstain(rep) => panic!("debía desactivar caché y elegir x3_llm: {rep:?}"),
    }
}

fn make_bad_miss_reuse(unit_id: &str, backing_id: &str) -> ReuseSpec {
    ReuseSpec {
        id: "cache_bad_miss".to_string(),
        unit_id: uid(unit_id),
        backing_executor: eid(backing_id),
        validity: strict_validity_contract(vec!["query.text", "vendors.row"]),
        hit_rate: SampleEstimate::new(50, 100).expect("h"),
        hit_quality: ReliabilityEvidence::Empirical(SampleEstimate::new(99, 100).expect("hq")),
        hit_coverage: ReliabilityEvidence::Deterministic {
            guaranteed_min: 1.0,
            justification: "hit".to_string(),
        },
        miss_quality: ReliabilityEvidence::Empirical(SampleEstimate::new(50, 100).expect("mq")),
        miss_coverage: ReliabilityEvidence::Deterministic {
            guaranteed_min: 1.0,
            justification: "miss".to_string(),
        },
        stale_risk: ReliabilityEvidence::Deterministic {
            guaranteed_min: 0.0,
            justification: "enforced".to_string(),
        },
        reuse_cost: ReuseCostModel {
            build_usd: 0.0,
            retrieve_usd: 0.0,
            validate_usd: 0.0,
            write_usd: 0.0,
            hit_verify_usd: 0.0,
            storage_usd_per_run: 0.0,
            maintenance_usd_per_run: 0.0,
        },
        hit_latency_p95_ms: 5,
    }
}

#[test]
fn conditional_hit_miss_quality_and_context_plan_evidence_are_enforced() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(sample_unit(
        "u_ctx",
        DependencyCompleteness::VerifiedComplete,
    ))
    .expect("unit");

    // Plan Assumed: debe ser rechazado
    let exec_assumed = make_executor(
        "x3_assumed",
        "u_ctx",
        ExecutorClass::X3SmallLlm,
        0.001,
        99,
        100,
        Some(ContextPlan {
            id: "plan_assumed".to_string(),
            version: "1".to_string(),
            included_deps: vec!["query.text".to_string()],
            derived_deps: Vec::new(),
            excluded_deps: vec!["vendors.row".to_string()],
            redundancy_evidence: RedundancyEvidence::Assumed,
            select_cost_usd: 0.0001,
            select_latency_p95_ms: 5,
        }),
    );
    // Plan estructural válido: más barato que full context
    let exec_proven = make_executor(
        "x3_proven",
        "u_ctx",
        ExecutorClass::X3SmallLlm,
        0.003,
        98,
        100,
        Some(ContextPlan {
            id: "plan_proven".to_string(),
            version: "1".to_string(),
            included_deps: vec!["query.text".to_string()],
            derived_deps: Vec::new(),
            excluded_deps: vec!["vendors.row".to_string()],
            redundancy_evidence: RedundancyEvidence::StructurallyProven {
                justification: "schema_projection".to_string(),
            },
            select_cost_usd: 0.0005,
            select_latency_p95_ms: 10,
        }),
    );
    reg.register_executor(exec_assumed).expect("assumed");
    reg.register_executor(exec_proven).expect("proven");

    let prob = OptimizationProblem {
        units: vec![uid("u_ctx")],
        horizon: 100,
        min_quality: 0.90,
        min_coverage: 0.90,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: Some("enterprise_search".to_string()),
        cascades: Vec::new(),
        reuse_specs: vec![make_bad_miss_reuse("u_ctx", "x3_proven")],
        interactions: Vec::new(),
    };

    let out = optimize(&reg, &prob).expect("optimize");
    assert!(out.rejected_candidates.iter().any(|rc| {
        rc.candidate_label == "single:x3_assumed"
            && rc
                .reasons
                .iter()
                .any(|r| matches!(r, RejectionReason::UnprovenContextExclusion { .. }))
    }));
    assert!(out.rejected_candidates.iter().any(|rc| {
        rc.candidate_label.starts_with("cached:cache_bad_miss")
            && rc
                .reasons
                .iter()
                .any(|r| matches!(r, RejectionReason::QualityBelowMinimum { .. }))
    }));
    match out.decision {
        Decision::Selected(plan) => {
            assert_eq!(
                plan.strategy.get(&uid("u_ctx")),
                Some(&UnitStrategy::Single {
                    executor_id: eid("x3_proven")
                })
            );
        }
        Decision::Abstain(rep) => panic!("debía elegir x3_proven: {rep:?}"),
    }
}

#[test]
fn all_remaining_invalidation_mutations_preserve_zero_stale_hits() {
    let mut store = ExactCacheStore::new();
    let state = BTreeMap::from([("s".to_string(), "1".to_string())]);
    let snap = SnapshotToken {
        captured_at_epoch_secs: 500,
        state_digests: state.clone(),
    };

    let insert = |store: &mut ExactCacheStore, key: &str, unit: &str, target: DependencyTarget| {
        assert!(store.insert(CacheEntry {
            key: key.to_string(),
            unit_id: uid(unit),
            payload: format!("val:{key}"),
            snapshot: snap.clone(),
            created_at_epoch_secs: 500,
            max_age_secs: None,
            tracked_targets: vec![target],
        }));
    };

    insert(
        &mut store,
        "k_field_iban",
        "u_a",
        DependencyTarget::ExactField {
            source: "vendors".to_string(),
            key: "V-1".to_string(),
            field: "iban".to_string(),
        },
    );
    insert(
        &mut store,
        "k_field_name",
        "u_a",
        DependencyTarget::ExactField {
            source: "vendors".to_string(),
            key: "V-1".to_string(),
            field: "name".to_string(),
        },
    );
    insert(
        &mut store,
        "k_other_unit",
        "u_b",
        DependencyTarget::RecordKey {
            source: "orders".to_string(),
            key: "O-9".to_string(),
        },
    );

    // 1. Cambio selectivo de campo: invalida k_field_iban, conserva k_field_name y k_other_unit
    assert_eq!(
        store.apply_change(&ChangeEvent::RecordUpdated {
            source: "vendors".to_string(),
            key: "V-1".to_string(),
            field: Some("iban".to_string()),
        }),
        1
    );
    assert!(matches!(
        store.lookup_and_verify("k_field_iban", &state, 501),
        LookupResult::Miss(MissReason::NotFound)
    ));
    assert!(matches!(
        store.lookup_and_verify("k_field_name", &state, 501),
        LookupResult::Hit { .. }
    ));

    // 2. Cambio estructural de fuente: invalida lo que queda de vendors, conserva orders
    assert_eq!(
        store.apply_change(&ChangeEvent::SourceStructureChanged {
            source: "vendors".to_string(),
        }),
        1
    );
    assert!(matches!(
        store.lookup_and_verify("k_other_unit", &state, 501),
        LookupResult::Hit { .. }
    ));

    // 3. Cambio de versión y cambio de política/configuración
    insert(
        &mut store,
        "k_u_a_ver",
        "u_a",
        DependencyTarget::RecordKey {
            source: "orders".to_string(),
            key: "O-1".to_string(),
        },
    );
    assert_eq!(
        store.apply_change(&ChangeEvent::VersionChanged {
            unit_id: uid("u_a")
        }),
        1
    );
    assert_eq!(
        store.apply_change(&ChangeEvent::PolicyOrConfigChanged { unit_id: None }),
        1
    );
    assert!(store.is_empty());
}
