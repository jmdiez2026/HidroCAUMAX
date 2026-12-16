"""Intersect CLC2000 polygons with the current basin and measure the classes."""

from collections import defaultdict
from dataclasses import dataclass, replace
import json
import math
from uuid import uuid4

from osgeo import gdal, ogr, osr

from .basin_hydrology import _reference
from .clc2000_source import CLC_LEGEND, fetch_detailed_clc


_CODE_FIELDS = ('clc_code', 'codigo_clc', 'corine_code', 'corine_cod', 'code_00', 'code_2000', 'clc2000', 'clc00',
                'clc_codi', 'cod_00', 'cod_clc', 'code00_3', 'codigo', 'code')
_NATIONAL_FIELDS = ('clc_nac', 'code_5', 'clc5', 'cod_5', 'codigo_5', 'code_00_5', 'code00_5', 'clc00_5')
_NAME_FIELDS = ('land_use', 'uso_suelo', 'nom00siu', 'label3', 'label', 'descr', 'description', 'descripcio',
                'desc00_3', 'name', 'uso')


CLC_NAMES = {code: name for code, (name, _) in CLC_LEGEND.items()}


@dataclass(frozen=True)
class CLCFeature:
    code: str
    name: str
    geometry_wkb: bytes
    national_code: str = ''
    inferred_code: str = ''

    @property
    def po_code(self):
        return self.national_code or self.inferred_code or self.code


@dataclass(frozen=True)
class CLCRow:
    code: str
    name: str
    area_km2: float
    percent: float


@dataclass(frozen=True)
class CLCSummary:
    rows: tuple[CLCRow, ...]
    area_km2: float
    uncovered_km2: float


@dataclass(frozen=True)
class CLCCrop(CLCSummary):
    features: tuple[CLCFeature, ...]
    buffered_features: tuple[CLCFeature, ...]
    crs_wkt: str
    source_name: str = ''
    source_url: str = ''
    attribution: str = ''


def _not_cancelled():
    return False


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Recorte de usos del suelo CLC2000 cancelado.')


def _basin_polygon(wkb):
    geometry = ogr.CreateGeometryFromWkb(bytes(wkb))
    if (geometry is None or geometry.IsEmpty() or ogr.GT_Flatten(geometry.GetGeometryType())
            not in (ogr.wkbPolygon, ogr.wkbMultiPolygon) or not geometry.IsValid()):
        raise ValueError('La divisoria activa no es una geometría poligonal válida.')
    geometry.FlattenTo2D()
    area = geometry.GetArea()
    if not math.isfinite(area) or area <= 0:
        raise ValueError('No se puede determinar la superficie de la divisoria activa.')
    return geometry


def _add_polygons(destination, geometry):
    kind = ogr.GT_Flatten(geometry.GetGeometryType())
    if geometry.IsEmpty():
        return
    if kind == ogr.wkbPolygon and geometry.GetArea() > 0:
        destination.AddGeometry(geometry)
    elif kind in (ogr.wkbMultiPolygon, ogr.wkbGeometryCollection):
        for part in geometry:
            _add_polygons(destination, part)


def _polygons(geometry):
    if geometry is None:
        raise ValueError('No se pudo procesar una geometría CLC2000.')
    result = ogr.Geometry(ogr.wkbMultiPolygon)
    _add_polygons(result, geometry)
    return result


def _bounds(geometry, operation):
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    box = (xmin, ymin, xmax, ymax)
    if operation is not None:
        box = operation.TransformBounds(*box, 21)
    if (not all(math.isfinite(value) for value in box)
            or box[0] >= box[2] or box[1] >= box[3]):
        raise ValueError('No se puede localizar la divisoria en la capa CLC2000.')
    return box


def _transformation(source, target):
    return None if source.IsSame(target) else osr.CoordinateTransformation(source, target)


def _record(code, name):
    value = str(code).strip()
    # Spain's national nomenclature can extend the European three-digit code.
    if len(value) not in (3, 5) or not value.isascii() or not value.isdigit():
        return '', ''
    normalized = value[:3]
    if normalized not in CLC_NAMES:
        return '', ''
    label = str(name or '').strip() if len(value) == 3 else ''
    return normalized, label or CLC_NAMES[normalized]


def _projected_polygon(wkb, operation, source_is_geographic):
    geometry = ogr.CreateGeometryFromWkb(bytes(wkb))
    if geometry is None or geometry.IsEmpty():
        raise ValueError('La fuente CLC2000 contiene una geometría vacía.')
    geometry.FlattenTo2D()
    if operation is not None:
        geometry.Segmentize(.01 if source_is_geographic else 1000)
        if geometry.Transform(operation) != 0:
            raise ValueError('No se ha podido transformar un polígono CLC2000 al CRS de la cuenca.')
    if not geometry.IsValid():
        geometry = _polygons(geometry.MakeValid())
    return geometry


def _clean_intersection(geometry, boundary, prepared):
    if not prepared.Intersects(geometry):
        return None
    overlap = _polygons(geometry if prepared.Contains(geometry) else boundary.Intersection(geometry))
    return None if overlap.IsEmpty() else overlap


def _summary(features, basin_area, cancelled):
    areas = defaultdict(float)
    names = {}
    covered_parts = ogr.Geometry(ogr.wkbMultiPolygon)
    for code, name, geometry in features:
        _check_cancelled(cancelled)
        area = geometry.GetArea()
        if not math.isfinite(area) or area < 0:
            raise ValueError('No se puede calcular la superficie de un polígono CLC2000.')
        areas[code[:3]] += area
        names.setdefault(code[:3], name)
        _add_polygons(covered_parts, geometry)
    gross = sum(areas.values())
    covered = gross
    if covered_parts.GetGeometryCount() > 1:
        union = covered_parts.UnionCascaded()
        if union is None:
            raise ValueError('No se ha podido calcular la cobertura CLC2000 en la cuenca.')
        covered = union.GetArea()
    tolerance_m2 = max(.01, basin_area * 1e-8)
    if gross - covered > tolerance_m2:
        # Merge duplicates at the most detailed available level. Distinct
        # Spanish subtypes can have different Po even within one CLC class.
        areas.clear()
        by_class = defaultdict(lambda: ogr.Geometry(ogr.wkbMultiPolygon))
        for code, _, geometry in features:
            _add_polygons(by_class[code], geometry)
        for code, members in by_class.items():
            _check_cancelled(cancelled)
            merged = members.UnionCascaded()
            if merged is None:
                raise ValueError(f'No se ha podido calcular la superficie de la clase CLC {code}.')
            areas[code[:3]] += merged.GetArea()
        if sum(areas.values()) - covered > tolerance_m2:
            raise ValueError('Hay polígonos CLC2000 solapados con códigos distintos dentro de la cuenca.')
    rows = [CLCRow(code, names[code], area / 1e6, 100 * area / basin_area)
            for code, area in sorted(areas.items()) if area > 0]
    remaining = max(0, basin_area - covered)
    if remaining > tolerance_m2:
        rows.append(CLCRow('', 'Sin datos', remaining / 1e6, 100 * remaining / basin_area))
    return CLCSummary(tuple(rows), basin_area / 1e6, remaining / 1e6)


def _field_indices(layer):
    definition = layer.GetLayerDefn()
    fields = {definition.GetFieldDefn(i).GetName().casefold(): i
              for i in range(definition.GetFieldCount())}
    code = next((fields[key] for key in (*_CODE_FIELDS, *_NATIONAL_FIELDS) if key in fields), None)
    name = next((fields[key] for key in _NAME_FIELDS if key in fields), None)
    candidates = [fields[key] for key in (*_NATIONAL_FIELDS, *_CODE_FIELDS) if key in fields]
    return code, name, candidates, fields.get('snczi_est')


def _layer_records(layer, source_crs, basin_crs, extent, cancelled, fields):
    layer.SetSpatialFilterRect(*_bounds(extent, _transformation(basin_crs, source_crs)))
    operation = _transformation(source_crs, basin_crs)
    code_field, name_field, candidates, estimate = fields
    for feature in layer:
        _check_cancelled(cancelled)
        code = feature.GetField(code_field)
        label = feature.GetField(name_field) if name_field is not None else ''
        code, name = _record(code, label)
        national = next((value for value in (str(feature.GetField(i)).strip() for i in candidates)
                         if len(value) == 5 and value.startswith(code) and value.isascii() and value.isdigit()), '')
        inferred = str(feature.GetField(estimate)).strip() if estimate is not None else ''
        if national or len(inferred) != 5 or not inferred.startswith(code) or not inferred.isdigit():
            inferred = ''
        geometry = feature.GetGeometryRef()
        if code and geometry is not None and not geometry.IsEmpty():
            yield code, name, _projected_polygon(geometry.ExportToWkb(), operation,
                                                 source_crs.IsGeographic()), national, inferred


def _crop_from_records(records, basin_crs, basin, buffer_zone, cancelled):
    strict_prepared = basin.CreatePreparedGeometry()
    buffered_prepared = buffer_zone.CreatePreparedGeometry() if buffer_zone is not None else None
    strict = []
    with_buffer = []
    strict_areas = []
    for code, name, geometry, national, inferred in records:
        _check_cancelled(cancelled)
        clipped = _clean_intersection(geometry, basin, strict_prepared)
        if clipped is not None:
            strict_areas.append((national or inferred or code, name, clipped))
            strict.append(CLCFeature(code, name, bytes(clipped.ExportToWkb()), national, inferred))
        if buffered_prepared is not None:
            clipped_buffer = _clean_intersection(geometry, buffer_zone, buffered_prepared)
            if clipped_buffer is not None:
                with_buffer.append(CLCFeature(code, name, bytes(clipped_buffer.ExportToWkb()), national, inferred))
    summary = _summary(strict_areas, basin.GetArea(), cancelled)
    return CLCCrop(summary.rows, summary.area_km2, summary.uncovered_km2, tuple(strict),
                   tuple(with_buffer), basin_crs.ExportToWkt())


def _vector_paths(filename):
    if not filename.lower().endswith('.zip'):
        return (filename,)
    archive = '/vsizip/{' + filename.replace('\\', '/') + '}'
    entries = [name for name in (gdal.ReadDirRecursive(archive) or ())
               if name.lower().endswith(('.gpkg', '.shp')) and not name.startswith('__MACOSX/')]
    geopackages = [name for name in entries if name.lower().endswith('.gpkg')]
    return tuple(f'{archive}/{name}' for name in (geopackages or entries))


def _local_records(filename, layer_name, basin_crs, extent, cancelled):
    found = False
    for path in _vector_paths(filename):
        _check_cancelled(cancelled)
        dataset = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY)
        if dataset is None:
            raise ValueError(f'No se puede abrir el archivo vectorial CLC2000: {path}.')
        for index in range(dataset.GetLayerCount()):
            layer = dataset.GetLayer(index)
            if layer_name and layer.GetName() != layer_name:
                continue
            reference = layer.GetSpatialRef()
            fields = _field_indices(layer)
            if reference is None or fields[0] is None or ogr.GT_Flatten(layer.GetGeomType()) not in (
                    ogr.wkbUnknown, ogr.wkbPolygon, ogr.wkbMultiPolygon):
                continue
            found = True
            source_crs = _reference(reference.ExportToWkt(), 'CLC2000')
            yield from _layer_records(layer, source_crs, basin_crs, extent, cancelled, fields)
    if not found:
        raise ValueError('El archivo CLC2000 debe contener polígonos, código CLC y un CRS definido.')


def clip_basin(geometry_wkb, crs_wkt, *, buffer_m=0, cancelled=_not_cancelled,
              source_path=None, source_layer=None, refine=False, cnig_archive=False):
    """Return the basin clip and an optional separate exterior band in its CRS."""
    _check_cancelled(cancelled)
    basin = _basin_polygon(geometry_wkb)
    basin_crs = _reference(crs_wkt, 'La cuenca', metric=True)
    if not math.isfinite(buffer_m) or buffer_m < 0:
        raise ValueError('La anchura del buffer CLC2000 debe ser un valor no negativo.')
    buffered = basin.Buffer(buffer_m, 24) if buffer_m else basin
    if buffered is None or buffered.IsEmpty():
        raise ValueError('No se ha podido crear el buffer de la divisoria activa.')
    buffer_zone = _polygons(buffered.Difference(basin)) if buffer_m else None

    base = None
    if source_path is not None:
        records = _local_records(str(source_path), source_layer, basin_crs, buffered, cancelled)
        base = _crop_from_records(records, basin_crs, basin, buffer_zone, cancelled)
        # A file explicitly supplied by the user, including a previous edit,
        # is authoritative. Only augment the auto-detected European archive.
        if not (cnig_archive and refine) or any(
                f.national_code or f.inferred_code for f in (*base.features, *base.buffered_features)):
            return base
        base = replace(base, source_name='CLC2000 · CNIG local')

    source_crs = osr.SpatialReference()
    source_crs.ImportFromEPSG(25830)
    source_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    extent = _bounds(buffered, _transformation(basin_crs, source_crs))
    providers = [fetch_detailed_clc]
    if refine:
        from .clc2000_andalucia import fetch_andalucia_clc
        from .clc2000_euskadi import fetch_euskadi_clc
        from .clc2000_national import national_crop
        # Keep the ICV service for Valencia. Elsewhere prefer the single
        # Spanish inventory, including basins crossing regional borders.
        providers.extend((national_crop, fetch_euskadi_clc, fetch_andalucia_clc))
    partial = []
    for provider in providers:
        try:
            if refine and provider is national_crop:
                crop = national_crop(basin_crs, basin, buffered, buffer_zone, cancelled)
                if crop is None:
                    continue
            else:
                detail = provider(extent, cancelled)
                if detail is None:
                    continue
                crop = _crop_document(detail, source_crs, basin_crs, basin, buffered, buffer_zone, cancelled)
            if _complete_detail(crop, buffer_zone, cancelled):
                return crop
            if crop.features or crop.buffered_features:
                partial.append(crop)
        except (RuntimeError, ValueError):
            _check_cancelled(cancelled)
    if base is None:
        try:
            base = _general_crop(extent, source_crs, basin_crs, basin, buffered, buffer_zone, cancelled)
        except (RuntimeError, ValueError):
            if not refine or not any(c.features for c in partial):
                raise
            base = max(partial, key=lambda c: c.area_km2 - c.uncovered_km2)
            partial.remove(base)
    if not refine:
        return base
    from .clc2000_refinement import mosaic, refine_siose
    for detail in reversed(partial):
        try:
            base = mosaic(base, detail, cancelled)
        except (RuntimeError, ValueError):
            _check_cancelled(cancelled)
    return refine_siose(base, extent, source_crs, basin_crs, cancelled)


def _general_crop(extent, source_crs, basin_crs, basin, buffered, buffer_zone, cancelled):
    from .clc2000_source import fetch_clc2000
    try:
        document = fetch_clc2000(extent, cancelled=cancelled)
        base = _crop_document(document, source_crs, basin_crs, basin, buffered, buffer_zone, cancelled)
    except (RuntimeError, ValueError) as service_error:
        from .clc2000_wms_vectors import fetch_historical_wms_vectors

        # KML supplies actual polygons. Its coordinates are WGS 84, even
        # though GetMap accepts a projected bounding box for the search.
        wms_crs = osr.SpatialReference()
        wms_crs.ImportFromEPSG(4326)
        wms_crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        try:
            document = fetch_historical_wms_vectors(extent, cancelled=cancelled)
            base = _crop_document(document, wms_crs, basin_crs, basin, buffered, buffer_zone, cancelled)
        except (RuntimeError, ValueError) as wms_error:
            raise RuntimeError(f'{service_error} · WMS histórico IGN ({wms_error})') from wms_error
    return base


def _complete_detail(crop, buffer_zone, cancelled):
    if not crop.features or crop.uncovered_km2 > max(1e-8, crop.area_km2 * 1e-8):
        return False
    if buffer_zone is not None:
        areas = [(item.national_code, item.name, ogr.CreateGeometryFromWkb(item.geometry_wkb))
                 for item in crop.buffered_features]
        band = _summary(areas, buffer_zone.GetArea(), cancelled)
        if band.uncovered_km2 > max(1e-8, band.area_km2 * 1e-8):
            return False
    return all(item.national_code for item in (*crop.features, *crop.buffered_features))


def _crop_document(document, source_crs, basin_crs, basin, buffered, buffer_zone, cancelled):
    _check_cancelled(cancelled)
    if not document.get('features'):
        return _crop_from_records((), basin_crs, basin, buffer_zone, cancelled)
    virtual_path = f'/vsimem/hidrocaumax-clc2000-{uuid4().hex}.geojson'
    gdal.FileFromMemBuffer(virtual_path, json.dumps(document, ensure_ascii=False).encode('utf-8'))
    dataset = None
    try:
        dataset = gdal.OpenEx(virtual_path, gdal.OF_VECTOR | gdal.OF_READONLY)
        if dataset is None or dataset.GetLayerCount() != 1:
            raise ValueError('El servicio oficial CLC2000 no ha devuelto una capa vectorial válida.')
        layer = dataset.GetLayer(0)
        fields = _field_indices(layer)
        if fields[0] is None:
            raise ValueError('El servicio oficial CLC2000 no ha devuelto el código de los polígonos.')
        records = _layer_records(layer, source_crs, basin_crs, buffered, cancelled, fields)
        result = _crop_from_records(records, basin_crs, basin, buffer_zone, cancelled)
        source = document.get('source') or {}
        return replace(result, source_name=source.get('name', ''),
                       source_url=source.get('url', ''), attribution=source.get('attribution', ''))
    finally:
        dataset = None
        gdal.Unlink(virtual_path)


def _edited_records(features, cancelled):
    for feature in features:
        _check_cancelled(cancelled)
        code, name = _record(feature.code, feature.name)
        if code:
            national = feature.national_code or str(feature.code).strip()
            if len(national) != 5 or not national.startswith(code) or not national.isdigit():
                national = ''
            inferred = feature.inferred_code
            if national or len(inferred) != 5 or not inferred.startswith(code) or not inferred.isdigit():
                inferred = ''
            yield code, name, _projected_polygon(feature.geometry_wkb, None, False), national, inferred


def clipped_edition(features, geometry_wkb, crs_wkt, *, cancelled=_not_cancelled):
    """Cut edited polygons at the basin boundary and update the class areas."""
    basin_crs = _reference(crs_wkt, 'La cuenca', metric=True)
    basin = _basin_polygon(geometry_wkb)
    records = _edited_records(features, cancelled)
    return _crop_from_records(records, basin_crs, basin, None, cancelled)


def summarize_clip(features, geometry_wkb, crs_wkt, *, cancelled=_not_cancelled):
    """Return the class areas of a saved vector edition."""
    edited = clipped_edition(features, geometry_wkb, crs_wkt, cancelled=cancelled)
    return CLCSummary(edited.rows, edited.area_km2, edited.uncovered_km2)
