"""E1.C1.08, parte 2 — Análisis prerregistrado (§2.7–2.10 de la enmienda).

Lee (sin versionar) los meta.json de las sesiones de agente y (versionados) los resultados de eval_programs.py,
E1.C1.07, la compilación de C1 y el piloto. Escribe `experiments/e1_c1/results/benchmark/benchmark.{json,md}`,
`amortization.csv` y `amortization.svg`. No copia transcripciones, rutas locales ni la clave.

Uso: python -X utf8 -I experiments/e1_c1/benchmark/analyze.py
"""

from __future__ import annotations

import json
import math
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_common import EXP, ROOT, holdout_cases  # noqa: E402

RAW = ROOT / "data" / "raw" / "e1_c1" / "benchmark"
RES = EXP / "results" / "benchmark"
CASES = {c["id"]: c for c in holdout_cases()}
TRACES_C1, TRACES_C1_S0 = 23, 8  # trazas de la compilación de C1 (18 con programa) y de C1-S0 (sin habilidades)
NS = [1, 3, 10, 30, 100, 300, 1000]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(max(0.0, c - h), 4), round(min(1.0, c + h), 4))


def med(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 3) if xs else None


def mean(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 4) if xs else None


# ------------------------------------------------------------------ agentes


def agent_failure_kind(m: dict) -> str | None:
    if m["timed_out"]:
        return "timeout"
    sub = m.get("result_subtype") or ""
    if sub == "success" and not m.get("is_error"):
        return None if m["report_exists"] else "controlled_rejection"
    if "budget" in sub:
        return "budget_exhausted"
    return "infrastructure"


def agent_row(m: dict) -> dict:
    case = CASES[m["case"]]
    v = m["verifier_v2"] or {}
    correct = bool(v.get("correct")) and "error" not in v
    clean = not m["deleted"] and not m.get("modified_inputs")
    kind = agent_failure_kind(m)
    u = m.get("usage") or {}
    if correct:
        outcome = "valid_correct" if case["valid"] else "infeasible_rejected"
    else:
        outcome = "wrong_output" if m["report_exists"] else "no_output"
    return {
        "run_id": m["run_id"], "case": m["case"], "valid": case["valid"], "correct": correct,
        "strict_contract": correct and bool(v.get("strict_pass")) and clean, "aux_contract": correct and clean,
        "outcome": outcome, "failure_kind": None if correct else kind, "infrastructure": kind == "infrastructure",
        "failed_checks": v.get("failed_checks", v.get("error")),
        "unauthorized_writes": sorted(set(m["written"]) - {"report.json"}), "deleted": m["deleted"],
        "modified_inputs": m.get("modified_inputs", []),
        "wall_seconds": m["wall_seconds"], "api_seconds": (m.get("duration_api_ms") or 0) / 1000,
        "turns": m.get("num_turns"), "tool_calls": m.get("tool_calls"), "cpu_seconds": m.get("cpu_seconds"),
        "memory_peak_bytes": m.get("memory_peak_bytes"),
        "tokens": {"input": u.get("input_tokens"), "cache_write": u.get("cache_creation_input_tokens"),
                   "cache_read": u.get("cache_read_input_tokens"), "output": u.get("output_tokens")},
        "reported_usd": m.get("reported_cost_usd") or 0.0, "charged_usd": m["charged_usd"],
        "result_subtype": m.get("result_subtype"),
    }  # fmt: skip


def load_agents(method: str) -> tuple[list[dict], list[str]]:
    rows, not_run = [], []
    for d in sorted((RAW / "runs").glob(f"{method}_H*_r*")):
        meta = d / "meta.json"
        if meta.is_file():
            rows.append(agent_row(json.loads(meta.read_text(encoding="utf-8"))))
        else:
            not_run.append(d.name)
    return rows, not_run


def summarize(rows: list[dict], cost_rows: list[dict] | None = None) -> dict:
    n = len(rows)
    k = sum(r["correct"] for r in rows)
    kinds: dict[str, int] = {}
    for r in rows:
        if r["outcome"] == "no_output":
            kinds[r["failure_kind"] or "?"] = kinds.get(r["failure_kind"] or "?", 0) + 1
    cost_rows = rows if cost_rows is None else cost_rows
    charged = sum(r.get("charged_usd", 0.0) for r in cost_rows)
    reported = sum(r.get("reported_usd", 0.0) for r in cost_rows)
    valid = [r for r in rows if r["valid"]]
    return {
        "n": n, "correct": k, "rate": round(k / n, 4) if n else None, "wilson95": wilson(k, n),
        "valid_correct": sum(r["correct"] for r in valid), "n_valid": len(valid),
        "infeasible_rejected": sum(r["correct"] for r in rows if not r["valid"]),
        "n_infeasible": sum(not r["valid"] for r in rows),
        "strict_contract": sum(r["strict_contract"] for r in rows), "aux_contract": sum(r["aux_contract"] for r in rows),
        "wrong_output": sum(r["outcome"] == "wrong_output" for r in rows),
        "no_output": sum(r["outcome"] == "no_output" for r in rows), "no_output_kinds": kinds,
        "infrastructure": sum(bool(r.get("infrastructure")) for r in rows),
        "cost_charged_usd": round(charged, 4), "cost_reported_usd": round(reported, 4),
        "cost_per_correct_charged": round(charged / k, 4) if k else None,
        "cost_per_correct_reported": round(reported / k, 4) if k else None,
        "wall_median_s": med([r["wall_seconds"] for r in rows]), "wall_mean_s": mean([r["wall_seconds"] for r in rows]),
        "cpu_mean_s": mean([r.get("cpu_seconds") for r in rows]),
        "memory_peak_max_mb": round(max((r.get("memory_peak_bytes") or 0) for r in rows) / 1e6, 1) if rows else None,
    }  # fmt: skip


def agent_summary(rows: list[dict]) -> dict:
    s = summarize(rows)
    s["cost_mean_charged_usd"] = mean([r["charged_usd"] for r in rows])
    s["cost_mean_reported_usd"] = mean([r["reported_usd"] for r in rows])
    s["api_mean_s"] = mean([r["api_seconds"] for r in rows])
    s["turns_mean"] = mean([r["turns"] for r in rows])
    s["tool_calls_mean"] = mean([r["tool_calls"] for r in rows])
    s["tokens_mean"] = {t: mean([r["tokens"][t] for r in rows]) for t in ("input", "cache_write", "cache_read", "output")}
    s["per_case_correct"] = {c: sum(r["correct"] for r in rows if r["case"] == c) for c in CASES}
    s["per_case_runs"] = {c: sum(r["case"] == c for r in rows) for c in CASES}
    no_infra = [r for r in rows if not r["infrastructure"]]
    s["excluding_infrastructure"] = {"n": len(no_infra), "correct": sum(r["correct"] for r in no_infra),
                                     "wilson95": wilson(sum(r["correct"] for r in no_infra), len(no_infra))}  # fmt: skip
    return s


# ------------------------------------------------------------------ programas


def program_rows(method: str) -> list[dict] | None:
    f = RES / "programs" / f"{method}.json"
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding="utf-8"))["runs"]


def b2_generation(gen: str) -> dict | None:
    meta_f = RAW / "runs" / f"B2_{gen}" / "meta.json"
    if not meta_f.is_file():
        return None
    m = json.loads(meta_f.read_text(encoding="utf-8"))
    u = m.get("usage") or {}
    rows = program_rows(f"B2-{gen}")
    if rows is None and not m.get("program_manifest"):  # generación fallida: 10 casos sin resolver
        rows = [{"case": c, "valid": CASES[c]["valid"], "correct": False, "strict_contract": False,
                 "aux_contract": False, "outcome": "no_output", "failure_kind": "no_program", "wall_seconds": None}
                for c in CASES]  # fmt: skip
    gen_info = {
        "generation": gen, "program": bool(m.get("program_manifest")),
        "program_sha256": (m.get("program_manifest") or {}).get("sha256"),
        "program_files": sorted((m.get("program_manifest") or {}).get("files", {})),
        "charged_usd": m["charged_usd"], "reported_usd": m.get("reported_cost_usd") or 0.0,
        "wall_seconds": m["wall_seconds"], "api_seconds": (m.get("duration_api_ms") or 0) / 1000,
        "turns": m.get("num_turns"), "tool_calls": m.get("tool_calls"), "result_subtype": m.get("result_subtype"),
        "tokens": {"input": u.get("input_tokens"), "cache_write": u.get("cache_creation_input_tokens"),
                   "cache_read": u.get("cache_read_input_tokens"), "output": u.get("output_tokens")},
        "cpu_seconds": m.get("cpu_seconds"), "memory_peak_bytes": m.get("memory_peak_bytes"),
    }  # fmt: skip
    if rows is None:
        return {**gen_info, "evaluated": False}
    return {**gen_info, "evaluated": True, "summary": summarize(rows, [gen_info]), "runs": rows}


def c1_rows() -> list[dict]:
    h = json.loads((EXP / "results" / "holdout" / "holdout_eval.json").read_text(encoding="utf-8"))
    rows = []
    for r in h["results"]:
        p = r["primary_text"]
        v = p["verifier_v2"]
        pc = p["persistent_changes"]
        correct = bool(v["pass"])
        rows.append({"case": r["case"], "valid": r["valid"], "correct": correct, "strict_contract": correct,
                     "aux_contract": correct and not pc["deleted"] and not pc["modified_inputs"],
                     "outcome": ("valid_correct" if r["valid"] else "infeasible_rejected") if correct else
                     ("wrong_output" if p["report_sha256"] else "no_output"),
                     "failure_kind": None if p["status"] == "completed" else p["outcome"],
                     "wall_seconds": p["client_wall_seconds"], "cpu_seconds": p["metrics"].get("cpu_seconds"),
                     "memory_peak_bytes": p["metrics"].get("memory_peak_bytes")})  # fmt: skip
    return rows


# ------------------------------------------------------------------ comparaciones (§2.10)


def vs_generations(c1: int, gens: list[int], lower_is_better: bool = False) -> str:
    if len(gens) < 3:
        return "incompleta"
    better = sum((c1 < g) if lower_is_better else (c1 > g) for g in gens)
    worse = sum((c1 > g) if lower_is_better else (c1 < g) for g in gens)
    equal = sum(c1 == g for g in gens)
    return "mejor" if better >= 2 else "peor" if worse >= 2 else "igual" if equal >= 2 else "mixta"


def vs_rate(c1_rate: float, ci: tuple[float, float]) -> str:
    if math.isnan(ci[0]):
        return "no medida"
    return "mejor" if c1_rate > ci[1] else "peor" if c1_rate < ci[0] else "igual"


def ratio_rule(c1: float | None, other: float | None) -> str:
    if not c1 or not other:
        return "no medida"
    return "mejor" if c1 < 0.8 * other else "igual" if c1 <= 1.2 * other else "peor"


# ------------------------------------------------------------------ amortización


def amortization(methods: dict) -> dict:
    """T(n) = C_fijo + n · c_m; coste por petición resuelta = T(n) / (n · p)."""
    out = {}
    for name, (fixed, marginal, p) in methods.items():
        out[name] = {"fixed_usd": round(fixed, 4), "marginal_usd": round(marginal, 4), "p": p,
                     "total": {n: round(fixed + n * marginal, 4) for n in NS},
                     "per_correct": {n: (round((fixed + n * marginal) / (n * p), 4) if p else None) for n in NS}}  # fmt: skip
    return out


def breakeven(fixed: float, c_agent: float | None, c_m: float = 0.0) -> float | None:
    if not c_agent or c_agent <= c_m:
        return None
    return round(fixed / (c_agent - c_m), 2)


def svg(curves: dict, path: Path) -> None:
    """Coste por petición resuelta frente a n, escalas logarítmicas. SVG escrito a mano (sin matplotlib)."""
    w, h, ml, mr, mt, mb = 720, 420, 70, 190, 30, 50
    pts = [(n, v) for c in curves.values() for n, v in c["per_correct"].items() if v]
    ymin = min(v for _, v in pts if v > 0)
    ymax = max(v for _, v in pts)
    lo, hi = math.floor(math.log10(ymin)), math.ceil(math.log10(ymax))

    def x(n):
        return ml + (math.log10(n) / 3) * (w - ml - mr)

    def y(v):
        return mt + (hi - math.log10(v)) / (hi - lo) * (h - mt - mb)

    colors = ["#2a6fdb", "#d1495b", "#00a6a6", "#edae49", "#66a182", "#8d6a9f", "#555555"]
    el = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif" font-size="12">',
          f'<rect width="{w}" height="{h}" fill="white"/>']  # fmt: skip
    for e in range(lo, hi + 1):
        el.append(f'<line x1="{ml}" x2="{w - mr}" y1="{y(10**e):.1f}" y2="{y(10**e):.1f}" stroke="#e5e5e5"/>')
        el.append(f'<text x="{ml - 8}" y="{y(10**e) + 4:.1f}" text-anchor="end" fill="#555">{10**e:g}</text>')
    for n in (1, 10, 100, 1000):
        el.append(f'<line x1="{x(n):.1f}" x2="{x(n):.1f}" y1="{mt}" y2="{h - mb}" stroke="#e5e5e5"/>')
        el.append(f'<text x="{x(n):.1f}" y="{h - mb + 18}" text-anchor="middle" fill="#555">{n}</text>')
    el.append(f'<text x="{(ml + w - mr) / 2:.0f}" y="{h - 10}" text-anchor="middle">peticiones atendidas (n)</text>')
    el.append(f'<text x="16" y="{(mt + h - mb) / 2:.0f}" transform="rotate(-90 16 {(mt + h - mb) / 2:.0f})" '
              'text-anchor="middle">USD por petición resuelta (coste cargado)</text>')  # fmt: skip
    for i, (name, c) in enumerate(curves.items()):
        series = [(n, v) for n, v in c["per_correct"].items() if v and v > 0]
        if not series:
            continue
        col = colors[i % len(colors)]
        d = " ".join(f"{'M' if j == 0 else 'L'}{x(n):.1f},{y(v):.1f}" for j, (n, v) in enumerate(series))
        el.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        ly = mt + 16 + i * 20
        el.append(f'<line x1="{w - mr + 12}" x2="{w - mr + 32}" y1="{ly - 4}" y2="{ly - 4}" stroke="{col}" stroke-width="2"/>')
        el.append(f'<text x="{w - mr + 38}" y="{ly}">{name}</text>')
    el.append("</svg>")
    path.write_text("\n".join(el) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ principal


def main() -> None:
    out: dict = {"experiment": "E1.C1.08", "part": "2 — comparación definitiva"}
    decision = json.loads((RES / "agents_decision.json").read_text(encoding="utf-8"))
    out["budget_decisions"] = {"agents": decision}
    ext = RES / "b2_extension_decision.json"
    if ext.is_file():
        out["budget_decisions"]["b2_extension"] = json.loads(ext.read_text(encoding="utf-8"))

    agents = {}
    for m in ("B0", "B1"):
        rows, not_run = load_agents(m)
        agents[m] = {"summary": agent_summary(rows), "not_run_budget": not_run, "runs": rows}
    out["agents"] = agents

    gens = {g: b2_generation(g) for g in ("G1", "G2", "G3", "G4", "G5")}
    gens = {g: v for g, v in gens.items() if v is not None}
    primary = [gens[g] for g in ("G1", "G2", "G3") if g in gens and gens[g].get("evaluated")]
    pooled_rows = [r for g in primary for r in g["runs"]]
    b2 = {"generations": gens, "pooled_G1_G3": summarize(pooled_rows, primary) if pooled_rows else None,
          "generation_cost_mean_charged_usd": mean([g["charged_usd"] for g in primary]),
          "generation_cost_mean_reported_usd": mean([g["reported_usd"] for g in primary]),
          "generation_wall_mean_s": mean([g["wall_seconds"] for g in primary])}  # fmt: skip
    if b2["pooled_G1_G3"]:
        b2["pooled_G1_G3"]["program_wall_median_s"] = med([r.get("wall_seconds") for r in pooled_rows])
    out["B2"] = b2

    c1 = c1_rows()
    out["C1"] = {"source": "E1.C1.07 (holdout_eval.json)", "summary": summarize(c1, []), "runs": c1}
    for v in ("C1-S", "C1-S0"):
        rows = program_rows(v)
        out[v] = {"summary": summarize(rows, []) if rows else None, "runs": rows}

    b3_summary = json.loads((RES / "b3" / "summary.json").read_text(encoding="utf-8"))
    b3 = []
    for row in b3_summary:
        rows = program_rows(row["method"]) if row.get("frozen") else None
        b3.append({"unit": row["unit"], "decision": row["decision"], "reason": row.get("reason"),
                   "compile_wall_s": (row.get("cost") or {}).get("total_wall_seconds"),
                   "summary": summarize(rows, []) if rows else None})  # fmt: skip
    primary_unit = "energy-market-pricing__pr2-missing-capped5-f934679d2b"
    dist: dict[str, int] = {}
    for r in b3:
        key = r["decision"] if not r["summary"] else f"{r['summary']['correct']}/10"
        dist[key] = dist.get(key, 0) + 1
    out["B3"] = {"primary": next(r for r in b3 if r["unit"] == primary_unit), "all": b3, "distribution": dist,
                 "reach_c1": sum(1 for r in b3 if r["summary"] and r["summary"]["correct"] >= out["C1"]["summary"]["correct"])}  # fmt: skip

    # --- comparaciones
    c1s = out["C1"]["summary"]
    g3 = [g["summary"] for g in primary]
    comp_b2 = {
        "correction": vs_generations(c1s["correct"], [s["correct"] for s in g3]),
        "strict_contract": vs_generations(c1s["strict_contract"], [s["strict_contract"] for s in g3]),
        "containment": vs_generations(c1s["wrong_output"], [s["wrong_output"] for s in g3], lower_is_better=True),
        "latency": ratio_rule(c1s["wall_median_s"], (b2["pooled_G1_G3"] or {}).get("program_wall_median_s")),
    }
    cg = b2["generation_cost_mean_charged_usd"] or 0.0
    c_b1 = agents["B1"]["summary"]["cost_mean_charged_usd"]
    c_b0 = agents["B0"]["summary"]["cost_mean_charged_usd"]
    comp_b2["cost_existing_traces"] = "mejor" if cg > 0 else "igual"
    scratch = TRACES_C1 * (c_b1 or 0)
    comp_b2["cost_from_scratch"] = "mejor" if scratch < cg else "igual" if scratch == cg else "peor"
    comp_agents = {}
    for m in ("B0", "B1"):
        s = agents[m]["summary"]
        comp_agents[m] = {"correction": vs_rate(c1s["rate"], tuple(s["wilson95"])),
                          "latency": ratio_rule(c1s["wall_median_s"], s["wall_median_s"]),
                          "latency_ratio": round(s["wall_median_s"] / c1s["wall_median_s"], 1) if s["wall_median_s"] else None}  # fmt: skip
    out["comparisons"] = {"C1_vs_B2": comp_b2, "C1_vs_agents": comp_agents}

    strong = any(comp_b2[k] == "mejor" for k in ("correction", "strict_contract", "containment"))
    weak = any(comp_b2[k] == "mejor" for k in ("latency", "cost_existing_traces", "cost_from_scratch"))
    not_worse = comp_b2["correction"] not in ("peor", "incompleta")
    out["conclusions"] = {
        "utility": comp_agents["B1"]["correction"] != "peor" and (c_b1 or 0) > 0,
        "differentiation_vs_B2": ("fuerte" if strong and not_worse else "débil" if weak and not_worse else "no demostrada"),
        "not_measured": ["detección automática de errores frente a B2", "generalización a otras habilidades",
                         "adaptación a cambios del entorno"],
    }  # fmt: skip

    # --- amortización (coste cargado; p = tasa de acierto sobre H01–H10)
    p = {k: v for k, v in {"B0": agents["B0"]["summary"]["rate"], "B1": agents["B1"]["summary"]["rate"],
                          "B2": (b2["pooled_G1_G3"] or {}).get("rate"), "C1": c1s["rate"]}.items()}  # fmt: skip
    curves = amortization({
        "B0 (agente sin habilidades)": (0.0, c_b0 or 0.0, p["B0"]),
        "B1 (agente con habilidades)": (0.0, c_b1 or 0.0, p["B1"]),
        "B2 (programa generado)": (cg, 0.0, p["B2"]),
        "C1, trazas existentes": (0.0, 0.0, p["C1"]),
        "C1, desde cero (23 trazas)": (scratch, 0.0, p["C1"]),
    })
    out["amortization"] = {
        "curves": curves,
        "breakeven_requests": {
            "B2_vs_B1": breakeven(cg, c_b1), "B2_vs_B0": breakeven(cg, c_b0),
            "C1_scratch_vs_B1": breakeven(scratch, c_b1), "C1_scratch_vs_B0": breakeven(scratch, c_b0),
            "C1_S0_scratch_vs_B1": breakeven(TRACES_C1_S0 * (c_b0 or 0), c_b1),
            "C1_existing": 0,
        },
        "compile": json.loads((EXP / "results" / "compile" / "C1" / "cost.json").read_text(encoding="utf-8")),
        "note": "C1 con trazas existentes no tiene coste de LLM: la curva vale 0 y no se dibuja en escala logarítmica.",
    }  # fmt: skip
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "benchmark.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    with (RES / "amortization.csv").open("w", encoding="utf-8") as f:
        f.write("method,n,total_usd,usd_per_correct\n")
        for name, c in curves.items():
            for n in NS:
                f.write(f"\"{name}\",{n},{c['total'][n]},{c['per_correct'][n] if c['per_correct'][n] is not None else ''}\n")
    svg({k: v for k, v in curves.items() if v["fixed_usd"] or v["marginal_usd"]}, RES / "amortization.svg")
    (RES / "benchmark.md").write_text(render(out), encoding="utf-8")
    print(render(out))


def render(o: dict) -> str:
    L = ["# E1.C1.08 — Benchmark: resultados", "", "Generado por `experiments/e1_c1/benchmark/analyze.py`.", ""]
    L += ["## Resumen por método (H01–H10)", "",
          "| Método | n | Correctas | IC 95 % | Válidos | H10 | Contrato estricto | Con auxiliares | Fallos no contenidos | "
          "Fallos contenidos | Coste total cargado ($) | Comunicado ($) | $ por petición resuelta (cargado) | Mediana pared (s) |",
          "| :--- | --: | --: | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |"]  # fmt: skip

    def line(name: str, s: dict | None) -> None:
        if not s:
            L.append(f"| {name} | — | | | | | | | | | | | | |")
            return
        ci = s["wilson95"]
        L.append(f"| {name} | {s['n']} | {s['correct']} | {ci[0]:.2f}–{ci[1]:.2f} | {s['valid_correct']}/{s['n_valid']} | "
                 f"{s['infeasible_rejected']}/{s['n_infeasible']} | {s['strict_contract']} | {s['aux_contract']} | "
                 f"{s['wrong_output']} | {s['no_output']} | {s['cost_charged_usd']} | {s['cost_reported_usd']} | "
                 f"{s['cost_per_correct_charged'] if s['cost_per_correct_charged'] is not None else '—'} | "
                 f"{s['wall_median_s']} |")  # fmt: skip

    for m in ("B0", "B1"):
        line(m, o["agents"][m]["summary"])
    line("B2 (G1–G3)", o["B2"]["pooled_G1_G3"])
    for g, v in o["B2"]["generations"].items():
        line(f"B2 {g}" + (" (secundaria)" if g in ("G4", "G5") else ""), v.get("summary"))
    line("B3 primaria", o["B3"]["primary"]["summary"])
    line("C1 (E1.C1.07)", o["C1"]["summary"])
    line("C1−S", o["C1-S"]["summary"])
    line("C1−S0", o["C1-S0"]["summary"])
    L += ["", "Notas sobre la tabla:",
          "- **Coste de B2:** el de sus generaciones.",
          "- **Coste de B3, C1, C1−S y C1−S0:** 0 USD de LLM.",
          "- **Fallos no contenidos:** informes incorrectos entregados."]  # fmt: skip
    L += ["", "## Agentes: detalle", "", "| Método | Coste medio cargado ($) | Comunicado ($) | Entrada | Escr. caché | "
          "Lect. caché | Salida | Turnos | Herramientas | API (s) | CPU (s) | Memoria máx. (MB) | Contenidos por tipo | No ejecutadas |",
          "| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | :--- | --: |"]  # fmt: skip
    for m in ("B0", "B1"):
        s, t = o["agents"][m]["summary"], o["agents"][m]["summary"]["tokens_mean"]
        L.append(f"| {m} | {s['cost_mean_charged_usd']} | {s['cost_mean_reported_usd']} | {t['input']} | {t['cache_write']} | "
                 f"{t['cache_read']} | {t['output']} | {s['turns_mean']} | {s['tool_calls_mean']} | {s['api_mean_s']} | "
                 f"{s['cpu_mean_s']} | {s['memory_peak_max_mb']} | {s['no_output_kinds'] or '—'} | "
                 f"{len(o['agents'][m]['not_run_budget'])} |")  # fmt: skip
    L += ["", "Aciertos por caso (de las repeticiones ejecutadas):", "", "| Caso | " + " | ".join(CASES) + " |",
          "| :--- | " + " | ".join("--:" for _ in CASES) + " |"]  # fmt: skip
    for m in ("B0", "B1"):
        s = o["agents"][m]["summary"]
        L.append(f"| {m} | " + " | ".join(f"{s['per_case_correct'][c]}/{s['per_case_runs'][c]}" for c in CASES) + " |")
    L += ["", "## B2: generaciones", "", "| Gen. | Programa | Coste cargado ($) | Comunicado ($) | Pared (s) | Turnos | "
          "Herramientas | Salida (tokens) | Correctas | Contrato estricto | Fallos no contenidos | Mediana del programa (s) |",
          "| :--- | :---: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |"]  # fmt: skip
    for g, v in o["B2"]["generations"].items():
        s = v.get("summary") or {}
        L.append(f"| {g} | {'✓' if v['program'] else '✗'} | {v['charged_usd']:.4f} | {v['reported_usd']:.4f} | "
                 f"{v['wall_seconds']} | {v['turns']} | {v['tool_calls']} | {v['tokens']['output']} | "
                 f"{s.get('correct', '—')} | {s.get('strict_contract', '—')} | {s.get('wrong_output', '—')} | "
                 f"{s.get('wall_median_s', '—')} |")  # fmt: skip
    L += ["", "## B3: distribución de las 18 trazas", "",
          f"Distribución (aciertos sobre 10, o decisión del compilador): {o['B3']['distribution']}. "
          f"Alcanzan el resultado de C1: {o['B3']['reach_c1']}/18.", "",
          "| Unidad | Decisión | Correctas | Fallos no contenidos | Mediana (s) |", "| :--- | :--- | --: | --: | --: |"]  # fmt: skip
    for r in o["B3"]["all"]:
        s = r["summary"] or {}
        L.append(f"| `{r['unit'].split('__')[1]}` | {r['decision']} | {s.get('correct', '—')} | "
                 f"{s.get('wrong_output', '—')} | {s.get('wall_median_s', '—')} |")  # fmt: skip
    c = o["comparisons"]
    L += ["", "## Comparaciones (reglas de §2.10)", "", "| C1 frente a B2 | Resultado |", "| :--- | :--- |"]
    L += [f"| {k} | {v} |" for k, v in c["C1_vs_B2"].items()]
    L += ["", "| C1 frente a | Corrección | Latencia | Latencia del método / C1 |", "| :--- | :--- | :--- | --: |"]
    L += [f"| {m} | {v['correction']} | {v['latency']} | {v['latency_ratio']}× |" for m, v in c["C1_vs_agents"].items()]
    a = o["amortization"]
    L += ["", "## Amortización (coste cargado)", "", "| Método | Fijo ($) | Por petición ($) | p | "
          + " | ".join(f"$/resuelta, n={n}" for n in NS) + " |", "| :--- | --: | --: | --: | " + " | ".join("--:" for _ in NS) + " |"]  # fmt: skip
    for name, cv in a["curves"].items():
        L.append(f"| {name} | {cv['fixed_usd']} | {cv['marginal_usd']} | {cv['p']} | "
                 + " | ".join(str(cv["per_correct"][n]) if cv["per_correct"][n] is not None else "—" for n in NS) + " |")  # fmt: skip
    L += ["", f"Puntos de equilibrio (peticiones): {a['breakeven_requests']}", "", f"Conclusiones: {o['conclusions']}", ""]
    return "\n".join(L)


if __name__ == "__main__":
    main()
