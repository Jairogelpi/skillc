//! Pruebas unitarias y adversariales para Context Compiler, Reuse Engine y optimizador (C3.01–C3.02).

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
    NetworkReusePolicy, SnapshotToken, ValidityContract, ValidityKeyInput, can_safely_reuse,
    canonical_validity_key,
};
use super::store::{
    ChangeEvent, ExactCacheStore, InsertRejection, LookupResult, MissReason,
    RuntimeVerifierRegistry, VerifiedInsertRequest,
};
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
        network_policy: NetworkReusePolicy::Forbidden,
        enforcement: EffectEnforcement::Enforced,
    }
}

fn make_key_input(unit_id: &str, exec_id: &str, tag: &str) -> ValidityKeyInput {
    ValidityKeyInput {
        unit_id: uid(unit_id),
        executor_id: eid(exec_id),
        inputs: BTreeMap::from([("q".to_string(), format!("sha_{tag}"))]),
        versions: BTreeMap::from([("prompt".to_string(), "v1".to_string())]),
        external_state: BTreeMap::from([("corpus".to_string(), "h1".to_string())]),
        permissions: BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]),
        config: BTreeMap::from([("top_k".to_string(), "5".to_string())]),
        dependencies: BTreeMap::from([("up".to_string(), "d1".to_string())]),
        domain_contract: BTreeMap::from([("dom".to_string(), "prod".to_string())]),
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
    let base = make_key_input("u_search", "x3", "1");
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

fn non_empty_verifier(payload: &str) -> Result<(), String> {
    if payload.trim().is_empty() {
        return Err("payload vacío".to_string());
    }
    Ok(())
}

fn test_verifier_registry() -> RuntimeVerifierRegistry {
    let mut reg = RuntimeVerifierRegistry::new();
    reg.register("test_verifier", non_empty_verifier)
        .expect("reg");
    reg
}

#[test]
fn insert_verified_rejects_empty_snapshot_unverified_result_and_wrong_permissions() {
    let mut store = ExactCacheStore::new();
    store.authorize_verifier("test_verifier");
    let vreg = test_verifier_registry();
    let unit = sample_unit("u_v", DependencyCompleteness::VerifiedComplete);
    let contract = strict_validity_contract(vec!["query.text", "vendors.row"]);
    let key_input = make_key_input("u_v", "x3", "a");
    let auth_perms = BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]);
    let full_snap = SnapshotToken {
        captured_at_epoch_secs: 100,
        state_digests: BTreeMap::from([
            ("query.text".to_string(), "sq".to_string()),
            ("vendors.row".to_string(), "sv".to_string()),
        ]),
    };

    let receipt = vreg.verify("test_verifier", "p").expect("receipt");

    // 0. Verificador no autorizado por el almacén -> rechazado
    let mut rogue_vreg = RuntimeVerifierRegistry::new();
    rogue_vreg
        .register("rogue_verifier", non_empty_verifier)
        .expect("rogue");
    let rogue_receipt = rogue_vreg.verify("rogue_verifier", "p").expect("r");
    let err0 = store.insert_verified(VerifiedInsertRequest {
        unit: &unit,
        contract: &contract,
        key_input: &key_input,
        authorized_permissions: &auth_perms,
        verification_receipt: rogue_receipt,
        payload: "p".to_string(),
        source_mode: crate::manifest::ExecutionMode::Real,
        snapshot: full_snap.clone(),
        created_at_epoch_secs: 100,
        tracked_targets: Vec::new(),
    });
    assert_eq!(
        err0,
        Err(InsertRejection::UnauthorizedVerifier(
            "rogue_verifier".to_string()
        ))
    );

    // 1. Testigo emitido para otro payload ("other") -> rechazado (UnverifiedResult)
    let err1 = store.insert_verified(VerifiedInsertRequest {
        unit: &unit,
        contract: &contract,
        key_input: &key_input,
        authorized_permissions: &auth_perms,
        verification_receipt: vreg.verify("test_verifier", "other").expect("other"),
        payload: "p".to_string(),
        source_mode: crate::manifest::ExecutionMode::Real,
        snapshot: full_snap.clone(),
        created_at_epoch_secs: 100,
        tracked_targets: Vec::new(),
    });
    assert_eq!(err1, Err(InsertRejection::UnverifiedResult));

    // 2. Instantánea vacía -> rechazado (IncompleteSnapshot)
    let err2 = store.insert_verified(VerifiedInsertRequest {
        unit: &unit,
        contract: &contract,
        key_input: &key_input,
        authorized_permissions: &auth_perms,
        verification_receipt: receipt.clone(),
        payload: "p".to_string(),
        source_mode: crate::manifest::ExecutionMode::Real,
        snapshot: SnapshotToken {
            captured_at_epoch_secs: 100,
            state_digests: BTreeMap::new(),
        },
        created_at_epoch_secs: 100,
        tracked_targets: Vec::new(),
    });
    assert!(matches!(
        err2,
        Err(InsertRejection::IncompleteSnapshot { .. })
    ));

    // 3. Permisos distintos del ámbito autorizado -> rechazado
    let wrong_perms = BTreeMap::from([("scope".to_string(), "tenant_b".to_string())]);
    let err3 = store.insert_verified(VerifiedInsertRequest {
        unit: &unit,
        contract: &contract,
        key_input: &key_input,
        authorized_permissions: &wrong_perms,
        verification_receipt: receipt,
        payload: "p".to_string(),
        source_mode: crate::manifest::ExecutionMode::Real,
        snapshot: full_snap,
        created_at_epoch_secs: 100,
        tracked_targets: Vec::new(),
    });
    assert_eq!(err3, Err(InsertRejection::PermissionScopeMismatch));
    assert!(store.is_empty());
}

#[test]
fn negative_lookup_and_existence_set_invalidate_when_missing_record_appears() {
    let mut store = ExactCacheStore::new();
    store.authorize_verifier("test_verifier");
    let vreg = test_verifier_registry();
    let unit = sample_unit("u_vendor", DependencyCompleteness::VerifiedComplete);
    let contract = strict_validity_contract(vec!["query.text", "vendors.row"]);
    let auth_perms = BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]);
    let state_v1 = BTreeMap::from([
        ("query.text".to_string(), "sq".to_string()),
        ("vendors.row".to_string(), "v1".to_string()),
    ]);
    let snap = SnapshotToken {
        captured_at_epoch_secs: 100,
        state_digests: state_v1.clone(),
    };

    let k_v001 = store
        .insert_verified(VerifiedInsertRequest {
            unit: &unit,
            contract: &contract,
            key_input: &make_key_input("u_vendor", "x1", "v001"),
            authorized_permissions: &auth_perms,
            verification_receipt: vreg.verify("test_verifier", "authorized:V-001").expect("v"),
            payload: "authorized:V-001".to_string(),
            source_mode: crate::manifest::ExecutionMode::Real,
            snapshot: snap.clone(),
            created_at_epoch_secs: 100,
            tracked_targets: vec![DependencyTarget::RecordKey {
                source: "vendors".to_string(),
                key: "V-001".to_string(),
            }],
        })
        .expect("insert v001");

    let k_v003_missing = store
        .insert_verified(VerifiedInsertRequest {
            unit: &unit,
            contract: &contract,
            key_input: &make_key_input("u_vendor", "x1", "v003"),
            authorized_permissions: &auth_perms,
            verification_receipt: vreg.verify("test_verifier", "not_found:V-003").expect("v"),
            payload: "not_found:V-003".to_string(),
            source_mode: crate::manifest::ExecutionMode::Real,
            snapshot: snap.clone(),
            created_at_epoch_secs: 100,
            tracked_targets: vec![DependencyTarget::NegativeLookup {
                source: "vendors".to_string(),
                key: "V-003".to_string(),
            }],
        })
        .expect("insert v003");

    let k_set = store
        .insert_verified(VerifiedInsertRequest {
            unit: &unit,
            contract: &contract,
            key_input: &make_key_input("u_vendor", "x1", "set"),
            authorized_permissions: &auth_perms,
            verification_receipt: vreg.verify("test_verifier", "count:2").expect("v"),
            payload: "count:2".to_string(),
            source_mode: crate::manifest::ExecutionMode::Real,
            snapshot: snap,
            created_at_epoch_secs: 100,
            tracked_targets: vec![DependencyTarget::ExistenceSet {
                source: "vendors".to_string(),
                predicate: "all_authorized".to_string(),
            }],
        })
        .expect("insert set");

    let invalidated = store.apply_change(&ChangeEvent::RecordInserted {
        source: "vendors".to_string(),
        key: "V-003".to_string(),
    });
    assert_eq!(invalidated, 2);
    assert!(matches!(
        store.lookup_and_verify(&k_v003_missing, &state_v1, 105),
        LookupResult::Miss(MissReason::NotFound)
    ));
    assert!(matches!(
        store.lookup_and_verify(&k_set, &state_v1, 105),
        LookupResult::Miss(MissReason::NotFound)
    ));
    assert!(matches!(
        store.lookup_and_verify(&k_v001, &state_v1, 105),
        LookupResult::Hit { .. }
    ));
}

#[test]
fn clock_skew_toctou_and_transitive_dag_invalidation_are_fail_closed() {
    let mut store = ExactCacheStore::new();
    store.authorize_verifier("test_verifier");
    let vreg = test_verifier_registry();
    let mut unit_a = sample_unit("u_a", DependencyCompleteness::VerifiedComplete);
    unit_a.info_dependencies.truncate(1);
    let mut unit_b = sample_unit("u_b", DependencyCompleteness::VerifiedComplete);
    unit_b.depends_on = vec![uid("u_a")];
    unit_b.info_dependencies.truncate(1);
    let mut unit_c = sample_unit("u_c", DependencyCompleteness::VerifiedComplete);
    unit_c.depends_on = vec![uid("u_b")];
    unit_c.info_dependencies.truncate(1);

    let mut contract = strict_validity_contract(vec!["query.text"]);
    contract.max_age_secs = Some(60);
    let auth_perms = BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]);
    let state_t0 = BTreeMap::from([("query.text".to_string(), "sq1".to_string())]);
    let snap_t0 = SnapshotToken {
        captured_at_epoch_secs: 1000,
        state_digests: state_t0.clone(),
    };

    let insert_u = |s: &mut ExactCacheStore, u: &ExecutionUnit, tag: &str| {
        let payload = format!("res:{tag}");
        let receipt = vreg.verify("test_verifier", &payload).expect("v");
        s.insert_verified(VerifiedInsertRequest {
            unit: u,
            contract: &contract,
            key_input: &make_key_input(u.id.as_str(), "x1", tag),
            authorized_permissions: &auth_perms,
            verification_receipt: receipt,
            payload,
            source_mode: crate::manifest::ExecutionMode::Real,
            snapshot: snap_t0.clone(),
            created_at_epoch_secs: 1000,
            tracked_targets: vec![DependencyTarget::RecordKey {
                source: "docs".to_string(),
                key: tag.to_string(),
            }],
        })
        .expect("insert")
    };

    let k_a = insert_u(&mut store, &unit_a, "a");
    let _k_b = insert_u(&mut store, &unit_b, "b");
    let _k_c = insert_u(&mut store, &unit_c, "c");

    // 1. Propagación transitiva: cambiar versión de A invalida A, B y C (3 entradas)
    assert_eq!(
        store.apply_change(&ChangeEvent::VersionChanged {
            unit_id: uid("u_a")
        }),
        3
    );
    assert!(store.is_empty());

    // 2. Reloj retrocede (now = 999 < created_at = 1000) -> ClockSkew e invalidación
    let k_clock = insert_u(&mut store, &unit_a, "clk");
    assert!(matches!(
        store.lookup_and_verify(&k_clock, &state_t0, 999),
        LookupResult::Miss(MissReason::ClockSkew)
    ));
    assert!(store.is_empty());

    // 3. TOCTOU: hit válido en t=1010, cambia estado antes de commit
    let k_toctou = insert_u(&mut store, &unit_a, "tct");
    let snap = match store.lookup_and_verify(&k_toctou, &state_t0, 1010) {
        LookupResult::Hit { snapshot, .. } => snapshot,
        LookupResult::Miss(r) => panic!("esperaba Hit, got {r:?}"),
    };
    let state_t1 = BTreeMap::from([("query.text".to_string(), "sq2".to_string())]);
    assert_eq!(
        store.reverify_before_commit(&snap, &state_t1),
        Err(MissReason::StateDigestMismatch {
            dep_id: "query.text".to_string()
        })
    );
    assert_eq!(store.metrics().toctou_abstentions, 1);
    assert!(matches!(
        store.lookup_and_verify(&k_a, &state_t0, 1010),
        LookupResult::Miss(MissReason::NotFound)
    ));
}

#[test]
fn network_inference_is_cacheable_only_when_explicitly_authorized_and_non_mutating() {
    let mut net_unit = sample_unit("u_net", DependencyCompleteness::VerifiedComplete);
    net_unit.contract.allowed_effects = BTreeSet::from([Effect::ReadTask, Effect::Network]);

    let mut c_disallowed = strict_validity_contract(vec!["query.text", "vendors.row"]);
    c_disallowed.network_policy = NetworkReusePolicy::Forbidden;
    assert!(can_safely_reuse(&net_unit, &c_disallowed).is_err());

    let mut c_allowed = c_disallowed;
    c_allowed.network_policy = NetworkReusePolicy::PureSnapshotInference;
    assert!(can_safely_reuse(&net_unit, &c_allowed).is_ok());

    // Si además tiene WriteOutput, sigue prohibido incluso con allows_network_inference = true
    net_unit
        .contract
        .allowed_effects
        .insert(Effect::WriteOutput);
    assert!(can_safely_reuse(&net_unit, &c_allowed).is_err());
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
    reg.register_executor(make_executor(
        "x3_llm",
        "u_q",
        ExecutorClass::X3SmallLlm,
        0.010,
        98,
        100,
        None,
    ))
    .expect("x3");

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
            let h_low = profitable_reuse.hit_rate.wilson_lower(1.96);
            let h_high = profitable_reuse.hit_rate.wilson_upper(1.96);
            let per_run =
                |h: f64| 0.0001 + 0.0001 + 0.00005 + 0.00005 + (1.0 - h) * (0.010 + 0.0002 + 0.001);
            let expected_total = 0.01 + 1000.0 * per_run(h_low).max(per_run(h_high));
            assert!((pb.cost.total_usd - expected_total).abs() < 1e-12);
        }
        _ => panic!("ambos deben seleccionar caché rentable"),
    }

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
    let Decision::Selected(plan) = out_no_cache.decision else {
        panic!("debía desactivar caché y elegir x3_llm");
    };
    assert_eq!(
        plan.strategy.get(&uid("u_q")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x3_llm")
        })
    );
}

fn make_plan(id: &str, included: Vec<&str>, excluded: Vec<&str>) -> ContextPlan {
    ContextPlan {
        id: id.to_string(),
        version: "1".to_string(),
        included_deps: included.into_iter().map(str::to_string).collect(),
        derived_deps: Vec::new(),
        derivation_sources: BTreeMap::new(),
        excluded_deps: excluded.into_iter().map(str::to_string).collect(),
        redundancy_evidence: RedundancyEvidence::StructurallyProven {
            justification: "test".to_string(),
        },
        select_cost_usd: 0.0002,
        select_latency_p95_ms: 5,
    }
}

#[test]
fn stale_risk_empirical_and_mandatory_context_exclusion_are_never_bypassed() {
    let mut reg = CapabilityRegistry::new();
    let mut unit = sample_unit("u_adv", DependencyCompleteness::VerifiedComplete);
    unit.info_dependencies.push(InformationDependency {
        dep_id: "noise.footer".to_string(),
        kind: DependencyKind::PrimaryInput,
        target: DependencyTarget::WholeSource {
            source: "footer".to_string(),
        },
        observability: Observability::Digestable,
        class: ContextClass::Redundant,
        evidence: DependencyEvidence::StaticAnalyzed,
    });
    reg.register_unit(unit).expect("unit");

    let bad_plan = make_plan("plan_bad", vec!["query.text"], vec!["vendors.row"]);
    let ok_plan = make_plan(
        "plan_ok",
        vec!["query.text", "vendors.row"],
        vec!["noise.footer"],
    );
    reg.register_executor(make_executor(
        "x3_drops_mandatory",
        "u_adv",
        ExecutorClass::X3SmallLlm,
        0.001,
        99,
        100,
        Some(bad_plan),
    ))
    .expect("bad");
    reg.register_executor(make_executor(
        "x3_valid",
        "u_adv",
        ExecutorClass::X3SmallLlm,
        0.003,
        98,
        100,
        Some(ok_plan),
    ))
    .expect("valid");

    let mut leaky_reuse = make_profitable_reuse();
    leaky_reuse.id = "cache_empirical_stale".to_string();
    leaky_reuse.unit_id = uid("u_adv");
    leaky_reuse.backing_executor = eid("x3_valid");
    leaky_reuse.stale_risk =
        ReliabilityEvidence::Empirical(SampleEstimate::new(10, 100).expect("stale"));

    let prob = OptimizationProblem {
        units: vec![uid("u_adv")],
        horizon: 100,
        min_quality: 0.90,
        min_coverage: 0.90,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: Some("enterprise_search".to_string()),
        cascades: Vec::new(),
        reuse_specs: vec![leaky_reuse],
        interactions: Vec::new(),
    };

    let out = optimize(&reg, &prob).expect("opt");
    assert!(out.rejected_candidates.iter().any(|rc| {
        rc.candidate_label == "single:x3_drops_mandatory"
            && rc
                .reasons
                .iter()
                .any(|r| matches!(r, RejectionReason::UnprovenContextExclusion { .. }))
    }));
    assert!(out.rejected_candidates.iter().any(|rc| {
        rc.candidate_label
            .starts_with("cached:cache_empirical_stale")
            && rc
                .reasons
                .iter()
                .any(|r| matches!(r, RejectionReason::QualityBelowMinimum { .. }))
    }));
    let Decision::Selected(plan) = out.decision else {
        panic!("debía elegir x3_valid");
    };
    assert_eq!(
        plan.strategy.get(&uid("u_adv")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x3_valid")
        })
    );
}
