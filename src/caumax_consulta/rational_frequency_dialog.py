"""Linked table/plot and reversible result-window integration for CAUMAX."""
from copy import deepcopy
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

from .native_decimal import format_decimal
from .quantile_graphics import integer_log_ticks
from .rational_frequency import ORDINARY_FLOOD, FrequencyPoint, capture_frequency, frequency_from_query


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

    def transform(self, period):
        return math.log10(period) if self.logarithmic else period

    def reset_view(self):
        known = tuple((p.period, p.flow) for p in self.points if p.flow is not None)
        low, high = min(p for p, q in known), max(p for p, q in known)
        if low == high:
            low, high = max(2, low / 2), min(500, high * 2)
        self.view = [self.transform(low), self.transform(high), 0,
                     max(5., math.ceil(max(q for p, q in known) * 1.15))]
        self.update()

    def plot_rect(self):
        metrics = self.fontMetrics()
        ylabels = integer_ticks(self.view[2], self.view[3]) or [0]
        left = max(metrics.horizontalAdvance(str(v)) for v in ylabels) + 33 * self.visual_scale
        return QRectF(left, self.TOP_MARGIN, max(1, self.width() - left - 24 * self.visual_scale),
                      max(1, self.height() - self.TOP_MARGIN - self.BOTTOM_MARGIN))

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
            xticks = [*visible, xticks[-1]]
        count_y = max(6, min(10, int(self.plot_rect().height() / (self.fontMetrics().height() + 8))))
        return xticks, integer_ticks(y0, y1, count_y)

    def paintEvent(self, event):
        painter = QPainter(self)
        s = self.visual_scale
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor('white'))
        painter.setFont(self.font())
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
            y = self.coordinate(self.model.known[0][0], q).y()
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
        painter.drawText(QRectF(-rect.height() / 2, -12 * s, rect.height(), 24 * s),
                         Qt.AlignCenter, 'Caudal punta (m³/s)')
        painter.restore()
        painter.save()
        painter.setClipRect(rect.adjusted(-s, -s, s, s))
        known = self.model.known
        painter.setPen(QPen(self.color, self.line_width, self.line_style))
        painter.drawPath(self._curve_path(known))
        extrapolated = sorted((p.period, p.flow) for p in self.points
                              if p.origin == 'Extrapolación T → Q')
        if extrapolated:
            painter.setPen(QPen(self.color, self.line_width, Qt.DashLine))
            if extrapolated[0][0] < known[0][0]:
                painter.drawPath(self._curve_path((extrapolated[0], known[0])))
            if extrapolated[-1][0] > known[-1][0]:
                painter.drawPath(self._curve_path((known[-1], extrapolated[-1])))
        painter.setClipRect(rect.adjusted(-7 * s, -7 * s, 7 * s, 7 * s))
        # Paint the selected point last, including when a manual T coincides
        # with the regional MCO period and both quantiles share a position.
        for point in sorted(self.points, key=self._is_selected):
            if point.flow is None:
                continue
            selected = self._is_selected(point)
            pos = self.coordinate(point.period, point.flow)
            painter.setPen(QPen(QColor('#b77900') if selected else self.color, 2 * s))
            painter.setBrush(QColor('#ffdb4d') if selected else QColor('white'))
            radius = (6 if selected else 4) * s
            painter.drawEllipse(pos, radius, radius)
        painter.restore()
        if self.labels:
            # Test placements against preceding labels and the plot bounds.
            occupied = []
            for point in sorted(self.points, key=lambda p: not self._is_selected(p)):
                if point.flow is None:
                    continue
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
                        painter.setPen(QColor('#303d48'))
                        painter.drawText(label, Qt.AlignCenter, text)
                        occupied.append(label)
                        break

    def _is_selected(self, point):
        return ((point.origin == ORDINARY_FLOOD) == self.selected_ordinary
                and math.isclose(point.period, self.selected_period, rel_tol=1e-10))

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

    def nearest(self, position):
        candidates = [(math.hypot(self.coordinate(p.period, p.flow).x() - position.x(),
                                 self.coordinate(p.period, p.flow).y() - position.y()), p)
                      for p in self.points if p.flow is not None and
                      self.plot_rect().adjusted(-.5, -.5, .5, .5).contains(self.coordinate(p.period, p.flow))]
        if not candidates:
            return None
        distance, point = min(candidates, key=lambda item: (
            item[0], not self._is_selected(item[1]), item[1].origin == ORDINARY_FLOOD))
        return point if distance <= 10 else None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            point = self.nearest(event.pos())
            if point is not None:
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
            point = self.nearest(event.pos())
            if point:
                prefix = ORDINARY_FLOOD + '\n' if point.origin == ORDINARY_FLOOD else ''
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


class RationalFrequencyWidget(QWidget):
    HEADERS = ('Periodo de\nretorno T (años)', 'Caudal punta\n(m³/s)')
    EMBEDDED_HEADERS = ('Periodo Retorno\nT (años)', 'Caudal punta\n(m³/s)')
    EXTRAPOLATION_TEXT = 'Permitir extrapolación'
    PLOT_HEIGHT = 268

    def __init__(self, model, parent=None, *, embedded=False, manual=False):
        super().__init__(parent)
        self._embedded = embedded
        self._manual = manual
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
        summary = ('La curva interpola Qp en ln(T) entre los caudales disponibles. '
                   if manual else 'Caudales del método racional para la cuenca calculada. ')
        description = QLabel(summary + 'Seleccione una fila o un punto para resaltarlo en ambos.', self)
        description.setWordWrap(True)
        layout.addWidget(description)
        self.splitter = splitter = QSplitter(Qt.Horizontal, self)
        self.table = QTableWidget(0, 2, self)
        self.table.setHorizontalHeaderLabels(self.EMBEDDED_HEADERS if embedded else self.HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setStyleSheet('QTableWidget::item:selected { background-color: #003366; color: white; }')
        palette = self.table.palette()
        for state in (QPalette.Active, QPalette.Inactive):
            palette.setColor(state, QPalette.Highlight, QColor('#003366'))
            palette.setColor(state, QPalette.HighlightedText, QColor('white'))
        self.table.setPalette(palette)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setMinimumWidth(136 if embedded else 230)
        self.table.verticalHeader().setMinimumSectionSize(20)
        self.table.verticalHeader().setDefaultSectionSize(24)
        if embedded:
            self.table.verticalHeader().setDefaultSectionSize(max(20, self.table.fontMetrics().height() + 5))
            self.table.viewport().installEventFilter(self)
            self.table.installEventFilter(self)
            self.table.horizontalHeader().installEventFilter(self)
        self.plot = FrequencyPlot(model, self, visual_scale=.95 if embedded else 1.0)
        plot_height = round(round(self.PLOT_HEIGHT * .8) * .95) if embedded else self.PLOT_HEIGHT
        if embedded:
            self.plot.setMinimumWidth(round(164 * .95))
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
        splitter.setStretchFactor(0, 1)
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
        if watched is self.table.viewport() and event.type() == QEvent.Resize:
            header = self.table.horizontalHeader()
            threshold = 2 * (header.fontMetrics().horizontalAdvance('Periodo Retorno') + 12)
            labels = self.EMBEDDED_HEADERS if watched.width() >= threshold else (
                'Periodo\nRetorno\nT (años)', 'Caudal\npunta\n(m³/s)')
            if self.table.horizontalHeaderItem(0).text() != labels[0]:
                self.table.setHorizontalHeaderLabels(labels)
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
        table.resizeRowsToContents()
        labels_height = self.labels_check.sizeHint().height() + 4
        required = (table.horizontalHeader().sizeHint().height()
                    + table.verticalHeader().length() + 2 * table.frameWidth())
        horizontal = table.horizontalScrollBar()
        if horizontal.maximum() > 0:
            required += horizontal.sizeHint().height()
        table_height = max(required, self.plot.height() - labels_height)
        for widget, height in ((self._labels_host, labels_height),
                               (table, table_height),
                               (self.splitter, table_height + labels_height)):
            if widget.minimumHeight() != height or widget.maximumHeight() != height:
                widget.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_forward_query()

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

    def _refresh(self, selected, ordinary=False):
        self.table.blockSignals(True)
        points = list(self.rows.values())
        if self.model.ordinary_flood is not None:
            points.append(self.model.ordinary_flood)
        ordered = sorted(points, key=lambda p: p.period)
        self.table.setRowCount(len(ordered))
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
                self.table.setItem(row, column, item)
        self.plot.points = tuple(ordered)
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
            if self.rows[existing].flow is not None:
                return existing
            period = existing
        self.rows[period] = FrequencyPoint(period, flow, origin, note)
        return period

    def estimate_forward(self, add=True):
        self._forward_timer.stop()
        try:
            period = self.period_spin.value()
            if self._manual and period == round(self.model.accepted_period, self.period_spin.decimals()):
                period = self.model.accepted_period
            ordinary = self.model.ordinary_flood
            if (ordinary is not None and self.plot.selected_ordinary
                    and math.isclose(period, ordinary.period)):
                self._forward_text = f'Caudal punta (m³/s): {display_flow(ordinary.flow)} (MCO)'
                if add:
                    self.select_period(ordinary.period, True)
            else:
                flow = self.model.flow_at(period, allow_extrapolation=self.extrapolation_check.isChecked())
                known = self.model.known
                extrapolated = period < known[0][0] or period > known[-1][0]
                self._forward_text = (f'Caudal punta (m³/s): {display_flow(flow)}'
                                      + (' (extrapolado)' if extrapolated else ''))
                if add:
                    note = 'Estimación extrapolada; no es un cuantil calculado por CAUMAX.' if extrapolated else ''
                    period = self._add(period, flow, 'Extrapolación T → Q' if extrapolated else 'Consulta T → Q', note)
                    self._refresh(period)
                    if extrapolated:
                        self.plot.reset_view()
        except ValueError as error:
            self._forward_text = str(error)
        if self._embedded:
            self._fit_forward_query()
        else:
            self.forward_result.setText(self._forward_text)

    def estimate_inverse(self, add=True):
        self._inverse_timer.stop()
        try:
            flow = self.flow_spin.value()
            # The manual form retains full precision, including a lone Qp.
            # Its two-decimal display can otherwise fall outside the curve.
            if self._manual and flow == round(self.model.accepted_flow, self.flow_spin.decimals()):
                flow = self.model.accepted_flow
            ordinary = self.model.ordinary_flood
            if (ordinary is not None and self.plot.selected_ordinary
                    and flow == round(ordinary.flow, self.flow_spin.decimals())):
                self.inverse_result.setText(f'Periodo de retorno (T): {display(ordinary.period)} años (MCO)')
                if add:
                    self.select_period(ordinary.period, True)
                return
            periods, intervals = self.model.periods_at(flow)
            texts = [display(period) for period in periods]
            texts += [f'{display(a)}–{display(b)}' for a, b in intervals]
            self.inverse_result.setText('Periodo de retorno (T): ' + '; '.join(texts) + ' años'
                + (' (intervalo de soluciones)' if intervals else ' (varias soluciones)' if len(periods) > 1 else ''))
            if add:
                selected = None
                for period in periods + tuple(p for pair in intervals for p in pair):
                    selected = self._add(period, flow, 'Consulta Q → T')
                self._refresh(selected)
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
    def __init__(self, parent=None):
        super().__init__(parent)
        self.frequency = None
        self._calculation_identity = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.heading = heading = QLabel('Caudales máximos del Método Racional IC-5.2', self)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.pending = QLabel('Calcula el caudal en Método Racional '
                              'para ver la tabla y la gráfica.', self)
        self.pending.setWordWrap(True)
        layout.addWidget(self.pending)
        layout.addStretch()

    def set_query(self, query):
        model = frequency_from_query(query)
        context = query.rational_context or {}
        identity = deepcopy((context.get('fingerprint'), context.get('flow_result')))
        if self.frequency is not None:
            if self.frequency.model == model and self._calculation_identity == identity:
                return
            self.layout().removeWidget(self.frequency)
            self.frequency.hide()
            self.frequency.deleteLater()
            self.frequency = None
        self.pending.setVisible(model is None)
        self._calculation_identity = identity
        if model is not None:
            self.frequency = RationalFrequencyWidget(model, self, embedded=True)
            self.layout().insertWidget(self.layout().count() - 1, self.frequency)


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
