"""Read-only, simultaneous-start playback on the active Esri-D8 graph."""
from dataclasses import dataclass, field
import math

import numpy as np
from osgeo import gdal, osr

from . import basin as _basin
from .crop_buffer_view import _rasterize_basin_mask
from .grid import cell_at_point
from .terrain_surface import surface_window


_TERRAIN_POINTS = 48


def _band_data(band, window):
    values = _basin._read(band, *window)
    valid = np.isfinite(values)
    nodata = band.GetNoDataValue()
    if nodata is not None:
        valid &= values != nodata
    if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
        valid &= _basin._read(band.GetMaskBand(), *window) != 0
    return values, valid


def _flow_tree(directions, valid, outlet, dx, dy, cancelled):
    """Build centre distances and downstream links for the outlet's ancestors."""
    height, width = directions.shape
    if not valid.ravel()[outlet] or directions.ravel()[outlet] not in _basin._VALID_CODES:
        raise ValueError('La celda de cierre no tiene una dirección D8 válida.')
    downstream = np.full(directions.size, -1, dtype=np.int32)
    skips = np.full_like(downstream, -1)
    distances = np.full(directions.size, -1., dtype=np.float64)
    downstream[outlet] = skips[outlet] = outlet
    distances[outlet] = 0.
    frontier = np.array([outlet], dtype=np.int32)
    offsets = [(dc, dr, code, math.hypot(dc * dx, dr * dy))
               for dc, dr, code in _basin.DIRECTIONS]
    depth = 1
    while frontier.size:
        _basin._check_cancel(cancelled)
        row, col = np.divmod(frontier, width)
        tributaries = []
        for dc, dr, code, length in offsets:
            nr, nc = row + dr, col + dc
            inside = (0 <= nr) & (nr < height) & (0 <= nc) & (nc < width)
            nr, nc = nr[inside], nc[inside]
            flows_in = valid[nr, nc] & (directions[nr, nc] == code)
            child = nr[flows_in] * width + nc[flows_in]
            if not child.size:
                continue
            if np.any(distances[child] >= 0):
                raise ValueError('La red de direcciones D8 contiene un ciclo en la cuenca.')
            parent = frontier[inside][flows_in]
            downstream[child] = parent
            distances[child] = distances[parent] + length
            tributaries.append(child)
        if not tributaries:
            break
        frontier = np.concatenate(tributaries)
        # A cell at depth d skips to d minus its lowest set bit. These
        # disjoint power-of-two intervals speed seeking with one link per cell.
        skips[frontier] = downstream[frontier]
        span = depth & -depth
        while span > 1:
            skips[frontier] = skips[skips[frontier]]
            span >>= 1
        depth += 1
    _basin._check_cancel(cancelled)
    return downstream, skips, distances


def _representative_origins(eligible, distances, weights, limit):
    """Sample spatial strata of disjoint cells; retain every stratum's weight."""
    count = len(eligible)
    origin_distances = distances[eligible]
    longest = int(np.argmax(origin_distances))
    max_distance = float(origin_distances[longest])
    if count <= limit:
        sizes = np.ones(count) if weights is None else weights[eligible]
        return eligible, sizes, max_distance
    bins = np.arange(limit + 1, dtype=np.int64) * count // limit
    representatives = eligible[(bins[:-1] + bins[1:]) // 2]
    # Keep the farthest eligible origin visible through the last part of playback.
    representatives[np.searchsorted(bins, longest, side='right') - 1] = eligible[longest]
    sizes = (np.diff(bins).astype(np.float64) if weights is None
             else np.add.reduceat(weights[eligible], bins[:-1]))
    return representatives, sizes, max_distance


def _terrain_samples(elevations, valid, transform, outlet):
    """Keep the original endpoints and a valid centre when sampling relief."""
    height, width = elevations.shape
    anchor = outlet if valid.flat[outlet] else int(np.argmax(valid))
    anchor_row, anchor_col = divmod(anchor, width)

    def axis(size, centre):
        indexes = np.linspace(0, size - 1, min(size, _TERRAIN_POINTS), dtype=np.intp)
        if centre not in indexes:
            nearest = int(np.argmin(np.abs(indexes[1:-1] - centre))) + 1
            indexes[nearest] = centre
            indexes.sort()
        return indexes

    rows, cols = axis(height, anchor_row), axis(width, anchor_col)
    sample = np.ix_(rows, cols)
    x, dx, _, y, _, dy = transform
    z = elevations[sample]
    z[~valid[sample]] = np.nan
    return x + (cols + .5) * dx, y + (rows + .5) * dy, z


def _surface_centres(mask, transform, crs_wkt, geometry_wkb):
    """Use the same GDAL cell-centre inclusion as the hypsometric overlay."""
    height, width = mask.shape
    raster = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    if raster is None:
        raise ValueError('No se puede preparar la máscara de la divisoria activa.')
    raster.SetGeoTransform(transform)
    raster.SetProjection(crs_wkt)
    _rasterize_basin_mask(raster, geometry_wkb, crs_wkt)
    return _basin._read(raster.GetRasterBand(1)) != 0


def _merge_coincident(positions, fractions, weights):
    """Combine visual weights on the same point and downstream edge."""
    if positions.size < 2:
        return positions, fractions, weights
    # Ignore numerical noise at equal travel distances, retaining an actual
    # interpolation on the edge for the representative point.
    stations = np.rint(fractions * 1e8).astype(np.int32)
    order = np.lexsort((stations, positions))
    edges = positions[order]
    stations = stations[order]
    groups = np.r_[0, 1 + np.flatnonzero((edges[1:] != edges[:-1])
                                         | (stations[1:] != stations[:-1]))]
    if groups.size == positions.size:
        return positions, fractions, weights
    representatives = order[groups]
    return positions[representatives], fractions[representatives], np.add.reduceat(weights[order], groups)


@dataclass(frozen=True)
class FlowAnimationData:
    crs_wkt: str
    cell_count: int
    max_distance_m: float
    outlet_x: float
    outlet_y: float
    terrain: tuple = field(repr=False)
    _raster_width: int = field(repr=False)
    _transform: tuple = field(repr=False)
    _downstream: np.ndarray = field(repr=False)
    _skips: np.ndarray = field(repr=False)
    _distances: np.ndarray = field(repr=False)
    _origins: np.ndarray = field(repr=False)
    _weights: np.ndarray = field(repr=False)

    def frame(self, progress):
        """Return parallel x/y/weight arrays for the requested visual advance."""
        return self.frame_with_direction(progress)[:3]

    def frame_with_direction(self, progress):
        """Return frame coordinates, weights and native D8 receiver vectors."""
        progress = float(progress)
        if not math.isfinite(progress) or not 0 <= progress <= 1:
            raise ValueError('El avance de la animación debe estar entre 0 y 1.')
        remaining = self._distances[self._origins] - progress * self.max_distance_m
        if progress == 0:
            return self._coordinates(self._origins, 0., self._weights.copy())

        moving = remaining > 0
        remaining = remaining[moving]
        positions = self._origins[moving]
        while positions.size:
            parent = self._downstream[positions]
            need_more = self._distances[parent] >= remaining
            if not np.any(need_more):
                break
            jumps = self._skips[positions[need_more]]
            positions[need_more] = np.where(self._distances[jumps] >= remaining[need_more],
                                            jumps, parent[need_more])
        parent = self._downstream[positions]
        start = self._distances[positions]
        fraction = (start - remaining) / (start - self._distances[parent])
        points = _merge_coincident(positions, fraction, self._weights[moving])
        return self._coordinates(*points)

    def _coordinates(self, positions, fraction, weights):
        row, col = np.divmod(positions, self._raster_width)
        next_row, next_col = np.divmod(self._downstream[positions], self._raster_width)
        x, dx, _, y, _, dy = self._transform
        east = (next_col - col) * dx
        north = (next_row - row) * dy
        return (x + (col + .5) * dx + fraction * east,
                y + (row + .5) * dy + fraction * north, weights, east, north)


def load_flow_animation(directions_path, dem_path, analysis, *, max_particles=6000,
                        max_elevation_m=None, cancelled=lambda: False):
    """Read the active grids and prepare visual routes without writing any result.

    The optional altitude is applied only to origins; a route can then cross
    cells at any altitude on the way to the same outlet.
    """
    try:
        limit = int(max_particles)
        ceiling = float(max_elevation_m) if max_elevation_m is not None else None
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Los parámetros de la animación D8 no son válidos.') from error
    if limit < 1 or (ceiling is not None and not math.isfinite(ceiling)):
        raise ValueError('Los parámetros de la animación D8 no son válidos.')
    directions_ds = dem_ds = None
    try:
        _basin._check_cancel(cancelled)
        directions_ds = _basin._open_raster(directions_path, 'direcciones')
        dem_ds = _basin._open_raster(dem_path, 'MDT')
        transform, reference = _basin._aligned(directions_ds, dem_ds, same_dimensions=False)
        expected_crs = osr.SpatialReference()
        if expected_crs.ImportFromWkt(analysis.crs_wkt) != 0:
            raise ValueError('La cuenca activa no tiene un CRS válido.')
        expected_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        dx, dy = transform[1], transform[5]
        x, y = analysis.outlet_x, analysis.outlet_y
        cols, rows = directions_ds.RasterXSize, directions_ds.RasterYSize
        cell = cell_at_point(x, y, transform[0], transform[3] + rows * dy,
                             transform[0] + cols * dx, transform[3], cols, rows)
        tolerance = min(dx, -dy) * 1e-6
        if (not reference.IsSame(expected_crs) or not all(
                math.isclose(actual, expected, rel_tol=0., abs_tol=tolerance)
                for actual, expected in ((cell.x, x), (cell.y, y), (dx, analysis.cell_width),
                                         (-dy, analysis.cell_height)))):
            raise ValueError('La malla de direcciones no coincide con la cuenca activa.')

        flow_band = directions_ds.GetRasterBand(1)
        smoothed = (getattr(analysis, 'diagnostics', {}).get('terrain_weighting')
                    == 'exact_polygon_cell_overlap')
        if smoothed:
            mask, window, _, _, area_weights, _, _ = surface_window(
                dem_ds, analysis.geometry_wkb, (x, y), cancelled, lambda _: None)
            weights = area_weights.ravel() / (dx * -dy)
        else:
            mask, window, count, _ = _basin._visit_upstream(
                flow_band, cell.row, cell.col, cancelled, lambda _: None)
            if count != analysis.cell_count:
                raise ValueError('Las direcciones D8 ya no coinciden con la cuenca activa.')
            weights = None
        xoff, yoff, width, height = window
        if width * height > np.iinfo(np.int32).max:
            raise ValueError('La malla de la cuenca supera el tamaño admitido por la animación D8.')
        if any(xoff + width > dataset.RasterXSize or yoff + height > dataset.RasterYSize
               for dataset in (directions_ds, dem_ds)):
            raise ValueError('El MDT y las direcciones D8 deben cubrir toda la cuenca activa.')
        outlet = (cell.row - yoff) * width + cell.col - xoff
        if not (yoff <= cell.row < yoff + height and xoff <= cell.col < xoff + width):
            raise ValueError('El cierre queda fuera de la divisoria activa.')
        directions, valid = _band_data(flow_band, window)
        valid &= mask != 0
        downstream, skips, distances = _flow_tree(directions, valid, outlet, dx, dy, cancelled)
        _basin._check_cancel(cancelled)

        crs_wkt = reference.ExportToWkt()
        local_transform = (transform[0] + xoff * dx, dx, 0.,
                           transform[3] + yoff * dy, 0., dy)
        inside = (_surface_centres(mask, local_transform, crs_wkt, analysis.geometry_wkb)
                  if smoothed else mask != 0)
        _basin._check_cancel(cancelled)
        dem_band = dem_ds.GetRasterBand(1)
        elevations, valid_heights = _band_data(dem_band, window)
        scale, offset = dem_band.GetScale(), dem_band.GetOffset()
        scale, offset = (1. if scale is None else float(scale),
                         0. if offset is None else float(offset))
        if not math.isfinite(scale) or not math.isfinite(offset):
            raise ValueError('La escala de alturas del MDT no es válida.')
        elevations = elevations.astype(np.float64, copy=False)
        with np.errstate(over='ignore', invalid='ignore'):
            elevations *= scale
            elevations += offset
        valid_heights &= np.isfinite(elevations)
        eligible = valid_heights & (distances.reshape(height, width) >= 0)
        if ceiling is not None:
            eligible &= inside & (elevations <= ceiling)
        origins = np.flatnonzero(eligible).astype(np.int32)
        if not origins.size:
            message = ('No hay celdas que aporten al cierre a esa cota o por debajo.'
                       if ceiling is not None else 'No hay celdas válidas que aporten al cierre.')
            raise ValueError(message)
        terrain_valid = valid_heights & inside
        if not terrain_valid.any():
            terrain_valid = valid_heights & (mask != 0)
        terrain = _terrain_samples(elevations, terrain_valid, local_transform, outlet)
        represented, sizes, max_distance = _representative_origins(origins, distances, weights, limit)
        _basin._check_cancel(cancelled)
        return FlowAnimationData(crs_wkt, len(origins), max_distance, x, y, terrain, width,
                                 local_transform, downstream, skips, distances, represented, sizes)
    except (RuntimeError, MemoryError) as error:
        raise ValueError(f'No se ha podido preparar la animación D8: {error}') from error
    finally:
        directions_ds = dem_ds = None
