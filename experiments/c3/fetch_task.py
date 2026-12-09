"""C3.01.1 — Descarga fuentes de una tarea de SkillsBench en un commit fijo y escribe su manifiesto.

Solo descarga ficheros a `data/raw/skillsbench_tasks/<sha>/<tarea>/` (ignorado por git)
y registra rutas, tamaños y SHA-256 en `data/manifests/c3_<tarea>.json` (versionado).
No ejecuta nada ni consume API.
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
DEFAULT_SHA = "e92b502adf8b304b40fef0ef0471d32ba63be793"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "skillc-research"})
    if token := os.environ.get("GH_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def main(task: str, sha: str = DEFAULT_SHA) -> None:
    tree = json.loads(get(f"{API}/git/trees/{sha}?recursive=1"))
    prefix = f"tasks/{task}/"
    files = [e for e in tree["tree"] if e["type"] == "blob" and e["path"].startswith(prefix)]
    if not files:
        sys.exit(f"la tarea {task} no existe en {sha}")
    dest = ROOT / "data" / "raw" / "skillsbench_tasks" / sha / task
    entries = []
    for e in sorted(files, key=lambda item: item["path"]):
        rel = e["path"][len(prefix):]
        data = get(f"{RAW}/{sha}/{e['path']}")
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        entries.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "repo": REPO,
        "commit": sha,
        "task": task,
        "license": "Apache-2.0",
        "purpose": "C3.01.1 — Selección objetiva de tarea para Context Compiler y Reuse Engine.",
        "files": entries,
    }
    path = ROOT / "data" / "manifests" / f"c3_{task}.json"
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(entries)} ficheros -> {dest}\nmanifiesto -> {path}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Uso: fetch_task.py <task> [sha]")
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else DEFAULT_SHA)
