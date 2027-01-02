"""Altitude intervals and their share of the basin's area."""

from qgis.PyQt.QtCore import QEvent, QLocale, QSignalBlocker, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .basin_distribution_widget import BasinDistributionWidget, interval_label
from .morphology_viewer import CompactTableToggle
from .native_decimal import format_decimal


class _AmplitudeSpinBox(QDoubleSpinBox):
    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(round(.9 * size.height()))
        return size

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        size.setHeight(self.sizeHint().height())
        return size


class HypsometryDistributionWidget(BasinDistributionWidget):
    interval_clicked = pyqtSignal(object)
    interval_left = pyqtSignal()
    amplitude_changed = pyqtSignal(float)
    view_requested = pyqtSignal()
    area_alignment = Qt.AlignHCenter
    table_height_limit = 189
    table_button_type = CompactTableToggle

    def __init__(self, parent=None):
        super().__init__(parent, chart_title='Distribución altitudinal', axis_label='Altitud', unit='m',
                         table_title='Tabla hipsometría', empty_text='Sin datos de altitud',
                         show_heading=False, show_export_button=False)
        self.table.row_chosen.connect(self.interval_clicked.emit)
        self.plot.installEventFilter(self)
        self.table.viewport().installEventFilter(self)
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
        self.amplitude_spin = _AmplitudeSpinBox(self)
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
        self.outlet_minimum_check = QCheckBox('Altitud mínima en cierre', self)
        self.outlet_minimum_check.setChecked(True)
        self.outlet_minimum_check.setToolTip(
            'Marca la casilla para contar las depresiones en la cota del cierre. '
            'Desmárcala para incluir las cotas originales de las depresiones.')
        controls.addWidget(self.outlet_minimum_check)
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

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Leave, QEvent.Hide) and watched in (self.plot, self.table.viewport()):
            self.interval_left.emit()
        return super().eventFilter(watched, event)

    def set_distribution(self, rows):
        self._replace_distribution((lower, upper, interval_label(lower, upper), area, percent)
                                   for lower, upper, area, percent in rows)

    def axis_tick(self, value, *, extreme=False):
        return format_decimal(value, '.1f' if extreme else '.0f')

    def _table_values(self, index, row):
        _, area, percent = super()._table_values(index, row)
        lower, upper = row[:2]
        start = self.axis_tick(lower, extreme=index == 0)
        end = self.axis_tick(upper, extreme=index == len(self.rows) - 1)
        return (start if lower == upper else f'{start}–{end}', area, percent)

    def set_amplitude(self, value):
        with QSignalBlocker(self.amplitude_spin):
            self.amplitude_spin.setValue(value)

    def set_amplitude_enabled(self, enabled):
        self.amplitude_spin.setEnabled(enabled)

    def _click_interval(self, index, position):
        if index is not None and self.plot.bar_contains(index, position):
            self.interval_clicked.emit(index)
