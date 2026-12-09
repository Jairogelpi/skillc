# INV-R01 — Replanteamiento científico de `skillc` (`$0.00 USD` API)

**Fecha:** 2026-12-09
**Estado:** Completado (**`$0.00 USD` consumidos**); arquitectura Rust de `skillc` **congelada** (`bfe7136`, 124/124 tests en verde). Detenido antes de implementar ninguna nueva arquitectura ni consumir API.
**Restricciones cumplidas:** `$0.00 USD` API · 0 líneas de infraestructura nueva · 0 modificaciones a resultados históricos · `holdout_v2` sellado e intacto.

---

## R01.01 — Reproducción y auditoría de mecanismos existentes

### 1. Disponibilidad real de código y reproducción local (`$0.00 USD`)

| Sistema | Identificador | Código público oficial | Licencia | Reproducción local realizada (`$0.00`) |
| :--- | :--- | :---: | :---: | :--- |
| **Guarded Agentic Compaction (GAC)** | `github.com/rrahimi-uci/guarded-agentic-compaction` (v0.7.0, ICLR 2027 draft) | **Sí** | Apache-2.0 | **Ejecutada en Docker Linux** (`python3.13`, `uv pip install -e '.[dev,live,figures]'`): **37/37 tests** de núcleo, continuación, evaluación externa e inyección de fallos en **PASS (`100 %`)**. Detectado que GAC usa `fcntl` (POSIX-only, no corre nativamente en Windows). `validate_artifacts.py` validó los artefactos de resultados hasta `validate_slides` (que requiere ejecutar antes `build_artifacts.py`). |
| **SkillCache** (NVIDIA) | `arXiv:2611.10022` (nov. 2026) | **No** (no indexado un repo abierto dedicado) | N/D | Análisis basado en el artículo y documentación pública. Cualquier evaluación local requeriría **reimplementación propia** (no reproducción oficial). |
| **AgentPRO** | `arXiv:2611.00628` (oct. 2026) | **No** (no confundir con `traversaal-ai/AgentPro`) | N/D | Análisis basado en el artículo. Evaluarlo localmente requeriría **reimplementación propia**. |

### 2. Mecanismos concretos que explican sus éxitos y sus fracasos

1. **Guarded Agentic Compaction (GAC):**
   - *Por qué funciona donde funciona:* **no** delega la síntesis a un LLM libre; usa síntesis enumerativa determinista sobre un **DSL cerrado de 23 operadores** (`src/guarded_agentic_compaction/grc/dsl.py`, `synthesize.py`), intersecando rutas de entorno presentes en **todas** las trazas de soporte, validando con `leave-one-group-out` y test de permutación, y aplicando admisión estadística exacta (Clopper–Pearson + union bound de 11 umbrales). En 3 familias GitHub (`90/90` vs `89/90`) logra `−63,1 %` tokens y `−58,7 %` coste; en BIRD text-to-SQL (`97` vs `94`), `−44,9 %` requests.
   - *Por qué falla (documentado explícitamente por los propios autores en `README.md` y `paper/iclr/notes/review_scorecard.md`):*
     - **Barrera de soporte pasivo (`>= 92` trazas por familia a `α = 0,05`, `106` con 2 candidatos):** en NESTFUL (máx. soporte `26`), API-Bank (`8`) y BFCL (`15`) **ninguna familia se compila (`0` beneficio)**; en AppWorld solo admite 1 programa despachable en el `37,9 %` de trayectorias.
     - **Puerta aprendida indistinguible de soporte fijo:** su puerta estadística no demostró frontera riesgo-cobertura superior a un simple umbral de soporte.
     - **Guardas ineficaces ante deriva de herramientas:** en pruebas con salidas corruptas de herramientas, los chequeos de runtime *«prevented no wrong answers»*.
     - **Amortización lenta:** `181–411` episodios de break-even en GitHub; y el código manual pre-modelo iguala al compilado.

2. **SkillCache (`arXiv:2611.10022`):**
   - *Mecanismo:* especialización *one-trace* que compila una ejecución exitosa en una **cápsula parametrizada** (bloques de código + pasos residuales en lenguaje natural), valida mediante replay y **devuelve el control al agente original (`fallback`)** cuando falla una suposición en runtime (`74–81 %` menos tokens en SkillsBench).
   - *Por qué falla la compilación sin trazas:* demuestra empíricamente que compilar sin experiencia consume **`124 %`** de tokens (peor que el baseline en 58/84 tareas).
   - *Limitaciones abiertas:* fijación errónea de constantes desde una sola traza, fragilidad de generalización ante variaciones de entrada, invalidación de cápsulas, y ausencia de comparador `B2` de generación directa de software reutilizable.

3. **AgentPRO (`arXiv:2611.00628`):**
   - *Mecanismo:* optimizaciones sobre operaciones existentes (sin regenerar programas completos) usando un IR jerárquico con dos ámbitos acoplados: **transformaciones de región** (fusión/batching de llamadas LLM) y **transformaciones de operación** (eliminación de lecturas redundantes distinguiendo datos necesarios para ejecutar vs. observaciones necesarias para decidir), más guardas de runtime con rollback (`−41,85 %` tokens en 115 tareas).
   - *Limitaciones abiertas:* degradación residual (`110/115` frente a `115/115` de la referencia) sobre tareas preseleccionadas con ejecuciones históricas exitosas.

---

## R01.02 — Diagnóstico comparativo frente a `skillc` (C1–C5)

| Problema / Capacidad | Estado en SOTA (GAC / SkillCache / AgentPRO) | Estado en `skillc` (C1–C5) | Clasificación |
| :--- | :--- | :--- | :---: |
| Compilar tareas puramente deterministas a código | Resuelto (GAC en DSL cerrado; SkillCache; B2 directo) | Resuelto en C1 (`10/10`) y C5.03 (`4/5`), pero empatado por B2 | **Resuelto (no diferenciador)** |
| Selección económica con restricciones y abstención conservadora | Resuelto en GAC (Clopper–Pearson, fail-closed) | Resuelto en C2–C4 (`StrategyOptimizer`, Wilson, `PipelineJoint`, `ABSTAIN`) | **Resuelto (pero sufre baja cobertura con pocas muestras)** |
| Compilación de contexto y caché con invalidación | Parcial (AgentPRO lecturas redundantes; SkillCache cápsulas) | Validado manualmente en C3 (`−87,5 %` tokens, `F1 = 0,843`) y runtime C4 | **Resuelto en runtime; no descubierto automáticamente** |
| Devolución de control (`fallback`) al agente original | Implementado en SkillCache y AgentPRO | Parcial (`Cascade`, sin escalado automático al agente `B1` completo en C5) | **Parcial** |
| Generalizar reglas desde pocas trazas sin sobreajuste ni listas cerradas | Frágil en SkillCache (1 traza); imposible en GAC (`< 92` trazas) | Fallido en C5.05 (`2/9` vacíos) y empatado con `B2-B` en C5.06.02 (`dev_q03` omitió `PRD`) | **NO RESUELTO (cuello de botella central)** |
| Adquirir activamente el mínimo de evidencia necesaria para distinguir hipótesis | **Ausente** en GAC (pasivo), SkillCache (1 traza pasiva) y AgentPRO | **Ausente** en C1–C5 | **BRECHA ABIERTA** |

**Conclusión de R01.02:** El problema fundamental no es ejecutar programas ni optimizar costes una vez que conocemos la regla correcta — eso ya lo resuelven GAC, SkillCache, AgentPRO y nuestro propio `SkillEngine`. La brecha abierta es el **problema de inducción bajo presupuesto**: cómo pasar de 1 ejecución exitosa a una regla general fiable **sin esperar pasivamente 92 trazas (GAC)** y **sin adivinar una hipótesis arbitraria desde 1 traza (SkillCache / C5.06.02)**.

---

## R01.03 — Nueva hipótesis experimental y contraste honesto con antecedentes

### Hipótesis experimental
> **Compilación guiada por adquisición activa de evidencia con coste heterogéneo:** dada una habilidad (`SKILL.md`) y al menos una ejecución funcional, un compilador que (1) genera **hipótesis operativas explícitas y rivales** ($H_1, \dots, H_m$) compatibles con las observaciones actuales, (2) sintetiza o selecciona **entradas/consultas discriminantes** donde las hipótesis discrepan, y (3) adquiere evidencia priorizando la relación **Valor de la Información / Coste** ($\text{VOI}(q) / \text{Cost}(q)$) a través de oráculos de distinto coste (inspección de esquema `\$0` < prueba determinista local `\$0` < consulta puntual `~\$0,002` < ejecución completa de agente `B1` `~\$0,050`), alcanzará equivalencia funcional sobre casos no vistos con **menor coste total de adquisición de evidencia** que la generación directa con reparación (`B2`) y que la compilación pasiva desde trazas (`B3`).

### Contraste riguroso con antecedentes (sin reclamar novedad falsa)
Ninguno de los bloques individuales es nuevo:
1. **Síntesis inductiva guiada por oráculos y contraejemplos:** `CEGIS` (Solar-Lezama et al., 2006), `OGIS` (Jha & Seshia, 2017) y síntesis basada en **Distinguishing Inputs** (Jha et al., ICSE 2010).
2. **Aprendizaje activo y meta-razonamiento por Valor de la Información:** `Query-by-Committee` (Seung et al., 1992; Settles, 2009) y `VOI` (Howard, 1966; Russell & Wefald, 1991).
3. **Síntesis activa y test-time scaling con LLMs (2025–2026):** `SYNTRA` (NeurIPS, síntesis transductiva como aprendizaje activo con selección greedy maximin), `$S^*$` y `ProbeGen` (generación de entradas discriminantes para podar programas candidatos generados por LLM) y `CYANEA` (selección online con bandits).

**Qué es exactamente lo que ponemos a prueba (y podría ser valioso si funciona):** la combinación de **discriminación activa de hipótesis** con **oráculos de coste heterogéneo** (aprovechando que en entornos de agentes muchas ambigüedades —como qué valores reales toma `doc["type"]` en `dev_q03`— se resuelven con una inspección de esquema de `\$0` en vez de pagar `\$0,05` por otra traza completa de `B1`) aplicada específicamente a **reducir la inferencia recurrente de agentes** manteniendo fallback seguro.

---

## R01.04 — Diseño del experimento mínimo (`B1`, `B2`, `B3`, `B4`)

### 1. Datos y aislamiento (aprovechando artefactos existentes, `holdout_v2` sellado)
Para evitar construir benchmarks nuevos o tocar `holdout_v2`, el experimento mínimo se diseña sobre **datos ya congelados en el repositorio**, con partición estricta `pool_evidencia` vs `eval_reservada_dev`:
- **Dominio 1 (ambigüedad de esquema y entidades, coste de oráculo real):** `enterprise-information-search` sobre los **15 productos `dev`** de `split.json` (15 consultas `dev`, excluyendo las vacías del cálculo principal de extracción y reportándolas por separado; `holdout_v2` permanece completamente sellado). Ejemplo concreto: a partir de `dev_q02` (`Product Vision Document`), las hipótesis rivales ($H_1$: lista fija de tipos vs. $H_2$: emparejamiento dinámico contra `set(d["type"])` del JSON) se distinguen con coste `\$0` inspeccionando el esquema de los archivos `dev` o eligiendo activamente `dev_q03` (`Product Requirements Document`) como entrada discriminante.
- **Dominio 2 (ambigüedad de reglas de borde, oráculo barato vs caro):** `organize-messy-files` / `fuzzy-match` (datos `dev` ya existentes en el repositorio), para comprobar que el mecanismo no depende de un único dominio.
- **Aislamiento simétrico:** todo código generado corre en Docker (`--network none --read-only --memory 256m --cpus 1`, sin `ANTHROPIC_API_KEY`) con proxy pre-flight endurecido (`1 byte/token + 256`, lock atómico, ledger único JSONL).

### 2. Cuatro comparadores fuertes y emparejados (mismo modelo, mismo presupuesto máximo total)

| Brazo | Mecanismo | Reglas de paridad |
| :--- | :--- | :--- |
| **`B1`** | Agente convencional | Referencia funcional y oráculo caro (`~$0,05`/consulta). |
| **`B2`** | Generación directa de código con reparación iterativa | **Autorizado explícitamente a generar sus propias pruebas, inspecciones de esquema y contraejemplos** dentro del mismo presupuesto total que `B4`. |
| **`B3`** | Compilación **pasiva** guiada por trazas | Recibe `k = 1, 2, 3` trazas de `B1` seleccionadas aleatoriamente (sin discriminación activa; análogo a SkillCache pasivo). |
| **`B4`** *(nueva hipótesis)* | Compilación guiada por **adquisición activa de evidencia** | 4 funciones independientes en un prototipo mínimo (~250 líneas Python, sin tocar `src/` en Rust): (1) generador de hipótesis rivales, (2) generador de entradas/consultas discriminantes, (3) adquisidor de evidencia por $\text{VOI}/\text{Cost}$ (esquema `\$0` → test local `\$0` → consulta puntual → `B1`), (4) selector conservador con fallback a `B1`. |

### 3. Métricas decisivas y criterios prerregistrados de GO / NO-GO
- **Métricas:** (1) `F1` medio y mínimo en casos no observados (separando consultas vacías y no vacías), (2) **coste total acumulado** (adquisición de evidencia/trazas + síntesis + ejecución recurrente + fallbacks), (3) número de invocaciones al oráculo caro `B1` necesarias para alcanzar `F1 >= 0,85`, (4) tasa de errores silenciosos (JSON válido con respuesta incorrecta), (5) amortización a $N \in \{1, 10, 50, 100\}$.
- **Criterio de GO para construir sobre `B4`:** `B4` alcanza calidad equivalente o superior a `B2` y `B3` (`F1 >= 0,85` en consultas no vacías, `ΔF1 >= -0,02`) reduciendo en **≥ 40 %** el coste total de adquisición de evidencia (o logrando **`>= +0,15 F1`** con el mismo presupuesto total de evidencia) frente a **ambos** `B2` (con pruebas propias) y `B3` (pasivo).
- **Criterio de NO-GO:** si `B4` no supera a `B2` (con pruebas propias) ni a `B3` bajo presupuesto equivalente, se descarta la hipótesis antes de desarrollar más infraestructura.

*(Detenido aquí con `$0.00 USD` gastados en `INV-R01`, sin implementar ninguna nueva arquitectura y sin consumir API.)*
