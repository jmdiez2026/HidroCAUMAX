# HidroCAUMAX 1.0.110 (11/12/2026)

- Método racional: aclara los nombres de Tc, FRA, Pd-T corregida, Id-T e I_Tc-T. Ccc muestra el incremento porcentual real; el cálculo interno conserva el multiplicador 1 + Ccc / 100.
- Método racional: incorpora «Precipitación de cálculo P_Tc-T (mm)», actualizada automáticamente como I_Tc-T × Tc. Es informativa y no modifica las variables ni las operaciones nativas de CAUMAX.
- Cambio climático CEDEX: la tabla muestra Ccc (%) con los valores de ΔPd (%) y elimina la columna duplicada. Sus tres primeras columnas ganan un 10 % adicional; los controles de recorte, exportación, buffer, rampa y edición usan los iconos de Pd-T en una fila. Se retiran los avisos y la nota inferiores y se sitúa la referencia CEDEX antes de los escenarios.
- Verificación de las 24 capas oficiales originales: las celdas sin dato contienen NoData (-9999), no valores cero; no se encontró ningún cero en los rásteres revisados.
- La celda Pd-T queda centrada verticalmente y resaltada con fondo azul claro y texto azul oscuro. «Umbral Escorrentía (Po)» se muestra como «Umbral Po».
- Consulta SNCZI y Método racional: Punto de cálculo presenta X, Y y selección en mapa en una fila compacta; Nombre y Zoom quedan juntos y a la misma altura. Los botones Informe, Consultar y Cerrar igualan el tamaño de SNCZI-Análisis Cuenca.
- En Lluvias Máximas (Pd-T), el diálogo SNCZI incorpora la tabla automática de escenarios CEDEX como consulta informativa, sin botones para aplicar Ccc al Método racional.
- Torrencialidad y Erosividad ajustan la altura de sus resultados al ancho disponible y envuelven las etiquetas largas para que no queden cortadas.
- Aguacero Bloques: «Escorrentía SCS» se superpone como barra roja sobre cada barra azul de precipitación. Etiquetas muestra todos los intervalos; las tres casillas se sitúan a la derecha del selector de gráfico.
- «Valores del pluviograma» pasa a «Detalles del cálculo» y muestra la tabla abierta por defecto, con columnas y filas compactas.
- Aguacero Bloques: el cálculo SCS aplica el Po básico sin corregir. La escorrentía por intervalo se dibuja en rojo claro y su acumulado como una línea roja oscura. El selector Duración (h) queda compacto y el resumen racional muestra Tc en horas y minutos.
# HidroCAUMAX 1.0.109 (11/12/2026)

- Método racional: el valor de precipitación corregida se identifica como «Precipitación corregida Pd-T · FRA · Ccc (mm)».
- Aguacero Bloques: el diálogo racional entrega el contexto C/P₀′ junto con sus entradas, manteniendo el cálculo y la escorrentía SCS incremental actualizados al cambiar controles.
# HidroCAUMAX 1.0.108 (11/12/2026)

- Método racional: la fila de precipitación Pd-T queda centrada verticalmente; el valor se distingue con fondo azul claro y texto azul oscuro.
- Análisis de cuenca: la pestaña «Umbral Escorrentía (Po)» pasa a llamarse «Umbral Po».
- Aguacero Bloques: «Escorrentía SCS» muestra en rojo la escorrentía incremental de cada intervalo y añade la columna correspondiente a los valores del pluviograma. Se usa el P₀′ corregido del cálculo racional aceptado y la suma coincide con la escorrentía SCS-MOPU del aguacero completo.

# HidroCAUMAX 1.0.107 (10/12/2026)

- El filtro de eventos del CRS solo revisa la barra propia de CAUMAX y sus menús principales. Evita reconectar señales de barras transitorias mientras QGIS está descargando el complemento oficial.
- Se conserva la adaptación tardía si CAUMAX se activa después de HidroCAUMAX; se añade una regresión para confirmar que los diálogos de CAUMAX no disparan una actualización de conexiones.

# HidroCAUMAX 1.0.106 (10/12/2026)

- Aguacero Bloques compara la escorrentía de evento estimada por el Método Racional, \(E_R=C\cdot P\), con SCS-MOPU para una precipitación idéntica \(P=I(Tc)\cdot Tc\) y el P₀′ corregido del mismo cálculo racional aceptado.
- La comparación informa ambas láminas en mm, el coeficiente de evento SCS y la diferencia Racional−SCS. SCS-MOPU aplica \(E=0\) si \(P\le P₀′\); si \(P>P₀′\), \(E=(P-P₀′)^2/(P+4P₀′)\). No altera el Qp, el C nativo ni el cálculo de CAUMAX, y solo aparece en el contexto del Método Racional.
- Se conserva la comparación en consultas racionales guardadas únicamente mientras coincidan las entradas efectivas del formulario con el último resultado aceptado.

# HidroCAUMAX 1.0.105 (10/12/2026)

- Extensión climática sin conexión para España peninsular y todas las cuencas admitidas por el terreno y drenaje nativos de CAUMAX. Las 24 combinaciones cubren las 2.043.541 celdas válidas comprobadas; se resuelven las 29.119 celdas de 500 m (1,42 %) que quedaban sin tasa oficial.
- Se preservan exactamente las 3.653 celdas originales de cada capa CEDEX completa. Se añaden 383 celdas climáticas de borde, incluido un margen de una celda para los polígonos nativos. Cada valor añadido se identifica como estimación de HidroCA