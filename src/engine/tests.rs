//! Pruebas de integración del orquestador `SkillEngine` y adaptadores `UnitExecutorAdapter` (C4.02).

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::Path;
use std::path::PathBuf;

use crate::compiler::sha256;
use crate::engine::{
    AgentX5Adapter, LlmAdapter, PlannedExecution, SkillEngine, SkillProgramAdapter,
    SubprocessAdapter, UnitExecutorAdapter,
};
use crate::manifest::{
    ArtifactRef, DefaultConstraints, ExecutionMode, ExecutionStatus, ExecutorAdapterSpec,
    IsolationCapability, MANIFEST_VERSION, ManifestExecutor, ManifestOrigin, RuntimePolicy,
    SkillManifest, SkillRequest,
};
use crate::optimizer::{CascadeSpec, ReuseCostModel, ReuseSpec};
use crate::registry::{
    CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit, Executor,
    ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence, SampleEstimate,
    UnitId,
};
use crate::reuse::{
    ContextClass, DependencyCompleteness, DependencyEvidence, DependencyKind, DependencyTarget,
    InformationDependency, NetworkReusePolicy, Observability, RuntimeVerifierRegistry,
    ValidityContract,
};
use crate::state::StateStore;

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("skillc_c4_engine_{name}_{}", std::process::id()));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("crear temp dir");
    dir
}

fn uid(id: &str) -> UnitId {
    UnitId::new(id).expect("UnitId válido")
}

fn eid(id: &str) -> ExecutorId {
    ExecutorId::new(id).expect("ExecutorId válido")
}

fn verifiers_ok() -> RuntimeVerifierRegistry {
    let mut reg = RuntimeVerifierRegistry::default();
    reg.register("json_ok", |p| {
        if p.contains("\"ok\":true") {
            Ok(())
        } else {
            Err("falta ok:true".to_string())
        }
    })
    .expect("register json_ok");
    reg
}

fn default_constraints() -> DefaultConstraints {
    DefaultConstraints {
        min_quality: 0.85,
        min_coverage: 0.90,
        max_latency_p95_ms: Some(1000),
        confidence_z: 1.96,
    }
}

fn net_policy(allow_unisolated: bool) -> RuntimePolicy {
    RuntimePolicy {
        granted_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
        authorized_verifiers: BTreeSet::from(["json_ok".to_string()]),
        isolation: IsolationCapability::DetectionOnly,
        allow_unisolated_subprocess: allow_unisolated,
        principal_scope: BTreeMap::from([("tenant".to_string(), "t1".to_string())]),
    }
}

fn profile_measured(
    effects: BTreeSet<Effect>,
    successes: u64,
    trials: u64,
    exec_usd: f64,
) -> ExecutorProfile {
    ExecutorProfile {
        origin: ProfileOrigin::Measured,
        provenance: "c4-test".to_string(),
        version: "v1".to_string(),
        validity_domain: "c4-domain".to_string(),
        quality: ReliabilityEvidence::Empirical(SampleEstimate { successes, trials }),
        coverage: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: trials,
            trials,
        }),
        cost: CostModel {
            build_usd: 0.0,
            exec_usd,
            verify_usd: 0.0001,
        },
        latency_p50_ms: 20,
        latency_p95_ms: 50,
        effects_potential: effects,
        effect_enforcement: EffectEnforcement::ObservedOnly,
    }
}

fn write_skill(dir: &Path, manifest: &SkillManifest, skill_md: &[u8]) {
    fs::write(dir.join("SKILL.md"), skill_md).expect("write SKILL.md");
    fs::write(
        dir.join("skillc.manifest.json"),
        serde_json::to_vec_pretty(manifest).expect("serialize manifest"),
    )
    .expect("write manifest");
}

fn sample_reuse_spec() -> ReuseSpec {
    ReuseSpec {
        id: "x0_kb".to_string(),
        unit_id: uid("u1"),
        backing_executor: eid("x3_replayed"),
        validity: ValidityContract {
            key_deps: vec!["kb:doc1".to_string()],
            requires_version_digest: true,
            requires_permission_digest: true,
            requires_config_digest: true,
            max_age_secs: Some(3600),
            network_policy: NetworkReusePolicy::PureSnapshotInference,
            enforcement: EffectEnforcement::Enforced,
        },
        reuse_cost: ReuseCostModel {
            build_usd: 0.0,
            retrieve_usd: 0.00005,
            validate_usd: 0.00005,
            write_usd: 0.00005,
            hit_verify_usd: 0.0,
            storage_usd_per_run: 0.0,
            maintenance_usd_per_run: 0.0,
        },
        hit_latency_p95_ms: 2,
        hit_rate: SampleEstimate {
            successes: 80,
            trials: 100,
        },
        hit_quality: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: 98,
            trials: 100,
        }),
        miss_quality: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: 98,
            trials: 100,
        }),
        hit_coverage: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: 100,
            trials: 100,
        }),
        miss_coverage: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: 100,
            trials: 100,
        }),
        stale_risk: ReliabilityEvidence::Empirical(SampleEstimate {
            successes: 0,
            trials: 200,
        }),
    }
}

fn build_cached_manifest(skill_md: &[u8]) -> SkillManifest {
    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "consulta cacheable".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::VerifiedComplete,
        info_dependencies: vec![InformationDependency {
            dep_id: "kb:doc1".to_string(),
            kind: DependencyKind::ExternalState,
            class: ContextClass::Mandatory,
            observability: Observability::Digestable,
            target: DependencyTarget::RecordKey {
                source: "kb".to_string(),
                key: "doc1".to_string(),
            },
            evidence: DependencyEvidence::Declared,
        }],
    };

    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "cached-skill".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![unit],
        executors: vec![ManifestExecutor {
            executor: Executor {
                id: eid("x3_replayed"),
                unit_id: uid("u1"),
                class: ExecutorClass::X3SmallLlm,
                description: "LLM reproducido".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: profile_measured(
                    BTreeSet::from([Effect::ReadTask, Effect::Network]),
                    98,
                    100,
                    0.01,
                ),
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Llm {
                model_id: "haiku-recorded".to_string(),
                mode: ExecutionMode::Replayed,
            },
            artifacts: Vec::new(),
        }],
        cascades: Vec::new(),
        reuse_specs: vec![sample_reuse_spec()],
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    }
}

#[test]
fn engine_registers_plans_and_executes_replayed_llm_with_x0_cache_hit_and_persistence() {
    let skill_dir = temp_dir("x0_skill");
    let state_dir = temp_dir("x0_state");
    let skill_md = b"# Cached Skill\n";
    let manifest = build_cached_manifest(skill_md);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new();
    llm.register_replay(&uid("u1"), "req-1", r#"{"ok":true,"ans":42}"#, 100, 0.001);
    let adapters: Vec<Box<dyn UnitExecutorAdapter>> = vec![
        Box::new(SkillProgramAdapter::unconfigured()),
        Box::new(SubprocessAdapter),
        Box::new(llm),
        Box::new(AgentX5Adapter),
    ];

    let engine = SkillEngine::with_adapters(StateStore::new(&state_dir), verifiers_ok(), adapters);
    engine.register_skill(&skill_dir).expect("register skill");

    let policy = net_policy(false);
    let request = SkillRequest {
        request_id: "req-1".to_string(),
        input_json: serde_json::json!({"q": "hola"}),
        files: BTreeMap::new(),
        principal_scope: policy.principal_scope.clone(),
        raw_text: None,
    };
    let ext_v1 = BTreeMap::from([("kb:doc1".to_string(), "hash_v1".to_string())]);

    // 1. Primera ejecución: cache miss -> ejecuta LlmAdapter (Replayed) y guarda en caché
    let r1 = engine
        .execute("cached-skill", &request, &policy, 100, &ext_v1, 1000, None)
        .expect("run 1");
    assert_eq!(r1.status, ExecutionStatus::Completed);
    assert_eq!(r1.execution_mode, ExecutionMode::Replayed);
    assert!(!r1.unit_outputs[&uid("u1")].cache_hit);
    assert_eq!(r1.record.total_tokens, 100);

    // 2. Nuevo SkillEngine tras reinicio: debe acertar en caché X0 con 0 tokens y 0 USD
    let engine_restarted = SkillEngine::new(StateStore::new(&state_dir), verifiers_ok());
    let r2 = engine_restarted
        .execute("cached-skill", &request, &policy, 100, &ext_v1, 1050, None)
        .expect("run 2");
    assert_eq!(r2.status, ExecutionStatus::Completed);
    assert!(r2.unit_outputs[&uid("u1")].cache_hit);
    assert_eq!(r2.record.total_tokens, 0);
    assert!((r2.record.total_cost_usd - 0.0).abs() < f64::EPSILON);

    // 3. Si cambia el estado externo (kb:doc1), la caché falla y el adaptador sin replay se abstiene
    let ext_v2 = BTreeMap::from([("kb:doc1".to_string(), "hash_v2".to_string())]);
    let r3 = engine_restarted
        .execute("cached-skill", &request, &policy, 100, &ext_v2, 1060, None)
        .expect("run 3");
    assert_eq!(r3.status, ExecutionStatus::Abstained);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn engine_rejects_stale_plan_when_input_file_changes_and_abstains_when_unconfigured() {
    let skill_dir = temp_dir("stale_plan_skill");
    let state_dir = temp_dir("stale_plan_state");
    let skill_md = b"# Stale Plan Skill\n";
    let input_file = skill_dir.join("invoice.txt");
    fs::write(&input_file, b"amount=100").expect("write input");

    let manifest = SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "stale-skill".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "unidad llm no configurada".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        }],
        executors: vec![ManifestExecutor {
            executor: Executor {
                id: eid("x3_unconf"),
                unit_id: uid("u1"),
                class: ExecutorClass::X3SmallLlm,
                description: "LLM sin configurar".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: profile_measured(
                    BTreeSet::from([Effect::ReadTask, Effect::Network]),
                    98,
                    100,
                    0.005,
                ),
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Llm {
                model_id: "claude-unconfigured".to_string(),
                mode: ExecutionMode::Unconfigured,
            },
            artifacts: Vec::new(),
        }],
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    };
    write_skill(&skill_dir, &manifest, skill_md);

    let engine = SkillEngine::new(StateStore::new(&state_dir), verifiers_ok());
    engine.register_skill(&skill_dir).expect("register");

    let policy = net_policy(false);
    let req = SkillRequest {
        request_id: "req-stale".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::from([("invoice".to_string(), input_file.clone())]),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let ext = BTreeMap::new();

    let PlannedExecution::Selected { binding, .. } = engine
        .plan("stale-skill", &req, &policy, 10, &ext)
        .expect("plan")
    else {
        panic!("debe seleccionar x3_unconf");
    };

    let res_abstain = engine
        .execute("stale-skill", &req, &policy, 10, &ext, 100, Some(&binding))
        .expect("exec abstain");
    assert_eq!(res_abstain.status, ExecutionStatus::Abstained);

    fs::write(&input_file, b"amount=999").expect("modify input");
    let res_rejected = engine
        .execute("stale-skill", &req, &policy, 10, &ext, 101, Some(&binding))
        .expect("exec rejected");
    assert_eq!(res_rejected.status, ExecutionStatus::Rejected);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

fn build_cascade_manifest(skill_md: &[u8]) -> SkillManifest {
    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "cascade-skill".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "unidad cascada".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        }],
        executors: vec![
            ManifestExecutor {
                executor: Executor {
                    id: eid("x3_fast"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X3SmallLlm,
                    description: "primario rapido".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(
                        BTreeSet::from([Effect::ReadTask, Effect::Network]),
                        80,
                        100,
                        0.001,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "fast-stub".to_string(),
                    mode: ExecutionMode::Simulated,
                },
                artifacts: Vec::new(),
            },
            ManifestExecutor {
                executor: Executor {
                    id: eid("x4_strong"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X4LargeLlm,
                    description: "respaldo fuerte".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(
                        BTreeSet::from([Effect::ReadTask, Effect::Network]),
                        99,
                        100,
                        0.05,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "strong-recorded".to_string(),
                    mode: ExecutionMode::Replayed,
                },
                artifacts: Vec::new(),
            },
        ],
        cascades: vec![CascadeSpec {
            id: "casc_u1".to_string(),
            unit_id: uid("u1"),
            primary: eid("x3_fast"),
            fallback: eid("x4_strong"),
            guard_build_usd: 0.0,
            guard_exec_usd: 0.0001,
            guard_latency_p95_ms: 5,
            guard_effects: BTreeSet::from([Effect::ReadTask]),
            guard_enforcement: EffectEnforcement::ObservedOnly,
            escalations: SampleEstimate {
                successes: 20,
                trials: 100,
            },
            direct_quality: SampleEstimate {
                successes: 80,
                trials: 80,
            },
            direct_coverage: SampleEstimate {
                successes: 80,
                trials: 80,
            },
            fallback_quality_on_escalated: SampleEstimate {
                successes: 50,
                trials: 50,
            },
            fallback_coverage_on_escalated: SampleEstimate {
                successes: 50,
                trials: 50,
            },
        }],
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    }
}

#[test]
fn engine_escalates_cascade_when_primary_fails_verification() {
    let skill_dir = temp_dir("cascade_skill");
    let state_dir = temp_dir("cascade_state");
    let skill_md = b"# Cascade Skill\n";
    let manifest = build_cascade_manifest(skill_md);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new();
    llm.register_simulated(&uid("u1"), r#"{"ok":false}"#);
    llm.register_replay(
        &uid("u1"),
        "req-casc",
        r#"{"ok":true,"from":"fallback"}"#,
        200,
        0.01,
    );
    let adapters: Vec<Box<dyn UnitExecutorAdapter>> = vec![Box::new(llm)];

    let engine = SkillEngine::with_adapters(StateStore::new(&state_dir), verifiers_ok(), adapters);
    engine.register_skill(&skill_dir).expect("register");

    let req = SkillRequest {
        request_id: "req-casc".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let res = engine
        .execute(
            "cascade-skill",
            &req,
            &net_policy(false),
            100,
            &BTreeMap::new(),
            200,
            None,
        )
        .expect("execute cascade");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert_eq!(res.execution_mode, ExecutionMode::Replayed);
    assert!(res.unit_outputs[&uid("u1")].payload.contains("fallback"));
    assert!(res.record.explanation.contains("escalated_to_fallback"));

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

fn build_host_guard_manifest(skill_md: &[u8], script: &[u8]) -> SkillManifest {
    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "host-guard".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "unidad mixta".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::Network]),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        }],
        executors: vec![
            ManifestExecutor {
                executor: Executor {
                    id: eid("x1_host"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X1Code,
                    description: "subproceso local barato".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.0),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Subprocess {
                    command: "python3".to_string(),
                    args: vec!["run.py".to_string()],
                    requires_isolation: false,
                },
                artifacts: vec![ArtifactRef {
                    path: "run.py".to_string(),
                    sha256: sha256::hex(script),
                }],
            },
            ManifestExecutor {
                executor: Executor {
                    id: eid("x3_sim"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X3SmallLlm,
                    description: "alternativa simulada".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(
                        BTreeSet::from([Effect::ReadTask, Effect::Network]),
                        98,
                        100,
                        0.005,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "sim-llm".to_string(),
                    mode: ExecutionMode::Simulated,
                },
                artifacts: Vec::new(),
            },
        ],
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    }
}

#[test]
fn engine_blocks_unisolated_host_subprocess_and_selects_admissible_alternative() {
    let skill_dir = temp_dir("host_guard_skill");
    let state_dir = temp_dir("host_guard_state");
    let skill_md = b"# Host Guard Skill\n";
    let script = b"print('should_not_run')\n";
    fs::write(skill_dir.join("run.py"), script).expect("write script");

    let manifest = build_host_guard_manifest(skill_md, script);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new();
    llm.register_simulated(&uid("u1"), r#"{"ok":true,"mode":"sim"}"#);
    let adapters: Vec<Box<dyn UnitExecutorAdapter>> =
        vec![Box::new(SubprocessAdapter), Box::new(llm)];

    let engine = SkillEngine::with_adapters(StateStore::new(&state_dir), verifiers_ok(), adapters);
    engine.register_skill(&skill_dir).expect("register");

    let req = SkillRequest {
        request_id: "req-guard".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let res = engine
        .execute(
            "host-guard",
            &req,
            &net_policy(false),
            10,
            &BTreeMap::new(),
            300,
            None,
        )
        .expect("execute");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert_eq!(res.execution_mode, ExecutionMode::Simulated);
    assert!(res.unit_outputs[&uid("u1")].payload.contains("sim"));

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}
