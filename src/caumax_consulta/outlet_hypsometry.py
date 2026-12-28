"""Altimetric statistics referred to the closure of a free delineated basin."""
from base64 import b64decode
import math
import struct

import numpy as np

from .course_terrain import PROFILE_HEIGHTS
from .hypsometry_data import _finite_number, build_hypsometric_curve
from .raster_statistics import weighted_summary


OUTLET_HYPSOMETRY = 'outlet_hypsometry'


def outlet_elevation(diagnostics):
    """Read the closing-cell elevation, with the old profile as a fallback."""
    value = diagnostics.get('main_outlet_z_m')
    if type(value) in (int, float) and math.isfinite(value):
        return value
    packed = diagnostics.get(PROFILE_HEIGHTS)
    if isinstance(packed, str):
        try:
            value, = struct.unpack('<d', b64decode(packed[:12], validate=True)[:8])
        except (ValueError, struct.error):
            return None
        if math.isfinite(value):
            return value
    return None


def _integral(y, x):
    integrate = getattr(np, 'trapezoid', None) or np.trapz
    return float(integrate(y, x))


def _projected(curve, fractions, sampled, closure, mean, median, approximate):
    adjusted = np.maximum(sampled, closure)
    adjusted[-1] = closure
    maximum = float(adjusted[0])
    mean = min(maximum, max(closure, mean))
    median = min(maximum, max(closure, median))
    relief = maximum - closure
    return dict(
        curve=dict(curve, elevation_m=adjusted.tolist(), zmin_m=closure, zmax_m=maximum,
                   hi_exact=(mean - closure) / relief if relief else None,
                   auc_approx=_integral((adjusted - closure) / relief, fractions) if relief else None,
                   method=('Aproximación con los cuantiles guardados y Hmín en el cierre.'
                           if approximate else
                           'Cuantiles y estadísticos con Hmín en el cierre y cotas inferiores elevadas a esa cota.')),
        zmean_m=mean, zmedian_m=median, approximate=bool(approximate),
    )


def build_outlet_hypsometry(valid_elevations, area_km2, closure, weights=None):
    """Compute exact statistics on max(z, closure), keeping the full valid area."""
    closure = _finite_number(closure)
    elevations = np.asarray(valid_elevations, dtype=np.float64).ravel()
    if closure is None or not elevations.size or not np.isfinite(elevations).all():
        return None
    adjusted = np.maximum(elevations, closure)
    curve = build_hypsometric_curve(adjusted, area_km2, weights=weights)
    mean = float(np.average(adjusted, weights=weights))
    median = (float(np.median(adjusted)) if weights is None
              else weighted_summary(adjusted, weights, mean=mean)['median_mm'])
    return _projected(curve, np.asarray(curve['fraction']), np.asarray(curve['elevation_m']),
                      closure, mean, median, False)


def _mean_adjustment(fractions, sampled, closure):
    """Integrate the positive part of the linear closure-minus-quantile profile."""
    differences = closure - sampled
    positive = np.maximum(differences, 0)
    widths = np.diff(fractions)
    pieces = .5 * widths * (positive[:-1] + positive[1:])
    crossing = (differences[:-1] < 0) & (differences[1:] > 0)
    if crossing.any():
        pieces[crossing] *= differences[1:][crossing] / np.diff(differences)[crossing]
    return float(pieces.sum())


def outlet_hypsometry(analysis):
    """Use stored exact projection or estimate the floor change from legacy quantiles."""
    diagnostics = getattr(analysis, 'diagnostics', {}) or {}
    saved = diagnostics.get(OUTLET_HYPSOMETRY)
    if isinstance(saved, dict) and isinstance(saved.get('curve'), dict):
        return saved
    closure = outlet_elevation(diagnostics)
    curve = diagnostics.get('hypsometric_curve')
    if closure is None or not isinstance(curve, dict):
        return None
    try:
        fractions = np.asarray(curve['fraction'], dtype=float)
        sampled = np.asarray(curve['elevation_m'], dtype=float)
    except (KeyError, TypeError, ValueError):
        return None
    if (fractions.ndim != 1 or sampled.shape != fractions.shape or len(fractions) < 2
            or fractions[0] != 0. or fractions[-1] != 1.
            or not np.all(np.diff(fractions) > 0.)
            or not np.isfinite(sampled).all() or not np.all(np.diff(sampled) <= 0.)):
        return None
    if closure >= sampled[0]:
        return _projected(curve, fractions, sampled, closure, closure, closure, False)
    values = getattr(analysis, 'values', {}) or {}
    mean = _finite_number(values.get('zmean_m'))
    median = _finite_number(values.get('zmedian_m'))
    approximate = mean is None or median is None or sampled[-1] < closure
    if mean is None:
        mean = _integral(sampled, fractions)
    mean += _mean_adjustment(fractions, sampled, closure)
    if median is None:
        median = float(np.interp(.5, fractions, sampled))
    return _projected(curve, fractions, sampled, closure, mean, median, approximate)


def recover_outlet_hypsometry(task, analysis, dem_path, d8_path):
    """Recover exact legacy statistics in a worker using the active footprint."""
    from . import basin as b
    from .basin_morphology import _grid, _terrain_window

    cancelled = task.isCanceled
    d8 = b._open_raster(d8_path, 'direcciones D8')
    dem = b._open_raster(dem_path, 'elevaciones')
    inside, window, weights, outlet, _ = _grid(d8, dem, analysis, cancelled)
    halo, valid, _ = _terrain_window(dem, inside, window, cancelled)
    elevations = halo[1:-1, 1:-1]
    row, col = divmod(outlet, inside.shape[1])
    closure = float(elevations[row, col])
    b._check_cancel(cancelled)
    result = build_outlet_hypsometry(elevations[valid], analysis.area_m2 / 1e6, closure,
                                     weights[valid] if weights is not None else None)
    b._check_cancel(cancelled)
    return result
