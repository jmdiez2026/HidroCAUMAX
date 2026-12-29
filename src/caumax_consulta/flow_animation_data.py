"""Read-only, simultaneous-start playback on the active Esri-D8 graph."""
from dataclasses import dataclass, field
import math

import numpy as np
from osgeo import gdal, ogr, osr

from . import basin as _basin
from .crop_buffer_view import _rasterize_basin_mask
from .grid import cell_at_point
from .terrain_surface import surface_window


_TERRAIN_POINTS = 48
_CHANNEL_SPEED = 3.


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
    levels = []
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
        levels.append(frontier)
        # A cell at depth d skips to d minus its lowest set bit. These
        # disjoint power-of-two intervals speed seeking with one link per cell.
        skips[frontier] = downstream[frontier]
        span = depth & -depth
        while span > 1:
            skips[frontier] = skips[skips[frontier]]
            span >>= 1
        depth += 1
    _basin._check_cancel(cancelled)
    return downstream, skips, distances, levels


def _course_cells(geometry_wkb, shape, transform, outlet, downstream):
    """Resolve the displayed main course against the active D8 receivers."""
    if not geometry_wkb:
        return []
    try:
        line = ogr.CreateGeometryFromWkb(geometry_wkb)
    except (RuntimeError, TypeError):
        return []
    if line is None or ogr.GT_Flatten(line.GetGeometryType()) != ogr.wkbLineString:
        return []
    points = np.asarray(line.GetPoints())
    if points.size == 0 or not np.isfinite(points[:, :2]).all():
        return []
    x, dx, _, y, _, dy = transform
    col = (points[:, 0] - x) / dx - .5
    row = (points[:, 1] - y) / dy - .5
    aligned_col, aligned_row = np.rint(col), np.rint(row)
    height, width = shape
    if not (np.all(np.abs(col - aligned_col) < 1e-6)
            and np.all(np.abs(row - aligned_row) < 1e-6)
            and np.all((0 <= aligned_col) & (aligned_col < width))
            and np.all((0 <= aligned_row) & (aligned_row < height))):
        return []
    cells = aligned_row.astype(np.int32) * width + aligned_col.astype(np.int32)
    if cells[-1] == outlet:
        cells = cells[::-1]
    if cells[0] != outlet or not np.array_equal(downstream[cells[1:]], cells[:-1]):
        return []
    return cells


def _upstream_counts(downstream, levels, cancelled):
    accumulation = (downstream >= 0).astype(np.int32)
    for level in reversed(levels):
        _basin._check_cancel(cancelled)
        np.add.at(accumulation, downstream[level], accumulation[level])
    return accumulation


def _travel_costs(distances, downstream, levels, accumulation, outlet, course, cell_area, cancelled):
    """Return the travel costs and detected channels along the active D8 edges."""
    if not levels:
        return distances, None
    total = int(accumulation[outlet])
    # Keep lightly supplied headwaters at the hillslope pace, including the
    # uppermost cells on the main path, which is chosen by length.
    main_threshold = max(2, math.ceil(.01 * total),
                         min(math.ceil(50000. / cell_area), math.ceil(.10 * total)))
    channel = accumulation >= max(2 * main_threshold, math.ceil(.06 * total))
    if len(course):
        channel[course] |= accumulation[course] >= main_threshold
    # Prevent a narrow basin or a long synthetic chain from becoming almost
    # entirely channel. The most supplied cells keep the faster pace.
    max_channels = max(2, math.ceil(.25 * total))
    if np.count_nonzero(channel) > max_channels:
        supplied = accumulation[channel]
        cutoff_index = supplied.size - max_channels - 1
        cutoff = np.partition(supplied, cutoff_index)[cutoff_index]
        channel &= accumulation > cutoff
    costs = np.full_like(distances, -1.)
    costs[outlet] = 0.
    for level in levels:
        _basin._check_cancel(cancelled)
        receivers = downstream[level]
        lengths = distances[level] - distances[receivers]
        lengths[channel[level]] /= _CHANNEL_SPEED
        costs[level] = costs[receivers] + lengths
    channel[outlet] = True
    return costs, channel


def _channel_entry_progress(origins, weights, costs, max_cost, channel, downstream, skips, outlet):
    """Estimate the 75th percentile of first arrival at a downstream channel."""
    if channel is None or max_cost <= 0.:
        return None
    hillslope = ~channel[origins]
    weights = weights[hillslope]
    origins = origins[hillslope]
    positions = origins.copy()
    receivers = downstream[positions]
    # Accumulation increases downstream and the main course connects to the
    # outlet, so the channel mask is continuous below the first marked cell.
    while (moving := ~channel[receivers]).any():
        jumps = skips[positions[moving]]
        positions[moving] = np.where(channel[jumps], receivers[moving], jumps)
        receivers = downstream[positions]
    reaches_channel = receivers != outlet
    arrived = float(weights[reaches_channel].sum())
    if arrived <= 0. or 2 * arrived < float(weights.sum()):
        return None
    elapsed = costs[origins[reaches_channel]] - costs[receivers[reaches_channel]]
    order = np.argsort(elapsed)
    rank = np.searchsorted(np.cumsum(weights[reaches_channel][order]), .75 * arrived)
    progress = float(elapsed[order[rank]] / max_cost)
    return progress if .05 <= progress <= .90 else None


def _representative_origins(eligible, distances, weights, limit, *, dispersed=False):
    """Sample spatial strata of disjoint cells; retain every stratum's weight."""
    count = len(eligible)
    origin_distances = distances[eligible]
    longest = int(np.argmax(origin_distances))
    max_distance = float(origin_distances[longest])
    if count <= limit:
        sizes = np.ones(count) if weights is None else weights[eligible]
        return eligible, sizes, max_distance
    bins = np.arange(limit + 1, dtype=np.int64) * count // limit
    if dispersed:
        # Shift the position in each row-major stratum deterministically to
        # cover both axes, including on regular grids with aligned strata.
        phase = np.arange(limit) * .6180339887498949 % 1.
        sample = bins[:-1] + (np.diff(bins) * phase).astype(np.int64)
    else:
        sample = (bins[:-1] + bins[1:]) // 2
    representatives = eligible[sample]
    # Keep the farthest eligible origin visible through the last part of playback.
    representatives[np.searchsorted(bins, longest, side='right') - 1] = eligible[longest]
    sizes = (np.diff(bins).astype(np.float64) if weights is None
             else np.add.reduceat(weights[eligible], bins[:-1]))
    return representatives, sizes, max_distance


def _density_order(costs):
    """Stable, spatially spread order with the longest journey kept first."""
    phase = np.arange(costs.size) * .7548776662466927 % 1.
    phase[np.argmax(costs)] = -1.
    ranks = np.empty(costs.size, dtype=np.intp)
    ranks[np.argsort(phase)] = np.arange(costs.size)
    return ranks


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


def _subtree_starts(downstream, levels, sizes, outlet, cancelled):
    """Number cells in preorder so one contiguous interval covers each subtree."""
    starts = np.full_like(downstream, -1)
    starts[outlet] = 0
    for level in levels:
        _basin._check_cancel(cancelled)
        children = level[np.argsort(downstream[level], kind='stable')]
        parents = downstream[children]
        first_child = np.r_[True, parents[1:] != parents[:-1]]
        prefix = np.r_[0, np.cumsum(sizes[children[:-1]], dtype=np.int32)]
        sibling_offsets = prefix - np.maximum.accumulate(np.where(first_child, prefix, 0))
        starts[children] = starts[parents] + 1 + sibling_offsets
    return starts


class _ArrivalIndex:
    """A compact wavelet matrix for prefix sums in a subtree and arrival time."""

    def __init__(self, cells, ranks, bits, cancelled, weights=None):
        self._cells = cells
        self._levels = []
        for bit in reversed(range(bits)):
            _basin._check_cancel(cancelled)
            zeros = (ranks & (1 << bit)) == 0
            counts = np.empty(ranks.size + 1, dtype=np.int32)
            counts[0] = 0
            np.cumsum(zeros, dtype=np.int32, out=counts[1:])
            if weights is None:
                sums = counts
            else:
                sums = np.empty_like(counts, dtype=np.float64)
                sums[0] = 0.
                np.cumsum(np.where(zeros, weights, 0.), out=sums[1:])
                weights = np.concatenate((weights[zeros], weights[~zeros]))
            self._levels.append((1 << bit, counts, sums))
            if bit:
                ranks = np.concatenate((ranks[zeros], ranks[~zeros]))

    def prefix_sum(self, starts, ends, upper):
        left = np.searchsorted(self._cells, starts)
        right = np.searchsorted(self._cells, ends)
        result = np.zeros_like(upper, dtype=self._levels[0][2].dtype)
        for bit, counts, sums in self._levels:
            include = (upper & bit) != 0
            zero_left, zero_right = counts[left], counts[right]
            result += np.where(include, sums[right] - sums[left], 0)
            left = np.where(include, counts[-1] + left - zero_left, zero_left)
            right = np.where(include, counts[-1] + right - zero_right, zero_right)
        return result


class _Concentration:
    """Cumulative arrived contribution from all eligible origins."""

    def __init__(self, starts, sizes, origins, costs, represented, weights, cancelled):
        self._starts, self._sizes = starts, sizes
        self._cutoffs = np.unique(costs[represented])
        origins = origins[np.argsort(starts[origins], kind='stable')]
        cells = starts[origins]
        # Roundoff in equal-cost journeys must not exclude simultaneous arrivals.
        tolerance = self._cutoffs[-1] * 1e-12
        ranks = np.searchsorted(self._cutoffs, costs[origins] - tolerance).astype(np.int32)
        bits = self._cutoffs.size.bit_length()
        self._fractional = None
        total = origins.size
        if weights is not None:
            origin_weights = weights[origins]
            partial = origin_weights != 1.
            if partial.any():
                self._fractional = _ArrivalIndex(
                    cells[partial], ranks[partial], bits, cancelled, origin_weights[partial])
                cells, ranks = cells[~partial], ranks[~partial]
            total = float(origin_weights.sum())
        self._whole = _ArrivalIndex(cells, ranks, bits, cancelled)
        self._total = total
        self._log_total = math.log1p(total)

    def values(self, positions, origin_costs):
        if positions.size == 0:
            return np.empty(0)
        starts = self._starts[positions]
        ends = starts + self._sizes[positions]
        upper = np.searchsorted(self._cutoffs, origin_costs, side='right')
        arrived = self._whole.prefix_sum(starts, ends, upper)
        if self._fractional is not None:
            arrived = arrived + self._fractional.prefix_sum(starts, ends, upper)
        return np.log1p(np.clip(arrived, 0., self._total)) / self._log_total


def _merge_coincident(positions, fractions, weights, combine=np.add):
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
    return positions[representatives], fractions[representatives], combine.reduceat(weights[order], groups)


def _playback_progress(progress):
    progress = float(progress)
    if not math.isfinite(progress) or not 0 <= progress <= 1:
        raise ValueError('El avance de la animación debe estar entre 0 y 1.')
    return progress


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
    _travel_costs: np.ndarray = field(repr=False)
    _origins: np.ndarray = field(repr=False)
    _weights: np.ndarray = field(repr=False)
    _max_travel_cost: float = field(repr=False)
    _density_ranks: np.ndarray = field(repr=False)
    _concentration: _Concentration = field(repr=False)
    _farthest_origin: int | None = field(default=None, repr=False)
    channel_entry_progress: float | None = None

    @property
    def cell_area(self):
        return abs(self._transform[1] * self._transform[5])

    @property
    def particle_count(self):
        return self._origins.size

    @property
    def map_extent(self):
        """Return the basin extent expanded to the sampled cells' outer edges."""
        xs, ys, _ = self.terrain
        _, dx, _, _, _, dy = self._transform
        return (float(xs[0] - dx / 2.), float(ys[-1] + dy / 2.),
                float(xs[-1] + dx / 2.), float(ys[0] - dy / 2.))

    def frame(self, progress, *, density=1., concentration=False):
        """Return parallel x/y/weight arrays for the requested visual advance."""
        return self.frame_with_direction(progress, density=density, concentration=concentration)[:3]

    def frame_with_direction(self, progress, *, density=1., concentration=False):
        """Return frame coordinates, weights and native D8 receiver vectors.

        Density is in (0, 1]; None keeps the full initial spread and thins it
        towards the end. Density changes visibility only.
        Concentration returns the log-scaled relative accumulated arrival
        from all eligible source cells in place of each visual sample's weight.
        """
        progress = _playback_progress(progress)
        density = 1. - .5 * max(0., (progress - .25) / .75) if density is None else float(density)
        if not math.isfinite(density) or not 0 < density <= 1:
            raise ValueError('La densidad de la animación debe ser mayor que 0 y como máximo 1.')
        origins, weights = self._origins, self._weights
        if density < 1.:
            visible = self._density_ranks < math.ceil(origins.size * density)
            origins, weights = origins[visible], weights[visible]
        costs = self._travel_costs
        origin_costs = costs[origins]
        remaining = origin_costs - progress * self._max_travel_cost
        if progress == 0:
            values = self._concentration.values(origins, origin_costs) if concentration else weights.copy()
            return self._coordinates(origins, 0., values)

        moving = remaining > 0
        positions, fraction = self._seek_edges(origins[moving], remaining[moving])
        if concentration:
            # A position is reached by this time precisely when the origin's
            # travel cost is no larger than that of the particle at that point.
            positions, fraction, thresholds = _merge_coincident(
                positions, fraction, origin_costs[moving], combine=np.maximum)
            values = self._concentration.values(positions, thresholds)
        else:
            positions, fraction, values = _merge_coincident(positions, fraction, weights[moving])
        return self._coordinates(positions, fraction, values)

    def farthest_particle(self, progress):
        """Return the longest physical D8 route's moving point and receiver vector."""
        progress = _playback_progress(progress)
        origin = self._farthest_origin
        if origin is None or progress == 1.:
            return None
        remaining = self._travel_costs[origin] - progress * self._max_travel_cost
        if remaining <= 0.:
            return None
        positions, fraction = self._seek_edges(np.asarray([origin], dtype=np.int32),
                                               np.asarray([remaining]))
        x, y, _, east, north = self._coordinates(positions, fraction, None)
        return x.item(), y.item(), east.item(), north.item()

    def _seek_edges(self, positions, remaining):
        """Locate the native D8 edge corresponding to each remaining visual cost."""
        costs = self._travel_costs
        while positions.size:
            parent = self._downstream[positions]
            need_more = costs[parent] >= remaining
            if not np.any(need_more):
                break
            jumps = self._skips[positions[need_more]]
            positions[need_more] = np.where(costs[jumps] >= remaining[need_more],
                                            jumps, parent[need_more])
        parent = self._downstream[positions]
        start = costs[positions]
        fraction = (start - remaining) / (start - costs[parent])
        return positions, fraction

    def _coordinates(self, positions, fraction, weights):
        row, col = np.divmod(positions, self._raster_width)
        next_row, next_col = np.divmod(self._downstream[positions], self._raster_width)
        x, dx, _, y, _, dy = self._transform
        east = (next_col - col) * dx
        north = (next_row - row) * dy
        return (x + (col + .5) * dx + fraction * east,
                y + (row + .5) * dy + fraction * north, weights, east, north)


def load_flow_animation(directions_path, dem_path, analysis, *, max_particles=6000,
                        max_elevation_m=None, variable_speed=False, cancelled=lambda: False):
    """Read the active grids and prepare visual routes without writing any result.

    The optional altitude is applied only to origins; a route can then cross
    cells at any altitude on the way to the same outlet. Variable speed
    makes transport faster on the established drainage channels.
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
        downstream, skips, distances, levels = _flow_tree(directions, valid, outlet, dx, dy, cancelled)
        upstream_counts = _upstream_counts(downstream, levels, cancelled)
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
        costs = distances
        channel = None
        if variable_speed:
            course = _course_cells(getattr(analysis, 'main_course_wkb', None),
                                   (height, width), local_transform, outlet, downstream)
            costs, channel = _travel_costs(distances, downstream, levels, upstream_counts,
                                          outlet, course, dx * -dy, cancelled)
        represented, sizes, max_cost = _representative_origins(
            origins, costs, weights, limit, dispersed=variable_speed)
        channel_entry = _channel_entry_progress(
            represented, sizes, costs, max_cost, channel, downstream, skips, outlet,
        )
        del channel
        # Origins are ordered by row and column, so equal lengths select the
        # first cell independently of visual speed and of the sampled origins.
        farthest = int(origins[np.argmax(distances[origins])])
        max_distance = float(distances[farthest])
        subtree_starts = _subtree_starts(downstream, levels, upstream_counts, outlet, cancelled)
        arrival = _Concentration(subtree_starts, upstream_counts, origins, costs, represented, weights, cancelled)
        _basin._check_cancel(cancelled)
        return FlowAnimationData(crs_wkt, len(origins), max_distance, x, y, terrain, width,
                                 local_transform, downstream, skips, costs, represented, sizes,
                                 max_cost, _density_order(costs[represented]), arrival,
                                 _farthest_origin=farthest if max_distance > 0. else None,
                                 channel_entry_progress=channel_entry)
    except (RuntimeError, MemoryError) as error:
        raise ValueError(f'No se ha podido preparar la animación D8: {error}') from error
    finally:
        directions_ds = dem_ds = None
