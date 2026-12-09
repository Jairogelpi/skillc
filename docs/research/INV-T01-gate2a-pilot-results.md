# INV-T01 — Resultados del piloto Puerta 2A (`Sonnet 4.6` vs. `Haiku 4.5`, sin habilidades)

- **Fecha:** 2026-12-09
- **Fase:** `INV-T01` — Puerta 2A (piloto exploratorio de brecha en `SkillLearnBench`)
- **Presupuesto autorizado:** `\$0,650000 USD` (tope duro pre-flight)
- **Gasto real reconciliado (`gate2a_ledger.jsonl`):** **`\$0,514341 USD`** (`79,1 %` del tope; `\$0,135659 USD` no consumidos)
- **Cambios en el núcleo Rust (`src/`):** `0`
- **Veredicto:** **NO-GO para Puerta 2B** bajo el diseño y presupuesto actuales (`Teacher = 0/3`, `Student = 0/3`; no se cumple el criterio `Teacher ≥ 2/3` ni ventaja neta `≥ +1` caso).

---

## 1. Resultados individuales de los 6 ensayos reales

Todos los ensayos se ejecutaron **sin habilidades (`No Skill`)**, en contenedores Docker oficiales de `SkillLearnBench` con el directorio `skills/` vacío, misma herramienta `run_bash`, mismo prompt de sistema, tope de `12` turnos y verificación independiente copiando `/tests/` **después** de terminar el agente (`experiments/inv_t01/run_gate2a_pilot.py`).

| # | Modelo | Tarea (`SkillLearnBench`) | Verificador oficial (`reward`) | Sub-tests `pytest` | Turnos | Tokens (`in` / `cache_w` / `cache_r` / `out`) | Coste real (`\$`) | Latencia | Motivo de parada | Causa exacta del fallo |
| :-: | :--- | :--- | :---: | :---: | :-: | :--- | ---: | ---: | :--- | :--- |
| 1 | `Haiku 4.5` | `financial-analysis-2` | **FAIL (0)** | `1/2` | 9 | `13.363` / `6.465` / `5.616` / `2.944` | `0,036726` | 74,5 s | `blocked_trial_preflight` (`>\$0,045`) | Escribió `answers.json` y acertó `q1` (AUM), pero falló `q2` (`1014 != 896`, contó filas en lugar de CUSIPs únicos). |
| 2 | `Haiku 4.5` | `weighted-gdp-calculation-2` | **FAIL (0)** | `0/0`* | 7 | `4.086` / `11.293` / `22.300` / `4.570` | `0,043282` | 47,6 s | `blocked_trial_preflight` (`>\$0,045`) | **Bug upstream en `SkillLearnBench`:** falta `/tests/test_outputs.py` en `weighted-gdp-calculation-2/tests/` (`collected 0 items`). |
| 3 | `Haiku 4.5` | `stock-data-visualization-2` | **FAIL (0)** | `7/15` | 11 | `23.974` / `5.198` / `0` / `4.798` | `0,054461` | 44,3 s | `blocked_trial_preflight` (`>\$0,045`) | Copió datos y estructura, pero se cortó por tope antes de crear `/root/output/index.html` (`7` tests Playwright fallaron por ausencia de `index.html`). |
| 4 | `Sonnet 4.6` | `financial-analysis-2` | **FAIL (0)** | `0/2` | 12 | `13` / `6.915` / `40.207` / `3.137` | `0,085085` | 105,7 s | `max_turns_reached` (`12`) | Agotó los `12` turnos inspeccionando los TSVs de SEC 13F sin llegar a escribir `/root/answers.json`. |
| 5 | `Sonnet 4.6` | `weighted-gdp-calculation-2` | **FAIL (0)** | `0/0`* | 12 | `13` / `17.694` / `72.014` / `3.791` | `0,144860` | 82,7 s | `blocked_trial_preflight` (`>\$0,175`) | **Bug upstream en `SkillLearnBench`:** falta `/tests/test_outputs.py` en `weighted-gdp-calculation-2/tests/`. |
| 6 | `Sonnet 4.6` | `stock-data-visualization-2` | **FAIL (0)** | **`14/15`** | 11 | `11` / `10.800` / `41.545` / `6.462` | `0,149927` | 90,0 s | `blocked_trial_preflight` (`>\$0,175`) | Pasó **14/15 tests Playwright** (burbujas, clustering, tabla, clic vinculado, leyenda, formato market cap) y falló únicamente `test_tooltips_non_etf_and_etf` tras cortarse en turno 11. |

**Totales reconciliados:**
- **Teacher (`Claude Sonnet 4.6`):** `0/3` PASS · `\$0,379872 USD` (`\$0,1266`/ensayo cortado en 11–12 turnos)
- **Student (`Claude Haiku 4.5`):** `0/3` PASS · `\$0,134469 USD` (`\$0,0448`/ensayo cortado en 7–11 turnos)
- **Total Puerta 2A:** **`\$0,514341 / \$0,650000 USD`**

---

## 2. Diagnóstico honesto de las tres causas raíz

1. **Bug real en el benchmark upstream (`weighted-gdp-calculation-2`):** el directorio `tasks/weighted-gdp-calculation/weighted-gdp-calculation-2/tests/` del repositorio oficial solo contiene `test.sh` y **carece de `test_outputs.py`**, por lo que `pytest` siempre devuelve `0 items` y `reward = 0`. Esa instancia no es utilizable tal cual sin sustituirla (p. ej. por `weighted-gdp-calculation-3` previa verificación de archivos).
2. **Tope de turnos/presupuesto demasiado estrecho para tareas *No Skill* de `SkillLearnBench`:** `5` de los `6` ensayos se detuvieron por el tope por ensayo (`\$0,045` Haiku / `\$0,175` Sonnet) o por `max_turns = 12` antes de concluir. Aun así, en `stock-data-visualization-2` se observó una señal cualitativa clara a nivel de sub-tests (**`14/15` Sonnet 4.6 vs. `7/15` Haiku 4.5**), mientras que en `financial-analysis-2` ocurrió lo contrario (`Haiku` escribió `answers.json` con `q1` correcto en 9 turnos y `Sonnet` no llegó a escribirlo en 12).
3. **Dificultad real del régimen *No Skill*:** coincide con el propio paper de `SkillLearnBench` (`10,17 %` pass rate para `Sonnet 4.6` sin habilidades). Un Teacher *sin habilidades* necesita `20–25` turnos y/o presupuesto mayor por tarea (`~\$0,22–\$0,35` por ensayo Sonnet 4.6) para alcanzar un techo fiable, o bien tareas cuya complejidad quepa en un presupuesto operativo acotado.

---

## 3. Recálculo realista del presupuesto de Puerta 2B (con costes observados)

Excluyendo las instancias del piloto (Enmienda 1) y usando el consumo real medido en Puerta 2A proyectado a `20–25` turnos completos por ensayo (`~\$0,25`/ensayo `Sonnet 4.6`, `~\$0,08`/ensayo `Haiku 4.5` sin herramientas, `~\$0,03`/ensayo `Haiku 4.5` con herramientas/contratos):

| Bloque de Puerta 2B | Ensayos | Coste unitario recalculado | Subtotal estimado |
| :--- | :---: | ---: | ---: |
| Adquisición Teacher (`3` tareas × `instance-1` + extracción 3 brazos) | `3` + `9` | `\$0,25` / `\$0,10` | `~\$1,65` |
| Techo Teacher sobre `8` instancias reservadas (`6` unseen + `2` compuestas) | `8` | `\$0,25` | `~\$2,00` |
| Student (`Haiku 4.5`): `3` brazos sin herramientas (`base`, `SKILL.md`, `trazas`) + `Human-Authored` (`6` inst.) | `30` | `\$0,08` | `~\$2,40` |
| Student (`Haiku 4.5`): `2` brazos con herramientas (`Directo fuerte`, `skillc`) | `16` | `\$0,035` | `~\$0,56` |
| **Total recalculado Puerta 2B** | **`57` ensayos + extracción** | — | **`~\$6,61 USD` (tope recomendado: `\$8,00 USD`)** |

El presupuesto previo (`\$3,85 USD`) estaba subestimado en aproximadamente un **70 %**.

---

## 4. Recomendación: **NO-GO para Puerta 2B**

Se recomienda **NO lanzar Puerta 2B** (`\$6,61–\$8,00 USD`) sin validar antes un Teacher que resuelva de forma consistente las tareas seleccionadas dentro de un presupuesto razonable. Opciones acotadas si se desea continuar:
- **Opción A (re-piloto mínimo de 2 tareas limpias, `~\$0,70 USD`):** sustituir `weighted-gdp-calculation-2` (verificar antes que `test_outputs.py` exista en todas las instancias), elevar el límite a `20` turnos (`\$0,25` Sonnet / `\$0,08` Haiku) sobre `2` tareas con verificador rápido (`financial-analysis-3` + `stock-data-visualization-3`) para confirmar una brecha real `Teacher PASS / Student FAIL` antes de comprometer `\$8`.
- **Opción B (pausar `SkillLearnBench`):** reconocer que el coste de evaluación con agentes *No Skill* de 20+ turnos en Docker sobre `SkillLearnBench` exige un presupuesto mayor (`~\$8–\$10 USD`) y evaluar si conviene asumirlo o redefinir el banco de pruebas.
