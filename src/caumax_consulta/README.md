# HidroCAUMAX v.1.0

## Novedades de la versión 1.0.281

- En **Satélite**, pulsa **Clasificar imágenes** para ver la clasificación automática. Si falta el P₀ inicial o posincendio, abre el análisis correspondiente o usa **Vincular cuenca…** con su archivo `.hidrocuenca`. La vinculación es de solo lectura. Para aplicar cambios, termina la supervisión y confirma la operación en la cuenca abierta.
- En **Umbral Po**, marca **Capa externa (tif • EPSG25830)**. Elige un GeoTIFF de una banda en milímetros, sin rotación y con el norte arriba. El cálculo incluye los ceros y descarta los píxeles sin datos.
- En Windows, arrastra por el título la barra de la consulta o del análisis minimizado. La chincheta bloquea su posición y el doble clic restaura la ventana.

## P₀ con SIOSE AR

En **Umbral Po**, marca **HidroCAUMAX SIOSE-AR**. Si el servicio del IGN interrumpe la descarga, pulsa **Reintentar P₀**. El complemento conserva las páginas verificadas y vuelve a aumentar el tamaño de las peticiones cuando el servicio se recupera. Los recortes incompletos siguen pendientes hasta comprobar su cobertura.

En **Ajustar uso**, revisa la campaña del cultivo declarado y el origen de la propuesta. En los herbáceos, una declaración SIGPAC por sí sola conserva la hipótesis inicial. Si coincide con la familia CLC2018, el resultado sigue siendo provisional. La tabla distingue la superficie a la que se asignan **0 mm en A, B, C y D**. Descuenta la franja exterior y pondera cada componente por su porcentaje en el polígono.

[Cómo se comprueba la cobertura y se interpreta el P₀](https://github.com/jmdiez2026/HidroCAUMAX/blob/v1.0.281/docs/siose_campana_y_cobertura.md)

## Resolución del MDT y comparación de P₀ tras un incendio

**Análisis Cuenca** ofrece la malla de **100m×100m** entre 500 y 25 m cuando hay cobertura verificada del MDT25 y motor hidrológico disponible. Cada celda de 100 m representa la elevación media de un bloque de 4 × 4 celdas del [MDT25 del CNIG](https://centrodedescargas.cnig.es/CentroDescargas/mdt25-segunda-cobertura). La procedencia se conserva en los metadatos. Cambiar la resolución vuelve a calcular el drenaje y puede modificar la divisoria, la superficie y los valores medios de la cuenca.

En **Satélite**, termina la supervisión y utiliza **Generar capa P₀ supervisado** para comparar la cuenca antes y después de la reclasificación. El visor utiliza los dos rásteres del grupo hidrológico activo sobre la misma malla. La selección de un máximo, mínimo o promedio entre métodos solo afecta a la media que se aplica al cálculo hidrológico.

- **Cortina**, **Lado a lado**, **P₀ inicial** y **P₀ supervisado** comparten escala y ampliación. En **Diferencia** los valores negativos indican que el umbral ha descendido.
- **Zona** permite analizar la cuenca, la zona quemada y el resto cuando tienen superficie. Las medias ponderan el área válida común. Las celdas que cruzan el perímetro contribuyen a cada zona según el área que ocupan. **Tolerancia** fija el intervalo considerado estable en el resumen y en el CSV.
- **Guardar P₀ inicial (.tif)** y **Guardar P₀ supervisado (.tif)** conservan toda la cuenca, la referencia espacial, la malla y los valores sin datos. Se puede guardar antes de adoptar el cambio.
- Para cambiar el valor aplicado, pulsa **Aplicar P₀ supervisado** y confirma. Al finalizar el reprocesado, **Umbral Po** muestra la nueva media y QGIS activa **Umbral Po interno // Reclasificado · Recorte cuenca** en **HidroCAUMAX · Umbral Po**. La rampa de ceniza, rojos, ámbar y verdes representa el umbral en milímetros. Consulta la severidad del incendio en dNBR. Al restaurar el escenario inicial se recupera la paleta habitual.

Al guardar el proyecto tras aplicar el P₀ supervisado, se conservan el perímetro, las fechas y la media revisada. El proyecto portátil **.hidrocuenca** incluye también el ráster. Para recuperar una revisión de una sesión anterior, usa **Abrir**, selecciona la carpeta guardada y vuelve a aplicar el P₀ en la misma cuenca.

En **Umbral Po**, pulsa **Recortar** para mostrar la capa seleccionada con la divisoria activa. **Editar** se habilita cuando la copia recortada está disponible. Si falta espacio, los controles de transparencia y fondo de satélite pasan debajo de los botones.

## Supervisión de incendios en Satélite

Una clasificación nueva se abre en **Automática**, en modo de solo lectura. Al abrir una revisión guardada se muestra **Supervisada** con los cambios guardados.

- En **Por clase**, elige **Asignar clase** o **Revertir**. Para aceptar la propuesta sin cambiar los valores, selecciona la misma clase de origen y destino.
- En **Por polígono**, marca al menos tres vértices y elige **Confirmar** o **Revertir**.
- **Aplicar Re-clasificación** ejecuta la operación y confirma todos los píxeles válidos pendientes, también fuera de la selección. Actualiza la alternativa de P₀ y conserva la clasificación automática original. Las clases **Probable** y **Altamente probable** modifican el P₀ posincendio. Las otras dos conservan el P₀ de partida.
- Para usar la alternativa en la cuenca, pulsa **Aplicar P₀ supervisado**. Puedes consultar el perímetro en QGIS junto a **Transparencia**. Cambiar la transparencia o la vista conserva los resultados.

## Umbral de escorrentía de la cuenca

Al cambiar de fuente, la pestaña **Umbral Po** conserva en rojo y negrita las últimas medias de la misma consulta. Cada referencia indica el MDT empleado. Solo la fuente marcada interviene en el cálculo. Al completarse el nuevo ráster, se retiran de QGIS y del disco las copias de trabajo anteriores. Los originales, las ediciones, las exportaciones y los archivos protegidos por otros usos se conservan.

## Hidrogramas, hidráulica y gestión de resultados

- **Hidrograma ModClark** permite calcular Clark y ModClark, ajustar el P₀ según la humedad antecedente y exportar el pluviograma, la escorrentía y los hidrogramas a un libro XLS de tres hojas. El XLS requiere openpyxl en QGIS y Excel o LibreOffice para la conversión.
- En **Clark y ModClark**, el botón superior **Guardar** reúne la cuenca y el episodio en un único `.hidrocuenca`. **Abrir** recupera los parámetros, la humedad antecedente, el P₀ original y el aplicado, el pluviograma, las fechas, los datos espaciales y los resultados sin repetir el cálculo. También se pueden guardar borradores y abrir los ZIP de episodios anteriores.
- El recálculo automático viene activado para las consultas nuevas después del primer cálculo. Al abrir un episodio se respeta la preferencia guardada.
- **13. Hidráulica** se encuentra junto a **Satélite**. Con el estudio abierto, elige el caudal punta del método racional para el perfil permanente o un hidrograma completo para simular una crecida. Define la longitud fluvial o marca un punto aguas abajo antes de preparar el MDT de 5 m y las secciones.
- En la simulación transitoria, el control de tiempo sincroniza los perfiles con la extensión del agua, el calado y la velocidad en QGIS. Las velocidades se interpolan entre las medias de las secciones del modelo 1D. Revisa la geometría, los límites del tramo y la rugosidad de Manning. El MDT puede ocultar el lecho sumergido.
- **Limpiar** permite revisar los archivos de trabajo de Animación Clark-ModClark y Umbral Po que se pueden borrar. La opción predeterminada solo retira las capas de QGIS.

El [manual de usuario](docs/manual/Manual_HidroCAUMAX_v1.0.pdf) explica la hidráulica en la página 76 y las equivalencias de SIOSE a CLC para los cuatro grupos hidrológicos en las páginas 77 a 84.

## HidroCAUMAX 1.0.195 · Umbral de escorrentía P₀

La generación de P₀ para CLC y SIOSE AR pondera la superficie de los usos en cada celda de la malla del MDT. La versión incluye las mejoras de las revisiones 1.0.192 a 1.0.194. [Método de cálculo y limitaciones](https://github.com/jmdiez2026/HidroCAUMAX/blob/v1.0.195/docs/precision_generacion_po.md).



## HidroCAUMAX 1.0.152 · Vista 3D a escala real y cinco productos de satélite (16/12/2026)

- **Vista 3D** abre el terreno a **1× real**. **Inicio** restablece esa escala. Se conservan las opciones 3×, 5×, 7× y 10×. Para ver estos cambios en una cuenca anterior, genera de nuevo la vista.
- **Satélite** muestra, en este orden, **Meteosat H40B**, **Sentinel 1-SSM**, **Sentinel 2-NBR**, **NDVI** y **NDMI**. Cada sensor conserva sus fechas. Las imágenes en infrarrojo y color natural siguen disponibles en **Guía**.
- La comparación de lluvia y humedad pondera la superficie de cuenca dentro de cada píxel. **Fechas** admite uno o dos GeoTIFF de H40B o SSM de HidroCAUMAX. La descarga de SSM desde Copernicus requiere acceso a la cuenta. Las imágenes guardadas en el HTML se consultan sin conexión.
- En **Umbral Po**, **Ajustar uso** queda a la derecha de **Ver tabla detallada**. Se mantiene la selección de los tres rásteres y se muestra solo la tabla del cálculo interno. Los botones de HYSOGs pasan a **Grupos hidrológicos HYSOGs**, debajo de **Usos del suelo CLC2000**.

## HidroCAUMAX 1.0.151 · Procedencia de los códigos en las tablas de Po (16/12/2026)

- En **Umbral Po**, sitúa el ratón sobre el código de cualquiera de las tres tablas. La ayuda muestra el código CLC de entrada y el código SNCZI aplicado. Distingue las asignaciones supuestas de las elegidas en **Ajustar uso y laboreo**.
- Por ejemplo, si el inventario indica 32120 y se asume 32122, se ven los dos códigos. Si eliges 32121, se identifica tu elección. Se conservan las fórmulas, los valores de los rásteres de referencia y el formato de los proyectos.

## HidroCAUMAX 1.0.150 · CLC2000 de cinco cifras y desglose del umbral de escorrentía (16/12/2026)

- **Umbral Po** muestra en las tres tablas el origen de los usos del suelo. Sitúa el ratón sobre el código para consultar su procedencia. Un mismo código SNCZI puede proceder de varias fuentes dentro de la cuenca.
- Se conserva el inventario del [Institut Cartogràfic Valencià](https://datos.gob.es/es/catalogo/a10002983-corine-land-cover-clc-2000-en-la-comunitat-valenciana) donde aporta cobertura completa. La [colección MiraMon de la UAB y el CREAF](https://www.miramon.cat/SPA/ColleccionsPreferides.htm) permite leer el campo `CODE_00_5` de I&CLC2000 España del IGN, versión 2, a escala 1:100.000. Se comprueba cada componente antes de utilizarlo. La primera consulta nacional descarga unos 250 MB y conserva unos 345 MB en caché. Requiere el [controlador MiraMonVector de GDAL](https://gdal.org/en/stable/drivers/vector/miramon.html).
- Si falta cobertura se consultan también los inventarios de [geoEuskadi](https://www.euskadi.eus/corine-land-cover-pais-vasco/web01-a3ogaoce/es/) y [REDIAM](https://portalrediam.cica.es/descargas?path=%2F01_CARACTERIZACION_TERRITORIO%2F06_USOS_COBERTURAS%2F01_CORINE_LAND_COVER%2FCLC_1990_2000_Andalucia) en sus ámbitos. Para las clases generales de tres cifras se contrastan coberturas compatibles de [SIOSE 2005](https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/SIOSE_2005/FeatureServer/0). Las estimaciones se guardan en `SNCZI_EST` y los códigos originales en `CLC_NAC`. Si persiste la ambigüedad se mantiene la clase general y se indican los supuestos de cálculo.
- El MDT activo define la malla de cálculo de áreas y pendientes. El grupo hidrológico se obtiene de HYSOGs y conserva el detalle de su fuente. Las tablas de referencia cruzan estas zonas con los Po de cada ráster. [MITECO documenta](https://www.miteco.gob.es/content/dam/miteco/es/agua/temas/gestion-de-los-riesgos-de-inundacion/snczi/Mapa-de-caudales-maximos/Acerca_de.pdf#page=3) que CAUMAX 3.0 incorpora cambios de usos de 2006, 2012 y 2018. El Po en milímetros por sí solo no identifica un uso del suelo.
- Al guardar una aplicación se conserva la procedencia de los códigos. Si una edición de CLC queda pendiente, se avisa para que el proyecto guarde los polígonos y el Po que les corresponde.

## HidroCAUMAX 1.0.149 · Edición de aguaceros, umbral de escorrentía y satélite (16/12/2026)

- En **Aguacero Bloques**, la duración «Otra (h)» y el intervalo Δt admiten coma y punto decimal. Las actualizaciones periódicas de CAUMAX respetan las ediciones en curso. Intro confirma el valor.
- En **Editar ráster**, Ctrl + arrastrar añade rectángulos y conserva las intersecciones. Ctrl + clic alterna una celda.
- Las tres tablas de **Umbral Po** permiten destacar cada fila en el mapa. Un segundo clic en **Recorte capa Po** retira de QGIS y del disco las copias temporales sin uso. Se conservan las fuentes, las exportaciones y las ediciones necesarias para el cálculo.
- El Po interno pondera las superficies de cada uso en celdas de 100 m o más. Se consulta el inventario CLC2000 del Institut Cartogràfic Valencià cuando cubre la zona completa. Las tablas distinguen códigos de origen, asignaciones supuestas y número de filas.
- En **Satélite** se muestra la divisoria sobre las imágenes. Los productos meteorológicos incluyen media, mínimo y máximo en la cuenca para los datos cuantificables de cada fecha, excluyendo el buffer.

## HidroCAUMAX 1.0.148 · Umbral de escorrentía y comparación de imágenes de satélite (15/12/2026)

- En **Umbral Po**, abre o pliega **Ver tabla detallada** de HidroCAUMAX, MITECO (500 m) y AdrLBallesteros (100 m) de forma independiente. Las dos referencias se calculan al desplegarlas. Puedes comparar las tres tablas sin cambiar la capa elegida para el Método Racional.
- Cada referencia conserva el Po de su propia malla, incluidas las ediciones. El desglose pondera la superficie de cada intersección dentro de la cuenca. El aporte en milímetros de cada fila es su Po multiplicado por esa superficie y dividido por la superficie válida. La suma de los aportes antes de redondear reproduce el Po medio.
- El grupo hidrológico, el uso CLC2000, el código SNCZI, la pendiente y el laboreo proceden de la clasificación interna. Si falta esa información, la tabla agrupa las superficies por valor de Po e indica «Sin clasificación interna».
- En Windows, la chincheta verde sobre fondo blanco queda a la izquierda de Minimizar. La chincheta vertical fija el análisis y la inclinada permite cerrarlo junto con CAUMAX.
- La primera fila de **Umbral Po** reúne **Recorte capa Po**, **Buffer** y su ancho en metros. La segunda incluye **Editar ráster**, **Rampa** y **Exportar**. El ancho se puede editar en la capa interna. En las otras dos fuentes se muestra la distancia guardada en el recorte.
- **Satélite** reutiliza la divisoria disponible a su resolución original. Si falta, la delimita con el MDT y las direcciones de CAUMAX de 500 × 500 m y la selecciona al abrir el diálogo. Si falta el punto de cierre o hay varios, márcalo en el mapa o pulsa Esc para cancelar.
- **Satélite** consulta automáticamente las fechas al abrir el diálogo y al cambiar la divisoria, el buffer, el producto, el tamaño del píxel o los filtros de fechas y nubes. Si modificas varios ajustes seguidos, se aplica la última combinación. Elige las fechas A y B y pulsa **Descargar y comparar** cuando quieras obtener las imágenes.
- En **Meteorología**, **Meteosat H40B** ofrece tasas instantáneas de lluvia en mm/h y calcula el cambio B − A. La malla de salida de 1 km conserva el detalle del servicio. El sensor tiene 2 km en el nadir y una resolución más gruesa sobre España. Las fechas incluyen la hora UTC. Se ofrecen los instantes publicados, habitualmente cada 10 minutos. Copyright EUMETSAT.
- **Radar AEMET** permite consultar reflectividad regional en dBZ y lluvia acumulada en 1 o 6 horas. Se utiliza el mapa regional a tamaño completo, con píxel de salida de 400 m. La medición original y el píxel de salida pueden tener resoluciones distintas. Elige dos horas para comparar los colores. La consulta del mapa indica intervalos de la leyenda. El gris claro indica ausencia de señal representada. Fuente © AEMET.
- En **Forestal**, el índice **BSI** de Sentinel-2 a 20 m ayuda a identificar suelo expuesto. Para valorar el riesgo de erosión hídrica, contrástalo con NDVI, la pendiente, el tipo de suelo y la lluvia.
- **Sentinel-1 SSM** estima la saturación de los primeros centímetros del suelo en porcentaje a 1 km. La diferencia se indica en puntos porcentuales. La cobertura depende de las pasadas del satélite. El catálogo es público. Para descargar se admite un token temporal de Copernicus Data Space o las variables de entorno HIDROCAUMAX_CDSE_TOKEN o HIDROCAUMAX_CDSE_ACCESS_KEY y HIDROCAUMAX_CDSE_SECRET_KEY. También se puede elegir el GeoTIFF original de cada fecha.
- **Explicación detallada** abre en el navegador una página local con el significado del producto, las escalas de color, el cálculo e interpretación del cambio y las fuentes. Incluye la comparación activa cuando hay imágenes cargadas.
- Con **Cargar en QGIS** marcado se conserva la última descarga de cada producto del proyecto activo. Después de cargar correctamente todas las imágenes nuevas se retiran los grupos anteriores de ese producto y se eliminan sus GeoTIFF, auxiliares y registros de consulta verificados. Se respetan las exportaciones, los datos de proyectos portables y los archivos en uso. Cambiar los filtros o cancelar la descarga conserva las capas anteriores.
- El mapa y la escala ocupan dos tercios del visor. Usa la rueda o **+** y **−** para ampliar o reducir la imagen, arrastra para desplazarte y pulsa **Ajustar** para volver a la extensión completa. A, B y la diferencia comparten el encuadre. En **Cortina**, arrastra la línea para moverla.
- **Interpretación** explica las fechas, la nubosidad de las teselas, la cobertura válida y el cambio en la zona elegida. CLC2000 y HYSOGs describen la cuenca cuando hay información local suficiente. El zoom conserva las estadísticas de la zona completa.
- **Lluvia previa · NASA POWER** está activada al inicio. Al descargar las imágenes, se envían a NASA POWER las coordenadas redondeadas de un punto de la cuenca y el intervalo de consulta. Desmarca la opción antes de descargar si prefieres omitir esta consulta. Se presentan las estimaciones regionales de los 7 y 30 días UTC completos anteriores a cada imagen y, si la serie está completa, la referencia de 1991 a 2020 para los 30 días.
- En **Rásteres Morfología y Drenaje**, los controles se reparten en filas según el ancho disponible. El deslizador de transparencia es más corto y conserva su intervalo del 0 al 100 %. El botón se llama **Exportar rásteres**.

## HidroCAUMAX 1.0.147 · Fijar la ventana de análisis (15/12/2026)

- Usa la chincheta de la esquina superior derecha del análisis de caudales máximos (SNCZI) o del Método Racional (IC-5.2). Con la chincheta verde, el análisis permanece en primer plano y sigue abierto al cerrar su ventana de CAUMAX. Con la chincheta inclinada, ambas ventanas se cierran juntas al cerrar CAUMAX. Puedes cerrar solo el análisis en cualquier momento.
- La selección temporal de un punto en el mapa conserva el análisis. Los proyectos recuperados respetan la misma preferencia. Cambiar la chincheta conserva la pestaña, la posición y el tamaño de la ventana.
- QGIS recuerda la elección por separado para caudales máximos, Método Racional automático y modo manual. De inicio se conserva el comportamiento anterior de cada uno. Los dos primeros aparecen fijados y el manual se cierra con su formulario. Si fijas el análisis manual, podrás seguir editando y guardar la aplicación después de cerrar CAUMAX.

## HidroCAUMAX 1.0.146 · Fechas y cambios de superficie en Vista 3D (15/12/2026)

- En **Vista 3D → Satélite → Fechas**, indica dos días y pulsa **Consultar Sentinel-2**. El visor lista las tomas disponibles alrededor de cada día, la separación en días y el porcentaje de nubes de las teselas. Puedes ajustar el intervalo de búsqueda y la nubosidad. Si escribes el mismo día en A y B, el visor propone una toma anterior y otra posterior al suceso cuando las hay. Revisa las fechas seleccionadas antes de pulsar **Aplicar y comparar**.
- **Guía** explica cómo interpretar el color natural, el infrarrojo, el NDVI y el NDMI. El NDMI está relacionado con el agua en la vegetación. La medición de humedad del suelo requiere datos específicos. Para investigar un incendio, contrasta el antes y el después con **NBR · Áreas quemadas** desde **Satélite → Forestal** en QGIS.
- **Áreas** compara NDVI y NDMI en la parte de la cuenca válida en ambas fechas. Muestra medias, cambio B − A, hectáreas y porcentajes de descenso, estabilidad y aumento, cobertura común y superficie excluida. La tolerancia inicial ±0,050 incluye ambos extremos y es ajustable. **Ver cambio en 3D** pinta el descenso en naranja, la estabilidad en gris claro y el aumento en verde. Puedes descargar el resumen en CSV.
- La superficie se estima por centros de píxel en la malla de cada índice. Se utilizan los valores guardados en el HTML con tres decimales. Puede haber diferencias de redondeo respecto al cálculo con los GeoTIFF originales. La cobertura de la cuenca puede diferir de la nubosidad de la tesela. Dos imágenes por sí solas no bastan para atribuir un cambio a sequía o incendio.
- Las imágenes incluidas en el HTML funcionan sin conexión. La consulta opcional transmite a Earth Search la extensión del terreno, las fechas y los filtros. La descarga lee únicamente bloques de los GeoTIFF públicos de Sentinel-2 necesarios para el recorte. **Guardar HTML actual** descarga una copia autónoma con las dos imágenes aplicadas y la tolerancia de comparación. Las fechas del proyecto de QGIS se conservan.

## HidroCAUMAX 1.0.145 · Vista 3D de la cuenca (15/12/2026)

- En **Morfometría**, pulsa **Vista 3D** a la derecha de **Morfología de la cuenca**. Está disponible en el Método Racional y en el análisis de las capas de caudales máximos. La preparación se puede cancelar. Al terminar se abre `Vista_3D.html` en el navegador predeterminado.
- Cada vista ocupa una carpeta propia dentro de `C:\HidroCAUMAX\VISTA3D` en Windows. Incluye la divisoria activa y los puntos de cierre en GeoPackage, el MDT de 5 × 5 m en GeoTIFF, la red D8 de 5 m y, si está disponible, una copia independiente de la red original. Activa **Red original** para compararla en rosa con **Drenaje D8** en azul. La resolución y los resultados de la consulta de QGIS se conservan.
- El HTML lleva los datos incorporados y se puede copiar y abrir sin conexión ni servicios de IA. Utiliza un navegador con WebGL 2 y descompresión de datos compatible. Permite girar e inclinar el terreno, cambiar la escala vertical, consultar cotas y pendientes, ver curvas de nivel cada 10 m, trazar perfiles, consultar el área vertiente y exportar CSV y PNG. En **Hidrología** se muestran los indicadores y la curva hipsométrica.
- La vista usa celdas de 5 m en ETRS89 / UTM 30N cuyos centros están dentro de la divisoria. Ajusta el cierre al centro más cercano dentro de la cuenca, hasta 10 m. Calcula un drenaje D8 propio mediante Priority-Flood desde el cierre, descenso de mayor pendiente y encaminamiento de zonas llanas. El umbral de inicio es el 0,5 % de las celdas de cuenca, redondeado hacia arriba. Las cotas del perfil proceden del MDT original. La superficie rasterizada y el trazado pueden diferir de los de la consulta. La malla debe estar conectada y el recorte admite hasta 8192 píxeles por lado y 20 millones de celdas.
- Se reutilizan los datos locales y la caché. Si falta el MDT de 5 m se necesita conexión para descargarlo del IGN/CNIG. Se intenta completar la ortofoto PNOA y hasta dos fechas de Sentinel-2 con color natural, infrarrojo, NDVI y NDMI. Las consultas a los servicios cartográficos externos utilizan la extensión de la zona. La ausencia de imágenes permite seguir usando el relieve y la hidrología.

## HidroCAUMAX 1.0.144 · Comparación de índices por zonas (15/12/2026)

- En **Satélite**, al comparar dos fechas de NDVI, NDMI o NBR, elige **Cuenca**, **Solo buffer** o **Cuenca y buffer**. La opción **Resaltar zona** atenúa el resto de la imagen en el visor. Los GeoTIFF conservan el recorte completo. **Ampliar visor** oculta los controles de búsqueda.
- La escala de color se adapta al índice o a la diferencia B − A. La cobertura, las medias y los cambios se calculan sobre los píxeles de salida utilizables en ambas fechas. Las hectáreas se estiman con el tamaño de píxel y los centros de celda de cada zona. Si ningún centro cae dentro de la cuenca, se omite su estimación de superficie.
- **Tolerancia ±** clasifica el cambio del índice. Por ejemplo, con el valor inicial 0,050 se cuentan como estables los cambios entre −0,050 y +0,050, incluidos los extremos. El valor se puede ajustar sin descargar de nuevo las imágenes. Es un criterio de comparación que por sí solo no identifica incendios ni pérdida de bosque. **Exportar CSV** guarda el resumen de todas las zonas con la tolerancia elegida, las fechas, la cobertura, las medias y los cambios en hectáreas y porcentaje de la superficie común válida.
- Con **Excluir nubes y sombras**, la máscara se aplica antes de promediar las bandas de Sentinel-2. Al elegir un píxel de salida mayor, cada promedio usa las muestras despejadas disponibles. La cobertura informa de los píxeles de salida válidos, aunque solo una parte de ellos estuviera despejada a la resolución original.

## HidroCAUMAX 1.0.143 · Satélite (15/12/2026)

- En la barra de HidroCAUMAX, **Satélite** permite elegir una divisoria, añadir un buffer de 1 km por defecto y consultar las imágenes disponibles. Con 0 km se recorta únicamente el interior de la cuenca. El contorno de consulta se puede previsualizar en el mapa.
- En **Forestal**, [Sentinel-2 L2A](https://registry.opendata.aws/sentinel-2-l2a-cogs/) ofrece color natural y NDVI a 10 m, NDMI y NBR a 20 m. Puedes limitar la nubosidad de las teselas, enmascarar nubes y sombras y elegir un píxel de salida mayor.
- En **Meteorología**, [NASA GIBS](https://nasa-gibs.github.io/gibs-api-docs/available-visualizations/) ofrece imágenes de temperatura terrestre diurna y nocturna, nubosidad, temperatura del tope de las nubes, tasa de precipitación y cubierta de nieve. Son imágenes en color con leyenda. El catálogo indica las fechas publicadas y se comprueba la cobertura de la cuenca al descargar. IMERG representa una tasa en mm/h, distinta de la precipitación diaria acumulada.
- Elige un intervalo de hasta 366 días o activa **Buscar alrededor de cada fecha** para comparar épocas de años diferentes. Espera a que se actualice la lista y selecciona las observaciones A y B. Desmarca **Comparar** para obtener una sola imagen.
- **Descargar y comparar** crea una carpeta por consulta con los GeoTIFF alineados y un registro de la consulta. Permite mostrar las capas en QGIS y comparar las fechas mediante cortina o lado a lado. Para los índices, la diferencia B − A y las medias se calculan sobre los píxeles válidos en ambas fechas, incluido el buffer. El cambio de NBR utiliza ese mismo orden.
- Las consultas utilizan servicios públicos por Internet. La búsqueda de Sentinel-2 transmite la extensión y los filtros a Earth Search. Los recortes se procesan localmente. Las imágenes cargadas en QGIS se incorporan al archivo de la aplicación correspondiente al guardar.

## HidroCAUMAX 1.0.142 (15/12/2026)

- La pestaña Umbral Po permite calcular una tercera capa en la malla del MDT activo. La tabla reúne grupo hidrológico, uso CLC2000, código SNCZI, pendiente, laboreo, Po y superficie. Permite revisar la asignación de uso y laboreo y localizar cada clase en el mapa.
- El editor de las tres fuentes de Po incluye las tablas CLC-SNCZI con buscador. En la capa interna se puede cambiar el ancho del buffer. La interpretación resume los resultados con reglas locales.
- Al cambiar de resolución en el análisis del Método Racional se actualizan el área, el tiempo de concentración del curso completo y la cruz verde del extremo aguas arriba. La fila del tramo L10-85 se distingue con un azul más claro.
- Guardar APLICACIÓN reúne en un archivo `.hidrocuenca` los datos consultados y generados, las resoluciones disponibles, las capas locales configuradas y la cuenca mínima de cálculo. Se mantiene la lectura de las aplicaciones JSON anteriores.
- Detén el ratón un segundo sobre una capa de HidroCAUMAX para consultar la celda ráster o los atributos de la entidad. La capa activa tiene prioridad entre las visibles.
- El manual ilustrado incluye ejemplos de entrada y resultados, esquemas y fotografías de las diez formas del relieve en Geomorphons.

## HidroCAUMAX 1.0.141 (15/12/2026)

- Pulsa el botón de recorte una vez para mostrar la capa en QGIS. Vuelve a pulsarlo para retirarla del mapa y eliminar los archivos temporales del recorte, incluida su franja de contexto. Una tercera pulsación permite recuperarla.
- Este comportamiento se aplica a las dos fuentes de Po, Pd-T por periodo, los factores K y R, Ccc, HYSOGs, CLC2000, IGME y las variables agroclimáticas seleccionadas, en los diálogos donde están disponibles.
- Se mantienen los resultados y se protegen los originales, las exportaciones, las ediciones aplicadas y los archivos vinculados a proyectos guardados o a otras capas en uso.

## HidroCAUMAX 1.0.140 (15/12/2026)

- «Lluvias Máximas (Pd-T)» aparece justo a la izquierda de «Caudales Máximos» en IC-5.2, tanto en modo automático como manual, y en el análisis de cuenca de SNCZI.
- La tabla de caudales del Método Racional muestra T, Qp-CEDEX y Qp-Externo. Solo se calcula Qp-Externo si has introducido una Pd externa para ese mismo periodo. Esta regla también se aplica a la MCO de 3,5 años. La columna queda en blanco en los demás periodos.
- Las consultas de cuantiles y periodos de retorno usan exclusivamente la serie CEDEX. Si hay datos externos, un aviso aclara que la consulta es de referencia. El Método Racional sigue dando prioridad a la lluvia externa del periodo elegido.

## HidroCAUMAX 1.0.139 (15/12/2026)

- En «Lluvias Máximas (Pd-T)», «Pd-CEDEX (mm)» conserva la media original. Puedes escribir o pegar una columna de valores en «Pd-Externo (mm)». También se registran las lluvias que introduzcas en el Método racional para los periodos de la tabla. Pulsa Supr para volver a usar el dato del CEDEX.
- «Caudales Máximos (Qp-T)» muestra la lluvia aplicada y los caudales de ambas procedencias. Los cálculos dan prioridad al caudal obtenido con la lluvia externa de cada periodo. Las celdas con datos externos tienen fondo azul claro.
- En los modos automático y manual, pulsa la leyenda de las gráficas de lluvias y caudales para mostrar u ocultar cada serie. La visibilidad no cambia los resultados.

## HidroCAUMAX 1.0.138 (14/12/2026)

- «HidroCAUMAX v.1.0» inicia «Actualizar» en segundo plano y a continuación ejecuta la carga oficial de capas de CAUMAX.
- «Capas» crea el grupo «HidroCAUMAX · Capas de referencia» plegado y con la casilla marcada. Si lo despliegas mientras se cargan los servicios, permanece abierto.
- «Abrir proyecto» ejecuta «Limpiar capas» antes de mostrar el selector para un JSON o un paquete .hidrocuenca. Si cancelas la apertura, el mapa queda limpio. Se conservan los archivos en disco, las capas oficiales de CAUMAX y las capas ajenas a HidroCAUMAX.
- El manual de usuario explica los tres cambios en las páginas 5, 7, 40 y 42.

## HidroCAUMAX 1.0.137 (14/12/2026)

- En el Método racional automático, la barra GEA muestra arriba «IC-5.2 Análisis Cuenca» y «Guardar APLICACIÓN». Debajo quedan «Generar capas D8» y «Guardar Divisoria». «Guardar Cierre» sigue disponible dentro del análisis.
- En Cálculo Manual, la fila inferior reúne «Modo automático», «IC-5.2 Análisis Cuenca» y «Guardar APLICACIÓN». También puedes guardar desde la esquina superior derecha del recuadro verde del análisis manual.
- «Abrir proyecto» recupera las aplicaciones manuales en JSON, con o sin punto de estudio. Se conservan las entradas, los valores de referencia, el escenario climático, los ajustes del aguacero y las ediciones por periodo. El manual de usuario explica ambos recorridos.

## HidroCAUMAX 1.0.136 (14/12/2026)

- En «Pluviograma Sintético», el resumen azul ocupa el ancho del gráfico y ajusta la altura al texto. «Tipo de gráfico», el desplegable y «Acumulada» quedan alineados en una fila debajo.
- «Escorrentía (Ei)» en la leyenda permite mostrar y ocultar las columnas rojas también en el hietograma. Las barras expresan la intensidad en mm/h y la escala se adapta a las series visibles. El pluviograma, la tabla y los acumulados conservan los valores en mm.
- La exportación a Excel respeta la selección y las unidades del gráfico. La página 18 del manual explica cómo ver las escorrentías pequeñas. Se conservan los cálculos de lluvia, escorrentía y caudal.

## HidroCAUMAX 1.0.135 (13/12/2026)

- El instalador de Windows y el ZIP de QGIS instalan únicamente HidroCAUMAX. El complemento oficial CAUMAX 3.0 se instala y activa por separado en el mismo perfil de QGIS. Si ya lo tienes, se conservan sus archivos y su estado de activación.
- El Manual de Usuario incluye la instalación independiente, el modo manual, la edición de variables, la consulta en un radio de 500 m y un ejemplo con seis bloques y tres condiciones de humedad. Abre **Ayuda → Manual de Usuario** para consultarlo sin conexión.
- Se mantiene la corrección del cierre de QGIS de la versión 1.0.134. Los cálculos hidrológicos se conservan sin cambios.

## HidroCAUMAX 1.0.134 (12/12/2026)

- La versión 1.0.134 incluía y activaba CAUMAX 3.0. Desde la 1.0.135 se gestiona por separado.
- Si ya tienes CAUMAX instalado, se conserva su carpeta. Desinstalar HidroCAUMAX deja disponible el complemento oficial.
- Se ha corregido un fallo al cerrar QGIS cuando las herramientas de CAUMAX se descargaban antes que las de HidroCAUMAX.

## HidroCAUMAX 1.0.133 (12/12/2026)

- En «Cálculo Manual», la celda del umbral de escorrentía básico (Po) se destaca en naranja claro y mantiene el texto negro. El umbral corregido (Po′) conserva el fondo blanco.

## HidroCAUMAX 1.0.132 (12/12/2026)

- En el método racional, la línea de precipitación Pd-T queda centrada verticalmente entre las filas contiguas. El logotipo de HidroMET conserva el enlace y se muestra al 90 % de su ancho y alto anteriores en ambos modos.
- En «Cálculo Manual», «Modo normal», «Guardar punto de estudio» e «IC-5.2 Análisis Cuenca» comparten una fila. «Guardar Divisoria» y «Generar capas D8» permanecen ocultos y desactivados hasta volver al modo normal.
- «Guardar punto de estudio» guarda en un SHP de puntos el centro exacto del círculo de 500 m, seleccionado en el mapa o introducido mediante X e Y, en ETRS89 / UTM 30N. El círculo de consulta sigue siendo temporal y el cierre del cálculo automático se conserva por separado.

## HidroCAUMAX 1.0.131 (12/12/2026)

- El botón «Modo Manual» bajo el logotipo de GEA muestra el texto en verde fluorescente sobre el fondo verde oscuro habitual. Al entrar en el modo manual, «Modo normal» conserva el texto blanco.

## HidroCAUMAX 1.0.130 (12/12/2026)

- En «Aguacero Bloques», el recuadro azul muestra el coeficiente de escorrentía SCS con tres decimales y su porcentaje con dos, por ejemplo C = 0,018 (1,79 %). Ambos se calculan con la precisión completa de la relación entre escorrentía y precipitación. El cambio se aplica en modo manual y automático.
- El recuadro azul se sitúa a la derecha de «Tipo gráfico». «Acumulada» es la única casilla. Pulsa «Escorrentía (Ei)» o «Coeficiente de escorrentía (Ci)» en la leyenda para mostrar u ocultar cada serie.
- Los dos ejes verticales se ajustan a las series visibles. Ci y la curva acumulada se alternan en el eje derecho. La tabla mantiene todos los valores y el gráfico de Excel respeta la selección.
- En «Detalles del cálculo», la columna de escorrentía acumulada «∑Ei (mm)» aumenta un 20 % respecto a su anchura anterior. El encabezado y los valores quedan centrados.
- En modo manual se muestra «Red 10 km²» de CAUMAX_CAPAS sobre Google Terrain. Durante la selección se ven los tramos de 10 a 50 km² y de más de 50 km² a cualquier escala. El clic libre sitúa el círculo de 500 m en la posición del ratón, sin ajuste a los cauces ni selección de entidades.
- Al terminar o cancelar se recuperan la herramienta y los límites de escala previos. Al salir del modo manual se restaura la visibilidad anterior de las capas respetando los cambios del usuario.

## HidroCAUMAX 1.0.129 (12/12/2026)

- En «Aguacero Bloques» se ve el título «Patrón temporal» y, a su derecha, el nuevo selector «Humedad Antecedente». En ventanas estrechas los dos desplegables pasan juntos a la siguiente fila.
- En modo manual y automático, «Normal Po-II» usa por defecto el Po básico del ráster o el introducido a mano. «Suelo seco Po -I» aplica 2,4191 × Po básico y «Suelo húmedo Po-III» aplica 0,4417 × Po básico. Los cálculos conservan la precisión del valor de partida.
- La humedad afecta únicamente a la escorrentía SCS-MOPU del aguacero. Se actualizan el inicio, los intervalos, la acumulada, los coeficientes de escorrentía, la gráfica, la tabla y la exportación a Excel. El método racional conserva sus correcciones por región y periodo de retorno (Po′ = Po × βm × FT) y su caudal.
- Al abrir una consulta guardada se recuperan la humedad y el Po básico de ese cálculo. Las consultas antiguas usan humedad normal. Para abrir las nuevas consultas con el selector se necesita la versión 1.0.129 o posterior.

## HidroCAUMAX 1.0.128 (12/12/2026)

- En «Aguacero Bloques» se ha eliminado la casilla «Etiquetas». El pluviograma y el hietograma muestran siempre las cifras de los bloques visibles, también al abrir consultas guardadas con la casilla desmarcada.
- El cambio se aplica al modo manual, al cálculo normal IC-5.2, a SNCZI y a los gráficos exportados a Excel. Se mantienen los controles de acumulada y escorrentía y los cálculos de lluvia y caudal.

## HidroCAUMAX 1.0.127 (12/12/2026)

- En «Aguacero Bloques», las columnas de «Detalles del cálculo» ganan un 10 % de anchura respecto al contenido, con redondeo al píxel. El recuadro termina en la última fila visible. A partir de once bloques se puede recorrer la tabla verticalmente.
- Los controles de «Pluviograma Sintético» se distribuyen en función de la anchura disponible. En ventanas estrechas, las cuatro casillas se reparten en dos filas sin barra horizontal. Si hace falta, se abrevia el encabezado de las columnas.
- Se aplica al modo manual, al cálculo normal IC-5.2 y a SNCZI. Se mantienen los cinco apartados del análisis manual, el círculo rojo de 500 m, las cinco celdas azules y la escorrentía SCS sin la línea de comparación.
- Se conserva el orden de los bloques alternos. En el ejemplo de seis intervalos, la lluvia en mm sigue la secuencia 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22.

## HidroCAUMAX 1.0.126 (12/12/2026)

- En «Modo Manual», «IC-5.2 Análisis Cuenca» abre cinco pestañas. Se conservan Caudales Máximos (Qp-T), Lluvias Máximas (Pd-T), Umbral Po, Aguacero Bloques y Agroclimático. Los nombres se acortan en ventanas estrechas. Se abre primero el aguacero, con el resumen SCS y sin la línea de comparación con el cálculo racional. No hay morfometría, perfil ni curva hipsométrica porque el cálculo manual no delimita una cuenca.
- Al entrar se oculta «Red 10 km²» en CAUMAX_CAPAS y se activa Google Terrain si está cargado. Al salir se recupera la visibilidad previa, respetando los cambios del usuario.
- «Seleccionar en mapa» crea un polígono SHP temporal centrado en el clic, con radio de 500 m, interior transparente y contorno rojo. Otro clic sustituye el círculo anterior. Se retira al salir del modo manual.
- Las medias de Pd, I1/Id y, si se activa, Ccc ponderan el área de cada celda dentro del círculo. Los coeficientes βm y FT proceden de la región del centro. Todos los datos del formulario se pueden corregir y el caudal se actualiza al editar. El área y el umbral básico Po siguen siendo los introducidos por el usuario.
- En «Datos de entrada» las etiquetas y cifras se muestran en negro. Pd-T, Ccc, I1/Id, βm y FT mantienen el fondo azul claro incluso al editarlos. Las demás casillas tienen fondo blanco.
- En Caudales y Lluvias se pueden consultar las curvas en ambos sentidos y completar Pd y Ccc por periodo, incluso sin punto. El periodo activo se edita en el formulario. Los valores manuales de βm y FT se aplican a toda la serie. Los ajustes individuales de lluvia e intensidad corresponden al periodo elegido.
- Umbral Po muestra los correctores por periodo y, con punto de estudio, compara los dos mapas de Po y consulta suelos, usos del suelo e hidrogeología. Agroclimático consulta las variables del MAPA sobre el mismo círculo. Las herramientas de edición de rásteres que requieren una divisoria quedan fuera del modo manual.
- Se conserva el orden de los bloques alternos. En el ejemplo de seis intervalos, la lluvia en mm sigue la secuencia 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22.

## HidroCAUMAX 1.0.125 (12/12/2026)

- «Modo Manual» vuelve a estar bajo el logotipo GEA. El diálogo normal conserva sus 19 casillas editables. «Modo normal» recupera el cálculo anterior al salir del formulario manual.
- Selecciona un punto libre sobre Google Relieve o el mapa actual. Cuando Google Relieve está cargado y el lienzo no tiene un tema fijo, se muestra temporalmente para el clic. Al terminar se recuperan las capas anteriores. No se busca la red de drenaje ni se utiliza un MDT para delimitar la cuenca.
- Un polígono SHP temporal de 500 m de radio permite promediar Pd e I1/Id y, si se activa, Ccc. La media pondera la superficie de cada celda dentro del círculo. El círculo se retira al seleccionar otro punto o salir del modo manual. βm y FT proceden de la región de CAUMAX que contiene el centro.
- Elige un periodo de la lista o escribe uno de 2 a 500 años. Los periodos intermedios se interpolan en ln(T) dentro de la cobertura disponible. La opción inicial «Sin cambio climático» aplica Ccc = 0 %. Para escenarios CEDEX sin cobertura se puede introducir Ccc a mano.
- Introduce el área de la cuenca en km², Po en mm y Tc en horas. También puedes calcular Tc con la longitud y las cotas máxima y mínima. El círculo nunca aporta el área de la cuenca. El límite de 50 km² del cálculo racional se aplica al área introducida, sin condicionar el clic. Las casillas con marca verde conservan el valor manual hasta que se borra. Un cambio de punto vuelve a consultar los datos espaciales.
- «IC-5.2 Análisis Cuenca» abre directamente «Aguacero Bloques» sin divisoria. La IDF genérica utiliza la intensidad diaria efectiva, con las correcciones aplicadas una sola vez. El cálculo SCS-MOPU utiliza el Po básico. La comparación racional utiliza C por la precipitación total del aguacero seleccionado. El análisis conserva la duración, el número de bloques y el patrón al volver a abrirlo durante el mismo cálculo.

## HidroCAUMAX 1.0.124 (12/12/2026)

- El Método racional vuelve a tener un solo diálogo. Conserva la búsqueda de ríos, el punto de cálculo, «Calcular variables intermedias» y el logotipo GEA en las dos filas del pie.
- Puedes escribir en cualquiera de las 19 casillas de «Variables intermedias». Una marca verde indica que el valor se ha fijado a mano. Al borrar la casilla se recupera el cálculo automático. Al elegir otro punto se eliminan las correcciones del anterior.
- Cada edición actualiza las variables dependientes y el caudal en cuanto se dispone de los datos necesarios. Por ejemplo, la distancia y las dos cotas determinan Tc, salvo que introduzcas Tc directamente. La precipitación de cálculo P(Tc) es informativa. Para calcular Q se usan C, I, A y Kt con dos decimales.
- Mientras haya correcciones manuales, el informe PDF y el ajuste de frecuencia originales de CAUMAX quedan desactivados porque utilizan los datos originales de la cuenca.

## HidroCAUMAX 1.0.123 (12/12/2026)

- En «Aguacero Bloques» de IC-5.2 y SNCZI, el máximo central ocupa el segundo intervalo central cuando el número de bloques es par. A igual distancia del máximo, el incremento mayor va antes. Se conservan la precipitación total y los demás patrones.
- En «Modo Manual», un clic crea una capa temporal de punto con un círculo transparente de 500 m de radio y consulta Pd, Ccc e I1/Id en la celda seleccionada. Puedes sustituir los valores automáticos. Si escribes mientras se actualiza un ráster, se respeta tu edición. Al borrar la sustitución se recupera el valor automático.

## HidroCAUMAX 1.0.122 (12/12/2026)

- Método racional: nuevo botón verde «Modo Manual» bajo el logotipo GEA. El diálogo sustituye temporalmente la página georreferenciada por un cálculo independiente, sin búsqueda de ríos ni cálculo previo de cuenca. El modo automático conserva sus datos.
- Se mantiene el punto de cálculo opcional. Al pulsar una vez en el mapa se crea una referencia circular de radio 500 m y fondo transparente y se consultan automáticamente las celdas ráster de Pd(T), Ccc e I1/Id; el círculo no es un área de promedio. Las demás entradas comienzan vacías.
- Pd se interpola linealmente en ln(T) entre las capas disponibles. Ccc usa el escenario/horizonte seleccionable CEDEX (inicialmente RCP4.5, 2041–2070); se identifica una eventual extensión espacial estimada. No se inventan valores sin cobertura ni se extrapola Ccc por debajo de T=10.
- Los datos de entrada y los resultados intermedios son editables. Se calcula Tc con distancia y cotas, FRA, Pd corregida, Id, intensidad, P(Tc), Po corregido, C, Kt y Q según las dependencias disponibles. Las entradas manuales prevalecen hasta borrarlas; un nuevo punto actualiza Pd, Ccc e I1/Id. El caudal se calcula automáticamente, con precisión interna y sin usar la delimitación ni el ajuste de frecuencia nativos.

## HidroCAUMAX 1.0.121 (12/12/2026)

- Método racional: rótulo de la precipitación corregida con [1+(Ccc/100)]; nueva imagen HidroMET al 90 % de altura.
- Umbral Po: encabezado «Seleccione el ráster Po a utilizar». Morfometría conserva los resultados guardados cuando el MDT no está disponible, sin iniciar tareas de lectura imposibles.
- Aguacero Bloques: cuatro controles contiguos y alineados a la izquierda; la casilla de duración adicional aparece solo en «Otra (h)».
- Pluviograma: curvas acumuladas discontinuas, etiquetas de Ei independientes, marcador amarillo del comienzo de la escorrentía, puntos de Ci, resumen de dos líneas y leyenda interactiva. La tabla incluye ∑Ei, Ei y Ci, con selección cruzada por intervalo y separadores azules.
- Exportar XLS: ambos gráficos editables y las tablas con fórmulas en una sola hoja. B6 selecciona el punto IDF y O6 el intervalo; 0 elimina el resaltado. En Windows con Excel de escritorio se ofrece XLSM (recomendado) o XLS interactivo con eventos VBA para selección por clic en ambos sentidos. Esta opción requiere los permisos de automatización y ejecución de macros ya establecidos en Excel; HidroCAUMAX no modifica la seguridad de Office. Si no están disponibles, se puede exportar XLSX sin macros con los selectores. El modo interactivo debe verificarse en Excel de escritorio.

## HidroCAUMAX 1.0.120 (12/12/2026)

- En IC-5.2 y SNZI, Morfometría abre por defecto como primera pestaña; Agroclimático queda al final.
- Umbral Po: las dos fuentes se comparan en columnas cuando hay anchura suficiente, con una única botonera visible para la fuente elegida. Se elimina «β no aplicado» del rótulo de la media, sin aplicar ninguna corrección al dato original.
- CLC2000: «Abrir WMS» encabeza la columna de acciones, con fondo verde oscuro, un icono de globo y mayor anchura. Buffer se sitúa debajo de Recorte; los botones se alinean a la izquierda y la tabla dispone de más anchura y filas compactas.
- Para un T intermedio, se muestran Pd corregida, Id-T, I_Tc-T, P_Tc-T, FT, Po corregido y C como estimaciones informativas. FT se interpola linealmente en ln(T) entre las correcciones regionales CAUMAX. El caudal conserva su ajuste nativo; un aviso verde identifica el resultado interpolado.

## HidroCAUMAX 1.0.119 (11/12/2026)

- El diálogo Método racional muestra las etiquetas y valores en negro. La etiqueta y el valor de Ccc van en rojo, con fondo rojo muy claro en la celda.
- El botón verde «Calcular» tiene un 10 % más de anchura.

## HidroCAUMAX 1.0.118 (11/12/2026)

- La tabla de CORINE 2000 se calcula automáticamente dentro de la divisoria activa. Si fallan las consultas vectoriales, se usa la salida vectorial KML del WMS histórico del IGN. También se reconoce el ZIP oficial guardado en Descargas o en la carpeta CLC2000 de resultados.
- «Recorte capa CLC» añade el vector al mapa con la opción de búfer elegida. Cambiar de cuenca vuelve a calcular solo la tabla.

## HidroCAUMAX 1.0.117 (11/12/2026)

- Aguacero Bloques: el resumen muestra Id-T en mm/h a partir de la precipitación diaria corregida dividida entre 24. El mismo valor se usa al abrir un cálculo guardado.

- Caudal punta: Qp = C × I × A × Kt / 3,6 utiliza los cuatro factores visibles redondeados a dos decimales antes de la multiplicación. El mismo criterio calcula los caudales de apoyo del ajuste nativo GEV para periodos intermedios y MCO.
- Pd-T con periodo manual: la celda azul muestra la precipitación media espacial interpolada para el T solicitado. Usa los datos de Análisis de cuenca cuando está vinculado; si no está abierto, utiliza la última serie válida conservada para esa cuenca o los seis cuantiles CEDEX de la cuenca nativa. Se mantiene el ajuste nativo de caudales.
- Umbral Po: calcula y compara las capas incluidas de AdrLBallesteros (100 m) y MITECO/CAUMAX (500 m), con recortes independientes. La fuente MITECO se marca por defecto. El Método racional actualiza Po y recalcula el caudal con la media seleccionada.
- Método racional: muestra en negro los rótulos de las variables intermedias y en negrita los valores de Área, Intensidad de cálculo, Coeficiente de escorrentía y Coeficiente de uniformidad.

- Lluvias Máximas: las consultas se llaman «Consultar T -> Pd-T» y «Consultar Pd-T -> T». En IC-5.2 se precargan con T y P_Tc-T del Método racional y admiten editar los dos valores.
- Cambio climático CEDEX: se acorta la indicación para aplicar Ccc y se retira el texto del Ccc aplicado. Recortar, Exportar y Editar ráster quedan justo debajo de la tabla.
- Torrencialidad: el factor K (I1/Id) y su valor aparecen juntos en una sola línea.
- Usos del suelo CLC2000: se intenta el IGN y, si falla, dos servicios de la EEA. Un archivo vectorial local válido para la cuenca se puede reutilizar. «Abrir WMS» ofrece «Superficies de cubierta terrestre» y «CORINE 2000» para el mapa.
- El Tc(L) mostrado en Morfometría se traslada al Método racional después de cambiar de MDT. Si el recorrido no proporciona un Tc válido, el caudal queda pendiente.

## HidroCAUMAX 1.0.111 (11/12/2026)

- Método racional: actualiza los rótulos de las variables y muestra en una línea el coeficiente regional βm junto a «Valores recomendados».
- Resultado: resalta «Calcular» en verde y la casilla de caudal con un fondo verde claro.

## HidroCAUMAX 1.0.110 (11/12/2026)

En **Aguacero Bloques** del Método Racional, se presenta una comparación de lámina de escorrentía de evento. La lluvia \(P\) es la que produce la IDF genérica en la duración Tc, \(P=I(Tc)\cdot Tc\). Se reutilizan el coeficiente C y el umbral básico Po (sin corregir) del último cálculo racional CAUMAX aceptado que coincida con las entradas actuales:

- Método Racional: \(E_R=C\cdot P\).
- SCS-MOPU: \(E_{SCS}=0\) para \(P\le Po\); en otro caso \(E_{SCS}=(P-Po)^2/(P+4Po)\).

La vista también informa \(C_{SCS}=E_{SCS}/P\) y la diferencia entre ambas láminas. Son profundidades de escorrentía (mm) para comparar el mismo evento. No son dos estimaciones de Qp: el Método Racional y los resultados nativos de CAUMAX no se modifican. Si no hay un resultado aceptado vigente o faltan C/Po, la comparación permanece oculta.

El gráfico del pluviograma sintético incorpora la casilla **Escorrentía SCS**. En el Método Racional, una barra roja clara superpuesta a la azul muestra el incremento (E(P_i)-E(P_{i-1})) de cada intervalo, a partir de la precipitación acumulada y el umbral básico Po. La línea roja oscura muestra la escorrentía acumulada; su suma final coincide con la escorrentía SCS-MOPU del aguacero completo. Al activar la casilla, **Detalles del cálculo** añade la columna **Escorrentía SCS (mm)**. Las casillas Etiquetas, Acumulada y Escorrentía SCS quedan en una fila a la derecha del selector de gráfico. El valor de cada intervalo permanece visible y la tabla se abre por defecto con filas y columnas compactas.

El resumen del Método Racional muestra Tc en horas y minutos con dos decimales (por ejemplo, «Tc = 6,35 h (380,76 min)»). La fila superior sigue el formato «Método racional: T=… -- Pd-T= … mm -- Id-T = … mm/h -- Tc = … h (… min)». Debajo aparece «Aguacero de cálculo: Intensidad = … mm/h -- Duración = … h = … min -- Precipitación = … mm.», con valores del aguacero recalculados a partir de las entradas vigentes.

La fila de controles usa **Duración: D (h)** y **Patrón temporal**; el selector de duración es compacto y Δt gana un 10 % de anchura.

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
- Se mantienen los ajustes de interfaz de 1.0.104, la aplicación explícita de una alternativa, las fórmulas, el restablecimiento Ccc=1 y los límites existentes de T (CEDEX 10–1000; aplicación racional hasta 500 años). La cobertura climática no amplía por sí sola el terreno/drenaje de CAUMAX ni su validez hidrológica.

## HidroCAUMAX 1.0.104 (10/12/2026)

- Ccc sin huecos interiores en la cobertura oficial: se añaden las 24 capas CEDEX SQRT-R de tasas medias completas (meanrelc), además de las 24 significativas. Todos los valores significativos coinciden exactamente. No se realiza kriging ni interpolación espacial ni se inventan valores fuera del ámbito CEDEX. Cálculo sin conexión, con verificación de fuentes y SHA-256.
- Cada alternativa informa de la superficie de cuenca con tasas no significativas (α=0,10). La procedencia se conserva en la selección, proyecto guardado, informe, ráster y recorte; Ccc y la interpolación existente en ln(T) mantienen sus fórmulas.
- Panel climático: separadores azul oscuro entre escenarios y después de Horizonte; columnas ampliadas un 10 % y un 5 % adicional; aviso azul abreviado y Aplicar/Restaurar apilados a la derecha. Se oculta la línea de contexto válida. Se reduce otro 10 % la altura de los seis botones y se usan «Recorte capa» y «Exportar capa».
- Una consulta recuperada distingue el Ccc histórico de una corrección activa. Aplicar/Restaurar requieren el cálculo nativo preparado; las ayudas explican el orden Aplicar → Recorte → Exportar/Editar. El cálculo de alternativas sigue siendo automático.
- Método racional: resultados numéricos más estrechos, formato coherente de Ccc, texto Pd-T centrado verticalmente y fondo rojo muy claro en su celda; precisión y valores conservados.
- IC-5.2 y SNCZI: unidades a la derecha del Factor R medio; título «Erosividad de la lluvia: Factor R - USLE (MITECO · INES, 25x25m)»; se elimina la línea visible de fuente. «Manejo Proyecto» pasa a la izquierda del botón de guardado, con «Guardar APLICACIÓN» en el Método racional.

## HidroCAUMAX 1.0.101 (10/12/2026)

- Cambio climático Ccc sin Internet: las 24 capas CEDEX SQRT-R de tasas medias significativas se incluyen en el complemento, con su procedencia y verificación de integridad. Cubren RCP4.5/RCP8.5, tres horizontes y T=10/100/500/1000. No hay descarga al calcular ni se reemplazan errores por Ccc=1.
- Análisis Cuenca destaca con texto y borde cian en los dos accesos. Generar capas D8 conserva su aspecto.
- La tabla Qp-T de IC-5.2 muestra completas todas las filas, incluida MCO y periodos añadidos; Etiqueta queda debajo y el gráfico conserva su altura.
- Se mantienen fórmulas, datos numéricos y conexiones originales.

## HidroCAUMAX 1.0.100 (10/12/2026)

- Método racional: los elementos de Periodo de retorno y las dos líneas de Resultado quedan alineados a la izquierda de sus recuadros.
- Valores recomendados reduce su anchura y altura un 5 %, redondeado al píxel más próximo, conservando el texto y su función.
- Resultado: Gráfico ley de frecuencia, Información del ajuste, Informe (PDF) y Cerrar comparten la fila inferior. Los cinco botones de Resultado tienen la misma altura que los de GEA.
- Búsqueda de ríos alinea su texto con el título de Periodo de retorno y conserva la flecha de despliegue, ahora a la derecha.
- Análisis de cuenca IC-5.2 y SNCZI: se ocultan el aviso de recálculo MDT completado y el recuadro de resolución/coordenadas, conservando el contexto y los mensajes de progreso o error.
- Caudales máximos IC-5.2: gráfico al 95 % de su altura anterior con elementos proporcionados; Etiqueta bajo la tabla, sin los controles visibles de Cuadrícula ni Escala logarítmica. Se mantiene la cuadrícula y la escala logarítmica inicial.
- Se mantienen los cálculos, la precisión, los controles y las conexiones originales.

## HidroCAUMAX 1.0.99 (10/12/2026)

- Método racional: periodo y MCO alineados a la derecha; coordenadas X/Y junto a sus casillas; Valores recomendados junto al coeficiente regional.
- Resultado: Calcular, Caudal, Periodo de retorno, Informe (PDF) y Cerrar en una línea compacta. Gráfico ley de frecuencia e Información del ajuste permanecen debajo. Casillas de resultados más estrechas.
- Seleccionar en mapa y los cuatro botones GEA aumentan su altura un 5 %, redondeado al píxel más próximo. Se conservan cálculos, precisión y conexiones originales.

## HidroCAUMAX 1.0.98 (10/12/2026)

- Resultado del Método racional: Calcular permanece junto a Caudal y Periodo de retorno; debajo, Gráfico ley de frecuencia e Información del ajuste forman la primera pareja, Informe (PDF) y Cerrar la segunda. Los cinco botones son iguales. Sin cambios en los cálculos ni en otros diálogos.

## HidroCAUMAX 1.0.97 (10/12/2026)

- Publicación conjunta del diálogo racional compacto, FRA, Ccc y la integración climática CEDEX que seguía pendiente de distribución en 1.0.96.
- Variables completas en una línea; periodo/MCO y coordenadas compactos; selección en mapa verde con mira blanca; Calcular junto a los resultados y cuatro acciones en una sola fila inferior.
- Banda GEA con dos filas y logo lateral; ajuste de altura al contenido y redimensionamiento desde ocho zonas. Se conservan los cálculos, la precisión interna y las operaciones originales.

## HidroCAUMAX 1.0.96 (09/12/2026)

- **IC-5.2 y SNCZI:** los diálogos «Análisis Cuenca» permanecen visibles sobre las demás ventanas de CAUMAX y QGIS, conservan la posición y el tamaño elegidos y no se cierran cuando se cierra el diálogo nativo de Método racional o de Consulta de caudales máximos. Se conserva el resto del comportamiento y de los cálculos.

## HidroCAUMAX 1.0.94 (09/12/2026)

- El asistente de instalación de Windows muestra el nombre público exacto **HidroCAUMAX 1.0**. La revisión técnica **1.0.94** se conserva para las actualizaciones y la verificación del paquete.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.94**, con la nueva identificación del instalador.

## HidroCAUMAX 1.0.93 (09/12/2026)

- En **Lluvias Máximas (Pd-T)** de los dos análisis, **IC-5.2 y SNCZI**, los títulos pasan a ser exactamente **Precipitaciones máximas anuales en la cuenca (CEDEX, 500x500m)** y **Torrencialidad de la lluvia (CEDEX, 500x500m)**.
- La sección de Factor R utiliza el título exacto **Erosividad de la lluvia: Factor R - USLE (INES, 25x25m)**, también en **IC-5.2 y SNCZI**.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.93** con los tres encabezados. Se conservan las mejoras de la revisión 1.0.92.

## HidroCAUMAX 1.0.92 (09/12/2026)

- En **Método Racional**, la fila **Factor de Intensidad (mm/h)** muestra automáticamente la intensidad media diaria corregida: **Id = precipitación corregida / 24**, con dos decimales y coma decimal. Por ejemplo, **63,91 / 24 = 2,66 mm/h**. La celda es de solo lectura y se actualiza al cambiar la precipitación corregida.
- CAUMAX conserva por separado el multiplicador adimensional **Fa**, necesario para obtener **I = Id × Fa** y el caudal. En el ejemplo, **Fa = 3,00** e **I = 7,99 mm/h**; los dos decimales de Id son de presentación.
- La barra **GEA** usa siempre dos filas: arriba **Guardar Cierre → Guardar Divisoria → Generar capas D8**, con **D8 en azul oscuro**; debajo, **IC-5.2 Análisis Cuenca**. El logo queda a la izquierda de ambas filas.
- **Búsqueda de ríos** aparece plegada y su botón de flecha despliega los controles originales **Nombre** y **Zoom**. Se elimina el espacio vacío de 40 px bajo **P0 corregido** y las cifras reciben margen interior izquierdo para que se vea el primer dígito completo.
- **Método Racional** abre con el tamaño original, ajustado al área útil si la pantalla es más pequeña, y permite redimensionar desde sus **cuatro esquinas**. Conserva la cuadrícula original; solo **Variables intermedias** incorpora desplazamiento cuando falta espacio. **Resultado** y los botones permanecen accesibles y se respetan los ajustes manuales de tamaño.
- **Factor R**, en **IC-5.2 y SNCZI**, acepta las descargas WCS válidas con bloques TIFF de borde completos y utiliza compresión sin pérdida **DEFLATE**. Mantiene los valores y la malla oficial de **25 m**. La referencia, los recortes y sus estilos de exportación utilizan la rampa **cpt-city `ncl/precip2_17lev`**.
- Manual de usuario, índice interactivo y vistas de ayuda actualizados a **1.0.92**, con **38 páginas** y los cambios de variables, formulario y Factor R documentados.

## HidroCAUMAX 1.0.91 (09/12/2026)

- **Método Racional** incluye **Generar capas D8** junto a **IC-5.2 Análisis Cuenca** en la zona GEA. Conserva el estilo, el icono y la función del botón original del análisis, que permanece disponible.
- Si caben, los cuatro botones comparten una fila: **IC-5.2 Análisis Cuenca | Generar capas D8 | Guardar Cierre | Guardar Divisoria**. Si no caben al ancho original, se distribuyen en dos: **IC-5.2 Análisis Cuenca | Generar capas D8** arriba y **Guardar Cierre | Guardar Divisoria** debajo. El logo queda a la izquierda, abarcando ambas filas, y el formulario mantiene su **ancho y alto originales**.
- Manual, índice interactivo y vistas de ayuda actualizados a **1.0.91**, con **38 páginas** y las dos vías de acceso a la generación D8 en IC-5.2.

## HidroCAUMAX 1.0.89

- El manual de usuario se actualiza a **1.0.89**, con **36 páginas**, una nueva referencia de variables y colores del Método Racional y los recorridos completos de lluvia, torrencialidad K y Aguacero Bloques. El PDF, el índice interactivo y las vistas de ayuda se incluyen en el instalable.
- **Método Racional** recupera el tamaño y la distribución original de CAUMAX. Se retiran de este formulario las asas añadidas para redimensionar y la redistribución automática de filas y columnas. Los análisis **IC-5.2** y **SNCZI** mantienen sus controles de tamaño y distribución.
- En **IC-5.2**, aplicar un MDT más fino que 500 m traslada automáticamente el área y **Tc(L)** de la cuenca activa al cálculo racional. Sus etiquetas y valores se muestran en rojo y se actualiza el caudal.
- Las dos primeras filas de Morfometría tienen un azul aclarado un **50 %** y ya no ofrecen confirmación manual. **Tc(L10-85)** tiene un azul aclarado un **75 %** y conserva la consulta antes de aplicarlo. Estos cambios se limitan a Método Racional e IC-5.2.
- En **Lluvias Máximas (Pd-T)** de **IC-5.2 y SNCZI**, la sección **Torrencialidad de la lluvia** muestra en rojo y negrita la media de **I1/Id** sobre la divisoria activa. Se actualiza al cambiar el MDT e incluye **Recortar capa K**, **Exportar capa K**, **Buffer** y **Editar ráster**.
- El valor de **Factor de Torrencialidad (K) [I1/Id]** aparece inmediatamente después de su etiqueta. El recorte K hereda los colores, las clases y las transparencias del ráster original de CAUMAX; conserva la máscara de cuenca y su simbología al editar, exportar y volver a abrir la aplicación.
- El **Método Racional** recibe automáticamente ese I1/Id y recalcula el caudal. Las etiquetas de A, Tc, I1/Id, P0 y P0 corregido se muestran rojas cuando cambia su valor, con texto de peso normal. Los valores modificados también son rojos; **A, I, C y Kt** son las cuatro celdas finales resaltadas en negrita.
- El **Coeficiente corrector de P0 (-valor medio-)** muestra su valor en azul oscuro. La etiqueta de uniformidad pasa a **Coeficiente de uniformidad (Kt)**.
- En **IC-5.2**, la consulta de lluvia presenta **Pd(T100) media = 80,76 mm**, con el período y el resultado efectivos y el fragmento `= 80,76 mm` en rojo y negrita. La media del período utilizado en el Método Racional se aplica automáticamente a **Precipitación (mm)** y actualiza Q al cambiar el MDT o editar el ráster.
- La celda de precipitación tiene fondo azul muy claro: su valor aparece azul oscuro en el estado original y rojo cuando cambia. La etiqueta añade `[rásteres CEDEX]` en negro, sin cursiva ni negrita, seguido del texto «Estimación Serie Histórica [HidroMet ESP](https://hidromet-esp.streamlit.app)». El enlace se limita a «HidroMet ESP» y a su icono, cuya altura coincide con la celda de precipitación.
- **IC-5.2** abre en **Caudales Máximos (Qp-T)**. El período calculado en CAUMAX selecciona su fila en azul oscuro y su punto con un círculo amarillo. La MCO permanece como un resultado más y se selecciona automáticamente solo al calcularla. El resumen **Para T=… → Qp=… m³/s** aparece en negrita con fondo cian claro.
- Guardar y abrir una aplicación conserva los valores efectivos utilizados en el cálculo, su precisión y las marcas de edición, junto con el caudal guardado.

Complemento auxiliar para **CAUMAX 3.0 y QGIS 3 con Qt 5**. La versión técnica del paquete es **1.0.281** y la identificación visible es **HidroCAUMAX v.1.0**. Incluye procesamiento con TauDEM, exportación de MDT, direcciones y red, curva hipsométrica, los seis cuantiles originales, **P₀ y precipitación máxima diaria de la cuenca**, e interpretación automática local. Las pruebas reproducibles se encuentran en la carpeta `tests` del repositorio.

En IC-5.2 y SNZI, el recuadro de Po incluye las superficies y porcentajes por grupo hidrológico HYSOGs, con recorte y exportación. Seleccionar una fila resalta ese grupo en la cuenca. Con la mano de QGIS, un clic dentro de la cuenca selecciona la fila correspondiente. **Flujo D8** abre en el primer fotograma y espera a que pulses **Reproducir**.

## Novedades v1.0.60

En IC-5.2 y SNZI, **Aplicar** en la edición de P₀ o Pd-T guarda un GeoTIFF independiente, actualiza el mapa con la rampa activa y recalcula los estadísticos. **Deshacer edición** vuelve a los valores del recorte con el que abriste el editor.

Las rampas iniciales son **arena–olivar** para P₀ y **hielo–añil** para Pd-T. **Ayuda → Manual de Usuario** abre la edición actualizada del [manual integral](docs/manual/Manual_HidroCAUMAX_v1.0.pdf).

En la **Curva Hipsométrica**, marca **Curvas de Nivel** y ajusta **Intervalo** en metros. Al seleccionar un punto del curso principal, el mapa y el perfil resaltan en violeta el tramo desde el cierre. Haz doble clic en cualquiera de las dos gráficas para quitar el resaltado de cota y el tramo violeta.

## Novedades v1.0.59

En **Resolución MDT**, la casilla **2mx2m** se coloca tras **5mx5m** en IC-5.2 y SNZI. El complemento puede buscar el MDT02 de Castilla y León en los datos públicos de ITACyL. También puedes aportar una o varias hojas GeoTIFF del CNIG en proyección UTM y con píxeles nativos de 2 × 2 m. [MDT02 del CNIG](https://centrodedescargas.cnig.es/CentroDescargas/modelo-digital-terreno-mdt02-segunda-cobertura) · [Inventario de Castilla y León](https://open.scayle.es/dataset/modelo-digital-del-terreno-mdt02)

La resolución se aplica después de verificar las cotas del área de cálculo y generar el drenaje D8. Si faltan hojas, hay celdas NoData o la cuenca alcanza el límite de la cobertura, se conserva la cuenca activa y aparece un aviso.

## Novedades v1.0.58

**Flujo D8** abre con los ajustes desplegados, la vista 2D y la rampa azul. Aplica el formato **Flechas**, longitud del **130 %**, densidad, grosor y opacidad del **100 %**, ralentización inicial de **1,8×**, contorno de contraste y velocidad de **0,13×**. **Pausar** se muestra en rojo durante la reproducción y queda a la altura de los botones de fotograma.

## Novedades v1.0.57

**Flujo D8** abre en vista 2D con formato **Flechas**, densidad del **100 %**, longitud del **130 %**, grosor y opacidad del **100 %**, ralentización inicial de **1,8×** y velocidad de **0,023×**. **Contorno de contraste** está marcado. Los ajustes automáticos, la intensificación por concentración y el relieve 3D se pueden activar en cualquier momento.

La flecha amarilla, de tamaño doble, parte de la celda con el mayor recorrido D8 hasta el cierre. Es una referencia visual del recorrido asociado al tiempo de concentración y aparece también en la vista 3D y en el vídeo exportado. Si seleccionas una cota hipsométrica, se toma el recorrido más largo entre las celdas que aportan bajo esa cota.

## Novedades v1.0.56

Abre el menú **Ayuda** de la barra de HidroCAUMAX para ver el **Manual de Usuario** en el visor PDF o consultar **Acerca de HidroCAUMAX**. La ficha incluye el autor, la descripción del complemento, la versión instalada y la versión estable publicada en el repositorio de QGIS de GitHub.

Al abrir **Editar ráster** en IC-5.2 o SNZI, la cruz está activa en el mapa y puedes editar también en la tabla. **Deshacer edición** recupera los valores de la capa con los que abriste la sesión. Puedes seguir editando o salir tras deshacer.

## Novedades v1.0.55

En **Flujo D8**, la barra de **Velocidad** va de **0,01× a 4×**. Los botones a los lados de **Pausar/Reproducir** permiten ir al inicio o al final y retroceder o avanzar un fotograma. Mantén pulsado uno de los botones de fotograma para recorrer varios seguidos. **−**, **+** y **Encuadrar** controlan el mapa 2D o la vista en relieve. En **Ajustes de animación** puedes alternar el color según la concentración del aporte recibido y regular la densidad, el tamaño y el estilo. **Descargar vídeo** guarda el resultado como AVI.

## Novedades v1.0.54

**Flujo D8** comienza con aportes simultáneos y rastros en el mapa 2D. La reproducción da más tiempo a las vertientes y acelera visualmente al llegar a los tramos de cauce. En **Ajustes de animación**, desmarca **Ajustes automáticos** para regular la densidad, la longitud, el grosor, la opacidad, el contorno y la ralentización inicial, o para cambiar entre rastros, flechas y puntos. El selector de reproducción va de **0,05× a 4×**. Los ajustes se aplican también al relieve y al vídeo AVI. La velocidad es un ajuste visual y la rampa representa aportes relativos.

## Novedades v1.0.53

Con HidroCAUMAX activo, los formularios originales de **Consulta de caudales máximos**, **Interpolación de cuantiles**, **Método Racional** y **Selección de capas de cálculo** se pueden ampliar o reducir desde cualquier lado o esquina. Los cuadros respetan el espacio mínimo de sus campos y los botones se ajustan a la altura de su texto e icono.

## Novedades v1.0.52

Pulsa **Flujo D8**, en el extremo derecho de la fila de **Borrar Delineado**, para animar el drenaje del MDT activo en IC-5.2 o SNZI. Si seleccionas una cota en la curva hipsométrica, aportan las celdas situadas a esa altitud o por debajo. Puedes pausar o recorrer la animación, cambiar su velocidad, elegir la rampa y alternar entre el mapa y el relieve del terreno. **Guardar vídeo** exporta la vista activa en formato AVI. En el mapa, la capa **Curso principal total (L)** se dibuja con el 10 % de su grosor anterior.

## Novedades v1.0.51

En IC-5.2 y SNZI, los nuevos recortes P₀ y Pd-T del MDT de **500 × 500 m** incluyen una franja de **1.000 m**, con la casilla **Buffer** desmarcada por defecto. Los recortes de los MDT de **25 × 25 m** y **5 × 5 m** incluyen una franja de **500 m**, con la casilla marcada por defecto. La casilla, junto al botón de exportación, solo controla la visibilidad en QGIS. El GeoTIFF exportado conserva la franja completa y los estadísticos ponderan solo la superficie dentro de la divisoria.

## Novedades v1.0.47

El perfil longitudinal conserva la longitud total en el eje horizontal. **L10-85** superpone el tramo verde con extremos amarillos en altitud o pendiente. Sobre el gráfico se indican las longitudes o pendientes medias correspondientes.

En la esquina superior derecha de la curva hipsométrica, el perfil y las gráficas Pd–T se puede pulsar **Exportar XLS** para guardar un libro con la tabla y los gráficos vinculados. El formato predeterminado es **.xlsx**. Para guardar en **.xls** clásico se requiere una instalación de Excel o LibreOffice que permita esa conversión.

## Novedades v1.0.46

En IC-5.2 y SNCZI, el editor de recortes de **P₀** y **Pd-T** permanece abierto mientras interactúas con el mapa. La selección se refleja en ambos sentidos entre el mapa y la tabla. Pulsa **Seleccionar en mapa** y haz clic en una celda, usa **Ctrl+clic** para añadirla o quitarla, o arrastra para seleccionar un rectángulo.

Haz clic derecho sobre una celda válida seleccionada para editar la selección o doble clic para editar una celda. Las celdas NoData quedan excluidas. **Guardar copia y recalcular** genera un GeoTIFF independiente y actualiza las estadísticas. **Cancelar** conserva el último estado guardado.

## Novedades v1.0.45

**SNCZI - Análisis Cuenca** muestra la misma tabla de morfología, con las pendientes medias **J** y **J10-85**, y el perfil longitudinal interactivo de altitud y pendiente que **IC-5.2 Análisis Cuenca**.

Desde SNCZI también puedes generar recortes de **P₀** y **Pd-T**, cambiar su rampa de color, exportarlos y editar sus valores en una copia. Las copias editadas guardadas se recuperan al abrir de nuevo la consulta. Se conservan los resultados Qci y los rásteres oficiales.

## Novedades v1.0.44

Al estrechar **IC-5.2 Análisis Cuenca**, el diálogo redistribuye los controles y reduce los espacios. La tabla y las gráficas se ajustan al ancho disponible.

Las casillas del perfil longitudinal se muestran sobre el gráfico, dentro de la zona blanca. El abscisado tiene más divisiones y tanto el abscisado como la altitud muestran valores enteros. Los títulos quedan más cerca de los ejes. **L10-85** usa la misma escala vertical que **L**. Al activar **Pendiente** se selecciona **L**.

Las gráficas **Pd vs. T** y **T vs. Pd** permanecen en una fila. Ambas ajustan sus dimensiones y el tamaño del texto al ancho del diálogo.

## Novedades v1.0.43

En **IC-5.2 Análisis Cuenca**, el **Perfil Longitudinal Curso Principal** aparece inmediatamente debajo de la curva hipsométrica. Muestra altitud o pendiente por celda para L y L10–85 y enlaza la selección entre el gráfico y el mapa. Las pendientes medias J y J10–85 figuran en la tabla de morfología.

La pestaña **Caudales Máximos (Qp-T)** presenta la serie de caudales en el cierre tras ejecutar **Calcular** en el Método Racional. QGIS muestra el último recorte P₀ y el último Pd-T en la raíz del árbol de capas.

## Novedades v1.0.42

En el Método Racional automático, la barra GEA ofrece **IC-5.2 Análisis Cuenca** y **Guardar APLICACIÓN** arriba, con **Generar capas D8** y **Guardar Divisoria** debajo. El diálogo de cuenca se puede redimensionar desde sus lados y esquinas. **Ver Malla** activa la trama. El pie **Informe** permanece visible debajo de las cinco pestañas de ambos análisis de cuenca.

**Editar ráster** modifica celdas válidas de una copia de P₀ o Pd-T. Los recortes se añaden fuera de **CAUMAX_CAPAS** y se conservan las fuentes oficiales. El botón **Rampa** de cada recorte permite guardar un intervalo fijo en milímetros con la consulta. La escala coincide en QGIS y en el PDF, donde las celdas NoData aparecen tramadas.

## Novedades v1.0.38

El almacenamiento de aplicaciones IC-5.2 tiene ahora una ubicación propia,
`C:\HidroCAUMAX\IC-5.2 Aplicaciones`. El instalador renombra la antigua
carpeta `Proyectos` cuando es posible. El complemento efectúa una conciliación
verificada cuando ambos directorios existen y bloquea los conflictos sin
sobrescribir archivos. «Guardar Aplicación» en Método Racional propone
`IC-5.2 Método Racional_X347325_Y4682200.json` para este cierre, ajustando
las coordenadas dinámicamente en cada consulta. «Abrir Consulta» parte del
nuevo directorio. La consulta de caudales SNZI conserva su propia carpeta.

## Novedades v1.0.37

Las aplicaciones del Método Racional se guardan desde **«Guardar Aplicación»** en
`C:\HidroCAUMAX\IC-5.2 Aplicaciones` con el nombre sugerido
`IC-5.2 Método Racional_X347325_Y4682200.json` para ese punto de cierre;
se calculan las coordenadas del punto activo, no se usan valores fijos.
«Abrir Consulta» en el Método Racional parte de la nueva carpeta y SNZI
conserva `ConsultaMapasMaximos`. El instalador renombra `Proyectos` si
el destino está libre. Si ambas carpetas contienen resultados, la migración
verifica los datos sin sobrescribirlos y se detiene ante conflictos.


Se reducen las alturas de los seis botones del Método Racional y del botón «Limpiar capas» en el grupo GEA, conservando sus textos completos y la distribución original. Los iconos pasan a 18 píxeles y el relleno, los márgenes y el espacio entre las dos filas se reducen. Se conserva el comportamiento de las acciones y el complemento CAUMAX original no se modifica.

**Guardar Cierre** propone `IC-5.2 Método Racional Punto de Cierre.shp` y **Guardar Divisoria** propone `IC-5.2 Método Racional Divisoria.shp` en todos los diálogos. La carpeta inicial sigue siendo la de cada acceso. Puedes editar el nombre antes de exportar.

**Exportación de ráster.** En ambos diálogos, **Exportar capa Po** propone `Umbral Escorrentia Po_100x100.tif` o `Umbral Escorrentia Po_500x500.tif` según la resolución de la fuente de P₀ y **Exportar capa Pd-T** usa el período de retorno, por ejemplo `Pd-T100.tif` para 100 años. En IC-5.2 se sugieren `C:\\HidroCAUMAX\\PoRecortes` y `C:\\HidroCAUMAX\\PdRecortes`, respectivamente. En SNZI ambos parten de `C:\\HidroCAUMAX\\Capas_Generadas`.

**Guardar Cierre** y **Guardar Divisoria**, tanto en Método Racional como en SNZI, escriben en disco sin incorporar las copias al proyecto QGIS. Los rásteres P₀/Pd recortados sí pueden seguir visibles durante el análisis. La capa de selección hipsométrica es amarilla y su deslizador aumenta la transparencia hacia la derecha, hasta el 100 %. El cambio de rampa tras exportar conserva el vínculo con la capa visible.

## Novedades v1.0.36

El instalador crea inmediatamente `C:\\HidroCAUMAX` con las cinco carpetas externas
`Capas_Generadas`, `Informes`, `PdRecortes`, `PoRecortes` y `ResolucionMejorada`.
Copia exactamente los dos recursos originales `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif`
y `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml` sin sobrescribir
archivos existentes. El perfil QGIS `default` se selecciona automáticamente.
La rampa visual P₀ ofrece 129 colores interpolados y autoajuste entre percentiles
2 y 98 de las celdas válidas del ráster, con leyenda continua en milímetros;
los datos y los valores extremos permanecen intactos. Se reduce también la
anchura de los cuatro botones del diálogo SNZI sin truncar sus textos.

## Almacenamiento y migración segura de resultados (1.0.34)

En **Windows**, las nuevas capas, divisorias, MDT mejorados, direcciones D8,
proyectos `.hidrocuenca`, recortes Po/Pd, consultas y PDF se escriben debajo
de **`C:\HidroCAUMAX`**, conservando los nombres de sus carpetas:
`ResolucionMejorada`, `Capas_Generadas`, `ConsultaMapasMaximos`, `Informes`,
`PoRecortes`, `PdRecortes`, `boundaries`, `courses`, `IC-5.2 Aplicaciones` (antes `Proyectos`) y
`reference_layers`. Las copias de seguridad quedan en
`C:\HidroCAUMAX\CopiasSeguridad\ResolucionMejorada`.
El **código del complemento** y sus recursos incluidos, incluido el
ráster P₀ de distribución, **permanecen en `python/plugins/caumax_consulta`**.
La copia operativa de P₀ y la variante `(1).tif` se instalan en
`C:\HidroCAUMAX\ResolucionMejorada`. Los archivos temporales de Windows
y las descargas pendientes de actualización conservan sus rutas técnicas.

IMPORTANTE: **antes de instalar 1.0.38 sobre una versión antigua**, ejecutar
`HidroCAUMAX_migracion_PREVIA_a_v1_0_34.py` en la consola Python de QGIS.
De otro modo, QGIS podría reemplazar la carpeta del plugin y sus antiguos
resultados antes de poder copiarlos. Tras instalar 1.0.38, también está
disponible **Complementos → HidroCAUMAX → Migrar resultados antiguos a
C:\HidroCAUMAX…** para repetir o completar la migración.
Tras confirmar, un trabajo cancelable de QGIS copia cada archivo, verifica
el contenido SHA-256, conserva la fecha original y emite el informe
`C:\HidroCAUMAX\migracion_resultados_informe.json`. No sobrescribe
archivos distintos con el mismo nombre: registra esos conflictos para una
resolución manual. La migración se puede reanudar sin duplicados. **Nunca
borra los originales**, porque los proyectos QGIS antiguos pueden seguir
referenciándolos; no los elimine hasta haber revisado/revinculado y guardado
una copia de todos los proyectos que los usan.

En Linux y otros sistemas QGIS se conserva la carpeta de resultados bajo el
perfil activo de QGIS. La ruta de instalación del complemento no cambia.

## Vista previa de desarrollo 1.0.33

La consulta **Mapa de caudales máximos > Cuenca hidrográfica** incorpora el botón
**Mejorar resolución MDT** inmediatamente debajo de **Resolución MDT** y antes de
**Suavizado divisoria**. Abre una ventana D8 independiente, con resolución 500/25/5 m
sincronizada con la cuenca nativa elegida en la red violeta (>50 km²). La resolución
original de 500 m se emplea como referencia; la generación de capas D8 requiere
seleccionar y calcular una variante mejorada. El procedimiento sigue generando
MDT, direcciones y red de drenaje, sin reutilizar la cuenca del Método Racional.

En la barra de QGIS, **Abrir proyecto** sustituye el texto **Abrir cuenca**;
se preservan las funciones y formatos de recuperación de proyectos.
La curva hipsométrica mantiene la selección de todas las celdas por debajo de
la cota elegida y el control de opacidad de 0 a 100 %. El gráfico longitudinal
Qci-n versus abscisado conserva su código y fuente oficial. Ambos requieren
prueba interactiva en QGIS Windows antes de dar por validado el comportamiento.

## Vista previa de desarrollo 1.0.32

La versión estable publicada continúa siendo 1.0.30. Se han integrado los seis
iconos definitivos en Método Racional con el orden acordado: arriba Calcular Q
vs. T (modelo 2), IC-5.2 Análisis Cuenca (modelo 3), Mejorar resolución MDT
(modelo 1); abajo Guardar Cierre (modelo 3), Guardar Divisoria (modelo 2) y
Guardar IC-5.2 (modelo 2). «Limpiar capas» permanece separado a la derecha.
Los iconos correspondientes a Guardar Cierre y Divisoria también se usan en
los diálogos secundarios; los cálculos y exportaciones no se han modificado.

Al activar el complemento después de instalarlo, el TIFF
`Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif` y su auxiliar se copian a
`HidroCAUMAX/ResolucionMejorada` dentro del perfil activo de QGIS. La copia
idéntica solicitada, `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros(1).tif`,
se instala además bajo ese nombre en la misma carpeta del perfil. Los archivos
existentes se conservan y ambas referencias quedan protegidas al limpiar capas.

Se han comprobado la reapertura de P₀/Pd-T y la recuperación de áreas D8 de
consultas antiguas. Se corrigen el guardado con cierres manuales, la coherencia
de gráficos y perfiles entre resoluciones, y su incorporación al PDF.

## Ficha de identificación en QGIS (1.0.30)

**Ficha de QGIS (v1.0.30):** descripción «Herramienta complementaria del plugin oficial CAUMAX v3.0: Consulta de Mapas de Caudales Máximos en régimen Natural (Qci-n) del SNZI. Aplicación del Método Racional Modificado IC-5.2.»; categoría solicitada «Caudales máximos - CAUMAX» en el repositorio propio; autor «JM Diez-Hernández (jmdiez@uva.es)». QGIS solo documenta categorías predefinidas, por lo que la categoría personalizada puede no mostrarse en todas las instalaciones.


## Imagen del complemento en QGIS (1.0.30)

El icono de HidroCAUMAX en el catálogo de complementos es la imagen preexistente `assets/hidrocaumax.png`, idéntica a la del botón principal de la barra de herramientas. `metadata.txt` define la ruta local y `plugins.xml` anuncia la misma imagen mediante la URL de la versión etiquetada, para que ambos listados muestren el icono elegido.


## Selección nativa y gráficas recíprocas enlazadas (1.0.30)

La acción **Nueva selección** utiliza la herramienta propia `btnGetPoint` de CAUMAX y, tras confirmar un caudal válido, sustituye automáticamente la cuenca sin perder la anterior si la consulta falla. Junto a **Ajuste Punto de Cierre** y **Borrar Delineado** tiene fondo azul, iconos seleccionados y tamaño uniforme. Los paneles Qci y Pd reducen su altura un 10 % y permiten señalar una coordenada sobre la curva con la misma etiqueta en las dos gráficas inversas.

## Cuenca completa portable, nuevos botones y cierres con SHP (1.0.30)

En el diálogo principal del Método racional, los botones **Guardar Divisoria**, **Descripción cuenca** y **Mejorar resolución** identifican sus funciones sin ambigüedad. La fila GEA incorpora **Guardar Cierre**, que exporta el punto picado en SHP con un círculo amarillo, y **Guardar CUENCA**, que prepara un archivo portable `.hidrocuenca` con capas propias cargadas en QGIS, sus estilos y visibilidad, ficheros de `ResolucionMejorada`, los puntos de consulta de capas y Método racional, parámetros racionales y documentos de descripción disponibles. **Abrir cuenca** reconoce ese formato y conserva la compatibilidad con `.caumax.json`. El archivo completo se conserva cuando se ejecuta «Limpiar capas».

En **Descripción cuenca**, el antiguo botón «Exportar shape» se denomina **Exportar Cuenca** y conserva el contorno poligonal. A su izquierda aparece **Exportar Cierre**: utiliza las coordenadas exactas de la **cruz azul** (cierre calculado) y crea un SHP de punto que se incorpora a QGIS con un círculo **verde intenso de 5 mm** y contorno oscuro. Incluye un estilo `.qml` adjunto para conservar su aspecto al volver a abrirlo. Es distinto del **marcador amarillo** del punto seleccionado durante la generación D8. Al publicar la red D8 se crea automáticamente su propio SHP de cierre amarillo como primera capa del grupo y no se altera el MDT original.

## Simbología oficial de «Red > 50 km²» (1.0.25)

La categoría **sup=2 («Red > 50 km²»)** de la capa CAUMAX **«Red 10 km²»** utiliza violeta-rosa vivo `#E000D4` y un ancho de **0,75 mm**, el 150 % de los 0,50 mm originales en el archivo QML de CAUMAX. El estilo no altera la categoría **10–50 km²**, los atributos ni los datos fuente. Se aplica al cargar el proyecto y se restaura automáticamente cuando CAUMAX restablece el renderizador categorizado. Se conserva compatibilidad con capas independientes heredadas. La validación en PyQGIS cubre las categorías reales y la ausencia de incrementos acumulativos del grosor.

## Conservación de grupos Esri-D8 y limpieza completa (1.0.24)

Al generar correctamente las capas D8 de 25 o 5 m, el grupo «HidroCAUMAX · Drenaje Esri-D8» queda cargado y la red de drenaje cian puede utilizarse como referencia en una nueva ejecución del Método racional. El grupo, el MDT y el D8 permanecen en QGIS al cambiar de cierre, volver a calcular y cerrar o reabrir el panel. Las limpiezas automáticas no lo eliminan; «Limpiar capas» y el borrado manual sí pueden retirarlo. Al terminar otra generación D8 se conserva la última y se retira la anterior. Los grupos «HidroCAUMAX · Curso principal» anteriores se eliminan al publicar D8, sin borrar las fuentes ráster compartidas. Se identifican grupos D8 completos de proyectos anteriores al abrirlos. «Limpiar capas» retira resultados de QGIS y conserva todos sus archivos, incluidos los auxiliares, respaldos y cachés.

## Coherencia del Método racional con MDT/ESRI-D8 (1.0.23)

Se exige coherencia EPSG:25830 entre el cierre nativo, el MDT, las direcciones ESRI-D8 y las fuentes climáticas. Al ejecutar un comando de CAUMAX o HidroCAUMAX se ajustan el proyecto y el lienzo principal a EPSG:25830, con el mismo encuadre geográfico y los CRS originales de las capas. La selección en el mapa conserva la precisión del cierre. Se contrastan las rutas de cálculo de CAUMAX con los productos reales visibles en QGIS; cuando exista una pareja válida distinta, puede recuperarse con consentimiento, conservando el punto y las restantes capas. La verificación automatizada incluye el calculador original de referencia y las pruebas de exportación, QGIS y actualizaciones.

## Cálculo racional con capas propias 25/5 m (1.0.22)

La combinación seleccionada en «**Método Racional → Configurar capas de cálculo**» se usa exclusivamente para este cálculo, sin contaminar «Mapa de caudales máximos». Antes de calcular, se verifica el MDT original y el D8 ESRI escogidos: cobertura del punto, NoData, malla, CRS, codificación ESRI-D8 y máscara coherente. Esto permite identificar la causa exacta de «El punto seleccionado no se encuentra dentro de las capas de cálculo» cuando los TIFF de `ResolucionMejorada` no contienen la sección elegida.

La cota en un punto validado de 25 o 5 m se lee directamente del TIFF con GDAL si QGIS conserva un proveedor antiguo, utilizando una adaptación local del diálogo de CAUMAX que no modifica sus módulos ni archivos. También se renueva el calculador cuando cambian las fuentes MDT/D8/P₀/I1Id/Pd. Los resultados solo se aceptan sobre mallas verificadas; no se mueve el punto ni se extrapolan cotas.

Si el punto está fuera del MDT o sobre NoData, hay que generar una pareja de TIFF para la zona actual o seleccionar explícitamente otro cierre válido. Los diagnósticos aparecen en el diálogo de Método racional y en el registro de QGIS.

## Color rosa/violeta y última divisoria de 500 m (1.0.21)

La capa vectorial «**Red > 50 km²**» se muestra con la simbología **rosa-violeta (`#FF1493`) y grosor 1,30 mm**. Cuando CAUMAX carga nuevamente sus capas, o QGIS restaura la simbología azul desde un proyecto, HidroCAUMAX verifica la simbología efectiva y vuelve a aplicar la solicitada. La red de 10–50 km² y las capas del usuario no se modifican.

La limpieza de divisorias gestionadas mantiene solo la última consulta **500 × 500 m**, junto con la última de **25 × 25 m** y la última de **5 × 5 m**. Los grupos antiguos se retiran de QGIS. Los GeoPackages pertenecientes al almacenamiento privado que ya no estén referenciados se borran de forma diferida cuando QGIS libera los archivos; cualquier bloqueo del sistema queda registrado. No se eliminan archivos exportados manualmente, capas ajenas ni datos oficiales.

## Aislamiento de Mapa de caudales máximos y Método racional (1.0.20)

La ventana **Consulta de capas de caudales máximos** y su botón **Cuenca hidrográfica** usan **siempre** la pareja MDT/D8 nativa de **500 × 500 m** proporcionada por CAUMAX, independientemente de la configuración activa en Método racional. La independencia es incondicional: incluso si un MDT/D8 personalizado de 25 m o 5 m cubre el punto, no se toma como referencia. Se verifica la malla, el CRS y la cobertura de las rutas originales de CAUMAX, sin alterar sus ficheros, sin reconfigurar el método racional y sin desplazar el punto.

Las estadísticas iniciales de P₀ y precipitación de la consulta máxima proceden de las fuentes originales de CAUMAX. En ambos análisis, **Recorte capa Po** propone el ráster de referencia **Po España (CLC2000), 100 × 100 m** y permite seleccionar **P0 de CAUMAX_CAPAS, 500 × 500 m**. La malla del recorte y sus estadísticos corresponden a la fuente elegida. El instalador incorpora el GeoTIFF de 500 m en **Capas de referencia** como **Po España (CLC2000) 500mx500v MITECO**. Su cobertura es la España peninsular. [Fuente de MITECO/CEDEX](https://www.miteco.gob.es/es/cartografia-y-sig/ide/descargas/agua/mapa-caudales.html) **Método racional** conserva sus propias capas personalizadas; sus resultados no se sustituyen por los originales. Los cuantiles Q(T) originales y el estilo de **Red > 50 km²** quedan intactos.

## Referencia CAUMAX original y selector de resoluciones (1.0.19)

**Mapa de caudales máximos → Cuenca hidrográfica:** se recupera la geometría original de 500 m cuando el MDT y el D8 seleccionados en la configuración de Método racional son recortes de 25 m o 5 m que no cubren el punto consultado. Los dos archivos de referencia se obtienen de las rutas predeterminadas de la instalación de CAUMAX y se verifican antes de utilizarlos. No se cambian las rutas configuradas, ni las coordenadas, ni el caudal consultado.

El selector de resoluciones 500/25/5 m se muestra desde el inicio. Hasta completar el cálculo de la cuenca, sus opciones están deshabilitadas; después se habilitan según la cobertura real. Los errores se presentan como tales y no dejan el estado «calculando» indefinidamente. Las comprobaciones de compatibilidad 25/5 y codificación ESRI D8 siguen vigentes.

## Nomenclatura de Esri-D8 (1.0.18)

Al abrir la generación de resolución mejorada, sus grupos y leyendas aparecen como **HidroCAUMAX · Drenaje Esri-D8** y **Red de drenaje Esri-D8**, incluidos los proyectos anteriores gestionados por HidroCAUMAX. También cambian las instrucciones y los mensajes de progreso. El nombre del algoritmo productor TauDEM se conserva exclusivamente en los metadatos técnicos de procedencia y en la explicación técnica: **Esri-D8 es el esquema de codificación requerido por CAUMAX** y no constituye un motor de cálculo distinto.

## Correcciones de exportación y limpieza (1.0.17)

La exportación de direcciones D8 CAUMAX/ESRI conserva la máscara real del MDT original aunque TauDEM haya asignado códigos en algunas celdas NoData del MDT; el GeoTIFF publicado se reabre y verifica. **Exportar Dirección de Flujo (.tif)** propone, por ejemplo, `ResolucionMejorada/Dirección de Flujo_D8_caumax_25m.tif` para 25 m. La exportación se confirma sólo al pulsar el botón correspondiente y aceptar el destino.

La última divisoria de 25 m y la última de 5 m se conservan simultáneamente, con su contorno suavizado opcional, mientras las divisorias gestionadas anteriores de la misma resolución se retiran de QGIS. Sólo queda un grupo Drenaje TauDEM, el de la resolución elegida, incluso cuando existían grupos previos de la misma resolución. Se intentan limpiar exclusivamente los datos temporales propios sin uso y los GeoPackages de divisorias obsoletas que no utiliza ninguna otra capa. Los TIFF y SHP exportados manualmente y los datos originales nunca se eliminan por ese cambio de resolución. El botón Cerrar no elimina los resultados de divisoria vigentes.

Al pulsar **Limpiar capas**, el mensaje de QGIS indica cuántas capas se han retirado. Los archivos permanecen en sus carpetas.

## ResolucionMejorada y configuración nativa (1.0.15)

Desde la revisión **1.0.16**, **Cuenca hidrográfica** admite las capas configuradas manualmente, por ejemplo de 25 m, aunque MDT y direcciones tengan distinta extensión. Deben compartir origen de malla, resolución y CRS y cubrir toda la cuenca. Se comprueban los archivos completos y se conservan máscara, geometría, área, cierre y caudal nativos. No se remuestrean los datos ni se modifica la configuración. El suavizado y la vuelta al contorno original mantienen esta compatibilidad.

No se crea ni se carga el grupo **HidroCAUMAX · MDT 500 × 500 m · Relieve**. Los grupos antiguos gestionados se retiran al activar el plugin o abrir un proyecto, conservando los archivos y el MDT original de CAUMAX.

La instalación contiene únicamente dos archivos en `ResolucionMejorada`: `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif` y `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml`. El arranque no recupera resultados antiguos ni crea índices de exportación. Esta carpeta sigue siendo el destino inicial de las exportaciones de MDT, direcciones ESRI D8 y red del método racional; se puede elegir otro destino.

**Configurar capas de cálculo** conserva el funcionamiento original de CAUMAX. HidroCAUMAX no sustituye el MDT, las direcciones de flujo, P0, precipitaciones, factor de torrencialidad ni cuenca mínima. Se mantienen las selecciones guardadas y la edición manual. **Valores por defecto** restaura las rutas nativas y la cuenca mínima original de **10 km²**. **Aceptar** guarda esa selección; **Cancelar** conserva la configuración anterior. Si se había aceptado una pareja mejorada anteriormente, se puede volver a la original con **Valores por defecto → Aceptar**.

Abrir **Generar capas resolución mejorada** ya no carga automáticamente los archivos de `ResolucionMejorada` ni crea **HidroCAUMAX mejoradas**. Al actualizar o abrir un proyecto se retira ese antiguo grupo gestionado, conservando todos sus archivos y cualquier capa ajena añadida por el usuario. La carpeta sigue siendo el destino predeterminado de exportación; P0 continúa disponible en las referencias y para selección manual.

Al terminar **Generar capas D8**, el grupo nuevo **HidroCAUMAX · Drenaje Esri-D8** aparece plegado. La **Red de drenaje Esri-D8** y el **Relieve sombreado MDT** están visibles, con la **Dirección de flujo D8** y el **MDT** disponibles en el grupo. **Mostrar red** controla la red. En **Divisoria** queda cargado el grupo más reciente para el cierre y la resolución activos, con la variante suavizada si se solicita. QGIS descarga el grupo anterior y se conservan sus GeoPackages. Las capas ajenas y las que están en edición se preservan.

**Limpiar capas**, con icono E3 y fondo rojo claro, está en el extremo derecho del recuadro GEA y también a la derecha de **Ajustar punto de cierre** en la ventana D8. Los accesos GEA, D8 y de la barra ejecutan la misma limpieza directamente, sin confirmación. Se retiran de QGIS los resultados y referencias de HidroCAUMAX. Se conservan todos los archivos generados, estén en la carpeta de resultados o en otra ubicación.

La barra muestra icono y texto: **HidroCAUMAX v.1.0 · Capas · Abrir cuenca · Limpiar capas · Actualizar · Ayuda**. El icono C1 de capas queda inmediatamente a la derecha del logo.

El **Calcular** del recuadro GEA introduce primero el **valor medio regional del coeficiente corrector de P0** obtenido de las mismas fuentes y del mismo punto que la ventana nativa de valores recomendados. Después ejecuta el cálculo nativo y abre la tabla y el gráfico. Si no se encuentra un valor válido se informa y no se calcula con un valor inventado. El Calcular original conserva su comportamiento. Los números de la ventana **Valores recomendados** se presentan con coma decimal.

Las exportaciones pueden conservar una copia fuera de la instalación, en `HidroCAUMAX/ResolucionMejorada` dentro del perfil QGIS. **No se restauran automáticamente al abrir QGIS o activar el plugin.** Los resultados que ya están en la carpeta no se borran al arrancar. El botón Actualizar conserva los archivos ajenos al paquete; al sustituir la carpeta completa mediante ZIP o EXE, las copias antiguas quedan separadas y su recuperación es manual. El acceso compatible `data/Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif` se mantiene fuera de ResolucionMejorada para proyectos existentes.

## Barra de herramientas HidroCAUMAX

Al cargar el complemento se activan automáticamente sus herramientas y aparece la barra **HidroCAUMAX**. De izquierda a derecha: **HidroCAUMAX v.1.0** (logo elegido), **Capas** (C1, capas GIS), **Abrir cuenca**, **Limpiar capas** (E3, capas y escoba), **Actualizar** y **Ayuda**. Pulsar el logo restaura los botones, sin desactivar las herramientas. Al iniciar QGIS vuelven a activarse si el complemento está habilitado. Al deshabilitarlo en el gestor se retira la barra; al cargarlo de nuevo aparece una sola vez.

**Limpiar capas** cancela el trabajo pendiente y retira de QGIS los resultados y las referencias de HidroCAUMAX, incluido el grupo de referencias y Google Satellite. La barra y los botones GEA/D8 conservan todos los archivos generados, exportaciones, respaldos y cachés. Los archivos de referencia, incluido P0, y las capas ajenas se conservan. Los grupos con contenido ajeno se mantienen. Cambiar el punto de consulta conserva las referencias. **Cargar capas CAUMAX**, del complemento original, aplica un encuadre inicial de la península y Baleares, ajustado al tamaño del mapa y a su sistema de referencia; no altera la navegación posterior.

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

El botón **Capas** de la barra y su acción en **Complementos → HidroCAUMAX** alternan entre cargar y retirar las referencias. Si no hay referencias, se añade **HidroCAUMAX · Capas de referencia** como grupo independiente **inmediatamente encima de CAUMAX_CAPAS**. El grupo principal aparece abierto; las capas y subgrupos nuevos están desactivados y plegados. Si CAUMAX_CAPAS aún no existe, se coloca en la primera posición del árbol. Se respeta esta prioridad de dibujo aunque el proyecto utilice un orden de capas personalizado.

Si ya hay referencias, la siguiente pulsación las retira de QGIS, incluida la capa Google Satellite gestionada por HidroCAUMAX aunque esté fuera del grupo. Si se pulsa mientras se están cargando, cancela la carga y retira las referencias incorporadas hasta ese momento. La siguiente pulsación vuelve a cargarlas. Esta alternancia conserva los archivos del disco, las capas ajenas y los resultados D8, de resolución mejorada y de CAUMAX. El botón aparece marcado cuando hay referencias o una carga en curso; el texto de ayuda indica la acción que realizará.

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

La cuenca inicial es la delineada por el calculador racional. Se conservan el punto y su CRS, y se contrastan la máscara, la geometría, el área y las fuentes MDT/D8. El área nativa debe ser como máximo 50 km²; la red negra sirve como referencia cartográfica, sin mover el cierre automáticamente hacia otro tramo. Los controles nativos de CAUMAX permanecen: CAUMAX 3.0 rechaza exactamente 50 km² durante las variables intermedias.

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

Pulsa **Actualizar** en la barra de HidroCAUMAX o instala el complemento desde la [publicación de GitHub](https://github.com/jmdiez2026/HidroCAUMAX/releases/tag/v1.0.281).

En Windows, cierra QGIS y ejecuta el EXE para instalar HidroCAUMAX en el perfil `default`. Para otro perfil, utiliza el ZIP desde QGIS. Si ya tenías CAUMAX, incluso con la versión 1.0.134, se conservan su carpeta y su estado de activación.

1. Antes de actualizar, realiza la migración previa de resultados a `C:\HidroCAUMAX` y conserva los originales; después instala **HidroCAUMAX_v1_0_281.zip**, sin descomprimir, desde **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**. Acepta sustituir la instalación auxiliar anterior y reinicia QGIS después de actualizar para cargar todos los módulos de esta revisión. El nombre visible es **HidroCAUMAX v.1.0**; la carpeta interna sigue siendo **caumax_consulta** para conservar la continuidad de la actualización.
2. Activa CAUMAX e HidroCAUMAX en el administrador de complementos. Carga las capas de CAUMAX y abre **Mapa de caudales máximos → Consulta de capas de caudales máximos**. Selecciona periodo y punto y pulsa **Consultar**.
3. Una consulta válida habilita **Cuenca hidrográfica**, a la izquierda del informe nativo. Su texto conserva el **110 %** del tamaño de los botones de la derecha; en esta revisión la altura del botón aumenta otro **10 %** respecto a 1.2.10, con redondeo al píxel más cercano. La anchura reserva espacio para el texto completo y el logotipo **GEA-UVa**.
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

Para actualizar desde 1.2.5, añade el índice una vez en **Complementos → Administrar e instalar complementos → Configuración → Repositorios de complementos** y utiliza **Actualizable → Actualizar complemento**. El ZIP instalable es una alternativa. Después de actualizar, realiza una consulta nueva para aplicar el procedimiento vigente de selección del cierre. Abrir un proyecto antiguo restaura sus resultados y cierres guardados.

La tabla morfológica y su informe muestran como máximo dos decimales; los valores no disponibles se indican como **n.d.**. La etiqueta del tramo central es **Longitud curso principal 10%-85% (L10-85)** y la columna Parámetro se reduce para dar más espacio a Interpretación. Los cálculos y proyectos conservan los valores completos. Las magnitudes positivas menores de 0,01 se presentan como **<0,01**; el número de celdas se muestra entero.

## Punto de cierre y elección de MDT

Se conserva el **punto exacto de la última consulta válida de CAUMAX**, junto con su caudal Q y periodo T. En la malla original de **500 m**, el cierre se fija en el **centro de la celda que contiene ese clic**, después de transformarlo al CRS del MDT. La divisoria y el curso se calculan desde esa celda, aunque produzca una cuenca pequeña.

En los **MDT mejorados de 25, 5, 2 y 0,5 m**, se recalcula la red D8 a la resolución nativa y se comprueba la correspondencia espacial con la cuenca original. Se rasteriza la divisoria original sobre la malla fina y se acumulan por separado todas las celdas aportantes y las que pertenecen a esa referencia. Esto permite distinguir un cauce que recoge la cuenca buscada de una pequeña rama lateral o de un río vecino, aunque este tenga mayor aporte.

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

La fila superior presenta **Malla de celdas → Ajuste Punto de Cierre → Borrar Delineado**. **Borrar Delineado** retira del mapa los trazados y marcadores, las divisorias, los cursos principales y centrales, los MDT y el relieve, y las capas auxiliares de direcciones y red generadas para **cualquier punto de la sesión**, también de consultas cuyas ventanas ya se cerraron. Las capas se identifican por su pertenencia a HidroCAUMAX; se conservan las capas del usuario y las fuentes de CAUMAX, aunque tengan nombres parecidos o estén dentro de un grupo de resultados.

El borrado mantiene abiertas las ventanas y conserva sus cálculos para consultar, guardar o generar un informe. No borra los archivos de origen ni los datos guardados en disco. Las tareas que terminen después no vuelven a dibujar lo retirado. Un nuevo ajuste del cierre o una elección explícita de resolución permite representar otra vez esa cuenca.

**Cada nuevo clic rojo de consulta limpia los delineados anteriores y cierra sus ventanas** antes de trabajar con el punto nuevo. Se cancelan sus cálculos pendientes y se descartan las respuestas tardías. Dentro de una misma consulta, cambiar de resolución conserva las variantes y activa el curso y las divisorias correspondientes al MDT elegido; las capas de terreno existentes mantienen la visibilidad que haya seleccionado el usuario.

### Resoluciones disponibles

| Opción | Datos y cálculo |
|---|---|
| **500 m · CAUMAX original** | MDT y direcciones de drenaje originales configurados en CAUMAX. |
| **25 m** | Descarga oficial IGN/CNIG mediante API-Coverages IDEE, previa comprobación de disponibilidad. |
| **5 m** | El mismo proveedor oficial, con descarga y cálculo de mayor detalle. |
| **2 m / 0,5 m** | Controles deshabilitados en esta entrega: no se ha comprobado una colección de descarga automática utilizable mediante la API integrada. La limitación se refiere a ese acceso automático, no a la existencia de esos productos en la zona. |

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
| Altitud mínima (Hmín) | m | Mínima cota válida del MDT en la cuenca; puede diferir de la cota del cierre. |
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

La consulta **Pd(T)** muestra media, mediana, máximo, mínimo y desviación típica a la derecha. Para obtenerlos interpola **los valores por celda en ln(T)** entre mapas de malla compatible y calcula después los estadísticos sobre la superficie válida común; no interpola directamente las medianas ni las desviaciones. **T(Pd)** invierte la curva de medias de los mapas disponibles. Los años se muestran sin decimales, las demás cifras con un máximo de dos, y la extrapolación está **activada por defecto** para nuevas consultas. La inversa conserva soluciones múltiples e intervalos de meseta. Los gráficos **Pd vs. T** y **T vs. Pd** comparten las reglas de tamaño, márgenes y marcas enteras de los gráficos de Qci. Pantalla y PDF utilizan los mismos datos y no estiman nuevas frecuencias de tormentas areales.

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

La rampa cd-a utilizada en la versión 1.2.3 es obra de Jim Mossman (2005), distribuida en cpt-city. Portions of this work include intellectual property of Jim Mossman and are used herein with permission. Copyright (C) 2005 Jim Mossman. All rights reserved. Su licencia y atribución originales se conservan en `CPT_CITY_LICENSE.txt`.

Al desplazar o ampliar el mapa, la rampa y su leyenda se ajustan automáticamente a las cotas válidas de una ventana de referencia local. Esta ventana parte del rectángulo que encierra la cuenca y añade un **10 % de margen por cada lado**; el rango se calcula sobre su intersección con el encuadre visible. En un acercamiento, se utilizan las cotas del área visible dentro de ese entorno. Así, al alejar el mapa, no se incorporan las cotas de todo el MDT para representar una cuenca pequeña.

Si el encuadre queda completamente fuera del entorno de la cuenca, la ventana se centra en el lienzo y sus dimensiones se limitan a las del entorno: **1,2 veces la anchura y la altura del rectángulo de la cuenca**. Los proyectos antiguos que no contienen este contexto siguen usando el área visible hasta abrir la consulta o recalcular; esa operación incorpora el entorno de referencia.

El cálculo cartográfico se realiza en segundo plano tras una pausa breve de navegación y descarta solicitudes anteriores; respeta el CRS del lienzo, los NoData y la visibilidad de las capas. La iluminación del noroeste a 35° utiliza un realce vertical visual ×3, opacidad del 80 % y mezcla Multiplicar. Al ampliar se suaviza la representación mediante interpolación cúbica spline antes del sombreado; la malla original, los valores del archivo y todos los cálculos hidrológicos permanecen intactos.

El relleno de la cuenca original es **rojo al 20 % de opacidad**, equivalente al **80 % de transparencia** (alfa 51/255), para ver el terreno a través de él. La casilla **Malla de celdas** muestra u oculta la trama independientemente del contorno original y conserva su elección por resolución, también en el proyecto y el PDF. Para 500 y 25 m aparece activada por defecto; en resoluciones más finas, desactivada.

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

## Guardar y abrir todas las resoluciones

**Guardar proyecto** prepara los resultados de **todas las opciones disponibles**, no solo de la marcada. La preparación puede necesitar descargas y cálculos adicionales; espera a que termine el progreso. Cada opción guardada contiene:

- Análisis completo, 19 valores y observaciones, malla y curso principal.
- Consulta Q/T y punto exacto, cierre efectivo y CRS en WKT.
- Divisorias generadas, casillas, grado decimal y estadísticas.
- Imagen GIS en PNG, leyenda y extensión.
- Proveedor, resolución y visibilidad de las capas L y L10–85.
- Red TauDEM con sus campos, atributos y geometrías XY o XYZ, umbrales, modo automático y codificación D8 elegida.
- Curva hipsométrica, casilla adimensional y seis cuantiles CAUMAX con sus entradas y opción de extrapolación.
- P₀ y medias espaciales de precipitación, áreas cubiertas y válidas, estados, notas y fuentes; huella de la cuenca, entradas Pd(T)/T(Pd) y extrapolación.

El archivo **.caumax.json** es un proyecto portable de consulta. El formato multirresolución, versión 2, admite hasta seis variantes y un máximo de 128 MiB; **no incorpora los grandes rásteres MDT**. Se siguen leyendo los proyectos de formato anterior.

**Abrir proyecto**, o **Complementos → HidroCAUMAX → Abrir proyecto de cuenca…**, recupera todas las variantes y la selección activa **sin necesitar los MDT originales ni recalcular el terreno**. Puedes generar el PDF de la activa y exportar sus geometrías guardadas. Cambiar después de resolución o de grado solicita el recálculo completo y requiere las fuentes correspondientes; si faltan se indica la incidencia y no se publican datos antiguos como nuevos. Las interpretaciones del PDF y de la columna del diálogo se reconstruyen automáticamente con el catálogo común a partir de los valores conservados. Se conservan por separado la divisoria original, la superficie activa y la red de origen para evitar suavizados y recortes acumulativos.

Los proyectos nuevos conservan el punto original y el cierre de cada resolución, junto con el registro de ajuste cuando corresponde. Los proyectos anteriores conservan sus resultados y sus registros históricos de ajuste automático o manual: no se desplaza el cierre ni se recalcula el terreno al abrirlos. Para aplicar el procedimiento vigente a una consulta antigua, realiza una consulta nueva con las fuentes necesarias disponibles.

La red guardada puede mostrarse y exportarse a SHP **sin el archivo de red original**. Los TIFF de MDT y direcciones se conservan como **referencias externas**, no se incrustan en el JSON: para volver a exportarlos deben estar disponibles sus archivos fuente o las copias exportadas. El proyecto conserva los resultados y el PNG aunque esos rásteres falten.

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

El nombre visible es **HidroCAUMAX v.1.0** y la versión técnica de esta entrega es **1.0.10**. La barra muestra texto junto a todos los iconos y termina en **Ayuda**. Este botón abre un diálogo con las diez páginas del manual incluido, generado como PDF y disponible sin conexión. **Abrir PDF** abre el mismo documento en el lector del equipo. El PDF y sus vistas se incluyen en `docs/manual/`; `scripts/build_manual.py` permite regenerarlos a partir del contenido y las capturas de `docs/manual_sources/`.

Al cargar las capas originales de CAUMAX se apaga **Mapas raster del IGN** y se activa **Google Terrain**, como fondo fuera de CAUMAX_CAPAS, manteniendo el encuadre inicial. Se reutiliza si ya existe. La capa vectorial denominada **Red > 50 km²** recibe rosa intenso `#ff1493`, sin cambiar sus geometrías, grosor ni las otras redes. El cambio se aplica también a la capa ya cargada al activar el plugin.


El P0 incluido recibe automáticamente una rampa **RdYlGn rojo → amarillo → verde**, de 0 a 152, con **16 clases por cuantiles**, interpolación lineal y etiquetas enteras. La capa sigue apagada inicialmente. Google Satellite se sitúa debajo de Google Terrain, fuera del grupo general. Al abrir los grupos **Caracterización agroclimática** y **Peligrosidad de inundación · SNCZI** se muestran todas sus capas con las leyendas plegadas; cada leyenda puede abrirse individualmente después.
