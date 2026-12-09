"""Completa cand_c y b2_strong del Bloque 1 C5.05 conservando dev_ledger.jsonl ($0.18 cap)."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import run_dev_phase as rdp  # noqa: E402

EXP_DIR = Path(__file__).resolve().parent


def synthesize_cand_c_2600(skill_md: str, contract_str: str, samples_text: str, feedback: str = "") -> tuple[str, str, dict]:
    fb_block = (
        f"\nREPAIR FEEDBACK from dev (fix generically, DO NOT hardcode product names/aliases):\n{feedback}\n"
        if feedback
        else ""
    )
    prompt = (
        "You are skillc's neuro-symbolic compiler synthesizing ONE hybrid candidate strategy (cand_c).\n"
        "Candidate family (cand_c): Generic structural parser & dynamic alias resolver (parses [DOC]/[MEETING]/[SLACK]/[PR] headers, dynamically extracts any internal codename/alias linked to the target product from the artifacts themselves without hardcoding, filters by task_type & latest date) + compact structured context to small LLM.\n"
        "IMPORTANT: Your Python code must be 100% generic for ANY unseen product name (NEVER hardcode product names or aliases from dev samples).\n"
        "Output EXACTLY two delimited blocks (keep Python clean and concise, <= 85 lines, no docstrings):\n"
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
    res = rdp.proxy_call_raw(prompt, max_tokens=2600, arm="skillc_cand_c", phase="synthesis")
    return rdp.extract_block(res["text"], "PYTHON"), rdp.extract_block(res["text"], "PROMPT"), res


def synthesize_b2_2600(skill_md: str, contract_str: str, samples_text: str, feedback: str = "") -> tuple[str, dict]:
    fb_block = (
        f"\nREPAIR FEEDBACK from dev (fix generically, DO NOT hardcode product names/aliases):\n{feedback}\n"
        if feedback
        else ""
    )
    prompt = (
        "You are an expert software engineer building a reusable, generic Python 3 hybrid solver (<= 90 lines, stdlib only, no docstrings).\n"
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
    res = rdp.proxy_call_raw(prompt, max_tokens=2600, arm="b2_strong", phase="synthesis")
    return rdp.extract_block(res["text"], "PYTHON"), res


def main() -> None:
    prev = json.loads((EXP_DIR / "dev_phase_results.json").read_text(encoding="utf-8"))
    candidates = [c for c in prev["skillc_candidates"] if c["candidate_id"] in ("cand_a", "cand_b")]
    dev_cases = rdp.load_dev_cases_n9()
    samples_text = rdp.build_structural_samples(dev_cases)
    skill_md = rdp.SKILL_MD_PATH.read_text(encoding="utf-8")
    skill_md_sha = rdp.sha256_bytes(rdp.SKILL_MD_PATH.read_bytes())
    contract = json.loads(rdp.CONTRACT_PATH.read_text(encoding="utf-8"))
    contract["min_quality"] = rdp.MIN_QUALITY
    contract["min_coverage"] = rdp.MIN_COVERAGE
    contract_str = json.dumps(contract, indent=2)

    compiled_dir = EXP_DIR / "dev_compiled"
    print("=== Continuando Bloque 1 (conservando dev_ledger.jsonl, cap=$0.18) ===")

    # 1) Completar cand_c (máx 2 intentos)
    print("\n[3/4] Candidata skillc cand_c (max_tokens=2600, máx 2 intentos)...")
    c_atts = []
    c_best = None
    fb = ""
    for att in range(1, 3):
        try:
            py_code, tmpl, sres = synthesize_cand_c_2600(skill_md, contract_str, samples_text, fb)
        except Exception as exc:
            print(f"    cand_c att {att} abortada: {exc}")
            break
        rel = f"artifacts/cand_c_att{att}.py"
        (compiled_dir / rel).write_bytes(py_code.encode("utf-8"))
        prof = rdp.eval_hybrid_skillc("cand_c", compiled_dir, rel, tmpl, dev_cases)
        ovf = rdp.detect_dev_overfitting(py_code + "\n" + tmpl)
        c_atts.append({"attempt": att, "synth_usd": sres["cost_usd"], "overfit_tokens": ovf, "profile": prof})
        print(f"    att {att}: pass={prof['passes']}/9 (W95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, valid={prof['final_valid']}/9, synth=${sres['cost_usd']:.5f}, eval=${prof['dev_eval_cost_usd']:.5f}, overfit={ovf}")
        if c_best is None or (prof["passes"], prof["mean_f1"]) > (c_best["profile"]["passes"], c_best["profile"]["mean_f1"]):
            c_best = {"code": py_code, "tmpl": tmpl, "profile": prof, "overfit_tokens": ovf}
        if prof["passes"] >= 9:
            break
        fb = rdp.build_dev_feedback(dev_cases, prof["cases"])
    if c_best is not None:
        final_rel = "artifacts/cand_c_prep.py"
        (compiled_dir / final_rel).write_bytes(c_best["code"].encode("utf-8"))
        candidates.append(
            {
                "candidate_id": "cand_c",
                "kind": "hybrid",
                "prep_rel": final_rel,
                "prep_sha256": rdp.sha256_bytes(c_best["code"].encode("utf-8")),
                "prompt_template": c_best["tmpl"],
                "overfit_tokens": c_best["overfit_tokens"],
                "attempts": c_atts,
                "total_search_cost_usd": round(sum(a["synth_usd"] + a["profile"]["dev_eval_cost_usd"] for a in c_atts), 6),
                "best_profile": c_best["profile"],
            }
        )

    # 2) Completar B2-hybrid-strong (máx 2 intentos)
    print("\n[4/4] Comparador B2-hybrid-strong (max_tokens=2600, máx 2 intentos)...")
    b2_dir = EXP_DIR / "dev_b2"
    if b2_dir.exists():
        shutil.rmtree(b2_dir)
    b2_dir.mkdir(parents=True, exist_ok=True)
    b2_atts = []
    b2_best = None
    fb = ""
    for att in range(1, 3):
        try:
            code, sres = synthesize_b2_2600(skill_md, contract_str, samples_text, fb)
        except Exception as exc:
            print(f"    b2_strong att {att} abortada: {exc}")
            break
        (b2_dir / "b2_solver.py").write_bytes(code.encode("utf-8"))
        prof = rdp.eval_b2_strong(b2_dir, dev_cases)
        ovf = rdp.detect_dev_overfitting(code)
        b2_atts.append({"attempt": att, "synth_usd": sres["cost_usd"], "overfit_tokens": ovf, "profile": prof})
        print(f"    att {att}: pass={prof['passes']}/9 (W95={prof['wilson_lower_95']:.4f}), F1={prof['mean_f1']:.4f}, valid={prof['final_valid']}/9, synth=${sres['cost_usd']:.5f}, eval=${prof['dev_eval_cost_usd']:.5f}, overfit={ovf}")
        if b2_best is None or (prof["passes"], prof["mean_f1"]) > (b2_best["profile"]["passes"], b2_best["profile"]["mean_f1"]):
            b2_best = {"code": code, "profile": prof, "overfit_tokens": ovf}
        if prof["passes"] >= 9:
            break
        fb = rdp.build_dev_feedback(dev_cases, prof["cases"])
    if b2_best is not None:
        (b2_dir / "b2_solver.py").write_bytes(b2_best["code"].encode("utf-8"))

    # 3) Reconstruir manifiesto PipelineJoint y evaluar puerta real en SkillEngine
    print("\n=== Evaluando puerta obligatoria en SkillEngine (min_q=0.40, min_cov=0.65) ===")
    mpath = rdp.build_manifest_pipeline_joint(compiled_dir, skill_md_sha, candidates, contract)
    pol = EXP_DIR / "dev_policy.json"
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
            rdp.DOCKER_IMAGE,
            "--llm-exec-cmd",
            f"{sys.executable} {rdp.PROXY_SCRIPT} --mode exec",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    print(f"    skillc register rc={reg.returncode} | skillc plan rc={plan.returncode}")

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
        env_exec["C5_05_LEDGER_PATH"] = str(rdp.LEDGER_PATH)
        env_exec["C5_05_HARD_CAP_USD"] = str(rdp.BLOCK1_HARD_CAP_USD)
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
                rdp.DOCKER_IMAGE,
                "--llm-exec-cmd",
                f"{sys.executable} {rdp.PROXY_SCRIPT} --mode exec",
            ],
            capture_output=True,
            text=True,
            env=env_exec,
            timeout=90,
        )
        exec_check = {"rc": ex.returncode, "stdout": ex.stdout.strip()[:1200], "stderr": ex.stderr.strip()[:400]}
        print(f"    skillc execute gate check rc={ex.returncode}")

    # Contabilidad exacta desde dev_ledger.jsonl (incluye los 3 intentos truncados previos!)
    ledger = [
        json.loads(line)
        for line in rdp.LEDGER_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok"), 6)
    skillc_total_ledger = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok" and e["arm"].startswith("skillc_")), 6)
    b2_total_ledger = round(sum(e["cost_usd"] for e in ledger if e["status"] == "ok" and e["arm"] == "b2_strong"), 6)

    best_cand = max(candidates, key=lambda c: (c["best_profile"]["passes"], c["best_profile"]["mean_f1"]))
    gate_passed = (
        best_cand["best_profile"]["passes"] >= 7
        and best_cand["best_profile"]["final_valid"] == 9
        and reg.returncode == 0
        and plan.returncode == 0
        and (exec_check is not None and exec_check["rc"] == 0)
    )

    out = {
        "block1_hard_cap_usd": rdp.BLOCK1_HARD_CAP_USD,
        "total_spent_usd": total_spent,
        "within_cap": total_spent <= rdp.BLOCK1_HARD_CAP_USD,
        "holdout_v2_opened": False,
        "gate_passed_for_holdout_v2": gate_passed,
        "skillc_total_ledger_cost_usd": skillc_total_ledger,
        "b2_total_ledger_cost_usd": b2_total_ledger,
        "ledger_calls_ok": sum(1 for e in ledger if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger if e["status"] == "blocked_preflight"),
        "ledger_calls_error": sum(1 for e in ledger if e["status"] == "error"),
        "skillc_candidates": candidates,
        "b2_strong": {
            "attempts": b2_atts,
            "total_ledger_cost_usd": b2_total_ledger,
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
    print(f"\n=== BLOQUE 1 COMPLETADO: spent=${total_spent:.6f} / $0.18 | GATE_PASSED={gate_passed} ===")


if __name__ == "__main__":
    main()
