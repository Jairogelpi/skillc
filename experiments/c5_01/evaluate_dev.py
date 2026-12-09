"""Evaluación reproducible de C5.01.04 sobre las 6 habilidades reales de desarrollo.

Ejecuta `skillc analyze` como proceso independiente sobre cada SKILL.md de `dev`
(sin tocar jamás las 6 habilidades reservadas de `holdout`) y compara la salida
contra las anotaciones independientes congeladas en `dev_references.json`.
"""

import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data/manifests/c5_01_skills.json"
REFS = ROOT / "experiments/c5_01/dev_references.json"
OUT_DIR = ROOT / "experiments/c5_01/results"
SKILLC_BIN = ROOT / "target/debug/skillc.exe" if (ROOT / "target/debug/skillc.exe").exists() else ROOT / "target/debug/skillc"


def line_matches(span: dict, hint: int, tol: int = 6) -> bool:
    return (span["start_line"] - tol) <= hint <= (span["end_line"] + tol)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    refs = {s["skill_id"]: s for s in json.loads(REFS.read_text(encoding="utf-8"))["skills"]}

    dev_entries = [e for e in manifest["skills"] if e["split"] == "dev"]
    results = []
    totals = {
        "steps_found": 0,
        "steps_total": 0,
        "constraints_found": 0,
        "constraints_total": 0,
        "constraints_extracted": 0,
        "cf_found": 0,
        "cf_total": 0,
        "cf_extracted": 0,
        "resources_found": 0,
        "resources_total": 0,
        "resources_extracted": 0,
        "spans_valid": 0,
        "spans_total": 0,
        "neural_need_matches": 0,
    }

    for entry in dev_entries:
        sid = entry["skill_id"]
        md_path = ROOT / entry["relative_path"]
        out_json = OUT_DIR / f"{sid}.semantic.json"
        t0 = time.perf_counter()
        proc = subprocess.run(
            [str(SKILLC_BIN), "analyze", str(md_path), "--out", str(out_json)],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        model = json.loads(out_json.read_text(encoding="utf-8"))
        ref = refs[sid]
        total_lines = entry["lines"]

        # 1. Validar todos los SourceSpan
        all_spans = (
            [o["span"] for o in model["objectives"]]
            + [i["span"] for i in model["instructions"]]
            + [c["span"] for c in model["constraints"]]
            + [cf["span"] for cf in model["control_flow"]]
            + [r["span"] for r in model["resources"]]
            + [a["span"] for a in model["ambiguities"]]
        )
        valid_spans = sum(
            1
            for s in all_spans
            if 1 <= s["start_line"] <= s["end_line"] <= total_lines and bool(s["excerpt"].strip())
        )
        totals["spans_valid"] += valid_spans
        totals["spans_total"] += len(all_spans)

        # 2. Cobertura de palabras clave de objetivo
        obj_blob = " ".join(o["text"].lower() for o in model["objectives"])
        obj_hits = sum(1 for kw in ref["expected_objective_keywords"] if kw.lower() in obj_blob)

        # 3. Cobertura de pasos operativos
        op_insts = [i for i in model["instructions"] if i["kind"] == "operational"]
        step_hits = []
        step_misses = []
        for st in ref["expected_operational_steps"]:
            if any(line_matches(i["span"], st["line_hint"], tol=8) for i in op_insts):
                step_hits.append(st["label"])
            else:
                step_misses.append(st["label"])

        # 4. Cobertura de restricciones
        cons_hits = []
        cons_misses = []
        for c in ref["expected_constraints"]:
            if any(line_matches(ec["span"], c["line_hint"], tol=6) for ec in model["constraints"]):
                cons_hits.append(c["summary"])
            else:
                cons_misses.append(c["summary"])

        # 5. Cobertura de flujo de control
        cf_hits = []
        cf_misses = []
        for cf in ref["expected_control_flow"]:
            if any(line_matches(ecf["span"], cf["line_hint"], tol=6) for ecf in model["control_flow"]):
                cf_hits.append(cf["summary"])
            else:
                cf_misses.append(cf["summary"])

        # 6. Cobertura de recursos
        res_targets = {r["target"].lower(): r for r in model["resources"]}
        res_hits = []
        res_misses = []
        for r in ref["expected_resources"]:
            t_low = r["target"].lower()
            matched = t_low in res_targets or any(t_low in k for k in res_targets)
            if matched:
                res_hits.append(r["target"])
            else:
                res_misses.append(r["target"])

        # 7. Separación de ejemplos
        example_count = model["summary"]["example_blocks"]
        examples_ok = (example_count > 0) if ref["expected_example_sections"] else True

        # 8. Necesidad de Nivel 3 neuronal
        neural_pred = model["summary"]["neural_resolution_required"]
        neural_match = neural_pred == ref["needs_neural_for_semantics"]

        totals["steps_found"] += len(step_hits)
        totals["steps_total"] += len(ref["expected_operational_steps"])
        totals["constraints_found"] += len(cons_hits)
        totals["constraints_total"] += len(ref["expected_constraints"])
        totals["constraints_extracted"] += len(model["constraints"])
        totals["cf_found"] += len(cf_hits)
        totals["cf_total"] += len(ref["expected_control_flow"])
        totals["cf_extracted"] += len(model["control_flow"])
        totals["resources_found"] += len(res_hits)
        totals["resources_total"] += len(ref["expected_resources"])
        totals["resources_extracted"] += len(model["resources"])
        totals["neural_need_matches"] += int(neural_match)

        results.append(
            {
                "skill_id": sid,
                "archetype": entry["archetype"],
                "elapsed_ms": elapsed_ms,
                "objective_kw_recall": f"{obj_hits}/{len(ref['expected_objective_keywords'])}",
                "steps_recall": f"{len(step_hits)}/{len(ref['expected_operational_steps'])}",
                "step_misses": step_misses,
                "constraints_recall": f"{len(cons_hits)}/{len(ref['expected_constraints'])}",
                "constraints_extracted": len(model["constraints"]),
                "constraint_misses": cons_misses,
                "control_flow_recall": f"{len(cf_hits)}/{len(ref['expected_control_flow'])}",
                "control_flow_extracted": len(model["control_flow"]),
                "cf_misses": cf_misses,
                "resources_recall": f"{len(res_hits)}/{len(ref['expected_resources'])}",
                "resources_extracted": len(model["resources"]),
                "resource_misses": res_misses,
                "examples_isolated": examples_ok,
                "example_blocks": example_count,
                "spans_valid": f"{valid_spans}/{len(all_spans)}",
                "ambiguities_found": len(model["ambiguities"]),
                "neural_predicted": neural_pred,
                "neural_expected": ref["needs_neural_for_semantics"],
            }
        )

    summary = {"totals": totals, "skills": results}
    (OUT_DIR / "dev_eval_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
