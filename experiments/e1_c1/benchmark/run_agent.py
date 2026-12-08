"""E1.C1.08 — Ejecuta una línea base con agente (B0, B1) sobre un caso, con control de presupuesto.

Configuración fija (protocolo `experiments/e1_c1/benchmark/protocol.json`):
- harness: Claude Code 2.1.339, en la imagen `skillc-e1c1-agent:1`;
- modelo `claude-sonnet-5-5`, esfuerzo `high`, permisos `--dangerously-skip-permissions` dentro del contenedor;
- sin MCP; sin WebSearch ni WebFetch; 1 CPU, 4 GB y 1 800 s como máximo;
- la red está activa, porque el agente necesita la API.

Habilidades:
- **B1:** los 4 directorios de `environment/skills` de la tarea, en `/agent-home/.claude/skills`, de solo lectura;
- **B0:** sin habilidades.

Directorio de trabajo `/root`: contiene `network.json` del caso. Es lo mismo que veía el agente en SkillsBench.

**Presupuesto.**
- Antes de cada llamada se reserva el tope de la sesión en `data/raw/e1_c1/benchmark/ledger.jsonl`.
- La llamada se rechaza si lo gastado en la fase más el tope (con un margen del 15 %) supera el límite de la fase,
  o si se supera el límite global.
- Al terminar se registra el coste: el mayor entre el que comunica Claude Code y el calculado con los tokens y los
  precios publicados, con las escrituras de caché al precio de 1 h, que es la cota superior.

**Clave.**
- Se lee de `%LOCALAPPDATA%\\skillc-exp\\secrets\\anthropic_api_key`.
- Solo entra en el entorno del proceso `docker` (`-e ANTHROPIC_API_KEY` sin valor en los argumentos).
- Se borra de todo lo que se guarda.

Uso:
  python run_agent.py --phase pilot --method B1 --split dev --case D01 --run-id P1_B1_D01 --session-cap 0.45
  python run_agent.py --phase pilot --smoke --run-id P0_smoke --session-cap 0.10
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
EVAL = EXP / "evaluation"
RAW = ROOT / "data" / "raw" / "e1_c1" / "benchmark"
LEDGER = RAW / "ledger.jsonl"
TASK = next((ROOT / "data" / "raw" / "skillsbench_tasks").glob("*/energy-market-pricing"))
KEY_FILE = Path(os.environ["LOCALAPPDATA"]) / "skillc-exp" / "secrets" / "anthropic_api_key"

IMAGE = "skillc-e1c1-agent:1"
MODEL = "claude-sonnet-5-5"
EFFORT = "high"
CLAUDE_VERSION = "2.1.339"
TIMEOUT_S = 1800
DISALLOWED = "WebSearch,WebFetch"
EVAL_IMAGE = "skillc-e1c1-eval:1"

# Límites en USD (1 € tratado como 1 USD: conservador). Global: 15.
PHASE_CAPS = {"pilot": 1.50}
GLOBAL_CAP = 15.00
OVERSHOOT = 1.15

# Precios por millón de tokens (API de Anthropic, 2026-12-08).
PRICES = {
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_write_1h": 4.00, "cache_read": 0.10},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_write_1h": 0.20, "cache_read": 0.01},
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- presupuesto


def ledger_entries() -> list[dict]:
    if not LEDGER.is_file():
        return []
    return [json.loads(line) for line in LEDGER.read_text(encoding="utf-8").splitlines() if line.strip()]


def spent(phase: str | None = None) -> float:
    """Gasto contabilizado: coste final de las sesiones cerradas y el tope de las que no se cerraron."""
    final = {e["run_id"]: e for e in ledger_entries() if e["kind"] == "final"}
    total = 0.0
    for e in ledger_entries():
        if e["kind"] != "reserve" or (phase and e["phase"] != phase):
            continue
        total += final[e["run_id"]]["charged_usd"] if e["run_id"] in final else e["cap_usd"] * OVERSHOOT
    return total


def reserve(run_id: str, phase: str, cap: float) -> None:
    if phase not in PHASE_CAPS:
        sys.exit(f"fase sin límite de presupuesto: {phase}")
    if any(e["run_id"] == run_id for e in ledger_entries()):
        sys.exit(f"{run_id} ya está en el registro: no se repite")
    phase_after = spent(phase) + cap * OVERSHOOT
    global_after = spent() + cap * OVERSHOOT
    if phase_after > PHASE_CAPS[phase] or global_after > GLOBAL_CAP:
        sys.exit(f"presupuesto insuficiente: fase {phase} {spent(phase):.4f} + {cap * OVERSHOOT:.4f} > "
                 f"{PHASE_CAPS[phase]} o global {spent():.4f} > {GLOBAL_CAP}")  # fmt: skip
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "reserve", "run_id": run_id, "phase": phase, "cap_usd": cap, "at": now()}) + "\n")


def close(run_id: str, phase: str, reported: float | None, computed: float | None) -> float:
    charged = max(x for x in (reported, computed, 0.0) if x is not None)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "final", "run_id": run_id, "phase": phase, "reported_usd": reported,
                            "computed_usd": computed, "charged_usd": charged, "at": now()}) + "\n")  # fmt: skip
    return charged


# ---------------------------------------------------------------- ejecución


def snapshot(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): sha(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}


def computed_cost(result: dict) -> float | None:
    usage = result.get("modelUsage") or {}
    if not usage:
        return None
    total = 0.0
    for model, u in usage.items():
        price = next((v for k, v in PRICES.items() if model.startswith(k)), None)
        if price is None:
            return None
        total += (u.get("inputTokens", 0) * price["input"] + u.get("outputTokens", 0) * price["output"]
                  + u.get("cacheCreationInputTokens", 0) * price["cache_write_1h"]
                  + u.get("cacheReadInputTokens", 0) * price["cache_read"]) / 1e6  # fmt: skip
    return total


def parse_stream(text: str) -> dict:
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    result = next((e for e in reversed(events) if e.get("type") == "result"), {})
    tools = [b.get("name") for e in events if e.get("type") == "assistant"
             for b in (e.get("message") or {}).get("content", []) if isinstance(b, dict) and b.get("type") == "tool_use"]  # fmt: skip
    init = next((e for e in events if e.get("type") == "system" and e.get("subtype") == "init"), {})
    return {"result": result, "tool_calls": len(tools), "tool_names": sorted(set(tools)),
            "skills_seen": init.get("skills"), "model_seen": init.get("model"), "events": len(events)}  # fmt: skip


def verify_v2(cases_file: Path, case_id: str, network: Path, work: Path, run_json: Path) -> dict:
    args = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "-v", f"{EVAL / 'verify.py'}:/eval/verify.py:ro", "-v", f"{EVAL / 'reference.py'}:/eval/reference.py:ro",
            "-v", f"{cases_file}:/eval/cases.json:ro", "-v", f"{network}:/data/network.json:ro",
            "-v", f"{work}:/work:ro", "-v", f"{run_json}:/run/run.json:ro", EVAL_IMAGE,
            "python3", "/eval/verify.py", "--case", "/eval/cases.json", "--id", case_id, "--network",
            "/data/network.json", "--report", "/work/report.json", "--run", "/run/run.json", "--version", "2"]  # fmt: skip
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    if r.returncode != 0:
        return {"error": r.stderr.strip().splitlines()[-3:]}
    v = json.loads(r.stdout)
    failed = [c["check"] for c in v["checks"] if not c["pass"]]
    return {"strict_pass": v["pass"], "failed_checks": failed,
            "correct": not [c for c in failed if c != "writes_authorized"], "checks": v["checks"]}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--session-cap", type=float, required=True)
    ap.add_argument("--method", choices=["B0", "B1"])
    ap.add_argument("--split", choices=["dev", "holdout"])
    ap.add_argument("--case")
    ap.add_argument("--smoke", action="store_true", help="comprobación de autenticación y modelo")
    a = ap.parse_args()

    key = KEY_FILE.read_text(encoding="utf-8").strip()
    run_dir = RAW / "runs" / a.run_id
    if run_dir.exists():
        sys.exit(f"{run_dir.name} ya existe: no se repite")
    image_id = subprocess.run(["docker", "image", "inspect", "-f", "{{.Id}}", IMAGE], capture_output=True,
                              text=True, check=True).stdout.strip()  # fmt: skip
    work = run_dir / "work"
    work.mkdir(parents=True)
    case, network, cases_file = None, None, None
    if a.smoke:
        prompt = "Reply with exactly the word OK and nothing else. Do not use any tools."
    else:
        cases_file = EVAL / "cases" / f"{a.split}.json"
        case = next(c for c in json.loads(cases_file.read_text(encoding="utf-8"))["cases"] if c["id"] == a.case)
        network = ROOT / case["network"]["path"]
        assert sha(network.read_bytes()) == case["network"]["sha256"]
        shutil.copy(network, work / "network.json")
        prompt = case["request"]
    skills = None
    if a.method == "B1":
        skills = run_dir / "skills"
        shutil.copytree(TASK / "environment" / "skills", skills)

    reserve(a.run_id, a.phase, a.session_cap)
    before = snapshot(work)
    name = f"skillc-agent-{a.run_id.lower()}"
    cmd = ["docker", "run", "--rm", "-i", "--name", name, "--cpus", "1", "--memory", "4g", "--pids-limit", "512",
           "-e", "ANTHROPIC_API_KEY", "-e", "HOME=/agent-home", "-v", f"{work}:/root", "-w", "/root"]  # fmt: skip
    if skills:
        cmd += ["-v", f"{skills}:/agent-home/.claude/skills:ro"]
    cmd += [IMAGE, "claude", "-p", "--model", MODEL, "--effort", EFFORT, "--output-format", "stream-json",
            "--verbose", "--max-budget-usd", str(a.session_cap), "--dangerously-skip-permissions",
            "--strict-mcp-config", "--no-session-persistence", "--disallowed-tools", DISALLOWED]  # fmt: skip
    env = {**os.environ, "ANTHROPIC_API_KEY": key}
    started = now()
    t0 = time.perf_counter()
    timed_out = False
    try:
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, timeout=TIMEOUT_S)  # fmt: skip
        out, err, code = r.stdout, r.stderr, r.returncode
    except subprocess.TimeoutExpired as e:
        subprocess.run(["docker", "kill", name], capture_output=True)
        timed_out = True
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err, code = f"timeout tras {TIMEOUT_S} s", None
    wall = time.perf_counter() - t0
    out, err = out.replace(key, "[REDACTED]"), err.replace(key, "[REDACTED]")
    (run_dir / "stream.jsonl").write_text(out, encoding="utf-8")
    (run_dir / "stderr.txt").write_text(err, encoding="utf-8")
    for p in work.rglob("*"):  # el agente podría haber escrito la clave en un fichero
        if p.is_file() and key.encode() in p.read_bytes():
            p.write_bytes(p.read_bytes().replace(key.encode(), b"[REDACTED]"))

    s = parse_stream(out)
    res = s["result"]
    reported = res.get("total_cost_usd")
    computed = computed_cost(res)
    charged = close(a.run_id, a.phase, reported, computed)
    after = snapshot(work)
    written = sorted(k for k, v in after.items() if before.get(k) != v)
    deleted = sorted(k for k in before if k not in after)

    verdict = None
    if case is not None:
        run_json = run_dir / "verifier_run.json"
        run_json.write_text(json.dumps({"exit_code": 0 if code == 0 and not res.get("is_error") else 1,
                                        "written": written}))  # fmt: skip
        verdict = verify_v2(cases_file, case["id"], network, work, run_json)
        (run_dir / "verdict_v2.json").write_text(json.dumps(verdict, indent=1), encoding="utf-8")

    meta = {
        "run_id": a.run_id, "phase": a.phase, "method": a.method or "smoke", "split": a.split,
        "case": a.case, "started": started, "wall_seconds": round(wall, 2), "timed_out": timed_out,
        "exit_code": code, "result_subtype": res.get("subtype"), "is_error": res.get("is_error"),
        "num_turns": res.get("num_turns"), "duration_ms": res.get("duration_ms"),
        "duration_api_ms": res.get("duration_api_ms"), "usage": res.get("usage"),
        "model_usage": res.get("modelUsage"), "reported_cost_usd": reported, "computed_cost_usd": computed,
        "charged_usd": charged, "session_cap_usd": a.session_cap, "tool_calls": s["tool_calls"],
        "tool_names": s["tool_names"], "skills_seen": s["skills_seen"], "model_seen": s["model_seen"],
        "written": written, "deleted": deleted, "report_exists": (work / "report.json").is_file(),
        "verifier_v2": None if verdict is None else {k: v for k, v in verdict.items() if k != "checks"},
        "config": {"image": IMAGE, "image_id": image_id, "model": MODEL, "effort": EFFORT,
                   "claude_code": CLAUDE_VERSION, "disallowed_tools": DISALLOWED, "timeout_s": TIMEOUT_S,
                   "skills": bool(skills)},
        "phase_spent_usd": round(spent(a.phase), 4), "global_spent_usd": round(spent(), 4),
    }  # fmt: skip
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("run_id", "wall_seconds", "result_subtype", "num_turns", "tool_calls",
                                          "reported_cost_usd", "computed_cost_usd", "charged_usd", "verifier_v2",
                                          "written", "phase_spent_usd")}, ensure_ascii=False))  # fmt: skip


if __name__ == "__main__":
    main()
