"""Comparativa reproducible en vivo (C4 runtime + B1 + B2) sobre fuzzy-match.

1. Ejecuta la habilidad compilada por `skillc compile` sobre los 5 casos `holdout`
   mediante el binario `skillc.exe execute` con aislamiento Docker (`container_isolated`).
2. Ejecuta B1 (agente convencional Claude Haiku 4.5 resolviendo cada caso directamente
   a partir de `SKILL.md`, sin compilar programa) sobre los 10 casos (5 dev + 5 holdout).
3. Ejecuta B2 (Claude Haiku 4.5 generando directamente un programa Python reutilizable
   a partir de `SKILL.md` + `contract.json`, con hasta 3 intentos usando solo `dev`)
   y evalúa el programa en el mismo contenedor Docker sobre los 10 casos.

No registra ni imprime ninguna clave de API.
"""

import json
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILLC = ROOT / "target/debug/skillc.exe"
SKILL_MD = ROOT / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793/invoice-fraud-detection/environment/skills/fuzzy-match/SKILL.md"
CONTRACT_PATH = ROOT / "experiments/c5_vertical/fuzzy_match/contract.json"
CASES_PATH = ROOT / "experiments/c5_vertical/fuzzy_match/test_cases.json"
COMPILED_DIR = ROOT / "experiments/c5_vertical/fuzzy_match/compiled"
STATE_DIR = ROOT / "experiments/c5_vertical/fuzzy_match/state"
OUT_PATH = ROOT / "experiments/c5_vertical/fuzzy_match/benchmark_results.json"
DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"

MODEL = os.environ.get("SKILLC_COMPILE_MODEL", "claude-haiku-4-5-20251001")
INPUT_USD_PER_M = 1.00
OUTPUT_USD_PER_M = 5.00


def strip_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return s


def call_haiku(api_key: str, prompt: str) -> tuple[str, int, int, float, int]:
    t0 = time.perf_counter()
    body = json.dumps(
        {
            "model": MODEL,
            "max_tokens": 4096,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        obj = json.loads(resp.read().decode("utf-8"))
    dt_ms = round((time.perf_counter() - t0) * 1000)
    text = "".join(b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text")
    usage = obj.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = round((in_tok * INPUT_USD_PER_M + out_tok * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
    return text, in_tok, out_tok, cost, dt_ms


def run_skillc_execute_holdout(cases: list[dict]) -> dict:
    holdout = [c for c in cases if c["split"] == "holdout"]
    manifest = json.loads((COMPILED_DIR / "skillc.manifest.json").read_text(encoding="utf-8"))
    final_unit = manifest["units"][-1]["id"]

    with tempfile.TemporaryDirectory(prefix="skillc_c4_holdout_") as td:
        td_p = Path(td)
        policy_path = td_p / "policy.json"
        policy_path.write_text(
            json.dumps(
                {
                    "granted_effects": ["READ_TASK"],
                    "authorized_verifiers": ["json_valid"],
                    "isolation": "container_isolated",
                    "allow_unisolated_subprocess": False,
                    "principal_scope": {"cli_user": "local"},
                }
            ),
            encoding="utf-8",
        )
        rows = []
        for c in holdout:
            req_path = td_p / f"{c['id']}.json"
            req_path.write_text(
                json.dumps(
                    {
                        "request_id": f"c4-{c['id']}",
                        "input_json": c["input_json"],
                        "files": {},
                        "principal_scope": {"cli_user": "local"},
                    }
                ),
                encoding="utf-8",
            )
            t0 = time.perf_counter()
            p = subprocess.run(
                [
                    str(SKILLC),
                    "execute",
                    manifest["skill_id"],
                    "--request",
                    str(req_path),
                    "--policy",
                    str(policy_path),
                    "--docker-image",
                    DOCKER_IMAGE,
                    "--state",
                    str(STATE_DIR),
                ],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            dt_ms = round((time.perf_counter() - t0) * 1000)
            out_json = json.loads(p.stdout)
            payload_str = out_json["outputs"][final_unit]["payload"]
            payload_val = json.loads(payload_str)
            rows.append(
                {
                    "case_id": c["id"],
                    "exit_code": p.returncode,
                    "status": out_json["status"],
                    "mode": out_json["execution_mode"],
                    "enforcement": out_json["effects_audit"]["enforcement_level"],
                    "violations": out_json["effects_audit"]["violations"],
                    "incurred_usd": out_json["cost"]["incurred_usd"],
                    "latency_ms": dt_ms,
                    "passed": payload_val == c["expected_json"],
                    "actual": payload_val,
                    "expected": c["expected_json"],
                }
            )
    return {
        "final_unit": final_unit,
        "holdout_passed": sum(1 for r in rows if r["passed"]),
        "holdout_total": len(rows),
        "total_incurred_usd": sum(r["incurred_usd"] for r in rows),
        "median_e2e_ms": sorted(r["latency_ms"] for r in rows)[len(rows) // 2],
        "cases": rows,
    }


def run_b1(api_key: str, skill_md: str, contract: dict, cases: list[dict]) -> dict:
    rows = []
    for c in cases:
        prompt = (
            "You are a conventional AI agent following the SKILL.md below.\n"
            "Solve the user's request directly and return ONLY a valid JSON object matching the output schema "
            "(no markdown fences, no explanation).\n\n"
            f"Task description: {contract['task_description']}\n"
            f"Output schema example: {json.dumps(contract['output_schema'])}\n\n"
            f"SKILL.md:\n{skill_md}\n\n"
            f"Input JSON:\n{json.dumps(c['input_json'])}\n"
        )
        raw, in_t, out_t, cost, dt_ms = call_haiku(api_key, prompt)
        try:
            parsed = json.loads(strip_fences(raw))
            passed = parsed == c["expected_json"]
        except Exception as e:
            parsed = {"parse_error": str(e), "raw": raw[:300]}
            passed = False
        rows.append(
            {
                "case_id": c["id"],
                "split": c["split"],
                "passed": passed,
                "input_tokens": in_t,
                "output_tokens": out_t,
                "cost_usd": cost,
                "latency_ms": dt_ms,
            }
        )
    dev_rows = [r for r in rows if r["split"] == "dev"]
    hold_rows = [r for r in rows if r["split"] == "holdout"]
    return {
        "model": MODEL,
        "dev_passed": sum(1 for r in dev_rows if r["passed"]),
        "dev_total": len(dev_rows),
        "holdout_passed": sum(1 for r in hold_rows if r["passed"]),
        "holdout_total": len(hold_rows),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "mean_cost_per_exec_usd": round(sum(r["cost_usd"] for r in rows) / len(rows), 6),
        "total_tokens": sum(r["input_tokens"] + r["output_tokens"] for r in rows),
        "median_latency_ms": sorted(r["latency_ms"] for r in rows)[len(rows) // 2],
        "cases": rows,
    }


def eval_script_in_docker(script_dir: Path, script_name: str, input_json: dict) -> tuple[bool, str, int]:
    t0 = time.perf_counter()
    mount_src = str(script_dir.resolve())
    p = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "--read-only",
            "--memory",
            "256m",
            "--cpus",
            "1",
            "-v",
            f"{mount_src}:/work:ro",
            "-w",
            "/work",
            DOCKER_IMAGE,
            "python3",
            script_name,
        ],
        input=json.dumps(input_json),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    dt_ms = round((time.perf_counter() - t0) * 1000)
    if p.returncode != 0:
        return False, f"exit {p.returncode}: {p.stderr.strip()}", dt_ms
    return True, p.stdout.strip(), dt_ms


def run_b2(api_key: str, skill_md: str, contract: dict, cases: list[dict]) -> dict:
    base_prompt = (
        "You are an expert Python engineer.\n"
        "From the SKILL.md and task contract below, write a single self-contained Python 3 script "
        "(using ONLY the Python standard library) that reads the input JSON object from stdin "
        "and prints ONLY the output JSON object to stdout.\n"
        "Return ONLY raw Python code (no markdown fences, no commentary).\n\n"
        f"Task description: {contract['task_description']}\n"
        f"Input schema example: {json.dumps(contract['input_schema'])}\n"
        f"Output schema example: {json.dumps(contract['output_schema'])}\n\n"
        f"SKILL.md:\n{skill_md}\n"
    )
    total_cost = 0.0
    total_in = 0
    total_out = 0
    feedback = ""
    attempts = 0
    final_rows = []
    with tempfile.TemporaryDirectory(prefix="skillc_b2_") as td:
        td_p = Path(td)
        for attempt in range(1, 4):
            attempts = attempt
            prompt = (
                base_prompt
                if not feedback
                else f"{base_prompt}\nREPAIR FEEDBACK (fix ONLY these failing DEV cases):\n{feedback}"
            )
            raw, in_t, out_t, cost, _ = call_haiku(api_key, prompt)
            total_cost += cost
            total_in += in_t
            total_out += out_t
            code = strip_fences(raw)
            (td_p / "b2_prog.py").write_text(code, encoding="utf-8")

            rows = []
            dev_fail_msgs = []
            for c in cases:
                ok, out_str, dt_ms = eval_script_in_docker(td_p, "b2_prog.py", c["input_json"])
                if ok:
                    try:
                        parsed = json.loads(out_str)
                        passed = parsed == c["expected_json"]
                        err = None if passed else "output_mismatch"
                    except Exception as e:
                        passed = False
                        err = f"invalid_json: {e}"
                else:
                    passed = False
                    err = out_str
                rows.append(
                    {
                        "case_id": c["id"],
                        "split": c["split"],
                        "passed": passed,
                        "latency_ms": dt_ms,
                        "error": err,
                    }
                )
                if c["split"] == "dev" and not passed:
                    dev_fail_msgs.append(
                        f"- {c['id']}: input={c['input_json']} expected={c['expected_json']} actual={out_str}"
                    )
            final_rows = rows
            if not dev_fail_msgs or total_cost >= 0.15:
                break
            feedback = "\n".join(dev_fail_msgs)

    dev_rows = [r for r in final_rows if r["split"] == "dev"]
    hold_rows = [r for r in final_rows if r["split"] == "holdout"]
    return {
        "model": MODEL,
        "attempts": attempts,
        "generation_cost_usd": round(total_cost, 6),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "dev_passed": sum(1 for r in dev_rows if r["passed"]),
        "dev_total": len(dev_rows),
        "holdout_passed": sum(1 for r in hold_rows if r["passed"]),
        "holdout_total": len(hold_rows),
        "median_exec_ms": sorted(r["latency_ms"] for r in final_rows)[len(final_rows) // 2],
        "cases": final_rows,
    }


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY no definida")

    skill_md = SKILL_MD.read_text(encoding="utf-8")
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))

    c4_holdout = run_skillc_execute_holdout(cases)
    b1 = run_b1(api_key, skill_md, contract, cases)
    b2 = run_b2(api_key, skill_md, contract, cases)

    out = {
        "skill_id": "fuzzy-match-reconcile",
        "c4_compiled_holdout": c4_holdout,
        "b1_conventional_agent": b1,
        "b2_direct_codegen": b2,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(
        {
            "c4_holdout_passed": f"{c4_holdout['holdout_passed']}/{c4_holdout['holdout_total']}",
            "c4_recurrent_usd": c4_holdout["total_incurred_usd"],
            "c4_median_ms": c4_holdout["median_e2e_ms"],
            "b1_dev": f"{b1['dev_passed']}/{b1['dev_total']}",
            "b1_holdout": f"{b1['holdout_passed']}/{b1['holdout_total']}",
            "b1_total_usd": b1["total_cost_usd"],
            "b1_mean_usd_per_exec": b1["mean_cost_per_exec_usd"],
            "b2_attempts": b2["attempts"],
            "b2_dev": f"{b2['dev_passed']}/{b2['dev_total']}",
            "b2_holdout": f"{b2['holdout_passed']}/{b2['holdout_total']}",
            "b2_gen_usd": b2["generation_cost_usd"],
        },
        indent=2,
    ))


if __name__ == "__main__":
    main()
