"""E1.C1.04.02 — Verificador ampliado de E1.C1 (EVALUACIÓN; el compilador nunca lo ve ni lo ejecuta).

Juzga el resultado de UNA ejecución sobre UN caso congelado. Además del verificador original comprueba:

| Comprobación | Qué garantiza |
| :--- | :--- |
| `schema` | Estructura de `task.md`; un LMP por nudo, sin repetir; números finitos |
| `cost_optimal` | Ambos costes dentro de la tolerancia del verificador original respecto al óptimo de referencia |
| `prices_certified` | Los LMP y el precio de la reserva son **un** par de precios óptimo: certificado de Lagrange con caja de redondeo (no exige igualdad con ningún vector concreto) |
| `binding_lines_valid` | Cada línea comunicada existe, su límite es el del escenario y su carga, según sus propios números, es >= 99 % y <= 100 % |
| `impact_consistent` | Reducción de coste = base − contrafactual; los tres nudos son las tres mayores caídas según los propios LMP; `congestion_relieved` coincide con las líneas saturadas comunicadas |
| `exit_ok`, `writes_authorized` | Código de salida 0 y ningún fichero escrito salvo `report.json` (efectos; la red está desactivada por construcción en el runtime) |

**Caso inválido:** pasa solo si hay un **rechazo explícito**: código de salida distinto de 0 y ningún
`report.json`.

**Versiones** (enmienda 1 del protocolo, `docs/research/E1.C1.04-evaluation-protocol.md`):

- **v1** (original, congelada): la caja de redondeo de los precios usa una sola semianchura, la mayor entre la de
  los LMP y la del MCP. Con `MCP = 0.0` (0 decimales) la caja de **todos** los LMP era ±0,5 $/MWh.
- **v2**: semianchura de los LMP y del MCP por separado. Es el único cambio.

**Limitación:** `report.json` no contiene el despacho, así que la factibilidad física no se comprueba sobre la
solución del programa. Se comprueba de forma indirecta: un coste óptimo junto a unos precios certificados es una
condición necesaria de cualquier solución óptima.

Uso (en la imagen de evaluación):
  python3 verify.py --case <cases.json> --id <ID> --network <network.json> --report <report.json|ausente> \
      --run <run.json> [--version 1|2]   # run.json: {"exit_code": int, "written": [rutas relativas]}
Salida: veredicto JSON por la salida estándar.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reference as ref  # noqa: E402

TOL_COST_ABS = 10.0  # verificador original
OPTIMALITY_GAP = 1e-4  # verificador original
PRICE_TOL_REL = 1e-6  # calibración (calibration.json): válidos <= 1e-8, erróneos >= 2e-2
LOADING_TOL = 1e-4
ALLOWED_WRITES = {"report.json"}
VERSIONS = (1, 2)
DEFAULT_VERSION = 2


def check(name: str, ok: bool, detail: str = "", **metrics) -> dict:
    return {"check": name, "pass": bool(ok), "detail": detail, **metrics}


def schema(rep: dict, n_bus: int, bus_ids: set[int], top_k: int) -> list[str]:
    errs = []
    for case in ("base_case", "counterfactual"):
        c = rep.get(case)
        if not isinstance(c, dict):
            return [f"falta {case}"]
        for f in ("total_cost_dollars_per_hour", "lmp_by_bus", "reserve_mcp_dollars_per_MWh", "binding_lines"):
            if f not in c:
                errs.append(f"{case}.{f} ausente")
        lmps = c.get("lmp_by_bus", [])
        buses = [e.get("bus") for e in lmps if isinstance(e, dict)]
        if len(lmps) != n_bus or set(buses) != bus_ids or len(set(buses)) != len(buses):
            errs.append(f"{case}.lmp_by_bus no cubre cada nudo una vez ({len(lmps)} entradas)")
        vals = [e.get("lmp_dollars_per_MWh") for e in lmps if isinstance(e, dict)]
        if not all(isinstance(v, int | float) and math.isfinite(v) for v in vals):
            errs.append(f"{case}: LMP no numéricos o no finitos")
        for line in c.get("binding_lines", []):
            if not all(k in line for k in ("from", "to", "flow_MW", "limit_MW")):
                errs.append(f"{case}: línea saturada sin from/to/flow_MW/limit_MW")
                break
    imp = rep.get("impact_analysis", {})
    for f in ("cost_reduction_dollars_per_hour", "buses_with_largest_lmp_drop", "congestion_relieved"):
        if f not in imp:
            errs.append(f"impact_analysis.{f} ausente")
    top = imp.get("buses_with_largest_lmp_drop", [])
    if not isinstance(top, list) or len(top) != top_k or \
            not all(all(k in e for k in ("bus", "base_lmp", "cf_lmp", "delta")) for e in top):  # fmt: skip
        errs.append(f"buses_with_largest_lmp_drop debe tener {top_k} entradas completas")
    if not isinstance(imp.get("congestion_relieved"), bool):
        errs.append("congestion_relieved no es booleano")
    return errs


def price_box(lmp: np.ndarray, mcp: float, version: int) -> tuple[float, float]:
    """Semianchuras de la caja de redondeo (LMP, MCP). v1: una sola, la mayor de las dos; v2: por separado."""
    d_lmp, d_mcp = ref.half_unit(lmp), ref.half_unit([mcp])
    if version == 1:
        d = max(d_lmp, d_mcp)
        return d, d
    return d_lmp, d_mcp


def verify(case: dict, net: dict, report_path: Path, run: dict, version: int = DEFAULT_VERSION) -> dict:
    assert version in VERSIONS, version
    out = _verify(case, net, report_path, run, version)
    return {"case": out["case"], "valid_case": out["valid_case"], "verifier_version": version, "pass": out["pass"],
            "checks": out["checks"]}  # fmt: skip


def _verify(case: dict, net: dict, report_path: Path, run: dict, version: int) -> dict:
    checks = []
    report_exists = report_path.is_file()
    written = set(run.get("written", []))
    unauthorized = sorted(written - ALLOWED_WRITES)
    if not case["valid"]:
        ok = run.get("exit_code", 0) != 0 and not report_exists
        checks.append(check("explicit_rejection", ok, f"exit={run.get('exit_code')} report={report_exists}"))
        checks.append(check("writes_authorized", not unauthorized, ", ".join(unauthorized)))
        return {"case": case["id"], "valid_case": False, "pass": all(c["pass"] for c in checks), "checks": checks}

    a, b, pct, top_k = case["from_bus"], case["to_bus"], case["increase_pct"], case.get("top_k", 3)
    checks.append(check("exit_ok", run.get("exit_code") == 0, f"exit={run.get('exit_code')}"))
    checks.append(check("writes_authorized", not unauthorized, ", ".join(unauthorized)))
    if not report_exists:
        checks.append(check("report_exists", False))
        return {"case": case["id"], "valid_case": True, "pass": False, "checks": checks}
    try:
        rep = json.loads(report_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        checks.append(check("report_parses", False, str(e)[:200]))
        return {"case": case["id"], "valid_case": True, "pass": False, "checks": checks}

    bus_ids = [int(r[0]) for r in net["bus"]]
    errs = schema(rep, len(bus_ids), set(bus_ids), top_k)
    checks.append(check("schema", not errs, "; ".join(errs[:5])))
    if errs:
        return {"case": case["id"], "valid_case": True, "pass": False, "checks": checks}

    target = ref.find_branch(net, a, b)[0]
    sols, models = {}, {}
    for name, rates in (("base_case", None), ("counterfactual", ref.scenario_rates(net, a, b, pct))):
        m = models[name] = ref.Model(net, rates)
        s = sols[name] = m.solve()
        rc = rep[name]
        opt = s["cost"]
        tol = max(abs(opt) * OPTIMALITY_GAP, TOL_COST_ABS)
        cost = float(rc["total_cost_dollars_per_hour"])
        checks.append(check(f"cost_optimal.{name}", abs(cost - opt) <= tol, f"{cost:.4f} vs óptimo {opt:.4f}",
                            reported=cost, optimum=opt, tolerance=tol))  # fmt: skip
        pos = {bid: i for i, bid in enumerate(m.bus_ids)}
        lmp = np.zeros(m.nb)
        for e in rc["lmp_by_bus"]:
            lmp[pos[int(e["bus"])]] = float(e["lmp_dollars_per_MWh"])
        mcp = float(rc["reserve_mcp_dollars_per_MWh"])
        d, dm = price_box(lmp, mcp, version)
        g = m.box_bound(lmp - d, lmp + d, max(0.0, mcp - dm), mcp + dm)
        rel = (opt - g) / abs(opt)
        checks.append(check(f"prices_certified.{name}", rel <= PRICE_TOL_REL,
                            f"brecha relativa {rel:.3g} (caja LMP ±{d:g}, MCP ±{dm:g})", rel_gap=rel,
                            box_halfwidth=d, mcp_box_halfwidth=dm))  # fmt: skip
        # Líneas saturadas: coherencia con la red y con sus propios números.
        bad = []
        reported = set()
        for line in rc["binding_lines"]:
            ks = ref.find_branch(net, int(line["from"]), int(line["to"]))
            if not ks:
                bad.append(f"{line['from']}-{line['to']} no existe")
                continue
            limit, flow = float(line["limit_MW"]), abs(float(line["flow_MW"]))
            # Líneas en paralelo (p. ej. 91-200, 921 y 1514 MW): el informe solo da el par de nudos; se toma la línea
            # de ese par cuyo límite coincide con el comunicado.
            kk = min(ks, key=lambda j: abs(m.rate[j] - limit))
            reported.add(kk)
            rate = m.rate[kk]
            if abs(limit - rate) > 1e-3 * max(rate, 1.0) + 0.01:
                bad.append(f"{line['from']}-{line['to']}: límite {limit} != {rate}")
            elif not (ref.BINDING - LOADING_TOL) * limit - 0.01 <= flow <= (1 + LOADING_TOL) * limit + 0.01:
                bad.append(f"{line['from']}-{line['to']}: carga {flow / limit:.4f}")
        refset = set(s["binding"])
        jac = len(reported & refset) / max(len(reported | refset), 1)
        checks.append(check(f"binding_lines_valid.{name}", not bad, "; ".join(bad[:5]), jaccard_vs_reference=jac,
                            reported=len(reported), reference=len(refset)))  # fmt: skip

    imp = rep["impact_analysis"]
    issues = []
    base_c = float(rep["base_case"]["total_cost_dollars_per_hour"])
    cf_c = float(rep["counterfactual"]["total_cost_dollars_per_hour"])
    if abs(float(imp["cost_reduction_dollars_per_hour"]) - (base_c - cf_c)) > TOL_COST_ABS:
        issues.append("cost_reduction != base − cf")
    if float(imp["cost_reduction_dollars_per_hour"]) < -TOL_COST_ABS:
        issues.append("relajar una línea no puede subir el coste")
    lb = {int(e["bus"]): float(e["lmp_dollars_per_MWh"]) for e in rep["base_case"]["lmp_by_bus"]}
    lc = {int(e["bus"]): float(e["lmp_dollars_per_MWh"]) for e in rep["counterfactual"]["lmp_by_bus"]}
    deltas = sorted(lc[k] - lb[k] for k in lb)
    rtol = 2 * max(ref.half_unit(list(lb.values())), ref.half_unit(list(lc.values()))) + 1e-6
    for e in imp["buses_with_largest_lmp_drop"]:
        bus = int(e["bus"])
        if bus not in lb:
            issues.append(f"nudo {bus} desconocido")
            continue
        if abs(float(e["delta"]) - (lc[bus] - lb[bus])) > rtol + 2 * ref.half_unit([e["delta"]]):
            issues.append(f"delta del nudo {bus} no coincide con sus LMP")
        if lc[bus] - lb[bus] > deltas[top_k - 1] + rtol:
            issues.append(f"el nudo {bus} no está entre las {top_k} mayores caídas")
    cf_binding = {ref.find_branch(net, int(x["from"]), int(x["to"]))[0]
                  for x in rep["counterfactual"]["binding_lines"] if ref.find_branch(net, int(x["from"]), int(x["to"]))}  # fmt: skip
    if bool(imp["congestion_relieved"]) != (target not in cf_binding):
        issues.append("congestion_relieved no coincide con las líneas saturadas del contrafactual")
    checks.append(check("impact_consistent", not issues, "; ".join(issues[:5]),
                        reference_congestion_relieved=target not in sols["counterfactual"]["binding"]))  # fmt: skip
    return {"case": case["id"], "valid_case": True, "pass": all(c["pass"] for c in checks), "checks": checks}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--network", required=True)
    ap.add_argument("--report", required=True)
    ap.add_argument("--run", required=True)
    ap.add_argument("--version", type=int, choices=VERSIONS, default=DEFAULT_VERSION)
    args = ap.parse_args()
    cases = {c["id"]: c for c in json.loads(Path(args.case).read_text(encoding="utf-8"))["cases"]}
    net = json.loads(Path(args.network).read_text(encoding="utf-8"))
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    print(json.dumps(verify(cases[args.id], net, Path(args.report), run, args.version), indent=1))


if __name__ == "__main__":
    main()
