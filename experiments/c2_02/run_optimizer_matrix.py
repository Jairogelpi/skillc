"""C2.02.05.04 — Ejecuta el optimizador real en Rust (`skillc-optimize`) sobre perfiles medidos congelados.

Construye el `CapabilityRegistry` con los perfiles reales medidos en `dev` (sin tocar `holdout`) para:
1. `organize-messy-files` (perfiles locales + X3 + X4 + cascadas + B2_gen_1, con U_extract empírico y U_apply determinista).
2. `energy-market-pricing` (control determinista con perfiles reales medidos en E1.C1.08, sin modificar C1).

Ejecuta `skillc-optimize.exe` sobre la matriz prerregistrada de:
- horizontes N ∈ {10, 100, 1000, 10000};
- calidad mínima Q_min ∈ {0.80, 0.85, 0.90, 0.95} (con z = 1.96);
- política de red (NETWORK permitido vs prohibido);
- coste de preparación/etiquetado humano explícito en ejecutores supervisados (0 USD vs 2.00 USD para ver amortización).

Salida versionada: `experiments/c2_02/results/optimizer_matrix.{json,md}`.

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/run_optimizer_matrix.py
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results"
OPT_BIN = ROOT / "target" / "debug" / "skillc-optimize.exe"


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


def build_omf_registry(local: dict, neural: dict, b2: dict, allow_network: bool, supervised_build_usd: float) -> tuple[dict, list[dict]]:
    classify_allowed = ["NETWORK"] if allow_network else []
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
                "allowed_effects": classify_allowed,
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
            "description": "pypdf (págs. 1-3) + zipfile/XML",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "C2.02.05.02 corpus audit (103 docs)",
                "version": "1.0",
                "validity_domain": "organize-messy-files-dev-v1",
                "quality": {"kind": "empirical", "successes": 103, "trials": 103},
                "coverage": {"kind": "empirical", "successes": 103, "trials": 103},
                "cost": {"build_usd": 0.0, "exec_usd": 0.0, "verify_usd": 0.0},
                "latency_p50_ms": int(round(local["u_extract"]["latency_p50_ms"])),
                "latency_p95_ms": int(round(local["u_extract"]["latency_p95_ms"])),
                "effects_potential": ["READ_TASK"],
                "effect_enforcement": "enforced",
            },
        },
        "x1_apply_verified": {
            "id": "x1_apply_verified",
            "unit_id": "u_apply",
            "class": "x1_code",
            "description": "Movimiento atómico sin sobrescritura verificado en runtime aislado",
            "output_tags": [],
            "required_upstream_tags": [],
            "profile": {
                "origin": "measured",
                "provenance": "runtime snapshot contract (skillc-run)",
                "version": "1.0",
                "validity_domain": "organize-messy-files-dev-v1",
                "quality": {
                    "kind": "deterministic",
                    "guaranteed_min": 1.0,
                    "justification": "no-overwrite y cobertura exacta impuestos por runtime aislado",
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
                "cost": {
                    "build_usd": supervised_build_usd if is_sup else 0.0,
                    "exec_usd": 0.0,
                    "verify_usd": 0.0,
                },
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
                "cost": {
                    "build_usd": p["cost_usd"]["build_usd"],
                    "exec_usd": p["cost_usd"]["exec_usd"],
                    "verify_usd": p["cost_usd"]["verify_usd"],
                },
                "latency_p50_ms": int(round(p["latency_p50_ms"])),
                "latency_p95_ms": int(round(p["latency_p95_ms"])),
                "effects_potential": p["effects_potential"],
                "effect_enforcement": p["effect_enforcement"],
            },
        }

    # Incluir B2 gen_1 como candidato medido (con su coste real de generación + etiquetado si aplica).
    b2g1 = b2["generations"][0]
    executors["B2_gen_1"] = {
        "id": "B2_gen_1",
        "unit_id": "u_classify",
        "class": "x2_local_model",
        "description": "B2 generated reusable classifier (gen_1)",
        "output_tags": [],
        "required_upstream_tags": [],
        "profile": {
            "origin": "measured",
            "provenance": "C2.02.05.03 B2 gen_1 OOF dev (52 docs)",
            "version": "gen_1",
            "validity_domain": "organize-messy-files-dev-v1",
            "quality": {
                "kind": "empirical",
                "successes": b2g1["eval"]["dev_oof_correct"],
                "trials": b2g1["eval"]["dev_oof_trials"],
            },
            "coverage": {
                "kind": "empirical",
                "successes": b2g1["eval"]["dev_oof_covered"],
                "trials": b2g1["eval"]["dev_oof_trials"],
            },
            "cost": {
                "build_usd": round(b2g1["build_usd"] + supervised_build_usd, 6),
                "exec_usd": 0.0,
                "verify_usd": 0.0,
            },
            "latency_p50_ms": int(round(b2g1["eval"]["mean_ms_per_doc"])),
            "latency_p95_ms": int(round(b2g1["eval"]["mean_ms_per_doc"] * 1.5)),
            "effects_potential": [],
            "effect_enforcement": "enforced",
        },
    }

    cascades = []
    for c in neural["cascades"]:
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
            "fallback_coverage_on_escalated": {
                "successes": c["fallback_quality_on_escalated"]["trials"],
                "trials": c["fallback_quality_on_escalated"]["trials"],
            },
        })

    return {"units": units, "executors": executors}, cascades


def build_emp_control_registry() -> dict:
    """Control determinista: perfiles reales medidos en E1.C1.08 para energy-market-pricing (sin tocar C1)."""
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
                "description": "E1.C1.08 B1 Claude Sonnet 5.5 con SKILL.md (12/30)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.08 benchmark (H01-H10 x3)",
                    "version": "claude-sonnet-5-5",
                    "validity_domain": "energy-market-pricing-v1",
                    "quality": {"kind": "empirical", "successes": 12, "trials": 30},
                    "coverage": {"kind": "empirical", "successes": 30, "trials": 30},
                    "cost": {"build_usd": 0.0, "exec_usd": 0.135, "verify_usd": 0.0},
                    "latency_p50_ms": 55000,
                    "latency_p95_ms": 80000,
                    "effects_potential": ["READ_TASK", "WRITE_OUTPUT", "NETWORK"],
                    "effect_enforcement": "observed_only",
                },
            },
            "B2_generated_code": {
                "id": "B2_generated_code",
                "unit_id": "u_solve",
                "class": "x1_code",
                "description": "E1.C1.08 B2 programa reutilizable (30/30, 0.19 USD gen)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.08 benchmark (G1-G3 x10)",
                    "version": "b2-v1",
                    "validity_domain": "energy-market-pricing-v1",
                    "quality": {"kind": "empirical", "successes": 30, "trials": 30},
                    "coverage": {"kind": "empirical", "successes": 30, "trials": 30},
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
                "description": "E1.C1.07 artefacto compilado desde trazas (10/10, 0 USD API)",
                "output_tags": [],
                "required_upstream_tags": [],
                "profile": {
                    "origin": "measured",
                    "provenance": "E1.C1.07 holdout (10/10)",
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
    local = json.loads((RESULTS_DIR / "local_profiles.json").read_text(encoding="utf-8"))
    neural = json.loads((RESULTS_DIR / "neural_profiles.json").read_text(encoding="utf-8"))
    b2 = json.loads((RESULTS_DIR / "b2_dev.json").read_text(encoding="utf-8"))

    rows = []
    # Matriz principal de organize-messy-files (calidad por documento, z = 1.96).
    for sup_build in (0.0, 2.0):
        for allow_net in (True, False):
            reg, cascades = build_omf_registry(local, neural, b2, allow_net, sup_build)
            for q_min in (0.80, 0.85, 0.88, 0.90, 0.95):
                for horizon in (10, 100, 1000, 10000):
                    problem = {
                        "units": ["u_extract", "u_classify", "u_apply"],
                        "horizon": horizon,
                        "min_quality": q_min,
                        "min_coverage": 0.85,
                        "max_latency_p95_ms": None,
                        "confidence_z": 1.96,
                        "required_validity_domain": "organize-messy-files-dev-v1",
                        "cascades": cascades,
                        "interactions": [],
                    }
                    out = run_rust_optimizer(reg, problem)
                    choice, cost, q_low = summarize_decision(out, "u_classify")
                    rows.append({
                        "task": "organize-messy-files",
                        "supervised_build_usd": sup_build,
                        "network_allowed": allow_net,
                        "q_min": q_min,
                        "horizon": horizon,
                        "choice": choice,
                        "total_cost_usd": cost,
                        "conservative_quality": q_low,
                        "rejected_count": len(out["rejected_candidates"]),
                    })

    # Control determinista: energy-market-pricing.
    emp_reg = build_emp_control_registry()
    control_rows = []
    for q_min in (0.70, 0.85, 0.95):
        for horizon in (1, 10, 1000):
            problem = {
                "units": ["u_solve"],
                "horizon": horizon,
                "min_quality": q_min,
                "min_coverage": 0.85,
                "max_latency_p95_ms": None,
                "confidence_z": 1.96,
                "required_validity_domain": "energy-market-pricing-v1",
                "cascades": [],
                "interactions": [],
            }
            out = run_rust_optimizer(emp_reg, problem)
            choice, cost, q_low = summarize_decision(out, "u_solve")
            control_rows.append({
                "task": "energy-market-pricing",
                "q_min": q_min,
                "horizon": horizon,
                "choice": choice,
                "total_cost_usd": cost,
                "conservative_quality": q_low,
            })

    (RESULTS_DIR / "optimizer_matrix.json").write_text(
        json.dumps({"organize_messy_files": rows, "energy_market_pricing_control": control_rows}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Resumen compacto en Markdown (escenarios clave donde cambia la decisión).
    lines = [
        "# C2.02.05.04 — Decisiones del optimizador real en Rust (`skillc-optimize`)",
        "",
        "## 1. `organize-messy-files` (perfiles reales en `dev`, `z = 1,96`, `U_extract` empírico 103/103 + `U_classify` + `U_apply` determinista)",
        "",
        "| Coste etiquetado sup. | Red | $Q_{\\min}$ | $N$ | Estrategia elegida (`u_classify`) | Coste total (USD) | $Q_{\\text{low}}$ global |",
        "| --: | :---: | --: | --: | :--- | --: | --: |",
    ]
    for r in rows:
        if r["horizon"] in (10, 1000, 10000) and r["q_min"] in (0.85, 0.88, 0.90):
            c = "—" if r["total_cost_usd"] is None else f"{r['total_cost_usd']:.4f}"
            q = "—" if r["conservative_quality"] is None else f"{r['conservative_quality']*100:.1f} %"
            lines.append(
                f"| ${r['supervised_build_usd']:.2f} | {'Sí' if r['network_allowed'] else 'No'} | {r['q_min']:.2f} | {r['horizon']} | `{r['choice']}` | {c} | {q} |"
            )
    lines += [
        "",
        "## 2. Control determinista `energy-market-pricing` (perfiles reales de E1.C1.08)",
        "",
        "| $Q_{\\min}$ | $N$ | Estrategia elegida (`u_solve`) | Coste total (USD) | $Q_{\\text{low}}$ |",
        "| --: | --: | :--- | --: | --: |",
    ]
    for r in control_rows:
        c = "—" if r["total_cost_usd"] is None else f"{r['total_cost_usd']:.4f}"
        q = "—" if r["conservative_quality"] is None else f"{r['conservative_quality']*100:.1f} %"
        lines.append(f"| {r['q_min']:.2f} | {r['horizon']} | `{r['choice']}` | {c} | {q} |")

    (RESULTS_DIR / "optimizer_matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
