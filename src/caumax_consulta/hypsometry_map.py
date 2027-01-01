"""Observe ordinary map clicks and mark the selected hypsometric point."""

from weakref import WeakKeyDictionary, WeakMethod, ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, Qt
from qgis.PyQt.QtGui import QColor, QMouseEvent
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsPointXY, QgsProject)
from qgis.gui import QgsMapToolPan, QgsVertexMarker

from .delineation_cleanup import register_overlay, remove_overlay
from .map_canvas import clear_selection_labels


class ChartMapClicks(QObject):
    """Route stationary clicks before Pan recentres the QGIS canvas."""

    @classmethod
    def bind(cls, canvas, owner, callback, *, hover=None):
        clicks = canvas.findChild(cls) or cls(canvas)
        clicks.listeners[owner] = WeakMethod(callback)
        if hover is not None:
            clicks.hovers[owner] = ref(hover)
            canvas.viewport().setMouseTracking(True)
        return clicks

    @classmethod
    def bind_terrain_reader(cls, canvas, reader):
        clicks = canvas.findChild(cls) or cls(canvas)
        clicks._terrain_reader = ref(reader)
        return clicks

    @classmethod
    def bind_raster_distribution(cls, canvas, hover):
        clicks = canvas.findChild(cls) or cls(canvas)
        clicks._raster_distribution = ref(hover)
        canvas.viewport().setMouseTracking(True)

    @classmethod
    def bind_viewer(cls, canvas, viewer):
        clicks = canvas.findChild(cls) or cls(canvas)
        previous = clicks._chart_viewer() if clicks._chart_viewer is not None else None
        if previous is not None and previous is not viewer and not sip.isdeleted(previous):
            previous.clear_hover()
        clicks._chart_viewer = ref(viewer)
        canvas.viewport().setMouseTracking(True)
        return clicks

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.listeners = WeakKeyDictionary()
        self.hovers = WeakKeyDictionary()
        self._terrain_reader = None
        self._raster_distribution = None
        self._chart_viewer = None
        self.forwarding = False
        self.press = None
        canvas.installEventFilter(self)
        canvas.viewport().installEventFilter(self)
        canvas.mapToolSet.connect(self._clear_hover)

    def unbind(self, owner):
        self.listeners.pop(owner, None)
        callback = self.hovers.pop(owner, None)
        hover = callback() if callback is not None else None
        if hover is not None:
            hover.clear('map')
        self.press = None

    def unbind_terrain_reader(self, reader):
        if self._terrain_reader is not None and self._terrain_reader() is reader:
            self._terrain_reader = None
            self.press = None

    def _terrain(self):
        reader = self._terrain_reader() if self._terrain_reader is not None else None
        if reader is not None and not sip.isdeleted(reader) and reader.has_visible_terrain():
            return reader
        return None

    def _viewer(self):
        viewer = self._chart_viewer() if self._chart_viewer is not None else None
        if viewer is not None and not sip.isdeleted(viewer) and viewer.mode:
            return viewer
        return None

    def _raster(self):
        hover = self._raster_distribution() if self._raster_distribution is not None else None
        if hover is not None and not sip.isdeleted(hover) and hover.has_visible_distribution():
            return hover
        return None

    def _active(self):
        reader = self._terrain()
        raster = self._raster()
        if raster is not None:
            yield raster.pin_at
        if reader is not None:
            yield reader.read_terrain_cell
            return
        if raster is not None:
            return
        viewer = self._viewer()
        if viewer is not None:
            if viewer.active:
                yield viewer.pin
            return
        for owner, callback in list(self.listeners.items()):
            select = callback()
            hover_ref = self.hovers.get(owner)
            if hover_ref is not None:
                hover = hover_ref()
                if hover is None or sip.isdeleted(hover) or not hover.active:
                    continue
            if select and not sip.isdeleted(owner) and owner.isVisible() and owner.isEnabled():
                yield select

    def _clear_hover(self):
        viewer = self._chart_viewer() if self._chart_viewer is not None else None
        if viewer is not None and not sip.isdeleted(viewer):
            viewer.clear_hover()
        for callback in list(self.hovers.values()):
            hover = callback()
            if hover is not None and not sip.isdeleted(hover):
                hover.clear('map')

    def _preview_hover(self, event):
        tool = self.canvas.mapTool()
        if (event.buttons() or event.modifiers() or self._terrain() is not None
                or (tool is not None and not isinstance(tool, QgsMapToolPan))):
            self._clear_hover()
            return
        viewer = self._viewer()
        if viewer is not None:
            if viewer.active:
                viewer.preview(event.pos())
            return
        for owner, callback in list(self.hovers.items()):
            hover = callback()
            if hover is None or sip.isdeleted(hover) or sip.isdeleted(owner):
                continue
            if owner.isEnabled() and owner.isVisible():
                hover.schedule('map', event.pos())
            else:
                hover.clear('map')

    def eventFilter(self, watched, event):
        kind = event.type()
        if not self.forwarding:
            if kind == QEvent.MouseMove and watched is not self.canvas:
                self._preview_hover(event)
            elif kind in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.MouseButtonDblClick, QEvent.Wheel):
                self._clear_hover()
        if kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.press = None
            self._clear_hover()
            viewer = self._viewer()
            tool = self.canvas.mapTool()
            if (viewer is not None and viewer.active and self._terrain() is None
                    and (tool is None or isinstance(tool, QgsMapToolPan))):
                viewer.pause()
                return True
            return clear_selection_labels(self.canvas)
        if self.forwarding or watched is self.canvas or kind not in (
                QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease,
                QEvent.MouseButtonDblClick):
            return False
        tool = self.canvas.mapTool()
        if tool is not None and not isinstance(tool, QgsMapToolPan):
            self.press = None
            return False
        if kind in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick):
            self.press = None
            if (event.button() == Qt.LeftButton and event.modifiers() == Qt.NoModifier
                    and any(self._active())):
                self.press = QMouseEvent(QEvent.MouseButtonPress, event.localPos(), event.screenPos(),
                                         event.button(), event.buttons(), event.modifiers())
                return True
        elif self.press is not None:
            # Pan recentres even on a stationary click. Give it the complete
            # original gesture only once the pointer has actually started a drag.
            if (event.pos() - self.press.pos()).manhattanLength() > 4 or event.modifiers():
                press, self.press = self.press, None
                self.forwarding = True
                try:
                    QCoreApplication.sendEvent(watched, press)
                finally:
                    self.forwarding = False
                return False
            if kind == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
                self.press = None
                for select in self._active():
                    select(event.pos())
            return True
        return False


class HypsometryMapSelection(QObject):
    def __init__(self, owner, on_click):
        super().__init__(owner)
        self.owner = owner
        self.on_click = on_click
        self.canvas = self.clicks = None
        self.marker = self._selected = None

    def bind(self, canvas):
        if self.canvas is canvas:
            return
        self.unbind()
        if canvas is None or sip.isdeleted(canvas):
            return
        self.canvas = canvas
        self.clicks = ChartMapClicks.bind(canvas, self.owner, self.on_click, hover=self.owner._hover)
        canvas.destinationCrsChanged.connect(self._render)

    def unbind(self):
        self.clear()
        if self.canvas is not None and not sip.isdeleted(self.canvas):
            self.canvas.destinationCrsChanged.disconnect(self._render)
        if self.clicks is not None and not sip.isdeleted(self.clicks):
            self.clicks.unbind(self.owner)
        self.canvas = self.clicks = None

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
