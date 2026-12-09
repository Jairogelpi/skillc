"""C3.02 — Estadísticas de tipos de documentos, URLs y tamaño de contexto por producto (0 USD)."""

from __future__ import annotations

import json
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


def main() -> None:
    doc_types = Counter()
    products = sorted((DATA / "products").glob("*.json"))
    sizes = []
    for p in products:
        sizes.append(p.stat().st_size)
        obj = json.loads(p.read_text(encoding="utf-8"))
        for d in obj.get("documents", []):
            doc_types[d.get("type", "UNKNOWN")] += 1

    print(f"Products: {len(products)}, min={min(sizes):,} B, max={max(sizes):,} B, avg={sum(sizes)//len(sizes):,} B")
    print("Document types across 30 products:", dict(doc_types))

    # Mostrar ejemplo de 1 documento, 1 meeting_transcript y 1 url de CoachForce.json
    cf = json.loads((DATA / "products" / "CoachForce.json").read_text(encoding="utf-8"))
    print("\nCoachForce doc[0] keys & meta:", {k: v for k, v in cf["documents"][0].items() if k != "content"})
    print("CoachForce doc[0] content[:300]:", cf["documents"][0]["content"][:300].replace("\n", " "))
    print("CoachForce meeting[0] meta:", {k: v for k, v in cf["meeting_transcripts"][0].items() if k != "transcript"})
    print("CoachForce urls[0]:", cf["urls"][0])


if __name__ == "__main__":
    main()
