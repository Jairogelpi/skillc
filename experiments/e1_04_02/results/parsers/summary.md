# E1.04.02.02 — Evaluación de parsers (resultados)

Generado por `experiments/e1_04_02/evaluate_parsers.py` (vía `run_parsers.ps1`).

## 1. tree-sitter-bash sobre el corpus

**Recuperable** = procedencia registrada, reconstruida o probable (se excluyen los títulos con pérdida que el parser confirma como multilínea). *Fallo silencioso* = bytes del comando que ningún nodo cubre sin que el árbol marque error.

| Fuente · harness | Recuperables | Con error | Fallo silencioso | …de ellos: `-` antes de redirección (restaurado) | Árbol limpio | Correcto tras normalizar | Parse p50/p95/máx | Extracción p50/p95/máx |
| :--- | --: | --: | --: | --: | --: | --: | --: | --: |
| pilot_e1_04_01 · claude-code | 5 | 0 (0.0 %) | 0 (0.0 %) | 0 | 100.0 % | 100.0 % | 130 / 134 / 134 µs | 122 / 478 / 478 µs |
| skillsbench_v2 · codex | 424 | 0 (0.0 %) | 208 (49.1 %) | 208 | 50.9 % | 100.0 % | 73 / 380 / 1392 µs | 53 / 196 / 2215 µs |
| skillsbench_v2 · gemini-cli | 831 | 0 (0.0 %) | 6 (0.7 %) | 6 | 99.3 % | 100.0 % | 77 / 311 / 1337 µs | 60 / 170 / 1442 µs |
| skillsbench_v2 · openhands | 881 | 2 (0.2 %) | 276 (31.3 %) | 276 | 68.4 % | 99.8 % | 96 / 401 / 1309 µs | 72 / 242 / 2519 µs |

Revisión de la heurística de d41c444: de 65 títulos 'con pérdida', el parser muestra que **1** no contienen heredoc ni errores (eran de una línea; `<<` estaba dentro de comillas) y se reclasifican como *probables*.

### Construcciones (comandos recuperables de todas las fuentes)

| Construcción (nodo) | Comandos que la contienen | De ellos con error o fallo silencioso no explicado |
| :--- | --: | --: |
| `heredoc_redirect` | 893 (41.7 %) | 0 (0.0 %) |
| `file_redirect` | 509 (23.8 %) | 2 (0.4 %) |
| `herestring_redirect` | 0 (0.0 %) | 0 (—) |
| `pipeline` | 266 (12.4 %) | 1 (0.4 %) |
| `list` | 463 (21.6 %) | 2 (0.4 %) |
| `command_substitution` | 26 (1.2 %) | 0 (0.0 %) |
| `process_substitution` | 0 (0.0 %) | 0 (—) |
| `subshell` | 0 (0.0 %) | 0 (—) |
| `compound_statement` | 1 (0.0 %) | 0 (0.0 %) |
| `for_statement` | 46 (2.1 %) | 2 (4.3 %) |
| `while_statement` | 4 (0.2 %) | 0 (0.0 %) |
| `if_statement` | 8 (0.4 %) | 1 (12.5 %) |
| `case_statement` | 3 (0.1 %) | 0 (0.0 %) |
| `function_definition` | 0 (0.0 %) | 0 (—) |
| `variable_assignment` | 12 (0.6 %) | 0 (0.0 %) |
| `test_command` | 7 (0.3 %) | 0 (0.0 %) |
| `arithmetic_expansion` | 0 (0.0 %) | 0 (—) |
| `ansi_c_string` | 4 (0.2 %) | 0 (0.0 %) |
| `negated_command` | 0 (0.0 %) | 0 (—) |
| `c_style_for_statement` | 0 (0.0 %) | 0 (—) |

Comandos simples extraídos: **4042**. Nombre de programa estático: 100.0 %; argv completamente estático: 97.0 %. Redirecciones reasignadas al último comando de una lista/tubería: 174. Tokens no cubiertos más frecuentes: `-` ×491.

**Precedencia mal agrupada** (una `list` como hija directa de una `pipeline`: tree-sitter lee `a && b 2>&1 | c` como `(a && b 2>&1) | c`): **60** invocaciones (2.8 %). Ni `has_error` ni la cobertura lo detectan. **Teclas, no comandos** (`C-c` = Ctrl-C de OpenHands): 21.

## 2. Payloads (código de otro lenguaje dentro de los comandos)

| Tipo | Lenguaje | Total | Registrado | Reconstruido | Probable | Ausente | Dinámico |
| :--- | :--- | --: | --: | --: | --: | --: | --: |
| `stdin_heredoc` | python | 574 | 208 | 366 | 0 | 0 | 0 |
| `inline_c` | python | 550 | 380 | 107 | 58 | 5 | 0 |
| `script_ref` | python | 429 | 0 | 0 | 331 | 98 | 0 |
| `file_write` | python | 318 | 310 | 8 | 0 | 0 | 0 |
| `stdin_pipe` | python | 54 | 0 | 0 | 0 | 54 | 0 |
| `module_ref` | python | 45 | 0 | 0 | 0 | 45 | 0 |
| `file_write` | bash | 2 | 2 | 0 | 0 | 0 | 0 |

Referencias a scripts Python: 429; con contenido enlazable a un `cat > x.py` previo del mismo trial: **331** (77.2 %). El resto ejecuta código que la traza no conserva.

**Evidencia para H7** (programas generados por el agente): 284 scripts Python escritos con `cat > x.py` en 35 trials; ejecutados al menos una vez: 282; ejecutados 2 o más veces en el mismo trial: **35**; reescritos 2 o más veces: **28** (máximo de ejecuciones de un script: 5). Solo cuenta escrituras por shell; las hechas con herramientas de edición no se ven aquí.

## 3. Frontends de Python (payloads con contenido disponible)

Referencia: CPython `ast` con `feature_version=(3, 12)` (SkillsBench usa Python 3.12). n = 1437.

| Frontend | Parsea | Coincide con CPython 3.12 | Estructura igual* | Latencia p50/p95/máx |
| :--- | --: | --: | --: | --: |
| CPython ast 3.12 | 1431 (99.6 %) | — | — | 388 / 2892 / 14819 µs |
| CPython ast nativo (3.14) | 1431 (99.6 %) | — | — | — |
| rustpython-parser 0.4 | 1431 (99.6 %) | 100.0 % | 1431/1431 | 478 / 5900 / 17899 µs |
| ruff_python_parser 0.0.23 | 1431 (99.6 %) | 100.0 % | 1431/1431 | 107 / 718 / 11782 µs |
| ruff, objetivo 3.12 | 1431 (99.6 %) | 100.0 % | — | — |

\* Mismo número de sentencias de nivel superior y mismos módulos importados que CPython, entre los payloads que los tres parsean.

Latencias de rustpython y ruff medidas en Linux (Docker sobre WSL2, compilación release); CPython en Windows (proceso de Python 3.14).

**Windows GNU nativo** (n = 1437): mismos resultados que en Linux en 1437/1437; latencia p50/p95/máx rustpython 171 / 1333 / 6921 µs, ruff 37 / 312 / 1817 µs.

**Contraste con la ejecución real** (payloads ejecutados con salida registrada): ¿parsea CPython ⇔ la salida no contiene `SyntaxError`?

| | Salida sin SyntaxError | Salida con SyntaxError |
| :--- | --: | --: |
| CPython parsea | 729 | 1 |
| CPython no parsea | 2 | 0 |

Payloads que CPython no parsea (todos; la causa se analiza en el informe):

| Payload | Harness | Procedencia | Tipo | Estado de la llamada | SyntaxError en la salida | Error de CPython |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `c548:p0` | codex | recorded | inline_c | failed | None | SyntaxError: unexpected character after line continuation character (< |
| `c552:p0` | codex | recorded | inline_c | failed | None | SyntaxError: unexpected character after line continuation character (< |
| `c556:p0` | codex | recorded | inline_c | failed | None | SyntaxError: unexpected character after line continuation character (< |
| `c669:p0` | codex | recorded | inline_c | failed | None | SyntaxError: unexpected character after line continuation character (< |
| `c2025:p0` | openhands | probable | inline_c | completed | False | IndentationError: unexpected indent (<unknown>, line 1) |
| `c2078:p0` | openhands | probable | inline_c | completed | False | IndentationError: unexpected indent (<unknown>, line 1) |

## 4. Codex en Windows: capa externa y PowerShell

Capa externa (n = 67): `shlex::split` produce `[powershell.exe, (-NoProfile), -Command, script]` en **67/67**. Ida y vuelta exacta `try_join(split(x)) == x`: shlex 1.3 **67/67**, shlex 2.0 **67/67** (split idéntico en ambas: 67/67).

| Parser | Scripts | Con error | Fallo silencioso | Latencia p50/p95/máx |
| :--- | --: | --: | --: | --: |
| Oficial (`Parser.ParseInput`, Windows PowerShell 5.1.26100.9818) | 67 | 0 | — (referencia) | 203 / 410 / 2797 µs |
| tree-sitter-powershell 0.26.6 | 67 | 0 | 0 | 49 / 162 / 921 µs |

Secuencia de nombres de comando idéntica entre ambos: **67/67**. Nombres de comando dinámicos: 0. Llamadas estáticas a .NET (`[Tipo]::Metodo`, efectos que no pasan por cmdlets): 4. Comandos más frecuentes (parser oficial): `rg` 45, `Get-Content` 14, `git` 13, `Select-Object` 5, `Get-ChildItem` 4, `Get-Item` 3, `cargo` 3, `Resolve-Path` 2, `Get-Location` 2, `ForEach-Object` 1.


### Sondas de dialecto (sintéticas, fuera de las métricas del corpus)

| Sonda Python | Válida desde | CPython 3.12 | CPython 3.14 | rustpython 0.4 | ruff (sintaxis) | ruff objetivo 3.12 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `py38-walrus` | 3.8 | acepta | acepta | acepta | acepta | acepta |
| `py310-match` | 3.10 | acepta | acepta | acepta | acepta | acepta |
| `py311-except-star` | 3.11 | acepta | acepta | acepta | acepta | acepta |
| `py312-fstring-nested-quotes` | 3.12 | acepta | acepta | rechaza | acepta | acepta |
| `py312-type-alias` | 3.12 | acepta | acepta | acepta | acepta | acepta |
| `py312-generic-function` | 3.12 | acepta | acepta | acepta | acepta | acepta |
| `py313-type-param-default` | 3.13 | rechaza | acepta | rechaza | acepta | rechaza |
| `py314-except-no-parens` | 3.14 | rechaza | acepta | rechaza | acepta | rechaza |
| `py314-template-string` | 3.14 | rechaza | acepta | rechaza | acepta | rechaza |
| `py2-print-statement` | never (Python 2) | rechaza | rechaza | rechaza | rechaza | rechaza |

| Sonda PowerShell | Válida desde | Oficial 5.1 | tree-sitter-powershell | Comandos (oficial) |
| :--- | :--- | :--- | :--- | :--- |
| `ps-cmdlet-pipeline` | 5.1 | acepta | acepta | ['Get-ChildItem', 'Where-Object'] |
| `ps-dynamic-command-name` | 5.1 | acepta | acepta | [None] |
| `ps-invoke-expression-parsed-only` | 5.1 | acepta | acepta | ['Invoke-Expression'] |
| `ps-static-dotnet-write` | 5.1 | acepta | acepta | [] · .NET: ["[System.IO.File]::WriteAllText('x.txt', 'y')"] |
| `ps7-pipeline-chain` | 7.0 | rechaza | acepta | ['git', 'echo'] |
| `ps7-ternary` | 7.0 | rechaza | rechaza | ['?'] |
| `ps7-null-coalescing` | 7.0 | rechaza | rechaza | ['??'] |

## 5. Fixtures (comandos reales con resultado esperado escrito a mano)

| Fixture | Resultado | Detalle |
| :--- | :--- | :--- |
| B01-python-dash-heredoc | ✔ | commands=✔, heredocs=✔, payloads=✔ |
| B02-list-then-heredoc | ✔ | commands=✔, heredocs=✔, payloads=✔ |
| B03-write-then-run-script | ✔ | commands=✔, heredocs=✔, redirects=✔, payloads=✔ |
| B04-python-c-single-quotes | ✔ | commands=✔, payloads=✔ |
| B05-python-c-backslash-preserved | ✔ | commands=✔, payloads=✔ |
| B06-loop-substitution-pipeline | ✔ | commands=✔, payloads=✔ |
| B07-dynamic-program-name | ✔ | commands=✔, redirects=✔, payloads=✔ |
| B08-python-inside-substitution | ✔ | commands=✔, payloads=✔ |
| B09-find-exec-nested-shell | ✘ | commands=✔, payloads=✘ |
| B10-pipeline-merge-stderr | ✔ | commands=✔, redirects=✔, payloads=✔ |
| B11-substitution-pipeline-as-argument | ✔ | commands=✔, payloads=✔ |
| B12-git-bash-loop | ✔ | commands=✔, payloads=✔ |
| B13-regex-alternation-in-quotes | ✔ | commands=✔, payloads=✔ |
| B14-lessthan-inside-quotes-single-line | ✔ | commands=✔, heredocs=✔, payloads=✔ |
| B16-python-c-multiline-double-quotes | ✔ | commands=✔, payloads=✔ |
| B17-list-precedence-with-redirect | ✘ | commands=✔, redirects=✔, pipeline_members=✘, payloads=✔ |
| B15-flattened-heredoc-unrecoverable | ✔ | parser_flags_it=✔ |
| P01-simple | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P02-glob-negation-nested-quotes | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P03-rg-cargo-test-false-positive | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P04-sequence-and-pipeline | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P05-script-with-loop-and-format | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P06-multiline-script | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P07-regex-alternation-not-commands | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |
| P08-regex-with-quote-and-caret | ✔ | argv=✔, roundtrip=✔, official_commands=✔, ts_commands=✔ |

## 6. Revisión manual estratificada

n = 56 (semilla 20261209; hasta 3 por estrato harness × categoría, más 10 scripts PowerShell). Veredictos: correct 43, correct_after_normalization 11, partial 1, incorrect 1. Detalle en `review/manual_review.json`.

| Categoría | correct | correct_after_normalization | incorrect | partial |
| :--- | --: | --: | --: | --: |
| compound | 11 | 0 | 0 | 1 |
| heredoc | 4 | 2 | 0 | 0 |
| powershell | 10 | 0 | 0 | 0 |
| problem | 0 | 9 | 0 | 0 |
| python_c | 9 | 0 | 0 | 0 |
| simple | 9 | 0 | 1 | 0 |

