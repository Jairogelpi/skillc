"""C2.02.05.02 — Prepara el corpus local de `organize-messy-files`, detecta duplicados y congela dev/holdout.

1. Descarga los 100 PDFs listados en `download_papers.sh` (caché local en `data/raw/c2_02/papers/`, no versionado)
   y copia `DAMOP.pptx`, `paper_file_1.docx` y `paper_file_2.docx`.
2. Ejecuta la extracción determinista `U_extract` (pypdf págs. 1-3 para PDF; zipfile+XML para DOCX/PPTX)
   y guarda los textos en `data/raw/c2_02/extracted/` con métricas de latencia.
3. Comprueba duplicados exactos (SHA-256), versiones del mismo arXiv ID y documentos muy cercanos (Jaccard >= 0,70
   sobre tokens del título/extracto) para evitar contaminación entre desarrollo y evaluación reservada.
4. Congela una partición estratificada por categoría (`dev`: 52, `holdout`: 51, semilla 20261208) en
   `experiments/c2_02/evaluation/split.json` (versionado, sin textos ni rutas locales).

Uso: .venv/Scripts/python.exe -X utf8 -I experiments/c2_02/prepare_corpus.py
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import random
import re
import shutil
import time
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
TASK_DIR = ROOT / "data" / "raw" / "skillsbench_tasks" / "e92b502adf8b304b40fef0ef0471d32ba63be793" / "organize-messy-files"
PAPERS_DIR = ROOT / "data" / "raw" / "c2_02" / "papers"
EXTRACTED_DIR = ROOT / "data" / "raw" / "c2_02" / "extracted"
EVAL_DIR = Path(__file__).resolve().parent / "evaluation"
SEED = 20261208


def load_ground_truth() -> dict[str, str]:
    """Lee FILE_TO_SUBJECT del verificador original (solo para construir el split en evaluation/)."""
    src = (TASK_DIR / "verifier" / "test_outputs.py").read_text(encoding="utf-8")
    ns: dict = {}
    # Extrae solo las constantes de etiquetas hasta EXPECTED_TOTAL_FILES sin importar pytest/PyPDF2.
    head = src.split("EXPECTED_TOTAL_FILES")[0]
    head = "\n".join(
        line for line in head.splitlines()
        if not line.startswith(("import ", "from "))
    )
    exec(head, ns)  # noqa: S102
    return dict(ns["FILE_TO_SUBJECT"])


def download_one(url: str) -> tuple[str, int]:
    name = url.rsplit("/", 1)[-1]
    if not name.endswith(".pdf"):
        name += ".pdf"
    dest = PAPERS_DIR / name
    if dest.exists() and dest.stat().st_size > 1024:
        return name, dest.stat().st_size
    req = urllib.request.Request(url, headers={"User-Agent": "skillc-research/0.1 (academic benchmark)"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                data = resp.read()
            if len(data) > 1024 and data[:4] == b"%PDF":
                dest.write_bytes(data)
                return name, len(data)
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"no se pudo descargar {url}")


def extract_text(path: Path) -> tuple[str, float]:
    t0 = time.perf_counter()
    ext = path.suffix.lower()
    text = ""
    if ext == ".pdf":
        reader = PdfReader(str(path))
        chunks = []
        for page in reader.pages[:3]:
            chunks.append(page.extract_text() or "")
        text = "\n".join(chunks)
    elif ext in (".docx", ".pptx"):
        chunks = []
        with zipfile.ZipFile(path) as zf:
            xml_names = sorted(
                n for n in zf.namelist()
                if (ext == ".docx" and n.startswith("word/") and n.endswith(".xml"))
                or (ext == ".pptx" and n.startswith("ppt/slides/slide") and n.endswith(".xml"))
            )
            for name in xml_names:
                root = ET.fromstring(zf.read(name))
                chunks.append(" ".join(t.strip() for t in root.itertext() if t and t.strip()))
        text = "\n".join(chunks)
    ms = (time.perf_counter() - t0) * 1000.0
    return text, ms


def token_set(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", text[:2500].lower()))


def main() -> None:
    PAPERS_DIR.mkdir(parents=True, exist_ok=True)
    EXTRACTED_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Copiar los 3 ficheros Office.
    for office in ("DAMOP.pptx", "paper_file_1.docx", "paper_file_2.docx"):
        src = TASK_DIR / "environment" / office
        dst = PAPERS_DIR / office
        if not dst.exists():
            shutil.copy2(src, dst)

    # 2. Descargar los 100 PDFs de download_papers.sh.
    sh = (TASK_DIR / "environment" / "download_papers.sh").read_text(encoding="utf-8")
    urls = re.findall(r"https://arxiv\.org/pdf/\S+", sh)
    assert len(urls) == 100, f"esperadas 100 URLs, encontradas {len(urls)}"

    print(f"Descargando/verificando {len(urls)} PDFs...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(download_one, urls))
    print(f"PDFs listos: {len(results)}")

    gt = load_ground_truth()
    assert len(gt) == 103, f"esperados 103 ficheros en ground truth, encontrados {len(gt)}"

    # 3. Extracción determinista y huellas.
    records = []
    latencies = []
    shas: dict[str, list[str]] = {}
    base_ids: dict[str, list[str]] = {}
    tokens: dict[str, set[str]] = {}

    for fname in sorted(gt):
        fpath = PAPERS_DIR / fname
        assert fpath.exists(), f"falta {fname}"
        raw = fpath.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        shas.setdefault(digest, []).append(fname)
        base_id = re.sub(r"v\d+\.pdf$", "", fname)
        base_ids.setdefault(base_id, []).append(fname)

        txt, ms = extract_text(fpath)
        latencies.append(ms)
        (EXTRACTED_DIR / f"{fname}.txt").write_text(txt, encoding="utf-8")
        tokens[fname] = token_set(txt)
        records.append({
            "filename": fname,
            "sha256": digest,
            "bytes": len(raw),
            "ext": fpath.suffix.lower(),
            "extracted_chars": len(txt),
            "extract_ms": round(ms, 2),
            "label": gt[fname],
        })

    # 4. Detección de duplicados exactos, versiones del mismo arXiv y pares cercanos (Jaccard >= 0,70).
    exact_dups = [v for v in shas.values() if len(v) > 1]
    same_arxiv = [v for v in base_ids.values() if len(v) > 1]
    near_dups = []
    names = sorted(gt)
    for i, a in enumerate(names):
        ta = tokens[a]
        if len(ta) < 20:
            continue
        for b in names[i + 1:]:
            tb = tokens[b]
            if len(tb) < 20:
                continue
            j = len(ta & tb) / len(ta | tb)
            if j >= 0.70:
                near_dups.append({"a": a, "b": b, "jaccard": round(j, 3)})

    # 5. Partición estratificada dev (52) / holdout (51), semilla 20261208.
    rng = random.Random(SEED)
    by_label: dict[str, list[dict]] = {}
    for rec in records:
        by_label.setdefault(rec["label"], []).append(rec)

    dev_files, holdout_files = [], []
    for label in sorted(by_label):
        items = list(by_label[label])
        rng.shuffle(items)
        # Mitad en dev (redondeando arriba para la categoría de 23 -> 12 dev / 11 holdout; 10/10 en las de 20).
        cut = (len(items) + 1) // 2
        for r in items[:cut]:
            r["split"] = "dev"
            dev_files.append(r)
        for r in items[cut:]:
            r["split"] = "holdout"
            holdout_files.append(r)

    latencies.sort()
    p50 = round(latencies[len(latencies) // 2], 2)
    p95 = round(latencies[int(0.95 * len(latencies)) - 1], 2)

    split_out = {
        "seed": SEED,
        "task": "organize-messy-files",
        "total_documents": len(records),
        "dev_count": len(dev_files),
        "holdout_count": len(holdout_files),
        "dedup_audit": {
            "exact_sha256_duplicates": exact_dups,
            "same_arxiv_base_id": same_arxiv,
            "near_duplicates_jaccard_ge_0_70": near_dups,
        },
        "u_extract_summary": {
            "non_empty_count": sum(1 for r in records if r["extracted_chars"] > 0),
            "empty_count": sum(1 for r in records if r["extracted_chars"] == 0),
            "latency_p50_ms": p50,
            "latency_p95_ms": p95,
        },
        "documents": sorted(records, key=lambda r: r["filename"]),
    }
    out_path = EVAL_DIR / "split.json"
    out_path.write_text(json.dumps(split_out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Split congelado -> {out_path}")
    print(f"dev={len(dev_files)}, holdout={len(holdout_files)}, exact_dups={len(exact_dups)}, same_arxiv={len(same_arxiv)}, near_dups={len(near_dups)}")
    print(f"U_extract: non_empty={split_out['u_extract_summary']['non_empty_count']}/103, p50={p50} ms, p95={p95} ms")


if __name__ == "__main__":
    main()
