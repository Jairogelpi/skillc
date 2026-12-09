"""C3.04 — Agente convencional B1 (Claude Sonnet 5.5 con herramientas sobre `/root/DATA`) en submuestra congelada."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_dev import KEY_PATH, PRICING, eval_set, extract_items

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
SKILL_MD = DATA.parent / "skills" / "enterprise-artifact-search" / "SKILL.md"

MODEL = "claude-sonnet-5-5"
BUDGET_CAP_USD = 0.55  # Mantiene eval_holdout + B1 <= 1.20 USD


TOOLS = [
    {
        "name": "search_product",
        "description": "Search inside a product JSON file (`products/<Product>.json`) for a keyword or regex across documents, meetings, meeting_chats, slack, and urls. Returns up to 15 matching snippets.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string"},
                "query": {"type": "string"},
                "section": {"type": "string", "enum": ["all", "documents", "meeting_transcripts", "slack", "urls"]},
            },
            "required": ["product", "query"],
        },
    },
    {
        "name": "lookup_employees",
        "description": "Look up employee IDs (`eid_...`) in `metadata/employee.json` matching a full or partial name.",
        "input_schema": {
            "type": "object",
            "properties": {"name_query": {"type": "string"}},
            "required": ["name_query"],
        },
    },
]


def exec_tool(name: str, args: dict, emp_db: dict) -> str:
    if name == "lookup_employees":
        q = args["name_query"].strip().lower()
        matches = {
            eid: info for eid, info in emp_db.items()
            if q in str(info.get("name", info)).lower()
        }
        return json.dumps(dict(list(matches.items())[:20]), ensure_ascii=False)

    prod = args["product"].replace(".json", "")
    path = DATA / "products" / f"{prod}.json"
    if not path.exists():
        return f"Product file not found: {prod}"
    obj = json.loads(path.read_text(encoding="utf-8"))
    sec = args.get("section", "all")
    q = args["query"].lower()
    hits: list[str] = []

    if sec in ("all", "documents"):
        for d in obj.get("documents", []):
            txt = json.dumps(d, ensure_ascii=False)
            if q in txt.lower():
                hits.append(f"[DOC id={d.get('id')} type={d.get('type')} date={d.get('date')} author={d.get('author')}] {d.get('content','')[:800]}")
    if sec in ("all", "meeting_transcripts"):
        for m in obj.get("meeting_transcripts", []):
            txt = json.dumps(m, ensure_ascii=False)
            if q in txt.lower():
                hits.append(f"[MEETING id={m.get('id')} doc_type={m.get('document_type')} date={m.get('date')} participants={m.get('participants')}] {m.get('transcript','')[:1400]}")
    if sec in ("all", "slack"):
        for s in obj.get("slack", []):
            u = s.get("Message", {}).get("User", {})
            txt = f"{u.get('text','')} {s.get('ThreadReplies', [])}"
            if q in txt.lower():
                hits.append(f"[SLACK ch={s.get('Channel',{}).get('name')} user={u.get('userId')}] {u.get('text','')[:400]}")
    if sec in ("all", "urls"):
        for u in obj.get("urls", []):
            if q in json.dumps(u, ensure_ascii=False).lower():
                hits.append(f"[URL {u.get('link')}] {u.get('description')}")

    return "\n\n".join(hits[:15]) if hits else "No matches."


def run_agent_question(api_key: str, skill_text: str, question: str, prod: str, emp_db: dict, max_turns: int = 6) -> dict:
    messages: list[dict] = [
        {
            "role": "user",
            "content": (
                f"Skill instructions summary:\n{skill_text[:2500]}\n\n"
                f"Target product file hint: `{prod}`\n"
                f"Question: {question}\n\n"
                'Use the tools as needed, then respond with ONLY a JSON object {"items": [...]}'
            ),
        }
    ]
    in_tok = 0
    out_tok = 0
    turns = 0
    t0 = time.perf_counter()
    final_text = ""

    for _ in range(max_turns):
        turns += 1
        body = json.dumps({
            "model": MODEL,
            "max_tokens": 1024,
            "tools": TOOLS,
            "messages": messages,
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
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        usage = data.get("usage", {})
        in_tok += int(usage.get("input_tokens", 0))
        out_tok += int(usage.get("output_tokens", 0))

        content = data.get("content", [])
        messages.append({"role": "assistant", "content": content})
        tool_uses = [b for b in content if b.get("type") == "tool_use"]
        if not tool_uses:
            final_text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            break
        tool_results = []
        for tu in tool_uses:
            res_str = exec_tool(tu["name"], tu["input"], emp_db)
            tool_results.append({"type": "tool_result", "tool_use_id": tu["id"], "content": res_str})
        messages.append({"role": "user", "content": tool_results})

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    cost = in_tok * PRICING[MODEL]["in"] + out_tok * PRICING[MODEL]["out"]
    return {
        "text": final_text,
        "turns": turns,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": cost,
        "latency_ms": elapsed_ms,
    }


def main() -> None:
    api_key = KEY_PATH.read_text(encoding="utf-8").strip()
    emp_db = json.loads((DATA / "metadata" / "employee.json").read_text(encoding="utf-8"))
    skill_text = SKILL_MD.read_text(encoding="utf-8")
    data = json.loads((RESULTS_DIR / "holdout_dataset.json").read_text(encoding="utf-8"))
    sub_ids = set(data["b1_subsample_ids"])
    cases = [c for c in data["cases"] if c["query_id"] in sub_ids]
    refs = json.loads((EVAL_DIR / "holdout_references.json").read_text(encoding="utf-8"))["references"]

    spent = 0.0
    runs = []
    for c in cases:
        if spent >= BUDGET_CAP_USD:
            print(f"Tope B1 alcanzado (${spent:.4f}); deteniendo.")
            break
        qid = c["query_id"]
        gold = refs[qid]["expected"]
        res = run_agent_question(api_key, skill_text, c["question"], c["product"], emp_db)
        spent += res["cost_usd"]
        pred = extract_items(res["text"], c["answer_kind"])
        m = eval_set(pred, gold)
        runs.append({
            "query_id": qid,
            "source": c["source"],
            "product": c["product"],
            "turns": res["turns"],
            "input_tokens": res["input_tokens"],
            "output_tokens": res["output_tokens"],
            "cost_usd": round(res["cost_usd"], 6),
            "latency_ms": res["latency_ms"],
            "pred": pred,
            "gold": gold,
            **m,
        })
        print(f"B1 {qid} ({c['product']}): turns={res['turns']} in={res['input_tokens']} cost=${res['cost_usd']:.4f} exact={m['exact_match']} f1={m['f1']}")

    n = len(runs)
    summary = {
        "model": MODEL,
        "n": n,
        "exact_matches": sum(1 for r in runs if r["exact_match"]),
        "avg_f1": round(sum(r["f1"] for r in runs) / n, 4) if n else 0.0,
        "total_input_tokens": sum(r["input_tokens"] for r in runs),
        "total_cost_usd": round(spent, 6),
        "avg_latency_ms": round(sum(r["latency_ms"] for r in runs) / n, 1) if n else 0.0,
        "runs": runs,
    }
    (RESULTS_DIR / "b1_holdout.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Total gasto B1 holdout (n={n}): ${spent:.6f} USD")


if __name__ == "__main__":
    main()
