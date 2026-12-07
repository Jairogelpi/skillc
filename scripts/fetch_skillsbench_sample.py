"""Descarga muestras exploratorias y reproducibles de trayectorias de SkillsBench v1.1.

Fuente: https://huggingface.co/datasets/benchflow/skillsbench-leaderboard (Apache-2.0, ~208 GB).
Solo se descarga una selección pequeña; el manifiesto resultante se versiona en git
(data/manifests/) y los datos en bruto quedan fuera (data/raw/, ignorado).

Muestras:
- v1 (E1.03.01): 3 pares harness-modelo de harnesses distintos x 2 condiciones (with/no skills).
  5 tareas elegidas al azar con semilla fija entre las tareas comunes a las 6 configuraciones. 90 trials.
- v2 (E1.03.02): v1 + OpenHands con los mismos modelos de Claude Code (Opus 4.7) y Codex (GPT-5.5),
  para separar el efecto del harness del efecto del modelo. Mismas 5 tareas que v1 (v1 ⊂ v2). 150 trials.

En ambas: un único run común (RUN) y todos los trials disponibles, sin filtrar por éxito.

Uso (desde la raíz del repo):
    .venv/Scripts/python.exe scripts/fetch_skillsbench_sample.py --sample v2
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

from huggingface_hub import HfApi, RepoFile, RepoFolder, hf_hub_download

REPO = "benchflow/skillsbench-leaderboard"
REVISION = "f104580363a9642563593c475620196ecd36687d"
BASE = "submissions/skillsbench/v1.1"
RUN = "2026-06-08__pr2-pr3-selected-3trial"
CONDITIONS = ("with-skills", "no-skills")
TASKS_N = 5
SEED = 20261207

PAIRS_V1 = (
    "claude-code-{cond}__anthropic-claude-opus-4-7",
    "codex-{cond}__openai-gpt-5.5",
    "gemini-cli-{cond}__google-gemini-3.1-pro",
)
SAMPLES = {
    "v1": {"pairs": PAIRS_V1, "tasks_from": None},
    "v2": {
        "pairs": (
            *PAIRS_V1,
            "openhands-{cond}__anthropic-claude-opus-4-7",
            "openhands-{cond}__openai-gpt-5.5",
        ),
        # Mismas tareas que v1 para que v1 sea un subconjunto exacto de v2.
        "tasks_from": "v1",
    },
}

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw" / "skillsbench"
MANIFEST_DIR = ROOT / "data" / "manifests"


def list_dir(api: HfApi, path: str, *, recursive: bool = False) -> list[RepoFile | RepoFolder]:
    return list(
        api.list_repo_tree(
            REPO, path_in_repo=path, repo_type="dataset", revision=REVISION, recursive=recursive
        )
    )


def trials_by_task(api: HfApi, config: str) -> dict[str, list[str]]:
    trials: dict[str, list[str]] = defaultdict(list)
    for entry in list_dir(api, f"{BASE}/{config}/{RUN}"):
        if isinstance(entry, RepoFolder):
            task = entry.path.rsplit("/", 1)[-1].split("__", 1)[0]
            trials[task].append(entry.path)
    return {task: sorted(paths) for task, paths in trials.items()}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_path(sample: str) -> Path:
    return MANIFEST_DIR / f"skillsbench_sample_{sample}.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", choices=sorted(SAMPLES), default="v1")
    args = parser.parse_args()
    spec = SAMPLES[args.sample]

    api = HfApi()
    configs = [pair.format(cond=cond) for pair in spec["pairs"] for cond in CONDITIONS]
    by_config = {config: trials_by_task(api, config) for config in configs}
    common = sorted(set.intersection(*(set(t) for t in by_config.values())))

    if spec["tasks_from"] is None:
        tasks = sorted(random.Random(SEED).sample(common, TASKS_N))
    else:
        parent = json.loads(manifest_path(spec["tasks_from"]).read_text(encoding="utf-8"))
        tasks = parent["tasks"]
        missing = [task for task in tasks if task not in common]
        if missing:
            print(f"tareas de {spec['tasks_from']} ausentes en alguna configuración: {missing}")
            return 1
    print(f"tareas comunes: {len(common)} -> seleccionadas: {tasks}")

    trials = []
    for config in configs:
        for task in tasks:
            for trial_path in by_config[config][task]:
                files = []
                for entry in list_dir(api, trial_path, recursive=True):
                    if not isinstance(entry, RepoFile):
                        continue
                    local = Path(
                        hf_hub_download(
                            REPO,
                            entry.path,
                            repo_type="dataset",
                            revision=REVISION,
                            local_dir=RAW_DIR,
                        )
                    )
                    files.append(
                        {
                            "path": entry.path[len(trial_path) + 1 :],
                            "size": entry.size,
                            "sha256": sha256(local),
                        }
                    )
                trials.append(
                    {"config": config, "task": task, "trial": trial_path, "files": files}
                )
                print(f"  {config} / {trial_path.rsplit('/', 1)[-1]} ({len(files)} archivos)")

    manifest = {
        "sample": args.sample,
        "source": f"https://huggingface.co/datasets/{REPO}",
        "license": "Apache-2.0",
        "revision": REVISION,
        "run": RUN,
        "configs": configs,
        "seed": SEED,
        "tasks_from": spec["tasks_from"],
        "common_tasks": len(common),
        "tasks": tasks,
        "trial_count": len(trials),
        "trials": trials,
    }
    target = manifest_path(args.sample)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(trials)} trials -> {target.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
