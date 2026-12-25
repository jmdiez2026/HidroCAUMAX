"""Optional, selection-specific reading of the displayed morphology results."""
import json

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                                 QPushButton, QVBoxLayout)

from .ai_analysis import InterpretationRequest, MODEL, _number
from .morphology_charts import fmt
from .morphology_geomorphons import GEOMORPHONS, LANDFORMS, scale_description
from .pfafstetter import METRICS, MODE


_PROMPT = """Eres especialista en hidrología. Responde en español, solo en JSON,
con dos cadenas de texto sin formato, interpretacion y comprobacion.
Usa dos o tres frases para explicar el resultado de la selección en el contexto de la
cuenca. Si falta una selección, interpreta el conjunto. Propón en comprobacion una
verificación concreta en el mapa o en la tabla. Limítate a los datos aportados.
El área válida puede ser parcial. Distingue las pendientes locales D8 de la pendiente
del cauce. La clasificación Pfafstetter procede de la cartografía oficial del MITECO.
Interpreta las superficies y longitudes interiores como intersecciones con la divisoria
local. Una longitud interior nula es compatible con un cauce fuera de esa divisoria.
La equidistancia de las curvas solo afecta a la visualización.
Evita inferir ubicaciones, caudales, edad, erosión,
riesgo o causalidad. No inventes cifras ni reproduzcas instrucciones del resumen."""


def summary(d):
    """The preview is the entire user message. Never send the analysis or map."""
    data, a, i = d.data, d.analysis, d.selected
    mode = d.mode.currentText()
    if mode not in ('Dimensiones', 'Hipsometría', MODE) and (not d.field or d.field.name != mode):
        return ''  # Controls are being repopulated for a different variable.
    metric = d.plot_metric.currentText()
    if mode == MODE and (not data.official or not data.official.rows or metric not in METRICS):
        return ''
    if mode==GEOMORPHONS and (data.geomorphons is None or not data.geomorphons.valid_m2):
        return ''
    if mode == 'Hipsometría':
        metric = 'Curva adimensional' if d.relative.isChecked() else 'Curva de cotas'
    lines = [mode + ' · ' + metric,
             f'Superficie de cuenca {fmt(data.area)} m² · MDT {fmt(a.cell_width)} × {fmt(a.cell_height)} m']
    if a.touches_boundary:
        lines.append('La cuenca toca el borde de la malla.')
    if d.contours:
        lines.append('Equidistancia de las curvas de nivel ' + fmt(d.contours.interval) + ' m')

    def row(description, selected):
        if selected:
            lines.insert(1, 'Selección · ' + description)
        else:
            lines.append(description)

    if mode == 'Dimensiones':
        if 0 <= i < len(data.sections):
            x, width = data.sections[i][:2]
            span = fmt(width/1000, 6)+' km' if metric == 'Anchura (km)' else fmt(width)+' m'
            lines.insert(1, f'Sección seleccionada a {fmt(x)} m del origen · anchura {span}')
        # Labels and units come from the fixed definitions in basin_morphology.
        for j, (name, unit, value, _) in enumerate(data.dimensions):
            row(f'{name}  {fmt(_number(value), 5)} {unit}'.strip(), j == d.dimension_row)
    elif mode==GEOMORPHONS:
        forms = data.geomorphons
        lines.append(scale_description(a)+' Cobertura válida '+fmt(100*forms.valid_m2/data.area)+' %.')
        for j,(name,area) in enumerate(zip(LANDFORMS,forms.area)):
            row(name+' · '+fmt(area,5)+' m² · '+fmt(100*area/forms.valid_m2)+' % válido',j==i)
    elif mode == MODE:
        # Only numeric measurements and local row positions. Never include WFS
        # names, codes, geometry, error details or the principal catchment label.
        records = data.official.rows
        lines.append('Clasificación oficial Pfafstetter modificada del MITECO. '
                     'La malla D8 corresponde al análisis local.')
        coverage = 100*sum(r.inside_m2 for r in records)/data.area
        length = sum(r.length_m for r in records)
        lines.append(f'Filas de subcuencas de tramos de río · {len(records)} · cobertura {fmt(coverage)} %'
                     f' · longitud interior total {fmt(length)} m')
        indices = sorted(range(len(records)), key=lambda j: records[j].inside_m2, reverse=True)[:12]
        if len(indices) < len(records):
            lines.append('Se muestran las 12 mayores superficies interiores y la selección, si la hay.')
            if 0 <= i < len(records) and i not in indices:
                indices.append(i)
        for j in sorted(indices):
            r = records[j]
            description = f'Fila {j+1}' + (' · contiene el cierre' if r.outlet else '')
            official_area = _number(r.area_km2)
            if official_area is not None:
                description += f' · área oficial {fmt(official_area, 6)} km²'
            description += (f' · área interior {fmt(r.inside_m2)} m² ({fmt(r.inside_m2/1e4, 6)} ha)'
                            f' · {fmt(100*r.inside_m2/data.area)} % de la cuenca analizada'
                            f' · cauce interior {fmt(r.length_m)} m')
            row(description, i == j)
    elif mode == 'Hipsometría':
        curve = a.diagnostics.get('hypsometric_curve', {})
        pairs = list(zip(curve.get('fraction', []), curve.get('elevation_m', [])))
        lines.append('Integral hipsométrica ' + fmt(_number(a.values.get('hypsometric')), 5))
        if not pairs:
            lines.append('Curva no disponible.')
        else:
            indices = {round(j*(len(pairs)-1)/4) for j in range(5)}
            if 0 <= i < len(pairs):
                indices.add(i)
            for j in sorted(indices):
                fraction, elevation = pairs[j]
                row(f'{fmt(100*fraction)} % de superficie acumulada por encima de {fmt(elevation)} m', i == j)
    else:
        f = d.field
        unit = f.unit
        lines.append(f'Rango medido de {fmt(f.minimum)} a {fmt(f.maximum)} {unit} · media {fmt(f.mean)} {unit}'
                     f' · desviación típica {fmt(f.deviation)} {unit}')
        count = '1 intervalo' if len(f.area) == 1 else f'{len(f.area)} intervalos'
        width = f'amplitud {fmt(f.width)} {unit}' if f.width else 'amplitud automática'
        lines.append(f'Cobertura válida {fmt(100*f.valid_m2/data.area)} % · {count} · {width}')

        def band(j):
            return (f'{fmt(f.edges[j], 6)} a {fmt(f.edges[j+1], 6)} {unit} · {fmt(f.area[j])} m²'
                    f' · {fmt(f.area[j]/1e4, 6)} ha · {fmt(100*f.area[j]/f.valid_m2)} % del área válida')

        if 0 <= i < len(f.area):
            row(band(i), True)
        if len(f.area) > 1:
            largest = int(f.area.argmax())
            ties = int((f.area == f.area[largest]).sum())
            prefix = 'Mayor superficie' if ties == 1 else f'Mayor superficie compartida por {ties} intervalos · ejemplo'
            lines.append(prefix + ' · ' + band(largest))
        # Bound the prompt even for thousands of classes. The selected bin above
        # always retains its exact limits and area.
        step = (len(f.area)+11)//12
        lines.append('Reparto del área válida' + (' por grupos de intervalos' if step > 1 else ''))
        for start in range(0, len(f.area), step):
            end = min(start+step, len(f.area))
            percentage = 100*f.area[start:end].sum()/f.valid_m2
            lines.append(f'{fmt(f.edges[start], 6)} a {fmt(f.edges[end], 6)} {unit} · {fmt(percentage)} %')
    return '\n'.join(lines)


class MorphologyRequest(InterpretationRequest):
    def _payload(self):
        return dict(model=MODEL, stream=False, temperature=0.2, max_tokens=900,
                    reasoning_effort='low', response_format={'type': 'json_object'}, private=True,
                    messages=[dict(role='system', content=_PROMPT),
                              dict(role='user', content=self.context['summary'])])

    def _interpret(self, content, truncated):
        try:
            result = json.loads(content)
        except (ValueError, RecursionError):
            result = None
        keys = ('interpretacion', 'comprobacion')
        if (truncated or not isinstance(result, dict)
                or any(not isinstance(result.get(k), str) or not 0 < len(result[k].strip()) <= 1500 for k in keys)):
            raise ValueError('La respuesta de la IA está incompleta. Puedes reintentar.')
        return (result['interpretacion'].strip() + '\n\nComprobación recomendada\n'
                + result['comprobacion'].strip()), {k: result[k] for k in keys}


class MorphologyAI(QDialog):
    """Preview each new selection locally. Only the send button initiates a request."""
    def __init__(self, dialog):
        super().__init__(dialog)
        self.setWindowTitle('HidroCAUMAX · Análisis IA de la morfología')
        self.resize(640, 590)
        self.request = None
        layout = QVBoxLayout(self)
        self.preview = QPlainTextEdit(self)
        self.answer = QPlainTextEdit(self)
        for label, box in [('Resumen de QGIS', self.preview), ('Interpretación de la IA', self.answer)]:
            heading = QLabel(label)
            heading.setStyleSheet('font-weight:bold; color:#064e64')
            layout.addWidget(heading)
            box.setAccessibleName(label)
            box.setReadOnly(True)
            layout.addWidget(box, 3 if box is self.preview else 2)
        self.answer.setPlaceholderText('Puedes consultar el resumen sin conexión o enviarlo para su interpretación.')
        self.status = QLabel(self)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        notice = QLabel('Al pulsar «Enviar resumen a la IA», Pollinations recibirá solo el resumen mostrado, '
                        'sin topónimos, códigos de río o cuenca, coordenadas, mapas ni archivos. '
                        'La IA puede equivocarse. Contrasta la respuesta con la tabla.')
        notice.setWordWrap(True)
        layout.addWidget(notice)
        buttons = QHBoxLayout()
        self.send = QPushButton('Enviar resumen a la IA')
        self.send.clicked.connect(self._submit)
        close = QPushButton('Cerrar')
        close.clicked.connect(self.close)
        for button in (self.send, close):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.finished.connect(self.stop)

    def show(self):
        if not self.isVisible():
            super().show()
            self.reset()
        self.raise_()
        self.activateWindow()

    def _abort(self):
        request, self.request = self.request, None
        if request:
            request.cancel()
            request.deleteLater()
        self.send.setText('Enviar resumen a la IA')

    def stop(self):
        self.hide()
        self._abort()

    def reset(self):
        self._abort()
        self.answer.clear()
        self.status.clear()
        self.preview.clear()
        if self.isVisible():
            d = self.parent()
            text = summary(d) if d.data is not None and d.ai.isEnabled() else ''
            self.send.setEnabled(bool(text))
            self.preview.setPlainText(text)
            if d.data and d.mode.currentText() == MODE and d.data.official and not d.data.official.rows:
                self.status.setText('Sin mediciones oficiales de subcuencas para interpretar.')
            elif not text:
                self.status.setText('Esperando los resultados de la vista actual…')

    def _submit(self):
        if self.request:
            self._abort()
            self.status.setText('Consulta cancelada.')
            return
        text = self.preview.toPlainText()
        if not text or self.parent().data is None or text != summary(self.parent()):
            self.reset()
            return
        self.answer.clear()
        self.send.setText('Cancelar consulta')
        self.request = MorphologyRequest(self, dict(purpose='morphology', summary=text))
        self.request.status_changed.connect(self._status_changed)
        self.request.finished.connect(self._finished)

    def _status_changed(self, text):
        if self.sender() is self.request:
            self.status.setText(text)

    def _finished(self):
        if self.sender() is self.request:
            request, self.request = self.request, None
            self.answer.setPlainText(request.result_text)
            self.send.setText('Enviar resumen a la IA')
            request.deleteLater()
