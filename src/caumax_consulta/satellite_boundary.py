"""Resolve the current watershed before opening the imagery dialog."""
from dataclasses import dataclass
from math import isclose

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject

from .boundary_layers import BoundaryLayers
from .caumax_bridge import _effective_raster_paths
from .closure_layers import CLOSURE_ROLE
from .rational_manual_dialog import POINT_OWNER, _ManualPointTool
from .satellite_area import boundaries, freeze_area
from .watershed import BasinTask, _geometry


@dataclass(frozen=True)
class Outlet:
    x: float
    y: float
    crs: QgsCoordinateReferenceSystem


class _OutletTool(_ManualPointTool):
    cancelled = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)


def _loaded_boundary(iface):
    """Use the same ranking as the selector, skipping empty or broken outlines."""
    project = QgsProject.instance()
    active = getattr(iface, 'activeLayer', lambda: None)()
    for layer in boundaries(project, active):
        try:
            freeze_area(layer, 0, project)
        except (RuntimeError, ValueError):
            continue
        return layer
    return None


def _visible_bindings(bridge):
    bindings = getattr(bridge, '_bindings', None)
    if isinstance(bindings, dict):
        for binding in bindings.values():
            if not sip.isdeleted(binding.dialog) and binding.dialog.isVisible():
                yield binding


def _current_outlet(plugin):
    """Only live consultations and identifiable project markers are authoritative."""
    candidates = []
    for binding in _visible_bindings(plugin._rational_layers):
        mode = binding.manual_mode
        if mode and mode.active:
            panel = mode.panel
            if panel.point is not None:
                candidates.append(Outlet(panel.point.x(), panel.point.y(), panel.crs))
        else:
            try:
                query = plugin._rational_layers._context(binding)
            except (OSError, ValueError, RuntimeError):
                continue
            candidates.append(Outlet(query.x, query.y, query.crs))
    for binding in _visible_bindings(plugin._bridge):
        query = binding.query
        if query is not None:
            candidates.append(Outlet(query.x, query.y, query.crs))
    if not candidates:
        for node in QgsProject.instance().layerTreeRoot().findLayers():
            layer = node.layer()
            if not layer or not node.isVisible() or not layer.isValid():
                continue
            if layer.customProperty(CLOSURE_ROLE):
                fields = ('X_PICADO', 'Y_PICADO')
            elif layer.customProperty(POINT_OWNER):
                fields = ('X_UTM', 'Y_UTM')
            else:
                continue
            try:
                feature = next(layer.getFeatures())
                x, y = (float(feature[key]) for key in fields)
                candidates.append(Outlet(x, y, layer.crs()))
            except (StopIteration, KeyError, TypeError, ValueError, RuntimeError):
                continue
    if candidates and all(item == candidates[0] for item in candidates):
        return candidates[0]
    return None


class SatelliteBoundary(QObject):
    """One pending pick or delineation. Only the GUI thread handles QGIS layers."""

    def __init__(self, plugin):
        super().__init__(plugin)
        self.plugin = plugin
        self.iface = plugin.iface
        self._task = self._tool = self._previous = self._notice = None
        QgsProject.instance().cleared.connect(self.cancel)

    def start(self):
        if self._task is not None:
            return
        self._end_pick()
        layer = _loaded_boundary(self.iface)
        if layer is not None:
            self.plugin._show_satellite(layer.id())
            return
        # A pinned analysis may still hold the actual outline after its layer
        # was removed. Preserve its resolution and accepted closure.
        for dialog in reversed([*self.plugin._saved_dialogs, *self.plugin._dialogs.values()]):
            if sip.isdeleted(dialog) or not dialog.isVisible():
                continue
            analysis = getattr(dialog, 'analysis', None)
            if analysis is not None:
                self._publish(analysis, dialog.query)
                return
        outlet = _current_outlet(self.plugin)
        if outlet is not None:
            self._calculate(outlet)
        elif callable(getattr(self.iface, 'mapCanvas', None)):
            self._pick()
        else:
            self.plugin._show_satellite()

    def _warn(self, message):
        self.iface.messageBar().pushMessage('HidroCAUMAX · Satélite', message,
                                            level=Qgis.Warning, duration=12)

    def _pick(self):
        canvas = self.iface.mapCanvas()
        self._previous = canvas.mapTool()
        self._tool = tool = _OutletTool(canvas)
        tool.canvasClicked.connect(self._picked)
        tool.cancelled.connect(self._end_pick)
        tool.deactivated.connect(self._deactivated)
        canvas.setMapTool(tool)
        canvas.setFocus()
        bar = self.iface.messageBar()
        self._notice = bar.createMessage(
            'HidroCAUMAX · Satélite',
            'Marca el punto de cierre para delimitar la cuenca a 500 × 500 m. Esc para cancelar.')
        bar.pushWidget(self._notice, Qgis.Info, 0)

    def _deactivated(self):
        self._end_pick(restore=False)

    def _end_pick(self, *, restore=True):
        tool, previous = self._tool, self._previous
        self._tool = self._previous = None
        notice, self._notice = self._notice, None
        if notice is not None and not sip.isdeleted(notice):
            self.iface.messageBar().popWidget(notice)
        if tool is not None and not sip.isdeleted(tool):
            canvas = self.iface.mapCanvas()
            if restore and canvas.mapTool() is tool:
                if previous is not None and not sip.isdeleted(previous):
                    canvas.setMapTool(previous)
                else:
                    canvas.unsetMapTool(tool)
            tool.deleteLater()

    def _picked(self, point, button):
        crs = self.iface.mapCanvas().mapSettings().destinationCrs()
        self._end_pick()
        if button == Qt.LeftButton:
            self._calculate(Outlet(point.x(), point.y(), crs))

    def _calculate(self, outlet):
        from .project_calculation_settings import _native
        from .resolution_controller import _dem_point

        layers = _native()
        if layers is None:
            self._warn('Activa CAUMAX para utilizar el MDT y las direcciones originales de 500 × 500 m.')
            return
        try:
            dem, directions = _effective_raster_paths(layers, outlet.x, outlet.y, outlet.crs)
            point = _dem_point(dem, outlet.crs.toWkt(), outlet.x, outlet.y)
            task = BasinTask((directions, dem), point, self._completed)
            self._outlet = outlet
            self._task = task
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar la delimitación de la cuenca.')
        except (OSError, RuntimeError, ValueError) as error:
            self._task = None
            self._warn(str(error))

    def _completed(self, task, success):
        if task is not self._task:
            return
        self._task = None
        if task.isCanceled():
            return
        # A simultaneous IC-5.2/SNCZI calculation takes precedence, even at 2 m.
        layer = _loaded_boundary(self.iface)
        if layer is not None:
            self.plugin._show_satellite(layer.id())
        elif not success:
            self._warn(task.error or 'No se pudo delimitar la cuenca en este punto.')
        elif not all(isclose(size, 500., abs_tol=1e-6)
                     for size in (task.result.cell_width, task.result.cell_height)):
            self._warn('El MDT original de CAUMAX debe tener celdas de 500 × 500 m.')
        else:
            self._publish(task.result, self._outlet)

    def _publish(self, analysis, query):
        try:
            layer = BoundaryLayers().update(analysis, query, _geometry(analysis))['original']
            self.plugin._show_satellite(layer.id())
        except (OSError, RuntimeError, ValueError) as error:
            self._warn('No se pudo cargar la divisoria. ' + str(error))

    def cancel(self):
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self._end_pick()
