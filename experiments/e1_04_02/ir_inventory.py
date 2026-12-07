"""E1.04.02.03.01 — Inventario de construcciones observadas para diseñar la IR sintáctica.

Pregunta: ¿qué estructuras debe representar la IR? En lugar de suponerlo, se cuentan todos los tipos de nodo
(con nombre) y tokens anónimos (operadores, palabras clave) que tree-sitter produce sobre los comandos
**recuperables** del corpus, y se asigna cada uno a un concepto de la IR. Un tipo sin asignar indica que el
diseño está incompleto.

También compara la salida de tree-sitter compilado de forma nativa en Windows GNU (MinGW-w64) con la de Docker
Linux: deben ser idénticas salvo las latencias.

Entradas (regenerables, no versionadas): data/raw/e1_04_02/parsers/{bash_out,pwsh_ts_out}[_windows].jsonl
Salidas: experiments/e1_04_02/results/ir/{inventory.md, inventory.json}
Uso: .venv/Scripts/python.exe -I experiments/e1_04_02/ir_inventory.py
No ejecuta nada de las trazas.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

EXP = Path(__file__).resolve().parent
sys.path.insert(0, str(EXP))  # -I no añade el directorio del script; es código propio del experimento.
import evaluate_parsers as ev  # noqa: E402

OUT = EXP / "results" / "ir"

# Tipo de nodo de tree-sitter-bash -> concepto de la IR (docs/research/E1.04.02-command-decomposition.md, .03.01).
BASH_MAP = {
    "program": "Layer.root (Sequence)",
    "list": "AndOr",
    "pipeline": "Pipeline",
    "negated_command": "Unsupported (no observado)",
    "redirected_statement": "Redirection (se adjunta a Command/Compound)",
    "command": "Command",
    "command_name": "Command.words[0]",
    "variable_assignment": "Assignment",
    "declaration_command": "Command (export/declare/local)",
    "test_command": "Command (`[[ … ]]` como predicado)",
    "subshell": "Compound(Subshell)",
    "compound_statement": "Compound(Brace)",
    "for_statement": "Compound(For)",
    "c_style_for_statement": "Unsupported (no observado)",
    "while_statement": "Compound(While)",
    "do_group": "Compound.clauses (Body)",
    "if_statement": "Compound(If)",
    "elif_clause": "Compound.clauses (Condition + Body)",
    "else_clause": "Compound.clauses (Else)",
    "case_statement": "Compound(Case)",
    "case_item": "Compound.clauses (CaseArm)",
    "function_definition": "Unsupported (no observado: define, no ejecuta)",
    "file_redirect": "Redirection",
    "file_descriptor": "Redirection.fd",
    "heredoc_redirect": "Redirection(Heredoc)",
    "heredoc_start": "Heredoc.delimiter",
    "heredoc_body": "Heredoc.body (rango)",
    "heredoc_content": "Heredoc.body (rango)",
    "heredoc_end": "Heredoc.delimiter",
    "herestring_redirect": "Redirection(HereString)",
    "word": "WordPart::Literal",
    "number": "WordPart::Literal",
    "string": "WordPart (Quoting::Double)",
    "string_content": "WordPart::Literal (Quoting::Double)",
    "raw_string": "WordPart::Literal (Quoting::Single)",
    "ansi_c_string": "WordPart::Literal (Quoting::AnsiC)",
    "translated_string": "WordPart::Literal (Quoting::Double)",
    "concatenation": "Word (varias partes)",
    "simple_expansion": "WordPart::Parameter",
    "expansion": "WordPart::Parameter",
    "variable_name": "WordPart::Parameter.name",
    "special_variable_name": "WordPart::Parameter.name",
    "command_substitution": "WordPart::CommandSubstitution",
    "process_substitution": "Unsupported (no observado)",
    "arithmetic_expansion": "WordPart::Opaque",
    "regex": "WordPart::Literal (en `[[ … ]]`)",
    "extglob_pattern": "WordPart::Glob",
    "test_operator": "WordPart::Literal (en `[[ … ]]`)",
    "unary_expression": "Word (en `[[ … ]]`)",
    "binary_expression": "Word (en `[[ … ]]`)",
    "comment": "trivia (se descarta: sin efecto)",
    "ERROR": "Diagnostic(ParseError)",
}

# tree-sitter-powershell. El parser oficial es la referencia de los nombres de comando; aquí interesa qué
# estructuras aparecen. Las expresiones (no comandos) se representan como Expression: pueden tener efectos
# (llamadas .NET) y la IR solo conserva su texto y los comandos o bloques anidados.
PWSH_MAP = {
    "program": "Layer.root (Sequence)",
    "statement_list": "Sequence",
    "empty_statement": "(nada: `;` sobrante)",
    "pipeline": "Pipeline",
    "pipeline_chain": "Pipeline (PowerShell 7 `&&`/`||` → AndOr; en 5.1 un solo elemento)",
    "command": "Command",
    "command_name": "Command.words[0]",
    "command_elements": "Command.words",
    "command_argument_sep": "(separador)",
    "command_parameter": "WordPart::Literal (`-Nombre`)",
    "generic_token": "WordPart::Literal",
    "array_literal_expression": "Word (argumento)",
    "unary_expression": "Word (argumento)",
    "string_literal": "WordPart::Literal",
    "verbatim_string_characters": "WordPart::Literal (Quoting::Single)",
    "expandable_string_literal": "WordPart (Quoting::Double)",
    "decimal_integer_literal": "WordPart::Literal",
    "integer_literal": "WordPart::Literal",
    "variable": "WordPart::Parameter",
    "script_block_expression": "WordPart::Block",
    "script_block": "WordPart::Block",
    "script_block_body": "WordPart::Block.body",
    "statement_block": "Compound.clauses",
    "foreach_statement": "Compound(For)",
    "if_statement": "Compound(If)",
    "flow_control_statement": "Command (break/continue/return/exit)",
    "assignment_expression": "Expression",
    "left_assignment_expression": "Expression",
    "assignement_operator": "Expression",
    "invokation_expression": "Expression (llamada a método: posible efecto)",
    "member_access": "Expression",
    "member_name": "Expression",
    "type_literal": "Expression",
    "type_spec": "Expression",
    "type_name": "Expression",
    "type_identifier": "Expression",
    "cast_expression": "Expression",
    "parenthesized_expression": "WordPart::CommandSubstitution",
    "array_expression": "WordPart::CommandSubstitution (`@( )`)",
    "argument_list": "Expression",
    "argument_expression_list": "Expression",
    "simple_name": "Expression",
    "format_operator": "Expression",
    "comparison_operator": "Expression",
    "post_increment_expression": "Expression",
}
for k in ("additive", "bitwise", "comparison", "format", "logical", "multiplicative", "range"):
    PWSH_MAP[f"{k}_expression"] = "Expression"
    PWSH_MAP[f"{k}_argument_expression"] = "Expression"
PWSH_MAP |= {"argument_expression": "Expression", "expression_with_unary_operator": "Expression"}

# Tokens anónimos que distinguen variantes de la IR.
BASH_OPERATORS = ["&&", "||", "|", "|&", ";", "&", "!", ";;", "&>", "&>>", ">|", "<&", ">&", "<>", "<<-", "<<<"]
VOLATILE = {"parse_us", "extract_us", "analysis_us", "us"}  # latencias: varían entre ejecuciones


def strip_volatile(x):
    if isinstance(x, dict):
        return {k: strip_volatile(v) for k, v in x.items() if k not in VOLATILE}
    if isinstance(x, list):
        return [strip_volatile(v) for v in x]
    return x


def recoverable_bash() -> list[dict]:
    rows = {r["id"]: r for r in ev.corpus()}
    out = []
    for o in ev.read_jsonl(ev.WORK / "bash_out.jsonl"):
        row = rows.get(o["id"])
        if row and ev.command_provenance(row, o) != "absent":
            out.append(o)
    return out


def inventory(outputs: list[dict], mapping: dict) -> tuple[list[str], dict]:
    kinds, tokens, depth = Counter(), Counter(), Counter()
    for o in outputs:
        h = o["health"]
        kinds.update(h["kinds"].keys())
        tokens.update({k: v for k, v in h.get("tokens", {}).items()})
        depth[h.get("max_depth", -1)] += 1
    unmapped = sorted(k for k in kinds if k not in mapping)
    lines = ["| Nodo | Invocaciones | Concepto de la IR |", "| :--- | --: | :--- |"]
    lines += [f"| `{k}` | {n} | {mapping.get(k, '**SIN ASIGNAR**')} |" for k, n in kinds.most_common()]
    return lines, {"kinds": dict(kinds), "tokens": dict(tokens), "max_depth": dict(sorted(depth.items())),
                   "unmapped": unmapped, "n": len(outputs)}  # fmt: skip


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    stats: dict = {}
    md = ["# E1.04.02.03.01 — Inventario de construcciones para la IR sintáctica", "",
          "Generado por `experiments/e1_04_02/ir_inventory.py`. Cuenta en cuántas invocaciones recuperables aparece "
          "cada tipo de nodo de tree-sitter y a qué concepto de la IR se asigna.", ""]  # fmt: skip

    bash = recoverable_bash()
    lines, stats["bash"] = inventory(bash, BASH_MAP)
    md += [f"## Bash (n = {len(bash)} invocaciones recuperables)", "", *lines, ""]
    ops = stats["bash"]["tokens"]
    md += ["**Operadores** (apariciones totales): " + ", ".join(f"`{o}` {ops.get(o, 0)}" for o in BASH_OPERATORS), "",
           "**Profundidad máxima** de nodos con nombre por invocación: "
           + ", ".join(f"{d}: {n}" for d, n in stats["bash"]["max_depth"].items()), ""]  # fmt: skip

    ps = [o for o in ev.read_jsonl(ev.WORK / "pwsh_ts_out.jsonl") if not str(o["id"]).startswith("probe:")]
    lines, stats["powershell"] = inventory(ps, PWSH_MAP)
    md += [f"## PowerShell (tree-sitter-powershell, n = {len(ps)}: 67 scripts + 8 fixtures)", "", *lines, ""]

    # Equivalencia entre plataformas: tree-sitter nativo en Windows GNU frente a Docker Linux.
    md += ["## tree-sitter nativo en Windows GNU frente a Docker Linux", ""]
    for name in ("bash_out", "pwsh_ts_out"):
        win = ev.WORK / f"{name}_windows.jsonl"
        if not win.exists():
            md.append(f"- `{name}`: sin salida nativa de Windows.")
            continue
        a = {r["id"]: strip_volatile(r) for r in ev.read_jsonl(ev.WORK / f"{name}.jsonl")}
        b = {r["id"]: strip_volatile(r) for r in ev.read_jsonl(win)}
        same = sum(a[i] == b.get(i) for i in a)
        stats[f"{name}_windows_identical"] = [same, len(a)]
        md.append(f"- `{name}`: resultado idéntico (sin latencias) en **{same}/{len(a)}** entradas.")
    md.append("")

    for lang in ("bash", "powershell"):
        un = stats[lang]["unmapped"]
        md.append(f"Tipos sin asignar ({lang}): " + (", ".join(f"`{u}`" for u in un) if un else "ninguno") + ".")
    (OUT / "inventory.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (OUT / "inventory.json").write_text(json.dumps(stats, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"-> {OUT / 'inventory.md'}")


if __name__ == "__main__":
    main()
