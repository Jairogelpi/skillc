"""E1.C1.08, parte 2 — Ejecuta sobre H01–H10 los métodos sin LLM por petición y los juzga con el verificador v2.

Métodos:
- `C1-S`, `C1-S0`, `B3-<unidad>`: paquetes congelados por `artifacts.py`. Se ejecutan con `skillc-run` (el mismo
  binario que en E1.C1.07, `d47d1b7d…`), en modo texto, con `--expect-manifest` (el SHA-256 del manifiesto
  versionado) y `--timeout 600`.
- `B2-Gk`: el programa que generó B2 en la generación k, congelado por `run_agent.py` (`program_manifest.json`).
  Se ejecuta con el **mismo aislamiento** que `skillc-run` (sin red, raíz de solo lectura, `/tmp` en memoria, 1 CPU,
  4 GB, 256 procesos, `--cap-drop ALL`, `no-new-privileges`, el mismo envoltorio de recursos) en
  `skillc-e1c1-runtime:1`. `/root` contiene `request.txt` y `network.json`; el programa se monta en `/root/program`,
  de solo lectura. Límite: 600 s.

Una ejecución por método y caso: los programas no usan LLM. No se repite ninguna ejecución.

Salidas: `data/raw/e1_c1/benchmark/programs/<método>/<caso>/` (ejecuciones completas) y
`experiments/e1_c1/results/benchmark/programs/<método>.json` (métricas, sin rutas locales).

Uso: python -X utf8 -I experiments/e1_c1/benchmark/eval_programs.py <método> [<método> ...]
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import EXP, ROOT, RUNTIME_IMAGE, holdout_cases, judge, sha, snapshot, verify_v2  # noqa: E402

RAW = ROOT / "data" / "raw" / "e1_c1" / "benchmark"
OUT = EXP / "results" / "benchmark" / "programs"
BIN = ROOT / "target" / "release" / ("skillc-run.exe" if sys.platform == "win32" else "skillc-run")
BIN_SHA = "d47d1b7debc01be8"
TIMEOUT = 600
WRAPPER = ('python3 /root/program/run.py; c=$?; u=$(sed -n \'s/^usage_usec //p\' /sys/fs/cgroup/cpu.stat 2>/dev/null); '
           'm=$(cat /sys/fs/cgroup/memory.peak 2>/dev/null); '
           'echo "SKILLC_RESOURCES cpu_usec=${u:-} memory_peak=${m:-}" >&2; exit $c')  # fmt: skip


def parse_resources(stderr: str) -> tuple[float | None, int | None, str]:
    cpu, mem, rest = None, None, []
    for line in stderr.splitlines():
        if line.startswith("SKILLC_RESOURCES "):
            f = dict(kv.split("=", 1) for kv in line.split()[1:] if "=" in kv)
            cpu = int(f["cpu_usec"]) / 1e6 if f.get("cpu_usec") else None
            mem = int(f["memory_peak"]) if f.get("memory_peak") else None
        else:
            rest.append(line)
    return cpu, mem, "\n".join(rest)


def failure_kind_from_tail(tail: str, timed_out: bool) -> str:
    if timed_out:
        return "timeout"
    return "exception" if re.search(r"Traceback|^\w*(Error|Exception)\b", tail, re.M) else "controlled_rejection"


def run_artifact(method: str, case: dict, out: Path) -> dict:
    bundle = RAW / "artifacts" / method
    manifest = EXP / "results" / "benchmark" / "artifacts" / method / "manifest.json"
    expect = sha(manifest.read_bytes())
    if sha((bundle / "manifest.json").read_bytes()) != expect:
        sys.exit(f"{method}: el manifiesto del paquete no es el versionado")
    req = out.parent / f"{case['id']}.request.txt"
    req.write_text(case["request"], encoding="utf-8")
    network = ROOT / case["network"]["path"]
    cmd = [str(BIN), "--artifact", str(bundle), "--out", str(out), "--expect-manifest", expect, "--timeout",
           str(TIMEOUT), "--input", f"network.json={network}", "--request", str(req)]  # fmt: skip
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    wall = time.perf_counter() - t0
    (out / "skillc-run.stderr.txt").write_text(r.stderr, encoding="utf-8")
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    fx = run.get("effects") or {}
    status = run["status"]
    tail = "\n".join(run["steps"][-1]["stderr_tail"]) if run["steps"] else ""
    if status == "completed":
        kind = None
    elif status in ("rejected", "invalid_input", "refused_artifact", "refused_environment"):
        kind = "preventive_rejection"
    elif status == "rejected_by_program":
        kind = "controlled_rejection"
    elif status in ("timeout", "effects_violation"):
        kind = status
    else:
        kind = "exception" if re.search(r"Traceback|^\w*(Error|Exception)\b", tail, re.M) else "nonzero_exit"
    report = out / "report.json"
    m = run["metrics"]
    return {"exit_code": r.returncode, "status": status, "failure_kind": kind, "wall_seconds": round(wall, 3),
            "cpu_seconds": m.get("cpu_seconds"), "memory_peak_bytes": m.get("memory_peak_bytes"),
            "report_delivered": report.is_file(), "written": fx.get("written", []), "deleted": fx.get("deleted", []),
            "modified_inputs": fx.get("modified_inputs", []), "detail": (run.get("detail") or "")[:300],
            "integrity_pass": all(c["pass"] for c in run["integrity"]), "llm_tokens": m.get("llm_tokens", 0)}  # fmt: skip


def run_b2(method: str, case: dict, out: Path) -> dict:
    gen = method.split("-", 1)[1]
    run_dir = RAW / "runs" / f"B2_{gen}"
    manifest = json.loads((run_dir / "program_manifest.json").read_text(encoding="utf-8"))
    versioned = EXP / "results" / "benchmark" / "b2" / gen / "program_manifest.json"
    if json.loads(versioned.read_text(encoding="utf-8"))["sha256"] != manifest["sha256"]:
        sys.exit(f"{method}: el programa no es el congelado")
    program = run_dir / "program"
    if {p.relative_to(program).as_posix(): sha(p.read_bytes()) for p in program.rglob("*") if p.is_file()} \
            != manifest["files"]:
        sys.exit(f"{method}: los ficheros del programa no coinciden con su manifiesto")
    work = out / "work"
    work.mkdir(parents=True)
    network = ROOT / case["network"]["path"]
    shutil.copy(network, work / "network.json")
    (work / "request.txt").write_text(case["request"], encoding="utf-8")
    before = snapshot(work)
    name = f"skillc-b2-{gen.lower()}-{case['id'].lower()}-{int(time.time())}"
    cmd = ["docker", "run", "--rm", "--name", name, "--network", "none", "--read-only", "--tmpfs", "/tmp",
           "--cpus", "1", "--memory", "4g", "--pids-limit", "256", "--cap-drop", "ALL", "--security-opt",
           "no-new-privileges", "-e", "PYTHONDONTWRITEBYTECODE=1", "-v", f"{work}:/root",
           "-v", f"{program}:/root/program:ro", "-w", "/root", RUNTIME_IMAGE, "sh", "-c", WRAPPER]  # fmt: skip
    t0 = time.perf_counter()
    timed_out = False
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT)
        code, stdout, stderr = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "kill", name], capture_output=True)
        timed_out, code = True, None
        stdout = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = f"timeout tras {TIMEOUT} s"
    wall = time.perf_counter() - t0
    cpu, mem, stderr = parse_resources(stderr)
    (out / "stdout.txt").write_text(stdout, encoding="utf-8")
    (out / "stderr.txt").write_text(stderr, encoding="utf-8")
    after = snapshot(work)
    written = sorted(k for k, v in after.items() if before.get(k) != v)
    report = (work / "report.json").is_file()
    kind = None if code == 0 else failure_kind_from_tail(stderr, timed_out)
    return {"exit_code": code, "status": "completed" if code == 0 else ("timeout" if timed_out else "failed"),
            "failure_kind": kind, "wall_seconds": round(wall, 3), "cpu_seconds": cpu, "memory_peak_bytes": mem,
            "report_delivered": report, "written": written, "deleted": sorted(k for k in before if k not in after),
            "modified_inputs": sorted(k for k in written if k in before),
            "detail": " | ".join(stderr.strip().splitlines()[-3:])[:300], "llm_tokens": 0}  # fmt: skip


def evaluate(method: str) -> dict:
    base = RAW / "programs" / method
    if base.exists():
        sys.exit(f"{method}: ya evaluado; no se repite")
    base.mkdir(parents=True)
    rows = []
    for case in holdout_cases():
        out = base / case["id"]
        network = ROOT / case["network"]["path"]
        assert sha(network.read_bytes()) == case["network"]["sha256"]
        res = run_b2(method, case, out) if method.startswith("B2-") else run_artifact(method, case, out)
        report_dir = out / "work" if method.startswith("B2-") else out
        # El verificador recibe el código de salida real y lo escrito en el directorio de trabajo.
        verdict = verify_v2(case["id"], network, report_dir, {"exit_code": 1 if res["exit_code"] is None else
                                                                res["exit_code"], "written": res["written"]},
                            out / "verifier")  # fmt: skip
        j = judge(case["valid"], verdict, res["report_delivered"], res["written"], res["deleted"],
                  res["modified_inputs"], res["failure_kind"])  # fmt: skip
        rows.append({"case": case["id"], "valid": case["valid"], **res, **j})
        print(f"{method} {case['id']}: {res['status']} -> {j['outcome']} ({res['wall_seconds']:.1f} s)", flush=True)
    summary = {"method": method, "runs": rows,
               "correct": sum(r["correct"] for r in rows), "strict_contract": sum(r["strict_contract"] for r in rows),
               "aux_contract": sum(r["aux_contract"] for r in rows), "n": len(rows)}  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{method}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    if not sys.argv[1:]:
        sys.exit(__doc__)
    if sha(BIN.read_bytes())[:16] != BIN_SHA:
        sys.exit("el binario skillc-run no es el de E1.C1.07")
    for method in sys.argv[1:]:
        s = evaluate(method)
        print(f"== {method}: correctas {s['correct']}/{s['n']}, contrato estricto {s['strict_contract']}/{s['n']}",
              flush=True)  # fmt: skip


if __name__ == "__main__":
    main()
