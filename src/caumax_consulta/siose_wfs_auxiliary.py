"""Conservative, optional CLC2018 evidence for generalised CODIIGE codes.

CLC2018 is coarser and not a truth layer. It can narrow compatible SNCZI
families, never replace WFS polygons, infer unknown subtypes, or approve
greenhouses/burned land. All raw ancillary geometry travels with the WFS cache.
"""
from collections import defaultdict
import json
import math
import re
import time
import numpy as np
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from osgeo import ogr, osr
from .basin_hydrology import _basin, _check
from .clc2000 import _polygons

URL = 'https://serviciosgis2.ign.es/servicios/rest/services/SIOSE/CLC_2018/FeatureServer/0'
SOURCE = 'IGN · CLC2018 (1:100.000) · CC BY 4.0'
THRESHOLD = .98
MAX_IDS = 1600
MAX_BYTES = 48 * 1024**2
VERSION = 1


def _reference():
    s = osr.SpatialReference()
    s.ImportFromEPSG(25830)
    s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return s


def _request(parameters, deadline, cancelled):
    _check(cancelled)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('Tiempo de consulta CLC2018 agotado.')
    req = Request(URL + '/query?' + urlencode(parameters),
                  headers={'User-Agent':'HidroCAUMAX QGIS','Accept':'application/json, application/geo+json'})
    with urlopen(req, timeout=min(8, remaining)) as resp:
        body = bytearray()
        while True:
            _check(cancelled)
            chunk = resp.read(128 * 1024)
            if not chunk:
                break
            body.extend(chunk)
            if len(body) > MAX_BYTES or time.monotonic() > deadline:
                raise TimeoutError('Consulta CLC2018 demasiado grande o lenta.')
    document = json.loads(body)
    if not isinstance(document, dict) or document.get('error'):
        raise ValueError('Respuesta CLC2018 no válida.')
    return document


def fetch(analysis, cancelled, timeout=25):
    """Fetch complete official features for the WFS study envelope.

    The caller records failures without silently treating missing evidence
    as zero irrigation, no forest, or a confirmed equivalence.
    """
    deadline = time.monotonic() + timeout
    geom, crs, _ = _basin(analysis)
    geom.Transform(osr.CoordinateTransformation(crs, _reference()))
    x0,x1,y0,y1 = geom.GetEnvelope()
    ids = _request(dict(where='1=1',geometry=','.join(map(str,(x0,y0,x1,y1))),
                        geometryType='esriGeometryEnvelope',inSR=25830,
                        spatialRel='esriSpatialRelIntersects',returnIdsOnly='true',f='json'),deadline,cancelled)
    field = ids.get('objectIdFieldName')
    values = ids.get('objectIds')
    if (ids.get('exceededTransferLimit') or not isinstance(field,str) or not field.isidentifier()
            or not isinstance(values,list) or len(values)>MAX_IDS or
            any(type(v) is not int for v in values) or len(set(values))!=len(values)):
        raise ValueError('Identificadores CLC2018 incompletos o no válidos.')
    from .clc2000_source import CLC_LEGEND
    output = {}
    total = 0
    for start in range(0,len(values),80):
        wanted = values[start:start+80]
        page = _request(dict(objectIds=','.join(map(str,wanted)),outFields=field+',CORINE_CODE',
                             returnGeometry='true',outSR=4326,f='geojson'),deadline,cancelled)
        if page.get('type')!='FeatureCollection' or page.get('exceededTransferLimit'):
            raise ValueError('Colección CLC2018 incompleta.')
        # Standard GeoJSON is lon/lat (CRS84). Avoid dependence on
        # an optional ArcGIS nonstandard projected CRS member.
        srs=(page.get('crs') or {}).get('properties',{}).get('name')
        if srs and srs not in ('EPSG:4326','urn:ogc:def:crs:EPSG::4326','urn:ogc:def:crs:EPSG:6.9:4326','urn:ogc:def:crs:OGC:1.3:CRS84'):
            raise ValueError('Sistema de coordenadas CLC2018 inesperado.')
        geo=osr.SpatialReference();geo.ImportFromEPSG(4326);geo.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        op=osr.CoordinateTransformation(geo,_reference())
        seen=set()
        for feature in page.get('features',()):
            _check(cancelled)
            props={k.casefold():v for k,v in feature['properties'].items()}
            fid=props.get(field.casefold(),feature.get('id'))
            code=str(props.get('corine_code','')).strip()
            if type(fid) is not int or fid in output or fid not in wanted or code not in CLC_LEGEND:
                raise ValueError('Registro CLC2018 no válido.')
            shape=ogr.CreateGeometryFromJson(json.dumps(feature['geometry']))
            if not shape or shape.IsEmpty() or shape.GetDimension()!=2:
                raise ValueError('Geometría CLC2018 no válida.')
            shape=_polygons(shape if shape.IsValid() else shape.MakeValid());shape.FlattenTo2D()
            if shape.IsEmpty():
                raise ValueError('Geometría CLC2018 sin superficie.')
            left,right,bottom,top=shape.GetEnvelope()
            if not (-180<=left<=right<=180 and -90<=bottom<=top<=90):
                raise ValueError('Coordenadas CLC2018 inesperadas.')
            shape.Transform(op)
            left,right,bottom,top=shape.GetEnvelope()
            if min(right,x1)<max(left,x0) or min(top,y1)<max(bottom,y0):
                raise ValueError('Geometría CLC2018 fuera de la consulta.')
            value=bytes(shape.ExportToWkb()).hex();total+=len(value)
            if total>MAX_BYTES:
                raise ValueError('Inventario auxiliar CLC2018 demasiado grande.')
            output[fid]={'code':code,'wkb':value};seen.add(fid)
        if seen!=set(wanted):
            raise ValueError('Paginación CLC2018 incompleta.')
    return {'version':VERSION,'source':SOURCE,'url':URL,'year':2018,'epsg':25830,
            'status':'ok','features':list(output.values())}


def homogeneous_votes(auxiliary, inventories, analysis, eligible, cancelled=lambda:False):
    """Same CLC family over >=98% of a CODIIGE signature's inventory area.

    Only *pure* WFS polygons may contribute to this evidence. Mixed-polygons
    coverage still enters the denominator; we do not project the coarse CLC
    class onto individual WFS mosaic components.
    """
    from .siose_wfs import is_wfs_code, profile_status
    if not isinstance(auxiliary,dict) or auxiliary.get('status')!='ok' or auxiliary.get('version')!=VERSION or auxiliary.get('epsg')!=25830:
        return {}
    # The same code may occur in thousands of parcels. Check its profile once,
    # and avoid projecting a complete SIGPAC or MFE response for an empty class.
    inventories = tuple(inv for inv in inventories if inv)
    areas=defaultdict(float)
    provisional = {}
    for inv in inventories:
        for key,area in inv[2].items():
            _check(cancelled)
            code = key[0]
            if not is_wfs_code(code) or not eligible(key):
                continue
            if code not in provisional:
                provisional[code] = profile_status(code) == 'provisional'
            if provisional[code]:
                areas[key] += area
    if not areas:
        return {}
    _,crs,_=_basin(analysis)
    op=osr.CoordinateTransformation(_reference(),crs)
    auxiliaries=[]
    for entry in auxiliary.get('features',()):
        _check(cancelled)
        shape=ogr.CreateGeometryFromWkb(bytes.fromhex(entry['wkb']))
        if not shape or shape.IsEmpty() or shape.GetDimension()!=2 or not shape.IsValid():
            return {}
        if shape.Transform(op) != 0 or shape.IsEmpty() or not shape.IsValid():
            return {}
        auxiliaries.append((shape.GetEnvelope(),entry['code'],shape))
    if not auxiliaries:
        return {}
    # Vectorise only the envelope filter. Keep exact OGR intersections and
    # their original order, including all competing overlaps.
    use_envelopes = len(auxiliaries) >= 128
    if use_envelopes:
        left, right, bottom, top = np.asarray([a[0] for a in auxiliaries], dtype=float).T.copy()
    votes=defaultdict(lambda:defaultdict(float))
    conflicts=set()
    for inv in inventories:
        for pid,(wkb,area) in inv[0].items():
            _check(cancelled)
            parts=inv[1][pid]
            if len(parts)!=1 or not math.isclose(parts[0][1],1,abs_tol=1e-8):
                continue
            key=parts[0][0]
            if key not in areas or key in conflicts: continue
            polygon=ogr.CreateGeometryFromWkb(wkb)
            x0,x1,y0,y1=polygon.GetEnvelope()
            intersections=[]
            candidates = auxiliaries
            if use_envelopes:
                matches = np.flatnonzero((right>x0) & (left<x1) & (top>y0) & (bottom<y1))
                candidates = (auxiliaries[j] for j in matches)
            for (a0,a1,b0,b1),code,geom in candidates:
                if a1<=x0 or a0>=x1 or b1<=y0 or b0>=y1: continue
                part=polygon.Intersection(geom)
                if part is None: return {}
                if part.IsEmpty() or part.GetDimension()!=2 or part.GetArea()<=0: continue
                _check(cancelled)
                box = part.GetEnvelope()
                for _,prev,(px0,px1,py0,py1) in intersections:
                    if px1<=box[0] or px0>=box[1] or py1<=box[2] or py0>=box[3]:
                        continue
                    overlap=part.Intersection(prev)
                    if overlap is None or (not overlap.IsEmpty() and overlap.GetDimension()==2 and overlap.GetArea()>max(.01,area*1e-8)):
                        # Reject overlaps for this signature rather than double-count.
                        conflicts.add(key)
                        break
                if key in conflicts:
                    break
                intersections.append((code,part,box))
            for code,part,_ in intersections: votes[key][code]+=part.GetArea()
    result={}
    for key,area in areas.items():
        if area<=0 or key in conflicts or not votes[key]: continue
        code,covered=max(votes[key].items(),key=lambda x:x[1])
        support=covered/area
        if not THRESHOLD<=support<=1.00001: continue
        result[key]={'code':code,'fraction':min(support,1.)}
    return result


def evidence(auxiliary, inventories, analysis, cancelled=lambda:False, *, sigpac=None, mfe=None):
    from .siose_wfs import candidate_rules, OFFSET
    from .siose_ar import RULES
    from .siose_wfs_attributes import AGRICULTURAL,FOREST,compatible_rules
    clc=homogeneous_votes(auxiliary,inventories,analysis,lambda k:True,cancelled)
    irrigation=homogeneous_votes(sigpac,inventories,analysis,lambda k:k[0]-OFFSET in AGRICULTURAL,cancelled)
    forest=homogeneous_votes(mfe,inventories,analysis,lambda k:k[0]-OFFSET in FOREST,cancelled)
    result={}
    for key in set(clc)|set(irrigation)|set(forest):
        code=key[0]-OFFSET
        original=candidate_rules(key[0]);sets=[];labels=[]
        if key in clc:
            family=clc[key]['code']
            options=[k for k in original if RULES[k].code[:3]==family]
            if not options:
                # A contextual class incompatible with SIOSE is not used to
                # change its meaning. Keep explicit conflict for review.
                result[key]={'conflict':True,'detail':f'CLC2018 {family} incompatible con CODIIGE {code}'}
                continue
            sets.append(set(options));labels.append(f'CLC2018 {family}, {clc[key]["fraction"]:.1%}')
        if key in irrigation:
            declaration = re.fullmatch(r'([SR]):([0-9]{4})', str(irrigation[key]['code']))
            if not declaration or not 2016 <= int(declaration[2]) <= 2100:
                result[key] = dict(conflict=True, detail='Campaña o régimen SIGPAC no válido')
                continue
            regime,year=declaration.groups()
            sets.append(set(compatible_rules(code,regime=regime)))
            labels.append(f'SIGPAC {year} {("secano" if regime=="S" else "regadío")} declarado, {irrigation[key]["fraction"]:.1%}')
        if key in forest:
            density=forest[key]['code']
            sets.append(set(compatible_rules(code,forest=density)))
            labels.append(f'MFE FCC arbórea {("≥35%" if density=="dense" else "10–25%")}, {forest[key]["fraction"]:.1%}')
        allowed=set(original)
        for group in sets: allowed&=group
        if not allowed:
            result[key]={'conflict':True,'detail':'Indicios incompatibles: '+' · '.join(labels)}
        else:
            result[key]={'detail':' · '.join(labels),'candidate_rules':[k for k in original if k in allowed],
                         'temporal_difference':key in irrigation or key in forest}
    return result


def declaration_guidance(info):
    """Read the existing evidence signature without changing saved approval keys."""
    detail = (info or {}).get('detail', '')
    if 'SIGPAC ' not in detail:
        return ''
    same = 'SIGPAC 2017 ' in detail
    when = 'La campaña coincide con SIOSE AR 2017.' if same else 'Compruebe la campaña respecto a SIOSE AR 2017.'
    return when + ' La declaración S/R no acredita el riego efectivo ni determina el laboreo R/N.'


def recommend(code, info):
    """Choose amongst compatible candidates and explicitly label residual ambiguity."""
    from .siose_wfs import candidate_rules, default_rule, profile_status, choice_reason, CONTEXT_ONLY, tagged
    from .siose_ar import RULES
    default=default_rule(code)
    if not default: return None,''
    if code in CONTEXT_ONLY:
        # Keep the original context signature for portable, supervised choices.
        detail=(info or {}).get('detail')
        context=f' Indicio para revisión: {detail}.' if detail else ''
        if code in (tagged(111),tagged(112),tagged(113)):
            issue='Grado de sellado del recinto sin verificar'
        elif code in (tagged(121),tagged(122)):
            issue='Tipo de instalación sin verificar'
        elif code in (tagged(123),tagged(130),tagged(140),tagged(171),tagged(172)):
            issue='Actividad y superficies del recinto sin verificar'
        elif code == tagged(150):
            issue='Huerta y asentamiento sin desglose interno'
        elif code in (tagged(161),tagged(163)):
            issue='Tipo de infraestructura y superficie de rodadura sin verificar'
        elif code in (tagged(231),tagged(232),tagged(235)):
            issue='Régimen hídrico sin verificar'
        elif code in (tagged(311),tagged(312),tagged(313)):
            issue='Estructura y fase de turno forestal sin verificar'
        elif code in (tagged(320),tagged(330)):
            issue='Formación, bioclima y cubierta vegetal sin verificar'
        elif code in (tagged(352),tagged(354)):
            issue='Sustrato y geomorfología sin verificar'
        elif code == tagged(411):
            issue='Estructura del humedal sin verificar'
        elif code in (tagged(236),tagged(250)):
            issue='Combinación de cultivos sin desglose interno'
        else:
            issue='Mosaico sin desglose interno'
        return default, (f'Provisional WFS · {issue}. Hipótesis {default}. '
                         f'{CONTEXT_ONLY[code]}{context}')
    if not info or profile_status(code)!='provisional':
        return default,choice_reason(code,default)
    if info.get('conflict'):
        return default, 'Provisional WFS · '+info['detail']+'; no se cambia automáticamente la propuesta.'
    declaration = declaration_guidance(info)
    if code == tagged(210) and declaration and 'CLC2018 ' not in info['detail']:
        # A declaration by itself cannot change the historical herbaceous
        # default to irrigated agriculture, even for the same campaign.
        return default, ('Provisional WFS · ' + info['detail'] + '. ' + declaration +
                         ' Se conserva la hipótesis inicial. Revise el cultivo en Ajustar uso.')
    choices=[k for k in info['candidate_rules'] if k in candidate_rules(code)]
    if not choices: return default,choice_reason(code,default)
    selected=default if default in choices else choices[0]
    profiles={(RULES[k].flat.values,RULES[k].steep.values) for k in choices}
    prefix='Auxiliar WFS' if len(profiles)==1 and not info.get('temporal_difference') else 'Provisional WFS'
    text=(f'{prefix} · {info["detail"]}; {len(choices)} alternativas compatibles, {len(profiles)} perfiles P₀. '
          'Evidencia auxiliar, no comprobación independiente del uso exacto.')
    if declaration:
        text += ' ' + declaration
    elif info.get('temporal_difference'):
        text+=' Fuente de otra fecha: confirmar persistencia del uso respecto a SIOSE AR 2017.'
    if len(profiles)>1: text+=' Revisar atributos y laboreo.'
    return selected,text


def context_info(key):
    """The optional fifth element is an internal, persistable evidence signature."""
    if len(key)<5 or not key[4]:return None
    try:
        info=json.loads(key[4])
        if not isinstance(info,dict) or not ('candidate_rules' in info or info.get('conflict')):
            return None
        # These overlaps can be meaningful, but have no direct row among
        # the candidates. Retain the stored signature for saved decisions.
        if info.get('conflict'):
            from .siose_wfs import tagged
            if key[0]==tagged(121) and info.get('detail')=='CLC2018 512 incompatible con CODIIGE 121':
                info['detail']='CLC2018 512 sin fila directa. Verificar el agua de la piscifactoría por separado.'
            if key[0]==tagged(122) and info.get('detail')=='CLC2018 324 incompatible con CODIIGE 122':
                info['detail']='CLC2018 324 sin fila directa. Comprobar vivero forestal o vegetación anexa.'
        return info
    except (ValueError,TypeError):
        return None


def refine_inventory(inventory, document, analysis, cancelled=lambda:False):
    """Refine each homogeneous SIOSE polygon, preserving its original geometry.

    Different polygons of one CODIIGE code can receive different supported
    subtypes. Mosaics without a geometry for each component are not refined.
    Equal contextual signatures are grouped, never overwritten globally.
    """
    from .siose_wfs import is_wfs_code,profile_status
    if not any((document.get(k) or {}).get('status')=='ok'
               for k in ('auxiliary_clc2018','auxiliary_sigpac','auxiliary_mfe')):
        return inventory
    shapes,values,_,area=inventory
    probe_values={};probe_areas={}
    for pid,parts in values.items():
        key=parts[0][0]
        if len(parts)==1 and math.isclose(parts[0][1],1.,abs_tol=1e-8) and is_wfs_code(key[0]) and profile_status(key[0])=='provisional':
            # Distinct key for an individual polygon, only during evidence enumeration.
            probe=(key[0],(),(),None,str(pid))
            probe_values[pid]=[(probe,1.)];probe_areas[probe]=shapes[pid][1]
    if not probe_values: return inventory
    probe_shapes={pid:shapes[pid] for pid in probe_values}
    found=evidence(document.get('auxiliary_clc2018'),((probe_shapes,probe_values,probe_areas,area),),analysis,cancelled,
                   sigpac=document.get('auxiliary_sigpac'),mfe=document.get('auxiliary_mfe'))
    output_values={};output_areas=defaultdict(float)
    for pid,parts in values.items():
        _check(cancelled)
        if pid in probe_values:
            probe=probe_values[pid][0][0]
            info=found.get(probe)
            if info:
                # Quantitative support was checked on this actual polygon.
                # Round to whole percentages to avoid hundreds of cosmetic
                # variants; the exact candidate set remains part of the key.
                info=dict(info)
                info['detail']=re.sub(r'\b(\d{2,3}\.\d)%',lambda m:str(int(float(m[1])))+'% o más',info['detail'])
                signature=json.dumps(info,ensure_ascii=False,sort_keys=True,separators=(',',':'))
                parts=[((probe[0],(),(),None,signature),1.)]
        output_values[pid]=parts
        for key,fraction in parts:output_areas[key]+=shapes[pid][1]*fraction
    return shapes,output_values,output_areas,area
