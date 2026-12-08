"""E1.C1.02 — Recupera de las trazas los programas que resolvieron `energy-market-pricing`.

Recorre en orden la trayectoria ACP de cada trial y mantiene el **estado de los ficheros** que el agente escribe:

- por el shell (`cat > x.py <<EOF`): payloads de E1.04.02 (`bash_out.jsonl`), sin parsing nuevo;
- por la herramienta de edición, que E1.04.02 no veía:
  - Claude Code `Write` (contenido completo) y `Edit` (sustitución `oldText` → `newText`);
  - OpenHands `file_editor` (bloques numerados `+N|`/` N|`/`-N|` antes y después de cada cambio).

Las ejecuciones son `python3 - <<EOF`, `python3 -c` y `python3 x.py`. Esta última se enlaza al estado del fichero en
ese instante. Claude Code no registra el comando que ejecuta (solo una descripción): sus ejecuciones son
**no observables** y su programa final se elige entre los ficheros escritos.

**Programa final**:
1. la última ejecución (o fichero, si la ejecución no es observable) que escribe `report.json` y llama a un
   resolutor; si no la hay, la última que escribe `report.json`;
2. más los módulos locales que importa (AST);
3. más los scripts que producen los ficheros intermedios que lee (p. ej. un `.pkl`), inferidos por el nombre.

**Procedencia del código**, de más a menos fiable:
- `recorded`: texto literal de la traza;
- `reconstructed`: resultado de aplicar parches de la traza, comprobando cada línea de contexto;
- `probable`: enlace por nombre de fichero entre una escritura y una ejecución;
- `unrecoverable`: un parche no se pudo verificar o falta la versión anterior.

Se registra también qué habilidades cargó cada agente según el formato de cada harness. Estar en la condición «con
habilidades» no implica haberlas leído.

Entradas (no versionadas): data/raw/e1_04_02/{commands.jsonl, parsers/bash_out.jsonl}, data/raw/skillsbench/...
Salidas:
- data/raw/e1_c1/programs/<trial>/<fichero> (no versionado: código de trazas de terceros);
- experiments/e1_c1/results/programs.json (índice versionado: metadatos y SHA-256, sin código).
Uso: .venv/Scripts/python.exe -I experiments/e1_c1/extract_programs.py
No ejecuta nada de las trazas.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "experiments" / "e1_04_02"))  # código propio del experimento anterior
import evaluate_parsers as ev  # noqa: E402

TASK = "energy-market-pricing"
SUBMISSIONS = ROOT / "data" / "raw" / "skillsbench" / "submissions" / "skillsbench" / "v1.1"
PROGRAMS = ROOT / "data" / "raw" / "e1_c1" / "programs"
INDEX = Path(__file__).resolve().parent / "results" / "programs.json"
REPORT = "report.json"  # el efecto que pide task.md
MENTIONS_REPORT = re.compile(re.escape(REPORT))
# Escribe (no solo lee): json.dump, write_text o un open en modo escritura.
WRITES = re.compile(r"json\.dump\(|write_text\(|open\([^)]*['\"]w['\"]")
WRITES_DATA = re.compile(r"json\.dump\(|write_text\(|open\([^)]*['\"]wb?['\"]|pickle\.dump|np\.save")
# Llama a un resolutor de optimización (librerías genéricas, no conocimiento del dominio).
SOLVES = re.compile(r"cvxpy|linprog|scipy\.optimize|pyomo|pulp|highspy|\.solve\(")
EXECUTED = {"inline_c", "stdin_heredoc", "stdin_herestring"}
DATA_FILE = re.compile(r"['\"]([\w./-]+\.(?:pkl|pickle|npz|npy|json|csv))['\"]")
INPUTS = {"network.json", REPORT}  # la entrada y la salida de la tarea no son ficheros intermedios
# Formatos de carga de habilidades de cada harness (no del dominio).
SKILL_LOADS = [
    re.compile(r"Launching skill: ([\w-]+)"),  # Claude Code (herramienta Skill)
    re.compile(r"Skill \*\*([\w-]+)\*\* activated"),  # Gemini CLI (activate_skill)
    re.compile(r"\[skill: ([\w-]+)\]"),  # OpenHands (invoke_skill)
    re.compile(r"skills/([\w-]+)/SKILL\.md"),  # lectura directa del fichero (cat/sed), cualquier harness
]
LOSSY_PY_WRITE = re.compile(r"(?:cat|tee)\s*>{1,2}\s*\S+\.py\b")
OH_LINE = re.compile(r"^([ +-])(\d+)\|(.*)$")
RANK = {"recorded": 0, "reconstructed": 1, "probable": 2, "unrecoverable": 3}


def worst(*provs: str) -> str:
    return max(provs, key=lambda p: RANK.get(p, 3))


def trial_dirs() -> dict[str, Path]:
    return {r.parent.name: r.parent for r in SUBMISSIONS.glob(f"*/*/{TASK}*/result.json")}


def trial_metadata(path: Path) -> dict:
    r = json.loads((path / "result.json").read_text(encoding="utf-8"))
    return {
        "configuration": path.parts[-3],
        "skills": "with-skills" in path.parts[-3],
        "model": r.get("model"),
        "reward": (r.get("rewards") or {}).get("reward"),
        "tool_calls": r.get("n_tool_calls"),
        "agent_seconds": (r.get("timing") or {}).get("agent_execution"),
    }


# ------------------------------------------------------------------ edición por herramienta


def openhands_edits(text: str) -> list[tuple[list, list]] | None:
    """Bloques (antes, después) de un resultado de `file_editor`; cada línea es (marca, número, texto)."""
    edits = []
    for block in re.findall(r"\[begin of edit \d+ / \d+\]\n(.*?)\[end of edit", text, re.S):
        before, sep, after = block.partition("(content after edit)\n")
        if not sep or not before.startswith("(content before edit)\n"):
            return None
        parse = [OH_LINE.match(x) for x in before.split("\n", 1)[1].splitlines()], \
                [OH_LINE.match(x) for x in after.splitlines()]  # fmt: skip
        if not all(all(parse[i]) for i in (0, 1)):
            return None
        edits.append(tuple([(m[1], int(m[2]), m[3]) for m in side] for side in parse))
    return edits or None


def apply_openhands(old: str | None, edits: list[tuple[list, list]]) -> str | None:
    """Aplica los bloques comprobando que cada línea «antes» coincide con el fichero conocido.

    En un resultado con varios cambios, los números de «antes» se refieren al fichero **original** y los de
    «después» al final (observado en la traza): se aplican de abajo arriba sobre el original. Una creación es un
    bloque cuyo «antes» es una única línea vacía. Si no se conoce la versión anterior o una línea no coincide,
    devuelve None (no se inventa contenido).
    """
    if old is None:
        if len(edits) == 1 and len(edits[0][0]) == 1 and edits[0][0][0][2] == "":
            old = ""
        else:
            return None
    lines = old.split("\n")
    for before, after in sorted(edits, key=lambda e: -e[0][0][1]):
        nums = [n for _, n, _ in before]
        if nums != list(range(nums[0], nums[0] + len(nums))):
            return None
        if any(n - 1 >= len(lines) or lines[n - 1] != t for _, n, t in before):
            return None
        lines[nums[0] - 1 : nums[-1]] = [t for _, _, t in after]
    return "\n".join(lines)


def tool_writes(event: dict, harness: str) -> list[dict]:
    """Escrituras de fichero de un evento `edit` completado: [{path, code, provenance, how}]."""
    if event.get("status") != "completed":
        return []
    out = []
    for c in event.get("content") or []:
        if c.get("type") == "diff":  # Claude Code: un Edit puede traer la misma sustitución con distinto contexto
            if out and out[-1]["how"] == "diff" and out[-1]["path"] == c["path"] and c.get("oldText") is not None:
                out[-1]["variants"].append((c["oldText"], c.get("newText")))
            else:
                out.append({"path": c["path"], "how": "diff", "variants": [(c.get("oldText"), c.get("newText"))]})
        elif harness == "openhands":
            text = (c.get("content") or {}).get("text") or ""
            m = re.search(r"\[File (\S+) edited with \d+ changes", text)
            if m:
                out.append({"path": m[1], "edits": openhands_edits(text), "how": "file_editor"})
    return out


# ------------------------------------------------------------------ programa final


def local_imports(code: str, files: dict) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return []
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.add(node.module.split(".")[0])
    return sorted(f"{n}.py" for n in names if f"{n}.py" in files)


def bundle(entry: dict, files: dict) -> list[dict]:
    """El programa final con sus módulos locales y los productores de sus ficheros intermedios."""
    parts = [{"name": entry["name"], "role": "entry", "code": entry["code"], "provenance": entry["provenance"]}]
    seen = {entry["name"]}
    resolved: set[str] = set()
    queue = [entry["code"]]
    while queue:
        code = queue.pop()
        for mod in local_imports(code, files):
            if mod not in seen and files[mod]["code"] is not None:
                seen.add(mod)
                parts.append({"name": mod, "role": "module", **{k: files[mod][k] for k in ("code", "provenance")}})
                queue.append(files[mod]["code"])
        for data in {Path(d).name for d in DATA_FILE.findall(code)} - INPUTS - resolved:
            resolved.add(data)  # cada fichero intermedio tiene un solo productor: el último en escribirse
            producers = [n for n, f in files.items() if n not in seen and f["code"] and data in f["code"]
                         and WRITES_DATA.search(f["code"])]  # fmt: skip
            if producers:
                n = max(producers, key=lambda n: files[n]["order"])
                seen.add(n)
                parts.append({"name": n, "role": f"produces {data}", "code": files[n]["code"],
                              "provenance": worst(files[n]["provenance"], "probable")})  # fmt: skip
                queue.append(files[n]["code"])
    return parts


def writes_report(code: str) -> bool:
    return bool(MENTIONS_REPORT.search(code) and WRITES.search(code))


# ------------------------------------------------------------------ recorrido de un trial


def walk(unit: str, path: Path, harness: str, rows: list[dict], bash: dict) -> dict:
    files: dict[str, dict] = {}  # nombre -> {code, provenance, order, writes, via}
    executions = []  # {code, name, provenance, kind, snapshot, status}
    skills: Counter = Counter()
    stats = Counter()
    order = 0
    row_iter = iter(rows)

    def write(name: str, code: str | None, prov: str, via: str) -> None:
        nonlocal order
        order += 1
        prev = files.get(name, {})
        files[name] = {"code": code, "provenance": prov, "order": order, "writes": prev.get("writes", 0) + 1,
                       "via": via}  # fmt: skip

    for line in (path / "trajectory" / "acp_trajectory.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("type") != "tool_call":
            continue
        blob = json.dumps(event, ensure_ascii=False)
        for pat in SKILL_LOADS:
            skills.update(set(pat.findall(blob)))
        if event.get("kind") == "read" and "SKILL.md" in (event.get("title") or ""):
            stats["skill_reads_unattributed" if event.get("status") == "completed" else "skill_reads_failed"] += 1
        if event.get("kind") == "edit":
            stats["edit_events"] += 1
            for w in tool_writes(event, harness):
                name, prev = Path(w["path"]).name, files.get(Path(w["path"]).name)
                prev_code = prev["code"] if prev else None
                if w["how"] == "diff" and w["variants"][0][0] is None:
                    write(name, w["variants"][0][1], "recorded", "tool")
                elif w["how"] == "diff":
                    # Cada variante debe aparecer una sola vez y todas deben dar el mismo resultado.
                    results = {prev_code.replace(o, n) if prev_code is not None and prev_code.count(o) == 1 else None
                               for o, n in w["variants"]}  # fmt: skip
                    code = results.pop() if len(results) == 1 else None
                    write(name, code, worst(prev["provenance"], "reconstructed") if code else "unrecoverable", "tool")
                else:
                    code = apply_openhands(prev_code, w["edits"]) if w["edits"] else None
                    creation = prev_code is None and code is not None
                    prov = "unrecoverable" if code is None else \
                        worst("reconstructed", *(() if creation else (prev["provenance"],)))  # fmt: skip
                    if creation and all(m in "+ " for e in w["edits"] for m, _, _ in e[1]):
                        prov = "recorded"  # una creación muestra el fichero entero: es texto literal
                    write(name, code, prov, "tool")
            continue
        if event.get("kind") != "execute":
            continue
        row = next(row_iter, None)  # commands.jsonl contiene exactamente los `execute` en el mismo orden
        if row is None:
            raise SystemExit(f"{unit}: más eventos execute que filas en el corpus")
        out = bash.get(row["id"])
        prov = ev.command_provenance(row, out)
        if prov == "absent" or out is None:
            # Un programa escrito en un título aplanado (sin saltos de línea ni eco) no se puede recuperar fielmente:
            # en Python se pierde la indentación. Se cuenta para explicar la ausencia.
            if row.get("command") and LOSSY_PY_WRITE.search(row["command"]):
                stats["lossy_program_writes"] += 1
            continue
        stats["visible_commands"] += 1
        for p in out["payloads"]:
            if p["language"] != "python":
                continue
            name = Path(p["path"]).name if p.get("path") else None
            if p["kind"] == "file_write" and p.get("code") is not None:
                write(name, p["code"], prov, "shell")
            elif p["kind"] in EXECUTED and p.get("code"):
                executions.append({"name": f"<{p['kind']}@{row['id']}>", "code": p["code"], "provenance": prov,
                                   "kind": p["kind"], "status": row.get("status"), "invocation": row["id"],
                                   "snapshot": dict(files)})  # fmt: skip
            elif p["kind"] == "script_ref" and name in files and files[name]["code"] is not None:
                f = files[name]
                executions.append({"name": name, "code": f["code"], "kind": "script_ref", "status": row.get("status"),
                                   "invocation": row["id"], "snapshot": dict(files),
                                   # el contenido viene de otra invocación: como mucho, probable
                                   "provenance": worst(f["provenance"], prov, "probable")})  # fmt: skip
    if next(row_iter, None) is not None:
        raise SystemExit(f"{unit}: quedan filas del corpus sin evento execute")

    observed = bool(executions)
    if observed:
        candidates = executions
    else:  # ejecuciones no observables (Claude Code): los ficheros escritos, en orden de última escritura
        candidates = [{"name": n, "code": f["code"], "provenance": f["provenance"], "kind": "file",
                       "status": None, "invocation": None, "snapshot": files}
                      for n, f in sorted(files.items(), key=lambda kv: kv[1]["order"]) if f["code"]]  # fmt: skip
    final = next((c for c in reversed(candidates) if writes_report(c["code"]) and SOLVES.search(c["code"])), None) \
        or next((c for c in reversed(candidates) if writes_report(c["code"])), None)  # fmt: skip
    # Integridad: otra ejecución posterior que también escribe el informe (p. ej. un retoque sin resolutor) haría que
    # el programa final, por sí solo, no reproduzca `report.json`.
    later = candidates[candidates.index(final) + 1 :] if final else []
    if final:  # se añaden al programa como posprocesos, en orden
        final["post"] = [c for c in later if writes_report(c["code"])]
        final["later_report_writers"] = len(final["post"])
    return {
        "files": files, "executions": executions, "observed": observed, "final": final,
        "skills": skills, "stats": stats,
    }  # fmt: skip


def main() -> None:
    dirs = trial_dirs()
    bash = {o["id"]: o for o in ev.read_jsonl(ev.WORK / "bash_out.jsonl")}
    by_unit: dict[str, list[dict]] = {}
    for row in ev.corpus():
        if TASK in (row.get("unit") or ""):
            by_unit.setdefault(row["unit"], []).append(row)
    if PROGRAMS.exists():
        shutil.rmtree(PROGRAMS)
    PROGRAMS.mkdir(parents=True)

    index = []
    for unit in sorted(dirs):
        meta = trial_metadata(dirs[unit])
        harness = re.split(r"-(?:with|no)-skills__", meta["configuration"])[0]
        w = walk(unit, dirs[unit], harness, by_unit.get(unit, []), bash)
        entry = {"unit": unit, "harness": harness, **meta,
                 "skills_loaded": sorted(w["skills"]), **dict(sorted(w["stats"].items())),
                 "python_executions": len(w["executions"]), "executions_observable": w["observed"],
                 "solver_executions": sum(bool(SOLVES.search(e["code"])) for e in w["executions"]),
                 "files_written": {n: {"writes": f["writes"], "via": f["via"], "provenance": f["provenance"]}
                                   for n, f in sorted(w["files"].items())},
                 "final_program": None}  # fmt: skip
        if w["final"] and meta["reward"] == 1.0:
            final = w["final"]
            parts = bundle(final, final["snapshot"])
            parts += [{"name": c["name"], "role": "postprocess", "code": c["code"], "provenance": c["provenance"]}
                      for c in final["post"]]  # fmt: skip
            out = PROGRAMS / unit
            out.mkdir()
            for i, part in enumerate(parts):
                name = part["name"] if part["name"].endswith(".py") else "entry.py" if i == 0 else f"post_{i}.py"
                (out / name).write_text(part["code"], encoding="utf-8")
                part |= {"file": name, "lines": part["code"].count("\n") + 1,
                         "sha256": hashlib.sha256(part["code"].encode()).hexdigest()}  # fmt: skip
                del part["code"]
            entry["final_program"] = {
                "entry": final["name"], "kind": final["kind"], "invocation": final["invocation"],
                "execution": "observed" if w["observed"] else "unobserved", "status": final["status"],
                "provenance": worst(*(p["provenance"] for p in parts)),
                "calls_solver": bool(SOLVES.search(final["code"])),
                "later_report_writers": final["later_report_writers"], "parts": parts,
            }  # fmt: skip
        index.append(entry)
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    INDEX.write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    ok = [e for e in index if e["reward"] == 1.0]
    print(f"{len(index)} trials, {len(ok)} exitosos -> {INDEX}")
    for e in ok:
        fp = e["final_program"]
        desc = "—" if not fp else (f"{fp['entry']} [{fp['execution']}, {fp['provenance']}] " +
                                   "+".join(f"{p['file']}:{p['lines']}" for p in fp["parts"]))  # fmt: skip
        print(f"  {e['harness']:<12} {'con' if e['skills'] else 'sin'} {e['unit'][-10:]} "
              f"skills={','.join(e['skills_loaded']) or '-'}  {desc}")


if __name__ == "__main__":
    main()
