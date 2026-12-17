"""Adaptador de evidencias temáticas normalizadas; no descarga cartografía."""
from motor import resolver, REGLAS_V4

def resolver_evidencia(codigo, pendiente, evidencias=(), **kw):
    c=str(codigo); ev=list(evidencias)
    admitidas={'contexto','regimen_asociacion','laboreo'}
    fuentes=[]; valores={}
    for e in ev:
        campo=e['campo']; valor=e['valor']
        if campo not in admitidas or not e.get('fuente') or not e.get('referencia'):
            raise ValueError('Evidencia sin trazabilidad o campo no admitido')
        if not e.get('confirmada',False): continue
        fuentes.append(e)
        valores.setdefault(campo,set()).add(valor)
    for campo,vs in valores.items():
        if len(vs)!=1 or (kw.get(campo) is not None and kw[campo] not in vs):
            return dict(estado='revision',p0=None,motivo='Evidencias contradictorias: '+campo,evidencias=fuentes)
        kw[campo]=next(iter(vs))
    if 'contexto' in kw and kw['contexto'] is not None and kw['contexto'] not in REGLAS_V4.get(c,{}):
        raise ValueError('Contexto no admitido para cobertura')
    r=resolver(c,pendiente,**kw)
    r['evidencias']=fuentes
    return r
