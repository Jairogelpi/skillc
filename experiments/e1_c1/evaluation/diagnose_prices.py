"""E1.C1.04 — Diagnóstico de los LMP de los programas reproducidos (EVALUACIÓN; el compilador nunca lo ve).

No juzga (eso lo hace `verify.py`): **describe** en qué difieren los LMP de cada informe respecto al óptimo de
referencia del contrato, para explicar los suspensos de `prices_certified` con evidencia reproducible.

Por informe y escenario:
- `max_abs_diff`: mayor diferencia absoluta con los LMP de referencia.
- `buses_differing`: nudos con |LMP − referencia| > TOL; cuántos de ellos tienen generador y carga nula.
- `sign_flipped`: nudos donde el LMP es el de referencia con el signo cambiado (|LMP + referencia| <= TOL).
- `fit`: ajuste lineal LMP ≈ a·referencia + b.
- `cost_minus_optimum`: coste comunicado menos el óptimo del contrato.

TOL = 0,01 $/MWh: algunos programas redondean a 2 decimales (error <= 0,005).

Uso (imagen de evaluación): python3 /eval/diagnose_prices.py  (con /eval, /data/network.json y /rep montados)
Salida: JSON por la salida estándar.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "/eval")
import reference as ref  # noqa: E402

TOL = 0.01
ORIGINAL = (64, 1501, 20)


def main() -> None:
    net = json.loads(Path("/data/network.json").read_text(encoding="utf-8"))
    models = {"base_case": ref.Model(net), "counterfactual": ref.Model(net, ref.scenario_rates(net, *ORIGINAL))}
    sols = {k: m.solve() for k, m in models.items()}
    m0 = models["base_case"]
    pos = {b: i for i, b in enumerate(m0.bus_ids)}
    has_gen = np.asarray(m0.G.sum(axis=1)).ravel() > 0
    out = {}
    for path in sorted(Path("/rep").glob("*/work/report.json")):
        unit = path.parts[-3]
        rep = json.loads(path.read_text(encoding="utf-8"))
        out[unit] = {}
        for case, sol in sols.items():
            lam = np.asarray(sol["lmp"])
            x = np.zeros(m0.nb)
            for e in rep[case]["lmp_by_bus"]:
                x[pos[int(e["bus"])]] = float(e["lmp_dollars_per_MWh"])
            diff = np.abs(x - lam) > TOL
            flipped = diff & (np.abs(x + lam) <= TOL)
            a, b = np.polyfit(lam, x, 1)
            out[unit][case] = {
                "max_abs_diff": round(float(np.abs(x - lam).max()), 4),
                "buses_differing": int(diff.sum()),
                "differing_with_generator": int((diff & has_gen).sum()),
                "differing_zero_load": int((diff & (m0.pd == 0)).sum()),
                "sign_flipped": int(flipped.sum()),
                "fit": {"a": round(float(a), 4), "b": round(float(b), 4)},
                "cost_minus_optimum": round(float(rep[case]["total_cost_dollars_per_hour"]) - sol["cost"], 4),
            }
    meta = {"tol": TOL, "buses": m0.nb, "generator_buses": int(has_gen.sum()),
            "zero_load_buses": int((m0.pd == 0).sum())}  # fmt: skip
    print(json.dumps({"meta": meta, "reports": out}, indent=1))


if __name__ == "__main__":
    main()
