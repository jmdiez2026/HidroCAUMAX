"""Shared starting map for the HidroCAUMAX logo and Limpiar."""
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.core import QgsDataSourceUri, QgsLayerTreeGroup

from .map_services import ROOT_PROPERTY, ROOT_TITLE, SERVICE_PROPERTY, _root_group
from .native_layers_view import (TERRAIN_PROPERTY, TERRAIN_URL, deactivate_official_layers, place_satellite_below_terrain,
                                 startup_relief, terrain_background)
from .terrain_fallback import TEMPORARY_BASE_PROPERTY


def _references(root):
    return next((group for group in root.findGroups(recursive=True)
                 if group.customProperty(ROOT_PROPERTY, '') == 'v1'), None) or root.findGroup(ROOT_TITLE)


def _terrain(project):
    layers = [layer for layer in project.mapLayers().values()
              if not layer.customProperty(TEMPORARY_BASE_PROPERTY, False)]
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
    relief = startup_relief(project)
    nodes = (_references(root), root.findGroup('CAUMAX_CAPAS'),
             root.findLayer(terrain.id()) if terrain is not None else None,
             root.findLayer(relief.id()) if relief is not None else None)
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
    backgrounds = [layer for layer in (terrain, startup_relief(project)) if layer is not None]
    if backgrounds:
        nodes = [root.findLayer(layer.id()) for layer in backgrounds]
        above_satellite = [node for node in root.children()
                           if node.customProperty(SERVICE_PROPERTY, '') != 'google_satellite']
        if above_satellite[-len(nodes):] != nodes:
            for layer, node in zip(backgrounds, nodes):
                if node is None:
                    root.addLayer(layer)
                else:
                    _move_to_bottom(root, node)
        place_satellite_below_terrain(project)
    references = _references(root)
    if references is not None:
        references.setCustomProperty(ROOT_PROPERTY, 'v1')
        references.setName(ROOT_TITLE)
        # Reuse the catalogue's move logic, including exclusive groups and custom order.
        _root_group(project, create=False)
    nodes = protected_nodes(project)
    for node in nodes:
        if isinstance(node, QgsLayerTreeGroup):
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


def ensure_base_layers(plugin, *, warn=True, initialize_view=False, complete_references=False):
    """Complete an existing map without updating the plugin or toggling services."""
    loader = plugin._map_services
    project = loader.project
    root = project.layerTreeRoot()
    official = root.findGroup('CAUMAX_CAPAS')
    if official is None or not official.children():
        _load_official(plugin.iface, warn, official)
        official = root.findGroup('CAUMAX_CAPAS')
        if official is not None:
            deactivate_official_layers(official)

    terrain = _terrain(project)
    if terrain is not None:
        # Legacy projects may only have the original display name or XYZ URL.
        terrain.setCustomProperty(TERRAIN_PROPERTY, True)
    canvas = getattr(plugin.iface, 'mapCanvas', lambda: None)() if initialize_view else None
    terrain_background(project, canvas=canvas)
    references = _references(root)
    if references is not None:
        references.setCustomProperty(ROOT_PROPERTY, 'v1')
    if not loader.busy and (complete_references or references is None or not references.findLayers()):
        loader.load()
    # Asynchronous reference services publish immediately above CAUMAX_CAPAS.
    return arrange_base_layers(project)
