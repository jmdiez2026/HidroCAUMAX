"""Interactive IC-5.2 design-storm plots using the current CAUMAX inputs.

All hydrological arithmetic belongs to :mod:`storm_blocks`.  This widget owns
only the three storm controls, graph presentation and portable configuration.
It never looks up, interpolates or substitutes the native daily precipitation.
"""
from copy import deepcopy
import math

from qgis.PyQt.QtCore import QLocale, QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QBoxLayout, QCheckBox, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QSizePolicy, QSpinBox,
    QStyle, QStyleOptionComboBox, QStylePainter, QTableWidget, QTableWidgetItem,
    QToolTip, QVBoxLayout, QWidget,
)

from .native_decimal import format_decimal
from .storm_blocks import FORMULA_DESCRIPTION, MAX_BLOCKS, STORM_PATTERNS, calculate_storm, idf_point


PATTERNS = STORM_PATTERNS

DEFAULT_CONFIG = {
    'version': 1, 'block_count': 10, 'block_minutes': 3.,
    'pattern': PATTERNS[0][0], 'labels': True, 'grid': True,
    'show_accumulated': True, 'ordinate': 'precipitation',
    'idf_style': {'color': '#207caa', 'width': 2., 'line_style': 'dashed'},
    'block_style': {'color': '#4b9dc1', 'width': 2., 'line_style': 'dashed'},
}


def _number(value, decimals=2):
    return format_decimal(float(value), f'.{decimals}f')


def _compact(value):
    return _number(value).rstrip('0').rstrip(',')


def _finite(value, *, zero=False):
    if isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value)) and (float(value) >= 0 if zero else float(value) > 0)
    except (TypeError, ValueError, OverflowError):
        return False


def _limits(maximum):
    """Readable five-interval linear scale, also for a zero-rainfall storm."""
    maximum = max(float(maximum), 1e-9)
    raw = maximum / 5
    power = 10 ** math.floor(math.log10(raw))
    step = next((multiple * power for multiple in (1, 2, 2.5, 5, 10)
                 if multiple * power >= raw), 10 * power)
    high = math.ceil(maximum / step) * step
    return high, [step * i for i in range(round(high / step) + 1)]


class _WrappingComboBox(QComboBox):
    """Keep the complete pattern name readable in the narrow basin window."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentIndexChanged.connect(self._fit_text)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def _text_rect(self):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        return self.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, self)

    def _fit_text(self, *args):
        width = max(40, self._text_rect().width() - 3)
        text_height = self.fontMetrics().boundingRect(QRect(0, 0, width, 1000),
                                                       Qt.TextWordWrap, self.currentText()).height()
        height = max(super().sizeHint().height(), text_height + 10)
        if self.minimumHeight() != height:
            self.setFixedHeight(height)
        self.setToolTip(self.currentText())
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_text()

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawText(self._text_rect().adjusted(1, 0, -2, 0),
                         Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap, self.currentText())


class _StormPlot(QWidget):
    """Small QPainter chart with wheel zoom, drag pan and vector export."""
    view_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.grid = True
        self.labels = True
        self.style = deepcopy(DEFAULT_CONFIG['idf_style'])
        self._view = None
        self._full_view = (0., 1.)
        self._drag = None
        self.setMinimumSize(0, 250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip('Rueda: ampliar. Arrastrar: desplazar. Doble clic: restablecer vista.')

    def sizeHint(self):
        return QSize(500, 280)

    @property
    def view(self):
        return self._view or self._full_view

    def reset_view(self):
        self._view = None
        self._drag = None
        self.unsetCursor()
        self.update()
        self.view_changed.emit()

    def set_result(self, result):
        self.result = result
        self._view = None
        self.update()

    def set_style(self, style):
        self.style = deepcopy(style)
        self.update()

    def plot_rect(self):
        metrics = self.fontMetrics()
        left = max(54, metrics.horizontalAdvance('000,00') + 23)
        right = self._right_margin()
        return QRectF(left, 31, max(1, self.width() - left - right),
                      max(1, self.height() - 31 - metrics.height() * 2 - 20))

    def _right_margin(self):
        return max(28, self.fontMetrics().horizontalAdvance('1440') / 2 + 6)

    def _x(self, transformed):
        low, high = self.view
        rect = self.plot_rect()
        return rect.left() + (transformed - low) / (high - low) * rect.width()

    def _pen(self, color=None):
        return QPen(QColor(color or self.style['color']), float(self.style['width']),
                    {'solid': Qt.SolidLine, 'dashed': Qt.DashLine,
                     'dotted': Qt.DotLine}.get(self.style['line_style'], Qt.DashLine))

    def paintEvent(self, event):
        painter = QPainter(self)
        self._paint(painter)

    def paint_to(self, painter, rect):
        """Draw the current view into any image, SVG or PDF rectangle."""
        painter.save()
        painter.translate(rect.topLeft())
        painter.scale(rect.width() / max(1, self.width()), rect.height() / max(1, self.height()))
        self._paint(painter)
        painter.restore()

    def _paint(self, painter):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), Qt.white)
        painter.setFont(self.font())
        if self.result is None:
            painter.setPen(QColor('#60717e'))
            painter.drawText(self.rect().adjusted(15, 15, -15, -15),
                             Qt.AlignCenter | Qt.TextWordWrap,
                             'Las gráficas se actualizarán con los datos del Método racional.')
        else:
            self._draw(painter)
        painter.restore()

    def _axes(self, painter, ticks, maximum, ytitle, xticks, xtitle):
        rect = self.plot_rect()
        metrics = self.fontMetrics()
        h = metrics.height()
        for value in ticks:
            y = rect.bottom() - value / maximum * rect.height()
            if self.grid:
                painter.setPen(QPen(QColor('#e4ebef'), 1))
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor('#405768'))
            painter.drawText(QRectF(20, y - h / 2, rect.left() - 27, h),
                             Qt.AlignRight | Qt.AlignVCenter, _compact(value))
        candidates = [(self._x(transformed), text, metrics.horizontalAdvance(text) / 2)
                      for transformed, text in xticks
                      if rect.left() - .5 <= self._x(transformed) <= rect.right() + .5]
        visible = []
        if candidates:
            visible.append(candidates[0])
            previous = candidates[0][0] + candidates[0][2]
            last_left = candidates[-1][0] - candidates[-1][2]
            for candidate in candidates[1:-1]:
                x, text, half = candidate
                if x - half >= previous + 5 and x + half <= last_left - 5:
                    visible.append(candidate)
                    previous = x + half
            if len(candidates) > 1:
                visible.append(candidates[-1])
        for x, text, half in visible:
            if self.grid:
                painter.setPen(QPen(QColor('#e4ebef'), 1))
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(QColor('#405768'))
            painter.drawText(QRectF(x - half - 2, rect.bottom() + 4, 2 * half + 4, h),
                             Qt.AlignCenter, text)
        painter.setPen(QPen(QColor('#8298a7'), 1))
        painter.drawRect(rect)
        painter.drawText(QRectF(rect.left(), rect.bottom() + h + 8, rect.width(), h),
                         Qt.AlignCenter, xtitle)
        painter.save()
        painter.translate(13, rect.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-rect.height() / 2 - 15, -h / 2, rect.height() + 30, h),
                         Qt.AlignCenter, ytitle)
        painter.restore()

    def wheelEvent(self, event):
        if self.result is None or not self.plot_rect().contains(event.pos()):
            event.ignore()
            return
        low, high = self.view
        full_low, full_high = self._full_view
        fraction = (event.pos().x() - self.plot_rect().left()) / self.plot_rect().width()
        anchor = low + fraction * (high - low)
        span = min(full_high - full_low, max((full_high - full_low) / 200,
                                           (high - low) * .8 ** (event.angleDelta().y() / 120)))
        new_low = min(max(full_low, anchor - span * fraction), full_high - span)
        self._view = (new_low, new_low + span)
        self.update()
        self.view_changed.emit()
        event.accept()

    def mousePressEvent(self, event):
        if self.result is not None and event.button() == Qt.LeftButton and self.plot_rect().contains(event.pos()):
            self._drag = (event.pos(), self.view)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None:
            start, (low, high) = self._drag
            delta = (start.x() - event.pos().x()) / self.plot_rect().width() * (high - low)
            new_low = min(max(self._full_view[0], low + delta), self._full_view[1] - (high - low))
            self._view = (new_low, new_low + high - low)
            self.update()
            self.view_changed.emit()
        else:
            self._hover(event)
        super().mouseMoveEvent(event)

    def _hover(self, event):
        pass

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.unsetCursor()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class StormIdfPlot(_StormPlot):
    """Intensity-duration curve; the horizontal coordinate is logarithmic."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_view = (math.log10(5), math.log10(1440))
        self.curve = ()
        self.setAccessibleName('Curva IDF: intensidad frente a duración logarítmica')

    def set_result(self, result):
        if result is None:
            self.curve = ()
        else:
            durations = {5 * (1440 / 5) ** (index / 120) for index in range(121)}
            durations.update(point.duration_minutes for point in result.idf if 5 <= point.duration_minutes <= 1440)
            self.curve = tuple(idf_point(result.inputs, min(1440., duration)) for duration in sorted(durations))
        super().set_result(result)

    def _draw(self, painter):
        rows = self.curve
        maximum, ticks = _limits(max(row.intensity_mm_h for row in rows) * 1.08)
        xticks = [(math.log10(t), str(t)) for t in (5, 10, 15, 30, 60, 120, 240, 480, 720, 1440)]
        xtitle = 'Duración (min) · escala logarítmica'
        if self.fontMetrics().horizontalAdvance(xtitle) > self.plot_rect().width():
            xtitle = 'Duración (min) · log'
        self._axes(painter, ticks, maximum, 'Intensidad (mm/h)', xticks, xtitle)
        rect = self.plot_rect()

        def point(row):
            return QPointF(self._x(math.log10(row.duration_minutes)),
                           rect.bottom() - row.intensity_mm_h / maximum * rect.height())

        path = QPainterPath()
        for index, row in enumerate(rows):
            if index:
                path.lineTo(point(row))
            else:
                path.moveTo(point(row))
        painter.save()
        painter.setClipRect(rect.adjusted(-1, -1, 1, 1))
        painter.setPen(self._pen())
        painter.drawPath(path)
        painter.restore()
        markers = [('Tc', self.result.tc_point.duration_minutes, '#6d7f44'),
                   ('D', self.result.duration_minutes, '#b8852e')]
        for index, (name, duration, color) in enumerate(markers):
            if duration < 5 or duration > 1440:
                continue
            row = idf_point(self.result.inputs, duration)
            pos = point(row)
            if not rect.contains(pos):
                continue
            painter.setPen(QPen(QColor(color), 1, Qt.DashLine))
            painter.drawLine(QPointF(pos.x(), rect.top()), QPointF(pos.x(), rect.bottom()))
            painter.setBrush(QColor('#fff2cd'))
            painter.setPen(QPen(QColor(color), 1.5))
            painter.drawEllipse(pos, 4, 4)
            if self.labels:
                text = f'{name}={_compact(duration)} min'
                width = self.fontMetrics().horizontalAdvance(text) + 6
                x = min(max(rect.left(), pos.x() - width / 2), rect.right() - width)
                painter.fillRect(QRectF(x, rect.top() + index * 19 + 3, width, 18), QColor(255, 255, 255, 225))
                painter.drawText(QRectF(x, rect.top() + index * 19 + 3, width, 18), Qt.AlignCenter, text)
        period = self.result.inputs.return_period
        if _finite(period):
            painter.setPen(QColor('#405768'))
            painter.drawText(QRectF(rect.left(), 4, rect.width(), 21), Qt.AlignRight, f'T = {_compact(period)} años')


class StormBlocksPlot(_StormPlot):
    """Rainfall blocks and a separately scaled accumulated-rainfall curve."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.ordinate = 'precipitation'
        self.show_accumulated = True
        self.style = deepcopy(DEFAULT_CONFIG['block_style'])
        self.setAccessibleName('Pluviograma sintético por bloques y precipitación acumulada')

    def set_result(self, result):
        self._full_view = (0., result.duration_minutes if result else 1.)
        super().set_result(result)

    def _right_margin(self):
        return max(58, self.fontMetrics().horizontalAdvance('000,00') + 24) if self.show_accumulated else 24

    def _draw(self, painter):
        rows = self.result.blocks
        key = 'intensity_mm_h' if self.ordinate == 'intensity' else 'depth_mm'
        maximum, ticks = _limits(max(getattr(row, key) for row in rows) * 1.12)
        end = self.result.duration_minutes
        step = max(1, math.ceil(len(rows) / max(3, self.width() // 55)))
        xticks = [(rows[index].start_minutes, _compact(rows[index].start_minutes))
                  for index in range(0, len(rows), step)]
        xticks.append((end, _compact(end)))
        ytitle = 'Intensidad (mm/h)' if self.ordinate == 'intensity' else 'Precipitación por bloque (mm)'
        if self.fontMetrics().horizontalAdvance(ytitle) > self.plot_rect().height():
            ytitle = 'I (mm/h)' if self.ordinate == 'intensity' else 'P por bloque (mm)'
        self._axes(painter, ticks, maximum, ytitle, xticks, 'Tiempo (min)')
        rect = self.plot_rect()
        painter.save()
        painter.setClipRect(rect.adjusted(-1, -1, 1, 1))
        for row in rows:
            x1, x2 = self._x(row.start_minutes), self._x(row.end_minutes)
            height = getattr(row, key) / maximum * rect.height()
            bar = QRectF(x1, rect.bottom() - height, max(0, x2 - x1), height)
            painter.setBrush(QColor(self.style['color']))
            painter.setPen(QPen(QColor(self.style['color']).darker(120), .7))
            painter.drawRect(bar)
            if self.labels:
                text = _number(getattr(row, key))
                text_width = self.fontMetrics().horizontalAdvance(text) + 5
                if text_width <= bar.width() or row.index == self.result.peak_block_index:
                    painter.setPen(QColor('#284c60'))
                    label_width = max(bar.width() + 4, text_width)
                    painter.drawText(QRectF((x1 + x2 - label_width) / 2,
                                           bar.top() - self.fontMetrics().height() - 3,
                                           label_width, self.fontMetrics().height()), Qt.AlignCenter, text)
        if self.show_accumulated:
            cumulative_max, cumulative_ticks = _limits(max(row.cumulative_mm for row in rows) * 1.04)
            path = QPainterPath(QPointF(self._x(0), rect.bottom()))
            for row in rows:
                path.lineTo(QPointF(self._x(row.end_minutes),
                                   rect.bottom() - row.cumulative_mm / cumulative_max * rect.height()))
            painter.setPen(self._pen(QColor(self.style['color']).darker(160).name()))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(path)
        painter.restore()
        if self.show_accumulated:
            h = self.fontMetrics().height()
            for value in cumulative_ticks:
                y = rect.bottom() - value / cumulative_max * rect.height()
                painter.setPen(QColor('#405768'))
                painter.drawText(QRectF(rect.right() + 5, y - h / 2, self._right_margin() - 25, h),
                                 Qt.AlignLeft | Qt.AlignVCenter, _compact(value))
            painter.save()
            painter.translate(self.width() - 12, rect.center().y())
            painter.rotate(-90)
            title = 'Precipitación acumulada (mm)'
            if self.fontMetrics().horizontalAdvance(title) > rect.height():
                title = 'Acumulada (mm)'
            painter.drawText(QRectF(-rect.height() / 2 - 15, -h / 2, rect.height() + 30, h),
                             Qt.AlignCenter, title)
            painter.restore()

    def _hover(self, event):
        if self.result is None or not self.plot_rect().contains(event.pos()):
            return
        low, high = self.view
        minute = low + (event.pos().x() - self.plot_rect().left()) / self.plot_rect().width() * (high - low)
        row = next((row for row in self.result.blocks if row.start_minutes <= minute <= row.end_minutes), None)
        if row:
            QToolTip.showText(event.globalPos(),
                             f"Bloque {row.index}: {_compact(row.start_minutes)}–{_compact(row.end_minutes)} min\n"
                             f"P = {_number(row.depth_mm)} mm; I = {_number(row.intensity_mm_h)} mm/h\n"
                             f"Acumulada = {_number(row.cumulative_mm)} mm", self)


class StormBlocksWidget(QWidget):
    """Configuration, linked plots and tables for the native rational inputs."""
    changed = pyqtSignal()
    result_changed = pyqtSignal()
    export_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXStormBlocks')
        self.inputs = None
        self._input_message = ''
        self._disposed = False
        self.result = None
        self._restoring = False
        self._fitting = False
        self._arranged_key = None
        self._configuration = deepcopy(DEFAULT_CONFIG)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self.recalculate)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(8)
        self.main_layout.setAlignment(Qt.AlignTop)

        self.source_label = QLabel('IDF genérica 5.2-IC (Fa) · Pd del Método Racional de CAUMAX', self)
        self.source_label.setWordWrap(True)
        self.source_label.setToolTip(FORMULA_DESCRIPTION)
        self.main_layout.addWidget(self.source_label)
        self.inputs_label = QLabel(self)
        self.inputs_label.setWordWrap(True)
        self.inputs_label.setTextFormat(Qt.PlainText)
        self.main_layout.addWidget(self.inputs_label)
        self.controls = QWidget(self)
        self.controls.setMinimumWidth(0)
        self.controls.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.controls_layout = QGridLayout(self.controls)
        self.controls_layout.setContentsMargins(0, 0, 0, 0)
        self.count_label = QLabel('Número de bloques', self.controls)
        self.minutes_label = QLabel('Duración de cada bloque (min)', self.controls)
        self.pattern_label = QLabel('Patrón de distribución temporal', self.controls)
        for label in (self.count_label, self.minutes_label, self.pattern_label):
            label.setWordWrap(True)
        self.block_count = QSpinBox(self.controls)
        self.block_count.setObjectName('HidroCAUMAXStormBlockCount')
        self.block_count.setRange(1, MAX_BLOCKS)
        self.block_count.setValue(10)
        self.block_minutes = QDoubleSpinBox(self.controls)
        self.block_minutes.setObjectName('HidroCAUMAXStormBlockMinutes')
        self.block_minutes.setDecimals(2)
        self.block_minutes.setRange(.01, 1440.)
        self.block_minutes.setValue(3.)
        self.block_minutes.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        self.pattern_combo = _WrappingComboBox(self.controls)
        self.pattern_combo.setObjectName('HidroCAUMAXStormPattern')
        for key, label in PATTERNS:
            self.pattern_combo.addItem(label, key)
        self.pattern_combo.setMinimumWidth(0)
        self.pattern_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.pattern_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pattern_combo.setMinimumContentsLength(0)
        self.count_label.setBuddy(self.block_count)
        self.minutes_label.setBuddy(self.block_minutes)
        self.pattern_label.setBuddy(self.pattern_combo)
        self.main_layout.addWidget(self.controls)
        self.status_label = QLabel('Faltan datos del Método racional.', self)
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        self.main_layout.addWidget(self.status_label)
        self.summary_label = QLabel(self)
        self.summary_label.setWordWrap(True)
        self.main_layout.addWidget(self.summary_label)

        self.panels = QWidget(self)
        self.panels.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.panels_layout = QBoxLayout(QBoxLayout.LeftToRight, self.panels)
        self.panels_layout.setContentsMargins(0, 0, 0, 0)
        self.panels_layout.setSpacing(10)
        self.idf_panel = self._panel('Función IDF (Intensidad-Duración-Frecuencia)')
        self.block_panel = self._panel('Pluviograma Sintético por Bloques')
        self.idf_plot = StormIdfPlot(self.idf_panel)
        self.block_plot = StormBlocksPlot(self.block_panel)
        self.idf_table = self._table(('Duración\n(min)', 'I\n(mm/h)', 'P\n(mm)'), self.idf_panel)
        self.block_table = self._table(('Bloque', 'Intervalo\n(min)', 'P\n(mm)', 'I\n(mm/h)', 'ΣP\n(mm)'), self.block_panel)
        self.block_table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.block_table.horizontalHeaderItem(4).setToolTip('Precipitación acumulada (mm)')
        self.idf_controls = QWidget(self.idf_panel)
        self.block_controls = QWidget(self.block_panel)
        self.idf_controls.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.block_controls.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._idf_controls = QGridLayout(self.idf_controls)
        self._block_controls = QGridLayout(self.block_controls)
        for layout in (self._idf_controls, self._block_controls):
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(5)
            layout.setAlignment(Qt.AlignTop)
        self.grid_check = QCheckBox('Cuadrícula', self.idf_controls)
        self.grid_check.setChecked(True)
        self.idf_format_button = QPushButton('Formato', self.idf_controls)
        self.idf_reset_button = QPushButton('Restablecer vista', self.idf_controls)
        self.labels_check = QCheckBox('Etiquetas', self.block_controls)
        self.labels_check.setChecked(True)
        self.accumulated_check = QCheckBox('Acumulada', self.block_controls)
        self.accumulated_check.setChecked(True)
        self.ordinate_combo = QComboBox(self.block_controls)
        self.ordinate_combo.addItem('Precipitación por bloque', 'precipitation')
        self.ordinate_combo.addItem('Intensidad', 'intensity')
        self.ordinate_combo.setMinimumWidth(0)
        self.ordinate_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.block_format_button = QPushButton('Formato', self.block_controls)
        self.block_reset_button = QPushButton('Restablecer vista', self.block_controls)
        self.export_button = QPushButton('Exportar IDF y Pluviograma', self)
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_requested.emit)
        self.main_layout.addWidget(self.panels)
        self.main_layout.addWidget(self.export_button, alignment=Qt.AlignRight)
        for panel, controls, plot, table, title in (
                (self.idf_panel, self.idf_controls, self.idf_plot, self.idf_table, 'Valores de la curva IDF'),
                (self.block_panel, self.block_controls, self.block_plot, self.block_table, 'Valores por bloque')):
            panel.layout().addWidget(controls)
            panel.layout().addWidget(plot)
            label = QLabel(title, panel)
            font = label.font()
            font.setBold(True)
            label.setFont(font)
            panel.layout().addWidget(label)
            panel.layout().addWidget(table)
        self.idf_reset_button.clicked.connect(self.idf_plot.reset_view)
        self.block_reset_button.clicked.connect(self.block_plot.reset_view)
        self.idf_format_button.clicked.connect(lambda: self._choose_style('idf'))
        self.block_format_button.clicked.connect(lambda: self._choose_style('block'))
        for control in (self.block_count, self.block_minutes):
            control.valueChanged.connect(self._controls_changed)
        self.pattern_combo.currentIndexChanged.connect(self._controls_changed)
        self.ordinate_combo.currentIndexChanged.connect(self._presentation_changed)
        for control in (self.labels_check, self.grid_check, self.accumulated_check):
            control.toggled.connect(self._presentation_changed)
        self._arrange(700)
        self._update_input_label()

    def _panel(self, title):
        panel = QGroupBox(self.panels)
        panel.setMinimumWidth(0)
        panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(7, 7, 7, 7)
        layout.setAlignment(Qt.AlignTop)
        label = QLabel(title, panel)
        label.setWordWrap(True)
        label.setStyleSheet('color: #205a74; font-weight: bold;')
        layout.addWidget(label)
        self.panels_layout.addWidget(panel, 1)
        return panel

    def _table(self, headers, parent):
        table = QTableWidget(0, len(headers), parent)
        table.setHorizontalHeaderLabels(headers)
        table.setMinimumWidth(0)
        table.setFixedHeight(225)
        table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.horizontalHeader().setMinimumSectionSize(22)
        table.verticalHeader().hide()
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        table.setStyleSheet('QHeaderView::section { background-color: #e6f2f7; }')
        return table

    def set_inputs(self, values, message='', *, status=None):
        """Accept current native A/Pd/Tc/I1Id; a missing value stays missing."""
        if self._disposed:
            return
        values = deepcopy(values) if isinstance(values, dict) else None
        message = message or status or ''
        if values == self.inputs and self.result is not None and not message:
            return
        self.inputs = values
        self._input_message = str(message)
        self._timer.stop()
        self._clear_result()
        self._update_input_label()
        if message:
            self.status_label.setText(str(message))
            self.status_label.show()
            return
        missing = self._missing_inputs()
        if missing:
            self.status_label.setText('Faltan datos del Método racional: ' + ', '.join(missing) + '.')
            self.status_label.show()
        else:
            self.status_label.setText('Actualizando aguacero…')
            self.status_label.show()
            self._timer.start()

    def _missing_inputs(self):
        values = self.inputs or {}
        fields = (('area_km2', 'A (km²)', False), ('precipitation_mm', 'Pd (mm)', True),
                  ('concentration_time_h', 'Tc (h)', False), ('torrentiality', 'I1/Id', False))
        return [label for key, label, zero in fields if not _finite(values.get(key), zero=zero)]

    def _update_input_label(self):
        values = self.inputs or {}
        parts = []
        for key, label, unit in (('area_km2', 'A', 'km²'), ('precipitation_mm', 'Pd', 'mm'),
                                 ('concentration_time_h', 'Tc', 'h'), ('torrentiality', 'I1/Id', '')):
            value = values.get(key)
            parts.append(f'{label} = {_number(value) if _finite(value, zero=True) else "—"}' + (f' {unit}' if unit else ''))
        if _finite(values.get('return_period')):
            parts.append(f'T = {_compact(values["return_period"])} años')
        self.inputs_label.setText('Método racional: ' + ' · '.join(parts))
        self.inputs_label.setToolTip('Valores actuales de Método racional. Pd corresponde exclusivamente a su celda Precipitación (mm).')

    def _clear_result(self):
        self.result = None
        self.idf_plot.set_result(None)
        self.block_plot.set_result(None)
        self.idf_table.setRowCount(0)
        self.block_table.setRowCount(0)
        self.summary_label.clear()
        self.export_button.setEnabled(False)
        self.result_changed.emit()

    def recalculate(self):
        if self._disposed:
            return
        self._timer.stop()
        if self._input_message:
            self._clear_result()
            self.status_label.setText(self._input_message)
            self.status_label.show()
            return
        if self._missing_inputs():
            self._clear_result()
            return
        try:
            result = calculate_storm(self.inputs, block_count=self.block_count.value(),
                                     block_minutes=self.block_minutes.value(), pattern=self.pattern_combo.currentData())
        except (ValueError, TypeError, ArithmeticError) as error:
            self._clear_result()
            self.status_label.setText(str(error))
            self.status_label.show()
            return
        self.result = result
        self.idf_plot.set_result(result)
        self.block_plot.set_result(result)
        self._fill_tables()
        self.summary_label.setText(
            f"KA = {_number(result.area_factor, 3)} · Id = {_number(result.daily_intensity_mm_h)} mm/h · "
            f"Duración total D = {_compact(result.duration_minutes)} min · "
            f"Precipitación total = {_number(result.total_depth_mm)} mm")
        self.status_label.clear()
        self.status_label.hide()
        self.export_button.setEnabled(True)
        self.result_changed.emit()

    def _fill_tables(self):
        for table, rows in ((self.idf_table, self.result.idf), (self.block_table, self.result.blocks)):
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                if table is self.idf_table:
                    values = (row.duration_minutes, row.intensity_mm_h, row.depth_mm)
                    texts = [_number(value) for value in values]
                    highlight = math.isclose(row.duration_minutes, self.result.duration_minutes, rel_tol=1e-9)
                else:
                    values = (row.index, (row.start_minutes, row.end_minutes), row.depth_mm,
                              row.intensity_mm_h, row.cumulative_mm)
                    texts = [str(row.index), f"{_compact(row.start_minutes)}–{_compact(row.end_minutes)}",
                             *(_number(value) for value in values[2:])]
                    highlight = row.index == self.result.peak_block_index
                for column, (text, value) in enumerate(zip(texts, values)):
                    item = QTableWidgetItem(text)
                    item.setData(Qt.UserRole, value)
                    item.setTextAlignment(Qt.AlignCenter)
                    item.setToolTip(text)
                    if highlight:
                        item.setBackground(QColor('#fff0cc'))
                    table.setItem(index, column, item)
        self._fit_block_columns()

    def _controls_changed(self, *args):
        if self._disposed:
            return
        self.pattern_combo.setToolTip(self.pattern_combo.currentText())
        if self._restoring:
            return
        self._clear_result()
        if not self._missing_inputs() and not self._input_message:
            self.status_label.setText('Actualizando aguacero…')
            self.status_label.show()
            self._timer.start()
        self.changed.emit()

    def _presentation_changed(self, *args):
        if self._disposed:
            return
        self.idf_plot.labels = self.block_plot.labels = self.labels_check.isChecked()
        self.idf_plot.grid = self.block_plot.grid = self.grid_check.isChecked()
        self.block_plot.show_accumulated = self.accumulated_check.isChecked()
        self.block_plot.ordinate = self.ordinate_combo.currentData()
        self._fit_block_columns()
        self.idf_plot.update()
        self.block_plot.update()
        if not self._restoring:
            self.changed.emit()

    def snapshot(self):
        return dict(version=1, block_count=self.block_count.value(), block_minutes=self.block_minutes.value(),
                    pattern=self.pattern_combo.currentData(), labels=self.labels_check.isChecked(),
                    grid=self.grid_check.isChecked(), show_accumulated=self.accumulated_check.isChecked(),
                    ordinate=self.ordinate_combo.currentData(), idf_style=deepcopy(self.idf_plot.style),
                    block_style=deepcopy(self.block_plot.style))

    def restore(self, config):
        """Restore display choices only; never restore a stale native Pd value."""
        if self._disposed or not isinstance(config, dict):
            return
        self._restoring = True
        try:
            count, minutes = config.get('block_count'), config.get('block_minutes')
            if isinstance(count, int) and not isinstance(count, bool) and 1 <= count <= MAX_BLOCKS:
                self.block_count.setValue(count)
            if _finite(minutes) and .01 <= float(minutes) <= 1440:
                self.block_minutes.setValue(float(minutes))
            for combo, key in ((self.pattern_combo, 'pattern'), (self.ordinate_combo, 'ordinate')):
                index = combo.findData(config.get(key))
                if index >= 0:
                    combo.setCurrentIndex(index)
            for check, key in ((self.labels_check, 'labels'), (self.grid_check, 'grid'),
                                (self.accumulated_check, 'show_accumulated')):
                if isinstance(config.get(key), bool):
                    check.setChecked(config[key])
            for name, plot in (('idf_style', self.idf_plot), ('block_style', self.block_plot)):
                style = config.get(name)
                if isinstance(style, dict):
                    valid = deepcopy(plot.style)
                    if isinstance(style.get('color'), str) and QColor(style['color']).isValid():
                        valid['color'] = QColor(style['color']).name()
                    if _finite(style.get('width')) and .5 <= float(style['width']) <= 6:
                        valid['width'] = float(style['width'])
                    if style.get('line_style') in ('solid', 'dashed', 'dotted'):
                        valid['line_style'] = style['line_style']
                    plot.set_style(valid)
            self._presentation_changed()
        finally:
            self._restoring = False
        self._clear_result()
        if not self._missing_inputs() and not self._input_message:
            self._timer.start()

    def _choose_style(self, name):
        plot = self.idf_plot if name == 'idf' else self.block_plot
        style = deepcopy(plot.style)
        dialog = QDialog(self)
        dialog.setWindowTitle('Formato de la curva IDF' if name == 'idf' else 'Formato del pluviograma')
        form = QFormLayout(dialog)
        color_button = QPushButton(style['color'], dialog)
        color_button.setStyleSheet(f"color: {style['color']};")

        def choose_color():
            color = QColorDialog.getColor(QColor(style['color']), dialog, 'Color de la gráfica')
            if color.isValid():
                style['color'] = color.name()
                color_button.setText(color.name())
                color_button.setStyleSheet(f'color: {color.name()};')

        color_button.clicked.connect(choose_color)
        width = QDoubleSpinBox(dialog)
        width.setRange(.5, 6.)
        width.setSingleStep(.5)
        width.setValue(style['width'])
        line = QComboBox(dialog)
        for key, title in (('solid', 'Continua'), ('dashed', 'Discontinua'), ('dotted', 'Punteada')):
            line.addItem(title, key)
        line.setCurrentIndex(line.findData(style['line_style']))
        form.addRow('Color', color_button)
        form.addRow('Grosor de línea', width)
        form.addRow('Tipo de línea', line)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec_() == QDialog.Accepted:
            style['width'], style['line_style'] = width.value(), line.currentData()
            plot.set_style(style)
            self.changed.emit()
        dialog.deleteLater()

    def fit_width(self, width):
        """Called by the IC-5.2 scroll area with its usable viewport width."""
        self._arrange(max(200, int(width)))

    def dispose(self):
        """Stop pending work when the owning basin analysis is closed."""
        if self._disposed:
            return
        self._disposed = True
        self._timer.stop()
        self.export_button.setEnabled(False)

    def _fit_block_columns(self):
        if self._disposed:
            return
        narrow = self.block_table.width() < 450
        intensity = self.ordinate_combo.currentData() == 'intensity'
        self.block_table.setColumnHidden(3, narrow and not intensity)
        self.block_table.setColumnHidden(4, not self.accumulated_check.isChecked() or (narrow and intensity))
        table = self.block_table
        metrics = table.fontMetrics()
        columns = [column for column in range(table.columnCount()) if not table.isColumnHidden(column)]
        widths = []
        for column in columns:
            texts = table.horizontalHeaderItem(column).text().splitlines()
            texts.extend(table.item(row, column).text() for row in range(table.rowCount())
                         if table.item(row, column) is not None)
            widths.append(max(metrics.horizontalAdvance(text) for text in texts) + 8)
        extra = max(0, table.viewport().width() - sum(widths))
        for position, (column, width) in enumerate(zip(columns, widths)):
            table.setColumnWidth(column, width + extra // len(columns) + (position < extra % len(columns)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(event.size().width())

    def _arrange(self, width):
        key = (width, self.font().toString())
        if self._disposed or self._fitting or self._arranged_key == key:
            return
        self._fitting = True
        self._arranged_key = key
        try:
            controls = self.controls_layout
            for widget in (self.count_label, self.block_count, self.minutes_label, self.block_minutes,
                           self.pattern_label, self.pattern_combo):
                controls.removeWidget(widget)
            if width >= 340:
                controls.addWidget(self.count_label, 0, 0)
                controls.addWidget(self.minutes_label, 0, 1)
                controls.addWidget(self.block_count, 1, 0)
                controls.addWidget(self.block_minutes, 1, 1)
                controls.addWidget(self.pattern_label, 2, 0, 1, 2)
                controls.addWidget(self.pattern_combo, 3, 0, 1, 2)
            else:
                for row, widget in enumerate((self.count_label, self.block_count, self.minutes_label,
                                               self.block_minutes, self.pattern_label, self.pattern_combo)):
                    controls.addWidget(widget, row, 0, 1, 2)
            self.panels_layout.setDirection(QBoxLayout.LeftToRight if width >= 900 else QBoxLayout.TopToBottom)
            self.idf_controls.setMinimumHeight(0)
            panel_width = (width - 10) // 2 if width >= 900 else width
            for layout, widgets in ((self._idf_controls, (self.grid_check, self.idf_format_button, self.idf_reset_button)),
                                    (self._block_controls, (self.labels_check, self.accumulated_check,
                                                           self.ordinate_combo, self.block_format_button, self.block_reset_button))):
                for widget in widgets:
                    layout.removeWidget(widget)
                if layout is self._idf_controls:
                    if sum(w.sizeHint().width() for w in widgets) + 28 <= panel_width:
                        for column, widget in enumerate(widgets):
                            layout.addWidget(widget, 0, column)
                    else:
                        layout.addWidget(widgets[0], 0, 0)
                        layout.addWidget(widgets[1], 0, 1)
                        layout.addWidget(widgets[2], 1, 0, 1, 2)
                else:
                    layout.addWidget(widgets[0], 0, 0)
                    layout.addWidget(widgets[1], 0, 1)
                    layout.addWidget(widgets[2], 1, 0, 1, 2)
                    layout.addWidget(widgets[3], 2, 0)
                    layout.addWidget(widgets[4], 2, 1)
            if width >= 900:
                self.idf_controls.setMinimumHeight(self._block_controls.sizeHint().height())
            self._fit_block_columns()
            QTimer.singleShot(0, self._fit_block_columns)
            self.updateGeometry()
        finally:
            self._fitting = False
