"""C2.02.05.02 — Perfila todos los ejecutores locales (0 USD) exclusivamente sobre el split `dev` (52 docs).

Reglas estrictas:
- NUNCA lee los 51 documentos de `holdout`.
- Todos los ejecutores de `U_classify` son decisiones puras en memoria (`effects_potential = []`).
- Los ejecutores supervisados (`X2a_tfidf_cv`, `X2b_lsa_cv`) se evalúan estrictamente fuera de pliegue
  (5-fold StratifiedKFold, semilla 20261208) para evitar sobreajuste en el perfilado.
- Calcula cotas inferiores de Wilson (z = 1,96 y z = 1,645), latencias p50/p95, tiempo de construcción,
  y tasas de escalado / calidad directa para guardas candidatas (base para presupuestar C2.02.05.03).

Salida versionada: `experiments/c2_02/results/local_profiles.{json,md}`.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/profile_local.py
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

import numpy as np
from sklearn.decomposition import TruncatedSVD
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import Normalizer

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
RESULTS_DIR = HERE / "results"
SEED = 20261208

SUBJECTS = ["LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"]

# Reglas deterministas escritas a partir de los 5 nombres de categoría en task.md (cero acceso a etiquetas).
RULES: dict[str, list[str]] = {
    "LLM": [
        "large language model", "language model", "llm", "transformer", "gpt", "prompt",
        "token", "fine-tuning", "instruction tuning", "pretraining", "chatbot", "reasoning",
    ],
    "trapped_ion_and_qc": [
        "trapped ion", "trapped-ion", "quantum computing", "quantum computer", "qubit",
        "ion trap", "paul trap", "quantum gate", "entanglement", "decoherence", "damop", "laser cooling",
    ],
    "black_hole": [
        "black hole", "schwarzschild", "kerr", "event horizon", "hawking", "accretion",
        "gravitational wave", "spacetime", "relativity", "singularity", "pulsar", "quasar",
    ],
    "DNA": [
        "dna", "genome", "genomic", "nucleotide", "sequencing", "rna", "chromosome",
        "gene", "protein", "mutation", "base pair", "helix", "crispr", "polymerase",
    ],
    "music_history": [
        "music", "musical", "composer", "symphony", "baroque", "opera", "melody",
        "harmony", "instrument", "song", "jazz", "classical", "hip-hop", "rhythm", "chord",
    ],
}

PROTOTYPE_QUERIES: dict[str, str] = {
    "LLM": "large language model LLM transformer token prompt reasoning generation pretraining",
    "trapped_ion_and_qc": "trapped ion quantum computing qubit gate entanglement ion trap laser cooling",
    "black_hole": "black hole event horizon spacetime general relativity gravitational waves hawking accretion",
    "DNA": "DNA genome nucleotide sequencing RNA gene chromosome double helix molecular biology",
    "music_history": "music history composer symphony opera melody harmony rhythm song genre musical",
}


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
    idx = min(len(s) - 1, max(0, int(q * len(s))))
    return round(s[idx], 3)


def eval_x1_rules(texts: list[str], labels: list[str]) -> dict:
    preds, margins, lats = [], [], []
    for txt in texts:
        t0 = time.perf_counter()
        low = txt[:6000].lower()
        scores = {sub: sum(len(re.findall(r"\b" + re.escape(kw) + r"\b", low)) for kw in kws) for sub, kws in RULES.items()}
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        best_label, best_score = ranked[0]
        second_score = ranked[1][1]
        margin = (best_score - second_score) / max(1, best_score)
        lats.append((time.perf_counter() - t0) * 1000.0)
        preds.append(best_label)
        margins.append(margin)
    return summarize("X1_rules", "x1_code", preds, labels, margins, lats, build_ms=0.0, tau_grid=[0.30, 0.50, 0.70])


def eval_x2a_zeroshot(texts: list[str], labels: list[str]) -> dict:
    t_b0 = time.perf_counter()
    vec = TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2))
    doc_mat = vec.fit_transform([t[:8000] for t in texts])
    query_mat = vec.transform([PROTOTYPE_QUERIES[s] for s in SUBJECTS])
    build_ms = (time.perf_counter() - t_b0) * 1000.0

    preds, margins, lats = [], [], []
    for i in range(len(texts)):
        t0 = time.perf_counter()
        sims = cosine_similarity(doc_mat[i], query_mat)[0]
        order = np.argsort(-sims)
        best_idx, sec_idx = int(order[0]), int(order[1])
        margin = float(sims[best_idx] - sims[sec_idx])
        lats.append((time.perf_counter() - t0) * 1000.0)
        preds.append(SUBJECTS[best_idx])
        margins.append(margin)
    return summarize("X2a_tfidf_zeroshot", "x2_local_model", preds, labels, margins, lats, build_ms, tau_grid=[0.02, 0.05, 0.10])


def eval_cv_model(name: str, pipe_fn, texts: list[str], labels: list[str], tau_grid: list[float]) -> dict:
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    y = np.array(labels)
    preds = [""] * len(texts)
    margins = [0.0] * len(texts)
    lats = [0.0] * len(texts)
    build_times = []

    for train_idx, val_idx in skf.split(texts, y):
        t_b0 = time.perf_counter()
        pipe = pipe_fn()
        pipe.fit([texts[i][:8000] for i in train_idx], y[train_idx])
        build_times.append((time.perf_counter() - t_b0) * 1000.0)
        classes = list(pipe.classes_)
        for i in val_idx:
            t0 = time.perf_counter()
            probs = pipe.predict_proba([texts[i][:8000]])[0]
            order = np.argsort(-probs)
            preds[i] = classes[int(order[0])]
            margins[i] = float(probs[int(order[0])] - probs[int(order[1])])
            lats[i] = (time.perf_counter() - t0) * 1000.0

    return summarize(name, "x2_local_model", preds, labels, margins, lats, float(np.mean(build_times)), tau_grid)


def summarize(
    exec_id: str,
    exec_class: str,
    preds: list[str],
    labels: list[str],
    margins: list[float],
    lats: list[float],
    build_ms: float,
    tau_grid: list[float],
) -> dict:
    n = len(labels)
    correct = sum(p == y for p, y in zip(preds, labels))
    w95_lo, w95_hi = wilson(correct, n, 1.96)
    w90_lo, _ = wilson(correct, n, 1.645)

    guard_sweep = []
    for tau in tau_grid:
        direct_idx = [i for i, m in enumerate(margins) if m >= tau]
        esc_idx = [i for i, m in enumerate(margins) if m < tau]
        dir_ok = sum(preds[i] == labels[i] for i in direct_idx)
        esc_lo, esc_hi = wilson(len(esc_idx), n, 1.96)
        dir_lo, _ = wilson(dir_ok, len(direct_idx), 1.96)
        guard_sweep.append({
            "tau": tau,
            "escalated": len(esc_idx),
            "total": n,
            "escalation_rate": round(len(esc_idx) / n, 4),
            "escalation_wilson_95": [round(esc_lo, 4), round(esc_hi, 4)],
            "direct_correct": dir_ok,
            "direct_total": len(direct_idx),
            "direct_accuracy": round(dir_ok / len(direct_idx), 4) if direct_idx else None,
            "direct_wilson_95_lower": round(dir_lo, 4),
        })

    return {
        "executor_id": exec_id,
        "class": exec_class,
        "origin": "measured",
        "validity_domain": "organize-messy-files-dev-v1",
        "effects_potential": [],
        "effect_enforcement": "enforced",
        "quality": {
            "successes": correct,
            "trials": n,
            "point_estimate": round(correct / n, 4),
            "wilson_z196_lower": round(w95_lo, 4),
            "wilson_z196_upper": round(w95_hi, 4),
            "wilson_z1645_lower": round(w90_lo, 4),
        },
        "coverage": {"successes": n, "trials": n, "point_estimate": 1.0},
        "cost_usd": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
        "build_ms": round(build_ms, 2),
        "latency_p50_ms": pct(lats, 0.50),
        "latency_p95_ms": pct(lats, 0.95),
        "guard_sweep": guard_sweep,
    }


def main() -> None:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_docs = [d for d in split["documents"] if d["split"] == "dev"]
    assert len(dev_docs) == 52, f"esperados 52 docs en dev, encontrados {len(dev_docs)}"
    assert all(d["split"] == "dev" for d in dev_docs)

    texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
    labels = [d["label"] for d in dev_docs]

    profiles = [
        eval_x1_rules(texts, labels),
        eval_x2a_zeroshot(texts, labels),
        eval_cv_model(
            "X2a_tfidf_logreg_cv",
            lambda: make_pipeline(
                TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2)),
                LogisticRegression(max_iter=1000, C=2.0, random_state=SEED),
            ),
            texts,
            labels,
            tau_grid=[0.10, 0.20, 0.30],
        ),
        eval_cv_model(
            "X2b_lsa_embed_cv",
            lambda: make_pipeline(
                TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2)),
                TruncatedSVD(n_components=30, random_state=SEED),
                Normalizer(copy=False),
                LogisticRegression(max_iter=1000, C=2.0, random_state=SEED),
            ),
            texts,
            labels,
            tau_grid=[0.10, 0.20, 0.30],
        ),
    ]

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = {
        "split": "dev_only",
        "dev_docs": len(dev_docs),
        "holdout_touched": False,
        "api_cost_usd": 0.0,
        "u_extract": split["u_extract_summary"],
        "profiles": profiles,
    }
    (RESULTS_DIR / "local_profiles.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [
        "# C2.02.05.02 — Perfiles locales medidos sobre `dev` (52 documentos, 0 USD)",
        "",
        "| Ejecutor | Clase | Aciertos (dev) | Exactitud | Wilson (z=1,96) | Wilson (z=1,645) | Build (ms) | p50 (ms) | p95 (ms) |",
        "| :--- | :--- | --: | --: | --: | --: | --: | --: | --: |",
    ]
    for p in profiles:
        q = p["quality"]
        lines.append(
            f"| `{p['executor_id']}` | `{p['class']}` | {q['successes']}/{q['trials']} | "
            f"{q['point_estimate']*100:.1f} % | {q['wilson_z196_lower']*100:.1f} % | "
            f"{q['wilson_z1645_lower']*100:.1f} % | {p['build_ms']:.1f} | {p['latency_p50_ms']:.2f} | {p['latency_p95_ms']:.2f} |"
        )
    lines += ["", "## Barrido de guarda candidata (tasa de escalado y calidad directa en `dev`)", ""]
    for p in profiles:
        lines.append(f"### `{p['executor_id']}`")
        lines.append("| τ | Escalados | Tasa escalado | Directos correctos | Calidad directa | Wilson directo (z=1,96) |")
        lines.append("| --: | --: | --: | --: | --: | --: |")
        for g in p["guard_sweep"]:
            da = "—" if g["direct_accuracy"] is None else f"{g['direct_accuracy']*100:.1f} %"
            lines.append(
                f"| {g['tau']:.2f} | {g['escalated']}/{g['total']} | {g['escalation_rate']*100:.1f} % | "
                f"{g['direct_correct']}/{g['direct_total']} | {da} | {g['direct_wilson_95_lower']*100:.1f} % |"
            )
        lines.append("")
    (RESULTS_DIR / "local_profiles.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines[:10]))


if __name__ == "__main__":
    main()
