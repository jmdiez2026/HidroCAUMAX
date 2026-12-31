"""Area by elevation class between the observed or outlet-referenced limits."""

from decimal import Decimal
import math

import numpy as np


_MAX_INTERVALS = 4096


def initial_interval(minimum, maximum):
    """Choose a conventional contour step close to twelve bands."""
    if minimum is None or maximum is None or maximum <= minimum:
        return 1.
    target = max(.1, (maximum - minimum) / 12.)
    magnitude = 10. ** math.floor(math.log10(target))
    step = min((magnitude * n for n in (1, 2, 2.5, 5, 10)), key=lambda k: abs(k - target))
    return min(2000., max(.1, round(step, 1)))


def altitude_edges(minimum, maximum, interval):
    """Use full-width classes from the minimum and end exactly at the maximum.

    Interior limits are decimal to keep observations on class boundaries.
    The last class includes its upper limit and may be narrower.
    """
    if not (math.isfinite(minimum) and math.isfinite(maximum) and minimum <= maximum):
        raise ValueError('El rango de la distribución no es válido.')
    if not math.isfinite(interval) or interval < 0:
        raise ValueError('La amplitud debe ser positiva o cero para usar el modo automático.')
    if minimum == maximum:
        return (minimum, maximum)
    if interval == 0:
        return tuple(np.unique(np.linspace(minimum, maximum, 13)))
    start = Decimal(str(minimum))
    step = Decimal(str(interval))
    count = math.ceil((Decimal(str(maximum)) - start) / step)
    if count > _MAX_INTERVALS:
        raise ValueError(f'La amplitud genera más de {_MAX_INTERVALS} intervalos. '
                         'Elige una amplitud mayor o usa el modo automático.')
    interior = (float(start + index * step) for index in range(1, count))
    edges = (minimum, *interior, maximum)
    if any(left >= right for left, right in zip(edges, edges[1:])):
        raise ValueError('No se pueden representar los límites con esa amplitud.')
    return edges


def interval_areas(elevation, interval, *, weights=None, cell_area=1., altitude_floor=None):
    values = np.asarray(elevation, dtype=np.float64).ravel()
    valid = np.isfinite(values)
    if weights is not None:
        weights = np.asarray(weights, dtype=np.float64).ravel()
        valid &= np.isfinite(weights) & (weights > 0)
        weights = weights[valid]
    values = values[valid]
    if not values.size:
        return ()
    if altitude_floor is not None:
        np.maximum(values, altitude_floor, out=values)
    minimum = float(values.min()) if altitude_floor is None else float(altitude_floor)
    edges = altitude_edges(minimum, float(values.max()), interval)
    area = np.histogram(values, bins=edges, weights=weights)[0].astype(float)
    if weights is None:
        area *= cell_area
    valid_area = float(area.sum())
    return tuple((float(lower), float(upper), float(mass) / 1e6, float(100 * mass / valid_area))
                 for lower, upper, mass in zip(edges, edges[1:], area))


def read_interval_areas(task, analysis, dem_path, d8_path, interval, altitude_floor):
    """Use the native cells and area weighting of the active delineation."""
    from . import basin as b
    from .basin_morphology import _grid, _terrain_window

    cancelled = task.isCanceled
    d8 = b._open_raster(d8_path, 'direcciones D8')
    dem = b._open_raster(dem_path, 'elevaciones')
    inside, window, weights, _, grid = _grid(d8, dem, analysis, cancelled)
    halo, valid, _ = _terrain_window(dem, inside, window, cancelled)
    b._check_cancel(cancelled)
    result = interval_areas(
        halo[1:-1, 1:-1][valid], interval,
        weights=weights[valid] if weights is not None else None,
        cell_area=grid[2] * grid[3], altitude_floor=altitude_floor)
    b._check_cancel(cancelled)
    return result
