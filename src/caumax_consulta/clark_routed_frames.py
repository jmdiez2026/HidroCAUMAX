"""Distributed ModClark frames on the same cells and time step as solve().

A cell's routed value is its contribution at the basin outlet, attributed to
its source location. It is not a map of hydraulic discharge along channels.
No cells-by-timesteps cube is retained.
"""
import math
import numpy as np
from .clark_engine import excess, _delay_weights, ki_coefficients

ROUTED_VARIABLES = (
    ('ModClark · Caudal aportado al cierre (m³/s por celda)', 'routed_q'),
    ('ModClark · Escorrentía enrutada incremental (mm)', 'routed_inc'),
    ('ModClark · Escorrentía enrutada acumulada (mm)', 'routed_cum'),
    ('ModClark · Volumen aportado acumulado (m³ por celda)', 'routed_volume'),
    ('ModClark · Escorrentía trasladada incremental (mm)', 'translated_inc'),
    ('ModClark · Escorrentía trasladada acumulada (mm)', 'translated_cum'),
    ('ModClark · Almacenamiento en K (m³ por celda)', 'routed_storage'),
)
UNITS = {'routed_q':'m³/s por celda', 'routed_volume':'m³ por celda',
         'routed_storage':'m³ por celda'}


class ModClarkFrames:
    """Cellwise fractional D8 translation followed by the same linear K.

    Reservoir endpoint state is expressed as interval-equivalent depth (mm).
    Ordinary playback carries the endpoint forward. Seeking reconstructs the
    endpoint with the exact geometric impulse response, in bounded chunks.
    """
    def __init__(self, result, grid, method='modclark_ki'):
        if method!='modclark_ki':raise ValueError('ModClark requiere el método distribuido Kᵢ.')
        self.distributed=True
        if grid is None or grid.po is None:
            raise ValueError('Falta el ráster P₀ distribuido.')
        self.mask = np.asarray(grid.mask, dtype=bool)
        self.po = np.asarray(grid.po[self.mask], dtype=float)
        self.area = float(grid.cell_area)
        self.dt = float(result['event'].step_seconds)
        self.r = float(result['r_h'])*3600
        self.rain = np.asarray(result['rain'], dtype=float)
        self.cum = np.r_[0., np.cumsum(self.rain)]
        self.wet = np.flatnonzero(self.rain > 0)
        # Reuse the travel times which actually generated this hydrograph.
        travel = np.asarray(result['travel_seconds'], dtype=float)
        if (travel.shape != self.po.shape or not self.po.size
                or not math.isclose(self.area*self.po.size, result['area_m2'], rel_tol=1e-8, abs_tol=.01)
                or not np.isfinite(self.po).all() or (self.po < 0).any()
                or not np.isfinite(travel).all() or (travel < 0).any()
                or self.dt <= 0 or self.r <= 0 or (not self.distributed and self.dt > 2*self.r)):
            raise ValueError('La malla de animación no coincide con el cálculo distribuido.')
        self.k, self.f = _delay_weights(travel, self.dt)
        if self.distributed:
            self.r=travel*(result['r_h']/result['tc_h'])
            self.ca,self.retained=ki_coefficients(self.r,self.dt)
        else:
            self.ca=self.dt/(self.r+.5*self.dt)
        self.decay=1-self.ca
        if not self.distributed:self.powers=np.power(self.decay,np.arange(len(self.rain)+1))
        self.index = -1
        self.end = np.zeros_like(self.po)
        self.previous = None
        self.peak = result['methods'][method]['peak_m3s']
        # A fixed legend across the episode: translation/reservoir are positive
        # unit-mass filters, so these bounds cannot clip real cell contributions.
        e = excess(self.cum, float(self.po.min()))
        self.max_inc = float(np.diff(e).max())
        self.max_cum = float(e[-1])

    def _excess_at(self, index, po):
        return excess(self.cum[np.clip(index, 0, len(self.rain))], po)

    def _translated(self, index, s):
        j = index-self.k[s]
        po = self.po[s]
        f = self.f[s]
        e1 = self._excess_at(j+1, po)
        e0 = self._excess_at(j, po)
        eprev = self._excess_at(j-1, po)
        arrival = (1-f)*np.maximum(0., e1-e0)+f*np.maximum(0., e0-eprev)
        return arrival, (1-f)*e1+f*e0

    def _seek_previous(self, index):
        """Endpoint at index-1, computed from prior nonzero rainfall only."""
        out = np.zeros_like(self.po)
        wet = self.wet[self.wet < index]
        for lo in range(0, self.po.size, 131072):
            s = slice(lo, lo+131072)
            po, k, f = self.po[s], self.k[s], self.f[s]
            value = out[s]
            for j in wet:
                lag = index-1-j-k
                if lag.max() < 0:
                    continue
                delta = np.maximum(0., excess(self.cum[j+1],po)-excess(self.cum[j],po))
                if self.distributed:
                    a=np.where(lag>=0,self.decay[s]**np.maximum(lag,0),0.)
                    b=np.where(lag>=1,self.decay[s]**np.maximum(lag-1,0),0.)
                    value+=self.ca[s]*delta*((1-f)*a+f*b)
                else:
                    a = np.where(lag>=0, self.powers[np.maximum(lag,0)], 0.)
                    b = np.where(lag>=1, self.powers[np.maximum(lag-1,0)], 0.)
                    value += self.ca*delta*((1-f)*a+f*b)
        return out

    def _advance(self, index):
        if not 0 <= index < len(self.rain):
            raise IndexError('Intervalo de animación fuera del episodio.')
        if index == self.index:
            return
        gap = index-self.index
        # Small forward strides use the same recurrence as reservoir().
        if 0 < gap <= max(1,min(32,int(np.searchsorted(self.wet,index))+1)):
            for i in range(self.index+1,index+1):
                prev = self.end
                end = np.empty_like(prev)
                for lo in range(0,self.po.size,131072):
                    s = slice(lo,lo+131072)
                    arr,_ = self._translated(i,s)
                    end[s] = prev[s]+self.ca[s]*(arr-prev[s]) if self.distributed else self.ca*arr+self.decay*prev[s]
                self.previous,self.end = prev,end
        else:
            self.previous = self._seek_previous(index)
            self.end = np.empty_like(self.previous)
            for lo in range(0,self.po.size,131072):
                s = slice(lo,lo+131072)
                arr,_ = self._translated(index,s)
                self.end[s] = self.previous[s]+self.ca[s]*(arr-self.previous[s]) if self.distributed else self.ca*arr+self.decay*self.previous[s]
        self.index = index

    def values(self, index, variable):
        """Valid cells in grid order, double precision for mass checks."""
        self._advance(index)
        if variable == 'routed_storage':
            return self.end*(self.r/self.dt*self.area/1000)
        if variable in ('routed_q','routed_inc'):
            if self.distributed:
                arr,_=self._translated(index,slice(None))
                depth=(1-self.retained)*arr+self.retained*self.previous
            else:depth = .5*(self.previous+self.end)
            return depth*(self.area/1000/self.dt) if variable == 'routed_q' else depth
        if variable not in ('translated_inc','translated_cum','routed_cum','routed_volume'):
            raise ValueError('Variable de ModClark desconocida.')
        values = np.empty_like(self.po)
        for lo in range(0,self.po.size,131072):
            s = slice(lo,lo+131072)
            arr,cumulative = self._translated(index,s)
            if variable == 'translated_inc':
                values[s] = arr
            elif variable == 'translated_cum':
                values[s] = cumulative
            else:
                values[s] = np.maximum(0., cumulative-(self.r[s] if self.distributed else self.r)/self.dt*self.end[s])
        return values*(self.area/1000) if variable == 'routed_volume' else values

    def frame(self, index, variable, nodata):
        data = np.full(self.mask.shape, nodata, dtype=np.float32)
        data[self.mask] = self.values(index, variable)
        return data

    def legend_max(self, variable):
        if variable == 'routed_q':
            return max(1e-12,min(self.peak,self.max_inc*self.area/1000/self.dt))
        if variable in ('routed_volume','routed_storage'):
            return max(1e-12,self.max_cum*self.area/1000)
        return max(1e-12,self.max_cum if variable.endswith('_cum') else self.max_inc)
