# skillc

[![CI](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml/badge.svg)](https://github.com/Jairogelpi/skillc/actions/workflows/ci.yml)
[![License: MIT OR Apache-2.0](https://img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue.svg)](#licencia)

**Compilador y optimizador universal de habilidades para agentes de IA.** Busca automáticamente la estrategia de ejecución de menor coste que preserve las capacidades, la calidad y los efectos de la habilidad ([visión](docs/research/C2.00-vision-capability-map.md)).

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

Las decisiones de diseño se basan en **trazas de agentes reales**: la muestra pública de
[SkillsBench](https://arxiv.org/abs/2602.12670) y ejecuciones propias instrumentadas.

| Fase | Objetivo | Estado |
| :--- | :--- | :--- |
| E1.01 | Entorno Rust y repositorio | ✅ |
| E1.02 | Modelo preliminar de trazas | ✅ parcial (congelado) |
| E1.03 | Adquisición de trazas reales | 🚧 [E1.03.01](docs/research/E1.03.01-adquisicion-de-trazas.md), [E1.03.02](docs/research/E1.03.02-ampliacion-y-codex.md) |
| E1.04 | Análisis empírico de trazas reales | 🚧 [E1.04.01](docs/research/E1.04.01-instruction-influence.md) (piloto) |
| E1.05 | Normalización de formatos | ⏳ |
| E1.06 | Inferencia de dependencias | ⏳ |
| E1.07 | Detección de operaciones compilables | ⏳ |
| E1.08 | Síntesis de programas reutilizables | ⏳ |
| E1.09 | Ejecución sobre entradas nuevas | ⏳ |
| E1.10 | Benchmark experimental | ⏳ |

## Datos

Los datos en bruto no se versionan. Para reproducir la muestra:

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -r scripts/requirements.txt   # en Linux/macOS: .venv/bin/python
.venv/Scripts/python scripts/fetch_skillsbench_sample.py --sample v2      # v1: 90 trials, v2: 150
.venv/Scripts/python scripts/characterize_skillsbench_sample.py --sample v2
```

Los manifiestos de `data/manifests/` fijan la revisión del dataset y el SHA-256 de cada fichero.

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
