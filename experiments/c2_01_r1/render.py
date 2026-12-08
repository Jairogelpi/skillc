"""C2.01-R1 — Convierte las 15 trazas ACP nuevas en transcripciones legibles para anotar.

Mismas reglas de formato y truncado que C2.01. No se ejecuta nada de las trazas.
Salida (no versionada): `data/raw/c2_01_r1/transcripts/<trace_id>.md`.

Uso: python -X utf8 -I experiments/c2_01_r1/render.py
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW = ROOT / "data" / "raw"
OUT = RAW / "c2_01_r1" / "transcripts"

_spec = importlib.util.spec_from_file_location("c201_render", ROOT / "experiments" / "c2_01" / "render.py")
base_render = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base_render)


def main() -> None:
    selection = json.loads((HERE / "selection.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for trace in selection["traces"]:
        text = base_render.render(trace)
        (OUT / f"{trace['trace_id']}.md").write_text(text, encoding="utf-8")
        print(f"{trace['trace_id']}: {len(text)} caracteres")


if __name__ == "__main__":
    main()
