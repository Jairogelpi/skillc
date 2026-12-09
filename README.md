# skillc

[![CI](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](#licencia)

**`skillc` es un compilador universal de archivos `SKILL.md` que transforma instrucciones en lenguaje natural en programas híbridos, verificables y progresivamente optimizados, minimizando la dependencia de los modelos de lenguaje sin sacrificar capacidades.**

> Estado actual: **MVP técnico del runtime unificado (C4 cerrado)**. El backend de ejecución, optimización económica (`X0–X5`), compilación de contexto y reutilización verificada está operativo y validado ([C4.06](docs/research/C4.06-mvp-validation.md)). La compilación automática directamente desde `SKILL.md` arbitrarios corresponde a la fase **C5**. No es un sistema listo para producción.

## Arquitectura y visión

```text
SKILL.md (+ trazas opcionales)
  ──► [C5: Frontend de compilación automática — pendiente]
  ──► skillc.manifest.json (formato intermedio ejecutable)
  ──► [C4: SkillEngine — MVP operativo]
        ├─ Program IR (C1)         · ejecución determinista aislada (Docker / skillc-run)
        ├─ Capability Registry &   · selección óptima X0–X5 bajo restricciones de
        │  Strategy Optimizer (C2)   calidad (Wilson), cobertura, latencia, efectos y volumen
        ├─ Context Compiler &      · proyección de contexto y caché exacta SHA-256
        │  Reuse Engine (C3)         con invalidación selectiva por dependencias
        └─ Verification Engine     · verificación contractual, auditoría recursiva de efectos
                                     y contabilidad de costes/latencias
```

## Instalación

Requisitos: Rust estable ≥ 1.85 ([rustup](https://rustup.rs)), Python 3.10+ (para ejecutores de ejemplo en Python) y Docker opcionalmente (para aislamiento real `ContainerIsolated` con `skillc-run`).

```sh
git clone https://github.com/Jairogelpi/skillc.git
cd skillc
cargo build --release --locked
```

El binario principal queda en `target/release/skillc` (`target\release\skillc.exe` en Windows). También se conservan los binarios auxiliares de fases anteriores: `skillc-compile`, `skillc-run` y `skillc-optimize`.

## Primeros comandos (MVP)

Ejemplo completo con la habilidad multi-unidad `examples/skills/c4-integrated-demo` (combina `X1` Program IR + `X2` modelo local + `ContextPlan` + `X0` caché persistente):

```sh
# 1. Registrar la habilidad (verifica SHA-256 de SKILL.md y de todos los artefactos)
./target/release/skillc register examples/skills/c4-integrated-demo --state .skillc

# 2. Inspeccionar habilidades registradas
./target/release/skillc inspect --state .skillc
./target/release/skillc inspect c4-integrated-demo --state .skillc

# 3. Planificar estrategia óptima y guardar el plan vinculado (PlanBinding)
./target/release/skillc plan c4-integrated-demo --allow-host --out-plan plan.json --state .skillc

# 4. Ejecutar (opcionalmente pasando --request <req.json> y --ext <ext.json>; primera ejecución: miss; segunda: hit persistente en X0)
./target/release/skillc execute c4-integrated-demo --allow-host --state .skillc
./target/release/skillc execute c4-integrated-demo --allow-host --state .skillc

# 5. Consultar explicación de una ejecución y estadísticas acumuladas
./target/release/skillc explain <run_id> --state .skillc
./target/release/skillc stats --skill c4-integrated-demo --state .skillc

# 6. Invalidar selectivamente una dependencia externa relevante (sin perder entradas ortogonales)
./target/release/skillc invalidate --skill c4-integrated-demo --source kb --key rules --state .skillc
```

> **Nota sobre `--allow-host`:** Por defecto `skillc` rechaza ejecutar subprocesos sin aislamiento de contenedor (`DetectionOnly`). Pasar `--allow-host` autoriza explícitamente la ejecución local en el anfitrión para pruebas y desarrollo, registrando en la auditoría de efectos que la red y los procesos del host no han sido aislados. Para aislamiento real en contenedor con paquetes C1 congelados, suministra `--policy <policy.json>`, `--c1-run-bin`, `--c1-artifact` y `--expect-manifest <sha256>`.

## Códigos de salida de la CLI

| Código | Estado | Significado |
| :---: | :--- | :--- |
| `0` | `Completed` / OK | Comando o ejecución completados dentro del contrato |
| `1` | Error CLI / E/S | Argumentos inválidos, error de lectura/escritura o integridad en registro |
| `2` | `Rejected` | Rechazo por `RuntimePolicy`, manifiesto, plan obsoleto o permiso insuficiente |
| `3` | `Abstained` | Ninguna estrategia admisible cumple las restricciones o ejecutores disponibles |
| `4` | `ExecutorFailed` | Fallo de ejecución en un adaptador |
| `5` | `VerificationFailed` | La salida no superó el verificador contractual autorizado |
| `6` | `EffectsViolation` | Auditoría de efectos detectó escrituras o borrados no autorizados |
| `7` | `Timeout` | Tiempo máximo excedido en un ejecutor |

## Limitaciones explícitas del MVP (C4)

- **Manifiestos manuales en C4:** Actualmente `skillc.manifest.json` se declara manualmente como formato intermedio. La compilación automática directamente desde `SKILL.md` (análisis semántico, descomposición `EXECUTE`/`DECIDE`/`GENERATE`, síntesis de ejecutores y generación del manifiesto) es el objetivo de **C5**.
- **Sin backend LLM de pago conectado en C4:** Los adaptadores `X3`/`X4`/`X5` operan en modo `unconfigured` o reproducción estrictamente vinculada (evitando consumo de API no autorizado).
- **Aislamiento local:** Los subprocesos locales con `--allow-host` operan en modo `DetectionOnly` (auditoría recursiva de `skill_dir` tras la ejecución, sin contención de red ni de procesos descendientes fuera de Docker).
- **Concurrencia local:** El bloqueo `.lock` en `.skillc/` es cooperativo a nivel de máquina local y no sustituye un gestor distribuido de transacciones.
- **No apto para producción:** MVP técnico de investigación e integración.

## Hoja de ruta

| Fase | Objetivo | Estado |
| :--- | :--- | :--- |
| C1 | Compilación determinista a Program IR y ejecución aislada en Docker | ✅ Cerrado |
| C2 | Capability Registry y Strategy Optimizer (`X0–X5`) con cotas conservadoras | ✅ Cerrado ([C2.02.06](docs/research/C2.02.06-holdout-evaluation.md)) |
| C3 | Context Compiler y Reuse Engine con invalidación selectiva | ✅ Cerrado ([C3.04](docs/research/C3.04-holdout-evaluation.md)) |
| C4 | Runtime unificado (`SkillEngine`), persistencia y CLI (`skillc`) | ✅ Cerrado ([C4.06](docs/research/C4.06-mvp-validation.md)) |
| C5 | Compilador automático de `SKILL.md` (C5.01–C5.08: análisis semántico, descomposición, dependencias, ejecutores, perfilado y manifiesto automático) | ⏳ Siguiente |
| C6–C8 | Optimización continua, integración universal con agentes y validación externa | ⏳ Pendiente |

## Desarrollo

```sh
cargo fmt --all --check
cargo clippy --all-targets --locked -- -D warnings
cargo test --locked
```

Consulta [CONTRIBUTING.md](CONTRIBUTING.md) para las convenciones de commits y [CHANGELOG.md](CHANGELOG.md) para el historial detallado.

## Licencia

Distribuido bajo cualquiera de estas licencias, a tu elección:

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE))
- MIT license ([LICENSE-MIT](LICENSE-MIT))
