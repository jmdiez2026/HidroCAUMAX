"""Nationwide CLC2000 polygons and catalogue from the IGN SIOSE viewer."""

import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen


CLC_DATASET_URL = 'https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec=10122369'
CLC_FEATURE_URL = (
    'https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/CLC_2000/FeatureServer/0'
)
CLC_ATTRIBUTION = 'Obra derivada de CLC 2000 CC-BY 4.0 scne.es'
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


def _query(parameters, cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('Consulta CLC2000 cancelada.')
    request = Request(f'{CLC_FEATURE_URL}/query?{urlencode(parameters)}', headers={
        'Accept': 'application/json, application/geo+json',
        'User-Agent': 'HidroCAUMAX QGIS',
    })
    try:
        with urlopen(request, timeout=_TIMEOUT) as response:
            document = json.load(response)
    except (OSError, ValueError) as error:
        raise RuntimeError(f'No se pudo consultar la capa CLC2000 del IGN ({error}).') from error
    if not isinstance(document, dict) or document.get('error'):
        raise RuntimeError('El servicio del IGN devolvió un error al consultar CLC2000.')
    return document


def _clip_candidates(object_ids, cancelled):
    document = _query({
        'objectIds': ','.join(map(str, object_ids)),
        'outFields': 'OBJECTID,CORINE_CODE',
        'returnGeometry': 'true',
        'outSR': 25830,
        'f': 'geojson',
    }, cancelled)
    raw_features = document.get('features')
    if document.get('type') != 'FeatureCollection' or not isinstance(raw_features, list):
        raise RuntimeError('El IGN no devolvió los polígonos CLC2000 en el formato solicitado.')
    features = {}
    for raw in raw_features:
        attributes = raw.get('properties') or {}
        object_id = attributes.get('OBJECTID')
        code = str(attributes.get('CORINE_CODE'))
        geometry = raw.get('geometry')
        if code not in CLC_LEGEND or not geometry or geometry.get('type') not in ('Polygon', 'MultiPolygon'):
            raise RuntimeError('El IGN devolvió un polígono CLC2000 con una clase o geometría no válida.')
        features[object_id] = {
            'type': 'Feature',
            'geometry': geometry,
            'properties': {'clc_code': code, 'land_use': CLC_LEGEND[code][0]},
        }
    if set(features) != set(object_ids):
        raise RuntimeError('El servicio del IGN devolvió una descarga CLC2000 incompleta.')
    return list(features.values())


def fetch_clc2000(bounds, *, cancelled=None):
    """Fetch only polygons intersecting an EPSG:25830 bounding box, without simplification."""
    left, bottom, right, top = extent = tuple(map(float, bounds))
    if not all(map(math.isfinite, extent)) or left >= right or bottom >= top:
        raise ValueError('La extensión de la consulta CLC2000 no es válida.')
    document = _query({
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
    if not isinstance(object_ids, list) or not all(type(value) is int for value in object_ids):
        raise RuntimeError('El servicio del IGN no devolvió los identificadores CLC2000.')
    object_ids = sorted(set(object_ids))
    features = []
    for start in range(0, len(object_ids), _PAGE_SIZE):
        features.extend(_clip_candidates(object_ids[start:start + _PAGE_SIZE], cancelled))
    return {
        'type': 'FeatureCollection',
        'crs': {'type': 'name', 'properties': {'name': 'EPSG:25830'}},
        'features': features,
    }
