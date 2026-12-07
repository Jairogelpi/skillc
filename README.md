# skillc

[![CI](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](#licencia)

**Compilador de habilidades de agentes a partir de trazas de ejecución.**

> Proyecto de investigación en una fase temprana. La API y las representaciones internas cambiarán.

## El problema

Hoy, un agente recibe una habilidad (`SKILL.md`) y un LLM la interpreta paso a paso en **cada** ejecución,
incluso los pasos que son puramente deterministas: consultar una API o hacer una resta.

`skillc` observa trazas de ejecución reales, analiza las dependencias entre operaciones, separa las
**deterministas** de las **neuronales** y compila la habilidad a un programa en el que solo los pasos
que lo necesitan de verdad invocan a un LLM.

```text
SKILL.md  ──►  Traza  ──►  skillc  ──►  IR  ──►  Runtime
(intención)   (evidencia)  (compilador)  (operaciones, dependencias,   (ejecución
                                          restricciones y efectos)      optimizada)
```

**Pregunta de investigación:** ¿cómo identificar y realizar estas transformaciones automáticamente,
sin que un programador diseñe a mano cada habilidad?

## Hoja de ruta (fase E1)

| Subfase | Concepto | Estado |
| :--- | :--- | :--- |
| E1.01 | Trazas de ejecución | ✅ Entorno y versionado |
| E1.02 | Fundamentos de trazas y análisis de dependencias | 🚧 En curso |
| E1.03 | Grafos de ejecución | ⏳ |
| E1.04 | Clasificación semántica (determinista / neuronal) | ⏳ |
| E1.05 | Representación intermedia (IR) | ⏳ |
| E1.06 | Compilación | ⏳ |
| E1.07 | Runtime | ⏳ |
| E1.08 | Generalización | ⏳ |
| E1.09 | Benchmark frente a agentes convencionales | ⏳ |

## Uso

Requisitos: Rust estable ≥ 1.85 (instalable con [rustup](https://rustup.rs)).

```sh
git clone https://github.com/Jairogelpi/skillc.git
cd skillc
cargo run
```

## Desarrollo

```sh
cargo fmt --all            # formato
cargo clippy --all-targets # lints (en CI con -D warnings)
cargo test                 # pruebas
```

Consulta [CONTRIBUTING.md](CONTRIBUTING.md) para las convenciones de commits y el flujo de trabajo,
y [CHANGELOG.md](CHANGELOG.md) para el historial de cambios.

## Licencia

Distribuido bajo cualquiera de estas licencias, a tu elección:

- Apache License, Version 2.0 ([LICENSE-APACHE](LICENSE-APACHE))
- MIT license ([LICENSE-MIT](LICENSE-MIT))
