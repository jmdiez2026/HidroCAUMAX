"""Intersect the IGME 1:200,000 permeability units with the active basin polygon."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import math

from osgeo import ogr, osr

from .basin_hydrology import _reference
from .clc2000 import _bounds, _clean_intersection, _polygons, _transformation
from .igme_hydrogeology_source import (fetch_hydrogeology, IGME_SOURCE_ID,
    PERMEABILITY_DESCRIPTIONS)


BUFFER_METRES = 500
_FAMILIES = frozenset(PERMEABILITY_DESCRIPTIONS) | {'AGUA'}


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
    source_id: str = 'igme_hidrogeologico_1m'  # Old serialized results lack this field.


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
        raise InterruptedError('Consulta de permeabilidad cancelada.')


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
    family = _property(properties, 'family')
    color = _property(properties, 'color')
    return _Unit(code, _property(properties, 'name') or code, _property(properties, 'description'),
                 family if family in _FAMILIES else '', color)


def _records(document, source_crs, basin_crs, cancelled):
    if (not isinstance(document, dict) or document.get('type') != 'FeatureCollection'
            or not isinstance(document.get('features'), list)):
        raise ValueError('El IGME no devolvió una capa vectorial de permeabilidad válida.')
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
                raise ValueError('No se puede reproyectar la cartografía de permeabilidad.')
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
        raise ValueError('No se pudieron agrupar los polígonos de permeabilidad.')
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
    units = sorted((row for row in rows if row.code), key=lambda row: (-row.percent, row.code))
    scope = ('Alcance. Mapa regional IGME 1:200.000; clases cualitativas del sustrato, '
             'no conductividad hidráulica ni grupos hidrológicos del suelo. La respuesta '
             'depende también del suelo, cubierta, pendiente, humedad y conectividad.')
    if not units:
        return 'Sin unidades de permeabilidad cartografiadas para interpretar esta cuenca.\n' + scope

    head = [f'{row.name} ({row.code}, {_decimal(row.percent)} %)' for row in units[:2]]
    opening = ('Predominan ' if len(head) > 1 else 'Predomina ') + ' y '.join(head) + '.'
    known = math.fsum(row.percent for row in units)
    if uncovered_km2 or overlapping_km2:
        opening += f' El {_decimal(known)} % tiene asignación cartográfica inequívoca.'

    shares = defaultdict(float)
    for row in units:
        shares[row.family] += row.percent
    high = shares['ALTA'] + shares['MUY ALTA']
    medium = shares['MEDIA']
    low = shares['BAJA'] + shares['MUY BAJA']
    water = shares['AGUA']

    balance = ['Balance hídrico.']
    if high:
        balance.append(f'La permeabilidad alta y muy alta ({_decimal(high)} %) puede favorecer '
                       'la infiltración y recarga, si el suelo y el estado de saturación lo permiten.')
    if medium:
        balance.append(f'La permeabilidad media ({_decimal(medium)} %) indica un comportamiento intermedio, variable localmente.')
    if low:
        balance.append(f'La permeabilidad baja y muy baja ({_decimal(low)} %) puede favorecer la escorrentía.')
    if water:
        balance.append(f'Las masas de agua ({_decimal(water)} %) no tienen clase de permeabilidad del sustrato.')
    drought = ('Durante una sequía. La recarga disminuye; formaciones con reservas y conexión al cauce '
               'pueden sostener el caudal de base. La permeabilidad no determina por sí sola el almacenamiento.')
    storm = ('Con lluvia torrencial. La escorrentía puede aumentar si la lluvia supera la capacidad '
             'de infiltración o el terreno se satura.')
    if low:
        storm += ' Los sectores de baja permeabilidad pueden responder con rapidez.'
    if high:
        storm += ' Las zonas de alta permeabilidad pueden infiltrar parte del agua, sin excluir crecidas.'
    if any(row.code.startswith(('C-', 'E-')) and row.family in ('ALTA', 'MUY ALTA') for row in units):
        storm += ' En materiales solubles, la respuesta puede depender de fracturas o karst local.'
    return '\n\n'.join((opening, ' '.join(balance), drought, storm, scope))


def _features(geometries, representatives):
    return tuple(HydrogeologyFeature(code, representatives[code].name, representatives[code].description,
                                    bytes(geometry.ExportToWkb()), representatives[code].family,
                                    representatives[code].color)
                 for code, geometry in geometries.items() if not geometry.IsEmpty())


def analyze_hydrogeology(geometry_wkb, basin_crs_wkt, *, buffer_m=BUFFER_METRES,
                         cancelled=_not_cancelled):
    """Measure official permeability unit surfaces against the active basin and retain both map geometries."""
    _check(cancelled)
    if not math.isfinite(buffer_m) or buffer_m < 0:
        raise ValueError('La anchura del buffer de permeabilidad debe ser no negativa.')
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
            'Superficie con más de una unidad de permeabilidad cartografiada. El área se contabiliza una sola vez.',
            overlapping / 1e6, overlapping / area * 100))
    else:
        overlapping = 0.
    if uncovered > tolerance:
        rows.append(HydrogeologyRow('', 'Sin cobertura IGME',
            'Área de la divisoria sin una unidad de permeabilidad publicada en esta capa.', uncovered / 1e6,
            uncovered / area * 100))
    else:
        uncovered = 0.
    result = tuple(rows)
    return HydrogeologyResult(result, _summary(result, uncovered / 1e6, overlapping / 1e6),
        _features(geometries, representatives), _features(buffered, representatives),
        basin_crs.ExportToWkt(), area / 1e6, uncovered / 1e6, overlapping / 1e6, IGME_SOURCE_ID)
