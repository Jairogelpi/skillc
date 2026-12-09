"""INV-T01-V1 — Demostración vertical mínima en `stock-data-visualization`.

Reglas prerregistradas:
- Fase 1A: Teacher (Claude Sonnet 4.6) + `human_authored/d3-visualization` en `stock-data-visualization-1`.
  Si falla el verificador oficial (`reward != 1`), el experimento se detiene inmediatamente.
- Fase 1B: Desde esa MISMA experiencia verificada, el Teacher sintetiza con presupuesto equivalente:
  * Brazo A (Herramientas directas fuertes): `direct_tools.py` + `direct_tools_catalog.json` (JSON Schema estilo MCP)
  * Brazo B (skillc): `x1_viz_builder.py` + `skillc_contract_verifier.py` (verificador visual Playwright sin /tests/)
- Fase 2 (Teacher 100 % desconectado, 0 llamadas a Sonnet 4.6) sobre 3 instancias reservadas nuevas
  (`stock-data-visualization-3` TSV, `-4` 8 distractores, `-5` prompt reformulado; `-2` excluida):
  * Ref: Haiku 4.5 + `human_authored` textual
  * Brazo A: Haiku 4.5 + Herramientas directas fuertes (catálogo compacto + JSON Schema + verificación + recuperación)
  * Brazo B: Haiku 4.5 + skillc (X1 determinista -> verificador automático de contrato -> escalado localizado a Haiku)
- Pre-flight conservador garantizado: `1 byte/token + 512`, `rate_cache_write` + `max_output_tokens * rate_output`,
  sin asumir descuentos de caché. Tope duro global absoluto: $1.30 USD.
- Ledger nuevo `vertical_viz_ledger.jsonl` (`gate2a_ledger.jsonl` intacto).
- Preservación completa de trazas, HTML/JS/CSS funcionales, `ctrf.json` y capturas `visualization.png`.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
SLB_ROOT = BASE_DIR / "skilllearnbench"
SLB_TASKS = SLB_ROOT / "tasks" / "stock-data-visualization"
HUMAN_SKILL_DIR = SLB_ROOT / "skills" / "human_authored" / "stock-data-visualization" / "d3-visualization"
LEDGER_PATH = BASE_DIR / "vertical_viz_ledger.jsonl"
ARTIFACTS_DIR = BASE_DIR / "vertical_viz_artifacts"
RESULTS_PATH = BASE_DIR / "vertical_viz_results.json"

MAX_TOTAL_USD = 1.30
TEACHER_MODEL = "claude-sonnet-4-6"
STUDENT_MODEL = "claude-haiku-4-5-20251001"
BASH_TIMEOUT_SECS = 90
BASH_MAX_CHARS = 3000

PRICING: dict[str, dict[str, float]] = {
    TEACHER_MODEL: {"input": 3.00, "cache_write": 3.75, "cache_read": 0.30, "output": 15.00},
    STUDENT_MODEL: {"input": 1.00, "cache_write": 1.25, "cache_read": 0.10, "output": 5.00},
}

SYSTEM_PROMPT = (
    "You are an autonomous software and data visualization agent working inside a Linux container "
    "with working directory /root. You have a single tool `run_bash` to inspect files, run Python "
    "or shell commands, test web apps with Playwright, and produce the exact requested artifacts. "
    "Be concise and stop as soon as all requirements are verified."
)

TOOLS = [
    {
        "name": "run_bash",
        "description": "Execute a bash command inside /root in the container and return stdout/stderr and exit code.",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    }
]


def calc_cost_usd(model: str, usage: dict[str, Any]) -> float:
    p = PRICING[model]
    cost = (
        int(usage.get("input_tokens", 0)) * p["input"]
        + int(usage.get("cache_creation_input_tokens", 0)) * p["cache_write"]
        + int(usage.get("cache_read_input_tokens", 0)) * p["cache_read"]
        + int(usage.get("output_tokens", 0)) * p["output"]
    ) / 1_000_000.0
    return round(cost, 6)


def estimate_preflight_usd_strict(
    model: str,
    system: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    max_output_tokens: int,
) -> float:
    """Cota conservadora garantizada (1 byte/token + 512, sin descuentos de caché)."""
    p = PRICING[model]
    raw_bytes = (
        len(system.encode("utf-8"))
        + len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
        + (len(json.dumps(tools, ensure_ascii=False).encode("utf-8")) if tools else 0)
    )
    est_in_tok = raw_bytes + 512
    return round((est_in_tok * p["cache_write"] + max_output_tokens * p["output"]) / 1_000_000.0, 6)


def append_ledger(entry: dict[str, Any]) -> None:
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        f.flush()


def call_anthropic(
    api_key: str,
    model: str,
    system: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    max_output_tokens: int,
    budget: dict[str, Any],
    phase: str,
    phase_cap: float,
    label: str,
    turn: int,
) -> dict[str, Any]:
    if phase.startswith("phase2") and model == TEACHER_MODEL:
        raise RuntimeError("VIOLACION_PROTOCOLO: intento de llamar al Teacher en Fase 2")

    est = estimate_preflight_usd_strict(model, system, messages, tools, max_output_tokens)
    phase_spent = budget["by_phase"].get(phase, 0.0)
    if budget["spent"] + est > MAX_TOTAL_USD:
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "phase": phase,
                "label": label,
                "model": model,
                "turn": turn,
                "status": "blocked_global_preflight",
                "est_usd": est,
                "cumulative_usd": budget["spent"],
            }
        )
        raise RuntimeError(f"BLOCKED_GLOBAL_PREFLIGHT: spent={budget['spent']:.6f} + est={est:.6f} > {MAX_TOTAL_USD}")
    if phase_spent + est > phase_cap:
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "phase": phase,
                "label": label,
                "model": model,
                "turn": turn,
                "status": "blocked_phase_preflight",
                "est_usd": est,
                "phase_spent": phase_spent,
                "phase_cap": phase_cap,
            }
        )
        raise RuntimeError(f"BLOCKED_PHASE_PREFLIGHT({phase}): phase_spent={phase_spent:.6f} + est={est:.6f} > {phase_cap}")

    cached_msgs = json.loads(json.dumps(messages))
    if cached_msgs:
        last_content = cached_msgs[-1]["content"]
        if isinstance(last_content, str):
            cached_msgs[-1]["content"] = [
                {"type": "text", "text": last_content, "cache_control": {"type": "ephemeral"}}
            ]
        elif isinstance(last_content, list) and last_content:
            last_content[-1]["cache_control"] = {"type": "ephemeral"}

    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max_output_tokens,
        "temperature": 0.0,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": cached_msgs,
    }
    if tools:
        body["tools"] = tools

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
        with urllib.request.urlopen(req, timeout=150) as resp:
            obj = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        append_ledger(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "phase": phase,
                "label": label,
                "model": model,
                "turn": turn,
                "status": f"http_error_{e.code}",
                "error": err_body[:400],
                "cumulative_usd": budget["spent"],
            }
        )
        raise RuntimeError(f"HTTP {e.code}: {err_body[:300]}") from e

    usage = obj.get("usage", {})
    cost = calc_cost_usd(model, usage)
    budget["spent"] = round(budget["spent"] + cost, 6)
    budget["by_phase"][phase] = round(phase_spent + cost, 6)
    if phase.startswith("phase2") and model == TEACHER_MODEL:
        budget["teacher_calls_phase2"] += 1

    append_ledger(
        {
            "ts": datetime.now(timezone.utc).isoformat(),
            "phase": phase,
            "label": label,
            "model": model,
            "turn": turn,
            "status": "ok",
            "input_tokens": int(usage.get("input_tokens", 0)),
            "cache_creation_input_tokens": int(usage.get("cache_creation_input_tokens", 0)),
            "cache_read_input_tokens": int(usage.get("cache_read_input_tokens", 0)),
            "output_tokens": int(usage.get("output_tokens", 0)),
            "cost_usd": cost,
            "phase_cumulative_usd": budget["by_phase"][phase],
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


def verify_and_collect(cid: str, inst_num: int, out_art_dir: Path) -> dict[str, Any]:
    """Ejecuta el verificador oficial de SkillLearnBench y guarda output + capturas + ctrf."""
    tests_dir = SLB_TASKS / f"stock-data-visualization-{inst_num}" / "tests"
    out_art_dir.mkdir(parents=True, exist_ok=True)
    # Copiar /root/output si existe (excluyendo indiv-stock para ligereza si es grande; guardamos HTML/JS/CSS)
    out_copy = out_art_dir / "output"
    if out_copy.exists():
        shutil.rmtree(out_copy)
    subprocess.run(["docker", "cp", f"{cid}:/root/output", str(out_copy)], capture_output=True)

    # Ahora copiar /tests oficial y ejecutar test.sh
    subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/logs/verifier"], check=True)
    subprocess.run(["docker", "cp", str(tests_dir), f"{cid}:/tests"], check=True)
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
    ver_dir = out_art_dir / "verifier"
    if ver_dir.exists():
        shutil.rmtree(ver_dir)
    subprocess.run(["docker", "cp", f"{cid}:/logs/verifier", str(ver_dir)], capture_output=True)

    reward_file = ver_dir / "reward.txt"
    reward = 1 if reward_file.exists() and reward_file.read_text(encoding="utf-8").strip() == "1" else 0
    ctrf_summary: dict[str, Any] = {}
    ctrf_file = ver_dir / "ctrf.json"
    if ctrf_file.exists():
        try:
            ctrf = json.loads(ctrf_file.read_text(encoding="utf-8"))
            ctrf_summary = ctrf.get("results", {}).get("summary", {})
        except Exception:
            pass
    tail_out = (ver_proc.stdout + "\n" + ver_proc.stderr).strip()[-1500:]
    return {
        "reward": reward,
        "passed": reward == 1,
        "ctrf_summary": ctrf_summary,
        "has_screenshot": (ver_dir / "visualization.png").exists(),
        "verifier_tail": tail_out,
    }


def run_agent_loop(
    api_key: str,
    cid: str,
    model: str,
    user_prompt: str,
    max_turns: int,
    max_output_tokens: int,
    budget: dict[str, Any],
    phase: str,
    phase_cap: float,
    label: str,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
    cost_usd = 0.0
    totals = {"input_tokens": 0, "cache_creation": 0, "cache_read": 0, "output_tokens": 0}
    turns = 0
    stop_reason = "unknown"
    error_note = None

    for turn in range(1, max_turns + 1):
        turns = turn
        try:
            resp = call_anthropic(
                api_key, model, SYSTEM_PROMPT, messages, TOOLS, max_output_tokens,
                budget, phase, phase_cap, label, turn
            )
        except RuntimeError as exc:
            stop_reason = "budget_or_api_stop"
            error_note = str(exc)
            break

        u = resp.get("usage", {})
        totals["input_tokens"] += int(u.get("input_tokens", 0))
        totals["cache_creation"] += int(u.get("cache_creation_input_tokens", 0))
        totals["cache_read"] += int(u.get("cache_read_input_tokens", 0))
        totals["output_tokens"] += int(u.get("output_tokens", 0))
        cost_usd = round(cost_usd + resp["_cost_usd"], 6)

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
            tool_results.append({"type": "tool_result", "tool_use_id": tu["id"], "content": out})
        messages.append({"role": "user", "content": tool_results})
    else:
        stop_reason = "max_turns_reached"

    return {
        "turns": turns,
        "stop_reason": stop_reason,
        "error_note": error_note,
        "tokens": totals,
        "cost_usd": cost_usd,
        "latency_s": round(time.perf_counter() - t0, 2),
        "messages": messages,
    }


def extract_json_block(text: str) -> dict[str, Any]:
    s = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", s, re.S)
    if m:
        s = m.group(1)
    else:
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end != -1:
            s = s[start : end + 1]
    return json.loads(s)


def run_extraction_call(
    api_key: str,
    prompt: str,
    budget: dict[str, Any],
    phase_cap: float,
    label: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    resp = call_anthropic(
        api_key=api_key,
        model=TEACHER_MODEL,
        system=(
            "You are a senior software engineer extracting reusable, well-tested Python tools from a "
            "verified reference execution. Return ONLY a valid JSON object matching the requested keys."
        ),
        messages=[{"role": "user", "content": prompt}],
        tools=None,
        max_output_tokens=6000,
        budget=budget,
        phase="phase1b_extract",
        phase_cap=phase_cap,
        label=label,
        turn=1,
    )
    text = "".join(c.get("text", "") for c in resp.get("content", []) if c.get("type") == "text")
    parsed = extract_json_block(text)
    meta = {
        "cost_usd": resp["_cost_usd"],
        "usage": resp.get("usage", {}),
        "raw_len": len(text),
    }
    return parsed, meta


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("ERROR: ANTHROPIC_API_KEY no definida", file=sys.stderr)
        sys.exit(2)

    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()
    if ARTIFACTS_DIR.exists():
        shutil.rmtree(ARTIFACTS_DIR)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    budget: dict[str, Any] = {"spent": 0.0, "by_phase": {}, "teacher_calls_phase2": 0}
    skill_md = (HUMAN_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")

    # =========================================================================
    # FASE 1A: Teacher (Sonnet 4.6) + human_authored en stock-data-visualization-1
    # =========================================================================
    print("=== FASE 1A: Teacher (Sonnet 4.6) + human_authored en inst-1 ===", flush=True)
    inst1_instr = (SLB_TASKS / "stock-data-visualization-1" / "instruction.md").read_text(encoding="utf-8")
    cid = subprocess.check_output(["docker", "run", "-d", "--rm", "inv-t01-viz1", "sleep", "1800"], text=True).strip()
    try:
        subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/root/.claude/skills"], check=True)
        subprocess.run(["docker", "cp", str(HUMAN_SKILL_DIR), f"{cid}:/root/.claude/skills/d3-visualization"], check=True)
        teacher_prompt = (
            "An expert reference skill is available at `/root/.claude/skills/d3-visualization/` "
            "(containing `SKILL.md` and helper scripts in `scripts/`). Read `SKILL.md` and relevant scripts first, "
            "then solve the task below and verify your generated web app with Playwright before finishing.\n\n"
            f"{inst1_instr}"
        )
        t_run = run_agent_loop(
            api_key, cid, TEACHER_MODEL, teacher_prompt,
            max_turns=15, max_output_tokens=4096,
            budget=budget, phase="phase1a_teacher", phase_cap=0.40, label="teacher_inst1"
        )
        t_art = ARTIFACTS_DIR / "teacher" / "inst-1"
        t_ver = verify_and_collect(cid, 1, t_art)
        (t_art / "trace.json").write_text(json.dumps(t_run, indent=2, ensure_ascii=False), encoding="utf-8")
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True)

    print(
        f"  Teacher inst-1: {'PASS' if t_ver['passed'] else 'FAIL'} | sub={t_ver['ctrf_summary']} | "
        f"turns={t_run['turns']} | cost=${t_run['cost_usd']:.5f} | cum=${budget['spent']:.5f}",
        flush=True,
    )

    if not t_ver["passed"]:
        report = {
            "phase": "INV-T01-Vertical-StockViz",
            "status": "STOPPED_TEACHER_FAILED_INST1",
            "total_spent_usd": budget["spent"],
            "teacher_inst1": {"run": {k: v for k, v in t_run.items() if k != "messages"}, "verifier": t_ver},
        }
        RESULTS_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("PARADA TEMPRANA: Teacher falló en inst-1. No se ejecuta Fase 1B ni Fase 2.", flush=True)
        return

    # Leer artefactos verificados del Teacher en inst-1 (MISMA experiencia para Brazo A y Brazo B)
    t_out_dir = t_art / "output"
    ref_html = (t_out_dir / "index.html").read_text(encoding="utf-8", errors="replace") if (t_out_dir / "index.html").exists() else ""
    ref_js = (t_out_dir / "js" / "visualization.js").read_text(encoding="utf-8", errors="replace") if (t_out_dir / "js" / "visualization.js").exists() else ""
    ref_css = (t_out_dir / "css" / "style.css").read_text(encoding="utf-8", errors="replace") if (t_out_dir / "css" / "style.css").exists() else ""
    common_exp = (
        f"=== EXPERT SKILL.md ===\n{skill_md[:4500]}\n\n"
        f"=== VERIFIED inst-1 index.html ===\n{ref_html[:4000]}\n\n"
        f"=== VERIFIED inst-1 js/visualization.js ===\n{ref_js[:7500]}\n\n"
        f"=== VERIFIED inst-1 css/style.css ===\n{ref_css[:2500]}\n"
    )

    # =========================================================================
    # FASE 1B: Extracción simétrica (Brazo A herramientas directas vs Brazo B skillc)
    # =========================================================================
    print("=== FASE 1B: Extracción simétrica Brazo A y Brazo B ===", flush=True)
    prompt_a = (
        "From the verified reference execution of `stock-data-visualization-1` below, create a STRONG, "
        "modular, reusable Python toolset (`direct_tools.py`) and a compact MCP-style JSON Schema catalog "
        "(`direct_tools_catalog.json`) so a smaller agent (Haiku) can solve NEW stock-data-visualization "
        "instances (which may use CSV, TSV, or JSON description files, extra distractor files in indiv-stock, "
        "or reworded prompts). Include:\n"
        "1) `build_app(data_dir, output_dir)` CLI/function that copies data, ensures d3.v6.min.js is present "
        "(copying or downloading if needed), parses stock-descriptions regardless of extension/delimiter, and writes "
        "index.html, js/visualization.js, css/style.css matching all requirements (no extra SVG circles, div legend, "
        "no ETF tooltips, linked click highlight, readable market cap).\n"
        "2) `verify_app(data_dir, output_dir)` using Playwright to check rendered bubbles, table rows, legend, "
        "tooltips (non-ETF vs ETF), and click linking, returning JSON `{ok, failures}`.\n"
        "Return ONLY JSON with keys: `direct_tools_py` (string) and `catalog_json` (object).\n\n"
        f"{common_exp}"
    )
    ext_a, meta_a = run_extraction_call(api_key, prompt_a, budget, phase_cap=0.35, label="extract_arm_a")
    arm_a_pkg = ARTIFACTS_DIR / "extracted_arm_a"
    arm_a_pkg.mkdir(parents=True, exist_ok=True)
    (arm_a_pkg / "direct_tools.py").write_text(ext_a["direct_tools_py"], encoding="utf-8")
    (arm_a_pkg / "direct_tools_catalog.json").write_text(
        json.dumps(ext_a["catalog_json"], indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"  Extracción Brazo A OK | cost=${meta_a['cost_usd']:.5f} | cum=${budget['spent']:.5f}", flush=True)

    prompt_b = (
        "From the EXACT SAME verified reference execution of `stock-data-visualization-1` below, create a "
        "`skillc` capability package consisting of TWO standalone Python 3 scripts:\n"
        "1) `x1_viz_builder.py` (CLI `--data-dir <dir> --output-dir <dir>`): deterministic parameterized X1 executor "
        "that auto-detects stock-descriptions.{csv,tsv,json}, filters to valid stock records, copies data & d3.v6.min.js, "
        "and generates `/root/output/{index.html, js/visualization.js, css/style.css}` satisfying all SKILL.md rules.\n"
        "2) `skillc_contract_verifier.py` (CLI `--data-dir <dir> --output-dir <dir>`): Playwright visual contract "
        "verifier (derived ONLY from SKILL.md and inst-1) that starts a local HTTP server, opens index.html in Chromium, "
        "checks: zero JS console/page errors, exact `<circle>` count == stock rows, legend is a `<div>` with all sectors, "
        "table has all rows with formatted market cap, hover shows tooltip for non-ETF and hides tooltip for ETF, and "
        "clicking a bubble highlights its table row & vice versa. Prints ONLY JSON `{ok: bool, failures: [str]}` and exits 0 if ok else 1.\n"
        "Return ONLY JSON with keys: `x1_viz_builder_py` (string) and `skillc_contract_verifier_py` (string).\n\n"
        f"{common_exp}"
    )
    ext_b, meta_b = run_extraction_call(api_key, prompt_b, budget, phase_cap=0.35, label="extract_arm_b")
    arm_b_pkg = ARTIFACTS_DIR / "extracted_arm_b"
    arm_b_pkg.mkdir(parents=True, exist_ok=True)
    (arm_b_pkg / "x1_viz_builder.py").write_text(ext_b["x1_viz_builder_py"], encoding="utf-8")
    (arm_b_pkg / "skillc_contract_verifier.py").write_text(ext_b["skillc_contract_verifier_py"], encoding="utf-8")
    print(f"  Extracción Brazo B OK | cost=${meta_b['cost_usd']:.5f} | cum=${budget['spent']:.5f}", flush=True)

    # =========================================================================
    # FASE 2: Evaluación del Student (Haiku 4.5, Teacher 100 % desconectado)
    #         sobre inst-3 (TSV), inst-4 (8 distractores), inst-5 (reformulado)
    # =========================================================================
    eval_instances = [3, 4, 5]
    results_phase2: dict[str, list[dict[str, Any]]] = {"ref_human_text": [], "arm_a_direct_tools": [], "arm_b_skillc": []}

    # --- 2A: Referencia Haiku + human_authored textual ---
    print("=== FASE 2A: Ref Haiku 4.5 + human_authored textual (inst-3,4,5) ===", flush=True)
    for k in eval_instances:
        instr = (SLB_TASKS / f"stock-data-visualization-{k}" / "instruction.md").read_text(encoding="utf-8")
        cid = subprocess.check_output(["docker", "run", "-d", "--rm", f"inv-t01-viz{k}", "sleep", "1800"], text=True).strip()
        try:
            subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/root/.claude/skills"], check=True)
            subprocess.run(["docker", "cp", str(HUMAN_SKILL_DIR), f"{cid}:/root/.claude/skills/d3-visualization"], check=True)
            prompt = (
                "An expert skill is installed at `/root/.claude/skills/d3-visualization/` (`SKILL.md` and `scripts/`). "
                "Read it and solve the task below, verifying your web app with Playwright before finishing.\n\n"
                f"{instr}"
            )
            run = run_agent_loop(
                api_key, cid, STUDENT_MODEL, prompt,
                max_turns=12, max_output_tokens=4096,
                budget=budget, phase="phase2a_ref", phase_cap=0.25, label=f"ref_inst{k}"
            )
            art_dir = ARTIFACTS_DIR / "ref_human_text" / f"inst-{k}"
            ver = verify_and_collect(cid, k, art_dir)
            (art_dir / "trace.json").write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
        finally:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)
        entry = {
            "instance": f"stock-data-visualization-{k}",
            "passed": ver["passed"],
            "ctrf_summary": ver["ctrf_summary"],
            "turns": run["turns"],
            "cost_usd": run["cost_usd"],
            "tokens": run["tokens"],
            "latency_s": run["latency_s"],
            "stop_reason": run["stop_reason"],
            "has_screenshot": ver["has_screenshot"],
        }
        results_phase2["ref_human_text"].append(entry)
        print(f"  [Ref] inst-{k}: {'PASS' if ver['passed'] else 'FAIL'} | sub={ver['ctrf_summary']} | cost=${run['cost_usd']:.5f} | cum=${budget['spent']:.5f}", flush=True)

    # --- 2B: Brazo A (Haiku + Herramientas directas fuertes con catálogo compacto + JSON Schema) ---
    print("=== FASE 2B: Brazo A Haiku 4.5 + Herramientas directas fuertes (inst-3,4,5) ===", flush=True)
    catalog_str = (arm_a_pkg / "direct_tools_catalog.json").read_text(encoding="utf-8")
    for k in eval_instances:
        instr = (SLB_TASKS / f"stock-data-visualization-{k}" / "instruction.md").read_text(encoding="utf-8")
        cid = subprocess.check_output(["docker", "run", "-d", "--rm", f"inv-t01-viz{k}", "sleep", "1800"], text=True).strip()
        try:
            subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/root/tools"], check=True)
            subprocess.run(["docker", "cp", str(arm_a_pkg / "direct_tools.py"), f"{cid}:/root/tools/direct_tools.py"], check=True)
            subprocess.run(["docker", "cp", str(arm_a_pkg / "direct_tools_catalog.json"), f"{cid}:/root/tools/direct_tools_catalog.json"], check=True)
            prompt = (
                "You have reusable Python tools pre-installed at `/root/tools/direct_tools.py` described by this "
                "compact JSON Schema catalog:\n"
                f"```json\n{catalog_str[:2500]}\n```\n"
                "Use these tools (and verify/fix any issues if the input format or data differs) to solve the task below.\n\n"
                f"{instr}"
            )
            run = run_agent_loop(
                api_key, cid, STUDENT_MODEL, prompt,
                max_turns=10, max_output_tokens=4096,
                budget=budget, phase="phase2b_arm_a", phase_cap=0.20, label=f"arm_a_inst{k}"
            )
            art_dir = ARTIFACTS_DIR / "arm_a_direct_tools" / f"inst-{k}"
            ver = verify_and_collect(cid, k, art_dir)
            (art_dir / "trace.json").write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")
        finally:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)
        entry = {
            "instance": f"stock-data-visualization-{k}",
            "passed": ver["passed"],
            "ctrf_summary": ver["ctrf_summary"],
            "turns": run["turns"],
            "cost_usd": run["cost_usd"],
            "tokens": run["tokens"],
            "latency_s": run["latency_s"],
            "stop_reason": run["stop_reason"],
            "has_screenshot": ver["has_screenshot"],
        }
        results_phase2["arm_a_direct_tools"].append(entry)
        print(f"  [Brazo A] inst-{k}: {'PASS' if ver['passed'] else 'FAIL'} | sub={ver['ctrf_summary']} | cost=${run['cost_usd']:.5f} | cum=${budget['spent']:.5f}", flush=True)

    # --- 2C: Brazo B (skillc: X1 determinista + verificador contrato visual -> escalado localizado Haiku) ---
    print("=== FASE 2C: Brazo B skillc (X1 + verificador contrato -> cascada Haiku, inst-3,4,5) ===", flush=True)
    for k in eval_instances:
        instr = (SLB_TASKS / f"stock-data-visualization-{k}" / "instruction.md").read_text(encoding="utf-8")
        cid = subprocess.check_output(["docker", "run", "-d", "--rm", f"inv-t01-viz{k}", "sleep", "1800"], text=True).strip()
        t0 = time.perf_counter()
        escalated = False
        esc_run: dict[str, Any] | None = None
        try:
            subprocess.run(["docker", "exec", cid, "mkdir", "-p", "/root/skillc_pkg"], check=True)
            subprocess.run(["docker", "cp", str(arm_b_pkg / "x1_viz_builder.py"), f"{cid}:/root/skillc_pkg/x1_viz_builder.py"], check=True)
            subprocess.run(["docker", "cp", str(arm_b_pkg / "skillc_contract_verifier.py"), f"{cid}:/root/skillc_pkg/skillc_contract_verifier.py"], check=True)

            # 1) Ejecución determinista X1 (0 tokens)
            x1_out = docker_bash(cid, "python3 /root/skillc_pkg/x1_viz_builder.py --data-dir /root/data --output-dir /root/output")
            x1_ok = "EXIT_CODE=0" in x1_out

            # 2) Verificación automática de contrato visual (0 tokens, sin /tests/)
            cv_out = ""
            contract_ok = False
            if x1_ok:
                cv_out = docker_bash(cid, "python3 /root/skillc_pkg/skillc_contract_verifier.py --data-dir /root/data --output-dir /root/output")
                contract_ok = "EXIT_CODE=0" in cv_out

            # 3) Escalado localizado a Haiku SOLO si X1 o el contrato visual fallaron
            if not (x1_ok and contract_ok):
                escalated = True
                diag = f"X1_OUTPUT:\n{x1_out[:1200]}\n\nCONTRACT_VERIFIER_OUTPUT:\n{cv_out[:1200]}"
                prompt = (
                    "The deterministic X1 builder (`/root/skillc_pkg/x1_viz_builder.py`) or the visual contract "
                    "verifier (`/root/skillc_pkg/skillc_contract_verifier.py`) reported a localized failure:\n"
                    f"```\n{diag}\n```\n"
                    "Fix ONLY the failing parts in `/root/output` (or run/patch the builder) so all requirements "
                    "below pass and `python3 /root/skillc_pkg/skillc_contract_verifier.py --data-dir /root/data --output-dir /root/output` "
                    "exits 0.\n\n"
                    f"{instr}"
                )
                esc_run = run_agent_loop(
                    api_key, cid, STUDENT_MODEL, prompt,
                    max_turns=8, max_output_tokens=4096,
                    budget=budget, phase="phase2c_arm_b", phase_cap=0.15, label=f"arm_b_esc_inst{k}"
                )

            total_lat = round(time.perf_counter() - t0, 2)
            art_dir = ARTIFACTS_DIR / "arm_b_skillc" / f"inst-{k}"
            ver = verify_and_collect(cid, k, art_dir)
            trace_obj = {
                "x1_ok": x1_ok,
                "contract_ok_initial": contract_ok,
                "escalated_to_haiku": escalated,
                "x1_output": x1_out,
                "contract_verifier_output": cv_out,
                "escalation_run": esc_run,
            }
            (art_dir / "trace.json").write_text(json.dumps(trace_obj, indent=2, ensure_ascii=False), encoding="utf-8")
        finally:
            subprocess.run(["docker", "rm", "-f", cid], capture_output=True)

        cost_b = esc_run["cost_usd"] if esc_run else 0.0
        tok_b = esc_run["tokens"] if esc_run else {"input_tokens": 0, "cache_creation": 0, "cache_read": 0, "output_tokens": 0}
        turns_b = esc_run["turns"] if esc_run else 0
        entry = {
            "instance": f"stock-data-visualization-{k}",
            "passed": ver["passed"],
            "ctrf_summary": ver["ctrf_summary"],
            "x1_ok_initial": x1_ok,
            "contract_ok_initial": contract_ok,
            "escalated_to_haiku": escalated,
            "turns": turns_b,
            "cost_usd": cost_b,
            "tokens": tok_b,
            "latency_s": total_lat,
            "has_screenshot": ver["has_screenshot"],
        }
        results_phase2["arm_b_skillc"].append(entry)
        print(
            f"  [Brazo B skillc] inst-{k}: {'PASS' if ver['passed'] else 'FAIL'} | sub={ver['ctrf_summary']} | "
            f"esc={escalated} | cost=${cost_b:.5f} | cum=${budget['spent']:.5f}",
            flush=True,
        )

    # Resumen final y evaluación del criterio GO prerregistrado
    p_ref = sum(1 for r in results_phase2["ref_human_text"] if r["passed"])
    p_a = sum(1 for r in results_phase2["arm_a_direct_tools"] if r["passed"])
    p_b = sum(1 for r in results_phase2["arm_b_skillc"] if r["passed"])
    c_ref = round(sum(r["cost_usd"] for r in results_phase2["ref_human_text"]), 6)
    c_a = round(sum(r["cost_usd"] for r in results_phase2["arm_a_direct_tools"]), 6)
    c_b = round(sum(r["cost_usd"] for r in results_phase2["arm_b_skillc"]), 6)
    cost_red_vs_a = round(((c_a - c_b) / c_a) * 100.0, 1) if c_a > 0 else 0.0

    go_met = (
        p_b == 3
        and budget["teacher_calls_phase2"] == 0
        and (p_b > p_a or (p_b == p_a and cost_red_vs_a >= 25.0))
    )

    final = {
        "phase": "INV-T01-Vertical-StockViz",
        "status": "COMPLETED",
        "max_budget_usd": MAX_TOTAL_USD,
        "total_spent_usd": budget["spent"],
        "spent_by_phase": budget["by_phase"],
        "teacher_calls_during_phase2": budget["teacher_calls_phase2"],
        "teacher_inst1": {
            "passed": t_ver["passed"],
            "ctrf_summary": t_ver["ctrf_summary"],
            "turns": t_run["turns"],
            "cost_usd": t_run["cost_usd"],
            "tokens": t_run["tokens"],
            "latency_s": t_run["latency_s"],
        },
        "extraction_costs": {"arm_a_usd": meta_a["cost_usd"], "arm_b_usd": meta_b["cost_usd"]},
        "phase2_summary": {
            "ref_human_text": {"passed": p_ref, "total": 3, "recurrent_cost_usd": c_ref},
            "arm_a_direct_tools": {"passed": p_a, "total": 3, "recurrent_cost_usd": c_a},
            "arm_b_skillc": {"passed": p_b, "total": 3, "recurrent_cost_usd": c_b},
            "arm_b_cost_reduction_vs_arm_a_pct": cost_red_vs_a,
            "preregistered_go_met": go_met,
        },
        "phase2_trials": results_phase2,
    }
    RESULTS_PATH.write_text(json.dumps(final, indent=2, ensure_ascii=False), encoding="utf-8")
    print("=" * 78, flush=True)
    print(
        f"FIN VERTICAL: Ref={p_ref}/3 (${c_ref:.5f}) | Brazo A={p_a}/3 (${c_a:.5f}) | "
        f"Brazo B skillc={p_b}/3 (${c_b:.5f}, -{cost_red_vs_a:.1f}% vs A) | "
        f"Total=${budget['spent']:.5f}/${MAX_TOTAL_USD:.2f} | GO={go_met}",
        flush=True,
    )


if __name__ == "__main__":
    main()
