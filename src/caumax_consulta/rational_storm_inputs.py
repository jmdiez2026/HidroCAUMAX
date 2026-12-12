"""Read design-storm inputs from native rational fields or their saved copy.

No rain raster, basin statistic or derived precipitation substitutes txtRainfall.
Reading these inputs never writes to the native dialog or triggers its formulas.
"""

import math


NATIVE_STORM_FIELDS = {
    'area_km2': 'txtArea',
    'precipitation_mm': 'txtRainfall',
    'daily_intensity_mm_h': 'txtCorrectedRainfall',
    'concentration_time_h': 'txtConcentrationTime',
    'torrentiality': 'txtI1Id',
}
STORM_INPUT_KEYS = (*NATIVE_STORM_FIELDS, 'return_period')
_UNSET = object()


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = float(str(value).strip().replace(',', '.'))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _daily_intensity(corrected_rainfall):
    """Use the same Id as the native presentation, leaving its Fa untouched."""
    rainfall = _number(corrected_rainfall)
    return rainfall / 24.0 if rainfall is not None and rainfall >= 0 else None


def calculation_rainfall_mm(intensity, duration):
    """Return I(Tc) × Tc at the precision of the native dialog's display."""
    numbers = []
    for raw in (intensity, duration):
        text = str(raw).strip().replace('\u00a0', '').replace('\u202f', '').replace(' ', '')
        if ',' in text and '.' in text:
            text = text.replace('.', '').replace(',', '.') if text.rfind(',') > text.rfind('.') else text.replace(',', '')
        numbers.append(_number(text))
    rate, hours = numbers
    if rate is None or rate < 0 or hours is None or hours <= 0:
        return None
    value = rate * hours
    return float(f'{value:.2f}') if math.isfinite(value) else None


def saved_calculation_rainfall_mm(query):
    context = getattr(query, 'rational_context', None) or {}
    fields = (context.get('flow_result') or {}).get('inputs') or {}
    return calculation_rainfall_mm(fields.get('txtIntensity'), fields.get('txtConcentrationTime'))


def read_native_storm_inputs(dialog):
    result = {}
    for key, name in NATIVE_STORM_FIELDS.items():
        field = getattr(dialog, name, None)
        result[key] = _number(field.text()) if field is not None else None
    result['daily_intensity_mm_h'] = _daily_intensity(result['daily_intensity_mm_h'])
    edits = getattr(dialog, '_hidrocaumax_intermediate_edits', None)
    if edits is not None and edits.active:
        values = edits.result.values
        result.update(area_km2=values['area'], precipitation_mm=values['pd'],
                      daily_intensity_mm_h=values['id'], concentration_time_h=values['tc'],
                      torrentiality=values['torrentiality'])
    ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
    if ordinary is not None and ordinary.isChecked():
        period = getattr(dialog, 'txtResultReturnPeriod', None)
        result['return_period'] = _number(period.text()) if period is not None else None
    else:
        period = getattr(dialog, 'comboReturnPeriod', None)
        result['return_period'] = _number(period.currentText()) if period is not None else None
    return result


def saved_native_storm_inputs(query):
    """Only a saved copy of the actual native fields can restore these data."""
    context = getattr(query, 'rational_context', None) or {}
    result = context.get('flow_result') or {}
    fields = result.get('inputs')
    if not isinstance(fields, dict):
        return {key: None for key in STORM_INPUT_KEYS}
    values = {key: _number(fields.get(name)) for key, name in NATIVE_STORM_FIELDS.items()}
    values['daily_intensity_mm_h'] = _daily_intensity(values['daily_intensity_mm_h'])
    values['return_period'] = _number(getattr(query, 'period', None))
    return values


def runoff_context_from_effective_inputs(inputs):
    """Return C and the basic, uncorrected Po from an accepted input snapshot."""
    if not isinstance(inputs, dict):
        return None
    coefficient = _number(inputs.get('txtCFactor'))
    threshold = _number(inputs.get('txtP0'))
    if coefficient is None or coefficient < 0 or threshold is None or threshold < 0:
        return None
    return {'coefficient': coefficient, 'threshold_mm': threshold}


def saved_native_runoff_context(query, *, current_inputs=_UNSET, period=None):
    """Read C/basic Po only when the saved native result matches the current form."""
    context = getattr(query, 'rational_context', None) or {}
    flow = context.get('flow_result') or {}
    inputs = flow.get('inputs')
    if current_inputs is not _UNSET:
        if current_inputs is None or inputs != current_inputs:
            return None
    accepted_period = _number(flow.get('period'))
    if period is not None and (accepted_period is None or accepted_period != period):
        return None
    return runoff_context_from_effective_inputs(inputs)
