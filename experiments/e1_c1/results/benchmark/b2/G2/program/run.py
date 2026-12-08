#!/usr/bin/env python3
import json, re, sys
import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog

BIND = 99.0

def fail(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)

def parse_request(txt):
    m = re.search(r"bus\s+(\d+)\s+to\s+bus\s+(\d+)", txt, re.I)
    if not m:
        m = re.search(r"between\s+bus(?:es)?\s+(\d+)\s+and\s+(?:bus\s+)?(\d+)", txt, re.I)
    p = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)", txt, re.I)
    if not m or not p:
        fail("cannot parse request")
    return int(m.group(1)), int(m.group(2)), float(p.group(1))

def gen_cost_pieces(gc):
    """Return (const, linear_coef or None, list of (slope, intercept) cuts or None) in $/MW terms."""
    model = int(gc[0]); n = int(gc[3])
    co = list(gc[4:])
    if model == 2:
        co = co[:n]
        co = [0.0] * (3 - len(co)) + co if len(co) < 3 else co
        if len(co) > 3:
            if any(abs(c) > 0 for c in co[:-3]):
                fail("unsupported cost polynomial degree")
            co = co[-3:]
        a, b, c = co
        return ("poly", a, b, c)
    elif model == 1:
        pts = [(co[2 * i], co[2 * i + 1]) for i in range(n)]
        return ("pwl", pts)
    fail("unknown cost model")

def solve(data, line_scale, tgt):
    base = float(data["baseMVA"])
    buses = np.array(data["bus"], float)
    nb = len(buses)
    bidx = {int(b): i for i, b in enumerate(buses[:, 0])}
    gens_all = data["gen"]
    gcs = data["gencost"]
    rcap = data["reserve_capacity"]
    R = float(data["reserve_requirement"])
    gl = [k for k, g in enumerate(gens_all) if g[7] > 0]
    ng = len(gl)
    br = [b for b in data["branch"] if b[10] > 0]
    brs = []
    for b in br:
        rate = float(b[5])
        if tgt is not None and {int(b[0]), int(b[1])} == tgt:
            rate *= line_scale
        brs.append((bidx[int(b[0])], bidx[int(b[1])], float(b[3]), rate, int(b[0]), int(b[1])))
    nl = len(brs)
    # variables: Pg(ng) MW, Rg(ng) MW, theta(nb) rad, epigraph t (for nonlinear cost gens)
    cuts = []  # (gen_local_index, slope, intercept)
    c_lin = np.zeros(ng)
    const = 0.0
    epi = []
    for j, k in enumerate(gl):
        pc = gen_cost_pieces(gcs[k])
        pmax = gens_all[k][8]; pmin = gens_all[k][9]
        if pc[0] == "poly":
            _, a, b, c = pc
            const += c
            if abs(a) < 1e-12:
                c_lin[j] = b
            else:
                epi.append(j)
                lo, hi = min(pmin, pmax), max(pmin, pmax)
                if hi - lo < 1e-9:
                    c_lin[j] = 0
                    const += a * lo * lo + b * lo
                    epi.pop()
                    continue
                for x in np.linspace(lo, hi, 41):
                    cuts.append((len(epi) - 1, j, 2 * a * x + b, c - c - a * x * x))
        else:
            pts = sorted(pc[1])
            if len(pts) == 1:
                const += pts[0][1]
                continue
            epi.append(j)
            for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
                s = (y1 - y0) / (x1 - x0)
                cuts.append((len(epi) - 1, j, s, y0 - s * x0))
    ne = len(epi)
    nv = 2 * ng + nb + ne
    iP, iR, iT, iE = 0, ng, 2 * ng, 2 * ng + nb
    cvec = np.zeros(nv)
    cvec[:ng] = c_lin
    cvec[iE:] = 1.0
    # B matrix (MW units: flow = base*b*(th_f - th_t))
    f = np.array([b[0] for b in brs]); t = np.array([b[1] for b in brs])
    x = np.array([b[2] for b in brs])
    if np.any(x == 0):
        fail("zero reactance branch")
    bb = base / x
    Bf = sp.csr_matrix((np.concatenate([bb, -bb]), (np.concatenate([np.arange(nl)] * 2), np.concatenate([f, t]))), shape=(nl, nb))
    A_inc = sp.csr_matrix((np.concatenate([np.ones(nl), -np.ones(nl)]), (np.concatenate([f, t]), np.concatenate([np.arange(nl)] * 2))), shape=(nb, nl))
    Bbus = A_inc @ Bf  # injection = Bbus theta (MW)
    gbus = np.array([bidx[int(gens_all[k][0])] for k in gl])
    Cg = sp.csr_matrix((np.ones(ng), (gbus, np.arange(ng))), shape=(nb, ng))
    Pd = buses[:, 2]
    Aeq = sp.hstack([Cg, sp.csr_matrix((nb, ng)), -Bbus, sp.csr_matrix((nb, ne))]).tocsr()
    beq = Pd.copy()
    # slack ref
    slack = np.where(buses[:, 1] == 3)[0]
    sl = int(slack[0]) if len(slack) else 0
    rows = [sp.csr_matrix(([1.0], ([0], [iT + sl])), shape=(1, nv))]
    Aeq = sp.vstack([Aeq, rows[0]]).tocsr()
    beq = np.append(beq, 0.0)
    # inequalities
    Aub = []; bub = []
    # Pg + Rg <= Pmax
    Aub.append(sp.hstack([sp.identity(ng), sp.identity(ng), sp.csr_matrix((ng, nb + ne))]))
    bub.append(np.array([gens_all[k][8] for k in gl]))
    # reserve requirement
    rr = np.zeros(nv); rr[iR:iR + ng] = -1
    Aub.append(sp.csr_matrix(rr)); bub.append(np.array([-R]))
    # line limits
    lim_idx = [i for i, b in enumerate(brs) if b[3] > 0]
    if lim_idx:
        Bl = Bf[lim_idx]
        Z1 = sp.csr_matrix((len(lim_idx), 2 * ng)); Z2 = sp.csr_matrix((len(lim_idx), ne))
        rates = np.array([brs[i][3] for i in lim_idx])
        Aub.append(sp.hstack([Z1, Bl, Z2])); bub.append(rates)
        Aub.append(sp.hstack([Z1, -Bl, Z2])); bub.append(rates)
    # cost cuts: slope*Pg + intercept <= t
    if cuts:
        r = []; c = []; v = []; bc = []
        for n, (e, j, s, ic) in enumerate(cuts):
            r += [n, n]; c += [j, iE + e]; v += [s, -1.0]; bc.append(-ic)
        Aub.append(sp.csr_matrix((v, (r, c)), shape=(len(cuts), nv))); bub.append(np.array(bc))
    Aub = sp.vstack(Aub).tocsr(); bub = np.concatenate(bub)
    bounds = []
    for j, k in enumerate(gl):
        pmin = max(gens_all[k][9], 0.0) if False else gens_all[k][9]
        bounds.append((pmin, gens_all[k][8]))
    for j, k in enumerate(gl):
        bounds.append((0.0, min(float(rcap[k]), max(gens_all[k][8], 0.0))))
    bounds += [(None, None)] * nb
    bounds += [(None, None)] * ne
    res = linprog(cvec, A_ub=Aub, b_ub=bub, A_eq=Aeq, b_eq=beq, bounds=bounds, method="highs")
    if res.status != 0:
        fail("market cannot be cleared: " + str(res.message))
    xs = res.x
    lmp = res.eqlin.marginals[:nb]
    reserve_row = ng
    mcp = -res.ineqlin.marginals[ng]
    theta = xs[iT:iT + nb]
    flows = Bf @ theta
    binding = []
    for i, b in enumerate(brs):
        if b[3] > 0 and abs(flows[i]) / b[3] * 100 >= BIND:
            binding.append({"from": b[4], "to": b[5], "flow_MW": round(float(flows[i]), 2), "limit_MW": round(float(b[3]), 2)})
    tgt_binding = False
    if tgt is not None:
        for i, b in enumerate(brs):
            if {b[4], b[5]} == tgt and b[3] > 0 and abs(flows[i]) / b[3] * 100 >= BIND:
                tgt_binding = True
    cost = float(res.fun) + const
    return {
        "cost": cost,
        "lmp": {int(buses[i, 0]): float(lmp[i]) for i in range(nb)},
        "mcp": float(mcp),
        "binding": binding,
        "tgt_binding": tgt_binding,
    }

def case_json(r):
    return {
        "total_cost_dollars_per_hour": round(r["cost"], 2),
        "lmp_by_bus": [{"bus": b, "lmp_dollars_per_MWh": round(v + 0.0, 2)} for b, v in r["lmp"].items()],
        "reserve_mcp_dollars_per_MWh": round(r["mcp"] + 0.0, 2),
        "binding_lines": r["binding"],
    }

def main():
    txt = open("request.txt").read()
    fb, tb, pct = parse_request(txt)
    data = json.load(open("network.json"))
    tgt = {fb, tb}
    if not any(b[10] > 0 and {int(b[0]), int(b[1])} == tgt for b in data["branch"]):
        fail("line not found")
    base = solve(data, 1.0, tgt)
    cf = solve(data, 1.0 + pct / 100.0, tgt)
    drops = sorted(((cf["lmp"][b] - base["lmp"][b], b) for b in base["lmp"]), key=lambda z: z[0])[:3]
    out = {
        "base_case": case_json(base),
        "counterfactual": case_json(cf),
        "impact_analysis": {
            "cost_reduction_dollars_per_hour": round(base["cost"] - cf["cost"], 2),
            "buses_with_largest_lmp_drop": [
                {"bus": b, "base_lmp": round(base["lmp"][b], 2), "cf_lmp": round(cf["lmp"][b], 2), "delta": round(d, 2)}
                for d, b in drops],
            "congestion_relieved": not cf["tgt_binding"],
        },
    }
    with open("report.json", "w") as fh:
        json.dump(out, fh, indent=2)

if __name__ == "__main__":
    main()
