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
            p('Con <b>Abrir proyecto</b> puedes elegir un <b>.hidrocuenca</b> con divisoria. Satélite usa una copia '
              'de esa cuenca sin cambiar la configuración de QGIS. Activa <b>Ver buffer en el mapa</b> para comprobar '
              'la franja exterior de 1 km. Escribe 0 en <b>Buffer</b> para recortar solo la cuenca.'),
            h('2. Busca las fechas disponibles'),
            p('En <b>Forestal</b> y <b>Meteorología</b>, el nombre termina con el píxel de partida, por ejemplo <b>Sentinel-2 · Color natural · 10×10m</b>. Elige la malla de salida en <b>Píxel</b>. La búsqueda es automática. Cambia de mes y año en la cabecera del calendario y comprueba las fechas de A y B.'),
            table((139, 343),
                  ('Objetivo', 'Cómo elegir las tomas'),
                  ('Una imagen', 'Pon el mismo día en Desde (A) y Hasta (B) o desmarca Comparar. Selecciona A y pulsa Descargar imagen.'),
                  ('Dos imágenes', 'Indica días distintos. Con Comparar marcado, elige dos tomas diferentes y pulsa Descargar y comparar.'),
                  ('Fechas alejadas', 'Deja activado Buscar alrededor de cada fecha. El margen inicial de ±10 días se aplica a cada fecha por separado.')),
            p('Usa margen 0 para un día exacto. Para un intervalo continuo, '
              'desmarca <b>Buscar alrededor de cada fecha</b>.'),
            h('3. Guarda las imágenes para volver a abrirlas'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'satelite-archivos.png'), width=441, height=441*30/579, hAlign='LEFT'),
            p('<b>Guardar satélite</b> reúne en un <b>.hidrosatelite</b> la divisoria, fechas, imágenes, ajustes y estadísticas. Tras supervisar, guarda en el mismo archivo para añadir la revisión.'),
            p('En la cabecera, <b>Abrir proyecto</b> (<b>Abrir</b> en la captura) recupera las imágenes y abre <b>Reclasificación</b> si guardaste la revisión. Admite también <b>.hidrosat</b>, ZIP y <b>revision.json</b>.'),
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
            p('Las nubes ocultan el terreno en Sentinel-2. <b>Nubes máx.</b> filtra la tesela completa. <b>Excluir nubes y sombras</b> omite los píxeles que la máscara SCL identifica como nube, cirro o sombra de nube. Para SSM usa un token de Copernicus Data Space o los GeoTIFF originales.'),
            h('Productos meteorológicos'),
            p('<b>NASA GIBS</b> ofrece imágenes en color de temperatura, nubes, nieve y tasa de lluvia. Consulta la leyenda de cada capa. Los radares terrestres de <b>AEMET</b> muestran reflectividad en dBZ o lluvia acumulada en 1 o 6 h en una malla de salida de 400 m.'),
            p('<b>Meteosat H40B</b> de EUMETSAT estima la intensidad cada 10 min si hay datos. El detalle es de 2 km en el nadir y más grueso en España. Una tasa de 12 mm/h daría 2 mm en 10 min solo si se mantuviera constante. Comprueba las horas UTC.'),
            h('Compara solo las zonas con datos válidos'),
            p('Activa <b>Ampliar visor</b>. Arrastra la línea de <b>Cortina</b> o elige <b>Lado a lado</b>. Usa la rueda para acercarte. <b>Diferencia</b> muestra B − A. El dNBR sigue el orden de la página siguiente.'),
            p('Elige <b>Cuenca</b>, <b>Solo buffer</b> o <b>Cuenca y buffer</b>. <b>Tolerancia ±</b> indica qué cambio consideras estable. <b>Exportar CSV</b> guarda las estadísticas por zona.'),
            p('Pulsa <b>Explicación detallada</b> para interpretar el producto. <b>Lluvia previa · NASA POWER</b> aporta el contexto regional de los 7 y 30 días UTC anteriores.'),
        ]),
        ('Incendios y P₀ supervisado', [
            p('En <b>Satélite</b>, selecciona la divisoria, el ámbito <b>Forestal</b> y el producto '
              '<b>Sentinel-2 · NBR · Áreas quemadas</b>. Puedes empezar sin tener una cuenca abierta.'),
            h('1. Compara dos fechas y abre la clasificación'),
            p('Elige una toma anterior y otra posterior al incendio. Pulsa <b>Descargar y comparar</b>. '
              'Revisa la cobertura común. <b>Clasificar imágenes</b> abre la propuesta automática e inicia el '
              'cálculo de P₀ inicial y posincendio.'),
            p('<b>dNBR = NBR anterior − NBR posterior.</b> Si el NBR baja de 0,62 a 0,18, el dNBR es +0,44. '
              'El orden cronológico se mantiene aunque intercambies A y B. Una cosecha o el cambio estacional '
              'también pueden explicar un descenso.'),
            p('La clasificación combina NBR, NDVI, NDMI y MIRBI y excluye nubes, agua y sombras. Las cuatro clases '
              'expresan indicios espectrales. La severidad dNBR se calcula aparte.'),
            h('2. Revisa las clases sobre el fondo en color natural'),
            p('En <b>Automática</b> revisa el mapa. Alterna A y B y ajusta la transparencia. '
              'Pasa a <b>Supervisada</b> para confirmar o corregir las clases.'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'supervision.png'), width=482, height=482*67/1110),
            table((122, 360),
                  ('Modo', 'Operación'),
                  ('Por clase', 'Con Asignar clase elige la clase actual y la nueva. La operación alcanza toda la clase, incluido el margen. Revertir recupera la propuesta original.'),
                  ('Por polígono', 'Marca al menos tres vértices. Selecciona Confirmar o Revertir para actuar sobre los píxeles de la zona delimitada.'),
                  ('Sin correcciones', 'En Por clase, elige Asignar clase e indica la misma clase de origen y destino para conservar las clases actuales.')),
            p('Usa la rueda para ampliar y el botón central para desplazarte. <b>Ajustar imagen</b> recupera la vista. '
              '<b>Estado de revisión</b> muestra los píxeles revisados.'),
            h('3. Confirma la revisión y guárdala'),
            p('<b>Aplicar Re-clasificación</b> ejecuta la operación y confirma <b>todos</b> los píxeles pendientes, '
              'incluido el margen. Si cambian las clases, se actualiza la propuesta de P₀. '
              '<b>Revertir todo</b> descarta las correcciones tras pedir confirmación.'),
            p('<b>Guardar satélite</b> conserva la propuesta original, las correcciones y el perímetro. Para incluir ambos rásteres de P₀, guarda cuando termine el cálculo. Si cierras la revisión, pulsa <b>Clasificar imágenes</b> y elige <b>Supervisada</b> para retomarla.'),
        ]),
        ('Comparar y aplicar el P₀ tras un incendio', [
            p('Solo las clases <b>Probable</b> y <b>Altamente probable</b> pasan a zona quemada (33400). '
              'Se asignan 15, 8, 6 y 4 mm a los grupos A, B, C y D. El resto de la cuenca conserva el uso inicial, '
              'incluidas las zonas sin datos.'),
            h('Comprueba con qué datos se ha calculado el P₀'),
            p('Sin cuenca abierta ni vinculada, Satélite usa el <b>MDT25 del IGN</b>, <b>CLC2000</b> y <b>HYSOGs</b> '
              'dentro de la divisoria. Si faltan datos, pulsa <b>Reintentar P₀</b>. Con <b>Vincular cuenca…</b> puedes '
              'elegir un <b>.hidrocuenca</b> de la misma divisoria con MDT y recorte CLC2000.'),
            p('Con la cuenca abierta o vinculada se usan su MDT y su selección de grupos. Tras confirmar la revisión, '
              'pulsa <b>Generar capa P₀ supervisado</b> para comparar los dos mapas y guardar cada GeoTIFF.'),
            Image(str(Path(__file__).parent / 'manual_assets' / 'po-incendio.png'), width=478, height=478*558/940),
            p('<b>Ejemplo.</b> La media baja de 31,00 a 18,50 mm (B − A = −12,50 mm). Los dos rásteres '
              'cubren el 100 % de la cuenca, aunque solo se clasificó el 75 %.'),
            h('Activa el escenario en Análisis Cuenca'),
            p('La vinculación es de solo lectura. Para cambiar el P₀, abre <b>Análisis Cuenca</b> con la misma '
              'divisoria. Espera a que se actualice la propuesta, pulsa <b>Aplicar P₀ supervisado</b> y confirma.'),
            p('Comprueba la nueva media en <b>Umbral Po</b>. Guarda el <b>.hidrocuenca</b> para conservar el escenario '
              'y usa <b>Guardar satélite</b> para conservar la revisión. Para deshacer el cambio en la cuenca, pulsa '
              '<b>Restaurar P₀ original</b>.'),
        ]),
        ('Umbral P₀ y grupos hidrológicos', [
            p('En <b>Umbral Po</b> de IC-5.2 o SNCZI, comprueba la cobertura y la media en mm.'),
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
              'la aplicación consulta las cubiertas de 2017 mediante el servicio vectorial WFS del IGN.'),
            h('Cómo seguir la descarga'),
            p('Los avisos en <b>rojo y negrita</b> indican tareas en curso. El programa descarga hasta tres teselas a la vez, '
              'adapta el tamaño de las peticiones y conserva los fragmentos verificados. Sitúa el puntero sobre el estado para consultar el detalle.'),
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
            p('En vistas nuevas, <b>Inicio</b> restablece la escala vertical real (1×). Para actualizar un HTML antiguo, genera la vista de nuevo.'),
            p('Antes de cambiar de cuenca guarda el episodio desde <b>Hidrograma ModClark</b>. Para <b>13. Hidráulica</b>, conserva el MDT del tramo, la red de drenaje, las condiciones de contorno y la entrada del modelo. El Método Racional usa Qp. Clark y ModClark transfieren Q(t).'),
            h('Cómo actualizar el complemento'),
            p('Guarda el proyecto y espera a que terminen las tareas. Pulsa <b>Actualizar</b>. Tras verificar e instalar la descarga, el complemento limpia las capas y vuelve a abrirse. Consulta la guía local en <b>Ayuda → Manual de Usuario</b>.'),
        ]),
    ]


def hydraulics_pages():
    return [
        ('13. Hidráulica · tramo aguas abajo', [
            p('En QGIS abre <b>Complementos → HidroCAUMAX → 13. Hidráulica…</b>. El asistente parte del cierre '
              'y del cálculo seleccionado. Para trabajar directamente en el diálogo de la UVa, '
              'elige <b>Sección independiente</b>.'),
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
