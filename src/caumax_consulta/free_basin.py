"""Delineate a first watershed from an explicit map click, without CAUMAX flow data."""
from pathlib import Path
import math
import hashlib

from osgeo import gdal, ogr, osr

from .dem_provider import discover_resolutions, download_dem
from .dem_hydrology import MAX_RASTER_CELLS, analyze_dem
from .outlet_errors import IncompleteD8Coverage

INITIAL_RESOLUTION = 25.0
INITIAL_HALF_WIDTH = 5000.0
EDGE_GUARD_CELLS = 2


def free_basin_bounds(x, y):
    x, y = float(x), float(y)
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('Coordenadas de cierre no válidas.')
    half = INITIAL_HALF_WIDTH
    return (x-half, y-half, x+half, y+half)


def local_resolution(path):
    """Read the actual native cell width before selecting a high-resolution mosaic."""
    dataset = gdal.Open(str(path), gdal.GA_ReadOnly)
    if dataset is None or dataset.RasterCount != 1:
        raise ValueError('Selecciona un MDT GeoTIFF con una banda de elevaciones.')
    transform = dataset.GetGeoTransform(can_return_null=True)
    if (not transform or transform[2] or transform[4] or transform[1] <= 0
            or not math.isclose(transform[1], -transform[5], abs_tol=1e-7)
            or (transform[1] != 5 and not 0 < transform[1] <= 2)):
        raise ValueError('El MDT debe tener celdas cuadradas de 5 m, 2 m o más finas y orientación norte.')
    return transform[1]


def _footprint(analysis):
    geometry = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    left, right, bottom, top = geometry.GetEnvelope()
    return left, bottom, right, top


def _aligned_bounds(bounds, step):
    left, bottom, right, top = bounds
    return (math.floor(left/step)*step, math.floor(bottom/step)*step,
            math.ceil(right/step)*step, math.ceil(top/step)*step)


def _cells(bounds, step):
    left, bottom, right, top = bounds
    return round((right-left)/step) * round((top-bottom)/step)


def _near_edges(footprint, bounds, step):
    # Some D8 engines leave a ring of invalid directions inside the DEM edge.
    clearance = EDGE_GUARD_CELLS * step
    return (footprint[0]-bounds[0] < clearance, footprint[1]-bounds[1] < clearance,
            bounds[2]-footprint[2] < clearance, bounds[3]-footprint[3] < clearance)


def _expand(bounds, edges, step, *, confirmation_fraction):
    left, bottom, right, top = bounds
    width, height = right-left, top-bottom
    side_spans = (width, height, width, height)
    guard = max(4*step, .10*min(width, height))
    margins = [(.75*span if edge else guard) if any(edges) else confirmation_fraction*span
               for span, edge in zip(side_spans, edges)]

    def candidate(fraction):
        return _aligned_bounds(tuple(value + sign*margin*fraction
            for value, margin, sign in zip(bounds, margins, (-1, -1, 1, 1))), step)

    if _cells(candidate(1), step) <= MAX_RASTER_CELLS:
        return candidate(1)
    # Use the remaining cell budget when the next full expansion would skip
    # over it. Every enlargement keeps the same grid origin and resolution.
    low, high = 0., 1.
    for _ in range(32):
        middle = (low+high)/2
        if _cells(candidate(middle), step) <= MAX_RASTER_CELLS:
            low = middle
        else:
            high = middle
    return candidate(low)


class _ExtendCoverage(Exception):
    def __init__(self, edges, signature=None):
        self.edges = edges
        self.signature = signature


def build_free_basin(x, y, directory, cancelled=lambda: False, publish=lambda text, percent: None,
                     *, reference=None, step=INITIAL_RESOLUTION, local_paths=(), standalone=False,
                     review_session=None, preview_session=None):
    """Use 25 m terrain and enlarge until the contributing basin is entirely covered.

    Optional supervised mode first estimates an envelope at 100 m. Only
    the user-approved D8 centre determines the final contributing cells.
    The original point and effective containing-cell centre remain distinct.
    A truncated watershed is never returned, even after the last retry.
    """
    x, y = float(x), float(y)
    if preview_session is not None and (step != 100 or reference is not None or not standalone):
        raise ValueError('La malla preliminar debe ser de 100 m.')
    if review_session is not None and reference is None and step == 25:
        if review_session.preview is None:
            preview = build_free_basin(x, y, directory, cancelled,
                lambda text, value: publish('Preliminar · '+text, value*.25),
                step=100., standalone=True, preview_session=review_session)
            review_session.preview = preview.analysis
        reference = review_session.preview
        if reference.cell_count >= 40:
            review_session.previous_area = reference.area_m2
    if reference is None and (step != INITIAL_RESOLUTION or local_paths):
        if not (standalone and (step == 5 or preview_session is not None) and not local_paths):
            raise ValueError('La primera delimitación necesita el MDT25 oficial.')
    if reference is not None and (reference.selected_x, reference.selected_y) != (x, y):
        raise ValueError('La delimitación de referencia corresponde a otro cierre.')
    if reference is None:
        bounds = free_basin_bounds(x, y)
        if step == 5:
            # Start at the same cell budget as the 25 m calculation.
            half = INITIAL_HALF_WIDTH * step / INITIAL_RESOLUTION
            bounds = x-half, y-half, x+half, y+half
    else:
        left, bottom, right, top = _footprint(reference)
        margin = max(50*step, 2*reference.cell_width, .10*max(right-left, top-bottom))
        bounds = left-margin, bottom-margin, right+margin, top+margin
    bounds = _aligned_bounds(bounds, step)
    crs = osr.SpatialReference()
    if reference is None:
        crs.ImportFromEPSG(25830)
    else:
        crs.ImportFromWkt(reference.crs_wkt)
    wkt = crs.ExportToWkt()
    key = hashlib.sha256(repr((x, y, step)).encode('ascii')).hexdigest()[:20]
    directory = Path(directory) / key
    directory.mkdir(parents=True, exist_ok=True)

    def check():
        if cancelled():
            raise InterruptedError('Delineado de cuenca cancelado.')

    check()
    label = f'MDT{step:g}'.replace('.', ',')
    option = regional = None
    session = preview_session or review_session
    native_step = 25. if step == 100 else step
    if session and session.option is not None:
        option, regional = session.option
    elif not local_paths:
        message = f'Comprobando cobertura oficial del {label}…'
        publish(message, 0)
        # Probe at the actual outlet, including when a coastal basin's bounding
        # rectangle has its centre in the sea.
        probe = (x-2*step, y-2*step, x+2*step, y+2*step)
        if step in (1, 2):
            from .resolution_controller import _Mdt2Source
            regional = _Mdt2Source(cache_tag='peninsula', resolution_m=step)
        try:
            options = discover_resolutions(probe, wkt, cancelled=cancelled,
                progress=lambda p: publish(message, p * .05), resolutions=(native_step,))
        except (ConnectionError, ValueError):
            if regional is None:
                raise
            options = []
        option = next((o for o in options if o.resolution_m == native_step and o.available), None)
        if option is None and regional is None:
            reason = next((o.status for o in options if o.resolution_m == native_step), '')
            if step < 25:
                reason += ' Puedes abrir hojas GeoTIFF con «MDT local…».'
            raise ValueError(f'No se ha podido obtener el {label} oficial. ' + reason)
        if session:
            session.option = option, regional
    previous_signature = None
    previous_dem = session.native if session and step == 25 else None
    previous_gap = None
    attempt = 0
    while True:
        check()
        cells = _cells(bounds, step)
        if cells > MAX_RASTER_CELLS:
            raise ValueError(f'La cobertura inicial requiere {cells:,} celdas con el {label}. '
                             f'El límite es {MAX_RASTER_CELLS:,}. Elige una resolución más gruesa.')
        attempt += 1
        local = directory / f'extension_{attempt}'
        local.mkdir(parents=True, exist_ok=True)
        dimensions = f'{(bounds[2]-bounds[0])/1000:.1f} × {(bounds[3]-bounds[1])/1000:.1f} km'
        tag = f'{label} · {dimensions} · cálculo {attempt}'
        destination = local / (label.lower().replace(',', '_') + '.tif')

        def progress(p):
            publish(tag + (' · leyendo hojas' if local_paths else ' · descargando'), 5 + .40 * p)

        if review_session and attempt == 1 and review_session.dem is not None:
            dem = previous_dem = review_session.dem
        elif preview_session is not None:
            from .supervised_outlet import preliminary_grid
            previous_dem = preliminary_grid(option, bounds, wkt, destination,
                                            cancelled, progress, previous_dem)
            preview_session.native = previous_dem
            dem = destination
        elif local_paths:
            from .local_mdt2 import prepare_local_mdt2
            dem = prepare_local_mdt2(local_paths, bounds, wkt, destination,
                                     cancelled=cancelled, progress=progress, step=step)
        elif regional is not None:
            from .resolution_controller import _download_dem
            dem = _download_dem(option or regional, bounds, wkt, destination, cancelled, progress)
        else:
            dem = download_dem(option, bounds, wkt, destination, cancelled=cancelled,
                               progress=progress, allow_partial=standalone, reuse_from=previous_dem)
            previous_dem = dem
        if review_session and attempt == 1:
            review_session.dem = dem
        check()
        def verify_coverage(mask, window, boundary, grid):
            col, row, width, height = window
            footprint = (grid[0]+col*step, grid[3]-(row+height)*step,
                         grid[0]+(col+width)*step, grid[3]-row*step)
            edges = _near_edges(footprint, bounds, step)
            if boundary or any(edges):
                raise _ExtendCoverage(edges)
            signature = footprint, hashlib.sha256(mask).digest()
            if signature != previous_signature:
                raise _ExtendCoverage(edges, signature)

        try:
            result = analyze_dem(dem, x, y, local / 'hidrologia', cancelled=cancelled,
                progress=lambda p: publish(tag + ' · calculando D8 y divisoria', 45 + .54 * p),
                snap_enabled=False, coverage_check=verify_coverage, require_direction_halo=standalone,
                review_session=review_session, prefer_taudem=session is not None)
        except _ExtendCoverage as retry:
            edges, previous_signature = retry.edges, retry.signature
        except IncompleteD8Coverage as gap:
            if (previous_gap is not None
                    and math.hypot(gap.x-previous_gap.x, gap.y-previous_gap.y) < step / 2):
                raise
            previous_gap = gap
            previous_signature = None
            edges = _near_edges((gap.x, gap.y, gap.x, gap.y), bounds, 4*step)
        else:
            check()
            # TRI and slope use a one-cell halo. Voids there may cut off
            # real contributors even if the rectangle itself is large enough.
            if standalone and result.analysis.diagnostics.get('tri_excluded_cells', 0):
                raise ValueError('La divisoria limita con una zona sin cotas del MDT. '
                                 'No se puede comprobar que la cuenca esté completa.')
            if review_session:
                from .supervised_outlet import validate_basin
                validate_basin(result.analysis, review_session.previous_area, reference)
                if step in (25, 5):
                    from .supervised_outlet import automatic_mdt2
                    publish('Comprobando descarga automática de 2 m en el cierre…', 99)
                    result.analysis.diagnostics['supervised_outlet']['automatic_mdt2'] = (
                        automatic_mdt2(result.analysis, cancelled))
            publish('Divisoria verificada en dos extensiones del MDT', 100)
            return result
        check()
        enlarged = _expand(bounds, edges, step,
                           confirmation_fraction=.5 if attempt == 1 and reference is None else .15)
        if enlarged == bounds:
            if previous_gap is not None:
                raise previous_gap
            raise ValueError(f'No se ha podido verificar toda el área vertiente con el {label}. '
                             f'Se ha alcanzado el límite de {MAX_RASTER_CELLS:,} celdas. '
                             'La divisoria podría estar truncada.')
        action = ('Ampliando hacia los bordes alcanzados' if previous_signature is None
                  else 'Verificando en un MDT más amplio')
        publish(f'{tag} · {action}…', 0)
        bounds = enlarged
