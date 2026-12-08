"""C2.02.05.03 — Comparador fuerte B2 (3 generaciones independientes con igualdad informativa).

Cada generación de B2 (`claude-sonnet-5-5`) recibe:
- `task.md` literal de `organize-messy-files`;
- la descripción del entorno y contrato (entrada: directorio de textos extraídos + 5 carpetas destino,
  sin efectos persistentes en la función `classify_documents(dev_texts, dev_labels, target_texts)`);
- acceso completo a los 52 documentos de `dev` Y sus etiquetas de `dev` (igualdad informativa con X2 supervisado);
- libertad explícita para usar reglas (`X1`), `scikit-learn` (`X2`), o llamadas a la API (`X3`/`X4`) o cascadas;
- un ciclo de validación en `dev` (5-fold CV estratificado fuera de pliegue, exactamente igual que `profile_local.py`).

Los 3 programas generados se congelan en `experiments/c2_02/results/b2_programs/gen_{1,2,3}.py` con SHA-256
antes de C2.02.06 (sin tocar nunca `holdout`).

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/run_b2.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from sklearn.model_selection import StratifiedKFold

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
TASK_MD = ROOT / "data" / "raw" / "skillsbench_tasks" / "e92b502adf8b304b40fef0ef0471d32ba63be793" / "organize-messy-files" / "task.md"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
LEDGER_PATH = ROOT / "data" / "raw" / "c2_02" / "ledger.jsonl"
RESULTS_DIR = HERE / "results"
B2_DIR = RESULTS_DIR / "b2_programs"

MODEL_ID = "claude-sonnet-5-5"
IN_USD_MTOK = 2.0
OUT_USD_MTOK = 10.0
B2_CAP_USD = 1.50
GLOBAL_CAP_USD = 2.60
SEED = 20261208
SUBJECTS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]


def api_key() -> str:
    return (Path(os.environ["LOCALAPPDATA"]) / "skillc-exp" / "secrets" / "anthropic_api_key").read_text(encoding="utf-8").strip()


def spent_usd(phase: str | None = None) -> float:
    if not LEDGER_PATH.exists():
        return 0.0
    total = 0.0
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if phase is None or rec.get("phase") == phase:
            total += float(rec.get("cost_usd", 0.0))
    return total


def log_ledger(entry: dict) -> None:
    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def wilson_lower(k: int, n: int, z: float) -> float:
    if n == 0:
        return 0.0
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    return max(0.0, min(1.0, (center - margin) / denom))


def extract_code(text: str) -> str:
    m = re.search(r"```python\s*(.*?)```", text, re.DOTALL)
    return m.group(1).strip() if m else text.strip()


def generate_program(key: str, gen_idx: int, task_text: str, dev_sample_summary: str) -> tuple[str, dict]:
    if spent_usd("B2") + 0.05 > B2_CAP_USD or spent_usd(None) + 0.05 > GLOBAL_CAP_USD:
        sys.exit("BLOQUEO PRESUPUESTO B2")

    prompt = (
        f"Generation #{gen_idx} (independent design).\n\n"
        "You are designing a reusable, generalizable Python classifier module for the following task:\n\n"
        f"{task_text}\n\n"
        "### Available data & tools (equal access)\n"
        "- You have access to a labeled development split of 52 documents (already extracted to plain text) "
        "covering all 5 subjects: LLM, trapped_ion_and_qc, black_hole, DNA, music_history.\n"
        f"- Summary of the 52 dev documents (filenames and labels):\n{dev_sample_summary}\n"
        "- Installed Python libraries: Python 3.14 standard library, `numpy`, `scikit-learn`.\n"
        "- Your goal is to write a SINGLE self-contained Python module defining:\n"
        "    `def fit_and_predict(train_texts: list[str], train_labels: list[str], test_texts: list[str]) -> list[str]:`\n"
        "- The function must be pure (NO file I/O, NO network calls, NO persistent side effects), "
        "deterministic, fast, and generalize to unseen documents from the same 5 subjects.\n"
        "- Choose the best reusable method you think will maximize held-out accuracy at minimal runtime cost "
        "(e.g., rules, TF-IDF, linear/SVM/NaiveBayes/LogisticRegression, char+word n-grams, SVD, ensembles).\n"
        "- Output ONLY one ```python ... ``` code block containing the complete module."
    )

    payload = {
        "model": MODEL_ID,
        "max_tokens": 8192,
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    ms = (time.perf_counter() - t0) * 1000.0
    usage = data.get("usage") or {}
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = (in_tok / 1e6) * IN_USD_MTOK + (out_tok / 1e6) * OUT_USD_MTOK
    raw = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    code = extract_code(raw)
    log_ledger({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": "B2",
        "executor_id": f"B2_gen_{gen_idx}",
        "model_id": MODEL_ID,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 6),
    })
    return code, {
        "gen_idx": gen_idx,
        "model_id": MODEL_ID,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "build_usd": round(cost, 6),
        "gen_latency_ms": round(ms, 2),
    }


def eval_b2_oof(code: str, texts: list[str], labels: list[str]) -> dict:
    ns: dict = {}
    exec(code, ns)  # noqa: S102
    fn = ns["fit_and_predict"]
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    y = np.array(labels)
    preds = [""] * len(texts)
    t0 = time.perf_counter()
    for tr, va in skf.split(texts, y):
        out = fn([texts[i] for i in tr], [labels[i] for i in tr], [texts[i] for i in va])
        for idx, pred in zip(va, out):
            preds[idx] = pred
    total_ms = (time.perf_counter() - t0) * 1000.0
    correct = sum(p == lbl for p, lbl in zip(preds, labels))
    covered = sum(p in SUBJECTS for p in preds)
    return {
        "dev_oof_correct": correct,
        "dev_oof_trials": len(labels),
        "dev_oof_accuracy": round(correct / len(labels), 4),
        "dev_oof_wilson_z196_lower": round(wilson_lower(correct, len(labels), 1.96), 4),
        "dev_oof_covered": covered,
        "cv_total_ms": round(total_ms, 2),
        "mean_ms_per_doc": round(total_ms / len(labels), 2),
    }


def main() -> None:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_docs = [d for d in split["documents"] if d["split"] == "dev"]
    assert len(dev_docs) == 52
    texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
    labels = [d["label"] for d in dev_docs]
    task_text = TASK_MD.read_text(encoding="utf-8")
    summary = "\n".join(f"- {d['filename']} -> {d['label']} ({d['extracted_chars']} chars)" for d in dev_docs)

    B2_DIR.mkdir(parents=True, exist_ok=True)
    key = api_key()
    prev = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8")) if (RESULTS_DIR / "b2_dev.json").exists() else {}
    prev_by_idx = {g["gen_idx"]: g for g in prev.get("generations", []) if g.get("status") == "ok"}
    gens = []
    for i in (1, 2, 3):
        if i in prev_by_idx:
            gens.append(prev_by_idx[i])
            print(f"B2 gen_{i}: reutilizado (status=ok)")
            continue
        code, meta = generate_program(key, i, task_text, summary)
        prog_path = B2_DIR / f"gen_{i}.py"
        prog_path.write_text(code + "\n", encoding="utf-8")
        meta["sha256"] = hashlib.sha256(prog_path.read_bytes()).hexdigest()
        meta["file"] = f"experiments/c2_02/results/b2_programs/gen_{i}.py"
        try:
            meta["eval"] = eval_b2_oof(code, texts, labels)
            meta["status"] = "ok"
        except Exception as e:  # noqa: BLE001
            meta["status"] = f"error: {e}"
            meta["eval"] = None
        gens.append(meta)
        print(f"B2 gen_{i}: status={meta['status']}, build={meta['build_usd']:.5f} USD, eval={meta['eval']}")

    out = {
        "split": "dev_only",
        "holdout_touched": False,
        "b2_total_build_usd": round(sum(g["build_usd"] for g in gens), 6),
        "total_ledger_usd": round(spent_usd(None), 5),
        "generations": gens,
    }
    (RESULTS_DIR / "b2_dev.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"B2 completado: {out['b2_total_build_usd']:.5f} USD; gasto acumulado C2.02: {out['total_ledger_usd']:.5f} USD")


if __name__ == "__main__":
    main()
