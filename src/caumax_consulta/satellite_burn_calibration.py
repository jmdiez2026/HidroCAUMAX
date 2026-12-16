"""Event-blocked, equal-event weighted monotone calibration of the automatic score.

Never fit to the human-supervised result. A model carries its held-out results,
training and test counts and geographic/temporal scope. Unsupported score bins
remain NoData, and a model that fails the holdout gate cannot be applied.
"""
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import tempfile
import numpy as np

SCHEMA = 'hidrocaumax.fire-calibration.v1'
SCORE = 'sentinel2_nbr_ndvi_ndmi_mirbi_heuristic_v1'
BINS = 10
MIN_TRAIN = 3
MIN_TEST = 2
MIN_PER_BIN = 20
MIN_COVERAGE = .90

def _coordinates(bounds):
    w,s,e,n=map(float,bounds)
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError('Extensión geográfica no válida.')
    return [w,s,e,n]

def _dates(dates):
    if len(dates)!=2 or not all(date.fromisoformat(d).isoformat()==d for d in dates) or dates[0]>=dates[1]:
        raise ValueError('Fechas anterior/posterior no válidas.')
    return list(dates)

def _season(dates):
    # Post-fire scene defines the operational season, not ignition time.
    month=date.fromisoformat(dates[1]).month
    return (month%12)//3  # winter, spring, summer, autumn (Northern Hemisphere)

def _bin(score):
    return np.minimum((score*BINS).astype(np.int64),BINS-1)

def make_case(score,reference,*,event_id,source,dates,bounds,resolution):
    """Record aggregate 0/1 counts per score bin from an independent fine-grid reference."""
    event_id=' '.join(event_id.strip().casefold().split())
    source=source.strip()
    if not event_id or not source or len(event_id)>200 or len(source)>500:
        raise ValueError('Identifica inequívocamente incendio y referencia independiente.')
    if not math.isfinite(resolution) or not 0<resolution<=30:
        raise ValueError('Se requiere una malla de análisis de hasta 30 m.')
    score=np.asarray(score,dtype=np.float32); reference=np.asarray(reference,dtype=np.float32)
    if score.ndim!=2 or score.shape!=reference.shape:
        raise ValueError('Las matrices deben compartir la malla.')
    observed=np.isfinite(reference)
    if not np.isin(reference[observed],[0,1]).all():
        raise ValueError('Referencia: únicamente 0, 1 o NoData.')
    valid=observed&np.isfinite(score)
    if not valid.any() or np.any((score[valid]<0)|(score[valid]>1)):
        raise ValueError('No hay puntuación automática válida para la referencia.')
    values=reference[valid]
    if not (np.any(values==0) and np.any(values==1)):
        raise ValueError('El caso necesita zonas quemadas y no quemadas realmente evaluadas.')
    b=_bin(score[valid])
    total=np.bincount(b,minlength=BINS).tolist()
    positive=np.bincount(b[values==1],minlength=BINS).tolist()
    digest=hashlib.sha256()
    for a in (score,reference):
        digest.update(np.nan_to_num(a,nan=-9999).astype('<f4').tobytes())
    return dict(schema=SCHEMA,score_kind=SCORE,event_id=event_id,source=source,
                dates=_dates(dates),bounds=_coordinates(bounds),resolution=float(resolution),
                total=total,positive=positive,reference_cells=int(observed.sum()),digest=digest.hexdigest())

def _validate_case(case):
    if case.get('schema')!=SCHEMA or case.get('score_kind')!=SCORE:
        raise ValueError('Caso de calibración incompatible.')
    ident=case.get('event_id')
    if not isinstance(ident,str) or not ident or ident!=' '.join(ident.strip().casefold().split()) or len(ident)>200:
        raise ValueError('Identificador de incendio no válido.')
    if not isinstance(case.get('source'),str) or not case['source'].strip() or len(case['source'])>500:
        raise ValueError('Fuente independiente no identificada.')
    _dates(case['dates']); _coordinates(case['bounds'])
    res=float(case['resolution'])
    if not math.isfinite(res) or not 0<res<=30:
        raise ValueError('Resolución de caso no válida.')
    n,k=case['total'],case['positive']
    if len(n)!=BINS or len(k)!=BINS or any(type(x) is not int or x<0 for x in n+k) or any(b>a for a,b in zip(n,k)):
        raise ValueError('Conteos de calibración no válidos.')
    if not 0<sum(k)<sum(n)<=12_000_000 or not sum(n)<=case['reference_cells']<=12_000_000:
        raise ValueError('Cobertura o clases del caso no válidas.')
    if not isinstance(case.get('digest'),str) or len(case['digest'])!=64 or any(c not in '0123456789abcdef' for c in case['digest']):
        raise ValueError('Huella de matriz no válida.')
    return np.asarray(n,dtype=float),np.asarray(k,dtype=float)

def _overlap(a,b):
    w,s,e,n=a['bounds']; W,S,E,N=b['bounds']
    if not (w<E and W<e and s<N and S<n):
        return False
    # Guard against overlapping cases of the same or adjacent fire windows.
    first,last=map(date.fromisoformat,a['dates'])
    other_first,other_last=map(date.fromisoformat,b['dates'])
    return (max(first,other_first)-min(last,other_last)).days<=30

def _separate(train,test):
    cases=list(train)+list(test)
    if len(train)<MIN_TRAIN or len(test)<MIN_TEST:
        raise ValueError('Mínimo: tres incendios de ajuste y dos incendios independientes de prueba.')
    if len(cases)>200:
        raise ValueError('Máximo de 200 incendios por modelo.')
    for i,a in enumerate(cases):
        _validate_case(a)
        if _season(a['dates'])!=_season(cases[0]['dates']):
            raise ValueError('Ajusta un modelo por estación de la escena posterior; no mezcles estaciones.')
        for b in cases[:i]:
            if a['event_id']==b['event_id'] or a['digest']==b['digest'] or _overlap(a,b):
                raise ValueError('Casos duplicados o cercanos espacial/temporalmente: separa incendios completos.')
            if not math.isclose(a['resolution'],b['resolution'],rel_tol=0,abs_tol=1e-6):
                raise ValueError('Usa la misma resolución de clasificación en todos los casos.')
    return cases

def _pava(weight,positive,support):
    blocks=[]
    for i in np.flatnonzero(support):
        blocks.append(([int(i)],float(weight[i]),float(positive[i])))
        while len(blocks)>1 and blocks[-2][2]/blocks[-2][1]>blocks[-1][2]/blocks[-1][1]:
            a,b=blocks[-2:]; blocks[-2:]=[(a[0]+b[0],a[1]+b[1],a[2]+b[2])]
    result=[None]*BINS
    for ii,w,k in blocks:
        for i in ii:
            result[i]=k/w
    return result

def fit(train,test):
    """Fit on complete training events, report frozen performance on other events."""
    train,test=list(train),list(test)
    _separate(train,test)
    ns,ks=map(np.asarray,zip(*[_validate_case(c) for c in train]))
    norm=ns.sum(axis=1)[:,None]
    weight=(ns/norm).sum(axis=0); positive=(ks/norm).sum(axis=0)
    support=((ns>=MIN_PER_BIN).sum(axis=0)>=2)
    if support.sum()<2:
        raise ValueError('Faltan intervalos de puntuación con apoyo de al menos dos incendios.')
    probs=_pava(weight,positive,support)
    climatology=float(positive.sum()/weight.sum())
    supported=np.asarray([p is not None for p in probs])
    p=np.asarray([0 if x is None else x for x in probs])
    evaluations=[]
    reliability_weight=np.zeros(BINS); reliability_positive=np.zeros(BINS); reliability_events=np.zeros(BINS,dtype=int)
    for c in test:
        n,k=_validate_case(c); n0,k0=n[supported],k[supported]
        pp=p[supported]; count=n0.sum()
        coverage=float(count/n.sum())
        if count:
            reliability_weight[supported]+=n0/n.sum()
            reliability_positive[supported]+=k0/n.sum()
            reliability_events[supported]+=(n0>0)
        brier=float(np.sum(k0*(1-pp)**2+(n0-k0)*pp**2)/count) if count else None
        baseline=float(np.sum(k0*(1-climatology)**2+(n0-k0)*climatology**2)/count) if count else None
        evaluations.append(dict(event_id=c['event_id'],coverage=coverage,brier=brier,baseline=baseline,
                                evaluated=int(count),positives=int(k0.sum())))
    good=all(e['coverage']>=MIN_COVERAGE and e['brier'] is not None and
             0<e['positives']<e['evaluated'] for e in evaluations)
    mb=float(np.mean([e['brier'] for e in evaluations])) if all(e['brier'] is not None for e in evaluations) else None
    bb=float(np.mean([e['baseline'] for e in evaluations])) if all(e['baseline'] is not None for e in evaluations) else None
    accepted=bool(good and mb is not None and mb<bb)
    reliability=[dict(bin=i,estimated_probability=probs[i],
                      observed_frequency=float(reliability_positive[i]/reliability_weight[i]) if reliability_weight[i] else None,
                      holdout_events=int(reliability_events[i]),training_events=int((ns[:,i]>=MIN_PER_BIN).sum()))
                 for i in range(BINS)]
    return dict(schema=SCHEMA,score_kind=SCORE,resolution=train[0]['resolution'],bins=BINS,
                post_scene_season=('winter','spring','summer','autumn')[_season(train[0]['dates'])],
                reliability=reliability,
                probabilities=probs,training_climatology=climatology,
                training_events=train,holdout_events=test,holdout=evaluations,
                macro_brier=mb,macro_baseline_brier=bb,accepted=accepted,
                limitation='Calibración experimental; la prueba por incendios no certifica transferencia regional ni temporal.')

def apply(score,model,*,resolution,dates,bounds):
    """Only apply a self-consistent accepted model to a case outside fit/holdout."""
    rebuilt=fit(model['training_events'],model['holdout_events'])
    if rebuilt!=model or not model['accepted']:
        raise ValueError('El modelo no supera la prueba independiente o no es consistente.')
    if _season(dates)!=_season(model['training_events'][0]['dates']):
        raise ValueError('La estación de la escena posterior no coincide con la calibración.')
    if not math.isclose(resolution,model['resolution'],rel_tol=0,abs_tol=1e-6):
        raise ValueError('El modelo no corresponde a esta resolución de clasificación.')
    actual=dict(dates=_dates(dates),bounds=_coordinates(bounds))
    if any(_overlap(actual,c) for c in model['training_events']+model['holdout_events']):
        raise ValueError('Este caso coincide con ajuste o prueba; no es una predicción independiente.')
    score=np.asarray(score,dtype=np.float32)
    valid=np.isfinite(score)&(score>=0)&(score<=1)
    probs=np.asarray([np.nan if x is None else x for x in model['probabilities']],dtype=np.float32)
    output=np.full(score.shape,np.nan,np.float32)
    output[valid]=probs[_bin(score[valid])]
    return output

def read_json(path):
    with open(path,'rb') as f:
        data=f.read(4*1024*1024+1)
    if len(data)>4*1024*1024:
        raise ValueError('Archivo de calibración demasiado grande.')
    result=json.loads(data)
    if not isinstance(result,dict):
        raise ValueError('Archivo de calibración no válido.')
    return result

def save_json(path, data):
    path=Path(path)
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise
    try:
        # Never overwrite a historical case or model silently.
        if path.exists():
            raise FileExistsError('Elige un nombre de archivo nuevo.')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
