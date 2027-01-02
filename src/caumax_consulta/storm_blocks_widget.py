"""Interactive IC-5.2 design-storm plots using the current CAUMAX inputs.

All hydrological arithmetic belongs to :mod:`storm_blocks`.  This widget owns
the duration controls, graph presentation and portable configuration. It never
looks up, interpolates or substitutes the supplied daily precipitation.
"""
from copy import deepcopy
from html import escape
import math

from qgis.PyQt.QtCore import (
    QEvent, QItemSelectionModel, QLocale, QPointF, QRect, QRectF, QSize, QSignalBlocker, Qt, QTimer, pyqtSignal,
)
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QKeySequence, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QAction, QApplication, QBoxLayout, QCheckBox, QComboBox,
    QDoubleSpinBox, QGridLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QSizePolicy, QSpinBox,
    QScrollArea, QShortcut, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton,
    QStyle, QStyleOptionComboBox, QStylePainter, QToolTip, QVBoxLayout, QWhatsThis, QWidget,
)

from .native_decimal import format_decimal
from .runoff_comparison import MOISTURE_OPTIONS, antecedent_threshold_mm, storm_runoff
from .storm_blocks import (
    FORMULA_DESCRIPTION, MAX_BLOCKS, MAX_DURATION_MINUTES, STORM_PATTERNS, calculate_storm,
    idf_point, resolve_duration_config,
)
from .storm_blocks_state import DURATION_TC_L10_85


PATTERNS = STORM_PATTERNS
_BLOCK_DETAILS_HEADERS = ('Bloque', 'Intervalo (min)', 'P (mm)', 'I (mm/h)', 'ΣP (mm)',
                          'ΣEi (mm)', 'Escorrentía Ei (mm)', 'Coeficiente Ci (adim.)')

SNCZI_DURATION_WARNING = (
    'Para cuencas de tamaño >50 km² el escenario D=Tc no necesariamente es '
    'el más desfavorable como ocurre en el Método Racional.'
)

DEFAULT_CONFIG = {
    'version': 4, 'duration_mode': 'tc', 'duration_hours': None,
    'block_count': 10, 'block_minutes': None,
    'pattern': PATTERNS[0][0], 'antecedent_moisture': 'normal', 'labels': True, 'grid': True,
    'show_accumulated': True, 'show_scs_runoff': False, 'show_runoff_coefficient': False,
    'show_precipitation': True, 'show_threshold': True, 'ordinate': 'precipitation',
    'pluviogram_table_expanded': True, 'idf_table_expanded': False,
    'idf_style': {'color': '#207caa', 'width': 2., 'line_style': 'dashed'},
    'block_style': {'color': '#4b9dc1', 'width': 2., 'line_style': 'dashed'},
}

RUNOFF_BAR_COLOR = '#ef6b64'
RUNOFF_CUMULATIVE_COLOR = '#8b0000'
THRESHOLD_COLOR = '#ffeb00'
RUNOFF_SEPARATOR_COLOR = '#2166a5'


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


class _CompactDoubleSpinBox(QDoubleSpinBox):
    """Format the editor compactly without rounding the calculation state."""
    def __init__(self, sample, parent=None):
        super().__init__(parent)
        self._width_sample = sample
        self.setDecimals(12)
        locale = QLocale(QLocale.Spanish, QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
        self.setLocale(locale)
        self.setKeyboardTracking(False)

    def validate(self, text, position):
        # A decimal point from the keypad or clipboard must not be read as
        # the Spanish thousands separator (e.g. 3.5 becoming 35 hours).
        return super().validate(text.replace('.', ','), position)

    def valueFromText(self, text):
        return super().valueFromText(text.replace('.', ','))

    def keyPressEvent(self, event):
        super().keyPressEvent(event)
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            # Confirm the number without activating the dialog's default button.
            event.accept()

    def textFromValue(self, value):
        text = self.locale().toString(value, 'f', self.decimals())
        return text.rstrip('0').rstrip(self.locale().decimalPoint())

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(self.fontMetrics().horizontalAdvance(self._width_sample) + 28, hint.height())

    def minimumSizeHint(self):
        return self.sizeHint()


class _DurationHoursSpinBox(_CompactDoubleSpinBox):
    steps_requested = pyqtSignal(int)

    def stepBy(self, steps):
        # The owner uses its exact hours and an integer minute offset, so
        # repeated stepping never feeds the rounded display back into D.
        self.steps_requested.emit(steps)


class _SingleLinePatternCombo(QComboBox):
    """Keep the complete pattern names in the popup and tooltip."""
    compact = False
    _compact_labels = {'alternating': 'Alternos · central', 'early': 'Alternos · 25 %',
                       'late': 'Alternos · 75 %'}

    def compact_text(self, index):
        return self._compact_labels.get(self.itemData(index), self.itemText(index))

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        rect = self.style().subControlRect(QStyle.CC_ComboBox, option,
                                          QStyle.SC_ComboBoxEditField, self)
        text = self.compact_text(self.currentIndex()) if self.compact else self.currentText()
        option.currentText = self.fontMetrics().elidedText(text, Qt.ElideRight,
                                                         max(0, rect.width() - 3))
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)


class _HorizontalControlArea(QScrollArea):
    """Fit the control groups after wrapping, allowing overflow only as a last resort."""
    def __init__(self, content, parent=None):
        super().__init__(parent)
        self.setFrameShape(QScrollArea.NoFrame)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setWidget(content)
        self._fitting = False
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.timeout.connect(self.fit_contents)
        content.installEventFilter(self)

    def fit_contents(self):
        if self._fitting:
            return
        self._fitting = True
        try:
            minimum = self.widget().layout().minimumSize()
            self.widget().setMinimumSize(minimum)
            scrollbar = (self.horizontalScrollBar().sizeHint().height()
                         if minimum.width() > self.width() else 0)
            height = minimum.height() + scrollbar
            if self.minimumHeight() != height:
                self.setFixedHeight(height)
        finally:
            self._fitting = False

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.LayoutRequest, QEvent.FontChange, QEvent.StyleChange):
            self._fit_timer.start(0)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_contents()


class _PlotControls(QWidget):
    """Full-width event summary above a single, left-aligned selector row."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._parts = ()
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(2, 1)

    def set_controls(self, label, selector, accumulated, summary):
        self.label, self.selector, self.accumulated = label, selector, accumulated
        self._caption = label.text()
        label.setToolTip(self._caption)
        self.summary = summary
        # We insert the line breaks ourselves. Qt's word-wrapped size hint
        # otherwise reserves the height of a much narrower label on resize.
        summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        summary.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        grid = self.layout()
        grid.addWidget(summary, 0, 0, 1, 3)
        for column, control in enumerate((label, selector, accumulated)):
            grid.addWidget(control, 1, column, Qt.AlignLeft | Qt.AlignVCenter)

    def set_summary(self, *parts):
        self._parts = parts
        self.summary.setVisible(bool(parts))
        self.fit_contents()

    def fit_contents(self):
        if not hasattr(self, 'summary'):
            return
        # On very narrow screens shorten the caption, keeping the combo's
        # units and the checkbox fully readable on the same line.
        available = (self.width() - 2 * self.layout().horizontalSpacing()
                     - max(self.selector.minimumWidth(), self.selector.sizeHint().width())
                     - self.accumulated.sizeHint().width())
        self.label.setText(self._caption if self.label.fontMetrics().horizontalAdvance(
            self._caption) + 2 <= available else 'Tipo')
        if not self._parts:
            return
        p, po, e, start, c = self._parts
        margins = self.summary.contentsMargins()
        width = self.width() - margins.left() - margins.right()
        fm = self.summary.fontMetrics()
        alternatives = (
            (f'Precipitación total: {p}; Umbral de escorrentía: {po}.',
             f'Escorrentía total: {e}; {start}. Coeficiente de escorrentía: {c}.'),
            (f'Precipitación total: {p}; Umbral: {po}.',
             f'Escorrentía total: {e}; {start}.', f'Coeficiente de escorrentía: {c}.'),
            (f'{p} · {po}', f'{e} · {start}', c),
            (p, po, e, start, c),
        )
        for lines in alternatives:
            if max(fm.horizontalAdvance(line) for line in lines) <= width:
                break
        self.summary.setText('\n'.join(lines))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_contents()


class _StormPlot(QWidget):
    """Small QPainter chart with wheel zoom, drag pan and vector export."""
    view_changed = pyqtSignal()
    compact_axes = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.empty_message = 'Las gráficas se actualizarán con los datos del Método racional.'
        self.grid = True
        self.style = deepcopy(DEFAULT_CONFIG['idf_style'])
        self._view = None
        self._full_view = (0., 1.)
        self._drag = None
        self.setMinimumSize(0, 200)
        self.setMaximumHeight(224)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip('Rueda: ampliar. Arrastrar: desplazar. Doble clic: restablecer vista.')

    def sizeHint(self):
        return QSize(500, 224)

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
        top, bottom = (25, 11) if self.compact_axes else (31, 20)
        return QRectF(left, top, max(1, self.width() - left - right),
                      max(1, self.height() - top - metrics.height() * 2 - bottom))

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
                             self.empty_message)
        else:
            self._draw(painter)
        painter.restore()

    _tick_text = staticmethod(_compact)

    def _axes(self, painter, ticks, maximum, ytitle, xticks, xtitle):
        rect = self.plot_rect()
        metrics = self.fontMetrics()
        h = metrics.height()
        y_tick_left, y_tick_right = (0, 4) if self.compact_axes else (20, 7)
        x_tick_gap, x_title_gap = (2, 4) if self.compact_axes else (4, 8)
        for value in ticks:
            y = rect.bottom() - value / maximum * rect.height()
            if self.grid:
                painter.setPen(QPen(QColor('#e4ebef'), 1))
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor('#405768'))
            painter.drawText(QRectF(y_tick_left, y - h / 2, rect.left() - y_tick_left - y_tick_right, h),
                             Qt.AlignRight | Qt.AlignVCenter, self._tick_text(value))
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
            painter.drawText(QRectF(x - half - 2, rect.bottom() + x_tick_gap, 2 * half + 4, h),
                             Qt.AlignCenter, text)
        painter.setPen(QPen(QColor('#8298a7'), 1))
        painter.drawRect(rect)
        painter.drawText(QRectF(rect.left(), rect.bottom() + h + x_title_gap, rect.width(), h),
                         Qt.AlignCenter, xtitle)
        title_x = 13
        if self.compact_axes:
            tick_width = max((metrics.horizontalAdvance(self._tick_text(value)) for value in ticks), default=0)
            title_x = max(h / 2 + 1, rect.left() - y_tick_right - tick_width - h / 2 - 3)
        title_span = rect.height() + (0 if self.compact_axes else 30)
        painter.save()
        painter.translate(title_x, rect.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-title_span / 2, -h / 2, title_span, h),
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
    """Interactive rainfall, runoff increments, cumulative curves and Ci points."""
    interval_selected = pyqtSignal(int)
    legend_toggled = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.ordinate = 'precipitation'
        self.show_accumulated = True
        self.show_scs_runoff = False
        self.show_runoff_coefficient = False
        self.show_precipitation = True
        self.show_threshold = True
        self.runoff = None
        self.scs_runoff = ()
        self.selected_interval = -1
        self.style = deepcopy(DEFAULT_CONFIG['block_style'])
        self.setAccessibleName('Pluviograma sintético por bloques')
        self.setAccessibleDescription(
            'Pulsa un intervalo para marcarlo en la tabla. Pulsa una entrada '
            'de la leyenda para mostrar u ocultar su serie.')

    def set_result(self, result):
        self._full_view = (0., result.duration_minutes if result else 1.)
        if result is not self.result:
            self.selected_interval = -1
        if result is None:
            self.runoff = None
            self.scs_runoff = ()
        super().set_result(result)

    def set_runoff(self, runoff):
        self.runoff = runoff
        self.scs_runoff = runoff.incremental_mm if runoff is not None else ()
        self.updateGeometry()
        self.update()

    def select_interval(self, index):
        index = index if self.result is not None and 0 <= index < len(self.result.blocks) else -1
        if index != self.selected_interval:
            self.selected_interval = index
            self.update()

    def _show_runoff_bars(self):
        return self.runoff is not None and self.show_scs_runoff

    def _runoff_bar_value(self, depth_mm, row=None):
        # Use the same exact interval as the rain bars. The table and
        # cumulative curves always retain the original depths in mm.
        if self.ordinate == 'intensity':
            minutes = (self.result.config.block_minutes if row is None else
                       row.end_minutes - row.start_minutes)
            return depth_mm / (minutes / 60.)
        return depth_mm

    def _show_coefficients(self):
        return self.runoff is not None and self.show_runoff_coefficient

    def _show_cumulative_curves(self):
        return (self.show_accumulated and not self._show_coefficients()
                and (self.show_precipitation or self._show_runoff_bars()))

    def _right_margin(self):
        return (max(42, self.fontMetrics().horizontalAdvance('0,0000') + self.fontMetrics().height() + 8)
                if self._show_cumulative_curves() or self._show_coefficients() else 24)

    @staticmethod
    def _tick_text(value):
        # A step such as 0.025 or 0.0025 must remain distinct on either axis.
        if 0 < value < .001:
            return format_decimal(value, '.1e').replace(',0e', 'e').replace('e-0', 'e-')
        return format_decimal(value, '.5g')

    def legend_items(self):
        """Return hit rectangles, wrapping labels on narrow screens."""
        entries = [('precipitation', self.style['color'],
                    'Precipitación (Pi)' if self.ordinate == 'precipitation' else 'Intensidad (Ii)',
                    'bar', self.show_precipitation, True)]
        if self.runoff is not None:
            entries += [('runoff', RUNOFF_BAR_COLOR, 'Escorrentía (Ei)', 'bar',
                         self._show_runoff_bars(), True),
                        ('threshold', THRESHOLD_COLOR,
                         'Umbral Po' if self.compact_axes else 'Umbral de escorrentía (Po)', 'point',
                         self.show_threshold, self.runoff.onset_index is not None),
                        ('coefficient', '#000000',
                         'Coeficiente Ci' if self.compact_axes else 'Coeficiente de escorrentía (Ci)', 'point',
                         self._show_coefficients(), True)]
        metrics = self.fontMetrics()
        height = metrics.height() + 5
        x, y = 6, 3
        placed = []
        for key, color, label, kind, visible, available in entries:
            width = metrics.horizontalAdvance(label) + 22
            if x > 6 and x + width > self.width() - 3:
                x, y = 6, y + height
            placed.append((QRectF(x, y, width, height), key, color, label, kind, visible, available))
            x += width + 5
        return placed

    def plot_rect(self):
        rect = super().plot_rect()
        legends = self.legend_items()
        if legends:
            top = max(rect.top(), legends[-1][0].bottom() + (2 if self.compact_axes else 4))
            rect.setTop(min(top, rect.bottom() - 1))
        return rect

    def _draw_legend(self, painter):
        for box, key, color, label, kind, visible, available in self.legend_items():
            painter.save()
            painter.setOpacity(1.0 if visible and available else .4)
            painter.setPen(QPen(QColor('#333333' if kind == 'point' else color), 1))
            painter.setBrush(QColor(color))
            if kind == 'bar':
                painter.drawRect(QRectF(box.left() + 1, box.center().y() - 4, 10, 8))
            else:
                painter.drawEllipse(QPointF(box.left() + 6, box.center().y()), 4, 4)
            painter.setPen(QColor('#344c5a'))
            painter.drawText(box.adjusted(15, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, label)
            painter.restore()

    def _axis_scales(self):
        """Scale only the visible series. Po marks a time, never a depth."""
        rows = self.result.blocks
        intensity = self.ordinate == 'intensity'
        peaks, totals = [], []
        left_title = ''
        if self.show_precipitation:
            peaks.append(max(row.intensity_mm_h if intensity else row.depth_mm for row in rows))
            totals.append(rows[-1].cumulative_mm)
            left_title = 'Intensidad (mm/h)' if intensity else 'Precipitación por bloque (mm)'
        if self._show_runoff_bars():
            peaks.append(max(self._runoff_bar_value(depth, row)
                             for depth, row in zip(self.runoff.incremental_mm, rows)))
            totals.append(self.runoff.total_mm)
            if intensity:
                left_title = ('Intensidad (mm/h)' if self.show_precipitation
                              else 'Intensidad de escorrentía (mm/h)')
            else:
                left_title = ('Precipitación y escorrentía (mm)' if self.show_precipitation
                              else 'Escorrentía por bloque (mm)')
        # A zero series needs a readable range. Without bars, leave the time
        # grid available for the independent Ci points and the onset marker.
        maximum, ticks = _limits(max(peaks) * 1.12 or 1.) if peaks else (1., ())
        if self._show_coefficients():
            peak_ci = max(self.runoff.interval_coefficients)
            right, right_ticks = _limits(min(1., peak_ci * 1.04) or 1.)
            right_title = 'Coef. Escorrentía Ci (adim.)'
        elif self._show_cumulative_curves():
            right, right_ticks = _limits(max(totals) * 1.04 or 1.)
            right_title = 'Acumulada (mm)'
        else:
            right, right_ticks, right_title = None, (), ''
        return (maximum, ticks, left_title), (right, right_ticks, right_title)

    def _time_ticks(self):
        rows = self.result.blocks
        end = self.result.duration_minutes
        step = max(1, math.ceil(len(rows) / max(3, self.width() // 55)))
        positions = [rows[index].start_minutes for index in range(0, len(rows), step)]
        if not self.compact_axes:
            return [(minute, _compact(minute)) for minute in (*positions, end)]
        low, high = self.view
        unique = {}
        for minute in positions:
            if low <= minute <= high:
                unique.setdefault(str(math.floor(minute + .5)), minute)
        if low <= end <= high:
            label = str(math.floor(end + .5))
            if label != '0' or label not in unique:
                unique[label] = end
        return [(minute, label) for label, minute in unique.items()]

    def _draw(self, painter):
        rows = self.result.blocks
        if not rows:
            return
        key = 'intensity_mm_h' if self.ordinate == 'intensity' else 'depth_mm'
        show_runoff = self._show_runoff_bars()
        show_ci = self._show_coefficients()
        show_accumulated = self._show_cumulative_curves()
        (maximum, ticks, ytitle), (secondary_max, secondary_ticks, secondary_title) = self._axis_scales()
        rect = self.plot_rect()
        metrics = self.fontMetrics()
        if metrics.horizontalAdvance(ytitle) > rect.height():
            if self.ordinate == 'intensity':
                ytitle = 'I (mm/h)' if self.show_precipitation else 'I esc. (mm/h)'
            elif show_runoff:
                if self.show_precipitation:
                    ytitle = 'P/E (mm)' if self.compact_axes else 'Pi y Ei (mm)'
                else:
                    ytitle = 'Ei (mm)'
            else:
                ytitle = 'P (mm)' if self.compact_axes else 'P por bloque (mm)'
        if metrics.horizontalAdvance(secondary_title) > rect.height():
            if show_ci:
                secondary_title = 'Ci (adim.)'
            elif self.compact_axes:
                cumulative = 'ΣP/ΣE' if show_runoff and self.show_precipitation else ('ΣE' if show_runoff else 'ΣP')
                secondary_title = f'{cumulative} (mm)'
        if self.compact_axes:
            ytitle = metrics.elidedText(ytitle, Qt.ElideRight, int(rect.height()))
            secondary_title = metrics.elidedText(secondary_title, Qt.ElideRight, int(rect.height()))
        self._axes(painter, ticks, maximum, ytitle, self._time_ticks(), 'Tiempo (min)')
        h = metrics.height()
        decimals = 1 if self.compact_axes else 2
        painter.save()
        painter.setClipRect(rect.adjusted(-5, -5, 5, 5))
        selection = None
        for index, row in enumerate(rows):
            x1, x2 = self._x(row.start_minutes), self._x(row.end_minutes)
            width = max(0, x2 - x1)
            height = getattr(row, key) / maximum * rect.height()
            bar = QRectF(x1, rect.bottom() - height, width, height)
            if index == self.selected_interval:
                selection = QRectF(x1, rect.top(), width, rect.height())
                painter.fillRect(selection, QColor(255, 214, 75, 58))
            if self.show_precipitation:
                painter.setBrush(QColor(self.style['color']))
                painter.setPen(QPen(QColor(self.style['color']).darker(120), .7))
                painter.drawRect(bar)
            e = self._runoff_bar_value(self.runoff.incremental_mm[index], row) if show_runoff else 0.
            runoff_bar = None
            if e > 0:
                runoff_height = e / maximum * rect.height()
                runoff_bar = QRectF(x1, rect.bottom() - runoff_height, width, runoff_height)
                painter.setBrush(QColor(RUNOFF_BAR_COLOR))
                painter.setPen(QPen(QColor(RUNOFF_BAR_COLOR).darker(120), .7))
                painter.drawRect(runoff_bar)
            rain_y = max(rect.top(), bar.top() - h - 3)
            if runoff_bar is not None:
                runoff_y = max(rect.top(), runoff_bar.top() - h - 2)
                if self.show_precipitation and runoff_y - rain_y < h + 1:
                    # The last blocks often have two very short bars. Stack
                    # their labels above them instead of crossing the axis.
                    if runoff_y >= rect.top() + h + 1:
                        rain_y = runoff_y - h - 1
                    else:
                        runoff_y = max(rain_y + h + 1, runoff_bar.top() + 1)
            if self.show_precipitation:
                text = _number(getattr(row, key), decimals)
                label_width = max(bar.width() + 4, self.fontMetrics().horizontalAdvance(text) + 5)
                painter.setPen(QColor('#284c60'))
                painter.drawText(QRectF((x1 + x2 - label_width) / 2, rain_y,
                                       label_width, h), Qt.AlignCenter, text)
            if runoff_bar is not None:
                text = _number(e, decimals)
                label_width = max(width + 4, self.fontMetrics().horizontalAdvance(text) + 5)
                painter.setPen(QColor(RUNOFF_CUMULATIVE_COLOR))
                painter.drawText(QRectF((x1 + x2 - label_width) / 2, runoff_y,
                                       label_width, h), Qt.AlignCenter, text)
        if show_accumulated:
            def curve(values, color):
                path = QPainterPath(QPointF(self._x(0), rect.bottom()))
                for row, value in zip(rows, values):
                    path.lineTo(QPointF(self._x(row.end_minutes),
                                       rect.bottom() - value / secondary_max * rect.height()))
                painter.setPen(QPen(QColor(color), 2., Qt.DashLine))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)

            if self.show_precipitation:
                curve((row.cumulative_mm for row in rows), QColor(self.style['color']).darker(160))
            if show_runoff:
                curve(self.runoff.cumulative_mm, RUNOFF_CUMULATIVE_COLOR)
        if self.runoff is not None and self.show_threshold and self.runoff.onset_minutes is not None:
            painter.setPen(QPen(Qt.black, 1))
            painter.setBrush(QColor(THRESHOLD_COLOR))
            painter.drawEllipse(QPointF(self._x(self.runoff.onset_minutes), rect.bottom()), 4.5, 4.5)
        if show_ci:
            painter.setPen(QPen(Qt.black, 1))
            painter.setBrush(Qt.black)
            for row, e, coefficient in zip(rows, self.runoff.incremental_mm, self.runoff.interval_coefficients):
                if e > 0:
                    painter.drawEllipse(QPointF(self._x(row.start_minutes),
                                       rect.bottom() - coefficient / secondary_max * rect.height()), 3.5, 3.5)
        if selection is not None:
            painter.setPen(QPen(QColor('#a27912'), 1.5))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(selection)
        painter.restore()
        self._draw_legend(painter)
        if secondary_max is not None:
            tick_width = self._right_margin() - h - 5
            title_x = rect.right() + self._right_margin() - h / 2 - 2
            if self.compact_axes:
                actual_width = max((metrics.horizontalAdvance(self._tick_text(value))
                                    for value in secondary_ticks), default=0)
                tick_width = max(tick_width, actual_width)
                title_x = min(title_x, rect.right() + actual_width + h / 2 + 6)
            for value in secondary_ticks:
                y = rect.bottom() - value / secondary_max * rect.height()
                painter.setPen(QColor('#405768'))
                painter.drawText(QRectF(rect.right() + 3, y - h / 2, tick_width, h),
                                 Qt.AlignLeft | Qt.AlignVCenter, self._tick_text(value))
            painter.save()
            painter.translate(title_x, rect.center().y())
            painter.rotate(-90)
            title_span = rect.height() + (0 if self.compact_axes else 40)
            painter.drawText(QRectF(-title_span / 2, -h / 2, title_span, h),
                             Qt.AlignCenter, secondary_title)
            painter.restore()

    def _index_at(self, position):
        if self.result is None or not self.plot_rect().contains(position):
            return None
        low, high = self.view
        minute = low + (position.x() - self.plot_rect().left()) / self.plot_rect().width() * (high - low)
        for index, row in enumerate(self.result.blocks):
            if row.start_minutes <= minute < row.end_minutes:
                return index
        if math.isclose(minute, self.result.duration_minutes, rel_tol=1e-10):
            return len(self.result.blocks) - 1
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.result is not None:
            for box, key, _color, _label, _kind, _visible, available in self.legend_items():
                if available and box.contains(event.pos()):
                    self.legend_toggled.emit(key)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        drag = self._drag
        if event.button() == Qt.LeftButton and drag is not None:
            if (event.pos() - drag[0]).manhattanLength() <= 4:
                index = self._index_at(event.pos())
                if index is not None:
                    self.select_interval(index)
                    self.interval_selected.emit(index)
        super().mouseReleaseEvent(event)

    def _hover(self, event):
        if self.result is None:
            return
        for box, key, _color, label, _kind, visible, available in self.legend_items():
            if available and box.contains(event.pos()):
                self.setCursor(Qt.PointingHandCursor)
                tip = ('Ocultar ' if visible else 'Mostrar ') + label
                if key == 'runoff' and self.ordinate == 'intensity':
                    tip += '\nLas barras rojas muestran la intensidad de escorrentía en mm/h.'
                if key == 'coefficient':
                    tip += '\nCi = Ei/Pi. Se representa al inicio del intervalo y comparte el eje con la acumulada.'
                QToolTip.showText(event.globalPos(), tip, self)
                return
        self.unsetCursor()
        index = self._index_at(event.pos())
        if index is None:
            return
        row = self.result.blocks[index]
        details = (f"Bloque {row.index}: {_compact(row.start_minutes)}–{_compact(row.end_minutes)} min\n"
                   f"P = {_number(row.depth_mm)} mm; I = {_number(row.intensity_mm_h)} mm/h\n"
                   f"∑P = {_number(row.cumulative_mm)} mm")
        if self.runoff is not None:
            details += (f"\nEi = {_number(self.runoff.incremental_mm[index])} mm; "
                        f"∑Ei = {_number(self.runoff.cumulative_mm[index])} mm; "
                        f"Ci = {_number(self.runoff.interval_coefficients[index])}")
            if self.ordinate == 'intensity' and self._show_runoff_bars():
                rate = self._runoff_bar_value(self.runoff.incremental_mm[index], row)
                details += f"\nIntensidad de escorrentía = {_number(rate)} mm/h"
            if index == self.runoff.onset_index:
                details += f"\nPo = {_number(self.runoff.threshold_mm)} mm · Inicio de escorrentía"
        QToolTip.showText(event.globalPos(), details, self)


class _RunoffColumnDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        if index.column() in (5, 7):
            painter.save()
            painter.setPen(QPen(QColor(RUNOFF_SEPARATOR_COLOR), 2))
            painter.drawLine(option.rect.left() + 1, option.rect.top(),
                             option.rect.left() + 1, option.rect.bottom())
            painter.restore()


class _RunoffHeader(QHeaderView):
    def paintSection(self, painter, rect, index):
        painter.save()
        super().paintSection(painter, rect, index)
        painter.restore()
        if index in (5, 7):
            painter.save()
            painter.setPen(QPen(QColor(RUNOFF_SEPARATOR_COLOR), 2))
            painter.drawLine(rect.left() + 1, rect.top(), rect.left() + 1, rect.bottom())
            painter.restore()


class StormBlocksWidget(QWidget):
    """Linked design-storm controls and plots for either basin analysis."""
    changed = pyqtSignal()
    result_changed = pyqtSignal()
    export_requested = pyqtSignal()

    def __init__(self, parent=None, *, show_scs_runoff=False):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXStormBlocks')
        self._show_scs_runoff = show_scs_runoff
        self._show_runoff_coefficient = False
        self.inputs = None
        self._input_message = ''
        self._source_context = 'rational'
        self._disposed = False
        self.result = None
        self._restoring = False
        self._syncing_duration = False
        self._fitting = False
        self._arranged_key = None
        self._configuration = deepcopy(DEFAULT_CONFIG)
        self._custom_duration_hours = None
        self._duration_step_origin = None
        self._duration_step_count = 0
        self._duration_config = None
        self._duration_hours_value = None
        self._block_minutes_exact = None
        self._duration_error = ''
        self._grid = True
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

        self.source_label = QLabel(self)
        self.source_label.setWordWrap(True)
        self.source_label.setToolTip(FORMULA_DESCRIPTION)
        self.main_layout.addWidget(self.source_label)
        self.inputs_label = QLabel(self)
        self.inputs_label.setWordWrap(True)
        self.inputs_label.setTextFormat(Qt.PlainText)
        self.main_layout.addWidget(self.inputs_label)
        self.summary_label = QLabel(self)
        self.summary_label.setWordWrap(True)
        self.main_layout.addWidget(self.summary_label)

        self.controls = QWidget(self)
        self._control_rows = QBoxLayout(QBoxLayout.LeftToRight, self.controls)
        self._control_rows.setContentsMargins(0, 0, 0, 0)
        self._control_rows.setSpacing(4)
        self.controls_layout = QGridLayout()
        choices = self._choice_layout = QGridLayout()
        for grid in (self.controls_layout, choices):
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(4)
            grid.setVerticalSpacing(3)
            grid.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            self._control_rows.addLayout(grid)
        self._control_rows.addStretch(1)
        self.duration_label = QLabel('Duración: D (h)', self.controls)
        self.duration_heading = QWidget(self.controls)
        duration_heading_layout = QHBoxLayout(self.duration_heading)
        duration_heading_layout.setContentsMargins(0, 0, 0, 0)
        duration_heading_layout.setSpacing(2)
        self.duration_warning = QToolButton(self.duration_heading)
        self.duration_warning.setObjectName('HidroCAUMAXSNCZIDurationWarning')
        self.duration_warning.setIcon(self.style().standardIcon(QStyle.SP_MessageBoxWarning))
        self.duration_warning.setIconSize(QSize(16, 16))
        self.duration_warning.setFixedSize(20, 20)
        self.duration_warning.setAutoRaise(True)
        self.duration_warning.setToolTip('<qt>' + escape(SNCZI_DURATION_WARNING) + '</qt>')
        self.duration_warning.setAccessibleName('Advertencia sobre duración D=Tc')
        self.duration_warning.setAccessibleDescription(SNCZI_DURATION_WARNING)
        self.duration_warning.clicked.connect(self._show_duration_warning)
        self.duration_warning.hide()
        duration_heading_layout.addWidget(self.duration_label, 1, Qt.AlignTop)
        duration_heading_layout.addWidget(self.duration_warning, 0, Qt.AlignTop)
        self.count_label = QLabel('N.º bloques', self.controls)
        self.count_label.setWordWrap(False)
        self.minutes_label = QLabel('Δt (min)', self.controls)
        self.pattern_label = QLabel('Patrón temporal', self.controls)
        self.moisture_label = QLabel('Humedad Antecedente', self.controls)
        self.duration_controls = QWidget(self.controls)
        duration_layout = QHBoxLayout(self.duration_controls)
        duration_layout.setContentsMargins(0, 0, 0, 0)
        duration_layout.setSpacing(4)
        duration_layout.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.duration_mode_combo = QComboBox(self.duration_controls)
        self.duration_mode_combo.setObjectName('HidroCAUMAXStormDurationMode')
        self.duration_mode_combo.addItem('Tc', 'tc')
        self.duration_mode_combo.addItem('Otra (h)', 'custom')
        self.duration_mode_combo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.duration_hours = _DurationHoursSpinBox('24,000000 h', self.duration_controls)
        self.duration_hours.setObjectName('HidroCAUMAXStormDurationHours')
        # Invalid saved drafts remain editable and visible; the engine checks
        # the 24-hour limit instead of silently clamping the displayed hours.
        self.duration_hours.setRange(0., 1e9)
        self.duration_hours.setSpecialValueText('—')
        self.duration_hours.setSuffix(' h')
        self.duration_hours.setSingleStep(1 / 60)
        self.duration_hours.setToolTip('Duración total en horas, hasta 24 h. Admite coma o punto decimal. '
                                       'Cada paso añade o resta un minuto (1/60 h).')
        duration_layout.addWidget(self.duration_mode_combo)
        duration_layout.addWidget(self.duration_hours)
        self.duration_hours.hide()
        self.block_count = QSpinBox(self.controls)
        self.block_count.setObjectName('HidroCAUMAXStormBlockCount')
        self.block_count.setRange(1, MAX_BLOCKS)
        self.block_count.setValue(10)
        self.block_count.setKeyboardTracking(False)
        self.block_count.setToolTip('Número de bloques. Al cambiar N, Δt = D/N conserva la duración total.')
        self.block_minutes = _CompactDoubleSpinBox('0,00', self.controls)
        self.block_minutes.setObjectName('HidroCAUMAXStormBlockMinutes')
        self.block_minutes.setDecimals(2)
        self.block_minutes.setRange(1e-12, 6e10)
        self.block_minutes.setSpecialValueText('—')
        self.block_minutes.setSingleStep(1.)
        self.block_minutes.setToolTip('Duración de cada bloque en minutos. Al editar Δt, se elige el número entero de bloques más próximo y se ajusta Δt = D/N para conservar exactamente D.')
        self._block_minutes_natural_width = self.block_minutes.sizeHint().width()
        self.pattern_combo = _SingleLinePatternCombo(self.controls)
        self.pattern_combo.setObjectName('HidroCAUMAXStormPattern')
        self.pattern_combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        for key, label in PATTERNS:
            self.pattern_combo.addItem(label, key)
        self.pattern_combo.setToolTip(self.pattern_combo.currentText())
        self.moisture_combo = QComboBox(self.controls)
        self.moisture_combo.setObjectName('HidroCAUMAXStormAntecedentMoisture')
        for key, label, factor in MOISTURE_OPTIONS:
            self.moisture_combo.addItem(label, key)
            tip = ('Po-II es el umbral básico del ráster o el introducido a mano.' if key == 'normal'
                   else f'Po de cálculo = {_number(factor, 4)} × Po-II.')
            self.moisture_combo.setItemData(self.moisture_combo.count() - 1, tip, Qt.ToolTipRole)
        for layout, column, label, control in (
                (self.controls_layout, 0, self.duration_label, self.duration_controls),
                (self.controls_layout, 1, self.count_label, self.block_count),
                (self.controls_layout, 2, self.minutes_label, self.block_minutes),
                (choices, 0, self.pattern_label, self.pattern_combo),
                (choices, 1, self.moisture_label, self.moisture_combo)):
            label.setWordWrap(False)
            label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            layout.addWidget(self.duration_heading if label is self.duration_label else label, 0, column)
            layout.addWidget(control, 1, column)
        self.duration_label.setBuddy(self.duration_mode_combo)
        self.count_label.setBuddy(self.block_count)
        self.minutes_label.setBuddy(self.block_minutes)
        self.pattern_label.setBuddy(self.pattern_combo)
        self.moisture_label.setBuddy(self.moisture_combo)
        self.controls_scroll = _HorizontalControlArea(self.controls, self)
        self.main_layout.addWidget(self.controls_scroll)
        self.runoff_controls = QWidget(self)
        self._runoff_conditions = QGridLayout(self.runoff_controls)
        self._runoff_conditions.setContentsMargins(0, 0, 0, 0)
        self._runoff_conditions.setHorizontalSpacing(5)
        self._runoff_conditions.setVerticalSpacing(3)
        self._runoff_conditions.setColumnStretch(2, 1)
        self.runoff_po_label = QLabel(self.runoff_controls)
        self.runoff_po_label.setWordWrap(True)
        self._runoff_conditions.addWidget(self.runoff_po_label, 1, 0, 1, 3)
        self.main_layout.addWidget(self.runoff_controls)
        self.status_label = QLabel(self)
        self.status_label.setWordWrap(True)
        self.status_label.setTextFormat(Qt.PlainText)
        self.main_layout.addWidget(self.status_label)
        self.runoff_comparison_label = QLabel(self)
        self.runoff_comparison_label.setObjectName('HidroCAUMAXRunoffComparison')
        self.runoff_comparison_label.setIndent(0)
        self.runoff_comparison_label.setTextFormat(Qt.PlainText)
        self.runoff_comparison_label.setStyleSheet(
            'QLabel { background: #eaf3fa; border: 1px solid #6f91ad; '
            'border-radius: 2px; padding: 1px 3px; }')
        self.runoff_comparison_label.hide()
        self._runoff_context = None
        self._runoff_data = None

        self.panels = QWidget(self)
        self.panels.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.panels_layout = QBoxLayout(QBoxLayout.TopToBottom, self.panels)
        self.panels_layout.setContentsMargins(0, 0, 0, 0)
        self.panels_layout.setSpacing(8)
        self.block_panel = self._panel('Pluviograma Sintético')
        self.idf_panel = self._panel('Función IDF (Intensidad-Duración-Frecuencia)')
        self.idf_plot = StormIdfPlot(self.idf_panel)
        self.block_plot = StormBlocksPlot(self.block_panel)
        self.idf_panel.layout().addWidget(self.idf_plot)

        self.block_controls = _PlotControls(self.block_panel)
        self.ordinate_label = QLabel('Tipo de gráfico', self.block_controls)
        self.ordinate_combo = QComboBox(self.block_controls)
        self.ordinate_combo.addItem('Pluviograma (mm)', 'precipitation')
        self.ordinate_combo.addItem('Hietograma (mm/h)', 'intensity')
        self.ordinate_label.setBuddy(self.ordinate_combo)
        self.accumulated_check = QCheckBox('Acumulada', self.block_controls)
        self.accumulated_check.setChecked(True)
        self.accumulated_check.setToolTip(
            'Muestra las curvas acumuladas de las series visibles. Comparte el eje derecho con Ci.')
        self._apply_compact_toolbar_font()
        self.block_controls.set_controls(self.ordinate_label, self.ordinate_combo,
                                         self.accumulated_check, self.runoff_comparison_label)
        self.block_panel.layout().addWidget(self.block_controls)
        self.block_panel.layout().addWidget(self.block_plot)
        self.main_layout.addWidget(self.panels)

        self.block_table_section = QWidget(self)
        self.idf_table_section = QWidget(self)
        self.idf_table = self._table(('Duración\n(min)', 'I\n(mm/h)', 'P\n(mm)'), self.idf_table_section)
        self.block_table = self._table(('Bloque', 'Intervalo\n(min)', 'P\n(mm)', 'I\n(mm/h)', 'ΣP\n(mm)'), self.block_table_section)
        self.block_table.setHorizontalHeader(_RunoffHeader(Qt.Horizontal, self.block_table))
        self.block_table.setItemDelegate(_RunoffColumnDelegate(self.block_table))
        self.block_table.horizontalHeader().setMinimumSectionSize(22)
        self.block_table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.block_table.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.block_table.horizontalHeaderItem(0).setToolTip('Número de bloque')
        self.block_table.horizontalHeaderItem(1).setToolTip('Intervalo de tiempo (min)')
        self.block_table.horizontalHeaderItem(4).setToolTip('Precipitación acumulada (mm)')
        self._copy_details_shortcut = QShortcut(QKeySequence.Copy, self.block_table)
        self._copy_details_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._copy_details_shortcut.activated.connect(self._copy_block_details)
        copy_details = QAction('Copiar tabla', self.block_table)
        copy_details.triggered.connect(lambda: self._copy_block_details(complete=True))
        self.block_table.addAction(copy_details)
        self.pluviogram_disclosure = self._disclosure(
            self.block_table_section, 'Detalles del cálculo', self.block_table)
        self.idf_disclosure = self._disclosure(
            self.idf_table_section, 'Valores de la curva IDF', self.idf_table)
        self.block_panel.layout().addWidget(self.block_table_section)
        self.idf_panel.layout().addWidget(self.idf_table_section)
        self.export_button = QPushButton('Exportar XLS', self)
        self.export_button.setFixedHeight(17)
        self.export_button.setStyleSheet('QPushButton { padding: 0px 5px; }')
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_requested.emit)
        self.main_layout.addWidget(self.export_button, alignment=Qt.AlignRight)
        self.block_export_button = QPushButton('Exportar XLS', self.block_table_section)
        self.block_export_button.setFixedHeight(17)
        self.block_export_button.setStyleSheet(self.export_button.styleSheet())
        self.block_export_button.setEnabled(False)
        self.block_export_button.clicked.connect(self.export_requested.emit)
        details_layout = self.block_table_section.layout()
        details_layout.removeWidget(self.pluviogram_disclosure)
        self._details_row = QHBoxLayout()
        self._details_row.setContentsMargins(0, 0, 0, 0)
        self._details_row.addWidget(self.pluviogram_disclosure, 1)
        self._details_row.addWidget(self.block_export_button, 0, Qt.AlignRight)
        details_layout.insertLayout(0, self._details_row)
        self.block_plot.interval_selected.connect(self._select_table_interval)
        self.block_table.itemSelectionChanged.connect(self._select_plot_interval)
        self.block_plot.legend_toggled.connect(self._toggle_legend)

        self.duration_mode_combo.currentIndexChanged.connect(self._duration_mode_changed)
        self.duration_hours.valueChanged.connect(self._duration_hours_changed)
        self.duration_hours.steps_requested.connect(self._step_duration_hours)
        self.block_count.valueChanged.connect(lambda: self._controls_changed('block_count'))
        self.block_minutes.valueChanged.connect(lambda: self._controls_changed('block_minutes'))
        self.duration_hours.editingFinished.connect(self._sync_duration_editors)
        self.block_minutes.editingFinished.connect(self._sync_duration_editors)
        self.pattern_combo.currentIndexChanged.connect(lambda: self._controls_changed('pattern'))
        self.moisture_combo.currentIndexChanged.connect(self._moisture_changed)
        self.ordinate_combo.currentIndexChanged.connect(self._presentation_changed)
        self.accumulated_check.toggled.connect(self._accumulation_mode_changed)
        self.set_source_context('rational')
        self._resolve_duration()
        self._arrange(670)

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
        self.panels_layout.addWidget(panel)
        return panel

    def _disclosure(self, section, title, table):
        section.setMinimumWidth(0)
        section.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        button = QToolButton(section)
        button.setText(title)
        button.setCheckable(True)
        expanded = title == 'Detalles del cálculo'
        button.setChecked(expanded)
        button.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        table.setVisible(expanded)
        layout.addWidget(button)
        layout.addWidget(table)

        def toggle(expanded):
            button.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
            table.setVisible(expanded)
            self._fit_block_columns()
            self.updateGeometry()
            if not self._restoring and not self._disposed:
                self.changed.emit()

        button.toggled.connect(toggle)
        return button

    def _table(self, headers, parent):
        table = QTableWidget(0, len(headers), parent)
        table.setHorizontalHeaderLabels(headers)
        table.setMinimumWidth(0)
        table.setFixedHeight(225)
        table.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        table.setStyleSheet('QHeaderView::section { background-color: #e6f2f7; }')
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.horizontalHeader().setMinimumSectionSize(22)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        table.verticalHeader().setMinimumSectionSize(18)
        table.verticalHeader().setDefaultSectionSize(18)
        table.setAlternatingRowColors(True)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        return table

    def set_inputs(self, values, message='', *, status=None, runoff_context=None):
        """Accept the active basin's A/Pd/Tc/I1Id; missing values stay missing."""
        if self._disposed:
            return
        values = deepcopy(values) if isinstance(values, dict) else None
        message = str(message or status or '')
        # The CAUMAX bridge republishes its inputs periodically, even while
        # the user is correcting an invalid D or the calculation is pending.
        if values == self.inputs and message == self._input_message:
            self.set_runoff_context(runoff_context)
            return
        mode = self.duration_mode_combo.currentData()
        duration_key = 'tc_10_85_h' if mode == DURATION_TC_L10_85 else 'concentration_time_h'
        previous_tc = (self.inputs or {}).get(duration_key)
        self.inputs = values
        self._input_message = message
        self._timer.stop()
        self._clear_result()
        self.set_runoff_context(runoff_context)
        self._update_input_label()
        if (previous_tc != (values or {}).get(duration_key)
                and (mode != 'custom' or self._custom_duration_hours is None)):
            self._resolve_duration('inputs')
        if message:
            self.status_label.setText(str(message))
            self.status_label.show()
            return
        missing = self._missing_inputs()
        if missing:
            self.status_label.setText(self._missing_message(missing))
            self.status_label.show()
        else:
            self.status_label.setText('Actualizando aguacero…')
            self.status_label.show()
            self._timer.start()

    def set_runoff_context(self, values):
        """Store the basic Po-II before the rational method applies βm and FT."""
        context = None
        if self._source_context == 'free_basin' and isinstance(values, dict):
            # SCS uses the selected basin's basic P₀. Its coefficient is
            # computed from the storm itself, independently of any IC-5.2 Qp.
            threshold = values.get('threshold_mm')
            if _finite(threshold, zero=True):
                context = {'coefficient': None, 'threshold_mm': float(threshold)}
        elif self._source_context == 'rational' and isinstance(values, dict):
            try:
                # Manual SCS can run with basic Po while βm, FT or rational C are pending.
                scs_only = (values.get('coefficient') is None
                            and (self.inputs or {}).get('manual_daily_intensity_mm_h') is not None)
                coefficient = None if scs_only else float(values.get('coefficient'))
                threshold = float(values.get('threshold_mm'))
                if ((scs_only or math.isfinite(coefficient) and coefficient >= 0)
                        and math.isfinite(threshold) and threshold >= 0):
                    context = {'coefficient': coefficient, 'threshold_mm': threshold}
            except (TypeError, ValueError, OverflowError):
                pass
        if context == self._runoff_context:
            return
        self._runoff_context = context
        self._update_scs_runoff()

    def _scs_runoff_available(self):
        return (self._source_context in ('rational', 'free_basin') and isinstance(self._runoff_context, dict)
                and _finite(self._runoff_context.get('threshold_mm'), zero=True))

    def _scs_runoff_values(self):
        return self._runoff_data.incremental_mm if self._runoff_data is not None else None

    def runoff_snapshot(self):
        """Export the effective Po and the runoff series currently displayed."""
        return self._runoff_data

    def _sync_block_table_columns(self, has_scs_runoff):
        table = self.block_table
        expected = 8 if has_scs_runoff else 5
        if table.columnCount() != expected:
            table.setColumnCount(expected)
        table.horizontalHeaderItem(4).setToolTip('Precipitación acumulada (mm)')
        if has_scs_runoff:
            for index, title, tip in (
                    (5, '∑Ei\n(mm)', 'Escorrentía acumulada SCS-MOPU hasta el final del intervalo.'),
                    (6, 'Escorrentía Eᵢ\n(mm)', 'Ei = ∑Ei − ∑E(i−1).'),
                    (7, 'Coef. Escorrentía\nCi (adim.)', 'Ci = Ei/Pi; cero si no hay escorrentía.')):
                header = QTableWidgetItem(title)
                header.setToolTip(tip)
                header.setTextAlignment(Qt.AlignCenter)
                table.setHorizontalHeaderItem(index, header)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)

    def _moisture_changed(self):
        if self._disposed or self._restoring:
            return
        # Switching the soil condition only changes runoff. Preserve the rain,
        # time step, graph zoom and interval selected by the user.
        self._update_scs_runoff()
        self.changed.emit()

    def _sync_runoff_visibility(self):
        available = self._runoff_data is not None
        self.block_plot.show_scs_runoff = available and self._show_scs_runoff
        self.block_plot.show_runoff_coefficient = available and self._show_runoff_coefficient

    def show_runoff_on_entry(self):
        """Show runoff when opening the synthetic rainfall page."""
        self._show_scs_runoff = True
        self._sync_runoff_visibility()
        self.block_plot.update()

    def _update_scs_runoff(self, refresh_table=True):
        available = self._scs_runoff_available()
        free = self._source_context == 'free_basin'
        tip = (self.moisture_combo.currentData(Qt.ToolTipRole)
               + '\nSCS utiliza el Po básico sin aplicar βm ni FT. El caudal racional conserva sus correcciones.')
        self.moisture_combo.setEnabled(free or self._source_context == 'rational')
        self._runoff_data = None
        base = self._runoff_context['threshold_mm'] if available else None
        threshold = None
        if available:
            try:
                threshold = antecedent_threshold_mm(base, self.moisture_combo.currentData())
                if self.result is not None:
                    self._runoff_data = storm_runoff(self.result.blocks, threshold)
                tip += f'\nPo-II = {_number(base)} mm · Po de cálculo = {_number(threshold)} mm'
            except (ValueError, TypeError, ArithmeticError):
                pass
        if not available and free:
            tip = 'Para calcular la escorrentía SCS, elige una capa con datos en Umbral Po.'
        elif not available:
            tip = 'Se necesita el umbral básico Po del Método racional.'
        if free:
            basic_text = f'{_number(base)} mm' if base is not None else '—'
            effective_text = f'{_number(threshold)} mm' if threshold is not None else '—'
            self.runoff_po_label.setText(f'Po básico: {basic_text} · Po de cálculo: {effective_text}')
            if self.result is not None:
                status = (tip if not available else 'No se pudo calcular la escorrentía SCS.'
                          if self._runoff_data is None else '')
                self.status_label.setText(status)
                self.status_label.setVisible(bool(status))
        self.moisture_combo.setToolTip(tip)
        self.moisture_label.setToolTip(tip)
        self._sync_runoff_visibility()
        self.block_plot.set_runoff(self._runoff_data)
        if self.result is not None and refresh_table:
            self._fill_tables()
        else:
            self._sync_block_table_columns(self._runoff_data is not None)
        self._update_runoff_comparison()

    def _update_runoff_comparison(self):
        data = self._runoff_data
        if data is None or self.result is None:
            self.runoff_comparison_label.clear()
            self.block_controls.set_summary()
            return
        onset = ('sin escorrentía' if data.onset_minutes is None else
                 f't = {_number(data.onset_minutes)} min')
        self.block_controls.set_summary(
            f'P = {_number(data.rainfall_mm)} mm', f'Po = {_number(data.threshold_mm)} mm',
            f'E = {_number(data.total_mm)} mm', f'Inicio: {onset}',
            f'C = {_number(data.event_coefficient, 3)} ({_number(100 * data.event_coefficient, 2)} %)')
        self.runoff_comparison_label.setToolTip(
            't es el comienzo del primer intervalo con Ei > 0. '
            'La escorrentía SCS-MOPU corresponde al aguacero completo de duración D; C = E/P.')

    def _select_table_interval(self, index):
        table = self.block_table
        if 0 <= index < table.rowCount():
            if self._source_context == 'free_basin':
                table.selectionModel().setCurrentIndex(
                    table.model().index(index, 0), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
            else:
                table.selectRow(index)
            item = table.item(index, 0)
            if item is not None:
                table.scrollToItem(item)

    def _select_plot_interval(self):
        table = self.block_table
        if self._source_context == 'free_basin':
            selected = table.selectedIndexes()
            current = table.currentIndex()
            if current in selected:
                self.block_plot.select_interval(current.row())
                return
        else:
            selected = table.selectionModel().selectedRows()
        self.block_plot.select_interval(selected[0].row() if selected else -1)

    def _copy_block_details(self, *, complete=False):
        table = self.block_table
        if not table.rowCount():
            return
        cells = {(index.row(), index.column()) for index in table.selectedIndexes()}
        if cells and not complete:
            selected_rows, selected_columns = zip(*cells)
            rows = range(min(selected_rows), max(selected_rows) + 1)
            columns = range(min(selected_columns), max(selected_columns) + 1)
        else:
            cells = set()
            rows = range(table.rowCount())
            columns = range(table.columnCount())
        headers = [_BLOCK_DETAILS_HEADERS[column] for column in columns]
        lines = ['\t'.join(headers)]
        lines.extend('\t'.join(table.item(row, column).text() if not cells or (row, column) in cells else ''
                               for column in columns) for row in rows)
        QApplication.clipboard().setText('\n'.join(lines))

    def _accumulation_mode_changed(self, checked):
        if checked:
            self._show_runoff_coefficient = False
        self._presentation_changed()

    def _toggle_legend(self, key):
        if key == 'precipitation':
            self.block_plot.show_precipitation = not self.block_plot.show_precipitation
        elif key == 'threshold':
            self.block_plot.show_threshold = not self.block_plot.show_threshold
        elif key == 'runoff':
            self._show_scs_runoff = not self._show_scs_runoff
        elif key == 'coefficient':
            self._show_runoff_coefficient = not self._show_runoff_coefficient
            if self._show_runoff_coefficient:
                with QSignalBlocker(self.accumulated_check):
                    self.accumulated_check.setChecked(False)
        self._presentation_changed()

    def set_source_context(self, context):
        """Name the supplied data without implying a native dialog in SNCZI."""
        if self._disposed:
            return
        if context not in ('rational', 'snczi', 'free_basin'):
            raise ValueError('Contexto de aguacero desconocido.')
        if context != self._source_context:
            self._runoff_context = None
            if self._source_context == 'free_basin':
                self._set_duration_controls_font(QFont())
                self._choice_layout.addWidget(self.moisture_label, 0, 1)
                self._choice_layout.addWidget(self.moisture_combo, 1, 1)
            if context == 'free_basin':
                self._runoff_conditions.addWidget(self.moisture_label, 0, 0)
                self._runoff_conditions.addWidget(self.moisture_combo, 0, 1)
        self._source_context = context
        free = context == 'free_basin'
        self.block_plot.compact_axes = free
        self._basin_label = 'cuenca de cierre libre' if free else 'cuenca SNCZI'
        margin = 0 if free else 7
        self.block_panel.layout().setContentsMargins(margin, margin, margin, margin)
        self.block_panel.setStyleSheet('QGroupBox { border: none; }' if free else '')
        self.export_button.setVisible(not free)
        self.block_export_button.setVisible(not free)
        self.block_table.setSelectionBehavior(QAbstractItemView.SelectItems if free else QAbstractItemView.SelectRows)
        self.block_table.setSelectionMode(QAbstractItemView.ExtendedSelection if free else QAbstractItemView.SingleSelection)
        self._copy_details_shortcut.setEnabled(free)
        self.block_table.setContextMenuPolicy(Qt.ActionsContextMenu if free else Qt.DefaultContextMenu)
        self.runoff_controls.setVisible(free)
        self.moisture_label.setText('Humedad antecedente' if free else 'Humedad Antecedente')
        self.pluviogram_disclosure.setStyleSheet('QToolButton { padding: 1px 3px; }' if free else '')
        self.block_table_section.layout().setSpacing(2 if free else 3)
        self._details_row.setAlignment(self.block_export_button, Qt.AlignRight | Qt.AlignVCenter
                                       if free else Qt.AlignRight)
        duration_combo = self.duration_mode_combo
        alternative = duration_combo.findData(DURATION_TC_L10_85)
        tooltip = 'Tc usa el tiempo de concentración del curso principal completo.'
        if free:
            if alternative < 0:
                duration_combo.insertItem(1, 'Tc [L10-85]', DURATION_TC_L10_85)
            tooltip += ' Tc [L10-85] usa el tiempo calculado para ese tramo del curso principal.'
        elif alternative >= 0:
            if duration_combo.currentIndex() == alternative:
                duration_combo.setCurrentIndex(duration_combo.findData('tc'))
            duration_combo.removeItem(alternative)
        duration_combo.setToolTip(tooltip + ' Otra permite indicar la duración total en horas.')
        self.duration_warning.setVisible(context == 'snczi')
        self._arranged_key = None
        self._arrange(self.width())
        self.source_label.setText(f'IDF genérica 5.2-IC (Fa) · Datos de la {self._basin_label}'
                                  if context == 'snczi' else 'IDF genérica 5.2-IC')
        empty = ('Las gráficas se actualizarán con los datos del Método racional.'
                 if context == 'rational' else f'Las gráficas se actualizarán con los datos de la {self._basin_label}.')
        for plot in (self.idf_plot, self.block_plot):
            plot.empty_message = empty
            plot.update()
        self._update_input_label()
        self._update_runoff_comparison()
        self._update_scs_runoff()
        if self.result is None and not self._input_message and self._missing_inputs():
            self.status_label.setText(self._missing_message(self._missing_inputs()))
            self.status_label.show()

    def _show_duration_warning(self):
        if self._disposed or self._source_context != 'snczi':
            return
        QWhatsThis.showText(
            self.duration_warning.mapToGlobal(self.duration_warning.rect().bottomRight()),
            '<qt>' + escape(SNCZI_DURATION_WARNING) + '</qt>', self.duration_warning)

    def _missing_message(self, missing):
        prefix = ('Faltan datos del Método racional: ' if self._source_context == 'rational'
                  else f'Faltan datos de la {self._basin_label}: ')
        return prefix + ', '.join(missing) + '.'

    def _missing_inputs(self):
        values = self.inputs or {}
        fields = (('area_km2', 'A (km²)', False), ('precipitation_mm', 'Pd (mm)', True),
                  ('concentration_time_h', 'Tc (h)', False), ('torrentiality', 'I1/Id', False))
        if self.duration_mode_combo.currentData() == DURATION_TC_L10_85:
            fields += (('tc_10_85_h', 'Tc [L10-85] (h)', False),)
        return [label for key, label, zero in fields if not _finite(values.get(key), zero=zero)]

    def _update_input_label(self):
        values = self.inputs or {}
        if self._source_context == 'rational':
            period = (_compact(values['return_period'])
                      if _finite(values.get('return_period')) else '—')
            rainfall = (_number(values['precipitation_mm'])
                        if _finite(values.get('precipitation_mm'), zero=True) else '—')
            daily_intensity = (_number(values['daily_intensity_mm_h'])
                               if _finite(values.get('daily_intensity_mm_h'), zero=True) else '—')
            tc = values.get('concentration_time_h')
            tc_text = (f'{_number(tc)} h ({_number(float(tc) * 60)} min)'
                       if _finite(tc, zero=True) else '—')
            self.inputs_label.setText(
                f'Método racional: T={period} -- Pd-T= {rainfall} mm -- '
                f'Id-T = {daily_intensity} mm/h -- Tc = {tc_text}')
            self.inputs_label.setToolTip(
                'Pd-T, Id-T y Tc son los valores efectivos del cálculo del Método racional.')
            return
        parts = []
        period = values.get('return_period')
        free = self._source_context == 'free_basin'
        for key, label, unit in (('area_km2', 'A', 'km²'), ('precipitation_mm', 'Pd', 'mm'),
                                 ('concentration_time_h', 'Tc', 'h'), ('torrentiality', 'I1/Id', '')):
            value = values.get(key)
            formatted = _number(value) if _finite(value, zero=True) else '—'
            if free and key == 'precipitation_mm' and _finite(period):
                rainfall = f'{formatted}mm' if _finite(value, zero=True) else formatted
                parts.append(f'Pd-T{_compact(period)}={rainfall}')
            elif key == 'concentration_time_h' and _finite(value, zero=True):
                formatted = f'{formatted} h ({_number(float(value) * 60)} min)'
                parts.append(f'{label} = {formatted}')
            else:
                parts.append(f'{label} = {formatted}' + (f' {unit}' if unit else ''))
        if not free and _finite(period):
            parts.append(f'T = {_compact(period)} años')
        prefix = 'Cuenca SNCZI: ' if self._source_context == 'snczi' else ''
        self.inputs_label.setText(prefix + ' · '.join(parts))
        self.inputs_label.setToolTip(
            'Valores actuales de Método racional. Pd corresponde exclusivamente a su celda Precipitación (mm).'
            if self._source_context == 'rational' else f'Valores actuales de la {self._basin_label} y del periodo de retorno seleccionado.')

    def _duration_mode_changed(self, *args):
        if self._disposed or self._restoring:
            return
        custom = self.duration_mode_combo.currentData() == 'custom'
        if custom and self._custom_duration_hours is None:
            tc = (self.inputs or {}).get('concentration_time_h')
            self._custom_duration_hours = float(tc) if _finite(tc) else None
        self.duration_hours.setVisible(custom)
        self._arranged_key = None
        self._arrange(self.width())
        self._controls_changed('duration')

    def _duration_hours_changed(self, value):
        if self._disposed or self._restoring or self._syncing_duration:
            return
        self._custom_duration_hours = float(value)
        self._duration_step_origin = None
        self._duration_step_count = 0
        self._controls_changed('duration')

    def _step_duration_hours(self, steps):
        if self._disposed or self._restoring:
            return
        if self._duration_step_origin is None:
            self._duration_step_origin = self._custom_duration_hours or self.duration_hours.value()
            self._duration_step_count = 0
        self._duration_step_count += int(steps)
        value = self._duration_step_origin + self._duration_step_count / 60
        if value < 0:
            value, self._duration_step_origin, self._duration_step_count = 0., 0., 0
        self._custom_duration_hours = value
        self._controls_changed('duration')

    def _resolve_duration(self, changed='duration'):
        """Keep exact D and Δt separate from the spin boxes' display precision."""
        if self._syncing_duration:
            return
        self._syncing_duration = True
        try:
            mode = self.duration_mode_combo.currentData()
            values = self.inputs or {}
            duration_key = 'tc_10_85_h' if mode == DURATION_TC_L10_85 else 'concentration_time_h'
            tc = values.get(duration_key)
            if mode == 'custom' and self._custom_duration_hours is None and _finite(tc):
                self._custom_duration_hours = float(tc)
            hours = self._custom_duration_hours if mode == 'custom' else tc
            self._duration_hours_value = float(hours) if _finite(hours, zero=True) else None
            self._block_minutes_exact = (None if self._duration_hours_value is None else
                                        self._duration_hours_value * 60 / self.block_count.value())
            self._duration_config = resolve_duration_config(
                concentration_time_h=tc, duration_mode='custom' if mode == 'custom' else 'tc',
                duration_hours=self._custom_duration_hours,
                block_count=self.block_count.value(), block_minutes=self.block_minutes.value(),
                pattern=self.pattern_combo.currentData(),
                changed=changed if changed in ('block_count', 'block_minutes') else 'duration')
            self._duration_error = ''
            resolved = self._duration_config
            self._duration_hours_value = resolved.duration_hours
            self._block_minutes_exact = resolved.block_minutes
            if self.block_count.value() != resolved.block_count:
                self.block_count.setValue(resolved.block_count)
        except (ValueError, TypeError, ArithmeticError) as error:
            self._duration_config = None
            self._duration_error = str(error)
        finally:
            self._syncing_duration = False
        self._sync_duration_editors(preserve_edit=changed == 'inputs')
        self._arranged_key = None
        self._arrange(self.width())

    def _sync_duration_editors(self, *, preserve_edit=False):
        if self._disposed:
            return
        # A new Tc may arrive while typing. Finish editing before applying
        # the derived value, including when an empty edit was cancelled.
        hours = self.duration_hours
        if not (preserve_edit and hours.lineEdit().isModified()):
            with QSignalBlocker(hours):
                hours.setSpecialValueText('—' if self._custom_duration_hours is None else '')
                hours.setValue(self._custom_duration_hours or 0.)
                hours.lineEdit().setModified(False)
        minutes = self.block_minutes
        if not (preserve_edit and minutes.lineEdit().isModified()):
            with QSignalBlocker(minutes):
                interval = self._block_minutes_exact or 0.
                minutes.setValue(interval if interval <= MAX_DURATION_MINUTES else 0.)
                minutes.lineEdit().setModified(False)

    def _clear_result(self):
        self.result = None
        self.idf_plot.set_result(None)
        self.block_plot.set_result(None)
        self.idf_table.setRowCount(0)
        self.block_table.setRowCount(0)
        self.summary_label.clear()
        self._update_runoff_comparison()
        self._update_scs_runoff(refresh_table=False)
        self._fit_block_columns()
        self.export_button.setEnabled(False)
        self.block_export_button.setEnabled(False)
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
            self.status_label.setText(self._missing_message(self._missing_inputs()))
            self.status_label.show()
            return
        try:
            if self._duration_error:
                raise ValueError(self._duration_error)
            config = self._duration_config
            # Use L10-85 as D while retaining the whole-course Tc for the IDF point.
            duration_mode = ('custom' if self.duration_mode_combo.currentData() == DURATION_TC_L10_85
                             else config.duration_mode)
            result = calculate_storm(
                self.inputs, block_count=config.block_count, block_minutes=config.block_minutes,
                pattern=config.pattern, duration_mode=duration_mode,
                duration_hours=config.duration_hours)
        except (ValueError, TypeError, ArithmeticError) as error:
            self._clear_result()
            self.status_label.setText(str(error))
            self.status_label.show()
            return
        self.result = result
        self.idf_plot.set_result(result)
        self.block_plot.set_result(result)
        self.status_label.clear()
        self.status_label.hide()
        self._update_scs_runoff(refresh_table=False)
        self._fill_tables()
        intensity, duration, precipitation = (('I', 'D', 'P') if self._source_context == 'free_basin'
                                              else ('Intensidad', 'Duración', 'Precipitación'))
        self.summary_label.setText(
            f'Aguacero de cálculo: {intensity} = {_number(result.average_intensity_mm_h)} mm/h -- '
            f'{duration} = {_number(result.duration_minutes / 60)} h = '
            f'{_number(result.duration_minutes)} min -- '
            f'{precipitation} = {_number(result.total_depth_mm)} mm.')
        self._update_runoff_comparison()
        self.export_button.setEnabled(True)
        self.block_export_button.setEnabled(True)
        self.result_changed.emit()

    def _fill_tables(self):
        data = self._runoff_data
        selected = self.block_plot.selected_interval
        with QSignalBlocker(self.block_table):
            self._sync_block_table_columns(data is not None)
            for table, rows in ((self.idf_table, self.result.idf), (self.block_table, self.result.blocks)):
                table.setRowCount(len(rows))
                for index, row in enumerate(rows):
                    if table is self.block_table:
                        table.setRowHeight(index, 18)
                    if table is self.idf_table:
                        values = (row.duration_minutes, row.intensity_mm_h, row.depth_mm)
                        texts = [_number(value) for value in values]
                        highlight = math.isclose(row.duration_minutes, self.result.duration_minutes, rel_tol=1e-9)
                    else:
                        values = (row.index, (row.start_minutes, row.end_minutes), row.depth_mm,
                                  row.intensity_mm_h, row.cumulative_mm)
                        texts = [str(row.index), f"{_compact(row.start_minutes)}–{_compact(row.end_minutes)}",
                                 *(_number(value) for value in values[2:])]
                        if data is not None:
                            runoff = (data.cumulative_mm[index], data.incremental_mm[index],
                                      data.interval_coefficients[index])
                            values += runoff
                            texts.extend(_number(value) for value in runoff)
                        highlight = row.index == self.result.peak_block_index
                    for column, (text, value) in enumerate(zip(texts, values)):
                        item = QTableWidgetItem(text)
                        item.setData(Qt.UserRole, value)
                        item.setTextAlignment(Qt.AlignCenter)
                        item.setToolTip(text)
                        if table is self.block_table and column in (5, 6):
                            item.setForeground(QBrush(QColor('#c62828')))
                        if highlight:
                            item.setBackground(QColor('#fff0cc'))
                        table.setItem(index, column, item)
            if 0 <= selected < self.block_table.rowCount():
                self.block_table.selectRow(selected)
            else:
                self.block_table.clearSelection()
        self._fit_block_columns()

    def _controls_changed(self, changed='duration'):
        if self._disposed or self._syncing_duration:
            return
        self.pattern_combo.setToolTip(self.pattern_combo.currentText())
        if self._restoring:
            return
        self._resolve_duration(changed)
        self._clear_result()
        missing = self._missing_inputs()
        if not self._input_message:
            self.status_label.setText(self._missing_message(missing) if missing else 'Actualizando aguacero…')
            self.status_label.show()
            if not missing:
                self._timer.start()
        self.changed.emit()

    def _presentation_changed(self, *args):
        if self._disposed:
            return
        self.idf_plot.grid = self.block_plot.grid = self._grid
        self.block_plot.show_accumulated = self.accumulated_check.isChecked()
        self.block_plot.ordinate = self.ordinate_combo.currentData()
        self._sync_runoff_visibility()
        self.idf_plot.update()
        self.block_plot.update()
        if not self._restoring:
            self.changed.emit()

    def snapshot(self):
        return dict(
            version=4, duration_mode=self.duration_mode_combo.currentData(),
            duration_hours=self._duration_hours_value,
            block_count=self.block_count.value(),
            block_minutes=self._block_minutes_exact,
            # Keep the required session key even for files saved with labels disabled.
            pattern=self.pattern_combo.currentData(), labels=True,
            antecedent_moisture=self.moisture_combo.currentData(),
            grid=self._grid, show_accumulated=self.accumulated_check.isChecked(),
            show_scs_runoff=self._show_scs_runoff,
            show_runoff_coefficient=self._show_runoff_coefficient,
            show_precipitation=self.block_plot.show_precipitation,
            show_threshold=self.block_plot.show_threshold,
            ordinate=self.ordinate_combo.currentData(), idf_style=deepcopy(self.idf_plot.style),
            block_style=deepcopy(self.block_plot.style),
            pluviogram_table_expanded=self.pluviogram_disclosure.isChecked(),
            idf_table_expanded=self.idf_disclosure.isChecked())

    def restore(self, config):
        """Restore controls and legacy styles, never saved precipitation inputs."""
        if self._disposed or not isinstance(config, dict):
            return
        self._restoring = True
        try:
            count, minutes = config.get('block_count'), config.get('block_minutes')
            if isinstance(count, int) and not isinstance(count, bool) and 1 <= count <= MAX_BLOCKS:
                self.block_count.setValue(count)
            if _finite(minutes) and float(minutes) <= 1440:
                self.block_minutes.setValue(float(minutes))
            if config.get('version', 1) == 1:
                # An older session defined D only through N×Δt. Preserve that D.
                hours = (float(count) * float(minutes) / 60
                         if _finite(count) and _finite(minutes) else None)
                mode = 'custom'
            else:
                mode = config.get('duration_mode', 'tc')
                hours = config.get('duration_hours')
            if self.duration_mode_combo.findData(mode) < 0:
                mode = 'tc'
            self._custom_duration_hours = (float(hours) if mode == 'custom' and _finite(hours, zero=True)
                                           else None)
            self._duration_step_origin = None
            self._duration_step_count = 0
            self.duration_mode_combo.setCurrentIndex(self.duration_mode_combo.findData(mode))
            self.duration_hours.setVisible(mode == 'custom')
            if self._custom_duration_hours is not None:
                self.duration_hours.setValue(self._custom_duration_hours)
            moisture = self.moisture_combo.findData(config.get('antecedent_moisture', 'normal'))
            self.moisture_combo.setCurrentIndex(max(0, moisture))
            for combo, key in ((self.pattern_combo, 'pattern'), (self.ordinate_combo, 'ordinate')):
                index = combo.findData(config.get(key))
                if index >= 0:
                    combo.setCurrentIndex(index)
            for check, key in ((self.accumulated_check, 'show_accumulated'),
                                (self.pluviogram_disclosure, 'pluviogram_table_expanded'),
                                (self.idf_disclosure, 'idf_table_expanded')):
                if isinstance(config.get(key), bool):
                    check.setChecked(config[key])
            if isinstance(config.get('show_scs_runoff'), bool):
                self._show_scs_runoff = config['show_scs_runoff']
            self._show_runoff_coefficient = config.get('show_runoff_coefficient', False) is True
            if self._show_runoff_coefficient:
                self.accumulated_check.setChecked(False)
            self.block_plot.show_precipitation = config.get('show_precipitation', True) is True
            self.block_plot.show_threshold = config.get('show_threshold', True) is True
            if isinstance(config.get('grid'), bool):
                self._grid = config['grid']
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
            self._resolve_duration()
        finally:
            self._restoring = False
        self._arranged_key = None
        self._arrange(self.width())
        self._clear_result()
        missing = self._missing_inputs()
        if not self._input_message:
            if missing:
                self.status_label.setText(self._missing_message(missing))
                self.status_label.show()
            else:
                self._timer.start()

    def fit_width(self, width):
        """Called by either basin scroll area with its usable viewport width."""
        self._arrange(max(200, int(width)))

    def dispose(self):
        """Stop pending work when the owning basin analysis is closed."""
        if self._disposed:
            return
        self._disposed = True
        self._timer.stop()
        self.export_button.setEnabled(False)
        self.block_export_button.setEnabled(False)

    def _fit_block_columns(self):
        if self._disposed:
            return
        table = self.block_table
        metrics = table.fontMetrics()
        columns = range(table.columnCount())
        headings = [table.horizontalHeaderItem(i).text() for i in columns]
        cell_widths = []
        for column in columns:
            table.setColumnHidden(column, False)
            texts = (table.item(row, column) for row in range(table.rowCount()))
            cell_widths.append(max((metrics.horizontalAdvance(item.text())
                                    for item in texts if item is not None), default=0))

        # Keep whole rows in view. Long storms scroll after the first ten
        # intervals. Short ones end exactly at the last row, including SCS.
        rows = min(10, table.rowCount())
        frame = 2 * table.frameWidth()
        fixed = frame
        if rows < table.rowCount():
            fixed += table.verticalScrollBar().sizeHint().width()
        available = max(80, self.block_table_section.width())

        def widths_for(labels, padding=8):
            # Recompute from the text, never from a previously enlarged width.
            widths = []
            for label, cells in zip(labels, cell_widths):
                header = max(metrics.horizontalAdvance(t) for t in label.splitlines())
                previous = max(header, cells) + padding
                widths.append(max(22, (previous * 11 + 5) // 10))
            if len(widths) == 8:
                # Give the centred cumulative SCS depth (∑Ei) 20% more room
                # than its standard width, including with compact headers.
                widths[5] = round(widths[5] * 1.20)
            return widths

        # On narrow screens abbreviate headings before sacrificing digit space.
        # Full descriptions are always available as column tooltips.
        headings[0:2] = ['Bloque', 'Intervalo\n(min)']
        if len(headings) == 8:
            headings[6:] = ['Escorrentía Eᵢ\n(mm)', 'Coef. Escorrentía\nCi (adim.)']
        widths = widths_for(headings)
        if sum(widths) + fixed > available and len(headings) == 8:
            headings[6:] = ['Escorrentía\nEᵢ (mm)', 'Coef.\nEscorrentía\nCi (adim.)']
            widths = widths_for(headings)
            if sum(widths) + fixed > available:
                headings[6:] = ['Eᵢ\n(mm)', 'Ci\n(adim.)']
                widths = widths_for(headings)
        if sum(widths) + fixed > available:
            headings[0:2] = ['Nº', 't\n(min)']
            widths = widths_for(headings, padding=6)
            if sum(widths) + fixed > available:
                widths = widths_for(headings, padding=5)
        for column, width in enumerate(widths):
            item = table.horizontalHeaderItem(column)
            if item.text() != headings[column]:
                item.setText(headings[column])
            table.setColumnWidth(column, width)
        natural = sum(widths) + fixed
        width = min(natural, available)
        height = table.horizontalHeader().sizeHint().height() + frame
        height += sum(table.rowHeight(row) for row in range(rows))
        if width < natural:
            height += table.horizontalScrollBar().sizeHint().height()
        table.setFixedSize(width, height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(event.size().width())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange) and hasattr(self, 'controls_scroll'):
            QTimer.singleShot(0, self._refit_controls)

    def _refit_controls(self):
        self._apply_compact_toolbar_font()
        self._arranged_key = None
        self._arrange(self.width())

    def _apply_compact_toolbar_font(self):
        """Keep the option row legible without making it wider than the chart."""
        font = QFont(self.font())
        if font.pointSizeF() > 9:
            font.setPointSizeF(9)
        self.block_controls.setFont(font)

    def _set_duration_controls_font(self, font):
        for control in (self.duration_label, self.duration_mode_combo, self.duration_hours,
                        self.count_label, self.block_count, self.minutes_label, self.block_minutes,
                        self.pattern_label, self.pattern_combo, self.moisture_label, self.moisture_combo,
                        self.runoff_po_label):
            if control.font() != font:
                control.setFont(font)

    def _arrange(self, width):
        key = (width, self.font().toString(), self.pattern_combo.font().toString(),
               self.duration_mode_combo.currentData())
        if self._disposed or self._fitting or self._arranged_key == key:
            return
        self._fitting = True
        self._arranged_key = key
        try:
            free = self._source_context == 'free_basin'
            if free:
                controls_font = QFont(self.font())
                if width <= 460 and controls_font.pointSizeF() > 10:
                    controls_font.setPointSizeF(10)
                self._set_duration_controls_font(controls_font)
            controls = (self.duration_mode_combo, self.duration_hours, self.block_count,
                        self.block_minutes, self.pattern_combo, self.moisture_combo)
            control_height = max(control.sizeHint().height() for control in controls)
            for control in controls:
                control.setFixedHeight(control_height)
                control.setMinimumWidth(control.minimumSizeHint().width())
            self.duration_mode_combo.setSizeAdjustPolicy(QComboBox.AdjustToContents)
            duration_combo_width = self.duration_mode_combo.sizeHint().width()
            self.duration_mode_combo.setFixedWidth(duration_combo_width)
            self.duration_mode_combo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            count_label_width = self.count_label.fontMetrics().horizontalAdvance(self.count_label.text()) + 2
            self.count_label.setMinimumWidth(count_label_width)
            self.block_count.setFixedWidth(max(self.block_count.minimumSizeHint().width(), count_label_width))
            self.duration_hours.setFixedWidth(self.duration_hours.minimumSizeHint().width())
            minutes_width = self.block_minutes.minimumSizeHint().width()
            natural_width = minutes_width if free else self._block_minutes_natural_width
            self._block_minutes_target_width = max(minutes_width, math.ceil(natural_width * 1.10))
            self.block_minutes.setFixedWidth(self._block_minutes_target_width)
            full_pattern_width = max(
                self.pattern_combo.fontMetrics().horizontalAdvance(self.pattern_combo.itemText(index))
                for index in range(self.pattern_combo.count())) + 30
            minimum_pattern_width = self.pattern_label.fontMetrics().horizontalAdvance(
                self.pattern_label.text()) + 4
            moisture_choice_width = self.moisture_combo.sizeHint().width()
            moisture_label_width = self.moisture_label.fontMetrics().horizontalAdvance(self.moisture_label.text()) + 4
            moisture_width = max(moisture_choice_width, moisture_label_width)
            self.moisture_combo.setFixedWidth(moisture_choice_width if free else moisture_width)
            preferred_pattern_width = min(full_pattern_width, max(240,
                self.pattern_combo.fontMetrics().horizontalAdvance('Bloques alternos · máximo central') + 30))
            self.pattern_combo.view().setMinimumWidth(full_pattern_width)

            # The custom duration field is part of the first group only
            # while "Otra (h)" is selected. Reclaim its width in Tc mode.
            warning_width = self.duration_warning.width() + 2 if self._source_context == 'snczi' else 0
            duration_width = duration_combo_width
            if self.duration_mode_combo.currentData() == 'custom':
                duration_width += self.duration_controls.layout().spacing() + self.duration_hours.width()
            duration_width = max(duration_width, self.duration_label.fontMetrics().horizontalAdvance(
                self.duration_label.text()) + 2 + warning_width)
            self.duration_controls.setFixedSize(duration_width, control_height)
            self.duration_heading.setFixedWidth(duration_width)
            self.duration_controls.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

            gap = self.controls_layout.horizontalSpacing()
            duration_group = duration_width + self.block_count.width() + self.block_minutes.width() + 2 * gap
            compact = False
            if free:
                compact_width = max(minimum_pattern_width, max(
                    self.pattern_combo.fontMetrics().horizontalAdvance(self.pattern_combo.compact_text(index))
                    for index in range(self.pattern_combo.count())) + 30)
                remaining = width - duration_group - gap
                wrap = False
                compact = remaining < full_pattern_width
                pattern_width = compact_width if compact else full_pattern_width
            else:
                remaining = width - duration_group - moisture_width - 2 * gap
                wrap = remaining < preferred_pattern_width
                if wrap:
                    remaining = width - moisture_width - gap
                pattern_width = max(minimum_pattern_width, min(preferred_pattern_width, remaining))
            self._control_rows.setDirection(QBoxLayout.TopToBottom if wrap else QBoxLayout.LeftToRight)
            if self.pattern_combo.compact != compact:
                self.pattern_combo.compact = compact
                self.pattern_combo.update()
            self.pattern_combo.setFixedWidth(pattern_width)
            self.pattern_label.setFixedWidth(pattern_width)
            self.moisture_label.setFixedWidth(moisture_label_width if free else moisture_width)
            labels = (self.duration_label, self.count_label, self.minutes_label,
                      self.pattern_label, self.moisture_label)
            label_height = max(label.fontMetrics().height() + 1 for label in labels)
            label_height = max(label_height, self.duration_warning.height() if warning_width else 0)
            for label in labels:
                label.setFixedHeight(label_height)
            self.duration_heading.setFixedHeight(label_height)
            self.controls_scroll.fit_contents()
            details_height = self.pluviogram_disclosure.sizeHint().height()
            export_height = self.export_button.minimumHeight()
            if free:
                details_height = export_height = max(details_height, export_height)
            self.pluviogram_disclosure.setFixedHeight(details_height)
            self.block_export_button.setFixedHeight(export_height)
            for control in (self.ordinate_combo, self.accumulated_check):
                control.setMinimumWidth(control.minimumSizeHint().width())
            self.ordinate_combo.setMinimumWidth(max(
                self.ordinate_combo.fontMetrics().horizontalAdvance(self.ordinate_combo.itemText(index))
                for index in range(self.ordinate_combo.count())) + 30)
            self.block_controls.fit_contents()
            self._fit_block_columns()
            QTimer.singleShot(0, self._fit_block_columns)
            self.updateGeometry()
        finally:
            self._fitting = False
