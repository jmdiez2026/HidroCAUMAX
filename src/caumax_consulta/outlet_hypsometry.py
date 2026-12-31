"""Altimetric statistics referred to the closure of a free delineated basin."""
from base64 import b64decode
from bisect import bisect_right
import math
import struct


OUTLET_HYPSOMETRY = 'outlet_hypsometry'
PROFILE_HEIGHTS = 'main_course_heights_b64'


def _finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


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
    return math.fsum(.5 * (right - left) * (low + high)
                     for left, right, low, high in zip(x, x[1:], y, y[1:]))


def _projected(curve, fractions, sampled, closure, mean, median, approximate):
    adjusted = [max(height, closure) for height in sampled]
    adjusted[-1] = closure
    maximum = float(adjusted[0])
    mean = min(maximum, max(closure, mean))
    median = min(maximum, max(closure, median))
    relief = maximum - closure
    return dict(
        curve=dict(curve, elevation_m=adjusted, zmin_m=closure, zmax_m=maximum,
                   hi_exact=(mean - closure) / relief if relief else None,
                   auc_approx=_integral([(height - closure) / relief for height in adjusted],
                                        fractions) if relief else None,
                   method=('Aproximación con los cuantiles guardados y Hmín en el cierre.'
                           if approximate else
                           'Cuantiles y estadísticos con Hmín en el cierre y cotas inferiores elevadas a esa cota.')),
        zmean_m=mean, zmedian_m=median, approximate=bool(approximate),
    )


def build_outlet_hypsometry(valid_elevations, area_km2, closure, weights=None):
    """Compute exact statistics on max(z, closure), keeping the full valid area."""
    import numpy as np
    from .hypsometry_data import build_hypsometric_curve
    from .raster_statistics import weighted_summary

    closure = _finite_number(closure)
    elevations = np.asarray(valid_elevations, dtype=np.float64).ravel()
    if closure is None or not elevations.size or not np.isfinite(elevations).all():
        return None
    adjusted = np.maximum(elevations, closure)
    curve = build_hypsometric_curve(adjusted, area_km2, weights=weights)
    mean = float(np.average(adjusted, weights=weights))
    median = (float(np.median(adjusted)) if weights is None
              else weighted_summary(adjusted, weights, mean=mean)['median_mm'])
    return _projected(curve, curve['fraction'], curve['elevation_m'], closure, mean, median, False)


def _mean_adjustment(fractions, sampled, closure):
    """Integrate the positive part of the linear closure-minus-quantile profile."""
    differences = [closure - height for height in sampled]
    integral = 0.
    for left, right, a, b in zip(fractions, fractions[1:], differences, differences[1:]):
        if b > 0:
            width = right - left
            if a < 0:
                width *= b / (b - a)
            integral += .5 * width * (max(0., a) + b)
    return integral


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
        fractions = list(map(float, curve['fraction']))
        sampled = list(map(float, curve['elevation_m']))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if (len(sampled) != len(fractions) or len(fractions) < 2
            or fractions[0] != 0. or fractions[-1] != 1.
            or not all(a < b for a, b in zip(fractions, fractions[1:]))
            or not all(map(math.isfinite, sampled))
            or not all(a >= b for a, b in zip(sampled, sampled[1:]))):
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
        right = bisect_right(fractions, .5)
        left = right - 1
        weight = (.5 - fractions[left]) / (fractions[right] - fractions[left])
        median = sampled[left] + weight * (sampled[right] - sampled[left])
    return _projected(curve, fractions, sampled, closure, mean, median, approximate)


def recover_altimetry(task, analysis, dem_path, d8_path):
    """Recover the outlet statistics and any missing observed curve from the active MDT."""
    from . import basin as b
    from .basin_morphology import _grid, _terrain_window
    from .hypsometry_data import build_hypsometric_curve

    cancelled = task.isCanceled
    d8 = b._open_raster(d8_path, 'direcciones D8')
    dem = b._open_raster(dem_path, 'elevaciones')
    inside, window, weights, outlet, _ = _grid(d8, dem, analysis, cancelled)
    halo, valid, _ = _terrain_window(dem, inside, window, cancelled)
    elevations = halo[1:-1, 1:-1]
    row, col = divmod(outlet, inside.shape[1])
    closure = float(elevations[row, col])
    b._check_cancel(cancelled)
    elevations = elevations[valid]
    weights = weights[valid] if weights is not None else None
    area = analysis.area_m2 / 1e6
    adjusted = build_outlet_hypsometry(elevations, area, closure, weights)
    observed = None
    if not analysis.diagnostics.get('hypsometric_curve'):
        observed = build_hypsometric_curve(elevations, area, analysis.values.get('hypsometric'), weights)
    b._check_cancel(cancelled)
    return adjusted, observed
