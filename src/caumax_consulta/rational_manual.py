"""5.2-IC calculations for editable intermediate values in the rational dialog."""

from dataclasses import dataclass
import math

from .storm_blocks import areal_factor
from .rational_frequency import estimated_runoff_coefficient, PERIODS

# Order is the same as the Método racional form. Negative elevations and
# negative climate rates are valid; an absent input is not a zero.
FIELDS = (
    ('area', 'Área: A (km²)', 'positive'),
    ('tc', 'Tiempo de concentración: Tc (h)', 'positive'),
    ('distance', 'Longitud hasta el punto más alejado (m)', 'positive'),
    ('highest', 'Cota máxima (msnm)', 'finite'),
    ('lowest', 'Cota mínima (msnm)', 'finite'),
    ('pd', 'Precipitación: Pd-T (mm) [CEDEX]', 'nonnegative'),
    ('ccc', 'Tasa de Cambio por Cambio Climático: Ccc (%)', 'climate'),
    ('fra', 'Factor Reductor Área: FRA (adim.)', 'reduction'),
    ('corrected', 'Precipitación corregida: Pd-T · FRA · [1+(Ccc/100)] (mm)', 'nonnegative'),
    ('id', 'Intensidad diaria: Id-T (mm/h)', 'nonnegative'),
    ('torrentiality', 'Factor de torrencialidad (I1/Id)', 'ratio'),
    ('fa', 'Factor de intensidad: Fa (adim.)', 'positive'),
    ('intensity', 'Intensidad de cálculo: I_Tc-T (mm/h)', 'nonnegative'),
    ('computed_rainfall', 'Precipitación de cálculo: P_Tc-T (mm)', 'nonnegative'),
    ('c', 'Coeficiente de escorrentía: C (adim.)', 'unit'),
    ('kt', 'Coeficiente de uniformidad: Kt (adim.)', 'positive'),
    ('p0', 'Umbral de Escorrentía: Po (mm)', 'nonnegative'),
    ('beta', 'Coeficiente corrector Po por Región: βm (adim.)', 'nonnegative'),
    ('ft', 'Coeficiente corrector Po por Periodo de Retorno: FT (adim.)', 'nonnegative'),
    ('p0_corrected', "Umbral de Escorrentía Corregido: Po' (mm)", 'nonnegative'),
)
RULES = {key: rule for key, _, rule in FIELDS}
CAPTIONS = {key: caption for key, caption, _ in FIELDS}
POINT_FIELDS = ('pd', 'ccc', 'torrentiality', 'beta', 'ft')
FORMULAS = {
    'tc': 'Tc = 0,3 · [(L/1000)/J^0,25]^0,76; J = (Hmáx − Hmín)/L.',
    'fra': 'FRA = 1 si A ≤ 1 km²; FRA = 1 − log10(A)/15 en otro caso.',
    'corrected': 'Pd corregida = Pd · FRA · [1 + Ccc/100].',
    'id': 'Id = Pd corregida / 24.',
    'fa': 'Fa = (I1/Id)^[(28^0,1 − Tc^0,1)/(28^0,1 − 1)].',
    'intensity': 'I(Tc) = Id · Fa.',
    'computed_rainfall': 'P(Tc) = I(Tc) · Tc. Es informativa; Q utiliza I(Tc).',
    'c': "C = 0 para Pd corregida ≤ Po'; en otro caso C = (r−1)(r+23)/(r+11)², r = Pd corregida/Po'.",
    'kt': 'Kt = 1 + Tc^1,25/(Tc^1,25 + 14).',
    'p0_corrected': "Po' = Po · βm · FT.",
}
FLOW_FORMULA = 'Q = C · I(Tc) · A · Kt / 3,6 (m³/s).'


def number(value):
    if isinstance(value, bool):
        raise ValueError('Introduce un número finito.')
    try:
        result = float(str(value).strip().replace(',', '.'))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('Introduce un número finito.') from error
    if not math.isfinite(result):
        raise ValueError('Introduce un número finito.')
    return result


def period_number(value):
    result = number(value)
    if not 2 <= result <= 500:
        raise ValueError('El periodo de retorno debe estar entre 2 y 500 años.')
    return result


def checked(key, value):
    n = number(value)
    rule = RULES[key]
    valid = (rule == 'finite'
             or rule == 'positive' and n > 0
             or rule == 'nonnegative' and n >= 0
             or rule == 'climate' and n > -100
             or rule == 'reduction' and 0 < n <= 1
             or rule == 'ratio' and n >= 1
             or rule == 'unit' and 0 <= n <= 1)
    if not valid:
        messages = {
            'positive': 'Debe ser mayor que cero.',
            'nonnegative': 'Debe ser mayor o igual que cero.',
            'climate': 'Debe ser superior a −100 %.',
            'reduction': 'Debe ser mayor que cero y menor o igual que uno.',
            'ratio': 'Debe ser mayor o igual que uno.',
            'unit': 'Debe estar entre cero y uno.',
        }
        raise ValueError(messages.get(rule, 'Valor no válido.'))
    return n


def rainfall_anchors(period):
    """Pointwise interpolation in ln(T), as used by HidroCAUMAX."""
    period = period_number(period)
    if period in PERIODS:
        return ((int(period), 1.),)
    for lower, upper in zip(PERIODS, PERIODS[1:]):
        if lower < period < upper:
            w = math.log(period / lower) / math.log(upper / lower)
            return ((lower, 1. - w), (upper, w))
    raise ValueError('Periodo de retorno fuera de las capas de lluvia.')


@dataclass(frozen=True)
class ManualResult:
    values: dict
    origins: dict
    errors: dict
    flow: float | None
    period: float | None


def intensity_factor(tc, torrentiality):
    return torrentiality ** ((28 ** .1 - tc ** .1) / (28 ** .1 - 1))


def calculate_manual(overrides=None, sampled=None, period=None, *, native=None, exact_area=False):
    """Calculate what is possible, respecting explicit edits and invalid drafts.

    An empty override is removed by the UI. Invalid nonempty overrides must not
    fall back to a previous valid calculation. No native raster or coordinate
    is required, and no coefficient is silently invented.
    """
    overrides, sampled = overrides or {}, sampled or {}
    values, origins, errors = {}, {}, {}
    changed = set(overrides)

    def set_input(key, raw, origin):
        origins[key] = origin
        try:
            values[key] = checked(key, raw)
        except ValueError as error:
            values[key] = None
            errors[key] = str(error)

    for key in RULES:
        if key in overrides:
            set_input(key, overrides[key], 'manual')
        elif native and native.get(key) not in (None, ''):
            set_input(key, native[key], 'native')
        elif key in POINT_FIELDS and key in sampled:
            set_input(key, sampled[key], 'raster')
        else:
            values[key] = None
            origins[key] = 'empty'

    def derive(key, dependencies, formula):
        if key in overrides:
            return
        # Keep the original basin results outside the edited dependency chain.
        # An invalid edit must also invalidate the old, previously valid result.
        if values[key] is not None and changed.isdisjoint(dependencies):
            return
        if not changed.isdisjoint(dependencies):
            changed.add(key)
            values[key] = None
            origins[key] = 'empty'
        if any(values[name] is None for name in dependencies):
            return
        errors.pop(key, None)
        try:
            result = formula(*(values[name] for name in dependencies))
            values[key] = checked(key, result)
            origins[key] = 'calculated'
        except (ValueError, TypeError, ArithmeticError) as error:
            values[key] = None
            errors[key] = str(error) or 'No se puede calcular este valor.'

    def concentration(distance, highest, lowest):
        if highest <= lowest:
            raise ValueError('La cota más alejada debe superar la cota de cierre, o introduce Tc manualmente.')
        return .3 * ((distance / 1000.) / ((highest - lowest) / distance) ** .25) ** .76

    def uniformity(tc):
        power = tc ** 1.25
        return 1. + power / (power + 14.)

    derive('tc', ('distance', 'highest', 'lowest'), concentration)
    derive('fra', ('area',), areal_factor)
    derive('corrected', ('pd', 'fra', 'ccc'), lambda pd, fra, ccc: pd * fra * (1. + ccc / 100.))
    derive('id', ('corrected',), lambda pd: pd / 24.)
    derive('fa', ('tc', 'torrentiality'), intensity_factor)
    derive('intensity', ('id', 'fa'), lambda daily, fa: daily * fa)
    derive('computed_rainfall', ('intensity', 'tc'), lambda i, tc: i * tc)
    derive('kt', ('tc',), uniformity)
    derive('p0_corrected', ('p0', 'beta', 'ft'), lambda p0, beta, ft: p0 * beta * ft)
    derive('c', ('corrected', 'p0_corrected'), estimated_runoff_coefficient)

    try:
        t = period_number(period)
    except ValueError as error:
        t = None
        errors['period'] = str(error)

    flow = None
    if values['area'] is not None and values['area'] > 50:
        errors['area_limit'] = 'El Método racional 5.2-IC se limita a cuencas de hasta 50 km².'
    elif t is not None and all(values[k] is not None for k in ('c', 'intensity', 'area', 'kt')):
        try:
            operands = [values[k] for k in ('c', 'intensity', 'area', 'kt')]
            if native is not None:
                # Match rational_inputs._discharge_with_displayed_inputs.
                operands = [value if exact_area and i == 2 else float(f'{value:.2f}')
                            for i, value in enumerate(operands)]
            q = math.prod(operands) / 3.6
            if math.isfinite(q) and q >= 0:
                flow = q
            else:
                errors['flow'] = 'El caudal calculado no es finito.'
        except (ValueError, ArithmeticError):
            errors['flow'] = 'El caudal calculado no es finito.'
    return ManualResult(values, origins, errors, flow, t)
