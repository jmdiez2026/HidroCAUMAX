"""Event losses and Clark/ModClark direct runoff. No QGIS or file side effects.

HEC-HMS Technical Reference Manual, Clark/ModClark Unit Hydrograph and
SCS Curve Number Loss Model. Time steps represent interval-average flow.
P0 is the SCS initial abstraction, with S=5*P0 (Ia/S=0.2).
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
import math
import re
import numpy as np

MAX_STEPS = 30000
MAX_WORK = 250_000_000


def _positive(value, label, zero=False):
    value = float(value)
    if not math.isfinite(value) or value < 0 or (not zero and value == 0):
        raise ValueError(f'{label}: valor no válido.')
    return value


def _check(cancelled):
    if cancelled():
        raise InterruptedError('Simulación cancelada.')


def excess(total, p0):
    """Cumulative direct runoff (mm), finite for dry/impervious surfaces."""
    t = np.asarray(total, dtype=float)
    p = np.asarray(p0, dtype=float)
    if not np.isfinite(t).all() or not np.isfinite(p).all() or (t < 0).any() or (p < 0).any():
        raise ValueError('Precipitación y P₀ deben ser finitos y no negativos.')
    difference = np.maximum(0., t-p)
    denominator = t+4*p
    return np.divide(difference*difference, denominator,
                     out=np.zeros(np.broadcast_shapes(t.shape, p.shape)), where=denominator>0)


def equivalent_cn(p0):
    p = np.asarray(p0, dtype=float)
    if not np.isfinite(p).all() or (p < 0).any():
        raise ValueError('P₀ no válido.')
    return 5080/(p+50.8)


def increments(rain, p0):
    rain = np.asarray(rain, dtype=float)
    if rain.ndim != 1 or not np.isfinite(rain).all() or (rain < 0).any():
        raise ValueError('Pluviograma no válido.')
    cumulative = excess(np.cumsum(rain), p0)
    return np.maximum(0., np.diff(cumulative, prepend=0.))


@dataclass(frozen=True)
class Event:
    start: datetime
    end: datetime
    step_seconds: float
    # Ends of input rainfall intervals in seconds since start, and depths.
    rain_ends: tuple
    rain_mm: tuple

    def compute_rain(self):
        if self.start.tzinfo is not None or self.end.tzinfo is not None:
            raise ValueError('Utilice fechas del episodio en una única hora local fija.')
        step = _positive(self.step_seconds, 'Intervalo de cómputo')
        duration = (self.end-self.start).total_seconds()
        n = round(duration/step)
        if not 1 <= n <= MAX_STEPS or not math.isclose(n*step, duration, abs_tol=.001, rel_tol=0.):
            raise ValueError(f'La duración de cálculo debe contener entre 1 y {MAX_STEPS} intervalos completos.')
        ends = np.asarray(self.rain_ends, dtype=float)
        depths = np.asarray(self.rain_mm, dtype=float)
        if (ends.ndim != 1 or not 1 <= len(ends) <= MAX_STEPS or ends.shape != depths.shape
                or not np.isfinite(ends).all() or not np.isfinite(depths).all() or (depths<0).any()
                or (np.diff(ends, prepend=0.)<=0).any() or ends[-1] > duration+.001):
            raise ValueError('El pluviograma tiene intervalos inválidos o queda fuera de las fechas de cálculo.')
        # Integrate the piecewise-constant hyetograph at computation boundaries.
        edges = np.arange(n+1,dtype=float)*step
        cumulative = np.interp(edges, np.r_[0.,ends], np.r_[0.,np.cumsum(depths)])
        rain = np.maximum(0.,np.diff(cumulative))
        if not math.isclose(float(rain.sum()),float(depths.sum()),rel_tol=1e-10,abs_tol=1e-7):
            raise ValueError('La ventana de cálculo no conserva la precipitación del episodio.')
        return rain


def _number(text):
    text = text.strip().replace(',', '.')
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise ValueError('La lluvia debe ser no negativa y finita.')
    return value


def parse_paste(text, start, step_seconds):
    """One depth per line (computation interval), or end timestamp + depth.

    Tabs and semicolons are accepted, as are decimal commas and dates in
    ISO or Spanish format. Timestamps denote END of the preceding interval;
    irregular intervals are allowed, and a dry interval must be explicit.
    """
    dates, depths = [], []
    mode = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if '\t' in line:
            parts = [t.strip() for t in line.strip().split('\t')]
        elif ';' in line:
            parts = [t.strip() for t in line.strip().split(';')]
        else:
            parts = [line.strip()]
        if not depths and (parts[-1].casefold() in ('mm','lluvia','precipitación','precipitacion','lluvia (mm)','precipitación (mm)')):
            continue
        if len(parts) == 3:
            parts = [' '.join(parts[:2]),parts[2]]
        if len(parts) not in (1,2) or (mode is not None and mode != len(parts)):
            raise ValueError('Pegue una columna de mm o dos columnas: fecha/hora final y mm.')
        mode = len(parts)
        try:
            value = _number(parts[-1])
            if mode == 1:
                end = (len(depths)+1)*step_seconds
            else:
                stamp = parts[0]
                try:
                    instant = datetime.fromisoformat(stamp)
                    if instant.tzinfo is not None:
                        raise ValueError('No se admiten husos horarios en las filas.')
                except ValueError:
                    instant = None
                    for fmt in ('%d/%m/%Y %H:%M:%S','%d/%m/%Y %H:%M','%Y-%m-%d %H:%M'):
                        try:
                            instant=datetime.strptime(stamp,fmt);break
                        except ValueError:
                            pass
                    if instant is None:
                        raise ValueError('Fecha/hora no reconocida.')
                end = (instant-start).total_seconds()
            if end <= (dates[-1] if dates else 0):
                raise ValueError('Fechas finales no crecientes o anteriores al inicio.')
        except (ValueError,TypeError) as error:
            raise ValueError(f'Fila de pluviograma no válida: {line[:100]}. {error}') from error
        dates.append(end);depths.append(value)
        if len(depths)>MAX_STEPS:
            raise ValueError('Demasiadas filas de lluvia.')
    if not depths:
        raise ValueError('Pegue el pluviograma en mm por intervalo.')
    return tuple(dates),tuple(depths)


def time_area_hec(tc_seconds, dt):
    """HEC default dimensionless ellipse time-area curve; weights sum to one."""
    n = max(1,math.ceil(tc_seconds/dt))
    if n > MAX_STEPS:
        raise ValueError('Tc es demasiado grande para el intervalo de cálculo.')
    x = np.minimum(1.,np.arange(n+1,dtype=float)*dt/tc_seconds)
    f = np.where(x<=.5,math.sqrt(2)*x**1.5,1-math.sqrt(2)*(1-x)**1.5)
    f[0],f[-1]=0.,1.
    return np.diff(f)


def _delay_weights(seconds, dt):
    lag = np.asarray(seconds,dtype=float)/dt
    integer = np.floor(lag+1e-12).astype(np.int32)
    fraction = np.clip(lag-integer,0,1)
    return integer,fraction


def _histogram(seconds,dt,weights):
    k,f=_delay_weights(seconds,dt)
    length=int(k.max())+2
    arr=np.bincount(k,weights=weights*(1-f),minlength=length)
    arr+=np.bincount(k+1,weights=weights*f,minlength=length)
    return arr


def reservoir(arrivals_m3, n, dt, r_seconds, generated_m3, cancelled):
    """HEC finite-difference linear reservoir; exact interval mass balance.

    Explicit finite horizon; residual translation and storage are reported,
    not forced into the final ordinate or hidden by normalising runoff.
    """
    ca=dt/(r_seconds+.5*dt)
    if ca>1+1e-12:
        raise ValueError('Intervalo demasiado grande: Δt debe ser ≤ 2K para evitar oscilaciones.')
    q=np.zeros(n);incoming=np.zeros(n)
    incoming[:min(n,len(arrivals_m3))]=arrivals_m3[:n]/dt
    last=0.
    for i,rate in enumerate(incoming):
        if i%1024==0:_check(cancelled)
        current=ca*rate+(1-ca)*last
        q[i]=(last+current)*.5
        last=current
    volume=float(q.sum()*dt)
    storage=r_seconds*last
    transit=float(np.sum(arrivals_m3[n:]))
    error=generated_m3-volume-storage-transit
    if not math.isclose(error,0,rel_tol=0,abs_tol=max(1e-6,generated_m3*1e-8)):
        raise ValueError(f'Error de balance de masas: {error:g} m³.')
    peak=int(np.argmax(q))
    return dict(q=q,arrival=incoming,volume_m3=volume,generated_m3=generated_m3,
                storage_m3=storage,transit_m3=transit,error_m3=error,
                peak_m3s=float(q[peak]),peak_seconds=(peak+.5)*dt if volume>0 else None)


def _convolve(rain, weights, area, dt):
    # Fast exact-sized FFT convolution for long records; clamp numerical noise.
    nz=np.flatnonzero(rain>0)
    if not len(nz):return np.zeros(1)
    rain=rain[:nz[-1]+1]
    length=len(rain)+len(weights)-1
    if len(rain)*len(weights)<2_000_000:
        result=np.convolve(rain,weights)
    else:
        size=1 << (length-1).bit_length()
        result=np.fft.irfft(np.fft.rfft(rain,size)*np.fft.rfft(weights,size),size)[:length]
        result=np.maximum(0.,result)
        expected=float(rain.sum()*weights.sum())
        if result.sum()>0:result*=expected/result.sum()
    return result*area/1000


def ki_coefficients(ki,dt):
    """Slides 10–11, 15: C0=C1=h/(2K+h), C2=1-2C0, h<=2K.

    The translated rainfall rate is constant within each computation bin.
    Compose identical trapezoidal substeps analytically. The returned gain
    advances endpoint discharge, and the second factor integrates storage
    change over the bin. Zero travel implies zero storage and direct output.
    """
    ki=np.asarray(ki,dtype=float)
    count=np.maximum(1,np.ceil(np.divide(dt,2*ki,out=np.zeros_like(ki),where=ki>0)))
    h=dt/count
    c0=np.divide(h,2*ki+h)
    c2=np.maximum(0.,1-2*c0)
    gain=np.where(count==1,2*c0,1.-np.power(c2,count))
    gain=np.where(ki==0,1.,gain)
    return gain,ki/dt*gain


def _ki_route(rain,pc,weights,travel,dt,tc,r,area,cancelled,progress):
    """Route independently before summing. State is in mm per time step."""
    n=len(rain)
    if len(pc)*n>MAX_WORK:
        raise ValueError('ModClark Kᵢ supera el límite de trabajo. Use una malla más gruesa o reduzca la duración.')
    ki=travel*(r/tc)
    delay,f=_delay_weights(travel,dt)
    gain,retained=ki_coefficients(ki,dt)
    cumulative=np.r_[0.,np.cumsum(rain)]
    end=np.zeros_like(pc)
    q=np.zeros(n);arrival=np.zeros(n);ep=np.zeros(n)
    previous=np.zeros_like(pc)
    volume_factor=weights/1000
    for i in range(n):
        _check(cancelled)
        if rain[i]>0:
            current=excess(cumulative[i+1],pc)
            ep[i]=float(np.sum((current-previous)*weights))/area
            previous=current
        j=i-delay
        e=excess(cumulative[np.maximum(j,0)],pc)
        arr=((1-f)*(excess(cumulative[np.maximum(j+1,0)],pc)-e)
             +f*(e-excess(cumulative[np.maximum(j-1,0)],pc)))
        arrival[i]=float(np.sum(arr*volume_factor))/dt
        # Mean discharge = inflow - change in storage / dt. Without
        # substeps this is (O_start+O_end)/2, equivalent to applying
        # O2=C0*I2+C1*I1+C2*O1 to consecutive interval ordinates.
        out=(1-retained)*arr+retained*end
        end+=gain*(arr-end)
        q[i]=float(np.sum(out*volume_factor))/dt
        progress((i+1)/n)
    generated=float(ep.sum()*area/1000)
    storage=float(np.sum(ki/dt*end*volume_factor))
    transit=max(0.,generated-float(arrival.sum()*dt))
    volume=float(q.sum()*dt)
    error=generated-volume-storage-transit
    if abs(error)>max(1e-6,generated*1e-8) or not np.isfinite(q).all() or np.any(q<0):
        raise ValueError('Revise el balance de masas de ModClark Kᵢ.')
    peak=int(np.argmax(q))
    return dict(q=q,arrival=arrival,volume_m3=volume,generated_m3=generated,
                storage_m3=storage,transit_m3=transit,error_m3=error,
                peak_m3s=float(q[peak]),peak_seconds=(peak+.5)*dt if volume>0 else None,
                excess_mm=ep,time_area=_histogram(travel,dt,weights/area),
                po_mean_mm=float(np.average(pc,weights=weights)),
                ki_min_h=float(ki.min()/3600),ki_max_h=float(ki.max()/3600),
                substepped_cells=int(np.sum((ki>0)&(dt>2*ki))))


def solve(event, area_m2, tc_hours, r_hours, po_mean, methods,
          *, distances=None, cell_areas=None, po_cells=None,
          cancelled=lambda:False,progress=lambda _:None):
    """Clark variants and cell-based ModClark with a shared K and time step."""
    area=_positive(area_m2,'Superficie')
    tc=_positive(tc_hours,'Tc')*3600
    r=_positive(r_hours,'K')*3600
    dt=_positive(event.step_seconds,'Intervalo')
    po=_positive(po_mean,'P₀ medio',zero=True)
    methods=tuple(methods)
    if (dt>2*r and set(methods)-{'modclark_ki'}) or tc/dt>MAX_STEPS:
        raise ValueError('Reduzca el intervalo de cómputo (Δt ≤ 2K) o revise Tc.')
    selected=tuple(dict.fromkeys(methods))
    if not selected or set(selected)-{'clark','clark_d8','modclark','modclark_ki'}:
        raise ValueError('Seleccione al menos un método válido.')
    rain=event.compute_rain()
    n=len(rain)
    pe=increments(rain,po)
    results={}
    travel=weights=None
    if set(selected)&{'clark_d8','modclark','modclark_ki'}:
        d=np.asarray(distances,dtype=float)
        weights=np.asarray(cell_areas,dtype=float)
        if (d.ndim!=1 or not d.size or d.shape!=weights.shape or not np.isfinite(d).all()
                or not np.isfinite(weights).all() or (d<0).any() or (weights<=0).any()
                or not math.isclose(float(weights.sum()),area,rel_tol=1e-8,abs_tol=.01)):
            raise ValueError('La malla de tiempos no conserva la superficie de la cuenca.')
        maximum=float(d.max())
        travel=d*(tc/maximum) if maximum>0 else np.zeros_like(d)
        if set(selected)&{'modclark','modclark_ki'}:
            pc=np.asarray(po_cells,dtype=float)
            if pc.shape!=d.shape or not np.isfinite(pc).all() or (pc<0).any():
                raise ValueError('ModClark requiere P₀ válido en todas las celdas aportantes.')
    for j,method in enumerate(selected):
        _check(cancelled)
        if method=='modclark_ki':
            results[method]=_ki_route(rain,pc,weights,travel,dt,tc,r,area,cancelled,
                                       lambda fraction:progress(100*(j+fraction)/len(selected)))
            continue
        if method=='clark':
            h=time_area_hec(tc,dt)
        elif method=='clark_d8':
            h=_histogram(travel,dt,weights/area)
        else:
            # Group equal P0 and travel bins only by the actual delays and areas,
            # retaining fractional delays and each original cell threshold.
            k,f=_delay_weights(travel,dt)
            span=int(k.max())+2
            wet=np.flatnonzero(rain>0)
            end=int(wet[-1]+1) if len(wet) else 0
            if len(pc)*max(1,len(wet))>MAX_WORK:
                raise ValueError('ModClark supera el límite de trabajo. Use una malla MDT más gruesa o un paso mayor.')
            arrivals=np.zeros(max(1,end+span))
            ep=np.zeros(n)
            previous=np.zeros_like(pc)
            cumulative=0.
            for i in wet:
                _check(cancelled)
                cumulative+=rain[i]
                current=excess(cumulative,pc)
                change=np.maximum(0.,current-previous)
                previous=current
                volumes=change*weights/1000
                ep[i]=float(volumes.sum())*1000/area
                routed=np.bincount(k,weights=volumes*(1-f),minlength=span)
                routed+=np.bincount(k+1,weights=volumes*f,minlength=span)
                arrivals[i:i+span]+=routed
                progress(100*(j+(i+1)/max(1,end))/len(selected))
            result=reservoir(arrivals,n,dt,r,float(ep.sum()*area/1000),cancelled)
            result.update(excess_mm=ep,time_area=_histogram(travel,dt,weights/area),
                          po_mean_mm=float(np.average(pc,weights=weights)))
            results[method]=result
            continue
        arrivals=_convolve(pe,h,area,dt)
        result=reservoir(arrivals,n,dt,r,float(pe.sum()*area/1000),cancelled)
        result.update(excess_mm=pe.copy(),time_area=h,po_mean_mm=po)
        results[method]=result
        progress(100*(j+1)/len(selected))
    return dict(event=event,rain=rain,area_m2=area,tc_h=tc_hours,r_h=r_hours,
                po_mean_mm=po,methods=results,travel_seconds=travel)
