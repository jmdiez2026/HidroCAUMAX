"""Review an outlet on a bounded subset of the actual D8 network."""
from dataclasses import dataclass
import math

import numpy as np

from .basin import DIRECTIONS, _open_raster, _read
from .dem_hydrology import _accumulation

# Screening heuristics for interactive delineation, not hydrological minima.
MIN_CELLS = 8
MIN_AREA_RATIO = .5
MAX_AREA_RATIO = 2.


def validate_basin(analysis, previous_area=0, reference=None):
    if analysis.cell_count < MIN_CELLS:
        raise ValueError(f'El cierre solo recoge {analysis.cell_count} celdas. '
                         'Acerca el mapa y marca un punto sobre el cauce. '
                         'Para una cabecera muy pequeña prueba el MDT05.')
    if previous_area and not MIN_AREA_RATIO <= analysis.area_m2 / previous_area <= MAX_AREA_RATIO:
        raise ValueError(f'El área cambia de {previous_area/1e6:.4f} a {analysis.area_m2/1e6:.4f} km². '
                         'Comprueba el cierre y el afluente antes de afinar.')
    if previous_area and reference is not None and reference.cell_width <= 25:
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
    raise ValueError(f'No hay un tramo D8 verificable a menos de {radius:g} m. '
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


class ReviewSession:
    """One user decision per new grid, retained while its extent is enlarged."""

    def __init__(self, previous_area=0):
        self.previous_area = previous_area
        self.chosen = None
        self.preview = None
        self.extended_point = None
        self.native = None
        self.dem = None
        self.option = None

    def select(self, path, selected, click, cancelled, progress):
        if self.chosen is None:
            raise ReviewNeeded(review_network(path, selected, click, self.previous_area,
                                              cancelled, progress))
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


def automatic_mdt2(analysis, cancelled):
    """Check for a download route. Actual coverage is validated on the entire crop."""
    from .dem_provider import discover_resolutions, _reference, _epsg, _transform_bounds
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from .national_mdt2 import _regional, _ERRORS
    from .free_basin import _footprint, _cells, _aligned_bounds, MAX_RASTER_CELLS
    left, bottom, right, top = _footprint(analysis)
    margin = max(100, 2*analysis.cell_width, .10*max(right-left, top-bottom))
    bounds = _aligned_bounds((left-margin, bottom-margin, right+margin, top+margin), 2)
    if _cells(bounds, 2) > MAX_RASTER_CELLS:
        return False
    wkt = analysis.crs_wkt
    x, y = analysis.selected_x, analysis.selected_y
    probe = _aligned_bounds((x-8, y-8, x+8, y+8), 2)
    try:
        if any(o.available for o in discover_resolutions(
                probe, wkt, cancelled=cancelled, resolutions=(2.,))):
            return True
    except InterruptedError:
        raise
    except _ERRORS:
        pass
    box = _transform_bounds(probe, _reference(wkt, metric=True), _epsg(25830))
    for source in _regional(box, probe, wkt, None):
        try:
            with TemporaryDirectory() as folder:
                path = source(probe, wkt, Path(folder)/'probe.tif', cancelled, lambda p: None)
                ds = _open_raster(path, 'comprobación MDT02')
                try:
                    values = _read(ds.GetRasterBand(1))
                    if (ds.GetGeoTransform()[1] == 2 and np.isfinite(values).all()
                            and _read(ds.GetRasterBand(1).GetMaskBand()).all()):
                        return True
                finally:
                    ds = None
        except InterruptedError:
            raise
        except _ERRORS:
            continue
    return False
