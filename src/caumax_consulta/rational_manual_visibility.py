"""Reversible layer-tree changes while selecting a free manual study point."""

from qgis.PyQt import sip
from qgis.core import QgsDataSourceUri, QgsLayerTreeGroup

from .native_layers_view import TERRAIN_PROPERTY, TERRAIN_URL, _normal_name


def _networks(group, official=False):
    """The stock QLR uses one classified layer. Some projects use a group."""
    for node in group.children():
        name = _normal_name(node.name())
        if official and name == 'red10km2':
            yield node
        elif isinstance(node, QgsLayerTreeGroup):
            inside = official or name in ('caumax_capas', 'capas_caumax')
            yield from _networks(node, inside)


def _terrain_node(root):
    fallback = None
    for node in root.findLayers():
        layer = node.layer()
        if layer is None or not layer.isValid():
            continue
        if (layer.customProperty(TERRAIN_PROPERTY, False)
                or _normal_name(layer.name()) in ('googleterrain', 'googlerelieve')
                or (layer.providerType() == 'wms'
                    and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL)):
            if node.isVisible():
                return node
            if fallback is None:
                fallback = node
    return fallback


class ManualVisibility:
    """Change only the relevant check marks and respect subsequent user choices."""

    def __init__(self, project, iface):
        self.project, self.iface = project, iface
        self._root = None
        self._changes = []

    def _set(self, node, checked):
        if node.itemVisibilityChecked() == checked:
            return
        parent = node.parent()
        if checked and parent.isMutuallyExclusive():
            # QGIS automatically unchecks the previous basemap in an exclusive group.
            self._changes.extend((sibling, True) for sibling in parent.children()
                                 if sibling.itemVisibilityChecked())
        self._changes.append((node, not checked))
        node.setItemVisibilityChecked(checked)

    def _changed(self, node):
        # A manual toggle takes precedence even if the user toggles twice.
        self._changes = [(item, previous) for item, previous in self._changes
                         if item is not node]

    def _refresh(self):
        try:
            self.iface.mapCanvas().refresh()
        except (AttributeError, RuntimeError):
            pass  # The canvas may already be gone during QGIS shutdown.

    def activate(self):
        if self._root is not None:
            return
        self._root = root = self.project.layerTreeRoot()
        for node in _networks(root):
            self._set(node, False)
        node = _terrain_node(root)
        while node is not None and node is not root:
            self._set(node, True)
            node = node.parent()
        root.visibilityChanged.connect(self._changed)
        if self._changes:
            self._refresh()

    def restore(self):
        root, self._root = self._root, None
        changes, self._changes = self._changes, []
        if root is None or sip.isdeleted(root):
            return
        root.visibilityChanged.disconnect(self._changed)
        for node, previous in reversed(changes):
            if sip.isdeleted(node) or node.parent() is None:
                continue
            parent = node.parent()
            if previous and parent.isMutuallyExclusive() and any(
                    sibling.itemVisibilityChecked() for sibling in parent.children()):
                continue
            node.setItemVisibilityChecked(previous)
        if changes:
            self._refresh()
