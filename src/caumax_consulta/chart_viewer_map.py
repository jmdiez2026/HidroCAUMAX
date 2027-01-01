"""Use the QGIS canvas as an input for the viewer's linked basin chart."""

from osgeo import gdal
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QPoint, QTimer

from .hypsometry_map import ChartMapClicks


class ChartViewerMap(QObject):
    def __init__(self, viewer):
        super().__init__(viewer)
        self.viewer = viewer
        self.canvas = None
        self._position = self._hover_mode = None
        self._dem_path = self._dem = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(20)
        self._timer.timeout.connect(self._preview)

    def bind(self):
        canvas = self.viewer.basin.iface.mapCanvas()
        if canvas is None or sip.isdeleted(canvas):
            return False
        self.canvas = canvas
        ChartMapClicks.bind_viewer(canvas, self)
        return True

    @property
    def mode(self):
        return self.viewer.qgis_chart_mode if self.viewer.isVisible() else None

    @property
    def active(self):
        viewer = self.viewer
        return bool(self.mode and viewer.pick.isChecked() and viewer.data is not None
                    and viewer.analysis is viewer.basin.analysis)

    def pause(self):
        self.viewer.pick.setChecked(False)
        self.viewer.pick_qgis(False)

    def preview(self, pos):
        self._position = pos
        if not self._timer.isActive():
            self._timer.start()

    def _preview(self):
        if self.active:
            self._select(self._position, pin=False)
        else:
            self.clear_hover()

    def pin(self, pos):
        if self.active:
            self._select(pos, pin=True)

    def clear_hover(self):
        self._timer.stop()
        mode, self._hover_mode = self._hover_mode, None
        self._position = None
        if mode is not None:
            self._apply(mode, None, pin=False)

    def release(self):
        self.clear_hover()
        self._dem_path = self._dem = None

    def _select(self, pos, *, pin):
        if self.canvas is None or sip.isdeleted(self.canvas):
            self.clear_hover()
            return
        viewer = self.viewer
        mode = self.mode
        native = QgsCoordinateReferenceSystem.fromWkt(viewer.analysis.crs_wkt)
        canvas_crs = self.canvas.mapSettings().destinationCrs()
        operation = QgsCoordinateTransform(canvas_crs, native, QgsProject.instance())
        transform = self.canvas.getCoordinateTransform()
        tolerance = 0.
        try:
            point = operation.transform(transform.toMapCoordinates(pos.x(), pos.y()))
            if mode not in ('Altitud', 'Hipsometría'):
                nearby = pos + QPoint(7, 0)
                edge = operation.transform(transform.toMapCoordinates(nearby.x(), nearby.y()))
                tolerance = point.distance(edge)
        except (RuntimeError, QgsCsException):
            self.clear_hover()
            return
        if pin:
            self.clear_hover()
        else:
            self._hover_mode = mode
        self._apply(mode, (point.x(), point.y()), pin=pin, tolerance=tolerance)

    def _apply(self, mode, point, *, pin, tolerance=0.):
        viewer = self.viewer
        if mode not in ('Altitud', 'Hipsometría'):
            if viewer.course_profile is not None:
                viewer.course_profile.set_linked_qgis_location(point, tolerance, pin=pin)
            return
        source = viewer.basin.hypsometry_widget
        elevation = source.qgis_elevation_at(point, dataset=self._dataset()) if point is not None else None
        if elevation is not None and pin:
            viewer.threshold_filter.check.setChecked(False)
        if mode == 'Altitud':
            source.set_qgis_altitude(elevation, pin=pin)
        else:
            source.set_qgis_hypsometry(elevation, pin=pin, point=point)

    def _dataset(self):
        path = self.viewer.basin.query.dem_path
        if path != self._dem_path:
            self._dem_path, self._dem = path, None
            if path:
                try:
                    self._dem = gdal.Open(str(path).split('|', 1)[0], gdal.GA_ReadOnly)
                except (RuntimeError, OSError):
                    pass
        return self._dem
