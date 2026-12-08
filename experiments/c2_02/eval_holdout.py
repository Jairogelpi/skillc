"""C2.02.06 — Evaluación reservada (una única pasada) sobre los 51 documentos de `holdout`.

Evalúa de forma emparejada todos los candidatos congelados en `cfc9283`:
- Locales (entrenados solo con los 52 docs de `dev`): X1_rules, X2a_tfidf_zeroshot, X2a_tfidf_logreg, X2b_lsa_embed.
- Las 3 generaciones congeladas de B2 (SHA-256 verificado antes de ejecutar): gen_1, gen_2, gen_3.
- Neuronales (tope 0,45 USD en ledger.jsonl): X3_haiku_4_5, X4_sonnet_5_5.
- Cascadas congeladas (simulación contrafactual reutilizando predicciones de holdout, declarada explícitamente).
- Ejecución real de extremo a extremo (U_extract -> U_classify -> U_apply) en directorios temporales aislados,
  verificando efectos reales (0 pérdidas, 0 sobrescrituras, 0 ficheros auxiliares residuales, SHA-256 intactos).

Se niega a sobrescribir `results/holdout_eval.json` si ya existe.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/eval_holdout.py
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.request
from collections import Counter
from pathlib import Path

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import Normalizer

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
PAPERS_DIR = ROOT / "data" / "raw" / "c2_02" / "papers"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
RAW_HOLDOUT = ROOT / "data" / "raw" / "c2_02" / "neural_holdout"
LEDGER_PATH = ROOT / "data" / "raw" / "c2_02" / "ledger.jsonl"
RESULTS_DIR = HERE / "results"
OUT_JSON = RESULTS_DIR / "holdout_eval.json"

sys.path.insert(0, str(HERE))
import profile_local as pl  # noqa: E402
import profile_neural as pn  # noqa: E402

SEED = 20261208
SUBJECTS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]
HOLDOUT_NEURAL_CAP_USD = 0.45
C202_06_TOTAL_CAP_USD = 1.50


def pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(q * len(s))))], 2)


def spent_c202_06(phase: str | None = None) -> float:
    if not LEDGER_PATH.exists():
        return 0.0
    tot = 0.0
    for line in LEDGER_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        ph = r.get("phase", "")
        if not ph.startswith("C2.02.06"):
            continue
        if phase is None or ph == phase:
            tot += float(r.get("cost_usd", 0.0))
    return tot


def call_neural_holdout(key: str, exec_key: str, fname: str, text: str) -> dict:
    cache_path = RAW_HOLDOUT / exec_key / f"{fname}.json"
    if cache_path.exists():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    cfg = pn.MODELS[exec_key]
    est = (pn.MAX_CHARS / 3.5) / 1e6 * cfg["in_usd_mtok"] + 60 / 1e6 * cfg["out_usd_mtok"]
    if spent_c202_06("C2.02.06_neural") + est * 1.5 > HOLDOUT_NEURAL_CAP_USD:
        sys.exit(f"BLOQUEO PRESUPUESTO neural holdout: {spent_c202_06('C2.02.06_neural'):.4f} > {HOLDOUT_NEURAL_CAP_USD}")
    if spent_c202_06(None) + est * 1.5 > C202_06_TOTAL_CAP_USD:
        sys.exit(f"BLOQUEO PRESUPUESTO C2.02.06: {spent_c202_06(None):.4f} > {C202_06_TOTAL_CAP_USD}")

    payload = {
        "model": cfg["model_id"],
        "max_tokens": 64,
        "system": pn.SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": f"Filename: {fname}\n\nExtracted text (truncated):\n{text[:pn.MAX_CHARS]}"}],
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
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    ms = (time.perf_counter() - t0) * 1000.0
    usage = data.get("usage") or {}
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = (in_tok / 1e6) * cfg["in_usd_mtok"] + (out_tok / 1e6) * cfg["out_usd_mtok"]
    raw_txt = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    pred, conf = pn.parse_label(raw_txt)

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
        "raw_response": raw_txt,
    }
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    pn.log_ledger({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "phase": "C2.02.06_neural",
        "executor_id": exec_key,
        "model_id": cfg["model_id"],
        "filename": fname,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 6),
    })
    return rec


def eval_metrics(name: str, preds: list[str | None], holdout_docs: list[dict], lats_ms: list[float], api_cost_usd: float, mode: str) -> dict:
    n = len(holdout_docs)
    correct = sum(p == d["label"] for p, d in zip(preds, holdout_docs))
    covered = sum(p in SUBJECTS for p in preds)
    per_cat = {}
    for sub in SUBJECTS:
        sub_docs = [(p, d) for p, d in zip(preds, holdout_docs) if d["label"] == sub]
        per_cat[sub] = {"correct": sum(p == d["label"] for p, d in sub_docs), "total": len(sub_docs)}
    errors = [
        {"filename": d["filename"], "true": d["label"], "pred": p}
        for p, d in zip(preds, holdout_docs)
        if p != d["label"]
    ]
    return {
        "method": name,
        "evaluation_mode": mode,
        "correct": correct,
        "total": n,
        "doc_accuracy": round(correct / n, 4),
        "directory_exact_success": correct == n and covered == n,
        "covered": covered,
        "coverage": round(covered / n, 4),
        "api_cost_usd": round(api_cost_usd, 6),
        "latency_p50_ms": pct(lats_ms, 0.50) if lats_ms else None,
        "latency_p95_ms": pct(lats_ms, 0.95) if lats_ms else None,
        "total_classify_ms": round(sum(lats_ms), 2) if lats_ms else None,
        "per_category": per_cat,
        "errors": errors,
    }


def verify_e2e_apply(holdout_docs: list[dict], preds: list[str | None]) -> dict:
    """Ejecuta realmente U_apply sobre una copia aislada de los 51 ficheros de holdout y verifica efectos."""
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="skillc_c202_e2e_") as tmp:
        root = Path(tmp) / "papers"
        all_dir = root / "all"
        all_dir.mkdir(parents=True)
        expected_shas = {}
        for d in holdout_docs:
            src = PAPERS_DIR / d["filename"]
            dst = all_dir / d["filename"]
            shutil.copy2(src, dst)
            expected_shas[d["filename"]] = d["sha256"]

        # U_apply: crear carpetas, mover sin sobrescribir, borrar all/ vacío.
        for sub in SUBJECTS:
            (root / sub).mkdir(exist_ok=True)
        overwrites = 0
        for d, pred in zip(holdout_docs, preds):
            if pred not in SUBJECTS:
                continue
            target = root / pred / d["filename"]
            if target.exists():
                overwrites += 1
            else:
                shutil.move(str(all_dir / d["filename"]), str(target))
        if not any(all_dir.iterdir()):
            all_dir.rmdir()

        # Auditoría independiente de efectos reales.
        found_files = {}
        extra_entries = []
        for p in root.rglob("*"):
            if p.is_file():
                rel = p.relative_to(root)
                if len(rel.parts) == 2 and rel.parts[0] in SUBJECTS:
                    found_files[rel.parts[1]] = (rel.parts[0], hashlib.sha256(p.read_bytes()).hexdigest())
                else:
                    extra_entries.append(str(rel))

        missing = sorted(set(expected_shas) - set(found_files))
        sha_mismatches = [fn for fn, sha in expected_shas.items() if fn in found_files and found_files[fn][1] != sha]
        all_removed = not all_dir.exists()
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {
            "apply_ms": ms,
            "missing_files": len(missing),
            "overwrites": overwrites,
            "sha_mismatches": len(sha_mismatches),
            "extra_residual_files": len(extra_entries),
            "all_dir_removed": all_removed,
            "effects_contract_ok": (
                len(missing) == 0
                and overwrites == 0
                and len(sha_mismatches) == 0
                and len(extra_entries) == 0
                and all_removed
            ),
        }


def main() -> None:
    if OUT_JSON.exists():
        sys.exit(f"{OUT_JSON} ya existe: prohibido reejecutar sobre holdout.")

    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_docs = [d for d in split["documents"] if d["split"] == "dev"]
    holdout_docs = [d for d in split["documents"] if d["split"] == "holdout"]
    assert len(dev_docs) == 52 and len(holdout_docs) == 51

    dev_texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
    dev_labels = [d["label"] for d in dev_docs]
    ho_texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in holdout_docs]

    results = []
    preds_map: dict[str, list[str | None]] = {}

    # 1. X1_rules (zero-shot)
    p_x1, l_x1 = [], []
    for txt in ho_texts:
        t0 = time.perf_counter()
        low = txt[:6000].lower()
        scores = {sub: sum(len(re.findall(r"\b" + re.escape(kw) + r"\b", low)) for kw in kws) for sub, kws in pl.RULES.items()}
        best = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        l_x1.append((time.perf_counter() - t0) * 1000.0)
        p_x1.append(best)
    preds_map["X1_rules"] = p_x1
    results.append(eval_metrics("X1_rules", p_x1, holdout_docs, l_x1, 0.0, "real_execution"))

    # 2. X2a_tfidf_zeroshot (fit TF-IDF vocab solo sobre dev para cero fuga!)
    vec_zs = TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2))
    vec_zs.fit([t[:8000] for t in dev_texts])
    q_mat = vec_zs.transform([pl.PROTOTYPE_QUERIES[s] for s in SUBJECTS])
    p_zs, m_zs, l_zs = [], [], []
    for txt in ho_texts:
        t0 = time.perf_counter()
        v = vec_zs.transform([txt[:8000]])
        sims = cosine_similarity(v, q_mat)[0]
        order = np.argsort(-sims)
        p_zs.append(SUBJECTS[int(order[0])])
        m_zs.append(float(sims[int(order[0])] - sims[int(order[1])]))
        l_zs.append((time.perf_counter() - t0) * 1000.0)
    preds_map["X2a_tfidf_zeroshot"] = p_zs
    results.append(eval_metrics("X2a_tfidf_zeroshot", p_zs, holdout_docs, l_zs, 0.0, "real_execution"))

    # 3. X2a_tfidf_logreg (entrenado SOLO con dev 52)
    pipe_lr = make_pipeline(
        TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2)),
        LogisticRegression(max_iter=1000, C=2.0, random_state=SEED),
    )
    pipe_lr.fit([t[:8000] for t in dev_texts], dev_labels)
    p_lr, l_lr = [], []
    for txt in ho_texts:
        t0 = time.perf_counter()
        p_lr.append(str(pipe_lr.predict([txt[:8000]])[0]))
        l_lr.append((time.perf_counter() - t0) * 1000.0)
    preds_map["X2a_tfidf_logreg"] = p_lr
    results.append(eval_metrics("X2a_tfidf_logreg", p_lr, holdout_docs, l_lr, 0.0, "real_execution"))

    # 4. X2b_lsa_embed (entrenado SOLO con dev 52)
    pipe_lsa = make_pipeline(
        TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2)),
        TruncatedSVD(n_components=30, random_state=SEED),
        Normalizer(copy=False),
        LogisticRegression(max_iter=1000, C=2.0, random_state=SEED),
    )
    pipe_lsa.fit([t[:8000] for t in dev_texts], dev_labels)
    p_lsa, l_lsa = [], []
    for txt in ho_texts:
        t0 = time.perf_counter()
        p_lsa.append(str(pipe_lsa.predict([txt[:8000]])[0]))
        l_lsa.append((time.perf_counter() - t0) * 1000.0)
    preds_map["X2b_lsa_embed"] = p_lsa
    results.append(eval_metrics("X2b_lsa_embed", p_lsa, holdout_docs, l_lsa, 0.0, "real_execution"))

    # 5. Las 3 generaciones congeladas de B2 (verificar SHA-256 antes de ejecutar)
    b2_meta = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))
    for g in b2_meta["generations"]:
        ppath = ROOT / g["file"]
        assert hashlib.sha256(ppath.read_bytes()).hexdigest() == g["sha256"], f"SHA alterado en {g['file']}"
        ns: dict = {}
        exec(ppath.read_text(encoding="utf-8"), ns)  # noqa: S102
        fn = ns["fit_and_predict"]
        t0 = time.perf_counter()
        preds_b2 = fn(dev_texts, dev_labels, ho_texts)
        tot_ms = (time.perf_counter() - t0) * 1000.0
        name = f"B2_gen_{g['gen_idx']}"
        preds_map[name] = preds_b2
        m = eval_metrics(name, preds_b2, holdout_docs, [tot_ms / len(ho_texts)] * len(ho_texts), 0.0, "real_execution")
        m["batch_total_ms"] = round(tot_ms, 2)
        m["build_usd"] = g["build_usd"]
        results.append(m)

    # 6. Neuronales: X3_haiku_4_5 y X4_sonnet_5_5
    key = pn.api_key()
    neural_recs: dict[str, list[dict]] = {}
    for exec_key in ("X3_haiku_4_5", "X4_sonnet_5_5"):
        recs = [call_neural_holdout(key, exec_key, d["filename"], txt) for d, txt in zip(holdout_docs, ho_texts)]
        neural_recs[exec_key] = recs
        preds_n = [r["predicted"] for r in recs]
        lats_n = [r["latency_ms"] for r in recs]
        cost_n = sum(r["cost_usd"] for r in recs)
        preds_map[exec_key] = preds_n
        results.append(eval_metrics(exec_key, preds_n, holdout_docs, lats_n, cost_n, "real_execution"))

    # 7. Cascadas congeladas (simulación contrafactual reutilizando predicciones de holdout)
    for tau in (0.02, 0.05):
        for fb_key in ("X3_haiku_4_5", "X4_sonnet_5_5"):
            p_cas, l_cas, cost_cas, esc_count = [], [], 0.0, 0
            for i in range(len(holdout_docs)):
                if m_zs[i] < tau:
                    esc_count += 1
                    r = neural_recs[fb_key][i]
                    p_cas.append(r["predicted"])
                    l_cas.append(l_zs[i] + r["latency_ms"])
                    cost_cas += r["cost_usd"]
                else:
                    p_cas.append(p_zs[i])
                    l_cas.append(l_zs[i])
            cname = f"cascade:X2a_zs_t{str(tau).replace('.', '')}_to_{fb_key}"
            m = eval_metrics(cname, p_cas, holdout_docs, l_cas, cost_cas, "counterfactual_simulation")
            m["escalated_docs"] = esc_count
            results.append(m)

    # Cascada X3 -> X4 (conf < 0.90)
    p_c34, l_c34, cost_c34, esc_34 = [], [], 0.0, 0
    for i in range(len(holdout_docs)):
        r3 = neural_recs["X3_haiku_4_5"][i]
        cost_c34 += r3["cost_usd"]
        if r3["confidence"] < 0.90 or r3["predicted"] not in SUBJECTS:
            esc_34 += 1
            r4 = neural_recs["X4_sonnet_5_5"][i]
            p_c34.append(r4["predicted"])
            l_c34.append(r3["latency_ms"] + r4["latency_ms"])
            cost_c34 += r4["cost_usd"]
        else:
            p_c34.append(r3["predicted"])
            l_c34.append(r3["latency_ms"])
    m34 = eval_metrics("cascade:X3_haiku_c090_to_X4_sonnet", p_c34, holdout_docs, l_c34, cost_c34, "counterfactual_simulation")
    m34["escalated_docs"] = esc_34
    results.append(m34)

    # 8. Ejecución real de extremo a extremo (U_apply + verificación de efectos reales)
    e2e_checks = {}
    for mname in ("X2a_tfidf_logreg", "X1_rules", "X3_haiku_4_5", "B2_gen_1"):
        e2e_checks[mname] = verify_e2e_apply(holdout_docs, preds_map[mname])

    out = {
        "split": "holdout_51_docs",
        "holdout_count": len(holdout_docs),
        "neural_holdout_cost_usd": round(spent_c202_06("C2.02.06_neural"), 5),
        "results": results,
        "e2e_effects_verification": e2e_checks,
    }
    OUT_JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"{'Método':38s} | {'Modo':12s} | {'Acc':10s} | {'DirOK':5s} | {'API USD':8s} | {'p50 ms':7s}")
    print("-" * 92)
    for r in results:
        p50 = f"{r['latency_p50_ms']:.1f}" if r["latency_p50_ms"] is not None else "—"
        print(
            f"{r['method']:38s} | {r['evaluation_mode'][:12]:12s} | "
            f"{r['correct']:2d}/{r['total']:2d} ({r['doc_accuracy']*100:5.1f}%) | "
            f"{'Sí' if r['directory_exact_success'] else 'No':5s} | {r['api_cost_usd']:8.5f} | {p50:>7s}"
        )
    print("\nVerificación real de efectos E2E:", json.dumps(e2e_checks, indent=1))


if __name__ == "__main__":
    main()
