"""Vector working copy. A mixed polygon retains one geometry and all its components."""
from pathlib import Path
import json
from copy import deepcopy
from hashlib import sha256
import math
from collections import OrderedDict, defaultdict
from threading import Lock
from types import SimpleNamespace
from osgeo import ogr
from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsGeometry,
                       QgsSpatialIndex, QgsVectorLayer, QgsVectorFileWriter)
from qgis.PyQt.QtCore import QVariant
from .basin_hydrology import _basin, _check
from .siose_ar import read_inventory, crop_group


def expanded(analysis, metres):
    basin, ref, area = _basin(analysis)
    geom = basin.Buffer(metres / ref.GetLinearUnits(), 16)
    return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()), crs_wkt=analysis.crs_wkt,
                           area_m2=geom.GetArea())


def split_inventory(analysis, inventory, *, ring=False):
    basin, _, area = _basin(analysis)
    shapes, values, areas = {}, {}, defaultdict(float)
    for pid,(wkb,_) in inventory[0].items():
        geom = ogr.CreateGeometryFromWkb(wkb)
        part = geom.Difference(basin) if ring else geom.Intersection(basin)
        if part is None:
            raise ValueError(f'No se pudo recortar el polígono {pid}.')
        if part.IsEmpty() or part.GetDimension()!=2 or part.GetArea()<=0:
            continue
        from .clc2000 import _polygons
        part = _polygons(part)
        size = part.GetArea()
        shapes[pid] = (bytes(part.ExportToWkb()),size)
        values[pid] = inventory[1][pid]
        for k,f in values[pid]:
            areas[k] += size*f
    return shapes,values,areas,area


# One immutable snapshot per process. Grid, slope and soil are deliberately
# absent: only the geometric split and evidence are cached, never P₀.
_last_pair = None


def load_pair(path, analysis, metres, cancel):
    global _last_pair
    _check(cancel)
    document = key = None
    if str(path).lower().endswith('.json'):
        from .siose_wfs import FORMAT, inventory
        payload = Path(path).read_bytes()
        if len(payload) <= 32*1024**2:
            key = (sha256(payload).digest(), bytes(analysis.geometry_wkb),
                   analysis.crs_wkt, analysis.area_m2, metres)
            cached = _last_pair
            if cached is not None and cached[0] == key:
                _check(cancel)
                return deepcopy(cached[1])
        document = json.loads(payload)
        del payload
        if document.get('format') != FORMAT:
            # A local manifest can reference other mutable GeoPackages.
            document = key = None
    extent = expanded(analysis,metres)
    if document is None:
        full = read_inventory(path,extent,cancel)
    else:
        from .siose_wfs_auxiliary import refine_inventory
        full = inventory(document,extent,cancel)
        try:
            full = refine_inventory(full,document,extent,cancel)
        except InterruptedError:
            raise
        except (OSError,ValueError,TypeError,KeyError,RuntimeError):
            key = None  # Do not keep a transient failure.
    inside = split_inventory(analysis,full)
    if not inside[0]:
        raise ValueError('El GeoPackage no cubre la cuenca.')
    ring=split_inventory(analysis,full,ring=True)
    # The denominator of the exterior inventory is the requested fringe,
    # not the basin. This prevents a basin-only WFS cache from satisfying a
    # later explicit buffer request.
    pair = inside,(*ring[:3],max(0.,extent.area_m2-inside[3]))
    _check(cancel)
    if key is not None:
        _last_pair = (key,deepcopy(pair))
    return pair


# Retain a few exact union areas, never the (potentially large) WKB payloads.
# The same geometry is checked by the downloader, the P₀ worker and the GUI.
_coverage_areas = OrderedDict()
_coverage_lock = Lock()


def _union_area(geometries):
    from .clc2000 import _polygons
    parts = ogr.Geometry(ogr.wkbMultiPolygon)
    for wkb in geometries:
        for polygon in _polygons(ogr.CreateGeometryFromWkb(wkb)):
            parts.AddGeometry(polygon)
    combined = parts.UnionCascaded()
    return None if combined is None else combined.GetArea()


def coverage_percent(inventory):
    """Actual polygon union as percent of basin, without buffer or double count."""
    features, _, _, area = inventory
    if area <= 0 or not math.isfinite(area):
        return None
    if not features:
        return 0.
    try:
        # Snapshot mutable edits before hashing. Lengths delimit each geometry.
        geometries = tuple(bytes(wkb) for wkb, _ in features.values())
        digest = sha256()
        for wkb in geometries:
            digest.update(len(wkb).to_bytes(8, 'big'))
            digest.update(wkb)
        key = digest.digest()
        with _coverage_lock:
            covered = _coverage_areas.get(key)
            if covered is not None:
                _coverage_areas.move_to_end(key)
        if covered is None:
            # GEOS runs without the lock so independent QGIS jobs stay responsive.
            covered = _union_area(geometries)
            if covered is None or not math.isfinite(covered):
                return None
            with _coverage_lock:
                _coverage_areas[key] = covered
                if len(_coverage_areas) > 8:
                    _coverage_areas.popitem(last=False)
        # A change in the requested basin or buffer can alter the denominator.
        return max(0., min(100., 100 * covered / area))
    except (ValueError, RuntimeError):
        return None


WFS_MIN_COVERAGE = 99.


def covers_request(pair,metres):
    pct=coverage_percent(pair[0])
    if pct is None or pct<WFS_MIN_COVERAGE:
        return False
    if metres:
        ring=coverage_percent(pair[1]) if pair[1] is not None else None
        return ring is not None and ring>=WFS_MIN_COVERAGE
    return True


def wfs_pair(analysis, metres, folder, cancel, progress, previous=None, *,
             force_refresh=False, upgrade=False):
    """Reuse complete local coverage; retry an incomplete live cache once.

    An embedded portable snapshot remains offline until explicitly refreshed.
    """
    from .siose_wfs import fetch, upgrade_cached, current_paging_cache
    extent = expanded(analysis, metres)
    folder = Path(folder)
    if previous and Path(previous).is_file() and not force_refresh:
        previous = Path(previous)
        live = previous.parent.resolve() == folder.resolve()
        if live and not current_paging_cache(previous, analysis=extent):
            # A different basin or a wider buffer should first try its own
            # normal cache and resumable tiles. Do not refresh the old extent.
            previous = None
    if previous and Path(previous).is_file() and not force_refresh:
        previous = Path(previous)
        live = previous.parent.resolve() == folder.resolve()
        try:
            if upgrade and live:
                upgrade_cached(previous, extent, cancel)
            pair = load_pair(previous, analysis, metres, cancel)
        except InterruptedError:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            if not live:
                raise
            force_refresh = True
        else:
            if not live or covers_request(pair,metres):
                return previous, pair
            # A complete basin-only snapshot is valid for its original
            # request. Obtain the expanded extent normally (reuse checkpoints)
            # instead of forcing an entirely new refresh.
            force_refresh = not metres or not covers_request(pair,0)
    path = fetch(extent, folder, cancel, progress, force_refresh=force_refresh)
    try:
        pair = load_pair(path, analysis, metres, cancel)
        complete = covers_request(pair,metres)
    except InterruptedError:
        raise
    except (OSError, ValueError, TypeError, KeyError):
        if force_refresh:
            raise
        # The canonical cache may contain no usable intersection at all.
        complete = False
    if not force_refresh and not complete:
        path = fetch(extent, folder, cancel, progress, force_refresh=True)
        pair = load_pair(path, analysis, metres, cancel)
    return path, pair


def layer_for(inv, analysis, title):
    layer = QgsVectorLayer('MultiPolygon',title,'memory')
    layer.setCrs(QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt))
    provider = layer.dataProvider()
    from .siose_wfs import is_wfs_code,OFFSET
    harmonised=all(is_wfs_code(k[0]) for k in inv[2])
    layer.setCustomProperty('HidroCAUMAX/siose_codiige',harmonised)
    fields = [QgsField('id_polygon',QVariant.String),QgsField('CODIIGE' if harmonised else 'cobertura',QVariant.Int),
              QgsField('atributos',QVariant.String),QgsField('porcentaje',QVariant.Double),
              QgsField('usos',QVariant.String),QgsField('grupo_da',QVariant.Int),
              QgsField('resto_json',QVariant.String)]
    if harmonised: fields.append(QgsField('evidencia_auxiliar',QVariant.String))
    if not provider.addAttributes(fields):
        raise ValueError('No se pudieron crear los campos SIOSE AR.')
    layer.updateFields()
    def component(item):
        key,f = item
        return [key[0]-OFFSET if harmonised else key[0],','.join(map(str,key[1])),f*100,
                ','.join(map(str,key[2])) if len(key)>2 else '',crop_group(key)]
    batch=[]
    for pid,(wkb,_) in inv[0].items():
        feature=QgsFeature(layer.fields())
        geom=QgsGeometry()
        geom.fromWkb(wkb)
        geom.convertToMultiType()
        feature.setGeometry(geom)
        parts=sorted(inv[1][pid],key=lambda item:-item[1])
        attributes=[pid,*component(parts[0]),json.dumps([component(x) for x in parts[1:]])]
        if harmonised:
            from .siose_wfs_auxiliary import context_info
            info=context_info(parts[0][0]);attributes.append(info['detail'] if info else '')
        feature.setAttributes(attributes)
        batch.append(feature)
    if not provider.addFeatures(batch)[0]:
        raise ValueError('No se pudo construir la capa SIOSE AR.')
    layer.updateExtents()
    layer.setCustomProperty('HidroCAUMAX/siose_ar',True)
    layer.setDisplayExpression('"id_polygon"')
    return layer


def from_layer(layer, analysis):
    """Validate edited features, preserve mixtures and reject overlap before recomputing."""
    basin,_,area=_basin(analysis)
    shapes,values,areas={},{},defaultdict(float)
    index=QgsSpatialIndex()
    previous={}
    from .siose_wfs import tagged
    harmonised=layer.fields().indexFromName('CODIIGE')>=0
    def codes(value):
        return tuple(sorted({int(v) for v in str(value or '').split(',') if v.strip()}))
    for feat in layer.getFeatures():
        pid,cov,attrs,pct,uses,da,rest=feat.attributes()[:7]
        if not pid or str(pid) in shapes:
            raise ValueError('Cada polígono necesita un id_polygon distinto.')
        pid=str(pid)
        geom=feat.geometry()
        if geom.isEmpty() or not geom.isGeosValid():
            raise ValueError(f'Geometría no válida en {pid}.')
        part=ogr.CreateGeometryFromWkb(bytes(geom.asWkb())).Intersection(basin)
        if not part or part.GetDimension()!=2 or part.GetArea()<=0:
            raise ValueError(f'El polígono {pid} queda fuera de la cuenca.')
        if abs(geom.area()-part.GetArea()) > max(1e-5,geom.area()*1e-8):
            raise ValueError(f'El polígono {pid} rebasa la divisoria.')
        for fid in index.intersects(geom.boundingBox()):
            if previous[fid].intersection(geom).area()>1e-5:
                raise ValueError(f'Solape en el polígono {pid}.')
        index.addFeature(feat)
        previous[feat.id()]=geom
        parts=[]
        for c,a,p,u,g in [[cov,attrs,pct,uses,da],*json.loads(str(rest or '[]'))]:
            key=(tagged(c) if harmonised else int(c),codes(a))
            if u or g:
                key+=(codes(u),)
            if g:
                key+=(int(g),)
            f=float(p)/100
            if not 0<f<=1:
                raise ValueError(f'Porcentaje no válido en {pid}.')
            parts.append((key,f))
        total=math.fsum(f for _,f in parts)
        if not math.isclose(total,1,abs_tol=1e-6):
            raise ValueError(f'Las coberturas de {pid} no suman 100 %.')
        size=part.GetArea()
        shapes[pid]=(bytes(part.ExportToWkb()),size)
        values[pid]=[(k,f/total) for k,f in parts]
        for k,f in values[pid]:
            areas[k]+=size*f
    if not shapes:
        raise ValueError('El recorte no contiene polígonos.')
    return shapes,values,areas,area


def export_layer(layer, path, project):
    options=QgsVectorFileWriter.SaveVectorOptions()
    options.driverName='GPKG'
    options.layerName='SIOSE_AR_recorte'
    result=QgsVectorFileWriter.writeAsVectorFormatV3(layer,str(path),project.transformContext(),options)
    if result[0]!=QgsVectorFileWriter.NoError:
        raise ValueError(result[1] or 'No se pudo exportar la capa.')


