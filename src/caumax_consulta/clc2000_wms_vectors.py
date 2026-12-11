"""Retrieve the original coded CORINE 2000 polygons via the historical IGN WMS."""

import json
import math
import re
import time
from html import unescape
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from osgeo import gdal

from .clc2000 import CLC_NAMES, _polygons
from .clc2000_source import CLC_ATTRIBUTION
from .clc2000_wms import HISTORICAL_LAYER_NAME, HISTORICAL_WMS_URL


_KML_FORMAT = 'application/vnd.google-earth.kml+xml'
_METRES_PER_PIXEL = 50
_MAX_IMAGE_SIDE = 2048
_MAX_REQUESTS = 32
_REQUEST_TIMEOUT = 12
_TOTAL_TIMEOUT = 50
_MAX_KML_BYTES = 32 * 1024 * 1024
_MAX_TOTAL_BYTES = 96 * 1024 * 1024
_KML_ATTRIBUTE = re.compile(
    r'<span\s+class="atr-name">\s*(id_polygon|codigo_n3)\s*</span>\s*:\s*'
    r'</strong>\s*<span\s+class="atr-value">([^<]+)</span>',
    re.IGNORECASE,
)


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Consulta del WMS histórico CORINE 2000 cancelada.')


def _tiles(bounds):
    left, bottom, right, top = extent = tuple(map(float, bounds))
    width, height = right - left, top - bottom
    if not all(map(math.isfinite, (*extent, width, height))) or width <= 0 or height <= 0:
        raise ValueError('La extensión de la consulta WMS CORINE 2000 no es válida.')

    # CORINE 2000 is drawn up to 1:350,000. Keep each GetMap within that
    # scale while bounding the image dimensions required by the WMS.
    span = _MAX_IMAGE_SIDE * _METRES_PER_PIXEL
    cols = math.ceil(width / span)
    rows = math.ceil(height / span)
    if cols * rows > _MAX_REQUESTS:
        raise RuntimeError('La extensión supera el tamaño de consulta del WMS CORINE 2000.')
    dx, dy = width / cols, height / rows
    for row in range(rows):
        ymax = top if row + 1 == rows else bottom + (row + 1) * dy
        for col in range(cols):
            xmax = right if col + 1 == cols else left + (col + 1) * dx
            yield left + col * dx, bottom + row * dy, xmax, ymax


def _download_kml(bounds, deadline, cancelled):
    _check_cancelled(cancelled)
    left, bottom, right, top = bounds
    request = Request(HISTORICAL_WMS_URL + '?' + urlencode({
        'SERVICE': 'WMS',
        'VERSION': '1.3.0',
        'REQUEST': 'GetMap',
        'LAYERS': HISTORICAL_LAYER_NAME,
        'STYLES': 'corine',
        'CRS': 'EPSG:25830',
        'BBOX': ','.join(map(str, bounds)),
        'WIDTH': min(_MAX_IMAGE_SIDE, max(32, math.ceil((right - left) / _METRES_PER_PIXEL))),
        'HEIGHT': min(_MAX_IMAGE_SIDE, max(32, math.ceil((top - bottom) / _METRES_PER_PIXEL))),
        'FORMAT': _KML_FORMAT,
        # A KML geometry score of 100 selects actual vectors instead of
        # overlay images. The GeoJSON map output simplifies the polygons.
        'FORMAT_OPTIONS': 'kmscore:100',
    }), headers={'Accept': _KML_FORMAT, 'User-Agent': 'HidroCAUMAX QGIS'})
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError('Se agotó el tiempo de consulta del WMS histórico CORINE 2000.')

    try:
        with urlopen(request, timeout=min(_REQUEST_TIMEOUT, remaining)) as response:
            if response.headers.get_content_type() != _KML_FORMAT:
                raise RuntimeError('El WMS histórico CORINE 2000 no devolvió los polígonos KML solicitados.')
            body = bytearray()
            while True:
                _check_cancelled(cancelled)
                if time.monotonic() >= deadline:
                    raise RuntimeError('Se agotó el tiempo de consulta del WMS histórico CORINE 2000.')
                chunk = response.read1(128 * 1024)
                if not chunk:
                    break
                body.extend(chunk)
                if len(body) > _MAX_KML_BYTES:
                    raise RuntimeError('Los polígonos del WMS histórico CORINE 2000 superan el tamaño de descarga.')
    except InterruptedError:
        raise
    except (OSError, HTTPException) as error:
        raise RuntimeError(f'No responde el WMS histórico CORINE 2000 ({error}).') from error

    if (re.search(br'</(?:[\w.-]+:)?kml>\s*$', body[-512:]) is None
            or re.search(br'<!\s*(?:DOCTYPE|ENTITY)|<(?:[\w.-]+:)?(?:NetworkLink|GroundOverlay)\b',
                         body, re.IGNORECASE)):
        raise RuntimeError('La respuesta KML del WMS histórico CORINE 2000 no es válida.')
    return bytes(body)


def _coded_polygons(payload, cancelled):
    _check_cancelled(cancelled)
    path = f'/vsimem/hidrocaumax-clc2000-{uuid4().hex}.kml'
    gdal.FileFromMemBuffer(path, payload)
    dataset = None
    try:
        dataset = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=['LIBKML', 'KML'])
        if dataset is None or dataset.GetLayerCount() != 1:
            raise RuntimeError('El WMS histórico CORINE 2000 no contiene una capa KML válida.')
        layer = dataset.GetLayer(0)
        if layer.GetSpatialRef() is None or not layer.GetSpatialRef().IsGeographic():
            raise RuntimeError('No se pudo determinar el CRS de los polígonos WMS CORINE 2000.')
        features = []
        for feature in layer:
            _check_cancelled(cancelled)
            geometry = feature.GetGeometryRef()
            if geometry is None:
                continue
            # An IGN placemark can also contain a point used to draw its label.
            polygon = _polygons(geometry)
            if polygon.IsEmpty():
                continue
            polygon.FlattenTo2D()
            values = {name.casefold(): value for name, value in feature.items().items()}
            description = str(values.get('description') or '')
            attributes = {name.casefold(): unescape(value).strip()
                          for name, value in _KML_ATTRIBUTE.findall(description)}
            code = str(values.get('codigo_n3') or attributes.get('codigo_n3') or '').strip()
            identifier = str(values.get('id_polygon') or attributes.get('id_polygon') or '').strip()
            xmin, xmax, ymin, ymax = polygon.GetEnvelope()
            if (code not in CLC_NAMES or not identifier or len(identifier) > 128
                    or not (-180 <= xmin <= xmax <= 180 and -90 <= ymin <= ymax <= 90)):
                raise RuntimeError('El WMS histórico CORINE 2000 devolvió un polígono sin código o geometría válidos.')
            features.append((identifier, {
                'type': 'Feature',
                'geometry': json.loads(polygon.ExportToJson()),
                'properties': {'clc_code': code, 'land_use': CLC_NAMES[code]},
            }))
        return features
    finally:
        dataset = None
        gdal.Unlink(path)


def fetch_historical_wms_vectors(bounds, *, cancelled=None):
    """Fetch full CORINE 2000 polygons through KML for an EPSG:25830 bounding box.

    KML returns longitude and latitude. Return a FeatureCollection with an
    explicit EPSG:4326 CRS for the basin's normal vector clipping procedure.
    """
    deadline = time.monotonic() + _TOTAL_TIMEOUT
    total_bytes = 0
    features = {}
    for tile in _tiles(bounds):
        payload = _download_kml(tile, deadline, cancelled)
        total_bytes += len(payload)
        if total_bytes > _MAX_TOTAL_BYTES:
            raise RuntimeError('La consulta completa de polígonos WMS CORINE 2000 es demasiado grande.')
        for identifier, feature in _coded_polygons(payload, cancelled):
            if features.setdefault(identifier, feature) != feature:
                raise RuntimeError('El WMS histórico CORINE 2000 devolvió datos contradictorios para un polígono.')
    _check_cancelled(cancelled)
    return {
        'type': 'FeatureCollection',
        'crs': {'type': 'name', 'properties': {'name': 'EPSG:4326'}},
        'features': list(features.values()),
        'source': {
            'name': 'IGN · WMS histórico CORINE 2000',
            'url': HISTORICAL_WMS_URL,
            'attribution': CLC_ATTRIBUTION,
        },
    }
