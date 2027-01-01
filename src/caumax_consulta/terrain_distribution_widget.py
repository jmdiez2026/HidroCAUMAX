"""Area distribution and interval controls for a highlighted terrain raster."""

import math

from qgis.PyQt.QtCore import QEvent, QLocale, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QWidget

from .basin_distribution_widget import BasinDistributionWidget, interval_label
from .chart_export import chart_image
from .morphology_viewer import (CompactTableToggle, chart_control_font, chart_viewer_button,
                                place_chart_button)
from .native_decimal import format_decimal


_BLUES = ('#499bc9', '#368ebb', '#2379a9', '#175f8e')


class _AmplitudeSpinBox(QDoubleSpinBox):
    def __init__(self, parent):
        super().__init__(parent)
        locale = QLocale(QLocale.Spanish, QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
        self.setLocale(locale)
        self.setDecimals(12)
        self.setRange(1e-12, 1e15)
        self.setKeyboardTracking(False)
        self.setFixedWidth(62)
        self.setAccessibleName('Amplitud del intervalo')

    def validate(self, text, position):
        return super().validate(text.replace('.', ','), position)

    def valueFromText(self, text):
        return super().valueFromText(text.replace('.', ','))

    def textFromValue(self, value):
        return format_decimal(value, '.12f').rstrip('0').rstrip(',')


class TerrainDistributionWidget(BasinDistributionWidget):
    """Present raster intervals, retaining the supplied row order on hover."""

    amplitude_changed = pyqtSignal(float)
    amplitude_visibility_changed = pyqtSignal()
    interval_clicked = pyqtSignal(object)
    preview_table_click = False
    table_button_type = CompactTableToggle

    def __init__(self, parent=None, *, controls_parent=None):
        super().__init__(parent, chart_title='Distribución del ráster', axis_label='Valor', palette=_BLUES)
        self.view_3d_button = chart_viewer_button(self.plot, 'Mostrar en el relieve 3D la variable activa del gráfico.')
        self.plot.installEventFilter(self)
        self.view_3d_button.installEventFilter(self)
        self.chart_menu.render = lambda: chart_image(self.plot, draw_children=False)
        self.table.row_chosen.connect(self.interval_clicked.emit)
        self._manual_amplitude = 0.
        self._calculated_amplitude = 0.
        self._amplitude_ready = False
        self.amplitude_controls = QWidget(controls_parent if controls_parent is not None else self)
        controls = QHBoxLayout(self.amplitude_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(4)
        self.amplitude_label = QLabel('Amplitud', self.amplitude_controls)
        self.amplitude_spin = _AmplitudeSpinBox(self.amplitude_controls)
        self.amplitude_label.setBuddy(self.amplitude_spin)
        self.automatic_check = QCheckBox('Automática', self.amplitude_controls)
        self.automatic_check.setToolTip('Elegir la amplitud de los intervalos automáticamente.')
        controls.addWidget(self.amplitude_label)
        controls.addWidget(self.amplitude_spin)
        controls.addWidget(self.automatic_check)
        if controls_parent is None:
            controls.addStretch()
            self.layout().insertWidget(0, self.amplitude_controls)
        self.automatic_check.toggled.connect(self._toggle_automatic)
        self.amplitude_spin.valueChanged.connect(self._edit_amplitude)
        self._sync_amplitude()
        self._place_viewer_button()

    def eventFilter(self, watched, event):
        if watched is self.plot and event.type() in (QEvent.Resize, QEvent.FontChange, QEvent.StyleChange):
            self._place_viewer_button()
        elif watched is self.view_3d_button and event.type() == QEvent.Enter:
            self._hover_interval(None)
        return super().eventFilter(watched, event)

    def _place_viewer_button(self):
        button = self.view_3d_button
        button.setFont(chart_control_font(self.plot, self.plot.width() < 500))
        box = self.plot.chart_rect()
        place_chart_button(button, box)
        self.viewer_clearance = max(0., button.geometry().bottom() + 8 - box.top())

    def _click_interval(self, index, _position):
        if index is not None:
            self.interval_clicked.emit(index)

    def set_distribution(self, title, unit, rows, *, categorical=False, interval=None, raster_key=None, colors=None):
        """Replace graph data with (lower, upper, label, km², percent) rows."""
        d8_name = {'slope': 'Pendiente', 'direction': 'Dirección de flujo'}.get(raster_key)
        self.axis_label = d8_name or title or 'Valor'
        heading = f'{d8_name} (D8)' if d8_name else title
        self.chart_title = f'Distribución · {heading}' if heading else 'Distribución del ráster'
        self.unit = unit or ''
        if self.unit in ('-', '—'):
            self.unit = ''
        self.categorical = categorical
        self.raster_key = raster_key
        self.plot.setAccessibleName(self.chart_title)
        self._calculated_amplitude = (float(interval)
                                      if interval is not None and math.isfinite(interval) and interval > 0 else 0.)
        self._replace_distribution(((lower, upper, self._row_label(lower, upper, label), area, percent)
                                    for lower, upper, label, area, percent in rows), colors=colors)
        self.set_amplitude_available(True)
        self._place_viewer_button()

    def _row_label(self, lower, upper, label):
        if label is not None:
            return str(label)
        if self.categorical:
            return str(lower) if lower is not None else ''
        return interval_label(lower, upper)

    def set_amplitude(self, value):
        """Restore a requested width. Zero or None selects automatic intervals."""
        self._manual_amplitude = float(value) if value is not None and math.isfinite(value) and value > 0 else 0.
        self._sync_amplitude()

    def set_amplitude_available(self, ready):
        self._amplitude_ready = ready
        self._sync_amplitude()

    def _sync_amplitude(self):
        available = self._amplitude_ready and bool(self.rows) and not self.categorical
        width = self._manual_amplitude or self._calculated_amplitude or 1.
        was_hidden = self.amplitude_controls.isHidden()
        self.amplitude_controls.setVisible(not self.categorical)
        if self.amplitude_controls.isHidden() != was_hidden:
            self.amplitude_visibility_changed.emit()
        self.amplitude_controls.setEnabled(available)
        with QSignalBlocker(self.automatic_check), QSignalBlocker(self.amplitude_spin):
            self.automatic_check.setChecked(self._manual_amplitude == 0.)
            self.amplitude_spin.setSuffix(f' {self.unit}' if self.unit else '')
            self.amplitude_spin.setValue(width)
            self.amplitude_spin.setSingleStep(max(self.amplitude_spin.minimum(),
                                                  10 ** (math.floor(math.log10(width)) - 1)))
            self.amplitude_spin.setEnabled(available and self._manual_amplitude > 0.)

    def _toggle_automatic(self, enabled):
        width = 0. if enabled else self.amplitude_spin.value()
        self.set_amplitude(width)
        self.amplitude_changed.emit(width)

    def _edit_amplitude(self, width):
        if not self.automatic_check.isChecked() and width != self._manual_amplitude:
            self.set_amplitude(width)
            self.amplitude_changed.emit(width)
