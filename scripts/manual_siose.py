"""Anejo de equivalencias hidrológicas del manual de HidroCAUMAX."""
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Flowable, Paragraph

from siose_rows import rows, alternatives


NAVY = colors.HexColor('#123A54')
BLUE = colors.HexColor('#006F9B')
TEAL = colors.HexColor('#006865')
STATE_COLORS = {'Coincidente': '#006865', 'Provisional': '#8B5400', 'Revisión': '#A23426'}


def paragraph(text, size=9, leading=12):
    style = ParagraphStyle('siose', fontName='HCM', fontSize=size, leading=leading, textColor=NAVY)
    return Paragraph(text.replace('P₀', 'P<sub rise="2">0</sub>'), style)


class Equivalences(Flowable):
    """Fit the two slope bands on a single page without splitting any profile."""
    width, height = 482, 660

    def __init__(self, data, intro, note, alternate):
        super().__init__()
        self.width, self.height = 482, 660
        self.intro = paragraph(intro, 10.1, 13.7)
        self.note = paragraph(note, 9.4, 12.6)
        self.data = data
        self.alternate = alternate

    def cells(self, item, size):
        if self.alternate:
            left = ', '.join(item['codes'])
        else:
            status = item['status']
            left = (f"<b>{item['code']}</b>  {escape(item['name'])}<br/>"
                    f'<font size="7.5" color="{STATE_COLORS[status]}">{status}</font>')
        label = f"<b>{item['clc']}</b>  {escape(item['label'])}".replace(' · ', '&#160;·&#160;')
        return [paragraph(value, size, size + 1.75) for value in (left, label)]

    def draw(self):
        canvas, width = self.canv, self.width
        split = 86 if self.alternate else 127
        values_x = 290
        col_width = (width - values_x) / 8
        _, intro_h = self.intro.wrap(width, self.height)
        _, note_h = self.note.wrap(width - 22, self.height)
        self.intro.drawOn(canvas, 0, self.height - intro_h)
        y = self.height - intro_h - 12
        for x, w, shade in [(0, values_x, NAVY), (values_x, 96, BLUE), (values_x+96, 96, TEAL)]:
            canvas.setFillColor(shade)
            canvas.rect(x, y-35, w, 35, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont('HCMbold', 8.6)
        canvas.drawString(5, y-20, 'SIOSE AR · WFS')
        canvas.drawString(split+5, y-20, 'Perfil CLC alternativo' if self.alternate else 'Perfil CLC inicial')
        for x, band in [(values_x, '< 3 %'), (values_x+96, '≥ 3 %')]:
            canvas.drawCentredString(x+48, y-12, 'Pendiente ' + band)
            for i, group in enumerate('ABCD'):
                canvas.drawCentredString(x + (i+.5)*col_width, y-27, group)
        y -= 35
        room = y - note_h - 31
        widths = (split-10, values_x-split-10)
        for size in (9.1, 8.8, 8.5, 8.2, 7.9, 7.6):
            pairs = [self.cells(item, size) for item in self.data]
            heights = [max(cell.wrap(w, room)[1] for cell, w in zip(pair, widths)) for pair in pairs]
            pad = (room - sum(heights)) / len(self.data)
            if pad >= 3.8:
                break
        else:
            raise ValueError(f'La tabla SIOSE no cabe en la página {self.data[0]}')
        for i, (item, pair, h) in enumerate(zip(self.data, pairs, heights)):
            h += pad
            if i % 2 == 0:
                for x, w, shade in [(0, values_x, '#F1F6F9'), (values_x, 96, '#E2F2FA'),
                                     (values_x+96, 96, '#E3F4EF')]:
                    canvas.setFillColor(colors.HexColor(shade))
                    canvas.rect(x, y-h, w, h, fill=1, stroke=0)
            for x, cell in zip((5, split+5), pair):
                cell.drawOn(canvas, x, y-(h+cell.height)/2)
            canvas.setFont('HCMbold', 9)
            for j, value in enumerate(item['low'] + item['high']):
                canvas.setFillColor(BLUE if j < 4 else TEAL)
                canvas.drawCentredString(values_x + (j+.5)*col_width, y-h/2-3, value)
            y -= h
            canvas.setLineWidth(.3)
            canvas.setStrokeColor(colors.HexColor('#CBDBE0'))
            canvas.line(0, y, width, y)
        canvas.setFillColor(colors.HexColor('#EFF6F9'))
        canvas.rect(0, 0, width, note_h+18, fill=1, stroke=0)
        canvas.setFillColor(BLUE)
        canvas.rect(0, 0, 2.5, note_h+18, fill=1, stroke=0)
        self.note.drawOn(canvas, 11, 9)


def pages():
    initial = rows()
    other = alternatives()
    chapters = []
    def add(title, selected, intro, note, alternate=False):
        chapters.append(('Anejo · '+title, [Equivalences(selected, intro, note, alternate)]))

    add('SIOSE a CLC · zonas artificiales', initial[:15],
        '<b>Umbral básico P₀ en mm.</b> Busca el código SIOSE AR 2017 del servicio WFS, identifica '
        'el perfil CORINE Land Cover (CLC) y cruza la pendiente local con el grupo hidrológico del suelo '
        'A, B, C o D. Una pendiente del 3 % pertenece a la banda verde.',
        '<b>Cómo leer el anejo.</b> De las 46 clases WFS, 15 tienen umbrales coincidentes entre opciones, '
        '29 tienen una propuesta provisional y 2 requieren elegir un perfil. Comprueba la cubierta y el uso '
        'en <b>Ajustar uso</b>. Las ocho tablas recogen 204 combinaciones de clase y perfil, con los valores '
        'de la tabla 2 del anejo II de la guía del SNCZI.')
    add('SIOSE a CLC · cultivos', initial[15:26],
        '<b>P₀ en mm por grupo de suelo.</b> El código CLC puede tener varias filas según el tipo de cultivo '
        'y el laboreo. R indica laboreo en la línea de máxima pendiente y N, según las curvas de nivel. '
        'Esta distinción se aplica desde el 3 % de pendiente.',
        '<b>Ejemplo.</b> La clase 210 con cereales de secano, laboreo R y suelo del grupo C tiene un umbral '
        'de 14 mm si la pendiente es del 2 % y de 10 mm si es del 3 %. En un invernadero (220) comprueba '
        'la cubierta, la fracción de suelo y el drenaje antes de seleccionar una alternativa. La raya indica '
        'que falta elegir el perfil. El cero es un valor de P₀ válido.')
    add('SIOSE a CLC · medio natural y agua', initial[26:],
        '<b>P₀ en mm por grupo de suelo.</b> Verifica el tipo y la densidad de la vegetación. '
        'En medios acuáticos distingue las láminas de agua de sus orillas y del terreno encharcable.',
        '<b>Incendios.</b> La clase 353 requiere revisar la fecha, la cubierta actual y la recuperación '
        'del terreno. Documenta la elección del perfil. Las equivalencias del WFS se aplican al catálogo '
        'armonizado CODIIGE. Los códigos de la cartografía SIOSE nativa se interpretan con sus propios atributos.')
    groups = [
        (0, 20, 'Usos urbanos y tierras de labor',
         'Para el cultivo herbáceo 210, justifica toda alternativa al perfil inicial. Contrasta el riego '
         'efectivo de la campaña con los datos de parcela. La declaración de regadío por sí sola resulta '
         'insuficiente. Distingue el barbecho en rotación del abandono y comprueba el sentido del laboreo.'),
        (20, 39, 'Regadío y cultivos permanentes',
         'En 231 y 232, añade una nota que justifique cualquier cambio. Para el frutal no cítrico 232, '
         'elige 22220 si consta el regadío pero desconoces el subtipo. Para 22222 o 22223 identifica la '
         'especie. Reserva 31100 para algarrobos con estructura forestal espesa acreditada.'),
        (39, 55, 'Mosaicos agrícolas y dehesas',
         'En los mosaicos con cultivos de secano y regadío, comprueba la composición, el reparto '
         'de superficies y el sentido de laboreo antes de elegir una variante.'),
        (55, 76, 'Bosques, pastizales y matorral',
         'La altura, la fracción de cabida cubierta, el sotobosque y la fase de regeneración permiten '
         'distinguir perfiles con valores hidrológicos diferentes para un mismo uso.'),
        (76, len(other), 'Vegetación, roquedo y agua',
         'Comprueba la cubierta real en las zonas quemadas y el tipo de cuerpo de agua en las '
         'superficies inundadas. Conserva la fuente y la fecha de las evidencias utilizadas.'),
    ]
    for start, stop, name, note in groups:
        add(name, other[start:stop],
            '<b>Alternativas de P₀ en mm.</b> La primera columna indica las clases WFS para las que se '
            'puede seleccionar cada variante de CLC. Justifica el cambio con datos de la cuenca.',
            '<b>Criterio de selección.</b> '+note, True)
    return chapters
