#!/usr/bin/env python3
import json, re, sys
import numpy as np
import scipy.sparse as sp
from scipy.sparse.csgraph import connected_components
from scipy.optimize import linprog


def fail(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def parse_request(text):
    m = re.search(r'connecting\s+bus\s+(\d+)\s+to\s+bus\s+(\d+)', text, re.I)
    if not m:
        m = re.search(r'bus\s+(\d+)\s+(?:to|and|-)\s+bus\s+(\d+)', text, re.I)
    if not m:
        fail("cannot parse buses")
    p = re.search(r'(?:increased|raised|expanded|relaxed)\s+by\s+(-?[\d.]+)\s*%', text, re.I)
    if not p:
        p = re.search(r'(-?\d+(?:\.\d+)?)\s*%', text)
    if not p:
        fail("cannot parse percentage")
    return int(m.group(1)), int(m.group(2)), float(p.group(1))


def solve(net, rates):
    base = float(net.get('baseMVA', 100.0))
    bus = np.array(net['bus'], float)
    nb = len(bus)
    idx = {int(b): i for i, b in enumerate(bus[:, 0])}
    br = [(k, b) for k, b in enumerate(net['branch']) if len(b) > 10 and b[10] != 0]
    gens = [(k, g) for k, g in enumerate(net['gen']) if g[7] != 0]
    ng = len(gens)
    rc = net['reserve_capacity']
    R = float(net['reserve_requirement'])
    pd = bus[:, 2].copy()

    # branches
    f = np.array([idx[int(b[0])] for _, b in br])
    t = np.array([idx[int(b[1])] for _, b in br])
    x = np.array([b[3] for _, b in br])
    ok = x != 0
    bsus = np.zeros(len(br))
    bsus[ok] = base / x[ok]  # MW per rad
    nl = len(br)
    # Flow matrix: flow = bsus*(th_f - th_t)
    rows = np.arange(nl)
    A_flow = sp.csr_matrix((np.concatenate([bsus, -bsus]),
                            (np.concatenate([rows, rows]), np.concatenate([f, t]))), shape=(nl, nb))
    Bbus = sp.csr_matrix((np.ones(nl), (f, np.arange(nl))), shape=(nb, nl)) - \
        sp.csr_matrix((np.ones(nl), (t, np.arange(nl))), shape=(nb, nl))
    Bmat = Bbus @ A_flow  # nb x nb, net outflow MW per angle

    gbus = np.array([idx[int(g[0])] for _, g in gens])
    pmax = np.array([g[8] for _, g in gens], float)
    pmin = np.array([g[9] for _, g in gens], float)
    rcap = np.array([rc[k] for k, _ in gens], float)
    costs = [net['gencost'][k] for k, _ in gens]
    c2 = np.zeros(ng); c1 = np.zeros(ng); c0 = np.zeros(ng)
    for i, c in enumerate(costs):
        if int(c[0]) != 2:
            fail("unsupported cost model")
        n = int(c[3]); co = list(c[4:4 + n])
        co = [0.0] * (3 - len(co)) + co if len(co) < 3 else co[-3:] if len(co) > 3 and all(v == 0 for v in co[:-3]) else co
        if len(co) != 3:
            fail("unsupported cost polynomial")
        c2[i], c1[i], c0[i] = co

    # variables: Pg(ng), Rg(ng), theta(nb)
    nv = 2 * ng + nb
    Gmap = sp.csr_matrix((np.ones(ng), (gbus, np.arange(ng))), shape=(nb, ng))
    Aeq = sp.hstack([Gmap, sp.csr_matrix((nb, ng)), -Bmat]).tocsr()
    beq = pd
    # inequality: flow limits, capacity coupling, reserve
    lim_idx = [i for i, (k, b) in enumerate(br) if rates[k] > 0 and ok[i]]
    Af = A_flow[lim_idx]
    lim = np.array([rates[br[i][0]] for i in lim_idx])
    nlim = len(lim_idx)
    Z = sp.csr_matrix((nlim, 2 * ng))
    Aup = sp.hstack([Z, Af]); Alo = sp.hstack([Z, -Af])
    Acap = sp.hstack([sp.identity(ng), sp.identity(ng), sp.csr_matrix((ng, nb))])
    Ares = sp.hstack([sp.csr_matrix((1, ng)), -np.ones((1, ng)), sp.csr_matrix((1, nb))])
    Aub = sp.vstack([Aup, Alo, Acap, Ares]).tocsr()
    bub = np.concatenate([lim, lim, pmax, [-R]])
    # fix angle reference per island
    ncomp, lab = connected_components(sp.csr_matrix((np.ones(nl), (f, t)), shape=(nb, nb)), directed=False)
    ref = {}
    for i in range(nb):
        c = lab[i]
        if c not in ref or (bus[i, 1] == 3 and bus[ref[c], 1] != 3):
            ref[c] = i
    refs = set(ref.values())
    bounds = [(pmin[i], pmax[i]) for i in range(ng)]
    bounds += [(0, max(0.0, min(rcap[i], pmax[i]))) for i in range(ng)]
    bounds += [(0, 0) if i in refs else (None, None) for i in range(nb)]

    if np.any(c2 != 0):
        import cvxpy as cp
        v = cp.Variable(nv)
        Pg = v[:ng]
        cost = cp.sum(cp.multiply(c2, cp.square(Pg))) + c1 @ Pg + c0.sum()
        lb = np.array([b[0] if b[0] is not None else -np.inf for b in bounds])
        ub = np.array([b[1] if b[1] is not None else np.inf for b in bounds])
        eq = Aeq @ v == beq
        res_c = Aub[-1] @ v <= bub[-1]
        cons = [eq, Aub[:-1] @ v <= bub[:-1], res_c, v >= lb, v <= ub]
        prob = cp.Problem(cp.Minimize(cost), cons)
        prob.solve(solver=cp.CLARABEL)
        if prob.status not in ('optimal', 'optimal_inaccurate'):
            fail("infeasible")
        sol = np.array(v.value).ravel()
        lmp = np.array(eq.dual_value).ravel()
        rmcp = float(-res_c.dual_value) if False else float(res_c.dual_value)
        total = float(prob.value)
    else:
        res = linprog(np.concatenate([c1, np.zeros(ng + nb)]), A_ub=Aub, b_ub=bub, A_eq=Aeq, b_eq=beq,
                      bounds=bounds, method='highs')
        if res.status != 0:
            fail("market cannot be cleared (status %s)" % res.status)
        sol = res.x
        lmp = np.array(res.eqlin.marginals)
        rmcp = -float(res.ineqlin.marginals[-1])
        total = float(res.fun + c0.sum())
    theta = sol[2 * ng:]
    flows = A_flow @ theta
    binding = []
    for i, (k, b) in enumerate(br):
        rate = rates[k]
        if rate > 0 and ok[i] and abs(flows[i]) / rate * 100.0 >= 99.0:
            binding.append({"from": int(b[0]), "to": int(b[1]),
                            "flow_MW": round(float(flows[i]), 2), "limit_MW": round(float(rate), 2)})
    return {
        "total": total,
        "lmp": {int(bus[i, 0]): float(lmp[i]) for i in range(nb)},
        "rmcp": float(rmcp),
        "binding": binding,
        "order": [int(b) for b in bus[:, 0]],
    }


def main():
    try:
        text = open('request.txt').read()
        net = json.load(open('network.json'))
    except Exception as e:
        fail("input error: %s" % e)
    fb, tb, pct = parse_request(text)
    targets = [k for k, b in enumerate(net['branch'])
               if len(b) > 10 and b[10] != 0 and
               ((int(b[0]) == fb and int(b[1]) == tb) or (int(b[0]) == tb and int(b[1]) == fb))]
    if not targets:
        fail("line not found")
    base_rates = [b[5] for b in net['branch']]
    cf_rates = list(base_rates)
    for k in targets:
        cf_rates[k] = base_rates[k] * (1.0 + pct / 100.0)
    try:
        base = solve(net, base_rates)
        cf = solve(net, cf_rates)
    except SystemExit:
        raise
    except Exception as e:
        fail("solver error: %s" % e)

    def case(r):
        return {
            "total_cost_dollars_per_hour": round(r["total"], 4),
            "lmp_by_bus": [{"bus": b, "lmp_dollars_per_MWh": round(r["lmp"][b], 4)} for b in r["order"]],
            "reserve_mcp_dollars_per_MWh": round(r["rmcp"], 4),
            "binding_lines": r["binding"],
        }
    drops = sorted(((cf["lmp"][b] - base["lmp"][b], b) for b in base["order"]))[:3]
    tset = {(fb, tb), (tb, fb)}
    cf_target_binding = any((l["from"], l["to"]) in tset for l in cf["binding"])
    report = {
        "base_case": case(base),
        "counterfactual": case(cf),
        "impact_analysis": {
            "cost_reduction_dollars_per_hour": round(base["total"] - cf["total"], 4),
            "buses_with_largest_lmp_drop": [
                {"bus": b, "base_lmp": round(base["lmp"][b], 4), "cf_lmp": round(cf["lmp"][b], 4),
                 "delta": round(d, 4)} for d, b in drops],
            "congestion_relieved": not cf_target_binding,
        },
    }
    with open('report.json', 'w') as fh:
        json.dump(report, fh, indent=2)


if __name__ == '__main__':
    main()
