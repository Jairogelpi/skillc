"""E1.C1 — Descarga las fuentes de una tarea de SkillsBench en un commit fijo y escribe su manifiesto.

Las trazas de SkillsBench no incluyen el SKILL.md, el oráculo ni el verificador: están en el repositorio
público benchflow-ai/skillsbench (Apache-2.0), en `tasks/<tarea>/`. Este script descarga el árbol de la tarea en
un commit concreto (reproducible) a data/raw/skillsbench_tasks/<sha>/<tarea>/ (no versionado) y escribe
data/manifests/e1_c1_<tarea>.json con la ruta, el tamaño y el SHA-256 de cada fichero (versionado).

Solo descarga texto para leerlo; no ejecuta nada.
Uso: .venv/Scripts/python.exe -I experiments/e1_c1/fetch_task.py energy-market-pricing <sha>
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPO = "benchflow-ai/skillsbench"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "skillc-research"})
    if token := os.environ.get("GH_TOKEN"):  # opcional: evita el límite de 60 peticiones/hora sin autenticar
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def main(task: str, sha: str) -> None:
    tree = json.loads(get(f"{API}/git/trees/{sha}?recursive=1"))
    prefix = f"tasks/{task}/"
    files = [e for e in tree["tree"] if e["type"] == "blob" and e["path"].startswith(prefix)]
    if not files:
        sys.exit(f"la tarea {task} no existe en {sha}")
    dest = ROOT / "data" / "raw" / "skillsbench_tasks" / sha / task
    entries = []
    for e in sorted(files, key=lambda e: e["path"]):
        rel = e["path"][len(prefix):]
        data = get(f"{RAW}/{sha}/{e['path']}")
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        entries.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "repo": REPO, "commit": sha, "task": task, "license": "Apache-2.0",
        "note": "oracle/ y verifier/ son solo para evaluar: el compilador no debe leerlos (igual que los agentes, "
                "que los tienen bloqueados en /solution y /tests).",
        "files": entries,
    }  # fmt: skip
    path = ROOT / "data" / "manifests" / f"e1_c1_{task}.json"
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(entries)} ficheros -> {dest}\nmanifiesto -> {path}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
