# Changelog

Todos los cambios relevantes de este proyecto se documentan en este archivo.

El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el proyecto usa [Versionado Semántico](https://semver.org/lang/es/).

## [Unreleased]

### Added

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

### Changed

- El crate se separa en biblioteca (`src/lib.rs`, `skillc::trace`) y binario de demo (`src/main.rs`).
- `TraceStep::input` y `TraceStep::output` pasan de `String` a `Fields` (datos con nombre, tipo y valor).
  Las magnitudes monetarias van en céntimos y el margen en puntos básicos.
- La demo se divide en funciones (`profitability_trace`, `print_summary`, `print_revenue_lookup`) y añade
  una consulta tipada de un argumento con `Option` + `match`.
