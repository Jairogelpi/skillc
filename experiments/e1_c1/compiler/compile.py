"""E1.C1.05 — Ejecuta el compilador experimental (variantes C1, C1-S y C1-S0) sobre los datos VISIBLES.

Fases (criterios prerregistrados en docs/research/E1.C1.05-preregistration.md):

1. Prepara la entrada de cada variante (data/raw/e1_c1/compile/<variante>/in), que contiene SOLO:
   `task.md` sin la cabecera (lleva metadatos personales), los SKILL.md (C1), `data/network.json` (el fichero que
   ve el agente en el entorno de la tarea), los programas recuperados (bytes canónicos, LF), `candidates.json` y
   `config.json`. Ni el oráculo, ni los verificadores, ni los casos (desarrollo o reservados) están en la entrada.
2. `skillc-compile analyze` en la imagen del compilador: `--network none`, raíz de solo lectura, entrada `:ro`.
3. Ejecuta el plan (`plan.json`) en el runtime de la tarea con el mismo aislamiento que E1.C1.04 (1 CPU, 4 GB,
   sin red, solo el directorio de trabajo escribible), 3 ejecuciones a la vez, respetando dependencias. Caché por
   contenido (código, entrada, parámetros, imagen): las variantes comparten ejecuciones idénticas.
4. `skillc-compile select`: comprobaciones, selección o abstención, emisión.
5. Coste: 0 tokens y 0 USD de LLM (el compilador no usa ningún modelo); tiempos de pared de cada fase y segundos
   de cómputo de las ejecuciones (1 CPU cada una; las de la caché no se repiten ni se vuelven a contar).

Uso (desde la raíz del repositorio, con Docker y la imagen del runtime construida):
  .venv/Scripts/python.exe -I experiments/e1_c1/compiler/compile.py [C1 C1-S C1-S0] [--cost-file cost.json]
Salidas versionadas: experiments/e1_c1/results/compile/<variante>/ (sin código de terceros).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
RAW = ROOT / "data" / "raw" / "e1_c1"
PROGRAMS = RAW / "programs"
WORK = RAW / "compile"
CACHE = WORK / "cache"
TASK_DIR = next((ROOT / "data" / "raw" / "skillsbench_tasks").glob("*/energy-market-pricing"))
RUNTIME_IMAGE = "skillc-e1c1-runtime:1"
COMPILER_IMAGE = "skillc-e1c1-compiler:1"
WORKERS = 3
SEED = 20261208
RUN_TIMEOUT_S = 3600  # por paso, como en E1.C1.04
VARIANTS = {
    # variante: (con SKILL.md, candidatos admitidos)
    "C1": (True, "all"),
    "C1-S": (False, "all"),
    "C1-S0": (False, "no_skills"),
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(path: Path) -> bytes:
    """Bytes del código recuperado (ver reproduce.py: `\\r\\n -> \\n` invierte el `write_text` de Windows)."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def strip_frontmatter(text: str) -> str:
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end >= 0:
            return text[end + 5 :]
    return text


def docker_run(args: list[str], name: str, timeout: int, env: dict | None = None) -> tuple[int, str, str, float]:
    t0 = time.perf_counter()
    try:
        r = subprocess.run(["docker", "run", "--rm", "--name", name, *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, env=env)  # fmt: skip
        return r.returncode, r.stdout, r.stderr, time.perf_counter() - t0
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "kill", name], capture_output=True)
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return 124, out, f"timeout tras {timeout} s", time.perf_counter() - t0


def image_id(tag: str) -> str:
    r = subprocess.run(["docker", "image", "inspect", "-f", "{{.Id}}", tag], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"falta la imagen {tag}")
    return r.stdout.strip()


def build_compiler_image() -> tuple[str, float]:
    t0 = time.perf_counter()
    ctx = WORK / "build-context"
    if ctx.exists():
        shutil.rmtree(ctx)
    ctx.mkdir(parents=True)
    for f in ("Cargo.toml", "Cargo.lock"):
        shutil.copy2(ROOT / f, ctx / f)
    shutil.copytree(ROOT / "src", ctx / "src")
    shutil.copytree(ROOT / "frontend", ctx / "frontend", ignore=shutil.ignore_patterns("__pycache__"))
    r = subprocess.run(["docker", "build", "-t", COMPILER_IMAGE, "-f", str(EXP / "compiler" / "Dockerfile"), str(ctx)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")  # fmt: skip
    if r.returncode:
        sys.exit("no se pudo construir la imagen del compilador:\n" + r.stdout[-3000:] + r.stderr[-3000:])
    return image_id(COMPILER_IMAGE), time.perf_counter() - t0


def packages() -> list[dict]:
    out = []
    for line in (EXP / "runtime" / "requirements.lock").read_text(encoding="utf-8").splitlines():
        if "==" in line and not line.startswith("#"):
            name, version = line.strip().split("==", 1)
            out.append({"name": name, "version": version})
    return out


def python_version() -> str:
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", RUNTIME_IMAGE, "python3", "-c",
                        "import platform; print(platform.python_version())"], capture_output=True, text=True)  # fmt: skip
    return r.stdout.strip()


def stage(variant: str) -> Path:
    with_skills, admitted = VARIANTS[variant]
    base = WORK / variant
    if base.exists():
        shutil.rmtree(base)
    inp = base / "in"
    (inp / "data").mkdir(parents=True)
    body = strip_frontmatter((TASK_DIR / "task.md").read_text(encoding="utf-8").replace("\r\n", "\n"))
    (inp / "task.md").write_bytes(body.encode("utf-8"))
    shutil.copy2(TASK_DIR / "environment" / "network.json", inp / "data" / "network.json")
    if with_skills:
        for skill in sorted((TASK_DIR / "environment" / "skills").glob("*/SKILL.md")):
            dst = inp / "skills" / skill.parent.name / "SKILL.md"
            dst.parent.mkdir(parents=True)
            dst.write_bytes(skill.read_bytes().replace(b"\r\n", b"\n"))
    programs = json.loads((EXP / "results" / "programs.json").read_text(encoding="utf-8"))
    candidates = []
    # Solo las unidades con programa recuperado (18 de 23), como en reproduce.py.
    for p in sorted((p for p in programs if p["final_program"]), key=lambda p: p["unit"]):
        if admitted == "no_skills" and p["skills"]:
            continue
        parts = p["final_program"]["parts"]
        for part in parts:
            dst = inp / "programs" / p["unit"] / part["file"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(canonical(PROGRAMS / p["unit"] / part["file"]))
        candidates.append({"unit": p["unit"], "files": [{k: part[k] for k in ("file", "role", "provenance", "sha256")}
                                                         for part in parts]})  # fmt: skip
    (inp / "candidates.json").write_text(json.dumps(candidates, indent=2), encoding="utf-8")
    config = {"variant": variant, "skill_id": "energy-market-pricing", "seed": SEED, "run_timeout_s": RUN_TIMEOUT_S,
              "workdir": "/root", "base_image": RUNTIME_IMAGE, "interpreter_version": python_version(),
              "packages": packages()}  # fmt: skip
    (inp / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    (base / "out").mkdir()
    return base


def compiler_phase(phase: str, base: Path) -> tuple[float, str]:
    code, out, err, secs = docker_run(["--network", "none", "--read-only", "--tmpfs", "/tmp",
                                       "-v", f"{base / 'in'}:/in:ro", "-v", f"{base / 'out'}:/out",
                                       COMPILER_IMAGE, "skillc-compile", phase, "/in", "/out"],
                                      f"skillc-compile-{phase}-{base.name}", 3600)  # fmt: skip
    (base / f"{phase}.log").write_text(out + err, encoding="utf-8")
    if code:
        sys.exit(f"{phase} falló ({code}):\n{err[-3000:]}")
    return secs, err.strip()


def snapshot(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): sha(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}


def run_key(spec: dict, base: Path, plan: dict, runtime_id: str) -> str:
    code_dir = base / "out" / "code" / spec["unit"] / spec["code"]
    code = {p.name: sha(p.read_bytes()) for p in sorted(code_dir.iterdir())}
    inp = sha((base / "out" / "inputs" / f"{spec['input']}.json").read_bytes())
    blob = json.dumps({"code": code, "input": inp, "params": spec["params"], "image": runtime_id,
                       "data_file": plan["data_file"], "timeout": plan["run_timeout_s"]}, sort_keys=True)  # fmt: skip
    return sha(blob.encode())[:24]


def execute(spec: dict, base: Path, plan: dict, steps: list[dict], outputs: list[str], runtime_id: str) -> dict:
    """Ejecuta una variante (o la toma de la caché) y devuelve (resultado, ¿de la caché?)."""
    key = run_key(spec, base, plan, runtime_id)
    cdir = CACHE / key
    if (cdir / "result.json").is_file():
        return json.loads((cdir / "result.json").read_text(encoding="utf-8")) | {"cached": True}
    if cdir.exists():
        shutil.rmtree(cdir)
    work = cdir / "work"
    work.mkdir(parents=True)
    code_dir = base / "out" / "code" / spec["unit"] / spec["code"]
    for p in code_dir.iterdir():
        shutil.copy2(p, work / p.name)
    shutil.copy2(base / "out" / "inputs" / f"{spec['input']}.json", work / plan["data_file"])
    initial = snapshot(work)
    env = os.environ | {"SKILLC_PARAMS": json.dumps(spec["params"])}
    step_results, status, exit_code, total = [], "ok", 0, 0.0
    for i, step in enumerate(steps):
        before = snapshot(work)
        code, out, err, secs = docker_run(["--network", "none", "--read-only", "--tmpfs", "/tmp", "--cpus", "1",
                                           "--memory", "4g", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "SKILLC_PARAMS",
                                           "-v", f"{work}:/root", "-w", "/root", RUNTIME_IMAGE, "python3",
                                           step["file"]], f"skillc-c-{key[:12]}-{i}", plan["run_timeout_s"], env)  # fmt: skip
        (cdir / f"step{i}.stdout.txt").write_text(out, encoding="utf-8")
        (cdir / f"step{i}.stderr.txt").write_text(err, encoding="utf-8")
        after = snapshot(work)
        step_results.append({"file": step["file"], "exit_code": code, "seconds": round(secs, 2),
                             "written": sorted(k for k in after if before.get(k) != after[k])})  # fmt: skip
        total += secs
        exit_code = code
        if code:
            status = "timeout" if code == 124 else "failed"
            tail = " | ".join(line[:200] for line in err.strip().splitlines()[-3:])
            break
    final = snapshot(work)
    result = {"status": status, "exit_code": exit_code, "seconds": round(total, 2), "steps": step_results,
              "written": sorted(k for k in final if initial.get(k) != final[k]),
              "deleted": sorted(k for k in initial if k not in final),
              "report_sha256": final.get(outputs[0]) if outputs else None,
              "detail": tail if status != "ok" else None}  # fmt: skip
    (cdir / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return result | {"cached": False}


def run_plan(base: Path, runtime_id: str) -> dict:
    out = base / "out"
    plan = json.loads((out / "plan.json").read_text(encoding="utf-8"))
    analysis = json.loads((out / "analysis.json").read_text(encoding="utf-8"))
    outputs = analysis["outputs"]
    candidates = {c["unit"]: c for c in json.loads((base / "in" / "candidates.json").read_text(encoding="utf-8"))}
    order = {"produces": 0, "entry": 1, "postprocess": 2}

    def steps_of(unit: str) -> list[dict]:
        files = [f for f in candidates[unit]["files"] if f["role"].split()[0] in order]
        return sorted(files, key=lambda f: order[f["role"].split()[0]])

    runs_dir = out / "runs"
    runs_dir.mkdir(exist_ok=True)
    specs = {s["id"]: s for s in plan["runs"]}
    done: dict[str, dict] = {}
    stats = {"executed": 0, "cached": 0, "skipped": 0, "compute_seconds": 0.0}

    def record(rid: str, result: dict) -> None:
        cached = result.pop("cached", False)
        if result["status"] == "skipped":
            stats["skipped"] += 1
        elif cached:
            stats["cached"] += 1
        else:
            stats["executed"] += 1
            stats["compute_seconds"] += result["seconds"]
        done[rid] = result
        (runs_dir / f"{rid}.json").write_text(json.dumps({"id": rid, **result}, indent=1), encoding="utf-8")
        key_dir = CACHE / run_key(specs[rid], base, plan, runtime_id) / "work"
        for o in outputs:
            src = key_dir / o
            if result["status"] != "skipped" and src.is_file():
                (runs_dir / rid).mkdir(exist_ok=True)
                shutil.copy2(src, runs_dir / rid / o)

    pending = dict(specs)
    running: dict[Future, str] = {}
    with ThreadPoolExecutor(WORKERS) as pool:
        while pending or running:
            for rid, spec in list(pending.items()):
                deps = spec["depends_on"]
                if any(d in done and done[d]["status"] != "ok" for d in deps):
                    record(rid, {"status": "skipped", "exit_code": None, "seconds": 0.0, "steps": [], "written": [],
                                 "deleted": [], "report_sha256": None, "detail": "dependencia fallida"})  # fmt: skip
                    del pending[rid]
                elif all(d in done for d in deps):
                    running[pool.submit(execute, spec, base, plan, steps_of(spec["unit"]), outputs, runtime_id)] = rid
                    del pending[rid]
            if not running:
                continue
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for f in finished:
                rid = running.pop(f)
                record(rid, f.result())
                r = done[rid]
                print(f"  {rid}: {r['status']} ({r['seconds']} s)", flush=True)
    return stats


def export(variant: str, base: Path, cost: dict, cost_file: str) -> None:
    """Copia a experiments/ lo versionable: IR, decisiones, comprobaciones, selección y coste (sin código). Solo
    sobrescribe los ficheros que produce: los registros de coste de otras ejecuciones se conservan."""
    out = base / "out"
    dst = EXP / "results" / "compile" / variant
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("analysis.json", "plan.json", "checks.json", "selection.json", "compile_report.json"):
        shutil.copy2(out / name, dst / name)
    if (out / "compiled").is_dir():
        for name in ("program.json", "build.json", "request.json"):
            shutil.copy2(out / "compiled" / name, dst / name)
    (dst / cost_file).write_text(json.dumps(cost, indent=2), encoding="utf-8")


def main() -> None:
    # --cost-file NOMBRE: dónde se escribe el coste (por defecto cost.json). Una recompilación que sale de la caché
    # usa otro nombre para no borrar la medida original.
    args = sys.argv[1:]
    cost_file = "cost.json"
    if "--cost-file" in args:
        i = args.index("--cost-file")
        cost_file = args[i + 1]
        del args[i : i + 2]
    variants = args or list(VARIANTS)
    runtime_id = image_id(RUNTIME_IMAGE)
    compiler_id, build_secs = build_compiler_image()
    print(f"imagen del compilador {compiler_id[:19]} ({build_secs:.0f} s)", flush=True)
    for variant in variants:
        t0 = time.perf_counter()
        base = stage(variant)
        a_secs, a_msg = compiler_phase("analyze", base)
        print(f"[{variant}] {a_msg}", flush=True)
        t1 = time.perf_counter()
        stats = run_plan(base, runtime_id)
        t2 = time.perf_counter()
        s_secs, s_msg = compiler_phase("select", base)
        print(f"[{variant}] {s_msg}", flush=True)
        cost = {"variant": variant, "llm_tokens": 0, "llm_usd": 0.0, "compiler_image": compiler_id,
                "runtime_image": runtime_id, "image_build_seconds": round(build_secs, 1),
                "analyze_container_seconds": round(a_secs, 1), "plan_wall_seconds": round(t2 - t1, 1),
                "select_container_seconds": round(s_secs, 1), "total_wall_seconds": round(time.perf_counter() - t0, 1),
                "runs": stats, "workers": WORKERS,
                "note": "compute_seconds: suma de los tiempos de pared de las ejecuciones nuevas (1 CPU cada una); "
                        "las tomadas de la caché no se cuentan otra vez"}  # fmt: skip
        export(variant, base, cost, cost_file)


if __name__ == "__main__":
    main()
