"""C2.01 — Convierte las trazas ACP seleccionadas en transcripciones legibles para anotar.

Cada evento recibe un identificador `E001`, `E002`… El bloque INPUT de cada llamada a herramienta (el comando,
el fichero editado o el título) lleva líneas numeradas `L1`, `L2`… para poder anclar unidades a líneas. Las
salidas de las herramientas se truncan (cabeza y cola) y no se anclan por líneas.

Ajustes de legibilidad, iguales para todas las trazas:
- el prompt de sistema de OpenHands se omite (es del harness, no de la tarea);
- el comando de OpenHands se reconstruye desde el eco del terminal con la función de E1.04.02.01;
- las salidas de más de HEAD + TAIL caracteres se recortan, indicando su longitud.

No se ejecuta nada de las trazas. Salida (no versionada): `data/raw/c2_01/transcripts/<trace_id>.md`.

Uso: python -X utf8 -I experiments/c2_01/render.py
"""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
RAW = ROOT / "data" / "raw"
OUT = RAW / "c2_01" / "transcripts"
HEAD, TAIL = 1500, 500
MSG_MAX = 6000
INPUT_MAX = 20000

_spec = importlib.util.spec_from_file_location("corpus", ROOT / "experiments" / "e1_04_02" / "characterize_corpus.py")
corpus = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(corpus)


def text_of(content: list) -> str:
    parts = []
    for c in content or []:
        if isinstance(c, dict):
            inner = c.get("content")
            if isinstance(inner, dict):
                parts.append(inner.get("text") or "")
            elif isinstance(inner, str):
                parts.append(inner)
            elif c.get("text"):
                parts.append(c["text"])
    return corpus.ANSI.sub("", "\n".join(parts)).replace("\r", "")


def clip(text: str, head: int = HEAD, tail: int = TAIL) -> str:
    if len(text) <= head + tail:
        return text
    return f"{text[:head]}\n[... recortado: {len(text)} caracteres en total ...]\n{text[-tail:]}"


def numbered(text: str) -> str:
    if len(text) > INPUT_MAX:
        text = clip(text, INPUT_MAX - 2000, 2000)
    return "\n".join(f"L{i:<3}| {line}" for i, line in enumerate(text.split("\n"), 1))


def render(trace: dict) -> str:
    path = RAW / "skillsbench" / trace["trial"] / "trajectory" / "acp_trajectory.jsonl"
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    out = [f"# Traza {trace['trace_id']}", "",
           f"- tarea: {trace['task']}", f"- harness: {trace['harness']} ({trace['config'].split('__')[1]})",
           f"- recompensa del verificador de SkillsBench: {trace['reward']}", f"- eventos: {len(events)}", ""]
    for i, ev in enumerate(events, 1):
        eid = f"E{i:03d}"
        typ = ev.get("type")
        if typ in ("user_message", "agent_message", "agent_thought"):
            text = ev.get("text") or ""
            if typ == "agent_thought" and text.startswith("System Prompt:"):
                text = f"[prompt de sistema del harness omitido: {len(text)} caracteres]"
            elif typ != "user_message":
                text = clip(text, MSG_MAX - 1000, 1000)
            out += [f"## {eid} {typ}", "", text, ""]
            continue
        kind, status, title = ev.get("kind"), ev.get("status"), ev.get("title") or ""
        content = ev.get("content") or []
        body = text_of(content)
        input_text, output_text = title, body
        if kind == "execute" and trace["harness"] == "openhands":
            desc, _, flat = title.partition(": $ ")
            if flat:
                cmd = corpus.reconstruct_from_echo(flat, content) or flat
                input_text = f"# {desc}\n{cmd}"
        elif kind == "edit" and body:
            input_text, output_text = f"{title}\n{body}", ""
        out += [f"## {eid} tool_call {kind} [{status}]", "", "INPUT:", "```text", numbered(input_text), "```"]
        if output_text.strip():
            out += ["OUTPUT:", "```text", clip(output_text), "```"]
        else:
            out += ["OUTPUT: (no registrada)"]
        out.append("")
    return "\n".join(out)


def main() -> None:
    selection = json.loads((HERE / "selection.json").read_text(encoding="utf-8"))
    OUT.mkdir(parents=True, exist_ok=True)
    for trace in selection["traces"]:
        text = render(trace)
        (OUT / f"{trace['trace_id']}.md").write_text(text, encoding="utf-8")
        print(f"{trace['trace_id']}: {len(text)} caracteres")


if __name__ == "__main__":
    main()
