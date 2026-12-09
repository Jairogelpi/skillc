"""C5.06.01 — Captura de 3 ejecuciones funcionales de referencia B1 en dev (<= $0.08 USD).

Ejecuta un agente B1 real (Anthropic tool-use con SKILL.md original completo y acceso de lectura
a DATA/products/<Product>.json y DATA/metadata/employee.json) sobre 3 casos dev NO vacíos
(1 por cada task_type: dev_q02, dev_q06, dev_q12):
  - Sin etiquetas de referencia en ningún prompt o herramienta del agente.
  - Control presupuestario PRE-FLIGHT endurecido (1 byte/token + 256, lock atómico) con tope $0.08 USD.
  - Verificación independiente de F1 >= 0.85 tras cada ejecución.
  - Registro completo de trazas (turnos, tool_calls, recursos observados, tokens, coste, latencia).
  - holdout_v2 permanece completamente intacto (nunca se lee ni se abre).
"""

import contextlib
import datetime
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
SKILL_MD_PATH = DATA_DIR.parent / "skills/enterprise-artifact-search/SKILL.md"
DEV_DS_PATH = ROOT / "experiments/c3/results/dev_dataset.json"
DEV_REFS_PATH = ROOT / "experiments/c3/evaluation/dev_references.json"
SPLIT_PATH = ROOT / "experiments/c3/evaluation/split.json"
LEDGER_PATH = EXP_DIR / "b1_traces_ledger.jsonl"
OUT_TRACES_PATH = EXP_DIR / "b1_dev_traces.json"

MODEL = "claude-haiku-4-5-20251001"
INPUT_USD_PER_M = 1.00
OUTPUT_USD_PER_M = 5.00
HARD_CAP_USD = 0.08
MAX_TURNS = 6
MAX_TOKENS_PER_TURN = 700
TARGET_QIDS = ["dev_q02", "dev_q06", "dev_q12"]

TOOLS = [
    {
        "name": "inspect_product_index",
        "description": "Return a compact index of a product JSON file (DATA/products/<product>.json): list of documents (id, type, date, author), meeting_transcripts (id, document_type, date, participants), counts of slack/urls/meeting_chats.",
        "input_schema": {
            "type": "object",
            "properties": {"product": {"type": "string"}},
            "required": ["product"],
        },
    },
    {
        "name": "read_item",
        "description": "Read a specific document or meeting_transcript by id from DATA/products/<product>.json.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string"},
                "section": {"type": "string", "enum": ["documents", "meeting_transcripts"]},
                "item_id": {"type": "string"},
            },
            "required": ["product", "section", "item_id"],
        },
    },
    {
        "name": "search_product",
        "description": "Search inside DATA/products/<product>.json for a keyword or regex across documents, meeting_transcripts, meeting_chats, slack, or urls. Returns up to 15 matching entries.",
        "input_schema": {
            "type": "object",
            "properties": {
                "product": {"type": "string"},
                "query": {"type": "string"},
                "section": {
                    "type": "string",
                    "enum": ["all", "documents", "meeting_transcripts", "slack", "urls"],
                },
            },
            "required": ["product", "query"],
        },
    },
    {
        "name": "list_urls",
        "description": "List all URL entries (id, link, description) in DATA/products/<product>.json, plus any http(s) URLs found in Slack messages.",
        "input_schema": {
            "type": "object",
            "properties": {"product": {"type": "string"}},
            "required": ["product"],
        },
    },
    {
        "name": "lookup_employees",
        "description": "Look up employee IDs (eid_...) and names in DATA/metadata/employee.json by partial name or eid.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
]


class BudgetBlockedError(Exception):
    pass


@contextlib.contextmanager
def ledger_lock(path: Path, timeout_s: float = 30.0):
    lock_path = Path(f"{path}.lock")
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            os.close(fd)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Timeout waiting lock {lock_path}")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def read_spent_usd() -> float:
    if not LEDGER_PATH.exists():
        return 0.0
    total = 0.0
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("status") == "ok":
            total += float(rec.get("cost_usd", 0.0))
    return total


def append_ledger(rec: dict) -> None:
    with open(LEDGER_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()


def call_anthropic_tools_preflight(
    system_text: str,
    messages: list[dict],
    qid: str,
    turn: int,
) -> tuple[dict, dict]:
    payload_dict = {
        "model": MODEL,
        "max_tokens": MAX_TOKENS_PER_TURN,
        "temperature": 0.0,
        "system": system_text,
        "tools": TOOLS,
        "messages": messages,
    }
    body_bytes = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")
    # Cota superior matemática garantizada: 1 byte UTF-8 <= 1 token BPE (+256 overhead)
    upper_in_tokens = len(body_bytes) + 256
    upper_max_usd = (upper_in_tokens * INPUT_USD_PER_M + MAX_TOKENS_PER_TURN * OUTPUT_USD_PER_M) / 1_000_000.0

    with ledger_lock(LEDGER_PATH):
        spent_before = read_spent_usd()
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if spent_before + upper_max_usd > HARD_CAP_USD + 1e-12:
            append_ledger(
                {
                    "timestamp": now_iso,
                    "query_id": qid,
                    "turn": turn,
                    "model": MODEL,
                    "spent_before_usd": round(spent_before, 6),
                    "guaranteed_max_call_usd": round(upper_max_usd, 6),
                    "hard_cap_usd": HARD_CAP_USD,
                    "cost_usd": 0.0,
                    "status": "blocked_preflight",
                }
            )
            raise BudgetBlockedError(
                f"PRE-FLIGHT BLOCK on {qid} turn {turn}: spent=${spent_before:.6f} + max=${upper_max_usd:.6f} > ${HARD_CAP_USD:.2f}"
            )

        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if not api_key:
            raise RuntimeError("ANTHROPIC_API_KEY no definida")

        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages",
            data=body_bytes,
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            method="POST",
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                obj = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            append_ledger(
                {
                    "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "query_id": qid,
                    "turn": turn,
                    "model": MODEL,
                    "spent_before_usd": round(spent_before, 6),
                    "guaranteed_max_call_usd": round(upper_max_usd, 6),
                    "hard_cap_usd": HARD_CAP_USD,
                    "cost_usd": 0.0,
                    "status": "error",
                    "error": str(exc)[:300],
                }
            )
            raise
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        usage = obj.get("usage", {})
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        cost = round((in_tok * INPUT_USD_PER_M + out_tok * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
        spent_after = round(spent_before + cost, 6)

        rec = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "query_id": qid,
            "turn": turn,
            "model": MODEL,
            "spent_before_usd": round(spent_before, 6),
            "guaranteed_max_call_usd": round(upper_max_usd, 6),
            "hard_cap_usd": HARD_CAP_USD,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": cost,
            "spent_after_usd": spent_after,
            "latency_ms": lat_ms,
            "status": "ok",
        }
        append_ledger(rec)
        return obj, rec


def exec_tool(name: str, args: dict, emp_db: dict, allowed_products: set[str] | None = None) -> tuple[str, list[str]]:
    """Ejecuta herramienta autorizada sobre DATA/products (con allowlist dev) y DATA/metadata/employee.json."""
    observed: list[str] = []
    if name == "lookup_employees":
        observed.append("DATA/metadata/employee.json")
        q = str(args.get("query", "")).strip().lower()
        matches = {}
        for eid, info in emp_db.items():
            nm = str(info.get("name", info) if isinstance(info, dict) else info)
            if q in eid.lower() or q in nm.lower():
                matches[eid] = nm
                if len(matches) >= 25:
                    break
        return json.dumps(matches, ensure_ascii=False), observed

    prod = str(args.get("product", "")).replace(".json", "").strip()
    if allowed_products is not None and prod not in allowed_products:
        return f"Access denied: product '{prod}' is outside the authorized dev allowlist.", observed
    pfile = DATA_DIR / "products" / f"{prod}.json"
    if not pfile.exists():
        return f"Product file not found: products/{prod}.json", observed
    observed.append(f"DATA/products/{prod}.json")
    obj = json.loads(pfile.read_text(encoding="utf-8"))

    if name == "inspect_product_index":
        idx = {
            "product": prod,
            "documents": [
                {"id": d.get("id"), "type": d.get("type"), "date": d.get("date"), "author": d.get("author")}
                for d in obj.get("documents", [])
            ],
            "meeting_transcripts": [
                {
                    "id": m.get("id"),
                    "document_type": m.get("document_type"),
                    "date": m.get("date"),
                    "participants": m.get("participants"),
                }
                for m in obj.get("meeting_transcripts", [])
            ],
            "counts": {
                "documents": len(obj.get("documents", [])),
                "meeting_transcripts": len(obj.get("meeting_transcripts", [])),
                "meeting_chats": len(obj.get("meeting_chats", [])),
                "slack": len(obj.get("slack", [])),
                "urls": len(obj.get("urls", [])),
            },
        }
        return json.dumps(idx, ensure_ascii=False)[:5500], observed

    if name == "read_item":
        sec = args.get("section")
        iid = str(args.get("item_id", ""))
        for item in obj.get(sec, []):
            if str(item.get("id")) == iid:
                observed.append(f"DATA/products/{prod}.json#{sec}:{iid}")
                if sec == "documents":
                    return json.dumps(
                        {
                            "id": item.get("id"),
                            "type": item.get("type"),
                            "date": item.get("date"),
                            "author": item.get("author"),
                            "content": str(item.get("content", ""))[:3500],
                        },
                        ensure_ascii=False,
                    ), observed
                return json.dumps(
                    {
                        "id": item.get("id"),
                        "document_type": item.get("document_type"),
                        "date": item.get("date"),
                        "participants": item.get("participants"),
                        "transcript": str(item.get("transcript", ""))[:4500],
                    },
                    ensure_ascii=False,
                ), observed
        return f"Item {iid} not found in {sec}", observed

    if name == "list_urls":
        urls_list = [
            {"id": u.get("id"), "link": u.get("link"), "description": str(u.get("description", ""))[:200]}
            for u in obj.get("urls", [])
        ]
        slack_urls = []
        url_re = re.compile(r"https?://[^\s<>\"'\]\)]+")
        for s in obj.get("slack", []):
            ch = s.get("Channel", {}).get("name", "")
            msg = s.get("Message", {}).get("User", {})
            txt = str(msg.get("text", ""))
            for u in url_re.findall(txt):
                slack_urls.append({"ch": ch, "user": msg.get("userId"), "url": u, "snippet": txt[:200]})
            for r in s.get("ThreadReplies", []):
                ru = r.get("User", r)
                rt = str(ru.get("text", ""))
                for u in url_re.findall(rt):
                    slack_urls.append({"ch": ch, "user": ru.get("userId"), "url": u, "snippet": rt[:200]})
        observed.append(f"DATA/products/{prod}.json#urls+slack")
        return json.dumps({"urls": urls_list, "slack_urls": slack_urls}, ensure_ascii=False)[:5500], observed

    if name == "search_product":
        sec = args.get("section", "all")
        q = str(args.get("query", "")).strip()
        try:
            pat = re.compile(q, re.IGNORECASE)
        except re.error:
            pat = re.compile(re.escape(q), re.IGNORECASE)
        hits = []
        if sec in ("all", "documents"):
            for d in obj.get("documents", []):
                txt = json.dumps(d, ensure_ascii=False)
                if pat.search(txt):
                    hits.append(
                        f"[DOC id={d.get('id')} type={d.get('type')} date={d.get('date')} author={d.get('author')}] "
                        f"{str(d.get('content', ''))[:350]}"
                    )
        if sec in ("all", "meeting_transcripts"):
            for m in obj.get("meeting_transcripts", []):
                txt = json.dumps(m, ensure_ascii=False)
                if pat.search(txt):
                    hits.append(
                        f"[MEETING id={m.get('id')} doc_type={m.get('document_type')} date={m.get('date')} participants={m.get('participants')}] "
                        f"{str(m.get('transcript', ''))[:400]}"
                    )
        if sec in ("all", "slack"):
            for s in obj.get("slack", []):
                txt = json.dumps(s, ensure_ascii=False)
                if pat.search(txt):
                    msg = s.get("Message", {}).get("User", {})
                    ch = s.get("Channel", {}).get("name", "")
                    replies = " | ".join(
                        f"{r.get('User', r).get('userId')}: {str(r.get('User', r).get('text', ''))[:160]}"
                        for r in s.get("ThreadReplies", [])
                    )
                    hits.append(
                        f"[SLACK ch={ch} user={msg.get('userId')}] {str(msg.get('text', ''))[:250]} || REPLIES: {replies[:600]}"
                    )
        if sec in ("all", "urls"):
            for u in obj.get("urls", []):
                txt = json.dumps(u, ensure_ascii=False)
                if pat.search(txt):
                    hits.append(f"[URL link={u.get('link')}] {str(u.get('description', ''))[:250]}")
        observed.append(f"DATA/products/{prod}.json#search:{sec}")
        return ("\n".join(hits[:15]) if hits else "No matches.")[:5500], observed

    return f"Unknown tool: {name}", observed


def parse_final_answers(text: str) -> tuple[list[str], bool]:
    """Devuelve (answers, strict_json_valid) separando JSON estricto del fallback regex."""
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict) and isinstance(obj.get("answers"), list):
            return sorted({str(x).strip() for x in obj["answers"] if str(x).strip()}), True
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[^{}]*\"answers\"\s*:\s*\[.*?\]\s*\}", text, flags=re.DOTALL)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj.get("answers"), list):
                return sorted({str(x).strip() for x in obj["answers"] if str(x).strip()}), False
        except json.JSONDecodeError:
            pass
    eids = re.findall(r"eid_[a-f0-9]+", text)
    if eids:
        return sorted(set(eids)), False
    urls = re.findall(r"https?://[^\s\"'<>\]\)]+", text)
    return sorted(set(u.rstrip(".,;:") for u in urls)), False


def compute_metrics(pred: list[str], expected: list[str]) -> dict:
    p_set = {x.strip() for x in pred if x.strip()}
    e_set = {x.strip() for x in expected if x.strip()}
    inter = len(p_set & e_set)
    prec = inter / len(p_set) if p_set else (1.0 if not e_set else 0.0)
    rec = inter / len(e_set) if e_set else (1.0 if not p_set else 0.0)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "exact_match": p_set == e_set,
        "meets_f1_085": f1 >= 0.85,
        "n_pred": len(p_set),
        "n_expected": len(e_set),
    }


def main() -> None:
    # Conservar siempre el ledger acumulado (nunca borrar contabilidad previa)
    allowed_dev_products = set(json.loads(SPLIT_PATH.read_text(encoding="utf-8"))["dev_products"])
    skill_md = SKILL_MD_PATH.read_text(encoding="utf-8")
    emp_db = json.loads((DATA_DIR / "metadata/employee.json").read_text(encoding="utf-8"))
    ds_by_id = {c["query_id"]: c for c in json.loads(DEV_DS_PATH.read_text(encoding="utf-8"))["cases"]}
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]

    system_text = (
        "You are an enterprise information search agent following the SKILL.md instructions below.\n"
        "Use the provided tools to inspect the product's data files accurately and concisely.\n"
        "When you have verified the complete answer, respond with ONLY raw JSON: {\"answers\": [...]}\n"
        "(sorted unique employee IDs `eid_...` or demo URLs `https://...`).\n\n"
        f"SKILL.md:\n{skill_md}"
    )

    traces = []
    for qid in TARGET_QIDS:
        c = ds_by_id[qid]
        expected = sorted(set(refs[qid]["expected"]))
        assert len(expected) > 0, f"{qid} debe ser no vacío!"
        print(f"\n=== B1 ejecutando {qid} ({c['product']} | {c['task_type']}) ===")

        messages: list[dict] = [
            {
                "role": "user",
                "content": (
                    f"Product: {c['product']}\n"
                    f"Question: {c['question']}\n\n"
                    "Use the tools to find the exact answer and finish with JSON {\"answers\": [...]}."
                ),
            }
        ]
        turns_log = []
        observed_resources: set[str] = set()
        final_text = ""
        blocked_reason = None

        for turn in range(1, MAX_TURNS + 1):
            try:
                resp_obj, rec = call_anthropic_tools_preflight(system_text, messages, qid, turn)
            except BudgetBlockedError as exc:
                blocked_reason = str(exc)
                print(f"    [STOP] {blocked_reason}")
                break
            except Exception as exc:
                blocked_reason = f"error: {exc}"
                print(f"    [ERROR] {blocked_reason}")
                break

            content_blocks = resp_obj.get("content", [])
            messages.append({"role": "assistant", "content": content_blocks})
            tool_uses = [b for b in content_blocks if b.get("type") == "tool_use"]
            text_parts = [b.get("text", "") for b in content_blocks if b.get("type") == "text"]
            turn_text = "\n".join(text_parts).strip()

            tool_records = []
            if tool_uses:
                tool_results = []
                for tu in tool_uses:
                    t_name = tu["name"]
                    t_in = tu.get("input", {})
                    t_out, obs = exec_tool(t_name, t_in, emp_db, allowed_products=allowed_dev_products)
                    observed_resources.update(obs)
                    tool_records.append(
                        {
                            "tool": t_name,
                            "input": t_in,
                            "output_chars": len(t_out),
                            "output_preview": t_out[:400],
                            "full_output": t_out,
                            "observed_resources": obs,
                        }
                    )
                    tool_results.append(
                        {"type": "tool_result", "tool_use_id": tu["id"], "content": t_out}
                    )
                messages.append({"role": "user", "content": tool_results})

            turns_log.append(
                {
                    "turn": turn,
                    "stop_reason": resp_obj.get("stop_reason"),
                    "tool_calls": tool_records,
                    "assistant_text": turn_text[:600],
                    "input_tokens": rec["input_tokens"],
                    "output_tokens": rec["output_tokens"],
                    "cost_usd": rec["cost_usd"],
                    "latency_ms": rec["latency_ms"],
                }
            )
            print(
                f"    turn {turn}: tools={[tr['tool'] for tr in tool_records]}, "
                f"in={rec['input_tokens']}, out={rec['output_tokens']}, cost=${rec['cost_usd']:.5f}"
            )
            if not tool_uses or resp_obj.get("stop_reason") == "end_turn":
                final_text = turn_text
                break

        pred, strict_json = parse_final_answers(final_text)
        verif = compute_metrics(pred, expected)
        verif["strict_json_valid"] = strict_json
        q_cost = round(sum(t["cost_usd"] for t in turns_log), 6)
        q_lat = round(sum(t["latency_ms"] for t in turns_log), 1)
        print(
            f"    RESULT {qid}: F1={verif['f1']:.4f} (EM={verif['exact_match']}, >=0.85={verif['meets_f1_085']}), "
            f"pred={len(pred)}/exp={len(expected)}, cost=${q_cost:.5f}"
        )

        traces.append(
            {
                "query_id": qid,
                "product": c["product"],
                "task_type": c["task_type"],
                "question": c["question"],
                "model": MODEL,
                "blocked_reason": blocked_reason,
                "turns": turns_log,
                "final_answers": pred,
                "observed_resources_note": "Observed resources accessed during B1 run; NOT proven minimal necessary dependencies.",
                "observed_resources": sorted(observed_resources),
                "independent_verification": verif,
                "total_cost_usd": q_cost,
                "total_latency_ms": q_lat,
            }
        )

    ledger = [
        json.loads(line)
        for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok"), 6)
    n_pass = sum(1 for t in traces if t["independent_verification"]["meets_f1_085"])

    out = {
        "phase": "C5.06.01",
        "model": MODEL,
        "hard_cap_usd": HARD_CAP_USD,
        "total_spent_usd": total_spent,
        "within_cap": total_spent <= HARD_CAP_USD,
        "holdout_v2_opened": False,
        "traces_captured": len(traces),
        "traces_meeting_f1_085": n_pass,
        "ledger_calls_ok": sum(1 for e in ledger if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger if e["status"] == "blocked_preflight"),
        "ledger_calls_error": sum(1 for e in ledger if e["status"] == "error"),
        "traces": traces,
    }
    OUT_TRACES_PATH.write_bytes((json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"\n=== C5.06.01 FINALIZADO: spent=${total_spent:.6f} / ${HARD_CAP_USD:.2f} | pass(F1>=0.85)={n_pass}/{len(traces)} ===")


if __name__ == "__main__":
    main()
