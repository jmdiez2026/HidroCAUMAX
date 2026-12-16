"""Optional, self-contained imagery for the 3D terrain. No GUI or AI services.

Inputs are existing georeferenced layers or public imagery for the DEM footprint.
Only RGB textures are stretched. Index values retain their own grids and NoData.
"""
from datetime import date, datetime, timedelta
from hashlib import sha256
from http.client import HTTPException
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from . import satellite_sentinel as s2
from . import view3d_products as products


_PNOA = 'https://www.ign.es/wms-inspire/pnoa-ma'
_EARTH = 'https://earth-search.aws.element84.com/v1'
_KEYS = ('natural', 'infra', 'ndvi', 'ndmi', 'nbr')
_NUMERIC = ('ndvi', 'ndmi', 'nbr', 'h40b', 'ssm')
_FILES = {'natural': 'Natural', 'infra': 'Infrarrojo', 'ndvi': 'NDVI', 'ndmi': 'NDMI', 'nbr': 'NBR'}
_ERRORS = (ValueError, RuntimeError, OSError, HTTPException, IndexError, KeyError, TypeError)


def _check(cancel):
    if cancel():
        raise InterruptedError('Preparación de imágenes cancelada.')


def _grid(dem, step, limit=2048):
    """Same outer edges even when a row has an odd number of 5 m cells."""
    x, dx, _, y, _, dy = dem['gt']
    w, h = dem['width'] * dx, -dem['height'] * dy
    step = max(step, w / limit, h / limit)
    cols, rows = max(1, round(w / step)), max(1, round(h / step))
    return dict(gt=(x, w / cols, 0., y, 0., -h / rows), width=cols, height=rows, wkt=dem['wkt'])


def _bounds(grid):
    x, dx, _, y, _, dy = grid['gt']
    return x, y + grid['height'] * dy, x + grid['width'] * dx, y


def _lonlat(grid):
    src, dst = osr.SpatialReference(), osr.SpatialReference()
    src.ImportFromWkt(grid['wkt'])
    dst.ImportFromEPSG(4326)
    for crs in (src, dst):
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return osr.CoordinateTransformation(src, dst).TransformBounds(*_bounds(grid), 17)


def _reachable(url, cancel):
    """A short public catalogue check with no location or layer names."""
    _check(cancel)
    try:
        with urlopen(Request(url, headers={'User-Agent': 'HidroCAUMAX QGIS'}), timeout=3) as reply:
            return bool(reply.read(1))
    except InterruptedError:
        raise
    except (OSError, HTTPException):
        return False


def _orthophoto(grid, cancel):
    crs = osr.SpatialReference()
    crs.ImportFromWkt(grid['wkt'])
    code = crs.GetAuthorityCode(None)
    if not code or not crs.IsProjected():
        raise ValueError('Se requiere una malla proyectada con código EPSG.')
    # The IGN service may switch to satellite imagery for small-scale requests.
    if max(grid['gt'][1], -grid['gt'][5]) > 19:
        raise ValueError('Extensión demasiado grande para obtener una ortofoto del PNOA.')
    query = urlencode(dict(SERVICE='WMS', VERSION='1.3.0', REQUEST='GetMap',
                           LAYERS='OI.OrthoimageCoverage', STYLES='', CRS='EPSG:' + code,
                           BBOX=','.join(f'{v:.4f}' for v in _bounds(grid)),
                           WIDTH=grid['width'], HEIGHT=grid['height'], FORMAT='image/jpeg'), safe=':,/')
    req = Request(_PNOA + '?' + query, headers={'User-Agent': 'HidroCAUMAX QGIS'})
    raw = bytearray()
    deadline = monotonic() + 30
    with urlopen(req, timeout=16) as reply:
        while True:
            _check(cancel)
            if monotonic() > deadline or len(raw) > 24 * 1024**2:
                raise ValueError('Respuesta excesiva del servicio PNOA.')
            chunk = reply.read(65536)
            if not chunk:
                break
            raw.extend(chunk)
    if not raw.startswith(b'\xff\xd8'):
        raise ValueError('El IGN no devolvió una ortofoto JPEG.')
    path = f'/vsimem/hidrocaumax_pnoa_{uuid4().hex}.jpg'
    ds = None
    try:
        gdal.FileFromMemBuffer(path, bytes(raw))
        ds = gdal.OpenEx(path, gdal.OF_RASTER, allowed_drivers=['JPEG'])
        if not ds or (ds.RasterXSize, ds.RasterYSize, ds.RasterCount) != (
                grid['width'], grid['height'], 3):
            raise ValueError('La ortofoto no corresponde a la malla solicitada.')
        data = ds.ReadAsArray()
        if data is None or data.min() == data.max():
            raise ValueError('Sin cobertura de ortofoto para el área.')
        return data.transpose(1, 2, 0).copy()
    finally:
        ds = None
        gdal.Unlink(path)


def _identify(ds, path):
    # Treat differences as derived products, never as individual observations.
    product = ds.GetMetadataItem('PRODUCT_ID') or ''
    when = ds.GetMetadataItem('DATE_UTC')
    if ds.GetMetadataItem('DATE_A') or ds.GetMetadataItem('DATE_B') or '_b-a_' in path.stem.lower():
        return None
    if product == 'pnoa' or (not product and 'pnoa' in path.stem.lower()):
        return '', 'ortho'
    if product:
        key = {'s2_rgb': 'natural', 's2_infra': 'infra', 's2_ndvi': 'ndvi',
               's2_ndmi': 'ndmi', 's2_nbr': 'nbr', 'h40b': 'h40b', 's1_ssm': 'ssm'}.get(product)
    else:
        match = re.fullmatch(r'(\d{8})_(Natural|Infrarrojo|NDVI|NDMI|NBR)(?:_\d+m)?', path.stem, re.I)
        if not match:
            return None
        when = match[1][:4] + '-' + match[1][4:6] + '-' + match[1][6:]
        key = match[2].lower().replace('infrarrojo', 'infra')
    if key and when:
        if key == 'h40b':
            stamp = datetime.fromisoformat(when[:-1] + '+00:00' if when.endswith('Z') else when)
            if stamp.utcoffset() != timedelta() or stamp.second or stamp.microsecond:
                return None
            return stamp.strftime('%Y-%m-%dT%H:%MZ'), key
        return date.fromisoformat(when).isoformat(), key


def _read_local(path, grids, known, dates, cancel, observations, preferred):
    if path.suffix.lower() not in ('.tif', '.tiff') or not path.is_file():
        return
    ds = gdal.OpenEx(str(path), gdal.OF_RASTER, allowed_drivers=['GTiff'])
    if not ds or not ds.GetProjection():
        return
    asset = _identify(ds, path)
    if not asset or asset in known:
        return
    day, key = asset
    if key in observations:
        if key in preferred or day in observations[key]:
            return
    elif day and dates and day not in dates:
        return
    grid, index = grids[key], key in _NUMERIC
    if ds.RasterCount not in ((1,) if index else (3, 4)):
        return
    dst = gdal.Warp('', ds, format='MEM', dstSRS=grid['wkt'], outputBounds=_bounds(grid),
                    width=grid['width'], height=grid['height'], resampleAlg='near',
                    outputType=gdal.GDT_Float32 if index else gdal.GDT_Byte,
                    dstNodata=-9999 if index else None, callback=lambda *_: int(not cancel()))
    _check(cancel)
    if dst:
        data = dst.ReadAsArray()
        if index:
            low, high = {'h40b': (0, 200), 'ssm': (0, 100)}.get(key, (-1, 1))
            data[~((data >= low) & (data <= high))] = np.nan
            if not np.isfinite(data).any():
                return
            if key in observations:
                rows = observations[key]
                rows[day] = data
                if len(rows) > 2:
                    del rows[min(rows)]
                return
        else:
            if len(data) == 4:
                data[:3, data[3] == 0] = 0
            data = data[:3].transpose(1, 2, 0).copy()
            if not data.any():
                return
        known[asset] = (data, ds.GetMetadataItem('ORIGIN') or 'Capa local · ' + path.name)


def _save(path, grid, key, day, image, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    index = key in _NUMERIC
    tmp = path.with_name('.' + uuid4().hex + '.tif')
    ds = None
    try:
        ds = gdal.GetDriverByName('GTiff').Create(str(tmp), grid['width'], grid['height'],
              1 if index else 3, gdal.GDT_Float32 if index else gdal.GDT_Byte,
              options=['TILED=YES', 'COMPRESS=DEFLATE', 'PREDICTOR=3' if index else 'PREDICTOR=2'])
        if ds is None:
            raise OSError('No se pudo crear ' + path.name)
        ds.SetProjection(grid['wkt'])
        ds.SetGeoTransform(grid['gt'])
        product = 'pnoa' if not day else 's2_' + ('rgb' if key == 'natural' else key)
        ds.SetMetadata(dict(PRODUCT_ID=products.IDS.get(key, product), DATE_UTC=day, ORIGIN=source))
        if key in products.UNITS:
            # Keep copies usable in the portable viewer's GeoTIFF picker.
            ds.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'SATELLITE')
            ds.SetMetadataItem('VARIABLE', 'H40B (mm/h)' if key == 'h40b' else 'SSM (%)')
            ds.GetRasterBand(1).SetUnitType(products.UNITS[key])
        if index:
            ds.GetRasterBand(1).SetNoDataValue(-9999)
            pixels = np.where(np.isfinite(image), image, np.float32(-9999))
        else:
            pixels = image.transpose(2, 0, 1)
        if ds.WriteArray(pixels) != 0:
            raise OSError('No se pudo escribir ' + path.name)
        ds.FlushCache()
        ds = None
        tmp.replace(path)
    finally:
        ds = None
        tmp.unlink(missing_ok=True)


def _optical(scene, grid, cancel, progress):
    """Reuse the plugin's validated radiometry, masks and mosaic on shared reads."""
    height, width = grid['height'], grid['width']
    natural = np.zeros((4, height, width), np.uint8)
    infra = np.zeros_like(natural)
    ndvi = np.full((height, width), np.nan, np.float32)
    block = min(s2._BLOCK, max(1, int(s2._BLOCK * 10 / grid['gt'][1])))
    names = ('red', 'green', 'blue', 'nir', 'scl')
    blocks = ((width+block-1)//block) * ((height+block-1)//block)
    work = max(1, len(scene['items']) * blocks * 4)
    completed = 0
    with s2._http_settings():
        for item in scene['items']:
            _check(cancel)
            assets = item['assets']
            if not all(name in assets for name in names):
                continue
            sources = {}
            for y in range(0, height, block):
                for x in range(0, width, block):
                    _check(cancel)
                    cut = np.s_[y:y+block, x:x+block]
                    if np.isfinite(ndvi[cut]).all() and natural[3][cut].all() and infra[3][cut].all():
                        continue
                    if not sources:
                        sources = {name: s2._open(name, assets[name]) for name in names}
                    window = (x, y, min(width-x, block), min(height-y, block))
                    cache = {}
                    bands = []
                    for key in names[:-1]:
                        _check(cancel)
                        bands.append(s2._window(sources[key], key, assets[key], grid, window,
                                                cancel, sources['scl'], cache))
                        completed += 1
                        progress(completed / work)
                    r, g, b, nir = bands
                    s2._merge(natural[(slice(None),) + cut], (r, g, b))
                    s2._merge(infra[(slice(None),) + cut], (nir, r, g))
                    s2._merge(ndvi[cut], (nir, r))
            sources.clear()
    return dict(natural=natural[:3].transpose(1, 2, 0), infra=infra[:3].transpose(1, 2, 0), ndvi=ndvi)


def _candidates(grid, selected, known, cancel, explicit):
    bounds = _lonlat(grid)
    today = date.today()
    start = today - timedelta(days=183)
    # Respect dates selected in the satellite module, including older observations.
    for day in selected:
        if not _complete(known, day):
            yield from s2.search('s2_rgb', bounds, day, day, 100, cancel)
    if explicit or len(selected) == 2:
        return
    days = s2.search('s2_rgb', bounds, start.isoformat(), today.isoformat(), 35, cancel)
    remaining = [entry for entry in days if entry['date'] not in selected]
    # Prefer low-cloud scenes roughly three months apart, with fallback if a
    # footprint intersects a tile which has no clear pixels at this location.
    for offset in (0, 90):
        if len(selected) == 2:
            break
        target = today - timedelta(days=offset)
        reference = date.fromisoformat(selected[0]) if selected else None
        if reference and reference > today - timedelta(days=45):
            target = today - timedelta(days=90)

        def score(scene):
            distance = abs((target - date.fromisoformat(scene['date'])).days)
            return distance + 2 * max(i['cloud'] for i in scene['items'])

        for scene in sorted(remaining, key=score)[:2]:
            remaining.remove(scene)
            yield scene
            if scene['date'] in selected:
                break


def _complete(known, day):
    return all((day, key) in known for key in _KEYS)


def _satellite(grid, grids, known, selected, cancel, progress, explicit):
    if max(grid['width'] * grid['gt'][1], -grid['height'] * grid['gt'][5]) > 65000:
        raise ValueError('Para esta extensión utiliza imágenes locales de Satélite.')
    start = 30.
    for scene in _candidates(grid, selected, known, cancel, explicit):
        _check(cancel)
        end = (start + 80.) * .5
        span = end - start
        day = scene['date']
        if _complete(known, day):
            continue
        if not all((day, k) in known for k in ('infra', 'natural', 'ndvi')):
            optical = _optical(scene, grids['natural'], cancel,
                               lambda fraction: progress(start + .7 * span * fraction))
            if np.isfinite(optical['ndvi']).mean() < .1 and day not in selected:
                start = end
                continue
        else:
            optical = {}
        credit = f'Contains modified Copernicus Sentinel data ({day[:4]}) · ' + ', '.join(
            item['id'] for item in scene['items'])
        for key, image in optical.items():
            valid = np.isfinite(image).any() if key == 'ndvi' else image.any()
            if valid:
                known.setdefault((day, key), (image, credit))
        if day not in selected and any((day, k) in known for k in _KEYS):
            selected.append(day)
        if day in selected:
            for key, band, offset in (('ndmi', 'swir16', .7), ('nbr', 'swir22', .85)):
                if (day, key) in known:
                    continue
                items = [item for item in scene['items']
                         if all(k in item['assets'] for k in ('nir', 'scl', band))]
                if not items:
                    continue
                try:
                    index = s2.fetch('s2_' + key, dict(scene, items=items), grids[key], True, cancel,
                                     lambda pct: progress(start + span * (offset + .0015 * pct)))
                    if np.isfinite(index).any():
                        known[day, key] = index, credit
                except InterruptedError:
                    raise
                except _ERRORS:
                    # Preserve the remaining bands and dates when B11 or B12 is missing.
                    _check(cancel)
        progress(end)
        start = end
        if len(selected) == 2 and all(_complete(known, d) for d in selected):
            break


def prepare(grid, folder, cancel, progress, *, files=(), online=True, cache=None, dates=()):
    """Return optional RGB and numeric textures, preserving the original DEM extent.

    Inputs are copied into the new view folder. A supplied cache is reusable
    offline. RGB is byte HxWx3 and indices are Float32 HxW with NaN outside.
    All network errors are non-fatal. Cancellation still stops the entire task.
    """
    _check(cancel)
    progress(0)
    folder = Path(folder)
    selected = list(dict.fromkeys(date.fromisoformat(day).isoformat() for day in dates))[:2]
    known, warnings = {}, []
    observations = {key: {} for key in products.IDS}
    grids = {key: _grid(grid, 20 if key == 'ndmi' else 10) for key in _KEYS if key != 'nbr'}
    grids['ortho'] = _grid(grid, 5, 3072)
    # Keep the existing PNOA / Sentinel-2 cache identity across the upgrade.
    if cache is not None:
        digest = sha256(json.dumps(grids, sort_keys=True).encode()).hexdigest()[:20]
        cache = Path(cache) / digest
    grids['nbr'] = grids['ndmi']
    grids['h40b'] = grids['ssm'] = _grid(grid, 1000)

    def load(paths, preferred=(), preferred_products=()):
        for item in paths:
            _check(cancel)
            try:
                _read_local(Path(item), grids, known, selected, cancel, observations, preferred_products)
                # Retain two dates at most, always giving project files priority over cache.
                other_days = sorted({d for d, _ in known if d and d not in preferred}, reverse=True)
                for old in other_days[2-len(preferred):]:
                    for key in _KEYS:
                        known.pop((old, key), None)
            except InterruptedError:
                raise
            except _ERRORS:
                _check(cancel)

    load(files)
    project_days = sorted({day for day, _ in known if day}, reverse=True)
    project_products = {key for key, rows in observations.items() if rows}
    if cache is not None and cache.is_dir():
        load(cache.glob('*.tif'), project_days, project_products)
    if not selected:
        cached_days = sorted({d for d, _ in known if d and d not in project_days}, reverse=True)
        selected = (project_days + cached_days)[:2]
    local = set(known)
    progress(10)
    if online and ('', 'ortho') not in known:
        try:
            if _reachable(_PNOA + '?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetCapabilities', cancel):
                image = _orthophoto(grids['ortho'], cancel)
                known['', 'ortho'] = image, 'Obra derivada de PNOA-MA · CC BY 4.0 scne.es'
        except InterruptedError:
            raise
        except _ERRORS as exc:
            warnings.append('PNOA · ' + str(exc)[:155])
    progress(30)
    if online and ((not dates and len(selected) < 2) or not all(_complete(known, day) for day in selected)):
        try:
            if _reachable(_EARTH, cancel):
                _satellite(grid, grids, known, selected, cancel, progress, bool(dates))
        except InterruptedError:
            raise
        except _ERRORS as exc:
            warnings.append('Sentinel-2 · ' + str(exc)[:155])
    _check(cancel)
    progress(80)
    updates = {}
    if online:
        updates = products.supplement(grids['h40b'], _lonlat(grid), observations, project_products,
                                      cancel, _reachable, warnings)
        observations.update(updates)
    _check(cancel)
    progress(90)
    selected = sorted(d for d in selected if any((d, k) in known for k in _KEYS))
    sources = {}
    for (day, key), (data, origin) in known.items():
        _check(cancel)
        if day and day not in selected:
            continue
        relative = ('Sentinel2/' + day.replace('-', '') + '_' + _FILES[key] + '.tif'
                    if day else 'PNOA_MA.tif')
        _save(folder / relative, grids[key], key, day, data, origin)
        sources[relative] = dict(source=origin, date=day or None,
                                 service=_EARTH if day else _PNOA)
        if cache is not None and (day, key) not in local:
            try:
                _save(cache / Path(relative).name, grids[key], key, day, data, origin)
            except _ERRORS:
                pass  # The GeoTIFF in the view is already complete.
    series = {key: [] for key in products.IDS}
    for key, rows in observations.items():
        for slot, (stamp, values) in enumerate(sorted(rows.items())):
            _check(cancel)
            series[key].append(dict(date=stamp, values=values))
            relative = f"{products.FOLDERS[key]}/{products.IDS[key]}_{stamp.replace(':', '')}.tif"
            source = products.SOURCE[key]
            _save(folder / relative, grids[key], key, stamp, values, source)
            sources[relative] = dict(source=source, date=stamp, units=products.UNITS[key],
                                     service=products.SERVICE[key])
            if cache is not None and key in updates:
                try:
                    _save(cache / f'{key}_{slot}.tif', grids[key], key, stamp, values, source)
                except _ERRORS:
                    pass
    ortho = known.get(('', 'ortho'), (None,))[0]
    scenes = [dict(date=day, **{k: known.get((day, k), (None,))[0] for k in _KEYS}) for day in selected]
    if ortho is None:
        warnings.append('Ortofoto no disponible.')
    if len(scenes) < 2:
        warnings.append('No se han obtenido dos fechas de Sentinel-2.')
    if any(not _complete(known, day) for day in selected):
        warnings.append('Hay fechas de Sentinel-2 con productos incompletos.')
    if sources:
        (folder / 'Fuentes_imagenes.json').write_text(json.dumps(sources, ensure_ascii=False, indent=2),
                                                       encoding='utf-8')
    _check(cancel)
    progress(100)
    return dict(ortho=ortho, scenes=scenes, products=series, warnings=warnings, sources=sources)
