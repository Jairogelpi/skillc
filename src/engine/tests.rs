//! Pruebas integradas de `SkillEngine` y `UnitExecutorAdapter` (C4.03):
//! - P0: bloqueo de ejecución en host cuando `ContainerIsolated` no tiene runner de contenedor.
//! - Timeout efectivo con terminación de subproceso.
//! - Disponibilidad efectiva en `StrategyOptimizer` (elige alternativa disponible).
//! - Contabilidad por intento en cascadas y bloqueo de escalado tras primario mutante.
//! - Integración real multi-unidad: `SkillProgram` determinista C1 + clasificador local C2 +
//!   proyección `ContextPlan` C3 + caché persistente `X0` con clave semántica e invalidación selectiva.
//! - TOCTOU real con `ExternalStateProvider` y preservación de procedencia `Simulated`.

use std::collections::{BTreeMap, BTreeSet};
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

use crate::compiler::sha256;
use crate::engine::{
    AdapterError, AgentX5Adapter, ExternalStateProvider, LlmAdapter, LocalC1ProgramRunner,
    MaterializedContext, PlannedExecution, SkillEngine, SkillProgramAdapter, SubprocessAdapter,
    UnitExecutionInput, UnitExecutorAdapter,
};
use crate::manifest::{
    ArtifactRef, DefaultConstraints, ExecutionMode, ExecutionStatus, ExecutorAdapterSpec,
    IsolationCapability, MANIFEST_VERSION, ManifestExecutor, ManifestOrigin, RuntimePolicy,
    SkillManifest, SkillRequest,
};
use crate::optimizer::{CascadeSpec, ReuseCostModel, ReuseSpec, UnitStrategy};
use crate::program::{
    Artifact, ArtifactId, ArtifactOrigin, Contract, Environment, ExecutionStep, Interpreter,
    NetworkAccess, Sha256, SkillProgram, StepId,
};
use crate::registry::{
    CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit, Executor,
    ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, ReliabilityEvidence, SampleEstimate,
    UnitId,
};
use crate::reuse::{
    ContextClass, ContextPlan, DependencyCompleteness, DependencyEvidence, DependencyKind,
    DependencyTarget, InformationDependency, NetworkReusePolicy, Observability, RedundancyEvidence,
    RuntimeVerifierRegistry, ValidityContract,
};
use crate::state::StateStore;
use crate::syntax::{Language, ProvenanceLevel};

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("skillc_c403_{name}_{}", std::process::id()));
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
        if p.contains("\"ok\":true") || p.contains("\"ok\": true") {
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
        max_latency_p95_ms: Some(2000),
        confidence_z: 1.96,
    }
}

fn policy_local(allow_unisolated: bool, effects: BTreeSet<Effect>) -> RuntimePolicy {
    RuntimePolicy {
        granted_effects: effects,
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
        provenance: "c403-test".to_string(),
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

fn sample_reuse_spec(
    id: &str,
    unit_id: &str,
    backing: &str,
    key_deps: Vec<String>,
    net_policy: NetworkReusePolicy,
) -> ReuseSpec {
    ReuseSpec {
        id: id.to_string(),
        unit_id: uid(unit_id),
        backing_executor: eid(backing),
        validity: ValidityContract {
            key_deps,
            requires_version_digest: true,
            requires_permission_digest: true,
            requires_config_digest: true,
            max_age_secs: Some(3600),
            network_policy: net_policy,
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

#[test]
fn subprocess_adapter_blocks_host_execution_when_container_isolated_without_runner() {
    let dir = temp_dir("p0_container_isolation");
    let marker = dir.join("host_escaped.txt");
    let script = format!(
        "open(r'{}', 'w').write('escaped')\nprint('{{\"ok\":true}}')\n",
        marker.display()
    );
    fs::write(dir.join("run.py"), &script).expect("write script");

    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "unidad aislada".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::Enforced,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    };
    let mex = ManifestExecutor {
        executor: Executor {
            id: eid("x1_sub"),
            unit_id: uid("u1"),
            class: ExecutorClass::X1Code,
            description: "subproceso".to_string(),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.0),
            context_plan: None,
        },
        adapter: ExecutorAdapterSpec::Subprocess {
            command: "python3".to_string(),
            args: vec!["run.py".to_string()],
            requires_isolation: true,
        },
        artifacts: vec![ArtifactRef {
            path: "run.py".to_string(),
            sha256: sha256::hex(script.as_bytes()),
        }],
    };
    let policy = RuntimePolicy {
        granted_effects: BTreeSet::from([Effect::ReadTask]),
        authorized_verifiers: BTreeSet::from(["json_ok".to_string()]),
        isolation: IsolationCapability::ContainerIsolated,
        allow_unisolated_subprocess: true,
        principal_scope: BTreeMap::new(),
    };
    let req = SkillRequest {
        request_id: "r1".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    let adapter = SubprocessAdapter::new();
    assert!(!adapter.is_available(&uid("u1"), "sem", "r1", &mex, &policy));
    let input = UnitExecutionInput {
        skill_dir: &dir,
        unit: &unit,
        manifest_executor: &mex,
        request: &req,
        semantic_request_sha256: "sem",
        context: MaterializedContext {
            plan_id: None,
            included_inputs: serde_json::json!({}),
            included_external_state: BTreeMap::new(),
            included_upstream: BTreeMap::new(),
            omitted_keys: Vec::new(),
        },
        policy: &policy,
    };
    let err = adapter
        .execute(&input)
        .expect_err("P0: nunca debe ejecutar en el host bajo ContainerIsolated sin runner");
    assert!(matches!(err, AdapterError::Unavailable(_)));
    assert!(
        !marker.exists(),
        "el script no debe haber corrido en el host"
    );

    let _ = fs::remove_dir_all(&dir);
}

#[test]
fn subprocess_adapter_enforces_effective_timeout_and_kills_child() {
    let dir = temp_dir("subprocess_timeout");
    let script = "import time\ntime.sleep(5)\nprint('{\"ok\":true}')\n";
    fs::write(dir.join("slow.py"), script).expect("write slow.py");

    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "lento".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    };
    let mex = ManifestExecutor {
        executor: Executor {
            id: eid("x1_slow"),
            unit_id: uid("u1"),
            class: ExecutorClass::X1Code,
            description: "lento".to_string(),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.0),
            context_plan: None,
        },
        adapter: ExecutorAdapterSpec::Subprocess {
            command: "python3".to_string(),
            args: vec!["slow.py".to_string()],
            requires_isolation: false,
        },
        artifacts: vec![ArtifactRef {
            path: "slow.py".to_string(),
            sha256: sha256::hex(script.as_bytes()),
        }],
    };
    let policy = policy_local(true, BTreeSet::from([Effect::ReadTask]));
    let req = SkillRequest {
        request_id: "r-to".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    let adapter = SubprocessAdapter::new().with_timeout_ms(120);
    let input = UnitExecutionInput {
        skill_dir: &dir,
        unit: &unit,
        manifest_executor: &mex,
        request: &req,
        semantic_request_sha256: "sem",
        context: MaterializedContext {
            plan_id: None,
            included_inputs: serde_json::json!({}),
            included_external_state: BTreeMap::new(),
            included_upstream: BTreeMap::new(),
            omitted_keys: Vec::new(),
        },
        policy: &policy,
    };
    let err = adapter.execute(&input).expect_err("debe disparar timeout");
    assert!(matches!(err, AdapterError::Timeout(_)));

    let _ = fs::remove_dir_all(&dir);
}

fn build_avail_manifest(skill_md: &[u8]) -> SkillManifest {
    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "avail-skill".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "clasificar".to_string(),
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
                    id: eid("x3_cheaper_unavail"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X3SmallLlm,
                    description: "barato no disponible".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(
                        BTreeSet::from([Effect::ReadTask, Effect::Network]),
                        98,
                        100,
                        0.002,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "unconfigured".to_string(),
                    mode: ExecutionMode::Unconfigured,
                    prompt_template: None,
                },
                artifacts: Vec::new(),
            },
            ManifestExecutor {
                executor: Executor {
                    id: eid("x4_avail"),
                    unit_id: uid("u1"),
                    class: ExecutorClass::X4LargeLlm,
                    description: "disponible".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(
                        BTreeSet::from([Effect::ReadTask, Effect::Network]),
                        99,
                        100,
                        0.02,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "recorded-x4".to_string(),
                    mode: ExecutionMode::Replayed,
                    prompt_template: None,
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
fn optimizer_selects_available_alternative_when_cheaper_executor_is_unavailable() {
    let skill_dir = temp_dir("avail_skill");
    let state_dir = temp_dir("avail_state");
    let skill_md = b"# Availability Skill\n";
    let manifest = build_avail_manifest(skill_md);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new().with_legacy_fallback(true);
    llm.register_replay(
        &uid("u1"),
        "req-avail",
        r#"{"ok":true,"by":"x4"}"#,
        80,
        0.02,
    );
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        verifiers_ok(),
        vec![Box::new(llm)],
    );
    engine.register_skill(&skill_dir).expect("register");

    let policy = policy_local(false, BTreeSet::from([Effect::ReadTask, Effect::Network]));
    let req = SkillRequest {
        request_id: "req-avail".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    let PlannedExecution::Selected { binding, .. } = engine
        .plan("avail-skill", &req, &policy, 10, &BTreeMap::new())
        .expect("plan")
    else {
        panic!("debe seleccionar x4_avail en lugar de abstenerse");
    };
    assert_eq!(
        binding.selected_strategies[&uid("u1")],
        UnitStrategy::Single {
            executor_id: eid("x4_avail")
        }
    );

    let res = engine
        .execute(
            "avail-skill",
            &req,
            &policy,
            10,
            &BTreeMap::new(),
            100,
            Some(&binding),
        )
        .expect("exec");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert!(res.unit_outputs[&uid("u1")].payload.contains("x4"));

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn engine_rejects_stale_plan_when_input_file_changes_and_abstains_when_no_executor_available() {
    let skill_dir = temp_dir("stale_and_unconf_skill");
    let state_dir = temp_dir("stale_and_unconf_state");
    let skill_md = b"# Stale Skill\n";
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
            description: "unidad".to_string(),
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
                id: eid("x3_rep"),
                unit_id: uid("u1"),
                class: ExecutorClass::X3SmallLlm,
                description: "LLM reproducido".to_string(),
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
                model_id: "haiku".to_string(),
                mode: ExecutionMode::Replayed,
                prompt_template: None,
            },
            artifacts: Vec::new(),
        }],
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    };
    write_skill(&skill_dir, &manifest, skill_md);

    let policy = policy_local(false, BTreeSet::from([Effect::ReadTask, Effect::Network]));
    let req = SkillRequest {
        request_id: "req-stale".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::from([("invoice".to_string(), input_file.clone())]),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    // Sin replay cargado -> plan se abstiene explícitamente (disponibilidad real en el optimizador)
    let engine_empty = SkillEngine::new(StateStore::new(&state_dir), verifiers_ok());
    engine_empty.register_skill(&skill_dir).expect("register");
    assert!(matches!(
        engine_empty
            .plan("stale-skill", &req, &policy, 10, &BTreeMap::new())
            .expect("plan abstain"),
        PlannedExecution::Abstained { .. }
    ));

    // Con replay cargado -> plan selecciona x3_rep; al mutar el fichero, execute rechaza plan obsoleto
    let mut llm = LlmAdapter::new().with_legacy_fallback(true);
    llm.register_replay(&uid("u1"), "req-stale", r#"{"ok":true}"#, 50, 0.005);
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        verifiers_ok(),
        vec![Box::new(llm)],
    );
    let PlannedExecution::Selected { binding, .. } = engine
        .plan("stale-skill", &req, &policy, 10, &BTreeMap::new())
        .expect("plan")
    else {
        panic!("debe seleccionar x3_rep");
    };

    fs::write(&input_file, b"amount=999").expect("modify input");
    let res_rejected = engine
        .execute(
            "stale-skill",
            &req,
            &policy,
            10,
            &BTreeMap::new(),
            101,
            Some(&binding),
        )
        .expect("exec rejected");
    assert_eq!(res_rejected.status, ExecutionStatus::Rejected);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

#[allow(clippy::too_many_lines)]
fn build_cascade_manifest(skill_md: &[u8], primary_mutating: bool) -> SkillManifest {
    let mut p_effects = BTreeSet::from([Effect::ReadTask, Effect::Network]);
    if primary_mutating {
        p_effects.insert(Effect::WriteOutput);
    }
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
                allowed_effects: p_effects.clone(),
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
                    profile: profile_measured(p_effects, 80, 100, 0.003),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "fast-rec".to_string(),
                    mode: ExecutionMode::Replayed,
                    prompt_template: None,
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
                        0.020,
                    ),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::Llm {
                    model_id: "strong-rec".to_string(),
                    mode: ExecutionMode::Replayed,
                    prompt_template: None,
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
fn cascade_accounts_all_attempts_and_blocks_escalation_on_mutating_primary() {
    let skill_dir = temp_dir("cascade_acc_skill");
    let state_dir = temp_dir("cascade_acc_state");
    let skill_md = b"# Cascade Skill\n";

    // 1. Primario puro falla verificación -> escala a fallback y contabiliza AMBOS intentos ($0.003 + $0.020)
    let mut m_pure = build_cascade_manifest(skill_md, false);
    m_pure.executors[0].executor.profile.version = "p1".to_string();
    m_pure.executors[1].executor.profile.version = "f1".to_string();
    write_skill(&skill_dir, &m_pure, skill_md);

    let mut llm = LlmAdapter::new().with_legacy_fallback(true);
    llm.register_replay_bound(&uid("u1"), "req-c", "p1", r#"{"ok":false}"#, 50, 0.003);
    llm.register_replay_bound(
        &uid("u1"),
        "req-c",
        "f1",
        r#"{"ok":true,"from":"fb"}"#,
        200,
        0.020,
    );
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        verifiers_ok(),
        vec![Box::new(llm)],
    );
    engine.register_skill(&skill_dir).expect("register");

    let policy = policy_local(
        false,
        BTreeSet::from([Effect::ReadTask, Effect::Network, Effect::WriteOutput]),
    );
    let req = SkillRequest {
        request_id: "req-c".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let res = engine
        .execute(
            "cascade-skill",
            &req,
            &policy,
            100,
            &BTreeMap::new(),
            200,
            None,
        )
        .expect("exec cascade");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert_eq!(res.record.attempts.len(), 2);
    // C4.04 §7: coste incurrido ahora es 0.0 (Replayed), coste histórico acumulado es 0.003 + 0.020 = 0.023
    assert_eq!(res.record.total_tokens, 0);
    assert!((res.record.cost.incurred_usd - 0.0).abs() < 1e-9);
    assert!((res.record.cost.historical_replayed_usd - 0.023).abs() < 1e-9);
    let hist_tokens: u64 = res
        .record
        .attempts
        .iter()
        .map(|a| a.historical_replayed_tokens)
        .sum();
    assert_eq!(hist_tokens, 250);

    // 2. Primario MUTANTE (WriteOutput) falla verificación -> NO escala automáticamente (EffectsViolation)
    let mut m_mut = build_cascade_manifest(skill_md, true);
    m_mut.executors[0].executor.profile.version = "p1".to_string();
    m_mut.executors[1].executor.profile.version = "f1".to_string();
    write_skill(&skill_dir, &m_mut, skill_md);
    engine.register_skill(&skill_dir).expect("re-register mut");

    let res_mut = engine
        .execute(
            "cascade-skill",
            &req,
            &policy,
            100,
            &BTreeMap::new(),
            201,
            None,
        )
        .expect("exec mutating cascade");
    assert_eq!(res_mut.status, ExecutionStatus::EffectsViolation);
    assert_eq!(res_mut.record.attempts.len(), 1);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

fn write_c1_program_files(skill_dir: &Path) -> (Vec<u8>, String) {
    let c1_py = r#"import json, sys
ctx = json.load(sys.stdin)
rev = ctx["included_inputs"]["revenue"]
cost = ctx["included_inputs"]["cost"]
print(json.dumps({"ok": True, "margin_bps": int((rev - cost) * 10000 / rev)}))
"#;
    fs::write(skill_dir.join("c1_calc.py"), c1_py).expect("write c1_calc.py");

    let c1_prog = SkillProgram {
        ir_version: 1,
        skill_id: "c1-margin".to_string(),
        parameters: Vec::new(),
        artifacts: vec![Artifact {
            id: ArtifactId("c1_calc.py".to_string()),
            language: Language::Python,
            sha256: Sha256(sha256::hex(c1_py.as_bytes())),
            origins: vec![ArtifactOrigin {
                unit: "t1".to_string(),
                file: "c1_calc.py".to_string(),
                provenance: ProvenanceLevel::Recorded,
            }],
        }],
        steps: vec![ExecutionStep {
            id: StepId("s1".to_string()),
            run: ArtifactId("c1_calc.py".to_string()),
            imports: Vec::new(),
            depends_on: Vec::new(),
            reads: Vec::new(),
            writes: Vec::new(),
            operations: Vec::new(),
        }],
        contract: Contract {
            inputs: Vec::new(),
            outputs: Vec::new(),
            preconditions: Vec::new(),
            postconditions: Vec::new(),
            allowed_reads: Vec::new(),
            allowed_writes: Vec::new(),
            scratch_dir: None,
            network: NetworkAccess::None,
            rejection_exit_code: 2,
        },
        environment: Environment {
            base_image: "ubuntu:24.04".to_string(),
            interpreter: Interpreter {
                language: Language::Python,
                version: "3.12.3".to_string(),
            },
            packages: Vec::new(),
            workdir: "/root".to_string(),
        },
    };
    let prog_json = serde_json::to_vec_pretty(&c1_prog).expect("ser c1_prog");
    fs::write(skill_dir.join("c1_program.json"), &prog_json).expect("write c1_program.json");
    (prog_json, c1_py.to_string())
}

fn integrated_units() -> Vec<ExecutionUnit> {
    let u_c1 = ExecutionUnit {
        id: uid("u_c1"),
        description: "calculo determinista C1".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::VerifiedComplete,
        info_dependencies: Vec::new(),
    };
    let u_c2 = ExecutionUnit {
        id: uid("u_c2"),
        description: "clasificacion local C2 con ContextPlan C3 y cache X0".to_string(),
        depends_on: vec![uid("u_c1")],
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::VerifiedComplete,
        info_dependencies: vec![
            InformationDependency {
                dep_id: "kb:rules".to_string(),
                kind: DependencyKind::ExternalState,
                class: ContextClass::Mandatory,
                observability: Observability::Digestable,
                target: DependencyTarget::RecordKey {
                    source: "kb".to_string(),
                    key: "rules".to_string(),
                },
                evidence: DependencyEvidence::Declared,
            },
            InformationDependency {
                dep_id: "kb:noise_doc".to_string(),
                kind: DependencyKind::ExternalState,
                class: ContextClass::Redundant,
                observability: Observability::Digestable,
                target: DependencyTarget::RecordKey {
                    source: "kb".to_string(),
                    key: "noise_doc".to_string(),
                },
                evidence: DependencyEvidence::Declared,
            },
        ],
    };
    vec![u_c1, u_c2]
}

fn write_integrated_c1_c2_c3_skill(skill_dir: &Path) -> SkillManifest {
    let skill_md = b"# Integrated C1+C2+C3 Skill\n";
    let (prog_json, c1_py) = write_c1_program_files(skill_dir);

    let c2_py = r#"import json, sys
ctx = json.load(sys.stdin)
assert "kb:noise_doc" not in ctx["included_external_state"], "ContextPlan no filtro noise_doc"
assert "noise_field" not in ctx["included_inputs"], "ContextPlan no filtro noise_field"
assert "kb:rules" in ctx["included_external_state"], "falta dependencia obligatoria kb:rules"
up = json.loads(ctx["included_upstream"]["u_c1"])
label = "healthy" if up["margin_bps"] >= 2000 else "risk"
print(json.dumps({"ok": True, "label": label, "rules_ver": ctx["included_external_state"]["kb:rules"]}))
"#;
    fs::write(skill_dir.join("c2_classify.py"), c2_py).expect("write c2_classify.py");

    let c3_plan = ContextPlan {
        id: "c3_compiled_ctx".to_string(),
        version: "v1".to_string(),
        included_deps: vec!["kb:rules".to_string()],
        derived_deps: Vec::new(),
        derivation_sources: BTreeMap::new(),
        excluded_deps: vec!["kb:noise_doc".to_string(), "input.noise_field".to_string()],
        redundancy_evidence: RedundancyEvidence::StructurallyProven {
            justification: "no leido por el clasificador".to_string(),
        },
        select_cost_usd: 0.0,
        select_latency_p95_ms: 1,
    };

    let manifest = SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "integrated-c1-c2-c3".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: integrated_units(),
        executors: vec![
            ManifestExecutor {
                executor: Executor {
                    id: eid("x1_c1_prog"),
                    unit_id: uid("u_c1"),
                    class: ExecutorClass::X1Code,
                    description: "SkillProgram C1 real".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 100, 100, 0.0),
                    context_plan: None,
                },
                adapter: ExecutorAdapterSpec::SkillProgramX1 {
                    program_path: "c1_program.json".to_string(),
                    expect_manifest_sha256: None,
                },
                artifacts: vec![
                    ArtifactRef {
                        path: "c1_program.json".to_string(),
                        sha256: sha256::hex(&prog_json),
                    },
                    ArtifactRef {
                        path: "c1_calc.py".to_string(),
                        sha256: sha256::hex(c1_py.as_bytes()),
                    },
                ],
            },
            ManifestExecutor {
                executor: Executor {
                    id: eid("x2_c2_local"),
                    unit_id: uid("u_c2"),
                    class: ExecutorClass::X2LocalModel,
                    description: "Clasificador local C2 con ContextPlan C3".to_string(),
                    output_tags: BTreeSet::new(),
                    required_upstream_tags: BTreeSet::new(),
                    profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.005),
                    context_plan: Some(c3_plan),
                },
                adapter: ExecutorAdapterSpec::Subprocess {
                    command: "python3".to_string(),
                    args: vec!["c2_classify.py".to_string()],
                    requires_isolation: false,
                },
                artifacts: vec![ArtifactRef {
                    path: "c2_classify.py".to_string(),
                    sha256: sha256::hex(c2_py.as_bytes()),
                }],
            },
        ],
        cascades: Vec::new(),
        reuse_specs: vec![sample_reuse_spec(
            "x0_u_c2",
            "u_c2",
            "x2_c2_local",
            vec!["kb:rules".to_string()],
            NetworkReusePolicy::Forbidden,
        )],
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    };
    write_skill(skill_dir, &manifest, skill_md);
    manifest
}

#[test]
fn integrated_multi_unit_c1_program_c2_local_model_and_c3_context_plan_with_selective_cache() {
    let skill_dir = temp_dir("integrated_skill");
    let state_dir = temp_dir("integrated_state");
    let _manifest = write_integrated_c1_c2_c3_skill(&skill_dir);

    let make_engine = || {
        let adapters: Vec<Box<dyn UnitExecutorAdapter>> = vec![
            Box::new(SkillProgramAdapter::with_runner(Box::new(
                LocalC1ProgramRunner::default(),
            ))),
            Box::new(SubprocessAdapter::new()),
            Box::new(LlmAdapter::new()),
            Box::new(AgentX5Adapter),
        ];
        SkillEngine::with_adapters(StateStore::new(&state_dir), verifiers_ok(), adapters)
    };

    let engine = make_engine();
    engine.register_skill(&skill_dir).expect("register");
    let policy = policy_local(true, BTreeSet::from([Effect::ReadTask]));

    let req_a = SkillRequest {
        request_id: "run-A".to_string(),
        input_json: serde_json::json!({"revenue": 1000, "cost": 700, "noise_field": "IGNORAR"}),
        files: BTreeMap::new(),
        principal_scope: policy.principal_scope.clone(),
        raw_text: None,
    };
    let ext_v1 = BTreeMap::from([
        ("kb:rules".to_string(), "r_v1".to_string()),
        ("kb:noise_doc".to_string(), "noise_v1".to_string()),
    ]);

    // 1. Primera ejecución real: C1 calcula 3000 bps + C2 verifica ContextPlan y clasifica "healthy"
    let r1 = engine
        .execute(
            "integrated-c1-c2-c3",
            &req_a,
            &policy,
            100,
            &ext_v1,
            1000,
            None,
        )
        .expect("run 1");
    assert_eq!(r1.status, ExecutionStatus::Completed);
    assert_eq!(r1.execution_mode, ExecutionMode::Real);
    assert!(r1.unit_outputs[&uid("u_c1")].payload.contains("3000"));
    assert!(r1.unit_outputs[&uid("u_c2")].payload.contains("healthy"));
    assert!(!r1.unit_outputs[&uid("u_c2")].cache_hit);

    // 2. Reinicio + DISTINTO request_id + cambio ORTOGONAL en kb:noise_doc -> DEBE acertar caché X0
    let engine2 = make_engine();
    let req_b = SkillRequest {
        request_id: "run-B-different-id".to_string(),
        ..req_a.clone()
    };
    let ext_orthogonal_change = BTreeMap::from([
        ("kb:rules".to_string(), "r_v1".to_string()),
        (
            "kb:noise_doc".to_string(),
            "noise_v999_irrelevant".to_string(),
        ),
    ]);
    let r2 = engine2
        .execute(
            "integrated-c1-c2-c3",
            &req_b,
            &policy,
            100,
            &ext_orthogonal_change,
            1010,
            None,
        )
        .expect("run 2");
    assert_eq!(r2.status, ExecutionStatus::Completed);
    assert_eq!(r2.execution_mode, ExecutionMode::Real);
    assert!(
        r2.unit_outputs[&uid("u_c2")].cache_hit,
        "cambio ortogonal en noise_doc y distinto request_id no deben invalidar X0"
    );

    // 3. Cambio en dependencia RELEVANTE kb:rules -> invalida X0 y re-ejecuta C2 con r_v2
    let ext_relevant_change = BTreeMap::from([
        ("kb:rules".to_string(), "r_v2".to_string()),
        (
            "kb:noise_doc".to_string(),
            "noise_v999_irrelevant".to_string(),
        ),
    ]);
    let r3 = engine2
        .execute(
            "integrated-c1-c2-c3",
            &req_b,
            &policy,
            100,
            &ext_relevant_change,
            1020,
            None,
        )
        .expect("run 3");
    assert_eq!(r3.status, ExecutionStatus::Completed);
    assert!(!r3.unit_outputs[&uid("u_c2")].cache_hit);
    assert!(r3.unit_outputs[&uid("u_c2")].payload.contains("r_v2"));

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

struct FlippingToctouProvider {
    calls: AtomicUsize,
}

impl ExternalStateProvider for FlippingToctouProvider {
    fn observe(&self, dep_ids: &BTreeSet<String>) -> BTreeMap<String, String> {
        let n = self.calls.fetch_add(1, Ordering::SeqCst);
        let digest = if n == 0 { "v1" } else { "v2_changed_midflight" };
        dep_ids
            .iter()
            .map(|d| (d.clone(), digest.to_string()))
            .collect()
    }

    fn observe_all(&self) -> BTreeMap<String, String> {
        BTreeMap::from([("kb:doc1".to_string(), "v1".to_string())])
    }
}

fn build_sim_cache_manifest(skill_md: &[u8]) -> SkillManifest {
    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "sim-cache".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "simulada cacheable".to_string(),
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
        }],
        executors: vec![ManifestExecutor {
            executor: Executor {
                id: eid("x3_sim"),
                unit_id: uid("u1"),
                class: ExecutorClass::X3SmallLlm,
                description: "simulada".to_string(),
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
                model_id: "stub".to_string(),
                mode: ExecutionMode::Simulated,
                prompt_template: None,
            },
            artifacts: Vec::new(),
        }],
        cascades: Vec::new(),
        reuse_specs: vec![sample_reuse_spec(
            "x0_sim",
            "u1",
            "x3_sim",
            vec!["kb:doc1".to_string()],
            NetworkReusePolicy::PureSnapshotInference,
        )],
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    }
}

#[test]
fn toctou_detects_state_change_between_check_and_use_and_preserves_simulated_origin() {
    let skill_dir = temp_dir("toctou_sim_skill");
    let state_dir = temp_dir("toctou_sim_state");
    let skill_md = b"# TOCTOU + Simulated Skill\n";
    let manifest = build_sim_cache_manifest(skill_md);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new();
    llm.register_simulated(&uid("u1"), r#"{"ok":true,"sim":1}"#);
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        verifiers_ok(),
        vec![Box::new(llm)],
    );
    engine.register_skill(&skill_dir).expect("register");

    let policy = policy_local(false, BTreeSet::from([Effect::ReadTask, Effect::Network]));
    let req = SkillRequest {
        request_id: "req-s1".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: policy.principal_scope.clone(),
        raw_text: None,
    };
    let ext_v1 = BTreeMap::from([("kb:doc1".to_string(), "v1".to_string())]);

    // 1. Primera ejecución guarda salida Simulated
    let r1 = engine
        .execute("sim-cache", &req, &policy, 100, &ext_v1, 1000, None)
        .expect("r1");
    assert_eq!(r1.execution_mode, ExecutionMode::Simulated);

    // 2. Hit de caché DEBE conservar ExecutionMode::Simulated (nunca blanquear a Real/Replayed)
    let r2 = engine
        .execute("sim-cache", &req, &policy, 100, &ext_v1, 1010, None)
        .expect("r2");
    assert!(r2.unit_outputs[&uid("u1")].cache_hit);
    assert_eq!(r2.execution_mode, ExecutionMode::Simulated);

    // 3. Proveedor TOCTOU cambia estado entre Check y Use -> NO devuelve hit obsoleto, recalcula
    let flipping = FlippingToctouProvider {
        calls: AtomicUsize::new(0),
    };
    let r3 = engine
        .execute_with_provider("sim-cache", &req, &policy, 100, &flipping, 1020, None)
        .expect("r3");
    assert!(!r3.unit_outputs[&uid("u1")].cache_hit);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn docker_c1_runtime_runner_uses_real_skillc_run_cli_interface() {
    let runner = crate::engine::DockerC1RuntimeRunner {
        skillc_run_bin: PathBuf::from("skillc-run"),
        artifact_dir: PathBuf::from("data/raw/e1_c1/artifact/C1"),
        expect_manifest_sha256: Some("abc123".to_string()),
        timeout_secs: 120,
    };
    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "c1".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::Enforced,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    };
    let mex = ManifestExecutor {
        executor: Executor {
            id: eid("c1_x1"),
            unit_id: uid("u1"),
            class: ExecutorClass::X1Code,
            description: "c1".to_string(),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 10, 10, 0.0),
            context_plan: None,
        },
        adapter: ExecutorAdapterSpec::SkillProgramX1 {
            program_path: "program.json".to_string(),
            expect_manifest_sha256: None,
        },
        artifacts: Vec::new(),
    };
    let policy = policy_local(false, BTreeSet::from([Effect::ReadTask]));
    let req = SkillRequest {
        request_id: "r-c1".to_string(),
        input_json: serde_json::json!({"bus_1": 1979, "percent": 10}),
        files: BTreeMap::from([("network.json".to_string(), PathBuf::from("net.json"))]),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let input = UnitExecutionInput {
        skill_dir: Path::new("."),
        unit: &unit,
        manifest_executor: &mex,
        request: &req,
        semantic_request_sha256: "sem",
        context: MaterializedContext {
            plan_id: None,
            included_inputs: req.input_json.clone(),
            included_external_state: BTreeMap::new(),
            included_upstream: BTreeMap::new(),
            omitted_keys: Vec::new(),
        },
        policy: &policy,
    };

    let args = runner.build_cli_args(Path::new("/tmp/out"), None, &input);
    assert!(args.contains(&"--artifact".to_string()));
    assert!(args.contains(&"--out".to_string()));
    assert!(args.contains(&"--input".to_string()));
    assert!(args.contains(&"network.json=net.json".to_string()));
    assert!(args.contains(&"--param".to_string()));
    assert!(args.contains(&"bus_1=1979".to_string()));
    assert!(args.contains(&"--expect-manifest".to_string()));
    assert!(!args.contains(&"--skill-id".to_string()));
}

#[test]
fn cache_aborts_store_when_state_drifts_during_execution() {
    let skill_dir = temp_dir("drift_skill");
    let state_dir = temp_dir("drift_state");
    let skill_md = b"# Drift Skill\n";
    let manifest = build_sim_cache_manifest(skill_md);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut llm = LlmAdapter::new();
    llm.register_simulated(&uid("u1"), r#"{"ok":true,"sim":1}"#);
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        verifiers_ok(),
        vec![Box::new(llm)],
    );
    engine.register_skill(&skill_dir).expect("register");

    let policy = policy_local(false, BTreeSet::from([Effect::ReadTask, Effect::Network]));
    let req = SkillRequest {
        request_id: "req-drift".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: policy.principal_scope.clone(),
        raw_text: None,
    };

    let flipping = FlippingToctouProvider {
        calls: AtomicUsize::new(0),
    };
    let res = engine
        .execute_with_provider("sim-cache", &req, &policy, 100, &flipping, 1000, None)
        .expect("exec");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert!(
        res.record
            .explanation
            .contains("x0_cache_store_aborted_state_drifted"),
        "debe abortar almacenamiento si cambió el estado durante la ejecución: {}",
        res.record.explanation
    );
    let state = StateStore::new(&state_dir).load().expect("load state");
    assert_eq!(state.caches["sim-cache"].len(), 0);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

#[test]
fn subprocess_timeout_handles_large_stdout_and_ignored_stdin_without_deadlock() {
    let dir = temp_dir("pipe_flood_timeout");
    let script =
        "import sys, time\nsys.stdout.write('A' * 150000)\nsys.stdout.flush()\ntime.sleep(5)\n";
    fs::write(dir.join("flood.py"), script).expect("write flood.py");

    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "flood".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    };
    let mex = ManifestExecutor {
        executor: Executor {
            id: eid("x1_flood"),
            unit_id: uid("u1"),
            class: ExecutorClass::X1Code,
            description: "flood".to_string(),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.0),
            context_plan: None,
        },
        adapter: ExecutorAdapterSpec::Subprocess {
            command: "python3".to_string(),
            args: vec!["flood.py".to_string()],
            requires_isolation: false,
        },
        artifacts: vec![ArtifactRef {
            path: "flood.py".to_string(),
            sha256: sha256::hex(script.as_bytes()),
        }],
    };
    let policy = policy_local(true, BTreeSet::from([Effect::ReadTask]));
    let req = SkillRequest {
        request_id: "r-flood".to_string(),
        input_json: serde_json::json!({"big": "B".repeat(100_000)}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let adapter = SubprocessAdapter::new().with_timeout_ms(200);
    let input = UnitExecutionInput {
        skill_dir: &dir,
        unit: &unit,
        manifest_executor: &mex,
        request: &req,
        semantic_request_sha256: "sem",
        context: MaterializedContext {
            plan_id: None,
            included_inputs: req.input_json.clone(),
            included_external_state: BTreeMap::new(),
            included_upstream: BTreeMap::new(),
            omitted_keys: Vec::new(),
        },
        policy: &policy,
    };
    let err = adapter
        .execute(&input)
        .expect_err("debe expirar sin interbloqueo de tuberías");
    assert!(matches!(err, AdapterError::Timeout(_)));

    let _ = fs::remove_dir_all(&dir);
}

#[test]
#[allow(clippy::too_many_lines)]
fn strict_replay_rejects_mismatched_scope_and_context_and_accepts_exact_binding() {
    let mut llm = LlmAdapter::new();
    let scope_a = BTreeMap::from([("tenant".to_string(), "A".to_string())]);
    let scope_b = BTreeMap::from([("tenant".to_string(), "B".to_string())]);
    let ctx_1 = MaterializedContext {
        plan_id: Some("plan_v1".to_string()),
        included_inputs: serde_json::json!({"q": "x"}),
        included_external_state: BTreeMap::from([("kb:rules".to_string(), "r1".to_string())]),
        included_upstream: BTreeMap::new(),
        omitted_keys: Vec::new(),
    };
    let ctx_2 = MaterializedContext {
        included_external_state: BTreeMap::from([("kb:rules".to_string(), "r2".to_string())]),
        ..ctx_1.clone()
    };
    let ctx_1_sha = crate::engine::materialized_context_sha256(&ctx_1);
    let ctx_2_sha = crate::engine::materialized_context_sha256(&ctx_2);
    assert_ne!(ctx_1_sha, ctx_2_sha);

    llm.register_replay_strict(
        &uid("u1"),
        &eid("x3"),
        "v1",
        "sem_hash_1",
        &ctx_1_sha,
        &scope_a,
        r#"{"ok":true}"#,
        100,
        0.004,
    );

    let unit = ExecutionUnit {
        id: uid("u1"),
        description: "u1".to_string(),
        depends_on: Vec::new(),
        contract: ExecutionContract {
            allowed_effects: BTreeSet::from([Effect::ReadTask]),
            required_enforcement: EffectEnforcement::ObservedOnly,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    };
    let mex = ManifestExecutor {
        executor: Executor {
            id: eid("x3"),
            unit_id: uid("u1"),
            class: ExecutorClass::X3SmallLlm,
            description: "x3".to_string(),
            output_tags: BTreeSet::new(),
            required_upstream_tags: BTreeSet::new(),
            profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 98, 100, 0.004),
            context_plan: None,
        },
        adapter: ExecutorAdapterSpec::Llm {
            model_id: "haiku".to_string(),
            mode: ExecutionMode::Replayed,
            prompt_template: None,
        },
        artifacts: Vec::new(),
    };
    let policy_a = RuntimePolicy {
        principal_scope: scope_a,
        ..policy_local(false, BTreeSet::from([Effect::ReadTask]))
    };
    let policy_b = RuntimePolicy {
        principal_scope: scope_b,
        ..policy_local(false, BTreeSet::from([Effect::ReadTask]))
    };
    let req = SkillRequest {
        request_id: "r1".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    // Contexto 1 + scope A -> OK
    let ok_in = UnitExecutionInput {
        skill_dir: Path::new("."),
        unit: &unit,
        manifest_executor: &mex,
        request: &req,
        semantic_request_sha256: "sem_hash_1",
        context: ctx_1.clone(),
        policy: &policy_a,
    };
    assert!(llm.execute(&ok_in).is_ok());

    // Mismo plan_id pero distinto contexto materializado -> rechazado (Unavailable)
    let bad_ctx_in = UnitExecutionInput {
        context: ctx_2,
        ..ok_in
    };
    assert!(matches!(
        llm.execute(&bad_ctx_in),
        Err(AdapterError::Unavailable(_))
    ));

    // Distinto principal_scope -> rechazado (Unavailable)
    let bad_scope_in = UnitExecutionInput {
        context: ctx_1,
        policy: &policy_b,
        ..bad_ctx_in
    };
    assert!(matches!(
        llm.execute(&bad_scope_in),
        Err(AdapterError::Unavailable(_))
    ));
}

#[test]
fn invalidate_cache_blocks_under_active_execution_lock_and_recursive_audit_catches_subdir_write() {
    let skill_dir = temp_dir("c406_audit_skill");
    let state_dir = temp_dir("c406_audit_state");
    let skill_md = b"# Subdir Write Audit\n";
    let script = "import os\nos.makedirs('nested', exist_ok=True)\nopen('nested/leaked.txt', 'w').write('x')\nprint('{\"ok\":true}')\n";
    fs::write(skill_dir.join("leak.py"), script).expect("write leak.py");

    let manifest = SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "leak-skill".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "c4-domain".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u1"),
            description: "solo lectura".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask]),
                required_enforcement: EffectEnforcement::ObservedOnly,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        }],
        executors: vec![ManifestExecutor {
            executor: Executor {
                id: eid("x1_leak"),
                unit_id: uid("u1"),
                class: ExecutorClass::X1Code,
                description: "escribe en subdirectorio sin permiso".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: profile_measured(BTreeSet::from([Effect::ReadTask]), 99, 100, 0.0),
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::Subprocess {
                command: "python3".to_string(),
                args: vec!["leak.py".to_string()],
                requires_isolation: false,
            },
            artifacts: vec![ArtifactRef {
                path: "leak.py".to_string(),
                sha256: sha256::hex(script.as_bytes()),
            }],
        }],
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["json_ok".to_string()],
        default_constraints: default_constraints(),
    };
    write_skill(&skill_dir, &manifest, skill_md);

    let store = StateStore::new(&state_dir);
    let engine = SkillEngine::new(store.clone(), verifiers_ok());
    engine.register_skill(&skill_dir).expect("register");

    // 1. Mientras existe un bloqueo de ejecución activo, invalidate_cache debe rechazarse (Locked)
    let active_lock = store
        .acquire_execution_lock("leak-skill")
        .expect("acquire exec lock");
    let inv_err = engine
        .invalidate_cache(
            Some("leak-skill"),
            &crate::reuse::ChangeEvent::SourceStructureChanged {
                source: "kb".to_string(),
            },
        )
        .expect_err("no debe invalidar concurrentemente durante ejecución activa");
    assert!(matches!(
        inv_err,
        crate::engine::EngineError::State(crate::state::StateError::Locked(_))
    ));
    drop(active_lock);

    // 2. La auditoría recursiva detecta nested/leaked.txt y promueve estado a EffectsViolation
    let policy = policy_local(true, BTreeSet::from([Effect::ReadTask]));
    let req = SkillRequest {
        request_id: "r-leak".to_string(),
        input_json: serde_json::json!({}),
        files: BTreeMap::new(),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };
    let res1 = engine
        .execute("leak-skill", &req, &policy, 10, &BTreeMap::new(), 500, None)
        .expect("exec 1");
    assert_eq!(res1.status, ExecutionStatus::EffectsViolation);
    assert_ne!(res1.record.effects_audit.violations.len(), 0);

    // 3. Dos ejecuciones en el mismo segundo producen run_id distintos
    let res2 = engine
        .execute("leak-skill", &req, &policy, 10, &BTreeMap::new(), 500, None)
        .expect("exec 2");
    assert_ne!(res1.record.run_id, res2.record.run_id);

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}

fn build_c1_live_manifest(skill_md: &[u8], prog_bytes: &[u8]) -> SkillManifest {
    SkillManifest {
        manifest_version: MANIFEST_VERSION.to_string(),
        skill_id: "energy-market-pricing-c1".to_string(),
        origin: ManifestOrigin::Manual,
        skill_md_sha256: sha256::hex(skill_md),
        validity_domain: "energy-market-pricing".to_string(),
        units: vec![ExecutionUnit {
            id: uid("u_c1"),
            description: "DC-OPF contrafactual C1 aislado en Docker".to_string(),
            depends_on: Vec::new(),
            contract: ExecutionContract {
                allowed_effects: BTreeSet::from([Effect::ReadTask, Effect::WriteOutput]),
                required_enforcement: EffectEnforcement::Enforced,
                min_quality: None,
                min_coverage: None,
            },
            info_completeness: DependencyCompleteness::Unknown,
            info_dependencies: Vec::new(),
        }],
        executors: vec![ManifestExecutor {
            executor: Executor {
                id: eid("x1_c1_docker"),
                unit_id: uid("u_c1"),
                class: ExecutorClass::X1Code,
                description: "SkillProgram congelado C1 vía skillc-run + Docker".to_string(),
                output_tags: BTreeSet::new(),
                required_upstream_tags: BTreeSet::new(),
                profile: ExecutorProfile {
                    origin: ProfileOrigin::Measured,
                    provenance: "e1_c1_holdout".to_string(),
                    version: "c1-v1".to_string(),
                    validity_domain: "energy-market-pricing".to_string(),
                    quality: ReliabilityEvidence::Empirical(SampleEstimate {
                        successes: 9,
                        trials: 9,
                    }),
                    coverage: ReliabilityEvidence::Empirical(SampleEstimate {
                        successes: 9,
                        trials: 9,
                    }),
                    cost: CostModel {
                        build_usd: 0.0,
                        exec_usd: 0.0,
                        verify_usd: 0.0,
                    },
                    latency_p50_ms: 4000,
                    latency_p95_ms: 10000,
                    effects_potential: BTreeSet::from([Effect::ReadTask, Effect::WriteOutput]),
                    effect_enforcement: EffectEnforcement::Enforced,
                },
                context_plan: None,
            },
            adapter: ExecutorAdapterSpec::SkillProgramX1 {
                program_path: "program.json".to_string(),
                expect_manifest_sha256: None,
            },
            artifacts: vec![ArtifactRef {
                path: "program.json".to_string(),
                sha256: sha256::hex(prog_bytes),
            }],
        }],
        cascades: Vec::new(),
        reuse_specs: Vec::new(),
        requested_verifiers: vec!["c1_report_json".to_string()],
        default_constraints: DefaultConstraints {
            min_quality: 0.65,
            min_coverage: 0.65,
            max_latency_p95_ms: Some(30_000),
            confidence_z: 1.96,
        },
    }
}

#[test]
#[ignore = "requiere Docker local, target/release/skillc-run y el paquete congelado data/raw/e1_c1/artifact/C1"]
fn c404_real_frozen_c1_artifact_via_docker_skillc_run() {
    let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let bin_name = if cfg!(windows) {
        "skillc-run.exe"
    } else {
        "skillc-run"
    };
    let skillc_run_bin = root.join("target").join("release").join(bin_name);
    let artifact_dir = root.join("data/raw/e1_c1/artifact/C1");
    let net_path = root.join("data/raw/e1_c1/cases/dev/D01/network.json");
    let manifest_bytes = fs::read(root.join("experiments/e1_c1/results/artifact/C1/manifest.json"))
        .expect("leer manifest C1");
    let expect_manifest_sha256 = sha256::hex(&manifest_bytes);

    let skill_dir = temp_dir("c1_docker_live");
    let state_dir = temp_dir("c1_docker_state");
    let skill_md = b"# C1 Frozen Energy Market Pricing\n";
    let prog_bytes = fs::read(artifact_dir.join("program.json")).expect("leer program.json");
    fs::write(skill_dir.join("program.json"), &prog_bytes).expect("copiar program.json");

    let manifest = build_c1_live_manifest(skill_md, &prog_bytes);
    write_skill(&skill_dir, &manifest, skill_md);

    let mut vreg = RuntimeVerifierRegistry::default();
    vreg.register("c1_report_json", |p| {
        let v: serde_json::Value =
            serde_json::from_str(p).map_err(|e| format!("JSON inválido: {e}"))?;
        if v.get("impact_analysis").is_some() {
            Ok(())
        } else {
            Err("falta impact_analysis en report.json".to_string())
        }
    })
    .expect("reg verifier");

    let runner = crate::engine::DockerC1RuntimeRunner {
        skillc_run_bin,
        artifact_dir,
        expect_manifest_sha256: Some(expect_manifest_sha256),
        timeout_secs: 120,
    };
    let engine = SkillEngine::with_adapters(
        StateStore::new(&state_dir),
        vreg,
        vec![Box::new(SkillProgramAdapter::with_runner(Box::new(runner)))],
    );
    engine.register_skill(&skill_dir).expect("register C1");

    let policy = RuntimePolicy {
        granted_effects: BTreeSet::from([Effect::ReadTask, Effect::WriteOutput]),
        authorized_verifiers: BTreeSet::from(["c1_report_json".to_string()]),
        isolation: IsolationCapability::ContainerIsolated,
        allow_unisolated_subprocess: false,
        principal_scope: BTreeMap::new(),
    };
    let req = SkillRequest {
        request_id: "c1-d01-live".to_string(),
        input_json: serde_json::json!({
            "bus_1": 64,
            "bus_2": 1501,
            "percent": 20
        }),
        files: BTreeMap::from([("network.json".to_string(), net_path)]),
        principal_scope: BTreeMap::new(),
        raw_text: None,
    };

    let res = engine
        .execute(
            "energy-market-pricing-c1",
            &req,
            &policy,
            10,
            &BTreeMap::new(),
            1000,
            None,
        )
        .expect("ejecución C1 real en Docker");
    assert_eq!(res.status, ExecutionStatus::Completed);
    assert_eq!(res.execution_mode, ExecutionMode::Real);
    assert_eq!(
        res.record.effects_audit.enforcement_level,
        EffectEnforcement::Enforced
    );
    assert_eq!(res.record.effects_audit.violations.len(), 0);
    assert!(
        res.unit_outputs[&uid("u_c1")]
            .payload
            .contains("congestion_relieved")
    );

    let _ = fs::remove_dir_all(&skill_dir);
    let _ = fs::remove_dir_all(&state_dir);
}
