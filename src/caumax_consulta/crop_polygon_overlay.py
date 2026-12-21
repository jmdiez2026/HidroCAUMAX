"""Temporary P₀ contours and sketch, painted in screen units on the map canvas."""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPolygonF
from qgis.core import QgsCoordinateTransform, QgsCsException, QgsRectangle
from qgis.gui import QgsMapCanvasItem


class CropPolygonOverlay(QgsMapCanvasItem):
    """Keep contours in map coordinates and their numbers at a legible size."""

    def __init__(self, canvas, crs, transform):
        super().__init__(canvas)
        self._canvas, self._crs = canvas, crs
        self._west, self._dx, _, self._north, _, self._dy = transform
        self._rows = self._destination = None
        self._rings = []
        self._active, self._highlight = False, None
        self._draft = self._preview = ()
        self._marker = None
        self.setZValue(100)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.updatePosition()

    def updatePosition(self):
        if not sip.isdeleted(self._canvas):
            self.setRect(self._canvas.extent())

    def _project(self, vertices):
        shape = QPolygonF([QPointF(self._west + x * self._dx, self._north + y * self._dy)
                           for x, y in vertices])
        if shape and not self._transform.isShortCircuited():
            self._transform.transformPolygon(shape)
        return shape

    def render(self, rows, highlight, active, draft, preview=(), marker=None, locate=False):
        """Only reproject saved outlines when their list or destination CRS changes."""
        settings = self._canvas.mapSettings()
        destination = settings.destinationCrs()
        if not destination.isValid():
            self.hide()
            return
        try:
            if rows is not self._rows or destination != self._destination:
                self._transform = QgsCoordinateTransform(self._crs, destination, settings.transformContext())
                self._rings = [(row['sequence'], number, row['enabled'], self._project(row['vertices']))
                               for number, row in enumerate(rows, 1) if len(row['vertices']) >= 3]
                self._rows, self._destination = rows, destination
            self._draft = self._project(draft) if active else ()
            self._preview = self._project(preview) if active else ()
            self._marker = self._project([marker])[0] if active and marker else None
        except (RuntimeError, ValueError, QgsCsException):
            self.hide()
            return
        self._active, self._highlight = active, highlight
        if locate and highlight is not None:
            for sequence, _, _, shape in self._rings:
                if sequence == highlight:
                    self._locate(shape.boundingRect())
                    break
        self.show()
        self.update()

    def _locate(self, bounds):
        rect = QgsRectangle(bounds.left(), bounds.top(), bounds.right(), bounds.bottom())
        rect.scale(1.25)
        current = self._canvas.extent()
        if rect.width() > current.width() or rect.height() > current.height():
            self._canvas.setExtent(rect)
        else:
            self._canvas.setCenter(rect.center())
        self._canvas.refresh()

    @staticmethod
    def _outline(painter, shape, colour, width, dashed=False):
        style = Qt.DashLine if dashed else Qt.SolidLine
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor('#0c3442'), width + 2, style))
        painter.drawPolygon(shape)
        painter.setPen(QPen(QColor(colour), width, style))
        painter.drawPolygon(shape)

    @staticmethod
    def _number(painter, shape, number, colour):
        centre = shape.boundingRect().center()
        if not shape.containsPoint(centre, Qt.OddEvenFill):
            centre = shape[0]
        text = str(number)
        box = QRectF(painter.fontMetrics().boundingRect(text)).adjusted(-5, -2, 5, 2)
        box.moveCenter(centre)
        painter.setPen(QPen(QColor(colour), 1.5))
        painter.setBrush(QColor('#0c3442'))
        painter.drawRoundedRect(box, 3, 3)
        painter.setPen(Qt.white)
        painter.drawText(box, Qt.AlignCenter, text)

    def paint(self, painter, option=None, widget=None):
        if painter is None or sip.isdeleted(self._canvas):
            return
        screen = self._canvas.mapSettings().mapToPixel().transform()
        painter.save()
        painter.translate(-self.pos())
        painter.setRenderHint(QPainter.Antialiasing)
        font = painter.font()
        font.setBold(True)
        painter.setFont(font)
        labels = []
        # A highlighted record stays legible even when a later row overlaps it.
        for sequence, number, enabled, shape in sorted(self._rings, key=lambda row: row[0] == self._highlight):
            selected = sequence == self._highlight
            if not selected and not (self._active and enabled):
                continue
            outline = screen.map(shape)
            colour = '#ffdf35' if selected else '#6bfaff'
            self._outline(painter, outline, colour, 3 if selected else 1.5, not enabled)
            labels.append((outline, number, colour))
        for label in labels:
            self._number(painter, *label)
        if self._draft:
            shape = screen.map(self._draft)
            self._outline(painter, shape, '#ffffff', 2)
            painter.setBrush(Qt.white)
            painter.setPen(QPen(QColor('#0c3442'), 2))
            painter.drawEllipse(shape[0], 4, 4)
        if self._preview:
            painter.setPen(QPen(QColor('#fff67a'), 2, Qt.DashLine))
            painter.drawPolyline(screen.map(self._preview))
        if self._marker is not None:
            painter.setPen(QPen(QColor('#0c3442'), 2))
            painter.setBrush(QColor('#ffed64'))
            painter.drawEllipse(screen.map(self._marker), 5, 5)
        painter.restore()
