"""Regional CLC2000 polygons, including Spain's five-digit classes, from geoEuskadi."""

import hashlib
from http.client import HTTPException
import json
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4

from osgeo import gdal

from .clc2000_source import CLC_LEGEND, _check_cancelled


EUSKADI_NAME = 'geoEuskadi · CLC2000'
EUSKADI_DATASET_URL = 'https://opendata.euskadi.eus/catalogo/-/corine-land-cover-pais-vasco/'
EUSKADI_ATTRIBUTION = 'CLC2000 · Eusko Jaurlaritza / Gobierno Vasco · geoEuskadi · CC BY 3.0'
_STEM = 'CT_CLC00_100000_ETRS89'
_URL = ('https://www.geo.euskadi.eus/cartografia/DatosDescarga/Cartografia_Basica/'
        f'Cobertura_Usos_del_Suelo/{_STEM}.zip')
# The official SHP omits its PRJ. Only the verified ETRS89 / UTM 30N release
# (geoEuskadi metadata md_IDEEu_CLC_2000_es) can be given EPSG:25830 implicitly.
_SHA256 = '5d5ff8b6ac71d7b6ebdce4b94a009151a346f97b43eef27d74894764a2d158bb'
_MAX_BYTES = 8 * 1024 * 1024


def _cache_path():
    from qgis.PyQt.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    return Path(base) / 'HidroCAUMAX' / 'CLC2000' / f'{_STEM}.zip' if base else None


def _verified_archive(stream, cancelled):
    data = bytearray()
    while chunk := stream.read(256 * 1024):
        _check_cancelled(cancelled)
        data.extend(chunk)
        if len(data) > _MAX_BYTES:
            return None
    return bytes(data) if hashlib.sha256(data).hexdigest() == _SHA256 else None


def _archive(cancelled):
    path = _cache_path()
    if path:
        try:
            with path.open('rb') as stream:
                data = _verified_archive(stream, cancelled)
            if data:
                return data
        except InterruptedError:
            raise
        except OSError:
            pass
    _check_cancelled(cancelled)
    request = Request(_URL, headers={'User-Agent': 'HidroCAUMAX QGIS'})
    with urlopen(request, timeout=15) as response:
        data = _verified_archive(response, cancelled)
    if data and path:
        from qgis.PyQt.QtCore import QIODevice, QSaveFile
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            out = QSaveFile(str(path))
            if out.open(QIODevice.WriteOnly) and out.write(data) == len(data):
                out.commit()
        except OSError:
            pass  # The current clip still works with a read-only cache.
    return data


def _features(data, extent, cancelled):
    archive = f'/vsimem/hidrocaumax-euskadi-{uuid4().hex}.zip'
    gdal.FileFromMemBuffer(archive, data)
    dataset = layer = None
    try:
        dataset = gdal.OpenEx(f'/vsizip/{archive}/{_STEM}.shp', gdal.OF_VECTOR | gdal.OF_READONLY)
        if dataset is None:
            return None
        layer = dataset.GetLayer(0)
        layer.SetSpatialFilterRect(*extent)
        features = []
        for feature in layer:
            _check_cancelled(cancelled)
            code = str(feature.GetField('CODE_00')).strip()
            if code == '99999':  # Four unclassified polygons, not a land use.
                continue
            if len(code) != 5 or not code.isdigit() or code[:3] not in CLC_LEGEND:
                return None
            geometry = feature.GetGeometryRef()
            if geometry is not None and not geometry.IsEmpty():
                features.append(dict(type='Feature', properties=dict(clc_code=code),
                                     geometry=json.loads(geometry.ExportToJson())))
        return features
    finally:
        layer = dataset = None
        gdal.Unlink(archive)


def fetch_euskadi_clc(extent, cancelled=None):
    """Return all intersecting polygons. The caller handles partial regional coverage."""
    left, bottom, right, top = extent
    if not (max(left, 463519) < min(right, 603154) and max(bottom, 4702304) < min(top, 4812089)):
        return None
    _check_cancelled(cancelled)
    try:
        data = _archive(cancelled)
        _check_cancelled(cancelled)
        features = _features(data, extent, cancelled) if data else None
    except InterruptedError:
        raise
    except (OSError, HTTPException, RuntimeError, ValueError):
        return None
    if not features:
        return None
    return dict(type='FeatureCollection', features=features,
                crs=dict(type='name', properties=dict(name='EPSG:25830')),
                source=dict(name=EUSKADI_NAME, url=EUSKADI_DATASET_URL, attribution=EUSKADI_ATTRIBUTION))
