"""Altitude intervals and their share of the basin's area."""

from qgis.PyQt.QtCore import QLocale, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel

from .basin_distribution_widget import BasinDistributionWidget, interval_label


class HypsometryDistributionWidget(BasinDistributionWidget):
    interval_clicked = pyqtSignal(object)
    amplitude_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent, chart_title='Distribución altitudinal', axis_label='Altitud', unit='m',
                         table_title='Tabla hipsometría', empty_text='Sin datos de altitud')
        controls = QHBoxLayout()
        controls.setContentsMargins(3, 0, 3, 0)
        controls.setSpacing(6)
        label = QLabel('Amplitud', self)
        self.amplitude_spin = QDoubleSpinBox(self)
        locale = QLocale(QLocale.Spanish, QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator)
        self.amplitude_spin.setLocale(locale)
        self.amplitude_spin.setDecimals(1)
        self.amplitude_spin.setRange(.1, 2000.)
        self.amplitude_spin.setSuffix(' m')
        self.amplitude_spin.setSingleStep(.1)
        self.amplitude_spin.setValue(10.)
        self.amplitude_spin.setKeyboardTracking(False)
        self.amplitude_spin.setAccessibleName('Amplitud de los intervalos de altitud')
        self.amplitude_spin.setToolTip('Amplitud de las barras y equidistancia de las curvas de nivel.')
        self.amplitude_spin.valueChanged.connect(self.amplitude_changed.emit)
        label.setBuddy(self.amplitude_spin)
        controls.addWidget(label)
        controls.addWidget(self.amplitude_spin)
        controls.addStretch()
        self.layout().insertLayout(0, controls)

    def set_distribution(self, rows):
        self._replace_distribution((lower, upper, interval_label(lower, upper), area, percent)
                                   for lower, upper, area, percent in rows)

    def set_amplitude(self, value):
        with QSignalBlocker(self.amplitude_spin):
            self.amplitude_spin.setValue(value)

    def set_amplitude_enabled(self, enabled):
        self.amplitude_spin.setEnabled(enabled)

    def _click_interval(self, index, position):
        if index is not None and self.plot.bar_contains(index, position):
            self.interval_clicked.emit(index)
