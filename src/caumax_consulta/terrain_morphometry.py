"""Local terrain metrics on an elevation tile and its surrounding halo."""

import math

import numpy as np


GEOMORPHON_RADIUS = 5
GEOMORPHON_FLAT_DEGREES = 1.0
_NEIGHBOURS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1),
               (1, -1), (1, 0), (1, 1))

# Standard forms by count of negative and positive sight lines (Jasiewicz and
# Stepinski, 2013; GRASS r.geomorphon). Codes 1 to 10 run from flat to pit.
_GEOMORPHON_FORMS = np.array([
    [1, 1, 1, 8, 8, 9, 9, 9, 10],
    [1, 1, 8, 8, 8, 9, 9, 9, 0],
    [1, 4, 6, 6, 7, 7, 9, 0, 0],
    [4, 4, 6, 6, 6, 7, 0, 0, 0],
    [4, 4, 5, 6, 6, 0, 0, 0, 0],
    [3, 3, 5, 5, 0, 0, 0, 0, 0],
    [3, 3, 3, 0, 0, 0, 0, 0, 0],
    [3, 3, 0, 0, 0, 0, 0, 0, 0],
    [2, 0, 0, 0, 0, 0, 0, 0, 0],
], dtype=np.float32)


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Cálculo de ráster morfométrico cancelado.')


def _neighbour(padded, shape, radius, row, col):
    top, left = radius + row, radius + col
    return padded[top:top + shape[0], left:left + shape[1]]


def _relief_index(key, elevation, padded):
    index = np.zeros_like(elevation)
    for row, col in _NEIGHBOURS:
        difference = elevation - _neighbour(padded, elevation.shape, 1, row, col)
        if key == 'tri':
            np.square(difference, out=difference)
        index += difference
    if key == 'tri':
        # Riley's root-sum-of-squares of all eight elevation differences.
        return np.sqrt(index, out=index)
    return index / len(_NEIGHBOURS)


def _curvature(key, elevation, padded, dx, dy):
    nw, n, ne, w, e, sw, s, se = (
        _neighbour(padded, elevation.shape, 1, row, col)
        for row, col in _NEIGHBOURS
    )
    # Central derivatives of the local surface. A south-oriented y axis is
    # consistent for first and cross derivatives and leaves both results invariant.
    gx = (e - w) / (2 * dx)
    gy = (s - n) / (2 * dy)
    gxx = ((e - elevation) + (w - elevation)) / (dx * dx)
    gyy = ((s - elevation) + (n - elevation)) / (dy * dy)
    gxy = ((se - sw) - (ne - nw)) / (4 * dx * dy)
    grad_sq = gx * gx + gy * gy
    with np.errstate(divide='ignore', invalid='ignore'):
        if key == 'profile_curvature':
            change = gxx * gx * gx + 2 * gxy * gx * gy + gyy * gy * gy
            curvature = -change / (grad_sq * np.power(1 + grad_sq, 1.5))
        else:
            change = gxx * gy * gy - 2 * gxy * gx * gy + gyy * gx * gx
            curvature = -change / np.power(grad_sq, 1.5)
    # Where the gradient vanishes and the neighbourhood is complete, use zero
    # as the conventional value because there is no preferred flow direction.
    curvature[(grad_sq <= 1e-16) & np.isfinite(change)] = 0
    return curvature


def _geomorphons(elevation, padded, dx, dy, cancelled):
    positive = np.zeros(elevation.shape, dtype=np.uint8)
    negative = np.zeros_like(positive)
    any_neighbour = np.zeros(elevation.shape, dtype=bool)
    threshold = math.tan(math.radians(GEOMORPHON_FLAT_DEGREES))
    search_distance = GEOMORPHON_RADIUS * min(dx, dy)
    for row, col in _NEIGHBOURS:
        _check_cancelled(cancelled)
        cell_distance = math.hypot(row * dy, col * dx)
        steps = math.floor(search_distance / cell_distance + 1e-12)
        visible = np.ones(elevation.shape, dtype=bool)
        rise = np.zeros_like(elevation)
        fall = np.zeros_like(elevation)
        for step in range(1, steps + 1):
            target = _neighbour(padded, elevation.shape, GEOMORPHON_RADIUS,
                                row * step, col * step)
            visible &= np.isfinite(target)
            any_neighbour |= visible
            tangent = (target - elevation) / (step * cell_distance)
            # atan is monotonic. Comparing the tangents gives the same ternary
            # pattern as comparing the zenith and nadir sight-line angles.
            np.maximum(rise, tangent, out=rise, where=visible)
            np.maximum(fall, -tangent, out=fall, where=visible)
        positive += (rise > threshold) & (rise > fall)
        negative += (fall > threshold) & (fall > rise)
    forms = _GEOMORPHON_FORMS[negative, positive]
    forms[~any_neighbour] = np.nan
    return forms


def _multidirectional_hillshade(elevation, valid, dx, dy):
    from osgeo import gdal

    height, width = elevation.shape
    dem = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Float32)
    dem.SetGeoTransform((0, dx, 0, 0, 0, -dy))
    band = dem.GetRasterBand(1)
    nodata = -99999.0
    band.SetNoDataValue(nodata)
    band.WriteArray(np.where(valid, elevation, nodata).astype(np.float32))
    # GDAL implements the USGS oblique-weighted four-azimuth illumination.
    result = gdal.DEMProcessing('', dem, 'hillshade', format='MEM',
                                multiDirectional=True, computeEdges=True,
                                scale=1, altitude=45, alg='Horn')
    if result is None:
        raise RuntimeError('No se pudo calcular el sombreado multidireccional del MDT.')
    shade = result.ReadAsArray().astype(np.float32)
    shade[shade == 0] = np.nan  # GDAL has valid shade values in [1, 255].
    return shade


def compute_terrain_metric(key, dem, valid, dx, dy, *, cancelled=None):
    """Compute a metric with metre-based cell sizes. Invalid pixels return NaN.

    Include at least one adjacent cell on all sides of interior output tiles,
    or GEOMORPHON_RADIUS for Geomorphons. Mask the basin after calculating the
    terrain metric, since cells outside the divide contribute to its context.
    TRI and TPI are in metres, curvatures in 1/metres, hillshade in [1, 255],
    and Geomorphons are standard terrain-form classes 1–10. Their search uses
    eight directions, five times the shorter cell side, and a 1° flatness angle.
    """
    elevation = np.asarray(dem, dtype=np.float64)
    if (elevation.ndim != 2 or not elevation.size or np.shape(valid) != elevation.shape
            or not math.isfinite(dx) or not math.isfinite(dy) or min(dx, dy) <= 0):
        raise ValueError('El MDT debe ser una matriz con máscara y dimensiones de celda válidas.')
    _check_cancelled(cancelled)
    mask = np.asarray(valid, dtype=bool) & np.isfinite(elevation)
    elevation = np.where(mask, elevation, np.nan)
    if key == 'hillshade':
        metric = _multidirectional_hillshade(elevation, mask, dx, dy)
    elif key == 'geomorphons':
        padded = np.pad(elevation, GEOMORPHON_RADIUS, constant_values=np.nan)
        metric = _geomorphons(elevation, padded, dx, dy, cancelled)
    else:
        padded = np.pad(elevation, 1, constant_values=np.nan)
        if key in ('tri', 'tpi'):
            metric = _relief_index(key, elevation, padded)
        elif key in ('profile_curvature', 'plan_curvature'):
            metric = _curvature(key, elevation, padded, dx, dy)
        else:
            raise ValueError(f'Ráster morfométrico desconocido: {key}')
    _check_cancelled(cancelled)
    metric[~mask] = np.nan
    return metric.astype(np.float32, copy=False)
