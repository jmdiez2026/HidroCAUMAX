"""Comparador local de dos imágenes de satélite en la misma malla."""
from pathlib import Path
from qgis.PyQt.QtCore import QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import (QColor, QFontMetrics, QImage, QLinearGradient, QPainter,
                            QPainterPath, QPen, QPixmap, QTransform, QIcon)
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)


_MODES = (
    ('swipe', 'Cortina', 'Arrastra el separador para comparar A y B. Doble clic para centrar.'),
    ('pair', 'Lado a lado', 'Ver las dos fechas a la misma escala.'),
    ('a', 'Escenario A', 'Mostrar la imagen del escenario A.'),
    ('b', 'Escenario B', 'Mostrar la imagen del escenario B.'),
    ('diff', 'Diferencia', 'Ver el cambio del índice entre las dos fechas (B − A).'),
)
_EMPTY = 'Aquí se compararán las imágenes de las dos fechas.'
_ACCENTS = {'a': '#08776d', 'b': '#295fa0', 'diff': '#65528b'}


class _Viewer(QWidget):
    """One shared centre in image coordinates and one zoom relative to fit."""
    zoom_changed = pyqtSignal(float)
    MAX_ZOOM = 64.

    def __init__(self, parent):
        super().__init__(parent)
        self.images = {}
        self.labels = {}
        self.outline = None
        self.mode = None
        self.fraction = .5
        self._pressed = False
        self._pan = None
        self.zoom = 1.
        self._center = QPointF(.5, .5)
        self._cache = {}
        self.setMouseTracking(True)
        self.setToolTip('Rueda para acercar o alejar. Arrastra la imagen ampliada para moverla. '
                        'En Cortina, arrastra la línea para comparar. Teclas +, − y 0 para ajustar.')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(120, 115)
        self.setAccessibleName('Comparación de imágenes de satélite')

    def sizeHint(self):
        return QSize(600, 220)

    def replace(self, images, labels, outline):
        self.emphasis = None
        self.outline = outline
        self.zoom = 1.
        self._center = QPointF(.5, .5)
        self.images = images
        self.labels = labels
        self._cache.clear()
        if not images:
            self.fraction = .5

    def select(self, mode):
        self.mode = mode
        self._pressed = False
        swipe = mode == 'swipe'
        self._pan = None
        self._cursor()
        self.setFocusPolicy(Qt.StrongFocus if mode else Qt.NoFocus)
        self.zoom_changed.emit(self.zoom)
        if mode in ('swipe', 'pair'):
            detail = self.labels['a'] + '. ' + self.labels['b']
        else:
            detail = self.labels.get(mode, _EMPTY)
        if swipe:
            detail += '. Flechas para desplazar la cortina. Inicio y Fin para los extremos. Espacio para centrar.'
        self.setAccessibleDescription(detail)
        self.update()

    def _frame(self):
        return self.rect().adjusted(1, 1, -1, -1)

    def _panes(self):
        frame = self._frame()
        if self.mode != 'pair':
            return (frame,)
        width = (frame.width() - 3) // 2
        return (QRect(frame.left(), frame.y(), width, frame.height()),
                QRect(frame.right() - width + 1, frame.y(), width, frame.height()))

    def _size(self, slot, frame):
        image = self.images[slot]
        scale = min(frame.width() / image.width(), frame.height() / image.height()) * self.zoom
        return QSize(max(1, round(image.width() * scale)), max(1, round(image.height() * scale)))

    def _limit(self, center):
        # Constrain the centre in image coordinates, preserving the original
        # margins of a portrait or landscape image when zooming at its edges.
        margin = .5 / self.zoom
        return QPointF(min(1 - margin, max(margin, center.x())),
                       min(1 - margin, max(margin, center.y())))

    def _target(self, slot, frame):
        size = self._size(slot, frame)
        center = self._limit(self._center)
        return QRect(frame.x() + round(frame.width() / 2 - center.x() * size.width()),
                     frame.y() + round(frame.height() / 2 - center.y() * size.height()),
                     size.width(), size.height())

    def _under(self, pos):
        panes = self._panes()
        if len(panes) == 2:
            return ('b', panes[1]) if pos.x() >= panes[1].left() else ('a', panes[0])
        return ('a' if self.mode == 'swipe' else self.mode), panes[0]

    def magnify(self, factor, pos=None):
        if not self.mode:
            return
        zoom = min(self.MAX_ZOOM, max(1., self.zoom * factor))
        if abs(zoom - 1.) < 1e-8:
            zoom = 1.
        if self.zoom == zoom:
            return
        slot, frame = self._under(pos or QPointF())
        previous = self._target(slot, frame)
        anchor = QPointF(pos) if pos is not None and previous.contains(pos) else QRectF(frame).center()
        self.zoom = zoom
        size = self._size(slot, frame)
        # Keep the location under the wheel fixed in either half of the pair.
        offset = QRectF(frame).center() - anchor
        center = QPointF((anchor.x() - previous.x()) / previous.width() + offset.x() / size.width(),
                         (anchor.y() - previous.y()) / previous.height() + offset.y() / size.height())
        self._center = self._limit(center)
        self._cursor(pos)
        self.zoom_changed.emit(zoom)
        self.update()

    def _picture(self, painter, slot, target, pane):
        # Never allocate a whole magnified raster. Cache only the visible pane
        # and clip the swipe at paint time so the divider stays inexpensive.
        visible = target.intersected(pane)
        if visible.isEmpty():
            return
        dpr = self.devicePixelRatioF()
        key = (target, visible, dpr)
        cached = self._cache.get(slot)
        if cached is None or cached[0] != key:
            src = self.images[slot]
            sx, sy = src.width() / target.width(), src.height() / target.height()
            source = QRectF((visible.left() - target.left()) * sx, (visible.top() - target.top()) * sy,
                            visible.width() * sx, visible.height() * sy)
            size = QSize(round(visible.width() * dpr), round(visible.height() * dpr))
            dest = QRectF(0, 0, size.width(), size.height())
            image = QImage(size, QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            renderer = QPainter(image)
            renderer.setRenderHint(QPainter.SmoothPixmapTransform, source.width() > size.width())
            renderer.drawImage(dest, src, source)
            if self.emphasis is not None:
                # The single-band mask attenuates only the pixels that already
                # have colour. NoData stays transparent on both sides.
                mask = self.emphasis
                alpha = QImage(mask.constBits(), mask.width(), mask.height(), mask.bytesPerLine(),
                               QImage.Format_Alpha8)
                renderer.setCompositionMode(QPainter.CompositionMode_DestinationIn)
                renderer.drawImage(dest, alpha, source)
            renderer.end()
            self._cache[slot] = (key, QPixmap.fromImage(image))
        painter.drawPixmap(visible, self._cache[slot][1])
        if self.outline is not None:
            # Use the exact same target as the raster. Keep the two strokes in
            # screen units, independent of resolution, zoom and zone opacity.
            painter.save()
            painter.setClipRect(pane, Qt.IntersectClip)
            path = QTransform(target.width(), 0., 0., target.height(),
                              target.x(), target.y()).map(self.outline)
            painter.setBrush(Qt.NoBrush)
            for color, width in (('#ffffff', 3.6), ('#bd1535', 1.7)):
                painter.setPen(QPen(QColor(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.drawPath(path)
            painter.restore()

    def _badge(self, painter, slot, frame):
        # Mantener las fechas en los extremos deja el centro de la cuenca libre.
        if frame.width() < 44:
            return
        painter.save()
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        h = metrics.height() + 6
        label = self.labels[slot]
        if metrics.horizontalAdvance(label) > frame.width() - 34:
            label = ('dNBR' if label.startswith('dNBR') else 'B − A') if slot == 'diff' else 'Escenario ' + slot.upper()
        label = metrics.elidedText(label, Qt.ElideRight, max(0, frame.width() - 34))
        width = metrics.horizontalAdvance(label) + 18
        x = frame.right() - width - 6 if slot == 'b' else frame.left() + 7
        box = QRect(x, frame.top() + 7, width, h)
        painter.setPen(QPen(QColor(255, 255, 255, 190), 1))
        painter.setBrush(QColor(_ACCENTS[slot]))
        painter.drawRoundedRect(box, 4, 4)
        painter.setPen(Qt.white)
        painter.drawText(box, Qt.AlignCenter, label)
        painter.restore()

    def _curtain(self, painter, frame):
        target = self._target('a', frame)
        x = self._divider()
        # Dos recortes disjuntos, para que el NoData de B no descubra A.
        for slot, pane in (('a', QRect(frame.x(), frame.y(), x - frame.x(), frame.height())),
                           ('b', QRect(x, frame.y(), frame.right() + 1 - x, frame.height()))):
            if pane.intersects(target):
                painter.save()
                painter.setClipRect(pane, Qt.IntersectClip)
                self._picture(painter, slot, target, frame)
                painter.restore()
                self._badge(painter, slot, pane)
        for color, width in ((QColor(13, 36, 55, 160), 4), (Qt.white, 2)):
            painter.setPen(QPen(color, width))
            painter.drawLine(x, frame.top(), x, frame.bottom())
        cx = min(max(x, frame.left() + 14), frame.right() - 14)
        cy = frame.center().y()
        painter.setBrush(QColor('#153f54') if self.hasFocus() else QColor('#215c70'))
        painter.drawEllipse(QPointF(cx, cy), 12, 12)
        painter.setPen(QPen(Qt.white, 1.8, Qt.SolidLine, Qt.RoundCap))
        for sign in (-1, 1):
            for dy in (-3, 3):
                painter.drawLine(cx + sign * 6, cy, cx + sign * 3, cy + dy)

    def _empty(self, painter, frame):
        painter.save()
        message = frame.adjusted(10, 0, -10, 0)
        flags = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap
        h = painter.fontMetrics().boundingRect(message, flags, _EMPTY).height()
        message.setTop(frame.center().y() - (h + 36) // 2 + 36)
        if message.y() > 32:
            painter.translate(frame.center().x(), message.y() - 23)
            painter.setPen(QPen(QColor('#508092'), 1.6))
            painter.drawRoundedRect(QRectF(-16, -11, 32, 22), 3, 3)
            painter.drawEllipse(QPointF(-8, -4), 2, 2)
            ridge = QPainterPath(QPointF(-13, 7))
            for x, y in ((-6, 1), (-2, 4), (6, -4), (13, 6)):
                ridge.lineTo(x, y)
            painter.drawPath(ridge)
        else:
            message.setTop(frame.center().y() - h // 2)
        painter.restore()
        painter.setPen(QColor('#415e70'))
        painter.drawText(message, flags, _EMPTY)

    def paintEvent(self, event):
        painter = QPainter(self)
        frame = self._frame()
        painter.fillRect(self.rect(), QColor('#c3d2db'))
        # Keep the transparent margins distinguishable from the near-white
        # zero-rain class, even when both observations are dry.
        painter.fillRect(frame, QColor('#dce5eb' if self.outline is not None else '#eef3f6'))
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.mode:
            self._empty(painter, frame)
        elif self.mode == 'swipe':
            self._curtain(painter, frame)
        elif self.mode == 'pair':
            for slot, pane in zip(('a', 'b'), self._panes()):
                self._picture(painter, slot, self._target(slot, pane), pane)
                self._badge(painter, slot, pane)
            painter.setPen(QColor('#b2c4cd'))
            painter.drawLine(frame.center().x(), frame.top(), frame.center().x(), frame.bottom())
        else:
            self._picture(painter, self.mode, self._target(self.mode, frame), frame)
            self._badge(painter, self.mode, frame)
        painter.end()

    def _swipe_rect(self):
        frame = self._frame()
        return self._target('a', frame).intersected(frame)

    def _divider(self):
        target = self._swipe_rect()
        return target.left() + round(target.width() * self.fraction)

    def _move(self, x):
        target = self._swipe_rect()
        self.fraction = min(1., max(0., (x - target.x()) / target.width()))
        self.update()

    def _on_divider(self, pos):
        return self.mode == 'swipe' and (self.zoom == 1 or
               (pos is not None and abs(pos.x() - self._divider()) <= 14))

    def _cursor(self, pos=None):
        if self._pan is not None:
            self.setCursor(Qt.ClosedHandCursor)
        elif self._pressed or self._on_divider(pos):
            self.setCursor(Qt.SplitHCursor)
        else:
            self.setCursor(Qt.OpenHandCursor if self.zoom > 1 else Qt.ArrowCursor)

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if self.mode and delta:
            self.magnify(1.5 ** min(4., max(-4., delta / 120.)), event.pos())
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if self._on_divider(event.pos()) and event.button() == Qt.LeftButton:
            self._pressed = True
            self._move(event.x())
        elif self.zoom > 1 and event.button() in (Qt.LeftButton, Qt.MiddleButton):
            slot, frame = self._under(event.pos())
            size = self._size(slot, frame)
            self._pan = (event.pos(), self._center, size)
            self._cursor()
        else:
            super().mousePressEvent(event)

    def _drag(self, pos):
        start, center, size = self._pan
        delta = pos - start
        proposed = center - QPointF(delta.x() / size.width(), delta.y() / size.height())
        self._center = self._limit(proposed)
        self.update()

    def mouseMoveEvent(self, event):
        if self._pressed and event.buttons() & Qt.LeftButton:
            self._move(event.x())
        elif self._pan is not None:
            self._drag(event.pos())
        else:
            self._cursor(event.pos())
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pressed and event.button() == Qt.LeftButton:
            self._move(event.x())
            self._pressed = False
        elif self._pan is not None:
            self._drag(event.pos())
            self._pan = None
            self._cursor(event.pos())
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.mode == 'swipe' and event.button() == Qt.LeftButton:
            self._pressed = False
            self.fraction = .5
            self.update()
        else:
            super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        factors = {Qt.Key_Plus: 1.5, Qt.Key_Equal: 1.5, Qt.Key_Minus: 1 / 1.5, Qt.Key_0: 0.}
        if self.mode and event.key() in factors:
            self.magnify(factors[event.key()])
            return
        step = .1 if event.modifiers() & Qt.ShiftModifier else .01
        positions = {Qt.Key_Left: self.fraction - step, Qt.Key_Right: self.fraction + step,
                     Qt.Key_Home: 0., Qt.Key_End: 1., Qt.Key_Space: .5}
        if self.mode == 'swipe' and event.key() in positions:
            self.fraction = min(1., max(0., positions[event.key()]))
            self.update()
        else:
            super().keyPressEvent(event)


class _Scale(QWidget):
    """Escala lineal con las mismas paradas de color que el GeoTIFF y el visor."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.stops = []

    def sizeHint(self):
        return QSize(120, self.fontMetrics().height() + 15)

    def set_ramp(self, ramp, units, difference, difference_label='B − A'):
        self.stops = []
        self.difference = difference
        self.title = ' · '.join(filter(None, (units, difference_label if difference else '')))
        if ramp and ramp[0][0] < ramp[-1][0]:
            low, high = ramp[0][0], ramp[-1][0]
            for value, colour in ramp:
                label = f'{value:g}'.replace('.', ',').replace('-', '−')
                if difference and value > 0:
                    label = '+' + label
                self.stops.append(((value - low) / (high - low), QColor(colour), label))
        detail = 'Escala de color en orden creciente. ' + ' · '.join(t[2] for t in self.stops)
        if difference:
            detail += ('. dNBR positivo: descenso del NBR entre la fecha anterior y la posterior.'
                       if difference_label.startswith('dNBR') else
                       '. Los valores negativos indican descenso y los positivos, aumento.')
        self.setAccessibleName(self.title or 'Escala del índice')
        self.setAccessibleDescription(detail if self.stops else '')
        self.setToolTip(self.accessibleDescription())
        self.setVisible(bool(self.stops))
        self.update()

    def paintEvent(self, event):
        if not self.stops:
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#f3f6f7'))
        painter.setPen(QColor('#193745'))
        font = painter.font()
        font.setBold(True)
        left = QFontMetrics(font).horizontalAdvance(self.title) + 14 if self.title else 0
        if left > self.width() - 115:
            left = 0
        elif self.title:
            painter.save()
            painter.setFont(font)
            painter.drawText(self.rect().adjusted(2, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, self.title)
            painter.restore()
        width = self.width() - left
        gradient = QLinearGradient(left, 0, self.width(), 0)
        for position, colour, _ in self.stops:
            gradient.setColorAt(position, colour)
        painter.fillRect(QRect(left, 0, width, 9), gradient)

        # Los puntos cercanos a cero en B − A pueden estar separados por pocos
        # píxeles. Conservar sus marcas y dar prioridad a los extremos y al cero.
        fm = painter.fontMetrics()
        used = []
        stops = sorted(self.stops, key=lambda t: t[0] not in (0, 1) and t[2] != '0')
        gap = max(fm.horizontalAdvance(label) for _, _, label in stops) + 6
        captions = self.difference and width > 3 * (fm.horizontalAdvance('−2  Descenso') + gap)
        for position, _, label in stops:
            x = left + round(position * (width - 1))
            painter.drawLine(x, 9, x, 11)
            # Reservar el mismo espacio a ambos lados del cero en B − A.
            if self.difference and position not in (0, .5, 1):
                if abs(position - .5) * width < gap:
                    continue
            if captions:
                if position == 0:
                    label += '  Descenso'
                elif position == 1:
                    label = 'Aumento  ' + label
            length = fm.horizontalAdvance(label) + 2
            start = max(left, min(x - length // 2, self.width() - length))
            box = QRect(start, 13, length, fm.height())
            if not any(other.intersects(box) for other in used):
                painter.drawText(box, Qt.AlignCenter, label)
                used.append(box.adjusted(-5, 0, 5, 0))
        painter.end()


class SatelliteCompare(QWidget):
    """Visor sin acceso a red. A y B deben compartir extensión y orientación."""
    def __init__(self, parent=None, *, sidebar=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(3)
        layout.addLayout(toolbar)
        content = QHBoxLayout()
        content.setSpacing(7)
        layout.addLayout(content, 1)
        map_column = QVBoxLayout()
        map_column.setSpacing(5)
        content.addLayout(map_column, 2)
        self._viewer = _Viewer(self)
        map_column.addWidget(self._viewer, 1)
        self.scale = _Scale(self)
        map_column.addWidget(self.scale)
        if sidebar is not None:
            content.addWidget(sidebar, 1)
        self._group = QButtonGroup(self)
        self._buttons = {}
        for mode, title, hint in _MODES:
            button = QToolButton(self)
            self._buttons[mode] = button
            self.set_mode_text(mode, title, hint)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            button.setStyleSheet("""
                QToolButton { color: #1b4760; background: #f5fafc; border: 1px solid #bbcfd9;
                              border-radius: 4px; padding: 4px 4px; }
                QToolButton:hover { background: #dcedf7; border-color: #6ea3bc; }
                QToolButton:checked { color: white; background: #125976; border-color: #125976; }
                QToolButton:disabled { color: #78868d; background: #f4f6f7; border-color: #d9e2e6; }
                QToolButton:focus { border-color: #d39628; }
            """)
            button.ensurePolished()
            button.setFixedHeight(round(button.sizeHint().height() * .95))
            # Keep the existing compact height. Only the two requested modes
            # gain a pictogram, without altering their selection behavior.
            if mode in ('swipe', 'diff'):
                button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'satellite_actions' / (mode + '.png'))))
                button.setIconSize(QSize(14, 14))
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self._group.addButton(button)
            button.clicked.connect(lambda checked, key=mode: self._select(key))
            toolbar.addWidget(button)
        toolbar.addSpacing(4)
        self.zoom_out = self._zoom_action(toolbar, '−', 'Alejar', 1 / 1.5)
        self.zoom_label = QLabel('1×')
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_label.setFixedWidth(self.zoom_label.fontMetrics().horizontalAdvance('64,0×') + 4)
        self.zoom_label.setToolTip('Ampliación respecto a la imagen ajustada al visor')
        toolbar.addWidget(self.zoom_label)
        self.zoom_in = self._zoom_action(toolbar, '+', 'Acercar', 1.5)
        self.zoom_fit = self._zoom_action(toolbar, 'Ajustar', 'Volver a la extensión completa', 0.)
        self._viewer.zoom_changed.connect(self._sync_zoom)
        self.clear()

    def set_mode_text(self, mode, title, hint):
        """Adapt the toolbar to other pairs of aligned rasters."""
        button = self._buttons[mode]
        button.setText(title)
        button.setAccessibleName(title)
        button.setToolTip(hint)
        button.setMinimumWidth(button.fontMetrics().horizontalAdvance(title) +
                               (28 if mode in ('swipe', 'diff') else 10))

    def _zoom_action(self, toolbar, text, tip, factor):
        button = QToolButton(self)
        button.setText(text)
        button.setAccessibleName(tip)
        button.setToolTip(tip)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet('QToolButton {background:#f5fafc; border:1px solid #bbcfd9;'
                             'border-radius:4px; padding:4px 4px; color:#1b4760;}'
                             'QToolButton:hover {background:#dcedf7;}'
                             'QToolButton:disabled {color:#88949b;}')
        button.ensurePolished()
        button.setFixedHeight(round(button.sizeHint().height() * .95))
        button.setFixedWidth(button.fontMetrics().horizontalAdvance(text) + 10)
        button.clicked.connect(lambda: self._viewer.magnify(factor))
        toolbar.addWidget(button)
        return button

    def _sync_zoom(self, zoom):
        self.zoom_label.setText((f'{zoom:.1f}'.removesuffix('.0').replace('.', ',') + '×')
                                if self._viewer.mode else '—')
        self.zoom_in.setEnabled(bool(self._viewer.mode) and zoom < self._viewer.MAX_ZOOM)
        self.zoom_out.setEnabled(zoom > 1)
        self.zoom_fit.setEnabled(zoom > 1)

    def _select(self, mode):
        self._viewer.select(mode)
        ramp = self._difference_ramp if mode == 'diff' else self._ramp
        units = 'p. p.' if mode == 'diff' and self._units == 'SSM (%)' else self._units
        self.scale.set_ramp(ramp if mode else None, units, mode == 'diff', self._difference_label)

    def set_images(self, first, second, label_a, label_b, difference=None, *,
                   ramp=None, difference_ramp=None, units='', outline=None, difference_label='B − A'):
        """Actualiza las imágenes sin cambiar de vista mientras siga disponible."""
        images, labels = {}, {}
        for key, image, label in (('a', first, label_a), ('b', second, label_b)):
            if isinstance(image, QImage) and not image.isNull():
                images[key] = QImage(image)
                labels[key] = 'Escenario ' + key.upper() + (f' · {label}' if label else '')
        pair = len(images) == 2
        if pair and isinstance(difference, QImage) and not difference.isNull():
            images['diff'] = QImage(difference)
            if difference_label.startswith('dNBR'):
                labels['diff'] = difference_label
            else:
                labels['diff'] = (f'B − A · {label_b} − {label_a}' if label_b and label_a
                                  else 'Diferencia · B − A')
        mode = self._viewer.mode
        if not pair:
            mode = next(iter(images), None)
        elif len(self._viewer.images) < 2 or (mode == 'diff' and 'diff' not in images):
            mode = 'swipe'
        self._group.setExclusive(False)
        for key, button in self._buttons.items():
            button.setVisible(key != 'diff' or 'diff' in images)
            button.setEnabled(pair if key in ('swipe', 'pair') else key in images)
            button.setChecked(key == mode)
        self._group.setExclusive(True)
        self._ramp, self._difference_ramp, self._units = ramp, difference_ramp, units
        self._difference_label = difference_label
        self._buttons['diff'].setText('dNBR' if difference_label.startswith('dNBR') else 'Diferencia')
        self._buttons['diff'].setToolTip('NBR de la fecha anterior menos NBR de la fecha posterior.'
                                       if difference_label.startswith('dNBR') else
                                       'Ver el cambio del índice entre las dos fechas (B − A).')
        self._viewer.replace(images, labels, outline)
        self._select(mode)

    def emphasize(self, alpha):
        if self._viewer.emphasis is alpha:
            return
        self._viewer.emphasis = alpha
        self._viewer._cache.clear()
        self._viewer.update()

    def clear(self):
        """Libera las dos fechas, la diferencia y las vistas de pantalla."""
        self.set_images(None, None, '', '')
