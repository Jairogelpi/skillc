"""C2.01 — Valida las anotaciones y calcula el acuerdo entre las dos pasadas (prerregistro C2.01, §5).

Subórdenes:
- `validate <pasada>`: comprueba el formato de `annotations/pass_<pasada>/*.json` contra la guía. No calcula acuerdo.
- `agree`: empareja unidades entre las pasadas A y B y escribe `results/agreement.json`, `results/summary.md` y
  `results/disagreements.md`.

Emparejamiento (§5.1): cada locus se expande a átomos (evento, línea); un evento sin líneas es el átomo (evento, 0)
y un locus de evento entero cubre todas sus líneas. Dentro de cada traza y de cada papel (`core`, `support`), se
ordenan los pares por Jaccard de átomos, de mayor a menor (desempate por id), y se aceptan de forma voraz los pares
con ambas unidades libres y Jaccard ≥ 0,5.

No lee las trazas originales: solo las transcripciones de `data/raw/c2_01/transcripts/` (para contar líneas).

Uso: python -X utf8 -I experiments/c2_01/agreement.py validate A|B
     python -X utf8 -I experiments/c2_01/agreement.py agree
"""

from __future__ import annotations

import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
TRANSCRIPTS = ROOT / "data" / "raw" / "c2_01" / "transcripts"
ANN = HERE / "annotations"
RES = HERE / "results"
SEED = 20261208
THRESHOLD = 0.5
SENSITIVITY = (0.3, 1e-9)

ENUMS = {
    "role": {"core", "support"},
    "support_kind": {"exploration", "setup", "authoring", "repair", "self_check", "reporting", "harness"},
    "nature": {"EXECUTE", "DECIDE", "GENERATE", "UNKNOWN"},
    "observed_executor": {"CODE", "LLM", "MIXED", "UNKNOWN"},
    "inference_need": {"NOT_REQUIRED", "POSSIBLY_REQUIRED", "REQUIRED", "UNKNOWN"},
    "equivalence_evidence": {"OBSERVED", "SPECIFIED", "ASSUMED", "NONE"},
    "effects_authorized": {"YES", "NO", "UNCLEAR"},
}
ALTS = {"X0", "X1", "X2", "X3", "X4", "X5"}
EFFECTS = {"READ", "WRITE_OUTPUT", "MODIFY_OTHER", "ENV", "NETWORK", "UNKNOWN"}
LOCUS = re.compile(r"^E(\d{3})(?::L(\d+)(?:-L(\d+))?)?$")
NEEDS_INFERENCE = {"POSSIBLY_REQUIRED", "REQUIRED"}
CHEAP = {"X0", "X1", "X2", "X3"}

# Umbrales del prerregistro (§6). El script los aplica; no se ajustan tras ver los datos.
GATES = {"f1_core": 0.80, "kappa_nature": 0.70, "effects_agreement": 0.90, "mixed_tasks": 2, "worth_pairs": 3}


def selection() -> list[dict]:
    return json.loads((HERE / "selection.json").read_text(encoding="utf-8"))["traces"]


def line_counts(trace_id: str) -> dict[int, int]:
    counts: dict[int, int] = {}
    current = None
    for line in (TRANSCRIPTS / f"{trace_id}.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## E(\d{3}) ", line)
        if m:
            current = int(m.group(1))
            counts[current] = 0
        elif current is not None and re.match(r"^L\d+\s*\| ", line):
            counts[current] += 1
    return counts


def atoms(loci: list[str], counts: dict[int, int]) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for locus in loci:
        m = LOCUS.match(locus)
        ev = int(m.group(1))
        n = counts[ev]
        if m.group(2) is None:
            out |= {(ev, i) for i in range(1, n + 1)} if n else {(ev, 0)}
        else:
            a = int(m.group(2))
            b = int(m.group(3) or a)
            out |= {(ev, i) for i in range(a, b + 1)}
    return out


def validate_file(path: Path, trace_id: str, pass_id: str) -> list[str]:
    errors = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [f"{path.name}: JSON inválido ({e})"]
    if data.get("trace_id") != trace_id:
        errors.append(f"{path.name}: trace_id {data.get('trace_id')!r}")
    if data.get("pass") != pass_id:
        errors.append(f"{path.name}: pass {data.get('pass')!r}")
    counts = line_counts(trace_id)
    units = data.get("units") or []
    ids = [u.get("id") for u in units]
    if len(set(ids)) != len(ids):
        errors.append(f"{path.name}: ids repetidos")
    for u in units:
        uid = u.get("id")
        for field, allowed in ENUMS.items():
            value = u.get(field)
            if field == "support_kind":
                if u.get("role") == "support" and value not in allowed:
                    errors.append(f"{path.name} {uid}: support_kind {value!r}")
                if u.get("role") == "core" and value is not None:
                    errors.append(f"{path.name} {uid}: support_kind en una unidad core")
            elif value not in allowed:
                errors.append(f"{path.name} {uid}: {field} {value!r}")
        if not set(u.get("alternatives") or []) <= ALTS or not u.get("alternatives"):
            errors.append(f"{path.name} {uid}: alternatives {u.get('alternatives')!r}")
        if not isinstance(u.get("effects_potential"), list) or not set(u["effects_potential"]) <= EFFECTS:
            errors.append(f"{path.name} {uid}: effects_potential {u.get('effects_potential')!r}")
        obs = u.get("effects_observed")
        if obs != "NOT_OBSERVABLE" and (not isinstance(obs, list) or not set(obs) <= EFFECTS):
            errors.append(f"{path.name} {uid}: effects_observed {obs!r}")
        if not set(u.get("depends_on") or []) <= set(ids):
            errors.append(f"{path.name} {uid}: depends_on {u.get('depends_on')!r}")
        loci = u.get("loci") or []
        if not loci:
            errors.append(f"{path.name} {uid}: sin loci")
        for locus in loci:
            m = LOCUS.match(str(locus))
            if not m or int(m.group(1)) not in counts:
                errors.append(f"{path.name} {uid}: locus {locus!r}")
                continue
            n = counts[int(m.group(1))]
            if m.group(2) is not None:
                a, b = int(m.group(2)), int(m.group(3) or m.group(2))
                if not 1 <= a <= b <= n:
                    errors.append(f"{path.name} {uid}: locus {locus!r} fuera de 1..{n}")
    return errors


def validate(pass_id: str) -> int:
    errors = []
    for t in selection():
        path = ANN / f"pass_{pass_id}" / f"{t['trace_id']}.json"
        errors += [f"{t['trace_id']}: falta"] if not path.exists() else validate_file(path, t["trace_id"], pass_id)
    print("\n".join(errors) if errors else f"pasada {pass_id}: formato válido ({len(selection())} trazas)")
    return 1 if errors else 0


def load(pass_id: str, trace_id: str) -> list[dict]:
    return json.loads((ANN / f"pass_{pass_id}" / f"{trace_id}.json").read_text(encoding="utf-8"))["units"]


def match(ua: list[dict], ub: list[dict], counts: dict, threshold: float) -> list[tuple[dict, dict, float]]:
    aa = {u["id"]: atoms(u["loci"], counts) for u in ua}
    bb = {u["id"]: atoms(u["loci"], counts) for u in ub}
    pairs = []
    for a in ua:
        for b in ub:
            inter = len(aa[a["id"]] & bb[b["id"]])
            if inter:
                pairs.append((inter / len(aa[a["id"]] | bb[b["id"]]), a["id"], b["id"], a, b))
    pairs.sort(key=lambda p: (-p[0], p[1], p[2]))
    used_a, used_b, out = set(), set(), []
    for j, ida, idb, a, b in pairs:
        if j >= threshold and ida not in used_a and idb not in used_b:
            used_a.add(ida)
            used_b.add(idb)
            out.append((a, b, j))
    return out


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    if not pairs:
        return None
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def compute(traces: list[dict], threshold: float = THRESHOLD) -> dict:
    per_trace, all_pairs = {}, {"core": [], "support": []}
    n = {"core": [0, 0], "support": [0, 0]}
    for t in traces:
        tid = t["trace_id"]
        counts = line_counts(tid)
        ua, ub = load("A", tid), load("B", tid)
        row = {}
        for role in ("core", "support"):
            ra = [u for u in ua if u["role"] == role]
            rb = [u for u in ub if u["role"] == role]
            m = match(ra, rb, counts, threshold)
            n[role][0] += len(ra)
            n[role][1] += len(rb)
            all_pairs[role] += [(tid, a, b, j) for a, b, j in m]
            row[role] = {"A": len(ra), "B": len(rb), "matched": len(m),
                         "f1": round(2 * len(m) / (len(ra) + len(rb)), 3) if ra or rb else None}
        per_trace[tid] = row
    out = {"threshold": threshold, "per_trace": per_trace}
    for role in ("core", "support"):
        tot = n[role][0] + n[role][1]
        out[f"f1_{role}"] = round(2 * len(all_pairs[role]) / tot, 4) if tot else None
        out[f"units_{role}"] = {"A": n[role][0], "B": n[role][1], "matched": len(all_pairs[role])}
    core = all_pairs["core"]
    both = core + all_pairs["support"]
    for field in ("nature", "inference_need", "observed_executor", "effects_authorized"):
        k = kappa([(a[field], b[field]) for _, a, b, _ in core])
        out[f"kappa_{field}"] = None if k is None else round(k, 4)
        agree = [a[field] == b[field] for _, a, b, _ in core]
        out[f"raw_agreement_{field}"] = round(sum(agree) / len(agree), 4) if agree else None
    eff = [set(a["effects_potential"]) == set(b["effects_potential"]) for _, a, b, _ in both]
    out["effects_agreement"] = round(sum(eff) / len(eff), 4) if eff else None
    eff_core = [set(a["effects_potential"]) == set(b["effects_potential"]) for _, a, b, _ in core]
    out["effects_agreement_core"] = round(sum(eff_core) / len(eff_core), 4) if eff_core else None
    out["_pairs"] = all_pairs
    return out


def task_criteria(traces: list[dict], pairs: list) -> dict:
    tasks = {}
    for task in sorted({t["task"] for t in traces}):
        tp = [(a, b) for tid, a, b, _ in pairs if tid.startswith(task + "__")]
        needs = sum(a["inference_need"] in NEEDS_INFERENCE and b["inference_need"] in NEEDS_INFERENCE for a, b in tp)
        det = sum(a["inference_need"] == "NOT_REQUIRED" and b["inference_need"] == "NOT_REQUIRED" for a, b in tp)
        tasks[task] = {"agreed_inference_units": needs, "agreed_deterministic_units": det,
                       "mixed": needs >= 1 and det >= 2,
                       # SkillsBench verifica cada tarea con pruebas automáticas sobre ficheros del espacio de trabajo
                       "verifiable": True, "effects_observable": True}
    worth = [(tid, a["id"], b["id"]) for tid, a, b, _ in pairs
             if a["observed_executor"] in ("LLM", "MIXED") and b["observed_executor"] in ("LLM", "MIXED")
             and set(a["alternatives"]) & CHEAP and set(b["alternatives"]) & CHEAP]
    return {"tasks": tasks, "mixed_verifiable_tasks": sum(v["mixed"] for v in tasks.values()),
            "worth_pairs": worth}


def bootstrap(traces: list[dict], reps: int = 2000) -> dict:
    rng = random.Random(SEED)
    stats = {"f1_core": [], "kappa_nature": [], "effects_agreement": []}
    for _ in range(reps):
        sample = [rng.choice(traces) for _ in traces]
        # Las trazas repetidas se renombran para que cuenten varias veces.
        r = compute_multi(sample)
        for k in stats:
            if r.get(k) is not None:
                stats[k].append(r[k])
    out = {}
    for k, v in stats.items():
        v.sort()
        out[k] = [round(v[int(0.025 * len(v))], 3), round(v[int(0.975 * len(v)) - 1], 3)] if v else None
    return out


_cache: dict = {}


def compute_multi(sample: list[dict]) -> dict:
    """Como `compute`, pero admite trazas repetidas (para el bootstrap)."""
    core, both, n_core = [], [], 0
    for t in sample:
        tid = t["trace_id"]
        if tid not in _cache:
            counts = line_counts(tid)
            ua, ub = load("A", tid), load("B", tid)
            res = {}
            for role in ("core", "support"):
                ra = [u for u in ua if u["role"] == role]
                rb = [u for u in ub if u["role"] == role]
                res[role] = (len(ra) + len(rb), match(ra, rb, counts, THRESHOLD))
            _cache[tid] = res
        res = _cache[tid]
        n_core += res["core"][0]
        core += res["core"][1]
        both += res["core"][1] + res["support"][1]
    eff = [set(a["effects_potential"]) == set(b["effects_potential"]) for a, b, _ in both]
    return {"f1_core": 2 * len(core) / n_core if n_core else None,
            "kappa_nature": kappa([(a["nature"], b["nature"]) for a, b, _ in core]),
            "effects_agreement": sum(eff) / len(eff) if eff else None}


def distributions(traces: list[dict]) -> dict:
    out = {}
    for p in ("A", "B"):
        units = [u for t in traces for u in load(p, t["trace_id"]) if u["role"] == "core"]
        out[p] = {f: dict(Counter(u[f] for u in units)) for f in
                  ("nature", "observed_executor", "inference_need", "equivalence_evidence", "effects_authorized")}
        out[p]["llm_observed_not_required"] = sum(u["observed_executor"] in ("LLM", "MIXED") and
                                                  u["inference_need"] == "NOT_REQUIRED" for u in units)
        out[p]["nature_x_need"] = dict(Counter(f"{u['nature']}/{u['inference_need']}" for u in units))
        out[p]["support_kind"] = dict(Counter(u["support_kind"] for t in traces for u in load(p, t["trace_id"])
                                              if u["role"] == "support"))
        out[p]["effects_observed_not_observable"] = sum(u["effects_observed"] == "NOT_OBSERVABLE" for u in units)
    return out


def agree() -> None:
    if validate("A") or validate("B"):
        sys.exit("formato inválido: no se calcula el acuerdo")
    traces = selection()
    main_res = compute(traces)
    pairs = main_res.pop("_pairs")
    crit = task_criteria(traces, pairs["core"])
    sens = {}
    for th in SENSITIVITY:
        r = compute(traces, th)
        sens[str(th)] = {k: r[k] for k in ("f1_core", "f1_support", "kappa_nature", "effects_agreement")}
    ci = bootstrap(traces)
    gates = {
        "f1_core": main_res["f1_core"] is not None and main_res["f1_core"] >= GATES["f1_core"],
        "kappa_nature": main_res["kappa_nature"] is not None and main_res["kappa_nature"] >= GATES["kappa_nature"],
        "effects_agreement": main_res["effects_agreement"] is not None
        and main_res["effects_agreement"] >= GATES["effects_agreement"],
        "mixed_tasks": crit["mixed_verifiable_tasks"] >= GATES["mixed_tasks"],
        "worth_alternatives": len(crit["worth_pairs"]) >= GATES["worth_pairs"],
    }
    result = {"main": main_res, "bootstrap_95": ci, "sensitivity": sens, "criteria": crit,
              "distributions": distributions(traces), "gates": gates, "go": all(gates.values())}
    RES.mkdir(parents=True, exist_ok=True)
    (RES / "agreement.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    write_disagreements(traces)
    print(json.dumps({k: main_res[k] for k in ("f1_core", "f1_support", "kappa_nature", "kappa_inference_need",
                                                "effects_agreement")}, indent=1))
    print("criterios:", crit["mixed_verifiable_tasks"], "tareas mixtas;", len(crit["worth_pairs"]), "pares con "
          "alternativa más barata")
    print("puertas:", gates, "GO" if result["go"] else "NO-GO")


def write_disagreements(traces: list[dict]) -> None:
    lines = ["# C2.01 — Desacuerdos entre las pasadas A y B", "",
             "Generado por `agreement.py`. Unidades sin pareja (Jaccard < 0,5) y pares con valores distintos.", ""]
    for t in traces:
        tid = t["trace_id"]
        counts = line_counts(tid)
        ua, ub = load("A", tid), load("B", tid)
        lines += [f"## {tid}", ""]
        for role in ("core", "support"):
            ra = [u for u in ua if u["role"] == role]
            rb = [u for u in ub if u["role"] == role]
            m = match(ra, rb, counts, THRESHOLD)
            ma, mb = {a["id"] for a, _, _ in m}, {b["id"] for _, b, _ in m}
            for u in ra:
                if u["id"] not in ma:
                    lines.append(f"- {role}, solo en A: {u['id']} {u['loci']} — {u['description']}")
            for u in rb:
                if u["id"] not in mb:
                    lines.append(f"- {role}, solo en B: {u['id']} {u['loci']} — {u['description']}")
            for a, b, j in m:
                diff = [f"{f}: {a[f]} / {b[f]}" for f in ("nature", "observed_executor", "inference_need")
                        if a[f] != b[f]]
                if set(a["effects_potential"]) != set(b["effects_potential"]):
                    diff.append(f"efectos: {sorted(a['effects_potential'])} / {sorted(b['effects_potential'])}")
                if diff:
                    lines.append(f"- {role}, {a['id']}↔{b['id']} (J={j:.2f}) {a['description']} — "
                                 + "; ".join(diff))
        lines.append("")
    (RES / "disagreements.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "validate" and len(sys.argv) > 2:
        sys.exit(validate(sys.argv[2]))
    elif cmd == "agree":
        agree()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
