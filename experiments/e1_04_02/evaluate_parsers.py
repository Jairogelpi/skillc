"""E1.04.02.02 — Orquestación y métricas de la evaluación de parsers.

Pasos (los ejecuta `run_parsers.ps1`):
    prepare  corpus (d41c444) + fixtures -> entradas JSONL para los parsers
    derive   salidas de bash/outer -> payloads Python y scripts PowerShell
    report   todas las salidas -> métricas, fixtures, muestra de revisión manual, summary.md, stats.json

Ningún comando ni payload se ejecuta. CPython `ast` solo construye el árbol.
Uso: .venv/Scripts/python.exe -I experiments/e1_04_02/evaluate_parsers.py <paso>
"""

from __future__ import annotations

import ast
import json
import random
import re
import sys
import time
import warnings
from collections import Counter, defaultdict
from pathlib import Path

EXP = Path(__file__).resolve().parent
ROOT = EXP.parents[1]
WORK = ROOT / "data" / "raw" / "e1_04_02" / "parsers"
CORPUS = ROOT / "data" / "raw" / "e1_04_02" / "commands.jsonl"
FIXTURES = EXP / "fixtures"
RESULTS = EXP / "results" / "parsers"
REVIEW = EXP / "review" / "manual_review.json"
SEED = 20261209

POSIX = {"linux", "windows-git-bash"}
# Procedencia del texto del comando (E1.04.02.01) -> las cuatro categorías acordadas.
COMMAND_PROVENANCE = {
    "structured_field": "recorded",
    "acp_title": "recorded",
    "terminal_echo_reconstructed": "reconstructed",
    "acp_title_single_line": "probable",
    "acp_title_flattened_lossy": "absent",  # texto corrupto: la estructura real no está disponible
    None: "absent",
}
EXECUTED_KINDS = {"inline_c", "stdin_heredoc", "stdin_herestring"}
LOCAL_PATHS = re.compile(r"C:[\\/]+Users[\\/]+[^\\/\s\"']+([\\/]+AppData[\\/]+Local[\\/]+skillc-exp[\\/]+workspace[\\/]+skillc)?",
                         re.IGNORECASE)  # fmt: skip


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def corpus() -> list[dict]:
    rows = read_jsonl(CORPUS)
    for i, row in enumerate(rows):
        row["id"] = f"c{i}"
    return rows


def fixtures(kind: str) -> list[dict]:
    return json.loads((FIXTURES / f"{kind}.json").read_text(encoding="utf-8"))["fixtures"]


def redact(text: str | None) -> str | None:
    return LOCAL_PATHS.sub("<LOCAL>", text) if text else text


# ------------------------------------------------------------------ prepare / derive


def prepare() -> None:
    rows = corpus()
    write_jsonl(WORK / "bash_in.jsonl", [{"id": r["id"], "text": r["command"]} for r in rows
                                         if r["command"] and r["platform"] in POSIX]
                + [{"id": f["id"], "text": f["text"]} for f in fixtures("bash")])  # fmt: skip
    write_jsonl(WORK / "outer_in.jsonl", [{"id": r["id"], "text": r["command"]} for r in rows
                                          if r["command"] and r["platform"] == "windows-powershell"]
                + [{"id": f["id"], "text": f["text"]} for f in fixtures("powershell")])  # fmt: skip
    print("prepare: entradas en", WORK)


def inner_script(argv: list[str] | None) -> str | None:
    """Script de `powershell.exe [-NoProfile] -Command <script>` (un único argumento tras -Command)."""
    if not argv or not argv[0].replace("\\", "/").rsplit("/", 1)[-1].lower().startswith("powershell"):
        return None
    lowered = [a.lower() for a in argv]
    if "-command" not in lowered:
        return None
    rest = argv[lowered.index("-command") + 1:]
    return rest[0] if len(rest) == 1 else None


def derive() -> None:
    payloads = []
    for result in read_jsonl(WORK / "bash_out.jsonl"):
        for k, p in enumerate(result["payloads"]):
            if p["language"] == "python" and p["code"] is not None:
                payloads.append({"id": f"{result['id']}:p{k}", "text": p["code"]})
    probes = json.loads((FIXTURES / "dialect_probes.json").read_text(encoding="utf-8"))
    payloads += [{"id": f"probe:{p['id']}", "text": p["text"]} for p in probes["python"]]
    write_jsonl(WORK / "python_in.jsonl", payloads)
    scripts = [{"id": f"probe:{p['id']}", "text": p["text"]} for p in probes["powershell"]]
    for result in read_jsonl(WORK / "outer_out.jsonl"):
        script = inner_script(result["argv"])
        if script is not None:
            scripts.append({"id": result["id"], "text": script})
    write_jsonl(WORK / "pwsh_in.jsonl", scripts)
    print(f"derive: {len(payloads)} payloads Python, {len(scripts)} scripts PowerShell")


# ------------------------------------------------------------------ utilidades de métricas


def pct(part: float, total: float) -> str:
    return f"{100 * part / total:.1f} %" if total else "—"


def quantiles(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    v = sorted(values)
    q = lambda p: v[min(len(v) - 1, int(round(p * (len(v) - 1))))]  # noqa: E731
    return {"n": len(v), "p50": q(0.5), "p95": q(0.95), "max": v[-1]}


def fmt_q(q: dict, unit: str = "µs") -> str:
    return f"{q['p50']:.0f} / {q['p95']:.0f} / {q['max']:.0f} {unit}" if q.get("n") else "—"


def argv_of(command: dict) -> list:
    words = ([command["name"]] if command["name"] else [None]) + command["args"]
    return [w["value"] if w else None for w in words]


def cpython_parse(code: str) -> dict:
    out = {}
    for label, kwargs in (("py312", {"feature_version": (3, 12)}), ("native", {})):
        start = time.perf_counter_ns()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # SyntaxWarning por escapes inválidos
                tree = ast.parse(code, **kwargs)
            ok, error = True, None
        except (SyntaxError, ValueError) as e:  # ValueError: bytes nulos
            ok, error, tree = False, f"{type(e).__name__}: {e}", None
        out[label] = {"ok": ok, "error": error, "us": (time.perf_counter_ns() - start) / 1000}
        if label == "py312" and tree is not None:
            imports = []
            for stmt in tree.body:
                if isinstance(stmt, ast.Import):
                    imports += [a.name for a in stmt.names]
                elif isinstance(stmt, ast.ImportFrom):
                    imports.append("." * stmt.level + (stmt.module or ""))
            out[label].update(stmts=len(tree.body), imports=imports)
    return out


# ------------------------------------------------------------------ report


def command_provenance(row: dict, bash: dict | None) -> str:
    prov = COMMAND_PROVENANCE[row["command_source"]] if row["command"] else "absent"
    # El parser permite revisar la heurística léxica de d41c444: un título "con pérdida" sin heredoc ni errores
    # era en realidad una línea (p. ej. `<<` dentro de comillas).
    # Solo se rescata si la marca de pérdida vino únicamente de `<<` (no de indentación aplanada `\s{3,}`).
    if row["command_source"] == "acp_title_flattened_lossy" and bash and not re.search(r"\s{3,}", row["command"]):
        h = bash["health"]
        if not h["has_error"] and not h["uncovered_bytes"] and not h["kinds"].get("heredoc_redirect"):
            prov = "probable"
    return prov


def check_bash_fixture(fx: dict, out: dict) -> dict:
    exp = fx["expected"]
    if exp.get("unreliable"):
        h = out["health"]
        flagged = h["has_error"] or h["uncovered_bytes"] > 0 or h["missing_nodes"] > 0
        return {"parser_flags_it": flagged, "pass": flagged}
    got_cmds = [argv_of(c) for c in out["commands"]]
    res = {"commands": got_cmds == exp["commands"]}
    if "heredocs" in exp:
        got = [{"command": i, "delimiter": r["heredoc"]["delimiter"], "quoted": r["heredoc"]["quoted"]}
               for i, c in enumerate(out["commands"]) for r in c["redirects"] if r["heredoc"]]  # fmt: skip
        res["heredocs"] = got == exp["heredocs"]
    if "redirects" in exp:
        ok = True
        for e in exp["redirects"]:
            cands = out["commands"][e["command"]]["redirects"] if e["command"] < len(out["commands"]) else []
            ok &= any(r["op"] == e["op"] and r.get("fd") == e.get("fd")
                      and (r["target"] or {}).get("value") == e["target"] for r in cands)  # fmt: skip
        res["redirects"] = ok
    if "pipeline_members" in exp:
        got = [i for i, c in enumerate(out["commands"]) if "pipeline" in c["context"]]
        res["pipeline_members"] = got == exp["pipeline_members"]
    keys = ("kind", "language", "code", "path", "dynamic")
    norm = lambda p: tuple(p.get(k) for k in keys)  # noqa: E731
    res["payloads"] = sorted(map(norm, out["payloads"])) == sorted(map(norm, exp["payloads"]))
    res["pass"] = all(res.values())
    return res


def report() -> None:  # noqa: PLR0912, PLR0915
    rows = {r["id"]: r for r in corpus()}
    bash_out = {r["id"]: r for r in read_jsonl(WORK / "bash_out.jsonl")}
    outer_out = {r["id"]: r for r in read_jsonl(WORK / "outer_out.jsonl")}
    py_out = {r["id"]: r for r in read_jsonl(WORK / "python_out.jsonl")}
    ts_ps = {r["id"]: r for r in read_jsonl(WORK / "pwsh_ts_out.jsonl")}
    off_ps = {r["id"]: r for r in read_jsonl(WORK / "pwsh_official.jsonl")}
    pwsh_in = {r["id"]: r["text"] for r in read_jsonl(WORK / "pwsh_in.jsonl")}
    stats: dict = {"seed": SEED}
    md: list[str] = ["# E1.04.02.02 — Evaluación de parsers (resultados)", "",
                     "Generado por `experiments/e1_04_02/evaluate_parsers.py` (vía `run_parsers.ps1`).", ""]  # fmt: skip

    # ---------------- bash
    bash_rows = [(rows[i], o) for i, o in bash_out.items() if i in rows]
    for row, out in bash_rows:
        row["provenance"] = command_provenance(row, out)
    groups = defaultdict(list)
    for row, out in bash_rows:
        groups[f"{row['source']} · {row['harness']}"].append((row, out))
    md += ["## 1. tree-sitter-bash sobre el corpus", "",
           "**Recuperable** = procedencia registrada, reconstruida o probable (se excluyen los títulos con pérdida "
           "que el parser confirma como multilínea). *Fallo silencioso* = bytes del comando que ningún nodo cubre "
           "sin que el árbol marque error.", "",
           "| Fuente · harness | Recuperables | Con error | Fallo silencioso | …de ellos: `-` antes de redirección (restaurado) | "
           "Árbol limpio | Correcto tras normalizar | Parse p50/p95/máx | Extracción p50/p95/máx |",
           "| :--- | --: | --: | --: | --: | --: | --: | --: | --: |"]  # fmt: skip
    stats["bash"] = {}
    all_ok = []

    def dash_explained(o: dict) -> bool:
        """El único hueco es el `-` de `python3 - <<` y la extracción lo restauró."""
        restored = any("restored_dash_before_redirect" in c["normalizations"] for c in o["commands"])
        return restored and all(re.search(r"⟦-⟧\s*\d?[<>]", s) for s in o["health"]["uncovered_samples"])

    for name, items in sorted(groups.items()):
        rec = [(r, o) for r, o in items if r["provenance"] != "absent"]
        n = len(rec)
        err = sum(o["health"]["has_error"] for _, o in rec)
        silent = sum(not o["health"]["has_error"] and o["health"]["uncovered_bytes"] > 0 for _, o in rec)
        dash = sum(not o["health"]["has_error"] and o["health"]["uncovered_bytes"] > 0 and dash_explained(o) for _, o in rec)
        clean = n - err - silent
        all_ok += [o for _, o in rec]
        g = {"recoverable": n, "excluded_absent": len(items) - n, "has_error": err, "silent_drop": silent,
             "silent_dash_restored": dash, "clean": clean, "clean_after_normalization": clean + dash,
             "parse_us": quantiles([o["parse_us"] for _, o in rec]),
             "analysis_us": quantiles([o["analysis_us"] for _, o in rec]),
             "by_provenance": dict(Counter(r["provenance"] for r, _ in rec))}  # fmt: skip
        stats["bash"][name] = g
        md.append(f"| {name} | {n} | {err} ({pct(err, n)}) | {silent} ({pct(silent, n)}) | {dash} | {pct(clean, n)} | "
                  f"{pct(clean + dash, n)} | {fmt_q(g['parse_us'])} | {fmt_q(g['analysis_us'])} |")  # fmt: skip
    lossy = [(r, o) for r, o in bash_rows if r["command_source"] == "acp_title_flattened_lossy"]
    rescued = sum(r["provenance"] == "probable" for r, _ in lossy)
    stats["bash_lossy_recheck"] = {"lossy_d41c444": len(lossy), "reclassified_single_line": rescued}
    md += ["", f"Revisión de la heurística de d41c444: de {len(lossy)} títulos 'con pérdida', el parser muestra que "
           f"**{rescued}** no contienen heredoc ni errores (eran de una línea; `<<` estaba dentro de comillas) y se "
           "reclasifican como *probables*.", ""]  # fmt: skip

    # construcciones: frecuencia y tasa de problemas
    kinds_of_interest = ["heredoc_redirect", "file_redirect", "herestring_redirect", "pipeline", "list",
                         "command_substitution", "process_substitution", "subshell", "compound_statement",
                         "for_statement", "while_statement", "if_statement", "case_statement", "function_definition",
                         "variable_assignment", "test_command", "arithmetic_expansion", "ansi_c_string",
                         "negated_command", "c_style_for_statement"]  # fmt: skip
    md += ["### Construcciones (comandos recuperables de todas las fuentes)", "",
           "| Construcción (nodo) | Comandos que la contienen | De ellos con error o fallo silencioso no explicado |",
           "| :--- | --: | --: |"]  # fmt: skip
    stats["bash_constructs"] = {}
    for kind in kinds_of_interest:
        having = [o for o in all_ok if o["health"]["kinds"].get(kind)]
        bad = sum(o["health"]["has_error"] or (o["health"]["uncovered_bytes"] > 0 and not dash_explained(o))
                  for o in having)  # fmt: skip
        stats["bash_constructs"][kind] = {"commands": len(having), "problematic": bad}
        md.append(f"| `{kind}` | {len(having)} ({pct(len(having), len(all_ok))}) | {bad} ({pct(bad, len(having))}) |")

    simple = [c for o in all_ok for c in o["commands"]]
    static_name = sum(c["name"] is not None and c["name"]["value"] is not None for c in simple)
    static_all = sum(all(v is not None for v in argv_of(c)) for c in simple)
    reattached = sum(any(r["reattached"] for r in c["redirects"]) for c in simple)
    # Precedencia: en bash `&&`/`||` ligan menos que `|`, así que una `list` nunca es hija directa de una
    # `pipeline` (salvo dentro de `( )`/`{ }`, que aparecen en el contexto). Si lo es, tree-sitter agrupó mal.
    def misgrouped(o: dict) -> bool:
        return any(a == "pipeline" and b == "list" for c in o["commands"] for a, b in zip(c["context"], c["context"][1:]))

    precedence_bad = sum(map(misgrouped, all_ok))
    # OpenHands envía teclas al terminal (`C-c` = Ctrl-C) por el mismo canal que los comandos.
    keystrokes = sum(bool(re.fullmatch(r"C-[a-z]", (o["commands"][0]["name"] or {}).get("raw", "")))
                     for o in all_ok if len(o["commands"]) == 1)  # fmt: skip
    samples = Counter(s.split("⟦")[1].split("⟧")[0] for o in all_ok for s in o["health"]["uncovered_samples"])
    stats["bash_simple_commands"] = {"total": len(simple), "static_name": static_name, "static_argv": static_all,
                                     "redirect_reattached": reattached, "uncovered_tokens": samples.most_common(10),
                                     "precedence_misgrouped": precedence_bad, "keystrokes": keystrokes,
                                     "effective_programs": Counter(c["effective_program"] for c in simple).most_common(30)}  # fmt: skip
    md += ["", f"Comandos simples extraídos: **{len(simple)}**. Nombre de programa estático: {pct(static_name, len(simple))}; "
           f"argv completamente estático: {pct(static_all, len(simple))}. Redirecciones reasignadas al último comando "
           f"de una lista/tubería: {reattached}. Tokens no cubiertos más frecuentes: "
           + ", ".join(f"`{t}` ×{c}" for t, c in samples.most_common(6)) + ".", "",
           f"**Precedencia mal agrupada** (una `list` como hija directa de una `pipeline`: tree-sitter lee "
           f"`a && b 2>&1 | c` como `(a && b 2>&1) | c`): **{precedence_bad}** invocaciones "
           f"({pct(precedence_bad, len(all_ok))}). Ni `has_error` ni la cobertura lo detectan. "
           f"**Teclas, no comandos** (`C-c` = Ctrl-C de OpenHands): {keystrokes}.", ""]  # fmt: skip

    # ---------------- payloads
    by_unit = defaultdict(list)
    for row, out in bash_rows:
        by_unit[(row["source"], row["unit"])].append((row, out))
    payload_rows = []
    writes = Counter()  # (trial, script) -> nº de escrituras (H7: reescrituras = desarrollo iterativo)
    runs = Counter()  # (trial, script) -> nº de ejecuciones enlazadas (H7: reutilización)
    for unit_key, items in by_unit.items():
        written: dict[str, dict] = {}
        for row, out in items:  # orden cronológico dentro de cada trial/ejecución
            for k, p in enumerate(out["payloads"]):
                pid = f"{row['id']}:p{k}"
                prov_cmd = row["provenance"]
                rec = {"id": pid, "command_id": row["id"], "harness": row["harness"], "source": row["source"],
                       "kind": p["kind"], "language": p["language"], "dynamic": p["dynamic"], "path": p["path"],
                       "command_provenance": prov_cmd, "link": None}  # fmt: skip
                if p["code"] is not None:
                    rec["content_provenance"] = prov_cmd
                    rec["code_len"] = len(p["code"])
                elif p["kind"] == "script_ref" and p["path"]:
                    target = written.get(p["path"]) or written.get(Path(p["path"]).name)
                    if target:  # contenido escrito antes en el mismo trial: enlazado, pero pudo cambiar
                        rec.update(link=target["id"], content_provenance="probable")
                        runs[(unit_key, Path(target["path"]).name)] += 1
                    else:
                        rec["content_provenance"] = "absent"
                else:
                    rec["content_provenance"] = "absent"
                if prov_cmd == "absent":
                    rec["content_provenance"] = "absent"
                if p["kind"] == "file_write" and p["path"]:
                    written[p["path"]] = written[Path(p["path"]).name] = rec
                    if p["language"] == "python":
                        writes[(unit_key, Path(p["path"]).name)] += 1
                rec["status"] = row["status"]
                rec["output_syntax_error"] = (
                    bool(re.search(r"\b(SyntaxError|IndentationError|TabError)\b", row.get("output") or ""))
                    if row.get("output") else None)  # fmt: skip
                payload_rows.append(rec)
    md += ["## 2. Payloads (código de otro lenguaje dentro de los comandos)", "",
           "| Tipo | Lenguaje | Total | Registrado | Reconstruido | Probable | Ausente | Dinámico |",
           "| :--- | :--- | --: | --: | --: | --: | --: | --: |"]  # fmt: skip
    table = defaultdict(Counter)
    for p in payload_rows:
        key = (p["kind"], p["language"])
        table[key]["total"] += 1
        table[key][p["content_provenance"]] += 1
        table[key]["dynamic"] += p["dynamic"]
    stats["payloads"] = {f"{k}|{l}": dict(v) for (k, l), v in table.items()}
    for (kind, lang), c in sorted(table.items(), key=lambda kv: -kv[1]["total"]):
        md.append(f"| `{kind}` | {lang} | {c['total']} | {c['recorded']} | {c['reconstructed']} | {c['probable']} | "
                  f"{c['absent']} | {c['dynamic']} |")  # fmt: skip
    py_payloads = [p for p in payload_rows if p["language"] == "python"]
    linked = sum(p["link"] is not None for p in py_payloads)
    refs = sum(p["kind"] == "script_ref" for p in py_payloads)
    md += ["", f"Referencias a scripts Python: {refs}; con contenido enlazable a un `cat > x.py` previo del mismo trial: "
           f"**{linked}** ({pct(linked, refs)}). El resto ejecuta código que la traza no conserva.", ""]  # fmt: skip
    stats["python_script_refs"] = {"total": refs, "linked": linked}
    scripts = set(writes)
    h7 = {"scripts_written": len(scripts), "trials_with_scripts": len({u for u, _ in scripts}),
          "executed_at_least_once": sum(runs[s] >= 1 for s in scripts),
          "executed_2plus": sum(runs[s] >= 2 for s in scripts), "rewritten_2plus": sum(writes[s] >= 2 for s in scripts),
          "max_executions": max((runs[s] for s in scripts), default=0)}  # fmt: skip
    stats["h7_script_reuse"] = h7
    md += [f"**Evidencia para H7** (programas generados por el agente): {h7['scripts_written']} scripts Python escritos con "
           f"`cat > x.py` en {h7['trials_with_scripts']} trials; ejecutados al menos una vez: {h7['executed_at_least_once']}; "
           f"ejecutados 2 o más veces en el mismo trial: **{h7['executed_2plus']}**; reescritos 2 o más veces: "
           f"**{h7['rewritten_2plus']}** (máximo de ejecuciones de un script: {h7['max_executions']}). Solo cuenta escrituras "
           "por shell; las hechas con herramientas de edición no se ven aquí.", ""]  # fmt: skip

    # ---------------- frontends de Python
    py_in = {r["id"]: r["text"] for r in read_jsonl(WORK / "python_in.jsonl")}
    meta = {p["id"]: p for p in payload_rows}
    fr = {"cpython_312": [], "cpython_native": [], "rustpython": [], "ruff": [], "ruff_py312": []}
    lat = defaultdict(list)
    agree = Counter()
    struct_agree = Counter()
    disagreements = []
    not_parsing = []
    cross = Counter()
    for pid, code in py_in.items():
        if pid not in meta or meta[pid]["content_provenance"] == "absent":
            continue
        cp = cpython_parse(code)
        rp, rf = py_out[pid]["rustpython"], py_out[pid]["ruff"]
        ok = {"cpython_312": cp["py312"]["ok"], "cpython_native": cp["native"]["ok"], "rustpython": rp["ok"],
              "ruff": rf["ok"], "ruff_py312": rf["ok_py312"]}  # fmt: skip
        for k, v in ok.items():
            fr[k].append(v)
        lat["cpython"].append(cp["py312"]["us"])
        lat["rustpython"].append(rp["us"])
        lat["ruff"].append(rf["us"])
        ref = ok["cpython_312"]
        for k in ("rustpython", "ruff", "ruff_py312"):
            agree[(k, ok[k] == ref)] += 1
            if ok[k] != ref:
                disagreements.append({"id": pid, "parser": k, "cpython_ok": ref,
                                      "error": (rp if k == "rustpython" else rf).get("error") or rf.get("unsupported"),
                                      "cpython_error": cp["py312"]["error"], "code_head": code[:160]})  # fmt: skip
        if ref and rp["ok"] and rf["ok"]:
            for k, r in (("rustpython", rp), ("ruff", rf)):
                struct_agree[(k, r["stmts"] == cp["py312"]["stmts"] and r["imports"] == cp["py312"]["imports"])] += 1
        if meta[pid]["kind"] in EXECUTED_KINDS and meta[pid]["output_syntax_error"] is not None:
            cross[(ref, not meta[pid]["output_syntax_error"])] += 1
        if not ref:
            m = meta[pid]
            not_parsing.append({"id": pid, "harness": m["harness"], "provenance": m["content_provenance"],
                                "kind": m["kind"], "status": m["status"], "output_syntax_error": m["output_syntax_error"],
                                "error": cp["py312"]["error"]})  # fmt: skip
    n_py = len(fr["cpython_312"])
    md += ["## 3. Frontends de Python (payloads con contenido disponible)", "",
           f"Referencia: CPython `ast` con `feature_version=(3, 12)` (SkillsBench usa Python 3.12). n = {n_py}.", "",
           "| Frontend | Parsea | Coincide con CPython 3.12 | Estructura igual* | Latencia p50/p95/máx |",
           "| :--- | --: | --: | --: | --: |"]  # fmt: skip
    rows_fe = [("CPython ast 3.12", "cpython_312", "cpython", None), ("CPython ast nativo (3.14)", "cpython_native", None, None),
               ("rustpython-parser 0.4", "rustpython", "rustpython", "rustpython"), ("ruff_python_parser 0.0.23", "ruff", "ruff", "ruff"),
               ("ruff, objetivo 3.12", "ruff_py312", None, None)]  # fmt: skip
    stats["python_frontends"] = {}
    for label, key, latkey, skey in rows_fe:
        okc = sum(fr[key])
        ag = agree.get((key, True), n_py if key.startswith("cpython") else 0)
        sa = f"{struct_agree[(skey, True)]}/{struct_agree[(skey, True)] + struct_agree[(skey, False)]}" if skey else "—"
        q = quantiles(lat[latkey]) if latkey else {}
        stats["python_frontends"][key] = {"ok": okc, "n": n_py, "agree_cpython312": ag, "latency_us": q, "structure": sa}
        md.append(f"| {label} | {okc} ({pct(okc, n_py)}) | {pct(ag, n_py) if not key.startswith('cpython') else '—'} | "
                  f"{sa} | {fmt_q(q)} |")  # fmt: skip
    md += ["", "\\* Mismo número de sentencias de nivel superior y mismos módulos importados que CPython, entre los "
           "payloads que los tres parsean.", "",
           "Latencias de rustpython y ruff medidas en Linux (Docker sobre WSL2, compilación release); CPython en "
           "Windows (proceso de Python 3.14).", ""]  # fmt: skip
    win_path = WORK / "python_out_windows.jsonl"
    if win_path.exists():
        win = {r["id"]: r for r in read_jsonl(win_path)}
        ids = [i for i in py_in if i in meta and meta[i]["content_provenance"] != "absent" and i in win]
        same = sum(win[i]["rustpython"]["ok"] == py_out[i]["rustpython"]["ok"] and win[i]["ruff"]["ok"] == py_out[i]["ruff"]["ok"]
                   for i in ids)  # fmt: skip
        qr = quantiles([win[i]["rustpython"]["us"] for i in ids])
        qf = quantiles([win[i]["ruff"]["us"] for i in ids])
        stats["python_windows_native"] = {"n": len(ids), "same_results_as_linux": same, "rustpython_us": qr, "ruff_us": qf}
        md += [f"**Windows GNU nativo** (n = {len(ids)}): mismos resultados que en Linux en {same}/{len(ids)}; latencia "
               f"p50/p95/máx rustpython {fmt_q(qr)}, ruff {fmt_q(qf)}.", ""]  # fmt: skip
    stats["python_disagreements"] = disagreements[:40]
    stats["python_runtime_crosscheck"] = {f"ast_ok={a}|runtime_no_syntax_error={b}": c for (a, b), c in cross.items()}
    md += ["**Contraste con la ejecución real** (payloads ejecutados con salida registrada): ¿parsea CPython ⇔ la "
           "salida no contiene `SyntaxError`?", "",
           "| | Salida sin SyntaxError | Salida con SyntaxError |", "| :--- | --: | --: |",
           f"| CPython parsea | {cross[(True, True)]} | {cross[(True, False)]} |",
           f"| CPython no parsea | {cross[(False, True)]} | {cross[(False, False)]} |", "",
           "Payloads que CPython no parsea (todos; la causa se analiza en el informe):", "",
           "| Payload | Harness | Procedencia | Tipo | Estado de la llamada | SyntaxError en la salida | Error de CPython |",
           "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]  # fmt: skip
    for x in not_parsing:
        md.append(f"| `{x['id']}` | {x['harness']} | {x['provenance']} | {x['kind']} | {x['status']} | "
                  f"{x['output_syntax_error']} | {str(x['error'])[:70]} |")  # fmt: skip
    md.append("")
    stats["python_not_parsing"] = not_parsing
    if disagreements:
        md += ["Desacuerdos con CPython (primeros):", ""]
        for d in disagreements[:8]:
            md.append(f"- `{d['id']}` {d['parser']} (CPython ok={d['cpython_ok']}): {str(d['error'])[:150]}")
        md.append("")

    # ---------------- PowerShell
    outer_rows = [(rows[i], o) for i, o in outer_out.items() if i in rows]
    n_o = len(outer_rows)
    shape = sum(inner_script(o["argv"]) is not None for _, o in outer_rows)
    rt1 = sum(o["roundtrip_exact_shlex1"] for _, o in outer_rows)
    rt2 = sum(o["roundtrip_exact_shlex2"] for _, o in outer_rows)
    agree12 = sum(o["split_agree_v1_v2"] for _, o in outer_rows)
    stats["outer"] = {"n": n_o, "powershell_command_shape": shape, "roundtrip_shlex1": rt1, "roundtrip_shlex2": rt2,
                      "split_agree_v1_v2": agree12}  # fmt: skip
    md += ["## 4. Codex en Windows: capa externa y PowerShell", "",
           f"Capa externa (n = {n_o}): `shlex::split` produce `[powershell.exe, (-NoProfile), -Command, script]` en "
           f"**{shape}/{n_o}**. Ida y vuelta exacta `try_join(split(x)) == x`: shlex 1.3 **{rt1}/{n_o}**, "
           f"shlex 2.0 **{rt2}/{n_o}** (split idéntico en ambas: {agree12}/{n_o}).", ""]  # fmt: skip
    ps_ids = [i for i in off_ps if i in rows]
    off_err = sum(off_ps[i]["error_count"] > 0 for i in ps_ids)
    ts_err = sum(ts_ps[i]["health"]["has_error"] for i in ps_ids)
    ts_silent = sum(not ts_ps[i]["health"]["has_error"] and ts_ps[i]["health"]["uncovered_bytes"] > 0 for i in ps_ids)
    names_agree = sum([c["name"] for c in off_ps[i]["commands"]] == ts_ps[i]["commands"] for i in ps_ids)
    dyn_names = sum(c["name"] is None for i in ps_ids for c in off_ps[i]["commands"])
    dotnet = sum(len(off_ps[i]["static_dotnet_calls"]) for i in ps_ids)
    stats["powershell"] = {"n": len(ps_ids), "official_errors": off_err, "official_version": off_ps[ps_ids[0]]["ps_version"] if ps_ids else None,
                           "ts_has_error": ts_err, "ts_silent": ts_silent, "command_names_agree": names_agree,
                           "dynamic_command_names": dyn_names, "static_dotnet_calls": dotnet,
                           "official_us": quantiles([off_ps[i]["parse_us"] for i in ps_ids]),
                           "ts_us": quantiles([ts_ps[i]["parse_us"] for i in ps_ids]),
                           "commands": Counter(c["name"] for i in ps_ids for c in off_ps[i]["commands"]).most_common(20)}  # fmt: skip
    md += ["| Parser | Scripts | Con error | Fallo silencioso | Latencia p50/p95/máx |", "| :--- | --: | --: | --: | --: |",
           f"| Oficial (`Parser.ParseInput`, Windows PowerShell {stats['powershell']['official_version']}) | {len(ps_ids)} | "
           f"{off_err} | — (referencia) | {fmt_q(stats['powershell']['official_us'])} |",
           f"| tree-sitter-powershell 0.26.6 | {len(ps_ids)} | {ts_err} | {ts_silent} | {fmt_q(stats['powershell']['ts_us'])} |",
           "", f"Secuencia de nombres de comando idéntica entre ambos: **{names_agree}/{len(ps_ids)}**. Nombres de comando "
           f"dinámicos: {dyn_names}. Llamadas estáticas a .NET (`[Tipo]::Metodo`, efectos que no pasan por cmdlets): {dotnet}. "
           "Comandos más frecuentes (parser oficial): " + ", ".join(f"`{n}` {c}" for n, c in stats["powershell"]["commands"][:10]) + ".", ""]  # fmt: skip
    ps_disagree = [{"id": i, "official": [c["name"] for c in off_ps[i]["commands"]], "tree_sitter": ts_ps[i]["commands"],
                    "script": redact(pwsh_in[i])[:200]} for i in ps_ids
                   if [c["name"] for c in off_ps[i]["commands"]] != ts_ps[i]["commands"]]  # fmt: skip
    stats["powershell_disagreements"] = ps_disagree
    for d in ps_disagree[:6]:
        md.append(f"- `{d['id']}` oficial={d['official']} tree-sitter={d['tree_sitter']} — `{d['script'][:120]}`")
    md.append("")

    # ---------------- sondas de dialecto (sintéticas)
    probes = json.loads((FIXTURES / "dialect_probes.json").read_text(encoding="utf-8"))
    md += ["### Sondas de dialecto (sintéticas, fuera de las métricas del corpus)", "",
           "| Sonda Python | Válida desde | CPython 3.12 | CPython 3.14 | rustpython 0.4 | ruff (sintaxis) | ruff objetivo 3.12 |",
           "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |"]  # fmt: skip
    mark = lambda b: "acepta" if b else "rechaza"  # noqa: E731
    stats["dialect_probes"] = {}
    for p in probes["python"]:
        cp = cpython_parse(p["text"])
        o = py_out[f"probe:{p['id']}"]
        r = {"cpython312": cp["py312"]["ok"], "cpython314": cp["native"]["ok"], "rustpython": o["rustpython"]["ok"],
             "ruff": o["ruff"]["ok"], "ruff_py312": o["ruff"]["ok_py312"]}  # fmt: skip
        stats["dialect_probes"][p["id"]] = r
        md.append(f"| `{p['id']}` | {p['valid_from']} | " + " | ".join(mark(v) for v in r.values()) + " |")
    md += ["", "| Sonda PowerShell | Válida desde | Oficial 5.1 | tree-sitter-powershell | Comandos (oficial) |",
           "| :--- | :--- | :--- | :--- | :--- |"]  # fmt: skip
    for p in probes["powershell"]:
        off, ts = off_ps[f"probe:{p['id']}"], ts_ps[f"probe:{p['id']}"]
        r = {"official_ok": off["error_count"] == 0, "ts_ok": not ts["health"]["has_error"],
             "commands": [c["name"] for c in off["commands"]], "dotnet": off["static_dotnet_calls"]}  # fmt: skip
        stats["dialect_probes"][p["id"]] = r
        extra = f" · .NET: {r['dotnet']}" if r["dotnet"] else ""
        md.append(f"| `{p['id']}` | {p['valid_from']} | {mark(r['official_ok'])} | {mark(r['ts_ok'])} | {r['commands']}{extra} |")
    md.append("")

    # ---------------- fixtures
    md += ["## 5. Fixtures (comandos reales con resultado esperado escrito a mano)", "",
           "| Fixture | Resultado | Detalle |", "| :--- | :--- | :--- |"]  # fmt: skip
    stats["fixtures"] = {}
    for fx in fixtures("bash"):
        res = check_bash_fixture(fx, bash_out[fx["id"]])
        stats["fixtures"][fx["id"]] = res
        detail = ", ".join(f"{k}={'✔' if v else '✘'}" for k, v in res.items() if k != "pass")
        md.append(f"| {fx['id']} | {'✔' if res['pass'] else '✘'} | {detail} |")
    for fx in fixtures("powershell"):
        o = outer_out[fx["id"]]
        script = inner_script(o["argv"])
        res = {"argv": o["argv"] == fx["expected"]["argv"], "roundtrip": o["roundtrip_exact_shlex1"] or o["roundtrip_exact_shlex2"]}
        off = off_ps.get(fx["id"])
        ts = ts_ps.get(fx["id"])
        res["official_commands"] = bool(off) and [c["name"] for c in off["commands"]] == fx["expected"]["commands"] and off["error_count"] == 0
        res["ts_commands"] = bool(ts) and ts["commands"] == fx["expected"]["commands"] and not ts["health"]["has_error"]
        res["pass"] = all(res.values()) and script is not None
        stats["fixtures"][fx["id"]] = res
        detail = ", ".join(f"{k}={'✔' if v else '✘'}" for k, v in res.items() if k != "pass")
        md.append(f"| {fx['id']} | {'✔' if res['pass'] else '✘'} | {detail} |")
    md.append("")

    # ---------------- revisión manual estratificada
    rng = random.Random(SEED)
    strata = defaultdict(list)
    for row, out in bash_rows:
        if row["provenance"] == "absent":
            continue
        k = out["health"]["kinds"]
        h = out["health"]
        cat = ("problem" if h["has_error"] or h["uncovered_bytes"] else "heredoc" if k.get("heredoc_redirect")
               else "python_c" if any(p["kind"] == "inline_c" for p in out["payloads"])
               else "compound" if k.get("pipeline") or k.get("list") or k.get("for_statement") else "simple")  # fmt: skip
        strata[(row["harness"] if row["source"] == "skillsbench_v2" else f"{row['harness']}-propio", cat)].append((row, out))
    sample = []
    for key in sorted(strata):
        for row, out in rng.sample(strata[key], min(3, len(strata[key]))):
            sample.append({"id": row["id"], "stratum": "/".join(key), "provenance": row["provenance"],
                           "text": redact(row["command"])[:700],
                           "commands": [argv_of(c) for c in out["commands"]][:12],
                           "heredocs": [(i, r["heredoc"]["delimiter"], r["reattached"]) for i, c in enumerate(out["commands"])
                                        for r in c["redirects"] if r["heredoc"]],
                           "payloads": [{k: (v[:120] if isinstance(v, str) else v) for k, v in p.items()} for p in out["payloads"]],
                           "health": {k: out["health"][k] for k in ("has_error", "uncovered_bytes", "uncovered_samples")}})  # fmt: skip
    for i in rng.sample(ps_ids, min(10, len(ps_ids))):
        sample.append({"id": i, "stratum": "codex-windows/powershell", "provenance": "recorded",
                       "text": redact(rows[i]["command"])[:500], "script": redact(pwsh_in[i])[:500],
                       "official": [c["name"] for c in off_ps[i]["commands"]], "tree_sitter": ts_ps[i]["commands"],
                       "official_errors": off_ps[i]["error_count"]})  # fmt: skip
    write_jsonl(WORK / "review_sample.jsonl", sample)
    if REVIEW.exists():
        verdicts = json.loads(REVIEW.read_text(encoding="utf-8"))["items"]
        vs = Counter()
        by_stratum = defaultdict(Counter)
        for item in verdicts:
            vs[item["verdict"]] += 1
            by_stratum[item["stratum"].split("/")[-1]][item["verdict"]] += 1
        stats["manual_review"] = {"n": len(verdicts), "verdicts": dict(vs), "by_category": {k: dict(v) for k, v in by_stratum.items()}}
        md += ["## 6. Revisión manual estratificada", "",
               f"n = {len(verdicts)} (semilla {SEED}; hasta 3 por estrato harness × categoría, más 10 scripts PowerShell). "
               f"Veredictos: " + ", ".join(f"{k} {v}" for k, v in vs.items()) + ". Detalle en `review/manual_review.json`.", "",
               "| Categoría | " + " | ".join(sorted(vs)) + " |", "| :--- |" + " --: |" * len(vs)]  # fmt: skip
        for cat, c in sorted(by_stratum.items()):
            md.append(f"| {cat} | " + " | ".join(str(c.get(v, 0)) for v in sorted(vs)) + " |")
        md.append("")
    else:
        md += ["## 6. Revisión manual", "", f"Muestra de {len(sample)} elementos en `{(WORK / 'review_sample.jsonl').relative_to(ROOT)}` "
               "pendiente de revisar.", ""]  # fmt: skip

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    (RESULTS / "summary.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    {"prepare": prepare, "derive": derive, "report": report}[sys.argv[1]]()
