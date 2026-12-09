"""C5.06.02 — Microexperimento de transferencia desde traza reconstruida `dev_q02` (<= $0.10 USD).

Cumple estrictamente la Enmienda 1 de `docs/research/C5.06.02-transfer-preregistration.md`:
  - Modelo único: `claude-haiku-4-5-20251001` para B2-A, B2-B y Skillc-B.
  - Tope duro pre-flight: $0.10 USD (cota 1 byte/token + 256, bloqueo atómico, ledger único JSONL).
  - Paridad estricta B2-B <-> Skillc-B: misma traza reconstruida pura de `dev_q02` SIN `substitution_opportunities` manuales.
  - Separación estricta: `dev_q02` = demostración; `dev_q01` y `dev_q03` = transferencia independiente (`n=2`, Wilson máx 0.3424).
  - Aislamiento Docker simétrico (--network none --read-only, montando SOLO `/data/product.json:ro` y `/data/employee.json:ro`, sin ANTHROPIC_API_KEY).
  - JSON estricto (`strict_json_valid`) sin fallback regex; 0 ediciones manuales; `holdout_v2` NO se abre.
  - `SkillEngine` (`skillc register` + `skillc plan`) con `PipelineJoint` y umbrales congelados (`min_quality=0.40`, `min_coverage=0.65`), registrando abstenciones reales sin rebajar umbrales.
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
PROXY_SCRIPT = ROOT / "scripts/c5_05_llm_proxy.py"
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
SKILL_MD_PATH = DATA_DIR.parent / "skills/enterprise-artifact-search/SKILL.md"
DEV_DS_PATH = ROOT / "experiments/c3/results/dev_dataset.json"
DEV_REFS_PATH = ROOT / "experiments/c3/evaluation/dev_references.json"
SPLIT_PATH = ROOT / "experiments/c3/evaluation/split.json"
RECON_TRACE_PATH = EXP_DIR / "dev_q02_reconstructed_trace.json"
LEDGER_PATH = EXP_DIR / "transfer_microexp_ledger.jsonl"
OUT_RESULTS_PATH = EXP_DIR / "transfer_microexp_results.json"

DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
MODEL = "claude-haiku-4-5-20251001"
HARD_CAP_USD = 0.10
TRACE_ACQUISITION_COST_USD = 0.050080
DEMO_QID = "dev_q02"
TRANSFER_QIDS = ["dev_q01", "dev_q03"]


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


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


def parse_strict_answers_json(raw_text: str) -> tuple[list[str], bool, str | None]:
    """Valida JSON estricto con esquema exacto {'answers': [str, ...]} sin fallback regex."""
    try:
        obj = json.loads(raw_text.strip())
    except json.JSONDecodeError as exc:
        return [], False, f"JSONDecodeError: {exc}"
    if not isinstance(obj, dict) or "answers" not in obj:
        return [], False, "Missing 'answers' key or root is not dict"
    ans = obj["answers"]
    if not isinstance(ans, list) or not all(isinstance(x, str) for x in ans):
        return [], False, "'answers' must be list[str]"
    return sorted({x.strip() for x in ans if x.strip()}), True, None


def compute_f1_em(pred: list[str], expected: list[str]) -> tuple[float, float, float, bool]:
    p_set = {x.strip() for x in pred if x.strip()}
    e_set = {x.strip() for x in expected if x.strip()}
    inter = len(p_set & e_set)
    prec = inter / len(p_set) if p_set else (1.0 if not e_set else 0.0)
    rec = inter / len(e_set) if e_set else (1.0 if not p_set else 0.0)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return round(f1, 4), round(prec, 4), round(rec, 4), p_set == e_set


def build_pure_reconstructed_trace_text() -> str:
    """Construye la representación pura de la traza reconstruida de dev_q02 (SIN substitution_opportunities manuales)."""
    doc = json.loads(RECON_TRACE_PATH.read_text(encoding="utf-8"))
    lines = [
        "RECONSTRUCTED SUCCESSFUL EXECUTION TRACE (origin: reconstructed_from_frozen_data):",
        f"Demo query: product={doc['product']}, task_type={doc['task_type']}, question={doc['question']}",
        "Final verified answer on demo: F1=1.00 (2/2 employee IDs).",
    ]
    for t in doc["reconstructed_turns"]:
        lines.append(f"\n[Turn {t['turn']}]")
        for tc in t["tool_calls"]:
            out_excerpt = tc["reconstructed_full_output"][:650].replace("\r", "")
            lines.append(
                f"  TOOL {tc['tool']}({json.dumps(tc['input'], ensure_ascii=False)}) -> "
                f"({len(tc['reconstructed_full_output'])} chars): {out_excerpt}"
            )
        if t["assistant_text"]:
            lines.append(f"  ASSISTANT: {t['assistant_text'][:350]}")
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
        raise RuntimeError(f"Proxy raw rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()}")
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
        raise RuntimeError(f"Proxy exec rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(proc.stdout.decode("utf-8"))


def run_docker_python_with_data(
    work_dir: Path,
    rel_script: str,
    stdin_obj: dict,
    product_name: str,
    dev_allowlist: set[str],
    extra_rw_dir: Path | None = None,
    timeout_s: int = 30,
) -> tuple[str, float]:
    """Ejecuta código en Docker (--network none --read-only, sin API key) montando SOLO el producto dev + employee.json."""
    if product_name not in dev_allowlist:
        raise PermissionError(f"Producto '{product_name}' fuera de allowlist dev")
    prod_file = (DATA_DIR / "products" / f"{product_name}.json").resolve()
    emp_file = (DATA_DIR / "metadata" / "employee.json").resolve()
    t0 = time.perf_counter()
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
        f"{str(work_dir.resolve())}:/work:ro",
        "-v",
        f"{str(prod_file)}:/data/product.json:ro",
        "-v",
        f"{str(emp_file)}:/data/employee.json:ro",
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
    ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0:
        raise RuntimeError(f"Docker rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace').strip()[:250]}")
    return proc.stdout.decode("utf-8").strip(), ms


CONTRACT_TEXT = json.dumps(
    {
        "skill_id": "enterprise-artifact-search-transfer",
        "task_description": (
            "Given a product name, a doc_reviewers question, and read-only JSON files "
            "`/data/product.json` (containing documents, meeting_transcripts, meeting_chats, slack, urls for THAT product) "
            "and `/data/employee.json` (mapping eid_... -> {name, ...}), return STRICT raw JSON "
            "`{\"answers\": [\"eid_...\", ...]}` containing the sorted unique employee IDs of the author and key reviewers "
            "(who gave substantive feedback or suggestions, excluding brief thank-you replies) of the latest document of the requested type."
        ),
        "input_paths": {
            "product_json_path": "/data/product.json",
            "employee_json_path": "/data/employee.json",
        },
        "output_schema": {"answers": ["eid_..."]},
        "strict_json_required": True,
        "allowed_effects": ["READ_TASK", "NETWORK"],
    },
    indent=2,
)


def synthesize_b2(arm: str, skill_md: str, trace_text: str | None) -> tuple[str, dict]:
    trace_block = f"\n\n{trace_text}\n" if trace_text else ""
    prompt = (
        "You are an expert software engineer building a generic, reusable Python 3 stdlib solver (<= 85 lines, no docstrings).\n"
        "IMPORTANT: Must generalize to ANY unseen product (NEVER hardcode product names, aliases, or employee IDs).\n"
        "Your script runs in read-only Docker without network, with `/data/product.json` and `/data/employee.json` mounted read-only,\n"
        "communicating with an external LLM proxy via stdin/stdout JSON:\n"
        '- Call 1 (stdin): {"phase": "prepare", "input": {"product", "task_type", "question", "product_json_path", "employee_json_path"}, "cache_dir": "/cache"}\n'
        '  Print EITHER {"action": "answer", "answers": ["eid_...", ...]}\n'
        '  OR {"action": "call_llm", "prompt": "<compact prompt <= 4500 chars asking for STRICT raw JSON {\\"answers\\": [...]}>", "max_tokens": 260, "state": {...}}.\n'
        '- Call 2 (only if call_llm, stdin): {"phase": "finalize", "input": {...}, "llm_response": "<raw text>", "state": {...}, "cache_dir": "/cache"}\n'
        '  Print STRICT JSON {"action": "answer", "answers": ["eid_...", ...]} (sorted unique strings).\n\n'
        "Output ONLY this delimited block:\n"
        "<<<PYTHON>>>\n...code...\n<<<END_PYTHON>>>\n\n"
        f"Contract:\n{CONTRACT_TEXT}\n\n"
        f"Full SKILL.md:\n{skill_md}"
        f"{trace_block}"
    )
    res = proxy_call_raw(prompt, max_tokens=2200, arm=arm, phase="synthesis")
    return extract_block(res["text"], "PYTHON"), res


def synthesize_skillc_b_x1(skill_md: str, trace_text: str) -> tuple[str, dict]:
    prompt = (
        "You are skillc's experience-guided compiler synthesizing Candidate 1 (`skillc_b_x1`): a pure deterministic Python 3 stdlib executor (X1, $0 LLM cost).\n"
        "IMPORTANT: Must generalize to ANY unseen product (NEVER hardcode product names, aliases, or employee IDs).\n"
        "Read JSON from stdin: {\"included_inputs\": {\"product\", \"task_type\", \"question\", \"product_json_path\", \"employee_json_path\"}}\n"
        "Read `/data/product.json` and `/data/employee.json` and print STRICT raw JSON: {\"answers\": [\"eid_...\", ...]} (sorted unique).\n"
        "Output ONLY this delimited block (<= 85 lines, concise, no docstrings):\n"
        "<<<PYTHON>>>\n...code...\n<<<END_PYTHON>>>\n\n"
        f"Contract:\n{CONTRACT_TEXT}\n\n"
        f"Full SKILL.md:\n{skill_md}\n\n"
        f"{trace_text}\n"
    )
    res = proxy_call_raw(prompt, max_tokens=2200, arm="skillc_b_x1", phase="synthesis")
    return extract_block(res["text"], "PYTHON"), res


def synthesize_skillc_b_hybrid(skill_md: str, trace_text: str) -> tuple[str, str, dict]:
    prompt = (
        "You are skillc's experience-guided compiler synthesizing Candidate 2 (`skillc_b_hybrid`): a 2-unit pipeline (X1 deterministic data/entity preparation + X3 small LLM residual judgment).\n"
        "IMPORTANT: Must generalize to ANY unseen product (NEVER hardcode product names, aliases, or employee IDs).\n"
        "Output EXACTLY two delimited blocks (keep Python <= 80 lines, concise, no docstrings):\n"
        "<<<PYTHON>>>\n"
        "# Python 3 stdlib reading stdin: {\"included_inputs\": {\"product\", \"task_type\", \"question\", \"product_json_path\", \"employee_json_path\"}}\n"
        "# Read `/data/product.json` and `/data/employee.json`, extract the relevant latest document metadata, linked meeting transcript(s),\n"
        "# disambiguated participant name->eid mapping, and any relevant excerpts, keeping JSON <= 4500 chars.\n"
        "# Print ONE valid JSON object to stdout.\n"
        "<<<END_PYTHON>>>\n"
        "<<<PROMPT>>>\n"
        "Concise prompt for a small LLM reading the compact upstream JSON to decide author + key substantive reviewers and return ONLY STRICT raw JSON {\"answers\": [\"eid_...\", ...]} (sorted unique, no markdown fences, no extra text).\n"
        "<<<END_PROMPT>>>\n\n"
        f"Contract:\n{CONTRACT_TEXT}\n\n"
        f"Full SKILL.md:\n{skill_md}\n\n"
        f"{trace_text}\n"
    )
    res = proxy_call_raw(prompt, max_tokens=2200, arm="skillc_b_hybrid", phase="synthesis")
    return extract_block(res["text"], "PYTHON"), extract_block(res["text"], "PROMPT"), res


def eval_b2_arm(arm: str, b2_dir: Path, cases: list[dict], dev_allowlist: set[str]) -> list[dict]:
    results = []
    cache_dir = b2_dir / "cache"
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    for c in cases:
        inp = {
            "product": c["product"],
            "task_type": c["task_type"],
            "question": c["question"],
            "product_json_path": "/data/product.json",
            "employee_json_path": "/data/employee.json",
        }
        t0 = time.perf_counter()
        cost = 0.0
        in_tok = 0
        out_tok = 0
        llm_calls = 0
        err = None
        strict_ok = False
        pred: list[str] = []
        try:
            out1, _ = run_docker_python_with_data(
                b2_dir,
                "b2_solver.py",
                {"phase": "prepare", "input": inp, "cache_dir": "/cache"},
                c["product"],
                dev_allowlist,
                extra_rw_dir=cache_dir,
            )
            msg1 = json.loads(out1)
            if msg1.get("action") == "call_llm":
                llm_calls = 1
                llm_res = proxy_call_raw(
                    prompt=msg1["prompt"],
                    max_tokens=min(int(msg1.get("max_tokens", 260)), 260),
                    arm=arm,
                    phase=f"eval_{c['role']}",
                )
                cost += float(llm_res["cost_usd"])
                in_tok += int(llm_res["input_tokens"])
                out_tok += int(llm_res["output_tokens"])
                out2, _ = run_docker_python_with_data(
                    b2_dir,
                    "b2_solver.py",
                    {
                        "phase": "finalize",
                        "input": inp,
                        "llm_response": llm_res["text"],
                        "state": msg1.get("state", {}),
                        "cache_dir": "/cache",
                    },
                    c["product"],
                    dev_allowlist,
                    extra_rw_dir=cache_dir,
                )
                msg2 = json.loads(out2)
                if isinstance(msg2, dict) and msg2.get("action") == "answer":
                    pred, strict_ok, err = parse_strict_answers_json(json.dumps({"answers": msg2.get("answers")}))
                else:
                    err = "Invalid finalize action/schema"
            elif msg1.get("action") == "answer":
                pred, strict_ok, err = parse_strict_answers_json(json.dumps({"answers": msg1.get("answers")}))
            else:
                err = f"Unknown action: {msg1.get('action')}"
        except Exception as exc:
            err = str(exc)[:250]
        ms = round((time.perf_counter() - t0) * 1000.0, 1)
        f1, prec, rec, em = compute_f1_em(pred, c["expected"]) if strict_ok else (0.0, 0.0, 0.0, False)
        results.append(
            {
                "query_id": c["id"],
                "role": c["role"],
                "product": c["product"],
                "strict_json_valid": strict_ok,
                "f1": f1,
                "precision": prec,
                "recall": rec,
                "exact_match": em,
                "pred": pred,
                "expected": c["expected"],
                "llm_calls": llm_calls,
                "cost_usd": round(cost, 6),
                "in_tokens": in_tok,
                "out_tokens": out_tok,
                "elapsed_ms": ms,
                "error": err,
            }
        )
    return results


def eval_skillc_x1(work_dir: Path, rel_script: str, cases: list[dict], dev_allowlist: set[str]) -> list[dict]:
    results = []
    for c in cases:
        inp = {
            "product": c["product"],
            "task_type": c["task_type"],
            "question": c["question"],
            "product_json_path": "/data/product.json",
            "employee_json_path": "/data/employee.json",
        }
        err = None
        strict_ok = False
        pred: list[str] = []
        ms = 0.0
        try:
            out, ms = run_docker_python_with_data(
                work_dir,
                rel_script,
                {"included_inputs": inp, "included_upstream": {}},
                c["product"],
                dev_allowlist,
            )
            pred, strict_ok, err = parse_strict_answers_json(out)
        except Exception as exc:
            err = str(exc)[:250]
        f1, prec, rec, em = compute_f1_em(pred, c["expected"]) if strict_ok else (0.0, 0.0, 0.0, False)
        results.append(
            {
                "query_id": c["id"],
                "role": c["role"],
                "product": c["product"],
                "strict_json_valid": strict_ok,
                "f1": f1,
                "precision": prec,
                "recall": rec,
                "exact_match": em,
                "pred": pred,
                "expected": c["expected"],
                "llm_calls": 0,
                "cost_usd": 0.0,
                "in_tokens": 0,
                "out_tokens": 0,
                "elapsed_ms": round(ms, 1),
                "error": err,
            }
        )
    return results


def eval_skillc_hybrid(
    work_dir: Path, prep_rel: str, prompt_template: str, cases: list[dict], dev_allowlist: set[str]
) -> list[dict]:
    results = []
    for c in cases:
        inp = {
            "product": c["product"],
            "task_type": c["task_type"],
            "question": c["question"],
            "product_json_path": "/data/product.json",
            "employee_json_path": "/data/employee.json",
        }
        err = None
        strict_ok = False
        pred: list[str] = []
        prep_ms = 0.0
        llm_ms = 0.0
        cost = 0.0
        in_tok = 0
        out_tok = 0
        prep_valid = False
        prep_entity_recall = 0.0
        try:
            prep_out, prep_ms = run_docker_python_with_data(
                work_dir,
                prep_rel,
                {"included_inputs": inp, "included_upstream": {}},
                c["product"],
                dev_allowlist,
            )
            json.loads(prep_out)
            prep_valid = True
            low = prep_out.lower()
            found = sum(1 for e in c["expected"] if e.lower() in low)
            prep_entity_recall = round(found / len(c["expected"]), 4) if c["expected"] else 1.0

            ctx_llm = {
                "plan_id": None,
                "included_inputs": {
                    "product": c["product"],
                    "task_type": c["task_type"],
                    "question": c["question"],
                },
                "included_external_state": {},
                "included_upstream": {"u_prep": prep_out},
                "omitted_keys": ["product_json_path", "employee_json_path"],
            }
            t0 = time.perf_counter()
            llm_res = proxy_call_exec(
                prompt_template, ctx_llm, arm="skillc_b_hybrid", phase=f"eval_{c['role']}", max_tokens=260
            )
            llm_ms = (time.perf_counter() - t0) * 1000.0
            cost = float(llm_res["cost_usd"])
            in_tok = int(llm_res["input_tokens"])
            out_tok = int(llm_res["output_tokens"])
            pred, strict_ok, err = parse_strict_answers_json(llm_res["payload"])
        except Exception as exc:
            err = str(exc)[:250]
        f1, prec, rec, em = compute_f1_em(pred, c["expected"]) if strict_ok else (0.0, 0.0, 0.0, False)
        results.append(
            {
                "query_id": c["id"],
                "role": c["role"],
                "product": c["product"],
                "prep_valid": prep_valid,
                "prep_entity_recall": prep_entity_recall,
                "strict_json_valid": strict_ok,
                "f1": f1,
                "precision": prec,
                "recall": rec,
                "exact_match": em,
                "pred": pred,
                "expected": c["expected"],
                "llm_calls": 1 if cost > 0 else 0,
                "cost_usd": round(cost, 6),
                "in_tokens": in_tok,
                "out_tokens": out_tok,
                "prep_ms": round(prep_ms, 1),
                "llm_ms": round(llm_ms, 1),
                "elapsed_ms": round(prep_ms + llm_ms, 1),
                "error": err,
            }
        )
    return results


def build_and_plan_skillc_manifest(
    compiled_dir: Path,
    skill_md_sha: str,
    x1_code: str,
    x1_synth_usd: float,
    x1_transfer_res: list[dict],
    hyb_code: str,
    hyb_tmpl: str,
    hyb_synth_usd: float,
    hyb_transfer_res: list[dict],
) -> dict:
    """Construye SkillManifest con PipelineJoint usando SOLO n=2 casos de transferencia independientes."""
    # Passthrough para u_prep de x1 puro
    pt_rel = "artifacts/x1_passthrough.py"
    pt_bytes = b"import json, sys\njson.load(sys.stdin)\nprint(json.dumps({'mode': 'pure_x1'}))\n"
    (compiled_dir / pt_rel).write_bytes(pt_bytes)
    x1_rel = "artifacts/skillc_b_x1.py"
    hyb_rel = "artifacts/skillc_b_hybrid_prep.py"

    # SOLO transferencia independiente (n=2: dev_q01, dev_q03). NUNCA incluir dev_q02!
    n = len(x1_transfer_res)
    assert n == 2
    x1_pass = sum(1 for r in x1_transfer_res if r["strict_json_valid"] and r["f1"] >= 0.75)
    x1_valid = sum(1 for r in x1_transfer_res if r["strict_json_valid"])
    hyb_pass = sum(1 for r in hyb_transfer_res if r["strict_json_valid"] and r["f1"] >= 0.75)
    hyb_valid = sum(1 for r in hyb_transfer_res if r["strict_json_valid"])
    hyb_prep_valid = sum(1 for r in hyb_transfer_res if r.get("prep_valid"))
    hyb_mean_exec = statistics.mean([r["cost_usd"] for r in hyb_transfer_res]) if hyb_transfer_res else 0.002

    manifest = {
        "manifest_version": "skillc-v1",
        "skill_id": "enterprise-artifact-search-transfer",
        "origin": "compiled_from_skill_md",
        "skill_md_sha256": skill_md_sha,
        "validity_domain": "enterprise-artifact-search-transfer",
        "units": [
            {
                "id": "u_prep",
                "description": "Deterministic context preparation/entity resolution",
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
                "description": "Final extraction (X1 pure or X3 residual)",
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
        "executors": [
            {
                "executor": {
                    "id": "x1_pure_prep",
                    "unit_id": "u_prep",
                    "class": "x1_code",
                    "description": "Passthrough for pure X1 candidate",
                    "output_tags": ["strat_x1"],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_06_02_transfer_n2:{MODEL}",
                        "version": "v1",
                        "validity_domain": "enterprise-artifact-search-transfer",
                        "quality": {"kind": "pipeline_joint", "absorbed_by": "u_extract", "note": "joint quality at u_extract"},
                        "coverage": {"kind": "pipeline_joint", "absorbed_by": "u_extract", "note": "joint coverage at u_extract"},
                        "cost": {"build_usd": round((x1_synth_usd + TRACE_ACQUISITION_COST_USD) / 2.0, 6), "exec_usd": 0.0, "verify_usd": 0.0},
                        "latency_p50_ms": 1,
                        "latency_p95_ms": 1,
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {"adapter": "subprocess", "command": "python3", "args": [pt_rel], "requires_isolation": True},
                "artifacts": [{"path": pt_rel, "sha256": sha256_bytes(pt_bytes)}],
            },
            {
                "executor": {
                    "id": "x1_pure_extract",
                    "unit_id": "u_extract",
                    "class": "x1_code",
                    "description": "Pure X1 deterministic candidate",
                    "output_tags": [],
                    "required_upstream_tags": ["strat_x1"],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_06_02_transfer_n2:{MODEL}",
                        "version": "v1",
                        "validity_domain": "enterprise-artifact-search-transfer",
                        "quality": {"kind": "empirical", "successes": x1_pass, "trials": n},
                        "coverage": {"kind": "empirical", "successes": x1_valid, "trials": n},
                        "cost": {"build_usd": round((x1_synth_usd + TRACE_ACQUISITION_COST_USD) / 2.0, 6), "exec_usd": 0.0, "verify_usd": 0.0},
                        "latency_p50_ms": int(max(1, round(statistics.median([r["elapsed_ms"] for r in x1_transfer_res])))),
                        "latency_p95_ms": int(max(1, round(max([r["elapsed_ms"] for r in x1_transfer_res])))),
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {"adapter": "subprocess", "command": "python3", "args": [x1_rel], "requires_isolation": True},
                "artifacts": [{"path": x1_rel, "sha256": sha256_bytes(x1_code.encode("utf-8"))}],
            },
            {
                "executor": {
                    "id": "x1_hybrid_prep",
                    "unit_id": "u_prep",
                    "class": "x1_code",
                    "description": "Hybrid X1 preprocessing & entity resolution",
                    "output_tags": ["strat_hybrid"],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_06_02_transfer_n2:{MODEL}",
                        "version": "v1",
                        "validity_domain": "enterprise-artifact-search-transfer",
                        "quality": (
                            {"kind": "pipeline_joint", "absorbed_by": "u_extract", "note": "joint quality at u_extract"}
                            if hyb_prep_valid == n
                            else {"kind": "empirical", "successes": hyb_prep_valid, "trials": n}
                        ),
                        "coverage": (
                            {"kind": "pipeline_joint", "absorbed_by": "u_extract", "note": "joint coverage at u_extract"}
                            if hyb_prep_valid == n
                            else {"kind": "empirical", "successes": hyb_prep_valid, "trials": n}
                        ),
                        "cost": {"build_usd": round((hyb_synth_usd + TRACE_ACQUISITION_COST_USD) / 2.0, 6), "exec_usd": 0.0, "verify_usd": 0.0},
                        "latency_p50_ms": int(max(1, round(statistics.median([r.get("prep_ms", 50) for r in hyb_transfer_res])))),
                        "latency_p95_ms": int(max(1, round(max([r.get("prep_ms", 100) for r in hyb_transfer_res])))),
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {"adapter": "subprocess", "command": "python3", "args": [hyb_rel], "requires_isolation": True},
                "artifacts": [{"path": hyb_rel, "sha256": sha256_bytes(hyb_code.encode("utf-8"))}],
            },
            {
                "executor": {
                    "id": "x3_hybrid_extract",
                    "unit_id": "u_extract",
                    "class": "x3_small_llm",
                    "description": "Hybrid X3 residual semantic extraction",
                    "output_tags": [],
                    "required_upstream_tags": ["strat_hybrid"],
                    "profile": {
                        "origin": "measured",
                        "provenance": f"c5_06_02_transfer_n2:{MODEL}",
                        "version": "v1",
                        "validity_domain": "enterprise-artifact-search-transfer",
                        "quality": {"kind": "empirical", "successes": hyb_pass, "trials": n},
                        "coverage": {"kind": "empirical", "successes": hyb_valid, "trials": n},
                        "cost": {"build_usd": round((hyb_synth_usd + TRACE_ACQUISITION_COST_USD) / 2.0, 6), "exec_usd": round(hyb_mean_exec, 6), "verify_usd": 0.0},
                        "latency_p50_ms": int(max(1, round(statistics.median([r.get("llm_ms", 500) for r in hyb_transfer_res])))),
                        "latency_p95_ms": int(max(1, round(max([r.get("llm_ms", 1000) for r in hyb_transfer_res])))),
                        "effects_potential": ["READ_TASK", "NETWORK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {"adapter": "llm", "model_id": MODEL, "mode": "real", "prompt_template": hyb_tmpl},
                "artifacts": [],
            },
        ],
        "cascades": [],
        "reuse_specs": [],
        "requested_verifiers": ["json_valid"],
        "default_constraints": {
            "min_quality": 0.40,
            "min_coverage": 0.65,
            "max_latency_p95_ms": 20000,
            "confidence_z": 1.96,
        },
    }
    mpath = compiled_dir / "skillc.manifest.json"
    mpath.write_bytes((json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    pol = EXP_DIR / "transfer_policy.json"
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
    sdir = EXP_DIR / "transfer_state"
    if sdir.exists():
        shutil.rmtree(sdir)
    reg = subprocess.run([binp, "register", str(compiled_dir), "--state", str(sdir)], capture_output=True, text=True, timeout=30)
    plan = subprocess.run(
        [
            binp,
            "plan",
            "enterprise-artifact-search-transfer",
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
    return {
        "manifest_path": str(mpath.relative_to(ROOT)),
        "independent_transfer_trials_n": n,
        "max_possible_wilson_95_for_n2": round(wilson_lower(2, 2), 4),
        "register_rc": reg.returncode,
        "register_stderr": reg.stderr.strip(),
        "plan_rc": plan.returncode,
        "plan_stdout": plan.stdout.strip(),
        "plan_stderr": plan.stderr.strip(),
    }


def main() -> None:
    if LEDGER_PATH.exists():
        LEDGER_PATH.unlink()

    dev_allowlist = set(json.loads(SPLIT_PATH.read_text(encoding="utf-8"))["dev_products"])
    ds_by_id = {c["query_id"]: c for c in json.loads(DEV_DS_PATH.read_text(encoding="utf-8"))["cases"]}
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]

    cases = []
    for qid, role in [(DEMO_QID, "demo"), (TRANSFER_QIDS[0], "transfer"), (TRANSFER_QIDS[1], "transfer")]:
        c = ds_by_id[qid]
        cases.append(
            {
                "id": qid,
                "role": role,
                "product": c["product"],
                "task_type": c["task_type"],
                "question": c["question"],
                "expected": sorted(set(refs[qid]["expected"])),
            }
        )

    skill_md = SKILL_MD_PATH.read_text(encoding="utf-8")
    skill_md_sha = sha256_bytes(SKILL_MD_PATH.read_bytes())
    pure_trace_text = build_pure_reconstructed_trace_text()
    print(f"=== C5.06.02 MICROEXPERIMENTO (Haiku 4.5, cap=${HARD_CAP_USD:.2f}, pure_trace={len(pure_trace_text)}B) ===")

    # 1) B2-A (sin traza)
    print("\n[1/3] B2-A (SKILL.md + contrato, SIN traza)...")
    b2a_dir = EXP_DIR / "transfer_b2_a"
    if b2a_dir.exists():
        shutil.rmtree(b2a_dir)
    b2a_dir.mkdir(parents=True, exist_ok=True)
    b2a_code, b2a_synth = synthesize_b2("b2_a", skill_md, None)
    (b2a_dir / "b2_solver.py").write_bytes(b2a_code.encode("utf-8"))
    b2a_res = eval_b2_arm("b2_a", b2a_dir, cases, dev_allowlist)
    for r in b2a_res:
        print(f"    {r['query_id']} ({r['role']}): F1={r['f1']:.4f}, strict={r['strict_json_valid']}, cost=${r['cost_usd']:.5f}, err={r['error']}")

    # 2) B2-B (con traza reconstruida pura de dev_q02)
    print("\n[2/3] B2-B (SKILL.md + contrato + traza reconstruida pura dev_q02)...")
    b2b_dir = EXP_DIR / "transfer_b2_b"
    if b2b_dir.exists():
        shutil.rmtree(b2b_dir)
    b2b_dir.mkdir(parents=True, exist_ok=True)
    b2b_code, b2b_synth = synthesize_b2("b2_b", skill_md, pure_trace_text)
    (b2b_dir / "b2_solver.py").write_bytes(b2b_code.encode("utf-8"))
    b2b_res = eval_b2_arm("b2_b", b2b_dir, cases, dev_allowlist)
    for r in b2b_res:
        print(f"    {r['query_id']} ({r['role']}): F1={r['f1']:.4f}, strict={r['strict_json_valid']}, cost=${r['cost_usd']:.5f}, err={r['error']}")

    # 3) Skillc-B (misma información exacta que B2-B; 2 candidatas: X1 puro + X1/X3 híbrido)
    print("\n[3/3] Skillc-B (misma traza pura; 2 candidatas X1 puro + X1/X3 híbrido + SkillEngine)...")
    comp_dir = EXP_DIR / "transfer_compiled"
    if comp_dir.exists():
        shutil.rmtree(comp_dir)
    (comp_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_MD_PATH, comp_dir / "SKILL.md")

    x1_code, x1_synth = synthesize_skillc_b_x1(skill_md, pure_trace_text)
    (comp_dir / "artifacts/skillc_b_x1.py").write_bytes(x1_code.encode("utf-8"))
    x1_res = eval_skillc_x1(comp_dir, "artifacts/skillc_b_x1.py", cases, dev_allowlist)
    print("  -- Candidate skillc_b_x1 (X1 pure, $0 exec):")
    for r in x1_res:
        print(f"    {r['query_id']} ({r['role']}): F1={r['f1']:.4f}, strict={r['strict_json_valid']}, err={r['error']}")

    hyb_code, hyb_tmpl, hyb_synth = synthesize_skillc_b_hybrid(skill_md, pure_trace_text)
    (comp_dir / "artifacts/skillc_b_hybrid_prep.py").write_bytes(hyb_code.encode("utf-8"))
    hyb_res = eval_skillc_hybrid(comp_dir, "artifacts/skillc_b_hybrid_prep.py", hyb_tmpl, cases, dev_allowlist)
    print("  -- Candidate skillc_b_hybrid (X1 prep + X3 residual):")
    for r in hyb_res:
        print(
            f"    {r['query_id']} ({r['role']}): F1={r['f1']:.4f}, strict={r['strict_json_valid']}, "
            f"prep_rec={r.get('prep_entity_recall')}, cost=${r['cost_usd']:.5f}, err={r['error']}"
        )

    # SkillEngine real (perfilado SOLO sobre n=2 casos independientes de transferencia)
    engine_res = build_and_plan_skillc_manifest(
        comp_dir,
        skill_md_sha,
        x1_code,
        x1_synth["cost_usd"],
        [r for r in x1_res if r["role"] == "transfer"],
        hyb_code,
        hyb_tmpl,
        hyb_synth["cost_usd"],
        [r for r in hyb_res if r["role"] == "transfer"],
    )
    print(f"\n=== SkillEngine (n=2 transferencia, min_q=0.40): register_rc={engine_res['register_rc']} | plan_rc={engine_res['plan_rc']} ===")

    ledger = [
        json.loads(line)
        for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok"), 6)

    def arm_summary(res_list: list[dict], synth_usd: float, uses_trace: bool) -> dict:
        demo = next(r for r in res_list if r["role"] == "demo")
        tr = [r for r in res_list if r["role"] == "transfer"]
        mean_tr_f1 = round(sum(r["f1"] for r in tr) / len(tr), 4)
        mean_tr_cost = round(sum(r["cost_usd"] for r in tr) / len(tr), 6)
        init_total = round(synth_usd + (TRACE_ACQUISITION_COST_USD if uses_trace else 0.0), 6)
        return {
            "demo_dev_q02_f1": demo["f1"],
            "demo_strict_json": demo["strict_json_valid"],
            "transfer_dev_q01_f1": tr[0]["f1"],
            "transfer_dev_q03_f1": tr[1]["f1"],
            "transfer_mean_f1": mean_tr_f1,
            "transfer_all_ge_075": all(r["f1"] >= 0.75 and r["strict_json_valid"] for r in tr),
            "demo_ge_085": demo["f1"] >= 0.85 and demo["strict_json_valid"],
            "transfer_mean_recurrent_cost_usd": mean_tr_cost,
            "synth_cost_usd": round(synth_usd, 6),
            "trace_acquisition_cost_usd": TRACE_ACQUISITION_COST_USD if uses_trace else 0.0,
            "total_initial_cost_usd": init_total,
            "cases": res_list,
        }

    out = {
        "phase": "C5.06.02",
        "model": MODEL,
        "hard_cap_usd": HARD_CAP_USD,
        "total_spent_this_run_usd": total_spent,
        "within_cap": total_spent <= HARD_CAP_USD,
        "holdout_v2_opened": False,
        "substitution_opportunities_passed": False,
        "ledger_calls_ok": sum(1 for e in ledger if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger if e["status"] == "blocked_preflight"),
        "ledger_calls_error": sum(1 for e in ledger if e["status"] == "error"),
        "arms": {
            "B2-A": arm_summary(b2a_res, b2a_synth["cost_usd"], uses_trace=False),
            "B2-B": arm_summary(b2b_res, b2b_synth["cost_usd"], uses_trace=True),
            "Skillc-B_x1": arm_summary(x1_res, x1_synth["cost_usd"], uses_trace=True),
            "Skillc-B_hybrid": arm_summary(hyb_res, hyb_synth["cost_usd"], uses_trace=True),
        },
        "skillc_b_total_search_cost_usd": round(
            x1_synth["cost_usd"]
            + hyb_synth["cost_usd"]
            + sum(r["cost_usd"] for r in hyb_res)
            + TRACE_ACQUISITION_COST_USD,
            6,
        ),
        "skillc_engine": engine_res,
    }
    OUT_RESULTS_PATH.write_bytes((json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(f"\n=== C5.06.02 COMPLETADO: spent=${total_spent:.6f} / ${HARD_CAP_USD:.2f} ===")


if __name__ == "__main__":
    main()
