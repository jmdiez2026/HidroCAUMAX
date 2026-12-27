"""A single cell or feature tip for the QGIS map canvas."""
from html import escape
import math
import textwrap

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QToolTip
from qgis.core import (QgsCoordinateTransform, QgsCsException, QgsProject,
                       QgsRasterLayer, QgsVectorLayer)
from qgis.gui import QgsMapCanvas

from .layer_hover_raster import raster_lines
from .layer_hover_vector import vector_lines


SUPPRESS_LAYER_HOVER = 'HidroCAUMAXSuppressLayerHover'


def _study_layer(layer, node):
    """Recognise generated and reference layers even after a user renames them."""
    if layer.name().casefold().startswith('hidrocaumax'):
        return True
    if any(key.casefold().startswith('hidrocaumax/') for key in layer.customPropertyKeys()):
        return True
    parent = node.parent()
    while parent is not None:
        name = parent.name().casefold()
        if name.startswith('hidrocaumax') or name in ('caumax_capas', 'capas_caumax'):
            return True
        parent = parent.parent()
    return False


def _format(name, lines):
    # Attribute values and layer names are plain text. Escape before Qt renders
    # the small amount of HTML used for the title and line breaks.
    title = name.removeprefix('HidroCAUMAX · ').strip()
    parts = ['<b>' + escape(textwrap.shorten(title, width=58, placeholder='…')) + '</b>']
    for line in lines:
        parts.extend(escape(s) for s in textwrap.wrap(str(line), width=58, max_lines=2, placeholder='…'))
    return '<br>'.join(parts)


class LayerHover(QObject):
    def __init__(self, iface, dialogs, parent=None, *, free_basin=None):
        super().__init__(parent)
        self.iface = iface
        self.dialogs = dialogs
        self.free_basin = free_basin
        self.canvas = self.viewport = self._application = self._position = None
        self._clicks = None
        self._text = ''
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setSingleShot(True)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._show)

    def start(self):
        canvas = getattr(self.iface, 'mapCanvas', lambda: None)()
        if not isinstance(canvas, QgsMapCanvas) or self.canvas is canvas:
            return
        self.stop()
        self.canvas, self.viewport = canvas, canvas.viewport()
        # Escape may belong to the canvas or a linked dialog. Observe the app
        # without consuming the keystroke or touching anyone else's tooltip.
        self._application = QApplication.instance()
        self._application.installEventFilter(self)
        if self.free_basin is not None:
            from .hypsometry_map import ChartMapClicks
            self._clicks = ChartMapClicks.bind_terrain_reader(canvas, self)
        for signal in self._signals():
            signal.connect(self._clear)

    def _signals(self):
        return (self.canvas.extentsChanged, self.canvas.layersChanged,
                self.canvas.destinationCrsChanged, self.canvas.mapToolSet,
                self.canvas.currentLayerChanged)

    def stop(self):
        self._clear()
        if self._clicks is not None and not sip.isdeleted(self._clicks):
            self._clicks.unbind_terrain_reader(self)
        self._clicks = None
        if self._application is not None and not sip.isdeleted(self._application):
            self._application.removeEventFilter(self)
        if self.canvas is not None and not sip.isdeleted(self.canvas):
            for signal in self._signals():
                try:
                    signal.disconnect(self._clear)
                except (RuntimeError, TypeError):
                    pass
        self.canvas = self.viewport = self._application = None

    def _clear(self, *_):
        self.timer.stop()
        self._position = None
        if self._text and QToolTip.text() == self._text:
            QToolTip.hideText()
        self._text = ''

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.KeyPress, QEvent.ShortcutOverride) and event.key() == Qt.Key_Escape:
            self._clear()
        if watched is not self.viewport:
            return False
        if kind == QEvent.MouseMove:
            if event.buttons() != Qt.NoButton or self._linked_tool_active():
                self._clear()
            elif event.pos() != self._position:
                self._clear()
                self._position = QPoint(event.pos())
                self.timer.start()
        elif kind in (QEvent.Leave, QEvent.Hide, QEvent.MouseButtonPress, QEvent.Wheel,
                      QEvent.MouseButtonDblClick, QEvent.WindowDeactivate, QEvent.KeyPress):
            self._clear()
        elif kind == QEvent.ToolTip and self._text and QToolTip.text() == self._text:
            return True
        return False

    def _linked_tool_active(self):
        tool = self.canvas.mapTool()
        return tool is not None and bool(tool.property(SUPPRESS_LAYER_HOVER))

    def _visible_terrain(self, settings):
        dialog = self.free_basin() if self.free_basin is not None else None
        if dialog is None:
            return None, []
        ids = dialog.terrain_raster_panel.checked_layer_ids()
        if not ids:
            return dialog, []
        root = QgsProject.instance().layerTreeRoot()
        layers = []
        for layer in settings.layers(True):
            if (not isinstance(layer, QgsRasterLayer) or sip.isdeleted(layer)
                    or layer.id() not in ids or not layer.isValid()):
                continue
            node, renderer = root.findLayer(layer.id()), layer.renderer()
            if (node is not None and node.isVisible() and renderer is not None and renderer.opacity() > 0
                    and layer.isInScaleRange(settings.scale())):
                layers.append(layer)
        return dialog, layers

    def has_visible_terrain(self):
        if self.canvas is None or self._linked_tool_active():
            return False
        return bool(self._visible_terrain(self.canvas.mapSettings())[1])

    def read_terrain_cell(self, pos):
        dialog, layers = self._visible_terrain(self.canvas.mapSettings())
        if not layers:
            return
        # A map click in a terrain product leaves the charts free to be
        # picked directly while removing any older selection overlays.
        if dialog.hypsometry_widget.selection_state()['selected_index'] is not None:
            dialog.hypsometry_widget.clear_selection()
        if dialog.course_terrain_widget.selected is not None:
            dialog.course_terrain_widget.clear_selection()
        self._clear()
        self._position = QPoint(pos)
        self._show()

    def _po_state(self, layer):
        if layer.customProperty('HidroCAUMAX/hydrology_clipped') != 'po_internal':
            return None
        for dialog in self.dialogs():
            if (not sip.isdeleted(dialog) and not dialog._disposed and not dialog._delineation_cleared
                    and not dialog._surface_pending and not dialog._resolution_pending
                    and dialog._active_clip_layer('po_internal') == layer):
                return dialog.basin_hydrology_widget.snapshot()
        return None

    def _read(self, layer, settings):
        node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
        if (node is None or not node.isVisible() or not layer.isValid()
                or not layer.isInScaleRange(settings.scale()) or not _study_layer(layer, node)):
            return []
        raster = isinstance(layer, QgsRasterLayer)
        if raster:
            if (layer.providerType() == 'wms' or layer.renderer() is None
                    or layer.renderer().opacity() <= 0):
                return []
        elif not isinstance(layer, QgsVectorLayer) or layer.opacity() <= 0:
            return []
        screen = settings.mapToPixel()
        transform = QgsCoordinateTransform(settings.destinationCrs(), layer.crs(), QgsProject.instance())
        x, y = self._position.x(), self._position.y()
        point = transform.transform(screen.toMapCoordinates(x, y))
        if raster:
            return raster_lines(layer, point, state=self._po_state(layer))
        tolerance = max(point.distance(transform.transform(screen.toMapCoordinates(x+dx, y+dy)))
                        for dx, dy in ((4, 0), (0, 4)))
        if not math.isfinite(tolerance):
            return []
        return vector_lines(layer, point, tolerance, map_settings=settings,
                            active=layer == self.canvas.currentLayer())

    def _show(self):
        if (self._position is None or self.viewport is None or sip.isdeleted(self.viewport)
                or not self.viewport.isVisible() or not self.viewport.rect().contains(self._position)
                or self._linked_tool_active()):
            return
        settings = self.canvas.mapSettings()
        _, terrain = self._visible_terrain(settings)
        if terrain:
            text = '<br><br>'.join(self._layer_tips(terrain, settings))
        else:
            layers = settings.layers(True)
            active = self.canvas.currentLayer()
            # Outside the terrain controls, the current visible layer still
            # takes priority over the first hit in the remaining stack.
            if active is not None and active in layers:
                layers.remove(active)
                layers.insert(0, active)
            text = next(self._layer_tips(layers, settings), '')
        if text:
            self._text = text
            QToolTip.showText(self.viewport.mapToGlobal(self._position), text, self.viewport)

    def _layer_tips(self, layers, settings):
        for layer in layers:
            try:
                lines = self._read(layer, settings)
                if lines:
                    yield _format(layer.name(), lines)
            except (AttributeError, ArithmeticError, KeyError, IndexError, OSError, QgsCsException,
                    RuntimeError, TypeError, ValueError):
                # Sources can be removed between a mouse move and the timer.
                continue
