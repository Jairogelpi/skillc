"""E1.C1.06 — Pruebas de desarrollo del runtime mínimo (`skillc-run`) sobre los casos D01–D06.

Solo usa los casos de **desarrollo** (`evaluation/cases/dev.json`). Los casos reservados no se leen ni se montan:
el verificador se ejecuta con `verify.py`, `reference.py` y `dev.json` montados fichero a fichero.

Qué hace:

1. Compila `skillc-run` (`cargo build --release`).
2. Ejecuta el artefacto congelado sobre D01–D06 en los dos modos de petición, por separado:
   - **texto**: la petición completa del caso, que debe coincidir con la plantilla de `request.json`;
   - **estructurado**: `--param bus_1=… --param bus_2=… --param percent=…`.
   Compara el SHA-256 de `report.json` entre los dos modos.
3. Juzga cada resultado con el verificador ampliado v2 (imagen de evaluación). D06 es inválido: solo un rechazo
   explícito (código ≠ 0 y sin `report.json`) es aceptable.
4. Pruebas de rechazo (todas deben terminar sin ejecutar el programa, salvo el tiempo máximo): texto fuera de la
   plantilla, contrato de salida cambiado, dos líneas en la petición, signo, tipo, parámetro ausente o desconocido,
   entrada ausente, paquete manipulado (ingenuo y con manifiesto recalculado) y tiempo máximo agotado.

Salida: `data/raw/e1_c1/runtime/dev/` (ejecuciones completas) y `experiments/e1_c1/results/runtime/dev_check.{json,md}`
(resumen sin rutas locales).

Uso: python experiments/e1_c1/runtime/dev_check.py
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXP = ROOT / "experiments" / "e1_c1"
EVAL = EXP / "evaluation"
DEV = EVAL / "cases" / "dev.json"
ARTIFACT = ROOT / "data" / "raw" / "e1_c1" / "artifact" / "C1"
MANIFEST = EXP / "results" / "artifact" / "C1" / "manifest.json"
RAW = ROOT / "data" / "raw" / "e1_c1" / "runtime" / "dev"
OUT = EXP / "results" / "runtime"
EVAL_IMAGE = "skillc-e1c1-eval:1"
BIN = ROOT / "target" / "release" / ("skillc-run.exe" if sys.platform == "win32" else "skillc-run")
VERIFIER_TIMEOUT = 3600


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest_sha() -> str:
    """SHA-256 esperado del manifiesto del paquete: el del manifiesto versionado (no el del propio paquete)."""
    return sha(MANIFEST.read_bytes())


def skillc_run(name: str, args: list[str], artifact: Path = ARTIFACT, expect: bool = True) -> dict:
    out = RAW / name
    shutil.rmtree(out, ignore_errors=True)
    cmd = [str(BIN), "--artifact", str(artifact), "--out", str(out), *args]
    if expect:
        cmd += ["--expect-manifest", manifest_sha()]
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    secs = time.perf_counter() - t0
    run = json.loads((out / "run.json").read_text(encoding="utf-8")) if (out / "run.json").is_file() else {}
    report = out / "report.json"
    return {
        "name": name,
        "exit_code": r.returncode,
        "status": run.get("status"),
        "detail": run.get("detail"),
        "rejection": run.get("rejection"),
        "failed_integrity": [c["id"] for c in run.get("integrity", []) if not c["pass"]],
        "steps_executed": len(run.get("steps", [])),
        "report_sha256": sha(report.read_bytes()) if report.is_file() else None,
        "program_wrote": (run.get("effects") or {}).get("written", []),
        "warning_shown": "INDETERMINADA" in r.stderr,
        "client_wall_seconds": round(secs, 2),
        "metrics": run.get("metrics"),
        "out": out,
    }


def verify(case_id: str, network: Path, res: dict) -> dict:
    """Verificador ampliado v2 sobre la salida entregada. `run.json` del verificador: código de salida de
    `skillc-run` y lo que el programa escribió."""
    vdir = res["out"] / "verifier"
    vdir.mkdir(exist_ok=True)
    (vdir / "run.json").write_text(json.dumps({"exit_code": res["exit_code"], "written": res["program_wrote"]}))
    args = ["docker", "run", "--rm", "--name", f"skillc-devcheck-{res['name']}", "--network", "none", "--read-only",
            "--tmpfs", "/tmp",
            "-v", f"{EVAL / 'verify.py'}:/eval/verify.py:ro", "-v", f"{EVAL / 'reference.py'}:/eval/reference.py:ro",
            "-v", f"{DEV}:/eval/dev.json:ro", "-v", f"{network}:/data/network.json:ro",
            "-v", f"{res['out']}:/work:ro", EVAL_IMAGE,
            "python3", "/eval/verify.py", "--case", "/eval/dev.json", "--id", case_id, "--network",
            "/data/network.json", "--report", "/work/report.json", "--run", "/work/verifier/run.json",
            "--version", "2"]  # fmt: skip
    t0 = time.perf_counter()
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=VERIFIER_TIMEOUT)  # fmt: skip
    if r.returncode != 0:
        return {"pass": False, "error": r.stderr.strip().splitlines()[-3:]}
    v = json.loads(r.stdout)
    (vdir / "verdict.json").write_text(json.dumps(v, indent=1))
    return {"pass": v["pass"], "failed_checks": [c["check"] for c in v["checks"] if not c["pass"]],
            "seconds": round(time.perf_counter() - t0, 1)}  # fmt: skip


def params(case: dict) -> list[str]:
    return ["--param", f"bus_1={case['from_bus']}", "--param", f"bus_2={case['to_bus']}",
            "--param", f"percent={case['increase_pct']}"]  # fmt: skip


def tampered_bundles() -> tuple[Path, Path]:
    """Dos copias del paquete con una línea añadida al código compilado: una ingenua y otra con `build.json` y el
    manifiesto recalculados (un atacante coherente). La segunda debe caer por la derivación exacta y, si se pasa
    `--expect-manifest`, también por el manifiesto."""
    out = []
    for kind in ("naive", "consistent"):
        dst = RAW / f"bundle_tampered_{kind}"
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(ARTIFACT, dst)
        build = json.loads((dst / "build.json").read_text(encoding="utf-8"))
        target = build["files"][0]["file"]
        path = dst / "code" / "compiled" / target
        path.write_bytes(path.read_bytes() + b"\nimport os  # added after freezing\n")
        if kind == "consistent":
            build["files"][0]["compiled_sha256"] = sha(path.read_bytes())
            (dst / "build.json").write_text(json.dumps(build, indent=2, ensure_ascii=False), encoding="utf-8")
            man = json.loads((dst / "manifest.json").read_text(encoding="utf-8"))
            for rel in man["files"]:
                man["files"][rel] = sha((dst / rel).read_bytes())
            (dst / "manifest.json").write_text(json.dumps(man, indent=2, ensure_ascii=False), encoding="utf-8")
        out.append(dst)
    return out[0], out[1]


def main() -> None:
    subprocess.run(["cargo", "build", "--release", "--bin", "skillc-run"], cwd=ROOT, check=True)
    RAW.mkdir(parents=True, exist_ok=True)
    cases = json.loads(DEV.read_text(encoding="utf-8"))["cases"]
    assert [c["id"] for c in cases] == ["D01", "D02", "D03", "D04", "D05", "D06"], "solo casos de desarrollo"

    dev = []
    for c in cases:
        network = ROOT / c["network"]["path"]
        assert sha(network.read_bytes()) == c["network"]["sha256"], c["id"]
        req = RAW / f"{c['id']}.request.txt"
        req.write_text(c["request"], encoding="utf-8")
        inp = ["--input", f"network.json={network}"]
        text = skillc_run(f"{c['id']}_text", [*inp, "--request", str(req)])
        struct = skillc_run(f"{c['id']}_structured", [*inp, *params(c)])
        same = text["report_sha256"] == struct["report_sha256"] and text["status"] == struct["status"]
        v_text = verify(c["id"], network, text)
        v_struct = v_text if same else verify(c["id"], network, struct)
        dev.append({"case": c["id"], "valid": c["valid"], "from_bus": c["from_bus"], "to_bus": c["to_bus"],
                    "increase_pct": c["increase_pct"], "network": c["network"]["recipe"],
                    "text": {**strip(text), "verifier_v2": v_text},
                    "structured": {**strip(struct), "verifier_v2": v_struct},
                    "modes_identical": same})  # fmt: skip
        print(f"{c['id']}: texto {text['status']} ({v_text['pass']}), estructurado {struct['status']} "
              f"({v_struct['pass']}), idénticos={same}", flush=True)  # fmt: skip

    d01 = cases[0]
    net01 = ["--input", f"network.json={ROOT / d01['network']['path']}"]

    def text_variant(name: str, old: str, new: str) -> dict:
        assert old in d01["request"], old
        p = RAW / f"{name}.request.txt"
        p.write_text(d01["request"].replace(old, new, 1), encoding="utf-8")
        return skillc_run(name, [*net01, "--request", str(p)])

    def with_params(name: str, pairs: list[str], inputs: list[str] = net01) -> dict:
        return skillc_run(name, [*inputs, *[a for kv in pairs for a in ("--param", kv)]])

    naive, consistent = tampered_bundles()
    probes = [
        ("otra_redaccion", "rejected", text_variant("R01_wording", "transmission line", "power line")),
        ("contrato_de_salida_cambiado", "rejected",
         text_variant("R02_output_contract", '"lmp_by_bus"', '"prices_by_bus"')),
        ("dos_lineas_en_la_peticion", "rejected",
         text_variant("R03_two_lines", "bus 64 to bus 1501", "bus 64 to bus 1501 and bus 1979 to bus 661")),
        ("signo_negativo", "rejected", with_params("R04_negative", ["bus_1=64", "bus_2=1501", "percent=-20"])),
        ("entero_no_entero", "rejected", with_params("R05_type", ["bus_1=64.5", "bus_2=1501", "percent=20"])),
        ("parametro_ausente", "rejected", with_params("R06_missing", ["bus_1=64", "bus_2=1501"])),
        ("parametro_desconocido", "rejected",
         with_params("R07_unknown", ["bus_1=64", "bus_2=1501", "percent=20", "top_k=5"])),
        ("entrada_ausente", "invalid_input", with_params("R08_no_input", ["bus_1=64", "bus_2=1501", "percent=20"], [])),
        ("paquete_manipulado", "refused_artifact",
         skillc_run("R09_tampered_naive", [*net01, *params(d01)], artifact=naive)),
        ("paquete_manipulado_coherente_sin_manifiesto_esperado", "refused_artifact",
         skillc_run("R10_tampered_consistent", [*net01, *params(d01)], artifact=consistent, expect=False)),
        ("tiempo_maximo", "timeout", skillc_run("R11_timeout", [*net01, *params(d01), "--timeout", "1"])),
    ]  # fmt: skip
    leftovers = subprocess.run(["docker", "ps", "-q", "--filter", "name=skillc-run-"], capture_output=True,
                               text=True).stdout.split()  # fmt: skip
    rejections = []
    for label, expected, r in probes:
        ok = r["status"] == expected and r["report_sha256"] is None
        if expected != "timeout":
            ok = ok and r["steps_executed"] == 0
        rejections.append({"probe": label, "expected": expected, "pass": ok, **strip(r)})
        print(f"{label}: {r['status']} (exit {r['exit_code']}) {'OK' if ok else 'FALLO'}", flush=True)

    valid = [d for d in dev if d["valid"]]
    lat = sorted(m["text"]["metrics"]["total_wall_seconds"] for m in valid) + sorted(
        m["structured"]["metrics"]["total_wall_seconds"] for m in valid)
    summary = {
        "artifact_manifest_sha256": manifest_sha(),
        "runtime_binary_sha256": sha(BIN.read_bytes()),
        "cases": "D01–D06 (desarrollo); casos reservados no leídos ni montados",
        "verifier": "evaluation/verify.py v2",
        "dev": dev,
        "dev_pass_text": sum(d["text"]["verifier_v2"]["pass"] for d in dev),
        "dev_pass_structured": sum(d["structured"]["verifier_v2"]["pass"] for d in dev),
        "modes_identical": sum(d["modes_identical"] for d in dev),
        "rejections": rejections,
        "rejections_pass": sum(r["pass"] for r in rejections),
        "containers_left_running": len(leftovers),
        "latency_valid_runs_seconds": {"n": len(lat), "min": round(min(lat), 2), "max": round(max(lat), 2),
                                       "mean": round(sum(lat) / len(lat), 2)},
        "llm_tokens_total": 0,
    }  # fmt: skip
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "dev_check.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (OUT / "dev_check.md").write_text(render(summary), encoding="utf-8")
    print(f"desarrollo: texto {summary['dev_pass_text']}/6, estructurado {summary['dev_pass_structured']}/6, "
          f"modos idénticos {summary['modes_identical']}/6; rechazos {summary['rejections_pass']}/{len(rejections)}")


def strip(r: dict) -> dict:
    """Sin rutas locales."""
    m = r.get("metrics") or {}
    return {k: v for k, v in r.items() if k not in ("out", "metrics", "name")} | {
        "metrics": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in m.items()}}


def render(s: dict) -> str:
    rows = ["| Caso | Válido | Petición | Red | Texto | Estructurado | Informes idénticos | v2 texto | v2 estruct. | Fallos | s (texto) |",
            "| :--- | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | ---: |"]  # fmt: skip
    for d in s["dev"]:
        t, st = d["text"], d["structured"]
        rows.append(f"| {d['case']} | {'sí' if d['valid'] else 'no'} | {d['from_bus']}→{d['to_bus']} "
                    f"{d['increase_pct']} % | {d['network']} | {t['status']} ({t['exit_code']}) | "
                    f"{st['status']} ({st['exit_code']}) | {'sí' if d['modes_identical'] else 'no'} | "
                    f"{'✓' if t['verifier_v2']['pass'] else '✗'} | {'✓' if st['verifier_v2']['pass'] else '✗'} | "
                    f"{', '.join(t['verifier_v2'].get('failed_checks', [])) or '—'} | "
                    f"{t['metrics'].get('total_wall_seconds', 0):.1f} |")  # fmt: skip
    rej = ["| Prueba | Esperado | Obtenido | Salida | Pasos ejecutados | Motivo | OK |",
           "| :--- | :--- | :--- | ---: | ---: | :--- | :---: |"]  # fmt: skip
    for r in s["rejections"]:
        why = (r["rejection"] or {}).get("kind") or ", ".join(r["failed_integrity"]) or (r["detail"] or "")[:60]
        rej.append(f"| {r['probe']} | {r['expected']} | {r['status']} | {r['exit_code']} | {r['steps_executed']} | "
                   f"{why} | {'✓' if r['pass'] else '✗'} |")  # fmt: skip
    lat = s["latency_valid_runs_seconds"]
    return "\n".join([
        "# E1.C1.06 — Pruebas de desarrollo del runtime", "",
        f"Artefacto (manifiesto): `{s['artifact_manifest_sha256']}`. Solo casos de desarrollo D01–D06; los reservados "
        "no se leen ni se montan. Verificador ampliado v2.", "",
        f"**Desarrollo:** texto {s['dev_pass_text']}/6, estructurado {s['dev_pass_structured']}/6, informes "
        f"idénticos entre modos {s['modes_identical']}/6. **Rechazos:** {s['rejections_pass']}/{len(s['rejections'])}. "
        f"Contenedores sin terminar: {s['containers_left_running']}. Tokens de LLM: 0.", "",
        *rows, "", "## Rechazos y fallos controlados", "", *rej, "",
        f"Latencia de extremo a extremo de las ejecuciones válidas (n = {lat['n']}): media {lat['mean']} s, "
        f"mínimo {lat['min']} s, máximo {lat['max']} s.", "",
    ])  # fmt: skip


if __name__ == "__main__":
    main()
