"""Public catalogues for contextual fire evidence; no implicit training labels.

A successful catalogue query is not an acquisition or verification of imagery.
Fixed service addresses, bounded responses and no redirects.
"""
from datetime import date
import json
import re
from urllib.parse import urlencode, quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from xml.etree import ElementTree

CDSE = 'https://stac.dataspace.copernicus.eu/v1/search'
CMR = 'https://cmr.earthdata.nasa.gov/search/granules.json'
CLMS = 'https://land.copernicus.eu'
EFFIS = 'https://forest-fire.emergency.copernicus.eu'
EFFIS_WMS = 'https://maps.effis.emergency.copernicus.eu/effis'
REDIAM = 'https://www.juntadeandalucia.es/medioambiente/mapwms/REDIAM_WFS_perimetro_fuego_COR'
OPEN_DATA = 'https://datos.gob.es/apidata/catalog/dataset/title/'
EGIF = 'https://servicio.mapa.gob.es/incendios/Search/Publico'
SOURCES = ('sentinel1', 'landsat_hls', 'clms', 'effis', 'miteco_egif', 'regional')
NAMES = dict(zip(SOURCES, ('Sentinel-1 · CDSE', 'NASA HLS · CMR', 'CLMS · Burnt Area',
                          'EFFIS', 'MITECO · EGIF', 'Inventarios autonómicos')))
LINKS = dict(zip(SOURCES, ('https://browser.dataspace.copernicus.eu/',
    'https://search.earthdata.nasa.gov/search?q=HLS',
    CLMS + '/en/products/vegetation?tab=burnt_area',
    EFFIS + '/applications/data-and-services', EGIF,
    'https://datos.gob.es/es/catalogo?q=incendios+forestales')))

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def _get(url, *, json_data=True, timeout=15):
    request = Request(url, headers={'User-Agent':'HidroCAUMAX QGIS',
                                    'Accept':'application/json' if json_data else 'application/xml,text/xml'})
    with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
        payload = response.read(8 * 1024 * 1024 + 1)
    if len(payload) > 8 * 1024 * 1024:
        raise ValueError('Respuesta demasiado grande')
    return json.loads(payload) if json_data else ElementTree.fromstring(payload)

def _interval(dates, bbox):
    if len(dates) != 2 or not all(date.fromisoformat(d).isoformat() == d for d in dates) or dates[0] >= dates[1]:
        raise ValueError('Se requieren fechas anterior y posterior válidas.')
    w,s,e,n = map(float,bbox)
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError('Extensión WGS84 no válida.')
    return ','.join(map(str,(w,s,e,n))), dates[0]+'T00:00:00Z', dates[1]+'T23:59:59Z'

def _text(v, length=250):
    return str(v or '')[:length]

def _result(source, rows, note, *, limited=False, links=None, scope='catalogue'):
    return dict(source=source, name=NAMES[source], status='queried', scope=scope,
                rows=rows, limited=bool(limited), note=note, links=links or [LINKS[source]])

def _s1(bbox, start, end):
    d = _get(CDSE+'?'+urlencode(dict(collections='sentinel-1-grd',bbox=bbox,datetime=start+'/'+end,limit=50)))
    if d.get('type') != 'FeatureCollection' or not isinstance(d.get('features'),list):
        raise ValueError('Catálogo STAC no reconocido.')
    rows=[]
    for f in d['features'][:50]:
        p=f.get('properties') or {}; day=_text(p.get('datetime'),40)
        if f.get('collection') != 'sentinel-1-grd' or not start[:10]<=day[:10]<=end[:10]:
            continue
        rows.append(dict(id=_text(f.get('id')), date=day, orbit=_text(p.get('sat:relative_orbit')),
                         direction=_text(p.get('sat:orbit_state')), polarization=_text(p.get('sar:polarizations'))))
    return _result('sentinel1',rows,'Escenas radar candidatas. Comparar misma órbita, polarización y corrección radiométrica; no son etiquetas.',
                   limited=len(d['features'])>=50 or any(x.get('rel')=='next' for x in d.get('links',[])),scope='bbox_dates')

def _hls(bbox,start,end):
    rows=[]; limited=False; failures=[]
    for name in ('HLSL30','HLSS30'):
        try:
            d=_get(CMR+'?'+urlencode(dict(short_name=name,version='2.0',provider='LPCLOUD',
                        bounding_box=bbox,temporal=start+','+end,page_size=50)))
            items=d.get('feed',{}).get('entry')
            if not isinstance(items,list):
                raise ValueError('Catálogo CMR no reconocido.')
            limited |= len(items)>=50
            for f in items[:50]:
                day=_text(f.get('time_start'),40)
                if start[:10]<=day[:10]<=end[:10]:
                    rows.append(dict(id=_text(f.get('producer_granule_id') or f.get('title')),date=day,collection=name,
                                     cloud_cover=_text(f.get('cloud_cover'))))
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            # NASA alternative STAC endpoint, current collection identifiers.
            try:
                d=_get('https://cmr.earthdata.nasa.gov/stac/LPCLOUD/collections/'+name+'_2.0/items?'+
                       urlencode(dict(bbox=bbox,datetime=start+'/'+end,limit=50)))
                items=d.get('features')
                if d.get('type')!='FeatureCollection' or not isinstance(items,list):
                    raise ValueError('Catálogo HLS STAC no reconocido.')
                limited |= len(items)>=50 or any(x.get('rel')=='next' for x in d.get('links',[]))
                for f in items[:50]:
                    p=f.get('properties') or {}; day=_text(p.get('datetime'),40)
                    if f.get('collection')==name+'_2.0' and start[:10]<=day[:10]<=end[:10]:
                        rows.append(dict(id=_text(f.get('id')),date=day,collection=name,cloud_cover=_text(p.get('eo:cloud_cover'))))
            except (OSError,ValueError,TypeError,AttributeError,KeyError):
                failures.append(name)
    result=_result('landsat_hls',rows,'HLS 30 m. Descarga Earthdata y máscara Fmask necesarias; no se ha procesado la reflectancia.',
                   limited=limited,scope='bbox_dates')
    if failures:
        result['status']='unavailable' if len(failures)==2 else 'partial'
        result['note']+=' No disponible: '+', '.join(failures)+'.'
    return result

def _clms(bbox,start,end):
    products=(('monthly','2018-07-01'),('daily','2025-01-01'))
    rows=[]; links=[]; failures=[]; limited=False
    for frequency,first in products:
        if end[:10]<first:
            continue
        suffix='/en/products/vegetation/burnt-area-v4-'+frequency+'-300m'
        collection='clms_ba_global_300m_'+frequency+'_v4_cog'
        links.append(CLMS+suffix)
        # Monthly products may be timestamped at the start of their month.
        lower=max(start[:10],first)
        if frequency=='monthly':
            lower=lower[:7]+'-01'
        try:
            d=_get(CDSE+'?'+urlencode(dict(collections=collection,bbox=bbox,datetime=lower+'T00:00:00Z/'+end,limit=50)))
            items=d.get('features')
            if d.get('type')!='FeatureCollection' or not isinstance(items,list):
                raise ValueError('Catálogo CLMS STAC no reconocido.')
            limited |= len(items)>=50 or any(x.get('rel')=='next' for x in d.get('links',[]))
            for f in items[:50]:
                if f.get('collection')!=collection:
                    continue
                props=f.get('properties') or {}; day=_text(props.get('datetime') or props.get('start_datetime'),40)
                if lower<=day[:10]<=end[:10]:
                    rows.append(dict(id=_text(f.get('id')),date=day,frequency=frequency,resolution_m=300))
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            # An independently verified collection record is useful when item search fails.
            try:
                d=_get(CDSE.rsplit('/',1)[0]+'/collections/'+collection)
                if d.get('id')!=collection or not d.get('title'):
                    raise ValueError('Colección CLMS no reconocida.')
                rows.append(dict(id=collection,title=_text(d['title']),frequency=frequency,
                                 coverage='global',from_date=first,resolution_m=300))
            except (OSError,ValueError,TypeError,AttributeError,KeyError):
                pass
            failures.append(frequency)
    result=_result('clms',rows,'Productos de quemado 300 m; no equivalen a etiquetas de 20 m. Descarga y control de calidad necesarios.',
                   links=links or [LINKS['clms']],scope='bbox_dates' if not failures else 'product_temporal_coverage',
                   limited=limited)
    if failures:
        result['status']='partial' if rows else 'unavailable'
        result['note']+=' Sin inventario de escenas para: '+', '.join(failures)+'.'
    return result

def _layer_names(root, container):
    rows=[]
    for node in root.iter():
        if node.tag.rsplit('}',1)[-1]!=container:
            continue
        fields={child.tag.rsplit('}',1)[-1]:child.text or '' for child in node}
        name=fields.get('Name',''); title=fields.get('Title','')
        if name:
            rows.append(dict(id=_text(name),title=_text(title)))
    return rows

def _effis():
    root=_get(EFFIS_WMS+'?'+urlencode(dict(service='WMS',request='GetCapabilities',version='1.3.0')),json_data=False)
    if root.tag.rsplit('}',1)[-1] not in ('WMS_Capabilities','WMT_MS_Capabilities'):
        raise ValueError('Metadatos WMS EFFIS no reconocidos.')
    candidates=[r for r in _layer_names(root,'Layer') if re.search(r'burn|rda|fire.?scar',r['id']+' '+r['title'],re.I)]
    return _result('effis',candidates[:100],'Capas WMS de áreas quemadas. Descarga actual y solicitud del archivo histórico; verificar cobertura y fechas.',
                   limited=len(candidates)>100,links=[LINKS['effis'],EFFIS+'/downloads/data.request.form/effis_layer.zip',
                                                      EFFIS+'/apps/data.request.form/'])

def _portal(term):
    data=_get(OPEN_DATA+quote(term,safe='')+'?'+urlencode({'_pageSize':50}))
    items=data.get('result',{}).get('items')
    if not isinstance(items,list):
        raise ValueError('Catálogo nacional no reconocido.')
    rows=[]
    for d in items[:50]:
        title=d.get('title','')
        if isinstance(title,list):
            title=' / '.join(str(x.get('_value','') if isinstance(x,dict) else x) for x in title)
        elif isinstance(title,dict):
            title=title.get('_value','')
        raw=_text(d.get('_about'),500)
        leaf=urlsplit(raw).path.rsplit('/',1)[-1]
        if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{1,250}',leaf):
            rows.append(dict(id=leaf,title=_text(title),catalogue_url='https://datos.gob.es/es/catalogo/'+leaf))
    return rows,len(items)>=50 or bool(data.get('result',{}).get('next'))

def _egif():
    rows,limited=_portal('Estadística General de Incendios Forestales')
    rows=[r for r in rows if re.search(r'egif|estad[ií]stica.general.de.incendios',r['title']+' '+r['id'],re.I)]
    return _result('miteco_egif',rows,'Búsqueda de metadatos estadísticos. En EGIF consultar y exportar el parte XML/Excel por lugar y año; no equivale a perímetro.',
                   limited=limited,links=[EGIF,'https://www.miteco.gob.es/es/biodiversidad/temas/incendios-forestales/estadisticas-datos.html','https://datos.gob.es/es/catalogo/e05068001-estadistica-general-de-incendios-forestales'])

def _regional(bbox):
    rows,limited=_portal('incendios forestales')
    rows.sort(key=lambda r: (not bool(re.search(r'per[ií]metr|quemad|cartograf',r['title'],re.I)),r['title']))
    west,south,east,north=map(float,bbox.split(','))
    # Regional catalogue is not spatially certified; add REDIAM WFS for intersecting Andalusia.
    links=[LINKS['regional']]
    note='Candidatos del catálogo nacional; revisar región, fecha, resolución, licencia y cobertura.'
    if west<-1.5 and east>-7.6 and south<38.8 and north>35.8:
        links.append('https://www.juntadeandalucia.es/medioambiente/portal/acceso-rediam/observacion-caracterizacion-territorio/observacion/accidentes-desastres-naturales/areas-recorridas-fuego')
        try:
            root=_get(REDIAM+'?'+urlencode(dict(service='WFS',request='GetCapabilities',version='2.0.0')),json_data=False)
            if root.tag.rsplit('}',1)[-1]!='WFS_Capabilities':
                raise ValueError('Respuesta REDIAM no reconocida.')
            rows.extend(dict(r,provider='REDIAM WFS') for r in _layer_names(root,'FeatureType')[:30])
        except (OSError,ValueError,TypeError,AttributeError,ElementTree.ParseError):
            note+=' No se pudo consultar WFS REDIAM.'
    return _result('regional',rows,note,limited=limited,links=links)

def query_catalogues(dates,bounds,selected=SOURCES,cancel=lambda:False,progress=lambda n:None):
    """Query independently; expose partial failure, never interpret absence as unburned."""
    bbox,start,end=_interval(dates,bounds)
    if not selected or any(s not in SOURCES for s in selected):
        raise ValueError('Selecciona fuentes reconocidas.')
    jobs={'sentinel1':lambda:_s1(bbox,start,end),'landsat_hls':lambda:_hls(bbox,start,end),
          'clms':lambda:_clms(bbox,start,end),'effis':_effis,'miteco_egif':_egif,
          'regional':lambda:_regional(bbox)}
    out=[]
    for i,source in enumerate(selected):
        if cancel():
            raise InterruptedError()
        try:
            out.append(jobs[source]())
        except (OSError,ValueError,TypeError,AttributeError,KeyError,ElementTree.ParseError):
            out.append(dict(source=source,name=NAMES[source],status='unavailable',scope='none',
                            rows=[],limited=False,note='No se pudo consultar el catálogo. No implica ausencia de incendios.',
                            links=[LINKS[source]]))
        progress(round(100*(i+1)/len(selected)))
    if cancel():
        raise InterruptedError()
    return out
