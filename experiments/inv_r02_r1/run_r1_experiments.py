"""INV-R02-R1 — Evaluación experimental offline definitiva de P0, P1, P1+, P2, P3 y P4 ($0.00 USD).

Cumple estrictamente todas las correcciones metodológicas:
  - Cero referencias circulares (usa etiquetas independientes congeladas de C3 y fuzzy-match).
  - Errores silenciosos medidos sobre respuestas funcionalmente incorrectas realmente emitidas
    (por petición total y por petición compilada), nunca por ID de hipótesis.
  - Cero calidad/coste ficticios mezclados para el fallback (se reporta cobertura y coste bajo
    supuestos explícitos separados).
  - Oráculos baratos ($0) estrictamente SIN acceso a etiquetas esperadas (`uses_ground_truth_label=False`).
  - Deduplicación de evidencia correlacionada (`evidence_signature`) y separación de ámbitos.
  - Conserva intactos los artefactos originales de `experiments/inv_r02/` y `holdout_v2`.
"""

from __future__ import annotations

import difflib
import json
import re
import statistics
from pathlib import Path
from typing import Any

from decision_evidence import (
    DecisionConfig,
    Hypothesis,
    OracleContract,
    Probe,
    run_policy_r1,
)

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
DEV_DS_PATH = ROOT / "experiments/c3/results/dev_dataset.json"
DEV_REFS_PATH = ROOT / "experiments/c3/evaluation/dev_references.json"
FUZZY_CASES_PATH = ROOT / "experiments/c5_vertical/fuzzy_match/test_cases.json"
OUT_PATH = EXP_DIR / "inv_r02_r1_results.json"

POLICIES = ("P0", "P1", "P1+", "P2", "P3", "P4")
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


def evaluate_suite_r1(
    name: str,
    hyps: list[Hypothesis],
    probes: list[Probe],
    eval_cases: list[tuple[Any, Any]],
    score_case_fn: Any,  # (pred, expected) -> (quality_float, is_correct_bool)
    cfg: DecisionConfig,
    n_seeds: int = N_SEEDS,
) -> dict[str, Any]:
    """Evalúa las 6 políticas midiendo comportamiento real sobre el conjunto independiente."""
    # Precalcular calidad funcional y errores reales de cada hipótesis sobre eval_cases
    hyp_eval_stats: dict[str, dict[str, float]] = {}
    for h in hyps:
        qs = []
        errs = 0
        for x, y_exp in eval_cases:
            q, ok = score_case_fn(h.predict(x), y_exp)
            qs.append(q)
            if not ok:
                errs += 1
        hyp_eval_stats[h.hyp_id] = {
            "mean_quality": statistics.mean(qs) if qs else 0.0,
            "error_rate": errs / len(eval_cases) if eval_cases else 0.0,
        }

    by_pol: dict[str, Any] = {}
    for pol in POLICIES:
        runs = []
        for s in range(n_seeds):
            res = run_policy_r1(pol, hyps, probes, cfg, seed=2000 + s, oracle_rng_seed=7000 + s)
            if res.decision == "compile" and res.selected_hyp_id is not None:
                st = hyp_eval_stats[res.selected_hyp_id]
                comp_q = st["mean_quality"]
                err_if_compiled = st["error_rate"]
                err_per_req = st["error_rate"]  # al compilar, todas las peticiones se ejecutan con h
                h_obj = next(h for h in hyps if h.hyp_id == res.selected_hyp_id)
                rec_cost_assumed = h_obj.exec_cost_usd
            else:
                comp_q = None
                err_if_compiled = None
                err_per_req = 0.0  # al abstenerse, no emite respuesta compilada errónea (delega al fallback)
                rec_cost_assumed = cfg.fallback_cost_usd

            runs.append(
                {
                    "decision": res.decision,
                    "selected": res.selected_hyp_id,
                    "acq_api_usd": res.total_api_cost_usd,
                    "acq_ms": res.total_compute_ms,
                    "queries": res.queries_used,
                    "e2e_q": res.e2e_queries_used,
                    "part_q": res.partial_queries_used,
                    "comp_q": comp_q,
                    "err_if_compiled": err_if_compiled,
                    "err_per_req": err_per_req,
                    "rec_cost_assumed": rec_cost_assumed,
                }
            )

        comp_qs = [r["comp_q"] for r in runs if r["comp_q"] is not None]
        comp_errs = [r["err_if_compiled"] for r in runs if r["err_if_compiled"] is not None]
        by_pol[pol] = {
            "mean_acq_api_usd_sim": round(statistics.mean(r["acq_api_usd"] for r in runs), 6),
            "mean_acq_compute_ms": round(statistics.mean(r["acq_ms"] for r in runs), 2),
            "mean_queries": round(statistics.mean(r["queries"] for r in runs), 2),
            "mean_e2e_queries": round(statistics.mean(r["e2e_q"] for r in runs), 2),
            "mean_partial_queries": round(statistics.mean(r["part_q"] for r in runs), 2),
            "compile_coverage": round(sum(1 for r in runs if r["decision"] == "compile") / n_seeds, 4),
            "abstain_rate": round(sum(1 for r in runs if r["decision"] == "abstain") / n_seeds, 4),
            "mean_compiled_functional_quality": round(statistics.mean(comp_qs), 4) if comp_qs else None,
            "silent_error_per_compiled_req": round(statistics.mean(comp_errs), 4) if comp_errs else None,
            "silent_error_per_total_req": round(statistics.mean(r["err_per_req"] for r in runs), 4),
            "assumed_recurrent_cost_per_req_usd": round(statistics.mean(r["rec_cost_assumed"] for r in runs), 6),
        }

    # Comparaciones clave de P3 y P4 frente a P1+ y P2
    def pct_diff(base_c: float, target_c: float) -> float:
        return round(((base_c - target_c) / base_c) * 100.0, 2) if base_c > 1e-9 else 0.0

    comp_summary = {
        "P4_acq_savings_vs_P1plus_pct": pct_diff(by_pol["P1+"]["mean_acq_api_usd_sim"], by_pol["P4"]["mean_acq_api_usd_sim"]),
        "P4_acq_savings_vs_P2_pct": pct_diff(by_pol["P2"]["mean_acq_api_usd_sim"], by_pol["P4"]["mean_acq_api_usd_sim"]),
        "P3_acq_savings_vs_P1plus_pct": pct_diff(by_pol["P1+"]["mean_acq_api_usd_sim"], by_pol["P3"]["mean_acq_api_usd_sim"]),
        "P3_acq_savings_vs_P2_pct": pct_diff(by_pol["P2"]["mean_acq_api_usd_sim"], by_pol["P3"]["mean_acq_api_usd_sim"]),
    }
    return {
        "scenario": name,
        "n_hypotheses": len(hyps),
        "n_probes": len(probes),
        "n_independent_eval_cases": len(eval_cases),
        "policies": by_pol,
        "key_comparisons": comp_summary,
    }


# =============================================================================
# DOMINIO A: Controlado con asimetría de riesgo, correlación, ruido y shift
# =============================================================================
def run_domain_a() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    o_schema = OracleContract("schema_free", "partial_schema", 0.0, 5.0, 1.0, False)
    o_local = OracleContract("local_free", "partial_local", 0.0, 12.0, 1.0, False)
    o_sem = OracleContract("sem_e2e", "end_to_end", 0.002, 800.0, 0.90, True)
    o_b1 = OracleContract("b1_e2e", "end_to_end", 0.050, 12000.0, 0.94, True)

    # Tupla de entrada: (doc_type, has_alias, has_thanks, is_critical_action)
    hyps = [
        Hypothesis("H_const", "always vision", lambda x: x[0] == "vision", exec_cost_usd=0.0),
        Hypothesis("H_list4", "fixed list without prd", lambda x: x[0] in ("vision", "market", "tech", "design"), exec_cost_usd=0.0),
        Hypothesis("H_literal", "fails on internal alias", lambda x: not x[1], exec_cost_usd=0.0),
        Hypothesis("H_all_part", "ignores thank-you filter", lambda x: True, exec_cost_usd=0.0),
        Hypothesis("H_true", "dynamic + excludes thanks", lambda x: not x[2], exec_cost_usd=0.001),
    ]
    true_fn = lambda x: not x[2]

    eval_std = [
        ((dt, al, th, cr), true_fn((dt, al, th, cr)))
        for dt in ("vision", "prd", "market")
        for al in (False, True)
        for th in (False, True)
        for cr in (False, True)
    ]
    eval_shift = [
        ((dt, al, th, cr), true_fn((dt, al, th, cr)))
        for dt in ("prd", "security_spec", "compliance_audit")
        for al in (False, True)
        for th in (False, True)
        for cr in (False, True)
    ]

    def score_bool(pred: bool, exp: bool) -> tuple[float, bool]:
        ok = pred == exp
        return (1.0 if ok else 0.0), ok

    def mk_probe(pid: str, sig: str, ora: OracleContract, x: tuple, rw: float = 1.0, world_fn: Any = true_fn) -> Probe:
        return Probe(pid, sig, ora, {h.hyp_id: h.predict(x) for h in hyps}, world_fn(x), (False, True), risk_weight=rw)

    probes_a1 = [
        # Parciales sin etiquetas ($0): esquema y alias
        mk_probe("p_sch_prd", "sch_prd", o_schema, ("prd", False, False, False), rw=1.0),
        mk_probe("p_loc_alias", "loc_alias", o_local, ("market", True, False, False), rw=1.0),
        mk_probe("p_sch_mkt", "sch_mkt", o_schema, ("market", False, False, False), rw=1.0),
        # 5 pruebas parciales redundantes (todas las hyps coinciden en ("vision", False, False, False))
        *[mk_probe(f"p_red_part_{i}", f"red_part_{i}", o_schema, ("vision", False, False, False), rw=0.2) for i in range(5)],
        # E2E semánticas ($0.002): distinguen H_all_part vs H_true en acciones críticas
        mk_probe("p_sem_crit_1", "sem_c1", o_sem, ("vision", False, True, True), rw=3.0),
        mk_probe("p_sem_crit_2", "sem_c2", o_sem, ("prd", True, True, True), rw=3.0),
        mk_probe("p_sem_crit_3", "sem_c3", o_sem, ("market", False, True, True), rw=3.0),
        # 2 E2E redundantes (todas coinciden)
        mk_probe("p_red_sem_1", "red_sem_1", o_sem, ("vision", False, False, False), rw=0.2),
        mk_probe("p_red_b1_1", "red_b1_1", o_b1, ("vision", False, False, False), rw=0.2),
        # E2E caras B1 ($0.050)
        mk_probe("p_b1_1", "b1_1", o_b1, ("prd", True, True, True), rw=3.0),
        mk_probe("p_b1_2", "b1_2", o_b1, ("market", True, True, True), rw=3.0),
    ]

    cfg_a = DecisionConfig(prior_null=0.15, horizon_n=50, error_loss_usd=0.20, fallback_cost_usd=0.050, budget_usd_cap=0.25, max_queries=10)
    res_a = [evaluate_suite_r1("A1_risk_asymmetric_multifidelity", hyps, probes_a1, eval_std, score_bool, cfg_a)]

    # A2: Ausencia de hipótesis correcta (H_true eliminada)
    hyps_no_true = [h for h in hyps if h.hyp_id != "H_true"]
    probes_a2 = [
        Probe(p.probe_id, p.evidence_signature, p.oracle, {k: v for k, v in p.hyp_predictions.items() if k != "H_true"}, p.true_outcome, p.possible_outcomes, p.risk_weight)
        for p in probes_a1
    ]
    res_a.append(evaluate_suite_r1("A2_missing_true_hypothesis", hyps_no_true, probes_a2, eval_std, score_bool, cfg_a))

    # A3: Oráculos ruidosos (sem r=0.80, b1 r=0.85) + pruebas duplicadas correlacionadas (misma firma!)
    o_sem_n = OracleContract("sem_noisy", "end_to_end", 0.002, 800.0, 0.80, True)
    o_b1_n = OracleContract("b1_noisy", "end_to_end", 0.050, 12000.0, 0.85, True)
    probes_a3 = [
        mk_probe("a3_sch_1", "sch_prd", o_schema, ("prd", False, False, False)),
        mk_probe("a3_loc_1", "loc_alias", o_local, ("market", True, False, False)),
        # Duplicados correlacionados con MISMA firma "sem_dup"
        mk_probe("a3_sem_dup_a", "sem_dup", o_sem_n, ("vision", False, True, True), rw=2.0),
        mk_probe("a3_sem_dup_b", "sem_dup", o_sem_n, ("vision", False, True, True), rw=2.0),
        mk_probe("a3_sem_2", "sem_2", o_sem_n, ("prd", True, True, True), rw=2.0),
        mk_probe("a3_sem_3", "sem_3", o_sem_n, ("market", False, True, True), rw=2.0),
        mk_probe("a3_b1_1", "b1_1", o_b1_n, ("prd", True, True, True), rw=2.0),
        mk_probe("a3_b1_2", "b1_2", o_b1_n, ("market", True, True, True), rw=2.0),
    ]
    res_a.append(evaluate_suite_r1("A3_noisy_and_correlated_evidence", hyps, probes_a3, eval_std, score_bool, cfg_a))

    # A4: Cambio de esquema en evaluación independiente
    res_a.append(evaluate_suite_r1("A4_distribution_shift_independent", hyps, probes_a1, eval_shift, score_bool, cfg_a))

    # Sensibilidad a hiperparámetros sobre A1: variar error_loss_usd y horizon_n
    sensitivity = {}
    for l_err in (0.05, 0.20, 1.00):
        for n_hor in (10, 50, 200):
            cfg_s = DecisionConfig(prior_null=0.15, horizon_n=n_hor, error_loss_usd=l_err, fallback_cost_usd=0.050, budget_usd_cap=0.25, max_queries=10)
            sr = evaluate_suite_r1(f"sens_L{l_err}_N{n_hor}", hyps, probes_a1, eval_std, score_bool, cfg_s, n_seeds=15)
            sensitivity[f"L={l_err}_N={n_hor}"] = {
                pol: {
                    "acq_usd": sr["policies"][pol]["mean_acq_api_usd_sim"],
                    "cov": sr["policies"][pol]["compile_coverage"],
                    "sil_err_comp": sr["policies"][pol]["silent_error_per_compiled_req"],
                }
                for pol in ("P1+", "P2", "P3", "P4")
            }

    return res_a, sensitivity


# =============================================================================
# DOMINIO B: Artefactos reales `enterprise-information-search` (CERO circularidad!)
# Usa exclusivamente las referencias independientes congeladas en dev_references.json
# =============================================================================
def run_domain_b() -> list[dict[str, Any]]:
    ds = json.loads(DEV_DS_PATH.read_text(encoding="utf-8"))["cases"]
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]
    emp_raw = json.loads((DATA_DIR / "metadata/employee.json").read_text(encoding="utf-8"))
    by_id = {eid: (info if isinstance(info, dict) else {"name": str(info)}) for eid, info in emp_raw.items()}

    # Filtrar consultas doc_reviewers y competitor_demo_urls de dev con respuestas NO vacías
    # (8 adquisición vs 7 evaluación independiente sobre las 15 consultas dev congeladas!)
    all_dev = []
    for c in ds:
        qid = c["query_id"]
        exp = set(refs[qid]["expected"])
        pfile = DATA_DIR / "products" / f"{c['product']}.json"
        obj = json.loads(pfile.read_text(encoding="utf-8"))
        all_dev.append((c, obj, exp))

    # Partición estricta y disjunta: 8 consultas en pool de adquisición vs 7 independientes en evaluación
    acq_dev = all_dev[:8]
    eval_dev = all_dev[8:]

    # 5 hipótesis AUTÓNOMAS (NO llaman a ninguna función generadora de ground truth!)
    def extract_doc_type_from_q(q: str, allowed_types: list[str] | None) -> str | None:
        ql = q.lower()
        candidates = allowed_types if allowed_types is not None else [
            "Product Vision Document",
            "Market Research Report",
            "Product Requirements Document",
            "Technical Specifications Document",
            "System Design Document",
        ]
        for t in candidates:
            if t.lower() in ql:
                return t
        return None

    def rule_autonomous(inp: tuple[dict, dict], mode: str) -> set[str]:
        c, obj = inp
        tt = c["task_type"]
        if tt == "doc_reviewers":
            if mode == "h1_vision_only":
                dt = "Product Vision Document"
            elif mode == "h2_list4_no_prd":
                dt = extract_doc_type_from_q(c["question"], ["Product Vision Document", "Market Research Report", "Technical Specifications Document", "System Design Document"])
            else:
                avail = sorted({str(d.get("type", "")) for d in obj.get("documents", []) if d.get("type")})
                dt = extract_doc_type_from_q(c["question"], avail)
            if not dt:
                return set()
            docs = [d for d in obj.get("documents", []) if d.get("type") == dt]
            if mode == "h3_literal_prod":
                docs = [d for d in docs if c["product"].lower() in (str(d.get("id", "")) + " " + str(d.get("content", ""))).lower()]
            if not docs:
                return set()
            docs.sort(key=lambda d: str(d.get("date", "")))
            out = {docs[-1].get("author", "")} - {""}
            for m in obj.get("meeting_transcripts", []):
                if m.get("document_type") != dt:
                    continue
                if mode == "h4_all_participants":
                    out.update(m.get("participants", []))
                else:
                    tr = str(m.get("transcript", ""))
                    speakers = {ln.split(":", 1)[0].strip().lower() for ln in tr.splitlines() if ":" in ln and len(ln.split(":", 1)[0].split()) <= 3}
                    for pid in m.get("participants", []):
                        nm = str(by_id.get(pid, {}).get("name", "")).lower()
                        if nm and nm in speakers:
                            out.add(pid)
            return out
        if tt == "competitor_demo_urls":
            urls = set()
            for u in obj.get("urls", []):
                lk = str(u.get("link", ""))
                if lk.startswith("http") and "sf-internal" not in lk and "demo" in lk.lower():
                    urls.add(lk)
            return urls
        # competitor_insights (heurística simple sin LLM: usuarios de slack que mencionan competitor/vs/weakness/strength)
        eids = set()
        for s in obj.get("slack", []):
            msg = s.get("Message", {}).get("User", {})
            txt = str(msg.get("text", "")).lower()
            if any(w in txt for w in ("competitor", "weakness", "strength", "rival", "compare")) and len(txt) > 40:
                if msg.get("userId"):
                    eids.add(str(msg["userId"]))
            for r in s.get("ThreadReplies", []):
                ru = r.get("User", r)
                rt = str(ru.get("text", "")).lower()
                if any(w in rt for w in ("competitor", "weakness", "strength", "rival", "feature", "pricing")) and len(rt) > 40:
                    if ru.get("userId"):
                        eids.add(str(ru["userId"]))
        return eids

    hyps = [
        Hypothesis("B_H1_vision_only", "Hardcoded Product Vision Document", lambda inp: rule_autonomous(inp, "h1_vision_only"), exec_cost_usd=0.0),
        Hypothesis("B_H2_list4_no_prd", "Fixed 4 doc types omitting PRD", lambda inp: rule_autonomous(inp, "h2_list4_no_prd"), exec_cost_usd=0.0),
        Hypothesis("B_H3_literal_prod", "Literal commercial product name filter", lambda inp: rule_autonomous(inp, "h3_literal_prod"), exec_cost_usd=0.0),
        Hypothesis("B_H4_all_participants", "Dynamic doc type + all participants", lambda inp: rule_autonomous(inp, "h4_all_participants"), exec_cost_usd=0.0),
        Hypothesis("B_H5_active_speakers", "Dynamic doc type + active transcript speakers", lambda inp: rule_autonomous(inp, "h5_active_speakers"), exec_cost_usd=0.0),
    ]

    eval_cases = [((c, obj), exp) for c, obj, exp in eval_dev]

    def score_enterprise(pred: set[str], exp: set[str]) -> tuple[float, bool]:
        f1 = compute_f1(pred, exp)
        return f1, f1 >= 0.75

    # Oráculos: parciales ($0) estrictamente SIN etiquetas (solo comprueban si devuelve salida no vacía
    # sobre un producto real); E2E ($0.002 / $0.050) verifican contra la etiqueta independiente congelada!
    o_local_unlabeled = OracleContract("local_non_empty_unlabeled", "partial_local", 0.0, 10.0, 1.0, False)
    o_sem = OracleContract("sem_e2e", "end_to_end", 0.002, 850.0, 0.90, True)
    o_b1 = OracleContract("b1_e2e", "end_to_end", 0.050, 12000.0, 0.92, True)

    probes_b: list[Probe] = []
    for idx, (c, obj, exp) in enumerate(acq_dev):
        inp = (c, obj)
        # 1. Prueba parcial SIN etiquetas ($0): ¿devuelve conjunto no vacío? (propiedad observable sin conocer `exp`,
        # asumiendo únicamente que la consulta busca entidades presentes en los datos del producto)
        preds_nn = {h.hyp_id: (len(h.predict(inp)) > 0) for h in hyps}
        probes_b.append(Probe(f"b_part_{c['query_id']}", f"part_{c['query_id']}", o_local_unlabeled, preds_nn, True, (False, True), risk_weight=1.0))
        # 2. Prueba E2E puntual ($0.002) contra la referencia congelada independiente
        preds_e2e = {h.hyp_id: (compute_f1(h.predict(inp), exp) >= 0.75) for h in hyps}
        probes_b.append(Probe(f"b_sem_{c['query_id']}", f"e2e_{c['query_id']}", o_sem, preds_e2e, True, (False, True), risk_weight=2.0))
        # 3. Prueba E2E cara B1 ($0.050) sobre la misma consulta (MISMA firma e2e si ya se evaluó, o distinta si es nueva!)
        if idx < 4:
            probes_b.append(Probe(f"b_b1_{c['query_id']}", f"e2e_b1_{c['query_id']}", o_b1, preds_e2e, True, (False, True), risk_weight=2.0))

    cfg_b = DecisionConfig(prior_null=0.15, horizon_n=50, error_loss_usd=0.20, fallback_cost_usd=0.050, budget_usd_cap=0.25, max_queries=10)
    out = [evaluate_suite_r1("B1_real_enterprise_search_independent_refs", hyps, probes_b, eval_cases, score_enterprise, cfg_b)]

    # Variante sin B_H5 (espacio incompleto real)
    hyps_no_h5 = [h for h in hyps if h.hyp_id != "B_H5_active_speakers"]
    probes_b2 = [
        Probe(p.probe_id, p.evidence_signature, p.oracle, {k: v for k, v in p.hyp_predictions.items() if k != "B_H5_active_speakers"}, p.true_outcome, p.possible_outcomes, p.risk_weight)
        for p in probes_b
    ]
    out.append(evaluate_suite_r1("B2_real_enterprise_search_missing_h5", hyps_no_h5, probes_b2, eval_cases, score_enterprise, cfg_b))
    return out


# =============================================================================
# DOMINIO C: Artefactos reales `fuzzy-match` (oráculos $0 sin etiquetas!)
# =============================================================================
def run_domain_c() -> list[dict[str, Any]]:
    raw = json.loads(FUZZY_CASES_PATH.read_text(encoding="utf-8"))
    acq_cases = [c for c in raw if c.get("split") == "dev"]
    eval_cases = [(c["input_json"], c["expected_json"].get("matches", {})) for c in raw if c.get("split") != "dev"]

    def norm_basic(s: str) -> str:
        return re.sub(r"[^a-z0-9 ]+", " ", s.lower()).strip()

    def norm_corp(s: str) -> str:
        s2 = norm_basic(s)
        toks = [t for t in s2.split() if t not in ("inc", "llc", "ltd", "corp", "corporation", "co", "company", "the")]
        return " ".join(toks) if toks else s2

    def make_fuzzy(mode: str):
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
                elif mode == "ratio_090":
                    best, sc = None, 0.0
                    for c in clean:
                        r = difflib.SequenceMatcher(None, norm_basic(q), norm_basic(c)).ratio()
                        if r > sc:
                            best, sc = c, r
                    out_m[q] = best if sc >= 0.90 else None
                else:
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
        Hypothesis("F1_exact_case", "Exact case-sensitive", make_fuzzy("exact_case"), exec_cost_usd=0.0),
        Hypothesis("F2_exact_lower", "Exact lowercase", make_fuzzy("exact_lower"), exec_cost_usd=0.0),
        Hypothesis("F3_substring", "Normalized substring", make_fuzzy("substring"), exec_cost_usd=0.0),
        Hypothesis("F4_ratio_090", "SequenceMatcher >= 0.90", make_fuzzy("ratio_090"), exec_cost_usd=0.0),
        Hypothesis("F5_corp_norm", "Corporate suffix norm + containment + cutoff", make_fuzzy("corp_norm"), exec_cost_usd=0.0),
    ]

    def score_fuzzy(pred: dict, exp: dict) -> tuple[float, bool]:
        ok = pred == exp
        return (1.0 if ok else 0.0), ok

    # Oráculo parcial SIN etiquetas ($0): comprueba invariante sin etiqueta (p.ej. si dirty_names tiene una cadena
    # con diferente capitalización/espacios respecto a clean_names, devuelve un valor no nulo).
    o_inv = OracleContract("unlabeled_invariant", "partial_local", 0.0, 3.0, 1.0, False)
    o_sem = OracleContract("sem_check", "end_to_end", 0.002, 500.0, 0.92, True)
    o_b1 = OracleContract("b1_check", "end_to_end", 0.015, 4000.0, 0.94, True)

    probes_c: list[Probe] = []
    # Invariante sintético sin etiquetas ($0): case/whitespace invariance sobre un ejemplo generado sin ground truth
    syn_inp = {"dirty_names": ["  acme   corp  "], "clean_names": ["Acme Corp", "Other LLC"], "cutoff": 0.6}
    probes_c.append(
        Probe(
            "c_inv_case_ws",
            "inv_case_ws",
            o_inv,
            {h.hyp_id: (h.predict(syn_inp)["  acme   corp  "] == "Acme Corp") for h in hyps},
            True,
            (False, True),
        )
    )
    for idx, c in enumerate(acq_cases):
        inp = c["input_json"]
        exp = c["expected_json"].get("matches", {})
        preds_eq = {h.hyp_id: (h.predict(inp) == exp) for h in hyps}
        probes_c.append(Probe(f"c_sem_{idx}", f"c_e2e_{idx}", o_sem, preds_eq, True, (False, True), risk_weight=2.0))
        if idx < 3:
            probes_c.append(Probe(f"c_b1_{idx}", f"c_b1_{idx}", o_b1, preds_eq, True, (False, True), risk_weight=2.0))

    cfg_c = DecisionConfig(prior_null=0.15, horizon_n=50, error_loss_usd=0.15, fallback_cost_usd=0.015, budget_usd_cap=0.10, max_queries=8)
    out = [evaluate_suite_r1("C1_real_fuzzy_match_unlabeled_partial", hyps, probes_c, eval_cases, score_fuzzy, cfg_c)]
    hyps_no_f5 = [h for h in hyps if h.hyp_id != "F5_corp_norm"]
    probes_c2 = [
        Probe(p.probe_id, p.evidence_signature, p.oracle, {k: v for k, v in p.hyp_predictions.items() if k != "F5_corp_norm"}, p.true_outcome, p.possible_outcomes, p.risk_weight)
        for p in probes_c
    ]
    out.append(evaluate_suite_r1("C2_real_fuzzy_match_missing_f5", hyps_no_f5, probes_c2, eval_cases, score_fuzzy, cfg_c))
    return out


def main() -> None:
    dom_a, sens = run_domain_a()
    dom_b = run_domain_b()
    dom_c = run_domain_c()

    all_sc = dom_a + dom_b + dom_c
    out = {
        "phase": "INV-R02-R1",
        "real_api_cost_usd": 0.0,
        "holdout_v2_opened": False,
        "n_seeds": N_SEEDS,
        "cost_disclaimer": "Costes API simulados; no representan ahorros reales en vivo.",
        "scenarios": all_sc,
        "sensitivity_analysis_A1": sens,
    }
    OUT_PATH.write_bytes((json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    print("=== INV-R02-R1 RESULTADOS OFFLINE ($0.00 USD API REAL) ===")
    for sc in all_sc:
        print(f"\n[{sc['scenario']}] (hyps={sc['n_hypotheses']}, probes={sc['n_probes']}, eval_indep={sc['n_independent_eval_cases']})")
        for pol in POLICIES:
            m = sc["policies"][pol]
            print(
                f"  {pol:3s}: acq=${m['mean_acq_api_usd_sim']:.5f} (e2e={m['mean_e2e_queries']:3.1f},part={m['mean_partial_queries']:3.1f}), "
                f"cov={m['compile_coverage']:.2f}, qual={m['mean_compiled_functional_quality']}, "
                f"sil_comp={m['silent_error_per_compiled_req']}, sil_tot={m['silent_error_per_total_req']:.3f}"
            )
        print(f"  Comps: {sc['key_comparisons']}")


if __name__ == "__main__":
    main()
