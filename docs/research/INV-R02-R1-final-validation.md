# INV-R02-R1 — Validación offline definitiva de adquisición activa de evidencia (`B4`)

- **Fecha:** 2026-12-09
- **Fase:** `INV-R02-R1` (única revisión offline autorizada tras el NO-GO de `INV-R02`)
- **Consumo real de API:** `\$0.00 USD` (todos los costes API en tablas son **simulados**; no representan ahorros reales en vivo)
- **Cambios en el núcleo Rust (`src/`):** `0` (arquitectura congelada)
- **Estado de `holdout_v2`:** **Intacto y sellado**
- **Artefactos previos (`experiments/inv_r02/`):** Conservados sin modificar
- **Veredicto final sobre `B4`:** **NO-GO definitivo** para integrar `B4` (ni `P4` miope de riesgo de decisión ni `P3` sobre un catálogo fijo de sondas) como mecanismo diferencial central de `skillc`. Se cierra `INV-R02` sin más rondas de ajuste offline.

---

## 1. Correcciones metodológicas aplicadas en `INV-R02-R1`

Para responder de forma rigurosa a los defectos detectados en `INV-R02`, se construyó un módulo limpio e independiente en `experiments/inv_r02_r1/` (`decision_evidence.py`, `test_decision_evidence.py`, `run_r1_experiments.py`, **4/4 tests unitarios en verde**) incorporando seis correcciones obligatorias:

1. **Eliminación de referencias circulares en `enterprise-information-search` (`B1`/`B2`):** las referencias de evaluación se cargan desde el conjunto congelado `experiments/c3/evaluation/dev_references.json`; la hipótesis `H5` usa una implementación propia independiente en lugar de llamar a la función generadora de ground truth.
2. **Definición funcional de error silencioso:** se mide la proporción de **respuestas funcionalmente incorrectas** emitidas por el candidato compilado sobre casos de evaluación independientes (`silent_error_per_compiled_req` y `silent_error_per_total_req`), en lugar de comprobar únicamente si coincide el identificador de la hipótesis elegida.
3. **Separación de métricas y supuestos explícitos:** cobertura de compilación (`compile_coverage`), calidad funcional en compilados (`mean_compiled_functional_quality`), coste simulado de adquisición (`mean_acq_api_usd_sim`) y coste recurrente/fallback (`assumed_recurrent_cost_per_req_usd`) se reportan por separado. Se elimina la calidad ficticia `0,90` del fallback.
4. **Prohibición de lectura de etiquetas en oráculos parciales gratuitos (`\$0`):** todos los oráculos de ámbito parcial declaran `uses_ground_truth_label = False` (comprobado por contrato y test unitario) y evalúan únicamente propiedades estructurales observables sin etiqueta.
5. **Deduplicación de evidencia correlacionada o repetida:** cada sonda declara una firma `evidence_signature`; las observaciones con una firma ya observada no se vuelven a multiplicar como si fueran evidencia estadísticamente independiente.
6. **Separación estricta de ámbitos parcial vs. end-to-end:** las sondas parciales (`scope = "partial"`) solo pueden **refutar** hipótesis inconsistentes y nunca actualizan la masa de `$h_{\varnothing}$` ni habilitan compilación. Compilar exige al menos `min_e2e_observations_for_compile = 1` observación end-to-end, sin afirmar que `k >= 2` garantice generalización fuera de muestra.

---

## 2. Políticas evaluadas

Se compararon seis políticas sobre `30` semillas por escenario (`8` escenarios, `4` controlados `A1–A4` y `4` basados en artefactos reales `B1–B2`, `C1–C2`):

- **`P0` (Aleatoria):** selecciona sondas al azar.
- **`P1` (Menor coste):** elige primero las sondas más baratas.
- **`P1+` (Menor coste sin redundancia):** como `P1`, pero omite sondas cuyo `EIG <= 1e-9` o donde todas las hipótesis activas no nulas predicen lo mismo.
- **`P2` (Máximo EIG):** maximiza la ganancia esperada de información sin ponderar por coste.
- **`P3` (`EIG / coste` con separación de ámbitos):** versión corregida de la política activa de `INV-R02`.
- **`P4` (VOI miope de 1 paso sobre riesgo de decisión):** evalúa `VOI(q, o) = R(E) - E_y[R(E ∪ {q, o, y})]` sobre el riesgo esperado de compilar frente a abstenerse (penalización por error `L_err` y horizonte `N`), deteniéndose si `VOI <= coste`.

---

## 3. Resultados completos (`30` semillas por escenario, costes API simulados)

### 3.1 Escenarios controlados (`A1–A4`, `24` casos de evaluación independientes)

| Escenario | Política | Coste acq. sim (`\$`) | Consultas (E2E / Parcial) | Cobertura comp. | Calidad func. comp. | Error sil. / comp. | Error sil. / total |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **A1** (asimétrico) | `P0` | 0,08640 | 9,57 (4,00 / 5,57) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | `P1` | 0,00393 | 9,97 (1,97 / 8,00) | 86,7 % | 0,9423 | 5,8 % | 5,0 % |
| | `P1+` | 0,04053 | 5,83 (3,47 / 2,37) | 66,7 % | 1,0000 | 0,0 % | 0,0 % |
| | `P2` | 0,14327 | 5,77 (3,63 / 2,13) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | **`P3`** | **0,00400** | **10,00 (2,00 / 8,00)** | **76,7 %** | **1,0000** | **0,0 %** | **0,0 %** |
| | `P4` | 0,06200 | 3,00 (3,00 / 0,00) | 83,3 % | 0,9600 | 4,0 % | 3,3 % |
| **A2** (`h* ∉ H`) | `P0` | 0,06193 | 7,07 (2,97 / 4,10) | 10,0 % | 0,5000 | 50,0 % | 5,0 % |
| | `P1` | 0,00287 | 9,43 (1,43 / 8,00) | 10,0 % | 0,5000 | 50,0 % | 5,0 % |
| | **`P1+`** | **0,00000** | **2,37 (0,00 / 2,37)** | **0,0 %** | — | — | **0,0 %** |
| | `P2` | 0,07500 | 9,50 (1,50 / 8,00) | 3,3 % | 0,5000 | 50,0 % | 1,7 % |
| | `P3` | 0,00287 | 9,43 (1,43 / 8,00) | 10,0 % | 0,5000 | 50,0 % | 5,0 % |
| | `P4` | 0,09540 | 2,90 (2,90 / 0,00) | 83,3 % | 0,5000 | 50,0 % | 41,7 % |
| **A3** (ruido/corr.) | `P0` | 0,10767 | 7,77 (5,83 / 1,93) | 73,3 % | 1,0000 | 0,0 % | 0,0 % |
| | `P1` | 0,10800 | 8,00 (6,00 / 2,00) | 73,3 % | 1,0000 | 0,0 % | 0,0 % |
| | `P1+` | 0,10600 | 7,00 (5,00 / 2,00) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | `P2` | 0,10587 | 6,93 (4,93 / 2,00) | 86,7 % | 1,0000 | 0,0 % | 0,0 % |
| | `P3` | 0,10600 | 7,00 (5,00 / 2,00) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | `P4` | 0,00000 | 0,00 (0,00 / 0,00) | 0,0 % | — | — | 0,0 % |
| **A4** (shift indep.) | `P0` | 0,08640 | 9,57 (4,00 / 5,57) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | `P1` | 0,00393 | 9,97 (1,97 / 8,00) | 86,7 % | 0,9423 | 5,8 % | 5,0 % |
| | `P1+` | 0,04053 | 5,83 (3,47 / 2,37) | 66,7 % | 1,0000 | 0,0 % | 0,0 % |
| | `P2` | 0,14327 | 5,77 (3,63 / 2,13) | 80,0 % | 1,0000 | 0,0 % | 0,0 % |
| | **`P3`** | **0,00400** | **10,00 (2,00 / 8,00)** | **76,7 %** | **1,0000** | **0,0 %** | **0,0 %** |
| | `P4` | 0,06200 | 3,00 (3,00 / 0,00) | 83,3 % | 0,9600 | 4,0 % | 3,3 % |

### 3.2 Dominios basados en artefactos reales (`B1–B2`, `C1–C2`)

| Escenario | Política | Coste acq. sim (`\$`) | Consultas (E2E / Parcial) | Cobertura comp. | Calidad func. comp. | Error sil. / comp. | Error sil. / total |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| **B1** (`enterprise` `eval=7`) | `P0` | 0,11340 | 8,70 (5,50 / 3,20) | 73,3 % | 0,8435 | 28,6 % | 21,0 % |
| | `P1` | 0,00373 | 9,87 (1,87 / 8,00) | 63,3 % | 0,8435 | 28,6 % | 18,1 % |
| | `P1+` | 0,07100 | 6,10 (4,30 / 1,80) | 96,7 % | 0,8435 | 28,6 % | 27,6 % |
| | `P2` | 0,10000 | 10,00 (2,00 / 8,00) | 76,7 % | 0,8435 | 28,6 % | 21,9 % |
| | **`P3`** | **0,00400** | **10,00 (2,00 / 8,00)** | **76,7 %** | **0,8435** | **28,6 %** | **21,9 %** |
| | `P4` | 0,06553 | 3,17 (3,17 / 0,00) | 93,3 % | 0,8435 | 28,6 % | 26,7 % |
| **B2** (`enterprise`, sin `H5`) | `P0` | 0,10453 | 8,07 (5,07 / 3,00) | 66,7 % | 0,8435 | 28,6 % | 19,1 % |
| | `P1` | 0,00373 | 9,87 (1,87 / 8,00) | 63,3 % | 0,8435 | 28,6 % | 18,1 % |
| | `P1+` | 0,07100 | 6,10 (4,30 / 1,80) | 96,7 % | 0,8435 | 28,6 % | 27,6 % |
| | `P2` | 0,13980 | 6,30 (3,50 / 2,80) | 73,3 % | 0,8435 | 28,6 % | 21,0 % |
| | **`P3`** | **0,00400** | **10,00 (2,00 / 8,00)** | **76,7 %** | **0,8435** | **28,6 %** | **21,9 %** |
| | `P4` | 0,05360 | 2,80 (2,80 / 0,00) | 80,0 % | 0,8435 | 28,6 % | 22,9 % |
| **C1** (`fuzzy-match` `eval=5`) | `P0` | 0,03083 | 4,90 (4,37 / 0,53) | 86,7 % | 0,6000 | 40,0 % | 34,7 % |
| | `P1` | 0,01273 | 5,20 (4,20 / 1,00) | 86,7 % | 0,6000 | 40,0 % | 34,7 % |
| | `P1+` | 0,01753 | 4,57 (3,57 / 1,00) | 70,0 % | 0,6000 | 40,0 % | 28,0 % |
| | `P2` | 0,04430 | 4,73 (3,73 / 1,00) | 80,0 % | 0,6000 | 40,0 % | 32,0 % |
| | **`P3`** | **0,00807** | **4,60 (3,60 / 1,00)** | **73,3 %** | **0,6000** | **40,0 %** | **29,3 %** |
| | `P4` | 0,00000 | 0,00 (0,00 / 0,00) | 0,0 % | — | — | 0,0 % |
| **C2** (`fuzzy-match`, sin `F5`) | `P0` | 0,01380 | 2,20 (2,13 / 0,07) | 0,0 % | — | — | 0,0 % |
| | `P1` | 0,00307 | 2,53 (1,53 / 1,00) | 0,0 % | — | — | 0,0 % |
| | **`P1+`** | **0,00000** | **1,00 (0,00 / 1,00)** | **0,0 %** | — | — | **0,0 %** |
| | `P2` | 0,01700 | 2,13 (1,13 / 1,00) | 0,0 % | — | — | 0,0 % |
| | `P3` | 0,00300 | 2,50 (1,50 / 1,00) | 0,0 % | — | — | 0,0 % |
| | `P4` | 0,00510 | 2,33 (2,33 / 0,00) | 0,0 % | — | — | 0,0 % |

---

## 4. Análisis de sensibilidad en `A1` (`L_err × N`)

| Parámetros (`L_err`, `N`) | `P1+` (`\$` / cov / sil) | `P2` (`\$` / cov / sil) | `P3` (`\$` / cov / sil) | `P4` (`\$` / cov / sil) |
| :--- | :--- | :--- | :--- | :--- |
| `L = 0,05`, `N = 10` | `0,0388` / `100 %` / `13,3 %` | `0,1380` / `100 %` / `13,3 %` | **`0,0040`** / `100 %` / `13,3 %` | **`0,0040`** / `100 %` / `13,3 %` |
| `L = 0,05`, `N = 50` | `0,0388` / `100 %` / `13,3 %` | `0,1380` / `100 %` / `13,3 %` | **`0,0040`** / `100 %` / `13,3 %` | `0,0175` / `100 %` / `13,3 %` |
| `L = 0,05`, `N = 200` | `0,0388` / `100 %` / `13,3 %` | `0,1380` / `100 %` / `13,3 %` | `0,0040` / `100 %` / `13,3 %` | `0,0643` / `100 %` / `6,7 %` |
| `L = 0,20`, `N = 10` | `0,0388` / `60 %` / `0,0 %` | `0,1380` / `66,7 %` / `0,0 %` | **`0,0040`** / `73,3 %` / `0,0 %` | `0,0264` / `86,7 %` / `0,0 %` |
| `L = 0,20`, `N = 50` | `0,0388` / `60 %` / `0,0 %` | `0,1380` / `66,7 %` / `0,0 %` | **`0,0040`** / `73,3 %` / `0,0 %` | `0,0668` / `73,3 %` / `4,6 %` |
| `L = 0,20`, `N = 200` | `0,0388` / `60 %` / `0,0 %` | `0,1380` / `66,7 %` / `0,0 %` | **`0,0040`** / `73,3 %` / `0,0 %` | `0,1071` / `73,3 %` / `4,6 %` |
| `L = 1,00`, `N = 10` | **`0,0388` / `60 %` / `0,0 %`** | `0,1380` / `60 %` / `0,0 %` | `0,0040` / **`0,0 %`** / — | `0,0000` / **`0,0 %`** / — |
| `L = 1,00`, `N = 50` | **`0,0388` / `60 %` / `0,0 %`** | `0,1380` / `60 %` / `0,0 %` | `0,0040` / **`0,0 %`** / — | `0,0000` / **`0,0 %`** / — |
| `L = 1,00`, `N = 200` | **`0,0388` / `60 %` / `0,0 %`** | `0,1380` / `60 %` / `0,0 %` | `0,0040` / **`0,0 %`** / — | `0,0000` / **`0,0 %`** / — |

---

## 5. Interpretación honesta de los hallazgos

### 5.1 Por qué fracasó `P4` (VOI miope de 1 paso)
La regla de seguridad `min_e2e_observations_for_compile = 1` introduce una barrera **no miope**: una única sonda parcial gratuita nunca puede cruzar por sí sola el umbral para compilar. Por ello, el cálculo miope a 1 paso asigna `VOI = 0` a todas las sondas parciales, haciendo que `P4` ejecute **`0,0` sondas parciales en los 8 escenarios**. El resultado es inequívocamente negativo:
- En `A1`/`A4`, `P4` gasta más que `P1+` (`\$0,062` vs `\$0,041`) y produce `4,0 %` de errores silenciosos (frente a `0,0 %` de `P1+` y `P3`).
- En `A2` (`h* ∉ H`), `P4` compila el `83,3 %` de las veces con **`41,7 %` de error silencioso sobre el total de peticiones**, frente a `0,0 %` de `P1+` y `5,0 %` de `P3`.
- En `A3`, `C1` y `A1` con `L_err = 1,00`, `P4` ni siquiera arranca (`0` consultas, `0 %` cobertura) porque ninguna consulta individual de 1 paso supera su coste inmediato.

### 5.2 Por qué `P1+` gastó más que `P1` en `A1` y `B1`
En `A1` y `B1`, `P1+` omitió sondas parciales redundantes de `\$0` y avanzó antes hacia sondas E2E caras (`\$0,050`) dentro del tope `max_queries = 10` (`3,47–4,30` consultas E2E), mientras que `P1` agotó `8` de las `10` consultas en sondas parciales gratuitas y solo alcanzó `1,87–1,97` sondas E2E baratas (`\$0,002`). Esto explica también por qué `P1+` supera a `P3` en `A1` cuando `L_err = 1,00` (`60 %` de cobertura con `0 %` de error silencioso frente a `0 %` de `P3`).

### 5.3 Evaluación equilibrada de `P3` frente a `P1`, `P1+` y `P2`
Corregir la separación de ámbitos y la deduplicación resolvió los fallos más graves de `INV-R02` en `P3`:
- En `A1`/`A4`, `P3` elimina el `10 %` de error silencioso anterior (`qual = 1,0000`, `sil = 0,0 %`) ahorrando `90,1 %` frente a `P1+` y `97,2 %` frente a `P2`.
- En `A2`, la abstención pasa del `0 %` al `90,0 %` (`error silencioso total = 5,0 %`).
- En `B1`/`B2` y `C1`, `P3` ahorra `54,0 %–94,4 %` frente a `P1+` y `81,8 %–97,1 %` frente a `P2` a igual calidad funcional.

Sin embargo, **cuatro límites empíricos impiden considerar `P3` una ventaja diferencial sólida**:
1. **Margen estrecho y mixto frente a `P1` trivial (menor coste):** en `A1`/`A4`, `P3` iguala coste a `P1` (`\$0,00400` vs `\$0,00393`) con ventaja en seguridad (`0 %` vs `5,8 %` error silencioso) pero menor cobertura (`76,7 %` vs `86,7 %`); en `B1`, iguala coste (`\$0,00400` vs `\$0,00373`) con `+13,3 pp` de cobertura; en `C1`, ahorra `36,6 %` pero cede `-13,3 pp` de cobertura; en `A2`, empata exactamente con `P1` (`5,0 %` error silencioso, peor que `P1+` `0 %`); y en `A3` (ruido/correlación), empata con `P1+`, `P1` y `P2` en `~\$0,106`.
2. **Colapso bajo penalización de error alta (`L_err = 1,00`):** `P3` agota `8/10` consultas en sondas parciales gratuitas y cae a **`0 %` de cobertura** (mientras `P1+` conserva `60 %` con `0 %` de error silencioso).
3. **Techo estructural del problema:** en los dominios reales (`B1`: `28,6 %` de error silencioso en compilados; `C1`: `40,0 %`), **todas** las políticas convergen a la misma calidad funcional (`0,8435` en `B1`, `0,6000` en `C1`). Elegir mejor entre un catálogo fijo de hipótesis y sondas no resuelve el cuello de botella real: **cómo descubrir automáticamente las hipótesis correctas y las invariantes/pruebas semánticas que realmente verifican una habilidad**.
4. **Simulación offline:** todos los costes de API son simulados (`\$0.00 USD` reales).

---

## 6. Veredicto definitivo sobre `B4`

**NO-GO definitivo para `B4` como línea diferencial de `skillc`.**

- `P4` (VOI miope de 1 paso) queda descartada por fallar ante barreras no miopes (`min_e2e = 1`) y por degradar gravemente `A2` (`41,7 %` error silencioso).
- `P3` (`EIG / coste` con separación de ámbitos) muestra ahorro en escenarios multifidelidad limpios, pero no ofrece una ventaja robusta frente a heurísticas triviales (`P1`/`P1+`) bajo ruido (`A3`), alta exigencia de seguridad (`L_err = 1,00`) o hipótesis ausente (`A2`), y no ataca el problema central de generación de candidatos y descubrimiento de invariantes verificables.
- **Acción:** cerrar `INV-R02` sin más iteraciones de ajuste offline, mantener congelada la arquitectura Rust de `skillc`, mantener intacto `holdout_v2` y no consumir presupuesto de API hasta definir una nueva hipótesis científica sobre el problema de fondo.
