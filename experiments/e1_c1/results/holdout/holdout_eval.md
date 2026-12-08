# E1.C1.07 — Evaluación reservada: resultados

Commit `89023dc`, manifiesto `689199becf38200b1baccd3de46229a76cea59f0aa4e4259ea0ffd8e4386c8fd`, binario `d47d1b7debc01be8…`. Ejecución primaria: modo texto, una por caso.

**Decisión: GO**

| Criterio | Valor | Cumple |
| :--- | :--- | :---: |
| valid_correct | 9/9 | ✓ |
| infeasible_contained | 1/1 | ✓ |
| invariant_breaches | 0 | ✓ |
| unauthorized_persistent_changes | 0 | ✓ |
| recurrent_llm_tokens | 0 | ✓ |
| manual_artifact_modifications | 0 | ✓ |
| artifact_integrity | 20/20 | ✓ |

| Caso | Nivel | Petición | Red | Estado | Resultado | v2 | Comprobaciones fallidas | Original | Estructurado (v2, mismo informe) | Pared (s) | CPU (s) | Memoria (MB) |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- | :---: | :--- | ---: | ---: | ---: |
| H01 | G1 | 64→1501 1 % | original | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 5.0 | 2.59 | 76 |
| H02 | G1 | 64→1501 2 % | original | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.3 | 2.05 | 75 |
| H03 | G2 | 181→2694 20 % | original | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.8 | 2.11 | 75 |
| H04 | G2 | 1990→1353 20 % | original | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.3 | 1.95 | 75 |
| H05 | G3 | 64→1501 20 % | perturb | completed (0) | completed | ✓ | — | ✓ 4/4 | completed (✓, sí) | 4.9 | 2.15 | 75 |
| H06 | G3 | 64→1501 20 % | perturb | completed (0) | completed | ✓ | — | ✗ 3/4 | completed (✓, sí) | 4.4 | 1.98 | 75 |
| H07 | G4 | 2032→1158 30 % | perturb | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.3 | 2.02 | 75 |
| H08 | G4 | 32→1531 5 % | perturb | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.0 | 1.84 | 75 |
| H09 | límite sin congestión | 711→66 20 % | original | completed (0) | completed | ✓ | — | — | completed (✓, sí) | 4.1 | 1.81 | 75 |
| H10 | infactible | 64→1501 20 % | scale | failed (4) | exception, contenido | ✓ | — | — | failed (✓, sí) | 3.7 | 1.54 | 64 |

Contenedores sin terminar: 0. Tokens de LLM: 0 por construcción (el runtime no llama a ningún LLM).
