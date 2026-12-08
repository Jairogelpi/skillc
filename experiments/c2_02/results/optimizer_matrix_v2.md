# C2.02.06 (pre-holdout) — Matriz corregida v2 (`skillc-optimize`)

- `U_extract` sobre `dev` únicamente (52/52 → Wilson 93,1 %); cota global máxima con `U_classify` (52/52): **86,2 %**.
- `B2_gen_1` latencia real por doc en `dev`: p50 = 851.11 ms, p95 = 985.93 ms.

## 1. `organize-messy-files` (escenarios clave)

| Prep. sup. (USD) | Red | $Q_{\min}$ | $N$ | Estrategia elegida | Coste (USD) | $Q_{\text{low}}$ |
| --: | :---: | --: | --: | :--- | --: | --: |
| $0.00 | Sí | 0.80 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.80 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.80 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.85 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.85 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | Sí | 0.88 | 10 | `ABSTAIN` | — | — |
| $0.00 | Sí | 0.88 | 1000 | `ABSTAIN` | — | — |
| $0.00 | Sí | 0.88 | 10000 | `ABSTAIN` | — | — |
| $0.00 | No | 0.80 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.80 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.80 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.85 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.85 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 86.2 % |
| $0.00 | No | 0.88 | 10 | `ABSTAIN` | — | — |
| $0.00 | No | 0.88 | 1000 | `ABSTAIN` | — | — |
| $0.00 | No | 0.88 | 10000 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.80 | 10 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | Sí | 0.80 | 1000 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | Sí | 0.80 | 10000 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | Sí | 0.85 | 10 | `X3_haiku_4_5` | 0.0145 | 86.2 % |
| $2.00 | Sí | 0.85 | 1000 | `X3_haiku_4_5` | 1.4490 | 86.2 % |
| $2.00 | Sí | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 2.0000 | 86.2 % |
| $2.00 | Sí | 0.88 | 10 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.88 | 1000 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.88 | 10000 | `ABSTAIN` | — | — |
| $2.00 | No | 0.80 | 10 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | No | 0.80 | 1000 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | No | 0.80 | 10000 | `X1_rules` | 0.0000 | 83.0 % |
| $2.00 | No | 0.85 | 10 | `X2a_tfidf_logreg_cv` | 2.0000 | 86.2 % |
| $2.00 | No | 0.85 | 1000 | `X2a_tfidf_logreg_cv` | 2.0000 | 86.2 % |
| $2.00 | No | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 2.0000 | 86.2 % |
| $2.00 | No | 0.88 | 10 | `ABSTAIN` | — | — |
| $2.00 | No | 0.88 | 1000 | `ABSTAIN` | — | — |
| $2.00 | No | 0.88 | 10000 | `ABSTAIN` | — | — |

## 2. Control determinista `energy-market-pricing` (corregido: n = 10 casos tanto para B2 como para C1)

| $Q_{\min}$ | $N$ | Estrategia elegida | Coste (USD) | $Q_{\text{low}}$ |
| --: | --: | :--- | --: | --: |
| 0.70 | 1 | `C1_compiled_from_traces` | 0.0000 | 72.2 % |
| 0.70 | 10 | `C1_compiled_from_traces` | 0.0000 | 72.2 % |
| 0.70 | 1000 | `C1_compiled_from_traces` | 0.0000 | 72.2 % |
| 0.85 | 1 | `ABSTAIN` | — | — |
| 0.85 | 10 | `ABSTAIN` | — | — |
| 0.85 | 1000 | `ABSTAIN` | — | — |
