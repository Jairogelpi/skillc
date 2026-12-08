"""C2.01 — Selección prerregistrada de las trazas que se anotan.

Regla (prerregistro C2.01, §3):
- Las 5 tareas de la muestra SkillsBench v2.
- Solo configuraciones con skills (`*-with-skills`), porque el objeto de estudio es la habilidad.
- Solo harnesses que registran el texto de los comandos: Codex, Gemini CLI y OpenHands. El adaptador ACP de
  Claude Code en SkillsBench solo guarda una descripción (0 de 417 comandos, E1.04.02.01), así que sus trazas no
  permiten identificar unidades.
- Por tarea, una traza por harness (3 trazas). OpenHands tiene dos modelos: se elige uno al azar por tarea.
- Dentro de cada configuración, uno de sus 3 trials al azar. No se filtra por recompensa.
- Semilla 20261208; las tareas se recorren en orden alfabético y, dentro de cada una, los harnesses en el orden
  codex, gemini-cli, openhands.

No se ejecuta nada de las trazas. Salida versionada: `experiments/c2_01/selection.json` (sin rutas locales).

Uso: python -X utf8 -I experiments/c2_01/select_traces.py
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "data" / "manifests" / "skillsbench_sample_v2.json"
RAW = ROOT / "data" / "raw" / "skillsbench"
SEED = 20261208
HARNESSES = ["codex", "gemini-cli", "openhands"]


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rng = random.Random(SEED)
    selected = []
    for task in sorted(manifest["tasks"]):
        for harness in HARNESSES:
            configs = sorted({t["config"] for t in manifest["trials"]
                              if t["task"] == task and t["config"].startswith(f"{harness}-with-skills__")})
            config = configs[0] if len(configs) == 1 else rng.choice(configs)
            trials = sorted((t for t in manifest["trials"] if t["task"] == task and t["config"] == config),
                            key=lambda t: t["trial"])
            trial = rng.choice(trials)
            traj = next(f for f in trial["files"] if f["path"] == "trajectory/acp_trajectory.jsonl")
            data = (RAW / trial["trial"] / "trajectory" / "acp_trajectory.jsonl").read_bytes()
            assert hashlib.sha256(data).hexdigest() == traj["sha256"], trial["trial"]
            reward = json.loads((RAW / trial["trial"] / "result.json").read_text(encoding="utf-8"))
            trace_id = f"{task}__{harness}"
            selected.append({"trace_id": trace_id, "task": task, "harness": harness, "config": config,
                             "trial": trial["trial"], "trajectory_sha256": traj["sha256"],
                             "reward": (reward.get("rewards") or {}).get("reward"),
                             "partial_trajectory": reward.get("partial_trajectory"), "error": reward.get("error")})
    out = {"seed": SEED, "manifest": "data/manifests/skillsbench_sample_v2.json", "rule": __doc__.split("Regla")[1]
           .split("No se ejecuta")[0].strip(), "traces": selected}
    (HERE / "selection.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for s in selected:
        print(s["trace_id"], s["config"].split("__")[1], s["trial"].rsplit("/", 1)[1], s["reward"])


if __name__ == "__main__":
    main()
