"""Read the original vector polygons of the IGME permeability map 1:200,000."""

import json
import math
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


# REST feature layer 0 is the same official source as the permeability WMS.
IGME_LAYER_URL = ('https://mapas.igme.es/gis/rest/services/Cartografia_Tematica/'
                  'IGME_Permeabilidad_200/MapServer/0')
IGME_ATTRIBUTION = 'IGME-CSIC · Mapa de Permeabilidad de España 1:200.000'
IGME_SOURCE_ID = 'igme_permeabilidad_200'
_PAGE_SIZE = 50
_TIMEOUT = 15
_MAX_RESPONSE_BYTES = 64 * 1024 ** 2
_FIELDS = 'OBJECTID,PERME,CODIGO,DCO,CLPERM'
# Official unique-value renderer of CLPERM (REST layer metadata, 18/12/2026).
_COLORS = {49: '#d9ffcc', 57: '#abffa8', 75: '#73ffa3', 93: '#45e08a',
           111: '#38d17a', 229: '#d1f7ff', 239: '#d4f2ff', 258: '#bde0fa',
           282: '#5280d9', 284: '#789ce3', 287: '#b3c7f0', 354: '#db6bff',
           356: '#e696ff', 358: '#f0bfff', 444: '#d663ad', 452: '#c733a3',
           456: '#e08fcc', 468: '#edbae6', 479: '#f7d1e8', 557: '#ff9999',
           559: '#ffcccc', 616: '#ffc980', 627: '#ffde99', 773: '#9c6947',
           854: '#d19c57', 990: '#f0f0f0', 995: '#7a7a7a', 996: '#999999',
           997: '#b8b8b8', 998: '#d6d6d6'}
PERMEABILITY_DESCRIPTIONS = {
    'MUY ALTA': 'Permeabilidad muy alta del sustrato; puede favorecer la infiltración y la recarga.',
    'ALTA': 'Permeabilidad alta del sustrato; puede favorecer la infiltración.',
    'MEDIA': 'Permeabilidad media; la infiltración y la respuesta superficial dependen de las condiciones locales.',
    'BAJA': 'Permeabilidad baja del sustrato; potencial de infiltración reducido.',
    'MUY BAJA': 'Permeabilidad muy baja del sustrato; puede favorecer la escorrentía superficial.',
}
WATER_CODE = 'AGUA*'  # The source CODIGO and PERME are blank for mapped surface water.
_CRS = {'type': 'name', 'properties': {'name': 'EPSG:25830'}}


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Consulta de permeabilidad cancelada.')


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
                raise RuntimeError(f'No se pudo consultar la capa de permeabilidad del IGME ({error}).') from error
            sleep(.4)
    _check_cancelled(cancelled)
    if len(payload) > _MAX_RESPONSE_BYTES:
        raise RuntimeError('El tamaño de la respuesta del IGME supera el tamaño admitido.')
    try:
        result = json.loads(payload)
    except ValueError as error:
        raise RuntimeError('El IGME no devolvió datos de permeabilidad interpretables.') from error
    if not isinstance(result, dict) or result.get('error'):
        raise RuntimeError('El servicio del IGME devolvió un error al consultar las unidades de permeabilidad.')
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
        raise RuntimeError('El IGME no devolvió todos los polígonos de permeabilidad en GeoJSON.')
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
        code = _text(properties, 'CODIGO')
        permeability = _text(properties, 'PERME').upper()
        name = _text(properties, 'DCO')
        color = _COLORS.get(properties.get('CLPERM'), '')
        if not code and name.casefold() == 'masa de agua superficial':
            code = WATER_CODE
            permeability = 'AGUA'
            description = 'Masa de agua superficial; sin clase de permeabilidad del sustrato. *Código auxiliar, no oficial.'
        elif code and permeability in PERMEABILITY_DESCRIPTIONS:
            description = PERMEABILITY_DESCRIPTIONS[permeability]
        else:
            # Unknown or unclassified polygons leave a gap in classified area.
            # Do not silently interpret them as very low permeability.
            code = ''
            description = ''
        polygons[identifier] = {
            'type': 'Feature', 'id': identifier, 'geometry': geometry,
            'properties': {
                'code': code, 'family': permeability, 'name': name.capitalize(),
                'description': description, 'color': color,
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
        raise ValueError('La extensión de la consulta de permeabilidad no es válida.')
    result = _query({
        'where': '1=1', 'geometry': ','.join(map(str, extent)),
        'geometryType': 'esriGeometryEnvelope', 'inSR': 25830,
        'spatialRel': 'esriSpatialRelIntersects', 'returnIdsOnly': 'true', 'f': 'json',
    }, cancelled)
    ids = result.get('objectIds')
    if (result.get('exceededTransferLimit') or not isinstance(ids, list)
            or any(type(identifier) is not int for identifier in ids)):
        raise RuntimeError('El IGME no devolvió todos los identificadores de permeabilidad.')
    ids = sorted(set(ids))
    features = []
    for start in range(0, len(ids), _PAGE_SIZE):
        features.extend(_read_features(ids[start:start + _PAGE_SIZE], cancelled))
    return {'type': 'FeatureCollection', 'crs': _CRS, 'features': features}
