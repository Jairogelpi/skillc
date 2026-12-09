"""INV-R02 — Prototipo experimental mínimo e independiente de adquisición activa de evidencia.

Completamente desacoplado del núcleo Rust de `skillc` ($0.00 USD API).
Implementa:
  - Espacio de hipótesis H = {h_1, ..., h_m} + hipótesis nula explícita `h_null` (espacio incompleto).
  - Oráculos con contrato explícito: ámbito (`scope`), coste API simulado (`api_cost_usd`),
    tiempo computacional (`compute_ms`), coste efectivo estrictamente positivo (`effective_cost > 0`,
    sin divisiones entre cero) y fiabilidad `reliability in (0.5, 1.0]` (soporta oráculos imperfectos).
  - Actualización bayesiana exacta (no elimina irreversiblemente h* ante un único error de oráculo ruidoso).
  - Cuatro políticas idénticas en hipótesis, pruebas, oráculos y reglas de parada/abstención:
      * P0: selección aleatoria uniforme.
      * P1: menor coste efectivo primero.
      * P2: maximización de ganancia de información esperada (EIG) ignorando el coste.
      * P3: adquisición activa multifidelidad maximizando EIG / effective_cost.
"""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable

# Factor de conversión tiempo->coste efectivo para pruebas sin API (evita división entre cero
# y separa explícitamente `api_cost_usd` simulado de `compute_ms`).
DEFAULT_COMPUTE_USD_PER_SEC = 1e-4
DEFAULT_MIN_EFFECTIVE_COST = 1e-5


@dataclass(frozen=True)
class OracleContract:
    """Contrato explícito de un oráculo: qué demuestra, cuánto cuesta y cuán fiable es."""

    oracle_id: str
    scope: str  # p.ej. "schema_probe", "local_deterministic", "semantic_single", "full_agent_b1"
    api_cost_usd: float  # Coste API simulado (0.0 para oráculos locales)
    compute_ms: float  # Latencia computacional estimada/medida en ms
    reliability: float  # Probabilidad de respuesta correcta en su ámbito: (0.5, 1.0]
    claims_proven: str  # Qué demuestra exactamente (p.ej. "schema_values_only", "end_to_end_answer")

    def effective_cost(
        self,
        compute_usd_per_sec: float = DEFAULT_COMPUTE_USD_PER_SEC,
        min_cost: float = DEFAULT_MIN_EFFECTIVE_COST,
    ) -> float:
        """Coste efectivo estrictamente positivo (> 0), evitando divisiones entre cero."""
        return max(min_cost, self.api_cost_usd + (self.compute_ms / 1000.0) * compute_usd_per_sec)


@dataclass(frozen=True)
class Hypothesis:
    """Hipótesis operativa candidata sobre la regla de una habilidad."""

    hyp_id: str
    description: str
    predict: Callable[[Any], Any]  # Predicción determinista sobre una entrada/consulta


@dataclass(frozen=True)
class Probe:
    """Consulta / prueba candidata en el pool de adquisición vinculada a un oráculo."""

    probe_id: str
    oracle: OracleContract
    query_input: Any
    # Predicción de cada hipótesis sobre esta prueba (precalculada o evaluada bajo demanda).
    # Nota: para un oráculo de ámbito parcial (p.ej. `schema_probe`), la predicción es sobre
    # el resultado observable de ese oráculo (p.ej. si el tipo de documento está cubierto),
    # NO necesariamente la respuesta end-to-end.
    hyp_predictions: dict[str, Any]
    true_outcome: Any  # Resultado verdadero del mundo (usado solo por el simulador de oráculo)
    possible_outcomes: tuple[Any, ...]  # Dominio finito de respuestas posibles de esta prueba


@dataclass
class AcquisitionConfig:
    """Hiperparámetros congelados compartidos por P0, P1, P2 y P3."""

    prior_null: float = 0.15  # Masa inicial sobre h_null ("ninguna hipótesis en H es correcta")
    accept_threshold: float = 0.88  # P(h_best | E) >= accept_threshold para compilar
    max_null_for_accept: float = 0.12  # P(h_null | E) < max_null_for_accept para compilar
    abstain_null_threshold: float = 0.45  # P(h_null | E) >= abstain_null_threshold -> ABSTAIN inmediato
    budget_usd_cap: float = 0.25  # Presupuesto máximo acumulado (simulado)
    max_queries: int = 12  # Máximo número de consultas al pool
    min_eig_stop: float = 1e-4  # Parar si ninguna prueba restante aporta información (> 0)


@dataclass
class StepLog:
    step: int
    probe_id: str
    oracle_id: str
    scope: str
    api_cost_usd: float
    compute_ms: float
    observed_outcome: Any
    oracle_was_correct: bool
    eig_bits: float
    score: float
    posterior_top_id: str
    posterior_top_prob: float
    posterior_null_prob: float


@dataclass
class AcquisitionResult:
    policy: str
    decision: str  # "compile" | "abstain"
    selected_hyp_id: str | None
    posterior: dict[str, float]
    total_api_cost_usd: float
    total_compute_ms: float
    total_effective_cost: float
    queries_used: int
    wall_time_ms: float
    steps: list[StepLog] = field(default_factory=list)
    stop_reason: str = ""


def shannon_entropy(probs: dict[str, float]) -> float:
    h = 0.0
    for p in probs.values():
        if p > 1e-15:
            h -= p * math.log2(p)
    return h


def likelihood(predicted: Any, observed: Any, reliability: float, n_outcomes: int) -> float:
    """Verosimilitud P(Y = observed | h, oracle) con soporte para oráculos imperfectos."""
    k = max(2, n_outcomes)
    if predicted == observed:
        return reliability
    return (1.0 - reliability) / float(k - 1)


def null_likelihood(n_outcomes: int) -> float:
    """Verosimilitud de la hipótesis nula h_null (modelo uniforme sobre respuestas posibles)."""
    return 1.0 / float(max(2, n_outcomes))


def posterior_after(
    prior: dict[str, float],
    probe: Probe,
    observed: Any,
) -> dict[str, float]:
    """Actualización bayesiana exacta sobre H U {h_null}."""
    r = probe.oracle.reliability
    k = max(2, len(probe.possible_outcomes))
    unnorm: dict[str, float] = {}
    for hid, p in prior.items():
        if p <= 0.0:
            unnorm[hid] = 0.0
            continue
        if hid == "__NULL__":
            unnorm[hid] = p * null_likelihood(k)
        else:
            pred = probe.hyp_predictions[hid]
            unnorm[hid] = p * likelihood(pred, observed, r, k)
    z = sum(unnorm.values())
    if z <= 1e-18:
        # Todas las hipótesis en H recibieron verosimilitud 0 -> toda la masa pasa a __NULL__
        return {hid: (1.0 if hid == "__NULL__" else 0.0) for hid in prior}
    return {hid: v / z for hid, v in unnorm.items()}


def expected_information_gain(prior: dict[str, float], probe: Probe) -> float:
    """Ganancia de información esperada I(H; Y_{q,o} | E) en bits (exacta)."""
    h_before = shannon_entropy(prior)
    r = probe.oracle.reliability
    outcomes = probe.possible_outcomes
    k = max(2, len(outcomes))

    expected_h_after = 0.0
    for y in outcomes:
        # P(Y = y | E) = sum_h P(h | E) P(Y = y | h)
        p_y = 0.0
        for hid, p_h in prior.items():
            if p_h <= 0.0:
                continue
            if hid == "__NULL__":
                p_y += p_h * null_likelihood(k)
            else:
                p_y += p_h * likelihood(probe.hyp_predictions[hid], y, r, k)
        if p_y <= 1e-15:
            continue
        post_y = posterior_after(prior, probe, y)
        expected_h_after += p_y * shannon_entropy(post_y)

    return max(0.0, h_before - expected_h_after)


def sample_oracle_outcome(probe: Probe, rng: random.Random) -> tuple[Any, bool]:
    """Simula respuesta de un oráculo (determinista si reliability==1.0, ruidoso si < 1.0)."""
    if probe.oracle.reliability >= 1.0 or rng.random() <= probe.oracle.reliability:
        return probe.true_outcome, True
    wrong_choices = [o for o in probe.possible_outcomes if o != probe.true_outcome]
    if not wrong_choices:
        return probe.true_outcome, True
    return rng.choice(wrong_choices), False


def run_policy(
    policy: str,
    hypotheses: list[Hypothesis],
    probes: list[Probe],
    config: AcquisitionConfig,
    seed: int = 0,
    oracle_rng_seed: int | None = None,
) -> AcquisitionResult:
    """Ejecuta una política de adquisición (P0, P1, P2 o P3) bajo condiciones idénticas."""
    assert policy in ("P0", "P1", "P2", "P3"), f"Política desconocida: {policy}"
    t0 = time.perf_counter()
    pol_rng = random.Random(seed)
    ora_rng = random.Random(seed if oracle_rng_seed is None else oracle_rng_seed)

    # Prior uniforme sobre H + prior_null explícito sobre __NULL__
    m = len(hypotheses)
    p_each = (1.0 - config.prior_null) / float(m) if m > 0 else 0.0
    posterior: dict[str, float] = {h.hyp_id: p_each for h in hypotheses}
    posterior["__NULL__"] = config.prior_null if m > 0 else 1.0

    remaining = list(probes)
    total_api = 0.0
    total_ms = 0.0
    total_eff = 0.0
    steps: list[StepLog] = []
    stop_reason = ""

    def best_non_null() -> tuple[str, float]:
        non_null = [(k, v) for k, v in posterior.items() if k != "__NULL__"]
        if not non_null:
            return "__NULL__", 0.0
        return max(non_null, key=lambda kv: kv[1])

    for step_idx in range(1, config.max_queries + 1):
        top_id, top_prob = best_non_null()
        null_prob = posterior["__NULL__"]
        if top_prob >= config.accept_threshold and null_prob < config.max_null_for_accept:
            stop_reason = f"accepted:{top_id} (p={top_prob:.3f}, null={null_prob:.3f})"
            break
        if null_prob >= config.abstain_null_threshold:
            stop_reason = f"abstained_high_null (null={null_prob:.3f})"
            break

        affordable = [
            p for p in remaining if total_api + p.oracle.api_cost_usd <= config.budget_usd_cap + 1e-12
        ]
        if not affordable:
            stop_reason = "budget_or_pool_exhausted"
            break

        # Calcular EIG para cada prueba disponible
        scored: list[tuple[float, float, Probe]] = []
        for p in affordable:
            eig = expected_information_gain(posterior, p)
            eff_c = p.oracle.effective_cost()
            if policy == "P0":
                score = pol_rng.random()
            elif policy == "P1":
                # Menor coste efectivo primero (con pequeño ruido de desempate reproducible)
                score = -eff_c + pol_rng.random() * 1e-12
            elif policy == "P2":
                # Máximo desacuerdo / EIG ignorando el coste
                score = eig + pol_rng.random() * 1e-12
            else:  # P3: multifidelidad EIG / coste efectivo
                score = (eig / eff_c) + pol_rng.random() * 1e-12
            scored.append((score, eig, p))

        # Si ninguna prueba aporta información (solo para P2/P3; P0/P1 pueden gastar en redundantes!)
        max_eig = max(x[1] for x in scored)
        if policy in ("P2", "P3") and max_eig < config.min_eig_stop:
            stop_reason = f"no_informative_probes_left (max_eig={max_eig:.5f})"
            break

        scored.sort(key=lambda x: x[0], reverse=True)
        chosen_score, chosen_eig, chosen_probe = scored[0]
        remaining.remove(chosen_probe)

        observed, was_correct = sample_oracle_outcome(chosen_probe, ora_rng)
        posterior = posterior_after(posterior, chosen_probe, observed)

        total_api += chosen_probe.oracle.api_cost_usd
        total_ms += chosen_probe.oracle.compute_ms
        total_eff += chosen_probe.oracle.effective_cost()

        top_id, top_prob = best_non_null()
        steps.append(
            StepLog(
                step=step_idx,
                probe_id=chosen_probe.probe_id,
                oracle_id=chosen_probe.oracle.oracle_id,
                scope=chosen_probe.oracle.scope,
                api_cost_usd=chosen_probe.oracle.api_cost_usd,
                compute_ms=chosen_probe.oracle.compute_ms,
                observed_outcome=observed,
                oracle_was_correct=was_correct,
                eig_bits=round(chosen_eig, 6),
                score=round(chosen_score, 6),
                posterior_top_id=top_id,
                posterior_top_prob=round(top_prob, 6),
                posterior_null_prob=round(posterior["__NULL__"], 6),
            )
        )

    top_id, top_prob = best_non_null()
    null_prob = posterior["__NULL__"]
    if top_prob >= config.accept_threshold and null_prob < config.max_null_for_accept:
        decision = "compile"
        selected = top_id
        if not stop_reason:
            stop_reason = f"accepted:{top_id}"
    else:
        decision = "abstain"
        selected = None
        if not stop_reason:
            stop_reason = f"abstained_insufficient_evidence (top={top_prob:.3f}, null={null_prob:.3f})"

    wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return AcquisitionResult(
        policy=policy,
        decision=decision,
        selected_hyp_id=selected,
        posterior={k: round(v, 6) for k, v in posterior.items()},
        total_api_cost_usd=round(total_api, 6),
        total_compute_ms=round(total_ms, 2),
        total_effective_cost=round(total_eff, 6),
        queries_used=len(steps),
        wall_time_ms=wall_ms,
        steps=steps,
        stop_reason=stop_reason,
    )
