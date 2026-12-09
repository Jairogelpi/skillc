# INV-T01-V1 — Resultados de la demostración vertical en `stock-data-visualization` (Parada temprana en Fase 1A)

- **Fecha:** 2026-12-09
- **Estado:** **`STOPPED_TEACHER_FAILED_INST1`** (parada temprana obligatoria conforme a la regla prerregistrada)
- **Presupuesto máximo autorizado:** `\$1,300000 USD`
- **Gasto real reconciliado (`vertical_viz_ledger.jsonl`):** **`\$0,173626 USD`** (`13,4 %` del tope; **`\$1,126374 USD` preservados sin consumir**)
- **Cambios en el núcleo Rust (`src/`):** `0`
- **Ledger anterior (`experiments/inv_t01/gate2a_ledger.jsonl`):** conservado íntegramente sin modificar.

---

## 1. Resultado verificado de Fase 1A (`Teacher Sonnet 4.6` + `human_authored` en `stock-data-visualization-1`)

| Métrica | Valor observado |
| :--- | :--- |
| Modelo Teacher | `claude-sonnet-4-6` |
| Instancia | `stock-data-visualization-1` (Docker oficial `inv-t01-viz1` + `/root/.claude/skills/d3-visualization`) |
| Verificador oficial (`tests/test.sh` + Playwright) | **FAIL (`reward = 0`)** — **`7/15` sub-tests PASS**, `1` FAIL (`index.html` ausente), `7` ERROR (dependientes de `index.html`) |
| Turnos ejecutados | `14` completados; bloqueado en el turno `15` por pre-flight |
| Tokens reales | `input = 16`, `cache_write = 12.310`, `cache_read = 94.559`, `output = 6.603` |
| Coste real reconciliado | **`\$0,173626 USD`** |
| Latencia total | `104,07 s` |
| Motivo exacto de parada | `BLOCKED_PHASE_PREFLIGHT(phase1a_teacher): phase_spent=0.173626 + est=0.248569 > 0.40` |
| Fase 1B y Fase 2 ejecutadas | **No (`0` llamadas, `\$0,00 USD`)** en cumplimiento estricto de la regla de parada temprana |

---

## 2. Causa forense exacta (traza `teacher/inst-1/trace.json`)

La inspección de los `14` turnos completados muestra exactamente qué ocurrió:
- **Turnos 1–7:** el Teacher leyó `SKILL.md`, exploró `/root/data/` y leyó los scripts de referencia de `d3-visualization/scripts/`.
- **Turnos 8–12:** creó `/root/output/`, copió los datos y obtuvo `d3.v6.min.js` vía `npm pack d3@6`.
- **Turnos 13–14:** escribió `/root/output/css/style.css` y `/root/output/js/visualization.js` (ambos pasaron los tests oficiales de estructura y datos: `7/15`).
- **Turno 15 (bloqueado antes de escribir `index.html`):** la cota pre-flight conservadora `1 byte/token + 512` sin descuentos de caché estimó `\$0,248569` para la llamada del turno `15` (sobre ~50 KB de historial acumulado), haciendo que `0,173626 + 0,248569 = 0,422195 > 0,40` (tope de Fase 1A), aunque el coste real del turno `14` había sido solo `~\$0,014`. Al bloquearse en el turno `15`, el Teacher nunca llegó a crear `/root/output/index.html`, provocando el fallo de los 8 tests dependientes de `index.html` (y sin captura `visualization.png`).

---

## 3. Artefactos preservados

- Arnés ejecutable: `experiments/inv_t01/run_vertical_stock_viz.py`
- Ledger completo de llamadas API: `experiments/inv_t01/vertical_viz_ledger.jsonl`
- Resumen JSON: `experiments/inv_t01/vertical_viz_results.json`
- Traza completa del Teacher (`14` turnos): `experiments/inv_t01/vertical_viz_artifacts/teacher/inst-1/trace.json`
- Resultado oficial Playwright (`ctrf.json`): `experiments/inv_t01/vertical_viz_artifacts/teacher/inst-1/verifier/ctrf.json`
- Artefactos parciales generados (`css/style.css`, `js/visualization.js`): `experiments/inv_t01/vertical_viz_artifacts/teacher/inst-1/output/`

---

## 4. Conclusión y situación presupuestaria

En cumplimiento estricto de la regla prerregistrada (*«Si el Teacher falla durante adquisición, detener el experimento»*), la ejecución se ha detenido sin consumir Fase 1B ni Fase 2, conservando **`\$1,126374 USD`** del tope autorizado de `\$1,30 USD`. No se han realizado reintentos no autorizados, modificaciones en Rust ni nuevas fases.

Si decides autorizar una única re-ejecución de esta misma demostración dentro del saldo restante (`\$1,126 USD`), bastaría elevar el tope de `phase1a_teacher` de `\$0,40` a `\$0,60` (manteniendo intacta la cota `1 byte/token` sin descuentos de caché y el tope global `\$1,30 USD`) para que el Teacher complete el turno `15` (`index.html`) y su verificación Playwright antes de pasar a Fase 1B y Fase 2.
