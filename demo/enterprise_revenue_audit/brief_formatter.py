"""Unidad determinista X1 (respaldada por caché X0 en skillc) que formatea el informe ejecutivo."""

import json
import sys


def main() -> None:
    raw = json.load(sys.stdin)
    upstream = raw.get("included_upstream", {})
    audit_raw = upstream.get("u_query_and_analyze", "{}")
    audit = json.loads(audit_raw) if isinstance(audit_raw, str) else audit_raw
    if not audit.get("ok"):
        print(json.dumps({"ok": False, "error": "upstream audit not ok"}))
        return

    anomalies = audit.get("anomalies", [])
    summary = (
        f"Trimestre {audit['quarter']}: ingresos {audit['total_revenue_eur']:,.2f} EUR, "
        f"gastos {audit['total_expense_eur']:,.2f} EUR, beneficio {audit['total_profit_eur']:,.2f} EUR "
        f"(margen global {audit['overall_margin_pct']:.2f} %). "
        f"Anomalías detectadas: {', '.join(anomalies) if anomalies else 'ninguna'}."
    )
    out = {
        "ok": True,
        "quarter": audit["quarter"],
        "executive_summary": summary,
        "audit": audit,
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
