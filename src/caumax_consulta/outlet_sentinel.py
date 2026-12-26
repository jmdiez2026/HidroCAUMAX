"""A dated Sentinel-2 RGB backdrop for the QGIS outlet picker."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import math
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
from osgeo import osr
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsTask)

from . import satellite_sentinel
from .command_crs import WORKING_CRS
from .satellite_output import _write


SENTINEL_KEY = 'sentinel2'
SENTINEL_LABEL = 'Sentinel-2 · Color verdadero'
SENTINEL_ATTRIBUTION = 'Copernicus Sentinel-2 L2A · Earth Search / AWS'
SENTINEL_DATE_PROPERTY = 'HidroCAUMAX/outlet_sentinel_date'
SENTINEL_FIRST_DAY = date(2015, 6, 23)
SENTINEL_SEARCH_DAYS = 15
SENTINEL_MAX_SEARCH_DAYS = 90
_MAX_VIEW_SPAN = 400_000
_VIEW_PIXELS = 1200
_NATIVE_RESOLUTION = 10


@dataclass(frozen=True)
class SentinelWindow:
    bounds: tuple
    resolution: int

    def covers(self, view):
        left, bottom, right, top = self.bounds
        west, south, east, north = view.bounds
        return (self.resolution <= view.resolution
                and left <= west < east <= right and bottom <= south < north <= top)

    def padded(self):
        left, bottom, right, top = self.bounds
        x_margin, y_margin = (right - left) / 8, (top - bottom) / 8
        step = self.resolution
        return SentinelWindow((step * math.floor((left - x_margin) / step),
                               step * math.floor((bottom - y_margin) / step),
                               step * math.ceil((right + x_margin) / step),
                               step * math.ceil((top + y_margin) / step)), step)


def visible_window(canvas, project):
    """Freeze the visible area and transfer only metric numbers to the worker."""
    settings = canvas.mapSettings()
    crs = settings.destinationCrs()
    if not crs.isValid():
        raise ValueError('El mapa necesita un SRC válido para consultar Sentinel-2.')
    extent = settings.visibleExtent()
    working = QgsCoordinateReferenceSystem(WORKING_CRS)
    if crs != working:
        try:
            extent = QgsCoordinateTransform(crs, working, project).transformBoundingBox(extent)
        except QgsCsException as error:
            raise ValueError('No se pudo transformar la vista del mapa para Sentinel-2.') from error
    bounds = (extent.xMinimum(), extent.yMinimum(), extent.xMaximum(), extent.yMaximum())
    if not all(map(math.isfinite, bounds)) or extent.isEmpty():
        raise ValueError('El mapa necesita una extensión visible para consultar Sentinel-2.')
    width, height = extent.width(), extent.height()
    if max(width, height) > _MAX_VIEW_SPAN:
        raise ValueError('Acércate a la zona de estudio para consultar Sentinel-2 en una vista de hasta 400 km de lado.')
    size = settings.outputSize()
    screen_width = min(_VIEW_PIXELS, max(1, size.width()))
    screen_height = min(_VIEW_PIXELS, max(1, size.height()))
    raw_step = max(width / screen_width, height / screen_height, _NATIVE_RESOLUTION)
    # Discrete levels avoid reloading on a tiny zoom change.
    step = _NATIVE_RESOLUTION * 2 ** math.ceil(math.log2(raw_step / _NATIVE_RESOLUTION))
    return SentinelWindow(bounds, step)


def _grid_and_bounds(window):
    projected, geographic = osr.SpatialReference(), osr.SpatialReference()
    projected.SetFromUserInput(WORKING_CRS)
    geographic.ImportFromEPSG(4326)
    for reference in (projected, geographic):
        reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    left, bottom, right, top = window.bounds
    step = window.resolution
    grid = dict(width=round((right - left) / step), height=round((top - bottom) / step),
                gt=(left, step, 0, top, 0, -step), wkt=projected.ExportToWkt())
    transform = osr.CoordinateTransformation(projected, geographic)
    bounds = transform.TransformBounds(left, bottom, right, top, 21)
    return grid, bounds


def _on_day(item, day):
    try:
        stamp = datetime.fromisoformat(item['time'].replace('Z', '+00:00'))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    return stamp.tzinfo is not None and stamp.astimezone(timezone.utc).date().isoformat() == day


def discard_image(path):
    if path is not None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            # A render already running may still hold the GDAL raster on Windows.
            from qgis.PyQt.QtCore import QTimer
            QTimer.singleShot(1000, lambda: _retry_discard(path))


def _retry_discard(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def sentinel_search_range(end_day, days):
    """Return the inclusive UTC interval used by the catalog."""
    end = date.fromisoformat(end_day)
    if end < SENTINEL_FIRST_DAY:
        raise ValueError('Elige una fecha desde el 23/06/2015 para buscar imágenes Sentinel-2.')
    if not isinstance(days, int) or not 1 <= days <= SENTINEL_MAX_SEARCH_DAYS:
        raise ValueError(f'Indica entre 1 y {SENTINEL_MAX_SEARCH_DAYS} días de búsqueda.')
    start = max(SENTINEL_FIRST_DAY, end - timedelta(days=days - 1))
    return start.isoformat(), end.isoformat()


def sentinel_surrounding_range(day, before, after, *, today=None):
    """Use an inclusive UTC interval centred on the chosen date."""
    anchor = date.fromisoformat(day)
    today = today or datetime.now(timezone.utc).date()
    if not SENTINEL_FIRST_DAY <= anchor <= today:
        raise ValueError('Elige una fecha Sentinel-2 entre el inicio del archivo y hoy (UTC).')
    if (type(before) is not int or type(after) is not int or min(before, after) < 0
            or before + after + 1 > SENTINEL_MAX_SEARCH_DAYS):
        raise ValueError(f'La búsqueda Sentinel-2 admite hasta {SENTINEL_MAX_SEARCH_DAYS} días UTC, incluida la fecha elegida.')
    first = max(SENTINEL_FIRST_DAY, anchor - timedelta(days=before))
    last = anchor + timedelta(days=min(after, (today - anchor).days))
    return first.isoformat(), last.isoformat()


def search_sentinel_backgrounds(end_day, days, window, cancel):
    """List days with RGB imagery in the exact visible extent, without rendering."""
    return _search_catalogue(*sentinel_search_range(end_day, days), window, cancel)


def _search_catalogue(start, end, window, cancel):
    _, bounds = _grid_and_bounds(window)
    catalogue = satellite_sentinel.search('s2_rgb', bounds, start, end, 100, cancel)
    scenes = []
    for scene in catalogue:
        if cancel():
            raise InterruptedError()
        day = scene['date']
        if start <= day <= end:
            items = [item for item in scene['items'] if _on_day(item, day)]
            if items:
                scenes.append(dict(scene, items=items))
    return tuple(sorted(scenes, key=lambda scene: scene['date'], reverse=True))


class SentinelCatalogTask(QgsTask):
    def __init__(self, end_day, days, window, callback, *, days_after=None):
        super().__init__('HidroCAUMAX · Buscar imágenes Sentinel-2', QgsTask.CanCancel)
        self.end_day = end_day
        self.days = days
        self.days_after = days_after
        self.window = window
        self.callback = callback
        self.result = ()
        self.error = ''

    def run(self):
        try:
            if self.days_after is None:
                self.result = search_sentinel_backgrounds(self.end_day, self.days, self.window, self.isCanceled)
            else:
                dates = sentinel_surrounding_range(self.end_day, self.days, self.days_after)
                self.result = _search_catalogue(*dates, self.window, self.isCanceled)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except (OSError, RuntimeError, TypeError, ValueError, MemoryError, KeyError) as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback:
            callback(self, success)


def load_sentinel_background(day, window, cancel, progress, *, scene=None):
    """Build a temporary RGBA raster from acquisitions of one UTC date."""
    day = date.fromisoformat(day).isoformat()
    grid, bounds = _grid_and_bounds(window)
    progress(2.)
    scenes = (satellite_sentinel.search('s2_rgb', bounds, day, day, 100, cancel)
              if scene is None else (scene,))
    items = [item for scene in scenes if scene['date'] == day
             for item in scene['items'] if _on_day(item, day)]
    if not items:
        raise ValueError(f'No hay escenas Sentinel-2 para {day} en la vista actual.')
    scene = dict(date=day, items=items)
    # True colour retains the actual clouds. Only missing RGB becomes transparent.
    image = satellite_sentinel.fetch('s2_rgb', scene, grid, False, cancel,
                                     lambda value: progress(8. + value * .86))
    if cancel():
        raise InterruptedError()
    if image.shape != (4, grid['height'], grid['width']) or image.dtype != np.uint8 or not image[3].any():
        raise ValueError(f'No hay píxeles Sentinel-2 válidos para {day} en la vista actual.')
    with NamedTemporaryFile(prefix='HidroCAUMAX_Sentinel2_', suffix='.tif', delete=False) as handle:
        path = Path(handle.name)
    try:
        _write(path, grid, image, dict(HIDROCAUMAX_PRODUCT='SATELLITE', PRODUCT_ID='s2_rgb',
                                     VARIABLE='RGB', DATE_UTC=day, SOURCE=SENTINEL_ATTRIBUTION,
                                     BACKGROUND_ONLY=True))
        if cancel():
            raise InterruptedError()
        progress(100.)
        return path
    except (OSError, RuntimeError, TypeError, ValueError, MemoryError):
        discard_image(path)
        raise


class SentinelBackgroundTask(QgsTask):
    def __init__(self, day, window, callback, *, scene=None):
        super().__init__('HidroCAUMAX · Sentinel-2 · ' + day, QgsTask.CanCancel)
        self.day = day
        self.window = window
        self.callback = callback
        self.scene = scene
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = load_sentinel_background(self.day, self.window, self.isCanceled,
                                                   self.setProgress, scene=self.scene)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except (OSError, RuntimeError, TypeError, ValueError, MemoryError, KeyError) as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        try:
            if callback:
                callback(self, success)
        finally:
            discard_image(self.result)
