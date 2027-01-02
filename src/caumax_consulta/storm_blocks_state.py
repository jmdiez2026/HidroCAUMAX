"""Portable, finite design-storm inputs and presentation preferences.

    Control version 4 stores the interactive runoff/legend preferences and
    optional antecedent moisture (normal for previously saved sessions) and
    the editable rainfall intervals in a delineated-basin project.
    Version 3 stores the selected Tc/custom duration without display
    rounding and the optional SCS runoff display. Earlier formats migrate with
    runoff unchecked and the calculation details table expanded by default.
"""

from collections.abc import Mapping
from datetime import date
import math
import re

from .clark_engine import MAX_STEPS as USER_RAINFALL_MAX_INTERVALS
from .rational_storm_inputs import STORM_INPUT_KEYS
from .storm_blocks import MAX_BLOCKS, PATTERN_IDS


DURATION_TC_L10_85 = 'tc_10_85'
USER_RAINFALL_MIN_INTERVAL_MINUTES = 1 / 60
# Clark/ModClark uses local datetimes from 1752-09-14 through 9999-12-31.
# The receiving episode checks whether its actual start and end fit that span.
USER_RAINFALL_MAX_DURATION_MINUTES = (date.max - date(1752, 9, 14)).days * 24 * 60

_CONTROL_KEYS_V1 = {'version', 'block_count', 'block_minutes', 'pattern', 'labels',
                    'grid', 'show_accumulated', 'ordinate', 'idf_style', 'block_style'}
_TABLE_FLAGS = ('pluviogram_table_expanded', 'idf_table_expanded')
_CONTROL_KEYS_V2 = _CONTROL_KEYS_V1 | {'duration_mode', 'duration_hours', *_TABLE_FLAGS}
_CONTROL_KEYS_V3 = _CONTROL_KEYS_V2 | {'show_scs_runoff'}
_RUNOFF_FLAGS = ('show_runoff_coefficient', 'show_precipitation', 'show_threshold')
_CONTROL_KEYS_V4 = _CONTROL_KEYS_V3 | set(_RUNOFF_FLAGS)
_USER_RAINFALL_KEYS = {'mode', 'durations_minutes', 'depths_mm', 'antecedent_moisture'}


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _positive_number(value):
    return _finite_number(value) and value > 0


def normalise_user_rainfall(value):
    """Validate a rainfall schedule, retaining blank depths as editable cells."""
    if not isinstance(value, Mapping) or set(value) != _USER_RAINFALL_KEYS:
        raise ValueError('La configuración del pluviograma del usuario no es válida.')
    mode, moisture = value['mode'], value['antecedent_moisture']
    if mode not in ('synthetic', 'manual'):
        raise ValueError('El modo guardado del pluviograma no es válido.')
    if moisture not in ('normal', 'dry', 'wet'):
        raise ValueError('La humedad antecedente del pluviograma no es válida.')
    durations, depths = value['durations_minutes'], value['depths_mm']
    if (not isinstance(durations, list) or not isinstance(depths, list)
            or not 1 <= len(durations) == len(depths) <= USER_RAINFALL_MAX_INTERVALS):
        raise ValueError('El número de intervalos guardados del pluviograma no es válido.')

    durations_minutes, depths_mm = [], []
    for row, (duration, depth) in enumerate(zip(durations, depths), start=1):
        if (not _finite_number(duration)
                or not USER_RAINFALL_MIN_INTERVAL_MINUTES <= duration <= USER_RAINFALL_MAX_DURATION_MINUTES):
            raise ValueError(f'La duración del intervalo {row} del pluviograma no es válida.')
        if depth is not None and (not _finite_number(depth) or depth < 0):
            raise ValueError(f'La precipitación del intervalo {row} del pluviograma no es válida.')
        durations_minutes.append(float(duration))
        depths_mm.append(None if depth is None else float(depth))
    if math.fsum(durations_minutes) > USER_RAINFALL_MAX_DURATION_MINUTES:
        raise ValueError('La duración total del pluviograma supera el calendario de ModClark.')
    try:
        math.fsum(depth for depth in depths_mm if depth is not None)
    except OverflowError as error:
        raise ValueError('La precipitación acumulada del pluviograma no es finita.') from error
    return dict(mode=mode, durations_minutes=durations_minutes, depths_mm=depths_mm,
                antecedent_moisture=moisture)


def normalise_controls(value, *, allow_user_rainfall=True):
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
    if version == 4:
        optional_keys = {'antecedent_moisture'}
        if allow_user_rainfall:
            optional_keys.add('user_rainfall')
        expected_keys = expected_keys | (optional_keys & value.keys())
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
    if 'user_rainfall' in value:
        result['user_rainfall'] = normalise_user_rainfall(value['user_rainfall'])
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


def normalise_storm_state(value, *, allow_user_rainfall=True):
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
    controls = normalise_controls(value['controls'], allow_user_rainfall=allow_user_rainfall)
    return dict(version=1, controls=controls, inputs=inputs)
