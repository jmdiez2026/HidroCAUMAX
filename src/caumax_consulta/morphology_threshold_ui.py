"""Controls and cancellable work for the active morphology threshold."""
from dataclasses import dataclass
from math import isfinite

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt.QtCore import QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QWidget

from .basin_morphology import hypsometric_statistics, threshold_result
from .morphology_charts import fmt
from .morphology_raster_view import RASTER_MODE
from .morphology_threshold_views import select_view_threshold, view_threshold_unit


@dataclass(frozen=True)
class ThresholdOverlay:
    value: float
    unit: str
    metric: str
    mask: object = None
    indices: tuple[int, ...] = ()


def evaluate_threshold(data, field, mode, metric, value, unit):
    if view_threshold_unit(mode, metric) is not None:
        result = select_view_threshold(data, field, mode, metric, value)
        return ThresholdOverlay(value, unit, metric, result.mask, result.indices), result.summary
    result = threshold_result(data, mode, value)
    summary = (f'≥ {fmt(value)} {unit} · {fmt(result.area_ha)} ha · '
               f'{fmt(result.percent, 2)} % de superficie válida')
    return ThresholdOverlay(value, unit, metric, result.mask), summary


class _ThresholdTask(QgsTask):
    def __init__(self, data, field, mode, metric, value, unit, callback):
        super().__init__('Consultar umbral de morfología', QgsTask.CanCancel)
        self.data, self.field = data, field
        self.mode, self.metric, self.value, self.unit = mode, metric, value, unit
        self.callback = callback
        self.overlay = None
        self.summary = ''

    def run(self):
        try:
            self.overlay, self.summary = evaluate_threshold(self.data, self.field, self.mode, self.metric,
                                                            self.value, self.unit)
        except (ValueError, RuntimeError) as error:
            self.summary = str(error)
        return not self.isCanceled()

    def finished(self, success):
        if self.callback:
            self.callback(self, success)


class MorphologyThreshold(QWidget):
    def __init__(self, dialog, spin):
        super().__init__(dialog)
        self.dialog = dialog
        self.spin = spin
        self.check = QCheckBox('Umbral ≥', self)
        self.check.setToolTip('Resalta los valores mayores o iguales al umbral.')
        self.check.toggled.connect(self._toggle)
        self.spin.setAccessibleName('Valor del umbral de morfología')
        self.spin.setMaximumWidth(110)
        self.spin.valueChanged.connect(self._change_value)
        self.spin.setEnabled(False)
        self.check.setEnabled(False)
        controls = QHBoxLayout(self)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(4)
        controls.addWidget(self.check)
        controls.addWidget(self.spin)
        self.summary = QLabel(dialog)
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setStyleSheet('color:#21455c; padding:3px;')
        self.summary.hide()
        self.setVisible(dialog._free_basin)
        self.overlay = self._task = self._signature = self._value_key = None
        self._values = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(110)
        self._timer.timeout.connect(self._start)

    @property
    def active(self):
        return self.check.isChecked() and self.check.isEnabled()

    def cancel(self):
        self._timer.stop()
        if self._task:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        self._signature = None

    def _toggle(self, checked):
        if checked:
            d = self.dialog
            d.preview_row(None)
            if d.selected >= 0 or d.dimension_row >= 0:
                d.legend.setText('Pulsa el mapa para seleccionar.' if d._map_only else
                                 'Pulsa el mapa, la gráfica o la tabla para seleccionar.')
            with QSignalBlocker(d.table):
                d.table.clearSelection()
                d.table.setCurrentItem(None)
            d.selected = d.dimension_row = -1
        self.refresh()

    def refresh(self, *_):
        d = self.dialog
        if not d._free_basin:
            return
        data, mode, metric = d.data, d.mode.currentText(), d.plot_metric.currentText()
        field = data.distributions[0] if data is not None and mode == 'Hipsometría' else d.field
        unit = view_threshold_unit(mode, metric)
        is_view_threshold = unit is not None
        if not is_view_threshold and field is not None:
            unit = field.unit
        self.check.setEnabled(data is not None and unit is not None)
        self.spin.setEnabled(self.active)
        self._show_summary()
        show_legend = not (d._map_only and mode == RASTER_MODE)
        d.legend.setVisible(show_legend and not self.active and bool(d.legend.text()))
        if not self.active:
            self.cancel()
            if self.overlay is not None:
                self.overlay = None
                self._repaint()
            return

        value_key = (mode, unit)
        if self._value_key != value_key:
            self._value_key = value_key
            minimum = -1e9 if mode in ('Altitud', 'Hipsometría') else 0.
            maximum = 100. if is_view_threshold and unit == '%' else 1e9
            statistics = hypsometric_statistics(data) if mode == 'Hipsometría' else getattr(field, 'statistics', None)
            median = statistics.median if statistics is not None else None
            default = median if median is not None and isfinite(median) else 0.
            with QSignalBlocker(self.spin):
                self.spin.setRange(minimum, maximum)
                self.spin.setSuffix(' ' + unit)
                self.spin.setSingleStep(.001 if unit == 'km' else 1.)
                self.spin.setValue(self._values.get(value_key, default))
        value = self.spin.value()
        signature = (id(data), id(field), id(data.official), mode, metric, unit, value)
        if self._signature == signature:
            return
        self.cancel()
        self._signature = signature
        self.overlay = None
        self.summary.setText('Calculando superficie o elementos que cumplen el umbral…')
        self._repaint()
        self._timer.start()

    def _change_value(self, value):
        if self._value_key is not None:
            self._values[self._value_key] = value
        self.refresh()

    def _start(self):
        d = self.dialog
        if not self.active or d.data is None:
            return
        _, _, _, mode, metric, unit, value = self._signature
        self._task = _ThresholdTask(d.data, d.field, mode, metric, value, unit, self._completed)
        if not QgsApplication.taskManager().addTask(self._task):
            self._completed(self._task, False)

    def _completed(self, task, success):
        if self._task is not task:
            return
        self._task = None
        if success:
            self.overlay = task.overlay
            self.summary.setText(task.summary)
        else:
            self.summary.setText('No se pudo consultar este umbral.')
        self._repaint()

    def _show_summary(self):
        d = self.dialog
        # Keep the threshold readout beside the relief in the hypsometry view.
        show_result = not d._map_only or d.linked_chart_mode == 'Hipsometría'
        self.summary.setVisible(self.active and (show_result or self.overlay is None))

    def _repaint(self):
        d = self.dialog
        self._show_summary()
        d.map.update()
        d.chart.update()
        if d.link:
            d.link.schedule()
