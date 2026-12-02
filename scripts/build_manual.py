"""Genera el manual integral de HidroCAUMAX v1.0.51.

El PDF, el manifest pages.json y las imágenes page-NN.png proceden de una
misma generación; el manual_dialog.py de HidroCAUMAX verifica su SHA256.
"""
from pathlib import Path
from xml.sax.saxutils import escape
import ast, hashlib, json
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether, Flowable
import pypdfium2

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'src' / 'caumax_consulta' / 'docs' / 'manual'
OUT.mkdir(parents=True, exist_ok=True)
FONT_OPTIONS = [
    (Path('C:/Windows/Fonts/arial.ttf'), Path('C:/Windows/Fonts/arialbd.ttf')),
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
 'h2': ParagraphStyle('h2',fontName='HCMbold',fontSize=11,leading=15,textColor=BLUE,spaceBefore=10,spaceAfter=6),
 'body': ParagraphStyle('body',fontName='HCM',fontSize=9.4,leading=15,spaceAfter=8),
 'small': ParagraphStyle('small',fontName='HCM',fontSize=8,leading=12,spaceAfter=6,textColor=GREY),
 'table': ParagraphStyle('table',fontName='HCM',fontSize=8.2,leading=11.5),
 'foot': ParagraphStyle('foot',fontName='HCM',fontSize=7.6,leading=10,textColor=GREY),
}
# Títulos = páginas: el visor de ayuda muestra una miniatura por página.
CHAPTERS = [
 ('Introducción y alcance', [
   ('Objetivo', 'HidroCAUMAX amplía el complemento oficial <b>CAUMAX 3.0</b> en QGIS. Permite consultar los caudales máximos de SNCZI, trabajar con el Método Racional (IC-5.2), delimitar y caracterizar cuencas, visualizar información hidrológica y producir cartografía y documentos exportables.'),
   ('Dos procesos hidrológicos', 'La <b>consulta de capas de caudales máximos</b> utiliza la cartografía oficial de caudales y sus periodos de retorno. El <b>Método Racional</b> determina el caudal de cálculo a partir de las variables del emplazamiento. Los resultados guardados en JSON identifican su método de origen; no deben interpretarse como equivalentes.'),
   ('Principio de integridad', 'La aplicación distingue <b>datos originales</b> (CAUMAX y servicios cartográficos), <b>productos calculados</b> (MDT, direcciones D8, drenaje y cuenca) y <b>exportaciones</b> (JSON, TIFF, SHP o PDF). Los resultados se guardan en C:\\HidroCAUMAX, fuera de la carpeta de instalación del complemento.'),
   ('Edición', 'Manual revisado el 02/12/2026 para el código 1.0.51. La apertura inteligente de proyectos recupera JSON SNCZI e IC-5.2 en sus ventanas originales. Los cálculos históricos se recuperan como instantáneas verificadas y se necesitan las fuentes de datos originales para volver a calcular.'),
 ]),
 ('Instalación y barra de herramientas', [
   ('Requisitos', 'Se requiere QGIS 3 compatible y el complemento <b>CAUMAX 3.0</b> activado. El paquete de HidroCAUMAX incluye herramientas para el cálculo D8 y la exportación de resultados. La instalación puede realizarse con ZIP o instalador Windows de la publicación verificada.'),
   ('Barra HidroCAUMAX', 'El botón <b>HidroCAUMAX v.1.0</b> activa la acción original <b>CAUMAX → Cargar capas CAUMAX</b>; no sustituye al cargador de CAUMAX. El menú del complemento incluye una acción independiente para <b>restaurar las herramientas HidroCAUMAX</b>.'),
   ('Acciones', None),
 ], [
   ('Capas','Mostrar u ocultar las capas de referencia gestionadas; permite cancelar su carga.'),
   ('Abrir proyecto','Elegir un JSON de consulta SNCZI o de aplicación IC-5.2; recuperar el tipo y el estado que corresponde.'),
   ('Limpiar capas','Retirar los resultados o referencias gestionados, con las reglas de conservación específicas.'),
   ('Actualizar','Consultar la publicación estable, verificarla e instalar una versión compatible.'),
   ('Ayuda','Mostrar este manual sin conexión; el botón Abrir PDF usa el lector del equipo.'),
 ]),
 ('Carpetas y organización de resultados', [
   ('Raíz de resultados', 'En Windows las exportaciones se organizan bajo <b>C:\\HidroCAUMAX</b>, independientemente del usuario de Windows o del perfil de QGIS. La carpeta del plugin en python/plugins contiene el código y los recursos instalados.'),
   ('Directorios funcionales', None),
   ('Migración de aplicaciones', 'La carpeta antigua <b>Proyectos</b> pasa a llamarse <b>IC-5.2 Aplicaciones</b>. Los archivos anteriores no deben perderse ni sobrescribirse: ante nombres idénticos con contenido diferente se detiene la migración y se informa del conflicto.'),
   ('Conservación', 'Los resultados exportados permanecen en disco aunque se cierre el diálogo; no se vuelven a introducir automáticamente en el mapa tras reiniciar QGIS. El proyecto QGIS, por sí mismo, no es sustituto del JSON de consulta.'),
 ], [
   ('ConsultaMapasMaximos','Consultas SNCZI completas en .json.'),
   ('IC-5.2 Aplicaciones','Aplicaciones de Método Racional completas en .json.'),
   ('PoRecortes','Ráster de umbral P₀ recortado en GeoTIFF.'),
   ('PdRecortes','Ráster Pd-T recortado en GeoTIFF.'),
   ('ResolucionMejorada','Productos MDT, direcciones D8 y redes de drenaje generados.'),
   ('Capas_Generadas / Informes','Cierres, divisorias y documentos exportados.'),
 ]),
 ('Capas de referencia y cartografía', [
   ('Activación y leyendas', 'El botón <b>Capas</b> administra el grupo de referencias HidroCAUMAX. Las capas y subgrupos pueden iniciarse apagados y plegados. La imagen de satélite se sitúa fuera del grupo de referencia según el árbol de capas.'),
   ('Catálogo', 'Incluye estaciones de precipitación AEMET, extensión de zonas inundables y peligrosidad SNCZI, Google Satellite y Terrain, tramos de ríos Pfafstetter, caracterización agroclimática, IGME, Corine Land Cover y el ráster local P₀ España (CLC2000). Cada recurso tiene una fuente, escala, fecha y cobertura propias.'),
   ('Comportamiento WMS/XYZ', 'Las capas de servicios remotos solicitan imágenes de la zona y escala visibles cuando están activadas. Si una referencia aparece vacía, comprueba la conexión, cobertura del servicio, escala y visibilidad en el árbol de QGIS.'),
   ('Redes de referencia', 'La <b>red superior a 50 km²</b> se muestra en violeta/rosa intenso. La red de cuencas menores de 50 km² conserva su tratamiento independiente. No deben confundirse sus geometrías al establecer el cierre o al generar capas D8.'),
   ('No destrucción', 'Al retirar las referencias se conservan los archivos originales, los productos exportados y las capas ajenas que el usuario haya añadido por su cuenta.'),
 ]),
 ('Consulta SNCZI de caudales máximos', [
   ('Acceso', 'En CAUMAX selecciona <b>Mapa de caudales máximos → Consulta de capas de caudales máximos</b>. Este diálogo conserva la consulta nativa de CAUMAX, con coordenadas y periodos de retorno.'),
   ('Periodos', 'Los mapas de caudales máximos corresponden a <b>2, 5, 10, 25, 100 y 500 años</b>. En la ventana SNCZI se elige uno de estos mapas nativos. Las opciones de interpolación Q-T son herramientas diferentes y no sustituyen por sí mismas un mapa oficial. Verifica siempre el punto, su sistema de coordenadas y la capa oficial seleccionada.'),
   ('Análisis de cuenca', 'El acceso <b>SNCZI - Análisis Cuenca</b> integra la delineación, la tabla de morfología con <b>J y J10-85</b>, la hipsometría y el perfil longitudinal interactivo de altitud y pendiente. Permite generar, configurar la rampa, exportar y editar copias de los recortes <b>P₀</b> y <b>Pd-T</b>. Los resultados Qci conservan sus fuentes oficiales.'),
   ('Guardado', 'La consulta se guarda como documento JSON completo en <b>C:\\HidroCAUMAX\\ConsultaMapasMaximos</b>. Un nombre histórico típico es <b>Consulta_Mapas_Caudales_Máximos_naturales (Qci-n).json</b>. <b>Abrir Consulta</b>, dentro de esta ventana de cuenca, admite documentos SNCZI; para cambiar de método utiliza el botón de la barra superior.'),
   ('Restauración', 'El botón superior <b>Abrir proyecto</b> debe distinguir las consultas SNCZI leyendo el tipo del documento y devolverlas a su entorno, sin recalcular sobre fuentes distintas ni cargar automáticamente archivos temporales desaparecidos.'),
 ]),
 ('Método Racional IC-5.2: funcionamiento', [
   ('Preparar las entradas', 'Selecciona el punto de cierre, coordenadas en el sistema nativo del método y el periodo de retorno. En <b>Configurar capas de cálculo</b> puedes elegir MDT, direcciones de flujo, P₀, precipitación, factor de torrencialidad y cuenca mínima; la pareja MDT/D8 debe ser compatible en CRS, tamaño de celda y origen de malla.'),
   ('Dos cálculos', 'El <b>Calcular</b> original de CAUMAX obtiene el resultado individual. <b>Calcular Q vs. T</b>, incorporado por HidroCAUMAX, utiliza las variables del método y abre la tabla y gráfica de frecuencia. No deben confundirse los resultados provisionales con un cálculo final validado.'),
   ('Barra GEA', None),
   ('Presentación', 'El logotipo GEA está a la izquierda de la fila superior. <b>Limpiar capas</b> aparece separado a la derecha de las acciones de guardado.'),
 ], [
   ('Fila superior','Guardar Cierre | Guardar Divisoria | Guardar IC-5.2 | Limpiar capas'),
   ('Fila inferior','Calcular Q vs. T | IC-5.2 Análisis Cuenca | Mejorar resolución MDT'),
 ]),
 ('Tabla Q-T e interpolación', [
   ('Tabla de caudales', 'La tabla Q(T) reúne los periodos 2, 5, 10, 25, 100 y 500 años y el introducido por el usuario, evitando periodos duplicados. Los caudales se presentan en m³/s, con coma decimal y redondeo de visualización que no afecta al cálculo interno.'),
   ('Interactividad y etiquetas', 'Seleccionar una fila resalta su punto en el gráfico y seleccionar un punto activa su fila. <b>Etiqueta</b> muestra el periodo precedido por T y el caudal con dos decimales: <b>T2; 2,84</b>. Se dispone de cuadrícula y escala logarítmica del periodo. La rueda modifica el zoom, el arrastre desplaza y el doble clic restablece la vista.'),
   ('Consultas bidireccionales', 'En <b>Periodo → caudal</b>, el campo <b>Periodo de retorno (T)</b> utiliza años enteros, sin decimales: por ejemplo, <b>97</b>. Sus flechas avanzan de uno en uno. <b>Caudal → periodo</b> admite caudales con dos decimales y puede devolver un periodo fraccionario. La interpolación se realiza respecto a log(T) entre resultados disponibles; el formato de pantalla no altera la precisión interna.'),
   ('Extrapolación', '<b>Permitir extrapolación</b> se encuentra desmarcado por defecto. Si se activa, permite prolongar Q respecto de T mediante la tendencia extrema según el algoritmo implementado; el tramo extrapolado se dibuja discontinuo. La consulta inversa Q → T se mantiene dentro del rango admisible.'),
   ('Interpretación', 'La tabla y el gráfico tienen carácter auxiliar a la evaluación hidrológica. Compara los resultados con los datos básicos, las hipótesis del método y el periodo de retorno exigible en la aplicación.'),
 ]),
 ('Delineación y análisis de cuenca', [
   ('Cuenca original y mejorada', 'La consulta presenta la divisoria, el curso principal y los parámetros hidrológicos disponibles. Las variantes de resolución deben conservar la procedencia de su malla. La selección de la cuenca activa determina qué geometría se usa en los índices e informes.'),
   ('Geometría y suavizado', 'Los controles <b>Contorno</b>, <b>Suavizada</b> y <b>Grado</b> permiten visualizar la divisoria calculada y su suavizado sin sustituir el cálculo original. Guarda los resultados solo después de comprobar el cierre y el trazado.'),
   ('Controles de selección', 'En IC-5.2, <b>Ver malla</b> muestra la cuadrícula. <b>Nueva selección</b> actualiza las coordenadas en CAUMAX. Después, calcula las variables intermedias y abre <b>IC-5.2 Análisis Cuenca</b>. Al estrechar la ventana, los controles se redistribuyen y la tabla y las gráficas se ajustan al ancho disponible.'),
   ('Ajuste de cierre a 25 m', 'En <b>Ajuste Punto de Cierre</b>, el ajuste al cauce D8 y la aceptación de una cuenca diferente aparecen marcados. Con <b>Elegir en el mapa</b> puedes arrastrar la cruz azul. El ajuste propone una celda conectada al cauce de referencia. Para elegir deliberadamente otra cuenca, desactiva el ajuste automático. Pulsa <b>Aplicar cierre</b> para recalcular.'),
   ('Cobertura y curso principal', 'Desde el cierre confirmado, el algoritmo D8 sigue el drenaje aguas arriba. Si la divisoria toca el límite del MDT, se comprueba una cobertura mayor antes de aceptar el resultado.'),
   ('Morfología', 'La tabla incluye las pendientes medias J y J10-85 del curso principal, en m/m, junto con los demás parámetros y sus interpretaciones. Los valores sin datos se indican como no disponibles.'),
   ('Red principal SNCZI', 'Para el análisis asociado a la consulta de caudales máximos y las herramientas D8 se distingue la cuenca apoyada en la <b>red violeta &gt; 50 km²</b> de la red negra &lt; 50 km², preservando los respectivos cálculos.'),
 ]),
 ('Hipsometría y selección sobre el mapa', [
   ('Curva hipsométrica', 'La curva relaciona la superficie de cuenca con las cotas topográficas de la resolución activa. Pueden visualizarse las distribuciones dimensionales o adimensionales de la curva y sus indicadores.'),
   ('Selección interactiva', 'Al seleccionar una altitud de la curva se resaltan en el mapa las celdas que se encuentran <b>por debajo de la cota elegida</b>. El resaltado utiliza un marrón más claro, <b>#8B6B42</b>, y no modifica las elevaciones del MDT. El rótulo y el resumen de la selección utilizan coma decimal: por ejemplo, <b>815,00 m</b> y <b>10,173 km²</b>. La altitud se muestra con dos decimales y el área con tres.'),
   ('Transparencia', 'El deslizador de transparencia va de <b>0 a 100 % hacia la derecha</b>, del resultado opaco a transparente. El estado se conserva con la sesión cuando el formato lo admite, manteniendo compatibilidad con los JSON anteriores.'),
   ('Perfil longitudinal', 'El abscisado va desde el cierre hasta el final de <b>L</b> en ambos modos. <b>L10-85</b> superpone el tramo verde con extremos amarillos. La cabecera muestra las longitudes o pendientes medias correspondientes. El gráfico sigue enlazado al mapa.'),
   ('Exportar XLS', 'La curva, el perfil y el par de gráficas Pd–T guardan un libro con sus tablas y gráficos vinculados. El formato predeterminado es <b>XLSX</b>. El formato <b>XLS 97-2003</b> requiere un conversor compatible.'),
   ('Lectura crítica', 'Una curva o resaltado solo puede ser válido si corresponde al MDT y a la geometría usados en el análisis. Al cambiar la resolución se revisa el estado de selección y se recalculan los resultados dependientes.'),
 ]),
 ('Mejora de resolución MDT y generación D8', [
   ('Resoluciones', 'La referencia original es de <b>500 × 500 m</b>. Las alternativas incluyen <b>25 × 25 m</b> y <b>5 × 5 m</b> cuando exista cobertura de datos suficiente. Una malla de 5 m representa 25 veces más celdas que una de 25 m para la misma superficie.'),
   ('Proceso', 'Se obtiene el MDT, la dirección de flujo compatible y una red de drenaje. Se verifica la correspondencia de extensión, sistema de coordenadas, origen de celda y resolución. El punto de cierre puede ajustarse sin introducir un desplazamiento artificial oculto.'),
   ('Reglas Esri-D8', 'Las direcciones deben tener códigos <b>E=1, SE=2, S=4, SW=8, W=16, NW=32, N=64, NE=128</b>. No se deben alimentar los cálculos CAUMAX directamente con un código interno TauDEM incompatible.'),
   ('Recalcular con el MDT y D8 mejorados', 'En el Método Racional, abre <b>Mejorar resolución MDT</b> y pulsa <b>Generar capas D8</b>. Exporta los TIFF de MDT y Esri-D8 y elígelos en <b>Configurar capas de cálculo</b>. En CAUMAX, ejecuta <b>Calcular variables intermedias</b> y <b>Calcular</b>.'),
   ('En consultas de caudales máximos', 'La acción D8 adicional se sitúa <b>debajo de Resolución MDT y antes de Suavizado divisoria</b>. Debe basarse en la cuenca de la red violeta &gt; 50 km², manteniendo independiente el tratamiento de la red negra &lt; 50 km².'),
   ('Capas y limpieza', 'Los resultados se agrupan en <b>HidroCAUMAX · Drenaje Esri-D8</b>. Deben evitarse grupos y divisorias duplicados al alternar 25 m y 5 m. Cancelar detiene la tarea; no deben aparecer productos tardíos después de cancelar.'),
 ]),
 ('Recortes de P₀ y Pd-T CEDEX', [
   ('Umbral P₀', 'El recorte P₀ de una aplicación de Método Racional utiliza el punto de cierre y su área asociada. Se propone la carpeta <b>C:\\HidroCAUMAX\\PoRecortes</b>.'),
   ('Nombre de P₀ en IC-5.2', '<b>IC-5.2 Método Racional_Umbral Po_X347325_Y4682200.tif</b>. Los números X/Y deben sustituirse automáticamente por las coordenadas del cierre real, expresadas en metros.'),
   ('Precipitación Pd-T', 'El recorte del ráster de precipitación de duración diaria <b>Pd-T CEDEX</b> utiliza el periodo y archivo oficial seleccionados. Se propone la carpeta <b>C:\\HidroCAUMAX\\PdRecortes</b>.'),
   ('Nombre Pd-T en IC-5.2', '<b>IC-5.2 Método Racional_Pd-T_X347325_Y4682200IC.tif</b>. El sufijo literal <b>IC</b> aparece antes de la extensión y debe conservarse. Las coordenadas X/Y varían para cada cierre.'),
   ('GeoTIFF y capas', 'QGIS conserva el último recorte P₀ y el último Pd-T fuera de <b>CAUMAX_CAPAS</b>. Puedes exportarlos y personalizar su rampa de color.'),
   ('Buffer de los recortes', 'En IC-5.2 y SNCZI, los recortes del MDT de <b>500 × 500 m</b> incluyen una franja de <b>1.000 m</b>, con la casilla <b>Buffer</b> desmarcada por defecto. Con los MDT de <b>25 × 25 m</b> y <b>5 × 5 m</b>, la franja es de <b>500 m</b> y la casilla aparece marcada. La casilla solo controla la visibilidad en QGIS. El GeoTIFF exportado conserva la franja completa y las medias se calculan dentro de la divisoria.'),
   ('Selección en el mapa', 'En IC-5.2 y SNCZI, el editor puede quedar abierto mientras utilizas el mapa. Pulsa <b>Seleccionar en mapa</b> y haz clic en una celda, usa <b>Ctrl+clic</b> para añadirla o quitarla, o arrastra para seleccionar un rectángulo. La selección se refleja en el mapa y en la tabla.'),
   ('Edición de valores', 'Haz clic derecho sobre la selección o doble clic en una celda válida para editarla. Puedes asignar un valor, sumar, multiplicar o aplicar porcentajes. La media y los percentiles 10, 50 y 90 usan las celdas válidas dentro de la divisoria que quedan fuera de la selección. <b>Guardar copia y recalcular</b> crea un GeoTIFF separado. Al reabrir una consulta guardada, se recuperan las copias editadas.'),
   ('Gráficos de precipitación', '<b>Pd vs. T</b> y <b>T vs. Pd</b> se muestran en una fila y adaptan sus dimensiones y el texto al ancho del diálogo. El intervalo sigue siendo <b>T = 2 a 500 años</b>. La precipitación media se presenta con <b>dos decimales y coma decimal</b>.'),
 ]),
 ('Guardar cierres, divisorias y aplicaciones', [
   ('Guardar Cierre', 'Exporta el cierre calculado con su CRS, geometría y nombre propuesto. Ejemplo: <b>IC-5.2 Método Racional_Cierre_CursoPrincipal_X347325_Y4682200.shp</b>. El nombre y el directorio de destino pueden modificarse manualmente en el diálogo.'),
   ('Guardar Divisoria', 'Exporta la divisoria del cálculo a formato SHP, con sus archivos auxiliares de Shapefile y, cuando se genera, estilo QML. Las exportaciones se guardan en disco y <b>no añaden capas adicionales automáticamente al mapa</b>.'),
   ('Guardar Aplicación', 'En el diálogo de cuenca del Método Racional el botón sustituye a <b>Guardar Consulta</b>. Propone <b>C:\\HidroCAUMAX\\IC-5.2 Aplicaciones</b> y un nombre según el cierre: <b>IC-5.2 Método Racional_X347325_Y4682200.json</b>.'),
   ('Guardar consulta SNCZI', 'El diálogo de análisis de cuenca asociado a caudales máximos conserva su propio botón y carpeta <b>ConsultaMapasMaximos</b>. Los datos de ambos procesos siguen separados y no se renombran de forma indiscriminada. En la cuenca IC-5.2, <b>Abrir Aplicación</b> permite recuperar aplicaciones del mismo método.'),
   ('Antes de guardar', 'Verifica coordenadas, resolución, caudales, mapa capturado, geometría y estado de los recortes. Un proyecto incompleto no debe anunciarse como completamente guardado.'),
 ]),
 ('Abrir proyecto: identificación automática', [
   ('Una sola entrada', 'El botón <b>Abrir proyecto</b> de la barra superior permite elegir JSON desde ambas carpetas de C:\\HidroCAUMAX sin obligar a cambiar de herramienta previamente.'),
   ('Identificación por contenido', 'El tipo se determina leyendo y validando el campo interno <b>query.source_kind</b>, nunca por el nombre del archivo ni solamente por su carpeta. <b>caumax_raster</b> identifica SNCZI; <b>rational</b> identifica Método Racional. Los JSON históricos sin source_kind se interpretan con las reglas de compatibilidad documentadas, no a ciegas.'),
   ('Restauración', 'Según el tipo, se abre el diálogo oficial <b>consulta de capas de caudales máximos (SNCZI)</b> o <b>Método Racional IC-5.2</b>, junto a la ventana HidroCAUMAX que recupera el análisis completo y sus estados válidos. Los campos nativos recuperados se muestran como <b>instantánea histórica</b>: no se reconstruye el objeto original de cálculo CAUMAX ni se recalculan rásteres en silencio. Para generar un cálculo o informe nativo nuevo, hay que ejecutarlo expresamente.'),
   ('Seguridad y trazabilidad', 'Un JSON inválido, con campos duplicados, corrupto, demasiado grande o sin integridad suficiente produce un error comprensible y no modifica la sesión vigente. El lector conserva la validación del formato y no carga ni ejecuta contenido externo.'),
   ('Compatibilidad', 'Los archivos históricos <b>.caumax.json</b> siguen siendo aceptados. La apertura de paquetes de cuenca completa <b>.hidrocuenca</b>, ya disponible en versiones anteriores, debe conservarse como funcionalidad separada.'),
 ]),
 ('Informes, control de calidad y reproducibilidad', [
   ('Informe PDF', '<b>Informe (PDF)</b> recoge datos de la cuenca, gráficos, cartografía, indicadores e interpretaciones disponibles. Antes de compartirlo se debe comprobar el nombre del punto de cierre, periodo, unidades, resolución activa y procedencia de los datos.'),
   ('Estadística y figuras', 'La morfología e hipsometría se calculan sobre la superficie válida. La referencia de cada indicador, su unidad y su interpretación deben ser coherentes entre tabla, exportación JSON y PDF.'),
   ('Rasters y validación', 'No se debe afirmar que un D8 es correcto solo porque existe un TIFF. Debe validarse su resolución, extensión, georreferenciación, códigos ESRI y coherencia con el MDT y el punto de cierre.'),
   ('Reapertura de resultados', 'Un proyecto reabierto recupera los cálculos guardados. No debe fingirse que un archivo temporal antiguo sigue disponible; los recursos permanentes se identifican y los faltantes se comunican sin sobreescribir resultados.'),
   ('Criterio de publicación', 'Una revisión solo se publica después de ejecutar pruebas de regresión, comprobar el manual y sus miniaturas, y verificar la interacción real con CAUMAX y QGIS sobre Windows.'),
 ]),
 ('Actualizar, limpiar y resolver incidencias', [
   ('Actualizar', 'El botón <b>Actualizar</b> busca una publicación compatible, descarga los archivos, verifica integridad SHA-256 e inventario y permite instalar la versión. Una mera descarga o una actualización parcial no se deben comunicar como instalación correcta.'),
   ('Limpieza de mapa', 'El botón de la barra y los botones rojos de los diálogos ejecutan la <b>misma limpieza directa</b>, sin confirmación. Se retiran capas y se eliminan del disco los productos generados, copias y cachés. El borrado no se puede deshacer. Se protegen los datos originales de CAUMAX, el P₀ de referencia y las capas ajenas. Los archivos bloqueados se registran sin abrir cuadros modales.'),
   ('Resolución de fallos', 'Si un MDT 5 m no genera productos, revisa cobertura, descargas, cierre, CRS y TauDEM. Si faltan direcciones, comprueba que la exportación ESRI D8 ha terminado. Si no aparece una capa WMS, comprueba red, zona, escala y visibilidad.'),
   ('Al comunicar un error', 'Indica la versión técnica, versión QGIS y CAUMAX, X/Y y CRS, resolución, carpeta, acción ejecutada y texto exacto del error. Si es un fallo de D8, añade el umbral, cobertura y momento de cancelación o exportación.'),
   ('Ayuda sin conexión', 'El icono <b>Ayuda</b> abre el visor interno de páginas. <b>Abrir PDF</b> utiliza el lector del equipo. Las páginas previas y el PDF tienen que pertenecer a la misma generación y comprobarse por SHA-256.'),
 ]),
 ('Rampas de P₀ y Pd-T', [
   ('Interpretación', 'Todas las rampas recorren valores de menor a mayor, de izquierda a derecha, en <b>milímetros</b>. Un P₀ bajo representa un menor umbral para iniciar escorrentía. Los colores no constituyen categorías de peligrosidad. P₀ utiliza contraste entre los percentiles 2 y 98, conservando los extremos reales; Pd-T utiliza una escala continua entre el mínimo y el máximo reales.'),
   ('Controles de representación', '<b>Rampa P₀</b> y <b>Rampa Pd</b> ofrecen siete opciones de 129 tonos cada una. La opacidad inicial es del <b>84 % para P₀</b> y del <b>90 % para Pd-T</b>. Elige <b>Escala fija</b> para usar los mismos límites en el mapa y el informe. <b>Escala automática</b> recupera los límites calculados del recorte.'),
 ]),
]

def para(txt, style='body'):
    return Paragraph(txt.replace('P₀', 'P<sub>0</sub>'), styles[style])

def make_table(rows):
    body=[[para(escape(str(a)),'table'),para(escape(str(b)),'table')] for a,b in [('Control','Función / destino'), *rows]]
    obj=Table(body,colWidths=[145,347],hAlign='LEFT')
    obj.setStyle(TableStyle([
       ('VALIGN',(0,0),(-1,-1),'TOP'),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#DBEEF5')),
       ('LINEBELOW',(0,0),(-1,-1),0.4,colors.HexColor('#D6E4E9')),
       ('BOTTOMPADDING',(0,0),(-1,-1),5),('TOPPADDING',(0,0),(-1,-1),5),
       ('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6)]))
    return obj


def read_ramp_catalog():
    """Read literal palette definitions without requiring a QGIS runtime."""
    source = ROOT / 'src' / 'caumax_consulta' / 'po_style.py'
    wanted = {'PO_RAMP_OPTIONS', 'PD_RAMP_OPTIONS'}
    catalogs = {}
    for node in ast.parse(source.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    catalogs[target.id] = ast.literal_eval(node.value)
    if set(catalogs) != wanted:
        raise ValueError('Faltan los catálogos de rampas P₀ y Pd-T del código.')
    return catalogs['PO_RAMP_OPTIONS'], catalogs['PD_RAMP_OPTIONS']


class RampCatalog(Flowable):
    """Show the exact source palettes with full, wrapped menu captions."""
    def __init__(self):
        super().__init__()
        self.catalogs = read_ramp_catalog()
        if len(self.catalogs[0]) != len(self.catalogs[1]):
            raise ValueError('Los catálogos de rampas deben tener el mismo tamaño.')
        self.width = 492
        self.height = 32 + 54 * len(self.catalogs[0])

    def draw(self):
        canvas = self.canv
        for col, (title, options) in enumerate(zip(
                ('Umbral de escorrentía P0 (mm)', 'Precipitación Pd-T (mm)'),
                self.catalogs)):
            x = col * 252
            canvas.setFont('HCMbold', 9)
            canvas.setFillColor(NAVY)
            canvas.drawString(x, self.height - 12, title)
            for row, (_key, caption, palette) in enumerate(options):
                top = self.height - 28 - row * 54
                label = para(escape(caption), 'table')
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

TITLE_NAMES = ['Portada'] + [name for name,_,*rest in CHAPTERS]
story=[]
story.extend([Spacer(1,82),para('HidroCAUMAX v.1.0','title'),
    para('Manual integral de usuario','h1'),Spacer(1,18),
    para('Revisión 1.0.51 · 2 de diciembre de 2026','h2'),
    para('Consulta de caudales máximos SNCZI, Método Racional IC-5.2, mejora de resolución MDT, análisis de cuencas, representación cartográfica, exportaciones y gestión de proyectos.'),
    Spacer(1,36),
    para('El manual acompaña a HidroCAUMAX 1.0.51. Para ejecutar nuevos cálculos en el diálogo nativo se necesitan CAUMAX 3.0 y sus capas configuradas.','small'),
    para('Capítulos','h2')])
for i,t in enumerate(TITLE_NAMES[1:],1):
    story.append(para(f'{i:02d}. {escape(t)}','small'))
for num,(name, entries,*tables) in enumerate(CHAPTERS,1):
    story.append(PageBreak())
    story.append(para(f'{num:02d} / {escape(name)}','h1'))
    if name == 'Rampas de P₀ y Pd-T':
        story.append(RampCatalog())
        story.append(Spacer(1, 8))
    for key,body in entries:
        story.append(para(escape(key),'h2'))
        if body: story.append(para(body))
        if body is None and tables:
            story.append(make_table(tables[0]))
            story.append(Spacer(1,5))

def footer(canvas,doc):
    canvas.saveState()
    canvas.setStrokeColor(BLUE); canvas.setLineWidth(0.7)
    canvas.line(48,807,547,807)
    canvas.setFillColor(NAVY); canvas.setFont('HCM',7.9)
    canvas.drawString(48,817,'HidroCAUMAX v.1.0  |  Manual integral de usuario')
    canvas.drawString(48,29,'Revisión 1.0.51 · 02/12/2026')
    canvas.drawRightString(547,29,f'Página {doc.page}')
    canvas.restoreState()

PDF = OUT/'Manual_HidroCAUMAX_v1.0.pdf'
SimpleDocTemplate(str(PDF),pagesize=A4,leftMargin=50,rightMargin=50,topMargin=55,bottomMargin=50,
    title='HidroCAUMAX v.1.0 | Manual integral de usuario | 1.0.51',
    author='HidroCAUMAX',invariant=1).build(story,onFirstPage=footer,onLaterPages=footer)
rendered=pypdfium2.PdfDocument(str(PDF))
expected=len(TITLE_NAMES)
if len(rendered)!=expected:
    raise SystemExit(f'ERROR: {len(rendered)} páginas frente a {expected} capítulos. Se requiere ajustar maquetación.')
# Elimina miniaturas de ediciones anteriores (por ejemplo page-17.png).
for stale in OUT.glob('page-*.png'):
    stale.unlink()
for i in range(len(rendered)):
    rendered[i].render(scale=1.5).to_pil().save(OUT/f'page-{i+1:02d}.png',optimize=True)
manifest={'titles':TITLE_NAMES,'pdf_sha256':hashlib.sha256(PDF.read_bytes()).hexdigest()}
(OUT/'pages.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
print(f'Manual creado: {PDF} / {len(rendered)} páginas / {PDF.stat().st_size} bytes / hash {manifest["pdf_sha256"]}')
