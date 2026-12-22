"""Delineate a first watershed from an explicit map click, without CAUMAX flow data."""
from pathlib import Path
import math
import hashlib

from osgeo import gdal, ogr, osr

from .dem_provider import discover_resolutions, download_dem
from .dem_hydrology import MAX_RASTER_CELLS, analyze_dem

INITIAL_RESOLUTION = 25.0
INITIAL_HALF_WIDTH = 5000.0
MAX_ATTEMPTS = 5


def free_basin_bounds(x, y, attempt=0):
    x, y = float(x), float(y)
    if not math.isfinite(x) or not math.isfinite(y) or not 0 <= attempt < MAX_ATTEMPTS:
        raise ValueError('Coordenadas o intento de cobertura no válidos.')
    half = INITIAL_HALF_WIDTH * 2 ** attempt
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


def _refinement_bounds(reference, step, attempt):
    # A fixed 2 km margin alone exceeds the raster budget on a 0.5 m grid.
    # Start with a buffer around the original footprint and expand if needed.
    geometry = ogr.CreateGeometryFromWkb(bytes(reference.geometry_wkb))
    left, right, bottom, top = geometry.GetEnvelope()
    margin = max(50 * step, 2 * reference.cell_width, .10 * max(right-left, top-bottom))
    margin *= 2 ** attempt
    return left-margin, bottom-margin, right+margin, top+margin


def build_free_basin(x, y, directory, cancelled=lambda: False, publish=lambda text, percent: None,
                     *, reference=None, step=INITIAL_RESOLUTION, local_paths=(), standalone=False):
    """Use 25 m terrain and enlarge until the contributing basin is entirely covered.

    No snapping to a CAUMAX river or an accumulation maximum is performed.
    The original point and effective containing-cell centre remain distinct.
    A truncated watershed is never returned, even after the last retry.
    """
    x, y = float(x), float(y)
    if reference is None and (step != INITIAL_RESOLUTION or local_paths):
        raise ValueError('La primera delimitación necesita el MDT25 oficial.')
    if reference is not None and (reference.selected_x, reference.selected_y) != (x, y):
        raise ValueError('La delimitación de referencia corresponde a otro cierre.')
    def window(attempt):
        if reference is None:
            return free_basin_bounds(x, y, attempt)
        return _refinement_bounds(reference, step, attempt)

    bounds = window(0)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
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
    if not local_paths:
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
                progress=lambda p: publish(message, p * .05), resolutions=(step,))
        except (ConnectionError, ValueError):
            if regional is None:
                raise
            options = []
        option = next((o for o in options if o.resolution_m == step and o.available), None)
        if option is None and regional is None:
            reason = next((o.status for o in options if o.resolution_m == step), '')
            if step < 25:
                reason += ' Puedes abrir hojas GeoTIFF con «MDT local…».'
            raise ValueError(f'No se ha podido obtener el {label} oficial. ' + reason)
    for attempt in range(MAX_ATTEMPTS):
        check()
        bounds = window(attempt)
        width = math.ceil(bounds[2]/step) - math.floor(bounds[0]/step)
        height = math.ceil(bounds[3]/step) - math.floor(bounds[1]/step)
        if width * height > MAX_RASTER_CELLS:
            raise ValueError(f'La cobertura necesaria supera el límite de {MAX_RASTER_CELLS:,} celdas '
                             f'con el {label}. Elige una resolución más gruesa.')
        local = directory / ('extension_' + str(attempt + 1))
        local.mkdir(parents=True, exist_ok=True)
        tag = label + (f' · ampliación {attempt}' if attempt else '')
        destination = local / (label.lower().replace(',', '_') + '.tif')
        def progress(p):
            publish(tag + (' · leyendo hojas' if local_paths else ' · descargando'), 5 + .40 * p)
        if local_paths:
            from .local_mdt2 import prepare_local_mdt2
            dem = prepare_local_mdt2(local_paths, bounds, wkt, destination,
                                     cancelled=cancelled, progress=progress, step=step)
        elif regional is not None:
            from .resolution_controller import _download_dem
            dem = _download_dem(option or regional, bounds, wkt, destination, cancelled, progress)
        else:
            dem = download_dem(option, bounds, wkt, destination, cancelled=cancelled,
                               progress=progress, allow_partial=standalone)
        check()
        result = analyze_dem(dem, x, y, local / 'hidrologia', cancelled=cancelled,
            progress=lambda p: publish(tag + ' · calculando D8 y divisoria', 45 + .54 * p),
            snap_enabled=False)
        check()
        if not result.analysis.touches_boundary:
            # TRI requires all eight terrain neighbours for each contributing
            # cell. A void outside that halo cannot truncate this catchment.
            if standalone and result.analysis.diagnostics.get('tri_excluded_cells', 0):
                raise ValueError('La divisoria limita con una zona sin cotas del MDT. '
                                 'No se puede comprobar que la cuenca esté completa.')
            publish('Divisoria completa calculada', 100)
            return result
        publish(tag + ' · la cuenca alcanza el borde. Ampliando cobertura…', 0)
    raise ValueError('La cuenca sigue alcanzando el borde del MDT después de ampliar la cobertura. '
                     'No se publica una divisoria truncada.')
