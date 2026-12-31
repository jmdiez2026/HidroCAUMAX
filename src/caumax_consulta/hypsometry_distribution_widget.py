"""Altitude-interval chart and copyable table for a basin's area distribution."""

import math

from qgis.PyQt.QtCore import QEvent, QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QTableWidgetItem,
                               QToolButton, QVBoxLayout, QWidget)

from .chart_export import ChartExport
from .chart_workbook import Chart, Series
from .morphology_table import MorphologyTable
from .native_decimal import format_decimal


_TITLE = 'Distribución altitudinal'
_HEADERS = ('Intervalo (m)', 'Área (km²)', 'Área (%)')
_STOPS = ('#253363', '#2d6c82', '#649487', '#a8b387', '#ccd158', '#e9bd48',
          '#e68235', '#b84232', '#761f31')
_ROW_HIGHLIGHT = QColor('#deeff9')


def _bin_colors(count):
    stops = [QColor(stop) for stop in _STOPS]
    colors = []
    for index in range(count):
        position = index * (len(stops) - 1) / max(1, count - 1)
        first = stops[int(position)]
        last = stops[min(int(position) + 1, len(stops) - 1)]
        fraction = position % 1
        colors.append(QColor(*(round(a + (b - a) * fraction)
                               for a, b in zip(first.getRgb()[:3], last.getRgb()[:3]))))
    return tuple(colors)


def _interval(lower, upper):
    start = format_decimal(lower, '.12g')
    return start if lower == upper else f'{start}–{format_decimal(upper, ".12g")}'


def _display_row(row):
    lower, upper, area, percent = row
    return _interval(lower, upper), format_decimal(area, '.3f'), format_decimal(percent, '.2f')


def _area_ticks(maximum):
    step = max(1., maximum) / 4.
    magnitude = 10 ** math.floor(math.log10(step))
    step = next(value * magnitude for value in (1, 2, 2.5, 5, 10) if value * magnitude >= step)
    return [index * step for index in range(math.ceil(maximum / step) + 1)] if maximum > 0 else [0., 1.]


class _IntervalTable(MorphologyTable):
    interval_hovered = pyqtSignal(object)

    def __init__(self, parent):
        super().__init__(0, len(_HEADERS), parent, copyable=True, compact_rows=True)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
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
        self.setAccessibleName(_TITLE)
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
        heights = (self.owner.rows[0][0], self.owner.rows[-1][1]) if self.owner.rows else (0,)
        margin = max(metrics.horizontalAdvance(format_decimal(value, '.9g')) for value in heights)
        return QRectF(self.rect()).adjusted(51, 26, -max(12, margin / 2 + 5), -40)

    def _index_at(self, position):
        chart = self.chart_rect()
        count = len(self.owner.rows)
        if not count or chart.width() <= 0 or not chart.contains(position):
            return None
        return min(count - 1, int((position.x() - chart.left()) * count / chart.width()))

    def mouseMoveEvent(self, event):
        index = self._index_at(QPointF(event.pos()))
        if index is None:
            self.setToolTip('')
        else:
            interval, area, percent = _display_row(self.owner.rows[index])
            self.setToolTip(f'{interval} m · {area} km² · {percent} %')
        self.owner._hover_interval(index)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.owner._hover_interval(self._index_at(QPointF(event.pos())))
        super().mousePressEvent(event)

    def leaveEvent(self, event):
        self.owner._hover_interval(None)
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('white'))
        painter.setRenderHint(QPainter.Antialiasing)
        font = self._chart_font()
        heading = QFont(font)
        heading.setBold(True)
        heading.setPixelSize(font.pixelSize() + 2)
        painter.setFont(heading)
        painter.setPen(QColor('#253342'))
        painter.drawText(QRectF(0, 3, self.width(), 19), Qt.AlignCenter, _TITLE)
        painter.setFont(font)
        if self.owner.rows:
            self._paint_distribution(painter)
        else:
            painter.setPen(QColor('#55636c'))
            painter.drawText(self.chart_rect(), Qt.AlignCenter, 'Sin datos de altitud')
        painter.end()

    def _paint_distribution(self, painter):
        rows = self.owner.rows
        chart = self.chart_rect()
        if chart.width() <= 0 or chart.height() <= 0:
            return
        step_x = chart.width() / len(rows)

        def x(interval):
            return chart.left() + interval * step_x

        ticks = _area_ticks(max(row[3] for row in rows))

        def y(percent):
            return chart.bottom() - percent / ticks[-1] * chart.height()

        if self.owner.active_index is not None:
            left = x(self.owner.active_index)
            painter.fillRect(QRectF(left, chart.top(), step_x, chart.height()), _ROW_HIGHLIGHT)
        for value in ticks:
            ordinate = y(value)
            painter.setPen(QColor('#e1e6e9'))
            painter.drawLine(QPointF(chart.left(), ordinate), QPointF(chart.right(), ordinate))
            painter.setPen(QColor('#55636c'))
            painter.drawText(QRectF(18, ordinate - 8, chart.left() - 23, 16),
                             Qt.AlignRight | Qt.AlignVCenter, format_decimal(value))
        for index, (_, _, _, percent) in enumerate(rows):
            inset = min(3., step_x * .10)
            bar = QRectF(x(index) + inset, y(percent), step_x - 2 * inset, chart.bottom() - y(percent))
            painter.fillRect(bar, self.owner._colors[index])
            if index == self.owner.active_index and percent > 0:
                painter.setPen(QColor('#253342'))
                painter.drawRect(bar)
        painter.setPen(QColor('#55636c'))
        painter.drawLine(chart.topLeft(), chart.bottomLeft())
        painter.drawLine(chart.bottomLeft(), chart.bottomRight())
        self._paint_altitudes(painter, chart, step_x)

        painter.drawText(QRectF(chart.left(), self.height() - 20, chart.width(), 17),
                         Qt.AlignCenter, 'Altitud (m)')
        painter.save()
        painter.translate(11, chart.center().y())
        painter.rotate(-90)
        painter.drawText(QRectF(-chart.height() / 2, -8, chart.height(), 16),
                         Qt.AlignCenter, _HEADERS[2])
        painter.restore()

    def _paint_altitudes(self, painter, chart, step_x):
        rows = self.owner.rows
        boundaries = [row[0] for row in rows] + [rows[-1][1]]
        labels = [format_decimal(value, '.9g') for value in boundaries]
        if boundaries[0] == boundaries[-1]:
            painter.drawText(QRectF(chart.left(), chart.bottom() + 5, chart.width(), 16),
                             Qt.AlignCenter, labels[0])
            return

        metrics = painter.fontMetrics()
        label_width = max(metrics.horizontalAdvance(label) for label in labels) + 6
        stride = max(1, math.ceil(label_width / step_x))
        indices = list(range(0, len(rows), stride))
        if len(indices) > 1 and len(rows) - indices[-1] < stride:
            indices.pop()
        for index in (*indices, len(rows)):
            x = chart.left() + index * step_x
            painter.drawLine(QPointF(x, chart.bottom()), QPointF(x, chart.bottom() + 3))
            painter.drawText(QRectF(x - label_width / 2, chart.bottom() + 5, label_width, 16),
                             Qt.AlignCenter, labels[index])


class HypsometryDistributionWidget(QWidget):
    """Keep the bar chart, table and an external map highlight in the same interval."""

    interval_hovered = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = ()
        self._colors = ()
        self.active_index = None
        self._hover_index = None
        self.plot = _DistributionPlot(self)
        self.table = _IntervalTable(self)
        self.table.setHorizontalHeaderLabels(_HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.interval_hovered.connect(self._hover_interval)

        self.table_button = QToolButton(self)
        self.table_button.setText('Tabla hipsometría')
        self.table_button.setCheckable(True)
        self.table_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.table_button.toggled.connect(self._toggle_table)
        self._toggle_table(False)

        controls = QHBoxLayout()
        controls.addWidget(self.table_button)
        controls.addStretch()
        self.export = ChartExport(self.plot, self.export_dataset, _TITLE, controls)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)
        layout.addWidget(self.export)
        layout.addLayout(controls)
        layout.addWidget(self.table)
        self.table_button.setEnabled(False)

    def _toggle_table(self, visible):
        self.table_button.setArrowType(Qt.DownArrow if visible else Qt.RightArrow)
        self.table.setVisible(visible and bool(self.rows))
        if visible and self.active_index is not None:
            self.table.scrollToItem(self.table.item(self.active_index, 0))

    def set_distribution(self, rows):
        self._hover_index = None
        self.set_active_index(None)
        self.rows = tuple(tuple(row) for row in rows)
        self._colors = _bin_colors(len(self.rows))
        self.table.setRowCount(len(self.rows))
        self.table.clearSelection()
        for index, row in enumerate(self.rows):
            swatch = QPixmap(12, 12)
            swatch.fill(self._colors[index])
            for column, value in enumerate(_display_row(row)):
                item = QTableWidgetItem(value)
                item.setTextAlignment((Qt.AlignLeft if column == 0 else Qt.AlignRight) | Qt.AlignVCenter)
                if column == 0:
                    item.setIcon(QIcon(swatch))
                self.table.setItem(index, column, item)
        height = (self.table.horizontalHeader().sizeHint().height() + 2 * self.table.frameWidth()
                  + len(self.rows) * self.table.verticalHeader().defaultSectionSize())
        self.table.setFixedHeight(min(210, height))
        self.table_button.setEnabled(bool(self.rows))
        self._toggle_table(self.table_button.isChecked())
        self.export.set_available(bool(self.rows))
        self.plot.update()

    def color_for_index(self, index):
        return self._colors[index].name() if index is not None and 0 <= index < len(self._colors) else None

    def set_active_index(self, index):
        if index is not None and not 0 <= index < len(self.rows):
            index = None
        old = self.active_index
        if old == index:
            return
        self.active_index = index
        for row, color in ((old, QColor()), (index, _ROW_HIGHLIGHT)):
            if row is not None:
                for column in range(self.table.columnCount()):
                    self.table.item(row, column).setBackground(color)
        if index is not None and self.table.isVisible():
            self.table.scrollToItem(self.table.item(index, 0))
        self.plot.update()

    def _hover_interval(self, index):
        if index != self._hover_index:
            self._hover_index = index
            self.set_active_index(index)
            self.interval_hovered.emit(self.active_index)

    def export_dataset(self):
        if not self.rows:
            return None
        rows = tuple((_interval(lower, upper), area, percent) for lower, upper, area, percent in self.rows)
        series = Series(_HEADERS[2], 0, 2, color=self.color_for_index(len(self.rows) // 2)[1:])
        return _HEADERS, rows, (Chart(_TITLE, _HEADERS[0], _HEADERS[2], (series,), kind='bar'),)
