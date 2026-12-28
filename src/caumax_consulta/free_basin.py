"""Delineate a first watershed from an explicit map click, without CAUMAX flow data."""
from dataclasses import replace
from pathlib import Path
import math
import hashlib

import numpy as np
from osgeo import gdal, ogr, osr

from .dem_provider import EXPLORATION_RESOLUTIONS, discover_resolutions, download_dem
from .dem_hydrology import MAX_RASTER_CELLS, analyze_dem
from .outlet_errors import IncompleteD8Coverage
from .supervised_outlet import PreviewReachUnmatched

INITIAL_RESOLUTION = 25.0
INITIAL_HALF_WIDTH = 5000.0
EDGE_GUARD_CELLS = 2
PREVIEW_RESOLUTIONS = (100., *EXPLORATION_RESOLUTIONS)
PREVIEW_CELL_BUDGET = 1_000_000
PREVIEW_MDT25_DOWNLOAD_CELLS = 2_000_000
SUPERVISED_FINE_AREA_M2 = 50_000_000.
LARGE_REFINEMENT_CELLS = 2_000_000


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


def _preview_resolution(bounds, current):
    """Only coarsen the exploration, selecting the finest grid within its budget."""
    return next((step for step in PREVIEW_RESOLUTIONS if step >= current
                 and _cells(_aligned_bounds(bounds, step), step) <= (
                     PREVIEW_MDT25_DOWNLOAD_CELLS // 16 if step == 100 else PREVIEW_CELL_BUDGET)),
                PREVIEW_RESOLUTIONS[-1])


def _terrain_source(x, y, step, native_step, wkt, cancelled, publish):
    label = f'MDT{step:g}'.replace('.', ',')
    message = f'Comprobando cobertura oficial del {label}…'
    publish(message, 0)
    # Probe at the outlet because the centre of an expanded window can be in the sea.
    probe = (x - 2*step, y - 2*step, x + 2*step, y + 2*step)
    regional = None
    if step in (.5, 1, 2):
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
        raise ValueError(f'No se ha podido obtener el {label} oficial. ' + reason)
    return option, regional


def _near_edges(footprint, bounds, step):
    # Some D8 engines leave a ring of invalid directions inside the DEM edge.
    clearance = EDGE_GUARD_CELLS * step
    return (footprint[0]-bounds[0] < clearance, footprint[1]-bounds[1] < clearance,
            bounds[2]-footprint[2] < clearance, bounds[3]-footprint[3] < clearance)


def _confirmation_bounds(footprint, step):
    left, bottom, right, top = footprint
    margin = max(8 * step, .1 * max(right - left, top - bottom))
    return _aligned_bounds((left - margin, bottom - margin, right + margin, top + margin), step)


def _refinement_margin(footprint, reference, step):
    left, bottom, right, top = footprint
    width, height = right - left, top - bottom
    long_side = max(width, height)
    if step == 25 and reference.cell_width >= 100 and width * height / step**2 >= LARGE_REFINEMENT_CELLS:
        return max(50 * step, 6 * reference.cell_width, .03 * min(width, height))
    return max(50 * step, 2 * reference.cell_width, .10 * long_side)


def _matches_preliminary(mask, reference, transform):
    """Check both surfaces, so similar areas on different branches cannot pass."""
    area = abs(transform[1] * transform[5])
    candidate = int(np.count_nonzero(mask)) * area
    if not .90 <= candidate / reference.area_m2 <= 1.10:
        return False
    from .crop_buffer_view import _rasterize_basin_mask
    height, width = mask.shape
    prior = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
    prior.SetGeoTransform(transform)
    prior.SetProjection(reference.crs_wkt)
    try:
        _rasterize_basin_mask(prior, reference.geometry_wkb, reference.crs_wkt)
    except (RuntimeError, ValueError):
        return False  # The independent extent check remains available.
    intersection = np.count_nonzero((prior.ReadAsArray() != 0) & (mask != 0)) * area
    return intersection >= .90 * max(candidate, reference.area_m2)


def _accept_preliminary(terrain, original, session, cancelled, publish):
    """Review the verified coarse result without calculating another D8 grid."""
    from .basin import _open_raster
    from .dem_hydrology import _preflight_analysis
    from .grid import cell_at_point
    from .supervised_outlet import ReviewNeeded, review_network, validate_basin
    from .terrain import analyze_basin

    baseline = terrain.analysis
    dataset = _open_raster(terrain.directions_path, 'direcciones preliminares')
    gt = dataset.GetGeoTransform()
    cols, rows = dataset.RasterXSize, dataset.RasterYSize
    bounds = (gt[0], gt[3] + rows * gt[5], gt[0] + cols * gt[1], gt[3])
    dataset = None
    proposed = (baseline.outlet_x, baseline.outlet_y)
    session.previous_area, session.previous_step = baseline.area_m2, baseline.cell_width
    if session.chosen is None:
        selected = cell_at_point(*original, *bounds, cols, rows)
        network = review_network(terrain.directions_path, selected, original, session.previous_area,
                                 cancelled, lambda fraction: publish('Preparando la revisión del cierre…', 85 + 10 * fraction))
        if network.valid(proposed):
            network.proposed = proposed
        network.previous_step = session.previous_step
        raise ReviewNeeded(network)

    chosen = session.chosen
    metadata = dict(terrain.metadata, outlet_snapped_to_channel=True)
    if chosen == proposed:
        analysis = baseline
    else:
        selected = cell_at_point(*chosen, *bounds, cols, rows)
        count, window_cells, edge, feasibility = _preflight_analysis(
            terrain.directions_path, selected, cancelled, require_direction_halo=True)
        analysis = analyze_basin(terrain.directions_path, terrain.dem_path, *chosen,
                                 cancelled=cancelled, follow_d8_course=True)
        if (edge or any(_near_edges(_footprint(analysis), bounds, baseline.cell_width))
                or analysis.diagnostics.get('tri_excluded_cells', 0)):
            raise ValueError('El cierre desplazado requiere ampliar la cobertura. Marca ese punto en el mapa para volver a explorarlo.')
        metadata.update(basin_cells=count, analysis_window_cells=window_cells, memory_feasibility=feasibility)
    validate_basin(analysis, session.previous_area, baseline)
    diagnostics = dict(analysis.diagnostics, dem_hydrology=metadata, supervised_outlet={
        'original': list(original), 'chosen': list(chosen), 'distance_m': math.dist(original, chosen),
        'previous_area_m2': session.previous_area,
    })
    notes = baseline.notes if chosen == proposed else (*analysis.notes, 'Direcciones D8 reutilizadas de la exploración supervisada.')
    analysis = replace(analysis, diagnostics=diagnostics, notes=notes, selected_x=chosen[0], selected_y=chosen[1])
    publish(f'Divisoria comprobada con el MDT{analysis.cell_width:g}', 100)
    return replace(terrain, analysis=analysis, metadata=metadata)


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

    Supervised mode first verifies a basin at 100, 200 or 500 m. It retains that
    grid for large basins and uses 25 m for basins up to 50 km².
    The original point and effective containing-cell centre remain distinct.
    A truncated watershed is never returned, even after the last retry.
    """
    x, y = float(x), float(y)
    if preview_session is not None and (step != 100 or reference is not None or not standalone):
        raise ValueError('La malla preliminar debe ser de 100 m.')
    if review_session is not None and reference is None and step == 25:
        if review_session.preview is None:
            review_session.preview = build_free_basin(x, y, directory, cancelled,
                lambda text, value: publish('Preliminar · '+text, value*.25),
                step=100., standalone=True, preview_session=review_session)
        reference = review_session.preview.analysis
        if reference.area_m2 > SUPERVISED_FINE_AREA_M2 and reference.cell_count >= 40:
            return _accept_preliminary(review_session.preview, (x, y), review_session, cancelled, publish)
        if reference.cell_count >= 40:
            review_session.previous_area = reference.area_m2
    if reference is None and (step != INITIAL_RESOLUTION or local_paths):
        if not (standalone and (step == 5 or preview_session is not None) and not local_paths):
            raise ValueError('La primera delimitación necesita el MDT25 oficial.')
    if reference is not None and (reference.selected_x, reference.selected_y) != (x, y):
        raise ValueError('La delimitación de referencia corresponde a otro cierre.')
    if review_session is not None and review_session.previous_area and reference is not None:
        review_session.previous_step = reference.cell_width
    if reference is None:
        bounds = free_basin_bounds(x, y)
        if step == 5:
            # Start at the same cell budget as the 25 m calculation.
            half = INITIAL_HALF_WIDTH * step / INITIAL_RESOLUTION
            bounds = x-half, y-half, x+half, y+half
    else:
        footprint = _footprint(reference)
        left, bottom, right, top = footprint
        margin = _refinement_margin(footprint, reference, step)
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
    session = preview_session or review_session
    options = session.options if session else {}
    previous_signature = None
    previous_dem = session.native if session and step in (25, 100) else None
    previous_gap = None
    attempt = 0
    preview_outlet = None
    if preview_session is not None:
        from .supervised_outlet import InitialPreviewOutlet
        preview_outlet = InitialPreviewOutlet()
    observed_area = 0.
    tested_windows = set()
    cross_checked = False
    last_edges = (True,) * 4
    unmatched = 0
    while True:
        check()
        if preview_session is not None and previous_signature is None:
            next_step = _preview_resolution(bounds, step)
            if next_step != step:
                if observed_area >= 40 * step**2:
                    from .supervised_outlet import PreviewOutlet
                    preview_outlet = PreviewOutlet(observed_area)
                step = next_step
                bounds = _aligned_bounds(bounds, step)
                previous_dem = previous_signature = previous_gap = None
                publish(f'La extensión requiere explorar con el MDT{step:g} nativo del IGN', 0)
        label = f'MDT{step:g}'.replace('.', ',')
        tested_windows.add((step, bounds))
        cells = _cells(bounds, step)
        if cells > MAX_RASTER_CELLS:
            raise ValueError(f'La cobertura inicial requiere {cells:,} celdas con el {label}. '
                             f'El límite es {MAX_RASTER_CELLS:,}. Elige una resolución más gruesa.')
        native_step = 25. if step == 100 else step
        if not local_paths and native_step not in options:
            options[native_step] = _terrain_source(x, y, step, native_step, wkt, cancelled, publish)
        option, regional = options.get(native_step, (None, None))
        attempt += 1
        local = directory / f'extension_{attempt}'
        local.mkdir(parents=True, exist_ok=True)
        dimensions = f'{(bounds[2]-bounds[0])/1000:.1f} × {(bounds[3]-bounds[1])/1000:.1f} km'
        tag = f'{label} · {dimensions} · cálculo {attempt}'
        destination = local / (label.lower().replace(',', '_') + '.tif')

        def progress(p):
            publish(tag + (' · leyendo hojas' if local_paths else ' · descargando'), 5 + .40 * p)

        if review_session and attempt == 1 and review_session.dem is not None:
            dem = review_session.dem
            if step != 100:
                previous_dem = dem
        elif step == 100:
            from .supervised_outlet import preliminary_grid
            previous_dem = preliminary_grid(option, bounds, wkt, destination,
                                            cancelled, progress, previous_dem)
            if session is not None:
                session.native = previous_dem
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
            nonlocal cross_checked, observed_area, unmatched
            cross_checked = False
            if preview_session is not None:
                observed_area = max(observed_area, float(mask.sum()) * step**2)
                unmatched = 0
            col, row, width, height = window
            footprint = (grid[0]+col*step, grid[3]-(row+height)*step,
                         grid[0]+(col+width)*step, grid[3]-row*step)
            edges = _near_edges(footprint, bounds, step)
            if boundary or any(edges):
                raise _ExtendCoverage(edges)
            if (review_session is not None and reference is not None and step == 25
                    and reference.cell_width >= 100 and cells >= LARGE_REFINEMENT_CELLS):
                local_grid = (footprint[0], grid[1], 0., footprint[3], 0., grid[5])
                if _matches_preliminary(mask, reference, local_grid):
                    cross_checked = True
                    return
            signature = footprint, hashlib.sha256(mask).digest()
            if signature != previous_signature:
                raise _ExtendCoverage(edges, signature)

        try:
            result = analyze_dem(dem, x, y, local / 'hidrologia', cancelled=cancelled,
                progress=lambda p: publish(tag + ' · calculando D8 y divisoria', 45 + .54 * p),
                snap_enabled=False, coverage_check=verify_coverage, require_direction_halo=standalone,
                review_session=preview_outlet or review_session, prefer_taudem=session is not None,
                follow_d8_course=True)
        except _ExtendCoverage as retry:
            edges, previous_signature = retry.edges, retry.signature
            if any(edges):
                last_edges = edges
        except PreviewReachUnmatched:
            unmatched += 1
            if unmatched > 1:
                if step == PREVIEW_RESOLUTIONS[-1]:
                    raise
                step = PREVIEW_RESOLUTIONS[PREVIEW_RESOLUTIONS.index(step) + 1]
                bounds = _aligned_bounds(bounds, step)
                previous_dem = previous_signature = previous_gap = None
                unmatched = 0
                publish(f'Contrastando el mismo cauce con el MDT{step:g} nativo del IGN', 0)
                continue
            edges, previous_signature = last_edges, None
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
                validate_basin(result.analysis, review_session.previous_area, reference,
                               verify_coarse=review_session.preview is None and not cross_checked)
            if preview_outlet is not None:
                result = replace(result, analysis=replace(result.analysis, selected_x=x, selected_y=y))
            if cross_checked:
                publish(f'Divisoria contrastada con el MDT{reference.cell_width:g} de referencia', 100)
            else:
                publish('Divisoria verificada en dos extensiones del MDT', 100)
            return result
        check()
        enlarged = _expand(bounds, edges, step,
                           confirmation_fraction=.5 if attempt == 1 and reference is None else .15)
        if session is not None and previous_signature is not None:
            confirmation = _confirmation_bounds(previous_signature[0], step)
            if ((step, confirmation) not in tested_windows
                    and _cells(confirmation, step) < _cells(enlarged, step)):
                enlarged = confirmation
        if enlarged == bounds:
            if previous_gap is not None:
                raise previous_gap
            raise ValueError(f'No se ha podido verificar toda el área vertiente con el {label}. '
                             f'Se ha alcanzado el límite de {MAX_RASTER_CELLS:,} celdas. '
                             'La divisoria podría estar truncada.')
        action = ('Ampliando hacia los bordes alcanzados' if previous_signature is None
                  else 'Verificando en otra extensión del MDT')
        publish(f'{tag} · {action}…', 0)
        bounds = enlarged
