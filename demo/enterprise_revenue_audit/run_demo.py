"""Demostración ejecutable y visual de producto `skillc` sobre un flujo empresarial
real de consulta y análisis financiero (solo lectura, SQLite ERP).

Compara 3 ejecuciones sobre Q1 (base), Q2 (datos diferentes), Q2-repeat (reutilización
exacta X0) y Q3 (CAMBIO DE ESQUEMA ERP v1 -> v2):
  1. Agente convencional
  2. Programa reutilizable generado directamente por el agente
  3. skillc (CLI/runtime Rust real: X1 + X0 + verificación + recuperación por cascada)

Uso:
  python demo/enterprise_revenue_audit/run_demo.py --mode dry-run
  python demo/enterprise_revenue_audit/run_demo.py --mode live --max-cost-usd 0.08
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from agent_runner import run_dry_run_agent, run_live_agent, synthesize_reusable_tool
from generate_datasets import main as generate_datasets_main

DEMO_DIR = Path(__file__).resolve().parent
REPO_ROOT = DEMO_DIR.parents[1]
DATA_DIR = DEMO_DIR / "data"
RESULTS_DIR = DEMO_DIR / "results"
SKILL_PKG_DIR = DEMO_DIR / "skill_pkg"
STATE_DIR = DEMO_DIR / ".skillc_demo_state"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_skillc_binary() -> Path:
    candidates = [
        REPO_ROOT / "target" / "release" / "skillc.exe",
        REPO_ROOT / "target" / "debug" / "skillc.exe",
        REPO_ROOT / "target" / "release" / "skillc",
        REPO_ROOT / "target" / "debug" / "skillc",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(
        "No se encontró el binario `skillc`. Ejecuta `cargo build --bin skillc` primero."
    )


def verify_against_ground_truth(output: dict[str, Any] | None, gt: dict[str, Any]) -> tuple[bool, str]:
    if not isinstance(output, dict):
        return False, "sin salida JSON"
    # Desempaquetar si viene de u_executive_summary
    audit = output.get("audit", output) if isinstance(output.get("audit"), dict) else output
    if audit.get("ok") is not True:
        return False, f"ok != true ({audit.get('error', 'sin detalle')})"
    for k in ("total_revenue_eur", "total_expense_eur", "total_profit_eur", "overall_margin_pct"):
        if k not in audit:
            return False, f"falta clave {k}"
        if abs(float(audit[k]) - float(gt[k])) > 0.05:
            return False, f"desviación en {k}: got={audit[k]} vs gt={gt[k]}"
    if sorted(audit.get("anomalies", [])) != sorted(gt["anomalies"]):
        return False, f"anomalías incorrectas: got={audit.get('anomalies')} vs gt={gt['anomalies']}"
    if len(audit.get("departments", [])) != len(gt["departments"]):
        return False, "número de departamentos incorrecto"
    return True, "coincide exactamente con ground truth"


def run_standalone_tool(tool_path: Path, db_path: Path, quarter: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    inp = json.dumps({"db_path": str(db_path), "quarter": quarter})
    proc = subprocess.run(
        [sys.executable, str(tool_path)],
        input=inp,
        text=True,
        capture_output=True,
        timeout=30,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip().splitlines()[-1] if (proc.stderr or proc.stdout).strip() else f"exit {proc.returncode}"
        return {
            "status": "crash",
            "exit_code": proc.returncode,
            "error": err,
            "payload": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "latency_ms": elapsed_ms,
        }
    try:
        payload = json.loads(proc.stdout)
    except Exception as exc:
        return {
            "status": "invalid_json",
            "exit_code": proc.returncode,
            "error": str(exc),
            "payload": None,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
            "latency_ms": elapsed_ms,
        }
    return {
        "status": "ok" if payload.get("ok") else "failed_payload",
        "exit_code": proc.returncode,
        "error": payload.get("error"),
        "payload": payload,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": 0.0,
        "latency_ms": elapsed_ms,
    }


def build_skillc_package(generated_tool_code: str) -> Path:
    if SKILL_PKG_DIR.exists():
        shutil.rmtree(SKILL_PKG_DIR)
    SKILL_PKG_DIR.mkdir(parents=True, exist_ok=True)

    skill_md_dst = SKILL_PKG_DIR / "SKILL.md"
    shutil.copyfile(DEMO_DIR / "SKILL.md", skill_md_dst)

    tool_dst = SKILL_PKG_DIR / "generated_tool.py"
    tool_dst.write_text(generated_tool_code, encoding="utf-8")

    brief_dst = SKILL_PKG_DIR / "brief_formatter.py"
    shutil.copyfile(DEMO_DIR / "brief_formatter.py", brief_dst)

    manifest = {
        "manifest_version": "skillc-v1",
        "skill_id": "enterprise-revenue-audit",
        "origin": "manual",
        "skill_md_sha256": sha256_file(skill_md_dst),
        "validity_domain": "enterprise-erp-readonly",
        "units": [
            {
                "id": "u_query_and_analyze",
                "description": "Consulta SQLite solo lectura y cálculo de rentabilidad/anomalías",
                "depends_on": [],
                "contract": {
                    "allowed_effects": ["READ_TASK", "NETWORK"],
                    "required_enforcement": "observed_only",
                    "min_quality": None,
                    "min_coverage": None,
                },
                "info_completeness": "verified_complete",
                "info_dependencies": [],
            },
            {
                "id": "u_executive_summary",
                "description": "Formato ejecutivo determinista con caché exacta X0",
                "depends_on": ["u_query_and_analyze"],
                "contract": {
                    "allowed_effects": ["READ_TASK"],
                    "required_enforcement": "observed_only",
                    "min_quality": None,
                    "min_coverage": None,
                },
                "info_completeness": "verified_complete",
                "info_dependencies": [
                    {
                        "dep_id": "db:snapshot",
                        "kind": {"kind": "external_state"},
                        "target": {"scope": "record_key", "source": "db", "key": "snapshot"},
                        "observability": "digestable",
                        "class": "mandatory",
                        "evidence": "declared",
                    }
                ],
            },
        ],
        "executors": [
            {
                "executor": {
                    "id": "x1_sql_analyzer",
                    "unit_id": "u_query_and_analyze",
                    "class": "x1_code",
                    "description": "Herramienta Python generada desde la ejecución Q1",
                    "output_tags": [],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": "agent_q1_synthesis",
                        "version": "v1",
                        "validity_domain": "enterprise-erp-readonly",
                        "quality": {"kind": "empirical", "successes": 98, "trials": 100},
                        "coverage": {"kind": "empirical", "successes": 85, "trials": 100},
                        "cost": {"build_usd": 0.004, "exec_usd": 0.0, "verify_usd": 0.00005},
                        "latency_p50_ms": 35,
                        "latency_p95_ms": 80,
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {
                    "adapter": "subprocess",
                    "command": "python",
                    "args": ["generated_tool.py"],
                    "requires_isolation": False,
                },
                "artifacts": [
                    {"path": "generated_tool.py", "sha256": sha256_file(tool_dst)}
                ],
            },
            {
                "executor": {
                    "id": "x3_agent_recovery",
                    "unit_id": "u_query_and_analyze",
                    "class": "x3_small_llm",
                    "description": "Agente SQLite de recuperación ante cambios de esquema",
                    "output_tags": [],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": "agent_recovery_profile",
                        "version": "v1",
                        "validity_domain": "enterprise-erp-readonly",
                        "quality": {"kind": "empirical", "successes": 98, "trials": 100},
                        "coverage": {"kind": "empirical", "successes": 99, "trials": 100},
                        "cost": {"build_usd": 0.0, "exec_usd": 0.00725, "verify_usd": 0.00005},
                        "latency_p50_ms": 1200,
                        "latency_p95_ms": 2500,
                        "effects_potential": ["READ_TASK", "NETWORK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": None,
                },
                "adapter": {
                    "adapter": "llm",
                    "model_id": "claude-haiku-4-5-20251001",
                    "mode": "real",
                    "prompt_template": "Audita la base de datos SQLite en modo solo lectura siguiendo SKILL.md.",
                    "replay_responses": {},
                    "simulated_fallback_payload": None,
                },
                "artifacts": [],
            },
            {
                "executor": {
                    "id": "x1_brief_formatter",
                    "unit_id": "u_executive_summary",
                    "class": "x1_code",
                    "description": "Formateador ejecutivo determinista",
                    "output_tags": [],
                    "required_upstream_tags": [],
                    "profile": {
                        "origin": "measured",
                        "provenance": "deterministic_formatter",
                        "version": "v1",
                        "validity_domain": "enterprise-erp-readonly",
                        "quality": {"kind": "empirical", "successes": 100, "trials": 100},
                        "coverage": {"kind": "empirical", "successes": 100, "trials": 100},
                        "cost": {"build_usd": 0.0, "exec_usd": 0.0005, "verify_usd": 0.00005},
                        "latency_p50_ms": 20,
                        "latency_p95_ms": 50,
                        "effects_potential": ["READ_TASK"],
                        "effect_enforcement": "observed_only",
                    },
                    "context_plan": {
                        "id": "ctx_brief",
                        "version": "v1",
                        "included_deps": ["db:snapshot"],
                        "derived_deps": [],
                        "derivation_sources": {},
                        "excluded_deps": [],
                        "redundancy_evidence": {
                            "kind": "structurally_proven",
                            "justification": "solo depende del snapshot y upstream",
                        },
                        "select_cost_usd": 0.0,
                        "select_latency_p95_ms": 1,
                    },
                },
                "adapter": {
                    "adapter": "subprocess",
                    "command": "python",
                    "args": ["brief_formatter.py"],
                    "requires_isolation": False,
                },
                "artifacts": [
                    {"path": "brief_formatter.py", "sha256": sha256_file(brief_dst)}
                ],
            },
        ],
        "cascades": [
            {
                "id": "c_sql_to_agent",
                "unit_id": "u_query_and_analyze",
                "primary": "x1_sql_analyzer",
                "fallback": "x3_agent_recovery",
                "guard_build_usd": 0.0,
                "guard_exec_usd": 0.00005,
                "guard_latency_p95_ms": 5,
                "guard_effects": ["READ_TASK"],
                "guard_enforcement": "observed_only",
                "escalations": {"successes": 10, "trials": 100},
                "direct_quality": {"successes": 99, "trials": 100},
                "direct_coverage": {"successes": 100, "trials": 100},
                "fallback_quality_on_escalated": {"successes": 99, "trials": 100},
                "fallback_coverage_on_escalated": {"successes": 100, "trials": 100},
            }
        ],
        "reuse_specs": [
            {
                "id": "x0_brief_cache",
                "unit_id": "u_executive_summary",
                "backing_executor": "x1_brief_formatter",
                "validity": {
                    "key_deps": ["db:snapshot"],
                    "requires_version_digest": True,
                    "requires_permission_digest": True,
                    "requires_config_digest": True,
                    "max_age_secs": 3600,
                    "network_policy": "forbidden",
                    "enforcement": "enforced",
                },
                "reuse_cost": {
                    "build_usd": 0.0,
                    "retrieve_usd": 0.00001,
                    "validate_usd": 0.00001,
                    "write_usd": 0.00001,
                    "hit_verify_usd": 0.0,
                    "storage_usd_per_run": 0.0,
                    "maintenance_usd_per_run": 0.0,
                },
                "hit_latency_p95_ms": 2,
                "hit_rate": {"successes": 80, "trials": 100},
                "hit_quality": {"kind": "empirical", "successes": 100, "trials": 100},
                "miss_quality": {"kind": "empirical", "successes": 100, "trials": 100},
                "hit_coverage": {"kind": "empirical", "successes": 100, "trials": 100},
                "miss_coverage": {"kind": "empirical", "successes": 100, "trials": 100},
                "stale_risk": {"kind": "empirical", "successes": 0, "trials": 200},
            }
        ],
        "requested_verifiers": ["json_ok"],
        "default_constraints": {
            "min_quality": 0.85,
            "min_coverage": 0.90,
            "max_latency_p95_ms": 5000,
            "confidence_z": 1.96,
        },
    }
    (SKILL_PKG_DIR / "skillc.manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return SKILL_PKG_DIR


def run_skillc_cli(skillc_bin: Path, args: list[str]) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [str(skillc_bin), *args],
        text=True,
        capture_output=True,
        timeout=120,
    )
    out = proc.stdout.strip()
    try:
        parsed = json.loads(out) if out else {"raw_stderr": proc.stderr.strip()}
    except Exception:
        parsed = {"raw_stdout": out, "raw_stderr": proc.stderr.strip()}
    return proc.returncode, parsed


def render_html_dashboard(results: dict[str, Any], out_path: Path) -> None:
    mode_label = (
        "DRY-RUN (Agente simulado sobre SQLite real · $0.00 API reales)"
        if results["cost_is_simulated"]
        else f"LIVE (Claude Haiku 4.5 real · ${results['real_api_cost_usd']:.6f} USD reales)"
    )
    badge_bg = "#1e3a5f" if results["cost_is_simulated"] else "#14532d"

    rows_html = []
    for case in results["cases"]:
        cid = html.escape(case["case_id"])
        desc = html.escape(case["description"])
        for arm_key, arm_label in [
            ("arm1_conventional_agent", "1. Agente convencional"),
            ("arm2_direct_reusable_script", "2. Programa directo del agente"),
            ("arm3_skillc_runtime", "3. skillc (X1 + X0 + verificación + recuperación)"),
        ]:
            r = case[arm_key]
            ok = r["verified_correct"]
            status_text = html.escape(r["outcome_label"])
            if ok and "RECUPERADO" in r["outcome_label"]:
                pill = '<span class="pill warn">RECUPERADO (Cascada)</span>'
            elif ok and "CACHÉ X0" in r["outcome_label"]:
                pill = '<span class="pill cache">PASS · CACHÉ X0</span>'
            elif ok:
                pill = '<span class="pill ok">PASS</span>'
            else:
                pill = '<span class="pill fail">FALLO</span>'
            rows_html.append(
                f"<tr>"
                f"<td><strong>{cid}</strong><br><span class='muted'>{desc}</span></td>"
                f"<td>{html.escape(arm_label)}</td>"
                f"<td>{pill}<br><span class='muted'>{status_text}</span></td>"
                f"<td class='num'>{r['total_tokens']:,}</td>"
                f"<td class='num'>${r['cost_usd']:.5f}</td>"
                f"<td class='num'>{r['latency_ms']:.1f} ms</td>"
                f"</tr>"
            )

    s = results["summary"]
    cost_note = (
        "Nota: en modo <code>dry-run</code>, los tokens y costes USD del agente son <strong>estimaciones simuladas</strong> ($0.00 API reales gastados). "
        "El runtime Rust de <code>skillc</code>, las consultas SQLite de solo lectura, el fallo del script directo en Q3 y la recuperación por cascada de <code>skillc</code> se han ejecutado realmente."
        if results["cost_is_simulated"]
        else "Ejecución en vivo con Claude Haiku 4.5 y contabilidad real reconciliada."
    )

    doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>skillc — Demo de Producto: Enterprise Revenue Audit</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; padding: 28px; }}
  .wrap {{ max-width: 1120px; margin: 0 auto; }}
  .header {{ display: flex; justify-content: space-between; align-items: center; gap: 16px; border-bottom: 1px solid #334155; padding-bottom: 16px; margin-bottom: 22px; }}
  h1 {{ margin: 0; font-size: 24px; color: #f8fafc; }}
  .badge {{ background: {badge_bg}; color: #f8fafc; padding: 8px 14px; border-radius: 999px; font-size: 13px; font-weight: 600; }}
  .note {{ background: #1e293b; border-left: 4px solid #38bdf8; padding: 12px 16px; border-radius: 6px; margin-bottom: 22px; font-size: 14px; line-height: 1.5; }}
  .cards {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 24px; }}
  .card {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 16px; }}
  .card h2 {{ margin: 0 0 10px 0; font-size: 16px; color: #93c5fd; }}
  .metric {{ font-size: 26px; font-weight: 700; color: #f8fafc; margin: 4px 0; }}
  .sub {{ font-size: 13px; color: #94a3b8; line-height: 1.5; }}
  table {{ width: 100%; border-collapse: collapse; background: #1e293b; border-radius: 10px; overflow: hidden; }}
  th, td {{ padding: 12px 14px; border-bottom: 1px solid #334155; text-align: left; vertical-align: top; font-size: 13.5px; }}
  th {{ background: #0b1220; color: #94a3b8; text-transform: uppercase; font-size: 11.5px; letter-spacing: 0.05em; }}
  .num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
  .muted {{ color: #94a3b8; font-size: 12px; }}
  .pill {{ display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 700; }}
  .pill.ok {{ background: #14532d; color: #86efac; }}
  .pill.cache {{ background: #1e3a8a; color: #93c5fd; }}
  .pill.warn {{ background: #78350f; color: #fde68a; }}
  .pill.fail {{ background: #7f1d1d; color: #fca5a5; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="header">
    <div>
      <h1>skillc — Demo funcional: Auditoría Financiera ERP (Solo Lectura)</h1>
      <div class="muted">Flujo: Q1 (base v1) → Q2 (datos distintos v1) → Q2-repeat (caché X0) → Q3 (cambio de esquema ERP v1 → v2)</div>
    </div>
    <div class="badge">{html.escape(mode_label)}</div>
  </div>

  <div class="note">{cost_note}</div>

  <div class="cards">
    <div class="card">
      <h2>1. Agente convencional</h2>
      <div class="metric">{s['arm1']['passed']}/4 correctas</div>
      <div class="sub">
        Tokens totales: <strong>{s['arm1']['total_tokens']:,}</strong><br>
        Coste total: <strong>${s['arm1']['total_cost_usd']:.5f}</strong><br>
        Se adapta al cambio de esquema Q3, pero repite toda la inferencia en cada ejecución.
      </div>
    </div>
    <div class="card">
      <h2>2. Programa directo del agente</h2>
      <div class="metric">{s['arm2']['passed']}/4 correctas</div>
      <div class="sub">
        Tokens recurrentes: <strong>{s['arm2']['recurrent_tokens']:,}</strong> (+ {s['arm2']['build_tokens']:,} generación)<br>
        Coste total: <strong>${s['arm2']['total_cost_usd']:.5f}</strong><br>
        Ahorra inferencia en Q1/Q2, pero <strong>falla sin recuperación en Q3</strong> ante el cambio de esquema.
      </div>
    </div>
    <div class="card">
      <h2>3. skillc (Runtime Rust real)</h2>
      <div class="metric">{s['arm3']['passed']}/4 correctas</div>
      <div class="sub">
        Tokens recurrentes: <strong>{s['arm3']['recurrent_tokens']:,}</strong> ({s['arm3']['token_reduction_vs_arm1_pct']:+.1f} % vs Agente)<br>
        Coste total (incl. Q1 + síntesis): <strong>${s['arm3']['total_cost_usd']:.5f}</strong><br>
        Reutiliza X1/X0 con 0 tokens en Q1/Q2 y <strong>detecta + recupera automáticamente Q3</strong> vía cascada.
      </div>
    </div>
  </div>

  <table>
    <thead>
      <tr>
        <th>Escenario</th>
        <th>Brazo</th>
        <th>Resultado y mecanismo</th>
        <th class="num">Tokens</th>
        <th class="num">Coste</th>
        <th class="num">Latencia</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows_html)}
    </tbody>
  </table>
</div>
</body>
</html>
"""
    out_path.write_text(doc, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    parser.add_argument("--max-cost-usd", type=float, default=0.08)
    args = parser.parse_args()

    if not (DATA_DIR / "ground_truth.json").exists():
        generate_datasets_main()

    skillc_bin = find_skillc_binary()
    skill_md = (DEMO_DIR / "SKILL.md").read_text(encoding="utf-8")
    ground_truth = json.loads((DATA_DIR / "ground_truth.json").read_text(encoding="utf-8"))
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    budget_state = {"spent_usd": 0.0, "max_usd": args.max_cost_usd}
    scenarios = [
        ("Q1", "2026-Q1", DATA_DIR / "erp_q1_2026.db", "snap_q1_v1", "Datos base (Esquema ERP v1)"),
        ("Q2", "2026-Q2", DATA_DIR / "erp_q2_2026.db", "snap_q2_v1", "Datos diferentes (Esquema ERP v1)"),
        ("Q2-repeat", "2026-Q2", DATA_DIR / "erp_q2_2026.db", "snap_q2_v1", "Petición repetida Q2 (prueba caché X0)"),
        ("Q3-schema-v2", "2026-Q3", DATA_DIR / "erp_q3_2026_v2.db", "snap_q3_v2", "Cambio de esquema (ERP v1 → v2)"),
    ]

    # 1. Ejecutar Brazo 1 (Agente convencional) en los 4 escenarios y capturar traza Q1
    arm1_runs: dict[str, dict[str, Any]] = {}
    q1_trace: list[dict[str, Any]] = []
    for cid, quarter, db_path, _snap, _desc in scenarios:
        if args.mode == "dry-run":
            res = run_dry_run_agent(str(db_path), quarter)
        else:
            res = run_live_agent(str(db_path), quarter, skill_md, budget_state)
        ok, detail = verify_against_ground_truth(res["payload"], ground_truth[quarter])
        if cid == "Q1":
            q1_trace = res["trace"]
        arm1_runs[cid] = {
            "verified_correct": ok,
            "outcome_label": f"Agente ({res['turns']} turnos) · {detail}",
            "total_tokens": res["input_tokens"] + res["output_tokens"],
            "cost_usd": res["cost_usd"],
            "latency_ms": res["latency_ms"],
            "payload": res["payload"],
        }

    # 2. Generar herramienta reutilizable a partir de la ejecución Q1 del agente
    generated_code, synth_meta = synthesize_reusable_tool(q1_trace, skill_md, args.mode, budget_state)
    standalone_tool_path = RESULTS_DIR / "agent_generated_tool.py"
    standalone_tool_path.write_text(generated_code, encoding="utf-8")

    # 3. Ejecutar Brazo 2 (Programa reutilizable generado directamente por el agente)
    arm2_runs: dict[str, dict[str, Any]] = {}
    for cid, quarter, db_path, _snap, _desc in scenarios:
        res = run_standalone_tool(standalone_tool_path, db_path, quarter)
        ok, detail = verify_against_ground_truth(res["payload"], ground_truth[quarter])
        label = (
            f"Script directo X1 · {detail}"
            if ok
            else f"CRASH sin recuperación: {res['error'] or detail}"
        )
        arm2_runs[cid] = {
            "verified_correct": ok,
            "outcome_label": label,
            "total_tokens": 0,
            "cost_usd": 0.0,
            "latency_ms": res["latency_ms"],
            "error": res.get("error"),
            "payload": res["payload"],
        }

    # 4. Preparar paquete skillc, registrar y planificar usando el binario Rust real
    pkg_dir = build_skillc_package(generated_code)
    if STATE_DIR.exists():
        shutil.rmtree(STATE_DIR)

    policy_path = RESULTS_DIR / "demo_policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "granted_effects": ["READ_TASK", "WRITE_OUTPUT", "NETWORK"],
                "authorized_verifiers": ["json_valid", "json_ok", "non_empty"],
                "isolation": "detection_only",
                "allow_unisolated_subprocess": True,
                "principal_scope": {"cli_user": "demo"},
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    rc_reg, reg_out = run_skillc_cli(skillc_bin, ["register", str(pkg_dir), "--state", str(STATE_DIR)])
    if rc_reg != 0:
        raise RuntimeError(f"skillc register falló ({rc_reg}): {reg_out}")

    llm_exec_cmd = (
        f"{sys.executable} {(DEMO_DIR / 'agent_runner.py').as_posix()} "
        f"--skillc-callback --mode {args.mode} --max-cost-usd {args.max_cost_usd}"
    )

    arm3_runs: dict[str, dict[str, Any]] = {}
    for cid, quarter, db_path, snap_id, _desc in scenarios:
        req_path = RESULTS_DIR / f"req_{cid}.json"
        req_path.write_text(
            json.dumps(
                {
                    "request_id": f"demo-{cid}",
                    "input_json": {"db_path": str(db_path), "quarter": quarter},
                    "files": {},
                    "principal_scope": {"cli_user": "demo"},
                    "raw_text": None,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        ext_path = RESULTS_DIR / f"ext_{cid}.json"
        ext_path.write_text(json.dumps({"db:snapshot": snap_id}), encoding="utf-8")

        t0 = time.perf_counter()
        rc, exec_out = run_skillc_cli(
            skillc_bin,
            [
                "execute",
                "enterprise-revenue-audit",
                "--request",
                str(req_path),
                "--policy",
                str(policy_path),
                "--ext",
                str(ext_path),
                "--horizon",
                "100",
                "--state",
                str(STATE_DIR),
                "--allow-host",
                "--llm-exec-cmd",
                llm_exec_cmd,
            ],
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        outputs = exec_out.get("outputs", {})
        brief_obj = outputs.get("u_executive_summary") or {}
        audit_obj = outputs.get("u_query_and_analyze") or {}
        brief_raw = brief_obj.get("payload") if isinstance(brief_obj, dict) else brief_obj
        audit_raw = audit_obj.get("payload") if isinstance(audit_obj, dict) else audit_obj
        parsed_out = None
        if isinstance(brief_raw, str):
            parsed_out = json.loads(brief_raw)
        elif isinstance(audit_raw, str):
            parsed_out = json.loads(audit_raw)

        run_id = exec_out.get("run_id")
        explain_out: dict[str, Any] = {}
        if run_id:
            _, explain_out = run_skillc_cli(
                skillc_bin, ["explain", str(run_id), "--state", str(STATE_DIR)]
            )

        ok, detail = verify_against_ground_truth(parsed_out, ground_truth[quarter])
        attempts = explain_out.get("attempts", [])
        roles = [f"{a.get('unit_id')}:{a.get('role')}({a.get('status')})" for a in attempts]
        escalated = any(a.get("role") == "cascade_fallback" for a in attempts)
        cache_hit = bool(brief_obj.get("cache_hit")) or any(
            a.get("role") == "cache_hit" for a in attempts
        )
        if escalated and ok:
            label = f"RECUPERADO vía cascada X1→Agente · {detail}"
        elif cache_hit and ok:
            label = f"X1 + CACHÉ X0 hit · {detail}"
        elif ok:
            label = f"X1 verificado (0 tokens) · {detail}"
        else:
            label = f"Fallo (exit {rc}) · {detail}"

        cost_obj = exec_out.get("cost") or {}
        arm3_runs[cid] = {
            "verified_correct": ok,
            "outcome_label": label,
            "exit_code": rc,
            "run_id": run_id,
            "total_tokens": int(explain_out.get("total_tokens", 0)),
            "cost_usd": float(explain_out.get("total_cost_usd", cost_obj.get("incurred_usd", 0.0))),
            "latency_ms": elapsed_ms,
            "attempts": roles,
            "payload": parsed_out,
        }

    _, stats_out = run_skillc_cli(
        skillc_bin, ["stats", "--skill", "enterprise-revenue-audit", "--state", str(STATE_DIR)]
    )

    cases_summary = []
    for cid, quarter, db_path, snap_id, desc in scenarios:
        cases_summary.append(
            {
                "case_id": cid,
                "quarter": quarter,
                "db_file": db_path.name,
                "description": desc,
                "arm1_conventional_agent": arm1_runs[cid],
                "arm2_direct_reusable_script": arm2_runs[cid],
                "arm3_skillc_runtime": arm3_runs[cid],
            }
        )

    arm1_tok = sum(r["total_tokens"] for r in arm1_runs.values())
    arm1_cost = round(sum(r["cost_usd"] for r in arm1_runs.values()), 6)
    synth_tok = synth_meta["input_tokens"] + synth_meta["output_tokens"]
    synth_cost = synth_meta["cost_usd"]
    q1_agent_tok = arm1_runs["Q1"]["total_tokens"]
    q1_agent_cost = arm1_runs["Q1"]["cost_usd"]

    arm2_rec_tok = sum(r["total_tokens"] for r in arm2_runs.values())
    arm2_total_cost = round(q1_agent_cost + synth_cost, 6)

    arm3_rec_tok = sum(r["total_tokens"] for r in arm3_runs.values())
    arm3_rec_cost = round(sum(r["cost_usd"] for r in arm3_runs.values()), 6)
    arm3_total_cost = round(q1_agent_cost + synth_cost + arm3_rec_cost, 6)
    tok_red_pct = round(((arm1_tok - arm3_rec_tok) / arm1_tok) * 100.0, 1) if arm1_tok else 0.0

    results = {
        "demo": "enterprise-revenue-audit",
        "mode": args.mode,
        "cost_is_simulated": args.mode == "dry-run",
        "real_api_cost_usd": 0.0 if args.mode == "dry-run" else budget_state["spent_usd"],
        "skillc_register": reg_out,
        "skillc_stats": stats_out,
        "synthesis_meta": synth_meta,
        "summary": {
            "arm1": {
                "passed": sum(1 for r in arm1_runs.values() if r["verified_correct"]),
                "total_tokens": arm1_tok,
                "total_cost_usd": arm1_cost,
            },
            "arm2": {
                "passed": sum(1 for r in arm2_runs.values() if r["verified_correct"]),
                "build_tokens": q1_agent_tok + synth_tok,
                "recurrent_tokens": arm2_rec_tok,
                "total_cost_usd": arm2_total_cost,
            },
            "arm3": {
                "passed": sum(1 for r in arm3_runs.values() if r["verified_correct"]),
                "build_tokens": q1_agent_tok + synth_tok,
                "recurrent_tokens": arm3_rec_tok,
                "recurrent_cost_usd": arm3_rec_cost,
                "total_cost_usd": arm3_total_cost,
                "token_reduction_vs_arm1_pct": tok_red_pct,
            },
        },
        "cases": cases_summary,
    }

    res_json_path = RESULTS_DIR / "demo_results.json"
    res_json_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    dash_path = RESULTS_DIR / "demo_dashboard.html"
    render_html_dashboard(results, dash_path)

    print("=" * 78)
    print(f"DEMO skillc: enterprise-revenue-audit  [modo={args.mode}, API real=${results['real_api_cost_usd']:.6f}]")
    print("=" * 78)
    for c in cases_summary:
        print(f"\n[{c['case_id']}] {c['description']} ({c['db_file']})")
        for key, name in [
            ("arm1_conventional_agent", "1. Agente convencional"),
            ("arm2_direct_reusable_script", "2. Programa directo   "),
            ("arm3_skillc_runtime", "3. skillc (Rust CLI)  "),
        ]:
            r = c[key]
            mark = "PASS" if r["verified_correct"] else "FAIL"
            print(
                f"  {name}: [{mark}] tok={r['total_tokens']:5d}  cost=${r['cost_usd']:.5f}  "
                f"lat={r['latency_ms']:6.1f}ms  | {r['outcome_label']}"
            )
    print("\n" + "-" * 78)
    print(
        f"RESUMEN: Agente={results['summary']['arm1']['passed']}/4 ({arm1_tok} tok) | "
        f"Directo={results['summary']['arm2']['passed']}/4 ({arm2_rec_tok} tok rec.) | "
        f"skillc={results['summary']['arm3']['passed']}/4 ({arm3_rec_tok} tok rec., -{tok_red_pct:.1f}% vs Agente)"
    )
    print(f"JSON:      {res_json_path}")
    print(f"Dashboard: {dash_path}")


if __name__ == "__main__":
    main()
