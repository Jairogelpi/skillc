"""INV-R02 (R02.03) — Evaluación experimental offline en 3 dominios + ablation study ($0.00 USD).

Dominios evaluados (estricta separación adquisición vs evaluación independiente; holdout_v2 NO abierto):
  - Dominio A (Controlado): 5 escenarios de estrés (A1 multifidelidad+redundancia, A2 h* ausente,
    A3 oráculos ruidosos, A4 cambio de esquema, A5 relación coste/información adversa).
  - Dominio B (Artefactos reales `enterprise-information-search`, 15 productos `dev` de `split.json`):
    8 productos en pool de adquisición vs 7 productos independientes en evaluación + variante `B_missing_h`.
  - Dominio C (Artefactos reales `fuzzy-match`, 10 casos congelados):
    5 casos en pool de adquisición vs 5 casos independientes en evaluación + variante `C_missing_h`.
  - Ablation study: P3 completo vs P3 sin hipótesis nula (`prior_null=0`) vs P3 asumiendo oráculo perfecto.

NOTA IMPORTANTE: Todos los costes `api_cost_usd` son SIMULADOS con tarifas de referencia
(`$0.002` consulta puntual, `$0.050` agente B1) y NO representan ahorros reales en vivo todavía.
"""

from __future__ import annotations

import difflib
import json
import random
import re
import statistics
from pathlib import Path
from typing import Any

from active_evidence import (
    AcquisitionConfig,
    Hypothesis,
    OracleContract,
    Probe,
    run_policy,
)

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
SPLIT_PATH = ROOT / "experiments/c3/evaluation/split.json"
FUZZY_CASES_PATH = ROOT / "experiments/c5_vertical/fuzzy_match/test_cases.json"
OUT_PATH = EXP_DIR / "inv_r02_results.json"

N_SEEDS = 30


def compute_f1(pred: set[str], exp: set[str]) -> float:
    if not pred and not exp:
        return 1.0
    if not pred or not exp:
        return 0.0
    inter = len(pred & exp)
    if inter == 0:
        return 0.0
    p = inter / len(pred)
    r = inter / len(exp)
    return 2.0 * p * r / (p + r)


def evaluate_policy_suite(
    name: str,
    hyps: list[Hypothesis],
    probes: list[Probe],
    true_hyp_id: str | None,
    eval_fn: Any,  # Callable[[str | None], float] -> calidad en conjunto independiente (0..1)
    cfg: AcquisitionConfig,
    policies: tuple[str, ...] = ("P0", "P1", "P2", "P3"),
    n_seeds: int = N_SEEDS,
) -> dict[str, Any]:
    """Corre las políticas sobre las mismas hipótesis, pruebas y semillas de oráculo."""
    by_pol: dict[str, Any] = {}
    for pol in policies:
        runs = []
        for s in range(n_seeds):
            res = run_policy(pol, hyps, probes, cfg, seed=1000 + s, oracle_rng_seed=5000 + s)
            # Calidad en conjunto independiente (si abstiene, fallback a B1 no se regala:
            # medimos calidad de compilación y registramos abstención explícitamente)
            compiled_quality = eval_fn(res.selected_hyp_id) if res.decision == "compile" else None
            silent_error = (
                res.decision == "compile"
                and (true_hyp_id is None or res.selected_hyp_id != true_hyp_id)
            )
            correct_compile = res.decision == "compile" and res.selected_hyp_id == true_hyp_id
            correct_abstain = res.decision == "abstain" and true_hyp_id is None
            runs.append(
                {
                    "decision": res.decision,
                    "selected": res.selected_hyp_id,
                    "api_cost_usd": res.total_api_cost_usd,
                    "compute_ms": res.total_compute_ms,
                    "queries": res.queries_used,
                    "wall_ms": res.wall_time_ms,
                    "compiled_quality": compiled_quality,
                    "silent_error": silent_error,
                    "correct_compile": correct_compile,
                    "correct_abstain": correct_abstain,
                    "stop_reason": res.stop_reason,
                }
            )

        compiled_qs = [r["compiled_quality"] for r in runs if r["compiled_quality"] is not None]
        # Calidad efectiva asumiendo fallback seguro al agente de referencia (calidad=0.90) si abstiene
        eff_qs = [
            r["compiled_quality"] if r["compiled_quality"] is not None else 0.90
            for r in runs
        ]
        by_pol[pol] = {
            "n_seeds": n_seeds,
            "mean_api_cost_usd_simulated": round(statistics.mean(r["api_cost_usd"] for r in runs), 6),
            "median_api_cost_usd_simulated": round(statistics.median(r["api_cost_usd"] for r in runs), 6),
            "mean_compute_ms": round(statistics.mean(r["compute_ms"] for r in runs), 2),
            "mean_queries": round(statistics.mean(r["queries"] for r in runs), 2),
            "mean_wall_ms": round(statistics.mean(r["wall_ms"] for r in runs), 3),
            "compile_rate": round(sum(1 for r in runs if r["decision"] == "compile") / n_seeds, 4),
            "abstain_rate": round(sum(1 for r in runs if r["decision"] == "abstain") / n_seeds, 4),
            "correct_compile_rate": round(sum(1 for r in runs if r["correct_compile"]) / n_seeds, 4),
            "correct_abstain_rate": round(sum(1 for r in runs if r["correct_abstain"]) / n_seeds, 4),
            "silent_error_rate": round(sum(1 for r in runs if r["silent_error"]) / n_seeds, 4),
            "mean_compiled_quality_independent": round(statistics.mean(compiled_qs), 4) if compiled_qs else None,
            "mean_effective_quality_with_fallback": round(statistics.mean(eff_qs), 4),
        }

    # Calcular ahorro relativo de P3 frente a P0, P1, P2 (si fueron evaluadas)
    savings = {}
    if "P3" in by_pol:
        p3_c = by_pol["P3"]["mean_api_cost_usd_simulated"]
        for base in ("P0", "P1", "P2"):
            if base not in by_pol:
                continue
            bc = by_pol[base]["mean_api_cost_usd_simulated"]
            savings[f"vs_{base}_pct"] = round(((bc - p3_c) / bc) * 100.0, 2) if bc > 1e-9 else 0.0

    return {
        "scenario": name,
        "true_hyp_id": true_hyp_id,
        "n_hypotheses": len(hyps),
        "n_probes": len(probes),
        "policies": by_pol,
        "p3_simulated_api_cost_savings": savings,
    }


# =============================================================================
# DOMINIO A: Problemas controlados con reglas conocidas y 5 escenarios de estrés
# =============================================================================
def build_domain_a_scenarios() -> list[dict[str, Any]]:
    o_schema = OracleContract("schema_probe", "schema_probe", 0.0, 5.0, 1.0, "schema_coverage")
    o_local = OracleContract("local_check", "local_deterministic", 0.0, 15.0, 1.0, "local_invariant")
    o_sem = OracleContract("semantic_single", "semantic_single", 0.002, 800.0, 0.90, "single_case_semantic")
    o_b1 = OracleContract("agent_b1", "full_agent_b1", 0.050, 12000.0, 0.92, "end_to_end_agent")

    # 6 hipótesis estructuradas (reglas sobre tuplas (doc_type, has_alias, has_thanks))
    hyps = [
        Hypothesis("H_const", "always vision", lambda x: x[0] == "vision"),
        Hypothesis("H_list4", "fixed list without prd", lambda x: x[0] in ("vision", "market", "tech", "design")),
        Hypothesis("H_literal", "requires literal product name (fails on alias)", lambda x: not x[1]),
        Hypothesis("H_all_part", "dynamic type, includes thank-you replies", lambda x: True),
        Hypothesis("H_true", "dynamic type + excludes thank-you replies", lambda x: not x[2]),
        Hypothesis("H_strict", "dynamic type + fails on alias & thanks", lambda x: (not x[1]) and (not x[2])),
    ]

    # Conjunto de evaluación independiente (12 casos balanceados, incluye cambio de esquema "security_spec")
    eval_cases_std = [
        (dt, al, th)
        for dt in ("vision", "prd", "market")
        for al in (False, True)
        for th in (False, True)
    ]
    eval_cases_shift = [
        (dt, al, th)
        for dt in ("prd", "security_spec", "compliance_audit")
        for al in (False, True)
        for th in (False, True)
    ]

    def make_eval_fn(eval_set: list[tuple[str, bool, bool]], true_fn: Any):
        def _eval(hid: str | None) -> float:
            if hid is None:
                return 0.0
            h = next(x for x in hyps if x.hyp_id == hid)
            ok = sum(1 for x in eval_set if h.predict(x) == true_fn(x))
            return ok / len(eval_set)
        return _eval

    true_fn = lambda x: not x[2]

    def make_probe(pid: str, ora: OracleContract, x: tuple[str, bool, bool], world_fn: Any) -> Probe:
        preds = {h.hyp_id: h.predict(x) for h in hyps}
        return Probe(pid, ora, x, preds, world_fn(x), (False, True))

    # Pool multifidelidad con 50% de pruebas redundantes (where all hyps agree on ("vision", False, False) -> True)
    probes_a1 = [
        # Pruebas baratas de esquema/invariante local que discriminan H_const, H_list4, H_literal, H_strict
        make_probe("a1_schema_prd", o_schema, ("prd", False, False), true_fn),
        make_probe("a1_local_alias", o_local, ("market", True, False), true_fn),
        make_probe("a1_schema_market", o_schema, ("market", False, False), true_fn),
        # Pruebas semánticas ($0.002) que discriminan H_all_part vs H_true
        make_probe("a1_sem_thanks_1", o_sem, ("vision", False, True), true_fn),
        make_probe("a1_sem_thanks_2", o_sem, ("prd", True, True), true_fn),
        make_probe("a1_sem_thanks_3", o_sem, ("market", False, True), true_fn),
        # Pruebas caras B1 ($0.050)
        make_probe("a1_b1_1", o_b1, ("prd", True, True), true_fn),
        make_probe("a1_b1_2", o_b1, ("market", True, True), true_fn),
        make_probe("a1_b1_3", o_b1, ("vision", True, True), true_fn),
        # 9 pruebas REDUNDANTES (todas predicen True, incluidos oráculos baratos y caros)
        *[make_probe(f"a1_red_cheap_{i}", o_schema, ("vision", False, False), true_fn) for i in range(4)],
        *[make_probe(f"a1_red_sem_{i}", o_sem, ("vision", False, False), true_fn) for i in range(3)],
        *[make_probe(f"a1_red_b1_{i}", o_b1, ("vision", False, False), true_fn) for i in range(2)],
    ]

    cfg_std = AcquisitionConfig(prior_null=0.15, accept_threshold=0.88, max_null_for_accept=0.12, abstain_null_threshold=0.45, budget_usd_cap=0.25, max_queries=12)

    results = []
    # A1: Estándar multifidelidad + redundancia
    results.append(evaluate_policy_suite("A1_multifidelity_with_redundancy", hyps, probes_a1, "H_true", make_eval_fn(eval_cases_std, true_fn), cfg_std))

    # A2: Ausencia de hipótesis correcta (h* ∉ H): el mundo real requiere `x[0] == "prd" and x[2]` (ninguna h en H coincide)
    hyps_no_true = [h for h in hyps if h.hyp_id != "H_true"]
    probes_a2 = [
        Probe(p.probe_id, p.oracle, p.query_input, {k: v for k, v in p.hyp_predictions.items() if k != "H_true"}, p.true_outcome, p.possible_outcomes)
        for p in probes_a1
    ]
    results.append(evaluate_policy_suite("A2_missing_true_hypothesis", hyps_no_true, probes_a2, None, make_eval_fn(eval_cases_std, true_fn), cfg_std))

    # A3: Oráculos imperfectos/ruidosos (sem r=0.80, b1 r=0.85, local r=0.90)
    o_local_n = OracleContract("local_noisy", "local_deterministic", 0.0, 15.0, 0.90, "local_noisy")
    o_sem_n = OracleContract("sem_noisy", "semantic_single", 0.002, 800.0, 0.80, "sem_noisy")
    o_b1_n = OracleContract("b1_noisy", "full_agent_b1", 0.050, 12000.0, 0.85, "b1_noisy")
    probes_a3 = [
        make_probe("a3_loc_1", o_local_n, ("prd", False, False), true_fn),
        make_probe("a3_loc_2", o_local_n, ("market", True, False), true_fn),
        make_probe("a3_loc_3", o_local_n, ("prd", True, False), true_fn),
        make_probe("a3_sem_1", o_sem_n, ("vision", False, True), true_fn),
        make_probe("a3_sem_2", o_sem_n, ("prd", True, True), true_fn),
        make_probe("a3_sem_3", o_sem_n, ("market", False, True), true_fn),
        make_probe("a3_sem_4", o_sem_n, ("prd", False, True), true_fn),
        make_probe("a3_b1_1", o_b1_n, ("prd", True, True), true_fn),
        make_probe("a3_b1_2", o_b1_n, ("market", True, True), true_fn),
        make_probe("a3_red_1", o_local_n, ("vision", False, False), true_fn),
        make_probe("a3_red_2", o_b1_n, ("vision", False, False), true_fn),
    ]
    results.append(evaluate_policy_suite("A3_imperfect_noisy_oracles", hyps, probes_a3, "H_true", make_eval_fn(eval_cases_std, true_fn), cfg_std))

    # A4: Cambio de esquema en evaluación independiente (eval_cases_shift tiene tipos nuevos "security_spec", "compliance_audit")
    results.append(evaluate_policy_suite("A4_schema_shift_independent_eval", hyps, probes_a1, "H_true", make_eval_fn(eval_cases_shift, true_fn), cfg_std))

    # A5: Escenario adverso — las pruebas baratas SOLO distinguen 1 hipótesis marginal, mientras las pruebas caras distinguen casi todas
    # (y presupuesto ajustado $0.06 para evaluar honestamente cuándo P3 tiene menos margen frente a P2/P1)
    o_cheap_weak = OracleContract("cheap_weak", "schema_probe", 0.0, 20.0, 0.70, "weak_hint")
    probes_a5 = [
        make_probe("a5_weak_1", o_cheap_weak, ("market", False, False), true_fn),
        make_probe("a5_weak_2", o_cheap_weak, ("market", False, False), true_fn),
        make_probe("a5_sem_1", o_sem, ("prd", False, False), true_fn),
        make_probe("a5_sem_2", o_sem, ("market", True, False), true_fn),
        make_probe("a5_sem_3", o_sem, ("vision", False, True), true_fn),
        make_probe("a5_sem_4", o_sem, ("prd", True, True), true_fn),
        make_probe("a5_b1_1", o_b1, ("prd", True, True), true_fn),
        make_probe("a5_b1_2", o_b1, ("market", True, True), true_fn),
    ]
    cfg_tight = AcquisitionConfig(prior_null=0.15, accept_threshold=0.88, max_null_for_accept=0.12, abstain_null_threshold=0.45, budget_usd_cap=0.06, max_queries=8)
    results.append(evaluate_policy_suite("A5_adverse_weak_cheap_tight_budget", hyps, probes_a5, "H_true", make_eval_fn(eval_cases_std, true_fn), cfg_tight))

    return results


# =============================================================================
# DOMINIO B: Artefactos reales `enterprise-information-search` (15 productos dev)
# =============================================================================
def build_domain_b_scenarios() -> list[dict[str, Any]]:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_products = list(split["dev_products"])
    assert len(dev_products) == 15
    # Partición estricta: 8 adquisición vs 7 evaluación independiente (holdout_v2 NUNCA tocado!)
    acq_products = dev_products[:8]
    eval_products = dev_products[8:]

    emp_raw = json.loads((DATA_DIR / "metadata/employee.json").read_text(encoding="utf-8"))
    by_id = {eid: (info if isinstance(info, dict) else {"name": str(info)}) for eid, info in emp_raw.items()}

    def load_prod(p: str) -> dict:
        return json.loads((DATA_DIR / "products" / f"{p}.json").read_text(encoding="utf-8"))

    def ground_truth_reviewers(obj: dict, doc_type: str) -> set[str]:
        docs = [d for d in obj.get("documents", []) if d.get("type") == doc_type]
        if not docs:
            return set()
        docs.sort(key=lambda d: str(d.get("date", "")))
        target = docs[-1]
        author_id = target.get("author", "")
        mtgs = [m for m in obj.get("meeting_transcripts", []) if m.get("document_type") == doc_type]
        rev = set()
        if author_id:
            rev.add(author_id)
        for m in mtgs:
            transcript = m.get("transcript", "")
            speakers = {
                line.split(":", 1)[0].strip().lower()
                for line in transcript.splitlines()
                if ":" in line and len(line.split(":", 1)[0].split()) <= 3
            }
            for pid in m.get("participants", []):
                pname = str(by_id.get(pid, {}).get("name", "")).lower()
                if pname and pname in speakers:
                    rev.add(pid)
        return rev

    # 5 hipótesis reales inspiradas directamente en los ejecutores reales de C3, C5.05 y C5.06.02
    def h1_always_vision(inp: tuple[str, dict, str]) -> set[str]:
        _, obj, _ = inp
        return ground_truth_reviewers(obj, "Product Vision Document")

    def h2_fixed4_no_prd(inp: tuple[str, dict, str]) -> set[str]:
        _, obj, dt = inp
        if dt.lower() not in ("product vision document", "market research report", "technical specifications document", "system design document"):
            return set()
        return ground_truth_reviewers(obj, dt)

    def h3_literal_product_filter(inp: tuple[str, dict, str]) -> set[str]:
        prod, obj, dt = inp
        docs = [
            d for d in obj.get("documents", [])
            if d.get("type") == dt and prod.lower() in (str(d.get("id", "")) + " " + str(d.get("content", ""))).lower()
        ]
        if not docs:
            return set()
        return ground_truth_reviewers(obj, dt)

    def h4_dynamic_all_participants(inp: tuple[str, dict, str]) -> set[str]:
        _, obj, dt = inp
        docs = [d for d in obj.get("documents", []) if d.get("type") == dt]
        if not docs:
            return set()
        docs.sort(key=lambda d: str(d.get("date", "")))
        out = {docs[-1].get("author", "")} - {""}
        for m in obj.get("meeting_transcripts", []):
            if m.get("document_type") == dt:
                out.update(m.get("participants", []))
        return out

    def h5_dynamic_active_speakers(inp: tuple[str, dict, str]) -> set[str]:
        _, obj, dt = inp
        return ground_truth_reviewers(obj, dt)

    hyps = [
        Hypothesis("H1_always_vision", "Always queries Product Vision Document", h1_always_vision),
        Hypothesis("H2_fixed4_no_prd", "Closed list of 4 doc types omitting PRD (C5.06.02 failure)", h2_fixed4_no_prd),
        Hypothesis("H3_literal_filter", "Literal commercial product name filter (C5.05 failure)", h3_literal_product_filter),
        Hypothesis("H4_all_participants", "Dynamic doc type, includes non-speaking participants", h4_dynamic_all_participants),
        Hypothesis("H5_dynamic_active", "Dynamic doc type + active speakers in transcript", h5_dynamic_active_speakers),
    ]

    # Construir casos de evaluación independiente sobre los 7 productos NUNCA vistos en adquisición
    doc_types = ["Product Vision Document", "Market Research Report", "Product Requirements Document", "Technical Specifications Document"]
    eval_cases = []
    for i, p in enumerate(eval_products):
        obj = load_prod(p)
        dt = doc_types[i % len(doc_types)]
        gt = ground_truth_reviewers(obj, dt)
        eval_cases.append(((p, obj, dt), gt))

    def eval_b(hid: str | None) -> float:
        if hid is None:
            return 0.0
        h = next(x for x in hyps if x.hyp_id == hid)
        return statistics.mean(compute_f1(h.predict(inp), gt) for inp, gt in eval_cases)

    # Construir pool de pruebas reales sobre los 8 productos de adquisición
    o_schema = OracleContract("schema_doc_type", "schema_probe", 0.0, 6.0, 1.0, "doc_type_non_empty_coverage")
    o_local = OracleContract("local_non_empty", "local_deterministic", 0.0, 12.0, 1.0, "non_empty_extraction_on_alias")
    o_sem = OracleContract("semantic_verify", "semantic_single", 0.002, 850.0, 0.90, "f1_ge_095_on_case")
    o_b1 = OracleContract("agent_b1_e2e", "full_agent_b1", 0.050, 12000.0, 0.92, "e2e_match_on_case")

    probes_b: list[Probe] = []
    for idx, p in enumerate(acq_products):
        obj = load_prod(p)
        dt = doc_types[idx % len(doc_types)]
        inp = (p, obj, dt)
        gt = ground_truth_reviewers(obj, dt)
        # 1. Schema/non-empty local probe ($0): ¿devuelve conjunto no vacío para este producto y doc_type?
        preds_non_empty = {h.hyp_id: (len(h.predict(inp)) > 0) for h in hyps}
        probes_b.append(Probe(f"b_local_{p}_{idx}", o_local if idx % 2 == 0 else o_schema, (p, dt), preds_non_empty, len(gt) > 0, (False, True)))
        # 2. Semantic single-call probe ($0.002): ¿F1 >= 0.95 en este caso?
        preds_f1 = {h.hyp_id: (compute_f1(h.predict(inp), gt) >= 0.95) for h in hyps}
        probes_b.append(Probe(f"b_sem_{p}_{idx}", o_sem, (p, dt), preds_f1, True, (False, True)))
        # 3. Full agent B1 probe ($0.050) para la mitad de productos
        if idx < 4:
            probes_b.append(Probe(f"b_b1_{p}_{idx}", o_b1, (p, dt), preds_f1, True, (False, True)))

    cfg_b = AcquisitionConfig(prior_null=0.15, accept_threshold=0.88, max_null_for_accept=0.12, abstain_null_threshold=0.45, budget_usd_cap=0.25, max_queries=12)

    out = [
        evaluate_policy_suite("B1_real_enterprise_search_dev_split", hyps, probes_b, "H5_dynamic_active", eval_b, cfg_b)
    ]

    # Variante B2_missing_h: quitar H5 para comprobar abstención real en datos reales
    hyps_no_h5 = [h for h in hyps if h.hyp_id != "H5_dynamic_active"]
    probes_b_no_h5 = [
        Probe(pr.probe_id, pr.oracle, pr.query_input, {k: v for k, v in pr.hyp_predictions.items() if k != "H5_dynamic_active"}, pr.true_outcome, pr.possible_outcomes)
        for pr in probes_b
    ]
    out.append(evaluate_policy_suite("B2_real_enterprise_search_missing_true_h", hyps_no_h5, probes_b_no_h5, None, eval_b, cfg_b))
    return out


# =============================================================================
# DOMINIO C: Artefactos reales `fuzzy-match` (10 casos congelados: 5 acq vs 5 eval)
# =============================================================================
def build_domain_c_scenarios() -> list[dict[str, Any]]:
    raw = json.loads(FUZZY_CASES_PATH.read_text(encoding="utf-8"))
    acq_cases = [c for c in raw if c.get("split") == "dev"]
    eval_cases = [c for c in raw if c.get("split") != "dev"]
    assert len(acq_cases) == 5 and len(eval_cases) == 5

    def norm_basic(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()

    def norm_corp(s: str) -> str:
        s2 = norm_basic(s)
        toks = [t for t in s2.split() if t not in ("inc", "llc", "ltd", "corp", "corporation", "co", "company", "the")]
        return " ".join(toks) if toks else s2

    def make_fuzzy_hyp(mode: str):
        def _pred(inp: dict) -> dict[str, str | None]:
            clean = inp["clean_names"]
            cutoff = float(inp.get("cutoff", 0.6))
            out_m: dict[str, str | None] = {}
            for q in inp["dirty_names"]:
                if mode == "exact_case":
                    out_m[q] = q if q in clean else None
                elif mode == "exact_lower":
                    out_m[q] = next((c for c in clean if c.lower().strip() == q.lower().strip()), None)
                elif mode == "substring":
                    ql = norm_basic(q)
                    out_m[q] = next((c for c in clean if ql and (ql in norm_basic(c) or norm_basic(c) in ql)), None)
                elif mode == "ratio_strict_090":
                    best, sc = None, 0.0
                    for c in clean:
                        r = difflib.SequenceMatcher(None, norm_basic(q), norm_basic(c)).ratio()
                        if r > sc:
                            best, sc = c, r
                    out_m[q] = best if sc >= 0.90 else None
                else:  # norm_corp + cutoff + token/containment
                    qn = norm_corp(q)
                    best, sc = None, 0.0
                    for c in clean:
                        cn = norm_corp(c)
                        r = difflib.SequenceMatcher(None, qn, cn).ratio()
                        if qn and cn and (qn in cn or cn in qn):
                            r = max(r, 0.85)
                        if r > sc:
                            best, sc = c, r
                    out_m[q] = best if sc >= cutoff else None
            return out_m
        return _pred

    hyps = [
        Hypothesis("F1_exact_case", "Exact case-sensitive match", make_fuzzy_hyp("exact_case")),
        Hypothesis("F2_exact_lower", "Case-insensitive exact match", make_fuzzy_hyp("exact_lower")),
        Hypothesis("F3_substring", "Normalized substring match", make_fuzzy_hyp("substring")),
        Hypothesis("F4_ratio_090", "SequenceMatcher >= 0.90 without suffix stripping", make_fuzzy_hyp("ratio_strict_090")),
        Hypothesis("F5_corp_norm_cutoff", "Corporate suffix normalization + containment + cutoff", make_fuzzy_hyp("corp_norm")),
    ]

    def eval_c(hid: str | None) -> float:
        if hid is None:
            return 0.0
        h = next(x for x in hyps if x.hyp_id == hid)
        ok = sum(1 for c in eval_cases if h.predict(c["input_json"]) == c["expected_json"].get("matches"))
        return ok / len(eval_cases)

    o_prop = OracleContract("local_prop", "local_deterministic", 0.0, 3.0, 1.0, "non_null_count_matches")
    o_sem = OracleContract("llm_check", "semantic_single", 0.002, 600.0, 0.92, "case_match")
    o_b1 = OracleContract("agent_b1", "full_agent_b1", 0.015, 4000.0, 0.94, "e2e_match")

    probes_c: list[Probe] = []
    for idx, c in enumerate(acq_cases):
        inp = c["input_json"]
        exp = c["expected_json"].get("matches", {})
        exp_nn = sum(1 for v in exp.values() if v is not None)
        # Propiedad local barata ($0): ¿coincide el nº de matches no nulos?
        preds_nn = {h.hyp_id: (sum(1 for v in h.predict(inp).values() if v is not None) == exp_nn) for h in hyps}
        probes_c.append(Probe(f"c_local_{idx}", o_prop, inp, preds_nn, True, (False, True)))
        # Verificación puntual ($0.002): ¿coincide exactamente con expected?
        preds_eq = {h.hyp_id: (h.predict(inp) == exp) for h in hyps}
        probes_c.append(Probe(f"c_sem_{idx}", o_sem, inp, preds_eq, True, (False, True)))
        # Oráculo caro B1 ($0.015)
        if idx < 3:
            probes_c.append(Probe(f"c_b1_{idx}", o_b1, inp, preds_eq, True, (False, True)))

    cfg_c = AcquisitionConfig(prior_null=0.15, accept_threshold=0.88, max_null_for_accept=0.12, abstain_null_threshold=0.45, budget_usd_cap=0.10, max_queries=10)
    out = [
        evaluate_policy_suite("C1_real_fuzzy_match_split", hyps, probes_c, "F5_corp_norm_cutoff", eval_c, cfg_c)
    ]
    hyps_no_f5 = [h for h in hyps if h.hyp_id != "F5_corp_norm_cutoff"]
    probes_c_no_f5 = [
        Probe(pr.probe_id, pr.oracle, pr.query_input, {k: v for k, v in pr.hyp_predictions.items() if k != "F5_corp_norm_cutoff"}, pr.true_outcome, pr.possible_outcomes)
        for pr in probes_c
    ]
    out.append(evaluate_policy_suite("C2_real_fuzzy_match_missing_true_h", hyps_no_f5, probes_c_no_f5, None, eval_c, cfg_c))
    return out


# =============================================================================
# ABLATION STUDY: efecto de `h_null` y del modelado de fiabilidad del oráculo
# =============================================================================
def run_ablation(domain_a_res: list[dict[str, Any]]) -> dict[str, Any]:
    # Reutilizar A2 (h* ausente) sin h_null y A3 (oráculos ruidosos) asumiendo reliability=1.0
    o_schema = OracleContract("schema_probe", "schema_probe", 0.0, 5.0, 1.0, "schema")
    o_sem = OracleContract("semantic_single", "semantic_single", 0.002, 800.0, 0.90, "sem")
    o_b1 = OracleContract("agent_b1", "full_agent_b1", 0.050, 12000.0, 0.92, "b1")
    hyps = [
        Hypothesis("H_const", "always vision", lambda x: x[0] == "vision"),
        Hypothesis("H_list4", "fixed list", lambda x: x[0] in ("vision", "market", "tech", "design")),
        Hypothesis("H_literal", "no alias", lambda x: not x[1]),
        Hypothesis("H_all_part", "all", lambda x: True),
        Hypothesis("H_true", "dynamic no thanks", lambda x: not x[2]),
    ]
    true_fn = lambda x: not x[2]
    eval_cases = [(dt, al, th) for dt in ("vision", "prd", "market") for al in (False, True) for th in (False, True)]

    def eval_fn(hid: str | None) -> float:
        if hid is None:
            return 0.0
        h = next(x for x in hyps if x.hyp_id == hid)
        return sum(1 for x in eval_cases if h.predict(x) == true_fn(x)) / len(eval_cases)

    # Ablation 1: A2 (h* ausente) con prior_null=0.0 vs prior_null=0.15
    hyps_no_true = [h for h in hyps if h.hyp_id != "H_true"]
    probes_missing = [
        Probe("p1", o_schema, ("prd", False, False), {h.hyp_id: h.predict(("prd", False, False)) for h in hyps_no_true}, True, (False, True)),
        Probe("p2", o_schema, ("market", True, False), {h.hyp_id: h.predict(("market", True, False)) for h in hyps_no_true}, True, (False, True)),
        Probe("p3", o_sem, ("vision", False, True), {h.hyp_id: h.predict(("vision", False, True)) for h in hyps_no_true}, False, (False, True)),
        Probe("p4", o_sem, ("prd", True, True), {h.hyp_id: h.predict(("prd", True, True)) for h in hyps_no_true}, False, (False, True)),
        Probe("p5", o_b1, ("prd", True, True), {h.hyp_id: h.predict(("prd", True, True)) for h in hyps_no_true}, False, (False, True)),
    ]
    cfg_with_null = AcquisitionConfig(prior_null=0.15)
    cfg_no_null = AcquisitionConfig(prior_null=0.0, max_null_for_accept=0.01, abstain_null_threshold=0.99)
    ab_null_on = evaluate_policy_suite("Ablation_A2_with_null_hyp", hyps_no_true, probes_missing, None, eval_fn, cfg_with_null, policies=("P3",))
    ab_null_off = evaluate_policy_suite("Ablation_A2_without_null_hyp", hyps_no_true, probes_missing, None, eval_fn, cfg_no_null, policies=("P3",))

    # Ablation 2: Oráculo ruidoso (real r=0.80) modelado correctamente vs asumido perfecto (r=1.0)
    # Simular que el oráculo se equivoca en la prueba 1 y acierta en las demás
    o_noisy_real = OracleContract("sem_noisy", "semantic_single", 0.002, 800.0, 0.80, "sem")
    o_naive_perf = OracleContract("sem_naive_1", "semantic_single", 0.002, 800.0, 1.0, "sem")
    # En 30 semillas, contar cuántas veces P3 con r=0.80 recupera H_true vs r=1.0 rígido (con ruido externo inyectado)
    rng = random.Random(42)
    recovered_bayesian = 0
    recovered_rigid = 0
    for s in range(N_SEEDS):
        # Construir 4 pruebas sobre ("vision", False, True) donde true=False; en 20% de las pruebas, el oráculo devuelve ruido
        flips = [rng.random() < 0.20 for _ in range(4)]
        probes_b = []
        probes_r = []
        for i, fl in enumerate(flips):
            obs = True if fl else False
            preds = {h.hyp_id: h.predict(("vision", False, True)) for h in hyps}
            # Para inyectar el mismo ruido exacto, pasamos true_outcome=obs con reliability=0.80 vs 1.0 en posterior
            probes_b.append(Probe(f"n{i}", OracleContract("s", "semantic_single", 0.002, 800.0, 0.80, "s"), None, preds, obs, (False, True)))
            probes_r.append(Probe(f"n{i}", OracleContract("s", "semantic_single", 0.002, 800.0, 1.0, "s"), None, preds, obs, (False, True)))
        # Añadir 2 pruebas limpias de esquema
        for j, x in enumerate([("prd", False, False), ("market", True, False)]):
            preds = {h.hyp_id: h.predict(x) for h in hyps}
            probes_b.append(Probe(f"s{j}", o_schema, x, preds, True, (False, True)))
            probes_r.append(Probe(f"s{j}", o_schema, x, preds, True, (False, True)))
        # Evaluar actualización determinista sobre la secuencia observada (sin doble ruido)
        from active_evidence import posterior_after
        post_b = {h.hyp_id: 0.85 / len(hyps) for h in hyps}
        post_b["__NULL__"] = 0.15
        post_r = dict(post_b)
        for pb, pr in zip(probes_b, probes_r):
            post_b = posterior_after(post_b, pb, pb.true_outcome)
            post_r = posterior_after(post_r, pr, pr.true_outcome)
        if max((k for k in post_b if k != "__NULL__"), key=lambda k: post_b[k]) == "H_true" and post_b["H_true"] >= 0.70:
            recovered_bayesian += 1
        if max((k for k in post_r if k != "__NULL__"), key=lambda k: post_r[k]) == "H_true" and post_r["H_true"] >= 0.70:
            recovered_rigid += 1

    return {
        "null_hypothesis_ablation": {
            "with_h_null_abstain_rate": ab_null_on["policies"]["P3"]["abstain_rate"],
            "with_h_null_silent_error_rate": ab_null_on["policies"]["P3"]["silent_error_rate"],
            "without_h_null_abstain_rate": ab_null_off["policies"]["P3"]["abstain_rate"],
            "without_h_null_silent_error_rate": ab_null_off["policies"]["P3"]["silent_error_rate"],
        },
        "noisy_oracle_ablation_20pct_noise": {
            "bayesian_r080_recovery_rate": round(recovered_bayesian / N_SEEDS, 4),
            "rigid_r100_recovery_rate": round(recovered_rigid / N_SEEDS, 4),
        },
    }


def main() -> None:
    dom_a = build_domain_a_scenarios()
    dom_b = build_domain_b_scenarios()
    dom_c = build_domain_c_scenarios()
    ablation = run_ablation(dom_a)

    all_scenarios = dom_a + dom_b + dom_c
    out = {
        "phase": "INV-R02",
        "real_api_cost_usd": 0.0,
        "cost_disclaimer": "Todos los costes `api_cost_usd_simulated` son simulados con tarifas de referencia y NO representan ahorros reales en vivo.",
        "holdout_v2_opened": False,
        "n_seeds_per_scenario": N_SEEDS,
        "scenarios": all_scenarios,
        "ablation": ablation,
    }
    OUT_PATH.write_bytes((json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    print("=== INV-R02 RESULTADOS OFFLINE ($0.00 USD API REAL) ===")
    for sc in all_scenarios:
        print(f"\n[{sc['scenario']}] (true={sc['true_hyp_id']}, hyps={sc['n_hypotheses']}, probes={sc['n_probes']})")
        for pol, m in sc["policies"].items():
            print(
                f"  {pol}: api_sim=${m['mean_api_cost_usd_simulated']:.5f}, q={m['mean_queries']:4.1f}, "
                f"comp={m['compile_rate']:.2f}, abst={m['abstain_rate']:.2f}, "
                f"err_sil={m['silent_error_rate']:.2f}, qual_ind={m['mean_compiled_quality_independent']}"
            )
        print(f"  P3 savings (sim API): {sc['p3_simulated_api_cost_savings']}")
    print("\n=== ABLATION ===")
    print(json.dumps(ablation, indent=2))


if __name__ == "__main__":
    main()
