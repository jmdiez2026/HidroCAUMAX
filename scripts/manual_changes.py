"""Guía operativa de Satélite, P₀, SIOSE AR y proyectos de HidroCAUMAX."""
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, Table, TableStyle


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
            p('Abre <b>Satélite</b> en la barra de HidroCAUMAX, a la derecha de <b>Hidrograma ModClark</b>. '
              'Puedes consultar una sola imagen o comparar dos observaciones sobre la misma divisoria.'),
            h('1. Delimita el área que quieres estudiar'),
            p('Comprueba la capa seleccionada en <b>Divisoria</b>. Si falta, el programa intenta delimitar la cuenca '
              'con el MDT y las direcciones de CAUMAX de 500 × 500 m. Si te pide un cierre, márcalo en el mapa o pulsa Esc para cancelar.'),
            p('El <b>Buffer</b> añade una franja exterior de 1 km por defecto. Escribe 0 para recortar solo la cuenca. '
              'Activa <b>Ver buffer en el mapa</b> para comprobar el alcance antes de descargar.'),
            h('2. Elige el producto y las observaciones'),
            p('En <b>Ámbito</b>, elige <b>Forestal</b> o <b>Meteorología</b>. Selecciona el producto y el tamaño de píxel. '
              'Al cambiar las fechas, el área o los filtros, el programa vuelve a buscar imágenes disponibles.'),
            table((139, 343),
                  ('Objetivo', 'Cómo configurar las fechas'),
                  ('Una imagen', 'Indica el mismo día en A y B o desmarca Comparar. Elige una toma en Escenario A y pulsa Descargar imagen.'),
                  ('Dos imágenes', 'Indica días distintos, marca Comparar y revisa las fechas reales de A y B. Pulsa Descargar y comparar.'),
                  ('Años diferentes', 'Activa Buscar alrededor de cada fecha. Ajusta el margen de días de las dos ventanas de búsqueda.')),
            p('Con Sentinel-2, <b>Nubes máx.</b> filtra teselas completas. Una tesela con poca nubosidad puede tener '
              'nubes justo sobre el cierre. Activa <b>Excluir nubes y sombras</b> y comprueba la cobertura en la cuenca.'),
            h('3. Conserva los archivos que necesites'),
            p('Selecciona la <b>Carpeta</b> de salida. <b>Abrir carpeta</b> da acceso a los GeoTIFF. '
              'Si no hay imágenes, amplía el intervalo o revisa el filtro de nubes.'),
            p('<b>Antes de activar Cargar en QGIS</b>, copia las descargas anteriores que quieras conservar. '
              'Al cargar fechas nuevas del mismo producto, el programa retira los grupos previos y borra sus descargas. '
              'Conserva las exportaciones y los archivos en uso.'),
        ]),
        ('Cómo interpretar las imágenes', [
            p('Comprueba el producto, la fecha y las unidades. Un píxel de salida más pequeño facilita la superposición '
              'con otras capas, pero conserva el límite de detalle de la observación original.'),
            table((124, 96, 262),
                  ('Producto', 'Detalle', 'Lectura en el visor'),
                  ('Sentinel-2', '10 m', 'El color natural muestra la escena. El NDVI refleja la actividad de la vegetación.'),
                  ('Sentinel-2', '20 m', 'El NDMI indica humedad de la vegetación. El NBR ayuda a detectar zonas quemadas y el BSI, suelo expuesto.'),
                  ('Sentinel-1 SSM', '1 km', 'Saturación superficial del suelo en %. Si pasa del 35 % al 50 %, aumenta 15 puntos porcentuales.'),
                  ('Meteosat H40B', '2 km en el nadir', 'Intensidad instantánea en mm/h. Puede haber datos cada 10 min. En España el detalle es menor.'),
                  ('Radar AEMET', 'Salida a 400 m', 'Reflectividad en dBZ o lluvia acumulada en 1 o 6 h. Los colores indican intervalos de la leyenda.'),
                  ('NASA GIBS', 'Según capa', 'Imágenes en color de temperatura, nubes, nieve y tasa de lluvia. Interpreta cada producto con su leyenda.')),
            p('Para descargar <b>SSM</b>, usa una cuenta de Copernicus Data Space o selecciona los GeoTIFF originales. '
              'Al comparar con un pluviómetro, comprueba que las dos series utilizan el mismo horario.'),
            p('En H40B, una tasa de <b>12 mm/h</b> equivaldría a <b>2 mm</b> en 10 minutos si se mantuviera constante. '
              'Una imagen aislada solo describe el instante de observación.'),
            h('Compara solo las zonas con datos válidos'),
            p('Arrastra la línea de <b>Cortina</b> o selecciona <b>Lado a lado</b>. Usa la rueda para ampliar. '
              'En <b>Diferencia</b> el cambio habitual es B − A. El dNBR sigue otra convención, descrita en la página siguiente.'),
            p('Para los índices, elige <b>Cuenca</b>, <b>Solo buffer</b> o <b>Cuenca y buffer</b> según disponibilidad. '
              '<b>Tolerancia ±</b> define el cambio que se considera estable. <b>Exportar CSV</b> guarda las estadísticas por zona.'),
            p('En <b>Explicación detallada</b> puedes consultar la interpretación. <b>Lluvia previa · NASA POWER</b> '
              'aporta el contexto regional de los 7 y 30 días UTC anteriores.'),
        ]),
        ('Incendios y P₀ supervisado', [
            p('Para estudiar un incendio, mantén abierta la consulta de cuenca y espera a que estén disponibles el MDT '
              'y el recorte CLC2000. Abre <b>Satélite</b> y selecciona la divisoria de esa misma consulta.'),
            h('1. Compara dos fechas de Sentinel-2'),
            p('En <b>Forestal</b> elige <b>NBR · Áreas quemadas</b>. Busca una imagen anterior y otra posterior al incendio. '
              'Activa <b>Excluir nubes y sombras</b> y revisa la cobertura común. El filtro de nubes se refiere a toda la tesela.'),
            p('<b>dNBR = NBR anterior − NBR posterior.</b> Si el índice baja de 0,62 a 0,18, el dNBR es +0,44. '
              'Intercambiar A y B conserva el signo cronológico. Un descenso también puede deberse a cosechas o cambios estacionales.'),
            h('2. Comprueba el perímetro y corrige la clasificación'),
            p('Pulsa <b>Clasificar / supervisar incendio</b> si la descarga permite calcular la propuesta automática. '
              'La clasificación combina NBR, NDVI, NDMI y MIRBI. Las clases expresan indicios espectrales y carecen de una probabilidad calibrada.'),
            table((128, 354),
                  ('Control', 'Uso durante la revisión'),
                  ('Escenario A o B', 'Activa el fondo en color natural. Ajusta Transparencia de clases para comprobar los límites sobre cada imagen.'),
                  ('Por Polígono', 'Marca los vértices, elige la acción y pulsa Aplicar polígono. Puedes confirmar, cambiar de clase, excluir o revertir.'),
                  ('Por Clase', 'Revisa la extensión antes de aplicar la acción a toda la clase. También incluye los píxeles de la franja exterior.')),
            h('3. Evalúa el cambio de umbral'),
            p('Pulsa <b>Recalcular alternativa</b> y <b>Mostrar perímetro en QGIS</b>. Solo «Probable» y «Altamente probable» '
              'se tratan como zonas quemadas. El perfil 33400 asigna 15, 8, 6 y 4 mm a los grupos A, B, C y D. '
              'Las zonas sin observación mantienen su uso anterior.'),
            p('Usa <b>Guardar nueva revisión</b> para continuar más tarde. Sin píxeles pendientes, '
              '<b>Aplicar P₀ supervisado</b> activa el escenario tras tu confirmación. En el cálculo interno puedes pulsar '
              '<b>Restaurar P₀ original</b>.'),
        ]),
        ('Umbral P₀ y grupos hidrológicos', [
            p('En <b>Umbral Po</b> de Análisis Cuenca, elige el ráster que vas a aplicar y comprueba la superficie con datos. '
              'El umbral P₀ se expresa en milímetros de precipitación.'),
            table((158, 324),
                  ('Fuente de P₀', 'Qué conviene comprobar'),
                  ('MITECO · 500 m<br/>AdrlBallesteros · 100 m', 'Son rásteres de referencia. El tamaño de celda del MDT aparece junto al de la fuente y puede ser diferente.'),
                  ('HidroCAUMAX CLC', 'El cálculo combina los usos CLC2000, el grupo hidrológico y la pendiente. Revisa el subtipo y el laboreo en Ajustar uso.'),
                  ('HidroCAUMAX SIOSE-AR', 'El cálculo utiliza superficies de las cubiertas y sus equivalencias CLC–SNCZI. Revisa las asignaciones provisionales en el anejo.')),
            h('Qué cambia al elegir el grupo de suelo'),
            p('En <b>Capa de Grupos Hidrológicos</b> marca una o ambas fuentes y selecciona el criterio en <b>Aplicar</b>. '
              'En una consulta nueva aparecen las dos marcadas con IGME como criterio inicial. Comprueba siempre la selección al abrir un proyecto anterior.'),
            p('<b>IGME-Permeabilidad</b> utiliza el mapa geológico de permeabilidad a escala 1:200.000. '
              'La indicación de 50 × 50 m en la interfaz no garantiza ese detalle en el terreno. Contrasta el grupo inferido del sustrato con el suelo local.'),
            table((106, 178, 198),
                  ('Grupo', 'Permeabilidad IGME', 'Infiltración potencial'),
                  ('A', 'Muy alta o alta', 'Alta'),
                  ('B', 'Media', 'Moderada'),
                  ('C', 'Baja', 'Lenta'),
                  ('D', 'Muy baja', 'Muy lenta')),
            p('<b>HYSOGs</b> clasifica el suelo en una malla de unos 250 m. El programa trata los grupos duales '
              'como D bajo la hipótesis de suelo sin drenaje artificial.'),
            p('Por ejemplo, busca el <b>viñedo 22100</b> en el anejo. Con suelo B, el umbral pasa de 34 mm por debajo '
              'del 3 % de pendiente a 28 mm a partir del 3 %. Con suelo C, esos valores son 19 y 15 mm.'),
            p('Con ambas fuentes, <b>Po mayor</b>, <b>Po menor</b> y <b>Po media</b> combinan únicamente los dos promedios '
              'de cuenca para el Método Racional. El ráster y la tabla conservan el criterio activo.'),
        ]),
        ('SIOSE AR y cobertura del cálculo', [
            p('Selecciona <b>HidroCAUMAX SIOSE-AR</b> en <b>Umbral Po</b>. Cuando estén disponibles el MDT y los grupos de suelo, '
              'la aplicación consulta las cubiertas de 2017 mediante el servicio vectorial WFS del IGN.'),
            h('Cómo seguir la descarga'),
            p('Los avisos en <b>rojo y negrita</b> indican tareas en curso. El programa descarga hasta tres teselas a la vez, '
              'consulta fuentes auxiliares en paralelo y conserva las partes verificadas. Sitúa el puntero sobre el estado para consultar el detalle.'),
            table((150, 332),
                  ('Situación', 'Acción recomendada'),
                  ('Descarga interrumpida', 'Pulsa Reintentar P₀ para continuar desde los fragmentos completos. El tiempo depende de la respuesta del servidor y de la complejidad de las cubiertas.'),
                  ('Datos incompletos', 'En el menú Abrir WMS elige Reconsultar WFS sin caché para solicitar una copia nueva. Comprueba la cuenca y la franja solicitada.'),
                  ('Inventario provincial', 'En ese menú, elige Descargar GeoPackage oficial o Abrir GeoPackage SIOSE AR. Revisa la cobertura provincial y las equivalencias del inventario nativo.')),
            h('Cómo revisar un uso'),
            p('Abre <b>Ajustar uso</b>. Contrasta la cubierta con una ortofoto o una inspección y documenta la alternativa. '
              'Por ejemplo, el atributo nativo 27 identifica una nave. Para distinguir una granja de una instalación industrial, '
              'verifica su actividad, la superficie sellada y el drenaje. La clase WFS por sí sola no recupera ese atributo.'),
            p('En una celda mixta se pondera cada uso por su superficie. La pendiente del 3 % pertenece al tramo superior. '
              'En los cultivos, R indica laboreo a favor de la pendiente y N, según las curvas de nivel.'),
            h('Qué hacer si quedan huecos'),
            p('El control de cobertura utiliza un umbral del 99 %. Pulsa <b>Ver celdas sin P₀</b> para localizar las causas. '
              'Si aparece <b>Autorizar media parcial</b>, comprueba el área válida. La autorización permite usar esa media en el '
              'Método Racional y en Clark. Los huecos del ráster de ModClark permanecen sin rellenar.'),
        ]),
        ('Guardar y recuperar el trabajo', [
            p('Elige el archivo según lo que quieras recuperar. En la ventana del <b>Método Racional</b>, '
              '<b>Guardar</b> ocupa el extremo izquierdo. <b>Guardar punto</b> aparece sobre <b>Guardar Divisoria</b>. '
              'Para recuperar un proyecto utiliza <b>Abrir</b> en la barra general de HidroCAUMAX.'),
            table((133, 119, 230),
                  ('Acción', 'Archivo', 'Qué conserva'),
                  ('Guardar punto', 'GeoPackage<br/>(.gpkg)', 'Punto de estudio con geometría, coordenadas X e Y y sistema de referencia (SRC). Elige un nombre nuevo.'),
                  ('Guardar Divisoria', 'GeoPackage o Shapefile', 'Polígonos de la divisoria. Si usas Shapefile, traslada juntos todos los archivos del mismo nombre.'),
                  ('Guardar', 'Proyecto<br/>(.hidrocuenca)', 'Aplicación, resultados y capas de cálculo para volver a abrir la cuenca.')),
            h('Antes de abrir un proyecto'),
            p('Guarda los cambios pendientes. <b>Abrir</b> limpia las capas de HidroCAUMAX antes de pedir el archivo, '
              'incluso si cancelas el selector. Los archivos se conservan. Elige un proyecto <b>.hidrocuenca</b> o un <b>JSON</b> compatible. '
              'Al abrirlo comprueba el cierre, la superficie, el MDT, la fuente de P₀ y el grupo de suelo.'),
            h('Vista 3D y datos del episodio'),
            p('En las vistas nuevas, <b>Inicio</b> restablece la escala vertical real (1×). Si abres un HTML antiguo, '
              'genera la vista de nuevo. Al comparar datos de satélite comprueba las fechas propias de cada sensor.'),
            h('Conservar los datos del cálculo hidráulico'),
            p('Antes de cambiar de cuenca guarda el episodio desde <b>Hidrograma ModClark</b>. Si has usado '
              'el asistente de <b>13. Hidráulica</b>, conserva también el MDT del tramo y la red de drenaje. '
              'Conserva las condiciones de contorno y la entrada del modelo. El Método Racional usa el caudal '
              'punta Qp. Clark y ModClark transfieren el hidrograma completo Q(t).'),
            h('Cómo actualizar el complemento'),
            p('Guarda el proyecto y espera a que terminen las tareas. Pulsa <b>Actualizar</b> en la barra general. '
              'Tras verificar e instalar la descarga, el complemento inicia la limpieza de capas y vuelve a abrir '
              'HidroCAUMAX. En <b>Ayuda → Manual de Usuario</b> encontrarás la guía local.'),
        ]),
    ]


def hydraulics_pages():
    return [
        ('13. Hidráulica · tramo aguas abajo', [
            p('Abre <b>13. Hidráulica</b>, a la derecha de <b>Satélite</b>. El asistente parte del punto de cierre '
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
