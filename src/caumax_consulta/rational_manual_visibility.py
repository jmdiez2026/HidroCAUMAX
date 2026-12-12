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


def _network_layers(root):
    for node in _networks(root):
        if isinstance(node, QgsLayerTreeGroup):
            yield from node.findLayers()
        else:
            yield node


def _is_terrain(layer):
    return layer.isValid() and (
        layer.customProperty(TERRAIN_PROPERTY, False)
        or _normal_name(layer.name()) in ('googleterrain', 'googlerelieve')
        or (layer.providerType() == 'wms' and QgsDataSourceUri(layer.source()).param('url') == TERRAIN_URL))


def _terrain_node(root):
    fallback = None
    for node in root.findLayers():
        layer = node.layer()
        if layer is None or not layer.isValid():
            continue
        if _is_terrain(layer):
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
        self._pick = None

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
        # Enable only the CAUMAX overlay and its ancestors. Neither the active
        # vector layer nor the snapping configuration participates in the pick.
        for node in [*_network_layers(root), _terrain_node(root)]:
            while node is not None and node is not root:
                self._set(node, True)
                node = node.parent()
        root.visibilityChanged.connect(self._changed)
        if self._changes:
            self._refresh()

    def _overlay(self, previous):
        """Find the official network without querying any features."""
        root = self.project.layerTreeRoot()
        networks = [node.layer() for node in _network_layers(root)
                    if node.isVisible() and node.layer() and node.layer().isValid()]
        # A standalone canvas can have layers that have no project tree node.
        networks.extend(layer for layer in previous
                        if _normal_name(layer.name()) == 'red10km2' and layer.isValid()
                        and root.findLayer(layer.id()) is None)
        return networks

    def begin_pick(self, canvas):
        """Show the network at any zoom while the free point tool owns the click."""
        if self._pick is not None:
            return
        previous, theme = canvas.layers(), canvas.theme()
        networks = self._overlay(previous)
        relief = next((layer for layer in previous if _is_terrain(layer)), None)
        if relief is None:
            node = _terrain_node(self.project.layerTreeRoot())
            if node is not None and node.isVisible():
                relief = node.layer()
        background = [relief] if relief is not None else previous
        reference = networks + [layer for layer in background if layer not in networks]
        # The official QLR limits Red 10 km² to 1:700,000. Do not change
        # extent, scale bounds, symbols, selection, or project snapping settings.
        limited = [layer for layer in networks if layer.hasScaleBasedVisibility()]
        if previous == reference and not limited:
            return
        self._pick = (reference, previous, theme, limited)
        for layer in limited:
            layer.setScaleBasedVisibility(False)
            layer.triggerRepaint()
        if previous != reference:
            if theme:
                canvas.setTheme('')
            canvas.setLayers(reference)
        canvas.refresh()

    def end_pick(self, canvas):
        if self._pick is None:
            return
        reference, previous, theme, limited = self._pick
        self._pick = None
        for layer in limited:
            if not sip.isdeleted(layer):
                layer.setScaleBasedVisibility(True)
                layer.triggerRepaint()
        if canvas is None or sip.isdeleted(canvas):
            return
        # Respect a new theme or a different layer choice made while picking.
        if not canvas.theme() and canvas.layers() == reference and previous != reference:
            if theme and self.project.mapThemeCollection().hasMapTheme(theme):
                canvas.setTheme(theme)
            else:
                canvas.setLayers([layer for layer in previous if not sip.isdeleted(layer)])
        canvas.refresh()

    def restore(self):
        self.end_pick(None)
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
