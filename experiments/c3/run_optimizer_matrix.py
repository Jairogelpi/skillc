"""C3.03 — Ejecuta `skillc-optimize` (Rust) sobre los perfiles reales medidos en `dev` (0 USD)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
OPT_EXE = ROOT / "target" / "debug" / "skillc-optimize.exe"


def build_registry(neural: dict, b2: dict) -> dict:
    s = neural["summary"]
    b2p = b2["comparators"]["b2_plain"]

    def make_exec(eid: str, cls: str, desc: str, successes: int, trials: int, build_usd: float, exec_usd: float, lat_ms: int, effects: list[str], plan: dict | None) -> dict:
        return {
            "id": eid,
            "unit_id": "u_search",
            "class": cls,
            "description": desc,
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "c3_03_dev_n15",
                "version": "1.0.0",
                "validity_domain": "enterprise_search_dev",
                "quality": {"kind": "empirical", "successes": successes, "trials": trials},
                "coverage": {"kind": "deterministic", "guaranteed_min": 1.0, "justification": "15/15 respuestas parseadas"},
                "cost": {"build_usd": build_usd, "exec_usd": exec_usd, "verify_usd": 0.0001},
                "latency_p50_ms": lat_ms,
                "latency_p95_ms": int(lat_ms * 1.4),
                "effects_potential": effects,
                "effect_enforcement": "enforced",
            },
            "context_plan": plan,
        }

    plan_struct = {
        "id": "plan_structured_tfidf",
        "version": "1.0",
        "included_deps": ["query.text", "product.corpus_filtered"],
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
            "min_coverage": 0.90,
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
            "b2_plain_code", "x1_code", "B2-plain código determinista",
            b2p["dev_eval"]["exact_matches"], b2p["dev_eval"]["n"],
            b2p["build_cost_usd"], 0.00001, int(b2p["dev_eval"]["latency_ms"] / 15),
            ["READ_TASK"], None,
        ),
        make_exec(
            "x3_haiku_std", "x3_small_llm", "Haiku 4.5 + TF-IDF estándar",
            x3_std["exact_matches"], x3_std["n"], 0.0,
            x3_std["total_cost_usd"] / x3_std["n"], int(x3_std["avg_latency_ms"]),
            ["READ_TASK", "NETWORK"], None,
        ),
        make_exec(
            "x3_haiku_struct", "x3_small_llm", "Haiku 4.5 + TF-IDF estructurado",
            x3_str["exact_matches"], x3_str["n"], 0.0,
            x3_str["total_cost_usd"] / x3_str["n"], int(x3_str["avg_latency_ms"]),
            ["READ_TASK", "NETWORK"], plan_struct,
        ),
        make_exec(
            "x3_haiku_compiled", "x3_small_llm", "Haiku 4.5 + ContextPlan compilado",
            x3_cmp["exact_matches"], x3_cmp["n"], 0.05,
            x3_cmp["total_cost_usd"] / x3_cmp["n"], int(x3_cmp["avg_latency_ms"]),
            ["READ_TASK", "NETWORK"], plan_compiled,
        ),
        make_exec(
            "x4_sonnet_struct", "x4_large_llm", "Sonnet 5.5 + TF-IDF estructurado",
            x4_str["exact_matches"], x4_str["n"], 0.0,
            x4_str["total_cost_usd"] / x4_str["n"], int(x4_str["avg_latency_ms"]),
            ["READ_TASK", "NETWORK"], plan_struct,
        ),
        make_exec(
            "x4_sonnet_compiled", "x4_large_llm", "Sonnet 5.5 + ContextPlan compilado",
            x4_cmp["exact_matches"], x4_cmp["n"], 0.05,
            x4_cmp["total_cost_usd"] / x4_cmp["n"], int(x4_cmp["avg_latency_ms"]),
            ["READ_TASK", "NETWORK"], plan_compiled,
        ),
    ]
    return {"units": {"u_search": unit}, "executors": {e["id"]: e for e in executors}}


def make_reuse_spec(rid: str, backing: str, h_ok: int, h_n: int, q_ok: int, q_n: int, validate_usd: float = 0.00005) -> dict:
    return {
        "id": rid,
        "unit_id": "u_search",
        "backing_executor": backing,
        "validity": {
            "key_deps": ["query.text", "product.linked_artifacts"],
            "requires_version_digest": True,
            "requires_permission_digest": True,
            "requires_config_digest": True,
            "max_age_secs": 86400,
            "network_policy": "pure_snapshot_inference",
            "enforcement": "enforced",
        },
        "hit_rate": {"successes": h_ok, "trials": h_n},
        "hit_quality": {"kind": "empirical", "successes": q_ok, "trials": q_n},
        "hit_coverage": {"kind": "deterministic", "guaranteed_min": 1.0, "justification": "hit"},
        "miss_quality": {"kind": "empirical", "successes": q_ok, "trials": q_n},
        "miss_coverage": {"kind": "deterministic", "guaranteed_min": 1.0, "justification": "miss"},
        "stale_risk": {"kind": "deterministic", "guaranteed_min": 0.0, "justification": "instantanea_inmutable"},
        "reuse_cost": {
            "build_usd": 0.02,
            "retrieve_usd": 0.00002,
            "validate_usd": validate_usd,
            "write_usd": 0.00005,
            "hit_verify_usd": 0.0,
            "storage_usd_per_run": 0.00002,
            "maintenance_usd_per_run": 0.00002,
        },
        "hit_latency_p95_ms": 5,
    }


def run_opt(reg: dict, problem: dict) -> dict:
    inp = RESULTS_DIR / "_opt_in.json"
    inp.write_text(json.dumps({"registry": reg, "problem": problem}, indent=2), encoding="utf-8")
    proc = subprocess.run([str(OPT_EXE), str(inp)], capture_output=True, text=True, check=True)
    inp.unlink(missing_ok=True)
    return json.loads(proc.stdout)


def main() -> None:
    neural = json.loads((RESULTS_DIR / "dev_neural_profiles.json").read_text(encoding="utf-8"))
    b2 = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))
    reg = build_registry(neural, b2)

    scenarios = [
        ("S1_c2_no_c3_standard", 1000, 0.20, []),
        ("S2_context_only_q030", 1000, 0.30, []),
        ("S3_full_high_hit_q030", 1000, 0.30, [make_reuse_spec("x0_haiku_cmp", "x3_haiku_compiled", 70, 100, 8, 15)]),
        ("S4_full_high_hit_q035_sonnet", 1000, 0.35, [
            make_reuse_spec("x0_haiku_cmp", "x3_haiku_compiled", 70, 100, 8, 15),
            make_reuse_spec("x0_sonnet_cmp", "x4_sonnet_compiled", 70, 100, 9, 15),
        ]),
        ("S5_full_low_hit_disables_x0", 1000, 0.30, [make_reuse_spec("x0_low_hit", "x3_haiku_compiled", 5, 100, 8, 15, validate_usd=0.001)]),
        ("S6_q085_abstains_n15", 1000, 0.85, [make_reuse_spec("x0_sonnet_cmp", "x4_sonnet_compiled", 70, 100, 9, 15)]),
    ]

    matrix_out = []
    for name, horizon, qmin, reuses in scenarios:
        # En S1 desactivamos temporalmente los candidatos con context_plan para simular C2 sin C3
        reg_use = json.loads(json.dumps(reg))
        if name == "S1_c2_no_c3_standard":
            for eid in ("x3_haiku_struct", "x3_haiku_compiled", "x4_sonnet_struct", "x4_sonnet_compiled"):
                reg_use["executors"].pop(eid)
        prob = {
            "units": ["u_search"],
            "horizon": horizon,
            "min_quality": qmin,
            "min_coverage": 0.90,
            "max_latency_p95_ms": None,
            "confidence_z": 1.96,
            "required_validity_domain": "enterprise_search_dev",
            "cascades": [],
            "reuse_specs": reuses,
            "interactions": [],
        }
        out = run_opt(reg_use, prob)
        dec = out["decision"]
        if dec["decision"] == "selected":
            strat = dec["strategy"]["u_search"]
            cost = round(dec["cost"]["total_usd"], 4)
            q_low = round(dec["conservative_quality"], 4)
        else:
            strat = {"type": "abstain", "summary": dec["summary"]}
            cost = None
            q_low = None
        matrix_out.append({"scenario": name, "decision": dec["decision"], "strategy": strat, "total_usd": cost, "q_low": q_low})
        print(f"{name:<30} -> {dec['decision']} strat={strat} total_usd={cost} q_low={q_low}")

    (RESULTS_DIR / "c3_optimizer_matrix.json").write_text(
        json.dumps(matrix_out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
