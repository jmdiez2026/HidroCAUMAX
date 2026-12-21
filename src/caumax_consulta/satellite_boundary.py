"""Delineate a new watershed only on an explicit request from the imagery dialog."""
from dataclasses import dataclass
from math import isclose

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject

from .boundary_layers import BoundaryLayers
from .caumax_bridge import _effective_raster_paths
from .rational_manual_dialog import _ManualPointTool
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


class SatelliteBoundary(QObject):
    """One pending pick or delineation. Only the GUI thread handles QGIS layers."""

    def __init__(self, plugin):
        super().__init__(plugin)
        self.plugin = plugin
        self.iface = plugin.iface
        self._task = self._tool = self._previous = self._notice = None
        QgsProject.instance().cleared.connect(self.cancel)

    def _warn(self, message):
        self.iface.messageBar().pushMessage('HidroCAUMAX · Satélite', message,
                                            level=Qgis.Warning, duration=12)

    def start(self):
        if self._task is not None or self._tool is not None:
            return
        if not callable(getattr(self.iface, 'mapCanvas', None)):
            self._warn('No hay un mapa disponible para seleccionar el punto.')
            return
        canvas = self.iface.mapCanvas()
        self._previous = canvas.mapTool()
        self._tool = tool = _OutletTool(canvas)
        tool.canvasClicked.connect(self._picked)
        tool.cancelled.connect(self._end_pick)
        tool.deactivated.connect(self._deactivated)
        canvas.setMapTool(tool)
        self.plugin._satellite.showMinimized()
        canvas.setFocus()
        bar = self.iface.messageBar()
        self._notice = bar.createMessage(
            'HidroCAUMAX · Satélite',
            'Marca el punto de cierre de la cuenca en el mapa. Pulsa Esc para cancelar.')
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
            dialog = self.plugin._satellite
            if (dialog is not None and not sip.isdeleted(dialog) and not dialog._disposed
                    and dialog.isVisible() and dialog.isMinimized()):
                self.plugin._show_satellite()

    def _picked(self, point, button):
        if self._tool is None or self.sender() is not self._tool:
            return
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
        if not success:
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
