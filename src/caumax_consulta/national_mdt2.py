"""Resolve terrain for one peninsular window. Never increase a coarser grid's resolution."""
from http.client import HTTPException
import json
import math
from pathlib import Path
import re
from urllib.request import build_opener, HTTPRedirectHandler, Request

from osgeo import ogr

from .dem_provider import _aligned_grid, _bounds, _check, _epsg, _reference, _transform_bounds
from .local_mdt2 import prepare_local_mdt2

CNIG_URL = 'https://centrodedescargas.cnig.es/CentroDescargas/modelo-digital-terreno-mdt02-segunda-cobertura'
_GRID = 'https://www.ign.es/wms-inspire/cuadriculas?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetFeatureInfo&LAYERS=cuadricula-mtn25-oficial&QUERY_LAYERS=cuadricula-mtn25-oficial&STYLES=&SRS=EPSG:25830&INFO_FORMAT=application/json&FORMAT=image/png&FEATURE_COUNT=100'
_SHEET = re.compile(r'\d{4}[A-Z]?-[1-4]')
_FILE = re.compile(r'MDT02-ETRS89-HU?(?:29|30|31)-(\d{4}[A-Z]?-[1-4])-COB2\.tiff?', re.I)
_ERRORS = (ValueError, RuntimeError, OSError, HTTPException)


class _Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _read(url, limit, cancelled, timeout=12):
    _check(cancelled)
    request = Request(url, headers={'User-Agent': 'HidroCAUMAX-MDT02'})
    with build_opener(_Direct).open(request, timeout=timeout) as response:
        chunks = bytearray()
        while len(chunks) <= limit:
            _check(cancelled)
            block = response.read(65536)
            if not block:
                return bytes(chunks)
            chunks.extend(block)
    raise ValueError('Respuesta excesiva del servicio de elevaciones.')


def _features(url, cancelled):
    data = json.loads(_read(url, 2 * 1024**2, cancelled))
    if (not isinstance(data, dict) or data.get('type') != 'FeatureCollection'
            or not isinstance(data.get('features'), list) or len(data['features']) > 100):
        raise ValueError('Formato de cuadrícula inesperado.')
    return data['features']


def _envelope(box):
    return ','.join(str(round(x, 2)) for x in box)


def sheets(box, cancelled=lambda: False):
    """Intersect the actual query rectangle with the IGN MTN25 grid in EPSG:25830.

    The WMS search tolerance spans the canvas. Filter surplus polygons and
    split long windows. Sheet labels guide the user but never certify coverage.
    """
    west, south, east, north = box
    if west > 1100000 or south > 4900000 or east < -90000 or north < 3930000:
        return ()
    cols, rows = math.ceil((east-west)/20000), math.ceil((north-south)/20000)
    if not 0 < cols*rows <= 8:
        return ()
    numbers = set()
    for col in range(cols):
        for row in range(rows):
            x0, y0 = west+20000*col, south+20000*row
            x1, y1 = min(east, x0+20000), min(north, y0+20000)
            outline = ogr.CreateGeometryFromWkt(
                f'POLYGON(({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')
            url = _GRID + '&BBOX=' + _envelope((x0,y0,x1,y1)) + '&WIDTH=5&HEIGHT=5&X=2&Y=2'
            for item in _features(url, cancelled):
                if not isinstance(item, dict) or not isinstance(item.get('properties'), dict):
                    continue
                code = str(item['properties'].get('numero', '')).upper()
                if not _SHEET.fullmatch(code) or not item.get('geometry'):
                    continue
                polygon = ogr.CreateGeometryFromJson(json.dumps(item['geometry']))
                if polygon and polygon.Intersects(outline):
                    numbers.add(code)
    return tuple(sorted(numbers))


def _directories():
    from .storage_layout import results_directory
    yield results_directory('MDT02')
    from qgis.PyQt.QtCore import QStandardPaths
    downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    if downloads:
        yield Path(downloads)


def _published_files(cancelled):
    """Only original CNIG MDT02 names directly in the two documented folders."""
    files = {}
    for folder in _directories():
        try:
            for path in folder.iterdir():
                _check(cancelled)
                match = _FILE.fullmatch(path.name)
                if match and not path.is_symlink() and path.is_file():
                    files.setdefault(path.name.upper(), (match[1].upper(), path))
        except InterruptedError:
            raise
        except OSError:
            continue
    return tuple(files.values())


def _regional(box, bounds, wkt, preferred):
    from .navarra_mdt2 import can_try_navarra_mdt2, prepare_navarra_mdt2
    from .regional_mdt2 import can_try_regional_mdt2, prepare_extended_regional_mdt2
    from .peninsula_sources import public_sources
    if preferred == 'navarra2024' or can_try_navarra_mdt2(bounds, wkt):
        yield prepare_navarra_mdt2
    if preferred == 'regional' or can_try_regional_mdt2(bounds, wkt):
        yield prepare_extended_regional_mdt2
    yield from public_sources(box)


def prepare_mdt1(bounds, wkt, destination, cancelled, progress):
    """Keep the original height samples where an open 1 m model is available."""
    return prepare_fine_mdt(bounds, wkt, destination, cancelled, progress, step=1.)


def prepare_fine_mdt(bounds, wkt, destination, cancelled, progress, *, step):
    """Compose the requested window from verified native fine terrain."""
    from .peninsula_sources import public_sources
    _check(cancelled)
    if step not in (.5, 1.):
        raise ValueError('Selecciona el MDT nativo de 0,5 m o de 1 m.')
    aligned, _, _ = _aligned_grid(_bounds(bounds), step)
    box = _transform_bounds(aligned, _reference(wkt, metric=True), _epsg(25830))
    errors = []
    for source in public_sources(box, output_step=step):
        _check(cancelled)
        try:
            return source(aligned, wkt, destination, cancelled, progress)
        except InterruptedError:
            raise
        except _ERRORS as exc:
            _check(cancelled)
            errors.append(str(exc)[:220])
    label = f'{step:g}'.replace('.', ',')
    raise ValueError(f'No se ha podido obtener un MDT nativo de {label} m para esta cuenca. '
                     + ' '.join(errors))


def prepare_mdt2(bounds, wkt, destination, cancelled=lambda: False, progress=lambda p: None,
                 *, preferred=None):
    """Called from the resolution worker, including when there is no IGN API coverage."""
    _check(cancelled)
    aligned, _, _ = _aligned_grid(_bounds(bounds), 2.)
    box = _transform_bounds(aligned, _reference(wkt, metric=True), _epsg(25830))
    errors = []
    def lookup():
        try:
            return sheets(box, cancelled)
        except InterruptedError:
            raise
        except _ERRORS:
            return ()

    files = _published_files(cancelled)
    numbers = lookup() if files else None
    if files:
        paths = [path for code, path in files if not numbers or code in numbers]
        if paths:
            try:
                return prepare_local_mdt2(paths, aligned, wkt, destination, cancelled, progress,
                    provider='IGN / CNIG · MDT02 PNOA, segunda cobertura',
                    attribution='Obra derivada de MDT02 del IGN, CC BY 4.0')
            except InterruptedError:
                raise
            except _ERRORS as exc:
                errors.append('Hojas locales incompletas o no válidas. ' + str(exc)[:155])
    for source in _regional(box, bounds, wkt, preferred):
        _check(cancelled)
        try:
            return source(aligned, wkt, destination, cancelled=cancelled, progress=progress)
        except InterruptedError:
            raise
        except _ERRORS as exc:
            _check(cancelled)
            errors.append(str(exc)[:260])
    if numbers is None:
        numbers = lookup()
    _check(cancelled)
    detail = ('\nHojas MTN25 del IGN para esta extensión: ' + ', '.join(numbers) + '.'
              if numbers else '\nConsulta la cuadrícula MTN25 en el Centro de Descargas del CNIG.')
    raise ValueError('No se ha podido completar el MDT de 2 m para esta cuenca.' + detail
                     + ('\n' + '\n'.join(errors[:3]) if errors else ''))
