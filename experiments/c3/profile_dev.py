"""C3.03 Perfilado neuronal completo en `dev` (tope estricto 0,80 USD)."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_DIR = ROOT / "experiments" / "c3" / "evaluation"
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
KEY_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "skillc-exp" / "secrets" / "anthropic_api_key"

PRICING = {
    "claude-haiku-4-5-20251001": {"in": 1.00 / 1e6, "out": 5.00 / 1e6},
    "claude-sonnet-5-5": {"in": 3.00 / 1e6, "out": 15.00 / 1e6},
}
BUDGET_CAP_USD = 0.80


def call_anthropic(api_key: str, model: str, prompt: str) -> dict:
    payload: dict = {
        "model": model,
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": prompt}],
    }
    if model != "claude-sonnet-5-5":
        payload["temperature"] = 0.0
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as exc:
            last_err = exc
            if attempt == 2:
                raise
            time.sleep(2.0 * (attempt + 1))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    usage = data.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = in_tok * PRICING[model]["in"] + out_tok * PRICING[model]["out"]
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return {
        "text": text,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": cost,
        "latency_ms": elapsed_ms,
    }


def extract_items(text: str, answer_kind: str) -> list[str]:
    # Intentar JSON primero
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            vals = obj.get("items") or obj.get("answer") or obj.get("employee_ids") or obj.get("urls")
            if isinstance(vals, list):
                cleaned = [str(v).strip().rstrip(".,)") for v in vals if str(v).strip()]
                return list(dict.fromkeys(cleaned))
        except json.JSONDecodeError:
            pass
    if answer_kind == "employee_ids":
        return list(dict.fromkeys(re.findall(r"eid_[0-9a-f]{8}", text.lower())))
    return list(dict.fromkeys(u.rstrip(".,)") for u in re.findall(r"https?://[^\s<>\"']+", text)))


def eval_set(pred: list[str], gold: list[str]) -> dict:
    ps, gs = set(pred), set(gold)
    exact = ps == gs
    tp = len(ps & gs)
    prec = tp / len(ps) if ps else (1.0 if not gs else 0.0)
    rec = tp / len(gs) if gs else 1.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {"exact_match": exact, "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3)}


def main() -> None:
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    cases = json.loads((RESULTS_DIR / "dev_dataset.json").read_text(encoding="utf-8"))["cases"]
    refs = json.loads((EVAL_DIR / "dev_references.json").read_text(encoding="utf-8"))["references"]

    configs = [
        ("X3_haiku", "claude-haiku-4-5-20251001", "standard_tfidf", "std_ctx"),
        ("X3_haiku", "claude-haiku-4-5-20251001", "structured_tfidf", "struct_ctx"),
        ("X3_haiku", "claude-haiku-4-5-20251001", "compiled_ctx", "compiled_ctx"),
        ("X4_sonnet", "claude-sonnet-5-5", "structured_tfidf", "struct_ctx"),
        ("X4_sonnet", "claude-sonnet-5-5", "compiled_ctx", "compiled_ctx"),
    ]

    spent = 0.0
    all_runs = []
    agg = {}

    for label, model, mode_name, ctx_key in configs:
        mode_runs = []
        for c in cases:
            if spent >= BUDGET_CAP_USD:
                print(f"Tope alcanzado (${spent:.4f} >= ${BUDGET_CAP_USD}); deteniendo.")
                break
            qid = c["query_id"]
            gold = refs[qid]["expected"]
            ctx_text = c[ctx_key]
            prompt = (
                "You are analyzing enterprise artifacts. Answer ONLY with a JSON object "
                '{"items": [...]} containing the exact matching strings (or [] if none).\n\n'
                f"Question: {c['question']}\n\nContext:\n{ctx_text}"
            )
            res = call_anthropic(api_key, model, prompt)
            spent += res["cost_usd"]
            pred = extract_items(res["text"], c["answer_kind"])
            m = eval_set(pred, gold)
            rec = {
                "config": f"{label}__{mode_name}",
                "model": model,
                "mode": mode_name,
                "query_id": qid,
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

        n = len(mode_runs)
        if n > 0:
            exact_cnt = sum(1 for r in mode_runs if r["exact_match"])
            avg_f1 = sum(r["f1"] for r in mode_runs) / n
            tot_in = sum(r["input_tokens"] for r in mode_runs)
            tot_cost = sum(r["cost_usd"] for r in mode_runs)
            avg_lat = sum(r["latency_ms"] for r in mode_runs) / n
            key = f"{label}__{mode_name}"
            agg[key] = {
                "n": n,
                "exact_matches": exact_cnt,
                "exact_rate": round(exact_cnt / n, 4),
                "avg_f1": round(avg_f1, 4),
                "total_input_tokens": tot_in,
                "total_cost_usd": round(tot_cost, 6),
                "avg_latency_ms": round(avg_lat, 1),
            }
            print(
                f"{key:<28} n={n} exact={exact_cnt}/{n} avg_f1={avg_f1:.3f} "
                f"in_tok={tot_in:,} cost=${tot_cost:.4f} lat={avg_lat:.0f}ms"
            )

    out = {"budget_cap_usd": BUDGET_CAP_USD, "total_spent_usd": round(spent, 6), "summary": agg, "runs": all_runs}
    (RESULTS_DIR / "dev_neural_profiles.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nTotal gasto perfilado dev: ${spent:.6f} USD (tope ${BUDGET_CAP_USD:.2f})")


if __name__ == "__main__":
    main()
