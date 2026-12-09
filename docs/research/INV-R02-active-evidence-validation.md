# INV-R02 — Validación offline del mecanismo de adquisición activa de evidencia (`$0.00 USD` API)

**Fecha:** 2026-12-09
**Veredicto R02.04:** **NO-GO condicional para la formulación actual de `P3` (VOI/coste sin separación de ámbitos ni confirmación mínima end-to-end).** No se integra nada en `skillc` y no se pasa todavía a experimentos con API frente a `B2`/`B3` hasta resolver las dos causas de error silencioso descubiertas.
**Gasto real de API:** **`$0.00 USD`** · **Cambios en núcleo Rust:** `0` · **`holdout_v2`:** sellado e intacto.

> **Aviso metodológico obligatorio:** Todos los costes de API reportados en este informe (`api_cost_usd_simulated`) son **costes simulados** basados en tarifas de referencia (`$0.002` consulta puntual, `$0.050` agente `B1`) y **NO representan ahorros económicos reales en vivo**.

**Artefactos reproducibles:**
- Prototipo independiente (Python stdlib): `experiments/inv_r02/active_evidence.py`
- Pruebas unitarias de invariantes (5/5 PASS): `experiments/inv_r02/test_active_evidence.py`
- Suite experimental en 3 dominios + ablation: `experiments/inv_r02/run_experiments.py`
- Resultados completos (30 semillas/escenario): `experiments/inv_r02/inv_r02_results.json`

---

## R02.01 — Formalización explícita

1. **Espacio de hipótesis con escape explícito:** $\mathcal{H}^+ = \{h_1, \dots, h_m\} \cup \{h_{\varnothing}\}$, donde $h_{\varnothing}$ (`__NULL__`, masa inicial `prior_null = 0.15`) representa el evento *«ninguna hipótesis candidata en $\mathcal{H}$ es correcta»*.
2. **Contrato de oráculo (`OracleContract`):** cada oráculo $o \in \mathcal{O}$ declara ámbito (`scope`), coste API simulado (`api_cost_usd`), tiempo computacional (`compute_ms`), fiabilidad $r_o \in (0.5, 1.0]$ y qué demuestra (`claims_proven`). El coste efectivo es estrictamente positivo:
   $$c_{\text{eff}}(o) = \max\!\left(\epsilon,\; \text{api\_cost\_usd}(o) + \lambda \cdot \frac{\text{compute\_ms}(o)}{1000}\right), \quad \epsilon = 10^{-5},\; \lambda = 10^{-4}$$
   eliminando toda división entre cero y manteniendo separados `api_cost_usd` y `compute_ms`.
3. **Actualización bayesiana con oráculos imperfectos:** para un oráculo con fiabilidad $r_o$ y $k$ salidas posibles, $P(Y=y \mid h_i, o) = r_o$ si $h_i(q) = y$ y $(1-r_o)/(k-1)$ en caso contrario; para $h_{\varnothing}$, $P(Y=y \mid h_{\varnothing}) = 1/k$. Así un fallo puntual de un oráculo ruidoso (`B1`, $r_o < 1$) no elimina irreversiblemente a $h^*$.
4. **Políticas evaluadas bajo exactamente las mismas hipótesis, pruebas y oráculos:**
   - **`P0`**: selección aleatoria uniforme.
   - **`P1`**: menor coste efectivo primero (`-c_eff(o)`).
   - **`P2`**: máxima ganancia de información esperada $I(H; Y_{q,o} \mid \mathcal{E})$ ignorando el coste.
   - **`P3`**: adquisición activa multifidelidad maximizando $I(H; Y_{q,o} \mid \mathcal{E}) / c_{\text{eff}}(o)$.
5. **Parada, abstención y separación de evaluación:** compila $h^*$ si $\max_i P(h_i \mid \mathcal{E}) \ge 0.88$ y $P(h_{\varnothing} \mid \mathcal{E}) < 0.12$; abstiene (`fallback` al agente) si $P(h_{\varnothing} \mid \mathcal{E}) \ge 0.45$ o se agota presupuesto/pool. Toda calidad se mide sobre un conjunto de evaluación **independiente y disjunto** del pool de adquisición.

---

## R02.02 y R02.03 — Resultados experimentales en 3 dominios (`30` semillas por escenario)

### 1. Resumen por escenario (costes de API simulados, calidad medida en evaluación independiente)

| Escenario | Política | Coste API sim. (USD) | Consultas | Compila | Abstiene | Error silencioso | Calidad indep. (si compila) | Ahorro sim. `P3` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`A1` Multifidelidad + 50 % redundancia** (`h* ∈ H`) | `P0` | `$0.13100` | 9,2 | 0,70 | 0,30 | 0,00 | `1,0000` | `vs P0: +98,5 %` |
| | `P1` | `$0.00393` | 9,0 | 1,00 | 0,00 | 0,07 | `0,9667` | `vs P1: +49,2 %` |
| | `P2` | `$0.10707` | 4,7 | 1,00 | 0,00 | **0,00** | **`1,0000`** | `vs P2: +98,1 %` |
| | **`P3`** | **`$0.00200`** | **8,0** | 1,00 | 0,00 | **0,10** | **`0,9500`** | *(−5,0 pp vs `P2`!)* |
| **`A2` Ausencia de `h*` (`h* ∉ H`)** | `P0` | `$0.09993` | 7,4 | 0,53 | 0,47 | 0,53 | `0,6562` | |
| | `P1` / `P2` / **`P3`** | `$0.00000` | 3,0–5,5 | 1,00 | **0,00** | **1,00** | `0,5000` | *(fallo estructural de ámbito)* |
| **`A3` Oráculos ruidosos** (`sem r=0.80`, `b1 r=0.85`) | `P0` | `$0.12073` | 8,4 | 0,53 | 0,47 | 0,00 | `1,0000` | `vs P0: +47,1 %` |
| | `P1` | **`$0.05867`** | 7,6 | 0,63 | 0,37 | 0,07 | `0,9474` | **`vs P1: −9,0 %`** |
| | `P2` | `$0.11147` | 7,1 | 0,67 | 0,33 | **0,03** | **`0,9875`** | `vs P2: +42,6 %` |
| | **`P3`** | `$0.06393` | 8,0 | 0,60 | 0,40 | **0,10** | `0,9167` | *(peor que `P1` y `P2`)* |
| **`A4` Cambio de esquema** (eval independiente con tipos nuevos) | `P2` / **`P3`** | `$0.10707` / `$0.00200` | 4,7 / 8,0 | 1,00 / 1,00 | 0,00 | 0,00 / 0,10 | `1,0000` / `0,9500` | Igual que `A1` |
| **`A5` Escenario adverso** (baratas débiles, presupuesto `$0.06`) | `P0–P2` / **`P3`** | `$0.05800` / `$0.05633` | 7,0 / 7,0 | 0,00 / 0,03 | 1,00 / 0,97 | 0,00 / 0,03 | — / `0,5000` | `+2,9 %` (empate) |
| **`B1` Real `enterprise-search`** (8 acq vs 7 eval `dev`) | `P1` / **`P3`** | `$0.00800` / `$0.00800` | 12,0 / 12,0 | 0,00 / 0,00 | **1,00 / 1,00** | **0,00** | — | `vs P0/P2: +94 %`; **`vs P1: 0 %`** |
| **`B2` Real `enterprise-search`** (`H5` ausente) | `P1` / **`P3`** | `$0.00280` / `$0.00200` | 9,4 / 9,0 | 1,00 / 1,00 | 0,00 | 1,00 | `0,9531` (`H4`) | `vs P1: +28,6 %` |
| **`C1` Real `fuzzy-match`** (5 acq vs 5 eval) | `P1` / `P2` / **`P3`** | **`$0.00000`** | **3,0** | 1,00 | 0,00 | **0,00** | `0,6000` | `vs P0: +100 %`; **`vs P1/P2: 0 %`** |
| **`C2` Real `fuzzy-match`** (`F5` ausente) | `P0–P3` | `$0.00000`–`$0.00633` | 1,5–2,2 | 0,00 | **1,00** | **0,00** | — | Abstención perfecta |

### 2. Ablation study (`experiments/inv_r02/inv_r02_results.json`)

| Componente ablacionado | Con componente | Sin componente | Conclusión |
| :--- | :---: | :---: | :--- |
| **Hipótesis nula `h_null`** (escenario `h* ∉ H` con pruebas contradictorias) | Abstención **`90,0 %`**, error silencioso **`10,0 %`** | Abstención **`0,0 %`**, error silencioso **`100,0 %`** | Indispensable cuando el oráculo contradice a todas las hipótesis, pero **insuficiente** si la aceptación se dispara antes de ejecutar pruebas end-to-end (`A2`). |
| **Modelado bayesiano de ruido del oráculo** (`20 %` ruido real) | Recuperación de `H_true`: **`83,3 %`** (`r = 0,80`) | Recuperación rígida: **`43,3 %`** (`r = 1,00`) | Modelar oráculos imperfectos duplica la recuperación frente a refutación rígida. |

---

## R02.04 — Diagnóstico honesto, limitaciones y decisión

### Por qué el veredicto es **NO-GO condicional** contra los criterios de `INV-R01`
1. **Incumplimiento de pérdida máxima de calidad (`<= 2 pp`) y errores silenciosos:** en `A1`/`A4`, `P3` ahorró `98 %` frente a `P0`/`P2` y `49 %` frente a `P1`, pero sufrió un **`10 %` de errores silenciosos** (`−5,0 pp` frente a `P2`), porque una sola consulta semántica ruidosa (`r = 0,90`) bastó para superar `accept_threshold = 0,88` tras eliminar a las demás hipótesis con pruebas baratas.
2. **Defecto estructural descubierto en `A2` (`100 %` errores silenciosos):** permitir que pruebas baratas de **ámbito parcial** (`schema_probe`, `local_check`) eleven la probabilidad posterior de la última hipótesis superviviente hasta el umbral de compilación provoca que se compile una hipótesis falsa (`H_all_part`) **sin haber ejecutado ni una sola verificación end-to-end**.
3. **Empate con la política trivial `P1` en dominios reales (`B1`, `C1`) y pérdida en `A3`:**
   - En `C1` (`fuzzy-match`), `P1` (menor coste primero) empató exactamente con `P3` (`$0.00000`, `3,0` consultas, `0 %` errores).
   - En `B1` (`enterprise-information-search`), `P1` y `P3` empataron (`$0.00800`, `100 %` abstención porque `H4` y `H5` apenas discrepan en los 8 productos `dev`).
   - En `A3` (oráculos ruidosos), `P3` costó **`9 %` más que `P1`** y tuvo más errores silenciosos (`10 %` vs `3 %` de `P2`).

### Bajo qué condiciones concretas SÍ resulta útil `P3` (y qué habría que corregir antes de probar contra `B2`/`B3`)
`P3` solo aporta ventaja clara sobre `P1` y `P2` cuando:
1. Coexisten **muchas pruebas baratas redundantes** (donde `P1` malgasta consultas en redundantes y `P2` salta directo al oráculo caro), **Y**
2. Se impone una **regla de separación de ámbitos en dos fases**:
   - **Fase 1 (poda barata):** las pruebas de ámbito parcial (`schema_probe`, `local_check`) **solo pueden refutar** hipótesis incompatibles, **nunca** contribuir a cruzar `accept_threshold` de compilación end-to-end.
   - **Fase 2 (confirmación end-to-end):** compilar exige al menos $k \ge 2$ confirmaciones independientes en ámbito `end_to_end` (evitando el `10 %` de errores silenciosos de `A1` y el `100 %` de `A2`).

### Limitaciones declaradas
- Costes de API 100 % simulados; hipótesis construidas a mano a partir de fallos reales previos (no generadas automáticamente todavía); muestra pequeña en `fuzzy-match` (`5` acq / `5` eval).

### Recomendación
**NO avanzar todavía a un experimento con API contra `B2` y `B3`, ni integrar nada en `skillc`.** Si deseas seguir explorando esta línea (`$0.00 USD`), el siguiente paso lógico sería una micro-iteración offline (`INV-R02-R1`, `0 USD`) implementando la **separación de ámbitos (poda barata + confirmación end-to-end)** para comprobar si `P3` consigue reducir errores silenciosos a `<= 2 %` manteniendo `>= 40 %` de ahorro frente a `P1` y `P2`; si tampoco lo logra, cerrar definitivamente la hipótesis `B4`.
