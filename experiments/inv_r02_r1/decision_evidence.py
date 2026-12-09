"""INV-R02-R1 — Última validación offline de adquisición activa de evidencia ($0.00 USD).

Corrige todos los defectos metodológicos de INV-R02:
  1. Separación estricta de ámbitos: las pruebas parciales (`partial_scope`, sin etiquetas) SOLO
     pueden refutar hipótesis incompatibles; nunca certifican corrección end-to-end por sí solas.
  2. Deduplicación de evidencia correlacionada: repetir una firma `evidence_signature` no vuelve a
     multiplicar la verosimilitud bayesiana.
  3. Regla de decisión basada en riesgo esperado de ejecución (teoría de decisión):
       R(compile(h) | E) = N * [C_exec(h) + L_err * E_{h' ~ P(.|E)}[err(h, h')]]
       R(abstain    | E) = N * C_fallback
  4. Comparación justa de 6 políticas con exactamente las mismas hipótesis, pruebas, oráculos y
     reglas de admisión:
       - P0:  aleatoria uniforme.
       - P1:  menor coste efectivo primero.
       - P1+: menor coste efectivo primero eliminando pruebas redundantes (EIG == 0 o firma vista).
       - P2:  máxima ganancia de información esperada (EIG) ignorando el coste.
       - P3:  ganancia de información por coste efectivo (EIG / c_eff).
       - P4:  valor esperado de la información para reducir el riesgo de decisión:
              VOI(q, o) = R(E) - E_y[R(E U {q, o, y})], maximizando VOI(q, o) - c_eff(o).
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable

DEFAULT_COMPUTE_USD_PER_SEC = 1e-4
DEFAULT_MIN_EFFECTIVE_COST = 1e-5


@dataclass(frozen=True)
class OracleContract:
    oracle_id: str
    scope: str  # "partial_schema" | "partial_local" | "end_to_end"
    api_cost_usd: float  # Coste API simulado (0.0 para locales sin etiquetas)
    compute_ms: float
    reliability: float  # (0.5, 1.0]
    uses_ground_truth_label: bool  # False obligatorio para oráculos baratos ($0)

    @property
    def is_partial_scope(self) -> bool:
        return self.scope.startswith("partial_")

    def effective_cost(
        self,
        compute_usd_per_sec: float = DEFAULT_COMPUTE_USD_PER_SEC,
        min_cost: float = DEFAULT_MIN_EFFECTIVE_COST,
    ) -> float:
        return max(min_cost, self.api_cost_usd + (self.compute_ms / 1000.0) * compute_usd_per_sec)


@dataclass(frozen=True)
class Hypothesis:
    hyp_id: str
    description: str
    predict: Callable[[Any], Any]
    exec_cost_usd: float = 0.0  # Coste recurrente por ejecución si se compila


@dataclass(frozen=True)
class Probe:
    probe_id: str
    evidence_signature: str  # Identifica evidencia correlacionada/duplicada
    oracle: OracleContract
    hyp_predictions: dict[str, Any]
    true_outcome: Any
    possible_outcomes: tuple[Any, ...]
    # Importancia relativa sobre el riesgo de decisión (1.0 = estándar; >1.0 = crítica)
    risk_weight: float = 1.0


@dataclass
class DecisionConfig:
    """Parámetros compartidos por P0, P1, P1+, P2, P3 y P4."""

    prior_null: float = 0.15
    horizon_n: int = 50  # Horizonte de ejecuciones futuras para valorar riesgo/coste
    error_loss_usd: float = 0.20  # Pérdida esperada por cada respuesta silenciosamente errónea
    fallback_cost_usd: float = 0.050  # Coste por ejecución del fallback (supuesto explícito)
    null_disagreement_rate: float = 0.50  # Tasa de error esperada de cualquier h si el mundo es __NULL__
    min_e2e_observations_for_compile: int = 1  # Al menos 1 observación end-to-end (nunca compilar solo con parciales)
    budget_usd_cap: float = 0.25
    max_queries: int = 12


@dataclass
class AcquisitionOutcome:
    policy: str
    decision: str  # "compile" | "abstain"
    selected_hyp_id: str | None
    posterior: dict[str, float]
    final_decision_risk: float
    total_api_cost_usd: float
    total_compute_ms: float
    queries_used: int
    e2e_queries_used: int
    partial_queries_used: int
    wall_time_ms: float
    stop_reason: str


def shannon_entropy(probs: dict[str, float]) -> float:
    h = 0.0
    for p in probs.values():
        if p > 1e-15:
            h -= p * math.log2(p)
    return h


def likelihood(predicted: Any, observed: Any, reliability: float, n_outcomes: int) -> float:
    k = max(2, n_outcomes)
    if predicted == observed:
        return reliability
    return (1.0 - reliability) / float(k - 1)


def update_posterior(
    prior: dict[str, float],
    probe: Probe,
    observed: Any,
    seen_signatures: set[str],
) -> dict[str, float]:
    """Actualización bayesiana con deduplicación de firmas y separación de ámbitos.

    - Si `probe.evidence_signature` ya fue observada, no se multiplica de nuevo (evidencia correlacionada).
    - Si el oráculo es de ámbito parcial (`is_partial_scope`), SOLO refuta hipótesis que discrepan
      (las hipótesis que coinciden mantienen verosimilitud 1.0 y __NULL__ mantiene 1.0, de modo que
      las pruebas parciales NUNCA inflan artificialmente la confianza sobre __NULL__ ni certifican E2E!).
    """
    if probe.evidence_signature in seen_signatures:
        return dict(prior)

    r = probe.oracle.reliability
    k = max(2, len(probe.possible_outcomes))
    unnorm: dict[str, float] = {}

    if probe.oracle.is_partial_scope:
        # Regla de refutación pura en ámbito parcial: coincidir no reduce __NULL__; discrepar penaliza/refuta.
        for hid, p in prior.items():
            if p <= 0.0:
                unnorm[hid] = 0.0
                continue
            if hid == "__NULL__":
                unnorm[hid] = p * 1.0
            else:
                pred = probe.hyp_predictions[hid]
                if pred == observed:
                    unnorm[hid] = p * 1.0
                else:
                    unnorm[hid] = p * ((1.0 - r) / float(k - 1))
    else:
        for hid, p in prior.items():
            if p <= 0.0:
                unnorm[hid] = 0.0
                continue
            if hid == "__NULL__":
                unnorm[hid] = p * (1.0 / float(k))
            else:
                pred = probe.hyp_predictions[hid]
                unnorm[hid] = p * likelihood(pred, observed, r, k)

    z = sum(unnorm.values())
    if z <= 1e-18:
        return {hid: (1.0 if hid == "__NULL__" else 0.0) for hid in prior}
    return {hid: v / z for hid, v in unnorm.items()}


def compute_pairwise_disagreement(
    hyps: list[Hypothesis],
    e2e_probes: list[Probe],
) -> dict[tuple[str, str], float]:
    """Estima tasa de desacuerdo ponderada por riesgo entre cada par (h_i, h_j) sobre pruebas E2E."""
    dis: dict[tuple[str, str], float] = {}
    if not e2e_probes:
        for h1 in hyps:
            for h2 in hyps:
                dis[(h1.hyp_id, h2.hyp_id)] = 0.0 if h1.hyp_id == h2.hyp_id else 0.5
        return dis

    total_w = sum(p.risk_weight for p in e2e_probes)
    for h1 in hyps:
        for h2 in hyps:
            if h1.hyp_id == h2.hyp_id:
                dis[(h1.hyp_id, h2.hyp_id)] = 0.0
                continue
            w_diff = sum(
                p.risk_weight
                for p in e2e_probes
                if p.hyp_predictions.get(h1.hyp_id) != p.hyp_predictions.get(h2.hyp_id)
            )
            # Piso pequeño 0.05 si son hipótesis distintas para no asumir 0% error fuera de muestra
            dis[(h1.hyp_id, h2.hyp_id)] = max(0.05, w_diff / total_w) if total_w > 0 else 0.5
    return dis


def best_decision_and_risk(
    posterior: dict[str, float],
    hyps: list[Hypothesis],
    pairwise_dis: dict[tuple[str, str], float],
    cfg: DecisionConfig,
    e2e_count: int,
) -> tuple[str, str | None, float]:
    """Calcula la decisión óptima (compile(h) vs abstain) minimizando el riesgo esperado R(a | E)."""
    risk_abstain = cfg.horizon_n * cfg.fallback_cost_usd
    best_dec = "abstain"
    best_hid: str | None = None
    best_risk = risk_abstain

    # Regla estricta de separación de ámbitos: nunca compilar sin evidencia end-to-end
    if e2e_count < cfg.min_e2e_observations_for_compile:
        return best_dec, best_hid, best_risk

    for h in hyps:
        exp_err_rate = posterior.get("__NULL__", 0.0) * cfg.null_disagreement_rate
        for h2 in hyps:
            exp_err_rate += posterior.get(h2.hyp_id, 0.0) * pairwise_dis[(h.hyp_id, h2.hyp_id)]
        risk_h = cfg.horizon_n * (h.exec_cost_usd + cfg.error_loss_usd * exp_err_rate)
        if risk_h < best_risk:
            best_risk = risk_h
            best_dec = "compile"
            best_hid = h.hyp_id

    return best_dec, best_hid, best_risk


def probe_outcome_distribution(prior: dict[str, float], probe: Probe) -> dict[Any, float]:
    r = probe.oracle.reliability
    k = max(2, len(probe.possible_outcomes))
    dist: dict[Any, float] = {}
    for y in probe.possible_outcomes:
        py = 0.0
        for hid, p_h in prior.items():
            if p_h <= 0.0:
                continue
            if hid == "__NULL__":
                py += p_h * (1.0 / float(k))
            else:
                py += p_h * likelihood(probe.hyp_predictions[hid], y, r, k)
        dist[y] = py
    s = sum(dist.values())
    if s > 1e-15:
        dist = {y: v / s for y, v in dist.items()}
    return dist


def expected_information_gain(
    prior: dict[str, float], probe: Probe, seen_signatures: set[str]
) -> float:
    if probe.evidence_signature in seen_signatures:
        return 0.0
    h_before = shannon_entropy(prior)
    dist = probe_outcome_distribution(prior, probe)
    exp_h_after = 0.0
    for y, py in dist.items():
        if py <= 1e-15:
            continue
        post_y = update_posterior(prior, probe, y, seen_signatures)
        exp_h_after += py * shannon_entropy(post_y)
    return max(0.0, h_before - exp_h_after)


def expected_voi_decision_risk(
    prior: dict[str, float],
    probe: Probe,
    seen_signatures: set[str],
    hyps: list[Hypothesis],
    pairwise_dis: dict[tuple[str, str], float],
    cfg: DecisionConfig,
    e2e_count: int,
) -> float:
    """VOI(q, o) = R(E) - E_y[R(E U {q, o, y})] en USD sobre el horizonte N."""
    if probe.evidence_signature in seen_signatures:
        return 0.0
    _, _, r_before = best_decision_and_risk(prior, hyps, pairwise_dis, cfg, e2e_count)
    next_e2e = e2e_count + (0 if probe.oracle.is_partial_scope else 1)
    dist = probe_outcome_distribution(prior, probe)
    exp_r_after = 0.0
    for y, py in dist.items():
        if py <= 1e-15:
            continue
        post_y = update_posterior(prior, probe, y, seen_signatures)
        _, _, r_y = best_decision_and_risk(post_y, hyps, pairwise_dis, cfg, next_e2e)
        exp_r_after += py * r_y
    return max(0.0, r_before - exp_r_after)


def sample_oracle_outcome(probe: Probe, rng: random.Random) -> Any:
    if probe.oracle.reliability >= 1.0 or rng.random() <= probe.oracle.reliability:
        return probe.true_outcome
    wrongs = [o for o in probe.possible_outcomes if o != probe.true_outcome]
    return rng.choice(wrongs) if wrongs else probe.true_outcome


def run_policy_r1(
    policy: str,
    hyps: list[Hypothesis],
    probes: list[Probe],
    cfg: DecisionConfig,
    seed: int = 0,
    oracle_rng_seed: int | None = None,
) -> AcquisitionOutcome:
    """Ejecuta una de las 6 políticas (P0, P1, P1+, P2, P3, P4) con reglas de admisión idénticas."""
    assert policy in ("P0", "P1", "P1+", "P2", "P3", "P4")
    t0 = time.perf_counter()
    pol_rng = random.Random(seed)
    ora_rng = random.Random(seed if oracle_rng_seed is None else oracle_rng_seed)

    e2e_probes_all = [p for p in probes if not p.oracle.is_partial_scope]
    pairwise_dis = compute_pairwise_disagreement(hyps, e2e_probes_all)

    m = len(hyps)
    p_each = (1.0 - cfg.prior_null) / float(m) if m > 0 else 0.0
    posterior: dict[str, float] = {h.hyp_id: p_each for h in hyps}
    posterior["__NULL__"] = cfg.prior_null if m > 0 else 1.0

    remaining = list(probes)
    seen_sigs: set[str] = set()
    total_api = 0.0
    total_ms = 0.0
    e2e_used = 0
    partial_used = 0
    stop_reason = ""

    for _step in range(1, cfg.max_queries + 1):
        affordable = [
            p for p in remaining if total_api + p.oracle.api_cost_usd <= cfg.budget_usd_cap + 1e-12
        ]
        if not affordable:
            stop_reason = "budget_or_pool_exhausted"
            break

        # Para P0, P1, P1+, P2, P3: parar si ya hay una decisión compile con riesgo suficientemente bajo
        # (posterior top >= 0.92 y al menos 1 E2E) o si __NULL__ >= 0.55.
        top_non_null = max((v for k, v in posterior.items() if k != "__NULL__"), default=0.0)
        if policy != "P4":
            if e2e_used >= cfg.min_e2e_observations_for_compile and top_non_null >= 0.92 and posterior["__NULL__"] < 0.08:
                stop_reason = "confident_compile_reached"
                break
            if posterior["__NULL__"] >= 0.55:
                stop_reason = "abstain_high_null"
                break

        candidates: list[tuple[float, float, float, Probe]] = []
        for p in affordable:
            eig = expected_information_gain(posterior, p, seen_sigs)
            voi = expected_voi_decision_risk(posterior, p, seen_sigs, hyps, pairwise_dis, cfg, e2e_used)
            eff_c = p.oracle.effective_cost()
            if policy == "P0":
                score = pol_rng.random()
            elif policy == "P1":
                score = -eff_c + pol_rng.random() * 1e-12
            elif policy == "P1+":
                # Menor coste primero, descartando pruebas redundantes (firma ya vista o todas las hipótesis activas coinciden)
                active_preds = {
                    p.hyp_predictions[hid]
                    for hid, prob in posterior.items()
                    if hid != "__NULL__" and prob > 1e-4
                }
                if p.evidence_signature in seen_sigs or len(active_preds) <= 1 or eig <= 1e-6:
                    continue
                score = -eff_c + pol_rng.random() * 1e-12
            elif policy == "P2":
                score = eig + pol_rng.random() * 1e-12
            elif policy == "P3":
                score = (eig / eff_c) + pol_rng.random() * 1e-12
            else:  # P4: VOI de riesgo de decisión menos coste (con respaldo EIG/coste solo si e2e==0 y VOI==0 para desbloquear partial)
                net_voi = voi - eff_c
                # Si aún no hay ninguna E2E y una prueba parcial tiene EIG > 0, considerar VOI a 2 pasos simplificado:
                # en P4 puro, si una prueba parcial reduce entropía a coste ~$0 y desbloquea menor riesgo tras 1 E2E,
                # su coste efectivo es ~1e-5; evaluamos exactamente VOI - eff_c para todas las pruebas.
                score = net_voi + pol_rng.random() * 1e-12
            candidates.append((score, eig, voi, p))

        if not candidates:
            stop_reason = "no_non_redundant_probes_left"
            break

        if policy in ("P2", "P3") and max(c[1] for c in candidates) <= 1e-5:
            stop_reason = "no_informative_probes_left"
            break

        if policy == "P4":
            best_net = max(c[0] for c in candidates)
            if best_net <= 0.0:
                stop_reason = f"voi_below_cost (max_net={best_net:.6f})"
                break

        candidates.sort(key=lambda x: x[0], reverse=True)
        _, _, _, chosen = candidates[0]
        remaining.remove(chosen)

        obs = sample_oracle_outcome(chosen, ora_rng)
        posterior = update_posterior(posterior, chosen, obs, seen_sigs)
        seen_sigs.add(chosen.evidence_signature)

        total_api += chosen.oracle.api_cost_usd
        total_ms += chosen.oracle.compute_ms
        if chosen.oracle.is_partial_scope:
            partial_used += 1
        else:
            e2e_used += 1

    dec, sel, final_risk = best_decision_and_risk(posterior, hyps, pairwise_dis, cfg, e2e_used)
    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return AcquisitionOutcome(
        policy=policy,
        decision=dec,
        selected_hyp_id=sel,
        posterior={k: round(v, 6) for k, v in posterior.items()},
        final_decision_risk=round(final_risk, 6),
        total_api_cost_usd=round(total_api, 6),
        total_compute_ms=round(total_ms, 2),
        queries_used=e2e_used + partial_used,
        e2e_queries_used=e2e_used,
        partial_queries_used=partial_used,
        wall_time_ms=wall_ms,
        stop_reason=stop_reason or "max_queries_reached",
    )
