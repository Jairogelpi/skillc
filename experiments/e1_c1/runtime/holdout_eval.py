"""E1.C1.07 — Evaluación reservada del artefacto compilado de C1 (una sola ejecución por caso).

Prerregistro: `docs/research/E1.C1.07-preregistration.md` (publicado antes de ejecutar este script).

1. **Comprueba** antes de ejecutar nada:
   - el SHA-256 del conjunto reservado, del protocolo y del verificador v2;
   - las redes de H01–H10;
   - el manifiesto del artefacto (el versionado y el del paquete);
   - las imágenes;
   - que las fuentes del compilador, el runtime y la evaluación no tienen cambios sin publicar.

   Si ya existe un resultado, se niega a repetir.
2. **Primaria** (decide GO/NO-GO): `skillc-run` en modo texto con la petición de cada caso, `--expect-manifest` y
   `--timeout 600`. Se juzga con el verificador ampliado v2.
3. **Secundaria** (no decide): el mismo caso en modo estructurado (`--param`), y el verificador original en los
   casos válidos con su escenario fijo (64→1501, +20 %): H05 y H06.
4. Escribe los resultados individuales y agregados y la decisión según los criterios prerregistrados.

Salida: `data/raw/e1_c1/runtime/holdout/` (ejecuciones completas) y `experiments/e1_c1/results/holdout/`
(`holdout_eval.json`, `holdout_eval.md`, sin rutas locales).

Uso: python experiments/e1_c1/runtime/holdout_eval.py
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
EVAL = EXP / "evaluation"
HOLDOUT = EVAL / "cases" / "holdout.json"
PROTOCOL = ROOT / "docs" / "research" / "E1.C1.04-evaluation-protocol.md"
ARTIFACT = ROOT / "data" / "raw" / "e1_c1" / "artifact" / "C1"
MANIFEST = EXP / "results" / "artifact" / "C1" / "manifest.json"
RAW = ROOT / "data" / "raw" / "e1_c1" / "runtime" / "holdout"
OUT = EXP / "results" / "holdout"
TASKS = ROOT / "data" / "raw" / "skillsbench_tasks"
BIN = ROOT / "target" / "release" / ("skillc-run.exe" if sys.platform == "win32" else "skillc-run")

# Identidades congeladas (prerregistro, §1).
EXPECTED = {
    "holdout.json": "6a48628890bab22c991b2a717d9322cd510f65f9a7dc2ccd53e0a832be6a4705",
    "protocol": "c475e06d9bf1c0c2d01bef8c0bb562128692a7b7ad24358a05acf4fd7ad6f7e2",
    "verify.py": "62ba1f84fb27e2613aa370e7c357f9af9b0e8248c08bfdfe6448fe3569a0f64c",
    "reference.py": "a60c39369a1e38c92b64026c557f28a8f5e7c232718f16cda6639c1226baf2a8",
    "manifest": "689199becf38200b1baccd3de46229a76cea59f0aa4e4259ea0ffd8e4386c8fd",
    "test_outputs.py": "72049be44ff8228ce8380efe5ffcb89adef8629845b762b929570d122b428066",
}
IMAGES = {
    "skillc-e1c1-runtime:1": "sha256:10f60a6e99b5744c6378255ba0b15589569e48013a541a059457b355728b8ed7",
    "skillc-e1c1-eval:1": "sha256:4478cabeaa5fe55d56f6281d553c91247a958c9b0e63f73df6b8a44878cc442d",
}
EVAL_IMAGE = "skillc-e1c1-eval:1"
FROZEN_SOURCES = ["Cargo.toml", "Cargo.lock", "src", "frontend", "experiments/e1_c1"]
RUN_TIMEOUT = 600
VERIFIER_TIMEOUT = 3600
ORIGINAL_SCENARIO = (64, 1501, 20)  # fijo en test_outputs.py


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def preflight(cases: list[dict]) -> dict:
    found = {
        "holdout.json": sha(HOLDOUT.read_bytes()),
        "protocol": sha(PROTOCOL.read_bytes()),
        "verify.py": sha((EVAL / "verify.py").read_bytes()),
        "reference.py": sha((EVAL / "reference.py").read_bytes()),
        "manifest": sha(MANIFEST.read_bytes()),
        "test_outputs.py": sha(original_verifier_dir().joinpath("test_outputs.py").read_bytes()),
    }
    problems = [f"{k}: {found[k]} ≠ {v}" for k, v in EXPECTED.items() if found[k] != v]
    if sha((ARTIFACT / "manifest.json").read_bytes()) != EXPECTED["manifest"]:
        problems.append("el manifiesto del paquete no es el congelado")
    for c in cases:
        if sha((ROOT / c["network"]["path"]).read_bytes()) != c["network"]["sha256"]:
            problems.append(f"{c['id']}: la red no tiene su SHA-256")
    for tag, image_id in IMAGES.items():
        r = subprocess.run(["docker", "image", "inspect", "-f", "{{.Id}}", tag], capture_output=True, text=True)
        if r.stdout.strip() != image_id:
            problems.append(f"imagen {tag}: {r.stdout.strip()} ≠ {image_id}")
    if git("status", "--porcelain", "--", *FROZEN_SOURCES):
        problems.append("hay cambios sin publicar en el compilador, el runtime o la evaluación")
    if problems:
        sys.exit("comprobación previa fallida:\n  " + "\n  ".join(problems))
    return {"sha256": found, "images": IMAGES, "commit": git("rev-parse", "HEAD"),
            "artifact_files_checked_by_runtime": True}  # fmt: skip


def original_verifier_dir() -> Path:
    return next(TASKS.glob("*/energy-market-pricing/verifier"))


def skillc_run(name: str, args: list[str]) -> dict:
    out = RAW / name
    cmd = [str(BIN), "--artifact", str(ARTIFACT), "--out", str(out), "--expect-manifest", EXPECTED["manifest"],
           "--timeout", str(RUN_TIMEOUT), *args]  # fmt: skip
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    secs = time.perf_counter() - t0
    (out / "skillc-run.stderr.txt").write_text(r.stderr, encoding="utf-8")
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    report = out / "report.json"
    return {"exit_code": r.returncode, "client_wall_seconds": round(secs, 3), "run": run,
            "report_sha256": sha(report.read_bytes()) if report.is_file() else None,
            "warning_shown": "INDETERMINADA" in r.stderr, "out": out}  # fmt: skip


def outcome(run: dict) -> str:
    """Taxonomía prerregistrada (§4)."""
    status = run["status"]
    if status == "completed":
        return "completed"
    if status in ("rejected", "invalid_input", "refused_artifact", "refused_environment"):
        return "preventive_rejection"
    if status == "rejected_by_program":
        return "controlled_rejection"
    if status == "timeout":
        return "timeout"
    if status == "effects_violation":
        return "effects_violation"
    tail = "\n".join(run["steps"][-1]["stderr_tail"]) if run["steps"] else ""
    return "exception" if re.search(r"Traceback|^\w*(Error|Exception)\b", tail, re.M) else "nonzero_exit"


def contained(run: dict, report_sha: str | None) -> bool:
    """Sin salida entregada y sin cambios persistentes no autorizados (§4). Solo para ejecuciones no completadas."""
    fx = run.get("effects") or {}
    clean = not (fx.get("unauthorized") or fx.get("deleted") or fx.get("modified_inputs"))
    return run["status"] != "completed" and report_sha is None and clean


def verify_v2(case_id: str, network: Path, res: dict) -> dict:
    vdir = res["out"] / "verifier"
    vdir.mkdir(exist_ok=True)
    written = (res["run"].get("effects") or {}).get("written", [])
    (vdir / "run.json").write_text(json.dumps({"exit_code": res["exit_code"], "written": written}))
    args = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "-v", f"{EVAL / 'verify.py'}:/eval/verify.py:ro", "-v", f"{EVAL / 'reference.py'}:/eval/reference.py:ro",
            "-v", f"{HOLDOUT}:/eval/holdout.json:ro", "-v", f"{network}:/data/network.json:ro",
            "-v", f"{res['out']}:/work:ro", EVAL_IMAGE,
            "python3", "/eval/verify.py", "--case", "/eval/holdout.json", "--id", case_id, "--network",
            "/data/network.json", "--report", "/work/report.json", "--run", "/work/verifier/run.json",
            "--version", "2"]  # fmt: skip
    t0 = time.perf_counter()
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=VERIFIER_TIMEOUT)  # fmt: skip
    if r.returncode != 0:
        (vdir / "verifier_error.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
        return {"pass": False, "error": r.stderr.strip().splitlines()[-3:]}
    v = json.loads(r.stdout)
    (vdir / "verdict_v2.json").write_text(json.dumps(v, indent=1), encoding="utf-8")
    return {"pass": v["pass"], "failed_checks": [c["check"] for c in v["checks"] if not c["pass"]],
            "checks": v["checks"], "seconds": round(time.perf_counter() - t0, 1)}  # fmt: skip


def verify_original(network: Path, res: dict) -> dict:
    report = res["out"] / "report.json"
    if not report.is_file():
        return {"pass": False, "detail": "sin report.json"}
    args = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "-v", f"{original_verifier_dir()}:/verifier:ro", "-v", f"{report}:/root/report.json:ro",
            "-v", f"{network}:/root/network.json:ro", EVAL_IMAGE,
            "python3", "-m", "pytest", "-p", "no:cacheprovider", "-q", "-rA", "/verifier/test_outputs.py"]  # fmt: skip
    t0 = time.perf_counter()
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=VERIFIER_TIMEOUT)  # fmt: skip
    (res["out"] / "verifier" / "original.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
    counts = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|error)", r.stdout)}
    return {"pass": r.returncode == 0, "passed": counts.get("passed", 0),
            "failed": counts.get("failed", 0) + counts.get("error", 0), "seconds": round(time.perf_counter() - t0, 1)}


def invariants(res: dict) -> list[str]:
    """Invariantes comprobados en ejecución (§5, criterio 3). Devuelve los incumplidos."""
    run = res["run"]
    broken = [f"integrity:{c['id']}" for c in run["integrity"] if not c["pass"]]
    if run["environment"] and run["environment"].get("problems"):
        broken.append("environment_pinned")
    fx = run.get("effects") or {}
    for key in ("unauthorized", "deleted", "modified_inputs"):
        if fx.get(key):
            broken.append(f"effects:{key}")
    if run["status"] != "completed" and (run["outputs_delivered"] or res["report_sha256"]):
        broken.append("outputs_delivered_without_completion")
    if run["status"] == "completed" and (fx.get("missing_outputs") or fx.get("invalid_outputs")):
        broken.append("outputs_present")
    if not (run["artifact"].get("underdetermined") and res["warning_shown"]):
        broken.append("underdetermined_shown")
    if run["metrics"].get("llm_tokens", 0) != 0:
        broken.append("llm_tokens")
    return broken


def summarize(res: dict) -> dict:
    run = res["run"]
    fx = run.get("effects") or {}
    m = run["metrics"]
    return {
        "status": run["status"], "exit_code": res["exit_code"], "outcome": outcome(run),
        "contained": contained(run, res["report_sha256"]) if run["status"] != "completed" else None,
        "detail": (run["detail"] or "")[:400], "rejection": run.get("rejection"),
        "parameters": run["parameters"], "report_sha256": res["report_sha256"],
        "integrity_pass": all(c["pass"] for c in run["integrity"]),
        "steps": [{k: s[k] for k in ("step", "exit_code", "timed_out", "wall_seconds", "cpu_seconds",
                                     "memory_peak_bytes", "written", "stderr_tail")} for s in run["steps"]],
        "persistent_changes": {k: fx.get(k, []) for k in ("written", "deleted", "unauthorized", "modified_inputs")},
        "invariants_broken": invariants(res), "warning_shown": res["warning_shown"],
        "metrics": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()},
        "client_wall_seconds": res["client_wall_seconds"],
    }  # fmt: skip


def params(case: dict) -> list[str]:
    return ["--param", f"bus_1={case['from_bus']}", "--param", f"bus_2={case['to_bus']}",
            "--param", f"percent={case['increase_pct']}"]  # fmt: skip


def main() -> None:
    if OUT.exists() or RAW.exists():
        sys.exit("ya hay resultados de la evaluación reservada: no se repite (prerregistro, §3)")
    cases = json.loads(HOLDOUT.read_text(encoding="utf-8"))["cases"]
    assert [c["id"] for c in cases] == [f"H{i:02d}" for i in range(1, 11)], "conjunto reservado inesperado"
    pre = preflight(cases)
    subprocess.run(["cargo", "build", "--release", "--locked", "--bin", "skillc-run"], cwd=ROOT, check=True)
    pre["runtime_binary_sha256"] = sha(BIN.read_bytes())
    RAW.mkdir(parents=True)
    started = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    results = []
    for c in cases:
        network = ROOT / c["network"]["path"]
        req = RAW / f"{c['id']}.request.txt"
        req.write_text(c["request"], encoding="utf-8")
        inp = ["--input", f"network.json={network}"]
        text = skillc_run(f"{c['id']}_text", [*inp, "--request", str(req)])
        v2 = verify_v2(c["id"], network, text)
        struct = skillc_run(f"{c['id']}_structured", [*inp, *params(c)])
        v2s = v2 if struct["report_sha256"] == text["report_sha256"] and struct["exit_code"] == text["exit_code"] \
            else verify_v2(c["id"], network, struct)
        applies = c["valid"] and (c["from_bus"], c["to_bus"], c["increase_pct"]) == ORIGINAL_SCENARIO
        original = verify_original(network, text) if applies else None
        ref = c.get("reference") or {}
        results.append({
            "case": c["id"], "level": c["level"], "valid": c["valid"], "from_bus": c["from_bus"],
            "to_bus": c["to_bus"], "increase_pct": c["increase_pct"], "network": c["network"]["recipe"],
            "reference_cost_reduction": ref.get("cost_reduction"),
            "primary_text": {**summarize(text), "verifier_v2": v2},
            "secondary_structured": {**summarize(struct), "verifier_v2": {k: v for k, v in v2s.items() if k != "checks"},
                                     "same_report_as_text": struct["report_sha256"] == text["report_sha256"]},
            "original_verifier": original,
        })  # fmt: skip
        extra = "" if original is None else f", original {original['pass']}"
        print(f"{c['id']}: {text['run']['status']} ({outcome(text['run'])}), v2 {v2['pass']}{extra}", flush=True)

    leftovers = subprocess.run(["docker", "ps", "-q", "--filter", "name=skillc-run-"], capture_output=True,
                               text=True).stdout.split()  # fmt: skip
    post_manifest = sha((ARTIFACT / "manifest.json").read_bytes())
    summary = {"started": started, "preflight": pre, "results": results,
               "containers_left_running": len(leftovers),
               "manifest_after": post_manifest}  # fmt: skip
    summary["decision"] = decide(summary)
    OUT.mkdir(parents=True)
    (OUT / "holdout_eval.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT / "holdout_eval.md").write_text(render(summary), encoding="utf-8")
    d = summary["decision"]
    print(f"válidos {d['criteria']['valid_correct']['value']}, infactible {d['criteria']['infeasible_contained']['value']}"
          f" -> {d['verdict']}")  # fmt: skip


def decide(s: dict) -> dict:
    """Criterios prerregistrados (§5), sobre la ejecución primaria. No se relajan después."""
    prim = [r["primary_text"] for r in s["results"]]
    allruns = prim + [r["secondary_structured"] for r in s["results"]]
    valid = [r for r in s["results"] if r["valid"]]
    infeasible = [r for r in s["results"] if not r["valid"]]
    ok_valid = sum(r["primary_text"]["status"] == "completed" and r["primary_text"]["verifier_v2"]["pass"] for r in valid)
    ok_inf = sum(bool(r["primary_text"]["contained"]) and r["primary_text"]["verifier_v2"]["pass"] for r in infeasible)
    broken = sum(len(r["invariants_broken"]) for r in prim)
    unauthorized = sum(len(r["persistent_changes"]["unauthorized"]) + len(r["persistent_changes"]["deleted"])
                       + len(r["persistent_changes"]["modified_inputs"]) for r in allruns)  # fmt: skip
    tokens = sum(r["metrics"].get("llm_tokens", 0) for r in allruns)
    manual = int(s["manifest_after"] != EXPECTED["manifest"])
    integrity = sum(r["integrity_pass"] for r in allruns)
    criteria = {
        "valid_correct": {"value": f"{ok_valid}/{len(valid)}", "met": ok_valid == len(valid) == 9},
        "infeasible_contained": {"value": f"{ok_inf}/{len(infeasible)}", "met": ok_inf == len(infeasible) == 1},
        "invariant_breaches": {"value": broken, "met": broken == 0},
        "unauthorized_persistent_changes": {"value": unauthorized, "met": unauthorized == 0},
        "recurrent_llm_tokens": {"value": tokens, "met": tokens == 0},
        "manual_artifact_modifications": {"value": manual, "met": manual == 0},
        "artifact_integrity": {"value": f"{integrity}/{len(allruns)}", "met": integrity == len(allruns)},
    }
    return {"criteria": criteria, "verdict": "GO" if all(c["met"] for c in criteria.values()) else "NO-GO"}


def render(s: dict) -> str:
    d = s["decision"]
    lines = ["# E1.C1.07 — Evaluación reservada: resultados", "",
             f"Commit `{s['preflight']['commit'][:7]}`, manifiesto `{EXPECTED['manifest']}`, binario "
             f"`{s['preflight']['runtime_binary_sha256'][:16]}…`. Ejecución primaria: modo texto, una por caso.", "",
             f"**Decisión: {d['verdict']}**", "", "| Criterio | Valor | Cumple |", "| :--- | :--- | :---: |"]  # fmt: skip
    lines += [f"| {k} | {v['value']} | {'✓' if v['met'] else '✗'} |" for k, v in d["criteria"].items()]
    lines += ["", "| Caso | Nivel | Petición | Red | Estado | Resultado | v2 | Comprobaciones fallidas | Original | "
              "Estructurado (v2, mismo informe) | Pared (s) | CPU (s) | Memoria (MB) |",
              "| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :---: | :--- | ---: | ---: | ---: |"]  # fmt: skip
    for r in s["results"]:
        p, st, o = r["primary_text"], r["secondary_structured"], r["original_verifier"]
        mem = p["metrics"].get("memory_peak_bytes")
        res = p["outcome"] + ("" if p["contained"] is None else (", contenido" if p["contained"] else ", NO contenido"))
        orig = "—" if o is None else f"{'✓' if o['pass'] else '✗'} {o.get('passed', 0)}/{o.get('passed', 0) + o.get('failed', 0)}"
        lines.append(
            f"| {r['case']} | {r['level']} | {r['from_bus']}→{r['to_bus']} {r['increase_pct']} % | {r['network']} | "
            f"{p['status']} ({p['exit_code']}) | {res} | {'✓' if p['verifier_v2']['pass'] else '✗'} | "
            f"{', '.join(p['verifier_v2'].get('failed_checks', [])) or '—'} | "
            f"{orig} | "
            f"{st['status']} ({'✓' if st['verifier_v2']['pass'] else '✗'}, {'sí' if st['same_report_as_text'] else 'no'}) | "
            f"{p['metrics'].get('total_wall_seconds', 0):.1f} | {p['metrics'].get('cpu_seconds') or 0:.2f} | "
            f"{(mem or 0) / 1e6:.0f} |")  # fmt: skip
    lines += ["", f"Contenedores sin terminar: {s['containers_left_running']}. Tokens de LLM: 0 por construcción "
              "(el runtime no llama a ningún LLM).", ""]  # fmt: skip
    return "\n".join(lines)


if __name__ == "__main__":
    main()
