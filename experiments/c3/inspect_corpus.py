"""C3.02 — Inspección de solo lectura del corpus `enterprise-information-search` (0 USD)."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = (
    ROOT
    / "data"
    / "raw"
    / "skillsbench_tasks"
    / "e92b502adf8b304b40fef0ef0471d32ba63be793"
    / "enterprise-information-search"
    / "environment"
    / "DATA"
)


def main() -> None:
    products_dir = DATA / "products"
    product_files = sorted(products_dir.glob("*.json"))
    print(f"Total product files: {len(product_files)}")
    total_bytes = sum(p.stat().st_size for p in product_files)
    print(f"Total product bytes: {total_bytes:,} ({total_bytes / (1024*1024):.2f} MB)")

    sample = json.loads(product_files[0].read_text(encoding="utf-8"))
    print(f"Sample product ({product_files[0].name}) type={type(sample).__name__}")
    if isinstance(sample, dict):
        print("Top-level keys:", list(sample.keys()))
        for k, v in sample.items():
            if isinstance(v, list):
                print(f"  {k}: list len={len(v)}, elem_keys={list(v[0].keys()) if v and isinstance(v[0], dict) else type(v[0]).__name__ if v else 'empty'}")
            elif isinstance(v, dict):
                print(f"  {k}: dict keys={list(v.keys())[:10]}")
            else:
                print(f"  {k}: {type(v).__name__}")

    meta_dir = DATA / "metadata"
    for mp in sorted(meta_dir.glob("*.json")):
        mdata = json.loads(mp.read_text(encoding="utf-8"))
        print(f"Metadata {mp.name}: bytes={mp.stat().st_size:,}, type={type(mdata).__name__}, len={len(mdata)}")
        if isinstance(mdata, list) and mdata and isinstance(mdata[0], dict):
            print(f"  elem keys: {list(mdata[0].keys())}")


if __name__ == "__main__":
    main()
