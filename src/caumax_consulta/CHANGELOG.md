# HidroCAUMAX 1.0.5 · Guardado de cuencas, caudales y Satélite

- En **Satélite**, las 16 opciones de Forestal y Meteorología muestran el tamaño de píxel al final del nombre, por ejemplo **Sentinel-2 · Color natural · 10×10m**. El selector **Píxel** permite elegir la malla de salida. El detalle real depende del sensor y del producto.
- Al recuperar un **.hidrosatelite** con revisión, puedes cerrar y volver a abrir **Reclasificación** sin perder el perímetro guardado mientras se calcula el P₀.
- El **Manual de usuario** incluye la elección de IGME o HYSOGs, la supervisión de incendios y cómo conservar juntos el pluviograma manual de Hidrograma y los bloques sintéticos de Análisis Cuenca.
- En **Umbral Po**, el desplegable **Aplicar** selecciona **IGME-Permeabilidad** por defecto al iniciar una cuenca o reactivar la comparación. **HYSOGs** sigue disponible y se respeta la selección guardada en cada proyecto.
- **Clark y ModClark** conservan la lluvia manual y los hidrogramas al volver a guardar el proyecto desde **Análisis Cuenca**. **Aguacero Bloques** mantiene la lluvia sintética. Volver a pulsar **Hidrograma ModClark** conserva el borrador abierto.
- **Método racional** vuelve a calcular las variables intermedias y el caudal cuando cambia la resolución del MDT o la capa de P₀ y los datos están disponibles.
- En **Satélite**, los calendarios de ambas fechas muestran el mes y el año en la cabecera.
- **Acerca de HidroCAUMAX** incluye un segundo párrafo en negrita sobre el cálculo del umbral de escorrentía, la clasificación de incendios con imágenes de satélite y los hidrogramas de Clark y ModClark. La ventana ajusta su altura al texto.
- **Satélite** se abre sin Análisis Cuenca. Elige **Indicar con ratón (500x500m)** para marcar el cierre en el mapa o **Abrir proyecto** para usar la divisoria de un `.hidrocuenca` o recuperar las imágenes de un `.hidrosatelite` o `.hidrosat`.
- En **Hidrogramas**, el botón **Exportar XLS** ocupa el 90 % de su altura anterior.
- En **Reclasificación**, **Guardar satélite** conserva la consulta y las correcciones aunque QGIS sustituya la capa de la divisoria. Al volver a abrir el archivo `.hidrosatelite` se recupera la revisión guardada.
- **Guardar** conserva la última divisoria calculada y sus resultados. Se evita preparar las demás resoluciones del MDT. Los proyectos anteriores siguen siendo legibles.
- **Método racional** y **Máximos** se abren a la derecha del mapa. Con punto y periodo válidos, el primero calcula variables intermedias y caudal, y el segundo consulta el caudal. Análisis de cuenca deja visible el título de la consulta.
- Al abrir **Reclasificación**, se muestra la clasificación automática o la revisión guardada y se comparan el P₀ inicial y el posincendio. Si solo tienes la divisoria y las imágenes, el cálculo usa MDT25 del IGN, CLC2000 y HYSOGs, y requiere conexión. La primera descarga nacional de CLC2000 puede alcanzar 250 MB. **Vincular cuenca…** permite usar los datos de tu proyecto en modo de lectura. Solo la confirmación en una cuenca abierta modifica el P₀ aplicado.
- **Guardar satélite** reúne las imágenes, las fechas, la configuración, las correcciones y el perímetro en un archivo `.hidrosatelite`. Espera a que termine el cálculo para incluir ambos rásteres de P₀. **Abrir** también recupera consultas y revisiones anteriores.
- En **Umbral Po**, puedes seleccionar un GeoTIFF externo de una banda en EPSG:25830. La rampa se aplica al abrirlo y la media se pondera por la superficie válida.
- En Windows, la consulta y el análisis minimizados se pueden mover, fijar con la chincheta, restaurar y cerrar.
- En **Clark y ModClark**, el botón superior **Guardar** reúne la cuenca y el episodio completo. Se ha retirado **Exportar ZIP**.

# HidroCAUMAX 1.0.4 · Cuenca y episodio en un solo proyecto

- **Guardar** y **Abrir** conservan en un único `.hidrocuenca` la malla, los métodos seleccionados, el P₀ original y el ajustado por humedad, el pluviograma, las fechas y los resultados.
- Los controles de fechas, horas e intervalos ocupan dos filas. El resumen de lluvia se muestra en una línea y la casilla de lluvia acumulada aparece dentro del gráfico.
- El recálculo automático viene activado en consultas nuevas y se recuerda la elección al abrir un episodio.

# HidroCAUMAX 1.0.3 · Instalación en Windows

- El instalador EXE incorpora HidroCAUMAX al perfil `default` de QGIS 3 y registra el desinstalador en Windows.
- Al desinstalar se conservan los datos de `C:\HidroCAUMAX`, las copias de seguridad y el complemento oficial CAUMAX. También se ofrece la instalación mediante ZIP.

# HidroCAUMAX 1.0.2 · Capas de referencia e hidrogramas

- **Limpiar** conserva **CAUMAX_CAPAS**, **HidroCAUMAX · Capas de referencia** y **Google Terrain**.
- Clark permite guardar el episodio completo. Los gráficos de lluvia, escorrentía y caudal comparten el eje temporal y tienen escalas independientes.

# HidroCAUMAX 1.0.1 · Usos del suelo con SIOSE AR

- Se revisa la clasificación de prados y cultivos pratenses con SIOSE AR y la interpretación de la información de siega de campañas anteriores.
