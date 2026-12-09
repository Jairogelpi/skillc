"""Prepara los casos dev (6 representativos, 2 por tipo) y holdout (15 completos)
para el experimento híbrido C5.04 sobre enterprise-artifact-search a partir de los
datasets congelados de C3.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent


def build_cases(ds_path: Path, ref_path: Path, split: str, limit_per_type: int | None = None) -> list[dict]:
    ds = json.loads(ds_path.read_text(encoding="utf-8"))["cases"]
    refs = json.loads(ref_path.read_text(encoding="utf-8"))["references"]
    counts: dict[str, int] = {}
    out = []
    for c in ds:
        tt = c["task_type"]
        if limit_per_type is not None and counts.get(tt, 0) >= limit_per_type:
            continue
        counts[tt] = counts.get(tt, 0) + 1
        qid = c["query_id"]
        exp = sorted(set(refs[qid]["expected"]))
        out.append(
            {
                "id": qid,
                "split": split,
                "task_type": tt,
                "input_json": {
                    "product": c["product"],
                    "task_type": tt,
                    "question": c["question"],
                    "raw_artifacts": c["std_ctx"],
                },
                "expected_json": {"answers": exp},
            }
        )
    return out


def main() -> None:
    dev_cases = build_cases(
        ROOT / "experiments/c3/results/dev_dataset.json",
        ROOT / "experiments/c3/evaluation/dev_references.json",
        split="dev",
        limit_per_type=2,
    )
    holdout_cases = build_cases(
        ROOT / "experiments/c3/results/holdout_dataset.json",
        ROOT / "experiments/c3/evaluation/holdout_references.json",
        split="holdout",
        limit_per_type=None,
    )
    (OUT_DIR / "dev_cases.json").write_text(
        json.dumps(dev_cases, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "holdout_cases.json").write_text(
        json.dumps(holdout_cases, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"Prepared {len(dev_cases)} dev cases and {len(holdout_cases)} holdout cases.")


if __name__ == "__main__":
    main()
