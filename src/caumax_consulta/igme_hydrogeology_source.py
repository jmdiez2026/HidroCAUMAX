"""Read the vector polygons of the IGME Hydrogeological Map of Spain 1:1,000,000."""

import json
import math
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


# The numeric indices in the REST and WMS interfaces differ. REST layer 2
# is the geology layer displayed by WMS layer 0 in the reference layer tree.
IGME_LAYER_URL = ('https://mapas.igme.es/gis/rest/services/Cartografia_Tematica/'
                  'IGME_Hidrogeologico_1M/MapServer/2')
IGME_ATTRIBUTION = 'IGME-CSIC · Mapa Hidrogeológico de España 1:1.000.000'
_PAGE_SIZE = 50
_TIMEOUT = 15
_MAX_RESPONSE_BYTES = 64 * 1024 ** 2
_FIELDS = 'OBJECTID,LITO_PERME,LITOL,DES_LITOL,DES_PERME,PERME,EDAD,DES_EDAD'
_CRS = {'type': 'name', 'properties': {'name': 'EPSG:25830'}}


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Consulta hidrogeológica cancelada.')


def _query(parameters, cancelled):
    request = Request(f'{IGME_LAYER_URL}/query?{urlencode(parameters)}', headers={
        'Accept': 'application/json, application/geo+json', 'User-Agent': 'HidroCAUMAX QGIS',
    })
    for attempt in range(2):
        _check_cancelled(cancelled)
        try:
            with urlopen(request, timeout=_TIMEOUT) as response:
                payload = response.read(_MAX_RESPONSE_BYTES + 1)
            break
        except OSError as error:
            transient = not isinstance(error, HTTPError) or error.code in (429, 502, 503, 504)
            if attempt or not transient:
                raise RuntimeError(f'No se pudo consultar la capa hidrogeológica del IGME ({error}).') from error
            sleep(.4)
    _check_cancelled(cancelled)
    if len(payload) > _MAX_RESPONSE_BYTES:
        raise RuntimeError('El tamaño de la respuesta del IGME supera el tamaño admitido.')
    try:
        result = json.loads(payload)
    except ValueError as error:
        raise RuntimeError('El IGME no devolvió datos hidrogeológicos interpretables.') from error
    if not isinstance(result, dict) or result.get('error'):
        raise RuntimeError('El servicio del IGME devolvió un error al consultar las formaciones.')
    return result


def _text(properties, name):
    value = properties.get(name)
    return str(value).strip() if value is not None else ''


def _read_features(ids, cancelled):
    result = _query({
        'objectIds': ','.join(map(str, ids)), 'outFields': _FIELDS,
        'returnGeometry': 'true', 'outSR': 25830, 'f': 'geojson',
    }, cancelled)
    features = result.get('features')
    if (result.get('type') != 'FeatureCollection' or result.get('exceededTransferLimit')
            or not isinstance(features, list)):
        raise RuntimeError('El IGME no devolvió todos los polígonos hidrogeológicos en GeoJSON.')
    published_crs = (result.get('crs') or {}).get('properties', {}).get('name')
    if published_crs not in (
            'EPSG:25830', 'urn:ogc:def:crs:EPSG::25830', 'urn:ogc:def:crs:EPSG:6.9:25830'):
        raise RuntimeError('El IGME devolvió los polígonos en un sistema de coordenadas distinto del solicitado.')
    polygons = {}
    for feature in features:
        _check_cancelled(cancelled)
        properties = feature.get('properties') or {}
        identifier = properties.get('OBJECTID')
        geometry = feature.get('geometry') or {}
        if (type(identifier) is not int or identifier in polygons
                or geometry.get('type') not in ('Polygon', 'MultiPolygon') or not geometry.get('coordinates')):
            raise RuntimeError('La respuesta del IGME contiene un polígono o identificador no válido.')
        family = _text(properties, 'LITO_PERME')
        lithology = _text(properties, 'LITOL')
        code = ','.join(filter(None, (family, lithology)))
        polygons[identifier] = {
            'type': 'Feature', 'id': identifier, 'geometry': geometry,
            'properties': {
                'code': code, 'family': family, 'lithology_code': lithology,
                'name': _text(properties, 'DES_LITOL'), 'description': _text(properties, 'DES_PERME'),
                'age': _text(properties, 'DES_EDAD'), 'age_code': _text(properties, 'EDAD'),
                'permeability_code': _text(properties, 'PERME'),
            },
        }
    if set(polygons) != set(ids):
        raise RuntimeError('El servicio del IGME devolvió una descarga de polígonos incompleta.')
    return [polygons[identifier] for identifier in ids]


def fetch_hydrogeology(bounds, *, cancelled=None):
    """Fetch complete, unsimplified polygons intersecting an EPSG:25830 envelope."""
    _check_cancelled(cancelled)
    left, bottom, right, top = extent = tuple(map(float, bounds))
    if not all(map(math.isfinite, extent)) or right <= left or top <= bottom:
        raise ValueError('La extensión de la consulta hidrogeológica no es válida.')
    result = _query({
        'where': '1=1', 'geometry': ','.join(map(str, extent)),
        'geometryType': 'esriGeometryEnvelope', 'inSR': 25830,
        'spatialRel': 'esriSpatialRelIntersects', 'returnIdsOnly': 'true', 'f': 'json',
    }, cancelled)
    ids = result.get('objectIds')
    if (result.get('exceededTransferLimit') or not isinstance(ids, list)
            or any(type(identifier) is not int for identifier in ids)):
        raise RuntimeError('El IGME no devolvió todos los identificadores hidrogeológicos.')
    ids = sorted(set(ids))
    features = []
    for start in range(0, len(ids), _PAGE_SIZE):
        features.extend(_read_features(ids[start:start + _PAGE_SIZE], cancelled))
    return {'type': 'FeatureCollection', 'crs': _CRS, 'features': features}
