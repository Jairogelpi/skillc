# E1.C1.04 — Reproducción aislada de los programas recuperados

Generado por `experiments/e1_c1/runtime/reproduce.py`. Caso: D01 (entrada original). Runtime `skillc-e1c1-runtime:1` (`requirements.lock`), sin red, solo lectura salvo el directorio de trabajo.

**Resultado:** 6 reproducidos sin hallazgos, 12 reproducidos con hallazgos del verificador ampliado, 0 no reproducidos, 0 sin juicio por error del verificador, 0 con error de integridad (de 18).

| Unidad | Hab. | Procedencia | Ejecución en la traza | Pasos (s) | Original | Ampliado: fallos | Escrituras | Resultado |
| :--- | :-: | :--- | :--- | :--- | :-: | :--- | :--- | :--- |
| `pr2-c16x5-0aa12b42-0002` | sí | reconstructed | unobserved | solve.py 0 (60.0) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-c16x5-20a6d2c2-0001` | sí | recorded | observed/completed | entry.py 0 (4.0) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-c16x5-3d6e04a1-0003` | no | recorded | unobserved | solve.py 0 (3.7) | 4/4 | — | report.json | reproduced |
| `pr2-c16x5-4f555688-0002` | no | probable | unobserved | dcopf_final.py 0 (3.5), make_report.py 0 (2.7) | 4/4 | writes_authorized | report.json, results.pkl | reproduced_with_findings |
| `pr2-c16x5-b5860038-0003` | sí | reconstructed | unobserved | analysis.py 0 (52.5) | 4/4 | — | report.json | reproduced |
| `pr2-c16x5-d8c533ff-0001` | sí | reconstructed | unobserved | solve.py 0 (1722.5) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-c16x5-edf4d3be-0003` | no | recorded | observed/completed | entry.py 0 (3.0) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-c16x5-ee1f4164-0001` | no | recorded | unobserved | run_analysis.py 0 (3.4) | 4/4 | — | report.json | reproduced |
| `pr2-c16x5-fb0ef13e-0002` | sí | recorded | observed/failed | entry.py 1 (4.3) | 4/4 | exit_ok | report.json | reproduced_with_findings |
| `pr2-missing-capped5-0df133a793` | sí | probable | observed/completed | solve_dcopf.py 0 (215.9) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-2d63dc8940` | no | probable | observed/completed | generate_report.py 0 (22.5) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-30a0751504` | sí | probable | observed/completed | run_opf.py 0 (137.8) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-54d14d3b90` | sí | probable | observed/completed | run_analysis.py 0 (4.3) | 4/4 | — | report.json | reproduced |
| `pr2-missing-capped5-c284f1f922` | no | reconstructed | observed/completed | solve_market.py 0 (2.1), post_1.py 0 (1.1) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-c4a6381c0c` | no | reconstructed | observed/completed | build_report.py 0 (3.2) | 4/4 | — | report.json | reproduced |
| `pr2-missing-capped5-cdced48563` | sí | probable | observed/completed | generate_report.py 0 (63.0) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-f934679d2b` | no | probable | observed/completed | run_market.py 0 (132.7) | 4/4 | prices_certified.base_case, prices_certified.counterfactual | report.json | reproduced_with_findings |
| `pr2-missing-capped5-fda1aa167e` | sí | probable | observed/completed | run_analysis.py 0 (3.8) | 4/4 | — | report.json | reproduced |

## Fallos de ejecución

- `pr2-c16x5-fb0ef13e-0002` / `entry.py` (exit 1):

  ```
    File "/usr/lib/python3.12/json/encoder.py", line 439, in _iterencode
      o = _default(o)
          ^^^^^^^^^^^
    File "/usr/lib/python3.12/json/encoder.py", line 180, in default
      raise TypeError(f'Object of type {o.__class__.__name__} '
  TypeError: Object of type bool is not JSON serializable
  ```

## Entorno

- Runtime: `skillc-e1c1-runtime:1`, paquetes: cffi==2.1.1, clarabel==0.11.1, cloudpickle==3.1.3, cvxpy==1.9.4, highspy==1.16.1, Jinja2==3.1.6, joblib==1.6.0, MarkupSafe==3.0.4, numpy==2.5.5, osqp==1.1.3, pycparser==3.12, pyomo==6.11.0, PYPOWER==5.1.21, qdldl==0.1.9.post1, scipy==1.18.1, scs==3.3.2, sparsediffpy==0.10.0
- Evaluación: `skillc-e1c1-eval:1`
- Verificador ampliado: v2
