"""Comparador local de dos imágenes de satélite en la misma malla."""
from qgis.PyQt.QtCore import QPointF, QRect, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from qgis.PyQt.QtWidgets import (
    QButtonGroup, QHBoxLayout, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)


_MODES = (
    ('swipe', 'Cortina', 'Arrastra el separador para comparar A y B. Doble clic para centrar.'),
    ('pair', 'Lado a lado', 'Ver las dos fechas a la misma escala.'),
    ('a', 'Solo A', 'Mostrar la imagen de la fecha A.'),
    ('b', 'Solo B', 'Mostrar la imagen de la fecha B.'),
    ('diff', 'Diferencia', 'Ver el cambio del índice entre las dos fechas (B − A).'),
    ('burn', 'dNBR', 'NBR de la fecha anterior menos NBR de la fecha posterior.'),
)
_EMPTY = 'Aquí se compararán las imágenes de las dos fechas.'
_ACCENTS = {'a': '#08776d', 'b': '#295fa0', 'diff': '#65528b', 'burn': '#8c3425'}


class _Viewer(QWidget):
    """Solo las imágenes ajustadas al visor se almacenan para arrastrar sin reescalar."""
    def __init__(self, parent):
        super().__init__(parent)
        self.images = {}
        self.labels = {}
        self.mode = None
        self.fraction = .5
        self._pressed = False
        self._cache = {}
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(120, 115)
        self.setAccessibleName('Comparación de imágenes de satélite')

    def sizeHint(self):
        return QSize(600, 220)

    def replace(self, images, labels):
        self.emphasis = None
        self.images = images
        self.labels = labels
        self._cache.clear()
        if not images:
            self.fraction = .5

    def select(self, mode):
        self.mode = mode
        self._pressed = False
        swipe = mode == 'swipe'
        self.setCursor(Qt.SplitHCursor if swipe else Qt.ArrowCursor)
        self.setFocusPolicy(Qt.StrongFocus if swipe else Qt.NoFocus)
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

    def _target(self, slot, frame):
        size = self.images[slot].size().scaled(frame.size(), Qt.KeepAspectRatio)
        size = size.expandedTo(QSize(1, 1))
        return QRect(frame.x() + (frame.width() - size.width()) // 2,
                     frame.y() + (frame.height() - size.height()) // 2,
                     size.width(), size.height())

    def _picture(self, painter, slot, target):
        dpr = self.devicePixelRatioF()
        size = QSize(round(target.width() * dpr), round(target.height() * dpr))
        pixmap = self._cache.get(slot)
        if pixmap is None or pixmap.size() != size:
            # La escala común ya se ha calculado en _target. La caché solo
            # conserva una vista por fecha, incluso al redimensionar el panel.
            # Preserve the individual colours of coarse GIBS cells when zoomed in.
            src = self.images[slot]
            if self.emphasis is not None:
                # The alpha channel multiplies the original transparency, including NoData.
                src = QImage(src)
                src.setAlphaChannel(self.emphasis)
            mode = Qt.FastTransformation if size.width() > src.width() else Qt.SmoothTransformation
            image = src.scaled(size, Qt.IgnoreAspectRatio, mode)
            pixmap = QPixmap.fromImage(image)
            self._cache[slot] = pixmap
        painter.drawPixmap(target, pixmap)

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
            label = {'diff': 'B − A', 'burn': 'dNBR'}.get(slot, slot.upper())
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
        x = target.x() + round(target.width() * self.fraction)
        # Dos recortes disjuntos, para que el NoData de B no descubra A.
        for slot, pane in (('a', QRect(frame.x(), frame.y(), x - frame.x(), frame.height())),
                           ('b', QRect(x, frame.y(), frame.right() + 1 - x, frame.height()))):
            if pane.intersects(target):
                painter.save()
                painter.setClipRect(pane, Qt.IntersectClip)
                self._picture(painter, slot, target)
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
        painter.fillRect(frame, QColor('#eef3f6'))
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.mode:
            self._empty(painter, frame)
        elif self.mode == 'swipe':
            self._curtain(painter, frame)
        elif self.mode == 'pair':
            width = (frame.width() - 3) // 2
            for slot, left in (('a', frame.left()), ('b', frame.right() - width + 1)):
                pane = QRect(left, frame.y(), width, frame.height())
                self._picture(painter, slot, self._target(slot, pane))
                self._badge(painter, slot, pane)
            painter.setPen(QColor('#b2c4cd'))
            painter.drawLine(frame.center().x(), frame.top(), frame.center().x(), frame.bottom())
        else:
            self._picture(painter, self.mode, self._target(self.mode, frame))
            self._badge(painter, self.mode, frame)
        painter.end()

    def _move(self, x):
        target = self._target('a', self._frame())
        self.fraction = min(1., max(0., (x - target.x()) / target.width()))
        self.update()

    def mousePressEvent(self, event):
        if self.mode == 'swipe' and event.button() == Qt.LeftButton:
            self._pressed = True
            self._move(event.x())
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._pressed and event.buttons() & Qt.LeftButton:
            self._move(event.x())
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._pressed and event.button() == Qt.LeftButton:
            self._move(event.x())
            self._pressed = False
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

    def set_ramp(self, ramp, units, difference, burn=False):
        self.stops = []
        self.difference, self.burn = difference, burn
        self.title = 'dNBR · anterior − posterior' if burn else ' · '.join(filter(None, (units, 'B − A' if difference else '')))
        if ramp and ramp[0][0] < ramp[-1][0]:
            low, high = ramp[0][0], ramp[-1][0]
            for value, colour in ramp:
                label = f'{value:g}'.replace('.', ',').replace('-', '−')
                if difference and value > 0:
                    label = '+' + label
                self.stops.append(((value - low) / (high - low), QColor(colour), label))
        detail = 'Escala de color en orden creciente. ' + ' · '.join(t[2] for t in self.stops)
        if burn:
            detail += '. Positivo: descenso de NBR; negativo: aumento de NBR. Requiere interpretación.'
        elif difference:
            detail += '. Los valores negativos indican descenso del índice y los positivos, aumento.'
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
        captions = self.difference and not self.burn and width > 3 * (fm.horizontalAdvance('−2  Descenso') + gap)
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
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(3)
        layout.addLayout(toolbar)
        self._viewer = _Viewer(self)
        layout.addWidget(self._viewer, 1)
        self.scale = _Scale(self)
        layout.addWidget(self.scale)
        self._group = QButtonGroup(self)
        self._buttons = {}
        for mode, title, hint in _MODES:
            button = QToolButton(self)
            button.setText(title)
            button.setToolTip(hint)
            button.setAccessibleName(title)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setStyleSheet("""
                QToolButton { color: #1b4760; background: #f5fafc; border: 1px solid #bbcfd9;
                              border-radius: 4px; padding: 4px 6px; }
                QToolButton:hover { background: #dcedf7; border-color: #6ea3bc; }
                QToolButton:checked { color: white; background: #125976; border-color: #125976; }
                QToolButton:disabled { color: #78868d; background: #f4f6f7; border-color: #d9e2e6; }
                QToolButton:focus { border-color: #d39628; }
            """)
            self._group.addButton(button)
            self._buttons[mode] = button
            button.clicked.connect(lambda checked, key=mode: self._select(key))
            toolbar.addWidget(button)
        self.clear()

    def _select(self, mode):
        self._viewer.select(mode)
        ramp = self._burn_ramp if mode == 'burn' else self._difference_ramp if mode == 'diff' else self._ramp
        self.scale.set_ramp(ramp if mode else None, self._units, mode in ('diff', 'burn'), mode == 'burn')

    def set_images(self, first, second, label_a, label_b, difference=None, *,
                   ramp=None, difference_ramp=None, units='', burn=None, burn_ramp=None, burn_label=''):
        """Actualiza las imágenes sin cambiar de vista mientras siga disponible."""
        images, labels = {}, {}
        for key, image, label in (('a', first, label_a), ('b', second, label_b)):
            if isinstance(image, QImage) and not image.isNull():
                images[key] = QImage(image)
                labels[key] = key.upper() + (f' · {label}' if label else '')
        pair = len(images) == 2
        if pair and isinstance(difference, QImage) and not difference.isNull():
            images['diff'] = QImage(difference)
            labels['diff'] = (f'B − A · {label_b} − {label_a}' if label_b and label_a
                              else 'Diferencia · B − A')
        if pair and isinstance(burn, QImage) and not burn.isNull():
            images['burn'] = QImage(burn)
            labels['burn'] = burn_label or 'dNBR · anterior − posterior'
        mode = self._viewer.mode
        if not pair:
            mode = next(iter(images), None)
        elif len(self._viewer.images) < 2 or (mode in ('diff', 'burn') and mode not in images):
            mode = 'swipe'
        self._group.setExclusive(False)
        for key, button in self._buttons.items():
            button.setVisible(key not in ('diff', 'burn') or key in images)
            button.setEnabled(pair if key in ('swipe', 'pair') else key in images)
            button.setChecked(key == mode)
        self._group.setExclusive(True)
        self._ramp, self._difference_ramp, self._units = ramp, difference_ramp, units
        self._burn_ramp = burn_ramp
        self._viewer.replace(images, labels)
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
