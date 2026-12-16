"""Area breakdown of a reference Po, with optional internal classes for context.

Neither the land cover nor the soil group is inferred from a reference value.
The original pixels (including partly covered ones) define that value. An
edited clip only changes individual values and never defines the study area.
"""
from collections import defaultdict
import math

import numpy as np
from osgeo import gdal, ogr

from .basin import _geotransform, _open_raster, _read
from .basin_hydrology import (_basin, _check, _pixel, _reference, _surface_area,
                              basin_fingerprint)
from .clc2000 import _polygons
from .internal_po import _Weights, _origin
from .internal_po_hover import open_classes
from .soil_basin import _read_soil_values, _source_window


_FIELDS = ('group', 'code', 'description', 'slope', 'tillage')
_UNKNOWN = ('—', '—', 'Sin clasificación interna', '—', '—')


def _edit(analysis, result, kind):
    if not result.get('edited_clip_path'):
        if result.get('edited_clip_sha256'):
            raise ValueError('Falta el recorte editado de Po.')
        return None
    from .crop_edit import _inspect_edited_grid
    return _inspect_edited_grid(result['edited_clip_path'], kind, result['source_path'],
                                basin_fingerprint(analysis),
                                expected_sha256=result.get('edited_clip_sha256'))


def _changes(grid, left, top, width, height):
    """Local coordinates and physical mm, limited to a source window."""
    if grid is None:
        return
    y, x = grid.origin
    start, stop = max(top - y, 0), min(top + height - y, grid.valid.shape[0])
    first, end = max(left - x, 0), min(left + width - x, grid.valid.shape[1])
    if start >= stop or first >= end:
        return
    part = np.s_[start:stop, first:end]
    changed = grid.valid[part] & (grid.raw[part] != grid.original[part])
    for row, col in zip(*np.nonzero(changed)):
        r, c = start + int(row), first + int(col)
        yield r + y - top, c + x - left, grid.physical(r, c)


def _axis_lengths(first, n, origin, step, low, high):
    edges = origin + np.arange(first, first + n + 1) * step
    return np.abs(np.diff(np.clip(edges, low, high)))


class _Classes:
    """Intersect one reference pixel at a time, never loading a whole fine MDT."""
    def __init__(self, analysis, result, ref):
        self.index, rows = open_classes(result['source_path'], basin_fingerprint(analysis))
        self.gt = _geotransform(self.index, 'clases del Po interno')
        self.ref = ref
        if (not ref.IsSame(_reference(self.index.GetProjectionRef(), 'clases del Po interno'))
                or self.index.GetRasterBand(1).DataType not in (gdal.GDT_UInt16, gdal.GDT_UInt32)
                or not math.isclose(self.gt[1], analysis.cell_width)
                or not math.isclose(-self.gt[5], analysis.cell_height)):
            raise ValueError('La malla de clases no corresponde al MDT activo.')
        self.labels = [(_UNKNOWN, None)]
        self.mixes = {}
        for row in rows[1:]:
            key = tuple(row[field] for field in _FIELDS)
            po = float(row['po'])
            if not all(isinstance(item, str) for item in key) or not math.isfinite(po) or po < 0:
                raise ValueError('Clase del Po interno incorrecta.')
            if row.get('parts'):
                self.mixes[len(self.labels)] = row['parts']
            self.labels.append((key, po))
        self.edit = _edit(analysis, result, 'po_internal')

    def window(self, shape):
        gt = self.gt
        xmin, xmax, ymin, ymax = shape.GetEnvelope()
        left = max(0, math.floor((xmin - gt[0]) / gt[1]))
        top = max(0, math.floor((ymax - gt[3]) / gt[5]))
        end = min(self.index.RasterXSize, math.ceil((xmax - gt[0]) / gt[1]))
        bottom = min(self.index.RasterYSize, math.ceil((ymin - gt[3]) / gt[5]))
        return left, top, end - left, bottom - top

    def split(self, shape, area, cancelled):
        gt = self.gt
        xmin, xmax, ymin, ymax = shape.GetEnvelope()
        left, top, width, height = self.window(shape)
        end, bottom = left + width, top + height
        if width <= 0 or height <= 0:
            yield _UNKNOWN, None, area
            return
        ids = _read(self.index.GetRasterBand(1), left, top, width, height)
        if ids.max() >= len(self.labels):
            raise ValueError('Hay códigos sin identificar en la malla de clases de Po.')
        # A finer reference grid often falls entirely inside one class.
        if (self.edit is None and ids[0, 0] not in self.mixes and np.all(ids == ids[0, 0])
                and gt[0] <= xmin and gt[0] + end * gt[1] >= xmax
                and gt[3] >= ymax and gt[3] + bottom * gt[5] <= ymin):
            key, value = self.labels[ids[0, 0]]
            yield key, value, area
            return
        # A whole reference pixel can span e.g. 250 × 250 internal cells.
        # Use exact strip widths for rectangles, even if the grids are offset.
        if math.isclose(area, (xmax - xmin) * (ymax - ymin), rel_tol=1e-12):
            xs = _axis_lengths(left, width, gt[0], gt[1], xmin, xmax)
            ys = _axis_lengths(top, height, gt[3], gt[5], ymin, ymax)
            weights = np.outer(ys, xs)
        else:
            if ogr.GT_Flatten(shape.GetGeometryType()) == ogr.wkbGeometryCollection:
                shape = _polygons(shape)
            origin = _origin(gt, left, top)
            weights = _Weights(shape, self.ref, origin).block(origin, width, height, cancelled)
        missing = area - float(weights.sum())
        if missing > max(1e-7, area * 1e-10):
            yield _UNKNOWN, None, missing
        edits = {(r, c): value for r, c, value in _changes(self.edit, left, top, width, height)}
        if self.mixes:
            from .internal_po_mixed import intersect_parts
            for row, col in zip(*np.nonzero(weights)):
                parts = self.mixes.get(ids[row, col])
                if parts:
                    for label, share in intersect_parts(parts, shape, weights[row, col]):
                        key, po = self.labels[label]
                        yield key, edits.get((row, col), po), share
                    weights[row, col] = 0.
        for (row, col), value in edits.items():
            if weights[row, col] > 0 and ids[row, col]:
                yield self.labels[ids[row, col]][0], value, float(weights[row, col])
                weights[row, col] = 0.
        totals = np.bincount(ids.ravel(), weights=weights.ravel())
        for index in np.flatnonzero(totals):
            key, value = self.labels[index]
            yield key, value, float(totals[index])


def _pixels(analysis, result, basin, ref, cancelled):
    ds = _open_raster(result['source_path'], 'Po de referencia')
    source = _reference(ds.GetProjectionRef(), 'Po de referencia')
    gt = ds.GetGeoTransform(can_return_null=True)
    if not gt or not all(math.isfinite(x) for x in gt):
        raise ValueError('La referencia de Po carece de malla georreferenciada.')
    window, operation, tolerance = _source_window(ds, gt, basin, ref, source)
    left, top, width, height = window
    band = ds.GetRasterBand(1)
    scale, offset = band.GetScale(), band.GetOffset()
    if (band.GetUnitType() or '').strip().lower() not in (
            '', 'mm', 'millimeter', 'millimeters', 'millimetre', 'millimetres'):
        raise ValueError('El ráster de Po no está expresado en milímetros.')
    raw, valid, _ = _read_soil_values(band, window)
    values = raw.astype(np.float64) * (1. if scale is None else scale) + (offset or 0.)
    valid &= np.isfinite(values) & (values >= 0)
    for r, c, value in _changes(_edit(analysis, result, 'po'), *window):
        values[r, c] = value
    prepared = basin.CreatePreparedGeometry()
    for r in range(height):
        _check(cancelled)
        for c in np.flatnonzero(valid[r]):
            pixel = _pixel(gt, left + int(c), top + r, operation, tolerance)
            if not prepared.Intersects(pixel):
                continue
            clipped = pixel if prepared.Contains(pixel) else basin.Intersection(pixel)
            area = _surface_area(clipped)
            if area > 0:
                yield float(values[r, c]), clipped, area


def reference_breakdown(analysis, result, internal_result=None, *, cancelled=lambda: False):
    """Explain a reference mean on the original basin, using only valid area."""
    _check(cancelled)
    basin, ref, total = _basin(analysis)
    if not result or not result.get('source_path') or result.get('valid_area_m2') is None:
        raise ValueError('Faltan la fuente de Po o los datos de superficie válida.')
    classes = None
    if internal_result:
        try:
            classes = _Classes(analysis, internal_result, ref)
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            # The independent reference remains useful without its optional context.
            classes = None

    amounts = defaultdict(float)
    histogram = defaultdict(float)
    for po, shape, area in _pixels(analysis, result, basin, ref, cancelled):
        _check(cancelled)
        histogram[_UNKNOWN, po, None] += area
        if classes is not None:
            try:
                for key, internal_po, overlap in classes.split(shape, area, cancelled):
                    amounts[key, po, internal_po] += overlap
            except (RuntimeError, ValueError):
                # The optional class file may have become unreadable mid-task.
                # Use only the reference histogram, never a partial classification.
                classes = None
    _check(cancelled)
    if classes is None:
        amounts = histogram
    valid = math.fsum(amounts.values())
    if not math.isclose(valid, result['valid_area_m2'], rel_tol=1e-7, abs_tol=1e-5):
        raise ValueError('La superficie válida del desglose de Po difiere de la calculada.')
    if not valid and result.get('mean_mm') is None:
        return []
    rows = [dict(zip(_FIELDS, key), po=po, internal_po=internal_po, area_km2=area / 1e6,
                 percent=100 * area / total, contribution_mm=po * area / valid)
            for (key, po, internal_po), area in sorted(amounts.items())]
    mean = math.fsum(row['contribution_mm'] for row in rows)
    if not valid or result.get('mean_mm') is None or not math.isclose(
            mean, result['mean_mm'], rel_tol=1e-7, abs_tol=1e-7):
        raise ValueError('El desglose no reproduce el Po medio. Comprueba el ráster y sus ediciones.')
    return rows
