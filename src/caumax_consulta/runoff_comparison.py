"""Compare design-event runoff depths without changing the rational method.

The SCS-MOPU event equation follows the user's M5 Escorrentía class material:
E = 0 for P <= P0; otherwise E = (P - P0)^2 / (P + 4 P0).
"""

from dataclasses import dataclass
import math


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
    # Validate the basic Po even for an empty sequence.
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
