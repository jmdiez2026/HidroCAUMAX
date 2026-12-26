"""Style the layers published by the native CAUMAX loader."""
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtGui import QColor
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsProject, QgsRasterLayer, QgsRectangle,
                       QgsCategorizedSymbolRenderer, QgsDataSourceUri, QgsVectorLayer,
                       QgsRenderContext, QgsWkbTypes,
                       QgsUnitTypes)
from .map_canvas import register_layer
from .terrain_fallback import (FALLBACK_MESSAGE, FALLBACK_PROPERTY, FALLBACK_UNAVAILABLE,
                               TEMPORARY_BASE_PROPERTY, TerrainFallback, use_terrain_crs)
import qgis.utils


TERRAIN_URL = 'https://mt1.google.com/vt/lyrs=p&x={x}&y={y}&z={z}'
TERRAIN_PROPERTY = 'HidroCAUMAX/startup_terrain'
IBERIA_BOUNDS = (-11.0, 35.6, 5.5, 44.2)
# The stock CAUMAX red10km.qml classifies "sup" = 1 (10–50 km²) and
# "sup" = 2 (>50 km²). The second category's original width is 0.50 mm.
# Change ONLY that category: 150 % × 0.50 = 0.75 mm.
NETWORK_PINK = '#e000d4'  # vivid violet-pink
NETWORK_ORIGINAL_WIDTH_MM = 0.50
NETWORK_WIDTH_FACTOR = 1.50
NETWORK_LINE_WIDTH_MM = NETWORK_ORIGINAL_WIDTH_MM * NETWORK_WIDTH_FACTOR
NETWORK_STYLE_REVISION = 'caumax-red10-sup2-violetpink-150pct-v2'


def place_satellite_below_terrain(project):
    root = project.layerTreeRoot()
    satellite = next((layer for layer in project.mapLayers().values()
        if layer.customProperty('HidroCAUMAX/service_id', '') == 'google_satellite'), None)
    if satellite is None:
        return
    node = root.findLayer(satellite.id())
    terrain = next((layer for layer in project.mapLayers().values()
        if layer.customProperty(TERRAIN_PROPERTY, False)
        or (layer.providerType() == 'wms' and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL)), None)
    backgrounds = [layer for layer in (terrain, startup_relief(project)) if layer is not None]
    children = root.children()
    background_nodes = [root.findLayer(layer.id()) for layer in backgrounds]
    positions = [children.index(other) for other in background_nodes if other in children]
    target = max(positions) + 1 if positions else len(children)
    placed = node is not None and node.parent() is root and (
        children.index(node) == target if positions else children[-1] is node)
    if node is not None and not placed:
        clone = node.clone()
        root.insertChildNode(target, clone)
        node.parent().removeChildNode(node)
    if backgrounds and root.hasCustomLayerOrder():
        order = [layer for layer in root.customLayerOrder() if layer.id() != satellite.id()]
        position = max((i + 1 for i, layer in enumerate(order) if layer in backgrounds), default=len(order))
        root.setCustomLayerOrder(order[:position]+[satellite]+order[position:])


def _normal_name(label):
    """Match QGIS' superscript ², ordinary 2 and spaces without locale bias."""
    return ''.join(str(label).casefold().split()).replace('²', '2').replace('^2', '2')


def _correct_network_symbol(symbol):
    """Compare the *actual* renderer; native CAUMAX may reset it at any time."""
    return (symbol is not None
            and symbol.color().name().lower() == NETWORK_PINK
            and abs(symbol.width() - NETWORK_LINE_WIDTH_MM) < 1e-6
            and symbol.symbolLayerCount() > 0
            and symbol.symbolLayer(0).widthUnit() == QgsUnitTypes.RenderMillimeters)


def _styled_network_symbol(symbol):
    symbol = symbol.clone()
    symbol.setColor(QColor(NETWORK_PINK))
    symbol.setWidth(NETWORK_LINE_WIDTH_MM)
    symbol.setWidthUnit(QgsUnitTypes.RenderMillimeters)
    return symbol


def style_query_network(project):
    """Style only CAUMAX's "Red > 50 km²" category in "Red 10 km²".

    The CAUMAX QLR/QML does not register a separate layer named Red > 50 km²:
    the target is category value 2 of its "sup" classified vector layer.
    Keep the distinct 10–50 km² category, geometries, legend and attributes.
    Older standalone layers are supported for existing projects.
    """
    for layer in project.mapLayers().values():
        if not isinstance(layer, QgsVectorLayer) or layer.geometryType() != QgsWkbTypes.LineGeometry:
            continue
        name = _normal_name(layer.name())
        renderer = layer.renderer()
        if renderer is None:
            continue
        if name == 'red10km2' and isinstance(renderer, QgsCategorizedSymbolRenderer):
            if renderer.classAttribute().strip().casefold() != 'sup':
                continue
            # Hold QgsRendererCategory wrappers alive while cloning symbols:
            # categories()[i].symbol() from a temporary list may be a dangling
            # SIP pointer after that list's C++ categories are released.
            categories = renderer.categories()
            targets = [
                i for i, category in enumerate(categories)
                if (str(category.value()) == '2'
                    and _normal_name(category.label()) == 'red>50km2'
                    and category.symbol() is not None)
            ]
            if not targets:
                continue
            if any(not _correct_network_symbol(categories[i].symbol())
                   for i in targets):
                replacements = {
                    i: _styled_network_symbol(categories[i].symbol())
                    for i in targets
                }
                modified = renderer.clone()
                for i, symbol in replacements.items():
                    modified.updateCategorySymbol(i, symbol)
                del categories
                layer.setRenderer(modified)
                layer.triggerRepaint()
        elif name == 'red>50km2':
            # Compatibility with older imported projects where this category
            # was saved as its own line layer.
            symbols = list(renderer.symbols(QgsRenderContext()))
            if not symbols:
                continue
            if any(not _correct_network_symbol(symbol) for symbol in symbols):
                modified = renderer.clone()
                for symbol in modified.symbols(QgsRenderContext()):
                    symbol.setColor(QColor(NETWORK_PINK))
                    symbol.setWidth(NETWORK_LINE_WIDTH_MM)
                    symbol.setWidthUnit(QgsUnitTypes.RenderMillimeters)
                layer.setRenderer(modified)
                layer.triggerRepaint()
        else:
            continue
        if layer.customProperty('HidroCAUMAX/query_network_style', '') != NETWORK_STYLE_REVISION:
            layer.setCustomProperty('HidroCAUMAX/query_network_style', NETWORK_STYLE_REVISION)
        layer.setCustomProperty('HidroCAUMAX/query_network_pink', True)


def frame_uninitialized_map(canvas, project):
    """Set the starting view after an explicit load into an unframed canvas."""
    extent = canvas.extent()
    if canvas.theme() or (extent.isFinite() and not extent.isEmpty()):
        return
    target_crs = canvas.mapSettings().destinationCrs()
    if not target_crs.isValid():
        return
    try:
        transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'),
                                           target_crs, project)
        extent = transform.transformBoundingBox(QgsRectangle(*IBERIA_BOUNDS))
    except QgsCsException:
        return
    if extent.isEmpty() or not extent.isFinite():
        return
    canvas.setExtent(extent)
    canvas.refresh()


def startup_relief(project):
    return next((layer for layer in project.mapLayers().values()
                 if layer.customProperty(FALLBACK_PROPERTY, False)), None)


def deactivate_official_layers(group):
    """Uncheck every loaded layer, including the ones nested in subgroups."""
    group.setItemVisibilityChecked(True)
    for node in group.findLayers():
        node.setItemVisibilityChecked(False)


def terrain_background(project, native_group=None, *, canvas=None):
    """Switch the native background and initialize an explicitly supplied blank canvas."""
    root = project.layerTreeRoot()
    terrain = next((layer for layer in project.mapLayers().values()
        if not layer.customProperty(TEMPORARY_BASE_PROPERTY, False)
        and (layer.customProperty(TERRAIN_PROPERTY, False)
             or (layer.providerType() == 'wms' and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL))), None)
    if terrain is None:
        uri = QgsDataSourceUri()
        for key, value in (('type','xyz'),('url',TERRAIN_URL),('zmin','0'),('zmax','19'),('crs','EPSG:3857')):
            uri.setParam(key,value)
        terrain = QgsRasterLayer(bytes(uri.encodedUri()).decode(), 'Google Terrain', 'wms')
        terrain.setAttribution('© Google y proveedores cartográficos')
        terrain.setAttributionUrl('https://maps.google.com')
        register_layer(project, terrain, False)
        root.addLayer(terrain)
    terrain.setCustomProperty(TERRAIN_PROPERTY, True)
    relief = startup_relief(project)
    relief_node = root.findLayer(relief.id()) if relief is not None and relief.isValid() else None
    node = root.findLayer(terrain.id())
    if node is not None:
        node.setItemVisibilityChecked(relief_node is None or not relief_node.isVisible())
        node.setExpanded(False)
    for original in native_group.findLayers() if native_group is not None else ():
        if original.layer() and original.layer().name() == 'Mapas raster del IGN':
            original.setItemVisibilityChecked(False)
    if root.hasCustomLayerOrder():
        backgrounds = [terrain] + ([relief] if relief_node is not None else [])
        order = [layer for layer in root.customLayerOrder() if layer not in backgrounds]
        root.setCustomLayerOrder(order + backgrounds)
    place_satellite_below_terrain(project)
    if canvas is not None and not canvas.theme():
        use_terrain_crs(canvas, project)
        frame_uninitialized_map(canvas, project)
        if node is not None and node.isVisible():
            terrain.triggerRepaint()
    return True


class NativeLayersView(QObject):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self._running = False
        self._terrain_watch = None
        self._action = None
        self._scan_timer = QTimer(self)
        self._scan_timer.setInterval(1000)
        self._scan_timer.timeout.connect(self._scan)
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.timeout.connect(self._apply)
        self._style_timer = QTimer(self)
        self._style_timer.setSingleShot(True)
        self._style_timer.timeout.connect(self._style_loaded_network)

    def start(self):
        if self._running:
            return
        self._running = True
        QgsProject.instance().layersAdded.connect(self._schedule_style)
        canvas = getattr(self.iface, 'mapCanvas', lambda: None)()
        if canvas is not None:
            self._terrain_watch = TerrainFallback(canvas, self._active_terrain, self._use_relief,
                                                 lambda: startup_relief(QgsProject.instance()), self)
            self._terrain_watch.start()
            active = self._active_terrain()
            if active is not None and not canvas.theme():
                active.triggerRepaint()
        self._scan()
        self._scan_timer.start()

    def stop(self):
        self._running = False
        self._scan_timer.stop()
        self._load_timer.stop()
        self._style_timer.stop()
        if self._terrain_watch is not None:
            self._terrain_watch.stop()
            self._terrain_watch.deleteLater()
            self._terrain_watch = None
        try:
            QgsProject.instance().layersAdded.disconnect(self._schedule_style)
        except (RuntimeError, TypeError):
            pass
        self._disconnect()

    def _disconnect(self):
        action, self._action = self._action, None
        if action is not None and not sip.isdeleted(action):
            try:
                action.triggered.disconnect(self._loaded)
            except (RuntimeError, TypeError):
                pass

    def _schedule_style(self, *args):
        if self._running:
            # Let CAUMAX finish setting up its default renderer first.
            self._style_timer.start(0)

    def _style_loaded_network(self):
        if self._running:
            style_query_network(QgsProject.instance())
            if self._terrain_watch is not None:
                self._terrain_watch.sync()

    def _active_terrain(self):
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        layers = self.iface.mapCanvas().layers()
        return next((node.layer() for node in root.findLayers() if node.isVisible() and node.layer() is not None
                     and node.layer().customProperty(TERRAIN_PROPERTY, False)
                     and (node.layer() in layers or not node.layer().isValid())), None)

    def _use_relief(self, terrain, relief):
        if relief is not None:
            project = QgsProject.instance()
            root = project.layerTreeRoot()
            terrain_node = root.findLayer(terrain.id())
            use_terrain_crs(self.iface.mapCanvas(), project)
            relief.setCustomProperty(FALLBACK_PROPERTY, True)
            relief_node = root.findLayer(relief.id())
            if relief_node is None:
                register_layer(project, relief, False)
                parent = terrain_node.parent()
                relief_node = parent.insertLayer(parent.children().index(terrain_node) + 1, relief)
                if root.hasCustomLayerOrder():
                    order = [layer for layer in root.customLayerOrder() if layer != relief]
                    order.insert(order.index(terrain) + 1 if terrain in order else len(order), relief)
                    root.setCustomLayerOrder(order)
            relief_node.setExpanded(False)
            relief_node.setItemVisibilityCheckedParentRecursive(True)
            terrain_node.setItemVisibilityChecked(False)
        if hasattr(self.iface, 'messageBar'):
            self.iface.messageBar().pushMessage('HidroCAUMAX',
                FALLBACK_MESSAGE if relief is not None else FALLBACK_UNAVAILABLE,
                level=Qgis.Info if relief is not None else Qgis.Warning, duration=8)

    def _scan(self):
        if not self._running:
            return
        style_query_network(QgsProject.instance())
        plugin = qgis.utils.plugins.get('caumax')
        action = getattr(plugin, 'actionLoadProject', None)
        if action is not None and sip.isdeleted(action):
            action = None
        if action is self._action:
            return
        self._load_timer.stop()
        self._disconnect()
        if action is not None:
            # Append an observer: do not replace CAUMAX's loader or its slots.
            action.triggered.connect(self._loaded)
            self._action = action

    def _loaded(self, *args):
        if self._running:
            # Wait for the native synchronous loader, including its group move.
            self._load_timer.start(0)

    def _apply(self):
        if not self._running or self._action is None or sip.isdeleted(self._action):
            return
        project = QgsProject.instance()
        group = project.layerTreeRoot().findGroup('CAUMAX_CAPAS')
        if group is None or not any(n.layer() and n.layer().isValid() for n in group.findLayers()):
            return
        deactivate_official_layers(group)
        canvas = self.iface.mapCanvas()
        terrain_background(project, canvas=canvas)
        from .base_layers import arrange_base_layers
        arrange_base_layers(project)
        style_query_network(project)
        canvas.refresh()
