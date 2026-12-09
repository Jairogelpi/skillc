"""C3.03 — Construye y congela las 15 consultas variadas de `dev`, referencias independientes y 3 modos de contexto (0 USD)."""

from __future__ import annotations

import json
import math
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
EVAL_DIR = ROOT / "experiments" / "c3" / "evaluation"
RESULTS_DIR = ROOT / "experiments" / "c3" / "results"
SPLIT = json.loads((EVAL_DIR / "split.json").read_text(encoding="utf-8"))


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9_]+", text.lower())


def tfidf_top_k(query: str, chunks: list[tuple[str, str]], k: int) -> list[tuple[str, str]]:
    if not chunks:
        return []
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


def load_employees() -> tuple[dict[str, dict], dict[str, list[str]]]:
    raw = json.loads((DATA / "metadata" / "employee.json").read_text(encoding="utf-8"))
    by_id: dict[str, dict] = {}
    by_name: dict[str, list[str]] = {}
    for eid, info in raw.items():
        if isinstance(info, dict):
            by_id[eid] = info
            name = str(info.get("name", "")).strip()
            if name:
                by_name.setdefault(name.lower(), []).append(eid)
        else:
            by_id[eid] = {"name": str(info)}
            by_name.setdefault(str(info).lower(), []).append(eid)
    return by_id, by_name


def product_chunks(obj: dict) -> list[tuple[str, str, str]]:
    """Devuelve (kind, id, texto) para todos los artefactos del producto."""
    out: list[tuple[str, str, str]] = []
    for d in obj.get("documents", []):
        out.append((
            "doc",
            str(d.get("id")),
            f"[DOC id={d.get('id')} type={d.get('type')} date={d.get('date')} author={d.get('author')}]\n{d.get('content', '')}",
        ))
    for m in obj.get("meeting_transcripts", []):
        out.append((
            "meeting",
            str(m.get("id")),
            f"[MEETING id={m.get('id')} doc_type={m.get('document_type')} date={m.get('date')} participants={m.get('participants')}]\n{m.get('transcript', '')}",
        ))
    for mc in obj.get("meeting_chats", []):
        out.append(("mchat", str(mc.get("id")), f"[MEETING_CHAT id={mc.get('id')}]\n{mc.get('text', '')}"))
    for s in obj.get("slack", []):
        msg = s.get("Message", {}).get("User", {})
        ch = s.get("Channel", {}).get("name", "")
        replies = " | ".join(
            f"{r.get('User', r).get('userId')}: {r.get('User', r).get('text', '')}"
            for r in s.get("ThreadReplies", [])
        )
        out.append((
            "slack",
            str(s.get("id")),
            f"[SLACK ch={ch} user={msg.get('userId')} ts={msg.get('timestamp')}] {msg.get('text', '')} {replies}",
        ))
    for u in obj.get("urls", []):
        out.append(("url", str(u.get("id")), f"[URL link={u.get('link')}] {u.get('description', '')}"))
    return out


def attach_emp_dir(body: str, by_name: dict[str, list[str]], extra_ids: list[str], by_id: dict[str, dict]) -> str:
    mentioned = {name: eids for name, eids in by_name.items() if name in body.lower()}
    for eid in extra_ids:
        if eid in by_id:
            nm = str(by_id[eid].get("name", eid)).lower()
            mentioned.setdefault(nm, [])
            if eid not in mentioned[nm]:
                mentioned[nm].append(eid)
    return body + "\n\n[EMPLOYEE_DIRECTORY]\n" + json.dumps(mentioned, indent=1)


def build_doc_reviewers_case(prod: str, obj: dict, doc_type: str, by_id: dict, by_name: dict) -> tuple[dict, dict]:
    docs = [d for d in obj.get("documents", []) if d.get("type") == doc_type]
    docs.sort(key=lambda d: str(d.get("date", "")))
    target = docs[-1]
    author_id = target.get("author", "")
    author_name = str(by_id.get(author_id, {}).get("name", "")).lower()

    mtgs = [m for m in obj.get("meeting_transcripts", []) if m.get("document_type") == doc_type]
    # Extraer participantes que realmente intervienen en la transcripción con feedback
    reviewer_ids: list[str] = []
    for m in mtgs:
        transcript = m.get("transcript", "")
        # Líneas tipo "Nombre: ..." en la transcripción
        speakers = {
            line.split(":", 1)[0].strip().lower()
            for line in transcript.splitlines()
            if ":" in line and len(line.split(":", 1)[0].split()) <= 3
        }
        for pid in m.get("participants", []):
            pname = str(by_id.get(pid, {}).get("name", "")).lower()
            if pname and pname in speakers and pid != author_id and pid not in reviewer_ids:
                reviewer_ids.append(pid)

    expected = [author_id] + reviewer_ids if author_id else reviewer_ids
    question = (
        f"Find the employee IDs of the author and key reviewers (who gave substantive feedback "
        f"or suggestions) of the latest {doc_type} for the {prod} product."
    )

    all_c = product_chunks(obj)
    std_top = tfidf_top_k(f"{question} {doc_type}", [(cid, txt) for _, cid, txt in all_c], k=25)
    std_ctx = attach_emp_dir("\n\n".join(t for _, t in std_top), by_name, [], by_id)

    # TF-IDF estructurado: filtra por docs de tipo doc_type + meetings de doc_type + slack que cite el doc_type
    struct_pool = [
        (cid, txt)
        for kind, cid, txt in all_c
        if (kind == "doc" and f"type={doc_type}" in txt)
        or (kind == "meeting" and f"doc_type={doc_type}" in txt)
        or (kind == "slack" and doc_type.lower() in txt.lower())
    ]
    struct_top = tfidf_top_k(f"{question} {target.get('id')}", struct_pool, k=12)
    struct_ctx = attach_emp_dir("\n\n".join(t for _, t in struct_top), by_name, [], by_id)

    # Contexto compilado: solo el último documento target + reuniones vinculadas + slack vinculado
    comp_parts = [
        f"[TARGET_DOC id={target.get('id')} date={target.get('date')} author={author_id}]\n{target.get('content', '')[:1200]}"
    ]
    for m in mtgs:
        comp_parts.append(
            f"[LINKED_MEETING id={m.get('id')} participants={m.get('participants')}]\n{m.get('transcript', '')}"
        )
    for kind, _, txt in all_c:
        if kind == "slack" and doc_type.lower().replace(" ", "_") in txt.lower():
            comp_parts.append(txt)
    comp_ctx = attach_emp_dir("\n\n".join(comp_parts), by_name, [author_id], by_id)

    case = {
        "product": prod,
        "task_type": "doc_reviewers",
        "answer_kind": "employee_ids",
        "question": question,
        "std_ctx": std_ctx,
        "struct_ctx": struct_ctx,
        "compiled_ctx": comp_ctx,
    }
    ref = {
        "product": prod,
        "task_type": "doc_reviewers",
        "expected": sorted(set(expected)),
        "evidence": f"doc={target.get('id')} author={author_id}, meetings={[m.get('id') for m in mtgs]}",
    }
    return case, ref


def build_competitor_insights_case(prod: str, obj: dict, by_id: dict, by_name: dict) -> tuple[dict, dict]:
    # Mensajes de Slack donde alguien aporta insights sobre fortalezas/debilidades de un competidor
    # (descartando meros agradecimientos o preguntas cortas sin análisis).
    insight_eids: list[str] = []
    evidence_msgs: list[str] = []
    all_c = product_chunks(obj)

    for s in obj.get("slack", []):
        u = s.get("Message", {}).get("User", {})
        uid = u.get("userId", "")
        txt = u.get("text", "")
        low = txt.lower()
        is_insight = (
            ("i was reading about" in low or "competitor" in low or "weakness" in low or "strength" in low)
            and not low.startswith(("thanks for", "👍 thanks", "sounds like a strong", "absolutely"))
            and "https://sf-internal.slack.com" not in low
            and "market positioning" not in low
            and len(txt) > 90
        )
        if is_insight and uid:
            if uid not in insight_eids:
                insight_eids.append(uid)
            evidence_msgs.append(f"{s.get('id')}({uid}): {txt[:120]}")

    question = (
        f"Find the employee IDs of team members who provided substantive insights on the "
        f"strengths or weaknesses of {prod}'s competitor products (exclude short thank-you replies)."
    )
    std_top = tfidf_top_k(f"{question} competitor strengths weaknesses", [(cid, txt) for _, cid, txt in all_c], k=25)
    std_ctx = attach_emp_dir("\n\n".join(t for _, t in std_top), by_name, [], by_id)

    struct_pool = [
        (cid, txt)
        for kind, cid, txt in all_c
        if kind == "slack" and any(w in txt.lower() for w in ("competitor", "strength", "weakness", "reading about"))
    ]
    struct_top = tfidf_top_k(question, struct_pool, k=15)
    struct_ctx = attach_emp_dir("\n\n".join(t for _, t in struct_top), by_name, [], by_id)

    comp_parts = [
        txt for _, txt in struct_pool
        if "sf-internal.slack.com" not in txt.lower()
    ]
    comp_ctx = "\n\n".join(comp_parts)

    case = {
        "product": prod,
        "task_type": "competitor_insights",
        "answer_kind": "employee_ids",
        "question": question,
        "std_ctx": std_ctx,
        "struct_ctx": struct_ctx,
        "compiled_ctx": comp_ctx,
    }
    ref = {
        "product": prod,
        "task_type": "competitor_insights",
        "expected": sorted(set(insight_eids)),
        "evidence": evidence_msgs,
    }
    return case, ref


def build_competitor_demo_urls_case(prod: str, obj: dict, by_id: dict, by_name: dict) -> tuple[dict, dict]:
    all_c = product_chunks(obj)
    demo_urls: list[str] = []
    evidence_msgs: list[str] = []

    for s in obj.get("slack", []):
        u = s.get("Message", {}).get("User", {})
        txt = u.get("text", "")
        if "demo" in txt.lower():
            for url in re.findall(r"https?://[^\s<>|]+", txt):
                if "sf-internal.slack.com" not in url.lower() and "/demo" in url.lower():
                    clean = url.rstrip(".,)")
                    if clean not in demo_urls:
                        demo_urls.append(clean)
                    evidence_msgs.append(f"{s.get('id')}: {clean}")

    question = (
        f"Find the external demo URLs shared by team members for {prod}'s competitor products "
        f"(exclude internal sf-internal.slack.com product demos)."
    )
    std_top = tfidf_top_k(f"{question} demo competitor http", [(cid, txt) for _, cid, txt in all_c], k=25)
    std_ctx = "\n\n".join(t for _, t in std_top)

    struct_pool = [
        (cid, txt)
        for kind, cid, txt in all_c
        if kind in ("slack", "url") and "demo" in txt.lower()
    ]
    struct_top = tfidf_top_k(question, struct_pool, k=15)
    struct_ctx = "\n\n".join(t for _, t in struct_top)

    comp_parts = [
        txt for kind, _, txt in all_c
        if kind == "slack" and "demo" in txt.lower() and "sf-internal.slack.com" not in txt.lower()
    ]
    comp_ctx = "\n\n".join(comp_parts)

    case = {
        "product": prod,
        "task_type": "competitor_demo_urls",
        "answer_kind": "urls",
        "question": question,
        "std_ctx": std_ctx,
        "struct_ctx": struct_ctx,
        "compiled_ctx": comp_ctx,
    }
    ref = {
        "product": prod,
        "task_type": "competitor_demo_urls",
        "expected": sorted(set(demo_urls)),
        "evidence": evidence_msgs,
    }
    return case, ref


def main() -> None:
    by_id, by_name = load_employees()
    dev_prods = SPLIT["dev_products"]
    doc_mtg_prods = ["ActionGenie", "ExplainabilityForce", "FeedbackForce", "InsightForce", "SupportForce"]
    other_prods = [p for p in dev_prods if p not in doc_mtg_prods]
    insight_prods = other_prods[:5]
    demo_prods = other_prods[5:]
    doc_types = [
        "Market Research Report",
        "Product Vision Document",
        "Product Requirements Document",
        "Technical Specifications Document",
        "System Design Document",
    ]

    cases = []
    refs = {}
    idx = 0

    for prod, dtype in zip(doc_mtg_prods, doc_types):
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_doc_reviewers_case(prod, obj, dtype, by_id, by_name)
        c["query_id"] = f"dev_q{idx:02d}"
        cases.append(c)
        refs[c["query_id"]] = r

    for prod in insight_prods:
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_competitor_insights_case(prod, obj, by_id, by_name)
        c["query_id"] = f"dev_q{idx:02d}"
        cases.append(c)
        refs[c["query_id"]] = r

    for prod in demo_prods:
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_competitor_demo_urls_case(prod, obj, by_id, by_name)
        c["query_id"] = f"dev_q{idx:02d}"
        cases.append(c)
        refs[c["query_id"]] = r

    (EVAL_DIR / "dev_references.json").write_text(
        json.dumps({"references": refs}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (RESULTS_DIR / "dev_dataset.json").write_text(
        json.dumps({"cases": cases}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    std_tok = sum(len(c["std_ctx"]) // 4 for c in cases)
    struct_tok = sum(len(c["struct_ctx"]) // 4 for c in cases)
    comp_tok = sum(len(c["compiled_ctx"]) // 4 for c in cases)
    for c in cases:
        r = refs[c["query_id"]]
        print(
            f"{c['query_id']} {c['product']:<20} {c['task_type']:<21} "
            f"n_exp={len(r['expected']):<2} std~{len(c['std_ctx'])//4:<5} "
            f"struct~{len(c['struct_ctx'])//4:<5} comp~{len(c['compiled_ctx'])//4:<4}"
        )
    print(f"\nTotales estimados (15 consultas dev): std={std_tok:,}, struct={struct_tok:,}, compiled={comp_tok:,}")
    # Estimación Haiku (in $1/M, out $5/M) sobre los 3 modos + Sonnet (in $3/M, out $15/M) sobre compiled_ctx
    est_haiku = (std_tok + struct_tok + comp_tok) / 1e6 + (45 * 200 * 5.0 / 1e6)
    est_sonnet = (comp_tok * 3.0 / 1e6) + (15 * 200 * 15.0 / 1e6)
    print(f"Estimación perfilado dev -> Haiku (3 modos): ${est_haiku:.4f}, Sonnet (compiled): ${est_sonnet:.4f}, suma=${est_haiku+est_sonnet:.4f} (tope $0.80)")


if __name__ == "__main__":
    main()
