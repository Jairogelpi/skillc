"""Cierra el paso 6 del piloto C5.05 en frío ($0.00 API) sobre los artefactos ya generados."""

import json
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments/c5_05"
DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
PROXY_SCRIPT = ROOT / "scripts/c5_05_llm_proxy.py"


def main() -> None:
    mpath = EXP / "pilot_compiled/skillc.manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    manifest["manifest_version"] = "skillc-v1"
    for u in manifest["units"]:
        u["contract"]["allowed_effects"] = [e.upper() for e in u["contract"]["allowed_effects"]]
    import hashlib
    for ex in manifest["executors"]:
        ex["executor"]["profile"]["effects_potential"] = [
            e.upper() for e in ex["executor"]["profile"]["effects_potential"]
        ]
        if "kind" in ex["adapter"]:
            ex["adapter"]["adapter"] = ex["adapter"].pop("kind")
        for art in ex.get("artifacts", []):
            art["sha256"] = hashlib.sha256((EXP / "pilot_compiled" / art["path"]).read_bytes()).hexdigest()
    mpath.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    pol = EXP / "pilot_policy.json"
    pol.write_text(
        json.dumps(
            {
                "granted_effects": ["READ_TASK", "NETWORK"],
                "authorized_verifiers": ["json_valid"],
                "isolation": "container_isolated",
                "allow_unisolated_subprocess": False,
                "principal_scope": {},
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    binp = str(ROOT / "target/debug/skillc.exe")
    sdir = EXP / "pilot_state"
    if sdir.exists():
        shutil.rmtree(sdir)

    reg = subprocess.run(
        [binp, "register", str(EXP / "pilot_compiled"), "--state", str(sdir)],
        capture_output=True,
        text=True,
        timeout=30,
    )
    print("REGISTER:", reg.returncode, reg.stdout.strip(), reg.stderr.strip())
    assert reg.returncode == 0, f"register failed: {reg.stderr}"

    # 1. Plan real con umbral prerregistrado min_quality = 0.40 (esperado: Abstain rc=3 porque 1/3 -> Wilson 0.0615 < 0.40)
    plan_real = subprocess.run(
        [
            binp,
            "plan",
            "enterprise-artifact-search-c505",
            "--policy",
            str(pol),
            "--horizon",
            "100",
            "--state",
            str(sdir),
            "--docker-image",
            DOCKER_IMAGE,
            "--llm-exec-cmd",
            f"{sys.executable} {PROXY_SCRIPT} --mode exec",
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    print("PLAN_REAL (min_q=0.40) rc=", plan_real.returncode)
    print(plan_real.stdout[:1200])
    if plan_real.stderr.strip():
        print("PLAN_REAL stderr:", plan_real.stderr.strip())

    # 2. Verificación en frío de selección multi-estrategia (min_q=0.05 en copia temporal):
    # confirma que StrategyOptimizer elige automáticamente cand_c sobre cand_b por menor coste real.
    with tempfile.TemporaryDirectory() as tmp:
        tmp_p = Path(tmp)
        c_copy = tmp_p / "compiled"
        s_copy = tmp_p / "state"
        shutil.copytree(EXP / "pilot_compiled", c_copy)
        m2 = json.loads((c_copy / "skillc.manifest.json").read_text(encoding="utf-8"))
        m2["default_constraints"]["min_quality"] = 0.05
        (c_copy / "skillc.manifest.json").write_text(
            json.dumps(m2, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        r_reg2 = subprocess.run(
            [binp, "register", str(c_copy), "--state", str(s_copy)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert r_reg2.returncode == 0, r_reg2.stderr
        plan_sel = subprocess.run(
            [
                binp,
                "plan",
                "enterprise-artifact-search-c505",
                "--policy",
                str(pol),
                "--horizon",
                "100",
                "--state",
                str(s_copy),
                "--docker-image",
                DOCKER_IMAGE,
                "--llm-exec-cmd",
                f"{sys.executable} {PROXY_SCRIPT} --mode exec",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        print("PLAN_SELECTION_CHECK (min_q=0.05) rc=", plan_sel.returncode)
        print(plan_sel.stdout[:1200])
        if plan_sel.stderr.strip():
            print("PLAN_SELECTION_CHECK stderr:", plan_sel.stderr.strip())

    # Contabilidad exacta desde pilot_ledger.jsonl
    ledger_entries = [
        json.loads(line)
        for line in (EXP / "pilot_ledger.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    total_spent = round(sum(e["cost_usd"] for e in ledger_entries if e["status"] == "ok"), 6)
    synth_ok = [e["cost_usd"] for e in ledger_entries[1:] if e["phase"] == "synthesis" and e["status"] == "ok"]
    exec_ok = [e["cost_usd"] for e in ledger_entries if e["phase"] == "dev_eval" and e["status"] == "ok"]
    avg_synth = statistics.mean(synth_ok)
    avg_exec = statistics.mean(exec_ok)

    # Proyección realista del experimento completo (10 síntesis + 153 exec para dev n=9; 135 exec para dev n=6)
    proj_n9 = round(10 * avg_synth + 153 * avg_exec, 4)
    proj_n6 = round(10 * avg_synth + 135 * avg_exec, 4)

    summary = {
        "pilot_hard_cap_usd": 0.05,
        "total_spent_usd": total_spent,
        "spent_excluding_initial_truncated_attempt_usd": round(total_spent - ledger_entries[0]["cost_usd"], 6),
        "within_cap": total_spent <= 0.05,
        "holdout_v2_opened": False,
        "ledger_calls_ok": sum(1 for e in ledger_entries if e["status"] == "ok"),
        "ledger_calls_blocked": sum(1 for e in ledger_entries if e["status"] == "blocked_preflight"),
        "dev_pilot_metrics": {
            "cand_b": {"pass": "1/3", "wilson_lower_95": 0.0615, "mean_f1": 0.4667, "em": "1/3", "synth_usd": 0.005002, "eval_usd": 0.006034, "mean_exec_usd": 0.002011},
            "cand_c": {"pass": "1/3", "wilson_lower_95": 0.0615, "mean_f1": 0.5758, "em": "1/3", "synth_usd": 0.005911, "eval_usd": 0.003047, "mean_exec_usd": 0.001016},
            "b2_strong": {"pass": "1/3", "wilson_lower_95": 0.0615, "mean_f1": 0.6498, "em": "1/3", "synth_usd": 0.008260, "eval_usd": 0.006673, "mean_exec_usd": 0.002224},
        },
        "skillc_plan_preregistered_min_q_0_40": {
            "rc": plan_real.returncode,
            "stdout": plan_real.stdout.strip(),
            "stderr": plan_real.stderr.strip(),
        },
        "skillc_plan_selection_verification_min_q_0_05": {
            "rc": plan_sel.returncode,
            "stdout": plan_sel.stdout.strip(),
            "stderr": plan_sel.stderr.strip(),
        },
        "measured_avg_synth_usd": round(avg_synth, 6),
        "measured_avg_exec_usd": round(avg_exec, 6),
        "projected_full_experiment_dev_n9_usd": proj_n9,
        "projected_full_experiment_dev_n6_usd": proj_n6,
        "fits_40_cent_cap_dev_n9": proj_n9 <= 0.40,
        "fits_40_cent_cap_dev_n6": proj_n6 <= 0.40,
    }
    (EXP / "pilot_results.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"\nTOTAL_SPENT=${total_spent:.6f} | PROJ_N9=${proj_n9:.4f} | PROJ_N6=${proj_n6:.4f}")


if __name__ == "__main__":
    main()
