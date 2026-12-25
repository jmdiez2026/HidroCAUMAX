"""Observe ordinary map clicks and mark the selected hypsometric point."""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtGui import QColor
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
        self.marker = self._selected = None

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

    def unbind(self):
        self.clear()
        self._press = None
        if self.canvas is not None and not sip.isdeleted(self.canvas):
            self.canvas.destinationCrsChanged.disconnect(self._render)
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

    def set_point(self, xy, crs_wkt):
        self._selected = xy, crs_wkt
        self._render()

    def clear(self):
        self._selected = None
        self._remove_marker()

    def _remove_marker(self):
        remove_overlay(self.marker)
        self.marker = None

    def _render(self):
        self._remove_marker()
        if self._selected is None or self.canvas is None or sip.isdeleted(self.canvas):
            return
        try:
            xy, crs_wkt = self._selected
            native = QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
            target = self.canvas.mapSettings().destinationCrs()
            operation = QgsCoordinateTransform(native, target, QgsProject.instance())
            point = operation.transform(QgsPointXY(*xy))
            self.marker = marker = register_overlay(self.canvas, QgsVertexMarker(self.canvas))
            marker.setCenter(point)
            marker.setColor(QColor('#C15E12'))
            marker.setFillColor(QColor('#FDA23A'))
            marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
            marker.setIconSize(10)
            marker.setPenWidth(2)
            marker.setAcceptedMouseButtons(Qt.NoButton)
        except (RuntimeError, ValueError, TypeError, QgsCsException):
            self._remove_marker()
