"""C5.06.02 Paso 1 — Reconstrucción determinista y verificada de la traza `dev_q02` ($0.00 USD).

- Conserva íntegramente `b1_dev_traces.json` y `b1_traces_ledger.jsonl` sin modificarlos.
- Impone técnicamente una allowlist de archivos `dev` autorizados desde `split.json`
  (bloquea cualquier acceso a productos de `holdout`).
- Reconstruye las salidas completas de cada tool_call de `dev_q02` sobre los datos congelados,
  verifica coincidencia exacta con `output_preview` (400 chars) y `output_chars`, registra hashes
  SHA-256 y distingue explícitamente `reconstructed_from_frozen_data` de `original_recorded_preview`.
- Identifica operaciones observadas, entradas, dependencias potenciales (sin declararlas necesarias)
  y oportunidades de compilación/sustitución.
"""

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP_DIR = Path(__file__).resolve().parent
DATA_DIR = (
    ROOT
    / "data/raw/skillsbench_tasks/e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search/environment/DATA"
)
SPLIT_PATH = ROOT / "experiments/c3/evaluation/split.json"
TRACES_PATH = EXP_DIR / "b1_dev_traces.json"
OUT_PATH = EXP_DIR / "dev_q02_reconstructed_trace.json"

sys.path.insert(0, str(EXP_DIR))
import capture_b1_traces as cbt  # noqa: E402


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_dev_allowlist() -> set[str]:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    return set(split["dev_products"])


def exec_tool_allowlisted(name: str, args: dict, emp_db: dict, dev_allowlist: set[str]) -> tuple[str, list[str], dict[str, str]]:
    """Ejecuta la herramienta imponiendo técnicamente allowlist de productos `dev`."""
    source_hashes: dict[str, str] = {}
    if name == "lookup_employees":
        emp_path = DATA_DIR / "metadata/employee.json"
        source_hashes["DATA/metadata/employee.json"] = sha256_bytes(emp_path.read_bytes())
    else:
        prod = str(args.get("product", "")).replace(".json", "").strip()
        if prod not in dev_allowlist:
            raise PermissionError(f"Producto '{prod}' NO está en la allowlist dev autorizada!")
        prod_path = DATA_DIR / "products" / f"{prod}.json"
        source_hashes[f"DATA/products/{prod}.json"] = sha256_bytes(prod_path.read_bytes())
    out, obs = cbt.exec_tool(name, args, emp_db)
    return out, obs, source_hashes


def check_strict_json_answers(text: str) -> bool:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        s = "\n".join(lines).strip()
    try:
        obj = json.loads(s)
        return isinstance(obj, dict) and isinstance(obj.get("answers"), list)
    except json.JSONDecodeError:
        return False


def main() -> None:
    dev_allowlist = load_dev_allowlist()
    emp_db = json.loads((DATA_DIR / "metadata/employee.json").read_text(encoding="utf-8"))
    traces_doc = json.loads(TRACES_PATH.read_text(encoding="utf-8"))
    dev_q02 = next(t for t in traces_doc["traces"] if t["query_id"] == "dev_q02")

    # Comprobar también bloqueo técnico de un producto de holdout ($0.00)
    holdout_blocked = False
    try:
        exec_tool_allowlisted("inspect_product_index", {"product": "TrendForce"}, emp_db, dev_allowlist)
    except PermissionError:
        holdout_blocked = True
    assert holdout_blocked, "La allowlist NO bloqueó un producto de holdout!"

    reconstructed_turns = []
    all_preview_match = True
    all_length_match = True
    all_source_hashes: dict[str, str] = {}
    observed_ops = []

    for turn in dev_q02["turns"]:
        rec_calls = []
        for tc in turn["tool_calls"]:
            t_name = tc["tool"]
            t_in = tc["input"]
            full_out, obs, src_hashes = exec_tool_allowlisted(t_name, t_in, emp_db, dev_allowlist)
            all_source_hashes.update(src_hashes)

            prev_match = full_out[:400] == tc["output_preview"]
            len_match = len(full_out) == tc["output_chars"]
            all_preview_match = all_preview_match and prev_match
            all_length_match = all_length_match and len_match

            rec_calls.append(
                {
                    "tool": t_name,
                    "input": t_in,
                    "original_recorded_preview": tc["output_preview"],
                    "original_recorded_chars": tc["output_chars"],
                    "reconstructed_origin": "reconstructed_from_frozen_data",
                    "exact_preview_match": prev_match,
                    "exact_length_match": len_match,
                    "reconstructed_full_output_sha256": sha256_bytes(full_out.encode("utf-8")),
                    "source_files_sha256": src_hashes,
                    "observed_resources": obs,
                    "reconstructed_full_output": full_out,
                }
            )
            observed_ops.append(
                {
                    "turn": turn["turn"],
                    "tool": t_name,
                    "input": t_in,
                    "observed_resources": obs,
                    "dependency_status": "observed_potential_dependency_not_proven_minimal",
                }
            )
        reconstructed_turns.append(
            {
                "turn": turn["turn"],
                "stop_reason": turn["stop_reason"],
                "assistant_text": turn["assistant_text"],
                "input_tokens": turn["input_tokens"],
                "output_tokens": turn["output_tokens"],
                "cost_usd": turn["cost_usd"],
                "latency_ms": turn["latency_ms"],
                "tool_calls": rec_calls,
            }
        )

    final_turn_text = dev_q02["turns"][-1]["assistant_text"] if dev_q02["turns"] else ""
    strict_json = check_strict_json_answers(final_turn_text)

    # Mapa de oportunidades de compilación (sin declarar necesarias todas las operaciones observadas)
    substitution_opportunities = [
        {
            "stage": "product_index_and_latest_doc_selection",
            "observed_turns": [1],
            "candidate_executor": "X1Code",
            "rationale": "Cargar DATA/products/<Product>.json, filtrar documents por type y elegir el más reciente por date es 100% determinista.",
        },
        {
            "stage": "linked_meeting_and_participant_retrieval",
            "observed_turns": [1, 2],
            "candidate_executor": "X1Code",
            "rationale": "Seleccionar meeting_transcripts con document_type coincidente y recuperar sus participants + transcript es determinista.",
        },
        {
            "stage": "employee_name_disambiguation",
            "observed_turns": [3, 5],
            "candidate_executor": "X1Code",
            "rationale": "Cruzar nombres de ponentes con DATA/metadata/employee.json restringido a meeting.participants resuelve homónimos (p.ej. 4 'Bob Davis') de forma determinista.",
        },
        {
            "stage": "substantive_feedback_classification",
            "observed_turns": [2, 6],
            "candidate_executor": "X3SmallLlm",
            "rationale": "Distinguir qué participantes aportaron feedback sustantivo frente a agradecimientos breves requiere juicio semántico residual sobre la transcripción compacta.",
        },
        {
            "stage": "additional_slack_search",
            "observed_turns": [3, 4],
            "candidate_executor": "X1Code_or_conditional",
            "rationale": "Búsqueda secundaria en Slack/chats observada en B1; no demostrada como mínima necesaria en todos los casos, puede proyectarse de forma determinista o condicional.",
        },
        {
            "stage": "json_normalization_and_sorting",
            "observed_turns": [6],
            "candidate_executor": "X1Code",
            "rationale": "Validar formato eid_*, deduplicar y ordenar alfabéticamente es 100% determinista.",
        },
    ]

    out = {
        "api_cost_usd": 0.0,
        "query_id": "dev_q02",
        "product": dev_q02["product"],
        "task_type": dev_q02["task_type"],
        "question": dev_q02["question"],
        "provenance_note": "Las salidas completas de herramientas son `reconstructed_from_frozen_data` y se distinguen explícitamente de `original_recorded_preview`.",
        "dev_allowlist_enforced": True,
        "holdout_probe_blocked": holdout_blocked,
        "dev_allowlist_count": len(dev_allowlist),
        "all_previews_match_exact": all_preview_match,
        "all_lengths_match_exact": all_length_match,
        "final_response_strict_json_valid": strict_json,
        "original_trace_cost_usd": dev_q02["total_cost_usd"],
        "original_trace_verification": dev_q02["independent_verification"],
        "source_files_sha256": all_source_hashes,
        "observed_operations_potential_dependencies": observed_ops,
        "substitution_opportunities": substitution_opportunities,
        "reconstructed_turns": reconstructed_turns,
    }
    OUT_PATH.write_bytes((json.dumps(out, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    print(
        f"RECONSTRUCTION OK: preview_match={all_preview_match}, length_match={all_length_match}, "
        f"strict_json={strict_json}, holdout_blocked={holdout_blocked}, "
        f"tool_calls={len(observed_ops)}, source_files={len(all_source_hashes)}"
    )


if __name__ == "__main__":
    main()
