"""C5.06.00 — Auditoría causal sin coste de API ($0.00 USD).

Compara las 9 consultas `dev` de C5.05 contra `DATA`, `std_ctx` (entrada C5.05),
`compiled_ctx` (C3 manual) y las salidas reales de los ejecutores generados en C5.05
(sin modificarlos) para medir exactamente dónde se pierde la evidencia y si los alias
internos son resolubles a partir de las entradas disponibles.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
DEV_DS_PATH = ROOT / "experiments/c3/results/dev_dataset.json"
DEV_REFS_PATH = ROOT / "experiments/c3/evaluation/dev_references.json"
C3_PROFILES_PATH = ROOT / "experiments/c3/results/dev_neural_profiles.json"
C505_RES_PATH = ROOT / "experiments/c5_05/dev_phase_results.json"
C505_COMPILED = ROOT / "experiments/c5_05/dev_compiled"
C505_B2 = ROOT / "experiments/c5_05/dev_b2"
OUT_PATH = Path(__file__).resolve().parent / "causal_audit_results.json"


def load_dev_n9() -> list[dict]:
    ds = json.loads(DEV_DS_PATH.read_text(encoding="utf-8"))["cases"]
    refs = json.loads(DEV_REFS_PATH.read_text(encoding="utf-8"))["references"]
    counts: dict[str, int] = {}
    out = []
    for c in ds:
        tt = c["task_type"]
        if counts.get(tt, 0) >= 3:
            continue
        counts[tt] = counts.get(tt, 0) + 1
        qid = c["query_id"]
        out.append(
            {
                "id": qid,
                "product": c["product"],
                "task_type": tt,
                "question": c["question"],
                "std_ctx": c["std_ctx"],
                "struct_ctx": c.get("struct_ctx", ""),
                "compiled_ctx": c.get("compiled_ctx", ""),
                "expected": sorted(set(refs[qid]["expected"])),
                "evidence_note": refs[qid].get("evidence", ""),
            }
        )
    return out


def evidence_recall(text: str, expected: list[str]) -> tuple[int, int, float]:
    """Cuenta cuántos elementos esperados (eid_... o URL) aparecen literalmente en `text`."""
    if not expected:
        return 0, 0, 1.0
    low = text.lower()
    found = sum(1 for item in expected if item.lower() in low)
    return found, len(expected), round(found / len(expected), 4)


DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"


def run_prep_script_docker(work_dir: Path, rel_script: str, stdin_obj: dict, extra_rw_dir: Path | None = None) -> str:
    """Ejecuta el preprocesador generado de C5.05 bajo aislamiento Docker (--network none --read-only, sin API key)."""
    cmd = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network",
        "none",
        "--read-only",
        "--memory",
        "256m",
        "--cpus",
        "1",
        "-v",
        f"{str(work_dir.resolve())}:/work:ro",
        "-w",
        "/work",
    ]
    if extra_rw_dir is not None:
        cmd.extend(["-v", f"{str(extra_rw_dir.resolve())}:/cache:rw"])
    cmd.extend([DOCKER_IMAGE, "python3", rel_script])
    import os
    clean_env = {k: v for k, v in os.environ.items() if "ANTHROPIC" not in k.upper()}
    proc = subprocess.run(
        cmd,
        input=json.dumps(stdin_obj, ensure_ascii=False).encode("utf-8"),
        capture_output=True,
        env=clean_env,
        timeout=30,
    )
    if proc.returncode != 0:
        return f"__ERROR__: {proc.stderr.decode('utf-8', 'replace').strip()[:200]}"
    return proc.stdout.decode("utf-8", "replace")


def check_alias_in_text(product: str, evidence_note: object, text: str) -> dict:
    """Comprueba si el nombre comercial y el alias interno (si existe) aparecen en `text`."""
    low = text.lower()
    has_product = product.lower() in low
    # Extraer posible alias de la nota de evidencia de C3 (p.ej. onforcex, ainaix, backaix)
    m = re.search(r"latest_([a-z0-9]+)_", str(evidence_note).lower())
    alias = m.group(1) if m else None
    has_alias = (alias in low) if alias else None
    return {"product_in_text": has_product, "alias": alias, "alias_in_text": has_alias}


def main() -> None:
    cases = load_dev_n9()
    c3_profiles = json.loads(C3_PROFILES_PATH.read_text(encoding="utf-8"))
    c505_res = json.loads(C505_RES_PATH.read_text(encoding="utf-8"))

    # Extraer resultados C3 en dev para las mismas 9 consultas (estructura `runs` de dev_neural_profiles.json)
    c3_by_arm_qid: dict[str, dict[str, dict]] = {}
    for r in c3_profiles.get("runs", []):
        arm_name = r.get("config") or f"{r.get('executor', 'unk')}__{r.get('context_mode', 'unk')}"
        qid = r.get("query_id")
        if qid:
            c3_by_arm_qid.setdefault(arm_name, {})[qid] = r

    # Verificar metadata en DATA/metadata
    metadata_files = sorted(p.name for p in (DATA_DIR / "metadata").glob("*")) if (DATA_DIR / "metadata").exists() else []

    audit_cases = []
    for c in cases:
        qid = c["id"]
        exp = c["expected"]
        inp = {
            "product": c["product"],
            "task_type": c["task_type"],
            "question": c["question"],
            "raw_artifacts": c["std_ctx"],
        }

        std_f, std_n, std_rec = evidence_recall(c["std_ctx"], exp)
        str_f, str_n, str_rec = evidence_recall(c["struct_ctx"], exp)
        cmp_f, cmp_n, cmp_rec = evidence_recall(c["compiled_ctx"], exp)

        # Ejecutar preprocesadores generados en C5.05 bajo aislamiento Docker (SIN modificarlos)
        tmp_cache = Path.cwd() / "tmp_audit_cache"
        tmp_cache.mkdir(parents=True, exist_ok=True)
        cand_b_out = run_prep_script_docker(
            C505_COMPILED,
            "artifacts/cand_b_prep.py",
            {"included_inputs": inp, "included_upstream": {}},
        )
        cand_c_out = run_prep_script_docker(
            C505_COMPILED,
            "artifacts/cand_c_prep.py",
            {"included_inputs": inp, "included_upstream": {}},
        )
        b2_out = run_prep_script_docker(
            C505_B2,
            "b2_solver.py",
            {"phase": "prepare", "input": inp, "cache_dir": "/cache"},
            extra_rw_dir=tmp_cache,
        )

        cb_f, cb_n, cb_rec = evidence_recall(cand_b_out, exp)
        cc_f, cc_n, cc_rec = evidence_recall(cand_c_out, exp)
        b2_f, b2_n, b2_rec = evidence_recall(b2_out, exp)

        # Verificar ruta real DATA/products/<Product>.json + DATA/metadata/employee.json
        prod_file = DATA_DIR / "products" / f"{c['product']}.json"
        emp_file = DATA_DIR / "metadata" / "employee.json"
        prod_raw = prod_file.read_text(encoding="utf-8") if prod_file.exists() else ""
        emp_raw = emp_file.read_text(encoding="utf-8") if emp_file.exists() else ""
        full_prod_f, full_prod_n, full_prod_rec = evidence_recall(prod_raw, exp)
        full_plus_emp_f, full_plus_emp_n, full_plus_emp_rec = evidence_recall(prod_raw + "\n" + emp_raw, exp)
        alias_std = check_alias_in_text(c["product"], c["evidence_note"], c["std_ctx"])
        alias_prod = check_alias_in_text(c["product"], c["evidence_note"], prod_raw)

        # Resultados C3 en este caso
        c3_scores = {}
        for arm_name, qmap in c3_by_arm_qid.items():
            if qid in qmap:
                c3_scores[arm_name] = {"f1": qmap[qid].get("f1"), "em": qmap[qid].get("exact_match")}

        audit_cases.append(
            {
                "query_id": qid,
                "product": c["product"],
                "task_type": c["task_type"],
                "n_expected": len(exp),
                "is_empty_expected": len(exp) == 0,
                "evidence_note": c["evidence_note"],
                "chars": {
                    "std_ctx": len(c["std_ctx"]),
                    "struct_ctx": len(c["struct_ctx"]),
                    "compiled_ctx": len(c["compiled_ctx"]),
                    "cand_b_out": len(cand_b_out),
                    "cand_c_out": len(cand_c_out),
                    "b2_out": len(b2_out),
                },
                "expected_recall_in_context": {
                    "full_product_json": {"found": full_prod_f, "total": full_prod_n, "recall": full_prod_rec},
                    "full_product_plus_employee_json": {"found": full_plus_emp_f, "total": full_plus_emp_n, "recall": full_plus_emp_rec},
                    "std_ctx": {"found": std_f, "total": std_n, "recall": std_rec},
                    "struct_ctx": {"found": str_f, "total": str_n, "recall": str_rec},
                    "compiled_ctx_c3": {"found": cmp_f, "total": cmp_n, "recall": cmp_rec},
                    "cand_b_prep_c505": {"found": cb_f, "total": cb_n, "recall": cb_rec},
                    "cand_c_prep_c505": {"found": cc_f, "total": cc_n, "recall": cc_rec},
                    "b2_prepare_c505": {"found": b2_f, "total": b2_n, "recall": b2_rec},
                },
                "alias_presence": {
                    "in_std_ctx": alias_std,
                    "in_full_product_json": alias_prod,
                },
                "c3_neural_scores": c3_scores,
            }
        )

    # Limpiar directorio temporal si b2_solver creó algo
    tmp_cache = Path.cwd() / "tmp_audit_cache"
    if tmp_cache.exists():
        import shutil
        shutil.rmtree(tmp_cache)

    # Agregados SOLO sobre consultas con respuesta NO vacía (n=7)
    non_empty = [x for x in audit_cases if not x["is_empty_expected"]]
    agg = {}
    for stage in ["full_product_json", "full_product_plus_employee_json", "std_ctx", "struct_ctx", "compiled_ctx_c3", "cand_b_prep_c505", "cand_c_prep_c505", "b2_prepare_c505"]:
        f_sum = sum(x["expected_recall_in_context"][stage]["found"] for x in non_empty)
        t_sum = sum(x["expected_recall_in_context"][stage]["total"] for x in non_empty)
        mean_rec = sum(x["expected_recall_in_context"][stage]["recall"] for x in non_empty) / len(non_empty)
        agg[stage] = {
            "entities_found": f_sum,
            "entities_total": t_sum,
            "micro_recall": round(f_sum / t_sum, 4) if t_sum else 0.0,
            "macro_recall_non_empty_7": round(mean_rec, 4),
        }

    # También comprobar qué modelos C3 alcanzaron en esas mismas 7 no-vacías y 9 totales
    c3_summary = {}
    for arm_name in c3_by_arm_qid:
        vals_9 = [x["c3_neural_scores"].get(arm_name, {}).get("f1", 0.0) for x in audit_cases]
        vals_7 = [x["c3_neural_scores"].get(arm_name, {}).get("f1", 0.0) for x in non_empty]
        c3_summary[arm_name] = {
            "mean_f1_all_9": round(sum(vals_9) / len(vals_9), 4),
            "mean_f1_non_empty_7": round(sum(vals_7) / len(vals_7), 4),
        }

    report = {
        "api_cost_usd": 0.0,
        "dev_cases_total": len(audit_cases),
        "dev_cases_non_empty": len(non_empty),
        "dev_cases_empty_expected": [x["query_id"] for x in audit_cases if x["is_empty_expected"]],
        "data_metadata_files": metadata_files,
        "aggregate_entity_recall_non_empty_7": agg,
        "c3_historical_f1_on_same_dev_n9": c3_summary,
        "cases": audit_cases,
    }
    OUT_PATH.write_bytes((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    print("=== AUDITORÍA CAUSAL C5.06.00 ($0.00 USD) ===")
    print(f"Casos totales: {len(audit_cases)} | No vacíos: {len(non_empty)} | Vacíos esperados: {report['dev_cases_empty_expected']}")
    print("\nRecall de entidades esperadas (7 casos NO vacíos):")
    for k, v in agg.items():
        print(f"  {k:20s}: {v['entities_found']:2d}/{v['entities_total']:2d} (micro={v['micro_recall']:.4f}, macro={v['macro_recall_non_empty_7']:.4f})")
    print("\nF1 histórico de C3 sobre exactamente estas mismas consultas:")
    for k, v in c3_summary.items():
        print(f"  {k:28s}: all_9={v['mean_f1_all_9']:.4f} | non_empty_7={v['mean_f1_non_empty_7']:.4f}")
    print("\nPresencia de nombre comercial vs alias en std_ctx:")
    for x in audit_cases:
        a = x["alias_presence"]["in_std_ctx"]
        r = x["expected_recall_in_context"]
        print(
            f"  {x['query_id']} ({x['task_type'][:10]:10s}, exp={x['n_expected']:2d}): "
            f"prod_in_std={a['product_in_text']}, alias={a['alias']}({a['alias_in_text']}) | "
            f"std={r['std_ctx']['recall']:.2f}, c3={r['compiled_ctx_c3']['recall']:.2f}, "
            f"cand_b={r['cand_b_prep_c505']['recall']:.2f}, cand_c={r['cand_c_prep_c505']['recall']:.2f}, b2={r['b2_prepare_c505']['recall']:.2f}"
        )


if __name__ == "__main__":
    main()
