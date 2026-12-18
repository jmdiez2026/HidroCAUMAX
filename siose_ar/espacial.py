"""Cruce espacial de evidencias normalizadas, sin inferir códigos de fuentes brutas."""
import geopandas as gpd
from shapely import make_valid
from evidencia import resolver_evidencia
from motor import AGRICOLAS, PREFERENTES_V6, REGLAS_V4

OBJETIVO=AGRICOLAS|set(PREFERENTES_V6)|{'122','144','400','999'}

def resolver_poligono(geometria, codigo, pendiente, grupo, capas, crs, subsidiaria=False, **kw):
    """capas: GeoDataFrames con campo, valor, fuente, referencia, confirmada.
    CRS de entrada proyectado en metros; geometría de una cobertura localizada.
    Devuelve media solo si toda la superficie tiene P0; no extrapola huecos.
    """
    from pyproj import CRS
    sistema=CRS.from_user_input(crs)
    if not sistema.is_projected or any(abs(a.unit_conversion_factor-1)>1e-9 for a in sistema.axis_info):
        raise ValueError('Se requiere CRS proyectado en metros')
    if grupo not in 'ABCD' or len(grupo)!=1: raise ValueError('Grupo inválido')
    geom=make_valid(geometria)
    if geom.area<=0: raise ValueError('Área nula')
    piezas=[(geom,[])]
    for capa in capas:
        if capa.crs is None: raise ValueError('Capa sin CRS')
        campos={'campo','valor','fuente','referencia','confirmada'}
        if not campos<=set(capa.columns): raise ValueError('Faltan campos de evidencia')
        capa=capa.to_crs(sistema)
        for _,fila in capa.iloc[capa.sindex.query(geom,predicate='intersects')].iterrows():
            if fila.confirmada != True: continue
            if fila.campo=='contexto' and fila.valor not in REGLAS_V4.get(str(codigo),{}): continue
            if fila.campo=='regimen_asociacion' and str(codigo) not in AGRICOLAS: continue
            ev={k:fila[k] for k in campos}; ev['confirmada']=True
            corte=make_valid(fila.geometry); nuevas=[]
            for g,es in piezas:
                dentro=g.intersection(corte); fuera=g.difference(corte)
                if dentro.area>0: nuevas.append((dentro,es+[ev]))
                if fuera.area>0: nuevas.append((fuera,es))
            piezas=nuevas
    resultados=[]; total=geom.area; suma=0; conocida=0; subsidiada=0; evidenciada=0
    for g,es in piezas:
        r=resolver_evidencia(codigo,pendiente,es,subsidiaria=subsidiaria,**kw)
        p=r.get('p0'); area=g.area
        if p is not None:
            conocida+=area; suma+=area*p['ABCD'.index(grupo)]
            if r['estado']=='subsidiaria': subsidiada+=area
            elif es: evidenciada+=area
        resultados.append(dict(area_m2=area,resultado=r))
    if abs(sum(x['area_m2'] for x in resultados)-total)>max(1e-7,total*1e-9): raise RuntimeError('No se conserva superficie')
    return dict(p0=suma/total if abs(conocida-total)<=max(1e-7,total*1e-9) else None,fraccion_conocida=conocida/total,fraccion_subsidiaria=subsidiada/total,fraccion_con_evidencia=evidenciada/total,piezas=resultados)
