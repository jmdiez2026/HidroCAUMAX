"""Transient map highlight and mouse sampling for a terrain distribution."""

import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.core import (QgsColorRampShader, QgsCoordinateTransform, QgsCsException,
                       QgsPalettedRasterRenderer, QgsProject, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)
from qgis.gui import QgsMapCanvas

from .delineation_cleanup import TERRAIN_RASTER_OWNER
from .layer_hover import SUPPRESS_LAYER_HOVER
from .map_canvas import preserve_view, register_layer


def _selection_renderer(provider, selection, categorical, color):
    low, high, include_high = selection
    if categorical or (include_high and low == high):
        return QgsPalettedRasterRenderer(provider, 1, [
            QgsPalettedRasterRenderer.Class(float(low), color, f'{low:g}')])
    transparent = QColor(0, 0, 0, 0)
    ramp = QgsColorRampShader(low, high)
    ramp.setColorRampType(QgsColorRampShader.Discrete)
    ramp.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(math.nextafter(low, -math.inf), transparent),
        QgsColorRampShader.ColorRampItem(high if include_high else math.nextafter(high, -math.inf),
                                         color),
        QgsColorRampShader.ColorRampItem(math.inf, transparent),
    ])
    shader = QgsRasterShader(low, high)
    shader.setRasterShaderFunction(ramp)
    return QgsSingleBandPseudoColorRenderer(provider, 1, shader)


class TerrainRasterHover(QObject):
    def __init__(self, owner, iface):
        super().__init__(owner)
        self.owner, self.iface = owner, iface
        self.project = QgsProject.instance()
        self.canvas = getattr(iface, 'mapCanvas', lambda: None)()
        self.viewport = self.canvas.viewport() if isinstance(self.canvas, QgsMapCanvas) else None
        self._position = None
        self._overlay_id = None
        self._source_id = None
        self._source_node = None
        self._visibility_node = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._sample)
        self._visibility_timer = QTimer(self)
        self._visibility_timer.setSingleShot(True)
        self._visibility_timer.timeout.connect(self._clear_if_source_hidden)
        if self.viewport is not None:
            self.viewport.installEventFilter(self)

    def eventFilter(self, watched, event):
        if watched is self.viewport and self.owner.isVisible() and self.owner.isEnabled():
            kind = event.type()
            if kind == QEvent.MouseMove and event.buttons() == Qt.NoButton:
                self._position = QPoint(event.pos())
                if not self._timer.isActive():
                    self._timer.start()
            elif kind in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress, QEvent.Wheel,
                          QEvent.MouseMove):
                self.cancel_sample()
                self.owner._distribution_point(None, 'map')
        return False

    def cancel_sample(self):
        self._timer.stop()
        self._position = None

    def _sample(self):
        position, self._position = self._position, None
        self.owner._distribution_point(self._native_point(position, self._visible_layer()), 'map')

    def _visible_layer(self):
        if (self.viewport is None or sip.isdeleted(self.viewport)
                or not self.owner.isVisible() or not self.owner.isEnabled()
                or self.owner._disposed or self.owner._distribution is None):
            return None
        tool = self.canvas.mapTool()
        node = self.owner.active_raster_node()
        if node is None or not node.isVisible() or (tool and tool.property(SUPPRESS_LAYER_HOVER)):
            return None
        layer = node.layer()
        if layer is None or layer.id() != self.owner._distribution_layer_id:
            return None
        renderer = layer.renderer()
        if renderer is not None and renderer.opacity() > 0 and layer.isInScaleRange(self.canvas.scale()):
            return layer
        return None

    def _native_point(self, position, layer):
        if position is None or layer is None:
            return None
        settings = self.canvas.mapSettings()
        transform = QgsCoordinateTransform(settings.destinationCrs(), layer.crs(), self.project)
        try:
            return transform.transform(settings.mapToPixel().toMapCoordinates(position.x(), position.y()))
        except QgsCsException:
            return None

    def has_visible_distribution(self):
        return self._visible_layer() is not None

    def pin_at(self, pos):
        self.cancel_sample()
        layer = self._visible_layer()
        if layer is not None:
            self.owner._distribution_point(self._native_point(pos, layer), 'map', pin=True)

    def show(self, node, selection, categorical, *, color):
        if (self.viewport is None or sip.isdeleted(self.viewport) or node is None
                or not node.isVisible() or selection is None or color is None):
            self.clear()
            return
        layer = node.layer()
        if layer is None or layer.renderer() is None or not layer.renderer().opacity():
            self.clear()
            return
        overlay = self.project.mapLayer(self._overlay_id) if self._overlay_id else None
        opening = overlay is None or self._source_id != layer.id()
        if opening:
            self.clear()
            overlay = layer.clone()
            overlay.setName('HidroCAUMAX · Clase de terreno señalada')
            overlay.setCustomProperty(TERRAIN_RASTER_OWNER, 'preview')
        renderer = _selection_renderer(overlay.dataProvider(), selection, categorical, color)
        renderer.setOpacity(.64 * layer.renderer().opacity())
        overlay.setRenderer(renderer)
        # The class already has this color in the opaque source raster. Blend
        # the same color for contrast without changing the source symbology.
        overlay.setBlendMode(QPainter.CompositionMode_HardLight)
        if opening:
            dirty = self.project.isDirty()
            with preserve_view(self.iface):
                register_layer(self.project, overlay, False)
                node.parent().insertLayer(0, overlay).setExpanded(False)
            self._source_id, self._overlay_id = layer.id(), overlay.id()
            self._source_node = node
            self._visibility_node = self.project.layerTreeRoot()
            self._visibility_node.visibilityChanged.connect(self._visibility_changed)
            if not dirty:
                self.project.setDirty(False)
        else:
            overlay.triggerRepaint()

    def _visibility_changed(self):
        self._visibility_timer.start(0)

    def _clear_if_source_hidden(self):
        node = self._source_node
        if node is not None and (sip.isdeleted(node) or not node.isVisible()):
            self.owner._clear_distribution_selection()

    def sync_source_opacity(self):
        if self._source_id is None:
            return
        source = self.project.mapLayer(self._source_id)
        overlay = self.project.mapLayer(self._overlay_id)
        if source is not None and source.renderer() is not None and overlay is not None:
            opacity = source.renderer().opacity()
            if opacity == 0:
                self.owner._clear_distribution_selection()
            else:
                overlay.renderer().setOpacity(.64 * opacity)
                overlay.triggerRepaint()

    def clear(self):
        layer_id, self._overlay_id = self._overlay_id, None
        self._source_id = None
        self._source_node = None
        self._visibility_timer.stop()
        node, self._visibility_node = self._visibility_node, None
        if node is not None and not sip.isdeleted(node):
            node.visibilityChanged.disconnect(self._visibility_changed)
        if layer_id and self.project.mapLayer(layer_id) is not None:
            dirty = self.project.isDirty()
            with preserve_view(self.iface):
                self.project.removeMapLayer(layer_id)
            if not dirty:
                self.project.setDirty(False)

    def dispose(self):
        self.cancel_sample()
        self.clear()
        if self.viewport is not None and not sip.isdeleted(self.viewport):
            self.viewport.removeEventFilter(self)
