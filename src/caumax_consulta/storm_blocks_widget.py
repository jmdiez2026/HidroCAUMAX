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


class _StormPlot(QWidget):
    """Small QPainter chart with wheel zoom, drag pan and vector export."""
    view_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result = None
        self.empty_message = 'Las gráficas se actualizarán con los datos del Método racional.'
        self.grid = True
        self.labels = True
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
                             self.empty_message)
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
        candi