# INV-T01 — Diseño experimental de inteligencia operativa transferible en `SkillLearnBench`

- **Fecha:** 2026-12-09
- **Fase:** Paso 1 — Selección de tareas, auditoría de verificadores, mecanismo diferencial y diseño experimental
- **Consumo real de API en Paso 1:** `\$0.00 USD`
- **Cambios en el núcleo Rust (`src/`):** `0` (sin nueva infraestructura antes de validar el mecanismo diferencial)
- **Estado de la demo `enterprise-revenue-audit` (`2085f8d`):** Cerrada como demostración funcional de infraestructura (sin presentar sus costes simulados como ahorros reales; sin inversión adicional por ahora).

---

## 1. Evidencia publicada en `SkillLearnBench` y brecha real entre modelos

Se inspeccionó directamente el repositorio oficial [`cxcscmu/SkillLearnBench`](https://github.com/cxcscmu/SkillLearnBench) (COLM 2026, `arXiv:2604.20087`) y los datos del leaderboard oficial (`gh-pages/leaderboard.html`).

### 1.1 Resultados oficiales publicados (20 tareas, 100 instancias, agente ejecutor fijo `Claude Sonnet 4.6`)

| Referencia / Generador de habilidades | One-Shot (`b1`) | Self-Feedback (`b2`) | Teacher-Feedback (`b3`) | Skill-Creator (`b4`) | Tokens medios / eval |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **No Skill (sin habilidades)** | **10,17 %** | — | — | — | — |
| **Human-Authored (expertos)** | **74,50 %** | — | — | — | — |
| `Claude Haiku 4.5` | 30,33 % | 26,50 % | 34,00 % | 16,67 % | 474K–639K |
| `Claude Sonnet 4.6` | **38,83 %** | 31,33 % | 34,83 % | 19,50 % | 313K–521K |
| `Claude Opus 4.6` | 28,17 % | 31,50 % | 34,00 % | 30,50 % | 291K–412K |
| `Gemini 3.1 Flash Lite` | 19,33 % | 31,50 % | 15,17 % | 22,00 % | 471K–549K |
| `Gemini 3 Flash` | 31,67 % | 27,67 % | 29,00 % | 38,50 % | 399K–542K |
| `Gemini 3.1 Pro` | 34,33 % | 38,00 % | 17,83 % | 36,83 % | 348K–604K |

### 1.2 Hallazgos críticos de los datos publicados
1. **Brecha masiva sin habilidades vs. expertos:** incluso `Claude Sonnet 4.6` cae a **`10,17 %`** sin habilidades frente a **`74,50 %`** con habilidades escritas por expertos (`+64,33 pp`), y los métodos automáticos basados en texto (`SKILL.md`) recuperan como máximo `~45 %` de esa brecha (`38,83 %`) consumiendo `313K–639K` tokens.
2. **Evaluación faltante en el paper:** `SkillLearnBench` evalúa todos los generadores usando un **único solver avanzado fijo (`Sonnet 4.6`)**. No mide la **transferencia cruzada ejecutable** desde un Teacher avanzado (`Sonnet 4.6` / `Opus 4.6`) hacia un Student económico (`Haiku 4.5`) desconectando el Teacher.
3. **Advertencia metodológica:** dado que el leaderboard publicado reporta agregados sobre 20 tareas y no desglosa la brecha `Sonnet 4.6` vs. `Haiku 4.5` *por tarea individual*, el diseño incluye un **piloto previo de brecha** (`~\$0.60 USD`) para verificar empíricamente que existe una brecha `≥ 20 pp` en las 3 tareas elegidas antes de lanzar la evaluación completa.

---

## 2. Selección definitiva de 3 tareas + auditoría de verificadores oficiales

Se inspeccionaron `instruction.md`, `environment/` y `tests/test_outputs.py` de las tres tareas candidatas. Todas son **100 % autocontenidas en Docker** (sin claves de API externas) y disponen de **verificadores `pytest` deterministas e independientes**:

| Tarea (`SkillLearnBench`) | Instancias | Variación verificada entre instancias (`1 → 2+`) | Verificador oficial (`tests/test_outputs.py`) | Capacidad transferible |
| :--- | :---: | :--- | :--- | :--- |
| **`financial-analysis`** | 6 (`1` aprendizaje, `2–6` test) | Cambian los fondos, tickers y CUSIPs sobre datos reales SEC Form 13F Q2/Q3 (`/root/2025-q2`, `/root/2025-q3`). | **Determinista (`pytest` + `expected_output.json`)**: AUM (`±0,1 %`), conteo exacto, top-5 CUSIPs y top-3 gestores. | Consulta difusa 13F, resolución de `accession_number` y análisis comparativo de carteras. |
| **`weighted-gdp-calculation`** | 6 (`1` aprendizaje, `2–6` test) | Cambia tanto la **métrica** (*Net Exports % GDP* → *Trade Balance Coefficient*) como los **rangos de celdas** (`H12:L17` → `H12:M17`). | **Determinista (`pytest` + `openpyxl` + `ssconvert`)**: valida presencia de fórmulas (`INDEX/MATCH`, `SUMPRODUCT`) y valores recalculados (`±0,5`). | Detección paramétrica de rejillas Excel e inyección auditable de fórmulas ponderadas. |
| **`stock-data-visualization`** | 5 (`1` aprendizaje, `2–5` test) | Cambia el **formato de datos** (`stock-descriptions.csv` → `stock-descriptions.json`) y las características del catálogo. | **Determinista (`pytest` + Playwright Chromium)**: 10 aserciones DOM/SVG reales (tamaño por market cap, clustering por sector, sin solape, tooltips sin ETFs, vinculación clic burbuja↔tabla). | Adaptación de esquema y generación de aplicaciones visuales interactivas D3.js v6 verificadas. |

**Conservación de independencia:** ningún verificador oficial (`tests/test_outputs.py` ni `expected_output.json`) se expone al Teacher ni al Student durante la adquisición, extracción o ejecución.

---

## 3. Tarea compuesta nueva (`comp-portfolio-brief`)

Para demostrar **composición real de capacidades adquiridas** (y no mera repetición de scripts), se define una tarea compuesta nueva sobre los datos locales existentes de las tres tareas (`2` instancias independientes: `comp-1` y `comp-2` con distintos fondos y formatos de entrada):

- **Entrada:** carpeta SEC 13F Q2/Q3 (de `financial-analysis`), plantilla Excel de ponderación (formato `weighted-gdp-calculation`) y catálogo de sectores/precios en CSV o JSON (formato `stock-data-visualization`).
- **Objetivo compuesto:**
  1. *(Capacidad 1 — `financial-analysis`)*: localizar los dos fondos indicados por búsqueda difusa en Q2 y Q3, calcular sus variaciones de posición por CUSIP y cruzarlos con el catálogo de tickers/sectores.
  2. *(Capacidad 2 — `weighted-gdp-calculation`)*: rellenar la hoja Excel con fórmulas `INDEX/MATCH` y `SUMPRODUCT` calculando la **variación ponderada por valor en cartera** por sector, preservando formato sin macros ni `#REF!`/`#N/A`.
  3. *(Capacidad 3 — `stock-data-visualization`)*: generar un dashboard D3.js v6 interactivo (`/root/output/index.html`) cuyas burbujas representen las posiciones filtradas (tamaño = valor Q3, color = sector, tabla vinculada con clic y tooltips).
- **Verificador determinista independiente (`pytest`):** combina exactamente las tres familias de aserciones deterministas (tolerancia numérica JSON `±0,1 %`, `openpyxl` + `ssconvert` sobre fórmulas Excel, y Playwright DOM/SVG sobre el dashboard D3).

---

## 4. Mecanismo diferencial propuesto frente al comparador fuerte

El mayor riesgo identificado en fases anteriores es construir una biblioteca de scripts que cualquier LLM competente podría generar directamente. Por ello, **no se restringe al comparador de herramientas directas (`Brazo 4`)**: se le permite generar herramientas modulares, componerlas, verificar salidas y recuperarse ante fallos con el mismo presupuesto del Teacher.

### Hipótesis `T1` — Contratos de Capacidad Tipados + Composición Verificada por Etapa (`skillc`)

El mecanismo diferencial concreto a contrastar consiste en **cómo se representa, transfiere y compone la capacidad** para un Student pequeño (`Haiku 4.5`):

| Dimensión | `Brazo 4` — Herramientas directas (fuerte) | `Brazo 5` — `skillc` (Hipótesis `T1`) |
| :--- | :--- | :--- |
| **Unidad transferida** | Scripts/módulos Python escritos por el Teacher desde `instance-1` + docstrings y auto-chequeos propios. | **Primitivas atómicas parametrizadas** (no monolitos de instancia) con **contratos explícitos de entrada/salida (JSON Schema)** y separadores de formato (`CSV`/`JSON`, rangos dinámicos Excel). |
| **Contexto que lee el Student** | Código fuente completo y docstrings de los scripts (`~3K–6K` tokens de código). | **Catálogo compacto de contratos tipados** (`~300–500` tokens: firma, invariantes y efectos declarados) sin saturar la ventana del Student pequeño. |
| **Verificación en composición** | El Student escribe código pegamento y depura fallos al final o mediante sus propios `assert`. | **`SkillEngine` ejecuta invariantes por etapa** (independientes del `tests/` oficial: integridad de esquema, consistencia `sum(holdings) ≈ AUM`, ausencia de `#REF!`/`#N/A` vía `ssconvert`, SVG no vacío) devolviendo diagnósticos localizados por unidad y reutilizando etapas ya verificadas (`X0`). |

> **Criterio de honestidad:** si el `Brazo 4` (herramientas directas fuertes) iguala o supera al `Brazo 5` en instancias nuevas y en la tarea compuesta bajo igualdad de presupuesto del Teacher, el mecanismo `T1` **se descarta sin construir nueva infraestructura Rust**.

---

## 5. Diseño experimental, brazos y contabilidad

### 5.1 Modelos y desconexión estricta del Teacher
- **Teacher (adquisición):** `Claude Sonnet 4.6` (`\$3,00/M` in, `\$15,00/M` out; mejor generador de `SkillLearnBench` en `b1`: `38,83 %`, y `40 %` más barato que Opus 4.6).
- **Student (evaluación):** `Claude Haiku 4.5` (`\$1,00/M` in, `\$5,00/M` out; `3×` más económico).
- **Regla de desconexión:** durante toda la evaluación del Student sobre instancias nuevas (`instances 2–3` de cada tarea = `6` instancias) y la tarea compuesta (`comp-1`, `comp-2` = `2` instancias; **total `8` instancias unseen**), el Teacher permanece **100 % desconectado** (`0` llamadas). Cualquier experimento de escalado híbrido al Teacher se contabilizará, si aplica, en una tabla separada.

### 5.2 Brazos comparados sobre las mismas `8` instancias unseen
1. **Referencia Teacher (`Sonnet 4.6`):** resuelve las `8` instancias para fijar techo real de calidad (`100 %` relativo) y coste base.
2. **Referencia `Human-Authored` (`Haiku 4.5` + `skills/human_authored`):** referencia oficial de expertos de `SkillLearnBench` sobre las `6` instancias del benchmark.
3. **Brazo 1 — Student sin habilidades (`Haiku 4.5` base).**
4. **Brazo 2 — Student + `SKILL.md` aprendido** (generado por el Teacher desde `instance-1`, incluyendo referencia de `skills/b1-one-shot-claude-sonnet-4-6`).
5. **Brazo 3 — Student + trazas en contexto** (trazas exitosas del Teacher en `instance-1`).
6. **Brazo 4 — Student + herramientas generadas directamente (comparador fuerte):** herramientas generadas por el Teacher desde `instance-1` con libertad total de composición, verificación y recuperación en el Student.
7. **Brazo 5 — Student + `skillc` (Hipótesis `T1`):** contratos tipados, catálogo compacto y verificación por etapa en `SkillEngine`.

### 5.3 Métricas separadas y criterios de éxito (GO/NO-GO)
Se registran por separado: **(a) coste de adquisición y extracción** (Teacher en `instance-1`), **(b) tasa de transferencia en 6 instancias unseen**, **(c) tasa de composición en 2 instancias compuestas**, **(d) coste recurrente total del Student** (incluyendo verificación y reintentos/fallbacks).

| Objetivo | Umbral exigido para GO |
| :--- | :--- |
| Calidad del `Brazo 5` respecto al Teacher (`Sonnet 4.6`) | `≥ 95 %` del rendimiento del Teacher |
| Reducción de coste recurrente frente al Teacher | `≥ 70 %` |
| Mejora frente a Student base (`Brazo 1`) | `≥ +20 pp` |
| Transferencia a instancias nuevas + composición | Obligatoria (`comp-1` y `comp-2`) |
| Ventaja frente a herramientas directas fuertes (`Brazo 4`) | Obligatoria (en tasa de éxito y/o coste a igual calidad) |
| Modificación de pesos del modelo | Ninguna (`0`) |

---

## 6. Presupuesto realista de API (en dos puertas con parada temprana)

| Fase | Llamadas estimadas | Coste estimado | Tope duro pre-flight | Propósito |
| :--- | :--- | ---: | ---: | :--- |
| **Paso 1 (este documento)** | `0` | `\$0,00` | `\$0,00` | Inspección, diseño y presupuesto. |
| **Puerta 2A — Piloto de brecha** | `3` tareas × `instance-2` (`Sonnet 4.6` vs `Haiku 4.5` base = `6` ensayos) | `~\$0,52` | **`\$0,65 USD`** | Verificar empíricamente que existe brecha real `≥ 20 pp` en estas 3 tareas antes de gastar el resto. |
| **Puerta 2B — Experimento completo** | Adquisición Teacher (`3` × `instance-1` + extracción `~\$1,14`) + Teacher eval (`5` restantes `~\$0,68`) + Student (`45` ensayos restantes `~\$1,42`) | `~\$3,24` | **`\$3,85 USD`** | Evaluación completa de los 5 brazos + referencia experta + tarea compuesta con contabilidad íntegra. |
| **Total máximo (2A + 2B)** | — | `~\$3,76` | **`\$4,50 USD`** | Tope absoluto con guardas pre-flight JSONL. |

> **Recomendación:** autorizar inicialmente únicamente la **Puerta 2A (`\$0,65 USD`)** para comprobar la brecha real `Sonnet 4.6` vs `Haiku 4.5` sobre `financial-analysis-2`, `weighted-gdp-calculation-2` y `stock-data-visualization-2`. Si alguna tarea no presenta brecha suficiente, se sustituye antes de gastar la Puerta 2B.

---

## 7. Enmienda 1 (pre-Puerta 2A — 4 correcciones obligatorias aprobadas)

Antes de ejecutar la Puerta 2A (`\$0,65 USD` máximo absoluto) se incorporan cuatro correcciones metodológicas vinculantes:

1. **Paridad estricta del comparador de herramientas directas (`Brazo 4`):** en Puerta 2B, el `Brazo 4` podrá utilizar también **catálogos compactos y JSON Schema (estilo MCP)**, composición modular, verificaciones y recuperación ante fallos. No se le obliga a leer miles de tokens de código fuente ni se crea una ventaja artificial para `skillc`. La diferenciación de `skillc` deberá emerger de la combinación efectiva de capacidades, la verificación intermedia, la recuperación localizada y la reutilización.
2. **Alcance interpretativo del piloto (`3` tareas):** `3` tareas sirven únicamente como **señal exploratoria de viabilidad** (criterio: Teacher `≥ 2/3` y ventaja neta `≥ +1` caso sobre Student), nunca como demostración estadística de una brecha general entre modelos.
3. **Independencia experimental de instancias:** las instancias usadas en el piloto (`financial-analysis-2`, `weighted-gdp-calculation-2`, `stock-data-visualization-2`) **quedan excluidas** de la evaluación final reservada de Puerta 2B (que utilizará exclusivamente instancias distintas `3–6` / `3–5` + tarea compuesta).
4. **Verificación de reutilizabilidad en la tarea compuesta:** antes de Puerta 2B se comprobará que las tres capacidades son realmente reutilizables (incluyendo correspondencia `CUSIP–ticker` y adaptación de fórmulas/visualizaciones) sin introducir manualmente toda la lógica de composición. Además, el presupuesto de Puerta 2B se **recalculará** tras observar los consumos reales de tokens en Puerta 2A.
