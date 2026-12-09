# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [Unreleased]

### Added

- INV-T01-V1 ejecución (`experiments/inv_t01/run_vertical_stock_viz.py`, `experiments/inv_t01/vertical_viz_ledger.jsonl`, `experiments/inv_t01/vertical_viz_results.json`, `docs/research/INV-T01-vertical-stock-viz-results.md`, Enmienda 1 en `INV-T01-vertical-stock-viz-design.md`): parada temprana limpia en Fase 1A (`$0,173626 / $1,300000 USD`, `$1,126374 USD` preservados, `0` cambios en Rust, `gate2a_ledger.jsonl` intacto). El Teacher (`Sonnet 4.6` + `human_authored` en `inst-1`) completó `14` turnos (`7/15` sub-tests) y fue bloqueado por el pre-flight conservador `1 byte/token` (`0,1736 + 0,2486 > 0,40`) en el turno `15` antes de escribir `index.html`; conforme al prerregistro, Fase 1B y Fase 2 no se ejecutaron.
- INV-T01-V1 (`docs/research/INV-T01-vertical-stock-viz-design.md`): diseño mínimo ejecutable de una única demostración vertical sobre `stock-data-visualization` (`$0.00 USD` API, `0` cambios en Rust, `gate2a_ledger.jsonl` intacto) usando `human_authored/d3-visualization` para el Teacher (`Sonnet 4.6` en `inst-1`) y comparando `Haiku 4.5` (Teacher desconectado) en 3 instancias reservadas nuevas (`inst-3` TSV, `inst-4` 8 distractores, `inst-5` prompt reformulado; `inst-2` excluida): referencia textual vs. `Brazo A` (herramientas directas fuertes) vs. `Brazo B` (`skillc` con verificación automática de invariantes visuales + recuperación localizada). Pre-flight conservador sin descuentos de caché y presupuesto desglosado (`~$0,72` est., tope duro `$1,30 USD`).
- INV-T01 Puerta 2A (`experiments/inv_t01/run_gate2a_pilot.py`, `experiments/inv_t01/gate2a_ledger.jsonl`, `experiments/inv_t01/gate2a_results.json`, `docs/research/INV-T01-gate2a-pilot-results.md`, Enmienda 1 en `docs/research/INV-T01-transferable-intelligence-design.md`): ejecución real de 6 ensayos *No Skill* (`Sonnet 4.6` vs. `Haiku 4.5`) en Docker oficial de `SkillLearnBench` (`$0,514341 / $0,650000 USD`, `0` cambios en Rust). Veredicto **NO-GO para Puerta 2B** (`0/3` vs `0/3`): detectado bug upstream en `weighted-gdp-calculation-2/tests/` (falta `test_outputs.py`), truncado por tope de `12` turnos/presupuesto en `5/6` ensayos (con señal de sub-tests `14/15` vs `7/15` en `stock-data-visualization-2`) y recálculo realista del presupuesto de Puerta 2B (`~$6,61 USD`, tope `$8,00`).
- INV-T01 (`docs/research/INV-T01-transferable-intelligence-design.md`): cierre de `enterprise-revenue-audit` como demo de infraestructura y diseño experimental completo (`$0.00 USD` API, 0 cambios en Rust) de inteligencia operativa transferible (`Teacher Sonnet 4.6 → Student Haiku 4.5` desconectado) sobre `SkillLearnBench` (`financial-analysis`, `weighted-gdp-calculation`, `stock-data-visualization` + tarea compuesta `comp-portfolio-brief`), con auditoría de verificadores oficiales, mecanismo diferencial `T1` frente a comparador fuerte de herramientas directas y presupuesto en dos puertas (`$0,65` piloto de brecha + `$3,85` completo).
- Demo funcional de producto `enterprise-revenue-audit` (`demo/enterprise_revenue_audit/`, `$0.00 USD` API, 0 cambios en Rust): demostración ejecutable y dashboard visual HTML autocontenido (`results/demo_dashboard.html`) sobre consultas SQLite ERP de solo lectura comparando (1) agente convencional, (2) programa reutilizable directo y (3) `skillc` real (`X1` + caché `X0` + verificador `json_ok` + recuperación por cascada `X1 → Agente`) en Q1, Q2 (datos distintos), Q2-repeat y Q3 (cambio de esquema ERP v1 → v2). Validada en `dry-run` (`4/4` Agente, `3/4` script directo por fallo en Q3, `4/4` `skillc` con recuperación automática en Q3) y lista para `--mode live` con autorización de API.
- INV-R02-R1 (`experiments/inv_r02_r1/`, `docs/research/INV-R02-R1-final-validation.md`): única revisión offline autorizada (`$0.00 USD`, 0 cambios en Rust, `holdout_v2` intacto, `experiments/inv_r02/` conservado) con las 6 correcciones metodológicas (referencias independientes sin circularidad, error silencioso funcional, separación de métricas/supuestos, oráculos parciales sin etiquetas, deduplicación por `evidence_signature` y separación de ámbitos parcial vs. E2E; **4/4** tests unitarios PASS) evaluando `P0`, `P1`, `P1+`, `P2`, `P3` y `P4` (VOI miope) en 8 escenarios + sensibilidad `L_err × N`. Veredicto **NO-GO definitivo** para `B4`: `P4` miope falla ante la barrera `min_e2e=1` (`0` sondas parciales, `41,7 %` error silencioso en `A2`), y `P3` aunque corrige el bug de ámbitos de `INV-R02`, empata en ruido (`A3`), colapsa a `0 %` cobertura en `L_err=1,00` (vs `60 %` de `P1+`) y no supera el techo funcional de generación de candidatos/invariantes en dominios reales.
- INV-R02 (`experiments/inv_r02/`, `docs/research/INV-R02-active-evidence-validation.md`): prototipo offline independiente (`$0.00 USD`, 0 cambios en Rust) de adquisición activa de evidencia multifidelidad (`P0`–`P3`, 5/5 tests unitarios) evaluado en 3 dominios (`A1–A5`, `enterprise-information-search` `dev`, `fuzzy-match`) + ablation study. Veredicto **NO-GO condicional**: `P3` descubre un defecto estructural de mezcla de ámbitos (`100 %` errores silenciosos en `A2` y `10 %` en `A1`/`A3` al permitir que pruebas parciales disparen compilación end-to-end) y empata con `P1` en `B1`/`C1`.
- INV-R01 (`docs/research/INV-R01-scientific-reset.md`): congelamiento formal de la arquitectura Rust actual de `skillc` (`$0.00 USD` API), reproducción sin API de **Guarded Agentic Compaction** en Docker Linux (**37/37** tests núcleo/fault-injection en verde), auditoría de **SkillCache** y **AgentPRO**, diagnóstico comparativo frente a C1–C5, contraste de antecedentes (`CEGIS`, `OGIS`, `Distinguishing Inputs`, `SYNTRA`, `$S^*$`/`ProbeGen`) y diseño del experimento mínimo `B1–B4` de adquisición activa de evidencia (`holdout_v2` intacto).
- C5.06.02 (`experiments/c5_06/run_transfer_microexp.py`, `experiments/c5_06/transfer_microexp_ledger.jsonl`, `experiments/c5_06/transfer_microexp_results.json`, `docs/research/C5.06.02-transfer-preregistration.md`, `docs/research/C5.06.02-transfer-results.md`): ejecución del microexperimento de transferencia `dev_q02 -> dev_q01/dev_q03` con `Haiku 4.5` (`$0.041960 / $0.100000 USD`, 7/7 llamadas registradas, Docker simétrico, JSON estricto, sin `substitution_opportunities` manuales): confirma alto valor de la traza (`B2-A` `0,00/0,00/0,00` → `B2-B` y `Skillc-B_x1` `1,00/1,00/0,00` a `$0,00` recurrente), pero empate exacto entre `Skillc-B` y `B2-B` con mayor coste de búsqueda en `Skillc-B` (`$0.069877` vs `$0.061631`) y abstención correcta de `SkillEngine` (`plan rc = 3`).
- C5.06.02-prep (`experiments/c5_06/reconstruct_dev_q02_trace.py`, `experiments/c5_06/dev_q02_reconstructed_trace.json`, `experiments/c5_06/capture_b1_traces.py`, `docs/research/C5.06.02-transfer-preregistration.md`): reconstrucción verificada byte a byte (`8/8` tool-calls, SHA-256, allowlist técnica `dev`) de las salidas completas de `dev_q02` (`$0.00 USD`), endurecimiento de `capture_b1_traces.py` (append ledger, allowlist, `full_output`, `strict_json_valid`) y prerregistro del microexperimento de transferencia `dev_q02 -> dev_q01/dev_q03` (`B2-A`, `B2-B`, `Skillc-B`, tope duro `$0.10 USD`, sin abrir `holdout_v2`).
- C5.06.01 (`experiments/c5_06/audit_c505_vs_c3.py`, `experiments/c5_06/capture_b1_traces.py`, `experiments/c5_06/b1_dev_traces.json`, `experiments/c5_06/b1_traces_ledger.jsonl`, `docs/research/C5.06.00-causal-diagnosis.md`, `docs/research/C5.06.01-b1-reference-traces.md`): corrección de auditoría C5.06.00 bajo aislamiento Docker y ruta `DATA/products/<Product>.json` (`49/49 = 100 %`), y captura de traza funcional de referencia `B1` en `dev` (`$0.066531 / $0.080000 USD`, sin abrir `holdout_v2`): `dev_q02` completada con **`F1 = 1,0000`** (`EM = True`, 6 turnos, `$0.050080`); `dev_q06` y `dev_q12` bloqueadas limpiamente por pre-flight antes de exceder `$0.08`.
- C5.06.00 (`experiments/c5_06/audit_c505_vs_c3.py`, `experiments/c5_06/causal_audit_results.json`, `docs/research/C5.06.00-causal-diagnosis.md`, `docs/research/C5.05-block1-nogo-results.md`): diagnóstico causal sin coste de API (`$0.00 USD`) de C5.05 frente a C3 (`std_ctx` contenía 44/49 entidades y `compiled_ctx` 49/49, frente a 2/49 en `cand_b_prep`, 0/49 en `cand_c_prep` y 24/49 en `b2_prepare`), inventario local de trazas y diseño experimental mínimo de `C5.06 — Experience-Guided Skill Compilation` (`B2-A`, `B2-B`, `Skillc-A`, `Skillc-B`).
- C5.05-Bloque 1 (`src/registry/profile.rs`, `src/registry.rs`, `src/optimizer/solver.rs`, `src/autocompile.rs`, `scripts/c5_05_llm_proxy.py`, `experiments/c5_05/`, `docs/research/C5.05-block1-nogo-results.md`): nueva variante honesta `ReliabilityEvidence::PipelineJoint`, proxy pre-flight endurecido (`1 byte/token + 256` + lock atómico), ejecución del Bloque 1 en `dev n = 9` con `SKILL.md` completo (`$0.127186 / $0.180000 USD`, 32/32 llamadas registradas) y cierre honesto **NO-GO** tras abstención correcta de `SkillEngine` (`max 2/9 < 7/9`; `holdout_v2` NO abierto y `$0.22 USD` reservados intactos).
- C5.05-piloto (`src/autocompile.rs`, `scripts/c5_05_llm_proxy.py`, `experiments/c5_05/`, `docs/research/C5.05-preregistration.md`, `docs/research/C5.05-pilot-results.md`): corrección de perfilado multi-unidad en `autocompile.rs` (sin doble conteo de incertidumbre Wilson, `build_usd` ni latencias; **124/124** pruebas en verde), Enmienda 1 pre-piloto, proxy LLM unificado con control presupuestario pre-flight JSONL y ejecución completa del piloto C5.05 (`$0.044596 / $0.050000 USD`, sin abrir `holdout_v2`), validando aislamiento Docker simétrico sin credenciales, selección/abstención real en `SkillEngine` y viabilidad dentro de `$0.40 USD` (`$0.3317` proyectados).
- C5.05 (`docs/research/C5.05-preregistration.md`, `docs/research/C5.04-hybrid-enterprise-search-benchmark.md`): prerregistro del experimento controlado `V0–V4` (evidencia estructural real, búsqueda multi-candidato, selección real con `StrategyOptimizer` en `SkillEngine`, `ContextPlan` + `ReuseSpec` `X0`, comparador justo `B2-hybrid-strong` con aislamiento Docker simétrico sin credenciales y nuevo conjunto reservado `holdout_v2`) y reconciliación exacta de la contabilidad de API de C5 (`0.00 USD` consumidos).
- C5.04 (`src/engine/adapters.rs`, `src/manifest.rs`, `src/autocompile.rs`, `src/cli.rs`, `scripts/skillc_llm_exec.py`, `experiments/c5_vertical/enterprise_search/`, `docs/research/C5.04-hybrid-enterprise-search-benchmark.md`): soporte de ejecución neuronal real `X3` (`LiveLlmRunner` / `ExternalCommandLlmRunner` vía `--llm-exec-cmd` con permiso `Effect::Network`), compilación híbrida `X1 → X3` en `skillc compile` y benchmark honesto en vivo sobre `enterprise-artifact-search` (`15` consultas `holdout`) comparando `skillc` híbrido frente a `B2-hybrid` fuerte (`F1 0,2583` vs `0,2561`; guarda C4 `ABSTAIN` activada correctamente).
- C5.03 (`src/autocompile.rs`, `src/engine/adapters.rs`, `src/cli.rs`, `experiments/c5_vertical/`, `docs/research/C5.03-vertical-fuzzy-match-benchmark.md`): soporte `--docker-image` (`DockerSubprocessRunner` `--network none --read-only`), separación `dev`/`holdout` y bucle acotado de reparación (`--max-attempts`, `--max-cost-usd`) en `skillc compile`, y primera compilación vertical en vivo sobre `fuzzy-match` comparada frente a `B1` y `B2` (`5/5` dev, `4/5` holdout, `$0.0000` recurrente, `enforcement: enforced`).
- C5.02 (`src/autocompile.rs`, `src/cli.rs`, `src/manifest.rs`, `src/semantic/analyzer.rs`, `scripts/skillc_llm_backend.py`, `experiments/c5_vertical/fuzzy_match/`, `docs/research/C5.02-vertical-compiler.md`): compilador vertical genérico `skillc compile <SKILL.md>` → `compiled/skillc.manifest.json` + registro automático para `skillc execute`, con `CompilationBackend` independiente del proveedor (`--llm-cmd`), perfilado empírico real sobre casos de prueba, `ManifestOrigin::CompiledFromSkillMd`, correcciones estructurales en `analyzer.rs` y suite independiente de `fuzzy-match` (**123/123** pruebas en verde, `0 USD` API).
- C5.01 (`src/semantic.rs`, `src/semantic/analyzer.rs`, `src/semantic/tests.rs`, `src/cli.rs`, `data/manifests/c5_01_skills.json`, `experiments/c5_01/`, `docs/research/C5.01-semantic-analysis.md`): módulo de análisis semántico de archivos `SKILL.md` (`skillc-semantic-v1`) con parser estructural `pulldown-cmark` (Nivel 1), reglas locales conservadoras (Nivel 2), interfaz independiente del proveedor para Nivel 3 (`SemanticNeuralResolver` / `UnconfiguredNeuralResolver`), subcomando CLI `skillc analyze <SKILL.md> [--out <semantic.json>]`, inventario congelado de 12 habilidades reales (6 `dev` + 6 `holdout` selladas) y primera evaluación sobre `dev` (**122/122** pruebas en verde, `0 USD` API).
- C4.06 (`src/manifest.rs`, `src/engine.rs`, `src/engine/adapters.rs`, `src/cli.rs`, `src/main.rs`, `tests/cli_c4_05.rs`, `README.md`, `docs/research/C4.06-mvp-validation.md`): validación definitiva y cierre del primer MVP técnico de `skillc` (**14/14** criterios en `PASS`, **118/118** pruebas en verde, `0 USD` API). Incluye vinculación criptográfica de `DockerC1RuntimeRunner` y `--expect-manifest`, auditoría recursiva y conservadora de efectos (`EffectsViolation`), bloqueo de concurrencia en `invalidate_cache`, códigos de salida CLI `0–7`, `unique_run_id` atómico, replays vinculados a `materialized_context_sha256`, demostraciones E2E reales D1–D5 desde procesos independientes y `README.md` actualizado.
- C4.05 (`src/cli.rs`, `src/main.rs`, `examples/skills/`, `tests/cli_c4_05.rs`, `docs/research/C4.05-unified-cli-and-examples.md`): CLI unificada `skillc` (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`, `invalidate`) delegando exclusivamente en `SkillEngine`, 4 manifiestos de ejemplo con SHA-256 verificados (C1, C2, C3 y habilidad integrada C4) y pruebas E2E (**116/116** pruebas en verde).
- C4.04 (`src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `src/state.rs`, `docs/research/C4.04-verification-and-telemetry.md`): conexión real de `DockerC1RuntimeRunner` con la interfaz CLI de `skillc-run` y `run.json` (validada en vivo con Docker sobre el paquete congelado C1 en D01); aborto de caché ante deriva durante ejecución; timeout sin interbloqueos de tuberías; bloqueo de selección `Single` para ejecutores solo-caché; `strict_replay_key` por defecto; contabilidad económica desglosada (`CostAccounting`), latencias por fase (`PhaseTimingsMs`) y auditoría de efectos (`EffectsAuditSummary`; **114/114** pruebas en verde).
- C4.03 (`src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `src/manifest.rs`, `src/reuse/store.rs`, `src/state.rs`, `docs/research/C4.03-integrated-execution.md`): corrección P0 de aislamiento en `SubprocessAdapter` + timeout efectivo; disponibilidad de adaptadores en `plan()`; materialización real de `ContextPlan` y `depends_on`; clave semántica (`semantic_sha256`) e invalidación selectiva excluyendo `Redundant`; procedencia `source_mode` en caché + `ExternalStateProvider` TOCTOU real; `ExecutionAttempt` y bloqueo de escalado tras primario mutante; bloqueo de estado sin robo por antigüedad + `acquire_execution_lock`; `DockerC1RuntimeRunner`/`LocalC1ProgramRunner` y prueba integrada C1+C2+C3 (**110/110** pruebas en verde).
- C4.02 (`src/engine.rs`, `src/engine/adapters.rs`, `src/engine/tests.rs`, `docs/research/C4.02-engine-and-adapters.md`): orquestador común `SkillEngine` (`register_skill`, `plan`, `execute` con estrategias `Single`, `Cascade` y `Cached` `X0` + TOCTOU + `RuntimeVerifierRegistry` + validación de `PlanBinding`) y adaptadores `UnitExecutorAdapter` (`SkillProgramAdapter`, `SubprocessAdapter` con bloqueo de host no aislado, `LlmAdapter` con distinción `Real`/`Replayed`/`Simulated`/`Unconfigured` y `AgentX5Adapter`; **107/107** pruebas en verde).
- C4.01-R1 (`src/manifest.rs`, `src/state.rs`, `src/reuse/store.rs`): endurecimiento A–F de integridad (`resolve_safe_path` con `canonicalize`, artefactos de adaptador obligatorios, compatibilidad clase-adaptador), `RuntimePolicy::authorize_and_filter`, `ContractBridge` con `MeasuredProgramProfile` y `EnforcedProperties`, `SkillRequest` con hash de contenido, `PlanBinding::build`, `StateStore::update` con control de revisiones y recuperación de `.lock` obsoleto, y `ExactCacheStore::sanitize_after_restore` (**103/103** pruebas en verde).
- C4.01 (`src/manifest.rs`, `src/state.rs`, `docs/research/C4.01-manifest-and-persistence.md`): manifiesto común `skillc.manifest.json` (`SkillManifest`, `ManifestOrigin`, `ExecutorAdapterSpec`), `RuntimePolicy` + `IsolationCapability` (autoridad separada del manifiesto), `ContractBridge` (adaptador `SkillProgram` de C1 → `Executor` de C2), `SkillRequest`, `PlanBinding::verify_current`, `ExecutionMode`, `ExecutionStatus` y persistencia local versionada en `.skillc/` (`StateStore` v1, `StateLock` y escritura atómica; 7 pruebas nuevas, **100/100** en verde).
- Esqueleto del proyecto Cargo (`skillc`, edición 2024).
- Herramientas del proyecto: CI de GitHub Actions (fmt, clippy, tests en Linux y Windows, MSRV), Dependabot,
  `rust-toolchain.toml`, `.editorconfig`, `.gitattributes`, lints de clippy pedantic y licencia dual MIT/Apache-2.0.
- Módulo `trace` con `TraceStep` (`id`, `operation`, `input`, `output`): primer modelo de un paso de traza.
- `OperationKind` (`Llm`, `Tool`, `Compute`) y el campo `TraceStep::kind`; `OperationKind::requires_llm()`.
  La demo imprime la traza de rentabilidad (5 pasos) y cuenta cuántos requieren LLM (1).
- Sistema de efectos conservador: `EffectKind` (`NoExternalEffect`, `Read`, `Write`, `Unknown`),
  `EffectKind::may_modify_external_state()` (`Unknown` ⇒ `true`) y el campo `TraceStep::effect`.
  La demo imprime una tabla ejecutor/efecto con resumen de lecturas y posibles escrituras.
- Módulo `value`: `TraceValue` (`Integer(i64)`, `Text(String)`, `Boolean(bool)`) y el alias
  `Fields = BTreeMap<String, TraceValue>`, con tres tests unitarios.
- E1.03.01, adquisición de trazas reales: `scripts/fetch_skillsbench_sample.py` (muestra reproducible de 90 trials
  de SkillsBench v1.1 con el manifiesto versionado), `scripts/characterize_skillsbench_sample.py`,
  `scripts/capture_claude_code.ps1` (trazas propias de Claude Code en stream-json, solo lectura) y el informe
  `docs/research/E1.03.01-adquisicion-de-trazas.md`.
- E1.03.02: muestra `skillsbench_sample_v2` (150 trials; v1 + OpenHands con Opus 4.7 y GPT-5.5),
  `scripts/capture_codex.ps1` (trazas propias de Codex con `exec --json` y el sandbox de solo lectura) y el
  informe `docs/research/E1.03.02-ampliacion-y-codex.md`.
- E1.04.01, experimento de influencia de instrucciones: protocolo pre-registrado, `experiments/e1_04_01/`
  (`protocol.json`, `run_pilot.py` con workspace aislado y huella de estado, `analyze.py` con métricas por
  ejecución e invocación), manifiesto `data/manifests/e1_04_01_pilot.json` y resultados del piloto (18 ejecuciones)
  en `experiments/e1_04_01/results/pilot/` y `docs/research/E1.04.01-instruction-influence.md`.
- E1.04.02.01, caracterización del corpus de comandos de shell: `experiments/e1_04_02/characterize_corpus.py`
  (2 718 invocaciones: cobertura y procedencia del comando por harness, reconstrucción del eco de OpenHands,
  construcciones sintácticas léxicas, lenguajes embebidos y programas frecuentes con `shlex`), resultados en
  `experiments/e1_04_02/results/corpus/` e informe `docs/research/E1.04.02-command-decomposition.md`.
- E1.04.02.02, evaluación de parsers multilenguaje (sin ejecutar nada de las trazas):
  - la crate independiente `experiments/e1_04_02/parser_eval`: tree-sitter-bash y tree-sitter-powershell con
    comprobación de cobertura, la capa externa con `shlex`, y rustpython-parser y ruff_python_parser;
  - `parse_powershell.ps1` (`Parser.ParseInput`, Windows PowerShell 5.1);
  - `evaluate_parsers.py` (procedencia de comandos y payloads, contraste con la ejecución real, sondas de dialecto,
    H7) y `run_parsers.ps1`;
  - fixtures reales (`fixtures/`), una revisión manual estratificada (`review/`) y resultados en
    `experiments/e1_04_02/results/parsers/`;
  - hipótesis H7 (reutilización de programas generados) y H8 (análisis composicional multilenguaje) en
    `AGENTS.md`.
- E1.04.02.03.01, diseño de la IR sintáctica común: módulo `skillc::syntax` (`SourceSpan`, `Dialect`,
  `Provenance`, `Diagnostic`, `Node`/`NodeKind` recursivo, `Word`, `Redirection`, `Payload`, `Invocation` con capas,
  `TerminalInput`, `Invocation::validate` y `provenance_level`), con pruebas sobre fixtures reales; inventario de
  construcciones observadas (`experiments/e1_04_02/ir_inventory.py`, `results/ir/`) e informe
  `docs/research/E1.04.02.03-syntactic-ir.md`.
- Dependencias del núcleo: `serde` (con `derive`) y `serde_json` (solo para pruebas).
- E1.C1.01, primera compilación de extremo a extremo (corrección de rumbo): `experiments/e1_c1/fetch_task.py`
  (fuentes de una tarea de SkillsBench en un commit fijo, con manifiesto SHA-256 en `data/manifests/`),
  `experiments/e1_c1/select_skill.py` (`results/selection.md`) e informe `docs/research/E1.C1-end-to-end-compilation.md`.
  Habilidad elegida: `energy-market-pricing`.
- E1.C1.02-.03: `experiments/e1_c1/extract_programs.py` recupera los programas finales de las trazas, incluidos
  los escritos con herramientas de edición (Claude Code `Write`/`Edit`, OpenHands `file_editor`), con
  reconstrucción verificada, procedencia y habilidades cargadas (`results/programs.json`).
  `experiments/e1_c1/analyze_programs.py` los compara con los SKILL.md mediante el AST: operaciones comunes,
  parámetros candidatos, escalado de duales e influencia de las habilidades (`results/operations.{md,json}`).
- E1.C1.04.01-.02: protocolo de evaluación congelado (`docs/research/E1.C1.04-evaluation-protocol.md`), casos de
  desarrollo y reservados con semilla y criterio de discriminación (`experiments/e1_c1/evaluation/cases/`),
  imagen de evaluación aislada y verificador ampliado con certificado de Lagrange de los LMP (`reference.py`,
  `verify.py`), calibrado (`calibration.json`) y autocomprobado (`selftest.json`).
- E1.C1.04: runtime aislado (`experiments/e1_c1/runtime/`: Dockerfile y `requirements.lock`) y reproducción de los
  18 programas recuperados con juicio doble (`reproduce.py`, `results/reproduction.{json,md}`), diagnóstico de los
  LMP (`evaluation/diagnose_prices.py`, `results/price_diagnosis.json`) e informe
  (`docs/research/E1.C1.04-reproduction.md`).
- E1.C1.04.03: IR mínima de programa compilado (`src/program/`): parámetros con vinculación y evidencia
  (`Candidate`/`Bound`/`Rejected`), artefactos con SHA-256 y procedencia, pasos, contrato y entorno; serialización
  serde y validación completa (`SkillProgram::validate`, `execution_order`).
- E1.C1.05: compilador experimental `skillc-compile` (`src/compiler/`, `src/bin/skillc-compile.rs`):
  - 05.01 candidatos a parámetro en la petición; 05.02 vinculación con evidencia (frontend `frontend/pyfacts.py`);
  - 05.03 transformación automática con aritmética exacta; 05.04 plan de ejecuciones y comprobaciones K1–K6;
  - 05.05 selección por grupos de salidas equivalentes, o abstención; 05.06 emisión de la IR y del código.
  - Imagen y orquestador en `experiments/e1_c1/compiler/`; prerregistro en
    `docs/research/E1.C1.05-preregistration.md`.
- Enmienda 1 del protocolo: verificador ampliado v2 (`verify.py --version`), regresiones de precios en
  `selftest.py` y re-juicio con `reproduce.py --extended-v2` (`results/reproduction_v2.{json,md}`).
- E1.C1.05, resultados del compilador en C1, C1−S y C1−S0 (`experiments/e1_c1/results/compile/`: IR, código
  compilado (registro), decisiones, comprobaciones, selección y coste) e informe
  `docs/research/E1.C1.05-compiler.md`.
- E1.C1.06, runtime mínimo: módulo `runtime` (`bundle`, `request`, `effects`) y binario `skillc-run`. Ejecuta un
  artefacto congelado sobre peticiones nuevas en texto o estructuradas, con integridad SHA-256 y derivación
  exacta, Docker aislado, efectos, tiempos máximos y `run.json`, y sin LLM.
- `experiments/e1_c1/runtime/freeze.py`: congela el artefacto seleccionado
  (`results/artifact/C1/manifest.json`).
- `experiments/e1_c1/runtime/dev_check.py`: pruebas de desarrollo D01–D06 y de rechazo
  (`results/runtime/dev_check.{json,md}`); informe `docs/research/E1.C1.06-runtime.md`.
- E1.C1.07, prerregistro de la evaluación reservada (`docs/research/E1.C1.07-preregistration.md`) y
  `experiments/e1_c1/runtime/holdout_eval.py`: comprobación previa de hashes, una ejecución por caso, clasificación
  de resultados y decisión GO/NO-GO con los criterios fijados.
- E1.C1.07, resultados de la evaluación reservada (`experiments/e1_c1/results/holdout/holdout_eval.{json,md}`,
  decisión GO) e informe `docs/research/E1.C1.07-holdout-evaluation.md`. El informe general
  `E1.C1-end-to-end-compilation.md` recoge el estado tras E1.C1.07.
- E1.C1.08, parte 1: prerregistro del piloto de coste (`docs/research/E1.C1.08-preregistration.md`,
  `experiments/e1_c1/benchmark/protocol.json`), imagen de agente (`experiments/e1_c1/benchmark/Dockerfile`) y
  `run_agent.py`, con control de presupuesto antes de cada llamada.
- E1.C1.08, parte 1: resultados del piloto de coste de B1 (`experiments/e1_c1/results/benchmark/pilot.{json,md}`,
  `experiments/e1_c1/benchmark/pilot_summary.py`). Coste: 0,405 USD en 3 ejecuciones, con una media de 0,135 USD
  por ejecución. Latencia de ~56 s. Correctas: 1/3.
- E1.C1.08, parte 2: enmienda del prerregistro (comparación definitiva) y herramientas:
  - `b2_prompt.md` y `schedule.json`;
  - `benchmark.py`, que orquesta B0, B1 y B2 con reglas de presupuesto;
  - `artifacts.py`, que congela C1−S y C1−S0 y compila B3 con un solo programa;
  - `eval_programs.py`, que evalúa B2, B3 y las ablaciones sobre H01–H10;
  - `bench_common.py`, el juicio común.

  `run_agent.py` admite B2 (generación de un programa reutilizable y su congelación), mide CPU y memoria con el
  cgroup y mantiene una reserva de 1,50 USD.
- E1.C1.08: resultados del benchmark e informe `docs/research/E1.C1.08-benchmark.md`.
  - **Resultados** en `experiments/e1_c1/results/benchmark/`:
    - `benchmark.{json,md}`, `programs/`, `amortization.{csv,svg}`;
    - los programas congelados de B2 (G1–G5);
    - los artefactos de B3, C1−S y C1−S0.
  - **Conclusión:** utilidad frente al agente convencional demostrada; diferenciación frente a B2 débil.
  - `E1.C1-end-to-end-compilation.md` recoge el estado tras E1.C1.08.
- C2.00, visión y mapa de capacidades (`docs/research/C2.00-vision-capability-map.md`):
  - visión congelada de skillc como optimizador universal de habilidades (selección de ejecutores por unidad);
  - arquitectura e hipótesis recuperadas de INV-00.02;
  - mapa de capacidades originales, implementadas y pendientes;
  - propuesta de C2.01 sin API (hipótesis O1–O7).
  Se cierra E1.C1.
- C2.01, prerregistro del diagnóstico de unidades de ejecución:
  - `docs/research/C2.01-preregistration.md` y la guía de anotación `docs/research/C2.01-annotation-guide.md`;
  - `experiments/c2_01/select_traces.py` y `selection.json` (15 trazas);
  - `render.py` (transcripciones);
  - `agreement.py` (validación, emparejamiento, F1, κ, acuerdo de efectos, puertas).
  C2.00 corregido tras su aprobación.
- C2.01, resultados del diagnóstico de unidades de ejecución:
  - 30 anotaciones válidas (15 trazas × 2 pasadas) en `experiments/c2_01/annotations/pass_{A,B}/`;
  - métricas y desacuerdos en `experiments/c2_01/results/{agreement.json,disagreements.md}`;
  - informe, inventario de ejecutores candidatos y propuesta de C2.02 en `docs/research/C2.01-execution-units.md`
    (veredicto prerregistrado: NO-GO por `effects_agreement` global 84,6 % al incluir `support`, con 93,0 % en `core`).
- C2.01-R1, validación correctiva de la guía de anotación v1.1 sobre 15 trazas nuevas disjuntas (`experiments/c2_01_r1/`):
  - prerregistro (`docs/research/C2.01-R1-preregistration.md`) y guía v1.1 (`docs/research/C2.01-R1-annotation-guide.md`)
    separando efectos sobre datos de la tarea, auxiliares y estado interno del harness;
  - 30 anotaciones principales (`pass_A`, `pass_B`) + 3 anotaciones secundarias entre modelos (`pass_C_crossmodel`, `flash`);
  - resultados (`agreement.json`, `disagreements.md`) e informe `docs/research/C2.01-R1-execution-units.md`
    (veredicto prerregistrado: **GO**, 5/5 puertas; acuerdo global de efectos **96,28 %**).
- C2.02.01–C2.02.04, núcleo genérico de optimización en Rust (0 USD de API):
  - prerregistro formal `docs/research/C2.02-preregistration.md`;
  - `skillc::registry` (`src/registry/`): `CapabilityRegistry`, `ExecutionUnit`, `ExecutionContract`, `Executor`,
    `ExecutorProfile` (`Synthetic`/`Measured`), `SampleEstimate` (cotas de Wilson), `CostModel`, efectos de 3 ámbitos
    y validación topológica del DAG;
  - `skillc::optimizer` (`src/optimizer/`): buscador exacto *Branch-and-Bound* (`optimize`), enumerador exhaustivo
    (`optimize_exhaustive`), cascadas, penalizaciones de interacción, abstención explícita y salida explicable;
  - validación algorítmica (`src/optimizer/tests.rs`, 81/81 tests, 50/50 vs. enumeración exhaustiva), informe
    `docs/research/C2.02-optimizer-validation.md` y borrador de protocolo `docs/research/C2.02.05-profiling-protocol.md`.
- C2.02.05.01–02, correcciones del optimizador y perfilado local de `organize-messy-files` (0 USD):
  - `ReliabilityEvidence` (`Deterministic` vs. `Empirical`), calidad/cobertura del respaldo condicionada a escalados,
    coste conservador `max(cost(α_low), cost(α_high))`, efectos/cumplimiento de guardas, `required_validity_domain`,
    renombre de `cumulative_latency_p95_estimate_ms` y evaluador de referencia independiente (85/85 tests);
  - descarga reproducible (`data/manifests/c2_02_organize-messy-files.json`), auditoría de duplicados (0) y split
    estratificado congelado (`experiments/c2_02/evaluation/split.json`: 52 dev / 51 holdout);
  - perfiles locales medidos sobre `dev` (`experiments/c2_02/results/local_profiles.{json,md}`) y protocolo definitivo
    con estimación presupuestaria en `docs/research/C2.02.05-preregistration.md`.
- C2.02.05.03–04, perfilado neuronal real, comparador fuerte B2 y selección con `skillc-optimize` (0,5465 USD de 2,60 USD):
  - binario genérico `src/bin/skillc-optimize.rs` (`CapabilityRegistry` + `OptimizationProblem` JSON → `OptimizationOutcome`);
  - `experiments/c2_02/{profile_neural.py,run_b2.py,run_optimizer_matrix.py}` y resultados congelados en
    `experiments/c2_02/results/{pilot_neural.json,neural_profiles.json,b2_dev.json,b2_programs/,optimizer_matrix.{json,md}}`;
  - informe completo en `docs/research/C2.02.05-profiling-results.md` (`holdout` intacto para C2.02.06).
- C2.02.06, evaluación reservada de `organize-messy-files` y cierre de C2.02 (0,3526 USD de 1,50 USD):
  - `run_optimizer_matrix_v2.py` (`optimizer_matrix_v2.{json,md}`) y prerregistro `docs/research/C2.02.06-preregistration.md`;
  - `eval_holdout.py` (`results/holdout_eval.json`) y `run_b1_holdout.py` (`results/b1_holdout.json`);
  - informe de cierre con calibración, *regret* económico, veredicto y resolución definitiva de aprobación en
    `docs/research/C2.02.06-holdout-evaluation.md`.
- C3.00, documento de decisión arquitectónica del *Context Compiler* y *Reuse Engine* y propuesta experimental de C3
  (`docs/research/C3.00-context-reuse-architecture.md`, 0 USD de API, sin código nuevo):
  - recuperación de capacidades de INV-00 (SCOPE, SkillCache, invalidación por dependencias inversas);
  - modelo formal de dependencias de información por unidad (5 clases de contexto) y contrato de validez exacta
    (`ValidityContract`, 7 dimensiones) con invalidación conservadora *fail-closed*;
  - modelo económico extendido (recuperación, verificación, escritura, almacenamiento, mantenimiento e incertidumbre en $h$)
    y propuesta de interfaz genérica compatible con `CapabilityRegistry` y `StrategyOptimizer`;
  - selección objetiva de nueva habilidad (`invoice-fraud-detection` #1 / `enterprise-information-search` #2),
    comparadores fuertes (`B2-equal`) e hipótesis prerregistradas `C3-H1`–`C3-H5`.
- C3.01, selección objetiva de tarea e implementación genérica de *Context Compiler* y *Reuse Engine* en Rust (0 USD):
  - `experiments/c3/fetch_task.py` y manifiestos SHA-256 (`data/manifests/c3_invoice-fraud-detection.json`,
    `data/manifests/c3_enterprise-information-search.json`); descartada `invoice-fraud-detection` (determinista) y
    seleccionada `enterprise-information-search`;
  - nuevo módulo `skillc::reuse` (`src/reuse/{types,contract,store,tests}.rs`) con `DependencyCompleteness`,
    `DependencyTarget` (`NegativeLookup`, `ExistenceSet`), `ValidityContract` (SHA-256 de 7 dimensiones), `SnapshotToken`
    y `reverify_before_commit` (TOCTOU), `ExactCacheStore` con índice inverso y `ContextPlan` (`RedundancyEvidence`);
  - integración en `skillc::registry` (`#[serde(default)]` seguro para C1/C2) y `skillc::optimizer` (`ReuseSpec` con
    $Q = h\,Q_{\text{hit}} + (1 - h)\,Q_{\text{miss}}$, `ReuseCostModel` completo, `UnitStrategy::Cached`);
  - informe `docs/research/C3.01-task-and-reuse-engine.md` y 92/92 tests en verde.
- C3.02, endurecimiento del motor de reutilización y prerregistro experimental (0 USD de API):
  - `ExactCacheStore::insert_verified` (vinculación completa al contrato, instantánea completa y permisos),
    invalidación transitiva en DAG (`register_unit_dag` + BFS), rechazo de `ClockSkew` en TTL, respeto de
    `stale_risk` empírico bajo `Enforced`, `NetworkReusePolicy::PureSnapshotInference` y
    `ContextPlan::validate_against_unit` con pruebas adversariales;
  - scripts de inspección `experiments/c3/inspect_{corpus,queries,queries_detail,uniformity}.py` y prerregistro
    `docs/research/C3.02-preregistration.md` (banco `dev`/`holdout`, `B2-equal` y presupuesto pendiente de aprobar).
- C3.03 (piloto, 0,0445 USD de 0,10 USD):
  - `ContractVerificationReceipt` en `src/reuse/store.rs` (sustituye al booleano abierto, 93/93 tests);
  - `experiments/c3/{prepare_pilot.py,run_pilot.py}`, partición congelada `experiments/c3/evaluation/split.json`,
    referencias `dev_pilot_references.json` e informe `docs/research/C3.03-pilot-results.md` (`compiled_ctx` vs.
    `standard_tfidf`: −90,4 % tokens, −88,5 % coste, 3/3 vs. 0/3).
- C3.03 completo en `dev` (0,9616 USD adicionales; total C3.03 = 1,0061 USD):
  - `RuntimeVerifierRegistry` en `src/reuse/store.rs` (verificadores autorizados por runtime, 93/93 tests);
  - `experiments/c3/{build_dev_benchmark.py,profile_dev.py,run_b2_dev.py,regen_b2_equal.py,run_optimizer_matrix.py}`;
  - resultados completos en `docs/research/C3.03-dev-profiling-results.md` (`holdout` intacto para C3.04).
- C3.04, evaluación reservada (`holdout`) y cierre definitivo de C3 (1,0449 USD de 1,20 USD):
  - enmienda pre-holdout `docs/research/C3.04-preregistration.md`, matriz corregida `run_optimizer_matrix_v2.py`
    y partición reservada congelada (`build_holdout_benchmark.py`: 3 oficiales + 12 nuevas);
  - evaluación única (`eval_holdout.py`, `run_b1_holdout.py`) y secuencia real de 40 peticiones en Rust
    (`examples/c3_reuse_sequence.rs`: 0/20 falsos *hits*, 0 fugas, 100 % retención ortogonal);
  - informe de cierre con veredicto por hipótesis `C3-H1`–`C3-H5` y nota de revisión §5 en
    `docs/research/C3.04-holdout-evaluation.md`.
- C4.00, documento de arquitectura de integración del primer runtime funcional de `skillc`
  (`docs/research/C4.00-runtime-integration-architecture.md`, 0 USD, sin código nuevo):
  - inventario completo de módulos/binarios existentes e incompatibilidades a resolver;
  - diseño de manifiesto `skillc.manifest.json`, adaptador unificado `UnitExecutorAdapter` (`X0`–`X5`),
    persistencia atómica `.skillc/`, CLI unificado (`register`, `inspect`, `plan`, `execute`, `explain`, `stats`,
    `invalidate`) y plan acotado C4.01–C4.06.

### Changed

- Compilador v1.1: `request.json` incluye `fixed_text`, `matching` y `compiler_version`; `compile_report.json`
  separa `verified_complete` de `verified_with_skipped_checks`. `compile.py` acepta `--cost-file` y ya no borra
  el destino al exportar.
- `docs/research/E1.C1.05-compiler.md`, 4 correcciones: verificado completamente frente a aceptado con
  comprobaciones omitidas, las 13 heurísticas de la tarea, sin afirmaciones de mejora por las ablaciones, y coste
  desglosado.
- `select_skill.py` expresa el efecto de la habilidad en puntos porcentuales (pp).
- `trace::EffectKind` deriva `Serialize`/`Deserialize` (lo reutiliza la IR de programa).
- El crate se separa en biblioteca (`src/lib.rs`, `skillc::trace`) y binario de demo (`src/main.rs`).
- `TraceStep::input` y `TraceStep::output` pasan de `String` a `Fields` (datos con nombre, tipo y valor).
  Las magnitudes monetarias van en céntimos y el margen en puntos básicos.
- La demo se divide en funciones (`profitability_trace`, `print_summary`, `print_revenue_lookup`) y añade
  una consulta tipada de un argumento con `Option` + `match`.
- Hoja de ruta de E1 reorganizada (E1.01-E1.10) para basar el diseño en evidencia empírica. El modelo de trazas de
  E1.02 queda congelado como modelo preliminar.
- `fetch_skillsbench_sample.py` y `characterize_skillsbench_sample.py` aceptan `--sample v1|v2`.
- El informe E1.03.02 matiza la afirmación «el harness importa tanto como el modelo» (no demostrada).
- `characterize_corpus.py` conserva la salida de cada invocación (para contrastar el parseo con la ejecución real).
- `parser_eval` cuenta los tokens anónimos y la profundidad máxima del árbol; `run_parsers.ps1 -WindowsNative`
  compila tree-sitter con MinGW-w64 portable si existe y ejecuta el inventario de la IR.
