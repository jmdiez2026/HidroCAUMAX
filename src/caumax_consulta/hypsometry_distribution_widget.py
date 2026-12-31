"""Altitude intervals and their share of the basin's area."""

from qgis.PyQt.QtCore import QLocale, QSignalBlocker, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .basin_distribution_widget import BasinDistributionWidget, interval_label
from .native_decimal import format_decimal


class HypsometryDistributionWidget(BasinDistributionWidget):
    interval_clicked = pyqtSignal(object)
    amplitude_changed = pyqtSignal(float)
    view_requested = pyqtSignal()
    area_alignment = Qt.AlignHCenter

    def __init__(self, parent=None):
        super().__init__(parent, chart_title='Distribución altitudinal', axis_label='Altitud', unit='m',
                         table_title='Tabla hipsometría', empty_text='Sin datos de altitud',
                         show_heading=False, show_export_button=False)
        self._altitude_limits = None
        heading = QLabel('Altimetría', self)
        heading.setContentsMargins(3, 0, 3, 0)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        self.layout().insertWidget(0, heading)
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
        self.amplitude_spin.setSingleStep(1.)
        self.amplitude_spin.setValue(10.)
        self.amplitude_spin.setKeyboardTracking(False)
        self.amplitude_spin.setAccessibleName('Amplitud de los intervalos de altitud')
        self.amplitude_spin.setToolTip('Amplitud de las barras y equidistancia de las curvas de nivel.')
        self.amplitude_spin.valueChanged.connect(self.amplitude_changed.emit)
        label.setBuddy(self.amplitude_spin)
        controls.addWidget(label)
        controls.addWidget(self.amplitude_spin)
        controls.addStretch()
        self.layout().insertLayout(1, controls)

        self.view_3d_button = QPushButton('Vista 3D', self.plot)
        self.view_3d_button.setAutoDefault(False)
        self.view_3d_button.setEnabled(False)
        self.view_3d_button.setStyleSheet('QPushButton { padding: 0px 5px; min-height: 0px; }')
        self.view_3d_button.setToolTip('Abrir el Visor 3D en el modo Altitud.')
        self.view_3d_button.clicked.connect(self.view_requested.emit)
        plot_controls = QVBoxLayout(self.plot)
        plot_controls.setContentsMargins(5, 3, 7, 0)
        plot_controls.setAlignment(Qt.AlignTop)
        plot_controls.addWidget(self.view_3d_button, alignment=Qt.AlignRight)

    def set_distribution(self, rows, altitude_limits=None):
        self._altitude_limits = altitude_limits
        self._replace_distribution((lower, upper, interval_label(lower, upper), area, percent)
                                   for lower, upper, area, percent in rows)

    def _table_values(self, index, row):
        _, area, percent = super()._table_values(index, row)
        lower, upper = row[:2]
        first, last = index == 0, index == len(self.rows) - 1
        if self._altitude_limits is not None:
            minimum, maximum = self._altitude_limits
            if first and lower <= minimum <= upper:
                lower = minimum
            if last and lower <= maximum <= upper:
                upper = maximum
        start = format_decimal(lower, '.1f' if first else '.0f')
        end = format_decimal(upper, '.1f' if last else '.0f')
        return (start if lower == upper else f'{start}–{end}', area, percent)

    def set_amplitude(self, value):
        with QSignalBlocker(self.amplitude_spin):
            self.amplitude_spin.setValue(value)

    def set_amplitude_enabled(self, enabled):
        self.amplitude_spin.setEnabled(enabled)

    def _click_interval(self, index, position):
        if index is not None and self.plot.bar_contains(index, position):
            self.interval_clicked.emit(index)
