"""C2.02.05 — Descarga reproducible de `organize-messy-files` de SkillsBench en un commit fijo.

Guarda los ficheros en `data/raw/skillsbench_tasks/<sha>/organize-messy-files/` (ignorado por git)
y escribe el manifiesto con SHA-256 en `data/manifests/c2_02_organize-messy-files.json`.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/fetch_task.py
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
SHA = "e92b502adf8b304b40fef0ef0471d32ba63be793"
TASK = "organize-messy-files"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}"


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "skillc-research"})
    if token := os.environ.get("GH_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def main() -> None:
    tree = json.loads(get(f"{API}/git/trees/{SHA}?recursive=1"))
    prefix = f"tasks/{TASK}/"
    files = [e for e in tree["tree"] if e["type"] == "blob" and e["path"].startswith(prefix)]
    if not files:
        sys.exit(f"la tarea {TASK} no existe en {SHA}")
    dest = ROOT / "data" / "raw" / "skillsbench_tasks" / SHA / TASK
    entries = []
    for e in sorted(files, key=lambda x: x["path"]):
        rel = e["path"][len(prefix):]
        out = dest / rel
        if not out.exists():
            data = get(f"{RAW}/{SHA}/{e['path']}")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        else:
            data = out.read_bytes()
        entries.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {
        "repo": REPO,
        "commit": SHA,
        "task": TASK,
        "license": "Apache-2.0",
        "note": "Solo para C2.02.05-.06; la evaluación reservada se mantiene estrictamente separada del perfilado.",
        "files": entries,
    }
    path = ROOT / "data" / "manifests" / f"c2_02_{TASK}.json"
    path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(entries)} ficheros -> {dest}\nmanifiesto -> {path}")


if __name__ == "__main__":
    main()
