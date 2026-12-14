"""Abrir una sesión JSON validada en su diálogo nativo CAUMAX correspondiente.

No cambia archivos CAUMAX ni simula un BasinCalculator: el diálogo original
presenta los campos guardados sin recálculo; el BasinDialog recupera el análisis
completo desde el JSON. Las acciones originales modales se abren mediante
QAction.trigger y se restauran en el siguiente ciclo de eventos Qt.
"""

import math
import re
from .project_session_routing import classify_session


_NATIVE_NAMES = {'snczi': 'MaxFlowDialog', 'rational': 'RationalMethodDialog'}
_MENU_PATHS = {
    'snczi': ('Mapa de caudales máximos', 'Consulta de capas de caudales máximos'),
    'rational': ('Método racional', 'Método racional'),
}


def _normalize(value):
    return str(value).replace('&', '').strip().rstrip('.…').strip().casefold()


def _native_action(iface, kind):
    """Find the exact CAUMAX-owned QAction rather than instantiate CAUMAX ourselves."""
    parent_name, action_name = _MENU_PATHS[kind]
    for plugin_action in iface.pluginMenu().actions():
        if _normalize(plugin_action.text()) != 'caumax':
            continue
        root = plugin_action.menu()
        if root is None:
            continue
        for submenu_action in root.actions():
            if _normalize(submenu_action.text()) != _normalize(parent_name):
                continue
            submenu = submenu_action.menu()
            if submenu is None:
                continue
            for native_action in submenu.actions():
                if _normalize(native_action.text()) == _normalize(action_name):
                    if not native_action.isEnabled():
                        raise ValueError('La herramienta original de CAUMAX está deshabilitada.')
                    return native_action
    raise ValueError(
        'No se encuentra la acción oficial CAUMAX → ' + parent_name +
        ' → ' + action_name + '. Activa el complemento CAUMAX 3.0.')


def _is_native_dialog(widget, kind):
    """Match the actual CAUMAX class; window titles are not authoritative."""
    expected = _NATIVE_NAMES[kind]
    return any(cls.__name__ == expected and
               cls.__module__.endswith(('.maxflowdialog' if kind == 'snczi'
                                        else '.rationalmethoddialog'))
               for cls in type(widget).__mro__)


def _set_text_quiet(widget, value, *, clear_missing=False):
    if widget is None or (value is None and not clear_missing):
        return
    setter = getattr(widget, 'setText', None)
    if not callable(setter):
        return
    # Signals must never cause CAUMAX to calculate with stale/absent rasters.
    old = widget.blockSignals(True)
    try:
        setter('' if value is None else str(value))
    finally:
        widget.blockSignals(old)


def _print_number(value):
    if value is None:
        return None
    if not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError('El proyecto contiene una coordenada o resultado no finito.')
    return format(float(value), '.15g')


def _restore_effective_inputs(dialog, result, reference=None):
    """Restore historical inputs without invoking native formulas or slots."""
    inputs = result.get('inputs') if isinstance(result, dict) else None
    if inputs is None:
        return
    from .rational_basin import EFFECTIVE_INPUT_FIELDS
    edited = set(result.get('input_edits', ()))
    labels = {'txtArea': 'label_2', 'txtConcentrationTime': 'label_7',
              'txtI1Id': 'label_14', 'txtP0': 'label_19'}
    highlighted = set(edited)
    if 'input_edits' not in result and reference:
        # Optional edit metadata may be absent. Highlight a changed snapshot
        # without inventing native hasBeenEdited flags that affect formulas.
        highlighted.update(name for name in labels
                           if inputs.get(name) is not None and reference.get(name) is not None
                           and not math.isclose(inputs[name], reference[name],
                                                rel_tol=1e-12, abs_tol=1e-12))
    for name in EFFECTIVE_INPUT_FIELDS:
        field = getattr(dialog, name, None)
        value = inputs[name]
        # repr preserves the accepted float exactly. Display precision belongs
        # to NativeDecimalPresentation and must never round the native value.
        _set_text_quiet(field, None if value is None else repr(float(value)), clear_missing=True)
        if field is None:
            continue
        field.hasBeenEdited = name in edited
        if name not in highlighted:
            continue
        targets = [(field, 'QLineEdit'), (getattr(dialog, labels.get(name, ''), None), 'QLabel')]
        for widget, kind in targets:
            setter = getattr(widget, 'setStyleSheet', None)
            if not callable(setter):
                continue
            getter = getattr(widget, 'styleSheet', None)
            original = getter() if callable(getter) else ''
            original = re.sub(r'(font-weight\s*:)\s*[^;}]+', r'\1 normal',
                              original, flags=re.IGNORECASE)
            if '{' in original:
                style = original + f'\n{kind} {{ color: red; font-weight: normal; }}'
            else:
                style = ((original.rstrip().rstrip(';') + '; ' if original.strip() else '')
                         + 'color: red; font-weight: normal;')
            setter(style)
            if callable(getattr(widget, 'font', None)) and callable(getattr(widget, 'setFont', None)):
                font = widget.font()
                font.setBold(False)
                widget.setFont(font)
        if name in ('txtArea', 'txtConcentrationTime') and callable(getattr(field, 'setProperty', None)):
            field.setProperty('HidroCAUMAX/morphology_display_decimals', 2)
        elif name == 'txtI1Id' and callable(getattr(field, 'setProperty', None)):
            field.setProperty('HidroCAUMAX/torrentiality_display_decimals', 2)
    # Keep one shared presentation rule for live and historical forms. The
    # original corrected P0 is optional; never reconstruct it from edited
    # coefficients or trigger a calculation while opening a saved project.
    from .rational_value_styles import apply_rational_value_styles
    apply_rational_value_styles(
        dialog, corrected_p0_reference=result.get('corrected_p0_reference'),
        rainfall_reference=(reference or {}).get('txtRainfall'))


def _restore_native_snapshot(dialog, saved, kind):
    """Display persisted values but never fabricate the original calculation.

    session_store.load_session has already validated analytical integrity.
    The native report and calculated buttons remain disabled until a fresh
    native computation; the complete saved results are in BasinDialog.
    """
    query = saved.query
    # Un cálculo racional nativo existente no puede convertirse en otro
    # resultado mediante campos de texto: basinCalc y su máscara seguirían
    # perteneciendo a la cuenca anterior. En ese caso no se toca el diálogo.
    if kind == 'rational' and getattr(dialog, 'basinCalc', None) is not None:
        raise ValueError('El Método Racional ya contiene un cálculo activo. '
                         'Cierra su ventana y abre el JSON desde «Abrir proyecto» '
                         'para recuperar los datos sin mezclar cuencas.')
    _set_text_quiet(getattr(dialog, 'txtX', None), _print_number(query.x))
    _set_text_quiet(getattr(dialog, 'txtY', None), _print_number(query.y))
    _set_text_quiet(getattr(dialog, 'txtResultFlow', None), _print_number(query.flow),
                    clear_missing=True)
    _set_text_quiet(getattr(dialog, 'txtResultReturnPeriod', None),
                    _print_number(query.period), clear_missing=True)

    if kind == 'snczi':
        for period in (2, 5, 10, 25, 100, 500):
            radio = getattr(dialog, f'radioReturnPeriod{period}', None)
            if (radio is not None and query.period is not None
                    and math.isclose(float(query.period), period, rel_tol=0, abs_tol=1e-8)):
                old = radio.blockSignals(True)
                try:
                    radio.setChecked(True)
                finally:
                    radio.blockSignals(old)
                break
    else:
        result = query.rational_context.get('flow_result') or {}
        frequency = result.get('frequency') or {}
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None:
            old = ordinary.blockSignals(True)
            try:
                ordinary.setChecked(frequency.get('accepted_ordinary', False) is True)
            finally:
                ordinary.blockSignals(old)
        combo = getattr(dialog, 'comboReturnPeriod', None)
        if combo is not None and query.period is not None:
            old = combo.blockSignals(True)
            try:
                combo.setCurrentText(_print_number(query.period))
            finally:
                combo.blockSignals(old)
        native = query.rational_context.get('native', {})
        numeric_fields = {
            'txtArea': (None if native.get('area_m2') is None
                        else native['area_m2'] / 1e6),
            'txtConcentrationTime': native.get('tc_h'),
            'txtDistance': native.get('length_m'),
            'txtHighest': native.get('farthest_elevation_m'),
            'txtLowest': native.get('outlet_elevation_m'),
            'txtP0': native.get('p0_mm'),
            'txtI1Id': native.get('i1id'),
            'txtRainfall': None,
        }
        rain = native.get('rainfall_mm') or {}
        if query.period in (2, 5, 10, 25, 100, 500):
            numeric_fields['txtRainfall'] = rain.get(str(int(query.period)))
        for name, value in numeric_fields.items():
            _set_text_quiet(getattr(dialog, name, None), _print_number(value),
                            clear_missing=True)
        _restore_effective_inputs(dialog, query.rational_context.get('flow_result'), numeric_fields)
        sections = getattr(dialog, '_hidrocaumax_rational_sections', None)
        if sections is not None:
            sections.refresh_derived_rainfall()
        historical = result.get('climate_change')
        field = getattr(dialog, 'txtClimateChangeCcc', None)
        if field is not None and historical:
            _set_text_quiet(field, f"{historical['factor']:.2f}".replace('.', ','))
            field.setToolTip('Ccc histórico recuperado de JSON. Recalcula y selecciona '
                             'de nuevo la alternativa antes de un nuevo caudal.')

    # Keep the native SNCZI Calculate button usable: CAUMAX only disables its
    # report action when X/Y change, and does not automatically re-enable
    # Calculate. Rational Calculate must remain disabled until the native
    # intermediate-parameter computation has been run again.
    report = getattr(dialog, 'btnReport', None)
    if report is not None:
        report.setEnabled(False)
        report.setToolTip('Resultado histórico recuperado de JSON; calcula de nuevo en CAUMAX para crear un informe nativo nuevo.')
    if kind == 'rational':
        native_calculate = getattr(dialog, 'btnCalculate', None)
        if native_calculate is not None:
            native_calculate.setEnabled(False)
            native_calculate.setToolTip('Vuelve a calcular las variables intermedias del Método Racional antes de calcular el caudal.')
    dialog.setProperty('HidroCAUMAX/restored_project_kind', kind)


def _show_restored_basin(plugin, native, saved, kind):
    """Restore a native-owned consultation as the current basin of that dialog.

    Registering in _dialogs rather than _saved_dialogs means a subsequent native
    calculation can replace this same result, and 'Nueva selección' uses the
    corresponding native picker for recovered projects. Both paths use the
    normal plugin lifecycle.
    """
    # Comprobar antes de construir BasinDialog: su constructor puede añadir
    # capas y visualizaciones al proyecto QGIS. Una reapertura duplicada no
    # debe provocar efectos cartográficos ni cancelar tareas existentes.
    if classify_session(saved) != kind:
        raise ValueError('El método del proyecto no coincide con la ventana de destino.')
    if native in plugin._dialogs:
        raise ValueError('Ya existe una cuenca HidroCAUMAX en este diálogo.')
    from .basin_dialog import BasinDialog
    results = BasinDialog(saved.query, plugin.iface, native, saved_session=saved)
    registered = False
    try:
        _restore_native_snapshot(native, saved, kind)
        results._native_query = saved.query
        if kind == 'snczi' and hasattr(results, 'set_new_selection_handler'):
            bridge = plugin._bridge
            results.set_new_selection_handler(
                lambda owner=native: bridge.start_auto_reselection(owner),
                lambda owner=native: bridge.auto_reselection_pending(owner))
        elif kind == 'rational' and hasattr(results, 'set_new_selection_handler'):
            results.set_new_selection_handler(
                lambda owner=native: plugin._start_rational_map_selection(owner))
        plugin._dialogs[native] = results
        registered = True
        if kind == 'rational':
            plugin._link_rational_resolution(native, results)
        results.finished.connect(lambda _result, host=native, current=results:
                                 plugin._forget(host, current))
        results.destroyed.connect(lambda *args, host=native, current=results:
                                  plugin._forget(host, current))
        native.finished.connect(lambda _result, current=results: current.close())
        results.show()
        results.raise_()
        results.activateWindow()
        # Never fabricate an original CAUMAX calculation from a saved JSON.
        try:
            from qgis.core import Qgis
            native.bar.pushMessage('HidroCAUMAX',
                'Datos del JSON recuperados. El análisis completo está en la ventana de cuenca; '
                'para un cálculo nativo nuevo, vuelve a calcular las variables.',
                level=Qgis.Info, duration=12)
        except (AttributeError, RuntimeError, TypeError):
            pass
        history = getattr(plugin, '_query_history', None)
        if isinstance(history, list):
            history.append(saved.query)
            if len(history) > 40:
                del history[:-40]
        return results
    except Exception:
        if registered and plugin._dialogs.get(native) is results:
            plugin._dialogs.pop(native, None)
        try:
            results.dispose()
        except (AttributeError, RuntimeError):
            pass
        results.close()
        raise


def open_native_session(plugin, saved):
    """Route a validated JSON to the official modal dialog without recomputing.

    The native CAUMAX QAction triggers QDialog.exec() synchronously. QTimer
    runs while that nested modal Qt loop is active, attaches the recovered
    BasinDialog to the newly opened native dialog, and then returns control.
    """
    from qgis.PyQt.QtCore import QTimer
    from qgis.PyQt.QtWidgets import QApplication, QMessageBox
    # Only the main project opener accepts validated, basin-free applications.
    manual = isinstance(saved, dict)
    if manual:
        from .rational_manual_session import FORMAT
        if saved.get('format') != FORMAT:
            raise ValueError('Formato de aplicación manual desconocido.')
    kind = 'rational' if manual else classify_session(saved)
    if getattr(plugin, '_enabled', True) is False:
        raise ValueError('Las herramientas HidroCAUMAX están desactivadas. '
                         'Selecciona «Restaurar herramientas HidroCAUMAX» antes de abrir un proyecto.')
    action = _native_action(plugin.iface, kind)
    if getattr(plugin, '_opening_saved_project', False):
        raise ValueError('Ya se está abriendo un proyecto guardado.')
    if any(_is_native_dialog(w, kind) and w.isVisible()
           for w in QApplication.topLevelWidgets()):
        raise ValueError('Cierra primero el diálogo de ' +
                         ('SNCZI' if kind == 'snczi' else 'Método Racional') +
                         ' que ya está abierto; sus datos no se modificarán.')
    plugin._opening_saved_project = True

    def attached():
        # The QAction could have failed before opening a modal dialog.
        if not getattr(plugin, '_opening_saved_project', False):
            return
        try:
            widgets = [w for w in QApplication.topLevelWidgets()
                       if _is_native_dialog(w, kind) and w.isVisible()]
            if len(widgets) != 1:
                raise ValueError('CAUMAX no ha abierto un único diálogo de ' +
                                 ('SNCZI' if kind == 'snczi' else 'Método Racional') +
                                 '. Comprueba que sus herramientas están activadas.')
            native = widgets[0]
            # Attach the existing HidroCAUMAX controls immediately, without
            # a second window scan or a duplicated dialog.
            if kind == 'snczi':
                plugin._bridge.scan()
            else:
                plugin._rational_layers.scan()
                plugin._rational_inputs.scan()
                plugin._rational.scan()
            if manual:
                plugin._rational_layers.restore_manual_application(native, saved)
            else:
                _show_restored_basin(plugin, native, saved, kind)
        except Exception as error:
            QMessageBox.critical(plugin.iface.mainWindow(), 'Abrir proyecto', str(error))
        finally:
            plugin._opening_saved_project = False

    try:
        QTimer.singleShot(0, attached)
        # CAUMAX 3 runs QDialog.exec() synchronously. The timer restores the
        # project within that modal event loop, not after it has closed.
        action.trigger()
    except Exception:
        plugin._opening_saved_project = False
        raise
    # The guard is normally released by attached(). If the native QAction
    # returned without entering its modal loop, the queued callback still
    # owns the guard until it runs. This prevents a second stale invocation.
