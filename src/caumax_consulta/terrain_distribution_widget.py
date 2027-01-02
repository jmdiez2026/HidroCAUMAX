"""Area distribution and interval controls for a highlighted terrain raster."""

import math

from qgis.PyQt.QtCore import QEvent, QLocale, QSignalBlocker, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QCheckBox, QDoubleSpinBox, QHBoxLayout, QLabel, QSizePolicy,
                               QStyle, QStyleOptionSpinBox, QVBoxLayout, QWidget)

from .basin_distribution_widget import BasinDistributionWidget, interval_label
from .morphology_viewer import CompactTableToggle, chart_control_font, chart_viewer_button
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
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAccessibleName(self.tr('Amplitud del intervalo'))
        self.lineEdit().textChanged.connect(self.updateGeometry)

    def sizeHint(self):
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        metrics = self.fontMetrics()
        text_size = QSize(metrics.horizontalAdvance(self.text()) + 4, metrics.height())
        width = self.style().sizeFromContents(QStyle.CT_SpinBox, option, text_size, self).width()
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()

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
    area_alignment = Qt.AlignHCenter
    preview_table_click = False
    whole_area_ticks = True
    table_button_type = CompactTableToggle

    def __init__(self, parent=None, *, controls_parent=None, ramp_button=None):
        super().__init__(parent, chart_title='Distribución del ráster', axis_label='Valor',
                         palette=_BLUES, show_export_button=False)
        for column in (1, 2):
            self.table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignCenter)
        self.view_3d_button = chart_viewer_button(self.plot, 'Mostrar en el relieve 3D la variable activa del gráfico.')
        plot_controls = QVBoxLayout(self.plot)
        plot_controls.setContentsMargins(5, 3, 3, 0)
        plot_controls.setAlignment(Qt.AlignTop)
        plot_controls.addWidget(self.view_3d_button, alignment=Qt.AlignRight)
        self.plot.installEventFilter(self)
        self.view_3d_button.installEventFilter(self)
        self.table.row_chosen.connect(self.interval_clicked.emit)
        self._ramp_button = ramp_button
        self._range_controls = QWidget(self)
        self._range_controls.setStyleSheet('font-size: 11px;')
        range_row = QHBoxLayout(self._range_controls)
        range_row.setContentsMargins(0, 0, 0, 0)
        range_row.setSpacing(8)
        self.full_range_check = QCheckBox('Rango completo', self._range_controls)
        self.full_range_check.setToolTip('Mostrar todos los intervalos de pendiente.')
        self.full_range_check.toggled.connect(self.set_full_range)
        self.range_caption = QLabel(self._range_controls)
        self.range_caption.setTextFormat(Qt.PlainText)
        self.range_caption.setWordWrap(True)
        range_row.addWidget(self.full_range_check)
        range_row.addWidget(self.range_caption, 1)
        if self._ramp_button is not None:
            range_row.addStretch()
            range_row.addWidget(self._ramp_button, alignment=Qt.AlignVCenter)
        self.layout().insertWidget(0, self._range_controls)
        self.range_changed.connect(self._sync_range_controls)
        self._sync_range_controls()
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
        self.automatic_check = QCheckBox(self.tr('Auto'), self.amplitude_controls)
        self.automatic_check.setAccessibleName(self.tr('Amplitud automática'))
        self.automatic_check.setToolTip(self.tr('Elegir la amplitud de los intervalos automáticamente.'))
        controls.addWidget(self.amplitude_label)
        controls.addWidget(self.amplitude_spin)
        controls.addWidget(self.automatic_check)
        if controls_parent is None:
            controls.addStretch()
            self.layout().insertWidget(0, self.amplitude_controls)
        self.automatic_check.toggled.connect(self._toggle_automatic)
        self.amplitude_spin.valueChanged.connect(self._edit_amplitude)
        self._sync_amplitude()
        self._size_viewer_button()

    def eventFilter(self, watched, event):
        if watched is self.plot and event.type() in (QEvent.Resize, QEvent.FontChange, QEvent.StyleChange):
            self._size_viewer_button()
        elif watched is self.view_3d_button and event.type() == QEvent.Enter:
            self._hover_interval(None)
        return super().eventFilter(watched, event)

    def _size_viewer_button(self):
        button = self.view_3d_button
        button.setFont(chart_control_font(self.plot, self.plot.width() < 500))
        size = button.sizeHint()
        button.setFixedSize(size)
        self.chart_title_right_inset = size.width() + 9

    def _sync_range_controls(self):
        focused = self.has_focused_range
        self._range_controls.setVisible(focused or self._ramp_button is not None)
        self.full_range_check.setVisible(focused)
        self.range_caption.setVisible(focused)
        with QSignalBlocker(self.full_range_check):
            self.full_range_check.setChecked(self.full_range)
        self.range_caption.setText(self.range_note())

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
        self._size_viewer_button()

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
        self.amplitude_spin.updateGeometry()

    def _toggle_automatic(self, enabled):
        width = 0. if enabled else self.amplitude_spin.value()
        self.set_amplitude(width)
        self.amplitude_changed.emit(width)

    def _edit_amplitude(self, width):
        if not self.automatic_check.isChecked() and width != self._manual_amplitude:
            self.set_amplitude(width)
            self.amplitude_changed.emit(width)
