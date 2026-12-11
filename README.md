# HidroCAUMAX

## HidroCAUMAX 1.0.110 (11/12/2026)

- Aguacero Bloques compara la escorrentía del Método Racional y SCS-MOPU para la misma lluvia de cálculo \(P=I(Tc)\cdot Tc\), aplicando el umbral básico Po del cálculo racional aceptado.
- La comparación muestra \(E_R=C\cdot P\), \(E_{SCS}=0\) si \(P\le Po\) y, si \(P>Po\), \(E_{SCS}=(P-Po)^2/(P+4Po)\), además de \(C_{SCS}=E_{SCS}/P\) y la diferencia entre láminas. Es informativa; no modifica el caudal punta ni las fórmulas CAUMAX.
- «Escorrentía SCS» se superpone en rojo claro sobre la barra azul de cada bloque; su línea acumulada aparece en rojo oscuro. Ambas usan el Po básico y la tabla «Detalles del cálculo» añade el valor incremental por intervalo. Todos los bloques conservan su etiqueta y la tabla se abre por defecto con filas y columnas compactas. Las tres casillas se alinean a la derecha del selector del tipo de gráfico.
- El resumen racional muestra Tc en horas y minutos (por ejemplo, «Tc = 6,35 h (381 min)»). El desplegable de duración queda compacto para dejar el resto de controles de la fila más a la izquierda.
- Método racional: renombra Tc, FRA, Pd-T corregida, Id-T e I_Tc-T; incorpora P_Tc-T = I_Tc-T × Tc como dato informativo, sin modificar CAUMAX. El valor de Pd-T queda centrado verticalmente, con fondo azul claro y texto azul oscuro; la pestaña se muestra como «Umbral Po».
- Cambio climático CEDEX: Ccc se presenta como porcentaje de incremento (9,09 %), con 0,00 % como valor neutro y multiplicador interno 1 + Ccc/100. La tabla elimina ΔPd duplicada, ensancha un 10 % adicional sus tres primeras columnas, y reúne Recorte, Exportar, Buffer, Rampa y Editar en una fila con los iconos de Pd-T. La referencia CEDEX precede a los escenarios.
- En Lluvias Máximas (Pd-T), el diálogo SNCZI incorpora la tabla automática de escenarios CEDEX como consulta informativa, sin acciones para aplicar Ccc al Método racional.
- En los diálogos Método racional y SNCZI, X, Y y Seleccionar en mapa comparten una fila compacta; Nombre y Zoom quedan juntos. Informe (PDF), Consultar y Cerrar igualan el tamaño de SNCZI-Análisis Cuenca.
- Las etiquetas de resultado de Torrencialidad y Erosividad se envuelven al estrecharse el diálogo, conservando el texto completo y el valor visible.
- Las 24 capas originales revisadas contienen NoData (-9999) en las celdas sin cobertura; no se encontraron valores cero. NoData no se interpreta como una tasa cero.

- El filtro de eventos CRS ahora se limita a controles de CAUMAX; evita interferir con barras y menús de diálogos transitorios al cerrar QGIS.

## HidroCAUMAX 1.0.105 (10/12/2026)

- Extensión climática sin conexión para España peninsular y todas las cuencas admitidas por el terreno y drenaje nativos de CAUMAX. Las 24 combinaciones cubren las 2.043.541 celdas válidas comprobadas; se resuelven las 29.119 celdas de 500 m (1,42 %) que quedaban sin tasa oficial.
- Se preservan exactamente las 3.653 celdas originales de cada capa CEDEX completa. Se añaden 383 celdas climáticas de borde, incluido un margen de una celda para los polígonos nativos. Cada valor añadido se identifica como estimación de HidroCAUMAX, no como dato oficial CEDEX.
- Kriging local con 32 vecinos y covarianza exponencial ajustada. Se comparó con regresión por altitud del MDT nativo mediante cinco particiones espaciales (300 celdas reservadas por capa). La altitud no mejoró la validación de estas capas; se seleccionó kriging ordinario en las 24. RMSE de 1,51 a 2,90 puntos porcentuales de tasa de precipitación. Distancia máxima al apoyo oficial más próximo: 34,6 km en el conjunto ampliado. No es una garantía de error local ni del caudal.
- Cada alternativa informa de la fracción oficial significativa, oficial no significativa y estimada de la cuenca. El aviso persiste en la selección, proyecto, tooltip del Ccc, informe y metadatos de capa/recorte/exportación. Las tasas son cambios de precipitación; el caudal se recalcula con el Método Racional existente.
- Catálogo, máscara de procedencia, incertidumbre condicional y SHA-256 incluidos. Construcción reproducible con scripts/prepare_climate_coverage.py; no se ejecuta kriging ni se descarga información durante la consulta.
- Panel Ccc: separador horizontal azul oscuro de 3 píxeles entre RCP4.5 y RCP8.5; anchura de las columnas aumentada un 10 %. La ayuda azul explica cómo seleccionar la fila que se aplicará; «Aplicar Ccc al Método Racional» y «Restaurar Ccc = 1,00» quedan apilados a la derecha, con el estado del Ccc debajo.
- Aguacero Bloques del Método Racional: el título pasa a «IDF genérica 5.2-IC»; la línea siguiente conserva A, Pd, Tc, I1/Id y el periodo de retorno. El selector del patrón queda más compacto, Δt muestra como máximo dos decimales y el resumen indica Id-T, duración y precipitación total sin KA.
- Se mantienen los ajustes de interfaz de 1.0.104, la aplicación explícita de una alternativa, las fórmulas, el r