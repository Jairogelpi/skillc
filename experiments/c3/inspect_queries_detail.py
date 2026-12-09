"""C3.02 — Inspección de consultas independientes verificables y tamaño de contexto en los 30 productos (0 USD)."""

from __future__ import annotations

import json
import re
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


def main() -> None:
    products = sorted((DATA / "products").glob("*.json"))
    mrr_grounded = 0
    demo_urls_count = 0
    doc_bytes_total = 0
    meeting_bytes_total = 0
    slack_bytes_total = 0

    for p in products:
        prod_name = p.stem
        obj = json.loads(p.read_text(encoding="utf-8"))
        docs = obj.get("documents", [])
        mrrs = [
            d for d in docs
            if d.get("type") == "Market Research Report"
            and prod_name.lower() in (d.get("id", "").lower() + " " + d.get("content", "")[:400].lower())
        ]
        if mrrs:
            mrr_grounded += 1
        urls = obj.get("urls", [])
        demos = [u for u in urls if "demo" in u.get("link", "").lower() or "demo" in u.get("description", "").lower()]
        if demos:
            demo_urls_count += 1
        doc_bytes_total += len(json.dumps(docs))
        meeting_bytes_total += len(json.dumps(obj.get("meeting_transcripts", [])))
        slack_bytes_total += len(json.dumps(obj.get("slack", [])))

    n = len(products)
    print(f"Productos con MRR grounded: {mrr_grounded}/{n}")
    print(f"Productos con URLs de demo: {demo_urls_count}/{n}")
    print(f"Media por producto -> docs: {doc_bytes_total//n:,} B, meetings: {meeting_bytes_total//n:,} B, slack: {slack_bytes_total//n:,} B")


if __name__ == "__main__":
    main()
