"""Pure generic IDF and design-storm blocks.

The IDF uses the Fa expression in Norma 5.2-IC, section 2.2.2.  The patterns
are based on HidroMet-ESP, with a left-first central peak for both parities.
A, Pd, Tc and I1/Id are the supplied storm inputs; this module neither looks
up rainfall nor modifies a native calculation.
The selected duration is Tc or a separate duration in hours.  N and dt divide
that duration without rounding it.  No regional or climate multiplier is
added.  Legacy calls without a duration mode retain their original N * dt.
"""

from collections.abc import Mapping
from dataclasses import dataclass
import math


SOURCE_URL = 'https://www.boe.es/eli/es/o/2016/02/15/fom298/dof/spa/pdf'
SOURCE_REVISION = '775a79e59786e5466a48d1abfe8a416549c3d8cc'
REFERENCE_IMPLEMENTATION_URL = (
    'https://github.com/jmdiez2026/Hidromet-ESP/blob/' + SOURCE_REVISION
    + '/streamlit_app/design_rainfall_core.js'
)
MAX_DURATION_MINUTES = 1440.0
MAX_BLOCKS = 1440
STANDARD_DURATIONS_MINUTES = (5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 360, 720, 1440)
STORM_PATTERNS = (
    ('alternating', 'Bloques alternos · máximo central'),
    ('early', 'Bloques alternos · máximo al 25 %'),
    ('late', 'Bloques alternos · máximo al 75 %'),
    ('front-loaded', 'Máximo al inicio'),
    ('back-loaded', 'Máximo al final'),
    ('uniform', 'Uniforme'),
)
PATTERN_IDS = tuple(key for key, _label in STORM_PATTERNS)
FORMULA_DESCRIPTION = (
    'Norma 5.2-IC, apartados 2.2.2.1–2.2.2.4: '
    'KA = 1 para A ≤ 1 km²; KA = 1 − log10(A)/15 para A > 1 km². '
    'Id = Pd × KA / 24 (mm/h). Con t en horas y K = I1/Id, '
    'Fa(t) = K^(3.5287 − 2.5287 × t^0.1); I(t) = Id × Fa(t); '
    'P(t) = I(t) × t (mm). Se representa la IDF genérica Fa; '
    'no se calcula Fb ni max(Fa, Fb), porque no se aporta una IDF observada. '
    'La duración D se elige como Tc o como Otra (h), manteniendo D = N × Δt. '
    'Al cambiar N se obtiene Δt = D/N; al cambiar Δt se elige el número entero '
    'de bloques más próximo y se ajusta Δt = D/N sin alterar D. '
    'Para cada i, ΔPi = P(i × Δt) − P((i − 1) × Δt), con P(0) = 0. '
    'Los cinco patrones no uniformes reordenan estos incrementos sin cambiar '
    'su volumen; el uniforme reparte P(D)/N. La intensidad de cada bloque '
    'es ΔPi/(Δt/60). A, Pd, Tc e I1/Id son los datos de entrada del aguacero. '
    'No se aplica ningún multiplicador regional adicional '
    'ni de cambio climático.'
)
MANUAL_FORMULA_DESCRIPTION = (
    'Modo Manual de IC-5.2. Se usa la intensidad diaria efectiva Id-T del '
    'Método racional, incluidas las correcciones y ediciones del usuario. '
    'Pd-T conserva el dato de entrada. La precipitación diaria corregida es 24 × Id-T. '
    'Con t en horas y K = I1/Id, Fa(t) = K^(3.5287 − 2.5287 × t^0.1), '
    'I(t) = Id-T × Fa(t) y P(t) = I(t) × t. La duración D se reparte en '
    'N intervalos de Δt = D/N. Cada incremento de lluvia es la diferencia '
    'entre las precipitaciones acumuladas al final y al inicio del intervalo.'
)


@dataclass(frozen=True)
class StormInputs:
    area_km2: float
    precipitation_mm: float
    concentration_time_h: float
    torrentiality: float
    return_period: float | None = None
    # Native dialogs also supply a display-only daily_intensity_mm_h. Only
    # the explicit manual value replaces the generic Pd × KA / 24 baseline.
    manual_daily_intensity_mm_h: float | None = None

    def rainfall_basis(self):
        ka = areal_factor(self.area_km2)
        if self.manual_daily_intensity_mm_h is not None:
            daily = self.manual_daily_intensity_mm_h
            return ka, _positive(24 * daily, 'La precipitación diaria corregida'), daily
        adjusted = self.precipitation_mm * ka
        return ka, adjusted, _positive(adjusted / 24, 'La intensidad diaria calculada')


@dataclass(frozen=True)
class StormConfig:
    block_count: int = 10
    block_minutes: float = 3.0
    pattern: str = 'alternating'


@dataclass(frozen=True)
class StormDurationConfig:
    """Resolved full-precision duration and subdivision, independent of a UI.

    Pending Tc has no hours, minutes or interval.  A custom duration is
    always explicit; when first selected it can be initialised from Tc.
    """

    duration_mode: str
    duration_hours: float | None
    duration_minutes: float | None
    block_count: int
    block_minutes: float | None
    pattern: str


@dataclass(frozen=True)
class IdfPoint:
    duration_minutes: float
    intensity_mm_h: float
    depth_mm: float
    factor: float


@dataclass(frozen=True)
class StormIncrement:
    index: int
    duration_minutes: float
    depth_mm: float
    cumulative_mm: float
    intensity_mm_h: float


@dataclass(frozen=True)
class StormBlock:
    index: int
    start_minutes: float
    end_minutes: float
    depth_mm: float
    intensity_mm_h: float
    cumulative_mm: float
    increment_index: int | None
    increment_duration_minutes: float | None


@dataclass(frozen=True)
class StormBlocksResult:
    inputs: StormInputs
    config: StormConfig
    duration_minutes: float
    area_factor: float
    daily_intensity_mm_h: float
    adjusted_daily_precipitation_mm: float
    total_depth_mm: float
    average_intensity_mm_h: float
    tc_point: IdfPoint
    idf: tuple[IdfPoint, ...]
    increments: tuple[StormIncrement, ...]
    blocks: tuple[StormBlock, ...]
    peak_block_index: int
    peak_intensity_mm_h: float
    mass_balance_error_mm: float


def _finite(value, label):
    # Native readers pass numbers. Reject textual values and booleans instead
    # of accepting accidental UI strings or silently converting a check box.
    if isinstance(value, (str, bytes, bool)):
        raise ValueError(f'{label} debe ser un número finito.')
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f'{label} debe ser un número finito.') from error
    if not math.isfinite(number):
        raise ValueError(f'{label} debe ser un número finito.')
    return number


def _positive(value, label):
    number = _finite(value, label)
    if number <= 0:
        raise ValueError(f'{label} debe ser mayor que cero.')
    return number


def _duration(minutes):
    minutes = _positive(minutes, 'La duración')
    if minutes > MAX_DURATION_MINUTES:
        raise ValueError('La duración debe ser de 24 horas o menos en esta IDF genérica.')
    return minutes


def _torrentiality(value):
    number = _finite(value, 'El factor de torrencialidad (I1/Id)')
    if number < 1:
        raise ValueError('El factor de torrencialidad (I1/Id) debe ser igual o mayor que 1.')
    return number


def areal_factor(area_km2):
    """Return the Norma 5.2-IC KA for a positive area in square kilometres."""
    area = _positive(area_km2, 'La superficie de la cuenca')
    factor = 1.0 if area <= 1 else 1 - math.log10(area) / 15
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('La superficie no produce un factor de reducción areal positivo.')
    return factor


def factor_at(duration_minutes, torrentiality):
    """Generic Fa, retaining the decimal constants of the published formula."""
    hours = _duration(duration_minutes) / 60
    ratio = _torrentiality(torrentiality)
    try:
        factor = ratio ** (3.5287 - 2.5287 * hours ** 0.1)
    except (ArithmeticError, ValueError) as error:
        raise ValueError('La duración e I1/Id no producen un factor de intensidad finito.') from error
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError('La duración e I1/Id no producen un factor de intensidad finito y positivo.')
    return factor


def intensity_at(duration_minutes, daily_intensity_mm_h, torrentiality):
    """Evaluate the generic IDF at a duration in minutes, returning mm/h."""
    intensity = _positive(daily_intensity_mm_h, 'La intensidad diaria') * factor_at(
        duration_minutes, torrentiality)
    if not math.isfinite(intensity) or intensity <= 0:
        raise ValueError('La intensidad calculada no es finita y positiva.')
    return intensity


def normalise_inputs(values):
    """Validate numeric native fields and return an independent frozen value."""
    if isinstance(values, StormInputs):
        raw = {name: getattr(values, name) for name in StormInputs.__dataclass_fields__}
    elif isinstance(values, Mapping):
        raw = values
    else:
        raise ValueError('Faltan los datos actuales de la cuenca para calcular el aguacero.')
    area = _positive(raw.get('area_km2'), 'La superficie de la cuenca')
    precipitation = _positive(raw.get('precipitation_mm'), 'La precipitación diaria Pd')
    tc = _positive(raw.get('concentration_time_h'), 'El tiempo de concentración Tc(L)')
    if tc > MAX_DURATION_MINUTES / 60:
        raise ValueError('Tc(L) debe ser de 24 horas o menos para representarlo en esta IDF genérica.')
    ratio = _torrentiality(raw.get('torrentiality'))
    areal_factor(area)
    period = raw.get('return_period')
    if period is not None:
        period = _finite(period, 'El periodo de retorno')
        if period <= 1:
            raise ValueError('El periodo de retorno debe ser mayor que un año.')
    manual_daily = raw.get('manual_daily_intensity_mm_h')
    if manual_daily is not None:
        manual_daily = _positive(manual_daily, 'La intensidad diaria del Modo Manual')
    return StormInputs(area, precipitation, tc, ratio, period, manual_daily)


def _block_count(block_count):
    count = _finite(block_count, 'El número de bloques')
    if not count.is_integer() or not 1 <= count <= MAX_BLOCKS:
        raise ValueError('El número de bloques debe ser un entero entre 1 y 1440.')
    return int(count)


def resolve_duration_config(*, concentration_time_h=None, duration_mode='tc',
                            duration_hours=None, block_count=10, block_minutes=None,
                            pattern='alternating', changed='duration'):
    """Resolve Tc/custom D and keep its subdivision at full numeric precision.

    Tc mode uses the supplied current Tc, ignoring any previous saved hours.
    Custom mode retains ``duration_hours`` when Tc changes; its first value
    can be initialised from Tc by passing no hours.  A missing Tc returns a
    pending value, without inventing a duration or rounding a display value.

    Editing N (``changed='block_count'``) or D keeps N and derives dt=D/N.
    Editing dt chooses the nearest valid integer N in [1, MAX_BLOCKS], with
    exact half ties upward, then derives dt=D/N.  Only the subdivision is
    adjusted: a nonpositive, nonfinite or over-24-hour D is always an error.
    """
    if duration_mode not in ('tc', 'custom'):
        raise ValueError('El modo de duración del aguacero no es válido.')
    if changed not in ('duration', 'block_count', 'block_minutes'):
        raise ValueError('El control de duración modificado no es válido.')
    count = _block_count(block_count)
    if pattern not in PATTERN_IDS:
        raise ValueError('El patrón temporal del aguacero no es válido.')
    hours = concentration_time_h if duration_mode == 'tc' else duration_hours
    if hours is None and duration_mode == 'custom':
        hours = concentration_time_h
    if hours is None:
        if duration_mode == 'custom':
            raise ValueError('Indica la duración del aguacero en horas.')
        if changed == 'block_minutes':
            _positive(block_minutes, 'El intervalo Δt')
        return StormDurationConfig(duration_mode, None, None, count, None, pattern)
    hours = _positive(hours, 'La duración en horas')
    duration = _duration(hours * 60)
    if changed == 'block_minutes':
        requested = _positive(block_minutes, 'El intervalo Δt')
        # Compare before dividing so even a subnormal requested interval
        # cannot overflow the ratio used to select the closest valid count.
        if requested >= duration:
            count = 1
        elif requested <= duration / MAX_BLOCKS:
            count = MAX_BLOCKS
        else:
            count = int(math.floor(duration / requested + 0.5))
    minutes = _positive(duration / count, 'El intervalo Δt calculado')
    return StormDurationConfig(duration_mode, hours, duration, count, minutes, pattern)


def _config(block_count, block_minutes, pattern):
    count = _block_count(block_count)
    minutes = _positive(block_minutes, 'El intervalo Δt')
    if pattern not in PATTERN_IDS:
        raise ValueError('El patrón temporal del aguacero no es válido.')
    duration = _duration(count * minutes)
    return StormConfig(count, minutes, pattern), duration


def normalise_config(values=None):
    """Validate a saved configuration; omitted keys use the tab defaults."""
    if values is None:
        values = {}
    elif isinstance(values, StormConfig):
        values = {name: getattr(values, name) for name in StormConfig.__dataclass_fields__}
    if not isinstance(values, Mapping):
        raise ValueError('La configuración del aguacero no es válida.')
    config, _ = _config(values.get('block_count', 10), values.get('block_minutes', 3.0),
                        values.get('pattern', 'alternating'))
    return config


def _sample(duration_minutes, daily_intensity, ratio):
    factor = factor_at(duration_minutes, ratio)
    intensity = daily_intensity * factor
    depth = intensity * (duration_minutes / 60)
    if not all(math.isfinite(value) and value > 0 for value in (intensity, depth)):
        raise ValueError('La IDF no produce intensidades y precipitaciones finitas y positivas.')
    return IdfPoint(duration_minutes, intensity, depth, factor)


def idf_point(inputs, duration_minutes):
    """Sample the same IDF for plotting, without building or changing blocks."""
    values = normalise_inputs(inputs)
    minutes = _duration(duration_minutes)
    _, _, daily_intensity = values.rainfall_basis()
    return _sample(minutes, daily_intensity, values.torrentiality)


def _alternating_positions(count, fraction):
    # At mid-duration choose the interval starting there if N is even.
    # This leaves room for the larger block of each pair before the peak.
    center = count // 2 if fraction == 0.5 else math.ceil(count * fraction) - 1
    positions = [center]
    # Longer side first, left on ties. For a central peak this is always left.
    direction = 1 if count - 1 - center > center else -1
    offset = 1
    while len(positions) < count:
        for sign in (direction, -direction):
            position = center + sign * offset
            if 0 <= position < count:
                positions.append(position)
        offset += 1
    return center, positions


def calculate_storm(inputs, *, block_count=10, block_minutes=3.0, pattern='alternating',
                    duration_mode=None, duration_hours=None):
    """Compute an immutable IDF and storm without changing any input.

    A/Pd/Tc/I1/Id are the supplied storm inputs. Return period is optional
    provenance: supplied Pd corresponds to T.
    With a duration mode, D comes directly from Tc or custom hours and dt=D/N;
    a rounded or stale ``block_minutes`` display cannot change that duration.
    Calls omitting the mode retain the legacy D=N*dt behaviour.
    Results retain floating-point precision; rounding belongs to presentation.
    The 24-hour depth is *not* forced to Pd: the rounded published Fa constants
    are evaluated as written, matching HidroMet-ESP.
    """
    values = normalise_inputs(inputs)
    if duration_mode is None:
        if duration_hours is not None:
            raise ValueError('Selecciona el modo de duración del aguacero.')
        config, duration = _config(block_count, block_minutes, pattern)
    else:
        resolved = resolve_duration_config(
            concentration_time_h=values.concentration_time_h,
            duration_mode=duration_mode, duration_hours=duration_hours,
            block_count=block_count, pattern=pattern)
        config = StormConfig(resolved.block_count, resolved.block_minutes, resolved.pattern)
        duration = resolved.duration_minutes
    ka, adjusted_precipitation, daily_intensity = values.rainfall_basis()
    tc_minutes = values.concentration_time_h * 60
    durations = sorted(set((*STANDARD_DURATIONS_MINUTES, config.block_minutes,
                            duration, tc_minutes)))
    idf = tuple(_sample(minutes, daily_intensity, values.torrentiality) for minutes in durations)
    by_duration = {point.duration_minutes: point for point in idf}
    total = by_duration[duration]
    tc_point = by_duration[tc_minutes]

    increments = []
    previous = 0.0
    for index in range(1, config.block_count + 1):
        minutes = duration if index == config.block_count else index * config.block_minutes
        point = by_duration.get(minutes) or _sample(minutes, daily_intensity, values.torrentiality)
        depth = point.depth_mm - previous
        if not math.isfinite(depth) or depth < 0:
            raise ValueError(
                'La IDF no produce precipitaciones acumuladas crecientes para estos datos. '
                'No se pueden construir bloques no negativos; revisa I1/Id y la duración.')
        increments.append(StormIncrement(index, minutes, depth, point.depth_mm,
                                         point.intensity_mm_h))
        previous = point.depth_mm

    ranked = sorted(increments, key=lambda point: (-point.depth_mm, point.index))
    fraction = 0.25 if pattern == 'early' else 0.75 if pattern == 'late' else 0.5
    center, positions = _alternating_positions(config.block_count, fraction)
    arranged = [None] * config.block_count
    if pattern in ('alternating', 'early', 'late'):
        for position, point in zip(positions, ranked):
            arranged[position] = point
    elif pattern == 'front-loaded':
        arranged = ranked
    elif pattern == 'back-loaded':
        arranged = list(reversed(ranked))

    blocks = []
    cumulative, correction = 0.0, 0.0
    step_hours = config.block_minutes / 60
    for index, point in enumerate(arranged):
        depth = total.depth_mm / config.block_count if point is None else point.depth_mm
        # Compensated running sum keeps the displayed cumulative column in
        # agreement with the independently checked total after reordering.
        adjusted = depth - correction
        next_sum = cumulative + adjusted
        correction = (next_sum - cumulative) - adjusted
        cumulative = next_sum
        block_intensity = depth / step_hours
        if not math.isfinite(block_intensity):
            raise ValueError('La intensidad de un bloque no es finita; revisa los datos.')
        blocks.append(StormBlock(
            index + 1, index * config.block_minutes,
            duration if index + 1 == config.block_count else (index + 1) * config.block_minutes,
            depth, block_intensity, cumulative,
            None if point is None else point.index,
            None if point is None else point.duration_minutes,
        ))
    difference = math.fsum(point.depth_mm for point in blocks) - total.depth_mm
    if abs(difference) > max(total.depth_mm, 1.0) * 1e-12:
        raise ValueError('El reparto temporal no conserva la precipitación total con precisión suficiente.')
    peak_index = (1 if pattern in ('front-loaded', 'uniform') else
                  config.block_count if pattern == 'back-loaded' else center + 1)
    return StormBlocksResult(
        values, config, duration, ka, daily_intensity, adjusted_precipitation,
        total.depth_mm, total.intensity_mm_h, tc_point, idf, tuple(increments),
        tuple(blocks), peak_index, max(point.intensity_mm_h for point in blocks), difference,
    )
