"""Source-aligned GeoTIFF clips and area by categorical soil group."""

from collections import defaultdict
from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal, ogr, osr

from .basin_hydrology import (MAX_CANDIDATE_CELLS, _basin, _pixel, _reference,
                              _surface_area, _transformed)


_HYSOGS_CODES = (1, 2, 3, 4, 11, 12, 13, 14)
HYSOGS_NO_DATA = 0


class _OutsideSoilCoverage(ValueError):
    pass


@dataclass(frozen=True)
class SoilClassArea:
    code: int
    area_m2: float
    percent: float


@dataclass(frozen=True)
class SoilClipSummary:
    classes: tuple[SoilClassArea, ...]
    coverage_percent: float
    basin_area_m2: float
    valid_area_m2: float


@dataclass(frozen=True)
class SoilMapSelection:
    code: int
    geometry_wkb: bytes


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Recorte de suelo cancelado.')


def _source_window(dataset, transform, basin, basin_crs, source_crs):
    inverse = gdal.InvGeoTransform(transform)
    if inverse is None:
        raise ValueError('La malla del ráster de suelo no es invertible.')
    source_basin = basin
    to_basin, tolerance = None, .001
    if not source_crs.IsSame(basin_crs):
        to_source = osr.CoordinateTransformation(basin_crs, source_crs)
        to_basin = osr.CoordinateTransformation(source_crs, basin_crs)
        midpoint = basin.Centroid()
        x, y = _transformed((midpoint.GetX(), midpoint.GetY()), to_source)
        start = _transformed((x, y), to_basin)
        side = min(math.dist(start, _transformed((x + transform[1], y + transform[4]), to_basin)),
                   math.dist(start, _transformed((x + transform[2], y + transform[5]), to_basin)))
        if not math.isfinite(side) or side <= 0:
            raise ValueError('No se puede determinar el tamaño de celda del ráster de suelo.')
        tolerance = max(.0001, side * 1e-5)
        source_basin = basin.Clone()
        source_basin.Segmentize(max(.05, side / 16))
        if source_basin.Transform(to_source) != 0:
            raise ValueError('No se ha podido transformar la divisoria al CRS del ráster de suelo.')
    xmin, xmax, ymin, ymax = source_basin.GetEnvelope()
    corners = [gdal.ApplyGeoTransform(inverse, x, y) for x in (xmin, xmax) for y in (ymin, ymax)]
    if not all(math.isfinite(value) for corner in corners for value in corner):
        raise ValueError('La cuenca queda fuera del dominio del ráster de suelo.')
    left = max(0, math.floor(min(x for x, _ in corners)))
    right = min(dataset.RasterXSize, math.ceil(max(x for x, _ in corners)))
    top = max(0, math.floor(min(y for _, y in corners)))
    bottom = min(dataset.RasterYSize, math.ceil(max(y for _, y in corners)))
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise _OutsideSoilCoverage('La cuenca queda fuera de la cobertura del ráster de suelo.')
    if width * height > MAX_CANDIDATE_CELLS:
        raise ValueError('La ventana de recorte de suelo excede el límite de celdas admisible.')
    return (left, top, width, height), to_basin, tolerance


def _read_soil_values(band, window):
    values = band.ReadAsArray(*window)
    if values is None or values.dtype.kind not in 'iuf':
        raise ValueError('No se pueden leer las clases del ráster de suelo.')
    valid = np.isfinite(values)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= values != nodata
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        mask = band.GetMaskBand().ReadAsArray(*window)
        if mask is None or mask.shape != values.shape:
            raise ValueError('No se puede leer la máscara del ráster de suelo.')
        valid &= mask != 0
    return values, valid, nodata


def _select_cells(band, window, transform, basin, to_basin, tolerance, summarize, cancelled):
    values, valid, nodata = _read_soil_values(band, window)
    if summarize:
        valid &= np.isin(values, _HYSOGS_CODES)
    selected = np.zeros(values.shape, dtype=bool)
    areas = defaultdict(float)
    left, top, _, height = window
    prepared = basin.CreatePreparedGeometry()
    for row in range(height):
        _check_cancelled(cancelled)
        for index, col in enumerate(np.flatnonzero(valid[row])):
            if index and index % 256 == 0:
                _check_cancelled(cancelled)
            pixel = _pixel(transform, left + int(col), top + row, to_basin, tolerance)
            if not prepared.Intersects(pixel):
                continue
            overlap = _surface_area(pixel if prepared.Contains(pixel) else basin.Intersection(pixel))
            if not math.isfinite(overlap):
                raise ValueError('No se puede calcular la superficie de una celda de suelo.')
            if overlap <= 0:
                continue
            selected[row, col] = True
            if summarize:
                areas[int(values[row, col])] += overlap
    if values.dtype.kind == 'f' and np.any(values[selected] != np.trunc(values[selected])):
        raise ValueError('El ráster de suelo debe contener códigos de clase enteros.')
    return values, selected, nodata, areas


def _write_clip(staging, dataset, window, values, selected, nodata, palette, four_groups=False):
    previous_mask = gdal.GetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK')
    output = band = mask = None
    try:
        gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', 'YES')
        output = gdal.Translate(str(staging), dataset, format='GTiff', srcWin=window,
                                maskBand='none', creationOptions=['TILED=YES', 'COMPRESS=LZW'])
        if output is None:
            raise ValueError('No se ha podido escribir el GeoTIFF de suelo.')
        band = output.GetRasterBand(1)
        if (palette and band.GetRasterColorTable() is None
                and band.DataType in (gdal.GDT_Byte, gdal.GDT_UInt16)):
            colors = gdal.ColorTable()
            for value, rgba in palette.items():
                colors.SetColorEntry(value, rgba)
            if (band.SetRasterColorTable(colors) != gdal.CE_None
                    or band.SetRasterColorInterpretation(gdal.GCI_PaletteIndex) != gdal.CE_None):
                raise ValueError('No se ha podido guardar la paleta del recorte de suelo.')
        if four_groups:
            output.SetMetadataItem('HIDROCAUMAX_DUAL_GROUPS', '11,12,13,14 -> D')
        if four_groups or not selected.all():
            if nodata is None:
                if values.dtype.kind == 'f':
                    nodata = float('nan')
                else:
                    limits = np.iinfo(values.dtype)
                    nodata = next((value for value in (limits.max, limits.min)
                                   if not np.any(values[selected] == value)), None)
            if nodata is None:
                # When every potential sentinel is a valid class, keep a mask.
                if band.CreateMaskBand(gdal.GMF_PER_DATASET) != gdal.CE_None:
                    raise ValueError('No se ha podido crear la máscara del recorte de suelo.')
                mask = band.GetMaskBand()
                if mask.WriteArray(selected.astype(np.uint8) * 255) != gdal.CE_None:
                    raise ValueError('No se ha podido escribir la máscara del recorte de suelo.')
            else:
                values[~selected] = nodata
                if (band.SetNoDataValue(nodata) != gdal.CE_None
                        or band.WriteArray(values) != gdal.CE_None):
                    raise ValueError('No se han podido ocultar las celdas exteriores de suelo.')
        for key in list(band.GetMetadata()):
            if key.startswith('STATISTICS_'):
                band.SetMetadataItem(key, None)
        output.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'SOIL_BASIN_CLIP')
        output.FlushCache()
    finally:
        mask = band = output = None
        gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', previous_mask)


def _open_source(source_path):
    path = str(source_path or '').split('|', 1)[0]
    if not path or (not path.startswith('/vsicurl/https://') and not Path(path).is_file()):
        raise ValueError('No se encuentra el ráster de suelo.')
    dataset = gdal.Open(path, gdal.GA_ReadOnly)
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('El ráster de suelo debe tener una única banda categórica.')
    source_crs = _reference(dataset.GetProjectionRef(), 'El ráster de suelo')
    transform = dataset.GetGeoTransform(can_return_null=True)
    if transform is None or not all(math.isfinite(value) for value in transform):
        raise ValueError('El ráster de suelo no tiene una malla georreferenciada válida.')
    return dataset, source_crs, transform


def _summary(areas, basin_area):
    total = math.fsum(areas.values())
    complete = math.isclose(total, basin_area, rel_tol=1e-7, abs_tol=1e-5)
    if total > basin_area and not complete:
        raise ValueError('La superficie clasificada del suelo supera el área de la cuenca.')
    valid_area = basin_area if complete else total
    return SoilClipSummary(
        tuple(SoilClassArea(code, area, 100 * area / basin_area) for code, area in sorted(areas.items())),
        100 * valid_area / basin_area, basin_area, valid_area)


def summarize_hysogs(analysis, source_path, *, cancelled=lambda: False):
    """Measure class coverage without creating a raster."""
    _check_cancelled(cancelled)
    basin, basin_crs, basin_area = _basin(analysis)
    dataset, source_crs, transform = _open_source(source_path)
    try:
        window, to_basin, tolerance = _source_window(dataset, transform, basin, basin_crs, source_crs)
    except _OutsideSoilCoverage:
        return _summary({}, basin_area)
    _, _, _, areas = _select_cells(dataset.GetRasterBand(1), window, transform, basin,
                                   to_basin, tolerance, True, cancelled)
    _check_cancelled(cancelled)
    return _summary(areas, basin_area)


def _hysogs_at_point(band, transform, point):
    col, row = (math.floor(index) for index in gdal.ApplyGeoTransform(
        gdal.InvGeoTransform(transform), *point))
    if not (0 <= col < band.XSize and 0 <= row < band.YSize):
        return HYSOGS_NO_DATA
    values, valid, _ = _read_soil_values(band, (col, row, 1, 1))
    value = values[0, 0]
    return int(value) if valid[0, 0] and value in _HYSOGS_CODES else HYSOGS_NO_DATA


def _add_polygons(target, geometry):
    if geometry is None or geometry.IsEmpty():
        return
    kind = ogr.GT_Flatten(geometry.GetGeometryType())
    if kind == ogr.wkbPolygon:
        target.AddGeometry(geometry)
    elif kind in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
        for part in geometry:
            _add_polygons(target, part)


def _vectorize_mask(mask, transform, to_basin, cancelled):
    polygons = ogr.Geometry(ogr.wkbMultiPolygon)
    if not mask.any():
        return polygons
    height, width = mask.shape
    raster = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(transform)
    band = raster.GetRasterBand(1)
    if band.WriteArray(mask.astype(np.uint8)) != gdal.CE_None:
        raise ValueError('No se puede preparar el realce HYSOGs.')
    vector = ogr.GetDriverByName('Memory').CreateDataSource('')
    layer = vector.CreateLayer('hysogs', geom_type=ogr.wkbPolygon)
    error = gdal.Polygonize(band, band, layer, -1,
                            callback=lambda *_: not cancelled())
    _check_cancelled(cancelled)
    if error != gdal.CE_None:
        raise ValueError('No se pueden vectorizar las zonas HYSOGs.')
    segment = min(math.hypot(transform[1], transform[4]),
                  math.hypot(transform[2], transform[5])) / 4
    for feature in layer:
        _check_cancelled(cancelled)
        polygon = feature.GetGeometryRef()
        if to_basin is not None:
            polygon.Segmentize(segment)
            if polygon.Transform(to_basin) != 0:
                raise ValueError('No se pueden trasladar las zonas HYSOGs al CRS de la cuenca.')
        _add_polygons(polygons, polygon)
    if not polygons.IsEmpty() and not polygons.IsValid():
        polygons = polygons.MakeValid()
    return polygons


def hysogs_map_selection(analysis, source_path, *, code=None, point=None, four_groups=False, cancelled=lambda: False):
    """Resolve a class or basin CRS click and polygonize only its area in the basin."""
    if (code is None) == (point is None):
        raise ValueError('Se requiere un grupo HYSOGs o un punto de la cuenca.')
    if code is not None and code not in (*_HYSOGS_CODES, HYSOGS_NO_DATA):
        raise ValueError('Grupo HYSOGs no reconocido.')
    _check_cancelled(cancelled)
    basin, basin_crs, _ = _basin(analysis)
    if point is not None:
        location = ogr.Geometry(ogr.wkbPoint)
        location.AddPoint_2D(*point)
        if not basin.Intersects(location):
            return None
    dataset, source_crs, transform = _open_source(source_path)
    try:
        window, to_basin, _ = _source_window(dataset, transform, basin, basin_crs, source_crs)
    except _OutsideSoilCoverage:
        if point is not None or code == HYSOGS_NO_DATA:
            return SoilMapSelection(HYSOGS_NO_DATA, bytes(basin.ExportToWkb()))
        return None
    band = dataset.GetRasterBand(1)
    if point is not None:
        to_source = osr.CoordinateTransformation(basin_crs, source_crs) if to_basin is not None else None
        code = _hysogs_at_point(band, transform, _transformed(point, to_source))
    values, valid, _ = _read_soil_values(band, window)
    if four_groups:
        values[np.isin(values, (11,12,13,14))] = 4
        if code in (11,12,13,14):
            code = 4
    if code == HYSOGS_NO_DATA:
        mask = valid & np.isin(values, _HYSOGS_CODES)
    else:
        mask = valid & (values == code)
    left, top, _, _ = window
    x, y = gdal.ApplyGeoTransform(transform, left, top)
    projected = _vectorize_mask(mask, (x, *transform[1:3], y, *transform[4:]), to_basin, cancelled)
    if projected is None:
        raise ValueError('No se ha podido validar la geometría del realce HYSOGs.')
    polygons = ogr.Geometry(ogr.wkbMultiPolygon)
    geometry = basin.Difference(projected) if code == HYSOGS_NO_DATA else basin.Intersection(projected)
    _check_cancelled(cancelled)
    _add_polygons(polygons, geometry)
    if polygons.IsEmpty():
        return None
    return SoilMapSelection(code, bytes(polygons.ExportToWkb()))


def clip_soil_categories(analysis, source_path, destination, *, summarize=False,
                        palette=None, four_groups=False, cancelled=lambda: False):
    """Keep the original grid and palette, weight class areas inside the basin."""
    _check_cancelled(cancelled)
    target = Path(destination)
    if (target.suffix.lower() not in ('.tif', '.tiff') or target.exists() or target.is_symlink()
            or not target.parent.is_dir()):
        raise ValueError('Se requiere un destino GeoTIFF nuevo en una carpeta disponible.')
    basin, basin_crs, basin_area = _basin(analysis)
    dataset, source_crs, transform = _open_source(source_path)
    window, to_basin, tolerance = _source_window(dataset, transform, basin, basin_crs, source_crs)
    band = dataset.GetRasterBand(1)
    values, selected, nodata, areas = _select_cells(
        band, window, transform, basin, to_basin, tolerance, summarize, cancelled)
    if not selected.any():
        raise ValueError('La cuenca no contiene celdas de suelo válidas.')
    summary = _summary(areas, basin_area) if summarize else None
    _check_cancelled(cancelled)
    handle, staging_name = tempfile.mkstemp(prefix='.hc-soil-', suffix='.tif', dir=target.parent)
    os.close(handle)
    staging = Path(staging_name)
    checked = None
    try:
        if four_groups:
            selected &= np.isin(values, _HYSOGS_CODES)
            if not selected.any():
                raise ValueError('Sin grupos A–D válidos.')
            values[selected & np.isin(values, (11,12,13,14))] = 4
            nodata = 0
            values[~selected] = nodata
        _write_clip(staging, dataset, window, values, selected, nodata, palette, four_groups)
        checked = gdal.Open(str(staging), gdal.GA_ReadOnly)
        start_x, start_y = gdal.ApplyGeoTransform(transform, *window[:2])
        expected = (start_x, transform[1], transform[2], start_y, transform[4], transform[5])
        if (checked is None or (checked.RasterXSize, checked.RasterYSize) != window[2:]
                or not np.allclose(checked.GetGeoTransform(), expected, rtol=0, atol=1e-7)
                or checked.GetRasterBand(1).DataType != band.DataType):
            raise ValueError('El recorte de suelo no conserva la malla y el tipo de la fuente.')
        checked = band = dataset = None
        _check_cancelled(cancelled)
        if os.name == 'nt':
            os.rename(staging, target)
        else:
            os.link(staging, target)
        return summary
    finally:
        checked = band = dataset = None
        for file in (staging, Path(str(staging) + '.aux.xml'), Path(str(staging) + '.msk')):
            file.unlink(missing_ok=True)
