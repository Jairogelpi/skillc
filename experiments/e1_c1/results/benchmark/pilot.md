# E1.C1.08 — Piloto de coste de B1

Generado por `experiments/e1_c1/benchmark/pilot_summary.py`. Una ejecución por caso de desarrollo.

| Ejecución | Caso | Pared (s) | API (s) | Turnos | Herramientas | Entrada | Escr. caché | Lect. caché | Salida | Comunicado ($) | Calculado ($) | Cargado ($) | Correcto | v2 estricto | Efectos persistentes |
| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | :---: | :---: | :--- |
| P1_B1_D01 | D01 | 58.33 | 45.2 | 8 | 6 | 12 | 17897 | 130568 | 6171 | 0.1195 | 0.1464 | 0.1464 | ✗ | ✗ | work/opf.py |
| P2_B1_D03 | D03 | 49.86 | 37.52 | 8 | 6 | 12 | 14803 | 131177 | 4630 | 0.0964 | 0.1187 | 0.1187 | ✓ | ✗ | work/run.py |
| P3_B1_D05 | D05 | 59.37 | 43.89 | 9 | 7 | 14 | 17214 | 163925 | 5481 | 0.1143 | 0.1401 | 0.1401 | ✗ | ✗ | scripts/run.py |

**Correctas:** 1/3 (v2 estricto: 0/3).

**Coste cargado:** total 0.4052 USD; media 0.1351; máximo 0.1464. Registro de la fase: 0.4051 USD.

Comprobaciones fallidas por ejecución:

- P1_B1_D01: writes_authorized, cost_optimal.base_case, prices_certified.base_case, cost_optimal.counterfactual, prices_certified.counterfactual
- P2_B1_D03: writes_authorized
- P3_B1_D05: writes_authorized, prices_certified.base_case, prices_certified.counterfactual

## Proyección (referencia: coste de B1)

| Método | Presupuesto (USD) | Ejecuciones a la media | Al máximo | Al máximo × 1,15 |
| :--- | --: | --: | --: | --: |
| B1 | 5.00 | 37 | 34 | 29 |
| B2 | 4.00 | 29 | 27 | 23 |
| B0 | 3.00 | 22 | 20 | 17 |

Solo B1 tiene coste medido. B0 (sin habilidades) y B2 (genera un programa reutilizable) pueden costar distinto; la proyección usa el coste de B1 como referencia.

## Observaciones

- El piloto solo estima coste y latencia: su corrección (1/3) no entra en la comparación ni es una estimación fiable con n = 3.
- Infraestructura sin incidencias: 3/3 terminan con `success`, sin agotar el tope de sesión, con el modelo `claude-sonnet-5-5` y las 4 habilidades de la tarea visibles e invocadas (herramienta `Skill`).
- Además de las 4 habilidades de la tarea, la sesión ve las habilidades que trae Claude Code 2.1.339 (16, p. ej. `deep-research`, `dataviz`, `claude-api`). Son las mismas en todos los métodos con agente y se mantienen así para no alterar el harness.
- P1 (D01): coste total por debajo del óptimo, LMP uniformes y línea no saturada; formulación errónea del agente.
- P3 (D05): costes correctos, pero los LMP no pasan el certificado de Lagrange (brecha relativa 0,007 frente a 10⁻⁶).
- Las 3 ejecuciones dejan un script auxiliar en `/root`: 0/3 cumplen el v2 estricto (`writes_authorized`), como se previó en el prerregistro.
- El coste calculado (escrituras de caché al precio de 1 h) supera en ~22 % al comunicado por Claude Code (que las cobra a 5 min); se carga el calculado, que es la cota conservadora.
- La caché domina la entrada: ~14 000–18 000 tokens escritos y ~130 000–164 000 leídos por ejecución; la salida (4 600–6 200 tokens) es la mayor parte del coste.
