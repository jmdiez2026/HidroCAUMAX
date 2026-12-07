"""Summarize every offered terrain raster on the active basin without exporting it."""
from dataclasses import dataclass
from html import escape

import numpy as np

from . import basin
from .native_decimal import format_decimal
from .terrain_raster_products import (FLOW_DIRECTIONS, LANDFORMS, PANEL_PRODUCTS, PRODUCTS,
                                      _compute_block, _mask, _origin, _window)


@dataclass
class _Statistics:
    count: int = 0
    total: float = 0.
    minimum: float = float('inf')
    maximum: float = -float('inf')

    def add(self, values):
        if values.size:
            self.count += values.size
            self.total += float(np.sum(values, dtype=np.float64))
            self.minimum = min(self.minimum, float(values.min()))
            self.maximum = max(self.maximum, float(values.max()))

    @property
    def mean(self):
        return self.total / self.count


_STEEP_SLOPE_PERCENT = 20


def interpret_terrain_rasters(task, analysis, dem_path, direction_path):
    """Use the same cell values and basin mask as the GeoTIFF tools."""
    cancelled = task.isCanceled
    basin._check_cancel(cancelled)
    dem = basin._open_raster(dem_path, 'MDT')
    transform, window = _window(dem, analysis)
    left, top, width, height = window
    crs = dem.GetProjectionRef()
    directions = None
    errors = {}
    try:
        directions = basin._open_raster(direction_path, 'direcciones D8')
        basin._aligned(directions, dem, same_dimensions=False)
    except (RuntimeError, ValueError) as error:
        errors.update(dict.fromkeys(('slope', 'direction', 'accumulation'), str(error)))

    stats = {key: _Statistics() for key in PANEL_PRODUCTS}
    codes = np.zeros(129, dtype=np.int64)
    forms = np.zeros(11, dtype=np.int64)
    steep = low_positions = 0
    accumulation = None
    slope_by_flow = flow_weight = 0.
    if 'accumulation' not in errors:
        try:
            active = _mask(_origin(transform, left, top), width, height, crs, analysis)
            accumulation = _compute_block('accumulation', dem, directions, transform, window, active, cancelled)
        except (MemoryError, RuntimeError, ValueError) as error:
            errors['accumulation'] = str(error) or 'Memoria insuficiente para la malla activa.'
        finally:
            active = None

    completed = 0
    total = ((width + 1023) // 1024) * ((height + 511) // 512)
    for row in range(0, height, 512):
        for col in range(0, width, 1024):
            basin._check_cancel(cancelled)
            x, y = left + col, top + row
            cols, rows = min(width - col, 1024), min(height - row, 512)
            inside = _mask(_origin(transform, x, y), cols, rows, crs, analysis)
            if inside.any():
                for key in PANEL_PRODUCTS:
                    if key in errors:
                        continue
                    try:
                        if key == 'accumulation':
                            values = accumulation[row:row + rows, col:col + cols]
                        else:
                            values = _compute_block(key, dem, directions, transform,
                                (x, y, cols, rows), inside, cancelled)
                    except (MemoryError, RuntimeError, ValueError) as error:
                        errors[key] = str(error) or 'Memoria insuficiente para la malla activa.'
                        continue
                    samples = values[np.isfinite(values)]
                    stats[key].add(samples)
                    if key == 'slope':
                        steep += int(np.count_nonzero(samples >= _STEEP_SLOPE_PERCENT))
                        if accumulation is not None:
                            weights = accumulation[row:row + rows, col:col + cols]
                            joint = np.isfinite(values) & np.isfinite(weights)
                            flow_weight += float(weights[joint].sum())
                            slope_by_flow += float(np.dot(values[joint], weights[joint]))
                    elif key == 'tpi':
                        low_positions += int(np.count_nonzero(samples < 0))
                    elif key == 'geomorphons':
                        forms += np.bincount(samples.astype(np.intp), minlength=len(forms))
                    elif key == 'direction':
                        codes += np.bincount(samples.astype(np.intp), minlength=len(codes))
            completed += 1
            task.setProgress(100. * completed / total)
    basin._check_cancel(cancelled)
    weighted_slope = slope_by_flow / flow_weight if flow_weight else None
    return _interpretation(stats, codes, forms, steep, low_positions, weighted_slope, errors)


def _interpretation(stats, codes, forms, steep, low_positions, weighted_slope, errors):
    def number(value):
        return format_decimal(value, '.1f')

    def share(count, total):
        return number(100. * count / total) + ' %'

    present = {key for key, tally in stats.items() if tally.count and key not in errors}
    if not present:
        return '<b>Interpretación conjunta</b><br>Sin celdas válidas para interpretar los rásteres de la cuenca.'
    missing = ', '.join(PRODUCTS[key].title for key in PANEL_PRODUCTS if key not in present)

    terrain = []
    if 'slope' in present:
        terrain.append(f'Pendiente D8 media de {number(stats["slope"].mean)} % y '
                       f'{share(steep, stats["slope"].count)} de celdas con ≥ {_STEEP_SLOPE_PERCENT} %')
    if 'tri' in present:
        terrain.append(f'TRI medio de {number(stats["tri"].mean)} m')
    if 'geomorphons' in present:
        leading = sorted((i for i in range(1, len(forms)) if forms[i]), key=lambda i: -forms[i])[:2]
        terrain.append('Formas dominantes ' + ' y '.join(
            f'{LANDFORMS[i - 1].lower()} ({share(forms[i], stats["geomorphons"].count)})' for i in leading))
    if 'hillshade' in present:
        shade = stats['hillshade']
        terrain.append(f'El sombreado ({shade.minimum:g}–{shade.maximum:g} de 255) ayuda a seguir lomos y vaguadas')

    runoff = []
    if 'direction' in present:
        destinations = {code: count for code, count in enumerate(codes) if code and count}
        if destinations:
            dominant = max(destinations, key=destinations.get)
            runoff.append(f'La dirección D8 más frecuente es {FLOW_DIRECTIONS[dominant].lower()} '
                          f'({share(destinations[dominant], sum(destinations.values()))} de celdas con salida).')
    if 'accumulation' in present:
        runoff.append(f'La mayor acumulación reúne {int(stats["accumulation"].maximum):,} celdas.'.replace(',', ' '))
    runoff.append('Revisa los sectores donde confluyen aportes ante lluvia intensa y cruza el relieve con el umbral de escorrentía.')

    drought = 'Compara la persistencia de humedad en fondos, laderas y crestas con el suelo observado en campo.'
    if 'tpi' in present and low_positions:
        drought = (f'El {share(low_positions, stats["tpi"].count)} de celdas tiene TPI negativo. '
                   'Comprueba si las posiciones bajas y las vaguadas concentran o conservan humedad, según el suelo.')
    elif 'tpi' in present:
        drought = ('El TPI carece de posiciones bajas entre las celdas válidas de esta malla. '
                   'Contrasta la humedad del suelo y los fondos reconocidos en campo.')

    erosion = 'Compara las laderas fuertes con las vías que concentran el agua y localiza las conexiones con el cauce.'
    restoration = ('Valora recuperar la cobertura en laderas conectadas con el cauce y conservar la vegetación de ribera '
                   'y las zonas de retención.')
    if weighted_slope is not None and 'slope' in present and 'accumulation' in present:
        erosion = (f'La pendiente media ponderada por la acumulación es {number(weighted_slope)} %. '
                   'Revisa dónde coinciden pendientes fuertes, aportes concentrados y suelo expuesto.')
        if weighted_slope > stats['slope'].mean:
            restoration = ('La pendiente media aumenta al ponderarla por los aportes. Revisa primero los tramos '
                           'empinados que concentran agua y sus conexiones con las laderas antes de valorar actuaciones.')
    paragraphs = [
        '<b>Interpretación conjunta</b>',
        '<b>Relieve.</b> ' + '. '.join(terrain) + '.' if terrain else '',
        '<b>Crecidas.</b> ' + ' '.join(runoff),
        '<b>Sequía.</b> ' + drought,
        '<b>Incendios.</b> Las laderas fuertes conectadas con vaguadas merecen atención especial tras un incendio. Contrasta combustible, viento y severidad de la quema antes de valorar propagación y respuesta.',
        '<b>Erosión.</b> ' + erosion,
        '<b>Restauración hidrológico-forestal.</b> ' + restoration,
    ]
    if missing:
        paragraphs.append('<b>Cobertura parcial.</b> Fuera de la interpretación por falta de datos o de cálculo: ' + escape(missing) + '.')
    return '<br>'.join(line for line in paragraphs if line)
