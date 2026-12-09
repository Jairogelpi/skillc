"""C3.02 — Inspecciona qué tipos de consultas verificables existen de forma uniforme en los 30 productos (0 USD)."""

from __future__ import annotations

import json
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
    # Comprobar si cada producto tiene 5 tipos de documentos (MRR, PVD, PRD, TSD, SDD)
    # y cuántos documentos / reuniones / PRs / URLs tiene cada uno.
    counts = []
    for p in products:
        obj = json.loads(p.read_text(encoding="utf-8"))
        counts.append((
            p.stem,
            len(obj.get("documents", [])),
            len(obj.get("meeting_transcripts", [])),
            len(obj.get("urls", [])),
            len(obj.get("prs", [])),
        ))
    print("Min/Max docs:", min(c[1] for c in counts), max(c[1] for c in counts))
    print("Min/Max meetings:", min(c[2] for c in counts), max(c[2] for c in counts))
    print("Min/Max urls:", min(c[3] for c in counts), max(c[3] for c in counts))
    print("Min/Max prs:", min(c[4] for c in counts), max(c[4] for c in counts))

    # Mostrar canales distintos en CoachForce.json
    cf = json.loads((DATA / "products" / "CoachForce.json").read_text(encoding="utf-8"))
    channels = sorted({m.get("Channel", "") for m in cf["slack"]})
    print("CoachForce channels (first 15):", channels[:15])


if __name__ == "__main__":
    main()
