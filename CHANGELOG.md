# HidroCAUMAX 1.0.5 · Guardado de cuencas, caudales y Satélite

- En **Reclasificación**, **Guardar satélite** conserva la consulta y las correcciones aunque QGIS sustituya la capa de la divisoria. Al volver a abrir el archivo `.hidrosatelite` se recupera la revisión guardada.
- **Guardar** conserva la última divisoria calculada y sus resultados. Se evita preparar las demás resoluciones del MDT. Los proyectos anteriores siguen siendo legibles.
- **Método racional** y **Máximos** se abren a la derecha del mapa. Con punto y periodo válidos, el primero calcula variables intermedias y caudal, y el segundo consulta el caudal. Análisis de cuenca deja visible el título de la consulta.
- **Clasificar imágenes** muestra la propuesta automática y compara el P₀ inicial con el posincendio. Si faltan los umbrales, **Vincular cuenca…** permite leer el proyecto de la misma divisoria sin modificar el mapa.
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
