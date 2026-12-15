"""Paired index statistics for the basin and the requested satellite footprint."""
import csv
import math
from pathlib import Path

import numpy as np


def _threshold(value):
    threshold = float(value)
    if not 0 <= threshold <= 2:
        raise ValueError('El umbral de cambio debe estar entre 0 y 2.')
    return threshold


def _counts(delta, threshold):
    # Subtracting two Float32 indices, e.g. 0.3 - 0.2, can put equality just
    # above the requested decimal threshold. At zero keep every nonzero change.
    precision = float(np.finfo(delta.dtype).eps) if delta.dtype.kind == 'f' else 0.
    limit = threshold + precision if threshold else 0.
    return int(np.count_nonzero(delta > limit)), int(np.count_nonzero(delta < -limit))


def _classified(summary, threshold, gain, loss):
    result = dict(summary, threshold=threshold)
    count = summary['valid_cells']
    hectares = summary['pixel_m2'] / 10000
    for key, n in (('gain', gain), ('stable', count - gain - loss), ('loss', loss)):
        result[key + '_ha'] = n * hectares
        result[key + '_pct'] = 100 * n / count if count else None
    return result


def reclassify(summary, values, threshold):
    """Recount an unsorted vector of valid B − A samples without changing its summary."""
    delta = np.asarray(values)
    if delta.ndim != 1 or delta.size != summary['valid_cells'] or delta.dtype.kind not in 'iuf':
        raise ValueError('Se necesita una diferencia por cada píxel común válido.')
    if delta.size and not (-2 <= delta.min() and delta.max() <= 2):
        raise ValueError('La diferencia de índices debe estar entre −2 y 2.')
    threshold = _threshold(threshold)
    return _classified(summary, threshold, *_counts(delta, threshold))


def summarize(a, b, mask, pixel_m2, threshold):
    """Compare B minus A within one zone. Class percentages use common pixels only."""
    pixel_m2, threshold = float(pixel_m2), _threshold(threshold)
    if not math.isfinite(pixel_m2) or pixel_m2 <= 0:
        raise ValueError('La superficie del píxel debe ser positiva.')
    zone = np.asarray(np.ma.filled(mask, False), dtype=bool)
    images = np.asanyarray(a), np.asanyarray(b)
    if zone.ndim != 2 or any(im.shape != zone.shape or im.dtype.kind not in 'iuf' for im in images):
        raise ValueError('Se necesitan dos índices y una máscara en la misma malla bidimensional.')

    dtype = np.result_type(np.float32, *images)
    cells = int(np.count_nonzero(zone))
    count = gain = loss = 0
    sum_a = sum_b = 0.
    # Bound temporary copies even for a 12-million-pixel download.
    for row in range(0, zone.shape[0], 128):
        block = slice(row, row + 128)
        valid = zone[block].copy()
        for im in images:
            data = np.ma.getdata(im[block])
            valid &= (data >= -1) & (data <= 1)
            if np.ma.isMaskedArray(im):
                valid &= ~np.ma.getmaskarray(im[block])
        first, second = (np.ma.getdata(im[block])[valid] for im in images)
        delta = np.subtract(second, first, dtype=dtype)
        count += delta.size
        sum_a += float(first.sum(dtype=np.float64))
        sum_b += float(second.sum(dtype=np.float64))
        up, down = _counts(delta, threshold)
        gain += up
        loss += down

    hectares = pixel_m2 / 10000
    result = dict(pixel_m2=pixel_m2, cells=cells, zone_ha=cells * hectares,
                  valid_cells=count, valid_ha=count * hectares,
                  valid_pct=100 * count / cells if cells else 0.,
                  mean_a=sum_a / count if count else None,
                  mean_b=sum_b / count if count else None,
                  change=(sum_b - sum_a) / count if count else None)
    return _classified(result, threshold, gain, loss)


_COLUMNS = (
    ('threshold', 'Umbral absoluto'), ('pixel_m2', 'Píxel (m²)'),
    ('cells', 'Píxeles de la zona'), ('zone_ha', 'Zona en la malla (ha)'),
    ('valid_cells', 'Píxeles comunes válidos'), ('valid_ha', 'Superficie válida común (ha)'),
    ('valid_pct', 'Cobertura común (%)'), ('mean_a', 'Media A'), ('mean_b', 'Media B'),
    ('change', 'Cambio medio B − A'), ('gain_ha', 'Aumento (ha)'), ('gain_pct', 'Aumento (%)'),
    ('stable_ha', 'Estable (ha)'), ('stable_pct', 'Estable (%)'),
    ('loss_ha', 'Descenso (ha)'), ('loss_pct', 'Descenso (%)'),
)


def write_csv(path, zones, variable, day_a, day_b):
    """Write one row per named zone, leaving unavailable metrics blank."""
    def number(value):
        if isinstance(value, float):
            return f'{value:.6f}'.replace('.', ',')
        return value

    with Path(path).open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream, delimiter=';')
        writer.writerow(['Zona', 'Índice', 'Fecha A', 'Fecha B', *(title for _, title in _COLUMNS)])
        for name, stats in zones.items():
            writer.writerow([name, variable, day_a, day_b, *(number(stats[key]) for key, _ in _COLUMNS)])
