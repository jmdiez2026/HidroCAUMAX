"""Compare design-event runoff depths without changing the rational method.

The SCS-MOPU event equation follows the user's M5 Escorrentía class material:
E = 0 for P <= P0; otherwise E = (P - P0)^2 / (P + 4 P0).
"""

from dataclasses import dataclass
import math


# Condition II uses the basic Po from the raster or manual entry, before βm and FT.
# Convert from that same base for each selection, never from a previous Po-I/III.
MOISTURE_OPTIONS = (
    ('normal', 'Normal Po-II', 1.0),
    ('dry', 'Suelo seco Po -I', 2.4191),
    ('wet', 'Suelo húmedo Po-III', 0.4417),
)


def antecedent_threshold_mm(basic_po_mm, moisture):
    """Scale uncorrected Po only for SCS-MOPU, preserving full precision."""
    try:
        basic = float(basic_po_mm)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Falta el umbral básico Po.') from None
    if isinstance(basic_po_mm, bool) or not math.isfinite(basic) or basic < 0:
        raise ValueError('El umbral básico Po no es válido.')
    for key, _, factor in MOISTURE_OPTIONS:
        if key == moisture:
            effective = basic * factor
            if not math.isfinite(effective):
                raise ValueError('El umbral de escorrentía no es finito.')
            return effective
    raise ValueError('Condición de humedad antecedente desconocida.')


def scs_runoff_depth(rainfall_mm, threshold_mm):
    """Return SCS-MOPU runoff depth for one cumulative rainfall depth."""
    values = (rainfall_mm, threshold_mm)
    if any(isinstance(value, bool) for value in values):
        raise ValueError('Los datos de escorrentía deben ser numéricos.')
    try:
        rainfall, threshold = (float(value) for value in values)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Faltan datos válidos para calcular la escorrentía SCS-MOPU.')
    if (not math.isfinite(rainfall) or not math.isfinite(threshold)
            or rainfall < 0 or threshold < 0):
        raise ValueError('Los datos de escorrentía están fuera de los límites válidos.')
    runoff = (0.0 if rainfall <= threshold else
              (rainfall - threshold) ** 2 / (rainfall + 4.0 * threshold))
    if not math.isfinite(runoff):
        raise ValueError('El resultado de escorrentía no es finito.')
    return runoff


def scs_interval_runoff(cumulative_rainfall_mm, threshold_mm):
    """Return incremental runoff from successive cumulative SCS-MOPU depths.

    Each block's result is E(sum P through block i) - E(sum P through i-1),
    rather than applying the event equation independently to each block.
    Therefore all increments sum to the event runoff for the complete storm.
    """
    try:
        cumulative = tuple(cumulative_rainfall_mm)
    except TypeError:
        raise ValueError('Se requiere una secuencia de precipitación acumulada.')
    # Validate the effective Po even for an empty sequence.
    scs_runoff_depth(0.0, threshold_mm)
    runoff = []
    previous_rainfall = 0.0
    previous_runoff = 0.0
    for value in cumulative:
        try:
            current_rainfall = float(value) if not isinstance(value, bool) else math.nan
        except (TypeError, ValueError, OverflowError):
            raise ValueError('La precipitación acumulada debe ser finita y no decreciente.')
        if not math.isfinite(current_rainfall) or current_rainfall < previous_rainfall:
            raise ValueError('La precipitación acumulada debe ser finita y no decreciente.')
        current_runoff = scs_runoff_depth(current_rainfall, threshold_mm)
        increment = current_runoff - previous_runoff
        if increment < -1e-12:
            raise ValueError('La escorrentía acumulada SCS-MOPU no puede disminuir.')
        runoff.append(max(0.0, increment))
        previous_rainfall = current_rainfall
        previous_runoff = current_runoff
    return tuple(runoff)


@dataclass(frozen=True)
class StormRunoff:
    """One SCS-MOPU dataset shared by the graph, table, summary and Excel."""

    threshold_mm: float
    rainfall_mm: float
    incremental_mm: tuple[float, ...]
    cumulative_mm: tuple[float, ...]
    interval_coefficients: tuple[float, ...]
    total_mm: float
    event_coefficient: float
    onset_index: int | None
    onset_minutes: float | None


def storm_runoff(blocks, threshold_mm):
    """Evaluate runoff for the actual storm duration, including custom D.

    Onset is the start of the first interval with strictly positive runoff.
    No within-interval threshold-crossing time is estimated.
    """
    blocks = tuple(blocks)
    if not blocks:
        raise ValueError('No hay intervalos de precipitación para calcular la escorrentía.')
    increments = scs_interval_runoff((row.cumulative_mm for row in blocks), threshold_mm)
    cumulative = tuple(scs_runoff_depth(row.cumulative_mm, threshold_mm) for row in blocks)
    coefficients = tuple(increment / row.depth_mm
                         if increment > 0 and row.depth_mm > 0 else 0.0
                         for row, increment in zip(blocks, increments))
    onset = next((index for index, value in enumerate(increments) if value > 0), None)
    rainfall = float(blocks[-1].cumulative_mm)
    total = cumulative[-1]
    return StormRunoff(float(threshold_mm), rainfall, increments, cumulative,
                       coefficients, total, total / rainfall if rainfall > 0 else 0.0,
                       onset, blocks[onset].start_minutes if onset is not None else None)


@dataclass(frozen=True)
class RunoffComparison:
    rainfall_mm: float
    rational_coefficient: float
    threshold_mm: float
    rational_runoff_mm: float
    scs_runoff_mm: float
    scs_event_coefficient: float
    difference_mm: float


def compare_runoff_depths(rainfall_mm, rational_coefficient, threshold_mm):
    """Return Rational C·P and SCS-MOPU depths for the same P and P0.

    P is inferred from the rational IDF at Tc; P0 is the basic, uncorrected
    threshold captured from the accepted native rational calculation.
    """
    values = (rainfall_mm, rational_coefficient, threshold_mm)
    if any(isinstance(value, bool) for value in values):
        raise ValueError('Los datos de escorrentía deben ser numéricos.')
    try:
        rainfall, coefficient, threshold = (float(value) for value in values)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Faltan datos válidos para comparar la escorrentía.')
    if (not all(math.isfinite(value) for value in (rainfall, coefficient, threshold))
            or rainfall <= 0 or coefficient < 0 or threshold < 0):
        raise ValueError('Los datos de escorrentía están fuera de los límites válidos.')

    rational_runoff = coefficient * rainfall
    scs_runoff = scs_runoff_depth(rainfall, threshold)
    if not all(math.isfinite(value) for value in (rational_runoff, scs_runoff)):
        raise ValueError('El resultado de escorrentía no es finito.')
    return RunoffComparison(
        rainfall, coefficient, threshold, rational_runoff, scs_runoff,
        scs_runoff / rainfall, rational_runoff - scs_runoff)
