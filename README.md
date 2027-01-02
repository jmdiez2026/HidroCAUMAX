# HidroCAUMAX

Complemento para **QGIS 3** que amplía **CAUMAX 3.0** con delimitación y análisis de cuencas, selección de MDT, morfología, curva hipsométrica, umbral de escorrentía P₀, precipitación diaria máxima Pd y consultas de cuantiles.

[Manual de usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf) · [Últimas cinco versiones](CHANGELOG.md) · [Descargas](https://github.com/jmdiez2026/HidroCAUMAX/releases/latest)

<!-- En QGIS aparece como **HidroCAUMAX v.1.0** y la revisión técnica del paquete es **1.0.370**. -->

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
- En **Morfología** de **Cuenca delineado**, la tabla morfométrica presenta 23 parámetros, desde la resolución de celda hasta el TRI. **J** divide el desnivel máximo de la cuenca H por la longitud total del curso principal L, ambos en metros. **JL** y **J10-85** promedian las pendientes por celda del curso completo y de los centros entre el 10 % y el 85 % de L. Cada pendiente interior divide el desnivel entre las celdas vecinas aguas arriba y abajo por la distancia recorrida entre sus centroides siguiendo el cauce D8. **S** promedia las pendientes D8 de la cuenca. **DD** divide la longitud de la red D8 por el área de la cuenca. Por defecto se siguen las direcciones D8 desde las cabeceras de la red oficial Pfafstetter del MITECO hasta el cierre. Los tramos compartidos se cuentan una vez y la fila muestra **[Pafstetter MITECO]**. En esta pestaña, marca **Umbral inicio de cauce** bajo la tabla para fijar el área en km² con dos decimales en el MDT activo. Si falla el ajuste con la red oficial, se aplica el umbral recomendado. Los dos modos por área muestran el umbral aplicado entre corchetes. Las filas compactas muestran cada nombre en una línea. La columna **Parámetro** gana hasta un 10 % de ancho según el espacio disponible. El área (km²), el perímetro (km) y las longitudes L y L10-85 (km) se muestran con cuatro decimales. El número de celdas usa puntos de millar, como 14.957.130. Recorre la tabla con la rueda sin barra vertical. Selecciona celdas y pulsa **Ctrl+C**. El menú del botón derecho permite **Copiar tabla** con encabezados. Tras la curva y la tabla hipsométricas, **Interpretación IA** resume la morfometría en un párrafo. Emplea coma decimal y se actualiza al cambiar el MDT.
- En **Curva Hipsométrica** de **Cuenca delineado**, el campo **Intervalo** tiene un 10 % menos de altura. Al marcar **Curvas de Nivel** se activa **Etiquetas**.
- En **Cuenca delineado**, **Altimetría** reúne el histograma y la **Tabla hipsometría**. **Amplitud** avanza de metro en metro y comparte el intervalo de las curvas de nivel. **Vista 3D** abre Altitud y el **Visor 3D** de la curva abre Hipsometría. La franja de cada barra se señala en QGIS con su color. La franja resaltada en QGIS desaparece al retirar el puntero del histograma o de la tabla. Al pulsar una cota en la curva, se activa por separado el sombreado amarillo y se resalta en violeta el curso principal hasta el primer cruce. El recuadro muestra altitud, área por encima y abscisado. La interpretación altimétrica aparece bajo la curva y la morfométrica, bajo el perfil longitudinal.
- Junto a **Amplitud**, **Altitud mínima en cierre** empieza marcada y agrupa las celdas con cotas inferiores en la cota del cierre. Desmárcala para usar las cotas originales del MDT. Los parámetros morfométricos, el histograma, la curva, el visor y el informe PDF comparten el mínimo elegido. El proyecto conserva la elección.
- En el histograma de **Altimetría**, la primera clase empieza en el mínimo y la última termina en el máximo, aunque resulte más estrecha. El eje del histograma y la **Tabla hipsometría** muestran los extremos con un decimal y los límites interiores como enteros. La tabla desplegada tiene un límite de 189 px de alto, el 90 % del anterior.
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

El [manual de usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf) explica Satélite en las páginas 64 a 67, el pluviograma en la página 72, la hidráulica en la página 77 y las equivalencias de SIOSE a CLC para los cuatro grupos hidrológicos en las páginas 78 a 85.

## Barra de herramientas HidroCAUMAX

**HidroCAUMAX v.1.0** busca actualizaciones, carga las capas oficiales de CAUMAX y completa las referencias de HidroCAUMAX que faltan. Para calcular el caudal punta, abre **Qp · Método Racional**. Para consultar el mapa de máximos, abre **Qci-n · SNCZI**. Pulsa **Abrir**, junto a **HidroCAUMAX v.1.0**, para recuperar un proyecto. **Satélite** está a la derecha de **Delineado Cuenca**. La barra también da acceso a **Hidrograma ModClark**, **Limpiar**, **Actualizar** y **Ayuda**.

Pulsa **Abrir** en la barra o en **Análisis de cuenca** de cierre libre. La sección **Ejemplos** reúne Basturs, Arroyo Berrocal y Arroyo Villalobón con sus datos de referencia. **Ver los valores de cálculo de los proyectos** muestra las magnitudes guardadas. **Abrir otro archivo…** permite seleccionar un `.hidrocuenca` o JSON propio.

En Windows, al minimizar una consulta de máximos, el Método racional o su análisis de cuenca, la barra compacta se sitúa junto a la otra ventana. Arrastra el título para moverla. La chincheta fija la posición y el doble clic restaura la ventana.

El comando nativo **Cargar capas CAUMAX** encuadra la península ibérica y Baleares con un margen, adaptándose al tamaño del mapa y a su sistema de referencia. El encuadre no se impone al abrir un proyecto existente ni al navegar después.

En **Método racional**, el recuadro inferior contiene un único logo GEA, cuatro botones azules y Limpiar capas en rojo claro al extremo derecho. El Calcular original permanece en la fila superior y sigue calculando únicamente el caudal individual.

AEMET · precipitación (inventario histórico), Tramos de ríos · Pfafstetter y Corine Land Cover son capas directas del grupo general, sin un subgrupo intermedio. Los cuatro subgrupos restantes son Extensión zonas inundables, Peligrosidad de inundación · SNCZI, Caracterización agroclimática e IGME.

**Factor R · Erosividad de la lluvia · INES** ocupa el último lugar del grupo de referencia, también cuando se añaden referencias locales opcionales. Se carga con **Capas** y conserva los valores numéricos del servicio oficial; su rampa es **cpt-city `ncl/precip2_17lev`**, compartida con los recortes y sus estilos exportados en IC-5.2 y SNCZI. El cálculo de R de cada cuenca utiliza una descarga local de la ventana necesaria y funciona independientemente de que la referencia esté visible.

## Requisitos

- **QGIS 3.34 a 3.x**, con Python, Qt 5, GDAL y NumPy de su distribución. El código incluye pruebas automatizadas para QGIS; los ensayos con QGIS 3.40.6/GDAL 3.10.3 y los ensayos históricos con Windows corresponden a entregas previas. La nueva entrega requiere comprobarse en sus propios entornos y con los MDT del proyecto.
- **CAUMAX 3.0**, instalado y activo en el mismo perfil de QGIS. Descarga el [ZIP del CEDEX](https://ceh.cedex.es/caumax/caumax_v30.zip) si te falta e instálalo desde **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**.
- **CAUMAX es el único complemento previo.** El delineado y el tratamiento espacial utilizan las bibliotecas incluidas con QGIS. No se usan Processing, SAGA, Whitebox ni proveedores de terceros. Si GRASS ya está incluido en la instalación de QGIS se puede utilizar directamente; en Windows de 64 bits, cuando falta, se usa automáticamente el TauDEM integrado.
- Conexión a los servicios oficiales IGN/CNIG para descargar MDT mejorados. Las fuentes conservan sus condiciones de disponibilidad y uso.
- La lectura local de los resultados está disponible sin conexión. Los recuadros de **Interpretación IA** consultan Pollinations con un resumen numérico.
- En **Windows de 64 bits**, TauDEM 5.5.0, MPI y sus bibliotecas y datos de GDAL/PROJ están incluidos en el ZIP y se preparan automáticamente. Se reutilizan las bibliotecas de ejecución de C++ de QGIS/Windows. En Linux y macOS se utilizan los motores GRASS o TauDEM/MPI disponibles en esa instalación.

<!-- La versión v1.0.370 se distribuye -->
El complemento se distribuye en el canal **estable** (`experimental=False`). El código contiene controles de cobertura, NoData y errores. Sus resultados deben revisarse con las fuentes y la resolución de cada proyecto.

## Instalación

Si ya usas HidroCAUMAX, pulsa **Actualizar** en su barra de herramientas de QGIS. El complemento oficial CAUMAX se instala y administra por separado.

<!--
Descargas de la versión **v1.0.370**:
-->
**Descargas para la versión 1.0.5**

- [Instalador de Windows con desinstalador (1.0.292)](https://github.com/jmdiez2026/HidroCAUMAX/releases/download/v1.0.292/HidroCAUMAX_v1_0_292_Setup.exe).
- [ZIP instalable desde QGIS](https://github.com/jmdiez2026/HidroCAUMAX/releases/download/v1.0.370/HidroCAUMAX_v1_0_370.zip).

**Instalación y desinstalación en Windows**

1. Cierra QGIS y ejecuta el instalador EXE. El asistente usa el perfil `default` de QGIS 3 de tu usuario. Si ya hay una instalación de HidroCAUMAX, guarda una copia anterior.
2. Abre QGIS y comprueba en **Complementos → Administrar e instalar complementos → Instalados** que estén activos **HidroCAUMAX** y el complemento oficial **CAUMAX 3.0**, que se instala por separado.
3. Para quitar HidroCAUMAX, cierra QGIS y entra en **Configuración de Windows → Aplicaciones → Aplicaciones instaladas**. Busca **HidroCAUMAX 1.0 · QGIS 3 · default** y elige **Desinstalar**. Se conservan los proyectos y resultados de `C:\HidroCAUMAX`, las copias anteriores y el complemento oficial CAUMAX.

**Instalación mediante ZIP en Windows, Linux y macOS**

1. Utiliza el ZIP de HidroCAUMAX de la versión que quieras instalar, en la sección **Assets** de GitHub Releases.
2. En QGIS abre **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP** y selecciona el instalable, sin descomprimirlo.
3. Si ya utilizas HidroCAUMAX, acepta sustituir el complemento anterior y reinicia QGIS para cargar juntos todos los módulos de la nueva versión. La carpeta interna permanece como **caumax_consulta** para conservar la identidad de instalación.
4. Comprueba en **Complementos → Administrar e instalar complementos → Instalados** que **CAUMAX** e **HidroCAUMAX** están activos. Carga la cartografía con el botón **HidroCAUMAX** o desde **CAUMAX → Cargar capas CAUMAX**.

El ZIP utiliza el perfil abierto en QGIS. El EXE instala HidroCAUMAX en el perfil `default` de Windows con QGIS cerrado. Ninguno instala, actualiza ni activa CAUMAX.

La [guía detallada del complemento](src/caumax_consulta/README.md) describe las funciones, los cálculos y las limitaciones de cada sección.

## Capas de referencia

**Capas**, a la derecha de **Abrir**, carga CAUMAX y completa las referencias de HidroCAUMAX. Para alternar la carga y retirada de referencias usa **Complementos → HidroCAUMAX → Cargar o retirar capas HidroCAUMAX**. Si no hay referencias, se añade **HidroCAUMAX · Capas de referencia** como grupo independiente **inmediatamente encima de CAUMAX_CAPAS**. El grupo principal aparece abierto; las capas y subgrupos nuevos están desactivados y plegados. Si CAUMAX_CAPAS aún no existe, se coloca en la primera posición del árbol. Se respeta esta prioridad de dibujo aunque el proyecto utilice un orden de capas personalizado.

Al usar la acción del menú con referencias cargadas, se retiran de QGIS, incluida la capa Google Satellite gestionada por HidroCAUMAX aunque esté fuera del grupo. Si se pulsa mientras se están cargando, cancela la carga y retira las referencias incorporadas hasta ese momento. La siguiente pulsación vuelve a cargarlas. Esta alternancia conserva los archivos del disco, las capas ajenas y los resultados D8, de resolución mejorada y de CAUMAX. La acción del menú aparece marcada durante la carga o cuando hay referencias; el texto de ayuda indica la acción que realizará.

La carga incorpora estas referencias:

| Capa o subgrupo | Contenido |
|---|---|
| Red estaciones AEMET | SHP de 3.249 estaciones con precipitación documentada, diferenciadas por su presencia en los catálogos OpenData consultados. |
| Peligrosidad de inundación · SNCZI | Calados fluviales en tonos azules para T = 10, 100 y 500 años. |
| Google Satellite | Imagen de Google mediante conexión XYZ, desactivada inicialmente. |
| Clasificación Pfafstetter | Tramos de ríos clasificados según Pfafstetter modificado, MITECO. |
| Caracterización AgroClimática | Las 17 variables del servicio MAPA, incluida la clasificación de Papadakis. |
| IGME · Mapa Hidrogeológico | Mapa a escala 1:1.000.000 con hidrogeología, cuencas y unidades hidrogeológicas. |
| Corine Land Cover · Ocupación del suelo | Servicio multiescala oficial del IGN/SCNE: CLC2018, SIOSE2014 y SIOSE AR2017, según la escala de visualización. |
| HYSOGs250m · Grupos hidrológicos | Capa local para España con grupos A–D y clases dobles. Se sitúa por encima de la ocupación del suelo y tiene transparencia inicial para combinarlas. |
| LUCAS · Textura USDA | GeoTIFF superficial de 500 m. El archivo obtenido de ESDAC se selecciona en **Complementos → HidroCAUMAX → Cargar textura LUCAS…**. |

Las capas WMS se solicitan al servidor al visualizar el mapa y requieren conexión. El comando conserva el CRS y la extensión actual del proyecto. **Limpiar capas** también retira las referencias y sus grupos vacíos; **Capas** permite cargarlas de nuevo. Cambiar el punto de consulta conserva las referencias.

**Google Satellite** se coloca fuera del grupo de referencias, inmediatamente debajo de **Google Terrain**. Comienza desactivada en cada carga de referencias y se retira con ellas al volver a pulsar **Capas**. Utiliza teselas XYZ del servidor de Google, con atribución a Google y sus proveedores.

Los escenarios SNCZI, las variables agroclimáticas y las capas IGME comienzan desactivados. Al abrir Peligrosidad de inundación · SNCZI o Caracterización agroclimática aparece la lista completa con las leyendas plegadas, sin alterar sus casillas de visibilidad. Si un servicio no responde, se comunican las capas fallidas y las demás pueden seguir cargándose.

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

## Estructura

| Ruta | Contenido |
|---|---|
| `src/caumax_consulta/` | Código y recursos del complemento instalable. |
| `tests/` | Pruebas de cálculo, interfaz, persistencia, exportación y empaquetado. |
| `scripts/` | Preparación y publicación de versiones. |
| `packaging/windows/` | Asistente NSIS e icono del instalador Windows. |
| `.github/workflows/` | Automatización de distribución y del índice de complementos. |

No se incluyen capas de proyectos, sesiones guardadas, cachés, credenciales ni registros locales de validación. Los ensayos generan sus datos de prueba; algunos requieren una instalación externa de CAUMAX, GRASS o TauDEM y se omiten cuando falta ese requisito.

## Preparar una versión

<details>
<summary>Instrucciones técnicas de empaquetado</summary>

El empaquetado utiliza **Python 3.10 o posterior** y su biblioteca estándar; no necesita iniciar QGIS:

```text
python scripts/build_release.py --output dist --tag v1.0.370
```

Genera el ZIP instalable, sus sumas SHA-256 y el índice XML de distribución. Los archivos resultantes quedan fuera del control de versiones mediante `.gitignore`.

Para añadir el instalador Windows se necesitan **NSIS (`makensis`) y 7-Zip (`7z` o `7zz`)** en la máquina de compilación. No se requiere Python en el equipo donde se ejecuta el instalador:

```text
python scripts/build_windows_installer.py --zip dist/HidroCAUMAX_v1_0_370.zip --manifest dist/release_manifest.json --output-dir dist
python scripts/build_release.py --output dist --tag v1.0.370 --reuse-zip dist/HidroCAUMAX_v1_0_370.zip --installer dist/HidroCAUMAX_v1_0_370_Setup.exe --installer-manifest dist/installer_manifest.json
```

El empaquetador verifica los archivos realmente contenidos en el EXE frente al ZIP, registra las fuentes y la versión del compilador y añade el instalador a las sumas SHA-256 y la página de descarga. El ZIP es reproducible byte a byte; no se presupone que dos versiones distintas de NSIS produzcan un EXE idéntico.

</details>

## Pruebas

La validación de esta revisión incluye ajustes manuales repetidos, limpieza global con callbacks tardíos, preservación de capas ajenas, visibilidad del MDT y recuperación de proyectos anteriores. El resultado consolidado se registra en el [historial de la versión](src/caumax_consulta/CHANGELOG.md).

Para verificar el empaquetado, desde la raíz del repositorio:

```text
python -m unittest discover -s tests -p test_release_packaging.py -v
```

Las pruebas funcionales deben ejecutarse con **el Python de QGIS**, que proporciona `qgis`, PyQt, GDAL y NumPy. Las pruebas de informes necesitan además `pypdf`. Un ejemplo para las secciones de caudales, precipitación e informes, desde `tests/`, es:

```text
python -m unittest test_flow_quantiles test_basin_hydrology_widget test_reports test_rational_export -v
```

En Windows puede usarse el lanzador `python-qgis-ltr.bat` o el equivalente de la instalación en lugar de `python`. No se fija una ruta de instalación personal. `tests/check_qgis_env.py` permite comprobar las versiones de QGIS y GDAL del intérprete seleccionado.

Se conservan las regresiones de geometría suavizada, lectura GDAL, guardado completo por resolución y distribución de controles. La interpretación automática añade pruebas de clases y límites, datos ausentes, diferencias entre definiciones y actualización de las filas sin solicitudes de red. Las pruebas del antiguo módulo IA se mantienen como cobertura histórica de código sin conexión a la interfaz actual. Las capas originales del caso de la captura no se distribuyen con el repositorio.

## Publicación y actualizaciones desde QGIS

La distribución se prepara para **GitHub Releases** y para un índice de complementos de QGIS publicado mediante **GitHub Pages**. El flujo de publicación es:

1. Actualizar la versión en los metadatos y verificar el código.
2. Generar y comprobar el paquete.
3. Publicar la etiqueta y el instalable correspondientes.
4. Actualizar `plugins.xml` para que el administrador de complementos de QGIS pueda ofrecer esa versión.

**Actualizaciones de código sin instaladores.** Usa `--source-only` con `scripts/prepare_next_version.py` y añade `[solo-codigo]` al mensaje del último commit que subas a `main`. Se conservan los enlaces de la última distribución y se ejecutan las pruebas correspondientes a los archivos modificados. Para distribuir esa misma revisión más adelante, prepara de nuevo la versión sin `--source-only` y publica la etiqueta correspondiente.

Para publicar una versión, ejecuta `python scripts/prepare_next_version.py --version X.Y.Z` con el nuevo número, actualiza el nombre público en `public_version` y conserva las cinco entradas más recientes en ambos `CHANGELOG.md` y sube los cambios a `main`. GitHub Actions detecta el cambio en `metadata.txt`, comprueba el complemento y publica el paquete y el índice de QGIS. El instalador de Windows y su prueba solo se incluyen si el título del commit que se publica contiene `[con-exe]`. Para publicar una revisión ya subida como código, crea la etiqueta de versión sobre el commit preparado para distribuir.

El índice es `https://jmdiez2026.github.io/HidroCAUMAX/plugins.xml`. Añádelo una sola vez en **Complementos → Administrar e instalar complementos → Configuración → Repositorios de complementos**. El botón **Actualizar** descarga y verifica el paquete de la publicación, conserva las exportaciones y recarga el complemento sin abrir el gestor. Las comprobaciones automáticas solo avisan; instalar requiere pulsar Actualizar. Se rechaza la instalación mientras haya tareas pendientes y se intenta restaurar la versión anterior si falla. El gestor de QGIS sigue siendo una alternativa. No hace falta descargar otro ZIP ni utilizar el servidor oficial de QGIS. La publicación requiere autenticación y acceso al repositorio. La carpeta interna `caumax_consulta` se conserva en las siguientes versiones.

## Licencia y recursos externos

El material de partida no incluye un archivo `LICENSE` ni una declaración explícita de licencia del código de HidroCAUMAX. No se ha añadido ni supuesto una licencia. Queda pendiente que su titular la defina antes de ofrecer permisos de reutilización.

CAUMAX, QGIS, GRASS GIS, TauDEM y las cartografías oficiales son proyectos o recursos externos y conservan sus propias condiciones. El logotipo incluido se mantiene como recurso de la aplicación; su presencia no atribuye una licencia de marca ni de reutilización independiente.

## Nombre, ayuda y mapa inicial

El nombre visible es **HidroCAUMAX v.1.0**. La barra muestra texto junto a todos los iconos y termina en **Ayuda**. Este botón abre un diálogo con las diez páginas del manual incluido, generado como PDF y disponible sin conexión. **Abrir PDF** abre el mismo documento en el lector del equipo. El PDF y sus vistas se incluyen en `docs/manual/`; `scripts/build_manual.py` permite regenerarlos a partir del contenido y las capturas de `docs/manual_sources/`.

Las capas nuevas de **CAUMAX_CAPAS**, incluida **Mapas raster del IGN**, se cargan desmarcadas. El fondo de inicio se activa debajo del grupo. Si fallan las teselas de **Google Terrain**, se muestra **Relieve sombreado · Topónimos IGN**. El lienzo usa **EPSG:25830** y conserva el centro geográfico y la escala de la vista. La capa vectorial denominada **Red > 50 km²** recibe rosa intenso `#ff1493`, sin cambiar sus geometrías, grosor ni las otras redes. El cambio se aplica también a la capa ya cargada al activar el plugin.

El P0 incluido recibe automáticamente una rampa **RdYlGn rojo → amarillo → verde**, de 0 a 152, con **16 clases por cuantiles**, interpolación lineal y etiquetas enteras. La capa sigue apagada inicialmente. Google Satellite se sitúa debajo de Google Terrain, fuera del grupo general. Al abrir los grupos **Caracterización agroclimática** y **Peligrosidad de inundación · SNCZI** se muestran todas sus capas con las leyendas plegadas; cada leyenda puede abrirse individualmente después.
