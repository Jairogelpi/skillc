"""Bloque 1 de C5.05 — Desarrollo, reparación y perfilado en dev (n=9, tope duro $0.18 USD).

Cumple estrictamente todas las condiciones prerregistradas:
  - NO abre ni lee holdout_v2 ni holdout_references.json.
  - Usa SKILL.md completo (10.126 bytes, sin truncar) idéntico para skillc y B2-hybrid-strong.
  - Proxy pre-flight endurecido (1 byte/token + lock atómico + registro de errores) con tope $0.18 USD.
  - Paridad total de búsqueda: 2 intentos máx. con feedback dev para cada candidata skillc (S_A, S_B, S_C)
    y para B2-hybrid-strong, contabilizando TODO el coste de búsqueda (incluidos descartados).
  - Evidencia honesta `PipelineJoint` (nunca Deterministic(1.0) para scripts sintetizados).
  - Todas las métricas reconstruidas 100% desde resultados por consulta y ledger JSONL.
  - Detección automática de sobreajuste a alias/nombres de productos de dev (sin editar nada manualmente).
  - Puerta obligatoria para abrir holdout_v2: >= 7/9 dev (F1 >= 0.75), 9/9 JSON válidos,
    y selección + ejecución real en SkillEngine (plan rc=0, execute rc=0) sin modificar umbrales.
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
LEDGER_PATH = EXP_DIR / "dev_ledger.jsonl"
DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
MODEL = "claude-haiku-4-5-20251001"
BLOCK1_HARD_CAP_USD = 0.18
PASS_F1_THRESHOLD = 0.75
MAX_ATTEMPTS = 2
MIN_QUALITY = 0.40
MIN_COVERAGE = 0.65

# Nombres/alias conocidos de productos dev para auditar riesgo de sobreajuste (solo medición).
DEV_OVERFIT_TOKENS = [
    "actiongenie",
    "onforcex",
    "explainabilityforce",
    "ainaix",
    "feedbackforce",
    "backaix",
    "collaborateforce",
    "smartactionsforslack",
    "contentforce",
    "contextforce",
    "edgeforce",
    "flowforce",
    "insightforce",
    "pitchforce",
    "searchflow",
    "sentimentforce",
    "summarizeforce",
    "supportforce",
    "vizforce",
]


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


def extract_block(text: str, tag: str) -> str:
    m = re.search(rf"<<<{tag}>>>\s*(.*?)\s*<<<END_{tag}>>>", text, flags=re.DOTALL)
    if not m:
        raise ValueError(f"Falta bloque <<<{tag}>>> en salida del LLM")
    return strip_fences(m.group(1))


def detect_dev_overfitting(code: str) -> list[str]:
    low = code.lower()
    return sorted({tok for tok in DEV_OVERFIT_TOKENS if tok in low})


def load_dev_cases_n9() -> list[dict]:
    """Carga 9 casos dev (3 por cada task_type). NUNCA abre holdout."""
    ds = json.loads(DEV_DATASET_PATH.read_text(encoding="utf-8"))["cases"]
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]
    counts: dict[str, int] = {}
    cases = []
    for c in ds:
        tt = c["task_type"]
        if counts.get(tt, 0) >= 3:
            continue
        counts[tt] = counts.get(tt, 0) + 1
        qid = c["query_id"]
        cases.append(
            {
                "id": qid,
                "product": c["product"],
                "task_type": tt,
                "question": c["question"],
                "raw_artifacts": c["std_ctx"],
                "expected": sorted(set(refs[qid]["expected"])),
            }
        )
    assert len(cases) == 9, f"Esperados 9 casos dev, encontrados {len(cases)}"
    return cases


def build_structural_samples(dev_cases: list[dict]) -> str:
    blocks_seen: dict[str, list[str]] = {"DOC": [], "MEETING": [], "SLACK": [], "PR": []}
    for c in dev_cases:
        parts = re.split(r"(?=\[(?:DOC|MEETING|SLACK|PR)\b)", c["raw_artifacts"])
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
    env["C5_05_HARD_CAP_USD"] = str(BLOCK1_HARD_CAP_USD)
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


def proxy_call_exec(prompt_template: str, ctx: dict, arm: str, phase: str, max_tokens: int = 240) -> dict:
    env = os.environ.copy()
    env["C5_05_LEDGER_PATH"] = str(LEDGER_PATH)
    env["C5_05_HARD_CAP_USD"] = str(BLOCK1_HARD_CAP_USD)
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


def build_dev_feedback(cases: list[dict], case_results: list[dict]) -> str:
    """Genera feedback conciso SOLO de casos dev fallidos (F1 < 0.75)."""
    by_id = {c["id"]: c for c in cases}
    lines = []
    for r in case_results:
        if r.get("passed"):
            continue
        c = by_id[r["id"]]
        lines.append(
            f"- {r['id']} ({c['task_type']}, product={c['product']}): "
            f"F1={r.get('f1', 0.0):.3f}, error={r.get('error')}, "
            f"pred={r.get('pred', [])[:8]}, expected={c['expected'][:8]} (n_exp={len(c['expected'])})"
        )
    return "\n".join(lines[:6])


def synthesize_skillc_pure_x1(
    skill_md: str, contract_str: str, samples_text: str, feedback: str = ""
) -> tuple[str, dict]:
    fb_block = (
        f"\nREPAIR FEEDBACK from dev (fix generically, DO NOT hardcode product names/aliases):\n{feedback}\n"
        if feedback
        else ""
    )
    prompt = (
        "You are skillc's compiler synthesizing candidate S_A: a pure deterministic Python 3 stdlib solver (X1, $0 LLM cost).\n"
        "IMPORTANT: Write a 100% generic algorithm that works for ANY unseen product name (NEVER hardcode product names or aliases from dev samples).\n"
        "Output ONLY this delimited block (<= 80 lines, concise, no docstrings):\n"
        "<<<PYTHON>>>\n"
        "# Read JSON from stdin: {\"included_inputs\": {\"product\", \"task_type\", \"question\", \"raw_artifacts\"}}\n"
        "# Print ONE JSON object: {\"answers\": [sorted unique strings]}\n"
        "<<<END_PYTHON>>>\n\n"
        f"Task contract:\n{contract_str}\n\n"
        f"{samples_text}\n\n"
        f"Full SKILL.md:\n{skill_md}\n"
        f"{fb_block}"
    )
    res = proxy_call_raw(prompt, max_tokens=1500, arm="skillc_cand_a", phase="synthesis")
    return extract_block(res["text"], "PYTHON"), res


def synthesize_skillc_hybrid(
    cand_id: str,
    family_desc: str,
    skill_md: str,
    contract_str: str,
    samples_text: str,
    feedback: str = "",
) -> tuple[str, str, dict]:
    fb_block = (
        f"\nREPAIR FEEDBACK from dev (fix generically, DO NOT hardcode product names/aliases):\n{feedback}\n"
        if feedback
        else ""
    )
    prompt = (
        "You are skillc's neuro-symbolic compiler synthesizing ONE hybrid candidate strategy.\n"
        f"Candidate family ({cand_id}): {family_desc}\n"
        "IMPORTANT: Your Python code must be 100% generic for ANY unseen product name (NEVER hardcode product names or aliases from dev samples; infer aliases dynamically from the artifacts/headers if needed).\n"
        "Output EXACTLY two delimited blocks (keep Python <= 65 lines, concise, no docstrings):\n"
        "<<<PYTHON>>>\n"
        "# Python 3 stdlib script reading JSON from stdin:\n"
        '# {"included_inputs": {"product", "task_type", "question", "raw_artifacts"}}\n'
        '# Print ONE valid JSON object: {"compact_context": "<most relevant excerpts, <= 4500 chars>"}\n'
        "<<<END_PYTHON>>>\n"
        "<<<PROMPT>>>\n"
        "Concise prompt for a small LLM reading the compact upstream JSON and returning ONLY raw JSON {\"answers\": [...]} (sorted unique eid_... or https://...).\n"
        "<<<END_PROMPT>>>\n\n"
        f"Task contract:\n{contract_str}\n\n"
        f"{samples_text}\n\n"
        f"Full SKILL.md:\n{skill_md}\n"
        f"{fb_block}"
    )
    res = proxy_call_raw(prompt, max_tokens=1500, arm=f"skillc_{cand_id}", phase="synthesis")
    return extract_block(res["text"], "PYTHON"), extract_block(res["text"], "PROMPT"), res


def synthesize_b2_strong(
    skill_md: str, contract_str: str, samples_text: str, feedback: str = ""
) -> tuple[str, dict]:
    fb_block = (
        f"\nREPAIR FEEDBACK from dev (fix generically, DO NOT hardcode product names/aliases):\n{feedback}\n"
        if feedback
        else ""
    )
    prompt = (
        "You are an expert software engineer building a reusable, generic Python 3 hybrid solver (<= 85 lines, stdlib only, no docstrings).\n"
        "IMPORTANT: Must work for ANY unseen product name (NEVER hardcode product names or aliases from dev samples).\n"
        "It runs in read-only Docker without network, talking to an external LLM proxy via stdin/stdout JSON:\n"
        '- Call 1 (stdin): {"phase": "prepare", "input": {"product", "task_type", "question", "raw_artifacts"}, "cache_dir": "/cache"}\n'
        "  You may read/write /cache to implement caching/invalidation, or solve locally, or request LLM.\n"
        '  Print EITHER {"action": "answer", "answers": [...]}\n'
        '  OR {"action": "call_llm", "prompt": "<compact prompt <= 4500 chars asking for JSON {answers:[...]}>", "max_tokens": 240, "state": {...}}.\n'
        '- Call 2 (only if call_llm, stdin): {"phase": "finalize", "input": {...}, "llm_response": "<text>", "state": {...}, "cache_dir": "/cache"}\n'
        '  Print {"action": "answer", "answers": [...]} (sorted unique strings).\n\n'
        "Output ONLY this delimited block:\n"
        "<<<PYTHON>>>\n...code...\n<<<END_PYTHON>>>\n\n"
        f"Task contract:\n{contract_str}\n\n"
        f"{samples_text}\n\n"
        f"Full SKILL.md:\n{skill_md}\n"
        f"{fb_block}"
    )
    res = proxy_call_raw(prompt, max_tokens=1500, arm="b2_strong", phase="synthesis")
    return extract_block(res["text"], "PYTHON"), res


def summarize_cases(case_results: list[dict], prep_lat: list[float], llm_lat: list[float], llm_costs: list[float], prep_valid: int, final_valid: int) -> dict:
    """Reconstruye 100% de las métricas desde resultados individuales por consulta."""
    n = len(case_results)
    passes = sum(1 for r in case_results if r.get("passed"))
    em = sum(1 for r in case_results if r.get("em"))
    mean_f1 = sum(float(r.get("f1", 0.0)) for r in case_results) / n if n else 0.0
    return {
        "trials": n,
        "passes": passes,
        "pass_rate": round(passes / n, 4) if n else 0.0,
        "wilson_lower_95": round(wilson_lower(passes, n), 4),
        "mean_f1": round(mean_f1, 4),
        "exact_matches": em,
        "prep_valid": prep_valid,
        "final_valid": final_valid,
        "coverage_wilson_95": round(wilson_lower(final_valid, n), 4),
        "prep_p50_ms": int(max(1, round(statistics.median(prep_lat)))) if prep_lat else 50,
        "prep_p95_ms": int(max(1, round(max(prep_lat)))) if prep_lat else 100,
        "llm_p50_ms": int(max(1, round(statistics.median(llm_lat)))) if llm_lat else 1,
        "llm_p95_ms": int(max(1, round(max(llm_lat)))) if llm_lat else 1,
        "mean_exec_usd": round(sum(llm_costs) / len(llm_costs), 6) if llm_costs else 0.0,
        "dev_eval_cost_usd": round(sum(llm_costs), 6),
        "cases": case_results,
    }


def eval_pure_x1(work_dir: Path, rel_script: str, dev_cases: list[dict]) -> dict:
    case_results = []
    lats = []
    valid = 0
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
            out, ms = run_docker_python(work_dir, rel_script, ctx_in)
            lats.append(ms)
            parsed = json.loads(out)
            answers = parsed.get("answers", [])
            if isinstance(answers, list):
                valid += 1
            else:
                answers = []
            f1, em = compute_f1_em(answers, c["expected"])
            case_results.append(
                {
                    "id": c["id"],
                    "task_type": c["task_type"],
                    "f1": round(f1, 4),
                    "em": em,
                    "passed": f1 >= PASS_F1_THRESHOLD,
                    "pred": answers,
                    "elapsed_ms": round(ms, 1),
                    "cost_usd": 0.0,
                }
            )
        except Exception as exc:
            case_results.append(
                {"id": c["id"], "task_type": c["task_type"], "f1": 0.0, "em": False, "passed": False, "error": str(exc)[:200], "cost_usd": 0.0}
            )
    return summarize_cases(case_results, lats, [], [], valid, valid)


def eval_hybrid_skillc(cand_id: str, work_dir: Path, prep_rel: str, prompt_template: str, dev_cases: list[dict]) -> dict:
    case_results = []
    prep_lats = []
    llm_lats = []
    llm_costs = []
    prep_valid = 0
    llm_valid = 0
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
            prep_out, prep_ms = run_docker_python(work_dir, prep_rel, ctx_in)
            prep_lats.append(prep_ms)
            json.loads(prep_out)
            prep_valid += 1
        except Exception as exc:
            case_results.append(
                {"id": c["id"], "task_type": c["task_type"], "f1": 0.0, "em": False, "passed": False, "error": f"prep: {exc}"[:200], "cost_usd": 0.0}
            )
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
            llm_res = proxy_call_exec(prompt_template, ctx_llm, arm=f"skillc_{cand_id}", phase="dev_eval", max_tokens=240)
            llm_ms = (time.perf_counter() - t0) * 1000.0
            llm_lats.append(llm_ms)
            llm_costs.append(float(llm_res["cost_usd"]))
            parsed = json.loads(llm_res["payload"])
            answers = parsed.get("answers", [])
            if isinstance(answers, list):
                llm_valid += 1
            else:
                answers = []
            f1, em = compute_f1_em(answers, c["expected"])
            case_results.append(
                {
                    "id": c["id"],
                    "task_type": c["task_type"],
                    "f1": round(f1, 4),
                    "em": em,
                    "passed": f1 >= PASS_F1_THRESHOLD,
                    "pred": answers,
                    "prep_ms": round(prep_ms, 1),
                    "llm_ms": round(llm_ms, 1),
                    "cost_usd": llm_res["cost_usd"],
                    "in_tokens": llm_res["input_tokens"],
                    "out_tokens": llm_res["output_tokens"],
                }
            )
        except Exception as exc:
            case_results.append(
                {"id": c["id"], "task_type": c["task_type"], "f1": 0.0, "em": False, "passed": False, "error": f"llm: {exc}"[:200], "cost_usd": 0.0}
            )
    return summarize_cases(case_results, prep_lats, llm_lats, llm_costs, prep_valid, llm_valid)


def eval_b2_strong(b2_dir: Path, dev_cases: list[dict]) -> dict:
    case_results = []
    lats = []
    costs = []
    valid = 0
    cache_dir = b2_dir / "b2_cache"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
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
                    max_tokens=min(int(msg1.get("max_tokens", 240)), 240),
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
            if isinstance(answers, list):
                valid += 1
            else:
                answers = []
            ms = (time.perf_counter() - t0) * 1000.0
            lats.append(ms)
            costs.append(case_cost)
            f1, em = compute_f1_em(answers, c["expected"])
            case_results.append(
                {
                    "id": c["id"],
                    "task_type": c["task_type"],
                    "f1": round(f1, 4),
                    "em": em,
                    "passed": f1 >= PASS_F1_THRESHOLD,
                    "pred": answers,
                    "elapsed_ms": round(ms, 1),
                    "cost_usd": round(case_cost, 6),
                    "in_tokens": in_tok,
                    "out_tokens": out_tok,
                }
            )
        except Exception as exc:
            case_results.append(
                {"id": c["id"], "task_type": c["task_type"], "f1": 0.0, "em": False, "passed": False, "error": str(exc)[:200], "cost_usd": round(case_cost, 6)}
            )
    return summarize_cases(case_results, lats, [], costs, valid, valid)


def build_manifest_pipeline_joint(
    compiled_dir: Path,
    skill_md_sha: str,
    candidates: list[dict],
    contract: dict,
) -> Path:
    """Construye manifiesto multi-estrategia usando PipelineJoint (nunca Deterministic(1.0))."""
    executors = []
    # Script passthrough genérico para cand_a en u_prep (u_extract ejecuta cand_a_x1.py)
    passthrough_rel = "artifacts/cand_a_passthrough.py"
    passthrough_code = "import json, sys\njson.load(sys.stdin)\nprint(json.dumps({'mode': 'pure_x1'}))\n"
    (compiled_dir / passthrough_rel).write_bytes(passthrough_code.encode("utf-8"))
    passthrough_sha = sha256_bytes(passthrough_code.encode("utf-8"))

    for cand in candidates:
        cid = cand["candidate_id"]
        prof = cand["best_profile"]
        n = prof["trials"]
        build_half = round(cand["total_search_cost_usd"] / 2.0, 6)

        if cand["kind"] == "pure_x1":
            prep_rel = passthrough_rel
            prep_sha = passthrough_sha
            prep_ok = True
        else:
            prep_rel = cand["prep_rel"]
            prep_sha = cand["prep_sha256"]
            prep_ok = prof["prep_valid"] == n and n > 0

        prep_qual = (
            {
                "kind": "pipeline_joint",
                "absorbed_by": "u_extract",
                "note": "end-to-end quality measured jointly at terminal unit u_extract (no standalone deterministic guarantee)",
            }
            if prep_ok
            else {"kind": "empirical", "successes": prof["prep_valid"], "trials": n}
        )
        prep_cov = (
            {
                "kind": "pipeline_joint",
                "absorbed_by": "u_extract",
                "note": "intermediate unit JSON validity verified on dev; end-to-end coverage measured at u_extract",
            }
            if prep_ok
            else {"kind": "empirical", "successes": prof["prep_valid"], "trials": n}
        )

        executors.append(
            {
                "executor": {
                    "id": f"x1_{cid}_prep",
                    "unit_id": "u_prep",
                    "class": "x1_code",
                    "description": f"Candidate {cid} preprocessing stage",
                    "output_tags": [f"strat_{cid}"],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_05_dev_n9:{MODEL}",
                        "version": "v1",
                        "validity_domain": contract["skill_id"],
                        "quality": prep_qual,
                        "coverage": prep_cov,
                        "cost": {"build_usd": build_half, "exec_usd": 0.0, "verify_usd": 0.0},
                        "latency_p50_ms": prof["prep_p50_ms"] if cand["kind"] != "pure_x1" else 1,
                        "latency_p95_ms": prof["prep_p95_ms"] if cand["kind"] != "pure_x1" else 1,
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {
                    "adapter": "subprocess",
                    "command": "python3",
                    "args": [prep_rel],
                    "requires_isolation": True,
                },
                "artifacts": [{"path": prep_rel, "sha256": prep_sha}],
            }
        )

        if cand["kind"] == "pure_x1":
            executors.append(
                {
                    "executor": {
                        "id": f"x1_{cid}_extract",
                        "unit_id": "u_extract",
                        "class": "x1_code",
                        "description": f"Candidate {cid} pure deterministic solver",
                        "output_tags": [],
                        "required_upstream_tags": [f"strat_{cid}"],
                        "profile": {
                            "origin": "measured",
                            "provenance": f"c5_05_dev_n9:{MODEL}",
                            "version": "v1",
                            "validity_domain": contract["skill_id"],
                            "quality": {"kind": "empirical", "successes": prof["passes"], "trials": n},
                            "coverage": {"kind": "empirical", "successes": prof["final_valid"], "trials": n},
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
                        "args": [cand["script_rel"]],
                        "requires_isolation": True,
                    },
                    "artifacts": [{"path": cand["script_rel"], "sha256": cand["script_sha256"]}],
                }
            )
        else:
            executors.append(
                {
                    "executor": {
                        "id": f"x3_{cid}_extract",
                        "unit_id": "u_extract",
                        "class": "x3_small_llm",
                        "description": f"Candidate {cid} residual LLM extraction",
                        "output_tags": [],
                        "required_upstream_tags": [f"strat_{cid}"],
                        "profile": {
                            "origin": "measured",
                            "provenance": f"c5_05_dev_n9:{MODEL}",
                            "version": "v1",
                            "validity_domain": contract["skill_id"],
                            "quality": {"kind": "empirical", "successes": prof["passes"], "trials": n},
                            "coverage": {"kind": "empirical", "successes": prof["final_valid"], "trials": n},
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
                "description": "Final extraction stage (X1 or X3)",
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
            "min_quality": MIN_QUALITY,
            "min_coverage": MIN_COVERAGE,
            "max_latency_p95_ms": contract["max_latency_p95_ms"],
            "confidence_z": 1.96,
        },
    }
    mpath = compiled_dir / "skillc.manifest.json"
    mpath.write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return mpath


def main() -> None:
    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()

    dev_cases = load_dev_cases_n9()
    samples_text = build_structural_samples(dev_cases)
    skill_md = SKILL_MD_PATH.read_text(encoding="utf-8")
    skill_md_sha = sha256_bytes(SKILL_MD_PATH.read_bytes())
    contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    contract["min_quality"] = MIN_QUALITY
    contract["min_coverage"] = MIN_COVERAGE
    contract_str = json.dumps(contract, indent=2)

    compiled_dir = EXP_DIR / "dev_compiled"
    if compiled_dir.exists():
        shutil.rmtree(compiled_dir)
    (compiled_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_MD_PATH, compiled_dir / "SKILL.md")

    print(f"=== BLOQUE 1 C5.05: dev n={len(dev_cases)}, SKILL.md={len(skill_md)}B, cap=${BLOCK1_HARD_CAP_USD:.2f} ===")
    candidates = []

    # 1) Candidate S_A: Pure X1 ($0 eval)
    print("\n[1/4] Candidata skillc S_A (código determinista puro X1, máx 2 intentos)...")
    sa_attempts = []
    sa_best = None
    fb = ""
    for att in range(1, MAX_ATTEMPTS + 1):
        code, sres = synthesize_skillc_pure_x1(skill_md, contract_str, samples_text, fb)
        rel = f"artifacts/cand_a_att{att}.py"
        (compiled_dir / rel).write_bytes(code.encode("utf-8"))
        prof = eval_pure_x1(compiled_dir, rel, dev_cases)
        ovf = detect_dev_overfitting(code)
        sa_attempts.append({"attempt": att, "synth_usd": sres["cost_usd"], "overfit_tokens": ovf, "profile": prof})
        print(f"    att {att}: pass={prof['passes']}/9 (W95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, valid={prof['final_valid']}/9, synth=${sres['cost_usd']:.5f}, overfit={ovf}")
        if sa_best is None or (prof["passes"], prof["mean_f1"]) > (sa_best["profile"]["passes"], sa_best["profile"]["mean_f1"]):
            sa_best = {"rel": rel, "code": code, "profile": prof, "overfit_tokens": ovf}
        if prof["passes"] >= 9:
            break
        fb = build_dev_feedback(dev_cases, prof["cases"])
    final_a_rel = "artifacts/cand_a_x1.py"
    (compiled_dir / final_a_rel).write_bytes(sa_best["code"].encode("utf-8"))
    candidates.append(
        {
            "candidate_id": "cand_a",
            "kind": "pure_x1",
            "script_rel": final_a_rel,
            "script_sha256": sha256_bytes(sa_best["code"].encode("utf-8")),
            "overfit_tokens": sa_best["overfit_tokens"],
            "attempts": sa_attempts,
            "total_search_cost_usd": round(sum(a["synth_usd"] + a["profile"]["dev_eval_cost_usd"] for a in sa_attempts), 6),
            "best_profile": sa_best["profile"],
        }
    )

    # 2) & 3) Hybrid candidates S_B and S_C
    hybrid_specs = [
        ("cand_b", "Generic lexical retrieval (BM25/TF-IDF/token overlap over [DOC]/[MEETING]/[SLACK]/[PR] blocks, prioritizing blocks matching question keywords and latest dates) + compact top-K context to small LLM."),
        ("cand_c", "Generic structural parser & dynamic alias resolver (parses [DOC]/[MEETING]/[SLACK]/[PR] headers, dynamically extracts any internal codename/alias linked to the target product from the artifacts themselves without hardcoding, filters by task_type & latest date) + compact structured context to small LLM."),
    ]
    for idx, (cid, fdesc) in enumerate(hybrid_specs, start=2):
        print(f"\n[{idx}/4] Candidata skillc {cid} (máx 2 intentos)...")
        atts = []
        best = None
        fb = ""
        for att in range(1, MAX_ATTEMPTS + 1):
            try:
                py_code, tmpl, sres = synthesize_skillc_hybrid(cid, fdesc, skill_md, contract_str, samples_text, fb)
            except Exception as exc:
                print(f"    att {att} síntesis abortada: {exc}")
                break
            rel = f"artifacts/{cid}_att{att}.py"
            (compiled_dir / rel).write_bytes(py_code.encode("utf-8"))
            prof = eval_hybrid_skillc(cid, compiled_dir, rel, tmpl, dev_cases)
            ovf = detect_dev_overfitting(py_code + "\n" + tmpl)
            atts.append({"attempt": att, "synth_usd": sres["cost_usd"], "overfit_tokens": ovf, "profile": prof})
            print(f"    att {att}: pass={prof['passes']}/9 (W95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, valid={prof['final_valid']}/9, eval=${prof['dev_eval_cost_usd']:.5f}, overfit={ovf}")
            if best is None or (prof["passes"], prof["mean_f1"]) > (best["profile"]["passes"], best["profile"]["mean_f1"]):
                best = {"code": py_code, "tmpl": tmpl, "profile": prof, "overfit_tokens": ovf}
            if prof["passes"] >= 9:
                break
            fb = build_dev_feedback(dev_cases, prof["cases"])
        if best is not None:
            final_rel = f"artifacts/{cid}_prep.py"
            (compiled_dir / final_rel).write_bytes(best["code"].encode("utf-8"))
            candidates.append(
                {
                    "candidate_id": cid,
                    "kind": "hybrid",
                    "prep_rel": final_rel,
                    "prep_sha256": sha256_bytes(best["code"].encode("utf-8")),
                    "prompt_template": best["tmpl"],
                    "overfit_tokens": best["overfit_tokens"],
                    "attempts": atts,
                    "total_search_cost_usd": round(sum(a["synth_usd"] + a["profile"]["dev_eval_cost_usd"] for a in atts), 6),
                    "best_profile": best["profile"],
                }
            )

    # 4) Comparador B2-hybrid-strong (paridad total: mismo SKILL.md completo, contrato, muestras, 2 intentos)
    print("\n[4/4] Comparador B2-hybrid-strong (máx 2 intentos, paridad total)...")
    b2_dir = EXP_DIR / "dev_b2"
    if b2_dir.exists():
        shutil.rmtree(b2_dir)
    b2_dir.mkdir(parents=True, exist_ok=True)
    b2_attempts = []
    b2_best = None
    fb = ""
    for att in range(1, MAX_ATTEMPTS + 1):
        try:
            code, sres = synthesize_b2_strong(skill_md, contract_str, samples_text, fb)
        except Exception as exc:
            print(f"    att {att} síntesis B2 abortada: {exc}")
            break
        (b2_dir / "b2_solver.py").write_bytes(code.encode("utf-8"))
        prof = eval_b2_strong(b2_dir, dev_cases)
        ovf = detect_dev_overfitting(code)
        b2_attempts.append({"attempt": att, "synth_usd": sres["cost_usd"], "overfit_tokens": ovf, "profile": prof})
        print(f"    att {att}: pass={prof['passes']}/9 (W95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, valid={prof['final_valid']}/9, eval=${prof['dev_eval_cost_usd']:.5f}, overfit={ovf}")
        if b2_best is None or (prof["passes"], prof["mean_f1"]) > (b2_best["profile"]["passes"], b2_best["profile"]["mean_f1"]):
            b2_best = {"code": code, "profile": prof, "overfit_tokens": ovf}
        if prof["passes"] >= 9:
            break
        fb = build_dev_feedback(dev_cases, prof["cases"])
    if b2_best is not None:
        (b2_dir / "b2_solver.py").write_bytes(b2_best["code"].encode("utf-8"))

    # Ensamblar manifiesto multi-candidato y ejecutar SkillEngine real (register + plan)
    print("\n=== Evaluando puerta obligatoria en SkillEngine (min_q=0.40, min_cov=0.65) ===")
    mpath = build_manifest_pipeline_joint(compiled_dir, skill_md_sha, candidates, contract)
    pol = EXP_DIR / "dev_policy.json"
    pol.write_bytes(
        (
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
            + "\n"
        ).encode("utf-8")
    )
    binp = str(ROOT / "target/debug/skillc.exe")
    sdir = EXP_DIR / "dev_state"
    if sdir.exists():
        shutil.rmtree(sdir)
    reg = subprocess.run([binp, "register", str(compiled_dir), "--state", str(sdir)], capture_output=True, text=True, timeout=30)
    plan = subprocess.run(
        [
            binp,
            "plan",
            contract["skill_id"],
            "--policy",
            str(pol),
            "--horizon",
            "100",
            "--state",
            str(sdir),
            "--docker-image",
            DOCKER_IMAGE,
            "--llm-exec-cmd",
            f"{sys.executable} {PROXY_SCRIPT} --mode exec",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    print(f"    skillc register rc={reg.returncode} | skillc plan rc={plan.returncode}")

    # Si plan rc==0, verificar también ejecución real `skillc execute` en 1 caso dev (sin tocar holdout_v2)
    exec_check = None
    if reg.returncode == 0 and plan.returncode == 0:
        req_path = EXP_DIR / "dev_exec_check_req.json"
        c0 = dev_cases[0]
        req_path.write_bytes(
            json.dumps(
                {
                    "request_id": "dev-gate-check-1",
                    "input_json": {
                        "product": c0["product"],
                        "task_type": c0["task_type"],
                        "question": c0["question"],
                        "raw_artifacts": c0["raw_artifacts"],
                    },
                    "files": {},
                    "principal_scope": {},
                    "raw_text": None,
                },
                ensure_ascii=False,
            ).encode("utf-8")
        )
        env_exec = os.environ.copy()
        env_exec["C5_05_LEDGER_PATH"] = str(LEDGER_PATH)
        env_exec["C5_05_HARD_CAP_USD"] = str(BLOCK1_HARD_CAP_USD)
        env_exec["C5_05_ARM"] = "skillc_engine_gate"
        env_exec["C5_05_PHASE"] = "gate_execute"
        env_exec["C5_05_MAX_TOKENS"] = "240"
        ex = subprocess.run(
            [
                binp,
                "execute",
                contract["skill_id"],
                "--request",
                str(req_path),
                "--policy",
                str(pol),
                "--horizon",
                "100",
                "--state",
                str(sdir),
                "--docker-image",
                DOCKER_IMAGE,
                "--llm-exec-cmd",
                f"{sys.executable} {PROXY_SCRIPT} --mode exec",
            ],
            capture_output=True,
            text=True,
            env=env_exec,
            timeout=90,
        )
        exec_check = {"rc": ex.returncode, "stdout": ex.stdout.strip()[:1200], "stderr": ex.stderr.strip()[:400]}
        print(f"    skillc execute gate check rc={ex.returncode}")

    # Reconstrucción exacta de contabilidad desde dev_ledger.jsonl
    ledger = [
        json.loads(line)
        for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok"), 6)
    skillc_search_usd = round(sum(c["total_search_cost_usd"] for c in candidates), 6)
    b2_search_usd = round(sum(a["synth_usd"] + a["profile"]["dev_eval_cost_usd"] for a in b2_attempts), 6)

    best_cand = max(candidates, key=lambda c: (c["best_profile"]["passes"], c["best_profile"]["mean_f1"]))
    gate_passed = (
        best_cand["best_profile"]["passes"] >= 7
        and best_cand["best_profile"]["final_valid"] == 9
        and reg.returncode == 0
        and plan.returncode == 0
        and (exec_check is not None and exec_check["rc"] == 0)
    )

    out = {
        "block1_hard_cap_usd": BLOCK1_HARD_CAP_USD,
        "total_spent_usd": total_spent,
        "within_cap": total_spent <= BLOCK1_HARD_CAP_USD,
        "holdout_v2_opened": False,
        "gate_passed_for_holdout_v2": gate_passed,
        "skillc_total_search_cost_usd": skillc_search_usd,
        "b2_total_search_cost_usd": b2_search_usd,
        "ledger_calls_ok": sum(1 for e in ledger if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger if e["status"] == "blocked_preflight"),
        "ledger_calls_error": sum(1 for e in ledger if e["status"] == "error"),
        "skillc_candidates": candidates,
        "b2_strong": {
            "attempts": b2_attempts,
            "total_search_cost_usd": b2_search_usd,
            "best_profile": b2_best["profile"] if b2_best else None,
            "overfit_tokens": b2_best["overfit_tokens"] if b2_best else [],
        },
        "skillc_engine_gate": {
            "manifest_path": str(mpath.relative_to(ROOT)),
            "register_rc": reg.returncode,
            "register_stderr": reg.stderr.strip(),
            "plan_rc": plan.returncode,
            "plan_stdout": plan.stdout.strip(),
            "plan_stderr": plan.stderr.strip(),
            "execute_check": exec_check,
        },
    }
    (EXP_DIR / "dev_phase_results.json").write_bytes(
        (json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    print(f"\n=== BLOQUE 1 FINALIZADO: spent=${total_spent:.6f} / ${BLOCK1_HARD_CAP_USD:.2f} | GATE_PASSED={gate_passed} ===")


if __name__ == "__main__":
    main()
