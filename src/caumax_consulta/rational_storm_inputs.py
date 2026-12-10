"""Read design-storm inputs from native rational fields or their saved copy.

No rain raster, basin statistic or derived precipitation substitutes txtRainfall.
Reading these inputs never writes to the native dialog or triggers its formulas.
"""

import math


NATIVE_STORM_FIELDS = {
    'area_km2': 'txtArea',
    'precipitation_mm': 'txtRainfall',
    'concentration_time_h': 'txtConcentrationTime',
    'torrentiality': 'txtI1Id',
}
STORM_INPUT_KEYS = (*NATIVE_STORM_FIELDS, 'return_period')


def _number(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = float(str(value).strip().replace(',', '.'))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def read_native_storm_inputs(dialog):
    result = {}
    for key, name in NATIVE_STORM_FIELDS.items():
        field = getattr(dialog, name, None)
        result[key] = _number(field.text()) if field is not None else None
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
    values['return_period'] = _number(getattr(query, 'period', None))
    return values


def read_native_corrected_p0(dialog):
    """The actual corrected native threshold, not the raw spatial P0."""
    field = getattr(dialog, 'txtCorrectedP0', None)
    value = _number(field.text()) if field is not None else None
    return value if value is not None and value >= 0 else None


def saved_native_corrected_p0(query):
    """Only restore the actual corrected field of a saved accepted result."""
    context = getattr(query, 'rational_context', None) or {}
    result = context.get('flow_result') or {}
    fields = result.get('inputs') or {}
    if result.get('period') != getattr(query, 'period', None):
        return None
    value = _number(fields.get('txtCorrectedP0')) if isinstance(fields, dict) else None
    return value if value is not None and value >= 0 else None
