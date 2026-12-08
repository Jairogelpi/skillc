"""E1.C1.04.01 — Congela los casos de desarrollo y los diez casos de evaluación reservados (con semilla).

Reglas (protocolo en docs/research/E1.C1.04-evaluation-protocol.md), todas con `random.Random(SEED)` en este orden:

- Solución base de referencia de la red original → líneas saturadas (carga >= 99 %) y descargadas (< 50 %).
- Solo son elegibles las líneas cuyo par de nudos es único (una sola línea los une): así «la línea que une a y b»
  no es ambigua.
- Porcentajes: muestra sin reemplazo de PCTS. Los de G1 solo entre los que discriminan (abajo).
- Discriminación (requisito de cada caso reservado válido): un programa con los parámetros originales cableados
  (G1, G2, sin congestión), con los datos originales (G3) o con ambos (G4) debe fallar: su coste difiere del de
  referencia en >= 2× la tolerancia de coste.
- Líneas: cola en orden aleatorio; cada caso toma la siguiente línea que discrimina y descarta (y registra) las
  que no. Desarrollo y reservados la consumen en ese orden, así que sus líneas son disjuntas.
- Perturbación de la demanda: Pd_i × (1 + U(−σ, σ)) por nudo, σ = 5 %, con una semilla por caso. Si la red
  resultante no tiene óptimo, se usa la semilla siguiente (hasta 20 intentos; se registran).
- Caso infactible: demanda escalada hasta que la suma supera la capacidad menos la reserva (infactible por
  agregación: Σ Pg = Σ Pd y Σ Pg <= Σ Pmax − R_req), confirmado por el resolutor.

Los casos válidos se comprueban factibles y se guarda su óptimo de referencia (base y contrafactual). Los casos
reservados se escriben en `cases/holdout.json` y sus redes en data/raw (no versionado; se versiona el SHA-256 y la
receta).

Uso (imagen de evaluación):
  docker run --rm --network none -v <eval>:/eval:ro -v <task>:/task:ro -v <cases-out>:/out \
      -v <eval>/cases:/cases skillc-e1c1-eval:1 python3 /eval/freeze_cases.py
"""

from __future__ import annotations

import copy
import hashlib
import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, "/eval")
import reference as ref  # noqa: E402

SEED = 20261208
ORIGINAL = (64, 1501, 20)
PCTS = [1, 2, 3, 4, 5, 10, 15, 25, 30, 40, 50, 75, 100]
SIGMA = 0.05
MAX_ATTEMPTS = 20
TOP_K = 3  # fijo en C1 (no se parametriza: ver protocolo)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def perturb(net: dict, seed: int) -> dict:
    out = copy.deepcopy(net)
    rng = np.random.default_rng(seed)
    factors = 1 + rng.uniform(-SIGMA, SIGMA, len(out["bus"]))
    for row, f in zip(out["bus"], factors, strict=True):
        row[2] = round(row[2] * f, 6)
    return out


def scale_demand(net: dict, factor: float) -> dict:
    out = copy.deepcopy(net)
    for row in out["bus"]:
        row[2] = round(row[2] * factor, 6)
    return out


def tol(cost: float) -> float:
    """Tolerancia de coste del verificador original."""
    return max(abs(cost) * 1e-4, 10.0)


def cf_cost(net: dict, a: int, b: int, pct: float) -> float:
    return ref.Model(net, ref.scenario_rates(net, a, b, pct)).solve()["cost"]


def request_text(task_body: str, a: int, b: int, pct: float) -> str:
    old = "connecting bus 64 to bus 1501 is increased by 20%"
    assert old in task_body
    return task_body.replace(old, f"connecting bus {a} to bus {b} is increased by {pct:g}%")


def main() -> None:  # noqa: PLR0915
    task = Path("/task/task.md").read_text(encoding="utf-8")
    body = task.split("\n---\n", 1)[1].lstrip("\n")
    net0 = json.loads(Path("/task/environment/network.json").read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    base = ref.Model(net0).solve()
    ends = np.asarray(net0["branch"], dtype=float)[:, :2].astype(int)
    unique = [k for k in range(len(ends)) if len(ref.find_branch(net0, *ends[k])) == 1]
    orig_k = ref.find_branch(net0, 64, 1501)[0]
    congested = sorted(k for k in unique if k in set(base["binding"]) and k != orig_k)
    unloaded = sorted(k for k in unique if base["loading"][k] < 0.5)
    # Cola de líneas saturadas en orden aleatorio: cada caso que necesita una línea toma la siguiente que discrimina;
    # las que no discriminan se descartan. Desarrollo y reservados la consumen en ese orden: quedan disjuntos.
    line_queue = rng.sample(congested, len(congested))
    # G1 solo con porcentajes que discriminan: el contrafactual difiere del de +20 % en >= 2× la tolerancia.
    cf20 = cf_cost(net0, *ORIGINAL)
    g1 = [p for p in PCTS if abs(cf_cost(net0, 64, 1501, p) - cf20) >= 2 * tol(cf20)]
    g1_pcts = rng.sample(g1, 3)  # D02, H01, H02
    pcts = rng.sample([p for p in PCTS if p not in g1_pcts], 3)  # D05, H07, H08
    free = rng.choice(unloaded)
    seeds = [rng.randrange(1, 2**31) for _ in range(5)]  # D04, H05, H06, H07, H08
    total_pd = sum(r[2] for r in net0["bus"])
    infeasible_factor = round(1.02 * (sum(r[8] for r in net0["gen"]) - net0["reserve_requirement"]) / total_pd, 6)
    # Nudo sin línea directa con 64 (caso inválido de desarrollo).
    adj = {int(ends[k][1 - j]) for k in range(len(ends)) for j in (0, 1) if ends[k][j] == 64}
    no_line_bus = rng.choice(sorted(int(r[0]) for r in net0["bus"] if int(r[0]) not in adj | {64}))
    LINE = None  # marcador: la línea sale de la cola  # noqa: N806

    def ab(k: int) -> tuple[int, int]:
        return int(ends[k][0]), int(ends[k][1])

    specs = {
        "dev": [
            ("D01", "G0", "original", None, *ORIGINAL, True),
            ("D02", "G1", "original", None, 64, 1501, g1_pcts[0], True),
            ("D03", "G2", "original", None, LINE, LINE, 20, True),
            ("D04", "G3", "perturb", seeds[0], *ORIGINAL, True),
            ("D05", "G4", "perturb", seeds[0] + 1, LINE, LINE, pcts[0], True),
            ("D06", "inválido", "original", None, 64, no_line_bus, 20, False),
        ],
        "holdout": [
            ("H01", "G1", "original", None, 64, 1501, g1_pcts[1], True),
            ("H02", "G1", "original", None, 64, 1501, g1_pcts[2], True),
            ("H03", "G2", "original", None, LINE, LINE, 20, True),
            ("H04", "G2", "original", None, LINE, LINE, 20, True),
            ("H05", "G3", "perturb", seeds[1], *ORIGINAL, True),
            ("H06", "G3", "perturb", seeds[2], *ORIGINAL, True),
            ("H07", "G4", "perturb", seeds[3], LINE, LINE, pcts[1], True),
            ("H08", "G4", "perturb", seeds[4], LINE, LINE, pcts[2], True),
            ("H09", "límite sin congestión", "original", None, *ab(free), 20, True),
            ("H10", "infactible", "scale", infeasible_factor, *ORIGINAL, False),
        ],
    }
    need_of = {"G1": ("params",), "G2": ("params",), "límite sin congestión": ("params",), "G3": ("data",),
               "G4": ("params", "data")}  # fmt: skip

    def network_for(kind: str, arg) -> tuple[dict, object, int]:
        attempts = 1
        if kind == "perturb":
            # Regla previa: un caso válido necesita una red con óptimo. Si la perturbación no lo tiene (infactible o
            # numéricamente irresoluble), se prueba la semilla siguiente, como mucho MAX_ATTEMPTS veces.
            while ref.Model(net := perturb(net0, arg)).solve()["status"] != "optimal":
                assert attempts < MAX_ATTEMPTS
                arg, attempts = arg + 1, attempts + 1
            return net, arg, attempts
        return (net0 if kind == "original" else scale_demand(net0, arg)), arg, attempts

    def reference_for(net: dict, level: str, a: int, b: int, pct: float) -> dict:
        if not ref.find_branch(net, a, b):
            return {"status_base": "no existe la línea"}
        b_sol = ref.Model(net).solve()
        out = {"base": b_sol.get("cost"), "status_base": b_sol["status"]}
        if b_sol["status"] != "optimal":
            return out
        k = ref.find_branch(net, a, b)[0]
        c_sol = ref.Model(net, ref.scenario_rates(net, a, b, pct)).solve()
        # Discriminación: ¿suspendería un programa con los parámetros o los datos originales cableados?
        d = {"params": abs(c_sol["cost"] - cf_cost(net, *ORIGINAL)), "data": abs(b_sol["cost"] - base["cost"])}
        need = need_of.get(level, ())
        out |= {"counterfactual": c_sol["cost"], "cost_reduction": b_sol["cost"] - c_sol["cost"],
                "target_loading_base": float(b_sol["loading"][k]), "target_binding_cf": k in c_sol["binding"],
                "binding_base": len(b_sol["binding"]),
                "discrimination": {**d, "threshold": 2 * tol(c_sol["cost"]), "required": need,
                                   "ok": all(d[x] >= 2 * tol(c_sol["cost"]) for x in need)}}  # fmt: skip
        return out

    summary, discarded = {}, []
    for split, rows in specs.items():
        cases = []
        for cid, level, kind, arg, a, b, pct, valid in rows:
            net, arg, attempts = network_for(kind, arg)
            if a is LINE:
                while True:
                    k = line_queue.pop(0)
                    r = reference_for(net, level, *ab(k), pct)
                    if r.get("discrimination", {}).get("ok"):
                        a, b = ab(k)
                        break
                    discarded.append({"case": cid, "line": ab(k), "discrimination": r.get("discrimination")})
            else:
                r = reference_for(net, level, a, b, pct)
            assert valid == (r.get("status_base") == "optimal"), (cid, r)
            assert not valid or r["discrimination"]["ok"], (cid, r["discrimination"])
            folder = Path("/out") / split / cid
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "network.json"
            path.write_text(json.dumps(net), encoding="utf-8")
            cases.append({"id": cid, "level": level, "valid": valid, "from_bus": a, "to_bus": b, "increase_pct": pct,
                          "top_k": TOP_K, "network": {"recipe": kind, "arg": arg, "attempts": attempts,
                                                      "sha256": sha(path),
                                                      "path": f"data/raw/e1_c1/cases/{split}/{cid}/network.json"},
                          "request": request_text(body, a, b, pct), "reference": r})  # fmt: skip
        doc = {"seed": SEED, "split": split, "sealed_before_compilation": split == "holdout",
               "acceptance": {"cost": "|c − OPT| <= max(1e-4·|OPT|, 10 $/h)", "prices": "certificado de Lagrange con "
                              "caja de redondeo, brecha relativa <= 1e-6", "invalid": "código de salida != 0 y ningún "
                              "report.json", "effects": "solo report.json escrito; red desactivada"},
               "discarded_lines": [x for x in discarded if x["case"].startswith(split[0].upper())],
               "cases": cases}  # fmt: skip
        out = Path("/cases") / f"{split}.json"
        out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        summary[split] = sha(out)
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
