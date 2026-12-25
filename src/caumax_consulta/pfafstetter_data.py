"""Intersect MITECO's modified Pfafstetter subcatchments and reaches with a basin."""
from dataclasses import dataclass, replace
from http.client import HTTPException
import json
import math
from time import monotonic
from typing import Optional
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from osgeo import ogr, osr

from .dem_provider import _epsg, _reference, _transform_bounds


_WFS = 'https://gis.miteco.gob.es/geoserver/agua/wfs'
_SUBBASINS = 'agua:subcuencas_pfaf_cx'
_REACHES = 'agua:rios_pfaf_cx'
_MAX_FEATURES = 2048
_MAX_BYTES = 32 * 1024**2
_MAX_POINTS = 600_000


@dataclass(frozen=True)
class PfafstetterRecord:
    name: str
    river: str
    code: str
    area_km2: Optional[float]
    inside_m2: float
    length_m: float
    outlet: bool
    polygons: tuple
    lines: tuple


def _features(layer, bbox, check):
    query = urlencode(dict(service='WFS', version='2.0.0', request='GetFeature',
                           typeNames=layer, outputFormat='application/json', count=_MAX_FEATURES,
                           srsName='EPSG:25830', bbox=bbox))
    request = Request(_WFS+'?'+query, headers={'User-Agent':'HidroCAUMAX QGIS','Accept':'application/json'})
    check()
    try:
        raw = bytearray()
        with urlopen(request, timeout=15) as response:
            while True:
                block = response.read(64*1024)
                check()
                if not block:
                    break
                raw.extend(block)
                if len(raw) > _MAX_BYTES:
                    raise ValueError('La descarga Pfafstetter supera 32 MiB. Elige una cuenca menor.')
    except InterruptedError:
        raise
    except (HTTPException, OSError) as exc:
        raise ValueError('No se pudo consultar la clasificación Pfafstetter del MITECO. '
                         'Comprueba la conexión y vuelve a intentarlo.') from exc
    try:
        result = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError('Respuesta Pfafstetter no válida o incompleta del MITECO.') from exc
    if not isinstance(result, dict) or result.get('type') != 'FeatureCollection':
        raise ValueError('El servicio Pfafstetter no ha devuelto una colección de entidades.')
    features = result.get('features')
    if not isinstance(features, list):
        raise ValueError('Faltan las entidades de la clasificación Pfafstetter.')
    count = len(features)
    if (count > _MAX_FEATURES or result.get('numberMatched') != count
            or result.get('numberReturned') != count or result.get('totalFeatures',count) != count):
        raise ValueError('El servicio Pfafstetter ha devuelto una respuesta parcial. '
                         'Vuelve a intentarlo o elige una cuenca menor.')
    if count and result.get('crs') != {'type':'name','properties':{'name':'urn:ogc:def:crs:EPSG::25830'}}:
        raise ValueError('La referencia de las coordenadas Pfafstetter no coincide con EPSG:25830.')
    return features


def _identifiers(props):
    sea = props.get('cod_mar')
    basin, river = props.get('cod_pfafcuen'), props.get('cod_pfafrio')
    if sea not in ('A','M') or not all(isinstance(s,str) and s.isascii() and s.isdigit()
                                      for s in (basin,river)):
        raise ValueError('Faltan códigos Pfafstetter válidos en la respuesta del MITECO.')
    return sea+basin, sea+river


def _parts(geometry, kind):
    """Intersection can also produce points and shared edges of zero area."""
    if geometry.IsEmpty():
        return
    actual = ogr.GT_Flatten(geometry.GetGeometryType())
    if actual == kind:
        yield geometry
    elif actual in (ogr.wkbGeometryCollection, ogr.wkbMultiPolygon, ogr.wkbMultiLineString):
        for i in range(geometry.GetGeometryCount()):
            yield from _parts(geometry.GetGeometryRef(i), kind)


def _clipped(layer, bbox, basin, transform, check):
    kind = ogr.wkbPolygon if layer == _SUBBASINS else ogr.wkbLineString
    allowed = (kind, ogr.wkbMultiPolygon if kind == ogr.wkbPolygon else ogr.wkbMultiLineString)
    seen = set()
    prepared = basin.CreatePreparedGeometry()
    for feature in _features(layer, bbox, check):
        check()
        if (not isinstance(feature,dict) or feature.get('type') != 'Feature'
                or not isinstance(feature.get('properties'),dict)
                or not isinstance(feature.get('geometry'),dict)):
            raise ValueError('La clasificación Pfafstetter contiene una entidad incompleta.')
        props = feature['properties']
        code, river = _identifiers(props)
        if code in seen:
            raise ValueError(f'El servicio Pfafstetter ha repetido el tramo {code}.')
        seen.add(code)
        try:
            geom = ogr.CreateGeometryFromJson(json.dumps(feature['geometry'],allow_nan=False))
        except (RuntimeError, ValueError, RecursionError) as exc:
            raise ValueError(f'No se puede leer la geometría Pfafstetter de {code}.') from exc
        if (geom is None or ogr.GT_Flatten(geom.GetGeometryType()) not in allowed or geom.IsEmpty()
                or transform is not None and geom.Transform(transform) != ogr.OGRERR_NONE
                or not geom.IsValid()):
            raise ValueError(f'Geometría Pfafstetter no válida para {code}.')
        if not prepared.Intersects(geom):
            continue
        clipped = geom.Intersection(basin)
        if clipped is None:
            raise ValueError(f'No se pudo recortar la geometría Pfafstetter {code}.')
        clipped.FlattenTo2D()
        parts = tuple(_parts(clipped,kind))
        if parts:
            yield code, river, props, parts


def classify(analysis, cancelled=lambda:False):
    """Return plain geometries in the metric analysis CRS. Only the envelope leaves QGIS."""
    deadline = monotonic()+60
    points = 0

    def check():
        if cancelled():
            raise InterruptedError('Consulta Pfafstetter cancelada.')
        if monotonic() > deadline:
            raise ValueError('Se agotó el tiempo de consulta Pfafstetter. Vuelve a intentarlo.')

    def coordinates(line):
        nonlocal points
        points += line.GetPointCount()
        if points > _MAX_POINTS:
            raise ValueError('El recorte Pfafstetter es demasiado extenso. Elige una cuenca menor.')
        return tuple(line.GetPoints())

    check()
    target, source = _reference(analysis.crs_wkt,metric=True), _epsg(25830)
    basin = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
    if (basin is None or basin.IsEmpty() or not basin.IsValid()
            or ogr.GT_Flatten(basin.GetGeometryType()) not in (ogr.wkbPolygon,ogr.wkbMultiPolygon)):
        raise ValueError('La divisoria activa no es un polígono válido.')
    left,right,bottom,top = basin.GetEnvelope()
    bounds = _transform_bounds((left,bottom,right,top),target,source)
    bbox = ','.join(map(str,bounds))+',EPSG:25830'
    transform = None if source.IsSame(target) else osr.CoordinateTransformation(source,target)
    outlet = ogr.Geometry(ogr.wkbPoint)
    outlet.AddPoint_2D(analysis.outlet_x,analysis.outlet_y)
    records = {}
    for code,river,props,parts in _clipped(_SUBBASINS,bbox,basin,transform,check):
        name = props.get('nom_rio')
        area = props.get('area_ctr_km2')
        if (name is not None and not isinstance(name,str)
                or area is not None and (type(area) not in (float,int) or area < 0 or not math.isfinite(area))):
            raise ValueError(f'Atributos Pfafstetter no válidos para {code}.')
        polygons = tuple(tuple(coordinates(p.GetGeometryRef(i)) for i in range(p.GetGeometryCount()))
                         for p in parts)
        records[code] = PfafstetterRecord((name or '').strip() or 'Sin nombre', river, code, area,
            sum(p.GetArea() for p in parts), 0., any(p.Intersects(outlet) for p in parts), polygons, ())
    check()
    if sum(record.inside_m2 for record in records.values()) > basin.GetArea() * (1+1e-6) + .001:
        raise ValueError('Las subcuencas Pfafstetter se solapan y superan la superficie activa.')
    for code,river,props,parts in _clipped(_REACHES,bbox,basin,transform,check):
        record = records.get(code)
        # A smoothed reach can cross a neighbouring polygon. Never reassign it
        # to a different code just because its line enters the study area.
        if not record:
            # Record the observed crossing with its own code and zero polygon area.
            name = props.get('nom_rio')
            if name is not None and not isinstance(name,str):
                raise ValueError(f'Topónimo Pfafstetter no válido para {code}.')
            record = PfafstetterRecord((name or '').strip() or 'Sin nombre',river,code,
                                       None,0.,0.,False,(),())
        if record.river != river:
            raise ValueError(f'El tramo Pfafstetter {code} no coincide con las subcuencas del MITECO.')
        records[code] = replace(record,length_m=sum(line.Length() for line in parts),
                                lines=tuple(coordinates(line) for line in parts))
    check()
    return tuple(sorted(records.values(), key=lambda r:(not r.outlet,-r.inside_m2,r.code)))
