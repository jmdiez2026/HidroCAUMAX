"""Area-weighted comparison of two precomputed P₀ rasters on the MDT grid."""
import math

import numpy as np
from osgeo import gdal

from .basin import _geotransform, _open_raster, _read, _spatial_reference
from .basin_hydrology import _basin, _check, basin_fingerprint
from .burn_po import scenario_geometry
from .clc2000 import _polygons
from .internal_po import _Weights, _aligned, _origin, _windows


class _Zone:
    """Keep the area distribution of B − A so tolerance changes need no GIS work."""

    def __init__(self, shape, area):
        self.mask = np.empty(shape, dtype=bool)
        self._area = area
        self._initial = self._supervised = 0.
        self._blocks = []

    def add(self, window, weights, a, b, delta):
        inside = weights > 0
        self.mask[window] = inside
        common = inside & np.isfinite(delta)
        if not common.any():
            return
        w = weights[common]
        self._initial += float(np.sum(a[common] * w))
        self._supervised += float(np.sum(b[common] * w))
        changes, groups = np.unique(delta[common], return_inverse=True)
        self._blocks.append((changes, np.bincount(groups, weights=w)))

    def finish(self):
        if self._blocks:
            values, weights = zip(*self._blocks)
            self._changes, groups = np.unique(np.concatenate(values), return_inverse=True)
            areas = np.bincount(groups, weights=np.concatenate(weights))
            self._cumulative = np.r_[0., np.cumsum(areas)]
        else:
            self._changes = np.empty(0, dtype=np.float32)
            self._cumulative = np.zeros(1)
        self._blocks.clear()

    def stats(self, tolerance_mm):
        if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
            raise ValueError('La tolerancia debe ser finita y no negativa.')
        # Both endpoints of the tolerance interval belong to the stable class.
        threshold = np.float32(tolerance_mm)
        lower = self._changes.searchsorted(-threshold, side='left')
        upper = self._changes.searchsorted(threshold, side='right')
        areas = self._cumulative
        valid = float(areas[-1])
        initial = self._initial / valid if valid else None
        supervised = self._supervised / valid if valid else None
        result = dict(area_ha=self._area / 1e4, valid_ha=valid / 1e4,
                      coverage_pct=min(100., 100 * valid / self._area),
                      initial_mm=initial, supervised_mm=supervised,
                      difference_mm=supervised - initial if valid else None)
        for key, size in (('loss', areas[lower]), ('stable', areas[upper] - areas[lower]),
                          ('gain', valid - areas[upper])):
            result[key + '_ha'] = float(size) / 1e4
            result[key + '_pct'] = 100 * float(size) / valid if valid else None
        return result


def _read_mm(dataset, window):
    band = dataset.GetRasterBand(1)
    values = _read(band, *window)
    valid = np.isfinite(values)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= values != nodata
    if not (band.GetMaskFlags() & (gdal.GMF_ALL_VALID | gdal.GMF_NODATA)):
        valid &= _read(band.GetMaskBand(), *window) != 0
    scale, offset = band.GetScale(), band.GetOffset()
    scale = 1. if scale is None else scale
    offset = 0. if offset is None else offset
    if not math.isfinite(scale) or not math.isfinite(offset):
        raise ValueError('La escala o el desplazamiento del ráster de P₀ no es válido.')
    mm = (values * scale + offset).astype(np.float32, copy=False)
    mm[~valid | ~np.isfinite(mm) | (mm < 0)] = np.nan
    return mm


def _grid(dataset, label, reference, analysis, fingerprint):
    gt = _geotransform(dataset, label)
    if (dataset.RasterCount != 1 or not reference.IsSame(_spatial_reference(dataset, label))
            or not math.isclose(gt[1], analysis.cell_width)
            or not math.isclose(-gt[5], analysis.cell_height)):
        raise ValueError(f'El ráster de {label} debe tener una banda y compartir CRS y resolución con el MDT.')
    source = dataset.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT')
    if source and source != fingerprint:
        raise ValueError(f'El ráster de {label} pertenece a otra cuenca.')
    return gt, dataset.RasterXSize, dataset.RasterYSize


def _subgrid(gt, factor):
    return (gt[0], gt[1] / factor, 0., gt[3], 0., gt[5] / factor)


def _fire_weights(burned, ref, gt):
    # A 20 m Sentinel grid and a 25 m MDT often share an exact 5 m grid.
    # Use it only when every segment follows its lines. Otherwise keep
    # exact OGR intersections for partial cells, including reprojected fires.
    for factor in range(1, 6):
        finer = _subgrid(gt, factor)
        if _aligned(burned, finer):
            return _Weights(burned, ref, finer), factor
    return _Weights(burned, ref, gt), 1


def build_comparison(rasters, analysis, scenario, *, cancelled=lambda: False):
    """Load both images and compute means only on their common valid surface.

    A cell crossed by the fire perimeter contributes its raster value to both
    zones, weighted by the actual area on each side of the perimeter.
    """
    _check(cancelled)
    basin, ref, area = _basin(analysis)
    fingerprint = basin_fingerprint(analysis)
    perimeter = scenario_geometry(scenario, analysis)
    burned = _polygons(perimeter.Intersection(basin)) if not perimeter.IsEmpty() else perimeter
    burned_area = min(area, burned.GetArea())
    _check(cancelled)
    first = second = None
    try:
        first = _open_raster(rasters.initial, 'P₀ inicial')
        second = _open_raster(rasters.supervised, 'P₀ supervisado')
        gt, width, height = _grid(first, 'P₀ inicial', ref, analysis, fingerprint)
        if _grid(second, 'P₀ supervisado', ref, analysis, fingerprint) != (gt, width, height):
            raise ValueError('Los rásteres de P₀ no comparten la misma malla.')

        shape = (height, width)
        initial = np.empty(shape, dtype=np.float32)
        supervised = np.empty_like(initial)
        difference = np.empty_like(initial)
        whole = _Weights(basin, ref, gt)
        zones = {'Cuenca': _Zone(shape, area)}
        if burned_area:
            zones['Zona quemada'] = _Zone(shape, burned_area)
            if burned_area < area:
                fire, factor = _fire_weights(burned, ref, gt)
        if burned_area < area:
            zones['Resto de cuenca'] = _Zone(shape, area - burned_area)

        for x, y, w, h in _windows(width, height):
            _check(cancelled)
            block = (x, y, w, h)
            window = np.s_[y:y+h, x:x+w]
            origin = _origin(gt, x, y)
            weights = whole.block(origin, w, h, cancelled)
            a, b = _read_mm(first, block), _read_mm(second, block)
            a[weights == 0] = b[weights == 0] = np.nan
            delta = b - a
            initial[window], supervised[window], difference[window] = a, b, delta
            zones['Cuenca'].add(window, weights, a, b, delta)
            if burned_area == area:
                zones['Zona quemada'].add(window, weights, a, b, delta)
            elif burned_area:
                part = fire.block(_subgrid(origin, factor), w * factor, h * factor, cancelled)
                if factor > 1:
                    part = part.reshape(h, factor, w, factor).sum(axis=(1, 3))
                part = np.minimum(weights, part)
                zones['Zona quemada'].add(window, part, a, b, delta)
                weights = weights - part
            if burned_area < area:
                zones['Resto de cuenca'].add(window, weights, a, b, delta)
    finally:
        first = second = None
    for zone in zones.values():
        _check(cancelled)
        zone.finish()
    return dict(initial=initial, supervised=supervised, difference=difference, gt=gt, zones=zones)
