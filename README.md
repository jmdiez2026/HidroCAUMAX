# HidroCAUMAX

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

Al guardar el proyecto tras aplicar el P₀ supervisado, se conservan el perímetro, las fechas y la media revisada. El proyecto portátil **.hidrocuenca** incluye también el ráster. Para recuperar una revisión de una sesión anterior, usa **Abrir**, selecciona el ZIP o el archivo **revision.json** y vuelve a aplicar el P₀ en la misma cuenca.

En **Umbral Po**, pulsa **Recortar** para mostrar la capa seleccionada con la divisoria activa. **Editar** se habilita cuando la copia recortada está disponible. Si falta espacio, los controles de transparencia y fondo de satélite pasan debajo de los botones.

## Guardar y abrir una consulta de Satélite

Después de descargar las imágenes, pulsa **Guardar satélite**. El archivo **.hidrosatelite** reúne la consulta, los GeoTIFF y la reclasificación. Espera a que aparezcan los dos umbrales de P₀ para incluir sus rásteres. Usa **Abrir** para retomar la consulta, también si se guardó en **.hidrosat**.

## Supervisión de incendios en Satélite

Una clasificación nueva se abre en **Automática**, en modo de solo lectura. Al abrir una revisión guardada se muestra **Supervisada** con los cambios guardados.

- En **Por clase**, elige **Asignar clase** o **Revertir**. Para aceptar la propuesta sin cambiar los valores, selecciona la misma clase de origen y destino.
- En **Por polígono**, marca al menos tres vértices y elige **Confirmar** o **Revertir**.
- **Aplicar Re-clasificación** ejecuta la operación y confirma todos los píxeles válidos pendientes, también fuera de la selección. Actualiza la alternativa de P₀ y conserva la clasificación automática original. Las clases **Probable** y **Altamente probable** modifican el P₀ posincendio. Las otras dos conservan el P₀ de partida.
- Cuando **Aplicar P₀ supervisado** se ilumine en verde claro, púlsalo y confirma para usar la alternativa en la cuenca. Puedes consultar el perímetro en QGIS junto a **Transparencia**. Cambiar la transparencia o la vista conserva los resultados.

## Umbral de escorrentía de la cuenca

Al cambiar de fuente, la pestaña **Umbral Po** conserva en rojo y negrita las últimas medias de la misma consulta. Cada referencia indica el MDT empleado. Solo la fuente marcada interviene en el cálculo. Al completarse el nuevo ráster, se retiran de QGIS y del disco las copias de trabajo anteriores. Los originales, las ediciones, las exportaciones y los archivos protegidos por otros usos se conservan.

## Hidrogramas, hidráulica y gestión de resultados

- **Hidrograma ModClark** permite calcular Clark y ModClark, ajustar el P₀ según la humedad antecedente y exportar el pluviograma, la escorrentía y los hidrogramas a un libro XLS de tres hojas. El XLS requiere openpyxl en QGIS y Excel o LibreOffice para la conversión.
- En **Clark y ModClark**, el botón superior **Guardar** reúne la cuenca y el episodio en un único `.hidrocuenca`. **Abrir** recupera los parámetros, la humedad antecedente, el P₀ original y el aplicado, el pluviograma, las fechas, los datos espaciales y los resultados sin repetir el cálculo. También se pueden guardar borradores y abrir los ZIP de episodios anteriores.
- El recálculo automático viene activado para las consultas nuevas después del primer cálculo. Al abrir un episodio se respeta la preferencia guardada.
- El gráfico separa la precipitación, la escorrentía y el caudal en tres escalas con el mismo eje temporal. ModClark indica la parte de la cuenca que genera escorrentía.
- En **Pluviograma de cálculo**, pulsa **Guardar pluviograma** (nube con disquete) para guardar la lluvia sintética o manual en un XLS de dos columnas. **Abrir pluviograma** (nube con carpeta) recupera los intervalos en modo manual. La lectura del XLS requiere `xlrd` en el Python de QGIS.
- Abre **13. Hidráulica** desde **Complementos → HidroCAUMAX**. Con el estudio abierto, elige el caudal punta del método racional para el perfil permanente o un hidrograma completo para simular una crecida. Define la longitud fluvial o marca un punto aguas abajo antes de preparar el MDT de 5 m y las secciones.
- En la simulación transitoria, el control de tiempo sincroniza los perfiles con la extensión del agua, el calado y la velocidad en QGIS. Las velocidades se interpolan entre las medias de las secciones del modelo 1D. Revisa la geometría, los límites del tramo y la rugosidad de Manning. El MDT puede ocultar el lecho sumergido.
- **HidroCAUMAX v.1.0** carga **CAUMAX_CAPAS**, **HidroCAUMAX · Capas de referencia** y **Google Terrain**. Una segunda pulsación reutiliza los grupos y el fondo. Para el primer grupo se necesita el complemento oficial CAUMAX.
- **Limpiar** en la barra principal deja esas tres entradas y retira las demás capas del árbol, incluidas las añadidas manualmente. Guarda antes los cambios pendientes. En **Detalles** revisa las capas y los archivos vinculados dentro de `C:\HidroCAUMAX` antes de confirmar **Limpiar y borrar**. El borrado es irreversible. Se respetan los archivos externos, los compartidos con capas conservadas y los ficheros ajenos a la operación. **Cancelar** mantiene intactos el mapa y los archivos.

El [manual de usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf) explica Satélite en las páginas 64 a 67, el pluviograma en la página 72, la hidráulica en la página 77 y las equivalencias de SIOSE a CLC para los cuatro grupos hidrológicos en las páginas 78 a 85.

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

### Comprobación del inventario nacional

El [ensayo geográfico](scripts/validate_clc2000_spain.py) comprueba la lectura del código original, la validez de los polígonos y el balance de superficie dentro de 52 cuadrados de 3 × 3 km centrados en las capitales de provincia, Ceuta y Melilla. Los [resultados con QGIS 3.44.15 y GDAL 3.13.3](tests/fixtures/clc2000_spain.csv) muestran un código terrestre en los 52 centros. En 41 cuadrados la cobertura fue completa. En los 11 restantes, junto a la costa o la frontera, se registra por separado la superficie sin datos. El ensayo cubre una muestra de ubicaciones y no mide la exactitud temática de toda España.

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

[Consultar el manual en PDF](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf) · [Descargas de HidroCAUMAX](https://github.com/jmdiez2026/HidroCAUMAX/releases/latest)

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
- Usos del suelo CLC2000: la consulta intenta el IGN y dos servicios vectoriales de la EEA. También se puede elegir un GeoPackage o ZIP local. «Abrir WMS» ofrece «Superficies de cubierta terrestre» y el mapa histórico «CORINE 2000».
- Al cambiar la resolución del MDT, el Método racional recibe el Tc(L) del curso principal mostrado en Morfometría. Si falta un Tc válido, el caudal queda pendiente.

## HidroCAUMAX 1.0.111 (11/12/2026)

- Método racional: actualiza los rótulos de las variables y muestra en una línea el coeficiente regional βm junto a «Valores recomendados».
- Resultado: resalta «Calcular» en verde y la casilla de caudal con un fondo verde claro.

## HidroCAUMAX 1.0.110 (11/12/2026)

- Aguacero Bloques compara la escorrentía del Método Racional y SCS-MOPU para la misma lluvia de cálculo \(P=I(Tc)\cdot Tc\), aplicando el umbral básico Po del cálculo racional aceptado.
- La comparación muestra \(E_R=C\cdot P\), \(E_{SCS}=0\) si \(P\le Po\) y, si \(P>Po\), \(E_{SCS}=(P-Po)^2/(P+4Po)\), además de \(C_{SCS}=E_{SCS}/P\) y la diferencia entre láminas. Es informativa; no modifica el caudal punta ni las fórmulas CAUMAX.
- «Escorrentía SCS» se superpone en rojo claro sobre la barra azul de cada bloque; su línea acumulada aparece en rojo oscuro. Ambas usan el Po básico y la tabla «Detalles del cálculo» añade el valor incremental por intervalo. Todos los bloques conservan su etiqueta y la tabla se abre por defecto con filas y columnas compactas. Las tres casillas se alinean a la derecha del selector del tipo de gráfico.
- El resumen racional muestra Tc en horas y minutos con dos decimales (por ejemplo, «Tc = 6,35 h (380,76 min)»). La segunda línea resume la intensidad, duración y precipitación del aguacero calculado; la fila de controles usa «Duración: D (h)» y «Patrón temporal», con Δt un 10 % más ancho.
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
- Se mantienen los ajustes de interfaz de 1.0.104, la aplicación explícita de una alternativa, las fórmulas, el restablecimiento Ccc=1 y los límites existentes de T (CEDEX 10–1000; aplicación racional hasta 500 años). La cobertura climática no amplía por sí sola el terreno/drenaje de CAUMAX ni su validez hidrológica.

## HidroCAUMAX 1.0.104 (10/12/2026)

- Ccc sin huecos interiores en la cobertura oficial: se añaden las 24 capas CEDEX SQRT-R de tasas medias completas (meanrelc), además de las 24 significativas. Todos los valores significativos coinciden exactamente. No se realiza kriging ni interpolación espacial ni se inventan valores fuera del ámbito CEDEX. Cálculo sin conexión, con verificación de fuentes y SHA-256.
- Cada alternativa informa de la superficie de cuenca con tasas no significativas (α=0,10). La procedencia se conserva en la selección, proyecto guardado, informe, ráster y recorte; Ccc y la interpolación existente en ln(T) mantienen sus fórmulas.
- Panel climático: separadores azul oscuro entre escenarios y después de Horizonte; columnas ampliadas un 10 % y un 5 % adicional; aviso azul abreviado y Aplicar/Restaurar apilados a la derecha. Se oculta la línea de contexto válida. Se reduce otro 10 % la altura de los seis botones y se usan «Recorte capa» y «Exportar capa».
- Una consulta recuperada distingue el Ccc histórico de una corrección activa. Aplicar/Restaurar requieren el cálculo nativo preparado; las ayudas explican el orden Aplicar → Recorte → Exportar/Editar. El cálculo de alternativas sigue siendo automático.
- Método racional: resultados numéricos más estrechos, formato coherente de Ccc, texto Pd-T centrado verticalmente y fondo rojo muy claro en su celda; precisión y valores conservados.
- IC-5.2 y SNCZI: unidades a la derecha del Factor R medio; título «Erosividad de la lluvia: Factor R - USLE (MITECO · INES, 25x25m)»; se elimina la línea visible de fuente. «Manejo Proyecto» pasa a la izquierda del botón de guardado, con «Guardar APLICACIÓN» en el Método racional.

## HidroCAUMAX 1.0.102 (10/12/2026)

- Panel climático: escenarios y tres horizontes alineados a la izquierda; horizontes en una sola fila. Tabla con columnas ajustadas al contenido, filas compactas y texto centrado. Botones inferiores con anchura ajustada y altura aproximada del 80 %.
- Cálculo automático de las alternativas Ccc al abrir una cuenca válida y al cambiar escenario, horizonte, periodo de retorno, cuenca o resolución. Los cambios consecutivos se agrupan y los cálculos obsoletos se cancelan. Se conserva la selección explícita de Aplicar, las fórmulas y las capas locales.

## HidroCAUMAX 1.0.101 (10/12/2026)

- Ccc funciona sin Internet: se incluyen las 24 capas oficiales CEDEX SQRT-R de tasas medias significativas para RCP4.5 y RCP8.5, tres horizontes y T=10/100/500/1000 años. La conversión a GeoTIFF conserva valores, rejilla, CRS y NoData; se verifican procedencia y SHA-256. No se descargan capas durante el cálculo ni se sustituyen errores por Ccc=1.
- Los accesos a Análisis Cuenca del Método racional y de la consulta de capas destacan con texto y borde cian. Se mantienen los estados deshabilitados y el aspecto de Generar capas D8.
- La tabla de periodo de retorno y caudal punta del análisis IC-5.2 muestra todas sus filas sin desplazamiento vertical, incluida MCO y periodos añadidos. Etiqueta permanece debajo y el gráfico conserva su altura de 203 píxeles.
- Se conservan las fórmulas, los valores y las conexiones existentes. El empaquetado exige el catálogo climático completo antes de publicar ZIP, EXE e índice QGIS.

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

- **Método racional:** los cuatro botones bajo la línea de cálculo de Resultado se distribuyen en dos filas de dos: Gráfico ley de frecuencia e Información del ajuste arriba, Informe (PDF) y Cerrar abajo. Los cinco botones conservan la misma anchura y altura, los campos compactos y las señales originales. No se modifican los cálculos ni otros diálogos.

## HidroCAUMAX 1.0.97 (10/12/2026)

- **Publicación corregida:** el ZIP, el instalador Windows y el índice de actualización QGIS incorporan los cambios que habían quedado en `main` sin incrementar la versión 1.0.96.
- **Método racional:** textos completos en una línea, FRA y Ccc (inicialmente 1,00), casillas uniformes y dos decimales visuales conservando la precisión interna. Anchura mínima legible, altura ajustada al contenido y redimensionamiento desde los cuatro bordes y las cuatro esquinas.
- **Controles compactos:** periodo de retorno y MCO en la misma línea; coordenadas X/Y y selección en mapa con botón verde e icono blanco de mira. Calcular, Caudal y Periodo de retorno comparten línea; debajo, Gráfico ley de frecuencia, Información del ajuste, Informe (PDF) y Cerrar comparten una única fila.
- **GEA:** dos filas permanentes con el logotipo lateral. Guardar Cierre y Guardar Divisoria arriba; Generar capas D8 e IC-5.2 Análisis Cuenca abajo. Se conservan botones, señales y operaciones originales.
- **Cambio climático:** se distribuye la integración CEDEX ya incorporada en `main`, accesible desde Lluvias Máximas (Pd-T) del análisis racional; la alternativa elegida se transfiere explícitamente a Ccc. Se incluye el plegado de CAUMAX_CAPAS tras su carga. No se modifican los algoritmos hidrológicos en esta corrección.

## HidroCAUMAX 1.0.96 (09/12/2026)

- **IC-5.2 y SNCZI:** los diálogos «Análisis Cuenca» permanecen visibles sobre las demás ventanas de CAUMAX y QGIS, conservan la posición y el tamaño elegidos y no se cierran cuando se cierra el diálogo nativo de Método racional o de Consulta de caudales máximos. Se conserva el resto del comportamiento y de los cálculos.

## HidroCAUMAX 1.0.95 (09/12/2026)

- **IC-5.2 y SNCZI:** los diálogos de análisis son ventanas independientes a efectos de activación. Al pulsar su título, CAUMAX o HidroCAUMAX pasa delante sin cerrar el otro; conservan posición inicial, tamaños manuales, avisos y cierre coordinado.
- **Método Racional:** la banda GEA pasa a una única fila: **GEA → Guardar Cierre → Guardar Divisoria → Generar capas D8 → IC-5.2 Análisis Cuenca**. El logo reduce su altura y los botones quedan alineados; el análisis ocupa el extremo derecho sin ensanchar el diálogo.
- **Aguacero Bloques:** el **Pluviograma Sintético** se presenta antes de la función IDF. Cada desplegable de valores queda debajo de su propia gráfica. El botón **Exportar Aguacero e IDF** reduce la altura al 60 % (17 px).
- Se sugiere **IDF-Pluviograma Sintético.xlsx** y se pregunta ruta/nombre. Un único archivo Excel contiene una sola hoja con las **dos tablas** y **dos gráficos Excel editables vinculados**; el de aguacero representa precipitación e intensidad en escalas separadas y, si está activada, la precipitación acumulada. Se mantiene la exportación a PNG, SVG y PDF.
- Se conserva el cálculo nativo y la precisión numérica. El nombre público del instalador sigue siendo **HidroCAUMAX 1.0**.

## HidroCAUMAX 1.0.94 (09/12/2026)

- El asistente de instalación de Windows muestra el nombre público exacto **HidroCAUMAX 1.0**. La revisión técnica **1.0.94** se conserva para las actualizaciones y la verificación del paquete.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.94**, con la nueva identificación del instalador.

## HidroCAUMAX 1.0.93 (09/12/2026)

- En **Lluvias Máximas (Pd-T)** de los dos análisis, **IC-5.2 y SNCZI**, los títulos pasan a ser exactamente **Precipitaciones máximas anuales en la cuenca (CEDEX, 500x500m)** y **Torrencialidad de la lluvia (CEDEX, 500x500m)**.
- La sección de Factor R utiliza el título exacto **Erosividad de la lluvia: Factor R - USLE (INES, 25x25m)**, también en **IC-5.2 y SNCZI**.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.93** con los tres encabezados. Se conservan las mejoras de la revisión 1.0.92.

## HidroCAUMAX 1.0.92 (09/12/2026)

- En **Método Racional**, **Intensidad diaria Id-T [mm/h]** muestra la intensidad media diaria corregida: **Id-T = precipitación corregida / 24**. La fila **Intensidad de cálculo I_Tc-T [mm/h]** conserva la intensidad de cálculo de CAUMAX y, debajo, **Precipitación de cálculo P_Tc-T (mm)** muestra I_Tc-T × Tc como valor informativo.
- CAUMAX conserva por separado el multiplicador adimensional **Fa**, necesario para obtener **I = Id × Fa** y el caudal. En el ejemplo, **Fa = 3,00** e **I = 7,99 mm/h**; los dos decimales de Id son de presentación.
- La barra **GEA** usa siempre dos filas: arriba **Guardar Cierre → Guardar Divisoria → Generar capas D8**, con **D8 en azul oscuro**; debajo, **IC-5.2 Análisis Cuenca**. El logo queda a la izquierda de ambas filas.
- **Búsqueda de ríos** aparece plegada y su botón de flecha despliega los controles originales **Nombre** y **Zoom**. Se elimina el espacio vacío de 40 px bajo **P0 corregido** y las cifras reciben margen interior izquierdo para que se vea el primer dígito completo.
- **Método Racional** abre con el tamaño original, ajustado al área útil si la pantalla es más pequeña, y permite redimensionar desde sus **cuatro esquinas**. Conserva la cuadrícula original; solo **Variables intermedias** incorpora desplazamiento cuando falta espacio. **Resultado** y los botones permanecen accesibles y se respetan los ajustes manuales de tamaño.
- **Factor R**, en **IC-5.2 y SNCZI**, acepta las descargas WCS válidas con bloques TIFF de borde completos y utiliza compresión sin pérdida **DEFLATE**. Mantiene los valores y la malla oficial de **25 m**. La referencia, los recortes y sus estilos de exportación utilizan la rampa **cpt-city `ncl/precip2_17lev`**.
- Manual de usuario, índice interactivo y vistas de ayuda actualizados a **1.0.92**, con **38 páginas** y los cambios de variables, formulario y Factor R documentados.

## HidroCAUMAX 1.0.91 (09/12/2026)

- **Método Racional** añade el acceso directo **Generar capas D8**, inmediatamente a la derecha de **IC-5.2 Análisis Cuenca**, con el mismo estilo, icono y función que el botón original del análisis. El botón del análisis se conserva.
- La zona GEA mantiene una sola fila si caben los cuatro botones, en este orden: **IC-5.2 Análisis Cuenca | Generar capas D8 | Guardar Cierre | Guardar Divisoria**. Si no caben al ancho original, la primera fila reúne **IC-5.2 Análisis Cuenca | Generar capas D8** y la segunda **Guardar Cierre | Guardar Divisoria**, con el logo a la izquierda abarcando ambas. El diálogo conserva su **ancho y alto originales**.
- Manual de usuario, índice interactivo y vistas de ayuda actualizados a **1.0.91**, con **38 páginas** y el nuevo acceso directo documentado.

## HidroCAUMAX 1.0.90 (08/12/2026)

- En **Lluvias Máximas (Pd-T)** de **IC-5.2 y SNCZI**, la torrencialidad se presenta en una sola línea: **Factor de Torrencialidad (K) [I1/Id] = 10,00**, con el valor calculado de cada cuenca en rojo y negrita.
- Debajo aparece **Erosionabilidad de la lluvia Factor R - USLE**, con la **media, el máximo, el mínimo y la desviación típica** del Factor R dentro de la divisoria activa. Los resultados se actualizan automáticamente al cambiar la cuenca o la resolución del MDT, y al aplicar una edición del recorte R.
- Se utiliza el **ráster numérico continuo de Factor R del INES (MITECO)**, de **25 m**, mediante su servicio oficial WCS. La referencia nacional queda al final de **HidroCAUMAX · Capas de referencia**, con una rampa desde azul claro para R bajo hasta azul oscuro para R alto. La descarga de datos de cálculo se limita a la zona de la cuenca y se conserva para posteriores consultas.
- El cálculo mantiene la malla y los valores originales de R: el MDT seleccionado determina la divisoria, sin remuestrear R a una resolución más fina. La media y la desviación típica se ponderan por la superficie real de intersección de las celdas, excluyendo NoData y la franja exterior de Buffer. Se indica cualquier cobertura parcial.
- Las unidades originales del INES son **10²·J·cm·m⁻²·h⁻¹ (media anual)**. Este Factor R representa la **erosividad de la lluvia**; no es la erodibilidad del suelo ni una nueva entrada del cálculo de caudales del Método Racional. Véanse la [integración nacional del INES](https://www.miteco.gob.es/es/biodiversidad/temas/inventarios-nacionales/inventario-nacional-erosion-suelos/estado_actual.html) y su [memoria metodológica y unidades](https://www.miteco.gob.es/content/dam/miteco/es/biodiversidad/servicios/banco-datos-naturaleza/1-ines/1memorias/libro_ines_40_segovia_tcm30-153960.pdf).
- **Recortar capa R**, **Exportar capa R**, **Buffer** y **Editar Raster** completan la sección. Los GeoTIFF se guardan por defecto en **Factor R_Recortes**. La edición trabaja sobre una copia y recalcula los estadísticos; los resultados, la rampa y los recortes se conservan al guardar y abrir una aplicación.
- **Aguacero Bloques** reúne en una fila **Duración: D (h)**, **N.º bloques**, **Δt (min)** y **Patrón temporal**. **Tc** utiliza el tiempo de concentración actual; **Otra (h)** comienza con Tc y permite escribir otra duración. Cambiar N ajusta Δt y viceversa, conservando la duración seleccionada.
- **Detalles del cálculo** muestra la tabla del pluviograma abierta por defecto, con columnas y filas compactas. La casilla **Escorrentía SCS** superpone la lluvia incremental en azul y la escorrentía por intervalos en rojo claro; la línea roja oscura representa su acumulado. Las tres casillas del gráfico quedan junto al selector de tipo de gráfico.
- **Tipo gráfico** ofrece **Pluviograma (mm)** y **Hietograma (mm/h)** en la misma línea que **Etiquetas** y **Acumulada**. El botón compacto **Exportar Aguacero e IDF** conserva XLSX, PNG, SVG y PDF. Las aplicaciones antiguas recuperan su duración N×Δt en modo Otra, sin alterar sus resultados.
- La pestaña **Aguacero Bloques** también se incorpora a **SNCZI**. Utiliza **A, Tc(L) e I1/Id de la cuenca activa** y **Pd(T) de Lluvias Máximas** para el período consultado en Caudales Máximos. Se actualiza al cambiar el período, la resolución del MDT o los resultados de los rásteres de lluvia y torrencialidad. En IC-5.2 se mantienen como origen los campos actuales del Método Racional.
- Los diálogos **IC-5.2 y SNCZI** se abren superpuestos al diálogo de CAUMAX de origen, con la misma anchura exterior y el borde derecho alineado. El título de CAUMAX queda visible por encima y el análisis se extiende hasta el límite útil de la pantalla, por encima de la barra de tareas. Esta colocación se aplica una sola vez: después se puede mover y redimensionar libremente la ventana de análisis.
- La etiqueta es **Duración: D (h)**. En **SNCZI** aparece a su derecha un icono de advertencia que, al pasar el ratón o pulsarlo, recuerda que para cuencas de más de 50 km² el escenario D=Tc no necesariamente es el más desfavorable. **Tc** sigue seleccionado inicialmente; el aviso es informativo.
- El [manual de usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf) se actualiza a la revisión **1.0.90**, con **38 páginas**, el flujo del Factor R y los nuevos controles de Aguacero Bloques. Se mantienen las mejoras anteriores de Método Racional, K, Pd y P₀.

## HidroCAUMAX 1.0.89 (08/12/2026)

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
- **Aguacero Bloques** añade una sexta pestaña exclusiva de **IC-5.2**, junto a las cinco pestañas comunes de los análisis. Utiliza los cuatro valores actuales del Método Racional: **A**, **Pd**, **Tc(L)** e **I1/Id**. Pd procede exactamente de **Precipitación (mm)** (`txtRainfall`), antes de la corrección por área; la reducción areal se aplica una sola vez.
- Sus controles incluyen **Duración: D (h)**, **N.º bloques**, **Δt (min)** y **Patrón temporal**. Ofrece máximo central, al 25 %, al 75 %, al inicio, al final y uniforme. La duración es **D = N × Δt**, independiente de Tc; cambiar N o Δt conserva la duración seleccionada y los repartos conservan la precipitación total del aguacero.
- La **IDF genérica 5.2-IC (Fa)** y el **pluviograma** disponen de tablas, etiquetas, cuadrícula, zoom y formato. El pluviograma puede mostrar precipitación por bloque o intensidad, con la acumulada opcional. **Exportar IDF y Pluviograma** guarda un **XLSX** con tablas y gráficos editables vinculados, o ambas figuras en **PNG, SVG o PDF**. Los valores internos conservan su precisión y la exportación no recalcula CAUMAX.
- El [manual de usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf), revisión **1.0.89**, contiene **36 páginas**. Incluye una nueva referencia de variables, colores y actualizaciones del Método Racional, además del capítulo de Aguacero Bloques y del uso de los recortes K con la simbología original. La fórmula, el dominio y la procedencia se detallan en [Aguacero Bloques: cálculo y procedencia](docs/aguacero_bloques_calculo.md).

## HidroCAUMAX 1.0.78

- Los comandos de **CAUMAX** e **HidroCAUMAX** ajustan el CRS del proyecto y del lienzo principal a **EPSG:25830** cuando hace falta. Se conserva la zona visible y cada capa mantiene su CRS original.
- **Recorte capa Po** permite elegir entre **Po España (CLC2000), 100 × 100 m**, preseleccionada, y **P0 de CAUMAX_CAPAS, 500 × 500 m**, en ambos análisis de cuenca.
- El instalador incluye el GeoTIFF original de 500 m de MITECO/CEDEX y lo ofrece en **Capas de referencia** como **Po España (CLC2000) 500mx500v MITECO**.
- Los recortes de P₀ y sus exportaciones añaden al nombre `_100x100` o `_500x500`, según la malla del ráster de P₀.

## HidroCAUMAX 1.0.77

- Los botones de exportación D8 indican el formato y proponen nombres que incorporan la resolución del archivo. A 25 m se sugieren `MDT_D8_caumax_25m.tif`, `Dirección de Flujo_D8_caumax_25m.tif` y `Red de Drenaje_D8_caumax_25m.shp`.

## HidroCAUMAX 1.0.76

- **Limpiar capas** retira de QGIS las capas gestionadas por HidroCAUMAX y conserva todos los archivos generados.
- **Guardar Cierre** y **Guardar Divisoria** proponen, respectivamente, `IC-5.2 Método Racional Punto de Cierre.shp` e `IC-5.2 Método Racional Divisoria.shp` en todos los diálogos. Se conserva la carpeta sugerida en cada acceso.
- **Exportar capa Po** sugiere `Umbral Escorrentia Po.tif` en ambos diálogos.
- **Exportar capa Pd-T** sugiere un nombre que identifica el período del recorte, como `Pd-T100.tif` para 100 años. La carpeta de exportación sigue siendo la de cada diálogo.
- **Exportar HYSOGs** propone `Grupos Hidrológicos HYSOGs.tif` en ambos diálogos.

## HidroCAUMAX 1.0.65

- En IC-5.2 y SNZI, seleccionar una fila HYSOGs destaca sus zonas dentro de la cuenca. Con **Desplazar mapa** (la mano de QGIS), un clic en la cuenca selecciona el grupo en la tabla. El encabezado **(HYSOGs)** abre la ficha oficial de los datos.
- Los recuadros de Po, CEDEX, resolución y suavizado incorporan los rótulos y ajustes de espacio de esta revisión. Los botones **Guardar Cierre** y **Guardar Divisoria** están a la derecha del resumen de suavizado.
- [Manual de Usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf), con la selección vinculada, el recorte y la exportación de HYSOGs.

## HidroCAUMAX 1.0.64

- El recuadro **Umbral de Escorrentía (P₀)** de IC‑5.2 y SNZI muestra los grupos HYSOGs presentes, su superficie y el porcentaje de la cuenca. **Recorte capa HYSOGs** crea el recorte y **Exportar HYSOGs** lo guarda como GeoTIFF con su paleta.
- **Capas** carga HYSOGs250m para España. **Cargar textura LUCAS…** incorpora el GeoTIFF obtenido de ESDAC.
- **Flujo D8** abre en el primer fotograma. Ajusta el zoom y pulsa **Reproducir** para empezar.
- La [versión anterior 1.0.61](https://github.com/jmdiez2026/HidroCAUMAX/releases/tag/v1.0.61) sigue disponible en GitHub.

## HidroCAUMAX 1.0.61

- En IC-5.2 y SNZI, repetir **Recorte capa Po** o **Recorte capa Pd-T** recupera los valores del ráster de origen y actualiza sus estadísticos. La capa previa se retira cuando el nuevo recorte está listo. Los archivos de trabajo que el complemento puede retirar se eliminan y las copias guardadas o exportadas se conservan.

## HidroCAUMAX 1.0.60

- Al pulsar **Aplicar** al editar un recorte de P₀ o Pd-T, HidroCAUMAX guarda una copia, actualiza el mapa con la rampa activa y recalcula los estadísticos en IC-5.2 y SNZI.
- Las rampas iniciales son **arena–olivar** para P₀ y **hielo–añil** para Pd-T. Las paletas guardadas en consultas previas siguen disponibles.
- **Curvas de Nivel** dibuja las cotas del MDT dentro de la divisoria e incluye un intervalo ajustable. En el perfil y el mapa, el punto seleccionado marca en violeta el tramo desde el cierre. El doble clic en cualquiera de las gráficas limpia las selecciones de cota y curso.
- **Ayuda → Manual de Usuario** abre el manual actualizado, con índice y capítulos sobre los recortes, la edición, la animación D8, el MDT de 2 m y las exportaciones. [Manual de Usuario](src/caumax_consulta/docs/manual/Manual_HidroCAUMAX_v1.0.pdf)

## HidroCAUMAX 1.0.59

- **Resolución MDT** incorpora **2 × 2 m** en IC-5.2 y SNZI. La opción utiliza el MDT02 nativo donde hay cobertura y admite una o varias hojas GeoTIFF del CNIG. Si faltan cotas para completar la zona de cálculo, un aviso permite revisar la cobertura y conservar la cuenca activa.

## HidroCAUMAX 1.0.58

- **Flujo D8** abre con el panel de ajustes visible, flechas con longitud del **130 %** y velocidad de **0,13×** en IC-5.2 y SNZI. **Pausar** se muestra en rojo y a la altura de los controles de avance y retroceso. **Restablecer**, **Descargar vídeo** y **Cerrar** son más compactos.

## HidroCAUMAX 1.0.57

- **Flujo D8** comienza en vista 2D con flechas, densidad del **100 %**, tamaño del **130 %**, contorno y velocidad de **0,023×**. Una flecha amarilla de tamaño doble sigue el recorrido D8 más largo hasta el cierre en IC-5.2 y SNZI.

## HidroCAUMAX 1.0.56

- **Ayuda** reúne **Manual de Usuario** y **Acerca de HidroCAUMAX**. La ficha muestra el nombre del complemento, la versión instalada, la versión estable publicada en GitHub y los datos de QGIS Complementos.
- El editor de **P₀** y **Pd-T** tiene una tabla y una ventana más compactas. Abre con el cursor de selección en el mapa y permite deshacer todos los cambios de la sesión en IC-5.2 y SNZI.
- Los botones de recorte, rampa y edición de **Pd-T** ocupan menos ancho. **Editar ráster** se sitúa junto a **Buffer**.

## HidroCAUMAX 1.0.55

- **Flujo D8** ofrece un deslizador de velocidad de **0,01× a 4×**, pausa, salto al inicio o al final y pasos de un fotograma. En IC-5.2 y SNZI añade zoom, encuadre y un color que se intensifica con el aporte acumulado. **Descargar vídeo** guarda la vista y los ajustes de la animación en AVI.

## HidroCAUMAX 1.0.54

- **Flujo D8** dedica más tiempo al comienzo y a las vertientes, con aportes simultáneos de las celdas hacia el cierre. En IC-5.2 y SNZI se puede elegir entre ajustes automáticos o manuales de densidad, longitud, grosor, opacidad, formato y ralentización inicial. La reproducción llega a **0,05×** y **Guardar vídeo** conserva el ritmo elegido.

## HidroCAUMAX 1.0.53

- Los formularios de CAUMAX original para consultar caudales máximos, interpolar cuantiles, calcular con el Método Racional y configurar capas se pueden ajustar arrastrando desde sus cuatro lados y sus cuatro esquinas. Los botones se ajustan a la altura de su texto e icono.

## HidroCAUMAX 1.0.52

- **Flujo D8** reproduce el drenaje hacia el cierre en los diálogos IC-5.2 y SNZI. Una cota seleccionada en la curva hipsométrica limita las celdas que aportan. La animación incluye flechas, rampas de color, vista en relieve, ajuste de velocidad y exportación a vídeo AVI.
- La capa cian **Curso principal total (L)** se dibuja en QGIS con el 10 % del grosor anterior.

## HidroCAUMAX 1.0.51

- En IC-5.2 y SNZI, los recortes de **P₀** y **Pd-T** del MDT de **500 × 500 m** tienen una franja de **1.000 m** y la casilla **Buffer** aparece desmarcada por defecto. Con los MDT de **25 × 25 m** y **5 × 5 m**, la franja es de **500 m** y la casilla aparece marcada por defecto. La casilla solo controla la visibilidad en QGIS. El GeoTIFF exportado conserva la franja completa.

## HidroCAUMAX 1.0.50

- El perfil mantiene **Exportar XLS** alineado con **L10-85** y **Pendiente** también en ventanas estrechas de Linux. Esta versión reúne los cambios de edición de ráster y gráficos para distribuirlos mediante **Actualizar** en QGIS.
- Los nuevos recortes de **P₀** y **Pd-T** del MDT de **500 × 500 m** incluyen una franja de **1.000 m** en IC-5.2 y SNZI. La casilla **Buffer** controla su visibilidad y los estadísticos se calculan dentro de la divisoria.

## HidroCAUMAX 1.0.49

- En **IC-5.2** y **SNZI**, **Exportar XLS** comparte fila con las casillas de la curva hipsométrica y del perfil longitudinal.
- El editor de **P₀** y **Pd-T** aplica valores fijos, sumas, factores, porcentajes, percentiles 10, 50 y 90 y la media a una o varias celdas. Los valores de referencia proceden de las celdas válidas dentro de la divisoria y fuera de la selección.

## HidroCAUMAX 1.0.48

- En **IC-5.2** y **SNZI**, los recortes de **P₀** y **Pd-T** calculados con el MDT de **500 × 500 m** incluyen una franja de **500 m** alrededor de la divisoria. La casilla **Buffer**, junto a cada botón de exportación, muestra u oculta la franja en QGIS. El GeoTIFF conserva la cobertura completa. Los estadísticos se calculan sobre la superficie de la cuenca.

## HidroCAUMAX 1.0.47

- El perfil de IC-5.2 y SNCZI mantiene el abscisado de **L**. **L10-85** añade el tramo verde con círculos amarillos en los extremos. La cabecera muestra las longitudes o las pendientes medias activas.
- **Exportar XLS** guarda la curva hipsométrica, el perfil o el par Pd–T / T–Pd como un libro con gráficos vinculados a sus datos. El formato predeterminado es **.xlsx**. El formato clásico **.xls** está disponible con un conversor compatible.

## HidroCAUMAX 1.0.46

- **Editar ráster** enlaza la selección en el mapa y la tabla para los recortes de **P₀** y **Pd-T** en IC-5.2 y SNCZI. Puedes seleccionar con un clic, añadir o quitar celdas con **Ctrl+clic** y arrastrar para seleccionar una zona rectangular.
- Un clic derecho sobre una celda válida seleccionada permite editar la selección. El doble clic edita una sola celda. **Guardar copia y recalcular** guarda un GeoTIFF independiente. **Cancelar** conserva el último estado guardado y las celdas NoData quedan fuera de la edición.

## HidroCAUMAX 1.0.45

- **SNCZI - Análisis Cuenca** incorpora la misma tabla de morfología, incluidas las pendientes medias **J** y **J10-85**, y el perfil longitudinal interactivo de altitud y pendiente.
- SNCZI incorpora recortes de **P₀** y **Pd-T** con rampas de color, exportación y edición en copia. Las copias editadas se recuperan al reabrir la consulta guardada. Se conservan los valores Qci y los rásteres oficiales.

## HidroCAUMAX 1.0.44

- Al estrechar la ventana de **IC-5.2 Análisis Cuenca**, los controles se redistribuyen, se reducen los espacios y la tabla y las gráficas se ajustan al ancho disponible.
- En el perfil longitudinal, las casillas quedan en la zona blanca del gráfico, los títulos se acercan a los ejes y el abscisado y la altitud usan marcas enteras. El tramo **L10-85** conserva la escala vertical de **L**. Al activar **Pendiente** se selecciona **L**.
- Las gráficas **Pd vs. T** y **T vs. Pd** permanecen una al lado de la otra y ajustan sus dimensiones y el tamaño del texto al ancho de la ventana.

## HidroCAUMAX 1.0.43

- En el Método Racional, **Mejorar resolución MDT** abre el panel para **Generar capas D8**. Configura el MDT y las direcciones Esri-D8 exportadas en **Configurar capas de cálculo**. Desde CAUMAX, ejecuta **Calcular variables intermedias** y después **Calcular**.
- Debajo de la curva hipsométrica, el **Perfil Longitudinal Curso Principal** muestra altitud o pendiente por celda para L y L10–85, con selección enlazada entre gráfico y mapa. La tabla incluye **J** y **J10–85** en m/m.
- **Calcular Q vs. T** tiene fondo azul oscuro y mantiene visible la cuenca de resolución mejorada. QGIS muestra el último recorte P₀ y el último Pd-T fuera de **CAUMAX_CAPAS**.

## HidroCAUMAX 1.0.42

- En el Método Racional de 25 m, el ajuste al cauce D8 propone un cierre compatible con la cuenca de referencia. Se puede arrastrar la cruz azul y confirmar la propuesta en **Aplicar cierre**.
- La barra GEA coloca arriba **Guardar Cierre**, **Guardar Divisoria**, **Guardar IC-5.2** y **Limpiar capas**. Abajo quedan **Calcular Q vs. T**, **IC-5.2 Análisis Cuenca** y **Mejorar resolución MDT**.
- La ventana de cuenca del Método Racional se redimensiona desde los bordes y las esquinas. **Ver malla** controla la trama y **Aplicar MDT y D8 a CAUMAX** configura la pareja de 25 o 5 m para el siguiente cálculo manual.
- Los recortes de P₀ y Pd-T se editan en copias y se cargan fuera de `CAUMAX_CAPAS`. QGIS y el PDF comparten la escala en milímetros. El intervalo fijo opcional se guarda con la consulta y las celdas NoData aparecen tramadas en el PDF.


## HidroCAUMAX 1.0.38 (29-11-2026)

- Nueva carpeta definitiva `C:\HidroCAUMAX\IC-5.2 Aplicaciones`: el instalador renombra `Proyectos` si es seguro, y QGIS migra las carpetas existentes sin sobrescribir datos ni seguir enlaces.
- En el Método Racional, **«Guardar Aplicación»** sugiere `IC-5.2 Método Racional_X347325_Y4682200.json` para ese cierre, con coordenadas X/Y dinámicas; «Abrir Consulta» busca en esa misma carpeta.
- Los resultados SNCZI mantienen `ConsultaMapasMaximos`, sin mezcla con las aplicaciones IC-5.2.
- Regresiones PyQGIS y prueba del instalador Windows con una aplicación antigua conservada tras la actualización y desinstalación.

## HidroCAUMAX 1.0.37 (29-11-2026)

- En el Método Racional, **«Guardar Aplicación»** propone el nombre `IC-5.2 Método Racional_X…_Y….json` con las coordenadas calculadas, en `C:\HidroCAUMAX\IC-5.2 Aplicaciones`.
- El directorio anterior `C:\HidroCAUMAX\Proyectos` se renombra o migra de forma verificada, sin sobrescribir archivos existentes; si hay conflictos, se conservan ambos y se notifica.
- «Abrir Consulta» del Método Racional utiliza el nuevo directorio; el guardado y la apertura de consultas SNZI permanecen en `ConsultaMapasMaximos`.



- Los **seis botones azules GEA** del Método Racional y el botón rojo de limpieza se compactan en altura; iconos de 18 px, relleno 2 × 6 px y separación vertical de 3 px. Mantienen los textos completos y las mismas dos filas de acciones.
- «Guardar Cierre» propone por defecto `IC-5.2 Método Racional_Cierre_CursoPrincipal_X347325_Y4682200.shp` para ese punto de cálculo, **con las coordenadas del cierre realmente seleccionado**, redondeadas al metro.
- Las exportaciones manuales de **Guardar Cierre** y **Guardar Divisoria** se conservan únicamente en disco, sin añadir capas al proyecto QGIS. Las fuentes y capas D8 de trabajo permanecen independientes.
- En Método Racional, **Exportar P₀** propone `C:\\HidroCAUMAX\\PoRecortes\\IC-5.2 Método Racional_Umbral Po_X347325_Y4682200.tif`; **Exportar Pd-T CEDEX** propone `C:\\HidroCAUMAX\\PdRecortes\\IC-5.2 Método Racional_Pd-T_X347325_Y4682200IC.tif`. Ambos usan el cierre real y conservan la opción de editar el nombre.
- Las celdas resaltadas por la curva hipsométrica son marrones; la transparencia aumenta hacia la derecha hasta el 100 %. Se conserva la opacidad guardada en las consultas anteriores.
- La selección de la rampa P₀/Pd sigue vinculada al recorte visible en QGIS incluso después de exportar una copia permanente.
- Las pruebas PyQGIS comprueban que los botones no truncan el texto y que el nombre de archivo varía con las coordenadas.

Véase [verificación v1.0.37](docs/verification-1.0.37.md).

## HidroCAUMAX 1.0.36 (29-11-2026)

- Los **dos archivos P₀ de referencia** (GeoTIFF y `.tif.aux.xml`) se copian directamente durante la instalación a `C:\\HidroCAUMAX\\ResolucionMejorada`, sin iniciar QGIS y sin sobrescribir archivos existentes.
- El instalador usa automáticamente el perfil `default`, sin cuadro de selección, y prepara las cinco carpetas externas de resultados.
- Rampa P₀ mucho más gradual: 129 tonos interpolados y contraste adaptado automáticamente a los percentiles 2–98 de los píxeles válidos; leyenda continua en mm. No se altera el ráster ni se inventan diferencias.
- Botones del diálogo SNZI ligeramente más compactos, con iconos y textos completos.
- **Migración previa**: antes de actualizar versiones antiguas que guardaban datos en el perfil, ejecutar el migrador verificado; nunca borrar los originales antes de comprobar vínculos.

Véase [verificación v1.0.36](docs/verification-1.0.36.md).

## HidroCAUMAX 1.0.35 (29-11-2026)

- Acceso «Generar capas D8» en el diálogo «SNZI-Análisis Cuenca» sobre la red violeta (>50 km²), usando la resolución MDT seleccionada sin selector redundante.
- Iconos definitivos de seis botones del Método Racional, «Abrir proyecto», selección de celdas bajo una cota hipsométrica y regulador de opacidad, perfil Qci-n frente al abscisado.
- Los resultados se almacenan en C:\\HidroCAUMAX en Windows tras ejecutar la migración previa no destructiva; se mantienen los nombres de carpetas y el TIFF P₀ original incluido.
- Verificación de sintaxis e integridad y pruebas de regresión automáticas. **Pendiente** la prueba real de procesamiento con CAUMAX/QGIS en Windows; no se presenta como versión estable validada.

Véase [verificación v1.0.35](docs/verification-1.0.35.md).

Complemento para **QGIS 3** que amplía **CAUMAX 3.0** con delimitación y análisis de cuencas, selección de MDT, morfología, curva hipsométrica, umbral de escorrentía P₀, precipitación diaria máxima Pd y consultas de cuantiles. En QGIS aparece como **HidroCAUMAX v.1.0** y la revisión técnica del paquete es **1.0.281**.

**Cuenca hidrográfica** admite las capas configuradas manualmente en CAUMAX, incluidas las de 25 m. MDT y direcciones pueden tener distinta extensión si comparten origen, resolución y CRS y cubren toda la cuenca. Se conservan la máscara, divisoria, área y caudal nativos, sin remuestrear ni modificar los archivos. La divisoria de 25 m de la última consulta sustituye a la anterior en QGIS. Véase la [verificación de 1.0.16](docs/verification-1.0.16.md).

## Novedades 1.0.35 (29 de noviembre de 2026)

La consulta SNZI >50 km² presenta **«SNZI-Análisis Cuenca»**, generación D8 vinculada a la resolución MDT del diálogo principal, rampas de P₀ y Pd y gráficos longitudinales compactos que solo muestran caudales oficiales en celdas con datos válidos. Los iconos de recorte/exportación Pd corresponden a los modelos elegidos (2/3/2). **«Guardar consulta Caudales SNZI»** y **«Informe (PDF)»** conservan tablas, gráficos, datos P₀/Pd, mapas de recortes y productos D8; el botón Ayuda incluye un manual actualizado de 17 páginas.

**Migración previa imprescindible para instalaciones antiguas que conservan resultados dentro del complemento:** antes de instalar 1.0.35, guarda una copia de seguridad y ejecuta [el migrador no destructivo](scripts/HidroCAUMAX_migracion_PREVIA_a_v1_0_34.py) desde la consola Python de QGIS. Verifica el informe generado y las referencias de los proyectos. Los resultados nuevos se guardan bajo `C:\\HidroCAUMAX`; el código sigue instalado en el perfil habitual de QGIS.

La verificación estática y las pruebas automáticas de PyQGIS no sustituyen la comprobación hidrológica final en QGIS/Windows con proyectos y rásteres CAUMAX reales. Véase [verificación de v1.0.35](docs/verification-1.0.35.md).

## Identificación en el administrador de complementos QGIS (1.0.30, histórico)

**Ficha de QGIS (v1.0.30):** descripción «Herramienta complementaria del plugin oficial CAUMAX v3.0: Consulta de Mapas de Caudales Máximos en régimen Natural (Qci-n) del SNZI. Aplicación del Método Racional Modificado IC-5.2.»; categoría solicitada «Caudales máximos - CAUMAX» en el repositorio propio; autor «JM Diez-Hernández (jmdiez@uva.es)». QGIS solo documenta categorías predefinidas, por lo que la categoría personalizada puede no mostrarse en todas las instalaciones.


## Icono en el administrador de complementos QGIS (1.0.30)

El icono oficial de HidroCAUMAX es el mismo **PNG azul de relieve, caudal e hidrograma** utilizado por la barra de herramientas (`assets/hidrocaumax.png`). El complemento instalado lo declara en `metadata.txt` y el repositorio de QGIS utiliza la misma imagen, enlazada a la etiqueta pública de esta versión. Tras instalar el ZIP y reiniciar QGIS, aparecerá junto a HidroCAUMAX en la lista de complementos.


## Selección interactiva y gráficos vinculados (1.0.30)

- **Nueva selección**: botón azul de mapa y renovación que invoca `Seleccionar en mapa` de CAUMAX; espera a que el cálculo nativo del caudal sea válido antes de reemplazar automáticamente la cuenca anterior. Una selección no válida conserva el análisis anterior.
- **Ajuste Punto de Cierre** (marcador con flechas) y **Borrar Delineado** (cuenca con goma) conservan sus acciones originales; los tres botones tienen dimensiones uniformes y se adaptan a la anchura del diálogo.
- Gráficas **Qci–T / T–Qci** y **Pd–T / T–Pd** reducidas al 90 % de su altura anterior: un clic sobre la línea marca en ambos gráficos el mismo par de período y caudal/precipitación y muestra sus valores.
- Guardar/Abrir Consulta e Informe PDF proponen las carpetas del perfil activo de QGIS con el nombre uniforme **(Qci-n)**.

## Cuenca completa portable, nuevos botones y cierres con SHP (1.0.30)

En el diálogo principal del Método racional, los botones **Guardar Divisoria**, **Descripción cuenca** y **Mejorar resolución** identifican sus funciones sin ambigüedad. La fila GEA incorpora **Guardar Cierre**, que exporta el punto picado en SHP con un círculo amarillo, y **Guardar CUENCA**, que prepara un archivo portable `.hidrocuenca` con capas propias cargadas en QGIS, sus estilos y visibilidad, ficheros de `ResolucionMejorada`, los puntos de consulta de capas y Método racional, parámetros racionales y documentos de descripción disponibles. **Abrir cuenca** reconoce ese formato y conserva la compatibilidad con `.caumax.json`. El archivo completo se conserva cuando se ejecuta «Limpiar capas».

En **Descripción cuenca**, el antiguo botón «Exportar shape» se denomina **Exportar Cuenca** y conserva el contorno poligonal. A su izquierda aparece **Exportar Cierre**: utiliza las coordenadas exactas de la **cruz azul** (cierre calculado) y crea un SHP de punto que se incorpora a QGIS con un círculo **verde intenso de 5 mm** y contorno oscuro. Incluye un estilo `.qml` adjunto para conservar su aspecto al volver a abrirlo. Es distinto del **marcador amarillo** del punto seleccionado durante la generación D8. Al publicar la red D8 se crea automáticamente su propio SHP de cierre amarillo como primera capa del grupo y no se altera el MDT original.

## Simbología oficial de «Red > 50 km²» (1.0.25)

La categoría **sup=2 («Red > 50 km²»)** de la capa CAUMAX **«Red 10 km²»** utiliza violeta-rosa vivo `#E000D4` y un ancho de **0,75 mm**, el 150 % de los 0,50 mm originales en el archivo QML de CAUMAX. El estilo no altera la categoría **10–50 km²**, los atributos ni los datos fuente. Se aplica al cargar el proyecto y se restaura automáticamente cuando CAUMAX restablece el renderizador categorizado. Se conserva compatibilidad con capas independientes heredadas. La validación en PyQGIS cubre las categorías reales y la ausencia de incrementos acumulativos del grosor.

## Conservación de grupos Esri-D8 y limpieza completa (1.0.24)

Al generar correctamente las capas D8 de 25 o 5 m, el grupo «HidroCAUMAX · Drenaje Esri-D8» queda cargado y la red de drenaje cian puede utilizarse como referencia en una nueva ejecución del Método racional. El grupo, el MDT y el D8 permanecen en QGIS al cambiar de cierre, volver a calcular y cerrar o reabrir el panel. Las limpiezas automáticas no lo eliminan; «Limpiar capas» y el borrado manual sí pueden retirarlo. Al terminar otra generación D8 se conserva la última y se retira la anterior. Los grupos «HidroCAUMAX · Curso principal» anteriores se eliminan al publicar D8, sin borrar las fuentes ráster compartidas. Se identifican grupos D8 completos de proyectos anteriores al abrirlos. «Limpiar capas» retira resultados de QGIS y conserva todos sus archivos, incluidos los auxiliares, respaldos y cachés.

## Coherencia del Método racional con MDT/ESRI-D8 (1.0.23)

Se exige coherencia EPSG:25830 entre el cierre nativo, el MDT, las direcciones ESRI-D8 y las fuentes climáticas. Los clics en lienzos QGIS con otro CRS se transforman a UTM 30N antes de calcular y conservan la precisión del cierre. Se contrastan las rutas de cálculo de CAUMAX con los productos reales visibles en QGIS; cuando exista una pareja válida distinta, puede recuperarse con consentimiento, conservando el punto y las restantes capas. La verificación automatizada incluye el calculador original de referencia y las pruebas de exportación, QGIS y actualizaciones.

En **Método racional → Generación de capas resolución mejorada**, el selector incluye **500 × 500 m · original CAUMAX** como referencia informativa, junto a los MDT mejorados de 25 y 5 m. Al seleccionar 500 m se muestra en QGIS la cuenca básica y al elegir una resolución fina se vuelve a delinear automáticamente con su MDT y D8. El ajuste del cierre es opcional; el suavizado original/suavizado y el grado se encuentran en la misma sección. El recuadro GEA inferior contiene Calcular, Guardar cuenca…, Cuenca hidrográfica, Generar capas resolución mejorada y Limpiar capas. La columna Interpretación se completa automáticamente con criterios documentados al terminar el cálculo, sin botón IA ni conexión a un proveedor de texto.

El **Calcular original** conserva su formato y obtiene únicamente el caudal individual. El nuevo **Calcular con GEA** abre la tabla de periodos de retorno y caudales, con valores centrados, caudales con dos decimales y gráfico alineado. Las consultas T→Q y Q→T son automáticas; **Permitir extrapolación** está desmarcado por defecto y solo habilita la prolongación de T→Q, identificada en pantalla. La altura de Método racional se ajusta al contenido y su anchura mínima permite los cinco botones; las nuevas leyendas de capas de resolución mejorada aparecen plegadas. Véase la [verificación de 1.0.8](docs/verification-1.0.8.md).

El diálogo integra los estadísticos de cuenca y recalcula los resultados al cambiar la resolución del MDT o el grado de suavizado. Conserva el punto original consultado y los caudales oficiales de CAUMAX: cambiar el MDT modifica la delimitación y los parámetros de la cuenca, sin inventar nuevos caudales de avenida.

## Interpretación automática (1.0.11)

Las 19 filas se interpretan al finalizar el cálculo o al recuperar un proyecto guardado. Tabla y PDF comparten los mismos criterios y se actualizan al cambiar cuenca, cierre, resolución o superficie suavizada. Se han retirado los dos botones Análisis IA y su consulta externa.

Las clases de compacidad, elongación de cauce y distribución hipsométrica se basan en el tema docente **Cuenca Hidrográfica, revisión 21SEP**, facilitado por el usuario. La aplicación identifica los intervalos y su procedencia, conserva las fórmulas existentes y trata expresamente las diferencias Re(Lb)/Re(L), los huecos de Melton y la dependencia del TRI respecto a la resolución. Los criterios completos están en [interpretation-criteria.md](docs/interpretation-criteria.md). El documento docente no se redistribuye.

## Método racional con capas MDT y ESRI-D8 propias (1.0.22)

Antes de «Calcular variables intermedias», HidroCAUMAX verifica los archivos activos **MDT y D8 ESRI** cuando la resolución configurada es **25 × 25 m** o **5 × 5 m**, incluso si se encuentran en la carpeta `ResolucionMejorada`: cobertura del punto seleccionado, identidad de malla, CRS EPSG:25830, valores NoData y códigos de direcciones válidos. Si el D8 contiene códigos TauDEM sin convertir o asigna flujo donde el MDT es NoData, se muestra un error explicativo, nunca un resultado ficticio. Se aceptan dimensiones diferentes únicamente si ambas mallas tienen el mismo origen, tamaño de celda y CRS y cubren el cierre; la cuenca completa se valida posteriormente.

El programa **reconstruye el calculador de CAUMAX** al cambiar el MDT, D8, P₀, I1/Id o las precipitaciones de su configuración racional, evitando reutilizar matrices antiguas. Si QGIS mantiene una capa ráster obsoleta en memoria, la lectura de la cota para el punto exacto previamente verificado puede realizarse desde GDAL, mediante una adaptación local y reversible del diálogo. No se altera CAUMAX original, ni sus rutas guardadas, ni el punto de cierre.

Los rásteres exportados pertenecen a una zona concreta: si el punto está **fuera de su extensión o en una celda NoData**, no existe un cálculo hidrológicamente válido. El mensaje detalla el punto y la cobertura del TIFF; en ese caso debe elegirse un punto dentro de la malla o generar nuevas capas para esa zona. Los datos de **Mapa de caudales máximos** continúan totalmente independientes y siempre utilizan las fuentes originales de CAUMAX.

## Red > 50 km² rosa y divisoria única de 500 m (1.0.21)

**Red > 50 km²** se representa en **rosa-violeta `#FF1493`, con grosor de 1,30 mm** en QGIS. El estilo se aplica inmediatamente al cargar la capa y vuelve a aplicarse si QGIS o CAUMAX reemplazan su simbología sin retirar el indicador previo de estilo. No se cambia la geometría ni el nombre o la simbología de otras redes.

En el proyecto se conserva únicamente la divisoria vigente de **500 × 500 m** y la última de **25 × 25 m** y **5 × 5 m**, una consulta por resolución. Al sustituir una divisoria gestionada se retira de QGIS su capa antigua y se intenta eliminar exclusivamente el GeoPackage antiguo del almacenamiento privado de HidroCAUMAX, siempre que no lo use otra capa y no esté bloqueado por Windows. Los archivos ajenos, exportaciones manuales, divisorias en edición y bases de datos originales de CAUMAX quedan protegidos.

## Independencia entre consulta de caudales máximos y Método racional (1.0.20)

**Mapa de caudales máximos / Consulta de capas de caudales máximos** utiliza **siempre** los rásteres originales de CAUMAX para la delimitación de «Cuenca hidrográfica» y sus fuentes oficiales de P₀ y precipitación. El cálculo obtiene esas rutas de `caumax.layers._defaultLayerPaths`, nunca de las rutas activas configuradas por el usuario en «Método Racional → Configurar capas de cálculo». Esto incluye el caso en el que las capas racionales personalizadas de **25 × 25 m o 5 × 5 m** cubran el punto de consulta: no se reutilizan en Mapa de caudales máximos. Si falta la pareja nativa o no cubre el punto, se muestra un error explícito, sin mezclar con datos racionales.

**Método racional** mantiene las rutas personalizadas, con sus validaciones de malla ESRI-D8 y parámetros propios. La consulta de caudales máximos conserva X, Y, periodo T y caudal Q de CAUMAX y no sobrescribe los parámetros configurados en ningún momento. La representación rosa anterior de «Red > 50 km²» continúa sin cambios.

## Recuperación de «Cuenca hidrográfica» y resolución MDT (1.0.19)

La consulta de **Mapa de caudales máximos** mantiene el punto y el caudal originales de CAUMAX. Si se han configurado MDT y direcciones D8 personales de **25 × 25 m** o **5 × 5 m** para el método racional y esos recortes no cubren el punto de la consulta de caudales máximos, HidroCAUMAX recupera exclusivamente para ese cálculo las **rutas de MDT y D8 originales (500 m) expuestas por CAUMAX**, previa comprobación de extensión, malla, CRS y valores válidos. Nunca modifica la selección guardada, ni mueve el cierre, ni inventa caudales. Si los archivos nativos tampoco sirven, informa del error de forma explícita.

Los controles **500, 25 y 5 m de Resolución MDT** se muestran desde que se abre «Cuenca hidrográfica», aunque estén provisionalmente deshabilitados hasta validar la cuenca de referencia. Un fallo inicial ya no deja la cabecera indefinidamente en «calculando». Tras completar el análisis, el control recupera sus opciones disponibles y permite volver a delinear con resoluciones finas. Un cambio posterior de rutas configuradas se detecta sin sondear continuamente los rásteres de caudales.

Se mantienen los resultados D8 ESRI, el grosor rosa de 1,30 mm de **Red > 50 km²** y la configuración original de CAUMAX.

## Correcciones de resolución mejorada (1.0.17)

La exportación del ráster de direcciones ESRI D8 valida los códigos sobre la máscara nativa del MDT y comprueba que el GeoTIFF efectivamente guardado puede abrirse. La carpeta predeterminada de exportación sigue siendo `caumax_consulta/ResolucionMejorada`.

En QGIS se conserva la última divisoria **25 × 25 m** y la última **5 × 5 m**, sin duplicados previos. Solo queda un grupo **Drenaje Esri-D8**, asociado al tamaño seleccionado en **Resolución MDT**. Los resultados temporales gestionados antiguos se eliminan cuando se puede demostrar que no están en uso, preservando los archivos exportados manualmente y los datos oficiales. **Cerrar** no borra divisorias; **Limpiar capas** ejecuta directamente la limpieza sin confirmación ni avisos modales posteriores por archivos bloqueados.

## ResolucionMejorada y configuración nativa (1.0.15)

No se crea ni se carga el grupo **HidroCAUMAX · MDT 500 × 500 m · Relieve**. Los grupos antiguos gestionados se retiran al activar el plugin o abrir un proyecto, conservando los archivos y el MDT original de CAUMAX.

La instalación contiene únicamente dos archivos en `ResolucionMejorada`: `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif` y `Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml`. El arranque no recupera resultados antiguos ni crea índices de exportación. Esta carpeta sigue siendo el destino inicial de las exportaciones de MDT, direcciones ESRI D8 y red del método racional; se puede elegir otro destino.

**Configurar capas de cálculo** conserva el funcionamiento original de CAUMAX. HidroCAUMAX no sustituye el MDT, las direcciones de flujo, P0, precipitaciones, factor de torrencialidad ni cuenca mínima. Se mantienen las selecciones guardadas y la edición manual. **Valores por defecto** restaura las rutas nativas y la cuenca mínima original de **10 km²**. **Aceptar** guarda esa selección; **Cancelar** conserva la configuración anterior. Si se había aceptado una pareja mejorada anteriormente, se puede volver a la original con **Valores por defecto → Aceptar**.

Abrir **Generar capas resolución mejorada** ya no carga automáticamente los archivos de `ResolucionMejorada` ni crea **HidroCAUMAX mejoradas**. Al actualizar o abrir un proyecto se retira ese antiguo grupo gestionado, conservando todos sus archivos y cualquier capa ajena añadida por el usuario. La carpeta sigue siendo el destino predeterminado de exportación; P0 continúa disponible en las referencias y para selección manual.

Al terminar **Generar capas D8**, el grupo **HidroCAUMAX · Drenaje Esri-D8** queda abierto y sus cuatro leyendas plegadas: **Red de drenaje Esri-D8** y **Relieve sombreado MDT** visibles; **Dirección de flujo D8** y **MDT** desactivados. **Mostrar red** sigue controlando la red. Una nueva generación recupera esta presentación. Las divisorias del mismo punto y resolución se reutilizan aunque cambie la ruta temporal del MDT. Para **25 × 25 m** solo queda cargada la divisoria de la última consulta: al cambiar el punto o el cierre se retira la anterior de QGIS, conservando sus GeoPackages. La variante suavizada, si se solicita, pertenece a esa misma consulta. Al abrir proyectos se retiran los resultados antiguos gestionados; se conservan las capas ajenas y las que están en edición.

**Limpiar capas**, con icono E3 y fondo rojo claro, está en el extremo derecho del recuadro GEA y también a la derecha de **Ajustar punto de cierre** en la ventana D8. Los accesos GEA, D8 y de la barra ejecutan la misma limpieza directamente, sin confirmación. Se retiran de QGIS los resultados y referencias de HidroCAUMAX. Se conservan todos los archivos generados, estén en la carpeta de resultados o en otra ubicación.

La barra muestra icono y texto: **HidroCAUMAX · Capas · Abrir cuenca · Limpiar capas · Actualizar**. El icono C1 de capas queda inmediatamente a la derecha del logo.

El **Calcular** del recuadro GEA introduce primero el **valor medio regional del coeficiente corrector de P0** obtenido de las mismas fuentes y del mismo punto que la ventana nativa de valores recomendados. Después ejecuta el cálculo nativo y abre la tabla y el gráfico. Si no se encuentra un valor válido se informa y no se calcula con un valor inventado. El Calcular original conserva su comportamiento. Los números de la ventana **Valores recomendados** se presentan con coma decimal.

Las exportaciones pueden conservar una copia fuera de la instalación, en `HidroCAUMAX/ResolucionMejorada` dentro del perfil QGIS. **No se restauran automáticamente al abrir QGIS o activar el plugin.** Los resultados que ya están en la carpeta no se borran al arrancar. El botón Actualizar conserva los archivos ajenos al paquete; al sustituir la carpeta completa mediante ZIP o EXE, las copias antiguas quedan separadas y su recuperación es manual. El acceso compatible `data/Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif` se mantiene fuera de ResolucionMejorada para proyectos existentes.

## Barra de herramientas HidroCAUMAX

La barra y las herramientas se activan automáticamente al cargar el complemento y al iniciar QGIS con HidroCAUMAX habilitado. De izquierda a derecha: **HidroCAUMAX v.1.0** (logo elegido), **Capas** (icono C1 de capas GIS), **Abrir cuenca**, **Limpiar capas** (icono E3 de capas y escoba) , **Actualizar** y **Ayuda**. Pulsar el logo restaura las herramientas y no las desactiva. Comparte las acciones del menú Complementos; puede moverse u ocultarse durante la sesión y se retira al deshabilitar el complemento en el gestor.

**Limpiar capas** retira del proyecto los resultados y las referencias de HidroCAUMAX, incluido el grupo **HidroCAUMAX · Capas de referencia** y Google Satellite. Cancela las cargas pendientes para evitar que reaparezcan. La barra y los botones GEA/D8 conservan todos los archivos generados, exportaciones, respaldos y cachés. Los archivos de referencia, incluido P0, se conservan siempre. Las capas ajenas y los grupos que las contienen se mantienen. El inicio de otra consulta de cuenca conserva las referencias.

El comando nativo **Cargar capas CAUMAX** encuadra la península ibérica y Baleares con un margen, adaptándose al tamaño del mapa y a su sistema de referencia. El encuadre no se impone al abrir un proyecto existente ni al navegar después.

En **Método racional**, el recuadro inferior contiene un único logo GEA, cuatro botones azules y Limpiar capas en rojo claro al extremo derecho. El Calcular original permanece en la fila superior y sigue calculando únicamente el caudal individual. Véase la [verificación de 1.0.9](docs/verification-1.0.9.md).


AEMET · precipitación (inventario histórico), Tramos de ríos · Pfafstetter y Corine Land Cover son capas directas del grupo general, sin un subgrupo intermedio. Los cuatro subgrupos restantes son Extensión zonas inundables, Peligrosidad de inundación · SNCZI, Caracterización agroclimática e IGME.

**Factor R · Erosividad de la lluvia · INES** ocupa el último lugar del grupo de referencia, también cuando se añaden referencias locales opcionales. Se carga con **Capas** y conserva los valores numéricos del servicio oficial; su rampa es **cpt-city `ncl/precip2_17lev`**, compartida con los recortes y sus estilos exportados en IC-5.2 y SNCZI. El cálculo de R de cada cuenca utiliza una descarga local de la ventana necesaria y funciona independientemente de que la referencia esté visible.

## Requisitos

- **QGIS 3.34 a 3.x**, con Python, Qt 5, GDAL y NumPy de su distribución. El código incluye pruebas automatizadas para QGIS; los ensayos con QGIS 3.40.6/GDAL 3.10.3 y los ensayos históricos con Windows corresponden a entregas previas. La nueva entrega requiere comprobarse en sus propios entornos y con los MDT del proyecto.
- **CAUMAX 3.0**, instalado y activo en el mismo perfil de QGIS. Descarga el [ZIP del CEDEX](https://ceh.cedex.es/caumax/caumax_v30.zip) si te falta e instálalo desde **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP**.
- **CAUMAX es el único complemento previo.** El delineado y el tratamiento espacial utilizan las bibliotecas incluidas con QGIS. No se usan Processing, SAGA, Whitebox ni proveedores de terceros. Si GRASS ya está incluido en la instalación de QGIS se puede utilizar directamente; en Windows de 64 bits, cuando falta, se usa automáticamente el TauDEM integrado.
- Conexión a los servicios oficiales IGN/CNIG para descargar MDT mejorados. Las fuentes conservan sus condiciones de disponibilidad y uso.
- La interpretación morfológica funciona localmente y sin conexión. No necesita claves, cuentas ni servicios de IA.
- En **Windows de 64 bits**, TauDEM 5.5.0, MPI y sus bibliotecas y datos de GDAL/PROJ están incluidos en el ZIP y se preparan automáticamente. Se reutilizan las bibliotecas de ejecución de C++ de QGIS/Windows. En Linux y macOS se utilizan los motores GRASS o TauDEM/MPI disponibles en esa instalación.

La versión v1.0.281 se distribuye en el canal **estable** (`experimental=False`). El código contiene controles de cobertura, NoData y errores. Sus resultados deben revisarse con las fuentes y la resolución de cada proyecto.

## Instalación

**Cambio de numeración anterior:** v1.0 reinició la serie pública desde 1.2.13. Los usuarios que aún tengan 1.2.13 deben instalar manualmente el ZIP de la serie 1.0.x; quienes ya tengan 1.0.0 podrán actualizar a 1.0.5 y posteriores desde el gestor de QGIS, con este repositorio habilitado.


Si ya usas HidroCAUMAX, pulsa **Actualizar** en su barra de herramientas de QGIS. El complemento oficial CAUMAX se instala y administra por separado.

Descargas de la versión **v1.0.281**:

- [Instalador de Windows con desinstalador](https://github.com/jmdiez2026/HidroCAUMAX/releases/download/v1.0.281/HidroCAUMAX_v1_0_281_Setup.exe).
- [ZIP instalable desde QGIS](https://github.com/jmdiez2026/HidroCAUMAX/releases/download/v1.0.281/HidroCAUMAX_v1_0_281.zip).

**Instalación y desinstalación en Windows**

1. Cierra QGIS y ejecuta el instalador EXE. El asistente usa el perfil `default` de QGIS 3 de tu usuario. Si ya hay una instalación de HidroCAUMAX, guarda una copia anterior.
2. Abre QGIS y comprueba en **Complementos → Administrar e instalar complementos → Instalados** que estén activos **HidroCAUMAX** y el complemento oficial **CAUMAX 3.0**, que se instala por separado.
3. Para quitar HidroCAUMAX, cierra QGIS y entra en **Configuración de Windows → Aplicaciones → Aplicaciones instaladas**. Busca **HidroCAUMAX 1.0 · QGIS 3 · default** y elige **Desinstalar**. Se conservan los proyectos y resultados de `C:\HidroCAUMAX`, las copias anteriores y el complemento oficial CAUMAX.

**Instalación mediante ZIP en Windows, Linux y macOS**

1. Utiliza el ZIP de HidroCAUMAX de la versión que quieras instalar, en la sección **Assets** de GitHub Releases.
2. En QGIS abre **Complementos → Administrar e instalar complementos → Instalar a partir de ZIP** y selecciona el instalable, sin descomprimirlo.
3. Si ya utilizas HidroCAUMAX, acepta sustituir el complemento anterior y reinicia QGIS para cargar juntos todos los módulos de la nueva versión. La carpeta interna permanece como **caumax_consulta** para conservar la identidad de instalación.
4. Comprueba en **Complementos → Administrar e instalar complementos → Instalados** que **CAUMAX** e **HidroCAUMAX** están activos. Carga la cartografía con el botón **HidroCAUMAX** o desde **CAUMAX → Cargar capas CAUMAX**.

El ZIP utiliza el perfil abierto en QGIS. El EXE instala HidroCAUMAX en el perfil `default` de Windows con QGIS cerrado. Ninguno instala, actualiza ni activa CAUMAX. Si lo instalaste con la versión 1.0.134, puedes seguir usándolo y administrarlo desde QGIS.

La [guía detallada del complemento](src/caumax_consulta/README.md) describe las funciones, los cálculos y las limitaciones de cada sección.

## Capas de referencia

El botón **Capas** de la barra y su acción en **Complementos → HidroCAUMAX** alternan entre cargar y retirar las referencias. Si no hay referencias, se añade **HidroCAUMAX · Capas de referencia** como grupo independiente **inmediatamente encima de CAUMAX_CAPAS**. El grupo principal aparece abierto; las capas y subgrupos nuevos están desactivados y plegados. Si CAUMAX_CAPAS aún no existe, se coloca en la primera posición del árbol. Se respeta esta prioridad de dibujo aunque el proyecto utilice un orden de capas personalizado.

Si ya hay referencias, la siguiente pulsación las retira de QGIS, incluida la capa Google Satellite gestionada por HidroCAUMAX aunque esté fuera del grupo. Si se pulsa mientras se están cargando, cancela la carga y retira las referencias incorporadas hasta ese momento. La siguiente pulsación vuelve a cargarlas. Esta alternancia conserva los archivos del disco, las capas ajenas y los resultados D8, de resolución mejorada y de CAUMAX. El botón aparece marcado cuando hay referencias o una carga en curso; el texto de ayuda indica la acción que realizará.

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

## Histórico: cambios incluidos en 1.2.13

- **Cierre automático en Método racional:** al seleccionar MDT de 25 × 25 m o 5 × 5 m se identifica el drenaje correspondiente a la cuenca nativa y se elige el centro de celda admisible más próximo al punto original. Se elimina el veto de orientación del cauce grueso de 500 m que podía abrir innecesariamente el selector manual. **Ajuste Punto de Cierre** sigue disponible.
- **Comprobación del caso comunicado:** en EPSG:25830, X=346039,5 e Y=4717691,8, el ajuste automático desplaza el cierre 34,02 m con MDT25 y 12,02 m con MDT5. Las cuencas resultantes tienen 14,515625 y 14,491800 km², respectivamente, sin alcanzar el borde del MDT. Se comprobaron la mínima distancia entre todos los candidatos, los cambios de resolución en el diálogo y el guardado/reapertura.
- **IA en Método racional:** se retira el botón de la cabecera Resolución MDT. El acceso del encabezado Interpretación permanece disponible.
- **Instalador Windows opcional:** asistente por usuario y perfil de QGIS, icono de crecida, copia de la instalación anterior y desinstalación limitada a sus archivos. El contenido se comprueba contra el mismo ZIP distribuido.
- **Google Satellite:** nueva capa XYZ, inicialmente desactivada, situada después de SNCZI y antes de Pfafstetter. El catálogo reúne 27 capas en siete subgrupos.
- **Posición de las capas de referencia:** el grupo se coloca fuera de CAUMAX_CAPAS, inmediatamente encima, para dibujar sus capas sobre las de CAUMAX. La recolocación se aplica también al repetir el comando con todas las capas ya presentes y contempla el orden de dibujo personalizado.

## Histórico: cambios incluidos en 1.2.12

- **Cargar capas HidroCAUMAX:** nuevo comando en **Complementos → HidroCAUMAX** para incorporar un grupo de referencia con CORINE/ocupación del suelo, clasificación Pfafstetter, las 17 variables agroclimáticas, los calados fluviales SNCZI de T10, T100 y T500 el Mapa Hidrogeológico del IGME y la red de estaciones AEMET. Son 25 WMS oficiales y un SHP local de estaciones; no se duplican al repetir el comando.
- **Cuenca hidrográfica en Método racional:** el botón con el logotipo GEA-UVa aparece a la izquierda de **Generar capas resolución mejorada**, en la misma fila inferior del diálogo nativo.
- **La misma cuenca nativa:** se abre el diálogo completo de morfología, hipsometría, MDT, suavizado, P₀ y precipitación a partir de la delineación válida del método racional, hasta 50 km². Se comprueban máscara, cierre, CRS y fuentes de terreno antes de aceptar el análisis.
- **Acceso desde las variables intermedias:** no es necesario haber calculado todavía el caudal final. El resultado Q se presenta como pendiente y solo se incorpora después de un cálculo nativo aceptado y vigente. Cambiar las entradas invalida el Q anterior.
- **Delineación racional con MDT de 25 × 25 m y 5 × 5 m:** el selector de resolución utiliza las mismas herramientas de descarga, direcciones D8, ajuste del cierre, delineación y suavizado que el diálogo de consulta de capas de caudales máximos, según la cobertura oficial disponible.
- **Origen conservado:** los proyectos, informes, exportaciones e interpretaciones distinguen el método racional de la consulta de capas de caudales máximos. Las capas ráster Q no se utilizan como sustituto del cálculo racional. Cambiar MDT, cierre o suavizado recalcula las propiedades de la cuenca, sin modificar el Q nativo.

## Histórico: cambios incluidos en 1.2.11

- **Gráficos más compactos:** los dos bloques Qci/T y Pd/T reducen su altura al 90 % de la versión 1.2.10; la altura habitual pasa de 324 a 292 píxeles, con redondeo. El ajuste se aplica también a la disposición vertical de ventanas estrechas.
- **Informe en una sola fila:** Informe (PDF), Guardar proyecto y Abrir proyecto se alinean a la izquierda. Cerrar ocupa el extremo derecho de esa misma fila, con fondo rojo claro y márgenes más compactos.
- **Consulta de precipitación:** Consultar T(Pd) comienza en 100 mm para una cuenca nueva. Los proyectos guardados conservan el valor elegido. La casilla Permitir extrapolación se coloca entre las entradas y los resultados, centrada entre las dos filas, igual que en la consulta de caudales.
- **Tabla morfológica:** filas más compactas con un margen cómodo para el texto; el encabezado conserva su altura y las interpretaciones pueden ocupar varias líneas.

- **Acceso a la cuenca:** el botón Cuenca hidrográfica aumenta su altura un 10 % respecto a 1.2.10.

## Histórico: cambios incluidos en 1.2.10

- **CAUMAX como único complemento previo.** En Windows de 64 bits el TauDEM incluido permite delinear MDT finos aunque QGIS no tenga GRASS. La selección del motor, la caché y los metadatos distinguen ambos procedimientos.
- **Limpieza completa del mapa:** Borrar Delineado retira también los contornos temporales, cursos y cruces roja y azul del lienzo, aunque sus capas ya no aparezcan en el listado. Cancela las tareas pendientes y actualiza la representación, manteniendo las capas ajenas.
- **Verificación de las cuencas finas guardadas:** abrir un proyecto conserva su resultado. Volver a seleccionar 25 m o 5 m comprueba su correspondencia con la cuenca de referencia antes de reutilizar un resultado automático antiguo. Una elección manual explícita conserva su cierre.
- **Cierre coherente en TauDEM:** la generación parte del cierre ya aceptado. Si sus nuevas direcciones producen otra cuenca, se comprueba su correspondencia espacial; un cambio manual de cierre invalida la caché anterior.
- **Capas mejoradas en Método racional:** el nuevo botón inferior Generar capas resolución mejorada abre una ventana independiente no modal, sin modificar el tamaño del diálogo nativo de CAUMAX. Tiene selector de MDT propio, ocupa la anchura disponible y funciona sin abrir Cuenca hidrográfica. Los cuatro botones internos aumentan al 110 % en anchura y altura.
- **Presentación compacta:** los gráficos Qci/T y Pd/T reducen su altura al 90 %, las filas de caudales se ajustan al texto y los resúmenes de P₀ y precipitación ocupan dos líneas. El botón de precipitación aumenta su anchura al 110 %. Se retira el recuadro de observaciones bajo la tabla morfológica.

## Histórico: cambios incluidos en 1.2.9

- **Análisis IA directo en la tabla:** ambos botones solicitan únicamente 19 comentarios técnicos breves, sin generar seis apartados adicionales que agotan el límite de texto del servicio. Solo se muestran respuestas completas y validadas; un indicador de límite no invalida por sí mismo un JSON terminado. No se abre otra ventana.
- **Botón del encabezado:** icono blanco de IA y diseño azul oscuro, con la misma altura que la fila del encabezado; el título y el botón comparten la columna sin superponerse.
- **Resolución MDT:** el botón superior se coloca a la derecha de ese título y se elimina la fila adicional que ocupaba.
- **Estado y errores:** durante la petición se desactivan ambos botones. El estado, los errores y los segundos de espera del servicio aparecen en su texto de ayuda, sin ventanas emergentes. Cambiar los datos o cerrar la cuenca cancela la petición pendiente y descarta respuestas antiguas.

## Histórico: cambios incluidos en 1.2.8

- **Cierre de la malla de 500 m:** se utiliza el centro de la celda que contiene el punto original, transformado al CRS del MDT. La cuenca se delimita con las direcciones D8 desde esa celda. En los MDT mejorados el punto original sigue siendo la referencia para determinar el cierre y para cualquier ajuste manual posterior.
- **Refinamiento de 25 m y 5 m:** se contrasta la cuenca de cada cierre candidato con la superficie de la cuenca original, mediante la acumulación D8 de la malla fina. Se conserva la celda del clic cuando corresponde a esa cuenca; de lo contrario, se busca un cierre próximo sobre una única cadena de drenaje compatible. Una pequeña escorrentía lateral no se acepta como sustituto del río original. Las situaciones sin correspondencia inequívoca requieren selección manual.
- **Validación de las fuentes:** se comprueban cobertura, NoData y dirección D8. Una incidencia debe resolverse con los datos adecuados o mediante una elección manual expresa; las fuentes y el punto original permanecen registrados.
- **Ajuste manual repetido:** **Ajuste Punto de Cierre** mantiene el selector abierto tras aplicar y recalcular. Permite mover el cierre Norte, Sur, Este u Oeste, con pasos en celdas, y utilizar **Elegir en el mapa**. Puede elegirse cualquier celda válida de la extensión disponible; cada aplicación recalcula divisoria, curso y parámetros.
- **Borrar Delineado para toda la sesión:** la fila queda **Malla de celdas → Ajuste Punto de Cierre → Borrar Delineado**. El borrado retira los trazados, marcadores y capas generadas de divisoria, curso, MDT y drenaje de todas las consultas de la sesión, incluidas las ya cerradas. Conserva las capas del usuario, las fuentes y los cálculos de las ventanas abiertas. Las tareas pendientes no vuelven a dibujar lo borrado; un ajuste o cambio de resolución explícito permite representarlo de nuevo.
- **Nuevo punto rojo, mapa limpio:** cada nuevo clic de consulta retira los delineados anteriores y cierra sus ventanas antes de calcular el nuevo punto. Así no se mezclan un curso o una divisoria de una consulta anterior con el resultado nuevo.
- **MDT y relieve de la resolución activa:** en IC-5.2 y SNZI, seleccionar 25, 5 o 2 m muestra las capas **Relieve MDT** y **Altitud MDT** de esa resolución y oculta los demás grupos mejorados. Al volver a 500 m se ocultan los grupos de relieve mejorado.
- **Tabla y suavizado compactos:** el tramo central se etiqueta Longitud curso principal 10%-85% (L10-85), la columna Parámetro ocupa menos ancho y los valores ausentes se muestran como n.d. Exportar shape se sitúa a la derecha de Grado; el resumen de suavizado utiliza coma decimal y altura ajustada al contenido.
- **Cabecera compacta:** Análisis IA, con icono propio a la izquierda del texto, ocupa la esquina superior derecha fija. El MDT activo, punto original, caudal y datos del cierre se agrupan en un recuadro blanco de Resolución MDT, debajo de su mensaje de estado.
- **Interpretaciones de IA en la tabla:** la columna Interpretación empieza vacía y su encabezado incluye el botón Análisis IA a la derecha. Al completar la consulta, aparecen las 19 interpretaciones del informe. Los cambios de los resultados vacían la columna; las respuestas de un análisis anterior no sustituyen las de la cuenca activa.
- **Resumen de P₀:** las etiquetas se abrevian a Mín, Máx y Desv. típ, y se retira la línea de cobertura del panel. Los estadísticos y sus datos de cobertura se conservan para el cálculo, los proyectos y el informe.
- **Panel de precipitación:** botón de cálculo en una sola línea, filas más compactas y etiquetas Mín, Máx y Desv. típ. espacial en la consulta, con los mismos valores calculados.
- **Generación de capas:** Generar capas D8, Umbral inicio corriente, Automático y Mostrar red comparten una fila compacta. El MDT se carga en QGIS tan pronto como se dispone de él, incluso antes de terminar la red; al completarse, se añade como tercera capa al grupo de drenaje con nombre «MDT 25x25m» (o el correspondiente a la resolución seleccionada), sobre una capa auxiliar de sombreado y con rampa de elevaciones natural. Se retira el botón Cancelar cálculo y los productos se titulan Modelo Digital Terreno, Direcciones de Drenaje y Red de drenaje, centrados sobre sus botones.
- **Proyectos anteriores:** se restauran los resultados y cierres guardados, incluidos los ajustes automáticos históricos y las elecciones manuales. Una nueva consulta aplica el procedimiento vigente; abrir un archivo anterior no recalcula ni desplaza su cierre.

Se conservan la comprobación de actualizaciones desde QGIS, la tabla con un máximo de dos decimales y los controles compactos de **Generación capas resolución mejorada**, con Esri-D8 predeterminado y direcciones CAUMAX/ESRI. El punto original y su caudal CAUMAX permanecen registrados: modificar manualmente el cierre no recalcula el caudal oficial del punto consultado.

La delimitación utiliza centros de celdas y conectividad D8. Su geometría y detalle dependen de la resolución y calidad del MDT. El curso principal se calcula dentro de la cuenca de la celda seleccionada.

### Histórico: interfaz y funciones conservadas de 1.2.5

- **Interfaz compacta:** resoluciones `500mx500m`, `25mx25m`, `5mx5m`, `2mx2m` y `0,5mx0,5m`, en una fila cuando caben; MDT activo y punto original en la misma línea. Los paneles P₀ y precipitación diaria quedan separados.
- **Análisis IA:** botones azul oscuro con icono blanco en el título Resolución MDT y en el encabezado Interpretación. Genera las interpretaciones de los 19 parámetros usando también P₀, Pd y los cuantiles disponibles, con un enfoque aplicado a la Norma 5.2-IC. Envía únicamente los valores necesarios, sin coordenadas, archivos ni rutas. Se ejecuta sin bloquear QGIS y rellena directamente la tabla.
- **Gráficos:** HI con título único, casilla adimensional dentro del recuadro blanco, altitudes enteras y ejes adimensionales de 0 a 1 cada 0,10. Títulos, ejes y marcas de los cuantiles aumentan un 10 %. Se retiran textos redundantes y se compacta la consulta Q(T)/T(Q).
- **Precipitación:** media Pd(T) y periodo obtenido T(Pd) destacados en negrita; aclaración «Desviación típica espacial», sin confundirla con variación entre años o error de la media.
- **Correcciones de cálculo y guardado:** lectura de escala y desplazamiento GDAL en caudales, aceptación del cierre sobre el borde de una divisoria suavizada y preparación completa de las resoluciones antes de guardar el proyecto.

El [registro de la revisión](src/caumax_consulta/CHANGELOG.md) explica los cambios y sus límites. Se conservan las funciones de la 1.2.4 descritas a continuación.

### Histórico: funciones conservadas de la 1.2.4

- **Generar capas D8** utiliza el TauDEM real incluido en Windows de 64 bits. Los componentes se preparan automáticamente en una carpeta privada del usuario, sin descargas adicionales ni cambios en las bibliotecas de QGIS. La extracción y el cálculo se ejecutan en segundo plano; al cerrar la consulta se cancelan sus tareas pendientes. El motor predeterminado se utiliza directamente, sin selector de carpeta externa.
- Curva hipsométrica: eje horizontal dimensional con marcas enteras y aproximadamente diez divisiones. Para cuencas menores de 1 km², el eje muestra m². Los valores internos mantienen su precisión.

La representación del MDT conserva una paleta natural de verdes salvia luminosos, ocres suaves y tonos de roca, y un sombreado más marcado para apreciar el relieve. El cambio es visual; conserva la ventana de referencia cercana al tamaño de la cuenca.

- Paleta natural de **verdes salvia luminosos, ocres suaves y tonos de roca**, combinada con **sombreado con luz del noroeste más marcado**. Los ajustes afectan a la representación, sin modificar las cotas del MDT ni los cálculos hidrológicos.
- Las divisorias original y suavizada permanecen como capas de QGIS al cerrar el diálogo, hasta pulsar **Borrar Delineado** o señalar un nuevo punto de consulta. Sus archivos GeoPackage se conservan dentro del perfil; la limpieza del mapa no borra los datos de disco.
- La ventana de referencia es el rectángulo que encierra la cuenca, ampliado un **10 % por cada lado**. El rango de cotas se obtiene de su intersección con el encuadre visible. Al acercar el mapa, utiliza el área visible dentro de ese entorno.
- Si el mapa queda completamente fuera del entorno de la cuenca, utiliza una ventana centrada en el lienzo y limitada al tamaño de ese entorno: **1,2 veces la anchura y la altura del rectángulo de la cuenca**. Una vista lejana no incorpora automáticamente las cotas de todo el MDT.
- Los proyectos antiguos sin este contexto mantienen el ajuste al área visible hasta abrir la consulta o recalcular, que incorpora el entorno de referencia.

Se conservan las cotas y la malla del archivo, el suavizado, las tablas, las consultas y las exportaciones. Dentro de una consulta, la visibilidad de los grupos de curso y divisoria sigue la resolución activa. Los nuevos grupos de terreno nacen desmarcados y conservan después la elección del usuario; las capas oficiales mantienen su visibilidad. Un nuevo punto de consulta retira los resultados generados anteriormente. La interpolación cúbica spline suaviza exclusivamente la representación en pantalla antes de calcular las sombras. La luz del noroeste a 35° y el realce vertical visual ×3 destacan las laderas; no cambian las elevaciones ni las pendientes calculadas.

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

El empaquetado utiliza **Python 3.10 o posterior** y su biblioteca estándar; no necesita iniciar QGIS:

```text
python scripts/build_release.py --output dist --tag v1.0.281
```

Genera el ZIP instalable, sus sumas SHA-256 y el índice XML de distribución. Los archivos resultantes quedan fuera del control de versiones mediante `.gitignore`.

Para añadir el instalador Windows se necesitan **NSIS (`makensis`) y 7-Zip (`7z` o `7zz`)** en la máquina de compilación. No se requiere Python en el equipo donde se ejecuta el instalador:

```text
python scripts/build_windows_installer.py --zip dist/HidroCAUMAX_v1_0_281.zip --manifest dist/release_manifest.json --output-dir dist
python scripts/build_release.py --output dist --tag v1.0.281 --reuse-zip dist/HidroCAUMAX_v1_0_281.zip --installer dist/HidroCAUMAX_v1_0_281_Setup.exe --installer-manifest dist/installer_manifest.json
```

El empaquetador verifica los archivos realmente contenidos en el EXE frente al ZIP, registra las fuentes y la versión del compilador y añade el instalador a las sumas SHA-256 y la página de descarga. El ZIP es reproducible byte a byte; no se presupone que dos versiones distintas de NSIS produzcan un EXE idéntico.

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

Para publicar una versión, ejecuta `python scripts/prepare_next_version.py --version X.Y.Z` con el nuevo número, actualiza `CHANGELOG.md` y sube los cambios a `main`. GitHub Actions detecta el cambio en `metadata.txt`, comprueba el complemento y publica el paquete y el índice de QGIS. Desde la 1.0.147, el instalador de Windows y su prueba solo se incluyen si el título del commit que se publica contiene `[con-exe]`. Para publicar una revisión ya subida como código, crea la etiqueta de versión sobre el commit preparado para distribuir.

El índice es `https://jmdiez2026.github.io/HidroCAUMAX/plugins.xml`. Añádelo una sola vez en **Complementos → Administrar e instalar complementos → Configuración → Repositorios de complementos**. Desde 1.0.10, el botón **Actualizar** descarga y verifica el paquete de la publicación, conserva las exportaciones y recarga el complemento sin abrir el gestor. Las comprobaciones automáticas solo avisan; instalar requiere pulsar Actualizar. Se rechaza la instalación mientras haya tareas pendientes y se intenta restaurar la versión anterior si falla. El gestor de QGIS sigue siendo una alternativa. No hace falta descargar otro ZIP ni utilizar el servidor oficial de QGIS. La publicación requiere autenticación y acceso al repositorio. La carpeta interna `caumax_consulta` se conserva en las siguientes versiones.

## Licencia y recursos externos

El material de partida no incluye un archivo `LICENSE` ni una declaración explícita de licencia del código de HidroCAUMAX. No se ha añadido ni supuesto una licencia. Queda pendiente que su titular la defina antes de ofrecer permisos de reutilización.

CAUMAX, QGIS, GRASS GIS, TauDEM y las cartografías oficiales son proyectos o recursos externos y conservan sus propias condiciones. El logotipo incluido se mantiene como recurso de la aplicación; su presencia no atribuye una licencia de marca ni de reutilización independiente.


## Nombre, ayuda y mapa inicial

El nombre visible es **HidroCAUMAX v.1.0** y la versión técnica de esta entrega es **1.0.10**. La barra muestra texto junto a todos los iconos y termina en **Ayuda**. Este botón abre un diálogo con las diez páginas del manual incluido, generado como PDF y disponible sin conexión. **Abrir PDF** abre el mismo documento en el lector del equipo. El PDF y sus vistas se incluyen en `docs/manual/`; `scripts/build_manual.py` permite regenerarlos a partir del contenido y las capturas de `docs/manual_sources/`.

Al cargar las capas originales de CAUMAX se apaga **Mapas raster del IGN** y se activa **Google Terrain**, como fondo fuera de CAUMAX_CAPAS, manteniendo el encuadre inicial. Se reutiliza si ya existe. La capa vectorial denominada **Red > 50 km²** recibe rosa intenso `#ff1493`, sin cambiar sus geometrías, grosor ni las otras redes. El cambio se aplica también a la capa ya cargada al activar el plugin.


El P0 incluido recibe automáticamente una rampa **RdYlGn rojo → amarillo → verde**, de 0 a 152, con **16 clases por cuantiles**, interpolación lineal y etiquetas enteras. La capa sigue apagada inicialmente. Google Satellite se sitúa debajo de Google Terrain, fuera del grupo general. Al abrir los grupos **Caracterización agroclimática** y **Peligrosidad de inundación · SNCZI** se muestran todas sus capas con las leyendas plegadas; cada leyenda puede abrirse individualmente después.
