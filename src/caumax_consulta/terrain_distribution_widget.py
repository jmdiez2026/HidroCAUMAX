"""Area distribution and interval controls for a highlighted terrain raster."""

import math

from qgis.PyQt.QtCore import QLocale, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QWidget

from .basin_distribution_widget import BasinDistributionWidget, interval_label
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
        self.setFixedWidth(106)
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

    def __init__(self, parent=None):
        super().__init__(parent, chart_title='Distribución del ráster', axis_label='Valor', palette=_BLUES)
        self._manual_amplitude = 0.
        self._calculated_amplitude = 0.
        self._amplitude_controls = QWidget(self)
        controls = QHBoxLayout(self._amplitude_controls)
        controls.setContentsMargins(3, 0, 3, 0)
        controls.setSpacing(6)
        label = QLabel('Amplitud', self._amplitude_controls)
        self.amplitude_spin = _AmplitudeSpinBox(self._amplitude_controls)
        label.setBuddy(self.amplitude_spin)
        self.automatic_check = QCheckBox('Automática', self._amplitude_controls)
        self.automatic_check.setToolTip('Elegir la amplitud de los intervalos automáticamente.')
        controls.addWidget(label)
        controls.addWidget(self.amplitude_spin)
        controls.addWidget(self.automatic_check)
        controls.addStretch()
        self.layout().insertWidget(0, self._amplitude_controls)
        self.automatic_check.toggled.connect(self._toggle_automatic)
        self.amplitude_spin.valueChanged.connect(self._edit_amplitude)
        self._sync_amplitude()

    def set_distribution(self, title, unit, rows, *, categorical=False, interval=None):
        """Replace graph data with (lower, upper, label, km², percent) rows."""
        self.axis_label = title or 'Valor'
        self.chart_title = f'Distribución · {title}' if title else 'Distribución del ráster'
        self.unit = unit or ''
        if self.unit in ('-', '—'):
            self.unit = ''
        self.categorical = categorical
        self.plot.setAccessibleName(self.chart_title)
        self._calculated_amplitude = (float(interval)
                                      if interval is not None and math.isfinite(interval) and interval > 0 else 0.)
        self._replace_distribution((lower, upper, self._row_label(lower, upper, label), area, percent)
                                   for lower, upper, label, area, percent in rows)
        self._sync_amplitude()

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

    def _sync_amplitude(self):
        available = bool(self.rows) and not self.categorical
        width = self._manual_amplitude or self._calculated_amplitude or 1.
        self._amplitude_controls.setVisible(not self.categorical)
        self._amplitude_controls.setEnabled(available)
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
