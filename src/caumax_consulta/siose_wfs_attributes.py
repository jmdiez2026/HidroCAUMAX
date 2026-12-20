"""Web evidence of declared irrigation and forest crown cover for SIOSE AR.

Use actual declaration (not SIGPAC's potential-irrigation coefficient) and the
MITECO MFE mirror published by region. No personal/claim identifiers are saved.
A recent campaign is not evidence that irrigation was identical in 2017.
"""
import json
import math
import time
from urllib.parse import urlencode, urljoin, urlsplit, quote
from urllib.request import Request, urlopen
from osgeo import ogr, osr
from .basin_hydrology import _basin, _check
from .clc2000 import _polygons
from .siose_wfs_auxiliary import _reference, VERSION, MAX_BYTES, MAX_IDS

SIGPAC='https://sigpac-hubcloud.es/ogcapi/collections/cultivo_declarado/items'
MFE='https://services1.arcgis.com/nCKYwcSONQTkPA4K/ArcGIS/rest/services/'
# Bounding envelopes only select plausible official-data mirrors. Actual
# eligibility is checked by exact polygon overlaps, not by these rectangles.
REGIONS=(
 ('Mapa_Forestal_de_Andalucía',(-7.6,35.8,-1.5,38.9)),
 ('Mapa_Forestal_de_Aragón',(-2.2,39.6,1.0,43.0)),
 ('Mapa_Forestal_de_Canarias',(-18.3,27.5,-13.3,29.5)),
 ('Mapa_Forestal_de_Cantabria',(-5.0,42.7,-3.0,43.7)),
 ('Mapa_Forestal_de_Castilla_La_Mancha',(-5.5,37.7,-0.8,41.4)),
 ('Mapa_Forestal_de_Castilla_y_León',(-7.3,39.9,-1.7,43.4)),
 ('Mapa_Forestal_de_Cataluña',(-0.2,40.4,3.5,43.0)),
 ('Mapa_Forestal_de_Extremadura',(-7.6,37.8,-4.5,40.5)),
 ('Mapa_Forestal_de_Galicia',(-9.5,41.7,-6.7,43.9)),
 ('Mapa_Forestal_de_Illes_Balears',(1.0,38.5,4.5,40.2)),
 ('Mapa_Forestal_de_la_Comunidad_de_Madrid',(-4.7,39.8,-2.9,41.3)),
 ('Mapa_Forestal_de_la_Comunidad_Valenciana',(-1.7,37.7,1.0,40.9)),
 ('Mapa_Forestal_de_la_Región_de_Murcia',(-2.5,37.3,-0.5,39.0)),
 ('Mapa_Forestal_de_La_Rioja',(-3.3,41.8,-1.5,42.8)),
 ('Mapa_Forestal_de_Navarra',(-2.6,41.8,-0.6,43.4)),
 ('Mapa_forestal_del_País_Vasco',(-3.5,42.4,-1.6,43.6)),
 ('Mapa_Forestal_del_Principado_de_Asturias',(-7.3,42.8,-4.4,43.8)),
)
AGRICULTURAL=frozenset((210,231,232,235,236,250,260))
FOREST=frozenset((311,312,313))
SIGPAC_SOURCE='FEGA · SIGPAC · Cultivo Declarado (campaña en uso) · CC BY 4.0'
MFE_SOURCE='MITECO · MFE25 (copia regional Living Atlas; FCCARB)'


def _geo():
    s=osr.SpatialReference();s.ImportFromEPSG(4326);s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER);return s


def _bounds(analysis):
    geom,crs,_=_basin(analysis);geom.Transform(osr.CoordinateTransformation(crs,_geo()))
    x0,x1,y0,y1=geom.GetEnvelope()
    return x0,y0,x1,y1


def _get(url,deadline,cancelled):
    _check(cancelled);remaining=deadline-time.monotonic()
    if remaining<=0:raise TimeoutError('Tiempo de evidencias auxiliares agotado.')
    with urlopen(Request(url,headers={'Accept':'application/geo+json, application/json','User-Agent':'HidroCAUMAX QGIS'}),
                 timeout=min(8,remaining)) as response:
        raw=bytearray()
        while True:
            _check(cancelled);block=response.read(128*1024)
            if not block: break
            raw.extend(block)
            if len(raw)>MAX_BYTES or time.monotonic()>deadline:raise TimeoutError('Respuesta auxiliar demasiado grande o lenta.')
    data=json.loads(raw)
    if not isinstance(data,dict) or data.get('error'):raise ValueError('Respuesta de evidencias auxiliar no válida.')
    return data


def _polygon(raw,bounds,transform=None):
    if not isinstance(raw,dict) or raw.get('type') not in ('Polygon','MultiPolygon'):
        raise ValueError('Geometría auxiliar no poligonal.')
    g=ogr.CreateGeometryFromJson(json.dumps(raw))
    if not g or g.IsEmpty() or g.GetDimension()!=2:raise ValueError('Geometría auxiliar vacía.')
    x0,x1,y0,y1=g.GetEnvelope();a,b,c,d=bounds
    if not (-180<=x0<=x1<=180 and -90<=y0<=y1<=90) or x1<a or x0>c or y1<b or y0>d:
        raise ValueError('Geometría auxiliar fuera de la consulta o CRS inesperado.')
    g=_polygons(g if g.IsValid() else g.MakeValid());g.FlattenTo2D()
    if g.IsEmpty():raise ValueError('Geometría auxiliar sin superficie.')
    if transform is None:
        transform = osr.CoordinateTransformation(_geo(), _reference())
    if g.Transform(transform) != 0:
        raise ValueError('No se pudo proyectar la geometría auxiliar.')
    return bytes(g.ExportToWkb()).hex()


def _result(source,url,features,**kwargs):
    if sum(len(r['wkb']) for r in features)>MAX_BYTES:
        raise ValueError('Inventario auxiliar demasiado grande.')
    return dict(version=VERSION,status='ok',source=source,url=url,epsg=25830,features=features,**kwargs)


def fetch_sigpac(analysis,cancelled,timeout=22):
    """Read the declaration year per feature, independently of the query date."""
    transform = osr.CoordinateTransformation(_geo(), _reference())
    bounds=_bounds(analysis);deadline=time.monotonic()+timeout
    url=SIGPAC+'?'+urlencode({'bbox':','.join(map(str,bounds)),'limit':500,'f':'json'})
    seen=set();features=[];visited=set();matched=None
    while url:
        if url in visited or len(visited)>30:raise ValueError('Paginación SIGPAC repetida o demasiado extensa.')
        visited.add(url);page=_get(url,deadline,cancelled)
        if page.get('type')!='FeatureCollection' or not isinstance(page.get('features'),list):
            raise ValueError('Colección de cultivo declarado no válida.')
        count=page.get('numberMatched')
        if type(count) is int:
            if matched is not None and count!=matched:raise ValueError('Conteo SIGPAC cambiante.')
            matched=count
            if matched>MAX_IDS:raise ValueError('Demasiadas líneas de declaración en la consulta.')
        for f in page['features']:
            _check(cancelled);props=f.get('properties') or {};fid=f.get('id',props.get('dn_pk'))
            if not isinstance(fid,(str,int)) or fid in seen:raise ValueError('Identificador SIGPAC ausente o repetido.')
            seen.add(fid)
            if len(seen)>MAX_IDS:raise ValueError('Demasiados registros SIGPAC.')
            regime=str(props.get('parc_sistexp','')).strip().upper()
            year=props.get('exp_ano')
            if regime not in ('S','R') or type(year) is not int or not 2016<=year<=2100:continue
            # Only geometry, actual declared S/R and year; discard identifying fields.
            features.append({'code':f'{regime}:{year}','wkb':_polygon(f['geometry'],bounds,transform)})
        if 'numberReturned' in page and page['numberReturned']!=len(page['features']):
            raise ValueError('Página SIGPAC incompleta.')
        nexts=[link.get('href') for link in page.get('links',()) if link.get('rel')=='next']
        if len(nexts)>1:raise ValueError('Paginación SIGPAC ambigua.')
        if nexts:
            url=urljoin(url,nexts[0]);parsed=urlsplit(url)
            if parsed.scheme!='https' or parsed.netloc!='sigpac-hubcloud.es' or parsed.path!=urlsplit(SIGPAC).path:
                raise ValueError('Paginación SIGPAC fuera de su servicio.')
        else:url=None
    if matched is None or matched!=len(seen):
        raise ValueError('No se puede confirmar la descarga SIGPAC completa.')
    return _result(SIGPAC_SOURCE,SIGPAC,features)


def fetch_mfe(analysis,cancelled,timeout=22):
    """Query MFE copies by region, accepting only actual FCCARB and forest use."""
    bounds=_bounds(analysis);a,b,c,d=bounds;deadline=time.monotonic()+timeout
    transform = osr.CoordinateTransformation(_geo(), _reference())
    features=[];sources=[]
    for name,(u,v,x,y) in REGIONS:
        if c<u or a>x or d<v or b>y:continue
        _check(cancelled)
        url=MFE+quote(name,safe='')+'/FeatureServer/0'
        try:
            def query(**params):return _get(url+'/query?'+urlencode(params),deadline,cancelled)
            ids=query(where='1=1',geometry=','.join(map(str,bounds)),geometryType='esriGeometryEnvelope',
                      inSR=4326,spatialRel='esriSpatialRelIntersects',returnIdsOnly='true',f='json')
            field=ids.get('objectIdFieldName')
            values=ids.get('objectIds')
            if (not isinstance(field,str) or not field.isidentifier() or not isinstance(values,list)
                    or len(values)>MAX_IDS or any(type(i) is not int for i in values)
                    or len(set(values))!=len(values) or ids.get('exceededTransferLimit')):
                raise ValueError('Identificadores MFE incompletos.')
            regional=[]
            for j in range(0,len(values),80):
                want=values[j:j+80]
                page=query(objectIds=','.join(map(str,want)),outFields=field+',FCCARB,UsoMFE,ORIGEN',
                           returnGeometry='true',outSR=4326,f='geojson')
                if page.get('type')!='FeatureCollection' or page.get('exceededTransferLimit'):raise ValueError('Página MFE incompleta.')
                seen=set()
                for f in page['features']:
                    props={k.casefold():v for k,v in f['properties'].items()}
                    fid=props.get(field.casefold(),f.get('id'))
                    if fid not in want or fid in seen:raise ValueError('Registro MFE incorrecto.')
                    seen.add(fid);fcc=props.get('fccarb');use=str(props.get('usomfe','')).casefold().strip()
                    origin=str(props.get('origen','')).casefold()
                    if '25' not in origin:continue
                    if type(fcc) not in (int,float) or not math.isfinite(fcc) or not 0<=fcc<=100:continue
                    # A near-threshold or contradictory canopy is uninformative.
                    # "Ralo" does not distinguish SNCZI claras from matorral boscoso.
                    cls=('dense' if fcc>=35 and use=='arbolado' else
                         'open' if 10<=fcc<=25 and use in ('arbolado ralo','arbolado disperso') else None)
                    if cls:
                        regional.append({'code':cls,'fcc':fcc,'wkb':_polygon(f['geometry'],bounds,transform)})
                if set(want)!=seen:raise ValueError('Paginación MFE incompleta.')
            features.extend(regional)
            if regional:sources.append(url)
        except InterruptedError:raise
        except (OSError,ValueError,TypeError,KeyError,RuntimeError):
            if time.monotonic()>=deadline:break
            # Other intersecting regional services may still be available.
            continue
    return _result(MFE_SOURCE,MFE,features,services=sources)


def compatible_rules(code, regime=None, forest=None):
    """Narrow only an existing catalogue, never infer tillage or crop species."""
    from .siose_wfs import candidate_rules,tagged
    rules=candidate_rules(tagged(code))
    if regime and code in AGRICULTURAL:
        dry={
            210:('21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N'),
            231:('22210',),232:('22210',),235:('22210','21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N'),
            236:('24212','22100','22210','22300'),
            250:('24211-R','24211-N','24213','24110'),
            260:('24310-R','24310-N','24330','24400','24410','24420')}
        wet={
            210:('21210-R','21210-N','21300'),231:('22221',),232:('22223','22222','22220'),235:('22223','21210-R','21210-N'),
            236:('24222','22100','22223','22300'),
            250:('24221-R','24221-N','24223','24120'),
            260:('24320-R','24320-N','24330','24400','24410','24420')}
        allowed=(dry if regime=='S' else wet if regime=='R' else {}).get(code,())
        return [r for r in rules if r in allowed]
    if forest and code in FOREST:
        return [r for r in rules if (r.startswith(str(code)) if forest=='dense' else r.startswith('324'))]
    return rules
