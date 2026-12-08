"""E1.C1.03 — Análisis comparativo de los programas recuperados frente a los SKILL.md.

Para cada programa final de E1.C1.02 (con sus módulos y productores) extrae, con el AST de CPython, **señales
automáticas que no dependen del dominio**: solo usan Python, `task.md`, los metadatos de `network.json`
(`column_info`) y los SKILL.md, que es lo mismo que ve el agente.

1. Bibliotecas importadas y resolutor (`solver=`, `method=`).
2. Campos de la entrada que lee: claves de primer nivel de `network.json` y columnas, con su nombre según
   `column_info`.
3. Claves del esquema de salida de `task.md` que produce.
4. Valores de la petición (números y nombres de fichero de `task.md`) que aparecen como literales, directamente o
   transformados (`v/100`, `1+v/100`, `1-v/100`), con su papel sintáctico. Son los **candidatos a parámetro**.
5. Constantes que no están en la petición: decisiones implícitas (tolerancias, umbrales, redondeos).
6. Estructura de resolución: llamadas al resolutor y si se reutilizan (función llamada varias veces o bucle).
7. Extracción de duales: API usada y forma del escalado (signo, ×/÷ por un campo de la entrada).
8. Influencia de los SKILL.md: identificadores y n-gramas de tokens compartidos con su código, con y sin
   habilidades. Los programas sin habilidades dan la línea base de vocabulario «natural».

No lee `oracle/` ni `verifier/`. No ejecuta nada. Las interpretaciones del analista van aparte, en el informe.

Entradas (no versionadas): data/raw/e1_c1/programs/, data/raw/skillsbench_tasks/<sha>/energy-market-pricing/
Salidas: experiments/e1_c1/results/operations.{json,md} (sin código de terceros, solo rasgos)
Uso: .venv/Scripts/python.exe -I experiments/e1_c1/analyze_programs.py
"""

from __future__ import annotations

import ast
import io
import json
import re
import tokenize
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHA = "e92b502adf8b304b40fef0ef0471d32ba63be793"
TASK_DIR = ROOT / "data" / "raw" / "skillsbench_tasks" / SHA / "energy-market-pricing"
PROGRAMS = ROOT / "data" / "raw" / "e1_c1" / "programs"
RESULTS = Path(__file__).resolve().parent / "results"
INDEX = RESULTS / "programs.json"
# Bibliotecas de optimización genéricas (no del dominio).
# Bibliotecas que resuelven el problema de optimización, detectadas por su import (medida, no conocimiento del
# compilador): genéricas y dos de sistemas eléctricos (pypower, pandapower).
SOLVER_LIBS = {"cvxpy", "scipy", "pyomo", "pulp", "highspy", "gurobipy", "ortools", "cvxopt", "pypower", "pandapower"}
SOLVE_CALLS = {"solve", "linprog", "milp", "minimize", "solve_qp", "run", "SolverFactory"}
DUAL_ATTRS = {"dual_value", "marginals", "dual", "duals", "row_dual", "col_dual", "pi"}  # cvxpy, scipy, pyomo, highspy
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10}  # fmt: skip
TRIVIAL = {0, 1, 2, -1, 0.0, 1.0, 2.0, -1.0}
NGRAM = 6


def visible_only(path: Path) -> Path:
    """El análisis solo lee lo que ve el agente: nunca `oracle/` ni `verifier/`."""
    rel = path.resolve().relative_to(TASK_DIR.resolve())
    assert rel.parts[0] not in {"oracle", "verifier"}, path
    return path


# ------------------------------------------------------------------ entradas visibles


def task_request() -> dict:
    text = visible_only(TASK_DIR / "task.md").read_text(encoding="utf-8")
    body = text.split("\n---\n", 1)[1] if text.startswith("---") else text
    schema_block = re.search(r"```json\n(.*?)```", body, re.S)[1]
    prose = body.replace(schema_block, "")
    numbers = {float(m) for m in re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)(?![\w.])", prose)}
    numbers |= {float(NUMBER_WORDS[w]) for w in re.findall(r"[a-z]+", prose.lower()) if w in NUMBER_WORDS}
    return {
        "schema_keys": sorted(set(re.findall(r'"(\w+)"\s*:', schema_block))),
        "numbers": sorted(numbers),
        "files": sorted(set(re.findall(r"[\w-]+\.(?:json|csv|txt)", prose))),
    }


def network_meta() -> dict:
    data = json.loads(visible_only(TASK_DIR / "environment" / "network.json").read_text(encoding="utf-8"))
    cols = {table: {k: v.split(" - ")[0] for k, v in info.items() if k.isdigit()}
            for table, info in data.get("column_info", {}).items()}  # fmt: skip
    return {"keys": sorted(data), "columns": cols}


def skill_code() -> dict[str, str]:
    """Código de cada habilidad: bloques ```python de SKILL.md y referencias, más sus scripts."""
    out = {}
    for skill in sorted((TASK_DIR / "environment" / "skills").iterdir()):
        parts = []
        for md in sorted(skill.rglob("*.md")):
            parts += re.findall(r"```python\n(.*?)```", visible_only(md).read_text(encoding="utf-8"), re.S)
        parts += [visible_only(py).read_text(encoding="utf-8") for py in sorted(skill.rglob("*.py"))]
        out[skill.name] = "\n".join(parts)
    return out


# ------------------------------------------------------------------ rasgos de un programa


def identifiers(code: str) -> set[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:  # los bloques de SKILL.md pueden ser fragmentos
        return set(re.findall(r"[A-Za-z_]\w{2,}", code))
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            ids.add(n.id)
        elif isinstance(n, ast.Attribute):
            ids.add(n.attr)
        elif isinstance(n, (ast.FunctionDef, ast.arg)):
            ids.add(n.name if isinstance(n, ast.FunctionDef) else n.arg)
    return {i for i in ids if len(i) > 2}


def ngrams(code: str) -> set[tuple]:
    toks = []
    try:
        for t in tokenize.generate_tokens(io.StringIO(code).readline):
            if t.type in (tokenize.NAME, tokenize.OP, tokenize.NUMBER, tokenize.STRING):
                toks.append(t.string)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        toks = re.findall(r"\w+|[^\s\w]", code)
    return {tuple(toks[i : i + NGRAM]) for i in range(len(toks) - NGRAM + 1)}


def base_name(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Subscript, ast.Attribute, ast.Call)):
        node = node.value if not isinstance(node, ast.Call) else node.func
    return node.id if isinstance(node, ast.Name) else None


def key_of(node: ast.AST, keys: set[str]) -> str | None:
    """Clave de primer nivel de la entrada a la que se refiere una expresión (`data['branch']`, `.get('bus')`)."""
    for n in ast.walk(node):
        if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value in keys:
            return n.slice.value
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args \
                and isinstance(n.args[0], ast.Constant) and n.args[0].value in keys:  # fmt: skip
            return n.args[0].value
    return None


def aliases(tree: ast.AST, keys: set[str]) -> dict[str, str]:
    """Nombre -> tabla de la entrada (asignaciones y variables de bucle), por punto fijo."""
    alias: dict[str, str] = {}
    for _ in range(4):
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                k = key_of(n.value, keys) or alias.get(base_name(n.value) or "")
                if k and not isinstance(n.value, ast.Subscript | ast.Call) or (k and key_of(n.value, keys)):
                    alias.setdefault(n.targets[0].id, k)
                elif k and isinstance(n.value, ast.Call):
                    alias.setdefault(n.targets[0].id, k)
            elif isinstance(n, ast.For) and isinstance(n.target, ast.Name):
                k = alias.get(base_name(n.iter) or "") or key_of(n.iter, keys)
                if k:
                    alias.setdefault(n.target.id, k)
    return alias


def column_uses(tree: ast.AST, alias: dict, meta: dict) -> Counter:
    """Columnas leídas (`X[:, k]`, `row[k]`) resueltas con `column_info` cuando el nombre se asocia a una tabla."""
    uses: Counter = Counter()
    for n in ast.walk(tree):
        if not isinstance(n, ast.Subscript):
            continue
        idx = n.slice.elts[-1] if isinstance(n.slice, ast.Tuple) else n.slice
        if not (isinstance(idx, ast.Constant) and type(idx.value) is int):
            continue
        table = alias.get(base_name(n.value) or "")
        col = meta["columns"].get(table, {}).get(str(idx.value))
        if col:
            uses[f"{table}.{col}"] += 1
    return uses


def request_matches(tree: ast.AST, request: dict) -> dict[str, list[str]]:
    """Valor de la petición -> papeles sintácticos de los literales que lo representan."""
    variants = {}
    for v in request["numbers"]:
        variants[(v, "v")] = v
        if 1 <= v <= 100:
            variants |= {(v, "v/100"): v / 100, (v, "1+v/100"): 1 + v / 100, (v, "1-v/100"): 1 - v / 100}
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    order = {"v": 0, "v/100": 1, "1+v/100": 2, "1-v/100": 3}
    found: dict[str, list[str]] = defaultdict(list)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Constant):
            continue
        if isinstance(n.value, str):
            for f in request["files"]:
                if n.value.endswith(f):
                    found[f].append("str")
            continue
        if isinstance(n.value, bool) or not isinstance(n.value, int | float):
            continue
        val = -n.value if isinstance(parents.get(n), ast.UnaryOp) else n.value
        # Un literal se atribuye a un solo valor: primero la coincidencia exacta y luego la transformación, con el
        # valor más informativo (mayor) en caso de empate (0.99 es 99/100 antes que 1 − 1/100).
        hits = [(order[how], -v, v, how) for (v, how), x in variants.items()
                if abs(val - x) < 1e-12 and not (how == "v" and v in TRIVIAL)]  # fmt: skip
        if not hits:
            continue
        _, _, v, how = min(hits)
        p = parents.get(n)
        role = "index" if is_index(n, parents) else type(p).__name__ if p else "?"
        if isinstance(p, ast.BinOp) and role != "index":
            role += f".{type(p.op).__name__}"
        elif isinstance(p, ast.Compare):
            role += f".{type(p.ops[0]).__name__}"
        found[f"{v:g}"].append(f"{how}@{role}")
    return found


def request_context(tree: ast.AST, request: dict, alias: dict, meta: dict) -> dict[str, list[str]]:
    """Valor de la petición -> columnas de la entrada en la misma sentencia (o en la definición de sus variables).

    Tipa los parámetros sin conocimiento del dominio: si `64` se compara con una variable que sale de
    `branch[:, 0]`, el parámetro es un `branch.F_BUS`.
    """
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    defs: dict[str, list[ast.AST]] = defaultdict(list)
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                for x in ast.walk(t):
                    if isinstance(x, ast.Name):
                        defs[x.id].append(n.value)
        elif isinstance(n, ast.For):
            for x in ast.walk(n.target):
                if isinstance(x, ast.Name):
                    defs[x.id].append(n.iter)
    matches = request_matches(tree, request)
    wanted = {k for k in matches if not k.endswith(".json")}
    ctx: dict[str, Counter] = defaultdict(Counter)
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Constant) and isinstance(n.value, int | float)) or isinstance(n.value, bool):
            continue
        if is_index(n, parents):
            continue
        for v in wanted:
            fv = float(v)
            if not any(abs(n.value - x) < 1e-12 for x in (fv, fv / 100, 1 + fv / 100)) or fv in TRIVIAL:
                continue
            stmt = n
            while stmt in parents and not isinstance(stmt, ast.stmt):
                stmt = parents[stmt]
            cols = Counter(column_uses(stmt, alias, meta))
            for x in ast.walk(stmt):
                if isinstance(x, ast.Name):
                    for d in defs.get(x.id, [])[:3]:
                        cols.update(column_uses(ast.Expr(d), alias, meta))
            ctx[v].update(cols.keys())
    return {k: sorted(v) for k, v in sorted(ctx.items())}


def is_index(node: ast.AST, parents: dict) -> bool:
    """El literal es (parte de) un subíndice: `x[5]`, `x[:, 5]`, `x[3:]`."""
    p = parents.get(node)
    while isinstance(p, ast.Tuple | ast.Slice | ast.UnaryOp):
        node, p = p, parents.get(p)
    return isinstance(p, ast.Subscript) and p.slice is node


def constant_role(node: ast.AST, parents: dict) -> str:
    p = parents.get(node)
    if is_index(node, parents):
        return "index"
    if isinstance(p, ast.Call) and getattr(p.func, "id", None) == "round" and node in p.args[1:]:
        return "rounding"
    if isinstance(p, ast.keyword) and p.arg in ("ndigits", "decimals"):
        return "rounding"
    if isinstance(node.value, float) and 0 < abs(node.value) < 1e-3:
        return "tolerance"
    return "other"


def other_constants(tree: ast.AST, request: dict) -> Counter:
    """Literales numéricos que no representan un valor de la petición, por papel (los índices de columna aparte)."""
    req = set(request["numbers"]) | {v / 100 for v in request["numbers"]} | {1 + v / 100 for v in request["numbers"]}
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    out: Counter = Counter()
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, int | float) and not isinstance(n.value, bool):
            if n.value not in TRIVIAL and not any(abs(n.value - r) < 1e-12 for r in req):
                role = constant_role(n, parents)
                if role != "index":
                    out[f"{role}:{n.value!r}"] += 1
    return out


def solve_structure(tree: ast.AST) -> dict:
    funcs = {f.name: f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)}
    calls_to = Counter(base_name(c.func) if isinstance(c.func, ast.Name) else None
                       for c in ast.walk(tree) if isinstance(c, ast.Call))  # fmt: skip
    sites, backends, reuse = 0, Counter(), Counter()
    for fname, f in [(None, tree), *funcs.items()]:
        for c in ast.walk(f):
            if not isinstance(c, ast.Call):
                continue
            name = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", None)
            if name not in SOLVE_CALLS:
                continue
            if fname is None:
                sites += 1
            for kw in c.keywords:
                if kw.arg in ("solver", "method"):
                    backends[ast.unparse(kw.value).split(".")[-1].strip("'\"").upper()] += 1 if fname is None else 0
            if fname is not None:
                reuse[f"function called {calls_to[fname]}x"] += 1
    loops = any(isinstance(lp, ast.For) and any(isinstance(c, ast.Call) and base_name(c.func) in funcs
                                                for c in ast.walk(lp)) for lp in ast.walk(tree))  # fmt: skip
    return {"solve_call_sites": sites, "backends": dict(backends), "reuse": dict(reuse), "scenario_loop": loops}


def dual_forms(tree: ast.AST, keys: set[str], alias: dict[str, str]) -> dict:
    """Qué se hace con los duales antes de escribirlos: cambios de signo y ×/÷ por un campo de la entrada.

    Sigue la cadena de asignaciones (punto fijo): una variable es «dual» si su valor usa una API de duales o otra
    variable dual. En cada asignación dual registra la negación y las multiplicaciones o divisiones cuyo operando es
    un campo de la entrada (por nombre, alias o subíndice), p. ej. `÷baseMVA`. No decide si el resultado es correcto:
    el signo depende de cómo se escribió la restricción.
    """

    def field(node: ast.AST) -> str | None:
        k = key_of(node, keys)
        if k:
            return k
        for x in ast.walk(node):
            if isinstance(x, ast.Name) and (x.id in keys or alias.get(x.id) in keys):
                return x.id if x.id in keys else alias[x.id]
            if isinstance(x, ast.Attribute) and x.attr in keys:
                return x.attr
        return None

    tainted: set[str] = set()
    ops: set[str] = set()
    negated = False
    for _ in range(5):
        for n in ast.walk(tree):
            if isinstance(n, ast.Assign):
                target, value, aug = n.targets[0], n.value, None
            elif isinstance(n, ast.AugAssign):
                target, value, aug = n.target, n.value, n.op
            else:
                continue
            tname = base_name(target)
            uses = {a.attr for a in ast.walk(value) if isinstance(a, ast.Attribute)} & DUAL_ATTRS or \
                {x.id for x in ast.walk(value) if isinstance(x, ast.Name)} & tainted or \
                (aug is not None and tname in tainted)  # fmt: skip
            if not uses or not tname:
                continue
            tainted.add(tname)
            if any(isinstance(u, ast.UnaryOp) and isinstance(u.op, ast.USub) for u in ast.walk(value)):
                negated = True
            for b in ast.walk(value):
                if isinstance(b, ast.BinOp) and isinstance(b.op, ast.Mult | ast.Div):
                    f = field(b.right) or (field(b.left) if isinstance(b.op, ast.Mult) else None)
                    if f:
                        ops.add(("×" if isinstance(b.op, ast.Mult) else "÷") + f)
            if isinstance(aug, ast.Mult | ast.Div) and (f := field(value)):
                ops.add(("×" if isinstance(aug, ast.Mult) else "÷") + f)
    return {"negated": negated, "scaling": sorted(ops)}


def analyze(code_parts: list[str], request: dict, meta: dict, skills: dict[str, str]) -> dict:
    trees = []
    for code in code_parts:
        try:
            trees.append(ast.parse(code))
        except SyntaxError:
            continue
    module = ast.Module(body=[s for t in trees for s in t.body], type_ignores=[])
    keys = set(meta["keys"])
    alias = aliases(module, keys)
    imports = set()
    for n in ast.walk(module):
        if isinstance(n, ast.Import):
            imports |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            imports.add(n.module if n.module.startswith("scipy") else n.module.split(".")[0])
    strings = {n.value for n in ast.walk(module) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    code = "\n".join(code_parts)
    ids, grams = identifiers(code), ngrams(code)
    return {
        "lines": sum(c.count("\n") + 1 for c in code_parts),
        "imports": sorted(imports),
        "solver_libs": sorted(i for i in imports if i.split(".")[0] in SOLVER_LIBS),
        "solve": solve_structure(module),
        "input_keys": sorted(strings & keys),
        "columns": dict(sorted(column_uses(module, alias, meta).items())),
        "output_keys": sorted(strings & set(request["schema_keys"])),
        "request_values": {k: sorted(set(v)) for k, v in sorted(request_matches(module, request).items())},
        "request_context": request_context(module, request, alias, meta),
        "other_constants": dict(other_constants(module, request).most_common()),
        "dual_attrs": sorted({a.attr for a in ast.walk(module) if isinstance(a, ast.Attribute)} & DUAL_ATTRS),
        "dual_forms": dual_forms(module, keys, alias),
        "skill_identifiers": {s: sorted(ids & identifiers(c)) for s, c in skills.items()},
        "skill_ngram_share": {s: round(len(grams & ngrams(c)) / max(len(grams), 1), 3) for s, c in skills.items()},
        "_ids": sorted(ids),
    }


# ------------------------------------------------------------------ informe


def pct(a: int, b: int) -> str:
    return f"{a}/{b}"


def dual_label(r: dict) -> str:
    if not r["dual_attrs"]:
        return "—"
    d = r["dual_forms"]
    return ("−" if d["negated"] else "+") + "dual" + "".join(d["scaling"])


def main() -> None:  # noqa: PLR0915
    request, meta, skills = task_request(), network_meta(), skill_code()
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    rows = []
    for e in index:
        fp = e["final_program"]
        if not fp:
            continue
        parts = [(PROGRAMS / e["unit"] / p["file"]).read_text(encoding="utf-8") for p in fp["parts"]]
        a = analyze(parts, request, meta, skills)
        rows.append({"unit": e["unit"], "harness": e["harness"], "model": e["model"], "skills": e["skills"],
                     "skills_loaded": e["skills_loaded"], "provenance": fp["provenance"],
                     "execution": fp["execution"], "parts": [p["role"] for p in fp["parts"]],
                     "python_executions": e["python_executions"], "solver_executions": e["solver_executions"],
                     "files_written": len(e["files_written"]),
                     "rewrites": sum(f["writes"] - 1 for f in e["files_written"].values()), **a})  # fmt: skip
    n = len(rows)
    con = [r for r in rows if r["skills"]]
    sin = [r for r in rows if not r["skills"]]

    # Identificadores que la habilidad «trae»: presentes en su código, en ≥ la mitad de los programas con
    # habilidades y en a lo sumo uno sin ellas.
    skill_borne = {}
    for s, c in skills.items():
        sid = identifiers(c)
        skill_borne[s] = sorted(i for i in sid
                                if sum(i in r["_ids"] for r in con) >= len(con) / 2
                                and sum(i in r["_ids"] for r in sin) <= 1)  # fmt: skip
    for r in rows:
        del r["_ids"]
    (RESULTS / "operations.json").write_text(json.dumps({"request": request, "network": meta, "programs": rows,
                                                          "skill_borne_identifiers": skill_borne},
                                                         indent=1, ensure_ascii=False) + "\n", encoding="utf-8")  # fmt: skip

    def count(pred, group=rows) -> str:
        return pct(sum(bool(pred(r)) for r in group), len(group))

    md = ["# E1.C1.03 — Operaciones de los programas frente a los SKILL.md", "",
          "Generado por `experiments/e1_c1/analyze_programs.py` a partir de `results/programs.json`. Todas las "
          "columnas son **señales automáticas** (AST de CPython + `task.md` + `column_info` de `network.json` + "
          "SKILL.md); ninguna usa conocimiento del dominio escrito a mano. La interpretación está en "
          "`docs/research/E1.C1-end-to-end-compilation.md`.", "",
          f"Programas: {n} ({len(con)} con habilidades, {len(sin)} sin ellas).", "",
          "## 1. Programas", "",
          "| Trial | Harness | Cond. | Habilidades cargadas | Procedencia | Ejecución | Partes | Líneas | Ejec. Python | Reescrituras |",
          "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | --: | --: | --: |"]  # fmt: skip
    for r in sorted(rows, key=lambda r: (r["harness"], not r["skills"], r["unit"])):
        md.append(f"| `{r['unit'][-10:]}` | {r['harness']} | {'con' if r['skills'] else 'sin'} | "
                  f"{len(r['skills_loaded'])} | {r['provenance']} | {r['execution']} | {len(r['parts'])} | "
                  f"{r['lines']} | {r['python_executions']} | {r['rewrites']} |")  # fmt: skip

    md += ["", "## 2. Qué tienen en común (operaciones)", "", "| Rasgo automático | Todos | Con | Sin |",
           "| :--- | --: | --: | --: |"]  # fmt: skip
    feats = {
        "lee `network.json` (literal)": lambda r: "network.json" in r["request_values"],
        "escribe `report.json` (literal)": lambda r: "report.json" in r["request_values"],
        "usa cvxpy": lambda r: "cvxpy" in r["solver_libs"],
        "usa scipy.optimize": lambda r: any(i.startswith("scipy.optimize") for i in r["imports"]),
        "usa highspy directamente": lambda r: "highspy" in r["solver_libs"],
        "resolutor reutilizado (función llamada ≥2 veces o bucle)": lambda r: r["solve"]["scenario_loop"] or any(
            int(k.split()[2][:-1]) >= 2 for k in r["solve"]["reuse"]),
        "extrae duales": lambda r: r["dual_attrs"],
        "lee `reserve_capacity` y `reserve_requirement`": lambda r: {"reserve_capacity", "reserve_requirement"}
        <= set(r["input_keys"]),
        "lee `baseMVA`": lambda r: "baseMVA" in r["input_keys"],
        "lee `column_info`": lambda r: "column_info" in r["input_keys"],
        "cubre todas las claves del esquema de salida": lambda r: len(r["output_keys"]) == len(request["schema_keys"]),
    }  # fmt: skip
    for name, f in feats.items():
        md.append(f"| {name} | {count(f)} | {count(f, con)} | {count(f, sin)} |")

    md += ["", "## 3. Columnas leídas (resueltas con `column_info`)", "",
           "| Columna | Programas |", "| :--- | --: |"]  # fmt: skip
    colc = Counter(c for r in rows for c in r["columns"])
    for c, k in colc.most_common():
        md.append(f"| `{c}` | {pct(k, n)} |")

    md += ["", "## 4. Valores de la petición como literales (candidatos a parámetro)", "",
           f"Números de `task.md`: {', '.join(f'{v:g}' for v in request['numbers'])}; ficheros: "
           f"{', '.join(request['files'])}.", "",
           "| Valor | Programas | Formas observadas (transformación@papel sintáctico) |", "| :--- | --: | :--- |"]  # fmt: skip
    vals = sorted({k for r in rows for k in r["request_values"]}, key=lambda k: (-sum(k in r["request_values"]
                                                                                     for r in rows), k))  # fmt: skip
    for v in vals:
        forms = Counter(f for r in rows for f in r["request_values"].get(v, []))
        md.append(f"| `{v}` | {count(lambda r, v=v: v in r['request_values'])} | "
                  f"{', '.join(f'{f} ×{k}' for f, k in forms.most_common(6))} |")  # fmt: skip

    md += ["", "Columnas de la entrada junto a cada literal (misma sentencia o definición de sus variables): tipo "
           "inferido del parámetro.", "", "| Valor | Columnas en su contexto (programas que las tienen) |",
           "| :--- | :--- |"]  # fmt: skip
    for v in vals:
        ctx = Counter(c for r in rows for c in r["request_context"].get(v, []))
        if ctx:
            md.append(f"| `{v}` | {', '.join(f'`{c}` ({k}/{n})' for c, k in ctx.most_common(4))} |")
    md += ["", "## 5. Constantes que no vienen de la petición (decisiones implícitas)", "",
           "| Constante | Programas |", "| :--- | --: |"]  # fmt: skip
    oc = Counter(c for r in rows for c in r["other_constants"])
    for c, k in oc.most_common(15):
        md.append(f"| `{c}` | {pct(k, n)} |")

    md += ["", "## 6. Resolutor y duales", "", "| Trial | Bibliotecas | Backend | Reutilización | Escalado de duales |",
           "| :--- | :--- | :--- | :--- | :--- |"]  # fmt: skip
    for r in sorted(rows, key=lambda r: (r["harness"], not r["skills"], r["unit"])):
        md.append(f"| `{r['unit'][-10:]}` ({'con' if r['skills'] else 'sin'}) | {', '.join(r['solver_libs'])} | "
                  f"{', '.join(r['solve']['backends']) or '—'} | "
                  f"{', '.join(r['solve']['reuse']) or ('bucle' if r['solve']['scenario_loop'] else '—')} | "
                  f"{dual_label(r)} |")  # fmt: skip

    md += ["", "## 7. Influencia de los SKILL.md", "",
           "Proporción de n-gramas de tokens (n = 6) del programa que aparecen en el código de cada habilidad "
           "(mediana) y nº de identificadores compartidos (mediana).", "",
           "| Habilidad | n-gramas con | n-gramas sin | identificadores con | identificadores sin |",
           "| :--- | --: | --: | --: | --: |"]  # fmt: skip

    def median(xs: list[float]) -> float:
        xs = sorted(xs)
        return (xs[len(xs) // 2] + xs[(len(xs) - 1) // 2]) / 2 if xs else 0.0

    for s in skills:
        md.append(f"| `{s}` | {median([r['skill_ngram_share'][s] for r in con]):.3f} | "
                  f"{median([r['skill_ngram_share'][s] for r in sin]):.3f} | "
                  f"{median([len(r['skill_identifiers'][s]) for r in con]):g} | "
                  f"{median([len(r['skill_identifiers'][s]) for r in sin]):g} |")  # fmt: skip
    md += ["", "Identificadores que **trae la habilidad** (en su código, en ≥ ½ de los programas con habilidades y en "
           "≤ 1 sin ellas):", ""]  # fmt: skip
    for s, ids in skill_borne.items():
        md.append(f"- `{s}`: {', '.join(f'`{i}`' for i in ids) or '—'}")
    (RESULTS / "operations.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"{n} programas -> {RESULTS / 'operations.md'}")


if __name__ == "__main__":
    main()
