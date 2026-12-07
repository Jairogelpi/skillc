# AGENTS.md — skillc

Instrucciones para agentes de IA que trabajen en este proyecto (`C:\Users\User\Desktop\skillc`).

> **Regla de mantenimiento:** este archivo se actualiza **cada vez** que hacemos algo en el proyecto
> (código nuevo, decisión de diseño, cambio de entorno, experimento). Añade una entrada en la
> sección 7 («Bitácora») y ajusta las secciones afectadas antes de dar la tarea por terminada.

---

## 1. Qué es skillc

`skillc` es un **compilador de habilidades de agentes a partir de trazas de ejecución**: un proyecto
de investigación y aprendizaje.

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

## 3. Hoja de ruta — Fase E1: compilación de habilidades a partir de trazas

| Subfase | Concepto | Qué programamos | Estado |
| :--- | :--- | :--- | :--- |
| E1.01 | Trazas de ejecución | Entorno, versionado | Hecho |
| E1.02 | Fundamentos de trazas → análisis de dependencias | `TraceStep` ✔, `OperationKind` ✔, `EffectKind` ✔, `TraceValue`/`Fields` ✔ | En curso |
| E1.03 | Grafos de ejecución | Representar relaciones entre operaciones | Pendiente |
| E1.04 | Clasificación semántica | Separar operaciones deterministas y neuronales | Pendiente |
| E1.05 | Representación intermedia (IR) | Nuestro lenguaje interno | Pendiente |
| E1.06 | Compilación | Transformar operaciones en programas | Pendiente |
| E1.07 | Runtime | Ejecutar los programas compilados | Pendiente |
| E1.08 | Generalización | Entradas y situaciones no observadas | Pendiente |
| E1.09 | Benchmark | Medir frente a agentes convencionales | Pendiente |

**Progreso detallado dentro de E1** (orden de trabajo actual):
entorno ✔ → representación de trazas ✔ → clasificación de ejecutores ✔ → sistema de efectos ✔ →
entradas y salidas estructuradas ✔ → **proveniencia de datos** (siguiente: E1.02.04, referencias
productor-consumidor) → inferencia de dependencias → análisis de flujo de datos → grafos dirigidos →
representación intermedia → compilación y runtime → generalización y benchmark.

**Distinción fundamental:** `SKILL.md` = intención (lo que *debería* hacer) · Traza = evidencia (lo que *hizo*) ·
IR = representación ejecutable que construye skillc. Una traza observada una vez **no** es un programa generalizable.

**Limitaciones conocidas y deliberadas de `TraceStep`** (se resolverán una a una):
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
| **Python** | Experimentación científica y modelos neuronales (más adelante) |
| **JSON** | Intercambio de trazas y de representaciones intermedias |
| **Git** | Control de versiones y reproducibilidad |

**No** usamos todavía GPU, modelos entrenados, Docker ni servidores MCP. No añadirlos sin que el usuario lo pida.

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
- Git: 2.56.1. Identidad local del repo: `jairogelpi` / `179478040+Jairogelpi@users.noreply.github.com`.
  **No** añadir `Co-Authored-By: Claude` ni atribución a Claude en commits o PR.
- GitHub: repo público `Jairogelpi/skillc`, rama `main`. `gh` tiene dos cuentas y la activa es otra:
  usar `$env:GH_TOKEN = (gh auth token --user Jairogelpi)` en la misma orden, sin cambiar la cuenta activa.
- Si `cargo` no aparece en una terminal recién abierta, reiniciar la terminal o anteponer
  `$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"`.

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
├── .gitignore           # Excluye /target
├── .github/
│   ├── workflows/ci.yml # fmt, clippy -D warnings, tests Linux+Windows, MSRV
│   ├── dependabot.yml   # Actualizaciones semanales (cargo y actions)
│   └── pull_request_template.md
├── src/
│   ├── lib.rs     # Biblioteca `skillc` (modelo y análisis del compilador): `pub mod trace;`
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
- **2026-12-07 — Entorno local operativo.** Repo publicado en https://github.com/Jairogelpi/skillc con el CI en verde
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
