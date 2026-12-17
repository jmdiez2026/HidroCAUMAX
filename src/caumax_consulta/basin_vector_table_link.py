"""Link the runoff tables to their visible basin polygons in QGIS."""

from weakref import WeakKeyDictionary, ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt
from qgis.gui import QgsMapCanvas, QgsMapToolPan

from .basin_vector_selection import BasinVectorSelection
from .map_services import HYSOGS_SERVICE, SERVICE_PROPERTY
from .soil_basin_controller import SOIL_CROP_PROPERTY


_OWNERS = WeakKeyDictionary()
_POINTER_EVENTS = (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease,
                   QEvent.MouseButtonDblClick)


class _LinkedTable:
    def __init__(self, owner, table, layer, key_for_feature, show_clip):
        self.owner = owner
        self.table = table
        self._layer = layer
        self._key_for_feature = key_for_feature
        self._show_clip = show_clip
        self.selection = BasinVectorSelection(owner.canvas, owner)
        self.timer = QTimer(owner)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._select_from_table)
        table.itemSelectionChanged.connect(self._queue_selection)
        table.itemClicked.connect(self._queue_selection)

    def _queue_selection(self, *_):
        self.timer.start(0)

    def bind_layer(self):
        layer = self._layer()
        self.selection.set_layer(layer, self._key_for_feature if layer is not None else None)
        return layer

    @property
    def display_table(self):
        return getattr(self.table, 'linked_view', self.table)

    def _select_from_table(self):
        if not self.owner.is_available() or not self.display_table.isVisible():
            return
        rows = self.table.selectionModel().selectedRows(0)
        key = rows[0].data(Qt.UserRole) if rows else None
        if key is None:
            self.selection.clear()
            return
        self.owner.activate(self)
        layer = self.bind_layer()
        # A manual row selection can display the same strict crop as the button.
        if self._show_clip is not None and (layer is None or not self.selection.is_visible()):
            self._show_clip()
            self.bind_layer()
        self.selection.highlight(key)

    def select_key(self, key):
        if key is None:
            return False
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.UserRole) == key:
                self.timer.stop()
                self.owner.activate(self)
                with QSignalBlocker(self.table):
                    self.table.selectRow(row)
                    self.table.scrollToItem(item)
                if self.display_table is not self.table:
                    self.display_table.select_key(key)
                self.owner.dialog.body_scroll.ensureWidgetVisible(self.display_table, 0, 0)
                self.selection.highlight(key)
                return True
        return False

    def clear(self):
        self.timer.stop()
        self.selection.set_layer(None)

    def dispose(self):
        self.timer.stop()
        self.table.itemSelectionChanged.disconnect(self._queue_selection)
        self.table.itemClicked.disconnect(self._queue_selection)
        self.selection.dispose()


class BasinVectorTableLink(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        canvas = dialog.iface.mapCanvas()
        self.canvas = canvas if isinstance(canvas, QgsMapCanvas) else None
        self._viewport = self.canvas.viewport() if self.canvas is not None else None
        self._links = []
        self._preferred = self._press = None
        self._soil_preferred = False
        dialog.installEventFilter(self)
        if self._viewport is not None:
            self._viewport.installEventFilter(self)

    def register(self, table, layer, key_for_feature, show_clip):
        link = _LinkedTable(self, table, layer, key_for_feature, show_clip)
        self._links.append(link)
        return link

    def is_available(self):
        return (self.canvas is not None and not sip.isdeleted(self.canvas)
                and not self.dialog._disposed and self.dialog.isVisible()
                and self.dialog.basin_hydrology_widget.p0_group.isVisible())

    def _map_owner(self):
        owner_ref = _OWNERS.get(self.canvas)
        owner = owner_ref() if owner_ref is not None else None
        return owner if owner is not None and not sip.isdeleted(owner) else None

    def _take_focus(self):
        if not self.is_available():
            return
        previous = self._map_owner()
        if previous is not self:
            if previous is not None:
                previous.clear()
            _OWNERS[self.canvas] = ref(self)

    def activate(self, link):
        self._take_focus()
        self._preferred, self._soil_preferred = link, False
        for other in self._links:
            if other is not link:
                other.timer.stop()
                other.selection.clear()
        self.dialog._soil_basin_controller._clear_map_selection()

    def prefer_soil(self):
        self._take_focus()
        self.clear()
        self._soil_preferred = True

    def _target(self):
        if not self.is_available():
            return None
        owner = self._map_owner()
        if owner is not None and owner is not self and owner.is_available():
            return None
        visible = {}
        for link in self._links:
            if link.display_table.isVisible() and link.bind_layer() is not None and link.selection.is_visible():
                visible[link.selection.layer.id()] = link
        if not visible:
            return None
        current = self.canvas.currentLayer()
        if current is not None and current in self.canvas.layers():
            if current.customProperty('HidroCAUMAX/hydrology_clipped') in ('po','po500','po_internal'):
                return None
            if current.id() in visible:
                return visible[current.id()]
            if (current.customProperty(SOIL_CROP_PROPERTY) == 'groups'
                    or current.customProperty(SERVICE_PROPERTY) == HYSOGS_SERVICE.service_id):
                return None
        if self._soil_preferred:
            return None
        if self._preferred in visible.values():
            return self._preferred
        return next((visible[layer.id()] for layer in self.canvas.layers() if layer.id() in visible), None)

    def has_map_target(self):
        return self._target() is not None

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.dialog:
            if kind == QEvent.WindowActivate:
                self._take_focus()
            elif kind == QEvent.Hide:
                self.clear()
            return False
        if watched is not self._viewport or kind not in _POINTER_EVENTS or not self.is_available():
            return False
        tool = self.canvas.mapTool()
        if (tool is not None and not isinstance(tool, QgsMapToolPan)) or kind == QEvent.MouseButtonDblClick:
            self._press = None
        elif kind == QEvent.MouseButtonPress:
            self._press = (event.pos() if event.button() == Qt.LeftButton
                           and event.modifiers() == Qt.NoModifier else None)
        elif kind == QEvent.MouseMove and self._press is not None:
            if (event.pos() - self._press).manhattanLength() > 4:
                self._press = None
        elif kind == QEvent.MouseButtonRelease:
            press, self._press = self._press, None
            if (press is not None and event.button() == Qt.LeftButton
                    and event.modifiers() == Qt.NoModifier
                    and (event.pos() - press).manhattanLength() <= 4):
                link = self._target()
                if link is not None:
                    point = self.canvas.getCoordinateTransform().toMapCoordinates(event.pos().x(), event.pos().y())
                    link.select_key(link.selection.key_at(point))
        return False

    def clear(self):
        self._preferred = self._press = None
        self._soil_preferred = False
        for link in self._links:
            link.timer.stop()
            link.selection.clear()

    def dispose(self):
        self.clear()
        for link in self._links:
            link.dispose()
        self._links.clear()
        self.dialog.removeEventFilter(self)
        if self._viewport is not None and not sip.isdeleted(self._viewport):
            self._viewport.removeEventFilter(self)
        if self._map_owner() is self:
            _OWNERS.pop(self.canvas, None)
