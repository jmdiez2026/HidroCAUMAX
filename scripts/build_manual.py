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
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable
import pypdfium2

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'src' / 'caumax_consulta' / 'docs' / 'manual'
RAMP_SOURCE = ROOT / 'src' / 'caumax_consulta' / 'po_style.py'
REVISION = '1.0.94'
REVIEW_DATE = '09/12/2026'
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
 'index': ParagraphStyle('index',fontName='HCM',fontSize=10.4,leading=15,spaceAfter=4,textColor=NAVY),
}
# Títulos = páginas: el visor de ayuda muestra una miniatura por página.
CHAPTERS = [
 ('Introducción y alcance', [
   ('Objetivo', 'HidroCAUMAX amplía el complemento oficial <b>CAUMAX 3.0</b> en QGIS. Permite consultar los caudales máximos de SNCZI, trabajar con el Método Racional (IC-5.2), delimitar y caracterizar cuencas, visualizar información hidrológica y producir cartografía y documentos exportables.'),
   ('Dos procesos hidrológicos', 'La <b>consulta de capas de caudales máximos</b> utiliza la cartografía oficial de caudales y sus periodos de retorno. El <b>Método Racional</b> determina el caudal de cálculo a partir de las variables del emplazamiento. Los resultados guardados en JSON identifican su método de origen; no deben interpretarse como equivalentes.'),
   ('Principio de integridad', 'La aplicación distingue <b>datos originales</b> (CAUMAX y servicios cartográficos), <b>productos calculados</b> (MDT, direcciones D8, drenaje y cuenca) y <b>exportaciones</b> (JSON, TIFF, SHP o PDF). Los resultados se guardan fuera de la carpeta de instalación del complemento. La sección <b>Carpetas y organización de resultados</b> indica dónde encontrarlos.'),
   ('Edición', 'Los diálogos <b>IC-5.2-Análisis Cuenca</b> y <b>SNCZI-Análisis Cuenca</b> comparten una cabecera fija y seis pestañas: caudales, <b>Lluvias Máximas (Pd-T)</b>, <b>Morfometría</b>, <b>Umbral Escorrentía (Po)</b>, <b>Agroclimático</b> y <b>Aguacero Bloques</b>. IC-5.2 abre en <b>Caudales Máximos (Qp-T)</b>. Cada entorno aporta sus propias entradas al aguacero, como explica su capítulo. Para repetir un cálculo necesitas las fuentes originales de la consulta.'),
 ]),
 ('Primeros pasos en QGIS', [
   ('Sistema de coordenadas del trabajo', 'Al ejecutar un comando de <b>CAUMAX</b> o <b>HidroCAUMAX</b>, el proyecto y el lienzo principal se ajustan a <b>EPSG:25830 (ETRS89 / UTM zona 30N)</b> si usan otro sistema. QGIS conserva la zona visible y dibuja cada capa a partir de su CRS original.'),
   ('Analizar una consulta de caudales máximos', 'Carga la cartografía de CAUMAX. Abre <b>Consulta de capas de caudales máximos</b>, elige un período y sitúa el punto mediante sus coordenadas o sobre el mapa. Pulsa <b>Consultar</b> y abre <b>SNZI-Análisis Cuenca</b>. Allí puedes revisar el cierre, delinear y obtener los productos de cuenca.'),
   ('Analizar una aplicación IC-5.2', 'Abre <b>Método Racional</b>, elige el periodo y pulsa <b>Seleccionar en mapa</b>. Al elegir un cierre válido se calculan las variables intermedias, se aplica el coeficiente corrector de P₀ recomendado para la región y se calcula el caudal. Después abre <b>IC-5.2 Análisis Cuenca</b>.'),
   ('Trabajar con las ventanas y el mapa', '<b>IC-5.2</b> y <b>SNCZI</b> se superponen al diálogo CAUMAX de origen: misma anchura exterior, borde derecho alineado, título nativo visible y pie por encima de la barra de tareas. Sin diálogo de origen se usa el lado derecho de QGIS o la pantalla actual. <b>Método Racional</b> abre al tamaño original, ajustado al área útil si falta pantalla, y permite arrastrar sus <b>cuatro esquinas</b>. Conserva la cuadrícula; solo <b>Variables intermedias</b> permite desplazamiento cuando falta espacio. Resultado y botones permanecen accesibles. Las ventanas respetan los ajustes manuales de tamaño. Las gráficas Pd-T del análisis permanecen juntas.'),
   ('Entregar o retomar un trabajo', 'Guarda el proyecto de análisis para conservar el estado y los resultados. Exporta las capas, los libros de Excel, el vídeo D8 o el informe que necesites. Usa <b>Abrir proyecto</b> de la barra para recuperar una sesión de CAUMAX desde su archivo.'),
 ]),
 ('Instalación y barra de herramientas', [
   ('Requisitos', 'Activa <b>CAUMAX 3.0</b> en QGIS 3.34 o posterior de la serie QGIS 3. Para instalar el ZIP, abre <b>Complementos → Administrar e instalar complementos → Instalar a partir de ZIP</b>. En Windows de 64 bits, cierra QGIS y ejecuta el EXE para instalar en el perfil <b>default</b>. Para otro perfil, ábrelo e instala el ZIP desde QGIS. Activa <b>HidroCAUMAX v.1.0</b> en el perfil utilizado.'),
   ('Nombre del instalador Windows', 'El asistente muestra <b>HidroCAUMAX 1.0</b> como nombre público. La revisión técnica del paquete, <b>1.0.94</b>, se conserva para identificar las actualizaciones y verificar su contenido.'),
   ('Barra HidroCAUMAX', 'El botón <b>HidroCAUMAX v.1.0</b> activa la acción original <b>CAUMAX → Cargar capas CAUMAX</b>; no sustituye al cargador de CAUMAX. El menú del complemento incluye una acción independiente para <b>restaurar las herramientas HidroCAUMAX</b>.'),
   ('Acciones', None),
 ], [
   ('Capas','Cargar o retirar las referencias gestionadas en el árbol de QGIS. Permite cancelar la carga.'),
   ('Abrir proyecto','Recuperar una consulta SNCZI o aplicación IC-5.2 desde un JSON, o importar las capas de un paquete .hidrocuenca.'),
   ('Limpiar capas','Retirar de QGIS los resultados y referencias de HidroCAUMAX. Conserva los archivos generados.'),
   ('Actualizar','Consultar la publicación estable, verificarla e instalar una versión compatible.'),
   ('Ayuda','Desplegar Manual de Usuario y Acerca de HidroCAUMAX. El manual está disponible sin conexión.'),
 ]),
 ('Carpetas y organización de resultados', [
   ('Raíz de resultados', 'En Windows las salidas se organizan normalmente bajo <b>C:\\HidroCAUMAX</b>. El perfil <b>HidroCAUMAX-Suelos</b> guarda sus resultados dentro de su propio perfil para separarlos de los de la instalación habitual. En otros sistemas, la carpeta de resultados es <b>HidroCAUMAX</b> dentro del perfil activo de QGIS.'),
   ('Directorios funcionales', None),
   ('Migración de aplicaciones', 'La carpeta antigua <b>Proyectos</b> pasa a llamarse <b>IC-5.2 Aplicaciones</b>. Los archivos anteriores no deben perderse ni sobrescribirse: ante nombres idénticos con contenido diferente se detiene la migración y se informa del conflicto.'),
   ('Conservación', 'Cerrar el diálogo conserva los archivos exportados. Para recuperar los resultados y controles de una consulta de HidroCAUMAX, abre su JSON. También puedes conservar las capas de tu proyecto mediante el guardado habitual de QGIS.'),
 ], [
   ('ConsultaMapasMaximos','Consultas SNCZI completas en .json.'),
   ('IC-5.2 Aplicaciones','Aplicaciones de Método Racional completas en .json.'),
   ('PoRecortes','Ráster de umbral P₀ recortado en GeoTIFF.'),
   ('PdRecortes','Ráster Pd-T recortado en GeoTIFF.'),
   ('Factor R_Recortes','Recortes, copias editadas y destino propuesto de exportación del factor R en GeoTIFF.'),
   ('SuelosRecortes / ExportacionesSuelos','Copias de trabajo HYSOGs y carpeta propuesta para exportar sus GeoTIFF.'),
   ('Agroclimatologia_Recortes','Recortes agroclimáticos en GeoTIFF y estilos QML.'),
   ('Hidrogeologia_Recortes','Recortes vectoriales de hidrogeología del IGME en GeoPackage.'),
   ('Morfologia_Drenaje','Rásteres de la pestaña Morfometría guardados como GeoTIFF.'),
   ('ResolucionMejorada','Productos MDT, direcciones D8 y redes de drenaje generados.'),
   ('Capas_Generadas / Informes','Cierres, divisorias y documentos exportados.'),
 ]),
 ('Capas de referencia y cartografía', [
   ('Activación y leyendas', 'El botón <b>Capas</b> administra el grupo de referencias HidroCAUMAX. Las capas y subgrupos pueden iniciarse apagados y plegados. Activa <b>HYSOGs250m · Grupos hidrológicos</b> en el árbol para ver su leyenda. El GeoTIFF de España se incluye en el complemento y puede consultarse sin conexión. La imagen de satélite se sitúa fuera del grupo de referencias.'),
   ('Catálogo', 'Incluye estaciones de precipitación AEMET, extensión de zonas inundables y peligrosidad SNCZI, Google Satellite y Terrain, tramos de ríos Pfafstetter, caracterización agroclimática, IGME, Corine Land Cover, HYSOGs250m y los rásteres locales P₀ España (CLC2000) de <b>100 m</b> de AdrLBallesteros y <b>500 m</b> de MITECO/CEDEX. La última referencia es <b>Factor R · Erosividad de la lluvia · INES</b>, un ráster numérico oficial con la rampa <b>cpt-city ncl/precip2_17lev</b>. Cada recurso tiene una fuente, escala, fecha y cobertura propias.'),
   ('Comportamiento WMS/XYZ', 'Las capas de servicios remotos solicitan imágenes de la zona y escala visibles cuando están activadas. Si una referencia aparece vacía, comprueba la conexión, cobertura del servicio, escala y visibilidad en el árbol de QGIS.'),
   ('Redes de referencia', 'La <b>red superior a 50 km²</b> se muestra en violeta/rosa intenso. La red de cuencas menores de 50 km² conserva su tratamiento independiente. No deben confundirse sus geometrías al establecer el cierre o al generar capas D8.'),
   ('No destrucción', 'Al retirar las referencias se conservan los archivos originales, los productos exportados y las capas ajenas que el usuario haya añadido por su cuenta.'),
 ]),
 ('Consulta SNCZI de caudales máximos', [
   ('Acceso', 'En CAUMAX selecciona <b>Mapa de caudales máximos → Consulta de capas de caudales máximos</b>. Este diálogo conserva la consulta nativa de CAUMAX, con coordenadas y periodos de retorno.'),
   ('Periodos', 'Los mapas de caudales máximos corresponden a <b>2, 5, 10, 25, 100 y 500 años</b>. En la ventana SNCZI se elige uno de estos mapas nativos. Las opciones de interpolación Q-T son herramientas diferentes y no sustituyen por sí mismas un mapa oficial. Verifica siempre el punto, su sistema de coordenadas y la capa oficial seleccionada.'),
   ('Análisis de cuenca', 'El botón azul <b>SNZI-Análisis Cuenca</b> abre la delineación, la tabla de morfología con <b>J y J10-85</b>, la hipsometría y el perfil longitudinal interactivo. Permite recortar, aplicar rampas, editar y exportar <b>P₀</b> y <b>Pd-T</b>, así como consultar y exportar los grupos del suelo <b>HYSOGs</b>. Los resultados Qci conservan sus fuentes oficiales.'),
   ('Caudales máximos régimen natural SNCZI', 'La tabla muestra los seis cuantiles oficiales del punto. Usa <b>Consultar Q(T)</b> o <b>Consultar T(Q)</b> para estimar la relación entre caudal y período. Los dos gráficos se mantienen lado a lado al estrechar la ventana. <b>Permitir extrapolación</b> empieza marcada.'),
   ('Caudal a lo largo del curso', '<b>Caudal máximo (Qci-n) · Curso principal</b> muestra las celdas del curso con caudal de la red SNCZI &gt; 50 km². El gráfico termina en la última celda con caudal. Si está disponible el área drenante D8, aparece también <b>Aportación específica · Curso principal</b>, calculada al dividir caudal entre área. Haz clic en el gráfico para localizar la celda en el mapa.'),
   ('Guardado', 'La consulta se guarda como documento JSON completo en <b>C:\\HidroCAUMAX\\ConsultaMapasMaximos</b>. Un nombre histórico típico es <b>Consulta_Mapas_Caudales_Máximos_naturales (Qci-n).json</b>. <b>Abrir Consulta</b>, dentro de esta ventana de cuenca, admite documentos SNCZI; para cambiar de método utiliza el botón de la barra superior.'),
   ('Restauración', 'El botón <b>Abrir proyecto</b> de la barra reconoce las consultas SNCZI por el tipo del documento y abre su entorno con los resultados guardados.'),
 ]),
 ('Método Racional IC-5.2: funcionamiento', [
   ('Preparar las entradas', '<b>Búsqueda de ríos</b> comienza plegada: su flecha muestra <b>Nombre</b> y <b>Zoom</b>. Selecciona cierre y período. <b>Configurar capas de cálculo</b> permite elegir MDT, direcciones, P₀, lluvia, torrencialidad y cuenca mínima. MDT y D8 deben compartir CRS, celda y origen de malla.'),
   ('Calcular desde el mapa', 'Pulsa <b>Seleccionar en mapa</b> y elige un punto válido. Al soltar el ratón, CAUMAX calcula las variables intermedias, HidroCAUMAX rellena el coeficiente corrector de P₀ con la media regional y CAUMAX calcula el caudal. Revisa las variables y abre <b>IC-5.2 Análisis Cuenca</b> para consultar los resultados y la curva de frecuencia.'),
   ('Recalcular', 'Editar una variable o cambiar el período actualiza el caudal. Termina la edición de las coordenadas para recalcular. El análisis de cuenca se actualiza con ambas ventanas abiertas.'),
   ('Aplicar área y tiempo de concentración', 'En <b>IC-5.2</b>, un MDT más fino que 500 m transfiere automáticamente el área y <b>Tc(L)</b> y recalcula Q. Sus dos filas de Morfometría tienen un azul aclarado un <b>50 %</b> y no piden confirmación. <b>Tc(L10-85)</b>, con azul aclarado un <b>75 %</b>, mantiene la pregunta antes de sustituir Tc. SNCZI conserva sus filas y comportamiento propios.'),
   ('Aplicar P₀ medio', 'El <b>P₀ medio en la cuenca</b> se copia automáticamente a <b>P0 (mm)</b> y actualiza el caudal, también al cambiar de MDT o editar el recorte. La etiqueta y el valor de <b>P0</b> y de <b>P0 corregido</b> aparecen rojos, sin negrita, cuando cambian respecto al original.'),
   ('Barra GEA', None),
   ('Interpretar las variables', 'Las filas originales se conservan y se elimina el hueco bajo <b>P0 corregido</b>. La página siguiente explica los colores y la sincronización. Los decimales visibles conservan la precisión interna del cálculo.'),
 ], [
   ('Fila superior','Guardar Cierre → Guardar Divisoria → Generar capas D8. D8 tiene fondo azul oscuro.'),
   ('Fila inferior','IC-5.2 Análisis Cuenca. El logo GEA ocupa la izquierda de ambas filas.'),
 ]),
 ('Método Racional: variables y colores', [
   ('Reglas de lectura', 'Todas las etiquetas de variables tienen peso normal. Solo las cifras de <b>A, I, C y Kt</b> están en negrita. El rojo indica un cambio respecto a la referencia original disponible; al recuperar el valor original se retira esa marca. El margen izquierdo muestra completas las cifras. La presentación decimal conserva los datos internos.'),
   ('Referencia de las celdas', None),
   ('Fila de precipitación', 'Tras <font color="#000000">Precipitación (mm) [rásteres CEDEX]</font> aparece Estimación Serie Histórica <link href="https://hidromet-esp.streamlit.app" color="#003366">HidroMet ESP</link> y el icono. El texto es negro, sin cursiva ni negrita; el enlace azul oscuro se limita a HidroMet ESP y al icono. El icono tiene la altura de la celda de precipitación.'),
   ('Sincronización y guardado', 'Cambiar entradas intermedias, el MDT activo o un recorte actualiza los valores válidos y agrupa el recálculo de Q. Mientras falta Pd de la cuenca activa, el cálculo queda pendiente. La referencia original de CAUMAX se conserva. Al abrir un JSON se recupera la instantánea guardada, sin recalcularla automáticamente.'),
 ], [
   ('A · Área (km²)', 'Área de la cuenca activa con MDT inferior a 500 m. Si cambia, etiqueta roja y cifra roja en negrita.'),
   ('Tc · Tiempo de concentración (h)', 'Tc(L) automático con MDT inferior a 500 m. Etiqueta y cifra rojas al cambiar, sin negrita. La elección confirmada de Tc(L10-85) se conserva hasta un nuevo cambio de terreno.'),
   ('I1/Id · Torrencialidad', 'Media adimensional de I1Id dentro de la cuenca. Cambia en rojo, sin negrita, y actualiza el multiplicador interno Fa y la intensidad I. Es distinta de la uniformidad Kt.'),
   ('Pd · Precipitación (mm)', 'Media CEDEX del T nativo vigente. Fondo azul muy claro; cifra azul oscuro, roja si cambia respecto al original. Consultar otro T en el gráfico no sustituye el T de cálculo.'),
   ('Factor de Intensidad (mm/h)', 'Intensidad media diaria corregida: Id = precipitación corregida / 24. Solo lectura, dos decimales y actualización automática. Ejemplo: 63,91 / 24 = 2,66. El cálculo conserva Fa adimensional (3,00) y obtiene I = 7,99 mm/h, sin redondear Id a su cifra visible.'),
   ('P0 · Umbral (mm)', 'Media de la cuenca activa; se actualiza al cambiar MDT o aplicar una edición. Etiqueta y cifra rojas si cambia, sin negrita.'),
   ('P0 corregido (mm)', 'Resultado de P0 y sus correctores. Etiqueta y cifra rojas si difiere del resultado original conocido, sin negrita.'),
   ('β · Corrector de P0', 'Cifra azul oscuro, sin negrita. La etiqueta añade exactamente «(-valor medio-)». Se propone la media regional al seleccionar el cierre.'),
   ('I · C · Kt', 'Cifras finales en negrita: intensidad, coeficiente de escorrentía y Coeficiente de uniformidad (Kt). Sus etiquetas mantienen peso normal.'),
 ]),
 ('Tabla Q-T e interpolación', [
   ('Tabla de caudales', 'La tabla Q(T) reúne los periodos 2, 5, 10, 25, 100 y 500 años y el calculado por el usuario. IC-5.2 abre en esta pestaña y selecciona el cálculo vigente: fila azul oscuro y punto con círculo amarillo. El resumen <b>Para T=… → Qp=… m³/s</b> usa negrita y fondo cian claro.'),
   ('Máxima crecida ordinaria', 'La <b>MCO</b> conserva su fila y punto, con el período regional y el ajuste GEV de CAUMAX. Se selecciona automáticamente solo cuando se calcula con la casilla de MCO activada. Un T introducido manualmente selecciona su resultado normal, aunque coincida con el período de la MCO.'),
   ('Interactividad y etiquetas', 'Seleccionar una fila resalta su punto y seleccionar un punto activa su fila. <b>Etiqueta</b> muestra T y caudal con dos decimales, como <b>T2; 2,84</b>. Hay cuadrícula y escala logarítmica; la rueda ajusta el zoom, el arrastre desplaza y el doble clic restablece la vista.'),
   ('Consultas bidireccionales', 'En <b>Periodo → caudal</b>, puedes consultar el T regional de la MCO con un decimal cuando está disponible. Las flechas avanzan un año. <b>Caudal → periodo</b> admite caudales con dos decimales y puede devolver un periodo fraccionario. Las demás consultas interpolan en log(T) entre resultados disponibles.'),
   ('Extrapolación', '<b>Permitir extrapolación</b> se encuentra desmarcado por defecto. Si se activa, permite prolongar Q respecto de T mediante la tendencia extrema según el algoritmo implementado; el tramo extrapolado se dibuja discontinuo. La consulta inversa Q → T se mantiene dentro del rango admisible.'),
   ('Interpretación', 'La tabla y el gráfico tienen carácter auxiliar a la evaluación hidrológica. Compara los resultados con los datos básicos, las hipótesis del método y el periodo de retorno exigible en la aplicación.'),
   ('Caudales en el análisis IC-5.2', 'Calcula el caudal en Método Racional y abre <b>Caudales Máximos (Qp-T)</b>. La pestaña contiene la tabla y la gráfica vinculadas para el cierre original. En <b>Periodo → caudal</b>, la casilla <b>Permitir extrapolación</b> aparece a la derecha del caudal punta.'),
 ]),
 ('Aguacero Bloques: entradas y duración', [
   ('Acceso en ambos análisis', 'La sexta pestaña <b>Aguacero Bloques</b> comparte cálculo y controles en <b>IC-5.2</b> y <b>SNCZI</b>, con entradas propias de cada entorno. Si faltan datos válidos, queda pendiente.'),
   ('Cuatro entradas de IC-5.2', 'La pestaña recibe <b>A</b> (km²), <b>Pd</b> (mm), <b>Tc(L)</b> (h) e <b>I1/Id</b> actuales del Método Racional. Pd es exactamente el valor de <b>Precipitación (mm)</b>, antes de la corrección por área. Los cambios válidos actualizan el aguacero. Este cálculo conserva los campos y el resultado nativos; no obtiene otra Pd de la pestaña de lluvias.'),
   ('Entradas de la cuenca SNCZI', '<b>A</b> y <b>Tc(L)</b> proceden de la morfometría activa, e <b>I1/Id</b> es la torrencialidad media de la cuenca. El aguacero sigue el <b>T consultado en Caudales Máximos</b>, inicialmente el período de la consulta original. Toma <b>Pd(T)</b> de los resultados de <b>Lluvias Máximas (Pd-T)</b> con su política de interpolación y extrapolación. Consultar otro T solo en Pd no cambia el T del aguacero. Los cambios de T, MDT o edición de sus rásteres actualizan el aguacero cuando llegan las nuevas entradas válidas.'),
   ('Elegir Duración (h)', 'Los controles de <b>Duración (h)</b>, <b>N.º bloques</b>, <b>Δt (min)</b> y <b>Patrón de distribución temporal</b> comparten una fila. La opción inicial <b>Tc</b> hace que D coincida con Tc(L). <b>Otra (h)</b> permite escribir una duración en horas: inicialmente toma el Tc vigente y cada paso de sus flechas equivale a <b>un minuto</b>. Una duración manual se conserva aunque cambie Tc.'),
   ('Mantener D = N × Δt', 'Se empieza con <b>N = 10</b>. Cambiar N recalcula <b>Δt = D/N</b>. Al escribir otro Δt, se elige el número entero de bloques más próximo y se ajusta Δt para conservar exactamente D. La precisión interna prevalece sobre los decimales visibles. La duración admitida llega a <b>24 horas</b>; en modo Tc, un nuevo Tc actualiza D y Δt.'),
   ('Seis patrones temporales', 'Elige máximo <b>central</b>, al <b>25 %</b>, al <b>75 %</b>, al <b>inicio</b>, al <b>final</b> o <b>uniforme</b>. El reparto conserva la precipitación total del aguacero para la duración seleccionada.'),
   ('Configuraciones anteriores', 'Los aguaceros guardados con la configuración anterior se recuperan como <b>Otra (h)</b> con su duración original N × Δt. Así se conserva la duración del trabajo guardado al abrirlo.'),
 ]),
 ('Aguacero Bloques: gráficas y exportación', [
   ('IDF genérica y volumen', 'La rama <b>Fa</b> de la <link href="https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf" color="#006F9B"><u>Norma 5.2-IC</u></link> utiliza la Pd aportada por cada entorno con una única reducción areal. P(D) se reparte conservando su suma; la intensidad de cada bloque es su precipitación dividida por su duración en horas. Se conserva toda la precisión interna. El aguacero utiliza I1/Id como factor de torrencialidad, sin añadir un factor regional ni un ajuste por cambio climático.'),
   ('Aviso de duración en SNCZI', 'Solo en <b>SNCZI</b>, el icono de advertencia a la derecha de <b>Duración (h)</b> muestra, al pasar el ratón o pulsarlo: «Para cuencas de tamaño &gt;50 km² el escenario D=Tc no necesariamente es el más desfavorable como ocurre en el Método Racional.» Es informativo: <b>Tc</b> sigue seleccionado inicialmente y el cálculo no se limita.'),
   ('Orden de las vistas', 'Primero aparece <b>Función IDF (Intensidad-Duración-Frecuencia)</b>, con intensidad frente a duración logarítmica y marcadores <b>Tc</b> y <b>D</b>. Debajo está <b>Pluviograma Sintético</b>. Las dos gráficas mantienen un formato compacto en vertical. Después se sitúan <b>Valores del pluviograma</b> y <b>Valores de la curva IDF</b>, ambas tablas plegadas inicialmente.'),
   ('Tipo de gráfico y lectura', 'En una misma fila, <b>Tipo de gráfico</b> permite elegir <b>Pluviograma (mm)</b>, que representa la precipitación de cada bloque, o <b>Hietograma (mm/h)</b>, que muestra su intensidad. <b>Etiquetas</b> controla la rotulación y <b>Acumulada</b> muestra la precipitación acumulada. Cambiar la presentación conserva los valores calculados.'),
   ('Ampliar y consultar valores', 'La rueda amplía la vista, el arrastre desplaza y el <b>doble clic</b> recupera el encuadre. Despliega <b>Valores del pluviograma</b> para consultar bloques y acumulados; abre <b>Valores de la curva IDF</b> para ver duraciones, intensidades y precipitaciones. Plegar una tabla conserva todos sus datos.'),
   ('Exportar Aguacero e IDF', 'El botón compacto <b>Exportar Aguacero e IDF</b> permite elegir destino y formato. <b>XLSX</b> guarda las hojas <b>Curva IDF</b> y <b>Aguacero</b>, con tablas completas y gráficos editables vinculados a sus celdas. <b>PNG</b>, <b>SVG</b> y <b>PDF</b> reúnen las dos figuras. Se recuerda la última carpeta. Las tablas plegadas también se exportan completas, y exportar no ejecuta otro cálculo de CAUMAX.'),
 ]),
 ('Resolución MDT y hojas nativas de 2 m', [
   ('Elegir la resolución', 'En <b>Resolución MDT</b> puedes elegir el MDT original o una resolución de <b>25mx25m</b>, <b>5mx5m</b> o <b>2mx2m</b>. El MDT original de SNCZI es de <b>500mx500m</b>. En IC-5.2 se parte del MDT configurado en CAUMAX. El cambio de malla recalcula la cuenca y sus parámetros. El P₀ medio de la malla activa se aplica en el Método Racional cuando ambas ventanas están vinculadas.'),
   ('Relieve y altitud en el mapa', 'QGIS muestra <b>Relieve MDT</b> y <b>Altitud MDT</b> de la resolución mejorada activa. Sustituye el grupo anterior y, al volver a 500 m, retira el grupo mejorado. Los grupos nuevos aparecen plegados. Los rásteres de origen se conservan.'),
   ('Cobertura oficial de 25 y 5 m', 'El complemento consulta la cobertura IGN/CNIG mediante la API de coberturas de IDEE. Si hay datos válidos para la zona, descarga y prepara el terreno a su resolución nativa. El estado y el texto de ayuda de cada casilla muestran la disponibilidad.'),
   ('MDT02 regional de Castilla y León', 'Al elegir <b>2mx2m</b>, HidroCAUMAX puede buscar teselas de la cobertura regional de ITACyL distribuida por SCAYLE. La búsqueda comprueba la extensión de trabajo. Si la cobertura regional no basta, el aviso ofrece seleccionar hojas locales.'),
   ('Elegir archivos MDT02…', 'Para usar el MDT02 nacional, descarga las hojas necesarias del <link href="https://centrodedescargas.cnig.es/CentroDescargas/modelo-digital-terreno-mdt02-segunda-cobertura" color="#006F9B"><u>Centro de Descargas del CNIG</u></link>. En el aviso <b>MDT de 2 m</b>, pulsa <b>Elegir archivos MDT02…</b> y selecciona los GeoTIFF o COG nativos de 2 m en UTM. Incluye hojas vecinas si la extensión de cálculo lo requiere. HidroCAUMAX abre las hojas en solo lectura y valida el mosaico.'),
   ('Si falta cobertura', 'Aunque el CNIG publique una hoja de la zona, puede faltar una tesela en el catálogo regional. Si el mosaico deja celdas sin cota en la extensión solicitada, añade hojas que cubran el hueco y repite el cálculo. Si falla el MDT02 o cancelas la selección, se mantiene la cuenca y el MDT anteriores.'),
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
   ('Morfología de la Cuenca', 'La tabla de ambos diálogos reúne 21 parámetros. Incluye área, perímetro, número de celdas y resolución; elongación, compacidad de Gravelius, circularidad y rugosidad de Melton; pendiente D8 de cuenca, pendientes J y J10-85, índice hipsométrico y TRI de Riley; desnivel, altitudes máxima, mínima y mediana; longitudes L y L10-85, y sus dos tiempos de concentración. La columna <b>Interpretación</b> acompaña los valores. La mediana es el percentil 50.'),
   ('Guardar Cierre y Guardar Divisoria', 'A la derecha de <b>Suavizado divisoria</b>, <b>Guardar Cierre</b> guarda la cruz azul como SHP. Justo debajo, <b>Guardar Divisoria</b> exporta los polígonos a SHP o GPKG. Conserva juntos los archivos auxiliares del SHP. <b>Informe (PDF)</b> documenta la resolución, el cierre y los resultados de la superficie activa.'),
   ('Retirar los dibujos del mapa', '<b>Borrar Delineado</b> retira los delineados generados de la sesión y conserva los cálculos disponibles en el diálogo. <b>Nueva selección</b> inicia una consulta sobre otro punto. Guarda o exporta los resultados que necesites antes de iniciar la nueva consulta.'),
 ]),
 ('Rásteres Morfología y Drenaje', [
   ('Generar y mostrar capas', 'En <b>Morfometría</b> (IC-5.2 o SNCZI), marca las capas para generarlas. QGIS carga plegado el grupo más reciente de <b>Rásteres Morfología y Drenaje</b>. Al desmarcar una casilla se oculta su capa. Los archivos se conservan al reemplazar el grupo.'),
   ('Exportar capas y transparencia', 'El deslizador de la derecha va de opaco a transparente y afecta a las capas marcadas. <b>Exportar capas</b> copia sus GeoTIFF a la carpeta elegida. Los nombres indican la resolución, la unidad de pendiente y, si hay coincidencias, un número.'),
   ('Resumen de la cuenca', 'El recuadro blanco resume la pendiente y el TRI, las formas dominantes, la dirección de flujo D8 más frecuente y la proporción de celdas con TPI negativo. Los valores corresponden a la cuenca y resolución activas y se calculan aunque las casillas estén desmarcadas.'),
   ('Casillas, de izquierda a derecha', None),
   ('Malla y divisoria activas', 'Al cambiar la malla, el cierre o el suavizado se recalculan las capas marcadas y la interpretación. Los GeoTIFF de trabajo se guardan en <b>C:\\HidroCAUMAX\\Morfologia_Drenaje</b> en Windows.'),
 ], [
   ('Pendiente','Descenso hasta la celda receptora D8. El selector cambia entre porcentaje (%) y grados (º). La unidad inicial es porcentaje. Las celdas sin cota receptora quedan como NoData.'),
   ('TRI','Índice de irregularidad del terreno de Riley. Raíz de la suma de las diferencias de cota al cuadrado respecto a las ocho celdas vecinas, en metros.'),
   ('TPI','Índice de posición topográfica. Cota de la celda menos la media de sus ocho vecinas, en metros.'),
   ('Geomorphons','Llanura, cumbre, cresta, hombro, espolón, ladera, vaguada, pie de ladera, valle y depresión. Usa ocho direcciones, un radio de cinco veces el lado menor de la celda y un umbral de planitud de 1°.'),
   ('Dirección flujo D8','Dirección hacia la celda receptora con la codificación Esri-D8.'),
   ('Acumulación Flujo','Celdas aportantes dentro de la divisoria, incluida la propia. Sin umbral.'),
   ('Sombreado multi-d','Sombreado del MDT con cuatro direcciones de iluminación.'),
 ]),
 ('Hipsometría y curvas de nivel', [
   ('Curva Hipsométrica', 'La curva relaciona la altitud con el área acumulada por encima de esa cota. El eje vertical muestra las cotas mínima y máxima de la cuenca en sus extremos. <b>Adimensional</b> expresa ambas magnitudes de forma relativa. El índice hipsométrico compara la cota media con el rango altitudinal.'),
   ('Seleccionar una cota', 'Haz clic en la curva o, con la herramienta de desplazamiento de QGIS, en una celda válida del MDT dentro de la cuenca. El gráfico marca la cota y el mapa muestra la altitud, el área acumulada por encima de esa cota en km² y su porcentaje de la superficie total de la cuenca. En amarillo se resaltan las celdas situadas a la cota elegida o por debajo de ella. Al iniciar <b>Flujo D8</b> con una cota seleccionada, los aportes arrancan en las celdas resaltadas y siguen la red hasta el cierre.'),
   ('Transparencia del resaltado', 'La transparencia aumenta de 0 a 100 % hacia la derecha. Si enseñas el mapa junto con el gráfico, ajusta el deslizador para conservar legibles los cauces y el fondo.'),
   ('Curvas de Nivel, Intervalo y Etiquetas', 'Marca <b>Curvas de Nivel</b> para dibujar las líneas del MDT activo dentro de la divisoria. <b>Intervalo</b> fija la equidistancia vertical, de 10 m al abrir el diálogo. Usa las flechas o escribe otro valor. <b>Etiquetas</b> indica en QGIS la altitud de las curvas principales cada cinco intervalos. Si ninguna de esas cotas cruza la cuenca, se rotula una curva intermedia disponible. Al desmarcar <b>Curvas de Nivel</b> se retiran las líneas. Las curvas y el área resaltada se agrupan en <b>HidroCAUMAX · Hipsometría</b> al principio del árbol de capas de QGIS.'),
 ]),
 ('Perfil longitudinal y selecciones en el mapa', [
   ('Perfil Longitudinal Curso Principal', 'El eje <b>Abscisado (km)</b> mantiene la escala de la longitud total L, desde el cierre hacia aguas arriba. El gráfico indica la cota del cierre y los extremos del eje vertical muestran los valores mínimo y máximo del curso completo. Marca <b>L10-85</b> para superponer el tramo del 10 al 85 % en verde, con extremos circulares amarillos.'),
   ('Capas del curso en QGIS', 'En el mapa, el curso total <b>L</b> se muestra en cian y el tramo <b>10–85 %</b> en verde oscuro, con círculos amarillos en los extremos. Ambas líneas tienen el mismo grosor. Activa cada capa en el árbol de QGIS para mostrarla.'),
   ('Pendiente por celda y medias', 'Marca <b>Pendiente</b> para mostrar valores en m/m. La pendiente local divide el desnivel hacia aguas arriba por la distancia horizontal entre los centroides contiguos. En los extremos se usa el vecino disponible. J y J10-85 promedian las pendientes válidas de todo L o de las celdas que caen dentro del tramo. El tiempo de concentración utiliza el desnivel entre los extremos del recorrido correspondiente.'),
   ('Tramo seleccionado y doble clic', 'Haz clic en el perfil o sobre el curso principal del mapa. El tramo entre el cierre y el punto seleccionado aparece en violeta en ambas vistas. Haz doble clic dentro de cualquiera de las dos gráficas para quitar el tramo, los marcadores y el sombreado amarillo que seleccionaste por altitud. Las curvas de nivel y las opciones de los gráficos se conservan.'),
   ('Lectura y Excel', 'Pasa el cursor por el perfil para consultar abscisado, altitud y pendiente. <b>Exportar XLS</b> guarda las tablas y sus gráficos vinculados. El formato predeterminado es XLSX.'),
 ]),
 ('Generar capas Esri-D8 y configurar el cálculo', [
   ('Abrir Generación capas resolución mejorada', 'En <b>Método Racional</b>, pulsa <b>Generar capas D8</b> en la fila superior GEA, a la derecha de <b>Guardar Divisoria</b>. Este botón azul oscuro abre el mismo panel que el acceso de la cabecera del análisis. Elige la resolución en el panel que se abre. En <b>SNCZI-Análisis Cuenca</b>, selecciona el MDT y abre el panel con <b>Generar capas D8</b>. En el panel, pulsa <b>Generar capas D8</b> para obtener terreno, direcciones y red. <b>Mostrar red</b> controla la visibilidad de los cauces en QGIS.'),
   ('Umbral inicio corriente', 'El umbral se expresa en km² de superficie contribuyente. Con <b>Automático</b>, el primer ensayo se orienta al 0,5 % de la cuenca, ajustado a las celdas de la malla. Si no se genera red, se ensayan valores menores. Para ajustarlo manualmente, desmarca <b>Automático</b>. Las flechas cambian el equivalente al 0,01 % del área, con un mínimo de una celda. Un valor menor genera una red más densa.'),
   ('Motores de delineación y red', 'En el análisis de cuenca, el complemento usa GRASS r.watershed cuando está disponible y puede usar TauDEM con PitRemove y D8FlowDir en su ausencia. La herramienta de generación completa utiliza TauDEM con PitRemove, D8FlowDir, AreaD8, Threshold y StreamNet. En Windows de 64 bits, el motor TauDEM 5.5.0 y sus dependencias vienen incluidos. El terreno relleno sirve para encaminar el flujo y las estadísticas se calculan sobre las cotas originales.'),
   ('Exportar los tres productos', '<b>Exportar MDT (.tif)</b> guarda el terreno en su malla. <b>Exportar Dirección de Flujo (.tif)</b> guarda el D8 CAUMAX/Esri en esa malla. <b>Exportar Red de Drenaje (.shp)</b> guarda los cauces y sus atributos. A 25 m se proponen <b>MDT_D8_caumax_25m.tif</b>, <b>Dirección de Flujo_D8_caumax_25m.tif</b> y <b>Red de Drenaje_D8_caumax_25m.shp</b> en la carpeta <b>ResolucionMejorada</b>. Los códigos de dirección son E=1, SE=2, S=4, SO=8, O=16, NO=32, N=64 y NE=128. Conserva los archivos asociados al SHP.'),
   ('Ver las capas de salida', 'El grupo <b>HidroCAUMAX · Drenaje Esri-D8</b> muestra la red y el relieve sombreado. Los rásteres de MDT y dirección de flujo quedan disponibles en el grupo. Verifica los tres productos antes de usarlos en otro cálculo.'),
   ('Recalcular en CAUMAX', 'En el Método Racional, abre <b>Configurar capas de cálculo</b> y selecciona el par MDT/D8 exportado de 25 o 5 m. Las capas deben compartir CRS, resolución y malla. Sus extensiones han de cubrir las celdas de la cuenca. Pulsa <b>Calcular variables intermedias</b> y después <b>Calcular</b>. Los 2 m de este manual se refieren al análisis de cuenca de HidroCAUMAX.'),
 ]),
 ('Flujo D8 en el mapa', [
   ('Iniciar la animación', 'Pulsa <b>Flujo D8</b> en <b>Resolución MDT</b>. Se abre en pausa. Ajusta el encuadre y pulsa <b>Reproducir</b> para seguir los aportes D8 hasta el cierre. La velocidad y los colores representan el avance visual y los aportes relativos.'),
   ('Capas durante la animación', 'QGIS muestra el curso principal total, la divisoria activa y el relieve y la altitud disponibles de la malla elegida. Aparta temporalmente los grupos de Hipsometría y de rásteres de Morfometría. Al cerrar <b>Flujo D8</b> se restaura la visibilidad previa.'),
   ('Reproducir y recorrer fotogramas', '<b>Reproducir</b> inicia la animación desde la posición seleccionada. Si estás en el último fotograma, vuelve al comienzo. <b>Pausar</b> se muestra en rojo mientras avanza. Usa <b>Ir al inicio</b>, <b>Retroceder un fotograma</b>, <b>Avanzar un fotograma</b> e <b>Ir al final</b> para revisar posiciones. Mantén pulsado un botón de fotograma para avanzar o retroceder repetidamente. El deslizador de <b>Velocidad</b> admite de 0,01× a 4× y abre a 0,13×.'),
   ('Seguir la flecha amarilla', 'La flecha amarilla de tamaño doble señala la ruta de mayor longitud horizontal por los enlaces D8, incluidos los diagonales, desde una celda de aporte hasta el cierre. Cuando existe una cota hipsométrica seleccionada, se destaca la ruta más larga entre los orígenes que cumplen el filtro. La marca permite seguir ese recorrido también en relieve y en el vídeo.'),
   ('Ajustes de animación', 'El panel abre desplegado, en vista 2D y con la rampa <b>Azul</b>. El formato inicial es <b>Flechas</b>, con longitud del 130 %, densidad, grosor y opacidad del 100 %, ralentización inicial de 1,8× y <b>Contorno de contraste</b> marcado. Puedes elegir <b>Rastros</b> o <b>Puntos</b>, y cambiar a la rampa <b>Violeta</b> o <b>Viridis</b>.'),
   ('Densidad, aportes y encuadre', '<b>Ajustes automáticos</b> adapta los símbolos a la escala y a la cuenca. <b>Intensificar el color por concentración</b> colorea el aporte acumulado que ha llegado desde aguas arriba. <b>Restablecer</b> recupera los ajustes iniciales. Usa <b>−</b>, <b>+</b> o <b>Encuadrar</b> para ajustar la vista.'),
 ]),
 ('Flujo D8 en relieve y exportación a vídeo', [
   ('Relieve 3D', 'Marca <b>Relieve 3D</b> para seguir los aportes sobre una representación del terreno del MDT activo. El relieve muestra una muestra de las cotas de esa malla. Al cambiar entre el mapa y el relieve, se mantiene la posición en la reproducción.'),
   ('Orientar la vista', 'En el relieve, arrastra con el botón izquierdo para girar o inclinar la vista y usa la rueda para acercar o alejar. Los botones <b>−</b> y <b>+</b> también ajustan el zoom. Pulsa <b>Encuadrar</b> para recuperar la perspectiva inicial.'),
   ('Descargar vídeo', 'Pulsa <b>Descargar vídeo</b> y elige el destino del archivo AVI. Se registra la vista activa, 2D o 3D, con los símbolos, la rampa, la velocidad y la flecha amarilla que corresponden a la configuración. Para documentar una vista concreta, encuadra la cuenca antes de exportar.'),
   ('Durante la exportación', 'El cuadro <b>Guardando vídeo AVI…</b> muestra el avance y ofrece <b>Cancelar</b>. Al terminar, el reproductor recupera su estado anterior. Si la exportación se cancela, se retira el archivo temporal y se conserva cualquier archivo previo en el destino.'),
   ('Interpretar la animación en clase', 'Empieza en el primer fotograma para observar los aportes repartidos por la cuenca, sigue su confluencia y localiza el cierre. Compara el conjunto de la cuenca con los aportes seleccionados desde una cota hipsométrica. Las posiciones y direcciones proceden de D8. El ritmo de reproducción es una ayuda visual para seguir los recorridos.'),
 ]),
 ('Recortes de P₀ y Pd-T', [
   ('Dónde empezar', 'Delinea la cuenca y comprueba el cierre y el MDT activo. En ambos diálogos de análisis, los recortes aparecen en las pestañas <b>Umbral Escorrentía (Po)</b> y <b>Lluvias Máximas (Pd-T)</b>.'),
   ('Umbral de escorrentía P₀', 'Pulsa <b>Recorte capa Po</b> y elige la capa base. Se propone <b>Po España (CLC2000)</b> de AdrLBallesteros, de <b>100 × 100 m</b>, del grupo de referencia de HidroCAUMAX. La otra opción es el <b>P0 de CAUMAX</b> de <b>500 × 500 m</b>, incluido también en Capas de referencia como <b>Po España (CLC2000) 500mx500v MITECO</b>. El recorte conserva la malla elegida y sus nombres de trabajo terminan en <b>_100x100.tif</b> o <b>_500x500.tif</b>. Los estadísticos se muestran en milímetros antes de aplicar β.'),
   ('Precipitación Pd-T', 'Elige el período en el selector situado junto a <b>Recorte capa Pd-T</b> y pulsa el botón. El selector ofrece las capas CEDEX de 2, 5, 10, 25, 100 y 500 años. El período del recorte puede elegirse independientemente del valor usado para <b>Consultar Pd(T)</b>.'),
   ('Capas en QGIS', 'QGIS muestra el último recorte de cada tipo fuera de <b>CAUMAX_CAPAS</b>. Puedes tener a la vez un recorte P₀ y otro Pd-T. El recorte guarda una copia de trabajo y conserva intacto el ráster oficial.'),
   ('Volver a los valores del original', 'Pulsa otra vez <b>Recorte capa Po</b> o <b>Recorte capa Pd-T</b> para crear una nueva copia y calcular sus estadísticos. Para P₀ puedes elegir la fuente en cada recorte. QGIS sustituye la capa anterior cuando el nuevo recorte está listo. El complemento conserva los archivos exportados y los que usa una consulta o un proyecto guardado.'),
   ('Franja y estadísticos', 'Con el MDT de <b>500 × 500 m</b>, el recorte incluye 1.000 m de franja alrededor de la divisoria, con <b>Buffer</b> desmarcada al empezar. En un MDT mejorado, por ejemplo 25 × 25, 5 × 5 o 2 × 2 m, incluye 500 m y comienza marcada. Desmarca la casilla para ver las celdas del recorte estricto. La casilla controla la visualización y los estadísticos se calculan con los datos válidos dentro de la divisoria.'),
 ]),
 ('Grupos hidrológicos HYSOGs y textura LUCAS', [
   ('Ver el mapa de grupos', 'Pulsa <b>Capas</b> en la barra y activa <b>HYSOGs250m · Grupos hidrológicos</b> en el árbol de QGIS. La cobertura incluida comprende la Península, Illes Balears, Canarias, Ceuta y Melilla. Puedes combinar su transparencia con <b>Corine Land Cover</b> para examinar los grupos bajo distintos usos del suelo.'),
   ('Interpretar las clases', 'HYSOGs250m clasifica el potencial relativo de escorrentía a escala regional. El grupo A tiene el menor potencial y el D el mayor. Una clase doble, por ejemplo <b>B/D</b>, indica B en condiciones drenadas y D en condiciones sin drenar. Consulta la <link href="https://daac.ornl.gov/cgi-bin/dsviewer.pl?ds_id=1566HSGs" color="#006F9B"><u>ficha oficial de ORNL DAAC</u></link> en inglés.'),
   ('Consultar una cuenca', 'Una vez calculada la divisoria, localiza <b>Grupos hidrológicos (HYSOGs)</b> en el bloque de P₀. En el análisis SNCZI, este bloque está en la pestaña <b>Umbral Escorrentía (Po)</b>. La tabla muestra el área de cada grupo dentro de la divisoria y su porcentaje de toda la cuenca, con un máximo de dos decimales. La fila <b>Sin datos</b> indica superficie sin cobertura válida.'),
   ('Vincular la tabla y el mapa', 'En cualquiera de los dos análisis, selecciona una fila para resaltar en QGIS las zonas del grupo dentro de la cuenca. Con la herramienta <b>Desplazar mapa</b> (mano), un clic dentro de la divisoria selecciona la fila del punto. El realce temporal funciona antes de generar el recorte y desaparece al cambiar de cuenca o cerrar el análisis.'),
   ('Recortar y guardar', 'Pulsa <b>Recorte capa HYSOGs</b> para añadir al mapa el recorte de la cuenca con los colores de sus clases. El recorte conserva la malla de HYSOGs, se carga fuera de <b>CAUMAX_CAPAS</b> y aparece visible con la leyenda plegada. Pulsa <b>Exportar HYSOGs</b> para guardar un GeoTIFF que conserva sus clases y paleta. Ambos diálogos proponen <b>Grupos Hidrológicos HYSOGs.tif</b>.'),
   ('Cargar GeoTIFF de referencia', 'En <b>Complementos → HidroCAUMAX</b>, <b>Cargar HYSOGs250m original…</b> admite el ráster de ORNL DAAC y <b>Cargar textura LUCAS…</b> el de textura USDA superficial (0 a 20 cm, 500 m) del <link href="https://esdac.jrc.ec.europa.eu/content/topsoil-physical-properties-europe-based-lucas-topsoil-data" color="#006F9B"><u>Centro Europeo de Datos de Suelos</u></link>. Usa <b>Descarga oficial</b> para abrir la fuente y <b>Seleccionar GeoTIFF…</b> para incorporar el archivo que hayas obtenido.'),
 ]),
 ('Usos del suelo CLC2000', [
   ('Localizar la tabla', 'En ambos diálogos, abre <b>Umbral Escorrentía (Po)</b>. <b>Usos del suelo CLC2000</b> aparece debajo de HYSOGs, con los botones a la derecha de la tabla cuando hay anchura suficiente. La tabla se actualiza al cambiar la resolución del MDT o la divisoria activa.'),
   ('Fuente cartográfica', 'El análisis usa el inventario vectorial <b>CORINE Land Cover 2000</b> de polígonos, publicado a escala 1:100.000. El servicio multiescala <b>Corine Land Cover · Ocupación del suelo</b> permanece disponible como fondo de referencia. Si falla la consulta, pulsa <b>Recorte capa CLC</b> y selecciona un archivo CLC2000 en formato GeoPackage, Shapefile o ZIP compatible. Consulta el <link href="https://centrodedescargas.cnig.es/CentroDescargas/corine-land-cover" color="#006F9B"><u>Centro de Descargas del CNIG</u></link>.'),
   ('Interpretar las superficies', 'La tabla muestra el <b>Código CLC</b>, el <b>Uso del suelo</b> y las superficies en <b>km²</b> y como <b>porcentaje de toda la cuenca</b>. Los valores proceden de la intersección de los polígonos con la divisoria activa. <b>Sin datos</b> identifica superficie sin una clase disponible. Un MDT más fino puede cambiar la divisoria y las superficies recortadas. El inventario CLC2000 conserva su propia escala cartográfica.'),
   ('Vincular la tabla y el mapa', 'Selecciona una fila con código para resaltar todas las zonas de ese uso dentro de la cuenca. El recorte estricto se muestra si está oculto o aún no está cargado. Con <b>Desplazar mapa</b> (mano), pulsa un polígono visible para seleccionar su fila. Si los recortes de CLC2000 e IGME se superponen, selecciona su capa visible en el árbol de QGIS para darle prioridad.'),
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
   ('Consultar los parámetros', 'Abre <b>Agroclimático</b> en el análisis SNCZI o IC-5.2. Los 17 parámetros de <b>Caracterización agroclimática</b> se actualizan con la divisoria activa al cambiar la resolución del MDT. Pulsa <b>i</b> para interpretar el parámetro. Debajo de la tabla están los botones, el estado y el bloque <b>Informe</b>.'),
   ('Fuente y malla de análisis', 'El complemento consulta los atributos de las zonas publicadas por el <link href="https://www.mapa.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agricultura/wms-inspire-agricultura" color="#006F9B"><u>servicio de Caracterización Agroclimática del MAPA</u></link>. Para el factor R consulta los valores numéricos publicados en los puntos de muestreo. Ambos se incorporan a una malla de análisis en EPSG:25830, normalmente de 1 km. En cuencas extensas, la malla puede ser más gruesa. <b>N.º de celdas</b> cuenta las celdas válidas del ráster agroclimático que aportan al resultado.'),
   ('Leer el valor de cuenca', 'La media pondera cada celda por su superficie dentro de la divisoria. Para intervalos cerrados se usa el punto medio y se indica <b>Media estimada (intervalos)</b>. Cuando hay intervalos abiertos se muestra la clase dominante y el límite de la media que pueda calcularse. En las clasificaciones, el resultado es la <b>Clase dominante</b> y su porcentaje de cuenca. La tabla indica la unidad publicada cuando está disponible.'),
   ('Ver capas y cambiar la simbología', 'Marca las capas en la primera columna y pulsa <b>Recortar capas</b> para verlas en QGIS. La rampa inicial se ajusta a cada parámetro. Selecciona una fila y usa <b>Rampa</b> para cambiar sus colores. <b>Buffer</b>, desmarcada inicialmente, muestra 500 m de contexto fuera de la divisoria. La tabla y la exportación usan el recorte estricto.'),
   ('Exportar y editar', '<b>Exportar capas</b> guarda las capas marcadas como GeoTIFF y su estilo QML en <b>C:\\HidroCAUMAX\\Agroclimatologia_Recortes</b> en Windows. Los nombres indican el parámetro y el MDT activo. Para editar, selecciona una fila y pulsa <b>Editar ráster</b>. Al aplicar cambios se guarda una copia de trabajo y se actualizan el mapa y la tabla.'),
 ]),
 ('Rampas y escalas de los recortes', [
   ('P₀ · arena a olivar', 'La rampa inicial de P₀ es <b>Terreno natural · arena → olivar</b>. La arena corresponde a valores bajos y el olivar a valores altos. La opacidad inicial es del 84 %.'),
   ('Pd-T · hielo a añil', 'La rampa inicial de Pd-T es <b>Precipitación intensa · hielo → añil</b>. El hielo corresponde a menores valores de precipitación y el añil a mayores valores. La opacidad inicial es del 90 %.'),
   ('Elegir otra rampa', 'Pulsa <b>Rampa</b> en la sección correspondiente y elige una de las siete paletas. La leyenda representa milímetros de menor a mayor. El cambio modifica la representación y conserva los valores del ráster, la divisoria y los estadísticos.'),
   ('Escala automática', 'En P₀, la escala automática puede realzar el contraste entre los percentiles 2 y 98 cuando hay suficientes datos válidos y variación. En Pd-T emplea el mínimo y el máximo del ráster. Consulta los límites de la leyenda al comparar dos recortes.'),
   ('Escala fija', 'En el menú <b>Rampa</b>, elige <b>Escala fija…</b> e indica el mínimo y el máximo en milímetros. Usa los mismos límites para comparar dos representaciones de una misma variable. <b>Escala automática</b> recupera la escala calculada. El informe PDF recoge la rampa y los límites disponibles al generarlo.'),
 ]),
 ('Editar celdas desde el mapa y la tabla', [
   ('Abrir el editor', 'Con el recorte cargado, pulsa <b>Editar ráster</b> en P₀ o Pd-T. El editor queda abierto mientras trabajas en el mapa y activa <b>Seleccionar en mapa</b>. Puedes desactivar ese botón para usar otras herramientas de QGIS y activarlo de nuevo para retomar la selección.'),
   ('Una celda o varias', 'Haz clic en el mapa para seleccionar una celda. Usa <b>Ctrl+clic</b> para añadir o quitar celdas. Arrastra para seleccionar las celdas válidas de un rectángulo. La selección y el resaltado se sincronizan entre el mapa y la tabla.'),
   ('Iniciar la edición', 'Haz doble clic en una celda válida del mapa, o clic derecho en una celda seleccionada para aplicar una operación a la selección. En la tabla, haz doble clic en una celda y confirma con <b>Intro</b>. <b>Asignar valor…</b> actúa sobre todas las celdas seleccionadas.'),
   ('Celdas y valores válidos', 'Las celdas grises corresponden a NoData o a posiciones excluidas. Los nuevos valores se expresan en milímetros, han de ser finitos y no negativos, y deben poder guardarse en el recorte. El editor muestra cuántas celdas están seleccionadas y cuántas tienen cambios pendientes.'),
   ('Comprobar la selección', 'Antes de confirmar una operación, comprueba en el mapa que el resaltado coincide con la zona de la cuenca que deseas editar. Puedes realizar varias operaciones sucesivas con el editor abierto.'),
 ]),
 ('Operaciones, deshacer y guardar', [
   ('Valor, suma y factor', '<b>Asignar un valor</b> escribe los mismos milímetros en todas las celdas seleccionadas. <b>Sumar una cantidad</b> añade el mismo incremento al valor actual de cada celda. Usa una cantidad negativa para restar. <b>Multiplicar por un factor</b> aplica una proporción, por ejemplo 1,2 para pasar de 20 a 24 mm.'),
   ('Dos operaciones de porcentaje', '<b>Aplicar un porcentaje del valor actual</b> expresa qué proporción conservar. Con 110 %, una celda de 20 mm pasa a 22 mm. <b>Aumentar o reducir en un porcentaje</b> expresa la variación. Con −10 %, esa misma celda de 20 mm pasa a 18 mm.'),
   ('Media y percentiles de referencia', 'La <b>media</b> y los <b>percentiles 10, 50 y 90</b> se calculan con las celdas válidas que están dentro de la divisoria y fuera de la selección. El percentil 50 es la mediana. Se asigna el mismo estadístico a toda la selección. Hace falta al menos una celda válida de referencia.'),
   ('Aplicar y ver el resultado', 'Pulsa <b>Aplicar</b> para guardar un GeoTIFF independiente y cargar la nueva copia en QGIS. La tabla, la rampa y los estadísticos se actualizan automáticamente. Con <b>Escala automática</b> se recalculan los límites de la rampa. Si seleccionaste <b>Escala fija</b>, el nuevo valor toma su color según esa escala.'),
   ('Guardar cambios pendientes', 'Usa <b>Guardar copia y recalcular</b> para guardar los cambios pendientes y cerrar el editor tras el guardado. Si el guardado falla puedes intentarlo otra vez. Para guardar y seguir editando, confirma la celda con <b>Intro</b> o usa <b>Aplicar</b> al editar la selección.'),
   ('Deshacer y cerrar', '<b>Deshacer edición</b> recupera los valores con los que abriste el editor y conserva la selección. Si ya guardaste cambios, recalcula la copia restaurada. <b>Cancelar</b> conserva la última copia aplicada y descarta lo que siga pendiente. El ráster oficial queda intacto.'),
 ]),
 ('Consultar los cuantiles Pd y el período T', [
   ('Precipitaciones máximas anuales en la cuenca (CEDEX, 500x500m)', 'Este encabezado aparece en <b>Lluvias Máximas (Pd-T)</b> de IC-5.2 y SNCZI. La tabla presenta media, extremos, desviación típica y cobertura. Pd se expresa en mm y T en años. Los resultados se actualizan al cambiar el MDT o editar el ráster.'),
   ('Consultar Pd(T)', 'Escribe el período para estimar Pd. Con perfiles por celda se interpola en ln(T) sobre la superficie válida común. En IC-5.2 se muestra Pd(T100) media <font color="#C00000"><b>= 80,76 mm</b></font>, con el T y la media efectivos; también se conservan mediana, extremos y desviación espacial.'),
   ('Aplicar al Método Racional', 'La media del período utilizado en el cálculo se aplica automáticamente a <b>Precipitación (mm)</b> y recalcula Q. La celda tiene fondo azul muy claro y valor azul oscuro, que pasa a rojo al cambiar respecto al original. Consultar otro T en el gráfico no cambia el T del cálculo. Los períodos no estándar y la crecida ordinaria usan los seis cuantiles actualizados.'),
   ('Consultar T(Pd) y extrapolar', 'Introduce milímetros para buscar T. Lee las soluciones múltiples o intervalos que devuelva la curva. <b>Permitir extrapolación</b> habilita estimaciones fuera de los cuantiles disponibles; la consulta lo indica. Pd es la media en la cuenca de cuantiles puntuales de lluvia máxima diaria.'),
   ('Gráficos en paralelo', '<b>Pd vs. T</b> y <b>T vs. Pd</b> se ajustan al ancho del cuadro. El selector CEDEX y el botón de recorte permiten obtener el ráster del período elegido.'),
   ('Torrencialidad de la lluvia (CEDEX, 500x500m)', 'La fila <b>Factor de Torrencialidad (K) [I1/Id] =</b> y su valor permanecen en una sola línea bajo las gráficas de IC-5.2 y SNCZI. El valor dinámico es rojo y negrita. Si falta ancho, la fila permite desplazamiento horizontal. Es la media adimensional de <b>I1Id</b> de CAUMAX, ponderada por área válida de la divisoria; se actualiza con el MDT y excluye NoData y valores no positivos.'),
   ('Recortar, exportar y editar K', '<b>Recortar capa K</b> conserva los colores, clases y transparencias originales al editar, exportar y reabrir. <b>Buffer</b> muestra la franja exterior, excluida de la media. <b>Editar ráster</b> modifica una copia y actualiza la media; <b>Exportar capa K</b> la guarda. En IC-5.2 se aplica a <b>I1/Id</b> del Método Racional y actualiza Q. Si un recorte antiguo sigue negro tras actualizar, pulsa otra vez <b>Recortar capa K</b> y exporta la nueva copia.'),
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
   ('Nombres propuestos', 'Para P₀, ambos diálogos sugieren <b>Umbral Escorrentia Po_100x100.tif</b> o <b>Umbral Escorrentia Po_500x500.tif</b>, según la resolución de la capa base. Para Pd-T, ambos diálogos sugieren <b>Pd-T100.tif</b> para 100 años, <b>Pd-T25.tif</b> para 25 años y el nombre equivalente para los demás períodos del selector. Puedes cambiar el destino.'),
   ('Gráficos vinculados a sus tablas', 'Pulsa <b>Exportar XLS</b> en la esquina superior derecha de la <b>Curva Hipsométrica</b>, el <b>Perfil Longitudinal Curso Principal</b> o el par de gráficas <b>Pd vs. T</b> y <b>T vs. Pd</b>. El libro contiene los datos en tablas y los gráficos vinculados a las celdas del propio archivo.'),
   ('Elegir el formato Excel', 'El formato predeterminado es <b>XLSX</b>. <b>Excel 97-2003 (.xls)</b> se ofrece cuando hay un conversor compatible y el contenido cabe en los límites del formato. Conserva el libro XLSX si necesitas trabajar con una serie extensa.'),
   ('Informe PDF y sesión de trabajo', 'El pie <b>Informe</b> permanece visible debajo de las seis pestañas de ambos análisis, incluida <b>Aguacero Bloques</b>. Usa <b>Informe (PDF)</b> para documentar la cuenca. Usa <b>Guardar Aplicación</b> o <b>Guardar consulta Caudales SNZI</b> para recuperar más adelante el estado del análisis y las copias editadas.'),
 ]),
 ('Guardar cierres, divisorias y aplicaciones', [
   ('Guardar Cierre', 'En el análisis, guarda la posición de la cruz azul. Desde la barra GEA, guarda el punto del cálculo nativo de CAUMAX. En todos los diálogos propone <b>IC-5.2 Método Racional Punto de Cierre.shp</b>. Puedes cambiar el nombre o elegir otra carpeta.'),
   ('Guardar Divisoria', 'Exporta la divisoria del cálculo a SHP o GeoPackage. El nombre SHP propuesto es <b>IC-5.2 Método Racional Divisoria.shp</b> en todos los diálogos. En la barra GEA, la carpeta sugerida es <b>C:\\HidroCAUMAX\\Capas_Generadas</b>. Conserva juntos los archivos auxiliares del SHP y el estilo QML cuando se genere.'),
   ('Guardar Aplicación', 'En el análisis de cuenca IC-5.2, esta acción guarda un JSON en <b>C:\\HidroCAUMAX\\IC-5.2 Aplicaciones</b>. El nombre identifica el cierre, por ejemplo <b>IC-5.2 Método Racional_X347325_Y4682200.json</b>.'),
   ('Guardar consulta SNCZI', 'Usa <b>Guardar consulta Caudales SNZI</b> en el análisis de la consulta de caudales máximos. Se propone la carpeta <b>ConsultaMapasMaximos</b>. Los datos de ambos procesos siguen separados y no se renombran de forma indiscriminada. En la cuenca IC-5.2, <b>Abrir Aplicación</b> permite recuperar aplicaciones del mismo método.'),
   ('Antes de guardar', 'Verifica coordenadas, resolución, caudales, geometría y estado de los recortes. Si el guardado muestra algún aviso, lee qué resultados ha podido conservar.'),
 ]),
 ('Abrir proyecto: identificación automática', [
   ('Una sola entrada', 'El botón <b>Abrir proyecto</b> de la barra superior permite elegir un JSON de cualquiera de las dos carpetas de C:\\HidroCAUMAX o un paquete <b>.hidrocuenca</b>. El JSON recupera los formularios y los resultados históricos. El paquete carga las capas con sus estilos y recupera su encuadre en EPSG:25830.'),
   ('Identificación por contenido', 'HidroCAUMAX distingue la consulta SNCZI de la aplicación IC-5.2 mediante el contenido del JSON. Puedes seleccionar el archivo desde otra carpeta aunque se haya cambiado su nombre.'),
   ('Restauración', 'Según el tipo, se abre el diálogo oficial <b>consulta de capas de caudales máximos (SNCZI)</b> o <b>Método Racional IC-5.2</b>, junto a la ventana HidroCAUMAX que recupera el análisis completo y sus estados válidos. Los campos nativos recuperados se muestran como <b>instantánea histórica</b>: no se reconstruye el objeto original de cálculo CAUMAX ni se recalculan rásteres en silencio. Para generar un cálculo o informe nativo nuevo, hay que ejecutarlo expresamente.'),
   ('Seguridad y trazabilidad', 'Un JSON inválido, con campos duplicados, corrupto, demasiado grande o sin integridad suficiente produce un error comprensible y no modifica la sesión vigente. El lector conserva la validación del formato y no carga ni ejecuta contenido externo.'),
   ('Compatibilidad', 'Los archivos históricos <b>.caumax.json</b> siguen siendo aceptados. <b>Abrir proyecto</b> también admite paquetes <b>.hidrocuenca</b> para cargar sus capas.'),
 ]),
 ('Informes, control de calidad y reproducibilidad', [
   ('Informe PDF', '<b>Informe (PDF)</b> recoge datos de la cuenca, gráficos, cartografía, indicadores e interpretaciones disponibles. Antes de compartirlo se debe comprobar el nombre del punto de cierre, periodo, unidades, resolución activa y procedencia de los datos.'),
   ('Estadística y figuras', 'La morfología e hipsometría se calculan sobre la superficie válida. La referencia de cada indicador, su unidad y su interpretación deben ser coherentes entre tabla, exportación JSON y PDF.'),
   ('Rasters y validación', 'No se debe afirmar que un D8 es correcto solo porque existe un TIFF. Debe validarse su resolución, extensión, georreferenciación, códigos ESRI y coherencia con el MDT y el punto de cierre.'),
   ('Reapertura de resultados', 'Al abrir un JSON, el diálogo recupera los cálculos guardados. Si faltan archivos que usó esa consulta, revisa los avisos antes de repetir los cálculos o intentar volver a cargar las capas.'),
 ]),
 ('Actualizar, limpiar y resolver incidencias', [
   ('Actualizar', 'Pulsa <b>Actualizar</b> en la barra o en el aviso de QGIS. Si hay una actualización compatible, se descarga el paquete, se comprueba su integridad y se instala. Espera al aviso <b>Actualización de HidroCAUMAX completada</b>. Si hay un cálculo activo, termina o cancela el trabajo antes de volver a intentarlo.'),
   ('Limpieza de mapa', 'El menú, el botón de la barra y los botones rojos del Método Racional y de la ventana D8 ejecutan la <b>misma limpieza directa</b>. Retiran de QGIS las capas de resultados y referencias gestionadas, y cancelan las tareas que podrían volver a añadirlas. Conservan todos los archivos generados, exportaciones, copias de seguridad y cachés, dentro de <b>C:\\HidroCAUMAX</b> o en cualquier otra carpeta. Las capas oficiales de CAUMAX y las capas ajenas a HidroCAUMAX siguen cargadas.'),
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
    return Paragraph(txt.replace('P₀', 'P<sub>0</sub>'), styles[style])

def make_table(rows, headers=('Control', 'Función / destino')):
    body=[[para(escape(str(a)),'table'),para(escape(str(b)),'table')] for a,b in [headers, *rows]]
    obj=Table(body,colWidths=[145,347],hAlign='LEFT')
    obj.setStyle(TableStyle([
       ('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#DBEEF5')),
       ('LINEBELOW',(0,0),(-1,-1),0.4,colors.HexColor('#D6E4E9')),
       ('BOTTOMPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),5),
       ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6)]))
    return obj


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
        if len(self.catalogs[0]) != len(self.catalogs[1]):
            raise ValueError('Los catálogos de rampas deben tener el mismo tamaño.')
        self.width = 492
        self.height = 32 + 54 * len(self.catalogs[0])

    def draw(self):
        canvas = self.canv
        titles = ('Umbral de escorrentía P0 (mm)', 'Precipitación Pd-T (mm)')
        for col, (kind, title, options) in enumerate(zip(('po', 'pd'), titles, self.catalogs)):
            x = col * 252
            canvas.setFont('HCMbold', 9)
            canvas.setFillColor(NAVY)
            canvas.drawString(x, self.height - 12, title)
            for row, (key, caption, palette) in enumerate(options):
                top = self.height - 28 - row * 54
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


TITLE_NAMES = ['Portada', 'Índice'] + [name for name, _, *rest in CHAPTERS]
story = [
    Spacer(1, 128),
    anchored_title('HidroCAUMAX v.1.0', 'Portada', 'cover', 'title'),
    para('Manual integral de usuario', 'h1'),
    Spacer(1, 8),
    para(f'Revisión {REVISION} · {REVIEW_DATE}', 'h2'),
    para('Consulta de caudales máximos SNCZI y Método Racional IC-5.2 en QGIS.'),
    para('Delineación de cuencas, MDT de 500 a 2 m, rásteres de morfología y drenaje, recortes y edición de P₀, Pd-T, torrencialidad K y erosividad R-USLE, aguaceros por bloques, grupos hidrológicos HYSOGs, usos del suelo CLC2000, hidrogeología, clima de cuenca, animación de Flujo D8 e informes.'),
    Spacer(1, 26),
    para('JM Diez-Hernández', 'h2'),
    Spacer(1, 22),
    para('<link href="#contents" color="#006F9B"><u>Abrir el índice</u></link>', 'index'),
    PageBreak(),
    anchored_title('Índice', 'Índice', 'contents'),
]
for i, title in enumerate(TITLE_NAMES[2:], 1):
    story.append(para(f'<link href="#chapter-{i}"><b>{i + 2:02d}</b> · {escape(title)}</link>', 'index'))
for num, (name, entries, *tables) in enumerate(CHAPTERS, 1):
    story.append(PageBreak())
    story.append(anchored_title(f'{num:02d} / {name}', name, f'chapter-{num}'))
    if name == 'Rampas de P₀ y Pd-T':
        story.append(RampCatalog())
        story.append(Spacer(1, 8))
    for key,body in entries:
        story.append(para(escape(key),'h2'))
        if body: story.append(para(body))
        if body is None and tables:
            headers = (('Campo / variable', 'Origen, color y actualización')
                       if name == 'Método Racional: variables y colores'
                       else ('Control', 'Función / destino'))
            story.append(make_table(tables[0], headers))
            story.append(Spacer(1,5))

def footer(canvas,doc):
    canvas.saveState()
    canvas.setStrokeColor(BLUE); canvas.setLineWidth(0.7)
    canvas.line(48,807,547,807)
    canvas.setFillColor(NAVY); canvas.setFont('HCM',7.9)
    canvas.drawString(48,817,'HidroCAUMAX v.1.0  |  Manual integral de usuario')
    canvas.drawString(48,29,f'Revisión {REVISION} · {REVIEW_DATE}')
    canvas.drawRightString(547,29,f'Página {doc.page}')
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
            'sources_sha256': {
                path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                for path in (Path(__file__).resolve(), RAMP_SOURCE)
            },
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
