#!/usr/bin/env python3
import json, re, sys
import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.optimize import linprog

THR = 0.99


def fail(msg):
    sys.stderr.write(msg + "\n")
    sys.exit(1)


def parse_request(txt):
    m = re.search(r"bus\s+(\d+)\s+to\s+bus\s+(\d+)", txt, re.I)
    p = re.search(r"(?:increased|raised|relaxed|expanded)\s+by\s+([-+]?\d+(?:\.\d+)?)\s*%", txt, re.I)
    if not p:
        p = re.search(r"([-+]?\d+(?:\.\d+)?)\s*%", txt)
    if not m or not p:
        fail("cannot parse request")
    return int(m.group(1)), int(m.group(2)), float(p.group(1))


def solve_case(net, rate_over):
    base = float(net.get("baseMVA", 100.0))
    bus = np.array(net["bus"], float)
    gen = np.array(net["gen"], float)
    br = np.array(net["branch"], float)
    gc = np.array(net["gencost"], float)
    rescap = np.array(net["reserve_capacity"], float)
    Rreq = float(net["reserve_requirement"])
    nb = len(bus)
    idx = {int(b): i for i, b in enumerate(bus[:, 0])}

    gmask = gen[:, 7] > 0
    gi = np.where(gmask)[0]
    ng = len(gi)
    gbus = np.array([idx[int(gen[k, 0])] for k in gi])
    bmask = br[:, 10] > 0
    bi = np.where(bmask)[0]
    nl = len(bi)
    f = np.array([idx[int(br[k, 0])] for k in bi])
    t = np.array([idx[int(br[k, 1])] for k in bi])
    x = br[bi, 3]
    bsus = np.where(x != 0, 1.0 / np.where(x == 0, 1, x), 0.0)
    rate = br[bi, 5].copy()
    for k, r in rate_over.items():  # k: original branch index
        pos = np.where(bi == k)[0]
        if len(pos):
            rate[pos[0]] = r

    # susceptance matrix (per-unit)
    Cf = sp.csr_matrix((np.ones(nl), (np.arange(nl), f)), shape=(nl, nb))
    Ct = sp.csr_matrix((np.ones(nl), (np.arange(nl), t)), shape=(nl, nb))
    Dm = (Cf - Ct)
    Bf = sp.diags(bsus) @ Dm            # flow (pu) = Bf theta
    Bbus = (Dm.T @ Bf).tocsr()

    # variables: Pg(ng) MW, Rg(ng) MW, theta(nb) rad, [epigraph z for pw-linear gens]
    pw = [j for j, k in enumerate(gi) if int(gc[k, 0]) == 1]
    nz = len(pw)
    nv = 2 * ng + nb + nz
    cvec = np.zeros(nv)
    quad = np.zeros(ng)
    const = 0.0
    ub_rows, ub_rhs = [], []
    extra_A = []
    for j, k in enumerate(gi):
        model = int(gc[k, 0]); n = int(gc[k, 3])
        co = gc[k, 4:4 + n]
        if model == 2:
            co = list(co)
            if n >= 3:
                quad[j] = co[-3]  # per MW^2
            if n >= 2:
                cvec[j] = co[-2]
            if n >= 1:
                const += co[-1]
            if n > 3:
                fail("unsupported polynomial cost")
        elif model != 1:
            fail("unsupported cost model")
    zrows = []
    for q, j in enumerate(pw):
        k = gi[j]
        n = int(gc[k, 3])
        pts = gc[k, 4:4 + 2 * n].reshape(n, 2)
        cvec[2 * ng + nb + q] = 1.0
        for a in range(n - 1):
            p0, c0 = pts[a]; p1, c1 = pts[a + 1]
            s = (c1 - c0) / (p1 - p0) if p1 != p0 else 0.0
            # z >= c0 + s (P - p0)  ->  s P - z <= s p0 - c0
            row = sp.csr_matrix(([s, -1.0], ([0, 0], [j, 2 * ng + nb + q])), shape=(1, nv))
            zrows.append(row); ub_rhs.append(s * p0 - c0)

    # equality: sum Pg - base*Bbus theta = Pd
    Mg = sp.csr_matrix((np.ones(ng), (gbus, np.arange(ng))), shape=(nb, ng))
    Aeq = sp.hstack([Mg, sp.csr_matrix((nb, ng)), -base * Bbus, sp.csr_matrix((nb, nz))]).tocsr()
    beq = bus[:, 2].copy()
    # reference angle per connected component
    ncomp, lab = connected_components((Bbus != 0).astype(int) + sp.eye(nb), directed=False)
    lo = np.concatenate([gen[gi, 9], np.zeros(ng), np.full(nb, -np.inf), np.full(nz, -np.inf)])
    hi = np.concatenate([gen[gi, 8], np.minimum(rescap[gi], gen[gi, 8]), np.full(nb, np.inf), np.full(nz, np.inf)])
    hi[:ng] = gen[gi, 8]
    hi[ng:2 * ng] = rescap[gi]
    seen = set()
    types = bus[:, 1]
    order = list(np.where(types == 3)[0]) + list(range(nb))
    for i in order:
        c = lab[i]
        if c not in seen:
            seen.add(c)
            lo[2 * ng + i] = 0; hi[2 * ng + i] = 0
    # inequalities
    blocks = []
    rhs = []
    # Pg + Rg <= Pmax
    blocks.append(sp.hstack([sp.eye(ng), sp.eye(ng), sp.csr_matrix((ng, nb + nz))]))
    rhs.append(gen[gi, 8])
    # sum R >= Rreq
    blocks.append(sp.hstack([sp.csr_matrix((1, ng)), -sp.csr_matrix(np.ones((1, ng))), sp.csr_matrix((1, nb + nz))]))
    rhs.append([-Rreq])
    res_row = ng  # index of reserve row in ub
    lim = np.where((rate > 0) & (bsus != 0))[0]
    if len(lim):
        F = (base * Bf[lim]).tocsr()
        Fz = sp.hstack([sp.csr_matrix((len(lim), 2 * ng)), F, sp.csr_matrix((len(lim), nz))])
        blocks += [Fz, -Fz]
        rhs += [rate[lim], rate[lim]]
    if zrows:
        blocks.append(sp.vstack(zrows)); rhs.append(np.array(ub_rhs))
    Aub = sp.vstack(blocks).tocsr()
    bub = np.concatenate([np.asarray(r, float) for r in rhs])
    # pre-shift: reserve row index
    res_idx = ng

    if np.any(quad != 0):
        import cvxpy as cp
        v = cp.Variable(nv)
        obj = cvec @ v + cp.sum(cp.multiply(quad, cp.square(v[:ng])))
        cons_eq = Aeq @ v == beq
        cons = [cons_eq, Aub @ v <= bub, v >= np.where(np.isinf(lo), -1e9, lo), v <= np.where(np.isinf(hi), 1e9, hi)]
        pr = cp.Problem(cp.Minimize(obj), cons)
        pr.solve(solver=cp.CLARABEL)
        if pr.status not in ("optimal", "optimal_inaccurate"):
            fail("infeasible")
        sol = v.value
        lmp = np.asarray(cons_eq.dual_value)
        mcp = -float(cons[1].dual_value[res_idx])
    else:
        r = linprog(cvec, A_ub=Aub, b_ub=bub, A_eq=Aeq, b_eq=beq,
                    bounds=list(zip(np.where(np.isinf(lo), None, lo), np.where(np.isinf(hi), None, hi))),
                    method="highs")
        if r.status != 0:
            fail("market cannot be cleared: " + str(r.message))
        sol = r.x
        lmp = np.asarray(r.eqlin.marginals)
        mcp = -float(r.ineqlin.marginals[res_idx])

    Pg = sol[:ng]
    cost = float(const + cvec[:ng] @ Pg + np.sum(quad * Pg ** 2))
    if nz:
        cost += float(sol[2 * ng + nb:].sum())
    theta = sol[2 * ng:2 * ng + nb]
    flow = base * bsus * (theta[f] - theta[t])
    lines = []
    for k in range(nl):
        if rate[k] > 0 and bsus[k] != 0 and abs(flow[k]) >= THR * rate[k] - 1e-9:
            lines.append((int(bi[k]), int(br[bi[k], 0]), int(br[bi[k], 1]), float(flow[k]), float(rate[k])))
    return dict(cost=cost, lmp=lmp, bus=bus[:, 0].astype(int), mcp=mcp, lines=lines)


def fmt(res):
    return {
        "total_cost_dollars_per_hour": round(res["cost"], 4),
        "lmp_by_bus": [{"bus": int(b), "lmp_dollars_per_MWh": round(float(l), 4)}
                       for b, l in zip(res["bus"], res["lmp"])],
        "reserve_mcp_dollars_per_MWh": round(res["mcp"], 4),
        "binding_lines": [{"from": a, "to": b, "flow_MW": round(fl, 4), "limit_MW": round(r, 4)}
                          for _, a, b, fl, r in res["lines"]],
    }


def main():
    try:
        txt = open("request.txt").read()
        net = json.load(open("network.json"))
    except Exception as e:
        fail("cannot read inputs: %s" % e)
    fb, tb, pct = parse_request(txt)
    br = np.array(net["branch"], float)
    match = [k for k in range(len(br)) if br[k, 10] > 0 and
             ((int(br[k, 0]) == fb and int(br[k, 1]) == tb) or (int(br[k, 0]) == tb and int(br[k, 1]) == fb))]
    if not match:
        fail("line not found")
    over = {k: br[k, 5] * (1 + pct / 100.0) for k in match}
    base = solve_case(net, {})
    cf = solve_case(net, over)
    deltas = []
    cfm = {int(b): l for b, l in zip(cf["bus"], cf["lmp"])}
    for b, l in zip(base["bus"], base["lmp"]):
        deltas.append((cfm[int(b)] - l, int(b), float(l), float(cfm[int(b)])))
    deltas.sort(key=lambda d: (d[0], d[1]))
    top = [{"bus": b, "base_lmp": round(l, 4), "cf_lmp": round(c, 4), "delta": round(d, 4) + 0.0}
           for d, b, l, c in deltas[:3]]
    cf_binding = any(k in match for k, *_ in cf["lines"])
    report = {
        "base_case": fmt(base),
        "counterfactual": fmt(cf),
        "impact_analysis": {
            "cost_reduction_dollars_per_hour": round(base["cost"] - cf["cost"], 4),
            "buses_with_largest_lmp_drop": top,
            "congestion_relieved": not cf_binding,
        },
    }
    with open("report.json", "w") as fh:
        json.dump(report, fh, indent=2)


if __name__ == "__main__":
    main()
