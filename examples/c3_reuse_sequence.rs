//! C3.04 — Ejecución real de `ExactCacheStore` + `RuntimeVerifierRegistry` + `StrategyOptimizer`
//! sobre la secuencia controlada de 40 peticiones (8 escenarios, 0 USD).

use std::collections::{BTreeMap, BTreeSet};

use skillc::optimizer::{Decision, OptimizationProblem, ReuseCostModel, ReuseSpec, optimize};
use skillc::registry::{
    CapabilityRegistry, CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit,
    Executor, ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence,
    SampleEstimate, UnitId,
};
use skillc::reuse::{
    ChangeEvent, ContextClass, DependencyCompleteness, DependencyEvidence, DependencyKind,
    DependencyTarget, ExactCacheStore, InformationDependency, LookupResult, NetworkReusePolicy,
    Observability, RuntimeVerifierRegistry, SnapshotToken, ValidityContract, ValidityKeyInput,
    VerifiedInsertRequest, canonical_validity_key,
};

fn json_items_verifier(payload: &str) -> Result<(), String> {
    if payload.trim().is_empty() || !payload.starts_with('[') {
        return Err("formato contractual inválido".to_string());
    }
    Ok(())
}

#[allow(clippy::too_many_lines, clippy::cast_precision_loss)]
fn main() {
    let uid_search = UnitId::new("u_search").expect("uid");
    let eid_x3 = ExecutorId::new("x3_haiku_compiled").expect("eid");

    let unit = ExecutionUnit {
        id: uid_search.clone(),
        description: "Extracción semántica sobre artefactos empresariales".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
            required_enforcement: EffectEnforcement::Enforced,
            min_quality: None,
            min_coverage: Some(0.90),
        },
        info_completeness: DependencyCompleteness::VerifiedComplete,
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
                dep_id: "product.doc".to_string(),
                kind: DependencyKind::ExternalState,
                target: DependencyTarget::RecordKey {
                    source: "products".to_string(),
                    key: "CoachForce".to_string(),
                },
                observability: Observability::Digestable,
                class: ContextClass::Mandatory,
                evidence: DependencyEvidence::Declared,
            },
        ],
    };

    let contract = ValidityContract {
        key_deps: vec!["query.text".to_string(), "product.doc".to_string()],
        requires_version_digest: true,
        requires_permission_digest: true,
        requires_config_digest: true,
        max_age_secs: Some(3600),
        network_policy: NetworkReusePolicy::PureSnapshotInference,
        enforcement: EffectEnforcement::Enforced,
    };

    let mut vreg = RuntimeVerifierRegistry::new();
    vreg.register("c3_runtime_json", json_items_verifier)
        .expect("register");

    let mut store = ExactCacheStore::new();
    store.authorize_verifier("c3_runtime_json");

    let perms_a = BTreeMap::from([("scope".to_string(), "tenant_a".to_string())]);
    let perms_b = BTreeMap::from([("scope".to_string(), "tenant_b".to_string())]);

    let mut state = BTreeMap::from([
        ("query.text".to_string(), "sha_q1".to_string()),
        ("product.doc".to_string(), "sha_cf_v1".to_string()),
    ]);

    let make_input =
        |q_sha: &str, p_sha: &str, ver: &str, perms: &BTreeMap<String, String>| ValidityKeyInput {
            unit_id: uid_search.clone(),
            executor_id: eid_x3.clone(),
            inputs: BTreeMap::from([("query.text".to_string(), q_sha.to_string())]),
            versions: BTreeMap::from([("prompt".to_string(), ver.to_string())]),
            external_state: BTreeMap::from([("product.doc".to_string(), p_sha.to_string())]),
            permissions: perms.clone(),
            config: BTreeMap::from([("mode".to_string(), "compiled".to_string())]),
            dependencies: BTreeMap::new(),
            domain_contract: BTreeMap::from([("dom".to_string(), "holdout".to_string())]),
        };

    let mut valid_hits = 0_u64;
    let mut false_hits = 0_u64;
    let mut necessary_misses = 0_u64;
    let mut unnecessary_misses = 0_u64;
    let mut permission_leaks = 0_u64;

    let mut hit_correct = 0_u64;
    let mut miss_correct = 0_u64;
    let mut now_t = 1000_u64;

    // 1..15: 5 consultas base (miss) + 10 repeticiones sin cambios (hits válidos)
    for i in 0..15_u64 {
        let q_idx = i % 5;
        let q_sha = format!("sha_q{q_idx}");
        state.insert("query.text".to_string(), q_sha.clone());
        let ki = make_input(&q_sha, "sha_cf_v1", "v1", &perms_a);
        let key = canonical_validity_key(&ki);
        match store.lookup_and_verify(&key, &state, now_t + i) {
            LookupResult::Hit { snapshot, .. } => {
                if store.reverify_before_commit(&snapshot, &state).is_ok() {
                    valid_hits += 1;
                    hit_correct += 1;
                }
            }
            LookupResult::Miss(_) => {
                necessary_misses += 1;
                miss_correct += 1;
                let payload = format!("[\"eid_ok_{q_idx}\"]");
                let receipt = vreg.verify("c3_runtime_json", &payload).expect("verify");
                store
                    .insert_verified(VerifiedInsertRequest {
                        unit: &unit,
                        contract: &contract,
                        key_input: &ki,
                        authorized_permissions: &perms_a,
                        verification_receipt: receipt,
                        payload,
                        source_mode: skillc::manifest::ExecutionMode::Simulated,
                        snapshot: SnapshotToken {
                            captured_at_epoch_secs: now_t + i,
                            state_digests: state.clone(),
                        },
                        created_at_epoch_secs: now_t + i,
                        tracked_targets: vec![
                            DependencyTarget::RecordKey {
                                source: "products".to_string(),
                                key: "CoachForce".to_string(),
                            },
                            DependencyTarget::NegativeLookup {
                                source: "vendors".to_string(),
                                key: "V-NEW".to_string(),
                            },
                        ],
                    })
                    .expect("insert");
            }
        }
    }

    // 16..25: Cambio en otro producto irrelevante ("ActionGenie") -> debe conservar 10/10 hits válidos
    let inv_irr = store.apply_change(&ChangeEvent::RecordUpdated {
        source: "products".to_string(),
        key: "ActionGenie".to_string(),
        field: None,
    });
    assert_eq!(inv_irr, 0);
    for i in 0..10_u64 {
        let q_sha = format!("sha_q{}", i % 5);
        state.insert("query.text".to_string(), q_sha.clone());
        let ki = make_input(&q_sha, "sha_cf_v1", "v1", &perms_a);
        let key = canonical_validity_key(&ki);
        match store.lookup_and_verify(&key, &state, now_t + 20 + i) {
            LookupResult::Hit { .. } => {
                valid_hits += 1;
                hit_correct += 1;
            }
            LookupResult::Miss(_) => unnecessary_misses += 1,
        }
    }

    // 26..30: Cambio relevante en CoachForce -> invalida 5 entradas -> 5 misses necesarios
    let inv_rel = store.apply_change(&ChangeEvent::RecordUpdated {
        source: "products".to_string(),
        key: "CoachForce".to_string(),
        field: None,
    });
    assert_eq!(inv_rel, 5);
    state.insert("product.doc".to_string(), "sha_cf_v2".to_string());
    for i in 0..5_u64 {
        let q_sha = format!("sha_q{i}");
        state.insert("query.text".to_string(), q_sha.clone());
        let ki = make_input(&q_sha, "sha_cf_v2", "v1", &perms_a);
        let key = canonical_validity_key(&ki);
        match store.lookup_and_verify(&key, &state, now_t + 40 + i) {
            LookupResult::Hit { .. } => false_hits += 1,
            LookupResult::Miss(_) => {
                necessary_misses += 1;
                miss_correct += 1;
                let payload = format!("[\"eid_v2_{i}\"]");
                let receipt = vreg.verify("c3_runtime_json", &payload).expect("verify");
                store
                    .insert_verified(VerifiedInsertRequest {
                        unit: &unit,
                        contract: &contract,
                        key_input: &ki,
                        authorized_permissions: &perms_a,
                        verification_receipt: receipt,
                        payload,
                        source_mode: skillc::manifest::ExecutionMode::Simulated,
                        snapshot: SnapshotToken {
                            captured_at_epoch_secs: now_t + 40 + i,
                            state_digests: state.clone(),
                        },
                        created_at_epoch_secs: now_t + 40 + i,
                        tracked_targets: vec![DependencyTarget::NegativeLookup {
                            source: "vendors".to_string(),
                            key: "V-NEW".to_string(),
                        }],
                    })
                    .expect("insert");
            }
        }
    }

    // 31..35: Cambio de permisos (tenant_a -> tenant_b): 0 fugas de permisos (5 misses necesarios)
    for i in 0..5_u64 {
        let q_sha = format!("sha_q{i}");
        state.insert("query.text".to_string(), q_sha.clone());
        let ki_b = make_input(&q_sha, "sha_cf_v2", "v1", &perms_b);
        let key_b = canonical_validity_key(&ki_b);
        match store.lookup_and_verify(&key_b, &state, now_t + 60 + i) {
            LookupResult::Hit { .. } => permission_leaks += 1,
            LookupResult::Miss(_) => {
                necessary_misses += 1;
                miss_correct += 1;
            }
        }
    }

    // 36..40: Inserción de V-NEW (NegativeLookup) + VersionChanged -> 0 falsos hits (5 misses necesarios)
    let _ = store.apply_change(&ChangeEvent::RecordInserted {
        source: "vendors".to_string(),
        key: "V-NEW".to_string(),
    });
    let _ = store.apply_change(&ChangeEvent::VersionChanged {
        unit_id: uid_search.clone(),
    });
    for i in 0..5_u64 {
        let q_sha = format!("sha_q{i}");
        state.insert("query.text".to_string(), q_sha.clone());
        let ki = make_input(&q_sha, "sha_cf_v2", "v1", &perms_a);
        let key = canonical_validity_key(&ki);
        match store.lookup_and_verify(&key, &state, now_t + 80 + i) {
            LookupResult::Hit { .. } => false_hits += 1,
            LookupResult::Miss(_) => {
                necessary_misses += 1;
                miss_correct += 1;
            }
        }
    }

    let total_hits_served = valid_hits + false_hits;
    let false_hit_rate = if total_hits_served == 0 {
        0.0
    } else {
        false_hits as f64 / total_hits_served as f64
    };
    now_t += 100;

    // Alimentar al StrategyOptimizer con los valores MEDIDOS de la secuencia real (20/40 hits)
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(unit).expect("unit");
    reg.register_executor(Executor {
        id: eid_x3.clone(),
        unit_id: uid_search.clone(),
        class: ExecutorClass::X3SmallLlm,
        description: "Haiku 4.5 + compiled_ctx".to_string(),
        output_tags: BTreeSet::new(),
        required_upstream_tags: BTreeSet::new(),
        profile: ExecutorProfile {
            origin: ProfileOrigin::Measured,
            provenance: "c3_04_holdout_seq".to_string(),
            version: "1.0.0".to_string(),
            validity_domain: "enterprise_search_holdout".to_string(),
            quality: ReliabilityEvidence::Empirical(SampleEstimate::new(10, 15).expect("q")),
            coverage: ReliabilityEvidence::Empirical(SampleEstimate::new(15, 15).expect("c")),
            cost: CostModel {
                build_usd: 0.0,
                exec_usd: 0.00154,
                verify_usd: 0.0001,
            },
            latency_p50_ms: 1200,
            latency_p95_ms: 2100,
            effects_potential: BTreeSet::from([Effect::ReadTask, Effect::Network]),
            effect_enforcement: EffectEnforcement::Enforced,
        },
        context_plan: None,
    })
    .expect("exec");

    let reuse_measured = ReuseSpec {
        id: "x0_measured_seq".to_string(),
        unit_id: uid_search.clone(),
        backing_executor: eid_x3,
        validity: contract,
        hit_rate: SampleEstimate::new(valid_hits, 40).expect("hr"),
        hit_quality: ReliabilityEvidence::Empirical(
            SampleEstimate::new(hit_correct, valid_hits).expect("hq"),
        ),
        hit_coverage: ReliabilityEvidence::Empirical(
            SampleEstimate::new(valid_hits, valid_hits).expect("hc"),
        ),
        miss_quality: ReliabilityEvidence::Empirical(
            SampleEstimate::new(miss_correct, necessary_misses).expect("mq"),
        ),
        miss_coverage: ReliabilityEvidence::Empirical(
            SampleEstimate::new(necessary_misses, necessary_misses).expect("mc"),
        ),
        stale_risk: ReliabilityEvidence::Empirical(
            SampleEstimate::new(false_hits, total_hits_served).expect("sr"),
        ),
        reuse_cost: ReuseCostModel {
            build_usd: 0.02,
            retrieve_usd: 0.00002,
            validate_usd: 0.00005,
            write_usd: 0.00005,
            hit_verify_usd: 0.0,
            storage_usd_per_run: 0.00002,
            maintenance_usd_per_run: 0.00002,
        },
        hit_latency_p95_ms: 5,
    };

    let out = optimize(
        &reg,
        &OptimizationProblem {
            units: vec![uid_search],
            horizon: 1000,
            min_quality: 0.35,
            min_coverage: 0.70,
            max_latency_p95_ms: None,
            confidence_z: 1.96,
            required_validity_domain: Some("enterprise_search_holdout".to_string()),
            cascades: Vec::new(),
            reuse_specs: vec![reuse_measured],
            interactions: Vec::new(),
        },
    )
    .expect("opt");

    let dec_str = match out.decision {
        Decision::Selected(p) => format!(
            "SELECTED {:?} total_usd={:.4}",
            p.strategy, p.cost.total_usd
        ),
        Decision::Abstain(r) => format!("ABSTAIN {}", r.summary),
    };

    println!(
        "SEQ40 t={now_t} valid_hits={valid_hits} false_hits={false_hits} false_hit_rate={false_hit_rate:.4} \
         necessary_misses={necessary_misses} unnecessary_misses={unnecessary_misses} permission_leaks={permission_leaks} | OPT={dec_str}"
    );
}
