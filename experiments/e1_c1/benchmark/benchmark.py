"""E1.C1.08, parte 2 — Orquesta las líneas base con agente (prerregistro, parte 2).

Subórdenes:
- `schedule`: escribe `schedule.json` con el orden aleatorizado de B0 y B1 (semilla 20261208), en bloques por
  repetición. No llama a la API.
- `b2 [--ext]`: generaciones de B2 (G1–G3; con `--ext`, G4–G5 solo si la regla de coste lo permite). Copia a
  `results/benchmark/b2/Gk/` el manifiesto y el código del programa congelado.
- `agents`: decide por coste el número de repeticiones de B0 (regla prerregistrada), la registra y ejecuta el
  calendario. Si se interrumpe, al relanzarlo continúa: una ejecución ya empezada no se repite.

Todas las llamadas pasan por `run_agent.py`, que reserva el presupuesto antes de cada sesión.

Uso: python -X utf8 -I experiments/e1_c1/benchmark/benchmark.py schedule|b2|agents [--ext]
"""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_agent  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RESULTS = ROOT / "experiments" / "e1_c1" / "results" / "benchmark"
SCHEDULE = HERE / "schedule.json"
SEED = 20261208
CASES = [f"H{i:02d}" for i in range(1, 11)]
AGENT_CAP = 0.43  # tope por sesión de B0 y B1, el mismo del piloto
B2_CAP = 1.25
C_STAR = 0.1679  # coste conservador por ejecución: máximo del piloto (0,146) × 1,15
OPERATIVE = run_agent.GLOBAL_CAP - run_agent.RESERVE  # 13,50 USD


def blocks(b0_reps: int) -> list[list[dict]]:
    """Bloque r = repetición r. Dentro de cada bloque, B0 (si r <= b0_reps) y B1 sobre los 10 casos, barajados."""
    rng = random.Random(SEED)
    out = []
    for r in (1, 2, 3):
        items = [{"method": m, "case": c, "rep": r} for m in ("B0", "B1") if m == "B1" or r <= b0_reps for c in CASES]
        rng.shuffle(items)
        for it in items:
            it["run_id"] = f"{it['method']}_{it['case']}_r{r}"
        out.append(items)
    return out


def schedule() -> None:
    data = {"seed": SEED, "rule": "random.Random(20261208); bloque r = repetición r; se baraja cada bloque en orden",
            "full_b0_3": blocks(3), "reduced_b0_2": blocks(2)}  # fmt: skip
    SCHEDULE.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{sum(map(len, data['full_b0_3']))} ejecuciones (B0 10×3) o {sum(map(len, data['reduced_b0_2']))} (10×2)")


def call(args: list[str]) -> int:
    return subprocess.run([sys.executable, "-X", "utf8", "-I", str(HERE / "run_agent.py"), *args]).returncode


def export_b2(gen: str) -> None:
    run_dir = run_agent.RAW / "runs" / f"B2_{gen}"
    dst = RESULTS / "b2" / gen
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    manifest = meta.get("program_manifest")
    (dst / "program_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    if manifest:
        shutil.copytree(run_dir / "program", dst / "program")


def b2(ext: bool) -> None:
    if ext:
        remaining = OPERATIVE - run_agent.spent()
        need = 2 * B2_CAP * run_agent.OVERSHOOT
        decision = {"remaining_usd": round(remaining, 4), "needed_usd": need, "extend": remaining >= need}
        (RESULTS / "b2_extension_decision.json").write_text(json.dumps(decision, indent=1) + "\n", encoding="utf-8")
        print(decision)
        if not decision["extend"]:
            return
    gens, phase = (["G4", "G5"], "b2x") if ext else (["G1", "G2", "G3"], "b2")
    for gen in gens:
        if (run_agent.RAW / "runs" / f"B2_{gen}").exists():
            print(f"B2_{gen} ya existe: no se repite")
        elif call(["--phase", phase, "--method", "B2", "--run-id", f"B2_{gen}", "--session-cap", str(B2_CAP)]) == 3:
            print(f"B2_{gen}: rechazada por presupuesto")
            continue
        export_b2(gen)


def agents() -> None:
    decision_file = RESULTS / "agents_decision.json"
    if decision_file.exists():
        decision = json.loads(decision_file.read_text(encoding="utf-8"))
    else:
        remaining = OPERATIVE - run_agent.spent()
        b0_reps = 3 if remaining >= 60 * C_STAR else 2 if remaining >= 50 * C_STAR else 1
        decision = {"spent_before_usd": round(run_agent.spent(), 4), "remaining_usd": round(remaining, 4),
                    "c_star_usd": C_STAR, "b0_reps": b0_reps, "b1_reps": 3}  # fmt: skip
        decision_file.parent.mkdir(parents=True, exist_ok=True)
        decision_file.write_text(json.dumps(decision, indent=1) + "\n", encoding="utf-8")
    print(decision, flush=True)
    order = [it for block in blocks(decision["b0_reps"]) for it in block]
    for it in order:
        if (run_agent.RAW / "runs" / it["run_id"]).exists():
            continue
        code = call(["--phase", it["method"].lower(), "--method", it["method"], "--split", "holdout", "--case",
                     it["case"], "--run-id", it["run_id"], "--session-cap", str(AGENT_CAP)])  # fmt: skip
        if code == 3:
            print(f"{it['run_id']}: rechazada por presupuesto (comparación incompleta)", flush=True)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "schedule":
        schedule()
    elif cmd == "b2":
        b2("--ext" in sys.argv)
    elif cmd == "agents":
        agents()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
