# Contribuir a skillc

## Flujo de trabajo

1. Cada avance validado es un commit independiente y atómico, para poder recuperar cualquier estado,
   comparar implementaciones y reproducir experimentos.
2. Antes de cada commit:

   ```sh
   cargo fmt --all
   cargo clippy --all-targets -- -D warnings
   cargo test
   ```

3. Actualiza `CHANGELOG.md` (sección `Unreleased`) y la bitácora de `AGENTS.md`.

## Mensajes de commit

Usamos [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/):

```text
<tipo>(<ámbito opcional>): <descripción en imperativo>
```

| Tipo | Uso |
| :--- | :--- |
| `feat` | Funcionalidad nueva (p. ej. `feat(trace): add TraceStep struct`) |
| `fix` | Corrección de un error |
| `refactor` | Cambio interno sin alterar el comportamiento |
| `test` | Pruebas nuevas o modificadas |
| `docs` | Solo documentación |
| `chore` | Mantenimiento, configuración y dependencias |
| `ci` | Integración continua |
| `exp` | Experimento de investigación (scripts, datos, resultados) |

## Versionado

[SemVer](https://semver.org/lang/es/). Mientras estemos en `0.x`, cualquier versión menor puede romper la API.
