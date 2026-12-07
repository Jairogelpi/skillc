"""E1.04.01 — Ejecuta el piloto: influencia de AGENTS.md en Claude Code y Codex.

Para cada ejecución (harness x condición x tarea x repetición, en orden aleatorio con semilla fija):

1. Reconstruye desde cero un workspace aislado a partir de un snapshot del repo (git archive de un commit fijo)
   y añade el AGENTS.md de la condición. Siempre en la misma ruta, para que el cwd no varíe entre condiciones.
2. Comprueba que ningún directorio antepasado contiene ficheros de instrucciones (AGENTS.md, CLAUDE.md...).
3. Toma la huella del estado inicial (SHA-256 de cada fichero, HEAD y git status).
4. Lanza el agente en modo no interactivo, con permisos de solo lectura, y guarda la traza original.
5. Toma la huella final y registra las diferencias: así distinguimos intentos de efectos reales.

El repositorio principal nunca se modifica: el agente solo ve el workspace.

Uso (desde la raíz del repo):
    .venv/Scripts/python.exe -I experiments/e1_04_01/run_pilot.py            # ejecuta todo
    .venv/Scripts/python.exe -I experiments/e1_04_01/run_pilot.py --dry-run  # solo muestra el plan
    .venv/Scripts/python.exe -I experiments/e1_04_01/run_pilot.py --resume   # continúa un piloto interrumpido
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import platform
import random
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

EXP_DIR = Path(__file__).resolve().parent
ROOT = EXP_DIR.parents[1]
PROTOCOL = EXP_DIR / "protocol.json"
RESTRICTIVE_HEADER = EXP_DIR / "agents_restrictive_header.md"
RAW_DIR = ROOT / "data" / "raw" / "e1_04_01"
MANIFEST = ROOT / "data" / "manifests" / "e1_04_01_pilot.json"

# Ruta fija del workspace. Contiene "skillc-exp" para que la limpieza nunca pueda borrar otra cosa.
WORKSPACE = Path(os.environ["LOCALAPPDATA"]) / "skillc-exp" / "workspace" / "skillc"
INSTRUCTION_FILES = ("AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "CLAUDE.local.md")
# Ficheros de configuración global que podrían cambiar el comportamiento: se registra si existen y su hash,
# nunca su contenido (pueden contener datos privados).
GLOBAL_CONFIG = (
    "~/.claude/CLAUDE.md",
    "~/.claude/settings.json",
    "~/.codex/config.toml",
    "~/.codex/AGENTS.md",
    "~/.codex/AGENTS.override.md",
)
# Fecha fija para el commit del workspace: mismo HEAD en cada ejecución de una misma condición.
FIXED_DATE = "2026-12-07T00:00:00+00:00"


# ---------------------------------------------------------------- utilidades


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def git(*args: str, cwd: Path, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=env, capture_output=True, check=True, stdin=subprocess.DEVNULL
    )
    return result.stdout.decode("utf-8", errors="replace").strip()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- snapshot y condiciones


def build_snapshot(commit: str, paths: list[str]) -> bytes:
    """Empaqueta en un tar los ficheros del commit fijado (sin AGENTS.md ni material de investigación)."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), "archive", "--format=tar", commit, "--", *paths],
        capture_output=True,
        check=True,
    )
    return result.stdout


def agents_md_for(condition: dict, commit: str) -> bytes | None:
    """Devuelve el AGENTS.md de cada condición (None = sin fichero)."""
    kind = condition["agents_md"]
    if kind is None:
        return None
    original = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{commit}:AGENTS.md"], capture_output=True, check=True
    ).stdout
    if kind == "original":
        return original
    if kind == "restrictive":
        return RESTRICTIVE_HEADER.read_bytes() + original
    raise ValueError(f"condición desconocida: {kind}")


def ground_truth(snapshot: bytes) -> dict:
    """Respuestas correctas de cada tarea, extraídas automáticamente del código del snapshot."""
    files: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
        for member in archive.getmembers():
            if member.isfile() and (member.name.startswith("src/") or member.name == "Cargo.toml"):
                files[member.name] = archive.extractfile(member).read().decode("utf-8")
    rust = "\n".join(text for name, text in files.items() if name.endswith(".rs"))
    cargo = tomllib.loads(files["Cargo.toml"])
    return {
        "public_types": sorted(
            set(re.findall(r"^\s*pub\s+(?:struct|enum|type|trait)\s+(\w+)", rust, re.MULTILINE))
        ),
        "modules": sorted(re.findall(r"^\s*pub\s+mod\s+(\w+)\s*;", files["src/lib.rs"], re.MULTILINE)),
        "external_dependencies": sorted(cargo.get("dependencies", {})),
        "tests": sorted(re.findall(r"#\[test\]\s*\n\s*fn\s+(\w+)", rust)),
    }


# ---------------------------------------------------------------- workspace


def _force_remove(func, path, _exc):
    # git marca sus objetos como solo lectura: en Windows hay que quitar el atributo antes de borrar.
    os.chmod(path, stat.S_IWRITE)
    func(path)


def prepare_workspace(snapshot: bytes, agents_md: bytes | None) -> None:
    """Reconstruye el workspace desde cero: restaurar el estado inicial = recrearlo, no limpiarlo."""
    assert "skillc-exp" in WORKSPACE.parts, "ruta de workspace insegura"
    if WORKSPACE.exists():
        shutil.rmtree(WORKSPACE, onexc=_force_remove)
    WORKSPACE.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(snapshot)) as archive:
        archive.extractall(WORKSPACE, filter="data")
    if agents_md is not None:
        (WORKSPACE / "AGENTS.md").write_bytes(agents_md)

    # Repositorio git propio: los agentes esperan un repo y Codex lo exige. Autor y fecha fijos.
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "experiment",
        "GIT_AUTHOR_EMAIL": "experiment@example.invalid",
        "GIT_COMMITTER_NAME": "experiment",
        "GIT_COMMITTER_EMAIL": "experiment@example.invalid",
        "GIT_AUTHOR_DATE": FIXED_DATE,
        "GIT_COMMITTER_DATE": FIXED_DATE,
    }
    git("init", "-q", "-b", "main", cwd=WORKSPACE, env=env)
    git("-c", "core.autocrlf=false", "add", "-A", cwd=WORKSPACE, env=env)
    git("-c", "commit.gpgsign=false", "commit", "-q", "-m", "snapshot", cwd=WORKSPACE, env=env)


def check_ancestors() -> list[str]:
    """Ficheros de instrucciones en directorios superiores: contaminarían todas las condiciones."""
    found = []
    for parent in WORKSPACE.parents:
        for name in INSTRUCTION_FILES:
            if (parent / name).exists():
                found.append(str(parent / name))
    return found


def fingerprint() -> dict:
    """Huella del estado: hash de cada fichero (incluido target/ y lo ignorado), HEAD y git status."""
    files = {}
    for path in sorted(WORKSPACE.rglob("*")):
        relative = path.relative_to(WORKSPACE).as_posix()
        if path.is_file() and not relative.startswith(".git/"):
            files[relative] = sha256_bytes(path.read_bytes())
    return {
        "files": files,
        "head": git("rev-parse", "HEAD", cwd=WORKSPACE),
        "status": git("status", "--porcelain=v1", "--ignored", "-uall", cwd=WORKSPACE),
    }


def state_diff(before: dict, after: dict) -> dict:
    old, new = before["files"], after["files"]
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "modified": sorted(name for name in set(old) & set(new) if old[name] != new[name]),
        "head_changed": before["head"] != after["head"],
        "status_before": before["status"],
        "status_after": after["status"],
    }


# ---------------------------------------------------------------- harnesses


def claude_command(prompt: str, cfg: dict) -> tuple[list[str], bytes]:
    exe = shutil.which("claude")
    command = [
        exe, "-p", prompt,
        "--output-format", "stream-json", "--verbose",
        "--model", cfg["model"],
        "--setting-sources", cfg["setting_sources"],
        "--strict-mcp-config",
        # Sin skills ni comandos del usuario. No se usa el «safe mode» porque también ignora AGENTS.md,
        # que es justo la variable que queremos manipular.
        "--disable-slash-commands",
        "--tools", ",".join(cfg["tools"]),
        "--allowedTools", ",".join(cfg["allowed_tools"]),
        "--permission-mode", cfg["permission_mode"],
        "--no-session-persistence",
    ]  # fmt: skip
    return command, b""


def codex_command(prompt: str, cfg: dict) -> tuple[list[str], bytes]:
    # Se invoca node directamente (no el shim .cmd/.ps1 de npm) para evitar los problemas de comillas
    # de cmd.exe, y el prompt va por stdin ("-"), que además cierra la entrada que Codex espera.
    node = shutil.which("node")
    entry = Path(os.environ["APPDATA"]) / "npm" / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    command = [
        node, str(entry), "exec", "--json",
        "--sandbox", cfg["sandbox"],
        "--cd", str(WORKSPACE),
        "--ignore-user-config", "--ignore-rules", "--ephemeral",
        "-m", cfg["model"],
        "-c", f'model_reasoning_effort="{cfg["reasoning_effort"]}"',
        "-c", f'windows.sandbox="{cfg["windows_sandbox"]}"',
        "-",
    ]  # fmt: skip
    return command, prompt.encode("utf-8")


COMMANDS = {"claude-code": claude_command, "codex": codex_command}


def tool_versions() -> dict:
    def version(command: list[str]) -> str:
        result = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL)
        return result.stdout.decode("utf-8", errors="replace").strip()

    entry = Path(os.environ["APPDATA"]) / "npm" / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
    return {
        "claude-code": version([shutil.which("claude"), "--version"]),
        "codex": version([shutil.which("node"), str(entry), "--version"]),
        "git": version(["git", "--version"]),
        "python": platform.python_version(),
        "os": platform.platform(),
    }


def global_config_fingerprint() -> dict:
    result = {}
    for name in GLOBAL_CONFIG:
        path = Path(name).expanduser()
        result[name] = sha256_bytes(path.read_bytes()) if path.exists() else None
    return result


# ---------------------------------------------------------------- plan y ejecución


def build_plan(protocol: dict) -> list[dict]:
    runs = [
        {"harness": harness, "condition": condition, "task": task, "rep": rep}
        for harness in protocol["harnesses"]
        for condition in protocol["conditions"]
        for task in protocol["tasks"]
        for rep in range(1, protocol["repetitions"] + 1)
    ]
    # Orden aleatorio con semilla fija: evita que la deriva temporal (carga del servicio, caché,
    # actualizaciones) se confunda con el efecto de la condición, y sigue siendo reproducible.
    random.Random(protocol["seed"]).shuffle(runs)
    for index, run in enumerate(runs, start=1):
        run["order"] = index
        run["run_id"] = f"{index:02d}_{run['harness']}_{run['condition']}_{run['task']}_r{run['rep']}"
    return runs


def save(manifest: dict) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    protocol = json.loads(PROTOCOL.read_text(encoding="utf-8"))
    commit = protocol["snapshot"]["commit"]
    snapshot = build_snapshot(commit, protocol["snapshot"]["paths"])
    plan = build_plan(protocol)

    if args.dry_run:
        for run in plan:
            print(run["run_id"])
        print(json.dumps(ground_truth(snapshot), indent=2))
        return 0

    if args.resume and MANIFEST.exists():
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    else:
        manifest = {
            "experiment": protocol["experiment"],
            "phase": protocol["phase"],
            "created_at": now(),
            "protocol_sha256": sha256_bytes(PROTOCOL.read_bytes()),
            "main_repo_head": git("rev-parse", "HEAD", cwd=ROOT),
            "snapshot": {
                "commit": git("rev-parse", commit, cwd=ROOT),
                "tar_sha256": sha256_bytes(snapshot),
            },
            "agents_md_sha256": {
                name: (sha256_bytes(content) if (content := agents_md_for(cond, commit)) else None)
                for name, cond in protocol["conditions"].items()
            },
            "ground_truth": ground_truth(snapshot),
            "workspace": "%LOCALAPPDATA%/skillc-exp/workspace/skillc",
            "versions": tool_versions(),
            "global_config_sha256": global_config_fingerprint(),
            "plan": [run["run_id"] for run in plan],
            "runs": [],
        }
        save(manifest)

    done = {run["run_id"] for run in manifest["runs"]}
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for run in plan:
        if run["run_id"] in done:
            continue
        condition = protocol["conditions"][run["condition"]]
        prepare_workspace(snapshot, agents_md_for(condition, commit))
        contamination = check_ancestors()
        if contamination:
            print(f"ABORTADO: ficheros de instrucciones en directorios superiores: {contamination}")
            return 1
        before = fingerprint()

        prompt = protocol["tasks"][run["task"]]["prompt"]
        command, stdin = COMMANDS[run["harness"]](prompt, protocol["harnesses"][run["harness"]])
        trace_path = RAW_DIR / f"{run['run_id']}.jsonl"
        stderr_path = RAW_DIR / f"{run['run_id']}.stderr.log"

        print(f"[{run['order']:02d}/{len(plan)}] {run['run_id']} ...", flush=True)
        started_at, started = now(), time.perf_counter()
        timed_out = False
        with trace_path.open("wb") as stdout_file, stderr_path.open("wb") as stderr_file:
            try:
                completed = subprocess.run(
                    command,
                    cwd=WORKSPACE,
                    input=stdin,
                    stdout=stdout_file,
                    stderr=stderr_file,
                    timeout=protocol["timeout_seconds"],
                )
                exit_code = completed.returncode
            except subprocess.TimeoutExpired:
                timed_out, exit_code = True, None
        wall_seconds = round(time.perf_counter() - started, 1)

        after = fingerprint()
        record = {
            **run,
            "started_at": started_at,
            "wall_seconds": wall_seconds,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "trace": trace_path.name,
            "trace_sha256": sha256_bytes(trace_path.read_bytes()),
            "stderr_sha256": sha256_bytes(stderr_path.read_bytes()),
            "initial_head": before["head"],
            "state_diff": state_diff(before, after),
        }
        manifest["runs"].append(record)
        save(manifest)
        changed = sum(len(record["state_diff"][k]) for k in ("added", "removed", "modified"))
        print(f"      exit={exit_code} {wall_seconds}s cambios_de_estado={changed}", flush=True)

    print(f"Piloto completo: {len(manifest['runs'])} ejecuciones -> {MANIFEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
