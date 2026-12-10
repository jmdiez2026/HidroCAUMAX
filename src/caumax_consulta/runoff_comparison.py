"""Compare design-event runoff depths without changing the rational method.

The SCS-MOPU event equation follows the user's M5 Escorrentía class material:
E = 0 for P <= P0; otherwise E = (P - P0)^2 / (P + 4 P0).
"""

from dataclasses import dataclass
import math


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

    P is inferred from the rational IDF at Tc; P0 is the corrected threshold
    captured from the accepted native rational calculation.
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
    scs_runoff = (0.0 if rainfall <= threshold else
                  (rainfall - threshold) ** 2 / (rainfall + 4.0 * threshold))
    if not all(math.isfinite(value) for value in (rational_runoff, scs_runoff)):
        raise ValueError('El resultado de escorrentía no es finito.')
    return RunoffComparison(
        rainfall, coefficient, threshold, rational_runoff, scs_runoff,
        scs_runoff / rainfall, rational_runoff - scs_runoff)
