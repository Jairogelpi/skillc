//! Validación algorítmica del Capability Registry y Strategy Optimizer (C2.02.04).
//!
//! Todos los problemas son sintéticos e independientes del dominio. Comprueban los 11 criterios
//! congelados en `docs/research/C2.02-preregistration.md`.

use std::collections::BTreeSet;

use crate::optimizer::{
    CascadeSpec, Decision, InteractionPenalty, OptimizationOutcome, OptimizationProblem,
    RejectionReason, UnitStrategy, optimize, optimize_exhaustive,
};
use crate::registry::{
    CapabilityRegistry, CostModel, Effect, EffectEnforcement, ExecutionContract, ExecutionUnit,
    Executor, ExecutorClass, ExecutorId, ExecutorProfile, ProfileOrigin, RegistryError,
    ReliabilityEvidence, SampleEstimate, UnitId,
};

fn uid(s: &str) -> UnitId {
    UnitId::new(s).expect("valid unit id")
}

fn eid(s: &str) -> ExecutorId {
    ExecutorId::new(s).expect("valid executor id")
}

fn effects(list: &[Effect]) -> BTreeSet<Effect> {
    list.iter().copied().collect()
}

fn tags(list: &[&str]) -> BTreeSet<String> {
    list.iter().map(|s| (*s).to_string()).collect()
}

#[allow(clippy::too_many_arguments)]
fn make_exec(
    id: &str,
    unit: &str,
    class: ExecutorClass,
    q_ok: u64,
    q_n: u64,
    cov_ok: u64,
    cov_n: u64,
    build_usd: f64,
    exec_usd: f64,
    verify_usd: f64,
    lat_p95: u64,
    eff: &[Effect],
    enf: EffectEnforcement,
) -> Executor {
    Executor {
        id: eid(id),
        unit_id: uid(unit),
        class,
        description: format!("synthetic executor {id}"),
        output_tags: BTreeSet::new(),
        required_upstream_tags: BTreeSet::new(),
        profile: ExecutorProfile {
            origin: ProfileOrigin::Synthetic,
            provenance: "c2.02.04-synthetic".to_string(),
            version: "1.0.0".to_string(),
            validity_domain: "synthetic-bench".to_string(),
            quality: ReliabilityEvidence::Empirical(
                SampleEstimate::new(q_ok, q_n).expect("valid quality"),
            ),
            coverage: ReliabilityEvidence::Empirical(
                SampleEstimate::new(cov_ok, cov_n).expect("valid coverage"),
            ),
            cost: CostModel {
                build_usd,
                exec_usd,
                verify_usd,
            },
            latency_p50_ms: lat_p95 / 2,
            latency_p95_ms: lat_p95,
            effects_potential: effects(eff),
            effect_enforcement: enf,
        },
        context_plan: None,
    }
}

fn base_unit(id: &str, deps: &[&str], allowed: &[Effect], enf: EffectEnforcement) -> ExecutionUnit {
    ExecutionUnit {
        id: uid(id),
        description: format!("unit {id}"),
        depends_on: deps.iter().map(|d| uid(d)).collect(),
        contract: ExecutionContract {
            allowed_effects: effects(allowed),
            required_enforcement: enf,
            min_quality: None,
            min_coverage: None,
        },
        info_completeness: crate::reuse::DependencyCompleteness::Unknown,
        info_dependencies: Vec::new(),
    }
}

/// Criterio 1: elige `X1Code` cuando cumple el contrato a menor coste.
#[test]
fn selects_deterministic_code_when_optimal() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask, Effect::WriteOutput],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "x1_det",
        "u1",
        ExecutorClass::X1Code,
        995,
        1000,
        1000,
        1000,
        0.50,
        0.0001,
        0.0,
        20,
        &[Effect::ReadTask, Effect::WriteOutput],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "x4_llm",
        "u1",
        ExecutorClass::X4LargeLlm,
        990,
        1000,
        1000,
        1000,
        0.0,
        0.025,
        0.0,
        800,
        &[Effect::ReadTask, Effect::WriteOutput],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 1000,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar x1_det");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x1_det")
        })
    );
    assert!((plan.cost.total_usd - 0.60).abs() < 1e-9);
}

/// Criterio 2: elige `X3SmallLlm` cuando cumple el contrato y cuesta menos que `X4LargeLlm`.
#[test]
fn selects_small_llm_over_large_llm_when_admissible() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::ObservedOnly,
    ))
    .unwrap();
    // X2 no llega al 95% conservador.
    reg.register_executor(make_exec(
        "x2_local",
        "u1",
        ExecutorClass::X2LocalModel,
        910,
        1000,
        1000,
        1000,
        0.20,
        0.0005,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // X3 sí supera 95% conservador (975/1000 -> Wilson ~0.963).
    reg.register_executor(make_exec(
        "x3_small",
        "u1",
        ExecutorClass::X3SmallLlm,
        975,
        1000,
        1000,
        1000,
        0.05,
        0.003,
        0.0,
        150,
        &[Effect::ReadTask],
        EffectEnforcement::ObservedOnly,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "x4_large",
        "u1",
        ExecutorClass::X4LargeLlm,
        992,
        1000,
        1000,
        1000,
        0.05,
        0.025,
        0.0,
        600,
        &[Effect::ReadTask],
        EffectEnforcement::ObservedOnly,
    ))
    .unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 1000,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar x3_small");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x3_small")
        })
    );
    assert!(
        out.rejected_candidates
            .iter()
            .any(|r| r.candidate_label == "single:x2_local")
    );
}

fn build_invalid_executors_registry() -> CapabilityRegistry {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    let specs = [
        (
            "bad_effect",
            ExecutorClass::X1Code,
            1000,
            10,
            &[Effect::ReadTask, Effect::Network][..],
            EffectEnforcement::Enforced,
        ),
        (
            "bad_enforcement",
            ExecutorClass::X5Agent,
            1000,
            10,
            &[Effect::ReadTask][..],
            EffectEnforcement::ObservedOnly,
        ),
        (
            "bad_coverage",
            ExecutorClass::X2LocalModel,
            600,
            10,
            &[Effect::ReadTask][..],
            EffectEnforcement::Enforced,
        ),
        (
            "bad_latency",
            ExecutorClass::X4LargeLlm,
            1000,
            5000,
            &[Effect::ReadTask][..],
            EffectEnforcement::Enforced,
        ),
    ];
    for (name, class, cov_ok, lat, eff, enf) in specs {
        reg.register_executor(make_exec(
            name, "u1", class, 1000, 1000, cov_ok, 1000, 0.0, 0.0001, 0.0, lat, eff, enf,
        ))
        .unwrap();
    }
    reg.register_executor(make_exec(
        "valid_exec",
        "u1",
        ExecutorClass::X3SmallLlm,
        990,
        1000,
        995,
        1000,
        0.10,
        0.01,
        0.0,
        200,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg
}

/// Criterio 3: descarta el 100 % de ejecutores que violan efectos, cumplimiento, latencia o cobertura.
#[test]
fn rejects_all_constraint_violations_and_explains_reasons() {
    let reg = build_invalid_executors_registry();
    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: Some(1000),
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar valid_exec");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("valid_exec")
        })
    );
    assert_eq!(out.rejected_candidates.len(), 4);
    assert!(out.rejected_candidates.iter().any(|r| {
        r.candidate_label == "single:bad_effect"
            && r.reasons
                .iter()
                .any(|x| matches!(x, RejectionReason::ForbiddenEffects { .. }))
    }));
    assert!(out.rejected_candidates.iter().any(|r| {
        r.candidate_label == "single:bad_enforcement"
            && r.reasons
                .iter()
                .any(|x| matches!(x, RejectionReason::InsufficientEnforcement { .. }))
    }));
}

/// Criterio 4: selecciona una cascada cuando bate a todos los ejecutores individuales.
#[test]
fn selects_cascade_when_cheaper_than_all_single_executors() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    // Primario barato pero calidad global insuficiente por sí solo (85%).
    reg.register_executor(make_exec(
        "x2_fast",
        "u1",
        ExecutorClass::X2LocalModel,
        850,
        1000,
        1000,
        1000,
        0.20,
        0.0005,
        0.0,
        15,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // Respaldo caro pero de muy alta calidad (99.5%).
    reg.register_executor(make_exec(
        "x4_strong",
        "u1",
        ExecutorClass::X4LargeLlm,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.030,
        0.0,
        500,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let cascade = CascadeSpec {
        id: "c_x2_x4".to_string(),
        unit_id: uid("u1"),
        primary: eid("x2_fast"),
        fallback: eid("x4_strong"),
        guard_build_usd: 0.10,
        guard_exec_usd: 0.0001,
        guard_latency_p95_ms: 5,
        guard_effects: BTreeSet::new(),
        guard_enforcement: EffectEnforcement::Enforced,
        // Escala 150 de 1000 casos (~15%, Wilson upper ~17.3%).
        escalations: SampleEstimate::new(150, 1000).unwrap(),
        // En los 850 casos no escalados, acierta 842 (~99.1%, Wilson lower ~98.1%).
        direct_quality: SampleEstimate::new(842, 850).unwrap(),
        direct_coverage: SampleEstimate::new(850, 850).unwrap(),
        // En los 150 casos difíciles escalados, el respaldo acierta 148 (~98.7%).
        fallback_quality_on_escalated: SampleEstimate::new(148, 150).unwrap(),
        fallback_coverage_on_escalated: SampleEstimate::new(150, 150).unwrap(),
    };

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 1000,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![cascade],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar la cascada");
    };
    assert!(matches!(
        plan.strategy.get(&uid("u1")),
        Some(UnitStrategy::Cascade { cascade_id, .. }) if cascade_id == "c_x2_x4"
    ));
    // Coste de cascada (~6.1 USD) << coste de x4_strong solo (30 USD).
    assert!(plan.cost.total_usd < 10.0);
}

/// Criterio 5: la estrategia óptima cambia al variar el horizonte de amortización N.
#[test]
fn optimal_strategy_shifts_with_amortization_horizon() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // Código compilado: construcción cara ($2.00), ejecución casi gratis ($0.0001).
    reg.register_executor(make_exec(
        "x1_compiled",
        "u1",
        ExecutorClass::X1Code,
        995,
        1000,
        1000,
        1000,
        2.00,
        0.0001,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // LLM pequeño: construcción $0.00, ejecución $0.05.
    reg.register_executor(make_exec(
        "x3_llm",
        "u1",
        ExecutorClass::X3SmallLlm,
        990,
        1000,
        1000,
        1000,
        0.0,
        0.05,
        0.0,
        200,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let mut problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 10,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    // En N=10: X3 cuesta $0.50 vs X1 $2.001 -> elige X3.
    let Decision::Selected(plan_small) = optimize(&reg, &problem).unwrap().decision else {
        panic!("esperado Selected en N=10");
    };
    assert_eq!(
        plan_small.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x3_llm")
        })
    );

    // En N=1000: X1 cuesta $2.10 vs X3 $50.00 -> cambia a X1.
    problem.horizon = 1000;
    let Decision::Selected(plan_large) = optimize(&reg, &problem).unwrap().decision else {
        panic!("esperado Selected en N=1000");
    };
    assert_eq!(
        plan_large.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x1_compiled")
        })
    );
}

/// Criterio 6: incertidumbre estadística — 3/3 (100% bruto, n=3) se rechaza frente a 490/500.
#[test]
fn conservative_wilson_bound_rejects_small_sample_perfect_score() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "tiny_sample",
        "u1",
        ExecutorClass::X1Code,
        3,
        3,
        3,
        3,
        0.0,
        0.0001,
        0.0,
        5,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "well_measured",
        "u1",
        ExecutorClass::X3SmallLlm,
        490,
        500,
        498,
        500,
        0.0,
        0.01,
        0.0,
        100,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar well_measured");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("well_measured")
        })
    );
    assert!(
        out.rejected_candidates
            .iter()
            .any(|r| r.candidate_label == "single:tiny_sample")
    );
}

/// Criterio 7: abstención explícita cuando ninguna estrategia es admisible; X5 no se admite por defecto.
#[test]
fn abstains_explicitly_when_no_admissible_strategy_exists() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // X5 con 0 muestras y sin cumplimiento garantizado no puede ser aceptado automáticamente.
    reg.register_executor(make_exec(
        "x5_unverified",
        "u1",
        ExecutorClass::X5Agent,
        0,
        0,
        0,
        0,
        0.0,
        0.50,
        0.0,
        1000,
        &[Effect::ReadTask],
        EffectEnforcement::Unverified,
    ))
    .unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 50,
        min_quality: 0.90,
        min_coverage: 0.90,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Abstain(report) = out.decision else {
        panic!("debería abstenerse");
    };
    assert_eq!(report.units_without_admissible_candidates, vec![uid("u1")]);
}

/// Criterio 8: DAG con penalización de interacción aguas arriba→abajo y etiquetas;
/// supera a una selección voraz por unidad.
#[test]
fn global_optimizer_accounts_for_upstream_downstream_interaction_and_tags() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_unit(base_unit(
        "u2",
        &["u1"],
        &[Effect::WriteOutput],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    // u1_cheap ahorra $0.005/run en u1, pero provoca $0.040/run de reparación en u2_fast.
    let mut u1_cheap = make_exec(
        "u1_cheap",
        "u1",
        ExecutorClass::X2LocalModel,
        990,
        1000,
        1000,
        1000,
        0.0,
        0.005,
        0.0,
        20,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    );
    u1_cheap.output_tags = tags(&["structured"]);
    reg.register_executor(u1_cheap).unwrap();

    let mut u1_clean = make_exec(
        "u1_clean",
        "u1",
        ExecutorClass::X3SmallLlm,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.010,
        0.0,
        80,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    );
    u1_clean.output_tags = tags(&["structured"]);
    reg.register_executor(u1_clean).unwrap();

    let mut u2_fast = make_exec(
        "u2_fast",
        "u2",
        ExecutorClass::X1Code,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.002,
        0.0,
        10,
        &[Effect::WriteOutput],
        EffectEnforcement::Enforced,
    );
    u2_fast.required_upstream_tags = tags(&["structured"]);
    reg.register_executor(u2_fast).unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1"), uid("u2")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![InteractionPenalty {
            upstream_unit: uid("u1"),
            upstream_executor: eid("u1_cheap"),
            downstream_unit: uid("u2"),
            downstream_executor: eid("u2_fast"),
            extra_exec_usd: 0.040,
            reason: "upstream noisy output triggers downstream repair".to_string(),
        }],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería seleccionar (u1_clean, u2_fast)");
    };
    // Voraz elegiría u1_cheap ($0.50 + $0.20 + $4.00 = $4.70); óptimo global es u1_clean ($1.00 + $0.20 = $1.20).
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("u1_clean")
        })
    );
    assert!((plan.cost.total_usd - 1.20).abs() < 1e-9);
    assert!((plan.cost.interaction_usd - 0.0).abs() < 1e-9);
}

/// Valida que el registro rechaza ciclos en el DAG.
#[test]
fn registry_rejects_cyclic_dependencies() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit("a", &["b"], &[], EffectEnforcement::Unverified))
        .unwrap();
    reg.register_unit(base_unit("b", &["a"], &[], EffectEnforcement::Unverified))
        .unwrap();
    assert!(matches!(
        reg.topological_order(),
        Err(RegistryError::CyclicDependency(_))
    ));
}

/// Generador LCG determinista simple (sin dependencias externas) para pruebas reproducibles.
struct Lcg(u64);

impl Lcg {
    fn next_u64(&mut self) -> u64 {
        self.0 = self
            .0
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1);
        self.0
    }

    fn range(&mut self, max: u64) -> u64 {
        self.next_u64() % max
    }
}

#[allow(clippy::cast_precision_loss)]
fn generate_synthetic_case(rng: &mut Lcg, case: u64) -> (CapabilityRegistry, OptimizationProblem) {
    let mut reg = CapabilityRegistry::new();
    let n_units = 3 + usize::try_from(rng.range(3)).unwrap();
    let mut unit_ids = Vec::with_capacity(n_units);

    for i in 0..n_units {
        let name = format!("u{i}");
        let deps: Vec<String> = if i == 0 {
            vec![]
        } else {
            vec![format!("u{}", rng.range(i as u64))]
        };
        let dep_refs: Vec<&str> = deps.iter().map(String::as_str).collect();
        reg.register_unit(base_unit(
            &name,
            &dep_refs,
            &[Effect::ReadTask, Effect::WriteOutput],
            EffectEnforcement::ObservedOnly,
        ))
        .unwrap();
        unit_ids.push(uid(&name));

        let n_execs = 2 + usize::try_from(rng.range(3)).unwrap();
        for j in 0..n_execs {
            let eff = if rng.range(10) == 0 {
                vec![Effect::ReadTask, Effect::Network]
            } else {
                vec![Effect::ReadTask]
            };
            let enf = if rng.range(12) == 0 {
                EffectEnforcement::Unverified
            } else {
                EffectEnforcement::Enforced
            };
            reg.register_executor(make_exec(
                &format!("e_{i}_{j}"),
                &name,
                ExecutorClass::X3SmallLlm,
                920 + rng.range(80),
                1000,
                950 + rng.range(51),
                1000,
                (rng.range(50) as f64) * 0.05,
                (1 + rng.range(40)) as f64 * 0.001,
                (rng.range(10) as f64) * 0.0005,
                10 + rng.range(400),
                &eff,
                enf,
            ))
            .unwrap();
        }
    }

    let problem = OptimizationProblem {
        units: unit_ids,
        horizon: 10 + rng.range(500),
        min_quality: 0.70 + (rng.range(20) as f64) * 0.01,
        min_coverage: 0.80,
        max_latency_p95_ms: if rng.range(3) == 0 { Some(900) } else { None },
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![CascadeSpec {
            id: format!("cas_{case}"),
            unit_id: uid("u0"),
            primary: eid("e_0_0"),
            fallback: eid("e_0_1"),
            guard_build_usd: 0.05,
            guard_exec_usd: 0.0002,
            guard_latency_p95_ms: 5,
            guard_effects: BTreeSet::new(),
            guard_enforcement: EffectEnforcement::Enforced,
            escalations: SampleEstimate::new(100 + rng.range(200), 1000).unwrap(),
            direct_quality: SampleEstimate::new(970 + rng.range(30), 1000).unwrap(),
            direct_coverage: SampleEstimate::new(990 + rng.range(11), 1000).unwrap(),
            fallback_quality_on_escalated: SampleEstimate::new(180 + rng.range(20), 200).unwrap(),
            fallback_coverage_on_escalated: SampleEstimate::new(195 + rng.range(6), 200).unwrap(),
        }],
        reuse_specs: vec![],
        interactions: vec![InteractionPenalty {
            upstream_unit: uid("u0"),
            upstream_executor: eid("e_0_0"),
            downstream_unit: uid("u1"),
            downstream_executor: eid("e_1_0"),
            extra_exec_usd: (rng.range(20) as f64) * 0.002,
            reason: "synthetic interaction".to_string(),
        }],
    };
    (reg, problem)
}

/// Criterio 9: en 50 problemas sintéticos aleatorios multi-unidad con cascadas e interacciones,
/// Branch-and-Bound coincide al 100 % (50/50) con la enumeración exhaustiva.
#[test]
fn branch_and_bound_matches_exhaustive_on_50_synthetic_problems() {
    let mut rng = Lcg(20_261_208);

    for case in 0..50u64 {
        let (reg, problem) = generate_synthetic_case(&mut rng, case);
        let bb = optimize(&reg, &problem).unwrap();
        let ex = optimize_exhaustive(&reg, &problem).unwrap();

        match (&bb.decision, &ex.decision) {
            (Decision::Selected(pb), Decision::Selected(pe)) => {
                assert!(
                    (pb.cost.total_usd - pe.cost.total_usd).abs() < 1e-9,
                    "caso {case}: coste B&B ({}) != exhaustivo ({})",
                    pb.cost.total_usd,
                    pe.cost.total_usd
                );
                assert_eq!(pb.strategy, pe.strategy, "caso {case}: estrategia distinta");
            }
            (Decision::Abstain(_), Decision::Abstain(_)) => {}
            _ => panic!("caso {case}: B&B y exhaustivo discrepan en Selected vs Abstain"),
        }
    }
}

/// Comprueba la serialización JSON de ida y vuelta del registro y del resultado del optimizador.
#[test]
fn registry_and_outcome_roundtrip_json() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "e1",
        "u1",
        ExecutorClass::X1Code,
        990,
        1000,
        1000,
        1000,
        0.1,
        0.001,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let reg_json = serde_json::to_string(&reg).unwrap();
    let reg_back: CapabilityRegistry = serde_json::from_str(&reg_json).unwrap();
    assert_eq!(reg, reg_back);

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };
    let outcome = optimize(&reg, &problem).unwrap();
    let out_json = serde_json::to_string(&outcome).unwrap();
    let out_back: OptimizationOutcome = serde_json::from_str(&out_json).unwrap();
    assert_eq!(outcome.rejected_candidates, out_back.rejected_candidates);
    assert_eq!(outcome.uncertainty_notes, out_back.uncertainty_notes);
    match (&outcome.decision, &out_back.decision) {
        (Decision::Selected(a), Decision::Selected(b)) => {
            assert_eq!(a.strategy, b.strategy);
            assert!((a.cost.total_usd - b.cost.total_usd).abs() < 1e-12);
            assert!((a.conservative_quality - b.conservative_quality).abs() < 1e-12);
            assert!((a.conservative_coverage - b.conservative_coverage).abs() < 1e-12);
        }
        _ => panic!("esperado Decision::Selected en ambos"),
    }
}

/// Corrección 3.1: la cascada usa P(correcto | escalado), no la calidad global del respaldo.
#[test]
fn cascade_rejects_overconfident_fallback_on_hard_escalated_cases() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "x2",
        "u1",
        ExecutorClass::X2LocalModel,
        800,
        1000,
        1000,
        1000,
        0.10,
        0.0005,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    // Respaldo tiene 99% global, pero sobre los casos difíciles escalados solo acierta 60/100.
    reg.register_executor(make_exec(
        "x4",
        "u1",
        ExecutorClass::X4LargeLlm,
        990,
        1000,
        1000,
        1000,
        0.0,
        0.030,
        0.0,
        500,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let cascade = CascadeSpec {
        id: "overconfident".to_string(),
        unit_id: uid("u1"),
        primary: eid("x2"),
        fallback: eid("x4"),
        guard_build_usd: 0.05,
        guard_exec_usd: 0.0001,
        guard_latency_p95_ms: 5,
        guard_effects: BTreeSet::new(),
        guard_enforcement: EffectEnforcement::Enforced,
        escalations: SampleEstimate::new(200, 1000).unwrap(),
        direct_quality: SampleEstimate::new(795, 800).unwrap(),
        direct_coverage: SampleEstimate::new(800, 800).unwrap(),
        fallback_quality_on_escalated: SampleEstimate::new(60, 100).unwrap(),
        fallback_coverage_on_escalated: SampleEstimate::new(100, 100).unwrap(),
    };

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 1000,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![cascade],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería descartar la cascada y elegir x4");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("x4")
        })
    );
    assert!(
        out.rejected_candidates
            .iter()
            .any(|r| r.candidate_label.starts_with("cascade:overconfident"))
    );
}

/// Corrección 3.4: una guarda con efecto prohibido (Network) invalida la cascada aunque primario y respaldo sean seguros.
#[test]
fn cascade_rejects_forbidden_guard_effects() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "p",
        "u1",
        ExecutorClass::X2LocalModel,
        850,
        1000,
        1000,
        1000,
        0.0,
        0.001,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "f",
        "u1",
        ExecutorClass::X4LargeLlm,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.050,
        0.0,
        100,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();

    let cascade = CascadeSpec {
        id: "leaky_guard".to_string(),
        unit_id: uid("u1"),
        primary: eid("p"),
        fallback: eid("f"),
        guard_build_usd: 0.0,
        guard_exec_usd: 0.0,
        guard_latency_p95_ms: 5,
        guard_effects: effects(&[Effect::Network]),
        guard_enforcement: EffectEnforcement::Enforced,
        escalations: SampleEstimate::new(100, 1000).unwrap(),
        direct_quality: SampleEstimate::new(895, 900).unwrap(),
        direct_coverage: SampleEstimate::new(900, 900).unwrap(),
        fallback_quality_on_escalated: SampleEstimate::new(99, 100).unwrap(),
        fallback_coverage_on_escalated: SampleEstimate::new(100, 100).unwrap(),
    };

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![cascade],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    let Decision::Selected(plan) = out.decision else {
        panic!("debería elegir f");
    };
    assert_eq!(
        plan.strategy.get(&uid("u1")),
        Some(&UnitStrategy::Single {
            executor_id: eid("f")
        })
    );
    assert!(out.rejected_candidates.iter().any(|r| {
        r.candidate_label.starts_with("cascade:leaky_guard")
            && r.reasons
                .iter()
                .any(|x| matches!(x, RejectionReason::ForbiddenEffects { .. }))
    }));
}

fn ref_wilson(successes: f64, trials: f64, z_score: f64) -> (f64, f64) {
    let rate = successes / trials;
    let z2 = z_score * z_score;
    let denom = 1.0 + z2 / trials;
    let center = rate + z2 / (2.0 * trials);
    let margin = z_score * ((rate * (1.0 - rate) + z2 / (4.0 * trials)) / trials).sqrt();
    (
        ((center - margin) / denom).clamp(0.0, 1.0),
        ((center + margin) / denom).clamp(0.0, 1.0),
    )
}

/// Corrección 3.5: coste conservador de cascada cuando verificar el primario cuesta más que escalar,
/// comprobado contra un evaluador matemático completamente independiente de `solver.rs`.
#[test]
fn independent_reference_validates_cascade_cost_and_wilson_formula() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "p",
        "u1",
        ExecutorClass::X2LocalModel,
        800,
        1000,
        1000,
        1000,
        0.50,
        0.001,
        0.100,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    reg.register_executor(make_exec(
        "f",
        "u1",
        ExecutorClass::X4LargeLlm,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.020,
        0.0,
        100,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    let mut f_wrong_domain = make_exec(
        "f_wrong_domain",
        "u1",
        ExecutorClass::X4LargeLlm,
        995,
        1000,
        1000,
        1000,
        0.0,
        0.0001,
        0.0,
        10,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    );
    f_wrong_domain.profile.validity_domain = "other-domain".to_string();
    reg.register_executor(f_wrong_domain).unwrap();

    let cascade = CascadeSpec {
        id: "expensive_verify".to_string(),
        unit_id: uid("u1"),
        primary: eid("p"),
        fallback: eid("f"),
        guard_build_usd: 0.10,
        guard_exec_usd: 0.002,
        guard_latency_p95_ms: 5,
        guard_effects: BTreeSet::new(),
        guard_enforcement: EffectEnforcement::Enforced,
        escalations: SampleEstimate::new(500, 1000).unwrap(),
        direct_quality: SampleEstimate::new(498, 500).unwrap(),
        direct_coverage: SampleEstimate::new(500, 500).unwrap(),
        fallback_quality_on_escalated: SampleEstimate::new(498, 500).unwrap(),
        fallback_coverage_on_escalated: SampleEstimate::new(500, 500).unwrap(),
    };

    let (a_lo, a_hi) = ref_wilson(500.0, 1000.0, 1.96);
    let cost_at = |a: f64| 0.60 + 100.0 * (0.001 + 0.002 + a * 0.020 + (1.0 - a) * 0.100);
    assert!(cost_at(a_lo) > cost_at(a_hi));

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.95,
        min_coverage: 0.95,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: Some("synthetic-bench".to_string()),
        cascades: vec![cascade],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let out = optimize(&reg, &problem).unwrap();
    assert!(matches!(out.decision, Decision::Selected(_)));
    assert!(out.rejected_candidates.iter().any(|r| {
        r.candidate_label == "single:f_wrong_domain"
            && r.reasons
                .iter()
                .any(|x| matches!(x, RejectionReason::ValidityDomainMismatch { .. }))
    }));
}

/// Corrección 3.2: las garantías deterministas no se penalizan por tamaño muestral.
#[test]
fn deterministic_reliability_guarantee_is_not_shrunk_by_wilson() {
    let mut reg = CapabilityRegistry::new();
    reg.register_unit(base_unit(
        "u1",
        &[],
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    ))
    .unwrap();
    let mut exec = make_exec(
        "x1_verified",
        "u1",
        ExecutorClass::X1Code,
        1,
        1,
        1,
        1,
        0.0,
        0.0001,
        0.0,
        5,
        &[Effect::ReadTask],
        EffectEnforcement::Enforced,
    );
    exec.profile.quality = ReliabilityEvidence::Deterministic {
        guaranteed_min: 1.0,
        justification: "pure deterministic parser verified by contract".to_string(),
    };
    exec.profile.coverage = ReliabilityEvidence::Deterministic {
        guaranteed_min: 1.0,
        justification: "total function over schema".to_string(),
    };
    reg.register_executor(exec).unwrap();

    let problem = OptimizationProblem {
        units: vec![uid("u1")],
        horizon: 100,
        min_quality: 0.99,
        min_coverage: 0.99,
        max_latency_p95_ms: None,
        confidence_z: 1.96,
        required_validity_domain: None,
        cascades: vec![],
        reuse_specs: vec![],
        interactions: vec![],
    };

    let Decision::Selected(plan) = optimize(&reg, &problem).unwrap().decision else {
        panic!("debería seleccionar x1_verified");
    };
    assert!((plan.conservative_quality - 1.0).abs() < 1e-12);
}
