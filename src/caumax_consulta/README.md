# HidroCAUMAX v.1.0

Complemento auxiliar para **CAUMAX 3.0 y QGIS 3 con Qt 5**. Incluye procesamiento con TauDEM, exportación de MDT, direcciones y red, curva hipsométrica, los seis cuantiles originales, **P₀ y precipitación máxima diaria de la cuenca**, e interpretación automática local. Las pruebas reproducibles se encuentran en la carpeta `tests` del repositorio.

[Manual de usuario](docs/manual/Manual_HidroCAUMAX_v1.0.pdf) · [Últimas cinco versiones](CHANGELOG.md) · [Descargas](https://github.com/jmdiez2026/HidroCAUMAX/releases/latest)

<!-- La versión técnica del paquete es **1.0.370** y la identificación visible es **HidroCAUMAX v.1.0** -->

## Novedades de la versión 1.0.5

- Si abres el **Visor 3D** desde un gráfico de **Cuenca delineado**, elige la malla en **MDT** y guarda el **Informe PDF** desde la segunda fila. Ajusta **Amplitud** en el gráfico de origen de **Altimetría** o de **Rásteres Morfología y Drenaje**. El visor del perfil longitudinal conserva la tabla en **Resultados**.
- En el **Visor 3D** general de **Cuenca delineado**, **Informe PDF** está en la primera fila, a la derecha de **Resolución MDT**. **Resultados** pliega la tabla, los estadísticos y la interpretación IA. **Umbral ≥** selecciona los valores iguales o superiores al que indiques. Al activarlo se limpia la selección anterior de una fila. En Altitud, Pendiente D8, TRI de Riley e Hipsometría calcula las hectáreas y el porcentaje de superficie válida sobre la malla de análisis. En IC-5.2 y SNCZI, **Dimensiones** selecciona anchuras. En Geomorphons filtra por superficie de cada forma. En Pfafstetter filtra por área o longitud interior, según la métrica elegida. La gráfica, las vistas 2D y 3D y la capa GeoTIFF vinculada reflejan el umbral y conservan el encuadre de QGIS. **Mostrar todo** lo desactiva.
- Haz clic derecho sobre el dibujo del **Visor 3D** y elige **Guardar imagen** para exportar el mapa 2D o 3D como PNG con el triple de píxeles por lado. Al elegir un **MDT de exportación** de 25 o 5 m más fino, se recalcula la morfología, tabla, gráfica e imagen a la resolución seleccionada antes de guardar.
- En **Cuenca delineado → Visor 3D → Fondo → Sentinel-2**, la fecha de referencia admite **Antes** y **Después** (15 y 0 días al empezar). **Imagen** ofrece las adquisiciones UTC de la zona visible en 2D o 3D. La lista se actualiza al cambiar el intervalo o la vista y conserva la fecha elegida mientras esté disponible.

- En **Cuenca delineado → Visor 3D**, el dibujo empieza con la malla activa. Elige **25x25 m**, **5x5 m** o **2x2 m** según la cobertura y el tamaño de la ventana. El relieve se actualiza en 2D, 3D y en la capa vinculada de QGIS. La malla de análisis y sus estadísticas siguen siendo las del cálculo.

- Si fallan las teselas de **Google Terrain** al cargar la cartografía de inicio o en **Cuenca delineado**, HidroCAUMAX activa **Relieve sombreado · Topónimos IGN**. El lienzo usa **EPSG:25830** y conserva el centro geográfico y la escala. Si aún no hay vista, la cartografía de inicio encuadra la Península y Baleares.

- En **Cuenca delineado → Fondo → Sentinel-2 · Color verdadero**, fija el último día en **Fecha final**. **Días de búsqueda** admite de 1 a 90 días hacia atrás, incluido el elegido. Con el 15 de julio y los 15 días predeterminados, la búsqueda abarca del 1 al 15 de julio. **Imagen** muestra las fechas UTC con imágenes Sentinel-2 L2A de la zona visible y selecciona la más reciente. Si eliges otra, HidroCAUMAX la conserva mientras siga disponible. Al cambiar el intervalo o la zona, la lista se actualiza sin mover el mapa. La vista admite hasta 400 km de lado.

- Pulsa **Delineado Cuenca** para abrir el selector de cierre en la esquina superior derecha de QGIS. Primero localiza la zona de estudio y después indica el punto de cierre. Al terminar el delineado, el selector se oculta y **Análisis de cuenca** ocupa la misma posición con el mismo ancho. Su borde inferior se ajusta al límite del área útil, por encima de la barra de tareas. Con una cuenca delineada, puedes retomar el análisis después de pulsar **Cerrar**. Pulsa **Delineado Cuenca** y después **Análisis Cuenca**.

- En **Cuenca delineado**, **Vista inicial** encuadra España peninsular. El mapa empieza en **Desplazar**. Pulsa **Con el ratón** para marcar el cierre y **Esc** para volver a la mano. **Clasificación Cuencas** empieza en **No**. Activa los tramos en cian, las subcuencas en rosa o ambas capas del WMS del MITECO. El fondo admite las capas del proyecto, Google y el relieve sombreado del IGN con topónimos y vías.

- En **Cuenca delineado → Visor 3D**, el enlace con QGIS se activa al abrir el visor. Un clic en el mapa de QGIS, la vista 2D o 3D, la gráfica o la tabla actualiza la selección y conserva el encuadre. Pulsa **Esc** en el mapa de QGIS para pausar el enlace. En **SNCZI** e **IC-5.2**, pulsa **Ver en QGIS** y luego **Seleccionar en QGIS**. Los datos del perfil y la hipsometría se leen en sus gráficos.

- En **Visor 3D → Geomorphons**, explora diez formas del relieve con áreas y porcentajes en una gráfica y una tabla vinculadas al mapa 2D o 3D.

- En **Visor 3D → Pfafstetter · MITECO**, consulta la cuenca principal, las subcuencas y los ríos de la clasificación oficial española. El WMS identifica el cierre y dibuja el entorno. Las geometrías WFS permiten medir en QGIS la superficie y la longitud de cauce dentro de la divisoria. Pulsa una barra, una fila o el mapa para localizar el tramo. En la vista 3D independiente, usa **Hidrología → Consultar Pfafstetter**.

- En el **Visor 3D** general, **Amplitud** ajusta las clases de altitud. **Auto** recupera el cálculo automático. Ajusta la amplitud de los rásteres enlazados desde **Análisis de cuenca**. En **Cuenca delineado**, **Curvas de nivel** empieza marcada y el **Intervalo** se calcula con el desnivel. Marca **Etiquetas** para rotular las cotas.
- Debajo de la tabla, **Estadísticos** muestra la media, la mediana, los extremos y los percentiles 25 y 90 de las variables continuas. **Interpretación IA** se actualiza al cambiar la vista, los intervalos o el MDT. Pollinations recibe automáticamente un resumen numérico, sin coordenadas, mapas ni archivos.
- En **Visor 3D**, pulsa una zona del mapa, una barra o una fila. En **Cuenca delineado**, el resaltado amarillo claro empieza con un **85 % de transparencia**. Con fondo, los colores de las clases, incluido el verde, tienen un **75 % de transparencia en 2D** y un **83 % en 3D**. El amarillo sustituye al tono de la clase en las zonas seleccionadas para que se vea más del fondo. **Transparencia** ajusta el resaltado del **0 %** (opaco) al **100 %**, valor al que vuelve a verse la rampa de clases. Las dos columnas de la derecha centran sus encabezados y valores. **Área (ha)** muestra tres decimales y **% válido**, dos. En **SNCZI** e **IC-5.2**, el resaltado rosa claro empieza con un **15 % de transparencia**. La gráfica acerca los títulos a los ejes y ajusta la densidad de sus marcas enteras al espacio disponible.

- En **Cuenca delineado → Visor 3D**, el selector muestra **Pfafstetter · MITECO**, **Altimetría**, **Hipsometría**, **Pendiente**, **TRI**, **TPI**, **Geomorphons** y **Dirección flujo D8** en ese orden. Al elegir uno de los cinco rásteres, se activa su capa en QGIS y se actualizan el gráfico y la tabla de Análisis de cuenca. El visor usa la misma capa y la misma rampa.

- En el **Visor 3D** abierto desde los gráficos de **Cuenca delineado**, elige la **Vista** 2D o 3D y el **Fondo** por separado. Puedes usar **Relieve de la cuenca**, **Google Satellite**, **Google Relief**, **Sentinel-2** con fecha o **Sin fondo**. El visor general ofrece también **Relieve de la zona** y **Relieve sombreado multidireccional**. **Buffer** muestra la franja de terreno alrededor de la divisoria y parte de 1 km cuando lo marcas.
- Arrastra con el botón derecho o activa **Voltear en 3D** y arrastra con el izquierdo. Usa la rueda para acercar o alejar y el icono **Encajar** para ver la cuenca completa. En 3D, mueve el ratón hacia arriba o abajo para inclinar la cuenca y cruza la vista cenital para observarla desde el lado opuesto. Con **Mayús** y arrastre horizontal, gírala sobre el eje de la vista. Mantienes el encuadre de QGIS.

- En **Cuenca delineado → Supervisado**, la exploración pasa de 100 m a las mallas nativas del IGN de 200 o 500 m según la extensión y el coste de descarga. Si el clic cae junto a un cauce, sigue su conexión D8 antes de estimar el tamaño de la cuenca. Hasta 50 km² propone un cierre a 25 m. Las cuencas mayores conservan la malla explorada y se pueden afinar en **Análisis de cuenca → Resolución MDT**, con un paso a 200 m desde MDT500.

- En **Satélite → Lluvia radar → Línea temporal**, cada hora UTC distingue lluvia o eco, ausencia de señal detectable y datos insuficientes. Pulsa una observación para ver su imagen.
- **Hidráulica**, en la segunda fila de **Módulos HidroCAUMAX**, abre con la divisoria, el MDT, la red D8 y el cierre. El menú **13. Hidráulica…** permite abrir una cuenca guardada.
- El visor web de la cuenca alterna entre planta **2D** y relieve **3D**, con escala vertical de **1,5×** y **2×** entre las opciones.

- En una secuencia de **AEMET PPI**, pulsa **Combinar AEMET + OPERA**. Descarga las intensidades de OPERA y reparte sus láminas en una malla fina con el patrón de AEMET. Permite generar lluvia en intervalos de 10 o 15 min, revisar los huecos y exportar el resultado a HEC-DSS.

- En **Satélite → Secuencia → Exportar HEC-DSS**, prepara la lluvia distribuida para ModClark en HEC-HMS. Exporta láminas en mm en un DSS-7, una ficha de mallas, un control de simulación en UTC y un informe de cobertura. Permite conservar la rejilla, alinear con un GeoTIFF o usar SHG.

- En **Satélite → Lluvia radar**, elige AEMET, OPERA o EURADCLIM. Se indican la institución, la unidad, la malla y el intervalo. OPERA descarga rásteres numéricos. Para EURADCLIM importa un archivo descargado desde Copernicus CDS.
- En **Satélite → Secuencia**, reúne de 3 a 120 imágenes. Puedes animar el mapa y la media de la cuenca, guardar los GeoTIFF y el CSV, exportar MP4 con FFmpeg y solicitar una interpretación por imagen y otra global.

- En el **Paso 2** de **Cuenca delineado**, puedes usar **Con el ratón**, introducir **Coordenadas** con su SRC o elegir un registro en **SHP punto** y pulsar **Delinear cuenca**.
- En **Cuenca delineado**, **SHP punto** se abre dentro del selector. El cierre elegido se muestra con un marcador temporal en el mapa, sin incorporar capas ni grupos de referencia. Al abrir proyectos QGIS, se retiran los grupos antiguos **HidroCAUMAX · Referencias del cierre** creados por el selector y se conservan los archivos de origen.
- En el modo oficial MITECO, el mapa distingue el clic exacto con una cruz roja y el cauce D8 cercano con un círculo azul. Puedes conservar el clic o aceptar la propuesta. En **Análisis de cuenca → Resolución MDT**, elige una malla más fina según la cobertura.
- **Oficial MITECO** consulta por bloques el [D8 oficial de MITECO y CEDEX](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/mdd-25x25.html) a 25 m y obtiene después las cotas de la cuenca y un halo de una celda. La cobertura pública D8 se limita a territorio español. Si el clic tiene poca aportación, puedes conservarlo o probar un cauce cercano.
- **Cuencas pequeñas, a partir de MDT05** calcula la red a 5 m con cotas nativas del IGN/CNIG. Amplía el terreno si la divisoria alcanza un borde. Pulsa la **i** de **MDT de base** para comparar los tres procedimientos.
- Al aceptar una divisoria, se abre **Análisis de cuenca** con Morfología, Lluvias Máximas, Agroclimático, Umbral Po y Escorrentía SCS. **Satélite** e **Hidrograma** utilizan esa misma cuenca. En los análisis IC-5.2 y SNCZI, **Agroclimático** también sigue a **Lluvias Máximas (Pd-T)**.
- En **Cuenca delineado → Análisis de cuenca → Agroclimático**, marca las variables en la primera columna. **Recortar**, **Exportar**, **Rampa**, **Editar** y **Buffer** comparten la fila de controles. Justo debajo de la tabla, **Interpretación IA** muestra de inmediato un resumen local con los valores disponibles de las variables marcadas. El texto se actualiza al cambiar la selección y cuando responde Pollinations.
- En **Cuenca delineado → Análisis de cuenca**, el selector ofrece **500, 100, 25, 5 y 2 m**, además de **200 m** cuando el delineado parte de MDT500. El MDT500 es nativo del IGN y el de 100 m promedia bloques de **4 × 4 celdas del MDT25**. Los proyectos anteriores recuperan su resolución guardada, incluidas las mallas de 1 y 0,5 m.
- **Módulos HidroCAUMAX**, encima de **Manejo Proyecto**, reúne en la primera fila **Satélite**, **Hidrograma**, **Método Racional** y **Consulta de máximos**. En la red CAUMAX, el tramo negro de 10 a 50 km² habilita **Método Racional** si el área delineada es inferior a 50 km². El tramo violeta de más de 50 km² habilita **Consulta de máximos**. Fuera de la red, ambos botones quedan desactivados.
- El archivo `.hidrocuenca` conserva el MDT activo y el último cálculo IC-5.2 de esa divisoria. Si cambias el P₀, la lluvia o el período, vuelve a abrir **Método racional** para actualizar el caudal.
- Si la cuenca activa tiene hasta **50 km²**, abre **Qp · Método Racional** en la barra y elige la opción con fondo verde claro, por ejemplo **Usar cuenca delineada · 3,11 km² · MDT25m**. El menú muestra el área con dos decimales y comprueba el límite antes de redondear. Desactiva **Suavizada** para usar la divisoria de las celdas D8. Para calcular el caudal, CAUMAX exige un área **inferior a 50 km²**.
- En **Qci-n · SNCZI**, **Usar cuenca delineada** identifica el área y el MDT para la consulta de máximos. En el Método racional, **Guardar** y **Análisis Cuenca** conservan el proyecto de origen. El ajuste de HidroMET y la consulta puntual de las capas del SNCZI se guardan por separado. **Guardar Divisoria** identifica la celda del MDT cuando se puede verificar.
- **Satélite** permite aplicar el P₀ supervisado al análisis coincidente. **Hidrograma** recupera el episodio vinculado a la cuenca abierta y guarda los cambios del análisis junto con la simulación.
- En **Morfología → Visor 3D**, mide el eje y las anchuras, selecciona intervalos de altitud, pendiente y TRI en el mapa y compara la hipsometría y la clasificación Pfafstetter modificada del MITECO. Puedes exportar PDF y CSV desde los tres accesos al análisis.
- En **Cuenca delineado → Lluvias Máximas (Pd-T)**, pulsa **Abrir HidroMET** debajo de la columna amarilla **Pd-Externo (mm)** y abre el proyecto `.json` guardado en **Ajuste F.D. Extremos** de HidroMET. Los pares T–Pd del ajuste elegido rellenan los periodos coincidentes que tengan la celda vacía. La media Pd(T), la consulta T(Pd) y la gráfica **Pd vs. T** comparan CEDEX y Externo. Pulsa una entrada en la leyenda de la derecha para mostrar u ocultar su serie.
- En **Escorrentía SCS**, selecciona el **Pluviograma de cálculo**. **Sintético** usa la IDF y el factor de torrencialidad de **Lluvias Máximas**. **Tc [L10-85]** toma el tiempo de concentración del tramo central como duración. La serie de escorrentía aparece activa al abrir este modo.
- **Definido por Usuario** permite indicar el número de intervalos y una duración común o distinta por fila. Pulsa el encabezado **P (mm)** y pega la precipitación incremental desde el primer intervalo. Si la lista empieza con un encabezado de texto, se omite. Usa 0 para un intervalo seco. En ambos modos, elige la **Humedad antecedente** y consulta el P₀ básico y el aplicado. **Guardar pluviograma** guarda el CSV del modo activo.
- En **Lluvias Máximas**, elige el período y el escenario del CEDEX. Haz clic derecho en el gráfico para **Exportar XLS**. **Aplicar Ccc al Método Racional** guarda la elección para el próximo cálculo de cierre libre y aparece junto a **Restaurar Ccc**. **Consulta de máximos** consulta el SNCZI en las coordenadas del cierre y muestra el perfil de la cuenca. Si el punto carece de dato, el cierre y el caudal IC-5.2 se conservan.
- **MDT de 2×2 m** busca hojas del CNIG en Descargas y en la carpeta de resultados MDT02. Comprueba los servicios autonómicos según la zona. Usa cotas de 2 m en Castilla y León, Navarra y Cataluña, y la media de cuatro cotas de 1 m en Andalucía, Euskadi y la Comunitat Valenciana. Si falta cobertura, consulta el aviso de hojas MTN25 y pulsa **Abrir MDT02 del CNIG…**. Tras descargarlas, vuelve a marcar 2 m o selecciona los archivos manualmente.
- **Nuevo cierre** retira del mapa y del disco el delineado y los archivos de trabajo. Abre el selector **Cuenca delineado** para elegir otro punto. En el selector, **Borrar** limpia el delineado conservando el encuadre. Se conservan los proyectos guardados, las exportaciones y las capas de referencia o compartidas.
- En **Cuenca delineado**, QGIS muestra la divisoria y el curso principal del MDT activo, también al abrir una cuenca guardada. El relieve se consulta en **Vista 3D**. El MDT y el D8 quedan disponibles para el cálculo.
- Cada delineado finalizado sustituye al anterior. Se retiran sus capas de QGIS y se borran sus archivos de trabajo. Las exportaciones y las fuentes compartidas se conservan. Si un archivo de relieve antiguo está bloqueado al retirar su capa, HidroCAUMAX reintenta borrarlo.
- Los botones **Nuevo cierre**, **Guardar cierre**, **Guardar divisoria**, **Flujo D8** y **Vista 3D** aparecen en una sola fila. **Resolución MDT** y **Edición de la Divisoria** aparecen sin marcos y sus controles usan la misma tipografía. **Transparencia** regula solo el relleno, que desaparece al 100 %. **Contorno** y **Malla** gobiernan sus líneas y empiezan marcados. **Malla** recuerda su estado por resolución. Las coordenadas se leen después de **Suavizado** en formato **Cierre X831262.50 Y4675487.50 EPSG25830**. **Grado** está debajo de la casilla. A la izquierda, el botón STOP **Cancelar delineado** detiene el cálculo y recupera la última cuenca activa. El área y el perímetro se consultan en **Morfología**. Las casillas muestran la unidad una vez, como en **500x500m**.
- En **Morfología** de **Cuenca delineado**, la tabla morfométrica presenta 23 parámetros, desde la resolución de celda hasta el TRI. **J** divide el desnivel máximo de la cuenca H por la longitud total del curso principal L, ambos en metros. **JL** y **J10-85** promedian las pendientes por celda del curso completo y de los centros entre el 10 % y el 85 % de L. Cada pendiente interior divide el desnivel entre las celdas vecinas aguas arriba y abajo por la distancia recorrida entre sus centroides siguiendo el cauce D8. **S** promedia las pendientes D8 de la cuenca. **DD** divide la longitud de la red D8 por el área de la cuenca. Por defecto se siguen las direcciones D8 desde las cabeceras de la red oficial Pfafstetter del MITECO hasta el cierre. Los tramos compartidos se cuentan una vez y la fila muestra **[Pafstetter MITECO]**. En esta pestaña, marca **Umbral inicio de cauce** bajo la tabla para fijar el área en km² con dos decimales en el MDT activo. Si falla el ajuste con la red oficial, se aplica el umbral recomendado. Los dos modos por área muestran el umbral aplicado entre corchetes. Las filas compactas muestran cada nombre en una línea. La columna **Parámetro** gana hasta un 10 % de ancho según el espacio disponible. El área (km²), el perímetro (km) y las longitudes L y L10-85 (km) se muestran con cuatro decimales. El número de celdas usa puntos de millar, como 14.957.130. Recorre la tabla con la rueda sin barra vertical. Selecciona celdas y pulsa **Ctrl+C**. El menú del botón derecho permite **Copiar tabla** con encabezados. Debajo, **Interpretación IA** resume la morfometría en un párrafo y termina con los tiempos de concentración disponibles. Emplea coma decimal y se actualiza al cambiar el MDT.
- En **Curva Hipsométrica** de **Cuenca delineado**, el campo **Intervalo** tiene un 10 % menos de altura. Al marcar **Curvas de Nivel** se activa **Etiquetas**.
- En **Cuenca delineado**, **Altimetría** reúne el histograma y la **Tabla hipsometría**. **Amplitud** avanza de metro en metro y comparte el intervalo de las curvas de nivel. **Vista 3D** abre Altitud y el **Visor 3D** de la curva abre Hipsometría. La franja de cada barra se señala en QGIS con su color. La franja resaltada en QGIS desaparece al retirar el puntero del histograma o de la tabla. Al pulsar una cota en la curva, se activa por separado el sombreado amarillo y se resalta en violeta el curso principal hasta el primer cruce. El recuadro muestra altitud, área por encima y abscisado. La interpretación altimétrica aparece bajo la curva y la morfométrica, bajo el perfil longitudinal.
- En **Cuenca delineado**, la cota del cierre fija **Hmín** para el desnivel, las curvas hipsométricas absoluta y adimensional, el índice y los estadísticos de altitud. Las celdas por debajo del cierre se contabilizan a esa cota con toda su superficie. Las tablas y las exportaciones de hipsometría usan la misma referencia.
- El menú del botón derecho de **Curva Hipsométrica** permite copiar las tablas absoluta y adimensional, copiar la gráfica actual a 2400 px de ancho y exportar un libro con dos hojas y gráficos vinculados.
- En **Cuenca delineado**, el **resaltado vinculado al pasar el ratón** empieza apagado al abrir o reabrir el análisis. Pulsa una cota de la **Curva Hipsométrica** para activarlo. Al mover el puntero se actualizan la curva, el área amarilla y el tramo del curso principal. La vista previa se retira al salir de la curva o de la cuenca. El siguiente clic en una cota retira el recuadro y apaga el resaltado.
- Debajo de **Curva Hipsométrica** de **Cuenca delineado**, **Interpretación IA** abre con la media y mediana de altitud, mínimo, máximo y percentiles 90 y 25. Describe el relieve y la forma adimensional del MDT activo en ambas vistas.
- **Rásteres Morfología y Drenaje** queda al final de **Morfología**, bajo el perfil longitudinal. Cambia la amplitud de las variables numéricas y copia los datos de **Tabla de resultados**. **Auto** calcula **Amplitud** y **Transp.**, a su derecha, ajusta la transparencia de la capa. **Rampa** aparece a la derecha del porcentaje de área y ofrece cinco paletas por variable, realza los extremos de las escalas numéricas y sincroniza sus colores en las cuatro vistas. **Pendiente (D8)** usa un eje lineal. Si hay una cola extrema, **Rango completo** muestra todos los intervalos. Al señalar una clase, QGIS muestra únicamente sus celdas y el **Visor 3D** muestra el ráster completo. Desde el gráfico o la tabla, un clic fija la clase y otro clic en la misma recupera el ráster completo en QGIS. **Visor 3D** abre la capa del gráfico en **Ráster de morfología y drenaje**. Haz clic derecho en el gráfico para **Exportar XLS**.
- **Revisar cierre** abre bajo la barra de avance, a la derecha. Arrastra un borde o una esquina para redimensionar el diálogo.
- En **Método racional**, marca **Cuenca pequeña · MDT25** y pulsa **Seleccionar en mapa** para calcular el caudal de un arroyo fuera de la red negra. HidroCAUMAX delimita la cuenca desde la celda de 25 m del clic y conserva la configuración de CAUMAX.
- En **Funciones de distribución** de [HidroMET](https://hidromet-esp.streamlit.app), pulsa **Exportar para HidroCAUMAX**. En **Método racional**, usa el botón del icono azul junto al enlace a la serie histórica para abrir el archivo `.hidromet`. Pulsa **Abrir** en modo normal o **HidroMET** en **Modo Manual**. Compara Gumbel, SQRT-ET máx y Log-Pearson III para tu periodo de retorno. Elige un ajuste, el máximo, la media o el mínimo.
- **CEDEX** sigue siendo la fuente inicial. Puedes editar Pd-T con cualquiera de las fuentes, borrar la sustitución para recuperar el valor de cálculo o volver a CEDEX desde el selector. El proyecto conserva los ajustes de la estación sin depender del fichero original.
- **SIOSE-AR** informa del avance de la descarga de recintos y reduce las consultas al servicio al recuperar la cobertura de la cuenca.
- **Satélite** y **Umbral P₀** de Método racional y Caudales máximos comparten el editor de polígonos. Cierra con doble clic o Intro y elige una clase de color o un valor en mm. Esc cancela el trazo. En el ráster de P₀ se incluyen las celdas válidas cuyo centro queda dentro. El historial viaja con la copia editada en el proyecto `.hidrocuenca`.
- En **Supervisada → Por polígono**, dibuja a mano alzada o por puntos. Con **Seguir borde**, haz clic dentro de un polígono, sal y vuelve a entrar. El contorno se cierra entre los cruces. Revisa la figura antes de aplicar la clase.
- El **Historial de polígonos** relaciona cada fila con un contorno numerado. Puedes localizarlo, modificar su clase, revertirlo o recuperarlo. **Guardar satélite** conserva el historial en el `.hidrosatelite`.
- En **Satélite**, las 16 opciones de Forestal y Meteorología muestran el tamaño de píxel al final del nombre, por ejemplo **Sentinel-2 · Color natural · 10×10m**. El selector **Píxel** permite elegir la malla de salida. El detalle real depende del sensor y del producto.
- Al recuperar un **.hidrosatelite** con revisión, puedes cerrar y volver a abrir **Reclasificación** sin perder el perímetro guardado mientras se calcula el P₀.
- El **Manual de usuario** incluye la elección de IGME o HYSOGs, la supervisión de incendios y cómo conservar juntos el pluviograma manual de Hidrograma y los bloques sintéticos de Análisis Cuenca.
- **Satélite** se abre sin Análisis Cuenca. Elige **Indicar con ratón (500x500m)** para marcar el cierre en el mapa o **Abrir proyecto** para usar la divisoria de un `.hidrocuenca` o recuperar las imágenes de un `.hidrosatelite` o `.hidrosat`.
- En **Hidrogramas**, el botón **Exportar XLS** ocupa el 90 % de su altura anterior.
- En **Reclasificación**, **Guardar satélite** conserva la consulta y las correcciones aunque QGIS sustituya la capa de la divisoria. Al volver a abrir el archivo `.hidrosatelite` se recupera la revisión guardada.
- **Guardar** conserva la última divisoria calculada con sus datos y resultados. No calcula las otras resoluciones disponibles del MDT. Para conservar dos resoluciones, guarda cada una en un archivo distinto.
- Al abrir una consulta con punto y periodo válidos, **Método racional** calcula las variables intermedias y el caudal. **Máximos** consulta el caudal del periodo seleccionado. Ambas ventanas se alinean con el borde derecho de QGIS y la parte superior del mapa. **Análisis Cuenca** se sitúa justo debajo del título de la consulta.
- Al abrir **Reclasificación**, se muestra la clasificación automática o la revisión guardada y se comparan el P₀ inicial y el posincendio. Si solo tienes la divisoria y las imágenes, el cálculo usa MDT25 del IGN, CLC2000 y HYSOGs, y requiere conexión. La primera descarga nacional de CLC2000 puede alcanzar 250 MB. **Vincular cuenca…** permite usar los datos de tu proyecto en modo de lectura. Solo la confirmación en una cuenca abierta modifica el P₀ aplicado.
- En **Umbral Po**, marca **Capa externa (tif • EPSG25830)**. Elige un GeoTIFF de una banda en milímetros, sin rotación y con el norte arriba. El cálculo incluye los ceros y descarta los píxeles sin datos.
- En Windows, arrastra por el título la barra de la consulta o del análisis minimizado. La chincheta bloquea su posición y el doble clic restaura la ventana.

## P₀ con SIOSE AR

Los recortes de P₀ se cargan como GeoTIFF en milímetros. El nombre de la capa indica el origen y el grupo hidrológico empleado, con el prefijo **HidroCAUMAX · Umbral Po interno**. Los sufijos son **CLC-IGME**, **CLC-HYSOGs**, **SIOSE-IGME** y **SIOSE-HYSOGs**.

En SIOSE, **Editar** abre el editor del ráster celda a celda. **Rampa → Escala común de P₀…** permite comparar las fuentes con la misma paleta y límites en milímetros. Los polígonos del WFS quedan disponibles en el árbol de capas como inventario de partida.

En **Umbral Po**, marca **HidroCAUMAX SIOSE-AR**. Si el servicio del IGN interrumpe la descarga, pulsa **Reintentar P₀**. El complemento conserva las páginas verificadas y vuelve a aumentar el tamaño de las peticiones cuando el servicio se recupera. Los recortes incompletos siguen pendientes hasta comprobar su cobertura.

En **Ajustar uso**, revisa la campaña del cultivo declarado y el origen de la propuesta. En los herbáceos, una declaración SIGPAC por sí sola conserva la hipótesis inicial. Si coincide con la familia CLC2018, el resultado sigue siendo provisional. La tabla distingue la superficie a la que se asignan **0 mm en A, B, C y D**. Descuenta la franja exterior y pondera cada componente por su porcentaje en el polígono.

[Cómo se comprueba la cobertura y se interpreta el P₀](https://github.com/jmdiez2026/HidroCAUMAX/blob/main/docs/siose_campana_y_cobertura.md)

## Resolución del MDT y comparación de P₀ tras un incendio

En **Método racional**, al cambiar la resolución del MDT o la capa de **Umbral Po**, se ejecuta **Calcular variables intermedias** y se actualiza el caudal. Si cambias ambos a la vez, se hace un solo cálculo cuando estén disponibles los datos de la cuenca activa. El modo manual conserva su funcionamiento.

**Análisis Cuenca** ofrece la malla de **100m×100m** entre 500 y 25 m cuando hay cobertura verificada del MDT25 y motor hidrológico disponible. Cada celda de 100 m representa la elevación media de un bloque de 4 × 4 celdas del [MDT25 del CNIG](https://centrodedescargas.cnig.es/CentroDescargas/mdt25-segunda-cobertura). La procedencia se conserva en los metadatos. Cambiar la resolución vuelve a calcular el drenaje y puede modificar la divisoria, la superficie y los valores medios de la cuenca.

En **Satélite**, termina la supervisión y utiliza **Generar capa P₀ supervisado** para comparar la cuenca antes y después de la reclasificación. El visor utiliza los dos rásteres del grupo hidrológico activo sobre la misma malla. La selección de un máximo, mínimo o promedio entre métodos solo afecta a la media que se aplica al cálculo hidrológico.

- **Cortina**, **Lado a lado**, **P₀ inicial** y **P₀ supervisado** comparten escala y ampliación. En **Diferencia** los valores negativos indican que el umbral ha descendido.
- **Zona** permite analizar la cuenca, la zona quemada y el resto cuando tienen superficie. Las medias ponderan el área válida común. Las celdas que cruzan el perímetro contribuyen a cada zona según el área que ocupan. **Tolerancia** fija el intervalo considerado estable en el resumen y en el CSV.
- **Guardar P₀ inicial (.tif)** y **Guardar P₀ supervisado (.tif)** conservan toda la cuenca, la referencia espacial, la malla y los valores sin datos. Se puede guardar antes de adoptar el cambio.
- Para cambiar el valor aplicado, pulsa **Aplicar P₀ supervisado** y confirma. Al finalizar el reprocesado, **Umbral Po** muestra la nueva media y QGIS activa la capa **Umbral Po interno CLC** con el sufijo **Reclasificado** en **HidroCAUMAX · Umbral Po**. La rampa de ceniza, rojos, ámbar y verdes representa el umbral en milímetros. Consulta la severidad del incendio en dNBR. Al restaurar el escenario inicial se recupera la paleta habitual.

Al guardar el proyecto tras aplicar el P₀ supervisado, se conservan el perímetro, las fechas y la media revisada. El proyecto portátil **.hidrocuenca** incluye también el ráster. Para recuperar una revisión de una sesión anterior, usa **Abrir**, selecciona el ZIP o el archivo **revision.json** y vuelve a aplicar el P₀ en la misma cuenca.

En **Umbral Po**, pulsa **Recortar** para mostrar la capa seleccionada con la divisoria activa. **Editar** se habilita cuando la copia recortada está disponible. Si falta espacio, los controles de transparencia y fondo de satélite pasan debajo de los botones.

## Guardar y abrir una consulta de Satélite

El archivo **.hidrosatelite** se guarda por separado del **.hidrocuenca**. Si aplicas el P₀ supervisado y quieres conservarlo en el análisis hidrológico, guarda también la cuenca.

Después de descargar las imágenes, pulsa **Guardar satélite**. El archivo **.hidrosatelite** reúne la consulta, los GeoTIFF y la reclasificación. Espera a que aparezcan los dos umbrales de P₀ para incluir sus rásteres. Usa **Abrir** para retomar la consulta, también si se guardó en **.hidrosat**.

## Supervisión de incendios en Satélite

Una clasificación nueva se abre en **Automática**, en modo de solo lectura. Al abrir una revisión guardada se muestra **Supervisada** con los cambios guardados.

- En **Por clase**, elige **Asignar clase** o **Revertir**. Para aceptar la propuesta sin cambiar los valores, selecciona la misma clase de origen y destino.
- En **Por polígono**, marca al menos tres vértices y elige **Confirmar** o **Revertir**.
- **Aplicar Re-clasificación** ejecuta la operación y confirma todos los píxeles válidos pendientes, también fuera de la selección. Actualiza la alternativa de P₀ y conserva la clasificación automática original. Las clases **Probable** y **Altamente probable** modifican el P₀ posincendio. Las otras dos conservan el P₀ de partida.
- Cuando **Aplicar P₀ supervisado** se ilumine en verde claro, púlsalo y confirma para usar la alternativa en la cuenca. Puedes consultar el perímetro en QGIS junto a **Transparencia**. Cambiar la transparencia o la vista conserva los resultados.

## Umbral de escorrentía de la cuenca

En **Capa de Grupos Hidrológicos**, las dos capas aparecen marcadas para comparar sus valores de P₀. El desplegable **Aplicar** selecciona **IGME-Permeabilidad** por defecto. Puedes elegir **HYSOGs** y guardar esa elección en el proyecto.

Al cambiar de fuente, la pestaña **Umbral Po** conserva en rojo y negrita las últimas medias de la misma consulta. Cada referencia indica el MDT empleado. Solo la fuente marcada interviene en el cálculo. Al completarse el nuevo ráster, se retiran de QGIS y del disco las copias de trabajo anteriores. Los originales, las ediciones, las exportaciones y los archivos protegidos por otros usos se conservan.

## Hidrogramas, hidráulica y gestión de resultados

- **Hidrograma ModClark** permite calcular Clark y ModClark, ajustar el P₀ según la humedad antecedente y exportar el pluviograma, la escorrentía y los hidrogramas a un libro XLS de tres hojas. El XLS requiere openpyxl en QGIS y Excel o LibreOffice para la conversión.
- En **Clark y ModClark**, el botón superior **Guardar** reúne la cuenca y el episodio en un único `.hidrocuenca`. **Abrir** recupera los parámetros, la humedad antecedente, el P₀ original y el aplicado, el pluviograma, las fechas, los datos espaciales y los resultados sin repetir el cálculo. También se pueden guardar borradores y abrir los ZIP de episodios anteriores.
- El **pluviograma manual** de Clark y ModClark conserva fechas, intervalos y cantidades. En los análisis originales de Método racional y Caudales máximos, la pestaña **Aguacero Bloques** mantiene su pluviograma sintético. Si vuelves a guardar la misma cuenca con el mismo MDT y P₀ de partida, el proyecto conserva también el episodio de Clark.
- El recálculo automático viene activado para las consultas nuevas después del primer cálculo. Al abrir un episodio se respeta la preferencia guardada.
- El gráfico separa la precipitación, la escorrentía y el caudal en tres escalas con el mismo eje temporal. ModClark indica la parte de la cuenca que genera escorrentía.
- En **Pluviograma de cálculo**, pulsa **Guardar pluviograma** (nube con disquete) para guardar la lluvia sintética o manual en un XLS de dos columnas. **Abrir pluviograma** (nube con carpeta) carga el XLS o un CSV de **Escorrentía SCS** como lluvia editable. El CSV usa la fecha y hora de inicio elegidas en ModClark. La lectura del XLS requiere `xlrd` en el Python de QGIS.
- Abre **13. Hidráulica** desde **Complementos → HidroCAUMAX**. Con el estudio abierto, elige el caudal punta del método racional para el perfil permanente o un hidrograma completo para simular una crecida. Define la longitud fluvial o marca un punto aguas abajo antes de preparar el MDT de 5 m y las secciones.
- En la simulación transitoria, el control de tiempo sincroniza los perfiles con la extensión del agua, el calado y la velocidad en QGIS. Las velocidades se interpolan entre las medias de las secciones del modelo 1D. Revisa la geometría, los límites del tramo y la rugosidad de Manning. El MDT puede ocultar el lecho sumergido.
- Al pulsar **Capas** o **HidroCAUMAX v.1.0**, las capas nuevas de **CAUMAX_CAPAS** quedan desmarcadas individualmente. Puedes activar cada capa desde el grupo. El orden, de arriba abajo, es **HidroCAUMAX · Capas de referencia**, **CAUMAX_CAPAS** y **Google Terrain** o el **Relieve sombreado · Topónimos IGN** si se activa como fondo. Volver a pulsar el logotipo conserva las capas que marcaste. Para cargar **CAUMAX_CAPAS** se necesita el complemento oficial CAUMAX.
- **Limpiar** en la barra principal conserva esos dos grupos y el fondo activo, también si ha cambiado a **Relieve sombreado · Topónimos IGN**. Retira las demás capas del árbol, incluidas las añadidas manualmente. Guarda antes los cambios pendientes. En **Detalles** revisa las capas y los archivos vinculados dentro de `C:\HidroCAUMAX` antes de confirmar **Limpiar y borrar**. El borrado es irreversible. Se respetan los archivos externos, los compartidos con capas conservadas y los ficheros ajenos a la operación. **Cancelar** mantiene intactos el mapa y los archivos.

El [manual de usuario](docs/manual/Manual_HidroCAUMAX_v1.0.pdf) explica Satélite en las páginas 64 a 67, el pluviograma en la página 72, la hidráulica en la página 77 y las equivalencias de SIOSE a CLC para los cuatro grupos hidrológicos en las páginas 78 a 85.

## Barra de herramientas HidroCAUMAX

**HidroCAUMAX v.1.0** busca actualizaciones, carga las capas oficiales de CAUMAX y completa las referencias de HidroCAUMAX que faltan. Para calcular el caudal punta, abre **Qp · Método Racional**. Para consultar el mapa de máximos, abre **Qci-n · SNCZI**. Pulsa **Abrir**, junto a **HidroCAUMAX v.1.0**, para recuperar un proyecto. **Satélite** está a la derecha de **Delineado Cuenca**. La barra también da acceso a **Hidrograma ModClark**, **Limpiar**, **Actualizar** y **Ayuda**.

Pulsa **Abrir** en la barra o en **Análisis de cuenca** de cierre libre. La sección **Ejemplos** reúne Basturs, Arroyo Berrocal y Arroyo Villalobón con sus datos de referencia. **Ver los valores de cálculo de los proyectos** muestra las magnitudes guardadas. **Abrir otro archivo…** permite seleccionar un `.hidrocuenca` o JSON propio.

En Windows, al minimizar una consulta de máximos, el Método racional o su análisis de cuenca, la barra compacta se sitúa junto a la otra ventana. Arrastra el título para moverla. La chincheta fija la posición y el doble clic restaura la ventana.

## Selección de resolución en Método racional

La fila «Resolución MDT» permite comparar **500 × 500 m · original CAUMAX** (referencia, sin nueva descarga ni red Esri-D8) con los MDT finos disponibles de 25 × 25 m y 5 × 5 m. Seleccionar una resolución disponible actualiza la divisoria visible de QGIS sin requerir «Generar capas D8». La referencia racional en vivo obtiene el área del análisis nativo de drenaje, incluso cuando no tiene un contexto de proyecto serializado, evitando el fallo `area_m2`. El cierre calculado por CAUMAX se conserva como referencia; el botón «Ajustar punto de cierre» ofrece un ajuste manual opcional para las resoluciones finas. Los controles Original, Suavizada y Grado utilizan el procedimiento de suavizado ya disponible. La selección de 500 m restaura la geometría de referencia del Método racional y no modifica el caudal nativo.

El recuadro inferior contiene una imagen GEA a la izquierda y, en una sola fila a su derecha, cuatro botones azules: «Calcular», «Guardar cuenca…», «Cuenca hidrográfica» y «Generar capas resolución mejorada», más «Limpiar capas» en rojo claro al extremo derecho. Los botones no repiten el logo. El botón «Calcular» original conserva su formato en la fila superior y calcula únicamente el caudal individual. La altura del diálogo se ajusta al contenido. Al descargar el complemento se retiran los elementos añadidos y se restaura el tamaño anterior si el usuario no lo ha cambiado manualmente. La interpretación morfológica se completa automáticamente al finalizar el cálculo y comparte criterios con el informe PDF.

La presentación inicial de Drenaje Esri-D8 muestra solo la red y el relieve. Después puedes activar manualmente el MDT o las direcciones; sus archivos y valores no cambian.

AEMET · precipitación (inventario histórico), Tramos de ríos · Pfafstetter y Corine Land Cover son capas directas del grupo general, sin un subgrupo intermedio. Los cuatro subgrupos restantes son Extensión zonas inundables, Peligrosidad de inundación · SNCZI, Caracterización agroclimática e IGME.

## Separador decimal en CAUMAX original

Con HidroCAUMAX activo, los campos numéricos de la ventana nativa **Método racional** se presentan y editan con **coma decimal** (por ejemplo, `14,750`, `5,306` y `346039,6`). La adaptación es reversible y se aplica solo a esa ventana mientras nuestro complemento está activo. Los controles y archivos originales de CAUMAX permanecen intactos.

Las entradas que CAUMAX recibe y las señales de sus controles nativos conservan el separador interno **punto** que exige su cálculo Python. Se evita así romper funciones como `float(txtArea.text())`, recálculos automáticos y comprobación de datos. No se introducen separadores de millares.

## Dos decimales en el caudal punta de Método racional

El resultado **Caudal (m³/s)** se muestra siempre con dos decimales y coma (por ejemplo, `10,35`). Cuando se pulsa **Calcular**, HidroCAUMAX observa el valor devuelto por la fórmula nativa `getFlow`, o el resultado nativo de interpolación para un período T introducido manualmente. Comprueba que corresponde al resultado aceptado y evita que CAUMAX pierda las fracciones al escribir su entero redondeado en el campo. La fórmula, el punto de cálculo, la lluvia y los coeficientes de CAUMAX original **no cambian**.

Las cifras que no pueden recuperarse de un cálculo anterior o de una variante de CAUMAX sin el cálculo observable no se inventan: se presenta el entero original con dos ceros decimales. La captura del valor preciso se realiza de manera reversible sobre el diálogo activo y permite que la cuenca y los informes asociados utilicen el Q aceptado con dos decimales.

## Tabla y gráfico de caudales del Método racional

El nuevo **Calcular con GEA**, situado abajo a la izquierda, ejecuta el cálculo nativo y, si se acepta el resultado, abre una ventana independiente con una tabla de **dos columnas** a la izquierda —T (años) y caudal punta (m³/s)— y el gráfico a la derecha. El **Calcular original no abre esta ventana**. Incluye T=2, 5, 10, 25, 100 y 500, además del periodo elegido en CAUMAX, sin duplicarlo si ya figura en la tabla. Los valores están centrados y los caudales se muestran con **dos decimales fijos y coma**; se conserva la precisión interna.

Las consultas inferiores **T→Q** y **Q→T** se calculan automáticamente al editar el valor, sin botones de estimación, y añaden sus resultados a la tabla y al gráfico. En cada recuadro, entrada y resultado están en una línea; el selector está junto a su etiqueta y admite como máximo dos decimales. La selección de una fila resalta su punto y la selección de un punto activa su fila. El gráfico ocupa 422×268 píxeles; el borde superior e inferior del área dibujada se alinean con la tabla. Admite rueda para zoom, arrastre y doble clic para restablecer la vista. Las casillas **Etiqueta**, **Cuadrícula** y **Escala logarítmica T** se agrupan a la izquierda. Se han retirado la fila de personalización y los textos inferiores de ayuda; las marcas de ambos ejes siguen siendo enteras.

El resultado aceptado se conserva exactamente. Los demás cuantiles se obtienen con las funciones originales de CAUMAX, la lluvia de la cuenca y los correctores de cada periodo. Las consultas adicionales interpolan Q linealmente respecto a log(T) entre los valores disponibles, incluido el resultado aceptado; no representan un nuevo ajuste GEV ni alteran los campos del Método racional. **Permitir extrapolación**, en Periodo → caudal, está desmarcado por defecto. Al marcarlo, T→Q puede prolongar la tendencia de los dos cuantiles extremos disponibles, siempre que produzca un caudal finito y no negativo. El resultado se identifica como extrapolado y la prolongación se dibuja discontinua. Al desmarcarlo se retiran esos puntos y se restauran los datos originales. Q→T sigue limitado al intervalo disponible. Si existen varias soluciones inversas o tramos de caudal constante se indican todas. Los periodos sin datos o excluidos por las restricciones regionales de CAUMAX se muestran como no disponibles.

## Capas de referencia

**Capas**, a la derecha de **Abrir**, carga CAUMAX y completa las referencias de HidroCAUMAX. Para alternar la carga y retirada de referencias usa **Complementos → HidroCAUMAX → Cargar o retirar capas HidroCAUMAX**. Si no hay referencias, se añade **HidroCAUMAX · Capas de referencia** como grupo independiente **inmediatamente encima de CAUMAX_CAPAS**. El grupo principal aparece abierto; las capas y subgrupos nuevos están desactivados y plegados. Si CAUMAX_CAPAS aún no existe, se coloca en la primera posición del árbol. Se respeta esta prioridad de dibujo aunque el proyecto utilice un orden de capas personalizado.

Al usar la acción del menú con referencias cargadas, se retiran de QGIS, incluida la capa Google Satellite gestionada por HidroCAUMAX aunque esté fuera del grupo. Si se pulsa mientras se están cargando, cancela la carga y retira las referencias incorporadas hasta ese momento. La siguiente pulsación vuelve a cargarlas. Esta alternancia conserva los archivos del disco, las capas ajenas y los resultados D8, de resolución mejorada y de CAUMAX. La acción del menú aparece marcada durante la carga o cuando hay referencias; el texto de ayuda indica la acción que realizará.

La carga incorpora estas referencias:

| Capa o subgrupo | Contenido |
|---|---|
| Red estaciones AEMET | SHP de 3.249 estaciones con precipitación documentada, diferenciadas por su presencia en los catálogos OpenData consultados. |
| Extensión zonas inundables | SNCZI: Z.I con alta probabilidad (T=10), Z.I. de inundación frecuente (T=50), Z.I. probabilidad media u ocasional (T=100) y Z.I. con probabilidad baja o excepcional (T=500). Las cuatro apagadas inicialmente. |
| Peligrosidad de inundación · SNCZI | Calados fluviales en tonos azules para T = 10, 100 y 500 años. |
| Google Satellite | Imagen de Google mediante conexión XYZ, desactivada inicialmente. |
| Clasificación Pfafstetter | Tramos de ríos clasificados según Pfafstetter modificado, MITECO. |
| Caracterización AgroClimática | Las 17 variables del servicio MAPA, incluida la clasificación de Papadakis. |
| IGME · Mapa Hidrogeológico | Mapa a escala 1:1.000.000 con hidrogeología, cuencas y unidades hidrogeológicas. |
| Corine Land Cover · Ocupación del suelo | Servicio multiescala oficial del IGN/SCNE: CLC2018, SIOSE2014 y SIOSE AR2017, según la escala de visualización. |
| HYSOGs250m · Grupos hidrológicos | GeoTIFF de España a unos 250 m, con clases dobles y simbología transparente para la superposición. |
| LUCAS · Textura USDA | GeoTIFF de 500 m obtenido de ESDAC y seleccionado desde **Cargar textura LUCAS…**. |

**Po España (CLC2000) 100mx100m · AdrLBallesteros** es un GeoTIFF local de 100 × 100 m en EPSG:25830 incluido en `ResolucionMejorada/` del complemento. Se conserva el archivo original y su atribución. `data/po_clc2000_provenance.json` registra su huella SHA-256. Es también el P0 propuesto al abrir Configurar capas de cálculo.

Las capas WMS se solicitan al servidor al visualizar el mapa y requieren conexión. Dentro de **Umbral de Escorrentía (P₀)**, la tabla HYSOGs muestra las superficies y porcentajes sobre la cuenca completa. Distingue las clases dobles y las zonas sin datos. **Recorte capa HYSOGs** añade el recorte al mapa y **Exportar HYSOGs** propone `Grupos Hidrológicos HYSOGs.tif` y guarda una copia GeoTIFF con su paleta.

**Google Satellite** se coloca fuera del grupo de referencias, inmediatamente debajo de **Google Terrain**. Comienza desactivada en cada carga de referencias y se retira con ellas al volver a pulsar **Capas**. Utiliza teselas XYZ del servidor de Google, con atribución a Google y sus proveedores.

Todas las capas y subgrupos nuevos comienzan **desactivados**. Activa la capa que quieras consultar; los tres escenarios SNCZI son mutuamente excluyentes. Los servicios se preparan por separado, publicando cada resultado al llegar, y se informa de las fuentes que no respondan en 45 segundos. El aviso de preparación desaparece al terminar, cancelar o agotar la espera. Pulsar **Capas** durante la preparación cancela las tareas pendientes y evita que sus resultados posteriores vuelvan a añadir referencias.

Las imágenes WMS y teselas XYZ se solicitan **para la zona visible y el zoom actual**, mediante los proveedores nativos de QGIS. Acercar, alejar o desplazar el mapa renueva el encuadre; no se descarga una imagen nacional completa. Las capas apagadas no solicitan imágenes del mapa. La preparación inicial puede consultar el catálogo de un servicio para conocer sus capas y sistemas de coordenadas.

El endpoint de ocupación del suelo indicado no muestra CORINE a todas las escalas: utiliza CLC2018 a escala menos detallada que 1:50.000, SIOSE2014 entre 1:50.000 y 1:10.000 y SIOSE AR2017 al acercar más. Esa procedencia se registra en la descripción de la capa.

### Red estaciones AEMET

La capa contiene **3.249 estaciones con precipitación diaria, horaria o mensual documentada**, deduplicadas por indicativo. Se conserva el indicativo como texto, incluidos sus ceros iniciales. Se genera un **Shapefile real de puntos**, con sus archivos auxiliares, en una carpeta persistente del perfil QGIS; puede consultarse sin conexión una vez instalado el complemento. La ruta figura en las propiedades de la capa. Para trasladar un proyecto a otro equipo, copia también todos los archivos del SHP o exporta la capa a un GeoPackage del proyecto.

Los círculos distinguen **859 estaciones identificadas en OpenData** y **2.390 que no figuran en los inventarios consultados**. El cruce usa el indicativo y la unión de los selectores oficiales de climatología y observación convencional de AEMET, comprobados el **25/11/2026**. La ausencia en estos selectores no acredita que una estación carezca de cualquier dato abierto; tampoco se deduce disponibilidad a partir de su condición automática o manual. La clasificación y su alcance quedan registrados en los atributos y la descripción.

La geometría procede de una **copia pública publicada por Esri España en 2017 y atribuida a AEMET**, coherente con los tipos y campos del catálogo MITECO actualizado el **16/04/2016**. No se presenta como inventario completo de estaciones activas en 2026: hay 133 indicativos de los selectores OpenData consultados que no tienen geometría en esta base histórica. Se conservan la atribución a MITECO, las fuentes y las fechas.

Fuentes y procedencia verificadas:

- [IDEE: servicio de Ocupación del suelo](https://www.idee.es/csw-codsi-idee/srv/api/records/spaignwms_OcupacionSuelo).
- [MITECO: red hidrográfica y Pfafstetter](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/red-hidrografica.html).
- [MAPA: servicios de Agricultura](https://www.mapa.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agricultura/wms-inspire-agricultura).
- [MITECO: catálogo WMS de Agua, mapas de peligrosidad](https://www.miteco.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agua/wms-inspire-agua.html).
- [IGME: Mapa Hidrogeológico de España a escala 1:1.000.000](https://info.igme.es/cartografiadigital/geologica/mapa.aspx?Id=19).
- [MITECO: estaciones climatológicas AEMET y condiciones de uso](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/otros.html).
- [Esri España: copia cartográfica AEMET publicada en 2017](https://www.arcgis.com/home/item.html?id=20e0ab17fcf249d1a03a4b5c7b083cb1).
- [AEMET OpenData: centro de descargas](https://opendata.aemet.es/centrodedescargas/inicio).

## Cuenca del Método racional

En **Método Racional → Método Racional**, selecciona el punto y calcula las **variables intermedias**. **IC-5.2 Análisis Cuenca** abre el diálogo de cuenca.

El formulario abre con el tamaño original de CAUMAX, ajustado al área útil de la pantalla cuando sea necesario. Puedes redimensionarlo desde las **cuatro esquinas**; se conserva la cuadrícula original y el tamaño que ajustes manualmente. Si falta altura, **Variables intermedias** permite desplazamiento, manteniendo **Resultado** y los botones accesibles. **Búsqueda de ríos** comienza plegada; pulsa su flecha para mostrar **Nombre** y **Zoom**.

La barra **GEA** conserva dos filas: **Guardar Cierre → Guardar Divisoria → Generar capas D8** arriba, con D8 azul oscuro, e **IC-5.2 Análisis Cuenca** debajo; el logo ocupa la izquierda de ambas filas. Se suprime el hueco bajo P0 corregido y las cifras disponen de margen interior izquierdo.

HidroCAUMAX conserva el punto y su sistema de coordenadas y comprueba la máscara, la geometría, el área y las fuentes MDT/D8 de la cuenca que delimita el Método racional. CAUMAX 3.0 exige un área inferior a 50 km².

**Cierre de una cuenca pequeña fuera de la red negra**

1. Elige el periodo de retorno y marca **Cuenca pequeña · MDT25**. Pulsa **Seleccionar en mapa** y señala el cauce en la sección de cierre. También puedes introducir X e Y en metros (EPSG:25830) y pulsar **Calcular variables intermedias**.
2. HidroCAUMAX descarga el MDT25 del IGN, calcula las direcciones D8 y delimita la cuenca a partir de la celda que contiene el punto. Conserva el cierre sin desplazarlo a la red negra. Si la divisoria llega al borde, amplía la zona de cálculo.
3. Revisa la divisoria, el área y el tiempo de concentración en **IC-5.2 Análisis Cuenca**. El cálculo requiere más de una celda aportante, pendiente positiva, **Tc > 0,25 h** y cobertura de las capas de lluvia, torrencialidad y P₀ configuradas en CAUMAX. Con Tc ≤ 0,25 h hay que calcular el tiempo por tramos. Se mantienen los límites regionales del periodo de retorno. Para A ≤ 1 km² el factor reductor de área es 1.
4. Desmarca la casilla para recuperar el funcionamiento habitual. El cálculo a 25 m permite usar áreas menores que el mínimo configurado sin modificar ese ajuste global.

Puedes utilizar las herramientas de cuenca antes de calcular Q. **Pendiente de cálculo** significa que aún no hay un caudal racional vigente. Después de pulsar **Calcular** en CAUMAX, vuelve a abrir la cuenca para incorporar el resultado aceptado. Una edición de las entradas invalida el Q anterior aunque CAUMAX siga mostrando su texto. Las capas de caudales máximos no se muestrean en este modo y no se fabrica una curva Q(T) a partir de ellas.

En **Resolución MDT** puedes seleccionar **25 × 25 m** y **5 × 5 m**, cuando exista cobertura oficial. Se utilizan las herramientas comunes de descarga, generación D8 y delineación. En modo racional, la selección automática inicial comprueba el solape con la cuenca nativa y que los candidatos pertenezcan a una única cadena de drenaje. La resolución se aplica al terreno y al nuevo delineado. Para calcular con esas capas en CAUMAX, abre **Generar capas D8** desde la cabecera de **IC-5.2 Análisis Cuenca**. En el panel que aparece, elige la resolución, genera las capas y exporta el MDT y las direcciones **Esri-D8**. Selecciona ambos TIFF en **Configurar capas de cálculo**, acepta los cambios y ejecuta **Calcular variables intermedias** y **Calcular** en el diálogo nativo.

La columna **Interpretación** se completa automáticamente en este modo y en las consultas de capas de caudales. Se han retirado ambos botones de IA.

Morfología, hipsometría, resolución, ajuste del cierre, suavizado, P₀, Pd y sus gráficos, exportación, informes, proyectos e interpretaciones automáticas funcionan sobre la cuenca activa. En IC-5.2, aplicar una resolución mejorada traslada el área y Tc(L) de la cuenca activa al cálculo racional nativo y actualiza Q; la transferencia conserva la precisión interna. Tc(L10-85) continúa siendo una alternativa que requiere confirmación. Los informes y proyectos conservan esta procedencia y distinguen los datos pendientes.

## Dependencias de instalación

**CAUMAX 3.0 se instala por separado**. Si falta, instala el [ZIP oficial del CEDEX](https://ceh.cedex.es/caumax/caumax_v30.zip) en el mismo perfil de QGIS y actívalo desde el administrador de complementos. QGIS aporta PyQt, GDAL/OGR y NumPy. HidroCAUMAX no requiere Processing, SAGA ni Whitebox.

El ZIP incluye TauDEM, MPI y sus dependencias y datos. Los componentes se preparan automáticamente sin un instalador adicional, sin activar otro complemento y sin sustituir las bibliotecas de QGIS. El cálculo puede utilizar los ejecutables GRASS que ya incluya QGIS; si no están, el delineado fino utiliza el TauDEM integrado. Sus cachés y metadatos identifican el motor real, y ambos conservan las comprobaciones de cobertura, correspondencia de la cuenca y selección manual.

El runtime empaquetado es para Windows de 64 bits. Linux/macOS pueden utilizar motores GRASS o TauDEM/MPI ya disponibles; este paquete no incluye ejecutables nativos para esas plataformas. La descarga de los MDT requiere conexión al servicio de datos. La interpretación automática es local y no utiliza servicios de IA ni plugins adicionales.

## Instalación y uso

**Instalación y desinstalación en Windows**

1. Cierra QGIS y ejecuta el instalador EXE. El asistente usa el perfil `default` de QGIS 3 de tu usuario. Si ya hay una instalación de HidroCAUMAX, guarda una copia anterior.
2. Abre QGIS y comprueba en **Complementos → Administrar e instalar complementos → Instalados** que estén activos **HidroCAUMAX** y el complemento oficial **CAUMAX 3.0**, que se instala por separado.
3. Para quitar HidroCAUMAX, cierra QGIS y entra en **Configuración de Windows → Aplicaciones → Aplicaciones instaladas**. Busca **HidroCAUMAX 1.0 · QGIS 3 · default** y elige **Desinstalar**. Se conservan los proyectos y resultados de `C:\HidroCAUMAX`, las copias anteriores y el complemento oficial CAUMAX.

Pulsa **Actualizar** en la barra de HidroCAUMAX o instala el complemento desde la [publicación de GitHub](https://github.com/jmdiez2026/HidroCAUMAX/releases/tag/v1.0.370).

En Windows, cierra QGIS y ejecuta el EXE para instalar HidroCAUMAX en el perfil `default`. Para otro perfil, utiliza el ZIP desde QGIS. Si ya tenías CAUMAX, se conservan su carpeta y su estado de activación.

1. Antes de actualizar, realiza la migración previa de resultados a `C:\HidroCAUMAX` y conserva los originales; después instala [el ZIP de HidroCAUMAX](https://github.com/jmdiez2026/HidroCAUMAX/releases/download/v1.0.370/HidroCAUMAX_v1_0_370.zip), sin descomprimir, desde **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**. Acepta sustituir la instalación auxiliar anterior y reinicia QGIS después de actualizar para cargar todos los módulos de esta revisión. El nombre visible es **HidroCAUMAX v.1.0**; la carpeta interna sigue siendo **caumax_consulta** para conservar la continuidad de la actualización.
2. Activa CAUMAX e HidroCAUMAX en el administrador de complementos. Carga las capas de CAUMAX y abre **Mapa de caudales máximos → Consulta de capas de caudales máximos**. Selecciona periodo y punto y pulsa **Consultar**.
3. Una consulta válida habilita **Cuenca hidrográfica**, a la izquierda del informe nativo. Su texto conserva el **110 %** del tamaño de los botones de la derecha. La anchura reserva espacio para el texto completo y el logotipo **GEA-UVa**.
4. Pulsa el botón para calcular la cuenca. El diálogo se alinea con el borde derecho de QGIS, usa toda su altura y aproximadamente el **36 %** de su anchura. Sigue los cambios de posición y tamaño de QGIS. **Morfología de la Cuenca** presenta la tabla blanca de 19 parámetros: **Parámetro, Valor, Unidad e Interpretación**, con anchuras orientativas **40/13/9/38 %** y espacio mínimo para leer la cabecera Unidad. Valor y Unidad se centran. Interpretación se rellena automáticamente al terminar el cálculo; cada texto ocupa como máximo tres líneas y se conserva completo, con su criterio y referencia, en la ayuda de la celda. Las observaciones técnicas se conservan en los resultados y el informe; se retira su recuadro bajo la tabla.
5. En **Resolución MDT**, situado arriba del diálogo, marca una opción disponible. Se descarga y añade el MDT a Capas y se recalculan automáticamente cuenca, morfología, hipsometría, suavizado, P₀ y los seis mapas Pd, incluidas sus consultas y gráficos. Se muestran **Relieve MDT** y **Altitud MDT** de la resolución mejorada activa. **Malla de celdas** controla la trama, activada inicialmente para 500 × 500 y 25 × 25 m.
6. En **Suavizado divisoria**, elige **Original**, **Suavizada** o ambas y ajusta un grado entero. Cada cambio vuelve a calcular todos los resultados sobre la superficie activa, con cancelación de trabajos anteriores y publicación del conjunto completo. **Exportar shape**, compacto y situado inmediatamente a la derecha de **Grado**, guarda las divisorias ya mostradas.
7. La franja **Informe** reúne **Informe (PDF)**, **Guardar proyecto** y **Abrir proyecto** a la izquierda, con **Cerrar** a la derecha en la misma fila y con fondo rojo claro. El cuerpo de la ventana tiene desplazamiento y esa franja permanece visible.

En **CAUMAX → Método Racional → Método racional**, pulsa el nuevo botón inferior **Generar capas resolución mejorada**. Se abre un **cuadro de diálogo independiente, no modal**, para elegir la resolución y pulsar **Generar capas D8** sin abrir Cuenca hidrográfica. El MDT se carga en QGIS nada más estar preparado, sin esperar a StreamNet. Al finalizar, en el mismo grupo «HidroCAUMAX · Drenaje Esri-D8» se añaden la red, el ráster de direcciones CAUMAX/ESRI y **«MDT 25x25m» como tercera capa** cuando se trabaja a 25 m (o «MDT 5x5m» a 5 m). Por debajo queda el sombreado de relieve, que permite mostrar colores de elevación con apariencia tridimensional, sin alterar las cotas del GeoTIFF original. Los tres productos continúan siendo exportables por separado. En Windows de 64 bits, los ejecutables y todas sus dependencias están incluidos en el ZIP y se preparan automáticamente al primer cálculo. Se utiliza directamente el motor predeterminado, sin selector de carpeta externa.

El menú **Complementos → HidroCAUMAX** permite activar las herramientas, **Abrir proyecto de cuenca…** y **Buscar actualizaciones…** sin realizar otra consulta nativa. Los botones de cálculo tienen fondo azul claro. La interpretación automática no requiere un botón adicional. El botón general **Identificar objetos espaciales** conserva su funcionamiento habitual.

En una cuenca nueva, **Consultar T(Pd)** comienza en **100 mm**. La casilla **Permitir extrapolación** se sitúa entre los campos de consulta y sus resultados, centrada entre las dos filas. Al abrir un proyecto se conserva el valor guardado.

## Actualizaciones desde QGIS

El complemento consulta por HTTPS `https://jmdiez2026.github.io/HidroCAUMAX/plugins.xml` al cargar o activar las herramientas, al abrir o reutilizar una cuenca y al invocar la apertura de un proyecto guardado. Cada invocación vuelve a comprobarlo; solo se agrupan peticiones simultáneas. No envía datos de la cuenca y no bloquea QGIS. Los errores de conexión automáticos no interrumpen el trabajo.

Si existe una versión estable compatible con tu QGIS, aparece un aviso con **Actualizar**. Al pulsar ese botón o el de la barra, se descarga el manifiesto y el ZIP desde la publicación, se verifica SHA-256, identidad, versión, compatibilidad y cada archivo, y se aplica la actualización sin abrir el gestor de complementos. Se conserva una copia de los archivos sustituidos y se intenta restaurar la versión anterior si falla la activación. El mensaje de éxito requiere que QGIS confirme la versión nueva activa. No se instala mientras haya una generación pendiente. Las comprobaciones automáticas solo notifican; la instalación requiere pulsar Actualizar.

Para actualizar desde QGIS, añade el índice una vez en **Complementos → Administrar e instalar complementos → Configuración → Repositorios de complementos** y utiliza **Actualizable → Actualizar complemento**. El ZIP instalable es una alternativa. Después de actualizar, realiza una consulta nueva para aplicar el procedimiento vigente de selección del cierre. Abrir un proyecto antiguo restaura sus resultados y cierres guardados.

La tabla morfológica y su informe muestran como máximo dos decimales; los valores no disponibles se indican como **n.d.**. La etiqueta del tramo central es **Longitud curso principal 10%-85% (L10-85)** y la columna Parámetro se reduce para dar más espacio a Interpretación. Los cálculos y proyectos conservan los valores completos. Las magnitudes positivas menores de 0,01 se presentan como **<0,01**; el número de celdas se muestra entero.

## Punto de cierre y elección de MDT

Se conserva el **punto exacto de la última consulta válida de CAUMAX**, junto con su caudal Q y periodo T. En la malla original de **500 m**, el cierre se fija en el **centro de la celda que contiene ese clic**, después de transformarlo al CRS del MDT. La divisoria y el curso se calculan desde esa celda, aunque produzca una cuenca pequeña.

En los **MDT mejorados**, se recalcula la red D8 a la resolución nativa y se comprueba la correspondencia espacial con la cuenca original. Se rasteriza la divisoria original sobre la malla fina y se acumulan por separado todas las celdas aportantes y las que pertenecen a esa referencia. Esto permite distinguir un cauce que recoge la cuenca buscada de una pequeña rama lateral o de un río vecino, aunque este tenga mayor aporte.

La política del complemento exige que la intersección supere el **50 % de cada una de las dos superficies rasterizadas**. Es un control geométrico conservador del programa, no un umbral de la Norma 5.2-IC ni una obligación de reproducir el área de 500 m. Todos los candidatos deben pertenecer a una misma cadena D8.

En **Método racional**, se elige el centro de celda admisible de **menor distancia euclídea al punto original**. Un empate puramente numérico se resuelve hacia aguas arriba en la misma cadena. Se comprueba la cadena completa incluso cuando la celda original resulta válida. La orientación inicial del curso de 500 m no limita esta elección. La distancia, el centro elegido, el solape y la cadena comprobada se conservan en el proyecto.

En la **consulta de capas de caudales**, permanece la política de sección: se mantiene la celda original si cumple la correspondencia; en caso contrario, se compara la distancia a los segmentos de la cadena y se elige el primer centro sobre la sección proyectada o aguas arriba, comprobando la orientación del curso original. Cuando la correspondencia exigida por cada modo no puede acreditarse, se solicita **Ajuste Punto de Cierre**.

Después de instalar v1.0, reinicia QGIS y calcula una cuenca nueva desde el punto racional original para aplicar el nuevo ajuste. Los proyectos anteriores conservan sus resultados y elecciones manuales al abrirse.

El contorno final procede de las direcciones del **MDT fino**, no de ampliar artificialmente un polígono ni de suavizar la divisoria de 500 m. El control **Suavizado divisoria** sigue siendo independiente. El punto original y el caudal oficial se conservan; las coordenadas del cierre y la distancia del ajuste quedan registradas. Los informes y proyectos guardan la referencia espacial utilizada en ese cálculo, incluso si más adelante se ajusta manualmente la cuenca de 500 m.

La búsqueda está acotada por el radio de referencia de la malla original. Se comprueban cobertura, NoData, coherencia de la acumulación, conectividad y memoria disponible, sin remuestrear silenciosamente el MDT. La documentación de [GRASS r.water.outlet](https://grass.osgeo.org/grass-stable/manuals/r.water.outlet.html) explica por qué un punto sobre una ladera puede producir una cuenca estrecha y pequeña; la posición del cierre sobre la red de acumulación es determinante.

El resumen del MDT activo, punto original, caudal y cierre se muestra en un recuadro blanco dentro de **Resolución MDT**, inmediatamente debajo del estado del cálculo. El resumen de **Suavizado divisoria** utiliza coma decimal y adapta su altura al texto y al ancho disponibles, sin reservar un hueco fijo sobrante.

El botón **Ajuste Punto de Cierre** permite modificar un cierre calculado sin salir de la cuenca. En el Método Racional de 25 m, **Ajustar automáticamente al cauce D8** y **Aceptar expresamente una cuenca diferente** aparecen marcados. El ajuste automático busca una celda conectada al cauce compatible. La excepción de cuenca distinta se aplica al desactivar el ajuste automático. El selector permite:

- Pulsar **Elegir en el mapa** y señalar el cierre deseado. En el Método Racional de 25 m también puedes arrastrar la cruz azul.
- Mover el candidato **Norte, Sur, Este u Oeste**, en pasos de una o varias celdas del MDT activo.
- Revisar coordenadas y distancia al punto original antes de **Aplicar cierre**.
- Repetir ajustes después de recalcular, manteniendo abiertas la ventana de la cuenca y la del selector. Cerrar el selector conserva el último resultado aplicado.

El clic manual se transforma al CRS del MDT y se lleva al centro de su celda. Se comprueban la extensión, la máscara, NoData, la cota y la dirección D8. Puede elegirse cualquier celda válida dentro de la extensión disponible, en cualquier orientación, también aguas abajo. La selección manual no tiene el antiguo límite de unos 707 m. Si falta cobertura, hace falta un MDT que incluya el nuevo cierre y su cuenca. Las flechas expresan direcciones de la malla proyectada; no deducen el sentido del flujo.

**Aplicar cierre** recalcula el polígono, el curso, la morfología y los resultados asociados. Si la divisoria toca el límite del MDT, se comprueba una cobertura mayor antes de aceptar el resultado. El informe y el proyecto registran la elección manual. El punto original y el caudal consultado se conservan.

### Borrar delineados y comenzar otra consulta

Usa **Borrar** en **Cuenca delineado** para limpiar las capas y los archivos de trabajo conservando el encuadre. **Nuevo cierre** limpia el delineado desde el análisis y vuelve al selector. Guarda o exporta los resultados que necesites conservar.

En los análisis de **Método racional** y **Caudales máximos**, la fila superior presenta **Malla de celdas → Ajuste Punto de Cierre → Borrar Delineado**. **Borrar Delineado** retira del mapa los trazados y marcadores, las divisorias, los cursos principales y centrales, los MDT y el relieve, y las capas auxiliares de direcciones y red generadas para **cualquier punto de la sesión**, también de consultas cuyas ventanas ya se cerraron. Las capas se identifican por su pertenencia a HidroCAUMAX; se conservan las capas del usuario y las fuentes de CAUMAX, aunque tengan nombres parecidos o estén dentro de un grupo de resultados.

El borrado mantiene abiertas las ventanas y conserva sus cálculos para consultar, guardar o generar un informe. No borra los archivos de origen ni los datos guardados en disco. Las tareas que terminen después no vuelven a dibujar lo retirado. Un nuevo ajuste del cierre o una elección explícita de resolución permite representar otra vez esa cuenca.

**Cada nuevo clic rojo de consulta limpia los delineados anteriores y cierra sus ventanas** antes de trabajar con el punto nuevo. Se cancelan sus cálculos pendientes y se descartan las respuestas tardías. Dentro de una misma consulta, cambiar de resolución conserva las variantes y activa el curso y las divisorias correspondientes al MDT elegido; las capas de terreno existentes mantienen la visibilidad que haya seleccionado el usuario.

### Resoluciones disponibles

| Opción | Datos y cálculo |
|---|---|
| **500 m** | Malla nativa del IGN en **Cuenca delineado**. Los análisis clásicos usan el MDT y las direcciones originales de CAUMAX. |
| **200 m** | Malla del IGN disponible en **Cuenca delineado** cuando el cálculo parte de MDT500. |
| **100 m** | Cada cota es la media de un bloque de **4 × 4 celdas del MDT25** del IGN. |
| **25 m** | Descarga oficial IGN/CNIG mediante API-Coverages IDEE, previa comprobación de disponibilidad. |
| **5 m** | El mismo proveedor oficial, con descarga y cálculo de mayor detalle. |
| **2 m** | Hojas MDT02 del IGN y datos autonómicos según cobertura. En las zonas con MDT de 1 m se calcula la media de cada bloque completo de 2×2 celdas. |

Las opciones descargadas necesitan conexión al servicio oficial. Se comprueban cobertura, resolución, CRS y cotas de la extensión solicitada. Para el MDT nuevo se obtienen direcciones **D8 con GRASS GIS o, si no está disponible, con el TauDEM integrado en Windows de 64 bits**; las cotas originales se conservan para las estadísticas del terreno. El caudal **Q sigue siendo el consultado en el ráster original de CAUMAX**: cambiar el MDT recalcula cuenca y parámetros, no produce un nuevo caudal de avenida.

Antes del cálculo se estima la memoria necesaria: se aplica un límite del **55 % de la RAM disponible** y un máximo de **60 millones de celdas**. Si la cuenca alcanza el borde del recorte, se amplía la extensión hasta **dos veces**, con factor **1,5**. Si persiste el contacto con el borde, se advierte de una posible delimitación truncada.

La resolución activa condiciona área, perímetro, relieve, pendientes y recorridos; figura en la tabla y en el PDF. La malla de 500 × 500 m representa 25 ha por celda. El recorrido controla NoData, límites, ciclos y cancelación, y conserva partes y huecos.

## Morfología de la Cuenca: 19 parámetros

El diálogo y el PDF comparten **19 parámetros** y sus valores y unidades. La tabla del diálogo tiene **fondo blanco** y las columnas **Parámetro, Valor, Unidad e Interpretación**. Su última columna se completa automáticamente con los valores de la cuenca activa. El PDF general utiliza la misma función local y los mismos criterios; las definiciones y referencias completas figuran en los textos de ayuda y en el informe.

Los comentarios combinan lecturas cuantitativas con las clases docentes aplicables. Un dato ausente o inválido se identifica expresamente, sin convertirlo en cero. La sección de interpretación automática y sus [criterios detallados](docs/interpretation-criteria.md) explican intervalos y procedencia.

Los parámetros de la tabla corresponden a la **superficie activa de la resolución seleccionada**: la divisoria original o la suavizada, según los controles del diálogo. Al cambiar el grado de suavizado se recalculan los resultados sobre esa superficie. En las fórmulas, A está en m², P y las cotas H en m; Lb es la máxima distancia recta del centro de cierre a un vértice exterior de la divisoria.

| Parámetro | Unidad | Definición |
|---|---|---|
| Área de la cuenca | km² | Celdas vertientes por superficie de celda, contrastada con la geometría. |
| Perímetro | km | Longitud de todos los contornos originales, incluidos los huecos. |
| Número de celdas | — | Celdas conectadas aguas arriba con el cierre. |
| Resolución celda | m × m | Anchura y altura originales de la celda de drenaje. |
| Relación de elongación | — | Re = 2·√(A/π)/Lb. |
| Compacidad de Gravelius · Kc | — | Kc = P/(2·√(π·A)); normalización exacta del círculo. |
| Índice de circularidad · Ic | — | Ic = 4·π·A/P² = 1/Kc². |
| Índice de rugosidad de Melton | — | (Hmáx − Hmín)/√A. |
| Pendiente media de la cuenca (D8) | % | Media del máximo descenso local de cota dividido por distancia horizontal a uno de los ocho vecinos. |
| Índice hipsométrico | — | HI = (Hmedia aritmética − Hmín)/(Hmáx − Hmín). |
| Índice de Irregularidad del Terreno TRI (Riley) | m | Media de √Σ(Hcentro − Hvecino)² sobre los ocho vecinos. |
| Desnivel máximo (Hmáx − Hmín) | m | Diferencia entre cotas extremas válidas de la cuenca. |
| Altitud máxima (Hmáx) | m | Máxima cota válida del MDT en la cuenca. |
| Altitud mínima (Hmín) | m | Cota del cierre en Cuenca delineado. Mínima cota válida del MDT en las demás consultas. |
| Altitud mediana (Hmed · P50) | m | Percentil 50 de las cotas válidas de las celdas de la cuenca. |
| Longitud del curso principal total (L) | km | Ruta D8 horizontal de mayor longitud entre cierre y cabecera, incluidos los pasos diagonales. |
| Longitud curso principal 10%-85% (L10-85) | km | Tramo central del mismo curso: desde 0,10·L hasta 0,85·L, medido desde el cierre; longitud 0,75·L. |
| Tiempo de concentración (L) | h | Tc(L) = 0,3·L^0,76·J^−0,19 sobre el curso de máxima longitud. |
| Tiempo de concentración (L10–85) | h | Misma fórmula usando L10–85 y la pendiente propia J10–85 de ese tramo. |

**Hmed es la mediana P50, no la media aritmética.** La media aritmética se conserva para calcular el índice hipsométrico. Las estadísticas altimétricas excluyen NoData y valores no finitos; HI queda sin definir cuando el relieve es cero.

### Pendiente D8 y TRI

La pendiente de la tabla sigue la **definición local de TauDEM**: máximo descenso de cota/distancia horizontal entre ocho vecinos, con la distancia diagonal correspondiente. Este estadístico se calcula sobre las **cotas originales del MDT**, sin rellenarlas ni resolver sus planicies. Se excluyen vecindarios incompletos, NoData y mínimos estrictos de depresiones sin descenso; las celdas planas con descenso máximo cero pueden aportar cero a la media. Es independiente del procesamiento de direcciones y red con TauDEM descrito más abajo.

TRI y pendiente utilizan vecindarios completos y válidos de 3 × 3, incluyendo los vecinos reales inmediatamente exteriores a la cuenca. El informe recoge cuántas celdas se han excluido. La interpretación del TRI puede expresar además el contraste RMS local, equivalente a TRI/√8; el valor de la fila sigue siendo el TRI de Riley.

### Dos tiempos sobre el mismo curso principal

Se aplica la fórmula del apartado **2.2.2.5 de 5.2-IC**, con longitud en km y pendiente J en m/m:

- **Tc(L):** J = (Hcabecera − Hcierre)/(1000·L).
- **Tc(L10–85):** J10–85 = (H85 − H10)/(1000·L10–85), con L10–85 = 0,75·L. Las cotas H10 y H85 se obtienen sobre el perfil de ese mismo curso.

El segundo tiempo es una comparación para su tramo central; no sustituye al del curso completo. Ambos cálculos utilizan las cotas de su propio tramo, sin atravesar NoData ni aplicar el suavizado de la divisoria. Estos valores corresponden al curso D8 elegido por máxima longitud; el máximo Tc entre otras ramas queda como diagnóstico y no ocupa la fila Tc(L). La determinación normativa global exige estudiar los recorridos pertinentes.

Cuando faltan cotas continuas, longitud o pendiente positiva suficientes, aparece **n.d.** (no disponible). Los candidatos Tc ≤ 0,25 h también se presentan como no disponibles, con una observación sobre el cálculo por tramos de flujo. No se sustituyen valores indefinidos por cero.

## Curva hipsométrica y cuantiles de caudal

Bajo los parámetros, la curva hipsométrica muestra **área situada por encima de cada altitud (km²)** frente a **altitud (m)**. La casilla adimensional cambia los ejes a **a/A** y **(h − Hmín)/(Hmáx − Hmín)**. Se conservan 201 muestras de la distribución de cotas válidas; la escala horizontal dimensional utiliza el área total de la cuenca. El **HI mostrado es el exacto**, calculado con la media de todas las cotas válidas; la integral aproximada de la curva muestreada puede diferir. Con relieve nulo, la normalización altimétrica queda indefinida.

El panel de cuantiles consulta **T = 2, 5, 10, 25, 100 y 500 años** en la **celda original de CAUMAX**, usando el punto original de consulta, aunque después se ajuste el cierre manualmente. Ofrece **Q(T)** y **T(Q)** por interpolación lineal de Q respecto a log(T). La extrapolación está **activada por defecto** en las consultas nuevas y se respeta la opción de los proyectos guardados. La tabla muestra **Periodo de retorno T (años)** y **Caudal máximo instantáneo (Qci-n) [m3/s]**, centrados. Los años se presentan como enteros y los demás valores del panel con un máximo de dos decimales, conservando la precisión de los datos originales. Los gráficos **Qci vs. T** y **T vs. Qci** usan marcas enteras, diez marcas verticales de caudal y doce de periodo cuando el intervalo permite esos enteros, con márgenes medidos y disposición vertical si falta anchura. Conserva los cuantiles originales y los NoData sin forzar su monotonía; si la inversa ofrece varias soluciones o un intervalo, los muestra. Datos, entradas y casillas se guardan por resolución y se recuperan sin los rásteres fuente.

## Torrencialidad de la lluvia (CEDEX, 500x500m)

La pestaña **Lluvias Máximas (Pd-T)** incorpora esta sección debajo de las dos gráficas en **IC-5.2 y SNCZI**. El **Factor de Torrencialidad (K) [I1/Id]** es adimensional y se calcula como `Σ(I1/Id × área válida intersectada) / Σ(área válida intersectada)` dentro de la divisoria de la resolución activa. Se toma la capa **I1Id** del grupo **CAPAS_CAUMAX**, admitiendo también el nombre nativo **CAUMAX_CAPAS**. Se conservan la malla, la escala y el desplazamiento del ráster de origen; las celdas NoData, enmascaradas o con valores no positivos se excluyen y se indica la cobertura parcial.

El resultado se presenta **rojo y en negrita**, con dos decimales. Cambiar el MDT o la divisoria actualiza la media. **Recortar capa K** genera el GeoTIFF; **Exportar capa K** guarda la copia vigente; **Buffer** controla la franja visible; **Editar ráster** permite modificar una copia y vuelve a calcular la media. La franja exterior no participa en la media de la cuenca. El archivo original permanece intacto.

Cuando el análisis IC-5.2 está vinculado al Método Racional, se actualiza **Factor de torrencialidad (I1/Id)** y se recalcula el caudal con precisión interna completa. En ese formulario las etiquetas de A, Tc, I1/Id, P0 y P0 corregido se muestran **rojas y sin negrita** cuando cambia su valor. Las celdas finales **A, I, C y Kt** se resaltan en negrita; A conserva además el rojo cuando se modifica. Los otros valores modificados permanecen rojos con peso normal. El valor del **Coeficiente corrector de P0 (-valor medio-)** es azul oscuro. El factor I1/Id es distinto del coeficiente de uniformidad también denominado K por CAUMAX. El estado de torrencialidad y la procedencia del recorte se guardan por cuenca; una tarea de un MDT anterior no puede sustituir el resultado activo.

## P₀ y precipitación máxima diaria de la cuenca

La interfaz presenta dos recuadros separados: **Umbral de Escorrentía (P₀)** y **Precipitaciones máximas anuales en la cuenca (CEDEX, 500x500m)**. El segundo título aparece en **Lluvias Máximas (Pd-T)** de los análisis **IC-5.2 y SNCZI**.

Los botones permiten calcular estos datos para la **superficie activa de la cuenca**. Además, cambiar la resolución o el grado de suavizado desencadena el recálculo automático. Se usa toda la superficie seleccionada, incluida la divisoria suavizada cuando está activa; no solo la celda de cierre. Consulta las capas P₀ y de precipitación para **T = 2, 5, 10, 25, 100 y 500 años** configuradas en CAUMAX y conserva sus rutas y resultados. Cambiar de MDT no modifica los valores de esas cartografías: cambia el polígono sobre el que se obtiene la media.

La media en mm pondera cada valor por el **área de intersección entre su píxel y la cuenca**: `Σ(valor × área válida intersectada) / Σ(área válida intersectada)`. Las áreas se miden en el CRS métrico de la cuenca; se conservan partes y huecos, y las transformaciones de CRS se indican en las notas. Las capas P₀ y de precipitación conservan su **resolución nativa**; el MDT activo determina la divisoria sobre la que se promedian. Mejorar el MDT no aumenta la resolución de esas capas.

El panel de **P₀** muestra su media con **dos decimales, en rojo y negrita**, además de mediana, máximo, mínimo y desviación típica. La mediana y la desviación típica **poblacional** se ponderan por el área válida intersectada; los extremos corresponden a los píxeles válidos dentro de la cuenca.

Las etiquetas del resumen se abrevian a **Mín**, **Máx** y **Desv. típ**. La línea de cobertura ráster y área válida se omite en este panel; esos datos se conservan en el proyecto y el informe.

Los dos botones de cálculo tienen la misma anchura compacta. **Calcular Precipitación diaria máxima anual MEDIA (mm)** obtiene los seis mapas y presenta una tabla centrada con **Periodo T (años), Pd (media), Pd mínimo, Pd máximo, Desv. Típica y Estado**. Los valores tienen como máximo dos decimales. El Estado y su ayuda conservan la información de cobertura e incidencias:

- **Cobertura:** área cubierta por el ráster dividida por el área total de la cuenca.
- **Área válida:** área con dato válido dividida por el área total de la cuenca.
- **Píxeles intersectados:** todos los que tienen intersección de área positiva, incluidos los NoData.
- **Estado:** disponible, parcial, no disponible o sin calcular. Una media parcial utiliza únicamente el área válida; los huecos no se rellenan con cero. **Cero es un valor válido**, distinto de NoData.

**P₀ se presenta bruto, sin aplicar β ni otros coeficientes correctores.** Tampoco se aplica reducción areal a la precipitación. Cada **Pd,T** es la **media espacial de los cuantiles puntuales del mapa T**; no es el cuantil de una serie observada de tormentas medias sobre toda la cuenca.

En **IC-5.2** y **SNCZI**, la consulta **Pd(T)** muestra media, mediana, máximo, mínimo y desviación típica. El cálculo interpola **los valores por celda en ln(T)** entre mapas de malla compatible y obtiene los estadísticos sobre la superficie válida común. **T(Pd)** invierte la curva de medias de los mapas disponibles y conserva soluciones múltiples e intervalos de meseta. Los años se muestran sin decimales y las demás cifras con un máximo de dos. La extrapolación está **activada por defecto** para nuevas consultas. Los gráficos **Pd vs. T** y **T vs. Pd** comparten las reglas de tamaño, márgenes y marcas enteras de los gráficos de Qci. Pantalla y PDF utilizan los mismos datos.

En **IC-5.2**, el resultado se presenta como **Pd(T100) media = 80,76 mm**, ajustado al período consultado, con `= 80,76 mm` en rojo y negrita. Los estadísticos y las gráficas se actualizan automáticamente al cambiar el MDT o aplicar una edición del ráster. Con el Método Racional vinculado, la media correspondiente a su **propio período de retorno** se transfiere a **Precipitación (mm)** conservando la precisión interna y recalculando el caudal. Consultar otro T en el gráfico no cambia el período del cálculo. Para períodos no estándar y máxima crecida ordinaria, CAUMAX utiliza los seis cuantiles actualizados de la cuenca en su cálculo nativo; se requiere la serie completa.

La celda **Precipitación (mm)** tiene fondo azul muy claro y valor azul oscuro. El valor pasa a rojo cuando difiere de la referencia original de CAUMAX. El texto `[rásteres CEDEX]` aparece en negro, sin cursiva ni negrita; a continuación figura «Estimación Serie Histórica HidroMet ESP». El enlace a [HidroMet ESP](https://hidromet-esp.streamlit.app) se aplica únicamente a las palabras «HidroMet ESP» y al icono original, cuya altura coincide con la celda de precipitación. Ambos abren la aplicación en el navegador. Guardar y abrir la aplicación conserva la precipitación efectiva y recupera su referencia y presentación.

Se guardan perfiles comprimidos de hasta **200000 píxeles válidos por mapa** para recuperar los estadísticos de Pd(T) sin las fuentes. Por encima de ese límite se conservan los estadísticos de cada mapa, sin un perfil por celda. Una consulta antigua sin estadísticos o perfiles debe recalcularse con los botones correspondientes; no se inventan los datos que faltan. Los grupos y capas de resultados de HidroCAUMAX se insertan **antes y encima del grupo CAUMAX_CAPAS**, conservando su orden interno y su visibilidad.

Solo se resaltan en negrita la **media obtenida en Pd(T)** y el **periodo obtenido en T(Pd)**. La línea **Desviación típica espacial** expresa la dispersión entre zonas de la cuenca. No representa variabilidad entre años ni el error de la media; se elimina el paréntesis que podía confundir estas magnitudes.

El botón de cálculo de precipitación ocupa una sola línea y las filas de la tabla son compactas. Los resultados de la consulta muestran las etiquetas **Mín**, **Máx** y **Desv. típ. espacial**; la abreviatura conserva el significado espacial del estadístico.

Los resultados quedan vinculados a la geometría original y su CRS mediante una huella **SHA-256**, además del área total. Se guardan por resolución con las entradas y casillas. Al abrir una consulta o generar su PDF **no se vuelven a leer los rásteres fuente ni se recalculan las medias**. Los resultados de otra divisoria no se muestran como si correspondieran a la activa. Las consultas anteriores sin este estado siguen abriéndose; no reciben medias inventadas. Si no se ha solicitado ningún cálculo, el informe lo indica brevemente; con solo P₀ calculado no añade gráficos vacíos de precipitación.

## Formato de la curva hipsométrica

El título único es **Índice hipsométrico (HI) = …**. La casilla **Adimensional** queda dentro del recuadro blanco, arriba a la derecha; se suprimen la etiqueta gris exterior y la nota de puntos/cotas. El eje horizontal dimensional muestra enteros con pasos regulares y aproximadamente diez divisiones. Para áreas menores de 1 km² se indican m². Las marcas de altitud son enteras. En modo adimensional, ambos ejes van de 0 a 1 cada 0,10 y el horizontal se titula **Área relativa (a/A)**. La representación dimensional conserva sus unidades de superficie. Las cifras guardadas y los cálculos mantienen toda su precisión; el PDF utiliza el mismo formato y unidades.

Los gráficos Q y Pd aumentan un 10 % el tamaño de títulos, nombres de ejes y marcas. Se elimina la leyenda inferior de colores. En Q(T)/T(Q), la casilla de extrapolación está junto a las entradas y la explicación de interpolación pasa a la ayuda del control.

## Interpretación automática con criterios documentados

Los 19 parámetros se interpretan al terminar el cálculo, sin pulsar botones ni enviar resultados a servicios de IA. La tabla y el PDF utilizan la misma función del catálogo de parámetros. Al recuperar una cuenca guardada se reconstruyen los comentarios a partir de sus resultados; al cambiar resolución, cierre o suavizado se actualizan al completar el nuevo cálculo.

La fuente docente es **M1. Cuenca Hidrográfica, revisión 21SEP**, de Hidrología 42173, Universidad de Valladolid, facilitada por el usuario. Las [reglas de interpretación](docs/interpretation-criteria.md) documentan páginas, umbrales y límites compartidos. Los textos completos y la procedencia permanecen disponibles en la ayuda de cada celda.

Se conservan las fórmulas y valores de la tabla. Las clases del tema que emplean la longitud del cauce se presentan expresamente como **Re(L)** y se distinguen de la elongación calculada con **Lb recta**. Kc mantiene su fórmula exacta. HI utiliza la media de cotas y presenta 0,35 y 0,60 como límites entre clases. La tabla incompleta de Melton no se amplía con intervalos inventados. TRI se explica como contraste local y escala física de la ventana, sin aplicar a todas las cuencas una clasificación dependiente de la resolución o del ejemplo docente.

La interpretación no cambia el caudal nativo CAUMAX, el método de cálculo, la malla ni las direcciones ESRI D8. No se asignan clasificaciones a variables ausentes. El archivo docente no se incluye ni se redistribuye con el complemento.

## Generación capas resolución mejorada

El botón **Generar capas resolución mejorada**, situado abajo en **CAUMAX → Método Racional → Método racional**, abre una **ventana independiente no modal** con selector de resolución MDT y desplazamiento para pantallas pequeñas. Los controles originales de CAUMAX no cambian de posición. **Generar capas D8** ejecuta **PitRemove → D8FlowDir → AreaD8 → Threshold → StreamNet** con TauDEM real y prepara la cuenca y su red con esas direcciones, sin sustituir los rásteres configurados ni los resultados del calculador nativo. El programa registra herramientas, versión, procedencia y umbral. Si faltan ejecutables o falla una etapa, informa del problema; no presenta otro motor como si fuera TauDEM. La consulta Q/T original permanece intacta. Las estadísticas de altitud, pendiente local y TRI siguen usando el **MDT original**; el MDT rellenado se usa para encaminar el flujo.

El **umbral de inicio de corriente**, expresado en km², controla la densidad de red: reducirlo incorpora más cauces. El modo automático propone el mayor entre **100 celdas nativas y el 1 % del área de la cuenca TauDEM**, convertido a un número entero de celdas. Es un criterio inicial del complemento, editable; al cambiarlo se regenera la red. **Mostrar red** controla su visibilidad.

Los cuatro botones azules de generación y exportación tienen anchura y altura del **110 %** de su tamaño compacto anterior. Los tres productos se muestran en una fila con títulos centrados —**Modelo Digital Terreno**, **Direcciones de Drenaje** y **Red de drenaje**— y sus botones compactos debajo. **Generar capas D8**, **Umbral inicio corriente**, la entrada numérica, **Automático** y **Mostrar red** se sitúan juntos en una fila compacta. Se retira el botón Cancelar cálculo. El estado del cálculo, la disponibilidad de TauDEM para Windows y el enlace a documentación forman un único texto continuo.

| Botón | Producto |
|---|---|
| **Exportar MDT (.tif)** | MDT original con sus cotas, resolución, extensión, CRS y NoData. A 25 m se propone `MDT_D8_caumax_25m.tif`. |
| **Exportar Dirección de Flujo (.tif)** | Direcciones D8 en la misma malla, con codificación CAUMAX/ESRI para Método Racional. A 25 m se propone `Dirección de Flujo_D8_caumax_25m.tif`. |
| **Exportar Red de Drenaje (.shp)** | Red de cauces generada por TauDEM, con sus geometrías y atributos. A 25 m se propone `Red de Drenaje_D8_caumax_25m.shp`. |

Las direcciones se exportan siempre como **CAUMAX / ESRI · Método Racional**. No hay un desplegable de codificación; el TIFF nativo de TauDEM sigue siendo un producto interno. La recodificación utiliza estas correspondencias:

| Dirección | TauDEM | CAUMAX / ESRI |
|---|---:|---:|
| E | 1 | 1 |
| NE | 2 | 128 |
| N | 3 | 64 |
| NO | 4 | 32 |
| O | 5 | 16 |
| SO | 6 | 8 |
| S | 7 | 4 |
| SE | 8 | 2 |

No basta con renombrar el TIFF: el exportador realiza la recodificación y conserva la malla. En **Windows de 64 bits**, el ZIP incluye **TauDEM 5.5.0, Microsoft MPI y GDAL/PROJ**, con sus licencias y procedencia. Al primer cálculo se verifica y extrae el conjunto en una carpeta privada del usuario, sin permisos de administrador, descargas adicionales, ArcGIS ni modificaciones del PATH global. Las bibliotecas se utilizan únicamente en los procesos de TauDEM. La interfaz utiliza siempre el motor predeterminado e ignora las carpetas externas elegidas en versiones anteriores. En Windows se emplea el conjunto incluido; en Linux/macOS sigue siendo necesaria una instalación de TauDEM y MPI disponible para el sistema, sin selector de carpeta en este diálogo. El archivo `vendor/README.md` documenta el conjunto incluido.

## Cursos principal y central en QGIS

Al abrir la cuenca o cambiar el MDT se crean o actualizan dos capas reales del proyecto:

- **Curso principal total (L)**, visible inicialmente.
- **Tramo del curso principal 10–85 % (0,75 L)**, oculto inicialmente.

El curso principal se dibuja en **azul claro (#65C7FF)**, con trazo de **1,1 mm** y borde oscuro de **1,5 mm** para que destaque sobre el relieve. El tramo central usa **azul más pálido (#A6E7FF)** y trazo discontinuo; su casilla sigue desactivada inicialmente. El PDF comparte esta simbología.

Puedes activar sus casillas en el panel de capas. Las líneas siguen los centros de las celdas D8: L llega hasta el nodo de cabecera del recorrido, sin prolongarlo hasta el borde literal de la divisoria. El tramo central se interpola sobre ese mismo recorrido entre 0,10·L y 0,85·L, contados desde el cierre.

Las capas generadas permanecen en el proyecto al cerrar el diálogo, hasta pulsar **Borrar Delineado** o señalar un nuevo punto de consulta. Las capas generadas se pueden conservar con el proyecto QGIS; las consultas antiguas conservan sus instantáneas de drenaje archivadas. Los contornos temporales de cuenca y suavizado se retiran al cerrar; los archivos exportados se conservan.

## Fondo MDT y legibilidad de la cuenca

Al activar un MDT mejorado, se muestran **Relieve MDT** y **Altitud MDT** de esa resolución. Puedes cambiar sus casillas en el panel de capas mientras conservas la misma resolución. Al volver a la malla de 500 m se retira el grupo de relieve mejorado.

Cuando se activa, el MDT de la resolución seleccionada se representa con una **paleta natural de verdes salvia luminosos, ocres suaves y tonos de roca**, combinada con **sombreado con luz del noroeste más marcado** para apreciar mejor el relieve. QGIS dibuja ambos directamente desde el MDT real a su resolución nativa, según la escala solicitada. Los ajustes de color y sombreado son exclusivamente visuales: no modifican cotas, direcciones D8, punto de cierre ni parámetros hidrológicos.

La rampa cd-a es obra de Jim Mossman (2005), distribuida en cpt-city. Portions of this work include intellectual property of Jim Mossman and are used herein with permission. Copyright (C) 2005 Jim Mossman. All rights reserved. Su licencia y atribución originales se conservan en `CPT_CITY_LICENSE.txt`.

Al desplazar o ampliar el mapa, la rampa y su leyenda se ajustan automáticamente a las cotas válidas de una ventana de referencia local. Esta ventana parte del rectángulo que encierra la cuenca y añade un **10 % de margen por cada lado**; el rango se calcula sobre su intersección con el encuadre visible. En un acercamiento, se utilizan las cotas del área visible dentro de ese entorno. Así, al alejar el mapa, no se incorporan las cotas de todo el MDT para representar una cuenca pequeña.

Si el encuadre queda completamente fuera del entorno de la cuenca, la ventana se centra en el lienzo y sus dimensiones se limitan a las del entorno: **1,2 veces la anchura y la altura del rectángulo de la cuenca**. Los proyectos antiguos que no contienen este contexto siguen usando el área visible hasta abrir la consulta o recalcular; esa operación incorpora el entorno de referencia.

El cálculo cartográfico se realiza en segundo plano tras una pausa breve de navegación y descarta solicitudes anteriores; respeta el CRS del lienzo, los NoData y la visibilidad de las capas. La iluminación del noroeste a 35° utiliza un realce vertical visual ×3, opacidad del 80 % y mezcla Multiplicar. Al ampliar se suaviza la representación mediante interpolación cúbica spline antes del sombreado; la malla original, los valores del archivo y todos los cálculos hidrológicos permanecen intactos.

El relleno de la cuenca original es **rojo al 20 % de opacidad**, equivalente al **80 % de transparencia** (alfa 51/255), para ver el terreno a través de él. La casilla **Malla de celdas** muestra u oculta la trama independientemente del contorno original y conserva su elección por resolución, también en el proyecto y el PDF. En **Cuenca delineado**, **Malla** empieza marcada en cada resolución nueva. En las consultas nativas se marca para el MDT de 500, 100 o 25 m.

El proyecto carga plegado el grupo de relieve y altitud del MDT mejorado activo. Al cambiar de resolución, se vuelve a cargar el grupo usando los rásteres del MDT correspondiente. **Borrar Delineado** retira los grupos generados del mapa y conserva los rásteres de disco. El mapa mantiene su extensión. El PDF representa la resolución de cálculo activa con sus cursos y su divisoria.

## Suavizado y exportación

El grado **1–45**, con incrementos de **1**, controla un **filtro gaussiano periódico** sobre los anillos remuestreados. Se implementa con NumPy del entorno QGIS. Su escala es:

**σ = min(resolución X, resolución Y) × grado / 15**

El grado **15** equivale a σ de una celda y **45** a tres celdas de la dimensión menor. En una malla de 500 m son 500 y 1500 m. Es una intensidad gradual, no un número de iteraciones.

El **cierre permanece fijo**; cuando es necesario se ajusta localmente el contorno para conservar esa sección. Se exige geometría válida, conservación de partes y huecos e inclusión del cierre. Si un grado no cumple, se informa para reducirlo antes de exportar.

El mapa muestra la original en rojo transparente y la suavizada en azul. El grado es un **entero de 1 a 45**. Si está seleccionada **Suavizada**, esa superficie pasa a ser la superficie de análisis: se recalculan área, perímetro e índices, altitudes, hipsometría, pendiente y TRI, recorridos y tiempos D8, P₀, Pd y sus estadísticos. Las fracciones de celda se ponderan por su área exacta de intersección. La red archivada se recorta de nuevo desde su copia original. El MDT y las direcciones nativas se mantienen como fuentes; el suavizado no rellena el terreno ni desvía los cauces. Desmarcar **Suavizada** recalcula sobre la divisoria original. Los trabajos anteriores se cancelan y se descartan las respuestas tardías; guardar, exportar y generar PDF requiere que termine el conjunto actual.

Las divisorias también se incorporan como **capas vectoriales sin relleno** al administrador de QGIS, por encima del MDT y de CAUMAX. **Cerrar el diálogo conserva estas capas y su visibilidad**, hasta pulsar **Borrar Delineado** o señalar un nuevo punto de consulta. Los archivos GeoPackage se guardan en `HidroCAUMAX/boundaries` dentro del perfil de QGIS, por lo que el proyecto QGIS puede guardar y reabrir sus referencias. La misma consulta y resolución reutilizan las capas; los cambios de grado actualizan su geometría. El botón **Exportar shape** sigue disponible para guardar una copia en otra ubicación.

**Exportar shape** permite elegir Shapefile (.shp) o GeoPackage (.gpkg). Guarda **las geometrías calculadas y mostradas**, sin volver a suavizar. Al seleccionar ambas opciones se generan archivos **_original** y **_suavizada**; con una sola se respeta el nombre elegido. El PDF recoge siempre las casillas, el grado y las medidas actuales.

| Campos de salida | Contenido |
|---|---|
| Q_M3S, T_ANOS | Caudal consultado y periodo de retorno. |
| X_CIERRE, Y_CIERRE | Centro de cierre efectivo, en el CRS de delimitación. |
| FILA_Q, COL_Q | Fila y columna del ráster de caudales, contadas desde 1. |
| N_CELDAS, RES_X_M, RES_Y_M | Celdas vertientes y resolución original en metros. |
| AREA_KM2, PERIM_KM, KC_GRAV, IC_CIRC | Medidas de la geometría guardada, original o suavizada. |
| A_ORIG_KM, P_ORIG_KM, KC_ORIG, IC_ORIG | Medidas de la cuenca de celdas sin suavizar, en la resolución activa. |
| ELONG_R, MELTON, SLOPE_D8, HYP_IDX, TRI_M, RELIEF_M | Parámetros de forma y terreno de la resolución activa. |
| ZMAX_M, ZMIN_M, ZMED_M | Altitudes máxima, mínima y **mediana P50**, en m. |
| LMAIN_KM, L1085_KM | Longitud total del curso principal y de su tramo 10–85 %, en km. |
| TC_H, TC1085_H | Tc del curso completo y Tc de su tramo central, cada uno con su pendiente; h. |
| SMOOTH_N, GEOM_TIPO | Grado **decimal** de Gauss aplicado y tipo de geometría; SMOOTH_N = 0 para la original. |

La capa conserva su CRS real. Se rechazan destinos existentes y sus archivos auxiliares. Conserva juntos los componentes del Shapefile: .shp, .shx, .dbf, .prj y los auxiliares generados.

## Informes y captura GIS

**Informe (PDF)** genera el documento y solicita su apertura en el visor del sistema tras comprobar la exportación. El informe nativo de CAUMAX conserva también la apertura automática. El PDF corresponde a la **resolución activa**, identifica su proveedor y recoge los 19 parámetros, las interpretaciones, fórmulas, observaciones y el estado actual del suavizado. Incluye la curva hipsométrica y los cuantiles de caudal, y añade **P₀ y precipitación máxima diaria de la cuenca** cuando existen resultados o un estado de cálculo de ese panel: medias, coberturas, fuentes, entradas, estimaciones y gráficos aplicables. Distingue datos parciales, no disponibles y no calculados.

Incluye una **imagen GIS de la cuenca completa**, con margen y las capas de contexto visibles. El encuadre se calcula para abarcar la cuenca, independientemente del zoom de trabajo. Generar la captura no modifica el zoom, la selección de capas ni los datos fuente. La imagen, su leyenda y su extensión se guardan con la consulta.

Si el MDT está disponible, la captura se vuelve a generar con el estilo actual. Si una consulta se abre sin sus rásteres, se conserva la **captura PNG guardada** como respaldo: los resultados y geometrías siguen disponibles, aunque esa imagen pueda mantener el estilo de una versión anterior. El relieve interactivo necesita el MDT de origen.

## Guardar y abrir la última divisoria

**Guardar** conserva en el archivo `.hidrocuenca` la resolución de la última delimitación terminada. Por ejemplo, al guardar una divisoria a 100 m se incluyen su cierre, geometría, parámetros, curvas, tablas, capas y resultados asociados. Si has trabajado antes a 5 m, esa ejecución no se añade al proyecto. Se mantienen los archivos auxiliares que necesite el cálculo activo.

Los proyectos anteriores que incluyen varias resoluciones siguen abriéndose. Si quieres conservarlos completos, elige otro nombre al guardar la malla activa. El resto de los cálculos disponibles en la sesión permanece en memoria.

## Exportador del Método Racional incluido

En **CAUMAX → Método Racional → Método racional**, el botón **Guardar cuenca…** permite guardar exactamente los polígonos rojos calculados por CAUMAX como Shapefile o GeoPackage. La integración se activa junto con HidroCAUMAX.

El ZIP conserva además el script original íntegro del usuario en **extras/CAUMAX_Exportador_Divisoria_Original.py** (9478 bytes), como copia de referencia. La integración utiliza su adaptación incluida; no es necesario ejecutar manualmente ese archivo.

## Referencias y validación

- [IGN/CNIG · API-Coverages IDEE: catálogo oficial](https://api-coverages.idee.es/collections?f=json).
- [GRASS GIS 8.5: r.watershed](https://grass.osgeo.org/grass85/manuals/r.watershed.html), cálculo de direcciones de drenaje.
- [HEC-HMS: identificación de cauces mediante un umbral de área acumulada](https://www.hec.usace.army.mil/confluence/hmsdocs/hmsguides/gis-tools-and-terrain-data/creating-a-georeferenced-model-using-hec-hms-gis-tools/preprocessing-terrain-data-to-delineate-subbasin-and-reach-elements). Referencia general para la generación de redes por acumulación; no define por sí sola la posición del cierre de una consulta.
- [TauDEM: D8 Flow Directions](https://hydrology.usu.edu/taudem/taudem5/help53/D8FlowDirections.html), definición local de pendiente, bordes, NoData y depresiones.
- [TauDEM: código y herramientas oficiales](https://github.com/dtarb/TauDEM) y [descargas y dependencias](https://hydrology.usu.edu/taudem/taudem5/downloads.html), para el procesamiento real y sus productos.
- [Norma 5.2-IC, texto consolidado del Ministerio](https://cdn.mitma.gob.es/portal-web-drupal/carreteras/52ic_fom2982016_err_fom1852017_res180326_consolidado.pdf), apartado 2.2.2.5; [Orden FOM/298/2016 en BOE](https://www.boe.es/buscar/doc.php?id=BOE-A-2016-2405).
- [GDAL: TRI Riley y Wilson](https://gdal.org/en/stable/programs/gdal_raster_tri.html) y [Riley, DeGloria y Elliot (1999)](https://arc.lib.montana.edu/ojs/index.php/IJS/article/view/2914).

- [Interpretación automática: criterios docentes, intervalos y aplicabilidad](docs/interpretation-criteria.md), a partir del tema Cuenca Hidrográfica facilitado por el usuario.
El repositorio incluye pruebas reproducibles de cálculo, interfaz, recuperación de resultados y exportación. Los registros históricos locales se mantienen fuera de esta publicación porque contienen rutas y referencias a sesiones de trabajo. HidroCAUMAX v1.0 se distribuye en el canal **estable**; la comprobación de un proyecto concreto debe realizarse en su instalación de QGIS y con sus fuentes de datos.

## Nombre, ayuda y mapa inicial

El nombre visible es **HidroCAUMAX v.1.0**. La barra muestra texto junto a todos los iconos y termina en **Ayuda**. Este botón abre un diálogo con las diez páginas del manual incluido, generado como PDF y disponible sin conexión. **Abrir PDF** abre el mismo documento en el lector del equipo. El PDF y sus vistas se incluyen en `docs/manual/`; `scripts/build_manual.py` permite regenerarlos a partir del contenido y las capturas de `docs/manual_sources/`.

Las capas nuevas de **CAUMAX_CAPAS**, incluida **Mapas raster del IGN**, se cargan desmarcadas. El fondo de inicio se activa debajo del grupo. Si fallan las teselas de **Google Terrain**, se muestra **Relieve sombreado · Topónimos IGN**. El lienzo usa **EPSG:25830** y conserva el centro geográfico y la escala de la vista. La capa vectorial denominada **Red > 50 km²** recibe rosa intenso `#ff1493`, sin cambiar sus geometrías, grosor ni las otras redes. El cambio se aplica también a la capa ya cargada al activar el plugin.

El P0 incluido recibe automáticamente una rampa **RdYlGn rojo → amarillo → verde**, de 0 a 152, con **16 clases por cuantiles**, interpolación lineal y etiquetas enteras. La capa sigue apagada inicialmente. Google Satellite se sitúa debajo de Google Terrain, fuera del grupo general. Al abrir los grupos **Caracterización agroclimática** y **Peligrosidad de inundación · SNCZI** se muestran todas sus capas con las leyendas plegadas; cada leyenda puede abrirse individualmente después.
