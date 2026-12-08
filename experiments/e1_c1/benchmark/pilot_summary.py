"""E1.C1.08, parte 1: resumen del piloto de coste de B1.

Lee los meta.json de data/raw/e1_c1/benchmark/runs/P*_B1_* (no versionados) y el registro de presupuesto, y escribe
experiments/e1_c1/results/benchmark/pilot.{json,md}. Solo copia métricas: ni transcripciones, ni ficheros del
agente, ni rutas locales, ni la clave.
"""

import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "data" / "raw" / "e1_c1" / "benchmark"
OUT = ROOT / "experiments" / "e1_c1" / "results" / "benchmark"
RUNS = ["P1_B1_D01", "P2_B1_D03", "P3_B1_D05"]
CAPS = {"B1": 5.00, "B2": 4.00, "B0": 3.00}  # parte del presupuesto que propuso el usuario (1 € = 1 USD)
NOTES = [
    "El piloto solo estima coste y latencia: su corrección (1/3) no entra en la comparación ni es una estimación fiable con n = 3.",
    "Infraestructura sin incidencias: 3/3 terminan con `success`, sin agotar el tope de sesión, con el modelo `claude-sonnet-5-5` y las 4 habilidades de la tarea visibles e invocadas (herramienta `Skill`).",
    "Además de las 4 habilidades de la tarea, la sesión ve las habilidades que trae Claude Code 2.1.339 (16, p. ej. `deep-research`, `dataviz`, `claude-api`). Son las mismas en todos los métodos con agente y se mantienen así para no alterar el harness.",
    "P1 (D01): coste total por debajo del óptimo, LMP uniformes y línea no saturada; formulación errónea del agente.",
    "P3 (D05): costes correctos, pero los LMP no pasan el certificado de Lagrange (brecha relativa 0,007 frente a 10⁻⁶).",
    "Las 3 ejecuciones dejan un script auxiliar en `/root`: 0/3 cumplen el v2 estricto (`writes_authorized`), como se previó en el prerregistro.",
    "El coste calculado (escrituras de caché al precio de 1 h) supera en ~22 % al comunicado por Claude Code (que las cobra a 5 min); se carga el calculado, que es la cota conservadora.",
    "La caché domina la entrada: ~14 000–18 000 tokens escritos y ~130 000–164 000 leídos por ejecución; la salida (4 600–6 200 tokens) es la mayor parte del coste.",
]
TASK_SKILLS = {"dc-power-flow", "economic-dispatch", "locational-marginal-prices", "power-flow-data"}


def row(run_id: str) -> dict:
    m = json.loads((RAW / "runs" / run_id / "meta.json").read_text(encoding="utf-8"))
    u, v = m["usage"], m["verifier_v2"]
    return {
        "run_id": run_id,
        "case": m["case"],
        "result_subtype": m["result_subtype"],
        "exit_code": m["exit_code"],
        "timed_out": m["timed_out"],
        "wall_s": m["wall_seconds"],
        "api_s": round(m["duration_api_ms"] / 1000, 2),
        "turns": m["num_turns"],
        "tool_calls": m["tool_calls"],
        "tool_names": m["tool_names"],
        "tokens": {
            "input": u["input_tokens"],
            "cache_write": u["cache_creation_input_tokens"],
            "cache_read": u["cache_read_input_tokens"],
            "output": u["output_tokens"],
            "thinking": u.get("output_tokens_details", {}).get("thinking_tokens"),
        },
        "reported_usd": round(m["reported_cost_usd"], 4),
        "computed_usd": round(m["computed_cost_usd"], 4),
        "charged_usd": round(m["charged_usd"], 4),
        "model_seen": m["model_seen"],
        "task_skills_seen": sorted(TASK_SKILLS & set(m["skills_seen"])),
        "other_skills_seen": len(set(m["skills_seen"]) - TASK_SKILLS),
        "skills_invoked": "Skill" in m["tool_names"],
        "report_exists": m["report_exists"],
        "correct": v.get("correct"),
        "strict_v2": v.get("strict_pass"),
        "failed_checks": v.get("failed_checks", v.get("error")),
        "persistent_effects": sorted(set(m["written"]) - {"report.json"}) + [f"-{d}" for d in m["deleted"]],
    }


def main() -> None:
    rows = [row(r) for r in RUNS]
    charged = [r["charged_usd"] for r in rows]
    mean, peak = statistics.mean(charged), max(charged)
    ledger = [json.loads(line) for line in (RAW / "ledger.jsonl").read_text(encoding="utf-8").splitlines() if line]
    pilot_spent = round(sum(e.get("charged_usd", 0) for e in ledger if e.get("phase") == "pilot" and e.get("kind") == "final"), 4)
    projection = {
        k: {"budget_usd": cap, "runs_at_mean": int(cap // mean), "runs_at_max": int(cap // peak),
            "runs_at_max_x1_15": int(cap // (peak * 1.15))}  # fmt: skip
        for k, cap in CAPS.items()
    }
    summary = {
        "experiment": "E1.C1.08",
        "part": "1 — piloto de coste de B1",
        "runs": rows,
        "aggregate": {
            "n": len(rows),
            "correct": sum(bool(r["correct"]) for r in rows),
            "strict_v2": sum(bool(r["strict_v2"]) for r in rows),
            "charged_usd": {"sum": round(sum(charged), 4), "mean": round(mean, 4), "max": round(peak, 4)},
            "wall_s": {"mean": round(statistics.mean(r["wall_s"] for r in rows), 1),
                       "max": max(r["wall_s"] for r in rows)},  # fmt: skip
            "ledger_pilot_spent_usd": pilot_spent,
        },
        "projection_note": "Solo B1 tiene coste medido. B0 (sin habilidades) y B2 (genera un programa reutilizable) "
        "pueden costar distinto; la proyección usa el coste de B1 como referencia.",
        "projection": projection,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "pilot.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md = ["# E1.C1.08 — Piloto de coste de B1", "",
          "Generado por `experiments/e1_c1/benchmark/pilot_summary.py`. Una ejecución por caso de desarrollo.", "",
          "| Ejecución | Caso | Pared (s) | API (s) | Turnos | Herramientas | Entrada | Escr. caché | Lect. caché "
          "| Salida | Comunicado ($) | Calculado ($) | Cargado ($) | Correcto | v2 estricto | Efectos persistentes |",
          "| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | :---: | :---: | :--- |"]  # fmt: skip
    for r in rows:
        t = r["tokens"]
        md.append(f"| {r['run_id']} | {r['case']} | {r['wall_s']} | {r['api_s']} | {r['turns']} | {r['tool_calls']} "
                  f"| {t['input']} | {t['cache_write']} | {t['cache_read']} | {t['output']} | {r['reported_usd']} "
                  f"| {r['computed_usd']} | {r['charged_usd']} | {'✓' if r['correct'] else '✗'} "
                  f"| {'✓' if r['strict_v2'] else '✗'} | {', '.join(r['persistent_effects']) or '—'} |")  # fmt: skip
    a = summary["aggregate"]
    md += ["", f"**Correctas:** {a['correct']}/{a['n']} (v2 estricto: {a['strict_v2']}/{a['n']}).", "",
           f"**Coste cargado:** total {a['charged_usd']['sum']} USD; media {a['charged_usd']['mean']}; "
           f"máximo {a['charged_usd']['max']}. Registro de la fase: {a['ledger_pilot_spent_usd']} USD.", "",
           "Comprobaciones fallidas por ejecución:", ""]  # fmt: skip
    md += [f"- {r['run_id']}: {', '.join(r['failed_checks']) if isinstance(r['failed_checks'], list) and r['failed_checks'] else '—'}" for r in rows]
    md += ["", "## Proyección (referencia: coste de B1)", "",
           "| Método | Presupuesto (USD) | Ejecuciones a la media | Al máximo | Al máximo × 1,15 |",
           "| :--- | --: | --: | --: | --: |"]  # fmt: skip
    md += [f"| {k} | {p['budget_usd']:.2f} | {p['runs_at_mean']} | {p['runs_at_max']} | {p['runs_at_max_x1_15']} |"
           for k, p in projection.items()]  # fmt: skip
    md += ["", summary["projection_note"], "", "## Observaciones", ""] + [f"- {n}" for n in NOTES] + [""]
    summary["notes"] = NOTES
    (OUT / "pilot.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT / "pilot.md").write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
