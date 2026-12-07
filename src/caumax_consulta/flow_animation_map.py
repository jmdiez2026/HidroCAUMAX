"""Temporary QGIS layer visibility for a basin's 2D flow animation."""
from qgis.PyQt import sip
from qgis.core import QgsDataSourceUri

from .delineation_cleanup import HYPSOMETRIC_GROUP_OWNER, TERRAIN_RASTER_OWNER
from .native_layers_view import TERRAIN_PROPERTY, TERRAIN_URL


class FlowAnimationMap:
    def __init__(self, project):
        self.root = project.layerTreeRoot()
        self._changed = {}

    def _node(self, layer):
        return None if layer is None or sip.isdeleted(layer) else self.root.findLayer(layer.id())

    def _check(self, node, checked):
        current = node.itemVisibilityChecked()
        if current == checked:
            return
        original, _ = self._changed.get(node, (current, current))
        self._changed[node] = (original, checked)
        node.setItemVisibilityChecked(checked)

    def _show(self, node):
        while node is not None and node is not self.root:
            self._check(node, True)
            node = node.parent()

    def apply(self, *, course, outlines, relief, smoothed):
        main, central = (self._node(course.get(key)) for key in ('main', 'central'))
        original, smooth = (self._node(outlines.get(key)) for key in ('original', 'suavizada'))
        outline = smooth if smoothed and smooth is not None else original
        relief_nodes = [node for layer in relief if (node := self._node(layer)) is not None]
        active_groups = {node.parent() for node in (main, outline, *relief_nodes) if node is not None}
        for group in self.root.findGroups():
            if group in active_groups:
                continue
            if any(group.customProperty(key, '') for key in (
                    'HidroCAUMAX/course_owner', 'HidroCAUMAX/boundary_owner',
                    'HidroCAUMAX/terrain_owner', TERRAIN_RASTER_OWNER, HYPSOMETRIC_GROUP_OWNER)):
                self._check(group, False)

        if main is not None and central is not None:
            self._check(central, False)
        other_outline = original if outline is smooth else smooth
        if outline is not None and other_outline is not None:
            self._check(other_outline, False)
        self._show(self.root.findGroup('CAUMAX_CAPAS'))
        for node in self.root.findLayers():
            layer = node.layer()
            if layer is not None and (layer.customProperty(TERRAIN_PROPERTY, False)
                    or (layer.providerType() == 'wms' and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL)):
                self._show(node)
        for node in (main, outline, *relief_nodes):
            self._show(node)

    def restore(self):
        changed, self._changed = self._changed, {}
        for node, (original, applied) in reversed(tuple(changed.items())):
            if not sip.isdeleted(node) and node.itemVisibilityChecked() == applied:
                node.setItemVisibilityChecked(original)
