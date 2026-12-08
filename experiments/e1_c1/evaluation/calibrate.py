"""E1.C1.04.02 — Calibración del verificador ampliado ANTES de ejecutar ningún programa de las trazas.

1. Comprobación cruzada: el coste óptimo del modelo de referencia (scipy/HiGHS, MW) frente al del verificador
   original (cvxpy/CLARABEL, p.u.), en el escenario original.
2. Sensibilidad de la cota de Lagrange: brecha OPT − g(λ, π) con los precios exactos, redondeados (2, 4 y 6
   decimales, como hacen los programas) y erróneos (escala del SKILL.md ×baseMVA², signo cambiado, precios
   uniformes). Con esto se fija la tolerancia de la coherencia primal-dual.

Se ejecuta en la imagen de evaluación, con la red y el verificador original montados en solo lectura:
  docker run --rm --network none -v <eval>:/eval:ro -v <task>/environment/network.json:/data/network.json:ro \
      -v <task>/verifier:/verifier:ro skillc-e1c1-eval:1 python3 /eval/calibrate.py
Salida: JSON por la salida estándar (se guarda en results/calibration.json).
"""

from __future__ import annotations

import json
import sys

import numpy as np

sys.path.insert(0, "/eval")
sys.path.insert(0, "/verifier")
import reference as ref  # noqa: E402


def official_costs(net: dict) -> dict:
    import test_outputs  # verificador original (solo evaluación)

    fixture = test_outputs.optimal_costs
    fn = getattr(fixture, "__pytest_wrapped__", None)
    return (fn.obj if fn else fixture.__wrapped__)(net)


def ipm_duals(m: ref.Model) -> tuple:
    """Duales del método de punto interior de HiGHS: otra solución dual válida (si hay degeneración)."""
    from scipy.optimize import linprog
    import scipy.sparse as sp

    ng, nb = m.ng, m.nb
    a_ub, b_ub = m._ub_common()
    reserve = sp.csr_matrix(np.r_[np.zeros(ng), -np.ones(ng), np.zeros(nb)])
    a_eq = sp.hstack([m.G, sp.csr_matrix((nb, ng)), -m.base * m.B]).tocsr()
    r = linprog(np.r_[m.c1, np.zeros(ng + nb)], A_ub=sp.vstack([a_ub, reserve]).tocsr(), b_ub=np.r_[b_ub, -m.rreq],
                A_eq=a_eq, b_eq=m.pd, bounds=m._bounds(), method="highs-ipm")  # fmt: skip
    return np.asarray(r.eqlin.marginals), float(-r.ineqlin.marginals[-1])


def clarabel_duals(net: dict, rates) -> dict:
    """Duales de cvxpy/CLARABEL con la formulación del SKILL.md (balance en p.u.), en las dos convenciones de signo
    observadas en los programas: +dual/baseMVA y −dual/baseMVA."""
    import cvxpy as cp
    import scipy.sparse as sp

    m = ref.Model(net, rates)
    pg, rg, th = cp.Variable(m.ng), cp.Variable(m.ng), cp.Variable(m.nb)
    bal = m.G @ pg - m.pd / m.base == m.B @ th
    fl = m.flow_op[m.limited] @ th
    cons = [bal, pg >= m.pmin / m.base, pg <= m.pmax / m.base, rg >= 0, rg <= m.rcap,
            pg * m.base + rg <= m.pmax, cp.sum(rg) >= m.rreq, th[m.slack] == 0,
            fl <= m.rate[m.limited], fl >= -m.rate[m.limited]]  # fmt: skip
    cp.Problem(cp.Minimize(m.c1 @ (pg * m.base)), cons).solve(solver=cp.CLARABEL)
    d = np.asarray(bal.dual_value).ravel()
    return {"plus_dual_div_base": d / m.base, "minus_dual_div_base": -d / m.base}


def main() -> None:
    net = json.load(open("/data/network.json", encoding="utf-8"))
    out: dict = {}
    for name, rates in (("base", None), ("counterfactual", ref.scenario_rates(net, 64, 1501, 20))):
        m = ref.Model(net, rates)
        s = m.solve()
        opt = s["cost"]
        gaps = {}
        variants = {
            "exact": (s["lmp"], s["mcp"]),
            "round6": (np.round(s["lmp"], 6), round(s["mcp"], 6)),
            "round4": (np.round(s["lmp"], 4), round(s["mcp"], 4)),
            "round2": (np.round(s["lmp"], 2), round(s["mcp"], 2)),
            "skill_scale_x1e4": (s["lmp"] * m.base**2, s["mcp"] * m.base**2),
            "sign_flipped": (-s["lmp"], s["mcp"]),
            "uniform_mean": (np.full(m.nb, s["lmp"].mean()), s["mcp"]),
            "mcp_zero": (s["lmp"], 0.0),
            "uniform_mean_round2": (np.round(np.full(m.nb, s["lmp"].mean()), 2), s["mcp"]),
            "skill_scale_round2": (np.round(s["lmp"] * m.base**2, 2), s["mcp"]),
            "sign_flipped_round2": (np.round(-s["lmp"], 2), s["mcp"]),
            "ipm_duals": ipm_duals(m),
        }
        for conv, lmp in clarabel_duals(net, rates).items():
            variants[f"clarabel_{conv}"] = (lmp, s["mcp"])
            variants[f"clarabel_{conv}_round2"] = (np.round(lmp, 2), s["mcp"])
        for v, (lmp, mcp) in variants.items():
            lmp = np.asarray(lmp, dtype=float)
            g = m.lagrangian_bound(lmp, float(mcp))
            d = ref.half_unit(lmp)  # semiancho de la caja inferido de los decimales comunicados
            box = m.box_bound(lmp - d, lmp + d, max(0.0, mcp - d), mcp + d)
            gaps[v] = {"gap": opt - g, "rel_gap": (opt - g) / abs(opt), "box_halfwidth": d,
                       "box_gap": opt - box, "box_rel_gap": (opt - box) / abs(opt)}  # fmt: skip
        out[name] = {"opt_reference": opt, "mcp": s["mcp"], "lmp_min": float(s["lmp"].min()),
                     "lmp_max": float(s["lmp"].max()), "binding": len(s["binding"]), "gaps": gaps}  # fmt: skip
    off = official_costs(net)
    for name in ("base", "counterfactual"):
        out[name]["opt_official"] = off[name]
        out[name]["abs_diff"] = abs(off[name] - out[name]["opt_reference"])
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
