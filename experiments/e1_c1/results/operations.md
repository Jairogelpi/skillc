# E1.C1.03 — Operaciones de los programas frente a los SKILL.md

Generado por `experiments/e1_c1/analyze_programs.py` a partir de `results/programs.json`. Todas las columnas son **señales automáticas** (AST de CPython + `task.md` + `column_info` de `network.json` + SKILL.md); ninguna usa conocimiento del dominio escrito a mano. La interpretación está en `docs/research/E1.C1-end-to-end-compilation.md`.

Programas: 18 (10 con habilidades, 8 sin ellas).

## 1. Programas

| Trial | Harness | Cond. | Habilidades cargadas | Procedencia | Ejecución | Partes | Líneas | Ejec. Python | Reescrituras |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | --: | --: | --: |
| `12b42-0002` | claude-code | con | 4 | reconstructed | unobserved | 1 | 239 | 0 | 2 |
| `60038-0003` | claude-code | con | 4 | reconstructed | unobserved | 1 | 246 | 0 | 2 |
| `533ff-0001` | claude-code | con | 4 | reconstructed | unobserved | 1 | 277 | 0 | 1 |
| `e04a1-0003` | claude-code | sin | 0 | recorded | unobserved | 1 | 313 | 0 | 0 |
| `55688-0002` | claude-code | sin | 0 | probable | unobserved | 2 | 313 | 0 | 0 |
| `f4164-0001` | claude-code | sin | 0 | recorded | unobserved | 2 | 436 | 0 | 0 |
| `6d2c2-0001` | codex | con | 0 | recorded | observed | 1 | 256 | 8 | 0 |
| `ef13e-0002` | codex | con | 0 | recorded | observed | 1 | 303 | 8 | 0 |
| `4d3be-0003` | codex | sin | 0 | recorded | observed | 1 | 160 | 11 | 0 |
| `0df133a793` | gemini-cli | con | 3 | probable | observed | 1 | 206 | 32 | 1 |
| `30a0751504` | gemini-cli | con | 4 | probable | observed | 1 | 203 | 9 | 1 |
| `cdced48563` | gemini-cli | con | 4 | probable | observed | 1 | 201 | 14 | 0 |
| `2d63dc8940` | gemini-cli | sin | 0 | probable | observed | 2 | 201 | 53 | 1 |
| `f934679d2b` | gemini-cli | sin | 0 | probable | observed | 1 | 120 | 22 | 2 |
| `54d14d3b90` | openhands | con | 4 | probable | observed | 1 | 361 | 17 | 1 |
| `fda1aa167e` | openhands | con | 4 | probable | observed | 1 | 267 | 10 | 1 |
| `c284f1f922` | openhands | sin | 0 | probable | observed | 2 | 264 | 16 | 0 |
| `c4a6381c0c` | openhands | sin | 0 | probable | observed | 2 | 459 | 12 | 1 |

## 2. Qué tienen en común (operaciones)

| Rasgo automático | Todos | Con | Sin |
| :--- | --: | --: | --: |
| lee `network.json` (literal) | 18/18 | 10/10 | 8/8 |
| escribe `report.json` (literal) | 18/18 | 10/10 | 8/8 |
| usa cvxpy | 8/18 | 8/10 | 0/8 |
| usa scipy.optimize | 7/18 | 2/10 | 5/8 |
| usa highspy directamente | 1/18 | 0/10 | 1/8 |
| resolutor reutilizado (función llamada ≥2 veces o bucle) | 17/18 | 10/10 | 7/8 |
| extrae duales | 17/18 | 10/10 | 7/8 |
| lee `reserve_capacity` y `reserve_requirement` | 18/18 | 10/10 | 8/8 |
| lee `baseMVA` | 18/18 | 10/10 | 8/8 |
| lee `column_info` | 0/18 | 0/10 | 0/8 |
| cubre todas las claves del esquema de salida | 18/18 | 10/10 | 8/8 |

## 3. Columnas leídas (resueltas con `column_info`)

| Columna | Programas |
| :--- | --: |
| `branch.F_BUS` | 14/18 |
| `branch.RATE_A` | 14/18 |
| `bus.BUS_I` | 14/18 |
| `bus.BUS_TYPE` | 14/18 |
| `bus.PD` | 14/18 |
| `gen.PMAX` | 14/18 |
| `gen.PMIN` | 14/18 |
| `branch.T_BUS` | 12/18 |
| `branch.BR_X` | 10/18 |
| `branch.BR_STATUS` | 9/18 |
| `gen.GEN_BUS` | 8/18 |
| `gencost.NCOST` | 6/18 |
| `gen.GEN_STATUS` | 6/18 |
| `bus.GS` | 2/18 |
| `gen.PG` | 2/18 |
| `gen.QG` | 1/18 |
| `gen.QMAX` | 1/18 |
| `gen.QMIN` | 1/18 |
| `gen.VG` | 1/18 |

## 4. Valores de la petición como literales (candidatos a parámetro)

Números de `task.md`: 1, 3, 20, 64, 99, 1501; ficheros: network.json, report.json.

| Valor | Programas | Formas observadas (transformación@papel sintáctico) |
| :--- | --: | :--- |
| `1501` | 18/18 | v@Compare.Eq ×12, v@Tuple ×4, v@Set ×3, v@Call ×1 |
| `20` | 18/18 | 1+v/100@BinOp.Mult ×8, 1+v/100@AugAssign ×5, 1+v/100@keyword ×3, 1+v/100@Call ×1, 1+v/100@Assign ×1 |
| `3` | 18/18 | v@index ×18, v@Compare.Eq ×17, v@Compare.GtE ×8, v@Compare.NotEq ×2 |
| `64` | 18/18 | v@Compare.Eq ×12, v@Tuple ×4, v@Set ×3, v@Call ×1 |
| `99` | 18/18 | v@Assign ×6, v/100@BinOp.Mult ×4, v/100@Assign ×3, v/100@Compare.Lt ×3, v@Compare.GtE ×2, v/100@arguments ×2 |
| `network.json` | 18/18 | str ×18 |
| `report.json` | 18/18 | str ×18 |

Columnas de la entrada junto a cada literal (misma sentencia o definición de sus variables): tipo inferido del parámetro.

| Valor | Columnas en su contexto (programas que las tienen) |
| :--- | :--- |
| `1501` | `branch.F_BUS` (6/18), `branch.T_BUS` (6/18), `branch.RATE_A` (5/18), `gen.GEN_BUS` (1/18) |
| `20` | `branch.RATE_A` (8/18) |
| `3` | `bus.BUS_TYPE` (14/18), `gencost.NCOST` (6/18), `gen.PG` (1/18), `bus.BUS_I` (1/18) |
| `64` | `branch.F_BUS` (6/18), `branch.T_BUS` (6/18), `branch.RATE_A` (5/18), `gen.GEN_BUS` (1/18) |
| `99` | `branch.F_BUS` (4/18), `branch.T_BUS` (4/18), `branch.RATE_A` (3/18), `gen.GEN_BUS` (1/18) |

## 5. Constantes que no vienen de la petición (decisiones implícitas)

| Constante | Programas |
| :--- | --: |
| `other:100` | 10/18 |
| `tolerance:1e-12` | 4/18 |
| `tolerance:1e-10` | 4/18 |
| `rounding:6` | 4/18 |
| `rounding:4` | 4/18 |
| `tolerance:1e-08` | 3/18 |
| `other:0.5` | 2/18 |
| `other:10` | 2/18 |
| `tolerance:5e-08` | 2/18 |
| `other:180.0` | 2/18 |
| `tolerance:1e-07` | 2/18 |
| `other:100.0` | 2/18 |
| `other:7` | 1/18 |
| `other:4` | 1/18 |
| `other:8` | 1/18 |

## 6. Resolutor y duales

| Trial | Bibliotecas | Backend | Reutilización | Escalado de duales |
| :--- | :--- | :--- | :--- | :--- |
| `12b42-0002` (con) | cvxpy | HIGHS | function called 2x | −dual÷baseMVA |
| `60038-0003` (con) | cvxpy | CLARABEL | function called 2x | +dual÷baseMVA |
| `533ff-0001` (con) | cvxpy | CLARABEL | function called 2x | +dual÷baseMVA |
| `e04a1-0003` (sin) | scipy, scipy.optimize | HIGHS-DS, HIGHS | function called 2x | −dual |
| `55688-0002` (sin) | scipy.optimize, scipy.sparse | HIGHS | function called 2x | −dual |
| `f4164-0001` (sin) | scipy.optimize, scipy.sparse | HIGHS-DS, HIGHS-IPM | function called 3x | −dual |
| `6d2c2-0001` (con) | scipy.optimize, scipy.sparse | HIGHS | function called 2x | −dual |
| `ef13e-0002` (con) | scipy.optimize, scipy.sparse | HIGHS-DS | function called 2x | −dual |
| `4d3be-0003` (sin) | scipy.optimize, scipy.sparse | HIGHS | function called 2x | +dual |
| `0df133a793` (con) | cvxpy | CLARABEL | function called 2x | +dual |
| `30a0751504` (con) | cvxpy | CLARABEL | function called 2x | +dual÷baseMVA |
| `cdced48563` (con) | cvxpy | CLARABEL | function called 2x | +dual÷baseMVA |
| `2d63dc8940` (sin) | pyomo | — | function called 2x | +dual |
| `f934679d2b` (sin) | pypower | — | — | — |
| `54d14d3b90` (con) | cvxpy, scipy | HIGHS | function called 2x | −dual÷baseMVA |
| `fda1aa167e` (con) | cvxpy, scipy | HIGHS | function called 2x | −dual÷baseMVA |
| `c284f1f922` (sin) | highspy | — | function called 2x | +dual |
| `c4a6381c0c` (sin) | scipy.optimize, scipy.sparse | HIGHS | function called 4x | −dual |

## 7. Influencia de los SKILL.md

Proporción de n-gramas de tokens (n = 6) del programa que aparecen en el código de cada habilidad (mediana) y nº de identificadores compartidos (mediana).

| Habilidad | n-gramas con | n-gramas sin | identificadores con | identificadores sin |
| :--- | --: | --: | --: | --: |
| `dc-power-flow` | 0.106 | 0.013 | 23.5 | 16.5 |
| `economic-dispatch` | 0.146 | 0.003 | 31.5 | 12 |
| `locational-marginal-prices` | 0.154 | 0.007 | 45 | 14.5 |
| `power-flow-data` | 0.040 | 0.005 | 19.5 | 15.5 |

Identificadores que **trae la habilidad** (en su código, en ≥ ½ de los programas con habilidades y en ≤ 1 sin ellas):

- `dc-power-flow`: `branches`, `bus_num_to_idx`, `buses`, `constraints`, `flow_MW`, `loading_pct`, `n_bus`
- `economic-dispatch`: `CLARABEL`, `Minimize`, `Pg_MW`, `Problem`, `Variable`, `bus_num_to_idx`, `buses`, `constraints`, `cost`, `gens`, `n_bus`, `n_gen`, `ncost`, `pmax_MW`, `prob`, `solve`, `square`, `value`
- `locational-marginal-prices`: `BINDING_THRESHOLD`, `CLARABEL`, `Minimize`, `Problem`, `balance_con`, `balance_constraints`, `branches`, `bus_num`, `bus_num_to_idx`, `buses`, `constraints`, `cost`, `dual_val`, `dual_value`, `flow_MW`, `lmp_by_bus`, `loading_pct`, `n_branch`, `n_bus`, `n_gen`, `pg_at_bus`, `prob`, `reserve_con`, `solve`, `value`
- `power-flow-data`: `bus_num_to_idx`, `buses`, `gens`, `n_bus`
