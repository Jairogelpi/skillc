# E1.C1.06 — Pruebas de desarrollo del runtime

Artefacto (manifiesto): `689199becf38200b1baccd3de46229a76cea59f0aa4e4259ea0ffd8e4386c8fd`. Solo casos de desarrollo D01–D06; los reservados no se leen ni se montan. Verificador ampliado v2.

**Desarrollo:** texto 6/6, estructurado 6/6, informes idénticos entre modos 6/6. **Rechazos:** 11/11. Contenedores sin terminar: 0. Tokens de LLM: 0.

| Caso | Válido | Petición | Red | Texto | Estructurado | Informes idénticos | v2 texto | v2 estruct. | Fallos | s (texto) |
| :--- | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :--- | ---: |
| D01 | sí | 64→1501 20 % | original | completed (0) | completed (0) | sí | ✓ | ✓ | — | 4.9 |
| D02 | sí | 64→1501 3 % | original | completed (0) | completed (0) | sí | ✓ | ✓ | — | 4.1 |
| D03 | sí | 1979→661 20 % | original | completed (0) | completed (0) | sí | ✓ | ✓ | — | 4.5 |
| D04 | sí | 64→1501 20 % | perturb | completed (0) | completed (0) | sí | ✓ | ✓ | — | 4.9 |
| D05 | sí | 2612→202 10 % | perturb | completed (0) | completed (0) | sí | ✓ | ✓ | — | 4.5 |
| D06 | no | 64→2701 20 % | original | failed (4) | failed (4) | sí | ✓ | ✓ | — | 3.8 |

## Rechazos y fallos controlados

| Prueba | Esperado | Obtenido | Salida | Pasos ejecutados | Motivo | OK |
| :--- | :--- | :--- | ---: | ---: | :--- | :---: |
| otra_redaccion | rejected | rejected | 2 | 0 | outside_template | ✓ |
| contrato_de_salida_cambiado | rejected | rejected | 2 | 0 | outside_template | ✓ |
| dos_lineas_en_la_peticion | rejected | rejected | 2 | 0 | outside_template | ✓ |
| signo_negativo | rejected | rejected | 2 | 0 | outside_template | ✓ |
| entero_no_entero | rejected | rejected | 2 | 0 | invalid_value | ✓ |
| parametro_ausente | rejected | rejected | 2 | 0 | missing_parameter | ✓ |
| parametro_desconocido | rejected | rejected | 2 | 0 | unknown_parameter | ✓ |
| entrada_ausente | invalid_input | invalid_input | 2 | 0 | falta --input network.json=<ruta> | ✓ |
| paquete_manipulado | refused_artifact | refused_artifact | 3 | 0 | manifest, compiled_sha256, derivation | ✓ |
| paquete_manipulado_coherente_sin_manifiesto_esperado | refused_artifact | refused_artifact | 3 | 0 | derivation | ✓ |
| tiempo_maximo | timeout | timeout | 4 | 1 |  | ✓ |

Latencia de extremo a extremo de las ejecuciones válidas (n = 10): media 4.55 s, mínimo 4.0 s, máximo 5.14 s.
