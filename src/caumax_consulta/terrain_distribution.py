"""Area classes for native basin products, shared by the table and map hover."""
from bisect import bisect_right
from dataclasses import dataclass
import math
from typing import Optional

import numpy as np

from . import basin
from .basin_morphology import MAX_INTERVALS, distribution_edges
from .flow_animation_data import _band_data
from .terrain_raster_products import FLOW_DIRECTIONS, LANDFORMS, PRODUCTS, _mask, _origin, _window
from .terrain_surface import surface_window


_CODES = {'direction': FLOW_DIRECTIONS, 'geomorphons': dict(enumerate(LANDFORMS, 1))}
_INTEGER = {'accumulation', 'hillshade'}


@dataclass(frozen=True)
class RasterData:
    key: str
    unit: str
    extent: tuple
    values: np.ndarray
    valid: np.ndarray
    weights: Optional[np.ndarray]
    minimum: float
    maximum: float
    cell_area_m2: float

    def value_at(self, x, y):
        """Read a native cell in the raster CRS without reopening its GeoTIFF."""
        left, bottom, right, top = self.extent
        if not (left <= x < right and bottom < y <= top):
            return None
        height, width = self.values.shape
        col = min(width - 1, int((x - left) * width / (right - left)))
        row = min(height - 1, int((top - y) * height / (top - bottom)))
        return self.values[row, col].item() if self.valid[row, col] else None


@dataclass(frozen=True)
class DistributionRow:
    label: str
    area_km2: float
    percent: float
    low: float
    high: float
    code: Optional[int] = None


def _blocks(values):
    # Bound temporary index/weight arrays even when displaying a large MDT.
    rows = max(1, 512 * 1024 // values.shape[1])
    for start in range(0, values.shape[0], rows):
        yield slice(start, start + rows)


@dataclass(frozen=True)
class Distribution:
    data: RasterData
    rows: tuple
    width: float
    categorical: bool
    valid_area_km2: float
    _breaks: tuple

    def class_at(self, x, y):
        """Zero-based table row, or -1 outside the valid surface."""
        value = self.data.value_at(x, y)
        return -1 if value is None else bisect_right(self._breaks, value)

    def class_indices(self, stride=1, *, cancelled=lambda: False):
        """One-based display classes with transparent zero, sampled only on request."""
        if not isinstance(stride, int) or stride < 1:
            raise ValueError('El salto de muestreo debe ser un entero positivo.')
        values = self.data.values[::stride, ::stride]
        valid = self.data.valid[::stride, ::stride]
        result = np.zeros(values.shape, dtype=np.uint16)
        for block in _blocks(values):
            basin._check_cancel(cancelled)
            use = valid[block]
            result[block][use] = np.searchsorted(self._breaks, values[block][use], side='right') + 1
        return result


def load_raster(key, path, analysis, *, cancelled=lambda: False):
    """Read the selected product once, restricting values to the active divide."""
    basin._check_cancel(cancelled)
    product = PRODUCTS[key]
    dataset = basin._open_raster(path, product.title)
    transform, window = _window(dataset, analysis)
    weights = None
    if getattr(analysis, 'diagnostics', {}).get('terrain_weighting') == 'exact_polygon_cell_overlap':
        inside, window, _, _, weights, _, _ = surface_window(
            dataset, analysis.geometry_wkb, (analysis.outlet_x, analysis.outlet_y),
            cancelled, lambda _: None)
    else:
        left, top, width, height = window
        inside = _mask(_origin(transform, left, top), width, height, dataset.GetProjectionRef(), analysis)
    basin._check_cancel(cancelled)
    band = dataset.GetRasterBand(1)
    values, valid = _band_data(band, window)
    unit = product.unit
    if key == 'slope' and (band.GetUnitType() or '').strip().lower() in ('degree', 'degrees', '°', 'º'):
        unit = '°'
    band = dataset = None
    valid &= inside != 0
    del inside
    if key in _CODES:
        # The Esri terminal code 0 is valid. Only the product's NoData and
        # codes outside the corresponding legend must be excluded.
        for block in _blocks(values):
            basin._check_cancel(cancelled)
            valid[block] &= np.isin(values[block], tuple(_CODES[key]))
    if not valid.any():
        raise ValueError('El ráster no tiene celdas válidas dentro de la cuenca activa.')
    limits = np.iinfo(values.dtype) if values.dtype.kind in 'ui' else np.finfo(values.dtype)
    minimum = float(np.min(values, where=valid, initial=limits.max))
    maximum = float(np.max(values, where=valid, initial=limits.min))
    left, top, width, height = window
    x, dx, _, y, _, dy = _origin(transform, left, top)
    extent = (x, y + height * dy, x + width * dx, y)
    basin._check_cancel(cancelled)
    return RasterData(key, unit, extent, values, valid, weights, minimum, maximum, -dx * dy)


def _nice_width(target):
    if not target:
        return 1.
    scale = 10. ** math.floor(math.log10(target))
    return next(factor * scale for factor in (1, 2, 2.5, 5, 10) if factor * scale >= target)


def _automatic_width(data):
    span = data.maximum - data.minimum
    if not span:
        return 1.
    stride = max(1, math.ceil(data.values.size / 65536))
    sample = data.values.ravel()[::stride][data.valid.ravel()[::stride]]
    if sample.size < 32:
        return _nice_width(span / 10)
    low, high = np.percentile(sample, (2, 98))
    # Keep detail where most of the data lie, while still covering the full
    # observed range with a bounded number of initial columns.
    return _nice_width(max(span / 160, (high - low) / 24))


def _edges(data, width):
    low, high = data.minimum, data.maximum
    if not math.isfinite(width) or width < 0:
        raise ValueError('La amplitud debe ser positiva o cero para usar el modo automático.')
    integer = data.key in _INTEGER
    if width == 0:
        width = _automatic_width(data)
        if integer:
            width = max(1, math.ceil(width))
    # A range smaller than a single requested class also covers signed TPI.
    if low == high or high - low < width:
        return (low, high), width
    if integer and float(width).is_integer():
        # The accumulation includes the cell itself, whereas shade can be zero.
        origin = 1 if data.key == 'accumulation' else 0
        start = origin + math.floor((low - origin) / width) * width
        count = int((high - start) // width) + 1
        if count > MAX_INTERVALS:
            raise ValueError(f'La amplitud genera más de {MAX_INTERVALS} intervalos. '
                             'Elige una amplitud mayor o usa el modo automático.')
        return tuple(start + i * width for i in range(count)) + (high,), width
    return tuple(distribution_edges(low, high, width)), width


def _number(value):
    return format(value, '.12g').replace('.', ',')


def distribution(data, width=0, *, cancelled=lambda: False):
    """Reclassify the in-memory cells. Percentages use only valid surface area."""
    basin._check_cancel(cancelled)
    labels = _CODES.get(data.key)
    if labels:
        codes = sorted(labels)
        breaks = codes[1:]
        width = 0.
    else:
        edges, width = _edges(data, float(width))
        breaks = edges[1:-1]
    area = np.zeros(len(breaks) + 1, dtype=np.float64)
    for block in _blocks(data.values):
        basin._check_cancel(cancelled)
        valid = data.valid[block]
        indices = np.searchsorted(breaks, data.values[block][valid], side='right')
        weights = None if data.weights is None else data.weights[block][valid]
        area += np.bincount(indices, weights=weights, minlength=area.size)
    if data.weights is None:
        area *= data.cell_area_m2
    total = float(area.sum())
    if not math.isfinite(total) or total <= 0:
        raise ValueError('La superficie válida de la cuenca es nula.')
    rows = []
    for i, size in enumerate(area):
        if labels:
            if not size:
                continue
            code = low = high = codes[i]
            label = f'{code} · {labels[code]}'
        else:
            code = None
            low, high = edges[i:i+2]
            upper = high
            if data.key in _INTEGER and float(width).is_integer() and i < len(area) - 1:
                upper -= 1
            label = _number(low) if low == upper else f'{_number(low)} – {_number(upper)}'
        rows.append(DistributionRow(label, float(size / 1e6), float(size * 100 / total), low, high, code))
    basin._check_cancel(cancelled)
    return Distribution(data, tuple(rows), width, bool(labels), total / 1e6,
                        tuple(row.low for row in rows[1:]))
