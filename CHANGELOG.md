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
