"""Review an outlet on a bounded subset of the actual D8 network."""
from dataclasses import dataclass
import math
from typing import Optional

import numpy as np

from .basin import DIRECTIONS, _open_raster, _read
from .dem_hydrology import _accumulation

# Screening heuristics for interactive delineation, not hydrological minima.
MIN_CELLS = 8
MIN_AREA_RATIO = .5
MAX_AREA_RATIO = 2.


def validate_basin(analysis, previous_area=0, reference=None, *, verify_coarse=False):
    if analysis.cell_count < MIN_CELLS:
        raise ValueError(f'El cierre solo recoge {analysis.cell_count} celdas. '
                         'Acerca el mapa y marca un punto sobre el cauce. '
                         'Para una cabecera muy pequeña prueba el MDT05.')
    if previous_area and not MIN_AREA_RATIO <= analysis.area_m2 / previous_area <= MAX_AREA_RATIO:
        raise ValueError(f'El área cambia de {previous_area/1e6:.4f} a {analysis.area_m2/1e6:.4f} km². '
                         'Comprueba el cierre y el afluente antes de afinar.')
    if previous_area and reference is not None and (reference.cell_width <= 25 or verify_coarse):
        from osgeo import ogr
        old = ogr.CreateGeometryFromWkb(bytes(reference.geometry_wkb))
        new = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        common = old.Intersection(new)
        if common is None or common.GetArea() < .5*min(previous_area, analysis.area_m2):
            raise ValueError('La nueva divisoria comparte menos de la mitad de la cuenca menor '
                             'con la anterior. Revisa el cauce y la confluencia.')


@dataclass
class Network:
    original: tuple
    proposed: tuple
    step: float
    areas: dict
    downstream: dict
    previous_area: float
    wkt: str
    previous_step: Optional[float] = None

    def upstream(self, point):
        return sorted((p for p, q in self.downstream.items() if q == point),
                      key=self.areas.get, reverse=True)

    def valid(self, point):
        return (point in self.areas and (not self.previous_area or
                MIN_AREA_RATIO <= self.areas[point]/self.previous_area <= MAX_AREA_RATIO))


class ReviewNeeded(Exception):
    """Stop the worker before showing Qt controls. Only local coordinates survive."""

    def __init__(self, network):
        super().__init__('Revisa la propuesta de cierre sobre la red D8.')
        self.network = network


class PreviewReachUnmatched(ValueError):
    """The new exploration window has yet to reproduce the known reach."""


class NoNearbyChannel(ValueError):
    """The local window contains no connected D8 candidate for the click."""


def network_at(counts, codes, origin, step, click, previous_area, wkt):
    """Use only connected channel centres. Never jump between neighbouring lines."""
    cell = step**2
    threshold = max(MIN_CELLS, math.ceil(min(25000., .05*previous_area)/cell)
                    if previous_area else math.ceil(25000./cell))
    offsets = {code: (-dr, -dc) for dc, dr, code in DIRECTIONS}
    left, top = origin
    radius = max(75., 6*step)
    rr, cc = np.nonzero(counts >= threshold)
    points = {(r, c): (left+(c+.5)*step, top-(r+.5)*step)
              for r, c in zip(rr.tolist(), cc.tolist())}
    links = {}
    for (r, c), point in points.items():
        offset = offsets.get(int(codes[r, c]))
        if offset:
            dest = r+offset[0], c+offset[1]
            if dest in points and counts[dest] > counts[r, c]:
                links[point] = points[dest]
    connected = set(links) | set(links.values())
    areas = {p: int(counts[index])*cell for index, p in points.items() if p in connected}
    candidates = [p for p in areas if math.dist(click, p) <= radius]
    if candidates:
        def rank(p):
            # Prefer the same contributing area on finer grids near a confluence.
            penalty = abs(math.log(areas[p]/previous_area)) if previous_area else 0
            valid = not previous_area or MIN_AREA_RATIO <= areas[p]/previous_area <= MAX_AREA_RATIO
            return not valid, math.dist(click, p) + 25*penalty, -areas[p]
        proposed = min(candidates, key=rank)
        return Network(click, proposed, step, areas, links, previous_area, wkt)
    raise NoNearbyChannel(f'No hay un tramo D8 verificable a menos de {radius:g} m. '
                          'Acerca el mapa y vuelve a marcar el cauce.')


def review_network(path, selected, click, previous_area, cancelled, progress):
    counts, _, _ = _accumulation(path, cancelled, progress)
    ds = _open_raster(path, 'red para revisar el cierre')
    gt = ds.GetGeoTransform()
    step = gt[1]
    n = min(150, max(12, math.ceil(200 / step)))
    r, c = selected.row, selected.col
    r0, c0 = max(0, r-n), max(0, c-n)
    block = counts[r0:r+n+1, c0:c+n+1]
    height, width = block.shape
    codes = _read(ds.GetRasterBand(1), c0, r0, width, height)
    return network_at(block, codes, (gt[0]+c0*step, gt[3]-r0*step), step,
                      click, previous_area, ds.GetProjectionRef())


def initial_outlet(counts, codes, index, origin, step, click):
    """Repair a nearby hillslope click only along its connected D8 receiver."""
    offsets = {code: (dr, dc) for dc, dr, code in DIRECTIONS}
    height, width = counts.shape
    left, top = origin

    def centre(cell):
        row, col = cell
        return left + (col + .5) * step, top - (row + .5) * step

    def inside(cell):
        row, col = cell
        return 0 <= row < height and 0 <= col < width and math.dist(centre(cell), click) <= 3 * step

    raw = int(counts[index])
    if raw >= 40:
        return centre(index)
    threshold = max(40, 8 * raw)
    at = index
    while inside(at) and counts[at] < threshold:
        offset = offsets.get(int(codes[at]))
        if offset is None:
            return centre(index)
        receiver = at[0] - offset[0], at[1] - offset[1]
        if not inside(receiver) or counts[receiver] <= counts[at]:
            return centre(index)
        at = receiver

    # Follow the strongest upstream continuation of the receiver. This finds
    # the nearby section of the river rather than the downstream junction.
    closest = at
    while True:
        parents = ((at[0] + dr, at[1] + dc, code) for code, (dr, dc) in offsets.items())
        upstream = [(r, c) for r, c, code in parents if inside((r, c))
                    and codes[r, c] == code and threshold <= counts[r, c] < counts[at]]
        if not upstream:
            break
        at = max(upstream, key=counts.__getitem__)
        if math.dist(centre(at), click) < math.dist(centre(closest), click):
            closest = at
    if math.dist(centre(closest), click) <= 1.5 * step:
        return centre(closest)
    return centre(index)


class InitialPreviewOutlet:
    previous_area = 0.

    def select(self, path, selected, click, cancelled, progress):
        counts, _, _ = _accumulation(path, cancelled, progress)
        if counts[selected.row, selected.col] >= 40:
            return selected.x, selected.y
        ds = _open_raster(path, 'red para iniciar la exploración')
        gt = ds.GetGeoTransform()
        r, c = selected.row, selected.col
        r0, c0 = max(0, r - 4), max(0, c - 4)
        local = counts[r0:r + 5, c0:c + 5]
        codes = _read(ds.GetRasterBand(1), c0, r0, local.shape[1], local.shape[0])
        return initial_outlet(local, codes, (r - r0, c - c0), (gt[0] + c0 * gt[1], gt[3] - r0 * gt[1]),
                              gt[1], click)


@dataclass(frozen=True)
class PreviewOutlet:
    """Keep the known contributing reach when its position shifts on a coarser grid."""

    previous_area: float

    def select(self, path, selected, click, cancelled, progress):
        try:
            network = review_network(path, selected, click, self.previous_area, cancelled, progress)
        except NoNearbyChannel as error:
            raise PreviewReachUnmatched(str(error)) from error
        radius = 3 * network.step
        minimum_area = MIN_AREA_RATIO * self.previous_area
        # The area from the previous window is only a lower bound if it was
        # clipped by an edge. A longer network may expose more headwaters.
        nearby = ((math.dist(click, point), -area, point) for point, area in network.areas.items()
                  if area >= minimum_area)
        nearest = min(nearby, default=None)
        if nearest is None or nearest[0] > radius:
            raise PreviewReachUnmatched(f'El MDT{network.step:g} no identifica cerca del clic un tramo compatible '
                                        'con el área explorada. Marca el cierre sobre el cauce principal.')
        return nearest[2]


class ReviewSession:
    """One user decision per new grid, retained while its extent is enlarged."""

    def __init__(self, previous_area=0):
        self.previous_area = previous_area
        self.previous_step = None
        self.chosen = None
        self.preview = None
        self.extended_point = None
        self.native = None
        self.dem = None
        self.options = {}

    def select(self, path, selected, click, cancelled, progress):
        if self.chosen is None:
            network = review_network(path, selected, click, self.previous_area, cancelled, progress)
            network.previous_step = self.previous_step
            raise ReviewNeeded(network)
        return self.chosen


def preliminary_grid(option, bounds, wkt, destination, cancelled, progress, previous):
    """Retain the native download. Only complete blocks contribute a 100 m height."""
    from osgeo import gdal
    from .dem_provider import download_dem, NODATA, _valid_values, _mean_4x4
    native = download_dem(option, bounds, wkt, destination.with_name('origen25.tif'),
                          cancelled=cancelled, progress=progress, allow_partial=True,
                          reuse_from=previous)
    ds = _open_raster(native, 'MDT25 de origen')
    width, height = ds.RasterXSize//4, ds.RasterYSize//4
    if (width*4, height*4) != (ds.RasterXSize, ds.RasterYSize):
        raise ValueError('No se puede alinear el MDT25 con la malla de 100 m.')
    with gdal.GetDriverByName('GTiff').Create(str(destination), width, height, 1,
                                             gdal.GDT_Float32) as out:
        out.SetProjection(ds.GetProjection())
        out.SetGeoTransform((bounds[0], 100., 0., bounds[3], 0., -100.))
        out.SetMetadataItem('MDT_PROVIDER', 'IGN · MDT25 agregado a 100 m')
        band = out.GetRasterBand(1)
        band.SetNoDataValue(NODATA)
        for row in range(0, height, 32):
            if cancelled():
                raise InterruptedError()
            h = min(32, height-row)
            data = _read(ds.GetRasterBand(1), 0, row*4, width*4, h*4)
            valid = _valid_values(data, NODATA)
            data[~valid] = 0
            mean = _mean_4x4(data, width, h)
            mean[~valid.reshape(h,4,width,4).all(axis=(1,3))] = NODATA
            band.WriteArray(mean, 0, row)
        band = None
    return native
