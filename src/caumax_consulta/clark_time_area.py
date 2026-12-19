"""Presentation-only time–area grouping, independent of the simulation step."""
import math
import numpy as np


def hec_fraction(x):
    x=np.clip(np.asarray(x,dtype=float),0.,1.)
    return np.where(x<=.5,math.sqrt(2)*x**1.5,1-math.sqrt(2)*(1-x)**1.5)


def group_area(result, amplitude_minutes):
    """Intervals (a,b], first includes zero as in the isochrone raster; exact theoretical CDF or actual D8 cells."""
    tc=float(result['tc_h'])*3600
    width=max(1.,float(amplitude_minutes)*60)
    n=max(1,math.ceil(tc/width-1e-10))
    if n>30000:raise ValueError('Aumente la amplitud de las clases.')
    edges=np.minimum(np.arange(n+1,dtype=float)*width,tc)
    edges[-1]=tc
    out={}
    for method in result['methods']:
        if method=='clark':
            out[method]=np.diff(hec_fraction(edges/tc))
        else:
            travel=result['travel_seconds']
            if travel is None:raise ValueError('Faltan tiempos de viaje D8.')
            classes=np.searchsorted(edges[1:],np.clip(travel,0.,tc),side='left')
            counts=np.bincount(classes,minlength=n).astype(float)
            # Original D8 grid uses uniform cells of equal area.
            out[method]=counts/counts.sum()
    return edges/3600.,out
