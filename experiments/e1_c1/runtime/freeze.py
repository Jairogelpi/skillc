"""E1.C1.06 — Congela el artefacto seleccionado por el compilador (variante C1) para el runtime.

Crea el paquete data/raw/e1_c1/artifact/C1/ (lleva código de terceros: no se versiona):

    program.json   build.json   request.json   selection.json   checks.json (solo el candidato elegido)
    code/original/<fichero>   code/compiled/<fichero>   manifest.json

y escribe el manifiesto versionado experiments/e1_c1/results/artifact/C1/manifest.json con:
- el commit del compilador y su versión, la imagen del compilador y la del runtime;
- la configuración y las entradas de la compilación (SHA-256);
- la selección (incluida la condición `underdetermined`);
- el SHA-256 de cada fichero del paquete.

No modifica nada del artefacto: copia los ficheros que emitió `skillc-compile` y comprueba que sus SHA-256
coinciden con los registrados en program.json y build.json.

Uso (desde la raíz del repositorio, tras compilar con compile.py):
  .venv/Scripts/python.exe -I experiments/e1_c1/runtime/freeze.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
VARIANT = "C1"
COMPILE = ROOT / "data" / "raw" / "e1_c1" / "compile" / VARIANT
BUNDLE = ROOT / "data" / "raw" / "e1_c1" / "artifact" / VARIANT
MANIFEST = EXP / "results" / "artifact" / VARIANT / "manifest.json"
COMPILER_SOURCES = ["Cargo.toml", "Cargo.lock", "src", "frontend/pyfacts.py"]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def tree_hashes(paths: list[str]) -> dict[str, str]:
    out = {}
    for p in paths:
        path = ROOT / p
        files = sorted(path.rglob("*")) if path.is_dir() else [path]
        for f in files:
            if f.is_file() and "__pycache__" not in f.parts:
                out[f.relative_to(ROOT).as_posix()] = sha(f.read_bytes().replace(b"\r\n", b"\n"))
    return out


def main() -> None:
    if git("status", "--porcelain", "--", *COMPILER_SOURCES):
        sys.exit("el código del compilador tiene cambios sin confirmar: congela solo código versionado")
    out = COMPILE / "out"
    selection = json.loads((out / "selection.json").read_text(encoding="utf-8"))
    if selection["decision"] != "selected":
        sys.exit("el compilador se abstuvo: no hay artefacto que congelar")
    unit = selection["unit"]
    program = json.loads((out / "compiled" / "program.json").read_text(encoding="utf-8"))
    build = json.loads((out / "compiled" / "build.json").read_text(encoding="utf-8"))
    checks = [c for c in json.loads((out / "checks.json").read_text(encoding="utf-8")) if c["unit"] == unit]

    if BUNDLE.exists():
        shutil.rmtree(BUNDLE)
    (BUNDLE / "code" / "original").mkdir(parents=True)
    (BUNDLE / "code" / "compiled").mkdir(parents=True)
    for name in ("program.json", "build.json", "request.json"):
        shutil.copy2(out / "compiled" / name, BUNDLE / name)
    shutil.copy2(out / "selection.json", BUNDLE / "selection.json")
    (BUNDLE / "checks.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8")
    expected_original = {a["id"]: a["sha256"] for a in program["artifacts"]}
    expected_compiled = {f["file"]: f["compiled_sha256"] for f in build["files"]}
    for kind, expected in (("original", expected_original), ("compiled", expected_compiled)):
        for file, digest in expected.items():
            data = (out / "code" / unit / kind / file).read_bytes()
            if sha(data) != digest:
                sys.exit(f"{kind}/{file}: SHA-256 distinto del registrado por el compilador")
            (BUNDLE / "code" / kind / file).write_bytes(data)

    cost = json.loads((EXP / "results" / "compile" / VARIANT / "cost_rerun_v1.1.json").read_text(encoding="utf-8"))
    config = (COMPILE / "in" / "config.json").read_bytes()
    inputs = {p.relative_to(COMPILE / "in").as_posix(): sha(p.read_bytes())
              for p in sorted((COMPILE / "in").rglob("*")) if p.is_file() and "programs" not in p.parts}  # fmt: skip
    files = {p.relative_to(BUNDLE).as_posix(): sha(p.read_bytes()) for p in sorted(BUNDLE.rglob("*")) if p.is_file()}
    manifest = {
        "artifact": f"{program['skill_id']} / {VARIANT}",
        "selected_unit": unit,
        "selection": {k: selection[k] for k in ("decision", "underdetermined", "clusters", "reason")},
        "compiler": {
            "version": build.get("compiler_version"),
            "commit": git("log", "-1", "--format=%H", "--", *COMPILER_SOURCES),
            "image_id": cost["compiler_image"],
            "source_sha256": tree_hashes(COMPILER_SOURCES),
        },
        "runtime_image": {"tag": program["environment"]["base_image"], "id": cost["runtime_image"]},
        "compile_config": json.loads(config),
        "compile_config_sha256": sha(config),
        "compile_inputs_sha256": inputs,
        "files": files,
    }
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    (BUNDLE / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(text, encoding="utf-8", newline="\n")
    print(f"artefacto congelado: {unit}\nmanifiesto SHA-256: {sha(text.encode())}")


if __name__ == "__main__":
    main()
