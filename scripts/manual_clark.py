"""Guía de Hidrograma ModClark. Las capturas proceden de una cuenca sintética de 1 km²."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, Paragraph, Spacer, Table, TableStyle


_NAVY = '#123A54'
_BLUE = '#006F9B'
_GREY = '#556A7A'
_WIDTH = 482
_ASSETS = Path(__file__).parent / 'manual_assets'


def _text(text, size=11, leading=17, color=_NAVY, font='HCM', align=0):
    style = ParagraphStyle('clark', fontName=font, fontSize=size, leading=leading,
                           textColor=colors.HexColor(color), alignment=align)
    return Paragraph(text.replace('₀', '<sub rise="2">0</sub>').replace('ᵢ', '<sub rise="2">i</sub>'), style)


def _heading(text):
    return _text(text, 12, 17, _BLUE, 'HCMbold')


def _shot(key):
    image = Image(str(_ASSETS / ('clark_' + key + '.png')))
    image.drawHeight = _WIDTH * image.imageHeight / image.imageWidth
    image.drawWidth = _WIDTH
    return image


def _table(widths, rows, numeric=False):
    cells = [[_text(value, 10, 14, '#FFFFFF' if i == 0 else _NAVY,
                    'HCMbold' if i == 0 else 'HCM', 2 if numeric and j else 0)
              for j, value in enumerate(row)] for i, row in enumerate(rows)]
    return Table(cells, colWidths=widths, hAlign='LEFT', style=TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor(_NAVY)),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.HexColor('#EAF5F9'), colors.white]),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LINEBELOW', (0, -1), (-1, -1), .6, colors.HexColor('#8FBACA')),
    ]))


def _page(title, *items):
    flow = []
    for pos, item in enumerate(items):
        if pos:
            flow.append(Spacer(1, 9))
        flow.append(_text(item) if isinstance(item, str) else item)
    return title, flow


def pages():
    """Return one page per task for the manual generator."""
    return [
        _page('Configurar Clark y ModClark',
            'Pulsa «Hidrograma ModClark» y elige una cuenca o abre un proyecto. Si cambiaste '
            'la cuenca o el aguacero, pulsa «Actualizar». Comprueba el MDT y el origen del P₀.',
            _table([121, 121, 120, 120], [
                ('Tc = 1 h', 'C = 0,213', 'K = 0,213 h', 'P₀-II = 25 mm'),
                ('Fecha de inicio<br/>20/12/2026', 'Fecha final<br/>20/12/2026', 'N.º de intervalos<br/>5', 'Duración<br/>12 min'),
                ('Hora de inicio<br/>00:00', 'Hora final<br/>01:00', 'N.º de isocronas<br/>5', 'Duración total<br/>1 h'),
                ('Paso de cálculo<br/>1 min', 'Recesión<br/>Tc + n · K', 'Valor de n<br/>5', 'Fin de simulación<br/>03:04'),
            ]),
            _heading('Elige la humedad antecedente'),
            'Un episodio nuevo parte de «Normal Po-II», incluso tras una reclasificación de incendio. '
            'Al abrir un episodio guardado se recupera su condición. Para simular suelo húmedo, '
            'elige «Húmedo Po-III». El recuadro derecho muestra la media ajustada.',
            _table([118, 102, 126, 136], [
                ('Condición', 'Factor', 'Si P₀-II = 25 mm', 'Si P₀-II = 34,12 mm'),
                ('Seco Po-I', '2,4191', '60,48 mm', '82,54 mm'),
                ('Normal Po-II', '1', '25,00 mm', '34,12 mm'),
                ('Húmedo Po-III', '0,4417', '11,04 mm', '15,07 mm'),
            ], numeric=True),
            'Clark (discreto) aplica esa media a toda la cuenca. Si editas «Umbral P₀-II», '
            'el nuevo valor de partida afecta únicamente al cálculo de Clark.',
            'ModClark (distribuido) multiplica el P₀ original de cada celda por el factor elegido. '
            'Puedes cambiar de condición sin acumular ajustes ni alterar el ráster. La trayectoria D8 '
            'hasta el cierre determina el tiempo de viaje tᵢ y el almacenamiento Kᵢ = C · tᵢ.',
            _heading('Ajusta el almacenamiento y la duración'),
            'Revisa Tc en horas y calibra C, inicialmente 0,213. En Clark, K = C · Tc y Δt ≤ 2K '
            'en las mismas unidades. Junto a las fechas indica el número y la duración de los '
            'intervalos de lluvia. En la fila de las horas ajusta el número de isocronas. '
            'La recesión automática añade Tc + n · K al fin de la lluvia. Con los datos de '
            'la tabla y un paso de 1 min, la simulación termina a las 03:04.'),

        _page('Introducir el pluviograma',
            '«Sintético · bloques alternos» utiliza el aguacero generado en la cuenca. '
            'Si aún no está disponible, calcúlalo en «Aguacero Bloques» y pulsa «Actualizar». '
            'Para introducir un episodio observado, elige «Entrada manual · copiar/pegar».',
            _heading('Ejemplo de una hora de lluvia'),
            '1. Fija el inicio a las 00:00 y el final a la 01:00 del mismo día. En la fila de las fechas, '
            'escribe 5 en «N.º de intervalos» o 12 en «Duración (min)». El otro campo se ajusta al '
            'confirmar. Si el periodo no es múltiplo de la duración, el último intervalo se acorta.',
            '2. Selecciona la primera celda de precipitación y pega con Ctrl+V una columna '
            'con los valores 5, 10, 15, 8 y 5 mm. Escribe 0 en los intervalos secos. '
            'La fila 0 marca el inicio del episodio y no admite lluvia.',
            _table([135, 117, 118, 112], [
                ('Intervalo', 'Lluvia (mm)', 'Acumulada (mm)', 'Intensidad (mm/h)'),
                ('00:00 a 00:12', '5', '5', '25'),
                ('00:12 a 00:24', '10', '15', '50'),
                ('00:24 a 00:36', '15', '30', '75'),
                ('00:36 a 00:48', '8', '38', '40'),
                ('00:48 a 01:00', '5', '43', '25'),
            ], numeric=True),
            '3. La línea de resumen indica cinco intervalos, 43 mm totales en una hora y una intensidad '
            'máxima de 75 mm/h. Para ver también la curva de lluvia acumulada, marca «Pluviograma '
            'acumulado» arriba a la derecha del gráfico.',
            'También puedes pegar dos columnas con fecha y hora de fin en orden creciente y lluvia '
            'en mm. La tabla redondea al minuto y el cálculo conserva los tiempos originales.',
            _heading('Guarda y recupera la lluvia sin calcular el hidrograma'),
            'Pulsa «Guardar pluviograma» (nube con disquete) y elige nombre y carpeta para el XLS. '
            'Se guardan los intervalos del episodio sintético o manual, incluso si ves la curva acumulada.',
            'Pulsa «Abrir pluviograma» (nube con carpeta) y selecciona el XLS de dos columnas. '
            'Las fechas y los milímetros vuelven a la tabla en modo manual. Puedes editarlos sin '
            'modificar el aguacero sintético de la cuenca. Comprueba el total y pulsa «Calcular».'),

        _page('Interpretar el hidrograma',
            'Pulsa «Calcular» para obtener la precipitación, la escorrentía y el caudal punta (Qp). '
            '«Recálculo automático» viene marcado y actualiza las curvas tras el primer cálculo si cambias '
            'los datos. Al abrir un episodio se recupera la preferencia guardada.',
            _shot('hidrogramas'),
            _heading('Ejemplo con una cuenca sintética de 1 km²'),
            _table([162, 122, 103, 95], [
                ('Modelo', 'Escorrentía (mm)', 'Qp (m³/s)', 'Hora punta'),
                ('Clark (discreto)', '2,27', '0,73', '01:27'),
                ('ModClark (distribuido)', '4,63', '1,47', '01:27'),
            ], numeric=True),
            'Lee las tres franjas de arriba abajo. La lluvia y la escorrentía se expresan en mm por '
            'paso de cálculo y usan escalas independientes. Compara los valores de sus ejes, no la altura '
            'de las barras. La curva inferior muestra el caudal en el cierre, sin caudal base.',
            'ModClark indica en km² y en porcentaje la superficie que genera escorrentía al menos una vez '
            'durante el episodio. Una celda puede aportar aunque la lluvia no alcance el P₀ medio de la cuenca.',
            _heading('Cómo leer la hora de cada caudal'),
            'Pasa el ratón o pulsa sobre la gráfica para consultar el intervalo. En «Series '
            'temporales» la primera fila representa el origen con Q = 0. La siguiente lleva la '
            'misma hora y contiene el caudal medio del primer intervalo, que puede ser positivo. '
            'Cada caudal se asigna al inicio de su intervalo.',
            'El control «Eje temporal · intervalo» cambia las marcas secundarias. Las horas '
            'completas y el cambio de día siguen visibles. Ajusta el paso en «Intervalo de cómputo '
            '(Δt)». Su valor inicial es 1 min, independiente de la duración de los bloques de lluvia.'),

        _page('Escorrentía, balance y tiempo–área',
            _heading('Por qué dos modelos con el mismo P₀ medio dan caudales distintos'),
            'Para una lluvia acumulada P, la escorrentía acumulada E es cero mientras P ≤ P₀. '
            'Al superar el umbral, E = (P − P₀)² / (P + 4P₀). La diferencia entre dos valores '
            'sucesivos de E da la escorrentía del intervalo. Todas las láminas se expresan en mm.',
            'En el ejemplo, la cuenca tiene 100 celdas de 100 × 100 m. En condición normal, '
            'el P₀ medio es 25 mm. La tabla muestra la respuesta de cada zona a los 43 mm de lluvia.',
            _table([200, 136, 146], [
                ('Superficie considerada', 'P₀ (mm)', 'E acumulada (mm)'),
                ('25 % de la cuenca', '10', '13,12'),
                ('25 % de la cuenca', '20', '4,30'),
                ('25 % de la cuenca', '30', '1,04'),
                ('25 % de la cuenca', '40', '0,04'),
                ('Clark, umbral uniforme', '25', '2,27'),
                ('ModClark, media por área', '25 de media', '4,63'),
            ], numeric=True),
            'Clark aplica la fórmula al umbral medio. ModClark calcula E celda por celda y '
            'pondera por superficie antes de presentar la media. La diferencia se debe a la '
            'relación no lineal entre P₀ y E. El traslado y el almacenamiento también influyen en Qp.',
            _heading('Comprueba el balance en «Resumen»'),
            'Compara el volumen generado con la suma del volumen de salida, el almacenado y '
            'el que sigue en tránsito. En el ejemplo, ModClark genera 4 625,61 m³. Por el cierre '
            'salen 4 624,74 m³ y todavía quedan 0,87 m³ almacenados al final del cálculo. '
            'Si aparece el aviso de recesión incompleta, amplía el '
            'tiempo de simulación y vuelve a calcular.',
            _heading('Consulta las zonas que aportan al cierre'),
            'En «Tiempo–área», elige área acumulada o área por intervalo. «Cargar isocronas '
            'en QGIS» representa las zonas orientativas de Clark. «Tiempo de viaje D8 en QGIS» '
            'carga los tiempos de ModClark. Con ambos modelos se habilitan los dos botones. '
            'El número inicial de isocronas coincide con el de intervalos de lluvia.'),

        _page('Animar ModClark en QGIS',
            'Calcula «ModClark (distribuido)» y abre «Animación QGIS». Elige una variable y '
            'pulsa «Mostrar en QGIS». El hidrograma se sitúa junto al punto de cierre y el '
            'pluviograma, sobre la cuenca. Mueve el deslizador para revisar cualquier intervalo.',
            _shot('animacion'),
            'La escorrentía se representa en rojo y la infiltración en verde. Puedes ver cada '
            'paso o el acumulado. Aquí la infiltración incluye todas las pérdidas del modelo, '
            'incluidas las abstracciones iniciales.',
            _shot('cierre'),
            _text('Fotograma del ejemplo a la 01:27. La lluvia ha cesado y las aportaciones suman '
                  '1,47 m³/s en el cierre. El azul más oscuro marca el mayor aporte por celda de ese '
                  'intervalo. La escala cambia en cada fotograma.', 10, 14, _GREY),
            'Pulsa «Reproducir» para avanzar un intervalo cada 500 ms. Pulsa de nuevo para '
            'pausar o reanudar. «Inicio» vuelve al primer cuadro y «Bucle» repite el episodio. '
            '«Grabar MP4» guarda un ciclo con la velocidad y el avance elegidos.'),

        _page('Guardar, exportar y comparar',
            'Para conservar la cuenca y el episodio juntos, pulsa «Guardar» en la barra superior. '
            'Elige un archivo .hidrocuenca y confirma si deseas sustituir uno existente.',
            _table([142, 340], [
                ('Control', 'Contenido y uso'),
                ('Guardar', 'Un único .hidrocuenca conserva la consulta, las fechas, el pluviograma, '
                 'los modelos, la humedad, el P₀ original y ajustado y los resultados. También admite borradores.'),
                ('Abrir', 'Elige el .hidrocuenca en Clark y ModClark. Se recuperan la malla, los datos editables '
                 'y los hidrogramas sin recalcular. También puedes abrir cuencas anteriores y ZIP de episodios editables.'),
                ('Exportar ZIP', 'El botón inferior permite obtener por separado tablas CSV y capas SIG. '
                 'Esta exportación es opcional.'),
                ('Guardar pluviograma y Abrir pluviograma', 'Utilizan un XLS de una hoja con «Fecha y hora» '
                 'y «Precipitación (mm)». La fila inicial deja la lluvia en blanco. Los intervalos secos conservan el cero.'),
                ('Exportar XLS en Hidrogramas', 'Pide carpeta y nombre para un libro de Excel 97–2003 '
                 'con tres hojas. Para la conversión se necesita Excel o LibreOffice.'),
            ]),
            _heading('Las tres hojas de «Exportar XLS»'),
            '1. Pluviograma. Reúne los intervalos originales de lluvia, la precipitación '
            'acumulada y la intensidad. En el ejemplo hay cinco intervalos de 12 minutos.',
            '2. Escorrentía. Presenta la lluvia por paso de cálculo, el umbral, la escorrentía '
            'y las pérdidas. Clark utiliza el umbral uniforme. En ModClark, el umbral medio '
            'es informativo. La hoja recoge la media de la escorrentía de las celdas, '
            'ponderada por superficie.',
            '3. Hidrogramas. Muestra el origen, los caudales de cada intervalo y el volumen '
            'acumulado. En el ejemplo, los 184 pasos de un minuto incluyen la recesión.',
            'Cada gráfico está vinculado a su tabla. Si editas los datos, el gráfico se actualiza. '
            'Para obtener nuevos caudales con otro aguacero, vuelve a calcular en HidroCAUMAX.',
            _heading('Compara dos simulaciones'),
            'Usa «Exportar ZIP» en cada cálculo y extrae los dos «hidrogramas.csv» en carpetas '
            'distintas. En «Comparar hidrogramas» carga los archivos 1 y 2 y elige el modelo. '
            'Las curvas se alinean por horas desde el inicio de cada episodio, sin interpolar.'),
    ]
