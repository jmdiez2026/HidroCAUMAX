"""Guía operativa de Satélite, P₀, SIOSE AR y proyectos de HidroCAUMAX."""
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, Paragraph, Table, TableStyle


BLUE = colors.HexColor('#006F9B')
NAVY = colors.HexColor('#123A54')
_BODY = ParagraphStyle('cuerpo', fontName='HCM', fontSize=11, leading=17,
                       textColor=colors.HexColor('#1B3040'), spaceAfter=8)
_HEAD = ParagraphStyle('seccion', fontName='HCMbold', fontSize=12, leading=17,
                       textColor=BLUE, spaceBefore=9, spaceAfter=4)
_CELL = ParagraphStyle('celda', fontName='HCM', fontSize=10, leading=13.4, textColor=NAVY)
_LABEL = ParagraphStyle('etiqueta', parent=_CELL, fontName='HCMbold')
_HEADER = ParagraphStyle('cabecera', parent=_LABEL, textColor=colors.white)


def _paragraph(text, style):
    # Windows Arial does not include U+2080.
    return Paragraph(text.replace('₀', '<sub rise="2">0</sub>'), style)


def p(text):
    return _paragraph(text, _BODY)


def h(text):
    return _paragraph(text, _HEAD)


def table(widths, *rows):
    data = [[_paragraph(value, _HEADER if i == 0 else _LABEL if j == 0 else _CELL)
             for j, value in enumerate(row)] for i, row in enumerate(rows)]
    result = Table(data, colWidths=widths, hAlign='LEFT', spaceBefore=3, spaceAfter=9)
    result.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#EAF4F8'), colors.white]),
        ('LINEBELOW', (0, 1), (-1, -1), 0.4, colors.HexColor('#C6DCE5')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    return result


def pages():
    """Each title and its content occupy one page of the illustrated handbook."""
    return [
        ('Satélite en la cuenca', [
            p('Puedes abrir <b>Satélite</b> desde la barra sin iniciar <b>Análisis Cuenca</b>.'),
            h('1. Elige o delimita una cuenca'),
            p('Si ya tienes una divisoria en QGIS, selecciónala en <b>Divisoria</b>. Para crearla, pulsa '
              '<b>Indicar con ratón (500x500m)</b>. La ventana se minimiza. Haz clic izquierdo en el punto de cierre '
              'o pulsa Esc para cancelar. CAUMAX debe estar activo para usar su malla de 500 × 500 m.'),
            p('<b>Abrir proyecto</b> usa una copia de la divisoria de un <b>.hidrocuenca</b> sin cambiar los ajustes de QGIS. '
              '<b>Ver buffer en el mapa</b> muestra la franja exterior de 1 km. Pon 0 en <b>Buffer</b> para recortar solo la cuenca.'),
            h('2. Busca las fechas disponibles'),
            p('En <b>Forestal</b> y <b>Meteorología</b> se indica el píxel inicial, por ejemplo <b>Sentinel-2 · Color natural · 10×10m</b>. Elige la salida en <b>Píxel</b>. Cambia de mes y año en el calendario. La búsqueda de fechas para A y B es automática.'),
            table((139, 343),
                  ('Objetivo', 'Cómo elegir las tomas'),
                  ('Una imagen', 'Pon el mismo día en Desde (A) y Hasta (B) o desmarca Comparar. Selecciona A y pulsa Descargar imagen.'),
                  ('Dos imágenes', 'Indica días distintos. Con Comparar marcado, elige dos tomas diferentes y pulsa Descargar y comparar.'),
                  ('Fechas alejadas', 'Deja activado Buscar alrededor de cada fecha. El margen inicial de ±10 días se aplica a cada fecha por separado.')),
            p('Usa margen 0 para un día exacto. Para un intervalo continuo, '
              'desmarca <b>Buscar alrededor de cada fecha</b>.'),
            h('3. Guarda las imágenes para volver a abrirlas'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'satelite-archivos.png'), width=441, height=441*30/579, hAlign='LEFT'),
            p('<b>Guardar satélite</b> reúne la divisoria, las fechas, las imágenes, los ajustes y las estadísticas en un <b>.hidrosatelite</b>. Guarda de nuevo tras supervisar para incluir las correcciones y el <b>Historial de polígonos</b>.'),
            p('<b>Abrir proyecto</b> recupera las imágenes y abre <b>Reclasificación</b> si guardaste la revisión. También admite <b>.hidrosat</b>, ZIP y <b>revision.json</b>. En proyectos antiguos se conservan los píxeles corregidos. Solo aparecen contornos si se guardaron sus vértices.'),
            p('Guarda antes de descargar otras fechas con <b>Cargar en QGIS</b>. Se retiran los grupos del mismo producto y se borran las descargas sin uso.'),
        ]),
        ('Cómo interpretar las imágenes', [
            p('En <b>Forestal</b>, las cinco primeras opciones proceden de Sentinel-2, misión del programa Copernicus de la UE operada por la ESA. Su sensor óptico MSI mide la luz solar reflejada. HidroCAUMAX usa reflectancia de superficie (nivel 2A).'),
            table((128, 87, 267),
                  ('Producto', 'Píxel', 'Qué puedes observar'),
                  ('Color natural', '10 m', 'Rojo, verde y azul (B04, B03 y B02). Identifica masas forestales, caminos, claros y sombras.'),
                  ('NDVI', '10 m', 'Compara infrarrojo cercano y rojo para seguir el verdor. NDVI = (B08 − B04) / (B08 + B04).'),
                  ('NDMI, NBR y BSI', '20 m', 'Usan infrarrojo de onda corta. Indican humedad de la vegetación, áreas quemadas y suelo expuesto, respectivamente.'),
                  ('Sentinel-1 SSM', '1 km', 'El radar de banda C atraviesa las nubes y estima la saturación superficial del suelo. Del 35 % al 50 % hay 15 puntos de aumento.')),
            p('En Sentinel-2, <b>Nubes máx.</b> filtra la tesela completa. <b>Excluir nubes y sombras</b> omite nubes, cirros y sombras según la máscara SCL. Para SSM usa un token de Copernicus Data Space o los GeoTIFF originales.'),
            h('Productos meteorológicos'),
            p('<b>NASA GIBS</b> ofrece imágenes en color de temperatura, nubes, nieve y tasa de lluvia. Consulta la leyenda de cada capa. Los radares terrestres de <b>AEMET</b> muestran reflectividad en dBZ o lluvia acumulada en 1 o 6 h en una malla de salida de 400 m.'),
            p('<b>Meteosat H40B</b> de EUMETSAT estima la intensidad cada 10 min si hay datos. El detalle es de 2 km en el nadir y más grueso en España. Una tasa de 12 mm/h daría 2 mm en 10 min solo si se mantuviera constante. Comprueba las horas UTC.'),
            h('Compara solo las zonas con datos válidos'),
            p('Activa <b>Ampliar visor</b>. Arrastra la línea de <b>Cortina</b> o elige <b>Lado a lado</b>. Usa la rueda para acercarte. <b>Diferencia</b> muestra B − A.'),
            p('<b>dNBR = NBR anterior − NBR posterior</b>, aunque inviertas A y B. Si pasa de 0,62 a 0,18, da +0,44. Una cosecha o un cambio estacional pueden reducir el NBR.'),
            p('Elige <b>Cuenca</b>, <b>Solo buffer</b> o <b>Cuenca y buffer</b>. <b>Tolerancia ±</b> indica qué cambio consideras estable. <b>Exportar CSV</b> guarda las estadísticas por zona.'),
            p('Pulsa <b>Explicación detallada</b> para interpretar el producto. <b>Lluvia previa · NASA POWER</b> aporta el contexto regional de los 7 y 30 días UTC anteriores.'),
        ]),
        ('Lluvia radar y secuencias de Satélite', [
            p('En <b>Satélite → Lluvia radar</b>, elige la divisoria y el producto. Cada opción muestra el logotipo de la institución, un icono de la magnitud, la malla, el intervalo y la unidad. Las horas de radar son UTC.'),
            table((122, 360),
                  ('Fuente', 'Productos y acceso'),
                  ('AEMET', 'PPI en dBZ cada 10 min. Acumulados de 1 y 6 h en mm por intervalos de color. La malla publicada tiene 0,005°; Píxel controla la salida.'),
                  ('OPERA', 'Malla de 2 km. Intensidad instantánea en mm/h cada 15 min y precipitación de la hora anterior en mm. Hay archivo histórico.'),
                  ('EURADCLIM', 'Malla de 2 km y acumulados de 1 y 24 h en mm, ajustados con pluviómetros. Pulsa Descargar en CDS y después Importar ráster CDS. Selecciona el HDF5 ODIM de la hora elegida o un GeoTIFF numérico convertido a mm.')),

            p('Los acumulados horarios de OPERA publicados cada 15 min comparten parte de la lluvia. Para obtener un total horario, utiliza ventanas consecutivas sin solapamiento. Las tasas instantáneas solo permiten aproximar la lámina del intervalo.'),
            h('Prepara y reproduce la colección'),
            p('Pulsa <b>Línea temporal</b> y selecciona horas UTC. Azul indica señal sobre la cuenca, verde ausencia de detección con cobertura completa y gris falta de datos concluyentes. Pulsa una observación para ver su imagen. En PPI se indica eco de radar.'),
            p('Elige el intervalo de búsqueda. Para un periodo continuo, desmarca <b>Buscar alrededor de cada fecha</b>. Pulsa <b>Secuencia → Preparar con las fechas disponibles</b> y selecciona de 3 a 120 imágenes. Puedes seleccionar varias con Ctrl o Mayús.'),
            p('Mueve el cursor temporal o pulsa <b>Reproducir</b>. Elige el tramo, la velocidad, el sentido y el bucle. La gráfica sincronizada muestra la media de la cuenca para cada fecha, junto con el rango cuando los datos solo permiten acotarla. Los huecos quedan registrados.'),
            h('Conserva la colección y exporta el vídeo'),
            p('La carpeta contiene los GeoTIFF, los fotogramas, <b>Medias_cuenca.csv</b> y <b>secuencia.json</b>. Usa <b>Secuencia → Abrir secuencia guardada</b> para reproducirla otra vez. Con <b>Guardar MP4</b> puedes elegir título, resolución, fotogramas por segundo y si se incluyen fecha, valores y gráfica. La exportación requiere FFmpeg con H.264.'),
            h('Interpretación asistida por IA'),
            p('Pulsa <b>Interpretar con IA</b> para obtener la lectura hasta la imagen en pantalla y un resumen global. Se envían las medias, los intervalos, la cobertura y las unidades. Las imágenes y la geometría se quedan en QGIS. Revisa el texto con la gráfica. El servicio de IA es externo y su respuesta depende de la conexión y de la disponibilidad.'),
        ]),
        ('Combinar lluvia de AEMET y OPERA', [
            p('En <b>Satélite → Lluvia radar</b>, elige <b>AEMET · Reflectividad PPI</b>. Crea una secuencia con los escaneos de diez minutos. Para una media hora que comienza a las 16:00 UTC, selecciona las tomas de las 16:10, 16:20 y 16:30. Conserva margen alrededor de la cuenca para cubrir las celdas completas de OPERA.'),
            p('En la secuencia pulsa <b>Combinar AEMET + OPERA</b>. HidroCAUMAX busca automáticamente las tomas <b>RATE</b> de OPERA en su malla nativa. Selecciona la malla fina y el intervalo de salida. La malla de salida queda anidada dentro de las celdas de 2 km. Las horas UTC se interpretan como fin de intervalo.'),
            table((122, 360),
                  ('Salida', 'Cómo se conserva la lluvia'),
                  ('10 minutos', 'Se suman las dos láminas de OPERA de cada media hora. Se reparte el total espacial y temporalmente usando las tres tomas de AEMET. La media de los píxeles finos acumulados recupera el total de OPERA de cada celda.'),
                  ('15 minutos', 'Cada toma de OPERA mantiene su lámina. El patrón AEMET se pondera por los minutos que cada barrido aporta al cuarto de hora. El barrido central contribuye cinco minutos a cada cuarto de hora.')),
            h('Cobertura y discrepancias'),
            p('La relación Z–R convierte el punto medio de cada clase AEMET en un peso. La clase superior usa su límite inferior. Un eco ausente en la zona cubierta equivale a peso cero. Si OPERA indica lluvia y falta un patrón completo de AEMET, la celda se deja sin dato. Puedes elegir un reparto uniforme y consultar sus recuentos en <b>Control_combinacion.json</b>. El archivo también identifica discrepancias entre eco AEMET y cero de OPERA.'),
            p('La opción <b>Usar 0 mm para sin detección de OPERA</b> solo se aplica cuando el archivo distingue ese código del de falta de datos. Se conserva la ausencia de cobertura. El ajuste no añade una medición independiente en cada píxel fino.'),
            h('Revisa la secuencia y exporta'),
            p('La salida se abre como <b>Secuencia</b>, con GeoTIFF en mm por intervalo, gráfica y CSV de la cuenca. Usa <b>Exportar HEC-DSS</b> para la entrada de lluvia distribuida de ModClark. La exportación adjunta el informe de la combinación.'),
        ]),
        ('Precipitación HEC-DSS para ModClark', [
            p('Con una colección de lluvia abierta en <b>Satélite → Secuencia</b>, pulsa <b>Exportar HEC-DSS</b>. Elige las imágenes inicial y final, el intervalo de salida y la malla. El botón procesa la precipitación distribuida y verifica el archivo <b>DSS-7</b> después de escribirlo.'),
            h('Define el episodio y la malla'),
            p('Elige si conservas la proyección de la secuencia, la malla <b>SHG</b> o la alineación con un <b>GeoTIFF del modelo</b>. En las dos primeras puedes fijar el tamaño de celda. La última toma la proyección, el tamaño y el origen del ráster de referencia. Un tamaño menor conserva la distribución de origen sin aumentar el detalle meteorológico. Puedes incluir el buffer o limitar los datos a la cuenca.'),
            p('Usa el <b>paso de cálculo</b> igual al intervalo de lluvia o un divisor compatible. El archivo <b>.control</b> lleva el inicio, el fin y ese paso en UTC.'),
            h('Comprueba cómo se calcula la lámina'),
            table((122, 360),
                  ('Origen', 'Proceso para el DSS'),
                  ('OPERA y H40B', 'Las tasas en mm/h se multiplican por el intervalo en horas. Elige si la tasa representa el intervalo anterior o el posterior a la toma. Es una aproximación.'),
                  ('Acumulados', 'Se usan ventanas completas y consecutivas. Para acumular a paso mayor, se suman láminas de ventanas independientes. Se omiten las tomas intermedias que introducirían solapamiento.'),
                  ('AEMET', 'Se puede usar el límite inferior o el centro de las clases acotadas. Con PPI, revisa los coeficientes a y b de la relación Z = a · R elevado a b. Los resultados son estimaciones a partir de clases.')),
            p('Por defecto, la exportación se detiene si falta cobertura dentro de la cuenca. Puedes conservar <b>Sin datos</b> o decidir expresamente rellenar esas celdas con <b>0 mm</b>. El CSV informa qué cobertura se observó antes del relleno.'),
            h('Vincula la lluvia a HEC-HMS'),
            p('En el primer uso se prepara un motor DSS aislado. Puedes indicar un Python de 64 bits, 3.10–3.13, con pip si QGIS no lo detecta. El motor queda disponible para las siguientes exportaciones.'),
            p('La carpeta contiene el <b>DSS</b>, una definición <b>.grid</b>, un archivo <b>.control</b>, un <b>CSV</b> de cobertura y una guía con la ruta DSS. Selecciona la familia en <b>Grid Data Manager → Precipitation Grids</b> y el conjunto en <b>Gridded Precipitation</b>. Vincúlalo con tu modelo de cuenca ModClark. Las mallas de lluvia y modelo deben solaparse.'),
        ]),
        ('Incendios y P₀ supervisado', [
            p('En <b>Satélite</b>, elige la divisoria y, en <b>Forestal</b>, <b>Sentinel-2 · NBR · Áreas quemadas</b>.'),
            h('1. Compara dos fechas y abre la clasificación'),
            p('Con tomas de antes y después, pulsa <b>Descargar y comparar</b> y <b>Clasificar imágenes</b>. '
              'Se calculan el P₀ inicial y posincendio y cuatro clases con NBR, NDVI, NDMI y MIRBI. '
              'Se excluyen nubes, agua y sombras. La severidad dNBR se calcula aparte.'),
            h('2. Revisa las clases sobre el fondo en color natural'),
            p('En <b>Automática</b>, alterna A y B y ajusta la transparencia. Amplía con la rueda y desplázate '
              'con el botón central. <b>Ajustar imagen</b> restaura la vista.'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'supervision.png'), width=482, height=482*67/1110),
            table((96, 386),
                  ('Modo', 'Operación'),
                  ('Por clase', 'Asignar clase afecta a toda la clase, incluido el margen. Para aceptarla, elige la misma clase. Revertir restaura la original.'),
                  ('Por polígono', 'Marca al menos tres vértices. Quita el último con clic derecho o Retroceso. Esc borra solo el trazo actual. Confirmar conserva las clases, Asignar clase aplica la nueva y Revertir restaura la original.')),
            h('3. Confirma la revisión y guárdala'),
            p('En <b>Supervisada → Por polígono</b>, doble clic, clic en el punto inicial, <b>Intro</b> o cierre automático '
              'abren una ventana. Pulsa un botón (verde, amarillo, naranja o rojo) para aplicar la clase y '
              'añadir el polígono al historial. <b>Cancelar</b> permite seguir dibujando.'),
            p('También puedes elegir la clase en la leyenda y pulsar <b>Aplicar Re-clasificación</b>. '
              'Este botón confirma todos los píxeles pendientes, incluido el margen. '
              '<b>Estado de revisión</b> muestra los revisados. <b>Revertir todo</b> borra las correcciones tras pedir confirmación.'),
            p('Al aplicar el primer polígono, verás el <b>Historial de polígonos</b> a la derecha del mapa. '
              'Los contornos numerados siguen visibles al dibujar.'),
            p('Elige una fila para destacar el contorno en otro color. Pulsa el nuevo color o usa el desplegable '
              '<b>Nueva clase</b> y <b>Modificar clase</b>. <b>Revertir polígono</b> lo desactiva y <b>Recuperar polígono</b> '
              'lo reactiva. En los solapes prevalece el último polígono activo.'),
            p('Activa <b>Seguir borde</b>. Haz clic dentro de un polígono aplicado y luego fuera. El trazo empieza '
              'en el cruce de salida. Dibuja el exterior y pulsa dentro del mismo polígono. El borde entre '
              'ambos cortes cierra la figura. Previsualízala antes de aplicar.'),
            p('Puedes empezar y terminar sobre el borde. Dos clics copian el camino más corto con sus vértices. '
              'Para el largo, marca puntos intermedios. A mitad del dibujo, desactiva <b>Seguir borde</b> para '
              'trazar por puntos o a mano alzada. Pulsa <b>Guardar satélite</b>.'),
        ]),
        ('Comparar y aplicar el P₀ tras un incendio', [
            p('Solo <b>Probable</b> y <b>Altamente probable</b> pasan a zona quemada (33400), con 15, 8, 6 y 4 mm '
              'para A, B, C y D. El resto, incluso sin datos, conserva su uso.'),
            h('Comprueba con qué datos se ha calculado el P₀'),
            p('Sin cuenca abierta ni vinculada, Satélite usa el <b>MDT25 del IGN</b>, <b>CLC2000</b> y <b>HYSOGs</b> '
              'dentro de la divisoria. Si faltan datos, pulsa <b>Reintentar P₀</b>. Con <b>Vincular cuenca…</b> puedes '
              'elegir un <b>.hidrocuenca</b> de la misma divisoria con MDT y recorte CLC2000.'),
            p('Con cuenca abierta o vinculada se usan su MDT y sus grupos. Al cambiar clases se actualiza el P₀. '
              'Tras confirmar, pulsa <b>Generar capa P₀ supervisado</b> para comparar y guardar los dos GeoTIFF.'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'po-incendio.png'), width=478, height=478*558/940),
            p('<b>Ejemplo.</b> La media baja de 31,00 a 18,50 mm (B − A = −12,50 mm). Los dos rásteres '
              'cubren el 100 % de la cuenca, aunque solo se clasificó el 75 %.'),
            h('Activa el escenario en Análisis Cuenca'),
            p('La cuenca vinculada es de solo lectura. Abre la misma divisoria en <b>Análisis Cuenca</b>. '
              'Cuando se actualice la propuesta, pulsa <b>Aplicar P₀ supervisado</b> y confirma.'),
            p('Comprueba la media en <b>Umbral Po</b>. Guarda el <b>.hidrocuenca</b> para conservar el escenario. '
              '<b>Restaurar P₀ original</b> deshace el cambio en la cuenca.'),
            p('Pulsa <b>Guardar satélite</b> al terminar el cálculo para incluir ambos rásteres de P₀. '
              'Retoma la revisión en <b>Clasificar imágenes</b> y elige <b>Supervisada</b>.'),
        ]),
        ('Umbral P₀ y grupos hidrológicos', [
            p('En <b>Umbral Po</b> de IC-5.2 o SNCZI, comprueba la cobertura y la media en mm. '
              'Para cambiar el P₀ por celdas o polígonos, pulsa <b>Recortar</b> y <b>Editar</b> (pág. 52).'),
            table((155, 327),
                  ('Fuente de P₀', 'Qué conviene comprobar'),
                  ('MITECO · 500 m<br/>AdrLBallesteros · 100 m', 'Son rásteres de referencia. El tamaño de celda de la fuente y el del MDT pueden ser distintos.'),
                  ('HidroCAUMAX CLC', 'Combina usos CLC2000, suelo y pendiente. En Ajustar uso revisa el subtipo y el laboreo.'),
                  ('HidroCAUMAX SIOSE-AR', 'Pondera las cubiertas por superficie. Consulta en el anejo las equivalencias provisionales con CLC y SNCZI.')),
            h('Cómo elegir entre IGME-Permeabilidad y HYSOGs'),
            p('Con CLC o SIOSE-AR, las casillas indican qué fuentes se calculan. En una consulta nueva se marcan ambas y <b>Aplicar</b> selecciona <b>IGME-Permeabilidad</b>.'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'po-aplicar-igme.png'), width=450, height=450*63/642, hAlign='LEFT'),
            p('Para usar <b>HYSOGs</b>, elígelo en <b>Aplicar</b>. Si dejas una sola fuente, se aplica directamente. Al reactivar las dos vuelve a proponerse IGME. Al abrir un proyecto se respeta la selección guardada.'),
            p('<b>IGME</b> estima el grupo a partir de la permeabilidad del sustrato a escala 1:200.000. La malla de 50 m no aumenta el detalle del mapa. Contrasta el grupo con el suelo local.'),
            table((110, 211, 161),
                  ('Grupo', 'Permeabilidad IGME', 'Infiltración potencial'),
                  ('A', 'Muy alta o alta', 'Alta'),
                  ('B', 'Media', 'Moderada'),
                  ('C', 'Baja', 'Lenta'),
                  ('D', 'Muy baja', 'Muy lenta')),
            p('<b>HYSOGs</b> usa una malla de unos 250 m. Los grupos duales se tratan como D (sin drenaje artificial). <b>Po mayor</b>, <b>Po menor</b> y <b>Po media</b> combinan las dos medias de cuenca para el Método Racional. El ráster y la tabla mantienen el criterio de base.'),
            h('Cómo usar un ráster propio'),
            p('En <b>Capa externa (tif • EPSG25830)</b> elige un GeoTIFF de una banda en mm, sin rotación, norte arriba. La media por superficie incluye ceros y omite negativos y NoData. Si cancelas o falla la carga, se mantiene la selección.'),
        ]),
        ('SIOSE AR y cobertura del cálculo', [
            p('Selecciona <b>HidroCAUMAX SIOSE-AR</b> en <b>Umbral Po</b>. Cuando estén disponibles el MDT y los grupos de suelo, '
              'la aplicación consulta el inventario vectorial WFS de 2017. El cálculo carga un <b>GeoTIFF en milímetros</b> como '
              '<b>Umbral Po interno SIOSE-IGME</b> o <b>SIOSE-HYSOGs</b>. Pulsa <b>Editar</b> para cambiar sus celdas.'),
            h('Cómo seguir la descarga'),
            p('Los avisos en <b>rojo y negrita</b> indican tareas en curso. El programa descarga hasta tres teselas a la vez, '
              'adapta el tamaño de las peticiones y conserva los fragmentos verificados. Sitúa el puntero sobre el estado para consultar el detalle.'),
            p('Antes de completar la primera tesela, el contador muestra las páginas y los registros de recintos leídos. '
              'Un recinto puede aparecer en varias teselas. El porcentaje de teselas verificadas indica el avance de la descarga.'),
            table((150, 332),
                  ('Situación', 'Acción recomendada'),
                  ('Descarga interrumpida', 'Pulsa Reintentar P₀ para continuar desde los fragmentos completos. El tiempo depende de la respuesta del servidor y de la complejidad de las cubiertas.'),
                  ('Datos incompletos', 'En el menú Abrir WMS elige Reconsultar WFS sin caché para solicitar una copia nueva. Comprueba la cuenca y la franja solicitada.'),
                  ('Inventario provincial', 'En ese menú, elige Descargar GeoPackage oficial o Abrir GeoPackage SIOSE AR. Revisa la cobertura provincial y las equivalencias del inventario nativo.')),
            h('Cómo revisar un uso'),
            p('En <b>Ajustar uso</b> contrasta las hipótesis con la campaña de la imagen. Una declaración de regadío en SIGPAC '
              'por sí sola no acredita el riego efectivo. Para herbáceos 210, comprueba el cultivo, el riego y el posible barbecho. '
              'En frutales 231 y 232, justifica los cambios con una nota. El anejo recoge las 204 combinaciones de las 46 clases WFS.'),
            p('El cálculo pondera cada cubierta por su superficie. La pendiente del 3 % pertenece al tramo superior. '
              'R y N distinguen el laboreo a favor de la pendiente y según curvas de nivel. Revisa las hectáreas y el porcentaje '
              'con P₀ igual a cero en cada grupo y pendiente. Un cero válido es distinto de una celda sin datos.'),
            h('Qué hacer si quedan huecos'),
            p('El control de cobertura utiliza un umbral del 99 %. Pulsa <b>Ver celdas sin P₀</b> para localizar las causas. '
              'Si aparece <b>Autorizar media parcial</b>, comprueba el área válida. La autorización permite usar esa media en el '
              'Método Racional y en Clark. ModClark completa los huecos en la malla de cálculo por rondas con vecinas D8 válidas. Revisa la cobertura y las celdas completadas en el resumen.'),
        ]),
        ('Guardar y recuperar el trabajo', [
            p('Para continuar el análisis guarda el proyecto. Usa las exportaciones de punto o divisoria para compartir únicamente la geometría.'),
            table((138, 106, 238),
                  ('Dónde guardar', 'Archivo', 'Qué recuperas'),
                  ('Análisis Cuenca', '.hidrocuenca', 'Cuenca, datos de las pestañas, capas y aguacero sintético. Se conserva el episodio compatible, si existe.'),
                  ('Hidrograma ModClark', '.hidrocuenca', 'La misma cuenca y un episodio de Clark, ModClark o ambos, con su lluvia, ajustes y resultados disponibles.'),
                  ('Guardar satélite', '.hidrosatelite', 'Imágenes, fechas, ajustes y revisión de la clasificación en un archivo independiente.'),
                  ('Guardar punto', 'GeoPackage', 'Punto de estudio, coordenadas y sistema de referencia.'),
                  ('Guardar Divisoria', 'GeoPackage o Shapefile', 'Polígonos de la divisoria. Traslada juntos los archivos del Shapefile.')),
            h('Antes de abrir un proyecto'),
            p('Guarda tus cambios. <b>Abrir</b> en la barra general limpia las capas de HidroCAUMAX antes de pedir el <b>.hidrocuenca</b> o JSON, incluso si cancelas. Los archivos se conservan. Cada proyecto guarda la última malla. Usa nombres distintos para comparar resoluciones o episodios.'),
            h('Cómo recuperar una ventana minimizada en Windows'),
            p('Al minimizar la consulta o el análisis, arrastra la barra por el título. Usa la chincheta para fijarla o soltarla. Haz doble clic en el título para restaurar la ventana.'),
            h('Vista 3D y cálculo hidráulico'),
            p('Pulsa <b>2D</b> para ir a la planta y <b>3D</b> para volver al relieve. <b>Escala vertical</b> ofrece 1,5× y 2× junto a los demás factores. <b>Inicio</b> vuelve a 1×. Regenera los HTML antiguos.'),
            p('Antes de cambiar de cuenca guarda el episodio desde <b>Hidrograma ModClark</b>. Para <b>13. Hidráulica</b>, conserva el MDT del tramo, la red de drenaje, las condiciones de contorno y la entrada del modelo. El Método Racional usa Qp. Clark y ModClark transfieren Q(t).'),
            h('Cómo actualizar el complemento'),
            p('Guarda el proyecto y espera a que terminen las tareas. Pulsa <b>Actualizar</b>. Tras verificar e instalar la descarga, el complemento limpia las capas y vuelve a abrirse. Consulta la guía local en <b>Ayuda → Manual de Usuario</b>.'),
        ]),
    ]


def hydraulics_pages():
    return [
        ('13. Hidráulica · cuenca y tramo aguas abajo', [
            p('En <b>Análisis de cuenca → Módulos HidroCAUMAX → 13. Hidráulica</b>, usa el cierre activo, el MDT '
              'y la red D8 dentro de la divisoria. Indica el caudal o la cota del agua. Desde '
              '<b>Complementos → HidroCAUMAX → 13. Hidráulica…</b> también puedes <b>Abrir cuenca guardada…</b>.'),
            p('En el mismo complemento, el asistente de tramo aguas abajo parte del cierre y del caudal o '
              'hidrograma seleccionado. <b>Sección independiente</b> permite elegir los archivos por separado.'),
            h('1. Elige la entrada y comprueba el régimen de cálculo'),
            table((130, 352),
                  ('Entrada', 'Cálculo hidráulico'),
                  ('Método Racional<br/>Qp (m³/s)',
                   'El caudal punta se mantiene constante en el tiempo. El régimen permanente variado admite '
                   'flujo gradual y rápidamente variado, con resalto hidráulico cuando procede.'),
                  ('Clark o ModClark<br/>Q(t) (m³/s)',
                   'Se usa la serie completa del hidrograma. El modelo transitorio de Saint-Venant 1D '
                   'representa variaciones graduales y frentes rápidos. Parte de un lecho seco y utiliza '
                   'una salida abierta sin reentrada.')),
            h('2. Define el recorrido aguas abajo'),
            p('Comprueba el cierre y el sentido del flujo. Elige una red orientada de QGIS o genera la red '
              'con las direcciones D8. Indica la <b>longitud fluvial</b> en metros, medida a lo largo del cauce, '
              'o haz clic en el <b>punto final</b> aguas abajo. En una bifurcación, elige el brazo que quieres estudiar.'),
            h('3. Prepara el terreno y las secciones'),
            p('Indica el ancho transversal de las secciones y la separación entre ellas. Selecciona el MDT '
              'de 5 m del IGN o un MDT local con cobertura de ambas márgenes. Pulsa <b>Preparar tramo</b>. '
              'El asistente recorta una malla de 5 × 5 m y abre el módulo hidráulico con las secciones '
              'ordenadas en el sentido del flujo.'),
            h('4. Examina el perfil longitudinal y las secciones transversales'),
            p('En el visor temporal, avanza por el episodio y compara el caudal, la cota de la lámina de agua, '
              'la velocidad y el número de Froude entre secciones. Revisa el balance de volumen.'),
            p('Pulsa <b>Animar en QGIS</b> para sincronizar el mapa con los perfiles del régimen transitorio. '
              'Observa el avance del agua y la anchura mojada. La malla de 5 m muestra la profundidad (m) y '
              'la velocidad media de sección interpolada (m/s). El mapa representa resultados del modelo 1D '
              'y no equivale a una simulación hidráulica bidimensional.'),
            p('<b>Antes de aplicar los resultados.</b> El MDT puede representar la superficie del agua '
              'y omitir la batimetría sumergida. Contrasta el lecho y las márgenes con secciones medidas. '
              'Verifica la rugosidad de Manning y comprueba que las condiciones iniciales y de contorno '
              'representan el tramo real.'),
        ]),
    ]
