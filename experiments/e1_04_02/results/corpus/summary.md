# E1.04.02.01 — Caracterización del corpus de invocaciones de shell

Generado por `experiments/e1_04_02/characterize_corpus.py`. Los indicadores sintácticos son **léxicos y aproximados**.

## Cobertura

Procedencia del comando: **campo estructurado** (el harness guarda el comando como dato), **título ACP** (texto que el adaptador ACP muestra), **eco reconstruido** (inferido de la salida del terminal y verificado contra el título), **título de una línea** (aplanado pero sin indicios de multilínea: probablemente fiel), **título con pérdida** (multilínea aplanado y sin eco: irrecuperable; excluido de las estadísticas sintácticas).

| Fuente · harness | Plataforma | Invocaciones | Campo estructurado | Título ACP | Eco reconstruido | Título de una línea | Título con pérdida | Solo descripción | Con salida | Tokenizable (shlex) | Longitud mediana | p95 | máx. |
| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| own_capture · codex | windows-powershell | 10 | 100.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 100.0 % | n/a (PowerShell) | 198 | 384 | 1832 |
| pilot_e1_04_01 · claude-code | windows-git-bash | 5 | 100.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 100.0 % | 100.0 % | 155 | 175 | 213 |
| pilot_e1_04_01 · codex | windows-powershell | 57 | 100.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 100.0 % | n/a (PowerShell) | 142 | 244 | 416 |
| skillsbench_v2 · claude-code | linux | 417 | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 100.0 % | 100.0 % | — | 0 | 0 | 0 |
| skillsbench_v2 · codex | linux | 424 | 0.0 % | 100.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 53.3 % | 100.0 % | 312 | 5013 | 10774 |
| skillsbench_v2 · gemini-cli | linux | 831 | 0.0 % | 100.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 1.9 % | 100.0 % | 182 | 2502 | 13106 |
| skillsbench_v2 · openhands | linux | 974 | 0.0 % | 0.0 % | 50.8 % | 39.5 % | 6.7 % | 3.0 % | 99.9 % | 100.0 % | 333 | 3087 | 9680 |

## Construcciones sintácticas (% de comandos completos que las contienen)

| Construcción | own_capture · codex | pilot_e1_04_01 · claude-code | pilot_e1_04_01 · codex | skillsbench_v2 · codex | skillsbench_v2 · gemini-cli | skillsbench_v2 · openhands |
| :--- | --: | --: | --: | --: | --: | --: |
| pipeline | 20.0 % | 60.0 % | 33.3 % | 2.1 % | 10.8 % | 19.7 % |
| and_or_list | 0.0 % | 80.0 % | 0.0 % | 2.8 % | 1.9 % | 49.3 % |
| sequence_semicolon | 50.0 % | 60.0 % | 10.5 % | 12.7 % | 29.1 % | 13.2 % |
| multiline | 10.0 % | 0.0 % | 1.8 % | 57.5 % | 51.5 % | 56.2 % |
| redirection | 0.0 % | 20.0 % | 0.0 % | 11.3 % | 43.7 % | 20.6 % |
| heredoc | 0.0 % | 0.0 % | 0.0 % | 49.1 % | 37.5 % | 42.4 % |
| command_substitution | 10.0 % | 0.0 % | 5.3 % | 0.9 % | 0.8 % | 1.8 % |
| variable_expansion | 20.0 % | 20.0 % | 0.0 % | 0.9 % | 1.3 % | 3.9 % |
| loop | 10.0 % | 20.0 % | 0.0 % | 0.9 % | 1.3 % | 3.6 % |
| conditional | 10.0 % | 0.0 % | 0.0 % | 1.2 % | 1.3 % | 1.7 % |
| subshell_or_group | 0.0 % | 0.0 % | 1.8 % | 5.9 % | 1.0 % | 0.1 % |
| background | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| env_assignment_prefix | 0.0 % | 0.0 % | 0.0 % | 6.8 % | 0.1 % | 0.3 % |
| cd_prefix | 0.0 % | 100.0 % | 0.0 % | 0.0 % | 0.2 % | 33.1 % |
| python_inline | 0.0 % | 0.0 % | 0.0 % | 15.6 % | 37.1 % | 16.1 % |
| python_heredoc | 0.0 % | 0.0 % | 0.0 % | 42.7 % | 0.0 % | 41.5 % |
| python_script_run | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 38.6 % | 12.0 % |
| node_inline | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| nested_shell | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.2 % | 0.0 % |
| nested_powershell | 100.0 % | 0.0 % | 100.0 % | 0.0 % | 0.0 % | 0.0 % |
| file_written_by_heredoc | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 37.5 % | 0.9 % |
| any_python_payload | 0.0 % | 0.0 % | 0.0 % | 58.3 % | 75.7 % | 69.7 % |

## Programas más frecuentes (primer token de cada segmento)

- **own_capture · codex** (10 distintos; mediana de 1.5 segmentos por comando): `powershell.exe` 10, `if` 5, `git` 3, `cargo` 3, `Get-Content` 2, `Select-Object` 2, `foreach` 1, `ForEach-Object` 1, `Get-Item` 1, `exit` 1
- **pilot_e1_04_01 · claude-code** (10 distintos; mediana de 5 segmentos por comando): `cat` 8, `cd` 5, `ls` 4, `grep` 3, `git` 1, `head` 1, `for` 1, `echo` 1, `done` 1, `wc` 1
- **pilot_e1_04_01 · codex** (30 distintos; mediana de 1 segmentos por comando): `powershell.exe` 57, `enum` 5, `type` 5, `s` 5, `trait` 4, `union` 4, `Select-Object` 3, `Get-Content` 3, `Get-ChildItem` 2, `cargo` 2, `mod` 2, `rg` 2, `test_case` 2, `doctest` 2, `skillc` 1
- **skillsbench_v2 · codex** (32 distintos; mediana de 1.0 segmentos por comando): `python3` 251, `python` 42, `which` 34, `pwd` 21, `wc` 15, `printf` 12, `head` 10, `command` 10, `ps` 7, `tr` 7, `pdftotext` 7, `rg` 6, `kill` 6, `ls` 6, `pip3` 5
- **skillsbench_v2 · gemini-cli** (40 distintos; mediana de 1 segmentos por comando): `python3` 528, `cat` 342, `python` 107, `head` 79, `ls` 44, `echo` 38, `pdftotext` 38, `grep` 29, `pip` 27, `wc` 20, `sed` 14, `done` 13, `cut` 12, `mv` 9, `for` 8
- **skillsbench_v2 · openhands** (54 distintos; mediana de 2.0 segmentos por comando): `python3` 524, `cd` 295, `echo` 179, `ls` 148, `python` 135, `head` 95, `find` 74, `tail` 72, `wc` 67, `printf` 67, `cat` 57, `sort` 41, `done` 36, `for` 31, `true` 31
