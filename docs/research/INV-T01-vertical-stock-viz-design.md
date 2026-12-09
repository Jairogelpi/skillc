# INV-T01 — Diseño mínimo de demostración vertical en `stock-data-visualization`

- **Fecha:** 2026-12-09
- **Estado previo:** Puerta 2A cerrada (**NO-GO** para Puerta 2B de `\$8,00 USD`). Se descarta el re-piloto de `\$0,70 USD` y se reduce el alcance a una **única demostración vertical** sobre `stock-data-visualization`.
- **Consumo real de API en este diseño:** `\$0,00 USD`
- **Cambios en el núcleo Rust (`src/`):** `0`
- **Ledger anterior (`experiments/inv_t01/gate2a_ledger.jsonl`):** conservado íntegramente sin modificar.

---

## 1. Auditoría de instancias y selección reservada (`stock-data-visualization`)

Se verificaron localmente las 5 instancias de `cxcscmu/SkillLearnBench/tasks/stock-data-visualization/` y la habilidad oficial de expertos (`skills/human_authored/stock-data-visualization/d3-visualization/`: `SKILL.md` + `4` scripts JS de referencia: `bubble_chart_example.js`, `check_tooltip.js`, `interactive_table_example.js`, `tooltip_handler.js`). **Las 5 instancias tienen `test.sh` y `test_outputs.py` operativos (Playwright Chromium).**

| Instancia | Rol en la demostración | Variación real verificada | Verificador oficial |
| :--- | :--- | :--- | :--- |
| **`stock-data-visualization-1`** | **Adquisición del Teacher** (única instancia visible en aprendizaje) | `stock-descriptions.csv` (`60` líneas), `50` archivos en `indiv-stock/`. | `test.sh` + `test_outputs.py` (`35.816` B) |
| `stock-data-visualization-2` | **EXCLUIDA** (usada en Puerta 2A) | `stock-descriptions.json` | Excluida de evaluación reservada |
| **`stock-data-visualization-3`** | **Evaluación reservada #1** (cambio de formato) | **`stock-descriptions.tsv`** (TSV en lugar de CSV), `50` archivos en `indiv-stock/`. | `test.sh` + `test_outputs.py` (`35.832` B, comprueba TSV) |
| **`stock-data-visualization-4`** | **Evaluación reservada #2** (datos distractores) | `stock-descriptions.csv` + **`58` archivos en `indiv-stock/`** (`8` distractores inyectados). | `test.sh` + `test_outputs.py` (`37.385` B) |
| **`stock-data-visualization-5`** | **Evaluación reservada #3** (reformulación de prompt) | `instruction.md` reestructurado en secciones Markdown con orden distinto de requisitos. | `test.sh` + `test_outputs.py` (`35.816` B) |

---

## 2. Comparación mínima sobre la misma experiencia del Teacher

### Fase 1 — Adquisición común (Teacher `Claude Sonnet 4.6`)
1. `Sonnet 4.6` recibe la habilidad oficial escrita por expertos (`human_authored/d3-visualization`) y resuelve **`stock-data-visualization-1`** en su contenedor Docker oficial (verificado de forma independiente tras terminar; `/tests/` nunca visible para el agente).
2. A partir de esa **única ejecución exitosa verificada** (misma traza y artefactos), el Teacher genera con presupuesto equivalente:
   - **Paquete `Brazo A` (Herramientas directas fuertes):** herramientas reutilizables (Python/JS) con **catálogo compacto + JSON Schema (estilo MCP)**, docstrings y libertad para que el Student componga, verifique y recupere ante fallos.
   - **Paquete `Brazo B` (`skillc`):** ejecutor paramétrico `X1` + contrato de datos + verificador de invariantes de interfaz (independiente de `/tests/`) listo para ejecutarse en `SkillEngine` con escalado localizado a `Haiku 4.5`.
3. **Desconexión estricta del Teacher:** a partir de aquí `Sonnet 4.6` queda **100 % desconectado** (`0` llamadas).

### Fase 2 — Evaluación del Student (`Claude Haiku 4.5`) sobre las `3` instancias reservadas (`inst-3`, `inst-4`, `inst-5`)
Se comparan únicamente **3 brazos** (9 ensayos Student en total):
1. **Referencia (`Haiku 4.5` + `human_authored` textual):** mide cuánto resuelve el Student recibiendo solo la habilidad textual experta de `SkillLearnBench`.
2. **Brazo A (`Haiku 4.5` + Herramientas directas fuertes):** catálogo compacto + JSON Schema + herramientas generadas por el Teacher + libertad de verificación y recuperación propia.
3. **Brazo B (`Haiku 4.5` + `skillc`):** ejecución `X1` + verificación automática de invariantes de interfaz en `SkillEngine` + recuperación localizada de `Haiku 4.5` únicamente ante el fallo concreto detectado.

---

## 3. Mecanismo exacto con el que `skillc` podría superar a las herramientas directas en esta tarea

En `stock-data-visualization`, las causas reales de fallo al transferir de `inst-1` a `inst-3`/`inst-4`/`inst-5` son: (1) ruptura silenciosa del cargador `d3.csv` cuando llega un `.tsv` (`inst-3`), (2) inclusión accidental de archivos distractores (`inst-4`), y (3) defectos sutiles de interfaz invisibles sin navegador (p. ej. tooltips mostrados en ETFs — el único fallo que tuvo `Sonnet 4.6` en Puerta 2A — o círculos `<circle>` auxiliares en la leyenda).

El mecanismo diferencial concreto de `skillc` (`Brazo B`) frente a `Brazo A` es:
1. **Verificación automática de contrato visual en navegador antes de entregar la salida** (usando el Playwright ya instalado en el contenedor, derivada únicamente de `SKILL.md` y la traza de `inst-1`, **nunca** de `/tests/test_outputs.py`): comprueba errores de consola JS, conteo exacto de `<circle>` frente a filas válidas, leyenda como `<div>`, ausencia de tooltip en ETFs y sincronización clic burbuja↔tabla.
2. **Recuperación localizada por diagnóstico estructurado (`Cascade` `X1 → Haiku 4.5`):** si `X1` falla en `inst-3` (`.tsv`) o en cualquier invariante visual, `SkillEngine` pasa a `Haiku 4.5` únicamente el defecto localizado (p. ej. `0 bubbles rendered; detected stock-descriptions.tsv`) en lugar de obligar al modelo pequeño a diagnosticar a ciegas toda la app web.

> **Criterio de falsación honesto:** si `Brazo A` (herramientas directas fuertes) alcanza el mismo `3/3` que `Brazo B` con coste y tokens equivalentes, se concluirá **NO-GO** sin modificar el núcleo Rust ni añadir nuevas fases.

---

## 4. Correcciones de ingeniería antes de ejecutar (obligatorias)

1. **Pre-flight presupuestario conservador (sin descuentos de caché):**
   - `est_in_tok = ceil(utf8_bytes(messages + system + tools) / 3) + 512`
   - `est_cost_usd = (est_in_tok * rate_cache_write + max_output_tokens * rate_output) / 1e6`
   - Nunca asume `cache_read` en el cálculo pre-flight ni excede el tope global ni el tope por ensayo.
2. **Aislamiento de contabilidad:** se conserva intacto `experiments/inv_t01/gate2a_ledger.jsonl`; la nueva ejecución escribe en `experiments/inv_t01/vertical_viz_ledger.jsonl`.
3. **Preservación completa de evidencia:** para cada ensayo se guardan en `experiments/inv_t01/vertical_viz_artifacts/<arm>/<instance>/`:
   - `trace.json` (conversación completa, tool calls, stdout/stderr, tokens y costes por turno),
   - `output/` (copia íntegra de `/root/output/`),
   - `verifier/` (`reward.txt`, `ctrf.json` y captura `visualization.png`).

---

## 5. Presupuesto desglosado (conservador)

Tarifas Anthropic: `Sonnet 4.6` (`\$3,00/M` in, `\$3,75/M` cache_w, `\$15,00/M` out) · `Haiku 4.5` (`\$1,00/M` in, `\$1,25/M` cache_w, `\$5,00/M` out).

| Bloque | Ensayos / Llamadas | Estimado realista | Tope duro pre-flight |
| :--- | :--- | ---: | ---: |
| **Fase 1A — Teacher `Sonnet 4.6` + `human_authored` en `inst-1`** | `1` ensayo (`≤ 15` turnos) | `~\$0,18` | `\$0,30` |
| **Fase 1B — Extracción `Brazo A` + `Brazo B` desde la misma traza** | `2` llamadas `Sonnet 4.6` | `~\$0,16` | `\$0,25` |
| **Fase 2A — Referencia `Haiku 4.5` + `human_authored` (`inst-3,4,5`)** | `3` ensayos (`≤ 15` turnos) | `~\$0,18` | `\$0,30` |
| **Fase 2B — Brazo A (`Haiku 4.5` + Herramientas directas fuertes)** | `3` ensayos (`≤ 12` turnos) | `~\$0,12` | `\$0,25` |
| **Fase 2C — Brazo B (`Haiku 4.5` + `skillc`)** | `3` ensayos (`≤ 12` turnos) | `~\$0,08` | `\$0,20` |
| **Total demostración vertical única** | **`10` ensayos + `2` extracciones** | **`~\$0,72 USD`** | **`\$1,30 USD`** |

*(Nota: si Fase 1A fallara en `inst-1` dentro de `\$0,30`, el experimento se detiene inmediatamente sin gastar Fase 1B ni Fase 2.)*

---

## 6. Enmienda 1 (Prerregistro vinculante pre-ejecución)

Antes de iniciar cualquier llamada API se fijan las siguientes reglas vinculantes:

1. **Criterio de éxito GO prerregistrado:**
   - `3/3` instancias reservadas (`inst-3`, `inst-4`, `inst-5`) superadas por `Brazo B` (`skillc`) según el verificador oficial de `SkillLearnBench` (`reward == 1`),
   - `0` llamadas al Teacher (`Sonnet 4.6`) durante toda la Fase 2 (transferencia),
   - `0` intervenciones manuales,
   - **Ventaja sobre `Brazo A` (Herramientas directas fuertes):** mayor tasa de éxito (`passed_B > passed_A`) **o** reducción de al menos **`≥ 25 %` del coste recurrente** a igual calidad (`passed_B == passed_A == 3`).
2. **Cota presupuestaria pre-flight corregida (garantizada sin descuentos de caché):**
   - `est_in_tok = utf8_bytes(messages + system + tools) + 512` (cota conservadora `1 byte/token`),
   - `est_cost_usd = (est_in_tok * rate_cache_write + max_output_tokens * rate_output) / 1e6`,
   - tope duro global absoluto: **`\$1,30 USD`**.
3. **Parada temprana obligatoria:** si el Teacher (`Sonnet 4.6`) no supera el verificador oficial de `stock-data-visualization-1` en Fase 1A, el experimento se detiene inmediatamente sin gastar Fase 1B ni Fase 2.
4. **Igualdad estricta entre `Brazo A` y `Brazo B`:** ambos parten de la misma experiencia verificada del Teacher en `inst-1`, disponen del mismo entorno Docker con Playwright y tienen plena capacidad de verificación en navegador y recuperación ante fallos.
