"""Transient map highlight and mouse sampling for a terrain distribution."""

import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.core import (QgsColorRampShader, QgsCoordinateTransform, QgsCsException,
                       QgsPalettedRasterRenderer, QgsProject, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)
from qgis.gui import QgsMapCanvas

from .delineation_cleanup import TERRAIN_RASTER_OWNER
from .layer_hover import SUPPRESS_LAYER_HOVER
from .map_canvas import preserve_view, register_layer


_HIGHLIGHT = QColor('#ffd75a')


def _selection_renderer(provider, selection, categorical):
    low, high, include_high = selection
    if categorical or (include_high and low == high):
        return QgsPalettedRasterRenderer(provider, 1, [
            QgsPalettedRasterRenderer.Class(float(low), _HIGHLIGHT, f'{low:g}')])
    transparent = QColor(0, 0, 0, 0)
    ramp = QgsColorRampShader(low, high)
    ramp.setColorRampType(QgsColorRampShader.Discrete)
    ramp.setColorRampItemList([
        QgsColorRampShader.ColorRampItem(math.nextafter(low, -math.inf), transparent),
        QgsColorRampShader.ColorRampItem(high if include_high else math.nextafter(high, -math.inf),
                                         _HIGHLIGHT),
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
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(32)
        self._timer.timeout.connect(self._sample)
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
        point = None
        if position is not None and self.owner.isVisible() and self.owner.isEnabled():
            tool = self.canvas.mapTool()
            node = self.owner.active_raster_node()
            if (node is not None and node.isVisible()
                    and not (tool and tool.property(SUPPRESS_LAYER_HOVER))):
                layer = node.layer()
                settings = self.canvas.mapSettings()
                if layer is not None and layer.renderer().opacity() > 0 and layer.isInScaleRange(settings.scale()):
                    transform = QgsCoordinateTransform(settings.destinationCrs(), layer.crs(), self.project)
                    try:
                        point = transform.transform(settings.mapToPixel().toMapCoordinates(position.x(), position.y()))
                    except QgsCsException:
                        pass
        self.owner._distribution_point(point, 'map')

    def show(self, node, selection, categorical):
        if (self.viewport is None or sip.isdeleted(self.viewport) or node is None
                or not node.isVisible() or selection is None):
            self.clear()
            return
        layer = node.layer()
        overlay = self.project.mapLayer(self._overlay_id) if self._overlay_id else None
        opening = overlay is None or self._source_id != layer.id()
        if opening:
            self.clear()
            overlay = layer.clone()
            overlay.setName('HidroCAUMAX · Clase de terreno señalada')
            overlay.setCustomProperty(TERRAIN_RASTER_OWNER, 'preview')
        renderer = _selection_renderer(overlay.dataProvider(), selection, categorical)
        renderer.setOpacity(.64)
        overlay.setRenderer(renderer)
        if opening:
            dirty = self.project.isDirty()
            with preserve_view(self.iface):
                register_layer(self.project, overlay, False)
                node.parent().insertLayer(0, overlay).setExpanded(False)
            self._source_id, self._overlay_id = layer.id(), overlay.id()
            self._source_node = node
            node.visibilityChanged.connect(self._visibility_changed)
            if not dirty:
                self.project.setDirty(False)
        else:
            overlay.triggerRepaint()

    def _visibility_changed(self):
        QTimer.singleShot(0, self._clear_if_source_hidden)

    def _clear_if_source_hidden(self):
        node = self._source_node
        if node is not None and (sip.isdeleted(node) or not node.isVisible()):
            self.owner._select_distribution(None, self.owner._selection_source)

    def clear(self):
        layer_id, self._overlay_id = self._overlay_id, None
        self._source_id = None
        node, self._source_node = self._source_node, None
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
