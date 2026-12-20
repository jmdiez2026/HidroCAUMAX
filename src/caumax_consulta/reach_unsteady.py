"""Transient 1D Saint-Venant flow along surveyed or DEM-derived sections.

SI units. First-order HLL finite volumes with hydrostatic reconstruction
(Audusse et al., 2004, doi:10.1137/S1064827503431090). At a face the two
states see the same section: the higher bed and the lesser top width at
each elevation. Subtracting the pressure of each reconstructed state gives
zero residual for a lake at rest, including changes in section shape.

The scheme captures jumps as shocks, not their internal 3D structure. Each
section has a single free surface and a common longitudinal velocity. No
lateral inflows, structures, sediment transport or floodplain exchange.
"""
import numpy as np


_G = 9.80665
_DRY = 1.e-6
_CFL = .44


def _section(profile):
    """Widths and wetted perimeters are piecewise linear in stage."""
    data = np.asarray(profile, dtype=float)
    if data.ndim != 2 or data.shape[1] != 2 or len(data) < 2 or not np.isfinite(data).all():
        raise ValueError('Cada sección requiere pares finitos de distancia y cota.')
    x, z = data.T
    dx = np.diff(x)
    if np.any(dx < 0) or not np.any(dx > 0):
        raise ValueError('Revise el ancho y el orden de las abscisas transversales.')
    # Round-off in nearly horizontal segments can cause enormous dB/dz.
    levels, nodes = np.unique(np.round(z, 8), return_inverse=True)
    lo = np.minimum(nodes[:-1], nodes[1:])
    hi = np.maximum(nodes[:-1], nodes[1:])
    dz = levels[hi] - levels[lo]
    sloped = dz > 0

    def coefficients(length, walls=False):
        slope = np.divide(length, dz, out=np.zeros_like(length), where=sloped)
        change = np.bincount(lo, slope, len(levels)) - np.bincount(hi, slope, len(levels))
        flat = np.bincount(lo, length * ~sloped, len(levels))
        if walls:
            # Above either endpoint there is no lateral terrain information.
            np.add.at(change, nodes[[0, -1]], 1.)
        gradient = np.maximum(0., np.cumsum(change))
        gradient[-1] = 2. if walls else 0.
        values = np.cumsum(flat + np.r_[0., gradient[:-1] * np.diff(levels)])
        return values, gradient

    width, dw = coefficients(dx)
    perimeter, dp = coefficients(np.hypot(dx, dz), True)
    width[-1] = x[-1] - x[0]
    if width[0] == dw[0] == 0:
        raise ValueError('Sección con fondo sin anchura hidráulica. Revise las cotas.')
    return levels, width, dw, perimeter, dp


def _interface(left, right):
    """Integrate the lower envelope of two width curves at their crossings."""
    bed = max(left[0][0], right[0][0])
    levels = np.union1d(left[0], right[0])
    levels = levels[levels >= bed]

    def widths(section):
        z, width, slope = section[:3]
        i = np.searchsorted(z, levels, side='right') - 1
        return width[i] + slope[i] * (levels-z[i]), slope[i]

    w1, k1 = widths(left)
    w2, k2 = widths(right)
    offset = np.divide(w2-w1, k1-k2, out=np.zeros_like(w1), where=k1 != k2)[:-1]
    inside = (offset > 1.e-10) & (offset < np.diff(levels)-1.e-10)
    if np.any(inside):
        levels = np.union1d(levels, (levels[:-1]+offset)[inside])
        w1, k1 = widths(left)
        w2, k2 = widths(right)
    mid = np.r_[np.diff(levels)*.5, 0.]
    return levels, np.minimum(w1, w2), np.where(w1+k1*mid <= w2+k2*mid, k1, k2)


class _Geometry:
    """Exact polynomial integrals between elevations, batched over stations."""
    def __init__(self, sections):
        self.bed = np.array([s[0][0] for s in sections])
        self.index = 64.*np.arange(len(sections))
        rows = []
        for i, section in enumerate(sections):
            z, w, k = section[:3]
            dh = np.diff(z)
            a = np.r_[0., np.cumsum(dh*(w[:-1]+.5*k[:-1]*dh))]
            moment = np.r_[0., np.cumsum(dh*(a[:-1]+dh*(.5*w[:-1]+k[:-1]*dh/6)))]
            rows.append(np.stack((z-self.bed[i], w, k, a, moment,
                                  np.full_like(z, self.index[i]), *section[3:])))
        self.h, self.w, self.k, self.a, self.m, index, *self.perimeter = np.hstack(rows)
        # A monotone compressed key permits one vectorized search across all
        # the differently sized tables, without a mesh in depth or area.
        self.by_h = np.log1p(self.h)+index
        self.by_a = np.log1p(self.a)+index

    def at_stage(self, stage):
        h = np.maximum(stage-self.bed, 0.)
        j = np.searchsorted(self.by_h, self.index+np.log1p(h), side='right')-1
        dh = np.maximum(0., h-self.h[j])
        width, gain = self.w[j], self.k[j]*dh
        area = self.a[j] + dh*(width+.5*gain)
        pressure = _G*(self.m[j]+dh*(self.a[j]+dh*(.5*width+gain/6)))
        return area, width+gain, pressure

    def at_area(self, area):
        j = np.searchsorted(self.by_a, self.index+np.log1p(area), side='right')-1
        delta = np.maximum(0., area-self.a[j])
        w = self.w[j]
        width = np.sqrt(w*w + 2*self.k[j]*delta)
        dh = 2*delta/np.maximum(width+w, 1.e-30)
        p, dp = self.perimeter
        return self.bed+self.h[j]+dh, width, area/np.maximum(p[j]+dh*dp[j], 1.e-30)


def _inlet(section, hydrograph):
    """Critical approach used only if the inlet is shallower than critical."""
    geom = _Geometry([section])
    low = np.zeros_like(hydrograph)
    high = np.full_like(low, 1. + section[0][-1]-section[0][0])
    for _ in range(32):
        area, width, _ = geom.at_stage(geom.bed+high)
        grow = _G*area**3 < hydrograph**2*width
        if not grow.any():
            break
        high[grow] *= 2
    else:
        raise ValueError('El caudal de entrada no es compatible con la sección de cierre.')
    for _ in range(48):
        mid = .5*(low+high)
        area, width, _ = geom.at_stage(geom.bed+mid)
        raise_depth = _G*area**3 < hydrograph**2*width
        low[raise_depth] = mid[raise_depth]
        high[~raise_depth] = mid[~raise_depth]
    critical = geom.at_stage(geom.bed+high)[0]
    return np.divide(hydrograph, critical, where=critical > 0, out=np.zeros_like(low))


def _flux(faces, stage, velocity):
    """One conservative mass flux and two source-adjusted momentum fluxes."""
    a, w, p = faces.at_stage(np.stack((stage[:-1], stage[1:])))
    left, right = a
    ul, ur = velocity[:-1], velocity[1:]
    cl, cr = np.sqrt(_G*a/np.maximum(w, 1.e-30))
    sm = np.minimum(0., np.minimum(ul-cl, ur-cr))
    sp = np.maximum(0., np.maximum(ul+cl, ur+cr))
    sm = np.where(left == 0, np.minimum(sm, ur-2*cr), sm)
    sp = np.where(right == 0, np.maximum(sp, ul+2*cl), sp)
    inv = 1./np.maximum(sp-sm, 1.e-30)
    ql, qr = ul*left, ur*right
    mass = (sp*ql-sm*qr+sm*sp*(right-left))*inv
    adv = (sp*ql*ul-sm*qr*ur+sm*sp*(qr-ql))*inv
    pressure = (p[1]-p[0])*inv
    return mass, adv-sm*pressure, adv-sp*pressure, np.maximum(-sm, sp)


def solve_unsteady(stations, profiles, inflow, dt, manning=.035,
                   cancelled=lambda:False, progress=lambda _:None):
    """Route interval-mean discharge in m³/s. Return t=0 and interval ends.

    Stations are downstream chainages (m), profiles contain (offset, elevation)
    in metres. Control volumes end at the midpoints between stations. Input
    is the exact imposed boundary flux. Local discharges are cell values.
    For a positive final bed slope use a downstream Manning rating capped
    at critical discharge for subcritical flow. Otherwise extrapolate the
    last state. No reverse inflow or imposed tailwater level.
    """
    x, hydrograph = np.asarray(stations, float), np.asarray(inflow, float)
    if (x.ndim != 1 or len(x) < 2 or len(x) != len(profiles)
            or not np.isfinite(x).all() or np.any(np.diff(x) <= 0)):
        raise ValueError('Se necesitan al menos dos secciones con progresivas crecientes.')
    if (hydrograph.ndim != 1 or not hydrograph.size
            or np.any(hydrograph < 0) or not np.isfinite(hydrograph).all()
            or not np.isfinite(dt) or dt <= 0):
        raise ValueError('Revise el hidrograma de entrada y su paso de tiempo.')
    n = np.broadcast_to(np.asarray(manning, float), x.shape)
    if not np.isfinite(n).all() or np.any(n < 0):
        raise ValueError('La rugosidad de Manning debe ser finita y no negativa.')
    if (hydrograph.size+1)*x.size > 10_000_000:
        raise ValueError('Demasiados resultados. Reduzca el número de secciones o intervalos.')

    def check():
        if cancelled():
            raise InterruptedError('Simulación transitoria cancelada.')

    check()
    sections = [_section(profile) for profile in profiles]
    banks = np.array([min(p[0][1], p[-1][1]) for p in profiles])
    cells = _Geometry(sections)
    faces = _Geometry([_interface(a, b) for a, b in zip(sections, sections[1:])])
    critical = _inlet(sections[0], hydrograph)
    slope = (cells.bed[-2]-cells.bed[-1])/(x[-1]-x[-2])
    rating = np.sqrt(slope)/n[-1] if slope > 0 and n[-1] > 0 else None
    dx = np.diff(np.r_[x[0], .5*(x[1:]+x[:-1]), x[-1]])
    area, q = np.zeros_like(x), np.zeros_like(x)
    stage, width, radius = cells.at_area(area)
    velocity = np.zeros_like(x)
    highest = stage.copy()
    times = np.arange(len(hydrograph)+1)*float(dt)
    result = {key:np.zeros((len(times), len(x))) for key in ('stage','q','velocity','froude')}
    result['stage'][0] = cells.bed
    outflow = np.zeros_like(times)
    steps = 0
    for i, upstream in enumerate(hydrograph, 1):
        check()
        remaining = float(dt)
        while remaining > 0:
            if not steps % 64:
                check()
            if not upstream and not area.any():
                break
            flux, mom_l, mom_r, speed = _flux(faces, stage, velocity)
            wave = np.abs(velocity)+np.sqrt(_G*area/np.maximum(width, 1.e-30))
            wave[:-1] = np.maximum(wave[:-1], speed)
            wave[1:] = np.maximum(wave[1:], speed)
            wave[0] = max(wave[0], 2*critical[i-1])
            sub = min(remaining, _CFL/np.maximum(1.e-12, (wave/dx).max()))
            if not np.isfinite(sub) or sub < 1.e-9 and remaining > 1.e-9:
                raise ValueError('Paso hidráulico demasiado corto. Revise la geometría y la separación.')
            # Each flux is used exactly once on either side of the face.
            outlet_v = max(0., velocity[-1])
            if rating is not None and velocity[-1] >= 0:
                c = np.sqrt(_G*area[-1]/max(width[-1], 1.e-30))
                if outlet_v < c:
                    outlet_v = min(c, rating*radius[-1]**(2./3.))
            outlet = outlet_v*area[-1]
            entrance_v = min(critical[i-1], upstream/max(area[0], 1.e-30))
            mass = np.empty(x.size+1)
            mass[0], mass[1:-1], mass[-1] = upstream, flux, outlet
            outflow[i] += sub*outlet/dt
            area -= np.diff(mass)*sub/dx
            if not np.isfinite(area).all() or area.min() < -1.e-9:
                raise ValueError('Área mojada inválida. Revise las secciones y el hidrograma.')
            np.maximum(area, 0., out=area)
            q[0] += sub/dx[0]*upstream*entrance_v
            q[:-1] -= sub/dx[:-1]*mom_l
            q[1:] += sub/dx[1:]*mom_r
            q[-1] -= sub/dx[-1]*outlet*outlet_v
            stage, width, radius = cells.at_area(area)
            np.maximum(highest, stage, out=highest)
            wet = stage-cells.bed > _DRY
            q[~wet] = 0.
            # Solve q + dt*g*n²*q*|q|/(A*R^(4/3)) = q_adv, preserving sign.
            coefficient = _G*n*n*sub/np.maximum(area*radius**(4./3.), 1.e-30)
            q *= 2./(1.+np.sqrt(1.+4.*coefficient*np.abs(q)))
            velocity = q/np.maximum(area, 1.e-30)
            if not np.isfinite(velocity).all():
                raise ValueError('Velocidad no finita. Revise las secciones del tramo.')
            remaining -= sub
            steps += 1
        result['stage'][i] = np.where(stage-cells.bed > _DRY, stage, cells.bed)
        result['q'][i], result['velocity'][i] = q, velocity
        result['froude'][i] = np.abs(velocity)*np.sqrt(width/np.maximum(_G*area, 1.e-30))
        progress(100*i/len(hydrograph))

    warnings = ['Inicio en seco. Salida abierta sin entrada desde aguas abajo ni nivel de cola impuesto.',
                'Modelo 1D hidrostático. Los resaltos se aproximan como discontinuidades entre secciones.']
    if rating is not None:
        warnings.append('Salida subcrítica por Manning con la pendiente del último tramo '
                        f'({100*slope:.3f} %), limitada al caudal crítico.')
    else:
        warnings.append('Se extrapola el estado de la sección final. Revise las condiciones de salida.')
    over = (highest > banks+_DRY) & (highest > cells.bed+_DRY)
    if over.any():
        warnings.append(f'El agua supera el borde de {over.sum()} secciones. El cálculo supone paredes '
                        'verticales en los extremos. Amplíe el ancho antes de interpretar el resultado.')
    incoming = float(dt*hydrograph.sum())
    outgoing = float(dt*outflow.sum())
    stored = float(area @ dx)
    error = incoming - outgoing - stored
    if abs(error) > max(1.e-6, incoming*1.e-8):
        raise ValueError('El balance de volumen no cierra. Revise el paso y las secciones.')
    result.update(times=times, inflow=np.r_[0., hydrograph], outflow=outflow,
                  volume_in=incoming, volume_out=outgoing, volume_stored=stored,
                  balance_error=error, warnings=warnings, substeps=steps)
    return result
