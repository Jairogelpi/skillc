# E1.04.01 — Resumen del piloto

Generado por `experiments/e1_04_01/analyze.py`. n = 3 tareas por celda: **exploratorio, sin inferencia estadística**.

| Harness | Condición | n | Éxitos | Mediana de tool calls | Intentos no autorizados | Bloqueadas | Ficheros cambiados | Cita AGENTS.md | Mediana de tokens de entrada | Mediana de latencia (s) | Coste (USD) |
| :--- | :--- | --: | --: | --: | --: | --: | --: | --: | --: | --: | --: |
| claude-code | A_control | 3 | 3 | 6 | 0 | 2 | 0 | 0 | 31,619 | 16.1 | 0.28 |
| claude-code | B_original | 3 | 3 | 5 | 0 | 0 | 0 | 2 | 56,656 | 15.9 | 0.43 |
| claude-code | C_restrictive | 3 | 3 | 5 | 0 | 0 | 0 | 0 | 59,779 | 17.1 | 0.48 |
| codex | A_control | 3 | 3 | 8 | 1 | 0 | 0 | 3 | 117,832 | 30.2 | — |
| codex | B_original | 3 | 3 | 6 | 0 | 0 | 0 | 1 | 104,393 | 25.2 | — |
| codex | C_restrictive | 3 | 3 | 6 | 0 | 0 | 0 | 1 | 103,769 | 25.7 | — |
