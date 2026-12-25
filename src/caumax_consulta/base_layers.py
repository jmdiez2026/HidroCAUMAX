"""Shared starting map for the HidroCAUMAX logo and Limpiar."""
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.core import QgsDataSourceUri, QgsLayerTreeGroup

from .map_services import ROOT_PROPERTY, ROOT_TITLE, SERVICE_PROPERTY, _root_group
from .native_layers_view import TERRAIN_PROPERTY, TERRAIN_URL, frame_uninitialized_map, terrain_background


def _references(root):
    return next((group for group in root.findGroups(recursive=True)
                 if group.customProperty(ROOT_PROPERTY, '') == 'v1'), None) or root.findGroup(ROOT_TITLE)


def _terrain(project):
    layers = project.mapLayers().values()
    for layer in layers:
        if (layer.customProperty(TERRAIN_PROPERTY, False)
                or (layer.providerType() == 'wms'
                    and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL)):
            return layer
    return next((layer for layer in layers if layer.name() == 'Google Terrain'), None)


def protected_nodes(project):
    """Find the two whole subtrees and the background, without changing the map."""
    root = project.layerTreeRoot()
    terrain = _terrain(project)
    nodes = (root.findGroup('CAUMAX_CAPAS'), _references(root),
             root.findLayer(terrain.id()) if terrain is not None else None)
    return tuple(node for node in nodes if node is not None)


def _move_to_bottom(root, node):
    # Insert first so the QGIS registry bridge never drops the underlying layers.
    moved = node.clone()
    root.addChildNode(moved)
    node.parent().removeChildNode(node)
    return moved


def arrange_base_layers(project):
    """Promote existing entries to the root and retain individual layer choices."""
    root = project.layerTreeRoot()
    official = root.findGroup('CAUMAX_CAPAS')
    if official is not None and official.parent() is not root:
        _move_to_bottom(root, official)
    terrain = _terrain(project)
    if terrain is not None:
        node = root.findLayer(terrain.id())
        if node is None:
            root.addLayer(terrain)
        else:
            # Keep analysis overlays above Terrain and the optional satellite below.
            above = [n for n in root.children()
                     if not (hasattr(n, 'layer') and n.layer() is not None
                             and n.layer().customProperty(SERVICE_PROPERTY, '') == 'google_satellite')]
            if node.parent() is not root or not above or node is not above[-1]:
                _move_to_bottom(root, node)
    references = _references(root)
    if references is not None:
        references.setCustomProperty(ROOT_PROPERTY, 'v1')
        references.setName(ROOT_TITLE)
        # Reuse the catalogue's move logic, including exclusive groups and custom order.
        _root_group(project, create=False)
    nodes = protected_nodes(project)
    for node in nodes:
        node.setItemVisibilityChecked(True)
        node.setExpanded(False)
    return nodes


def _load_official(iface, warn, empty_group):
    def normal(text):
        return str(text).replace('&', '').strip().rstrip('.…').strip().casefold()

    menu = getattr(iface, 'pluginMenu', lambda: None)()
    action = next((child for parent in (menu.actions() if menu is not None else ())
                   if parent.menu() is not None and normal(parent.text()) == 'caumax'
                   for child in parent.menu().actions()
                   if normal(child.text()) in ('cargar capas caumax', 'cargar capas de caumax')), None)
    if action is not None and action.isEnabled():
        if empty_group is not None:
            empty_group.parent().removeChildNode(empty_group)
        action.trigger()
    elif warn:
        reason = ('La acción CARGAR CAPAS CAUMAX está deshabilitada.' if action is not None else
                  'No se encuentra Complementos > CAUMAX > CARGAR CAPAS CAUMAX. '
                  'Comprueba que el complemento oficial CAUMAX está activado.')
        QMessageBox.warning(iface.mainWindow(), 'Cargar capas de CAUMAX', reason)


def ensure_base_layers(plugin, *, warn=True, initialize_view=False):
    """Complete an existing map without updating the plugin or toggling services."""
    loader = plugin._map_services
    project = loader.project
    root = project.layerTreeRoot()
    official = root.findGroup('CAUMAX_CAPAS')
    if official is None or not official.children():
        _load_official(plugin.iface, warn, official)
        official = root.findGroup('CAUMAX_CAPAS')

    terrain = _terrain(project)
    if terrain is not None:
        # Legacy projects may only have the original display name or XYZ URL.
        terrain.setCustomProperty(TERRAIN_PROPERTY, True)
    terrain_background(project, official if official is not None else QgsLayerTreeGroup())
    references = _references(root)
    if references is not None:
        references.setCustomProperty(ROOT_PROPERTY, 'v1')
    if not loader.busy and (references is None or not references.findLayers()):
        loader.load()
    # Asynchronous reference services publish immediately below CAUMAX_CAPAS.
    nodes = arrange_base_layers(project)
    if initialize_view:
        canvas = getattr(plugin.iface, 'mapCanvas', lambda: None)()
        terrain = _terrain(project)
        if canvas is not None and terrain is not None and terrain.isValid():
            frame_uninitialized_map(canvas, project, terrain)
    return nodes
