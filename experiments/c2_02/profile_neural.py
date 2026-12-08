"""C2.02.05.03 — Piloto de coste y perfilado de ejecutores neuronales (X3, X4) y cascadas sobre `dev` (52 docs).

Reglas estrictas:
- NUNCA toca los 51 documentos de `holdout`.
- Clave de API leída exclusivamente de `%LOCALAPPDATA%\\skillc-exp\\secrets\\anthropic_api_key`, nunca guardada ni impresa.
- Registro estricto de presupuesto en `data/raw/c2_02/ledger.jsonl` (no versionado), con rechazo automático
  antes de cada llamada si se superaría el tope de la fase (piloto: 0,10 USD; X3: 0,25 USD; X4: 0,75 USD; total: 2,60 USD).
- Reutiliza las respuestas cacheadas en `data/raw/c2_02/neural_dev/` para no pagar dos veces por un mismo documento.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/profile_neural.py pilot
     .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/profile_neural.py full
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
RAW_OUT = ROOT / "data" / "raw" / "c2_02" / "neural_dev"
LEDGER_PATH = ROOT / "data" / "raw" / "c2_02" / "ledger.jsonl"
RESULTS_DIR = HERE / "results"

SUBJECTS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]

MODELS = {
    "X3_haiku_4_5": {
        "model_id": "claude-haiku-4-5-20251001",
        "class": "x3_small_llm",
        "in_usd_mtok": 1.0,
        "out_usd_mtok": 5.0,
        "phase_cap_usd": 0.25,
    },
    "X4_sonnet_5_5": {
        "model_id": "claude-sonnet-5-5",
        "class": "x4_large_llm",
        "in_usd_mtok": 2.0,
        "out_usd_mtok": 10.0,
        "phase_cap_usd": 0.75,
    },
}

PILOT_CAP_USD = 0.10
GLOBAL_C202_CAP_USD = 2.60
MAX_CHARS = 4500  # ~1 100-1 300 tokens de entrada por documento

SYSTEM_PROMPT = (
    "You classify academic/technical documents into exactly one of five subject folders: "
    "LLM, trapped_ion_and_qc, black_hole, DNA, music_history. "
    "Reply with a JSON object of the form {\"category\": \"<one_of_the_five>\", \"confidence\": <0.0_to_1.0>} "
    "and nothing else."
)


def api_key() -> str:
    path = Path(os.environ["LOCALAPPDATA"]) / "skillc-exp" / "secrets" / "anthropic_api_key"
    return path.read_text(encoding="utf-8").strip()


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


def parse_label(raw_text: str) -> tuple[str | None, float]:
    txt = raw_text.strip()
    if txt.startswith("```"):
        txt = txt.strip("`").lstrip("json").strip()
    try:
        obj = json.loads(txt)
        cat = obj.get("category")
        conf = float(obj.get("confidence", 0.5))
        if cat in SUBJECTS:
            return cat, max(0.0, min(1.0, conf))
    except Exception:  # noqa: BLE001
        pass
    for sub in SUBJECTS:
        if sub in txt:
            return sub, 0.5
    return None, 0.0


def call_model(key: str, exec_key: str, fname: str, text: str, phase: str, phase_cap: float) -> dict:
    cache_path = RAW_OUT / exec_key / f"{fname}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    cfg = MODELS[exec_key]
    est_cost = (MAX_CHARS / 3.5) / 1e6 * cfg["in_usd_mtok"] + 60 / 1e6 * cfg["out_usd_mtok"]
    if spent_usd(phase) + est_cost * 1.5 > phase_cap:
        sys.exit(f"BLOQUEO PRESUPUESTO fase {phase}: gastado={spent_usd(phase):.4f}, cap={phase_cap:.2f}")
    if spent_usd(None) + est_cost * 1.5 > GLOBAL_C202_CAP_USD:
        sys.exit(f"BLOQUEO PRESUPUESTO global C2.02: gastado={spent_usd(None):.4f}, cap={GLOBAL_C202_CAP_USD:.2f}")

    payload = {
        "model": cfg["model_id"],
        "max_tokens": 64,
        "system": SYSTEM_PROMPT,
        "messages": [
            {
                "role": "user",
                "content": f"Filename: {fname}\n\nExtracted text (truncated):\n{text[:MAX_CHARS]}",
            }
        ],
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=body,
        headers={
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="replace")
        sys.exit(f"HTTP {err.code} para {cfg['model_id']}: {detail}")
    ms = (time.perf_counter() - t0) * 1000.0

    usage = data.get("usage") or {}
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = (in_tok / 1e6) * cfg["in_usd_mtok"] + (out_tok / 1e6) * cfg["out_usd_mtok"]
    content_text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    pred, conf = parse_label(content_text)

    rec = {
        "filename": fname,
        "executor_id": exec_key,
        "model_id": cfg["model_id"],
        "predicted": pred,
        "confidence": conf,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 6),
        "latency_ms": round(ms, 2),
        "raw_response": content_text,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    log_ledger({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": phase,
        "executor_id": exec_key,
        "model_id": cfg["model_id"],
        "filename": fname,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 6),
    })
    return rec


def wilson(k: int, n: int, z: float) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    return (max(0.0, min(1.0, (center - margin) / denom)), max(0.0, min(1.0, (center + margin) / denom)))


def pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(q * len(s))))], 2)


def run_pilot(dev_docs: list[dict]) -> None:
    key = api_key()
    sample = dev_docs[:3]
    out = {}
    for exec_key in MODELS:
        recs = []
        for d in sample:
            txt = (EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8")
            recs.append(call_model(key, exec_key, d["filename"], txt, "pilot", PILOT_CAP_USD))
        mean_cost = sum(r["cost_usd"] for r in recs) / len(recs)
        correct = sum(r["predicted"] == d["label"] for r, d in zip(recs, sample))
        out[exec_key] = {
            "pilot_docs": len(sample),
            "correct": correct,
            "pilot_cost_usd": round(sum(r["cost_usd"] for r in recs), 6),
            "mean_cost_per_doc_usd": round(mean_cost, 6),
            "projected_52_docs_usd": round(mean_cost * 52, 4),
            "mean_in_tokens": round(sum(r["input_tokens"] for r in recs) / len(recs), 1),
            "mean_out_tokens": round(sum(r["output_tokens"] for r in recs) / len(recs), 1),
            "mean_latency_ms": round(sum(r["latency_ms"] for r in recs) / len(recs), 1),
        }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "pilot_neural.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))
    print(f"Total gastado piloto: {spent_usd('pilot'):.5f} USD (tope {PILOT_CAP_USD:.2f} USD)")


def run_full(dev_docs: list[dict]) -> None:
    key = api_key()
    profiles = []
    preds_by_exec: dict[str, dict[str, dict]] = {}

    for exec_key, cfg in MODELS.items():
        recs = []
        for d in dev_docs:
            txt = (EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8")
            recs.append(call_model(key, exec_key, d["filename"], txt, exec_key, cfg["phase_cap_usd"]))
        preds_by_exec[exec_key] = {r["filename"]: r for r in recs}

        n = len(dev_docs)
        correct = sum(r["predicted"] == d["label"] for r, d in zip(recs, dev_docs))
        covered = sum(r["predicted"] in SUBJECTS for r in recs)
        total_cost = sum(r["cost_usd"] for r in recs)
        mean_cost = total_cost / n
        w95_lo, w95_hi = wilson(correct, n, 1.96)
        w90_lo, _ = wilson(correct, n, 1.645)
        lats = [r["latency_ms"] for r in recs]

        profiles.append({
            "executor_id": exec_key,
            "model_id": cfg["model_id"],
            "class": cfg["class"],
            "origin": "measured",
            "validity_domain": "organize-messy-files-dev-v1",
            "effects_potential": ["NETWORK"],
            "effect_enforcement": "enforced",
            "quality": {
                "successes": correct,
                "trials": n,
                "point_estimate": round(correct / n, 4),
                "wilson_z196_lower": round(w95_lo, 4),
                "wilson_z196_upper": round(w95_hi, 4),
                "wilson_z1645_lower": round(w90_lo, 4),
            },
            "coverage": {"successes": covered, "trials": n, "point_estimate": round(covered / n, 4)},
            "cost_usd": {
                "build_usd": 0.0,
                "exec_usd": round(mean_cost, 6),
                "verify_usd": 0.0,
                "profiling_total_usd": round(total_cost, 5),
            },
            "mean_input_tokens": round(sum(r["input_tokens"] for r in recs) / n, 1),
            "mean_output_tokens": round(sum(r["output_tokens"] for r in recs) / n, 1),
            "latency_p50_ms": pct(lats, 0.50),
            "latency_p95_ms": pct(lats, 0.95),
        })

    # Reutilizar salidas de dev para medir cascadas (0 llamadas extra a la API).
    # Reproducimos X2a_tfidf_zeroshot (tau=0.02 y tau=0.05) y X3 -> X4 (conf < 0.90).
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    import numpy as np

    sys.path.insert(0, str(HERE))
    import profile_local as pl

    texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
    vec = TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2))
    doc_mat = vec.fit_transform([t[:8000] for t in texts])
    query_mat = vec.transform([pl.PROTOTYPE_QUERIES[s] for s in SUBJECTS])
    x2_preds, x2_margins = [], []
    for i in range(len(dev_docs)):
        sims = cosine_similarity(doc_mat[i], query_mat)[0]
        order = np.argsort(-sims)
        x2_preds.append(SUBJECTS[int(order[0])])
        x2_margins.append(float(sims[int(order[0])] - sims[int(order[1])]))

    cascades = []
    for tau in (0.02, 0.05):
        for fb_key in ("X3_haiku_4_5", "X4_sonnet_5_5"):
            esc_indices = [i for i, m in enumerate(x2_margins) if m < tau]
            dir_indices = [i for i, m in enumerate(x2_margins) if m >= tau]
            dir_ok = sum(x2_preds[i] == dev_docs[i]["label"] for i in dir_indices)
            fb_ok = sum(
                preds_by_exec[fb_key][dev_docs[i]["filename"]]["predicted"] == dev_docs[i]["label"]
                for i in esc_indices
            )
            e2e_ok = dir_ok + fb_ok
            e2e_lo, _ = wilson(e2e_ok, len(dev_docs), 1.96)
            fb_lo, _ = wilson(fb_ok, len(esc_indices), 1.96)
            cascades.append({
                "cascade_id": f"X2a_zs_t{str(tau).replace('.', '')}_to_{fb_key}",
                "primary": "X2a_tfidf_zeroshot",
                "fallback": fb_key,
                "tau": tau,
                "escalations": {"successes": len(esc_indices), "trials": len(dev_docs)},
                "direct_quality": {"successes": dir_ok, "trials": len(dir_indices)},
                "fallback_quality_on_escalated": {"successes": fb_ok, "trials": len(esc_indices)},
                "fallback_wilson_95_lower": round(fb_lo, 4),
                "e2e_dev_correct": e2e_ok,
                "e2e_dev_trials": len(dev_docs),
                "e2e_dev_accuracy": round(e2e_ok / len(dev_docs), 4),
                "e2e_dev_wilson_95_lower": round(e2e_lo, 4),
            })

    # Cascada X3 -> X4 (escala cuando confianza de X3 < 0.90).
    x3_recs = [preds_by_exec["X3_haiku_4_5"][d["filename"]] for d in dev_docs]
    esc_x3 = [i for i, r in enumerate(x3_recs) if r["confidence"] < 0.90 or r["predicted"] is None]
    dir_x3 = [i for i in range(len(dev_docs)) if i not in set(esc_x3)]
    dir_x3_ok = sum(x3_recs[i]["predicted"] == dev_docs[i]["label"] for i in dir_x3)
    fb_x4_ok = sum(
        preds_by_exec["X4_sonnet_5_5"][dev_docs[i]["filename"]]["predicted"] == dev_docs[i]["label"]
        for i in esc_x3
    )
    e2e_x34_ok = dir_x3_ok + fb_x4_ok
    e2e_x34_lo, _ = wilson(e2e_x34_ok, len(dev_docs), 1.96)
    fb_x4_lo, _ = wilson(fb_x4_ok, len(esc_x3), 1.96)
    cascades.append({
        "cascade_id": "X3_haiku_c090_to_X4_sonnet",
        "primary": "X3_haiku_4_5",
        "fallback": "X4_sonnet_5_5",
        "tau": 0.90,
        "escalations": {"successes": len(esc_x3), "trials": len(dev_docs)},
        "direct_quality": {"successes": dir_x3_ok, "trials": len(dir_x3)},
        "fallback_quality_on_escalated": {"successes": fb_x4_ok, "trials": len(esc_x3)},
        "fallback_wilson_95_lower": round(fb_x4_lo, 4),
        "e2e_dev_correct": e2e_x34_ok,
        "e2e_dev_trials": len(dev_docs),
        "e2e_dev_accuracy": round(e2e_x34_ok / len(dev_docs), 4),
        "e2e_dev_wilson_95_lower": round(e2e_x34_lo, 4),
    })

    out = {
        "split": "dev_only",
        "dev_docs": len(dev_docs),
        "holdout_touched": False,
        "total_ledger_usd": round(spent_usd(None), 5),
        "profiles": profiles,
        "cascades": cascades,
    }
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / "neural_profiles.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_docs = [d for d in split["documents"] if d["split"] == "dev"]
    assert len(dev_docs) == 52
    if mode == "pilot":
        run_pilot(dev_docs)
    elif mode == "full":
        run_full(dev_docs)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
