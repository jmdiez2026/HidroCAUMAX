"""Snapshot CAUMAX rational quantiles without changing its inputs or fitting.

The accepted native T/Q is an anchor, including a native GEV result. Other
standard anchors use the native factorsFromRainfall/getFlow functions and the
same basin rainfall and zonal corrections. Interactive estimates interpolate Q
linearly in log(T), through these anchors; they are not a new native GEV fit.
"""
from dataclasses import dataclass
import math
from types import MethodType, SimpleNamespace

PERIODS = (2, 5, 10, 25, 100, 500)
LIMITED_ZONES = (72, 73, 84, 821, 822)
ORDINARY_FLOOD = 'Máxima crecida ordinaria'


def number(value, minimum=0):
    result = float(str(value).replace(',', '.'))
    if not math.isfinite(result) or result < minimum:
        raise ValueError('Valor numérico no válido.')
    return result


def interpolated_return_period_factor(dialog, period):
    """Sample CAUMAX's own regional FT fields and interpolate in ln(T).

    The 5.2-IC table 2.5 permits interpolation of intermediate values.
    Use the same regional data and outlet as the native frequency calculation;
    never extrapolate or substitute an absent regional value.
    """
    try:
        period = number(period, 2)
        if period > PERIODS[-1]:
            return None
        native = dialog.factorsFromRainfall.__func__.__globals__
        sample, zones = native['getValueAtPoint'], native['ZONES']
        point = dialog.outletPoint()
        if point is None:
            return None
        zone = sample(zones, point, native['ZONE_NAME_FIELD'])
        if zone is None or (zone in LIMITED_ZONES and period > 25):
            return None

        def factor(index):
            value = number(sample(zones, point, dialog.p0CorrectorsReturnPeriod[index]))
            if value <= 0:
                raise ValueError('FT regional no válido.')
            return value

        for index, anchor in enumerate(PERIODS):
            if period == anchor:
                return factor(index)
            if period < anchor:
                previous = PERIODS[index - 1]
                weight = math.log(period / previous) / math.log(anchor / previous)
                lower, upper = factor(index - 1), factor(index)
                return lower + (upper - lower) * weight
    except (AttributeError, IndexError, KeyError, OSError, RuntimeError,
            TypeError, ValueError, ArithmeticError):
        return None
    return None


def estimated_runoff_coefficient(corrected_rainfall, corrected_p0):
    """5.2-IC runoff estimate for the displayed interpolated inputs.

    This is not a coefficient inferred by inverting the native fitted Q.
    The stable algebraic form also handles zero rainfall and zero threshold.
    """
    try:
        rainfall, threshold = number(corrected_rainfall), number(corrected_p0)
    except (TypeError, ValueError, ArithmeticError):
        return None
    if rainfall <= threshold:
        return 0.0
    ratio = threshold / rainfall
    return 1.0 - (12.0 * ratio / (1.0 + 11.0 * ratio)) ** 2


@dataclass(frozen=True)
class FrequencyPoint:
    period: float
    flow: object
    origin: str
    note: str = ''


@dataclass(frozen=True)
class RationalFrequency:
    points: tuple
    accepted_period: float
    accepted_flow: float
    ordinary_flood: FrequencyPoint | None = None
    accepted_ordinary: bool = False

    @property
    def known(self):
        return tuple((p.period, p.flow) for p in self.points if p.flow is not None)

    def flow_at(self, period, allow_extrapolation=False):
        period = number(period, 2)
        if any(p.period == period and p.origin == 'Pd pendiente' for p in self.points):
            raise ValueError('Falta recalcular el caudal con Pd-Externo.')
        known = self.known
        for p, q in known:
            if math.isclose(p, period, rel_tol=1e-12):
                return q
        for (p1, q1), (p2, q2) in zip(known, known[1:]):
            if p1 < period < p2:
                return q1 + (q2 - q1) * math.log(period / p1) / math.log(p2 / p1)
        if allow_extrapolation:
            if len(known) < 2:
                raise ValueError('Se necesitan al menos dos caudales disponibles para extrapolar.')
            (p1, q1), (p2, q2) = known[:2] if period < known[0][0] else known[-2:]
            flow = q1 + (q2 - q1) * math.log(period / p1) / math.log(p2 / p1)
            if not math.isfinite(flow) or flow < 0:
                raise ValueError('La extrapolación produce un caudal negativo o no válido.')
            return flow
        raise ValueError('El periodo debe estar dentro del intervalo con caudales disponibles.')

    def periods_at(self, flow):
        """Return all isolated solutions and plateau intervals, never guess one."""
        flow = number(flow)
        points, intervals = [], []
        if any(p.origin == 'Pd pendiente' for p in self.points):
            raise ValueError('Falta recalcular el caudal con Pd-Externo.')
        known = self.known
        for p, q in known:
            if math.isclose(q, flow, rel_tol=1e-12, abs_tol=1e-12):
                points.append(p)
        for (p1, q1), (p2, q2) in zip(known, known[1:]):
            if q1 == q2:
                if math.isclose(flow, q1, rel_tol=1e-12, abs_tol=1e-12):
                    if intervals and intervals[-1][1] == p1:
                        intervals[-1] = (intervals[-1][0], p2)
                    else:
                        intervals.append((p1, p2))
            elif min(q1, q2) < flow < max(q1, q2):
                fraction = (flow - q1) / (q2 - q1)
                points.append(math.exp(math.log(p1) + fraction * math.log(p2 / p1)))
        unique = []
        for p in sorted(points):
            if any(a <= p <= b for a, b in intervals):
                continue
            if not unique or not math.isclose(p, unique[-1], rel_tol=1e-10):
                unique.append(p)
        if not unique and not intervals:
            raise ValueError('El caudal está fuera de la curva disponible; no se extrapola.')
        return tuple(unique), tuple(intervals)


def cedex_frequency(cedex, active):
    """Separate the reference curve from the user's effective rational event."""
    points = tuple(sorted((p for p in cedex if p.origin != ORDINARY_FLOOD),
                          key=lambda p: p.period))
    ordinary = next((p for p in cedex if p.origin == ORDINARY_FLOOD and p.flow is not None), None)
    if active.accepted_ordinary and ordinary:
        return RationalFrequency(points, ordinary.period, ordinary.flow, ordinary, True)
    period = active.accepted_period
    curve = RationalFrequency(points, period, None, ordinary)
    try:
        flow = curve.flow_at(period)
    except ValueError:
        # Without a CEDEX value at the selected period, show the first real
        # reference in the inverse control, never the active external Qp.
        if curve.known:
            period, flow = curve.known[0]
        elif ordinary:
            return RationalFrequency(points, ordinary.period, ordinary.flow, ordinary, True)
        else:
            return curve
    return RationalFrequency(points, period, flow, ordinary)


def use_cedex_mco(result):
    """Only CEDEX can supply a fitted MCO. Never fit the external column.

    Old sessions may also hold a mixed fit in the active result. Synchronize
    that event with its original reference without touching a user-entered T.
    """
    snapshot = result.get('frequency') or {}
    if not any(pd is not None for pd in snapshot.get('external_pd', ())):
        return False
    reference = snapshot.get('cedex_ordinary_flood')
    if reference is None:
        snapshot.pop('ordinary_flood', None)
        return False
    snapshot['ordinary_flood'] = dict(reference)
    if snapshot.get('accepted_ordinary') and result['period'] == reference['period']:
        flow = round(reference['flow'], 2)
        if result['flow'] != flow:
            result['flow'] = flow
            return True
    return False


def frequency_after_edit(model, snapshot, external):
    """Discard stale saved results until CAUMAX supplies a new calculation.

    Clearing an override has a known result (the original CEDEX discharge).
    A new Pd has no such result in a study reopened without the native engine.
    """
    saved = dict(zip(PERIODS, snapshot.get('external_pd', ())))
    if not saved or all(saved[t] == external.get(t) for t in PERIODS):
        return model
    references = dict(zip(PERIODS, snapshot.get('cedex_flows', ())))
    updated = []
    for point in model.points:
        period = point.period
        if period not in PERIODS:
            continue  # The fitted event also depended on the previous anchors.
        if saved[period] == external.get(period) or period > snapshot['maximum_period']:
            updated.append(point)
        elif period not in external:
            updated.append(FrequencyPoint(period, references.get(period), 'CEDEX'))
        else:
            updated.append(FrequencyPoint(period, None, 'Pd pendiente',
                                          'Vuelve a calcular el método racional con la nueva Pd.'))
    reference = snapshot.get('cedex_ordinary_flood')
    ordinary = _ordinary_point(reference['period'], reference['flow']) if reference else None
    active = next((p.flow for p in updated if p.period == model.accepted_period), None)
    if model.accepted_ordinary:
        active = ordinary.flow if ordinary else None
    return RationalFrequency(tuple(updated), model.accepted_period, active, ordinary,
                             model.accepted_ordinary and ordinary is not None)


def _ordinary_point(period, flow):
    return FrequencyPoint(period, flow, ORDINARY_FLOOD,
                          'Periodo regional y caudal estimado con el ajuste de CAUMAX.')


def _capture_ordinary_flood(dialog, anchors, accepted_t, accepted_q, *, fitted):
    """Use the same regional period and GEV fit as the native MCO check box."""
    try:
        native = dialog.factorsFromRainfall.__func__.__globals__
        period = number(native['getValueAtPoint'](
            native['ZONES'], dialog.outletPoint(), native['ORDINARY_PEAK_DISCHARGE_FIELD']), 2)
        applicable = [point for point in anchors if point.origin != 'No aplicable']
        if period > applicable[-1].period:
            return None
        if accepted_t is not None and dialog.chkOrdinaryMaxFlood.isChecked() and math.isclose(period, accepted_t):
            flow = accepted_q
        elif fitted:
            flow = number(dialog._getInterpolatedFlow(period))
        else:
            if any(point.flow is None or point.flow <= 0 for point in applicable):
                return None
            # The native methods use only these fit attributes. Keep the
            # active native result and its fitted curve intact.
            fit = SimpleNamespace()
            fit.getSquaredDiff = MethodType(dialog.getSquaredDiff.__func__, fit)
            dialog.setFittedValues.__func__(fit, [point.period for point in applicable],
                                           [point.flow for point in applicable])
            flow = number(dialog._getInterpolatedFlow.__func__(fit, period))
        return _ordinary_point(period, flow)
    except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError, RuntimeError):
        return None


def frequency_from_query(query):
    """Rebuild the curve from the frozen rational calculation in a basin session."""
    if query.flow is None or query.period is None:
        return None
    result = ((query.rational_context or {}).get('flow_result') or {}).get('frequency') or {}
    flows = result.get('flows', (None,) * len(PERIODS))
    maximum = result.get('maximum_period', 500)
    points = {}
    for period, flow in zip(PERIODS, flows):
        if period > maximum:
            point = FrequencyPoint(period, None, 'No aplicable',
                                   'CAUMAX limita el método racional a T ≤ 25 años en esta región.')
        elif flow is None:
            point = FrequencyPoint(period, None, 'No disponible',
                                   'No se dispone de caudal calculado para este periodo.')
        else:
            point = FrequencyPoint(period, flow, 'Método racional')
        points[period] = point
    # The query carries the accepted native result. A stored standard anchor
    # must not substitute a different value for that active calculation.
    flow = query.flow
    accepted_ordinary = result.get('accepted_ordinary', False) is True
    if accepted_ordinary:
        # MCO is a separate fitted point, even when its period equals a
        # standard anchor; it must not replace that anchor's rational Q.
        ordinary = _ordinary_point(query.period, flow)
    else:
        points[query.period] = FrequencyPoint(query.period, flow, 'Cálculo CAUMAX')
        ordinary = result.get('ordinary_flood')
        ordinary = _ordinary_point(ordinary['period'], ordinary['flow']) if ordinary is not None else None
    return RationalFrequency(tuple(points[period] for period in sorted(points)), query.period, flow, ordinary,
                             accepted_ordinary)


def capture_frequency(dialog, event, *, include_ordinary=False, rainfall=None):
    """Read a newly accepted native result; cancelled/failed writes are ignored."""
    if not event.get('completed') or 'accepted_flow' not in event:
        return None
    writes, periods = event.get('flow_writes', ()), event.get('period_writes', ())
    if (not writes or not periods or str(writes[-1]) != dialog.txtResultFlow.text()
            or str(periods[-1]) != dialog.txtResultReturnPeriod.text()):
        return None
    accepted_t = number(event['accepted_period'], 2)
    accepted_q = number(event['accepted_flow'])
    if accepted_t > 500:
        return None
    return frequency_for_result(dialog, accepted_t, accepted_q,
                                supporting=event.get('supporting_flows', ()),
                                include_ordinary=include_ordinary, rainfall=rainfall)


def frequency_for_result(dialog, accepted_t, accepted_q, *, supporting=(),
                         include_ordinary=False, rainfall=None, inputs=None):
    """Build the same anchors for native and explicitly edited accepted results.

    Only basin-wide inputs carry over to another T. Each supporting event has
    its own Pd, regional FT, intensity and runoff coefficient.
    """
    checkbox = getattr(dialog, 'chkOrdinaryMaxFlood', None)
    accepted_ordinary = bool(checkbox is not None and checkbox.isChecked())
    if rainfall is None:
        reader = getattr(dialog, '_hidrocaumax_precipitation_series', None)
        if callable(reader):
            rainfall = reader()
    values = rational_anchors(dialog, rainfall, inputs=inputs, supporting=supporting)
    if accepted_ordinary:
        ordinary = _ordinary_point(accepted_t, accepted_q)
    else:
        ordinary = (_capture_ordinary_flood(dialog, values.values(), accepted_t, accepted_q,
                                           fitted=len(supporting) in (4, 6))
                    if include_ordinary else None)
        values[accepted_t] = FrequencyPoint(accepted_t, accepted_q, 'Cálculo CAUMAX',
            'Periodo elegido en CAUMAX y caudal aceptado, conservados sin recalcular.')
    return RationalFrequency(tuple(values[p] for p in sorted(values)), accepted_t, accepted_q, ordinary,
                             accepted_ordinary)


def rational_anchors(dialog, rainfall, *, inputs=None, supporting=()):
    """Compute the six reference discharges without replacing one by the active event."""
    missing = 'No se dispone de los datos necesarios para este periodo.'
    values = {float(p): FrequencyPoint(float(p), None, 'No disponible', missing) for p in PERIODS}
    # A native custom-period calculation has already calculated these anchors.
    # Retain its exact results rather than querying its layers a second time.
    if len(supporting) in (4, 6):
        for p, q in zip(PERIODS, supporting):
            try:
                values[float(p)] = FrequencyPoint(float(p), number(q), 'Método racional')
            except (ValueError, TypeError):
                pass
        if len(supporting) == 4:
            for p in (100, 500):
                values[float(p)] = FrequencyPoint(float(p), None, 'No aplicable',
                    'CAUMAX limita el método racional a T ≤ 25 años en esta región.')
    else:
        try:
            namespace = dialog.factorsFromRainfall.__func__.__globals__
            sample, zones = namespace['getValueAtPoint'], namespace['ZONES']
            point = dialog.outletPoint()
            zone = sample(zones, point, namespace['ZONE_NAME_FIELD'])

            def value(name):
                return number(inputs[name] if inputs is not None else getattr(dialog, name).text())

            factor = value('txtIntensityFactor')
            p0 = value('txtP0') * value('txtP0Corrector')
            area_correction = value('txtRainfallCorrection')
            if inputs is not None:
                from .rational_inputs import displayed_discharge
                area, uniformity = value('txtArea'), value('txtUniformity')
            rain = dialog.basinCalc.rain if rainfall is None else rainfall
            for i, period in enumerate(PERIODS):
                if zone in LIMITED_ZONES and period > 25:
                    values[float(period)] = FrequencyPoint(float(period), None, 'No aplicable',
                        'CAUMAX limita el método racional a T ≤ 25 años en esta región.')
                    continue
                try:
                    correction = number(sample(zones, point, dialog.p0CorrectorsReturnPeriod[i]))
                    intensity, runoff = dialog.factorsFromRainfall(
                        number(rain[period]) * area_correction, p0 * correction, factor)
                    flow = number(dialog.getFlow(runoff, intensity) if inputs is None else
                                  displayed_discharge(runoff, intensity, area, uniformity,
                                      exact_area=getattr(dialog, '_hidrocaumax_small_terrain', None) is not None))
                    values[float(period)] = FrequencyPoint(float(period), flow, 'Método racional')
                except (IndexError, KeyError, TypeError, ValueError, ArithmeticError):
                    # Native formulas can produce a negative runoff for small
                    # rainfall. A missing/invalid quantile must not become zero.
                    values[float(period)] = FrequencyPoint(float(period), None, 'No disponible',
                        'Datos ausentes o caudal no válido para este periodo.')
        except (AttributeError, KeyError, TypeError, ValueError, ArithmeticError):
            pass
    return values
