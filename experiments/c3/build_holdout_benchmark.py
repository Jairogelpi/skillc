"""C3.04 (Pre-holdout, 0 USD) — Congela las 15 consultas reservadas (3 oficiales + 12 nuevas) y la submuestra de B1."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_dev_benchmark import (
    DATA,
    EVAL_DIR,
    RESULTS_DIR,
    SPLIT,
    attach_emp_dir,
    build_competitor_demo_urls_case,
    build_competitor_insights_case,
    build_doc_reviewers_case,
    load_employees,
    product_chunks,
    tfidf_top_k,
)

TASK_DIR = DATA.parent.parent


def build_official_case(qid: str, prod: str, task_type: str, answer_kind: str, question: str, doc_type: str | None, by_id: dict, by_name: dict) -> dict:
    obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
    all_c = product_chunks(obj)
    std_top = tfidf_top_k(question, [(cid, txt) for _, cid, txt in all_c], k=25)
    std_body = "\n\n".join(t for _, t in std_top)
    std_ctx = attach_emp_dir(std_body, by_name, [], by_id) if answer_kind == "employee_ids" else std_body

    if task_type == "doc_reviewers" and doc_type:
        struct_pool = [
            (cid, txt) for kind, cid, txt in all_c
            if (kind == "doc" and f"type={doc_type}" in txt)
            or (kind == "meeting" and f"doc_type={doc_type}" in txt)
            or (kind == "slack" and doc_type.lower() in txt.lower())
        ]
        struct_top = tfidf_top_k(question, struct_pool, k=12)
        struct_ctx = attach_emp_dir("\n\n".join(t for _, t in struct_top), by_name, [], by_id)

        docs = sorted([d for d in obj.get("documents", []) if d.get("type") == doc_type], key=lambda d: str(d.get("date", "")))
        target = docs[-1]
        author_id = target.get("author", "")
        mtgs = [m for m in obj.get("meeting_transcripts", []) if m.get("document_type") == doc_type]
        comp_parts = [f"[TARGET_DOC id={target.get('id')} date={target.get('date')} author={author_id}]\n{target.get('content', '')[:1200]}"]
        for m in mtgs:
            comp_parts.append(f"[LINKED_MEETING id={m.get('id')} participants={m.get('participants')}]\n{m.get('transcript', '')}")
        for kind, _, txt in all_c:
            if kind == "slack" and doc_type.lower().replace(" ", "_") in txt.lower():
                comp_parts.append(txt)
        comp_ctx = attach_emp_dir("\n\n".join(comp_parts), by_name, [author_id], by_id)
    elif task_type == "competitor_insights":
        struct_pool = [
            (cid, txt) for kind, cid, txt in all_c
            if kind == "slack" and any(w in txt.lower() for w in ("competitor", "strength", "weakness", "reading about"))
        ]
        struct_top = tfidf_top_k(question, struct_pool, k=15)
        struct_ctx = attach_emp_dir("\n\n".join(t for _, t in struct_top), by_name, [], by_id)
        comp_ctx = "\n\n".join(txt for _, txt in struct_pool if "sf-internal.slack.com" not in txt.lower())
    else:
        struct_pool = [(cid, txt) for kind, cid, txt in all_c if kind in ("slack", "url") and "demo" in txt.lower()]
        struct_top = tfidf_top_k(question, struct_pool, k=15)
        struct_ctx = "\n\n".join(t for _, t in struct_top)
        comp_ctx = "\n\n".join(
            txt for kind, _, txt in all_c
            if kind == "slack" and "demo" in txt.lower() and "sf-internal.slack.com" not in txt.lower()
        )

    return {
        "query_id": qid,
        "source": "skillsbench_official",
        "product": prod,
        "task_type": task_type,
        "answer_kind": answer_kind,
        "question": question,
        "std_ctx": std_ctx,
        "struct_ctx": struct_ctx,
        "compiled_ctx": comp_ctx,
    }


def main() -> None:
    by_id, by_name = load_employees()
    holdout_prods = SPLIT["holdout_products"]
    other_prods = [p for p in holdout_prods if p not in ("CoachForce", "PersonalizeForce")]

    # 3 preguntas oficiales de SkillsBench
    official_cases = [
        build_official_case(
            "holdout_sb_q1", "CoachForce", "doc_reviewers", "employee_ids",
            "Find employee IDs of the authors and key reviewers of the Market Research Report for the CoachForce product?",
            "Market Research Report", by_id, by_name,
        ),
        build_official_case(
            "holdout_sb_q2", "PersonalizeForce", "competitor_insights", "employee_ids",
            "Find employee IDs of team members who provided insights on the strengths and weaknesses of PersonalizeForce's competitor products?",
            None, by_id, by_name,
        ),
        build_official_case(
            "holdout_sb_q3", "PersonalizeForce", "competitor_demo_urls", "urls",
            "Find the demo URLs shared by team members for PersonalizeForce's competitor products?",
            None, by_id, by_name,
        ),
    ]
    official_refs = {
        "holdout_sb_q1": {
            "source": "skillsbench_official",
            "product": "CoachForce",
            "task_type": "doc_reviewers",
            "expected": sorted([
                "eid_4f30e22e", "eid_f98d7490", "eid_2d72674d", "eid_99835861",
                "eid_8df92d08", "eid_ee9ca887", "eid_85a4de81", "eid_965867b8",
                "eid_59bbe6f6", "eid_50da4819", "eid_890654c4",
            ]),
        },
        "holdout_sb_q2": {
            "source": "skillsbench_official",
            "product": "PersonalizeForce",
            "task_type": "competitor_insights",
            "expected": sorted(["eid_5318af37", "eid_c9c3d8d5", "eid_d2f0f99a", "eid_a253c65a", "eid_fce6544f"]),
        },
        "holdout_sb_q3": {
            "source": "skillsbench_official",
            "product": "PersonalizeForce",
            "task_type": "competitor_demo_urls",
            "expected": sorted(["https://personaai.com/demo", "https://smartsuggest.com/demo", "https://tailorai.com/demo"]),
        },
    }

    # Identificar cuáles de los otros 13 productos de holdout tienen reuniones de documento
    doc_mtg_prods = []
    non_doc_prods = []
    for p in other_prods:
        obj = json.loads((DATA / "products" / f"{p}.json").read_text(encoding="utf-8"))
        has_doc_mtg = any(m.get("document_type") not in ("product-planning", "", None) for m in obj.get("meeting_transcripts", []))
        if has_doc_mtg:
            doc_mtg_prods.append(p)
        else:
            non_doc_prods.append(p)

    # Tomamos 4 doc_reviewers, 4 competitor_insights, 4 competitor_demo_urls = 12 nuevas (+ 3 oficiales = 15)
    sel_doc = doc_mtg_prods[:4]
    rem = [p for p in other_prods if p not in sel_doc]
    sel_ins = rem[:4]
    sel_demo = rem[4:8]
    doc_types = [
        "Market Research Report",
        "Product Vision Document",
        "Product Requirements Document",
        "Technical Specifications Document",
    ]

    cases = list(official_cases)
    refs = dict(official_refs)
    idx = 0

    for prod, dtype in zip(sel_doc, doc_types):
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_doc_reviewers_case(prod, obj, dtype, by_id, by_name)
        c["query_id"] = f"holdout_n{idx:02d}"
        c["source"] = "c3_extended"
        r["source"] = "c3_extended"
        cases.append(c)
        refs[c["query_id"]] = r

    for prod in sel_ins:
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_competitor_insights_case(prod, obj, by_id, by_name)
        c["query_id"] = f"holdout_n{idx:02d}"
        c["source"] = "c3_extended"
        r["source"] = "c3_extended"
        cases.append(c)
        refs[c["query_id"]] = r

    for prod in sel_demo:
        idx += 1
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        c, r = build_competitor_demo_urls_case(prod, obj, by_id, by_name)
        c["query_id"] = f"holdout_n{idx:02d}"
        c["source"] = "c3_extended"
        r["source"] = "c3_extended"
        cases.append(c)
        refs[c["query_id"]] = r

    b1_subsample = ["holdout_sb_q1", "holdout_sb_q2", "holdout_sb_q3", "holdout_n01", "holdout_n05", "holdout_n09"]

    (EVAL_DIR / "holdout_references.json").write_text(
        json.dumps({"b1_subsample_ids": b1_subsample, "references": refs}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (RESULTS_DIR / "holdout_dataset.json").write_text(
        json.dumps({"b1_subsample_ids": b1_subsample, "cases": cases}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    print(f"Holdout congelado: {len(cases)} consultas (3 oficiales + {len(cases)-3} nuevas), B1 subsample={b1_subsample}")
    for c in cases:
        print(f"  {c['query_id']:<14} {c['source']:<20} {c['product']:<20} {c['task_type']:<21} std~{len(c['std_ctx'])//4:<5} struct~{len(c['struct_ctx'])//4:<5} comp~{len(c['compiled_ctx'])//4:<4}")


if __name__ == "__main__":
    main()
