"""Benchmark híbrido C5.04: `skillc` (X1 Docker + X3 live Haiku) vs `B2-hybrid` (programa híbrido
generado directamente por LLM con acceso a Haiku API) sobre los 15 casos sellados de `holdout`
de `enterprise-artifact-search`.

Mide en igualdad de condiciones:
- Exact Match sobre el conjunto `answers`
- F1 medio sobre el conjunto `answers`
- Tokens totales y coste USD recurrente en holdout
- Coste inicial de compilación / generación
- Latencia mediana por consulta
- Comportamiento conservador de `skillc execute` (C4 StrategyOptimizer)

No registra ni imprime ninguna clave de API.
"""

import json
import os
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP_DIR = Path(__file__).resolve().parent
SKILLC = ROOT / "target/debug/skillc.exe"
SKILL_MD = ROOT / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793/enterprise-information-search/environment/skills/enterprise-artifact-search/SKILL.md"
CONTRACT_PATH = EXP_DIR / "contract.json"
DEV_PATH = EXP_DIR / "dev_cases.json"
HOLDOUT_PATH = EXP_DIR / "holdout_cases.json"
COMPILED_DIR = EXP_DIR / "compiled"
STATE_DIR = EXP_DIR / "state"
OUT_PATH = EXP_DIR / "hybrid_benchmark_results.json"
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


def score_answers(pred_list: list[str], exp_list: list[str]) -> tuple[bool, float]:
    p = {str(x).strip() for x in pred_list if str(x).strip()}
    e = {str(x).strip() for x in exp_list if str(x).strip()}
    if not p and not e:
        return True, 1.0
    if not p or not e:
        return False, 0.0
    inter = len(p & e)
    prec = inter / len(p)
    rec = inter / len(e)
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return (p == e), round(f1, 4)


def call_haiku(api_key: str, prompt: str) -> tuple[str, int, int, float]:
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
    text = "".join(b.get("text", "") for b in obj.get("content", []) if b.get("type") == "text")
    usage = obj.get("usage", {})
    in_t = int(usage.get("input_tokens", 0))
    out_t = int(usage.get("output_tokens", 0))
    cost = round((in_t * INPUT_USD_PER_M + out_t * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
    return text, in_t, out_t, cost


def eval_skillc_compiled_holdout(holdout: list[dict]) -> dict:
    manifest = json.loads((COMPILED_DIR / "skillc.manifest.json").read_text(encoding="utf-8"))
    report = json.loads((COMPILED_DIR / "compilation-report.json").read_text(encoding="utf-8"))

    # 1. Comprobar decisión conservadora del optimizador C4 sobre el manifiesto generado (sin editarlo)
    c4_gate_check = {}
    with tempfile.TemporaryDirectory(prefix="skillc_c4_gate_") as td:
        td_p = Path(td)
        pol = td_p / "pol.json"
        pol.write_text(
            json.dumps(
                {
                    "granted_effects": ["READ_TASK", "NETWORK"],
                    "authorized_verifiers": ["json_valid"],
                    "isolation": "container_isolated",
                    "allow_unisolated_subprocess": False,
                    "principal_scope": {"cli_user": "local"},
                }
            ),
            encoding="utf-8",
        )
        req_p = td_p / "req.json"
        req_p.write_text(
            json.dumps(
                {
                    "request_id": "gate-check",
                    "input_json": holdout[0]["input_json"],
                    "files": {},
                    "principal_scope": {"cli_user": "local"},
                }
            ),
            encoding="utf-8",
        )
        p = subprocess.run(
            [
                str(SKILLC),
                "plan",
                manifest["skill_id"],
                "--request",
                str(req_p),
                "--policy",
                str(pol),
                "--docker-image",
                DOCKER_IMAGE,
                "--llm-exec-cmd",
                "python scripts/skillc_llm_exec.py",
                "--state",
                str(STATE_DIR),
            ],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        c4_gate_check = {"plan_exit_code": p.returncode, "decision": json.loads(p.stdout).get("decision")}

    # 2. Evaluar el pipeline híbrido compilado (X1 Docker -> X3 live Haiku) sobre los 15 casos holdout
    x1_exec = next(e for e in manifest["executors"] if e["adapter"]["adapter"] == "subprocess")
    x3_exec = next(e for e in manifest["executors"] if e["adapter"]["adapter"] == "llm")
    x1_unit_id = x1_exec["executor"]["unit_id"]
    x1_script = x1_exec["adapter"]["args"][0]
    x3_unit_id = x3_exec["executor"]["unit_id"]
    x3_model = x3_exec["adapter"]["model_id"]
    x3_prompt = x3_exec["adapter"].get("prompt_template")

    mount_src = str(COMPILED_DIR.resolve())
    rows = []
    for c in holdout:
        t0 = time.perf_counter()
        raw_chars = len(c["input_json"]["raw_artifacts"])
        ctx_x1 = {
            "plan_id": None,
            "included_inputs": c["input_json"],
            "included_external_state": {},
            "included_upstream": {},
            "omitted_keys": [],
        }
        p1 = subprocess.run(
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
                x1_script,
            ],
            input=json.dumps(ctx_x1),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
        x1_out = p1.stdout.strip()
        x1_chars = len(x1_out)

        ctx_x3 = {
            "plan_id": None,
            "included_inputs": c["input_json"],
            "included_external_state": {},
            "included_upstream": {x1_unit_id: x1_out},
            "omitted_keys": [],
        }
        llm_req = {
            "model_id": x3_model,
            "unit_id": x3_unit_id,
            "prompt_template": x3_prompt,
            "context": ctx_x3,
        }
        p3 = subprocess.run(
            ["python", str(ROOT / "scripts/skillc_llm_exec.py")],
            input=json.dumps(llm_req),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        dt_ms = round((time.perf_counter() - t0) * 1000)
        in_t, out_t, cost = 0, 0, 0.0
        em, f1 = False, 0.0
        err = None
        if p3.returncode == 0:
            res3 = json.loads(p3.stdout)
            in_t = res3.get("input_tokens", 0)
            out_t = res3.get("output_tokens", 0)
            cost = res3.get("cost_usd", 0.0)
            try:
                parsed = json.loads(strip_fences(res3["payload"]))
                ans = parsed.get("answers", []) if isinstance(parsed, dict) else []
                em, f1 = score_answers(ans, c["expected_json"]["answers"])
            except Exception as e:
                err = f"parse_error: {e}"
        else:
            err = p3.stderr.strip()[:300]

        rows.append(
            {
                "case_id": c["id"],
                "task_type": c["task_type"],
                "raw_chars": raw_chars,
                "x1_out_chars": x1_chars,
                "exact_match": em,
                "f1": f1,
                "input_tokens": in_t,
                "output_tokens": out_t,
                "cost_usd": cost,
                "latency_ms": dt_ms,
                "error": err,
            }
        )

    return {
        "compilation_cost_usd": report["compilation_cost_usd"],
        "compilation_attempts": report["attempts"],
        "c4_gate_check": c4_gate_check,
        "holdout_em": sum(1 for r in rows if r["exact_match"]),
        "holdout_total": len(rows),
        "mean_f1": round(sum(r["f1"] for r in rows) / len(rows), 4),
        "total_input_tokens": sum(r["input_tokens"] for r in rows),
        "total_output_tokens": sum(r["output_tokens"] for r in rows),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "median_latency_ms": sorted(r["latency_ms"] for r in rows)[len(rows) // 2],
        "context_char_reduction_pct": round(
            (1.0 - sum(r["x1_out_chars"] for r in rows) / max(1, sum(r["raw_chars"] for r in rows))) * 100.0,
            1,
        ),
        "cases": rows,
    }


def run_b2_hybrid(api_key: str, skill_md: str, contract: dict, dev: list[dict], holdout: list[dict]) -> dict:
    base_prompt = (
        "You are an expert Python engineer building a STRONG HYBRID program (B2-hybrid).\n"
        "From the SKILL.md and task contract below, write a single self-contained Python 3 script "
        "(using ONLY the Python standard library + urllib.request to call the Anthropic Messages API "
        "when semantic judgment is needed).\n"
        "- Read one JSON input object from stdin (`product`, `task_type`, `question`, `raw_artifacts`).\n"
        "- Filter/project `raw_artifacts` in Python first to minimize LLM tokens, and call "
        "`https://api.anthropic.com/v1/messages` with model `claude-haiku-4-5-20251001` using "
        "`os.environ['ANTHROPIC_API_KEY']` whenever semantic extraction is needed.\n"
        "- Print ONLY a JSON object on stdout with exact keys: "
        "`{\"answers\": [...], \"input_tokens\": <int>, \"output_tokens\": <int>}` "
        "(where `answers` is a sorted unique list of strings, and token counts sum any API calls made).\n"
        "Return ONLY raw Python code (no markdown fences, no commentary).\n\n"
        f"Task description: {contract['task_description']}\n"
        f"Input schema example: {json.dumps(contract['input_schema'])}\n"
        f"Output schema example: {json.dumps(contract['output_schema'])}\n\n"
        f"SKILL.md:\n{skill_md}\n"
    )

    gen_cost = 0.0
    gen_in = 0
    gen_out = 0
    feedback = ""
    attempts = 0

    with tempfile.TemporaryDirectory(prefix="skillc_b2_hybrid_") as td:
        td_p = Path(td)
        script_path = td_p / "b2_hybrid.py"

        for attempt in range(1, 3):
            attempts = attempt
            prompt = (
                base_prompt
                if not feedback
                else f"{base_prompt}\nREPAIR FEEDBACK (fix ONLY these failing DEV cases; keep logic general):\n{feedback}"
            )
            raw, in_t, out_t, cost = call_haiku(api_key, prompt)
            gen_cost += cost
            gen_in += in_t
            gen_out += out_t
            script_path.write_text(strip_fences(raw), encoding="utf-8")

            dev_fails = []
            for c in dev:
                p = subprocess.run(
                    ["python", str(script_path)],
                    input=json.dumps(c["input_json"]),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=90,
                )
                if p.returncode != 0:
                    dev_fails.append(f"- {c['id']} ({c['task_type']}): exit {p.returncode}: {p.stderr.strip()[:250]}")
                else:
                    try:
                        parsed = json.loads(strip_fences(p.stdout))
                        em, f1 = score_answers(parsed.get("answers", []), c["expected_json"]["answers"])
                        if not em:
                            dev_fails.append(
                                f"- {c['id']} ({c['task_type']}, product={c['input_json']['product']}): "
                                f"F1={f1}, expected={c['expected_json']['answers']}, actual={parsed.get('answers', [])}"
                            )
                    except Exception as e:
                        dev_fails.append(f"- {c['id']}: invalid JSON ({e}): {p.stdout[:200]}")
            if not dev_fails or gen_cost >= 0.25:
                break
            feedback = "\n".join(dev_fails)

        # Evaluar en los 15 casos holdout sellados
        rows = []
        for c in holdout:
            t0 = time.perf_counter()
            p = subprocess.run(
                ["python", str(script_path)],
                input=json.dumps(c["input_json"]),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=90,
            )
            dt_ms = round((time.perf_counter() - t0) * 1000)
            in_t, out_t, cost = 0, 0, 0.0
            em, f1 = False, 0.0
            err = None
            if p.returncode == 0:
                try:
                    parsed = json.loads(strip_fences(p.stdout))
                    ans = parsed.get("answers", [])
                    in_t = int(parsed.get("input_tokens", 0))
                    out_t = int(parsed.get("output_tokens", 0))
                    cost = round((in_t * INPUT_USD_PER_M + out_t * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
                    em, f1 = score_answers(ans, c["expected_json"]["answers"])
                except Exception as e:
                    err = f"parse_error: {e}"
            else:
                err = p.stderr.strip()[:300]
            rows.append(
                {
                    "case_id": c["id"],
                    "task_type": c["task_type"],
                    "exact_match": em,
                    "f1": f1,
                    "input_tokens": in_t,
                    "output_tokens": out_t,
                    "cost_usd": cost,
                    "latency_ms": dt_ms,
                    "error": err,
                }
            )

    return {
        "model": MODEL,
        "attempts": attempts,
        "generation_cost_usd": round(gen_cost, 6),
        "generation_input_tokens": gen_in,
        "generation_output_tokens": gen_out,
        "holdout_em": sum(1 for r in rows if r["exact_match"]),
        "holdout_total": len(rows),
        "mean_f1": round(sum(r["f1"] for r in rows) / len(rows), 4),
        "total_input_tokens": sum(r["input_tokens"] for r in rows),
        "total_output_tokens": sum(r["output_tokens"] for r in rows),
        "total_cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "median_latency_ms": sorted(r["latency_ms"] for r in rows)[len(rows) // 2],
        "cases": rows,
    }


def main() -> None:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise SystemExit("ANTHROPIC_API_KEY no definida")

    skill_md = SKILL_MD.read_text(encoding="utf-8")
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    dev = json.loads(DEV_PATH.read_text(encoding="utf-8"))
    holdout = json.loads(HOLDOUT_PATH.read_text(encoding="utf-8"))

    sc = eval_skillc_compiled_holdout(holdout)
    b2 = run_b2_hybrid(api_key, skill_md, contract, dev, holdout)

    out = {
        "skill_id": "enterprise-artifact-search-hybrid",
        "skillc_hybrid": sc,
        "b2_hybrid": b2,
    }
    OUT_PATH.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "skillc_hybrid": {
                    "compile_usd": sc["compilation_cost_usd"],
                    "c4_gate": sc["c4_gate_check"],
                    "holdout_em": f"{sc['holdout_em']}/{sc['holdout_total']}",
                    "mean_f1": sc["mean_f1"],
                    "holdout_in_tokens": sc["total_input_tokens"],
                    "holdout_cost_usd": sc["total_cost_usd"],
                    "ctx_reduction_pct": sc["context_char_reduction_pct"],
                    "median_ms": sc["median_latency_ms"],
                },
                "b2_hybrid": {
                    "gen_usd": b2["generation_cost_usd"],
                    "attempts": b2["attempts"],
                    "holdout_em": f"{b2['holdout_em']}/{b2['holdout_total']}",
                    "mean_f1": b2["mean_f1"],
                    "holdout_in_tokens": b2["total_input_tokens"],
                    "holdout_cost_usd": b2["total_cost_usd"],
                    "median_ms": b2["median_latency_ms"],
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
