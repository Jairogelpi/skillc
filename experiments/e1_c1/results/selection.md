# E1.C1.01 — Selección de la habilidad

Generado por `experiments/e1_c1/select_skill.py`.

| Tarea | Éxito con habilidades | Éxito sin habilidades | Efecto de la habilidad (pp) | Llamadas (con) | Tiempo del agente (con) |
| :--- | --: | --: | --: | --: | --: |
| `energy-market-pricing` | 13/15 | 10/15 | +20 pp | 25 | 388 s |
| `exoplanet-detection-period` | 14/15 | 12/15 | +13 pp | 33 | 1146 s |
| `financial-modeling-qa` | 6/15 | 8/15 | -13 pp | 23 | 272 s |
| `mars-clouds-clustering` | 11/15 | 13/15 | -13 pp | 13 | 232 s |
| `organize-messy-files` | 6/15 | 4/15 | +13 pp | 26 | 250 s |

## Convergencia de operaciones en `energy-market-pricing`

Trials con comandos visibles: 24/30 (Claude Code vía ACP no registra comandos).

| Operación (rasgo léxico) | Trials |
| :--- | --: |
| resuelve con cvxpy | 14/24 |
| resuelve con scipy.optimize | 14/24 |
| resuelve con pyomo/pulp | 10/24 |
| extrae duales (LMP) | 19/24 |
| instala paquetes (pip) | 24/24 |
| escribe report.json | 24/24 |
