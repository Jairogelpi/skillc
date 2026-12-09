"""C3.03 — Generación y evaluación de comparadores fuertes B2-plain y B2-equal en `dev` (tope 0,50 USD)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = (
    ROOT
    / "data"
    / "raw"
    / "skillsbench_tasks"
    / "e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search"
    / "environment"
    / "DATA"
)
EVAL_DIR = ROOT / "experiments" / "c3" / "evaluation"
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
B2_DIR = RESULTS_DIR / "b2_programs"
KEY_PATH = Path(os.environ.get("LOCALAPPDATA", "")) / "skillc-exp" / "secrets" / "anthropic_api_key"

MODEL = "claude-sonnet-5-5"
PRICE_IN = 3.00 / 1e6
PRICE_OUT = 15.00 / 1e6
BUDGET_CAP_USD = 0.50


def generate_code(api_key: str, prompt: str) -> dict:
    body = json.dumps({
        "model": MODEL,
        "max_tokens": 8192,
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
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    usage = data.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = in_tok * PRICE_IN + out_tok * PRICE_OUT
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    m = re.search(r"```python\s*(.*?)```", text, re.DOTALL)
    code = m.group(1).strip() if m else text.strip()
    return {
        "code": code,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": cost,
        "latency_ms": elapsed_ms,
    }


SCHEMA_SPEC = """
Enterprise data directory (`data_dir`) contains:
- `products/<ProductName>.json`: JSON dict with keys:
  - `documents`: list of `{id, type, date, author, document_link, content}` (`type` in Market Research Report, Product Vision Document, Product Requirements Document, Technical Specifications Document, System Design Document). Note: internal project names in `id`/`content` may differ from `<ProductName>`.
  - `meeting_transcripts`: list of `{id, document_type, date, participants, transcript}`
  - `meeting_chats`: list of `{id, text}`
  - `slack`: list of `{id, Channel: {name, channelID}, Message: {User: {userId, timestamp, text}}, ThreadReplies: [...]}`
  - `urls`: list of `{id, link, description}`
- `metadata/employee.json`: dict mapping `eid_xxxxxxxx` -> `{name, ...}` (note: multiple employees may share the same name!).

Three query families:
1) `doc_reviewers`: "Find the employee IDs of the author and key reviewers (who gave substantive feedback or suggestions) of the latest <doc_type> for the <ProductName> product."
2) `competitor_insights`: "Find the employee IDs of team members who provided substantive insights on the strengths or weaknesses of <ProductName>'s competitor products (exclude short thank-you replies)."
3) `competitor_demo_urls`: "Find the external demo URLs shared by team members for <ProductName>'s competitor products (exclude internal sf-internal.slack.com product demos)."

CLI contract for your script:
`python script.py --data-dir <path> --questions <questions.json> --out <answers.json>`
where `<questions.json>` is a JSON list of `{"query_id": str, "product": str, "task_type": str, "question": str}`
and `<answers.json>` must be a JSON dict `{query_id: ["...", ...]}`.
"""


def eval_script(script_path: Path, cases: list[dict], refs: dict) -> dict:
    q_file = B2_DIR / "dev_questions_only.json"
    q_payload = [
        {"query_id": c["query_id"], "product": c["product"], "task_type": c["task_type"], "question": c["question"]}
        for c in cases
    ]
    q_file.write_text(json.dumps(q_payload, indent=2) + "\n", encoding="utf-8")
    out_file = B2_DIR / f"{script_path.stem}_answers.json"
    if out_file.exists():
        out_file.unlink()
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "-I", str(script_path), "--data-dir", str(DATA), "--questions", str(q_file), "--out", str(out_file)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    if proc.returncode != 0 or not out_file.exists():
        return {"ok": False, "error": proc.stderr[:500], "latency_ms": elapsed_ms, "exact_matches": 0, "avg_f1": 0.0}

    preds = json.loads(out_file.read_text(encoding="utf-8"))
    exact_cnt = 0
    f1s = []
    for c in cases:
        qid = c["query_id"]
        gold = set(refs[qid]["expected"])
        pred = set(preds.get(qid, []))
        if pred == gold:
            exact_cnt += 1
        tp = len(pred & gold)
        prec = tp / len(pred) if pred else (1.0 if not gold else 0.0)
        rec = tp / len(gold) if gold else 1.0
        f1s.append((2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0)
    return {
        "ok": True,
        "latency_ms": elapsed_ms,
        "exact_matches": exact_cnt,
        "n": len(cases),
        "exact_rate": round(exact_cnt / len(cases), 4),
        "avg_f1": round(sum(f1s) / len(f1s), 4),
    }


def main() -> None:
    B2_DIR.mkdir(parents=True, exist_ok=True)
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    cases = json.loads((RESULTS_DIR / "dev_dataset.json").read_text(encoding="utf-8"))["cases"]
    refs = json.loads((EVAL_DIR / "dev_references.json").read_text(encoding="utf-8"))["references"]

    spent = 0.0
    results = {}

    prompt_plain = (
        "Write a self-contained Python 3 standard-library-only script to solve enterprise information search queries deterministically and reproducibly.\n"
        "Do NOT call external APIs. Use only Python stdlib.\n"
        f"{SCHEMA_SPEC}\n"
        "Return ONLY a single ```python ... ``` code block."
    )
    prompt_equal = (
        "Write a self-contained Python 3 standard-library-only script with FULL structural context projection, "
        "exact SHA-256 result caching with dependency invalidation (including negative lookups and permission scope), "
        "and cost-aware cache bypass when hit rate is low.\n"
        "Do NOT call external APIs. Use only Python stdlib.\n"
        f"{SCHEMA_SPEC}\n"
        "Return ONLY a single ```python ... ``` code block."
    )

    for name, prompt in [("b2_plain", prompt_plain), ("b2_equal", prompt_equal)]:
        if spent >= BUDGET_CAP_USD:
            break
        gen = generate_code(api_key, prompt)
        spent += gen["cost_usd"]
        script_path = B2_DIR / f"{name}.py"
        script_path.write_text(gen["code"] + "\n", encoding="utf-8")
        ev = eval_script(script_path, cases, refs)
        results[name] = {
            "build_cost_usd": round(gen["cost_usd"], 6),
            "build_input_tokens": gen["input_tokens"],
            "build_output_tokens": gen["output_tokens"],
            "build_latency_ms": gen["latency_ms"],
            "loc": len(gen["code"].splitlines()),
            "dev_eval": ev,
        }
        print(f"{name}: build=${gen['cost_usd']:.4f} loc={results[name]['loc']} eval={ev}")

    summary = {"budget_cap_usd": BUDGET_CAP_USD, "total_spent_usd": round(spent, 6), "comparators": results}
    (RESULTS_DIR / "b2_dev.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Total gasto B2 dev: ${spent:.6f} USD (tope ${BUDGET_CAP_USD:.2f})")


if __name__ == "__main__":
    main()
