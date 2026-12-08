"""E1.C1.04.02 — Modelo de referencia de la EVALUACIÓN (nunca lo ve el compilador).

Reproduce el modelo operativo del contrato de la tarea, tal como lo define el verificador original: DC-OPF con
reserva, balance por nudo, límites de generación, acoplamiento `P + R <= Pmax`, requisito de reserva, `θ_slack = 0` y
límites térmicos en las líneas con `x != 0` y `rate > 0`. Se formula en MW y se resuelve con **otra herramienta**
(scipy/HiGHS en lugar de cvxpy/CLARABEL), de modo que el acuerdo de ambos costes es una comprobación cruzada.

Ofrece además una **cota de Lagrange** para validar precios sin exigir igualdad exacta:

    g(λ, π) = min_{x ∈ X}  coste(x) + Σ_i λ_i (Pd_i + exportación_i(θ) − Pg_i) + π (R_req − Σ R)

donde X conserva todas las restricciones salvo el balance y el requisito de reserva. Por dualidad débil,
g(λ, π) <= OPT para cualquier λ y π >= 0; y (λ, π) es un par de precios **óptimo** si y solo si g(λ, π) = OPT. Si hay
varias soluciones duales válidas, cualquiera pasa; unos precios con la escala o el signo equivocados, no.
Convención: λ_i = ∂OPT/∂Pd_i ($/MWh), positivo cuando más demanda cuesta más.

Solo usa numpy y scipy (imagen de evaluación). No ejecuta nada externo.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog

BINDING = 0.99  # task.md: «loading level >= 99%»


class Model:
    """El LP de un escenario: la red y, opcionalmente, unos límites térmicos modificados."""

    def __init__(self, net: dict, rates: np.ndarray | None = None) -> None:
        bus, gen, br = (np.asarray(net[k], dtype=float) for k in ("bus", "gen", "branch"))
        cost = np.asarray(net["gencost"], dtype=float)
        if np.any(cost[:, 0] != 2) or np.any(cost[:, 3] != 3):
            raise NotImplementedError("solo costes polinómicos de 3 coeficientes, como el verificador original")
        if np.any(cost[:, 4] != 0):
            raise NotImplementedError("coste cuadrático: el modelo de referencia es lineal (c2 = 0 en esta red)")
        self.base = float(net["baseMVA"])
        self.bus_ids = bus[:, 0].astype(int)
        idx = {b: i for i, b in enumerate(self.bus_ids)}
        self.nb, self.ng = len(bus), len(gen)
        self.pd = bus[:, 2]
        self.slack = int(np.flatnonzero(bus[:, 1] == 3)[0])
        self.pmin, self.pmax = gen[:, 9], gen[:, 8]
        self.c1, self.c0 = cost[:, 5], cost[:, 6]
        self.rcap = np.asarray(net["reserve_capacity"], dtype=float)
        self.rreq = float(net["reserve_requirement"])
        self.f = np.array([idx[int(b)] for b in br[:, 0]])
        self.t = np.array([idx[int(b)] for b in br[:, 1]])
        self.x = br[:, 3]
        self.rate = br[:, 5].copy() if rates is None else np.asarray(rates, dtype=float)
        self.branch_ends = br[:, :2].astype(int)
        gb = np.array([idx[int(b)] for b in gen[:, 0]])
        self.G = sp.csr_matrix((np.ones(self.ng), (gb, np.arange(self.ng))), shape=(self.nb, self.ng))
        on = self.x != 0
        self.b = np.where(on, 1.0 / np.where(on, self.x, 1.0), 0.0)
        k = np.flatnonzero(on)
        inc = sp.csr_matrix((np.r_[np.ones(len(k)), -np.ones(len(k))], (np.r_[k, k], np.r_[self.f[k], self.t[k]])),
                            shape=(len(br), self.nb))  # fmt: skip
        self.flow_op = sp.diags(self.b * self.base) @ inc  # flujo (MW) = flow_op @ θ
        self.B = inc.T @ sp.diags(self.b) @ inc  # exportación neta (p.u.) = B @ θ
        self.limited = np.flatnonzero(on & (self.rate > 0))

    # Variables: x = [Pg (ng), R (ng), θ (nb)]
    def _bounds(self) -> list[tuple]:
        th = [(None, None)] * self.nb
        th[self.slack] = (0.0, 0.0)
        return list(zip(self.pmin, self.pmax, strict=True)) + [(0.0, r) for r in self.rcap] + th

    def _ub_common(self) -> tuple[sp.csr_matrix, np.ndarray]:
        """Acoplamiento P + R <= Pmax y límites térmicos (comunes al primal y a la cota de Lagrange)."""
        ng, nb = self.ng, self.nb
        eye = sp.identity(ng, format="csr")
        coupling = sp.hstack([eye, eye, sp.csr_matrix((ng, nb))])
        fl = self.flow_op[self.limited]
        z = sp.csr_matrix((len(self.limited), 2 * ng))
        lines = sp.vstack([sp.hstack([z, fl]), sp.hstack([z, -fl])])
        return sp.vstack([coupling, lines]).tocsr(), np.r_[self.pmax, self.rate[self.limited], self.rate[self.limited]]

    def solve(self) -> dict:
        ng, nb = self.ng, self.nb
        c = np.r_[self.c1, np.zeros(ng + nb)]
        a_eq = sp.hstack([self.G, sp.csr_matrix((nb, ng)), -self.base * self.B]).tocsr()
        a_ub, b_ub = self._ub_common()
        reserve = sp.csr_matrix(np.r_[np.zeros(ng), -np.ones(ng), np.zeros(nb)])
        # Dificultades numéricas (estado 4) en un algoritmo no implican infactibilidad: se prueban los tres.
        for method in ("highs", "highs-ds", "highs-ipm"):
            res = linprog(c, A_ub=sp.vstack([a_ub, reserve]).tocsr(), b_ub=np.r_[b_ub, -self.rreq], A_eq=a_eq,
                          b_eq=self.pd, bounds=self._bounds(), method=method)  # fmt: skip
            if res.status in (0, 2):
                break
        if res.status != 0:
            return {"status": "infeasible" if res.status == 2 else f"failed:{res.status}", "message": res.message}
        theta = res.x[2 * ng :]
        flows = self.flow_op @ theta
        loading = np.zeros(len(flows))
        lim = self.rate > 0
        loading[lim] = np.abs(flows[lim]) / self.rate[lim]
        return {
            "status": "optimal",
            "cost": float(res.fun + self.c0.sum()),
            "lmp": np.asarray(res.eqlin.marginals),  # ∂OPT/∂Pd
            "mcp": float(-res.ineqlin.marginals[-1]),  # ∂OPT/∂R_req
            "flows": flows,
            "loading": loading,
            "binding": [int(k) for k in self.limited if loading[k] >= BINDING - 1e-9],
        }

    def lagrangian_bound(self, lmp: np.ndarray, mcp: float) -> float:
        """g(λ, π): cota inferior de OPT que alcanza OPT solo con precios óptimos (ver docstring del módulo)."""
        ng, nb = self.ng, self.nb
        c = np.r_[self.c1 - self.G.T @ lmp, -mcp * np.ones(ng), self.base * (self.B.T @ lmp)]
        a_ub, b_ub = self._ub_common()
        # Con precios absurdos (p. ej. ×10⁴) los coeficientes son enormes y un algoritmo puede fallar numéricamente:
        # se prueban los tres de HiGHS. Si ninguno certifica la cota, los precios NO se aprueban (-inf).
        for method in ("highs", "highs-ds", "highs-ipm"):
            res = linprog(c, A_ub=a_ub, b_ub=b_ub, bounds=self._bounds(), method=method)
            if res.status == 3:  # no acotado: los precios dan un descenso infinito
                return float("-inf")
            if res.status == 0:
                return float(res.fun + self.c0.sum() + lmp @ self.pd + mcp * self.rreq)
        return float("-inf")


    def box_bound(self, lmp_lo: np.ndarray, lmp_hi: np.ndarray, mcp_lo: float, mcp_hi: float) -> float:
        """max g(λ, π) con λ y π dentro de una caja (p. ej. el intervalo de redondeo de los precios comunicados).

        Por la dualidad min-max de los LP:
            max_{λ∈caja} min_x L(x, λ) = min_x max_{λ∈caja} L(x, λ),
        y el máximo interior se resuelve término a término: para cada residuo del balance r_i = r⁺ − r⁻,
        max λ_i r_i = λ_hi r⁺ − λ_lo r⁻. Queda el primal con el balance «elástico»: las violaciones se pagan al
        extremo de la caja. Si algún precio óptimo cae dentro de la caja, el resultado es OPT; si no, es menor.
        """
        ng, nb = self.ng, self.nb
        # x = [Pg, R, θ, r⁺ (nb), r⁻ (nb), q⁺, q⁻]
        c = np.r_[self.c1, np.zeros(ng + nb), lmp_hi, -lmp_lo, mcp_hi, -mcp_lo]
        # G Pg − base·B θ + r⁺ − r⁻ = Pd  (r = Pd + exportación − Pg)
        eye = sp.identity(nb, format="csr")
        a_bal = sp.hstack([self.G, sp.csr_matrix((nb, ng)), -self.base * self.B, eye, -eye,
                           sp.csr_matrix((nb, 2))])  # fmt: skip
        # Σ R + q⁺ − q⁻ = R_req  (q = R_req − Σ R)
        a_res = sp.csr_matrix(np.r_[np.zeros(ng), np.ones(ng), np.zeros(nb + 2 * nb), 1.0, -1.0])
        a_ub, b_ub = self._ub_common()
        a_ub = sp.hstack([a_ub, sp.csr_matrix((a_ub.shape[0], 2 * nb + 2))]).tocsr()
        bounds = self._bounds() + [(0, None)] * (2 * nb + 2)
        for method in ("highs", "highs-ds", "highs-ipm"):
            res = linprog(c, A_ub=a_ub, b_ub=b_ub, A_eq=sp.vstack([a_bal, a_res]).tocsr(),
                          b_eq=np.r_[self.pd, self.rreq], bounds=bounds, method=method)  # fmt: skip
            if res.status == 3:
                return float("-inf")
            if res.status == 0:
                return float(res.fun + self.c0.sum())
        return float("-inf")


def half_unit(values) -> float:
    """Semiancho del intervalo de redondeo de unos números comunicados: 0.5·10^(−d), con d el mayor número de
    decimales observado (entre 0 y 9). Un programa que redondea a 2 decimales obtiene 0.005; uno que no redondea,
    5e-10 (el resto lo absorbe la tolerancia)."""
    d = 0
    for v in np.ravel(np.asarray(values, dtype=float)):
        txt = repr(float(v))
        if "e" in txt or "E" in txt:
            d = 9
            break
        d = max(d, len(txt.split(".")[1].rstrip("0")) if "." in txt else 0)
    return 0.5 * 10.0 ** (-min(d, 9))


def find_branch(net: dict, a: int, b: int) -> list[int]:
    """Índices de las líneas que unen los nudos a y b (en cualquier orientación)."""
    ends = np.asarray(net["branch"], dtype=float)[:, :2].astype(int)
    return [int(k) for k in np.flatnonzero(((ends[:, 0] == a) & (ends[:, 1] == b)) |
                                           ((ends[:, 0] == b) & (ends[:, 1] == a)))]  # fmt: skip


def scenario_rates(net: dict, a: int, b: int, pct: float) -> np.ndarray:
    """Límites del contrafactual, con la misma regla que el verificador original: la primera línea que une a y b."""
    rates = np.asarray(net["branch"], dtype=float)[:, 5].copy()
    k = find_branch(net, a, b)
    if not k:
        raise ValueError(f"no hay línea entre {a} y {b}")
    rates[k[0]] *= 1 + pct / 100.0
    return rates


def reference_report(net: dict, a: int, b: int, pct: float, top_k: int = 3) -> dict:
    """Informe de referencia del lado de evaluación (para autocomprobar el verificador; nunca va al compilador)."""
    k = find_branch(net, a, b)[0]
    out, sol = {}, {}
    for name, rates in (("base_case", None), ("counterfactual", scenario_rates(net, a, b, pct))):
        m = Model(net, rates)
        s = sol[name] = m.solve()
        out[name] = {
            "total_cost_dollars_per_hour": s["cost"],
            "lmp_by_bus": [{"bus": int(i), "lmp_dollars_per_MWh": float(v)} for i, v in zip(m.bus_ids, s["lmp"], strict=True)],
            "reserve_mcp_dollars_per_MWh": s["mcp"],
            "binding_lines": [{"from": int(m.branch_ends[j, 0]), "to": int(m.branch_ends[j, 1]),
                               "flow_MW": float(s["flows"][j]), "limit_MW": float(m.rate[j])} for j in s["binding"]],
        }  # fmt: skip
    delta = sol["counterfactual"]["lmp"] - sol["base_case"]["lmp"]
    ids = np.asarray(net["bus"], dtype=float)[:, 0].astype(int)
    order = np.argsort(delta, kind="stable")[:top_k]
    out["impact_analysis"] = {
        "cost_reduction_dollars_per_hour": sol["base_case"]["cost"] - sol["counterfactual"]["cost"],
        "buses_with_largest_lmp_drop": [{"bus": int(ids[i]), "base_lmp": float(sol["base_case"]["lmp"][i]),
                                         "cf_lmp": float(sol["counterfactual"]["lmp"][i]), "delta": float(delta[i])}
                                        for i in order],  # fmt: skip
        "congestion_relieved": k not in sol["counterfactual"]["binding"],
    }
    return out
