"""C3.03 Piloto real en `dev` (tope estricto 0,10 USD) — Contexto Estándar vs. Contexto Compilado."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
EVAL_DIR = ROOT / "experiments" / "c3" / "evaluation"
KEY_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "skillc-exp" / "secrets" / "anthropic_api_key"

MODEL = "claude-haiku-4-5-20251001"
PRICE_IN = 1.00 / 1e6
PRICE_OUT = 5.00 / 1e6
BUDGET_CAP_USD = 0.10


def call_anthropic(api_key: str, prompt: str) -> dict:
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 512,
        "temperature": 0.0,
        "messages": [{"role": "user", "content": prompt}],
    }).encode("utf-8")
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
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    usage = data.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = in_tok * PRICE_IN + out_tok * PRICE_OUT
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    return {
        "text": text,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": cost,
        "latency_ms": elapsed_ms,
    }


def extract_eids(text: str) -> list[str]:
    # Intentar parsear JSON {"employee_ids": [...]} o extraer eid_xxxxxxxx en orden único
    seen: list[str] = []
    for eid in re.findall(r"eid_[0-9a-f]{8}", text.lower()):
        if eid not in seen:
            seen.append(eid)
    return seen


def eval_set(pred: list[str], gold: list[str]) -> dict:
    ps, gs = set(pred), set(gold)
    exact = ps == gs
    tp = len(ps & gs)
    prec = tp / len(ps) if ps else (1.0 if not gs else 0.0)
    rec = tp / len(gs) if gs else 1.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {"exact_match": exact, "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3)}


def main() -> None:
    if not KEY_PATH.exists():
        raise SystemExit(f"No existe {KEY_PATH}")
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    prepared = json.loads((RESULTS_DIR / "pilot_prepared.json").read_text(encoding="utf-8"))
    refs = json.loads((EVAL_DIR / "dev_pilot_references.json").read_text(encoding="utf-8"))["references"]

    spent = 0.0
    runs = []

    for q in prepared["queries"]:
        qid = q["query_id"]
        gold = refs[qid]["expected_ids"]
        for mode, ctx_key in [("standard_tfidf", "std_ctx"), ("compiled_ctx", "compiled_ctx")]:
            if spent >= BUDGET_CAP_USD:
                print(f"Tope alcanzado ({spent:.5f} >= {BUDGET_CAP_USD}); deteniendo.")
                break
            prompt = (
                f"You are analyzing enterprise artifacts. Answer ONLY with a JSON object "
                f'{{"employee_ids": ["eid_..."]}} containing the exact employee IDs.\n\n'
                f"Question: {q['question']}\n\nContext:\n{q[ctx_key]}"
            )
            res = call_anthropic(api_key, prompt)
            spent += res["cost_usd"]
            pred = extract_eids(res["text"])
            metrics = eval_set(pred, gold)
            runs.append({
                "query_id": qid,
                "product": q["product"],
                "mode": mode,
                "input_tokens": res["input_tokens"],
                "output_tokens": res["output_tokens"],
                "cost_usd": round(res["cost_usd"], 6),
                "latency_ms": res["latency_ms"],
                "pred_ids": pred,
                "gold_ids": gold,
                **metrics,
            })
            print(
                f"{qid} [{mode}]: in={res['input_tokens']} out={res['output_tokens']} "
                f"cost=${res['cost_usd']:.5f} lat={res['latency_ms']}ms exact={metrics['exact_match']} f1={metrics['f1']}"
            )

    summary = {
        "model": MODEL,
        "budget_cap_usd": BUDGET_CAP_USD,
        "total_spent_usd": round(spent, 6),
        "runs": runs,
    }
    (RESULTS_DIR / "pilot_neural.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nTotal piloto gastado: ${spent:.6f} USD (tope ${BUDGET_CAP_USD:.2f})")


if __name__ == "__main__":
    main()
