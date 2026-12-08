"""Portable, finite design-storm inputs and presentation preferences."""

from collections.abc import Mapping
import math
import re

from .rational_storm_inputs import STORM_INPUT_KEYS
from .storm_blocks import MAX_BLOCKS, PATTERN_IDS


_CONTROL_KEYS = {'version', 'block_count', 'block_minutes', 'pattern', 'labels',
                 'grid', 'show_accumulated', 'ordinate', 'idf_style', 'block_style'}


def normalise_controls(value):
    if not isinstance(value, Mapping) or set(value) != _CONTROL_KEYS:
        raise ValueError('La configuración de Aguacero Bloques no es válida.')
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('La versión de Aguacero Bloques no es compatible.')
    count, minutes, pattern = value['block_count'], value['block_minutes'], value['pattern']
    if type(count) is not int or not 1 <= count <= MAX_BLOCKS:
        raise ValueError('El número de bloques guardado no es válido.')
    if (type(minutes) not in (int, float) or not math.isfinite(minutes)
            or not .01 <= minutes <= 1440 or abs(minutes - round(minutes, 2)) > 1e-8):
        raise ValueError('La duración de bloque guardada no es válida.')
    if pattern not in PATTERN_IDS:
        raise ValueError('El patrón temporal guardado no es válido.')
    # A draft N×dt outside the calculation domain is retained like any other
    # visible input. The widget reports it and exports no stale result; it
    # must not make an otherwise valid basin application impossible to save.
    result = dict(version=1, block_count=count, block_minutes=float(minutes), pattern=pattern)
    for key in ('labels', 'grid', 'show_accumulated'):
        if type(value[key]) is not bool:
            raise ValueError('Una casilla de Aguacero Bloques no es válida.')
        result[key] = value[key]
    if value['ordinate'] not in ('precipitation', 'intensity'):
        raise ValueError('La variable del pluviograma no es válida.')
    result['ordinate'] = value['ordinate']
    for key in ('idf_style', 'block_style'):
        style = value[key]
        if not isinstance(style, Mapping) or set(style) != {'color', 'width', 'line_style'}:
            raise ValueError('El formato de una gráfica del aguacero no es válido.')
        if not isinstance(style['color'], str) or not re.fullmatch(r'#[0-9A-Fa-f]{6}', style['color']):
            raise ValueError('El color de una gráfica del aguacero no es válido.')
        width = style['width']
        if type(width) not in (int, float) or not math.isfinite(width) or not .5 <= width <= 6:
            raise ValueError('El grosor de una gráfica del aguacero no es válido.')
        if style['line_style'] not in ('solid', 'dashed', 'dotted'):
            raise ValueError('El tipo de línea del aguacero no es válido.')
        result[key] = dict(color=style['color'], width=float(width), line_style=style['line_style'])
    return result


def normalise_storm_state(value):
    if not isinstance(value, Mapping) or set(value) != {'version', 'controls', 'inputs'}:
        raise ValueError('El estado de Aguacero Bloques no es válido.')
    if type(value['version']) is not int or value['version'] != 1:
        raise ValueError('La versión del estado de Aguacero Bloques no es compatible.')
    inputs = value['inputs']
    if inputs is not None:
        if not isinstance(inputs, Mapping) or set(inputs) != set(STORM_INPUT_KEYS):
            raise ValueError('Faltan entradas del Método Racional para el aguacero.')
        checked = {}
        for key in STORM_INPUT_KEYS:
            number = inputs[key]
            if number is not None and (type(number) not in (int, float) or not math.isfinite(number)):
                raise ValueError('Una entrada guardada del aguacero no es finita.')
            # Preserve a missing/out-of-domain native input as such. The
            # calculation reports it; neither persistence nor display invents
            # a replacement from the rainfall analysis or a climate source.
            checked[key] = None if number is None else float(number)
        inputs = checked
    return dict(version=1, controls=normalise_controls(value['controls']), inputs=inputs)
