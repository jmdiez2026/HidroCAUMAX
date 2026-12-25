"""Maps and map tools used by the free outlet picker on QGIS's main canvas."""
from urllib.parse import urlsplit

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsDataSourceUri, QgsProject, QgsRasterLayer
from qgis.gui import QgsMapToolEmitPoint

from .outlet_cartography import RELIEF_SOURCES, classification_layer, relief_layer
from .map_canvas import register_layer
from .native_layers_view import TERRAIN_PROPERTY
from .terrain_fallback import (FALLBACK_PROPERTY, RELIEF_KEY, TEMPORARY_BASE_PROPERTY,
                               TerrainFallback, google_parameters, use_terrain_crs)

CLASSIFICATION_PROPERTY = 'HidroCAUMAX/outlet_pfafstetter'

class ProjectOutletTool(QgsMapToolEmitPoint):
    """Use the original map coordinate on release and ignore a dragged click."""

    escape_pressed = pyqtSignal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self._pressed = None
        self.setCursor(Qt.CrossCursor)

    def canvasPressEvent(self, event):
        self._pressed = event.pos() if event.button() == Qt.LeftButton else None

    def canvasMoveEvent(self, event):
        if self._pressed is not None and (
                event.pos() - self._pressed).manhattanLength() > QApplication.startDragDistance():
            self._pressed = None

    def canvasReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if (event.button() == Qt.LeftButton and pressed is not None
                and (event.pos() - pressed).manhattanLength() <= QApplication.startDragDistance()):
            self.canvasClicked.emit(event.originalMapPoint(), Qt.LeftButton)

    def deactivate(self):
        self._pressed = None
        super().deactivate()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.escape_pressed.emit()
        else:
            super().keyPressEvent(event)


def google_basemap(label, style):
    uri = QgsDataSourceUri()
    uri.setParam('type', 'xyz')
    uri.setParam('url', 'https://mt1.google.com/vt/lyrs=' + style + '&x={x}&y={y}&z={z}')
    uri.setParam('zmin', '0')
    uri.setParam('zmax', '20')
    layer = QgsRasterLayer(bytes(uri.encodedUri()).decode('utf-8'), label, 'wms')
    layer.setAttribution('© Google y proveedores de imágenes')
    return layer


def _google_style(layer):
    if layer is None or layer.providerType() != 'wms':
        return None
    uri = QgsDataSourceUri()
    uri.setEncodedUri(layer.source())
    if uri.param('type') != 'xyz':
        return None
    style = google_parameters(uri.param('url')).get('lyrs', [None])[0]
    return style if style in ('p', 'm', 'y', 's') else None


class ProjectPickerLayers:
    """Temporary references and basemap choice scoped to one picker session."""

    def __init__(self, canvas, terrain_status):
        self.canvas = canvas
        self.project = QgsProject.instance()
        self.reference_ids = set()
        self.delineation_ids = set()
        self.points_id = None
        self.points_source = None
        self.basemap_id = None
        self.terrain_id = None
        self.hidden_bases = set()
        self.group = None
        self.terrain_status = terrain_status
        self.terrain_watch = TerrainFallback(canvas, self._active_terrain, self._use_relief, self._find_relief)

    def add_reference(self, layer, *, delineation=False):
        root = self.project.layerTreeRoot()
        if any(node.isVisible() and node.layer() and
               (node.layer().providerType(), node.layer().source()) == (layer.providerType(), layer.source())
               for node in root.findLayers()):
            return
        if self.group is None or sip.isdeleted(self.group):
            self.group = root.insertGroup(0, 'HidroCAUMAX · Referencias del cierre')
            self.group.setExpanded(False)
        register_layer(self.project, layer, False)
        self.group.addLayer(layer)
        self.reference_ids.add(layer.id())
        if delineation:
            self.delineation_ids.add(layer.id())
        if root.hasCustomLayerOrder():
            order = [other for other in root.customLayerOrder() if other.id() != layer.id()]
            root.setCustomLayerOrder([layer, *order])

    def show_point_layer(self, layer):
        if layer is self.points_source:
            return
        self._remove(self.points_id)
        self.points_id = None
        self.points_source = layer
        # A registered point layer already has its own visibility in QGIS.
        if layer is not None and self.project.mapLayer(layer.id()) is None:
            copy = layer.clone()
            self.add_reference(copy)
            if copy.id() in self.reference_ids:
                self.points_id = copy.id()

    def change_background(self, label, style):
        if self.canvas.theme() and style is not None:
            raise ValueError('El lienzo sigue un tema de mapa. Usa «Capas de GIS» o cambia el tema en QGIS.')
        self.restore_background()
        if style is None:
            return
        if style in ('p', RELIEF_KEY):
            use_terrain_crs(self.canvas, self.project)
        root = self.project.layerTreeRoot()
        visible = [(node, RELIEF_KEY if node.layer().customProperty(FALLBACK_PROPERTY, False)
                    else _google_style(node.layer())) for node in root.findLayers()
                   if node.isVisible() and node.layer() is not None]
        matching = next((node.layer() for node, code in visible if code == style), None)
        if matching is None:
            layer = relief_layer(style) if style in RELIEF_SOURCES else google_basemap(label, style)
            if not layer.isValid() and style != 'p':
                raise ValueError('No se pudo cargar el fondo. Revisa las capas de QGIS.')
            self._add_basemap(layer)
            matching = layer
        for node, code in visible:
            if code and code != style:
                self.hidden_bases.add(node.layerId())
                node.setItemVisibilityChecked(False)
        if style == 'p' and not matching.customProperty(TERRAIN_PROPERTY, False):
            self.terrain_id = matching.id()
            self.terrain_watch.start()

    def _add_basemap(self, layer):
        root = self.project.layerTreeRoot()
        layer.setCustomProperty(TEMPORARY_BASE_PROPERTY, True)
        register_layer(self.project, layer, False)
        root.addLayer(layer)
        self.basemap_id = layer.id()
        if root.hasCustomLayerOrder():
            order = [other for other in root.customLayerOrder() if other != layer]
            root.setCustomLayerOrder([*order, layer])

    def _active_terrain(self):
        node = self.project.layerTreeRoot().findLayer(self.terrain_id or '')
        if node is not None and node.isVisible() and node.layer() is not None:
            return node.layer()
        return None

    def _find_relief(self):
        for layer_id in self.hidden_bases:
            layer = self.project.mapLayer(layer_id)
            if layer is not None and layer.customProperty(FALLBACK_PROPERTY, False):
                return layer
        return None

    def _use_relief(self, terrain, relief):
        if relief is not None:
            use_terrain_crs(self.canvas, self.project)
            if self.basemap_id == terrain.id():
                self._remove(self.basemap_id)
            else:
                node = self.project.layerTreeRoot().findLayer(terrain.id())
                self.hidden_bases.add(terrain.id())
                node.setItemVisibilityChecked(False)
            self.terrain_id = None
            self.terrain_watch.stop()
            node = self.project.layerTreeRoot().findLayer(relief.id())
            if node is None:
                self._add_basemap(relief)
            else:
                node.setItemVisibilityChecked(True)
        self.terrain_status(relief is not None)

    def set_classification(self, keys, cancelled=lambda: False):
        if self.canvas.theme():
            raise ValueError('El lienzo sigue un tema de mapa. Desactiva el tema para mostrar la clasificación.')
        root = self.project.layerTreeRoot()
        existing = {node.layer().customProperty(CLASSIFICATION_PROPERTY): node
                    for node in root.findLayers() if node.layer() and
                    node.layer().customProperty(CLASSIFICATION_PROPERTY)}
        missing = {}
        for key in keys:
            if key not in existing:
                layer = classification_layer(key)
                if cancelled():
                    return
                if not layer.isValid():
                    raise ValueError('El WMS del MITECO no ha podido cargar «' + layer.name() + '».')
                layer.setCustomProperty(CLASSIFICATION_PROPERTY, key)
                missing[key] = layer
        if missing:
            group = root.findGroup('HidroCAUMAX · Clasificación Cuencas')
            if group is None:
                group = root.insertGroup(0, 'HidroCAUMAX · Clasificación Cuencas')
                group.setExpanded(False)
            group.setItemVisibilityChecked(True)
            for key, layer in missing.items():
                register_layer(self.project, layer, False)
                existing[key] = group.insertLayer(0, layer) if key == 'rivers' else group.addLayer(layer)
            if root.hasCustomLayerOrder():
                overlays = [existing[key].layer() for key in ('rivers','basins') if key in existing]
                order = [layer for layer in root.customLayerOrder() if layer not in overlays]
                root.setCustomLayerOrder([*overlays, *order])
        for node in root.findLayers():
            layer = node.layer()
            if layer is None or layer.providerType() != 'wms' or not node.isVisible() or node in existing.values():
                continue
            uri = QgsDataSourceUri()
            uri.setEncodedUri(layer.source())
            host = urlsplit(uri.param('url')).hostname
            if host == 'gis.miteco.gob.es' and uri.param('layers').split(':')[-1] in (
                    'rios_pfaf_cx','subcuencas_pfaf_cx'):
                node.setItemVisibilityChecked(False)
        for key, node in existing.items():
            if key in keys:
                node.setItemVisibilityCheckedParentRecursive(True)
            else:
                node.setItemVisibilityChecked(False)

    def _remove(self, layer_id):
        if layer_id and self.project.mapLayer(layer_id):
            self.project.removeMapLayer(layer_id)
        self.reference_ids.discard(layer_id)
        self.delineation_ids.discard(layer_id)

    def _remove_empty_group(self):
        group = self.group
        if group is not None and not sip.isdeleted(group) and group.parent() and not group.children():
            group.parent().removeChildNode(group)
            self.group = None

    def clear_delineation_references(self):
        """Only layers added by show_reference belong to the previous basin."""
        for layer_id in tuple(self.delineation_ids):
            self._remove(layer_id)
        self._remove_empty_group()

    def restore_background(self):
        self.terrain_id = None
        self.terrain_watch.stop()
        self._remove(self.basemap_id)
        self.basemap_id = None
        root = self.project.layerTreeRoot()
        for layer_id in self.hidden_bases:
            node = root.findLayer(layer_id)
            if node is not None:
                node.setItemVisibilityChecked(True)
        self.hidden_bases.clear()

    def dispose(self):
        self.restore_background()
        self.terrain_watch.deleteLater()
        for layer_id in tuple(self.reference_ids):
            self._remove(layer_id)
        self._remove_empty_group()
        self.group = self.points_source = self.points_id = None
