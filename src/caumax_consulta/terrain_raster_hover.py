"""Filter the canvas to a terrain interval and sample it with the mouse."""

import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtXml import QDomDocument
from qgis.core import (QgsColorRampShader, QgsCoordinateTransform, QgsCsException,
                       QgsMapLayerStyle, QgsPalettedRasterRenderer, QgsProject, QgsRasterShader,
                       QgsSingleBandPseudoColorRenderer)
from qgis.gui import QgsMapCanvas

from .layer_hover import SUPPRESS_LAYER_HOVER
from .terrain_raster_style import RASTER_STYLE_REVISION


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


def _discrete_ramp(layer):
    renderer = layer.renderer()
    shader = renderer.shader() if isinstance(renderer, QgsSingleBandPseudoColorRenderer) else None
    ramp = shader.rasterShaderFunction() if shader is not None else None
    return ramp if isinstance(ramp, QgsColorRampShader) and ramp.colorRampType() == QgsColorRampShader.Discrete else None


def _style_xml(layer):
    style = QgsMapLayerStyle()
    style.readFromLayer(layer)
    xml = style.xmlData()
    ramp = _discrete_ramp(layer)
    if ramp is None:
        return xml
    # QGIS rounds some breaks when serializing a style. Preserve the previous
    # representable double so the last pixel of an adjacent class stays hidden.
    document = QDomDocument()
    document.setContent(xml)
    items = document.elementsByTagName('colorrampshader').item(0).toElement().elementsByTagName('item')
    for index, entry in enumerate(ramp.colorRampItemList()):
        items.item(index).toElement().setAttribute('value', repr(entry.value))
    return document.toString(-1)


class TerrainRasterHover(QObject):
    def __init__(self, owner, iface):
        super().__init__(owner)
        self.owner = owner
        self.project = QgsProject.instance()
        self.canvas = getattr(iface, 'mapCanvas', lambda: None)()
        self.viewport = self.canvas.viewport() if isinstance(self.canvas, QgsMapCanvas) else None
        self._position = None
        self._filtered_layer = None
        self._overrides = {}
        self._native_breaks = {}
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
            self.canvas.themeChanged.connect(self._clear_for_theme)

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
        # A map theme owns its layer styles. Do not switch themes as the mouse moves.
        if self.canvas.theme():
            return
        if self._source_node is not node:
            self.clear()
            self._source_node = node
            self._filtered_layer = layer.clone()
            self._visibility_node = self.project.layerTreeRoot()
            self._visibility_node.visibilityChanged.connect(self._visibility_changed)
        renderer = _selection_renderer(self._filtered_layer.dataProvider(), selection, categorical, color)
        renderer.copyCommonProperties(layer.renderer())
        self._filtered_layer.setRenderer(renderer)

        styles = dict(self.canvas.layerStyleOverrides())
        # Other checked terrain products must not fill the gaps in the selected class.
        for layer_id in self.owner.checked_layer_ids() - {layer.id()} - self._overrides.keys():
            sibling = self.project.mapLayer(layer_id)
            if sibling is not None and sibling.renderer() is not None:
                hidden = sibling.clone()
                hidden.renderer().setOpacity(0.)
                self._set_style_override(styles, layer_id, hidden)
        self._set_style_override(styles, layer.id(), self._filtered_layer)
        self.canvas.setLayerStyleOverrides(styles)
        self.canvas.refresh()

    def _set_style_override(self, styles, layer_id, styled_layer):
        layer = self.project.mapLayer(layer_id)
        if layer is not None:
            revision = layer.customProperty(RASTER_STYLE_REVISION, 0)
            if layer_id not in self._native_breaks or self._native_breaks[layer_id][0] != revision:
                ramp = _discrete_ramp(layer)
                items = tuple((item.value, QColor(item.color), item.label)
                              for item in ramp.colorRampItemList()) if ramp is not None else ()
                self._native_breaks[layer_id] = revision, items
        override = _style_xml(styled_layer)
        previous = styles.get(layer_id)
        if layer_id in self._overrides and self._overrides[layer_id][1] == previous:
            previous = self._overrides[layer_id][0]
        self._overrides[layer_id] = previous, override
        styles[layer_id] = override

    def _restore_native_breaks(self, layer_id, saved):
        layer = self.project.mapLayer(layer_id)
        if layer is None or saved is None:
            return
        revision, items = saved
        ramp = _discrete_ramp(layer)
        if not items or ramp is None or layer.customProperty(RASTER_STYLE_REVISION, 0) != revision:
            return
        current = tuple((item.value, item.color, item.label) for item in ramp.colorRampItemList())
        if len(current) != len(items) or current == items:
            return
        # Restore only rounding from QGIS's temporary style serialization, keeping any native edits.
        if all((actual == value or actual == math.nextafter(value, math.inf)) and color == expected and label == name
               for (actual, color, label), (value, expected, name) in zip(current, items, strict=True)):
            ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(*item) for item in items])

    def _clear_for_theme(self, _theme):
        self.cancel_sample()
        self.owner._clear_distribution_selection()

    def _visibility_changed(self):
        self._visibility_timer.start(0)

    def _clear_if_source_hidden(self):
        node = self._source_node
        if node is not None and (sip.isdeleted(node) or not node.isVisible()):
            self.owner._clear_distribution_selection()

    def sync_source_opacity(self):
        node = self._source_node
        if node is None or sip.isdeleted(node) or self.canvas.theme():
            return
        source = node.layer()
        if source is not None and source.renderer() is not None:
            opacity = source.renderer().opacity()
            if opacity == 0:
                self.owner._clear_distribution_selection()
            else:
                self._filtered_layer.renderer().setOpacity(opacity)
                styles = dict(self.canvas.layerStyleOverrides())
                self._set_style_override(styles, source.id(), self._filtered_layer)
                self.canvas.setLayerStyleOverrides(styles)
                self.canvas.refresh()

    def clear(self):
        previous, self._overrides = self._overrides, {}
        breaks, self._native_breaks = self._native_breaks, {}
        self._filtered_layer = None
        self._source_node = None
        self._visibility_timer.stop()
        node, self._visibility_node = self._visibility_node, None
        if node is not None and not sip.isdeleted(node):
            node.visibilityChanged.disconnect(self._visibility_changed)
        if previous and not sip.isdeleted(self.canvas) and not self.canvas.theme():
            styles = dict(self.canvas.layerStyleOverrides())
            restored = []
            for layer_id, (original, override) in previous.items():
                if styles.get(layer_id) != override:
                    continue
                if original is None or self.project.mapLayer(layer_id) is None:
                    styles.pop(layer_id, None)
                else:
                    styles[layer_id] = original
                restored.append(layer_id)
            self.canvas.setLayerStyleOverrides(styles)
            for layer_id in restored:
                self._restore_native_breaks(layer_id, breaks.get(layer_id))
            self.canvas.refresh()

    def dispose(self):
        self.cancel_sample()
        self.clear()
        if self.viewport is not None and not sip.isdeleted(self.viewport):
            self.viewport.removeEventFilter(self)
            self.canvas.themeChanged.disconnect(self._clear_for_theme)
        self.viewport = None
