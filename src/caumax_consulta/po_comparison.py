"""Compare the active P0 crop with an optional, reversible satellite background."""
from weakref import ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QSizePolicy, QSlider, QWidget
from qgis.core import Qgis, QgsDataSourceUri, QgsProject, QgsRasterLayer

from .layer_transparency import LayerTransparency
from .map_canvas import register_layer


def install_row(widget):
    row = QWidget(widget.p0_group)
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(3)
    label = QLabel('Transparencia', row)
    layout.addWidget(label)
    widget.po_transparency_label = label
    slider = QSlider(Qt.Horizontal, row)
    slider.setObjectName('HidroCAUMAXPoTransparency')
    slider.setAccessibleName('Transparencia del recorte de P₀')
    slider.setLayoutDirection(Qt.LeftToRight)
    slider.setRange(0, 100)
    slider.setToolTip('0 % opaco · 100 % transparente. Solo afecta al recorte seleccionado.')
    slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    slider.setMinimumWidth(52)
    layout.addWidget(slider, 1)
    satellite = QCheckBox('Google Satellite', row)
    satellite.setObjectName('HidroCAUMAXPoSatellite')
    satellite.setToolTip('Mostrar Google Satellite justo debajo de P₀. Requiere conexión a Internet.')
    layout.addWidget(satellite)
    widget.po_transparency = slider
    widget.po_satellite_check = satellite
    widget.po_comparison_row = row
    row.setEnabled(False)
    row.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    row.hide()


def attach_row(widget, source, *, below=False):
    # Keep the action buttons together when the comparison controls need a second line.
    row = widget.po_comparison_row
    if source not in widget._po_action_rows:
        row.hide()
        return
    target = widget._po_action_bars[source].layout() if below else widget._po_action_rows[source]
    if target.indexOf(row) < 0:
        current = getattr(widget, '_po_comparison_layout', None)
        if current is not None:
            current.removeWidget(row)
            if isinstance(current, QHBoxLayout):
                current.setStretch(current.count() - 1, 1)
        if below:
            target.addWidget(row)
        else:
            target.insertWidget(target.count() - 1, row, 1)
            target.setStretch(target.count() - 1, 0)
        widget._po_comparison_layout = target
    row.show()


def _place(node, parent, index):
    old = node.parent()
    pos = old.children().index(node)
    if old is parent and index in (pos, pos + 1):
        return node
    # Keep one node registered throughout the move, including in nested groups.
    clone = node.clone()
    parent.insertChildNode(index, clone)
    old.removeChildNode(node)
    return clone


def _satellite(project):
    from .map_services import GOOGLE_SERVICE, SERVICE_PROPERTY, LAYER_PROPERTY, build_xyz_uri
    for layer in project.mapLayers().values():
        if not isinstance(layer, QgsRasterLayer) or not layer.isValid():
            continue
        if layer.customProperty(SERVICE_PROPERTY, '') == GOOGLE_SERVICE.service_id:
            return layer, False
        if layer.providerType() == 'wms':
            uri = QgsDataSourceUri()
            uri.setEncodedUri(layer.source())
            if uri.param('type') == 'xyz' and uri.param('url') == GOOGLE_SERVICE.url:
                return layer, False
    layer = QgsRasterLayer(build_xyz_uri(GOOGLE_SERVICE), 'Google Satellite', 'wms')
    if not layer.isValid():
        raise ValueError('No se pudo cargar Google Satellite. Revise la conexión a Internet.')
    layer.setAttribution(GOOGLE_SERVICE.attribution)
    layer.setAttributionUrl(GOOGLE_SERVICE.attribution_url)
    layer.setCustomProperty(SERVICE_PROPERTY, GOOGLE_SERVICE.service_id)
    layer.setCustomProperty(LAYER_PROPERTY, 'satellite')
    register_layer(project, layer, False)
    return layer, True


class PoComparison(QObject):
    """The two analysis dialogs share one QGIS project and one background."""
    owner = None

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = w = dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self.root = self.project.layerTreeRoot()
        self.saved = None
        self.active_id = None
        self.values = {}
        self.visibility = {}
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        self.links = [(w.po_transparency.valueChanged, self.opacity),
                      (w.po_satellite_check.toggled, self.toggle),
                      (w.changed, self.schedule),
                      (w.po_source_changed, self.sync),
                      (self.project.layersAdded, self.schedule),
                      (self.project.layersRemoved, self.schedule),
                      (self.root.layerOrderChanged, self.schedule)]
        for signal, callback in self.links:
            signal.connect(callback)
        self.schedule()

    def schedule(self, *_):
        if not self.dialog._disposed:
            self.timer.start(0)

    def crop(self):
        source = self.widget.selected_po_source()
        if source == 'none':
            return None
        if source == 'siose':
            return self.widget.siose_controls.layer('po')
        return self.dialog._active_clip_layer(self.dialog._po_kind(source))

    def sync(self, *_):
        if self.dialog._disposed:
            return
        w = self.widget
        layer = self.crop()
        if not layer or not layer.isValid() or not layer.renderer() or not self.root.findLayer(layer.id()):
            self.active_id = None
            w.po_comparison_row.setEnabled(False)
            w.po_satellite_check.setChecked(False)
            return
        w.po_comparison_row.setEnabled(True)
        source = w.selected_po_source()
        opacity = round(100 * (1 - layer.renderer().opacity()))
        if self.active_id != layer.id() and source in self.values:
            opacity = self.values[source]
            LayerTransparency._apply(layer, opacity)
        self.active_id = layer.id()
        with QSignalBlocker(w.po_transparency):
            w.po_transparency.setValue(opacity)
        if self.saved:
            if self.project.mapLayer(self.saved[0]) is None:
                w.po_satellite_check.setChecked(False)
            else:
                self.position(layer)

    def opacity(self, value):
        layer = self.crop()
        if layer and layer.id() == self.active_id:
            self.values[self.widget.selected_po_source()] = value
            LayerTransparency._apply(layer, value)

    def toggle(self, checked):
        if not checked:
            self.restore()
            return
        try:
            layer = self.crop()
            if not layer:
                raise ValueError('Recorte primero la capa de P₀ seleccionada.')
            owner = PoComparison.owner() if PoComparison.owner else None
            if owner and owner is not self and not sip.isdeleted(owner):
                owner.widget.po_satellite_check.setChecked(False)
            background, created = _satellite(self.project)
            node = self.root.findLayer(background.id())
            parent = node.parent() if node else None
            index = parent.children().index(node) if parent else 0
            visible = node.itemVisibilityChecked() if node else False
            order = [item.id() for item in self.root.customLayerOrder()] if self.root.hasCustomLayerOrder() else []
            self.saved = background.id(), created, parent, index, visible, order
            PoComparison.owner = ref(self)
            self.position(layer)
            self.dialog.iface.setActiveLayer(layer)
        except (ValueError, RuntimeError, OSError) as exc:
            self.widget.po_satellite_check.setChecked(False)
            self.dialog.iface.messageBar().pushMessage('P₀', str(exc), level=Qgis.Warning, duration=6)

    def position(self, layer):
        background = self.project.mapLayer(self.saved[0])
        crop = self.root.findLayer(layer.id())
        if not crop or not background:
            return
        parent = crop.parent()
        index = parent.children().index(crop) + 1
        node = self.root.findLayer(background.id())
        node = _place(node, parent, index) if node else parent.insertLayer(index, background)
        # A previous P0 crop above this one would conceal the comparison.
        # Only change the four products of this dialog, never other map themes.
        crops = [self.dialog._active_clip_layer(kind) for kind in ('po', 'po500', 'po_internal')]
        crops.append(self.widget.siose_controls.layer('po'))
        for other in crops:
            if other is None:
                continue
            item = self.root.findLayer(other.id())
            if item is not None:
                self.visibility.setdefault(other.id(), item.itemVisibilityChecked())
                if item.itemVisibilityChecked() != (other == layer):
                    item.setItemVisibilityChecked(other == layer)
        if not crop.isVisible():
            crop.setItemVisibilityCheckedParentRecursive(True)
        if not node.isVisible():
            node.setItemVisibilityChecked(True)
        if self.root.hasCustomLayerOrder():
            order = list(self.root.customLayerOrder())
            rest = [item for item in order if item.id() != background.id()]
            if layer in rest:
                pos = rest.index(layer) + 1
                rest.insert(pos, background)
                if rest != order:
                    self.root.setCustomLayerOrder(rest)

    def restore(self):
        if not self.saved:
            return
        ident, created, parent, index, visible, order = self.saved
        self.saved = PoComparison.owner = None
        for layer_id, checked in self.visibility.items():
            item = self.root.findLayer(layer_id)
            if item is not None:
                item.setItemVisibilityChecked(checked)
        self.visibility.clear()
        layer = self.project.mapLayer(ident)
        if not layer:
            return
        if created:
            self.project.removeMapLayer(ident)
            return
        node = self.root.findLayer(ident)
        if node:
            if parent is None or sip.isdeleted(parent):
                parent = self.root
                index = len(parent.children())
            if node.parent() is parent and parent.children().index(node) < index:
                index += 1
            node = _place(node, parent, min(index, len(parent.children())))
            node.setItemVisibilityChecked(visible)
        if order and self.root.hasCustomLayerOrder() and ident in order:
            rest = [item for item in self.root.customLayerOrder() if item.id() != ident]
            ids = [item.id() for item in rest]
            pos = next((ids.index(i) for i in order[order.index(ident)+1:] if i in ids),len(rest))
            rest.insert(pos, layer)
            self.root.setCustomLayerOrder(rest)

    def dispose(self):
        self.timer.stop()
        for signal, callback in self.links:
            try:
                signal.disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        self.restore()

