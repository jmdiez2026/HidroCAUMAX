"""AEMET regional observations from the official radar map, in its full display grid."""
from datetime import datetime, timezone
from http.client import HTTPException
import json
import math
import re
import struct
from urllib.request import Request, urlopen
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from .satellite_palettes import RADAR_PPI as _PPI, RADAR_RAIN as _RAIN


_BASE = 'https://www.aemet.es/es/api-eltiempo/radar/'
SOURCE_URL = 'https://www.aemet.es/es/eltiempo/observacion/radar/ayuda'
PRODUCTS = tuple(
    dict(id='aemet_' + code.lower(), label='Radar AEMET · ' + title, kind='rgb',
         resolution=400, legend=SOURCE_URL, credit='© AEMET', recent=True,
         note='Radar regional · ' + detail + ' · Malla de salida de 400 m para conservar el detalle del mapa.')
    for code, title, detail in (
        ('PPI', 'Reflectividad · dBZ', 'PPI cada 10 min, cuando está disponible'),
        ('RN1', 'Lluvia en 1 h · mm', 'Acumulado en la hora anterior al instante UTC'),
        ('RNN', 'Lluvia en 6 h · mm', 'Acumulado en las seis horas anteriores al instante UTC'),
    )
)
# Official station IDs and positions from the radar viewer. Never substitute a
# historical station just because the server still lists its last observations.
_STATIONS = {
    'CCD': (-8.52691, 43.16903, 'Cerceda'), 'NJR': (-2.08210, 36.83243, 'Níjar'),
    'SLS': (-6.30210, 43.46252, 'Salas'), 'GLD': (1.88489, 41.40818, 'Gelida'),
    'SSE': (-2.84415, 43.38510, 'Maruri-Jatabe'), 'SFT': (-6.28528, 39.42883, 'Sierra de Fuentes'),
    'LPA': (-16.18939, 28.14918, 'Canarias'), 'AMG': (-3.75386, 38.94687, 'Almagro'),
    'LLM': (2.78510, 39.37979, 'Llucmajor'), 'TJV': (-3.71368, 40.17592, 'Torrejón de Velasco'),
    'AHR': (-4.65933, 36.61343, 'Alhaurín el Grande'), 'FTN': (-1.18970, 38.26438, 'Fortuna'),
    'ATP': (-4.60211, 41.99591, 'Autilla del Pino'), 'GRM': (-6.47775, 41.01158, 'Guadramiro'),
    'CLG': (-6.33308, 37.68868, 'El Castillo de las Guardas'), 'CLL': (-.25102, 39.17628, 'Cullera'),
    'PDG': (-.54594, 41.73399, 'Perdiguera'),
}
QUIET = (220, 232, 241)


def category(product, rgb):
    """Report only the published colour interval, never an invented exact value."""
    if tuple(rgb) == QUIET:
        return 'Sin señal representada por AEMET'
    colors, unit = (_PPI, 'dBZ') if product == 'aemet_ppi' else (_RAIN, 'mm')
    for i, (low, color) in enumerate(colors):
        if tuple(rgb) == tuple(bytes.fromhex(color)):
            return ((f'{low}–{colors[i+1][0]}' if i + 1 < len(colors) else f'≥ {low}')
                    .replace('.', ',') + ' ' + unit)
    return 'Color sin clase reconocida en la leyenda de AEMET'


def _request(resource, cancel):
    if cancel():
        raise InterruptedError()
    try:
        req = Request(_BASE + resource, headers={'User-Agent': 'HidroCAUMAX QGIS'})
        with urlopen(req, timeout=18) as response:
            data = bytearray()
            while True:
                if cancel():
                    raise InterruptedError()
                chunk = response.read(65536)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 8 * 1024**2:
                    raise ValueError('Respuesta excesiva del radar de AEMET.')
    except InterruptedError:
        raise
    except (OSError, HTTPException) as exc:
        raise RuntimeError('AEMET no ha devuelto la observación. Actualiza las horas con ↻.') from exc
    return bytes(data)


def _distance(lon, lat, site):
    x, y = site[:2]
    h = (math.sin(math.radians(lat-y)/2)**2 + math.cos(math.radians(lat)) *
         math.cos(math.radians(y)) * math.sin(math.radians(lon-x)/2)**2)
    return 12742 * math.asin(min(1., math.sqrt(h)))


def _code(product):
    if product not in {p['id'] for p in PRODUCTS}:
        raise ValueError('Producto regional de AEMET desconocido.')
    return product.split('_')[1].upper()


def search(product, bounds, start, end, cloud, cancel):
    """Choose one nearby reporting station for both dates, prioritising recent operation."""
    code = _code(product)
    west, south, east, north = bounds
    lon, lat = (west + east) / 2., (south + north) / 2.
    candidates = sorted((_distance(lon, lat, site), key) for key, site in _STATIONS.items())
    if candidates[0][0] > 240:
        raise ValueError('El centro de la zona queda fuera del alcance de los radares regionales.')
    region = 'CAN' if candidates[0][1] == 'LPA' else 'PB'
    catalog = json.loads(_request('timeline/' + code + '/' + region, cancel))
    entries = catalog[0]['Elementos'] if catalog else []
    by_station = {}
    for item in entries:
        station, name = item.get('Nombre radar'), item.get('Nombre fichero', '')
        if (station not in _STATIONS or item.get('producto') != code or not isinstance(name, str)
                or not re.fullmatch(station + r'\d{12}\.' + code + r'\.[A-Za-z0-9_]+\.png', name)):
            continue
        raw = item.get('Fecha')
        if isinstance(raw, list):
            raw = raw[-1] if raw else ''
        try:
            utc = datetime.fromisoformat(raw)
            if utc.tzinfo is None:
                continue
            stamp = utc.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
        except (ValueError, TypeError):
            continue
        if start <= stamp[:10] <= end:
            by_station.setdefault(station, {})[stamp] = name
    # Prefer the nearest of the stations with the latest slot over a stale series.
    available = [(distance, key) for distance, key in candidates if distance <= 240 and key in by_station]
    if not available:
        return []
    last = max(max(by_station[key]) for _, key in available)
    distance, station = next(pair for pair in available if last in by_station[pair[1]])
    detail = f'{_STATIONS[station][2]} ({station}) · {distance:.0f} km · © AEMET'
    return [dict(date=stamp, product=product, detail=detail, station=station, filename=name)
            for stamp, name in sorted(by_station[station].items())]


def _mercator(x, y):
    if not (-180 <= x <= 180 and -85 <= y <= 85):
        raise ValueError('Coordenadas del radar fuera de rango.')
    return 6378137 * math.radians(x), 6378137 * math.asinh(math.tan(math.radians(y)))


def _project(png, coords, grid):
    if (len(png) < 33 or not png.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
            or png[24:26] != b'\x08\x06'):
        raise ValueError('No se recibió el mapa de radar RGBA de AEMET.')
    width, height = struct.unpack('>II', png[16:24])
    if not (0 < width <= 5000 and 0 < height <= 5000 and width * height <= 18_000_000):
        raise ValueError('Dimensiones inesperadas del radar regional.')
    # The published footprint is in lon/lat. The actual Leaflet tile is in Web Mercator.
    xs, ys = zip(*[_mercator(*point) for point in coords])
    gt = (min(xs), (max(xs) - min(xs)) / width, 0., max(ys), 0., (min(ys) - max(ys)) / height)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    name = f'/vsimem/hc_radar_{uuid4().hex}.png'
    ds = None
    try:
        gdal.FileFromMemBuffer(name, png)
        ds = gdal.OpenEx(name, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['PNG'])
        if ds is None or ds.RasterCount != 4:
            raise ValueError('Imagen del radar regional ilegible.')
        mem = gdal.GetDriverByName('MEM')
        src = mem.CreateCopy('', ds)
    finally:
        ds = None
        gdal.Unlink(name)
    src.SetGeoTransform(gt)
    src.SetProjection(srs.ExportToWkt())
    # Preserve the alpha codes. AEMET uses a translucent veil outside the radar
    # circle and transparency for the absence of a displayed echo inside it.
    src.GetRasterBand(4).SetColorInterpretation(gdal.GCI_Undefined)
    dst = mem.Create('', grid['width'], grid['height'], 4, gdal.GDT_Byte)
    dst.GetRasterBand(4).Fill(179)
    dst.SetGeoTransform(grid['gt'])
    dst.SetProjection(grid['wkt'])
    if gdal.ReprojectImage(src, dst, src.GetProjection(), grid['wkt'], gdal.GRA_NearestNeighbour):
        raise ValueError('No se pudo proyectar el radar regional.')
    rgba = dst.ReadAsArray()
    quiet = rgba[3] == 0
    rgba[3, rgba[3] != 255] = 0
    rgba[:3, quiet] = np.array(QUIET, dtype=np.uint8)[:, None]
    rgba[3, quiet] = 100
    return rgba


def fetch(product, scene, grid, mask_clouds, cancel, progress):
    code = _code(product)
    name = scene['filename']
    if (scene.get('product') != product or scene.get('station') not in _STATIONS
            or not re.fullmatch(scene['station'] + r'\d{12}\.' + code + r'\.[A-Za-z0-9_]+\.png', name)):
        raise ValueError('Identificador de imagen de radar incorrecto.')
    progress(5.)
    coords = json.loads(_request(f'bounds-radar/{code}/{name}', cancel))
    progress(25.)
    png = _request(f'imagen-radar/{code}/{name}', cancel)
    if cancel():
        raise InterruptedError()
    progress(65.)
    if not coords and scene['station'] == 'CLL' and code == 'PPI':
        # The map sometimes serves Cullera's footprint under its previous code.
        # Only use that georeference for a byte-for-byte identical observation.
        legacy = 'VAL' + name[3:]
        if _request(f'imagen-radar/{code}/{legacy}', cancel) == png:
            coords = json.loads(_request(f'bounds-radar/{code}/{legacy}', cancel))
    if not coords or len(coords) != 4:
        raise ValueError('Falta la georreferenciación de AEMET para esa imagen. Prueba otra hora.')
    data = _project(png, coords, grid)
    if not data[3].any():
        raise ValueError('Sin cobertura del radar en esta zona. Selecciona otra hora o divisoria.')
    progress(100.)
    return data
