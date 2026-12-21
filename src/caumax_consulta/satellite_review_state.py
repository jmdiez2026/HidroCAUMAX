"""Persist the matching fire review with a satellite query, independently of P₀ activation."""
from copy import deepcopy
from math import isfinite

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QPointF
from qgis.PyQt.QtGui import QImage, QPolygonF

from .satellite_burn_dialog import BurnReviewDialog
from .satellite_burn_review import EXCLUDED, NO_DATA, validate_polygon_history


def _matches(result, view):
    if not result or view is None or sip.isdeleted(view):
        return False
    fire = result.get('fire_classification')
    return (fire is not None and list(fire['days']) == view.dates
            and tuple(result['grid']['gt']) == tuple(view.grid['gt'])
            and result['grid']['wkt'] == view.grid['wkt']
            and np.array_equal(fire['classes'], view.review.automatic))


def _capture(view, opened):
    editor = view.editor
    centre = editor.mapToScene(editor.viewport().rect().center())
    data = dict(opened=opened, reviewed=view.review.reviewed.copy(), status=view.review.status.copy(),
                history=deepcopy(view.review.history), provenance=deepcopy(view.provenance),
                source_name=view._source_name, slot=view._background_slot or 'B',
                size=[view.width(), view.height()], zoom=editor.transform().m11(),
                centre=[centre.x(), centre.y()], points=[list(p) for p in editor._points],
                transparency=editor.class_transparency, follow_edge=view.follow_edge.isChecked())
    for name in ('view', 'tool', 'action', 'source_class', 'class_choice'):
        data[name] = getattr(view, name).currentData()
    # Persist precisely what is visible, even if its external cache has been removed.
    if editor._background_visible and view._background_loaded == data['slot']:
        item = editor._background_item
        image = item.pixmap().toImage().convertToFormat(QImage.Format_RGBA8888)
        buf = image.constBits()
        buf.setsize(image.height() * image.bytesPerLine())
        pixels = np.frombuffer(buf, np.uint8).reshape(image.height(), image.width(), 4)
        data.update(rgba=pixels.transpose(2, 0, 1).copy(), factor=item.scale(),
                    offset=[item.pos().x(), item.pos().y()])
    panel = getattr(view, 'po_panel', None)
    if panel is not None and np.array_equal(panel.last_classes, view.review.reviewed):
        if panel.result is not None:
            data['po'] = dict(panel.result)
        elif getattr(panel.archived, 'perimeter', None) is not None:
            # Closing the editor before P₀ is ready must keep the saved outline
            # available on the next opening, even without the source layers.
            data['perimeter'] = deepcopy(panel.archived.perimeter)
    return data


def remember_review(dialog, view):
    """Keep the saved edits on close, never edits the user opted to discard."""
    result = getattr(dialog, '_burn_result', None)
    if _matches(result, view) and not view.has_unsaved_changes():
        dialog._saved_review_state = _capture(view, False)


def snapshot_review(dialog):
    view = getattr(dialog, '_burn_review', None)
    result = getattr(dialog, '_burn_result', None)
    if _matches(result, view):
        return _capture(view, True)
    if view is not None and not sip.isdeleted(view):
        raise ValueError('La revisión abierta pertenece a otra consulta. Cierra esa revisión antes de guardar.')
    if result:
        return getattr(dialog, '_saved_review_state', None)
    return None


def _coordinates(pair):
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise ValueError('Coordenadas de revisión no válidas.')
    x, y = map(float, pair)
    if not (isfinite(x) and isfinite(y) and max(abs(x), abs(y)) <= 100000):
        raise ValueError('Coordenadas de revisión fuera de rango.')
    return x, y


def _validate(fire, state):
    original = np.asarray(fire['classes'])
    corrected, status = state['reviewed'], state['status']
    if (not all(isinstance(a, np.ndarray) and a.shape == original.shape and a.dtype.kind in 'iu'
                for a in (corrected, status))
            or not np.isin(corrected, [NO_DATA, EXCLUDED, 0, 1, 2, 3, 4]).all()
            or not np.isin(status, [0, 1, 2]).all()
            or not np.array_equal(corrected == NO_DATA, original == NO_DATA)
            or np.any((status == 0) & (corrected != original))
            or not isinstance(state['history'], list)
            or not all(isinstance(op, dict) for op in state['history'])
            or not isinstance(state['provenance'], dict) or state['slot'] not in ('A', 'B')):
        raise ValueError('La revisión no coincide con la clasificación del incendio.')
    validate_polygon_history(state['history'], original.shape)
    if 'rgba' in state:
        rgba = state['rgba']
        if (not isinstance(rgba, np.ndarray) or rgba.dtype != np.uint8 or rgba.ndim != 3
                or rgba.shape[0] != 4 or min(rgba.shape) < 1 or max(rgba.shape) > 8192
                or not 0 < float(state['factor']) <= 8192):
            raise ValueError('Fondo de revisión no válido.')
        _coordinates(state['offset'])
    if not 0 < float(state['zoom']) <= 10000:
        raise ValueError('Escala de revisión no válida.')
    _coordinates(state['centre'])
    _coordinates(state['size'])
    for p in state['points']:
        _coordinates(p)


def restore_review(dialog, state):
    """Recreate the active review or hold a closed review for its next explicit opening."""
    if state is None:
        dialog._saved_review_state = None
        return
    result = getattr(dialog, '_burn_result', None)
    if not result or result.get('fire_classification') is None or not isinstance(state, dict):
        raise ValueError('No hay una clasificación compatible con la revisión guardada.')
    try:
        _validate(result['fire_classification'], state)
        dialog._saved_review_state = dict(state, opened=False)
        if state['opened']:
            reopen_review(dialog)
    except (KeyError, TypeError, IndexError, OverflowError) as error:
        raise ValueError('El estado de la revisión de incendio está incompleto.') from error


def reopen_review(dialog):
    state = getattr(dialog, '_saved_review_state', None)
    if not state:
        return False
    result = dialog._burn_result
    grid, fire = result['grid'], result['fire_classification']
    view = BurnReviewDialog(fire['classes'], grid['gt'], grid['wkt'], result['folder'], fire['days'],
                            dialog.iface.mainWindow(), score=fire.get('score'), provenance=state['provenance'],
                            basin_source=dialog._burn_basin_provider(result['boundary']))
    try:
        # Skip showEvent's automatic request for Sentinel-2 B when reopening offline.
        view._initial_fit = True
        view.resize(*(min(8192, max(320, int(s))) for s in state['size']))
        view._source_name = str(state['source_name'])
        view.review.reviewed[:] = state['reviewed']
        view.review.status[:] = state['status']
        view.review.history = deepcopy(state['history'])
        view._show_saved_review()
        for name in ('view', 'tool', 'action', 'source_class', 'class_choice'):
            widget = getattr(view, name)
            index = widget.findData(state[name])
            if index < 0:
                raise ValueError('Opción de revisión de incendio no válida.')
            widget.setCurrentIndex(index)
        view.class_transparency_slider.setValue(int(state['transparency']))
        editor = view.editor
        editor._points = [_coordinates(p) for p in state['points']]
        editor._polygon.setPolygon(QPolygonF([QPointF(*p) for p in editor._points]))
        if view.follow_edge.isEnabled() and state.get('follow_edge') is True:
            view.follow_edge.setChecked(True)
        slot = view._background_slot = state['slot']
        view.background_checks[slot].setChecked(True)
        day = view._background_options[slot][0]
        if 'rgba' in state:
            editor.set_background(state['rgba'], _coordinates(state['offset']), float(state['factor']))
            view._background_loaded = slot
            view.background_status.setText(f'{slot} · {day}')
        else:
            view.background_status.setText(f'{slot} · {day} · pulsa para cargar el fondo')
        if hasattr(view, 'po_panel'):
            view.po_panel.restore_snapshot(state, dialog._area)
        dialog._show_burn_review(view)
        editor.resetTransform()
        zoom = float(state['zoom'])
        editor.scale(zoom, zoom)
        editor.centerOn(*_coordinates(state['centre']))
        return True
    except Exception:
        view._cancel_tasks()
        if hasattr(view, 'po_panel'):
            view.po_panel.dispose()
        view.deleteLater()
        raise


def archive_saved(dialog, result, state):
    # A worker may finish after further edits. Only acknowledge its own snapshot.
    if state is None or dialog._query_result is not result:
        return
    dialog._saved_review_state = dict(state, opened=False)
    view = dialog._burn_review
    if (_matches(result, view) and view.review.history == state['history']
            and view.provenance == state['provenance']
            and np.array_equal(view.review.reviewed, state['reviewed'])
            and np.array_equal(view.review.status, state['status'])):
        view._saved_history = len(view.review.history)
        view._context_dirty = False
        view.setWindowTitle('HidroCAUMAX · Reclasificación · ' + dialog._satellite_path.name)
        view.review_buttons[2].setToolTip('Guardado en ' + str(dialog._satellite_path))
