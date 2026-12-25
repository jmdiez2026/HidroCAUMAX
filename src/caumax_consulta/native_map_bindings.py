"""Translate native CAUMAX map points without changing the displayed projection."""

import sys

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject
from qgis.PyQt.QtWidgets import QApplication, QDialog, QMenu, QToolBar
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                       QgsExpression, QgsPointXY, QgsProject)

from .command_crs import WORKING_CRS
from .map_canvas import preserve_view


_DIALOGS = {'MaxFlowDialog', 'InterpolatedMaxFlowDialog', 'RationalMethodDialog'}


def _disconnect(bindings):
    for signal, slot, original, owner in bindings:
        if owner is not None and sip.isdeleted(owner):
            continue
        try:
            signal.disconnect(slot)
            if original is not None:
                signal.connect(original)
        except (RuntimeError, TypeError):
            pass  # QGIS may already have destroyed the native sender.


def _connect(bindings, signal, slot, original=None, owner=None):
    if original is not None:
        try:
            signal.disconnect(original)
        except (RuntimeError, TypeError):
            return  # Keep unknown or already replaced CAUMAX slots intact.
    try:
        signal.connect(slot)
    except (RuntimeError, TypeError):
        if original is not None:
            signal.connect(original)
        return
    bindings.append((signal, slot, original, owner))


class NativeMapBindings(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self._app = None
        self._actions = []
        self._dialogs = {}
        self._loader = None
        self._loader_slots = []
        self._crs = QgsCoordinateReferenceSystem(WORKING_CRS)

    def bind(self, signal, callback):
        _connect(self._actions, signal, lambda *_: callback())

    def start(self):
        if self._app is not None:
            return
        self._app = QApplication.instance()
        if self._app is not None:
            self._app.installEventFilter(self)
            for widget in self._app.topLevelWidgets():
                if isinstance(widget, QDialog) and widget.isVisible():
                    self._bind_dialog(widget)
        self._watch_loader()

    def stop(self):
        if self._app is not None:
            self._app.removeEventFilter(self)
            self._app = None
        _disconnect(self._actions)
        self._actions.clear()
        for key in tuple(self._dialogs):
            self._close_dialog(key)
        self._disconnect_loader()

    def _disconnect_loader(self):
        if self._loader is not None and not sip.isdeleted(self._loader):
            _disconnect(self._loader_slots)
        self._loader_slots.clear()
        self._loader = None

    def _watch_loader(self, widget=None):
        from qgis.utils import plugins

        native = plugins.get('caumax')
        action = getattr(native, 'actionLoadProject', None)
        if widget is not None and widget is not getattr(native, 'toolbar', None):
            if not isinstance(widget, QMenu) or action not in widget.actions():
                return
        if action is self._loader:
            return
        self._disconnect_loader()
        load = getattr(native, 'loadProject', None)
        if action is None or sip.isdeleted(action) or not callable(load):
            return

        def load_layers(*_):
            with preserve_view(self.iface):
                load()

        self._loader = action
        _connect(self._loader_slots, action.triggered, load_layers, load, action)

    def _transform(self, source, target):
        return QgsCoordinateTransform(source, target, QgsProject.instance())

    def _pick(self, dialog, point, button, original):
        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        if not canvas_crs.isValid():
            return
        try:
            native_point = self._transform(canvas_crs, self._crs).transform(point)
        except QgsCsException:
            return
        try:
            original(native_point, button)
        finally:
            marker = getattr(dialog, 'marker', None)
            if marker is not None:
                marker.setCenter(point)

    def _project_markers(self, dialog):
        canvas_crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        if canvas_crs == self._crs:
            return
        transform = self._transform(self._crs, canvas_crs)
        marker = getattr(dialog, 'outletMarker', None) or getattr(dialog, 'marker', None)
        calculator = getattr(dialog, 'basinCalc', None)
        distant = getattr(dialog, 'maxDistanceMarker', None)
        try:
            if marker is not None:
                point = QgsPointXY(float(dialog.txtX.text()), float(dialog.txtY.text()))
                marker.setCenter(transform.transform(point))
            if distant is not None and getattr(calculator, 'xMaxDistance', None) is not None:
                point = QgsPointXY(calculator.xMaxDistance, calculator.yMaxDistance)
                distant.setCenter(transform.transform(point))
        except (AttributeError, RuntimeError, TypeError, ValueError, QgsCsException):
            pass

    def _zoom_to_river(self, dialog, module):
        layer = module.getLayer(module.RIVERS)
        if layer is None or not layer.isValid():
            return
        expression = QgsExpression.createFieldEqualityExpression(
            module.RIVER_NAME_FIELD, dialog.comboRiverName.currentText())
        layer.selectByExpression(expression)
        if not layer.selectedFeatureCount():
            return
        canvas = self.iface.mapCanvas()
        transform = self._transform(layer.crs(), canvas.mapSettings().destinationCrs())
        try:
            canvas.setExtent(transform.transformBoundingBox(layer.boundingBoxOfSelected()))
            canvas.refresh()
        except QgsCsException:
            pass

    def _bind_dialog(self, dialog):
        key = id(dialog)
        native = next((cls for cls in type(dialog).__mro__
                       if cls.__name__ in _DIALOGS and cls.__module__.startswith('caumax.')), None)
        if native is None or key in self._dialogs:
            return
        bindings = self._dialogs[key] = []
        _connect(bindings, dialog.finished, lambda *_: self._close_dialog(key), owner=dialog)
        _connect(bindings, dialog.destroyed, lambda *_: self._close_dialog(key), owner=dialog)
        # The rational bridge already converts the native pick after CAUMAX
        # writes the raw coordinates into the form.
        if native.__name__ != 'RationalMethodDialog':
            original = getattr(dialog, 'updatePoint', None)
            tool = getattr(dialog, 'tool', None)
            signal = getattr(tool, 'canvasClicked', None)
            if callable(original) and signal is not None:
                _connect(bindings, signal, lambda point, button: self._pick(dialog, point, button, original),
                         original, tool)
        for name in ('btnCalculate', 'btnCalculateParameters'):
            button = getattr(dialog, name, None)
            if button is not None:
                _connect(bindings, button.clicked, lambda *_: self._project_markers(dialog), owner=button)
        module = sys.modules.get(native.__module__)
        zoom = getattr(dialog, 'btnZoomToRiverName', None)
        original_zoom = getattr(dialog, 'zoomToRiverName', None)
        if zoom is not None and callable(original_zoom) and hasattr(module, 'getLayer'):
            _connect(bindings, zoom.clicked, lambda *_: self._zoom_to_river(dialog, module), original_zoom, zoom)

    def _close_dialog(self, key):
        _disconnect(self._dialogs.pop(key, ()))

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Show, QEvent.ActionAdded):
            if isinstance(watched, (QToolBar, QMenu)):
                self._watch_loader(watched)
            elif event.type() == QEvent.Show and isinstance(watched, QDialog):
                self._bind_dialog(watched)
        return False
