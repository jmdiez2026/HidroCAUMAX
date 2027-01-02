# HidroCAUMAX 1.0.5 · Guardado de cuencas, caudales y Satélite

- La revisión **1.0.416** simplifica los rótulos y muestra los resultados en letra normal en **Lluvias Máximas (Pd-T)**. La consulta inversa distingue **T-CEDEX** y **T-Externo**. **Abrir HidroMET** conserva el color de su logotipo incluso cuando todas las celdas externas están llenas. La barra del recorte Pd-T se reúne en una sola fila sin botón de exportación.

- La revisión **1.0.415** compacta las consultas de **Lluvias Máximas (Pd-T)** en dos filas en el análisis de cierre libre. **Abrir HidroMET** ocupa ambas filas a la derecha.

- La revisión **1.0.414** conserva el enlace del **Método racional** cuando la ventana de origen carece de controles de lluvia y Po.

- La revisión **1.0.413** automatiza el cálculo del **Método racional** al confirmar un periodo o las coordenadas y al cambiar los datos de la cuenca vinculada. El pluviograma sintético de **Escorrentía SCS** muestra el Po básico y el aplicado, permite elegir la humedad antecedente y abre con la serie de escorrentía visible. El panel gana anchura y la tabla de detalles se copia con encabezados.
  En **Definido por Usuario**, los controles se alinean en una fila, la tabla ocupa el ancho del gráfico y debajo se interpreta el episodio. El encabezado **P (mm)** permite pegar una columna omitiendo su rótulo de origen si es texto. Las etiquetas de las barras muestran un decimal en ambos modos.
  **Agroclimático** queda a la derecha de **Lluvias Máximas (Pd-T)** en los análisis de cuenca.

- La revisión **1.0.412** presenta **Pd vs. T** en **Lluvias Máximas** del análisis de cierre libre. La leyenda permite mostrar y ocultar las series desde una columna a la derecha. El resultado de Pd(T) muestra la media de cada fuente disponible. **Abrir HidroMET** comparte el fondo de la columna **Pd-Externo**.

- La revisión **1.0.411** sitúa **Abrir** junto a **HidroCAUMAX v.1.0** y **Satélite** junto a **Delineado Cuenca**. Cambian los rótulos del acceso al delineado y de la consulta **Qci-n · SNCZI**. El manual incorpora la barra actualizada.

- La revisión **1.0.410** incorpora el pluviograma definido por el usuario a **Escorrentía SCS**. Admite duraciones por intervalo, pegado de lluvia incremental y escorrentía según la humedad antecedente. El pluviograma sintético y el definido por el usuario se pueden guardar en CSV y abrir en **ModClark**.

- La revisión **1.0.409** acorta a **Umbral Po** y **Coeficiente Ci** las entradas de la leyenda del pluviograma de **Escorrentía SCS**.

- La revisión **1.0.408** lee los pares T–Pd guardados en proyectos **.json** de **Ajuste F.D. Extremos** de HidroMET. En **Cuenca delineado**, las acciones Ccc comparten fila y **Agroclimático** reúne sus controles en una fila y retira la columna **N.º de celdas**. **Escorrentía SCS** ofrece **Tc [L10-85]** como duración, sitúa el patrón temporal junto a los controles de duración y aplica el P₀ básico activo.
- El análisis se abre con la anchura de **Cuenca delineado**. El pluviograma de **Escorrentía SCS** muestra minutos enteros y acerca los títulos a los ejes. **Detalles del cálculo** y **Exportar XLS** quedan alineados.

- La revisión **1.0.407** coloca **Abrir HidroMET** debajo de **Pd-Externo (mm)** en **Lluvias Máximas** de **Cuenca delineado**. Se retiran el párrafo introductorio de las gráficas y la anotación del método en el encabezado Ccc.

- La revisión **1.0.406** acorta a **Ejemplos** el encabezado del selector **Abrir proyecto HidroCAUMAX** y reduce la altura del diálogo. En **Altimetría** de **Cuenca delineado**, la franja del mapa se retira al salir del gráfico o la tabla.

- La revisión **1.0.405** retira **Acumulación de flujo** de los rásteres de **Cuenca delineado** y de su Visor 3D. Al abrir un proyecto de cierre libre, se omite la capa de acumulación creada por ese panel.

- La revisión **1.0.404** incorpora **Escorrentía SCS** a **Cuenca delineado** con bloques alternos, humedad antecedente y el factor de torrencialidad de **Lluvias Máximas**. **Abrir proyecto HidroMET** rellena los huecos de **Pd-Externo (mm)**. Las consultas compactas y las gráficas comparan CEDEX y Externo por separado. La columna externa se muestra en amarillo muy claro.

- La revisión **1.0.403** simplifica el **Visor 3D** que se abre desde los gráficos de **Cuenca delineado**. La primera fila identifica la malla como **MDT** y la segunda incluye **Informe PDF**. El mapa gana espacio al ocultar los controles de amplitud, umbral y red, el texto de ayuda y **Ver en QGIS**. Para usar **Relieve de la zona** o **Relieve sombreado multidireccional**, abre el visor general.

- La revisión **1.0.402** llama **Abrir** al botón del icono azul para importar archivos **.hidromet** en el modo normal del Método Racional.

- La revisión **1.0.401** compacta los campos X e Y de **Punto de cálculo** en el Método Racional. Muestran dos decimales y el cálculo conserva las coordenadas exactas. Al elegir **Usar cuenca delineada**, se oculta la fila de delineación D8. Si abres el formulario sin cuenca enlazada, sigue disponible **Cuenca pequeña · MDT25**.

- La revisión **1.0.400** cambia el nombre del botón **Cuenca ≤ 50 km²** a **Qp · Método Racional**. Para cuencas delineadas de hasta 50 km², el menú destaca en verde claro la opción **Usar cuenca delineada** con el área a dos decimales y la resolución del MDT, por ejemplo **Usar cuenca delineada · 3,11 km² · MDT25m**. Para calcular el caudal, CAUMAX sigue exigiendo un área inferior a 50 km².

- La revisión **1.0.399** añade **Interpretación IA** bajo la tabla de **Agroclimático** en **Cuenca delineado**. El resumen local aparece al instante y usa solo los valores disponibles de las variables marcadas. La interpretación se actualiza cuando responde Pollinations.

- La revisión **1.0.398** reduce la altura del botón **Ver celdas sin P₀** en **Umbral Po** de **Cuenca delineado**.

- La revisión **1.0.397** muestra **Umbral inicio de cauce** solo en **Morfología**. En **Lluvias Máximas (Pd-T)** de **Cuenca delineado**, el gráfico libera el espacio del rótulo Pd-CEDEX y ofrece **Exportar XLS** en el menú contextual.

- La revisión **1.0.396** compacta **Amplitud**, **Auto** y **Transp.** en Rásteres de Morfología y Drenaje y refuerza hasta un 50 % el contraste de los extremos de las rampas numéricas. El **Visor 3D** muestra el ráster completo y QGIS aísla la franja seleccionada.

- La revisión **1.0.395** sincroniza la elección de los seis rásteres en **Visor 3D** con la capa activa de QGIS y el gráfico y la tabla de **Análisis de cuenca**. Las tres vistas comparten la capa, la rampa y la selección. La barra del visor usa iconos para voltear y encajar, sitúa **Informe PDF** arriba a la derecha y guarda la imagen desde el menú contextual del dibujo.

- La revisión **1.0.394** reorganiza el selector de **Visor 3D** de Cuenca delineado y abre directamente los rásteres de **TPI**, **Dirección flujo D8** y **Acumulación flujo**. **Altimetría** sustituye a **Altitud** y se retira **Dimensiones** del selector. El sombreado multidireccional se elige desde **Fondo** en el visor.

- La revisión **1.0.393** abre **Visor 3D** desde cada gráfico de distribución en **Ráster de morfología y drenaje**, con la capa del gráfico activo y su leyenda. El comportamiento se aplica al abrir y al reutilizar el visor. **Módulos HidroCAUMAX** ordena **Satélite**, **Hidrograma**, **Método Racional** y **Consulta de máximos** en la primera fila y deja **Hidráulica** debajo.

- La revisión **1.0.392** activa las curvas de nivel de **Visor 3D** en **Cuenca delineado**, con un **Intervalo** compacto ajustado al desnivel y **Etiquetas** desactivada al abrir. El visor usa fondo blanco, rampa vertical transparente y laterales 3D en tonos de tierra. Se compacta la fila **Resolución MDT** y el botón **Resultados** queda al 80 % de su altura anterior. Las tres exportaciones pasan a la segunda fila. Se retiran el botón **Seleccionar en QGIS** y el rótulo de exageración vertical.
  En **Rásteres Morfología y Drenaje**, **Rampa** ofrece cinco paletas por variable y el panel conserva su posición al cambiar de ráster. **Visor 3D** pasa al encabezado del gráfico. **Exportar XLS** queda en su menú contextual. **Pendiente (D8)** usa un eje lineal con **Rango completo** para consultar los extremos. El eje de área tiene marcas enteras y la tabla centra sus dos columnas de área. QGIS y el relieve aíslan las celdas de la clase señalada.

- La revisión **1.0.391** añade los proyectos de Basturs, Arroyo Berrocal y Arroyo Villalobón al menú **Abrir**, con una ficha de referencia y datos de cálculo desplegables. **Abrir otro archivo…** recupera los proyectos propios. **Cuenca delineado** acorta el **Paso 1**, renombra **SHP punto** y muestra el aviso de desplazamiento bajo el **Paso 2**. En **Análisis de cuenca**, el contenido aprovecha un único marco exterior. El recuadro **Amplitud** de Altimetría y los tres botones de tablas se reducen al 90 % de su altura anterior. La interpretación hipsométrica deja de repetir el rango de elevaciones.

- La revisión **1.0.390** extiende el formato de **Pendiente (D8)** a los siete **Rásteres Morfología y Drenaje** de **Cuenca delineado**. Cada variable tiene su rampa, gráfico y tabla copiable. El puntero previsualiza la clase y el clic la fija en el gráfico, la tabla, QGIS y el **Visor 3D**. El visor abierto desde estos gráficos dedica el espacio al dibujo 2D/3D y sus controles.

- La revisión **1.0.389** compacta los controles de **Rásteres Morfología y Drenaje** y sitúa **Visor 3D** en la esquina superior derecha del gráfico. **Pendiente (D8)** comparte una rampa verde–roja en la tabla, el gráfico, QGIS y el visor. El eje horizontal usa marcas enteras y amplía el tramo más frecuente cuando hay pendientes extremas. El clic fija el intervalo en las cuatro vistas.

- La revisión **1.0.388** reorganiza el **Visor 3D** de **Cuenca delineado**. **MDT de la vista**, curvas de nivel y buffer comparten la primera fila. Vista, variable, fondo, transparencia, giro, zoom y encuadre ocupan la segunda. Se retiran el encabezado de morfometría, los indicadores de relieve activo y porcentaje, y las dos líneas de ayuda del perfil. La leyenda muestra la cota mínima con dos decimales. Los botones inferiores se reducen al 80 % de su altura, se retiran **Mostrar todo**, **Exportar CSV** y **Cerrar**, y el informe se identifica como **Informe PDF**.

- La revisión **1.0.387** abre el **Visor 3D** de la **Curva Hipsométrica** de **Cuenca delineado** con el mapa a ancho completo y sus controles. Se ocultan la gráfica inferior, la tabla, los estadísticos y la interpretación. La selección sigue enlazada con la curva y QGIS. El filtro **Umbral ≥** indica la superficie resaltada junto al mapa.

- La revisión **1.0.386** enlaza el mapa de QGIS con **Altimetría**, **Curva Hipsométrica** o **Perfil longitudinal** al abrir el visor desde el gráfico. Con **Desplazar mapa**, el puntero previsualiza la selección y el clic la fija sin cambiar el encuadre. **Seleccionar en QGIS** permite pausar el enlace. Los botones de **Tabla hipsometría** y **Tabla perfil longitudinal** quedan al 90 % de su altura. El eje de altitud del perfil empieza en la cota del cierre y se elimina el rótulo repetido. La interpretación hipsométrica conserva los percentiles y omite la explicación de las cotas inferiores al cierre y de la amplitud entre P25 y P90.

- La revisión **1.0.385** vincula en ambos sentidos **Altimetría**, **Curva Hipsométrica** y **Perfil longitudinal** con sus accesos al **Visor 3D** en **Cuenca delineado**. El puntero previsualiza la selección y el clic la fija en el gráfico, el relieve 2D o 3D y QGIS. Altimetría comparte amplitud y rampa de colores para la franja seleccionada. La curva señala en amarillo la superficie bajo la cota y el perfil localiza el abscisado en el cauce y en su tabla.

- En la revisión **1.0.384**, la **Tabla perfil longitudinal** de **Cuenca delineado** previsualiza la posición en la gráfica y en QGIS al pasar el puntero por una fila y la fija al hacer clic. Funciona en **Longitud total (L)** y **L10–85**. Los valores numéricos están centrados y se copian con **Ctrl+C**. **Visor 3D** ocupa la esquina superior derecha del perfil y tiene el tamaño del botón de la curva hipsométrica.

- En la revisión **1.0.383**, **Vista 3D** del histograma de **Altimetría** de **Cuenca delineado** abre **Altitud** con el mapa 2D o 3D y sus controles. Quedan ocultos la tabla, la gráfica inferior, los estadísticos y **Interpretación IA**.

- La revisión **1.0.382** actualiza los rótulos de densidad de drenaje de **Cuenca delineado** a **Umbral inicio de cauce** y **Automático Pfastetter MITECO**.

- La revisión **1.0.381** añade **Altitud mínima en cierre** junto a **Amplitud** en **Cuenca delineado**. Marcada por defecto, contabiliza las celdas situadas por debajo a la cota del cierre. Al desmarcarla se usan las cotas originales del MDT. Los parámetros morfométricos, el histograma, la curva, el visor 3D y el informe PDF comparten el mínimo. El proyecto guarda la elección.
  La primera clase empieza en el mínimo y la última termina en el máximo, aunque resulte más estrecha. El eje del histograma y la **Tabla hipsometría** muestran los extremos con un decimal y los límites interiores como enteros. La altura máxima de la tabla desplegada baja al 90 % de la anterior.
  **Escena 3D** aplica la misma elección al generar el resumen y la curva en la malla de la escena.

- La revisión **1.0.380** coloca el encabezado **Altimetría** antes de **Amplitud** y retira el título dentro del histograma. Las flechas de **Amplitud** cambian 1 m por paso. El campo admite decimales y se sincroniza con **Intervalo**. **Exportar XLS** queda en el menú contextual del histograma. **Vista 3D**, en su esquina superior derecha, abre **Altitud**. El **Visor 3D** de la curva sigue abriendo **Hipsometría**. El modo automático de densidad de drenaje se identifica como **Automático coherente con Pafstetter MITECO**.
  La **Tabla hipsometría** muestra las cotas mínima y máxima con un decimal, los límites interiores como enteros y las dos columnas de área centradas. La **Interpretación IA** de Altimetría queda debajo de la **Curva Hipsométrica** y la morfométrica, después del perfil longitudinal.
  La selección HYSOGs se limita a **Umbral Po** y señala el grupo con un contorno. Se retira al salir de la pestaña. La curva retoma la vista previa si se retira su capa de QGIS.

- La revisión **1.0.379** sitúa la distribución altitudinal, su tabla legible y su interpretación antes de la curva hipsométrica. La amplitud se puede editar desde ambos gráficos. Cada barra señala una franja de su color en QGIS, por separado de la selección amarilla de la curva. El recuadro de la cota incluye el área por encima y el abscisado.

- La revisión **1.0.378** completa las referencias de HidroCAUMAX al pulsar **HidroCAUMAX v.1.0**, también en proyectos que ya tienen parte del catálogo cargado.

- La revisión **1.0.377** unifica el nombre **Visor 3D** en la ventana de morfología y sus accesos desde el análisis, la curva hipsométrica, el perfil longitudinal y los rásteres.

- La revisión **1.0.376** añade a **Rásteres Morfología y Drenaje** de **Cuenca delineado** histogramas o columnas por clase, una tabla de áreas copiable y una vista 3D del ráster activo. La gráfica, la tabla y los dos mapas resaltan el mismo intervalo al pasar el puntero.

- La revisión **1.0.375** abre el análisis de **Cuenca delineado** en la columna derecha. Añade el histograma y la tabla hipsométricos vinculados con la curva, el mapa y el visor 3D. La tabla y la vista 3D del perfil siguen el abscisado y señalan los extremos de L10–85. Los gráficos incorporan un menú de imagen, copia, exportación a Excel y navegación.

- En **Cuenca delineado**, el perfil longitudinal y el mapa resaltan el mismo punto y el tramo hasta el cierre al mover el puntero. Un clic fija el tramo.

- **Flujo D8** encuadra la cuenca activa en QGIS al abrir. Los ajustes automáticos adaptan el tamaño y la separación de los rastros al zoom para agilizar el dibujo de cada fotograma. **Encuadrar** tiene la misma altura que los botones **−** y **+**.

- **Ralentización inicial** dedica más tiempo al flujo por las laderas y acelera gradualmente la animación al alcanzar los cauces. La transición se estima con las rutas del D8 activo y el deslizador de velocidad controla la duración total.

- En la tabla de **Morfología** de **Cuenca delineado**, la pendiente promedio del curso principal D8 muestra **J<sub>L</sub>** con la L en subíndice.

- En **Cuenca delineado**, el cálculo inicial de **JL** y **J10-85** usa las distancias acumuladas de los pasos ortogonales y diagonales del curso principal D8, igual que el perfil longitudinal.

- La tabla de **Morfología** y el informe de **Cuenca delineado** usan la cota del cierre como **Hmín** de cálculo. El desnivel **H** es la cota máxima menos la del cierre, según el criterio de HEC-HMS. La curva absoluta y adimensional, el índice hipsométrico y los estadísticos de altitud usan también la cota del cierre como Hmín. Las celdas que quedan por debajo aportan toda su superficie a esa cota.

- En **Morfología** de **Cuenca delineado**, **Densidad de Drenaje [Pafstetter MITECO]** sigue el flujo D8 desde las cabeceras de la red oficial hasta el cierre y cuenta cada tramo compartido una vez. La longitud se divide por el área de la cuenca del MDT activo. Si falla el ajuste se usa el umbral recomendado. **Umbral de inicio de cauce** permite fijar un área manual en m². El proyecto guarda la elección con el MDT activo.

- En **Cuenca delineado**, la **Curva Hipsométrica** ajusta el límite horizontal al área real, usa hasta dos decimales y aproxima el título vertical al eje. El punto usa el amarillo del resaltado en QGIS. La selección se resume con **%Área por encima**, **Celdas** y **Abscisado**.

- En **Resolución MDT**, el botón morado **Escena 3D** queda junto a **2x2m**. Al abrir el visor de hipsometría desde la gráfica, **Ver en QGIS** controla si se añade el ráster al mapa.

- La **Interpretación IA** de la curva hipsométrica resume el rango, la integral, el intervalo entre percentiles y la forma adimensional tras el encabezado de estadísticas.

- En **Cuenca delineado**, **Edición de la Divisoria** usa la misma tipografía que **Resolución MDT** y ajusta las filas al ancho disponible. La primera pestaña se llama **Morfología**. El título **Curva Hipsométrica** se alinea a la izquierda y los dos títulos de **Interpretación IA** se centran. El texto hipsométrico usa un salto entre párrafos.

- En **Cuenca delineado**, la tabla de **Morfometría** muestra con cuatro decimales el área en km² y el perímetro y las longitudes L y L10-85 en km.

- En **Cuenca delineado**, **Transparencia** regula solo el relleno. La casilla **Contorno** controla la línea original y las casillas **Contorno** y **Malla** empiezan marcadas en cada nueva cuenca. **Malla** también empieza marcada al activar una resolución nueva.

- En **Cuenca delineado**, **Grado** queda bajo **Suavizado** y el botón STOP **Cancelar delineado** se sitúa a la izquierda. Las filas de **Morfometría** son más bajas y mantienen los nombres en una sola línea. La columna **Parámetro** gana hasta un 10 % de ancho según el espacio disponible.

- Al abrir o reabrir el análisis de **Cuenca delineado**, el recuadro y el resaltado hipsométrico están apagados. Un clic en una cota de la curva activa el vínculo. El siguiente clic en una cota retira el recuadro y el resaltado.

- Al reabrir una cuenca antigua de **Cuenca delineado**, QGIS muestra su divisoria y curso principal. HidroCAUMAX retira las vistas heredadas de relieve y D8, y reintenta borrar los archivos de trabajo bloqueados.

- En **Cuenca delineado**, **Morfometría** reúne 23 parámetros con los nombres y el orden del Excel de referencia. Distingue la pendiente J (desnivel máximo H dividido por L), los promedios JL y J10-85 calculados con distancias a lo largo del cauce y la pendiente media D8 de la cuenca. La densidad de drenaje se calcula con el umbral inicial recomendado.

- En **Cuenca delineado**, la tabla de **Morfometría** se recorre con la rueda y permite copiar la selección o la tabla completa. **Interpretación IA** queda en un recuadro blanco sin marco exterior y en un párrafo con coma decimal y los tiempos de concentración al final.

- En **Cuenca delineado**, **Resolución MDT** y **Edición de la Divisoria** aparecen sin marcos. Las coordenadas del cierre y su código EPSG quedan junto a **Suavizada**. **Transparencia** oculta al 100 % el relleno, el contorno, la malla y la divisoria suavizada.

- El **resaltado vinculado al pasar el ratón** actualiza la cota de la curva hipsométrica, el área amarilla del mapa y el tramo del curso principal. La vista previa se retira al salir de la curva o de la cuenca.

- En **Cuenca delineado**, el botón **Vista 3D** de la curva hipsométrica abre el visor avanzado en **Hipsometría**. El menú del botón derecho muestra las dos tablas copiables, copia la gráfica a 2400 px de ancho y exporta las hojas Absoluta y Adimensional con gráficas vinculadas.

- Debajo de **Curva Hipsométrica** de **Cuenca delineado**, **Interpretación IA** abre con la media y mediana de altitud, mínimo, máximo y percentiles 90 y 25. Describe el relieve y la forma adimensional del MDT activo en ambas vistas.

- En **Curva Hipsométrica** de **Cuenca delineado**, los controles se alinean en una fila. **Exportar XLS** queda dentro de la gráfica. Al pulsar una cota, se resaltan en violeta el perfil y el curso principal desde el cierre hasta el primer cruce. Bajo la curva se leen el porcentaje de área por encima, las celdas resaltadas y el abscisado.

- En **Curva Hipsométrica** de **Cuenca delineado**, el campo **Intervalo** tiene un 10 % menos de altura. Al marcar **Curvas de Nivel** se activa **Etiquetas**.

- **Interpretación IA** debajo de la tabla analiza sus parámetros morfométricos. El resumen de pendientes, TRI, TPI y drenaje queda con los controles de ráster debajo del perfil longitudinal.

- Los rásteres marcados y visibles de **Cuenca delineado** muestran el valor de la celda al pasar el ratón o hacer clic en QGIS. El clic conserva el encuadre y se dedica a la consulta del ráster.

- **Edición de la Divisoria** sitúa **Malla** a la izquierda de **Contorno**. El botón **Cancelar delineado** lleva la señal STOP y tiene la altura de **Grado**. Detiene el cálculo del MDT solicitado o su recálculo y recupera la última cuenca activa.

- En **Morfometría** del análisis de delineado, el acceso al visor se llama **Morfología de la cuenca Avanzada**. El número de celdas lleva puntos de millar.

- **Interpretación IA**, entre la tabla de **Morfometría** y **Rásteres Morfología y Drenaje**, relaciona los parámetros con la respuesta de la cuenca ante lluvias pequeñas e intensas. Usa los resultados activos y ofrece una lectura local sin conexión.

- **Revisar cierre** se abre bajo la barra de avance y junto al borde derecho de QGIS. La ventana con mapa abre a 615 × 376 píxeles y se redimensiona desde sus cuatro bordes y cuatro esquinas. Los botones tienen la altura de **Aceptar cierre**.

- En **Morfometría** del análisis de delineado, **Parámetro** y **Valor** aparecen en dos columnas, con una línea por parámetro.

- En **Análisis de cuenca** del delineado, **Transparencia** y su barra pasan a la derecha de **Contorno**, en **Suavizado divisoria**. Se retira el recuadro de área, perímetro e índices de la cabecera.

- En el análisis de **Cuenca delineado**, una sola fila reúne **Nuevo cierre**, **Guardar cierre**, **Guardar divisoria**, **Flujo D8** y **Vista 3D**. Las casillas muestran la unidad una vez y la barra de transparencia es un 25 % más estrecha. Se retiran **Borrar delineado** y **Exportar D8** del análisis de cierre libre. **Borrar** sigue disponible en el selector.

- En el análisis de **Cuenca delineado**, **Resolución MDT** empieza con **Malla** y el control de transparencia. Suavizado divisoria y las coordenadas del cierre quedan debajo de las casillas MDT, antes del recuadro de área y perímetro.

- **Capas**, a la derecha de **Abrir**, carga CAUMAX y completa las referencias de HidroCAUMAX con el icono recuperado.

- **Cuencas pequeñas, a partir de MDT05** es la opción de delineado directo a 5 m. La guía **MDT de base** ajusta su altura al contenido.

- **Cuenca delineado** retira del árbol y del disco las capas de trabajo anteriores al completar una nueva cuenca. QGIS muestra la divisoria y el curso principal del MDT activo. La red D8 en GeoPackage se genera al exportarla.

- En **Cuenca delineado**, la etiqueta **Punto de cierre** aparece en dos líneas, en negro y con peso normal. **Borrar** limpia el delineado. A su derecha, **Análisis Cuenca** se habilita cuando hay una cuenca delineada y permite retomar su análisis después de pulsar **Cerrar**.

- Al terminar **Cuenca delineado**, el selector se oculta y **Análisis de cuenca** ocupa su posición con el mismo ancho. El borde inferior se ajusta al límite del área útil, por encima de la barra de tareas.

- El **Paso 2** de **Cuenca delineado** indica cómo elegir el cierre y dónde cambiar la resolución del MDT al terminar. Los botones **Con el ratón**, **Coordenadas** y **SHP de puntos** reducen su altura un 5 %.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, el amarillo claro empieza con un **85 % de transparencia**. Con fondo, los colores de las clases tienen un **75 % de transparencia en 2D** y un **83 % en 3D**. El amarillo se dibuja directamente sobre el fondo en las zonas seleccionadas. Al ajustar **Transparencia** al 100 %, vuelve a verse la rampa de clases.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, el amarillo claro empieza con un **35 % de transparencia**. Con fondo, las clases usan un **40 % de opacidad en 2D** y un **32 % en 3D** para dejar ver el relieve o la imagen. **Transparencia** regula el resaltado del 0 al 100 %. En **SNCZI** e **IC-5.2** el resaltado rosa claro empieza con un 15 %.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, activar **Umbral ≥** limpia la selección de una fila y su resaltado al pasar el puntero. El mapa y la gráfica muestran los elementos que cumplen el umbral.
- La hoja de **Exportar Excel** centra las columnas de superficie y porcentaje. Las presenta con tres y dos decimales respectivamente y conserva la precisión de las celdas que alimentan la gráfica.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, **Panel de resultados** pliega la tabla, los estadísticos y la interpretación IA. **Umbral ≥** mide las superficies en Altitud, Pendiente D8, TRI e Hipsometría, selecciona anchuras en Dimensiones y filtra Geomorphons y Pfafstetter por la métrica activa. La selección se refleja en la gráfica, las vistas 2D y 3D y el GeoTIFF vinculado a QGIS conservando el encuadre.
- **Exportar Excel** reúne la tabla, la gráfica editable y la imagen en una hoja. **Guardar imagen** exporta la vista en PNG con el triple de píxeles por lado. Elegir un MDT de exportación más fino de 25 o 5 m recalcula la morfología, tabla, gráfica e imagen a la resolución seleccionada antes de guardar.
- En **Cuenca delineado → Morfología avanzada de la cuenca → Fondo → Sentinel-2**, la fecha de referencia admite **Antes** y **Después** (15 y 0 días al empezar). **Imagen** ofrece las adquisiciones UTC de la zona visible en 2D o 3D. La lista se actualiza al cambiar el intervalo o la vista y conserva la fecha elegida mientras esté disponible.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, el resaltado amarillo claro (`#fff3a8`) empieza con un **25 % de transparencia**. Las demás clases conservan sus colores. La tabla centra los encabezados y valores de las dos columnas derechas. Las superficies se muestran con tres decimales y los porcentajes con dos. **Transparencia del resaltado** permite ajustar el valor del 0 al 100 % en el gráfico, las vistas 2D y 3D y la capa de QGIS. En **SNCZI** e **IC-5.2** se mantiene el rosa claro con un **15 %** de transparencia inicial.

- **Cuenca delineado** ocupa el ancho mínimo de sus controles en la esquina superior derecha de QGIS. Las instrucciones y herramientas de localización preceden a las del punto de cierre. Al terminar el delineado, **Análisis de cuenca** se abre justo debajo con el mismo ancho exterior y se extiende hasta el límite del área útil, por encima de la barra de tareas.

- **Cuenca delineado → Fondo → Sentinel-2 · Color verdadero** permite elegir en **Imagen** una de las fechas UTC disponibles para el área visible. La consulta abarca de 1 a 90 días hacia atrás desde **Fecha final**, incluida. **Días de búsqueda** empieza en 15. Al cambiar el intervalo o la zona, se conserva la imagen si su fecha sigue disponible o se elige la más reciente. El fondo se carga en EPSG:25830 sin mover el mapa.

- **Morfología avanzada de la cuenca** separa la vista 2D y 3D del fondo. Añade relieve local, sombreado multidireccional, Google Relief y Sentinel-2 con fecha. El **Buffer** de anchura ajustable empieza en 1 km y permite ver el terreno alrededor de la divisoria. **Mayús** con arrastre añade giro sobre el eje de la vista 3D.

- La figura de **Morfología avanzada de la cuenca** gira libremente con el ratón en 2D y 3D. El arrastre vertical permite inclinar la perspectiva.

- Un clic de selección en QGIS conserva el encuadre. **Esc** retira los recuadros flotantes del complemento y recupera la herramienta anterior si hay un selector activo.

- En **Morfología avanzada de la cuenca**, la tabla va seguida de seis estadísticos para altitud, pendiente, TRI, hipsometría y anchuras, y de una interpretación IA automática. La interpretación se renueva al cambiar los intervalos o el MDT. Las curvas de nivel con equidistancia ajustable usan el MDT del dibujo en todas las variables.

- La gráfica de morfología aproxima los títulos a los ejes y muestra más marcas enteras según la anchura y la altura disponibles.

- En **Morfología avanzada de la cuenca**, el selector **MDT del dibujo** empieza con el MDT activo. Elige **25, 5 o 2 m** para preparar otra malla según la cobertura y el tamaño de la ventana. El relieve se actualiza en 2D, 3D y en la capa vinculada de QGIS. El análisis y sus estadísticas conservan su malla. La tabla compacta de la derecha deja más espacio a las figuras y a la gráfica.

- En **Cuenca delineado**, los tres botones de **Punto de cierre** y el desplegable **MDT de base** reducen su altura un 5 %.

- **Clasificación Cuencas** empieza en **No** al abrir **Cuenca delineado**.

- Al pulsar **HidroCAUMAX v.1.0**, las capas nuevas de **CAUMAX_CAPAS** quedan desmarcadas individualmente. Puedes activar cada capa desde el grupo. El orden, de arriba abajo, es **HidroCAUMAX · Capas de referencia**, **CAUMAX_CAPAS** y **Google Terrain** o el **Relieve sombreado · Topónimos IGN** si se activa como fondo. Volver a pulsar el logotipo conserva las capas que marcaste.

- En **Morfología avanzada de la cuenca → Altimetría 3D**, la perspectiva ajusta el detalle a la escala de pantalla y al zoom. La divisoria y los cauces se ven más definidos, el sombreado realza las laderas y el canto del terreno es más discreto. Las mediciones conservan la malla original y la selección sigue vinculada.

- En cierre libre, **SNCZI** e **IC-5.2**, **Ver en QGIS** muestra u oculta la capa de morfología sin eliminarla. Al ocultarla se pausa la selección en QGIS y se conserva la del visor.

- En **Cuenca delineado → Morfología avanzada de la cuenca**, el enlace con QGIS se activa al abrir el visor. Un clic en el mapa de QGIS, la vista 2D o 3D, la gráfica o la tabla actualiza la misma selección y conserva el encuadre. Pulsa **Esc** en el mapa de QGIS o desmarca **Seleccionar en QGIS** para recuperar la herramienta anterior. En **SNCZI** e **IC-5.2**, pulsa **Ver en QGIS** y luego **Seleccionar en QGIS**. Se retiran del mapa los recuadros del perfil y de la hipsometría.

- En **Cuenca delineado → Análisis de cuenca**, el selector ofrece **500, 100, 25, 5 y 2 m**, además de **200 m** cuando el delineado parte de MDT500. El MDT500 es nativo del IGN y el de 100 m promedia bloques de **4 × 4 celdas del MDT25**. Los proyectos anteriores recuperan su resolución guardada, incluidas las mallas de 1 y 0,5 m.

- En **Cuenca delineado**, **SHP de puntos** se abre dentro del selector. El cierre elegido se muestra con un marcador temporal en el mapa, sin incorporar capas ni grupos de referencia. Al abrir proyectos QGIS, se retiran los grupos antiguos **HidroCAUMAX · Referencias del cierre** creados por el selector y se conservan los archivos de origen.

- En **Cuenca delineado**, QGIS conserva las capas de relieve y altitud del MDT activo. Ambas usan un VRT que apunta al terreno en caché. Al cambiar de resolución se elimina el archivo de visualización anterior y el terreno sigue disponible. El grupo **D8** aparece desmarcado en penúltimo lugar, debajo de los resultados. Márcalo en QGIS para mostrarlo.

- En **Cuenca delineado**, **Nuevo punto cierre** limpia el delineado anterior y sus archivos de trabajo y abre el selector. **Borrar delineado** ejecuta la misma limpieza desde el selector y **Análisis de cuenca**, dejando el mapa listo para otra selección. Se conservan los proyectos `.hidrocuenca` guardados, las exportaciones y las capas de referencia o compartidas.

- En **Cuenca delineado → Análisis de cuenca**, **Suavizado divisoria** se sitúa debajo de los botones de acción y encima de la zona de progreso.

- En **Cuenca delineado → Análisis de cuenca**, el deslizador de transparencia junto a **Ver Malla** ocupa menos espacio y la resolución seleccionable más fina es **1 m**, según la cobertura.

- Si fallan las teselas de **Google Terrain** al cargar la cartografía de inicio o en **Cuenca delineado**, se activa **Relieve sombreado · Topónimos IGN**. El lienzo usa **EPSG:25830** y conserva el centro geográfico y la escala. **Limpiar** conserva el fondo de inicio cuando se ha activado el relieve del IGN. El grupo **CAUMAX_CAPAS** queda activado al cargarlo y cada capa conserva su visibilidad.

- Al cargar la cartografía de inicio en un lienzo sin encuadre, QGIS sitúa la vista sobre la Península y Baleares para mostrar Google Terrain. Si ya hay una vista de trabajo, la carga conserva su encuadre.

- En **Cuenca delineado → Supervisado**, la exploración pasa de 100 m a las mallas nativas del IGN de 200 o 500 m según la extensión y el coste de descarga. Si el clic cae junto a un cauce, sigue su conexión D8 antes de estimar el tamaño de la cuenca. Hasta 50 km² propone un cierre a 25 m. Las cuencas mayores conservan la malla explorada y se pueden afinar en **Análisis de cuenca → Resolución MDT**, con un paso a 200 m desde MDT500.
- En **Satélite → Lluvia radar → Línea temporal**, cada hora UTC distingue lluvia o eco, ausencia de señal detectable y datos insuficientes. Pulsa una observación para ver su imagen.
- **13. Hidráulica** abre con la divisoria, el MDT, la red D8 y el cierre en **Módulos HidroCAUMAX**. El menú **13. Hidráulica…** permite abrir una cuenca guardada.
- El visor web de la cuenca alterna entre planta **2D** y relieve **3D**, con escala vertical de **1,5×** y **2×** entre las opciones.

- Las selecciones vinculadas, los diálogos y la carga de resultados conservan el encuadre y el SRC del mapa de QGIS. **Vista inicial**, **Buscar localidad** y los controles de navegación permiten cambiar la vista.
- El P₀ interno se identifica en QGIS como **CLC-IGME**, **CLC-HYSOGs**, **SIOSE-IGME** o **SIOSE-HYSOGs**. El resultado SIOSE se muestra como GeoTIFF en milímetros. **Editar** abre el editor de celdas y **Rampa → Escala común de P₀…** fija la misma paleta y los mismos límites para comparar las fuentes.

- En **Cuenca delineado → Análisis de cuenca**, el deslizador de transparencia está junto a **Ver Malla** y el resumen morfométrico, bajo la fila de resoluciones. **Guardar cierre** y **Guardar divisoria** siguen a **Exportar D8**. **Nuevo punto cierre** vuelve al selector. Se retiran **Borrar** y **MDT local…** del diálogo.
- **Módulos HidroCAUMAX** reúne los accesos encima de **Manejo Proyecto**. En la red CAUMAX, el tramo negro habilita **Método racional** si la cuenca delineada es inferior a 50 km² y el violeta habilita **Capas de máximos**. Fuera de la red, siguen disponibles **Satélite** e **Hidrograma**.
- En **Revisar cierre**, **Aceptar cierre** tiene fondo verde claro. La comparación identifica las dos resoluciones, **Área MDT25** y **Área MDT100** en el delineado supervisado inicial cuando hay referencia y las resoluciones correspondientes al afinar.

- En **Análisis de cuenca → Resolución MDT**, se pueden descargar y componer cotas nativas del ICGC de **2 m, 1 m y 0,5 m** en Cataluña. Se comprueba la extensión completa y se revisa el cierre al refinar.

- **Relieve sombreado · Topónimos IGN** combina el sombreado, los nombres de lugares, las vías y la hidrografía. La casilla para conservar la malla de 5 m aparece al elegir **Calcular desde MDT05** si ya hay una red calculada en esa resolución.

- **Red de drenaje** muestra un engranaje para **Supervisado**, un edificio público para **Oficial MITECO** y una lupa sobre la malla para **Calcular desde MDT05**. Pulsa **i** para abrir la guía ilustrada y comparar el delineado directo con el refinado.

- En **Cuenca delineado**, los pasos tienen encabezados en negrita y las dos frases del segundo paso quedan alineadas. Los botones de cierre son verdes y más bajos. En **Análisis de cuenca**, la resolución se elige directamente en **Resolución MDT**. **Red de drenaje** ofrece **Supervisado**, **Oficial MITECO** y **Calcular desde MDT05**.

- **Cuenca delineado** abre en la esquina superior derecha de la ventana de QGIS. **Vista inicial** encuadra España peninsular. El mapa empieza en **Desplazar**. Pulsa **Con el ratón** para marcar el cierre y **Esc** para volver a la mano. **Clasificación Cuencas** muestra los tramos en cian y las subcuencas en rosa desde el WMS del MITECO. El fondo admite las capas del proyecto, Google y el relieve sombreado del IGN con topónimos y vías.

- **Revisar cierre** muestra los símbolos del mapa en la leyenda. Una línea amarilla discontinua une el clic con el cierre propuesto y se actualiza al recorrer el cauce. Las áreas y el desplazamiento usan coma decimal. Los cinco botones llevan iconos y **Cancelar** queda a la derecha.

- En **Morfología avanzada de la cuenca → Geomorphons**, explora diez formas del relieve con áreas y porcentajes en una gráfica y una tabla vinculadas al mapa 2D o 3D.

- En **Morfología avanzada de la cuenca → Pfafstetter · MITECO**, consulta la cuenca principal, las subcuencas y los ríos de la clasificación oficial española. El WMS identifica el cierre y dibuja el entorno. Las geometrías WFS permiten medir en QGIS la superficie y la longitud de cauce dentro de la divisoria. Pulsa una barra, una fila o el mapa para localizar el tramo. En la vista 3D independiente, usa **Hidrología → Consultar Pfafstetter**.

- En **Morfología avanzada de la cuenca**, elige la amplitud por variable y la equidistancia de las curvas de nivel. Pulsa una zona en 3D o 2D, el gráfico o la tabla para ver la misma selección en las tres vistas y la capa de QGIS. Los ejes muestran títulos y marcas enteras. **Análisis IA** permite revisar el resumen local antes de decidir si lo envías a Pollinations.

- En **Morfología avanzada de la cuenca**, usa la rueda y arrastra el mapa. **Encajar** recupera la vista completa. Elige **Google Satellite**, **Relieve MDT** o **Altimetría 3D** y gira la perspectiva. **Ver en QGIS** crea una capa cartográfica en planta que sigue la fila seleccionada y permanece al cerrar el visor.

- En **Cuenca delineado → Supervisado**, marca el punto. El MDT100 inicial usa la media de bloques de 4 × 4 cotas del MDT25. Revisa la red de 25 m, desplaza el círculo naranja con **Aguas arriba** o **Aguas abajo** y pulsa **Aceptar cierre**. En una confluencia, selecciona el ramal antes de subir. En **Análisis de cuenca → Resolución MDT**, elige una malla más fina según la cobertura y revisa el nuevo cierre. Si se cancela o se detecta una divisoria incoherente, se conserva la cuenca activa.

- **Cuenca hidrográfica** muestra el clic y el cauce propuesto antes de mover el cierre. Si faltan direcciones aguas arriba, identifica el hueco y evita abrir una divisoria truncada.

- **Cuenca hidrográfica** delimita primero con la red D8 oficial de 25 m en España y después descarga las cotas de la cuenca y su halo. **Calcular desde MDT05** genera el D8 con terreno nativo de 5 m para cuencas pequeñas. Ofrece elegir un cauce cercano si el punto marcado aporta muy poca superficie.

- **Cuenca hidrográfica** amplía el MDT de 25 m hacia los bordes que alcanza la cuenca, reutiliza el terreno descargado y comprueba la divisoria con una extensión mayor. **Nuevo punto** amplía también la cobertura cuando el MDT25 está activo. El análisis avisa si faltan cotas que impiden verificar la cuenca completa.

- En una secuencia de **AEMET PPI**, pulsa **Combinar AEMET + OPERA**. Descarga las intensidades de OPERA y reparte sus láminas en una malla fina con el patrón de AEMET. Permite generar lluvia en intervalos de 10 o 15 min, revisar los huecos y exportar el resultado a HEC-DSS.

- En **Satélite → Secuencia → Exportar HEC-DSS**, prepara la lluvia distribuida para ModClark en HEC-HMS. Exporta láminas en mm en un DSS-7, una ficha de mallas, un control de simulación en UTC y un informe de cobertura. Permite conservar la rejilla, alinear con un GeoTIFF o usar SHG.

- En **Satélite → Lluvia radar**, elige AEMET, OPERA o EURADCLIM. Se indican la institución, la unidad, la malla y el intervalo. OPERA descarga rásteres numéricos. Para EURADCLIM importa un archivo descargado desde Copernicus CDS.
- En **Satélite → Secuencia**, reúne de 3 a 120 imágenes. Puedes animar el mapa y la media de la cuenca, guardar los GeoTIFF y el CSV, exportar MP4 con FFmpeg y solicitar una interpretación por imagen y otra global.

- En **Cuenca delineado**, puedes usar **Con el ratón**, introducir **Coordenadas** con su SRC o elegir un registro en **SHP de puntos** y pulsar **Delinear cuenca**.
- Tras calcular la red D8 sobre el MDT de 25 m, se abre **Análisis de cuenca** con Morfometría, Lluvias Máximas, Umbral Po y Agroclimático. Puedes elegir 5 o 2 m según cobertura. **Satélite** e **Hidrograma** utilizan esa misma cuenca. Los análisis clásicos mantienen sus seis pestañas.
- El archivo `.hidrocuenca` conserva el MDT activo y el último cálculo IC-5.2 de esa divisoria. Si cambias el P₀, la lluvia o el período, pulsa **Método racional** para actualizar el caudal.
- **Usar cuenca delineada** en los dos menús de la barra identifica el área y el MDT. En el Método racional, **Guardar** y **Análisis Cuenca** conservan el proyecto de origen. El ajuste de HidroMET y la consulta puntual de las capas del SNCZI se guardan por separado. **Guardar Divisoria** identifica la celda del MDT cuando se puede verificar.
- **Satélite** permite aplicar el P₀ supervisado al análisis coincidente. **Hidrograma** recupera el episodio vinculado a la cuenca abierta y guarda los cambios del análisis junto con la simulación.
- En **Morfometría → Morfología avanzada de la cuenca**, mide el eje y las anchuras, selecciona intervalos de altitud, pendiente y TRI en el mapa y compara la hipsometría y la clasificación Pfafstetter modificada del MITECO. Puedes exportar PDF y CSV desde los tres accesos al análisis.
- En **Lluvias Máximas**, elige el período y el escenario del CEDEX. **Aplicar Ccc al Método Racional** guarda la elección para el próximo cálculo de cierre libre. **Capas de máximos** consulta el SNCZI en las coordenadas del cierre y muestra el perfil de la cuenca. Si el punto carece de dato, el cierre y el caudal IC-5.2 se conservan.
- El cierre libre admite también **1 m** donde haya datos originales disponibles y **0,5 m** si existe cobertura del servicio o se aporta un MDT local de esa resolución.
- **MDT de 2×2 m** busca hojas del CNIG en Descargas y en la carpeta de resultados MDT02. Comprueba los servicios autonómicos según la zona. Usa cotas de 2 m en Castilla y León, Navarra y Cataluña, y la media de cuatro cotas de 1 m en Andalucía, Euskadi y la Comunitat Valenciana. Si falta cobertura, consulta el aviso de hojas MTN25 y pulsa **Abrir MDT02 del CNIG…**. Tras descargarlas, vuelve a marcar 2 m o selecciona los archivos manualmente.
- **Nuevo punto** permite recolocar el cierre en la malla que estás viendo. Desmarca **Conservar MDT** para iniciar otra delimitación con el MDT25. **Exportar D8** guarda el terreno, las direcciones o las tres capas vectoriales en GeoPackage.
- En **Método racional** marca **Cuenca pequeña · MDT25** para calcular el caudal fuera de la red negra. La divisoria parte de la celda del clic. El proyecto conserva el MDT25 y las direcciones D8 sin cambiar el mínimo de área configurado en CAUMAX. Si el tiempo de concentración es de 15 minutos o menos, el programa avisa de que se necesita un cálculo por tramos.
- En **Funciones de distribución** de [HidroMET](https://hidromet-esp.streamlit.app), pulsa **Exportar para HidroCAUMAX**. En **Método racional**, junto al enlace a la serie histórica, pulsa el botón **HidroMET** con el icono azul oficial y abre el archivo `.hidromet`. Compara Gumbel, SQRT-ET máx y Log-Pearson III para tu periodo de retorno. Elige un ajuste, el máximo, la media o el mínimo.
- **CEDEX** sigue siendo la fuente inicial. Puedes editar Pd-T con cualquiera de las fuentes, borrar la sustitución para recuperar el valor de cálculo o volver a CEDEX desde el selector. El proyecto conserva los ajustes de la estación sin depender del fichero original.
- **SIOSE-AR** informa del avance de la descarga de recintos y reduce las consultas al servicio al recuperar la cobertura de la cuenca.
- **Satélite** y **Umbral P₀** de Método racional y Caudales máximos comparten el editor de polígonos. Cierra con doble clic o Intro y elige una clase de color o un valor en mm. Esc cancela el trazo. En el ráster de P₀ se incluyen las celdas válidas cuyo centro queda dentro. El historial viaja con la copia editada en el proyecto `.hidrocuenca`.
- En **Supervisada → Por polígono**, dibuja a mano alzada o por puntos. Con **Seguir borde**, haz clic dentro de un polígono, sal y vuelve a entrar. El contorno se cierra entre los cruces. Revisa la figura antes de aplicar la clase.
- El **Historial de polígonos** relaciona cada fila con un contorno numerado. Puedes localizarlo, modificar su clase, revertirlo o recuperarlo. **Guardar satélite** conserva el historial en el `.hidrosatelite`.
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
