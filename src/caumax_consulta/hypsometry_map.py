"""Observe ordinary map clicks and display a transient hypsometric callout."""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtGui import QColor, QFont, QPen
from qgis.PyQt.QtWidgets import QGraphicsRectItem, QGraphicsSimpleTextItem
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsPointXY, QgsProject)
from qgis.gui import QgsMapToolPan, QgsVertexMarker

from .delineation_cleanup import register_overlay, remove_overlay


class HypsometryMapSelection(QObject):
    def __init__(self, owner, on_click):
        super().__init__(owner)
        self.owner = owner
        self.on_click = on_click
        self.canvas = self.viewport = self._press = None
        self.marker = self.background = self.label = None
        self._selected = self._map_point = None

    def bind(self, canvas):
        if self.canvas is canvas:
            return
        self.unbind()
        if canvas is None or sip.isdeleted(canvas):
            return
        self.canvas = canvas
        self.viewport = canvas.viewport()
        self.viewport.installEventFilter(self)
        canvas.destinationCrsChanged.connect(self._render)
        canvas.extentsChanged.connect(self._position_label)

    def unbind(self):
        self.clear()
        self._press = None
        if self.canvas is not None and not sip.isdeleted(self.canvas):
            self.canvas.destinationCrsChanged.disconnect(self._render)
            self.canvas.extentsChanged.disconnect(self._position_label)
        if self.viewport is not None and not sip.isdeleted(self.viewport):
            self.viewport.removeEventFilter(self)
        self.canvas = self.viewport = None

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is not self.viewport or kind not in (
                QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease,
                QEvent.MouseButtonDblClick):
            return False
        tool = self.canvas.mapTool()
        if (not self.owner.isVisible() or not self.owner.isEnabled()
                or tool is not None and not isinstance(tool, QgsMapToolPan)
                or kind == QEvent.MouseButtonDblClick):
            self._press = None
        elif kind == QEvent.MouseButtonPress:
            self._press = (event.pos() if event.button() == Qt.LeftButton
                           and event.modifiers() == Qt.NoModifier else None)
        elif kind == QEvent.MouseMove and self._press is not None:
            if (event.pos() - self._press).manhattanLength() > 4:
                self._press = None
        elif kind == QEvent.MouseButtonRelease:
            press, self._press = self._press, None
            if (press is not None and event.button() == Qt.LeftButton
                    and event.modifiers() == Qt.NoModifier
                    and (event.pos() - press).manhattanLength() <= 4):
                self.on_click(event.pos())
        return False

    def point_at(self, pos, crs_wkt):
        native = QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        operation = QgsCoordinateTransform(canvas_crs, native, QgsProject.instance())
        return operation.transform(self.canvas.getCoordinateTransform().toMapCoordinates(pos.x(), pos.y()))

    def set_point(self, xy, crs_wkt, details):
        self._selected = xy, crs_wkt, details
        self._render()

    def clear(self):
        self._selected = None
        self._remove_items()

    def _remove_items(self):
        remove_overlay(self.background)
        remove_overlay(self.marker)
        self.marker = self.background = self.label = self._map_point = None

    def _render(self):
        self._remove_items()
        if self._selected is None or self.canvas is None or sip.isdeleted(self.canvas):
            return
        try:
            xy, crs_wkt, details = self._selected
            native = QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
            target = self.canvas.mapSettings().destinationCrs()
            operation = QgsCoordinateTransform(native, target, QgsProject.instance())
            self._map_point = point = operation.transform(QgsPointXY(*xy))
            self.marker = marker = register_overlay(self.canvas, QgsVertexMarker(self.canvas))
            marker.setCenter(point)
            marker.setColor(QColor('#C15E12'))
            marker.setFillColor(QColor('#FDA23A'))
            marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
            marker.setIconSize(10)
            marker.setPenWidth(2)
            marker.setAcceptedMouseButtons(Qt.NoButton)

            background = QGraphicsRectItem()
            self.canvas.scene().addItem(background)
            self.background = register_overlay(self.canvas, background)
            background.setZValue(marker.zValue() + 1)
            background.setBrush(QColor('white'))
            background.setPen(QPen(QColor('#C15E12'), 1))
            background.setAcceptedMouseButtons(Qt.NoButton)
            self.label = label = QGraphicsSimpleTextItem(details, background)
            font = QFont(self.owner.font())
            font.setPixelSize(12)
            label.setFont(font)
            label.setBrush(QColor('#203449'))
            label.setPos(6, 4)
            label.setAcceptedMouseButtons(Qt.NoButton)
            self._position_label()
        except (RuntimeError, ValueError, TypeError, QgsCsException):
            self._remove_items()

    def _position_label(self):
        if self.background is None or sip.isdeleted(self.background):
            return
        pixel = self.canvas.getCoordinateTransform().transform(self._map_point)
        x, y = pixel.x(), pixel.y()
        viewport = self.viewport.rect()
        font = self.label.font()
        for pixels in range(12, 7, -1):
            font.setPixelSize(pixels)
            self.label.setFont(font)
            box = self.label.boundingRect().adjusted(0, 0, 12, 8)
            if box.width() + 8 <= viewport.width():
                break
        self.background.setRect(box)
        # Leave the space above and to the right for the existing profile label.
        x = x - 12 - box.width() if x - 12 - box.width() >= 4 else x + 12
        position = self.canvas.mapToScene(viewport.topLeft())
        x = max(4, min(x, viewport.width() - box.width() - 4))
        y = max(4, min(y + 10, viewport.height() - box.height() - 4))
        self.background.setPos(position.x() + x, position.y() + y)
