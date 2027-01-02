"""Portable, finite design-storm inputs and presentation preferences.

    Control version 4 stores the interactive runoff/legend preferences and
    optional antecedent moisture (normal for previously saved sessions).
    Version 3 stores the selected Tc/custom duration without display
    rounding and the optional SCS runoff display. Earlier formats migrate with
    runoff unchecked and the calculation details table expanded by default.
"""

from collections.abc import Mapping
import math
import re

from .rational_storm_inputs import STORM_INPUT_KEYS
from .storm_blocks import MAX_BLOCKS, PATTERN_IDS


DURATION_TC_L10_85 = 'tc_10_85'

_CONTROL_KEYS_V1 = {'version', 'block_count', 'block_minutes', 'pattern', 'labels',
                    'grid', 'show_accumulated', 'ordinate', 'idf_style', 'block_style'}
_TABLE_FLAGS = ('pluviogram_table_expanded', 'idf_table_expanded')
_CONTROL_KEYS_V2 = _CONTROL_KEYS_V1 | {'duration_mode', 'duration_hours', *_TABLE_FLAGS}
_CONTROL_KEYS_V3 = _CONTROL_KEYS_V2 | {'show_scs_runoff'}
_RUNOFF_FLAGS = ('show_runoff_coefficient', 'show_precipitation', 'show_threshold')
_CONTROL_KEYS_V4 = _CONTROL_KEYS_V3 | set(_RUNOFF_FLAGS)


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _positive_number(value):
    return _finite_number(value) and value > 0


def normalise_controls(value):
    """Return independent v4 controls, preserving invalid-domain draft data.

    The calculation owns the positive, <=24-hour restriction.  Persistence
    retains a missing or finite, consistent draft outside that domain so the
    user can correct it; it never invents or shortens an exportable storm.
    """
    if not isinstance(value, Mapping):
        raise ValueError('La configuración de Aguacero Bloques no es válida.')
    version = value.get('version')
    if type(version) is not int or version not in (1, 2, 3, 4):
        raise ValueError('La versión de Aguacero Bloques no es compatible.')
    expected_keys = {1: _CONTROL_KEYS_V1, 2: _CONTROL_KEYS_V2,
                     3: _CONTROL_KEYS_V3, 4: _CONTROL_KEYS_V4}[version]
    if version == 4 and 'antecedent_moisture' in value:
        expected_keys = expected_keys | {'antecedent_moisture'}
    if set(value) != expected_keys:
        raise ValueError('La configuración de Aguacero Bloques no es válida.')
    count, minutes, pattern = value['block_count'], value['block_minutes'], value['pattern']
    if type(count) is not int or not 1 <= count <= MAX_BLOCKS:
        raise ValueError('El número de bloques guardado no es válido.')
    if pattern not in PATTERN_IDS:
        raise ValueError('El patrón temporal guardado no es válido.')
    moisture = value.get('antecedent_moisture', 'normal')
    if moisture not in ('normal', 'dry', 'wet'):
        raise ValueError('La humedad antecedente guardada no es válida.')
    if version == 1:
        if (not _positive_number(minutes) or not .01 <= minutes <= 1440
                or abs(minutes - round(minutes, 2)) > 1e-8):
            raise ValueError('La duración de bloque guardada no es válida.')
        mode, hours = 'custom', count * float(minutes) / 60
    else:
        mode, hours = value['duration_mode'], value['duration_hours']
        if mode not in ('tc', DURATION_TC_L10_85, 'custom'):
            raise ValueError('El modo de duración guardado no es válido.')
        pending = hours is None and minutes is None
        if not pending:
            if (not _finite_number(hours) or hours < 0
                    or not math.isfinite(float(hours) * 60)):
                raise ValueError('La duración del aguacero guardada no es válida.')
            if not _finite_number(minutes) or minutes < 0:
                raise ValueError('La duración de bloque guardada no es válida.')
            # Serialisation and a legacy minutes->hours conversion can differ
            # by one floating-point bit; display rounding is not acceptable.
            if not math.isclose(minutes, float(hours) * 60 / count, rel_tol=1e-12, abs_tol=0):
                raise ValueError('La duración guardada no coincide con N × Δt.')
    result = dict(version=4, block_count=count, antecedent_moisture=moisture,
                  block_minutes=None if minutes is None else float(minutes), pattern=pattern,
                  duration_mode=mode, duration_hours=None if hours is None else float(hours))
    for key in ('labels', 'grid', 'show_accumulated'):
        if type(value[key]) is not bool:
            raise ValueError('Una casilla de Aguacero Bloques no es válida.')
        result[key] = value[key]
    show_scs_runoff = False if version in (1, 2) else value['show_scs_runoff']
    if type(show_scs_runoff) is not bool:
        raise ValueError('La casilla de escorrentía SCS no es válida.')
    result['show_scs_runoff'] = show_scs_runoff
    for key in _RUNOFF_FLAGS:
        flag = (key != 'show_runoff_coefficient') if version < 4 else value[key]
        if type(flag) is not bool:
            raise ValueError('Una opción de la leyenda de escorrentía no es válida.')
        result[key] = flag
    if result['show_runoff_coefficient']:
        result['show_accumulated'] = False
    for key in _TABLE_FLAGS:
        flag = (key == 'pluviogram_table_expanded') if version == 1 else value[key]
        if type(flag) is not bool:
            raise ValueError('El despliegue de una tabla del aguacero no es válido.')
        result[key] = flag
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
        if not _finite_number(width) or not .5 <= width <= 6:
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
        if not isinstance(inputs, Mapping):
            raise ValueError('Faltan entradas de la cuenca para el aguacero.')
        native_keys = set(STORM_INPUT_KEYS)
        optional_keys = {'tc_10_85_h'} & inputs.keys()
        input_keys = inputs.keys() - optional_keys
        if input_keys == native_keys - {'daily_intensity_mm_h'}:
            # Id-T was added for the header text; it is not needed to rebuild
            # the storm calculation, so retain older saved sessions as such.
            inputs = dict(inputs)
            inputs['daily_intensity_mm_h'] = None
        elif input_keys != native_keys:
            raise ValueError('Faltan entradas de la cuenca para el aguacero.')
        checked = {}
        for key in (*STORM_INPUT_KEYS, *optional_keys):
            number = inputs[key]
            if number is not None and not _finite_number(number):
                raise ValueError('Una entrada guardada del aguacero no es finita.')
            # Preserve a missing/out-of-domain native input as such. The
            # calculation reports it; neither persistence nor display invents
            # a replacement from the rainfall analysis or a climate source.
            checked[key] = None if number is None else float(number)
        inputs = checked
    return dict(version=1, controls=normalise_controls(value['controls']), inputs=inputs)
