# HidroCAUMAX v.1.0

## HidroCAUMAX 1.0.110 (11/12/2026)

En **Aguacero Bloques** del Método Racional, se presenta una comparación de lámina de escorrentía de evento. La lluvia \(P\) es la que produce la IDF genérica en la duración Tc, \(P=I(Tc)\cdot Tc\). Se reutilizan el coeficiente C y el umbral básico Po (sin corregir) del último cálculo racional CAUMAX aceptado que coincida con las entradas actuales:

- Método Racional: \(E_R=C\cdot P\).
- SCS-MOPU: \(E_{SCS}=0\) para \(P\le Po\); en otro caso \(E_{SCS}=(P-Po)^2/(P+4Po)\).

La vista también informa \(C_{SCS}=E_{SCS}/P\) y la diferencia entre ambas láminas. Son profundidades de escorrentía (mm) para comparar el mismo evento. No son dos estimaciones de Qp: el Método Racional y los resultados nativos de CAUMAX no se modifican. Si no hay un resultado aceptado vigente o faltan C/Po, la comparación permanece oculta.

El gráfico del pluviograma sintético incorpora la casilla **Escorrentía SCS**. En el Método Racional, una barra roja clara superpuesta a la azul muestra el incremento (E(P_i)-E(P_{i-1})) de cada intervalo, a partir de la precipitación acumulada y el umbral básico Po. La línea roja oscura muestra la escorrentía acumulada; su suma final coincide con la escorrentía SCS-MOPU del aguacero completo. Al activar la casilla, **Detalles del cálculo** añade la columna **Escorrentía SCS (mm)**. Las casillas Etiquetas, Acumulada y Escorrentía SCS quedan en una fila a la derecha del selector de gráfico. El valor de cada intervalo permanece visible y la tabla se abre por defecto con filas y columnas compactas.

El resumen del Método Racional indica Tc en horas y minutos (por ejemplo, «Tc = 6,35 h (381 min)»). El desplegable **Duración (h)** mantiene una anchura compacta.

En el diálogo racional, **Precipitación de cálculo P_Tc-T (mm)** se actualiza como I_Tc-T × Tc y es informativa: no cambia los datos ni las operaciones nativas. Las etiquetas distinguen Pd-T, FRA, Ccc, Id-T e I_Tc-T. Ccc se muestra como incremento porcentual, con 0,00 % neutro y el multiplicador interno 1 + Ccc/100. En las 24 capas originales CEDEX revisadas, las celdas vacías son NoData (-9999), no tasas cero; ninguna contenía un cero.

El panel CEDEX muestra Ccc (%) y Área válida (%), sin columna ΔPd duplicada. Las tres primeras columnas se ensanchan un 10 % adicional. Recorte, Exportar, Buffer, Rampa y Editar quedan alineados en una fila y los botones de capa reutilizan los iconos de Pd-T. La referencia CEDEX aparece antes de la selección de escenarios; se retiran los avisos y la nota inferiores solicitados.

En Lluvias Máximas (Pd-T), el diálogo SNCZI presenta esa tabla como comparación automática e informativa, sin acciones para aplicar Ccc al Método racional. En los diálogos Método racional y SNCZI, X, Y y Seleccionar en mapa comparten una fila compacta; Nombre y Zoom quedan juntos. Informe (PDF), Consultar y Cerrar igualan el tamaño de SNCZI-Análisis Cuenca. Las etiquetas largas de los factores de Torrencialidad y Erosividad se envuelven para mantener completo el texto y visible el valor.

El filtro de eventos CRS se limita a la barra y acciones del complemento CAUMAX. Así no manipula señales de controles de diálogos transitorios mientras QGIS está cerrando.

## HidroCAUMAX 1.0.105 (10/12/2026)

- Extensión climática sin conexión para España peninsular y todas las cuencas admitidas por el terreno y drenaje nativos de CAUMAX. Las 24 combinaciones cubren las 2.043.541 celdas válidas comprobadas; se resuelven las 29.119 celdas de 500 m (1,42 %) que quedaban sin tasa oficial.
- Se preservan exactamente las 3.653 celdas originales de cada capa CEDEX completa. Se añaden 383 celdas climáticas de borde, incluido un margen de una celda para los polígonos nativos. Cada valor añadido se identifica como estimación de HidroCAUMAX, no como dato oficial CEDEX.
- Kriging local con 32 vecinos y covarianza exponencial ajustada. Se comparó con regresión por altitud del MDT nativo mediante cinco particiones espaciales (300 celdas reservadas por capa). La altitud no mejoró la validación de estas capas; se seleccionó kriging ordinario en las 24. RMSE de 1,51 a 2,90 puntos porcentuales de tasa de precipitación. Distancia máxima al apoyo oficial más próximo: 34,6 km en el conjunto ampliado. No es una garantía de error local ni del caudal.
- Cada alternativa informa de la fracción oficial significativa, oficial no significativa y estimada de la cuenca. El aviso persiste en la selección, proyecto, tooltip del Ccc, informe y metadatos de capa/recorte/exportación. Las tasas son cambios de precipitación; el caudal se recalcula con el Método Racional existente.
- Catálogo, máscara de procedencia, incertidumbre condicional y SHA-256 incluidos. Construcción reproducible con scripts/prepare_climate_coverage.py; no se ejecuta kriging ni se descarga información durante la consulta.
- Se mantienen los ajustes de interfaz de 1.0.104, la a