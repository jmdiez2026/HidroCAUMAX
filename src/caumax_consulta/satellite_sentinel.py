"""Sentinel-2 L2A, ventanas COG públicas de Earth Search para el visor de cuenca.

https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a
https://registry.opendata.aws/sentinel-2-l2a-cogs/
"""
from contextlib import contextmanager
from datetime import date
import json
import math
import re
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import numpy as np
from osgeo import gdal


_CATALOG = 'https://earth-search.aws.element84.com/v1/search'
_BUCKET = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/'
_COLLECTION = 'sentinel-2-l2a'
_BANDS = {'red': 'B04', 'green': 'B03', 'blue': 'B02', 'nir': 'B08',
          'swir16': 'B11', 'swir22': 'B12', 'scl': 'SCL'}
_CHANNELS = {'s2_rgb': ('red', 'green', 'blue'), 's2_ndvi': ('nir', 'red'),
             's2_ndmi': ('nir', 'swir16'), 's2_nbr': ('nir', 'swir22'),
             's2_bsi': ('swir16', 'red', 'nir', 'blue'), 's2_mirbi': ('swir16', 'swir22')}
_SOURCE = 'Copernicus Sentinel-2 L2A · Earth Search / AWS'
PRODUCTS = tuple(
    dict(id=key, label='Sentinel-2 · ' + title, resolution=metres,
         kind='rgb' if key == 's2_rgb' else 'index', note=f'{note} · {_SOURCE}')
    for key, title, metres, note in (
        ('s2_rgb', 'Color natural', 10, 'Rojo, verde y azul (B04, B03, B02)'),
        ('s2_ndvi', 'NDVI · Vegetación', 10, 'Vegetación (B08 − B04) / (B08 + B04)'),
        ('s2_ndmi', 'NDMI · Humedad de la vegetación', 20, 'Humedad (B08 − B11) / (B08 + B11)'),
        ('s2_nbr', 'NBR · Áreas quemadas', 20, 'Índice de quemado (B08 − B12) / (B08 + B12)'),
        ('s2_bsi', 'BSI · Suelo desnudo y erosión', 20, 'Suelo expuesto · Contrasta con el NDVI, la pendiente y la lluvia'),
    )
)
# Earth Search retains assets by default, even with an explicit field list.
_FIELDS = ('id,properties.datetime,properties.eo:cloud_cover,properties.grid:code,'
           'properties.created,properties.earthsearch:boa_offset_applied,-links,-geometry,'
           '-assets.*-jp2,-assets.nir0*,-assets.rededge*,-assets.preview,-assets.thumbnail,'
           '-assets.*metadata,-assets.visual,-assets.snow,-assets.cloud,-assets.coastal,'
           '-assets.aot,-assets.wvp,-assets.*.proj:*,-assets.*.eo:bands')
_PAGE_SIZE = 200
_MAX_ITEMS = 4000
_MAX_PAGE_BYTES = 8 * 1024 * 1024
_MAX_PIXELS = 12_000_000
_BLOCK = 1536


def _check(cancel):
    if cancel():
        raise InterruptedError('Consulta de Sentinel-2 cancelada.')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _page(params, cancel):
    req = Request(_CATALOG + '?' + urlencode(params),
                  headers={'User-Agent': 'HidroCAUMAX QGIS', 'Accept': 'application/geo+json'})
    data = bytearray()
    try:
        with build_opener(_NoRedirect()).open(req, timeout=16) as response:
            while True:
                _check(cancel)
                chunk = response.read(64 * 1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > _MAX_PAGE_BYTES:
                    raise ValueError('Respuesta excesiva de Earth Search. Acorta el intervalo de fechas.')
        result = json.loads(data)
    except InterruptedError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f'No se pudo consultar Sentinel-2 en Earth Search. {error}') from error
    if not isinstance(result, dict) or not isinstance(result.get('features'), list):
        raise ValueError('Earth Search no ha devuelto un catálogo de imágenes válido.')
    return result


def _asset_url(href, name):
    # A scene may have come from a saved document. Only allow public GeoTIFFs
    # of this collection, never GDAL virtual paths, service redirects or JP2.
    if not isinstance(href, str) or not href.startswith(_BUCKET) or not re.fullmatch(
            r'[0-9]{1,2}/[A-Z]/[A-Z]{2}/[0-9]{4}/[0-9]{1,2}/S2[A-Z]_[A-Z0-9_]+_L2A/'
            + _BANDS[name] + r'\.tif', href[len(_BUCKET):]):
        raise ValueError('Banda Sentinel-2 ajena al almacén público de GeoTIFF.')
    return href


def _item(feature, product):
    props = feature['properties']
    when = props['datetime']
    cloud = float(props['eo:cloud_cover'])
    if feature['collection'] != _COLLECTION or not 0 <= cloud <= 100:
        return None
    assets = {}
    for key in _BANDS:
        source = feature['assets'].get(key)
        if not source:
            continue
        band = source['raster:bands'][0]
        # Some AWS COGs already contain corrected DN. Subtracting the PB04
        # offset twice would bias both the indices and the RGB display.
        scale = float(band.get('scale', .0001))
        offset = 0. if props.get('earthsearch:boa_offset_applied') else float(band.get('offset', 0.))
        if not (math.isfinite(scale) and scale > 0 and math.isfinite(offset)):
            raise ValueError('Escala de reflectancia no válida.')
        assets[key] = dict(href=_asset_url(source['href'], key), scale=scale,
                           offset=offset, nodata=float(band.get('nodata', 0)))
    if not all(name in assets for name in _CHANNELS[product]):
        return None
    return dict(id=feature['id'], time=when, tile=props['grid:code'], cloud=cloud,
                created=props.get('created', ''), assets=assets)


def search(product, bounds, start, end, cloud, cancel):
    """List actual UTC acquisition dates, newest first. Clouds are tile-level."""
    _check(cancel)
    if product not in _CHANNELS:
        raise ValueError('Producto Sentinel-2 no reconocido.')
    west, south, east, north = map(float, bounds)
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValueError('Extensión geográfica no válida para Sentinel-2.')
    start, end = date.fromisoformat(start).isoformat(), date.fromisoformat(end).isoformat()
    if start > end or not 0 <= cloud <= 100:
        raise ValueError('Comprueba las fechas y la nubosidad de Sentinel-2.')
    params = dict(collections=_COLLECTION, bbox=','.join(map(str, (west, south, east, north))),
                  datetime=f'{start}T00:00:00Z/{end}T23:59:59.999999Z', fields=_FIELDS,
                  query=json.dumps({'eo:cloud_cover': {'lte': cloud}}), limit=_PAGE_SIZE)
    dates, tokens = {}, set()
    for _ in range(_MAX_ITEMS // _PAGE_SIZE):
        _check(cancel)
        page = _page(params, cancel)
        if (page.get('numberMatched') or 0) > _MAX_ITEMS:
            raise ValueError('Demasiadas imágenes Sentinel-2. Acorta el intervalo de fechas.')
        for feature in page['features']:
            _check(cancel)
            try:
                item = _item(feature, product)
                if not item or item['cloud'] > cloud:
                    continue
                day = date.fromisoformat(item['time'][:10]).isoformat()
            except (KeyError, TypeError, IndexError, ValueError):
                # The archive also contains scenes with only JPEG2000 assets.
                continue
            if not start <= day <= end:
                continue
            # Reprocessing can duplicate the same overpass with a millisecond
            # difference. Keep the latest version, retaining other orbits.
            views = dates.setdefault(day, {})
            key = item['tile'], item['time'][:16], item['id'][:3]
            if key not in views or item['created'] > views[key]['created']:
                views[key] = item
        link = next((v for v in page.get('links', []) if v.get('rel') == 'next'), None)
        if link is None:
            break
        # Copy only the cursor. Keep our fixed endpoint and original filters.
        token = parse_qs(urlsplit(link['href']).query).get('next', [''])[0]
        if not token or len(token) > 1024 or token in tokens:
            raise ValueError('Earth Search no permite completar esta consulta. Reduce el intervalo.')
        tokens.add(token)
        params['next'] = token
    else:
        raise ValueError('Demasiadas imágenes Sentinel-2. Acorta el intervalo de fechas.')
    _check(cancel)
    scenes = []
    for day, entries in sorted(dates.items(), reverse=True):
        items = sorted(entries.values(), key=lambda i: (i['cloud'], i['id']))
        amount = len({item['tile'] for item in items})
        clouds = f"{items[-1]['cloud']:.1f}".replace('.', ',')
        detail = ('Hasta ' if len(items) > 1 else '') + clouds + ' % nubes'
        detail += ' · 1 tesela' if amount == 1 else f' · {amount} teselas'
        if len(items) > amount:
            detail += f' · {len(items)} imágenes'
        scenes.append(dict(date=day, detail=detail, items=items))
    return scenes


@contextmanager
def _http_settings():
    """Limit remote raster requests on this worker only, including older GDAL."""
    options = dict(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_CONNECTTIMEOUT='7',
                   GDAL_HTTP_TIMEOUT='18', GDAL_HTTP_MAX_RETRY='1', GDAL_HTTP_RETRY_DELAY='1',
                   GDAL_PAM_ENABLED='NO', GDAL_NUM_THREADS='1')
    previous = {k: gdal.GetThreadLocalConfigOption(k) for k in options}
    try:
        for key, value in options.items():
            gdal.SetThreadLocalConfigOption(key, value)
        yield
    finally:
        for key, value in previous.items():
            gdal.SetThreadLocalConfigOption(key, value)


def _open(name, asset):
    url = _asset_url(asset['href'], name)
    try:
        source = gdal.OpenEx('/vsicurl/' + url, gdal.OF_RASTER | gdal.OF_READONLY,
                             allowed_drivers=['GTiff'])
    except RuntimeError as error:
        raise ValueError(f'No se pudo leer la banda {_BANDS[name]} de Sentinel-2. {error}') from error
    if not source or source.RasterCount != 1:
        raise ValueError(f'No se pudo abrir la banda {_BANDS[name]} de Sentinel-2 en AWS.')
    return source


def _clear(scl):
    # 0 no data, 1 defective, 3 cloud shadows, 8/9 clouds, 10 cirrus.
    return np.isin(scl, [2, 4, 5, 6, 7, 11])


def _masked_source(source, asset, dst, scl, cache, cancel, fire=False):
    """Mask native reflectances *before* any averaging or interpolation.

    The SCL grid is 20 m. A nearest-neighbour label sampled at the centre of
    a coarse output cell cannot exclude cloudy samples elsewhere in the cell.
    Read only the bounded source footprint, with a halo for interpolation.
    """
    w, h = dst.RasterXSize, dst.RasterYSize
    edges = [(x, y) for t in range(9) for x, y in (
        (w * t / 8, 0), (w * t / 8, h), (0, h * t / 8), (w, h * t / 8))]
    transformer = gdal.Transformer(source, dst, [])
    if not transformer:
        raise ValueError('No se pudo transformar la malla de Sentinel-2.')
    points, ok = transformer.TransformPoints(True, edges)
    if not all(ok):
        raise ValueError('No se pudo localizar la ventana de Sentinel-2.')
    xs, ys, _ = zip(*points)
    x0, y0 = max(0, math.floor(min(xs)) - 2), max(0, math.floor(min(ys)) - 2)
    x1 = min(source.RasterXSize, math.ceil(max(xs)) + 2)
    y1 = min(source.RasterYSize, math.ceil(max(ys)) + 2)
    width, height = x1 - x0, y1 - y0
    if min(width, height) <= 0:
        return None
    if width * height > _MAX_PIXELS:
        raise ValueError('La ventana de la máscara de nubes es demasiado grande.')
    gt = source.GetGeoTransform()
    left, top = gdal.ApplyGeoTransform(gt, x0, y0)
    transform = (left, gt[1], gt[2], top, gt[4], gt[5])
    wkt = source.GetProjection()
    key = (wkt, transform, width, height)
    if key not in cache:
        labels = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Byte)
        labels.SetGeoTransform(transform)
        labels.SetProjection(wkt)
        ok = gdal.Warp(labels, scl, resampleAlg='near', dstNodata=0,
                       warpOptions=['INIT_DEST=NO_DATA'], callback=lambda *_: int(not cancel()))
        _check(cancel)
        if not ok:
            raise ValueError('No se pudo proyectar la máscara de nubes de Sentinel-2.')
        cache[key] = (np.isin(labels.ReadAsArray(), [4, 5]) if fire
                      else _clear(labels.ReadAsArray()))
    valid = cache[key]
    if not valid.any():
        return None
    _check(cancel)
    samples = source.ReadAsArray(x0, y0, width, height, callback=lambda *_: int(not cancel()))
    _check(cancel)
    if samples is None:
        raise ValueError('No se pudieron leer los píxeles de Sentinel-2.')
    samples[~valid] = asset['nodata']
    native = gdal.GetDriverByName('MEM').Create('', width, height, 1, source.GetRasterBand(1).DataType)
    native.SetGeoTransform(transform)
    native.SetProjection(wkt)
    if native.GetRasterBand(1).WriteArray(samples) != 0:
        raise ValueError('No se pudo aplicar la máscara de nubes de Sentinel-2.')
    return native


def _window(source, name, asset, grid, window, cancel, scl, cache, fire=False):
    """Warp a bounded source region into one target window."""
    x, y, width, height = window
    left, dx, rx, top, ry, dy = grid['gt']
    dst = gdal.GetDriverByName('MEM').Create('', width, height, 1, gdal.GDT_Float32)
    dst.SetProjection(grid['wkt'])
    dst.SetGeoTransform((left + x * dx + y * rx, dx, rx, top + x * ry + y * dy, ry, dy))
    alg = 'average' if dx > 1.5 * abs(source.GetGeoTransform()[1]) else 'bilinear'
    try:
        if scl is not None:
            source = _masked_source(source, asset, dst, scl, cache, cancel, fire)
            if source is None:
                return np.full((height, width), np.nan, np.float32)
        ok = gdal.Warp(dst, source, srcNodata=asset['nodata'], dstNodata=0, resampleAlg=alg,
                       warpOptions=['INIT_DEST=NO_DATA'], warpMemoryLimit=32,
                       callback=lambda *_: int(not cancel()))
    except RuntimeError as error:
        _check(cancel)
        raise ValueError(f'No se pudo proyectar la banda {_BANDS[name]} de Sentinel-2. {error}') from error
    _check(cancel)
    if not ok:
        raise ValueError(f'No se pudo leer la ventana de Sentinel-2 en la banda {_BANDS[name]}.')
    values = dst.ReadAsArray()
    values[values == 0] = np.nan
    values *= asset['scale']
    values += asset['offset']
    return values


def _merge(output, values, product=None):
    """Fill transparent gaps with a second tile, never mixing spectral bands."""
    valid = np.ones(values[0].shape, dtype=bool)
    for band in values:
        valid &= np.isfinite(band)
    if output.ndim == 3:
        valid &= output[3] == 0
        for channel, band in enumerate(values):
            # Fixed display curve so dates remain visually comparable.
            output[channel][valid] = np.rint(255 * np.sqrt(np.clip(band[valid] / .32, 0, 1)))
        output[3][valid] = 255
    else:
        if len(values) == 4:
            # BSI combines four reflectances from one and the same scene.
            swir, red, nir, blue = values
            valid &= (swir >= 0) & (red >= 0) & (nir >= 0) & (blue >= 0)
            near, other = swir + red, nir + blue
        elif len(values) == 2 and product == 's2_mirbi':
            swir16, swir22 = values
            valid &= (swir16 >= 0) & (swir22 >= 0)
            valid &= np.isnan(output)
            output[valid] = 10. * swir22[valid] - 9.8 * swir16[valid] + 2.
            return
        else:
            near, other = values
        total = near + other
        valid &= np.isnan(output) & (total > 0) & (near >= 0) & (other >= 0)
        np.divide(near - other, total, out=output, where=valid)


def fetch(product, scene, grid, mask_clouds, cancel, progress):
    """Return a float32 index (NaN outside coverage) or band-first uint8 RGBA."""
    _check(cancel)
    if product not in _CHANNELS:
        raise ValueError('Producto Sentinel-2 no reconocido.')
    width, height = grid['width'], grid['height']
    if min(width, height) <= 0 or max(width, height) > 8192 or width * height > _MAX_PIXELS:
        raise ValueError('La malla de Sentinel-2 debe tener hasta 8192 píxeles por lado y 12 millones en total.')
    items = sorted(scene['items'], key=lambda i: (i['cloud'], i['id']))
    if not items or len(items) > 60:
        raise ValueError('Comprueba la fecha y reduce la extensión de Sentinel-2.')
    if mask_clouds:
        items = [item for item in items if 'scl' in item['assets']]
        if not items:
            raise ValueError('Falta la banda SCL de Sentinel-2 para esta fecha.')
    output = (np.zeros((4, height, width), dtype=np.uint8) if product == 's2_rgb'
              else np.full((height, width), np.nan, dtype=np.float32))
    keys = _CHANNELS[product]
    # Bound native 10 m reads, even when output pixels are as large as 320 m.
    block = min(_BLOCK, max(1, int(_BLOCK * 10 / grid['gt'][1]))) if mask_clouds else _BLOCK
    windows = [(x, y, min(block, width - x), min(block, height - y))
               for y in range(0, height, block) for x in range(0, width, block)]
    total = len(items) * len(windows) * len(keys)
    done = 0
    progress(0.)
    with _http_settings():
        for item in items:
            sources = {}
            assets = item['assets']
            try:
                for window in windows:
                    _check(cancel)
                    x, y, w, h = window
                    view = output[..., y:y+h, x:x+w]
                    if (np.all(view[3]) if view.ndim == 3 else np.isfinite(view).all()):
                        done += len(keys)
                        continue
                    values = []
                    cache = {}
                    if mask_clouds and 'scl' not in sources:
                        sources['scl'] = _open('scl', assets['scl'])
                    for key in keys:
                        _check(cancel)
                        if key not in assets:
                            raise ValueError(f'Falta la banda {_BANDS[key]} de Sentinel-2 para esta fecha.')
                        if key not in sources:
                            sources[key] = _open(key, assets[key])
                        values.append(_window(sources[key], key, assets[key], grid, window, cancel,
                                              sources.get('scl'), cache))
                        done += 1
                        if done < total:
                            progress(100. * done / total)
                    _merge(view, values, product)
            finally:
                sources.clear()
    _check(cancel)
    progress(100.)
    return output


# Internal fire product: all indices are derived from the same observation
# for each pixel, independently of the ordinary NBR viewer.
FIRE_KEYS = ('s2_nbr', 's2_ndvi', 's2_ndmi', 's2_mirbi')


def fetch_fire(scene, grid, cancel, progress):
    """Spectral stack using only SCL vegetation/non-vegetated native samples.

    A second acquisition can fill gaps, but can never mix individual bands or
    indices with the first. SCL is mandatory even when the viewer mask is off.
    """
    _check(cancel)
    width, height = grid['width'], grid['height']
    if min(width, height) <= 0 or max(width, height) > 8192 or width * height > _MAX_PIXELS:
        raise ValueError('Malla de incendios demasiado grande.')
    bands = ('nir', 'red', 'swir16', 'swir22')
    items = sorted(scene.get('items', []), key=lambda i: (i['cloud'], i['id']))
    if len(items) > 60:
        raise ValueError('Reduce la extensión de Sentinel-2.')
    items = [i for i in items if all(k in i['assets'] for k in (*bands, 'scl'))]
    if not items:
        raise ValueError('Faltan las bandas espectrales completas o SCL para incendios.')
    outputs = {key: np.full((height, width), np.nan, np.float32) for key in FIRE_KEYS}
    block = min(_BLOCK, max(1, int(_BLOCK * 10 / grid['gt'][1])))
    windows = [(x, y, min(block, width-x), min(block, height-y))
               for y in range(0, height, block) for x in range(0, width, block)]
    total = len(items) * len(windows)
    done = 0
    progress(0.)
    with _http_settings():
        for item in items:
            assets = item['assets']
            sources = {}
            try:
                for window in windows:
                    _check(cancel)
                    x, y, w, h = window
                    views = {k: a[y:y+h, x:x+w] for k, a in outputs.items()}
                    if not np.isfinite(views['s2_nbr']).all():
                        cache = {}
                        if not sources:
                            sources.update({k: _open(k, assets[k]) for k in (*bands, 'scl')})
                        nir, red, swir16, swir22 = [
                            _window(sources[k], k, assets[k], grid, window, cancel,
                                    sources['scl'], cache, fire=True) for k in bands]
                        valid = np.isnan(views['s2_nbr'])
                        for a in (nir, red, swir16, swir22):
                            valid &= np.isfinite(a) & (a >= 0)
                        valid &= (nir + red > 0) & (nir + swir16 > 0) & (nir + swir22 > 0)
                        for key, other in (('s2_nbr', swir22), ('s2_ndvi', red), ('s2_ndmi', swir16)):
                            np.divide(nir-other, nir+other, out=views[key], where=valid)
                        views['s2_mirbi'][valid] = 10*swir22[valid] - 9.8*swir16[valid] + 2
                    done += 1
                    progress(100. * done / total)
            finally:
                sources.clear()
    _check(cancel)
    return outputs
