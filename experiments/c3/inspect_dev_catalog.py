"""C3.03 — Cataloga evidencias verificables en los 15 productos de `dev` (sin leer `holdout`, 0 USD)."""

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
SPLIT = json.loads((ROOT / "experiments" / "c3" / "evaluation" / "split.json").read_text(encoding="utf-8"))


def main() -> None:
    for prod in SPLIT["dev_products"]:
        obj = json.loads((DATA / "products" / f"{prod}.json").read_text(encoding="utf-8"))
        # Reuniones que son de tipo documento (no solo product-planning)
        doc_meetings = [
            (m.get("id"), m.get("document_type"), len(m.get("participants", [])))
            for m in obj.get("meeting_transcripts", [])
            if m.get("document_type") not in ("product-planning", "", None)
        ]
        # Slack con ThreadReplies no vacíos
        threads = sum(1 for s in obj.get("slack", []) if s.get("ThreadReplies"))
        # PRs con reviews
        pr_reviews = sum(1 for pr in obj.get("prs", []) if pr.get("reviews"))
        # URLs de demo externas o internas
        demos = [u.get("link") for u in obj.get("urls", []) if "demo" in u.get("link", "").lower()]
        # Mensajes de slack que mencionan competitor
        comp_slack = sum(
            1 for s in obj.get("slack", [])
            if "competitor" in json.dumps(s).lower() or "strength" in json.dumps(s).lower()
        )
        print(
            f"{prod:<20} doc_mtgs={len(doc_meetings)} threads={threads} pr_rev={pr_reviews} demos={len(demos)} comp_slack={comp_slack} | {doc_meetings[:2]}"
        )


if __name__ == "__main__":
    main()
