"""Editable manual IC-5.2 applications, without an artificial drainage basin."""

from .climate_cedex import HORIZONS, SCENARIOS
from .rational_frequency import PERIODS
from .rational_manual import POINT_FIELDS, RULES, checked, number, period_number
from .storm_blocks_state import normalise_controls


FORMAT = 'HidroCAUMAX/manual'
_KEYS = {'format', 'version', 'period', 'scenario', 'horizon', 'point_25830',
         'overrides', 'sampled', 'storm_controls', 'series_edits'}


def _numeric(value):
    if type(value) not in (int, float):
        raise ValueError('Se esperaba un valor numérico en la aplicación manual.')
    return number(value)


def validate_manual_session(document):
    """Validate before opening the dialog. Only source inputs are authoritative."""
    if (not isinstance(document, dict) or set(document) - {'pd_cedex', 'hidromet'} != _KEYS
            or document['format'] != FORMAT or type(document['version']) is not int
            or document['version'] != 1):
        raise ValueError('Formato o versión de la aplicación manual no admitidos.')
    if not isinstance(document['period'], str):
        raise ValueError('Falta el periodo de retorno de la aplicación manual.')
    active = period_number(document['period'])
    if 'hidromet' in document:
        from .session_store import _hidromet
        imported = _hidromet(document['hidromet'])
        # Manual applications already have dedicated overrides by period.
        if imported['manual'] is not None or imported['period'] != active:
            raise ValueError('HidroMET no coincide con la aplicación manual.')
        document['hidromet'] = imported
    scenario, horizon = document['scenario'], document['horizon']
    if ((scenario, horizon) != (None, None)
            and (scenario not in SCENARIOS or horizon not in HORIZONS)):
        raise ValueError('Escenario u horizonte climático desconocido.')
    point = document['point_25830']
    if point is not None:
        if (not isinstance(point, list) or len(point) != 2
                or any(abs(_numeric(c)) > 1e8 for c in point)):
            raise ValueError('Coordenadas del punto de estudio no válidas.')
    cedex = document.get('pd_cedex', {})
    if (not isinstance(cedex, dict) or (cedex and point is None)
            or set(cedex) - {str(t) for t in PERIODS}):
        raise ValueError('Referencias de lluvia CEDEX no válidas para el punto de estudio.')
    for value in cedex.values():
        checked('pd', _numeric(value))
    sampled, overrides = document['sampled'], document['overrides']
    if (not isinstance(sampled, dict) or not set(sampled).issubset(POINT_FIELDS)
            or not isinstance(overrides, dict) or not set(overrides).issubset(RULES)):
        raise ValueError('Campos de la aplicación manual no válidos.')
    if scenario is None and sampled.get('ccc') != 0:
        raise ValueError('La opción sin cambio climático requiere una tasa de referencia nula.')
    if point is None and sampled != ({} if scenario else {'ccc': 0}):
        raise ValueError('Hay valores de ráster sin punto de estudio.')
    for key, value in sampled.items():
        checked(key, _numeric(value))
    for key, value in overrides.items():
        if not isinstance(value, str) or len(value) > 32767:
            raise ValueError('El valor introducido en el formulario no es válido.')
        checked(key, value)
    if document['storm_controls'] is not None:
        document['storm_controls'] = normalise_controls(document['storm_controls'], allow_user_rainfall=False)
    edits = document['series_edits']
    if not isinstance(edits, list) or len(edits) > 2 * len(PERIODS):
        raise ValueError('La serie de lluvia de la aplicación manual no es válida.')
    seen = set()
    for item in edits:
        if not isinstance(item, list) or len(item) != 3:
            raise ValueError('La serie de lluvia contiene una entrada no válida.')
        key, period, value = item
        if (key not in ('pd', 'ccc') or type(period) is not int or period not in PERIODS
                or (key, period) in seen):
            raise ValueError('Periodo o variable de la serie de lluvia no válidos.')
        checked(key, _numeric(value))
        seen.add((key, period))
    return document


def manual_document(panel):
    """Keep edits separate from raster values so clearing a field still works."""
    scenario, horizon = panel.climate_combo.itemData(panel._scenario_index)
    point = panel.point
    storm = panel._storm
    document = dict(
        format=FORMAT, version=1, period=panel.period_combo.currentText(),
        scenario=scenario, horizon=horizon,
        point_25830=[point.x(), point.y()] if point is not None else None,
        sampled=dict(panel.sampled), overrides=dict(panel.overrides),
        storm_controls=storm.storm_blocks_widget.snapshot() if storm else None,
        series_edits=[[key, t, value] for (key, t), value in panel.series.edits.items()],
    )
    # Keep the original raw anchors separately, including the CEDEX endpoint
    # needed to restore a mixed interpolation without re-opening the rasters.
    originals = panel.series.cedex()
    if point is not None and originals:
        document['pd_cedex'] = {str(int(t)): pd for t, pd in originals.items() if pd is not None}
    state = panel.series.hidromet_state
    if state is not None:
        document['hidromet'] = dict(state, manual=None, period=period_number(document['period']))
    return validate_manual_session(document)
