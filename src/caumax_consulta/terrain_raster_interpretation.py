"""Summarize the terrain and flow of the active basin without exporting rasters."""
from dataclasses import dataclass

import numpy as np

from . import basin
from .native_decimal import format_decimal
from .terrain_raster_products import (FLOW_DIRECTIONS, LANDFORMS,
                                      _compute_block, _mask, _origin, _window)


@dataclass
class _Statistics:
    count: int = 0
    total: float = 0.

    def add(self, values):
        if values.size:
            self.count += values.size
            self.total += float(np.sum(values, dtype=np.float64))

    @property
    def mean(self):
        return self.total / self.count


_STEEP_SLOPE_PERCENT = 20
_SUMMARY_PRODUCTS = ('slope', 'tri', 'tpi', 'geomorphons', 'direction')


def interpret_terrain_rasters(task, analysis, dem_path, direction_path):
    """Use the same cell values and basin mask as the GeoTIFF tools."""
    cancelled = task.isCanceled
    basin._check_cancel(cancelled)
    dem = basin._open_raster(dem_path, 'MDT')
    transform, window = _window(dem, analysis)
    left, top, width, height = window
    crs = dem.GetProjectionRef()
    directions = None
    unavailable = set()
    try:
        directions = basin._open_raster(direction_path, 'direcciones D8')
        basin._aligned(directions, dem, same_dimensions=False)
    except (RuntimeError, ValueError):
        unavailable.update(('slope', 'direction'))

    stats = {key: _Statistics() for key in _SUMMARY_PRODUCTS}
    codes = np.zeros(129, dtype=np.int64)
    forms = np.zeros(11, dtype=np.int64)
    steep = low_positions = 0
    completed = 0
    total = ((width + 1023) // 1024) * ((height + 511) // 512)
    for row in range(0, height, 512):
        for col in range(0, width, 1024):
            basin._check_cancel(cancelled)
            x, y = left + col, top + row
            cols, rows = min(width - col, 1024), min(height - row, 512)
            inside = _mask(_origin(transform, x, y), cols, rows, crs, analysis)
            if inside.any():
                for key in _SUMMARY_PRODUCTS:
                    if key in unavailable:
                        continue
                    try:
                        values = _compute_block(key, dem, directions, transform,
                            (x, y, cols, rows), inside, cancelled)
                    except (MemoryError, RuntimeError, ValueError):
                        unavailable.add(key)
                        continue
                    samples = values[np.isfinite(values)]
                    stats[key].add(samples)
                    if key == 'slope':
                        steep += int(np.count_nonzero(samples >= _STEEP_SLOPE_PERCENT))
                    elif key == 'tpi':
                        low_positions += int(np.count_nonzero(samples < 0))
                    elif key == 'geomorphons':
                        forms += np.bincount(samples.astype(np.intp), minlength=len(forms))
                    elif key == 'direction':
                        codes += np.bincount(samples.astype(np.intp), minlength=len(codes))
            completed += 1
            task.setProgress(100. * completed / total)
    basin._check_cancel(cancelled)
    return _interpretation(stats, codes, forms, steep, low_positions, unavailable)


def _interpretation(stats, codes, forms, steep, low_positions, unavailable):
    def number(value):
        return format_decimal(value, '.1f')

    def share(count, total):
        return number(100. * count / total) + ' %'

    present = {key for key, tally in stats.items() if tally.count and key not in unavailable}

    relief = []
    if 'slope' in present:
        relief.append(f'Pendiente media de {number(stats["slope"].mean)} % y '
                      f'{share(steep, stats["slope"].count)} de celdas con ≥ {_STEEP_SLOPE_PERCENT} %.')
    if 'tri' in present:
        relief.append(f'TRI medio de {number(stats["tri"].mean)} m.')
    lines = []
    if relief:
        lines.append(' '.join(relief))
    if 'geomorphons' in present:
        leading = sorted((i for i in range(1, len(forms)) if forms[i]), key=lambda i: -forms[i])[:2]
        labels = [f'{LANDFORMS[i - 1].lower()} ({share(forms[i], stats["geomorphons"].count)})' for i in leading]
        if labels:
            heading = 'Forma dominante' if len(labels) == 1 else 'Formas dominantes'
            lines.append(f'{heading} ' + ' y '.join(labels) + '.')
    if 'direction' in present:
        destinations = codes[1:]
        total = int(destinations.sum())
        if total:
            dominant = int(destinations.argmax()) + 1
            lines.append(f'La dirección de flujo D8 más frecuente es {FLOW_DIRECTIONS[dominant].lower()} '
                         f'({share(codes[dominant], total)} de celdas con salida).')
    if 'tpi' in present:
        lines.append(f'El {share(low_positions, stats["tpi"].count)} de celdas tiene TPI negativo.')
    return '\n'.join(lines) if lines else 'Sin celdas válidas para resumir la cuenca.'
