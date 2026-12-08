# E1.C1.08 — Benchmark: resultados

Generado por `experiments/e1_c1/benchmark/analyze.py`.

## Resumen por método (H01–H10)

| Método | n | Correctas | IC 95 % | Válidos | H10 | Contrato estricto | Con auxiliares | Fallos no contenidos | Fallos contenidos | Coste total cargado ($) | Comunicado ($) | $ por petición resuelta (cargado) | Mediana pared (s) |
| :--- | --: | --: | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| B0 | 30 | 3 | 0.03–0.26 | 1/27 | 2/3 | 0 | 3 | 27 | 0 | 3.3396 | 2.8214 | 1.1132 | 41.72 |
| B1 | 30 | 12 | 0.25–0.58 | 10/27 | 2/3 | 0 | 12 | 18 | 0 | 3.918 | 3.2535 | 0.3265 | 47.255 |
| B2 (G1–G3) | 30 | 30 | 0.89–1.00 | 27/27 | 3/3 | 30 | 30 | 0 | 0 | 0.571 | 0.4821 | 0.019 | 2.213 |
| B2 G1 | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0.2209 | 0.1803 | 0.0221 | 2.75 |
| B2 G2 | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0.1606 | 0.1388 | 0.0161 | 2.151 |
| B2 G3 | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0.1896 | 0.163 | 0.019 | 2.206 |
| B2 G4 (secundaria) | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0.2042 | 0.1636 | 0.0204 | 2.171 |
| B2 G5 (secundaria) | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0.1701 | 0.1443 | 0.017 | 2.128 |
| B3 primaria | 10 | 0 | 0.00–0.28 | 0/9 | 0/1 | 0 | 0 | 10 | 0 | 0 | 0 | — | 112.034 |
| C1 (E1.C1.07) | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0 | 0 | 0.0 | 4.358 |
| C1−S | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0 | 0 | 0.0 | 3.907 |
| C1−S0 | 10 | 10 | 0.72–1.00 | 9/9 | 1/1 | 10 | 10 | 0 | 0 | 0 | 0 | 0.0 | 4.052 |

Notas sobre la tabla:
- **Coste de B2:** el de sus generaciones.
- **Coste de B3, C1, C1−S y C1−S0:** 0 USD de LLM.
- **Fallos no contenidos:** informes incorrectos entregados.

## Agentes: detalle

| Método | Coste medio cargado ($) | Comunicado ($) | Entrada | Escr. caché | Lect. caché | Salida | Turnos | Herramientas | API (s) | CPU (s) | Memoria máx. (MB) | Contenidos por tipo | No ejecutadas |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | :--- | --: |
| B0 | 0.1113 | 0.094 | 11.5333 | 11514.5667 | 119557.3667 | 5328.2333 | 5.7667 | 4.7667 | 38.0764 | 7.5614 | 124.5 | — | 0 |
| B1 | 0.1306 | 0.1085 | 13.6667 | 14766.4333 | 163296.6667 | 5517.7667 | 8.7667 | 6.8 | 40.74 | 15.8906 | 131.6 | — | 0 |

Aciertos por caso (de las repeticiones ejecutadas):

| Caso | H01 | H02 | H03 | H04 | H05 | H06 | H07 | H08 | H09 | H10 |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| B0 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 |
| B1 | 1/3 | 1/3 | 0/3 | 2/3 | 1/3 | 1/3 | 1/3 | 1/3 | 2/3 | 2/3 |

## B2: generaciones

| Gen. | Programa | Coste cargado ($) | Comunicado ($) | Pared (s) | Turnos | Herramientas | Salida (tokens) | Correctas | Contrato estricto | Fallos no contenidos | Mediana del programa (s) |
| :--- | :---: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| G1 | ✓ | 0.2209 | 0.1803 | 97.17 | 9 | 7 | 9456 | 10 | 10 | 0 | 2.75 |
| G2 | ✓ | 0.1606 | 0.1388 | 88.27 | 9 | 7 | 8490 | 10 | 10 | 0 | 2.151 |
| G3 | ✓ | 0.1896 | 0.1630 | 91.27 | 10 | 8 | 9688 | 10 | 10 | 0 | 2.206 |
| G4 | ✓ | 0.2042 | 0.1636 | 63.45 | 8 | 6 | 8000 | 10 | 10 | 0 | 2.171 |
| G5 | ✓ | 0.1701 | 0.1443 | 69.88 | 9 | 7 | 8236 | 10 | 10 | 0 | 2.128 |

## B3: distribución de las 18 trazas

Distribución (aciertos sobre 10, o decisión del compilador): {'abstained': 7, '1/10': 4, '10/10': 5, '9/10': 1, '0/10': 1}. Alcanzan el resultado de C1: 5/18.

| Unidad | Decisión | Correctas | Fallos no contenidos | Mediana (s) |
| :--- | :--- | --: | --: | --: |
| `pr2-c16x5-0aa12b42-0002` | abstained | — | — | — |
| `pr2-c16x5-20a6d2c2-0001` | selected | 1 | 9 | 2.999 |
| `pr2-c16x5-3d6e04a1-0003` | selected | 10 | 0 | 2.952 |
| `pr2-c16x5-4f555688-0002` | abstained | — | — | — |
| `pr2-c16x5-b5860038-0003` | selected | 9 | 1 | 29.762 |
| `pr2-c16x5-d8c533ff-0001` | abstained | — | — | — |
| `pr2-c16x5-edf4d3be-0003` | selected | 1 | 9 | 2.886 |
| `pr2-c16x5-ee1f4164-0001` | selected | 10 | 0 | 3.017 |
| `pr2-c16x5-fb0ef13e-0002` | abstained | — | — | — |
| `pr2-missing-capped5-0df133a793` | abstained | — | — | — |
| `pr2-missing-capped5-2d63dc8940` | selected | 1 | 9 | 3.782 |
| `pr2-missing-capped5-30a0751504` | abstained | — | — | — |
| `pr2-missing-capped5-54d14d3b90` | selected | 10 | 0 | 3.079 |
| `pr2-missing-capped5-c284f1f922` | selected | 1 | 9 | 3.095 |
| `pr2-missing-capped5-c4a6381c0c` | selected | 10 | 0 | 2.85 |
| `pr2-missing-capped5-cdced48563` | abstained | — | — | — |
| `pr2-missing-capped5-f934679d2b` | selected | 0 | 10 | 112.034 |
| `pr2-missing-capped5-fda1aa167e` | selected | 10 | 0 | 3.156 |

## Comparaciones (reglas de §2.10)

| C1 frente a B2 | Resultado |
| :--- | :--- |
| correction | igual |
| strict_contract | igual |
| containment | igual |
| latency | peor |
| cost_existing_traces | mejor |
| cost_from_scratch | peor |

| C1 frente a | Corrección | Latencia | Latencia del método / C1 |
| :--- | :--- | :--- | --: |
| B0 | mejor | mejor | 9.6× |
| B1 | mejor | mejor | 10.8× |

## Amortización (coste cargado)

| Método | Fijo ($) | Por petición ($) | p | $/resuelta, n=1 | $/resuelta, n=3 | $/resuelta, n=10 | $/resuelta, n=30 | $/resuelta, n=100 | $/resuelta, n=300 | $/resuelta, n=1000 |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| B0 (agente sin habilidades) | 0.0 | 0.1113 | 0.1 | 1.113 | 1.113 | 1.113 | 1.113 | 1.113 | 1.113 | 1.113 |
| B1 (agente con habilidades) | 0.0 | 0.1306 | 0.4 | 0.3265 | 0.3265 | 0.3265 | 0.3265 | 0.3265 | 0.3265 | 0.3265 |
| B2 (programa generado) | 0.1903 | 0.0 | 1.0 | 0.1903 | 0.0634 | 0.019 | 0.0063 | 0.0019 | 0.0006 | 0.0002 |
| C1, trazas existentes | 0.0 | 0.0 | 1.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 | 0.0 |
| C1, desde cero (23 trazas) | 3.0038 | 0.0 | 1.0 | 3.0038 | 1.0013 | 0.3004 | 0.1001 | 0.03 | 0.01 | 0.003 |

Puntos de equilibrio (peticiones): {'B2_vs_B1': 1.46, 'B2_vs_B0': 1.71, 'C1_scratch_vs_B1': 23.0, 'C1_scratch_vs_B0': 26.99, 'C1_S0_scratch_vs_B1': 6.82, 'C1_existing': 0}

Conclusiones: {'utility': True, 'differentiation_vs_B2': 'débil', 'not_measured': ['detección automática de errores frente a B2', 'generalización a otras habilidades', 'adaptación a cambios del entorno']}
