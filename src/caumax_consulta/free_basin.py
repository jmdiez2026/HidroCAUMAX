"""Delineate a first watershed from an explicit map click, without CAUMAX flow data."""
from pathlib import Path
import math
import hashlib

from osgeo import osr

from .dem_provider import discover_resolutions, download_dem
from .dem_hydrology import analyze_dem

INITIAL_RESOLUTION = 25.0
INITIAL_HALF_WIDTH = 5000.0
MAX_ATTEMPTS = 5


def free_basin_bounds(x, y, attempt=0):
    x, y = float(x), float(y)
    if not math.isfinite(x) or not math.isfinite(y) or not 0 <= attempt < MAX_ATTEMPTS:
        raise ValueError('Coordenadas o intento de cobertura no válidos.')
    half = INITIAL_HALF_WIDTH * 2 ** attempt
    return (x-half, y-half, x+half, y+half)


def build_free_basin(x, y, directory, cancelled=lambda: False, publish=lambda text, percent: None):
    """Use 25 m terrain and enlarge until the contributing basin is entirely covered.

    No snapping to a CAUMAX river or an accumulation maximum is performed.
    The original point and effective containing-cell centre remain distinct.
    A truncated watershed is never returned, even after the last retry.
    """
    x, y = float(x), float(y)
    bounds = free_basin_bounds(x, y)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
    wkt = crs.ExportToWkt()
    key = hashlib.sha256(repr((x, y, INITIAL_RESOLUTION)).encode('ascii')).hexdigest()[:20]
    directory = Path(directory) / key
    directory.mkdir(parents=True, exist_ok=True)

    def check():
        if cancelled():
            raise InterruptedError('Delineado de cuenca cancelado.')

    check()
    publish('Comprobando cobertura oficial del MDT25…', 0)
    options = discover_resolutions(bounds, wkt, cancelled=cancelled,
        progress=lambda p: publish('Comprobando cobertura oficial del MDT25…', p * .05),
        resolutions=(INITIAL_RESOLUTION,))
    option = next((o for o in options if o.resolution_m == INITIAL_RESOLUTION and o.available), None)
    if option is None:
        reason = next((o.status for o in options if o.resolution_m == INITIAL_RESOLUTION), '')
        raise ValueError('No se ha podido obtener el MDT25 oficial. ' + reason)
    for attempt in range(MAX_ATTEMPTS):
        check()
        bounds = free_basin_bounds(x, y, attempt)
        local = directory / ('extension_' + str(attempt + 1))
        local.mkdir(parents=True, exist_ok=True)
        start = 5 + 94 * attempt / MAX_ATTEMPTS
        portion = 94 / MAX_ATTEMPTS
        tag = f'Cobertura {attempt+1}/{MAX_ATTEMPTS}'
        dem = download_dem(option, bounds, wkt, local / 'mdt25.tif',
            cancelled=cancelled,
            progress=lambda p: publish(tag + ' · descargando MDT', start + portion * .45 * p / 100))
        check()
        result = analyze_dem(dem, x, y, local / 'hidrologia', cancelled=cancelled,
            progress=lambda p: publish(tag + ' · calculando D8 y divisoria',
                                       start + portion * (.45 + .55 * p / 100)),
            snap_enabled=False)
        check()
        if not result.analysis.touches_boundary:
            publish('Divisoria completa calculada', 100)
            return result
        publish(tag + ' · la cuenca llega al borde; ampliando cobertura', start+portion)
    raise ValueError('La cuenca sigue alcanzando el borde del MDT después de ampliar la cobertura. '
                     'No se publica una divisoria truncada.')
