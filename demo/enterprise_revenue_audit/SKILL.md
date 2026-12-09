---
name: enterprise-revenue-audit
description: Auditoría trimestral de rentabilidad y anomalías financieras por unidad de negocio sobre instantáneas SQLite ERP (solo lectura).
---

# Enterprise Revenue Audit (Read-Only)

## Objetivo
Consultar una base de datos SQLite de instantánea financiera empresarial (en modo **estrictamente solo lectura**) para un trimestre dado y devolver un informe JSON estructurado con:
1. Totales consolidados de la empresa (`total_revenue_eur`, `total_expense_eur`, `total_profit_eur`, `overall_margin_pct`).
2. Desglose por unidad de negocio/departamento (`dept_code`, `dept_name`, `revenue_eur`, `expense_eur`, `profit_eur`, `margin_pct`, `budget_expense_eur`, `budget_variance_eur`).
3. Lista ordenada alfabéticamente de unidades con **anomalía de rentabilidad** (`anomalies`): aquellas cuyo `margin_pct < 15.0` o cuyo `profit_eur < 0.0`.

## Restricciones operativas
- **Solo lectura:** nunca modificar, insertar, actualizar ni borrar tablas o filas en la base de datos.
- **Formato de salida obligatorio:** JSON válido con `"ok": true` y las claves:
  - `ok`: booleano (`true` si la auditoría es válida y completa).
  - `quarter`: cadena con el trimestre auditado (p. ej. `"2026-Q1"`).
  - `total_revenue_eur`: número redondeado a 2 decimales.
  - `total_expense_eur`: número redondeado a 2 decimales.
  - `total_profit_eur`: número redondeado a 2 decimales.
  - `overall_margin_pct`: porcentaje redondeado a 2 decimales (`profit / revenue * 100`).
  - `departments`: lista ordenada por `dept_code` con el desglose financiero.
  - `anomalies`: lista ordenada de `dept_code` con `margin_pct < 15.0` o `profit_eur < 0.0`.

## Reglas de cálculo
- `profit_eur = round(revenue_eur - expense_eur, 2)`
- `margin_pct = round((profit_eur / revenue_eur) * 100.0, 2)` si `revenue_eur > 0` else `0.0`
- `budget_variance_eur = round(expense_eur - budget_expense_eur, 2)` (positivo = sobrecoste frente a presupuesto).
