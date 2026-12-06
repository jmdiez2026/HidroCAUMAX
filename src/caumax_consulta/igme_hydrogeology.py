"""Intersect the IGME 1:1,000,000 formations with the active basin polygon."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import math
import re

from osgeo import ogr, osr

from .basin_hydrology import _reference
from .clc2000 import _bounds, _clean_intersection, _polygons, _transformation
from .igme_hydrogeology_source import fetch_hydrogeology


BUFFER_METRES = 500
_FAMILIES = frozenset(('A-1', 'A-2', 'B-1', 'B-2', 'C-1', 'C-2', 'C-3', 'D-1', 'D-2'))
_CARBONATE = re.compile(r'caliza|margocaliza|dolom[ií]|[ck][aá]rst|yeso', re.IGNORECASE)


@dataclass(frozen=True)
class HydrogeologyFeature:
    code: str
    name: str
    description: str
    geometry_wkb: bytes
    family: str = ''
    color: str = ''


@dataclass(frozen=True)
class HydrogeologyRow:
    code: str
    name: str
    description: str
    area_km2: float
    percent: float
    family: str = ''


@dataclass(frozen=True)
class HydrogeologyResult:
    rows: tuple[HydrogeologyRow, ...]
    summary: str
    features: tuple[HydrogeologyFeature, ...]
    buffered_features: tuple[HydrogeologyFeature, ...]
    crs_wkt: str
    area_km2: float
    uncovered_km2: float
    overlapping_km2: float


@dataclass(frozen=True)
class _Unit:
    code: str
    name: str
    description: str
    family: str
    color: str


def _not_cancelled():
    return False


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Consulta hidrogeológica cancelada.')


def _boundary(geometry_wkb):
    geometry = ogr.CreateGeometryFromWkb(bytes(geometry_wkb))
    if (geometry is None or geometry.IsEmpty() or ogr.GT_Flatten(geometry.GetGeometryType())
            not in (ogr.wkbPolygon, ogr.wkbMultiPolygon) or not geometry.IsValid()):
        raise ValueError('La divisoria activa no es una geometría poligonal válida.')
    geometry.FlattenTo2D()
    area = geometry.GetArea()
    if not math.isfinite(area) or area <= 0:
        raise ValueError('La divisoria activa no tiene superficie positiva.')
    return geometry, area


def _property(properties, field):
    return ' '.join(str(properties.get(field) or '').split())


def _unit(properties):
    code = _property(properties, 'code').replace(', ', ',')
    if not code:
        return None
    family = _property(properties, 'family') or code.partition(',')[0]
    color = _property(properties, 'color')
    return _Unit(code, _property(properties, 'name') or code, _property(properties, 'description'),
                 family if family in _FAMILIES else '', color)


def _records(document, source_crs, basin_crs, cancelled):
    if (not isinstance(document, dict) or document.get('type') != 'FeatureCollection'
            or not isinstance(document.get('features'), list)):
        raise ValueError('El IGME no devolvió una capa vectorial hidrogeológica válida.')
    operation = _transformation(source_crs, basin_crs)
    for feature in document['features']:
        _check(cancelled)
        unit = _unit(feature.get('properties') or {})
        if unit is None:
            continue
        data = feature.get('geometry')
        if not isinstance(data, dict):
            raise ValueError(f'La formación IGME {unit.code} no tiene una geometría interpretable.')
        geometry = ogr.CreateGeometryFromJson(json.dumps(data, ensure_ascii=False))
        if (geometry is None or geometry.IsEmpty() or ogr.GT_Flatten(geometry.GetGeometryType())
                not in (ogr.wkbPolygon, ogr.wkbMultiPolygon)):
            raise ValueError(f'El IGME no devolvió un polígono válido para {unit.code}.')
        geometry.FlattenTo2D()
        if operation is not None:
            geometry.Segmentize(1000)
            if geometry.Transform(operation) != ogr.OGRERR_NONE:
                raise ValueError('No se puede reproyectar la cartografía hidrogeológica.')
        if not geometry.IsValid():
            repaired = geometry.MakeValid()
            if repaired is None:
                raise ValueError(f'No se pudo reparar el polígono IGME {unit.code}.')
            geometry = _polygons(repaired)
        if not geometry.IsEmpty():
            yield unit, geometry


def _union(parts):
    collection = ogr.Geometry(ogr.wkbMultiPolygon)
    for geometry in parts:
        for polygon in geometry:
            collection.AddGeometry(polygon)
    if collection.GetGeometryCount() < 2:
        return collection
    merged = collection.UnionCascaded()
    if merged is None:
        raise ValueError('No se pudieron agrupar los polígonos hidrogeológicos.')
    return _polygons(merged)


def _clip_groups(records, basin, ring, cancelled):
    strict, context = defaultdict(list), defaultdict(list)
    representatives = {}
    strict_prepared = basin.CreatePreparedGeometry()
    ring_prepared = ring.CreatePreparedGeometry() if ring is not None else None
    for unit, geometry in records:
        current = representatives.get(unit.code)
        # Equivalent official records occasionally omit or truncate textual fields.
        if current is None or (len(unit.description), len(unit.name)) > (len(current.description), len(current.name)):
            representatives[unit.code] = unit
        clipped = _clean_intersection(geometry, basin, strict_prepared)
        if clipped is not None:
            strict[unit.code].append(clipped)
        if ring_prepared is not None:
            clipped_ring = _clean_intersection(geometry, ring, ring_prepared)
            if clipped_ring is not None:
                context[unit.code].append(clipped_ring)
    return strict, context, representatives


def _unambiguous(parts, cancelled):
    occupied = ogr.Geometry(ogr.wkbMultiPolygon)
    conflicts = []
    merged = {}
    for code, pieces in sorted(parts.items()):
        _check(cancelled)
        geometry = _union(pieces)
        if not occupied.IsEmpty() and occupied.Intersects(geometry):
            conflicts.append(_polygons(occupied.Intersection(geometry)))
        occupied = _union((occupied, geometry))
        merged[code] = geometry
    overlap = _union(conflicts)
    if not overlap.IsEmpty():
        for code, geometry in merged.items():
            _check(cancelled)
            if geometry.Intersects(overlap):
                merged[code] = _polygons(geometry.Difference(overlap))
    return merged, occupied.GetArea(), overlap.GetArea()


def _decimal(value):
    digits = 2 if 0 < value < 1 else 1
    return f'{value:.{digits}f}'.replace('.', ',')


def _summary(rows, uncovered_km2, overlapping_km2):
    formations = [row for row in rows if row.code]
    if not formations:
        return ('La divisoria activa no tiene superficie atribuible a una formación en este recorte. '
                'La lectura de infiltración, caudal de base, sequía y lluvia torrencial requiere '
                'cartografía hidrogeológica con cobertura de la cuenca.')

    formations.sort(key=lambda row: (-row.percent, row.code))
    head = [f'{row.name} ({row.code}, {_decimal(row.percent)} %)' for row in formations[:2]]
    opening = ('Las formaciones con mayor superficie en la divisoria son ' if len(head) > 1 else
               'La formación de mayor superficie en la divisoria es ') + ' y '.join(head) + '.'
    known = math.fsum(row.percent for row in formations)
    if uncovered_km2 or overlapping_km2:
        opening += f' Las formaciones con una asignación cartográfica inequívoca ocupan el {_decimal(known)} %.'

    shares = defaultdict(float)
    for row in formations:
        shares[row.family] += row.percent
    porous = shares['A-1'] + shares['A-2']
    fissured = shares['B-1'] + shares['B-2']
    volcanics = shares['C-1'] + shares['C-2'] + shares['C-3']
    low = shares['D-1'] + shares['D-2']
    permeable = porous + fissured + volcanics
    karst = any(row.family in ('B-1', 'B-2') and _CARBONATE.search(row.name) for row in formations)

    balance = ['Balance hídrico.']
    if low and low >= permeable:
        balance.append(f'Los afloramientos de baja o muy baja permeabilidad ocupan el {_decimal(low)} % de '
                       'la cuenca. Favorecen el drenaje superficial si el suelo y la pendiente limitan '
                       'la infiltración. El agua infiltrada puede alimentar acuíferos locales, y las '
                       'formaciones poco permeables pueden cubrir acuíferos en profundidad.')
    if porous:
        balance.append(f'Los acuíferos porosos ({_decimal(porous)} %) pueden favorecer la recarga difusa '
                       'y el almacenamiento si la lluvia percola más allá del suelo y la zona de raíces.')
    if fissured:
        path = 'fisuras y posibles conductos kársticos' if karst else 'fisuras conectadas'
        balance.append(f'Las formaciones fisuradas ({_decimal(fissured)} %) pueden concentrar la '
                       f'recarga en {path}, con descargas localizadas en manantiales.')
    if volcanics:
        balance.append(f'Los materiales volcánicos ({_decimal(volcanics)} %) permiten recorridos '
                       'preferentes a través de fracturas o contactos entre coladas.')
        if shares['C-3']:
            balance.append('En las unidades C-3 son posibles acuíferos colgados y manantiales de contacto.')
    if low and low < permeable:
        balance.append(f'Las unidades de baja o muy baja permeabilidad ({_decimal(low)} %) '
                       'favorecen la escorrentía local y pueden desviar el agua hacia afloramientos contiguos.')
    if len(balance) == 1:
        balance.append('El tipo de afloramiento visible orienta la lectura de la infiltración y la '
                       'circulación subterránea. La conexión con el cauce requiere observaciones locales.')

    if permeable > low:
        drought = ('Durante una sequía. El almacenamiento en formaciones acuíferas conectadas puede '
                   'sostener parte del caudal de base en estiaje. El descenso de niveles por menor recarga o '
                   'por bombeo reduce la descarga a manantiales y cauces.')
    else:
        drought = ('Durante una sequía. El aporte subterráneo al cauce puede depender especialmente de '
                   'los sectores acuíferos conectados, de las fracturas y de los manantiales. Al disminuir '
                   'la recarga y el nivel freático, suele reducirse el caudal de base.')
    if karst:
        drought += (' Donde exista karstificación, la descarga rápida de los conductos '
                    'puede decaer pronto tras el cese de la recarga.')
    if shares['C-3']:
        drought += ' Las reservas locales de los acuíferos colgados pueden agotarse en el estiaje.'

    storm = ('Con lluvia torrencial. La intensidad, la humedad previa, la pendiente y la cobertura del '
             'suelo gobiernan la respuesta del episodio. La escorrentía aumenta si el suelo está saturado '
             'o la lluvia supera su capacidad de infiltración.')
    if low:
        storm += ' En las formaciones poco permeables son plausibles respuestas superficiales rápidas.'
    if karst:
        storm += (' En sectores kársticos, la infiltración rápida por conductos puede provocar '
                  'también subidas bruscas en las surgencias.')
    elif permeable:
        storm += ' Los afloramientos permeables con almacenamiento disponible pueden recibir parte del agua.'

    scope = ('Alcance. El mapa IGME a escala 1:1.000.000 caracteriza los afloramientos a escala regional. '
             'La divisoria subterránea puede diferir de la superficial. Para cuantificar recarga, reservas '
             'o caudales hacen falta datos de suelos, aforos y piezometría.')
    return '\n\n'.join((opening, ' '.join(balance), drought, storm, scope))


def _features(geometries, representatives):
    return tuple(HydrogeologyFeature(code, representatives[code].name, representatives[code].description,
                                    bytes(geometry.ExportToWkb()), representatives[code].family,
                                    representatives[code].color)
                 for code, geometry in geometries.items() if not geometry.IsEmpty())


def analyze_hydrogeology(geometry_wkb, basin_crs_wkt, *, buffer_m=BUFFER_METRES,
                         cancelled=_not_cancelled):
    """Measure official formation surfaces against the active basin and retain both map geometries."""
    _check(cancelled)
    if not math.isfinite(buffer_m) or buffer_m < 0:
        raise ValueError('La anchura del buffer hidrogeológico debe ser no negativa.')
    basin, area = _boundary(geometry_wkb)
    basin_crs = _reference(basin_crs_wkt, 'La cuenca', metric=True)
    source_crs = osr.SpatialReference()
    source_crs.ImportFromEPSG(25830)
    source_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    expanded = basin.Buffer(buffer_m, 24) if buffer_m else basin
    if expanded is None or expanded.IsEmpty() or not expanded.IsValid():
        raise ValueError('No se pudo generar la franja exterior de la cuenca.')
    ring = _polygons(expanded.Difference(basin)) if buffer_m else None
    document = fetch_hydrogeology(_bounds(expanded, _transformation(basin_crs, source_crs)),
                                  cancelled=cancelled)
    strict, context, representatives = _clip_groups(
        _records(document, source_crs, basin_crs, cancelled), basin, ring, cancelled)
    geometries, covered, overlapping = _unambiguous(strict, cancelled)
    buffered, _, _ = _unambiguous(context, cancelled)
    rows = []
    for code, geometry in geometries.items():
        surface = geometry.GetArea()
        if surface > 0:
            unit = representatives[code]
            rows.append(HydrogeologyRow(code, unit.name, unit.description,
                        surface / 1e6, 100 * surface / area, unit.family))
    rows.sort(key=lambda row: (-row.percent, row.code))
    tolerance = max(.01, area * 1e-8)
    uncovered = max(0., area - covered)
    if overlapping > tolerance:
        rows.append(HydrogeologyRow('', 'Solape cartográfico',
            'Superficie con más de una formación cartografiada. El área se contabiliza una sola vez.',
            overlapping / 1e6, overlapping / area * 100))
    else:
        overlapping = 0.
    if uncovered > tolerance:
        rows.append(HydrogeologyRow('', 'Sin cobertura IGME',
            'Área de la divisoria sin una formación publicada en esta capa.', uncovered / 1e6,
            uncovered / area * 100))
    else:
        uncovered = 0.
    result = tuple(rows)
    return HydrogeologyResult(result, _summary(result, uncovered / 1e6, overlapping / 1e6),
        _features(geometries, representatives), _features(buffered, representatives),
        basin_crs.ExportToWkt(), area / 1e6, uncovered / 1e6, overlapping / 1e6)
