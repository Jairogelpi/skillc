"""C2.01-R1 — Selección prerregistrada de 15 trazas nuevas, disjuntas de C2.01.

Regla (prerregistro C2.01-R1, §2):
- Las 5 tareas de la muestra SkillsBench v2.
- Solo configuraciones con skills (`*-with-skills`).
- Solo harnesses que registran el texto de los comandos: Codex, Gemini CLI y OpenHands.
- Se excluyen explícitamente los 15 trials ya anotados en `experiments/c2_01/selection.json`.
- Por tarea, una traza por harness (3 trazas). OpenHands tiene dos modelos: se elige uno al azar por tarea
  entre las configuraciones que aún tengan trials no usados.
- Dentro de cada configuración, uno de sus trials restantes al azar. No se filtra por recompensa.
- Semilla 20261209; tareas en orden alfabético y harnesses en orden codex, gemini-cli, openhands.

No se ejecuta nada de las trazas. Salida versionada: `experiments/c2_01_r1/selection.json`.

Uso: python -X utf8 -I experiments/c2_01_r1/select_traces.py
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MANIFEST = ROOT / "data" / "manifests" / "skillsbench_sample_v2.json"
PREV_SELECTION = ROOT / "experiments" / "c2_01" / "selection.json"
RAW = ROOT / "data" / "raw" / "skillsbench"
SEED = 20261209
HARNESSES = ["codex", "gemini-cli", "openhands"]


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    prev = json.loads(PREV_SELECTION.read_text(encoding="utf-8"))
    excluded = {t["trial"] for t in prev["traces"]}
    assert len(excluded) == 15, f"esperados 15 trials en C2.01, encontrados {len(excluded)}"

    rng = random.Random(SEED)
    selected = []
    for task in sorted(manifest["tasks"]):
        for harness in HARNESSES:
            configs = sorted({
                t["config"]
                for t in manifest["trials"]
                if t["task"] == task
                and t["config"].startswith(f"{harness}-with-skills__")
                and t["trial"] not in excluded
            })
            config = configs[0] if len(configs) == 1 else rng.choice(configs)
            trials = sorted(
                (
                    t
                    for t in manifest["trials"]
                    if t["task"] == task and t["config"] == config and t["trial"] not in excluded
                ),
                key=lambda t: t["trial"],
            )
            assert trials, f"sin trials disponibles para {task} / {config}"
            trial = rng.choice(trials)
            traj = next(f for f in trial["files"] if f["path"] == "trajectory/acp_trajectory.jsonl")
            data = (RAW / trial["trial"] / "trajectory" / "acp_trajectory.jsonl").read_bytes()
            assert hashlib.sha256(data).hexdigest() == traj["sha256"], trial["trial"]
            reward = json.loads((RAW / trial["trial"] / "result.json").read_text(encoding="utf-8"))
            trace_id = f"{task}__{harness}"
            selected.append({
                "trace_id": trace_id,
                "task": task,
                "harness": harness,
                "config": config,
                "trial": trial["trial"],
                "trajectory_sha256": traj["sha256"],
                "reward": (reward.get("rewards") or {}).get("reward"),
                "partial_trajectory": reward.get("partial_trajectory"),
                "error": reward.get("error"),
            })

    chosen = {s["trial"] for s in selected}
    assert chosen.isdisjoint(excluded), "solapamiento detectado con C2.01"
    assert len(selected) == 15

    out = {
        "seed": SEED,
        "manifest": "data/manifests/skillsbench_sample_v2.json",
        "excluded_from": "experiments/c2_01/selection.json",
        "excluded_count": len(excluded),
        "rule": __doc__.split("Regla")[1].split("No se ejecuta")[0].strip(),
        "traces": selected,
    }
    (HERE / "selection.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for s in selected:
        print(s["trace_id"], s["config"].split("__")[1], s["trial"].rsplit("/", 1)[1], s["reward"])


if __name__ == "__main__":
    main()
