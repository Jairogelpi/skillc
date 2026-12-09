"""C3.04 — Evaluación única en `holdout` (X3, X4, B2-plain, B2-equal; tope 0,60 USD)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_dev import KEY_PATH, call_anthropic, eval_set, extract_items
from run_b2_dev import B2_DIR, eval_script

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "experiments" / "c3" / "evaluation"
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
BUDGET_CAP_USD = 0.60


def summarize(runs: list[dict], filter_source: str | None = None) -> dict:
    sub = [r for r in runs if filter_source is None or r["source"] == filter_source]
    n = len(sub)
    if n == 0:
        return {"n": 0}
    ex = sum(1 for r in sub if r["exact_match"])
    return {
        "n": n,
        "exact_matches": ex,
        "exact_rate": round(ex / n, 4),
        "avg_f1": round(sum(r["f1"] for r in sub) / n, 4),
        "total_input_tokens": sum(r["input_tokens"] for r in sub),
        "total_cost_usd": round(sum(r["cost_usd"] for r in sub), 6),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in sub) / n, 1),
    }


def main() -> None:
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    data = json.loads((RESULTS_DIR / "holdout_dataset.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    refs = json.loads((EVAL_DIR / "holdout_references.json").read_text(encoding="utf-8"))["references"]

    # 1. Evaluar B2-plain y B2-equal congelados (0 USD)
    b2_results = {}
    for name in ("b2_plain", "b2_equal"):
        script_path = B2_DIR / f"{name}.py"
        ev_all = eval_script(script_path, cases, refs)
        ev_off = eval_script(script_path, [c for c in cases if c["source"] == "skillsbench_official"], refs)
        ev_ext = eval_script(script_path, [c for c in cases if c["source"] == "c3_extended"], refs)
        b2_results[name] = {"all_15": ev_all, "official_3": ev_off, "extended_12": ev_ext}
        print(f"{name:<10} all={ev_all['exact_matches']}/15 (F1={ev_all['avg_f1']}) | official={ev_off['exact_matches']}/3 | ext={ev_ext['exact_matches']}/12")

    # 2. Evaluar X3 y X4 en holdout (una única vez)
    configs = [
        ("X3_haiku", "claude-haiku-4-5-20251001", "standard_tfidf", "std_ctx"),
        ("X3_haiku", "claude-haiku-4-5-20251001", "structured_tfidf", "struct_ctx"),
        ("X3_haiku", "claude-haiku-4-5-20251001", "compiled_ctx", "compiled_ctx"),
        ("X4_sonnet", "claude-sonnet-5-5", "compiled_ctx", "compiled_ctx"),
    ]

    spent = 0.0
    all_runs = []
    agg = {}

    for label, model, mode_name, ctx_key in configs:
        mode_runs = []
        for c in cases:
            if spent >= BUDGET_CAP_USD:
                print(f"Tope alcanzado (${spent:.4f}); deteniendo.")
                break
            qid = c["query_id"]
            gold = refs[qid]["expected"]
            prompt = (
                "You are analyzing enterprise artifacts. Answer ONLY with a JSON object "
                '{"items": [...]} containing the exact matching strings (or [] if none).\n\n'
                f"Question: {c['question']}\n\nContext:\n{c[ctx_key]}"
            )
            res = call_anthropic(api_key, model, prompt)
            spent += res["cost_usd"]
            pred = extract_items(res["text"], c["answer_kind"])
            m = eval_set(pred, gold)
            rec = {
                "config": f"{label}__{mode_name}",
                "query_id": qid,
                "source": c["source"],
                "product": c["product"],
                "task_type": c["task_type"],
                "input_tokens": res["input_tokens"],
                "output_tokens": res["output_tokens"],
                "cost_usd": round(res["cost_usd"], 6),
                "latency_ms": res["latency_ms"],
                "pred": pred,
                "gold": gold,
                **m,
            }
            mode_runs.append(rec)
            all_runs.append(rec)

        key = f"{label}__{mode_name}"
        agg[key] = {
            "all_15": summarize(mode_runs, None),
            "official_3": summarize(mode_runs, "skillsbench_official"),
            "extended_12": summarize(mode_runs, "c3_extended"),
        }
        s_all = agg[key]["all_15"]
        s_off = agg[key]["official_3"]
        s_ext = agg[key]["extended_12"]
        print(
            f"{key:<26} all={s_all['exact_matches']}/{s_all['n']} (F1={s_all['avg_f1']}, tok={s_all['total_input_tokens']:,}, ${s_all['total_cost_usd']:.4f}) | "
            f"off={s_off['exact_matches']}/3 | ext={s_ext['exact_matches']}/12"
        )

    out = {
        "budget_cap_usd": BUDGET_CAP_USD,
        "total_spent_usd": round(spent, 6),
        "b2": b2_results,
        "neural_summary": agg,
        "runs": all_runs,
    }
    (RESULTS_DIR / "holdout_eval.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Total gasto eval_holdout: ${spent:.6f} USD (tope ${BUDGET_CAP_USD:.2f})")


if __name__ == "__main__":
    main()
