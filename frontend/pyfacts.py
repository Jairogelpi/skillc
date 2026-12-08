"""skillc — frontend de Python: hechos sobre los literales numéricos de un fichero (E1.C1.05.02).

Usa el analizador oficial de CPython (`ast`, biblioteca estándar). No es un parser propio: los parsers de skillc
siguen congelados. El compilador (Rust) lo ejecuta en su contenedor y toma TODAS las decisiones; este script solo
describe el código.

Por cada literal `int`/`float` (no `bool`) devuelve:

- `start`, `end`: bytes UTF-8 en el fichero; `text`: el literal tal como está escrito; `kind`: `int` | `float`.
- `group`: identificador de la expresión raíz que lo contiene (el `test` de un `if`, el valor de una asignación, una
  llamada en una línea...). Dos literales con el mismo `group` aparecen en la misma expresión.
- `names`: nombres que lo designan: destino de una asignación (también por posición en tuplas), argumento con
  nombre, parámetro de la función llamada (si está definida en el mismo fichero), parámetro cuyo valor por defecto
  es, clave de diccionario.
- `mult`: es operando de una multiplicación (`a * lit`, `x *= lit`).
- `negated`: va precedido de un `-` unario.
- `transformable`: se puede sustituir por una llamada (no lo es dentro de un patrón `match`).

Además: `prelude_offset` (byte donde insertar código sin romper el docstring ni los `from __future__`).

Uso: python3 -I pyfacts.py <fichero.py>   ->   JSON por la salida estándar.
"""

from __future__ import annotations

import ast
import hashlib
import json
import sys


def line_offsets(source: bytes) -> list[int]:
    offsets, pos = [0], 0
    for line in source.splitlines(keepends=True):
        pos += len(line)
        offsets.append(pos)
    return offsets


def target_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, ast.Attribute):
        return [node.attr]
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
        return [node.slice.value]
    return []


def callee_name(call: ast.Call) -> tuple[str | None, bool]:
    if isinstance(call.func, ast.Name):
        return call.func.id, False
    if isinstance(call.func, ast.Attribute):
        return call.func.attr, True
    return None, False


class Facts(ast.NodeVisitor):
    def __init__(self, source: bytes, tree: ast.Module) -> None:
        self.offsets = line_offsets(source)
        self.source = source
        self.functions: dict[str, list[list[str]]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                a = node.args
                params = [p.arg for p in a.posonlyargs + a.args]
                self.functions.setdefault(node.name, []).append(params)
        self.parent: dict[int, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                self.parent[id(child)] = node
        self.group_of: dict[int, int] = {}
        self.groups: list[tuple[int, int]] = []
        self._assign_groups(tree)
        self.literals: list[dict] = []

    def pos(self, line: int, col: int) -> int:
        return self.offsets[line - 1] + col

    def _assign_groups(self, tree: ast.Module) -> None:
        """Cada campo de expresión de cada sentencia es un grupo (no se cruza a sentencias anidadas)."""
        for stmt in ast.walk(tree):
            if not isinstance(stmt, ast.stmt):
                continue
            for _field, value in ast.iter_fields(stmt):
                exprs = value if isinstance(value, list) else [value]
                for e in exprs:
                    if isinstance(e, ast.expr):
                        gid = len(self.groups)
                        self.groups.append((self.pos(e.lineno, e.col_offset), self.pos(e.end_lineno, e.end_col_offset)))
                        for sub in ast.walk(e):
                            self.group_of.setdefault(id(sub), gid)
                    elif isinstance(e, ast.keyword | ast.arguments | ast.withitem | ast.match_case | ast.alias):
                        gid = len(self.groups)
                        self.groups.append((-1, -1))
                        for sub in ast.walk(e):
                            if isinstance(sub, ast.expr):
                                self.group_of.setdefault(id(sub), gid)

    def names_for(self, node: ast.Constant) -> list[str]:
        names: list[str] = []
        child: ast.AST = node
        parent = self.parent.get(id(child))
        index_path: list[int] = []
        # Sube por contenedores (tuplas, listas, conjuntos) recordando la posición.
        while isinstance(parent, ast.Tuple | ast.List | ast.Set):
            index_path.append(parent.elts.index(child))
            child, parent = parent, self.parent.get(id(parent))
        if isinstance(parent, ast.Assign | ast.AnnAssign) and parent.value is child:
            targets = parent.targets if isinstance(parent, ast.Assign) else [parent.target]
            for t in targets:
                if index_path and isinstance(t, ast.Tuple | ast.List) and len(index_path) == 1:
                    i = index_path[0]
                    if i < len(t.elts):
                        names += target_names(t.elts[i])
                else:
                    names += target_names(t)
        elif isinstance(parent, ast.AugAssign) and parent.value is child:
            names += target_names(parent.target)
        elif isinstance(parent, ast.keyword) and parent.arg:
            names.append(parent.arg)
        elif isinstance(parent, ast.Call) and child in parent.args:
            name, is_method = callee_name(parent)
            defs = self.functions.get(name or "", [])
            if len(defs) == 1:
                params = defs[0][1:] if is_method and defs[0][:1] == ["self"] else defs[0]
                i = parent.args.index(child)
                if i < len(params):
                    names.append(params[i])
        elif isinstance(parent, ast.Dict) and child in parent.values:
            key = parent.keys[parent.values.index(child)]
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                names.append(key.value)
        elif isinstance(parent, ast.arguments):
            pos_params = parent.posonlyargs + parent.args
            if child in parent.defaults:
                k = len(pos_params) - len(parent.defaults) + parent.defaults.index(child)
                names.append(pos_params[k].arg)
            elif child in parent.kw_defaults:
                names.append(parent.kwonlyargs[parent.kw_defaults.index(child)].arg)
        return names

    def visit_Constant(self, node: ast.Constant) -> None:  # noqa: N802
        if isinstance(node.value, bool) or not isinstance(node.value, int | float):
            return
        start = self.pos(node.lineno, node.col_offset)
        end = self.pos(node.end_lineno, node.end_col_offset)
        parent = self.parent.get(id(node))
        mult = (isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Mult)) or (
            isinstance(parent, ast.AugAssign) and isinstance(parent.op, ast.Mult) and parent.value is node
        )
        in_pattern = False
        p = parent
        while p is not None:
            if isinstance(p, ast.pattern):
                in_pattern = True
                break
            p = self.parent.get(id(p))
        self.literals.append({
            "start": start,
            "end": end,
            "text": self.source[start:end].decode("utf-8"),
            "kind": "int" if isinstance(node.value, int) else "float",
            "group": self.group_of.get(id(node), -1),
            "names": self.names_for(node),
            "mult": mult,
            "negated": isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.USub),
            "transformable": not in_pattern,
        })


def prelude_offset(source: bytes, tree: ast.Module, offsets: list[int]) -> int:
    """Byte inicial de la línea siguiente al docstring y a los `from __future__ import`."""
    end_line = 0
    for i, stmt in enumerate(tree.body):
        is_doc = i == 0 and isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
            and isinstance(stmt.value.value, str)  # fmt: skip
        is_future = isinstance(stmt, ast.ImportFrom) and stmt.module == "__future__"
        if is_doc or is_future:
            end_line = stmt.end_lineno
        else:
            break
    return offsets[end_line] if end_line else 0


def main() -> None:
    path = sys.argv[1]
    source = open(path, "rb").read()  # noqa: SIM115
    out = {"sha256": hashlib.sha256(source).hexdigest(), "parse_error": None, "prelude_offset": 0, "literals": [],
           "groups": []}  # fmt: skip
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError as e:
        out["parse_error"] = f"{e.msg} (línea {e.lineno})"
        print(json.dumps(out))
        return
    facts = Facts(source, tree)
    facts.visit(tree)
    out["prelude_offset"] = prelude_offset(source, tree, facts.offsets)
    out["literals"] = sorted(facts.literals, key=lambda x: x["start"])
    out["groups"] = facts.groups
    print(json.dumps(out))


if __name__ == "__main__":
    main()
