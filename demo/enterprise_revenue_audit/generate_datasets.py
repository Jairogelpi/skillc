"""Genera 3 instantáneas SQLite ERP realistas (solo lectura) para la demo de producto:
- erp_q1_2026.db        (Esquema v1, datos Q1 2026)
- erp_q2_2026.db        (Esquema v1, datos diferentes Q2 2026)
- erp_q3_2026_v2.db     (Esquema v2: tablas y columnas renombradas tras migración ERP)

También genera `ground_truth.json` independiente (usado solo por el evaluador).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def compute_ground_truth(
    quarter: str,
    depts: list[tuple[str, str]],
    budgets: dict[str, float],
    txs: list[tuple[str, float, float]],
) -> dict:
    rev_by: dict[str, float] = {d[0]: 0.0 for d in depts}
    exp_by: dict[str, float] = {d[0]: 0.0 for d in depts}
    for code, rev, exp in txs:
        rev_by[code] += rev
        exp_by[code] += exp

    dept_rows = []
    anomalies = []
    tot_rev = 0.0
    tot_exp = 0.0
    for code, name in sorted(depts, key=lambda x: x[0]):
        r = round(rev_by[code], 2)
        e = round(exp_by[code], 2)
        p = round(r - e, 2)
        m = round((p / r) * 100.0, 2) if r > 0 else 0.0
        b = round(budgets[code], 2)
        v = round(e - b, 2)
        tot_rev += r
        tot_exp += e
        dept_rows.append(
            {
                "dept_code": code,
                "dept_name": name,
                "revenue_eur": r,
                "expense_eur": e,
                "profit_eur": p,
                "margin_pct": m,
                "budget_expense_eur": b,
                "budget_variance_eur": v,
            }
        )
        if m < 15.0 or p < 0.0:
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
        "departments": dept_rows,
        "anomalies": sorted(anomalies),
    }


def create_v1_db(
    path: Path,
    quarter: str,
    depts: list[tuple[str, str]],
    budgets: dict[str, float],
    txs: list[tuple[str, float, float, str]],
) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE departments (
            dept_id TEXT PRIMARY KEY,
            dept_name TEXT NOT NULL
        );
        CREATE TABLE budgets (
            dept_id TEXT NOT NULL,
            quarter TEXT NOT NULL,
            budget_expense_eur REAL NOT NULL,
            PRIMARY KEY (dept_id, quarter)
        );
        CREATE TABLE transactions (
            tx_id INTEGER PRIMARY KEY AUTOINCREMENT,
            dept_id TEXT NOT NULL,
            quarter TEXT NOT NULL,
            revenue_eur REAL NOT NULL,
            expense_eur REAL NOT NULL,
            category TEXT NOT NULL
        );
        """
    )
    cur.executemany("INSERT INTO departments VALUES (?, ?)", depts)
    cur.executemany(
        "INSERT INTO budgets VALUES (?, ?, ?)",
        [(k, quarter, v) for k, v in budgets.items()],
    )
    cur.executemany(
        "INSERT INTO transactions (dept_id, quarter, revenue_eur, expense_eur, category) VALUES (?, ?, ?, ?, ?)",
        [(code, quarter, rev, exp, cat) for code, rev, exp, cat in txs],
    )
    conn.commit()
    conn.close()


def create_v2_db(
    path: Path,
    quarter: str,
    depts: list[tuple[str, str]],
    budgets: dict[str, float],
    txs: list[tuple[str, float, float, str]],
) -> None:
    """Esquema ERP v2: tablas y columnas renombradas (cambio de esquema real)."""
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE business_units (
            unit_code TEXT PRIMARY KEY,
            unit_name TEXT NOT NULL
        );
        CREATE TABLE target_budgets (
            unit_code TEXT NOT NULL,
            fiscal_period TEXT NOT NULL,
            planned_cost_eur REAL NOT NULL,
            PRIMARY KEY (unit_code, fiscal_period)
        );
        CREATE TABLE ledger_entries (
            entry_id INTEGER PRIMARY KEY AUTOINCREMENT,
            unit_code TEXT NOT NULL,
            fiscal_period TEXT NOT NULL,
            gross_sales_eur REAL NOT NULL,
            operating_cost_eur REAL NOT NULL,
            cost_center TEXT NOT NULL
        );
        """
    )
    cur.executemany("INSERT INTO business_units VALUES (?, ?)", depts)
    cur.executemany(
        "INSERT INTO target_budgets VALUES (?, ?, ?)",
        [(k, quarter, v) for k, v in budgets.items()],
    )
    cur.executemany(
        "INSERT INTO ledger_entries (unit_code, fiscal_period, gross_sales_eur, operating_cost_eur, cost_center) VALUES (?, ?, ?, ?, ?)",
        [(code, quarter, rev, exp, cat) for code, rev, exp, cat in txs],
    )
    conn.commit()
    conn.close()


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    depts = [
        ("ANALYTICS", "Analytics & BI"),
        ("CLOUD", "Cloud Platform"),
        ("ENT", "Enterprise SaaS"),
        ("HW", "Hardware Devices"),
        ("SUPP", "Customer Support"),
    ]

    # Q1 2026 (Esquema v1) — Anomalía: HW (margen 9.2 %)
    q1_budgets = {
        "ANALYTICS": 135000.0,
        "CLOUD": 280000.0,
        "ENT": 310000.0,
        "HW": 210000.0,
        "SUPP": 110000.0,
    }
    q1_txs = [
        ("ANALYTICS", 110000.0, 72000.0, "licenses"),
        ("ANALYTICS", 85000.0, 58000.0, "consulting"),
        ("CLOUD", 240000.0, 155000.0, "compute"),
        ("CLOUD", 190000.0, 118000.0, "storage"),
        ("ENT", 320000.0, 190000.0, "subscriptions"),
        ("ENT", 180000.0, 112000.0, "renewals"),
        ("HW", 145000.0, 131000.0, "manufacturing"),
        ("HW", 105000.0, 96000.0, "logistics"),
        ("SUPP", 95000.0, 68000.0, "tier1"),
        ("SUPP", 65000.0, 44000.0, "tier2"),
    ]
    create_v1_db(DATA_DIR / "erp_q1_2026.db", "2026-Q1", depts, q1_budgets, q1_txs)

    # Q2 2026 (Esquema v1, datos distintos) — Anomalías: HW (-4.17 %) y SUPP (11.76 %)
    q2_budgets = {
        "ANALYTICS": 140000.0,
        "CLOUD": 295000.0,
        "ENT": 325000.0,
        "HW": 215000.0,
        "SUPP": 115000.0,
    }
    q2_txs = [
        ("ANALYTICS", 130000.0, 78000.0, "licenses"),
        ("ANALYTICS", 92000.0, 61000.0, "consulting"),
        ("CLOUD", 275000.0, 165000.0, "compute"),
        ("CLOUD", 205000.0, 124000.0, "storage"),
        ("ENT", 345000.0, 198000.0, "subscriptions"),
        ("ENT", 195000.0, 120000.0, "renewals"),
        ("HW", 125000.0, 134000.0, "manufacturing"),
        ("HW", 115000.0, 116000.0, "logistics"),
        ("SUPP", 98000.0, 86000.0, "tier1"),
        ("SUPP", 72000.0, 64000.0, "tier2"),
    ]
    create_v1_db(DATA_DIR / "erp_q2_2026.db", "2026-Q2", depts, q2_budgets, q2_txs)

    # Q3 2026 (Esquema v2: tablas y columnas renombradas!) — Anomalía: ANALYTICS (12.0 %)
    q3_budgets = {
        "ANALYTICS": 150000.0,
        "CLOUD": 300000.0,
        "ENT": 330000.0,
        "HW": 190000.0,
        "SUPP": 118000.0,
    }
    q3_txs = [
        ("ANALYTICS", 115000.0, 102000.0, "licenses"),
        ("ANALYTICS", 85000.0, 74000.0, "consulting"),
        ("CLOUD", 290000.0, 170000.0, "compute"),
        ("CLOUD", 220000.0, 128000.0, "storage"),
        ("ENT", 360000.0, 205000.0, "subscriptions"),
        ("ENT", 210000.0, 122000.0, "renewals"),
        ("HW", 160000.0, 115000.0, "manufacturing"),
        ("HW", 120000.0, 88000.0, "logistics"),
        ("SUPP", 105000.0, 74000.0, "tier1"),
        ("SUPP", 80000.0, 56000.0, "tier2"),
    ]
    create_v2_db(DATA_DIR / "erp_q3_2026_v2.db", "2026-Q3", depts, q3_budgets, q3_txs)

    gt = {
        "2026-Q1": compute_ground_truth(
            "2026-Q1", depts, q1_budgets, [(c, r, e) for c, r, e, _ in q1_txs]
        ),
        "2026-Q2": compute_ground_truth(
            "2026-Q2", depts, q2_budgets, [(c, r, e) for c, r, e, _ in q2_txs]
        ),
        "2026-Q3": compute_ground_truth(
            "2026-Q3", depts, q3_budgets, [(c, r, e) for c, r, e, _ in q3_txs]
        ),
    }
    (DATA_DIR / "ground_truth.json").write_text(
        json.dumps(gt, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"Generadas 3 bases SQLite + ground_truth.json en {DATA_DIR}")
    for q, val in gt.items():
        print(
            f"  {q}: rev={val['total_revenue_eur']:.2f}, exp={val['total_expense_eur']:.2f}, "
            f"margin={val['overall_margin_pct']:.2f}%, anomalies={val['anomalies']}"
        )


if __name__ == "__main__":
    main()
