"""Source-aligned GeoTIFF clips and area by categorical soil group."""

from collections import defaultdict
from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from osgeo import gdal, osr

from .basin_hydrology import (MAX_CANDIDATE_CELLS, _basin, _pixel, _reference,
                              _surface_area, _transformed)


_HYSOGS_CODES = (1, 2, 3, 4, 11, 12, 13, 14)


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


def _select_cells(band, window, transform, basin, to_basin, tolerance, summarize, cancelled):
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


def _write_clip(staging, dataset, window, values, selected, nodata, palette):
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
        if not selected.all():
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


def clip_soil_categories(analysis, source_path, destination, *, summarize=False,
                        palette=None, cancelled=lambda: False):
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
        _write_clip(staging, dataset, window, values, selected, nodata, palette)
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
