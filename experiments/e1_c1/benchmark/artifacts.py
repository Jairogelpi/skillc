"""E1.C1.08, parte 2 — Artefactos sin LLM: congela C1-S y C1-S0 y compila B3 (una sola traza).

- **C1-S y C1-S0:** congela, como hace `runtime/freeze.py` con C1, lo que ya emitió `skillc-compile` en E1.C1.05
  (v1.1). No recompila nada.
- **B3:** aplica la transformación de C1 (con los SKILL.md, la misma entrada mínima) a **una sola** traza cada vez,
  para las 18 unidades con programa recuperado. Reutiliza las funciones de `compiler/compile.py` (fase `analyze`,
  ejecución del plan con la caché por contenido y fase `select`) con la imagen del compilador congelada. Si el
  compilador selecciona el programa, se congela un paquete; si se abstiene, B3 no tiene artefacto para esa traza.

No modifica el compilador, `compile.py`, `freeze.py` ni el runtime. Comprueba que la imagen del compilador es la del
manifiesto de C1 y que las fuentes no tienen cambios sin publicar.

Salidas:
- paquetes (llevan código de terceros, no se versionan): `data/raw/e1_c1/benchmark/artifacts/<método>/`;
- manifiestos versionados: `experiments/e1_c1/results/benchmark/artifacts/<método>/manifest.json`;
- B3: selección, informe y coste de cada compilación en `experiments/e1_c1/results/benchmark/b3/<unidad>/`.

Uso: python -X utf8 -I experiments/e1_c1/benchmark/artifacts.py [ablations] [b3]
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
RAW = ROOT / "data" / "raw" / "e1_c1"
BUNDLES = RAW / "benchmark" / "artifacts"
MANIFESTS = EXP / "results" / "benchmark" / "artifacts"
B3_OUT = EXP / "results" / "benchmark" / "b3"
COMPILER_SOURCES = ["Cargo.toml", "Cargo.lock", "src", "frontend/pyfacts.py"]

_spec = importlib.util.spec_from_file_location("e1c1_compile", EXP / "compiler" / "compile.py")
compile_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(compile_mod)
sha = compile_mod.sha


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def preflight() -> dict:
    c1 = json.loads((EXP / "results" / "artifact" / "C1" / "manifest.json").read_text(encoding="utf-8"))
    compiler_id = compile_mod.image_id(compile_mod.COMPILER_IMAGE)
    runtime_id = compile_mod.image_id(compile_mod.RUNTIME_IMAGE)
    if compiler_id != c1["compiler"]["image_id"] or runtime_id != c1["runtime_image"]["id"]:
        sys.exit("las imágenes del compilador o del runtime no son las del manifiesto de C1")
    if git("status", "--porcelain", "--", *COMPILER_SOURCES):
        sys.exit("el compilador tiene cambios sin confirmar")
    return {"compiler_image": compiler_id, "runtime_image": runtime_id, "c1_manifest": c1}


def freeze(method: str, out: Path, cost: dict, pre: dict) -> dict | None:
    """Mismo paquete que runtime/freeze.py, para otro método. Devuelve el manifiesto o None si no hay selección."""
    selection = json.loads((out / "selection.json").read_text(encoding="utf-8"))
    if selection["decision"] != "selected":
        return None
    unit = selection["unit"]
    program = json.loads((out / "compiled" / "program.json").read_text(encoding="utf-8"))
    build = json.loads((out / "compiled" / "build.json").read_text(encoding="utf-8"))
    checks = [c for c in json.loads((out / "checks.json").read_text(encoding="utf-8")) if c["unit"] == unit]
    bundle = BUNDLES / method
    if bundle.exists():
        shutil.rmtree(bundle)
    (bundle / "code" / "original").mkdir(parents=True)
    (bundle / "code" / "compiled").mkdir(parents=True)
    for name in ("program.json", "build.json", "request.json"):
        shutil.copy2(out / "compiled" / name, bundle / name)
    shutil.copy2(out / "selection.json", bundle / "selection.json")
    (bundle / "checks.json").write_text(json.dumps(checks, indent=2, ensure_ascii=False), encoding="utf-8")
    expected = {"original": {a["id"]: a["sha256"] for a in program["artifacts"]},
                "compiled": {f["file"]: f["compiled_sha256"] for f in build["files"]}}  # fmt: skip
    for kind, files in expected.items():
        for file, digest in files.items():
            data = (out / "code" / unit / kind / file).read_bytes()
            if sha(data) != digest:
                sys.exit(f"{method}: {kind}/{file} no tiene el SHA-256 registrado por el compilador")
            (bundle / "code" / kind / file).write_bytes(data)
    config = (out.parent / "in" / "config.json").read_bytes()
    inputs = {p.relative_to(out.parent / "in").as_posix(): sha(p.read_bytes())
              for p in sorted((out.parent / "in").rglob("*")) if p.is_file() and "programs" not in p.parts}  # fmt: skip
    files = {p.relative_to(bundle).as_posix(): sha(p.read_bytes()) for p in sorted(bundle.rglob("*")) if p.is_file()}
    manifest = {
        "artifact": f"{program['skill_id']} / {method}",
        "selected_unit": unit,
        "selection": {k: selection[k] for k in ("decision", "underdetermined", "clusters", "reason")},
        "compiler": {"version": build.get("compiler_version"),
                     "commit": git("log", "-1", "--format=%H", "--", *COMPILER_SOURCES),
                     "image_id": pre["compiler_image"]},  # fmt: skip
        "runtime_image": {"tag": program["environment"]["base_image"], "id": pre["runtime_image"]},
        "compile_config": json.loads(config),
        "compile_config_sha256": sha(config),
        "compile_inputs_sha256": inputs,
        "compile_cost": cost,
        "files": files,
    }
    text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    (bundle / "manifest.json").write_text(text, encoding="utf-8", newline="\n")
    dst = MANIFESTS / method / "manifest.json"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8", newline="\n")
    return {"method": method, "unit": unit, "manifest_sha256": sha(text.encode())}


def ablations(pre: dict) -> list[dict]:
    out = []
    for variant in ("C1-S", "C1-S0"):
        cost = json.loads((EXP / "results" / "compile" / variant / "cost_rerun_v1.1.json").read_text(encoding="utf-8"))
        frozen = freeze(variant, RAW / "compile" / variant / "out", cost, pre)
        print(f"{variant}: {frozen}", flush=True)
        out.append(frozen)
    return out


def stage_single(unit: str, base: Path) -> None:
    """Como compile.stage("C1"), pero con un solo candidato: los SKILL.md, la red, task.md y el programa de `unit`."""
    if base.exists():
        shutil.rmtree(base)
    inp = base / "in"
    (inp / "data").mkdir(parents=True)
    task_dir = compile_mod.TASK_DIR
    body = compile_mod.strip_frontmatter((task_dir / "task.md").read_text(encoding="utf-8").replace("\r\n", "\n"))
    (inp / "task.md").write_bytes(body.encode("utf-8"))
    shutil.copy2(task_dir / "environment" / "network.json", inp / "data" / "network.json")
    for skill in sorted((task_dir / "environment" / "skills").glob("*/SKILL.md")):
        dst = inp / "skills" / skill.parent.name / "SKILL.md"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(skill.read_bytes().replace(b"\r\n", b"\n"))
    programs = json.loads((EXP / "results" / "programs.json").read_text(encoding="utf-8"))
    p = next(p for p in programs if p["unit"] == unit and p["final_program"])
    parts = p["final_program"]["parts"]
    for part in parts:
        dst = inp / "programs" / unit / part["file"]
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(compile_mod.canonical(compile_mod.PROGRAMS / unit / part["file"]))
    candidates = [{"unit": unit, "files": [{k: part[k] for k in ("file", "role", "provenance", "sha256")}
                                           for part in parts]}]  # fmt: skip
    (inp / "candidates.json").write_text(json.dumps(candidates, indent=2), encoding="utf-8")
    config = {"variant": f"B3:{unit}", "skill_id": "energy-market-pricing", "seed": compile_mod.SEED,
              "run_timeout_s": compile_mod.RUN_TIMEOUT_S, "workdir": "/root", "base_image": compile_mod.RUNTIME_IMAGE,
              "interpreter_version": compile_mod.python_version(), "packages": compile_mod.packages()}  # fmt: skip
    (inp / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (base / "out").mkdir()


def b3(pre: dict) -> list[dict]:
    programs = json.loads((EXP / "results" / "programs.json").read_text(encoding="utf-8"))
    units = sorted(p["unit"] for p in programs if p["final_program"])
    rows = []
    for unit in units:
        short = unit.split("__", 1)[1]
        base = RAW / "compile" / "B3" / short
        t0 = time.perf_counter()
        stage_single(unit, base)
        row = {"unit": unit, "method": f"B3-{short}"}
        try:
            a_secs, a_msg = compile_mod.compiler_phase("analyze", base)
            t1 = time.perf_counter()
            stats = compile_mod.run_plan(base, pre["runtime_image"])
            t2 = time.perf_counter()
            s_secs, s_msg = compile_mod.compiler_phase("select", base)
        except SystemExit as e:  # compiler_phase termina con sys.exit si una fase falla: se registra
            row |= {"decision": "compile_error", "detail": str(e)[-500:]}
            rows.append(row)
            print(f"{short}: error de compilación", flush=True)
            continue
        cost = {"llm_tokens": 0, "llm_usd": 0.0, "analyze_container_seconds": round(a_secs, 1),
                "plan_wall_seconds": round(t2 - t1, 1), "select_container_seconds": round(s_secs, 1),
                "total_wall_seconds": round(time.perf_counter() - t0, 1), "runs": stats}  # fmt: skip
        out = base / "out"
        dst = B3_OUT / short
        dst.mkdir(parents=True, exist_ok=True)
        for name in ("selection.json", "compile_report.json", "checks.json"):
            shutil.copy2(out / name, dst / name)
        (dst / "cost.json").write_text(json.dumps(cost, indent=2), encoding="utf-8")
        selection = json.loads((out / "selection.json").read_text(encoding="utf-8"))
        frozen = freeze(f"B3-{short}", out, cost, pre)
        row |= {"decision": selection["decision"], "reason": selection.get("reason"), "frozen": frozen,
                "cost": cost, "analyze": a_msg, "select": s_msg}  # fmt: skip
        rows.append(row)
        print(f"{short}: {selection['decision']} ({cost['total_wall_seconds']} s, {stats})", flush=True)
    (B3_OUT / "summary.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return rows


def main() -> None:
    what = sys.argv[1:] or ["ablations", "b3"]
    pre = preflight()
    if "ablations" in what:
        ablations(pre)
    if "b3" in what:
        b3(pre)


if __name__ == "__main__":
    main()
