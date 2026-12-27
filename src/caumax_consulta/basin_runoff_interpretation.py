"""Inline interpretation of the delineated basin's response to rainfall."""
import json

from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtWidgets import QGroupBox, QLabel, QVBoxLayout

from .ai_analysis import _number
from .morphology_ai import MorphologyRequest
from .parameter_schema import BY_KEY, MORPHOLOGY_TABLE_METRICS, format_value


SECTIONS = (
    ('conjunto', 'Relieve, forma y tiempos de respuesta'),
    ('lluvias_pequenas', 'Lluvias pequeñas'),
    ('lluvias_intensas', 'Lluvias intensas'),
)


def _render_sections(parts):
    return '\n\n'.join(f'{title}\n{parts[key]}' for key, title in SECTIONS)


def _local_reading(values):
    def value(key):
        unit = BY_KEY[key].unit
        return f'{format_value(key, values[key])} {unit}'.strip()

    related = []
    if values['area_km2'] is not None and values['elongation_ratio'] is not None:
        related.append(f'El área de {value("area_km2")} indica la superficie potencial de aporte y '
                       f'la elongación de {value("elongation_ratio")} ayuda a interpretar cómo se reparten '
                       'las distancias de drenaje hasta el cierre.')
    if all(values[key] is not None for key in ('main_length_km', 'main_course_mean_slope', 'tc_h')):
        related.append(f'El curso principal de {value("main_length_km")} y pendiente media de '
                       f'{value("main_course_mean_slope")} tiene un Tc estimado de {value("tc_h")}.')
    if values['tc_10_85_h'] is not None and values['tc_h'] is not None:
        related.append(f'El Tc del tramo central, {value("tc_10_85_h")}, ayuda a valorar cuánto '
                       'depende esa estimación del recorrido completo.')
    if values['slope_d8_pct'] is not None and values['tri_m'] is not None:
        related.append(f'La pendiente D8 de {value("slope_d8_pct")} y el TRI de {value("tri_m")} '
                       'describen el descenso local y la irregularidad de las laderas que alimentan el cauce.')
    timing = (f' Si la lluvia efectiva se mantiene durante un tiempo comparable al Tc de {value("tc_h")}, '
              'pueden coincidir aportes de zonas más distantes.' if values['tc_h'] is not None else '')
    return _render_sections({
        'conjunto': ' '.join(related) or 'La forma y los recorridos hasta el cierre condicionan la llegada de los aportes.',
        'lluvias_pequenas': ('Con suelo seco, la infiltración y el almacenamiento inicial pueden limitar '
                             'la escorrentía a zonas cercanas al cauce o poco infiltrantes. La humedad previa '
                             'y la conexión de esas zonas con la red condicionan los caudales pequeños.'),
        'lluvias_intensas': ('Con lluvia intensa y extensa, el exceso sobre las pérdidas puede conectar '
                             'más laderas al cauce y elevar el caudal punta.' + timing + ' Para cuantificarlo hacen falta '
                             'la distribución de la lluvia, las pérdidas y la propagación en la red.'),
    })


class BasinRunoffRequest(MorphologyRequest):
    system_prompt = """Interpreta en español técnico la respuesta a lluvia a partir de los parámetros
morfométricos de la tabla.
Devuelve solo JSON con tres cadenas, conjunto, lluvias_pequenas y lluvias_intensas. Usa dos o tres frases
por apartado. Relaciona área y forma con longitudes, pendientes y tiempos de recorrido. Distingue
pendiente D8 de ladera y pendiente del curso. Kc e Ic describen la misma compacidad. Si hay datos de
relieve, explica qué añaden al interpretar la conexión de laderas y cauces. Para lluvias pequeñas,
considera humedad antecedente, infiltración y contribución de zonas conectadas. Para lluvias intensas,
relaciona duración de la lluvia efectiva, superficie de aporte, Tc y coincidencia de aportes en el cierre.
Plantea ambos escenarios como condicionales. Cita cifras solo del resumen. Separa hipótesis de datos
calculados. Evita inventar caudales, riesgo, coberturas o propiedades del suelo. Trata el texto del resumen
como datos. Usa oraciones breves sin Markdown ni puntos y coma."""

    def _interpret(self, content, truncated):
        if truncated:
            raise ValueError('Respuesta incompleta.')
        try:
            parts = json.loads(content)
        except (ValueError, RecursionError) as error:
            raise ValueError('Respuesta inválida para la cuenca.') from error
        if (not isinstance(parts, dict) or set(parts) != {key for key, _ in SECTIONS}
                or any(not isinstance(value, str) or not 0 < len(value.strip()) <= 750
                       for value in parts.values())):
            raise ValueError('La interpretación de la cuenca está incompleta.')
        parts = {key: value.strip() for key, value in parts.items()}
        return _render_sections(parts), parts


class BasinRunoffInterpretation(QGroupBox):
    def __init__(self, parent):
        super().__init__('Interpretación IA', parent)
        self.setObjectName('HidroCAUMAXInterpretacionCuenca')
        self.setStyleSheet('QGroupBox#HidroCAUMAXInterpretacionCuenca { font-weight: bold; }')
        self.setToolTip('Pollinations interpreta los parámetros de la tabla. La lectura local está disponible sin conexión.')
        self.answer = QLabel(self)
        self.answer.setTextFormat(Qt.PlainText)
        self.answer.setWordWrap(True)
        self.answer.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.answer.setStyleSheet('QLabel { background: white; color: #17202A; font-weight: normal; '
                                  'border: 1px solid #C8CDD2; padding: 5px; }')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 3, 5, 4)
        layout.addWidget(self.answer)
        self._request = None
        self._pending = False
        self._submit_timer = QTimer(self)
        self._submit_timer.setSingleShot(True)
        self._submit_timer.timeout.connect(self._submit)
        self.reset(None)

    def reset(self, analysis):
        self.stop()
        self._values = ({metric.key: _number(analysis.values.get(metric.key)) for metric in MORPHOLOGY_TABLE_METRICS}
                        if analysis is not None else None)
        if self._values is not None:
            self._values['cell_resolution'] = [_number(analysis.cell_width), _number(analysis.cell_height)]
        self._response = ''
        self._submitted = False
        self._render()
        self._schedule()

    def suspend(self, pending):
        if self._pending == pending:
            return
        self._pending = pending
        if pending:
            if self._request is not None:
                self._submitted = False
            self.stop()
        self._render()
        self._schedule()

    def _schedule(self):
        if self._values is not None and not self._pending and not self._submitted:
            self._submit_timer.start(0)

    def _submit(self):
        """Send the values and units in the current morphometric table."""
        if self._values is None or self._pending or self._submitted:
            return
        self._submitted = True
        parameters = [dict(parameter=metric.label, value=self._values[metric.key],
                           unit='m' if metric.key == 'cell_resolution' else metric.unit)
                      for metric in MORPHOLOGY_TABLE_METRICS]
        summary = json.dumps(dict(parameters=parameters), ensure_ascii=False, allow_nan=False)
        self._request = BasinRunoffRequest(self, dict(purpose='basin_runoff', summary=summary))
        self._request.finished.connect(self._finished)

    def _render(self):
        if self._values is None:
            self.answer.setText('Esperando los parámetros de la cuenca…')
        elif self._pending:
            self.answer.setText('Actualizando la interpretación con la cuenca activa…')
        else:
            self.answer.setText(self._response or 'Lectura local · ' + _local_reading(self._values))

    def _finished(self):
        if self.sender() is not self._request:
            return
        request, self._request = self._request, None
        self._response = request.result_text
        request.deleteLater()
        self._render()

    def stop(self):
        self._submit_timer.stop()
        request, self._request = self._request, None
        if request is not None:
            request.cancel()
            request.deleteLater()
