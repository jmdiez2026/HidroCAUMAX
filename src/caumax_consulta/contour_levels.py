"""Cancellable GDAL contours clipped to the active watershed geometry."""
from dataclasses import dataclass
import math
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import QgsTask

from .dem_provider import _reference, _valid_values


_BLOCK = 512
_MAX_WINDOW_CELLS = 60_000_000
_MAX_LEVELS = 150
_MAX_TEMP_VECTOR_BYTES = 160 * 1024**2
_MAX_RESULT_BYTES = 32 * 1024**2
_MAX_FEATURES = 30_000
_NODATA = -np.finfo(np.float64).max


@dataclass(frozen=True)
class ContourResult:
    crs_wkt: str
    interval_m: float
    features: tuple[tuple[float, bytes], ...]


def suggest_contour_interval(zmin_m, zmax_m, scale=None):
    """Choose a readable interval from 1, 2, 2.5, 5 or 10 times a power of ten."""
    try:
        relief = float(zmax_m) - float(zmin_m)
    except (TypeError, ValueError, OverflowError):
        return 10.
    if not math.isfinite(relief) or relief <= 0:
        return 10.
    try:
        denominator = float(scale)
    except (TypeError, ValueError, OverflowError):
        denominator = 0.
    scale_step = min(relief / 3., denominator / 4000.) if math.isfinite(denominator) else 0.
    desired = max(relief / 14., scale_step, .001)
    decade = 10. ** math.floor(math.log10(desired))
    for multiple in (1., 2., 2.5, 5., 10.):
        step = multiple * decade
        if step >= desired:
            return step
    return 10. * decade


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Generación de curvas de nivel cancelada.')


def _active_polygon(geometry_wkb, geometry_crs_wkt, dem_reference):
    geometry = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (geometry is None or geometry.IsEmpty() or not geometry.IsValid()
            or ogr.GT_Flatten(geometry.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La divisoria activa no tiene una geometría poligonal válida.')
    source_reference = _reference(geometry_crs_wkt)
    if not source_reference.IsSame(dem_reference):
        transform = osr.CoordinateTransformation(source_reference, dem_reference)
        if geometry.Transform(transform) != ogr.OGRERR_NONE or not geometry.IsValid():
            raise ValueError('No se puede proyectar la divisoria activa sobre el MDT.')
    return geometry


def _dem_window(dem, geometry):
    transform = dem.GetGeoTransform(can_return_null=True)
    if transform is None or not all(math.isfinite(value) for value in transform):
        raise ValueError('El MDT activo no tiene una malla georreferenciada válida.')
    inverse = gdal.InvGeoTransform(transform)
    if inverse is None:
        raise ValueError('El MDT activo no tiene una malla georreferenciada válida.')
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    corners = [gdal.ApplyGeoTransform(inverse, x, y) for x in (xmin, xmax) for y in (ymin, ymax)]
    # Keep neighbouring original cells so interpolated lines reach the exact
    # polygon boundary instead of ending at the envelope of their centres.
    left = max(0, math.floor(min(x for x, _ in corners)) - 2)
    top = max(0, math.floor(min(y for _, y in corners)) - 2)
    right = min(dem.RasterXSize, math.ceil(max(x for x, _ in corners)) + 2)
    bottom = min(dem.RasterYSize, math.ceil(max(y for _, y in corners)) + 2)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise ValueError('La divisoria activa está fuera de la cobertura del MDT.')
    if width * height > _MAX_WINDOW_CELLS:
        raise ValueError('La ventana de curvas de nivel supera el límite de 60 millones de celdas. '
                         'Selecciona un MDT más grueso.')
    x, y = gdal.ApplyGeoTransform(transform, left, top)
    return (left, top, width, height), (x, transform[1], transform[2], y, transform[4], transform[5])


def _stage_dem(dem, window, transform, raster_path, cancelled, progress):
    left, top, width, height = window
    raster = gdal.GetDriverByName('GTiff').Create(
        str(raster_path), width, height, 1, gdal.GDT_Float64,
        options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3', 'BIGTIFF=IF_SAFER'])
    if raster is None:
        raise ValueError('No se puede preparar la ventana de cotas del MDT.')
    raster.SetGeoTransform(transform)
    raster.SetProjection(dem.GetProjectionRef())
    band = dem.GetRasterBand(1)
    target = raster.GetRasterBand(1)
    target.SetNoDataValue(_NODATA)
    nodata = band.GetNoDataValue()
    mask = None if band.GetMaskFlags() & gdal.GMF_ALL_VALID else band.GetMaskBand()
    scale, offset = band.GetScale(), band.GetOffset()
    scale = 1. if scale is None else float(scale)
    offset = 0. if offset is None else float(offset)
    if not math.isfinite(scale) or not math.isfinite(offset) or scale == 0:
        raise ValueError('La escala de alturas del MDT no es válida.')
    done = 0
    minimum, maximum = math.inf, -math.inf
    try:
        for row in range(0, height, _BLOCK):
            for col in range(0, width, _BLOCK):
                _check(cancelled)
                cols, rows = min(_BLOCK, width-col), min(_BLOCK, height-row)
                raw = band.ReadAsArray(left+col, top+row, cols, rows)
                if raw is None:
                    raise ValueError('No se pueden leer las elevaciones del MDT activo.')
                valid = _valid_values(raw, nodata)
                if mask is not None:
                    flags = mask.ReadAsArray(left+col, top+row, cols, rows)
                    if flags is None:
                        raise ValueError('No se puede leer la máscara del MDT activo.')
                    valid &= flags != 0
                with np.errstate(over='ignore', invalid='ignore'):
                    values = raw.astype(np.float64, copy=False) * scale + offset
                valid &= np.isfinite(values) & (values != _NODATA)
                if valid.any():
                    local = values[valid]
                    minimum, maximum = min(minimum, float(local.min())), max(maximum, float(local.max()))
                values[~valid] = _NODATA
                if target.WriteArray(values, col, row) != gdal.CE_None:
                    raise ValueError('No se puede preparar la ventana de cotas del MDT.')
                done += cols * rows
                progress(30. * done / (width * height))
        if raster.FlushCache() not in (None, gdal.CE_None):
            raise ValueError('No se puede guardar la ventana de cotas del MDT.')
    finally:
        target = mask = band = raster = None
    return minimum, maximum


def _levels(interval, minimum, maximum, requested_min, requested_max):
    if minimum >= maximum:
        return ()
    low = minimum if requested_min is None else max(minimum, requested_min)
    high = maximum if requested_max is None else min(maximum, requested_max)
    if low > high:
        return ()
    first, last = low / interval, high / interval
    if not math.isfinite(first) or not math.isfinite(last):
        raise ValueError('La equidistancia es demasiado pequeña para las cotas del MDT.')
    first, last = math.ceil(first), math.floor(last)
    if last - first + 1 > _MAX_LEVELS:
        raise ValueError('El intervalo produciría más de 150 curvas de nivel de distinta cota. '
                         'Aumenta la equidistancia.')
    return tuple(index * interval for index in range(first, last+1))


def _line_parts(geometry):
    kind = ogr.GT_Flatten(geometry.GetGeometryType())
    if kind == ogr.wkbLineString and not geometry.IsEmpty() and geometry.GetPointCount() >= 2:
        yield geometry
    elif kind in (ogr.wkbMultiLineString, ogr.wkbGeometryCollection):
        for index in range(geometry.GetGeometryCount()):
            yield from _line_parts(geometry.GetGeometryRef(index))


def _clipped_features(layer, polygon, cancelled, progress):
    prepared = polygon.CreatePreparedGeometry()
    total = layer.GetFeatureCount()
    features = []
    size = 0
    for index, feature in enumerate(layer, 1):
        _check(cancelled)
        line = feature.GetGeometryRef()
        if line is not None and prepared.Intersects(line):
            clipped = line if prepared.Contains(line) else polygon.Intersection(line)
            if clipped is None:
                raise ValueError('No se han podido recortar las curvas a la divisoria activa.')
            result = ogr.Geometry(ogr.wkbMultiLineString)
            for part in _line_parts(clipped):
                if part.Length() > 0.:
                    result.AddGeometry(part)
            if not result.IsEmpty():
                size += result.WkbSize()
                if len(features) >= _MAX_FEATURES or size > _MAX_RESULT_BYTES:
                    raise ValueError('La geometría de las curvas es demasiado extensa. '
                                     'Aumenta la equidistancia o selecciona un MDT más grueso.')
                features.append((float(feature.GetField('altitud_m')), bytes(result.ExportToWkb())))
        if index % 64 == 0:
            progress(75. + 24. * index / max(1, total, index))
    return tuple(features)


def _generate_geometries(raster_path, vector_path, dem_reference, polygon, levels, cancelled, progress):
    raster = gdal.Open(str(raster_path), gdal.GA_ReadOnly)
    vectors = ogr.GetDriverByName('GPKG').CreateDataSource(str(vector_path))
    layer = None
    if raster is None or vectors is None:
        raise ValueError('No se pueden abrir los archivos temporales de curvas de nivel.')
    oversized = False

    def report(fraction, message, data):
        nonlocal oversized
        if cancelled():
            return 0
        oversized = _vector_is_oversized(vector_path)
        if oversized:
            return 0
        progress(30. + 45. * fraction)
        return 1

    try:
        layer = vectors.CreateLayer('curvas', srs=dem_reference, geom_type=ogr.wkbLineString,
                                    options=['SPATIAL_INDEX=NO'])
        if layer is None or layer.CreateField(ogr.FieldDefn('altitud_m', ogr.OFTReal)) != ogr.OGRERR_NONE:
            raise ValueError('No se puede preparar la capa de curvas de nivel.')
        if layer.SyncToDisk() != ogr.OGRERR_NONE:
            raise ValueError('No se puede preparar la capa de curvas de nivel.')
        options = [f'NODATA={_NODATA:.17g}', 'ELEV_FIELD=0',
                   'FIXED_LEVELS=' + ','.join(format(level, '.17g') for level in levels)]
        if layer.StartTransaction() != ogr.OGRERR_NONE:
            raise ValueError('No se puede iniciar la escritura de curvas de nivel.')
        status = gdal.CE_Failure
        try:
            _check(cancelled)
            try:
                status = gdal.ContourGenerateEx(raster.GetRasterBand(1), layer, options, report)
            except RuntimeError as error:
                _check(cancelled)
                if not oversized:
                    raise ValueError('GDAL no ha podido generar las curvas de nivel.') from error
            _check(cancelled)
            if oversized or _vector_is_oversized(vector_path):
                raise ValueError('La generación supera el tamaño seguro. '
                                 'Aumenta la equidistancia o selecciona un MDT más grueso.')
            if status != gdal.CE_None or layer.CommitTransaction() != ogr.OGRERR_NONE:
                raise ValueError('GDAL no ha podido guardar las curvas de nivel.')
        except Exception:
            layer.RollbackTransaction()
            raise
        layer.ResetReading()
        return _clipped_features(layer, polygon, cancelled, progress)
    finally:
        layer = vectors = raster = None


def _vector_is_oversized(path):
    size = path.stat().st_size
    for suffix in ('-journal', '-wal'):
        sibling = path.with_name(path.name + suffix)
        try:
            size += sibling.stat().st_size
        except FileNotFoundError:
            pass
    return size > _MAX_TEMP_VECTOR_BYTES


def generate_contour_levels(dem_path, geometry_wkb, geometry_crs_wkt, interval_m, *,
                            min_elevation_m=None, max_elevation_m=None,
                            cancelled=lambda: False, progress=lambda value: None):
    """Read the native MDT and return clipped MultiLineString WKB with altitude in m."""
    _check(cancelled)
    interval = float(interval_m)
    minimum = None if min_elevation_m is None else float(min_elevation_m)
    maximum = None if max_elevation_m is None else float(max_elevation_m)
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError('La equidistancia de curvas debe ser positiva y finita.')
    if (any(value is not None and not math.isfinite(value) for value in (minimum, maximum))
            or minimum is not None and maximum is not None and minimum > maximum):
        raise ValueError('El intervalo de cotas de las curvas de nivel no es válido.')
    try:
        dem = gdal.Open(str(dem_path).split('|', 1)[0], gdal.GA_ReadOnly)
    except RuntimeError as error:
        raise ValueError('No se encuentra el MDT activo para generar las curvas de nivel.') from error
    if (dem is None or dem.RasterCount != 1
            or gdal.DataTypeIsComplex(dem.GetRasterBand(1).DataType)):
        raise ValueError('Se necesita un MDT activo con una única banda de cotas.')
    dem_reference = _reference(dem.GetProjectionRef())
    polygon = _active_polygon(geometry_wkb, geometry_crs_wkt, dem_reference)
    window, transform = _dem_window(dem, polygon)
    progress(0.)
    with tempfile.TemporaryDirectory(prefix='hidrocaumax_curvas_') as folder:
        raster_path, vector_path = Path(folder)/'cotas.tif', Path(folder)/'curvas.gpkg'
        low, high = _stage_dem(dem, window, transform, raster_path, cancelled, progress)
        dem = None
        _check(cancelled)
        levels = _levels(interval, low, high, minimum, maximum)
        features = _generate_geometries(
            raster_path, vector_path, dem_reference, polygon, levels, cancelled, progress) if levels else ()
    _check(cancelled)
    progress(100.)
    return ContourResult(dem_reference.ExportToWkt(), interval, features)


class ContourTask(QgsTask):
    """QGIS worker that returns plain data and touches no map objects."""
    def __init__(self, dem_path, geometry_wkb, geometry_crs_wkt, interval_m, finished, *,
                 min_elevation_m=None, max_elevation_m=None):
        super().__init__('HidroCAUMAX: generar curvas de nivel', QgsTask.CanCancel)
        self.dem_path = str(dem_path)
        self.geometry_wkb = bytes(geometry_wkb)
        self.geometry_crs_wkt = str(geometry_crs_wkt)
        self.interval_m = interval_m
        self.min_elevation_m = min_elevation_m
        self.max_elevation_m = max_elevation_m
        self._reply = finished
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = generate_contour_levels(
                self.dem_path, self.geometry_wkb, self.geometry_crs_wkt, self.interval_m,
                min_elevation_m=self.min_elevation_m, max_elevation_m=self.max_elevation_m,
                cancelled=self.isCanceled, progress=self.setProgress)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self._reply(self, success)
