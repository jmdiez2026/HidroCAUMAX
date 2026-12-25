"""Maps and map tools used by the free outlet picker on QGIS's main canvas."""
from urllib.parse import parse_qs, urlsplit

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsDataSourceUri, QgsProject, QgsRasterLayer
from qgis.gui import QgsMapToolEmitPoint

from .outlet_cartography import RELIEF_SOURCES, classification_layer, relief_layer
from .map_canvas import register_layer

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
    url = urlsplit(uri.param('url'))
    if url.hostname not in ('mt.google.com', 'mt0.google.com', 'mt1.google.com',
                            'mt2.google.com', 'mt3.google.com'):
        return None
    if url.path.startswith('/vt/lyrs='):
        parameters = url.path.removeprefix('/vt/')
    elif url.path in ('/vt', '/vt/'):
        parameters = url.query
    else:
        return None
    style = parse_qs(parameters).get('lyrs', [None])[0]
    return style if style in ('p', 'm', 'y', 's') else None


class ProjectPickerLayers:
    """Temporary references and basemap choice scoped to one picker session."""

    def __init__(self, canvas):
        self.canvas = canvas
        self.project = QgsProject.instance()
        self.reference_ids = set()
        self.points_id = None
        self.points_source = None
        self.basemap_id = None
        self.hidden_bases = set()
        self.group = None

    def add_reference(self, layer):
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
        root = self.project.layerTreeRoot()
        visible = [(node, _google_style(node.layer())) for node in root.findLayers()
                   if node.isVisible()]
        matching = any(code == style for _, code in visible)
        if style and not matching:
            layer = relief_layer(style) if style in RELIEF_SOURCES else google_basemap(label, style)
            if not layer.isValid():
                raise ValueError('No se pudo cargar el fondo. Revisa las capas de QGIS.')
            register_layer(self.project, layer, False)
            root.addLayer(layer)
            self.basemap_id = layer.id()
            if root.hasCustomLayerOrder():
                order = [other for other in root.customLayerOrder() if other.id() != layer.id()]
                root.setCustomLayerOrder([*order, layer])
        for node, code in visible:
            if code and code != style:
                self.hidden_bases.add(node.layerId())
                node.setItemVisibilityChecked(False)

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

    def restore_background(self):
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
        for layer_id in tuple(self.reference_ids):
            self._remove(layer_id)
        group = self.group
        if group is not None and not sip.isdeleted(group) and group.parent() and not group.children():
            group.parent().removeChildNode(group)
        self.group = self.points_source = self.points_id = None
