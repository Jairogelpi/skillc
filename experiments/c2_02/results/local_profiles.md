# C2.02.05.02 — Perfiles locales medidos sobre `dev` (52 documentos, 0 USD)

| Ejecutor | Clase | Aciertos (dev) | Exactitud | Wilson (z=1,96) | Wilson (z=1,645) | Build (ms) | p50 (ms) | p95 (ms) |
| :--- | :--- | --: | --: | --: | --: | --: | --: | --: |
| `X1_rules` | `x1_code` | 51/52 | 98.1 % | 89.9 % | 91.8 % | 0.0 | 19.85 | 27.77 |
| `X2a_tfidf_zeroshot` | `x2_local_model` | 51/52 | 98.1 % | 89.9 % | 91.8 % | 710.5 | 1.22 | 3.03 |
| `X2a_tfidf_logreg_cv` | `x2_local_model` | 52/52 | 100.0 % | 93.1 % | 95.0 % | 332.1 | 5.29 | 7.79 |
| `X2b_lsa_embed_cv` | `x2_local_model` | 52/52 | 100.0 % | 93.1 % | 95.0 % | 439.0 | 8.35 | 12.12 |

## Barrido de guarda candidata (tasa de escalado y calidad directa en `dev`)

### `X1_rules`
| τ | Escalados | Tasa escalado | Directos correctos | Calidad directa | Wilson directo (z=1,96) |
| --: | --: | --: | --: | --: | --: |
| 0.30 | 1/52 | 1.9 % | 50/51 | 98.0 % | 89.7 % |
| 0.50 | 1/52 | 1.9 % | 50/51 | 98.0 % | 89.7 % |
| 0.70 | 1/52 | 1.9 % | 50/51 | 98.0 % | 89.7 % |

### `X2a_tfidf_zeroshot`
| τ | Escalados | Tasa escalado | Directos correctos | Calidad directa | Wilson directo (z=1,96) |
| --: | --: | --: | --: | --: | --: |
| 0.02 | 2/52 | 3.9 % | 50/50 | 100.0 % | 92.9 % |
| 0.05 | 8/52 | 15.4 % | 44/44 | 100.0 % | 92.0 % |
| 0.10 | 17/52 | 32.7 % | 35/35 | 100.0 % | 90.1 % |

### `X2a_tfidf_logreg_cv`
| τ | Escalados | Tasa escalado | Directos correctos | Calidad directa | Wilson directo (z=1,96) |
| --: | --: | --: | --: | --: | --: |
| 0.10 | 1/52 | 1.9 % | 51/51 | 100.0 % | 93.0 % |
| 0.20 | 6/52 | 11.5 % | 46/46 | 100.0 % | 92.3 % |
| 0.30 | 17/52 | 32.7 % | 35/35 | 100.0 % | 90.1 % |

### `X2b_lsa_embed_cv`
| τ | Escalados | Tasa escalado | Directos correctos | Calidad directa | Wilson directo (z=1,96) |
| --: | --: | --: | --: | --: | --: |
| 0.10 | 0/52 | 0.0 % | 52/52 | 100.0 % | 93.1 % |
| 0.20 | 0/52 | 0.0 % | 52/52 | 100.0 % | 93.1 % |
| 0.30 | 0/52 | 0.0 % | 52/52 | 100.0 % | 93.1 % |
