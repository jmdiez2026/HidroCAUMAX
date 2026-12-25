"""Areas and map samples of the same Geomorphons used by the raster tool."""
from dataclasses import dataclass
import math

import numpy as np

from . import basin
from .terrain_morphometry import GEOMORPHON_FLAT_DEGREES, GEOMORPHON_RADIUS
from .terrain_raster_products import LANDFORMS, LANDFORM_COLORS, _compute_block


GEOMORPHONS = 'Geomorphons'


@dataclass
class Geomorphons:
    area: np.ndarray
    image: np.ndarray
    name = GEOMORPHONS

    @property
    def valid_m2(self):
        return float(self.area.sum())

    @classmethod
    def empty(cls, shape):
        return cls(np.zeros(len(LANDFORMS)), np.zeros(shape, dtype=np.uint8))


def scale_description(analysis):
    from .morphology_charts import fmt

    distance = GEOMORPHON_RADIUS * min(analysis.cell_width, analysis.cell_height)
    return (f'Ocho direcciones · radio {fmt(distance)} m ({GEOMORPHON_RADIUS} celdas)'
            f' · umbral de planitud {fmt(GEOMORPHON_FLAT_DEGREES)}°.')


def calculate_forms(analysis, dem_path, d8_path, cancelled):
    from .basin_morphology import _grid

    dem = basin._open_raster(dem_path, 'elevaciones')
    d8 = basin._open_raster(d8_path, 'direcciones D8')
    inside, window, weights, _, grid = _grid(d8, dem, analysis, cancelled)
    height, width = inside.shape
    left, top = window[:2]
    dx, dy = grid[2:]
    stride = max(1, math.ceil(max(inside.shape) / 1000))
    tile = max(1, 512 // stride) * stride
    result = Geomorphons.empty(((height + stride - 1) // stride, (width + stride - 1) // stride))
    transform = basin._geotransform(dem, 'MDT')
    for row in range(0, height, tile):
        for col in range(0, width, tile):
            basin._check_cancel(cancelled)
            region = np.s_[row:row + tile, col:col + tile]
            mask = inside[region]
            if not mask.any():
                continue
            rows, cols = mask.shape
            values = _compute_block('geomorphons', dem, d8, transform,
                                    (left + col, top + row, cols, rows), mask, cancelled)
            valid = np.isfinite(values) & (values >= 1) & (values <= len(LANDFORMS))
            codes = np.zeros(mask.shape, dtype=np.uint8)
            codes[valid] = values[valid]
            mass = weights[region][valid] if weights is not None else None
            area = np.bincount(codes[valid], weights=mass, minlength=len(LANDFORMS) + 1)[1:]
            result.area += area if mass is not None else area * (dx * dy)
            result.image[row//stride:(row+rows+stride-1)//stride,
                         col//stride:(col+cols+stride-1)//stride] = codes[::stride, ::stride]
    return result
