"""Portable offline satellite consultations. Only the files of the current query travel."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile, BadZipFile, ZIP_DEFLATED
import json
import math
import os
import re
import shutil

import numpy as np
from osgeo import gdal, osr
from qgis.PyQt.QtGui import QImage

from . import satellite_output as output

_DOCUMENT = 'hidrosat.json'
_QUERY = 'consulta.json'
_AUTO = 'revision_incendios/propuesta_automatica/'
_BACK = 'revision_incendios/fondos_sentinel2/'
_LIMIT = 12_000_000  # same bound as StudyArea.grid
_MAX_JSON = 32 * 1024**2
_SECRET = {'authorization', 'password', 'token', 'secret', 'access_token', 'credentials',
           'api_key', 'refresh_token', 'secret_key', 'access_key', 'session_token'}
_TAG = '$hidrosat'


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Operación de satélite cancelada.')


def _require(condition):
    if not condition:
        raise ValueError('El archivo de satélite está incompleto o tiene datos incompatibles.')


def _inventory(query, candidates):
    """Derive exact names independently, never use arbitrary paths from the manifest."""
    from . import satellite_sentinel, satellite_ssm, satellite_gibs, satellite_rainfall, satellite_radar
    providers = satellite_sentinel, satellite_ssm, satellite_gibs, satellite_rainfall, satellite_radar
    key = query['product']
    product = next((p for module in providers for p in module.PRODUCTS if p['id'] == key), None)
    _require(product is not None)
    grid = query['grid']
    w, h = grid['width'], grid['height']
    _require(type(w) is int and type(h) is int and 0 < w <= 8192 and 0 < h <= 8192 and w*h <= _LIMIT)
    gt = grid['gt'] = tuple(grid['gt'])
    _require(len(gt) == 6 and all(math.isfinite(x) for x in gt)
             and gt[1] > 0 and gt[5] == -gt[1] and gt[2] == gt[4] == 0)
    rows = query['observations']
    _require(1 <= len(rows) <= 3 and rows[0]['label'] == 'A' and
             (len(rows) == 1 or rows[1]['label'] == 'B'))
    days = [output._stamp(r['day']) for r in rows[:2]]
    stamps = [s.replace(':', '') for s in days]
    names = [f'{key}_{day}.tif' for day in stamps]
    if len(rows) == 3:
        tag = 'dNBR' if key == 's2_nbr' else 'B-A'
        names.append(f'{key}_{tag}_{stamps[0]}_{stamps[1]}.tif')
    _require([r['file'] for r in rows] == names and len(set(names)) == len(names))
    fire = query.get('fire')
    if fire:
        _require(key == 's2_nbr' and len(days) == 2)
        for obs in fire['observations']:
            _require(obs['day'] in days)
            expected = {k: 'fire_' + k + '_' + obs['day'].replace(':', '') + '.tif'
                        for k in satellite_sentinel.FIRE_KEYS}
            _require(obs['files'] == expected)
            names.extend(expected.values())
        if fire['ready']:
            _require(sorted(o['day'] for o in fire['observations']) == sorted(days))
            names.extend(_AUTO + name for name in ('clasificacion_automatica.tif',
                         'puntuacion_evidencia_heuristica.tif', 'dnbr_incendio.tif', 'propuesta.json'))
            for name in candidates:
                if re.fullmatch(_BACK + r'Sentinel2_ColorNatural_(\d{4}-\d\d-\d\d)_[0-9a-f]{16}\.tif', name):
                    if name[len(_BACK+'Sentinel2_ColorNatural_'):][:10] in days:
                        names.append(name)
    return product, names


def _encode(value, bundle):
    """Only numeric array bytes and plain data, never Python objects or pickles."""
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, dict):
        _require(_TAG not in value and all(isinstance(k, str) for k in value))
        return {k: _encode(v, bundle) for k,v in value.items() if k.lower() not in _SECRET}
    if isinstance(value, list):
        return [_encode(v, bundle) for v in value]
    if isinstance(value, tuple):
        return {_TAG: 'tuple', 'items': [_encode(v, bundle) for v in value]}
    if isinstance(value, (bytes, np.ndarray)):
        name = f'datos/{len(bundle.filelist)}.bin'
        if isinstance(value, bytes):
            bundle.writestr(name, value, compress_type=ZIP_DEFLATED)
            return {_TAG: 'bytes', 'file': name}
        _require(value.dtype.kind in 'biuf' and value.size <= _LIMIT*4)
        bundle.writestr(name, value.tobytes(), compress_type=ZIP_DEFLATED)
        return {_TAG: 'array', 'file': name, 'shape': value.shape, 'dtype': value.dtype.str}
    return value


def _decode(value, bundle, pending):
    if isinstance(value, list):
        return [_decode(v, bundle, pending) for v in value]
    if not isinstance(value, dict):
        return value
    if _TAG not in value:
        return {k: _decode(v, bundle, pending) for k,v in value.items()}
    if value[_TAG] == 'tuple':
        return tuple(_decode(v, bundle, pending) for v in value['items'])
    name = value['file']
    _require(re.fullmatch(r'datos/\d+\.bin', name) and name in pending)
    pending.remove(name)
    if value[_TAG] == 'bytes':
        return bundle.read(name)
    shape = value['shape']
    _require(value[_TAG] == 'array' and re.fullmatch(r'[<>|][biuf][1248]', value['dtype'])
             and len(shape) <= 4 and all(type(n) is int and 0 <= n <= _LIMIT for n in shape))
    dtype = np.dtype(value['dtype'])
    _require(math.prod(shape) <= _LIMIT*4 and math.prod(shape)*dtype.itemsize == bundle.getinfo(name).file_size)
    return np.frombuffer(bundle.read(name), dtype=dtype).reshape(shape).copy()


def _dump(bundle, name, obj):
    data = json.dumps(obj, ensure_ascii=False, allow_nan=False).encode('utf-8')
    _require(len(data) <= _MAX_JSON)
    bundle.writestr(name, data, compress_type=ZIP_DEFLATED)


def _pack(bundle, result, state, cancelled, progress):
    root = Path(result['folder']).resolve(strict=True)
    metadata = root / _QUERY
    _require(metadata.resolve() == metadata and metadata.stat().st_size <= _MAX_JSON)
    query = json.loads(metadata.read_text(encoding='utf-8'))
    product, names = _inventory(query, [p.relative_to(root).as_posix() for p in
                                       (root/_BACK).glob('Sentinel2_ColorNatural_*.tif')])
    _require(product['id'] == result['product']['id'] and query['grid'] == result['grid']
             and query['observations'] == json.loads(json.dumps(result['rows'])))
    _dump(bundle, _QUERY, query)
    for i, name in enumerate(names):
        _check(cancelled)
        path = root / name
        _require(path.resolve() == path and path.is_file() and path.stat().st_size <= 256 * 1024**2)
        bundle.write(path, name)
        progress(70*(i+1)/len(names))
    emphasis = {}
    for key, image in result.get('emphasis', {}).items():
        _require(image.format() == QImage.Format_Grayscale8)
        view = image.constBits()
        view.setsize(image.bytesPerLine()*image.height())
        emphasis[key] = np.frombuffer(view, dtype=np.uint8).reshape(image.height(), -1)[:, :image.width()].copy()
    _check(cancelled)
    from .satellite_episode import prepare
    state = prepare(state, result, bundle, cancelled)
    data = dict(state=state, boundary=result['boundary'], emphasis=emphasis, values=result.get('zone_values', {}))
    _dump(bundle, _DOCUMENT, dict(schema=1, data=_encode(data, bundle)))
    _check(cancelled)


def save_archive(destination, result, state, cancelled=lambda:False, progress=lambda x:None):
    """Complete an archive beside its destination before replacing an earlier save."""
    destination = Path(destination).absolute()
    _require(destination.suffix.lower() in ('.hidrosat', '.hidrosatelite'))
    _check(cancelled)
    with TemporaryDirectory(dir=destination.parent, prefix='.hidrosat-') as tmp:
        package = Path(tmp)/'consulta.zip'
        with ZipFile(package, 'w') as bundle:
            _pack(bundle, result, state, cancelled, progress)
            _limits(bundle)
        _check(cancelled)
        os.replace(package, destination)
    progress(100)
    return destination


def _limits(bundle):
    members = bundle.infolist()
    _require(len(members) <= 128 and len(set(bundle.namelist())) == len(members)
             and sum(m.file_size for m in members) <= 2 * 1024**3)
    for m in members:
        _require(not (m.flag_bits & 1) and m.file_size <= (
            _MAX_JSON if m.filename.endswith('.json') else 256 * 1024**2))


def _preview(path, grid, product, delta):
    ds = gdal.OpenEx(str(path), gdal.OF_RASTER | gdal.OF_READONLY, allowed_drivers=['GTiff'])
    key = product['id']
    numeric = product['kind'] in ('index','rate','soil')
    _require(ds is not None and ds.RasterXSize == grid['width'] and ds.RasterYSize == grid['height']
             and ds.RasterCount == (1 if numeric else 4) and ds.GetGeoTransform() == grid['gt']
             and ds.GetMetadataItem('HIDROCAUMAX_PRODUCT') == 'SATELLITE'
             and ds.GetMetadataItem('PRODUCT_ID') == key)
    crs = osr.SpatialReference()
    _require(crs.ImportFromWkt(grid['wkt']) == 0 and ds.GetSpatialRef() and ds.GetSpatialRef().IsSame(crs))
    data = ds.ReadAsArray()
    if numeric:
        _require(data.dtype == np.float32)
        data[data == output.NODATA] = np.nan
    else:
        _require(data.dtype == np.uint8)
    return output._preview(data, output.palette(key, delta))


def _read(bundle, target, cancelled, progress):
    _limits(bundle)
    document = json.loads(bundle.read(_DOCUMENT))
    _require(document['schema'] == 1)
    query = json.loads(bundle.read(_QUERY))
    grid = query['grid']
    product, names = _inventory(query, bundle.namelist())
    pending = set(bundle.namelist()) - {_DOCUMENT, _QUERY}
    _require(set(names) <= pending)
    pending.difference_update(names)
    data = _decode(document['data'], bundle, pending)
    from . import satellite_episode
    review = data['state'].get('review')
    if review and review.get('po') is not None:
        _require(set(satellite_episode.NAMES) <= pending)
        names.extend(satellite_episode.NAMES)
        pending.difference_update(satellite_episode.NAMES)
    _require(not pending and isinstance(data['state'], dict) and isinstance(data['boundary'], str))
    # Only generated names, no extractall or caller-controlled directory traversal.
    for i, name in enumerate([_QUERY] + names):
        _check(cancelled)
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with bundle.open(name) as source, path.open('xb') as out:
            shutil.copyfileobj(source, out, length=1024**2)
        progress(60*(i+1)/(len(names)+1))
    rows = query['observations']
    previews = []
    for i, row in enumerate(rows):
        _check(cancelled)
        previews.append(_preview(target/row['file'], grid, product, i == 2))
        progress(60+25*(i+1)/len(rows))
    stats = query['statistics']
    zones = stats.get('zones', {})
    values = data['values']
    _require(set(values) == set(zones))
    for key, values_array in values.items():
        _require(values_array.shape == (zones[key]['valid_cells'],))
    emphasis = {}
    for key, alpha in data['emphasis'].items():
        _require(key in zones and alpha.shape == (grid['height'],grid['width']) and alpha.dtype == np.uint8)
        image, pixels = output._image_buffer(grid['width'],grid['height'],QImage.Format_Grayscale8)
        pixels[:, :grid['width']] = alpha
        emphasis[key] = image
    fire = query.get('fire')
    classification = None
    if fire and fire['ready']:
        from .satellite_burn_io import _read as read_band
        base = target / _AUTO
        classes = read_band(base/'clasificacion_automatica.tif',grid)
        _require(np.all(np.isnan(classes) | np.isin(classes,[0,1,2,3,4])))
        # Early project files wrote the ancillary dNBR band as Byte. Use the
        # strict NBR pair instead to preserve fractions and acquisition order.
        first, last = sorted(fire['observations'], key=lambda obs: obs['day'])
        def nbr(obs):
            return read_band(target/obs['files']['s2_nbr'], grid, feature='s2_nbr', day=obs['day'])
        dnbr = nbr(first) - nbr(last)
        dnbr[np.isnan(classes)] = np.nan
        classification = dict(classes=np.where(np.isnan(classes),-1,classes).astype(np.int8),
                              score=read_band(base/'puntuacion_evidencia_heuristica.tif',grid),
                              dnbr=dnbr,
                              days=sorted(row['day'] for row in rows[:2]),
                              valid_cells=int(np.isfinite(classes).sum()))
    result = dict(rows=rows, product=product, grid=grid, stats=stats, boundary=data['boundary'],
                  previews=previews, emphasis=emphasis, zone_values=values, fire=fire,
                  fire_classification=classification)
    satellite_episode.validate(data['state'], result, target)
    return result, data['state']


def load_archive(source, output_parent, cancelled=lambda:False, progress=lambda x:None):
    """Restore a distinct working copy, with no network or access to the old folder."""
    _check(cancelled)
    parent = Path(output_parent).absolute()
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent, prefix='.hidrosat-') as tmp:
        staging = Path(tmp)/'consulta'
        staging.mkdir()
        try:
            with ZipFile(source, 'r') as bundle:
                result, state = _read(bundle, staging, cancelled, progress)
        except (BadZipFile, KeyError, TypeError, IndexError, AttributeError, RecursionError, OverflowError) as error:
            raise ValueError('Consulta de satélite dañada o no compatible.') from error
        _check(cancelled)
        result['folder'] = parent / ('Satélite_' + uuid4().hex)
        staging.rename(result['folder'])
    review = state.get('review')
    if review and review.get('po') is not None:
        from .satellite_episode import restored_pair
        review['po']['rasters'] = restored_pair(result['folder'])
    progress(100)
    return result, state
