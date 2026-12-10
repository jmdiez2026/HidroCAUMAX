"""Direct runoff of the active block storm using classical SCS/NRCS-CN.

All depths are mm and times minutes. Explicit assumption: P0' = Ia = 0.2 S.
"""
from dataclasses import dataclass
import math

SOURCE_URL = 'https://directives.nrcs.usda.gov/sites/default/files2/1712930818/31754.pdf'
INITIAL_ABSTRACTION_RATIO = 0.2


@dataclass(frozen=True)
class RunoffBlock:
    index: int
    start_minutes: float
    end_minutes: float
    precipitation_mm: float
    precipitation_cumulative_mm: float
    runoff_mm: float
    runoff_cumulative_mm: float
    incremental_coefficient: float | None
    cumulative_coefficient: float | None


@dataclass(frozen=True)
class StormRunoffResult:
    p0_corrected_mm: float
    retention_mm: float
    curve_number: float
    duration_minutes: float
    blocks: tuple[RunoffBlock, ...]
    threshold_time_minutes: float | None
    threshold_block_index: int | None
    precipitation_total_mm: float
    runoff_total_mm: float
    global_coefficient: float | None


def _nonnegative(value, label):
    if isinstance(value, (str, bytes, bool)):
        raise ValueError(f'{label} debe ser un número finito no negativo.')
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f'{label} debe ser un número finito no negativo.') from error
    if not math.isfinite(value) or value < 0:
        raise ValueError(f'{label} debe ser un número finito no negativo.')
    return value


def cumulative_runoff(precipitation_mm, p0_corrected_mm):
    p = _nonnegative(precipitation_mm, 'Precipitación acumulada')
    p0 = _nonnegative(p0_corrected_mm, "P0'")
    if p <= p0:
        return 0.0
    if p0 == 0:
        return p
    excess = p - p0
    # Equivalent to excess²/(excess + 5 P0'), without squaring a large value.
    ratio = excess / p
    return excess * (ratio / (ratio + 5.0 * (p0 / p)))


def calculate_runoff(storm, p0_corrected_mm):
    """Reuse the exact storm chronology. Never reset abstraction per block."""
    p0 = _nonnegative(p0_corrected_mm, "P0'")
    retention = p0 / INITIAL_ABSTRACTION_RATIO
    if not math.isfinite(retention):
        raise ValueError("P0' produce una retención S no finita.")
    cn = 25400.0 / (254.0 + retention)
    if storm is None or not getattr(storm, 'blocks', ()):
        raise ValueError('No hay un aguacero de bloques válido.')
    duration = _nonnegative(storm.duration_minutes, 'Duración del aguacero')
    if duration <= 0:
        raise ValueError('La duración debe ser positiva.')
    rows = []
    previous_p = previous_e = previous_t = 0.0
    threshold_time = 0.0 if p0 == 0 else None
    threshold_block = 1 if p0 == 0 else None
    for index, block in enumerate(storm.blocks, 1):
        start = _nonnegative(block.start_minutes, 'Inicio de intervalo')
        end = _nonnegative(block.end_minutes, 'Fin de intervalo')
        depth = _nonnegative(block.depth_mm, 'Precipitación incremental')
        cumulative = _nonnegative(block.cumulative_mm, 'Precipitación acumulada')
        tolerance = 1e-10 * max(1.0, cumulative)
        if (block.index != index or end <= start
                or not math.isclose(start, previous_t, rel_tol=1e-10, abs_tol=1e-9)
                or not math.isclose(cumulative - previous_p, depth, rel_tol=1e-9, abs_tol=tolerance)):
            raise ValueError('Los intervalos o acumulados del aguacero no son coherentes.')
        cumulative = max(previous_p, cumulative)
        e = max(previous_e, cumulative_runoff(cumulative, p0))
        incremental = e - previous_e
        if incremental > depth + tolerance:
            raise ValueError('La escorrentía incremental supera la lluvia del intervalo.')
        ci = None if depth == 0 else min(1.0, max(0.0, incremental / depth))
        cg = None if cumulative == 0 else min(1.0, max(0.0, e / cumulative))
        if threshold_time is None and cumulative >= p0 and cumulative > previous_p:
            fraction = (p0 - previous_p) / (cumulative - previous_p)
            threshold_time = start + (end - start) * min(1.0, max(0.0, fraction))
            threshold_block = index
        rows.append(RunoffBlock(index, start, end, depth, cumulative, incremental, e, ci, cg))
        previous_p, previous_e, previous_t = cumulative, e, end
    total = _nonnegative(storm.total_depth_mm, 'Precipitación total')
    if (not math.isclose(previous_t, duration, rel_tol=1e-10, abs_tol=1e-9)
            or not math.isclose(previous_p, total, rel_tol=1e-10, abs_tol=1e-9)):
        raise ValueError('El aguacero no conserva su duración o precipitación total.')
    return StormRunoffResult(p0, retention, cn, duration, tuple(rows), threshold_time,
        threshold_block, previous_p, previous_e, rows[-1].cumulative_coefficient)


def normalise_snczi_correction(value):
    """Persist only an explicitly chosen positive correction bound to basin/T."""
    if not isinstance(value, dict) or set(value) != {'version', 'fingerprint', 'period', 'factor'}:
        raise ValueError('La corrección del umbral SNCZI no es válida.')
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Versión de corrección SNCZI incompatible.')
    fingerprint = value['fingerprint']
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(c not in '0123456789abcdef' for c in fingerprint)):
        raise ValueError('Falta la identificación de la cuenca del umbral.')
    period = _nonnegative(value['period'], 'Periodo de retorno')
    factor = _nonnegative(value['factor'], 'Factor corrector total')
    if period <= 1 or factor <= 0:
        raise ValueError('El período y el factor corrector deben ser válidos.')
    return dict(version=1, fingerprint=fingerprint, period=period, factor=factor)
