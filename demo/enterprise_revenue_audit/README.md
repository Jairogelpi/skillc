# Demo de producto `skillc` — Auditoría Financiera ERP (Solo Lectura)

Demostración ejecutable y visual que reutiliza la infraestructura existente de `skillc` (`SkillEngine`, `StrategyOptimizer`, `SubprocessAdapter`, `LlmAdapter`/`ExternalCommandLlmRunner`, `ExactCacheStore` `X0`, `Cascade` y verificador `json_ok`) sin nuevos frameworks, DSL ni motores de síntesis.

## Flujo empresarial evaluado
Consulta y análisis de rentabilidad y anomalías financieras por unidad de negocio sobre instantáneas SQLite ERP en modo **estrictamente solo lectura** (`?mode=ro` + `SELECT`):
- **Q1 (`erp_q1_2026.db`):** datos base, esquema ERP v1 (`transactions`, `departments`, `budgets`).
- **Q2 (`erp_q2_2026.db`):** datos diferentes (nuevas anomalías), mismo esquema ERP v1.
- **Q2-repeat:** repetición sobre Q2 para ejercitar la caché exacta `X0`.
- **Q3 (`erp_q3_2026_v2.db`):** **cambio de esquema ERP v1 → v2** (tablas y columnas renombradas: `ledger_entries`, `business_units`, `target_budgets`).

## Comparación de los 3 brazos
1. **Agente convencional:** inspecciona el esquema y consulta desde cero en cada ejecución (`4/4` aciertos, pero repite toda la inferencia siempre).
2. **Programa reutilizable generado directamente por el agente:** ejecuta el script Python generado desde la traza Q1 (`0` tokens en Q1/Q2, pero **falla sin recuperación en Q3** con `no such table: transactions`).
3. **`skillc` (CLI/runtime Rust real):** ejecuta `X1` verificado en Q1/Q2 (`0` tokens), reutiliza caché `X0` en Q2-repeat y **detecta + recupera automáticamente Q3** escalando por cascada (`X1 → Agente`) hasta devolver la respuesta verificada (`4/4` aciertos).

## Cómo ejecutar

```bash
# 1. Compilar el binario Rust existente (si no existe aún)
cargo build --bin skillc

# 2. Ejecutar la demo en modo dry-run ($0.00 USD API reales; SQLite + skillc Rust reales)
python demo/enterprise_revenue_audit/run_demo.py --mode dry-run

# 3. (Opcional, requiere autorización explícita y ANTHROPIC_API_KEY)
#    Ejecutar con agente real Claude Haiku 4.5 (tope duro pre-flight $0.08 USD)
python demo/enterprise_revenue_audit/run_demo.py --mode live --max-cost-usd 0.08
```

Al finalizar, abre el panel visual autocontenido en `demo/enterprise_revenue_audit/results/demo_dashboard.html`.

> **Honestidad metodológica:** los resultados actuales publicados en `results/demo_results.json` y `results/demo_dashboard.html` corresponden al modo `dry-run` (`$0.00 USD` API reales; tokens y costes del agente son estimaciones simuladas). La validación con inferencia real en vivo requiere autorización para ejecutar `--mode live`.
