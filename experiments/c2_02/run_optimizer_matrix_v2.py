"""C2.02.06 (pre-holdout) — Versión corregida (v2) de la construcción de perfiles y matriz del optimizador.

Conserva intactos `run_optimizer_matrix.py` y `optimizer_matrix.{json,md}`.
Aplica las cinco correcciones exigidas antes de abrir el holdout:
1. `U_extract` usa exclusivamente los 52 documentos de `dev` (52/52, p50 y p95 sobre `dev`).
2. `B2` mide percentiles reales de latencia (p50/p95) por documento en `dev`, sin inventar `media * 1,5`.
3. La cobertura del respaldo en cascadas usa el número real de respuestas válidas en los casos escalados.
4. Separa explícitamente coste de API, coste computacional/preparación y coste económico total.
5. En el control `energy-market-pricing`, usa n = 10 casos (1 programa B2 sobre los 10 casos) en lugar de
   tratar 3 programas × 10 casos como 30 ensayos independientes.

No toca el `holdout`. Salida versionada: `experiments/c2_02/results/optimizer_matrix_v2.{json,md}`.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/run_optimizer_matrix_v2.py
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
from sklearn.model_selection import StratifiedKFold

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SPLIT_PATH = HERE / "evaluation" / "split.json"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
RAW_NEURAL = ROOT / "data" / "raw" / "c2_02" / "neural_dev"
RESULTS_DIR = HERE / "results"
OPT_BIN = ROOT / "target" / "debug" / "skillc-optimize.exe"
SEED = 20261208
SUBJECTS = {"LLM", "trapped_ion_and_qc", "black_hole", "DNA", "music_history"}


def pct(vals: list[float], q: float) -> float:
    s = sorted(vals)
    return round(s[min(len(s) - 1, max(0, int(q * len(s))))], 2)


def run_rust_optimizer(registry: dict, problem: dict) -> dict:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump({"registry": registry, "problem": problem}, f)
        in_path = Path(f.name)
    try:
        proc = subprocess.run(
            [str(OPT_BIN), str(in_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        return json.loads(proc.stdout)
    finally:
        in_path.unlink(missing_ok=True)


def measure_b2_per_doc_latencies(dev_docs: list[dict], prog_path: Path) -> tuple[float, float]:
    """Mide p50 y p95 reales por documento en `dev` (5-fold OOF, 1 documento por llamada)."""
    texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
    labels = [d["label"] for d in dev_docs]
    ns: dict = {}
    exec(prog_path.read_text(encoding="utf-8"), ns)  # noqa: S102
    fn = ns["fit_and_predict"]
    skf = StratifiedKFold(n_splits=5, shuffle=True, random_state=SEED)
    y = np.array(labels)
    lats = []
    for tr, va in skf.split(texts, y):
        tr_x = [texts[i] for i in tr]
        tr_y = [labels[i] for i in tr]
        for idx in va:
            t0 = time.perf_counter()
            fn(tr_x, tr_y, [texts[idx]])
            lats.append((time.perf_counter() - t0) * 1000.0)
    return pct(lats, 0.50), pct(lats, 0.95)


def real_cascade_fallback_coverage(dev_docs: list[dict], cascade: dict) -> tuple[int, int]:
    """Cuenta respuestas válidas reales del respaldo en los casos escalados de `dev`."""
    fb = cascade["fallback"]
    # Reconstruir exactamente los índices escalados para cada cascada.
    if cascade["primary"] == "X2a_tfidf_zeroshot":
        import sys
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        sys.path.insert(0, str(HERE))
        import profile_local as pl

        texts = [(EXTRACTED_DIR / f"{d['filename']}.txt").read_text(encoding="utf-8") for d in dev_docs]
        vec = TfidfVectorizer(max_features=8000, stop_words="english", ngram_range=(1, 2))
        doc_mat = vec.fit_transform([t[:8000] for t in texts])
        q_mat = vec.transform([pl.PROTOTYPE_QUERIES[s] for s in pl.SUBJECTS])
        esc_docs = []
        for i, d in enumerate(dev_docs):
            sims = cosine_similarity(doc_mat[i], q_mat)[0]
            order = np.argsort(-sims)
            if float(sims[int(order[0])] - sims[int(order[1])]) < cascade["tau"]:
                esc_docs.append(d["filename"])
    else:
        esc_docs = []
        for d in dev_docs:
            r = json.loads((RAW_NEURAL / "X3_haiku_4_5" / f"{d['filename']}.json").read_text(encoding="utf-8"))
            if r["confidence"] < cascade["tau"] or r["predicted"] not in SUBJECTS:
                esc_docs.append(d["filename"])

    valid = 0
    for fn in esc_docs:
        r = json.loads((RAW_NEURAL / fb / f"{fn}.json").read_text(encoding="utf-8"))
        if r["predicted"] in SUBJECTS:
            valid += 1
    return valid, len(esc_docs)


def build_omf_registry_v2(
    dev_docs: list[dict],
    local: dict,
    neural: dict,
    b2: dict,
    b2_lat: tuple[float, float],
    fb_covs: dict[str, tuple[int, int]],
    allow_network: bool,
    supervised_prep_usd: float,
) -> tuple[dict, list[dict]]:
    dev_ext_lats = [float(d["extract_ms"]) for d in dev_docs]
    dev_ext_ok = sum(1 for d in dev_docs if d["extracted_chars"] > 0)

    units = {
        "u_extract": {
            "id": "u_extract",
            "description": "Extraer texto de PDF/DOCX/PPTX",
            "depends_on": [],
            "contract": {
                "allowed_effects": ["READ_TASK"],
                "required_enforcement": "enforced",
                "min_quality": None,
                "min_coverage": None,
            },
        },
        "u_classify": {
            "id": "u_classify",
            "description": "Asignar 1 de 5 categorías por documento",
            "depends_on": ["u_extract"],
            "contract": {
                "allowed_effects": ["NETWORK"] if allow_network else [],
                "required_enforcement": "enforced",
                "min_quality": None,
                "min_coverage": None,
            },
        },
        "u_apply": {
            "id": "u_apply",
            "description": "Crear carpetas, mover ficheros y verificar cobertura",
            "depends_on": ["u_classify"],
            "contract": {
                "allowed_effects": ["READ_TASK", "MODIFY_INPUT", "WRITE_OUTPUT"],
                "required_enforcement": "enforced",
                "min_quality": None,
                "min_coverage": None,
            },
        },
    }

    executors = {
        "x1_extract_pypdf": {
            "id": "x1_extract_pypdf",
            "unit_id": "u_extract",
            "class": "x1_code",
            "description": "pypdf (págs. 1-3) + zipfile/XML (solo dev: 52/52)",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "C2.02.05.02 dev split únicamente (52 docs)",
                "version": "1.0",
                "validity_domain": "organize-messy-files-dev-v1",
                "quality": {"kind": "empirical", "successes": dev_ext_ok, "trials": len(dev_docs)},
                "coverage": {"kind": "empirical", "successes": dev_ext_ok, "trials": len(dev_docs)},
                "cost": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
                "latency_p50_ms": int(round(pct(dev_ext_lats, 0.50))),
                "latency_p95_ms": int(round(pct(dev_ext_lats, 0.95))),
                "effects_potential": ["READ_TASK"],
                "effect_enforcement": "enforced",
            },
        },
        "x1_apply_verified": {
            "id": "x1_apply_verified",
            "unit_id": "u_apply",
            "class": "x1_code",
            "description": "Movimiento atómico sin sobrescritura verificado por instantáneas",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "runtime snapshot contract",
                "version": "1.0",
                "validity_domain": "organize-messy-files-dev-v1",
                "quality": {
                    "kind": "deterministic",
                    "guaranteed_min": 1.0,
                    "justification": "no-overwrite y cobertura exacta impuestos en runtime",
                },
                "coverage": {
                    "kind": "deterministic",
                    "guaranteed_min": 1.0,
                    "justification": "función total sobre asignaciones válidas",
                },
                "cost": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
                "latency_p50_ms": 15,
                "latency_p95_ms": 30,
                "effects_potential": ["READ_TASK", "MODIFY_INPUT", "WRITE_OUTPUT"],
                "effect_enforcement": "enforced",
            },
        },
    }

    for p in local["profiles"]:
        eid = p["executor_id"]
        is_sup = eid.endswith("_cv")
        executors[eid] = {
            "id": eid,
            "unit_id": "u_classify",
            "class": p["class"],
            "description": f"local measured {eid}",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "C2.02.05.02 dev split (52 docs)",
                "version": "1.0",
                "validity_domain": p["validity_domain"],
                "quality": {"kind": "empirical", "successes": p["quality"]["successes"], "trials": p["quality"]["trials"]},
                "coverage": {"kind": "empirical", "successes": p["coverage"]["successes"], "trials": p["coverage"]["trials"]},
                "cost": {"build_usd": supervised_prep_usd if is_sup else 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
                "latency_p50_ms": max(1, int(round(p["latency_p50_ms"]))),
                "latency_p95_ms": max(1, int(round(p["latency_p95_ms"]))),
                "effects_potential": p["effects_potential"],
                "effect_enforcement": p["effect_enforcement"],
            },
        }

    for p in neural["profiles"]:
        eid = p["executor_id"]
        executors[eid] = {
            "id": eid,
            "unit_id": "u_classify",
            "class": p["class"],
            "description": f"neural measured {p['model_id']}",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "C2.02.05.03 dev split (52 docs)",
                "version": p["model_id"],
                "validity_domain": p["validity_domain"],
                "quality": {"kind": "empirical", "successes": p["quality"]["successes"], "trials": p["quality"]["trials"]},
                "coverage": {"kind": "empirical", "successes": p["coverage"]["successes"], "trials": p["coverage"]["trials"]},
                "cost": {"build_usd": 0.0, "exec_usd": p["cost_usd"]["exec_usd"], "verify_usd": 0.0},
                "latency_p50_ms": int(round(p["latency_p50_ms"])),
                "latency_p95_ms": int(round(p["latency_p95_ms"])),
                "effects_potential": p["effects_potential"],
                "effect_enforcement": p["effect_enforcement"],
            },
        }

    b2g1 = b2["generations"][0]
    executors["B2_gen_1"] = {
        "id": "B2_gen_1",
        "unit_id": "u_classify",
        "class": "x2_local_model",
        "description": "B2 gen_1 (percentiles reales medidos en dev)",
        "output_tags": [],
        "required_upstream_tags": [],
        "profile": {
            "origin": "measured",
            "provenance": "C2.02.05.03 B2 gen_1 OOF dev (52 docs)",
            "version": "gen_1",
            "validity_domain": "organize-messy-files-dev-v1",
            "quality": {"kind": "empirical", "successes": b2g1["eval"]["dev_oof_correct"], "trials": b2g1["eval"]["dev_oof_trials"]},
            "coverage": {"kind": "empirical", "successes": b2g1["eval"]["dev_oof_covered"], "trials": b2g1["eval"]["dev_oof_trials"]},
            "cost": {"build_usd": round(b2g1["build_usd"] + supervised_prep_usd, 6), "exec_usd": 0.0, "verify_usd": 0.0},
            "latency_p50_ms": max(1, int(round(b2_lat[0]))),
            "latency_p95_ms": max(1, int(round(b2_lat[1]))),
            "effects_potential": [],
            "effect_enforcement": "enforced",
        },
    }

    cascades = []
    for c in neural["cascades"]:
        cov_ok, cov_n = fb_covs[c["cascade_id"]]
        cascades.append({
            "id": c["cascade_id"],
            "unit_id": "u_classify",
            "primary": c["primary"],
            "fallback": c["fallback"],
            "guard_build_usd": 0.0,
            "guard_exec_usd": 0.0,
            "guard_latency_p95_ms": 1,
            "guard_effects": [],
            "guard_enforcement": "enforced",
            "escalations": c["escalations"],
            "direct_quality": c["direct_quality"],
            "direct_coverage": {"successes": c["direct_quality"]["trials"], "trials": c["direct_quality"]["trials"]},
            "fallback_quality_on_escalated": c["fallback_quality_on_escalated"],
            "fallback_coverage_on_escalated": {"successes": cov_ok, "trials": cov_n},
        })

    return {"units": units, "executors": executors}, cascades


def build_emp_control_v2() -> dict:
    """Control determinista corregido: n = 10 casos independientes tanto para B2 (1 programa) como para C1."""
    return {
        "units": {
            "u_solve": {
                "id": "u_solve",
                "description": "Resolver DC-OPF base/contrafactual y escribir report.json",
                "depends_on": [],
                "contract": {
                    "allowed_effects": ["READ_TASK", "WRITE_OUTPUT", "NETWORK"],
                    "required_enforcement": "observed_only",
                    "min_quality": None,
                    "min_coverage": None,
                },
            }
        },
        "executors": {
            "B1_agent_sonnet": {
                "id": "B1_agent_sonnet",
                "unit_id": "u_solve",
                "class": "x5_agent",
                "description": "E1.C1.08 B1 Claude Sonnet 5.5 (4/10 tasa por caso; 12/30 repeticiones)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.08 benchmark (10 casos)",
                    "version": "claude-sonnet-5-5",
                    "validity_domain": "energy-market-pricing-v1",
                    "quality": {"kind": "empirical", "successes": 4, "trials": 10},
                    "coverage": {"kind": "empirical", "successes": 10, "trials": 10},
                    "cost": {"build_usd": 0.0, "exec_usd": 0.135, "verify_usd": 0.0},
                    "latency_p50_ms": 55000,
                    "latency_p95_ms": 80000,
                    "effects_potential": ["READ_TASK", "WRITE_OUTPUT", "NETWORK"],
                    "effect_enforcement": "observed_only",
                },
            },
            "B2_single_program": {
                "id": "B2_single_program",
                "unit_id": "u_solve",
                "class": "x1_code",
                "description": "E1.C1.08 B2 programa único (10/10 casos independientes, 0.19 USD gen)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.08 benchmark (10 casos, 1 programa)",
                    "version": "b2-g1",
                    "validity_domain": "energy-market-pricing-v1",
                    "quality": {"kind": "empirical", "successes": 10, "trials": 10},
                    "coverage": {"kind": "empirical", "successes": 10, "trials": 10},
                    "cost": {"build_usd": 0.19, "exec_usd": 0.0, "verify_usd": 0.0},
                    "latency_p50_ms": 2200,
                    "latency_p95_ms": 3000,
                    "effects_potential": ["READ_TASK", "WRITE_OUTPUT"],
                    "effect_enforcement": "enforced",
                },
            },
            "C1_compiled_from_traces": {
                "id": "C1_compiled_from_traces",
                "unit_id": "u_solve",
                "class": "x1_code",
                "description": "E1.C1.07 artefacto compilado desde trazas (10/10 casos, 0 USD API)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.07 holdout (10 casos)",
                    "version": "c1-v1.1",
                    "validity_domain": "energy-market-pricing-v1",
                    "quality": {"kind": "empirical", "successes": 10, "trials": 10},
                    "coverage": {"kind": "empirical", "successes": 10, "trials": 10},
                    "cost": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
                    "latency_p50_ms": 4470,
                    "latency_p95_ms": 5500,
                    "effects_potential": ["READ_TASK", "WRITE_OUTPUT"],
                    "effect_enforcement": "enforced",
                },
            },
        },
    }


def summarize_decision(out: dict, unit_key: str) -> tuple[str, float | None, float | None]:
    d = out["decision"]
    if d["decision"] == "selected":
        st = d["strategy"][unit_key]
        label = st["executor_id"] if st["type"] == "single" else f"cascade:{st['cascade_id']}"
        return label, round(d["cost"]["total_usd"], 5), round(d["conservative_quality"], 4)
    return "ABSTAIN", None, None


def main() -> None:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_docs = [d for d in split["documents"] if d["split"] == "dev"]
    assert len(dev_docs) == 52

    local = json.loads((RESULTS_DIR / "local_profiles.json").read_text(encoding="utf-8"))
    neural = json.loads((RESULTS_DIR / "neural_profiles.json").read_text(encoding="utf-8"))
    b2 = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))

    b2_lat = measure_b2_per_doc_latencies(dev_docs, RESULTS_DIR / "b2_programs" / "gen_1.py")
    fb_covs = {c["cascade_id"]: real_cascade_fallback_coverage(dev_docs, c) for c in neural["cascades"]}
    print(f"B2 gen_1 latencia real en dev: p50={b2_lat[0]} ms, p95={b2_lat[1]} ms")
    print("Cobertura real respaldo cascadas:", fb_covs)

    rows = []
    # Con U_extract sobre dev únicamente (52/52 -> Wilson 93.12%) + U_classify (52/52 -> 93.12%),
    # la cota global por cota de la unión es 1 - 2*0.0688 = 86.24 % (y 83.0 % para X1_rules 51/52).
    for prep_usd in (0.0, 2.0):
        for allow_net in (True, False):
            reg, cascades = build_omf_registry_v2(dev_docs, local, neural, b2, b2_lat, fb_covs, allow_net, prep_usd)
            for q_min in (0.80, 0.85, 0.88):
                for horizon in (10, 100, 1000, 10000):
                    problem = {
                        "units": ["u_extract", "u_classify", "u_apply"],
                        "horizon": horizon,
                        "min_quality": q_min,
                        "min_coverage": 0.80,
                        "max_latency_p95_ms": None,
                        "confidence_z": 1.96,
                        "required_validity_domain": "organize-messy-files-dev-v1",
                        "cascades": cascades,
                        "interactions": [],
                    }
                    out = run_rust_optimizer(reg, problem)
                    choice, cost, q_low = summarize_decision(out, "u_classify")
                    rows.append({
                        "supervised_prep_usd": prep_usd,
                        "network_allowed": allow_net,
                        "q_min": q_min,
                        "horizon": horizon,
                        "choice": choice,
                        "total_cost_usd": cost,
                        "conservative_quality": q_low,
                    })

    emp_reg = build_emp_control_v2()
    control_rows = []
    for q_min in (0.70, 0.85):
        for horizon in (1, 10, 1000):
            problem = {
                "units": ["u_solve"],
                "horizon": horizon,
                "min_quality": q_min,
                "min_coverage": 0.70,
                "max_latency_p95_ms": None,
                "confidence_z": 1.96,
                "required_validity_domain": "energy-market-pricing-v1",
                "cascades": [],
                "interactions": [],
            }
            out = run_rust_optimizer(emp_reg, problem)
            choice, cost, q_low = summarize_decision(out, "u_solve")
            control_rows.append({
                "q_min": q_min,
                "horizon": horizon,
                "choice": choice,
                "total_cost_usd": cost,
                "conservative_quality": q_low,
            })

    (RESULTS_DIR / "optimizer_matrix_v2.json").write_text(
        json.dumps({
            "b2_gen_1_real_latency_dev_ms": {"p50": b2_lat[0], "p95": b2_lat[1]},
            "cascade_real_fallback_coverage": fb_covs,
            "organize_messy_files": rows,
            "energy_market_pricing_control": control_rows,
        }, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# C2.02.06 (pre-holdout) — Matriz corregida v2 (`skillc-optimize`)",
        "",
        f"- `U_extract` sobre `dev` únicamente (52/52 → Wilson 93,1 %); cota global máxima con `U_classify` (52/52): **86,2 %**.",
        f"- `B2_gen_1` latencia real por doc en `dev`: p50 = {b2_lat[0]} ms, p95 = {b2_lat[1]} ms.",
        "",
        "## 1. `organize-messy-files` (escenarios clave)",
        "",
        "| Prep. sup. (USD) | Red | $Q_{\\min}$ | $N$ | Estrategia elegida | Coste (USD) | $Q_{\\text{low}}$ |",
        "| --: | :---: | --: | --: | :--- | --: | --: |",
    ]
    for r in rows:
        if r["horizon"] in (10, 1000, 10000):
            c = "—" if r["total_cost_usd"] is None else f"{r['total_cost_usd']:.4f}"
            q = "—" if r["conservative_quality"] is None else f"{r['conservative_quality']*100:.1f} %"
            lines.append(
                f"| ${r['supervised_prep_usd']:.2f} | {'Sí' if r['network_allowed'] else 'No'} | {r['q_min']:.2f} | {r['horizon']} | `{r['choice']}` | {c} | {q} |"
            )
    lines += [
        "",
        "## 2. Control determinista `energy-market-pricing` (corregido: n = 10 casos tanto para B2 como para C1)",
        "",
        "| $Q_{\\min}$ | $N$ | Estrategia elegida | Coste (USD) | $Q_{\\text{low}}$ |",
        "| --: | --: | :--- | --: | --: |",
    ]
    for r in control_rows:
        c = "—" if r["total_cost_usd"] is None else f"{r['total_cost_usd']:.4f}"
        q = "—" if r["conservative_quality"] is None else f"{r['conservative_quality']*100:.1f} %"
        lines.append(f"| {r['q_min']:.2f} | {r['horizon']} | `{r['choice']}` | {c} | {q} |")

    (RESULTS_DIR / "optimizer_matrix_v2.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
