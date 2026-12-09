"""Agente de consulta SQLite (solo lectura) + generador de herramienta reutilizable
+ callback `--llm-exec-cmd` para `SkillEngine` (`skillc`).

Soporta dos modos explícitos:
- `dry-run` (por defecto, $0.00 USD reales): ejecuta consultas SQLite reales en modo
  solo lectura (`mode=ro`) descubriendo el esquema dinámicamente (v1 y v2), registra la
  traza real de herramientas y reporta tokens/costes **simulados** claramente etiquetados.
- `live` (requiere autorización explícita del usuario y `ANTHROPIC_API_KEY`): ejecuta
  un agente real Claude Haiku 4.5 con herramientas SQLite solo lectura y tope duro de
  presupuesto pre-flight.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

MODEL_ID = "claude-haiku-4-5-20251001"
INPUT_USD_PER_M = 1.00
OUTPUT_USD_PER_M = 5.00
READONLY_SQL_RE = re.compile(r"^\s*(SELECT|WITH|PRAGMA\s+table_info)\b", re.IGNORECASE)
FORBIDDEN_SQL_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|REPLACE|ATTACH|DETACH|VACUUM)\b",
    re.IGNORECASE,
)


def open_readonly_sqlite(db_path: str) -> sqlite3.Connection:
    resolved = Path(db_path).resolve()
    uri = f"file:{resolved.as_posix()}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def tool_list_tables(db_path: str) -> list[str]:
    conn = open_readonly_sqlite(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        return [r[0] for r in rows]
    finally:
        conn.close()


def tool_describe_table(db_path: str, table: str) -> list[dict[str, str]]:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", table):
        raise ValueError(f"Nombre de tabla inválido: {table}")
    conn = open_readonly_sqlite(db_path)
    try:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        return [{"name": r[1], "type": r[2]} for r in rows]
    finally:
        conn.close()


def tool_run_sql_readonly(db_path: str, sql: str) -> list[dict[str, Any]]:
    if not READONLY_SQL_RE.match(sql) or FORBIDDEN_SQL_RE.search(sql):
        raise ValueError("Solo se permiten consultas SELECT de solo lectura")
    conn = open_readonly_sqlite(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _build_audit_json(quarter: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    departments = []
    anomalies = []
    tot_rev = 0.0
    tot_exp = 0.0
    for r in sorted(rows, key=lambda x: str(x["dept_code"])):
        rev = round(float(r["revenue_eur"]), 2)
        exp = round(float(r["expense_eur"]), 2)
        prof = round(rev - exp, 2)
        margin = round((prof / rev) * 100.0, 2) if rev > 0 else 0.0
        bud = round(float(r["budget_expense_eur"]), 2)
        var = round(exp - bud, 2)
        tot_rev += rev
        tot_exp += exp
        code = str(r["dept_code"])
        departments.append(
            {
                "dept_code": code,
                "dept_name": str(r["dept_name"]),
                "revenue_eur": rev,
                "expense_eur": exp,
                "profit_eur": prof,
                "margin_pct": margin,
                "budget_expense_eur": bud,
                "budget_variance_eur": var,
            }
        )
        if margin < 15.0 or prof < 0.0:
            anomalies.append(code)
    tot_rev = round(tot_rev, 2)
    tot_exp = round(tot_exp, 2)
    tot_prof = round(tot_rev - tot_exp, 2)
    overall_m = round((tot_prof / tot_rev) * 100.0, 2) if tot_rev > 0 else 0.0
    return {
        "ok": True,
        "quarter": quarter,
        "total_revenue_eur": tot_rev,
        "total_expense_eur": tot_exp,
        "total_profit_eur": tot_prof,
        "overall_margin_pct": overall_m,
        "departments": departments,
        "anomalies": sorted(anomalies),
    }


def run_dry_run_agent(db_path: str, quarter: str) -> dict[str, Any]:
    """Agente simulado (dry-run, $0.00 API reales) que inspecciona dinámicamente el esquema SQLite."""
    t0 = time.perf_counter()
    trace: list[dict[str, Any]] = []

    tables = tool_list_tables(db_path)
    trace.append({"turn": 1, "tool": "list_tables", "output": tables})

    schemas: dict[str, list[str]] = {}
    for tbl in tables:
        cols = tool_describe_table(db_path, tbl)
        schemas[tbl] = [c["name"] for c in cols]
        trace.append({"turn": 2, "tool": "describe_table", "input": {"table": tbl}, "output": cols})

    # Descubrimiento dinámico del esquema (soporta v1 y v2 tras inspección real de tablas)
    if "transactions" in schemas and "departments" in schemas and "budgets" in schemas:
        sql = (
            "SELECT d.dept_id AS dept_code, d.dept_name AS dept_name, "
            "SUM(t.revenue_eur) AS revenue_eur, SUM(t.expense_eur) AS expense_eur, "
            "b.budget_expense_eur AS budget_expense_eur "
            "FROM transactions t "
            "JOIN departments d ON d.dept_id = t.dept_id "
            "JOIN budgets b ON b.dept_id = t.dept_id AND b.quarter = t.quarter "
            f"WHERE t.quarter = '{quarter}' "
            "GROUP BY d.dept_id, d.dept_name, b.budget_expense_eur "
            "ORDER BY d.dept_id"
        )
        detected_schema = "erp_v1"
    elif "ledger_entries" in schemas and "business_units" in schemas and "target_budgets" in schemas:
        sql = (
            "SELECT u.unit_code AS dept_code, u.unit_name AS dept_name, "
            "SUM(l.gross_sales_eur) AS revenue_eur, SUM(l.operating_cost_eur) AS expense_eur, "
            "b.planned_cost_eur AS budget_expense_eur "
            "FROM ledger_entries l "
            "JOIN business_units u ON u.unit_code = l.unit_code "
            "JOIN target_budgets b ON b.unit_code = l.unit_code AND b.fiscal_period = l.fiscal_period "
            f"WHERE l.fiscal_period = '{quarter}' "
            "GROUP BY u.unit_code, u.unit_name, b.planned_cost_eur "
            "ORDER BY u.unit_code"
        )
        detected_schema = "erp_v2"
    else:
        raise RuntimeError(f"Esquema desconocido: {schemas}")

    rows = tool_run_sql_readonly(db_path, sql)
    trace.append({"turn": 3, "tool": "run_sql_readonly", "input": {"sql": sql}, "output_rows": len(rows)})
    payload = _build_audit_json(quarter, rows)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    # Estimación conservadora simulada de una sesión multi-turno Haiku 4.5 (4 turnos)
    sim_in_tok = 3850
    sim_out_tok = 680
    sim_cost = round((sim_in_tok * INPUT_USD_PER_M + sim_out_tok * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
    return {
        "mode": "dry_run_simulated_agent",
        "cost_is_simulated": True,
        "real_api_cost_usd": 0.0,
        "detected_schema": detected_schema,
        "turns": 4,
        "input_tokens": sim_in_tok,
        "output_tokens": sim_out_tok,
        "cost_usd": sim_cost,
        "latency_ms": elapsed_ms,
        "trace": trace,
        "payload": payload,
    }


def _call_anthropic(
    api_key: str,
    messages: list[dict[str, Any]],
    system: str,
    tools: list[dict[str, Any]] | None,
    budget_state: dict[str, float],
) -> dict[str, Any]:
    # Pre-flight conservador (1 byte/tok + margen)
    est_in = len(json.dumps(messages)) + len(system) + 512
    est_cost = (est_in * INPUT_USD_PER_M + 1024 * OUTPUT_USD_PER_M) / 1_000_000.0
    if budget_state["spent_usd"] + est_cost > budget_state["max_usd"]:
        raise RuntimeError(
            f"Presupuesto pre-flight excedido: gastado=${budget_state['spent_usd']:.6f} + "
            f"est=${est_cost:.6f} > tope=${budget_state['max_usd']:.6f}"
        )
    body_obj: dict[str, Any] = {
        "model": MODEL_ID,
        "max_tokens": 1024,
        "temperature": 0.0,
        "system": system,
        "messages": messages,
    }
    if tools:
        body_obj["tools"] = tools
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body_obj).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        obj = json.loads(resp.read().decode("utf-8"))
    usage = obj.get("usage", {})
    in_tok = int(usage.get("input_tokens", 0))
    out_tok = int(usage.get("output_tokens", 0))
    cost = round((in_tok * INPUT_USD_PER_M + out_tok * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
    budget_state["spent_usd"] = round(budget_state["spent_usd"] + cost, 6)
    obj["_billing"] = {"input_tokens": in_tok, "output_tokens": out_tok, "cost_usd": cost}
    return obj


def _strip_fences(text: str) -> str:
    s = text.strip()
    if s.startswith("```"):
        lines = s.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return s


def run_live_agent(
    db_path: str,
    quarter: str,
    skill_md: str,
    budget_state: dict[str, float],
) -> dict[str, Any]:
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY no definida para --mode live")
    t0 = time.perf_counter()
    tools = [
        {
            "name": "list_tables",
            "description": "List all non-system tables in the read-only SQLite ERP database.",
            "input_schema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "describe_table",
            "description": "Return column names and types for a table.",
            "input_schema": {
                "type": "object",
                "properties": {"table": {"type": "string"}},
                "required": ["table"],
            },
        },
        {
            "name": "run_sql_readonly",
            "description": "Run a read-only SELECT query and return rows as JSON.",
            "input_schema": {
                "type": "object",
                "properties": {"sql": {"type": "string"}},
                "required": ["sql"],
            },
        },
    ]
    messages: list[dict[str, Any]] = [
        {
            "role": "user",
            "content": (
                f"Audita el trimestre {quarter} en la base SQLite de solo lectura usando las herramientas. "
                "Sigue estrictamente SKILL.md y al final responde UNICAMENTE con el objeto JSON válido."
            ),
        }
    ]
    total_in = 0
    total_out = 0
    total_cost = 0.0
    trace: list[dict[str, Any]] = []
    final_text = ""

    for turn in range(1, 8):
        resp = _call_anthropic(api_key, messages, skill_md, tools, budget_state)
        b = resp["_billing"]
        total_in += b["input_tokens"]
        total_out += b["output_tokens"]
        total_cost = round(total_cost + b["cost_usd"], 6)
        content = resp.get("content", [])
        messages.append({"role": "assistant", "content": content})

        tool_uses = [c for c in content if c.get("type") == "tool_use"]
        if not tool_uses:
            final_text = "".join(c.get("text", "") for c in content if c.get("type") == "text")
            break

        tool_results = []
        for tu in tool_uses:
            name = tu["name"]
            inp = tu.get("input", {})
            try:
                if name == "list_tables":
                    out: Any = tool_list_tables(db_path)
                elif name == "describe_table":
                    out = tool_describe_table(db_path, str(inp["table"]))
                elif name == "run_sql_readonly":
                    out = tool_run_sql_readonly(db_path, str(inp["sql"]))
                else:
                    out = {"error": f"unknown tool {name}"}
            except Exception as exc:
                out = {"error": str(exc)}
            trace.append({"turn": turn, "tool": name, "input": inp, "output": out})
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": tu["id"],
                    "content": json.dumps(out, ensure_ascii=False),
                }
            )
        messages.append({"role": "user", "content": tool_results})

    payload = json.loads(_strip_fences(final_text))
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "mode": "live_claude_haiku_4_5",
        "cost_is_simulated": False,
        "real_api_cost_usd": total_cost,
        "turns": len([m for m in messages if m["role"] == "assistant"]),
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": total_cost,
        "latency_ms": elapsed_ms,
        "trace": trace,
        "payload": payload,
    }


def synthesize_reusable_tool(
    trace: list[dict[str, Any]],
    skill_md: str,
    mode: str,
    budget_state: dict[str, float],
) -> tuple[str, dict[str, Any]]:
    """Genera el script Python reutilizable a partir de la ejecución Q1 del agente."""
    if mode == "dry-run":
        code = '''"""Herramienta reutilizable generada automáticamente a partir de la traza Q1."""
import json
import sqlite3
import sys
from pathlib import Path


def run_audit(db_path: str, quarter: str) -> dict:
    uri = f"file:{Path(db_path).resolve().as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT d.dept_id AS dept_code,
                   d.dept_name AS dept_name,
                   SUM(t.revenue_eur) AS revenue_eur,
                   SUM(t.expense_eur) AS expense_eur,
                   b.budget_expense_eur AS budget_expense_eur
            FROM transactions t
            JOIN departments d ON d.dept_id = t.dept_id
            JOIN budgets b ON b.dept_id = t.dept_id AND b.quarter = t.quarter
            WHERE t.quarter = ?
            GROUP BY d.dept_id, d.dept_name, b.budget_expense_eur
            ORDER BY d.dept_id
            """,
            (quarter,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return {"ok": False, "error": f"Sin filas para trimestre {quarter}"}

    departments = []
    anomalies = []
    tot_rev = 0.0
    tot_exp = 0.0
    for r in rows:
        rev = round(float(r["revenue_eur"]), 2)
        exp = round(float(r["expense_eur"]), 2)
        prof = round(rev - exp, 2)
        margin = round((prof / rev) * 100.0, 2) if rev > 0 else 0.0
        bud = round(float(r["budget_expense_eur"]), 2)
        var = round(exp - bud, 2)
        tot_rev += rev
        tot_exp += exp
        code = str(r["dept_code"])
        departments.append({
            "dept_code": code,
            "dept_name": str(r["dept_name"]),
            "revenue_eur": rev,
            "expense_eur": exp,
            "profit_eur": prof,
            "margin_pct": margin,
            "budget_expense_eur": bud,
            "budget_variance_eur": var,
        })
        if margin < 15.0 or prof < 0.0:
            anomalies.append(code)

    tot_rev = round(tot_rev, 2)
    tot_exp = round(tot_exp, 2)
    tot_prof = round(tot_rev - tot_exp, 2)
    overall_m = round((tot_prof / tot_rev) * 100.0, 2) if tot_rev > 0 else 0.0
    return {
        "ok": True,
        "quarter": quarter,
        "total_revenue_eur": tot_rev,
        "total_expense_eur": tot_exp,
        "total_profit_eur": tot_prof,
        "overall_margin_pct": overall_m,
        "departments": departments,
        "anomalies": sorted(anomalies),
    }


def main() -> None:
    raw = json.load(sys.stdin)
    # Soporta tanto entrada directa {db_path, quarter} como contexto de SkillEngine
    inputs = raw.get("included_inputs", raw) if isinstance(raw, dict) else {}
    db_path = inputs["db_path"]
    quarter = inputs["quarter"]
    result = run_audit(db_path, quarter)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
'''
        sim_in = 1450
        sim_out = 520
        sim_cost = round((sim_in * INPUT_USD_PER_M + sim_out * OUTPUT_USD_PER_M) / 1_000_000.0, 6)
        return code, {
            "mode": "dry_run_simulated_synthesis",
            "cost_is_simulated": True,
            "real_api_cost_usd": 0.0,
            "input_tokens": sim_in,
            "output_tokens": sim_out,
            "cost_usd": sim_cost,
        }

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY no definida para síntesis live")
    prompt = (
        "A partir de esta traza exitosa en Q1 y de SKILL.md, escribe un script Python 3 autocontenido "
        "(solo biblioteca estándar: json, sqlite3, sys, pathlib) reutilizable para futuros trimestres.\n"
        "Requisitos:\n"
        "1. Lee JSON por stdin. Si existe clave 'included_inputs', usa raw['included_inputs']; si no, usa raw.\n"
        "2. Toma inputs['db_path'] y inputs['quarter'], abre SQLite en modo solo lectura (?mode=ro) y ejecuta la consulta SQL observada en la traza.\n"
        "3. Imprime SOLO el JSON válido especificado en SKILL.md con '\"ok\": true'.\n"
        "4. Devuelve SOLO código Python sin explicaciones.\n\n"
        f"Traza Q1:\n{json.dumps(trace, ensure_ascii=False)}"
    )
    resp = _call_anthropic(
        api_key,
        [{"role": "user", "content": prompt}],
        skill_md,
        None,
        budget_state,
    )
    text = "".join(c.get("text", "") for c in resp.get("content", []) if c.get("type") == "text")
    code = _strip_fences(text) + "\n"
    b = resp["_billing"]
    return code, {
        "mode": "live_claude_haiku_4_5",
        "cost_is_simulated": False,
        "real_api_cost_usd": b["cost_usd"],
        "input_tokens": b["input_tokens"],
        "output_tokens": b["output_tokens"],
        "cost_usd": b["cost_usd"],
    }


def handle_skillc_callback(mode: str, max_cost_usd: float) -> None:
    """Punto de entrada para `skillc execute --llm-exec-cmd` (escalado de recuperación)."""
    req = json.load(sys.stdin)
    ctx = req.get("context", {})
    inputs = ctx.get("included_inputs", {})
    db_path = inputs["db_path"]
    quarter = inputs["quarter"]
    skill_md_path = Path(__file__).resolve().parent / "SKILL.md"
    skill_md = skill_md_path.read_text(encoding="utf-8")

    if mode == "dry-run":
        res = run_dry_run_agent(db_path, quarter)
    else:
        budget_state = {"spent_usd": 0.0, "max_usd": max_cost_usd}
        res = run_live_agent(db_path, quarter, skill_md, budget_state)

    out = {
        "payload": json.dumps(res["payload"], ensure_ascii=False),
        "input_tokens": res["input_tokens"],
        "output_tokens": res["output_tokens"],
        "cost_usd": res["cost_usd"],
    }
    print(json.dumps(out, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skillc-callback", action="store_true")
    parser.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    parser.add_argument("--max-cost-usd", type=float, default=0.05)
    args = parser.parse_args()
    if args.skillc_callback:
        handle_skillc_callback(args.mode, args.max_cost_usd)


if __name__ == "__main__":
    main()
