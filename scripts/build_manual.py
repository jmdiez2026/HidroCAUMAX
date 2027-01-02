"""Genera el manual integral de HidroCAUMAX y sus vistas para QGIS.

El PDF, el manifest pages.json y las imágenes page-NN.png proceden de una
misma generación; el manual_dialog.py de HidroCAUMAX verifica su SHA256.
"""
from contextlib import closing
from ctypes import byref, c_int, create_string_buffer
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.parse import urlsplit
from xml.sax.saxutils import escape
import ast, hashlib, json
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable, Image
import pypdfium2

from manual_changes import pages as application_pages, hydraulics_pages
from manual_clark import pages as hydrograph_pages
from manual_siose import pages as siose_pages

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'src' / 'caumax_consulta' / 'docs' / 'manual'
RAMP_SOURCE = ROOT / 'src' / 'caumax_consulta' / 'po_style.py'
MANUAL_BARS = {
    'Barra principal': 'barra-principal.png',
    '5. Guarda antes de cambiar de modo': 'barra-manual.png',
    'Las cinco pestañas de IC-5.2 Análisis Cuenca': 'analisis-manual.png',
}
FIGURES = ROOT / 'scripts' / 'manual_assets'
PUBLIC_VERSION = '1.0.5'
REVISION = '1.0.413'
REVIEW_DATE = '02/01/2027'
OUT.mkdir(parents=True, exist_ok=True)
FONT_OPTIONS = [
    (Path('C:/Windows/Fonts/arial.ttf'), Path('C:/Windows/Fonts/arialbd.ttf')),
    (Path('/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf'),
     Path('/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf')),
    (Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
     Path('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf')),
]
regular, bold = next(((a, b) for a, b in FONT_OPTIONS if a.exists() and b.exists()), (None, None))
if regular is None:
    raise SystemExit('Instala Arial o DejaVu Sans para generar el PDF de ayuda.')
pdfmetrics.registerFont(TTFont('HCM', str(regular)))
pdfmetrics.registerFont(TTFont('HCMbold', str(bold)))
pdfmetrics.registerFontFamily('HCM',normal='HCM',bold='HCMbold',italic='HCM',boldItalic='HCMbold')
BLUE = colors.HexColor('#006F9B')
NAVY = colors.HexColor('#123A54')
GREY = colors.HexColor('#556A7A')
styles = {
 'title': ParagraphStyle('title',fontName='HCMbold',fontSize=29,leading=37,textColor=NAVY,spaceAfter=12),
 'h1': ParagraphStyle('h1',fontName='HCMbold',fontSize=18,leading=24,textColor=NAVY,spaceAfter=18),
 'h2': ParagraphStyle('h2',fontName='HCMbold',fontSize=12,leading=17,textColor=BLUE,spaceBefore=12,spaceAfter=6),
 'body': ParagraphStyle('body',fontName='HCM',fontSize=11,leading=17,spaceAfter=9),
 'small': ParagraphStyle('small',fontName='HCM',fontSize=8,leading=12,spaceAfter=6,textColor=GREY),
 'table': ParagraphStyle('table',fontName='HCM',fontSize=8.2,leading=11.5),
 'index': ParagraphStyle('index',fontName='HCM',fontSize=10.4,leading=14,spaceAfter=2,textColor=NAVY),
}
# DejaVu Sans ocupa más ancho que Arial y Liberation Sans. El visor necesita
# una página exacta por capítulo también en los equipos que solo tienen DejaVu.
if regular.name == 'DejaVuSans.ttf':
    styles['body'].fontSize = 10
    styles['body'].leading = 15
    styles['h1'].fontSize = 17
    styles['h2'].fontSize = 11.5

# Títulos = páginas: el visor de ayuda muestra una miniatura por página.
CHAPTERS = [
 ('Introducción y alcance', [
   ('Objetivo', 'HidroCAUMAX amplía <b>CAUMAX 3.0</b> en QGIS. Permite delimitar una cuenca con un clic en el mapa, caracterizarla y calcular caudales e hidrogramas.'),
   ('Dos procesos hidrológicos', 'La <b>consulta de capas de caudales máximos</b> utiliza la cartografía oficial de caudales y sus periodos de retorno. El <b>Método Racional</b> determina el caudal de cálculo a partir de las variables del emplazamiento. Cada proyecto identifica el método y conserva sus resultados.'),
   ('Archivos', 'Los datos originales se conservan. Se generan aparte el MDT, las direcciones D8, la red y la divisoria. Consulta <b>Carpetas y organización de resultados</b> para localizar los proyectos y las exportaciones.'),
   ('Escoge el modo de trabajo', 'En el <b>modo normal</b> puedes marcar un cierre en la red o activar <b>Cuenca pequeña · MDT25</b> para delimitar la cuenca de un arroyo fuera de la red negra. Para introducir tus propios datos, pulsa <b>Modo Manual</b> bajo el logotipo GEA. Puedes calcular sin punto o consultar los datos de su entorno. Prueba el <b>Ejemplo con seis bloques de cinco minutos</b>.'),
   ('Pestañas de análisis', 'En cierre libre, IC-5.2 normal y manual, y SNCZI, <b>Agroclimático</b> está justo a la derecha de <b>Lluvias Máximas (Pd-T)</b>. En cierre libre también puedes abrir <b>Escorrentía SCS</b>.'),
 ]),
 ('Primeros pasos en QGIS', [
   ('Coordenadas y encuadre', 'QGIS conserva el encuadre y el SRC al pulsar una tabla, un gráfico o un resultado. Los cierres se transforman al SRC de cálculo, normalmente <b>EPSG:25830</b>. Para mover el mapa, usa la mano, el zoom, <b>Vista inicial</b> o <b>Buscar localidad</b>.'),
   ('Delimitar desde el terreno', 'Pulsa <b>Delineado Cuenca</b> en la barra para abrir el selector a la derecha. Localiza en el mapa el sector de estudio. En el <b>Paso 2</b>, pulsa <b>Con el ratón</b> para marcar la salida. <b>Esc</b> recupera la mano. Al terminar, <b>Análisis de cuenca</b> ocupa la posición del selector con el mismo ancho y se extiende hasta el límite del área útil.'),
   ('Analizar una consulta de caudales máximos', 'Carga la cartografía de CAUMAX. Abre <b>Consulta de capas de caudales máximos</b>, elige un período y sitúa el punto mediante sus coordenadas o sobre el mapa. Pulsa <b>Consultar</b> y abre <b>SNZI-Análisis Cuenca</b>. Allí puedes revisar el cierre, delinear y obtener los productos de cuenca.'),
   ('Analizar una aplicación IC-5.2', 'Abre <b>Qp · Método Racional → Método racional</b> y elige el periodo. Fuera de la red negra, marca <b>Cuenca pequeña · MDT25</b> (pág. 9). Pulsa <b>Seleccionar en mapa</b> y señala el cierre. El programa calcula las variables intermedias, aplica el corrector regional medio de P₀ y obtiene el caudal punta. Comprueba la divisoria en <b>IC-5.2 Análisis Cuenca</b>.'),
   ('Trabajar con las ventanas y el mapa', 'Las consultas de Máximos y Método racional se abren a la derecha de QGIS, a la altura del borde superior del mapa. La ventana de <b>Análisis Cuenca</b> se sitúa justo debajo del título de la consulta. Puedes moverla y cambiar su tamaño. Si minimizas una ventana, usa la chincheta para fijar su barra y haz doble clic en el título para restaurarla.'),
   ('Entregar o retomar un trabajo', 'Guarda el proyecto de análisis para conservar el estado y los resultados. Exporta las capas, los libros de Excel, el vídeo D8 o el informe que necesites. Usa <b>Abrir</b>, a la derecha de <b>HidroCAUMAX v.1.0</b>, para recuperar un proyecto.'),
 ]),
 ('Instalación y barra de herramientas', [
   ('1. Prepara el perfil', 'En QGIS 3.34 a 3.99 instala y activa <b>CAUMAX 3.0</b> e <b>HidroCAUMAX</b> en el mismo perfil. Si ya tienes CAUMAX, conserva tu copia.'),
   ('2. Instala los complementos', 'Si necesitas CAUMAX, descarga el <link href="https://ceh.cedex.es/caumax/caumax_v30.zip" color="#006F9B"><u>ZIP oficial del CEDEX</u></link>. Para HidroCAUMAX, usa el ZIP de la <link href="https://github.com/jmdiez2026/HidroCAUMAX/releases/latest" color="#006F9B"><u>última publicación</u></link>. En <b>Complementos → Administrar e instalar complementos → Instalar a partir de ZIP</b>, selecciona cada ZIP sin descomprimir. Comprueba la activación en <b>Instalados</b>.'),
   ('3. Carga la cartografía', 'Pulsa <b>HidroCAUMAX v.1.0</b> o <b>Capas</b> para cargar las capas oficiales y completar las referencias. De arriba abajo aparecen <b>HidroCAUMAX · Capas de referencia</b>, <b>CAUMAX_CAPAS</b> y <b>Google Terrain</b>. Las capas nuevas de CAUMAX quedan desmarcadas. Marca las que quieras ver dentro del grupo. Si falla Terrain, se activa <b>Relieve sombreado · Topónimos IGN</b>. QGIS usa <b>EPSG:25830</b> y conserva centro y escala. Sin vista previa, encuadra la Península y Baleares.'),
   ('Barra principal', 'Para un tramo fluvial abre <b>Complementos → HidroCAUMAX → 13. Hidráulica…</b>.'),
   ('Acciones de la barra', None),
 ], [
   ('Abrir', 'Limpia el mapa sin borrar archivos. Ofrece ejemplos y «Abrir otro archivo…».'),
   ('Delineado Cuenca', 'Marca el cierre en QGIS. En Módulos HidroCAUMAX, Hidráulica aparece abajo.'),
   ('Satélite', 'Usa «Indicar con ratón (500x500m)» o «Abrir proyecto» sin abrir Análisis Cuenca.'),
   ('Qci-n · SNCZI', 'Abre la consulta de caudales máximos.'),
   ('Qp · Método Racional', 'Hasta 50 km², el menú destaca Usar cuenca delineada en verde claro. El cálculo de CAUMAX exige menos de 50 km².'),
   ('Hidrograma ModClark', 'Abre una cuenca, elige lluvia sintética o manual y guarda el episodio de Clark, ModClark o ambos en el mismo archivo .hidrocuenca.'),
   ('Limpiar','Conserva los dos grupos de inicio y el fondo activo, sea Google Terrain o el relieve del IGN. Pide confirmación para retirar las demás capas y borrar sus archivos locales.'),
   ('Actualizar','Comprueba si hay una versión compatible y permite instalarla.'),
   ('Ayuda','Abre el manual sin conexión o consulta Acerca de HidroCAUMAX.'),
   ('Buscar localidad','Localiza el municipio en el mapa.'),
 ]),
 ('Carpetas y organización de resultados', [
   ('Raíz de resultados', 'En Windows las salidas se organizan normalmente bajo <b>C:\\HidroCAUMAX</b>. El perfil <b>HidroCAUMAX-Suelos</b> guarda sus resultados dentro de su propio perfil para separarlos de los de la instalación habitual. En otros sistemas, la carpeta de resultados es <b>HidroCAUMAX</b> dentro del perfil activo de QGIS.'),
   ('Directorios funcionales', None),
   ('Migración de aplicaciones', 'La carpeta antigua <b>Proyectos</b> pasa a llamarse <b>IC-5.2 Aplicaciones</b>. Los archivos anteriores no deben perderse ni sobrescribirse: ante nombres idénticos con contenido diferente se detiene la migración y se informa del conflicto.'),
   ('Conservación', 'Cerrar el diálogo conserva los archivos exportados. Para recuperar los resultados y controles de una consulta de HidroCAUMAX, abre su archivo <b>.hidrocuenca</b>. También puedes conservar las capas de tu proyecto mediante el guardado habitual de QGIS.'),
 ], [
   ('ConsultaMapasMaximos','Consultas SNCZI completas en .hidrocuenca.'),
   ('IC-5.2 Aplicaciones','Aplicaciones de Método Racional completas en .hidrocuenca.'),
   ('PoRecortes','Ráster de umbral P₀ recortado en GeoTIFF.'),
   ('PdRecortes','Ráster Pd-T recortado en GeoTIFF.'),
   ('Factor R_Recortes','Recortes, copias editadas y destino propuesto de exportación del factor R en GeoTIFF.'),
   ('SuelosRecortes / ExportacionesSuelos','Copias de trabajo HYSOGs y carpeta propuesta para exportar sus GeoTIFF.'),
   ('Agroclimatologia_Recortes','Recortes agroclimáticos en GeoTIFF y estilos QML.'),
   ('Hidrogeologia_Recortes','Recortes vectoriales de hidrogeología del IGME en GeoPackage.'),
   ('Morfologia_Drenaje','Rásteres de morfología guardados como GeoTIFF.'),
   ('ResolucionMejorada','Productos MDT, direcciones D8 y redes de drenaje generados.'),
   ('Capas_Generadas / Informes','Cierres, divisorias y documentos exportados.'),
 ]),
 ('Capas de referencia y cartografía', [
   ('Activación y leyendas', 'En <b>Complementos → HidroCAUMAX</b> pulsa <b>Cargar o retirar capas HidroCAUMAX</b>. A continuación, el grupo <b>HidroCAUMAX · Capas de referencia</b> aparece marcado y plegado. Pulsa la flecha para desplegarlo. El grupo permanece abierto aunque sigan llegando capas. Plegarlo conserva la visibilidad de las capas que hayas activado. Activa <b>HYSOGs250m · Grupos hidrológicos</b> en el árbol para ver su leyenda. El GeoTIFF de España se incluye en el complemento y puede consultarse sin conexión. La imagen de satélite se sitúa fuera del grupo de referencias.'),
   ('Consultar una capa sin hacer clic', 'Deja el puntero quieto <b>un segundo</b> sobre una celda ráster o una entidad vectorial de HidroCAUMAX. El aviso muestra el nombre de la capa y el valor o los atributos del elemento. Si coinciden varias capas visibles, selecciona en el panel de QGIS la que quieras consultar. Si no hay datos en ella, se busca en las demás por orden de dibujo. Los fondos cartográficos que solo sirven imágenes quedan fuera de esta consulta.'),
   ('Catálogo', 'Incluye estaciones de precipitación AEMET, extensión de zonas inundables y peligrosidad SNCZI, Google Satellite y Terrain, cuencas, subcuencas y ríos Pfafstetter del MITECO, caracterización agroclimática, IGME, Corine Land Cover, HYSOGs250m y los rásteres locales P₀ España (CLC2000) de <b>100 m</b> de AdrLBallesteros y <b>500 m</b> de MITECO/CEDEX. La última referencia es <b>Factor R · Erosividad de la lluvia · INES</b>, un ráster numérico oficial con la rampa <b>cpt-city ncl/precip2_17lev</b>. Cada recurso tiene una fuente, escala, fecha y cobertura propias.'),
   ('Comportamiento WMS/XYZ', 'Las capas de servicios remotos solicitan imágenes de la zona y escala visibles cuando están activadas. Si una referencia aparece vacía, comprueba la conexión, cobertura del servicio, escala y visibilidad en el árbol de QGIS.'),
   ('Redes de referencia', 'La <b>red superior a 50 km²</b> se muestra en violeta/rosa intenso. La red de cuencas menores de 50 km² conserva su tratamiento independiente. No deben confundirse sus geometrías al establecer el cierre o al generar capas D8.'),
   ('No destrucción', 'Al retirar las referencias se conservan los archivos originales, los productos exportados y las capas ajenas que el usuario haya añadido por su cuenta.'),
 ]),
 ('Consulta SNCZI de caudales máximos', [
   ('Acceso', 'En CAUMAX selecciona <b>Mapa de caudales máximos → Consulta de capas de caudales máximos</b>. Este diálogo conserva la consulta nativa de CAUMAX, con coordenadas y periodos de retorno.'),
   ('Periodos', 'Los mapas de caudales máximos corresponden a <b>2, 5, 10, 25, 100 y 500 años</b>. En la ventana SNCZI se elige uno de estos mapas nativos. Las opciones de interpolación Q-T son herramientas diferentes y no sustituyen por sí mismas un mapa oficial. Verifica siempre el punto, su sistema de coordenadas y la capa oficial seleccionada.'),
   ('Análisis de cuenca', 'El botón azul <b>SNZI-Análisis Cuenca</b> abre la delineación, la tabla de morfología con <b>J y J10-85</b>, la hipsometría y el perfil longitudinal interactivo. Permite recortar, aplicar rampas, editar y exportar <b>P₀</b> y <b>Pd-T</b> y comparar <b>IGME-Permeabilidad</b> con <b>HYSOGs</b>. Los resultados Qci conservan sus fuentes oficiales.'),
   ('Caudales máximos régimen natural SNCZI', 'La tabla muestra los seis cuantiles oficiales del punto. Usa <b>Consultar Q(T)</b> o <b>Consultar T(Q)</b> para estimar la relación entre caudal y período. Los dos gráficos se mantienen lado a lado al estrechar la ventana. <b>Permitir extrapolación</b> empieza marcada.'),
   ('Caudal a lo largo del curso', '<b>Caudal máximo (Qci-n) · Curso principal</b> muestra las celdas del curso con caudal de la red SNCZI &gt; 50 km². El gráfico termina en la última celda con caudal. Si está disponible el área drenante D8, aparece también <b>Aportación específica · Curso principal</b>, calculada al dividir caudal entre área. Haz clic en el gráfico para localizar la celda en el mapa.'),
   ('Guardado', 'Pulsa <b>Guardar consulta Caudales SNZI</b> y elige una ubicación para el archivo <b>.hidrocuenca</b>. El programa propone <b>C:\\HidroCAUMAX\\ConsultaMapasMaximos</b>. <b>Abrir Consulta</b>, dentro de esta ventana de cuenca, admite documentos SNCZI. Para cambiar de método utiliza el botón de la barra superior.'),
   ('Restauración', 'El botón <b>Abrir</b> de la barra reconoce las consultas SNCZI por el tipo del documento y abre su entorno con los resultados guardados.'),
 ]),
 ('Método Racional IC-5.2 en modo normal', [
   ('1. Elige el periodo y el tipo de cierre', 'Elige un periodo de <b>2 a 500 años</b> permitido en la región. Si abres el formulario sin cuenca enlazada y el cierre queda fuera de la red negra, marca <b>Cuenca pequeña · MDT25</b>.'),
   ('2. Marca la sección de cierre', 'Pulsa <b>Seleccionar en mapa</b> y marca el cauce o escribe las coordenadas X e Y en metros (EPSG:25830). Al confirmarlas se calculan las variables y el caudal. <b>Punto de cálculo</b> muestra dos decimales y conserva las coordenadas exactas.'),
   ('Qué hace la opción de cuenca pequeña', 'Descarga el MDT25 del IGN, delimita por D8 y amplía la zona si la divisoria toca el borde. Admite áreas inferiores al mínimo de CAUMAX. Desmárcala para volver al modo habitual.'),
   ('3. Comprueba el área y el tiempo de concentración', 'Se exige <b>A &lt; 50 km²</b> y pendiente positiva. Si solo aporta una celda, revisa el cierre. Con <b>Tc ≤ 0,25 h</b> se requiere un cálculo por tramos y se detiene el cálculo automático.'),
   ('Ejemplo en Artana', 'Con X = 734615, Y = 4420838 y T = 25 años, la prueba con MDT25 dio 1.226 celdas, <b>0,76625 km²</b> y Tc de unos 43 minutos. Con las capas originales de CAUMAX, FRA = 1 y Q = 17,42 m³/s.'),
   ('4. Revisa las variables y abre IC-5.2 Análisis Cuenca', 'Al editar las variables, confirmar T o activar MCO se recalcula el caudal. Si escribes T, confirma con <b>Intro</b> o sal del campo. Borra un valor en verde para recuperar el automático. Cambiar de punto descarta las ediciones.'),
   ('Al cambiar el MDT o la capa de P₀', 'Se recalculan las variables y el caudal. Con mallas más finas que 500 m se aplican el área y <b>Tc(L)</b>. El uso de <b>Tc(L10-85)</b> requiere confirmación.'),
   ('Botones junto al logotipo de GEA', None),
   ('5. Guarda el trabajo', 'Pulsa <b>Guardar</b> para conservar la opción y los rásteres locales en <b>.hidrocuenca</b>. Genera el informe desde Análisis Cuenca. <b>Guardar Cierre</b> exporta a SHP.'),
 ], [
   ('Fila superior','Guardar · Logotipo de GEA · IC-5.2 Análisis Cuenca · Guardar punto'),
   ('Fila inferior','Modo Manual · Generar capas D8 · Guardar Divisoria'),
 ]),
 ('Método Racional: variables y colores', [
   ('Cómo leer las celdas en modo normal', 'El fondo azul claro señala Pd-T. La tasa Ccc se distingue en rojo. Las cifras de A, I, C y Kt están en negrita y el resultado Q tiene fondo verde claro. Puedes escribir también en los campos calculados.'),
   ('Qué cambia al editar un dato', None),
   ('De la lluvia al caudal punta', 'La intensidad diaria Id-T se obtiene al dividir la precipitación diaria corregida entre 24. La intensidad para Tc es <b>I = Id-T × Fa</b>. La precipitación del aguacero de duración Tc es <b>P(Tc) = I × Tc</b>. Esta última celda es informativa.'),
   ('Comprobación de unidades', 'Usa A en km², I en mm/h y Tc en horas. El programa calcula <b>Q = C × I × A × Kt / 3,6</b> y presenta el caudal punta en m³/s con dos decimales.'),
   ('1. Exporta los ajustes desde HidroMET', 'En la fila <b>Pd-T</b>, abre el enlace <link href="https://hidromet-esp.streamlit.app" color="#006F9B"><u>HidroMET</u></link>. Selecciona la estación y su serie de <b>precipitaciones máximas diarias anuales</b>. En <b>Funciones de distribución</b>, pulsa <b>Exportar para HidroCAUMAX</b> y guarda el archivo <b>.hidromet</b>.'),
   ('2. Elige la lluvia en el Método Racional', 'Importa el archivo con el botón del icono azul <b>Abrir</b> en modo normal o <b>HidroMET</b> en Modo Manual. Revisa la estación y los años. Compara los ajustes por <b>L-momentos</b> de Gumbel, SQRT-ET máx y Log-Pearson III. Elige un ajuste, la media, el mínimo o el máximo de los tres cuantiles o <b>Volver a CEDEX</b>. Pulsa <b>Aplicar</b> (pág. 15).'),
 ], [
   ('A y FRA', 'Con Cuenca pequeña · MDT25, FRA = 1 para A ≤ 1 km². Para A > 1 km² se aplica 1 − log₁₀(A) / 15.'),
   ('Longitud, cotas y Tc', 'La longitud en metros y las dos cotas permiten estimar Tc. Si escribes Tc directamente, prevalece tu valor.'),
   ('Pd-T y Ccc', 'Pd-T es la lluvia máxima diaria del periodo elegido. Con Ccc expresado en porcentaje, la lluvia corregida es Pd-T × FRA × (1 + Ccc/100).'),
   ('I1/Id y Fa', 'La torrencialidad y la duración determinan el factor de intensidad Fa. I1/Id y el coeficiente de uniformidad Kt son magnitudes distintas.'),
   ('P₀, βm y FT', 'P₀ es el umbral básico en mm. Consulta Valores recomendados para el factor regional βm. FT depende del periodo de retorno.'),
   ('P₀ corregido y C', 'El Método Racional usa P₀′ = P₀ × βm × FT al calcular el coeficiente de escorrentía C.'),
   ('Kt', 'El coeficiente de uniformidad depende de Tc e interviene en el caudal punta.'),
 ]),
 ('Modo Manual y punto de estudio', [
   ('Cuándo utilizarlo', 'Pulsa <b>Modo Manual</b> debajo del logotipo de GEA para calcular el caudal con tus propios datos. Puedes trabajar sin punto en el mapa. Si eliges uno, las capas de referencia aportan valores iniciales que puedes editar.'),
   ('1. Selecciona el periodo', 'Escoge T en la lista o escribe un periodo entre <b>2 y 500 años</b>. En periodos intermedios se interpola la lluvia CEDEX en ln(T). La opción inicial <b>Sin cambio climático</b> aplica Ccc = 0 %.'),
   ('2. Sitúa el punto si necesitas datos del mapa', 'Pulsa <b>Seleccionar en mapa</b> y haz clic en el lugar de estudio. Puedes ver Google Terrain y el grupo <b>Red 10 km²</b> de CAUMAX_CAPAS. El clic conserva la posición del ratón aunque coincida con un cauce. También puedes escribir X e Y en ETRS89 / UTM 30N.'),
   ('3. Comprueba el círculo rojo', 'El polígono temporal tiene <b>500 m de radio</b> y fondo transparente. Las medias de Pd-T, I1/Id y, si procede, Ccc ponderan la superficie de cada celda dentro del círculo. La región hidrológica que contiene el <b>centro</b> determina βm y FT. Si eliges otro punto, el programa sustituye el círculo y vuelve a consultar esos cinco datos.'),
   ('4. Introduce los datos de la cuenca', 'Escribe el <b>área real</b> en km², el <b>P₀ básico</b> en mm y <b>Tc</b> en horas. Para estimar Tc también puedes introducir longitud, cota máxima y cota mínima. El límite de 50 km² se aplica al área introducida. El círculo solo sirve para consultar la cartografía.'),
   ('5. Guarda antes de cambiar de modo', 'Usa <b>Guardar</b> junto al logotipo de GEA. En las capturas de la edición anterior figura como <b>Guardar APLICACIÓN</b>. Guarda el proyecto para continuar más tarde, incluso si faltan datos o trabajas sin punto. Al volver al modo automático se retira el círculo temporal y se recupera la cuenca anterior.'),
 ]),
 ('Modo Manual y análisis IC-5.2', [
   ('Datos de entrada', 'El texto y los valores son negros. La tabla resume el significado del fondo de cada celda. La marca verde indica que has fijado un valor. Al borrarlo se recupera el cálculo automático cuando hay datos suficientes.'),
   ('Colores del formulario', None),
   ('Cuándo se calcula el caudal', 'Cada cambio actualiza los resultados disponibles. Si escribes Tc, ese dato prevalece sobre la estimación por longitud y cotas. Si quieres utilizar un corrector igual a la unidad, escribe <b>1</b>. Comprueba los campos pendientes si el caudal queda vacío.'),
   ('Las cinco pestañas de IC-5.2 Análisis Cuenca', 'El análisis se abre en <b>Aguacero Bloques</b>. Puedes elegir la duración y la distribución de la lluvia, comparar estados de humedad y examinar la escorrentía por intervalos. El botón <b>Guardar APLICACIÓN</b> de la esquina superior derecha del recuadro verde guarda los mismos datos que el del formulario, desde cualquiera de las cinco pestañas.'),
   ('Lluvias Máximas (Pd-T) y Caudales Máximos (Qp-T)', 'En <b>Pd-Externo (mm)</b> verás los cuantiles de HidroMET. Escribe o pega la lluvia o usa <b>Editar Pd y Ccc por periodo…</b>. <b>Supr</b> recupera el cuantil sin cambiar las otras filas. βm y FT se aplican a toda la serie. La intensidad manual solo afecta al periodo activo.'),
   ('Umbral Po y Agroclimático', 'Con un punto puedes comparar los dos mapas de P₀ y consultar suelos, usos, hidrogeología y clima del círculo. Las medias son orientativas y conservas el P₀ introducido. El modo manual carece de divisoria, por lo que se omiten Morfometría, el perfil longitudinal y la curva hipsométrica.'),
 ], [
   ('Azul claro', 'Pd-T, Ccc, I1/Id, βm y FT. Admiten valores de las capas de referencia o escritos a mano.'),
   ('Naranja claro', 'Umbral de Escorrentía Po. Escribe el valor básico, antes de aplicar los correctores.'),
   ('Blanco', 'Resto de entradas y resultados intermedios, incluido el umbral corregido.'),
 ]),
 ('Cambio climático y precipitación diaria', [
   ('Escenario de partida', 'En el modo manual se inicia el cálculo con <b>Sin cambio climático</b>. Al elegir un escenario del CEDEX con punto de estudio se consulta la tasa de cambio del cuantil de precipitación, Ccc, para el periodo indicado. También puedes escribirla a mano.'),
   ('Escenarios y horizontes', 'Compara <b>RCP4.5</b> y <b>RCP8.5</b> para 2011-2040, 2041-2070 o 2071-2100. La tasa expresa un cambio porcentual respecto a la precipitación histórica. Revisa que el horizonte y el periodo de retorno sean los de tu estudio.'),
   ('Aplicar un escenario en modo normal', 'Abre <b>Lluvias Máximas (Pd-T)</b> en el análisis IC-5.2 y selecciona una alternativa. Pulsa <b>Aplicar Ccc al Método Racional</b> y comprueba el porcentaje en la fila de cambio climático. Para volver al dato histórico usa <b>Restaurar Ccc = 0,00 %</b>. En SNCZI la tabla sirve de consulta.'),
   ('Cobertura y procedencia', 'Las tasas proceden de los rásteres SQRT-R del CEDEX (α = 0,10). Revisa la superficie con tasas significativas y no significativas y la parte estimada en los bordes. Las celdas sin dato se excluyen y solo se consulta el CEDEX a partir de T = 10 años.'),
   ('Ejemplo con HidroMET y un periodo intermedio', 'En el Método Racional, escribe <b>T = 37,5 años</b>. Abre el <b>.hidromet</b> (pág. 10). HidroCAUMAX evalúa las funciones ajustadas para ese periodo, sin interpolar entre los valores tabulados. Compara la Pd-T de <b>Gumbel</b> con la <b>Media</b> y pulsa <b>Aplicar</b> con tu opción marcada.'),
   ('Editar la celda Pd-T y guardar', 'Puedes editar la celda <b>Pd-T</b> en mm para ese periodo. El proyecto <b>.hidrocuenca</b> guarda los ajustes importados, la selección, el periodo y el valor manual, si lo hay.'),
   ('Aplica la reducción de área una sola vez', 'El Método Racional ya aplica el factor de reducción de área (FRA). Escribe <b>80 mm</b> en Pd-T y <b>10</b> en Ccc (%). Con FRA = 0,95, la lluvia corregida es <b>80 × 0,95 × 1,10 = 83,60 mm</b>. La intensidad diaria es 83,60 / 24 = <b>3,48 mm/h</b>.'),
   ('Qué cambia con la humedad', 'Ccc modifica la lluvia de partida. En <b>Aguacero Bloques</b>, la humedad antecedente actúa únicamente sobre el umbral de la escorrentía SCS. Puedes variar la humedad manteniendo fijo el escenario climático.'),
 ]),
 ('Tabla Q-T e interpolación', [
   ('Cómo leer los caudales punta', 'En <b>Caudales Máximos (Qp-T)</b> verás el periodo T en años y dos columnas en m³/s. <b>Qp-CEDEX</b> muestra el resultado del Método Racional al usar la lluvia del CEDEX. <b>Qp-Externo</b> se calcula únicamente en los periodos en que hayas escrito una precipitación. Una celda vacía indica que no hay resultado externo para ese T.'),
   ('Qué caudal se utiliza', 'En cada periodo con lluvia externa, <b>Qp-Externo tiene prioridad</b>. Las celdas de la lluvia externa y de su caudal aparecen en azul claro. Los demás periodos utilizan la lluvia del CEDEX donde esté disponible. Si falta un caudal, revisa los datos del método y los correctores del periodo.'),
   ('Ejemplo con un solo dato externo', 'Escribe 60 mm para T = 10 años en <b>Lluvias Máximas</b>. Solo aparecerá un caudal externo, en la fila de 10 años. Para calcular otro a 7,5 años, escribe T = 7,5 y su propia Pd en el Método Racional. En <b>Pd-Externo</b>, pulsa <b>Supr</b> para volver a la lluvia del CEDEX en el periodo elegido.'),
   ('Comparar las dos series', 'Pulsa <b>Qp-CEDEX</b> o <b>Qp-Externo</b> en la leyenda para ocultar o mostrar la serie. La visibilidad solo afecta a la gráfica. Selecciona un punto para localizar su fila o una fila para destacar el punto. <b>Etiqueta</b> muestra los valores. Usa la rueda para ampliar, arrastra para desplazarte y haz doble clic para restablecer la vista.'),
   ('Máxima crecida ordinaria', 'El periodo de la <b>MCO</b> depende de la región. Si es 3,5 años, puede interpolarse la lluvia de referencia entre 2 y 5 años. La columna externa de 3,5 queda vacía si falta su Pd específica, aunque haya lluvias externas de 2 y 5 años. Para calcular la MCO, activa su casilla.'),
   ('Consultas en ambos sentidos', '<b>Periodo → caudal</b> y <b>Caudal → periodo</b> consultan exclusivamente la curva de <b>Qp-CEDEX</b>. Cuando existen caudales externos, un aviso aclara el carácter de referencia de la consulta. La interpolación en log(T) y la extrapolación, cuando esté habilitada, solo se aplican a la curva de referencia.'),
 ]),
 ('Aguacero Bloques: entradas y duración', [
   ('Punto de partida', 'Abre <b>Aguacero Bloques</b> en IC-5.2 o SNCZI. Comprueba en la cabecera el periodo de retorno, la precipitación diaria Pd-T y el tiempo de concentración Tc. El tipo de análisis determina los datos que alimentan la IDF genérica de la <link href="https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf" color="#006F9B"><u>Norma 5.2-IC</u></link>.'),
   ('Datos que utiliza la curva', None),
   ('Duración y número de bloques', 'La duración D comienza en <b>Tc</b>. En <b>Escorrentía SCS</b>, elige <b>Tc [L10-85]</b> para usar el tiempo de concentración del tramo central. <b>Otra (h)</b> admite pasos de un minuto hasta 24 h. Se proponen 10 bloques. Elige <b>N.º bloques</b> para calcular Δt o escribe <b>Δt (min)</b> para ajustar N. Con D en horas, <b>60 × D = N × Δt</b>.'),
   ('Patrón temporal', 'En <b>Escorrentía SCS</b>, el patrón está en la misma fila que la duración, N.º bloques y Δt. Elige el máximo central, al 25 %, al 75 %, al inicio o al final, o una lluvia uniforme. El reparto conserva P(D). Con bloques alternos centrados y N par, el máximo ocupa el segundo intervalo central, con el segundo mayor antes y el tercero después.'),
   ('Cómo se obtiene cada bloque', 'Para cada duración t se calcula P(t) = I(t) × t con t en horas. Los incrementos entre duraciones sucesivas se distribuyen según el patrón. La intensidad de un bloque de precipitación Pi es <b>60 × Pi / Δt</b> en mm/h.'),
   ('Si utilizas lluvia manual en Hidrograma', 'Esta pestaña conserva el aguacero sintético. Para ver o editar la serie manual, abre el mismo <b>.hidrocuenca</b> desde <b>Hidrograma ModClark</b> (pág. 76).'),
   ('Duración crítica', 'En SNCZI, especialmente para cuencas de más de 50 km², D = Tc puede no producir el caso más desfavorable. Compara varias duraciones con el mismo periodo de retorno.'),
 ], [
   ('IC-5.2 manual', 'Usa la Id-T efectiva del formulario. Si incorpora Ccc o una edición, se respeta una sola vez. Modificar I(Tc) o P(Tc) por separado no fija toda la curva IDF.'),
   ('IC-5.2 normal', 'La IDF genérica usa Pd × KA / 24, con el factor de área KA. La Id-T de la cabecera informa del cálculo racional. La curva no añade Ccc a Pd.'),
   ('SNCZI', 'A y Tc proceden de Morfometría. Pd corresponde al T consultado en Caudales Máximos. Se aplica KA y se utiliza la torrencialidad media de la cuenca.'),
 ]),
 ('Escorrentía SCS y humedad antecedente', [
   ('Elige el pluviograma de cálculo', 'En <b>Escorrentía SCS</b>, <b>Sintético</b> distribuye la lluvia de la IDF por bloques. En <b>Definido por Usuario</b>, ajusta los intervalos, el <b>Δt común</b> y la humedad en una fila. Pulsa el encabezado <b>P (mm)</b> y usa <b>Ctrl+V</b> para pegar desde el primer intervalo. Se omite el encabezado de origen si es texto. Escribe 0 en los intervalos secos.'),
   ('Qué umbral utilizar', 'En ambos modos de <b>Escorrentía SCS</b>, elige la <b>Humedad antecedente</b> y compara el P₀ básico con el de cálculo. El gráfico y la tabla se actualizan con ese umbral. En IC-5.2, elige la humedad en <b>Aguacero Bloques</b>.'),
   ('Umbral SCS según la humedad', None),
   ('Cómo se calcula la escorrentía acumulada', 'Llama <b>H</b> al umbral de la tabla y <b>P</b> a la lluvia acumulada hasta el final de cada intervalo, en mm. Cuando P ≤ H, la escorrentía acumulada es cero. Si P supera el umbral, aplica la expresión<br/><b>E = (P − H)² / (P + 4 × H)</b>.'),
   ('Qué representa cada columna', '<b>ΣP</b> suma la lluvia hasta el intervalo actual. <b>ΣEi</b> recoge la escorrentía acumulada E. La diferencia entre dos acumulados consecutivos da la escorrentía <b>Ei</b> del bloque. Para Pi positiva, el coeficiente <b>Ci = Ei / Pi</b> expresa qué fracción de la lluvia del intervalo se convierte en escorrentía.'),
   ('Leer el resumen', 'El inicio corresponde al comienzo del primer intervalo con escorrentía positiva. En <b>Definido por Usuario</b>, debajo del gráfico, <b>Interpretación IA</b> relaciona el P₀ aplicado y el porcentaje de lluvia que genera escorrentía. Usa una lectura local cuando el servicio no está disponible.'),
 ], [
   ('Normal Po-II', 'H = P₀ básico. Es la opción inicial.'),
   ('Suelo seco Po -I', 'H = 2,4191 × P₀ básico. Se necesita más lluvia para iniciar la escorrentía.'),
   ('Suelo húmedo Po-III', 'H = 0,4417 × P₀ básico. La escorrentía puede comenzar antes.'),
 ]),
 ('Ejemplo con seis bloques de cinco minutos', [
   ('1. Reproduce el cálculo manual', 'Selecciona T = 100 años y <b>Sin cambio climático</b>. Introduce A = 3 km², Tc = 0,50 h, Pd-T = 86,81 mm, I1/Id = 10, P₀ = 8,27 mm y βm = FT = 1. Deja que el programa calcule las demás variables. Comprueba <b>I = 51,72 mm/h</b> y <b>Q = 30,10 m³/s</b>.'),
   ('2. Distribuye la lluvia', 'Abre <b>IC-5.2 Análisis Cuenca</b>. Mantén D = Tc, indica 6 bloques y elige <b>Bloques alternos · máximo central</b>. En 30 minutos caen <b>25,86 mm</b>. El bloque de 4,66 mm precede al máximo de 10,51 mm.'),
   ('3. Cambia solo la humedad antecedente', None),
   ('4. Interpreta el inicio de la escorrentía', 'En suelo seco, la lluvia acumulada a los 20 minutos supera por muy poco el umbral. El primer incremento positivo se muestra como <b>0,00 mm</b> por redondeo. El programa conserva su valor completo y sitúa el inicio en el intervalo de 15 a 20 minutos.'),
 ]),
 ('Aguacero Bloques: gráficas y exportación', [
   ('Pluviograma e hietograma', 'El resumen sobre el gráfico muestra la precipitación, el umbral aplicado y la escorrentía. Usa <b>Tipo de gráfico</b> para elegir la unidad y activa <b>Acumulada</b> para consultar la evolución de los totales.'),
   ('Mostrar y ocultar las columnas rojas', 'La serie <b>Escorrentía (Ei)</b> aparece activa al abrir el modo <b>Sintético</b> de <b>Escorrentía SCS</b>. Pulsa su entrada en la leyenda para ocultarla o mostrarla. El <b>Pluviograma</b> muestra los incrementos en mm. En el <b>Hietograma</b>, multiplica Ei por 60 y divide entre los minutos del bloque para obtener la intensidad en mm/h.'),
   ('Leer escorrentías pequeñas', 'Si las columnas rojas apenas se distinguen, pulsa la serie azul en la leyenda para ocultarla. Los ejes se ajustan a las series visibles. En los intervalos con Ei = 0 no aparece columna roja. El marcador amarillo indica el inicio de la escorrentía y los puntos negros representan Ci.'),
   ('Usar el eje derecho', 'Marca <b>Acumulada</b> para ver los acumulados. En <b>Escorrentía SCS</b>, pulsa <b>Coeficiente Ci</b> para ver el coeficiente en el eje derecho y <b>Umbral Po</b> para mostrar u ocultar el inicio de la escorrentía. La vista del coeficiente alterna con los acumulados.'),
   ('Comprobar y copiar intervalos', 'En <b>Escorrentía SCS</b>, el eje muestra minutos enteros y las etiquetas de las barras llevan un decimal. En <b>Detalles del cálculo</b>, selecciona celdas con el ratón y pulsa <b>Ctrl+C</b>. Usa <b>Copiar tabla</b> en el menú contextual para copiarla entera. Ambas opciones incluyen los encabezados.'),
   ('Función IDF', 'Debajo de los bloques se representa la intensidad frente a la duración en escala logarítmica. Los marcadores indican <b>Tc</b> y <b>D</b>. Despliega <b>Valores de la curva IDF</b> para consultar las duraciones, intensidades y precipitaciones. Usa la rueda para ampliar, arrastra para desplazarte y haz doble clic para recuperar el encuadre.'),
   ('Guardar y exportar el aguacero', 'En <b>Escorrentía SCS</b>, pulsa <b>Guardar pluviograma</b> para abrir el CSV en ModClark. En <b>Aguacero Bloques</b> de IC-5.2 y SNCZI, <b>Exportar XLS</b> guarda la hoja <b>IDF y Pluviograma</b> con las tablas y los gráficos. En el libro interactivo, B6 selecciona el punto IDF y O6 el bloque. Usa 0 para quitar el resaltado.'),
 ]),
 ('Resolución MDT y hojas nativas de 2 m', [
   ('Elegir la resolución', 'En <b>Resolución MDT</b> elige la malla de CAUMAX o cambia a <b>100, 25, 5 o 2 m</b>. SNCZI parte de 500 m. Comprueba el cierre y la nueva divisoria.'),
   ('Cómo se obtiene el MDT de 100 m', 'Cada cota es la media de <b>4 × 4 celdas del MDT25</b> del CNIG. Si la casilla está desactivada, comprueba el aviso de cobertura y actualiza la consulta de resoluciones. El MDT25 debe cubrir toda la zona de cálculo.'),
   ('Qué se actualiza en modo automático', 'Al cambiar el MDT o el P₀, el Método Racional actualiza las variables y el caudal. Si el P₀ está pendiente, espera y comprueba la cobertura. <b>Morfometría</b> aporta el área y <b>Tc(L)</b>. La cruz verde indica el punto más alejado.'),
   ('Relieve y altitud en el mapa', 'QGIS sustituye las capas de relieve y altitud al cambiar de malla y las retira al volver a 500 m. Los rásteres de origen se conservan.'),
   ('Cobertura oficial de 25 y 5 m', 'El complemento consulta la cobertura IGN/CNIG mediante la API de coberturas de IDEE. Si hay datos válidos para la zona, descarga y prepara el terreno a su resolución nativa. El estado y el texto de ayuda de cada casilla muestran la disponibilidad.'),
   ('Mallas finas', 'Para el <b>MDT de 2 m</b> se usan cotas nativas en Cataluña, Castilla y León y Navarra. En Andalucía, Euskadi y la Comunitat Valenciana se agregan cotas de 1 m a 2 m. El programa recorta los datos al ámbito de cálculo y verifica la cobertura completa.'),
   ('Hojas del CNIG para la Península', 'Si falta cobertura, anota las hojas MTN25 que indica el aviso y pulsa <b>Abrir MDT02 del CNIG…</b>. Descárgalas en <b>Descargas</b> con los nombres originales del <link href="https://centrodedescargas.cnig.es/CentroDescargas/modelo-digital-terreno-mdt02-segunda-cobertura" color="#006F9B"><u>Centro de Descargas</u></link> y vuelve a marcar 2 m. Si cambiaste los nombres o la carpeta, pulsa <b>Elegir archivos MDT02…</b> y selecciona todos los GeoTIFF o COG necesarios.'),
   ('Si falta cobertura', 'Incluye las hojas vecinas para cubrir el margen de cálculo. El programa comprueba las cotas y la resolución. Si falta terreno o cancelas, se conserva la cuenca anterior.'),
 ]),
 ('Ajuste del punto de cierre y cobertura de la cuenca', [
   ('Punto original y centro de celda', 'El marcador naranja identifica el punto original de consulta. La cruz azul señala el cierre de cálculo en un centro de celda del MDT activo. Con la malla original se usa el centro de la celda que contiene el punto. El recuadro de <b>Resolución MDT</b> indica el MDT activo y las coordenadas y el CRS del punto original. Consulta el caudal del Método Racional en su formulario de cálculo.'),
   ('Ajuste Punto de Cierre', 'Abre <b>Ajuste Punto de Cierre</b> y mueve el candidato con <b>Norte</b>, <b>Sur</b>, <b>Este</b> u <b>Oeste</b>, según <b>Paso (celdas)</b>. También puedes usar el botón con el icono <b>Elegir en el mapa</b>. Revisa el centro propuesto y pulsa <b>Aplicar cierre</b> para recalcular. <b>Cancelar</b> conserva el último resultado aplicado.'),
   ('Ajuste al cauce D8 en IC-5.2 a 25 m', 'En este caso, <b>Ajustar automáticamente al cauce D8</b> y <b>Aceptar expresamente una cuenca diferente de la consulta original</b> están marcadas inicialmente. Con <b>Elegir en el mapa</b> también puedes arrastrar la cruz azul. El ajuste automático propone un centro conectado a un tramo compatible con la cuenca de referencia. Para escoger deliberadamente otra cuenca, desmarca el ajuste automático y conserva la aceptación expresa.'),
   ('Drenaje coherente hacia el cierre', 'La divisoria se obtiene siguiendo aguas arriba las celdas que desembocan en el cierre por D8. Un cierre sobre una ladera o un afluente puede delimitar una cuenca muy pequeña. Revisa el cierre, el curso principal y la divisoria sobre el mapa antes de aceptar. La posición del cauce en un mapa base y el centro de la celda de cálculo pueden diferir.'),
   ('Ampliación y límites de cálculo', 'Si la cuenca alcanza el borde del MDT, el complemento intenta ampliar la cobertura hasta dos veces y multiplica por 1,5 la anchura y la altura en cada ampliación. Si el borde sigue afectando a la divisoria, aparece un aviso y se conserva la cuenca previa. El cálculo admite hasta 60 millones de celdas y utiliza un presupuesto del 55 % de la RAM disponible. Una ventana extensa de 2 m puede superar esos límites aunque exista cobertura.'),
 ]),
 ('Suavizado, morfología y exportación de la cuenca', [
   ('Contorno y malla', 'En <b>Suavizado divisoria</b>, <b>Contorno</b> controla la divisoria original y <b>Transparencia</b> ajusta su visibilidad. El grupo <b>Divisoria</b> más reciente sustituye al anterior en QGIS y se carga plegado. Los GeoPackages se conservan. <b>Ver Malla</b> muestra la cuadrícula del terreno activo.'),
   ('Resumen de la divisoria', 'El recuadro muestra el área (A), el perímetro (P), la compacidad (Kc) y la circularidad (Ic) con dos decimales. En IC-5.2 se indican también el periodo de retorno y el caudal punta del cálculo activo cuando están disponibles.'),
   ('Suavizada y Grado', 'Marca <b>Suavizada</b> y ajusta <b>Grado</b> entre 1 y 45. La divisoria azul resulta de un suavizado gaussiano. El grado 15 equivale a la dimensión menor de una celda como escala del filtro. El cierre se conserva. Si la geometría pierde validez, partes o huecos, reduce el grado.'),
   ('Superficie activa', 'Con <b>Suavizada</b> marcada, las estadísticas se recalculan sobre ese contorno. Las celdas del borde se ponderan por la superficie que queda dentro de la divisoria y se mantienen las cotas y direcciones originales. Desmarca la casilla para recuperar el análisis de la divisoria de celdas. Espera al final del cálculo antes de exportar.'),
   ('Morfología de la Cuenca', 'Las tablas de IC-5.2 y SNCZI reúnen 21 parámetros. Incluyen área, perímetro, número de celdas y resolución; elongación, compacidad de Gravelius, circularidad y rugosidad de Melton; pendiente D8 de cuenca, pendientes J y J10-85, índice hipsométrico y TRI de Riley; desnivel, altitudes máxima, mínima y mediana; longitudes L y L10-85, y sus dos tiempos de concentración. La columna <b>Interpretación</b> acompaña los valores. La mediana es el percentil 50.'),
   ('Guardar Cierre y Guardar Divisoria', 'A la derecha de <b>Suavizado divisoria</b>, <b>Guardar Cierre</b> guarda la cruz azul como SHP. Justo debajo, <b>Guardar Divisoria</b> exporta los polígonos a SHP o GPKG. Conserva juntos los archivos auxiliares del SHP. <b>Informe (PDF)</b> documenta la resolución, el cierre y los resultados de la superficie activa.'),
   ('Retirar los dibujos del mapa', '<b>Borrar Delineado</b> retira los delineados generados de la sesión y conserva los cálculos disponibles en el diálogo. <b>Nueva selección</b> inicia una consulta sobre otro punto. Guarda o exporta los resultados que necesites antes de iniciar la nueva consulta.'),
 ]),
 ('Rásteres Morfología y Drenaje', [
   ('Rampa y transparencia', '<b>Auto</b> calcula <b>Amplitud</b>. <b>Transp.</b> queda a su derecha. <b>Rampa</b> aparece junto al porcentaje de área y ofrece cinco paletas por variable. En escalas numéricas, refuerza el contraste entre extremos hasta un 50 %.'),
   ('Distribución de pendientes', 'El eje de <b>Pendiente (D8)</b> es lineal. <b>Rango completo</b> muestra las clases extremas. Copia los datos desde la tabla o elige <b>Exportar XLS</b> con clic derecho sobre el gráfico.'),
   ('Visor 3D vinculado', '<b>Visor 3D</b> muestra el ráster completo. Al cambiar de ráster se actualizan QGIS, el gráfico y la tabla. La clase que señales se aísla en QGIS. Pulsa una clase en el gráfico o la tabla para fijarla y vuelve a pulsarla para liberarla.'),
   ('Casillas de Cuenca delineado, de izquierda a derecha', None),
   ('Rásteres de IC-5.2 y SNCZI', '<b>Acumulación Flujo</b> cuenta las celdas aportantes dentro de la divisoria e incluye la propia celda. <b>Sombreado multi-d</b> combina varias direcciones de iluminación.'),
   ('Malla y divisoria activas', 'Para ver el terreno, elige <b>Fondo → Relieve de la cuenca</b> en el visor. Al cambiar la malla, el cierre o el suavizado se recalculan las capas marcadas y la interpretación. Los GeoTIFF de trabajo se guardan en <b>C:\\HidroCAUMAX\\Morfologia_Drenaje</b> en Windows.'),
 ], [
   ('Pendiente','Descenso hasta la celda receptora D8. El selector cambia entre porcentaje (%) y grados (º). La unidad inicial es porcentaje. Las celdas sin cota receptora quedan como NoData.'),
   ('TRI','Índice de irregularidad del terreno de Riley. Raíz de la suma de las diferencias de cota al cuadrado respecto a las ocho celdas vecinas, en metros.'),
   ('TPI','Índice de posición topográfica. Cota de la celda menos la media de sus ocho vecinas, en metros.'),
   ('Geomorphons','Llanura, cumbre, cresta, hombro, espolón, ladera, vaguada, pie de ladera, valle y depresión. Usa ocho direcciones, un radio de cinco veces el lado menor de la celda y un umbral de planitud de 1°.'),
   ('Dirección flujo D8','Dirección hacia la celda receptora con la codificación Esri-D8.'),
 ]),
 ('Hipsometría y curvas de nivel', [
   ('Altimetría', 'En <b>Cuenca delineado</b>, <b>Altitud mínima en cierre</b> aparece junto a <b>Amplitud</b> y empieza marcada. Agrupa las cotas inferiores en la cota del cierre. Desmárcala para usar las cotas originales del MDT. El mínimo elegido se aplica a los parámetros morfométricos, al histograma, a la curva, al visor y al informe PDF. El proyecto guarda la elección.'),
   ('Amplitud y curvas de nivel', 'Ajusta <b>Amplitud</b> con pasos de 1 m o escribe un decimal. Se sincroniza con <b>Intervalo</b> de <b>Curvas de Nivel</b>. <b>Etiquetas</b> rotula cada quinta curva o una intermedia. La primera clase empieza en el mínimo. La última termina en el máximo y puede ser más estrecha.'),
   ('Tabla hipsometría', 'Pulsa el botón compacto para copiar clases y áreas en km² y %. Los extremos tienen un decimal y los límites interiores son enteros. Las áreas se centran. La tabla desplegada alcanza 189 px.'),
   ('Seleccionar una franja', 'Pasa el puntero por una barra o una fila para señalar su franja en la curva y en QGIS. El mapa usa el color de la barra. El resaltado de Altimetría desaparece al salir del histograma o de la tabla. La selección de la franja y la mancha amarilla de la curva son independientes.'),
   ('Curva Hipsométrica', 'La curva relaciona la cota con el área acumulada por encima. Pulsa una cota para ver altitud, área por encima y abscisado. Debajo, <b>Interpretación IA</b> resume las cotas, los percentiles, el índice y la forma de la cuenca.'),
   ('Accesos 3D', 'Desde <b>Altimetría</b> o <b>Curva Hipsométrica</b>, el visor dedica la zona de resultados al mapa 2D/3D. El histograma conserva su rampa y la curva resalta el terreno bajo la cota. Usa <b>Desplazar mapa</b> en QGIS para previsualizar o fijar la selección. <b>Esc</b> pausa el enlace.'),
   ('Exportar las gráficas', 'Haz clic con el botón derecho sobre el histograma para acceder a <b>Exportar XLS</b>. En la curva, el menú contextual permite guardar, copiar, exportar o ampliar. <b>Tabla de resultados</b> muestra las dos escalas y permite copiar las columnas. <b>Exportar XLS</b> guarda las hojas Absoluta y Adimensional con sus gráficas vinculadas.'),
 ]),
 ('Perfil longitudinal y selecciones en el mapa', [
   ('Perfil Longitudinal Curso Principal', 'El eje <b>Abscisado (km)</b> va del cierre hacia aguas arriba. En <b>Cuenca delineado</b>, la cota del cierre es el mínimo del eje de altitud. Las cotas más bajas se dibujan en ese límite y se leen en la tabla. Marca <b>L10-85</b> para superponer el tramo central con extremos amarillos.'),
   ('Capas del curso en QGIS', 'En el mapa, el curso total <b>L</b> se muestra en cian y el tramo <b>10–85 %</b> en verde oscuro, con círculos amarillos en los extremos. Ambas líneas tienen el mismo grosor. Activa cada capa en el árbol de QGIS para mostrarla.'),
   ('Pendiente por celda y medias', 'Marca <b>Pendiente</b> para mostrar valores en m/m. En <b>Cuenca delineado</b>, el cálculo inicial divide el desnivel entre vecinas aguas arriba y abajo por la suma de los dos pasos D8. Con un MDT de 5 m, cada paso mide 5 m en ortogonal o 7,07 m en diagonal. En los extremos se usa el vecino disponible. <b>J<sub>L</sub></b> y <b>J10-85</b> promedian las pendientes válidas de todo L o las de los centros dentro del tramo, respectivamente. El tiempo de concentración usa el desnivel entre los extremos del recorrido.'),
   ('Tramo seleccionado y doble clic', 'En <b>Cuenca delineado</b>, pasa el puntero por el perfil o sobre el curso principal en el mapa con la herramienta <b>Desplazar</b>. El punto y el tramo hasta el cierre se resaltan en ambas vistas. Haz clic para fijar la selección. Al apartar el puntero se recupera el tramo fijado. El doble clic en cualquiera de las dos gráficas retira el tramo, los marcadores y el sombreado amarillo de la selección hipsométrica.'),
   ('Tabla y Visor 3D', 'Usa el botón compacto <b>Tabla perfil longitudinal</b> para ver <b>Longitud total (L)</b> y <b>L10–85</b>. Con el visor abierto, señala el cauce en QGIS, el relieve, el gráfico o la tabla. Haz clic para fijar el abscisado en todas las vistas. Copia los valores con <b>Ctrl+C</b> o usa <b>Exportar XLS</b> en el menú del gráfico.'),
 ]),
 ('Generar capas Esri-D8 y configurar el cálculo', [
   ('Abrir Generación capas resolución mejorada', 'En <b>Método Racional</b>, pulsa <b>Generar capas D8</b> en la fila inferior GEA, a la izquierda de <b>Guardar Divisoria</b>. Este botón azul oscuro abre el mismo panel que el acceso de la cabecera del análisis. Elige la resolución en el panel que se abre. En <b>SNCZI-Análisis Cuenca</b>, selecciona el MDT y abre el panel con <b>Generar capas D8</b>. En el panel, pulsa <b>Generar capas D8</b> para obtener terreno, direcciones y red. <b>Mostrar red</b> controla la visibilidad de los cauces en QGIS.'),
   ('Umbral inicio corriente', 'El umbral se expresa en km² de superficie contribuyente. Con <b>Automático</b>, el primer ensayo se orienta al 0,5 % de la cuenca, ajustado a las celdas de la malla. Si no se genera red, se ensayan valores menores. Para ajustarlo manualmente, desmarca <b>Automático</b>. Las flechas cambian el equivalente al 0,01 % del área, con un mínimo de una celda. Un valor menor genera una red más densa.'),
   ('Motores de delineación y red', 'En el análisis de cuenca, el complemento usa GRASS r.watershed cuando está disponible y puede usar TauDEM con PitRemove y D8FlowDir en su ausencia. La herramienta de generación completa utiliza TauDEM con PitRemove, D8FlowDir, AreaD8, Threshold y StreamNet. En Windows de 64 bits, el motor TauDEM 5.5.0 y sus dependencias vienen incluidos. El terreno relleno sirve para encaminar el flujo y las estadísticas se calculan sobre las cotas originales.'),
   ('Exportar los tres productos', '<b>Exportar MDT (.tif)</b> guarda el terreno en su malla. <b>Exportar Dirección de Flujo (.tif)</b> guarda el D8 CAUMAX/Esri en esa malla. <b>Exportar Red de Drenaje (.shp)</b> guarda los cauces y sus atributos. A 25 m se proponen <b>MDT_D8_caumax_25m.tif</b>, <b>Dirección de Flujo_D8_caumax_25m.tif</b> y <b>Red de Drenaje_D8_caumax_25m.shp</b> en la carpeta <b>ResolucionMejorada</b>. Los códigos de dirección son E=1, SE=2, S=4, SO=8, O=16, NO=32, N=64 y NE=128. Conserva los archivos asociados al SHP.'),
   ('Ver las capas de salida', 'El grupo <b>HidroCAUMAX · Drenaje Esri-D8</b> muestra la red y el relieve sombreado. Los rásteres de MDT y dirección de flujo quedan disponibles en el grupo. Verifica los tres productos antes de usarlos en otro cálculo.'),
   ('Recalcular en CAUMAX', 'En <b>Configurar capas de cálculo</b> del Método Racional selecciona el par MDT/D8 exportado. Ambos archivos deben compartir sistema de coordenadas, resolución y malla y cubrir la cuenca. Comprueba la cuenca mínima que utilizarás. Pulsa <b>Calcular variables intermedias</b> y después <b>Calcular</b>.'),
 ]),
 ('Flujo D8 en el mapa', [
   ('Iniciar la animación', 'Pulsa <b>Flujo D8</b> en <b>Resolución MDT</b>. Se abre en pausa y el mapa de QGIS encuadra la cuenca activa. Pulsa <b>Reproducir</b> para seguir los aportes D8 hasta el cierre. La velocidad y los colores representan el avance visual y los aportes relativos.'),
   ('Capas durante la animación', 'QGIS muestra el curso principal total, la divisoria activa y el relieve y la altitud disponibles de la malla elegida. Aparta temporalmente los grupos de Hipsometría y de rásteres de Morfometría. Al cerrar <b>Flujo D8</b> se restaura la visibilidad previa.'),
   ('Reproducir y recorrer fotogramas', '<b>Reproducir</b> inicia la animación desde la posición seleccionada. Si estás en el último fotograma, vuelve al comienzo. <b>Pausar</b> se muestra en rojo mientras avanza. Usa <b>Ir al inicio</b>, <b>Retroceder un fotograma</b>, <b>Avanzar un fotograma</b> e <b>Ir al final</b> para revisar posiciones. Mantén pulsado un botón de fotograma para avanzar o retroceder repetidamente. El deslizador de <b>Velocidad</b> admite de 0,01× a 4× y abre a 0,13×.'),
   ('Seguir la flecha amarilla', 'La flecha amarilla de tamaño doble señala la ruta de mayor longitud horizontal por los enlaces D8, incluidos los diagonales, desde una celda de aporte hasta el cierre. Cuando existe una cota hipsométrica seleccionada, se destaca la ruta más larga entre los orígenes que cumplen el filtro. La marca permite seguir ese recorrido también en relieve y en el vídeo.'),
   ('Ritmo de ladera a cauce', '<b>Ralentización inicial</b> dedica más tiempo al avance por ladera. La transición se estima a partir de la llegada de los aportes a los cauces D8. El movimiento se acelera gradualmente cuando predominan los cauces. Ajusta la intensidad del efecto con el regulador. El deslizador de <b>Velocidad</b> controla la duración total.'),
   ('Ajustes de animación', 'El panel abre desplegado, en vista 2D y con la rampa <b>Azul</b>. En modo manual puedes ajustar la densidad, el tamaño, el grosor, la opacidad y el contorno. Elige <b>Flechas</b>, <b>Rastros</b> o <b>Puntos</b> en el formato, y cambia la rampa desde la lista de colores.'),
   ('Densidad, aportes y encuadre', '<b>Ajustes automáticos</b> se activa al abrir o pulsar <b>Restablecer</b>. El tamaño, la cantidad y la separación de los rastros se adaptan al zoom. El deslizador de velocidad controla el ritmo en ambos modos. Desmarca la casilla para ajustar los símbolos a mano. <b>Intensificar el color por concentración</b> colorea el aporte acumulado. Usa <b>−</b>, <b>+</b> o <b>Encuadrar</b> para mover la vista.'),
 ]),
 ('Flujo D8 en relieve y exportación a vídeo', [
   ('Relieve 3D', 'Marca <b>Relieve 3D</b> para seguir los aportes sobre una representación del terreno del MDT activo. El relieve muestra una muestra de las cotas de esa malla. Al cambiar entre el mapa y el relieve, se mantiene la posición en la reproducción.'),
   ('Orientar la vista', 'En el relieve, arrastra con el botón izquierdo para girar o inclinar la vista y usa la rueda para acercar o alejar. Los botones <b>−</b> y <b>+</b> también ajustan el zoom. Pulsa <b>Encuadrar</b> para recuperar la perspectiva inicial.'),
   ('Descargar vídeo', 'Pulsa <b>Descargar vídeo</b> y elige el destino del archivo AVI. Se registra la vista activa, 2D o 3D, con los símbolos, la rampa, la velocidad y la flecha amarilla que corresponden a la configuración. Para documentar una vista concreta, encuadra la cuenca antes de exportar.'),
   ('Durante la exportación', 'El cuadro <b>Guardando vídeo AVI…</b> muestra el avance y ofrece <b>Cancelar</b>. Al terminar, el reproductor recupera su estado anterior. Si la exportación se cancela, se retira el archivo temporal y se conserva cualquier archivo previo en el destino.'),
   ('Interpretar la animación en clase', 'Empieza en el primer fotograma para observar los aportes repartidos por la cuenca, sigue su confluencia y localiza el cierre. Compara el conjunto de la cuenca con los aportes seleccionados desde una cota hipsométrica. Las posiciones y direcciones proceden de D8. El ritmo de reproducción es una ayuda visual para seguir los recorridos.'),
 ]),
 ('Recortes de P₀ y Pd-T', [
   ('Dónde empezar', 'Delinea la cuenca y comprueba el cierre y el MDT activo. En ambos diálogos de análisis, los recortes aparecen en las pestañas <b>Umbral Po</b> y <b>Lluvias Máximas (Pd-T)</b>.'),
   ('Umbral de escorrentía P₀', 'Compara <b>MITECO</b> (500 m), <b>AdrLBallesteros</b> (100 m) o <b>HidroCAUMAX CLC</b> y <b>SIOSE-AR</b> con el MDT activo. Para estos últimos, <b>Aplicar</b> propone <b>IGME-Permeabilidad</b>. Puedes elegir HYSOGs (pág. 68). Marca la fuente y pulsa <b>Recortar</b>. IC-5.2 toma la media como P₀ básico antes de βm y FT. En modo manual lo introduces tú.'),
   ('Precipitación Pd-T', 'Elige el período en el selector situado junto a <b>Recorte capa Pd-T</b> y pulsa el botón. El selector ofrece las capas CEDEX de 2, 5, 10, 25, 100 y 500 años. El período del recorte puede elegirse independientemente del valor usado para <b>Consultar Pd(T)</b>.'),
   ('Capas en QGIS', 'QGIS muestra el último recorte de cada tipo fuera de <b>CAUMAX_CAPAS</b>. Puedes tener a la vez un recorte P₀ y otro Pd-T. El recorte guarda una copia de trabajo y conserva intacto el ráster oficial.'),
   ('Conservar un resultado de P₀', 'La media calculada de cada fuente permanece en <b>rojo y negrita</b> para comparar resultados. Al cambiar de fuente, HidroCAUMAX sustituye la capa de trabajo anterior en QGIS y retira su copia temporal. Pulsa <b>Exportar</b> antes de cambiar si necesitas conservar el GeoTIFF.'),
   ('Retirar Pd-T', 'Vuelve a pulsar <b>Recorte capa Pd-T</b> para retirar la capa y borrar su copia temporal.'),
   ('Franja y estadísticos', 'La franja inicial es de <b>1.000 m</b> para el MDT de 500 m y de <b>500 m</b> en las mallas de 100, 25, 5 y 2 m. En el P₀ interno, marca <b>Buffer</b>, indica una distancia de 1 a 10.000 m y confirma con <b>Intro</b>. Desmarca la casilla para ver el recorte estricto. Las estadísticas solo incluyen celdas válidas dentro de la cuenca.'),
 ]),
 ('Grupos hidrológicos HYSOGs y textura LUCAS', [
   ('Ver el mapa de grupos', 'En <b>Complementos → HidroCAUMAX</b> pulsa <b>Cargar o retirar capas HidroCAUMAX</b> y activa <b>HYSOGs250m · Grupos hidrológicos</b> en el árbol de QGIS. La cobertura incluida comprende la Península, Illes Balears, Canarias, Ceuta y Melilla. Puedes combinar su transparencia con <b>Corine Land Cover</b> para examinar los grupos bajo distintos usos del suelo.'),
   ('Interpretar las clases', 'HYSOGs250m clasifica el potencial relativo de escorrentía a escala regional. El grupo A tiene el menor potencial y el D el mayor. Una clase doble, por ejemplo <b>B/D</b>, indica B en condiciones drenadas y D en condiciones sin drenar. Consulta la <link href="https://daac.ornl.gov/cgi-bin/dsviewer.pl?ds_id=1566HSGs" color="#006F9B"><u>ficha oficial de ORNL DAAC</u></link> en inglés.'),
   ('Consultar una cuenca', 'En <b>Umbral Po</b> elige <b>HidroCAUMAX CLC</b> y aplica <b>HYSOGs</b> para cruzar grupo de suelo, uso CLC2000 y pendiente. Los grupos duales se tratan como D salvo que se justifique el drenaje. En <b>Cuenca delineado</b>, pulsa el mapa para señalar el grupo con un contorno. Al salir de la pestaña se retira.'),
   ('Vincular la tabla y el mapa', 'Pulsa en la primera columna de la tabla para destacar el grupo entero en QGIS. Pulsa en el código o la descripción para restringir el realce al uso dentro del grupo. Si la pendiente o el laboreo distinguen varias filas, pulsa su casilla para ver esa clase. Repite el clic para quitar el realce temporal.'),
   ('Ejemplo con viñedo 22100', 'Con suelo B, el P₀ pasa de 34 mm por debajo del 3 % de pendiente a 28 mm a partir del 3 %. Con suelo C, esos valores son 19 y 15 mm.'),
   ('Recortar y guardar', 'Pulsa <b>Recorte capa HYSOGs</b> para añadir al mapa el recorte de la cuenca con los colores de sus clases. El recorte conserva la malla de HYSOGs, se carga fuera de <b>CAUMAX_CAPAS</b> y aparece visible con la leyenda plegada. Pulsa <b>Exportar HYSOGs</b> para guardar un GeoTIFF que conserva sus clases y paleta. Ambos diálogos proponen <b>Grupos Hidrológicos HYSOGs.tif</b>.'),
   ('Cargar GeoTIFF de referencia', 'En <b>Complementos → HidroCAUMAX</b>, <b>Cargar HYSOGs250m original…</b> admite el ráster de ORNL DAAC y <b>Cargar textura LUCAS…</b> el de textura USDA superficial (0 a 20 cm, 500 m) del <link href="https://esdac.jrc.ec.europa.eu/content/topsoil-physical-properties-europe-based-lucas-topsoil-data" color="#006F9B"><u>Centro Europeo de Datos de Suelos</u></link>. Usa <b>Descarga oficial</b> para abrir la fuente y <b>Seleccionar GeoTIFF…</b> para incorporar el archivo que hayas obtenido.'),
 ]),
 ('Usos del suelo CLC2000', [
   ('Localizar la tabla', 'Abre <b>Umbral Po</b> y busca la tabla del cálculo interno. Dentro de cada grupo hidrológico figuran el código SNCZI y la descripción de uso asignada a partir de CLC2000. Los controles de recorte y exportación de CLC permiten revisar la cartografía de partida.'),
   ('Fuente cartográfica', 'El análisis usa el inventario vectorial <b>CORINE Land Cover 2000</b> de polígonos, publicado a escala 1:100.000. El servicio multiescala <b>Corine Land Cover · Ocupación del suelo</b> permanece disponible como fondo de referencia. Si falla la consulta en línea, se comprueban las fuentes alternativas y los archivos locales. Pulsa <b>Recorte capa CLC</b> y selecciona un archivo CLC2000 en formato GeoPackage, Shapefile o ZIP compatible. Consulta el <link href="https://centrodedescargas.cnig.es/CentroDescargas/corine-land-cover" color="#006F9B"><u>Centro de Descargas del CNIG</u></link>.'),
   ('Interpretar las superficies', 'Las dos columnas de la derecha expresan la superficie en <b>km²</b> y como <b>porcentaje de la cuenca</b>. Un cambio de malla puede modificar la divisoria, la pendiente y el uso que ocupa cada celda. La precisión temática del inventario original se conserva. Un píxel de 2 m no acredita un cambio de cultivo a esa escala.'),
   ('Comprobar el uso asignado', 'Si la clase cartográfica es ambigua, pulsa <b>Ajustar uso y laboreo…</b>. Elige una correspondencia para cada código y contrástala con la realidad de la zona. La tabla distingue las filas en las que influyen la pendiente y la orientación del laboreo.'),
   ('Ver y exportar el recorte', 'Pulsa <b>Recorte capa CLC</b> para cargar los polígonos en QGIS. <b>Rampa</b> cambia los colores por categoría. <b>Buffer</b>, desmarcada al empezar, muestra una franja de contexto de 500 m fuera de la divisoria. <b>Exportar capa CLC</b> guarda en Shapefile o GeoPackage el recorte estricto de la cuenca. La franja solo afecta al mapa.'),
   ('Editar en QGIS', '<b>Editar capa</b> activa la edición vectorial de la copia de trabajo en QGIS. Puedes editar la geometría y los códigos de clase con las herramientas de QGIS. Al guardar la edición se vuelven a calcular las superficies de la tabla. El inventario oficial permanece intacto.'),
 ]),
 ('Hidrogeología de la cuenca', [
   ('Localizar el análisis', 'El bloque <b>Hidrogeología de la cuenca</b> aparece debajo de <b>Usos del suelo CLC2000</b> en el análisis de P₀. Consulta la capa de polígonos <link href="https://mapas.igme.es/gis/rest/services/Cartografia_Tematica/IGME_Hidrogeologico_1M/MapServer/2" color="#006F9B"><u>Hidrogeología 1:1.000.000 del IGME-CSIC</u></link>. Los resultados se actualizan con la divisoria activa al cambiar la resolución del MDT.'),
   ('Leer la tabla', 'El <b>Código</b> recoge los identificadores de litología y permeabilidad. La <b>Denominación</b> y la <b>Descripción</b> proceden de la cartografía oficial. La intersección de los polígonos con la divisoria determina la <b>Superficie (km²)</b> de cada clase y su <b>Superficie (%)</b> respecto a toda la cuenca.'),
   ('Vincular la tabla y el mapa', 'Selecciona una fila con código para mostrar el recorte estricto si hace falta y resaltar todas las zonas de esa unidad dentro de la cuenca. Con <b>Desplazar mapa</b>, pulsa un polígono visible para seleccionar y localizar su fila. Si los recortes de IGME y CLC2000 se superponen, selecciona la capa visible del IGME en el árbol de QGIS para darle prioridad.'),
   ('Interpretación hidrogeológica', 'En el diálogo, el texto bajo la tabla presenta sin líneas en blanco el resumen de las formaciones principales, el balance hídrico, las sequías y las lluvias torrenciales. La cartografía ofrece una lectura cualitativa regional a escala 1:1.000.000.'),
   ('Ver y exportar el recorte', 'Pulsa <b>Recorte capa IGME</b> para cargar los polígonos en QGIS. <b>Buffer</b>, desmarcada inicialmente, muestra una franja de contexto de 500 m. <b>Exportar capa IGME</b> guarda en GeoPackage el recorte estricto en <b>C:\\HidroCAUMAX\\Hidrogeologia_Recortes</b> en Windows. La tabla conserva los valores dentro de la divisoria.'),
 ]),
 ('Clima de la cuenca', [
   ('Consultar los parámetros', 'Abre <b>Agroclimático</b> en Cuenca delineado, SNCZI o IC-5.2. Los 17 parámetros se actualizan con la divisoria al cambiar la resolución del MDT. Pulsa <b>i</b> para interpretar cada parámetro. En SNCZI e IC-5.2, bajo la tabla están los botones, el estado y el bloque <b>Informe</b>.'),
   ('Interpretación IA en Cuenca delineado', 'Marca en la primera columna <b>Pluviometría media anual</b> y <b>Duración media del período seco</b>. El resumen local aparece al instante bajo la tabla y usa solo los valores disponibles de las variables marcadas. Si Pollinations responde, la interpretación se actualiza. Desmarca una variable para excluirla del resumen.'),
   ('Fuente y malla de análisis', 'El <link href="https://www.mapa.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agricultura/wms-inspire-agricultura" color="#006F9B"><u>servicio de Caracterización Agroclimática del MAPA</u></link> aporta los atributos de cada zona y los valores del factor R en los puntos de muestreo. La malla de análisis en EPSG:25830 suele ser de 1 km y puede ser más gruesa en cuencas extensas. En SNCZI e IC-5.2, <b>N.º de celdas</b> indica las celdas válidas que aportan al resultado.'),
   ('Leer el valor de cuenca', 'La media pondera cada celda por su superficie dentro de la divisoria. Para intervalos cerrados se usa el punto medio y se indica <b>Media estimada (intervalos)</b>. Cuando hay intervalos abiertos se muestra la clase dominante y el límite de la media que pueda calcularse. En las clasificaciones, la <b>Clase dominante</b> indica su porcentaje de la superficie con datos. La tabla indica la unidad publicada cuando está disponible.'),
   ('Ver capas y cambiar la simbología', 'Marca las capas en la primera columna y pulsa <b>Recortar</b> en cierre libre o <b>Recortar capas</b> en los otros análisis. Selecciona una fila y usa <b>Rampa</b> para cambiar sus colores. Marca <b>Buffer</b> para ver 500 m de contexto fuera de la divisoria. La tabla y la exportación usan el recorte estricto.'),
   ('Exportar y editar', 'En cierre libre, <b>Exportar</b> y <b>Editar</b> están en la misma fila que <b>Recortar</b>, <b>Rampa</b> y <b>Buffer</b>. En SNCZI e IC-5.2 se llaman <b>Exportar capas</b> y <b>Editar ráster</b>. Exportar guarda las capas marcadas como GeoTIFF con estilo QML. Para editar, elige una fila. Los cambios se guardan en una copia de trabajo y se reflejan en el mapa y en la tabla.'),
 ]),
 ('Rampas y escalas de los recortes', [
   ('P₀ · arena a olivar', 'La rampa inicial de P₀ es <b>Terreno natural · arena → olivar</b>. La arena corresponde a valores bajos y el olivar a valores altos. La opacidad inicial es del 84 %.'),
   ('Pd-T · hielo a añil', 'La rampa inicial de Pd-T es <b>Precipitación intensa · hielo → añil</b>. El hielo corresponde a menores valores de precipitación y el añil a mayores valores. La opacidad inicial es del 90 %.'),
   ('Elegir otra rampa', 'Pulsa <b>Rampa</b> en la sección correspondiente y selecciona la paleta. Dispones de once para P₀ y siete para Pd-T. La leyenda representa milímetros de menor a mayor. El cambio modifica la representación y conserva los valores del ráster, la divisoria y los estadísticos.'),
   ('Escala automática', 'En P₀, la escala automática puede realzar el contraste entre los percentiles 2 y 98 cuando hay suficientes datos válidos y variación. En Pd-T emplea el mínimo y el máximo del ráster. Consulta los límites de la leyenda al comparar dos recortes.'),
   ('Escala fija', 'En <b>Rampa → Escala fija…</b>, indica el mínimo y el máximo en milímetros. Desde SIOSE, <b>Escala común de P₀…</b> aplica esa paleta y esos límites también a CLC, MITECO y AdrLBallesteros. <b>Escala automática</b> recupera la escala calculada de la fuente.'),
 ]),
 ('Editar celdas desde el mapa y la tabla', [
   ('Abrir el editor de Umbral Po', 'Abre <b>Umbral Po</b>, selecciona la fuente y pulsa <b>Recortar</b> y luego <b>Editar</b>. Para SIOSE, el editor usa el GeoTIFF de P₀. En ventanas estrechas, Editar, Rampa y Exportar pasan a la fila inferior. Puedes desactivar la selección para usar otras herramientas de QGIS.'),
   ('Selección por celdas', 'Haz clic en una celda o arrastra para marcar un rectángulo. <b>Ctrl+clic</b> añade o quita una celda y <b>Ctrl+arrastrar</b> añade otro rectángulo. El mapa y la tabla muestran la misma selección. Las celdas grises quedan excluidas.'),
   ('Cambiar el valor de una o varias celdas', 'Haz doble clic en una celda válida del mapa. Para editar toda la selección, pulsa <b>Asignar valor…</b> o haz clic derecho en una celda seleccionada. En la tabla, haz doble clic, escribe el valor y confirma con <b>Intro</b>. Introduce un P₀ finito y no negativo en milímetros.'),
   ('Selección por polígono en P₀', 'Dibuja por puntos o a mano alzada, como en Satélite (pág. 66). Con clic derecho o <b>Retroceso</b> quitas el último vértice. <b>Esc</b> borra solo el dibujo en curso. Cierra con doble clic o <b>Intro</b>. Comprueba el resaltado, escribe el <b>P₀ en mm</b> y confirma. Si pulsas <b>Cancelar</b> en la ventana del valor, puedes seguir dibujando.'),
   ('Qué celdas entran en el polígono', 'En P₀ solo se incluyen las celdas válidas cuyo <b>centro</b> queda dentro del polígono en la malla del recorte. Si el borde apenas roza una esquina de la celda, esta conserva su valor. En los demás rásteres, como Pd-T (<b>Editar ráster</b>), se incluyen también las celdas que corta el contorno.'),
   ('Seguir borde', 'Activa <b>Seguir borde</b>. Haz clic dentro de un polígono aplicado y luego fuera. Dibuja la parte exterior y vuelve a pulsar dentro del mismo polígono. El tramo compartido entre los dos cruces cierra la figura. También puedes marcar puntos sobre el borde o desactivar el botón en pleno dibujo para continuar a mano alzada.'),
   ('Historial de polígonos', 'Selecciona una fila para destacar su contorno numerado. Usa <b>Modificar P₀</b> para cambiar su valor en mm. <b>Revertir polígono</b> lo desactiva y <b>Recuperar polígono</b> lo reactiva. En los solapes prevalece el último polígono activo. Guarda la copia editada y luego el proyecto <b>.hidrocuenca</b> para recuperar tanto el ráster como el historial.'),
 ]),
 ('Operaciones, deshacer y guardar', [
   ('Valor, suma y factor', '<b>Asignar un valor</b> escribe los mismos milímetros en todas las celdas seleccionadas. <b>Sumar una cantidad</b> añade el mismo incremento al valor actual de cada celda. Usa una cantidad negativa para restar. <b>Multiplicar por un factor</b> aplica una proporción, por ejemplo 1,2 para pasar de 20 a 24 mm.'),
   ('Dos operaciones de porcentaje', '<b>Aplicar un porcentaje del valor actual</b> expresa qué proporción conservar. Con 110 %, una celda de 20 mm pasa a 22 mm. <b>Aumentar o reducir en un porcentaje</b> expresa la variación. Con −10 %, esa misma celda de 20 mm pasa a 18 mm.'),
   ('Media y percentiles de referencia', 'La <b>media</b> y los <b>percentiles 10, 50 y 90</b> se calculan con las celdas válidas que están dentro de la divisoria y fuera de la selección. El percentil 50 es la mediana. Se asigna el mismo estadístico a toda la selección. Hace falta al menos una celda válida de referencia.'),
   ('Aplicar y ver el resultado', 'Pulsa <b>Aplicar</b> para guardar un GeoTIFF independiente y cargar la nueva copia en QGIS. La tabla, la rampa y los estadísticos se actualizan automáticamente. Con <b>Escala automática</b> se recalculan los límites de la rampa. Si seleccionaste <b>Escala fija</b>, el nuevo valor toma su color según esa escala.'),
   ('Guardar cambios pendientes', 'Usa <b>Guardar copia y recalcular</b> para guardar los cambios pendientes y cerrar el editor tras el guardado. Si el guardado falla puedes intentarlo otra vez. Para guardar y seguir editando, confirma la celda con <b>Intro</b> o usa <b>Aplicar</b> al editar la selección.'),
   ('Deshacer y cerrar', '<b>Deshacer</b> recupera los valores con los que abriste el editor y conserva la selección. Si ya guardaste cambios, recalcula la copia restaurada. <b>Cancelar</b> conserva la última copia aplicada y descarta lo que siga pendiente. El ráster oficial queda intacto.'),
 ]),
 ('Consultar los cuantiles Pd y el período T', [
   ('Lluvias Máximas (Pd-T)', 'En IC-5.2 y SNCZI, <b>Pd-CEDEX (mm)</b> conserva la media del ráster para cada periodo. Las dos columnas siguientes muestran el mínimo y el máximo cuando hay datos espaciales. La última columna recoge tus lluvias externas.'),
   ('Ejemplo de tres periodos', None),
   ('Cómo introducir tus datos', 'En <b>Pd-Externo (mm)</b>, selecciona el primer periodo y escribe un valor o pega la columna en orden con <b>Ctrl+V</b>. Usa coma o punto decimal. Las celdas externas son de color azul claro en IC-5.2 y SNCZI y amarillo muy claro en <b>Cuenca delineado</b>. Las Pd-T del Método Racional se registran por periodo para la misma cuenca.'),
   ('Qué lluvia se utiliza', 'En el ejemplo, el cálculo de 100 años usa <b>86,90 mm</b> y conserva los 77,87 mm del CEDEX como referencia. Para 25 y 500 años se usan 61,07 y 99,67 mm. Selecciona la celda externa y pulsa <b>Supr</b> para volver a usar la lluvia del CEDEX en ese periodo.'),
   ('Consultar la lluvia o el periodo', 'En IC-5.2 y SNCZI, las consultas usan <b>Pd-CEDEX</b> como referencia. Los estadísticos espaciales de Pd(T) se obtienen interpolando por celda en ln(T) sobre la superficie válida común. En cierre libre, las consultas comparan las dos fuentes disponibles. La consulta externa se limita al intervalo entre su primer y su último cuantil.'),
   ('Gráficas de precipitación y periodo', 'En cierre libre, <b>Pd vs. T</b> muestra las series disponibles. Pulsa una entrada de la leyenda a la derecha para mostrar u ocultar su serie. IC-5.2 y SNCZI también presentan el gráfico <b>T vs. Pd</b>.'),
   ('Factor de torrencialidad K (I1/Id)', 'En la cuenca, K es la media del ráster ponderada por superficie válida. Se excluyen las celdas sin dato o con valores no positivos. <b>Recortar capa K</b> crea una copia. <b>Buffer</b> muestra la franja exterior, excluida de la media. <b>Editar ráster</b> actualiza la media y el caudal en IC-5.2. <b>Exportar capa K</b> guarda la copia con su simbología.'),
 ]),
 ('Erosividad de la lluvia: Factor R - USLE (INES, 25x25m)', [
   ('Acceso y significado', 'En <b>Lluvias Máximas (Pd-T)</b> de <b>IC-5.2</b> y <b>SNCZI</b>, debajo de K, aparece esta sección con media, máximo, mínimo y desviación típica de R. R representa la <b>erosividad de la lluvia</b>, distinta de la erosionabilidad del suelo K de USLE y de I1/Id. <b>R no interviene en el caudal del Método Racional.</b>'),
   ('Fuente numérica y referencia', 'Se usa <b>MITECO/BDN · Inventario Nacional de Erosión de Suelos (INES)</b>: <link href="https://iepnb.gob.es/geoserver/INES/wcs" color="#006F9B"><u>servicio WCS oficial</u></link>, cobertura <b>INES__FactorR</b>. Se descarga la ventana de la cuenca, con cancelación y caché reutilizable. Se admiten los bloques TIFF completos de borde y se usa compresión <b>DEFLATE sin pérdida</b>, conservando valores y malla de 25 m. La capa <b>Factor R · Erosividad de la lluvia · INES</b> es la última de <b>HidroCAUMAX · Capas de referencia</b>; usa la rampa <b>cpt-city ncl/precip2_17lev</b>, también aplicada a los recortes y sus estilos exportados en ambos diálogos.'),
   ('Malla, unidades y estadísticos', 'La <link href="https://www.miteco.gob.es/es/biodiversidad/temas/inventarios-nacionales/inventario-nacional-erosion-suelos/estado_actual.html" color="#006F9B"><u>malla oficial</u></link> es de <b>25 m</b>. Un MDT de 5 o 2 m modifica la divisoria usada como máscara, sin crear detalle adicional en R. Se conserva la <link href="https://www.miteco.gob.es/content/dam/miteco/es/biodiversidad/servicios/banco-datos-naturaleza/1-ines/1memorias/libro_ines_40_segovia_tcm30-153960.pdf#page=65" color="#006F9B"><u>unidad original</u></link> <b>10<super>2</super>·J·cm·m<super>-2</super>·h<super>-1</super> (media anual)</b>. La media y la desviación típica poblacional ponderan cada celda por su intersección real con la cuenca; los extremos proceden de las celdas válidas intersectadas. Se excluye NoData y se avisa de cobertura parcial.'),
   ('Recortar, exportar y Buffer', '<b>Recortar capa R</b> genera un GeoTIFF en la malla original; también permite reintentar una descarga fallida o cancelada. <b>Exportar capa R</b> guarda la copia vigente; la carpeta propuesta es <b>Factor R_Recortes</b>, normalmente <b>C:\\HidroCAUMAX\\Factor R_Recortes</b> en Windows. <b>Buffer</b> muestra u oculta la franja exterior, que se conserva al exportar y queda fuera de los estadísticos de la cuenca.'),
   ('Editar Raster y recuperar el trabajo', '<b>Editar Raster</b> trabaja sobre una copia y recalcula media, extremos y desviación; conserva intacta la fuente oficial y sus unidades. Guarda la aplicación IC-5.2 o la consulta SNCZI para recuperar resultados, procedencia, recorte editado y estado de Buffer. Si falta el recorte al reabrir, se avisa y se mantienen los valores históricos. Al cambiar de cuenca o MDT, espera al nuevo cálculo automático de R.'),
 ]),
 ('Exportar GeoTIFF, Excel e informe PDF', [
   ('Guardar el recorte', 'Pulsa <b>Exportar capa Po</b> o <b>Exportar capa Pd-T</b> para guardar el GeoTIFF correspondiente en una ubicación elegida. El archivo exportado conserva la franja del recorte aunque <b>Buffer</b> esté desmarcada en QGIS. Si has guardado ediciones, la exportación toma la copia vigente.'),
   ('Nombres propuestos', 'El nombre de P₀ indica la resolución de la capa base. Por ejemplo, <b>Umbral Escorrentia Po_100x100.tif</b> o <b>Umbral Escorrentia Po_interno_25x25.tif</b>. Para Pd-T, ambos diálogos sugieren <b>Pd-T100.tif</b> para 100 años, <b>Pd-T25.tif</b> para 25 años y el nombre equivalente para los demás períodos del selector. Puedes cambiar el destino.'),
   ('Menú de los gráficos', 'Haz clic con el botón derecho sobre la gráfica. <b>Guardar imagen</b> la guarda y <b>Copiar</b> la lleva al portapapeles en alta resolución. <b>Exportar XLS</b> genera un libro con los valores y una gráfica vinculada a las celdas. <b>Zoom/Desplazar</b> abre una vista ampliable para recorrerla.'),
   ('Elegir el formato Excel', 'El menú ofrece <b>Excel 97-2003 (.xls)</b> cuando hay un conversor compatible y el contenido cabe en los límites del formato. Para series extensas o equipos sin conversor, utiliza <b>XLSX</b>.'),
   ('Informe PDF y sesión de trabajo', 'Cuando hay una cuenca delimitada, el pie <b>Informe</b> permanece visible debajo de las seis pestañas. Usa <b>Informe (PDF)</b> para documentar la cuenca. Usa <b>Guardar APLICACIÓN</b> o <b>Guardar consulta Caudales SNZI</b> para recuperar más adelante el estado del análisis y las copias editadas.'),
 ]),
 ('Guardar cierres, divisorias y aplicaciones', [
   ('Guardar punto y Guardar Cierre', 'En el Método Racional, pulsa <b>Guardar punto</b> para exportar el punto de estudio con sus coordenadas y sistema de referencia a un GeoPackage. En el análisis de cuenca, <b>Guardar Cierre</b> exporta el cierre a Shapefile.'),
   ('Guardar Divisoria', 'Exporta la divisoria del cálculo a SHP o GeoPackage. El nombre SHP propuesto es <b>IC-5.2 Método Racional Divisoria.shp</b> en todos los diálogos. En la barra GEA, la carpeta sugerida es <b>C:\\HidroCAUMAX\\Capas_Generadas</b>. Conserva juntos los archivos auxiliares del SHP y el estilo QML cuando se genere.'),
   ('Guardar en modo automático', r'Pulsa <b>Guardar</b> en la barra GEA o el botón de guardado del análisis IC-5.2. Ambos proponen guardar un archivo <b>.hidrocuenca</b> en <b>C:\HidroCAUMAX\IC-5.2 Aplicaciones</b>. Espera a que termine la delimitación antes de guardar.'),
   ('Guardar en modo manual', 'El proyecto conserva el periodo, el escenario climático, el punto opcional, los valores de referencia y los que has escrito. También guarda los ajustes del aguacero y las ediciones de Pd y Ccc por periodo. Puedes guardar un cálculo incompleto y terminarlo más tarde.'),
   ('Guardar consulta SNCZI', 'Guarda en <b>ConsultaMapasMaximos</b> o elige otra carpeta. En SNCZI e IC-5.2 se conserva la última divisoria calculada. Si usaste un MDT de 100 m, guardar el proyecto no inicia un cálculo a 5 m.'),
   ('Añadir un hidrograma al proyecto', 'En <b>Hidrograma ModClark</b>, abre el archivo de la cuenca, configura el episodio y pulsa <b>Guardar</b>. Elige el mismo nombre para actualizarlo. Usa otro nombre para comparar dos simulaciones. Cada archivo conserva un episodio, que puede incluir ambos modelos.'),
   ('Guardar imágenes de satélite', 'En <b>Satélite</b>, pulsa <b>Guardar satélite</b> para crear un <b>.hidrosatelite</b> independiente. Si aplicas el P₀ supervisado, guarda también la cuenca para recuperar ese umbral.'),
   ('Antes de guardar', 'Verifica coordenadas, resolución, caudales, geometría y estado de los recortes. Si el guardado muestra algún aviso, lee qué resultados ha podido conservar.'),
 ]),
 ('Abrir proyecto: identificación automática', [
   ('Primero se limpia el mapa', 'Guarda el trabajo que quieras recuperar. En cuanto pulses <b>Abrir</b>, HidroCAUMAX ejecutará <b>Limpiar capas</b>. Retirará sus resultados y referencias de QGIS antes de mostrar el selector. Se conservan las capas oficiales de CAUMAX, las capas ajenas y los archivos en disco.'),
   ('Elige el proyecto', 'Pulsa <b>Abrir</b> en la barra o en <b>Análisis de cuenca</b> de cierre libre. En <b>Ejemplos</b> están <b>Basturs</b>, <b>Arroyo Berrocal</b> y <b>Arroyo Villalobón</b>. Despliega sus valores de cálculo o recupera un <b>.hidrocuenca</b> o <b>.json</b> con <b>Abrir otro archivo…</b>.'),
   ('Cómo recuperar un cálculo manual', 'Selecciona la aplicación en <b>Abrir</b> de la barra superior. HidroCAUMAX reconoce el contenido, abre el formulario manual y recalcula con los datos guardados. Si elegiste un punto, vuelve a dibujar el círculo de 500 m. Pulsa <b>IC-5.2 Análisis Cuenca</b> para retomar el aguacero. Las consultas cartográficas auxiliares se actualizan al entrar en sus pestañas.'),
   ('Consultas SNCZI y aplicaciones con cuenca', 'Con el punto y el periodo recuperados, el <b>Método racional</b> calcula primero las variables intermedias y después el caudal. <b>Máximos</b> consulta el caudal del periodo seleccionado. Si el cálculo falla, revisa las capas. En una consulta vacía, elige el punto en el mapa.'),
   ('Qué abre cada ventana', 'En <b>Análisis Cuenca</b> recuperas las pestañas y el pluviograma de cálculo guardado. En <b>Hidrograma ModClark</b> recuperas los datos de cuenca y el episodio guardado (pág. 76). En <b>Satélite → Abrir proyecto</b>, elige un <b>.hidrocuenca</b> para usar su divisoria o un <b>.hidrosatelite</b> para recuperar las imágenes.'),
   ('Si cancelas o el archivo no es válido', 'La limpieza ya se ha realizado. Las capas retiradas no vuelven al mapa al cancelar el selector o al rechazar un archivo dañado. Puedes repetir <b>Abrir</b> y elegir otro archivo. Si la limpieza falla, el selector no se abre.'),
   ('Compatibilidad', 'Los archivos <b>.json</b> y <b>.caumax.json</b> antiguos siguen siendo legibles. Si solo contenían rutas, algunos resultados pueden requerir sus archivos originales. Para conservar una copia portable, comprueba los datos recuperados y vuelve a guardar como <b>.hidrocuenca</b>.'),
 ]),
 ('Informes, control de calidad y reproducibilidad', [
   ('Informe PDF', '<b>Informe (PDF)</b> recoge datos de la cuenca, gráficos, cartografía, indicadores e interpretaciones disponibles. Antes de compartirlo se debe comprobar el nombre del punto de cierre, periodo, unidades, resolución activa y procedencia de los datos.'),
   ('Estadística y figuras', 'La morfología e hipsometría se calculan sobre la superficie válida. La referencia de cada indicador, su unidad y su interpretación deben ser coherentes entre tabla, proyecto guardado y PDF.'),
   ('Rasters y validación', 'No se debe afirmar que un D8 es correcto solo porque existe un TIFF. Debe validarse su resolución, extensión, georreferenciación, códigos ESRI y coherencia con el MDT y el punto de cierre.'),
   ('Reapertura de resultados', 'Abre el proyecto desde otra carpeta. Comprueba la malla de cálculo, la cuenca mínima, las fuentes de Pd y P₀ y los cambios de las celdas que editaste. Si hay avisos, revísalos antes de repetir los cálculos.'),
 ]),
 ('Actualizar, limpiar y resolver incidencias', [
   ('Actualizar', 'Pulsa <b>Actualizar</b> en la barra o en el aviso de QGIS. El botón <b>HidroCAUMAX v.1.0</b> también busca actualizaciones y completa las capas de CAUMAX y las referencias de HidroCAUMAX. Si hay una actualización compatible, se descarga el paquete, se comprueba su integridad y se instala. Espera al aviso <b>Actualización de HidroCAUMAX completada</b>. Si hay un cálculo activo, termina o cancela el trabajo antes de volver a intentarlo.'),
   ('Limpiar en la barra principal', 'Se mantienen <b>CAUMAX_CAPAS</b>, <b>HidroCAUMAX · Capas de referencia</b> y el fondo de inicio activo, sea <b>Google Terrain</b> o <b>Relieve sombreado · Topónimos IGN</b>. Las demás capas se retiran de QGIS, incluidas las añadidas manualmente. Guarda antes las ediciones pendientes. En <b>Detalles</b> revisa las capas y los archivos vinculados dentro de <b>C:\\HidroCAUMAX</b>. <b>Limpiar y borrar</b> elimina esos archivos de forma irreversible. Se conservan los externos, los compartidos con capas que permanecen y los archivos ajenos a la operación. <b>Cancelar</b> conserva todo.<br/><b>Abrir</b> hace la <b>misma limpieza directa</b> que <b>Limpiar capas</b> de los diálogos. Mantiene los archivos en disco y las capas ajenas.'),
   ('Resolución de fallos', 'Si un MDT 5 m no genera productos, revisa cobertura, descargas, cierre, CRS y TauDEM. Si faltan direcciones, comprueba que la exportación ESRI D8 ha terminado. Si no aparece una capa WMS, comprueba red, zona, escala y visibilidad.'),
   ('Al comunicar un error', 'Indica la versión de QGIS y CAUMAX, las coordenadas X/Y, el CRS, la resolución, la acción ejecutada y el texto del aviso. Para un problema de D8, incluye también el umbral y si ocurrió durante la descarga, el cálculo o la exportación.'),
   ('Ayuda sin conexión', 'Abre <b>Ayuda → Manual de Usuario</b>. Pulsa <b>Abrir el índice</b> en la portada y elige un capítulo con un clic. También puedes usar el desplegable <b>Página</b>. <b>Abrir PDF</b> abre el documento con sus enlaces en el lector del equipo.'),
   ('Acerca de HidroCAUMAX', 'En <b>Ayuda → Acerca de HidroCAUMAX</b> verás <b>HidroCAUMAX v.1.0</b> con su logotipo, el autor, la categoría y los logotipos de GEA y UVa. La descripción contiene estas tres líneas.<br/>Herramientas complementarias para el plugin oficial CAUMAX v3.0 espaciales y temporales.<br/>Consulta de Mapas de Caudales Máximos en régimen Natural del SNCZI (Qci-n).<br/>Aplicación del Método Racional Modificado IC-5.2 (Qp-T).'),
 ]),
 ('Rampas de P₀ y Pd-T', [
   ('Catálogo de rampas', 'Las bandas reproducen las paletas disponibles en <b>Rampa</b>, de menor a mayor valor en milímetros. El capítulo <b>Rampas y escalas de los recortes</b> explica la elección de límites.'),
 ]),
]

def para(txt, style='body'):
    return Paragraph(txt.replace('P₀', 'P<sub>0</sub>'),
                     styles[style] if isinstance(style, str) else style)

def make_table(rows, headers=('Control', 'Función / destino')):
    body=[[para(escape(str(a)),'table'),para(escape(str(b)),'table')] for a,b in [headers, *rows]]
    obj=Table(body,colWidths=[145,347],hAlign='LEFT')
    obj.setStyle(TableStyle([
       ('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#DBEEF5')),
       ('LINEBELOW',(0,0),(-1,-1),0.4,colors.HexColor('#D6E4E9')),
       ('BOTTOMPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),5),
       ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6)]))
    return obj


class RainfallExample(Flowable):
    """Pluviograma de los seis intervalos del ejemplo manual, en milímetros."""
    def __init__(self):
        super().__init__()
        self.width, self.height = 480, 159
        self.hAlign = 'LEFT'

    def draw(self):
        canvas = self.canv
        canvas.setFont('HCMbold', 9)
        canvas.setFillColor(NAVY)
        canvas.drawString(0, 145, 'Precipitación por bloque (mm)')
        for level in (0, 5, 10):
            y = 24 + 9 * level
            canvas.setStrokeColor(colors.HexColor('#D6E4E9'))
            canvas.line(24, y, 480, y)
            canvas.setFillColor(GREY)
            canvas.setFont('HCM', 8)
            canvas.drawRightString(18, y - 3, str(level))
        for index, value in enumerate((2.09, 2.79, 4.66, 10.51, 3.43, 2.38)):
            x = 24 + 76 * index
            canvas.setFillColor(NAVY if index == 3 else BLUE)
            canvas.rect(x, 24, 75.5, 9 * value, stroke=0, fill=1)
            canvas.setFont('HCMbold', 9)
            canvas.drawCentredString(x + 38, 29 + 9 * value, f'{value:.2f}'.replace('.', ','))
            canvas.setFont('HCM', 8)
            canvas.setFillColor(GREY)
            canvas.drawCentredString(x + 38, 10, f'{index * 5}-{index * 5 + 5} min')


def external_rainfall_example():
    rows = [
        ('T (años)', 'Pd-CEDEX (mm)', 'Pd mín [mm]', 'Pd máx [mm]', 'Pd-Externo (mm)'),
        ('25', '61,07', '60', '62', ''),
        ('100', '77,87', '76', '79', '86,90'),
        ('500', '99,67', '97', '101', ''),
    ]
    table = Table(rows, colWidths=[68, 109, 94, 94, 115], rowHeights=20, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('FONTNAME', (0,0), (-1,-1), 'HCM'), ('FONTNAME', (0,0), (-1,0), 'HCMbold'),
        ('FONTSIZE', (0,0), (-1,-1), 9), ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'), ('TEXTCOLOR', (0,0), (-1,-1), NAVY),
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#DBEEF5')),
        ('BACKGROUND', (4,2), (4,2), colors.HexColor('#DCEEFF')),
        ('FONTNAME', (4,2), (4,2), 'HCMbold'),
        ('GRID', (0,0), (-1,-1), 0.4, colors.HexColor('#C4D8E0')),
    ]))
    return table


def moisture_example():
    rows = [
        ('Humedad', 'Umbral (mm)', 'Inicio', 'Escorrentía (mm)', 'Coeficiente', 'Porcentaje'),
        ('Normal', '8,27', '10 min', '5,25', '0,203', '20,30 %'),
        ('Suelo seco', '20,01', '15 min', '0,32', '0,013', '1,25 %'),
        ('Suelo húmedo', '3,65', '5 min', '12,19', '0,471', '47,12 %'),
    ]
    table = Table(rows, colWidths=[92, 75, 58, 103, 78, 74], rowHeights=23, hAlign='LEFT')
    table.setStyle(TableStyle([
        ('FONTNAME', (0,0), (-1,-1), 'HCM'), ('FONTNAME', (0,0), (-1,0), 'HCMbold'),
        ('FONTSIZE', (0,0), (-1,-1), 9), ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('ALIGN', (1,0), (-1,-1), 'CENTER'), ('TEXTCOLOR', (0,0), (-1,-1), NAVY),
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#DBEEF5')),
        ('LINEBELOW', (0,0), (-1,-1), 0.4, colors.HexColor('#D6E4E9')),
    ]))
    return table


def read_ramp_catalog():
    """Read literal palette definitions without requiring a QGIS runtime."""
    wanted = {'PO_RAMP_OPTIONS', 'PD_RAMP_OPTIONS', 'RAMP_DEFAULTS'}
    catalogs = {}
    for node in ast.parse(RAMP_SOURCE.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    catalogs[target.id] = ast.literal_eval(node.value)
    if set(catalogs) != wanted:
        raise ValueError('Faltan los catálogos de rampas P₀ y Pd-T del código.')
    return (catalogs['PO_RAMP_OPTIONS'], catalogs['PD_RAMP_OPTIONS']), catalogs['RAMP_DEFAULTS']


class RampCatalog(Flowable):
    """Show the exact source palettes with full, wrapped menu captions."""
    def __init__(self):
        super().__init__()
        self.catalogs, self.defaults = read_ramp_catalog()
        self.width = 492
        self.row_height = min(54, 554 / max(map(len, self.catalogs)))
        self.height = 32 + self.row_height * max(map(len, self.catalogs))

    def draw(self):
        canvas = self.canv
        titles = ('Umbral de escorrentía P0 (mm)', 'Precipitación Pd-T (mm)')
        for col, (kind, title, options) in enumerate(zip(('po', 'pd'), titles, self.catalogs)):
            x = col * 252
            canvas.setFont('HCMbold', 9)
            canvas.setFillColor(NAVY)
            canvas.drawString(x, self.height - 12, title)
            for row, (key, caption, palette) in enumerate(options):
                top = self.height - 28 - row * self.row_height
                caption = escape(caption)
                if key == self.defaults[kind]:
                    caption = f'<b>{caption}</b> · Predeterminada'
                label = para(caption, 'table')
                _width, height = label.wrap(235, 24)
                label.drawOn(canvas, x, top - height)
                stops = [colors.HexColor(value) for value in palette]
                y = top - 36
                for index in range(129):
                    position = index * (len(stops) - 1) / 128
                    start = min(int(position), len(stops) - 2)
                    fraction = position - start
                    left, right = stops[start], stops[start + 1]
                    color = colors.Color(*(a + (b - a) * fraction for a, b in
                        zip(left.rgb(), right.rgb())))
                    canvas.setFillColor(color)
                    canvas.rect(x + index * 235 / 129, y, 235 / 129 + .05, 12,
                                stroke=0, fill=1)
                canvas.setFont('HCM', 6.8)
                canvas.setFillColor(GREY)
                canvas.drawString(x, y - 9, 'Valor bajo')
                canvas.drawRightString(x + 235, y - 9, 'Valor alto')

class ManualDocument(SimpleDocTemplate):
    def afterFlowable(self, flowable):
        if hasattr(flowable, 'manual_anchor'):
            self.canv.bookmarkPage(flowable.manual_anchor)
            self.canv.addOutlineEntry(flowable.manual_title, flowable.manual_anchor)


def anchored_title(label, title, anchor, style='h1'):
    heading = para(escape(label), style)
    heading.manual_title = title
    heading.manual_anchor = anchor
    return heading


# El visor, las miniaturas y los destinos del PDF comparten esta secuencia.
# Las capturas son de la interfaz de QGIS. Cada grupo forma una lámina A4.
GUIDES = {
    'Modo Manual y punto de estudio': [
        ('Localizar el punto de estudio',
         'Abre <b>Modo Manual</b> bajo el logotipo GEA. Elige 100 años y deja <b>Sin cambio climático</b>. Pulsa <b>Seleccionar en mapa</b> y marca el centro en el mapa base, incluso fuera de la red de drenaje.',
         [('ic-01-circulo', 'El círculo de radio 500 m permite consultar la cartografía. Aquí se obtienen <b>Pd = 79 mm</b>, I1/Id = 10, βm = 1,50 y FT = 1,27. El área y Tc siguen vacíos.')],
         'El círculo es la zona de consulta. Introduce el área aportante real en km². Si ya conoces todos los datos, puedes completar el cálculo sin marcar un punto.'),
        ('Calcular el caudal de una cuenca de 3 km²',
         'Para reproducir el ejemplo, escribe <b>A = 3 km²</b> y <b>Tc = 0,50 h</b>. Sustituye la lluvia por 86,81 mm, indica P₀ = 8,27 mm y fija βm = FT = 1. Mantén el factor de torrencialidad en 10.',
         [('ic-02-racional', 'Comprueba la cadena de cálculo. La lluvia diaria corregida es <b>84,05 mm</b>. La intensidad de 51,72 mm/h mantenida media hora produce <b>25,86 mm</b>.')],
         'El resultado es <b>Q = 30,10 m³/s</b>. Si difiere, revisa las entradas manuales. Al borrar una sustitución, el campo vuelve a su valor calculado cuando hay datos suficientes.'),
    ],
    'Cambio climático y precipitación diaria': [
        ('Comparar lluvias para 10 y 100 años',
         'En <b>Lluvias Máximas (Pd-T)</b> busca la fila de 10 años e introduce <b>60 mm</b> en Pd-Externo. La fila de 100 años ya contiene los <b>86,81 mm</b> del formulario manual. Las celdas azules identifican las dos entradas externas.',
         [('ic-08-lluvias', 'Los rombos representan tus dos datos y la curva azul conserva la referencia CEDEX. Prueba la consulta inversa con 86,81 mm y observa dónde corta la curva.')],
         'La consulta de referencia no modifica el periodo asignado a cada dato. El Método Racional sigue usando 86,81 mm para 100 años aunque esa lluvia corresponda a otro periodo en la curva CEDEX.'),
    ],
    'Tabla Q-T e interpolación': [
        ('Distinguir el caudal de cálculo y la consulta',
         'Abre <b>Caudales Máximos (Qp-T)</b> y busca las dos filas con fondo azul. Todas las entradas del método son las mismas que en el ejemplo de 3 km². Solo cambia la precipitación de cada serie.',
         [('ic-09-caudales', 'En T = 10 años, las lluvias de 51 y 60 mm producen <b>13,03</b> y <b>17,07 m³/s</b>. En T = 100 años, las lluvias de 79 y 86,81 mm producen <b>26,19</b> y <b>30,10 m³/s</b>.')],
         'Para 100 años se adopta <b>30,10 m³/s</b>. La consulta sobre Qp-CEDEX sigue devolviendo 26,19 m³/s. Ocultar los rombos desde la leyenda solo cambia la representación.'),
    ],
    'Ejemplo con seis bloques de cinco minutos': [
        ('Leer un pluviograma con humedad normal',
         'En <b>Aguacero Bloques</b> elige duración Tc, seis bloques y máximo central. Conserva <b>Normal Po-II</b>. Comprueba que cada intervalo ocupa cinco minutos y que la lluvia total es de 25,86 mm.',
         [('ic-03-bloques', 'Al final del segundo bloque se acumulan 4,88 mm. Al final del tercero ya son 9,54 mm y se supera P₀ = 8,27 mm. Se muestran <b>0,04 mm</b> de escorrentía en ese intervalo.')],
         'El marcador se coloca al inicio del primer intervalo con escorrentía, en el minuto <b>10</b>. La suma de los incrementos de escorrentía alcanza <b>5,25 mm</b>.'),
        ('Repetir el aguacero con suelo húmedo',
         'Cambia únicamente <b>Humedad Antecedente</b> a <b>Suelo húmedo Po-III</b>. El umbral del cálculo SCS pasa a 8,27 × 0,4417 = <b>3,65 mm</b>. La intensidad de cada bloque permanece igual.',
         [('ic-05-humedo', 'Con 4,88 mm acumulados al final del segundo bloque ya se rebasa el umbral. El inicio se sitúa en el intervalo de 5 a 10 minutos. Se generan <b>12,19 mm</b> de escorrentía.')],
         'El volumen de escorrentía aumenta y el inicio se adelanta un bloque. El caudal del Método Racional sigue siendo <b>30,10 m³/s</b> porque esta selección afecta solo al cálculo SCS.'),
    ],
    'Aguacero Bloques: gráficas y exportación': [
        ('Leer la escorrentía de cada intervalo',
         'Vuelve a <b>Normal Po-II</b>. Pulsa en la leyenda para ocultar la precipitación y activar el coeficiente Ci. Lee las láminas Ei en el eje izquierdo y los cocientes Ei/Pi en el derecho. Las escalas se ajustan a las series visibles.',
         [('ic-04-coeficiente', 'En el bloque de 15 a 20 minutos, el más lluvioso, caen <b>10,51 mm</b> y se generan <b>2,57 mm</b> de escorrentía. Su coeficiente es aproximadamente <b>0,24</b>. En el último bloque solo caen 2,38 mm, pero el coeficiente ya alcanza <b>0,49</b>.')],
         'Para el aguacero completo, divide la escorrentía total entre la lluvia total. El recuadro azul muestra <b>C = 0,203 (20,30 %)</b>. Este resultado corresponde al conjunto de los seis intervalos.'),
        ('Comparar el hietograma y la curva IDF',
         'Vuelve a mostrar la lluvia y elige <b>Hietograma</b>. En un intervalo de cinco minutos, cada milímetro equivale a 12 mm/h. La tabla conserva las láminas en mm.',
         [('ic-06-hietograma', 'El bloque más intenso alcanza <b>126,09 mm/h</b> durante cinco minutos.'),
          ('ic-07-idf', 'Baja hasta <b>Función IDF</b>. Aquí D = Tc = 30 min y la intensidad media es <b>51,72 mm/h</b>.')],
         'La lámina del aguacero completo es 51,72 × 30 / 60 = <b>25,86 mm</b>. Cambia la duración D y comprueba la nueva posición del punto sin modificar Tc.'),
    ],
    'Suavizado, morfología y exportación de la cuenca': [
        ('Comprobar una divisoria a 2 m',
         'En este segundo ejemplo se utiliza una cuenca delimitada en el mapa. Selecciona el MDT de <b>2 × 2 m</b> y abre <b>Morfometría</b>. Verifica primero el área y la resolución.',
         [('mdt-01-morfometria', 'La tabla registra <b>4.515.538 celdas</b>. A 4 m² por celda, suman 18.062.152 m², unos <b>18,06 km²</b>. El perímetro sigue el contorno de la malla.')],
         'El tiempo de concentración del curso completo es <b>3,84 h</b>. El de 3,29 h corresponde al tramo central. Identifica el tramo antes de comparar tiempos.'),
    ],
    'Rásteres Morfología y Drenaje': [
        ('Geomorphons y las diez formas del relieve',
         'Abre <b>Morfometría</b> y marca <b>Geomorphons</b>. En QGIS despliega la leyenda de la capa. Busca una cumbre, sigue una cresta y observa cómo se ordenan las laderas y los valles respecto a la divisoria.',
         [('geomorphons-esquemas', 'Las flechas de los esquemas indican cómo favorece cada forma la dispersión o la concentración del agua. En el mapa, el borde rojo delimita la cuenca y el color interior identifica la forma local del relieve.')],
         'El radio de búsqueda equivale a cinco veces el ancho de celda. Con un MDT de 25 m es de <b>125 m</b>. Con uno de 5 m es de <b>25 m</b>. El cambio de escala puede reclasificar una misma posición. Contrasta la vista con el sombreado y el mapa de pendientes.'),
        ('Geomorphons en fotografías',
         'Compara la forma del terreno con los esquemas de la página anterior. Los colores y el orden de las diez clases coinciden en ambas figuras.',
         [('geomorphons-fotografias',
           '<b>Llanura y cumbre.</b> En la llanura el gradiente es pequeño. Desde la cumbre el agua puede alejarse en varias direcciones.<br/><br/>'
           '<b>Cresta y espolón.</b> La cresta separa dos vertientes. El espolón sobresale de la ladera y favorece la divergencia lateral del flujo.<br/><br/>'
           '<b>Hombro y pie de ladera.</b> En el hombro comienza un tramo más inclinado. Al pie se reduce la pendiente y puede depositarse sedimento.<br/><br/>'
           '<b>Ladera y vaguada.</b> En una ladera uniforme el agua se desplaza pendiente abajo. La concavidad de una vaguada favorece su concentración lateral.<br/><br/>'
           '<b>Valle y depresión.</b> El valle conduce el agua a lo largo del fondo entre vertientes. En una depresión cerrada puede producirse almacenamiento local.')],
         'Para contrastarlo en el mapa, activa <b>Dirección flujo D8</b> y compara cómo se orienta el flujo en vaguadas y valles.'),
    ],
    'Hipsometría y curvas de nivel': [
        ('Leer la distribución de alturas',
         'En <b>Altimetría</b>, recorre una barra del histograma para localizar esa franja. En la curva, el eje horizontal indica la superficie por encima de cada cota.',
        [('hipsometria-resaltado-vinculado', 'Pulsa la curva para leer la cota, el área por encima y el abscisado. El visor y QGIS señalan en amarillo el terreno hasta esa cota. La franja del histograma conserva su propio color y selección.'),
          ('hipsometria-vista-3d', 'El <b>Visor 3D</b> de la curva muestra el relieve de Basturs a ancho completo. Señala una cota en la curva para localizarla en la cuenca.')],
         'La forma convexa de meseta apunta a una cuenca joven. La forma en S indica madurez. Una forma cóncava puede indicar transición con tendencia aluvial. En mallas grandes, la vista previa de la cota puede usar una malla reducida. La franja del histograma usa los píxeles nativos del MDT.'),
    ],
    'Perfil longitudinal y selecciones en el mapa': [
        ('Del cierre a la cabecera del cauce',
         'La distancia se mide desde el cierre, situado a la izquierda. Mantén el mismo MDT y la misma divisoria al comparar las tres vistas del perfil longitudinal.',
         [('mdt-04-perfil-longitudinal', 'En Basturs, el curso mide <b>4,04 km</b>. El eje de altitud empieza en la cota del cierre, <b>620,89 m</b>.'),
          ('mdt-05-tramo-central', 'Marca <b>L10-85</b>. Los extremos amarillos delimitan el tramo central de <b>3,03 km</b>.'),
          ('mdt-06-pendientes', 'Marca <b>Pendiente</b>. El eje vertical pasa de altitud en metros a pendiente en m/m.')],
         'La pendiente media por celda del cauce completo es del <b>17,12 %</b> y la del tramo central del <b>14,62 %</b>.'),
    ],
    'Generar capas Esri-D8 y configurar el cálculo': [
        ('Preparar el drenaje sobre el MDT de 2 m',
         'En <b>Morfometría</b> revisa la pendiente del terreno y las direcciones predominantes. Pueden diferir de las pendientes longitudinales porque se estudia el conjunto de la cuenca.',
         [('mdt-07-relieve', 'Aquí la pendiente media del terreno es del 4,8 %. Marca las capas que quieras consultar y comprueba su posición respecto a la divisoria.'),
          ('mdt-08-capaspord8', 'En <b>Generar capas D8</b> confirma la resolución y el punto de cierre. Mantén <b>Automático</b> para el primer ensayo. Tras generar la red, comprueba los cauces y exporta los tres productos.')],
         'Compara el trazado con el relieve antes de adoptar la red. Una disminución del umbral de inicio de corriente incorpora cauces con menor área contribuyente.'),
    ],
    'Recortes de P₀ y Pd-T': [
        ('Elegir el umbral de una cuenca de 45,5 km²',
         'Abre <b>Umbral Po</b> con MDT de <b>25 m</b>. La captura histórica muestra tres fuentes. Para este ejemplo, elige <b>HidroCAUMAX CLC</b> y <b>HYSOGs</b> en <b>Aplicar</b>.',
         [('po-09-fuentes', 'Las medias son 22,85 mm a 100 m, 18,27 mm a 500 m y <b>17,30 mm</b> para el P₀ interno de 25 m. La mediana es 14 mm y el rango, de 8 a 31 mm.'),
          ('po-02-clases', 'Cada fila agrupa celdas que comparten suelo, uso y, cuando procede, pendiente y laboreo. La media pondera la superficie de cada clase.'),
          ('po-03-interpretacion', 'Lee la interpretación para identificar el grupo dominante y el área sensible a la pendiente.')],
         'Al cambiar la resolución del MDT, revisa la nueva divisoria y la tabla que HidroCAUMAX vuelve a calcular sobre esa malla.'),
        ('Ajustar el cultivo y el sentido del laboreo',
         'Pulsa <b>Ajustar uso y laboreo…</b>. CLC2000 puede reunir bajo un código varios usos de la tabla SNCZI. Contrasta los supuestos iniciales con los cultivos de la cuenca.',
         [('po-04-selector', 'El código CLC 211 parte de cereales de secano. Para CLC 243 se supone secano con vegetación natural o seminatural. Puedes cambiar la equivalencia de cada código.'),
          ('po-05-laboreo', 'Donde la tabla distingue laboreo, <b>R</b> sigue la máxima pendiente y <b>N</b> sigue las curvas de nivel. La opción inicial para cereal de secano en pendientes ≥ 3 % es R.')],
         'En el grupo C del ejemplo, los cereales tienen P₀ = 14 mm por debajo del 3 % y P₀ = 10 mm con R a partir del 3 %. La indicación R/N significa que ambos sentidos tienen el mismo umbral.'),
        ('Comparar el recorte y la franja exterior',
         'Marca la fuente interna y pulsa <b>Recortar</b>. Compara la cuenca estricta, a la izquierda, con el resultado al activar <b>Buffer</b>, a la derecha.',
         [(('po-06-mapa', 'po-10-franja'), 'A 25 m, los 500 m iniciales de franja equivalen a 20 anchuras de celda. La franja ayuda a inspeccionar el entorno sin aumentar el área aportante.'),
          ('po-08-tooltip', 'Deja el puntero un segundo sobre una celda del ráster interno. Esta celda de 625 m² pertenece al grupo C, uso 21100, pendiente ≥ 3 % y laboreo R. Le corresponden <b>10 mm</b>.')],
         'La superficie de una celda y la de su clase son distintas. Todas las celdas de esta clase dentro de la cuenca suman <b>9,86625 km²</b>, el 21,684 % del área.'),
        ('Localizar un grupo, un uso o una pendiente',
         'Pulsa en el grupo <b>C</b> de la tabla. QGIS destaca en magenta las celdas de ese grupo. Después pulsa en la descripción de <b>Tierras de labor en secano (cereales)</b> dentro del mismo grupo.',
         [(('po-12-grupo-C', 'po-07-resalte'), 'A la izquierda, el grupo C ocupa el 98,6 % de la cuenca. A la derecha, el uso 21100 dentro del grupo C incluye las dos clases de pendiente.'),
          ('po-11-resalte-pendiente', 'Pulsa en la fila de pendiente para aislar las celdas de esa clase. Repite el clic para retirar el resaltado. El valor de cada píxel permanece intacto.')],
         'Puedes localizar una clase aunque el recorte interno no estuviera visible. Consultar el mapa no cambia por sí solo la fuente elegida para el Método Racional.'),
    ],
    'Editar celdas desde el mapa y la tabla': [
        ('Asignar un umbral a una zona quemada',
         'En <b>Editar → Selección por celdas</b>, marca una celda del grupo C. Pulsa <b>Asignar valor…</b> y elige <b>Tablas CLC-SNCZI</b> en el selector de operaciones.',
         [('po-editar', 'Comprueba el número de celdas seleccionadas y el umbral anterior. Puedes buscar por código o descripción.'),
          ('po-quemadas', 'Escribe <b>zonas quemadas</b>, localiza el código 33400 y pulsa el valor de la columna C. La casilla seleccionada muestra <b>6 mm</b>.')],
         'Comprueba el grupo antes de pulsar <b>Aplicar</b>. Guarda la copia y revisa cómo ha cambiado el umbral medio de la cuenca.'),
    ],
}

PORTABLE = ('Trasladar un proyecto a otro equipo', [
    ('1. Revisa las capas de cálculo',
     'En <b>Configurar capas de cálculo</b> de CAUMAX comprueba las seis lluvias de 2, 5, 10, 25, 100 y 500 años, el MDT, las direcciones de flujo, el umbral P₀ y el factor de torrencialidad. Anota también la <b>cuenca mínima de cálculo</b>.'),
    ('2. Guarda desde el diálogo que tengas abierto',
     'Los botones de guardado de la aplicación o consulta generan un proyecto <b>.hidrocuenca</b>. El archivo reúne la información consultada y generada, los resultados y los recortes y ediciones guardados. Confirma los cambios pendientes del editor antes de guardar.'),
    ('3. Comprueba qué viaja en el archivo',
     'El proyecto incluye los <b>archivos originales completos de las capas de cálculo personalizadas</b>. Por ejemplo, si usaste tu propio MDT y tu propio ráster de direcciones, se incluyen ambos en toda su extensión. Comprueba el espacio disponible si son grandes.'),
    ('4. Copia el archivo y vuelve a abrirlo',
     'En el equipo de destino, abre <b>Abrir</b> y elige el archivo copiado. HidroCAUMAX recupera la selección de capas y la cuenca mínima. Verifica los datos en el diálogo de configuración antes de iniciar otro cálculo.'),
    ('5. Distingue los resultados guardados de una nueva consulta',
     'Las capas predeterminadas proceden del <b>CAUMAX instalado</b>. Instala los complementos que necesites en el equipo de destino. Para pedir datos nuevos de servicios en línea hace falta conexión. Los archivos JSON antiguos solo permiten recuperar lo que se guardó en su día.'),
])

GUIDES_BY_TITLE = {}
expanded = []
for chapter in CHAPTERS:
    expanded.append(chapter)
    for title, intro, images, note in GUIDES.get(chapter[0], []):
        GUIDES_BY_TITLE[title] = (intro, images, note)
        expanded.append((title, []))
    if chapter[0] == 'Guardar cierres, divisorias y aplicaciones':
        expanded.append(PORTABLE)
CHAPTERS = expanded


class Contents(Flowable):
    """Una zona de enlace por capítulo en orden de lectura, también en el visor Qt."""
    def __init__(self, names):
        super().__init__()
        self.width, self.height = 482, 663
        self.names = names

    def draw(self):
        canvas = self.canv
        rows = (len(self.names) + 1) // 2
        step = self.height / rows
        style = ParagraphStyle('toc', parent=styles['index'], fontSize=8.5, leading=min(9.6, step / 2 - .25))
        for i, title in enumerate(self.names):
            col, row = divmod(i, rows)
            x, y = col * 245, self.height - (row + 1) * step
            if row % 2 == 0:
                canvas.setFillColor(colors.HexColor('#EDF5F8'))
                canvas.rect(x, y, 237, step, stroke=0, fill=1)
            canvas.setFillColor(BLUE)
            canvas.setFont('HCMbold', 9)
            canvas.drawString(x + 5, y + step / 2 - 3, f'{i + 3:02d}')
            if title == 'Erosividad de la lluvia: Factor R - USLE (INES, 25x25m)':
                title = 'Erosividad de la lluvia · Factor R (INES)'
            line = Paragraph(escape(title).replace('P₀', 'P<sub rise="2">0</sub>'), style)
            _, h = line.wrap(210, step)
            if h > step:
                raise ValueError(f'No cabe en el índice: {title}')
            line.drawOn(canvas, x + 23, y + (step - h) / 2)
            canvas.linkRect('', f'chapter-{i+1}', (x, y, x + 237, y + step),
                            relative=1, thickness=0)


class Guide(Flowable):
    """Ajusta las capturas sin deformarlas ni cortar las ventanas de QGIS."""
    def __init__(self, intro, images, note):
        super().__init__()
        self.width, self.height = 482, 665
        self.intro = para(intro)
        self.note = para(note)
        caption = ParagraphStyle('caption', parent=styles['body'], fontSize=10.4,
                                 leading=14, textColor=NAVY)
        self.groups = []
        # Las dos láminas de diez geoformas necesitan todo el ancho imprimible.
        self.figure_width = 544 if images[0][0] in ('geomorphons-esquemas', 'geomorphons-fotografias') else self.width
        for files, text in images:
            names = (files,) if isinstance(files, str) else files
            pictures = [Image(str(FIGURES / (name + '.png'))) for name in names]
            self.groups.append((pictures, para(text, caption)))

    def draw(self):
        canvas, w = self.canv, self.width
        _, head = self.intro.wrap(w, self.height)
        _, tail = self.note.wrap(w - 26, self.height)
        y = self.height - head
        self.intro.drawOn(canvas, 0, y)
        available = y - tail - 24
        gap = 12
        sizes = []
        for pictures, caption in self.groups:
            _, h = caption.wrap(w, available)
            cell = (self.figure_width - gap * (len(pictures) - 1)) / len(pictures)
            natural = min((cell * pic.imageHeight / pic.imageWidth for pic in pictures))
            # Las imágenes pequeñas se mantienen cerca de su escala de lectura.
            natural = min(natural, min(pic.imageHeight for pic in pictures) * .75)
            sizes.append((cell, natural, h))
        room = available - sum(h + 7 for _, _, h in sizes) - gap * (len(sizes) + 1)
        if room < 120:
            raise ValueError('Texto demasiado largo para la lámina')
        # Los paneles de dos mapas deben poder leerse a una escala parecida
        # a la de un mapa a toda página. Se limita la altura del más grande.
        if any(len(pictures) > 1 for pictures, _ in self.groups):
            limit = room / len(sizes)
            sizes = [(cell, min(limit, natural), h) for cell, natural, h in sizes]
        scale = min(1., room / sum(natural for _, natural, _ in sizes))
        for (pictures, caption), (cell, natural, h) in zip(self.groups, sizes):
            target = natural * scale
            y -= target + gap
            for i, pic in enumerate(pictures):
                pic.drawHeight = target
                pic.drawWidth = target * pic.imageWidth / pic.imageHeight
                x = (w - self.figure_width) / 2 + i * (cell + gap) + (cell - pic.drawWidth) / 2
                pic.drawOn(canvas, x, y)
                canvas.setStrokeColor(colors.HexColor('#CBDBE0'))
                canvas.setLineWidth(.55)
                canvas.rect(x, y, pic.drawWidth, target, stroke=1, fill=0)
            y -= h + 7
            caption.drawOn(canvas, 0, y)
        y -= tail + 24 + gap
        canvas.setFillColor(colors.HexColor('#EAF5F0'))
        canvas.rect(0, y, w, tail + 24, fill=1, stroke=0)
        canvas.setFillColor(colors.HexColor('#226E57'))
        canvas.rect(0, y, 3, tail + 24, fill=1, stroke=0)
        self.note.drawOn(canvas, 14, y + 12)


ADDITIONS = application_pages() + hydrograph_pages() + hydraulics_pages() + siose_pages()
ADDITIONS.append(('Cuenca hidrográfica con cierre libre', [
    para('<b>Supervisado · Resolución adaptativa</b> explora a 100 m o pasa a 200 o 500 m según el coste. Hasta 50 km² propone el cierre a 25 m. Por encima usa la malla explorada.'),
    para('Paso 1. Localiza en el mapa principal de QGIS el sector de estudio.', 'h2'),
    para('Pulsa <b>Delineado Cuenca</b>. En el selector, <b>Vista inicial</b> encuadra la Península.'),
    para('<b>Clasificación Cuencas</b> empieza en <b>No</b>. Tramos en cian y subcuencas en rosa. Si falla <b>Google Terrain</b>, se activa <b>Relieve sombreado · Topónimos IGN</b> sin mover la vista en <b>EPSG:25830</b>.'),
    para('En <b>Sentinel-2</b>, fija la <b>Fecha final</b> y los <b>Días de búsqueda</b> hacia atrás (1 a 90, por defecto 15). <b>Imagen</b> propone la fecha UTC más reciente. El catálogo se actualiza al cambiar el intervalo o la zona visible (hasta 400 km de lado).'),
    para('<b>Paso 2.</b> Usa <b>Con el ratón</b>, <b>Coordenadas</b> o <b>SHP punto</b>.<br/>«Desplazamiento activo. Pulsa el botón "Con el ratón" para marcar el cierre»'),
    para('<b>Esc</b> activa <b>Desplazar</b> y <b>Borrar</b> prepara otro cierre. Con una cuenca delineada, <b>Análisis Cuenca</b> reabre el análisis tras pulsar <b>Cerrar</b>. <b>SHP punto</b> marca el cierre temporalmente.'),
    Image(str(FIGURES / 'cierre-libre-qgis.png'), width=360, height=360*502/1466),
    para('Revisa el cauce y confirma', 'h2'),
    para('Desde una celda lateral, el D8 busca un cauce con mayor aporte. <b>Revisar cierre</b> abre bajo la barra de avance, a la derecha. Arrastra sus bordes o esquinas para redimensionar. La línea amarilla une el clic y el cierre. Ajusta con <b>Aguas arriba</b> o <b>Aguas abajo</b> y pulsa <b>Aceptar cierre</b>.'),
    para('Cambia la resolución en Análisis de cuenca', 'h2'),
    para('Elige <b>500x500m, 100x100m, 25x25m, 5x5m o 2x2m</b>, o <b>200x200m</b> si partes de MDT500. Los 100 m promedian <b>4 × 4</b> celdas del MDT25. El refinado exige al menos ocho celdas. A 25 m, una ventana fina requiere cobertura completa y un solape del 90 % de ambas divisorias.'),
    para('En <b>MDT de base</b>, <b>Cuencas pequeñas, a partir de MDT05</b> calcula el D8 con cotas nativas de 5 m. Pulsa <b>i</b> para comparar métodos en la guía compacta.'),
    para('QGIS muestra la divisoria y el curso principal del MDT activo, también al reabrir una cuenca antigua. El complemento retira el relieve heredado y reintenta borrar sus archivos bloqueados.'),
]))
closing_analysis_note_style = ParagraphStyle(
    'closing-analysis-note', parent=styles['body'], fontSize=10.4, leading=14, spaceAfter=6)
closing_analysis_notes = [para(text, closing_analysis_note_style) for text in (
    'El análisis se abre a la derecha junto al mapa con la anchura de <b>Cuenca delineado</b>. Recorre la tabla con la rueda. <b>Ctrl+C</b> copia la selección y <b>Copiar tabla</b> incluye encabezados.',
    '<b>Automático Pfastetter MITECO</b> suma los tramos D8 desde las cabeceras oficiales, cuenta una vez los comunes y divide por el área. Si falla el ajuste, usa el umbral recomendado. En <b>Morfología</b>, <b>Umbral inicio de cauce</b> fija el área en km² con dos decimales.',
    'Bajo <b>Tabla perfil longitudinal</b>, marca un ráster. QGIS muestra la clase señalada y <b>Visor 3D</b> presenta el ráster completo con la misma rampa.',
    '<b>Nuevo cierre</b> retira el delineado y abre el selector. Conserva exportaciones y capas compartidas. <b>Escena 3D</b> está junto a <b>2x2m</b>.',
    'En la red negra (10–50 km²), <b>Método Racional</b> se habilita con menos de 50 km² delineados. <b>Consulta de máximos</b> abre SNCZI y perfil en la red violeta (>50 km²).',
)]
closing_analysis_view = Table([[
    Image(str(FIGURES / 'caudal-cierre-libre.png'), width=230, height=230 * 1080 / 740),
    closing_analysis_notes,
]], colWidths=(254, 229))
closing_analysis_view.setStyle(TableStyle([
    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ('LEFTPADDING', (0, 0), (0, 0), 0),
]))
ADDITIONS.append(('Del cierre libre al caudal y al hidrograma', [
    para('<b>Resolución MDT</b> recalcula la divisoria y el curso principal. <b>Edición de la Divisoria</b> usa la misma tipografía y adapta sus filas al ancho. <b>Contorno</b> y <b>Malla</b> empiezan marcados. Al 100 %, <b>Transparencia</b> oculta el relleno. El cierre y su EPSG siguen a <b>Suavizado</b>, con <b>Grado</b> debajo. <b>Cancelar delineado</b> recupera el MDT anterior. <b>Visor 3D</b> abre la exploración morfológica de la cuenca.'),
    para('La tabla de <b>Morfología</b> reúne 23 parámetros. Área, perímetro, L y L10-85 tienen cuatro decimales. <b>H</b> es Hmáx menos el Hmín elegido en <b>Altimetría</b>. <b>J</b> es H/L en m/m. <b>J<sub>L</sub></b> y <b>J10-85</b> promedian las pendientes del cauce completo y central. <b>S</b> promedia los máximos descensos D8 en %. Las depresiones aportan cero y solo entran celdas con ocho vecinas válidas. <b>Densidad de Drenaje</b> muestra entre corchetes la fuente oficial o el umbral aplicado.'),
    closing_analysis_view,
    para('En Artana, elige T = 25 años en <b>Lluvias Máximas</b> y MITECO en <b>Umbral Po</b>. Pulsa <b>Qp · Método Racional → Usar cuenca delineada</b> en la barra. La prueba dio <b>17,42 m³/s</b> con Pd = 175,64 mm y P₀ = 8,10 mm. Si cambias la lluvia, el período o el P₀, abre de nuevo el cálculo.'),
    para('Para simular el episodio, pulsa <b>Hidrograma</b> y elige lluvia sintética o manual. Para estudiar un incendio, pulsa <b>Satélite</b>. Mientras el análisis esté abierto, ambos accesos de la barra general también utilizan esa cuenca.'),
]))
ADDITIONS.append(('Visor 3D', [
    para('En <b>Cuenca delineado</b>, el menú empieza por <b>Pfafstetter · MITECO</b>, <b>Altimetría</b> e <b>Hipsometría</b>. Siguen <b>Pendiente</b>, <b>TRI</b>, <b>TPI</b>, <b>Geomorphons</b> y <b>Dirección flujo D8</b>.'),
    Image(str(FIGURES / 'morfologia-avanzada.png'), width=237, height=237 * 760 / 1060),
    para('<para align="center">Basturs · Perfil longitudinal sobre un MDT de 5 m.<br/>El intervalo automático de las curvas de nivel es de 100 m.</para>', 'small'),
    para('Define las franjas y las curvas de nivel', 'h2'),
    para('Ajusta <b>Amplitud</b> en el gráfico de origen de <b>Altimetría</b> o de <b>Rásteres Morfología y Drenaje</b>. En el visor, las <b>Curvas de nivel</b> empiezan activadas. El <b>Intervalo</b> inicial se calcula con el desnivel. Marca <b>Etiquetas</b> para rotular las cotas.'),
    para('Desde un gráfico, elige la malla en <b>MDT</b>. La segunda fila incluye la vista, el fondo e <b>Informe PDF</b>. En el perfil longitudinal, abre la tabla con <b>Resultados</b>.'),
    para('En <b>Fondo</b>, elige <b>Relieve de la cuenca</b>, Google Satellite, Google Relief, Sentinel-2 o <b>Sin fondo</b>. El visor general ofrece también <b>Relieve de la zona</b> y <b>Relieve sombreado multidireccional</b>.'),
    para('Arrastra con el botón derecho para girar o activa <b>Voltear en 3D</b> y arrastra con el izquierdo. Pulsa <b>Encajar</b> para centrar la cuenca completa. La rueda acerca o aleja el relieve.'),
    para('Explora el mapa, el gráfico y la tabla', 'h2'),
    para('En Altimetría, Hipsometría y Perfil longitudinal, el visor del gráfico enlaza con QGIS. Con <b>Desplazar mapa</b>, pulsa para fijar un punto. <b>Esc</b> pausa el enlace.'),
    para('En <b>Geomorphons</b>, compara las diez formas del relieve en ha, m² o porcentaje. El cálculo usa ocho direcciones, un radio de cinco celdas y 1° de planitud.'),
    para('En <b>Pfafstetter · MITECO</b>, <b>Entorno WMS</b> muestra los ríos cercanos. Las geometrías WFS se recortan a la divisoria para medir el tramo interior.'),
    para('<b>Estadísticos</b> resume media, mediana, extremos, P90 y P25. Altimetría e Hipsometría usan la cota mínima elegida en el análisis. Para <b>Interpretación IA</b>, Pollinations recibe un resumen numérico.'),
]))
ADDITIONS.append(('Umbrales y exportaciones de morfología', [
    para('En el <b>Visor 3D</b> general de <b>Cuenca delineado</b>, <b>Informe PDF</b> está junto a <b>Resolución MDT</b> en la primera fila. <b>Resultados</b> pliega la tabla, los estadísticos y la interpretación IA.'),
    Image(str(FIGURES / 'morfologia-umbrales.png'), width=360, height=360 * 760 / 1060),
    para('<para align="center">Basturs · desde 1100 m se resaltan en amarillo claro 49,008 ha, el 15,76 % de la superficie válida.</para>', 'small'),
    para('1. Consulta una superficie o un elemento', 'h2'),
    para('Marca <b>Umbral ≥</b> e indica el valor. El visor limpia la selección anterior y calcula las hectáreas y el porcentaje válido sobre el MDT de análisis, sin cambiar la amplitud de clase.'),
    para('En IC-5.2 y SNCZI, <b>Dimensiones</b> compara anchuras. En <b>Geomorphons</b>, elige la superficie o el porcentaje válido por forma. En <b>Pfafstetter · MITECO</b>, elige el área de subcuenca o la longitud de cauce dentro de la divisoria.'),
    para('La gráfica marca el umbral y las vistas 2D y 3D resaltan la selección, también en el GeoTIFF vinculado. Desmarca <b>Umbral ≥</b> para retirar el resaltado. QGIS conserva el encuadre.'),
    para('<b>Buffer</b> empieza en 1 km. En <b>Fondo → Sentinel-2</b>, <b>Antes</b> y <b>Después</b> empiezan en 15 y 0 días. <b>Imagen</b> lista las fechas UTC de la zona visible y conserva la selección mientras siga disponible. El límite es de 90 días, incluida la fecha elegida.'),
    para('2. Guarda la vista y los datos', 'h2'),
    para('Haz clic derecho sobre el dibujo y pulsa <b>Guardar imagen</b> para exportar el PNG al triple de resolución. <b>Informe PDF</b> guarda el informe de morfología.'),
    para('Si eliges un <b>MDT de exportación</b> más fino de 25 o 5 m, se recalcula la morfología, tabla, gráfica e imagen a la resolución seleccionada antes de guardar.'),
]))
ADDITIONS.append(('Lluvias y cambio climático en cierre libre', [
    para('Usa la divisoria activa para comparar la lluvia histórica y los escenarios de cambio climático antes de abrir el Método racional.'),
    para('1. Revisa la precipitación de la cuenca', 'h2'),
    para('En <b>Lluvias Máximas (Pd-T)</b>, elige T para consultar la media, por ejemplo <b>Pd(T25) = 96,76 mm</b>. Introduce una lluvia para consultar T, por ejemplo <b>T = 29 años</b>. En <b>Pd vs. T</b>, pulsa una entrada de la leyenda a la derecha para mostrar u ocultar su serie. Usa el botón derecho del ratón para <b>Exportar XLS</b>.'),
    para('Guarda en HidroMET el proyecto <b>.json</b> desde <b>Ajuste F.D. Extremos</b> con los cuantiles calculados. Pulsa <b>Abrir HidroMET</b> debajo de <b>Pd-Externo (mm)</b> y elige el ajuste. Los pares guardados rellenan las celdas vacías de los periodos coincidentes. Las consultas y la gráfica comparan CEDEX y Externo por separado.'),
    para('2. Compara las alternativas de cambio climático', 'h2'),
    para('Para un periodo de 10 a 500 años, compara los dos escenarios RCP y los tres horizontes Ccc. Comprueba la superficie con dato oficial y la parte estimada. Selecciona una fila y pulsa <b>Aplicar Ccc al Método Racional</b>, junto a <b>Restaurar Ccc</b>. Si cambias de periodo, elige de nuevo el escenario.'),
    para('3. Calcula y contrasta el resultado', 'h2'),
    para('Pulsa <b>Método Racional</b> si la red negra habilita el botón o elige <b>Qp · Método Racional → Usar cuenca delineada</b> en la barra. Comprueba Ccc, la lluvia corregida y el caudal. El formulario vinculado se actualiza al recibir cambios válidos en Pd, P₀, I1/Id o Ccc. Para volver al dato histórico, pulsa <b>Restaurar Ccc = 0,00 %</b>.'),
    para('Ejemplo de Artana con MDT25', 'h2'),
    para('Con cierre en X = 734615 m e Y = 4420838 m (ETRS89 / UTM 30N), la divisoria tiene 0,76625 km². Para T = 25 años y P₀ = 8,10 mm, la lluvia de partida es 175,64 mm y el caudal es 17,42 m³/s.'),
    para('Al elegir RCP8.5 para 2071–2100, la tasa de la prueba es +13,16 %. La lluvia corregida alcanza 198,74 mm y el caudal asciende a 20,20 m³/s. Este escenario sirve para practicar la comparación. Elige el que corresponda a tu estudio.'),
    para('El proyecto <b>.hidrocuenca</b> conserva la selección para el siguiente cálculo y el último caudal calculado con sus datos de partida. Si cambias la selección, vuelve a calcular para actualizar el caudal.'),
]))
ADDITIONS.append(('Un proyecto desde la divisoria hasta el hidrograma', [
    para('Pulsa <b>Delineado Cuenca</b> y marca el cierre. Espera a que termine el cálculo. En Análisis de cuenca comprueba el área, el MDT, las pendientes, el curso principal y la lluvia. Mantén abierto este análisis mientras trabajas.'),
    para('Accesos desde la barra de QGIS', 'h2'),
    para('Desactiva <b>Suavizada</b> para usar la divisoria D8. En <b>Qp · Método Racional</b>, elige la opción verde claro, por ejemplo <b>Usar cuenca delineada · 3,11 km² · MDT25m</b>. El menú muestra dos decimales y admite hasta 50 km² antes de redondear. El cálculo de CAUMAX exige menos de 50 km². <b>Qci-n · SNCZI</b> abre la consulta de máximos.'),
    para('Al elegir <b>Usar cuenca delineada</b>, el formulario utiliza la divisoria activa y oculta la fila de delineación D8 («Cuenca delineada · 25 m» en el ejemplo). En <b>Punto de cálculo</b>, los campos X e Y muestran dos decimales. El cálculo usa las coordenadas exactas del cierre.'),
    para('Lluvia y cálculo del caudal', 'h2'),
    para('Elige el período en <b>Lluvias Máximas</b>. En <b>Método racional</b> puedes usar la lluvia de la cuenca o importar una estación de HidroMET. El proyecto conserva el ajuste y la elección. La edición manual de una lluvia de estación solo afecta a ese período. La tabla del CEDEX se mantiene independiente.'),
    para('En el formulario del Método racional, <b>Guardar</b> guarda el proyecto de origen. <b>Análisis Cuenca</b> cierra el formulario modal y te devuelve a la misma divisoria. En <b>Consulta de máximos</b>, los caudales del SNCZI corresponden a la celda del punto elegido. Se guardan aparte del caudal calculado. Puedes volver a consultar las capas.'),
    para('Satélite y simulación', 'h2'),
    para('Desde <b>Satélite</b>, aplica el P₀ supervisado al análisis que coincide en cierre, MDT y contorno. Abrir únicamente el archivo de cuenca en Satélite permite consultar la cuenca. Para modificarla, abre también su análisis. Guarda las imágenes y la revisión en el proyecto de satélite.'),
    para('Desde <b>Escorrentía SCS</b>, pulsa <b>Guardar pluviograma</b> en cualquiera de los dos modos. En <b>Hidrograma ModClark</b>, fija la fecha y hora de inicio y selecciona el CSV con <b>Abrir pluviograma</b>. Revisa el P₀ y guarda el episodio en el mismo <b>.hidrocuenca</b> para recuperar la simulación.'),
    para('Con <b>Guardar divisoria</b> puedes exportar el contorno, el punto indicado y el cierre. Si se puede verificar la malla, se incluyen la fila y la columna del MDT.'),
]))
TITLE_NAMES = ['Portada', 'Índice'] + [name for name, _, *rest in CHAPTERS + ADDITIONS]
story = [
    Spacer(1, 20),
    anchored_title('HidroCAUMAX v.1.0', 'Portada', 'cover', 'title'),
    para('Manual integral de usuario', 'h1'),
    para('Cuenca hidrográfica, SNCZI, Método Racional, Satélite e Hidrograma en QGIS.'),
    Spacer(1, 10),
    Table([[Image(str(FIGURES / filename), width=236, height=236 * 1310 / 1328)
            for filename in ('po-06-mapa.png', 'po-11-resalte-pendiente.png')]],
          colWidths=[244, 244], style=[('LEFTPADDING', (0, 0), (-1, -1), 0)]),
    Spacer(1, 4),
    para('Umbral de escorrentía a 25 m y selección de una clase de pendiente en la misma cuenca.', 'small'),
    Spacer(1, 12),
    para('Ejercicios con la aplicación', 'h2'),
    para('Calcula el caudal de una cuenca de 3 km². Distribuye una lluvia de 30 minutos en seis bloques y compara la escorrentía para tres condiciones de humedad.'),
    para('Compara IGME-Permeabilidad con HYSOGs y revisa cómo cambia el P₀ tras un incendio. Guarda un episodio de Clark o ModClark con lluvia manual y recupera el aguacero sintético de la misma cuenca.'),
    Spacer(1, 6),
    para('JM Diez-Hernández', 'h2'),
    para(f'Edición {PUBLIC_VERSION} · Revisión {REVISION} · {REVIEW_DATE}', 'index'),
    Spacer(1, 15),
    para('<link href="#contents" color="#006F9B"><u>Abrir el índice</u></link>', 'index'),
    PageBreak(),
    anchored_title('Índice', 'Índice', 'contents'),
]
story.append(Contents(TITLE_NAMES[2:]))
for num, (name, entries, *tables) in enumerate(CHAPTERS, 1):
    story.append(PageBreak())
    story.append(anchored_title(name, name, f'chapter-{num}'))
    if name in GUIDES_BY_TITLE:
        story.append(Guide(*GUIDES_BY_TITLE[name]))
        continue
    if name == 'Rampas de P₀ y Pd-T':
        story.append(RampCatalog())
        story.append(Spacer(1, 8))
    for key,body in entries:
        story.append(para(escape(key),'h2'))
        if key in MANUAL_BARS:
            bar = Image(str(FIGURES / MANUAL_BARS[key]))
            bar.drawWidth = min(480, bar.imageWidth * .90)
            bar.drawHeight = bar.imageHeight * bar.drawWidth / bar.imageWidth
            bar.hAlign = 'LEFT'
            story.extend([bar, Spacer(1, 6)])
        if body: story.append(para(body))
        if name == 'Ejemplo con seis bloques de cinco minutos' and key.startswith('2.'):
            story.append(RainfallExample())
        if body is None and name == 'Consultar los cuantiles Pd y el período T':
            story.append(external_rainfall_example())
        elif body is None and name == 'Ejemplo con seis bloques de cinco minutos':
            story.append(moisture_example())
        elif body is None and tables:
            headers = {
                'Método Racional: variables y colores': ('Variable', 'Origen y cálculo'),
                'Método Racional IC-5.2 en modo normal': ('Posición', 'Acciones disponibles'),
                'Modo Manual y análisis IC-5.2': ('Fondo', 'Campos'),
                'Aguacero Bloques: entradas y duración': ('Análisis', 'Datos del aguacero'),
                'Escorrentía SCS y humedad antecedente': ('Opción', 'Umbral de cálculo H'),
            }.get(name, ('Control', 'Función o destino'))
            table = make_table(tables[0], headers)
            if name == 'Modo Manual y análisis IC-5.2':
                table.setStyle(TableStyle([
                    ('BACKGROUND', (0,1), (0,1), colors.HexColor('#eaf4ff')),
                    ('BACKGROUND', (0,2), (0,2), colors.HexColor('#ffe0b2')),
                ]))
            story.append(table)
            story.append(Spacer(1,5))

    if name == 'Introducción y alcance':
        story.append(para('Accesos rápidos a las novedades', 'h2'))
        for target, label in [
            ('Cuenca hidrográfica con cierre libre', 'Delimitar la cuenca desde el mapa de QGIS'),
            ('Del cierre libre al caudal y al hidrograma', 'Usar la misma divisoria en los demás cálculos'),
            ('Visor 3D', 'Explorar anchuras, altitud, pendiente, TRI y cuencas Pfafstetter'),
            ('Lluvias y cambio climático en cierre libre', 'Comparar escenarios del CEDEX en la divisoria activa'),
            ('Método Racional IC-5.2 en modo normal', 'Calcular una cuenca pequeña fuera de la red negra con MDT25'),
            ('Resolución MDT y hojas nativas de 2 m', 'Obtener una malla de 100 m a partir del MDT25'),
            ('Umbral P₀ y grupos hidrológicos', 'Elegir IGME-Permeabilidad o HYSOGs en Aplicar'),
            ('Satélite en la cuenca', 'Abrir una cuenca o recuperar imágenes desde Satélite'),
            ('Incendios y P₀ supervisado', 'Revisar un incendio y guardar la consulta en .hidrosatelite'),
            ('Comparar y aplicar el P₀ tras un incendio', 'Comparar los dos umbrales y exportar los GeoTIFF'),
            ('Configurar Clark y ModClark', 'Elegir la humedad antecedente en Clark y ModClark'),
            ('Introducir el pluviograma', 'Guardar la lluvia sintética o manual en un XLS de dos columnas'),
            ('Guardar, exportar y comparar', 'Guardar la lluvia manual y el aguacero sintético en el mismo proyecto'),
            ('Anejo · SIOSE a CLC · zonas artificiales', 'Buscar una equivalencia SIOSE a CLC para los grupos A, B, C y D'),
        ]:
            page = TITLE_NAMES.index(target) + 1
            story.append(para(f'<link href="#chapter-{page-2}" color="#006F9B"><u>{label}</u></link> · pág. {page}', 'index'))

for num, (name, content) in enumerate(ADDITIONS, len(CHAPTERS) + 1):
    story.extend([PageBreak(), anchored_title(name, name, f'chapter-{num}'), *content])


def footer(canvas,doc):
    canvas.saveState()
    canvas.setStrokeColor(BLUE); canvas.setLineWidth(0.7)
    canvas.line(48,807,547,807)
    canvas.setFillColor(NAVY); canvas.setFont('HCM',7.9)
    canvas.drawString(48,817,'HidroCAUMAX v.1.0  |  Manual integral de usuario')
    canvas.drawString(48,29,f'Revisión {REVISION} · {REVIEW_DATE}')
    canvas.drawRightString(547,29,f'Página {doc.page}')
    if doc.page > 2:
        canvas.setFillColor(BLUE)
        canvas.drawRightString(547,817,'Volver al índice')
        canvas.linkRect('', 'contents', (476,811,549,829), relative=0, thickness=0)
    canvas.restoreState()

def publish_file(source):
    # Create the replacement under OUT so it inherits the package directory's ACL on Windows.
    with NamedTemporaryFile(dir=OUT, delete=False) as temp:
        replacement = Path(temp.name)
    try:
        replacement.write_bytes(source.read_bytes())
        replacement.replace(OUT / source.name)
    finally:
        replacement.unlink(missing_ok=True)


def page_links(document, page):
    """Mirror native PDF link annotations in top-left preview coordinates."""
    pdfium = pypdfium2.raw
    if page.get_rotation():
        raise ValueError('Las vistas del manual requieren páginas sin rotación.')
    left, bottom, right, top = page.get_bbox()
    width, height = right - left, top - bottom
    position, annotation = c_int(), pdfium.FPDF_LINK()
    links = []
    while pdfium.FPDFLink_Enumerate(page.raw, byref(position), byref(annotation)):
        bounds = pdfium.FS_RECTF()
        if not pdfium.FPDFLink_GetAnnotRect(annotation, byref(bounds)):
            raise ValueError('No se pudo leer el área del enlace del manual.')
        rect = [(bounds.left - left) / width, (top - bounds.top) / height,
                (bounds.right - left) / width, (top - bounds.bottom) / height]
        if not (0 <= rect[0] < rect[2] <= 1 and 0 <= rect[1] < rect[3] <= 1):
            raise ValueError('Un enlace del manual está fuera de su página.')
        link = {'rect': rect}
        destination = pdfium.FPDFLink_GetDest(document.raw, annotation)
        if destination:
            target = pdfium.FPDFDest_GetDestPageIndex(document.raw, destination)
            if not 0 <= target < len(document):
                raise ValueError('Un enlace del manual apunta a una página inexistente.')
            link['page'] = target
        else:
            action = pdfium.FPDFLink_GetAction(annotation)
            if not action or pdfium.FPDFAction_GetType(action) != pdfium.PDFACTION_URI:
                raise ValueError('El manual solo admite vínculos internos y enlaces HTTPS.')
            length = pdfium.FPDFAction_GetURIPath(document.raw, action, None, 0)
            if not length:
                raise ValueError('Un enlace web del manual no tiene destino.')
            buffer = create_string_buffer(length)
            if pdfium.FPDFAction_GetURIPath(document.raw, action, buffer, length) != length:
                raise ValueError('No se pudo leer la dirección del enlace del manual.')
            url = buffer.value.decode('utf-8')
            parsed = urlsplit(url)
            if parsed.scheme != 'https' or not parsed.hostname:
                raise ValueError('El manual solo admite vínculos internos y enlaces HTTPS.')
            link['url'] = url
        links.append(link)
    return links


def manual_source_hashes():
    """Use the same inputs to generate the manual and detect stale previews in CI."""
    def hashes(paths):
        entries = {}
        for path in paths:
            raw = path.read_bytes()
            if path.suffix != '.png':
                raw = raw.replace(b'\r\n', b'\n')
            entries[path.relative_to(ROOT).as_posix()] = hashlib.sha256(raw).hexdigest()
        return entries

    return {
        'sources_sha256': hashes([Path(__file__).resolve(), RAMP_SOURCE, *sorted(FIGURES.glob('*.png'))]),
        'chapter_sources_sha256': hashes([*sorted(FIGURES.parent.glob('manual_*.py')),
                                          FIGURES.parent / 'siose_rows.py', FIGURES / 'siose.json']),
    }


def build_manual():
    pdf_name = 'Manual_HidroCAUMAX_v1.0.pdf'
    with TemporaryDirectory(dir=OUT) as folder:
        staging = Path(folder)
        pdf = staging / pdf_name
        document = ManualDocument(str(pdf), pagesize=A4, leftMargin=50, rightMargin=50,
                                  topMargin=55, bottomMargin=50, invariant=1,
                                  title=f'HidroCAUMAX v.1.0 | Manual integral de usuario | {REVISION}',
                                  author='JM Diez-Hernández')
        document.build(story, onFirstPage=footer, onLaterPages=footer)
        with pypdfium2.PdfDocument(str(pdf)) as rendered:
            page_count = len(rendered)
            if page_count != len(TITLE_NAMES):
                raise SystemExit(f'ERROR: {page_count} páginas frente a {len(TITLE_NAMES)} títulos. Revisa la maquetación.')
            previews, links = [], []
            for index in range(page_count):
                preview = staging / f'page-{index + 1:02d}.png'
                with closing(rendered[index]) as page:
                    page.render(scale=1.5).to_pil().save(preview, optimize=True)
                    links.append(page_links(rendered, page))
                previews.append(preview)
        if ([link.get('page') for link in links[0]] != [1] or
                [link.get('page') for link in links[1]] != list(range(2, page_count))):
            raise ValueError('La portada y el índice deben enlazar a todas las páginas previstas.')
        manifest = {
            'revision': REVISION,
            'titles': TITLE_NAMES,
            'links': links,
            'pdf_sha256': hashlib.sha256(pdf.read_bytes()).hexdigest(),
            **manual_source_hashes(),
        }
        index_file = staging / 'pages.json'
        index_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n',
                              encoding='utf-8', newline='\n')
        for file in (pdf, *previews, index_file):
            publish_file(file)
        for stale in set(OUT.glob('page-*.png')) - {OUT / item.name for item in previews}:
            stale.unlink()
    result = OUT / pdf_name
    print(f'Manual creado: {result} / {page_count} páginas / {result.stat().st_size} bytes / hash {manifest["pdf_sha256"]}')


if __name__ == '__main__':
    build_manual()
