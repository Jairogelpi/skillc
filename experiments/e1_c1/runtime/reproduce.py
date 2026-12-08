"""E1.C1.04 — Reproducción aislada de los programas recuperados (condición 3 del investigador).

Para cada paquete final de `results/programs.json`:

1. Comprueba que cada fichero de `data/raw/e1_c1/programs/<unidad>/` tiene el SHA-256 registrado (integridad y
   procedencia).
2. Prepara un directorio de trabajo nuevo con los ficheros del programa y la red de D01 (la entrada original).
3. Ejecuta los pasos en el runtime aislado (`skillc-e1c1-runtime:1`), en este orden: productores (`produces X`),
   entrada, postproceso. Los módulos no se ejecutan; se importan. Cada paso usa `--network none --read-only`,
   `/tmp` en memoria, 1 CPU y 4 GB, y solo el directorio de trabajo (montado en /root, como en la tarea) es
   escribible. Si un paso falla, los siguientes no se ejecutan.
4. Registra las escrituras comparando el directorio de trabajo antes y después (ficheros nuevos, modificados o
   borrados).
5. Juzga el resultado en la imagen de evaluación (que el runtime nunca monta): verificador original (pytest,
   `test_outputs.py`) y verificador ampliado (`evaluation/verify.py`, caso D01).

No se modifica ningún programa. Los tiempos se miden con 3 ejecuciones concurrentes y NO son medidas de latencia
(esas se harán en E1.C1.08 en condiciones equivalentes).

Uso (desde la raíz del repositorio, con Docker y las imágenes construidas):
  .venv/Scripts/python.exe -I experiments/e1_c1/runtime/reproduce.py [--judge-only]
  --judge-only: vuelve a juzgar las ejecuciones guardadas (execution.json) sin volver a ejecutar los programas.
  --extended-v2: enmienda 1. Vuelve a juzgar los informes guardados solo con el verificador ampliado v2
                 (reutiliza el veredicto original tras comprobar el SHA-256 del informe) y escribe reproduction_v2.*;
                 reproduction.* (v1) no se modifica.
Salida: experiments/e1_c1/results/reproduction.{json,md}; registros completos en data/raw/e1_c1/reproduction/.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
PROGRAMS = ROOT / "data" / "raw" / "e1_c1" / "programs"
OUT = ROOT / "data" / "raw" / "e1_c1" / "reproduction"
CASE_ID = "D01"
NETWORK = ROOT / "data" / "raw" / "e1_c1" / "cases" / "dev" / CASE_ID / "network.json"
TASKS = ROOT / "data" / "raw" / "skillsbench_tasks"
RUNTIME_IMAGE = "skillc-e1c1-runtime:1"
EVAL_IMAGE = "skillc-e1c1-eval:1"
STEP_TIMEOUT = 3600
VERIFIER_TIMEOUT = 3600  # el verificador original tarda ~200 s por informe (cvxpy/CLARABEL, dos escenarios)
WORKERS = 3
PROVENANCE_RANK = {"recorded": 0, "probable": 1, "reconstructed": 2}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical(path: Path) -> bytes:
    r"""Bytes del código recuperado. `extract_programs.py` los guardó con `write_text` en Windows, que convierte
    cada `\n` en `\r\n`; la inversa exacta es `\r\n -> \n`. El SHA-256 registrado (sobre el código original)
    confirma que la inversa es correcta."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def snapshot(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): sha(p) for p in folder.rglob("*") if p.is_file()}


def docker(args: list[str], name: str, timeout: int) -> tuple[int, str, str, float]:
    t0 = time.perf_counter()
    try:
        r = subprocess.run(["docker", "run", "--rm", "--name", name, *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)  # fmt: skip
        return r.returncode, r.stdout, r.stderr, time.perf_counter() - t0
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "kill", name], capture_output=True)
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        return 124, out, f"timeout tras {timeout} s", time.perf_counter() - t0


def steps_of(parts: list[dict]) -> list[dict]:
    order = {"produces": 0, "entry": 1, "postprocess": 2}
    runnable = [p for p in parts if p["role"].split()[0] in order]
    return sorted(runnable, key=lambda p: order[p["role"].split()[0]])


def tail(text: str, n: int = 6) -> list[str]:
    return [line[:300] for line in text.strip().splitlines()[-n:]]


def official_verifier(work: Path, tag: str) -> dict:
    report = work / "report.json"
    if not report.is_file():
        return {"pass": False, "passed": 0, "failed": 0, "detail": "sin report.json"}
    verifier = next(TASKS.glob("*/energy-market-pricing/verifier"))
    code, out, err, secs = docker(["--network", "none", "--read-only", "--tmpfs", "/tmp",
                                "-v", f"{verifier}:/verifier:ro", "-v", f"{report}:/root/report.json:ro",
                                "-v", f"{NETWORK}:/root/network.json:ro", EVAL_IMAGE,
                                "python3", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA",
                                "/verifier/test_outputs.py"], f"skillc-off-{tag}", VERIFIER_TIMEOUT)  # fmt: skip
    counts = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|error)", out)}
    return {"pass": code == 0, "exit_code": code, "seconds": round(secs, 1), "passed": counts.get("passed", 0),
            "failed": counts.get("failed", 0) + counts.get("error", 0),
            "detail": "" if code == 0 else " | ".join(tail(out + err, 4))}  # fmt: skip


def extended_verifier(work: Path, run_dir: Path, tag: str, version: int | None = None) -> dict:
    code, out, err, _ = docker(["--network", "none", "--read-only", "--tmpfs", "/tmp",
                                "-v", f"{EXP / 'evaluation'}:/eval:ro", "-v", f"{NETWORK}:/data/network.json:ro",
                                "-v", f"{work}:/work:ro", "-v", f"{run_dir}:/run:ro", EVAL_IMAGE,
                                "python3", "/eval/verify.py", "--case", "/eval/cases/dev.json", "--id", CASE_ID,
                                "--network", "/data/network.json", "--report", "/work/report.json",
                                "--run", "/run/run.json", *(["--version", str(version)] if version else [])],
                               f"skillc-ext-{tag}", VERIFIER_TIMEOUT)  # fmt: skip
    if code != 0:
        return {"pass": False, "exit_code": code, "error": tail(err)}
    v = json.loads(out)
    return {"pass": v["pass"], "failed_checks": [c["check"] for c in v["checks"] if not c["pass"]],
            "checks": v["checks"]}  # fmt: skip


def reproduce(prog: dict, judge_only: bool = False) -> dict:
    unit = prog["unit"]
    tag = unit[-10:]
    fp = prog["final_program"]
    src = PROGRAMS / unit
    res = {"unit": unit, "skills": prog["skills"], "trace_reward": prog["reward"],
           "trace_execution": fp["execution"], "trace_status": fp["status"],
           "provenance": max((p["provenance"] for p in fp["parts"]), key=PROVENANCE_RANK.__getitem__),
           "parts": [{k: p[k] for k in ("role", "file", "provenance", "sha256")} for p in fp["parts"]]}  # fmt: skip
    bad = [p["file"] for p in fp["parts"] if hashlib.sha256(canonical(src / p["file"])).hexdigest() != p["sha256"]]
    if bad:
        return res | {"outcome": "integrity_error", "detail": f"SHA-256 distinto: {bad}"}
    base = OUT / unit
    work, run_dir = base / "work", base / "run"
    if judge_only:
        return res | judge(json.loads((base / "execution.json").read_text(encoding="utf-8")), work, run_dir, tag)
    if base.exists():
        shutil.rmtree(base)
    work.mkdir(parents=True)
    run_dir.mkdir()
    for p in fp["parts"]:
        (work / p["file"]).write_bytes(canonical(src / p["file"]))
    shutil.copy2(NETWORK, work / "network.json")
    before = snapshot(work)
    steps, exit_code = [], 0
    for i, part in enumerate(steps_of(fp["parts"])):
        code, out, err, secs = docker(["--network", "none", "--read-only", "--tmpfs", "/tmp", "--cpus", "1",
                                       "--memory", "4g", "-e", "PYTHONDONTWRITEBYTECODE=1",
                                       "-v", f"{work}:/root", "-w", "/root", RUNTIME_IMAGE,
                                       "python3", part["file"]], f"skillc-run-{tag}-{i}", STEP_TIMEOUT)  # fmt: skip
        (base / f"step{i}_{part['file']}.stdout.txt").write_text(out, encoding="utf-8")
        (base / f"step{i}_{part['file']}.stderr.txt").write_text(err, encoding="utf-8")
        steps.append({"file": part["file"], "role": part["role"], "exit_code": code, "seconds": round(secs, 1),
                      **({"stderr_tail": tail(err)} if code else {})})  # fmt: skip
        exit_code = code
        if code:
            break
    after = snapshot(work)
    written = sorted(k for k in after if before.get(k) != after[k])
    deleted = sorted(k for k in before if k not in after)
    run = {"exit_code": exit_code, "written": written}
    (run_dir / "run.json").write_text(json.dumps(run), encoding="utf-8")
    report = work / "report.json"
    execution = {"steps": steps, "exit_code": exit_code, "written": written, "deleted": deleted,
                 "report_sha256": sha(report) if report.is_file() else None}  # fmt: skip
    (base / "execution.json").write_text(json.dumps(execution), encoding="utf-8")
    return res | judge(execution, work, run_dir, tag)


def judge(execution: dict, work: Path, run_dir: Path, tag: str) -> dict:
    """Juzga una ejecución ya hecha. Separado de la ejecución para poder repetir el juicio sin volver a ejecutar.

    - `reproduced`: el verificador original y el ampliado pasan.
    - `reproduced_with_findings`: el original pasa y el ampliado encuentra algo (precios, código de salida,
      escrituras...).
    - `not_reproduced`: no hay informe o el verificador original suspende.
    - `verifier_error`: un verificador no terminó (tiempo agotado o error de infraestructura): no se juzga.
    """
    out = execution | {"official": official_verifier(work, tag), "extended": extended_verifier(work, run_dir, tag)}
    return out | classify(out["official"], out["extended"], (work / "report.json").is_file())


def classify(off: dict, ext: dict, has_report: bool) -> dict:
    if off.get("exit_code") in (124, 125) or ("error" in ext and has_report):
        return {"outcome": "verifier_error"}
    if not has_report or not off["pass"]:
        return {"outcome": "not_reproduced"}
    if not ext["pass"]:
        return {"outcome": "reproduced_with_findings", "findings": sorted(ext.get("failed_checks", []))}
    return {"outcome": "reproduced"}


def rejudge_extended(r: dict, version: int) -> dict:
    """Enmienda 1: vuelve a juzgar una ejecución guardada SOLO con el verificador ampliado de la versión dada. El
    veredicto original se reutiliza: se comprueba antes que el informe es el mismo (SHA-256) que se juzgó."""
    base = OUT / r["unit"]
    work, run_dir = base / "work", base / "run"
    report = work / "report.json"
    keep = {k: v for k, v in r.items() if k not in ("outcome", "findings", "extended")}
    if report.is_file() and sha(report) != r.get("report_sha256"):
        return keep | {"outcome": "integrity_error", "detail": "el informe guardado no es el juzgado en v1"}
    ext = extended_verifier(work, run_dir, r["unit"][-10:], version)
    return keep | {"extended": ext, "extended_version": version} | classify(r["official"], ext, report.is_file())


def markdown(results: list[dict], env: dict) -> str:
    n = {k: sum(r["outcome"] == k for r in results) for k in
         ("reproduced", "reproduced_with_findings", "not_reproduced", "verifier_error", "integrity_error")}  # fmt: skip
    lines = ["# E1.C1.04 — Reproducción aislada de los programas recuperados", "",
             "Generado por `experiments/e1_c1/runtime/reproduce.py`. Caso: D01 (entrada original). Runtime "
             f"`{RUNTIME_IMAGE}` (`requirements.lock`), sin red, solo lectura salvo el directorio de trabajo.", "",
             f"**Resultado:** {n['reproduced']} reproducidos sin hallazgos, {n['reproduced_with_findings']} "
             f"reproducidos con hallazgos del verificador ampliado, {n['not_reproduced']} no reproducidos, "
             f"{n['verifier_error']} sin juicio por error del verificador, {n['integrity_error']} con error de "
             f"integridad (de {len(results)}).", "",
             "| Unidad | Hab. | Procedencia | Ejecución en la traza | Pasos (s) | Original | Ampliado: fallos | "
             "Escrituras | Resultado |",
             "| :--- | :-: | :--- | :--- | :--- | :-: | :--- | :--- | :--- |"]  # fmt: skip
    for r in results:
        st = ", ".join(f"{s['file']} {s['exit_code']} ({s['seconds']})" for s in r.get("steps", []))
        off = r.get("official", {})
        ext = r.get("extended", {})
        lines.append(f"| `{r['unit'].split('__')[1]}` | {'sí' if r['skills'] else 'no'} | {r['provenance']} | "
                     f"{r['trace_execution']}{'/' + r['trace_status'] if r['trace_status'] else ''} | {st} | "
                     f"{off.get('passed', 0)}/{off.get('passed', 0) + off.get('failed', 0)} | "
                     f"{', '.join(ext.get('failed_checks', [])) or ('—' if ext.get('pass') else 'error')} | "
                     f"{', '.join(r.get('written', []))} | {r['outcome']} |")  # fmt: skip
    lines += ["", "## Fallos de ejecución", ""]
    for r in results:
        for s in r.get("steps", []):
            if s["exit_code"]:
                lines += [f"- `{r['unit'].split('__')[1]}` / `{s['file']}` (exit {s['exit_code']}):", "",
                          "  ```", *[f"  {x}" for x in s.get("stderr_tail", [])], "  ```"]  # fmt: skip
    lines += ["", "## Entorno", "", f"- Runtime: `{RUNTIME_IMAGE}`, paquetes: "
              + ", ".join(env["packages"]), f"- Evaluación: `{EVAL_IMAGE}`",
              f"- Verificador ampliado: v{env.get('extended_verifier_version', 1)}", ""]  # fmt: skip
    return "\n".join(lines)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    # Un fallo de infraestructura (imagen ausente: exit 125 de docker) nunca debe registrarse como fallo del programa.
    for image in (RUNTIME_IMAGE, EVAL_IMAGE):
        if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
            sys.exit(f"falta la imagen {image}: constrúyela antes de reproducir")
    progs =[p for p in json.loads((EXP / "results" / "programs.json").read_text(encoding="utf-8"))
             if p["final_program"]]  # fmt: skip
    judge_only = "--judge-only" in sys.argv[1:]
    v2 = "--extended-v2" in sys.argv[1:]
    with ThreadPoolExecutor(WORKERS) as pool:
        if v2:
            v1 = json.loads((EXP / "results" / "reproduction.json").read_text(encoding="utf-8"))["results"]
            results = list(pool.map(lambda r: rejudge_extended(r, 2), v1))
        else:
            results = list(pool.map(lambda p: reproduce(p, judge_only), progs))
    for r in results:
        print(r["outcome"], r["unit"], r.get("findings", ""))
    lock = (EXP / "runtime" / "requirements.lock").read_text(encoding="utf-8").splitlines()
    env = {"runtime_image": RUNTIME_IMAGE, "eval_image": EVAL_IMAGE, "case": CASE_ID, "network_sha256": sha(NETWORK),
           "packages": [x for x in lock if x and not x.startswith("#")], "step_timeout_s": STEP_TIMEOUT,
           "concurrency": WORKERS}  # fmt: skip
    env["extended_verifier_version"] = 2 if v2 else 1
    doc = {"environment": env, "results": results}
    stem = "reproduction_v2" if v2 else "reproduction"  # v1 (reproduction.*) se conserva sin cambios
    (EXP / "results" / f"{stem}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                                                  encoding="utf-8")  # fmt: skip
    (EXP / "results" / f"{stem}.md").write_text(markdown(results, env), encoding="utf-8")


if __name__ == "__main__":
    main()
