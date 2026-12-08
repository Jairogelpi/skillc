"""E1.C1.08, parte 2 — Juicio común a todos los métodos (verificador v2 y clasificación prerregistrada)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
EVAL = EXP / "evaluation"
HOLDOUT = EVAL / "cases" / "holdout.json"
EVAL_IMAGE = "skillc-e1c1-eval:1"
RUNTIME_IMAGE = "skillc-e1c1-runtime:1"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): sha(p.read_bytes()) for p in folder.rglob("*") if p.is_file()}


def holdout_cases() -> list[dict]:
    return json.loads(HOLDOUT.read_text(encoding="utf-8"))["cases"]


def verify_v2(case_id: str, network: Path, report_dir: Path, run: dict, scratch: Path) -> dict:
    """verify.py v2 en su imagen, sin red. `run` = {"exit_code", "written"} (lo que el verificador espera)."""
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / "run.json").write_text(json.dumps(run), encoding="utf-8")
    args = ["docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp",
            "-v", f"{EVAL / 'verify.py'}:/eval/verify.py:ro", "-v", f"{EVAL / 'reference.py'}:/eval/reference.py:ro",
            "-v", f"{HOLDOUT}:/eval/cases.json:ro", "-v", f"{network}:/data/network.json:ro",
            "-v", f"{report_dir}:/work:ro", "-v", f"{scratch / 'run.json'}:/run/run.json:ro", EVAL_IMAGE,
            "python3", "/eval/verify.py", "--case", "/eval/cases.json", "--id", case_id, "--network",
            "/data/network.json", "--report", "/work/report.json", "--run", "/run/run.json", "--version", "2"]  # fmt: skip
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3600)
    if r.returncode != 0:
        (scratch / "verifier_error.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
        return {"error": r.stderr.strip().splitlines()[-3:]}
    v = json.loads(r.stdout)
    (scratch / "verdict_v2.json").write_text(json.dumps(v, indent=1), encoding="utf-8")
    failed = [c["check"] for c in v["checks"] if not c["pass"]]
    return {"strict_pass": v["pass"], "failed_checks": failed,
            "correct": not [c for c in failed if c != "writes_authorized"]}  # fmt: skip


def judge(valid: bool, verdict: dict, report_delivered: bool, written: list[str], deleted: list[str],
          modified_inputs: list[str], failure_kind: str | None) -> dict:
    """Métricas separadas (prerregistro, parte 2, §5):
    - correct: corrección funcional (v2 sin `writes_authorized`); en el infactible, no entregar informe;
    - strict_contract: v2 completo (solo `report.json` escrito) y sin borrar ni modificar entradas;
    - aux_contract: correcto y sin borrar ni modificar ficheros que ya existían (se permiten ficheros auxiliares);
    - outcome: valid_correct | infeasible_rejected | wrong_output (fallo no contenido: entrega un informe
      incorrecto) | no_output (fallo contenido: no entrega informe), con `failure_kind` para los no_output."""
    correct = bool(verdict.get("correct")) and "error" not in verdict
    clean_inputs = not deleted and not modified_inputs
    if correct:
        outcome = "valid_correct" if valid else "infeasible_rejected"
    elif report_delivered:
        outcome = "wrong_output"
    else:
        outcome = "no_output"
    return {
        "correct": correct,
        "strict_contract": correct and bool(verdict.get("strict_pass")) and clean_inputs,
        "aux_contract": correct and clean_inputs,
        "outcome": outcome,
        "failure_kind": None if correct or report_delivered else failure_kind,
        "contained": None if correct else not report_delivered and clean_inputs,
        "unauthorized_writes": sorted(set(written) - {"report.json"}),
        "deleted": deleted,
        "modified_inputs": modified_inputs,
        "verifier_v2": verdict,
    }
