"""Crop analysed climate values on their own grid and measure the active basin."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr

from .basin_hydrology import (
    MAX_CANDIDATE_CELLS, _pixel, _reference, _surface_area, _transformed, basin_fingerprint,
)


BUFFER_METRES = 500
PRODUCT = 'AGROCLIMATE_BASIN_CLIP'


@dataclass(frozen=True)
class ClimateClass:
    code: float
    label: str
    lower: float | None = None
    upper: float | None = None


@dataclass(frozen=True)
class ClimateStatistics:
    unit: str
    kind: str
    mean: float | None
    pixel_count: int
    coverage_percent: float
    minimum: float | None
    maximum: float | None
    dominant_code: float | None = None
    dominant_label: str | None = None
    dominant_percent: float | None = None
    mean_lower: float | None = None
    mean_upper: float | None = None


@dataclass(frozen=True)
class ClimateCrop:
    path: Path
    buffer_path: Path | None
    statistics: ClimateStatistics
    source_path: str
    kind: str
    categories: tuple[ClimateClass, ...]
    fingerprint: str = ''


@dataclass(frozen=True)
class ClimateEditGrid:
    path: Path
    raw: np.ndarray
    original: np.ndarray
    valid: np.ndarray
    transform: tuple
    crs_wkt: str
    unit: str
    buffered: bool
    stamp: tuple[int, int]
    scale: float = 1.
    offset: float = 0.
    nodata: float = float('nan')

    def physical(self, row, col):
        return float(self.raw[row, col])


def _not_cancelled():
    return False


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Cálculo agroclimático cancelado.')


def _fingerprint(geometry_wkb, basin_crs_wkt):
    return basin_fingerprint(SimpleNamespace(geometry_wkb=geometry_wkb, crs_wkt=basin_crs_wkt))


def _basin(geometry_wkb, basin_crs_wkt):
    polygon = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (polygon is None or polygon.IsEmpty() or ogr.GT_Flatten(polygon.GetGeometryType())
            not in (ogr.wkbPolygon, ogr.wkbMultiPolygon) or not polygon.IsValid()):
        raise ValueError('La divisoria activa no es una geometría poligonal válida.')
    polygon.FlattenTo2D()
    if not math.isfinite(polygon.GetArea()) or polygon.GetArea() <= 0:
        raise ValueError('La divisoria activa no tiene superficie positiva.')
    return polygon, _reference(str(basin_crs_wkt), 'La cuenca', metric=True)


def _buffer(polygon, distance):
    if not math.isfinite(distance) or distance < 0:
        raise ValueError('La anchura del buffer agroclimático debe ser no negativa.')
    if not distance:
        return polygon
    expanded = polygon.Buffer(distance, 24)
    if expanded is None or expanded.IsEmpty() or not expanded.IsValid():
        raise ValueError('No se pudo construir la franja agroclimática exterior.')
    return expanded


def climate_bounds(geometry_wkb, basin_crs_wkt, *, buffer_metres=BUFFER_METRES):
    """Return the active boundary's buffered envelope in EPSG:25830 (x/y)."""
    polygon, reference = _basin(geometry_wkb, basin_crs_wkt)
    polygon = _buffer(polygon, buffer_metres)
    target = osr.SpatialReference()
    target.ImportFromEPSG(25830)
    target.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    if not reference.IsSame(target):
        polygon = polygon.Clone()
        polygon.Segmentize(100)
        if polygon.Transform(osr.CoordinateTransformation(reference, target)) != ogr.OGRERR_NONE:
            raise ValueError('No se puede localizar la divisoria para consultar la capa agroclimática.')
    left, right, bottom, top = polygon.GetEnvelope()
    if not all(map(math.isfinite, (left, bottom, right, top))):
        raise ValueError('La extensión agroclimática no es finita.')
    return left, bottom, right, top


def _window(dataset, transform, polygon, basin_reference, source_reference):
    inverse = gdal.InvGeoTransform(transform)
    if inverse is None:
        raise ValueError('La malla del ráster agroclimático no es invertible.')
    source_polygon, operation, tolerance, padding = polygon, None, .001, 0
    if not source_reference.IsSame(basin_reference):
        to_source = osr.CoordinateTransformation(basin_reference, source_reference)
        operation = osr.CoordinateTransformation(source_reference, basin_reference)
        centre = polygon.Centroid()
        x, y = _transformed((centre.GetX(), centre.GetY()), to_source)
        at = _transformed((x, y), operation)
        side = min(math.dist(at, _transformed((x + transform[1], y + transform[4]), operation)),
                   math.dist(at, _transformed((x + transform[2], y + transform[5]), operation)))
        if not math.isfinite(side) or side <= 0:
            raise ValueError('No se puede determinar el tamaño de las celdas reproyectadas.')
        tolerance = max(.0001, side * 1e-5)
        source_polygon = polygon.Clone()
        source_polygon.Segmentize(max(.05, side / 16))
        if source_polygon.Transform(to_source) != ogr.OGRERR_NONE:
            raise ValueError('La divisoria queda fuera del CRS del ráster agroclimático.')
        padding = 1
    min_x, max_x, min_y, max_y = source_polygon.GetEnvelope()
    corners = [gdal.ApplyGeoTransform(inverse, x, y)
               for x in (min_x, max_x) for y in (min_y, max_y)]
    if not all(math.isfinite(value) for corner in corners for value in corner):
        raise ValueError('La extensión del ráster agroclimático no es válida.')
    left = max(0, math.floor(min(x for x, _ in corners)) - padding)
    right = min(dataset.RasterXSize, math.ceil(max(x for x, _ in corners)) + padding)
    top = max(0, math.floor(min(y for _, y in corners)) - padding)
    bottom = min(dataset.RasterYSize, math.ceil(max(y for _, y in corners)) + padding)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise ValueError('La divisoria queda fuera de la cobertura agroclimática disponible.')
    if width * height > MAX_CANDIDATE_CELLS:
        raise ValueError(f'La ventana agroclimática excede {MAX_CANDIDATE_CELLS:,} celdas.')
    return (left, top, width, height), operation, tolerance


def _grid_values(band, window):
    raw = band.ReadAsArray(*window)
    if raw is None or raw.dtype.kind not in 'biuf':
        raise ValueError('No se pueden leer los valores de la banda agroclimática.')
    valid = np.isfinite(raw)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= raw != nodata
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        mask = band.GetMaskBand().ReadAsArray(*window)
        if mask is None or mask.shape != raw.shape:
            raise ValueError('No se puede leer la máscara del ráster agroclimático.')
        valid &= mask != 0
    scale = band.GetScale()
    offset = band.GetOffset()
    scale = 1. if scale is None else float(scale)
    offset = 0. if offset is None else float(offset)
    if not math.isfinite(scale) or not math.isfinite(offset):
        raise ValueError('La escala de la banda agroclimática no es finita.')
    values = np.asarray(raw, dtype=np.float64) * scale + offset
    valid &= np.isfinite(values)
    return values, valid


def _classes(entries):
    entries = entries.items() if isinstance(entries, Mapping) else entries
    result = []
    for entry in entries:
        if hasattr(entry, 'code'):
            code, label = entry.code, entry.label
            lower, upper = getattr(entry, 'lower', None), getattr(entry, 'upper', None)
        else:
            code, label, *limits = entry
            lower, upper = limits or (None, None)
        code = float(code)
        lower = None if lower is None else float(lower)
        upper = None if upper is None else float(upper)
        if (not math.isfinite(code) or lower is not None and not math.isfinite(lower)
                or upper is not None and not math.isfinite(upper)
                or lower is not None and upper is not None and lower > upper):
            raise ValueError('La leyenda agroclimática contiene una clase no válida.')
        result.append(ClimateClass(code, str(label), lower, upper))
    if len({item.code for item in result}) != len(result):
        raise ValueError('La leyenda agroclimática repite un código.')
    return tuple(result)


def _weights(valid, transform, window, polygon, buffered, operation, tolerance, cancelled):
    overlaps = np.zeros(valid.shape, dtype=np.float64)
    keep_buffer = np.zeros(valid.shape, dtype=bool) if buffered is not None else None
    left, top, _, height = window
    basin_prepared = polygon.CreatePreparedGeometry()
    outside_prepared = buffered.CreatePreparedGeometry() if buffered is not None else None
    for row in range(height):
        _check(cancelled)
        for index, col in enumerate(np.flatnonzero(valid[row])):
            if index % 256 == 0:
                _check(cancelled)
            pixel = _pixel(transform, left + int(col), top + row, operation, tolerance)
            if basin_prepared.Intersects(pixel):
                zone = pixel if basin_prepared.Contains(pixel) else polygon.Intersection(pixel)
                overlaps[row, col] = _surface_area(zone)
            if keep_buffer is not None:
                if overlaps[row, col] > 0 or outside_prepared.Contains(pixel):
                    keep_buffer[row, col] = True
                elif outside_prepared.Intersects(pixel):
                    keep_buffer[row, col] = _surface_area(buffered.Intersection(pixel)) > 0
    return overlaps, keep_buffer


def _statistics(values, weights, basin_area, unit, kind, classes):
    inside = weights > 0
    pixels = int(np.count_nonzero(inside))
    if not pixels:
        return ClimateStatistics(unit, kind, None, 0, 0., None, None)
    samples, areas = values[inside], weights[inside]
    area = float(areas.sum())
    if not math.isfinite(area) or area > basin_area and not math.isclose(area, basin_area, rel_tol=1e-7):
        raise ValueError('Las celdas agroclimáticas no suman una superficie coherente.')
    coverage = min(100., area / basin_area * 100)
    minimum, maximum = float(samples.min()), float(samples.max())
    if kind == 'numeric':
        mean = float(np.average(samples, weights=areas))
        if not math.isfinite(mean):
            raise ValueError('La media agroclimática no es finita.')
        return ClimateStatistics(unit, kind, mean, pixels, coverage, minimum, maximum)
    codes, inverse = np.unique(samples, return_inverse=True)
    by_class = np.bincount(inverse, weights=areas)
    dominant_index = int(np.argmax(by_class))
    dominant = float(codes[dominant_index])
    catalog = {item.code: item for item in classes}
    label = catalog[dominant].label if dominant in catalog else f'{dominant:g}'
    lower = upper = mean = None
    if kind == 'interval':
        definitions = [catalog.get(code) for code in codes]
        if all(item is not None and item.lower is not None for item in definitions):
            lower = float(np.average([item.lower for item in definitions], weights=by_class))
        if all(item is not None and item.upper is not None for item in definitions):
            upper = float(np.average([item.upper for item in definitions], weights=by_class))
        if lower is not None and upper is not None:
            mean = (lower + upper) / 2
    return ClimateStatistics(unit, kind, mean, pixels, coverage, minimum, maximum, dominant,
                             label, float(by_class[dominant_index] / area * 100), lower, upper)


def _open_raster(source):
    dataset = gdal.Open(str(source), gdal.GA_ReadOnly)
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('La fuente agroclimática debe ser un ráster numérico de una banda.')
    return dataset


def _crop_window(dataset, polygon, reference, buffered, kind, classes, cancelled):
    transform = dataset.GetGeoTransform(can_return_null=True)
    if transform is None or not all(map(math.isfinite, transform)):
        raise ValueError('El ráster agroclimático no tiene una malla georreferenciada válida.')
    source_reference = _reference(dataset.GetProjectionRef(), 'La capa agroclimática')
    window, operation, tolerance = _window(dataset, transform,
        polygon if buffered is None else buffered, reference, source_reference)
    values, valid = _grid_values(dataset.GetRasterBand(1), window)
    if kind != 'numeric' and classes:
        valid &= np.isin(values, [item.code for item in classes])
    weights, buffer_mask = _weights(valid, transform, window, polygon, buffered,
                                    operation, tolerance, cancelled)
    x, y = gdal.ApplyGeoTransform(transform, window[0], window[1])
    return values, weights, buffer_mask, (x, *transform[1:3], y, *transform[4:6])


def _write(staging, values, transform, crs_wkt, crop, buffered, cancelled):
    _check(cancelled)
    height, width = values.shape
    dataset = gdal.GetDriverByName('GTiff').Create(str(staging), width, height, 1, gdal.GDT_Float64,
        options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3'])
    if dataset is None:
        raise ValueError('No se pudo crear el GeoTIFF agroclimático.')
    band = None
    try:
        dataset.SetGeoTransform(transform)
        dataset.SetProjection(crs_wkt)
        dataset.SetMetadataItem('HIDROCAUMAX_PRODUCT', PRODUCT)
        dataset.SetMetadataItem('HIDROCAUMAX_SOURCE', crop.source_path)
        dataset.SetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT', crop.fingerprint)
        dataset.SetMetadataItem('HIDROCAUMAX_CLIMATE_KIND', crop.kind)
        if buffered:
            dataset.SetMetadataItem('HIDROCAUMAX_CLIMATE_BUFFER', '1')
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(float('nan'))
        if crop.statistics.unit:
            band.SetUnitType(crop.statistics.unit)
        if crop.categories:
            band.SetMetadataItem('HIDROCAUMAX_CATEGORIES', json.dumps([
                [item.code, item.label, item.lower, item.upper] for item in crop.categories], ensure_ascii=False))
        if band.WriteArray(values) != gdal.CE_None:
            raise ValueError('No se pudieron guardar los valores agroclimáticos.')
        dataset.FlushCache()
        _check(cancelled)
    finally:
        band = dataset = None


def _publish(crop, strict, buffered, transform, crs_wkt, cancelled):
    items = [(crop.path, strict, False)]
    if crop.buffer_path is not None:
        items.append((crop.buffer_path, buffered, True))
    if (len({path.resolve() for path, _, _ in items}) != len(items)
            or any(array is None or path.suffix.lower() not in ('.tif', '.tiff')
                   or path.is_symlink() or path.exists() or not path.parent.is_dir()
                   for path, array, _ in items)):
        raise ValueError('El recorte agroclimático requiere archivos GeoTIFF nuevos.')
    staged, published = [], []
    try:
        for target, array, is_buffer in items:
            temporary = target.parent / f'.{uuid4().hex}.tif'
            staged.append((temporary, target))
            _write(temporary, array, transform, crs_wkt, crop, is_buffer, cancelled)
        _check(cancelled)
        for temporary, target in staged:
            if os.name == 'nt':
                os.rename(temporary, target)
            else:
                os.link(temporary, target)
            published.append(target)
    except Exception:
        for target in published:
            target.unlink(missing_ok=True)
        raise
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
    return crop


def _clip(dataset, source_name, geometry_wkb, basin_crs_wkt, destination, *, unit, kind,
          categories, buffer_destination, buffer_metres, cancelled):
    _check(cancelled)
    if kind not in ('numeric', 'interval', 'categorical'):
        raise ValueError('El tipo de variable agroclimática no es válido.')
    polygon, reference = _basin(geometry_wkb, basin_crs_wkt)
    expanded = None if buffer_destination is None else _buffer(polygon, buffer_metres)
    unit = str(unit or dataset.GetRasterBand(1).GetUnitType() or '')
    classes = _classes(categories)
    values, weights, mask, transform = _crop_window(dataset, polygon, reference, expanded,
                                                     kind, classes, cancelled)
    stats = _statistics(values, weights, polygon.GetArea(), unit, kind, classes)
    crop = ClimateCrop(Path(destination), Path(buffer_destination) if buffer_destination else None,
                       stats, str(source_name), kind, classes, _fingerprint(geometry_wkb, basin_crs_wkt))
    return _publish(crop, np.where(weights > 0, values, np.nan),
                    np.where(mask, values, np.nan) if mask is not None else None,
                    transform, dataset.GetProjectionRef(), cancelled)


def clip_agroclimate_raster(source_path, geometry_wkb, basin_crs_wkt, destination, *, unit='',
                            categorical=False, categories=(), buffer_destination=None,
                            buffer_metres=BUFFER_METRES, cancelled=_not_cancelled):
    """Clip a source grid. The output encodes physical scaled values, including negatives."""
    _check(cancelled)
    source = _open_raster(source_path)
    return _clip(source, str(source_path), geometry_wkb, basin_crs_wkt, destination, unit=unit,
                 kind='categorical' if categorical else 'numeric', categories=categories,
                 buffer_destination=buffer_destination, buffer_metres=buffer_metres, cancelled=cancelled)


def clip_agroclimate_source(source, geometry_wkb, basin_crs_wkt, destination, *, unit='',
                            kind='numeric', buffer_destination=None, buffer_metres=BUFFER_METRES,
                            cancelled=_not_cancelled):
    """Clip the normalized native/source-defined grid provided by the official service."""
    _check(cancelled)
    values = np.asarray(source.values, dtype=np.float64)
    if values.ndim != 2 or not values.size or values.size > MAX_CANDIDATE_CELLS:
        raise ValueError('La malla de la fuente agroclimática no es válida.')
    height, width = values.shape
    dataset = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Float64)
    if dataset is None:
        raise ValueError('No se pudo preparar la malla agroclimática.')
    dataset.SetGeoTransform(source.transform)
    dataset.SetProjection(source.crs_wkt)
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(float('nan'))
    if band.WriteArray(values) != gdal.CE_None:
        raise ValueError('No se pudo incorporar la malla de la fuente agroclimática.')
    return _clip(dataset, source.provenance, geometry_wkb, basin_crs_wkt, destination, unit=unit,
                 kind=kind, categories=source.classes, buffer_destination=buffer_destination,
                 buffer_metres=buffer_metres, cancelled=cancelled)


def summarize_agroclimate_raster(path, geometry_wkb, basin_crs_wkt, *, unit='', kind='numeric',
                                 categories=(), cancelled=_not_cancelled):
    """Measure strict basin statistics from a published or edited grid."""
    _check(cancelled)
    dataset = _open_raster(path)
    unit = str(unit or dataset.GetRasterBand(1).GetUnitType() or '')
    classes = _classes(categories)
    polygon, reference = _basin(geometry_wkb, basin_crs_wkt)
    values, areas, _, _ = _crop_window(dataset, polygon, reference, None, kind, classes, cancelled)
    return _statistics(values, areas, polygon.GetArea(), unit, kind, classes)


def _stamp(path):
    properties = path.stat()
    return properties.st_size, properties.st_mtime_ns


def read_climate_edit_grid(crop, *, buffered=False):
    path = crop.buffer_path if buffered else crop.path
    if path is None or not path.is_file() or path.is_symlink():
        raise ValueError('No está disponible el recorte agroclimático para editarlo.')
    before = _stamp(path)
    dataset = _open_raster(path)
    if (dataset.GetMetadataItem('HIDROCAUMAX_PRODUCT') != PRODUCT
            or dataset.GetMetadataItem('HIDROCAUMAX_CLIMATE_KIND') != crop.kind
            or dataset.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT') != crop.fingerprint
            or dataset.RasterXSize * dataset.RasterYSize > MAX_CANDIDATE_CELLS):
        raise ValueError('El archivo no es un recorte agroclimático editable.')
    transform, crs_wkt = dataset.GetGeoTransform(), dataset.GetProjectionRef()
    values, valid = _grid_values(dataset.GetRasterBand(1), (0, 0, dataset.RasterXSize, dataset.RasterYSize))
    dataset = None
    if _stamp(path) != before or not valid.any():
        raise ValueError('El recorte cambió o no tiene celdas válidas para editar.')
    return ClimateEditGrid(path, values, values.copy(), valid, transform, crs_wkt,
                           crop.statistics.unit, buffered, before)


def _apply_edits(original, edits, classes, *, check_valid):
    values = original.raw.copy()
    allowed = {item.code for item in classes}
    for (row, col), supplied in edits.items():
        if (not (0 <= row < values.shape[0] and 0 <= col < values.shape[1])
                or not math.isfinite(float(supplied)) or allowed and float(supplied) not in allowed):
            raise ValueError('La celda o el valor editado no es válido en la capa agroclimática.')
        if original.valid[row, col]:
            values[row, col] = float(supplied)
        elif check_valid:
            raise ValueError('Solo se pueden modificar celdas válidas del recorte agroclimático.')
    return np.where(original.valid, values, np.nan)


def save_agroclimate_edit(crop, grid, edits, geometry_wkb, basin_crs_wkt, destination, *,
                          buffer_destination=None, cancelled=_not_cancelled):
    """Write new strict and buffered copies, keeping edits aligned in both views."""
    _check(cancelled)
    if not edits or (crop.buffer_path is None) != (buffer_destination is None):
        raise ValueError('La edición requiere cambios y un destino para cada vista del recorte.')
    if _fingerprint(geometry_wkb, basin_crs_wkt) != crop.fingerprint:
        raise ValueError('La divisoria activa ha cambiado durante la edición agroclimática.')
    expected = crop.buffer_path if grid.buffered else crop.path
    if grid.path != expected or _stamp(expected) != grid.stamp:
        raise ValueError('El recorte agroclimático ha cambiado durante la edición.')
    strict = read_climate_edit_grid(crop)
    buffered = read_climate_edit_grid(crop, buffered=True) if crop.buffer_path else None
    if buffered and (buffered.raw.shape != strict.raw.shape or buffered.transform != strict.transform
                     or buffered.crs_wkt != strict.crs_wkt):
        raise ValueError('Las vistas del recorte agroclimático no comparten la misma malla.')
    classes = crop.categories if crop.kind != 'numeric' else ()
    changed = _apply_edits(strict, edits, classes, check_valid=not grid.buffered)
    expanded = _apply_edits(buffered, edits, classes, check_valid=grid.buffered) if buffered else None
    dataset = gdal.GetDriverByName('MEM').Create('', changed.shape[1], changed.shape[0], 1, gdal.GDT_Float64)
    if dataset is None:
        raise ValueError('No se pudo preparar la edición agroclimática.')
    dataset.SetGeoTransform(strict.transform)
    dataset.SetProjection(strict.crs_wkt)
    band = dataset.GetRasterBand(1)
    band.SetNoDataValue(float('nan'))
    if band.WriteArray(changed) != gdal.CE_None:
        raise ValueError('No se pudo preparar la nueva malla agroclimática.')
    polygon, reference = _basin(geometry_wkb, basin_crs_wkt)
    values, areas, _, _ = _crop_window(dataset, polygon, reference, None, crop.kind, classes, cancelled)
    stats = _statistics(values, areas, polygon.GetArea(), strict.unit, crop.kind, classes)
    revised = ClimateCrop(Path(destination), Path(buffer_destination) if buffer_destination else None,
                          stats, crop.source_path, crop.kind, crop.categories, crop.fingerprint)
    return _publish(revised, changed, expanded, strict.transform, strict.crs_wkt, cancelled)
