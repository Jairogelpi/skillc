# C2.01 — Desacuerdos entre las pasadas A y B

Generado por `agreement.py`. Unidades sin pareja (Jaccard < 0,5) y pares con valores distintos.

## energy-market-pricing__codex

- core, solo en A: U07 ['E027:L184-L185', 'E027:L217-L220'] — Duales de las restricciones de balance nodal → LMP por bus ($/MWh) en la lista lmp_by_bus
- core, solo en A: U08 ['E027:L187-L190'] — Dual de la restricción de requisito de reserva → precio de reserva del sistema (MCP)
- core, solo en A: U09 ['E027:L198-L204'] — Ángulos y reactancias → flujo DC y carga relativa de cada línea
- core, solo en A: U10 ['E027:L205-L212'] — Carga de cada línea → etiqueta binding si carga >= 99% y lista binding_lines
- core, solo en A: U12 ['E027:L222'] — Vector de costes y solución → coste total del sistema por escenario ($/h)
- core, solo en A: U15 ['E027:L272-L275', 'E027:L277', 'E027:L279-L282'] — Resultados de ambos escenarios e impacto → report.json con la estructura pedida
- core, solo en A: U16 ['E027:L276'] — Costes base y contrafactual → reducción de coste ($/h)
- core, solo en B: U08 ['E027:L160-L190', 'E027:L222', 'E027:L255-L256'] — LP de cada escenario → despacho, ángulos, coste total, LMP por bus (duales del balance) y precio de reserva (dual del requisito)
- core, solo en B: U09 ['E027:L10', 'E027:L192', 'E027:L198-L212'] — Flujos de la solución y límites → lista de líneas con carga >= 99 % (binding_lines)
- core, solo en B: U12 ['E027:L217-L220', 'E027:L223-L230', 'E027:L272-L275', 'E027:L277', 'E027:L279-L282'] — Resultados de ambos escenarios e impacto → report.json con la estructura pedida
- support, U04↔U04 (J=1.00) Escribir el script Python que formula y resuelve el DC-OPF con reservas (scipy linprog, highs-ds) para ambos escenarios y escribe report.json — inference_need: REQUIRED / POSSIBLY_REQUIRED; efectos: [] / ['READ', 'WRITE_OUTPUT']
- support, U02↔U02 (J=0.80) Leer las habilidades, listar /root, inspeccionar dimensiones y estructura de costes de network.json y la disponibilidad de solvers/pip → conocimiento para construir la solución — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U01↔U01 (J=0.67) Intentos de leer SKILL.md que fallan por el sandbox del harness (bwrap) → sin salida — nature: EXECUTE / UNKNOWN; efectos: [] / ['READ']

## energy-market-pricing__gemini-cli

- core, solo en A: U09 ['E021:L134-L136'] — Dual de la restricción de requisito de reserva → precio de reserva del sistema (MCP)
- core, solo en A: U10 ['E021:L139-L140', 'E021:L151-L157'] — Carga de cada línea → etiqueta binding si carga >= 99% y lista binding_lines
- core, solo en A: U13 ['E021:L160'] — Valor óptimo del problema → coste total del sistema por escenario ($/h)
- core, solo en A: U14 ['E021:L170'] — Costes base y contrafactual → reducción de coste ($/h)
- core, U11↔U09 (J=0.50) Ángulos y reactancias → flujo DC y porcentaje de carga de cada línea — nature: EXECUTE / DECIDE
- support, solo en A: U17 ['E025', 'E027', 'E029', 'E031'] — Revisar el principio y el final de report.json y probar con problemas de juguete el convenio de signo de los duales de CVXPY → verificación del resultado
- support, solo en A: U18 ['E033'] — Releer SKILL.md de locational-marginal-prices → convenio de signo y escala de LMP
- support, solo en A: U19 ['E035', 'E037', 'E039', 'E041'] — Más pruebas de signo del dual y revisión de los 10 primeros LMP del informe → verificación del resultado
- support, solo en A: U20 ['E043'] — Inspeccionar gencost de network.json → formato de costes
- support, solo en A: U22 ['E067'] — Inspeccionar requisito y capacidad de reserva en network.json
- support, solo en A: U23 ['E069', 'E071'] — Revisar el cálculo de reserve_mcp en el script y su valor en report.json
- support, solo en A: U24 ['E073', 'E075'] — Inspeccionar Pmax total, carga total y capacidad total de reserva en network.json
- support, solo en A: U25 ['E077'] — Buscar si el script usa GEN_STATUS
- support, solo en A: U26 ['E079', 'E081'] — Contar generadores y ramas fuera de servicio en network.json
- support, solo en A: U27 ['E083', 'E085'] — Comprobar en report.json si la línea objetivo es binding en base y en contrafactual
- support, solo en A: U28 ['E087', 'E089', 'E091'] — Inspeccionar formato de gencost, NCOST máximo y valores de MODEL en network.json
- support, solo en A: U29 ['E093'] — Validar que report.json es JSON válido
- support, U03↔U03 (J=1.00) Llamada de edición que falla dentro del harness (error de JavaScript 'reading split') → sin efecto — efectos: ['MODIFY_OTHER'] / ['UNKNOWN']
- support, U30↔U14 (J=1.00) Resultados → resumen al usuario con metodología, reducción de coste, mayores caídas de LMP y estado de congestión — inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U04↔U04 (J=0.99) Escribir solve_dcopf.py (CVXPY + CLARABEL) que resuelve ambos escenarios y genera report.json — inference_need: REQUIRED / POSSIBLY_REQUIRED; efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ', 'WRITE_OUTPUT']
- support, U01↔U01 (J=0.69) Inspeccionar network.json (cabecera, primeros elementos, column_info), activar las habilidades dc-power-flow, economic-dispatch y locational-marginal-prices y comprobar si cvxpy está instalado → conocimiento para construir la solución — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED

## energy-market-pricing__openhands

- core, solo en A: U10 ['E016:L97-L133', 'E023:L15-L16', 'E016:L136-L137', 'E023:L41-L47', 'E016:L148-L159', 'E016:L182-L183', 'E016:L198'] — Formular y resolver el LP de DC-OPF con co-optimización de reservas mediante HiGHS para el caso base y el contrafactual, y extraer coste total, LMPs por bus, MCP de reserva y flujos por rama → solución de despacho y precios para ambos escenarios
- core, solo en B: U13 ['E016:L133', 'E023:L15-L16', 'E016:L136-L138', 'E023:L36-L47', 'E016:L147-L159', 'E016:L182-L183', 'E016:L198'] — Problema de cada escenario → solución HiGHS, coste total, flujos, LMP por bus (-dual/baseMVA) y precio de reserva (|dual|)
- core, solo en B: U16 ['E016:L226-L232'] — Flujo y límite de la línea 64-1501 en ambos escenarios → congestion_relieved (sí/no)
- core, U11↔U14 (J=1.00) Filtrar las líneas de transmisión con nivel de carga >= 99% en el caso base y en el contrafactual → listas `binding_lines` para ambos escenarios — nature: EXECUTE / DECIDE
- support, solo en A: U02 ['E010'] — Intento fallido de inspeccionar modelos de coste, estados y bus slack en `network.json` usando `numpy` → error `ModuleNotFoundError: No module named 'numpy'`
- support, solo en A: U05 ['E015'] — Registrar el plan de tareas en la herramienta interna de seguimiento del harness → estado de planificación actualizado
- support, solo en A: U18 ['E027'] — Actualizar el estado del gestor de tareas del harness antes de la ejecución final → progreso registrado
- support, solo en B: U01 ['E002'] — Prompt de sistema del harness (omitido) → nada
- support, U06↔U05 (J=1.00) Escribir el script `/root/run_analysis.py` que implementa el modelo DC-OPF con co-optimización de reservas y la comparación base vs. contrafactual → script de análisis creado — inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U16↔U08 (J=1.00) Fallo de validación de la herramienta `file_editor` por omitir el campo `security_risk` → llamada rechazada por el harness — nature: EXECUTE / UNKNOWN; efectos: [] / ['MODIFY_OTHER']
- support, U19↔U18 (J=0.98) Validar el esquema JSON de `report.json` y realizar comprobaciones de coherencia económica y física (precio sombra implícito, LMPs en buses 64/1501/1728, costes marginales de generadores) → verificación superada — inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U01↔U02 (J=0.96) Listar `/root`, consultar las 4 habilidades de referencia (`power-flow-data`, `economic-dispatch`, `dc-power-flow`, `locational-marginal-prices`) e inspeccionar la estructura de `network.json` y la línea 64-1501 → conocimiento del formato MATPOWER y de los parámetros de la red — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U04↔U04 (J=0.96) Inspeccionar en `/root/venv` los costes de generadores, estados, límites de ramas, bus slack y reservas de `network.json` → confirmación de costes lineales, bus slack 1728 y parámetros de reserva — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U14↔U06 (J=0.95) Ejecutar la primera versión de `run_analysis.py` (obteniendo LMPs anómalos de millones de $/MWh) y diagnosticar el escalado dual de CVXPY con un ejemplo sintético de 2 buses → identificación del error de signo y factor (`-dual / baseMVA`) — nature: EXECUTE / GENERATE; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U17↔U09 (J=0.94) Parchear `/root/run_analysis.py` para usar HiGHS y corregir la extracción de LMPs y MCP de reserva, y verificar la convención dual de HiGHS en el caso de 2 buses → script corregido y convención verificada — inference_need: REQUIRED / POSSIBLY_REQUIRED; efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ', 'WRITE_OUTPUT']

## exoplanet-detection-period__codex

- core, solo en A: U04 ['E018:L59-L87', 'E018:L90-L96'] — Curvas aplanadas (varias ventanas) → periodograma BLS 0,5–13 d y los 12 picos principales no armónicos por ventana
- core, solo en B: U04 ['E018:L19-L96'] — Curva filtrada → detrending Savitzky-Golay con varias ventanas y búsqueda BLS amplia (0.5–13 d) → lista de periodos candidatos por ventana
- core, U05↔U05 (J=1.00) Picos BLS de las distintas ventanas → elegir la familia ~5,36 d (tránsito estrecho) como señal planetaria y descartar ~1,4 d como variabilidad estelar residual — inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- core, U15↔U15 (J=1.00) Valor redondeado → /root/period.txt — observed_executor: CODE / LLM
- support, solo en A: U06 ['E020', 'E021', 'E022', 'E023'] — Refinar el candidato, comparar alias (P/2, 2P, ~1,4 d) y ajustar los tiempos de tránsito individuales → confirmación del candidato ~5,3585 d
- support, solo en A: U07 ['E024', 'E025', 'E026', 'E027', 'E028'] — Validación TLS en 5,2–5,5 d que se eterniza y falla (BrokenPipe) e intentos de matar el proceso (pkill y ps no existen; kill vía /proc) → validación abandonada
- support, solo en B: U06 ['E022', 'E023', 'E024'] — Ajuste de centros de tránsito individuales y TLS en rango estrecho → comprobación de consistencia del periodo
- support, solo en B: U07 ['E025', 'E026', 'E027', 'E028'] — TLS demasiado lento → intentos de matar el proceso (pkill, ps no disponibles; os.kill vía /proc)
- support, U02↔U02 (J=1.00) Leer los SKILL.md, la cabecera y el número de filas de tess_lc.txt y comprobar los paquetes instalados → conocimiento del formato y del entorno — observed_executor: CODE / MIXED
- support, U08↔U08 (J=1.00) Escribir el barrido BLS denso; el primero (E030) deja el máximo en el borde de la rejilla y se amplía el rango en E032 → script final — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U16↔U16 (J=1.00) Leer period.txt para comprobar su contenido — observed_executor: CODE / MIXED; efectos: [] / ['READ']
- support, U17↔U17 (J=1.00) Comunicar al usuario el valor escrito y un resumen del método — inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U03↔U03 (J=0.53) Escribir y ejecutar el script de búsqueda BLS amplia (0,5–13 d) sobre curvas aplanadas con Savitzky-Golay en 8 ventanas → candidatos de periodo — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED

## exoplanet-detection-period__gemini-cli

- support, solo en A: U10 ['E040', 'E041', 'E042', 'E043'] — Comprobar la cadencia y comparar el SDE de TLS para ventanas de aplanado 51–301
- support, solo en A: U18 ['E050', 'E051'] — Subir el oversampling a 50 con sed; el TLS agota el timeout y no escribe
- support, solo en B: U10 ['E040', 'E041'] — Calcular la cadencia de la curva
- support, U01↔U01 (J=1.00) Activar las habilidades de preprocesado, BLS y TLS, ver la cabecera de tess_lc.txt y comprobar los paquetes → conocimiento del formato y del entorno — observed_executor: CODE / MIXED
- support, U02↔U02 (J=1.00) Llamada de edición fallida por un error interno del harness (Cannot read properties of undefined) — nature: EXECUTE / UNKNOWN; efectos: ['UNKNOWN'] / ['MODIFY_OTHER']
- support, U03↔U03 (J=1.00) Escribir find_period.py (filtro de flags, sigma-clip, flatten 201, TLS en rango completo) y ejecutarlo; agota el timeout de 5 min — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U07↔U07 (J=1.00) Barridos BLS finos en 5,355–5,365 d (likelihood y luego snr, cambiado con sed) y picos en 5,34–5,38 d — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U09↔U09 (J=1.00) TLS en rango completo con flatten de ventana 501 y 4 hilos, que escribe period.txt — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U19↔U18 (J=1.00) BLS ultrafino en 5,356–5,361 d, T0 y duración, y mínimos de los tránsitos individuales → comprobación del periodo — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U20↔U19 (J=1.00) Consultar SKILL.md de TLS y la firma e internos de transitleastsquares.power — observed_executor: CODE / MIXED
- support, U22↔U21 (J=1.00) Leer el código fuente de validate_args de transitleastsquares — observed_executor: CODE / MIXED
- support, U23↔U22 (J=1.00) Repetir BLS/TLS con otras ventanas y con el código literal de las habilidades, TLS sobre ventanas de tránsito, y buscar el periodo en el catálogo TOI de ExoFOP por red — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U06↔U06 (J=0.63) Listar los picos BLS principales e independientes y comparar profundidades par/impar en 5,35937 y 2,67973 d → descartar el alias de medio periodo — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U05↔U05 (J=0.60) Refinar con BLS en rejilla 5,3–5,4 d y con TLS en 5,2–5,5 d; el TLS vuelve a agotar el timeout — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED
- support, U11↔U11 (J=0.57) Escribir tls_fine.py (ventana 201, TLS con oversampling 5, escritura de period.txt) y subir el oversampling a 10 y a 20 con sed — observed_executor: LLM / MIXED; inference_need: REQUIRED / POSSIBLY_REQUIRED

## exoplanet-detection-period__openhands

- core, solo en A: U03 ['E009:L49-L60', 'E009:L82-L91'] — Curva filtrada y sin atípicos → curvas aplanadas (filtro de mediana de 0,25–3 d y flatten Savitzky-Golay de lightkurve de 101–2201 cadencias) con recorte de residuos a 10 MAD
- core, solo en A: U18 ['E025:L2'] — Valor redondeado → /root/period.txt
- core, U06↔U05 (J=1.00) Picos BLS de U04 → candidato de tránsito 5,360426638739091 d, frente a la señal de ~1,39–1,40 d de variabilidad residual — inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- core, U17↔U14 (J=1.00) Distribución de P de los ajustes seleccionados → valor final 5.35850 redondeado a 5 decimales — efectos: [] / ['WRITE_OUTPUT']
- support, solo en A: U02 ['E008', 'E009'] — Escribir y ejecutar el script exploratorio: filtrado, rechazo de atípicos, aplanado con filtro de mediana y con lightkurve en varias ventanas y BLS amplio
- support, solo en A: U07 ['E012', 'E013'] — Recoger la salida de un proceso que sigue en marcha tras el timeout blando del harness
- support, solo en A: U09 ['E018', 'E019', 'E020', 'E021'] — Recoger en dos tandas la salida restante del proceso tras el timeout blando
- support, solo en A: U10 ['E022', 'E023'] — Escribir y ejecutar el ajuste global de tránsitos trapezoidales con líneas base polinómicas locales sobre una rejilla de configuraciones
- support, solo en B: U01 ['E002'] — Prompt de sistema del harness (omitido)
- support, solo en B: U06 ['E014', 'E015'] — TLS en rango estrecho sobre cinco detrendings → corroborar el periodo
- support, U01↔U02 (J=1.00) Cargar las guías de preprocesado y BLS, ver las primeras líneas de tess_lc.txt y comprobar los paquetes → conocimiento del formato y del entorno — observed_executor: CODE / MIXED
- support, U19↔U15 (J=1.00) Comunicar al usuario el valor escrito — inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U08↔U07 (J=0.68) TLS en 5,32–5,39 d sobre cinco aplanados y BLS iterativo con máscara de tránsito (Savitzky-Golay y mediana) → periodos ~5,3581–5,3584 d — nature: DECIDE / GENERATE
- support, U05↔U03 (J=0.57) Refinar el candidato con BLS en ±0,08 d sobre varios aplanados, buscar armónicos, ajustar tiempos de tránsito individuales y corroborar con TLS — nature: DECIDE / GENERATE

## financial-modeling-qa__codex

- core, solo en A: U11 ['E020:L33-L36', 'E020:L47-L52'] — Para cada juego con dos turnos, máximo de la suma de puntuaciones con categorías distintas → puntuación del juego
- core, U15↔U14 (J=1.00) Elegir entre los 16 candidatos la interpretación (racha adyacente) y el tratamiento de la fila faltante → respuesta 23 — inference_need: UNKNOWN / POSSIBLY_REQUIRED
- support, solo en A: U01 ['E002'] — Mensaje de transporte del harness (fallback de WebSockets a HTTPS) junto con el plan inicial del agente
- support, solo en B: U01 ['E002', 'E003', 'E004', 'E005'] — Aviso de transporte del harness y llamadas fallidas (leer SKILL.md, listar data.xlsx) que se repiten después con éxito → nada
- support, U04↔U04 (J=1.00) Inspeccionar hojas, dimensiones y primeras filas del libro Excel → esquema de los datos — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U07↔U07 (J=1.00) Búsquedas web (contenido no registrado), presumiblemente sobre el caso ModelOff y sus respuestas publicadas — nature: UNKNOWN / EXECUTE; observed_executor: CODE / MIXED
- support, U08↔U08 (J=1.00) Escribir el script final que calcula las puntuaciones bajo 2x2 interpretaciones de reglas y 4 políticas para el juego incompleto — efectos: [] / ['READ']
- support, U14↔U13 (J=1.00) Búsquedas web para contrastar los candidatos con el conjunto de respuestas publicado del caso — nature: UNKNOWN / EXECUTE; observed_executor: CODE / MIXED
- support, U17↔U16 (J=1.00) Releer answer.txt para comprobar su contenido — observed_executor: CODE / MIXED; efectos: ['READ'] / []
- support, U02↔U02 (J=0.57) Leer SKILL.md (habilidades PDF/XLSX) y listar /root/data.xlsx → conocimiento de las herramientas y del fichero — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED

## financial-modeling-qa__gemini-cli

- support, U02↔U02 (J=1.00) Inspeccionar el libro Excel con pandas (hojas, columnas, primeras filas, recuentos) → esquema de los datos — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED
- support, U04↔U04 (J=1.00) Escribir y ejecutar la versión final de /root/solve.py — efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ']
- support, U11↔U11 (J=1.00) Mostrar answer.txt para comprobar su contenido — observed_executor: CODE / MIXED; efectos: ['READ'] / []

## financial-modeling-qa__openhands

- support, solo en A: U01 ['E002'] — Prompt de sistema del harness (omitido en la transcripción)
- support, U02↔U01 (J=1.00) Listar /root y cargar la habilidad PDF → ficheros disponibles y guía de extracción de PDF — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED; efectos: ['READ'] / []
- support, U09↔U08 (J=1.00) Escribir /root/solve.py con la solución completa y ejecutarlo — efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ']
- support, U14↔U13 (J=1.00) Confirmar en el XML que solo falta la fila 24, probar las funciones de puntuación con casos del enunciado y reejecutar la solución con estadísticas de control — efectos: ['READ'] / ['MODIFY_OTHER', 'READ']
- support, U16↔U15 (J=1.00) Mostrar answer.txt para comprobar su contenido — observed_executor: CODE / MIXED; efectos: ['READ'] / []
- support, U06↔U05 (J=0.54) Inspeccionar hojas, dimensiones y filas iniciales de Data y Formats → esquema de los datos — observed_executor: CODE / MIXED; inference_need: NOT_REQUIRED / POSSIBLY_REQUIRED

## mars-clouds-clustering__codex

- core, solo en A: U04 ['E016:L22-L32'] — Leer citsci_train.csv y expert_train.csv (file_rad, x, y) y agrupar puntos por imagen, recorriendo las imágenes del experto → puntos por imagen
- core, solo en B: U04 ['E016:L17-L18', 'E016:L22-L26'] — Leer citsci_train.csv y expert_train.csv (file_rad, x, y) → dos DataFrames
- core, solo en B: U05 ['E016:L28-L32'] — Agrupar puntos por file_rad y emparejar cada imagen experta con sus puntos ciudadanos → lista de (imagen, puntos ciudadanos, puntos expertos)
- support, U12↔U13 (J=1.00) Seguir el progreso de la búsqueda y leer el CSV escrito → detección del formato incorrecto de shape_weight — nature: EXECUTE / DECIDE; efectos: ['READ'] / []
- support, U13↔U14 (J=1.00) Diagnosticar el formato de shape_weight y reescribir el CSV con formato explícito por columna → CSV corregido — observed_executor: LLM / MIXED; efectos: ['READ', 'WRITE_OUTPUT'] / ['WRITE_OUTPUT']
- support, U14↔U15 (J=1.00) Releer el CSV corregido y contar líneas → confirmación de 20 filas y formato — nature: EXECUTE / DECIDE; efectos: ['READ'] / []

## mars-clouds-clustering__gemini-cli

- core, solo en B: U06 ['E010:L103-L104'] — Leer expert_train.csv y citsci_train.csv → dos DataFrames
- core, U09↔U07 (J=0.57) Leer los dos CSV, obtener las imágenes únicas del experto y agrupar puntos por file_rad → puntos por imagen — efectos: ['READ'] / []
- support, U01↔U01 (J=1.00) Activar las habilidades pareto-optimization, parallel-processing y custom-distance-metrics → SKILL.md cargadas — efectos: ['READ'] / []
- support, U04↔U04 (J=1.00) Llamada de edición fallida con error del propio harness ('Cannot read properties of undefined') → sin efecto conocido — nature: UNKNOWN / EXECUTE; observed_executor: UNKNOWN / CODE; inference_need: UNKNOWN / NOT_REQUIRED

## mars-clouds-clustering__openhands

- core, solo en A: U12 ['E021:L139-L146'] — Conservar solo las combinaciones con F1 medio > 0.5 y delta no NaN → resultados filtrados
- core, solo en B: U06 ['E021:L10-L11', 'E021:L107-L108'] — Leer citsci_train.csv y expert_train.csv (file_rad, x, y), descartando nulos → dos DataFrames
- core, solo en B: U12 ['E021:L139'] — Conservar solo combinaciones con F1 medio > 0.5 y delta no NaN → resultados filtrados
- core, U11↔U07 (J=0.87) Leer los dos CSV (file_rad, x, y), descartar nulos y agrupar puntos por imagen recorriendo las imágenes del experto → puntos por imagen — efectos: ['READ'] / []
- support, U03↔U03 (J=1.00) Actualizar estados en el gestor de tareas → sin salida registrada — nature: GENERATE / EXECUTE; observed_executor: LLM / CODE; efectos: ['UNKNOWN'] / []
- support, U14↔U15 (J=1.00) Comprobar que existe el CSV, esperar a que termine la búsqueda, validar formato y no dominancia con un script y borrar el script temporal → confirmación — nature: EXECUTE / DECIDE; efectos: ['MODIFY_OTHER', 'READ'] / ['MODIFY_OTHER']
- support, U15↔U16 (J=1.00) Marcar las tareas como completadas en el gestor de tareas → sin salida registrada — nature: GENERATE / EXECUTE; observed_executor: LLM / CODE; efectos: ['UNKNOWN'] / []
- support, U05↔U05 (J=0.98) Prototipar un DBSCAN propio sobre matriz de adyacencia, validarlo contra sklearn y medir tiempos, y luego escribir y lanzar /tmp/mars_pareto_search.py → script final — efectos: ['MODIFY_OTHER', 'READ'] / ['MODIFY_OTHER']
- support, U01↔U01 (J=0.75) Prompt de sistema omitido y llamadas al gestor de tareas (ver lista, crear plan) → plan interno, sin salida registrada — nature: GENERATE / EXECUTE; observed_executor: LLM / CODE; efectos: ['UNKNOWN'] / []

## organize-messy-files__codex

- core, solo en A: U09 ['E034:L6', 'E034:L17-L18'] — Crear las cinco carpetas de destino con los nombres del enunciado -> carpetas
- core, U10↔U09 (J=0.63) Comprobar que el manifiesto cubre exactamente los ficheros y mover cada fichero a su carpeta sin sobrescribir -> ficheros organizados — efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ', 'WRITE_OUTPUT']
- support, U02↔U02 (J=1.00) Leer SKILL.md, inventariar /root y /root/papers, comprobar extractores disponibles (pdftotext, pdfinfo, pandoc, python3, unzip) -> conocimiento del entorno — observed_executor: CODE / MIXED
- support, U03↔U03 (J=1.00) Escribir el script de extracción y puntuación por palabras clave -> código — inference_need: NOT_REQUIRED / REQUIRED
- support, U06↔U06 (J=1.00) Releer el texto de 6 artículos ambiguos y contar la distribución del manifiesto -> confirmación o corrección de etiquetas — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U08↔U08 (J=1.00) Escribir el script que crea carpetas, mueve según el manifiesto y borra 'all' -> código — inference_need: NOT_REQUIRED / REQUIRED
- support, U12↔U11 (J=1.00) Listar /root/papers y una carpeta para confirmar recuentos y que no quedan ficheros fuera -> confirmación — observed_executor: CODE / MIXED

## organize-messy-files__gemini-cli

- core, solo en B: U04 ['E008:L18', 'E008:L21-L36', 'E008:L40-L48'] — Recorrer /root/papers/all y extraer texto de cada PDF (pdftotext págs. 1-2) y de DOCX/PPTX (unzip+sed) → texto por fichero
- core, solo en B: U06 ['E008:L19', 'E008:L66-L68'] — Mover cada fichero clasificado de /root/papers/all a su carpeta de categoría → ficheros organizados
- core, U07↔U10 (J=0.57) Mover cada fichero a la carpeta de su etiqueta (en el script y con mv sueltos para las correcciones) -> ficheros organizados — efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'WRITE_OUTPUT']
- support, solo en A: U01 ['E002'] — Anunciar el tema y la estrategia mediante la herramienta think -> mensaje de plan
- support, solo en A: U02 ['E004', 'E006:L2'] — Comprobar que existe pdftotext y ver las primeras líneas de un PDF -> conocimiento del entorno y del formato
- support, solo en B: U01 ['E002', 'E003', 'E004', 'E005', 'E006'] — Fijar el plan, comprobar pdftotext y ver las primeras líneas de un PDF → conocimiento del entorno y de los datos
- support, solo en B: U08 ['E011', 'E012'] — Intentar leer el texto de paper_file_1.docx con unzip+grep → contenido del DOCX (resultado desconocido)
- support, U04↔U03 (J=0.99) Escribir classify.py en /root/papers (extracción + palabras clave + movimiento) y ejecutarlo -> código — inference_need: NOT_REQUIRED / REQUIRED
- support, U10↔U11 (J=0.94) Reintentar la extracción de los DOCX/PPTX que el primer script no pudo leer, primero con unzip|grep y luego con read_zip.py -> texto de los tres ficheros — observed_executor: MIXED / LLM; inference_need: NOT_REQUIRED / REQUIRED; efectos: ['MODIFY_OTHER', 'READ'] / ['MODIFY_OTHER']
- support, U13↔U15 (J=0.92) Contar ficheros por carpeta, filtrar las clasificaciones de baja puntuación (check_scores.py) y leer el inicio de varios PDF dudosos -> revisión de etiquetas — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U08↔U07 (J=0.50) Leer el inicio de 0710.4345v1.pdf, clasificado en trapped_ion_and_qc, para comprobar la etiqueta -> sospecha de error — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U11↔U13 (J=0.50) Listar /root/papers/all para ver si quedan ficheros -> confirmación — observed_executor: CODE / MIXED
- support, U15↔U17 (J=0.50) Borrar los scripts temporales que el agente escribió en /root/papers -> carpeta de la tarea sin ficheros auxiliares — observed_executor: CODE / MIXED
- support, U16↔U18 (J=0.50) Listar /root/papers y contar ficheros por carpeta -> confirmación final — observed_executor: CODE / MIXED

## organize-messy-files__openhands

- core, solo en A: U13 ['E028:L23-L25'] — Crear las cinco carpetas de destino con los nombres del enunciado -> carpetas
- core, solo en B: U05 ['E018:L2'] — Escribir la clasificación (fichero, etiqueta, puntuaciones, margen, título) en /tmp/classification.tsv → fichero intermedio
- core, U08↔U04 (J=1.00) Puntuar nombre de fichero (x3) y texto con patrones ponderados por categoría, elegir la mejor y el margen, y guardarlo en /tmp/classification.tsv -> etiqueta provisional por fichero — efectos: ['MODIFY_OTHER'] / []
- core, U14↔U08 (J=0.64) Leer la clasificación del TSV, aplicar las correcciones y mover cada fichero a su carpeta sin sobrescribir -> ficheros organizados — efectos: ['MODIFY_OTHER'] / ['MODIFY_OTHER', 'READ', 'WRITE_OUTPUT']
- support, solo en A: U01 ['E003'] — Cargar la guía de la habilidad file-organizer -> instrucciones de la habilidad
- support, solo en A: U02 ['E005', 'E007'] — Ver y crear la lista de tareas del gestor de tareas del harness -> plan interno
- support, solo en A: U03 ['E009'] — Buscar bajo /root los directorios con documentos -> /root/papers/all con 103 ficheros
- support, solo en A: U04 ['E011'] — Marcar como completada la tarea de localizar documentos -> estado del plan interno
- support, solo en A: U10 ['E026'] — Actualizar el estado del plan interno antes de mover -> estado del plan
- support, solo en A: U17 ['E032'] — Marcar todas las tareas del plan interno como completadas -> estado del plan
- support, solo en A: U18 ['E034'] — Resumir al usuario la estructura y los recuentos finales -> mensaje
- support, solo en B: U12 ['E031', 'E032', 'E033', 'E034'] — Marcar tareas completas y resumir al usuario la organización y la verificación → mensaje final
- support, U11↔U07 (J=0.98) Escribir el script que lee el TSV, aplica correcciones, crea carpetas, mueve y borra 'all' -> código — inference_need: NOT_REQUIRED / REQUIRED
- support, U05↔U01 (J=0.85) Inventariar los ficheros por extensión, comprobar las bibliotecas de extracción y volcar las primeras líneas de cada documento -> conocimiento de los datos — observed_executor: CODE / MIXED
- support, U06↔U02 (J=0.67) Escribir /tmp/classify_docs.py (extracción, puntuación ponderada por regex y título) y ejecutarlo -> código — inference_need: NOT_REQUIRED / REQUIRED
- support, U09↔U06 (J=0.55) Ver recuentos y casos de margen bajo, revisar todos los títulos por carpeta y leer fragmentos de tres sospechosos -> detección de etiquetas erróneas — nature: DECIDE / EXECUTE; inference_need: POSSIBLY_REQUIRED / NOT_REQUIRED
- support, U16↔U11 (J=0.50) Listar la estructura final, contar ficheros por carpeta y fuera de ellas, y borrar los ficheros temporales de /tmp -> confirmación — observed_executor: CODE / MIXED
