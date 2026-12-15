"""Meteosat MTG FCI + LEO MW · H SAF H40B, via the public EUMETView service.

Enumerate actual UTC observations (WMTS) and request the exact corresponding
numeric coverage (WCS). WMS maps can silently substitute the nearest time.
https://view.eumetsat.int/geoserver/wcs?service=WCS&version=2.0.1&request=DescribeCoverage&coverageId=mtg_fd__h40b
"""
from datetime import date, datetime, timedelta
from http.client import HTTPException
import math
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
from xml.etree import ElementTree

import numpy as np
from osgeo import gdal, osr


SOURCE_URL = 'https://hsaf.meteoam.it/service/detail.php?product=H40B'
_BASE = 'https://view.eumetsat.int/geoserver/'
_STEP = 140. / 9000  # WCS DescribeCoverage, EPSG:4326, grid spanning −70° to +70°.
_NODATA = -99.
PRODUCTS = (
    dict(id='h40b', label='Meteosat · H SAF H40B · Intensidad de lluvia', kind='rate',
         resolution=1000, units='mm/h', legend=SOURCE_URL, credit='Copyright EUMETSAT',
         note='H SAF H40B · Copyright EUMETSAT. Tasa instantánea estimada en mm/h cada 10 min, '
              'según disponibilidad. Resolución de 2 km en el nadir, más gruesa en España. '
              'La salida a 1 km conserva la malla de consulta sin añadir detalle. '
              'Cada imagen representa un instante, no la lluvia acumulada.'),
)


def _check(cancel):
    if cancel():
        raise InterruptedError('Consulta de Meteosat cancelada.')


def _open(req, cancel, deadline):
    """Retry one transient gateway failure, preserving the exact observation."""
    try:
        return urlopen(req, timeout=30)
    except HTTPError as exc:
        if (exc.code not in (502, 503, 504)
                or (exc.headers or {}).get('Retry-After') not in (None, '0', '1')):
            raise
        exc.close()
    for _ in range(10):
        _check(cancel)
        sleep(.1)
    _check(cancel)
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError('Tiempo de espera agotado.')
    return urlopen(req, timeout=min(remaining, 30))


def _request(service, params, limit, cancel):
    _check(cancel)
    url = _BASE + service + '?' + urlencode(params, doseq=True, safe=':/,()')
    req = Request(url, headers={'User-Agent': 'HidroCAUMAX QGIS'})
    deadline = monotonic() + 55
    data = bytearray()
    try:
        with _open(req, cancel, deadline) as response:
            while True:
                _check(cancel)
                if monotonic() > deadline:
                    raise TimeoutError('Tiempo de espera agotado.')
                block = response.read(65536)
                if not block:
                    break
                data.extend(block)
                if len(data) > limit:
                    raise ValueError('Respuesta de EUMETView demasiado grande.')
    except InterruptedError:
        raise
    except HTTPError as exc:
        _check(cancel)
        if exc.code == 404 and service == 'wcs':
            raise ValueError('H40B no disponible para esa hora UTC. Actualiza las fechas.') from exc
        raise RuntimeError(f'EUMETView no respondió a la consulta H40B (HTTP {exc.code}).') from exc
    except (OSError, HTTPException) as exc:
        _check(cancel)
        raise RuntimeError(f'No se pudo consultar Meteosat H40B. {exc}') from exc
    _check(cancel)
    return bytes(data)


def _times(raw):
    """Parse GetDomainValues, including a valid empty time window."""
    if b'<!ENTITY' in raw or b'<!DOCTYPE' in raw:
        raise ValueError('Catálogo XML de Meteosat H40B no válido.')
    try:
        doc = ElementTree.fromstring(raw)
        domain = doc.find('{*}Domain')
        if domain is None or doc.findtext('{*}Identifier') != 'time':
            raise ValueError()
        fields = (domain.text or '').strip().split(',') if domain.text else []
        if int(doc.findtext('{*}Size', '-1')) != len(fields):
            raise ValueError()
        instants = set()
        for item in fields:
            item = item.strip()
            stamp = datetime.fromisoformat(item[:-1] + '+00:00')
            if not item.endswith('Z') or stamp.second or stamp.microsecond or stamp.utcoffset() != timedelta():
                raise ValueError()
            instants.add(stamp.strftime('%Y-%m-%dT%H:%MZ'))
        return instants
    except (ValueError, ElementTree.ParseError) as exc:
        raise ValueError('EUMETView no devolvió un listado válido de horas H40B.') from exc


def search(product, bounds, start, end, cloud, cancel):
    """Use actual slots and preserve gaps. Cloud filtering is not applicable."""
    _check(cancel)
    west, south, east, north = bounds
    if product != 'h40b' or not (-70 <= west < east <= 70 and -70 <= south < north <= 70):
        raise ValueError('Producto o zona fuera de la cobertura de Meteosat H40B.')
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if not 0 <= (last - first).days < 366:
        raise ValueError('Elige de 1 a 366 días para Meteosat H40B.')
    times = set()
    while first <= last:
        # 60 days = at most 8,640 nominal slots, below the 10,000-value limit.
        stop = min(first + timedelta(days=59), last)
        params = dict(service='WMTS', version='1.0.0', request='GetDomainValues',
                      layer='mtg_fd:h40b', domain='time', limit=10000,
                      time=f'{first}T00:00:00Z/{stop}T23:59:59Z')
        raw = _request('gwc/service/wmts', params, 512 * 1024, cancel)
        times.update(t for t in _times(raw) if first.isoformat() <= t[:10] <= stop.isoformat())
        first = stop + timedelta(days=1)
    _check(cancel)
    return [dict(date=t, product=product, detail='H40B · mm/h') for t in sorted(times, reverse=True)]


def _window(grid):
    """Request whole native pixels and one extra pixel around the target."""
    width, height, gt = grid['width'], grid['height'], grid['gt']
    if (not all(isinstance(n, int) and 1 <= n <= 8192 for n in (width, height))
            or width * height > 12_000_000 or len(gt) != 6 or not all(map(math.isfinite, gt))
            or gt[1] <= 0 or gt[5] >= 0 or gt[2] or gt[4]):
        raise ValueError('Malla de salida de Meteosat no válida.')
    target, wgs = osr.SpatialReference(), osr.SpatialReference()
    if (target.ImportFromWkt(grid['wkt']) != 0 or not target.IsProjected()
            or not math.isclose(target.GetLinearUnits(), 1.) or wgs.ImportFromEPSG(4326) != 0):
        raise ValueError('Meteosat requiere una malla proyectada en metros.')
    for crs in (target, wgs):
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    west, south, east, north = osr.CoordinateTransformation(target, wgs).TransformBounds(
        gt[0], gt[3] + gt[5] * height, gt[0] + gt[1] * width, gt[3], 21)
    if not (-70 <= west < east <= 70 and -70 <= south < north <= 70):
        raise ValueError('Malla fuera de la cobertura de Meteosat H40B.')
    x0, y0 = (max(-4500, math.floor(v / _STEP) - 1) for v in (west, south))
    x1, y1 = (min(4500, math.ceil(v / _STEP) + 1) for v in (east, north))
    if max(x1 - x0, y1 - y0) > 1024:
        raise ValueError('Reduce la zona de consulta de Meteosat H40B.')
    return x0 * _STEP, y1 * _STEP, x1 - x0, y1 - y0


def _decode(raw, window):
    """Read physical mm/h, not the quality band or the original packed NetCDF."""
    if not raw.startswith((b'II*\x00', b'MM\x00*')):
        raise ValueError('EUMETView no devolvió el GeoTIFF de H40B.')
    x, y, width, height = window
    path = f'/vsimem/hidrocaumax_h40b_{uuid4().hex}.tif'
    ds = band = None
    try:
        gdal.FileFromMemBuffer(path, raw)
        # GeoServer writes the second (quality) band without TIFF ExtraSamples.
        gdal.PushErrorHandler('CPLQuietErrorHandler')
        try:
            ds = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
        finally:
            gdal.PopErrorHandler()
        if (ds is None or ds.RasterCount != 2 or (ds.RasterXSize, ds.RasterYSize) != (width, height)
                or not ds.GetSpatialRef() or ds.GetSpatialRef().GetAuthorityCode(None) != '4326'
                or not np.allclose(ds.GetGeoTransform(), (x, _STEP, 0., y, 0., -_STEP),
                                   atol=1e-8, rtol=0)):
            raise ValueError('La cobertura H40B no coincide con la malla solicitada.')
        band = ds.GetRasterBand(1)
        if (band.DataType not in (gdal.GDT_Float32, gdal.GDT_Float64)
                or band.GetScale() not in (None, 1.) or band.GetOffset() not in (None, 0.)
                or band.GetNoDataValue() != _NODATA):
            raise ValueError('La escala de la tasa H40B ha cambiado.')
        rate = band.ReadAsArray()
        if rate is None:
            raise ValueError('No se pudo leer la intensidad de lluvia H40B.')
        # H SAF PUM-40B, p. 14: packed 0..2000 times 0.1, missing −990.
        # EUMETView already unpacks these values to 0..200 mm/h and −99.
        rate[~np.isfinite(rate) | (rate < 0) | (rate > 200)] = _NODATA
        src = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Float32)
        src.SetProjection(ds.GetProjection())
        src.SetGeoTransform(ds.GetGeoTransform())
        src.GetRasterBand(1).SetNoDataValue(_NODATA)
        src.GetRasterBand(1).WriteArray(rate)
        return src
    finally:
        band = ds = None
        gdal.Unlink(path)


def fetch(product, scene, grid, mask_clouds, cancel, progress):
    """Exact-time rate on the caller's metric grid, with dry zero distinct from NoData."""
    _check(cancel)
    stamp = scene.get('date', '')
    try:
        parsed = datetime.strptime(stamp, '%Y-%m-%dT%H:%MZ')
        if (product != 'h40b' or scene.get('product') != product
                or parsed.strftime('%Y-%m-%dT%H:%MZ') != stamp):
            raise ValueError()
    except (ValueError, TypeError) as exc:
        raise ValueError('Selecciona una observación UTC de Meteosat H40B.') from exc
    window = _window(grid)
    x, y, width, height = window
    params = dict(service='WCS', version='2.0.1', request='GetCoverage', coverageId='mtg_fd__h40b',
                  subset=[f'Lat({y-height*_STEP:.12f},{y:.12f})', f'Long({x:.12f},{x+width*_STEP:.12f})',
                          f'time("{stamp[:-1]}:00Z")'], format='image/tiff', compression='DEFLATE')
    progress(10.)
    data = _request('wcs', params, 32 * 1024**2, cancel)
    progress(65.)
    _check(cancel)
    src = _decode(data, window)
    dst = gdal.GetDriverByName('MEM').Create('', grid['width'], grid['height'], 1, gdal.GDT_Float32)
    dst.SetProjection(grid['wkt'])
    dst.SetGeoTransform(grid['gt'])
    dst.GetRasterBand(1).SetNoDataValue(_NODATA)
    dst.GetRasterBand(1).Fill(_NODATA)
    _check(cancel)
    if gdal.ReprojectImage(src, dst, src.GetProjection(), grid['wkt'], gdal.GRA_NearestNeighbour) != 0:
        raise ValueError('No se pudo reproyectar la intensidad de lluvia H40B.')
    _check(cancel)
    data = dst.ReadAsArray()
    data[data == _NODATA] = np.nan
    if not np.any(np.isfinite(data)):
        raise ValueError('Meteosat H40B sin datos válidos para esta zona y hora UTC.')
    progress(100.)
    return data
