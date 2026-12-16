"""Level-five CLC2000 polygons from the Junta de Andalucía (REDIAM)."""

import hashlib
from http.client import HTTPException
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import Request, urlopen

from osgeo import gdal

from .clc2000_source import CLC_LEGEND, _check_cancelled


ANDALUCIA_NAME = 'REDIAM · CLC2000 Andalucía'
ANDALUCIA_ATTRIBUTION = 'CLC2000 · Junta de Andalucía · REDIAM · CC BY 4.0'
_DIRECTORY = ('/01_CARACTERIZACION_TERRITORIO/06_USOS_COBERTURAS/'
              '01_CORINE_LAND_COVER/CLC_1990_2000_Andalucia')
ANDALUCIA_DATASET_URL = 'https://portalrediam.cica.es/descargas?path=' + quote(_DIRECTORY, safe='')
# Download only the vector GeoPackage, not the accompanying imagery.
_URL = ('https://portalrediam.cica.es/descargas/index.php/s/mxHMWXyHfrCxyNK/download?path=' +
        quote(_DIRECTORY + '/InfGeografica/InfVectorial/Gpkg/CLC_90_00.gpkg', safe=''))
_SIZE = 190976000
_SHA256 = '8498f07542c28944640a09f66c5bd6843317f4274998ec42f55a8a4ced8ae716'

# Avoid the large initial download in neighbouring regions. These are the
# inclusive/exclusive X spans (km) of the REDIAM CLC_00 footprint rasterized
# with ALL_TOUCHED on a 5 km grid, from Y=4290 km southwards in EPSG:25830.
# This coarse index only gates network access, never the land-use calculation.
_FOOTPRINT = (
    (310, 330), (305, 340), (295, 340), (290, 355),
    (285, 360), (275, 370, 515, 540), (275, 375, 445, 455, 465, 540), (270, 380, 385, 400, 425, 550),
    (270, 550), (275, 550), (155, 160, 275, 550), (150, 170, 255, 265, 275, 550),
    (150, 170, 245, 265, 270, 550), (145, 185, 240, 550), (135, 190, 195, 210, 240, 545), (125, 210, 240, 555),
    (125, 565), (120, 570), (115, 580), (110, 595),
    (105, 590), (105, 590), (105, 590), (100, 590),
    (100, 590), (100, 595), (100, 600), (105, 600),
    (100, 610), (105, 620), (105, 625), (105, 625),
    (105, 620), (105, 620), (105, 115, 140, 615), (150, 610),
    (160, 610), (170, 610), (175, 605), (180, 605),
    (185, 605), (190, 600), (190, 595), (185, 595),
    (185, 540, 560, 590), (190, 540, 565, 585), (190, 380, 385, 395, 450, 470, 505, 535), (195, 375),
    (195, 370), (200, 365), (205, 360), (205, 325),
    (210, 310), (210, 305), (215, 305), (215, 300),
    (220, 300), (220, 295), (235, 295), (240, 295),
    (250, 285), (255, 270), (490, 505), (495, 505),
)


def _intersects(extent):
    left, bottom, right, top = extent
    for row, spans in enumerate(_FOOTPRINT):
        north = 4290000 - row * 5000
        if max(bottom, north - 5000) < min(top, north):
            for west, east in zip(spans[::2], spans[1::2]):
                if max(left, west * 1000) < min(right, east * 1000):
                    return True
    return False


def _cache_path():
    from qgis.PyQt.QtCore import QStandardPaths
    base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    if base:
        return Path(base) / 'HidroCAUMAX' / 'CLC2000' / 'REDIAM_CLC_90_00.gpkg'
    return None


def _verified(stream, cancelled, target=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := stream.read(512 * 1024):
        _check_cancelled(cancelled)
        size += len(chunk)
        if size > _SIZE:
            return False
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
    return size == _SIZE and digest.hexdigest() == _SHA256


def _inventory(cancelled):
    path = _cache_path()
    if path is None:
        return None
    if path.is_file() and path.stat().st_size == _SIZE:
        with path.open('rb') as stream:
            if _verified(stream, cancelled):
                return path
    path.parent.mkdir(parents=True, exist_ok=True)
    request = Request(_URL, headers={'User-Agent': 'HidroCAUMAX QGIS'})
    with urlopen(request, timeout=25) as response:
        # A cancelled or truncated transfer must never become the cached layer.
        with TemporaryDirectory(dir=path.parent) as folder:
            pending = Path(folder) / path.name
            with pending.open('wb') as target:
                if not _verified(response, cancelled, target):
                    return None
            _check_cancelled(cancelled)
            pending.replace(path)
    return path


def _features(path, extent, cancelled):
    dataset = gdal.OpenEx(str(path), gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['GPKG'])
    if dataset is None:
        return None
    # Do not use CLC_90 or the change layer. This original release is EPSG:3042
    # (ETRS89 / UTM 30N, north/east axes). OGR reads its geometries as easting,
    # northing, i.e. already in the EPSG:25830 convention used by the caller.
    layer = dataset.GetLayerByName('CLC_00')
    if layer is None:
        return None
    crs = layer.GetSpatialRef()
    if (crs is None or crs.GetAuthorityCode(None) != '3042'
            or list(crs.GetDataAxisToSRSAxisMapping()) != [2, 1]):
        return None
    layer.SetSpatialFilterRect(*extent)
    features = []
    for feature in layer:
        _check_cancelled(cancelled)
        code = str(feature.GetField('code_00_5')).strip()
        if len(code) != 5 or not code.isascii() or not code.isdigit() or code[:3] not in CLC_LEGEND:
            return None
        geometry = feature.GetGeometryRef()
        if geometry is not None and not geometry.IsEmpty():
            features.append(dict(type='Feature', properties=dict(clc_code=code),
                                 geometry=json.loads(geometry.ExportToJson())))
    return features


def fetch_andalucia_clc(extent, cancelled=None):
    """Return original polygons intersecting an EPSG:25830 box, including coastal classes."""
    if not _intersects(extent):
        return None
    _check_cancelled(cancelled)
    try:
        path = _inventory(cancelled)
        _check_cancelled(cancelled)
        features = _features(path, extent, cancelled) if path else None
    except InterruptedError:
        raise
    except (OSError, HTTPException, RuntimeError, ValueError):
        return None
    if not features:
        return None
    return dict(type='FeatureCollection', features=features,
                crs=dict(type='name', properties=dict(name='EPSG:25830')),
                source=dict(name=ANDALUCIA_NAME, url=ANDALUCIA_DATASET_URL,
                            attribution=ANDALUCIA_ATTRIBUTION))
