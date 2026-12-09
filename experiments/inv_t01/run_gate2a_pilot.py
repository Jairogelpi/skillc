"""INV-T01 Puerta 2A — Piloto de brecha exploratorio (Teacher Sonnet 4.6 vs Student Haiku 4.5).

Condiciones estrictas:
- 6 ensayos reales (2 modelos × 3 tareas: financial-analysis-2, weighted-gdp-calculation-2,
  stock-data-visualization-2), SIN habilidades (No Skill).
- Paridad total: mismo contenedor Docker oficial, misma herramienta `run_bash`, mismos límites
  de turnos/tiempo y mismo prompt de sistema.
- Verificación oficial independiente: `/tests/` se copia al contenedor SOLO después de que el
  agente termine, ejecutando el `test.sh` oficial de SkillLearnBench.
- Tope duro pre-flight: $0.65 USD absolutos (contabilidad JSONL append-only por llamada).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
SLB_TASKS = BASE_DIR / "skilllearnbench" / "tasks"
LEDGER_PATH = BASE_DIR / "gate2a_ledger.jsonl"
RESULTS_PATH = BASE_DIR / "gate2a_results.json"

MAX_TOTAL_USD = 0.65
MAX_TURNS = 12
MAX_OUTPUT_TOKENS = 4096
BASH_TIMEOUT_SECS = 90
BASH_MAX_CHARS = 3500

# Tarifas oficiales Anthropic (USD por 1M tokens)
PRICING: dict[str, dict[str, float]] = {
    "claude-sonnet-4-6": {
        "input": 3.00,
        "cache_write": 3.75,
        "cache_read": 0.30,
        "output": 15.00,
        "per_trial_cap": 0.175,
    },
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
        "output": 5.00,
        "per_trial_cap": 0.045,
    },
}

TASKS = [
    {
        "task_id": "financial-analysis-2",
        "image": "inv-t01-fin2",
        "dir": SLB_TASKS / "financial-analysis" / "financial-analysis-2",
    },
    {
        "task_id": "weighted-gdp-calculation-2",
        "image": "inv-t01-gdp2",
        "dir": SLB_TASKS / "weighted-gdp-calculation" / "weighted-gdp-calculation-2",
    },
    {
        "task_id": "stock-data-visualization-2",
        "image": "inv-t01-viz2",
        "dir": SLB_TASKS / "stock-data-visualization" / "stock-data-visualization-2",
    },
]

SYSTEM_PROMPT = (
    "You are an autonomous software and data engineering agent working inside a Linux container "
    "with working directory /root. You have a single tool `run_bash` to inspect files, run Python "
    "or shell commands, and produce the exact requested artifacts. Be concise, verify your own "
    "outputs carefully before finishing, and stop as soon as all requirements are satisfied."
)

TOOLS = [
    {
        "name": "run_bash",
        "description": "Execute a bash command inside /root in the task container and return stdout/stderr and exit code.",
        "input_schema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "Bash command to execute in /root."}
            },
            "required": ["command"],
        },
    }
]


def calc_cost_usd(model: str, usage: dict[str, Any]) -> float:
    p = PRICING[model]
    in_tok = int(usage.get("input_tokens", 0))
    cw_tok = int(usage.get("cache_creation_input_tokens", 0))
    cr_tok = int(usage.get("cache_read_input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = (
        in_tok * p["input"]
        + cw_tok * p["cache_write"]
        + cr_tok * p["cache_read"]
        + out_tok * p["output"]
    ) / 1_000_000.0
    return round(cost, 6)


def estimate_preflight_usd(model: str, messages: list[dict[str, Any]], has_cache: bool) -> float:
    p = PRICING[model]
    raw_bytes = len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) + len(SYSTEM_PROMPT)
    est_in_tok = raw_bytes // 3 + 300
    # Con prompt caching en turnos > 1, el grueso es cache_read; usamos cota conservadora
    in_rate = p["cache_read"] * 2.0 if has_cache else p["cache_write"]
    # Estimación conservadora de salida (1500 tokens medios esperados por turno)
    est_out_tok = 1500
    return round((est_in_tok * in_rate + est_out_tok * p["output"]) / 1_000_000.0, 6)


def append_ledger(entry: dict[str, Any]) -> None:
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        f.flush()


def call_anthropic(
    api_key: str,
    model: str,
    messages: list[dict[str, Any]],
    budget: dict[str, float],
    trial_spent: float,
    task_id: str,
    turn: int,
) -> dict[str, Any]:
    est = estimate_preflight_usd(model, messages, has_cache=(turn > 1))
    trial_cap = PRICING[model]["per_trial_cap"]
    if budget["spent"] + est > MAX_TOTAL_USD:
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "model": model,
                "task": task_id,
                "turn": turn,
                "status": "blocked_global_preflight",
                "est_usd": est,
                "cumulative_usd": budget["spent"],
            }
        )
        raise RuntimeError(f"BLOCKED_GLOBAL_PREFLIGHT: spent={budget['spent']:.6f} + est={est:.6f} > {MAX_TOTAL_USD}")
    if trial_spent + est > trial_cap:
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "model": model,
                "task": task_id,
                "turn": turn,
                "status": "blocked_trial_preflight",
                "est_usd": est,
                "trial_spent": trial_spent,
                "trial_cap": trial_cap,
            }
        )
        raise RuntimeError(f"BLOCKED_TRIAL_PREFLIGHT: trial_spent={trial_spent:.6f} + est={est:.6f} > {trial_cap}")

    # Aplicar cache_control al último mensaje para activar Anthropic prompt caching
    cached_msgs = json.loads(json.dumps(messages))
    if cached_msgs:
        last_content = cached_msgs[-1]["content"]
        if isinstance(last_content, str):
            cached_msgs[-1]["content"] = [
                {"type": "text", "text": last_content, "cache_control": {"type": "ephemeral"}}
            ]
        elif isinstance(last_content, list) and last_content:
            last_content[-1]["cache_control"] = {"type": "ephemeral"}

    body = {
        "model": model,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "temperature": 0.0,
        "system": [
            {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}
        ],
        "tools": TOOLS,
        "messages": cached_msgs,
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            obj = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "model": model,
                "task": task_id,
                "turn": turn,
                "status": f"http_error_{e.code}",
                "error": err_body[:500],
                "cumulative_usd": budget["spent"],
            }
        )
        raise RuntimeError(f"HTTP {e.code}: {err_body[:400]}") from e

    usage = obj.get("usage", {})
    cost = calc_cost_usd(model, usage)
    budget["spent"] = round(budget["spent"] + cost, 6)
    append_ledger(
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "model": model,
            "task": task_id,
            "turn": turn,
            "status": "ok",
            "input_tokens": int(usage.get("input_tokens", 0)),
            "cache_creation_input_tokens": int(usage.get("cache_creation_input_tokens", 0)),
            "cache_read_input_tokens": int(usage.get("cache_read_input_tokens", 0)),
            "output_tokens": int(usage.get("output_tokens", 0)),
            "cost_usd": cost,
            "cumulative_usd": budget["spent"],
        }
    )
    obj["_cost_usd"] = cost
    return obj


def docker_bash(cid: str, command: str) -> str:
    try:
        proc = subprocess.run(
            ["docker", "exec", cid, "bash", "-lc", command],
            text=True,
            capture_output=True,
            timeout=BASH_TIMEOUT_SECS,
            encoding="utf-8",
            errors="replace",
        )
        combined = f"EXIT_CODE={proc.returncode}\n"
        if proc.stdout:
            combined += f"STDOUT:\n{proc.stdout}\n"
        if proc.stderr:
            combined += f"STDERR:\n{proc.stderr}\n"
    except subprocess.TimeoutExpired:
        combined = f"EXIT_CODE=124\nSTDERR:\nCommand timed out after {BASH_TIMEOUT_SECS}s\n"
    if len(combined) > BASH_MAX_CHARS:
        combined = combined[:BASH_MAX_CHARS] + "\n...[truncated]"
    return combined


def verify_container(cid: str, tests_dir: Path) -> dict[str, Any]:
    """Copia /tests SOLO después de terminar el agente y ejecuta test.sh oficial."""
    subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/logs/verifier"], check=True)
    subprocess.run(["docker", "cp", str(tests_dir), f"{cid}:/tests"], check=True)
    # Asegurar LF en test.sh por si git en Windows lo dejó con CRLF
    subprocess.run(
        ["docker", "exec", cid, "bash", "-lc", "sed -i 's/\\r$//' /tests/test.sh && chmod +x /tests/test.sh"],
        check=True,
    )
    ver_proc = subprocess.run(
        ["docker", "exec", cid, "bash", "/tests/test.sh"],
        text=True,
        capture_output=True,
        timeout=240,
        encoding="utf-8",
        errors="replace",
    )
    rew_proc = subprocess.run(
        ["docker", "exec", cid, "bash", "-lc", "cat /logs/verifier/reward.txt 2>/dev/null || echo 0"],
        text=True,
        capture_output=True,
        timeout=15,
    )
    reward = 1 if rew_proc.stdout.strip() == "1" else 0
    ctrf_proc = subprocess.run(
        ["docker", "exec", cid, "bash", "-lc", "cat /logs/verifier/ctrf.json 2>/dev/null || echo '{}'"],
        text=True,
        capture_output=True,
        timeout=15,
        encoding="utf-8",
        errors="replace",
    )
    ctrf_summary: dict[str, Any] = {}
    try:
        ctrf = json.loads(ctrf_proc.stdout)
        ctrf_summary = ctrf.get("results", {}).get("summary", {})
    except Exception:
        pass
    tail_out = (ver_proc.stdout + "\n" + ver_proc.stderr).strip()[-1200:]
    return {
        "reward": reward,
        "passed": reward == 1,
        "ctrf_summary": ctrf_summary,
        "verifier_tail": tail_out,
    }


def run_trial(api_key: str, model: str, task: dict[str, Any], budget: dict[str, float]) -> dict[str, Any]:
    task_id = task["task_id"]
    instruction = (task["dir"] / "instruction.md").read_text(encoding="utf-8")
    tests_dir = task["dir"] / "tests"

    cid = subprocess.check_output(
        ["docker", "run", "-d", "--rm", task["image"], "sleep", "1800"],
        text=True,
    ).strip()

    t0 = time.perf_counter()
    messages: list[dict[str, Any]] = [{"role": "user", "content": instruction}]
    trial_cost = 0.0
    totals = {"input_tokens": 0, "cache_creation": 0, "cache_read": 0, "output_tokens": 0}
    turns_used = 0
    stop_reason = "unknown"
    error_note = None

    try:
        for turn in range(1, MAX_TURNS + 1):
            turns_used = turn
            try:
                resp = call_anthropic(api_key, model, messages, budget, trial_cost, task_id, turn)
            except RuntimeError as exc:
                stop_reason = "budget_or_api_stop"
                error_note = str(exc)
                break

            u = resp.get("usage", {})
            totals["input_tokens"] += int(u.get("input_tokens", 0))
            totals["cache_creation"] += int(u.get("cache_creation_input_tokens", 0))
            totals["cache_read"] += int(u.get("cache_read_input_tokens", 0))
            totals["output_tokens"] += int(u.get("output_tokens", 0))
            trial_cost = round(trial_cost + resp["_cost_usd"], 6)

            content = resp.get("content", [])
            messages.append({"role": "assistant", "content": content})
            tool_uses = [c for c in content if c.get("type") == "tool_use"]
            if not tool_uses:
                stop_reason = resp.get("stop_reason", "end_turn")
                break

            tool_results = []
            for tu in tool_uses:
                cmd = str(tu.get("input", {}).get("command", ""))
                out = docker_bash(cid, cmd)
                tool_results.append(
                    {"type": "tool_result", "tool_use_id": tu["id"], "content": out}
                )
            messages.append({"role": "user", "content": tool_results})
        else:
            stop_reason = "max_turns_reached"

        agent_latency_s = round(time.perf_counter() - t0, 2)
        ver = verify_container(cid, tests_dir)
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)

    result = {
        "model": model,
        "task_id": task_id,
        "passed": ver["passed"],
        "reward": ver["reward"],
        "ctrf_summary": ver["ctrf_summary"],
        "turns_used": turns_used,
        "stop_reason": stop_reason,
        "error_note": error_note,
        "tokens": totals,
        "cost_usd": trial_cost,
        "agent_latency_s": agent_latency_s,
        "verifier_tail": ver["verifier_tail"],
    }
    print(
        f"  [{model}] {task_id}: {'PASS' if result['passed'] else 'FAIL'} | "
        f"turns={turns_used} | cost=${trial_cost:.5f} | cum=${budget['spent']:.5f} | "
        f"lat={agent_latency_s}s | stop={stop_reason}",
        flush=True,
    )
    return result


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ERROR: ANTHROPIC_API_KEY no definida", file=sys.stderr)
        sys.exit(2)

    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()

    budget = {"spent": 0.0}
    trials: list[dict[str, Any]] = []

    print(f"=== INV-T01 Puerta 2A: 6 ensayos (tope duro ${MAX_TOTAL_USD:.2f} USD) ===", flush=True)
    # Ejecutar primero Haiku (barato) y luego Sonnet para garantizar presupuesto en ambos
    for model in ("claude-haiku-4-5-20251001", "claude-sonnet-4-6"):
        for task in TASKS:
            trials.append(run_trial(api_key, model, task, budget))

    haiku_pass = sum(1 for t in trials if t["model"] == "claude-haiku-4-5-20251001" and t["passed"])
    sonnet_pass = sum(1 for t in trials if t["model"] == "claude-sonnet-4-6" and t["passed"])
    haiku_cost = round(sum(t["cost_usd"] for t in trials if t["model"] == "claude-haiku-4-5-20251001"), 6)
    sonnet_cost = round(sum(t["cost_usd"] for t in trials if t["model"] == "claude-sonnet-4-6"), 6)
    signal_go = (sonnet_pass >= 2) and ((sonnet_pass - haiku_pass) >= 1)

    report = {
        "phase": "INV-T01-Gate-2A",
        "max_budget_usd": MAX_TOTAL_USD,
        "total_spent_usd": budget["spent"],
        "teacher_model": "claude-sonnet-4-6",
        "student_model": "claude-haiku-4-5-20251001",
        "summary": {
            "teacher_passed": sonnet_pass,
            "student_passed": haiku_pass,
            "net_advantage": sonnet_pass - haiku_pass,
            "teacher_cost_usd": sonnet_cost,
            "student_cost_usd": haiku_cost,
            "exploratory_signal_go": signal_go,
        },
        "trials": trials,
    }
    RESULTS_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=" * 72, flush=True)
    print(
        f"FIN PUERTA 2A: Teacher(Sonnet 4.6)={sonnet_pass}/3 (${sonnet_cost:.5f}) | "
        f"Student(Haiku 4.5)={haiku_pass}/3 (${haiku_cost:.5f}) | "
        f"Total=${budget['spent']:.5f}/${MAX_TOTAL_USD:.2f} | Señal GO={signal_go}",
        flush=True,
    )


if __name__ == "__main__":
    main()
