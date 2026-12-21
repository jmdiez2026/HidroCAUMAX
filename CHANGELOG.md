# HidroCAUMAX 1.0.281 · Satélite, P₀ externo y ventanas de consulta (21/12/2026)

- En Satélite, **Clasificar imágenes** muestra la propuesta automática y compara el P₀ inicial con el posincendio. La vinculación comprueba la divisoria aunque haya cambiado el identificador de la capa. **Vincular cuenca…** permite leer los datos de un proyecto compatible sin cambiar el mapa.
- **Guardar satélite** reúne la consulta y la revisión en un archivo `.hidrosatelite`. Si ha terminado el cálculo, incluye ambos GeoTIFF de P₀. **Abrir** también recupera consultas `.hidrosat` y revisiones anteriores. Los umbrales archivados siguen visibles durante la reconexión.
- **Umbral Po** admite un GeoTIFF externo de una banda en EPSG:25830, con rampa predeterminada y media ponderada por superficie válida.
- En Windows, al minimizar una consulta de Máximos, Método racional o su análisis de cuenca, puedes mover la barra, fijarla con la chincheta y restaurarla con doble clic.
- En Clark y ModClark, el botón superior **Guardar** conserva el episodio en el proyecto `.hidrocuenca`. Se retira el botón inferior **Exportar ZIP**.

# HidroCAUMAX 1.0.277 · Cuenca y episodio en un solo proyecto (20/12/2026)

- En Clark y ModClark, **Guardar** y **Abrir** permiten retomar un episodio completo desde un único archivo `.hidrocuenca`. Se conservan la malla, los umbrales de partida y ajustados por humedad, el pluviograma, las fechas y las series calculadas. Las cuencas anteriores y los ZIP editables siguen siendo compatibles.
- El botón inferior **Exportar ZIP** prepara una copia opcional de tablas y capas. Se elimina el botón de restauración del umbral.
- La fila de fechas incluye los intervalos y su duración. Las horas y el número de isocronas comparten la segunda fila. El resumen de lluvia ocupa una línea y la casilla de lluvia acumulada se sitúa dentro del gráfico.
- El recálculo automático se activa de inicio y conserva la elección de cada episodio.

# HidroCAUMAX 1.0.276 · Instalador para Windows (20/12/2026)

- El instalador EXE distribuye las funciones de la versión 1.0.275 en el perfil `default` de QGIS 3 y registra el desinstalador en Windows.
- El desinstalador conserva los datos de `C:\HidroCAUMAX`, las copias de seguridad y el complemento oficial CAUMAX.
- Se mantiene la instalación por ZIP desde QGIS.

# HidroCAUMAX 1.0.254 · Guardar proyecto y cálculo desde Clark y ModClark (19/12/2026)

- Se recupera la apertura de la ventana y del gráfico de hidrogramas. «Umbral P₀» aparece junto a Tc, C y K. Al cambiarlo solo se modifica Clark estándar. ModClark distribuido mantiene su ráster.
- «Guardar proyecto» utiliza la cuenca seleccionada de IC-5.2 o SNCZI. Cuando se abre desde archivo, permite guardar una copia del proyecto original, con sus datos de cuenca. «Guardar» junto a «Calcular» crea el ZIP del episodio. «Exportar Hidrograma» conserva la exportación a carpeta. Los botones tienen iconos a la izquierda.
- Se distinguen las escorrentías de ambos métodos en la gráfica y al mover el ratón. Se recuperan la selección con Alt, la copia tabulada, la lectura de CSV de ModClark con K uniforme y la duración exacta de los bloques a pesar del redondeo visual. La agrupación D8 incluye el límite superior de cada clase como el ráster de isocronas.
- Las medias de P₀ por grupo hidrológico y el valor aplicado se presentan en texto normal. Se prueba el cambio de fuente y la retirada del recorte temporal.
- Pruebas de apertura, guardado del proyecto y del ZIP, cálculo y recuperación de rásteres en QGIS con datos de ensayo. El caso Basturs de Clark da 10,05 m³/s con las entradas de traslado tabuladas y 10,06 m³/s sin redondeos intermedios.

# HidroCAUMAX 1.0.253 · Umbral P₀ visible y retirada de Clark D8 independiente (19/12/2026)

- Se conserva el control editable «Umbral P₀» de dos decimales y se hace explícitamente visible en la fila de parámetros junto a Tc, C y K. Se fijan anchos mínimos de 105 px por columna y un fondo suave para distinguir el campo editable.
- El campo se autocompleta desde el P₀ medio de la fuente activa. Clark estándar HEC usa el valor escalar editable; ModClark distribuido mantiene su P₀ rasterizado por celda.
- Se elimina la casilla «Clark · isocronas D8» y su selección independiente de la interfaz. La lectura D8 se mantiene internamente para el traslado y el tiempo de viaje de ModClark distribuido.
- Las isocronas Clark siguen disponibles para Clark estándar HEC y las capas de tiempo de viaje para ModClark.
- Se actualizan las pruebas de interfaz para comprobar la presencia del campo P₀, los dos métodos visibles y el uso del umbral escalar.

# HidroCAUMAX 1.0.252 · Umbral P₀ editable en Clark / ModClark (19/12/2026)

- Se añade «Umbral P₀» en «Configuración del modelo», con dos decimales, unidad mm y flechas de incremento/decremento de 0,50 mm.
- Al seleccionar una cuenca, el campo toma automáticamente el P₀ medio de la fuente activa de Análisis Cuenca. Si no hay P₀ válido, se muestra 0,00 y el control queda deshabilitado.
- El valor editable se pasa como P₀ escalar a `solve`; Clark estándar HEC y Clark-D8 aplican ese umbral uniforme. Se valida como finito y no negativo.
- ModClark distribuido conserva el P₀ rasterizado por celda y calcula su media espacial propia; el campo escalar no sustituye ni homogeneiza el ráster. El tooltip explica esta distinción.
- Modificar P₀ invalida el cálculo vigente. El P₀ usado queda registrado en los metadatos y resultados.
- Se amplían las pruebas para el valor inicial, dos decimales y la aplicación independiente del P₀ escalar en Clark frente al P₀ distribuido de ModClark.

# HidroCAUMAX 1.0.251 · Identificación de cuenca y actualización (19/12/2026)

- La etiqueta «Cuenca de Análisis Cuenca» se simplifica a «Cuenca de Análisis».
- Cada opción del desplegable muestra superficie, resolución del MDT en formato ancho×alto y P₀ medio vigente. Añade la procedencia del P₀ y el NC equivalente calculado con NC = 5080/(P₀ + 50,8), redondeados a dos decimales.
- La procedencia se expresa de forma legible: «interno HidroCAUMAX» para CLC, «SIOSE-AR · HidroCAUMAX», «MITECO 500 m» o «AdrlBallesteros». Cuando P₀ no está disponible, se indica expresamente y no se inventa un NC.
- «Actualizar datos» pasa a llamarse «Actualizar» y recibe un icono de recarga nativo del tema QGIS, con alternativa Qt, de 16 px.
- Se actualizan los mensajes de ayuda y se incorporan pruebas para el texto del desplegable, P₀, NC e icono.

# HidroCAUMAX 1.0.250 · Botones Calcular y Guardar cálculo (19/12/2026)

- «Calcular hidrogramas» pasa a llamarse «Calcular». Se reduce aproximadamente un 5 % la altura de los botones principales de acción.
- Se elimina el botón visible «Cancelar»; las tareas siguen pudiendo cancelarse al cerrar el diálogo.
- Se añade «Guardar» junto a «Calcular». Propone por defecto la carpeta persistente `HidroCAUMAX/Hidrogramas` y un nombre basado en la fecha/hora inicial del episodio; el usuario elige el nombre del archivo.
- El guardado genera un ZIP único con series temporales, balance, metadatos del aguacero y del cálculo, curvas/intervalos tiempo-área y productos espaciales GeoTIFF/GPKG cuando corresponden. Se construye en temporal y sustituye atómicamente el destino, con confirmación antes de sobrescribir y cancelación segura.
- «Guardar» solo está disponible cuando hay un cálculo vigente y se deshabilita durante las tareas. Los iconos de «Calcular» y «Guardar» quedan pendientes de elección del usuario entre tres modelos.

# HidroCAUMAX 1.0.249 · Iconos de controles de animación ModClark (19/12/2026)

- Se aplica el modelo A de iconos a los controles de animación: icono cartográfico/zoom a capa en «Mostrar en QGIS», triángulo de reproducción en «Reproducir» y cuadrado de parada en «Detener».
- Se mantienen los títulos, las señales y el comportamiento de los botones. Los iconos usan recursos nativos de QGIS/Qt y tamaño de 16 px; el icono cartográfico dispone de alternativa estándar si el tema no proporciona el recurso.
- Se añaden comprobaciones de presencia y tamaño de los iconos en las pruebas de animación.

# HidroCAUMAX 1.0.248 · Botones espaciales contextuales por método (19/12/2026)

- En la esquina superior derecha de «Tiempo–área», «Cargar isocronas en QGIS» se muestra cuando el resultado incluye Clark estándar o Clark D8.
- «Tiempo de viaje D8 en QGIS» se muestra cuando el resultado incluye ModClark distribuido.
- Si Clark y ModClark se calculan juntos, se muestran ambos botones; cada uno conserva su función independiente y carga sus productos directamente en QGIS, sin pedir carpeta.
- Cuando se invalida el cálculo, ambos botones se ocultan hasta disponer de nuevos resultados. Durante una tarea se deshabilitan y recuperan su estado al terminar.
- Se añaden pruebas para los escenarios Clark, ModClark y cálculo combinado.

# HidroCAUMAX 1.0.247 · Isocronas Clark directamente en QGIS (19/12/2026)

- Se conserva «Cargar isocronas en QGIS» y se traslada a la pestaña «Tiempo–área», junto al botón de tiempo de viaje D8. Se habilita cuando se ha calculado Clark HEC o Clark con isocronas D8.
- La acción ya no llama a la exportación general ni solicita una carpeta. Genera las capas en el directorio persistente de resultados de HidroCAUMAX y las carga directamente en el grupo «HidroCAUMAX · Hidrogramas» de QGIS.
- Si está calculado Clark HEC, carga las isocronas espaciales orientativas derivadas de la función tiempo–área (se identifican como orientativas, no como tiempos físicos). Si está calculado Clark D8, carga las isocronas basadas en el tiempo de viaje D8. Si ambos métodos están presentes, incorpora ambas capas.
- Se evita volver a añadir una capa si ya está cargada desde la misma ruta. La capa de isocronas queda visible y se ajusta la vista de QGIS a su extensión.
- Se añaden pruebas para verificar la ubicación del botón y que la carga de isocronas no abre diálogos de selección de carpeta.

# HidroCAUMAX 1.0.246 · Eje de caudal y tabla compacta en comparación (19/12/2026)

- En «Comparar hidrogramas», el título del eje vertical pasa a ser «Caudal (m³/s)», dispuesto verticalmente.
- Las marcas del eje Y se generan con intervalos numéricos adaptativos y mayor densidad. Las etiquetas son enteras o muestran un decimal como máximo.
- La tabla conserva los encabezados y reduce sus anchos. Los caudales se muestran con un máximo de dos decimales, sin ceros finales; se evita estirar las columnas hasta ocupar todo el ancho disponible.
- Se mantiene la comparación temporal original, sin interpolación ni modificación de los hidrogramas.

# HidroCAUMAX 1.0.245 · Gráfica tiempo-área y botones de exportación/QGIS (19/12/2026)

- La gráfica Tiempo–área incorpora eje vertical «Área (km²)», divisiones enteras adaptativas y una densidad mayor de marcas. El eje horizontal etiqueta el centro de cada intervalo/columna, con valores enteros o un decimal como máximo.
- La leyenda permite activar/desactivar cada método mediante clic; las series ocultas dejan de dibujarse y de intervenir en la consulta por hover.
- La amplitud del histograma se limita a minutos enteros.
- «Exportar CSV / GeoTIFF / GPKG» pasa a llamarse «Exportar Hidrograma», con fondo verde, y se sitúa arriba a la derecha de la pestaña Hidrogramas.
- «Tiempo de viaje D8 en QGIS» permanece en Tiempo–área y genera/carga directamente los rásteres en QGIS sin selector de carpeta. Los archivos se guardan en el directorio persistente de resultados de HidroCAUMAX.
- El icono del botón Exportar Hidrograma queda pendiente de elegir entre tres propuestas visuales.

# HidroCAUMAX 1.0.244 · Tabla temporal copiable y pestaña Resumen (19/12/2026)

- La pestaña «Balance y máximos» cambia a «Resumen».
- La tabla «Series temporales» usa los encabezados Intervalo, Precipitación (mm), Clark-Escorrentía (mm), Clark-Caudal (m³/s), ModClark-Escorrentía (mm) y ModClark-Caudal (m³/s). Si se calcula también Clark D8, se añaden sus dos columnas sin ocultar resultados.
- Los valores numéricos se muestran con un máximo de dos decimales, sin ceros finales; tipografía normal sin negrita y anchos compactos.
- La tabla permite seleccionar celdas, filas y columnas, rangos de columnas arrastrando por el encabezado y selección aditiva con Alt. Ctrl+C copia la selección al portapapeles en formato tabulado para pegar en Excel u otras aplicaciones; al copiar columnas completas se incluyen sus encabezados.
- Se actualizan las pruebas de interfaz para verificar etiquetas, precisión, selección y copia.

# HidroCAUMAX 1.0.243 · Tooltips diferenciados en pluviograma e hidrograma (19/12/2026)

- La leyenda superior cambia «Lluvia total» por «Precipitación».
- El hover sobre el panel superior muestra intervalo y tiempo central, precipitación (mm) y escorrentía efectiva (mm).
- El hover sobre el panel inferior muestra el mismo intervalo y tiempo central, más el caudal (m³/s) de cada hidrograma calculado, por ejemplo Clark estándar y ModClark distribuido.
- La selección temporal sigue vinculada a la tabla y la guía vertical sincroniza ambos paneles. Al salir del gráfico se limpia el tooltip.
- Se añaden pruebas de interfaz para verificar la lectura independiente de los dos paneles. No se modifican los cálculos.

# HidroCAUMAX 1.0.242 · Rediseño del panel Clark/ModClark (19/12/2026)

- Se reorganiza la entrada del episodio en dos paneles apilados y a todo el ancho: «Configuración del modelo» y «Pluviograma de cálculo».
- La configuración integra métodos, Tc/C/K, fecha y hora de inicio/final, parámetros de lluvia manual, intervalo de cómputo, clases de isocronas, recesión y fin de simulación en una rejilla compacta de cuatro columnas.
- El pluviograma dispone a la izquierda el selector de origen, resumen, opción acumulada y gráfico; a la derecha, tabla editable y acciones para vaciar/pegar datos. Se conservan las señales de sincronización entre tabla y gráfico.
- Se amplía moderadamente el espacio vertical asignado a la entrada para mostrar ambas secciones sin el diseño anterior en dos columnas. Sin cambios en las ecuaciones ni en los datos de cálculo.

# HidroCAUMAX 1.0.241 · ModClark único y precisión del intervalo (19/12/2026)

- Se elimina la opción «ModClark · P₀ distribuido» con almacenamiento K uniforme. Queda una sola casilla, «ModClark distribuido», que ejecuta la formulación espacial: P₀ por celda, traslado D8 y Kᵢ = C · tᵢ, con tᵢ = Tc · Dᵢ/Dmáx.
- La antigua opción «ModClark · Kᵢ distribuido» deja de presentarse como variante separada y pasa a ser el único ModClark disponible. Se conserva el cálculo, el ráster Kᵢ, la animación espacial, la exportación y la comparación con Clark.
- Se elimina del motor la rama anterior de ModClark con K uniforme. La interfaz, los nombres de resultados, la animación y las pruebas quedan alineados con el método único.
- El intervalo de cómputo se configura y muestra con un máximo de dos decimales en minutos.

# HidroCAUMAX 1.0.240 · Retirada del resumen superior de cuenca (19/12/2026)

- Se elimina el recuadro informativo situado debajo del selector «Cuenca de Análisis Cuenca» en el diálogo Clark/ModClark. Desaparecen de esa posición el resumen de superficie, P₀ inicial, NC equivalente, cobertura y disponibilidad de ráster.
- La captura del contexto, la habilitación de Clark, ModClark y las variantes D8/Kᵢ, y todos los cálculos permanecen sin cambios. La información de estado operativo sigue comunicándose en los controles y mensajes propios del diálogo.
- Se actualiza la prueba de interfaz para verificar que el recuadro ya no se crea y que ModClark sigue habilitándose cuando hay P₀ y direcciones D8.

# HidroCAUMAX 1.0.239 · Ajustes de gráficos de hidrogramas (19/12/2026)

- El pluviograma identifica el eje vertical como «Volumen (mm)» y muestra sus marcas con un máximo de un decimal. Las columnas de lluvia usan azul más intenso; la escorrentía efectiva común a Clark y ModClark se representa una sola vez en rojo vivo y con una única entrada «Escorrentía» en la leyenda.
- El gráfico inferior identifica el eje como «Caudal (m³/s)» y limita las etiquetas numéricas a enteros o un decimal. Se mantienen las curvas y leyendas diferenciadas de los hidrogramas Clark y ModClark.
- Cambio exclusivamente visual: no altera pluviograma, pérdidas, traslado, laminación, ordenadas ni resultados hidrológicos.

# HidroCAUMAX 1.0.238 · ModClark Kᵢ distribuido y tiempo de viaje D8 (19/12/2026)

- Cuarta opción experimental, desactivada inicialmente. P₀ por celda, tᵢ = Tc · Dᵢ/Dmáx y Kᵢ = C · tᵢ. Embalse lineal trapezoidal por celda con subpasos locales cuando Δt > 2Kᵢ. El cierre sin almacenamiento aporta directamente. Los caudales son medias de intervalo.
- Animación de aportaciones y almacenamiento, comparación y exportación de ki_modclark_h.tif. En Tiempo–área se muestran Dmáx y la velocidad media implícita. El botón Tiempo de viaje D8 en QGIS carga los rásteres de tiempo, distancia y, cuando procede, Kᵢ.
- Se mantiene ModClark uniforme. El cálculo experimental limita el producto de celdas e intervalos a 250 millones. La formulación requiere validación con datos observados.

# HidroCAUMAX 1.0.237 · Recesión, P₀ local e histograma HEC (19/12/2026)

- Recesión automática Tc + n · K con n = 5, incremento unitario y opción de fin manual.
- ModClark completa huecos con la media aritmética de las vecinas D8 válidas dentro de la cuenca en rondas simultáneas. La cobertura original, las celdas completadas y las rondas quedan documentadas. Una zona desconectada sin P₀ válido detiene el cálculo.
- Tiempo–área se abre en columnas con la amplitud inicial del pluviograma, editable. Comprobación HEC de 3,10 km² y Tc = 1 h en diez franjas de 6 min.

# HidroCAUMAX 1.0.236 · Clark y ModClark (19/12/2026)

- K = C · Tc identifica el almacenamiento en el diálogo, los avisos y la animación. El JSON añade K_h y C_K_Tc y mantiene las claves anteriores por compatibilidad.
- Panel más compacto con Tc, C y K en una fila.

# HidroCAUMAX 1.0.235 · Clark y ModClark (19/12/2026)

- C se inicia en 0,213 con tres decimales. Sigue siendo editable y R se calcula como C × Tc.

# HidroCAUMAX 1.0.234 · Periodo de lluvia e intervalos de Clark y ModClark (19/12/2026)

- Dos calendarios y dos selectores HH:mm. En modo manual se propone una hora del mismo día. Las fechas finales de los bloques sintéticos proceden del aguacero original.
- En modo manual se puede fijar el número de intervalos o su duración en minutos. La tabla genera las fechas y admite pegar únicamente los mm. Si sobra tiempo se crea un último intervalo más corto. Los intervalos secos se indican con 0. Al reducir filas se conservan temporalmente las precipitaciones ocultas hasta vaciar o importar otra serie.
- El paso de cálculo se propone en minutos a partir del intervalo de lluvia y se puede editar. El número inicial de clases de isocronas es Tc dividido entre dicho intervalo, redondeado al entero más próximo (mínimo 1). Para series irregulares se toma el primer intervalo.
- La simulación puede incluir automáticamente Tc + 10R de recesión o terminar en la fecha elegida, ajustada al siguiente paso completo. El periodo de lluvia permanece independiente.

# HidroCAUMAX 1.0.233 · Inicio del pluviograma de Clark/ModClark (19/12/2026)

- La tabla de precipitación incorpora la fila gris 0 con la fecha/hora de inicio y precipitación vacía. Es informativa y no editable; no cuenta como intervalo ni se incluye en el copiado, pegado o cálculo de lluvia. Se actualiza al cambiar el inicio en ambos modos.
- Mantiene la numeración temporal y la correspondencia entre gráfico y tabla, incluso cuando hay filas de entrada manual vacías intermedias.

# HidroCAUMAX 1.0.232 · Precisión visible de Clark/ModClark (19/12/2026)

- Tc, C y R muestran tres decimales con coma. R se sigue calculando como C·Tc a partir de los valores editables; sólo su presentación se redondea a tres decimales.
- La tabla de entrada usa «Precipitación (mm)» y muestra dos decimales con coma en ambos modos. La precisión de las lluvias introducidas o importadas no se modifica al mostrarlas.

# HidroCAUMAX 1.0.231 · Visor de pluviograma Clark/ModClark (19/12/2026)

- Visor de entrada con triple altura (234–285 px) en modos sintético y manual. Casilla «Pluviograma acumulado» desactivada inicialmente; curva naranja sobre barras azules, con escala propia en milímetros y acumulación desde cero sobre los intervalos reales.
- La selección de tabla y cursor siguen vinculados; el tooltip muestra la lluvia incremental y, si se activa la casilla, la acumulada al final del intervalo. El cambio es sólo de visualización y no invalida ni altera los hidrogramas o las series de entrada.
- Separador vertical ajustable entre los parámetros y los resultados, con desplazamiento para las ventanas pequeñas. Se conserva copiar/pegar y la edición manual.

# HidroCAUMAX 1.0.230 · SIOSE AR: recuperación de teselas y validación real (19/12/2026)

- El WFS consulta las teselas y subdivisiones por niveles, sin bloquear las regiones restantes detrás de una tesela con fallo persistente. En reintentos, las teselas previamente fallidas se aplazan hasta verificar las nuevas y recuperar las completas de la caché. Se conservan las páginas verificadas y se comunica cuántas teselas están completas y cuántas quedan pendientes o por subdividir.
- El límite de tiempo/peticiones/descarga no genera un mosaico final parcial ni autoriza el P₀. No se modifica la exigencia de cobertura ni se rellenan celdas sin datos.
- Herramienta independiente de validación técnica de P₀ con MDT, SIOSE AR y grupos hidrológicos reales, sobre una cuenca guardada o una delimitación nueva. Comprueba balance de superficies y valores, reconstrucción desde disco y diagnóstico NoData. Distingue las equivalencias provisionales y no fuerza clases sin revisar. Incluye prueba de consistencia sintética y ejecución externa optativa; la comprobación empírica completa sigue pendiente de los servicios cartográficos y datos originales.
- 234 pruebas automatizadas locales superadas, incluidos los casos de fallo persistente de la primera tesela y presupuesto agotado con recuperación posterior. No se modifican las ecuaciones hidrológicas ni las demás fuentes de P₀.

# HidroCAUMAX 1.0.229 · SIOSE AR: auditoría de cobertura de P₀ (19/12/2026)

- Se conserva la revisión de equivalencias nativas de frutales, algarrobo y abandono integrada en main, con la recuperación WFS y alternativa GeoPackage original.
- SIOSE AR distingue cobertura vectorial de cobertura válida del P₀. El índice de clases incorpora una banda diagnóstica con una causa principal por celda sin P₀: grupo hidrológico, pendiente, cubierta incompleta/conflictiva, solapamiento incompatible o equivalencia/otro dato. Se informa de la superficie afectada en la cuenca y puede visualizarse en QGIS.
- Si la cobertura válida es inferior al 99 % (criterio operativo, no normativo), el P₀ medio parcial no se transfiere automáticamente al Método Racional ni a Clark/ModClark. La autorización explícita es revocable y se guarda con el resultado y elección de grupos; un recálculo la invalida. No se rellenan celdas sin datos. Si no hay celdas válidas se conserva el diagnóstico, pero no se publica ni aplica un P₀.
- Se mantiene la consulta con las otras fuentes de P₀ sin cambios de ecuaciones. Ensayos sintéticos de QGIS, cobertura, permisos y recuperación WFS; sigue pendiente el ensayo empírico sobre una cuenca real completa con datos oficiales.

# HidroCAUMAX 1.0.228 · SIOSE AR: recuperación WFS y alternativa nativa (19/12/2026)

- SIOSE AR: la consulta automática sin buffer descarga solo las teselas que intersectan la divisoria, con margen geométrico conservador. Mantiene los checkpoints rectangulares ya descargados; los inventarios finales recortados por máscara se identifican con su geometría para no confundir cuencas de igual envolvente.
- Las excepciones OWS/HTML y el XML incompleto con HTTP 200 ahora reintentan la misma página, sin registrar respuestas defectuosas. El estado distingue «WFS no disponible», «Cobertura insuficiente» y «Revisar uso».
- El menú de SIOSE AR permite abrir un GeoPackage original o descargar las provincias oficiales; la selección nativa es explícita, conserva sus códigos y exige revisar las equivalencias antes de calcular. No depende del WFS de cubiertas. Si se solicita buffer, se verifica su cobertura por separado y no se reutiliza como completa una caché que solo cubra la cuenca. El recálculo automático exige cobertura vectorial ≥99 %; los cálculos parciales manuales requieren confirmación.
- Incluye la revisión de viñedos y olivares abandonados ya integrada en main: perfiles tabulados coincidentes, condiciones de abandono explícito, conservación de grupos A–D y de la tabla SNCZI. No se modifican las ecuaciones hidrológicas.
- Ensayos reproducibles con fallo 503, respuestas incompletas, teselas fuera de divisoria, buffer, cambio de MDT sin red y GeoPackage sintético. Sigue pendiente el ensayo con datos oficiales completos de una cuenca real y el servicio IGN operativo.

# HidroCAUMAX 1.0.227 · Animación ModClark espacialmente distribuida (19/12/2026)

- Animación QGIS de ModClark: P₀ distribuido, retardos fraccionarios de la malla D8 de la simulación y almacenamiento lineal R aplicado a la aportación original de cada celda. Caudal aportado al cierre (m³/s por celda) por defecto.
- Variables espaciales: escorrentía enrutada incremental y acumulada (mm), volumen aportado acumulado (m³/celda), escorrentía trasladada antes de R incremental y acumulada (mm), almacenamiento (m³/celda). Se conservan las variables de generación local y pérdidas P₀ y las animaciones Clark. Los valores enrutados se representan en la ubicación de origen, no como una lámina hidráulica propagada.
- Leyenda fija durante el episodio, unidad de cada magnitud, sincronización con el símbolo de cierre y el intervalo de cálculo. Estado de almacenamiento por celda y salto temporal mediante la respuesta del reservorio, sin construir un cubo espacio-temporal permanente.
- Pruebas numéricas y de QGIS: sumas espaciales por intervalo iguales al hidrograma, los volúmenes y el almacenamiento de la simulación; avance, retroceso, retardo fraccionario, lluvia nula y límite Δt=2R. No se modifican las ecuaciones del cálculo de hidrogramas.

# HidroCAUMAX 1.0.226 · Supervisión de incendios y P₀ por selección (19/12/2026)

- Satélite: iconos multicolor modelo A en las acciones solicitadas y en la revisión de incendios. Fondo Sentinel-2 color natural de la fecha exacta de A o B; B por defecto, selección exclusiva y transparencia visual de las clases (0–100 %).
- El diálogo de revisión elimina la fila de consultas FIRMS, referencias GeoTIFF/vectoriales y Copernicus EMS. Conserva la lectura de la procedencia histórica de revisiones guardadas; no modifica las clases ni la evaluación hidrológica.
- Umbral P₀: selección única desactivable; MITECO es la opción inicial únicamente en una nueva consulta de MDT de 500 m. Se calcula la fuente elegida, no las cuatro a la vez. Resultados sin resaltado rojo en negrita. Al desmarcar, se retiran los recortes de trabajo y sus archivos registrados si no están protegidos o referenciados. No se eliminan fuentes oficiales, exportaciones ni proyectos guardados.
- SIOSE-AR: los errores temporales del WFS reintentan la misma página hasta COUNT=1, conservan páginas y teselas comprobadas y subdividen de forma acotada. Botón de reintento sin cambiar la cuenca. Integración de las equivalencias de pastizal/matorral de la rama principal; el servicio externo y la cobertura completa de una cuenca real siguen condicionando la obtención de P₀.

# HidroCAUMAX 1.0.225 · Iconos de Meteorología y refinamiento SIOSE (19/12/2026)

- Satélite: modelo C confirmado para los diez productos de Meteorología. Se mantienen los modelos A de Forestal y B de actualizar divisoria.
- Se incorporan los refinamientos de equivalencias SIOSE-AR ya integrados en la rama principal: depósitos mineros (123), zonas verdes de golf (102), perfiles funcionales 114/130 y documentación de matrices y validación. Sigue pendiente la validación empírica de P₀ en una cuenca real completa.

# HidroCAUMAX 1.0.224 · Ajustes de Satélite e iconos (19/12/2026)

- Divisoria: icono en color modelo B y paso de buffer de 100 m.
- Fechas: Desde (A) y Hasta (B) inicializadas al día actual, búsqueda alrededor de cada fecha activada ±10 días. Fechas iguales consultan una sola ventana y habilitan únicamente Escenario A; fechas distintas permiten comparar. Cargar en QGIS queda desactivado inicialmente.
- Visor: botones de modo y zoom al 95 % de su altura original; etiquetas Escenario A y Escenario B. Contexto de la cuenca antes de Lluvia previa, incluso durante consultas simultáneas. Se conservan las convenciones del dNBR.
- Forestal: modelo A confirmado; Meteorología: tres iconos originales por cada producto (30 en total), modelo A inicial mientras se confirma la selección.
- 98 pruebas de regresión superadas en QGIS/PyQt/GDAL, incluidas clasificación y supervisión de incendios, P₀, SIOSE-AR y Clark/ModClark.

# HidroCAUMAX 1.0.223 · Fondo Sentinel-2 e iconos forestales (19/12/2026)

- Revisión de incendios: casilla opcional Sentinel-2 Color natural B, con imagen de la fecha exacta de B (incluso si se intercambian A/B) y las adquisiciones identificadas en el manifiesto. El fondo se extiende al margen visual, la clasificación se superpone con transparencia y se guarda un GeoTIFF de contexto en caché. Sin alteración de la propuesta, supervisión, máscaras ni P₀. Si no consta el manifiesto, se indica la fecha posterior; no se solicita una fecha alternativa.
- Ámbito Forestal: seis iconos de producto, con tres modelos originales para cada uno y lámina de selección. Modelo A inicial provisional; Meteorología no cambia.
- Pruebas Qt/GDAL de la fecha, caché y superposición de fondo, y de los seis iconos de cada producto.

# HidroCAUMAX 1.0.222 · Comparación y animación Clark/ModClark (19/12/2026)

- Pestaña Comparar hidrogramas: carga dos CSV de resultados (selecciona el método si contienen varios), curvas azules, tiempos desde el inicio de cada episodio, tabla sincronizada y sin interpolar datos.
- Pestaña Animación QGIS: fotogramas incrementales/acumulados de escorrentía y pérdidas según el P₀ medio o distribuido de la simulación, MDT de referencia si existe, avance y velocidad configurables. El símbolo del cierre muestra el caudal enrutado y sincroniza la gráfica/tabla. Las pérdidas no son exclusivamente infiltración y la generación local no representa una lámina propagada. Si el usuario borra una capa de animación, no se recrea.
- Pruebas de balance local, comparación CSV y fotogramas reales en QGIS, incluida la eliminación manual de una capa.

# HidroCAUMAX 1.0.221 · Pluviograma, gráficos e isocronas (19/12/2026)

- Clark/ModClark: tabla de lluvia incremental con fechas, edición, copia y pegado de una o dos columnas, vista previa enlazada y resumen de total, duración e intensidad máxima. El pluviograma sintético se muestra completo y es de sólo lectura.
- Gráficos: escorrentía en rojo, hidrogramas azules diferenciados por trazo, decimales con coma y eje temporal configurable (30 minutos de inicio); selección sincronizada entre gráficos y tablas.
- Tiempo–área: curvas acumuladas y columnas en km², amplitud configurable independiente del paso de cómputo, tabla y CSV por intervalos. Clark HEC exporta una aproximación cartográfica mediante distancia recta y cuantiles de la curva teórica; no es una simulación física de tiempos de viaje. D8 conserva sus isocronas originales.

# HidroCAUMAX 1.0.220 · Apertura de proyectos desde Clark y Método Racional (19/12/2026)

- Clark/ModClark: «Abrir proyecto» recupera una consulta JSON o .hidrocuenca sin tener abierto Análisis Cuenca. Usa la resolución activa, P₀ seleccionado y sus datos espaciales, Tc y el aguacero de bloques guardado; si falta el ráster, no ofrece ModClark, y si falta lluvia sintética permite pegar la lluvia manual.
- Método Racional: «Abrir» con icono de carpeta en la primera fila inferior junto al logotipo GEA. Se compactan los botones en las dos filas. El selector valida el proyecto antes de cerrar la consulta actual, y cancelar no modifica la consulta.

# HidroCAUMAX 1.0.219 · Etiqueta de grupos hidrológicos (19/12/2026)

- En Umbral Po, la etiqueta «Aplicar al cálculo» pasa a «Aplicar». No se modifica la selección ni el criterio de cálculo.

# HidroCAUMAX 1.0.218 · Periodo de retorno inicial y validación real SIOSE-AR (19/12/2026)

- Método Racional: T=25 años al inicializar una consulta nueva. Se conserva cualquier cálculo activo, periodo elegido posteriormente, selección MCO y valores de un proyecto recuperado.
- Validación del WFS real IGN con el código publicado de paginación v2: 138 polígonos descargados, 135 recortados y 100 % de cobertura en una ventana geográfica de 0,05097 km². Se recuperó la descarga frente a seis HTTP 503 mediante teselas y paginación adaptativa. El cálculo de control P₀ a 25 m con MDT plano y grupo C sintéticos produjo cobertura válida completa; no constituye un P₀ de una cuenca hidrográfica real. Pendiente comprobar una cuenca completa con MDT y grupos reales.

# HidroCAUMAX 1.0.217 · Margen de dibujo en la revisión de incendios (19/12/2026)

- El visor de supervisión amplía el marco un 20 % por cada lado de la malla, con un mínimo relativo al lado mayor para formas estrechas. Se admiten vértices de polígonos fuera del ráster, en el margen visual gris oscuro más claro. La selección se recorta a la malla original y excluye píxeles sin observación; no cambia el buffer geográfico, las dimensiones del GeoTIFF, la georreferenciación ni el cálculo de las superficies.
- Prueba de dibujo con clics reales en el margen y exportación con las dimensiones y georreferenciación originales.

# HidroCAUMAX 1.0.216 · Supervisión por clase y paginación SIOSE-AR (19/12/2026)

- Zonas quemadas: la leyenda indica qué clases cambian o mantienen el P₀. Se sustituye Pincel por Por Clase y se renombra Por Polígono. La reclasificación completa utiliza las clases actuales supervisadas, comprende los dos códigos históricos amarillos, permite todos los cambios entre las cuatro clases y la exclusión, y protege los píxeles sin observación. Confirmación previa con recuento de píxeles; recalcula la alternativa P₀ sin aplicarla al Método Racional hasta la confirmación correspondiente. Se conserva la propuesta automática.
- Se elimina la fila de catálogos externos y la consulta automática de esos catálogos en el inicio de la revisión. Se conservan las consultas explícitas FIRMS, Copernicus EMS y las referencias independientes, y los metadatos de revisiones anteriores.
- SIOSE-AR: el WFS real del IGN ha devuelto numberMatched igual al tamaño de cada página y enlaces siguientes activos; ahora se siguen y validan dichos enlaces, se rechazan saltos y duplicados, se reduce el tamaño de las páginas ante errores temporales y se versionan las cachés para no reutilizar recortes anteriores incompletos. Pruebas de paginación superadas; queda pendiente la validación del P₀ y la cobertura completa en una cuenca real.

# HidroCAUMAX 1.0.215 · Estado inicial del análisis de cuenca (19/12/2026)

- El análisis abre en Morfometría, también al abrir un proyecto guardado. Las nuevas cuencas comienzan sin seleccionar ninguna de las cuatro fuentes P₀; se conservan las medias comparativas y los resultados nativos, y no se genera una vista de recorte hasta elegir una fuente. Se conserva la selección explícita al cambiar el MDT o restaurar un proyecto.
- El Método Racional no recibe ningún P₀ de una fuente no elegida; Clark/ModClark muestran que falta seleccionar la capa correspondiente. Se admite guardar una consulta sin fuente activa.

# HidroCAUMAX 1.0.214 · Ventanas de Satélite y diagnóstico SIOSE AR (19/12/2026)

- Satélite y Clasificación y supervisión de zonas quemadas son ventanas no modales con botón Minimizar. Pueden restaurarse sin reiniciar la revisión ni perder su zoom.
- Una sola revisión abierta: pulsar Clasificar / supervisar o Abrir revisión restaura la ventana. Si se cierra Satélite se respeta la confirmación de cambios pendientes; en cierre forzado del complemento se conserva una revisión de recuperación si hay cambios sin guardar.

- SIOSE AR: los recortes WFS se validan por la superficie realmente cubierta, no por el número de polígonos. Reconsulta de cachés incompletas y nueva acción «Reconsultar WFS sin caché», conservando archivos anteriores y respetando proyectos portables sin conexión. Si la cobertura WFS es inferior al 99 % o no se verifica, se bloquea el cálculo automático de P₀; el cálculo parcial manual requiere confirmación. Pendiente de verificación con el servicio real.

# HidroCAUMAX 1.0.213 · Coeficiente de almacenamiento de Clark (19/12/2026)

- R se calcula automáticamente como C · Tc para Clark y ModClark. C es un coeficiente adimensional editable con flechas; valor inicial 0,50, incrementos de 0,05, y entrada manual de dos decimales.
- R se muestra en horas y es de solo lectura. El cálculo usa el producto sin redondeo adicional; la exportación JSON registra C, Tc y R. Se conserva C al actualizar los datos de la cuenca y se invalidan los resultados al cambiar C o Tc.

# HidroCAUMAX 1.0.212 · Hidrogramas de Clark / ModClark (19/12/2026)

- Nuevo diálogo independiente desde la barra y el menú, vinculado a las cuencas de consulta de máximos o Método Racional y su análisis de P₀.
- Clark estándar HEC, Clark con histograma D8 y ModClark con P₀ distribuido. Pérdidas incrementales SCS-MOPU a partir del P₀ inicial (Ia/S=0,2); la corrección del Método Racional no se transfiere automáticamente.
- Tormenta de Pluviograma Bloques o lluvia incremental copiada de Excel, fechas de inicio/final y paso de cómputo. Integración conservativa de lluvia; balance explícito de almacenamiento y volumen en tránsito al final.
- Gráficos de hietograma e hidrogramas, series y resúmenes fechados, tablas tiempo-área; exportación de distancias, tiempos, isocronas, P₀ y NC equivalente. El usuario decide si carga las isocronas en QGIS. Los huecos P₀ sólo se completan con la media si se autoriza expresamente; se registra la cobertura previa.
- Tras verificar una actualización automática satisfactoria, se ejecutan Limpiar e HidroCAUMAX, sin borrar archivos ni limpiar en caso de actualización fallida.

# HidroCAUMAX 1.0.211 · P₀ posincendio supervisado y ajustes de interfaz (19/12/2026)

- NBR compara cronológicamente anterior menos posterior (dNBR); el resto de índices conserva B − A.
- La propuesta de incendio distingue cuatro niveles de evidencia. Las clases probable y altamente probable permiten delimitar zonas quemadas y evaluar el P₀ de la tabla 2.3 de 5.2-IC (33400), por grupo A–D. Aplicación explícita tras supervisar; los píxeles sin observación conservan su uso original.
- Se conserva el P₀ original y se puede restaurar. La severidad espectral no modifica por sí sola el valor normativo.
- Se retira el acceso independiente Delineado Cuenca, conservando ambas consultas por superficie.
- Grupo de capas «HidroCAUMAX · Umbral Po», nueva banda azul, controles y filas compactos, y texto de contorno simplificado.

# HidroCAUMAX 1.0.210 · Prioridad de la eliminación manual de recortes P₀ (19/12/2026)

- Si el usuario elimina manualmente un recorte P₀ del árbol de QGIS, no se vuelve a crear automáticamente mientras siga abierta la consulta, aunque se actualicen otros datos.
- Se conserva el P₀ calculado y su ráster de origen. Para volver a mostrar el recorte, basta pulsar explícitamente la casilla de la fuente correspondiente o su acción Recortar.
- Se distingue la eliminación manual del reemplazo o retirada interna de vistas. La supresión se aplica a las cuatro fuentes P₀; se respeta asimismo la visibilidad manual de la vista existente durante las actualizaciones ordinarias.

# HidroCAUMAX 1.0.209 · Escalas, plegado y orden de la cartografía de referencia (19/12/2026)

- Los encabezados de usos del suelo identifican SIOSE-AR (1:1.000-5.000) y CLC2000 (1:100.000).
- Los encabezados de grupos hidrológicos identifican HYSOGs (250x250m) e IGME-Permeabilidad (1:200.000).
- Las capas WMS de CLC2000 y las capas de SIOSE AR se abren plegadas en el árbol de capas de QGIS. Los recortes CLC ya se añadían plegados; se mantiene su comportamiento.
- El grupo de cartografía de referencia de HidroCAUMAX se sitúa inmediatamente debajo de CAUMAX_CAPAS, conservando el orden de las demás capas.
- Google Satellite se carga únicamente a petición del usuario, no al incorporar la cartografía de referencia.
- Los diálogos nativos de consulta de capas y caudales máximos y de método racional incorporan el botón de minimizar, sin alterar sus campos ni su modalidad.
- Se conserva el orden interno, la sincronización de las casillas y las dimensiones de los botones Recortar. No cambia el cálculo hidrológico.

# HidroCAUMAX 1.0.208 · Resoluciones de las cuatro fuentes de P₀ (19/12/2026)

- Las casillas muestran MITECO 500x500m, AdrlBallesteros 100x100m, HidroCAUMAX CLC 25x25m e HidroCAUMAX SIOSE-AR-5x5m, seguidas de la resolución dinámica del MDT activo.
- Se conserva el tachado provisional en SIOSE-AR y la identificación explícita de fuentes históricas desconocidas. El cambio es de presentación; no modifica el cálculo.

# HidroCAUMAX 1.0.207 · Resolución en las casillas de grupos hidrológicos (19/12/2026)

- En Capa de Grupos Hidrológicos, las casillas indican IGME-Permeabilidad 50x50m y HYSOGs - 250x250m.
- Se adapta el tamaño del texto de los controles a la anchura disponible para conservar la disposición en una sola fila. No se altera la selección ni la metodología de cálculo.

# HidroCAUMAX 1.0.206 · Identificación de la resolución en Umbral Po (19/12/2026)

- La casilla CLC identifica la resolución de referencia 25x25 y distingue la resolución del MDT activo: HidroCAUMAX CLC 25x25 · MDT AxB.
- La etiqueta se actualiza al cambiar el MDT o restaurar una cuenca; no cambia el cálculo ni la resolución del ráster generado.

# HidroCAUMAX 1.0.205 · Recuadros de grupos hidrológicos (19/12/2026)

- Los recuadros inferiores se ordenan con IGME-Permeabilidad a la izquierda y HYSOGs a la derecha.
- IGME se marca inicialmente. La tabla e interpretación inferiores siguen una capa recién marcada en el selector superior o el cambio del criterio aplicado; cuando ambas capas están seleccionadas, sigue siendo posible inspeccionar cada una por separado.
- Los dos botones Recortar adoptan el mismo tamaño, estilo e icono compacto de los recuadros CLC2000 y SIOSE AR.

# HidroCAUMAX 1.0.204 · Capa de Grupos Hidrológicos y P₀ aplicado (19/12/2026)

- En Umbral Po, la casilla de SIOSE-AR muestra el texto tachado provisionalmente, sin desactivar su selección.
- El encabezado pasa a Capa de Grupos Hidrológicos. Se retira el marco y se alinean Aplicar al cálculo, IGME-Permeabilidad y HYSOGs, con las medias debajo.
- Los recuadros de usos del suelo se colocan con CLC2000 a la izquierda y SIOSE AR a la derecha.
- Los análisis nuevos comparan ambas capas y aplican inicialmente IGME-Permeabilidad. Se conserva la selección de los proyectos guardados.
- Po mayor, Po menor y Po media aplican al Método Racional el máximo, mínimo o promedio aritmético de los dos P₀ medios de cuenca. Si falta uno, no se aplica un valor sustitutivo. No se combinan celdas ni se cambia el ráster que sustenta la tabla y la edición.

# HidroCAUMAX 1.0.203 · Robustez de la consulta WFS SIOSE AR (19/12/2026)

- Reintentos acotados con espera progresiva ante errores transitorios HTTP (408, 429, 500, 502, 503, 504) y fallos de conexión.
- Subdivisión adaptativa de teselas cuando una consulta falla repetidamente. Se guardan las teselas completas y se reutilizan al repetir la misma extensión; nunca se publica un inventario incompleto como completo.
- Progreso de la descarga comunicado al gestor de tareas de QGIS, diagnóstico con tesela y paginación, y límite global de consulta ampliado a 360 segundos.
- Se preservan las revisiones de equivalencias y criterios de supervisión ya presentes en main. No se altera la metodología de P₀.
- Pruebas simuladas de reintento HTTP 503, subdivisión y reanudación; pendiente la validación con QGIS y el WFS real del IGN.

# HidroCAUMAX 1.0.202 · Criterios de suelo en una fila (18/12/2026)

- La tabla inferior también se inicia en IGME. Ambas fuentes muestran solo A, B, C y D. En el recorte derivado HYSOGs los duales pasan a D sin alterar la fuente.
- HYSOGs e IGME-Permeabilidad comparten fila en CLC y SIOSE AR. Cada media aparece debajo de su casilla.
- Se elimina la explicación fija y se muestra el selector de aplicación solo al comparar ambos criterios. Se mantiene IGME por defecto en los análisis nuevos.

# HidroCAUMAX 1.0.201 · IGME por defecto en Umbral Po (18/12/2026)

- Los análisis nuevos de P₀ CLC y SIOSE AR arrancan con IGME-Permeabilidad como único criterio seleccionado. Se conserva la selección del proyecto al restaurarlo.
- El indicador rojo de los criterios en proceso muestra únicamente «Calculando». Al terminar vuelve a mostrar la media en mm.
- Comprobación PyQGIS con IGME sintético y restauración independiente con HYSOGs.

# HidroCAUMAX 1.0.200 · P₀ SIOSE AR y solapes WFS (18/12/2026)

- Los duplicados de igual composición y fecha cuentan una vez. Los solapes incompatibles quedan sin asignar. Se informa de la cobertura válida si la media es parcial.
- Se retira el botón GeoPackage provincial de Umbral Po. Se alinean las dos fuentes de suelo, se compactan los iconos y se distingue el cálculo activo de una revisión o fallo.
- Pruebas sintéticas con duplicados, conflictos y cambios de MDT. Se conserva la tabla histórica SNCZI.

# HidroCAUMAX 1.0.199 · Cuatro grupos hidrológicos IGME (18/12/2026)

- La capa derivada de permeabilidad muestra exclusivamente A, B, C y D en la leyenda y la tabla. El atributo GRUPO solo admite esas cuatro asignaciones en el recorte generado.
- La permeabilidad muy alta y alta se agrupa en A, la media en B, la baja en C y la muy baja en D. Se mantiene la aproximación litológica de SIOSE2CN.
- Agua y superficies sin asignación se contabilizan aparte. Los porcentajes corresponden a la cuenca completa. La capa de permeabilidad original se conserva.
- Incluye los valores predeterminados del MDT por fuente de P₀ de la revisión 1.0.198.

# HidroCAUMAX 1.0.198 · MDT predeterminado por capa de P₀ (18/12/2026)

- En Umbral Po, al seleccionar MITECO se activa el MDT de 500 × 500 m. AdrLBallesteros, HidroCAUMAX CLC y SIOSE AR activan el de 25 × 25 m.
- Se puede elegir otra resolución después. La restauración del proyecto conserva la elección guardada. Si falta el MDT solicitado, se avisa y se mantiene el activo.
- Los rásteres de referencia MITECO y AdrLBallesteros mantienen sus resoluciones originales de 500 y 100 m.

# HidroCAUMAX 1.0.197 · Accesos por superficie de cuenca (18/12/2026)

- En la barra principal, «Cuenca > 50 km²» abre el mapa de máximos y «Cuenca ≤ 50 km²» abre el método racional. Se conservan los iconos, las acciones originales de CAUMAX y los cálculos.

# HidroCAUMAX 1.0.196 · Método racional manual (18/12/2026)

- Se recupera la apertura de la página de hidrología manual tras la retirada del control de extrapolación. Se mantiene la consulta de periodos entre 2 y 500 años.
- Se incluyen los cambios de generación de P₀ para CLC y SIOSE AR distribuidos en 1.0.195. Las estadísticas visibles del círculo de referencia muestran máximo, mínimo y desviación.

# HidroCAUMAX 1.0.195 · Publicación de las mejoras de P₀ (18/12/2026)

- Se distribuyen las mejoras de CLC y SIOSE AR de las revisiones 1.0.192 a 1.0.194. Se ponderan los usos por superficie en celdas mixtas y se comprueba la concordancia entre el ráster, la tabla y la superficie válida.
- Se limita la descripción de la publicación al apartado correspondiente a cada versión. El ZIP conserva el historial íntegro.
- Se sincronizan los enlaces de instalación y las comprobaciones de las tarjetas de grupos hidrológicos y tablas de P₀. Sigue pendiente el contraste con cuencas reales.

# HidroCAUMAX 1.0.194 · Precisión geométrica

- Cálculo de fracciones de uso en todas las mallas, detección de solapes y tratamiento independiente del buffer. Aviso sobre viveros e irrigación en la tabla SNCZI histórica.

# HidroCAUMAX 1.0.193 · Evidencias auxiliares

- Se admite evidencia cartográfica auxiliar para revisar equivalencias SIOSE sin alterar la geometría ni los porcentajes de composición.

# HidroCAUMAX 1.0.192 · Equivalencias de usos

- Matrices de correspondencia SIOSE AR–CLC–SNCZI v3 con perfiles alternativos para supervisión.

# HidroCAUMAX 1.0.191 · P₀ SIOSE AR y equivalencias supervisadas (18/12/2026)

- Revisión del catálogo WFS CODIIGE con la guía IDEE: 46 clases, 160 reglas alternativas SNCZI, 21 clases con perfil P₀ estable entre las alternativas catalogadas, 23 con propuesta provisional y 2 con supervisión obligatoria (invernaderos e incendios). Las clases desconocidas también requieren supervisión.
- Se evita convertir automáticamente propuestas en equivalencias aprobadas. Se conserva la decisión explícita, se informa sobre la superficie de clases provisionales, y se comprueba la cobertura y el solape de los polígonos.
- El proyecto portable conserva el mosaico WFS, las decisiones y el ráster de clases; permite recalcular con otro MDT sin volver a descargar si la extensión está cubierta. Se advierte antes de sustituir modificaciones manuales al cambiar el criterio de grupos hidrológicos.
- Matrices de correspondencia [XLSX](../../docs/HidroCAUMAX_Equivalencias_SIOSE_WFS_v2.xlsx) y [PDF](../../docs/HidroCAUMAX_Equivalencias_SIOSE_WFS_v2.pdf). Véanse [metodología y alcance](../../docs/fundamentos_siose_po.md).
- Verificación específica: 56 pruebas unitarias superadas, una omitida y ocho ensayos sintéticos de integración QGIS. Pendiente el contraste hidrológico con cuencas reales/MITECO, por indicación del usuario, y la validación temática de las equivalencias provisionales.

# HidroCAUMAX 1.0.190 · Comparación de criterios de grupos hidrológicos (18/12/2026)

- En P₀ HidroCAUMAX CLC y SIOSE AR se pueden seleccionar HYSOGs, IGME-Permeabilidad o ambos para comparar las medias en rojo. Solo uno se aplica al cálculo, al ráster, a la tabla detallada y al método racional; el criterio por defecto sigue siendo HYSOGs.
- El recálculo automático conserva la malla del MDT activo y las equivalencias de uso supervisadas; no se presenta la media del criterio alternativo como resultado aplicado. Se añaden botones informativos con enlaces a las fuentes y se conserva la elección en los proyectos.
- IGME se utiliza como aproximación **experimental y no calibrada** al grupo hidrológico del suelo, según SIOSE2CN. No equivale a medir conductividad de la capa superficial; las masas de agua, solapes contradictorios y zonas sin asignación no se convierten artificialmente en D. Véase [fundamentos y limitaciones](../../docs/fundamentos_grupos_hidrologicos.md).
- Se conserva el acceso WFS oficial a SIOSE AR 2017, sin requerir el GeoPackage provincial, y la supervisión de equivalencias CLC/SNCZI.
- Verificación local: 52 pruebas unitarias superadas, una omitida (reproducción con datos reales), y ocho ensayos sintéticos de integración en QGIS, incluidas las cuatro fuentes P₀, cambios de MDT y recorte automático. No constituye validación hidrológica con cuencas reales.
- Pendiente: contraste con cuencas reales/MITECO, revisión científica cuantitativa del criterio IGME, validación de equivalencias SIOSE AR–CLC y de proyectos portables con ambas fuentes. Las ediciones manuales del ráster no se transfieren al recalcular por cambio de criterio; exportar la copia editada antes de cambiar.

# HidroCAUMAX 1.0.189 · Etiqueta de torrencialidad (18/12/2026)

- Se conserva el texto original completo del factor de torrencialidad K en una sola línea, dimensionando su tipografía únicamente cuando el espacio disponible es reducido. Las ocho pruebas de torrencialidad, incluida la comprobación de geometría SNCZI, se superaron localmente. Sin cambios en los cálculos.

# HidroCAUMAX 1.0.188 · SIOSE AR y grupos hidrológicos (18/12/2026)

- En las cuatro fuentes de P₀ se elimina el desplegable de tabla detallada; la fuente activa muestra siempre su desglose. «Ajustar uso» se desplaza a la derecha del aviso bajo la tabla, con fondo verde claro y visible cuando hay correspondencias por supervisar.
- El icono SIOSE AR permite consultar también el catálogo completo CODIIGE, las alternativas SNCZI y las coberturas nativas, aunque todavía no exista un resultado de cuenca.
- Tarjetas SIOSE AR y CLC2000: botones WMS compactos, fuentes enlazadas, sin controles de exportación/edición vectorial en esta vista. La edición y exportación del ráster P₀ siguen disponibles.
- Dos tarjetas HYSOGs / IGME-Permeabilidad con selector excluyente, recorte independiente y transparencia; tabla A–D e interpretación automática de la fuente elegida. La reclasificación IGME reproduce la regla publicada por SIOSE2CN: muy alta o alta → A, media → B, baja → C, muy baja → D. Agua y superficies sin asignación no se contabilizan como D. Los grupos duales de HYSOGs se muestran como D bajo el supuesto sin drenaje, detallando su área original.
- La interpretación IGME es una aproximación litológica a escala 1:200.000; no sustituye HYSOGs en el motor de P₀. Falta el contraste hidrológico con cuencas reales, aplazado por indicación del usuario.
- Se acorta la etiqueta del factor de torrencialidad K para corregir su fallo de maquetación en el diálogo SNCZI. Sin cambios en la fórmula.

# HidroCAUMAX 1.0.187 · P₀ SIOSE AR vía WFS (18/12/2026)

- La cuarta fuente de P₀ consulta el WFS oficial IGN SIOSE AR 2017, sin descargar el GeoPackage provincial. Se utilizan polígonos y porcentajes del mosaico, no colores WMS. Se conserva la opción provincial como respaldo.
- Motor CODIIGE separado del catálogo SIOSE AR nativo: 46 clases, 153 reglas candidatas SNCZI, selección provisional explícita y supervisión obligatoria para incendios y códigos sin reconocer. La tabla de equivalencias muestra códigos nativos posibles, no reconstrucciones inequívocas de datos perdidos. P₀ se calcula con el MDT activo y HYSOGs, con recorte automático sin buffer; se actualiza al cambiar el MDT.
- Encabezado de la tabla SIOSE «Uso del suelo CLC equivalente», icono informativo de equivalencias y botón «Ajustar uso». Se ocultan las dos líneas de origen del CLC, que permanecen accesibles como ayuda contextual.
- Los botones inferiores de proyecto pasan a «Guardar» y «Abrir». El título de interpretación pasa a «Interpretación Umbral de Escorrentía Po».
- Pruebas de integración con cobertura WFS real y mosaicos de prueba; queda pendiente la validación hidrológica en cuencas reales respecto a MITECO.

# HidroCAUMAX 1.0.186 · Permeabilidad IGME y encabezado de edición (18/12/2026)

- Sustituye el análisis de hidrogeología 1:1.000.000 por el análisis vectorial del mapa oficial de permeabilidad IGME 1:200.000 (mismo servicio de referencia que SIOSE2CN). Conserva tabla, selección, recorte, exportación GeoPackage, simbología oficial por código combinado y buffer de 500 m independiente de las superficies de cuenca. Las cinco clases cualitativas de permeabilidad no se convierten aún en grupos hidrológicos A–D.
- La interpretación incluye balance hídrico, sequía y lluvia torrencial, con limitaciones explícitas. Se distinguen las masas de agua sin clase de permeabilidad, la cobertura no asignada y los solapes. Al restaurar un proyecto antiguo se vuelve a consultar el mapa de permeabilidad, sin presentar el resultado 1:1.000.000 como si fuera el nuevo.
- Se añade un encabezado azul compacto «Edición ráster recortado» entre las cuatro tarjetas de P₀ y los controles del ráster activo.

# HidroCAUMAX 1.0.185 · Referencias de uso del suelo (18/12/2026)

- Nuevo grupo «Uso del Suelo» con «Corine Land Cover · 1:100.000» (WMS específico CORINE 2018) y «SIOSE AR · 1:1.000-5.000» (servicio multiescala IGN que visualiza SIOSE AR 2017 a escalas de detalle). No son fuentes numéricas para P₀.
- El botón general HidroCAUMAX inicia la carga de referencias junto con CAUMAX; conserva las referencias existentes sin duplicarlas. Se retira el botón «Capas» de la barra y permanece la acción equivalente en el menú.
- Los proyectos antiguos con CORINE independiente se reorganizan al cargar el catálogo. La capa multiescala antigua se sustituye por CORINE 2018 cuando la nueva fuente está disponible.

# HidroCAUMAX 1.0.184 · CLC y MDT25 (18/12/2026)

- Al seleccionar explícitamente la fuente de P₀ HidroCAUMAX CLC, se activa el MDT25 con el mismo procedimiento de descarga y delineación que el selector de resolución. Si se está consultando cobertura, espera a las opciones; si no está disponible, conserva el MDT activo e informa. Los cambios manuales posteriores de MDT y las sesiones restauradas no fuerzan volver a 25 m.
- Rampa por defecto de P₀: Terreno natural · arena → olivar (ID terrain) en MITECO, AdrLBallesteros, CLC y SIOSE AR. Las demás opciones permanecen disponibles y se respetan los estilos guardados.
- Las cuatro tarjetas de P₀ muestran solo media, máximo, mínimo y desviación. Se elimina también la mediana de la presentación de P₀ del método racional manual y del informe; se conserva en las estadísticas internas y los proyectos guardados.

# HidroCAUMAX 1.0.183 · Iconos del editor (18/12/2026)

- Selección definitiva de JM: A2 (recuadro sobre malla), B2 (polígono sobre malla) y C2 (restauración de celdas).

# HidroCAUMAX 1.0.182 · Editor común de rásteres (18/12/2026)

- Al abrir la edición, se activa directamente la herramienta de selección de celdas con cursor en cruz; QGIS desactiva su herramienta de desplazamiento y la restaura al terminar si era la anterior.
- Botones Selección por celdas, Selección por polígono, Asignar valor… y Deshacer en la misma fila. Se conservan Ctrl+clic, Ctrl+arrastrar con unión de recuadros y la selección poligonal de celdas interiores e intersectadas. Deshacer restaura los valores iniciales de la sesión, como antes.
- Nueve propuestas de iconos en docs/raster_editor_icon_options.png; A1/B2/C1 provisionales pendientes de elección.
- P₀ SIOSE AR utiliza ahora un editor no modal, que permite interactuar con el mapa; se comprueba la identidad de la cuenca y del recorte antes de guardar sus modificaciones.

# HidroCAUMAX 1.0.179 · Delineado Cuenca y nuevas referencias (18/12/2026)

- Nuevo diálogo **Delineado Cuenca** desde la barra y el menú: fondos Google Relieve, Road, Hybrid y Satellite, búsqueda de Localidad CartoCiudad, localización de coordenadas EPSG:25830 y apertura de cartografía SHP/ráster. Solo el clic izquierdo en modo Seleccionar cierre inicia el delineado; no hace ajuste automático a la red CAUMAX. El icono 1 es provisional y los cuatro diseños se incluyen en docs/free_basin_icon_options.png.
- Descarga oficial MDT25, ampliación de extensión hasta cinco intentos, delineado D8 y control de cuencas truncadas. Se abre automáticamente el mismo análisis morfométrico/hidrológico con la divisoria original en ESRI Shapefile visible; se distinguen el clic original y el centro de celda. La consulta de caudales CAUMAX, el cálculo racional de cierre libre y la serialización/informe específico quedan pendientes; no se atribuyen caudales a puntos no validados.
- **Cambio climático**: 24 capas de tasas porcentuales de cambio de cuantiles de precipitación (RCP4.5 y RCP8.5, 3 horizontes, T10/100/500/1000). Reutilizan las fuentes operativas verificadas: CEDEX y extensión espacial HidroCAUMAX. No son capas de cambio de caudal ni conductividad.
- Se agrega a IGME la capa oficial Permeabilidad 1:200.000 (cinco clases), fuente utilizada por SIOSE2CN; no se presenta como conductividad hidráulica numérica.
- **Meteorología**: los diez productos del diálogo Satélite, con observaciones disponibles ordenadas por fecha UTC, recorte en el entorno de la vista hasta 400 km y actualización manual en el menú, además de actualización cada diez minutos mientras se visualiza el grupo. El radar conserva el alcance de su estación; no se promete cobertura nacional simultánea ni descarga en tiempo real garantizada.
- Nuevo mensaje de Satélite: «Indicar con el ratón el punto de estudio de la cuenca».
- Pruebas sintéticas de nuevo motor y navegación, Shapefile en QGIS, referencia climática, catálogo exacto de productos y selección temporal meteorológica. No se realizó una prueba integral de red de todos los proveedores.

# HidroCAUMAX 1.0.178 · MDT02 automático y selector de resoluciones (18/12/2026)

- Se retira la opción de 0,5 × 0,5 m de los selectores de Resolución MDT y Flujo D8. Los proyectos guardados con un MDT de 0,5 m conservan sus datos y cálculos; no se presenta otra resolución como activa por error.
- Para 2 × 2 m se consulta primero API-Coverages IDEE, cuando anuncia disponibilidad nativa. Se añade el WCS oficial IDENA del MDT LiDAR 2024 de Navarra; en Castilla y León se prefieren los TIFF integrados de SCAYLE y, si no cubren la extensión, se descargan y componen las hojas ASC de los cuadrantes CE, NE, NW y SE publicados por la Junta. Ambos proveedores verifican la cuadrícula, CRS, resolución, NoData y cobertura completa antes de activar la nueva divisoria. Se conserva la alternativa de importar uno o varios GeoTIFF/COG nativos cuando no se puede certificar cobertura automática.
- La referencia de origen y la licencia se incluyen en el MDT preparado. Se conservan las comprobaciones del punto de cierre, límites de memoria y ampliación de la extensión. No se convierte un MDT grueso en un supuesto MDT02.
- Ensayos locales reproducibles: test_navarra_mdt2.py, test_regional_mdt2.py y test_resolution_controller.py. Se ha comprobado el servicio IDENA y la lectura de un ASC oficial de SCAYLE.

# HidroCAUMAX 1.0.177 · Editor de ráster y Mapa de Máximos (18/12/2026)

- En el editor común de los rásteres de P₀ y Pd-T, **Selección libre** incluye todas las celdas válidas dentro del contorno trazado o intersectadas por él; Ctrl permite añadir zonas. La tabla y el mapa comparten la selección.
- **Dibujo** activa o desactiva el trazado a mano alzada de líneas o polígonos, en un grupo de capas vectoriales temporales de orientación de QGIS. Borrar uno o todos no modifica el ráster ni sus estadísticos. Los dibujos permanecen en el proyecto durante la sesión, independientemente de que se cierre el editor.
- El desplegable de la barra principal se denomina **Mapa de Máximos**; no cambia ninguna función de CAUMAX.
- Pruebas QGIS de selección y edición, incluidas las celdas de borde, NoData, cambio de CRS, borrado de dibujos y conservación de los valores del ráster.

# HidroCAUMAX 1.0.176 · Recortar capa Po y tabla de la fuente activa (18/12/2026)

- En Umbral Po el botón **Recortar capa Po** actúa exclusivamente sobre la fuente seleccionada y la divisoria activa. Tras Exportar, en la misma línea, se sitúan **Transparencia**, su control horizontal (izquierda opaca, derecha transparente) y **Google Satellite**, sin indicador porcentual visible.
- El desglose de las referencias se actualiza al seleccionar otra fuente, cambiar el MDT o modificar la divisoria, aun si el contorno coincide. Las tablas de CLC y SIOSE AR no reutilizan resultados de otra malla.
- SIOSE AR reutiliza el GeoPackage y las equivalencias supervisadas del registro de cálculo cuando se elige otro MDT. Si faltan firmas de cobertura, el fichero ha cambiado o no se puede certificar que el recorte anterior no fue editado, solicita revisión antes de generar otro P₀. Las decisiones previas se ofrecen en esa revisión.
- Pruebas QGIS: `tests/check_po_four_sources.py`, `tests/check_siose_automatic_mdt.py`, `tests/check_reference_po_basin_mask.py` y `tests/check_internal_po_mdt_grid.py`.

# HidroCAUMAX 1.0.175 · Recorte de las referencias de P₀ según la divisoria (18/12/2026)

- MITECO conserva la malla original de 500 × 500 m y AdrLBallesteros la de 100 × 100 m. Las medias y demás estadísticos ponderan la superficie de cada celda nativa intersectada por la divisoria sin suavizar del MDT activo; cambiar únicamente la resolución de visualización no altera P₀.
- **Recorte capa Po** muestra por defecto la cuenca sin buffer. La vista usa una máscara de la divisoria con subdivisión entera de la malla original según el MDT, mediante vecino más próximo. No interpola P₀; el GeoTIFF de edición y exportación mantiene la malla nativa. Activar **Buffer** muestra la franja nativa adicional.
- Para evitar vistas excesivas a 0,5–2 m, se limita la máscara a 64 millones de celdas (salvo mallas nativas mayores); si se reduce su detalle, la resolución efectiva se informa al publicar el recorte y en los metadatos de la capa.
- Ensayo reproducible con QGIS/GDAL y geometrías sintéticas en `tests/check_reference_po_basin_mask.py`: ambas fuentes, cinco MDT, medias por intersección, NoData, visualización, buffer y edición nativa.
- CLC genera un GeoTIFF P₀ y un índice de clases nuevos a la resolución del MDT, incluida 0,5 m en el nombre de exportación. `tests/check_internal_po_mdt_grid.py` comprueba las cinco mallas y contrasta directamente la media del GeoTIFF generado con el resultado del motor.

# HidroCAUMAX 1.0.174 · Transparencia de P₀ y comparación con Google Satellite (17/12/2026)

- En IC-5.2 y SNCZI el deslizador controla el recorte de P₀ activo de 0 a 100 % de transparencia, sin cambiar celdas ni estadísticas.
- Google Satellite se sitúa justo debajo del recorte seleccionado. Durante la comparación se ocultan los otros recortes de P₀ del diálogo. Al terminar se restituye su visibilidad y el fondo anterior.
- Se comprueban las cuatro fuentes, el orden personalizado y la recuperación de una capa de satélite existente.

# HidroCAUMAX 1.0.173 · Cuatro fuentes de P₀, tabla y selección en QGIS (17/12/2026)

- MITECO y AdrLBallesteros en la fila superior. CLC y SIOSE-AR en la inferior con resolución del MDT, título idéntico al check y una barra de acciones.
- Tabla e interpretación de la fuente activa, selección en ambos sentidos en QGIS y desglose de polígonos mixtos por porcentaje.
- Usos del suelo SIOSE AR y CLC2000 en dos columnas, transparencia independiente, edición, recorte, contexto y exportación. El WMS es de referencia multiescala.
- Prueba en proceso QGIS independiente en tests/check_po_four_sources.py.

# HidroCAUMAX 1.0.172 · Reclasificación SIOSE AR y ponderación espacial de P₀ (17/12/2026)

- Se distinguen 62 coberturas, 86 usos y 26 grupos de cultivo. Se registran conflictos y justificaciones de incendios y excepciones.
- Las celdas que cruzan polígonos se ponderan por área incluso en MDT finos. Guía actualizada en docs.

# HidroCAUMAX 1.0.171 · Correspondencias SIOSE AR y zonas quemadas (17/12/2026)

- Se revisan las propuestas para 60 coberturas y se incorpora el uso de parcela cuando está disponible. Las superficies se ponderan por cobertura.
- El atributo 47 propone 33400 con confirmación. El diálogo muestra P₀ en mm para A, B, C y D según la pendiente.
- La guía de equivalencias y las 178 filas del SNCZI están en docs/HidroCAUMAX_Equivalencias_SIOSE_AR_CLC2000_SNCZI_P0.pdf.

# HidroCAUMAX 1.0.170 · P₀ con SIOSE AR (17/12/2026)

- En Umbral Po de IC-5.2 y SNCZI se mantiene el cálculo CLC2000 y se incorpora un cálculo alternativo supervisado con un GeoPackage provincial SIOSE AR. Requiere T_POLIGONOS y T_VALORES relacionados por ID_POLYGON. Se revisan las equivalencias de trabajo por cobertura y atributos, con selección de la fila y laboreo del SNCZI. Las mezclas se ponderan por porcentaje de ocupación.
- El resultado independiente incluye GeoTIFF, índice de clases y registro JSON. Se informa del porcentaje válido. No sustituye el P₀ aplicado al caudal. La correspondencia no es una conversión oficial. Prueba local con datos sintéticos, pendiente de validación provincial.

# HidroCAUMAX 1.0.168 · Cierre de consulta hipsométrica (17/12/2026)

- El doble clic se acepta en toda la gráfica. Se actualiza el mapa y se descarta el ráster si la selección se cancela durante su incorporación a QGIS.

# HidroCAUMAX 1.0.167 · Consulta de caudales compacta (17/12/2026)

- La consulta de caudales máximos se abre a 360 px cuando lo permite la fuente. Resultados y botones se distribuyen en dos filas.

# HidroCAUMAX 1.0.166 · Barra de herramientas (17/12/2026)

- Se acortan los rótulos a «Consulta Máximos» y «Limpiar» sin modificar sus acciones.

# HidroCAUMAX 1.0.165 · Transparencia de CLC2000 y HYSOGs (17/12/2026)

- Cada sección incorpora un deslizador horizontal independiente de 0 % (opaco) a 100 % (transparente), con lectura del porcentaje. El control de CLC2000 incluye los WMS abiertos desde su panel y la franja de contexto.

# HidroCAUMAX 1.0.164 · Controles de CLC2000 y HYSOGs (17/12/2026)

- Ambos paneles muestran «Recortar» y «Exportar». Se retira el botón «Rampa» de CLC2000 y se redistribuyen sus controles.

# HidroCAUMAX 1.0.163 · Visibilidad del relieve (17/12/2026)

- Al cambiar la resolución del MDT, el grupo Relieve queda desmarcado en QGIS. Se conserva la visibilidad elegida al recalcular con la misma resolución.

# HidroCAUMAX 1.0.162 · Caudales punta (17/12/2026)

- Nuevo título «Caudales punta - Método Racional IC-5.2» y ayuda de selección abreviada en la tabla y gráfica.

# HidroCAUMAX 1.0.161 · Título de precipitación (17/12/2026)

- El panel de lluvias de IC-5.2 y SNCZI se titula «Precipitación diaria máxima anual en la cuenca».

# HidroCAUMAX 1.0.160 · Consultas de precipitación compactas (17/12/2026)

- Se retira la casilla de extrapolación en IC-5.2 y SNCZI. Las consultas T y Pd comparten tres columnas con sus resultados y se adaptan al ancho disponible. Se conserva el valor predeterminado de extrapolación y el de cada proyecto guardado.

# HidroCAUMAX 1.0.159 · Cabecera MDT y morfología compactas (17/12/2026)

- En ambos diálogos (IC-5.2 y SNCZI), **Vista 3D** se sitúa delante de **Nuevo punto** en Resolución MDT y conserva su icono, color y función original. Todos los botones de esta fila tienen la misma altura; cuando el ancho de ventana no permite una sola fila, se redistribuyen sin alterar su orden.
- **Borrar Delineado** pasa a mostrar **Borrar** y mantiene la misma acción y explicación.
- La tabla de Morfología se muestra directamente en Morfometría, sin marco exterior ni título redundante, con márgenes y separación vertical reducidos y cabecera más compacta. Se conservan todos los valores, interpretaciones y enlaces al Método Racional.
- Actualizadas las pruebas de diseño y los contratos históricos para los nuevos textos y orden de las acciones.

# HidroCAUMAX 1.0.158 · Rótulos de las herramientas de cierre (17/12/2026)

- En Resolución MDT de los diálogos IC-5.2 y SNCZI, los botones **Nueva selección** y **Ajuste Punto de Cierre** pasan a llamarse **Nuevo punto** y **Ajuste de punto**. Se actualizan las referencias en mensajes y pruebas; no cambian los iconos, las acciones ni los cálculos.

# HidroCAUMAX 1.0.157 · Accesos CAUMAX y buscador compacto (17/12/2026)

- Dos desplegables inmediatamente a la derecha del botón principal: **Consulta Máximos (naturales)** (icono de río en crecida, M1) y **Método Racional** (icono de cuenca y cierre, R3), con los iconos elegidos por el usuario. Reutilizan las acciones originales de los menús CAUMAX, sin duplicar ni modificar los cálculos nativos. Se actualizan al abrirse y avisan si CAUMAX no está activo.
- **Buscar localidad…** ocupa ahora el último lugar de la barra, con 128 px de ancho y sin botón de búsqueda. Las sugerencias de CartoCiudad aparecen automáticamente tras una pausa de 350 ms de escritura. Seleccionar una sugerencia o pulsar Intro ejecuta la búsqueda y el zoom; no se mueve el mapa mientras solo se muestran candidatos. Los homónimos se distinguen con su municipio y provincia.
- El botón **Abrir proyecto** pasa a mostrar **Abrir**, sin modificar su función.
- Pruebas locales de PyQGIS/Qt: apertura de ambos desplegables, identidad y estados de las acciones oficiales, recarga de CAUMAX, iconos, sugerencias automáticas, selección, Intro y navegación sin alterar el CRS ni las capas.

# HidroCAUMAX 1.0.156 · Buscador de localidades (17/12/2026)

- Nuevo recuadro **Buscar localidad…** en la barra HidroCAUMAX, entre Capas y Satélite. Escribe una población o un municipio de España y pulsa Intro o el botón de búsqueda.
- Consulta asíncrona del geocodificador oficial CartoCiudad (IGN/CNIG), sin credenciales. Si hay homónimos, muestra municipio, provincia y comunidad autónoma para elegir. La consulta específica se realiza con el identificador de la coincidencia.
- Centra y amplía el mapa sobre la extensión de la localidad con un margen útil, transformándola al CRS actual de QGIS. No añade capas ni modifica cierres, resultados, proyección ni herramienta de mapa. Informa si no hay resultados o falla la conexión.
- Pruebas locales de búsqueda, desambiguación, zoom en EPSG:25830 y EPSG:4326, cancelación y consultas reales de Valladolid y San Pedro.

# HidroCAUMAX 1.0.155 · Fuentes externas y calibración histórica de incendios (16/12/2026)

- En **Clasificar / supervisar incendio** se explica sintéticamente la secuencia de clasificación, contraste externo, revisión humana y calibración histórica.
- Al abrir una nueva revisión se inicia en segundo plano la consulta de catálogos públicos: Sentinel-1 GRD CDSE, NASA HLS CMR/STAC, CLMS Burnt Area 300 m CDSE STAC, EFFIS WMS, metadatos de MITECO EGIF y catálogo de inventarios autonómicos (incluido REDIAM WFS cuando procede). Se pueden actualizar y ver resultados y enlaces oficiales. Se conservan estados de consulta, alcance, fechas y extensión en la procedencia. No se fabrican escenas ni etiquetas donde una fuente no responde. NASA FIRMS y Copernicus EMS conservan sus consultas específicas.
- El botón **Calibración histórica** registra casos independientes (GeoTIFF binario o perímetro y superficie observada), ajusta una función monótona por intervalos de puntuación con igual peso total por incendio y reserva incendios completos de prueba. Mínimo tres eventos de ajuste y dos de prueba, de igual estación posterior y resolución. Se rechazan archivos duplicados o eventos con solape espacial/temporal; se conservan Brier por incendio, referencia climatológica, cobertura y fiabilidad por intervalo.
- Solo si el ajuste supera la referencia climatológica en Brier medio de incendios independientes, cubre al menos el 90 % de cada referencia de prueba y conserva ambos resultados en la evaluación, puede exportarse una probabilidad experimental y sus cinco clases en GeoTIFF separados. Los intervalos sin respaldo quedan como NoData. No se sobrescriben ni la propuesta heurística ni la clasificación supervisada.
- Se han comprobado respuestas reales de catálogo de Sentinel-1, CLMS, EFFIS, EGIF y datos.gob.es; no se han descargado ni procesado las escenas externas, ni se ha ajustado un modelo con incendios históricos reales. NASA HLS y EMS no respondieron en este entorno. Los datos no disponibles quedan explícitamente identificados.

# HidroCAUMAX 1.0.154 · MDT fino, Vista 3D y referencias independientes de incendios (16/12/2026)

- Se habilita la selección de MDT nativo de 0,5 m cuando hay una fuente compatible, también mediante GeoTIFF local; se conserva el análisis anterior si la cobertura es insuficiente. No se fabrica detalle por interpolación de un MDT más grueso.
- En la Vista 3D, si el MDT de 5 × 5 m supera los límites, se informa de que se requiere un tamaño de celda superior y se ofrece 25 × 25 m nativo si cabe, previa confirmación. No se altera la consulta hidrológica original. Se adaptan dimensiones, áreas, pendientes, perfiles y salidas a la malla usada.
- Para recortes de los mapas externos de P0, margen de 20 m en malla de 2 m y 10 m en malla inferior a 2 m; los demás recortes conservan su lógica anterior.
- En la supervisión de incendios, se pueden importar perímetro y cobertura evaluada como polígonos independientes (GPKG de capa única, SHP o GeoJSON); fuera de cobertura el dato es desconocido, no negativo. Se evalúan los cuatro umbrales de forma independiente.
- Consulta opcional de productos finales de Copernicus EMS por código EMSR, con coincidencia de fechas y extensión; puede abrirse su descarga oficial. El producto requiere interpretación e importación explícita. Los datos externos no alteran automáticamente la clasificación.
- Continúan pendientes la calibración estadística con incendios históricos independientes, las conexiones automáticas adicionales y la evaluación sobre imágenes reales. Los cinco niveles son evidencia heurística, no porcentajes calibrados.

# HidroCAUMAX 1.0.153 · Clasificación y supervisión de incendios forestales (16/12/2026)

- En **Satélite**, elige Sentinel-2 NBR y dos fechas, anterior y posterior al incendio. Se genera una propuesta automática de cinco niveles de evidencia con dNBR, NDVI, NDMI y MIRBI. Se guarda la propuesta automática sin esperar a la revisión humana.
- **Clasificar / supervisar incendio** permite confirmar o corregir con pincel y polígonos, excluir áreas, revertir, ampliar y desplazar la imagen. Se guardan de forma independiente los GeoTIFF automático y supervisado, el estado de revisión, la puntuación y el historial. Se puede reabrir una revisión guardada.
- **NASA FIRMS** permite consultar focos térmicos con MAP_KEY de sesión; el resultado contextual no altera la puntuación automática. Se puede evaluar frente a un GeoTIFF binario independiente alineado.
- Función de incendios experimental: los niveles son evidencia heurística, no probabilidades estadísticas calibradas; quedan pendientes la validación con incendios históricos reales, la consulta FIRMS con credencial y los restantes conectores externos.
- El diálogo nativo de caudales máximos admite redimensionamiento por lados y vértices. Cuando la Vista 3D excede el límite a 5 × 5 m, se indica aumentar el tamaño de celda o reducir la cuenca. El MDT hidrológico y los criterios de buffer fino permanecen sin cambios.

# HidroCAUMAX 1.0.152 · Vista 3D a escala real y cinco productos de satélite (16/12/2026)

- **Vista 3D** abre el terreno a **1× real**. **Inicio** restablece esa escala. Se conservan las opciones 3×, 5×, 7× y 10×. Para ver estos cambios en una cuenca anterior, genera de nuevo la vista.
- **Satélite** muestra, en este orden, **Meteosat H40B**, **Sentinel 1-SSM**, **Sentinel 2-NBR**, **NDVI** y **NDMI**. Cada sensor conserva sus fechas. Las imágenes en infrarrojo y color natural siguen disponibles en **Guía**.
- La comparación de lluvia y humedad pondera la superficie de cuenca dentro de cada píxel. **Fechas** admite uno o dos GeoTIFF de H40B o SSM de HidroCAUMAX. La descarga de SSM desde Copernicus requiere acceso a la cuenta. Las imágenes guardadas en el HTML se consultan sin conexión.
- En **Umbral Po**, **Ajustar uso** queda a la derecha de **Ver tabla detallada**. Se mantiene la selección de los tres rásteres y se muestra solo la tabla del cálculo interno. Los botones de HYSOGs pasan a **Grupos hidrológicos HYSOGs**, debajo de **Usos del suelo CLC2000**.

# HidroCAUMAX 1.0.151 · Procedencia de los códigos en las tablas de Po (16/12/2026)

- En **Umbral Po**, sitúa el ratón sobre el código de cualquiera de las tres tablas. La ayuda muestra el código CLC de entrada y el código SNCZI aplicado. Distingue las asignaciones supuestas de las elegidas en **Ajustar uso y laboreo**.
- Por ejemplo, si el inventario indica 32120 y se asume 32122, se ven los dos códigos. Si eliges 32121, se identifica tu elección. Se conservan las fórmulas, los valores de los rásteres de referencia y el formato de los proyectos.

# HidroCAUMAX 1.0.150 · CLC2000 de cinco cifras y desglose del umbral de escorrentía (16/12/2026)

- **Umbral Po** muestra en las tres tablas el origen de los usos del suelo. Sitúa el ratón sobre el código para consultar su procedencia. Un mismo código SNCZI puede proceder de varias fuentes dentro de la cuenca.
- Se conserva el inventario del [Institut Cartogràfic Valencià](https://datos.gob.es/es/catalogo/a10002983-corine-land-cover-clc-2000-en-la-comunitat-valenciana) donde aporta cobertura completa. La [colección MiraMon de la UAB y el CREAF](https://www.miramon.cat/SPA/ColleccionsPreferides.htm) permite leer el campo `CODE_00_5` de I&CLC2000 España del IGN, versión 2, a escala 1:100.000. Se comprueba cada componente antes de utilizarlo. La primera consulta nacional descarga unos 250 MB y conserva unos 345 MB en caché. Requiere el [controlador MiraMonVector de GDAL](https://gdal.org/en/stable/drivers/vector/miramon.html).
- Si falta cobertura se consultan también los inventarios de [geoEuskadi](https://www.euskadi.eus/corine-land-cover-pais-vasco/web01-a3ogaoce/es/) y [REDIAM](https://portalrediam.cica.es/descargas?path=%2F01_CARACTERIZACION_TERRITORIO%2F06_USOS_COBERTURAS%2F01_CORINE_LAND_COVER%2FCLC_1990_2000_Andalucia) en sus ámbitos. Para las clases generales de tres cifras se contrastan coberturas compatibles de [SIOSE 2005](https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/SIOSE_2005/FeatureServer/0). Las estimaciones se guardan en `SNCZI_EST` y los códigos originales en `CLC_NAC`. Si persiste la ambigüedad se mantiene la clase general y se indican los supuestos de cálculo.
- El MDT activo define la malla de cálculo de áreas y pendientes. El grupo hidrológico se obtiene de HYSOGs y conserva el detalle de su fuente. Las tablas de referencia cruzan estas zonas con los Po de cada ráster. [MITECO documenta](https://www.miteco.gob.es/content/dam/miteco/es/agua/temas/gestion-de-los-riesgos-de-inundacion/snczi/Mapa-de-caudales-maximos/Acerca_de.pdf#page=3) que CAUMAX 3.0 incorpora cambios de usos de 2006, 2012 y 2018. El Po en milímetros por sí solo no identifica un uso del suelo.
- Al guardar una aplicación se conserva la procedencia de los códigos. Si una edición de CLC queda pendiente, se avisa para que el proyecto guarde los polígonos y el Po que les corresponde.

# HidroCAUMAX 1.0.149 · Edición de aguaceros, umbral de escorrentía y satélite (16/12/2026)

- En **Aguacero Bloques**, la duración «Otra (h)» y el intervalo Δt admiten coma y punto decimal. Las actualizaciones periódicas de CAUMAX respetan las ediciones en curso. Intro confirma el valor.
- En **Editar ráster**, Ctrl + arrastrar añade rectángulos y conserva las intersecciones. Ctrl + clic alterna una celda.
- Las tres tablas de **Umbral Po** permiten destacar cada fila en el mapa. Un segundo clic en **Recorte capa Po** retira de QGIS y del disco las copias temporales sin uso. Se conservan las fuentes, las exportaciones y las ediciones necesarias para el cálculo.
- El Po interno pondera las superficies de cada uso en celdas de 100 m o más. Se consulta el inventario CLC2000 del Institut Cartogràfic Valencià cuando cubre la zona completa. Las tablas distinguen códigos de origen, asignaciones supuestas y número de filas.
- En **Satélite** se muestra la divisoria sobre las imágenes. Los productos meteorológicos incluyen media, mínimo y máximo en la cuenca para los datos cuantificables de cada fecha, excluyendo el buffer.

# HidroCAUMAX 1.0.148 · Umbral de escorrentía y comparación de imágenes de satélite (15/12/2026)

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

# HidroCAUMAX 1.0.147 · Fijar la ventana de análisis (15/12/2026)

- Usa la chincheta de la esquina superior derecha del análisis de caudales máximos (SNCZI) o del Método Racional (IC-5.2). Con la chincheta verde, el análisis permanece en primer plano y sigue abierto al cerrar su ventana de CAUMAX. Con la chincheta inclinada, ambas ventanas se cierran juntas al cerrar CAUMAX. Puedes cerrar solo el análisis en cualquier momento.
- La selección temporal de un punto en el mapa conserva el análisis. Los proyectos recuperados respetan la misma preferencia. Cambiar la chincheta conserva la pestaña, la posición y el tamaño de la ventana.
- QGIS recuerda la elección por separado para caudales máximos, Método Racional automático y modo manual. De inicio se conserva el comportamiento anterior de cada uno. Los dos primeros aparecen fijados y el manual se cierra con su formulario. Si fijas el análisis manual, podrás seguir editando y guardar la aplicación después de cerrar CAUMAX.

# HidroCAUMAX 1.0.146 · Fechas y cambios de superficie en Vista 3D (15/12/2026)

- En **Vista 3D → Satélite → Fechas**, indica dos días y pulsa **Consultar Sentinel-2**. El visor lista las tomas disponibles alrededor de cada día, la separación en días y el porcentaje de nubes de las teselas. Puedes ajustar el intervalo de búsqueda y la nubosidad. Si escribes el mismo día en A y B, el visor propone una toma anterior y otra posterior al suceso cuando las hay. Revisa las fechas seleccionadas antes de pulsar **Aplicar y comparar**.
- **Guía** explica cómo interpretar el color natural, el infrarrojo, el NDVI y el NDMI. El NDMI está relacionado con el agua en la vegetación. La medición de humedad del suelo requiere datos específicos. Para investigar un incendio, contrasta el antes y el después con **NBR · Áreas quemadas** desde **Satélite → Forestal** en QGIS.
- **Áreas** compara NDVI y NDMI en la parte de la cuenca válida en ambas fechas. Muestra medias, cambio B − A, hectáreas y porcentajes de descenso, estabilidad y aumento, cobertura común y superficie excluida. La tolerancia inicial ±0,050 incluye ambos extremos y es ajustable. **Ver cambio en 3D** pinta el descenso en naranja, la estabilidad en gris claro y el aumento en verde. Puedes descargar el resumen en CSV.
- La superficie se estima por centros de píxel en la malla de cada índice. Se utilizan los valores guardados en el HTML con tres decimales. Puede haber diferencias de redondeo respecto al cálculo con los GeoTIFF originales. La cobertura de la cuenca puede diferir de la nubosidad de la tesela. Dos imágenes por sí solas no bastan para atribuir un cambio a sequía o incendio.
- Las imágenes incluidas en el HTML funcionan sin conexión. La consulta opcional transmite a Earth Search la extensión del terreno, las fechas y los filtros. La descarga lee únicamente bloques de los GeoTIFF públicos de Sentinel-2 necesarios para el recorte. **Guardar HTML actual** descarga una copia autónoma con las dos imágenes aplicadas y la tolerancia de comparación. Las fechas del proyecto de QGIS se conservan.

# HidroCAUMAX 1.0.145 · Vista 3D de la cuenca (15/12/2026)

- En **Morfometría**, pulsa **Vista 3D** a la derecha de **Morfología de la cuenca**. Está disponible en el Método Racional y en el análisis de las capas de caudales máximos. La preparación se puede cancelar. Al terminar se abre `Vista_3D.html` en el navegador predeterminado.
- Cada vista ocupa una carpeta propia dentro de `C:\HidroCAUMAX\VISTA3D` en Windows. Incluye la divisoria activa y los puntos de cierre en GeoPackage, el MDT de 5 × 5 m en GeoTIFF, la red D8 de 5 m y, si está disponible, una copia independiente de la red original. Activa **Red original** para compararla en rosa con **Drenaje D8** en azul. La resolución y los resultados de la consulta de QGIS se conservan.
- El HTML lleva los datos incorporados y se puede copiar y abrir sin conexión ni servicios de IA. Utiliza un navegador con WebGL 2 y descompresión de datos compatible. Permite girar e inclinar el terreno, cambiar la escala vertical, consultar cotas y pendientes, ver curvas de nivel cada 10 m, trazar perfiles, consultar el área vertiente y exportar CSV y PNG. En **Hidrología** se muestran los indicadores y la curva hipsométrica.
- La vista usa celdas de 5 m en ETRS89 / UTM 30N cuyos centros están dentro de la divisoria. Ajusta el cierre al centro más cercano dentro de la cuenca, hasta 10 m. Calcula un drenaje D8 propio mediante Priority-Flood desde el cierre, descenso de mayor pendiente y encaminamiento de zonas llanas. El umbral de inicio es el 0,5 % de las celdas de cuenca, redondeado hacia arriba. Las cotas del perfil proceden del MDT original. La superficie rasterizada y el trazado pueden diferir de los de la consulta. La malla debe estar conectada y el recorte admite hasta 8192 píxeles por lado y 20 millones de celdas.
- Se reutilizan los datos locales y la caché. Si falta el MDT de 5 m se necesita conexión para descargarlo del IGN/CNIG. Se intenta completar la ortofoto PNOA y hasta dos fechas de Sentinel-2 con color natural, infrarrojo, NDVI y NDMI. Las consultas a los servicios cartográficos externos utilizan la extensión de la zona. La ausencia de imágenes permite seguir usando el relieve y la hidrología.

# HidroCAUMAX 1.0.144 · Comparación de índices por zonas (15/12/2026)

- En **Satélite**, al comparar dos fechas de NDVI, NDMI o NBR, elige **Cuenca**, **Solo buffer** o **Cuenca y buffer**. La opción **Resaltar zona** atenúa el resto de la imagen en el visor. Los GeoTIFF conservan el recorte completo. **Ampliar visor** oculta los controles de búsqueda.
- La escala de color se adapta al índice o a la diferencia B − A. La cobertura, las medias y los cambios se calculan sobre los píxeles de salida utilizables en ambas fechas. Las hectáreas se estiman con el tamaño de píxel y los centros de celda de cada zona. Si ningún centro cae dentro de la cuenca, se omite su estimación de superficie.
- **Tolerancia ±** clasifica el cambio del índice. Por ejemplo, con el valor inicial 0,050 se cuentan como estables los cambios entre −0,050 y +0,050, incluidos los extremos. El valor se puede ajustar sin descargar de nuevo las imágenes. Es un criterio de comparación que por sí solo no identifica incendios ni pérdida de bosque. **Exportar CSV** guarda el resumen de todas las zonas con la tolerancia elegida, las fechas, la cobertura, las medias y los cambios en hectáreas y porcentaje de la superficie común válida.
- Con **Excluir nubes y sombras**, la máscara se aplica antes de promediar las bandas de Sentinel-2. Al elegir un píxel de salida mayor, cada promedio usa las muestras despejadas disponibles. La cobertura informa de los píxeles de salida válidos, aunque solo una parte de ellos estuviera despejada a la resolución original.

# HidroCAUMAX 1.0.143 · Satélite (15/12/2026)

- En la barra de HidroCAUMAX, **Satélite** permite elegir una divisoria, añadir un buffer de 1 km por defecto y consultar las imágenes disponibles. Con 0 km se recorta únicamente el interior de la cuenca. El contorno de consulta se puede previsualizar en el mapa.
- En **Forestal**, [Sentinel-2 L2A](https://registry.opendata.aws/sentinel-2-l2a-cogs/) ofrece color natural y NDVI a 10 m, NDMI y NBR a 20 m. Puedes limitar la nubosidad de las teselas, enmascarar nubes y sombras y elegir un píxel de salida mayor.
- En **Meteorología**, [NASA GIBS](https://nasa-gibs.github.io/gibs-api-docs/available-visualizations/) ofrece imágenes de temperatura terrestre diurna y nocturna, nubosidad, temperatura del tope de las nubes, tasa de precipitación y cubierta de nieve. Son imágenes en color con leyenda. El catálogo indica las fechas publicadas y se comprueba la cobertura de la cuenca al descargar. IMERG representa una tasa en mm/h, distinta de la precipitación diaria acumulada.
- Elige un intervalo de hasta 366 días o activa **Buscar alrededor de cada fecha** para comparar épocas de años diferentes. Espera a que se actualice la lista y selecciona las observaciones A y B. Desmarca **Comparar** para obtener una sola imagen.
- **Descargar y comparar** crea una carpeta por consulta con los GeoTIFF alineados y un registro de la consulta. Permite mostrar las capas en QGIS y comparar las fechas mediante cortina o lado a lado. Para los índices, la diferencia B − A y las medias se calculan sobre los píxeles válidos en ambas fechas, incluido el buffer. El cambio de NBR utiliza ese mismo orden.
- Las consultas utilizan servicios públicos por Internet. La búsqueda de Sentinel-2 transmite la extensión y los filtros a Earth Search. Los recortes se procesan localmente. Las imágenes cargadas en QGIS se incorporan al archivo de la aplicación correspondiente al guardar.

# HidroCAUMAX 1.0.142 (15/12/2026)

- La pestaña Umbral Po permite calcular una tercera capa en la malla del MDT activo. La tabla reúne grupo hidrológico, uso CLC2000, código SNCZI, pendiente, laboreo, Po y superficie. Permite revisar la asignación de uso y laboreo y localizar cada clase en el mapa.
- El editor de las tres fuentes de Po incluye las tablas CLC-SNCZI con buscador. En la capa interna se puede cambiar el ancho del buffer. La interpretación resume los resultados con reglas locales.
- Al cambiar de resolución en el análisis del Método Racional se actualizan el área, el tiempo de concentración del curso completo y la cruz verde del extremo aguas arriba. La fila del tramo L10-85 se distingue con un azul más claro.
- Guardar APLICACIÓN reúne en un archivo `.hidrocuenca` los datos consultados y generados, las resoluciones disponibles, las capas locales configuradas y la cuenca mínima de cálculo. Se mantiene la lectura de las aplicaciones JSON anteriores.
- Detén el ratón un segundo sobre una capa de HidroCAUMAX para consultar la celda ráster o los atributos de la entidad. La capa activa tiene prioridad entre las visibles.
- El manual ilustrado incluye ejemplos de entrada y resultados, esquemas y fotografías de las diez formas del relieve en Geomorphons.

# HidroCAUMAX 1.0.141 (15/12/2026)

- Pulsa el botón de recorte una vez para mostrar la capa en QGIS. Vuelve a pulsarlo para retirarla del mapa y eliminar los archivos temporales del recorte, incluida su franja de contexto. Una tercera pulsación permite recuperarla.
- Este comportamiento se aplica a las dos fuentes de Po, Pd-T por periodo, los factores K y R, Ccc, HYSOGs, CLC2000, IGME y las variables agroclimáticas seleccionadas, en los diálogos donde están disponibles.
- Se mantienen los resultados y se protegen los originales, las exportaciones, las ediciones aplicadas y los archivos vinculados a proyectos guardados o a otras capas en uso.

# HidroCAUMAX 1.0.140 (15/12/2026)

- «Lluvias Máximas (Pd-T)» aparece justo a la izquierda de «Caudales Máximos» en IC-5.2, tanto en modo automático como manual, y en el análisis de cuenca de SNCZI.
- La tabla de caudales del Método Racional muestra T, Qp-CEDEX y Qp-Externo. Solo se calcula Qp-Externo si has introducido una Pd externa para ese mismo periodo. Esta regla también se aplica a la MCO de 3,5 años. La columna queda en blanco en los demás periodos.
- Las consultas de cuantiles y periodos de retorno usan exclusivamente la serie CEDEX. Si hay datos externos, un aviso aclara que la consulta es de referencia. El Método Racional sigue dando prioridad a la lluvia externa del periodo elegido.

# HidroCAUMAX 1.0.139 (15/12/2026)

- En «Lluvias Máximas (Pd-T)», «Pd-CEDEX (mm)» conserva la media original. Puedes escribir o pegar una columna de valores en «Pd-Externo (mm)». También se registran las lluvias que introduzcas en el Método racional para los periodos de la tabla. Pulsa Supr para volver a usar el dato del CEDEX.
- «Caudales Máximos (Qp-T)» muestra la lluvia aplicada y los caudales de ambas procedencias. Los cálculos dan prioridad al caudal obtenido con la lluvia externa de cada periodo. Las celdas con datos externos tienen fondo azul claro.
- En los modos automático y manual, pulsa la leyenda de las gráficas de lluvias y caudales para mostrar u ocultar cada serie. La visibilidad no cambia los resultados.

# HidroCAUMAX 1.0.138 (14/12/2026)

- «HidroCAUMAX v.1.0» inicia «Actualizar» en segundo plano y a continuación ejecuta la carga oficial de capas de CAUMAX.
- «Capas» crea el grupo «HidroCAUMAX · Capas de referencia» plegado y con la casilla marcada. Si lo despliegas mientras se cargan los servicios, permanece abierto.
- «Abrir proyecto» ejecuta «Limpiar capas» antes de mostrar el selector para un JSON o un paquete .hidrocuenca. Si cancelas la apertura, el mapa queda limpio. Se conservan los archivos en disco, las capas oficiales de CAUMAX y las capas ajenas a HidroCAUMAX.
- El manual de usuario explica los tres cambios en las páginas 5, 7, 40 y 42.

# HidroCAUMAX 1.0.137 (14/12/2026)

- En el Método racional automático, la barra GEA muestra arriba «IC-5.2 Análisis Cuenca» y «Guardar APLICACIÓN». Debajo quedan «Generar capas D8» y «Guardar Divisoria». «Guardar Cierre» sigue disponible dentro del análisis.
- En Cálculo Manual, la fila inferior reúne «Modo automático», «IC-5.2 Análisis Cuenca» y «Guardar APLICACIÓN». También puedes guardar desde la esquina superior derecha del recuadro verde del análisis manual.
- «Abrir proyecto» recupera las aplicaciones manuales en JSON, con o sin punto de estudio. Se conservan las entradas, los valores de referencia, el escenario climático, los ajustes del aguacero y las ediciones por periodo. El manual de usuario explica ambos recorridos.

# HidroCAUMAX 1.0.136 (14/12/2026)

- En «Pluviograma Sintético», el resumen azul ocupa el ancho del gráfico y ajusta la altura al texto. «Tipo de gráfico», el desplegable y «Acumulada» quedan alineados en una fila debajo.
- «Escorrentía (Ei)» en la leyenda permite mostrar y ocultar las columnas rojas también en el hietograma. Las barras expresan la intensidad en mm/h y la escala se adapta a las series visibles. El pluviograma, la tabla y los acumulados conservan los valores en mm.
- La exportación a Excel respeta la selección y las unidades del gráfico. La página 18 del manual explica cómo ver las escorrentías pequeñas. Se conservan los cálculos de lluvia, escorrentía y caudal.

# HidroCAUMAX 1.0.135 (13/12/2026)

- El instalador de Windows y el ZIP de QGIS instalan únicamente HidroCAUMAX. El complemento oficial CAUMAX 3.0 se instala y activa por separado en el mismo perfil de QGIS. Si ya lo tienes, se conservan sus archivos y su estado de activación.
- El Manual de Usuario incluye la instalación independiente, el modo manual, la edición de variables, la consulta en un radio de 500 m y un ejemplo con seis bloques y tres condiciones de humedad. Abre **Ayuda → Manual de Usuario** para consultarlo sin conexión.
- Se mantiene la corrección del cierre de QGIS de la versión 1.0.134. Los cálculos hidrológicos se conservan sin cambios.

# HidroCAUMAX 1.0.134 (12/12/2026)

- El ZIP de QGIS y el instalador de Windows incluyen el ZIP original de CAUMAX 3.0 del CEDEX. La instalación activa CAUMAX e HidroCAUMAX en el mismo perfil y muestra las dos barras de herramientas.
- Si ya tienes CAUMAX instalado, se conserva su carpeta. Desinstalar HidroCAUMAX deja disponible el complemento oficial.
- Se ha corregido un fallo al cerrar QGIS cuando las herramientas de CAUMAX se descargaban antes que las de HidroCAUMAX.

# HidroCAUMAX 1.0.133 (12/12/2026)

- En «Cálculo Manual», la celda del umbral de escorrentía básico (Po) se destaca en naranja claro y mantiene el texto negro. El umbral corregido (Po′) conserva el fondo blanco.

# HidroCAUMAX 1.0.132 (12/12/2026)

- En el método racional, la línea de precipitación Pd-T queda centrada verticalmente entre las filas contiguas. El logotipo de HidroMET conserva el enlace y se muestra al 90 % de su ancho y alto anteriores en ambos modos.
- En «Cálculo Manual», «Modo normal», «Guardar punto de estudio» e «IC-5.2 Análisis Cuenca» comparten una fila. «Guardar Divisoria» y «Generar capas D8» permanecen ocultos y desactivados hasta volver al modo normal.
- «Guardar punto de estudio» guarda en un SHP de puntos el centro exacto del círculo de 500 m, seleccionado en el mapa o introducido mediante X e Y, en ETRS89 / UTM 30N. El círculo de consulta sigue siendo temporal y el cierre del cálculo automático se conserva por separado.

# HidroCAUMAX 1.0.131 (12/12/2026)

- El botón «Modo Manual» bajo el logotipo de GEA muestra el texto en verde fluorescente sobre el fondo verde oscuro habitual. Al entrar en el modo manual, «Modo normal» conserva el texto blanco.

# HidroCAUMAX 1.0.130 (12/12/2026)

- En «Aguacero Bloques», el recuadro azul muestra el coeficiente de escorrentía SCS con tres decimales y su porcentaje con dos, por ejemplo C = 0,018 (1,79 %). Ambos se calculan con la precisión completa de la relación entre escorrentía y precipitación. El cambio se aplica en modo manual y automático.
- El recuadro azul se sitúa a la derecha de «Tipo gráfico». «Acumulada» es la única casilla. Pulsa «Escorrentía (Ei)» o «Coeficiente de escorrentía (Ci)» en la leyenda para mostrar u ocultar cada serie.
- Los dos ejes verticales se ajustan a las series visibles. Ci y la curva acumulada se alternan en el eje derecho. La tabla mantiene todos los valores y el gráfico de Excel respeta la selección.
- En «Detalles del cálculo», la columna de escorrentía acumulada «∑Ei (mm)» aumenta un 20 % respecto a su anchura anterior. El encabezado y los valores quedan centrados.
- En modo manual se muestra «Red 10 km²» de CAUMAX_CAPAS sobre Google Terrain. Durante la selección se ven los tramos de 10 a 50 km² y de más de 50 km² a cualquier escala. El clic libre sitúa el círculo de 500 m en la posición del ratón, sin ajuste a los cauces ni selección de entidades.
- Al terminar o cancelar se recuperan la herramienta y los límites de escala previos. Al salir del modo manual se restaura la visibilidad anterior de las capas respetando los cambios del usuario.

# HidroCAUMAX 1.0.129 (12/12/2026)

- En «Aguacero Bloques» se ve el título «Patrón temporal» y, a su derecha, el nuevo selector «Humedad Antecedente». En ventanas estrechas los dos desplegables pasan juntos a la siguiente fila.
- En modo manual y automático, «Normal Po-II» usa por defecto el Po básico del ráster o el introducido a mano. «Suelo seco Po -I» aplica 2,4191 × Po básico y «Suelo húmedo Po-III» aplica 0,4417 × Po básico. Los cálculos conservan la precisión del valor de partida.
- La humedad afecta únicamente a la escorrentía SCS-MOPU del aguacero. Se actualizan el inicio, los intervalos, la acumulada, los coeficientes de escorrentía, la gráfica, la tabla y la exportación a Excel. El método racional conserva sus correcciones por región y periodo de retorno (Po′ = Po × βm × FT) y su caudal.
- Al abrir una consulta guardada se recuperan la humedad y el Po básico de ese cálculo. Las consultas antiguas usan humedad normal. Para abrir las nuevas consultas con el selector se necesita la versión 1.0.129 o posterior.

# HidroCAUMAX 1.0.128 (12/12/2026)

- En «Aguacero Bloques» se ha eliminado la casilla «Etiquetas». El pluviograma y el hietograma muestran siempre las cifras de los bloques visibles, también al abrir consultas guardadas con la casilla desmarcada.
- El cambio se aplica al modo manual, al cálculo normal IC-5.2, a SNCZI y a los gráficos exportados a Excel. Se mantienen los controles de acumulada y escorrentía y los cálculos de lluvia y caudal.

# HidroCAUMAX 1.0.127 (12/12/2026)

- En «Aguacero Bloques», las columnas de «Detalles del cálculo» ganan un 10 % de anchura respecto al contenido, con redondeo al píxel. El recuadro termina en la última fila visible. A partir de once bloques se puede recorrer la tabla verticalmente.
- Los controles de «Pluviograma Sintético» se distribuyen en función de la anchura disponible. En ventanas estrechas, las cuatro casillas se reparten en dos filas sin barra horizontal. Si hace falta, se abrevia el encabezado de las columnas.
- Se aplica al modo manual, al cálculo normal IC-5.2 y a SNCZI. Se mantienen los cinco apartados del análisis manual, el círculo rojo de 500 m, las cinco celdas azules y la escorrentía SCS sin la línea de comparación.
- Se conserva el orden de los bloques alternos. En el ejemplo de seis intervalos, la lluvia en mm sigue la secuencia 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22.

# HidroCAUMAX 1.0.126 (12/12/2026)

- En «Modo Manual», «IC-5.2 Análisis Cuenca» abre cinco pestañas. Se conservan Caudales Máximos (Qp-T), Lluvias Máximas (Pd-T), Umbral Po, Aguacero Bloques y Agroclimático. Los nombres se acortan en ventanas estrechas. Se abre primero el aguacero, con el resumen SCS y sin la línea de comparación con el cálculo racional. No hay morfometría, perfil ni curva hipsométrica porque el cálculo manual no delimita una cuenca.
- Al entrar se oculta «Red 10 km²» en CAUMAX_CAPAS y se activa Google Terrain si está cargado. Al salir se recupera la visibilidad previa, respetando los cambios del usuario.
- «Seleccionar en mapa» crea un polígono SHP temporal centrado en el clic, con radio de 500 m, interior transparente y contorno rojo. Otro clic sustituye el círculo anterior. Se retira al salir del modo manual.
- Las medias de Pd, I1/Id y, si se activa, Ccc ponderan el área de cada celda dentro del círculo. Los coeficientes βm y FT proceden de la región del centro. Todos los datos del formulario se pueden corregir y el caudal se actualiza al editar. El área y el umbral básico Po siguen siendo los introducidos por el usuario.
- En «Datos de entrada» las etiquetas y cifras se muestran en negro. Pd-T, Ccc, I1/Id, βm y FT mantienen el fondo azul claro incluso al editarlos. Las demás casillas tienen fondo blanco.
- En Caudales y Lluvias se pueden consultar las curvas en ambos sentidos y completar Pd y Ccc por periodo, incluso sin punto. El periodo activo se edita en el formulario. Los valores manuales de βm y FT se aplican a toda la serie. Los ajustes individuales de lluvia e intensidad corresponden al periodo elegido.
- Umbral Po muestra los correctores por periodo y, con punto de estudio, compara los dos mapas de Po y consulta suelos, usos del suelo e hidrogeología. Agroclimático consulta las variables del MAPA sobre el mismo círculo. Las herramientas de edición de rásteres que requieren una divisoria quedan fuera del modo manual.
- Se conserva el orden de los bloques alternos. En el ejemplo de seis intervalos, la lluvia en mm sigue la secuencia 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22.

# HidroCAUMAX 1.0.125 (12/12/2026)

- «Modo Manual» vuelve a estar bajo el logotipo GEA. El diálogo normal conserva sus 19 casillas editables. «Modo normal» recupera el cálculo anterior al salir del formulario manual.
- Selecciona un punto libre sobre Google Relieve o el mapa actual. Cuando Google Relieve está cargado y el lienzo no tiene un tema fijo, se muestra temporalmente para el clic. Al terminar se recuperan las capas anteriores. No se busca la red de drenaje ni se utiliza un MDT para delimitar la cuenca.
- Un polígono SHP temporal de 500 m de radio permite promediar Pd e I1/Id y, si se activa, Ccc. La media pondera la superficie de cada celda dentro del círculo. El círculo se retira al seleccionar otro punto o salir del modo manual. βm y FT proceden de la región de CAUMAX que contiene el centro.
- Elige un periodo de la lista o escribe uno de 2 a 500 años. Los periodos intermedios se interpolan en ln(T) dentro de la cobertura disponible. La opción inicial «Sin cambio climático» aplica Ccc = 0 %. Para escenarios CEDEX sin cobertura se puede introducir Ccc a mano.
- Introduce el área de la cuenca en km², Po en mm y Tc en horas. También puedes calcular Tc con la longitud y las cotas máxima y mínima. El círculo nunca aporta el área de la cuenca. El límite de 50 km² del cálculo racional se aplica al área introducida, sin condicionar el clic. Las casillas con marca verde conservan el valor manual hasta que se borra. Un cambio de punto vuelve a consultar los datos espaciales.
- «IC-5.2 Análisis Cuenca» abre directamente «Aguacero Bloques» sin divisoria. La IDF genérica utiliza la intensidad diaria efectiva, con las correcciones aplicadas una sola vez. El cálculo SCS-MOPU utiliza el Po básico. La comparación racional utiliza C por la precipitación total del aguacero seleccionado. El análisis conserva la duración, el número de bloques y el patrón al volver a abrirlo durante el mismo cálculo.
- En los bloques alternos, el segundo mayor se sitúa antes del máximo central y el tercero después. Para el ejemplo de seis intervalos, el orden en mm es 3,58 · 5,16 · 9,84 · 28,03 · 6,70 · 4,22.

# HidroCAUMAX 1.0.124 (12/12/2026)

- El Método racional vuelve a tener un solo diálogo. Conserva la búsqueda de ríos, el punto de cálculo, «Calcular variables intermedias» y el logotipo GEA en las dos filas del pie.
- Puedes escribir en cualquiera de las 19 casillas de «Variables intermedias». Una marca verde indica que el valor se ha fijado a mano. Al borrar la casilla se recupera el cálculo automático. Al elegir otro punto se eliminan las correcciones del anterior.
- Cada edición actualiza las variables dependientes y el caudal en cuanto se dispone de los datos necesarios. Por ejemplo, la distancia y las dos cotas determinan Tc, salvo que introduzcas Tc directamente. La precipitación de cálculo P(Tc) es informativa. Para calcular Q se usan C, I, A y Kt con dos decimales.
- Mientras haya correcciones manuales, el informe PDF y el ajuste de frecuencia originales de CAUMAX quedan desactivados porque utilizan los datos originales de la cuenca.

# HidroCAUMAX 1.0.123 (12/12/2026)

- En «Aguacero Bloques» de IC-5.2 y SNCZI, el máximo central ocupa el segundo intervalo central cuando el número de bloques es par. A igual distancia del máximo, el incremento mayor va antes. Se conservan la precipitación total y los demás patrones.
- En «Modo Manual», un clic crea una capa temporal de punto con un círculo transparente de 500 m de radio y consulta Pd, Ccc e I1/Id en la celda seleccionada. Puedes sustituir los valores automáticos. Si escribes mientras se actualiza un ráster, se respeta tu edición. Al borrar la sustitución se recupera el valor automático.

# HidroCAUMAX 1.0.119 (11/12/2026)

- El diálogo Método racional muestra las etiquetas y valores en negro. La etiqueta y el valor de Ccc van en rojo, con fondo rojo muy claro en la celda.
- El botón verde «Calcular» tiene un 10 % más de anchura.

# HidroCAUMAX 1.0.118 (11/12/2026)

- La tabla de CORINE 2000 se calcula automáticamente dentro de la divisoria activa. Si fallan las consultas vectoriales, se usa la salida vectorial KML del WMS histórico del IGN. También se reconoce el ZIP oficial guardado en Descargas o en la carpeta CLC2000 de resultados.
- «Recorte capa CLC» añade el vector al mapa con la opción de búfer elegida. Cambiar de cuenca vuelve a calcular solo la tabla.

# HidroCAUMAX 1.0.117 (11/12/2026)

- La identificación de versión en las consultas de interpretación usa los metadatos del complemento. La preparación de la próxima publicación usa esa misma fuente.

# HidroCAUMAX 1.0.116 (11/12/2026)

- Aguacero Bloques: el resumen muestra Id-T en mm/h a partir de la precipitación diaria corregida dividida entre 24. El mismo valor se usa al abrir un cálculo guardado.

# HidroCAUMAX 1.0.115 (11/12/2026)

- Caudal punta: Qp = C × I × A × Kt / 3,6 utiliza los cuatro factores visibles redondeados a dos decimales antes de la multiplicación. El mismo criterio calcula los caudales de apoyo del ajuste nativo GEV para periodos intermedios y MCO.
- Pd-T con periodo manual: la celda azul muestra la precipitación media espacial interpolada para el T solicitado. Usa los datos de Análisis de cuenca cuando está vinculado; si no está abierto, utiliza la última serie válida conservada para esa cuenca o los seis cuantiles CEDEX de la cuenca nativa. Se mantiene el ajuste nativo de caudales.
- Umbral Po: compara las capas incluidas de AdrLBallesteros de 100 m y MITECO/CAUMAX de 500 m. Cada una tiene sus propios estadísticos, recorte, exportación, rampa y editor.
- Selección exclusiva de la fuente de Po, con MITECO de 500 m por defecto en nuevas cuencas. La media seleccionada se aplica al Método racional y el caudal se actualiza al cambiar de fuente, de delimitación o de resolución. Los proyectos guardan la selección y sus resultados.

# HidroCAUMAX 1.0.114 (11/12/2026)

- Método racional: los rótulos de las variables intermedias se muestran en negro. Los valores de Área, Intensidad de cálculo, Coeficiente de escorrentía y Coeficiente de uniformidad quedan en negrita.

# HidroCAUMAX 1.0.113 (11/12/2026)

- El Método racional actualiza la precipitación de cálculo P_Tc-T = I_Tc-T × Tc al terminar el cálculo nativo, incluso cuando CAUMAX escribe la intensidad con las señales de edición bloqueadas.
- El recorte CLC2000 abre capas de GeoPackage, ZIP y Shapefile también con versiones de GDAL que no permiten iterar el dataset directamente.

# HidroCAUMAX 1.0.112 (11/12/2026)

- Lluvias Máximas: las consultas se llaman «Consultar T -> Pd-T» y «Consultar Pd-T -> T». En IC-5.2 se precargan con T y P_Tc-T del Método racional y admiten editar los dos valores.
- Para un T intermedio, la celda Pd-T del Método racional muestra la media de la cuenca activa calculada en Lluvias Máximas. Se conserva el ajuste nativo de caudales CAUMAX con los seis periodos de apoyo.
- Cambio climático CEDEX: se acorta la indicación para aplicar Ccc y se retira el texto del Ccc aplicado. Recortar, Exportar y Editar ráster quedan justo debajo de la tabla.
- Torrencialidad: el factor K (I1/Id) y su valor aparecen juntos en una sola línea.
- Usos del suelo CLC2000: consultas vectoriales de respaldo en la EEA y reutilización del archivo vectorial local. El diálogo añade el WMS del IGN «Superficies de cubierta terrestre» y el WMS histórico «CORINE 2000» para visualizar las capas en el mapa.
- Resolución MDT: tras cambiar de terreno, el Tc(L) del curso principal mostrado en Morfometría es el que recibe el diálogo Método racional. Se deja pendiente el caudal cuando el nuevo terreno carece de un Tc válido.

# HidroCAUMAX 1.0.111 (11/12/2026)

- Método racional: actualiza los rótulos de las variables y muestra en una línea el coeficiente regional βm junto a «Valores recomendados».
- Resultado: resalta «Calcular» en verde y la casilla de caudal con un fondo verde claro.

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
- Aguacero Bloques: el cálculo SCS aplica el Po básico sin corregir. La escorrentía por intervalo se dibuja en rojo claro y su acumulado como una línea roja oscura. Los controles se llaman «Duración: D (h)» y «Patrón temporal»; el selector de duración queda compacto y Δt gana un 10 % de anchura.
- En el Método Racional, el resumen del aguacero aparece debajo de la línea racional como «Aguacero de cálculo: Intensidad = … mm/h -- Duración = … h = … min -- Precipitación = … mm.». La línea racional muestra T, Pd-T, Id-T y Tc con su equivalencia en minutos, ambos con dos decimales.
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
- Se preservan exactamente las 3.653 celdas originales de cada capa CEDEX completa. Se añaden 383 celdas climáticas de borde, incluido un margen de una celda para los polígonos nativos. Cada valor añadido se identifica como estimación de HidroCAUMAX, no como dato oficial CEDEX.
- Kriging local con 32 vecinos y covarianza exponencial ajustada. Se comparó con regresión por altitud del MDT nativo mediante cinco particiones espaciales (300 celdas reservadas por capa). La altitud no mejoró la validación de estas capas; se seleccionó kriging ordinario en las 24. RMSE de 1,51 a 2,90 puntos porcentuales de tasa de precipitación. Distancia máxima al apoyo oficial más próximo: 34,6 km en el conjunto ampliado. No es una garantía de error local ni del caudal.
- Cada alternativa informa de la fracción oficial significativa, oficial no significativa y estimada de la cuenca. El aviso persiste en la selección, proyecto, tooltip del Ccc, informe y metadatos de capa/recorte/exportación. Las tasas son cambios de precipitación; el caudal se recalcula con el Método Racional existente.
- Catálogo, máscara de procedencia, incertidumbre condicional y SHA-256 incluidos. Construcción reproducible con scripts/prepare_climate_coverage.py; no se ejecuta kriging ni se descarga información durante la consulta.
- Se mantienen los ajustes de interfaz de 1.0.104, la aplicación explícita de una alternativa, las fórmulas, el restablecimiento Ccc=1 y los límites existentes de T (CEDEX 10–1000; aplicación racional hasta 500 años). La cobertura climática no amplía por sí sola el terreno/drenaje de CAUMAX ni su validez hidrológica.
- Panel Ccc: separador horizontal azul oscuro de 3 píxeles entre RCP4.5 y RCP8.5; anchura de las columnas aumentada un 10 %. La ayuda azul explica cómo seleccionar la fila que se aplicará; «Aplicar Ccc al Método Racional» y «Restaurar Ccc = 1,00» quedan apilados a la derecha, con el estado del Ccc debajo.
- Aguacero Bloques del Método Racional: el título pasa a «IDF genérica 5.2-IC»; la línea siguiente conserva A, Pd, Tc, I1/Id y el periodo de retorno. Se compacta el selector del patrón para mostrar «N.º bloques» en una línea, Δt se muestra con un máximo de dos decimales y el resumen pasa a «Id-T=… mm/h · Duración total D = … min · Precipitación total = … mm», sin KA.

# HidroCAUMAX 1.0.104 (10/12/2026)

- Ccc sin huecos interiores en la cobertura oficial: se añaden las 24 capas CEDEX SQRT-R de tasas medias completas (meanrelc), además de las 24 significativas. Todos los valores significativos coinciden exactamente. No se realiza kriging ni interpolación espacial ni se inventan valores fuera del ámbito CEDEX. Cálculo sin conexión, con verificación de fuentes y SHA-256.
- Cada alternativa informa de la superficie de cuenca con tasas no significativas (α=0,10). La procedencia se conserva en la selección, proyecto guardado, informe, ráster y recorte; Ccc y la interpolación existente en ln(T) mantienen sus fórmulas.
- Panel climático: separadores azul oscuro entre escenarios y después de Horizonte; columnas ampliadas un 10 % y un 5 % adicional; aviso azul abreviado y Aplicar/Restaurar apilados a la derecha. Se oculta la línea de contexto válida. Se reduce otro 10 % la altura de los seis botones y se usan «Recorte capa» y «Exportar capa».
- Una consulta recuperada distingue el Ccc histórico de una corrección activa. Aplicar/Restaurar requieren el cálculo nativo preparado; las ayudas explican el orden Aplicar → Recorte → Exportar/Editar. El cálculo de alternativas sigue siendo automático.
- Método racional: resultados numéricos más estrechos, formato coherente de Ccc, texto Pd-T centrado verticalmente y fondo rojo muy claro en su celda; precisión y valores conservados.
- IC-5.2 y SNCZI: unidades a la derecha del Factor R medio; título «Erosividad de la lluvia: Factor R - USLE (MITECO · INES, 25x25m)»; se elimina la línea visible de fuente. «Manejo Proyecto» pasa a la izquierda del botón de guardado, con «Guardar APLICACIÓN» en el Método racional.

# HidroCAUMAX 1.0.103 (10/12/2026)

- Panel climático: líneas azul oscuro de 3 píxeles entre escenarios y a la derecha de Horizonte. Columnas ampliadas un 10 % y un 5 % adicional. Aviso azul y controles de aplicación en una columna a la derecha; estado de Ccc debajo. Nota inferior: «Tasas del CEDEX (SQRT-R, α=0,10)».
- Método racional: Ccc comparte fondo, color y alineación con Pd-T. Campos de variables más estrechos, ajustados a la fuente, y menor anchura mínima del diálogo. Se mantienen valores, precisión, señales y cálculos.

# HidroCAUMAX 1.0.102 (10/12/2026)

- Panel climático: escenarios y tres horizontes alineados a la izquierda; horizontes en una sola fila. Tabla con columnas ajustadas al contenido, filas compactas y texto centrado. Botones inferiores con anchura ajustada y altura aproximada del 80 %.
- Cálculo automático de las alternativas Ccc al abrir una cuenca válida y al cambiar escenario, horizonte, periodo de retorno, cuenca o resolución. Los cambios consecutivos se agrupan y los cálculos obsoletos se cancelan. Se conserva la selección explícita de Aplicar, las fórmulas y las capas locales.

# HidroCAUMAX 1.0.101 (10/12/2026)

- Ccc sin conexión: se incorporan las 24 capas oficiales CEDEX SQRT-R de tasas medias significativas (RCP4.5/RCP8.5; 2011-2040/2041-2070/2071-2100; T=10/100/500/1000). La lectura local sustituye la descarga que podía fallar con WinError 10054. Se conservan valores, rejilla, CRS, NoData y fórmulas; las capas y su procedencia se verifican con SHA-256.
- Análisis Cuenca: texto y borde cian en los accesos del Método racional y la consulta de caudales máximos, con estado deshabilitado diferenciado y sin cambiar D8.
- Tabla Qp-T integrada: todas las filas visibles sin desplazamiento vertical, incluida MCO y periodos adicionales; Etiqueta debajo y gráfico con la altura anterior de 203 píxeles.
- El empaquetado exige las 24 capas íntegras para generar ZIP, EXE e índice QGIS coherentes.

# HidroCAUMAX 1.0.100 (10/12/2026)

- Método racional: los elementos de Periodo de retorno y las dos líneas de Resultado quedan alineados a la izquierda de sus recuadros.
- Valores recomendados reduce su anchura y altura un 5 %, redondeado al píxel más próximo, conservando el texto y su función.
- Resultado: Gráfico ley de frecuencia, Información del ajuste, Informe (PDF) y Cerrar comparten la fila inferior. Los cinco botones de Resultado tienen la misma altura que los de GEA.
- Búsqueda de ríos alinea su texto con el título de Periodo de retorno y conserva la flecha de despliegue, ahora a la derecha.
- Análisis de cuenca IC-5.2 y SNCZI: se ocultan el aviso de recálculo MDT completado y el recuadro de resolución/coordenadas, conservando el contexto y los mensajes de progreso o error.
- Caudales máximos IC-5.2: gráfico al 95 % de su altura anterior con elementos proporcionados; Etiqueta bajo la tabla, sin los controles visibles de Cuadrícula ni Escala logarítmica. Se mantiene la cuadrícula y la escala logarítmica inicial.
- Se mantienen los cálculos, la precisión, los controles y las conexiones originales.

# HidroCAUMAX 1.0.99 (10/12/2026)

- Método racional: periodo y MCO alineados a la derecha; coordenadas X/Y junto a sus casillas; Valores recomendados junto al coeficiente regional.
- Resultado: Calcular, Caudal, Periodo de retorno, Informe (PDF) y Cerrar en una línea compacta. Gráfico ley de frecuencia e Información del ajuste permanecen debajo. Casillas de resultados más estrechas.
- Seleccionar en mapa y los cuatro botones GEA aumentan su altura un 5 %, redondeado al píxel más próximo. Se conservan cálculos, precisión y conexiones originales.

# HidroCAUMAX 1.0.96 (09/12/2026)

- **IC-5.2 y SNCZI:** los diálogos «Análisis Cuenca» permanecen visibles sobre las demás ventanas de CAUMAX y QGIS, conservan la posición y el tamaño elegidos y no se cierran cuando se cierra el diálogo nativo de Método racional o de Consulta de caudales máximos. Se conserva el resto del comportamiento y de los cálculos.

# HidroCAUMAX 1.0.94 (09/12/2026)

- El asistente de instalación de Windows muestra el nombre público exacto **HidroCAUMAX 1.0**. La revisión técnica **1.0.94** se conserva para las actualizaciones y la verificación del paquete.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.94**, con la nueva identificación del instalador.

# HidroCAUMAX 1.0.93 (09/12/2026)

- En **Lluvias Máximas (Pd-T)** de los dos análisis, **IC-5.2 y SNCZI**, los títulos pasan a ser exactamente **Precipitaciones máximas anuales en la cuenca (CEDEX, 500x500m)** y **Torrencialidad de la lluvia (CEDEX, 500x500m)**.
- La sección de Factor R utiliza el título exacto **Erosividad de la lluvia: Factor R - USLE (INES, 25x25m)**, también en **IC-5.2 y SNCZI**.
- Manual de usuario de **38 páginas**, índice interactivo y vistas de ayuda actualizados a **1.0.93** con los tres encabezados. Se conservan las mejoras de la revisión 1.0.92.

# HidroCAUMAX 1.0.92 (09/12/2026)

- En **Método Racional**, la fila **Factor de Intensidad (mm/h)** muestra automáticamente la intensidad media diaria corregida: **Id = precipitación corregida / 24**, con dos decimales y coma decimal. Por ejemplo, **63,91 / 24 = 2,66 mm/h**. La celda es de solo lectura y se actualiza al cambiar la precipitación corregida.
- CAUMAX conserva por separado el multiplicador adimensional **Fa**, necesario para obtener **I = Id × Fa** y el caudal. En el ejemplo, **Fa = 3,00** e **I = 7,99 mm/h**; los dos decimales de Id son de presentación.
- La barra **GEA** usa siempre dos filas: arriba **Guardar Cierre → Guardar Divisoria → Generar capas D8**, con **D8 en azul oscuro**; debajo, **IC-5.2 Análisis Cuenca**. El logo queda a la izquierda de ambas filas.
- **Búsqueda de ríos** aparece plegada y su botón de flecha despliega los controles originales **Nombre** y **Zoom**. Se elimina el espacio vacío de 40 px bajo **P0 corregido** y las cifras reciben margen interior izquierdo para que se vea el primer dígito completo.
- **Método Racional** abre con el tamaño original, ajustado al área útil si la pantalla es más pequeña, y permite redimensionar desde sus **cuatro esquinas**. Conserva la cuadrícula original; solo **Variables intermedias** incorpora desplazamiento cuando falta espacio. **Resultado** y los botones permanecen accesibles y se respetan los ajustes manuales de tamaño.
- **Factor R**, en **IC-5.2 y SNCZI**, acepta las descargas WCS válidas con bloques TIFF de borde completos y utiliza compresión sin pérdida **DEFLATE**. Mantiene los valores y la malla oficial de **25 m**. La referencia, los recortes y sus estilos de exportación utilizan la rampa **cpt-city `ncl/precip2_17lev`**.
- Manual de usuario, índice interactivo y vistas de ayuda actualizados a **1.0.92**, con **38 páginas** y los cambios de variables, formulario y Factor R documentados.

# HidroCAUMAX 1.0.91 (09/12/2026)

- Nuevo acceso directo **Generar capas D8** en la zona GEA del **Método Racional**, inmediatamente a la derecha de **IC-5.2 Análisis Cuenca**.
- El acceso mantiene el estilo, el icono y la función del botón original de **IC-5.2 Análisis Cuenca**, que se conserva en su ubicación.
- Los cuatro botones ocupan una fila si caben al ancho original; en caso contrario, **IC-5.2 Análisis Cuenca | Generar capas D8** quedan en la primera fila y **Guardar Cierre | Guardar Divisoria** en la segunda, con el logo a la izquierda abarcando ambas. Se conserva el **ancho y el alto originales** del diálogo.
- Manual de **38 páginas**, índice interactivo y vistas de ayuda regenerados para documentar ambos accesos, con revisión **1.0.91** y fecha **09/12/2026**.

# HidroCAUMAX 1.0.90 (08/12/2026)

- **Factor de Torrencialidad (K) [I1/Id] = valor** queda en una única línea en los análisis **IC-5.2 y SNCZI**, con el valor dinámico rojo y en negrita.
- Nueva sección **Erosionabilidad de la lluvia Factor R - USLE** debajo de K, con media, máximo, mínimo y desviación típica sobre la divisoria de la cuenca activa, recalculados al cambiar MDT o aplicar una edición del recorte.
- Fuente numérica oficial **MITECO · INES · Factor R** a **25 m**, mediante WCS, añadida en último lugar de **HidroCAUMAX · Capas de referencia**. Rampa continua de azul claro para valores bajos a azul oscuro para valores altos.
- Descarga y caché de la zona necesaria; valores y unidades originales **10²·J·cm·m⁻²·h⁻¹ (media anual)**. Se mantiene la resolución de R y se pondera por la superficie de intersección real de cada celda con la divisoria del MDT seleccionado. NoData y Buffer exterior quedan fuera de los estadísticos.
- **Recortar capa R**, **Exportar capa R**, **Buffer** y **Editar Raster** disponibles en ambos accesos. Carpeta predeterminada **Factor R_Recortes**. Se conserva el original, la edición recalcula los resultados y las aplicaciones guardadas recuperan sus valores y recortes.
- El Factor R describe erosividad de la lluvia y no modifica las variables del cálculo racional. Se mantienen las funciones de K, Pd, P₀, selección de período y Aguacero Bloques.
- **Aguacero Bloques** compacta los controles en una fila y añade **Duración (h): Tc / Otra (h)**. Otra se inicializa con Tc y permite edición directa y pasos de un minuto. N y Δt se coordinan para conservar la duración exacta seleccionada; las configuraciones antiguas mantienen su duración original en modo Otra.
- Ambas gráficas reducen su altura al **80 %**. **Pluviograma Sintético** aparece antes de las tablas; **Valores del pluviograma** y **Valores de la curva IDF** quedan plegados inicialmente. Se retiran Cuadrícula, Formato y Restablecer vista de la interfaz, conservando zoom, desplazamiento y doble clic.
- **Tipo gráfico: Pluviograma (mm) / Hietograma (mm/h)** se alinea con **Etiquetas** y **Acumulada**. **Exportar Aguacero e IDF** reduce su altura y mantiene todos los formatos.
- La pestaña se incorpora también al diálogo **SNCZI**, utilizando **A, Tc(L) e I1/Id de la cuenca activa** y **Pd(T) de Lluvias Máximas** para el período consultado en Caudales Máximos. Actualización automática al cambiar período, MDT o los rásteres de lluvia y torrencialidad. IC-5.2 conserva las entradas de su cálculo nativo.
- **IC-5.2 y SNCZI** se abren sobre el diálogo CAUMAX de origen: misma anchura exterior, borde derecho alineado y título de CAUMAX visible por encima. La altura llega hasta el límite útil de la pantalla, respetando la barra de tareas. Después de la colocación inicial se conservan los movimientos y redimensionamientos manuales.
- **Duración (h)** incluye, exclusivamente en SNCZI, un icono consultable al pasar el ratón o pulsarlo: para cuencas de tamaño >50 km², D=Tc no necesariamente es el escenario más desfavorable. La selección inicial sigue siendo Tc y el aviso no bloquea el cálculo.
- Manual, ayuda integrada, documentación e instaladores actualizados a **1.0.90**.

# HidroCAUMAX 1.0.89 (08/12/2026)

- Publicación conjunta de las mejoras del **Método Racional**, los análisis **IC-5.2 y SNCZI** y **Aguacero Bloques**, con la misma revisión en el paquete y el manual de usuario.
- Manual ampliado a **36 páginas**, con una referencia de las variables, sus colores y las transferencias automáticas al Método Racional. Documenta el formulario fijo, los fondos de Morfometría y los enlaces de precipitación.
- El recorrido de **Torrencialidad de la lluvia** explica el valor junto a la etiqueta, la simbología original **I1Id** y las operaciones de recorte, edición, exportación y reapertura.
- El capítulo **Aguacero Bloques** identifica la precipitación diaria del cálculo nativo y el alcance de la IDF, las gráficas, los controles y las exportaciones.
- PDF, índice interactivo y vistas de ayuda regenerados; documentación y enlaces de instalación actualizados a **1.0.89**.

# HidroCAUMAX 1.0.88 (08/12/2026)

- **Método Racional** recupera el tamaño y la distribución original de CAUMAX. Se retiran las asas de redimensionamiento y la redistribución automática añadidas a ese formulario. Los análisis **IC-5.2** y **SNCZI** conservan su comportamiento actual.
- La anotación `[rásteres CEDEX]` de **Precipitación (mm)** aparece en negro y con peso normal, sin cursiva.
- El texto pasa a ser exactamente **Estimación Serie Histórica HidroMet ESP**. El enlace se aplica únicamente a **HidroMet ESP** y al icono original de la aplicación.
- La altura del icono coincide con la celda de precipitación y se adapta a sus cambios de tamaño.
- En **IC-5.2 y SNCZI**, el valor de **Factor de Torrencialidad (K) [I1/Id]** queda inmediatamente después de su etiqueta.
- El recorte K conserva el renderizador, los colores, las clases y la transparencia del ráster original de CAUMAX, con NoData y Buffer correctos. La simbología se recupera tras editar, exportar y reabrir la aplicación, incluso sin la capa original; los recortes históricos se abren sin modificar sus archivos ni sus huellas guardadas.
- Documentación y manual de **35 páginas** actualizados a la revisión **1.0.88**.

# HidroCAUMAX 1.0.87 (08/12/2026)

- **Método Racional** se puede redimensionar desde los cuatro bordes y las cuatro esquinas. Las filas se redistribuyen según el ancho, las variables usan dos columnas cuando caben y el formulario ofrece desplazamiento vertical al reducir su altura. Los botones de acción permanecen visibles.
- En **IC-5.2**, aplicar un MDT más fino que 500 m traslada automáticamente el área y **Tc(L)** de la cuenca activa al cálculo racional. Sus etiquetas y valores se muestran en rojo y se actualiza el caudal.
- Las dos primeras filas de Morfometría tienen un azul aclarado un **50 %** y ya no ofrecen confirmación manual. **Tc(L10-85)** tiene un azul aclarado un **75 %** y conserva la consulta antes de aplicarlo. Estos cambios se limitan a Método Racional e IC-5.2.
- En **Lluvias Máximas (Pd-T)** de **IC-5.2 y SNCZI**, la sección **Torrencialidad de la lluvia** muestra en rojo y negrita la media de **I1/Id** sobre la divisoria activa. Se actualiza al cambiar el MDT e incluye **Recortar capa K**, **Exportar capa K**, **Buffer** y **Editar ráster**.
- El **Método Racional** recibe automáticamente ese I1/Id y recalcula el caudal. Las etiquetas de A, Tc, I1/Id, P0 y P0 corregido se muestran rojas cuando cambia su valor, con texto de peso normal. Los valores modificados también son rojos; **A, I, C y Kt** son las cuatro celdas finales resaltadas en negrita.
- El **Coeficiente corrector de P0 (-valor medio-)** muestra su valor en azul oscuro. La etiqueta de uniformidad pasa a **Coeficiente de uniformidad (Kt)**.
- En **IC-5.2**, Pd(T) muestra el formato **Pd(T100) media = 80,76 mm**, con `= 80,76 mm` en rojo y negrita. La precipitación del período del Método Racional se aplica automáticamente y recalcula Q al actualizar el MDT o editar el ráster. Los períodos no estándar y la máxima crecida ordinaria utilizan la serie completa de seis cuantiles actualizados.
- **Precipitación (mm)** tiene fondo azul muy claro y valor azul oscuro, que pasa a rojo al cambiar respecto al original. Su etiqueta incorpora **[rásteres CEDEX]** en cursiva azul oscuro, **Estimación Serie Histórica con HidroMet ESP** y el logo enlazado a la aplicación. La fila admite ajuste de líneas al estrechar la ventana.
- IC-5.2 abre en **Caudales Máximos (Qp-T)**. La fila y el punto seleccionados corresponden al cálculo vigente: azul oscuro en la tabla y círculo amarillo en el gráfico. La MCO conserva su fila y punto sin resaltado automático salvo cuando es el cálculo activo. El fragmento **Para T=… → Qp=… m³/s** del resumen aparece en negrita con fondo cian claro.
- Guardar y abrir una aplicación conserva los valores efectivos utilizados en el cálculo, su precisión y las marcas de edición, junto con el caudal guardado.
- **Aguacero Bloques** es la sexta pestaña de **IC-5.2**, además de las cinco comunes con SNCZI. Lee A, Pd, Tc(L) e I1/Id del Método Racional actual; Pd es exactamente el contenido de **Precipitación (mm)** (`txtRainfall`) y recibe la reducción areal una sola vez.
- **Número de bloques**, **Duración de cada bloque (min)** y **Patrón de distribución temporal** controlan el aguacero. Hay seis repartos: máximo central, al 25 %, al 75 %, al inicio, al final y uniforme. La duración D = N × Δt es independiente de Tc; los bloques conservan P(D) sin redondear los resultados internos.
- La **IDF genérica 5.2-IC (Fa)** y el **pluviograma** incorporan tablas, controles de presentación y marcadores Tc/D. El botón **Exportar IDF y Pluviograma** ofrece XLSX con datos y gráficos vinculados y exportación conjunta de las figuras a PNG, SVG y PDF.
- Manual regenerado con **35 páginas**, capítulo específico de Aguacero Bloques e índice interactivo actualizado. Revisión **1.0.87**, de **08/12/2026**.

# HidroCAUMAX 1.0.86 (07/12/2026)

- IC-5.2 se abre en **Morfometría**. El resumen de **Suavizado divisoria** compacta A, P, Kc e Ic y muestra T y Qp en IC-5.2.
- El P₀ medio de la cuenca activa se aplica automáticamente en el campo **P0 (mm)** del Método Racional, se muestra en rojo y actualiza el cálculo de caudales.
- **Caudales Máximos (Qp-T)** incorpora la máxima crecida ordinaria a la tabla y al gráfico con el periodo regional y el ajuste de CAUMAX. Manual PDF actualizado.

# HidroCAUMAX 1.0.85 (07/12/2026)

- La tabla de Morfometría coloca los dos tiempos de concentración debajo del área de la cuenca en SNCZI e IC-5.2.
- En IC-5.2, las tres primeras filas permiten trasladar el área o el tiempo de concentración al Método Racional previa confirmación. Las ediciones del cálculo actualizan el caudal con ambas ventanas abiertas.

# HidroCAUMAX 1.0.84 (07/12/2026)

- Los grupos de resultados se cargan plegados. Al generar una divisoria, un relieve, rásteres de Morfometría o recortes agroclimáticos, el nuevo grupo sustituye al anterior en QGIS y se conservan los archivos.
- En ambos análisis, **Flujo D8** prepara la visibilidad del curso principal, la divisoria y el relieve del MDT activo. Al cerrar la animación se recupera la vista anterior.
- El resumen de **Morfometría** presenta cuatro líneas con pendiente y TRI, formas dominantes, dirección D8 y proporción de celdas con TPI negativo.
- La altura del botón azul **SNZI-Análisis Cuenca** aumenta un 20 %. Manual PDF actualizado.

# HidroCAUMAX 1.0.83 (07/12/2026)

- **Morfometría** ofrece siete rásteres. La pendiente se puede calcular en porcentaje o grados. La transparencia afecta a las capas marcadas y el botón **Exportar capas** guarda sus GeoTIFF en una carpeta elegida.
- La interpretación reúne los siete rásteres de la cuenca activa para valorar crecidas, sequía, incendios, erosión y restauración hidrológico-forestal.
- El formulario del Método Racional muestra una barra GEA compacta, con **IC-5.2 Análisis Cuenca** primero. El pie **Informe** permanece visible en las cinco pestañas de ambos análisis, con botones más bajos.
- La cabecera de **Resolución MDT** muestra el MDT activo y el punto de cierre original. Manual actualizado.

# HidroCAUMAX 1.0.82 (07/12/2026)

- En **Morfometría**, los análisis de cuenca de SNCZI e IC-5.2 pueden generar nueve rásteres en la malla del MDT activo. Incluye pendientes según D8, TRI, TPI, curvaturas, Geomorphons, dirección y acumulación D8, y sombreado multidireccional.
- Las casillas muestran u ocultan las capas en QGIS. Las opciones seleccionadas se recalculan cuando cambia la cuenca activa y se guardan como GeoTIFF.

# HidroCAUMAX 1.0.81 (07/12/2026)

- En **Método racional**, al seleccionar un cierre en el mapa se calculan las variables intermedias, se aplica la media regional recomendada del coeficiente corrector de P₀ y se solicita el caudal a CAUMAX. El análisis IC-5.2 se puede abrir con el resultado obtenido.
- En **SNCZI** e **IC-5.2**, las tablas de usos del suelo **CLC2000** e hidrogeología **IGME** están vinculadas en ambos sentidos con los recortes de QGIS. La interpretación hidrogeológica presenta los párrafos seguidos.
- La casilla **Ver Malla** abre la fila de **Resolución MDT** en los dos diálogos de análisis de cuenca.
- Las pestañas comunes pasan a llamarse **Morfometría** y **Agroclimático**. En **Lluvias Máximas (Pd-T)** se compacta la sección CEDEX entre los botones, la explicación y las gráficas.
- En **IC-5.2**, los controles de **Periodo → caudal** comparten una fila.
- QGIS conserva su icono de aplicación cuando CAUMAX asigna su logotipo al iniciarse.
- La ficha de HidroCAUMAX en el gestor de complementos de QGIS muestra la nueva descripción abreviada. El catálogo estable conserva la actualización del complemento.
- Manual de usuario actualizado con índice interactivo.

# HidroCAUMAX 1.0.80 (06/12/2026)

- La edición oficial se activa en el perfil `default` de QGIS y recibe actualizaciones del repositorio estable.
- Mantiene la cabecera fija y las cinco pestañas de análisis en SNCZI e IC-5.2.

# HidroCAUMAX 1.0.79 (06/12/2026)

- Los análisis **SNCZI** e **IC-5.2** tienen cinco pestañas y una cabecera fija con la resolución del MDT y el suavizado de la divisoria.
- **Caudales Máximos** presenta los cuantiles SNCZI y sus perfiles a lo largo del curso principal. En **IC-5.2**, integra la tabla y la gráfica Qp-T vinculadas para el cierre, con una gráfica más baja y la casilla de extrapolación junto al caudal punta.
- **Umbral Escorrentía (Po)** incluye usos del suelo **CLC2000** e hidrogeología **IGME**. **Clima** reúne los 17 parámetros agroclimáticos y sus herramientas de recorte, exportación y edición.
- Los botones de acceso a los dos análisis tienen fondo azul oscuro. En el Método Racional, **Calcular** proporciona los resultados para la pestaña **Caudales Máximos (Qp-T)**.
- El manual PDF recoge el nuevo recorrido y conserva el índice interactivo.

# HidroCAUMAX 1.0.78 (05/12/2026)

- Las acciones de **CAUMAX** e **HidroCAUMAX** configuran **EPSG:25830** en el proyecto y en el lienzo principal. Se conserva la zona visible y se respeta el CRS de cada capa.
- **Abrir proyecto** recupera el encuadre de los paquetes `.hidrocuenca` en EPSG:25830.
- **Recorte capa Po** permite elegir **P0 de CAUMAX_CAPAS (500 m)** o **Po España (CLC2000) de AdrLBallesteros (100 m)**, preseleccionada, en IC-5.2 y SNZI.
- El GeoTIFF P₀ original de MITECO/CEDEX de **500 × 500 m** se incluye en el instalador y en **Capas de referencia** con el nombre **Po España (CLC2000) 500mx500v MITECO**.
- Los nombres de los recortes de P₀, sus copias editadas y sus exportaciones incorporan la resolución de P₀. Por ejemplo, **Exportar capa Po** propone `Umbral Escorrentia Po_100x100.tif` o `Umbral Escorrentia Po_500x500.tif`.

# HidroCAUMAX 1.0.77 (05/12/2026)

- Los botones **Exportar MDT (.tif)**, **Exportar Dirección de Flujo (.tif)** y **Exportar Red de Drenaje (.shp)** proponen nombres que incorporan la resolución de los productos D8.

# HidroCAUMAX 1.0.76 (05/12/2026)

- **Limpiar capas** retira de QGIS los resultados y referencias gestionados y conserva los archivos generados en cualquier carpeta, incluidas las exportaciones, copias de seguridad y cachés.
- **Guardar Cierre** y **Guardar Divisoria** sugieren `IC-5.2 Método Racional Punto de Cierre.shp` e `IC-5.2 Método Racional Divisoria.shp` en todos sus accesos.
- **Exportar capa Po** propone `Umbral Escorrentia Po.tif` en IC-5.2 y SNZI.
- **Exportar capa Pd-T** propone nombres como `Pd-T100.tif` según el período de retorno del recorte, tanto en IC-5.2 como en SNZI. Se mantienen las carpetas de exportación de cada diálogo.
- **Exportar HYSOGs** propone `Grupos Hidrológicos HYSOGs.tif` en IC-5.2 y SNZI.

# HidroCAUMAX 1.0.75 (04/12/2026)

- Repinta el mapa de QGIS al retirar las **Curvas de Nivel** en IC-5.2 y SNZI para evitar que quede visible su dibujo anterior.
- Pliega inicialmente los grupos **Divisoria** en el árbol de capas de QGIS sin cambiar su visibilidad en el mapa.

# HidroCAUMAX 1.0.74 (04/12/2026)

- Redistribuye los controles de suavizado en ventanas estrechas y mantiene arriba a la derecha **Guardar Cierre** y **Guardar Divisoria**.

# HidroCAUMAX 1.0.73 (04/12/2026)

- Vincula la selección de cotas en la curva hipsométrica y el mapa de QGIS. El mapa muestra altitud, área por encima de la cota en km² y su porcentaje de la cuenca.
- Compacta el control **Intervalo**, reduce el ancho del deslizador de transparencia y añade **Etiquetas** para las curvas de nivel principales.
- Muestra el encabezado **Grupos hidrológicos (HYSOGs)** como texto en IC-5.2 y SNZI.
- Coloca **Guardar Cierre** y **Guardar Divisoria** arriba a la derecha para compactar el panel de suavizado.

# HidroCAUMAX 1.0.72 (04/12/2026)

- Muestra Relieve MDT y Altitud MDT de la resolución mejorada activa en IC-5.2 y SNZI. Oculta los demás grupos de relieve y los conserva en el proyecto.
- Agrupa las curvas y el área bajo la cota elegida en **HidroCAUMAX · Hipsometría** al principio del árbol de capas.
- Resalta en amarillo las celdas bajo la cota elegida en la curva hipsométrica.

# HidroCAUMAX 1.0.71 (04/12/2026)

- Muestra las curvas de nivel y el área bajo la cota elegida en IC-5.2 y SNZI aunque esté seleccionado un grupo oculto o haya un orden de dibujo personalizado en QGIS.

# HidroCAUMAX 1.0.70 (04/12/2026)

- Fija en 10 m el intervalo inicial de las curvas de nivel en IC-5.2 y SNZI. El intervalo se puede ajustar desde la curva hipsométrica.
- Carga los recortes de HYSOGs250m con la leyenda plegada y mantiene su visibilidad en el mapa.
- Muestra el curso completo en cian y el tramo 10–85 % en verde oscuro con círculos amarillos en sus extremos, con el mismo grosor en el mapa.

# HidroCAUMAX 1.0.69 (03/12/2026)

- Activa los enlaces de la portada y del índice del manual en el visor de QGIS, con los mismos destinos que en el PDF.

# HidroCAUMAX 1.0.68 (03/12/2026)

- Presenta en tres líneas la descripción de **Acerca de HidroCAUMAX** y añade los logotipos de GEA y de la UVa.
- Actualiza el Manual de Usuario y su visor de Ayuda para documentar las herramientas y opciones de esta revisión.

# HidroCAUMAX 1.0.67 (03/12/2026)

- Centra los valores de superficie y porcentaje en la tabla de grupos hidrológicos HYSOGs de IC-5.2 y SNZI.

# HidroCAUMAX 1.0.66 (03/12/2026)

- Compacta **Acerca de HidroCAUMAX** y muestra el nombre público **HidroCAUMAX v.1.0**, el icono, la descripción, el autor y la categoría.
- Unifica el nombre visible de IC-5.2 y SNZI y simplifica los avisos de actualización. El catálogo y el instalador siguen comprobando la revisión técnica del paquete.

# HidroCAUMAX 1.0.65 (03/12/2026)

- En IC-5.2 y SNZI, compacta la tabla HYSOGs, redondea las cifras visibles a un máximo de dos decimales y alinea los botones de recorte y exportación con el borde superior de la tabla.
- Añade el enlace a la ficha oficial de HYSOGs250m y actualiza los títulos de escorrentía y precipitación CEDEX.
- Vincula la tabla HYSOGs con el mapa dentro de la cuenca activa.
- Simplifica el recuadro de resolución del método racional, que muestra el MDT, el punto de consulta y el cierre.
- Actualiza el manual PDF y el visor de ayuda integrado.

# HidroCAUMAX 1.0.64 (03/12/2026)

- Publica la capa HYSOGs250m de España y el resumen por grupo hidrológico en **Umbral de Escorrentía (P₀)** de IC-5.2 y SNZI. La tabla muestra la superficie y el porcentaje de la cuenca e identifica las zonas sin datos.
- **Recorte capa HYSOGs** añade la capa recortada al mapa y **Exportar HYSOGs** guarda el GeoTIFF con su paleta. La textura LUCAS se puede incorporar a partir del GeoTIFF de ESDAC.
- **Flujo D8** abre en el primer fotograma y espera a que el usuario pulse **Reproducir**.

# HidroCAUMAX Suelos 1.0.63 · Edición de prueba (03/12/2026)

- Integra el resumen HYSOGs y los botones de recorte y exportación en **Umbral de Escorrentía (P₀)**. El GeoTIFF exportado conserva la paleta.
- Retira SoilGrids del catálogo y elimina el recuadro inferior de suelos.
- Abre **Flujo D8** en pausa en el primer fotograma para permitir ajustar el zoom antes de reproducir.

# HidroCAUMAX Suelos 1.0.62 · Edición de prueba (03/12/2026)

- Capas de referencia de grupos hidrológicos HYSOGs250m para España, textura SoilGrids y GeoTIFF LUCAS.
- Recortes de suelo y tabla de superficie y porcentaje por grupo en el apartado **Suelos de la cuenca**.
- ZIP experimental para el perfil **HidroCAUMAX-Suelos**, con carpetas de resultados y cachés separadas.

# HidroCAUMAX 1.0.61 (03/12/2026)

- Repetir el recorte P₀ o Pd-T utiliza el TIFF de origen y vuelve a calcular los estadísticos oficiales. QGIS sustituye la capa cuando el nuevo recorte está listo y retira los archivos temporales que puede eliminar con seguridad.
- Las copias exportadas o vinculadas a una consulta o proyecto guardado se conservan. Si falla el nuevo recorte, sigue disponible el anterior.

# HidroCAUMAX 1.0.60 (03/12/2026)

- Guarda las asignaciones confirmadas de P₀ o Pd-T en una copia, recolorea la capa y actualiza los estadísticos en IC-5.2 y SNZI.
- Establece **arena–olivar** para P₀ e **hielo–añil** para Pd-T como rampas iniciales y conserva las configuraciones guardadas.
- Añade **Curvas de Nivel** e **Intervalo** a la curva hipsométrica de IC-5.2 y SNZI. La equidistancia inicial se propone con el desnivel y la escala.
- Resalta en violeta el tramo del curso principal entre el cierre y el punto elegido en el mapa o en el perfil. El doble clic en cualquiera de las dos gráficas quita el tramo y el sombreado de altitud.
- Los ejes verticales de la curva hipsométrica y el perfil muestran los extremos reales y acercan los títulos al eje. El perfil indica la altitud del cierre en el abscisado 0 km.
- Actualiza el manual PDF y el visor de ayuda con índice, recortes y edición, MDT de 2 m, animación D8 y exportación de vídeo, capas e informes.

# HidroCAUMAX 1.0.59 (03/12/2026)

- Añade **2 × 2 m** en los análisis de cuenca IC-5.2 y SNZI, con MDT02 de ITACyL en Castilla y León y hojas locales GeoTIFF de 2 m.
- Comprueba la cobertura de las elevaciones y muestra un aviso cuando la extensión necesaria queda sin datos suficientes. La cuenca activa se conserva.

# HidroCAUMAX 1.0.58 (03/12/2026)

- Flujo D8 abre con los ajustes desplegados, velocidad de 0,13×, longitud de flecha del 130 % y densidad, grosor y opacidad del 100 % en IC-5.2 y SNZI.
- El botón **Pausar** se muestra en rojo y alineado con los controles de fotograma. **Restablecer**, **Descargar vídeo** y **Cerrar** ocupan menos altura.

# HidroCAUMAX 1.0.57 (02/12/2026)

- Flujo D8 parte en 2D con flechas, densidad del 100 %, longitud del 130 %, contorno de contraste, ralentización inicial de 1,8× y velocidad de 0,023×.
- Una flecha amarilla de tamaño doble recorre la trayectoria D8 más larga hasta el cierre. Se muestra en el mapa, el relieve y los vídeos de IC-5.2 y SNZI.
- Las tres referencias al pie de **Acerca de HidroCAUMAX** se muestran como texto.

# HidroCAUMAX 1.0.56 (02/12/2026)

- El botón **Ayuda** despliega **Manual de Usuario** y **Acerca de HidroCAUMAX**.
- La ficha de **Acerca de** muestra los datos de QGIS Complementos y consulta la versión estable publicada en GitHub.
- El editor compartido de P₀ y Pd-T abre con la selección en el mapa activa, compacta la tabla y permite deshacer todos los cambios de la sesión.
- Simplifica el texto de los botones de rampa y compacta la fila de controles de Pd-T en IC-5.2 y SNZI.

# HidroCAUMAX 1.0.55 (02/12/2026)

- Añade al reproductor de Flujo D8 un deslizador de 0,01× a 4×, pasos de fotograma, salto a los extremos, zoom y encuadre de la cuenca en IC-5.2 y SNZI.
- Colorea las trayectorias según el aporte que ya ha llegado desde aguas arriba. El color tiene en cuenta todas las celdas que aportan y respeta el filtro por cota, con independencia de la densidad visible. El botón Descargar vídeo guarda el AVI con los ajustes elegidos.

# HidroCAUMAX 1.0.54 (02/12/2026)

- Flujo D8 dedica más tiempo a la escorrentía en vertientes y le da un ritmo visual más rápido en el cauce. El mapa 2D usa rastros de partida y mantiene la selección por cota hipsométrica.
- Añade velocidad de 0,05× a 4× y ajustes automáticos y manuales de densidad, tamaño, grosor, opacidad, contorno, formato y ralentización inicial en IC-5.2 y SNZI. La exportación AVI conserva el ritmo y el estilo elegidos.

# HidroCAUMAX 1.0.53 (02/12/2026)

- Los cuatro formularios de CAUMAX original admiten redimensionamiento desde todos los lados y esquinas. HidroCAUMAX ajusta la altura de los botones al contenido y mantiene sus acciones y valores.

# HidroCAUMAX 1.0.52 (02/12/2026)

- «Flujo D8» anima en IC-5.2 y SNZI los aportes simultáneos de las celdas hacia el cierre, con filtro por cota hipsométrica, relieve 3D, flechas, rampas, velocidad y exportación de vídeo AVI.
- El curso principal total cian se dibuja en QGIS con el 10 % del grosor anterior.

# HidroCAUMAX 1.0.51 (02/12/2026)

- En IC-5.2 y SNZI, los recortes de P₀ y Pd-T del MDT de 500 × 500 m tienen un buffer de 1.000 m oculto por defecto. Con los MDT de 25 × 25 m y 5 × 5 m, el buffer es de 500 m y se muestra por defecto. La casilla solo controla la visibilidad en QGIS y el GeoTIFF exportado conserva la franja completa.
- Las series L y L10-85 del perfil longitudinal tienen el mismo grosor en el gráfico y en el libro de Excel exportado. Los extremos del tramo central se señalan en amarillo.

# HidroCAUMAX 1.0.50 (02/12/2026)

- Ajusta la fila de controles del perfil en ventanas estrechas de Linux y unifica las referencias de versión del complemento.
- Incluye la edición de rásteres por operaciones, el icono de celda y lápiz y la fila compacta de exportación XLS en IC-5.2 y SNZI.
- Amplía a 1.000 m la franja de los nuevos recortes de P₀ y Pd-T sobre la cuenca de 500 × 500 m. Los recortes de 500 m ya guardados siguen siendo compatibles.

# HidroCAUMAX 1.0.49 (02/12/2026)

- Exportar XLS comparte fila con las casillas de la curva hipsométrica y del perfil longitudinal en IC-5.2 y SNZI.
- Los botones «Editar ráster» de P₀ y Pd-T llevan un icono de celda resaltada y lápiz. El editor incorpora botones compactos y permite asignar un valor, sumar o restar, multiplicar y aplicar porcentajes a las celdas seleccionadas.
- La media y los percentiles 10, 50 y 90 se calculan sobre las celdas válidas dentro de la divisoria que quedan fuera de la selección.

# HidroCAUMAX 1.0.48 (02/12/2026)

- Los recortes de P₀ y Pd-T del MDT de 500 m incorporan una franja de 500 m tanto en IC-5.2 como en SNZI. La casilla Buffer actúa sobre la vista de QGIS. Las exportaciones conservan la franja y las medias se calculan dentro de la divisoria.

# HidroCAUMAX 1.0.47 (02/12/2026)

- El perfil longitudinal fija el abscisado en L, muestra L10-85 como un tramo superpuesto y presenta las longitudes o pendientes medias del modo activo.
- La curva hipsométrica, el perfil y el par de gráficas Pd–T se exportan como tablas con gráficos vinculados en Excel. El formato predeterminado es XLSX y se ofrece XLS 97-2003 con un conversor compatible.

# HidroCAUMAX 1.0.46 (02/12/2026)

- El editor de recortes de P₀ y Pd-T enlaza mapa y tabla en IC-5.2 y SNCZI. La selección admite clic, Ctrl+clic para añadir o quitar y arrastre rectangular.
- Un clic derecho sobre una celda válida seleccionada edita la selección. El doble clic edita una sola celda. Se excluyen las celdas NoData.
- «Guardar copia y recalcular» guarda un GeoTIFF independiente y actualiza las estadísticas de la cuenca. «Cancelar» conserva el último estado guardado.

# HidroCAUMAX 1.0.45 (02/12/2026)

- SNCZI incorpora la misma tabla de morfología con J y J10-85 y el perfil longitudinal interactivo de altitud y pendiente.
- Los recortes de P₀ y Pd-T en SNCZI permiten cambiar la rampa de color, exportar y editar en copia. Las copias editadas guardadas se restauran al reabrir la consulta.
- Los resultados Qci conservan sus fuentes y los rásteres oficiales quedan protegidos.

# HidroCAUMAX 1.0.44 (02/12/2026)

- Al estrechar el diálogo IC-5.2, los controles se redistribuyen, se reducen los espacios y la tabla y las gráficas se ajustan al ancho.
- El perfil longitudinal integra las casillas en el área blanca, añade marcas enteras en el abscisado y muestra cotas enteras. Los títulos quedan más cerca de los ejes.
- L10-85 conserva la escala vertical de L. Al activar «Pendiente» se selecciona L.
- Las dos gráficas de precipitación se mantienen una al lado de la otra y adaptan sus dimensiones y texto al ancho del diálogo.

# HidroCAUMAX 1.0.43 (01/12/2026)

- El Método Racional utiliza «Generar capas D8» y la configuración manual de los TIFF antes del cálculo en CAUMAX. Se retira el botón de aplicación directa.
- «Ver malla», «Nueva selección», «Ajuste Punto de Cierre» y «Borrar Delineado» comparten una fila. El recuadro conserva las coordenadas del cierre y los datos de la consulta.
- El perfil longitudinal permite consultar altitud y pendiente por celda, con selección desde el gráfico o el mapa. La tabla incluye las pendientes medias J y J10–85.
- En QGIS se conserva el último recorte P₀ y el último Pd-T. Los dos se incorporan a la raíz del árbol de capas.
- «Calcular Q vs. T» tiene fondo azul oscuro y mantiene la cuenca visible al recalcular el caudal para el mismo punto.

# HidroCAUMAX 1.0.42 (01/12/2026)

- Método Racional, 25 m: ajuste al cauce D8 y arrastre de la cruz azul. La propuesta se confirma con «Aplicar cierre». Si la divisoria toca el límite del MDT, se verifica una extensión mayor antes de aceptar el resultado.
- GEA: acciones de guardado y limpieza arriba, acciones de cálculo y análisis abajo. Ventana de cuenca redimensionable y control «Ver malla».
- «Aplicar MDT y D8 a CAUMAX» selecciona una pareja verificada de 25 o 5 m y mantiene el cálculo bajo control del usuario en el diálogo nativo.
- Edición de valores de P₀ y Pd-T en copias fuera de CAUMAX_CAPAS. Escala común QGIS/PDF, intervalo fijo opcional conservado con la consulta y NoData tramado en el informe.
- Se conservan los rásteres oficiales, los algoritmos existentes y el calculador nativo del Método Racional.

# HidroCAUMAX 1.0.38 — Aplicaciones IC-5.2 (29/11/2026)

- Carpeta única `C:\HidroCAUMAX\IC-5.2 Aplicaciones` para JSON del Método Racional; renombrado/verificación segura de `Proyectos`.
- Botón «Guardar Aplicación» y nombre sugerido según coordenadas `IC-5.2 Método Racional_X…_Y….json`.
- Apertura racional en la carpeta nueva; las consultas SNZI conservan `ConsultaMapasMaximos`.
- Pruebas de migración sin sobrescritura, QGIS y Windows.

# HidroCAUMAX 1.0.37 (29/11/2026)

- Se compactan verticalmente los botones GEA del Método Racional: iconos de 18 px, relleno 2 × 6 px, separación de 3 px entre filas y márgenes reducidos, sin truncar textos.
- Se conserva la distribución en dos filas, los iconos elegidos y los manejadores originales.
- «Guardar Cierre» propone la estructura `IC-5.2 Método Racional_Cierre_CursoPrincipal_X…_Y….shp`, usando las coordenadas del cierre seleccionado.
- «Exportar capa P₀» en Método Racional sugiere `C:\\HidroCAUMAX\\PoRecortes\\IC-5.2 Método Racional_Umbral Po_X…_Y….tif`, con coordenadas del cierre calculado. Los nombres SNZI no se modifican. El destino sigue siendo editable y nunca se sobrescribe automáticamente.
- «Exportar capa Pd-T CEDEX» en Método Racional sugiere `C:\\HidroCAUMAX\\PdRecortes\\IC-5.2 Método Racional_Pd-T_X…_Y…IC.tif` (sufijo literal `IC` inmediatamente antes de `.tif`), con X/Y del cierre. Se conserva el período CEDEX seleccionado y los nombres predeterminados SNZI.
- Añadidas regresiones PyQGIS para verificar alturas, etiquetas, iconos y nombre predeterminado del SHP.

# HidroCAUMAX 1.0.36 — Instalación P₀ y rampa gradual (29/11/2026)

- El instalador Windows crea las cinco carpetas externas de C:\\HidroCAUMAX y copia antes de ejecutar QGIS el P₀ oficial y su .tif.aux.xml; nunca sobrescribe archivos ya existentes.
- Perfil de instalación QGIS default seleccionado automáticamente y diálogo de destino simplificado.
- P₀: rampa interpolada de 129 colores, leyenda continua y autoajuste P₂–P₉₈ de celdas válidas, sin cambio alguno en el ráster ni en los cálculos.
- Botones SNZI algo más estrechos, manteniendo iconos y etiquetas completas.
- Los datos antiguos permanecen protegidos; ejecutar migración verificada antes de sustituir instalaciones antiguas.

## 1.0.35 — Consolidación SNZI, perfiles oficiales y PDF completo (2026-11-29)

- Diálogo de cuenca renombrado «SNZI-Análisis Cuenca» en consultas de caudales máximos. Acciones Nueva selección, Ajuste Punto de Cierre, Borrar Delineado y Generar capas D8 compactadas en una fila. La ventana D8 contiene únicamente el recuadro de generación y usa la resolución MDT elegida en la consulta.
- P₀/Pd: botones de recorte y exportación compactados, rampas de alto contraste/colores naturales aplicadas solo a la simbología. Iconos seleccionados: rampa P₀ modelo 2; recorte Pd modelo 2; exportar Pd modelo 3; rampa Pd modelo 2.
- Los perfiles Qci y aportación específica usan exclusivamente valores oficiales SNCZI de la red >50 km², con abscisado limitado al último dato válido y nota metodológica. Se descarta la extrapolación espacial hasta cabeceras sin datos.
- Gráficos Pd–T/T–Pd y Qci longitudinales con altura compacta. El guardado de consultas se denomina «Guardar consulta Caudales SNZI».
- Informe PDF de consulta ampliado con tablas, cartas, gráficos, resultados D8, recortes P₀/Pd-T y vistas cartográficas verificadas; las imágenes PNG se registran como recursos de Qt para garantizar su inclusión real en el PDF.
- Manual de Ayuda completamente revisado: 17 páginas, índice y miniaturas sincronizadas con el PDF incluido en el plugin.
- Se conserva la estructura de almacenamiento C:\HidroCAUMAX de 1.0.34 y la migración previa no destructiva, sin alterar la instalación del complemento ni las capas originales de CAUMAX.
- Las pruebas sintácticas y de contrato automatizadas no sustituyen la comprobación hidrológica en QGIS/Windows con proyectos reales.

## 1.0.34 — Ruta persistente de resultados C:\HidroCAUMAX (Windows)

- Centraliza nuevas exportaciones D8/MDT, capas, divisorias, recortes
  P₀/Pd, consultas, informes y proyectos en `C:\HidroCAUMAX`.
- Conserva sin cambios la instalación en `python/plugins/caumax_consulta`,
  el P₀ incluido y los nombres de las carpetas de resultados.
- Añade migración opcional, cancelable e idempotente desde los datos antiguos
  del perfil QGIS y los resultados previamente guardados dentro del plugin.
  Copia verificada SHA-256, sin sobreescritura ni borrado de originales,
  con informe JSON de conflictos.
- Restringe «Limpiar capas» a los nuevos directorios gestionados y protege
  archivos antiguos que aún estén referenciados por proyectos de QGIS.
- Sin cambios en los algoritmos hidrológicos del Método Racional y mapas
  de caudales máximos. La ejecución real en QGIS/Windows requiere validación.

# HidroCAUMAX v.1.0 — vista previa 1.0.33 (2026-11-28)

- Se incorpora **Mejorar resolución MDT** debajo de **Resolución MDT** y antes de **Suavizado divisoria** en el diálogo de cuenca generado por **Mapa de caudales máximos**. Usa el icono aprobado (modelo 1).
- El botón abre una ventana independiente **Generación de capas D8 · Caudales máximos**, con selector de resolución sincronizado con la cuenca de CAUMAX, ajuste de cierre, umbral automático/manual, visibilidad de red, generación/cancelación y exportación de MDT, direcciones D8 y red SHP.
- La referencia de delineación es **exclusivamente la cuenca de la consulta nativa**, obtenida del punto validado sobre la red violeta (>50 km²): el controlador reutiliza su MDT/D8 originales de 500 m y sus variantes 25/5 m. No reutiliza el contexto ni cambia los archivos de configuración del **Método Racional** (red negra, <50 km²).
- La red D8 solo se genera cuando una resolución mejorada está calculada y disponible. Durante el recálculo de la cuenca, los controles se deshabilitan; se evita aprovechar capas de la consulta anterior.
- La barra de QGIS muestra ahora **Abrir proyecto** en lugar de **Abrir cuenca**, sin cambiar el comando de apertura ni sus formatos compatibles.
- Verificación de sintaxis, rutas y estructura de ZIP. Es necesaria una validación de interfaz y generación D8 en QGIS/Windows; no se ha modificado la nomenclatura de `ResolucionMejorada` ni de `Capas_Generadas`.

# HidroCAUMAX v.1.0 — vista previa 1.0.32 (2026-11-28)

- Se incorporan los seis iconos aprobados a las acciones de Método Racional, en dos filas de tres y con «Limpiar capas» separado a la derecha.
- Modelos: Calcular Q vs. T (2), IC-5.2 Análisis Cuenca (3), Mejorar resolución MDT (1), Guardar Cierre (3), Guardar Divisoria (2) y Guardar IC-5.2 (2).
- Se conserva el icono de Guardar Divisoria al reordenar dinámicamente los botones de los dos controladores, y se unifican los iconos en las ventanas secundarias de divisoria/cierre.
- El TIFF P₀ facilitado es idéntico al ya incluido (SHA-256 verificado); se copia al perfil QGIS también con el nombre solicitado terminado en `(1).tif`, sin duplicarlo en el ZIP y sin sobrescribir los datos existentes.
- Cambios visuales y de instalación, pendientes de validación interactiva en QGIS/Windows; se conservan las señales conectadas y la lógica hidrológica existente.

# HidroCAUMAX v.1.0 — vista previa 1.0.31 (2026-11-28)

- Controles de recorte de P₀ junto a la media del umbral de escorrentía y de Pd-T CEDEX bajo las consultas Pd(T) / T(Pd), con selector para los seis períodos oficiales.
- Recorte GeoTIFF sobre la divisoria activa, conservando el tamaño de celda y los valores nativos del ráster de origen y NoData fuera de la cuenca.
- Los recortes se añaden inmediatamente como capas visibles en QGIS; exportación a Capas_Generadas mediante los nombres CONSULTA_Umbral Po Cuenca.tif y CONSULTA_Pd-T CEDEX.tif.
- Ajustes y ampliaciones de curvas hipsométricas, perfiles de caudales y aportación específica, guardar consulta e informes PDF.
- Recuperación D8 de consultas antiguas después de restaurar la resolución activa, comprobando la geometría completa de la divisoria y conservando las muestras Qci. Los resultados incompletos desbloquean Guardar/Informe.
- Reapertura verificada de los recortes P₀/Pd-T; los P₀ homogéneos se representan sin errores de clasificación por cuantiles.
- Copia automática del P₀ incluido y su auxiliar a HidroCAUMAX/ResolucionMejorada del perfil activo en la primera activación, independiente del original, sin sobrescribir y protegida frente a la limpieza.
- Conservados los dos iconos aprobados y el orden de seis botones en dos filas. Corregida la hoja de estilo del marco de Método Racional.
- Guardado de cierres manuales con validación de correspondencia/excepción y de sus superficies. Capturas y perfil Qci coherentes con la variante activa al guardar varias resoluciones.
- Reparada la comprobación de la firma PNG para incorporar al PDF las gráficas guardadas.
- Verificación de esta tanda: 308 pruebas distintas, 306 correctas y 2 omitidas por depender de CAUMAX original; PyQGIS 3.40.6 y GDAL 3.10.3 en Linux. Pendiente validación en QGIS/Windows.
- Paquete de prueba de desarrollo: las funciones necesitan revisión funcional en QGIS antes de publicar la versión estable.

# HidroCAUMAX v.1.0 — reparar método racional con capas configuradas (revisión 1.0.22, 2026-11-27)

- Validación previa GDAL del MDT y D8 ESRI de 25 m o 5 m seleccionados en «Configurar capas de cálculo»: mismo origen, tamaño y CRS EPSG:25830, cobertura real del punto de cierre, máscara NoData coherente y ocho códigos ESRI-D8. No se combinan rásteres de zonas diferentes.
- Cota del MDT leída de un archivo validado en un contexto privado y reversible cuando el proveedor ráster QGIS conserva una versión anterior y devuelve nulo. Se aplica tanto a «Calcular variables intermedias» como al cálculo posterior del caudal, solo para el punto comprobado.
- Recarga obligatoria de BasinCalculator al cambiar MDT, FLOWDIRS, I1ID, P0 o precipitaciones configuradas para Método racional. Los accesos a rásteres climáticos finos no utilizan índices negativos fuera de sus coberturas.
- Mensaje accionable en el propio diálogo racional: coordenadas del punto y extensión del MDT, o motivo de incompatibilidad D8, sin desplazamientos de cierre ni valores de Tc/Q inventados. Un error no permite reutilizar informes antiguos.
- Se preserva el aislamiento total de Mapa de caudales máximos, el rosa de 1,30 mm para Red > 50 km² y la política de divisoria única por resolución. No se introduce la resolución 2 m.

---

# HidroCAUMAX v.1.0 — estilo rosa/violeta y divisoria única 500 m (revisión 1.0.21, 2026-11-27)

- «Red > 50 km²» mantiene el color rosa-violeta `#FF1493` y el grosor **1,30 mm** al cargar o reabrir el proyecto, incluso si CAUMAX/QGIS recrean su renderizador sin borrar la propiedad de estilo anterior.
- Se elimina la duplicidad de «HidroCAUMAX · Divisoria 500x500 m»: conservar únicamente el resultado gestionado más reciente de 500 m, como ya se hace para las divisorias de 25 m y 5 m. Se retiran capas y grupos obsoletos del árbol QGIS y se eliminan sus GeoPackages privados no referenciados cuando el sistema libera el archivo.
- La eliminación verifica ubicación privada, nombre generado, que no sea enlace simbólico y ausencia de referencias desde otras capas; no se afectan datos originales de CAUMAX ni archivos de usuario.
- Pruebas de la nueva simbología tras carga y restauración, y limpieza de resultados 500 m con preservación de capas ajenas.

---

# HidroCAUMAX v.1.0 — independencia de consulta máxima y Método racional (revisión 1.0.20, 2026-11-27)

- El botón «Cuenca hidrográfica» de **Consulta de capas de caudales máximos** toma siempre MDT y D8 de la configuración original que proporciona CAUMAX (`_defaultLayerPaths`). Se elimina la lógica de 1.0.19 que recurría a capas racionales personalizadas si cubrían el punto.
- Las fuentes de P₀ y precipitaciones empleadas por ese análisis se resuelven también de los valores originales. La configuración personal del **Método racional**, incluidos MDT/D8 de 25 y 5 m, permanece independiente e intacta.
- Se prueba la separación con cambios repetidos de resolución racional, incluso cuando las capas personalizadas cubren el punto, y el fallo seguro si no existe la referencia original.
- Se mantienen las correcciones previas de exportación D8 CAUMAX/ESRI y el estilo rosa de 1,30 mm para Red > 50 km².

---

# HidroCAUMAX v.1.0 — recuperación de Cuenca hidrográfica (revisión 1.0.19, 2026-11-27)

- Se recupera el cálculo de la cuenca desde **Mapa de caudales máximos** cuando el punto consultado no está cubierto por las capas personalizadas de 25/5 m configuradas en CAUMAX. Se verifican las rutas oficiales nativas de 500 m antes de utilizarlas exclusivamente para la cuenca de esa consulta, sin tocar la configuración del método racional ni el caudal original.
- Se muestran las opciones 500/25/5 m de «Resolución MDT» desde la apertura. Una excepción al cargar datos ya no deja el selector vacío ni el indicador en «calculando» de forma indefinida.
- Se incorporan pruebas reales PyQGIS de consulta, recuperación de malla, caso fuera de cobertura, conservación del punto y de la configuración personalizada, y compatibilidad con proyectos guardados.
- Se conservan los estilos de «Red > 50 km²» y los productos finales Esri-D8 de 1.0.18.

---

# HidroCAUMAX v.1.0 — denominación visible Esri-D8 (revisión 1.0.18, 2026-11-27)

- Los grupos y las capas de red calculadas se muestran como **HidroCAUMAX · Drenaje Esri-D8** y **Red de drenaje Esri-D8**. Las etiquetas de diálogos, estados, mensajes y manual adoptan la misma denominación.
- Los proyectos antiguos migran los nombres gestionados sin tocar las capas ajenas ni los datos o los identificadores de QGIS.
- Esta actualización es de presentación. El motor real sigue siendo TauDEM, la procedencia sigue registrada como `HIDROCAUMAX_ENGINE=TauDEM` y la codificación final permanece `FLOW_DIRECTION_ENCODING=ESRI_D8`.

---

# HidroCAUMAX v.1.0 — corrección exportación D8, divisorias y TauDEM (revisión 1.0.17, 2026-11-27)

- Se corrige la comprobación de máscara al exportar direcciones D8 CAUMAX/ESRI cuando TauDEM asigna direcciones fuera del MDT válido. Se verifica el GeoTIFF completo en el destino elegido, incluida la carpeta predeterminada ResolucionMejorada.
- Se conservan la última divisoria de 25 m y la última de 5 m; las anteriores gestionadas de cada resolución se retiran del proyecto y sus GeoPackages se eliminan sólo cuando se identifican como propios, están sin uso y no están protegidos. Cerrar el diálogo no borra ninguna divisoria vigente.
- El panel mantiene un solo grupo TauDEM, el correspondiente a Resolución MDT. Al cambiar de resolución, se retiran los grupos antiguos y sus cachés temporales si están libres. Las exportaciones manuales, P0, CAUMAX original y capas ajenas permanecen intactos.
- Tras Limpiar capas ya no aparece el diálogo modal Archivos conservados. Las incidencias por bloqueo Windows se anotan en el registro de QGIS.
- Pruebas de regresión y flujo de validación PyQGIS incluidos; la aceptación final para Windows queda condicionada a las pruebas y al despliegue.

---

# HidroCAUMAX v.1.0 - cuencas con capas propias y divisoria única (revisión 1.0.16, 2026-11-27)

- Cuenca hidrográfica abre la cuenca del método racional con MDT y direcciones configurados por el usuario, incluidos archivos de distinta extensión con idénticos origen, resolución y CRS. Se exige cobertura de toda la cuenca, sin remuestreo ni recorte del resultado nativo.
- Se conservan exactamente la máscara, geometría, área, punto y caudal aceptados por CAUMAX. Se verifican completos los dos archivos, cada uno con sus dimensiones; también se admite el suavizado y el retorno al contorno original.
- Regresión reproducible a 5, 25, 100 y 500 m, con distinta extensión en ambos sentidos, y rechazo de mallas desplazadas, CRS incompatibles, cobertura insuficiente y fuentes modificadas. La configuración de capas sigue siendo manual.

- La divisoria original de 25 × 25 m de la última consulta sustituye a la anterior en QGIS, incluso al cambiar el punto, el cierre o el polígono. Repetir la misma consulta reutiliza su capa.
- Se retiran las copias gestionadas antiguas al activar el plugin y abrir proyectos. También se corrigen entradas duplicadas del mismo identificador en la lista de capas.
- La divisoria suavizada opcional corresponde a la misma consulta actual. Se conservan los GeoPackages anteriores, las capas ajenas y las otras resoluciones.
- Una sustitución fallida conserva las capas anteriores. Una divisoria en edición impide sustituirla hasta terminar la edición.
- Pruebas reproducibles con cambios de cierre, proyectos antiguos, nuevas instancias, visibilidad, errores de escritura y conservación de archivos. Manual actualizado.

---

# HidroCAUMAX v.1.0 - carpeta inicial sin recuperación automática (revisión 1.0.15, 2026-11-26)

- Se elimina la recuperación automática de exportaciones al iniciar QGIS. Un MDT y su registro de una copia anterior ya no reaparecen en ResolucionMejorada al activar el plugin.
- La instalación incluye exclusivamente el TIFF de P0 y su archivo .tif.aux.xml en esa carpeta. El empaquetado rechaza cualquier archivo adicional y exige ambos archivos.
- Las nuevas exportaciones del método racional siguen usando esa carpeta. Se mantienen los resultados que ya existen; el arranque no borra archivos del usuario.
- Se deja de crear y cargar el grupo HidroCAUMAX · MDT 500 × 500 m · Relieve. Se retiran sus capas gestionadas antiguas, conservando el MDT original de CAUMAX y las capas ajenas.
- Pruebas con una copia antigua, activación repetida y exportación posterior; comprobación exacta de los dos archivos en la instalación Windows.

---

# HidroCAUMAX v.1.0 - presentación D8 y capas sin duplicados (revisión 1.0.14, 2026-11-26)

- Generar capas D8 termina con el grupo abierto y las cuatro leyendas plegadas: red y relieve visibles, MDT y direcciones apagados. La vista previa deja de activar el MDT del resultado final.
- Se elimina la carga automática del grupo HidroCAUMAX mejoradas. Se retira el grupo antiguo gestionado al activar el plugin, abrir un proyecto o abrir el diálogo D8, conservando los archivos y las capas ajenas.
- La identidad de una divisoria ya no depende de la ruta temporal del MDT. Repetir el cálculo para el mismo punto y resolución reutiliza sus capas; las copias idénticas de versiones anteriores se retiran sin borrar los GeoPackages ni capas ajenas o en edición.
- Se mantiene la configuración manual y Valores por defecto de CAUMAX original, con p0.tif. Comprobado en el perfil instalado tras actualizar de 1.0.12 a 1.0.13.
- Manual actualizado y pruebas de presentación, reapertura, copias antiguas y conservación de archivos.

---

# HidroCAUMAX v.1.0 - limpieza de referencias y configuración nativa (revisión 1.0.13, 2026-11-26)

- Corregido Limpiar capas: el botón rojo GEA/D8 y la barra retiran también el grupo de referencias, sus capas y Google Satellite. Se cancelan las cargas pendientes para impedir reapariciones tardías.
- La confirmación del botón rojo incluye las referencias aunque no existan resultados generados. Cancelar conserva capas y solicitudes. Se retiran también los grupos propios vacíos; se preserva cualquier contenido ajeno.
- Los archivos de referencia, incluido P0, se excluyen del borrado incluso ante un registro antiguo erróneo o una referencia incorporada mientras estaba abierta la confirmación. La barra sigue conservando todos los archivos; el botón rojo mantiene la revisión del borrado de productos generados.
- La limpieza automática al iniciar otra consulta mantiene las referencias. Capas conserva su alternancia y actualiza su estado después de limpiar.
- Retirada la autoconfiguración de Configurar capas de cálculo. El diálogo y Valores por defecto funcionan como en CAUMAX original: rutas nativas y cuenca mínima original de 10 km². Se conservan la selección guardada y la edición manual; no se vuelven a imponer MDT/D8 mejorados ni P0 al restaurar valores.
- Pruebas reproducibles de confirmación, cancelación, datos protegidos, grupos, solicitudes pendientes y estado de la barra. Manual actualizado; nombre visible HidroCAUMAX v.1.0.

---

# HidroCAUMAX v.1.0 - alternancia de referencias (revisión 1.0.12, 2026-11-26)

- El botón Capas alterna cargar y retirar de QGIS las referencias gestionadas por HidroCAUMAX, incluida Google Satellite fuera del grupo general.
- Pulsarlo durante la preparación cancela las tareas y retira las referencias parciales; la siguiente pulsación permite cargarlas de nuevo. El estado marcado refleja la presencia de referencias o una carga en curso, y la ayuda del botón describe la acción.
- La retirada conserva los archivos del disco, las capas ajenas y los resultados D8, de resolución mejorada y de CAUMAX. Limpiar capas mantiene su alcance propio sobre los resultados.
- Documentación y manual de diez páginas actualizados. Pruebas de actualización preparadas para la revisión técnica 1.0.12 y la siguiente 1.0.13.
- La identificación visible continúa siendo HidroCAUMAX v.1.0.

---

# HidroCAUMAX v.1.0 - interpretación automática (revisión 1.0.11, 2026-11-26)

- Retirados los dos botones Análisis IA y la consulta externa desde la ventana de cuenca. Las 19 interpretaciones se generan localmente al finalizar el cálculo, también al recuperar proyectos.
- Tabla y PDF comparten lecturas cuantitativas, clases y referencias del tema docente Cuenca Hidrográfica, revisión 21SEP. El material original no se redistribuye.
- Compacidad y elongación de cauce con intervalos documentados; distinción explícita entre Re(Lb) de la fila y Re(L) del tema. Índice hipsométrico con media de cotas y extremos 0,35/0,60 tratados como límites.
- Se conservan los huecos de la clasificación de Melton. TRI informa contraste y escala de la ventana sin universalizar la clasificación del ejemplo docente. No se cambian las fórmulas CAUMAX, los caudales ni las direcciones ESRI D8.
- Comentarios actualizados cuando cambia cuenca, cierre, resolución o superficie suavizada; las incidencias y valores ausentes no reutilizan resultados anteriores como nuevos.
- Pruebas de clases, extremos, datos inválidos y ausentes, actualización de la tabla, ausencia de peticiones IA y concordancia de informe e interfaz. Manual de diez páginas actualizado a esta revisión.
- Nombre visible conservado: HidroCAUMAX v.1.0; versión interna para las actualizaciones: 1.0.11. Véase docs/interpretation-criteria.md.

---

# HidroCAUMAX v1.0.10 — carpeta de exportaciones, capas mejoradas y P0 (2026-11-26)

- Nombre visible HidroCAUMAX v.1.0; paquete y actualizaciones 1.0.10.
- Actualización directa desde la barra: descarga verificada, protección de trabajo pendiente, copia de recuperación y recarga con comprobación de versión.
- Ayuda al extremo derecho, con manual PDF de diez páginas, visor sin conexión y apertura en el lector del equipo.
- Fondo inicial Google Terrain, IGN apagado y encuadre conservado; Red > 50 km² en rosa intenso.

- P0 incluido en ResolucionMejorada; carpeta inicial para exportar MDT, direcciones D8 y red. Conservación fuera del directorio del plugin para futuras actualizaciones, restauración sin sobrescritura y limpieza sin resurrección de archivos.
- Configurar capas de cálculo propone la última pareja compatible registrada, P0 incluido, torrencialidad original y cuenca mínima 2 km². Respeta precipitaciones y la aceptación/cancelación del diálogo nativo.
- Generar capas resolución mejorada carga el grupo HidroCAUMAX mejoradas encima de CAUMAX_CAPAS. Solo Red_drenaje_25m.shp activada, leyendas plegadas y sin duplicados al repetir.
- Limpiar capas rojo claro con icono E3 al extremo derecho del recuadro GEA y en la fila de Ajustar punto de cierre; limpieza compartida con revisión previa.
- Barra con textos breves y Capas inmediatamente después del logo HidroCAUMAX.
- Calcular de HidroCAUMAX aplica el valor medio regional recomendado de P0 antes de obtener los cuantiles. La ventana de recomendaciones utiliza comas. Calcular original sigue independiente.
- Referencias fuera de CAUMAX_CAPAS e inmediatamente encima; grupo abierto, entradas nuevas apagadas y plegadas. AEMET, Pfafstetter y Corine directamente en el grupo general; Google Satellite fuera, bajo Google Terrain, con migración de contenedores anteriores sin duplicar capas.
- Mantiene fórmulas CAUMAX, malla y codificación ESRI D8. Pruebas de almacenamiento, actualización, capas, Qt, cuantiles y paquete; ver docs/verification-1.0.10.md del repositorio.

- Rampa P0 RdYlGn: 16 cuantiles, interpolación lineal, 0–152 y etiquetas enteras. Agroclima y peligrosidad SNCZI abren con las leyendas plegadas.

---

# HidroCAUMAX v1.0.9 — activación automática, barra y recuadro GEA (2026-11-26)

- Las herramientas se activan al cargar el complemento y al terminar el arranque de QGIS. El logo restaura los botones y ya no permite desactivarlos accidentalmente.
- Barra ordenada: Cargar capas (C1, capas GIS), herramientas HidroCAUMAX, Abrir cuenca, Eliminar capas (E3, capas y escoba) y Actualizar.
- Eliminar capas cancela el trabajo pendiente y retira del proyecto todos los resultados con identificación de HidroCAUMAX, de cualquier consulta o resolución. Incluye las exportaciones identificadas desde esta versión; conserva los archivos, las fuentes originales y las referencias. Las exportaciones siguen conservándose al iniciar otra consulta.
- Cargar capas CAUMAX encuadra inicialmente la península ibérica y Baleares en el sistema de referencia del mapa. Respeta proyectos existentes y la navegación posterior.
- Recuadro inferior del Método racional con un único logo GEA visible a la izquierda y cuatro botones azules: Calcular, Guardar cuenca…, Cuenca hidrográfica y Generar capas resolución mejorada. Mantiene el Calcular original en la fila superior, sin abrir el gráfico.
- Pruebas de activación, recarga, orden, limpieza selectiva, preservación de archivos, carga tardía de CAUMAX, encuadre, exportación y cálculo. Ver `docs/verification-1.0.9.md` del repositorio.

---

# HidroCAUMAX v1.0.8 — cálculo GEA, tabla alineada y diálogo compacto (2026-11-26)

- Calcular original conserva su formato y calcula solo el caudal individual. El nuevo Calcular con GEA, abajo a la izquierda, abre la tabla y el gráfico de varios periodos de retorno tras aceptar el cálculo nativo.
- Guardar cuenca… vuelve a la fila principal y añade el logotipo GEA. Los botones añadidos se retiran al desactivar las herramientas.
- Altura de Método racional ajustada al contenido, eliminando el espacio vertical vacío y conservando la anchura. Restauración de la altura previa si no se ha redimensionado manualmente.
- Tabla con valores centrados y caudales con dos decimales fijos y coma. Su borde superior e inferior coincide con el área del gráfico; título horizontal más próximo al eje.
- Casillas Etiqueta, Cuadrícula y Escala logarítmica T compactas a la izquierda. Retira controles de color, estilo, grosor, botón de restablecimiento y textos inferiores solicitados; conserva zoom, arrastre y doble clic para restablecer.
- Permitir extrapolación en Periodo → caudal, desmarcado por defecto. Prolonga la tendencia de los dos valores extremos en log(T), identifica las estimaciones y usa línea discontinua. Al desmarcar se eliminan las consultas extrapoladas; los cuantiles originales y la inversa permanecen intactos.
- Nuevas leyendas de capas de resolución mejorada plegadas, manteniendo el grupo TauDEM abierto y sus estados de visibilidad.
- Pruebas de regresión con Qt/QGIS y comprobación de escritorio de ambos botones, extrapolación, altura y leyendas. Detalles en `docs/verification-1.0.8.md` del repositorio.

---

# HidroCAUMAX v1.0.7 — barra de herramientas visible al cargar (2026-11-26)

- Barra HidroCAUMAX con el logo elegido por el usuario (gota, hidrograma, río y emblema Q Max), conservado sin modificar la imagen.
- Accesos a Activar herramientas, Abrir cuenca, Cargar capas y Buscar actualizaciones. Los botones comparten las acciones del menú Complementos, incluido el estado activado y la desactivación temporal durante la carga de referencias.
- La barra aparece al cargar el complemento y al terminar el arranque de QGIS, incluso si había quedado oculta en la sesión anterior. Puede ocultarse o moverse durante la sesión desde los controles habituales de QGIS.
- Al descargar el complemento se retiran la barra y su conexión al arranque; una nueva carga crea una única barra.
- Pruebas con Qt real de botones, estado, visibilidad restaurada y descarga/recarga.

---

# HidroCAUMAX v1.0.6 — curva racional, D8 de 5 m y referencias (2026-11-26)

- Al aceptar Calcular en el Método racional, abre una tabla de dos columnas alineada con un gráfico interactivo: T=2, 5, 10, 25, 100 y 500 años, más el periodo elegido. Cuantiles con un máximo de dos decimales y coma; precisión interna conservada.
- Consultas T→Q y Q→T incorporadas a la tabla y al gráfico, selección vinculada, zoom, desplazamiento, color, tipo/grosor de línea, cuadrícula, escala lineal/logarítmica y etiquetas opcionales. Marcas enteras en ambos ejes.
- Consultas automáticas sin botones de estimación; entrada y resultado en una línea por recuadro, selectores junto a la etiqueta y con máximo dos decimales. Gráfico reducido a 422×268 píxeles (50 % de anchura y 60 % de altura), con tabla alineada.
- Mantiene el resultado nativo y obtiene los otros cuantiles con las mismas funciones y datos de CAUMAX. Las consultas adicionales interpolan Q respecto a log(T), sin extrapolar; se indican datos ausentes, restricciones regionales e inversas múltiples.

- Corrige el traslado del criterio de cierre validado al motor TauDEM y a la comprobación fina; mantiene la codificación ESRI/CAUMAX y las validaciones de correspondencia entre cuencas.
- Ventana D8 independiente ajustada al contenido, texto introductorio solicitado, selector compacto y separación de controles. Cancelar aparece durante la generación, detiene el trabajo y permite reintentar.
- Eliminar capas retira resultados de QGIS y archivos generados identificables, con revisión previa de rutas y notificación de archivos bloqueados. Conserva fuentes originales y referencias.
- Rampa de relieve con mayor contraste; decimales con coma en los diálogos, conservando los valores numéricos y la entrada nativa de CAUMAX.
- Referencias nuevas apagadas, preparación independiente por servicio, límite de espera y retirada correcta del aviso. WMS/XYZ solicitan el encuadre visible y el zoom del mapa.
- Grupo Extensión zonas inundables debajo de Red estaciones AEMET: T=10, T=50, T=100 y T=500 del SNCZI, con nombres y estilos oficiales verificados.
- Po España (CLC2000) 100mx100m · AdrLBallesteros como última capa. GeoTIFF original incluido en el complemento e instalado con él.
- Retira el botón Guardar cuenca… de la fila del Método racional.
- Regresiones reproducibles, prueba WMS local por BBOX/zoom y script para repetir el caso real de 5 m. Véase `docs/verification-1.0.6.md` para resultados y límites de las pruebas.

---

# HidroCAUMAX v1.0.4 — caudal punta con dos decimales (2026-11-26)

- Método racional: resultado `Caudal (m³/s)` con **dos cifras decimales y coma** en la interfaz (`10,35`).
- Captura reversible del caudal nativo no redondeado, tanto para períodos de retorno estándar como para interpolaciones cuando T se introduce manualmente.
- El cálculo, las fórmulas y los archivos originales de CAUMAX permanecen intactos; el resultado aceptado se presenta en el campo con dos decimales.
- Si el cálculo no aporta valor sin redondear, no se inventan cifras: se añaden dos decimales al valor aceptado.
- Pruebas de regresión de precisión, actualización de la interfaz, resultados cancelados y escritura nativa.

---

# HidroCAUMAX v1.0.1 — actualizaciones desde QGIS (2026-11-25)

- Mantiene todas las funciones de v1.0 y la carpeta de complemento `caumax_consulta`.
- Publicación futura automatizada al incrementar la versión en `metadata.txt` sobre `main`: comprobación de fuente, paquete QGIS, instalador Windows, etiqueta GitHub, Release e índice `plugins.xml` en GitHub Pages.
- Conservación de entregas anteriores para recuperación sin afectar al gestor de QGIS.
- Nombre, metadatos, título de diálogo, informes y referencias de instalación coherentes con la versión 1.0.1.
- La instalación desde QGIS sigue siendo una acción explícita del usuario; ninguna actualización se instala en segundo plano.

---

# HidroCAUMAX v1.0 — reinicio de numeración (2026-11-25)

- Nueva identificación pública **v1.0**; versión técnica QGIS **1.0.0** y etiqueta Git **v1.0**.
- Método racional: selector **500 × 500 m · original CAUMAX**, restauración de la divisoria básica y recálculo automático 25/5 m; suavizado, cierre manual opcional y capa visible en QGIS.
- Fila inferior: **Guardar cuenca**, **Cuenca hidrográfica** y **Generar capas resolución mejorada**, con iconos GEA. Controles nativos más compactos.
- **Análisis IA** informa visiblemente del estado y errores. Su contenido depende de un servicio externo.
- Umbral de inicio de drenaje dependiente de superficie, con ajustes finos y reducciones automáticas si TauDEM no produce tramos; no es un criterio normativo de nacimiento de cauces.
- Se conserva el historial funcional de la serie 1.2.x a continuación.

---

# HidroCAUMAX 1.2.13

## Cierre automático de mínima distancia en Método racional

Seleccionar MDT de **25 × 25 m o 5 × 5 m** ajusta automáticamente el cierre al centro de celda admisible más próximo al punto original. Antes de elegirlo, se exige que la cuenca refinada y la referencia compartan estrictamente más de la mitad de ambas huellas rasterizadas, y que todos los candidatos pertenezcan a una única cadena D8 conectada. Estos filtros son una política geométrica del complemento; no constituyen un umbral normativo ni un objetivo de área.

Se elimina, solo en modo racional, la condición que imponía la orientación inicial del curso de 500 m al drenaje fino. Esa condición descartaba cierres válidos ligeramente al oeste del clic y abría innecesariamente el ajuste manual. La selección nueva minimiza la distancia euclídea; únicamente los empates numéricos se resuelven hacia aguas arriba. **Ajuste Punto de Cierre** permanece disponible para una elección manual. Una correspondencia realmente ambigua sigue requiriendo revisión.

En el punto comunicado **X=346039,5; Y=4717691,8 (EPSG:25830)**, se han ejecutado los cálculos con MDT oficiales reales y D8 de GRASS:

| MDT | Cierre automático X; Y | Desplazamiento | Área | Celdas |
|---|---|---:|---:|---:|
| 25 m | 346012,5; 4717712,5 | 34,0219 m | 14,515625 km² | 23.225 |
| 5 m | 346027,5; 4717692,5 | 12,0204 m | 14,491800 km² | 579.672 |

La enumeración de los 53 candidatos admisibles de 25 m y los 285 de 5 m confirma el mínimo. Ambas cuencas quedan completas dentro del MDT. También se ha comprobado el punto anterior X=346034,4; Y=4717685,7. El diálogo permite pasar de 25 a 5 m sin abrir el selector, actualiza morfología, hipsometría, P₀ y los seis Pd, y conserva el cálculo racional nativo. Guardar y abrir recupera las variantes 500/25/5 y la resolución activa sin necesitar los rásteres originales.

Los proyectos registran la política v2 y la cadena comprobada. El cargador valida conectividad, ausencia de ciclos, recuentos, coincidencia geométrica y elección de mínima distancia. Se conservan los proyectos y elecciones manuales anteriores, así como la política v1 de las consultas de caudales ráster.

## Cabecera del diálogo racional

Se retira **Análisis IA** de la cabecera **Resolución MDT** cuando la cuenca procede del Método racional. Se conserva el botón del encabezado Interpretación y el acceso superior del modo de consulta ráster.

## Instalador Windows

Se incorpora **HidroCAUMAX_v1_2_13_Setup.exe**, con un icono propio de río en crecida. El asistente instala el complemento para el usuario actual, permite elegir un perfil estándar de QGIS 3 y muestra el destino antes de instalar. Requiere QGIS y CAUMAX original ya instalados y pide cerrar QGIS; no necesita permisos de administrador.

El EXE contiene los mismos archivos del ZIP oficial. La actualización prepara la carpeta nueva antes de sustituir la anterior y conserva una copia previa fuera de la carpeta de complementos. El desinstalador limita el borrado a los archivos de su entrega reconocida, sin eliminar los datos de otros complementos ni las configuraciones de QGIS. Se publica el manifiesto del instalador y su suma SHA-256. El icono y las fuentes NSIS forman parte del repositorio.

## Google Satellite

Nueva conexión XYZ **Google Satellite**, situada después de SNCZI y antes de Pfafstetter. Su grupo y su capa se crean desactivados; las cargas posteriores respetan la visibilidad elegida. El catálogo contiene 27 capas en siete subgrupos. Se ha comprobado la entrega de imagen del servidor de Google.

## Capas de referencia por encima de las capas de CAUMAX

**Cargar capas HidroCAUMAX** coloca **HidroCAUMAX · Capas de referencia** como primer subgrupo de **CAUMAX_CAPAS**, antes de Red 10 km², Ríos y las demás capas originales. Si el grupo CAUMAX_CAPAS todavía no existe, las referencias se colocan en la primera posición del árbol.

El comando recoloca un grupo ya existente, también cuando no es necesario descargar ni crear ninguna capa. Se conservan sus capas, nombres, subgrupos y elecciones de visibilidad. El orden de dibujo personalizado también sitúa las referencias por encima de las capas originales.

---

# HidroCAUMAX 1.2.12

## Cargar capas HidroCAUMAX

Nuevo comando en **Complementos → HidroCAUMAX → Cargar capas HidroCAUMAX**. Crea un grupo de referencia con los servicios oficiales de ocupación del suelo (CLC/SIOSE), tramos de ríos Pfafstetter, las 17 variables de Caracterización AgroClimática, los calados fluviales del SNCZI para T10, T100 y T500, y las tres capas del Mapa Hidrogeológico del IGME a escala 1:1.000.000.

Los nombres de capa, estilos y CRS se han contrastado con GetCapabilities y peticiones GetMap reales. Se mantiene el estilo azul oficial de calados y la representación multiescala del endpoint de ocupación del suelo facilitado. Las capas son WMS; se mantiene la extensión y CRS del proyecto. Las cargas repetidas evitan duplicados y los errores de una fuente no impiden cargar las restantes. Los grupos de referencia no se borran al limpiar un delineado.

## Red estaciones AEMET

El grupo de referencia incorpora una capa de puntos **Red estaciones AEMET**, almacenada como SHP real en el perfil de QGIS y disponible sin conexión. Incluye **3.249 indicativos únicos** con precipitación diaria, horaria o mensual documentada, fusionando tipos de estación y conservando los ceros iniciales.

Los círculos diferencian **859 estaciones identificadas en los inventarios OpenData consultados** y **2.390 que no figuran en ellos**. Se cruzan por indicativo los 104 selectores públicos oficiales de climatología y observación convencional consultados el 25/11/2026. La ausencia no se presenta como prueba de inexistencia de cualquier dato abierto, ni se utiliza la condición automática como sustituto de esa comprobación.

Se documenta que la base geométrica es una copia pública de Esri España publicada en 2017, atribuida a AEMET y coherente con el catálogo MITECO actualizado en 2016. No es una relación completa de la red activa de 2026: 133 indicativos OpenData consultados no tienen geometría en esa base. Se incluyen procedencia, fechas, atribución y alcance de la clasificación. Los datos persistentes quedan fuera de la carpeta del complemento y no se sobrescriben al actualizarlo.

## Cuenca hidrográfica en Método racional

El diálogo nativo **Método Racional → Método Racional** incorpora el botón **Cuenca hidrográfica**, con el mismo logotipo, estilo y proporciones del acceso desde las capas de caudales. Se sitúa inmediatamente a la izquierda de **Generar capas resolución mejorada**.

Abre el mismo componente de cuenca sobre la delineación nativa válida, de área igual o inferior a 50 km². El cálculo inicial debe reproducir su máscara, geometría, punto de cierre y CRS; se verifican las fuentes MDT/D8 utilizadas por el calculador. No se une el fondo de la polygonización nativa ni se desplaza el cierre hacia otra red.

La cuenca puede consultarse después de calcular las variables intermedias, aunque todavía falte Q. En ese caso se muestra **pendiente de cálculo**. Los resultados de caudal solo se incorporan tras un cálculo racional aceptado y se invalidan al cambiar sus entradas. No se muestrean las seis capas ráster de caudales para completar ese resultado ni para crear una curva racional inexistente.

Se conservan morfología, hipsometría, MDT mejorados, ajuste del cierre, suavizado, exportación, P₀, precipitación, consultas Pd(T)/T(Pd), PDF, proyectos e interpretación IA. El selector permite **volver a delinear con MDT de 25 × 25 m y 5 × 5 m**, con la misma descarga de terreno, generación D8 y correspondencia de cuenca que el diálogo de consulta de capas, según cobertura oficial. Los proyectos guardan la procedencia racional y admiten Q pendiente; el cargador mantiene la compatibilidad con los proyectos anteriores. El caudal nativo no se recalcula al cambiar el MDT o la divisoria.

Los controles originales de CAUMAX siguen vigentes. En CAUMAX 3.0, el cálculo de variables intermedias rechaza áreas exactamente iguales a 50 km² aunque el cálculo final solo rechaza áreas mayores; esta integración no modifica ese comportamiento del complemento original.

---

# HidroCAUMAX 1.2.11

## Gráficos y pie de la ventana más compactos

- Los bloques de gráficos Qci/T y Pd/T reducen su altura al 90 % de la que tenían en 1.2.10: 324 → 292 píxeles en la disposición horizontal habitual, y reducción proporcional en la disposición vertical. Se mantienen el ancho, las fuentes, los valores y la geometría de las figuras exportadas al informe.
- El recuadro Informe ocupa una sola fila compacta: Informe (PDF), Guardar proyecto y Abrir proyecto a la izquierda; Cerrar a la derecha, con fondo rojo claro y altura alineada. El cierre conserva su conexión con la limpieza del diálogo.
- **Consulta de precipitación:** Consultar T(Pd) comienza en 100 mm para una cuenca nueva. Los proyectos guardados conservan el valor elegido. La casilla Permitir extrapolación se coloca entre las entradas y los resultados, centrada entre las dos filas, igual que en la consulta de caudales.
- **Tabla morfológica:** filas más compactas con un margen cómodo para el texto; el encabezado conserva su altura y las interpretaciones pueden ocupar varias líneas.


- **Acceso a la cuenca:** el botón Cuenca hidrográfica aumenta su altura un 10 % respecto a 1.2.10.


---

# HidroCAUMAX 1.2.10

## CAUMAX como único complemento previo

El delineado y las operaciones espaciales no dependen de Processing, SAGA, Whitebox ni de otro complemento. Se utilizan las bibliotecas propias de QGIS. En Windows de 64 bits, si la instalación de QGIS no incluye ejecutables GRASS, se utiliza automáticamente el **TauDEM integrado en HidroCAUMAX** para calcular las direcciones D8. No se requiere instalar ni activar otro plugin o motor por separado.

La ruta de delineado utiliza únicamente **PitRemove y D8FlowDir**; no necesita preparar una red ni un umbral para delimitar la cuenca. Mantiene el análisis sobre el MDT original y la misma verificación del cierre y de la correspondencia espacial. GRASS sigue disponible cuando ya forma parte de QGIS, y una caché GRASS válida conserva su procedencia aunque su ejecutable original ya no esté presente. Las cachés y metadatos diferencian los motores. El bundle distribuido es para Windows de 64 bits; en Linux/macOS se usan los motores ya disponibles en esas instalaciones.

La ruta alternativa se ha comprobado con el MDT25 oficial de la ubicación comunicada, bloqueando GRASS y las importaciones de Processing: **54,98375 km² y 87.974 celdas**, ejecutando sólo PitRemove y D8FlowDir. Un segundo cálculo reutiliza las direcciones; el SHA-256 del MDT original permanece idéntico. La prueba del motor se realizó en Linux con TauDEM real; el runtime Windows incluido se verifica por su manifiesto y no ha cambiado.

## Borrar Delineado limpia el lienzo y las capas

La limpieza elimina las divisorias, cursos y puntos roja y azul creados por HidroCAUMAX, incluidos los objetos gráficos temporales que permanecían visibles cuando sus capas ya habían desaparecido del listado. Los objetos se identifican por pertenencia explícita al complemento; se conservan las capas y objetos ajenos, incluida SeccionCierreCaumaxGIS. Se detiene el render anterior, se vacía su caché y se actualiza el lienzo.

El borrado cancela cálculos y temporizadores pendientes antes de retirar la representación. Las respuestas tardías no vuelven a dibujar el resultado. El diálogo permanece abierto, conserva sus cálculos terminados y permite generar o ajustar de nuevo. El panel de Método racional participa en la misma limpieza sin cerrarse ni reanudar automáticamente el trabajo por un sondeo periódico.

Reinicia QGIS después de actualizar para cargar todos los módulos de esta revisión y retirar también los objetos huérfanos de versiones antiguas que ya no tengan ninguna referencia identificable.

## Correspondencia de las cuencas de 25 m y 5 m

Al abrir un proyecto se conservan sus resultados guardados. Al volver a seleccionar explícitamente una resolución fina, incluso la que ya aparece activa, un resultado automático antiguo se comprueba contra la cuenca de referencia antes de reutilizarse. Se aprovechan el MDT y las direcciones almacenadas cuando son válidos. Si no están disponibles las fuentes necesarias, se comunica la incidencia y no se presenta una minicuenca histórica como cálculo comprobado. Las elecciones manuales explícitas mantienen su cierre.

La verificación con el MDT25 oficial de IGN/CNIG en la ubicación comunicada reproduce exactamente las **17 celdas y 0,010625 km²** de la captura cuando se usa directamente la celda del clic. La selección de la cuenca correspondiente obtiene **55,206875 km² y 88.331 celdas**, frente a **53,50 km²** en la referencia CAUMAX de 500 m, sin alcanzar el borde del ráster. El resultado se ha comprobado desde la casilla de resolución del diálogo, tanto en un cálculo nuevo como después de guardar y reabrir el resultado antiguo de 17 celdas. La tabla muestra **55,21 km²** y el curso termina en el cierre utilizado.

La ejecución con el **MDT5 oficial** en el mismo punto obtiene **54,7848 km² y 2.191.392 celdas**, también sin alcanzar el borde del ráster. La celda literal del clic aportaba sólo cuatro celdas (**0,0001 km²**). Ambos ensayos usan datos oficiales descargados y direcciones generadas por GRASS; no son terrenos sintéticos.

El área de referencia no es un objetivo numérico: la superficie fina se calcula a partir de sus propias direcciones D8. La comprobación exige correspondencia espacial de las cuencas y una sección de drenaje compatible; no se copia ni se suaviza la geometría de 500 m para fabricar el resultado fino.

## TauDEM conserva la correspondencia al cambiar de motor

La generación ya no repite la asociación local antigua que podía elegir otra rama. En automático se verifica la sección desde el punto original usando las direcciones propias de TauDEM y se exige correspondencia tanto con la cuenca de referencia como con la cuenca fina aceptada. Esto permite resolver una diferencia de celda entre motores conservando la cuenca. Un cierre elegido manualmente permanece fijo. Si la correspondencia no se acredita, no se sustituye la cuenca ni se publica una red de otro punto.

La caché diferencia las geometrías, el cierre aceptado, el CRS, la resolución y el modo manual. Cambiar manualmente el cierre sin cambiar el punto rojo no recupera productos del cierre anterior. Los metadatos registran la procedencia y las comprobaciones del cambio de motor; la cuenca se recalcula con las D8 resultantes.

La ejecución completa con el MDT25 oficial y **TauDEM 5.5.0** produce **54,98375 km² y 87.974 celdas**, con 33 tramos de red. Se comprobaron las exportaciones de MDT, direcciones CAUMAX/ESRI y red SHP, y el guardado y reapertura de la sesión sin leer los rásteres. La cuenca TauDEM cubre el 98,63 % de la cuenca fina de GRASS y el 99,03 % de su propia superficie coincide con ella. Estos resultados documentan la diferencia entre motores manteniendo la correspondencia del drenaje.

## Generación de capas dentro de Método racional

El botón inferior **Generar capas resolución mejorada**, en **CAUMAX → Método Racional → Método racional**, despliega la sección completa debajo del diálogo. La sección deja de ocupar espacio en Cuenca hidrográfica y funciona sin abrir esa ventana. Incluye un selector propio de resolución MDT y utiliza el punto y las fuentes actuales del diálogo nativo, sin depender de un calculador anterior ni modificar los rásteres configurados de CAUMAX.

La sección ocupa la anchura disponible; los tres productos tienen títulos centrados sobre sus botones. Los cuatro botones azules de generación/exportación aumentan al **110 % en anchura y altura**, sin crecer acumulativamente al redimensionar. En pantallas pequeñas, el cuerpo nativo y el panel permiten desplazamiento, manteniendo los botones nativos accesibles. Al recoger la sección se restituye la disposición original.

Se mantienen el TauDEM real predeterminado, el umbral editable, Automático, Mostrar red y las exportaciones separadas de MDT TIFF, direcciones CAUMAX/ESRI TIFF y red SHP. Cambiar el punto invalida tareas y productos anteriores. Borrar Delineado retira las capas generadas y permite volver a generar explícitamente.

## Ajustes de presentación

- Gráficos Qci/T y Pd/T: altura al **90 %**, manteniendo etiquetas, graduaciones y fuentes. No se altera el tamaño de las figuras exportadas al informe.
- Botón de precipitación: anchura al **110 %**, con el texto en una línea y la misma altura.
- Resultado Pd(T): media y mediana en la primera línea; Máx, Mín y Desv. típ. espacial en la segunda.
- P₀: media y nota de β en la primera línea; mediana, máximo, mínimo y desviación típica en la segunda, a la derecha del botón.
- Tabla de caudales: filas ajustadas al alto del texto sin reducir su fuente.
- Se retira el recuadro de observaciones bajo la tabla morfológica. Las observaciones y los datos de cálculo se conservan para el informe.
- Se incluyen los cambios de IA de la 1.2.9: relleno directo de Interpretación sin abrir otro diálogo, icono blanco sobre azul y botón superior alineado con el título Resolución MDT.

## Verificación

**790 pruebas: 782 correctas, 8 omitidas, sin fallos ni errores.** Se ejecutaron con QGIS 3.40.6, GDAL 3.10.3, GRASS 8.4.1 y TauDEM 5.5.0 en Linux. Las fuentes permanecieron idénticas durante la ejecución y QGIS cerró sin tareas pendientes. Las omisiones son siete pruebas antiguas que requieren CAUMAX en un perfil de usuario y una reproducción con datos climáticos no disponibles. Las pruebas nuevas del diálogo nativo y las comprobaciones reales de los MDT sí se ejecutaron. Se verificó también la integridad de los **240 archivos** del runtime Windows incluido.

El progreso del recálculo de superficie convierte correctamente el número de celdas recorridas a porcentajes entre 0 y 100; no cambia las métricas.

Pruebas con Qt/QGIS real, GDAL, GRASS y TauDEM. Incluyen limpieza de tres generaciones de objetos del lienzo con el árbol de capas ya vacío, conservación de objetos ajenos, tareas tardías, recalculado de una cuenca histórica, selección manual, cambio de CRS, exportación, persistencia y redimensionamiento del diálogo nativo. La integración de IA utiliza respuestas simuladas; no se atribuye una nueva comprobación del servicio externo. Los datos geográficos descargados y los registros locales de las pruebas no se incorporan al complemento.


# HidroCAUMAX 1.2.9

## Análisis IA sin ventana adicional

- Los dos botones Análisis IA rellenan directamente la columna Interpretación, sin abrir el informe en otro diálogo.
- La petición se ejecuta de forma asíncrona mediante un objeto sin widgets. Se mantienen el servicio gratuito sin credenciales, el contexto numérico permitido, la revisión de las 19 interpretaciones, la caché y los límites de respuesta.
- Ambos botones se desactivan durante la petición y vuelven a activarse al terminar. El texto de ayuda comunica el estado o error y permite conocer la espera antes de reintentar; no aparecen ventanas emergentes.
- Cambiar el cierre, resolución o resultados cancela la petición y deja la columna vacía hasta solicitar una nueva interpretación. Cerrar el diálogo cancela la conexión y sus temporizadores.

## Botones integrados en sus encabezados

- El botón del encabezado Interpretación incorpora el mismo icono blanco de IA y diseño azul oscuro. Su altura coincide con la fila y su anchura incluye icono y texto.
- El botón superior se alinea a la derecha del título Resolución MDT. Se elimina la fila exterior adicional.

## Verificación

- Pruebas con Qt/QGIS real y respuestas de red simuladas: generación sin widgets, actualización de tabla desde ambos botones, caché, cancelación, destrucción del padre, respuestas tardías, tiempo de espera, límites del servicio y respuestas incompletas.
- Comprobación visual y de geometría a 520, 650 y 900 píxeles, con adaptación del icono a la altura del encabezado.
- Se conservan los cálculos hidrológicos, el delineado, las exportaciones y los formatos de proyecto de la 1.2.8.

# HidroCAUMAX 1.2.8

## Punto original y cierre de la malla de 500 m

En la malla original de **500 m**, las consultas nuevas utilizan el **centro de la celda que contiene el punto original de consulta**, transformado al CRS del MDT. La divisoria y el curso principal se calculan desde esa celda. Los proyectos anteriores conservan sus cierres y diagnósticos históricos al abrirse; una consulta nueva aplica el procedimiento vigente.

## Correspondencia de cuenca al refinar el MDT

El criterio local de las revisiones anteriores podía aceptar una rama de dos celdas frente a vecinas de una celda, sin acreditar su correspondencia con el río original. Los MDT mejorados reciben ahora la geometría nativa y el curso de la cuenca de referencia vigente, incluidas las elecciones manuales posteriores en 500 m.

La acumulación D8 ponderada por esa superficie permite calcular la parte común de las dos cuencas. Se exige mayoría espacial estricta en ambas superficies rasterizadas, una cadena ancestral única y una sección local inequívoca. Se mantiene la celda del clic cuando cumple esas condiciones; en otro caso se busca un centro próximo del cauce compatible. El área de 500 m no es un objetivo numérico y no se vuelve al umbral rígido del 90 %. Una asociación no demostrada solicita revisión manual en lugar de publicar una minicuenca.

La regresión reproducible de 25 m parte de una referencia de **54 km²** y una celda de clic que aporta **0,00125 km²**. El resultado corregido del ráster de ensayo es **53,84 km²**, coincide con una delimitación independiente y evita el río vecino de mayor aporte. No se presenta este ensayo como ejecución de los archivos del usuario. Se conserva el motor GRASS y sus direcciones; cambia el procedimiento de asociación del cierre.

La evidencia espacial se guarda con el proyecto y se valida al abrirlo, sin los rásteres de origen. El snapshot de referencia conserva su significado aunque después cambie manualmente el cierre de otra resolución.

## Ajuste manual y borrado de toda la sesión

El botón se llama **Ajuste Punto de Cierre**. Conserva el selector no modal, las flechas Norte, Sur, Este y Oeste, el paso en celdas y **Elegir en el mapa**. Permite repetir los ajustes y recalcular sin cerrar la cuenca. La selección expresa puede usar cualquier celda válida del MDT disponible, manteniendo el punto y caudal originales como referencia.

**Borrar Delineado** retira los trazados, marcadores y capas generadas de todas las consultas de la sesión: divisorias, cursos, MDT y relieve, direcciones y red, incluidas las variantes y los resultados de ventanas ya cerradas. La limpieza utiliza las propiedades de pertenencia al complemento y conserva las capas ajenas y los archivos de disco. Las ventanas permanecen abiertas y mantienen sus cálculos para informe y guardado. Las tareas pendientes no vuelven a dibujar lo retirado; un ajuste o cambio explícito de resolución permite representarlo de nuevo.

Cada nuevo clic rojo de consulta limpia los resultados anteriores y cierra sus ventanas antes de iniciar el nuevo punto. Sus tareas se cancelan y los callbacks tardíos no publican capas de la consulta anterior.

El resumen de coordenadas, MDT, caudal y cierre se sitúa en un recuadro blanco de **Resolución MDT**, debajo del mensaje de estado.

## MDT y relieve desactivados al crearse

Todas las capas nuevas de terreno, incluida la primera cuenca de 500 m, se añaden desmarcadas. El usuario puede activarlas en el panel de capas. Se conserva su elección al recalcular o reutilizar el grupo, y se respeta la visibilidad de las capas existentes en un proyecto QGIS guardado. No cambian las cotas, la representación disponible ni los cálculos del MDT.

## Análisis IA en la cabecera

El botón azul oscuro **Análisis IA** se sitúa en la esquina superior derecha, en una barra fija por encima del contenido desplazable. Incluye a la izquierda del texto un icono vectorial de conexiones neuronales. Se conservan su acción y las condiciones de disponibilidad durante los cálculos.

La columna **Interpretación** empieza vacía. Su cabecera incluye un segundo botón **Análisis IA**, situado a la derecha del título y con la misma altura del encabezado. Ambos botones acceden a la misma consulta gratuita. Al obtener una respuesta completa, las 19 interpretaciones del informe se incorporan a la tabla, vinculadas por la clave de cada parámetro. Se incluyen las observaciones de revisión que aparecen en el informe y se admite la recuperación desde la caché de la sesión. Un error, una cancelación o una respuesta incompleta no reemplazan el contenido de la tabla. Cuando cambian los resultados se vacía la columna y se descartan las respuestas tardías del análisis anterior.

## Tabla y suavizado más compactos

**Exportar shape** pasa a la misma fila que **Grado**, inmediatamente a su derecha. El resumen blanco de suavizado presenta sus cifras con coma decimal y adapta la altura al contenido. Las demás observaciones de la ventana conservan sus controles.

El parámetro del tramo central se muestra como **Longitud curso principal 10%-85% (L10-85)**. La columna Parámetro se reduce del 46 % a un máximo del 40 % del ancho de la tabla y el espacio liberado se asigna a Interpretación. En ventanas estrechas se reserva el ancho necesario para leer entera la cabecera Unidad. Los valores ausentes se presentan como **n.d.**, tanto en la tabla como en su informe, sin convertirlos en cero ni modificar los cálculos.

El resumen de **Umbral de Escorrentía (P₀)** utiliza **Mín**, **Máx** y **Desv. típ** y prescinde de la línea de cobertura ráster y área válida. Sus valores y datos de cobertura siguen guardándose y utilizándose en los cálculos y el informe.

El botón **Calcular Precipitación diaria máxima anual MEDIA (mm)** presenta el texto en una sola línea y adapta su ancho. Las seis filas de la tabla de precipitación reducen su altura sin recortar las cifras. Se abrevian sus encabezados de extremos y desviación, y la consulta utiliza **Mín**, **Máx** y **Desv. típ. espacial**.

Se retira del panel el párrafo sobre interpolación e inversa, frecuencia de tormenta, P₀ sin coeficientes y permiso de extrapolación, así como el resumen de cálculos completados situado bajo los gráficos. La casilla de extrapolación y los mensajes necesarios para calcular o revisar incidencias siguen disponibles.

## Generación de capas en una fila compacta

El texto introductorio pasa a ser **Genera el MDT elegido, el ráster de Dirección de Flujo y el shape de la Red de Drenaje con el esquema D8 (TauDEM/Esri)**. Se retira la frase adicional sobre CAUMAX/ESRI y Método Racional. El botón **Generar capas D8** reduce su tamaño y comparte fila con **Umbral inicio corriente**, su entrada numérica y las casillas **Automático** y **Mostrar red**. Se elimina el botón **Cancelar cálculo**; la limpieza al cerrar o cambiar de consulta conserva su cancelación interna.

Los productos se titulan **Modelo Digital Terreno**, **Direcciones de Drenaje** y **Red de drenaje**, centrados sobre sus botones de exportación. Esta reorganización no cambia el motor ni los formatos y códigos de las direcciones exportadas.

Los tres botones de **Informe** —Informe (PDF), Guardar proyecto y Abrir proyecto— ajustan su ancho al texto y reducen su altura al **90 %** de la anterior, manteniendo una fila alineada.

## Verificación y compatibilidad

Las regresiones incluyen selección manual repetida, guardado y restauración, limpieza global con cálculos pendientes, preservación de capas ajenas y visibilidad inicial del MDT. Se conservan las pruebas de lectura de sesiones con ajustes históricos. La verificación se realiza con QGIS 3.40.6 y GDAL 3.10.3 reales en Linux; no se atribuye una nueva ejecución en Windows ni una nueva comprobación del servicio externo de IA.

**730 pruebas: 714 correctas, 16 omitidas, sin fallos ni errores**, con el código sin cambios durante la ejecución y cierre limpio de QGIS. Las omisiones corresponden a 7 pruebas con CAUMAX externo, 6 con GRASS, 2 con TauDEM/MPI reales y 1 con datos climáticos externos. Las respuestas de IA se simulan para verificar la tabla, la caché, las cancelaciones y los cambios de consulta. Se comprueba la integridad de los 240 archivos del runtime TauDEM/MPI de Windows, sin modificarlo. La revisión visual a 520, 650 y 900 píxeles comprueba los controles compactos, la cabecera de IA y los botones de informe.

---

# HidroCAUMAX 1.2.7

## Elegir el ramal por el punto señalado

La 1.2.6 escogía el curso D8 de mayor longitud antes de decidir el cierre. En una confluencia esto podía desplazar el punto en diagonal hacia un río lateral, aunque otro ramal pasara mucho más cerca del clic. La corrección compara primero la distancia del clic a los segmentos D8 conectados y elige el ramal próximo. Solo después calcula el curso de máxima longitud de la cuenca resultante.

En la malla de 500 m se revisan los tramos entrantes reales y se conserva el centro original cuando es admisible; en otro caso se toma el primer centro sobre la sección proyectada o aguas arriba del ramal elegido. En los MDT mejorados se mantiene la asociación al receptor conectado y se comparan sus ramales, sin sustituir el cercano por otro más largo. No se inventa una conexión geométrica que contradiga el D8.

Cuando dos ramales con cierres distintos difieren en proximidad como máximo el 5 % del menor lado de la celda, se solicita selección manual. Esa tolerancia es una política del complemento, no una precisión topográfica garantizada. La selección inicial de 500 m también puede abrir el selector conservando un cálculo provisional en la celda original.

## Ajustar repetidamente con la ventana abierta

**Ajustar cierre…** mantiene abierto el selector al aplicar el cambio. Las flechas Norte, Sur, Este y Oeste desplazan el candidato una o varias celdas; **Elegir en el mapa** permite señalarlo con el ratón. Los controles se bloquean mientras se calcula y vuelven a habilitarse con el nuevo cierre, para repetir el ajuste sin cerrar la cuenca. Cerrar el selector conserva el último resultado aplicado.

Se separa el alcance manual del radio automático. Los aproximadamente 707 m de la malla de 500 m limitan la búsqueda automática, pero no una elección expresa del usuario: esta puede utilizar cualquier celda válida del MDT cargado. Se mantienen las comprobaciones de extensión, máscara, NoData, cota y dirección. La divisoria, el curso y los parámetros se recalculan juntos. El punto de consulta y su caudal CAUMAX permanecen registrados.

## Limpiar la representación

La fila superior queda **Malla de celdas → Ajustar cierre… → Borrar divisoria**. El nuevo botón retira los trazados y marcadores y elimina del proyecto las capas generadas para ese resultado, incluidas las variantes anteriores de divisoria y MDT. Conserva las capas ajenas y los archivos de origen. Los procesos de fondo no vuelven a dibujar el resultado borrado; aplicar un nuevo cierre o seleccionar otra resolución permite representarlo de nuevo.

## Presentación numérica

La tabla morfológica y el informe muestran un máximo de dos decimales, manteniendo entero el número de celdas. Los cálculos, las exportaciones de datos y los proyectos conservan la precisión interna. Para no representar como cero una magnitud positiva inferior a 0,01, se muestra **<0,01**.

## Generación de las capas de mayor resolución

La sección se titula **Generación capas resolución mejorada**. Se elimina el botón Motor TauDEM y la elección de carpeta externa; se utiliza directamente el motor predeterminado. Tanto la capa de direcciones de QGIS como el TIFF exportado se fijan en **CAUMAX / ESRI · Método Racional**, también al abrir una sesión que tenía seleccionada la codificación nativa TauDEM.

Los títulos **Modelo de Elevaciones**, **Modelo de Dirección de Flujo D8** y **Red de drenaje** se sitúan centrados en tres columnas, con sus botones compactos debajo. Los botones se llaman **Exportar MDT (TIFF)…**, **Exportar dirección de drenaje (TIFF)…** y **Exportar Red de Drenaje (SHP)…**. El estado y el texto de disponibilidad/documentación se integran en un mismo párrafo, con ajuste natural al ancho.

## Proyectos, informes y verificación

Los nuevos registros distinguen selección por ramal próximo, asociación lateral al ramal próximo y selección manual dentro de la extensión del ráster. Las sesiones 1.2.5 y 1.2.6 se abren con sus criterios originales y se validan sin reinterpretarlos. Los informes describen la política realmente aplicada. Los datos de ubicación y las pruebas de conectividad no se envían a Análisis IA.

La verificación cubre la confluencia con un ramal vertical próximo y otro diagonal más largo, ambigüedades, selección manual más allá de 707 m, ajustes repetidos con flechas y ratón, borrado selectivo de capas y recuperación posterior. Incluye la exportación real del TIFF CAUMAX/ESRI, la reapertura de sesiones anteriores y el recorte del MDT mejorado cuando el cierre manual está lejos del clic original.

**665 pruebas: 649 correctas, 16 omitidas, sin fallos ni errores**, con el código sin cambios durante la ejecución y cierre limpio de QGIS. Las omisiones corresponden a 7 pruebas con CAUMAX externo, 6 con GRASS, 2 con TauDEM/MPI reales y 1 con datos climáticos externos. Se utilizan QGIS 3.40.6, Qt y GDAL 3.10.3 reales en Linux con rásteres reproducibles; los servicios de red y procesos externos se simulan cuando corresponde. Se ha verificado la integridad de los 240 archivos del runtime TauDEM/MPI de Windows, que no se modifica; esta revisión no atribuye una nueva ejecución en Windows.

Las capas originales de las capturas no están disponibles en el repositorio; los ensayos reproducen la geometría del problema, sin atribuirles una reproducción exacta del proyecto del usuario. El cierre sigue representándose en centros de celda y no como una sección topográfica de precisión arbitraria.

---

# HidroCAUMAX 1.2.6

## Snap hidrológico y cierre de la cuenca

Se corrige la selección del cierre en la malla original de 500 m y en los MDT mejorados. El punto original de consulta permanece como referencia; el cierre efectivo, el extremo aguas abajo del curso principal y la cuenca se calculan conjuntamente desde la celda seleccionada.

En 500 m se utiliza el primer tramo entrante del curso D8 de máxima longitud, con el mismo recorrido y desempate que el trazado del curso principal. La dirección de salida de una celda de confluencia ya no orienta la sección del clic. Cuando corresponde mover el centro aguas arriba, se selecciona el primer centro del mismo curso y se vuelve a delimitar la cuenca.

En 25 y 5 m, el algoritmo puede asociar un clic lateral al cauce al que realmente drena. Examina la traza D8 y sus confluencias, compara los aportes relativos y proyecta el punto original sobre el curso asociado. La búsqueda no se detiene en la primera pequeña unión ni utiliza automáticamente el receptor aguas abajo como cierre. Se han retirado los umbrales rígidos de 9 celdas y 4 veces la mediana; el área original de 500 m sigue siendo informativa y no obliga a alcanzar su 90 %. Las laderas sin concentración de flujo y las asociaciones ambiguas requieren revisión.

## Elección manual cuando hace falta

Un ajuste automático ambiguo abre un selector de cierre. **Ajustar cierre…**, junto a Malla de celdas, permite revisar también una cuenca calculada. El usuario puede elegir una celda en el mapa o mover el candidato Norte, Sur, Este u Oeste, en pasos de una o varias celdas. Se muestran coordenadas y distancia antes de **Aplicar cierre**.

La elección se comprueba contra el MDT y sus direcciones D8: cobertura, cota, código de dirección y radio. Aceptar recalcula la divisoria, el curso y los parámetros; cancelar conserva el resultado anterior. El ajuste manual puede ir aguas abajo si el usuario así lo decide y queda identificado expresamente en el proyecto y en el informe. No vuelve a ejecutar GRASS cuando ya existen direcciones válidas.

El selector restaura la herramienta anterior del mapa al terminar, respeta un cambio de herramienta realizado por el usuario y retira sus marcas provisionales. No aplica elecciones pendientes durante el guardado ni incluye su marca provisional en los informes.

## Coherencia del mapa y de los proyectos

- Solo quedan visibles los grupos de curso y divisorias de la consulta activa. Los grupos anteriores se conservan ocultos y pueden reactivarse; mantienen sus geometrías y casillas internas. El relieve y las capas oficiales conservan su visibilidad.
- Al reemplazar el cierre dentro de la misma resolución, el estado anterior de suavizado no sobrescribe el nuevo cálculo.
- Pantalla y PDF describen el cierre como centro de celda aproximado. Se retira la afirmación general de «sección conservada» que podía sugerir una precisión topográfica inexistente.
- Las sesiones validan por separado el snap sobre el curso principal, la asociación lateral y la elección manual. El cierre, los recorridos, la proyección y las áreas deben ser coherentes. Los proyectos anteriores siguen abriéndose con sus resultados originales; una nueva consulta aplica el algoritmo actual.

## Actualizaciones desde QGIS

El complemento consulta el índice HTTPS de HidroCAUMAX al cargarse o activarse, al abrir o reutilizar una cuenca y al invocar la apertura de un proyecto. Las llamadas coincidentes comparten la petición en curso; cada nueva invocación posterior vuelve a comprobar las versiones.

La consulta no bloquea QGIS ni transmite datos de la cuenca. Si hay una versión estable compatible, aparece un aviso con **Actualizar**. El botón añade el repositorio del complemento si falta y abre el administrador de QGIS; el usuario realiza allí la instalación. Los repositorios existentes, incluidos los desactivados, conservan sus ajustes. El menú incorpora **Buscar actualizaciones…** con respuesta explícita sobre disponibilidad o problemas de conexión.

## Verificación y límites

**634 pruebas: 618 correctas, 16 omitidas, sin fallos ni errores**, con cierre limpio de QGIS y sin cambios del código durante la ejecución. Las omisiones corresponden a 7 pruebas con CAUMAX externo, 6 con GRASS, 2 con TauDEM/MPI reales y 1 con datos climáticos externos.

La batería reproducible cubre confluencias, conexión lateral, ladera sin cauce, cierre manual en todas las orientaciones, guardado sin fuentes, corrupción de registros, capas activas y comprobación de actualizaciones. Incluye Qt, QGIS y GDAL reales con datos de prueba; los servicios de red y los procesos externos se simulan cuando corresponde.

Esta revisión se verifica en Linux con QGIS 3.40.6 y GDAL 3.10.3. Los componentes TauDEM/MPI de Windows se conservan y se comprueba su integridad; no se atribuye a esta revisión una ejecución nueva en Windows.

Las capas originales de las capturas no están disponibles en el repositorio. Las regresiones reproducen los problemas geométricos y de conexión con datos sintéticos, pero no acreditan una reproducción exacta de esa cuenca. El snap opera sobre centros de celdas y una red D8; su resultado debe contrastarse con la cartografía y el MDT del proyecto, especialmente en confluencias o ante discrepancias con el cauce real.

