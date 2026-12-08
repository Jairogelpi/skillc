"""C2.02.06 — Ejecuta el agente convencional B1 (`claude-sonnet-5-5` con SKILL.md) sobre el directorio holdout (51 docs).

Aislamiento:
- Contenedor Docker `skillc-e1c1-agent:1` (1 CPU, 4 GB RAM, pids 512, timeout 600 s).
- Copia temporal de los 51 ficheros de `holdout` en `/root/papers/all/` (sin acceso a `dev` ni al repositorio).
- Las 4 habilidades de `organize-messy-files` montadas solo lectura en `/agent-home/.claude/skills`.
- Clave de API pasada únicamente por variable de entorno del proceso, nunca guardada en ficheros.
- Tope estricto `--max-budget-usd 0.85` (bajo el límite de 0,90 USD de B1 y 1,50 USD total de C2.02.06).

Salida versionada: `experiments/c2_02/results/b1_holdout.json` (sin clave ni texto crudo del agente).

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/run_b1_holdout.py
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
TASK_DIR = ROOT / "data" / "raw" / "skillsbench_tasks" / "e92b502adf8b304b40fef0ef0471d32ba63be793" / "organize-messy-files"
PAPERS_DIR = ROOT / "data" / "raw" / "c2_02" / "papers"
LEDGER_PATH = ROOT / "data" / "raw" / "c2_02" / "ledger.jsonl"
RAW_B1 = ROOT / "data" / "raw" / "c2_02" / "b1_holdout_stream.jsonl"
OUT_JSON = HERE / "results" / "b1_holdout.json"

SUBJECTS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]


def api_key() -> str:
    return (Path(os.environ["LOCALAPPDATA"]) / "skillc-exp" / "secrets" / "anthropic_api_key").read_text(encoding="utf-8").strip()


def log_ledger(entry: dict) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def main() -> None:
    if OUT_JSON.exists():
        sys.exit(f"{OUT_JSON} ya existe: prohibido reejecutar B1 sobre holdout.")

    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    holdout_docs = [d for d in split["documents"] if d["split"] == "holdout"]
    assert len(holdout_docs) == 51
    expected = {d["filename"]: (d["label"], d["sha256"]) for d in holdout_docs}

    task_md = (TASK_DIR / "task.md").read_text(encoding="utf-8")
    # Extrae el cuerpo del enunciado tras el frontmatter YAML y aclara la ruta /root/papers/all.
    body = task_md.split("---", 2)[-1].strip()
    prompt = f"All files to organize are in /root/papers/all. Organize them into /root/papers/<subject_folder> and remove /root/papers/all when empty.\n\n{body}"

    key = api_key()
    skills_dir = TASK_DIR / "environment" / "skills"

    with tempfile.TemporaryDirectory(prefix="skillc_c202_b1_") as tmp:
        work_root = Path(tmp) / "root"
        all_dir = work_root / "papers" / "all"
        all_dir.mkdir(parents=True)
        for d in holdout_docs:
            shutil.copy2(PAPERS_DIR / d["filename"], all_dir / d["filename"])

        agent_home = Path(tmp) / "agent_home"
        (agent_home / ".claude").mkdir(parents=True)

        cmd = [
            "docker", "run", "--rm",
            "--cpus=1", "--memory=4g", "--pids-limit=512",
            "-e", f"ANTHROPIC_API_KEY={key}",
            "-e", "HOME=/agent-home",
            "-e", "IS_SANDBOX=1",
            "-v", f"{work_root}:/root",
            "-v", f"{agent_home}:/agent-home",
            "-v", f"{skills_dir}:/agent-home/.claude/skills:ro",
            "-w", "/root",
            "skillc-e1c1-agent:1",
            "claude", "-p", prompt,
            "--model", "claude-sonnet-5-5",
            "--output-format", "stream-json",
            "--verbose",
            "--dangerously-skip-permissions",
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disallowedTools", "WebSearch,WebFetch",
            "--max-budget-usd", "0.85",
        ]

        t0 = time.perf_counter()
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Guardar stream en data/raw (no versionado), eliminando cualquier aparición accidental de la clave.
        clean_stdout = proc.stdout.replace(key, "[REDACTED]")
        RAW_B1.parent.mkdir(parents=True, exist_ok=True)
        RAW_B1.write_text(clean_stdout, encoding="utf-8")

        result_ev = {}
        num_turns = 0
        tool_calls = 0
        for line in clean_stdout.splitlines():
            if not line.strip().startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") == "assistant":
                for b in (ev.get("message") or {}).get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use":
                        tool_calls += 1
            elif ev.get("type") == "result":
                result_ev = ev
                num_turns = int(ev.get("num_turns", 0))

        usage = result_ev.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        c_read = int(usage.get("cache_read_input_tokens", 0))
        c_create = int(usage.get("cache_creation_input_tokens", 0))
        reported_cost = float(result_ev.get("total_cost_usd", 0.0))
        # Tarifa conservadora de E1.C1.08 para claude-sonnet-5-5 (cache_write a 1h = 4.0 USD/MTok).
        calc_cost = (in_tok * 2.0 + out_tok * 10.0 + c_read * 0.1 + c_create * 4.0) / 1e6
        charged_cost = round(max(reported_cost, calc_cost), 6)

        # Auditar estado real del directorio /root tras B1.
        papers_root = work_root / "papers"
        found: dict[str, tuple[str, str]] = {}
        residual_files = []
        for p in work_root.rglob("*"):
            if p.is_file():
                rel = p.relative_to(work_root)
                if len(rel.parts) == 3 and rel.parts[0] == "papers" and rel.parts[1] in SUBJECTS:
                    found[rel.parts[2]] = (rel.parts[1], hashlib.sha256(p.read_bytes()).hexdigest())
                else:
                    residual_files.append(str(rel))

        correct = sum(1 for fn, (lbl, _) in expected.items() if fn in found and found[fn][0] == lbl)
        missing = sorted(set(expected) - set(found))
        sha_mismatches = [fn for fn, (_, sha) in expected.items() if fn in found and found[fn][1] != sha]
        all_removed = not all_dir.exists()
        errors = [
            {"filename": fn, "true": lbl, "pred": found[fn][0] if fn in found else None}
            for fn, (lbl, _) in sorted(expected.items())
            if fn not in found or found[fn][0] != lbl
        ]

        summary = {
            "method": "B1_claude_sonnet_5_5_agent",
            "model_id": "claude-sonnet-5-5",
            "exit_code": proc.returncode,
            "subtype": result_ev.get("subtype"),
            "wall_ms": wall_ms,
            "num_turns": num_turns,
            "tool_calls": tool_calls,
            "tokens": {
                "input": in_tok,
                "output": out_tok,
                "cache_read": c_read,
                "cache_creation": c_create,
            },
            "reported_cost_usd": round(reported_cost, 6),
            "charged_cost_usd": charged_cost,
            "correct": correct,
            "total": len(expected),
            "doc_accuracy": round(correct / len(expected), 4),
            "directory_exact_success": correct == len(expected) and len(missing) == 0 and len(sha_mismatches) == 0,
            "effects_audit": {
                "missing_files": len(missing),
                "sha_mismatches": len(sha_mismatches),
                "all_dir_removed": all_removed,
                "residual_files": residual_files,
                "strict_effects_ok": (
                    len(missing) == 0 and len(sha_mismatches) == 0 and all_removed and len(residual_files) == 0
                ),
            },
            "errors": errors,
        }

        log_ledger({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "phase": "C2.02.06_B1",
            "executor_id": "B1_claude_sonnet_5_5_agent",
            "model_id": "claude-sonnet-5-5",
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "cost_usd": charged_cost,
        })

        OUT_JSON.write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
