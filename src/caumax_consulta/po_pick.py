"""Resolve a map point using the active product's grid, CRS and class index."""
from math import floor,isclose,isfinite
from osgeo import gdal,ogr
from qgis.core import QgsCoordinateReferenceSystem,QgsCoordinateTransform,QgsGeometry
from .internal_po_hover import open_classes

FIELDS=('group','code','description','slope','tillage')


def location(point,crs,wkt,project):
    destination=QgsCoordinateReferenceSystem.fromWkt(wkt)
    if not destination.isValid():
        raise ValueError('Sistema de coordenadas no válido.')
    if destination==crs:
        return point
    return QgsCoordinateTransform(crs,destination,project).transform(point)


def sample(ds,point,crs,project):
    pos=location(point,crs,ds.GetProjectionRef(),project)
    x,y=gdal.ApplyGeoTransform(gdal.InvGeoTransform(ds.GetGeoTransform()),pos.x(),pos.y())
    if not (0<=x<ds.RasterXSize and 0<=y<ds.RasterYSize):
        return None
    col,row=floor(x),floor(y)
    band=ds.GetRasterBand(1)
    if not band.GetMaskBand().ReadAsArray(col,row,1,1)[0,0]:
        return None
    raw=float(band.ReadAsArray(col,row,1,1)[0,0])
    if not isfinite(raw) or raw==band.GetNoDataValue():
        return None
    return raw*(band.GetScale() if band.GetScale() is not None else 1.)+(band.GetOffset() or 0.)


def value_at(record,point,crs,project):
    for field in ('edited_clip_path','source_path'):
        path=record.get(field)
        if path:
            ds=gdal.Open(str(path).split('|',1)[0],gdal.GA_ReadOnly)
            if ds is None:
                raise ValueError('No se puede consultar el ráster seleccionado.')
            value=sample(ds,point,crs,project)
            if value is not None:
                return value


def components(record,fingerprint,point,crs,project,split):
    ds,labels=open_classes(record['source_path'],fingerprint)
    index=sample(ds,point,crs,project)
    if not index:
        return []
    label=labels[int(index)]
    value=value_at(record,point,crs,project) if record.get('edited_clip_path') else None
    edited=value is not None and not isclose(value,label['po'],abs_tol=1e-6,rel_tol=1e-7)
    if label.get('parts'):
        pos=location(point,crs,ds.GetProjectionRef(),project)
        p=ogr.Geometry(ogr.wkbPoint)
        p.AddPoint_2D(pos.x(),pos.y())
        candidates=[labels[i] for i,_,wkb in label['parts']
                    if ogr.CreateGeometryFromWkb(bytes.fromhex(wkb)).Intersects(p)]
    else:
        candidates=[label]
    return [(tuple(item[k] for k in FIELDS),value if edited else item['po'])
            for piece in candidates for item in (piece.get('fractions') if split else None) or [piece]]


def matching_rows(analysis,state,kind,rows,point,crs,project):
    basin=QgsGeometry()
    basin.fromWkb(analysis.geometry_wkb)
    if not basin.intersects(QgsGeometry.fromPointXY(location(point,crs,analysis.crs_wkt,project))):
        return []
    published=kind in ('po','po500')
    ref_value=None
    if published:
        result=state.get('p0_result' if kind=='po' else 'po_miteco_result') or {}
        ref_value=value_at(result,point,crs,project)
        if ref_value is None:
            return []
    source=state.get('po_siose_result' if kind=='po_siose' else 'po_internal_result')
    parts=[]
    if source and (not published or any(r.get('internal_po') is not None for r in rows)):
        parts=components(source,state['basin_fingerprint'],point,crs,project,not published)
    matches=[]
    for i,r in enumerate(rows,2):
        if published and not isclose(ref_value,r['po'],rel_tol=1e-8,abs_tol=1e-8):
            continue
        if published and r.get('internal_po') is None:
            if not parts:
                matches.append(i)
            continue
        value=r['internal_po'] if published else r['po']
        if any(tuple(r[k] for k in FIELDS)==key and isclose(value,po,abs_tol=1e-6,rel_tol=1e-7)
               for key,po in parts):
            matches.append(i)
    return matches
