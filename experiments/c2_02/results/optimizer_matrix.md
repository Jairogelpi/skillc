# C2.02.05.04 — Decisiones del optimizador real en Rust (`skillc-optimize`)

## 1. `organize-messy-files` (perfiles reales en `dev`, `z = 1,96`, `U_extract` empírico 103/103 + `U_classify` + `U_apply` determinista)

| Coste etiquetado sup. | Red | $Q_{\min}$ | $N$ | Estrategia elegida (`u_classify`) | Coste total (USD) | $Q_{\text{low}}$ global |
| --: | :---: | --: | --: | :--- | --: | --: |
| $0.00 | Sí | 0.85 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.85 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.88 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.88 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.88 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | Sí | 0.90 | 10 | `ABSTAIN` | — | — |
| $0.00 | Sí | 0.90 | 1000 | `ABSTAIN` | — | — |
| $0.00 | Sí | 0.90 | 10000 | `ABSTAIN` | — | — |
| $0.00 | No | 0.85 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.85 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.85 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.88 | 10 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.88 | 1000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.88 | 10000 | `X2a_tfidf_logreg_cv` | 0.0000 | 89.5 % |
| $0.00 | No | 0.90 | 10 | `ABSTAIN` | — | — |
| $0.00 | No | 0.90 | 1000 | `ABSTAIN` | — | — |
| $0.00 | No | 0.90 | 10000 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.85 | 10 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | Sí | 0.85 | 1000 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | Sí | 0.85 | 10000 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | Sí | 0.88 | 10 | `X3_haiku_4_5` | 0.0145 | 89.5 % |
| $2.00 | Sí | 0.88 | 1000 | `X3_haiku_4_5` | 1.4490 | 89.5 % |
| $2.00 | Sí | 0.88 | 10000 | `X2a_tfidf_logreg_cv` | 2.0000 | 89.5 % |
| $2.00 | Sí | 0.90 | 10 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.90 | 1000 | `ABSTAIN` | — | — |
| $2.00 | Sí | 0.90 | 10000 | `ABSTAIN` | — | — |
| $2.00 | No | 0.85 | 10 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | No | 0.85 | 1000 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | No | 0.85 | 10000 | `X1_rules` | 0.0000 | 86.3 % |
| $2.00 | No | 0.88 | 10 | `X2a_tfidf_logreg_cv` | 2.0000 | 89.5 % |
| $2.00 | No | 0.88 | 1000 | `X2a_tfidf_logreg_cv` | 2.0000 | 89.5 % |
| $2.00 | No | 0.88 | 10000 | `X2a_tfidf_logreg_cv` | 2.0000 | 89.5 % |
| $2.00 | No | 0.90 | 10 | `ABSTAIN` | — | — |
| $2.00 | No | 0.90 | 1000 | `ABSTAIN` | — | — |
| $2.00 | No | 0.90 | 10000 | `ABSTAIN` | — | — |

## 2. Control determinista `energy-market-pricing` (perfiles reales de E1.C1.08)

| $Q_{\min}$ | $N$ | Estrategia elegida (`u_solve`) | Coste total (USD) | $Q_{\text{low}}$ |
| --: | --: | :--- | --: | --: |
| 0.70 | 1 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.70 | 10 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.70 | 1000 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.85 | 1 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.85 | 10 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.85 | 1000 | `B2_generated_code` | 0.1900 | 88.6 % |
| 0.95 | 1 | `ABSTAIN` | — | — |
| 0.95 | 10 | `ABSTAIN` | — | — |
| 0.95 | 1000 | `ABSTAIN` | — | — |
