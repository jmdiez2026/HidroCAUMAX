"""Per-cell drainage metrics on the native, aligned Esri D8 grid."""

import math

import numpy as np

from .basin import DIRECTIONS, _VALID_CODES
from .dem_hydrology import _flow_accumulation_data, _require_accumulation_memory


def _slope(dem, elevation_valid, directions, flow_valid, dx, dy, check_cancel):
    rows, cols = dem.shape
    result = np.full(dem.shape, np.nan, dtype=np.float32)
    for upstream_dc, upstream_dr, code in DIRECTIONS:
        check_cancel()
        dc, dr = -upstream_dc, -upstream_dr
        source = (slice(max(0, -dr), min(rows, rows - dr)),
                  slice(max(0, -dc), min(cols, cols - dc)))
        receiver = (slice(max(0, dr), min(rows, rows + dr)),
                    slice(max(0, dc), min(cols, cols + dc)))
        matching = ((directions[source] == code) & flow_valid[source]
                    & elevation_valid[source] & elevation_valid[receiver])
        difference = dem[source][matching].astype(np.float64) - dem[receiver][matching]
        distance = math.hypot(dc * dx, dr * dy)
        result[source][matching] = np.maximum(0., difference) * (100. / distance)
    return result


def compute_drainage_metric(key, dem, valid, directions, dx, dy, *, cancelled=None, basin_mask=None):
    """Return slope (%), Esri direction codes, or inclusive contributing cells.

    Non-basin cells are returned as NaN. Direction 0 represents a valid
    terminal and has no slope. Direction 255 and non-finite codes are NoData.
    A slope follows the active D8 edge on the original DEM. Upslope or flat
    edges in the prepared network give zero, and missing elevations give NaN.
    Drainage topology and counts depend on pointer validity, independently
    from elevation validity. The basin mask limits the contributing cells.
    """
    cancelled = cancelled or (lambda: False)

    def check_cancel():
        if cancelled():
            raise InterruptedError('Cálculo del ráster de drenaje cancelado.')

    check_cancel()
    dem = np.asarray(dem)
    valid = np.asarray(valid, dtype=bool)
    directions = np.asarray(directions)
    if dem.ndim != 2 or directions.shape != dem.shape or valid.shape != dem.shape:
        raise ValueError('El MDT y las direcciones de drenaje deben compartir la misma malla.')
    flow_valid = np.isfinite(directions) & (directions != 255)
    if basin_mask is not None:
        basin_mask = np.asarray(basin_mask, dtype=bool)
        if basin_mask.shape != dem.shape:
            raise ValueError('La máscara de la cuenca no comparte la malla de drenaje.')
        flow_valid &= basin_mask
    if key != 'accumulation' and np.any(flow_valid & ~np.isin(directions, tuple(_VALID_CODES))):
        raise ValueError('Las direcciones contienen un código D8 desconocido.')

    if key == 'slope':
        if not (math.isfinite(dx) and math.isfinite(dy) and dx > 0 and dy > 0):
            raise ValueError('La resolución del MDT debe estar expresada en metros positivos.')
        result = _slope(dem, valid & np.isfinite(dem), directions, flow_valid, dx, dy, check_cancel)
    elif key == 'direction':
        result = np.full(dem.shape, np.nan, dtype=np.float32)
        result[flow_valid] = directions[flow_valid]
    elif key == 'accumulation':
        _require_accumulation_memory(directions.size, 32)
        counts = _flow_accumulation_data(directions, flow_valid, cancelled)
        result = counts.astype(np.float64)
        result[~flow_valid] = np.nan
    else:
        raise ValueError(f'Ráster de drenaje desconocido: {key}.')
    check_cancel()
    return result
