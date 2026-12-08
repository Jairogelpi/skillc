//! Evaluación de candidatos, buscador exacto *Branch-and-Bound* y enumerador exhaustivo de referencia.

use std::collections::{BTreeMap, BTreeSet};

use crate::registry::{
    CapabilityRegistry, Effect, EffectEnforcement, ExecutorId, ProfileOrigin, UnitId,
};

use super::model::{
    AbstentionReport, CascadeSpec, CostBreakdown, Decision, OptimizationOutcome,
    OptimizationProblem, OptimizerError, RejectedCandidate, RejectionReason, SelectedPlan,
    UnitStrategy,
};

/// Tolerancia numérica pequeña para comparaciones de error acumulado en coma flotante.
const EPS: f64 = 1e-12;

/// Candidato preevaluado (ejecutor simple o cascada) para una unidad concreta.
#[derive(Debug, Clone)]
struct EvaluatedCandidate {
    strategy: UnitStrategy,
    label: String,
    primary_id: ExecutorId,
    fallback_id: Option<ExecutorId>,
    build_usd: f64,
    exec_usd: f64,
    verify_usd: f64,
    total_usd: f64,
    quality_low: f64,
    coverage_low: f64,
    latency_p95_ms: u64,
    output_tags: BTreeSet<String>,
    required_upstream_tags: BTreeSet<String>,
}

/// Resuelve el problema mediante *Branch-and-Bound* exacto sobre el espacio de candidatos admisibles.
///
/// # Errors
/// Devuelve [`OptimizerError`] si el registro o el problema contienen referencias o valores inválidos.
pub fn optimize(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
) -> Result<OptimizationOutcome, OptimizerError> {
    solve_internal(registry, problem, true)
}

/// Resuelve el mismo problema por enumeración exhaustiva ingenua (sin podas).
///
/// Se expone como referencia de validación algorítmica (C2.02.04) para verificar que `optimize`
/// alcanza exactamente la misma decisión y coste óptimo en problemas pequeños.
///
/// # Errors
/// Devuelve [`OptimizerError`] si el registro o el problema contienen referencias o valores inválidos.
pub fn optimize_exhaustive(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
) -> Result<OptimizationOutcome, OptimizerError> {
    solve_internal(registry, problem, false)
}

fn validate_problem(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
) -> Result<Vec<UnitId>, OptimizerError> {
    if problem.units.is_empty() {
        return Err(OptimizerError::InvalidProblem(
            "el problema debe incluir al menos una unidad".to_string(),
        ));
    }
    if problem.horizon == 0 {
        return Err(OptimizerError::InvalidProblem(
            "horizon debe ser >= 1".to_string(),
        ));
    }
    if !problem.min_quality.is_finite() || !(0.0..=1.0).contains(&problem.min_quality) {
        return Err(OptimizerError::InvalidProblem(format!(
            "min_quality fuera de [0.0, 1.0]: {}",
            problem.min_quality
        )));
    }
    if !problem.min_coverage.is_finite() || !(0.0..=1.0).contains(&problem.min_coverage) {
        return Err(OptimizerError::InvalidProblem(format!(
            "min_coverage fuera de [0.0, 1.0]: {}",
            problem.min_coverage
        )));
    }
    if !problem.confidence_z.is_finite() || problem.confidence_z < 0.0 {
        return Err(OptimizerError::InvalidProblem(format!(
            "confidence_z inválido: {}",
            problem.confidence_z
        )));
    }

    let full_order = registry.topological_order()?;
    let selected_set: BTreeSet<UnitId> = problem.units.iter().cloned().collect();
    if selected_set.len() != problem.units.len() {
        return Err(OptimizerError::InvalidProblem(
            "problem.units contiene identificadores repetidos".to_string(),
        ));
    }
    for uid in &selected_set {
        let unit = registry
            .unit(uid)
            .ok_or_else(|| OptimizerError::UnknownUnit(uid.clone()))?;
        for dep in &unit.depends_on {
            if !selected_set.contains(dep) {
                return Err(OptimizerError::MissingDependency {
                    unit: uid.clone(),
                    dependency: dep.clone(),
                });
            }
        }
    }

    validate_cascades_and_interactions(registry, problem, &selected_set)?;

    Ok(full_order
        .into_iter()
        .filter(|u| selected_set.contains(u))
        .collect())
}

fn validate_cascades_and_interactions(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
    selected_set: &BTreeSet<UnitId>,
) -> Result<(), OptimizerError> {
    let mut cascade_ids = BTreeSet::new();
    for c in &problem.cascades {
        if c.id.trim().is_empty() || !cascade_ids.insert(c.id.clone()) {
            return Err(OptimizerError::InvalidProblem(format!(
                "cascade_id vacío o duplicado: {}",
                c.id
            )));
        }
        if !selected_set.contains(&c.unit_id) {
            return Err(OptimizerError::UnknownUnit(c.unit_id.clone()));
        }
        let primary = registry
            .executor(&c.primary)
            .ok_or_else(|| OptimizerError::UnknownExecutor(c.primary.clone()))?;
        let fallback = registry
            .executor(&c.fallback)
            .ok_or_else(|| OptimizerError::UnknownExecutor(c.fallback.clone()))?;
        if primary.unit_id != c.unit_id || fallback.unit_id != c.unit_id {
            return Err(OptimizerError::InvalidProblem(format!(
                "cascada {} mezcla ejecutores de distintas unidades",
                c.id
            )));
        }
        if c.primary == c.fallback {
            return Err(OptimizerError::InvalidProblem(format!(
                "cascada {} usa el mismo ejecutor como primario y respaldo",
                c.id
            )));
        }
        if !c.guard_build_usd.is_finite()
            || c.guard_build_usd < 0.0
            || !c.guard_exec_usd.is_finite()
            || c.guard_exec_usd < 0.0
        {
            return Err(OptimizerError::InvalidProblem(format!(
                "costes de guarda inválidos en cascada {}",
                c.id
            )));
        }
        c.escalations
            .validate(&format!("cascade({}).escalations", c.id))?;
        c.direct_quality
            .validate(&format!("cascade({}).direct_quality", c.id))?;
        c.direct_coverage
            .validate(&format!("cascade({}).direct_coverage", c.id))?;
        c.fallback_quality_on_escalated
            .validate(&format!("cascade({}).fallback_quality_on_escalated", c.id))?;
        c.fallback_coverage_on_escalated
            .validate(&format!("cascade({}).fallback_coverage_on_escalated", c.id))?;
    }

    for p in &problem.interactions {
        if !selected_set.contains(&p.upstream_unit) {
            return Err(OptimizerError::UnknownUnit(p.upstream_unit.clone()));
        }
        if !selected_set.contains(&p.downstream_unit) {
            return Err(OptimizerError::UnknownUnit(p.downstream_unit.clone()));
        }
        if registry.executor(&p.upstream_executor).is_none() {
            return Err(OptimizerError::UnknownExecutor(p.upstream_executor.clone()));
        }
        if registry.executor(&p.downstream_executor).is_none() {
            return Err(OptimizerError::UnknownExecutor(
                p.downstream_executor.clone(),
            ));
        }
        if !p.extra_exec_usd.is_finite() || p.extra_exec_usd < 0.0 {
            return Err(OptimizerError::InvalidProblem(format!(
                "penalización de interacción inválida: {}",
                p.extra_exec_usd
            )));
        }
    }
    Ok(())
}

#[allow(clippy::cast_precision_loss)]
fn build_candidates(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
    order: &[UnitId],
) -> (
    Vec<Vec<EvaluatedCandidate>>,
    Vec<RejectedCandidate>,
    Vec<UnitId>,
) {
    let mut per_unit = Vec::with_capacity(order.len());
    let mut rejected = Vec::new();
    let mut empty_units = Vec::new();
    let n = problem.horizon as f64;
    let z = problem.confidence_z;

    for uid in order {
        let unit = registry.unit(uid).expect("unidad validada");
        let mut admitted = Vec::new();

        for exec in registry.executors_for(uid) {
            let p = &exec.profile;
            let q_low = p.quality.conservative_lower(z);
            let cov_low = p.coverage.conservative_lower(z);
            let mut reasons = check_local_constraints(
                &p.effects_potential,
                p.effect_enforcement,
                p.quality.is_unmeasured(),
                p.coverage.is_unmeasured(),
                q_low,
                cov_low,
                p.latency_p95_ms,
                &unit.contract,
                problem,
            );
            if let Some(req_dom) = &problem.required_validity_domain {
                if &p.validity_domain != req_dom {
                    reasons.push(RejectionReason::ValidityDomainMismatch {
                        found: p.validity_domain.clone(),
                        required: req_dom.clone(),
                    });
                }
            }
            let strategy = UnitStrategy::Single {
                executor_id: exec.id.clone(),
            };
            let label = strategy.label();
            if reasons.is_empty() {
                let build_usd = p.cost.build_usd;
                let exec_usd = n * p.cost.exec_usd;
                let verify_usd = n * p.cost.verify_usd;
                admitted.push(EvaluatedCandidate {
                    strategy,
                    label,
                    primary_id: exec.id.clone(),
                    fallback_id: None,
                    build_usd,
                    exec_usd,
                    verify_usd,
                    total_usd: build_usd + exec_usd + verify_usd,
                    quality_low: q_low,
                    coverage_low: cov_low,
                    latency_p95_ms: p.latency_p95_ms,
                    output_tags: exec.output_tags.clone(),
                    required_upstream_tags: exec.required_upstream_tags.clone(),
                });
            } else {
                rejected.push(RejectedCandidate {
                    unit_id: uid.clone(),
                    candidate_label: label,
                    reasons,
                });
            }
        }

        for cascade in problem.cascades.iter().filter(|c| &c.unit_id == uid) {
            eval_cascade(
                registry,
                problem,
                unit,
                cascade,
                &mut admitted,
                &mut rejected,
            );
        }

        // Ordenar por coste ascendente mejora las podas en Branch-and-Bound sin alterar la optimalidad.
        admitted.sort_by(|a, b| {
            a.total_usd
                .total_cmp(&b.total_usd)
                .then_with(|| b.quality_low.total_cmp(&a.quality_low))
                .then_with(|| a.label.cmp(&b.label))
        });

        if admitted.is_empty() {
            empty_units.push(uid.clone());
        }
        per_unit.push(admitted);
    }

    (per_unit, rejected, empty_units)
}

#[allow(clippy::cast_precision_loss)]
fn cascade_worst_case_cost(
    primary: &crate::registry::Executor,
    fallback: &crate::registry::Executor,
    c: &CascadeSpec,
    alpha_low: f64,
    alpha_high: f64,
    horizon: u64,
) -> (f64, f64, f64) {
    let n = horizon as f64;
    let build_usd =
        primary.profile.cost.build_usd + fallback.profile.cost.build_usd + c.guard_build_usd;
    let per_run_at = |alpha: f64| -> (f64, f64) {
        let exec_u = primary.profile.cost.exec_usd
            + c.guard_exec_usd
            + alpha * fallback.profile.cost.exec_usd;
        let ver_u = (1.0 - alpha) * primary.profile.cost.verify_usd
            + alpha * fallback.profile.cost.verify_usd;
        (exec_u, ver_u)
    };
    let (exec_lo, ver_lo) = per_run_at(alpha_low);
    let (exec_hi, ver_hi) = per_run_at(alpha_high);
    let (exec_unit, verify_unit) = if (exec_lo + ver_lo) >= (exec_hi + ver_hi) {
        (exec_lo, ver_lo)
    } else {
        (exec_hi, ver_hi)
    };
    (build_usd, n * exec_unit, n * verify_unit)
}

fn eval_cascade(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
    unit: &crate::registry::ExecutionUnit,
    c: &CascadeSpec,
    admitted: &mut Vec<EvaluatedCandidate>,
    rejected: &mut Vec<RejectedCandidate>,
) {
    let primary = registry.executor(&c.primary).expect("primario validado");
    let fallback = registry.executor(&c.fallback).expect("respaldo validado");
    let z = problem.confidence_z;

    let mut union_effects = primary.profile.effects_potential.clone();
    union_effects.extend(c.guard_effects.iter().copied());
    union_effects.extend(fallback.profile.effects_potential.iter().copied());
    let enforcement = primary
        .profile
        .effect_enforcement
        .min(c.guard_enforcement)
        .min(fallback.profile.effect_enforcement);

    let alpha_low = c.escalations.wilson_lower(z);
    let alpha_high = c.escalations.wilson_upper(z);
    let q_dir_low = c.direct_quality.wilson_lower(z);
    let q_fb_low = c.fallback_quality_on_escalated.wilson_lower(z);
    let cov_dir_low = c.direct_coverage.wilson_lower(z);
    let cov_fb_low = c.fallback_coverage_on_escalated.wilson_lower(z);

    let err_bound =
        ((1.0 - alpha_low) * (1.0 - q_dir_low) + alpha_high * (1.0 - q_fb_low)).clamp(0.0, 1.0);
    let q_low = (1.0 - err_bound).clamp(0.0, 1.0);
    let noncov_bound =
        ((1.0 - alpha_low) * (1.0 - cov_dir_low) + alpha_high * (1.0 - cov_fb_low)).clamp(0.0, 1.0);
    let cov_low = (1.0 - noncov_bound).clamp(0.0, 1.0);

    let latency_p95_ms = primary
        .profile
        .latency_p95_ms
        .saturating_add(c.guard_latency_p95_ms)
        .saturating_add(fallback.profile.latency_p95_ms);

    let quality_unmeasured =
        c.direct_quality.trials == 0 || c.fallback_quality_on_escalated.trials == 0;
    let cov_unmeasured =
        c.direct_coverage.trials == 0 || c.fallback_coverage_on_escalated.trials == 0;

    let mut reasons = check_local_constraints(
        &union_effects,
        enforcement,
        quality_unmeasured,
        cov_unmeasured,
        q_low,
        cov_low,
        latency_p95_ms,
        &unit.contract,
        problem,
    );
    if let Some(req_dom) = &problem.required_validity_domain {
        for prof in [&primary.profile, &fallback.profile] {
            if &prof.validity_domain != req_dom {
                reasons.push(RejectionReason::ValidityDomainMismatch {
                    found: prof.validity_domain.clone(),
                    required: req_dom.clone(),
                });
            }
        }
    }

    let strategy = UnitStrategy::Cascade {
        cascade_id: c.id.clone(),
        primary: c.primary.clone(),
        fallback: c.fallback.clone(),
    };
    let label = strategy.label();

    if reasons.is_empty() {
        let (build_usd, exec_usd, verify_usd) =
            cascade_worst_case_cost(primary, fallback, c, alpha_low, alpha_high, problem.horizon);

        let output_tags: BTreeSet<String> = primary
            .output_tags
            .intersection(&fallback.output_tags)
            .cloned()
            .collect();
        let mut required_upstream_tags = primary.required_upstream_tags.clone();
        required_upstream_tags.extend(fallback.required_upstream_tags.iter().cloned());

        admitted.push(EvaluatedCandidate {
            strategy,
            label,
            primary_id: c.primary.clone(),
            fallback_id: Some(c.fallback.clone()),
            build_usd,
            exec_usd,
            verify_usd,
            total_usd: build_usd + exec_usd + verify_usd,
            quality_low: q_low,
            coverage_low: cov_low,
            latency_p95_ms,
            output_tags,
            required_upstream_tags,
        });
    } else {
        rejected.push(RejectedCandidate {
            unit_id: unit.id.clone(),
            candidate_label: label,
            reasons,
        });
    }
}

#[allow(clippy::too_many_arguments)]
fn check_local_constraints(
    effects: &BTreeSet<Effect>,
    enforcement: EffectEnforcement,
    quality_unmeasured: bool,
    coverage_unmeasured: bool,
    quality_low: f64,
    coverage_low: f64,
    latency_p95_ms: u64,
    contract: &crate::registry::ExecutionContract,
    problem: &OptimizationProblem,
) -> Vec<RejectionReason> {
    let mut reasons = Vec::new();
    let forbidden: Vec<Effect> = effects
        .difference(&contract.allowed_effects)
        .copied()
        .collect();
    if !forbidden.is_empty() {
        reasons.push(RejectionReason::ForbiddenEffects { effects: forbidden });
    }
    if enforcement < contract.required_enforcement {
        reasons.push(RejectionReason::InsufficientEnforcement {
            found: enforcement,
            required: contract.required_enforcement,
        });
    }
    if quality_unmeasured {
        reasons.push(RejectionReason::ZeroQualitySamples);
    }
    if coverage_unmeasured {
        reasons.push(RejectionReason::ZeroCoverageSamples);
    }
    let req_q = contract
        .min_quality
        .map_or(problem.min_quality, |local| local.max(problem.min_quality));
    if quality_low + EPS < req_q {
        reasons.push(RejectionReason::QualityBelowMinimum {
            lower_bound: quality_low,
            required: req_q,
        });
    }
    let req_cov = contract.min_coverage.map_or(problem.min_coverage, |local| {
        local.max(problem.min_coverage)
    });
    if coverage_low + EPS < req_cov {
        reasons.push(RejectionReason::CoverageBelowMinimum {
            lower_bound: coverage_low,
            required: req_cov,
        });
    }
    if let Some(budget) = problem.max_latency_p95_ms {
        if latency_p95_ms > budget {
            reasons.push(RejectionReason::LatencyExceedsBudget {
                latency_p95_ms,
                budget_ms: budget,
            });
        }
    }
    reasons
}

struct SearchCtx<'a> {
    registry: &'a CapabilityRegistry,
    problem: &'a OptimizationProblem,
    order: &'a [UnitId],
    index_of: BTreeMap<UnitId, usize>,
    candidates: &'a [Vec<EvaluatedCandidate>],
    min_remaining_cost: Vec<f64>,
    enable_pruning: bool,
    best: Option<BestSolution>,
    feasible_evaluated: u64,
    pruned_branches: u64,
}

#[derive(Debug, Clone)]
struct BestSolution {
    chosen: Vec<usize>,
    cost: CostBreakdown,
    quality_low: f64,
    coverage_low: f64,
    latency_p95_ms: u64,
    tie_key: Vec<String>,
}

#[derive(Debug, Clone, Copy)]
struct PartialState {
    build_usd: f64,
    exec_usd: f64,
    verify_usd: f64,
    interaction_usd: f64,
    error_sum: f64,
    noncov_sum: f64,
    latency_p95_ms: u64,
}

impl PartialState {
    fn total_usd(self) -> f64 {
        self.build_usd + self.exec_usd + self.verify_usd + self.interaction_usd
    }
}

impl SearchCtx<'_> {
    #[allow(clippy::cast_precision_loss)]
    fn interaction_cost_for(
        &self,
        depth: usize,
        chosen: &[usize],
        cand: &EvaluatedCandidate,
    ) -> f64 {
        let down_unit = &self.order[depth];
        let mut extra = 0.0;
        for pen in &self.problem.interactions {
            if &pen.downstream_unit != down_unit {
                continue;
            }
            let down_matches = pen.downstream_executor == cand.primary_id
                || cand.fallback_id.as_ref() == Some(&pen.downstream_executor);
            if !down_matches {
                continue;
            }
            if let Some(&up_idx) = self.index_of.get(&pen.upstream_unit) {
                if up_idx < depth {
                    let up_cand = &self.candidates[up_idx][chosen[up_idx]];
                    let up_matches = pen.upstream_executor == up_cand.primary_id
                        || up_cand.fallback_id.as_ref() == Some(&pen.upstream_executor);
                    if up_matches {
                        extra += (self.problem.horizon as f64) * pen.extra_exec_usd;
                    }
                }
            }
        }
        extra
    }

    fn tags_compatible(&self, depth: usize, chosen: &[usize], cand: &EvaluatedCandidate) -> bool {
        if cand.required_upstream_tags.is_empty() {
            return true;
        }
        let unit = self
            .registry
            .unit(&self.order[depth])
            .expect("unidad validada");
        let mut available = BTreeSet::new();
        for dep in &unit.depends_on {
            if let Some(&up_idx) = self.index_of.get(dep) {
                let up_cand = &self.candidates[up_idx][chosen[up_idx]];
                available.extend(up_cand.output_tags.iter().cloned());
            }
        }
        cand.required_upstream_tags.is_subset(&available)
    }

    fn dfs(&mut self, depth: usize, chosen: &mut Vec<usize>, state: PartialState) {
        if depth == self.order.len() {
            let quality_low = (1.0 - state.error_sum).clamp(0.0, 1.0);
            let coverage_low = (1.0 - state.noncov_sum).clamp(0.0, 1.0);
            let latency_ok = self
                .problem
                .max_latency_p95_ms
                .is_none_or(|b| state.latency_p95_ms <= b);
            if quality_low + EPS >= self.problem.min_quality
                && coverage_low + EPS >= self.problem.min_coverage
                && latency_ok
            {
                self.feasible_evaluated += 1;
                let total_usd = state.total_usd();
                let tie_key: Vec<String> = chosen
                    .iter()
                    .enumerate()
                    .map(|(i, &idx)| self.candidates[i][idx].label.clone())
                    .collect();
                let is_better = self.best.as_ref().is_none_or(|b| {
                    total_usd
                        .total_cmp(&b.cost.total_usd)
                        .then_with(|| b.quality_low.total_cmp(&quality_low))
                        .then_with(|| tie_key.cmp(&b.tie_key))
                        .is_lt()
                });
                if is_better {
                    self.best = Some(BestSolution {
                        chosen: chosen.clone(),
                        cost: CostBreakdown {
                            build_usd: state.build_usd,
                            exec_usd: state.exec_usd,
                            verify_usd: state.verify_usd,
                            interaction_usd: state.interaction_usd,
                            total_usd,
                        },
                        quality_low,
                        coverage_low,
                        latency_p95_ms: state.latency_p95_ms,
                        tie_key,
                    });
                }
            }
            return;
        }

        let max_err = 1.0 - self.problem.min_quality;
        let max_noncov = 1.0 - self.problem.min_coverage;

        for idx in 0..self.candidates[depth].len() {
            let cand = &self.candidates[depth][idx];
            if !self.tags_compatible(depth, chosen, cand) {
                if self.enable_pruning {
                    self.pruned_branches += 1;
                }
                continue;
            }

            let next_err = state.error_sum + (1.0 - cand.quality_low);
            let next_noncov = state.noncov_sum + (1.0 - cand.coverage_low);
            let next_lat = state.latency_p95_ms.saturating_add(cand.latency_p95_ms);
            let inter_usd = self.interaction_cost_for(depth, chosen, cand);

            let next_state = PartialState {
                build_usd: state.build_usd + cand.build_usd,
                exec_usd: state.exec_usd + cand.exec_usd,
                verify_usd: state.verify_usd + cand.verify_usd,
                interaction_usd: state.interaction_usd + inter_usd,
                error_sum: next_err,
                noncov_sum: next_noncov,
                latency_p95_ms: next_lat,
            };

            if self.enable_pruning {
                let err_exceeded = next_err > max_err + EPS;
                let cov_exceeded = next_noncov > max_noncov + EPS;
                let lat_exceeded = self
                    .problem
                    .max_latency_p95_ms
                    .is_some_and(|b| next_lat > b);
                let lb_cost = next_state.total_usd() + self.min_remaining_cost[depth + 1];
                let cost_exceeded = self
                    .best
                    .as_ref()
                    .is_some_and(|b| lb_cost > b.cost.total_usd + EPS);
                if err_exceeded || cov_exceeded || lat_exceeded || cost_exceeded {
                    self.pruned_branches += 1;
                    continue;
                }
            }

            chosen.push(idx);
            self.dfs(depth + 1, chosen, next_state);
            chosen.pop();
        }
    }
}

fn uncertainty_notes(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
    order: &[UnitId],
) -> Vec<String> {
    let mut notes = vec![
        format!(
            "Cotas conservadoras de Wilson individuales (z = {:.2}) y cota de la unión sin hipótesis de independencia entre errores.",
            problem.confidence_z
        ),
        "La combinación de varias estimaciones empíricas no conserva automáticamente el mismo nivel de confianza conjunto (requiere ajuste tipo Bonferroni para garantía conjunta).".to_string(),
        "La latencia acumulada es una suma presupuestaria de p95 por unidad, no una garantía del p95 global.".to_string(),
        "Optimalidad garantizada únicamente sobre el espacio de candidatos y perfiles suministrados.".to_string(),
    ];
    let mut synthetic_count = 0usize;
    let mut measured_count = 0usize;
    for uid in order {
        for exec in registry.executors_for(uid) {
            match exec.profile.origin {
                ProfileOrigin::Synthetic => synthetic_count += 1,
                ProfileOrigin::Measured => measured_count += 1,
            }
        }
    }
    if synthetic_count > 0 {
        notes.push(format!(
            "Contiene {synthetic_count} perfiles sintéticos (validación algorítmica; no demuestran validez empírica)."
        ));
    }
    if measured_count > 0 {
        notes.push(format!("Contiene {measured_count} perfiles medidos."));
    }
    notes
}

fn solve_internal(
    registry: &CapabilityRegistry,
    problem: &OptimizationProblem,
    enable_pruning: bool,
) -> Result<OptimizationOutcome, OptimizerError> {
    let order = validate_problem(registry, problem)?;
    let (candidates, rejected_candidates, empty_units) =
        build_candidates(registry, problem, &order);
    let notes = uncertainty_notes(registry, problem, &order);

    if !empty_units.is_empty() {
        return Ok(OptimizationOutcome {
            decision: Decision::Abstain(AbstentionReport {
                summary: format!(
                    "Abstención: {} unidad(es) sin candidatos localmente admisibles.",
                    empty_units.len()
                ),
                units_without_admissible_candidates: empty_units,
            }),
            rejected_candidates,
            uncertainty_notes: notes,
        });
    }

    // Cota inferior admisible de coste restante para podas seguras (costes >= 0).
    let mut min_remaining_cost = vec![0.0; order.len() + 1];
    for i in (0..order.len()).rev() {
        let min_here = candidates[i]
            .iter()
            .map(|c| c.total_usd)
            .fold(f64::INFINITY, f64::min);
        min_remaining_cost[i] = min_remaining_cost[i + 1] + min_here;
    }

    let index_of: BTreeMap<UnitId, usize> = order
        .iter()
        .enumerate()
        .map(|(i, id)| (id.clone(), i))
        .collect();

    let mut ctx = SearchCtx {
        registry,
        problem,
        order: &order,
        index_of,
        candidates: &candidates,
        min_remaining_cost,
        enable_pruning,
        best: None,
        feasible_evaluated: 0,
        pruned_branches: 0,
    };

    let mut chosen = Vec::with_capacity(order.len());
    let init = PartialState {
        build_usd: 0.0,
        exec_usd: 0.0,
        verify_usd: 0.0,
        interaction_usd: 0.0,
        error_sum: 0.0,
        noncov_sum: 0.0,
        latency_p95_ms: 0,
    };
    ctx.dfs(0, &mut chosen, init);

    let decision = match ctx.best {
        Some(best) => {
            let mut strategy = BTreeMap::new();
            for (i, &idx) in best.chosen.iter().enumerate() {
                strategy.insert(order[i].clone(), candidates[i][idx].strategy.clone());
            }
            Decision::Selected(SelectedPlan {
                strategy,
                cost: best.cost,
                conservative_quality: best.quality_low,
                conservative_coverage: best.coverage_low,
                cumulative_latency_p95_estimate_ms: best.latency_p95_ms,
                feasible_evaluated: ctx.feasible_evaluated,
                pruned_branches: ctx.pruned_branches,
            })
        }
        None => Decision::Abstain(AbstentionReport {
            summary: "Abstención: ninguna combinación satisface conjuntamente las restricciones globales de calidad, cobertura, latencia o etiquetas de dependencia.".to_string(),
            units_without_admissible_candidates: Vec::new(),
        }),
    };

    Ok(OptimizationOutcome {
        decision,
        rejected_candidates,
        uncertainty_notes: notes,
    })
}
