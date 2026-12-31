"""Temporary, georeferenced altitude-cell selection for the hypsometric plot.

The source DEM and active basin geometry stay unchanged. Heavy raster work is
performed in a cancellable QGIS worker; only the selected cells are published
as a disposable 1/NoData raster on the main Qt thread.
"""
import math
import os
import tempfile
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import QgsTask


MAX_WINDOW_CELLS = 60_000_000
PREVIEW_MAX_SIDE = 1536


def elevation_band(heights, index):
    """Midpoints to the adjacent sampled elevations; equal values share a band.

    A plotted quantile is not necessarily a DEM value. This reproducible
    interval identifies the nearest altitude class without inventing equality.
    """
    values = tuple(float(v) for v in heights)
    if not values or not 0 <= index < len(values) or any(
            not math.isfinite(v) for v in values):
        raise ValueError('Cuantil hipsométrico inválido.')
    if any(a < b for a, b in zip(values, values[1:])):
        raise ValueError('Los cuantiles de altitud deben estar ordenados.')
    selected = values[index]
    higher = next((v for v in reversed(values[:index]) if v > selected), None)
    lower = next((v for v in values[index+1:] if v < selected), None)
    if higher is None and lower is None:
        return selected, selected
    upper = math.inf if higher is None else selected + (higher - selected) / 2.
    bottom = -math.inf if lower is None else (selected + lower) / 2.
    return bottom, upper


def _reference(wkt):
    srs = osr.SpatialReference()
    if not wkt or srs.ImportFromWkt(str(wkt)) != 0:
        raise ValueError('El CRS de la selección hipsométrica no es válido.')
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return srs


def sample_dem_elevation(dem_path, x, y, point_crs_wkt, *, dataset=None):
    """Read one physical elevation at the clicked position on the native grid."""
    dem = dataset if dataset is not None else gdal.Open(str(dem_path), gdal.GA_ReadOnly)
    if dem is None or dem.RasterCount != 1:
        return None
    source = _reference(point_crs_wkt)
    target = _reference(dem.GetProjectionRef())
    if not source.IsSame(target):
        x, y, _ = osr.CoordinateTransformation(source, target).TransformPoint(x, y)
    inverse = gdal.InvGeoTransform(dem.GetGeoTransform())
    if inverse is None or not all(math.isfinite(value) for value in (x, y)):
        return None
    col, row = (math.floor(value) for value in gdal.ApplyGeoTransform(inverse, x, y))
    if not (0 <= col < dem.RasterXSize and 0 <= row < dem.RasterYSize):
        return None
    band = dem.GetRasterBand(1)
    data = band.ReadAsArray(col, row, 1, 1)
    if data is None or not math.isfinite(float(data[0, 0])) or data[0, 0] == band.GetNoDataValue():
        return None
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        mask = band.GetMaskBand().ReadAsArray(col, row, 1, 1)
        if mask is None or not mask[0, 0]:
            return None
    scale, offset = band.GetScale(), band.GetOffset()
    elevation = float(data[0, 0]) * (1. if scale is None else scale) + (0. if offset is None else offset)
    return elevation if math.isfinite(elevation) else None


def _representative_cell(values, valid, elevation, transform, cancelled):
    """Find the nearest native elevation within the basin using bounded scratch space."""
    width = values.shape[1]
    rows_per_stripe = max(1, 262_144 // width)
    best_distance = math.inf
    best_cell = None
    for row in range(0, values.shape[0], rows_per_stripe):
        if cancelled():
            raise InterruptedError('Selección hipsométrica cancelada.')
        end = row + rows_per_stripe
        distance = np.abs(values[row:end] - elevation)
        distance[~valid[row:end]] = math.inf
        local_index = int(np.argmin(distance))
        local_distance = distance.flat[local_index]
        if local_distance < best_distance:
            best_distance = local_distance
            offset, col = divmod(local_index, width)
            best_cell = col, row + offset
            if best_distance == 0:
                break
    if best_cell is None:
        return None
    col, row = best_cell
    return tuple(gdal.ApplyGeoTransform(transform, col + .5, row + .5))


def _basin_elevations(dem_path, geometry_wkb, basin_crs_wkt, cancelled, *, preview=False):
    dem = gdal.Open(str(dem_path), gdal.GA_ReadOnly)
    if dem is None or dem.RasterCount != 1:
        raise ValueError('No se encuentra el MDT activo para señalar cotas.')
    polygon = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (polygon is None or polygon.IsEmpty() or
            ogr.GT_Flatten(polygon.GetGeometryType()) not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
        raise ValueError('La cuenca activa no tiene una geometría poligonal válida.')
    reference = _reference(basin_crs_wkt)
    raster_reference = _reference(dem.GetProjectionRef())
    if not reference.IsSame(raster_reference):
        if polygon.Transform(osr.CoordinateTransformation(reference, raster_reference)) != 0:
            raise ValueError('No se puede proyectar la cuenca sobre el MDT.')
    transform = dem.GetGeoTransform()
    inverse = gdal.InvGeoTransform(transform)
    if inverse is None or any(not math.isfinite(float(v)) for v in transform):
        raise ValueError('El MDT no tiene una malla georreferenciada válida.')
    xmin, xmax, ymin, ymax = polygon.GetEnvelope()
    corners = [gdal.ApplyGeoTransform(inverse, x, y)
               for x in (xmin, xmax) for y in (ymin, ymax)]
    left = max(0, math.floor(min(v[0] for v in corners)))
    right = min(dem.RasterXSize, math.ceil(max(v[0] for v in corners)))
    top = max(0, math.floor(min(v[1] for v in corners)))
    bottom = min(dem.RasterYSize, math.ceil(max(v[1] for v in corners)))
    width, height = right-left, bottom-top
    if width <= 0 or height <= 0:
        raise ValueError('La cuenca está fuera de la cobertura del MDT.')
    if not preview and width * height > MAX_WINDOW_CELLS:
        raise ValueError('La selección supera el límite seguro de celdas del MDT.')
    if cancelled():
        raise InterruptedError('Selección hipsométrica cancelada.')
    # Keep the original grid for exact selections and small previews.
    scale = min(1., PREVIEW_MAX_SIDE / max(width, height)) if preview else 1.
    cols, rows = max(1, round(width * scale)), max(1, round(height * scale))
    dx, dy = width / cols, height / rows
    mask_ds = gdal.GetDriverByName('MEM').Create('', cols, rows, 1, gdal.GDT_Byte)
    cropped = (transform[0] + left * transform[1] + top * transform[2],
               transform[1] * dx, transform[2] * dy,
               transform[3] + left * transform[4] + top * transform[5],
               transform[4] * dx, transform[5] * dy)
    projection = dem.GetProjectionRef()
    mask_ds.SetGeoTransform(cropped)
    mask_ds.SetProjection(projection)
    vector_ds = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = vector_ds.CreateLayer('cuenca', srs=raster_reference, geom_type=ogr.wkbUnknown)
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(polygon)
    layer.CreateFeature(feature)
    feature = None
    if gdal.RasterizeLayer(mask_ds, [1], layer, burn_values=[1]) != 0:
        raise ValueError('No se ha podido rasterizar la cuenca activa.')
    coverage = mask_ds.ReadAsArray().astype(bool)
    if cancelled():
        raise InterruptedError('Selección hipsométrica cancelada.')
    band = dem.GetRasterBand(1)
    raw = band.ReadAsArray(left, top, width, height, buf_xsize=cols, buf_ysize=rows)
    if raw is None:
        raise ValueError('No se pueden leer las elevaciones del MDT.')
    raw = raw.astype(np.float64, copy=False)
    valid = np.isfinite(raw)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= raw != nodata
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        valid &= band.GetMaskBand().ReadAsArray(left, top, width, height, buf_xsize=cols, buf_ysize=rows) != 0
    scale, offset = band.GetScale(), band.GetOffset()
    scale = 1. if scale is None else float(scale)
    offset = 0. if offset is None else float(offset)
    if not math.isfinite(scale) or not math.isfinite(offset):
        raise ValueError('La escala de alturas del MDT no es válida.')
    values = raw * scale + offset
    valid &= coverage & np.isfinite(values)
    return values, valid, cropped, projection, (cols, rows) == (width, height)


def _temporary_elevation_raster(values, transform, projection, dtype, nodata, product, cancelled):
    fd, path = tempfile.mkstemp(prefix='hidrocaumax_cota_', suffix='.tif')
    os.close(fd)
    try:
        rows, cols = values.shape
        output = gdal.GetDriverByName('GTiff').Create(
            path, cols, rows, 1, dtype, options=['COMPRESS=LZW', 'TILED=YES'])
        if output is None:
            raise ValueError('No se puede crear el ráster temporal de selección.')
        output.SetGeoTransform(transform)
        output.SetProjection(projection)
        output.GetRasterBand(1).SetNoDataValue(nodata)
        output.GetRasterBand(1).WriteArray(values)
        output.SetMetadataItem('HIDROCAUMAX_PRODUCT', product)
        output.FlushCache()
        output = None
        if cancelled():
            raise InterruptedError('Selección hipsométrica cancelada.')
        return path
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise


def altitude_mask(dem_path, geometry_wkb, basin_crs_wkt, lower, upper,
                  *, cancelled=lambda: False, find_anchor=False):
    """Return a georeferenced GeoTIFF with eligible native DEM cells."""
    if not lower <= upper or any(math.isnan(v) for v in (lower, upper)):
        raise ValueError('Intervalo de cotas inválido.')
    values, valid, cropped, projection, _ = _basin_elevations(dem_path, geometry_wkb, basin_crs_wkt, cancelled)
    anchor = None
    if find_anchor and math.isfinite(upper):
        anchor = _representative_cell(values, valid, upper, cropped, cancelled)
    selected = valid
    selected &= values >= lower
    selected &= values <= upper
    if cancelled():
        raise InterruptedError('Selección hipsométrica cancelada.')
    count = int(np.count_nonzero(selected))
    path = _temporary_elevation_raster(selected.astype(np.uint8), cropped, projection,
                                       gdal.GDT_Byte, 0, 'HYPSOMETRIC_CELL_SELECTION', cancelled)
    return dict(path=path, count=count, window_cells=selected.size,
                anchor=anchor, anchor_crs_wkt=projection if anchor is not None else None)


def _interval_elevations(dem_path, analysis, d8_path, altitude_floor, cancelled):
    # Match the grid and eligible cells used by read_interval_areas.
    from . import basin as b
    from .basin_morphology import _grid, _terrain_window

    d8 = b._open_raster(d8_path, 'direcciones D8')
    dem = b._open_raster(dem_path, 'elevaciones')
    inside, window, weights, _, grid = _grid(d8, dem, analysis, cancelled)
    del weights
    halo, valid, _ = _terrain_window(dem, inside, window, cancelled)
    values = halo[1:-1, 1:-1]
    if altitude_floor is not None:
        np.maximum(values, altitude_floor, out=values)
    x, y, dx, dy = grid
    return values, valid, (x, dx, 0., y, 0., -dy), dem.GetProjectionRef(), True


class AltitudePreviewTask(QgsTask):
    """Prepare one clipped elevation raster for every hover threshold."""

    def __init__(self, dem_path, geometry_wkb, crs_wkt, callback, *, interval_grid=None):
        super().__init__('HidroCAUMAX: preparar la vista hipsométrica', QgsTask.CanCancel)
        self.source = str(dem_path), bytes(geometry_wkb), str(crs_wkt)
        self.callback = callback
        self.interval_grid = interval_grid
        self.path = self.sorted_elevations = None

    def run(self):
        try:
            if self.interval_grid is None:
                values, valid, transform, projection, exact = _basin_elevations(
                    *self.source, self.isCanceled, preview=True)
            else:
                values, valid, transform, projection, exact = _interval_elevations(
                    self.source[0], *self.interval_grid, self.isCanceled)
            if exact:
                self.sorted_elevations = values[valid]
                self.sorted_elevations.sort()
            values[~valid] = np.nan
            self.path = _temporary_elevation_raster(values, transform, projection, gdal.GDT_Float64,
                                                   np.nan, 'HYPSOMETRIC_CELL_PREVIEW', self.isCanceled)
            return not self.isCanceled()
        except Exception:
            return False

    def finished(self, success):
        self.callback(self, success)


class AltitudeSelectionTask(QgsTask):
    def __init__(self, generation, dem_path, geometry_wkb, crs_wkt,
                 lower, upper, callback, *, find_anchor=False):
        super().__init__('HidroCAUMAX: localizar celdas de la cota elegida', QgsTask.CanCancel)
        self.generation, self.callback = generation, callback
        self.dem_path, self.geometry_wkb = str(dem_path), bytes(geometry_wkb)
        self.crs_wkt, self.lower, self.upper = str(crs_wkt), lower, upper
        self.find_anchor = find_anchor
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = altitude_mask(self.dem_path, self.geometry_wkb,
                                        self.crs_wkt, self.lower, self.upper,
                                        cancelled=self.isCanceled, find_anchor=self.find_anchor)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)
