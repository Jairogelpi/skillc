"""E1.C1.04.02 — Autocomprobación del verificador ampliado (antes de juzgar ningún programa).

Para cada caso de DESARROLLO válido genera el informe de referencia y exige que pase. Sobre D01 aplica mutaciones
y exige que cada una suspenda la comprobación que le corresponde (y solo se acepta el redondeo legítimo). Para el
caso inválido D06 exige que solo pase el rechazo explícito. Nunca usa los casos reservados.

Uso (imagen de evaluación): python3 /eval/selftest.py  (con /eval, /cases y /data/e1_c1/cases montados)
Salida: JSON con cada prueba y si el verificador se comportó como se esperaba.
"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/eval")
import reference as ref  # noqa: E402
import verify  # noqa: E402

CASES = {c["id"]: c for c in json.loads(Path("/cases/dev.json").read_text(encoding="utf-8"))["cases"]}


def network(cid: str) -> dict:
    return json.loads(Path(f"/data/cases/dev/{cid}/network.json").read_text(encoding="utf-8"))


def judge(cid: str, rep: dict | None, run: dict) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        if rep is not None:
            path.write_text(json.dumps(rep), encoding="utf-8")
        return verify.verify(CASES[cid], network(cid), path, run)


def failed(v: dict) -> set[str]:
    return {c["check"].split(".")[0] for c in v["checks"] if not c["pass"]}


def main() -> None:
    ok_run = {"exit_code": 0, "written": ["report.json"]}
    results = []
    reports = {}
    for cid, case in CASES.items():
        if not case["valid"]:
            continue
        reports[cid] = ref.reference_report(network(cid), case["from_bus"], case["to_bus"], case["increase_pct"])
        v = judge(cid, reports[cid], ok_run)
        results.append({"test": f"{cid}: informe de referencia", "expect": "pass", "got": v["pass"],
                        "ok": v["pass"], "failed": sorted(failed(v))})  # fmt: skip

    base = reports["D01"]

    def mutate(fn):
        r = copy.deepcopy(base)
        fn(r)
        return r

    def scale_lmps(r, f):
        for case in ("base_case", "counterfactual"):
            for e in r[case]["lmp_by_bus"]:
                e["lmp_dollars_per_MWh"] *= f

    def round_lmps(r, d):
        for case in ("base_case", "counterfactual"):
            for e in r[case]["lmp_by_bus"]:
                e["lmp_dollars_per_MWh"] = round(e["lmp_dollars_per_MWh"], d)
        for e in r["impact_analysis"]["buses_with_largest_lmp_drop"]:
            for k in ("base_lmp", "cf_lmp", "delta"):
                e[k] = round(e[k], d)

    mutations = [
        ("coste base +1 %", lambda r: r["base_case"].__setitem__("total_cost_dollars_per_hour",
                                                                    r["base_case"]["total_cost_dollars_per_hour"] * 1.01),
         {"cost_optimal", "impact_consistent"}),
        ("LMP ×baseMVA² (escala del SKILL.md)", lambda r: scale_lmps(r, 1e4), {"prices_certified", "impact_consistent"}),
        ("LMP con el signo cambiado", lambda r: scale_lmps(r, -1), {"prices_certified", "impact_consistent"}),
        ("LMP redondeados a 2 decimales (legítimo)", lambda r: round_lmps(r, 2), set()),
        ("congestion_relieved invertido", lambda r: r["impact_analysis"].__setitem__(
            "congestion_relieved", not r["impact_analysis"]["congestion_relieved"]), {"impact_consistent"}),
        ("top-3 con un nudo que no está entre las mayores caídas", lambda r: r["impact_analysis"][
            "buses_with_largest_lmp_drop"].__setitem__(0, {"bus": r["base_case"]["lmp_by_bus"][-1]["bus"],
                                                           "base_lmp": 0.0, "cf_lmp": 0.0, "delta": 0.0}),
         {"impact_consistent"}),
        ("límite de una línea saturada falseado", lambda r: r["base_case"]["binding_lines"][0].__setitem__(
            "limit_MW", r["base_case"]["binding_lines"][0]["limit_MW"] * 2), {"binding_lines_valid"}),
        ("falta un nudo en lmp_by_bus", lambda r: r["base_case"]["lmp_by_bus"].pop(), {"schema"}),
    ]  # fmt: skip
    for name, fn, expected in mutations:
        v = judge("D01", mutate(fn), ok_run)
        got = failed(v)
        ok = (got == expected) if expected else v["pass"]
        results.append({"test": f"D01: {name}", "expect": sorted(expected) or "pass", "got": sorted(got) or "pass",
                        "ok": ok})  # fmt: skip
    v = judge("D01", base, {"exit_code": 0, "written": ["report.json", "results.pkl"]})
    results.append({"test": "D01: escribe un fichero no autorizado", "expect": ["writes_authorized"],
                    "got": sorted(failed(v)), "ok": failed(v) == {"writes_authorized"}})  # fmt: skip
    for name, rep, run, expect in [
        ("D06: rechazo explícito (exit 1, sin informe)", None, {"exit_code": 1, "written": []}, True),
        ("D06: informe escrito para una línea inexistente", base, ok_run, False),
        ("D06: exit 0 sin informe (silencio)", None, {"exit_code": 0, "written": []}, False),
    ]:
        v = judge("D06", rep, run)
        results.append({"test": name, "expect": expect, "got": v["pass"], "ok": v["pass"] == expect})
    Path("/out/reference_report_D01.json").write_text(json.dumps(base), encoding="utf-8")
    print(json.dumps({"all_ok": all(r["ok"] for r in results), "results": results}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
