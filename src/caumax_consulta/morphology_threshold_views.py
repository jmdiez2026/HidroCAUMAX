"""Threshold selections for width sections, landforms and official stream units."""
from dataclasses import dataclass
import math

import numpy as np

from .morphology_geomorphons import GEOMORPHONS
from .pfafstetter import METRICS, MODE


_UNITS = {
    'Dimensiones': {'Anchura (m)': 'm', 'Anchura (km)': 'km'},
    GEOMORPHONS: {'Área (ha)': 'ha', 'Área (m²)': 'm²', '% válido': '%'},
    MODE: dict(zip(METRICS, ('ha', '%', 'm'))),
}


@dataclass(frozen=True)
class ViewThreshold:
    indices: tuple[int, ...]
    mask: np.ndarray | None
    summary: str


def view_threshold_unit(mode, metric):
    """Return the unit of the displayed comparison; other views handle their own."""
    return _UNITS.get(mode, {}).get(metric)


def select_view_threshold(data, field, mode, metric, value):
    """Select rows by the actual width, class area or clipped official measure."""
    from .morphology_charts import fmt

    unit = view_threshold_unit(mode, metric)
    if unit is None or not math.isfinite(value) or value < 0:
        raise ValueError('El umbral debe ser un valor finito y no negativo en la unidad de la gráfica.')

    if mode == 'Dimensiones':
        widths = np.array([section[1] for section in data.sections], dtype=float)
        values = widths / 1000 if unit == 'km' else widths
        valid = np.isfinite(values) & (values >= 0)
        label = 'secciones transversales'
    elif mode == GEOMORPHONS:
        if field is None or not field.valid_m2:
            return ViewThreshold((), None, 'No hay formas del relieve con superficie válida.')
        areas = np.asarray(field.area, dtype=float)
        values = areas / 1e4 if unit == 'ha' else (100 * areas / field.valid_m2 if unit == '%' else areas)
        valid = np.isfinite(values) & (values > 0)
        label = 'formas presentes'
    else:
        records = data.official.rows if data.official is not None else ()
        if unit == 'm':
            values = np.array([row.length_m for row in records], dtype=float)
            label = 'filas con cauce interior'
        else:
            interior = np.array([row.inside_m2 for row in records], dtype=float)
            if unit == '%':
                values = 100 * interior / data.area if data.area > 0 else np.full(interior.shape, np.nan)
            else:
                values = interior / 1e4
            label = 'filas con superficie interior'
        valid = np.isfinite(values) & (values > 0)

    selected = valid & (values >= value)
    indices = tuple(np.flatnonzero(selected).tolist())
    population = int(np.count_nonzero(valid))
    summary = f'{len(indices)} de {population} {label} con valor ≥ {fmt(value, 6)} {unit}'
    if mode == GEOMORPHONS:
        area = float(areas[selected].sum())
        mask = np.isin(field.image, np.flatnonzero(selected) + 1)
        summary += f' · {fmt(area / 1e4, 6)} ha · {fmt(100 * area / field.valid_m2, 2)} % del área válida'
    else:
        mask = None
        if indices:
            low, high = float(values[selected].min()), float(values[selected].max())
            interval = fmt(low, 6) if low == high else f'{fmt(low, 6)}–{fmt(high, 6)}'
            summary += f' · valores seleccionados {interval} {unit}'
    return ViewThreshold(indices, mask, summary)
