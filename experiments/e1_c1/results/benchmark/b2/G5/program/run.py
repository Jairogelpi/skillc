#!/usr/bin/env python3
import json, re, sys
import numpy as np
import scipy.sparse as sp
from scipy.optimize import linprog


def fail(msg):
    sys.stderr.write("ERROR: %s\n" % msg)
    sys.exit(1)


def parse_request(txt):
    m = re.search(r"bus\s+(\d+)\s+to\s+bus\s+(\d+)", txt, re.I)
    if not m:
        m2 = re.search(r"between\s+bus(?:es)?\s+(\d+)\s+and\s+(?:bus\s+)?(\d+)", txt, re.I)
        m = m2
    if not m:
        fail("cannot parse line buses")
    p = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", txt, re.I)
    if not p:
        fail("cannot parse percentage")
    return int(m.group(1)), int(m.group(2)), float(p.group(1))


def solve(net, rates, thr=0.99):
    base = float(net["baseMVA"])
    bus = np.array(net["bus"], float)
    gen = np.array(net["gen"], float)
    br = np.array(net["branch"], float)
    gcost = net["gencost"]
    rescap = np.array(net["reserve_capacity"], float)
    R = float(net["reserve_requirement"])
    nb = len(bus)
    idx = {int(b): i for i, b in enumerate(bus[:, 0])}
    gon = np.where(gen[:, 7] > 0)[0]
    ng = len(gon)
    bon = np.where(br[:, 10] > 0)[0]
    nl = len(bon)
    f = np.array([idx[int(br[k, 0])] for k in bon])
    t = np.array([idx[int(br[k, 1])] for k in bon])
    x = br[bon, 3]
    if np.any(x == 0):
        fail("zero reactance branch")
    bl = 1.0 / x
    # Bbus * base (MW per rad)
    A = sp.csr_matrix((np.concatenate([bl, -bl]), (np.concatenate([f, f]), np.concatenate([f, t]))), shape=(nb, nb))
    Bm = sp.csr_matrix((np.concatenate([bl, bl, -bl, -bl]),
                        (np.concatenate([f, t, f, t]), np.concatenate([f, t, t, f]))), shape=(nb, nb)) * base
    gbus = np.array([idx[int(gen[g, 0])] for g in gon])
    Cg = sp.csr_matrix((np.ones(ng), (gbus, np.arange(ng))), shape=(nb, ng))
    # variables: Pg(ng), Rg(ng), theta(nb)
    nv = 2 * ng + nb
    c = np.zeros(nv)
    c0 = 0.0
    for j, g in enumerate(gon):
        row = gcost[g]
        model, ncost = int(row[3 - 0]) if False else int(row[0]), int(row[3])
        co = row[4:4 + ncost]
        if model != 2 or ncost > 2:
            if model == 2 and ncost == 3 and co[0] == 0:
                co = co[1:]
            else:
                fail("unsupported cost model")
        if len(co) == 3 and co[0] == 0:
            co = co[1:]
        if len(co) == 2:
            c[j] = co[0]; c0 += co[1]
        elif len(co) == 1:
            c0 += co[0]
        elif len(co) == 3:
            fail("quadratic cost unsupported")
    Aeq = sp.hstack([Cg, sp.csr_matrix((nb, ng)), -Bm]).tocsr()
    pd = bus[:, 2]
    beq = pd.copy()
    # slack angle fixed
    lb = np.concatenate([gen[gon, 9], np.zeros(ng), np.full(nb, -np.inf)])
    ub = np.concatenate([gen[gon, 8], np.minimum(rescap[gon], gen[gon, 8]), np.full(nb, np.inf)])
    sl = np.where(bus[:, 1] == 3)[0]
    if len(sl):
        lb[2 * ng + sl[0]] = 0; ub[2 * ng + sl[0]] = 0
    # inequalities
    rows = []
    # Pg + Rg <= Pmax
    Aco = sp.hstack([sp.identity(ng), sp.identity(ng), sp.csr_matrix((ng, nb))])
    bco = gen[gon, 8]
    # reserve: -sum Rg <= -R
    Ares = sp.csr_matrix((np.full(ng, -1.0), (np.zeros(ng, int), ng + np.arange(ng))), shape=(1, nv))
    # line limits
    lim = rates[bon]
    lm = np.where(lim > 0)[0]
    Fl = sp.csr_matrix((np.concatenate([bl[lm], -bl[lm]]),
                        (np.concatenate([np.arange(len(lm))] * 2), np.concatenate([f[lm], t[lm]]))),
                       shape=(len(lm), nb)) * base
    Fl_full = sp.hstack([sp.csr_matrix((len(lm), 2 * ng)), Fl])
    Aub = sp.vstack([Aco, Ares, Fl_full, -Fl_full]).tocsr()
    bub = np.concatenate([bco, [-R], lim[lm], lim[lm]])
    res = linprog(c, A_ub=Aub, b_ub=bub, A_eq=Aeq, b_eq=beq, bounds=np.column_stack([lb, ub]), method="highs")
    if res.status != 0:
        fail("market cannot be cleared: %s" % res.message)
    cost = float(res.fun + c0)
    lmp = np.array(res.eqlin.marginals, float)
    mcp = -float(res.ineqlin.marginals[ng])
    th = res.x[2 * ng:]
    flow = bl * (th[f] - th[t]) * base
    binding = []
    for k in range(nl):
        if rates[bon[k]] > 0 and abs(flow[k]) >= thr * rates[bon[k]]:
            binding.append({"from": int(br[bon[k], 0]), "to": int(br[bon[k], 1]),
                            "flow_MW": (round(float(flow[k]), 4) + 0.0), "limit_MW": (round(float(rates[bon[k]]), 4) + 0.0)})
    return {"cost": cost, "lmp": lmp, "mcp": mcp, "binding": binding, "flow": flow, "bon": bon, "buses": bus[:, 0].astype(int)}


def main():
    try:
        txt = open("request.txt").read()
        net = json.load(open("network.json"))
    except Exception as e:
        fail("cannot read inputs: %s" % e)
    a, b, pct = parse_request(txt)
    br = np.array(net["branch"], float)
    match = [k for k in range(len(br)) if br[k, 10] > 0 and
             ((int(br[k, 0]) == a and int(br[k, 1]) == b) or (int(br[k, 0]) == b and int(br[k, 1]) == a))]
    if not match:
        fail("line %d-%d not found" % (a, b))
    r0 = br[:, 5].copy()
    r1 = r0.copy()
    r1[match] *= (1 + pct / 100.0)
    base = solve(net, r0)
    cf = solve(net, r1)

    def pack(s):
        return {
            "total_cost_dollars_per_hour": round(s["cost"], 4),
            "lmp_by_bus": [{"bus": int(bn), "lmp_dollars_per_MWh": (round(float(l), 4) + 0.0)} for bn, l in zip(s["buses"], s["lmp"])],
            "reserve_mcp_dollars_per_MWh": round(s["mcp"], 4),
            "binding_lines": s["binding"],
        }
    delta = cf["lmp"] - base["lmp"]
    order = np.argsort(delta, kind="stable")[:3]
    top = [{"bus": int(base["buses"][i]), "base_lmp": (round(float(base["lmp"][i]), 4) + 0.0),
            "cf_lmp": (round(float(cf["lmp"][i]), 4) + 0.0), "delta": (round(float(delta[i]), 4) + 0.0)} for i in order]
    # target line binding in counterfactual?
    pos = {int(k): i for i, k in enumerate(cf["bon"])}
    tgt_bind = any(abs(cf["flow"][pos[k]]) >= 0.99 * r1[k] for k in match if k in pos and r1[k] > 0)
    rep = {
        "base_case": pack(base),
        "counterfactual": pack(cf),
        "impact_analysis": {
            "cost_reduction_dollars_per_hour": round(base["cost"] - cf["cost"], 4),
            "buses_with_largest_lmp_drop": top,
            "congestion_relieved": not tgt_bind,
        },
    }
    with open("report.json", "w") as fh:
        json.dump(rep, fh, indent=2)


if __name__ == "__main__":
    main()
