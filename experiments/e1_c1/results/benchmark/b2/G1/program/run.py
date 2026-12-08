#!/usr/bin/env python3
"""DC-OPF with reserve co-optimisation: base vs. line-relaxed counterfactual."""
import json, re, sys
import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog

THRESH = 0.99
NSEG = 30


def fail(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def parse_request(text):
    m = re.search(r"bus\s+(\d+)\s+(?:to|and|-)\s+bus\s+(\d+)", text, re.I)
    if not m:
        m = re.search(r"between\s+bus(?:es)?\s+(\d+)\s+and\s+(\d+)", text, re.I)
    if not m:
        fail("cannot find line buses in request")
    fb, tb = int(m.group(1)), int(m.group(2))
    p = re.search(r"(?:by|of)\s+(-?\d+(?:\.\d+)?)\s*(?:%|percent)", text, re.I)
    if not p:
        p = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)", text)
    if not p:
        fail("cannot find percentage in request")
    pct = float(p.group(1))
    if re.search(r"\b(decreas|reduc|lower)\w*\s+by", text, re.I) and not re.search(r"increas", text, re.I):
        pct = -pct
    return fb, tb, pct


class Net:
    pass


def load(path):
    d = json.load(open(path))
    n = Net()
    n.base = float(d.get("baseMVA", 100.0))
    bus = np.array(d["bus"], float)
    n.busnum = bus[:, 0].astype(int)
    n.pd = bus[:, 2]
    n.idx = {int(b): i for i, b in enumerate(n.busnum)}
    n.nb = len(bus)
    n.ref = [i for i in range(n.nb) if bus[i, 1] == 3]
    gen = np.array(d["gen"], float).reshape(-1, 10)
    gc = np.array(d["gencost"], float)
    rc = np.array(d.get("reserve_capacity", [0] * len(gen)), float)
    req = float(d.get("reserve_requirement", 0.0))
    keep = [k for k in range(len(gen)) if gen[k, 7] > 0 and int(gen[k, 0]) in n.idx]
    n.gbus = np.array([n.idx[int(gen[k, 0])] for k in keep], int)
    n.pmax = gen[keep, 8]
    n.pmin = gen[keep, 9]
    n.rcap = rc[keep]
    n.req = req
    # cost coefficients
    n.c2 = np.zeros(len(keep)); n.c1 = np.zeros(len(keep)); n.c0 = np.zeros(len(keep))
    for j, k in enumerate(keep):
        row = gc[k]
        model = int(row[0]); nc = int(row[3]); co = row[4:4 + nc]
        if model != 2:
            fail("unsupported cost model")
        if nc >= 1: n.c0[j] = co[-1]
        if nc >= 2: n.c1[j] = co[-2]
        if nc >= 3: n.c2[j] = co[-3]
        if nc > 3: fail("unsupported polynomial order")
    br = np.array(d["branch"], float).reshape(-1, 13)
    ok = [k for k in range(len(br)) if br[k, 10] > 0 and int(br[k, 0]) in n.idx and int(br[k, 1]) in n.idx and br[k, 3] != 0]
    n.br_f = np.array([n.idx[int(br[k, 0])] for k in ok], int)
    n.br_t = np.array([n.idx[int(br[k, 1])] for k in ok], int)
    n.br_fn = br[ok, 0].astype(int)
    n.br_tn = br[ok, 1].astype(int)
    n.br_b = 1.0 / br[ok, 3]
    n.br_rate = br[ok, 5].copy()
    return n


def solve(n, rate):
    ng, nb, nl = len(n.pmax), n.nb, len(n.br_f)
    quad = np.any(n.c2 != 0)
    # variables: Pg(ng) Rg(ng) theta(nb) [cost epigraph t(ng)]
    nv = 2 * ng + nb + (ng if quad else 0)
    oP, oR, oT, oC = 0, ng, 2 * ng, 2 * ng + nb
    c = np.zeros(nv)
    c[:ng] = n.c1
    if quad:
        c[oC:oC + ng] = 1.0
    else:
        pass
    const = float(n.c0.sum())
    # B matrix (per unit)
    Cf = sp.csr_matrix((np.ones(nl), (np.arange(nl), n.br_f)), shape=(nl, nb))
    Ct = sp.csr_matrix((np.ones(nl), (np.arange(nl), n.br_t)), shape=(nl, nb))
    Bf = sp.diags(n.br_b) @ (Cf - Ct)
    Bbus = ((Cf - Ct).T @ Bf).tocsr()
    Gm = sp.csr_matrix((np.ones(ng), (n.gbus, np.arange(ng))), shape=(nb, ng))
    Aeq = [sp.hstack([Gm, sp.csr_matrix((nb, ng)), -n.base * Bbus] + ([sp.csr_matrix((nb, ng))] if quad else []))]
    beq = [n.pd.copy()]
    # reference angle(s)
    if n.ref:
        r = n.ref[0]
        row = sp.csr_matrix(([1.0], ([0], [oT + r])), shape=(1, nv))
        Aeq.append(row); beq.append(np.zeros(1))
    Aeq = sp.vstack(Aeq).tocsr(); beq = np.concatenate(beq)
    Aub, bub = [], []
    # reserve requirement: -sum R <= -req
    row = sp.csr_matrix((-np.ones(ng), (np.zeros(ng, int), oR + np.arange(ng))), shape=(1, nv))
    Aub.append(row); bub.append(np.array([-n.req]))
    # coupling P + R <= Pmax
    Aub.append(sp.hstack([sp.eye(ng), sp.eye(ng), sp.csr_matrix((ng, nb))] + ([sp.csr_matrix((ng, ng))] if quad else [])))
    bub.append(n.pmax.copy())
    # line limits
    lim = np.where(rate > 0)[0]
    Fl = n.base * Bf
    Fl = Fl[lim]
    Z = sp.csr_matrix((len(lim), 2 * ng))
    ex = [sp.csr_matrix((len(lim), ng))] if quad else []
    Aub.append(sp.hstack([Z, Fl] + ex)); bub.append(rate[lim])
    Aub.append(sp.hstack([Z, -Fl] + ex)); bub.append(rate[lim])
    if quad:
        # tangent cuts: t >= c2 p^2 + c1... (c1 kept linear in objective) -> t >= c2*p^2
        rows = []; rhs = []
        for j in range(ng):
            if n.c2[j] == 0:
                continue
            lo, hi = min(n.pmin[j], n.pmax[j]), n.pmax[j]
            pts = np.linspace(lo, hi, NSEG)
            for p0 in pts:
                # t >= c2*(2 p0 p - p0^2)
                rows.append((j, 2 * n.c2[j] * p0)); rhs.append(n.c2[j] * p0 * p0)
        ri = np.arange(len(rows)); gj = np.array([r[0] for r in rows])
        sl = np.array([r[1] for r in rows])
        M = sp.csr_matrix((sl, (ri, gj)), shape=(len(rows), nv))
        M = M + sp.csr_matrix((-np.ones(len(rows)), (ri, oC + gj)), shape=(len(rows), nv))
        Aub.append(M); bub.append(np.array(rhs))
    Aub = sp.vstack(Aub).tocsr(); bub = np.concatenate(bub)
    bounds = [(n.pmin[j], n.pmax[j]) for j in range(ng)]
    bounds += [(0, n.rcap[j]) for j in range(ng)]
    bounds += [(None, None)] * nb
    if quad:
        bounds += [(0, None)] * ng
    res = linprog(c, A_ub=Aub, b_ub=bub, A_eq=Aeq, b_eq=beq, bounds=bounds, method="highs")
    if res.status != 0:
        fail("market cannot be cleared (status %d: %s)" % (res.status, res.message))
    x = res.x
    P = x[:ng]
    cost = float(np.sum(n.c2 * P ** 2 + n.c1 * P + n.c0))
    lmp = np.array(res.eqlin.marginals[:nb])
    mcp = -float(res.ineqlin.marginals[0])
    theta = x[oT:oT + nb]
    flow = n.base * (Bf @ theta)
    return dict(cost=cost, lmp=lmp, mcp=max(mcp, 0.0) if abs(mcp) > 0 else 0.0, flow=flow)


def binding(n, rate, flow):
    out = []
    for k in range(len(flow)):
        if rate[k] > 0 and abs(flow[k]) / rate[k] >= THRESH - 1e-9:
            out.append({"from": int(n.br_fn[k]), "to": int(n.br_tn[k]),
                        "flow_MW": round(float(flow[k]), 2), "limit_MW": round(float(rate[k]), 2)})
    return out


def case_dict(n, rate, r):
    return {
        "total_cost_dollars_per_hour": round(r["cost"], 2),
        "lmp_by_bus": [{"bus": int(n.busnum[i]), "lmp_dollars_per_MWh": round(float(r["lmp"][i]), 4)} for i in range(n.nb)],
        "reserve_mcp_dollars_per_MWh": round(r["mcp"], 4),
        "binding_lines": binding(n, rate, r["flow"]),
    }


def main():
    try:
        text = open("request.txt").read()
    except Exception:
        fail("no request.txt")
    fb, tb, pct = parse_request(text)
    try:
        n = load("network.json")
    except Exception as e:
        fail("bad network: %r" % (e,))
    tgt = [k for k in range(len(n.br_f)) if (n.br_fn[k] == fb and n.br_tn[k] == tb) or (n.br_fn[k] == tb and n.br_tn[k] == fb)]
    if not tgt:
        fail("line %d-%d not found" % (fb, tb))
    if len(n.pmax) == 0:
        fail("no generators")
    rate0 = n.br_rate.copy()
    rate1 = rate0.copy()
    for k in tgt:
        rate1[k] = rate0[k] * (1 + pct / 100.0)
    rb = solve(n, rate0)
    rc = solve(n, rate1)
    base = case_dict(n, rate0, rb)
    cf = case_dict(n, rate1, rc)
    delta = rc["lmp"] - rb["lmp"]
    order = np.argsort(delta, kind="stable")[:3]
    drops = [{"bus": int(n.busnum[i]), "base_lmp": round(float(rb["lmp"][i]), 4),
              "cf_lmp": round(float(rc["lmp"][i]), 4), "delta": round(float(delta[i]), 4)} for i in order]
    relieved = not any(rate1[k] > 0 and abs(rc["flow"][k]) / rate1[k] >= THRESH - 1e-9 for k in tgt)
    rep = {"base_case": base, "counterfactual": cf,
           "impact_analysis": {"cost_reduction_dollars_per_hour": round(rb["cost"] - rc["cost"], 2),
                               "buses_with_largest_lmp_drop": drops,
                               "congestion_relieved": bool(relieved)}}
    json.dump(rep, open("report.json", "w"), indent=2)


if __name__ == "__main__":
    main()
