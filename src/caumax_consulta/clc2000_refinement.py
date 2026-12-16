"""Spatially refine CLC2000 with regional inventories and compatible SIOSE 2005 covers."""
from collections import defaultdict
from dataclasses import replace
from functools import lru_cache
import json
import math
from http.client import HTTPException

from osgeo import ogr

from .clc2000 import (_check_cancelled, _polygons, _projected_polygon, _summary,
                      _transformation)
from .clc2000_siose_rules import infer_mosaic_242, infer_mosaic_243, infer_snczi
from .clc2000_source import _query
from .internal_po_rules import resolve_rule


SIOSE_URL = 'https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/SIOSE_2005/FeatureServer/0'
SIOSE_ATTRIBUTION = 'Información auxiliar SIOSE 2005 · IGN, CC BY 4.0 scne.es'
_PAGE = 1000
_MOSAICS = {'242': infer_mosaic_242, '243': infer_mosaic_243}


def _siose_records(bounds, source_crs, basin_crs, cancelled):
    """Only request the study envelope, ordered for pagination and cancellation."""
    project = _transformation(source_crs, basin_crs)
    left, bottom, right, top = bounds
    envelope = math.floor(left), math.floor(bottom), math.ceil(right), math.ceil(top)
    offset = 0
    last_id = -1
    while True:
        params = dict(where='1=1', geometry=','.join(map(str, envelope)),
                      geometryType='esriGeometryEnvelope', inSR=25830,
                      spatialRel='esriSpatialRelIntersects', returnGeometry='true',
                      outSR=25830, outFields='OBJECTID,CODE', orderByFields='OBJECTID',
                      resultRecordCount=_PAGE, resultOffset=offset, f='geojson')
        document = _query(SIOSE_URL, params, cancelled)
        crs = (document.get('crs') or {}).get('properties', {}).get('name')
        rows = document.get('features')
        if (document.get('type') != 'FeatureCollection' or not isinstance(rows, list)
                or crs not in ('EPSG:25830', 'urn:ogc:def:crs:EPSG::25830')):
            raise ValueError('Respuesta geográfica SIOSE no válida.')
        for row in rows:
            _check_cancelled(cancelled)
            props = row.get('properties') or {}
            oid = props.get('OBJECTID')
            if type(oid) is not int or oid <= last_id:
                raise ValueError('Paginación SIOSE no válida.')
            last_id = oid
            code = str(props.get('CODE') or '').strip()
            geom = row.get('geometry')
            if not code or not geom or geom.get('type') not in ('Polygon', 'MultiPolygon'):
                continue
            polygon = ogr.CreateGeometryFromJson(json.dumps(geom))
            if polygon is not None and not polygon.IsEmpty():
                yield code, _projected_polygon(polygon.ExportToWkb(), project, False)
        if not (document.get('exceededTransferLimit') or
                (document.get('properties') or {}).get('exceededTransferLimit')):
            return
        if not rows:
            raise ValueError('Consulta SIOSE incompleta.')
        offset += len(rows)


def _tiles(shape):
    west, east, south, north = shape.GetEnvelope()
    for x in range(math.floor(west / 1000), math.floor(east / 1000) + 1):
        for y in range(math.floor(south / 1000), math.floor(north / 1000) + 1):
            yield x, y


def _geometry(item):
    return ogr.CreateGeometryFromWkb(bytes(item.geometry_wkb))


def _union(shapes):
    polygons = ogr.Geometry(ogr.wkbMultiPolygon)
    for shape in shapes:
        for part in _polygons(shape):
            polygons.AddGeometry(part)
    return _polygons(polygons.UnionCascaded())


def _summary_of(items, area_m2, cancelled):
    return _summary([(f.po_code, f.name, _geometry(f)) for f in items], area_m2, cancelled)


def mosaic(base, detail, cancelled):
    """Retain the actual regional CLC polygons, fill only their gaps with the national layer."""
    def join(broad, precise):
        if not precise:
            return broad
        footprint = _union(_geometry(f) for f in precise)
        result = list(precise)
        for item in broad:
            _check_cancelled(cancelled)
            remainder = _polygons(_geometry(item).Difference(footprint))
            if not remainder.IsEmpty():
                result.append(replace(item, geometry_wkb=bytes(remainder.ExportToWkb())))
        return tuple(result)

    basin = join(base.features, detail.features)
    fringe = join(base.buffered_features, detail.buffered_features)
    summary = _summary_of(basin, base.area_km2 * 1e6, cancelled)
    if summary.uncovered_km2 > base.uncovered_km2 + 1e-8:
        raise ValueError('Pérdida de cobertura al combinar inventarios CLC2000.')
    return replace(base, features=basin, buffered_features=fringe, rows=summary.rows,
                   uncovered_km2=summary.uncovered_km2,
                   source_name=' + '.join(filter(None, (detail.source_name, base.source_name))),
                   attribution=' · '.join(filter(None, (detail.attribution, base.attribution))))


def _split(items, records, cancelled):
    """Subdivide each polygon, never transferring land across a CLC family boundary."""
    index = defaultdict(list)
    for pos, (_, geometry) in enumerate(records):
        for tile in _tiles(geometry):
            index[tile].append(pos)
    infer = lru_cache(maxsize=16384)(infer_snczi)
    for item in items:
        _check_cancelled(cancelled)
        if item.national_code or item.inferred_code:
            yield item
            continue
        shape = _geometry(item)
        prepared = shape.CreatePreparedGeometry()
        by_code = defaultdict(list)
        mosaic_rows = []
        for pos in sorted({i for tile in _tiles(shape) for i in index.get(tile, ())}):
            _check_cancelled(cancelled)
            label, other = records[pos]
            subtype = item.code if item.code in _MOSAICS else infer(item.code, label)
            if not subtype or not prepared.Intersects(other):
                continue
            clipped = _polygons(shape.Intersection(other))
            if not clipped.IsEmpty():
                by_code[subtype].append(clipped)
                if item.code in _MOSAICS:
                    mosaic_rows.append((label, clipped.GetArea()))
        if not by_code:
            yield item
            continue
        if mosaic_rows:
            subtype = _MOSAICS[item.code](mosaic_rows, area_m2=shape.GetArea())
            if subtype and sum(a for _, a in mosaic_rows) - _union(by_code[item.code]).GetArea() <= .01:
                yield replace(item, inferred_code=subtype)
            else:
                yield item
            continue
        parts = {key: _union(values) for key, values in by_code.items()}
        cover = _union(parts.values())
        # Conflicting auxiliary overlaps do not justify picking either class.
        if sum(g.GetArea() for g in parts.values()) - cover.GetArea() > .01:
            yield item
            continue
        remainder = _polygons(shape.Difference(cover))
        if abs(cover.GetArea() + remainder.GetArea() - shape.GetArea()) > max(.01, shape.GetArea() * 1e-8):
            yield item
            continue
        for subtype, geom in sorted(parts.items()):
            yield replace(item, inferred_code=subtype, geometry_wkb=bytes(geom.ExportToWkb()))
        if not remainder.IsEmpty():
            yield replace(item, geometry_wkb=bytes(remainder.ExportToWkb()))


def refine_siose(crop, bounds, source_crs, basin_crs, cancelled):
    if not any(not f.national_code for f in (*crop.features, *crop.buffered_features)):
        return crop
    try:
        records = list(_siose_records(bounds, source_crs, basin_crs, cancelled))
        if not records:
            return crop
        basin = tuple(_split(crop.features, records, cancelled))
        fringe = tuple(_split(crop.buffered_features, records, cancelled))
        if not any(f.inferred_code for f in (*basin, *fringe)):
            return crop
        summary = _summary_of(basin, crop.area_km2 * 1e6, cancelled)
        if abs(summary.uncovered_km2 - crop.uncovered_km2) > 1e-8:
            raise ValueError('Cobertura SIOSE inconsistente.')
        label = 'SIOSE 2005 (estimación)' if any(f.inferred_code for f in basin) else 'SIOSE 2005 solo en el buffer'
        return replace(crop, features=basin, buffered_features=fringe, rows=summary.rows,
                       source_name=crop.source_name + ' + ' + label,
                       attribution=crop.attribution + ' · ' + SIOSE_ATTRIBUTION)
    except InterruptedError:
        raise
    except (OSError, HTTPException, RuntimeError, ValueError, TypeError, AttributeError):
        _check_cancelled(cancelled)
        return replace(crop, source_name=crop.source_name + ' · sin detalle SIOSE 2005 disponible')


def provenance(crop, overrides=None):
    """Area by evidence, computed only on the basin and kept in the portable project."""
    areas = defaultdict(float)
    codes = defaultdict(set)
    for item in crop.features:
        origin = 'clc5' if item.national_code else 'siose' if item.inferred_code else 'clc3'
        areas[origin] += _geometry(item).GetArea()
        option = resolve_rule(item.po_code, overrides)
        codes[origin].add(option.code if option else item.po_code)
    # Local files may contain the same feature twice. For coincident
    # geometries with the same code, count the strongest evidence once.
    covered = (crop.area_km2 - crop.uncovered_km2) * 1e6
    if sum(areas.values()) > covered + max(.01, covered * 1e-8):
        used = None
        for origin, present in (('clc5', lambda f: f.national_code),
                                ('siose', lambda f: f.inferred_code)):
            shapes = [_geometry(f) for f in crop.features if present(f)]
            if not shapes:
                continue
            footprint = _union(shapes)
            areas[origin] = (footprint if used is None else footprint.Difference(used)).GetArea()
            used = footprint if used is None else used.Union(footprint)
        areas['clc3'] = max(0., covered - areas['clc5'] - areas['siose'])
    return dict(source=crop.source_name, attribution=crop.attribution,
                codes={k: sorted(v) for k, v in codes.items()},
                percent={k: areas[k] / (crop.area_km2 * 1e4) for k in codes})
