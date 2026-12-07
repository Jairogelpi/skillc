"""Caracterización básica de una muestra SkillsBench (informes E1.03.01 y E1.03.02).

Lee data/manifests/skillsbench_sample_<sample>.json y los ficheros descargados en data/raw/skillsbench/.

Uso (desde la raíz del repo):
    .venv/Scripts/python.exe scripts/characterize_skillsbench_sample.py --sample v2
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_DIR = ROOT / "data" / "manifests"
RAW_DIR = ROOT / "data" / "raw" / "skillsbench"


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sample", default="v1")
    args = parser.parse_args()
    manifest_path = MANIFEST_DIR / f"skillsbench_sample_{args.sample}.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    per_config: dict[str, dict] = defaultdict(
        lambda: {"rewards": [], "calls": [], "exec_s": [], "errors": 0, "failed": 0}
    )
    kinds: Counter[str] = Counter()
    statuses: Counter[str] = Counter()

    for trial in manifest["trials"]:
        trial_dir = RAW_DIR / trial["trial"]
        result = json.loads((trial_dir / "result.json").read_text(encoding="utf-8"))
        stats = per_config[trial["config"]]
        stats["rewards"].append((result.get("rewards") or {}).get("reward") or 0.0)
        stats["exec_s"].append((result.get("timing") or {}).get("agent_execution") or 0.0)
        stats["errors"] += result.get("error") is not None

        calls = 0
        trajectory = trial_dir / "trajectory" / "acp_trajectory.jsonl"
        for line in trajectory.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            if event.get("type") != "tool_call":
                continue
            calls += 1
            kinds[event.get("kind")] += 1
            statuses[event.get("status")] += 1
            stats["failed"] += event.get("status") == "failed"
        stats["calls"].append(calls)

    print("config\tn\tpass\tmean_reward\tmedian_calls\tfailed_calls_pct\tmedian_exec_s\tresult_errors")
    for config, stats in per_config.items():
        total_calls = sum(stats["calls"])
        print(
            f"{config}\t{len(stats['rewards'])}\t{sum(r >= 1.0 for r in stats['rewards'])}\t"
            f"{mean(stats['rewards']):.2f}\t{median(stats['calls'])}\t"
            f"{100 * stats['failed'] / max(total_calls, 1):.1f}\t{median(stats['exec_s']):.0f}\t"
            f"{stats['errors']}"
        )
    total = sum(kinds.values())
    print(f"\ntool_call kinds (total {total}):")
    for kind, count in kinds.most_common():
        print(f"  {kind}\t{count}\t{100 * count / total:.1f}%")
    print("tool_call status:", dict(statuses.most_common()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
