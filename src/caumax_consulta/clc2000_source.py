"""Fetch vector polygons from the official CLC2000 inventory services."""

import json
import math
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CLC_DATASET_URL = 'https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec=10122369'
CLC_FEATURE_URL = (
    'https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/CLC_2000/FeatureServer/0'
)
CLC_ATTRIBUTION = 'Obra derivada de CLC 2000 CC-BY 4.0 scne.es'
ICV_DATASET_URL = 'https://datos.gob.es/es/catalogo/a10002983-corine-land-cover-clc-2000-en-la-comunitat-valenciana'
ICV_ATTRIBUTION = 'CLC2000 · Institut Cartogràfic Valencià, Generalitat Valenciana · CC BY'
ICV_NAME = 'ICV · CLC2000 CV'
_ICV_WFS = 'https://terramapas.icv.gva.es/04_CLC'
_ICV_LIMIT = 48 * 1024 * 1024
EEA_DATASET_URL = 'https://land.copernicus.eu/en/products/corine-land-cover/clc-2000'
EEA_ATTRIBUTION = '© Unión Europea, Copernicus Land Monitoring Service, Agencia Europea de Medio Ambiente'
_SERVICES = (
    ('IGN', CLC_FEATURE_URL, 'CORINE_CODE', CLC_DATASET_URL, CLC_ATTRIBUTION),
    ('EEA Corine', 'https://image.discomap.eea.europa.eu/arcgis/rest/services/Corine/CLC2000_WM/MapServer/0',
     'code_00', EEA_DATASET_URL, EEA_ATTRIBUTION),
    ('EEA Land', 'https://land.discomap.eea.europa.eu/arcgis/rest/services/Land/CLC2000_Cach_WM/MapServer/0',
     'code_00', EEA_DATASET_URL, EEA_ATTRIBUTION),
)
_PAGE_SIZE = 80
_TIMEOUT = 15

# SIOSE's published CLC_2000 renderer provides the class codes and colours.
CLC_LEGEND = {
    '111': ('Tejido urbano continuo', '#e5004c'),
    '112': ('Tejido urbano discontinuo', '#fe0000'),
    '121': ('Zonas industriales o comerciales', '#b232e5'),
    '122': ('Redes viarias, ferroviarias y terrenos asociados', '#cb0000'),
    '123': ('Zonas portuarias', '#e5b2b2'),
    '124': ('Aeropuertos', '#d9bfd9'),
    '131': ('Zonas de extracción minera', '#a700ce'),
    '132': ('Escombreras y vertederos', '#a54c00'),
    '133': ('Zonas en construcción', '#fe4cfe'),
    '141': ('Zonas verdes urbanas', '#fea5fe'),
    '142': ('Instalaciones deportivas y recreativas', '#fee5fe'),
    '211': ('Tierras de labor en secano', '#fefea7'),
    '212': ('Terrenos regados permanentemente', '#fee54c'),
    '213': ('Arrozales', '#e57f7f'),
    '221': ('Viñedos', '#d86500'),
    '222': ('Frutales', '#f1a500'),
    '223': ('Olivares', '#e4a000'),
    '231': ('Praderas', '#f1f14c'),
    '241': ('Cultivos anuales asociados con cultivos permanentes', '#fee5a5'),
    '242': ('Mosaico de cultivos', '#fefe00'),
    '243': ('Terrenos principalmente agrícolas con importantes espacios de vegetación natural', '#fecb4c'),
    '244': ('Sistemas agroforestales', '#f1cba4'),
    '311': ('Bosques de frondosas', '#7ffe00'),
    '312': ('Bosques de coníferas', '#00a500'),
    '313': ('Bosque mixto', '#4ce500'),
    '321': ('Pastizales naturales', '#cbe54c'),
    '322': ('Landas y matorrales', '#a4fd7e'),
    '323': ('Vegetación esclerófila', '#a4e44b'),
    '324': ('Matorral boscoso de transición', '#a5e500'),
    '331': ('Playas, dunas y arenales', '#e5e5e5'),
    '332': ('Roquedo', '#cbcbcb'),
    '333': ('Espacios con vegetación escasa', '#befdb1'),
    '334': ('Zonas quemadas', '#000000'),
    '335': ('Glaciares y nieves permanentes', '#a4e4cb'),
    '411': ('Humedales y zonas pantanosas', '#a5a5fe'),
    '412': ('Turberas', '#4c4cfe'),
    '421': ('Marismas', '#cbcbfd'),
    '422': ('Salinas', '#e4e4fd'),
    '423': ('Zonas llanas intermareales', '#a4a4e4'),
    '511': ('Cursos de agua', '#00cbe5'),
    '512': ('Láminas de agua', '#a5e5e5'),
    '521': ('Lagunas costeras', '#00fda4'),
    '522': ('Estuarios', '#a4fde4'),
    '523': ('Mares y océanos', '#e4f1fd'),
}


def _check_cancelled(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Consulta CLC2000 cancelada.')


def fetch_detailed_clc(extent, cancelled):
    """Request the national subtypes retained by the ICV in EPSG:25830.

    The envelope only avoids irrelevant calls. Actual coverage must be
    checked on the cropped polygons before accepting a regional source.
    """
    left, bottom, right, top = extent
    if not (626000 <= left < right <= 817000 and 4190000 <= bottom < top <= 4520000):
        return None
    _check_cancelled(cancelled)
    bounds = (math.floor(left / 1000) * 1000, math.floor(bottom / 1000) * 1000,
              math.ceil(right / 1000) * 1000, math.ceil(top / 1000) * 1000)
    params = dict(request='GetFeature', service='WFS', version='2.0.0', typename='clc2000',
                  outputformat='application/json; subtype=geojson', srsName='EPSG:25830',
                  bbox=','.join(map(str, bounds)) + ',EPSG:25830')
    request = Request(_ICV_WFS + '?' + urlencode(params), headers={'User-Agent': 'HidroCAUMAX QGIS'})
    try:
        with urlopen(request, timeout=_TIMEOUT) as response:
            data = bytearray()
            while chunk := response.read(256 * 1024):
                _check_cancelled(cancelled)
                data.extend(chunk)
                if len(data) > _ICV_LIMIT:
                    return None
        document = json.loads(data)
    except InterruptedError:
        raise
    except (OSError, HTTPException, ValueError):
        return None
    _check_cancelled(cancelled)
    if not isinstance(document, dict) or document.get('type') != 'FeatureCollection':
        return None
    features = document.get('features')
    if (not isinstance(features, list) or not features or document.get('numberMatched') != len(features)
            or document.get('crs') != {'type': 'name', 'properties': {'name': 'urn:ogc:def:crs:EPSG::25830'}}):
        return None
    for feature in features:
        if not isinstance(feature, dict) or not isinstance(feature.get('properties'), dict):
            return None
        props = feature['properties']
        code = str(props.get('code00_5', '')).strip()
        if (len(code) != 5 or not code.isascii() or not code.isdigit()
                or code[:3] != str(props.get('code00_3')) or code[:3] not in CLC_LEGEND):
            return None
    document['source'] = dict(name=ICV_NAME, url=ICV_DATASET_URL, attribution=ICV_ATTRIBUTION)
    return document


def _query(url, parameters, cancelled):
    _check_cancelled(cancelled)
    request = Request(f'{url}/query?{urlencode(parameters)}', headers={
        'Accept': 'application/json, application/geo+json',
        'User-Agent': 'HidroCAUMAX QGIS',
    })
    try:
        with urlopen(request, timeout=_TIMEOUT) as response:
            document = json.load(response)
    except InterruptedError:
        raise
    except (OSError, ValueError) as error:
        raise RuntimeError(str(error)) from error
    _check_cancelled(cancelled)
    if not isinstance(document, dict) or document.get('error'):
        raise RuntimeError('respuesta inválida del servicio CLC2000')
    return document


def _clip_candidates(url, id_field, code_field, object_ids, cancelled):
    document = _query(url, {
        'objectIds': ','.join(map(str, object_ids)),
        'outFields': f'{id_field},{code_field}',
        'returnGeometry': 'true',
        'outSR': 25830,
        'f': 'geojson',
    }, cancelled)
    raw_features = document.get('features')
    if document.get('type') != 'FeatureCollection' or not isinstance(raw_features, list):
        raise RuntimeError('los polígonos CLC2000 no se recibieron en formato GeoJSON')
    features = {}
    for raw in raw_features:
        if not isinstance(raw, dict) or not isinstance(raw.get('properties'), dict):
            raise RuntimeError('registro CLC2000 no válido')
        attributes = {key.casefold(): value for key, value in raw['properties'].items()}
        object_id = attributes.get(id_field.casefold(), raw.get('id'))
        code = str(attributes.get(code_field.casefold())).strip()
        geometry = raw.get('geometry')
        if (type(object_id) is not int or object_id in features or len(code) not in (3, 5) or not code.isascii()
                or not code.isdigit() or code[:3] not in CLC_LEGEND
                or not isinstance(geometry, dict) or geometry.get('type') not in ('Polygon', 'MultiPolygon')
                or not geometry.get('coordinates')):
            raise RuntimeError('polígono CLC2000 con identificador, clase o geometría no válidos')
        features[object_id] = {
            'type': 'Feature',
            'geometry': geometry,
            'properties': {'clc_code': code, 'land_use': CLC_LEGEND[code[:3]][0]},
        }
    if set(features) != set(object_ids):
        raise RuntimeError('descarga CLC2000 incompleta')
    return list(features.values())


def _fetch_service(service, extent, cancelled):
    name, url, code_field, data_url, attribution = service
    document = _query(url, {
        'where': '1=1',
        'geometry': ','.join(map(str, extent)),
        'geometryType': 'esriGeometryEnvelope',
        'inSR': 25830,
        'spatialRel': 'esriSpatialRelIntersects',
        'returnIdsOnly': 'true',
        'f': 'json',
    }, cancelled)
    object_ids = document.get('objectIds')
    if 'objectIds' in document and object_ids is None:
        object_ids = []
    id_field = document.get('objectIdFieldName', 'OBJECTID')
    if (document.get('exceededTransferLimit')
            or not isinstance(object_ids, list) or not all(type(value) is int for value in object_ids)
            or not isinstance(id_field, str) or not id_field.isidentifier()):
        raise RuntimeError('faltan los identificadores CLC2000')
    object_ids = sorted(set(object_ids))
    features = []
    for start in range(0, len(object_ids), _PAGE_SIZE):
        features.extend(_clip_candidates(
            url, id_field, code_field, object_ids[start:start + _PAGE_SIZE], cancelled))
    return {
        'type': 'FeatureCollection',
        'crs': {'type': 'name', 'properties': {'name': 'EPSG:25830'}},
        'features': features,
        'source': {'name': name, 'url': data_url, 'attribution': attribution},
    }


def fetch_clc2000(bounds, *, cancelled=None):
    """Fetch one complete EPSG:25830 vector inventory, trying reserves on failure."""
    left, bottom, right, top = extent = tuple(map(float, bounds))
    if not all(map(math.isfinite, extent)) or left >= right or bottom >= top:
        raise ValueError('La extensión de la consulta CLC2000 no es válida.')
    failures = []
    for service in _SERVICES:
        _check_cancelled(cancelled)
        try:
            return _fetch_service(service, extent, cancelled)
        except RuntimeError as error:
            failures.append(f'{service[0]} ({error})')
    _check_cancelled(cancelled)
    raise RuntimeError('No se pudo consultar CLC2000. ' + ' · '.join(failures))
