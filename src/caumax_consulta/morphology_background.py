"""Asynchronous figure-only imagery for the morphology map."""

from dataclasses import dataclass
from datetime import date as calendar_date
from math import ceil, isfinite, log2
from weakref import WeakMethod, ref

import numpy as np
from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QImage
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsMapRendererParallelJob, QgsMapSettings, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsTask)

from .command_crs import WORKING_CRS
from .free_basin_project_map import google_basemap
from .map_services import GOOGLE_SERVICE, build_xyz_uri
from .outlet_sentinel import (SENTINEL_ATTRIBUTION, SENTINEL_LABEL, SentinelWindow, _MAX_VIEW_SPAN,
                              _NATIVE_RESOLUTION, _VIEW_PIXELS, discard_image, load_sentinel_background)
from .satellite_output import _preview


BACKGROUND_OPTIONS = (('Google Satellite', 'satellite'), ('Google Relief', 'google_relief'),
                      (SENTINEL_LABEL, 'sentinel'))
_TITLES = {key: title for title, key in BACKGROUND_OPTIONS}
_MAX_IMAGE_SIDE = 2048


@dataclass(frozen=True)
class BackgroundImage:
    image: QImage
    bounds: tuple
    key: str
    date: str | None
    attribution: str


def _bounds(rect):
    return rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum()


def _sentinel_window(extent, crs, size, context):
    working = QgsCoordinateReferenceSystem(WORKING_CRS)
    if crs != working:
        extent = QgsCoordinateTransform(crs, working, context).transformBoundingBox(extent)
    if extent.isEmpty() or not all(isfinite(value) for value in _bounds(extent)):
        raise ValueError('No se pudo transformar la zona de estudio para consultar Sentinel-2.')
    width, height = extent.width(), extent.height()
    if max(width, height) > _MAX_VIEW_SPAN:
        raise ValueError('Acércate a la zona de estudio para consultar Sentinel-2 en una vista de hasta 400 km de lado.')
    step = _NATIVE_RESOLUTION
    samples = max(width / min(_VIEW_PIXELS, size.width()), height / min(_VIEW_PIXELS, size.height()), step)
    step *= 2 ** ceil(log2(samples / step))
    return SentinelWindow(_bounds(extent), step)


def sentinel_catalogue_window(bounds, crs_wkt, size):
    """Use exactly the visible footprint when looking for acquisition dates."""
    crs = QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
    if not crs.isValid():
        raise ValueError('El fondo necesita un SRC válido.')
    size = QSize(*size)
    if size.isEmpty():
        raise ValueError('La vista de Sentinel-2 no tiene un tamaño válido.')
    try:
        return _sentinel_window(QgsRectangle(*bounds), crs, size,
                                QgsProject.instance().transformContext())
    except QgsCsException as error:
        raise ValueError('No se pudo transformar la vista para consultar Sentinel-2.') from error


def _warp_image(path, bounds, crs_wkt, size):
    raster = gdal.Warp('', str(path), format='MEM', dstSRS=crs_wkt, outputBounds=bounds,
                       width=size.width(), height=size.height(), resampleAlg='bilinear',
                       srcAlpha=True, dstAlpha=True)
    if raster is None or raster.RasterCount != 4:
        raise ValueError('No se pudo proyectar la imagen Sentinel-2 sobre la zona de estudio.')
    pixels = raster.ReadAsArray()
    if pixels is None or not pixels[3].any():
        raise ValueError('No hay píxeles Sentinel-2 válidos en la zona de estudio.')
    return _preview(pixels, ())


class _SentinelImageTask(QgsTask):
    def __init__(self, day, window, bounds, crs_wkt, size, callback, *, scene=None):
        super().__init__('HidroCAUMAX · Morfología · Sentinel-2 · ' + day, QgsTask.CanCancel)
        self.day, self.window, self.bounds = day, window, bounds
        self.crs_wkt, self.size = crs_wkt, size
        self.scene = scene
        self.callback = WeakMethod(callback)
        self.image = None
        self.error = ''

    def run(self):
        path = None
        try:
            path = load_sentinel_background(self.day, self.window, self.isCanceled, self.setProgress,
                                            scene=self.scene)
            if self.isCanceled():
                return False
            self.image = _warp_image(path, self.bounds, self.crs_wkt, self.size)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except (OSError, RuntimeError, TypeError, ValueError, MemoryError, KeyError) as error:
            self.error = str(error)
            return False
        finally:
            discard_image(path)

    def finished(self, success):
        callback = self.callback()
        if callback is not None and not sip.isdeleted(callback.__self__):
            callback(self, success)


class BackgroundLoader(QObject):
    """Render a georeferenced image without adding layers to the QGIS project."""

    ready = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._job = self._task = None
        self._layers = {}

    def cancel(self):
        if self._job is not None:
            job, self._job = self._job, None
            job.cancelWithoutBlocking()
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()

    def request(self, key, bounds, crs_wkt, size, *, date=None, scene=None):
        self.cancel()
        try:
            if key not in _TITLES:
                raise ValueError('Fondo cartográfico no disponible.')
            size = QSize(size) if isinstance(size, QSize) else QSize(*size)
            if size.isEmpty():
                raise ValueError('El fondo necesita un tamaño de imagen válido.')
            if max(size.width(), size.height()) > _MAX_IMAGE_SIDE:
                size.scale(_MAX_IMAGE_SIDE, _MAX_IMAGE_SIDE, Qt.KeepAspectRatio)
                size = QSize(max(1, size.width()), max(1, size.height()))
            bounds = tuple(bounds)
            extent = QgsRectangle(*bounds)
            if extent.isEmpty() or not all(isfinite(value) for value in bounds) or _bounds(extent) != bounds:
                raise ValueError('El fondo necesita una extensión válida.')
            crs = QgsCoordinateReferenceSystem.fromWkt(crs_wkt)
            if not crs.isValid():
                raise ValueError('El fondo necesita un SRC válido.')
            context = QgsProject.instance().transformContext()
            if key == 'sentinel':
                try:
                    day = calendar_date.fromisoformat(str(date)).isoformat()
                except ValueError as error:
                    raise ValueError('Elige una fecha para el fondo Sentinel-2.') from error
                window = _sentinel_window(extent, crs, size, context).padded()
                self._task = _SentinelImageTask(day, window, bounds, crs_wkt, size,
                                                self._sentinel_finished, scene=scene)
                if not QgsApplication.taskManager().addTask(self._task):
                    self._task = None
                    raise RuntimeError('No se pudo iniciar la consulta de Sentinel-2.')
            else:
                self._start_google(key, extent, crs, size, context)
        except (ValueError, RuntimeError, TypeError, QgsCsException) as error:
            self.failed.emit(str(error))

    def _start_google(self, key, extent, crs, size, context):
        layer = self._layers.get(key)
        if layer is None:
            if key == 'satellite':
                layer = QgsRasterLayer(build_xyz_uri(GOOGLE_SERVICE), GOOGLE_SERVICE.title, 'wms')
                layer.setAttribution(GOOGLE_SERVICE.attribution)
                layer.setAttributionUrl(GOOGLE_SERVICE.attribution_url)
            else:
                layer = google_basemap(_TITLES[key], 'p')
            self._layers[key] = layer
        if not layer.isValid():
            del self._layers[key]
            raise ValueError(f'{_TITLES[key]} no disponible.')
        settings = QgsMapSettings()
        settings.setLayers([layer])
        settings.setDestinationCrs(crs)
        settings.setTransformContext(context)
        settings.setBackgroundColor(QColor(Qt.transparent))
        settings.setOutputSize(size)
        settings.setExtent(extent)
        bounds = _bounds(settings.visibleExtent())
        job = self._job = QgsMapRendererParallelJob(settings)
        owner = ref(self)

        def finish():
            try:
                loader = owner()
                if loader is not None and not sip.isdeleted(loader) and loader._job is job:
                    loader._job = None
                    loader._google_finished(job.renderedImage(), bounds, key, layer.attribution())
            finally:
                job.deleteLater()

        job.finished.connect(finish)
        job.start()

    def _google_finished(self, image, bounds, key, attribution):
        if not image.isNull():
            rgba = image.convertToFormat(QImage.Format_RGBA8888)
            buffer = rgba.constBits()
            buffer.setsize(rgba.sizeInBytes())
            pixels = np.frombuffer(buffer, dtype=np.uint8).reshape(rgba.height(), rgba.bytesPerLine())
            if pixels[:, 3:rgba.width() * 4:4].any():
                self.ready.emit(BackgroundImage(image, bounds, key, None, attribution))
                return
        self.failed.emit(f'Sin imagen de {_TITLES[key]}. Revisa la conexión o el zoom.')

    def _sentinel_finished(self, task, success):
        if self._task is not task:
            return
        self._task = None
        if success:
            self.ready.emit(BackgroundImage(task.image, task.bounds, 'sentinel', task.day, SENTINEL_ATTRIBUTION))
        elif not task.isCanceled():
            self.failed.emit(task.error or 'No se pudo cargar la imagen Sentinel-2.')
