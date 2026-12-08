"""E1.C1.01 — Datos para elegir la primera habilidad que compilaremos de extremo a extremo.

Para cada tarea de la muestra v2 de SkillsBench (5 tareas × 10 configuraciones × 3 trials) calcula el éxito con
y sin habilidades, las llamadas a herramientas y el tiempo del agente. Para la tarea elegida mide también si las
ejecuciones convergen en las mismas operaciones (rasgos léxicos sobre los comandos visibles de E1.04.02.01).

Entradas (no versionadas): data/raw/skillsbench/... (E1.03.02) y data/raw/e1_04_02/commands.jsonl (E1.04.02.01).
Salida: experiments/e1_c1/results/selection.md
Uso: .venv/Scripts/python.exe -I experiments/e1_c1/select_skill.py
No ejecuta nada de las trazas.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[2]
SUBMISSIONS = ROOT / "data" / "raw" / "skillsbench" / "submissions" / "skillsbench" / "v1.1"
COMMANDS = ROOT / "data" / "raw" / "e1_04_02" / "commands.jsonl"
OUT = Path(__file__).resolve().parent / "results" / "selection.md"
CHOSEN = "energy-market-pricing"
# Operaciones del dominio (DC-OPF) buscadas en los comandos de la tarea elegida.
FEATURES = {
    "resuelve con cvxpy": r"import cvxpy|cvxpy as cp",
    "resuelve con scipy.optimize": r"linprog|scipy\.optimize",
    "resuelve con pyomo/pulp": r"pyomo|pulp",
    "extrae duales (LMP)": r"dual_value|\.dual\b|marginals",
    "instala paquetes (pip)": r"pip3? install",
    "escribe report.json": r"report\.json",
}


def main() -> None:
    stats: dict = defaultdict(lambda: defaultdict(list))
    for result in SUBMISSIONS.glob("*/*/*/result.json"):
        r = json.loads(result.read_text(encoding="utf-8"))
        cond = "con" if "with-skills" in result.parts[-4] else "sin"
        s = stats[r["task_name"]][cond]
        s.append((r.get("rewards") or {}).get("reward"))
        stats[r["task_name"]][cond + "_calls"].append(r.get("n_tool_calls") or 0)
        stats[r["task_name"]][cond + "_secs"].append((r.get("timing") or {}).get("agent_execution") or 0)

    md = ["# E1.C1.01 — Selección de la habilidad", "", "Generado por `experiments/e1_c1/select_skill.py`.", "",
          "| Tarea | Éxito con habilidades | Éxito sin habilidades | Efecto de la habilidad (pp) | Llamadas (con) | "
          "Tiempo del agente (con) |", "| :--- | --: | --: | --: | --: | --: |"]  # fmt: skip
    for task in sorted(stats):
        s = stats[task]
        row = []
        for cond in ("con", "sin"):
            rewards = [x for x in s[cond] if x is not None]
            passed = sum(x >= 1 for x in rewards)
            row.append((passed, len(s[cond]), mean(rewards) if rewards else 0.0))
        effect = row[0][0] / row[0][1] - row[1][0] / row[1][1]
        md.append(f"| `{task}` | {row[0][0]}/{row[0][1]} | {row[1][0]}/{row[1][1]} | {effect * 100:+.0f} pp | "
                  f"{mean(s['con_calls']):.0f} | {mean(s['con_secs']):.0f} s |")  # fmt: skip

    by_unit: dict[str, str] = defaultdict(str)
    for line in COMMANDS.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if CHOSEN in (r.get("unit") or "") and r.get("command"):
            by_unit[r["unit"]] += "\n" + r["command"]
    md += ["", f"## Convergencia de operaciones en `{CHOSEN}`", "",
           f"Trials con comandos visibles: {len(by_unit)}/30 (Claude Code vía ACP no registra comandos).", "",
           "| Operación (rasgo léxico) | Trials |", "| :--- | --: |"]  # fmt: skip
    for name, pattern in FEATURES.items():
        n = sum(bool(re.search(pattern, text)) for text in by_unit.values())
        md.append(f"| {name} | {n}/{len(by_unit)} |")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"-> {OUT}")


if __name__ == "__main__":
    main()
