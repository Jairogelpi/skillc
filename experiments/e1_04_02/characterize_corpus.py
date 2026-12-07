"""E1.04.02.01 — Caracterización del corpus de invocaciones de shell.

Extrae todas las invocaciones de shell disponibles en las trazas reales ya adquiridas y mide:
- cobertura: ¿está el comando completo, solo una descripción, la salida?
- lenguaje y capas (p. ej. PowerShell envuelto en un lanzador, Python embebido en un heredoc)
- construcciones sintácticas (indicadores LÉXICOS aproximados, no un análisis sintáctico)
- programas más frecuentes

Fuentes:
    SkillsBench v2 (ACP, 150 trials)       data/manifests/skillsbench_sample_v2.json
    Capturas propias (Claude Code, Codex)  data/raw/claude-code/, data/raw/codex/
    Piloto E1.04.01 (18 ejecuciones)       data/manifests/e1_04_01_pilot.json

Ningún comando se ejecuta: solo se leen como texto.

Salidas:
    data/raw/e1_04_02/commands.jsonl                       una fila por invocación (no versionado: regenerable)
    experiments/e1_04_02/results/corpus/stats.json         estadísticas agregadas (versionado)
    experiments/e1_04_02/results/corpus/summary.md         tablas legibles (versionado)

Uso (desde la raíz del repo):
    .venv/Scripts/python.exe -I experiments/e1_04_02/characterize_corpus.py
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

EXP_DIR = Path(__file__).resolve().parent
ROOT = EXP_DIR.parents[1]
RAW = ROOT / "data" / "raw"
OUT_RAW = RAW / "e1_04_02" / "commands.jsonl"
OUT_DIR = EXP_DIR / "results" / "corpus"

# ------------------------------------------------------------------ indicadores léxicos (aproximados)
# Cada indicador es una expresión regular sobre el texto del comando. Pueden dar falsos positivos
# (p. ej. un "|" dentro de una cadena entrecomillada): sirven para estimar qué construcciones debe
# soportar el parser, no para medirlas con exactitud. La medición exacta se hará con el parser.
CONSTRUCTS = {
    "pipeline": r"(?<![|])\|(?![|])",
    "and_or_list": r"&&|\|\|",
    "sequence_semicolon": r";",
    "multiline": r"\n",
    "redirection": r"\d?>>?(?![>=])|(?<![<])<(?![<(])",
    "heredoc": r"<<-?\s*['\"]?\w+",
    "command_substitution": r"\$\(|`",
    "variable_expansion": r"\$\{?[A-Za-z_]",
    "loop": r"\b(?:for|while|until)\b[^\n]*\bdo\b|\bforeach\b|ForEach-Object",
    "conditional": r"\bif\b[^\n]*\bthen\b|\bif\s*\(|\bcase\b[^\n]*\bin\b",
    "subshell_or_group": r"(?:^|[;&|]\s*)\(|\{\s*\n",
    "background": r"&\s*$",
    "env_assignment_prefix": r"(?m)^\s*[A-Za-z_][A-Za-z0-9_]*=\S*\s+\w",
    "cd_prefix": r"(?m)^\s*cd\s+\S+\s*(?:&&|;)",
}
# Lenguajes embebidos: código de otro lenguaje dentro del comando de shell.
EMBEDDED = {
    "python_inline": r"\bpython3?\s+-c\b",
    "python_heredoc": r"\bpython3?\s+(?:-\s*)?<<",
    "python_script_run": r"\bpython3?\s+(?:-u\s+)?[\w./-]+\.py\b",
    "node_inline": r"\bnode\s+-e\b",
    "nested_shell": r"\b(?:bash|sh|zsh)\s+-c\b",
    "nested_powershell": r"powershell(?:\.exe)?\"?\s+(?:-NoProfile\s+)?-Command\b",
    # Ambos órdenes: `cat > f << EOF` y `cat << 'EOF' > f`.
    "file_written_by_heredoc": r"\b(?:cat|tee)\s*(?:>>?\s*\S+\s*<<|<<-?\s*['\"]?\w+['\"]?\s*>>?|-?a?\s*\S+\s*<<)",
}
# Comandos cuya carga útil es Python (el shell solo actúa como lanzador o escribe un .py).
PYTHON_PAYLOAD = {"python_inline", "python_heredoc", "python_script_run"}
SEGMENT_SPLIT = re.compile(r"&&|\|\||\||;|\n")
HEREDOC_START = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?")
WRAPPERS = {"sudo", "timeout", "time", "env", "nohup", "exec", "xargs", "then", "do", "else", "!"}


def strip_heredoc_bodies(command: str) -> str:
    """Elimina el cuerpo de los heredocs (código Python, ficheros...) para no contarlo como comandos de shell."""
    lines = command.split("\n")
    out, terminator = [], None
    for line in lines:
        if terminator is not None:
            if line.strip() == terminator:
                terminator = None
            continue
        out.append(line)
        match = HEREDOC_START.search(line)
        if match:
            terminator = match.group(1)
    return "\n".join(out)


SEPARATORS = {"&&", "||", "|", ";", "\n", "&", "(", ")", ";;", "|&"}


def posix_segments(shell_text: str) -> list[list[str]] | None:
    """Tokeniza con `shlex` (biblioteca estándar, respeta comillas) y agrupa en segmentos.

    Devuelve None si `shlex` no puede tokenizar (p. ej. comillas desbalanceadas): eso también se mide.
    No es un parser de shell: no entiende `$( )`, `case`, ni heredocs (sus cuerpos se eliminan antes).
    """
    lexer = shlex.shlex(shell_text, posix=True, punctuation_chars="();<>|&\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segments, current = [], []
    for token in tokens:
        if token in SEPARATORS:
            if current:
                segments.append(current)
            current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments


def regex_segments(shell_text: str) -> list[list[str]]:
    """Aproximación sin respetar comillas (PowerShell o cuando `shlex` falla)."""
    return [s.strip().lstrip("({").split() for s in SEGMENT_SPLIT.split(shell_text)]


def programs(segments: list[list[str]]) -> list[str]:
    """Primer token de cada segmento, saltando asignaciones de entorno y envoltorios (sudo, timeout...)."""
    found = []
    for tokens in segments:
        i = 0
        while i < len(tokens) and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[i]) or tokens[i] in WRAPPERS
                                   or re.fullmatch(r"-\S+|\d+[smh]?", tokens[i])):  # fmt: skip
            i += 1
        if i < len(tokens):
            name = tokens[i].strip("\"'").replace("\\", "/").rsplit("/", 1)[-1]
            if re.fullmatch(r"[A-Za-z][\w.+-]*", name):
                found.append(name)
    return found


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
ECHO_PREFIX = "Tool: terminal\nResult:\n"


def reconstruct_from_echo(flattened: str, content: list) -> str | None:
    """OpenHands aplana los saltos de línea del comando en el título ACP. La salida del terminal contiene el
    eco del comando con sus saltos originales (más códigos ANSI de "bracketed paste"). Se reconstruye el
    comando tomando líneas del eco hasta que, normalizando espacios, coincida exactamente con el título.
    Resultado: procedencia INFERIDA (no es un campo estructurado), pero verificada contra el título."""
    text = next((c.get("content", {}).get("text") for c in content if isinstance(c, dict)), None) or ""
    if not text.startswith(ECHO_PREFIX):
        return None
    target = " ".join(flattened.split())
    accumulated: list[str] = []
    for line in ANSI.sub("", text[len(ECHO_PREFIX):]).replace("\r", "").split("\n"):
        accumulated.append(line)
        candidate = "\n".join(accumulated)
        normalized = " ".join(candidate.split())
        if normalized == target:
            return candidate
        if not target.startswith(normalized):
            return None
    return None


# ------------------------------------------------------------------ extracción por fuente


def from_skillsbench() -> list[dict]:
    manifest = json.loads((ROOT / "data/manifests/skillsbench_sample_v2.json").read_text(encoding="utf-8"))
    records = []
    for trial in manifest["trials"]:
        harness = re.split(r"-(?:with|no)-skills__", trial["config"])[0]
        path = RAW / "skillsbench" / trial["trial"] / "trajectory" / "acp_trajectory.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event.get("type") != "tool_call" or event.get("kind") != "execute":
                continue
            title = event.get("title") or ""
            content = event.get("content") or []
            command, description, command_source = None, None, None
            if harness == "openhands":
                # "descripción: $ comando" (si no hay "$ ", solo hay descripción). El comando del título
                # está aplanado (saltos de línea -> espacios): se intenta reconstruir desde el eco.
                description, _, flattened = title.partition(": $ ")
                if flattened:
                    command = reconstruct_from_echo(flattened, content)
                    if command:
                        command_source = "terminal_echo_reconstructed"
                    else:
                        # Sin eco. Observado: el terminal solo hace eco de comandos multilínea, así que sin
                        # marcas de multilínea (heredoc, indentación aplanada) el título probablemente es fiel.
                        lossy = re.search(r"<<|\s{3,}", flattened)
                        command_source = "acp_title_flattened_lossy" if lossy else "acp_title_single_line"
                        command = flattened
            elif harness == "claude-code":
                # El adaptador ACP de Claude Code solo registra "Terminal" y una descripción en lenguaje natural.
                description = next(
                    (c.get("content", {}).get("text") for c in content if isinstance(c, dict)), None
                )
            else:
                command = title or None
                command_source = "acp_title" if command else None
            records.append({
                "source": "skillsbench_v2",
                "format": "acp",
                "harness": harness,
                "config": trial["config"],
                "task": trial["task"],
                "unit": trial["trial"].rsplit("/", 1)[-1],
                "status": event.get("status"),
                "command": command,
                "command_source": command_source,
                "description": description,
                "has_output": len(content) > (1 if harness == "claude-code" else 0),
                "output": "\n".join(
                    c.get("content", {}).get("text") or "" for c in content[(1 if harness == "claude-code" else 0):]
                    if isinstance(c, dict)
                ) or None,
                "platform": "linux",
            })  # fmt: skip
    return records


def tool_result_text(content) -> str | None:
    """El contenido de un `tool_result` es una cadena o una lista de bloques de texto."""
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict)) or None
    return content


def from_claude_stream(path: Path, source: str, unit: str) -> list[dict]:
    records, results = [], {}
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for event in events:
        if event.get("type") == "user":
            for block in event["message"].get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    results[block["tool_use_id"]] = block
    for event in events:
        if event.get("type") != "assistant":
            continue
        for block in event["message"].get("content", []):
            if block.get("type") == "tool_use" and block.get("name") == "Bash":
                result = results.get(block["id"], {})
                records.append({
                    "source": source, "format": "claude-stream-json", "harness": "claude-code",
                    "config": "own", "task": None, "unit": unit,
                    "status": "error" if result.get("is_error") else ("completed" if result else None),
                    "command": block["input"].get("command"), "command_source": "structured_field",
                    "description": block["input"].get("description"),
                    "has_output": bool(result), "platform": "windows-git-bash",
                    "output": tool_result_text(result.get("content")),
                })  # fmt: skip
    return records


def from_codex_exec(path: Path, source: str, unit: str) -> list[dict]:
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        item = event.get("item") or {}
        if event.get("type") == "item.completed" and item.get("type") == "command_execution":
            records.append({
                "source": source, "format": "codex-exec-json", "harness": "codex",
                "config": "own", "task": None, "unit": unit,
                "status": item.get("status"), "command": item.get("command"),
                "command_source": "structured_field", "description": None,
                "has_output": item.get("aggregated_output") is not None, "platform": "windows-powershell",
                "output": item.get("aggregated_output"),
            })  # fmt: skip
    return records


def from_own_captures() -> list[dict]:
    records = []
    for path in sorted((RAW / "claude-code").glob("*.jsonl")):
        records += from_claude_stream(path, "own_capture", path.stem)
    for path in sorted((RAW / "codex").glob("*.jsonl")):
        records += from_codex_exec(path, "own_capture", path.stem)
    pilot = json.loads((ROOT / "data/manifests/e1_04_01_pilot.json").read_text(encoding="utf-8"))
    for run in pilot["runs"]:
        path = RAW / "e1_04_01" / run["trace"]
        parser = from_claude_stream if run["harness"] == "claude-code" else from_codex_exec
        for record in parser(path, "pilot_e1_04_01", run["run_id"]):
            record["task"] = run["task"]
            record["config"] = run["condition"]
            records.append(record)
    return records


# ------------------------------------------------------------------ análisis


def annotate(record: dict) -> dict:
    command = record["command"] or ""
    record["availability"] = "full_command" if record["command"] else (
        "description_only" if record["description"] else "none")  # fmt: skip
    record["length"] = len(command)
    # Capa de shell: sin los cuerpos de heredoc (son Python o contenido de ficheros, no shell).
    shell_text = strip_heredoc_bodies(command)
    record["constructs"] = sorted(
        k for k, p in CONSTRUCTS.items() if command and re.search(p, command if k == "multiline" else shell_text)
    )
    record["embedded"] = sorted(k for k, p in EMBEDDED.items() if command and re.search(p, shell_text))
    if PYTHON_PAYLOAD & set(record["embedded"]):
        record["embedded"].append("any_python_payload")
    segments = None
    if command and record["platform"] != "windows-powershell":
        segments = posix_segments(shell_text)
        record["tokenizer"] = "shlex" if segments is not None else "shlex_failed"
    else:
        record["tokenizer"] = "regex" if command else None
    record["programs"] = programs(segments if segments is not None else regex_segments(shell_text)) if command else []
    record["wrapped_powershell"] = bool(re.match(r'^"?[^"]*powershell(?:\.exe)?"?\s', command, re.IGNORECASE))
    return record


def pct(part: int, total: int) -> str:
    return f"{100 * part / total:.1f} %" if total else "—"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    records = [annotate(r) for r in from_skillsbench() + from_own_captures()]

    OUT_RAW.parent.mkdir(parents=True, exist_ok=True)
    with OUT_RAW.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    groups: dict[str, list[dict]] = defaultdict(list)
    for record in records:
        groups[f"{record['source']} · {record['harness']}"].append(record)

    stats: dict = {"total_invocations": len(records), "groups": {}}
    lines = ["# E1.04.02.01 — Caracterización del corpus de invocaciones de shell", "",
             "Generado por `experiments/e1_04_02/characterize_corpus.py`. Los indicadores sintácticos son "
             "**léxicos y aproximados**.", "", "## Cobertura", "",
             "Procedencia del comando: **campo estructurado** (el harness guarda el comando como dato), "
             "**título ACP** (texto que el adaptador ACP muestra), **eco reconstruido** (inferido de la salida del "
             "terminal y verificado contra el título), **título de una línea** (aplanado pero sin indicios de "
             "multilínea: probablemente fiel), **título con pérdida** (multilínea aplanado y sin eco: irrecuperable; "
             "excluido de las estadísticas sintácticas).", "",
             "| Fuente · harness | Plataforma | Invocaciones | Campo estructurado | Título ACP | Eco reconstruido | "
             "Título de una línea | Título con pérdida | Solo descripción | Con salida | Tokenizable (shlex) | "
             "Longitud mediana | p95 | máx. |",
             "| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |"]  # fmt: skip
    for name, group in sorted(groups.items()):
        # Las estadísticas sintácticas solo usan comandos con texto fiel (se excluye el título aplanado con pérdida).
        full = [r for r in group if r["availability"] == "full_command"
                and r["command_source"] != "acp_title_flattened_lossy"]  # fmt: skip
        lengths = sorted(r["length"] for r in full) or [0]
        sources = Counter(r["command_source"] for r in group if r["command"])
        g = {
            "platform": group[0]["platform"],
            "invocations": len(group),
            "full_command": len(full),
            "command_source": dict(sources),
            "tokenizer": dict(Counter(r["tokenizer"] for r in full)),
            "description_only": sum(r["availability"] == "description_only" for r in group),
            "with_output": sum(r["has_output"] for r in group),
            "length_median": median(lengths),
            "length_p95": lengths[int(0.95 * (len(lengths) - 1))],
            "length_max": lengths[-1],
            "status": dict(Counter(r["status"] for r in group)),
            "constructs": dict(Counter(c for r in full for c in r["constructs"]).most_common()),
            "embedded": dict(Counter(e for r in full for e in r["embedded"]).most_common()),
            "wrapped_powershell": sum(r["wrapped_powershell"] for r in full),
            "programs_top": Counter(p for r in full for p in r["programs"]).most_common(25),
            "programs_distinct": len({p for r in full for p in r["programs"]}),
            "segments_per_command_median": median([len(r["programs"]) for r in full] or [0]),
        }
        stats["groups"][name] = g
        n = g["invocations"]
        cells = [pct(sources.get(s, 0), n) for s in
                 ("structured_field", "acp_title", "terminal_echo_reconstructed", "acp_title_single_line",
                  "acp_title_flattened_lossy")]  # fmt: skip
        posix = sum(v for k, v in g["tokenizer"].items() if k and k.startswith("shlex"))
        shlex_ok = pct(g["tokenizer"].get("shlex", 0), posix) if posix else (
            "n/a (PowerShell)" if g["tokenizer"] else "—")  # fmt: skip
        lines.append(
            f"| {name} | {g['platform']} | {n} | " + " | ".join(cells) + f" | {pct(g['description_only'], n)} | "
            f"{pct(g['with_output'], n)} | {shlex_ok} | {g['length_median']:.0f} | {g['length_p95']} | {g['length_max']} |"
        )

    analyzable = {n: g for n, g in stats["groups"].items() if g["full_command"]}
    names = list(analyzable)
    lines += ["", "## Construcciones sintácticas (% de comandos completos que las contienen)", "",
              "| Construcción | " + " | ".join(names) + " |", "| :--- |" + " --: |" * len(names)]  # fmt: skip
    for construct in [*CONSTRUCTS, *EMBEDDED, "any_python_payload"]:
        cells = []
        for n in names:
            g = analyzable[n]
            count = g["constructs"].get(construct, g["embedded"].get(construct, 0))
            cells.append(pct(count, g["full_command"]))
        lines.append(f"| {construct} | " + " | ".join(cells) + " |")

    lines += ["", "## Programas más frecuentes (primer token de cada segmento)", ""]
    for n in names:
        g = analyzable[n]
        top = ", ".join(f"`{p}` {c}" for p, c in g["programs_top"][:15])
        lines.append(f"- **{n}** ({g['programs_distinct']} distintos; mediana de {g['segments_per_command_median']} "
                     f"segmentos por comando): {top}")  # fmt: skip

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT_DIR / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\n{len(records)} invocaciones -> {OUT_RAW.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
