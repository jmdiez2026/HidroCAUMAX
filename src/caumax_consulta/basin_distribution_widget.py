"""Column chart, matching color key and copyable table for basin distributions."""

from bisect import bisect_right
import math

from qgis.PyQt.QtCore import QEvent, QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPainter, QPalette, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from .chart_export import ChartContextMenu, ChartExport, chart_image
from .chart_workbook import Chart, Series
from .morphology_table import MorphologyTable
from .native_decimal import format_decimal


_AREA_HEADERS = ('Área (km²)', 'Área (%)')
_STOPS = ('#253363', '#2d6c82', '#649487', '#a8b387', '#ccd158', '#e9bd48',
          '#e68235', '#b84232', '#761f31')
_ROW_HIGHLIGHT = QColor('#deeff9')


def _bin_colors(count, palette):
    stops = [QColor(stop) for stop in palette]
    colors = []
    for index in range(count):
        position = index * (len(stops) - 1) / max(1, count - 1)
        first = stops[int(position)]
        last = stops[min(int(position) + 1, len(stops) - 1)]
        fraction = position % 1
        colors.append(QColor(*(round(a + (b - a) * fraction)
                               for a, b in zip(first.getRgb()[:3], last.getRgb()[:3]))))
    return tuple(colors)


def _bin_icon(color):
    swatch = QPixmap(12, 12)
    swatch.fill(color)
    return QIcon(swatch)


def interval_label(lower, upper):
    start = format_decimal(lower, '.12g')
    return start if lower == upper else f'{start}–{format_decimal(upper, ".12g")}'


def _display_row(row):
    _, _, label, area, percent = row
    return label, format_decimal(area, '.3f'), format_decimal(percent, '.2f')


def _area_ticks(maximum):
    step = max(1., maximum) / 4.
    magnitude = 10 ** math.floor(math.log10(step))
    step = next(value * magnitude for value in (1, 2, 2.5, 5, 10) if value * magnitude >= step)
    return [index * step for index in range(math.ceil(maximum / step) + 1)] if maximum > 0 else [0., 1.]


def _axis_step(spacing, whole_numbers):
    if whole_numbers or not spacing:
        spacing = max(1., spacing)
    decade = 10 ** math.floor(math.log10(spacing))
    step = next(multiplier * decade for multiplier in (1, 2, 2.5, 5, 10)
                if multiplier * decade >= spacing)
    return math.ceil(step) if whole_numbers else step


def _area_percentile(rows, fraction):
    """Approximate a percentile between a bin's limits using its surface share."""
    remaining = fraction * math.fsum(row[4] for row in rows)
    for lower, upper, _, _, percent in rows:
        if percent > 0 and remaining <= percent:
            return lower + (upper - lower) * remaining / percent
        remaining -= percent
    return rows[-1][1]


def _focused_slope_count(rows):
    """Keep whole intervals covering 99.5% of the area when the tail dominates the scale."""
    target = .995 * math.fsum(row[4] for row in rows)
    if target <= 0.:
        return len(rows)
    minimum = rows[0][0]
    span = rows[-1][1] - minimum
    accumulated = 0.
    for count, (_, upper, _, _, percent) in enumerate(rows, 1):
        accumulated += percent
        if accumulated >= target:
            if 0. < upper - minimum < span / 1.5:
                return count
            break
    return len(rows)


class _RasterAxis:
    """Give the common raster values room while retaining all original classes."""

    def __init__(self, rows, key):
        boundaries = tuple(row[0] for row in rows) + (rows[-1][1],)
        lower, upper = boundaries[0], boundaries[-1]
        self.centered = key == 'tpi' and lower < 0 < upper
        whole_only = key in ('slope', 'accumulation', 'hillshade')
        # A discrete class represents whole cells or shade levels: place each
        # integer in the middle of its unit band, including a one-value last bin.
        if key in ('accumulation', 'hillshade') and all(float(v).is_integer() for v in boundaries):
            boundaries = tuple(v - .5 for v in boundaries[:-1]) + (upper + .5,)
        self.boundaries = boundaries
        self.minimum, self.maximum = boundaries[0], boundaries[-1]
        if self.centered:
            radius = max(-lower, upper)
            self.minimum, self.maximum = -radius, radius
            bulk = max(-_area_percentile(rows, .05), _area_percentile(rows, .95))
            self._anchor = 0.
            span = radius
        elif key == 'slope':
            span = bulk = upper - lower
            self._anchor = lower
        else:
            span = upper - lower
            self._anchor, bulk = self._body(rows, lower, upper)
        self.softness = bulk / 10. if 0 < 3 * bulk < span else 0.
        self.whole_numbers = whole_only or (
            math.floor(self.maximum) - math.ceil(self.minimum) >= 3 and bulk >= 3.)
        if self.whole_numbers and math.ceil(self.minimum) > math.floor(self.maximum):
            self.minimum, self.maximum = math.floor(self.minimum), math.ceil(self.maximum)
            if key == 'slope':
                self._anchor = self.minimum
        self._start = self._transform(self.minimum)
        self._extent = self._transform(self.maximum) - self._start

    @staticmethod
    def _body(rows, lower, upper):
        span = upper - lower
        from_left = _area_percentile(rows, .9) - lower
        if 0 < 3 * from_left < span:
            return lower, from_left
        from_right = upper - _area_percentile(rows, .1)
        if 0 < 3 * from_right < span:
            return upper, from_right
        middle = _area_percentile(rows, .95) - _area_percentile(rows, .05)
        if 0 < 3 * middle < span:
            return _area_percentile(rows, .5), middle
        return lower, span

    def _transform(self, value):
        distance = value - self._anchor
        return math.asinh(distance / self.softness) if self.softness else distance

    def position(self, value, chart):
        if self._extent == 0 or (self.centered and value == 0):
            return chart.center().x()
        return chart.left() + chart.width() * (self._transform(value) - self._start) / self._extent

    def _value_at(self, fraction):
        distance = self._start + fraction * self._extent
        return self._anchor + (self.softness * math.sinh(distance) if self.softness else distance)

    @property
    def note(self):
        if self.softness:
            return 'escala no lineal, centro 0' if self.centered else 'escala no lineal'
        return 'centro 0' if self.centered else ''

    @staticmethod
    def label(value):
        return str(int(value)) if float(value).is_integer() else format_decimal(value, '.12g')

    def ticks(self, count):
        low, high = self.minimum, self.maximum
        if self.whole_numbers:
            low, high = math.ceil(low), math.floor(high)
        if low == high:
            return (low,)
        if not self.softness:
            step = _axis_step((high - low) / (count - 1), self.whole_numbers)
            values = (i * step for i in range(math.floor(low / step) + 1, math.ceil(high / step)))
            return (low, *(value for value in values if low < value < high), high)
        ticks = {low, high}
        if self.centered:
            ticks.add(0)
        spacing = 1. / (count - 1)
        for i in range(1, count - 1):
            fraction = i * spacing
            previous = self._value_at(fraction - spacing / 2)
            following = self._value_at(fraction + spacing / 2)
            step = _axis_step((following - previous) / 3, self.whole_numbers)
            value = self._value_at(fraction)
            ticks.add(min(high, max(low, round(value / step) * step)))
        return tuple(sorted(ticks))


class _IntervalTable(MorphologyTable):
    interval_hovered = pyqtSignal(object)

    def __init__(self, parent):
        super().__init__(0, 3, parent, copyable=True, compact_rows=True)
        palette = self.palette()
        for role, color in ((QPalette.Base, '#ffffff'), (QPalette.AlternateBase, '#f4f8fa'),
                            (QPalette.Text, '#17202a'), (QPalette.Highlight, '#bfe3f7'),
                            (QPalette.HighlightedText, '#17202a')):
            palette.setColor(role, QColor(color))
        self.setPalette(palette)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        if parent.preview_table_click:
            self.row_chosen.connect(self.interval_hovered.emit)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        index = self.indexAt(event.pos())
        self.interval_hovered.emit(index.row() if index.isValid() else None)

    def viewportEvent(self, event):
        if event.type() == QEvent.Leave:
            self.interval_hovered.emit(None)
        return super().viewportEvent(event)


class _DistributionPlot(QWidget):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.setAccessibleName(owner.chart_title)
        self.setMouseTracking(True)
        self.setMinimumSize(250, 170)

    def sizeHint(self):
        return QSize(425, 218)

    def _chart_font(self):
        font = QFont(self.font())
        font.setPixelSize(11 if self.width() < 420 else 12)
        return font

    def chart_rect(self):
        metrics = QFontMetrics(self._chart_font())
        margin = 0
        if self.owner.rows and not self.owner.categorical:
            bounds = self.owner.rows[0][0], self.owner.rows[-1][1]
            axis = self.owner._raster_axis
            names = map(axis.label, axis.ticks(2)) if axis is not None else (
                self.owner.axis_tick(value, extreme=True) for value in bounds)
            margin = max(metrics.horizontalAdvance(name) for name in names)
        controls = self.layout()
        top = max(26, controls.minimumSize().height() + 3) if controls is not None else 26
        return QRectF(self.rect()).adjusted(51, top, -max(12, margin / 2 + 5), -40)

    def _index_at(self, position):
        chart = self.chart_rect()
        if not self.owner.rows or chart.width() <= 0 or not chart.contains(position):
            return None
        positions = self._positions(chart)
        if not positions[0] <= position.x() <= positions[-1]:
            return None
        count = len(positions) - 1
        index = bisect_right(positions, position.x()) - 1
        if index == count and count < len(self.owner.rows):
            # The exact upper edge belongs to the first bin off the chart.
            return None
        return min(count - 1, index)

    def _positions(self, chart):
        rows = self.owner.rows
        if not rows:
            return ()
        if self.owner.categorical or rows[0][0] == rows[-1][1]:
            step = chart.width() / len(rows)
            return tuple(chart.left() + index * step for index in range(len(rows))) + (chart.right(),)
        axis = self.owner._raster_axis
        if axis is not None:
            return tuple(axis.position(value, chart) for value in axis.boundaries)
        minimum, maximum = rows[0][0], rows[-1][1]
        scale = chart.width() / (maximum - minimum)
        return tuple(chart.left() + (row[0] - minimum) * scale for row in rows) + (chart.right(),)

    def _value_height(self, chart):
        return max(1., chart.height() - self.owner.viewer_clearance)

    def _value_ticks(self, chart, count):
        maximum = max(row[4] for row in self.owner.rows[:count])
        if not self.owner.whole_area_ticks:
            return _area_ticks(maximum)
        top = max(1, math.ceil(maximum))
        spacing = QFontMetrics(self._chart_font()).height() + 2
        intervals = max(1, math.floor(self._value_height(chart) / spacing))
        step = math.ceil(top / intervals)
        # Reserve a full label gap for the upper bound when it is off-step.
        return [*range(0, top - step + 1, step), top]

    def _bar_rect(self, chart, index, maximum, positions):
        left, right = positions[index:index + 2]
        step = right - left
        inset = min(3., step * .10)
        height = self.owner.rows[index][4] * self._value_height(chart) / maximum
        if self.owner._raster_axis is not None and height > 0.:
            height = max(1., height)
        return QRectF(left + inset, chart.bottom() - height, step - 2 * inset, height)

    def bar_contains(self, index, position):
        chart = self.chart_rect()
        positions = self._positions(chart)
        count = len(positions) - 1
        if not 0 <= index < count:
            return False
        maximum = self._value_ticks(chart, count)[-1]
        bar = self._bar_rect(chart, index, maximum, positions)
        return not bar.isEmpty() and bar.contains(position)

    def mouseMoveEvent(self, event):
        index = self._index_at(QPointF(event.pos()))
        if index is None:
            self.setToolTip('')
        else:
            label, area, percent = _display_row(self.owner.rows[index])
            unit = f' {self.owner.unit}' if self.owner.unit and not self.owner.categorical else ''
            self.setToolTip(f'{label}{unit} · {area} km² · {percent} %')
        self.owner._hover_interval(index)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            position = QPointF(event.pos())
            self.owner._click_interval(self._index_at(position), position)
        super().mousePressEvent(event)

    def leaveEvent(self, event):
        self.owner._hover_interval(None)
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('white'))
        painter.setRenderHint(QPainter.Antialiasing)
        font = self._chart_font()
        if self.owner.show_heading:
            heading = QFont(font)
            heading.setBold(True)
            heading.setPixelSize(font.pixelSize() + 2)
            painter.setFont(heading)
            painter.setPen(QColor('#253342'))
            width = self.width() - 5 - self.owner.chart_title_right_inset
            title = painter.fontMetrics().elidedText(self.owner.chart_title, Qt.ElideRight, width)
            painter.drawText(QRectF(5, 3, width, 19), Qt.AlignCenter, title)
        painter.setFont(font)
        if self.owner.rows:
            self._paint_distribution(painter)
        else:
            painter.setPen(QColor('#55636c'))
            painter.drawText(self.chart_rect(), Qt.AlignCenter, self.owner.empty_text)
        painter.end()

    def _paint_distribution(self, painter):
        chart = self.chart_rect()
        if chart.width() <= 0 or chart.height() <= 0:
            return
        positions = self._positions(chart)
        rows = self.owner.rows[:len(positions)-1]

        ticks = self._value_ticks(chart, len(rows))

        def y(percent):
            return chart.bottom() - percent / ticks[-1] * self._value_height(chart)

        if self.owner.active_index is not None and self.owner.active_index < len(rows):
            left, right = positions[self.owner.active_index:self.owner.active_index + 2]
            painter.fillRect(QRectF(left, chart.top(), right - left, chart.height()),
                             self.owner._row_highlight(self.owner.active_index))
        for value in ticks:
            ordinate = y(value)
            painter.setPen(QColor('#e1e6e9'))
            painter.drawLine(QPointF(chart.left(), ordinate), QPointF(chart.right(), ordinate))
            painter.setPen(QColor('#55636c'))
            painter.drawText(QRectF(18, ordinate - 8, chart.left() - 23, 16),
                             Qt.AlignRight | Qt.AlignVCenter, format_decimal(value))
        axis = self.owner._raster_axis
        if axis is not None and axis.centered:
            zero = axis.position(0, chart)
            painter.setPen(QColor('#9aadb8'))
            painter.drawLine(QPointF(zero, y(ticks[-1])), QPointF(zero, chart.bottom()))
        for index, (_, _, _, _, percent) in enumerate(rows):
            bar = self._bar_rect(chart, index, ticks[-1], positions)
            painter.fillRect(bar, self.owner._colors[index])
            if index == self.owner.active_index and percent > 0:
                painter.setPen(QColor('#253342'))
                painter.drawRect(bar)
        painter.setPen(QColor('#55636c'))
        painter.drawLine(chart.topLeft(), chart.bottomLeft())
        painter.drawLine(chart.bottomLeft(), chart.bottomRight())
        self._paint_labels(painter, chart, positions)

        metrics = painter.fontMetrics()
        title = self.owner.axis_title
        suffix = f' · {axis.note}' if axis is not None and axis.note else ''
        if self.owner.has_focused_range and not self.owner.full_range:
            partial = ' · rango parcial'
            if metrics.horizontalAdvance(title + partial) <= chart.width():
                suffix = partial
        available = max(0, int(chart.width()) - metrics.horizontalAdvance(suffix))
        x_title = metrics.elidedText(title, Qt.ElideRight, available) + suffix
        painter.drawText(QRectF(chart.left(), self.height() - 20, chart.width(), 17),
                         Qt.AlignCenter, x_title)
        painter.save()
        painter.translate(11, chart.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-chart.height() / 2, -8, chart.height(), 16),
                         Qt.AlignCenter, _AREA_HEADERS[1])
        painter.restore()

    def _paint_labels(self, painter, chart, positions):
        rows = self.owner.rows
        metrics = painter.fontMetrics()
        if self.owner.categorical:
            step_x = chart.width() / len(rows)
            for index, row in enumerate(rows):
                available = max(0, int(step_x - 4))
                label = row[2]
                if self.owner.raster_key and metrics.horizontalAdvance(label) > available:
                    label = format_decimal(row[0])
                    if metrics.horizontalAdvance(label) > step_x:
                        continue
                else:
                    label = metrics.elidedText(label, Qt.ElideRight, available)
                if label:
                    painter.drawText(QRectF(positions[index], chart.bottom() + 5, step_x, 16),
                                     Qt.AlignCenter, label)
            return

        axis = self.owner._raster_axis
        if axis is not None:
            label_width = max(metrics.horizontalAdvance(axis.label(value)) for value in axis.ticks(2)) + 6
            count = max(2, min(12, int(chart.width() / label_width) + 1))
            values = axis.ticks(count)
            center = values.index(0) if axis.centered else None
            self._paint_x_ticks(painter, chart, [axis.position(value, chart) for value in values],
                                [axis.label(value) for value in values], center=center)
            return

        boundaries = [row[0] for row in rows] + [rows[-1][1]]
        labels = [self.owner.axis_tick(value, extreme=index in (0, len(rows)))
                  for index, value in enumerate(boundaries)]
        if boundaries[0] == boundaries[-1]:
            painter.drawText(QRectF(chart.left(), chart.bottom() + 5, chart.width(), 16),
                             Qt.AlignCenter, labels[0])
            return

        self._paint_x_ticks(painter, chart, positions, labels)

    @staticmethod
    def _paint_x_ticks(painter, chart, positions, labels, *, center=None):
        metrics = painter.fontMetrics()
        label_width = max(metrics.horizontalAdvance(label) for label in labels) + 6
        indices = [0]
        ends = (len(labels) - 1,) if center is None else (center, len(labels) - 1)
        for end in ends:
            for index in range(indices[-1] + 1, end):
                position = positions[index]
                if position - positions[indices[-1]] >= label_width and positions[end] - position >= label_width:
                    indices.append(index)
            if end > indices[-1]:
                indices.append(end)
        for index in indices:
            x = positions[index]
            painter.drawLine(QPointF(x, chart.bottom()), QPointF(x, chart.bottom() + 3))
            painter.drawText(QRectF(x - label_width / 2, chart.bottom() + 5, label_width, 16),
                             Qt.AlignCenter, labels[index])


class BasinDistributionWidget(QWidget):
    """Keep the bar chart, table and an external map highlight in the same interval."""

    interval_hovered = pyqtSignal(object)
    range_changed = pyqtSignal()
    area_alignment = Qt.AlignRight
    table_height_limit = 210
    table_button_type = QToolButton
    preview_table_click = True
    whole_area_ticks = False
    chart_title_right_inset = 5

    def __init__(self, parent=None, *, chart_title, axis_label, unit='', table_title='Tabla de resultados',
                 empty_text='Sin datos', palette=_STOPS, show_heading=True, show_export_button=True):
        super().__init__(parent)
        self.chart_title = chart_title
        self.show_heading = show_heading
        self.axis_label = axis_label
        self.unit = unit
        self.empty_text = empty_text
        self.categorical = False
        self.raster_key = None
        self.viewer_clearance = 0.
        self._raster_axis = None
        self._focused_row_count = 0
        self._show_full_range = False
        self._palette_stops = tuple(palette)
        self.rows = ()
        self._colors = ()
        self._tint_selected_row = False
        self.active_index = None
        self._hover_index = None
        self.plot = _DistributionPlot(self)
        self.table = _IntervalTable(self)
        self.table.setHorizontalHeaderLabels(self.headers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.interval_hovered.connect(self._hover_interval)

        self.table_button = self.table_button_type(self)
        self.table_button.setText(table_title)
        self.table_button.setCheckable(True)
        self.table_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.table_button.toggled.connect(self._toggle_table)
        self._toggle_table(False)

        controls = QHBoxLayout()
        controls.addWidget(self.table_button)
        controls.addStretch()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        self.export = None
        if show_export_button:
            self.export = ChartExport(self.plot, self.export_dataset, chart_title, controls)
            self.chart_menu = self.export.menu
            layout.addWidget(self.export)
        else:
            self.chart_menu = ChartContextMenu(
                self.plot, chart_title, dataset=self.export_dataset, available=lambda: bool(self.rows),
                render=lambda: chart_image(self.plot, draw_children=False))
            layout.addWidget(self.plot)
        layout.addLayout(controls)
        layout.addWidget(self.table)
        self.table_button.setEnabled(False)

    @property
    def axis_title(self):
        return f'{self.axis_label} ({self.unit})' if self.unit and not self.categorical else self.axis_label

    def axis_tick(self, value, *, extreme=False):
        return format_decimal(value, '.9g')

    @property
    def headers(self):
        first = 'Clase' if self.categorical else (f'Intervalo ({self.unit})' if self.unit else 'Intervalo')
        return first, *_AREA_HEADERS

    def _toggle_table(self, visible):
        self.table_button.setArrowType(Qt.DownArrow if visible else Qt.RightArrow)
        self.table.setVisible(visible and bool(self.rows))
        if visible and self.active_index is not None:
            self.table.scrollToItem(self.table.item(self.active_index, 0))

    def _replace_distribution(self, rows, *, colors=None):
        rows = tuple(tuple(row) for row in rows)
        tint_selected_row = colors is not None
        if colors is None:
            colors = _bin_colors(len(rows), self._palette_stops)
        else:
            colors = tuple(QColor(color) for color in colors)
            if len(colors) != len(rows):
                raise ValueError('Cada intervalo debe tener un color.')
        self._hover_index = None
        self.set_active_index(None)
        self.rows, self._colors = rows, colors
        self._tint_selected_row = tint_selected_row
        self._focused_row_count = (_focused_slope_count(rows)
                                   if rows and self.raster_key == 'slope' and not self.categorical else len(rows))
        self._show_full_range &= self.has_focused_range
        self._update_raster_axis()
        self.table.setHorizontalHeaderLabels(self.headers)
        self.table.setRowCount(len(self.rows))
        self.table.clearSelection()
        for index, row in enumerate(self.rows):
            for column, value in enumerate(self._table_values(index, row)):
                item = QTableWidgetItem(value)
                item.setTextAlignment((Qt.AlignLeft if column == 0 else self.area_alignment) | Qt.AlignVCenter)
                if column == 0:
                    item.setIcon(_bin_icon(self._colors[index]))
                    if value != row[2]:
                        item.setToolTip(f'{row[2]} {self.unit}'.rstrip())
                self.table.setItem(index, column, item)
        height = (self.table.horizontalHeader().sizeHint().height() + 2 * self.table.frameWidth()
                  + len(self.rows) * self.table.verticalHeader().defaultSectionSize())
        self.table.setFixedHeight(min(self.table_height_limit, height))
        self.table_button.setEnabled(bool(self.rows))
        self._toggle_table(self.table_button.isChecked())
        if self.export is not None:
            self.export.set_available(bool(self.rows))
        self.plot.setToolTip('')
        self.plot.update()
        self.range_changed.emit()

    @property
    def has_focused_range(self):
        return self._focused_row_count < len(self.rows)

    @property
    def full_range(self):
        return self._show_full_range

    def _update_raster_axis(self):
        rows = self.rows if self.full_range else self.rows[:self._focused_row_count]
        self._raster_axis = _RasterAxis(rows, self.raster_key) if (
            rows and self.raster_key and not self.categorical) else None

    def set_full_range(self, enabled):
        enabled = bool(enabled and self.has_focused_range)
        if self.full_range != enabled:
            self._show_full_range = enabled
            self._update_raster_axis()
            self.plot.setToolTip('')
            self.plot.update()
            self.range_changed.emit()

    def reveal_index(self, index):
        if index is not None and self._focused_row_count <= index < len(self.rows):
            self.set_full_range(True)

    def range_note(self):
        if not self.has_focused_range or self.full_range:
            return ''
        if self.active_index is not None and self.active_index >= self._focused_row_count:
            lower, upper = self.rows[self.active_index][:2]
            return f'{interval_label(lower, upper)} {self.unit} fuera del gráfico'
        visible = self.rows[:self._focused_row_count]
        share = 100. * math.fsum(row[4] for row in visible) / math.fsum(row[4] for row in self.rows)
        limit = format_decimal(visible[-1][1], '.12g')
        percent = format_decimal(share, '.2f')
        return f'Hasta {limit} {self.unit} · {percent} % del área'

    def _table_values(self, _index, row):
        return _display_row(row)

    def color_for_index(self, index):
        return self._colors[index].name() if index is not None and 0 <= index < len(self._colors) else None

    def set_interval_colors(self, colors):
        colors = tuple(QColor(color) for color in colors)
        if len(colors) != len(self.rows):
            raise ValueError('Cada intervalo debe tener un color.')
        self._colors = colors
        self._tint_selected_row = True
        for index, color in enumerate(colors):
            self.table.item(index, 0).setIcon(_bin_icon(color))
        if self.active_index is not None:
            highlight = QBrush(self._row_highlight(self.active_index))
            for col in range(self.table.columnCount()):
                self.table.item(self.active_index, col).setData(Qt.BackgroundRole, highlight)
        self.plot.update()

    def _row_highlight(self, index):
        if not self._tint_selected_row:
            return _ROW_HIGHLIGHT
        color = QColor(self._colors[index])
        color.setAlpha(45)
        return color

    def set_active_index(self, index):
        if index is not None and not 0 <= index < len(self.rows):
            index = None
        old = self.active_index
        if old == index:
            return
        self.active_index = index
        highlight = QBrush(self._row_highlight(index)) if index is not None else None
        for row, brush in ((old, None), (index, highlight)):
            if row is not None:
                for column in range(self.table.columnCount()):
                    self.table.item(row, column).setData(Qt.BackgroundRole, brush)
        if index is not None and self.table.isVisible():
            self.table.scrollToItem(self.table.item(index, 0))
        self.plot.update()
        if self.has_focused_range and not self.full_range and any(
                row is not None and row >= self._focused_row_count for row in (old, index)):
            self.range_changed.emit()

    def _hover_interval(self, index):
        if index != self._hover_index:
            self._hover_index = index
            self.set_active_index(index)
            self.interval_hovered.emit(self.active_index)

    def _click_interval(self, index, _position):
        self._hover_interval(index)

    def export_dataset(self):
        if not self.rows:
            return None
        headers = self.headers
        rows = tuple((label, area, percent) for _, _, label, area, percent in self.rows)
        series = Series(headers[2], 0, 2, color=self.color_for_index(len(self.rows) // 2)[1:])
        return headers, rows, (Chart(self.chart_title, headers[0], headers[2], (series,), kind='bar'),)
