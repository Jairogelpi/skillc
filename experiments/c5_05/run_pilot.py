"""Piloto C5.05 (tope estricto $0.05 USD, SIN abrir holdout_v2).

Verifica:
  1. Proxy JSONL unificado con control presupuestario PRE-FLIGHT (incl. self-test sin red).
  2. Aislamiento Docker simétrico (--network none --read-only, sin ANTHROPIC_API_KEY) para skillc y B2.
  3. Muestras estructurales reales de dev sin contaminación de holdout_v2.
  4. Generación automática de 2 familias candidatas skillc (S_B, S_C) + 1 B2-hybrid-strong
     sin heurísticas de dominio manuales.
  5. Perfilado individual por unidad sin doble conteo (F1 medio, Exact Match, pass_rate F1>=0.75,
     Wilson 95%, latencias y costes reales).
  6. Selección y ejecución real mediante StrategyOptimizer dentro de SkillEngine (CLI skillc).
  7. Proyección de coste para decidir GO/NO-GO del presupuesto condicionado ($0.40 USD).
"""

import hashlib
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = Path(__file__).resolve().parent
PROXY_SCRIPT = ROOT / "scripts" / "c5_05_llm_proxy.py"
SKILL_MD_PATH = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/skills/enterprise-artifact-search/SKILL.md"
)
DEV_DATASET_PATH = ROOT / "experiments/c3/results/dev_dataset.json"
DEV_REFS_PATH = ROOT / "experiments/c3/evaluation/dev_references.json"
CONTRACT_PATH = EXP_DIR / "contract_agnostic.json"
LEDGER_PATH = EXP_DIR / "pilot_ledger.jsonl"
DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
MODEL = "claude-haiku-4-5-20251001"
HARD_CAP_USD = 0.05
PASS_F1_THRESHOLD = 0.75


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def wilson_lower(successes: int, trials: int, z: float = 1.96) -> float:
    if trials == 0:
        return 0.0
    n = float(trials)
    p = successes / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    return max(0.0, min(1.0, (center - margin) / denom))


def compute_f1_em(pred: list[str], expected: list[str]) -> tuple[float, bool]:
    p_set = {str(x).strip() for x in pred if str(x).strip()}
    e_set = {str(x).strip() for x in expected if str(x).strip()}
    em = p_set == e_set
    if not p_set and not e_set:
        return 1.0, True
    if not p_set or not e_set:
        return 0.0, False
    inter = len(p_set & e_set)
    if inter == 0:
        return 0.0, False
    prec = inter / len(p_set)
    rec = inter / len(e_set)
    return (2.0 * prec * rec) / (prec + rec), em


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


def load_dev_pilot_cases() -> list[dict]:
    """Carga 3 casos de dev (1 por cada task_type). NUNCA lee holdout."""
    ds = json.loads(DEV_DATASET_PATH.read_text(encoding="utf-8"))["cases"]
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]
    seen_types: set[str] = set()
    pilot_cases = []
    for c in ds:
        tt = c["task_type"]
        if tt in seen_types:
            continue
        seen_types.add(tt)
        qid = c["query_id"]
        pilot_cases.append(
            {
                "id": qid,
                "product": c["product"],
                "task_type": tt,
                "question": c["question"],
                "raw_artifacts": c["std_ctx"],
                "expected": sorted(set(refs[qid]["expected"])),
            }
        )
        if len(pilot_cases) == 3:
            break
    assert len(pilot_cases) == 3, f"Esperados 3 casos dev_pilot, encontrados {len(pilot_cases)}"
    return pilot_cases


def build_structural_samples(dev_cases: list[dict]) -> str:
    """Extrae muestras estructurales breves (sin respuestas esperadas) de dev."""
    blocks_seen: dict[str, list[str]] = {"DOC": [], "MEETING": [], "SLACK": [], "PR": []}
    for c in dev_cases:
        raw = c["raw_artifacts"]
        parts = re.split(r"(?=\[(?:DOC|MEETING|SLACK|PR)\b)", raw)
        for p in parts:
            p = p.strip()
            for kind in blocks_seen:
                if p.startswith(f"[{kind}") and len(blocks_seen[kind]) < 1:
                    blocks_seen[kind].append(p[:420].replace("\r", ""))
    lines = ["REAL STRUCTURAL SAMPLES FROM DEV ARTIFACTS (headers & format only, no labels):"]
    for kind, samples in blocks_seen.items():
        if samples:
            lines.append(f"--- Example [{kind}] block ---")
            lines.append(samples[0])
    return "\n".join(lines)


def proxy_call_raw(prompt: str, max_tokens: int, arm: str, phase: str) -> dict:
    env = os.environ.copy()
    env["C5_05_LEDGER_PATH"] = str(LEDGER_PATH)
    env["C5_05_HARD_CAP_USD"] = str(HARD_CAP_USD)
    env["C5_05_ARM"] = arm
    env["C5_05_PHASE"] = phase
    env["C5_05_MAX_TOKENS"] = str(max_tokens)
    req_bytes = json.dumps(
        {"model": MODEL, "max_tokens": max_tokens, "prompt": prompt}, ensure_ascii=False
    ).encode("utf-8")
    proc = subprocess.run(
        [sys.executable, str(PROXY_SCRIPT), "--mode", "raw"],
        input=req_bytes,
        capture_output=True,
        env=env,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Proxy raw falló (rc={proc.returncode}): {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return json.loads(proc.stdout.decode("utf-8"))


def proxy_call_exec(prompt_template: str, ctx: dict, arm: str, phase: str, max_tokens: int = 260) -> dict:
    env = os.environ.copy()
    env["C5_05_LEDGER_PATH"] = str(LEDGER_PATH)
    env["C5_05_HARD_CAP_USD"] = str(HARD_CAP_USD)
    env["C5_05_ARM"] = arm
    env["C5_05_PHASE"] = phase
    env["C5_05_MAX_TOKENS"] = str(max_tokens)
    req_bytes = json.dumps(
        {
            "model_id": MODEL,
            "unit_id": "u_extract",
            "prompt_template": prompt_template,
            "context": ctx,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    proc = subprocess.run(
        [sys.executable, str(PROXY_SCRIPT), "--mode", "exec"],
        input=req_bytes,
        capture_output=True,
        env=env,
        timeout=120,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Proxy exec falló (rc={proc.returncode}): {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return json.loads(proc.stdout.decode("utf-8"))


def run_docker_python(
    work_dir: Path,
    rel_script: str,
    stdin_obj: dict,
    extra_rw_dir: Path | None = None,
    timeout_s: int = 30,
) -> tuple[str, float]:
    """Ejecuta Python dentro de Docker (--network none --read-only, SIN ANTHROPIC_API_KEY)."""
    t0 = time.perf_counter()
    mount_work = str(work_dir.resolve())
    cmd = [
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
        f"{mount_work}:/work:ro",
        "-w",
        "/work",
    ]
    if extra_rw_dir is not None:
        cmd.extend(["-v", f"{str(extra_rw_dir.resolve())}:/cache:rw"])
    cmd.extend([DOCKER_IMAGE, "python3", rel_script])
    # Limpiar entorno para asegurar que ni por accidente se pase ANTHROPIC_API_KEY a docker CLI
    clean_env = {k: v for k, v in os.environ.items() if "ANTHROPIC" not in k.upper()}
    proc = subprocess.run(
        cmd,
        input=json.dumps(stdin_obj, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=clean_env,
        timeout=timeout_s,
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0:
        raise RuntimeError(
            f"Docker python error (rc={proc.returncode}): {proc.stderr.decode('utf-8', 'replace').strip()}"
        )
    return proc.stdout.decode("utf-8").strip(), elapsed_ms


def verify_preflight_and_docker_isolation() -> dict:
    """Pruebas previas de $0.00: pre-flight block + aislamiento Docker sin API key ni red."""
    pf = subprocess.run(
        [sys.executable, str(PROXY_SCRIPT), "--mode", "self-test-preflight"],
        capture_output=True,
        timeout=30,
    )
    assert pf.returncode == 0, f"self-test-preflight falló: {pf.stderr.decode()}"
    pf_obj = json.loads(pf.stdout.decode("utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        probe = tmp_p / "probe.py"
        probe.write_text(
            "import json, os, socket\n"
            "has_key = 'ANTHROPIC_API_KEY' in os.environ\n"
            "net_blocked = False\n"
            "try:\n"
            "    socket.create_connection(('1.1.1.1', 443), timeout=1)\n"
            "except OSError:\n"
            "    net_blocked = True\n"
            "ro_blocked = False\n"
            "try:\n"
            "    open('/work/should_fail.txt', 'w').write('x')\n"
            "except OSError:\n"
            "    ro_blocked = True\n"
            "print(json.dumps({'has_api_key': has_key, 'network_blocked': net_blocked, 'readonly_blocked': ro_blocked}))\n",
            encoding="utf-8",
        )
        out, ms = run_docker_python(tmp_p, "probe.py", {})
        iso_obj = json.loads(out)
        assert iso_obj["has_api_key"] is False, "Fuga de ANTHROPIC_API_KEY en Docker!"
        assert iso_obj["network_blocked"] is True, "Red NO bloqueada en Docker!"
        assert iso_obj["readonly_blocked"] is True, "Filesystem NO es read-only en Docker!"
        iso_obj["probe_ms"] = round(ms, 1)

    return {"preflight": pf_obj, "docker_isolation": iso_obj}


def extract_block(text: str, tag: str) -> str:
    m = re.search(rf"<<<{tag}>>>\s*(.*?)\s*<<<END_{tag}>>>", text, flags=re.DOTALL)
    if not m:
        raise ValueError(f"Falta bloque <<<{tag}>>> en salida del LLM")
    return strip_fences(m.group(1))


def synthesize_skillc_candidate(
    cand_id: str,
    family_desc: str,
    skill_md: str,
    contract_json: str,
    samples_text: str,
) -> tuple[dict, dict]:
    prompt = (
        "You are skillc's neuro-symbolic compiler generating ONE concise candidate strategy for empirical profiling.\n"
        f"Candidate family ({cand_id}): {family_desc}\n\n"
        "Output EXACTLY two delimited blocks (NO JSON wrapper, NO extra commentary, keep Python <= 55 lines, concise, no docstrings):\n"
        "<<<PYTHON>>>\n"
        "# Python 3 stdlib script reading JSON from stdin:\n"
        '# {"included_inputs": {"product": ..., "task_type": ..., "question": ..., "raw_artifacts": ...}}\n'
        '# Print ONE valid JSON object: {"compact_context": "<most relevant excerpts, <= 4500 chars>"}\n'
        "<<<END_PYTHON>>>\n"
        "<<<PROMPT>>>\n"
        "Concise prompt for a small LLM reading the compact upstream JSON to return ONLY raw JSON {\"answers\": [...]} (sorted unique eid_... or https://...).\n"
        "<<<END_PROMPT>>>\n\n"
        f"Task contract (architecture-agnostic):\n{contract_json}\n\n"
        f"{samples_text}\n\n"
        f"Original SKILL.md (excerpt):\n{skill_md[:2200]}\n"
    )
    res = proxy_call_raw(prompt, max_tokens=1500, arm=f"skillc_{cand_id}", phase="synthesis")
    py_code = extract_block(res["text"], "PYTHON")
    llm_tmpl = extract_block(res["text"], "PROMPT")
    return {
        "candidate_id": cand_id,
        "prep_python_code": py_code,
        "llm_prompt_template": llm_tmpl,
        "rationale": f"synthesized {cand_id}",
    }, res


def synthesize_b2_strong(skill_md: str, contract_json: str, samples_text: str) -> tuple[dict, dict]:
    prompt = (
        "You are an expert engineer building a concise, reusable Python 3 hybrid solver (<= 65 lines, stdlib only, no docstrings).\n"
        "It runs in read-only Docker without network, talking to an external LLM proxy via stdin/stdout JSON:\n"
        '- Call 1 (stdin): {"phase": "prepare", "input": {"product": ..., "task_type": ..., "question": ..., "raw_artifacts": ...}, "cache_dir": "/cache"}\n'
        "  You may read/write /cache for your own caching/invalidation.\n"
        '  Print EITHER {"action": "answer", "answers": [...]}\n'
        '  OR {"action": "call_llm", "prompt": "<compact prompt <= 4500 chars asking for JSON {answers:[...]}>", "max_tokens": 220, "state": {...}}.\n'
        '- Call 2 (if call_llm, stdin): {"phase": "finalize", "input": {...}, "llm_response": "<text>", "state": {...}, "cache_dir": "/cache"}\n'
        '  Print {"action": "answer", "answers": [...]} (sorted unique strings).\n\n'
        "Output ONLY this delimited block (no extra text):\n"
        "<<<PYTHON>>>\n...code...\n<<<END_PYTHON>>>\n\n"
        f"Task contract:\n{contract_json}\n\n"
        f"{samples_text}\n\n"
        f"Original SKILL.md (excerpt):\n{skill_md[:2200]}\n"
    )
    res = proxy_call_raw(prompt, max_tokens=1500, arm="b2_strong", phase="synthesis")
    py_code = extract_block(res["text"], "PYTHON")
    return {
        "b2_python_code": py_code,
        "uses_cache": ("/cache" in py_code or "cache_dir" in py_code),
        "rationale": "synthesized b2_strong",
    }, res


def profile_skillc_candidate(
    cand_id: str,
    compiled_dir: Path,
    prep_rel: str,
    prompt_template: str,
    dev_cases: list[dict],
) -> dict:
    case_results = []
    prep_latencies = []
    llm_latencies = []
    llm_costs = []
    prep_valid = 0
    llm_valid = 0
    passes = 0

    for c in dev_cases:
        ctx_in = {
            "plan_id": None,
            "included_inputs": {
                "product": c["product"],
                "task_type": c["task_type"],
                "question": c["question"],
                "raw_artifacts": c["raw_artifacts"],
            },
            "included_external_state": {},
            "included_upstream": {},
            "omitted_keys": [],
        }
        try:
            prep_out, prep_ms = run_docker_python(compiled_dir, prep_rel, ctx_in)
            prep_latencies.append(prep_ms)
            json.loads(prep_out)
            prep_valid += 1
        except Exception as exc:
            case_results.append({"id": c["id"], "error": f"prep: {exc}", "f1": 0.0, "em": False, "passed": False})
            continue

        ctx_llm = {
            "plan_id": None,
            "included_inputs": {
                "product": c["product"],
                "task_type": c["task_type"],
                "question": c["question"],
            },
            "included_external_state": {},
            "included_upstream": {"u_prep": prep_out},
            "omitted_keys": ["raw_artifacts"],
        }
        t0 = time.perf_counter()
        try:
            llm_res = proxy_call_exec(
                prompt_template, ctx_llm, arm=f"skillc_{cand_id}", phase="dev_eval", max_tokens=220
            )
            llm_ms = (time.perf_counter() - t0) * 1000.0
            llm_latencies.append(llm_ms)
            llm_costs.append(float(llm_res["cost_usd"]))
            parsed = json.loads(llm_res["payload"])
            answers = parsed.get("answers", [])
            if isinstance(answers, list):
                llm_valid += 1
            else:
                answers = []
            f1, em = compute_f1_em(answers, c["expected"])
            passed = f1 >= PASS_F1_THRESHOLD
            if passed:
                passes += 1
            case_results.append(
                {
                    "id": c["id"],
                    "task_type": c["task_type"],
                    "f1": round(f1, 4),
                    "em": em,
                    "passed": passed,
                    "prep_chars": len(prep_out),
                    "prep_ms": round(prep_ms, 1),
                    "llm_ms": round(llm_ms, 1),
                    "cost_usd": llm_res["cost_usd"],
                    "in_tokens": llm_res["input_tokens"],
                    "out_tokens": llm_res["output_tokens"],
                }
            )
        except Exception as exc:
            case_results.append({"id": c["id"], "error": f"llm: {exc}", "f1": 0.0, "em": False, "passed": False})

    n = len(dev_cases)
    mean_f1 = sum(r["f1"] for r in case_results) / n if n else 0.0
    em_count = sum(1 for r in case_results if r["em"])
    return {
        "candidate_id": cand_id,
        "trials": n,
        "passes": passes,
        "pass_rate": round(passes / n, 4),
        "wilson_lower_95": round(wilson_lower(passes, n), 4),
        "mean_f1": round(mean_f1, 4),
        "exact_matches": em_count,
        "prep_valid": prep_valid,
        "llm_valid": llm_valid,
        "prep_p50_ms": int(max(1, round(statistics.median(prep_latencies)))) if prep_latencies else 100,
        "prep_p95_ms": int(max(1, round(max(prep_latencies)))) if prep_latencies else 200,
        "llm_p50_ms": int(max(1, round(statistics.median(llm_latencies)))) if llm_latencies else 1000,
        "llm_p95_ms": int(max(1, round(max(llm_latencies)))) if llm_latencies else 2000,
        "mean_exec_usd": round(sum(llm_costs) / len(llm_costs), 6) if llm_costs else 0.002,
        "dev_eval_cost_usd": round(sum(llm_costs), 6),
        "cases": case_results,
    }


def evaluate_b2_strong(b2_dir: Path, dev_cases: list[dict]) -> dict:
    case_results = []
    latencies = []
    costs = []
    passes = 0
    cache_dir = b2_dir / "b2_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)

    for c in dev_cases:
        inp = {
            "product": c["product"],
            "task_type": c["task_type"],
            "question": c["question"],
            "raw_artifacts": c["raw_artifacts"],
        }
        t0 = time.perf_counter()
        case_cost = 0.0
        in_tok = 0
        out_tok = 0
        try:
            out1, _ = run_docker_python(
                b2_dir,
                "b2_solver.py",
                {"phase": "prepare", "input": inp, "cache_dir": "/cache"},
                extra_rw_dir=cache_dir,
            )
            msg1 = json.loads(out1)
            if msg1.get("action") == "call_llm":
                llm_res = proxy_call_raw(
                    prompt=msg1["prompt"],
                    max_tokens=min(int(msg1.get("max_tokens", 220)), 220),
                    arm="b2_strong",
                    phase="dev_eval",
                )
                case_cost += float(llm_res["cost_usd"])
                in_tok += int(llm_res["input_tokens"])
                out_tok += int(llm_res["output_tokens"])
                out2, _ = run_docker_python(
                    b2_dir,
                    "b2_solver.py",
                    {
                        "phase": "finalize",
                        "input": {k: v for k, v in inp.items() if k != "raw_artifacts"},
                        "llm_response": llm_res["text"],
                        "state": msg1.get("state", {}),
                        "cache_dir": "/cache",
                    },
                    extra_rw_dir=cache_dir,
                )
                msg2 = json.loads(out2)
                answers = msg2.get("answers", [])
            else:
                answers = msg1.get("answers", [])
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)
            costs.append(case_cost)
            f1, em = compute_f1_em(answers if isinstance(answers, list) else [], c["expected"])
            passed = f1 >= PASS_F1_THRESHOLD
            if passed:
                passes += 1
            case_results.append(
                {
                    "id": c["id"],
                    "task_type": c["task_type"],
                    "f1": round(f1, 4),
                    "em": em,
                    "passed": passed,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "cost_usd": round(case_cost, 6),
                    "in_tokens": in_tok,
                    "out_tokens": out_tok,
                }
            )
        except Exception as exc:
            case_results.append({"id": c["id"], "error": str(exc), "f1": 0.0, "em": False, "passed": False})

    n = len(dev_cases)
    return {
        "trials": n,
        "passes": passes,
        "pass_rate": round(passes / n, 4),
        "wilson_lower_95": round(wilson_lower(passes, n), 4),
        "mean_f1": round(sum(r["f1"] for r in case_results) / n, 4),
        "exact_matches": sum(1 for r in case_results if r["em"]),
        "p50_ms": int(round(statistics.median(latencies))) if latencies else 0,
        "dev_eval_cost_usd": round(sum(costs), 6),
        "cases": case_results,
    }


def build_multi_candidate_manifest(
    compiled_dir: Path,
    skill_md_sha: str,
    candidates: list[dict],
    contract: dict,
) -> Path:
    """Construye skillc.manifest.json con múltiples estrategias alternativas sin doble conteo."""
    executors = []
    for cand in candidates:
        cid = cand["candidate_id"]
        prof = cand["profile"]
        build_half = round(cand["synth_cost_usd"] / 2.0, 6)
        n = prof["trials"]
        prep_ok = prof["prep_valid"] == n and n > 0

        # Unidad intermedia u_prep: Deterministic(1.0) si 100% válida en dev (evita doble conteo Wilson)
        prep_qual = (
            {
                "kind": "deterministic",
                "guaranteed_min": 1.0,
                "justification": "pipeline end-to-end quality attributed to terminal unit u_extract",
            }
            if prep_ok
            else {"kind": "empirical", "successes": prof["prep_valid"], "trials": n}
        )
        prep_cov = (
            {
                "kind": "deterministic",
                "guaranteed_min": 1.0,
                "justification": "intermediate unit produced valid JSON on 100% of dev trials",
            }
            if prep_ok
            else {"kind": "empirical", "successes": prof["prep_valid"], "trials": n}
        )

        executors.append(
            {
                "executor": {
                    "id": f"x1_{cid}",
                    "unit_id": "u_prep",
                    "class": "x1_code",
                    "description": f"Candidate {cid} deterministic preprocessing",
                    "output_tags": [f"strat_{cid}"],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_05_pilot:{MODEL}",
                        "version": "v1",
                        "validity_domain": contract["skill_id"],
                        "quality": prep_qual,
                        "coverage": prep_cov,
                        "cost": {"build_usd": build_half, "exec_usd": 0.0, "verify_usd": 0.0},
                        "latency_p50_ms": prof["prep_p50_ms"],
                        "latency_p95_ms": prof["prep_p95_ms"],
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {
                    "adapter": "subprocess",
                    "command": "python3",
                    "args": [cand["prep_rel"]],
                    "requires_isolation": True,
                },
                "artifacts": [{"path": cand["prep_rel"], "sha256": cand["prep_sha256"]}],
            }
        )

        # Unidad terminal u_extract: Empirical(passes, trials) sobre pass_rate (F1>=0.75)
        executors.append(
            {
                "executor": {
                    "id": f"x3_{cid}",
                    "unit_id": "u_extract",
                    "class": "x3_small_llm",
                    "description": f"Candidate {cid} residual LLM extraction",
                    "output_tags": [],
                    "required_upstream_tags": [f"strat_{cid}"],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_05_pilot:{MODEL}",
                        "version": "v1",
                        "validity_domain": contract["skill_id"],
                        "quality": {
                            "kind": "empirical",
                            "successes": prof["passes"],
                            "trials": n,
                        },
                        "coverage": {
                            "kind": "empirical",
                            "successes": prof["llm_valid"],
                            "trials": n,
                        },
                        "cost": {
                            "build_usd": build_half,
                            "exec_usd": prof["mean_exec_usd"],
                            "verify_usd": 0.0,
                        },
                        "latency_p50_ms": prof["llm_p50_ms"],
                        "latency_p95_ms": prof["llm_p95_ms"],
                        "effects_potential": ["READ_TASK", "NETWORK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {
                    "adapter": "llm",
                    "model_id": MODEL,
                    "mode": "real",
                    "prompt_template": cand["prompt_template"],
                },
                "artifacts": [],
            }
        )

    manifest = {
        "manifest_version": "skillc-v1",
        "skill_id": contract["skill_id"],
        "origin": "compiled_from_skill_md",
        "skill_md_sha256": skill_md_sha,
        "validity_domain": contract["skill_id"],
        "units": [
            {
                "id": "u_prep",
                "description": "Deterministic context preparation/filtering",
                "depends_on": [],
                "contract": {
                    "allowed_effects": ["READ_TASK"],
                    "required_enforcement": "observed_only",
                    "min_quality": None,
                    "min_coverage": None,
                },
                "info_completeness": "unknown",
                "info_dependencies": [],
            },
            {
                "id": "u_extract",
                "description": "Residual semantic extraction",
                "depends_on": ["u_prep"],
                "contract": {
                    "allowed_effects": ["READ_TASK", "NETWORK"],
                    "required_enforcement": "observed_only",
                    "min_quality": None,
                    "min_coverage": None,
                },
                "info_completeness": "unknown",
                "info_dependencies": [],
            },
        ],
        "executors": executors,
        "cascades": [],
        "reuse_specs": [],
        "requested_verifiers": ["json_valid"],
        "default_constraints": {
            "min_quality": contract["min_quality"],
            "min_coverage": contract["min_coverage"],
            "max_latency_p95_ms": contract["max_latency_p95_ms"],
            "confidence_z": 1.96,
        },
    }
    mpath = compiled_dir / "skillc.manifest.json"
    mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return mpath


def run_skillc_cli_plan(compiled_dir: Path, state_dir: Path, skill_id: str) -> dict:
    """Registra el manifiesto multi-candidato en SkillEngine y ejecuta `skillc plan` real."""
    bin_path = ROOT / "target" / "debug" / ("skillc.exe" if os.name == "nt" else "skillc")
    if not bin_path.exists():
        raise RuntimeError(f"Binario skillc no encontrado en {bin_path}; ejecutar cargo build --bin skillc")

    policy_path = compiled_dir.parent / "pilot_policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "granted_effects": ["READ_TASK", "NETWORK"],
                "authorized_verifiers": ["json_valid"],
                "isolation": "container_isolated",
                "allow_unisolated_subprocess": False,
                "principal_scope": {},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    reg = subprocess.run(
        [str(bin_path), "register", str(compiled_dir), "--state", str(state_dir)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if reg.returncode != 0:
        raise RuntimeError(f"skillc register falló ({reg.returncode}): {reg.stderr}")

    plan = subprocess.run(
        [
            str(bin_path),
            "plan",
            skill_id,
            "--policy",
            str(policy_path),
            "--horizon",
            "100",
            "--state",
            str(state_dir),
            "--docker-image",
            DOCKER_IMAGE,
            "--llm-exec-cmd",
            f"{sys.executable} {PROXY_SCRIPT} --mode exec",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return {
        "register_rc": reg.returncode,
        "register_stdout": reg.stdout.strip(),
        "plan_rc": plan.returncode,
        "plan_stdout": plan.stdout.strip(),
        "plan_stderr": plan.stderr.strip(),
    }


def main() -> None:
    # Mantener pilot_ledger.jsonl acumulado para contabilidad real estricta <= $0.05 USD
    print("1/6 Verificando pre-flight budget block y aislamiento Docker ($0.00)...")
    checks = verify_preflight_and_docker_isolation()
    print(f"    OK: {json.dumps(checks)}")

    dev_cases = load_dev_pilot_cases()
    samples_text = build_structural_samples(dev_cases)
    skill_md = SKILL_MD_PATH.read_text(encoding="utf-8")
    skill_md_sha = sha256_bytes(SKILL_MD_PATH.read_bytes())
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    contract_str = json.dumps(contract, indent=2)

    compiled_dir = EXP_DIR / "pilot_compiled"
    if compiled_dir.exists():
        shutil.rmtree(compiled_dir)
    (compiled_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_MD_PATH, compiled_dir / "SKILL.md")

    print("2/6 Sintetizando 2 familias candidatas skillc (S_B y S_C) con muestras estructurales dev...")
    families = [
        (
            "cand_b",
            "Local lexical retrieval (TF-IDF / BM25 / token overlap scoring per block) + compact top-K context to small LLM.",
        ),
        (
            "cand_c",
            "Structural block parser & product/alias/type projection (matching product name AND abbreviated/alias product tokens across [DOC], [MEETING], [SLACK], [PR] headers) + compact structured context to small LLM.",
        ),
    ]
    candidates = []
    for cid, fdesc in families:
        parsed, raw_res = synthesize_skillc_candidate(cid, fdesc, skill_md, contract_str, samples_text)
        prep_rel = f"artifacts/{cid}_prep.py"
        prep_code = parsed["prep_python_code"]
        (compiled_dir / prep_rel).write_bytes(prep_code.encode("utf-8"))
        candidates.append(
            {
                "candidate_id": cid,
                "prep_rel": prep_rel,
                "prep_sha256": sha256_bytes(prep_code.encode("utf-8")),
                "prompt_template": parsed["llm_prompt_template"],
                "rationale": parsed.get("rationale", ""),
                "synth_cost_usd": raw_res["cost_usd"],
                "synth_in_tokens": raw_res["input_tokens"],
                "synth_out_tokens": raw_res["output_tokens"],
            }
        )
        print(f"    {cid}: synth=${raw_res['cost_usd']:.6f} ({raw_res['input_tokens']} in / {raw_res['output_tokens']} out)")

    print("3/6 Sintetizando comparador justo B2-hybrid-strong (con libertad de caché/cascada)...")
    b2_dir = EXP_DIR / "pilot_b2"
    if b2_dir.exists():
        shutil.rmtree(b2_dir)
    b2_dir.mkdir(parents=True, exist_ok=True)
    b2_parsed, b2_synth = synthesize_b2_strong(skill_md, contract_str, samples_text)
    (b2_dir / "b2_solver.py").write_text(b2_parsed["b2_python_code"], encoding="utf-8")
    print(f"    b2_strong: synth=${b2_synth['cost_usd']:.6f} ({b2_synth['input_tokens']} in / {b2_synth['output_tokens']} out)")

    print("4/6 Perfilando candidatas skillc en dev_pilot (n=3) bajo Docker + proxy pre-flight...")
    for cand in candidates:
        prof = profile_skillc_candidate(
            cand["candidate_id"], compiled_dir, cand["prep_rel"], cand["prompt_template"], dev_cases
        )
        cand["profile"] = prof
        print(
            f"    {cand['candidate_id']}: pass={prof['passes']}/{prof['trials']} "
            f"(Wilson95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, "
            f"EM={prof['exact_matches']}/{prof['trials']}, eval=${prof['dev_eval_cost_usd']:.6f}"
        )

    print("5/6 Evaluando B2-hybrid-strong en dev_pilot (n=3) bajo el mismo Docker + proxy...")
    b2_eval = evaluate_b2_strong(b2_dir, dev_cases)
    print(
        f"    b2_strong: pass={b2_eval['passes']}/{b2_eval['trials']} "
        f"(Wilson95={b2_eval['wilson_lower_95']:.4f}), F1={b2_eval['mean_f1']:.4f}, "
        f"EM={b2_eval['exact_matches']}/{b2_eval['trials']}, eval=${b2_eval['dev_eval_cost_usd']:.6f}"
    )

    print("6/6 Ensamblando manifiesto multi-candidato y ejecutando StrategyOptimizer real (skillc plan)...")
    manifest_path = build_multi_candidate_manifest(compiled_dir, skill_md_sha, candidates, contract)
    state_dir = EXP_DIR / "pilot_state"
    if state_dir.exists():
        shutil.rmtree(state_dir)
    cli_res = run_skillc_cli_plan(compiled_dir, state_dir, contract["skill_id"])
    print(f"    skillc plan rc={cli_res['plan_rc']}")

    # Contabilidad exacta desde JSONL
    ledger_entries = [
        json.loads(line)
        for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger_entries if e["status"] == "ok"), 6)
    avg_synth_cost = statistics.mean(
        [c["synth_cost_usd"] for c in candidates] + [b2_synth["cost_usd"]]
    )
    exec_costs = [e["cost_usd"] for e in ledger_entries if e["status"] == "ok" and e["phase"] == "dev_eval"]
    avg_exec_cost = statistics.mean(exec_costs) if exec_costs else 0.002

    # Proyección del experimento completo (con dev n=9 y holdout_v2 n=15 + 30-seq V4 & B2):
    # ~10 síntesis + ~153 llamadas exec (V0/V1/V2/V3/V4/B2)
    projected_full_n9 = round(10 * avg_synth_cost + 153 * avg_exec_cost, 4)
    # Alternativa con dev n=6 (~10 síntesis + ~135 llamadas exec)
    projected_full_n6 = round(10 * avg_synth_cost + 135 * avg_exec_cost, 4)

    summary = {
        "pilot_hard_cap_usd": HARD_CAP_USD,
        "total_spent_usd": total_spent,
        "within_cap": total_spent <= HARD_CAP_USD,
        "holdout_v2_opened": False,
        "checks": checks,
        "skillc_candidates": candidates,
        "b2_strong": {
            "synth_cost_usd": b2_synth["cost_usd"],
            "synth_in_tokens": b2_synth["input_tokens"],
            "synth_out_tokens": b2_synth["output_tokens"],
            "uses_cache_declared": b2_parsed.get("uses_cache"),
            "rationale": b2_parsed.get("rationale", ""),
            "dev_eval": b2_eval,
        },
        "skillc_engine_plan": cli_res,
        "manifest_path": str(manifest_path.relative_to(ROOT)),
        "ledger_calls_ok": sum(1 for e in ledger_entries if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger_entries if e["status"] == "blocked_preflight"),
        "measured_avg_synth_usd": round(avg_synth_cost, 6),
        "measured_avg_exec_usd": round(avg_exec_cost, 6),
        "projected_full_experiment_dev_n9_usd": projected_full_n9,
        "projected_full_experiment_dev_n6_usd": projected_full_n6,
        "fits_40_cent_cap_dev_n9": projected_full_n9 <= 0.40,
        "fits_40_cent_cap_dev_n6": projected_full_n6 <= 0.40,
    }
    (EXP_DIR / "pilot_results.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\n=== PILOTO COMPLETADO: total_spent=${total_spent:.6f} / cap=${HARD_CAP_USD:.2f} ===")
    print(f"    Proyección experimento completo: dev_n9=${projected_full_n9:.4f}, dev_n6=${projected_full_n6:.4f} (tope=$0.40)")


if __name__ == "__main__":
    main()
