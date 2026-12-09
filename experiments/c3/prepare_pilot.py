"""C3.03 Piloto (Paso 0, 0 USD) — Partición dev/holdout y medición local de contexto estándar vs. compilado."""

from __future__ import annotations

import json
import math
import random
import re
from collections import Counter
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
OUT_DIR = ROOT / "experiments" / "c3"
EVAL_DIR = OUT_DIR / "evaluation"
RESULTS_DIR = OUT_DIR / "results"

# Tarifas confirmadas en C2 (USD por millón de tokens)
PRICING = {
    "claude-haiku-4-5-20251001": {"in": 1.00, "out": 5.00},
    "claude-sonnet-5-5": {"in": 3.00, "out": 15.00},
}


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def tfidf_top_k(query: str, chunks: list[tuple[str, str]], k: int) -> list[tuple[str, str]]:
    """Recuperación léxica TF-IDF competitiva para el contexto estándar (sin enviar 210k tokens)."""
    q_terms = Counter(tokenize(query))
    docs_tokens = [Counter(tokenize(text)) for _, text in chunks]
    n_docs = len(chunks)
    df: Counter[str] = Counter()
    for dt in docs_tokens:
        for t in dt:
            df[t] += 1

    scored: list[tuple[float, int]] = []
    for idx, dt in enumerate(docs_tokens):
        score = 0.0
        norm = math.sqrt(sum(v * v for v in dt.values())) or 1.0
        for term, q_tf in q_terms.items():
            if term in dt:
                idf = math.log((n_docs + 1) / (df[term] + 1)) + 1.0
                score += q_tf * (dt[term] / norm) * idf
        scored.append((score, idx))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [chunks[idx] for _, idx in scored[:k]]


def build_split() -> dict:
    products = sorted(p.stem for p in (DATA / "products").glob("*.json"))
    holdout_forced = ["CoachForce", "PersonalizeForce"]
    remaining = [p for p in products if p not in holdout_forced]
    rng = random.Random(20261209)
    rng.shuffle(remaining)
    holdout = sorted(holdout_forced + remaining[:13])
    dev = sorted(remaining[13:])
    assert len(dev) == 15 and len(holdout) == 15
    assert set(dev).isdisjoint(set(holdout))
    split = {
        "seed": 20261209,
        "total_products": len(products),
        "dev_products": dev,
        "holdout_products": holdout,
        "note": "CoachForce y PersonalizeForce fijados en holdout para separar las 3 preguntas oficiales de SkillsBench.",
    }
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    (EVAL_DIR / "split.json").write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
    return split


def load_employees() -> tuple[dict[str, dict], dict[str, list[str]]]:
    raw = json.loads((DATA / "metadata" / "employee.json").read_text(encoding="utf-8"))
    by_id: dict[str, dict] = {}
    by_name: dict[str, list[str]] = {}
    if isinstance(raw, dict):
        for eid, info in raw.items():
            if isinstance(info, dict):
                by_id[eid] = info
                name = str(info.get("name", "")).strip()
                if name:
                    by_name.setdefault(name.lower(), []).append(eid)
            else:
                by_id[eid] = {"name": str(info)}
                by_name.setdefault(str(info).lower(), []).append(eid)
    elif isinstance(raw, list):
        for row in raw:
            eid = str(row.get("id") or row.get("employee_id") or "")
            if eid:
                by_id[eid] = row
                name = str(row.get("name", "")).strip()
                if name:
                    by_name.setdefault(name.lower(), []).append(eid)
    return by_id, by_name


def extract_project_alias(obj: dict) -> str:
    """Extrae el nombre del proyecto interno del último Market Research Report (sin hardcodear)."""
    mrrs = [d for d in obj.get("documents", []) if d.get("type") == "Market Research Report"]
    mrrs.sort(key=lambda d: str(d.get("date", "")))
    if not mrrs:
        return ""
    latest = mrrs[-1]
    m = re.match(r"^(?:latest_|final_)?([a-z0-9]+)_market_research_report$", latest.get("id", ""))
    return m.group(1) if m else ""


def prepare_dev_pilot_queries(dev_products: list[str]) -> list[dict]:
    by_id, by_name = load_employees()
    pilot_products = dev_products[:3]
    queries = []

    for idx, prod in enumerate(pilot_products, 1):
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        alias = extract_project_alias(obj)
        question = (
            f"Find the employee IDs of the author and key reviewers (who gave substantive feedback "
            f"or suggestions, not passive attendees) of the latest Market Research Report for the "
            f"{prod} product."
        )

        # --- 1. Contexto Estándar Competitivo (TF-IDF top-25 fragmentos del producto) ---
        chunks: list[tuple[str, str]] = []
        for d in obj.get("documents", []):
            chunks.append((
                f"doc:{d.get('id')}",
                f"[DOC id={d.get('id')} type={d.get('type')} date={d.get('date')} author={d.get('author')}]\n{d.get('content', '')}",
            ))
        for m in obj.get("meeting_transcripts", []):
            chunks.append((
                f"meeting:{m.get('id')}",
                f"[MEETING id={m.get('id')} doc_type={m.get('document_type')} date={m.get('date')} participants={m.get('participants')}]\n{m.get('transcript', '')}",
            ))
        for mc in obj.get("meeting_chats", []):
            chunks.append((f"mchat:{mc.get('id')}", f"[MEETING_CHAT id={mc.get('id')}]\n{mc.get('text', '')}"))
        for s in obj.get("slack", []):
            msg = s.get("Message", {}).get("User", {})
            ch = s.get("Channel", {}).get("name", "")
            replies = " | ".join(
                f"{r.get('User', r).get('userId')}: {r.get('User', r).get('text', '')}"
                for r in s.get("ThreadReplies", [])
            )
            chunks.append((
                f"slack:{s.get('id')}",
                f"[SLACK ch={ch} user={msg.get('userId')} ts={msg.get('timestamp')}] {msg.get('text', '')} {replies}",
            ))

        top_std = tfidf_top_k(f"{question} {alias} Market Research Report feedback review", chunks, k=25)
        std_body = "\n\n".join(text for _, text in top_std)
        # Añadir tabla de empleados mencionados en std_body
        mentioned_std = {
            name: eids for name, eids in by_name.items() if name in std_body.lower()
        }
        std_ctx = std_body + "\n\n[EMPLOYEE_DIRECTORY_MATCHES]\n" + json.dumps(mentioned_std, indent=1)

        # --- 2. Contexto Compilado (ContextPlan: anclaje de MRR latest + reuniones/hilos vinculados) ---
        mrrs = [d for d in obj.get("documents", []) if d.get("type") == "Market Research Report"]
        mrrs.sort(key=lambda d: str(d.get("date", "")))
        latest_mrr = mrrs[-1]
        author_id = latest_mrr.get("author", "")
        mrr_meetings = [
            m for m in obj.get("meeting_transcripts", [])
            if m.get("document_type") == "Market Research Report"
            or "market research report" in m.get("transcript", "").lower()
        ]
        mrr_chats = [
            mc for mc in obj.get("meeting_chats", [])
            if "market_research_report" in mc.get("text", "").lower()
            or "market research report" in mc.get("text", "").lower()
        ]
        mrr_slack = [
            s for s in obj.get("slack", [])
            if "market_research_report" in json.dumps(s).lower()
            or "market research report" in json.dumps(s).lower()
        ]
        comp_parts = [
            f"[TARGET_DOC id={latest_mrr.get('id')} date={latest_mrr.get('date')} author={author_id} link={latest_mrr.get('document_link')}]\n{latest_mrr.get('content', '')[:1500]}"
        ]
        for m in mrr_meetings:
            comp_parts.append(
                f"[LINKED_MEETING id={m.get('id')} date={m.get('date')} participants={m.get('participants')}]\n{m.get('transcript', '')}"
            )
        for mc in mrr_chats:
            comp_parts.append(f"[LINKED_MCHAT id={mc.get('id')}]\n{mc.get('text', '')}")
        for s in mrr_slack:
            msg = s.get("Message", {}).get("User", {})
            ch = s.get("Channel", {}).get("name", "")
            replies = "\n  ".join(
                f"{r.get('User', r).get('userId')}: {r.get('User', r).get('text', '')}"
                for r in s.get("ThreadReplies", [])
            )
            comp_parts.append(
                f"[LINKED_SLACK ch={ch} user={msg.get('userId')} ts={msg.get('timestamp')}]\n{msg.get('text', '')}\n  {replies}"
            )
        comp_body = "\n\n".join(comp_parts)
        mentioned_comp = {
            name: eids for name, eids in by_name.items() if name in comp_body.lower()
        }
        if author_id and author_id in by_id:
            mentioned_comp[str(by_id[author_id].get("name", author_id)).lower()] = [author_id]
        compiled_ctx = comp_body + "\n\n[EMPLOYEE_DIRECTORY_MINIMAL]\n" + json.dumps(mentioned_comp, indent=1)

        std_tok = max(1, len(std_ctx) // 4)
        comp_tok = max(1, len(compiled_ctx) // 4)
        queries.append({
            "query_id": f"dev_pilot_{idx}",
            "product": prod,
            "alias_detected": alias,
            "question": question,
            "author_id_from_doc_meta": author_id,
            "latest_mrr_id": latest_mrr.get("id"),
            "std_chars": len(std_ctx),
            "std_est_tokens": std_tok,
            "compiled_chars": len(compiled_ctx),
            "compiled_est_tokens": comp_tok,
            "est_reduction_pct": round(100.0 * (1.0 - comp_tok / std_tok), 1),
            "std_ctx": std_ctx,
            "compiled_ctx": compiled_ctx,
        })

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    summary = [
        {k: v for k, v in q.items() if k not in ("std_ctx", "compiled_ctx")} for q in queries
    ]
    total_std_tok = sum(q["std_est_tokens"] for q in queries)
    total_comp_tok = sum(q["compiled_est_tokens"] for q in queries)
    # Estimación conservadora con Haiku 4.5 (incluyendo ~300 tokens salida por llamada)
    est_haiku_usd = (
        (total_std_tok + total_comp_tok) * PRICING["claude-haiku-4-5-20251001"]["in"] / 1e6
        + (2 * len(queries) * 300) * PRICING["claude-haiku-4-5-20251001"]["out"] / 1e6
    )
    payload = {
        "queries": queries,
        "summary": summary,
        "total_std_est_tokens": total_std_tok,
        "total_compiled_est_tokens": total_comp_tok,
        "est_pilot_haiku_usd": round(est_haiku_usd, 5),
    }
    (RESULTS_DIR / "pilot_prepared.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(
        f"Total est tokens -> std: {total_std_tok:,}, compiled: {total_comp_tok:,} "
        f"(reducción {100.0*(1-total_comp_tok/total_std_tok):.1f}%), est Haiku USD: {est_haiku_usd:.5f}"
    )
    return queries


def main() -> None:
    split = build_split()
    prepare_dev_pilot_queries(split["dev_products"])


if __name__ == "__main__":
    main()
