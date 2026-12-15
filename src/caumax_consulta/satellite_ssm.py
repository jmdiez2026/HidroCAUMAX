"""CLMS Surface Soil Moisture Europe 1 km daily v1 (Sentinel-1 C-SAR).

Public STAC discovery. Download only the numeric SSM asset with a CDSE access
token or CDSE S3 credentials, or open the original GeoTIFF supplied by the user.
PUM SSM1km v1, table 7 and STAC item_assets.ssm define the packed values.
https://stac.dataspace.copernicus.eu/v1/collections/clms_ssm_europe_1km_daily_v1_cog
"""
from datetime import datetime, timezone
import hashlib
import hmac
from http.client import HTTPException
import json
import math
import os
from pathlib import Path
import re
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from .satellite_gibs import _date


PRODUCT_URL = 'https://land.copernicus.eu/en/products/soil-moisture/daily-surface-soil-moisture-v1.0'
BROWSER_URL = 'https://browser.dataspace.copernicus.eu/'
TOKEN_URL = 'https://documentation.dataspace.copernicus.eu/APIs/OData.html#product-download'
KEYS_URL = 'https://eodata-s3keysmanager.dataspace.copernicus.eu/'
_CATALOG = 'https://stac.dataspace.copernicus.eu/v1/search'
_COLLECTION = 'clms_ssm_europe_1km_daily_v1_cog'
_DOWNLOAD = 'https://download.dataspace.copernicus.eu/odata/v1/Products'
_S3_HOST = 'eodata.dataspace.copernicus.eu'
_S3_ROOT = '/eodata/CLMS/bio-geophysical/surface_soil_moisture/ssm_europe_1km_daily_v1'
_LIMIT = 36 * 1024**2
_GT = (-11., 1 / 112, 0., 72., 0., -1 / 112)
PRODUCTS = (
    dict(id='s1_ssm', label='Sentinel-1 · Humedad superficial del suelo (SSM)',
         resolution=1000, kind='soil',
         note='Copernicus Land · Europa · Saturación de los primeros centímetros de suelo '
              '(0–100 %). La cobertura local depende de la pasada del radar. '
              'Descarga con cuenta gratuita de Copernicus Data Space o GeoTIFF original.'),
)


def _check(cancel):
    if cancel():
        raise InterruptedError('Consulta de humedad del suelo cancelada.')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None  # Never forward an Authorization header to a redirect target.


def _read(url, headers, limit, cancel):
    _check(cancel)
    req = Request(url, headers={'User-Agent': 'HidroCAUMAX QGIS', **headers})
    data = bytearray()
    deadline = monotonic() + 70
    try:
        with build_opener(_NoRedirect()).open(req, timeout=20) as response:
            while True:
                _check(cancel)
                if monotonic() > deadline:
                    raise TimeoutError()
                chunk = response.read(65536)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > limit:
                    raise ValueError('Respuesta excesiva de Copernicus Data Space.')
    except InterruptedError:
        raise
    except HTTPError as exc:
        _check(cancel)
        if exc.code in (401, 403):
            raise ValueError('Copernicus ha rechazado el acceso. Renueva el token o las claves '
                             'S3 de CDSE o abre el GeoTIFF SSM original.') from None
        raise ValueError(f'Copernicus Data Space ha devuelto el error HTTP {exc.code}.') from None
    except (OSError, HTTPException):
        _check(cancel)
        raise ValueError('No se pudo completar la conexión con Copernicus Data Space.') from None
    _check(cancel)
    return bytes(data)


def _filename(day, identifier):
    stamp = _date(day).strftime('%Y%m%d0000')
    match = re.fullmatch(rf'c_gls_SSM1km_{stamp}_CEURO_S1CSAR_(V1\.\d+\.\d+)_cog', identifier)
    if not match:
        raise ValueError('La escena SSM no corresponde al producto europeo y la fecha elegida.')
    return f'c_gls_SSM1km-SSM_{stamp}_CEURO_S1CSAR_{match[1]}.tiff'


def _url(scene):
    # A saved project may contain untrusted URLs. Bind the asset, date and
    # product to the official endpoint before attaching any credentials.
    name = _filename(scene['date'], scene['id'])
    uuid = r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'
    suffix = f"/Nodes({scene['id']})/Nodes({name})/$value"
    if not re.fullmatch(re.escape(_DOWNLOAD) + rf'\({uuid}\)' + re.escape(suffix), scene.get('href', '')):
        raise ValueError('El enlace de descarga no corresponde al GeoTIFF SSM de Copernicus.')
    return scene['href']


def search(product, bounds, start, end, cloud, cancel):
    """Dates of published Europe mosaics. Radar does not use a cloud filter."""
    _check(cancel)
    if product != 's1_ssm':
        raise ValueError('Producto de humedad superficial desconocido.')
    first, last = _date(start), _date(end)
    if not 0 <= (last - first).days < 366:
        raise ValueError('Selecciona de 1 a 366 días consecutivos para Sentinel-1.')
    west, south, east, north = bounds
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError('La zona de consulta de Sentinel-1 no es válida.')
    if east <= -11 or west >= 50 or north <= 35 or south >= 72:
        return []
    # Every item covers the same European grid. No coordinates need to be sent.
    query = urlencode(dict(collections=_COLLECTION, limit=500,
                           datetime=f'{start}T00:00:00Z/{end}T23:59:59Z',
                           fields='id,collection,properties.datetime,assets.ssm.alternate.https.href,'
                                  'assets.ssm.data_type,assets.ssm.raster:scale,assets.ssm.nodata'))
    scenes = {}
    try:
        result = json.loads(_read(_CATALOG + '?' + query, {}, 4 * 1024**2, cancel))
        if any(link.get('rel') == 'next' for link in result['links']):
            raise ValueError('La búsqueda SSM está incompleta. Acorta el intervalo de fechas.')
        for item in result['features']:
            _check(cancel)
            day = item['properties']['datetime'][:10]
            asset = item['assets']['ssm']
            if (item['collection'] != _COLLECTION or not first <= _date(day) <= last
                    or asset['data_type'] != 'uint8' or asset['raster:scale'] != .5
                    or asset['nodata'] != 255):
                raise ValueError('La escena no tiene la codificación esperada de SSM Europa v1.')
            scene = dict(date=day, product=product, id=item['id'],
                         filename=_filename(day, item['id']), href=asset['alternate']['https']['href'],
                         detail='Sentinel-1 · SSM Europa · Cobertura local al descargar')
            _url(scene)
            scenes[day] = scene
    except (KeyError, TypeError, AttributeError, UnicodeError, json.JSONDecodeError):
        raise ValueError('El catálogo de Copernicus no ha devuelto escenas SSM válidas.') from None
    return [scenes[day] for day in sorted(scenes, reverse=True)]


def _credentials():
    return tuple(os.environ.get('HIDROCAUMAX_CDSE_' + name, '').strip()
                 for name in ('TOKEN', 'ACCESS_KEY', 'SECRET_KEY'))


def available_credentials():
    """Presence only. Never send or store a secret when listing dates."""
    token, key, secret = _credentials()
    return bool(token or (key and secret))


def _signed_s3(path, key, secret):
    """AWS SigV4 GET for the CDSE S3 endpoint, region 'default' per CDSE."""
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    payload = hashlib.sha256(b'').hexdigest()
    signed = 'host;x-amz-content-sha256;x-amz-date'
    canonical = (f'GET\n{path}\n\nhost:{_S3_HOST}\nx-amz-content-sha256:{payload}\n'
                 f'x-amz-date:{stamp}\n\n{signed}\n{payload}')
    scope = f'{stamp[:8]}/default/s3/aws4_request'
    message = f'AWS4-HMAC-SHA256\n{stamp}\n{scope}\n' + hashlib.sha256(canonical.encode()).hexdigest()
    signing_key = ('AWS4' + secret).encode()
    for field in scope.split('/'):
        signing_key = hmac.digest(signing_key, field.encode(), 'sha256')
    signature = hmac.digest(signing_key, message.encode(), 'sha256').hex()
    return {'x-amz-date': stamp, 'x-amz-content-sha256': payload,
            'Authorization': f'AWS4-HMAC-SHA256 Credential={key}/{scope}, '
                             f'SignedHeaders={signed}, Signature={signature}'}


def _download(scene, token, cancel):
    url = _url(scene)
    env_token, key, secret = _credentials()
    token = (token or env_token).strip()
    if token:
        token = re.sub(r'^Bearer +', '', token, flags=re.I)
        if not re.fullmatch(r'[A-Za-z0-9._~+/-]+=*', token):
            raise ValueError('El token de Copernicus Data Space no es válido.')
        headers = {'Authorization': 'Bearer ' + token}
    elif key and secret:
        if not re.fullmatch(r'[A-Za-z0-9._-]+', key):
            raise ValueError('La clave de acceso S3 de Copernicus no es válida.')
        name = _filename(scene['date'], scene['id'])
        path = f"{_S3_ROOT}/{scene['date'].replace('-', '/')}/{scene['id']}/{name}"
        url, headers = 'https://' + _S3_HOST + path, _signed_s3(path, key, secret)
    else:
        raise ValueError('Para descargar SSM, indica un token de Copernicus Data Space '
                         '(HIDROCAUMAX_CDSE_TOKEN) o abre el GeoTIFF original. ' + TOKEN_URL)
    return _read(url, headers, _LIMIT, cancel)


def _validate(product, scene, grid, cancel):
    _check(cancel)
    if product != 's1_ssm' or scene.get('product') != product:
        raise ValueError('Escena de humedad del suelo incompatible.')
    name = _filename(scene.get('date'), scene.get('id', ''))
    w, h, gt = grid['width'], grid['height'], grid['gt']
    if (not all(isinstance(n, int) and 1 <= n <= 8192 for n in (w, h))
            or w * h > 12_000_000 or len(gt) != 6 or not all(map(math.isfinite, gt))
            or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]):
        raise ValueError('Malla de salida SSM no válida o demasiado grande.')
    crs = osr.SpatialReference()
    if (crs.ImportFromWkt(grid['wkt']) != 0 or not crs.IsProjected()
            or not math.isclose(crs.GetLinearUnits(), 1.)):
        raise ValueError('Se requiere una malla proyectada en metros.')
    return name


def _project(path, scene, grid, cancel, progress):
    _check(cancel)
    src = gdal.OpenEx(path, gdal.OF_READONLY | gdal.OF_RASTER, allowed_drivers=['GTiff'],
                      open_options=['GEOREF_SOURCES=INTERNAL'])
    wgs = osr.SpatialReference()
    wgs.ImportFromEPSG(4326)
    if (src is None or src.RasterCount != 1 or src.RasterXSize != 6832 or src.RasterYSize != 4144
            or not np.allclose(src.GetGeoTransform(), _GT, rtol=0., atol=1e-7)
            or src.GetSpatialRef() is None or not src.GetSpatialRef().IsSameGeogCS(wgs)
            or not src.GetSpatialRef().IsGeographic()):
        raise ValueError('Se requiere el GeoTIFF original de SSM Europa a 1 km.')
    band = src.GetRasterBand(1)
    if (band.DataType != gdal.GDT_Byte or band.GetNoDataValue() not in (None, 255)
            or band.GetScale() not in (None, .5, 1.) or band.GetOffset() not in (None, 0.)):
        raise ValueError('El ráster no tiene la codificación original de SSM v1.')
    out = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 1, gdal.GDT_Byte)
    out.SetProjection(grid['wkt'])
    out.SetGeoTransform(grid['gt'])
    out.GetRasterBand(1).Fill(255)
    progress(75.)
    _check(cancel)
    # Nearest preserves every flag. Interpolation could mix water or missing
    # codes into apparent soil moisture. GDAL returns the raw unscaled bytes.
    if gdal.ReprojectImage(src, out, None, None, gdal.GRA_NearestNeighbour) != 0:
        raise ValueError('No se pudo reproyectar la humedad del suelo.')
    _check(cancel)
    raw = out.ReadAsArray()
    if raw is None or not np.any(raw <= 200):
        raise ValueError(f"SSM · {scene['date']}. No hay observaciones válidas en esta zona. "
                         'Elige otra fecha de paso de Sentinel-1.')
    # 241/242 exceed dry/wet reference, 251 water, 252 low sensitivity,
    # 253 steep slope, 255 no retrieval. Never assign them a saturation.
    values = raw.astype(np.float32) * .5
    values[raw > 200] = np.nan
    progress(100.)
    return values


def fetch(product, scene, grid, mask_clouds, cancel, progress, *, token=None):
    """Return percent saturation (float32) on the requested grid, NaN where invalid."""
    _validate(product, scene, grid, cancel)
    progress(10.)
    data = _download(scene, token, cancel)
    if not data.startswith((b'II*\0', b'MM\0*', b'II+\0', b'MM\0+')):
        raise ValueError('Copernicus no devolvió el GeoTIFF SSM solicitado.')
    progress(65.)
    path = f'/vsimem/hidrocaumax_ssm_{uuid4().hex}.tiff'
    try:
        gdal.FileFromMemBuffer(path, data)
        return _project(path, scene, grid, cancel, progress)
    finally:
        gdal.Unlink(path)


def fetch_local(key, scene, grid, path, cancel, progress):
    """Use only the original SSM file for that exact acquisition, never NOISE or a quicklook."""
    name = _validate(key, scene, grid, cancel)
    source = Path(path)
    if (source.name.lower() not in (name.lower(), name.lower()[:-1])
            or not source.is_file() or source.stat().st_size > _LIMIT):
        raise ValueError(f'Elige el GeoTIFF SSM original del día seleccionado, {name}.')
    return _project(str(source.resolve()), scene, grid, cancel, progress)
