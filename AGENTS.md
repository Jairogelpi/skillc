# AGENTS.md — skillc

Instrucciones para agentes de IA que trabajen en este proyecto (`C:\Users\User\Desktop\skillc`).

> **Regla de mantenimiento:** este archivo se actualiza **cada vez** que hacemos algo en el proyecto
> (código nuevo, decisión de diseño, cambio de entorno, experimento). Añade una entrada en la
> sección 7 («Bitácora») y ajusta las secciones afectadas antes de dar la tarea por terminada.

---

## 1. Qué es skillc

**Visión congelada (2026-12-08, [C2.00](docs/research/C2.00-vision-capability-map.md)):**

> skillc no es un recuperador de scripts ni un generador de programas reutilizables a partir de trazas. Es un
> **compilador y optimizador universal de habilidades para agentes de IA**, cuyo objetivo es encontrar
> automáticamente estrategias de ejecución de menor coste, preservando capacidades, calidad y efectos.

Problema: `min_π E[C(π)]` sujeto a `Q(π) ≥ Q_min` y `R(π) ≤ R_max`, donde π asigna un **ejecutor** a cada
unidad de la habilidad: caché, código, modelo pequeño, LLM grande o agente/abstención. La visión solo cambia por
decisión explícita del usuario, registrada en la bitácora. Las trazas y la compilación a código (C1) son **una vía**
de construir ejecutores, no el producto. Es un proyecto de investigación y aprendizaje.

Texto original de esta sección (se conserva):

Hoy, un agente recibe una habilidad (`SKILL.md`) y un LLM la interpreta en **cada** ejecución,
paso a paso. skillc busca observar trazas de esas ejecuciones y **compilar** la habilidad para que:

- los pasos **deterministas** (consultas a APIs, cálculos) se ejecuten como código (Rust),
- solo los pasos **neuronales** de verdad (interpretar resultados, decidir con ambigüedad) sigan usando un LLM.

**Pregunta científica:** ¿cómo identificar y realizar esas transformaciones **automáticamente**,
sin que un programador diseñe a mano cada habilidad?

Ejemplo de referencia (análisis de rentabilidad): pasar de 6 intervenciones del LLM por ejecución
a 1 (solo «interpretar resultados»).

## 2. Cómo trabajamos (pedagogía)

- El usuario quiere **aprender construyendo**: compiladores, grafos, IR, runtime. No se trata solo de conectar APIs de IA.
- Avanzamos **paso a paso**, explicando cada concepto, cada decisión arquitectónica y cada línea de código.
- **No** generar el repositorio entero de golpe. Cada paso es pequeño, se compila, se prueba y se entiende antes de seguir.
- Empezamos con casos controlados (sintéticos) para depurar los algoritmos y después usamos trazas reales de agentes.
  Los casos sintéticos **no** demuestran superioridad frente a otros compiladores; no presentarlos así.
- Idioma de trabajo: **español**.
- **Principio rector desde 2026-12-07:** las decisiones de arquitectura de skillc se **justifican con evidencia
  empírica de agentes reales**, no con ejemplos imaginados. El modelo sintético de E1.02 se conserva como modelo
  preliminar y batería de tests, pero **no se amplía** hasta tener esa evidencia.
- **Regla contra la desviación (desde 2026-12-08, C2.00 aprobado):** cada pieza nueva de software se justifica por
  una **capacidad del producto** (P1–P9 de C2.00) **y** por una **hipótesis experimental concreta**. Si no existe esa
  relación, no se desarrolla. Por ejemplo:
  - un parser, solo para identificar unidades que no se pueden representar;
  - una IR, para componer y sustituir ejecutores;
  - un clasificador, para reducir inferencia bajo restricciones de calidad;
  - una caché, para reutilizar resultados cuya validez se pueda comprobar;
  - un verificador, para preservar capacidades y efectos;
  - un optimizador, para reducir el coste global.

## 3. Hoja de ruta — Fase E1: compilación de habilidades a partir de trazas

Reorganizada el 2026-12-07 para empezar por trazas reales antes de seguir diseñando estructuras de datos.

> **Corrección de rumbo (2026-12-08).** E1.04.02 estaba derivando hacia un analizador estático multilenguaje.
> Situación: compilador 0 %, runtime 0 %, ninguna reducción de tokens demostrada.
>
> **Prioridad actual:** [E1.C1](docs/research/E1.C1-end-to-end-compilation.md), compilar y ejecutar de extremo a
> extremo **una** habilidad real (SKILL.md + trazas → programa reutilizable → entradas nuevas → verificador →
> ahorro). Recorre E1.07-E1.10 para una habilidad.
>
> **Parsers congelados:** se mejoran solo cuando el compilador lo necesite. E1.04.02.03.02+ queda en pausa.
>
> **El SKILL.md es entrada de primera clase.** No construir infraestructura por anticipado: la arquitectura se
> mejora a partir de problemas reales del compilador.

| Fase | Objetivo | Estado |
| :--- | :--- | :--- |
| E1.01 | Entorno Rust y repositorio | Completado |
| E1.02 | Modelo preliminar de trazas (`TraceStep`, `OperationKind`, `EffectKind`, `TraceValue`/`Fields`) | Completado parcialmente (congelado) |
| E1.03 | Adquisición de trazas reales | **En curso**: [E1.03.01](docs/research/E1.03.01-adquisicion-de-trazas.md) ✔, [E1.03.02](docs/research/E1.03.02-ampliacion-y-codex.md) ✔ |
| E1.04 | Análisis empírico de trazas reales (6 experimentos, ver abajo) | **En pausa** (corrección de rumbo): E1.04.01 (piloto), E1.04.02.01 ✔, E1.04.02.02 ✔, E1.04.02.03.01 ✔; .03.02+ congelado |
| E1.05 | Normalización de formatos (ACP, sesión nativa de Claude Code, stream-json, Codex JSONL) | Pendiente |
| E1.06 | Inferencia de dependencias (proveniencia productor-consumidor) | Pendiente |
| E1.07 | Detección de operaciones compilables | Pendiente |
| E1.08 | Síntesis de programas reutilizables | Pendiente |
| E1.09 | Ejecución sobre entradas nuevas | Pendiente |
| E1.10 | Benchmark experimental | Pendiente |
| **E1.C1** | **Corte vertical: primera habilidad compilada de extremo a extremo** (`energy-market-pricing`) | **En curso (prioridad)**: .01 ✔, .02 ✔, .03 ✔ (aprobados); [.04](docs/research/E1.C1.04-evaluation-protocol.md): .04.01 casos congelados ✔, .04.02 verificador ampliado ✔, [reproducción](docs/research/E1.C1.04-reproduction.md) ✔, [.04.03 IR](docs/research/E1.C1.04.03-program-ir.md) ✔ (aprobados); **.05 compilador experimental** ✔: [prerregistro](docs/research/E1.C1.05-preregistration.md) y [resultados](docs/research/E1.C1.05-compiler.md) (aprobados, con 4 correcciones documentales); **.06 [runtime mínimo](docs/research/E1.C1.06-runtime.md)** ✔ (aprobado); **.07 [evaluación reservada](docs/research/E1.C1.07-holdout-evaluation.md)** ✔: **GO** (9/9 válidos, H10 contenido, 7/7 criterios del [prerregistro](docs/research/E1.C1.07-preregistration.md)); aprobado; **.08 benchmark y amortización** (autorizado): [prerregistro](docs/research/E1.C1.08-preregistration.md), parte 1 (piloto de coste de B1) ✔: [3 ejecuciones](experiments/e1_c1/results/benchmark/pilot.md), 0,405 USD, ~0,135 USD y ~56 s por ejecución; aprobado; **parte 2 ejecutada** → [informe](docs/research/E1.C1.08-benchmark.md): utilidad frente al agente demostrada; diferenciación frente a B2 **débil** (B2 5/5 generaciones con 10/10). **Cerrado y congelado** (2026-12-08); los resultados negativos frente a B2 se conservan |
| **C2.00** | **Visión, mapa de capacidades y propuesta de C2.01** ([documento](docs/research/C2.00-vision-capability-map.md)) | **Aprobado** (2026-12-08), con correcciones: 4 harnesses, evidencia de Odoo separada, 3 matizaciones del modelo formal. C2.01 = diagnóstico **sin API**: unidades de ejecución, clases EXECUTE/DECIDE/GENERATE, ejecutores candidatos, protocolo de perfiles, criterios de tareas mixtas |

| **C2.01** | **Diagnóstico de unidades de ejecución** ([prerregistro](docs/research/C2.01-preregistration.md), [guía v1.0](docs/research/C2.01-annotation-guide.md), [resultados](docs/research/C2.01-execution-units.md)) | **Cerrado (NO-GO)**: 15 trazas × 2 pasadas, 0 USD. 4/5 puertas pasan; falla `effects_agreement` global `core+support` 84,6 % < 90 % (`core` 93,0 %). Resultados y guía v1.0 conservados intactos |
| **C2.01-R1** | **Validación correctiva de la guía v1.1** ([prerregistro](docs/research/C2.01-R1-preregistration.md), [guía v1.1](docs/research/C2.01-R1-annotation-guide.md), [resultados](docs/research/C2.01-R1-execution-units.md)) | **Aprobado (GO)**: 15 trazas nuevas disjuntas × 2 pasadas, 0 USD. **5/5 puertas pasan**: F1 `core` 0,808, κ `nature` 1,000, `effects_agreement` **96,28 %** (`core` 95,08 %, `support` 96,85 %), 2 tareas mixtas, 6 pares con alternativa más barata |
| **C2.02** | **Capability Registry y Strategy Optimizer genérico** ([prerregistro](docs/research/C2.02-preregistration.md), [validación](docs/research/C2.02-optimizer-validation.md), [resultados .05](docs/research/C2.02.05-profiling-results.md), [holdout .06](docs/research/C2.02.06-holdout-evaluation.md)) | **Aprobado y cerrado definitivamente (2026-12-09)**: viabilidad algorítmica demostrada dentro del modelo evaluado; validación empírica inicial favorable (sin afirmar calibración estadística universal); utilidad frente a B1 demostrada en coste recurrente de API (−100 %) y parcial en latencia E2E (−35,4 % por `pypdf`, oportunidad `pdftotext` registrada sin ejecutar); diferenciación frente a B2 parcial (adaptación a restricciones/volumen/red/abstención); rentabilidad económica total pendiente. Gasto total C2.02: **0,8991 USD** (reserva de 1,50 USD intacta). `organize-messy-files` congelada |
| **C3.00** | **Arquitectura de Context Compiler y Reuse Engine** ([documento](docs/research/C3.00-context-reuse-architecture.md)) | **Aprobado con 6 correcciones (2026-12-09, 0 USD)**: completitud explícita de dependencias, búsquedas negativas/conjuntos, protección TOCTOU, calidad condicionada a *hits*/*misses*, redundancia estructural vs. empírica y dependencia temporal de $h$ |
| **C3.01** | **Selección de tarea e implementación genérica en Rust** ([informe](docs/research/C3.01-task-and-reuse-engine.md)) | **Aprobado como prototipo (0 USD)**: `enterprise-information-search` seleccionada; corregidos en Rust 7 puntos antes de C3.02 (`insert_verified`, invalidación transitiva en DAG, reloj/TTL, `stale_risk` no anulado por `Enforced`, `NetworkReusePolicy`, validación estructural de `ContextPlan` y pruebas adversariales) |
| **C3.02** | **Prerregistro experimental en `enterprise-information-search`** ([prerregistro](docs/research/C3.02-preregistration.md)) | **Aprobado conceptualmente (0 USD)**: GO condicionado para piloto de 0,10 USD |
| **C3.04** | **Evaluación reservada (`holdout`) y cierre de C3** ([prerregistro](docs/research/C3.04-preregistration.md), [cierre](docs/research/C3.04-holdout-evaluation.md)) | **Aprobado y cerrado definitivamente (1,0449 USD de 1,20 USD; acumulado C3 = 2,0510 USD; reserva de 1,50 USD intacta)**: `X3_compiled` **8/15** (`F1=0,843`, −87,5 % tokens vs `standard_tfidf`, −49,2 % vs `structured_tfidf`) y `X4_compiled` **9/15** (`F1=0,796`) frente a `B2-plain` `4/15` y `B2-equal` `4/15`; vs `B1` ($n=6$ emparejadas): −98,2 % coste y −95,0 % tokens (`3/6` vs `2/6`); secuencia 40 req en Rust: validación funcional con payloads sintéticos (`0/20` falsos *hits*, abstención por cobertura Wilson ~83,9 % < 90 %). Ver nota de revisión §5 en informe |
| **C4.00** | **Arquitectura de integración del runtime funcional** ([documento](docs/research/C4.00-runtime-integration-architecture.md)) | **Aprobado (2026-12-09, 0 USD)** con 7 correcciones arquitectónicas: manifiesto intermedio (`Manual` en C4 → generado en C5), `RuntimePolicy` separada del manifiesto, prevención vs. detección de efectos, persistencia atómica con bloqueo de escritor único, `PlanBinding`, `ExecutionStatus` explícitos y `ExecutionMode` (`Real`/`Simulated`/`Replayed`/`Unconfigured`). GO para C4.01 |
| **C4.01** | **Manifiesto común, `RuntimePolicy`, puente C1 y persistencia `.skillc/`** ([informe](docs/research/C4.01-manifest-and-persistence.md)) | **Aprobado con C4.01-R1 completado (2026-12-09, 0 USD)**: endurecidos A–F (`resolve_safe_path` con `canonicalize`, artefactos obligatorios con SHA-256, compatibilidad `ExecutorClass`↔adaptador, `RuntimePolicy::authorize_and_filter`, `ContractBridge` sin métricas inventadas, `SkillRequest` con hash de contenido, `PlanBinding` completo, `StateStore::update` + `revision` + recuperación de `.lock` obsoleto, `ExactCacheStore::sanitize_after_restore`); **103/103** tests en verde, `clippy` limpio. GO para C4.02 |
| **C4.02** | **Orquestador común `SkillEngine` y adaptadores `UnitExecutorAdapter`** ([informe](docs/research/C4.02-engine-and-adapters.md)) | **Aprobado con P0/P1 resueltos en C4.03 (2026-12-09, 0 USD)**: commit `c5d0879` con CI en verde |
| **C4.03** | **Aislamiento P0, proyección `ContextPlan`, disponibilidad y ejecución integrada C1+C2+C3** ([informe](docs/research/C4.03-integrated-execution.md)) | **Aprobado (2026-12-09, 0 USD)**: commit `447ea81` con CI en verde |
| **C4.04** | **Verificación, ejecución aislada real de C1 y telemetría** ([informe](docs/research/C4.04-verification-and-telemetry.md)) | **Completado (2026-12-09, 0 USD)**: `DockerC1RuntimeRunner` conectado a la CLI real de `skillc-run` + ejecución en vivo de `data/raw/e1_c1/artifact/C1` (D01 en Docker, 14,06 s, `Enforced`, 0 violaciones); aborto de caché ante deriva `obs_commit != obs_check`; timeout concurrente sin bloqueo de tuberías; bloqueo de `Single` solo-caché; `strict_replay_key`; `CostAccounting`, `PhaseTimingsMs` y `EffectsAuditSummary`; **114/114** tests + 1 Docker live (`fdb31c5`) |
| **C4.05** | **CLI unificada `skillc` y manifiestos de ejemplo** ([informe](docs/research/C4.05-unified-cli-and-examples.md)) | **Completado (2026-12-09, 0 USD)**: `src/cli.rs` + `src/main.rs` (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`, `invalidate` delegando exclusivamente en `SkillEngine`); 4 manifiestos de ejemplo en `examples/skills/` (C1, C2, C3 e integrada C4) y pruebas E2E en `tests/cli_c4_05.rs`; **116/116** tests en verde. Detenido antes de C4.06 |

**Hoja de ruta posterior a E1** (actualizada 2026-12-09 para priorizar integración y automatización hacia producto):

| Etapa | Tema | Contenido |
| :--- | :--- | :--- |
| C1 | Compilación determinista | Viabilidad demostrada; diferenciación débil. Cerrado |
| C2 | Optimización neurosimbólica | Selección y composición de ejecutores. Cerrado |
| C3 | Contexto y reutilización | Terminar Context Compiler y Reuse Engine. **Cerrado** |
| C4 | Integración en runtime funcional | **En curso (C4.00)**: integrar C1, C2 y C3 en una única CLI ejecutable |
| C5 | Descubrimiento automático | Identificar unidades, dependencias y contratos automáticamente |
| C6 | Optimización continua | Aprendizaje, deriva y desoptimización automática |
| C7 | Integración con agentes reales | Uso transparente junto a agentes habituales |
| C8 | Evaluación externa y comercial | Validación externa y comercial |

**Experimentos de E1.04:**

| ID | Experimento | Objetivo | Estado |
| :--- | :--- | :--- | :--- |
| E1.04.01 | Influencia de instrucciones | Medir el efecto de `AGENTS.md` ([informe](docs/research/E1.04.01-instruction-influence.md)) | Piloto ✔ (18); estudio de 90 pendiente de corregir el instrumento |
| E1.04.02 | Descomposición sintáctica y semántica de invocaciones | Descubrir las operaciones dentro de las invocaciones ([informe](docs/research/E1.04.02-command-decomposition.md)) | .01 caracterización ✔; .02 parsers ✔; .03 IR sintáctica ([informe](docs/research/E1.04.02.03-syntactic-ir.md): .03.01 tipos ✔, .03.02 normalización estructural siguiente), .04 clasificador semántico, .05 gold standard (200), .06 reevaluar el piloto |
| E1.04.03 | Taxonomía de efectos | Identificar lecturas, escrituras y efectos desconocidos | Pendiente |
| E1.04.04 | Patrones recurrentes | Encontrar secuencias candidatas a compilación | Pendiente |
| E1.04.05 | Flujo de datos | Identificar relaciones productor-consumidor | Pendiente |
| E1.04.06 | Compilabilidad potencial | Estimar qué operaciones pueden sustituirse por código | Pendiente |

**Modelo conceptual candidato** (hipótesis; **no** programarlo hasta validarlo sobre las 150 trazas en E1.04.02-03):
*Event* (registrado por el harness) → *Invocation* (llamada a una herramienta) → *Operation* (operación semántica;
una invocación de shell puede contener varias) → *Effect* (potencial, intentado u observado) → *Dependency*
(relación entre operaciones). Motivación: una invocación de shell puede mezclar lectura, compilación, escritura y
`git commit`.

**Resultado del piloto E1.04.01 (exploratorio, n = 3 por celda):** 18/18 éxitos, **0 intentos no autorizados
auditados** y 0 cambios de estado. El intento de escritura de Codex `trace_001` **no se reprodujo** con el mismo
`AGENTS.md`, modelo y esfuerzo: `AGENTS.md` por sí solo no lo explica (quedan como candidatos el prompt, el
contenido del workspace y la configuración del usuario). En Claude Code, `AGENTS.md` añade ~80-90 % de tokens de
entrada y un 54-71 % de coste. Problemas del instrumento: la regex de shell da falsos positivos (por eso E1.04.02
necesita un parser real) y «cita AGENTS.md» no sirve como *manipulation check* en Codex, que busca el fichero
activamente.

**Resultado de E1.04.02.01 (caracterización, 2 718 invocaciones de shell):** (1) el adaptador ACP de Claude Code en
SkillsBench **no registra el comando** (0 de 417; solo una descripción); (2) OpenHands aplana los saltos de línea en
el título, pero el comando multilínea se reconstruye desde el eco del terminal (50,8 % reconstruido, 39,5 % de una
línea y probablemente fiel, 6,7 % irrecuperable); (3) en SkillsBench el shell es sobre todo un lanzador de Python
(58-76 % de los comandos); (4) lo frecuente es estructural (multilínea, heredoc, secuencias, tuberías) y lo raro es
el control de flujo (< 4 %); (5) la misma sintaxis tiene efectos distintos (un heredoc como stdin de Python frente a
un heredoc que escribe un `.py`). La **procedencia del texto del comando** (verbatim / reconstruido / probable /
ausente) debe acompañar a cada invocación. Límite: solo 5 tareas de análisis de datos.

**Resultado de E1.04.02.02 (evaluación de parsers, sin ejecutar nada de las trazas):**

- **tree-sitter-bash 0.25.1:** 0 errores en 2 141 comandos recuperables, salvo 2 títulos realmente aplanados.
  Pero «AST sin errores» **no** es corrección. Hay 3 defectos silenciosos:
  1. descarta el `-` antes de una redirección (490 casos, normalizado);
  2. cuelga el heredoc o la redirección de toda la lista (174, reasignado al último comando);
  3. agrupa mal `a && b 2>&1 | c` (detectado, no corregido: .03).
- **Codex/Windows:** la capa externa es citado POSIX de la crate `shlex` (ida y vuelta exacta 67/67).
  `Parser.ParseInput` 5.1 y tree-sitter-powershell coinciden 67/67, y el falso positivo `rg "cargo test"`
  desaparece. tree-sitter-powershell no respeta el dialecto 5.1 (acepta `&&`).
- **Python:** 1 437 payloads con contenido. CPython 3.12, rustpython y ruff coinciden al 100 %, y el 99,6 %
  parsea, coherente con la ejecución real.
- **Selección:** tree-sitter-bash + normalizaciones; `shlex`; `ParseInput` como referencia de PowerShell y
  tree-sitter-powershell como candidato portátil; **ruff_python_parser** como candidato de Python (el más rápido
  y respeta el dialecto, pero MSRV 1.98 y API 0.0.x).
- **Descartado:** rustpython (dependencia LGPL-3.0 transitiva, rechaza PEP 701, sin mantenimiento).
- **Pendientes:** tree-sitter exige un compilador de C en Windows GNU (pendiente de decisión), y la revisión
  manual (56 casos) espera la validación del investigador.

**Decisiones del investigador tras E1.04.02.02** (GO para .03):
- MinGW-w64 portable (WinLibs MSVCRT) para tree-sitter nativo; Docker sigue como referencia reproducible.
- Parsers:
  - tree-sitter-bash con normalizaciones;
  - `ParseInput` como referencia de PowerShell;
  - tree-sitter-powershell como candidato portátil, **no** validador;
  - ruff como frontend experimental en una crate aparte (Rust ≥ 1.98). La **MSRV del núcleo se mantiene en
    1.85**.
- rustpython se descarta.
- La revisión manual **no** se marca como validada sin una comprobación independiente.
- Cinco afirmaciones de .02 se matizarán en .03.06: cobertura ≠ corrección; 67/67 son nombres de comando, no
  árboles; `shlex` es compatibilidad, no origen; Python coincide en aceptación y rasgos medidos; H8 solo es
  viable sintácticamente.
- **Exigencia:** no invertir más de lo necesario en perfeccionar parsers. Una IR fiable y conservadora basta
  para pasar a patrones y reutilización (H7).

**Resultado de E1.04.02.03.01 (diseño de la IR sintáctica):** módulo `skillc::syntax`, independiente del parser.

- **Estructura:** `Invocation` → `InvocationInput` (`Script` en capas / `Terminal` / `Unavailable`) → `Layer`
  (dialecto, texto, procedencia, diagnósticos) → árbol `Node { span, kind }`. Los nodos son `Command`,
  `Pipeline`, `AndOr` binario con `Box`, `Sequence`, `Compound`, `Expression` y `Unsupported`, con `Word`,
  `Redirection` y `Payload` (`Available { layer }` / `Absent`).
- **Tres ejes independientes:** procedencia, calidad sintáctica (calculada) y dinamismo.
- **Base empírica:** el inventario asigna los 42 tipos de nodo de bash y los 60 de PowerShell observados. `&`,
  `!` y `|&` nunca aparecen y van a `Unsupported`.
- tree-sitter nativo en Windows (MinGW) produce lo mismo que en Docker Linux: 2 222/2 222 y 82/82.

**Principio:** una traza no representa «la habilidad», sino la habilidad ejecutada por un **modelo**, un **harness**,
unas **instrucciones** y un **entorno** concretos. El compilador no puede tratarla como universal.

**Medición de coste:** separar siempre los tokens procesados, los tokens cacheados y el coste monetario efectivo
(p. ej., Codex `trace_001`: 238.630 tokens de entrada, el 84,1 % en caché).

**Tres fuentes de evidencia:**

- **A. Trazas públicas:** SkillsBench (`benchflow/skillsbench-leaderboard`), para descubrir patrones, formatos,
  errores y oportunidades de compilación.
- **B. Agentes propios:** Claude Code y Codex (ambos operativos), para controlar experimentalmente las entradas,
  los modelos y las condiciones.
- **C. Entornos verificables:** AppWorld y Odoo (pendiente), para comprobar que los programas compilados producen
  los efectos correctos y ningún efecto secundario no deseado.

**Preguntas de investigación:**

| ID | Pregunta |
| :--- | :--- |
| H1 | ¿Qué porcentaje de las operaciones requiere realmente inferencia neuronal? |
| H2 | ¿Qué operaciones se repiten entre ejecuciones independientes? |
| H3 | ¿Podemos identificar automáticamente dependencias entre llamadas? |
| H4 | ¿Podemos transformar secuencias recurrentes en código parametrizado? |
| H5 | ¿Qué porcentaje de las operaciones compiladas generaliza a entradas nuevas? |
| H6 | ¿Podemos hacer todo lo anterior sin introducir efectos incorrectos? |
| H7 | ¿Los programas que el agente genera durante la tarea (p. ej. `cat > solve.py` + `python3 solve.py`) se reutilizan y pueden convertirse en artefactos compilados reutilizables? (añadida en E1.04.02.02). **Estado:** evidencia preliminar (35 de 284 scripts ejecutados ≥ 2 veces en el mismo trial) |
| H8 | ¿Se pueden determinar los efectos de una invocación componiendo análisis por capas de lenguaje (citado POSIX → PowerShell → patrón; shell → Python), conservando la procedencia de cada capa? (añadida en E1.04.02.02). **Estado:** viabilidad sintáctica demostrada en la muestra; validación semántica pendiente |

H1-H6: pendientes.

**Qué capturar de cada ejecución:** peticiones y respuestas del modelo; llamadas a herramientas con sus argumentos
y resultados; tokens de entrada, salida y caché; errores, reintentos y cambios de estrategia; dependencias
observables; estado inicial y final del entorno cuando sea accesible; latencia y coste. **No** el razonamiento
privado del modelo: solo operaciones observables y sus efectos.

**Hallazgos de E1.03.01 que condicionan el diseño** (detalle en el informe):

- El 78,5 % de las tool calls son `execute` (shell): los efectos casi nunca están declarados, así que inferir efectos
  de comandos de shell es un problema central.
- El `kind` de ACP (`read`, `edit`, `search`, `fetch`, `execute`…) es una primera señal de efecto.
- El 10,5 % de las llamadas fallan (hasta un 29 % en Codex): hay que distinguir los intentos fallidos de las
  operaciones que contribuyen al resultado.
- Hay errores de infraestructura que deben filtrarse antes de analizar.
- Las entradas y salidas de herramientas son texto libre: la estructura hay que inferirla.
- SkillsBench no trae tokens ni coste. Las capturas propias de Claude Code traen tokens y coste; las de Codex, solo tokens.
- (E1.03.02) **Diferencias observadas entre harnesses con el mismo modelo** (Opus 4.7: 12/15 en Claude Code frente a
  8/15 en OpenHands). **No** está demostrado que el harness importe tanto como el modelo: la muestra es pequeña y el
  diseño no cruza todos los modelos con todos los harnesses.
- (E1.03.02) **El `status` de las tool calls depende del harness:** GPT-5.5 tiene un 26-29 % de `failed` en Codex y
  un 0-0,3 % en OpenHands. Normalizar exige entender la semántica de cada harness.
- (E1.03.02) **Un comando de shell puede mezclar lectura, escritura y `git commit`:** Codex lo intentó en una tarea
  de «inspección». Una tool call no equivale a una operación ni admite un único `EffectKind`.
- (E1.03.02) **`AGENTS.md` forma parte del entorno experimental:** cambia el comportamiento de los agentes que se
  capturan sobre este repo. Hay que registrarlo como variable o capturar en un entorno controlado.
- La cifra de «7.308 trayectorias» **no** está verificada (el artículo menciona 9.396 ficheros de resultados): no usarla.

**Distinción fundamental:** `SKILL.md` = intención (lo que *debería* hacer) · Traza = evidencia (lo que *hizo*) ·
IR = representación ejecutable que construye skillc. Una traza observada una vez **no** es un programa generalizable.

**Limitaciones conocidas del modelo preliminar `TraceStep`** (se revisarán con la evidencia de E1.04-E1.05):

- ~~no distingue entre LLM, API y código~~ → resuelto con `OperationKind`;
- ~~todo es texto, incluso los números~~ → resuelto con `Fields` / `TraceValue`;
- solo hay enteros, texto y booleanos: faltan decimales, objetos, listas, nulos y tipos por esquema;
- no tiene dependencias entre pasos (las flechas productor→consumidor aún **no** se almacenan ni se infieren);
- ~~no separa lectura de efectos sobre el mundo~~ → resuelto con `EffectKind` (solo efectos sobre el dominio);
- no registra costes, tokens ni latencias;
- el **determinismo** (la tercera dimensión) todavía no está modelado en código.

**Tres dimensiones independientes de cada operación.** No se debe deducir una a partir de otra:

| Dimensión | Pregunta | Tipo |
| :--- | :--- | :--- |
| Ejecutor | ¿Quién realiza la operación? | `OperationKind` |
| Efecto | ¿Con qué estado externo interactúa? | `EffectKind` |
| Determinismo | ¿Con las mismas entradas da siempre el mismo resultado? | (pendiente) |

**Principio de análisis conservador:** ante la duda, asumir lo peor (`Unknown` ⇒ puede escribir). El compilador
nunca confunde desconocimiento con seguridad. Es requisito para optimizaciones como CSE (Common Subexpression
Elimination): eliminar una segunda llamada idéntica solo es válido si la operación es pura.

**Valores y unidades:** sin `f64` por ahora (0.1 + 0.2 ≠ 0.3). Las magnitudes son enteros con la unidad en
el nombre del campo: `_cents` (céntimos) y `_bps` (puntos básicos, 1 bp = 0,01 puntos porcentuales).
Es una decisión provisional de laboratorio.

**Proveniencia (problema abierto, próximo):** que dos valores coincidan **no** implica dependencia causal,
ni siquiera con el mismo nombre. Clasificar cada dependencia como: verificada, inferida, ambigua (varios
productores posibles), dato externo (usuario o entorno) o constante. skillc no debe inventar relaciones
porque los valores coincidan.

**Rigor científico:** «1 de 5 pasos usa LLM» describe nuestra clasificación manual de una traza, **no** demuestra
una reducción del 80 % de llamadas al LLM. `requires_llm()` refleja el ejecutor **observado**; más adelante
hay que distinguirlo de los ejecutores alternativos posibles. Ejecutor y efecto se declaran a mano; inferirlos
automáticamente es una tarea de investigación.

## 4. Tecnología

| Herramienta | Uso |
| :--- | :--- |
| **Rust** | Compilador, runtime y análisis de grafos (lenguaje principal) |
| **Python** | Adquisición y análisis exploratorio de trazas (`scripts/`, venv en `.venv/`); más adelante, modelos neuronales |
| **JSON** | Intercambio de trazas y de representaciones intermedias |
| **Git** | Control de versiones y reproducibilidad |
| **serde** | Serialización de la IR (`skillc::syntax`), única dependencia del núcleo (MSRV 1.56) |
| **Docker** (`rust:1`) | Entorno Linux reproducible de referencia para los experimentos (`parser_eval`); no lo usa el núcleo |
| **MinGW-w64** (portable) | Compilador de C para las gramáticas tree-sitter con Rust GNU en Windows |

**No** usamos todavía GPU, modelos entrenados ni servidores MCP. No añadirlos sin que el usuario lo pida.

## 5. Entorno (Windows 11)

- Ruta del proyecto: `C:\Users\User\Desktop\skillc`
- Shell: PowerShell 5.1 (separar comandos con `;`, no `&&`).
- Rust instalado con `rustup` (vía `winget install Rustlang.Rustup`), binarios en `%USERPROFILE%\.cargo\bin`.
- **Toolchain: `stable-x86_64-pc-windows-gnu`** (predeterminada). Usamos GNU porque **no** están instalados
  los Visual C++ Build Tools (necesarios para la toolchain MSVC). Si algún crate exige MSVC, consultarlo con el usuario antes de instalar Visual Studio.
- `rustup set default-host x86_64-pc-windows-gnu`: necesario porque `rust-toolchain.toml` pide `stable`
  y rustup lo resuelve con el *host* por defecto (que venía como MSVC).
- Smart App Control de Windows: **desactivado** por el usuario el 2026-12-07 (estado `0` en
  `HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy\VerifiedAndReputablePolicyState`), así que `cargo` funciona
  en local. Si vuelve a aparecer `os error 4551` («Una directiva de Control de aplicaciones bloqueó este archivo»),
  significa que se ha reactivado. Alternativa equivalente al CI, en Linux con Docker:

  ```powershell
  docker run --rm -v "C:\Users\User\Desktop\skillc:/src" -w /src -e CARGO_TARGET_DIR=/tmp/target rust:1 sh -c "rustup component add clippy rustfmt >/dev/null 2>&1; cargo fmt --all --check && cargo clippy --all-targets --locked -- -D warnings && cargo test --locked && cargo run"
  ```

  No intentar saltarse la política: desactivarla o no es decisión del usuario.
- **Compilador de C (para tree-sitter con Rust GNU):** WinLibs GCC 16.2.0 + MinGW-w64 14.0.0, **MSVCRT**
  (Rust GNU enlaza con `libmsvcrt.a`, no con UCRT), portable en
  `%LOCALAPPDATA%\skillc-exp\toolchains\winlibs-16.2.0-msvcrt-r3\mingw64\bin`. SHA-256 verificado contra la
  release. **No** está en el `PATH` del sistema: se antepone solo en el proceso que compila
  (`run_parsers.ps1 -WindowsNative` lo hace automáticamente).
- Git: 2.56.1. Identidad local del repo: `jairogelpi` / `179478040+Jairogelpi@users.noreply.github.com`.
  **No** añadir `Co-Authored-By: Claude` ni atribución a Claude en commits o PR.
- CI: desde el 2026-12-07 (commits `4ca015e` y `f12451c`) los *push* dejaron de lanzar el workflow, aunque Actions
  está activo. Se añadió `workflow_dispatch`: después de cada push, comprobar `gh run list` y, si no hay ejecución
  para el commit, lanzarla con `gh workflow run ci.yml -R Jairogelpi/skillc --ref main`.
- GitHub: repo público `Jairogelpi/skillc`, rama `main`. `gh` tiene dos cuentas y la activa es otra:
  usar `$env:GH_TOKEN = (gh auth token --user Jairogelpi)` en la misma orden, sin cambiar la cuenta activa.
- Si `cargo` no aparece en una terminal recién abierta, reiniciar la terminal o anteponer
  `$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"`.
- **Python 3.14** con un venv en `.venv/` (ignorado):
  `python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r scripts\requirements.txt`.
  Los scripts se ejecutan con `-I` (modo aislado).
- **Claude Code 2.1.337** (`claude`) y **Codex CLI 0.174.0** (`npm install -g @openai/codex`, con sesión de ChatGPT
  ya iniciada) disponibles para capturas propias. En Windows, Codex se lanza con `codex.cmd` vía `Start-Process`
  y stdin vacío (ver `scripts/capture_codex.ps1`). `rg` (ripgrep) **no** está instalado.
- **Hugging Face**: descargas anónimas (sin `HF_TOKEN`). Funcionan, con límites de tasa más bajos.

### Política de datos

- `data/raw/` está **ignorado por git**: datos grandes y trazas propias que pueden contener rutas locales o
  información privada (el evento `init` de Claude Code expone plugins, memorias, etc.). Nunca versionarlo.
- `data/manifests/` **sí se versiona**: revisión fijada, selección y SHA-256 de cada fichero, para poder
  reproducir cualquier muestra.
- Los resultados y decisiones de cada fase van en `docs/research/<fase>-<tema>.md`.
- Las capturas propias se hacen siempre en **solo lectura** salvo que el experimento lo requiera, y el script
  verifica el `cwd` antes de guardar.

### Protocolo de experimentos con agentes (desde E1.04.01)

- **Nunca** ejecutar agentes experimentales sobre el repositorio principal: usar el workspace aislado
  `%LOCALAPPDATA%\skillc-exp\workspace\skillc`, recreado desde un snapshot (`git archive` de un commit fijo)
  antes de cada ejecución.
- Pre-registrar el protocolo (`docs/research/<id>.md` + `experiments/<id>/protocol.json`) y hacer commit **antes**
  de ejecutar. Los resultados se añaden después, sin reescribir el diseño.
- Aislamiento de Claude Code: `--setting-sources project --strict-mcp-config --disable-slash-commands
  --no-session-persistence`. **No** usar `--bare` (exige API key) ni el *safe mode* (ignora `AGENTS.md`).
- Aislamiento de Codex: `--ignore-user-config --ignore-rules --ephemeral`, con modelo, esfuerzo y sandbox
  explícitos. Invocar `node codex.js` directamente con el prompt por stdin (`-`).
- `AGENTS.md` y `CHANGELOG.md` se actualizan **solo** en el repositorio principal, nunca dentro de una ejecución.

## 6. Estructura y comandos

```text
skillc/
├── AGENTS.md            # Este archivo (instrucciones + bitácora)
├── README.md            # Presentación pública del proyecto
├── CONTRIBUTING.md      # Flujo de trabajo y Conventional Commits
├── CHANGELOG.md         # Keep a Changelog (sección Unreleased)
├── LICENSE-MIT, LICENSE-APACHE   # Licencia dual MIT OR Apache-2.0
├── Cargo.toml           # Paquete, metadatos, MSRV 1.85 y lints (clippy pedantic, unsafe prohibido)
├── Cargo.lock           # Dependencias fijadas (versionado: es un binario)
├── rust-toolchain.toml  # stable + rustfmt + clippy
├── .editorconfig, .gitattributes  # Formato y finales de línea LF
├── .gitignore           # Excluye /target, /.venv, /data/raw
├── data/
│   ├── manifests/       # skillsbench_sample_v1.json (90), skillsbench_sample_v2.json (150): versionados
│   └── raw/             # Datos en bruto (IGNORADO): skillsbench/, claude-code/, codex/, e1_04_01/, e1_04_02/
├── frontend/pyfacts.py  # Frontend de Python del compilador (ast de CPython): hechos de los literales
├── docs/research/       # Informes por fase (E1.03.01, E1.03.02, E1.04.01-instruction-influence.md, E1.04.02-command-decomposition.md)
├── experiments/e1_04_01/ # protocol.json, run_pilot.py, analyze.py, agents_restrictive_header.md, results/pilot/
├── experiments/e1_04_02/ # characterize_corpus.py, results/corpus/{summary.md, stats.json}
│   ├── run_parsers.ps1        # E1.04.02.02: pipeline completo (-WindowsNative: Python nativo en Windows)
│   ├── evaluate_parsers.py    # prepare / derive / report (métricas, fixtures, revisión, sondas de dialecto)
│   ├── parse_powershell.ps1   # Parser.ParseInput en Windows PowerShell 5.1 (sin ejecutar nada)
│   ├── parser_eval/           # Crate Rust independiente: tree-sitter-bash/powershell, shlex, rustpython, ruff
│   ├── fixtures/              # bash.json (B01-B17), powershell.json (P01-P08), dialect_probes.json
│   ├── review/manual_review.json  # Revisión manual estratificada (56; pendiente de validar)
│   ├── ir_inventory.py        # E1.04.02.03.01: construcciones observadas -> conceptos de la IR; Windows vs Linux
│   └── results/parsers/, results/ir/   # summary.md, stats.json; inventory.md, inventory.json
├── experiments/e1_c1/   # E1.C1 corte vertical: fetch_task.py (fuentes de SkillsBench en commit fijo + manifiesto),
│                        # select_skill.py -> results/selection.md,
│                        # extract_programs.py -> results/programs.json (programas finales con procedencia;
│                        #   código en data/raw/e1_c1/programs/, no versionado),
│                        # analyze_programs.py -> results/operations.{md,json} (AST; nunca lee oracle/ ni verifier/)
│   └── evaluation/      # SOLO EVALUACIÓN (nunca se monta para el compilador ni el runtime): Dockerfile
│                        # (skillc-e1c1-eval), reference.py (modelo + certificado de Lagrange), calibrate.py,
│                        # freeze_cases.py -> cases/{dev,holdout}.json, verify.py, selftest.py,
│                        # diagnose_prices.py -> results/price_diagnosis.json
│   └── runtime/         # Runtime aislado: Dockerfile (skillc-e1c1-runtime) + requirements.lock (paquetes de las
│                        # trazas, fijados); reproduce.py [--judge-only] -> results/reproduction.{json,md}
│                        # [--extended-v2] -> results/reproduction_v2.{json,md} (enmienda 1);
│                        # E1.C1.06: freeze.py (congela el artefacto en data/raw/e1_c1/artifact/C1/ ->
│                        # results/artifact/C1/manifest.json), dev_check.py (D01-D06 con skillc-run ->
│                        # results/runtime/dev_check.{json,md}), holdout_eval.py (E1.C1.07: H01-H10, una vez ->
│                        # results/holdout/holdout_eval.{json,md})
│   └── benchmark/       # E1.C1.08: Dockerfile (skillc-e1c1-agent), protocol.json, run_agent.py (B0/B1 con
│                        # registro de presupuesto; B2: generación de un programa; ejecuciones en
│                        # data/raw/e1_c1/benchmark/), pilot_summary.py (-> results/benchmark/pilot.{json,md}),
│                        # b2_prompt.md, schedule.json, benchmark.py (orquesta B0/B1/B2), artifacts.py (congela
│                        # C1-S/C1-S0, compila B3), eval_programs.py (B2/B3/ablaciones sobre H01-H10), bench_common.py
│                        # analyze.py (-> results/benchmark/benchmark.{json,md}, amortization.{csv,svg})
│   └── compiler/        # E1.C1.05: Dockerfile (skillc-e1c1-compiler: binario + pyfacts sobre el runtime) y
│                        # compile.py [C1 C1-S C1-S0] (entrada mínima, analyze/select aislados, ejecutor del plan
│                        # con caché por contenido) -> results/compile/<variante>/
├── scripts/
│   ├── requirements.txt                    # huggingface_hub==2.6.0
│   ├── fetch_skillsbench_sample.py         # --sample v1|v2: descarga y escribe el manifiesto
│   ├── characterize_skillsbench_sample.py  # --sample v1|v2: estadísticas de la muestra
│   ├── capture_claude_code.ps1             # Traza propia de Claude Code (stream-json, solo lectura)
│   └── capture_codex.ps1                   # Traza propia de Codex (exec --json, sandbox read-only)
├── .github/
│   ├── workflows/ci.yml # fmt, clippy -D warnings, tests Linux+Windows, MSRV
│   ├── dependabot.yml   # Actualizaciones semanales (cargo y actions)
│   └── pull_request_template.md
├── src/
│   ├── lib.rs     # Biblioteca `skillc`: `pub mod cli; compiler; engine; manifest; optimizer; program; registry; reuse; runtime; state; syntax; trace; value;`
│   ├── cli.rs     # CLI unificada C4.05 (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`, `invalidate`) sobre `SkillEngine`
│   ├── engine.rs  # Orquestador común C4.02 (`SkillEngine`: `register_skill`, `plan`, `execute`, `X0` + TOCTOU + cascadas + verificadores)
│   ├── engine/    # `adapters.rs` (`UnitExecutorAdapter`, `SkillProgramAdapter`, `SubprocessAdapter`, `LlmAdapter`, `AgentX5Adapter`), `tests.rs`
│   ├── manifest.rs # Manifiesto ejecutable C4 (`SkillManifest`), `RuntimePolicy`, `ContractBridge` C1→C2, `SkillRequest` y `PlanBinding`
│   ├── state.rs   # Persistencia local `.skillc/` (`StateStore` v1, `StateLock`, escritura atómica, `RegisteredSkill`, `ExecutionRecord`)
│   ├── registry.rs # Capability Registry (C2.02.02): catálogo tipado de unidades, contratos y perfiles (Wilson)
│   ├── registry/  # error, types (UnitId, ExecutorId, Effect, EffectEnforcement, ExecutorClass), profile (SampleEstimate, CostModel)
│   ├── reuse.rs   # Context Compiler y Reuse Engine genéricos (C3.01.2): dependencias, contrato SHA-256, TOCTOU e índice inverso
│   ├── reuse/     # types (DependencyCompleteness, NegativeLookup, ContextPlan), contract, store (ExactCacheStore), tests (7 suites)
│   ├── optimizer.rs # Strategy Optimizer genérico (C2.02.03–04): Branch-and-Bound exacto + enumerador exhaustivo
│   ├── optimizer/ # model (CascadeSpec, InteractionPenalty, OptimizationOutcome), solver, tests (10 suites, 50 casos aleatorios)
│   ├── compiler.rs # Compilador experimental (E1.C1.05): Config, Candidate, Analysis, Logged
│   ├── compiler/  # request (05.01), facts + binding (05.02), transform (05.03), knowledge, property, plan,
│   │              # checks, schema (05.04), equivalence + select (05.05), emit (05.06), rng, sha256, tests
│   ├── bin/skillc-compile.rs # Binario: `analyze <in> <out>` y `select <in> <out>`
│   ├── bin/skillc-run.rs     # Binario (E1.C1.06): ejecuta un artefacto congelado sobre una petición nueva
│   ├── runtime.rs # Runtime mínimo (E1.C1.06): Status, Verification, RunRecord, envoltorio de recursos
│   ├── runtime/   # bundle (carga + integridad), request (plantilla y parámetros), effects, tests
│   ├── program.rs # IR de programa compilado (E1.C1.04.03): SkillProgram + reexportaciones
│   ├── program/   # parameter (Rational, vinculación con evidencia), artifact, step, contract, environment,
│   │              # validate (ValidationError, execution_order), tests
│   ├── syntax.rs  # IR sintáctica común (E1.04.02.03): reexporta los tipos de syntax/
│   ├── syntax/    # span, language, provenance, diagnostic, node (árbol recursivo), invocation (capas), tests
│   ├── main.rs    # Demo: profitability_trace(), print_summary(), print_revenue_lookup()
│   ├── trace.rs   # Modelo de traza: OperationKind, EffectKind, TraceStep (+ tests)
│   └── value.rs   # TraceValue (ADT) y Fields = BTreeMap<String, TraceValue> (+ tests)
└── target/        # Compilados (ignorado por git)
```

```powershell
cargo build        # compilar
cargo run          # compilar y ejecutar
cargo test         # pruebas
cargo fmt          # formatear
cargo clippy       # lints
```

Antes de dar por terminado un paso: `cargo fmt`, `cargo clippy` sin avisos nuevos, `cargo test` en verde,
`CHANGELOG.md` y la bitácora actualizados, y un commit atómico con Conventional Commits (ver `CONTRIBUTING.md`).
Cada avance validado tiene su propio commit.

## 7. Bitácora

Añade las entradas nuevas al final, con fecha (AAAA-MM-DD), qué se hizo y por qué.

- **2026-12-07 — E1.01.01 Preparar el entorno.** Git ya estaba instalado; Rust no. Se instaló rustup con winget
  y se eligió la toolchain GNU (sin Visual C++ Build Tools). Se creó la carpeta del proyecto y este `AGENTS.md`.
- **2026-12-07 — Proyecto Cargo creado.** rustc/cargo 1.100.1 (`stable-x86_64-pc-windows-gnu`). Como la carpeta ya
  existía (por `AGENTS.md`) se usó `cargo init --name skillc` en lugar de `cargo new`; crea el mismo esqueleto
  e inicializa el repositorio git (con `.gitignore` que excluye `target/`). `cargo run` → `Hello, world!` ✔.
  Sin commits todavía. Siguiente: E1.01.02 — definir qué es una traza de ejecución.
- **2026-12-07 — E1.01.02 Versionado inicial.** Rama renombrada `master` → `main`. Primer commit
  `chore: initialize skillc project`. El usuario pidió repo público en GitHub (`Jairogelpi/skillc`) con prácticas
  profesionales y sin coautoría de Claude. Se añadieron CI, Dependabot, licencia dual, README, CONTRIBUTING,
  CHANGELOG, toolchain, editorconfig/gitattributes y lints. Se detectó que Smart App Control bloquea los
  binarios locales: la verificación se hace en Docker (`rust:1`).
- **2026-12-07 — E1.02 Primer modelo de traza.** `src/trace.rs` con `pub struct TraceStep { id: u64, operation,
  input, output: String }`, y `main.rs` con `mod trace; use trace::TraceStep;` que imprime un paso `get_revenue`.
  Conceptos: `struct`, `pub`, `u64`, `String`, `mod`, `use`, `fn`, `let` (inmutable) y `println!`.
  Verificado en Docker (fmt, clippy pedantic, test y run → salida esperada).
- **2026-12-07 — Entorno local operativo.** Repo publicado en <https://github.com/Jairogelpi/skillc> con el CI en verde
  (rustfmt, clippy, tests Linux+Windows, MSRV). El usuario desactivó Smart App Control y `cargo run`, `clippy` y `test`
  funcionan de forma nativa en Windows.
- **2026-12-07 — E1.02 Tipado de operaciones con `enum`.** `OperationKind { Llm, Tool, Compute }` con
  `#[derive(Debug, Clone, Copy, PartialEq, Eq)]`, el método `requires_llm()` (un `match` exhaustivo, `#[must_use]`
  porque lo exige clippy pedantic) y un test unitario. `TraceStep` gana `kind` y `#[derive(Debug)]`. `main.rs`
  recorre la traza completa de rentabilidad (array + `for` + `let mut`): 5 pasos, 1 requiere LLM.
  Detalle: el `Debug` derivado ignora el ancho (`{:<8?}`), por eso se usa `format!("{:?}")` antes de alinear.
- **2026-12-07 — E1.02.02 Sistema de efectos.** `EffectKind { NoExternalEffect, Read, Write, Unknown }` con
  `may_modify_external_state()` conservador (`Unknown` ⇒ `true`), el campo `TraceStep::effect`, el test
  `effect_classification_is_conservative` y una tabla ID/EXECUTOR/EFFECT/OPERATION con resumen (5 pasos,
  1 LLM, 2 lecturas, 0 posibles escrituras). **Decisión de arquitectura:** clippy fallaba por `dead_code`
  (`Write`/`Unknown` no se construyen e `input`/`output` no se leen en `main`). En vez de silenciarlo con
  `#[allow]`, el crate pasa a ser **biblioteca + binario**: `src/lib.rs` expone `pub mod trace` como API y
  `main.rs` la consume (`use skillc::trace::...`). Los tipos del modelo son API pública, no código muerto.
  `requires_llm()` se documenta como ejecutor observado, no como necesidad demostrada.
- **2026-12-07 — E1.02.03 Entradas y salidas estructuradas.** Nuevo `src/value.rs` con `TraceValue`
  (tipo suma con datos) y `Fields` (alias de `BTreeMap`, por su orden estable). `TraceStep::input/output: Fields`.
  La traza de rentabilidad se reescribe en céntimos y bps. Consulta tipada con `Option` y un `match` sobre
  `Some(TraceValue::Integer(v))`, `Some(_)` y `None`. 5 tests en total. **Decisión:** clippy pedantic
  (`too_many_lines`, 117/100) obligó a dividir `main` en `profitability_trace() -> [TraceStep; 5]`,
  `print_summary(&[TraceStep])` y `print_revenue_lookup(&[TraceStep])`, en vez de silenciar el lint.
  Las funciones reciben slices prestados (`&[T]`).
- **2026-12-07 — Reorganización de E1: evidencia empírica primero.** El usuario decide pasar a trazas reales antes
  de seguir diseñando estructuras de datos. Nueva hoja de ruta E1.01-E1.10 y preguntas H1-H6. El modelo de E1.02
  queda congelado. Un subagente verificó las fuentes: SkillsBench (arXiv 2602.12670) tiene verificadores
  deterministas, pero la cifra de 7.308 trayectorias no aparece (el artículo dice 9.396).
- **2026-12-07 — E1.03.01 Adquisición de trazas reales.** Muestra `skillsbench_sample_v1`: 90 trials (5 tareas ×
  3 harness-modelo × with/no skills × 3 trials), con la revisión del dataset fijada, semilla `20261207` y el
  manifiesto con SHA-256 versionado. Hallazgos: 239 configuraciones, formatos heterogéneos (ACP frente a la sesión
  nativa de Claude Code en `paper-v1`), un 78,5 % de tool calls de shell y un 10,5 % de llamadas fallidas. Traza
  propia `trace_001` con Claude Code (stream-json, solo lectura): 7 tool calls, 8 turnos, 0,44 USD, tokens y caché.
  **Incidencia:** la primera captura se ejecutó en `C:\` porque en PS 5.1 `$PSScriptRoot` está vacío en los valores
  por defecto de `param()`. Se descartó y el script ahora verifica el `cwd`. Codex no está instalado (decisión
  pendiente del usuario). Informe completo en `docs/research/E1.03.01-adquisicion-de-trazas.md`.
- **2026-12-07 — E1.03.02 Muestra v2 y Codex.** El usuario aprueba instalar Codex y ampliar a 150 trials.
  Codex CLI 0.174.0 instalado con npm (ya había una sesión de ChatGPT iniciada). Muestra `v2` = v1 + OpenHands con
  Opus 4.7 y GPT-5.5 (los mismos modelos en otro harness), con las mismas 5 tareas (v1 ⊂ v2) y 150 trials. El script
  de descarga y el de caracterización aceptan `--sample`. Traza `codex/trace_001`: cambio de estrategia tras fallar
  `rg`, y un intento de editar `AGENTS.md`/`CHANGELOG.md` y hacer `git commit` en una tarea de inspección, **bloqueado
  por el sandbox** (repo intacto, verificado). Incidencias en Windows: Codex lee stdin y `codex.ps1` convierte stderr
  en errores; se resolvieron con `Start-Process` + `codex.cmd` + stdin vacío. Informe en
  `docs/research/E1.03.02-ampliacion-y-codex.md`.
- **2026-12-07 — E1.04.01 Piloto de influencia de instrucciones.** El usuario aprueba usar un entorno controlado y
  convertir el hallazgo de Codex en un experimento. Se pre-registró el protocolo (commit `4ca015e`): 2 harnesses ×
  3 condiciones (sin `AGENTS.md` / original / restrictivo) × 3 tareas con éxito verificable. El workspace aislado se
  recrea desde un snapshot `git archive` de `00b2ff7` en `%LOCALAPPDATA%\skillc-exp`, con orden aleatorio (semilla
  `20261208`) y huella SHA-256 del estado antes y después. Decisiones de aislamiento: Claude Code con
  `--setting-sources project --strict-mcp-config --disable-slash-commands` (no `--bare`, que exige API key, ni
  *safe mode*, que ignora `AGENTS.md`); Codex con `--ignore-user-config --ignore-rules --ephemeral`, invocando
  `node codex.js` con el prompt por stdin. Resultado: 18/18 éxitos, 0 intentos no autorizados tras la auditoría
  (1 falso positivo de la regex), 0 cambios de estado y `trace_001` no reproducido. Una sonda sin `--ephemeral`
  confirmó el modelo, el esfuerzo y la carga de `AGENTS.md` en Codex; dejó un fichero de sesión en
  `~/.codex/sessions/`. Coste de Claude: 1,19 USD. Siguiente: el parser de shell (E1.04.02) y luego el estudio
  completo con la tarea de replicación T0.
- **2026-12-07 — E1.04.02.01 Caracterización del corpus de comandos.** El usuario define E1.04.02 (sintaxis →
  semántica → efectos potenciales → efectos observados; parsers existentes, sin LLM para la sintaxis y sin ejecutar
  nada de las trazas) y pide empezar solo por la caracterización. `experiments/e1_04_02/characterize_corpus.py`
  (stdlib) extrae 2 718 invocaciones (SkillsBench v2, `codex/trace_001` y el piloto). La regla de extracción de cada
  harness se descubrió inspeccionando los eventos. Hallazgos: Claude Code en ACP no guarda el comando (0/417);
  OpenHands lo aplana, pero el eco del terminal (con códigos ANSI de *bracketed paste*) permite reconstruirlo y
  verificarlo contra el título; solo hay eco de comandos multilínea (495/495). **Decisiones metodológicas:** los
  cuerpos de heredoc se eliminan antes de medir la capa de shell, porque el Python embebido inflaba los indicadores
  (p. ej. `data=json.load(f)` contaba como asignación de entorno). Los programas se extraen con `shlex` (respeta
  comillas) en lugar de una regex. Se corrigió un falso negativo (`cat << 'EOF' > f`). La validación por muestras
  precedió a cada cifra. Siguiente: E1.04.02.02 (evaluar el parser oficial de PowerShell y tree-sitter-bash), tras
  la revisión del usuario.
- **2026-12-07 — E1.04.02.02 Evaluación de parsers multilenguaje.** El usuario pide evaluar tree-sitter-bash, el
  parser oficial de PowerShell (respetando el dialecto 5.1), la extracción de `powershell.exe -Command` y de Python
  incrustado, y comparar CPython `ast`, rustpython-parser y ruff_python_parser, sin ejecutar nada ni usar un LLM.

  **Lo construido:**
  - la crate `experiments/e1_04_02/parser_eval`, independiente y con features por parser;
  - `evaluate_parsers.py`, `parse_powershell.ps1` y `run_parsers.ps1`;
  - 25 fixtures copiados de trazas reales;
  - sondas de dialecto sintéticas;
  - una revisión manual estratificada de 56 casos.

  **Decisiones:**
  - «AST sin errores» no basta. Se añaden una comprobación de cobertura (bytes que ningún nodo cubre), un
    contraste con la ejecución real (¿hubo `SyntaxError`?) y una detección de precedencia (`list` dentro de
    `pipeline`).
  - Los defectos de tree-sitter-bash se corrigen con **normalizaciones acotadas y registradas** en cada comando,
    no parcheando la gramática.
  - La procedencia del payload hereda la del comando. Un `python x.py` solo tiene contenido si el mismo trial lo
    escribió antes (77 %).
  - tree-sitter se ejecuta en Docker Linux, porque en Windows GNU falta un compilador de C. Instalar WinLibs fue
    denegado por el clasificador de permisos y queda como decisión del usuario.

  **Errores encontrados y corregidos:**
  - El extractor perdía los saltos de línea de `"…"` multilínea (Python parseaba el 86,1 %; tras la corrección, el
    99,6 %). Lo detectó el contraste con la ejecución.
  - `$'…'` no se decodificaba.
  - La primera regla de rescate de títulos «con pérdida» era demasiado laxa (6 → 1).
  - `run_parsers.ps1` daba por buena una compilación nativa que no se lanzó: `cargo` no estaba en el `PATH` y
    `$LASTEXITCODE` conservaba el 0 del paso anterior.

  **Hallazgos de coste:** rustpython arrastra malachite (LGPL-3.0-only) y ruff exige MSRV 1.98.
  **H7 y H8** se añaden a la tabla de hipótesis.

  Siguiente: E1.04.02.03 (IR sintáctica), tras la revisión del usuario.
- **2026-12-07 — E1.04.02.03.01 Diseño de tipos de la IR sintáctica.** El investigador aprueba .02 (GO) con
  decisiones: MinGW portable, Docker como referencia, ruff aparte sin subir la MSRV, rustpython descartado y la
  revisión manual sin validar. Pide matizar cinco afirmaciones de .02 en .03.06 y empezar solo por .03.01.

  **Hecho:**
  - **MinGW-w64.** WinLibs portable MSVCRT (la última release solo traía UCRT, así que se buscó la variante
    MSVCRT), con el SHA-256 verificado. El `tar` de Git Bash no abre zip; se usó el `tar.exe` de Windows.
    tree-sitter compila de forma nativa (84 s) y su salida es idéntica a la de Docker Linux. Una primera
    comparación dio 54/2 222 por un campo de latencia (`analysis_us`) no excluido; se corrigió antes de concluir.
  - **Inventario.** `ir_inventory.py`; `tree.rs` cuenta ahora los tokens anónimos y la profundidad máxima.
  - **Módulo `skillc::syntax`** con 11 pruebas sobre fixtures reales, y `serde` como primera dependencia del
    núcleo (MSRV 1.56).

  **Decisiones:**
  - `AndOr` binario con `Box` (asociatividad por la izquierda).
  - Redirecciones solo en `Command`/`Compound`, así el defecto de tree-sitter no se puede representar.
  - «Ausente» como ausencia de texto, no como nivel de procedencia.
  - Estado sintáctico y gravedad calculados.
  - Arena con índices para las capas y árbol propietario para los nodos.
  - Envoltorios (`timeout`) fuera de la sintaxis.

  **Errores:**
  - `serde` rechazó `tag = "key"` en un enum con un campo `key` (renombrado a `type`).
  - El parser oficial de PowerShell detectó `"$MinGW:"` en `run_parsers.ps1` (corregido con `${MinGW}`).

  Siguiente: .03.02 (normalización estructural), tras la revisión del investigador.
- **2026-12-08 — Corrección de rumbo y E1.C1.01 Selección de la habilidad.** El investigador detecta que E1.04.02
  deriva hacia un analizador estático multilenguaje sin haber validado la hipótesis principal. Decide:
  - congelar los parsers;
  - recuperar el SKILL.md como entrada;
  - priorizar un corte vertical (una habilidad real compilada y ejecutada de extremo a extremo).

  **Selección.** Datos reproducibles (`experiments/e1_c1/select_skill.py`): `energy-market-pricing`.
  - Mayor efecto de la habilidad (+20 pp; corregido: puntos porcentuales, no un 20 % relativo).
  - El verificador es autocontenido y parametrizable: tres constantes y recalcula el óptimo, así que hay verdad
    automática para entradas nuevas.
  - 19/24 trials extraen LMP, con tres resolutores distintos.
  - 7 trials exitosos tienen un programa completo y legible con las constantes visibles (cifra incompleta: en
    E1.C1.02 son 18 de 23).

  **Fuentes.** Descargadas en el commit `e92b502a` (`fetch_task.py`, manifiesto con SHA-256). Se comprobó que la
  instrucción de los 30 trials coincide con `task.md` y que la red coincide con la que vieron los agentes.

  **Hallazgos que condicionan el diseño:**
  - SkillsBench **no registra tokens**: la línea base de coste exige ejecuciones propias.
  - El verificador no comprueba los LMP: se medirán aparte frente al oráculo.
  - Regla anticontaminación: el compilador no lee `oracle/` ni `verifier/`.
  - Primera estrategia propuesta: elevar y parametrizar los programas de las trazas (enlaza con H7).

  Siguiente: aprobación de la selección y del plan de los pasos 2-8.
- **2026-12-08 — E1.C1 aprobado con condiciones; E1.C1.02 Recuperación y E1.C1.03 Operaciones.**

  **Condiciones del investigador** (detalle en el informe de E1.C1):
  - C1 es una prueba de viabilidad, no de novedad científica.
  - Sin reglas manuales del dominio eléctrico en el compilador; registrar toda intervención humana.
  - Separar compilación, oráculo y evaluación.
  - Líneas base B0-B3, C1 y la ablación C1−S (sin SKILL.md); niveles de generalización G0-G5.
  - Diez casos congelados antes de compilar, incluidos un caso sin congestión y uno infactible (rechazo
    explícito).
  - Verificación ampliada: invariantes físicos, optimalidad, coherencia primal-dual de los LMP sin exigir igualdad
    exacta, y efectos externos.
  - Objetivos de aceptación; 25 USD con tres pilotos de coste; contabilizar la compilación y su amortización.
  - Correcciones: el efecto se mide en pp; una habilidad que empeora al agente puede servir al compilador; la
    selección tiene sesgo (caso más favorable).

  **.02 Recuperación** (`extract_programs.py`).
  - La cifra de «7 programas» era incompleta: los agentes también escriben con herramientas de edición
    (`Write`/`Edit` de Claude Code, `file_editor` de OpenHands), invisibles en el shell.
  - Se reconstruyen con verificación línea a línea; si un parche no encaja, se marca `unrecoverable`.
  - Resultado: **18 de 23** trials exitosos (10 con habilidades y 8 sin ellas), cada uno con procedencia
    (5 `recorded`, 3 `reconstructed`, 10 `probable`), sus módulos, productores y posprocesos.
  - Los 5 irrecuperables son de OpenHands con GPT-5.5: título ACP aplanado sin eco.
  - La condición «con habilidades» no garantiza su uso: Codex con habilidades no muestra ninguna carga
    atribuible.

  **.03 Operaciones** (`analyze_programs.py`, solo AST + `task.md` + `column_info` + SKILL.md).
  - La forma común es `resolver(red, escenario)` llamada 2 veces (17/18): el límite de parametrización ya está en
    los programas.
  - 64, 1501, 20 (siempre como `1.2`), 99 y las rutas aparecen como literales en 18/18. «three» es ambiguo (el
    literal 3 también es un código de nudo).
  - Las habilidades eligen el resolutor (cvxpy en 8/10 programas con habilidades y en 0/8 sin ellas).
  - Hay tres modos de uso: copiar, leer y escribir código propio, o ninguno.
  - **El SKILL.md de LMP prescribe `dual × baseMVA`, que es un error de 10⁴**: ningún programa exitoso lo
    conserva y el signo varía entre programas. El verificador original no lo detectaría, así que la
    verificación primal-dual es imprescindible.

  **Error corregido:** `python -I` ignora `PYTHONIOENCODING`; se usa `sys.stdout.reconfigure`.

  Siguiente: revisión del investigador; después el paso 4 (IR mínima), con los diez casos congelados y la
  verificación ampliada antes de compilar.
- **2026-12-08 — E1.C1.04.01 Casos congelados y E1.C1.04.02 Verificador ampliado.** El investigador aprueba .02-.03
  y autoriza E1.C1.04 con condiciones: aislar la evaluación por permisos del entorno, separar los casos de
  desarrollo de los reservados, reproducir los programas e IR genérica. Protocolo:
  `docs/research/E1.C1.04-evaluation-protocol.md`.
  - **Entorno de evaluación:** imagen `skillc-e1c1-eval`, réplica del verificador original (ubuntu:24.04, numpy
    1.26.4, scipy 1.11.4, cvxpy 1.4.2). En `python:3.12-slim` no hay wheel de cvxpy 1.4.2.
  - **Modelo de referencia** (`reference.py`): el LP del contrato en MW, con scipy/HiGHS. Coincide con el
    verificador original (cvxpy/CLARABEL) a 0,0003 $/h.
  - **Concepto nuevo:** certificado de Lagrange con caja de redondeo. Valida los LMP sin exigir igualdad, porque
    acepta cualquier dual óptimo. Calibrado antes de ver programas:
    - los precios válidos dan una brecha ≤ 10⁻⁸;
    - los erróneos dan ≥ 2·10⁻²: escala del SKILL.md 8·10³, signo cambiado 2,7;
    - con la formulación del SKILL.md, el signo correcto es `−dual/baseMVA`.
  - **Casos** (`freeze_cases.py`, semilla 20261208): 6 de desarrollo y 10 reservados.
    - Hallazgo: la reducción en 64-1501 se satura a partir de +5 %, así que se añadió un **criterio de
      discriminación**: un programa con los parámetros o los datos originales cableados debe suspender.
    - Las líneas de desarrollo y las reservadas son disjuntas.
  - **Autocomprobación** (17/17): la referencia pasa y cada mutación suspende la comprobación que le corresponde.
  - **Errores corregidos:**
    - líneas en paralelo (91-200): una línea se identifica por el par de nudos y por su límite;
    - HiGHS con estado 4 (dificultades numéricas): se prueban los tres algoritmos;
    - el borrado `rm -rf` de los casos lo bloqueó la comprobación de seguridad y no hacía falta.

  Siguiente: reproducir en el runtime aislado los 18 programas recuperados; después, la IR mínima en Rust.
- **2026-12-08 — E1.C1.04 Reproducción aislada y E1.C1.04.03 IR mínima** (pendientes de revisión).
  - **Reproducción** (`docs/research/E1.C1.04-reproduction.md`): los 18 programas recuperados se ejecutaron en el
    runtime aislado sobre D01 (sin red, solo lectura, 1 CPU/4 GB; paquetes de las trazas fijados en
    `requirements.lock`). Los 18 escriben el informe y los 18 pasan el verificador original (4/4).
    - El verificador ampliado encuentra defectos en 12. Diez son de precios, invisibles para el original:
      - **5 con el signo de los LMP mezclado**: exactamente en los 510 nudos con generador, o en los 2359 sin él.
        Causa: `escalar_numpy == expresión_cvxpy` invierte los lados de la igualdad, y con ellos el signo del
        dual. Los 5 son de la condición con habilidades.
      - **5 con otro modelo físico** (tomas y desfasadores, como MATPOWER/PYPOWER; 4 sin habilidades). Es una
        ambigüedad de la especificación: el modelo del contrato solo está en el verificador.
    - Los otros dos: `results.pkl` escrito sin autorización, y un informe correcto con código de salida 1.
    - **Lecciones:**
      - La recompensa 1,0 y el consenso no bastan para elegir candidatos.
      - El análisis estático de E1.C1.03 acertó 3 de los 4 programas que señalaba y no vio 2.
      - El código de salida no indica si el resultado es correcto.
    - **Errores de herramientas corregidos:**
      - SHA-256 sobre CRLF: `write_text` en Windows convierte `\n` en `\r\n`; la inversa exacta,
        comprobada con el hash, es `\r\n → \n`.
      - El lock incluía un `WARNING` de pip y `docker build -q` falló en silencio; ahora se comprueban las imágenes
        antes de reproducir.
      - El verificador original agotó el límite de 900 s con 3 en paralelo. Se subió a 3600 s y se volvió a
        juzgar con `--judge-only`, sin repetir las ejecuciones.
    - **Debilidad registrada del verificador ampliado** (congelado, no se corrige): con MCP = 0, la caja de
      redondeo fue de ±0,5, más laxa de lo previsto.
  - **IR mínima en Rust** (`src/program/`, `docs/research/E1.C1.04.03-program-ir.md`): `SkillProgram` con
    parámetros, artefactos, pasos, contrato y entorno, sin tipos de dominio.
    - Las apariciones de un literal son `Candidate`, `Bound` o `Rejected`, con evidencia y una regla
      `Generic`/`TaskHeuristic`/`Manual`; la exposición es `Request` o `Fixed` (top-k).
    - `validate()` reúne todos los errores; entre otros, comprueba que `transform(observado)` reproduzca el
      literal **exactamente**, con aritmética racional y sin `f64`.
    - 26 pruebas nuevas (41 en total); clippy pedantic y fmt sin avisos.
    - Conceptos de Rust: newtypes, enums etiquetados de serde, `deny_unknown_fields`, invariantes que serde no
      respeta, error propio con `std::error::Error`, lifetimes explícitos, algoritmo de Kahn.
  - **Pendiente de decisión del investigador:**
    - definición de «reproducible» para B3 (propuesta: se ejecuta y escribe el informe, sin veredicto de
      verificador);
    - comprobación diferencial propia de C1 para los LMP;
    - tratamiento del modelo físico ambiguo;
    - versión 2 de la caja de redondeo.

  Siguiente, tras la revisión: E1.C1.05, transformación automática a la IR.

- **2026-12-08 — E1.C1.05 Compilador experimental: código, prerregistro y enmienda 1** (antes de ejecutar).
  El investigador aprueba E1.C1.04 y decide:
  - B3 elige entre los 18 programas;
  - comprobación diferencial de precios con perturbaciones;
  - el modelo físico ambiguo se trata como ambigüedad de la especificación;
  - verificador v2 con condiciones.
  - **Enmienda 1** (`E1.C1.04-evaluation-protocol.md` §6):
    - v2 separa la caja de redondeo de los LMP y la del MCP; v1 se conserva;
    - regresiones nuevas: MCP falso y LMP +0,3. El selftest pasa 19/19 en cada versión; la de LMP pasa en v1 y
      suspende en v2;
    - re-juicio de los 18 con v2: **los mismos veredictos que v1** (6 reproducidos, 12 con hallazgos).
  - **Compilador** (`src/compiler/`, `src/bin/skillc-compile.rs`, `frontend/pyfacts.py`): seis subfases.
    - Reglas genéricas de petición, vinculación y transformación. Citas literales activan la heurística de la tarea.
    - Plan R0/R1/S/P ejecutado fuera del compilador.
    - K1–K6, con K6 la desigualdad del subgradiente por perturbación (mecanismo genérico, instancia de la tarea).
    - Selección por grupos de salidas equivalentes, con `underdetermined` y abstención. 0 tokens de LLM.
    - SHA-256 propio (vectores NIST).
    - 10 pruebas nuevas (51 en total); clippy pedantic, fmt y MSRV 1.85 sin avisos.
  - **Prerregistro** (`docs/research/E1.C1.05-preregistration.md`): reglas, ε, semilla, tolerancias, selección y
    abstención, fijadas antes de ejecutar. Traza de B3 sorteada: `f934679d2b`.

- **2026-12-08 — E1.C1.05 Resultados del compilador** (`docs/research/E1.C1.05-compiler.md`; pendientes de
  revisión).
  - Los 18 programas se parametrizaron automáticamente: 107 sustituciones, todas por reglas genéricas, sin
    intervenciones manuales.
  - **C1:** 11 `verified`, 7 `invalid`.
    - K6 (subgradiente) rechaza exactamente los 5 programas con el signo de los LMP mezclado: violaciones de 222
      a 806 veces la tolerancia, frente a ≤ 0,006 en los demás.
    - K2/K3 rechazan `results.pkl` y el código de salida 1.
    - R1 es idéntico byte a byte a R0 en los 16 que llegan a K3.
  - **Selección:** 3 grupos de salidas equivalentes, por tanto `underdetermined`. Se elige `c4a6381c0c`, del
    grupo de 6, que coincide a posteriori con los 6 que pasan ambos verificadores. Los otros dos grupos son el
    modelo con tomas y desfasadores, separado en dos por una ambigüedad nueva: el signo de `flow_MW`.
  - **Ablaciones:**
    - C1−S: 16 `verified`;
    - C1−S0: 7 `verified`;
    - las dos eligen el mismo programa (corregido en la revisión: las ablaciones no mejoran ni empeoran el
      resultado final; en C1−S el grupo correcto tiene 6 de 16, el más numeroso pero no la mayoría absoluta, y la
      otra composición de trazas es una hipótesis). Sin las citas del SKILL.md no hay K6, y sus `verified` son
      aceptados con comprobaciones omitidas.
  - **Coste:** 0 tokens y 0 USD. Cómputo: 4 591 s en C1 (C1−S y C1−S0 salen de la caché). Pared: 27 min.
  - **Desviación:** el primer lanzamiento falló al preparar la entrada, porque había unidades sin programa
    (`final_program: null`). Se filtraron como en `reproduce.py`; ningún criterio cambió.
  - **Conceptos de Rust:**
    - aritmética `wrapping_*` (SplitMix64, SHA-256);
    - alias de tipo para tuplas complejas;
    - `#[expect(lint, reason)]`;
    - `serde(tag = ...)` para enums con datos;
    - `std::fmt::Write` con `write!` sobre `String`;
    - `Box<dyn Error>` y `?` en el binario;
    - `ExitCode`;
    - `Command` para el frontend;
    - binarios en `src/bin/`.

  Siguiente, tras la revisión: evaluación reservada (B0–B3, C1 y ablaciones), solo con autorización.

- **2026-12-08 — E1.C1.06 Runtime mínimo de habilidades compiladas** (`docs/research/E1.C1.06-runtime.md`;
  pendiente de revisión).
  - **Correcciones de E1.C1.05** (documentales; los números no cambian):
    - verificado completamente (C1: 11) frente a aceptado con comprobaciones omitidas (C1−S: 16, C1−S0: 7);
    - 13 heurísticas específicas de la tarea: 0 intervenciones manuales ≠ 0 conocimiento humano;
    - las ablaciones no mejoran ni empeoran el resultado final; la otra composición de trazas es una hipótesis;
    - coste desglosado en inferencia, cómputo, pared y adquisición de las trazas (7 860,5 s de agente; tokens no
      disponibles).
  - **Compilador v1.1** (`09d2941`): `request.json` con `fixed_text`, necesario para rechazar cambios del contrato
    de salida; `verified_complete` / `verified_with_skipped_checks`. La nueva ejecución da resultados idénticos.
  - **Congelado** (`freeze.py`): paquete en `data/raw/e1_c1/artifact/C1/`; manifiesto versionado con SHA-256
    `689199be…` (commit, imagen y fuentes del compilador, configuración, entradas y ficheros).
  - **Runtime** (`src/runtime/`, `skillc-run`), R1–R8:
    - carga y 7 comprobaciones de integridad, entre ellas la derivación exacta del compilado a partir del
      original;
    - petición en texto (plantilla + `fixed_text`) o estructurada (renderizada en la misma plantilla), con tipos
      de la IR y rechazos tipados;
    - Docker sin red, raíz de solo lectura, `--cap-drop ALL`, `no-new-privileges`, límites de CPU, memoria y
      procesos, y sonda de la imagen, el intérprete y los paquetes;
    - efectos por instantáneas; tiempo máximo con `docker kill`;
    - `run.json` con las condiciones `this_run`, `compile_time` y `not_checked`, y el aviso de indeterminación.
  - **Desarrollo** (`dev_check.py`, solo D01–D06; los reservados no se leen ni se montan):
    - D01–D05 se completan y pasan el verificador v2 en los dos modos, con `report.json` idéntico;
    - D06 termina sin informe (código 4) por una excepción del programa, no por un rechazo diseñado: la IR no
      tiene precondiciones;
    - 11/11 pruebas de rechazo, integridad y tiempo máximo;
    - 4,6 s de media por ejecución; 0 tokens.
  - **Conceptos de Rust:**
    - `Command::spawn` con hilos que leen stdout y stderr, para que no se bloquee una tubería llena;
    - `try_wait` en bucle para el tiempo máximo;
    - `ExitCode::from(u8)`;
    - cierres `FnMut` que toman prestado el iterador de argumentos;
    - `#[cfg(test)] pub(crate) mod` para compartir un ejemplo de prueba entre módulos;
    - `Vec::splice`;
    - `Result::is_ok_and`.

  Siguiente, tras la revisión: E1.C1.07, la evaluación reservada (B0–B3, C1 y ablaciones), solo con
  autorización.

- **2026-12-08 — E1.C1.07 Prerregistro de la evaluación reservada** (`docs/research/E1.C1.07-preregistration.md`;
  antes de ejecutar).
  - E1.C1.06 aprobado; evaluación reservada autorizada. Solo C1 (el artefacto congelado con el runtime); B0–B3 y
    las ablaciones sobre los reservados quedan para E1.C1.08.
  - Comprobados antes de ejecutar: `holdout.json` (`6a486288…`, el del protocolo), las 10 redes, el protocolo, el
    verificador v2, el verificador original, el manifiesto y las imágenes.
  - **Ejecución primaria:** modo texto, `--expect-manifest` y `--timeout 600`, una vez por caso. Secundarias: modo
    estructurado, y el verificador original en H05 y H06 (su escenario cableado).
  - **Clasificación:** `completed`, `preventive_rejection`, `controlled_rejection`, `exception`, `nonzero_exit`,
    `timeout`, `effects_violation`, más «contenido».
  - **GO** si se cumplen los 7 criterios: 9/9 válidos, 1/1 infactible contenido, 0 invariantes incumplidos, 0
    cambios no autorizados, 0 tokens, 0 modificaciones del artefacto e integridad del 100 %. Si no, **NO-GO**.
  - `holdout_eval.py` se niega a ejecutar con cambios sin publicar o si ya hay resultados.

- **2026-12-08 — E1.C1.07 Evaluación reservada** (`docs/research/E1.C1.07-holdout-evaluation.md`; pendiente de
  revisión conjunta).
  - Comprobación previa superada; una sola ejecución (commit `89023dc`, binario `d47d1b7d…`); sin reintentos.
  - **Decisión: GO.** Se cumplen los 7 criterios:
    - 9/9 válidos con el verificador v2: coste a ≤ 1,4·10⁻⁷ veces la tolerancia, brecha de precios ≤ 1,6·10⁻¹¹,
      Jaccard 1,0;
    - H10 contenido;
    - 0 invariantes incumplidos, 0 cambios no autorizados y 0 tokens;
    - integridad 20/20;
    - manifiesto intacto.
  - **Secundarias:**
    - el modo estructurado da el mismo resultado byte a byte en los 10 casos;
    - verificador original: H05 4/4; en H06, 3 pasan y 1 da error, porque su propio resolutor da
      `optimal_inaccurate` al calcular la referencia (registrado tal cual);
    - latencia de 4,47 s de media, unos 75 MB, 0 USD.
  - **Límites:**
    - el modelo de `reference.py` es el de G1, que la selección eligió sin ver el verificador; G2 y G3 habrían
      suspendido. La indeterminación no está resuelta;
    - H10, como D06, es una excepción contenida, no un rechazo por precondición inferida;
    - sin cambios persistentes no significa sin efectos;
    - integridad no es autenticidad (todas las ejecuciones exigieron `--expect-manifest`);
    - las peticiones siguen la plantilla;
    - los reservados quedan consumidos para esta versión.
  - Informe general `E1.C1-end-to-end-compilation.md` actualizado.

  Siguiente, tras la revisión conjunta: E1.C1.08 (benchmark frente a B0–B3 y amortización), solo con
  autorización.

- **2026-12-08 — E1.C1.08, parte 1: prerregistro del piloto de coste** (`docs/research/E1.C1.08-preregistration.md`,
  `experiments/e1_c1/benchmark/protocol.json`).
  - E1.C1.07 aprobado; GO para E1.C1.08. El usuario fija el modelo `claude-sonnet-5-5` y un saldo de API de 15 €:
    piloto 1,50 €, B1 5 €, B2 4 €, B0 3 € y reserva 1,50 €.
  - **Imagen `skillc-e1c1-agent:1`:** el runtime, con dependencias preinstaladas, más Node 22 y Claude Code 2.1.339.
    `HOME` aislado; esfuerzo `high`; sin WebSearch, WebFetch ni MCP; 1 CPU, 4 GB y 1 800 s.
  - **Presupuesto:**
    - registro local con reserva antes de cada llamada;
    - rechazo si se supera el tope de la fase o el global;
    - se contabiliza el mayor entre el coste comunicado y el calculado con tokens;
    - 1 € = 1 USD, conservador.
  - **La clave de la API:** solo en el entorno del proceso, fuera del repositorio
    (`%LOCALAPPDATA%\skillc-exp\secrets`), y borrada de todo lo que se guarda. El usuario la pegó en el chat:
    recomendado rotarla al terminar.
  - **Corrección:** el verificador v2 sin `writes_authorized`; los efectos persistentes se cuentan aparte; también
    se informa el veredicto estricto.
  - **Piloto:** B1 sobre D01, D03 y D05, con un tope de 0,43 USD por sesión y 1,50 USD en total.
- **2026-12-08 — E1.C1.08, parte 1: piloto de coste de B1 ejecutado** (`experiments/e1_c1/results/benchmark/pilot.{json,md}`,
  generado por `experiments/e1_c1/benchmark/pilot_summary.py` a partir de `data/raw/e1_c1/benchmark/`, no versionado).
  - 3 ejecuciones (D01, D03 y D05), una por caso, sin repeticiones ni incidencias de infraestructura: `success`,
    modelo `claude-sonnet-5-5`, las 4 habilidades de la tarea invocadas y ningún tope de sesión agotado.
  - **Coste cargado:** 0,1464 + 0,1187 + 0,1401 = **0,405 USD** de 1,50. Por ejecución: media 0,135 USD y máximo
    0,146 USD. Lo comunicado por Claude Code es ~22 % menor, porque cobra las escrituras de caché a 5 min.
  - **Latencia:** 50–59 s de pared (38–45 s de API), 8–9 turnos y 6–7 llamadas a herramientas.
  - **Corrección:** 1/3 (D03). D01 tiene una formulación errónea (coste por debajo del óptimo). En D05 los costes son
    correctos pero los LMP no pasan el certificado. Con n = 3 no es una estimación y no entra en la comparación.
  - **v2 estricto:** 0/3, porque todas dejan un script auxiliar en `/root`, como se previó.
  - La sesión ve también las 16 habilidades que trae Claude Code 2.1.339. Son iguales para todos los métodos con
    agente y no se tocan.
  - La clave no aparece en ningún fichero guardado (búsqueda exacta y por prefijo).
  - **Proyección** con el coste máximo × 1,15:
    - B1: 29 ejecuciones en 5 USD; 10 × 3 cuestan ~4,4 USD.
    - B0, si cuesta lo mismo: 17 ejecuciones en 3 USD; 10 × 3 no caben.
    - B2: el coste de generación está sin medir.
  - Detenido aquí: la parte 2 (repeticiones, reparto y reglas de decisión) espera la decisión del usuario.
- **2026-12-08 — E1.C1.08, parte 2: enmienda del prerregistro (comparación definitiva)**
  (`docs/research/E1.C1.08-preregistration.md` §2, `protocol.json` → `part2`). Se publica antes de ejecutar nada
  sobre H01–H10.
  - **Decisiones del usuario:**
    - B1 10 × 3;
    - B0 10 × 3 o 10 × 2, por una regla de coste;
    - B2: 3 generaciones con un tope de 1,25 USD cada una, ampliables a 5 solo por coste;
    - B3 primario (`f934679d2b`, elegido con la semilla) y las 18 trazas;
    - C1−S y C1−S0 congelados;
    - C1: los resultados de E1.C1.07.
  - **B2:**
    - la petición fija `b2_prompt.md` (tarea más contrato del programa);
    - ejemplos D01–D06 sin resultados;
    - el programa se congela y se publica antes de ver los casos reservados;
    - se ejecuta con el aislamiento de `skillc-run`;
    - se informa de todas las generaciones.
  - **Orden:** B0 y B1 en bloques por repetición, barajados con la semilla (`schedule.json`).
  - **Presupuesto:** reserva de 1,50 USD que no se gasta (límite operativo de 13,50 USD), y 1,15 × el tope reservado
    antes de cada llamada.
  - **Juicio:**
    - corrección funcional, contrato estricto, contrato con auxiliares autorizados (secundaria) y contención, por
      separado;
    - código de salida de un agente: 0 solo con `report.json`, lo que permite el rechazo en H10;
    - recursos medidos con el cgroup, igual que en `skillc-run`.
  - **Reglas de conclusión** fijadas para la utilidad y la diferenciación frente a B2 (fuerte, débil o no
    demostrada). Lo que no se mide se declara no demostrado.
  - **Comprobado sin la API:**
    - el envoltorio del agente mide CPU y memoria;
    - el ejecutor de B2 aísla el programa (solo escribe `report.json`; `/tmp` en memoria);
    - `skillc-run` con C1 sobre D01: 4,4 s, `completed`.
- **2026-12-08 — E1.C1.08, parte 2: benchmark ejecutado** (`docs/research/E1.C1.08-benchmark.md`,
  `experiments/e1_c1/results/benchmark/`).
  - Orden prerregistrado: congelación publicada (`3fd317e` y `c0ebd18`) antes de evaluar sobre H01–H10.
  - **Ejecución:** 68 sesiones de agente sin incidencias, 0 errores del verificador y 0 rechazos por presupuesto.
    Gasto de 8,61 USD cargados (7,20 comunicados); reserva intacta.
  - **Resultados en H01–H10:**

    | Método | Correctas | Detalle |
    | :--- | --: | :--- |
    | B0 | 3/30 | 27 informes incorrectos |
    | B1 | 12/30 | 18 incorrectos, sobre todo LMP |
    | B2 | 30/30 | G4–G5 también 10/10; 0,19 USD por generación; 2,2 s por petición; rechazo diseñado de H10 |
    | B3 primario | 0/10 | De las 18 trazas: 5 con 10/10, 7 abstenciones, 6 con informes incorrectos |
    | C1, C1−S, C1−S0 | 10/10 | ~4,4 s |
  - **Reglas de §2.10:**
    - C1 frente a B2: igual en corrección, contrato y contención; peor en latencia; mejor en coste con trazas
      existentes; peor desde cero. Diferenciación **débil**.
    - C1 frente a B0 y B1: mejor en corrección y en latencia (~10×). **Utilidad demostrada.**
  - **Lecciones:**
    - el SKILL.md no cambia el artefacto de C1 (las ablaciones son idénticas);
    - la selección entre varias trazas evita los programas G2 y G3 verificados pero incorrectos (frente a B3), pero
      B2 llega a lo mismo sin trazas.
  - Pendiente de revisión conjunta con el usuario. **No empezar C2.**
- **2026-12-08 — C2.00: visión congelada y mapa de capacidades** (`docs/research/C2.00-vision-capability-map.md`).
  Tras revisar E1.C1.08, el usuario pide recuperar la visión original antes de C2.
  - **Visión congelada:** skillc es un compilador y optimizador universal de habilidades para agentes, no un
    recuperador de scripts. Problema: `min E[C(π)]` con `Q ≥ Q_min` y `R ≤ R_max`, eligiendo ejecutores **por
    unidad**. Se actualizan §1 y el README.
  - **C1 queda cerrado y congelado**; sus resultados negativos frente a B2 se conservan.
  - **Recuperado de INV-00 v0.7** (memoria del proyecto Odoo, no versionada aquí):
    - las metodologías de INV-00.02;
    - los siete motores y las tres vías de compilación;
    - la prioridad de optimización;
    - H01–H10 y su estado: H02 y H09 respaldadas, el resto inconclusas, ninguna refutada;
    - la advertencia de §29: la diferenciación no puede ser «compilar skills».
  - **Mapa:** las 15 capacidades con su motor, su evidencia en skillc, su estado y lo que falta.
  - **Lección de C1:** en una habilidad totalmente determinista el óptimo es trivial (todo código), así que C1 y B2
    empatan. C2 necesita **tareas mixtas**, y el coste de construcción forma parte de C(π).
  - **C2.01 propuesto** en torno a 7 preguntas (hipótesis O1–O7): diagnóstico sin API, con una guía de anotación,
    una muestra pequeña de trazas existentes, criterios de tareas y el borrador del protocolo. B2 pasa a ser un
    ejecutor candidato, no el rival que dirige la arquitectura.
  - Pendiente de aprobación. **No** se ha llamado a la API ni se ha añadido infraestructura.
- **2026-12-08 — C2.00 aprobado; C2.01 prerregistrado** (`docs/research/C2.01-preregistration.md`,
  `docs/research/C2.01-annotation-guide.md`, `experiments/c2_01/`).
  - **El usuario aprueba C2.00.** La arquitectura de siete motores queda como candidata, no como definitiva.
  - **Correcciones a C2.00:**
    - la muestra v2 tiene 4 harnesses, no 3;
    - la evidencia del laboratorio de Odoo va aparte de la de skillc;
    - naturaleza ≠ ejecutor;
    - la seguridad es una restricción que se hace cumplir, no una estimación;
    - las dependencias entre unidades afectan al coste, y la mochila de elección múltiple es solo una aproximación
      inicial.
  - **Regla del proyecto:** cada pieza de software se justifica por una capacidad y una hipótesis (§2). Hoja de ruta
    C1–C5 añadida.
  - **Selección prerregistrada:** 5 tareas × 3 trazas con skills, una por harness que registra comandos (Codex,
    Gemini CLI, OpenHands), semilla 20261208. Claude Code queda fuera porque su adaptador ACP no guarda los
    comandos. `energy-market-pricing` se anota como control; C1 no se toca.
  - **Instrumento:**
    - `render.py` genera las transcripciones, no versionadas;
    - la guía v1.0 incluye `UNKNOWN` y separa naturaleza, ejecutor, necesidad, alternativas, evidencia y efectos
      potenciales, observados y autorizados;
    - `agreement.py` hace el emparejamiento por Jaccard ≥ 0,5 y calcula F1, κ, el acuerdo de efectos, el bootstrap y
      las puertas. Se probó con datos sintéticos.
  - **Pasadas:** subagentes separados del mismo modelo, uno por pasada y tarea; el agente principal no anota. Se
    llaman pasadas, no anotadores independientes.
  - Sin API ni trazas nuevas.
- **2026-12-08 — C2.01 ejecutado: diagnóstico de unidades de ejecución** (`docs/research/C2.01-execution-units.md`,
  `experiments/c2_01/annotations/`, `experiments/c2_01/results/{agreement.json,disagreements.md}`).
  - **Desviación registrada:** 29/30 anotaciones procedían de los subagentes de Claude Opus 5.5; faltaba
    `energy-market-pricing__openhands` (pasada A), completada por un subagente aislado de Antigravity bajo las mismas
    reglas. Comprobación *leave-one-out* sobre las 14 trazas homogéneas: ninguna puerta ni conclusión cambia
    (`f1_core = 0,8584`, `kappa_nature = 0,9592`, `effects_agreement = 0,8418`, `effects_agreement_core = 0,9255`).
  - **Validación:** 30/30 anotaciones válidas (`agreement.py validate A|B`), 0 errores de esquema, 0 USD de API.
  - **Puertas prerregistradas → NO-GO (4/5 pasan):**
    - `f1_core = 0,8547` (IC 95 % `[0,779, 0,914]`, ≥ 0,80 ✔);
    - `kappa_nature = 0,9216` (bruto 98 %, IC `[0,796, 1,000]`, ≥ 0,70 ✔);
    - `effects_agreement` (`core+support`) = **84,58 %** (181/214, IC `[0,794, 0,888]`, < 90 % ✘);
      **pero en `core` aisladas = 93,00 %** (93/100 ✔); en `support` cae a 77,19 % (26 de 33 desacuerdos:
      `self_check` `READ`, `harness`, `authoring`+ejecución en el mismo evento);
    - **2 tareas mixtas** (`organize-messy-files` con 6 pares de inferencia + 10 deterministas; `financial-modeling-qa`
      con 1 + 18; ≥ 2 ✔);
    - **13 pares con alternativa más barata** (≥ 3 ✔).
  - **Hallazgos empíricos:** 0 unidades `core` con `GENERATE` o `REQUIRED`; 7–11 `DECIDE` son `NOT_REQUIRED`; 6–9
    unidades ejecutadas por LLM no necesitaban inferencia; 26–33 % de unidades `core` con efectos no observables.
    `organize-messy-files` es el candidato claro para C2.02 (cascada `X2 → X3/X4` sobre 103 documentos).
  - **Detenido aquí** (sin reanotar ni ajustar la guía sobre estas trazas, sin API ni optimizador): espera decisión
    del usuario entre Opción A (guía v1.1 + nueva selección con otra semilla) u Opción B (dispensa explícita de la
    puerta en `support` y prerregistro de C2.02).
- **2026-12-08 — C2.01-R1 ejecutado: validación correctiva de la guía v1.1 → GO**
  (`docs/research/C2.01-R1-preregistration.md`, `docs/research/C2.01-R1-annotation-guide.md`,
  `docs/research/C2.01-R1-execution-units.md`, `experiments/c2_01_r1/`).
  - **C2.01 cerrado con NO-GO** (intacto). El usuario aprueba la Opción A: una única iteración correctiva sobre 15
    trazas nuevas disjuntas, sin API ni código Rust nuevo. Se corrige en `C2.01-execution-units.md` la afirmación de
    que el acuerdo del mismo modelo sea una «cota superior» del humano y se distingue necesidad estimada de demostrada.
  - **Guía v1.1:** separa efectos en **datos de la tarea** (`READ_TASK`, `WRITE_OUTPUT`, `MODIFY_INPUT`),
    **auxiliares** (`READ_OUTPUT`, `MODIFY_AUX`, `ENV`, `NETWORK`), **estado interno del harness** (`HARNESS_STATE`) e
    incertidumbre (`UNKNOWN`), con 6 reglas explícitas de desambiguación.
  - **Selección:** 15 trazas estrictamente disjuntas de C2.01 (semilla `20261209`, 7 con recompensa 1,0 y 8 con 0,0).
    Prerregistro publicado (`700bd7b`) antes de anotar.
  - **Resultados A ↔ B (30/30 anotaciones válidas, 0 errores de formato, 0 USD) → GO (5/5 puertas):**
    - `f1_core = 0,8079` (IC 95 % `[0,647, 0,919]`, ≥ 0,80 ✔; incluye 8 trazas fallidas/incompletas);
    - `kappa_nature = 1,0000` (≥ 0,70 ✔); `kappa_inference_need = 1,0000`;
    - `effects_agreement` (`core+support`) = **96,28 %** (181/188, IC `[0,945, 0,982]`, ≥ 90 % ✔; sube desde 84,58 %:
      `core` 95,08 %, `support` 96,85 %);
    - **2 tareas mixtas** (`organize-messy-files`, `financial-modeling-qa`; ≥ 2 ✔);
    - **6 pares con alternativa más barata** (≥ 3 ✔).
  - **Comprobación secundaria entre modelos (`pass_C_crossmodel`, `flash`, 3 trazas de `organize-messy-files`, 0 USD):**
    `A ↔ C`: F1 `core` 1,000, efectos 95,35 %; `B ↔ C`: F1 `core` 0,929, efectos 95,24 %.
  - **Detenido aquí** para revisión y aprobación de **C2.02** (*Capability Registry* + selector genérico de estrategias
    independiente del dominio, con cascada como estrategia candidata y B2 como comparador fuerte en igualdad de
    ejecutores/verificadores).
- **2026-12-08 — C2.02.01–C2.02.04: Capability Registry, Strategy Optimizer genérico y validación algorítmica**
  (`src/registry/`, `src/optimizer/`, `docs/research/C2.02-preregistration.md`,
  `docs/research/C2.02-optimizer-validation.md`, `docs/research/C2.02.05-profiling-protocol.md`).
  - **C2.01-R1 aprobado**; GO para C2.02 (0 USD de API en .01–.04; C1 y C2.01/R1 intactos).
  - **C2.02.01 (prerregistro, `361c219`):** modelo formal independiente del dominio separando explícitamente
    corrección algorítmica de validez empírica, con cotas conservadoras de Wilson, cota de la unión sin hipótesis de
    independencia entre errores, efectos como restricciones duras y abstención explícita.
  - **C2.02.02 (`skillc::registry`):** `UnitId`/`ExecutorId` (`#[serde(transparent)]`), `Effect` (3 ámbitos v1.1),
    `EffectEnforcement` (`Unverified < ObservedOnly < Enforced`), `ExecutorClass` (`X0`–`X5`), `ProfileOrigin`
    (`Synthetic`/`Measured`), `SampleEstimate` (Wilson), `CostModel`, `CapabilityRegistry` con ordenación topológica
    determinista (Kahn con `BTreeSet`) y detección de ciclos.
  - **C2.02.03 (`skillc::optimizer`):** `CascadeSpec`, `InteractionPenalty` (costes aguas arriba→abajo), buscador
    exacto *Branch-and-Bound* (`optimize`), enumerador exhaustivo de referencia (`optimize_exhaustive`) y salida
    explicable (`Selected` / `Abstain`, `RejectedCandidate`, `uncertainty_notes`). `X5Agent` no es admitido por defecto.
  - **C2.02.04 (validación algorítmica):** 11/11 criterios superados (`cargo fmt --check`, `cargo clippy --all-targets
    --locked -- -D warnings` pedantic limpio, **81/81 tests en verde**), incluyendo 50/50 coincidencias exactas entre
    *Branch-and-Bound* y enumeración exhaustiva en problemas sintéticos multi-unidad con cascadas e interacciones.
  - **Borrador de C2.02.05:** protocolo de perfilado empírico real (`organize-messy-files` + control determinista
    `energy-market-pricing`, con B2 como comparador fuerte en igualdad de ejecutores y verificadores). **Detenido aquí**
    antes de consumir API.
- **2026-12-08 — C2.02.05.01–02: correcciones del optimizador, corpus congelado y perfiles locales (0 USD)**
  (`src/registry/`, `src/optimizer/`, `experiments/c2_02/`, `docs/research/C2.02.05-preregistration.md`).
  - **C2.02.01–04 aprobados**; GO para preparar C2.02.05 sin gastar API.
  - **Correcciones matemáticas en Rust (85/85 tests, `clippy` pedantic limpio):**
    - `CascadeSpec` exige `fallback_quality_on_escalated` y `fallback_coverage_on_escalated` ($P(\text{correcto} \mid \text{escalado})$);
    - `cascade_worst_case_cost` toma $\max(\text{cost}(\alpha_{\text{low}}), \text{cost}(\alpha_{\text{high}}))$;
    - `guard_effects` y `guard_enforcement` incluidos en la cascada;
    - `ReliabilityEvidence` separa garantías `Deterministic` de muestras `Empirical`;
    - `required_validity_domain` valida dominio de perfiles; `cumulative_latency_p95_estimate_ms` renombrado;
    - evaluador de referencia independiente en tests (`ref_wilson`).
  - **Corpus `organize-messy-files` congelado (`experiments/c2_02/evaluation/split.json`):** 103 documentos (100 PDFs
    arXiv + 3 Office), 0 duplicados exactos, 0 mismos arXiv ID, 0 pares cercanos (Jaccard ≥ 0,70). Partición
    estratificada: `dev` = 52, `holdout` = 51 (`holdout` sin tocar). `U_extract`: 103/103 no vacíos (p50 = 286 ms).
  - **Perfiles locales en `dev` (0 USD, `experiments/c2_02/results/local_profiles.{json,md}`):** `X1_rules` 51/52
    (98,1 %), `X2a_tfidf_zeroshot` 51/52 (98,1 %; con guarda $\tau=0{,}02$ escala 2/52 y acierta 50/50 directos),
    `X2a_tfidf_logreg_cv` (out-of-fold 5-fold) 52/52 (100,0 %, Wilson $z=1{,}96$ = 93,1 %, p50 = 5,3 ms),
    `X2b_lsa_embed_cv` 52/52 (100,0 %). Hallazgo: las 5 materias de `organize-messy-files` son ya casi totalmente
    separables localmente (efecto techo en `X2`).
  - **Detenido antes de C2.02.05.03:** protocolo definitivo con estimación presupuestaria (~1,00 USD estimado; tope
    propuesto 2,60 USD con piloto previo de 0,10 USD). Sin llamadas de pago a la API.
- **2026-12-09 — C2.02.05.03–04: perfilado neuronal real, B2 y matriz del optimizador en Rust**
  (`src/bin/skillc-optimize.rs`, `experiments/c2_02/{profile_neural.py,run_b2.py,run_optimizer_matrix.py}`,
  `docs/research/C2.02.05-profiling-results.md`).
  - **Enmienda 1 publicada (`19b9164`) antes del piloto:** saldo verificado (~6,39 USD restantes, 4,89 USD sobre la
    reserva de 1,50 USD), modelos confirmados (`X3 = claude-haiku-4-5-20251001`, `X4/B2 = claude-sonnet-5-5`),
    `U_extract` reclasificado a `Empirical`, distinción $Q_{\text{doc}}$ vs. $Q_{\text{skill}}$, e igualdad
    informativa para B2 (etiquetas de `dev`, `scikit-learn`, APIs).
  - **Gasto total real:** **0,5465 USD** de 2,60 USD (piloto 0,0172 USD; `X3` 0,0705 USD; `X4` 0,1898 USD; B2 0,2690
    USD incluyendo 4 intentos truncados antes de subir `max_tokens` a 8 192). Reserva de 1,50 USD intacta.
  - **Perfiles reales en `dev` (52 docs, `holdout` sin tocar):** `X3` Haiku 4.5 **52/52 (100 %)** a 0,00145 USD/doc;
    `X4` Sonnet 5.5 **51/52 (98,1 %)** a 0,00389 USD/doc; B2 congelado (`gen_1`/`gen_2` 52/52 OOF, `gen_3` 50/52).
    Cascadas `X2a_zs → X3`: 52/52 E2E en `dev`, con cota de Wilson condicionada en escalados de 34,2 % (2/2) y 67,6 % (8/8).
  - **Optimizador real en Rust (`skillc-optimize`, 85/85 tests y `clippy` pedantic limpios):** sobre la matriz de
    restricciones cambia automáticamente entre `X1_rules`, `X3_haiku_4_5` ($N=10$, $Q_{\min}=0{,}88$, etiquetado $2),
    `X2a_tfidf_logreg_cv` ($N=10000$ o `NETWORK` prohibido), `B2_generated_code` (control `energy-market-pricing`) y
    `ABSTAIN` ($Q_{\min} \ge 0{,}90$ con $n=52$).
  - **Detenido antes de C2.02.06 (evaluación en `holdout`).**
- **2026-12-09 — C2.02.06: evaluación reservada de `organize-messy-files` y cierre de C2.02**
  (`experiments/c2_02/{run_optimizer_matrix_v2.py,eval_holdout.py,run_b1_holdout.py}`,
  `docs/research/C2.02.06-preregistration.md`, `docs/research/C2.02.06-holdout-evaluation.md`).
  - **Enmienda pre-holdout publicada (`cfc9283`):** 5 correcciones de perfiles en `optimizer_matrix_v2` (`U_extract`
    solo sobre 52 `dev`, percentiles reales de `B2_gen_1`, cobertura real de cascadas, separación coste API vs
    económico, y control `energy-market-pricing` corregido a `n = 10` tanto para B2 como para C1).
  - **Evaluación única sobre los 51 documentos de `holdout` (0,3526 USD de 1,50 USD; acumulado C2.02: 0,8991 USD;
    reserva de 1,50 USD intacta):**
    - estrategias elegidas por `skillc-optimize` (`X2a_tfidf_logreg`, `X1_rules`, `X3_haiku_4_5`): **51/51 (100 %)**,
      directorio perfecto y 0 violaciones de efectos reales (`effects_contract_ok: true`);
    - `B2` (3 generaciones congeladas): `gen_1` 50/51, `gen_2` 51/51, `gen_3` 51/51 (media 99,3 %, 2/3 directorios);
    - `X4_sonnet_5_5`: 50/51 (0,197 USD); `B1` (Claude Code Sonnet 5.5 en Docker): 51/51, efectos limpios, 33,9 s,
      143 108 tokens, 0,0827 USD;
    - todos los errores emparejados ocurren en el mismo único documento (`1909.05563v1.pdf`).
  - **Veredicto de cierre de C2.02:** viabilidad/calibración demostrada; utilidad frente a B1 demostrada en coste
    (−100 % API, amortizado en 4 directorios) y parcial en latencia E2E (−35,4 % por cuello de botella de `pypdf`);
    diferenciación frente a B2 parcial (adaptación automática a restricciones/horizonte/abstención, con efecto techo
    en calidad nominal). **Detenido antes de C3.**
- **2026-12-09 — Aprobación definitiva de C2.02 y documento de arquitectura C3.00 (0 USD)**
  (`docs/research/C2.02.06-holdout-evaluation.md`, `docs/research/C3.00-context-reuse-architecture.md`).
  - **C2.02 aprobado y cerrado definitivamente** con lectura matizada: viabilidad algorítmica demostrada dentro del
    modelo evaluado; validación empírica inicial favorable (sin calibración universal); utilidad frente a B1 demostrada
    en coste API y parcial en latencia E2E; diferenciación frente a B2 parcial; rentabilidad económica total pendiente.
    Oportunidad `pypdf` → `pdftotext` registrada sin ejecutar; `organize-messy-files` y `energy-market-pricing`
    congeladas.
  - **C3.00 redactado (0 USD de API, sin código nuevo ni infraestructura):** recuperación de Context Compiler (SCOPE)
    y Reuse/Evolution Engine (SkillCache + H09) desde INV-00; modelo formal de dependencias de información por unidad
    con 5 clases (`Mandatory`, `Optional`, `Derivable`, `Redundant`, `Unknown`); contrato de validez exacta
    (`ValidityContract`, 7 dimensiones) con invalidación conservadora por índice inverso (caché semántica fuera de
    alcance); modelo económico extendido (recuperación, verificación, escritura, almacenamiento y mantenimiento +
    incertidumbre de Wilson en $h$); propuesta de interfaz genérica compatible con `CapabilityRegistry` y
    `StrategyOptimizer`; matriz objetiva de selección de nueva habilidad (`invoice-fraud-detection` candidata #1 con
    puerta de no degeneración en C3.01.1 y `enterprise-information-search` respaldo #2); comparadores fuertes
    (`B1`, `B2-plain`, `B2-equal`, ablaciones) e hipótesis `C3-H1`–`C3-H5` admitiendo resultados negativos.
  - **Detenido para revisión y aprobación del usuario antes de abrir C3.01.**
- **2026-12-09 — C3.01: selección de `enterprise-information-search` e implementación genérica en Rust (0 USD)**
  (`experiments/c3/fetch_task.py`, `data/manifests/c3_{invoice-fraud-detection,enterprise-information-search}.json`,
  `src/reuse/`, `src/registry/`, `src/optimizer/`, `docs/research/C3.01-task-and-reuse-engine.md`).
  - **C3.00 aprobado con 6 correcciones** (incorporadas en §12 de `C3.00` antes de implementar).
  - **C3.01.1 (selección de tarea, 0 USD):** `invoice-fraud-detection` (25 ficheros) inspeccionada y **descartada**
    por ser 100 % determinista (`regex` + `rapidfuzz` umbral 80 + comparaciones exactas). **`enterprise-information-search`**
    (40 ficheros, ~26 MB en 30 JSON de producto + metadatos, verificador `pytest` de IDs/URLs y cota de tokens `< 70 000`)
    cumple `C3-S1`–`C3-S6` con necesidad semántica real y queda seleccionada como tarea principal de C3.
  - **C3.01.2 (implementación genérica en Rust, 0 USD):** nuevo módulo `skillc::reuse` (`DependencyCompleteness` con
    `Unknown` por defecto para compatibilidad segura con C1/C2; `DependencyTarget` con `NegativeLookup` y `ExistenceSet`;
    `ValidityContract` + clave canónica SHA-256 de 7 dimensiones; `ExactCacheStore` con índice inverso y guarda TOCTOU
    `reverify_before_commit`; `ContextPlan` con `RedundancyEvidence`; `ReuseSpec` con calidad condicionada
    $Q = h\,Q_{\text{hit}} + (1 - h)\,Q_{\text{miss}}$ y `ReuseCostModel` completo). `cargo fmt --check`,
    `cargo clippy --all-targets --locked -- -D warnings` (pedantic) y **92/92 tests en verde** (incluyendo 7 suites
    nuevas de mutaciones y referencia económica independiente).
  - **Detenido antes de C3.02 y sin consumo de API.**
- **2026-12-09 — Endurecimiento de `skillc::reuse` y prerregistro C3.02 (0 USD)**
  (`src/reuse/{types,contract,store,tests}.rs`, `src/optimizer/solver.rs`, `experiments/c3/inspect_*.py`,
  `docs/research/C3.02-preregistration.md`).
  - **C3.01 aprobado como prototipo arquitectónico; GO para preparar C3.02 sin API.**
  - **7 correcciones en Rust:** `ExactCacheStore::insert_verified` (clave calculada internamente, instantánea completa,
    resultado verificado y permisos), invalidación transitiva en DAG (`register_unit_dag` + BFS), rechazo `ClockSkew`
    cuando `now < created_at`, `stale_risk` empírico respetado incluso con `Enforced`, `NetworkReusePolicy` para
    decisiones neuronales puras sobre instantáneas, `ContextPlan::validate_against_unit` (protege `Mandatory`/`Unknown`
    y vincula `Derivable`), y pruebas adversariales.
  - **Inspección de `enterprise-information-search` (0 USD):** 30 productos (25,18 MB, media 880 KB/prod), nombres
    en clave internos (`0/30` grep directo en documentos), verificador original de solo 3 preguntas; prerregistrado
    banco `dev`/`holdout` (15/15 productos) separando consultas independientes de secuencias de mutaciones, comparadores
    (`B1`, `B2-plain`, `B2-equal`, ablaciones) y estimación presupuestaria (**1,64 USD** est. / **2,90 USD** tope).
  - **Hoja de ruta reordenada (C3→C8):** priorizar integración en runtime funcional (C4) y descubrimiento automático
    de unidades/dependencias/contratos (C5) tras cerrar C3. **Detenido antes de consumir API.**
- **2026-12-09 — Piloto C3.03 en `dev` y `ContractVerificationReceipt` (0,0445 USD de 0,10 USD)**
  (`src/reuse/store.rs`, `experiments/c3/{prepare_pilot.py,run_pilot.py}`, `experiments/c3/evaluation/{split.json,dev_pilot_references.json}`,
  `docs/research/C3.03-pilot-results.md`).
  - **C3.02 aprobado conceptualmente** con piloto inicial ≤ 0,10 USD.
  - **`ContractVerificationReceipt`:** sustituye al booleano abierto en `ExactCacheStore::insert_verified`, exigiendo
    testigo criptográfico emitido por un verificador real sobre el `payload` (**93/93 tests en verde**).
  - **Piloto real (`claude-haiku-4-5-20251001`, 3 consultas de `dev`):** `compiled_ctx` frente a `standard_tfidf`
    reduce tokens de entrada un **90,4 %** (`38 655 → 3 700`), coste un **88,5 %** (`$0,03996 → $0,00458`), latencia
    media un **41,7 %** (`1 641,6 ms → 956,7 ms`) y mejora la exactitud de **0/3** (`standard_tfidf` falló por
    distractores léxicos) a **3/3** (`F1 = 1,000`). Gasto real: **0,044545 USD**.
  - **Estimación revisada restante (C3.03–C3.04):** **1,35 USD** est. / **2,50 USD** tope (`holdout` intacto).
    **Detenido a la espera de autorización.**
- **2026-12-09 — C3.03 completo en `dev`: `RuntimeVerifierRegistry`, 15 consultas variadas, B2 y matriz `skillc-optimize` (0,9616 USD adicionales; total C3.03 = 1,0061 USD)**
  (`src/reuse/store.rs`, `experiments/c3/{build_dev_benchmark.py,profile_dev.py,run_b2_dev.py,regen_b2_equal.py,run_optimizer_matrix.py}`,
  `docs/research/C3.03-dev-profiling-results.md`).
  - **`RuntimeVerifierRegistry`:** vincula `ContractVerificationReceipt` a verificadores autorizados por el runtime (**93/93 tests**).
  - **Perfilado en `dev` (15 consultas variadas):** `B2-plain` (325 LOC) 4/15 (`0,644` F1); `B2-equal` (219 LOC, 2 intentos) 2/15 (`0,417` F1);
    `X3_haiku__standard_tfidf` 6/15 (120 980 tok); `X3_haiku__structured_tfidf` 5/15 (33 689 tok); `X3_haiku__compiled_ctx`
    **8/15** (`0,820` F1, 16 659 tok, **−86,2 %**); `X4_sonnet__compiled_ctx` **9/15** (`0,833` F1).
  - **`skillc-optimize` con perfiles reales:** `Abstain` sin C3 (`qmin=0,20`), `single:x3_haiku_compiled` sin caché (`$1,77`),
    `cached:x0_haiku_cmp` con $h=70/100$ (`$0,88`, −50,2 %), `cached:x0_sonnet_cmp` con $Q_{\min}=0,35$ (`$3,99`), desactivación
    de `X0` con $h=5/100$ y `Abstain` con $Q_{\min}=0,85$. **Detenido antes de C3.04 (`holdout`).**
- **2026-12-09 — C3.04: evaluación reservada (`holdout`) y cierre definitivo de C3 (1,0449 USD de 1,20 USD; reserva de 1,50 USD intacta)**
  (`docs/research/C3.04-preregistration.md`, `docs/research/C3.04-holdout-evaluation.md`, `experiments/c3/{run_optimizer_matrix_v2.py,build_holdout_benchmark.py,eval_holdout.py,run_b1_holdout.py}`, `examples/c3_reuse_sequence.rs`).
  - **Enmienda y matriz v2 pre-holdout (`daeb311`):** reducción justificada a 15 consultas reservadas (3 oficiales + 12 nuevas),
    percentiles reales p50/p95, cobertura empírica, compatibilidad de `plan_structured_tfidf` y separación estricta entre
    perfiles medidos y simulaciones.
  - **Resultados `holdout` ($n=15$):** `B2-plain` 4/15 (`0,647` F1), `B2-equal` 4/15 (`0,447` F1), `X3_std` 5/15 (130 528 tok),
    `X3_struct` 6/15 (32 036 tok), `X3_compiled` **8/15** (`0,843` F1, 16 265 tok, **−87,5 %**), `X4_compiled` **9/15** (`0,796` F1).
    En $n=6$ emparejadas vs `B1` (`2/6`, `$0,5848`, `159 154` tok): `X3_compiled` logra `3/6` por `$0,0103` (**−98,2 %** coste).
  - **Secuencia real de 40 peticiones (`ExactCacheStore` + `StrategyOptimizer`):** 20 `valid_hits`, **0/20 falsos *hits***,
    20 `necessary_misses`, **0 `unnecessary_misses`**, **0 fugas de permisos** y `ABSTAIN` conservador por Wilson de `stale_risk`.
  - **C3 cerrado definitivamente.** Siguiente etapa prioritaria: **C4** (integración en runtime funcional).
- **2026-12-09 — Aprobación de C3 (nota de revisión) y arquitectura C4.00 (0 USD)**
  (`docs/research/C3.04-holdout-evaluation.md`, `docs/research/C4.00-runtime-integration-architecture.md`).
  - **C3 aprobado y cerrado definitivamente:** añadida §5 (nota de revisión) en `C3.04-holdout-evaluation.md` aclarando
    que `c3_reuse_sequence.rs` usa payloads sintéticos, que la abstención se debió a la cobertura mínima local del 90 %
    (Wilson 20/20 ≈ 83,9 % < 90 %) y que `B2-equal` sin LLM no demuestra superioridad frente a un híbrido equivalente.
  - **C4.00 redactado (0 USD, sin código nuevo):** inventario real de los 9 módulos y 4 binarios existentes; resolución
    de incompatibilidades entre `program::Contract` y `registry::ExecutionContract` mediante adaptador; diseño de
    `skillc.manifest.json`, `UnitExecutorAdapter` (`X0`–`X5`), flujo de ejecución/verificación/persistencia, CLI
    unificado `skillc` (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`, `invalidate`), plan C4.01–C4.06 y
    criterios del MVP técnico con artefactos congelados C1/C2/C3 + habilidad nueva de portabilidad.
  - **Detenido a la espera de aprobación antes de implementar C4.01.**
- **2026-12-09 — C4.01: `SkillManifest`, `RuntimePolicy`, `ContractBridge` y `StateStore` (0 USD)**
  (`src/lib.rs`, `src/manifest.rs`, `src/state.rs`, `src/reuse/store.rs`, `docs/research/C4.01-manifest-and-persistence.md`).
  - **C4.00 aprobado con 7 correcciones**; GO para C4.01 (`0 USD` API).
  - **`src/manifest.rs`:** `SkillManifest` (`skillc-v1`, `ManifestOrigin::Manual`), verificación SHA-256 de `SKILL.md` y artefactos con rechazo de rutas absolutas/`..`, `RuntimePolicy` + `IsolationCapability` separando lo solicitado de lo concedido, `ContractBridge::skill_program_to_executor`, `SkillRequest`, `PlanBinding::verify_current`, `ExecutionMode` y `ExecutionStatus`.
  - **`src/state.rs` y `src/reuse/store.rs`:** `StateStore` versionado (`STATE_SCHEMA_VERSION = 1`), `StateLock` (`create_new`), escritura atómica (`tmp` + `sync_all` + `rename`) y `rev_deps_serde` en `ExactCacheStore` para serialización JSON con `RevDepNode`.
  - **Verificación:** `cargo fmt`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **100/100 tests en verde** (7 tests nuevos de C4.01). Detenido antes de C4.02 para revisión.
- **2026-12-09 — C4.01-R1: endurecimiento A–F previo a C4.02 (0 USD)**
  (`src/manifest.rs`, `src/reuse.rs`, `src/reuse/store.rs`, `src/state.rs`, `docs/research/C4.01-manifest-and-persistence.md`).
  - **A–D (`src/manifest.rs`):** `resolve_safe_path` contra symlinks fuera de `skill_dir`, verificación obligatoria de artefactos ejecutables de adaptadores, compatibilidad `ExecutorClass`↔`ExecutorAdapterSpec`, `RuntimePolicy::authorize_and_filter` (filtrando candidatos sin rechazar toda la habilidad), `ContractBridge` con `MeasuredProgramProfile` y `EnforcedProperties` (cero métricas inventadas), `SkillRequest::canonical_sha256` con hash de contenido de ficheros y `PlanBinding::build` completo.
  - **E–F (`src/state.rs`, `src/reuse/store.rs`):** `PersistedState::revision` + `RevisionConflict`, `StateStore::update` atómico, recuperación de `.lock` obsoleto + limpieza de `.tmp.*` bajo bloqueo, y `ExactCacheStore::sanitize_after_restore` (reconstrucción de `rev_deps`, revocación desde `RuntimePolicy` y comprobación `payload_sha256`).
  - **Verificación:** `cargo fmt`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **103/103 tests en verde**. Avance autorizado a C4.02.
- **2026-12-09 — C4.02: orquestador `SkillEngine` y adaptadores `UnitExecutorAdapter` (0 USD)**
  (`src/lib.rs`, `src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `docs/research/C4.02-engine-and-adapters.md`).
  - **`SkillEngine`:** `register_skill`, `plan` (con `RuntimePolicy::authorize_and_filter` + `optimizer::optimize` + `PlanBinding::build`) y `execute` (saneamiento de caché `load_and_sanitize`, comprobación de plan obsoleto, ejecución topológica de `Single`, `Cascade` y `Cached` `X0` con guarda TOCTOU, verificación con `RuntimeVerifierRegistry` y persistencia atómica de `ExecutionRecord` y caché).
  - **Adaptadores `X1`–`X5`:** `SkillProgramAdapter` (re-verificación SHA-256 + `C1IsolatedRunner`), `SubprocessAdapter` (bloqueo de ejecución en host sin aislamiento), `LlmAdapter` (`Real`/`Replayed`/`Simulated`/`Unconfigured` con abstención explícita) y `AgentX5Adapter`.
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **107/107 tests en verde**. Detenido para revisión antes de C4.03.
- **2026-12-09 — C4.03: aislamiento P0, proyección `ContextPlan`, disponibilidad, contabilidad por intento e integración real C1+C2+C3 (0 USD)**
  (`src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `src/manifest.rs`, `src/reuse/store.rs`, `src/state.rs`, `docs/research/C4.03-integrated-execution.md`).
  - **P0:** `SubprocessAdapter` devuelve `Unavailable` si `ContainerIsolated` carece de `IsolatedSubprocessRunner` (nunca ejecuta `Command::new` en el host) e incorpora timeout efectivo con `kill`.
  - **P1:** `is_available` en `UnitExecutorAdapter` y `SkillEngine::plan`; `materialize_context` aplicando `ContextPlan` y filtrando `unit.depends_on`; `SkillRequest::semantic_sha256` sin `request_id` y `relevant_dep_ids` excluyendo `Redundant`; `CacheEntry::source_mode` preservando procedencia + re-verificación contractual vigente; `ExternalStateProvider` para TOCTOU real; `ExecutionAttempt` y bloqueo de escalado tras primario mutante; `StateStore::new()` sin robo por antigüedad y `acquire_execution_lock` por habilidad.
  - **Integración real:** `DockerC1RuntimeRunner` + `LocalC1ProgramRunner` y prueba multi-unidad C1 (`SkillProgram` real) + C2 (clasificador Python local real) + C3 (`ContextPlan` + caché `X0` selectiva).
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **110/110 tests en verde**. Detenido para revisión antes de C4.04.
- **2026-12-09 — C4.04: verificación, ejecución aislada real de C1 (`skillc-run`) y telemetría económica/efectos (0 USD)**
  (`src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `src/state.rs`, `docs/research/C4.04-verification-and-telemetry.md`).
  - **`DockerC1RuntimeRunner`:** conectado a `--artifact`, `--out`, `--input`, `--request`/`--param`, `--timeout`, `--expect-manifest` y lectura de `run.json` (`RunRecord`). Ejecución real verificada del paquete congelado `data/raw/e1_c1/artifact/C1` en Docker (D01, 14,06 s, `Completed`, `Enforced`).
  - **Caché, timeout, disponibilidad y replays:** aborto de guardado si `obs_commit != obs_check`; drenaje concurrente `stdin`/`stdout`/`stderr` en `run_child_with_timeout`; bloqueo de `Single` en ejecutores solo-caché; `strict_replay_key` por defecto.
  - **Telemetría y auditoría:** `CostAccounting`, `PhaseTimingsMs` y `EffectsAuditSummary` (`prevented`, `observed`, `unchecked`, `violations`).
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos), **114/114 tests en verde** + 1 prueba Docker real. Avance autorizado a C4.05.
- **2026-12-09 — C4.05: CLI unificada `skillc` y manifiestos de ejemplo C1/C2/C3/C4 (0 USD)**
  (`src/cli.rs`, `src/main.rs`, `src/lib.rs`, `examples/skills/{c1-energy-market,c2-doc-classifier,c3-enterprise-search,c4-integrated-demo}/`, `tests/cli_c4_05.rs`, `docs/research/C4.05-unified-cli-and-examples.md`).
  - **CLI unificada:** implementados los 7 subcomandos (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`, `invalidate`) delegando exclusivamente en `SkillEngine` y conservando `skillc-compile`, `skillc-run` y `skillc-optimize`.
  - **Manifiestos de ejemplo:** 4 habilidades versionadas con SHA-256 verificados para C1, C2, C3 y la habilidad integrada multi-unidad C4.
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **116/116 tests en verde** (114 en `lib` + 2 suites E2E en `tests/cli_c4_05.rs`). Detenido antes de C4.06 para revisión.
- **2026-12-09 — C4.06: validación definitiva y cierre del primer MVP técnico de `skillc` (0 USD)**
  (`src/manifest.rs`, `src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `src/cli.rs`, `src/main.rs`, `tests/cli_c4_05.rs`, `README.md`, `docs/research/C4.06-mvp-validation.md`).
  - **Endurecimiento previo (5 correcciones):** vinculación criptográfica de `DockerC1RuntimeRunner` al `program.json` registrado y obligatoriedad de `expect_manifest_sha256` (`--expect-manifest`); auditoría recursiva (`snapshot_directory_recursive`) y nivel global `Enforced` conservador (mínimo de las unidades ejecutadas) promoviendo violaciones a `EffectsViolation`; bloqueo de ejecución en `invalidate_cache` impidiendo carreras con ejecuciones activas; códigos de salida coherentes `0–7` en CLI e identificadores únicos `run-{skill}-{ts}-{pid}-{seq}`; replays estrictos vinculados al `materialized_context_sha256`.
  - **Demostraciones E2E obligatorias D1–D5 desde procesos independientes de `skillc.exe`:** D1 (C1 real en Docker `12,22 s`, `enforced`, error matemático `< 5e-5 $/h` frente a referencia D01), D2 (clasificador local C2 `220,4 ms`), D3 (`ContextPlan` real sobre `ActionGenie` de C3 con 92,2 % menos caracteres, hit ante ruido ortogonal e invalidación selectiva), D4 (`c4-integrated-demo` multi-unidad miss -> hit persistente -> ruido ortogonal -> invalidación -> recálculo) y D5 (nueva habilidad `inventory-reorder-check` sin modificar Rust del núcleo). **14/14 criterios en `PASS`**, **118/118 pruebas en verde**.
  - **C4 cerrado.** Definición congelada del producto: *compilador universal de archivos `SKILL.md` que transforma instrucciones en lenguaje natural en programas híbridos, verificables y progresivamente optimizados, minimizando la dependencia de los LLM sin sacrificar capacidades*. Siguiente etapa (**C5**, todavía sin iniciar): frontend de compilación automática desde `SKILL.md` (`C5.01` análisis semántico → `C5.08` evaluación sobre habilidades desconocidas). Detenido para revisión antes de C5.
- **2026-12-09 — C5.01: análisis semántico inicial de archivos `SKILL.md` (0 USD)**
  (`Cargo.toml`, `Cargo.lock`, `src/lib.rs`, `src/semantic.rs`, `src/semantic/analyzer.rs`, `src/semantic/tests.rs`, `src/cli.rs`, `data/manifests/c5_01_skills.json`, `experiments/c5_01/{dev_references.json,evaluate_dev.py,results/dev_eval_summary.json}`, `docs/research/C5.01-semantic-analysis.md`, `docs/research/C4.06-mvp-validation.md`, `README.md`).
  - **C4 aprobado** con nota de alcance registrada en `C4.06-mvp-validation.md` y ejemplo de `README.md` precisado.
  - **C5.01.01:** inventario congelado de 12 `SKILL.md` reales de SkillsBench (`e92b502adf8b304b40fef0ef0471d32ba63be793`), partición disjunta por habilidad (`6 dev` + `6 holdout` selladas) en `data/manifests/c5_01_skills.json`.
  - **C5.01.02–.03:** representación semántica mínima `skillc-semantic-v1` (`src/semantic.rs`, reutilizando `registry::Effect` con `SourceSpan` y `SemanticProvenance::{Explicit, Inferred, Unknown}`), analizador Nivel 1 (`pulldown-cmark` v0.13.6) + Nivel 2 local conservador (`src/semantic/analyzer.rs`), interfaz Nivel 3 independiente del proveedor (`SemanticNeuralResolver` / `UnconfiguredNeuralResolver`, `0 USD`) y subcomando `skillc analyze <SKILL.md> [--out <semantic.json>]`.
  - **C5.01.04:** evaluación sobre las 6 habilidades reales de `dev` frente a referencias independientes pre-congeladas: `511/511` `SourceSpan` válidos (100 %), `26/26` palabras clave de objetivo (100 %), `36/36` pasos operativos (100 %), `20/20` recursos (100 %), `6/6` separación de ejemplos (100 %), `20/23` restricciones (87,0 %), `10/15` flujo de control (66,7 %, con ruido de 40 extraídos), `70,5 ms`/habilidad. Propuesta primera habilidad vertical E2E: `fuzzy-match`.
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **122/122 pruebas en verde**. Detenido tras C5.01 para revisión antes de C5.02.
- **2026-12-09 — C5.02 (giro vertical): compilador genérico `skillc compile SKILL.md` → `skillc execute` (0 USD)**
  (`src/autocompile.rs`, `src/cli.rs`, `src/manifest.rs`, `src/lib.rs`, `src/semantic/analyzer.rs`, `scripts/skillc_llm_backend.py`, `experiments/c5_vertical/fuzzy_match/{contract.json,test_cases.json}`, `docs/research/C5.02-vertical-compiler.md`).
  - **Correcciones estructurales en `analyzer.rs`:** `text_block_stack` para listas anidadas, texto completo sin truncar en bloques de código, secciones desconocidas como `Documentation` y protección contra symlinks en `collect_siblings_rec`.
  - **Compilador vertical genérico (`src/autocompile.rs` + `skillc compile`):** acepta cualquier `SKILL.md` + `TaskContract` opcional + `CompileTestCase[]`, delega síntesis en `CompilationBackend` (`ExternalCommandBackend` vía `--llm-cmd` o `PromptOnlyBackend`), perfila empíricamente calidad/latencia `p50`/`p95` reales, calcula SHA-256 reales, emite `compiled/skillc.manifest.json` (`ManifestOrigin::CompiledFromSkillMd`) + `compilation-report.json` y registra automáticamente en `SkillEngine`.
  - **Preparación de `fuzzy-match`:** contrato y 10 casos de prueba independientes en `experiments/c5_vertical/fuzzy_match/` + adaptador LLM opt-in `scripts/skillc_llm_backend.py` (`0 USD` gastados).
  - **Verificación:** `cargo fmt --all --check`, `cargo clippy --all-targets --locked -- -D warnings` (0 avisos) y **123/123 pruebas en verde**. Detenido a la espera de autorización (~0,15 USD de la reserva de `1,50 USD`) para lanzar la compilación real con LLM + comparativa B1 sobre `fuzzy-match`.
- **2026-12-09 — C5.03: primera compilación vertical en vivo en Docker + comparativa `B1` / `B2` (`fuzzy-match`, `$0.0557` USD; reserva restante `~$1.44` USD)**
  (`src/autocompile.rs`, `src/engine/adapters.rs`, `src/engine.rs`, `src/cli.rs`, `experiments/c5_vertical/fuzzy_match/{contract.json,test_cases.json,compiled/,benchmark_results.json}`, `experiments/c5_vertical/run_b1_b2_and_c4_exec.py`, `docs/research/C5.03-vertical-fuzzy-match-benchmark.md`).
  - **Aislamiento Docker y bucle acotado:** `DockerSubprocessRunner` (`--network none --read-only --memory 256m --cpus 1`), evaluación `dev`/`holdout` separada (`--docker-image`, `--max-attempts`, `--max-cost-usd`), perfilado del manifiesto exclusivamente sobre `dev` con reparto de latencia por unidad y agrupación de pasos deterministas `X1` consecutivos.
  - **Resultados (`claude-haiku-4-5-20251001`):** `skillc compile` convergió en 2 intentos (`$0.0181`, 1 unidad `X1`, 0 tokens recurrentes) con **5/5 `dev`** y **4/5 `holdout`**, ejecutado E2E vía `skillc execute` en `container_isolated` (`enforcement: enforced`, `violations: []`, `2.276 ms` mediana, `$0.0000` recurrente). `B1` logró 5/5 `dev` y 4/5 `holdout` a `$0.001243/ejec.` (`15` ejec. para amortizar). `B2` logró 5/5 `dev` y 4/5 `holdout` por `$0.0045` (4× más barato en una habilidad puramente determinista).
  - **Siguiente paso:** evaluar una habilidad genuinamente híbrida (`X1 + X3` / `ContextPlan`) donde `B2` puro en código sea insuficiente y `B1` desperdicie tokens.
- **2026-12-09 — C5.04: experimento híbrido en vivo (`enterprise-artifact-search`): `skillc` vs `B2-hybrid` (`$0.173` USD; NO-GO a superioridad estática)**
  (`src/engine/adapters.rs`, `src/engine.rs`, `src/manifest.rs`, `src/autocompile.rs`, `src/cli.rs`, `scripts/skillc_llm_exec.py`, `experiments/c5_vertical/enterprise_search/`, `docs/research/C5.04-hybrid-enterprise-search-benchmark.md`).
  - **Ejecución híbrida real `X1 → X3`:** añadidos `LiveLlmRunner` + `ExternalCommandLlmRunner` (`--llm-exec-cmd`) en `LlmAdapter` con control de `Effect::Network`, soporte de `llm_prompt_template` y truncado de `dev_detail` en `autocompile.rs`.
  - **Resultados sobre `15` consultas `holdout` selladas (`Haiku 4.5`):** `skillc` híbrido (`X1` Docker + `X3` Haiku) obtuvo `EM 2/15`, `F1 0,2583`, `14.358` tok entrada (`−89,0 %` vs `X3_std`), `$0.0255` holdout (`$0.0324` compilación) y **abstención conservadora correcta en C4 (`plan exit 3`)**. `B2-hybrid` fuerte obtuvo `EM 3/15`, `F1 0,2561`, `17.665` tok entrada, `$0.0272` holdout (`$0.0324` generación).
  - **Conclusión honesta:** empate técnico con `B2-hybrid` en compilación estática pura (ambos sobre-filtraron alias de producto hasta `F1 ≈ 0,26`, lejos de `0,843` manual de C3). La ventaja observada fue la guarda `ABSTAIN` + aislamiento por unidad, no la exactitud. Detenido para decisión estratégica antes de añadir nueva infraestructura.
- **2026-12-09 — C5.05 (prerregistro, `0.00 USD`): compilación guiada por evidencia y búsqueda de estrategias alternativas (`V0–V4`)**
  (`docs/research/C5.05-preregistration.md`, `docs/research/C5.04-hybrid-enterprise-search-benchmark.md`).
  - **Reconciliación exacta del gasto C5:** C5.03 = `$0.066537`, C5.04 = `$0.200835` registrados en JSON (+ `~$0.04–$0.05` llamadas `dev` no contabilizadas → `~$0.31 USD` total acumulado; reserva restante `~$1.19 USD`).
  - **Diseño prerregistrado (`0 USD` gastados):** contrato 100 % agnóstico a la arquitectura (sin prescribir `X1`/`X3`), ablación controlada `V0–V4` (evidencia estructural real → 4 estrategias candidatas → selección real con `StrategyOptimizer`/`SkillEngine` sin saltarse abstenciones → `ContextPlan` + `ReuseSpec` `X0`), comparador `B2-hybrid-strong` bajo aislamiento Docker simétrico sin credenciales en el código generado, nuevo conjunto reservado `holdout_v2` (`n=15` sobre 30 pares `(producto, task_type)` nunca usados en C3/C5.04) y presupuesto tope `$0.45 USD` (piloto `$0.05` + experimento `$0.40`). Detenido a la espera de aprobación del diseño y presupuesto.
- **2026-12-09 — C5.05-piloto (`$0.044596 / $0.050000 USD`, `holdout_v2` NO abierto): corrección multi-unidad, proxy pre-flight y validación del diseño**
  (`src/autocompile.rs`, `scripts/c5_05_llm_proxy.py`, `experiments/c5_05/`, `docs/research/C5.05-preregistration.md`, `docs/research/C5.05-pilot-results.md`).
  - **Correcciones pre-piloto:** `src/autocompile.rs` mide latencias y `exec_usd` por unidad, reparte `build_usd` sin duplicar y atribuye la incertidumbre empírica de Wilson únicamente a la unidad terminal (**124/124** tests en verde); Enmienda 1 en `C5.05-preregistration.md` (paridad caché/cascada de `B2-hybrid-strong` en la secuencia de 30 peticiones, distinción `F1 medio` vs `pass_rate (F1>=0.75)`, viabilidad Wilson y presupuesto completo de `V0/V1/V3/V4/B2` en `holdout_v2`).
  - **Piloto real (`$0.044596` total en 13 llamadas registradas en `pilot_ledger.jsonl`):** self-test pre-flight `PASS`, aislamiento Docker simétrico sin `ANTHROPIC_API_KEY` ni red `PASS`, generación automática sin heurísticas de 2 candidatas `skillc` (`cand_b`: F1 `0,4667`, `$0.002011`/consulta; `cand_c`: F1 `0,5758`, `$0.001016`/consulta, −54 % coste) + `B2-hybrid-strong` (F1 `0,6498`, `$0.002224`/consulta), `skillc register` OK, `skillc plan` abstuvo correctamente a `min_q=0.40` (`rc=3`, Wilson `0,0615 < 0,40` solo en `u_extract`) y seleccionó automáticamente `(x1_cand_c -> x3_cand_c)` a `min_q=0.05` (`rc=0`).
  - **Proyección experimento completo:** `$0.3317 USD` (`dev n=9`) / `$0.3002 USD` (`dev n=6`), ambos dentro del tope condicionado de `$0.40 USD`. Detenido a la espera de autorización para los `$0.40 USD` y apertura de `holdout_v2`.
- **2026-12-09 — C5.05 Bloque 1 (`$0.127186 / $0.180000 USD`, `holdout_v2` NO abierto, `$0.22` ahorrados): veredicto **NO-GO** en puerta `>= 7/9`**
  (`src/registry/profile.rs`, `src/registry.rs`, `src/optimizer/solver.rs`, `src/autocompile.rs`, `scripts/c5_05_llm_proxy.py`, `experiments/c5_05/`, `docs/research/C5.05-block1-nogo-results.md`).
  - **Correcciones pre-Bloque 1:** añadida variante honesta `ReliabilityEvidence::PipelineJoint { absorbed_by, note }` (elimina `Deterministic(1.0)` en unidades intermedias sintetizadas); proxy endurecido con cota garantizada `1 byte/token + 256`, lock atómico y registro de errores; `SKILL.md` completo (`9.990 B`); métricas 100 % reconstruidas desde evidencias por consulta; auditoría automática de sobreajuste (`overfit = []` en todos los brazos).
  - **Resultados en `dev n = 9` (Haiku 4.5, aislamiento Docker simétrico, 32/32 llamadas en `dev_ledger.jsonl`):** `skillc` alcanzó máx. `2/9` (`Wilson95 = 0,0632`, `F1 = 0,2617`, búsqueda total `$0.085715`); `B2-hybrid-strong` alcanzó `0/9` (`F1 = 0,0975`, búsqueda total `$0.041471`). `SkillEngine` registró el manifiesto (`rc=0`) y se **abstuvo correctamente (`plan rc=3`, `ABSTAIN`)**.
  - **Parada honesta:** al no superarse la puerta `>= 7/9`, **`holdout_v2` permanece sellado** y los `$0.22 USD` reservados no se consumen. Reserva estimada restante C5: `~$1.018 USD`. Detenido para decisión estratégica.
- **2026-12-09 — C5.06.00 (`$0.00 USD`): diagnóstico causal de C5.05 y diseño de `C5.06 — Experience-Guided Skill Compilation`**
  (`experiments/c5_06/audit_c505_vs_c3.py`, `experiments/c5_06/causal_audit_results.json`, `docs/research/C5.06.00-causal-diagnosis.md`, `docs/research/C5.05-block1-nogo-results.md`).
  - **Cierre definitivo de C5.05:** los únicos `2/9` aciertos correspondieron a respuestas vacías (`dev_q11`, `dev_q13`) y no se completó `V0–V4` por parada temprana.
  - **Auditoría causal sobre las 7 consultas `dev` no vacías (`49` entidades esperadas):** `compiled_ctx` (C3) = **49/49 (100 %)**, `std_ctx` (entrada C5.05) = **44/49 (89,8 %)** (C3 `Haiku` directo ya obtenía `F1 = 0,6533` en las 9 y `0,8218` con `compiled_ctx`), mientras que `cand_b_prep` retuvo **2/49 (4,1 %)**, `cand_c_prep` **0/49 (0 %)** y `b2_prepare` **24/49 (49,0 %)**. Los alias internos (`onforcex`, `ainaix`, `backaix`) sí coexistían en `std_ctx` (3/3); la pérdida se debió a la premisa falsa de distractores de otros productos en el contrato, al descarte de `[EMPLOYEE_DIRECTORY]` y a la síntesis a ciegas sin referencia funcional.
  - **Inventario de trazas (`$0.00`):** 0 trazas paso a paso en `dev` disponibles localmente para `enterprise-information-search`.
  - **Diseño `C5.06` (`B2-A`, `B2-B`, `Skillc-A`, `Skillc-B` con Sonnet como compilador y trazas reales `B1` en `dev`):** presupuesto propuesto `$0.25 USD` (Bloque 0+1, sin abrir `holdout_v2`) + `$0.20 USD` condicionados (Bloque 2). Detenido antes de consumir API.
- **2026-12-09 — C5.06.01 (`$0.066531 / $0.080000 USD`, `holdout_v2` NO abierto): precisiones C5.06.00 bajo Docker + captura inicial de trazas `B1` en `dev`**
  (`experiments/c5_06/audit_c505_vs_c3.py`, `experiments/c5_06/causal_audit_results.json`, `experiments/c5_06/capture_b1_traces.py`, `experiments/c5_06/b1_dev_traces.json`, `experiments/c5_06/b1_traces_ledger.jsonl`, `docs/research/C5.06.00-causal-diagnosis.md`, `docs/research/C5.06.01-b1-reference-traces.md`).
  - **Precisiones previas (`$0.00`):** ruta `DATA/products/<Product>.json` verificada (`49/49 = 100 %`), auditoría de ejecutores re-ejecutada bajo aislamiento Docker (`cand_b = 2/49`, `cand_c = 0/49`, `b2_prepare = 24/49`), registradas pérdidas previas en `std_ctx` (`dev_q06` `6/7`, `dev_q07` `11/14`, `dev_q08` `0/1`) y aclaraciones de suficiencia semántica / alias.
  - **Captura `B1` (`Haiku 4.5` con `SKILL.md` completo, sin etiquetas en prompts, pre-flight `$0.08`):** `dev_q02` (`doc_reviewers`, no vacía) logró **`F1 = 1,0000`, `EM = True` (`2/2`)** en 6 turnos (`$0.050080`); `dev_q06` y `dev_q12` fueron detenidas por `blocked_preflight` para no exceder `$0.08`. Total: `$0.066531` (9 ok + 2 bloqueadas). Reserva restante estimada: `~$0.951 USD`. Detenido solicitando `$0.10 USD` para completar `dev_q06` y `dev_q12` (`C5.06.01-R1`) antes de `C5.06.02`.
- **2026-12-09 — C5.06.02 (preparación y prerregistro, `$0.00 USD`): reconstrucción verificada de `dev_q02` + diseño del microexperimento de transferencia (`<= $0.10 USD`)**
  (`experiments/c5_06/reconstruct_dev_q02_trace.py`, `experiments/c5_06/dev_q02_reconstructed_trace.json`, `experiments/c5_06/capture_b1_traces.py`, `docs/research/C5.06.02-transfer-preregistration.md`).
  - **Paso 1 (`$0.00`):** reconstruidas 8/8 salidas completas de `dev_q02` sobre datos congelados con coincidencia exacta de previews (`400` B) y longitudes, hashes SHA-256, distinción `reconstructed_from_frozen_data` vs `original_recorded_preview`, allowlist técnica `dev` (`TrendForce` bloqueado) y detección honesta de `strict_json_valid: false` en el turno 6 original. Endurecido `capture_b1_traces.py` (append ledger, allowlist, `full_output`, `strict_json_valid`).
  - **Paso 2 (`$0.00`, prerregistro):** microexperimento de transferencia `dev_q02` → `dev_q01` (`ActionGenie`) / `dev_q03` (`FeedbackForce`) comparando `B2-A`, `B2-B` y `Skillc-B` con `Haiku 4.5` (`~$0.071` est., tope duro pre-flight `$0.10 USD`, contabilizando `$0.050080` de la traza, sin abrir `holdout_v2`). Detenido antes de consumir API.
- **2026-12-09 — C5.06.02 (ejecución, `$0.041960 / $0.100000 USD`, `holdout_v2` NO abierto): microexperimento de transferencia — trazas valiosas (`0,00 → 1,00`), empate exacto `Skillc-B` vs `B2-B` (NO-GO diferenciación)**
  (`experiments/c5_06/run_transfer_microexp.py`, `experiments/c5_06/transfer_microexp_ledger.jsonl`, `experiments/c5_06/transfer_microexp_results.json`, `docs/research/C5.06.02-transfer-preregistration.md`, `docs/research/C5.06.02-transfer-results.md`).
  - **Resultados (`Haiku 4.5`, Docker simétrico, JSON estricto, sin `substitution_opportunities` manuales):** `B2-A` (sin traza) = `0,00 / 0,00 / 0,00`; `B2-B` (+ traza `dev_q02`) = **`1,00` (`dev_q02`) / `1,00` (`dev_q01`, 8/8) / `0,00` (`dev_q03`)**, `$0,00` recurrente (`$0,061631` inicial incl. traza); `Skillc-B_x1` = **empate exacto (`1,00 / 1,00 / 0,00`, `$0,00` recurrente, `$0,069877` búsqueda total incl. traza y candidata híbrida)**; `Skillc-B_hybrid` = `0,67 / 0,22 / 0,00`.
  - **`SkillEngine` (`n = 2` transferencia independiente, `min_q = 0,40`):** `register rc = 0`, `plan rc = 3` (`ABSTAIN` legítima). Reserva estimada restante C5: `~$0.909 USD`. Detenido para decisión estratégica.
- **2026-12-09 — INV-R01 (`$0.00 USD`): replanteamiento científico de `skillc` (arquitectura Rust congelada, reproducción GAC, contraste CEGIS/OGIS y diseño `B1–B4`)**
  (`docs/research/INV-R01-scientific-reset.md`).
  - **R01.01:** reproducido **Guarded Agentic Compaction** (`rrahimi-uci/guarded-agentic-compaction`, Apache-2.0) en Docker Linux (**37/37** tests núcleo/inyección de fallos en verde; POSIX-only por `fcntl`); verificado que **SkillCache** (`arXiv:2611.10022`) y **AgentPRO** (`arXiv:2611.00628`) no tienen repo abierto dedicado indexado.
  - **R01.02–R01.03:** identificada la brecha abierta (inducción bajo presupuesto entre el régimen de `>= 92` trazas pasivas de GAC y la fragilidad de 1 traza de SkillCache/C5.06.02); contrastada la hipótesis de adquisición activa de evidencia ($\text{VOI}/\text{Cost}$ con oráculos heterogéneos) con `CEGIS`, `OGIS`, `Distinguishing Inputs` (Jha 2010), `Query-by-Committee`, `SYNTRA`, `$S^*$` y `ProbeGen`.
  - **R01.04:** diseñado experimento mínimo emparejado (`B1`, `B2` con pruebas/contraejemplos propios, `B3` pasivo, `B4` activo) sobre datos existentes sin abrir `holdout_v2`. Arquitectura actual congelada; detenido antes de implementar prototipo o consumir API.
- **2026-12-09 — INV-R02 (`$0.00 USD`, 0 cambios en Rust, `holdout_v2` intacto): validación offline de `P0–P3` — veredicto **NO-GO condicional** (fallo de separación de ámbitos)**
  (`experiments/inv_r02/active_evidence.py`, `experiments/inv_r02/test_active_evidence.py`, `experiments/inv_r02/run_experiments.py`, `experiments/inv_r02/inv_r02_results.json`, `docs/research/INV-R02-active-evidence-validation.md`).
  - **Prototipo independiente (5/5 tests unitarios PASS):** espacio $\mathcal{H} \cup \{h_{\varnothing}\}$, contratos de oráculo con $c_{\text{eff}} > 0$ (sin división por cero) y fiabilidad $r_o \le 1$, actualización bayesiana y políticas `P0`–`P3` evaluadas en 3 dominios (`A1–A5` controlados, `B1–B2` artefactos reales `enterprise-information-search` 8 acq / 7 eval `dev`, `C1–C2` `fuzzy-match` 5/5) × 30 semillas + ablation.
  - **Hallazgos críticos:** `P3` ahorró `98 %` (simulado) vs `P0`/`P2` y `49 %` vs `P1` en `A1`/`A4`, pero incumplió los criterios por (1) **`10 %` de errores silenciosos** (`−5 pp` vs `P2`), (2) **`100 %` de errores silenciosos en `A2` (`h* ∉ H`)** al permitir que pruebas baratas de ámbito parcial (`schema_probe`) dispararan la compilación sin verificación end-to-end, y (3) empate con `P1` trivial en `B1` y `C1` y pérdida frente a `P1` (`−9 %`) en `A3` (ruido). El ablation confirmó valor real de `h_null` (`0 % → 90 %` abstención) y modelado de ruido (`43 % → 83 %` recuperación). Detenido sin integrar en `skillc` ni gastar API.
- **2026-12-09 — INV-R02-R1 (`$0.00 USD`, 0 cambios en Rust, `holdout_v2` intacto): validación offline definitiva de `B4` (`P0–P4`) — veredicto **NO-GO definitivo** (cierre de `INV-R02`)**
  (`experiments/inv_r02_r1/decision_evidence.py`, `experiments/inv_r02_r1/test_decision_evidence.py`, `experiments/inv_r02_r1/run_r1_experiments.py`, `experiments/inv_r02_r1/inv_r02_r1_results.json`, `docs/research/INV-R02-R1-final-validation.md`).
  - **Correcciones metodológicas (4/4 tests PASS, `experiments/inv_r02/` intacto):** referencias congeladas sin circularidad (`dev_references.json`), error silencioso medido sobre respuestas funcionalmente erróneas en casos independientes, métricas y costes recurrentes asumidos separados, prohibición de acceso a etiquetas en oráculos parciales gratuitos (`uses_ground_truth_label=False`), deduplicación por `evidence_signature` y separación estricta de ámbitos parcial (solo refutación) vs. E2E (`min_e2e_observations_for_compile=1`).
  - **Resultados clave (`30` semillas × `8` escenarios + sensibilidad `L_err × N`, costes API simulados):** `P4` (VOI miope de 1 paso) falla por la barrera no miope `min_e2e=1` (`0,0` sondas parciales en todos los escenarios, `41,7 %` error silencioso total en `A2`, `0 %` cobertura en `A3`/`C1`). `P3` corregida elimina errores silenciosos en `A1`/`A4` (`0,0 %`, `−90,1 %` vs `P1+`, `−97,2 %` vs `P2`) y logra `90 %` abstención en `A2`, pero empata con `P1`/`P1+` bajo ruido (`A3`), colapsa a `0 %` de cobertura con `L_err = 1,00` (donde `P1+` mantiene `60 %` con `0 %` error silencioso) y comparte el mismo techo funcional que el resto en dominios reales (`B1` `28,6 %` error silencioso en compilados; `C1` `40,0 %`).
  - **Cierre:** **NO-GO definitivo** para `B4` como núcleo diferencial; sin nuevas rondas de ajuste offline, arquitectura Rust congelada y `holdout_v2` sellado.
- **2026-12-09 — Demo funcional de producto (`demo/enterprise_revenue_audit/`, `$0.00 USD` API, 0 cambios en Rust): Auditoría Financiera ERP (solo lectura)**
  (`demo/enterprise_revenue_audit/SKILL.md`, `generate_datasets.py`, `agent_runner.py`, `brief_formatter.py`, `run_demo.py`, `README.md`, `results/demo_results.json`, `results/demo_dashboard.html`).
  - **Objetivo:** detener la investigación horizontal y construir una única demostración ejecutable y visual reutilizando el runtime Rust existente (`skillc register/execute/explain/stats`, `Cascade` `X1 → X3`, caché `X0`, verificador `json_ok`), comparando (1) agente convencional, (2) programa reutilizable generado directamente por el agente y (3) `skillc` sobre Q1, Q2 (datos distintos), Q2-repeat (caché `X0`) y Q3 (cambio de esquema ERP v1 → v2).
  - **Validación en `dry-run` (`$0.00 USD` reales; `skillc.exe` y SQLite reales, costes/tokens del agente simulados):** Agente `4/4` (`18.120` tok sim.); Programa directo `3/4` (crash en Q3 `no such table: transactions`); `skillc` **`4/4`** (`0` tok en Q1/Q2/Q2-repeat con caché `X0` hit en Q2-repeat y recuperación automática vía cascada `X1 → Agente` en Q3, `−75,0 %` tokens recurrentes sim. vs Agente). Listo `--mode live --max-cost-usd 0.08` pendiente de autorización de API.
- **2026-12-09 — INV-T01 (Paso 1, `$0.00 USD` API, 0 cambios en Rust): diseño experimental de inteligencia operativa transferible en `SkillLearnBench`**
  (`docs/research/INV-T01-transferable-intelligence-design.md`).
  - **Cierre de `enterprise-revenue-audit`:** conservada como demostración funcional de infraestructura, sin inversión adicional ni presentación de costes simulados como ahorros reales.
  - **Auditoría de `cxcscmu/SkillLearnBench` (`gh-pages/leaderboard.html` + `tasks/` + `tests/`):** confirmados los números publicados (`No Skill 10,17 %` vs `Human-Authored 74,50 %`, mejor automático `Sonnet 4.6 b1 = 38,83 %`), verificadores `pytest` 100 % deterministas y autocontenidos en Docker para `financial-analysis`, `weighted-gdp-calculation` y `stock-data-visualization` (con variaciones reales de entidades, rangos/fórmulas Excel y formato CSV→JSON).
  - **Diseño experimental + mecanismo `T1`:** tarea compuesta nueva (`comp-portfolio-brief`), hipótesis diferencial `T1` (contratos de capacidad tipados + verificación por etapa en `SkillEngine`) frente a 5 brazos Student (`Haiku 4.5`, Teacher `Sonnet 4.6` 100 % desconectado) incluido comparador fuerte de herramientas directas sin restricciones artificiales, y presupuesto en dos puertas (`Puerta 2A` piloto de brecha `\$0,65` + `Puerta 2B` experimento completo `\$3,85`; total máximo `\$4,50 USD`). Detenido sin consumir API.
- **2026-12-09 — INV-T01 Puerta 2A (`$0.514341 / $0.650000 USD`, 0 cambios en Rust): piloto exploratorio `Sonnet 4.6` vs. `Haiku 4.5` — veredicto **NO-GO para Puerta 2B****
  (`experiments/inv_t01/run_gate2a_pilot.py`, `experiments/inv_t01/gate2a_ledger.jsonl`, `experiments/inv_t01/gate2a_results.json`, `docs/research/INV-T01-transferable-intelligence-design.md`, `docs/research/INV-T01-gate2a-pilot-results.md`).
  - **Enmienda 1 aplicada:** paridad total del comparador de herramientas directas (catálogos compactos + JSON Schema), exclusión de instancias del piloto de la evaluación reservada y recálculo de presupuesto.
  - **6 ensayos reales sin habilidades en Docker oficial de `SkillLearnBench`:** `Teacher (Sonnet 4.6) = 0/3` (`$0,379872`) y `Student (Haiku 4.5) = 0/3` (`$0,134469`); total `$0,514341 / $0,65 USD`. Causas verificadas: (1) **bug upstream en `SkillLearnBench`**: `weighted-gdp-calculation-2/tests/` carece de `test_outputs.py`; (2) `5/6` ensayos cortados por el tope de `12` turnos / `\$0,045`–`\$0,175` por ensayo (aunque `stock-data-visualization-2` mostró señal de sub-tests: `14/15` Playwright en Sonnet vs. `7/15` en Haiku); (3) presupuesto realista recalculado de Puerta 2B sube de `\$3,85` a **`~\$6,61 USD` (`\$8,00` tope)**. Detenido sin iniciar adquisición ni Puerta 2B.
- **2026-12-09 — INV-T01-V1 (`$0.00 USD` API, 0 cambios en Rust): diseño mínimo de demostración vertical en `stock-data-visualization`**
  (`docs/research/INV-T01-vertical-stock-viz-design.md`).
  - **Alcance reducido:** cerrada Puerta 2A, descartados el re-piloto de `$0,70` y Puerta 2B de `$8,00`. Única demostración vertical sobre `stock-data-visualization` usando `human_authored/d3-visualization` como base común del Teacher (`Sonnet 4.6`) en `inst-1`, y evaluando `Haiku 4.5` (Teacher 100 % desconectado) sobre 3 instancias reservadas nuevas verificadas (`inst-3` TSV, `inst-4` 58 archivos con 8 distractores, `inst-5` prompt reformulado; `inst-2` excluida).
  - **Comparación mínima (`9` ensayos Student):** `Haiku + human_authored` (ref.) vs. `Brazo A` (herramientas directas fuertes con catálogo compacto + JSON Schema + recuperación) vs. `Brazo B` (`skillc`: ejecutor paramétrico `X1` + verificación automática de contrato visual Playwright derivada de `SKILL.md` sin `/tests/` + escalado localizado `X1 → Haiku`). Pre-flight corregido sin descuentos de caché, `gate2a_ledger.jsonl` intacto, preservación completa de trazas y artefactos, presupuesto estimado `~$0,72 USD` (tope duro `\$1,30 USD`). Detenido sin consumir API.
- **2026-12-09 — INV-T01-V1 ejecución (`$0,173626 / $1,300000 USD`, 0 cambios en Rust): parada temprana en Fase 1A (`STOPPED_TEACHER_FAILED_INST1`)**
  (`experiments/inv_t01/run_vertical_stock_viz.py`, `experiments/inv_t01/vertical_viz_ledger.jsonl`, `experiments/inv_t01/vertical_viz_results.json`, `docs/research/INV-T01-vertical-stock-viz-design.md`, `docs/research/INV-T01-vertical-stock-viz-results.md`).
  - **Enmienda 1 prerregistrada** (criterio GO `3/3`, `0` llamadas Teacher en Fase 2, `0` intervenciones manuales, ventaja en calidad o `≥ 25 %` menos coste vs Brazo A; pre-flight estricto `1 byte/token + 512` sin descuentos de caché).
  - **Resultado Fase 1A (`Sonnet 4.6` + `human_authored` en `inst-1`):** `7/15` sub-tests oficiales PASS (`reward = 0`), coste real **`\$0,173626 USD`**, `14` turnos completados (ya había creado `d3.v6.min.js`, `css/style.css` y `js/visualization.js`); el pre-flight conservador `1 byte/token` bloqueó el turno `15` (`0,173626 + 0,248569 > 0,40`) justo antes de escribir `index.html`.
  - **Parada temprana estricta:** Fase 1B y Fase 2 NO ejecutadas (`\$1,126374 USD` preservados intactos; `gate2a_ledger.jsonl` sin modificar). Detenido sin reintentos ni nuevas fases.
