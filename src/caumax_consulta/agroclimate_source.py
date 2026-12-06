"""Read official agroclimate zones and raster samples from the MAPA service."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
import json
import math
import re
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

import numpy as np
from osgeo import gdal, ogr, osr

from .map_services import _AGRO_LAYERS


MAPA_SERVICE_URL = 'https://wms.mapama.gob.es/sig/Agricultura/CaractAgroClimaticas'
MAPA_CATALOG_URL = 'https://www.mapa.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agricultura/wms-inspire-agricultura'
_TIMEOUT = 15
_BASE_CELL_METRES = 1000
_MAX_VECTOR_CELLS = 25000
_MAX_FACTOR_CELLS = 210
_MAX_VECTOR_REQUESTS = 450


@dataclass(frozen=True)
class AgroVariable:
    key: str
    title: str
    wms_name: str
    style: str
    unit: str
    kind: str
    filename: str


@dataclass(frozen=True)
class AgroClass:
    code: int
    label: str
    lower: float | None = None
    upper: float | None = None


@dataclass(frozen=True)
class AgroSource:
    values: np.ndarray
    transform: tuple
    crs_wkt: str
    classes: tuple[AgroClass, ...]
    provenance: str


_DETAILS = {
    'papadakis': ('Clase', 'categorical', 'Clasificacion_Papadakis'),
    'summer': ('Clase', 'categorical', 'Tipo_Verano_Papadakis'),
    'temperature_min': ('°C', 'interval', 'Temperatura_Minima'),
    'temperature_mean': ('°C', 'numeric', 'Temperatura_Media_Anual'),
    'temperature_max': ('°C', 'numeric', 'Temperatura_Maxima'),
    'thermal_regime': ('Clase', 'categorical', 'Regimen_Termico_Papadakis'),
    'moisture_regime': ('Clase', 'categorical', 'Regimen_Humedad'),
    'rainfall': ('mm/año', 'numeric', 'Pluviometria_Media_Anual'),
    'dry_period': ('meses', 'numeric', 'Periodo_Seco'),
    'cold_period': ('meses', 'numeric', 'Periodo_Frio'),
    'warm_period': ('meses', 'numeric', 'Periodo_Calido'),
    'winter': ('Clase', 'categorical', 'Tipo_Invierno_Papadakis'),
    'r_factor': ('Unidad no publicada', 'numeric', 'Factor_R'),
    'evapotranspiration': ('mm/año', 'numeric', 'Evapotranspiracion_Potencial'),
    'turc_rainfed': ('Índice', 'numeric', 'Indice_Turc_Secano'),
    'turc_irrigated': ('Índice', 'numeric', 'Indice_Turc_Regadio'),
    'aridity': ('P/ETP', 'interval', 'Indice_Aridez'),
}
AGROCLIMATE_VARIABLES = tuple(
    AgroVariable(key, 'Clasificación climática de Papadakis' if key == 'papadakis' else name,
                 name, style, *_DETAILS[key])
    for key, name, style in _AGRO_LAYERS
)
AGROCLIMATE_BY_KEY = {variable.key: variable for variable in AGROCLIMATE_VARIABLES}
_VALUE = r'[-+−]?[0-9]+(?:[.,][0-9]+)?'
_RANGE = re.compile(rf'^\s*({_VALUE})\s*(?:a|[-–—])\s*({_VALUE})(?=\s|°|º|$)', re.IGNORECASE)
_AT_MOST = re.compile(rf'^\s*(?:<\s*=?|≤|menos de|menor(?: de| que)?|inferior a)\s*({_VALUE})', re.IGNORECASE)
_AT_LEAST = re.compile(rf'^\s*(?:>\s*=?|≥|m[aá]s de|mayor(?: de| que)?|superior a)\s*({_VALUE})', re.IGNORECASE)
_NUMBER = re.compile(rf'^\s*({_VALUE})\s*$')


def _not_cancelled():
    return False


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Consulta agroclimática cancelada.')


def _read(parameters, mime):
    url = f'{MAPA_SERVICE_URL}?{urlencode(parameters)}'
    request = Request(url, headers={'Accept': mime, 'User-Agent': 'HidroCAUMAX QGIS'})
    for attempt in range(2):
        try:
            with urlopen(request, timeout=_TIMEOUT) as response:
                data = response.read(16777217)
            if len(data) > 16777216:
                raise RuntimeError('La respuesta agroclimática del MAPA supera el tamaño admitido.')
            return data
        except OSError as error:
            transient = not isinstance(error, HTTPError) or error.code in (429, 502, 503, 504)
            if attempt or not transient:
                raise RuntimeError(f'No se pudo consultar la capa agroclimática del MAPA ({error}).') from error
            sleep(.4)


def _parameters(variable, request, bbox, columns, rows):
    return {
        'SERVICE': 'WMS', 'VERSION': '1.3.0', 'REQUEST': request,
        'LAYERS': variable.wms_name, 'STYLES': variable.style,
        'CRS': 'EPSG:25830', 'BBOX': ','.join(map(str, bbox)),
        'WIDTH': columns, 'HEIGHT': rows,
    }


def _data_text(feature):
    values = tuple(feature.get('properties', {}).values())
    if len(values) != 1:
        raise RuntimeError('Ha cambiado el formato de los atributos agroclimáticos del MAPA.')
    text = '' if values[0] is None else str(values[0]).strip()
    if text.casefold() in ('sin información', 'sin informacion', 'sin datos', 'nodata', 'no data', 'null'):
        return ''
    return text


def _float(text):
    return float(text.replace('−', '-').replace(',', '.'))


def _data_number(text):
    match = _NUMBER.fullmatch(text)
    return _float(match[1]) if match is not None else np.nan


def _class_value(code, label):
    match = _RANGE.match(label)
    if match is None:
        upper = _AT_MOST.match(label)
        if upper is not None:
            return AgroClass(code, label, upper=_float(upper[1]))
        lower = _AT_LEAST.match(label)
        if lower is not None:
            return AgroClass(code, label, lower=_float(lower[1]))
        number = _data_number(label)
        if math.isfinite(number):
            return AgroClass(code, label, number, number)
        return AgroClass(code, label)
    lower, upper = sorted((_float(match[1]), _float(match[2])))
    return AgroClass(code, label, lower, upper)


def _info(variable, x, y):
    # One projected metre per request pixel preserves the geometry detail of
    # the kilometre mesh, unlike an identify operation on a single map pixel
    # spanning the whole watershed.
    parameters = _parameters(variable, 'GetFeatureInfo',
                            (x - 50.5, y - 50.5, x + 50.5, y + 50.5), 101, 101)
    parameters.update(QUERY_LAYERS=variable.wms_name, I=50, J=50, FEATURE_COUNT=8,
                      INFO_FORMAT='application/json')
    try:
        document = json.loads(_read(parameters, 'application/json'))
    except ValueError as error:
        raise RuntimeError('El MAPA no devolvió datos agroclimáticos interpretables.') from error
    if (not isinstance(document, dict) or document.get('type') != 'FeatureCollection'
            or not isinstance(document.get('features'), list)):
        raise RuntimeError('La respuesta agroclimática del MAPA tiene un formato inesperado.')
    return document['features']


@lru_cache(maxsize=4096)
def _factor_point(x, y):
    features = _info(AGROCLIMATE_BY_KEY['r_factor'], x, y)
    return _data_number(_data_text(features[0])) if features else np.nan


def _reference():
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(25830)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def _grid(bounds, budget):
    left, bottom, right, top = extent = tuple(map(float, bounds))
    if not all(map(math.isfinite, extent)) or right <= left or top <= bottom:
        raise ValueError('La extensión de la consulta agroclimática no es válida.')
    factor = math.sqrt((right - left) * (top - bottom) / budget)
    step = _BASE_CELL_METRES * max(1, math.ceil(factor / _BASE_CELL_METRES))
    while True:
        west, south = math.floor(left / step), math.floor(bottom / step)
        east, north = math.ceil(right / step), math.ceil(top / step)
        cols, rows = east - west, north - south
        if cols * rows <= budget:
            return (west * step, south * step, east * step, north * step), cols, rows, step
        step += _BASE_CELL_METRES


def _mask(variable, bbox, columns, rows):
    parameters = _parameters(variable, 'GetMap', bbox, columns, rows)
    parameters.update(FORMAT='image/png', TRANSPARENT='true')
    path = f'/vsimem/hidrocaumax-agro-{uuid4().hex}.png'
    gdal.FileFromMemBuffer(path, _read(parameters, 'image/png'))
    raster = None
    try:
        raster = gdal.OpenEx(path, gdal.OF_RASTER | gdal.OF_READONLY)
        if raster is None or (raster.RasterXSize, raster.RasterYSize) != (columns, rows):
            raise RuntimeError('El MAPA no devolvió una imagen válida de la cobertura agroclimática.')
        # The rendered picture is used only as a transparent coverage hint.
        # RGB pixels never determine a value or class.
        for index in range(1, raster.RasterCount + 1):
            band = raster.GetRasterBand(index)
            if band.GetColorInterpretation() == gdal.GCI_AlphaBand:
                return band.ReadAsArray() > 0
        return np.ones((rows, columns), dtype=bool)
    finally:
        raster = None
        gdal.Unlink(path)


def _cell_centre(transform, row, column):
    return int(transform[0] + (column + .5) * transform[1]), int(transform[3] + (row + .5) * transform[5])


def _rasterize(geometry, crs, raster):
    vector = ogr.GetDriverByName('Memory').CreateDataSource('agroclima')
    polygons = vector.CreateLayer('zones', crs, ogr.wkbUnknown)
    feature = ogr.Feature(polygons.GetLayerDefn())
    feature.SetGeometry(geometry)
    if polygons.CreateFeature(feature) != 0:
        raise RuntimeError('No se pudo preparar una zona agroclimática del MAPA.')
    band = raster.GetRasterBand(1)
    band.Fill(0)
    if gdal.RasterizeLayer(raster, [1], polygons, burn_values=[1]) != 0:
        raise RuntimeError('No se pudo convertir una zona agroclimática del MAPA a la malla de análisis.')
    return band.ReadAsArray() != 0


def _polygon_values(variable, bbox, columns, rows, transform, crs, cancelled):
    remaining = _mask(variable, bbox, columns, rows)
    values = np.full((rows, columns), np.nan, dtype=np.float32)
    legend = {}
    polygons_seen = set()
    raster = gdal.GetDriverByName('MEM').Create('', columns, rows, 1, gdal.GDT_Byte)
    raster.SetGeoTransform(transform)
    raster.SetProjection(crs.ExportToWkt())
    for _ in range(_MAX_VECTOR_REQUESTS):
        _check_cancelled(cancelled)
        candidates = np.flatnonzero(remaining)
        if candidates.size == 0:
            return values, tuple(legend.values())
        row, column = divmod(int(candidates[candidates.size // 2]), columns)
        x, y = _cell_centre(transform, row, column)
        for feature in _info(variable, x, y):
            _check_cancelled(cancelled)
            geometry_data = feature.get('geometry')
            label = _data_text(feature)
            if not isinstance(geometry_data, dict):
                continue
            geometry_json = json.dumps(geometry_data, separators=(',', ':'))
            identifier = (feature.get('capaid'), feature.get('objectid'), label)
            if identifier[1] is None:
                identifier = (identifier[0], geometry_json)
            if identifier in polygons_seen:
                continue
            polygon = ogr.CreateGeometryFromJson(geometry_json)
            if polygon is None or polygon.IsEmpty():
                continue
            polygons_seen.add(identifier)
            selected = _rasterize(polygon, crs, raster) & remaining
            if not np.any(selected):
                continue
            if not label:
                value = np.nan
            elif variable.kind == 'numeric':
                value = _data_number(label)
            else:
                if label not in legend:
                    code = len(legend) + 1
                    legend[label] = (_class_value(code, label) if variable.kind == 'interval'
                                     else AgroClass(code, label))
                value = legend[label].code
            values[selected] = value
            remaining[selected] = False
        remaining[row, column] = False
    if np.any(remaining):
        raise RuntimeError('La cuenca contiene demasiadas zonas para completar la consulta agroclimática del MAPA.')
    return values, tuple(legend.values())


def _factor_values(variable, bbox, columns, rows, transform, cancelled):
    coverage = _mask(variable, bbox, columns, rows)
    values = np.full((rows, columns), np.nan, dtype=np.float32)
    points = np.argwhere(coverage)

    def sample(indexes):
        _check_cancelled(cancelled)
        centre = _cell_centre(transform, *indexes)
        return _factor_point(*centre)

    # Constrain the number of simultaneous identify operations at the MAPA.
    with ThreadPoolExecutor(max_workers=5) as executor:
        for (row, column), value in zip(points, executor.map(sample, points)):
            _check_cancelled(cancelled)
            values[row, column] = value
    return values, ()


def get_source(key, bounds, *, cancelled=None):
    """Return official published values in a projected analysis grid."""
    cancelled = cancelled or _not_cancelled
    _check_cancelled(cancelled)
    variable = AGROCLIMATE_BY_KEY[key]
    budget = _MAX_FACTOR_CELLS if key == 'r_factor' else _MAX_VECTOR_CELLS
    bbox, columns, rows, step = _grid(bounds, budget)
    transform = (bbox[0], step, 0, bbox[3], 0, -step)
    crs = _reference()
    if key == 'r_factor':
        values, classes = _factor_values(variable, bbox, columns, rows, transform, cancelled)
        method = 'muestreo de valores numéricos publicados'
    else:
        values, classes = _polygon_values(variable, bbox, columns, rows, transform, crs, cancelled)
        method = 'valores publicados en las zonas oficiales'
    provenance = f'MAPA · {method} · malla de {step:g} m en EPSG:25830'
    return AgroSource(values, transform, crs.ExportToWkt(), classes, provenance)
