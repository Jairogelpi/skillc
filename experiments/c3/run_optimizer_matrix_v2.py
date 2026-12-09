"""C3.04 (Pre-holdout, 0 USD) — Matriz v2 corregida de `skillc-optimize` sobre perfiles de `dev`.

Correcciones respecto a `run_optimizer_matrix.py` (que se conserva intacto):
1. Percentiles reales p50 y p95 calculados desde `dev_neural_profiles.json` (no mean ni mean*1.4).
2. Cobertura empírica `Empirical(15, 15)` (no `Deterministic`).
3. `plan_structured_tfidf` declara `product.linked_artifacts` compatible con el contrato.
4. Separación explícita entre perfiles `measured` (contexto) y escenarios `synthetic` (reutilización simulada).
5. `stale_risk` empírico/acotado y separación de coste API vs. preparación humana (75 min).
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
OPT_EXE = ROOT / "target" / "debug" / "skillc-optimize.exe"


def percentile(values: list[float], p: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(p * len(s)) - 1))
    return int(round(s[idx]))


def build_registry_v2(neural: dict, b2: dict) -> dict:
    s = neural["summary"]
    runs_by_cfg: dict[str, list[dict]] = {}
    for r in neural["runs"]:
        runs_by_cfg.setdefault(r["config"], []).append(r)

    b2p = b2["comparators"]["b2_plain"]

    def make_exec(eid: str, cls: str, desc: str, cfg_key: str | None, successes: int, trials: int, build_usd: float, exec_usd: float, p50: int, p95: int, effects: list[str], plan: dict | None) -> dict:
        if cfg_key and cfg_key in runs_by_cfg:
            lats = [float(r["latency_ms"]) for r in runs_by_cfg[cfg_key]]
            p50 = percentile(lats, 0.50)
            p95 = percentile(lats, 0.95)
        return {
            "id": eid,
            "unit_id": "u_search",
            "class": cls,
            "description": desc,
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "c3_03_dev_n15_v2",
                "version": "1.0.0",
                "validity_domain": "enterprise_search_dev",
                "quality": {"kind": "empirical", "successes": successes, "trials": trials},
                "coverage": {"kind": "empirical", "successes": trials, "trials": trials},
                "cost": {"build_usd": build_usd, "exec_usd": exec_usd, "verify_usd": 0.0001},
                "latency_p50_ms": p50,
                "latency_p95_ms": p95,
                "effects_potential": effects,
                "effect_enforcement": "enforced",
            },
            "context_plan": plan,
        }

    plan_struct = {
        "id": "plan_structured_tfidf",
        "version": "1.0",
        "included_deps": ["query.text", "product.linked_artifacts"],
        "derived_deps": [],
        "derivation_sources": {},
        "excluded_deps": ["product.unrelated_prs_urls"],
        "redundancy_evidence": {
            "kind": "empirically_estimated",
            "validity_domain": "enterprise_search_dev",
            "quality_profile": "X3_haiku__structured_tfidf",
        },
        "select_cost_usd": 0.00005,
        "select_latency_p95_ms": 25,
    }
    plan_compiled = {
        "id": "plan_compiled_ctx",
        "version": "1.0",
        "included_deps": ["query.text", "product.linked_artifacts"],
        "derived_deps": [],
        "derivation_sources": {},
        "excluded_deps": ["product.unrelated_prs_urls", "product.distractor_docs"],
        "redundancy_evidence": {
            "kind": "empirically_estimated",
            "validity_domain": "enterprise_search_dev",
            "quality_profile": "X3_haiku__compiled_ctx",
        },
        "select_cost_usd": 0.00008,
        "select_latency_p95_ms": 30,
    }

    unit = {
        "id": "u_search",
        "description": "Búsqueda y extracción semántica sobre artefactos empresariales",
        "depends_on": [],
        "contract": {
            "allowed_effects": ["READ_TASK", "NETWORK"],
            "required_enforcement": "enforced",
            "min_quality": None,
            "min_coverage": 0.70,
        },
        "info_completeness": "verified_complete",
        "info_dependencies": [
            {
                "dep_id": "query.text",
                "kind": {"kind": "primary_input"},
                "target": {"scope": "whole_source", "source": "query"},
                "observability": "digestable",
                "class": "mandatory",
                "evidence": "declared",
            },
            {
                "dep_id": "product.linked_artifacts",
                "kind": {"kind": "external_state"},
                "target": {"scope": "whole_source", "source": "product_json"},
                "observability": "digestable",
                "class": "mandatory",
                "evidence": "declared",
            },
        ],
    }

    x3_std = s["X3_haiku__standard_tfidf"]
    x3_str = s["X3_haiku__structured_tfidf"]
    x3_cmp = s["X3_haiku__compiled_ctx"]
    x4_str = s["X4_sonnet__structured_tfidf"]
    x4_cmp = s["X4_sonnet__compiled_ctx"]

    executors = [
        make_exec(
            "b2_plain_code", "x1_code", "B2-plain código determinista", None,
            b2p["dev_eval"]["exact_matches"], b2p["dev_eval"]["n"],
            b2p["build_cost_usd"], 0.00001, 78, 120, ["READ_TASK"], None,
        ),
        make_exec(
            "x3_haiku_std", "x3_small_llm", "Haiku 4.5 + TF-IDF estándar", "X3_haiku__standard_tfidf",
            x3_std["exact_matches"], x3_std["n"], 0.0,
            x3_std["total_cost_usd"] / x3_std["n"], 0, 0, ["READ_TASK", "NETWORK"], None,
        ),
        make_exec(
            "x3_haiku_struct", "x3_small_llm", "Haiku 4.5 + TF-IDF estructurado", "X3_haiku__structured_tfidf",
            x3_str["exact_matches"], x3_str["n"], 0.0,
            x3_str["total_cost_usd"] / x3_str["n"], 0, 0, ["READ_TASK", "NETWORK"], plan_struct,
        ),
        make_exec(
            "x3_haiku_compiled", "x3_small_llm", "Haiku 4.5 + ContextPlan compilado", "X3_haiku__compiled_ctx",
            x3_cmp["exact_matches"], x3_cmp["n"], 0.0,  # Solo coste API; preparación humana (75 min) reportada aparte
            x3_cmp["total_cost_usd"] / x3_cmp["n"], 0, 0, ["READ_TASK", "NETWORK"], plan_compiled,
        ),
        make_exec(
            "x4_sonnet_struct", "x4_large_llm", "Sonnet 5.5 + TF-IDF estructurado", "X4_sonnet__structured_tfidf",
            x4_str["exact_matches"], x4_str["n"], 0.0,
            x4_str["total_cost_usd"] / x4_str["n"], 0, 0, ["READ_TASK", "NETWORK"], plan_struct,
        ),
        make_exec(
            "x4_sonnet_compiled", "x4_large_llm", "Sonnet 5.5 + ContextPlan compilado", "X4_sonnet__compiled_ctx",
            x4_cmp["exact_matches"], x4_cmp["n"], 0.0,
            x4_cmp["total_cost_usd"] / x4_cmp["n"], 0, 0, ["READ_TASK", "NETWORK"], plan_compiled,
        ),
    ]
    return {"units": {"u_search": unit}, "executors": {e["id"]: e for e in executors}}


def run_opt(reg: dict, problem: dict) -> dict:
    inp = RESULTS_DIR / "_opt_in_v2.json"
    inp.write_text(json.dumps({"registry": reg, "problem": problem}, indent=2), encoding="utf-8")
    proc = subprocess.run([str(OPT_EXE), str(inp)], capture_output=True, text=True, check=True)
    inp.unlink(missing_ok=True)
    return json.loads(proc.stdout)


def main() -> None:
    neural = json.loads((RESULTS_DIR / "dev_neural_profiles.json").read_text(encoding="utf-8"))
    b2 = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))
    reg = build_registry_v2(neural, b2)

    # Solo escenarios puramente empíricos de Context Compiler en v2 (sin simular hit_rate de caché)
    scenarios = [
        ("E1_empirical_c2_no_c3_q019", 1000, 0.19, True),
        ("E2_empirical_context_q030", 1000, 0.30, False),
        ("E3_empirical_context_q035_sonnet", 1000, 0.35, False),
        ("E4_empirical_q085_abstains_n15", 1000, 0.85, False),
    ]
    out_list = []
    for name, horizon, qmin, strip_c3 in scenarios:
        reg_use = json.loads(json.dumps(reg))
        if strip_c3:
            for eid in ("x3_haiku_struct", "x3_haiku_compiled", "x4_sonnet_struct", "x4_sonnet_compiled"):
                reg_use["executors"].pop(eid)
        prob = {
            "units": ["u_search"],
            "horizon": horizon,
            "min_quality": qmin,
            "min_coverage": 0.70,
            "max_latency_p95_ms": None,
            "confidence_z": 1.96,
            "required_validity_domain": "enterprise_search_dev",
            "cascades": [],
            "reuse_specs": [],
            "interactions": [],
        }
        res = run_opt(reg_use, prob)
        dec = res["decision"]
        strat = dec["strategy"]["u_search"] if dec["decision"] == "selected" else {"type": "abstain"}
        cost = round(dec["cost"]["total_usd"], 4) if dec["decision"] == "selected" else None
        q_low = round(dec["conservative_quality"], 4) if dec["decision"] == "selected" else None
        out_list.append({"scenario": name, "profile_origin": "measured_only", "decision": dec["decision"], "strategy": strat, "total_usd": cost, "q_low": q_low})
        print(f"{name:<34} -> {dec['decision']} strat={strat} total_usd={cost} q_low={q_low}")

    (RESULTS_DIR / "c3_optimizer_matrix_v2.json").write_text(
        json.dumps({"note": "Matriz v2 corregida (solo perfiles medidos en dev; la reutilización real se mide en C3.04).", "human_prep_minutes": 75, "scenarios": out_list}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
