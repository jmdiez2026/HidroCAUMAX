"""Linked table/plot and reversible result-window integration for CAUMAX."""
from copy import deepcopy
from itertools import zip_longest
import math

from qgis.PyQt.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from qgis.PyQt.QtWidgets import (
    QApplication, QAbstractItemView, QCheckBox,
    QDialog, QDialogButtonBox, QDoubleSpinBox, QGridLayout, QGroupBox,
    QBoxLayout, QHBoxLayout, QHeaderView, QLabel, QSizePolicy,
    QSplitter, QTableWidget, QTableWidgetItem, QToolTip, QVBoxLayout, QWidget,
)
from qgis.PyQt.QtCore import QLocale

from .chart_export import ChartContextMenu
from .chart_workbook import Chart, Series
from .native_decimal import format_decimal
from .quantile_graphics import _diamond, integer_log_ticks
from .rainfall_table import EXTERNAL_COLOR, RainfallColorDelegate
from .rational_frequency import (
    ORDINARY_FLOOD, PERIODS, FrequencyPoint, RationalFrequency, capture_frequency,
    cedex_frequency, frequency_after_edit, frequency_from_query,
)


def display(value, decimals=3):
    return format_decimal(value, f'.{decimals}f').rstrip('0').rstrip(',')


def display_flow(value):
    return format_decimal(value, '.2f')


def period_flow_label(period, flow):
    """Label an actual rational-method quantile as Tn; Q with Spanish decimals."""
    return f'T{display(period)}; {display_flow(flow)}'


def integer_ticks(low, high, count=9):
    step = max(1, math.ceil((high - low) / max(5, count - 1)))
    step = min(step, max(1, math.floor((high - low) / 6)))
    return list(range(math.ceil(low / step) * step, math.floor(high / step) * step + 1, step))


class FrequencyPlot(QWidget):
    selected = pyqtSignal(float, bool)
    TOP_MARGIN = 22
    BOTTOM_MARGIN = 45
    EXTERNAL_COLOR = '#B22263'

    def __init__(self, model, parent=None, *, visual_scale=1.0):
        super().__init__(parent)
        self.visual_scale = visual_scale
        self.TOP_MARGIN = round(type(self).TOP_MARGIN * visual_scale)
        self.BOTTOM_MARGIN = round(type(self).BOTTOM_MARGIN * visual_scale)
        if visual_scale != 1.0:
            font = self.font()
            if font.pointSizeF() > 0:
                font.setPointSizeF(font.pointSizeF() * visual_scale)
            else:
                font.setPixelSize(max(1, round(font.pixelSize() * visual_scale)))
            self.setFont(font)
        self.model = model
        self.points = model.points + ((model.ordinary_flood,) if model.ordinary_flood is not None else ())
        self._comparison = None
        self.hidden_series = set()
        self.selected_source = 'cedex'
        self.selected_period = model.accepted_period
        self.selected_ordinary = bool(model.accepted_ordinary and model.ordinary_flood is not None)
        self.labels = False
        self.grid = True
        self.logarithmic = True
        self.color = QColor('#236c9c')
        self.line_width = 2 * visual_scale
        self.line_style = Qt.SolidLine
        self._drag = None
        self.setMinimumSize(round(400 * visual_scale), round(220 * visual_scale))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('Gráfico de periodo de retorno y caudal punta')
        self.reset_view()
        self.chart_menu = ChartContextMenu(self, 'Caudal punta y periodo de retorno',
                                           dataset=self._export_dataset, available=self._visible_points)

    def _export_dataset(self):
        x_title, y_title = 'Periodo de retorno (años)', 'Caudal punta (m³/s)'
        groups = {}
        visible = self._visible_points()
        for source, point in visible:
            groups.setdefault(source, []).append(point)
        if not groups:
            return None
        headers, columns, series = [], [], []
        for source, points in groups.items():
            name, color = ('CEDEX', self.color.name()) if source == 'cedex' else ('Externo', self.EXTERNAL_COLOR)
            index = len(headers)
            series.append(Series(name, index, index + 1, color[1:],
                                 width=2 if source == 'cedex' else 0, marker='FFFFFF'))
            headers.extend((f'{x_title} · {name}', f'{y_title} · {name}', f'Origen · {name}'))
            columns.extend(zip(*((p.period, p.flow, p.origin)
                                 for p in sorted(points, key=lambda p: p.period))))
        return tuple(headers), tuple(zip_longest(*columns)), (
            Chart('Caudal punta y periodo de retorno', x_title, y_title, tuple(series),
                  x_log=self.logarithmic),)

    def transform(self, period):
        return math.log10(period) if self.logarithmic else period

    def set_comparison(self, cedex_points, external_points):
        """Display both sources independently of the lookup controls."""
        comparison = {key: tuple(p for p in points if p.flow is not None)
                      for key, points in (('cedex', cedex_points), ('external', external_points))}
        if comparison == self._comparison:
            return
        self._comparison = comparison
        self.hidden_series.intersection_update(k for k, points in comparison.items() if points)
        if not comparison['external']:
            self.hidden_series.clear()
        self.selected_source = ('external' if any(self._same_row(point) for point in comparison['external'])
                                else 'cedex')
        self.reset_view()

    def _visible_points(self):
        if self._comparison is None:
            return [('cedex', p) for p in self.points if p.flow is not None]
        return [(key, p) for key, points in self._comparison.items() if key not in self.hidden_series
                for p in points]

    def _legend(self):
        if not self._comparison or not self._comparison['external']:
            return ()
        keys = [key for key, points in self._comparison.items() if points]
        fm = self.fontMetrics()
        height = fm.height() + 6
        for labels in ({'cedex': 'Qp-CEDEX', 'external': 'Qp-Externo'},
                       {'cedex': 'CEDEX', 'external': 'Externo'}):
            widths = [fm.horizontalAdvance(labels[key]) + 27 for key in keys]
            total = sum(widths) + 6 * (len(keys) - 1)
            if total <= self.width():
                break
        stacked = total > self.width()
        left = (self.width() - total) / 2
        items = []
        for index, (key, width) in enumerate(zip(keys, widths)):
            if stacked:
                left = (self.width() - width) / 2
            box = QRectF(left, height * index if stacked else 0, width, height)
            items.append((box, key, labels[key]))
            left += width + 6
        return items

    def legend_items(self):
        return tuple((box, key) for box, key, _ in self._legend())

    def _draw_legend(self, painter):
        painter.save()
        for box, key, title in self._legend():
            active = key not in self.hidden_series
            color = self.color if key == 'cedex' else QColor(self.EXTERNAL_COLOR)
            if not active:
                color = QColor('#96a0a8')
            painter.setPen(QPen(color, 1.6))
            center = QPointF(box.left() + 11, box.center().y())
            if key == 'cedex':
                painter.drawLine(center - QPointF(9, 0), center + QPointF(9, 0))
                painter.setBrush(QColor('white'))
                painter.drawEllipse(center, 3.5, 3.5)
            else:
                painter.setBrush(color if active else Qt.NoBrush)
                _diamond(painter, center, 5)
            painter.setPen(QColor('#233f52') if active else color)
            painter.drawText(box.adjusted(24, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, title)
        painter.restore()

    def reset_view(self):
        visible = self._visible_points()
        periods = [p.period for _, p in visible] or [2., 500.]
        low, high = min(periods), max(periods)
        if low == high:
            low, high = max(2, low / 2), min(500, high * 2)
        top = max((p.flow for _, p in visible), default=0.)
        minimum = 1. if self._comparison and self._comparison['external'] else 5.
        self.view = [self.transform(low), self.transform(high), 0, max(minimum, math.ceil(top * 1.15))]
        self.update()

    def plot_rect(self):
        metrics = self.fontMetrics()
        ylabels = integer_ticks(self.view[2], self.view[3]) or [0]
        left = max(metrics.horizontalAdvance(str(v)) for v in ylabels) + 33 * self.visual_scale
        legend = self._legend()
        top = max(self.TOP_MARGIN, legend[-1][0].bottom() + 9) if legend else self.TOP_MARGIN
        return QRectF(left, top, max(1, self.width() - left - 24 * self.visual_scale),
                      max(1, self.height() - top - self.BOTTOM_MARGIN))

    def coordinate(self, period, flow):
        rect = self.plot_rect()
        x0, x1, y0, y1 = self.view
        return QPointF(rect.left() + (self.transform(period) - x0) / (x1 - x0) * rect.width(),
                       rect.bottom() - (flow - y0) / (y1 - y0) * rect.height())

    def ticks(self):
        x0, x1, y0, y1 = self.view
        if self.logarithmic:
            low, high = 10 ** x0, 10 ** x1
            # log10/10** round-off must not replace an exact 500-year endpoint
            # by a 499-year tick or hide the 2-year endpoint.
            low = round(low) if math.isclose(low, round(low), abs_tol=1e-9) else low
            high = round(high) if math.isclose(high, round(high), abs_tol=1e-9) else high
            xticks = integer_log_ticks(low, high, max(6, min(12, self.width() // 65)))
        else:
            xticks = integer_ticks(x0, x1, max(6, self.width() // 65))
        if self.width() < 350 and len(xticks) > 2:
            metrics = self.fontMetrics()
            edges = [(self.coordinate(value, y0).x(), metrics.horizontalAdvance(str(value)) / 2)
                     for value in xticks]
            visible = [xticks[0]]
            first_x, half_width = edges[0]
            left = first_x + half_width + 4
            right = edges[-1][0] - edges[-1][1] - 4
            for value, (x, half_width) in zip(xticks[1:-1], edges[1:-1]):
                if x - half_width >= left and x + half_width <= right:
                    visible.append(value)
                    left = x + half_width + 4
            xticks = [*visible, xticks[-1]] if left <= edges[-1][0] - edges[-1][1] else visible
        count_y = max(6, min(10, int(self.plot_rect().height() / (self.fontMetrics().height() + 8))))
        yticks = integer_ticks(y0, y1, count_y)
        if self._comparison and self._comparison['external'] and len(yticks) > 1:
            spacing = self.plot_rect().height() * (yticks[1] - yticks[0]) / (y1 - y0)
            step = max(1, math.ceil((self.fontMetrics().height() + 1) / spacing))
            yticks = yticks[::step]
        return xticks, yticks

    def paintEvent(self, event):
        painter = QPainter(self)
        s = self.visual_scale
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor('white'))
        painter.setFont(self.font())
        self._draw_legend(painter)
        rect = self.plot_rect()
        metrics = self.fontMetrics()
        xticks, yticks = self.ticks()
        for p in xticks:
            x = self.coordinate(p, self.view[2]).x()
            if self.grid:
                painter.setPen(QPen(QColor('#e2e7ec'), s))
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(QColor('#303d48'))
            text = str(p)
            painter.drawLine(QPointF(x, rect.bottom()), QPointF(x, rect.bottom() + 4 * s))
            painter.drawText(QRectF(x - metrics.horizontalAdvance(text) / 2 - 2 * s,
                                   rect.bottom() + 4 * s, metrics.horizontalAdvance(text) + 4 * s, 18 * s),
                             Qt.AlignCenter, text)
        for q in yticks:
            y = self.coordinate(2., q).y()
            if self.grid:
                painter.setPen(QPen(QColor('#e2e7ec'), s))
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            painter.setPen(QColor('#303d48'))
            painter.drawText(QRectF(20 * s, y - 10 * s, rect.left() - 28 * s, 20 * s), Qt.AlignRight | Qt.AlignVCenter, str(q))
        painter.setPen(QPen(QColor('#677581'), s))
        painter.drawRect(rect)
        x_title = 'Periodo de retorno (T) · años'
        if metrics.horizontalAdvance(x_title) > rect.width():
            x_title = 'T (años)'
        painter.drawText(QRectF(rect.left(), rect.bottom() + 23 * s, rect.width(), 20 * s),
                         Qt.AlignCenter, x_title)
        painter.save()
        painter.translate(14 * s, rect.center().y())
        painter.rotate(-90)
        y_title = 'Caudal punta (m³/s)'
        if self._comparison and metrics.horizontalAdvance(y_title) > rect.height():
            y_title = 'Qp (m³/s)'
        painter.drawText(QRectF(-rect.height() / 2, -12 * s, rect.height(), 24 * s),
                         Qt.AlignCenter, y_title)
        painter.restore()
        painter.save()
        painter.setClipRect(rect.adjusted(-s, -s, s, s))
        visible = self._visible_points()
        known = self.model.known if self._comparison is None else sorted(
            (p.period, p.flow) for source, p in visible
            if source == 'cedex' and p.origin not in (ORDINARY_FLOOD, 'Extrapolación T → Q'))
        painter.setPen(QPen(self.color, self.line_width, self.line_style))
        painter.drawPath(self._curve_path(known))
        if not visible and self.hidden_series:
            painter.setPen(QColor('#4B5B65'))
            painter.drawText(rect.adjusted(2, 2, -2, -2), Qt.AlignCenter | Qt.TextWordWrap,
                             'Activa una serie en la leyenda.')
        extrapolated = sorted((p.period, p.flow) for source, p in visible
                              if source == 'cedex' and p.origin == 'Extrapolación T → Q')
        if extrapolated and known:
            painter.setPen(QPen(self.color, self.line_width, Qt.DashLine))
            if extrapolated[0][0] < known[0][0]:
                painter.drawPath(self._curve_path((extrapolated[0], known[0])))
            if extrapolated[-1][0] > known[-1][0]:
                painter.drawPath(self._curve_path((known[-1], extrapolated[-1])))
        painter.setClipRect(rect.adjusted(-7 * s, -7 * s, 7 * s, 7 * s))
        # Paint the selected point last, including when a manual T coincides
        # with the regional MCO period and both quantiles share a position.
        for source, point in sorted(visible, key=lambda pair: self._is_selected(pair[1], pair[0])):
            selected = self._is_selected(point, source)
            pos = self.coordinate(point.period, point.flow)
            if source == 'external':
                painter.setPen(QPen(QColor('#b77900' if selected else 'white'), (2 if selected else 1.2) * s))
                painter.setBrush(QColor('#ffdb4d' if selected else self.EXTERNAL_COLOR))
                _diamond(painter, pos, (7 if selected else 6) * s)
                continue
            painter.setPen(QPen(QColor('#b77900') if selected else self.color, 2 * s))
            painter.setBrush(QColor('#ffdb4d') if selected else QColor('white'))
            radius = (6 if selected else 4) * s
            painter.drawEllipse(pos, radius, radius)
        painter.restore()
        if self.labels:
            # Keep labels clear of all symbols, including the other series.
            occupied = [QRectF(pos.x() - 7*s, pos.y() - 7*s, 14*s, 14*s)
                        for _, point in visible for pos in (self.coordinate(point.period, point.flow),)]
            for source, point in sorted(visible, key=lambda pair: not self._is_selected(pair[1], pair[0])):
                pos = self.coordinate(point.period, point.flow)
                if not rect.adjusted(-.5, -.5, .5, .5).contains(pos):
                    continue
                text = period_flow_label(point.period, point.flow)
                if point.origin == ORDINARY_FLOOD:
                    text = 'MCO · ' + text
                width = metrics.horizontalAdvance(text) + 8 * s
                height = metrics.height() + 4 * s
                for dx, dy in ((8 * s, -height - 4 * s), (8 * s, 5 * s), (-width - 8 * s, -height - 4 * s),
                               (-width - 8 * s, 5 * s), (8 * s, -2 * height - 4 * s)):
                    label = QRectF(pos.x() + dx, pos.y() + dy, width, height)
                    if rect.contains(label) and not any(label.intersects(other) for other in occupied):
                        painter.fillRect(label, QColor(255, 255, 255, 225))
                        painter.setPen(QColor(self.EXTERNAL_COLOR if source == 'external' else '#303d48'))
                        painter.drawText(label, Qt.AlignCenter, text)
                        occupied.append(label)
                        break

    def _same_row(self, point):
        return ((point.origin == ORDINARY_FLOOD) == self.selected_ordinary
                and math.isclose(point.period, self.selected_period, rel_tol=1e-10))

    def _is_selected(self, point, source=None):
        return self._same_row(point) and (source is None or source == self.selected_source)

    def _curve_path(self, known):
        curve = QPainterPath()
        for index, ((p1, q1), (p2, q2)) in enumerate(zip(known, known[1:])):
            if not index:
                curve.moveTo(self.coordinate(p1, q1))
            for step in range(1, 33):
                fraction = step / 32
                period = math.exp(math.log(p1) + fraction * math.log(p2 / p1))
                curve.lineTo(self.coordinate(period, q1 + fraction * (q2 - q1)))
        return curve

    def _nearest(self, position):
        candidates = [(math.hypot(self.coordinate(p.period, p.flow).x() - position.x(),
                                 self.coordinate(p.period, p.flow).y() - position.y()), source, p)
                      for source, p in self._visible_points() if
                      self.plot_rect().adjusted(-.5, -.5, .5, .5).contains(self.coordinate(p.period, p.flow))]
        if not candidates:
            return None, None
        distance, source, point = min(candidates, key=lambda item: (
            item[0], not self._is_selected(item[2], item[1]), item[2].origin == ORDINARY_FLOOD))
        return (source, point) if distance <= 10 else (None, None)

    def nearest(self, position):
        return self._nearest(position)[1]

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            for box, source in self.legend_items():
                if box.contains(event.pos()):
                    self.hidden_series.symmetric_difference_update({source})
                    self.reset_view()
                    event.accept()
                    return
            source, point = self._nearest(event.pos())
            if point is not None:
                self.selected_source = source
                self.selected.emit(point.period, point.origin == ORDINARY_FLOOD)
            elif self.plot_rect().contains(event.pos()):
                self._drag = (event.pos(), list(self.view))
                self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag:
            initial, view = self._drag
            rect = self.plot_rect()
            dx = (event.pos().x() - initial.x()) / rect.width() * (view[1] - view[0])
            dy = (event.pos().y() - initial.y()) / rect.height() * (view[3] - view[2])
            dx = min(dx, view[0] - (0 if self.logarithmic else 1))
            dy = max(dy, -view[2])
            self.view = [view[0] - dx, view[1] - dx, view[2] + dy, view[3] + dy]
            # Bound arbitrary dragging to avoid overflow in logarithmic axes.
            if self.logarithmic and self.view[1] > 6:
                self.view[:2] = view[:2]
            self.update()
        else:
            if any(box.contains(event.pos()) for box, _ in self.legend_items()):
                self.setCursor(Qt.PointingHandCursor)
                QToolTip.hideText()
                return
            self.unsetCursor()
            source, point = self._nearest(event.pos())
            if point:
                prefix = ORDINARY_FLOOD + '\n' if point.origin == ORDINARY_FLOOD else ''
                if self._comparison and self._comparison['external']:
                    prefix += 'Qp-Externo · ' if source == 'external' else 'Qp-CEDEX · '
                QToolTip.showText(event.globalPos(), prefix
                    + f'T = {display(point.period)} años · Q = {display_flow(point.flow)} m³/s'
                    + (' (extrapolado)' if point.origin == 'Extrapolación T → Q' else ''), self)
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.unsetCursor()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        rect = self.plot_rect()
        pos = event.position() if hasattr(event, 'position') else event.posF()
        if not rect.contains(pos):
            event.ignore()
            return
        factor = .8 if event.angleDelta().y() > 0 else 1.25
        x0, x1, y0, y1 = self.view
        span_x = min(6 if self.logarithmic else 5000, max(.08 if self.logarithmic else 5, (x1 - x0) * factor))
        span_y = max(5, (y1 - y0) * factor)
        fx, fy = (pos.x() - rect.left()) / rect.width(), (rect.bottom() - pos.y()) / rect.height()
        nx = max(0 if self.logarithmic else 1, x0 + fx * (x1 - x0 - span_x))
        if self.logarithmic:
            nx = min(nx, 6 - span_x)
        ny = max(0, y0 + fy * (y1 - y0 - span_y))
        self.view = [nx, nx + span_x, ny, ny + span_y]
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        self.reset_view()


class PeakFlowTable(QTableWidget):
    """IC-5.2 shows the same return periods before and after computing Qp."""

    HEADERS = ('Periodo de\nretorno T (años)', 'Caudal punta\n(m³/s)')
    EMBEDDED_HEADERS = ('T\naños', 'Qp-CEDEX\n(m³/s)', 'Qp-Externo\n(m³/s)')
    EXTERNAL_COLUMN = 2

    def __init__(self, parent, *, embedded=True):
        headers = self.EMBEDDED_HEADERS if embedded else self.HEADERS
        super().__init__(0, len(headers), parent)
        self._external_periods = set()
        self.setHorizontalHeaderLabels(headers)
        header = self.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Fixed if embedded else QHeaderView.Stretch)
        if embedded:
            header.setDefaultAlignment(Qt.AlignCenter)
            header.setHighlightSections(False)
            font = header.font()
            font.setBold(False)
            header.setFont(font)
            self.setItemDelegateForColumn(self.EXTERNAL_COLUMN, RainfallColorDelegate(self))
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setStyleSheet('QTableWidget::item:selected { background-color: #003366; color: white; }')
        palette = self.palette()
        for state in (QPalette.Active, QPalette.Inactive):
            palette.setColor(state, QPalette.Highlight, QColor('#003366'))
            palette.setColor(state, QPalette.HighlightedText, QColor('white'))
        self.setPalette(palette)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setMinimumWidth(136 if embedded else 230)
        self.verticalHeader().setMinimumSectionSize(20)
        self.verticalHeader().setDefaultSectionSize(24)

    def set_pending(self, rainfall):
        periods = set(PERIODS).union(point.period for point in rainfall.points)
        self.set_rainfall(rainfall)
        self.set_points([FrequencyPoint(t, None, 'Pendiente') for t in sorted(periods)])
        self.resizeRowsToContents()
        self.fit_columns()
        self.setFixedHeight(self.horizontalHeader().sizeHint().height()
                            + self.verticalHeader().length() + 2 * self.frameWidth())

    def set_points(self, ordered):
        self.setRowCount(len(ordered))
        for row, point in enumerate(ordered):
            is_ordinary = point.origin == ORDINARY_FLOOD
            values = (display(point.period) + (' (MCO)' if is_ordinary else ''),
                      '—' if point.flow is None else display_flow(point.flow))
            tooltip = (f'{ORDINARY_FLOOD}\nT = {display(point.period)} años · Qp = {values[1]} m³/s\n{point.note}'
                       if is_ordinary else point.note or f'T = {display(point.period)} · Q = {values[1]}')
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, point.period)
                item.setData(Qt.UserRole + 1, is_ordinary)
                item.setToolTip(tooltip)
                item.setTextAlignment(Qt.AlignCenter)
                self.setItem(row, column, item)
        if self.columnCount() == len(self.EMBEDDED_HEADERS):
            self.set_comparison(ordered, ())

    def set_comparison(self, cedex_points, external_points):
        # A regional MCO can have the same T as a standard quantile.
        references = {(p.period, p.origin == ORDINARY_FLOOD): p for p in cedex_points}
        external = {(p.period, p.origin == ORDINARY_FLOOD): p for p in external_points}
        for row in range(self.rowCount()):
            label = self.item(row, 0)
            key = label.data(Qt.UserRole), label.data(Qt.UserRole + 1)
            for col, source, point in ((1, 'CEDEX', references.get(key)),
                                        (self.EXTERNAL_COLUMN, 'Externo', external.get(key))):
                value = point.flow if point else None
                text = display_flow(value) if value is not None else '—' if col == 1 else ''
                item = QTableWidgetItem(text)
                item.setData(Qt.UserRole, key[0])
                item.setData(Qt.UserRole + 1, key[1])
                item.setTextAlignment(Qt.AlignCenter)
                if value is not None:
                    item.setToolTip(f'Qp-{source} · T = {display(key[0])} años · {text} m³/s'
                                    + (f'\n{point.note}' if point.note else ''))
                elif point and point.note:
                    item.setToolTip(point.note)
                if col == self.EXTERNAL_COLUMN:
                    item.setBackground(QColor(EXTERNAL_COLOR if value is not None else 'white'))
                    item.setForeground(QColor('black'))
                self.setItem(row, col, item)

    def set_rainfall(self, curve):
        # Track the source even while its external Qp is still pending.
        self._external_periods = {p.period for p in curve.points
                                  if p.origin == 'manual' and p.flow is not None}

    def needs_external_flow(self, period):
        return period in self._external_periods

    def fit_columns(self, available=None):
        header = self.horizontalHeader()
        metrics = header.fontMetrics()
        widths = []
        for column, heading in enumerate(self.EMBEDDED_HEADERS):
            label = max(metrics.horizontalAdvance(line) for line in heading.splitlines())
            data = max((self.fontMetrics().horizontalAdvance(self.item(row, column).text())
                        for row in range(self.rowCount())), default=0)
            widths.append(max(label, data))
        padding = 12 if available is None else min(12, max(6, (available - sum(widths)) // len(widths)))
        for column, width in enumerate(widths):
            self.setColumnWidth(column, width + padding)
        self.setFixedWidth(header.length() + 2 * self.frameWidth())


class RationalFrequencyWidget(QWidget):
    EXTRAPOLATION_TEXT = 'Permitir extrapolación'
    PLOT_HEIGHT = 268

    def __init__(self, model, parent=None, *, embedded=False, manual=False):
        super().__init__(parent)
        self._embedded = embedded
        self._manual = manual
        self._comparison_data = None
        self.query_model = model
        self._table_fit_timer = QTimer(self)
        self._table_fit_timer.setSingleShot(True)
        self._table_fit_timer.timeout.connect(self._fit_embedded_table)
        self._forward_query_layout = None
        self._forward_text = ''
        self.model = model
        self.rows = {p.period: p for p in model.points}
        self.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4 if embedded else 10)
        summary = ('La curva interpola en ln(T) solo entre los caudales Qp-CEDEX disponibles. '
                   if manual else '')
        description = QLabel(summary + 'Seleccione una fila o un punto para resaltarlo en ambos.', self)
        description.setWordWrap(True)
        layout.addWidget(description)
        self.splitter = splitter = QSplitter(Qt.Horizontal, self)
        self.table = PeakFlowTable(self, embedded=embedded)
        if embedded:
            self.table.verticalHeader().setDefaultSectionSize(max(20, self.table.fontMetrics().height() + 5))
            self.table.viewport().installEventFilter(self)
            self.table.installEventFilter(self)
            self.table.horizontalHeader().installEventFilter(self)
        self.plot = FrequencyPlot(model, self, visual_scale=.95 if embedded else 1.0)
        plot_height = round(round(self.PLOT_HEIGHT * .8) * .95) if embedded else self.PLOT_HEIGHT
        if embedded:
            self.plot.setMinimumWidth(110)
            splitter.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            self.plot.setFixedHeight(plot_height)
            splitter.setChildrenCollapsible(False)
        else:
            self.plot.setFixedSize(422, plot_height)
        splitter.setFixedHeight(plot_height)
        table_host = QWidget(splitter)
        table_layout = QVBoxLayout(table_host)
        # The embedded table uses the whole chart height for complete rows.
        table_layout.setContentsMargins(0, 0 if embedded else self.plot.TOP_MARGIN,
                                       0, 0 if embedded else self.plot.BOTTOM_MARGIN)
        table_layout.setSpacing(0)
        table_layout.addWidget(self.table)
        splitter.addWidget(table_host)
        splitter.addWidget(self.plot)
        splitter.setStretchFactor(0, int(not embedded))
        splitter.setStretchFactor(1, int(embedded))
        splitter.setSizes([250, 400 if embedded else 422])
        layout.addWidget(splitter, 1)
        controls_host = QWidget(self)
        if embedded:
            controls_host.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._plot_controls_layout = controls = QGridLayout(controls_host)
        controls.setContentsMargins(0, 0, 0, 0)
        self._plot_control_positions = None
        controls.setSpacing(6 if embedded else 12)
        self.labels_check = QCheckBox('Etiqueta', self)
        self.grid_check = QCheckBox('Cuadrícula', self)
        self.grid_check.setChecked(True)
        self.log_check = QCheckBox('Escala logarítmica T', self)
        self.log_check.setChecked(True)
        if embedded:
            # Reserve only the checkbox's natural height below the table.
            self._labels_host = labels_host = QWidget(table_host)
            labels_layout = QVBoxLayout(labels_host)
            labels_layout.setContentsMargins(0, 4, 0, 0)
            labels_layout.addWidget(self.labels_check, 0, Qt.AlignLeft | Qt.AlignTop)
            labels_layout.addStretch(1)
            table_layout.addWidget(labels_host)
            self.grid_check.hide()
            self.log_check.hide()
            controls_host.hide()
        else:
            for column, check in enumerate((self.labels_check, self.grid_check, self.log_check)):
                controls.addWidget(check, 0, column)
            controls.setColumnStretch(3, 1)
            layout.addWidget(controls_host)
        queries = QVBoxLayout()
        if embedded:
            queries.setSpacing(3)
            self.reference_notice = QLabel(self)
            self.reference_notice.setWordWrap(True)
            self.reference_notice.setStyleSheet(
                'QLabel { background: #eaf3fb; color: #173c59; border-left: 3px solid #147eb5; padding: 4px; }')
            self.reference_notice.hide()
            queries.addWidget(self.reference_notice)
        ordinary = model.ordinary_flood
        initial_period = model.accepted_period
        initial_flow = model.accepted_flow
        initial_ordinary = bool(model.accepted_ordinary and ordinary is not None)
        self.period_spin = self._spin(2, 500 if manual else 1e6, initial_period,
                                      decimals=3 if manual else (1 if ordinary is not None else 0))
        self.flow_spin = self._spin(0, max(1e6, initial_flow * 100), initial_flow)
        self.flow_spin.setDecimals(2)
        self.forward_result, self.inverse_result = QLabel(self), QLabel(self)
        self.forward_result.setWordWrap(True)
        self.inverse_result.setWordWrap(True)
        self.extrapolation_check = QCheckBox(self.EXTRAPOLATION_TEXT, self)
        self.extrapolation_check.setChecked(False)
        self.extrapolation_check.setToolTip('Prolonga la tendencia de los dos valores extremos fuera '
            'del intervalo disponible. No modifica el cálculo de CAUMAX.')
        queries.addWidget(self._query_box('Periodo → caudal', 'Periodo de retorno (T) · años',
                                         self.period_spin, self.forward_result, self.extrapolation_check))
        if manual:
            self.extrapolation_check.hide()
        queries.addWidget(self._query_box('Caudal → periodo', 'Caudal punta (m³/s)',
                                         self.flow_spin, self.inverse_result))
        layout.addLayout(queries)
        unavailable = [p for p in model.points if p.flow is None]
        if unavailable:
            warning = QLabel('Periodos sin caudal: ' + ', '.join(display(p.period) for p in unavailable)
                             + ' años. ' + ' '.join(dict.fromkeys(p.note for p in unavailable)), self)
            warning.setWordWrap(True)
            layout.addWidget(warning)
        self.table.itemSelectionChanged.connect(self._table_selected)
        if embedded:
            self.table.cellClicked.connect(self._select_flow_source)
        self.plot.selected.connect(self.select_period)
        self.labels_check.toggled.connect(lambda value: self._plot_setting('labels', value))
        self.grid_check.toggled.connect(lambda value: self._plot_setting('grid', value))
        self.log_check.toggled.connect(self._set_scale)
        self.extrapolation_check.toggled.connect(self._set_extrapolation)
        self._forward_timer = QTimer(self)
        self._inverse_timer = QTimer(self)
        for timer in (self._forward_timer, self._inverse_timer):
            timer.setSingleShot(True)
        self._forward_timer.timeout.connect(self.estimate_forward)
        self._inverse_timer.timeout.connect(self.estimate_inverse)
        self.period_spin.valueChanged.connect(self._queue_forward)
        self.flow_spin.valueChanged.connect(self._queue_inverse)
        self.period_spin.editingFinished.connect(self.estimate_forward)
        self.flow_spin.editingFinished.connect(self.estimate_inverse)
        self._refresh(initial_period, initial_ordinary)
        self.estimate_forward(add=False)
        self.estimate_inverse(add=False)

    def eventFilter(self, watched, event):
        if self._embedded and event.type() in (
                QEvent.Resize, QEvent.FontChange, QEvent.StyleChange, QEvent.Show):
            self._queue_table_fit()
        return super().eventFilter(watched, event)

    def _queue_table_fit(self):
        if self._embedded and not self._table_fit_timer.isActive():
            self._table_fit_timer.start(0)

    def _fit_embedded_table(self):
        if not self._embedded:
            return
        table = self.table
        table.fit_columns(self.splitter.width() - self.plot.minimumWidth() - self.splitter.handleWidth() - 2 * table.frameWidth())
        host = self.splitter.widget(0)
        if host.maximumWidth() != table.width():
            host.setFixedWidth(table.width())
            self.splitter.setSizes([table.width(), max(1, self.splitter.width() - table.width())])
        table.resizeRowsToContents()
        labels_height = self.labels_check.sizeHint().height() + 4
        required = (table.horizontalHeader().sizeHint().height()
                    + table.verticalHeader().length() + 2 * table.frameWidth())
        horizontal = table.horizontalScrollBar()
        if horizontal.maximum() > 0:
            required += horizontal.sizeHint().height()
        height_needed = max(required + labels_height, self.plot.height())
        for widget, height in ((self._labels_host, height_needed - required),
                               (table, required), (self.splitter, height_needed)):
            if widget.minimumHeight() != height or widget.maximumHeight() != height:
                widget.setFixedHeight(height)
        # Word-wrapped descriptions and compact headers change the height
        # needed by the two queries below the plot after a window resize.
        self.setMinimumHeight(self.layout().minimumHeightForWidth(self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_forward_query()
        self._queue_table_fit()

    def _fit_forward_query(self):
        layout = self._forward_query_layout
        if layout is None:
            return
        caption_label = self._forward_caption
        result_label = self.forward_result
        checkbox = self.extrapolation_check
        check_metrics = checkbox.fontMetrics()
        check_chrome = checkbox.sizeHint().width() - check_metrics.horizontalAdvance(checkbox.text())
        input_spacing = layout.itemAt(0).layout().spacing() + layout.spacing()
        result_spacing = layout.itemAt(1).layout().spacing()
        group_padding = 16
        compact_result = self._forward_text.replace('Caudal punta (m³/s):', 'Qp (m³/s):', 1)
        for caption, result, check in (
                (caption_label.toolTip(), self._forward_text, self.EXTRAPOLATION_TEXT),
                ('T (años)', compact_result, 'Extrapolar')):
            inputs = (caption_label.fontMetrics().horizontalAdvance(caption)
                      + self.period_spin.width() + input_spacing)
            result_width = result_label.fontMetrics().horizontalAdvance(result) + 2
            available = (self.width() - check_chrome - check_metrics.horizontalAdvance(check)
                         - result_spacing - group_padding)
            inline = available >= inputs + result_width
            if inline:
                break

        caption_label.setText(caption)
        result_label.setText(result)
        result_label.setToolTip(self._forward_text if result != self._forward_text else '')
        checkbox.setText(check)
        direction = QBoxLayout.LeftToRight if inline else QBoxLayout.TopToBottom
        if layout.direction() != direction:
            layout.setDirection(direction)
        if inline:
            available -= inputs
        result_label.setMinimumWidth(max(0, min(result_width, available)))

    def _spin(self, low, high, value, *, decimals=2):
        spin = QDoubleSpinBox(self)
        spin.setLocale(self.locale())
        spin.setDecimals(decimals)
        spin.setRange(low, high)
        spin.setSingleStep(1)
        spin.setValue(value)
        spin.setKeyboardTracking(True)
        sample = '1000000' if decimals == 0 else '1000000,00'
        spin.setFixedWidth(spin.fontMetrics().horizontalAdvance(sample) + 28)
        return spin

    def _query_box(self, title, caption, spin, result, extra=None):
        box = QGroupBox(title, self)
        content = QVBoxLayout(box)
        if self._embedded:
            content.setContentsMargins(6, 3, 6, 4)
            content.setSpacing(2)
        row = QHBoxLayout()
        row.setSpacing(6)
        label = QLabel(caption, box)
        if self._embedded and extra is None:
            label.setWordWrap(True)
        row.addWidget(label)
        row.addWidget(spin)
        if self._embedded and extra is not None:
            box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            self._forward_caption = label
            label.setToolTip(caption)
            value_row = QHBoxLayout()
            value_row.setSpacing(8)
            value_row.addWidget(result)
            value_row.addWidget(extra, 0, Qt.AlignVCenter)
            value_row.addStretch()
            self._forward_query_layout = QBoxLayout(QBoxLayout.LeftToRight)
            self._forward_query_layout.setSpacing(6)
            self._forward_query_layout.addLayout(row)
            self._forward_query_layout.addLayout(value_row, 1)
            content.addLayout(self._forward_query_layout)
            return box
        if not self._embedded:
            row.addSpacing(18)
        row.addWidget(result, 1)
        content.addLayout(row)
        if extra is not None:
            content.addWidget(extra, 0, Qt.AlignLeft)
        return box

    def _queue_forward(self, value):
        # Coalesce typing so transient prefixes do not become extra queries.
        self._forward_timer.start(250)

    def _queue_inverse(self, value):
        self._inverse_timer.start(250)

    def _plot_setting(self, key, value):
        setattr(self.plot, key, value)
        self.plot.update()

    def _set_scale(self, checked):
        self.plot.logarithmic = checked
        self.plot.reset_view()

    def _set_extrapolation(self, checked):
        if not checked:
            original = {p.period: p for p in self.model.points}
            for period, point in tuple(self.rows.items()):
                if point.origin == 'Extrapolación T → Q':
                    if period in original:
                        self.rows[period] = original[period]
                    else:
                        del self.rows[period]
            self._refresh(self.model.accepted_period,
                          bool(self.model.accepted_ordinary and self.model.ordinary_flood is not None))
            self.plot.reset_view()
        self.estimate_forward()

    def set_comparison(self, cedex_points, external_points):
        # Keep the effective rational calculation intact. Both interactive
        # lookups use only the CEDEX column, even when its legend is hidden.
        comparison = tuple(cedex_points), tuple(external_points)
        if self._comparison_data == comparison:
            self._refresh(self.plot.selected_period, self.plot.selected_ordinary)
            return
        cedex, external = comparison
        self._comparison_data = comparison
        self.rows = {p.period: p for p in self.model.points}
        old = self.query_model
        self.query_model = reference = cedex_frequency(cedex, self.model)
        available = reference.accepted_flow is not None
        has_external = any(p.flow is not None for p in external)
        if has_external:
            notice = 'Hay caudales punta calculados con Pd-Externa introducida por el usuario. '
            if available:
                notice += ('Las consultas de cuantiles y periodos de retorno usan solo Qp-CEDEX '
                           'como referencia, a partir de los rásteres de Pd-CEDEX.')
            else:
                notice += 'Sin caudales Qp-CEDEX no se pueden consultar cuantiles ni periodos de retorno.'
            self.reference_notice.setText(notice)
        else:
            self.reference_notice.clear()
        self.reference_notice.setVisible(has_external)
        self.extrapolation_check.setEnabled(available)
        for spin, previous, current in ((self.flow_spin, old.accepted_flow, reference.accepted_flow),
                                        (self.period_spin, old.accepted_period, reference.accepted_period)):
            if not available:
                spin.clear()
            elif (not spin.isEnabled() or previous is None
                  or spin.value() == round(previous, spin.decimals())):
                blocked = spin.blockSignals(True)
                spin.setValue(current)
                spin.blockSignals(blocked)
            spin.setEnabled(available)
        self._refresh(self.plot.selected_period, self.plot.selected_ordinary)
        self.estimate_forward(add=False)
        self.estimate_inverse(add=False)

    def _display_comparison(self):
        if self._comparison_data is None:
            return
        cedex, external = self._comparison_data
        # A query may add a CEDEX marker but can never create an external
        # observation or an anchor for subsequent interpolation.
        queries = tuple(p for p in self.rows.values() if p.origin in
                        ('Consulta T → Q', 'Extrapolación T → Q', 'Consulta Q → T'))
        self.table.set_comparison(cedex + queries, external)
        self.plot.set_comparison(cedex + queries, external)

    def _highlight_reference(self):
        if self._comparison_data is not None:
            self.plot.selected_source = 'cedex'
            self.plot.update()

    def _select_flow_source(self, row, column):
        if self._comparison_data is None:
            return
        default_external = self.table.item(row, self.table.EXTERNAL_COLUMN).text() != ''
        source = 'external' if default_external and (column != 1 or self.table.item(row, 1).text() == '—') else 'cedex'
        if source in self.plot.hidden_series:
            source = 'cedex' if source == 'external' else 'external'
        self.plot.selected_source = source
        self.plot.update()

    def _refresh(self, selected, ordinary=False):
        self.table.blockSignals(True)
        points = list(self.rows.values())
        if self.query_model.ordinary_flood is not None:
            points.append(self.query_model.ordinary_flood)
        ordered = sorted(points, key=lambda p: p.period)
        self.table.set_points(ordered)
        self.plot.points = tuple(ordered)
        self._display_comparison()
        self.table.blockSignals(False)
        if selected is not None:
            self.select_period(selected, ordinary)
        self._queue_table_fit()

    def select_period(self, period, ordinary=False):
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item.data(Qt.UserRole + 1) == ordinary and math.isclose(item.data(Qt.UserRole), period, rel_tol=1e-10):
                self.table.selectRow(row)
                self.table.scrollToItem(item)
                self.plot.selected_period = period
                self.plot.selected_ordinary = ordinary
                if self.sender() is not self.plot:
                    self._select_flow_source(row, 0)
                self.plot.update()
                return

    def _table_selected(self):
        row = self.table.currentRow()
        if row >= 0 and self.table.item(row, 0):
            item = self.table.item(row, 0)
            self.plot.selected_period = item.data(Qt.UserRole)
            self.plot.selected_ordinary = item.data(Qt.UserRole + 1)
            self.plot.update()

    def _add(self, period, flow, origin, note=''):
        existing = next((p for p in self.rows if math.isclose(p, period, rel_tol=1e-10)), None)
        if existing is not None:
            # A direct external result at T does not supply the CEDEX cell.
            # Conversely, never add a second marker for a measured reference.
            if any(t == existing for t, _ in self.query_model.known):
                return existing
            period = existing
        self.rows[period] = FrequencyPoint(period, flow, origin, note)
        return period

    def _use_ordinary_row(self, ordinary):
        # If there is also a regular event with the same T, preserve the
        # distinction between the two rows. Otherwise use the tabulated MCO.
        return ordinary is not None and (self.plot.selected_ordinary or (
            self._comparison_data is not None and ordinary.period not in self.rows))

    def estimate_forward(self, add=True):
        self._forward_timer.stop()
        reference = self.query_model
        if reference.accepted_flow is None:
            self._forward_text = 'Sin caudales Qp-CEDEX.'
            self._fit_forward_query()
            return
        try:
            period = self.period_spin.value()
            if self._manual and period == round(reference.accepted_period, self.period_spin.decimals()):
                period = reference.accepted_period
            ordinary = reference.ordinary_flood
            if (self._use_ordinary_row(ordinary)
                    and math.isclose(period, ordinary.period)):
                self._forward_text = f'Caudal punta (m³/s): {display_flow(ordinary.flow)} (MCO)'
                if add:
                    self.select_period(ordinary.period, True)
            else:
                flow = reference.flow_at(period, allow_extrapolation=self.extrapolation_check.isChecked())
                known = reference.known
                extrapolated = period < known[0][0] or period > known[-1][0]
                self._forward_text = (f'Caudal punta (m³/s): {display_flow(flow)}'
                                      + (' (extrapolado)' if extrapolated else ''))
                if add:
                    note = 'Estimación extrapolada; no es un cuantil calculado por CAUMAX.' if extrapolated else ''
                    period = self._add(period, flow, 'Extrapolación T → Q' if extrapolated else 'Consulta T → Q', note)
                    self._refresh(period)
                    if extrapolated:
                        self.plot.reset_view()
            if add:
                self._highlight_reference()
        except ValueError as error:
            self._forward_text = str(error)
        if self._embedded:
            self._fit_forward_query()
        else:
            self.forward_result.setText(self._forward_text)

    def estimate_inverse(self, add=True):
        self._inverse_timer.stop()
        reference = self.query_model
        if reference.accepted_flow is None:
            self.inverse_result.setText('Sin caudales Qp-CEDEX.')
            return
        try:
            flow = self.flow_spin.value()
            # A rounded CEDEX endpoint can be just outside the original curve.
            if (self._manual or self._comparison_data is not None) and flow == round(
                    reference.accepted_flow, self.flow_spin.decimals()):
                flow = reference.accepted_flow
            ordinary = reference.ordinary_flood
            if (self._use_ordinary_row(ordinary)
                    and self.flow_spin.value() == round(ordinary.flow, self.flow_spin.decimals())):
                self.inverse_result.setText(f'Periodo de retorno (T): {display(ordinary.period)} años (MCO)')
                if add:
                    self.select_period(ordinary.period, True)
                    self._highlight_reference()
                return
            periods, intervals = reference.periods_at(flow)
            texts = [display(period) for period in periods]
            texts += [f'{display(a)}–{display(b)}' for a, b in intervals]
            self.inverse_result.setText('Periodo de retorno (T): ' + '; '.join(texts) + ' años'
                + (' (intervalo de soluciones)' if intervals else ' (varias soluciones)' if len(periods) > 1 else ''))
            if add:
                selected = None
                for period in periods + tuple(p for pair in intervals for p in pair):
                    selected = self._add(period, flow, 'Consulta Q → T')
                self._refresh(selected)
                self._highlight_reference()
        except ValueError as error:
            self.inverse_result.setText(str(error))


class RationalFrequencyDialog(QDialog):
    def __init__(self, model, parent=None):
        super().__init__(parent)
        self.setObjectName('hidrocaumax_rational_frequency')
        self.setWindowTitle('HidroCAUMAX · Periodo de retorno y caudal punta')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self.content = RationalFrequencyWidget(model, self)
        layout.addWidget(self.content, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close, self)
        buttons.button(QDialogButtonBox.Close).setText('Cerrar')
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        available = (self.screen() or QApplication.primaryScreen()).availableGeometry()
        self.resize(min(698, available.width() - 40), min(self.sizeHint().height(), available.height() - 60))
        layout.activate()
        self.content.splitter.setSizes([250, 422])


class BasinRationalFrequencyWidget(QWidget):
    form_rainfall_changed = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frequency = None
        self._calculation_identity = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.heading = heading = QLabel('Caudales punta - Método Racional IC-5.2', self)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.pending = QLabel('Calcula el caudal en Método Racional '
                              'para completar la tabla y ver la gráfica.', self)
        self.pending.setWordWrap(True)
        layout.addWidget(self.pending)
        self.pending_table = PeakFlowTable(self)
        layout.addWidget(self.pending_table, 0, Qt.AlignLeft)
        layout.addStretch()
        self._hydrology = None
        self._query = None
        self._form_rainfall = None
        self._saved_model = None
        self._refresh_rainfall()

    def set_hydrology(self, state):
        self._hydrology = state
        self._refresh_rainfall()

    def _refresh_rainfall(self, *, new_query=False):
        from .basin_hydrology import effective_rainfall
        context = getattr(self._query, 'rational_context', None) or {}
        if self._hydrology is not None:
            records = effective_rainfall(self._hydrology)
        else:
            native = context.get('native', {}).get('rainfall_mm', {})
            records = {t: dict(mean_mm=pd) for t, pd in native.items()}
        points = {int(t): FrequencyPoint(int(t), record.get('mean_mm'),
                  'manual' if record.get('status') == 'external' else 'raster')
                  for t, record in records.items()}
        result = context.get('flow_result') or {}
        if self._hydrology is None:
            # The frequency snapshot can arrive before the rainfall table.
            for t, value in zip(PERIODS, (result.get('frequency') or {}).get('external_pd', ())):
                if value is not None:
                    points[t] = FrequencyPoint(t, value, 'manual')
        period = result.get('period')
        pd = result.get('inputs', {}).get('txtRainfall')
        manual = result.get('manual_rainfall')
        if manual is None and 'txtRainfall' in result.get('input_edits', ()):
            # Old sessions also marked automatically transferred means as edited.
            original = points.get(period)
            manual = (original is None or original.flow is None or pd is None
                      or not math.isclose(pd, original.flow, abs_tol=.005))
        form = (period, pd) if manual and pd is not None and period in PERIODS else None
        if new_query and form != self._form_rainfall:
            self._form_rainfall = form
            if form is not None:
                self.form_rainfall_changed.emit(form)
        # Once the table is bound it owns the series, including a newer
        # paste or deletion while the old Q is still being recomputed.
        hydrology = self._hydrology
        if manual and pd is not None and period is not None:
            if hydrology is None or period not in PERIODS:
                points[period] = FrequencyPoint(period, pd, 'manual')
            elif new_query and form is not None:
                stored = hydrology.get('rainfall_overrides', {}).get(str(int(period)))
                if stored is not None:
                    points[period] = FrequencyPoint(period, stored, 'manual')
        curve = RationalFrequency(tuple(points[t] for t in sorted(points)), period, pd)
        if self.frequency is None:
            self.pending_table.set_pending(curve)
        else:
            self.frequency.table.set_rainfall(curve)
            self._compare_flows(result, points)

    def _compare_flows(self, result, rainfall):
        view = self.frequency
        snapshot = result.get('frequency') or {}
        external_pd = {t: p.flow for t, p in rainfall.items()
                       if t in PERIODS and p.origin == 'manual' and p.flow is not None}
        model = self._saved_model
        if (external_pd and snapshot and 'cedex_flows' not in snapshot
                and not result.get('manual_rainfall') and self._form_rainfall is None):
            # A CEDEX-only application can receive its first paste after
            # reopening. Keep its references and wait for the new native Qp.
            original = {p.period: p.flow for p in model.points}
            snapshot = dict(snapshot, external_pd=[None] * len(PERIODS),
                            cedex_flows=[original.get(t) for t in PERIODS])
            if model.ordinary_flood:
                snapshot['cedex_ordinary_flood'] = dict(period=model.ordinary_flood.period,
                                                        flow=model.ordinary_flood.flow)
        if self._hydrology is not None:
            model = frequency_after_edit(model, snapshot, external_pd)
        if model != view.model:
            view.model = view.plot.model = model
            view.rows = {p.period: p for p in model.points}
        references = dict(zip(PERIODS, snapshot.get('cedex_flows', ())))
        cedex, external = [], []
        for point in model.points:
            t = point.period
            observation = rainfall.get(t)
            edited = observation and observation.origin == 'manual' and observation.flow is not None
            if edited and (references or result.get('manual_rainfall')):
                if point.flow is not None:
                    external.append(FrequencyPoint(t, point.flow, 'Externo', point.note))
                if t in references:
                    cedex.append(FrequencyPoint(t, references[t], 'CEDEX'))
            elif t in references:
                cedex.append(FrequencyPoint(t, references[t], 'CEDEX', point.note if point.flow is None else ''))
            elif t in PERIODS or not (references and external_pd):
                # A nonstandard event fitted from mixed rainfall is neither
                # a CEDEX anchor nor a direct result from a user-entered Pd.
                cedex.append(point)
        ordinary = snapshot.get('cedex_ordinary_flood')
        if ordinary:
            cedex.append(FrequencyPoint(ordinary['period'], ordinary['flow'], ORDINARY_FLOOD))
        elif model.ordinary_flood is not None and not references and not external:
            cedex.append(model.ordinary_flood)
        # MCO is a fitted event, never an observation from a user-entered Pd.
        view.set_comparison(cedex, external)

    def set_query(self, query):
        self._query = query
        if getattr(query, 'source_kind', '') == 'free_basin':
            self.heading.setText('Caudales punta · Cierre libre')
            self.pending.setText('Pulsa «Método racional» para calcular Qp con esta divisoria si el área, '
                                 'el tiempo de concentración y el período lo permiten.')
            if query.flow is not None:
                result = query.rational_context['flow_result']
                inputs = result.get('inputs', {})
                labels = [f'T = {query.period:g} años', f'Qp = {query.flow:.2f} m³/s']
                for key, name in (('txtRainfall', 'Pd'), ('txtP0', 'P₀')):
                    if inputs.get(key) is not None:
                        labels.append(f'{name} = {inputs[key]:.2f} mm')
                self.heading.setText('Último cálculo IC-5.2 · ' + ' · '.join(labels).replace('.', ','))
                self.heading.setToolTip('Tras cambiar P₀, la lluvia o el período, pulsa «Método racional» '
                                        'para actualizar el caudal.')
        else:
            self.heading.setText('Caudales punta - Método Racional IC-5.2')
            self.pending.setText('Calcula el caudal en Método Racional para completar la tabla y ver la gráfica.')
        model = frequency_from_query(query)
        context = query.rational_context or {}
        identity = deepcopy((context.get('fingerprint'), context.get('flow_result')))
        if self.frequency is not None:
            if self._saved_model == model and self._calculation_identity == identity:
                self._refresh_rainfall(new_query=True)
                return
            self.layout().removeWidget(self.frequency)
            self.frequency.hide()
            self.frequency.deleteLater()
            self.frequency = None
        self.pending.setVisible(model is None)
        self.pending_table.setVisible(model is None)
        self._calculation_identity = identity
        self._saved_model = model
        if model is not None:
            self.frequency = RationalFrequencyWidget(model, self, embedded=True)
            self.layout().insertWidget(self.layout().count() - 1, self.frequency)
        self._refresh_rainfall(new_query=True)


class RationalFrequencyBridge(QObject):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.dialogs = {}
        self._requested = set()

    def request_calculation(self, owner):
        """Only our GEA button requests the multi-period presentation."""
        key = id(owner)
        button = getattr(owner, 'btnCalculate', None)
        if key in self._requested or button is None or not button.isEnabled():
            return
        from .recommended_p0 import apply_recommended_mean
        try:
            apply_recommended_mean(owner)
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError) as error:
            self.iface.messageBar().pushWarning('HidroCAUMAX',
                'No se pudo aplicar el coeficiente corrector de P0: ' + str(error))
            return
        self._requested.add(key)
        try:
            owner.calculate()
        finally:
            self._requested.discard(key)

    def calculation_started(self, owner, stage):
        previous = self.dialogs.get(id(owner))
        if previous is not None:
            previous.close()

    def calculation_finished(self, owner, stage, event):
        if stage != 'flow' or id(owner) not in self._requested:
            return
        try:
            model = capture_frequency(owner, event)
            if model is None:
                return
            self.calculation_started(owner, stage)
            dialog = RationalFrequencyDialog(model, owner)
            self.dialogs[id(owner)] = dialog
            dialog.finished.connect(lambda _, key=id(owner), current=dialog: self._forget(key, current))
            dialog.destroyed.connect(lambda _, key=id(owner), current=dialog: self._forget(key, current))
            owner.finished.connect(dialog.close)
            dialog.show()
            dialog.raise_()
        except Exception as error:
            # An optional presentation must never break the accepted native Q
            # or propagate an exception out of a Qt signal into QGIS.
            self.iface.messageBar().pushWarning('HidroCAUMAX',
                'No se pudo abrir la tabla de caudales: ' + str(error))

    def _forget(self, key, dialog):
        if self.dialogs.get(key) is dialog:
            self.dialogs.pop(key, None)

    def stop(self):
        self._requested.clear()
        for dialog in tuple(self.dialogs.values()):
            dialog.close()
        self.dialogs.clear()
