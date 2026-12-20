"""Round-trip local viewer controls and the measured context for a satellite query."""
from copy import deepcopy
from math import isfinite

from qgis.PyQt.QtCore import QPointF, QSignalBlocker


def snapshot_view(dialog):
    """JSON data only. Coordinates are fractions of the original image, not screen pixels."""
    view = dialog.compare._viewer
    info = dialog.interpretation
    scroll = info.text.verticalScrollBar()
    rain = getattr(info, '_saved_rain', None)
    if rain is None:
        rain = getattr(info, '_rain', None)
    return dict(mode=view.mode, fraction=view.fraction, zoom=view.zoom,
                center=[view._center.x(), view._center.y()],
                expanded=dialog.expand_view.isChecked(),
                zone=dialog.zone.currentText() if dialog._zones else '',
                tolerance=dialog.tolerance.value(), emphasize=dialog.emphasize.isChecked(),
                weather=info.weather.isChecked(), rain=deepcopy(rain),
                land=deepcopy(getattr(info, '_land', {})),
                scroll=scroll.value() / max(1, scroll.maximum()))


def _number(value, low=0., high=1.):
    if (type(value) not in (int, float) or not low <= value <= high or not isfinite(value)):
        raise ValueError('Valor fuera del intervalo admitido en la vista de Satélite.')
    return float(value)


def saved_context(state):
    """Reject malformed ancillary data before formatting it in the interpretation panel."""
    if not isinstance(state, dict):
        raise ValueError('Estado de la consulta de Satélite no válido.')
    land = state.get('land', {})
    rain = state.get('rain')
    weather = state.get('weather', True)
    if rain is None:
        rain = {}
    if not isinstance(land, dict) or not isinstance(rain, dict) or type(weather) is not bool:
        raise ValueError('Contexto de la cuenca no válido.')
    for key in ('cover', 'soil'):
        if key in land:
            if not isinstance(land[key], str):
                raise ValueError('Contexto de usos o suelo no válido.')
            _number(land.get(key + '_pct'), 0., 100.0001)
    for record in rain.values():
        if not isinstance(record, dict):
            raise ValueError('Serie de lluvia previa no válida.')
        for name in ('mm7', 'mm30', 'normal30', 'percentile30'):
            if name in ('mm7', 'mm30') or record.get(name) is not None:
                _number(record.get(name), 0., 100. if name == 'percentile30' else 1e9)
    return weather, land, rain


def restore_view(dialog, state):
    """Restore after _show_images has created the available modes and selected zone models."""
    compare = dialog.compare
    view = compare._viewer
    mode = state.get('mode') or view.mode
    center = state.get('center', [.5, .5])
    if not isinstance(center, (tuple, list)) or len(center) != 2 or not isinstance(mode, str):
        raise ValueError('Vista de la imagen no válida.')
    button = compare._buttons.get(mode)
    if button is None or (mode in ('swipe', 'pair') and not {'a', 'b'} <= set(view.images)) or (
            mode not in ('swipe', 'pair') and mode not in view.images):
        raise ValueError('La vista guardada no corresponde a las imágenes disponibles.')
    zoom = _number(state.get('zoom', 1.), 1., view.MAX_ZOOM)
    center = QPointF(*(_number(n) for n in center))
    fraction = _number(state.get('fraction', .5))
    scroll_fraction = _number(state.get('scroll', 0.))
    tolerance = _number(state.get('tolerance', dialog.tolerance.value()),
                        dialog.tolerance.minimum(), dialog.tolerance.maximum())
    if dialog._zones:
        zone = state.get('zone') or dialog.zone.currentText()
        if not isinstance(zone, str) or zone not in dialog._zones:
            raise ValueError('La zona guardada no existe en la consulta.')
        with QSignalBlocker(dialog.zone):
            dialog.zone.setCurrentText(zone)
    with QSignalBlocker(dialog.tolerance), QSignalBlocker(dialog.emphasize):
        dialog.tolerance.setValue(tolerance)
        dialog.emphasize.setChecked(bool(state.get('emphasize', True)))
    if dialog._zones:
        dialog._classify()
    dialog.expand_view.setChecked(bool(state.get('expanded', False)))
    view.zoom = zoom
    view._center = view._limit(center)
    view.fraction = fraction
    button.setChecked(True)
    compare._select(mode)
    scrollbar = dialog.interpretation.text.verticalScrollBar()
    scrollbar.setValue(round(scroll_fraction * scrollbar.maximum()))
