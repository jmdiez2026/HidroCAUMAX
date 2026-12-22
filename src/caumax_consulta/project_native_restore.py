"""Abrir una sesión JSON validada en su diálogo nativo CAUMAX correspondiente.

La consulta recupera el punto y calcula el caudal en CAUMAX.
El BasinDialog recupera el análisis guardado. Las acciones modales se abren mediante
QAction.trigger y se restauran en el siguiente ciclo de eventos Qt.
"""

from copy import deepcopy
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


def _imported_rainfall(state):
    """Keep the original CEDEX choice available alongside an imported fit."""
    if not state:
        return None
    from .hidromet_rainfall import selected_pd
    return selected_pd(state, state['period'])


def _restore_native_snapshot(dialog, saved, kind):
    """Display persisted values but never fabricate the original calculation.

    session_store.load_session has already validated analytical integrity.
    The native report and calculated buttons remain disabled until a fresh
    native computation; the complete saved results are in BasinDialog.
    """
    query = saved.query
    imported_pd = None
    edits = None
    # Un cálculo racional nativo existente no puede convertirse en otro
    # resultado mediante campos de texto: basinCalc y su máscara seguirían
    # perteneciendo a la cuenca anterior. En ese caso no se toca el diálogo.
    if kind == 'rational' and getattr(dialog, 'basinCalc', None) is not None:
        raise ValueError('El Método Racional ya contiene un cálculo activo. '
                         'Cierra su ventana y abre el proyecto desde «Abrir proyecto» '
                         'para recuperar los datos sin mezclar cuencas.')
    small = kind == 'rational' and (query.rational_context or {}).get('small_basin')
    if kind == 'rational':
        controller = getattr(dialog, '_hidrocaumax_small_controller', None)
        if controller is not None:
            controller.restore(query.rational_context)
    _set_text_quiet(getattr(dialog, 'txtX', None), repr(query.x) if small else _print_number(query.x))
    _set_text_quiet(getattr(dialog, 'txtY', None), repr(query.y) if small else _print_number(query.y))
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
        hidromet = (getattr(saved, 'smoothing_state', None) or {}).get('hidromet')
        period = hidromet['period'] if hidromet else query.period
        result = query.rational_context.get('flow_result') or {}
        frequency = result.get('frequency') or {}
        is_ordinary = frequency.get('accepted_ordinary') is True
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None:
            old = ordinary.blockSignals(True)
            try:
                ordinary.setChecked(is_ordinary)
            finally:
                ordinary.blockSignals(old)
        combo = getattr(dialog, 'comboReturnPeriod', None)
        if combo is not None and period is not None:
            old = combo.blockSignals(True)
            try:
                combo.setCurrentText(_print_number(period))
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
        rainfall_period = query.period if is_ordinary else period
        if rainfall_period in (2, 5, 10, 25, 100, 500):
            numeric_fields['txtRainfall'] = rain.get(str(int(rainfall_period)))
        for name, value in numeric_fields.items():
            _set_text_quiet(getattr(dialog, name, None), _print_number(value),
                            clear_missing=True)
        _restore_effective_inputs(dialog, query.rational_context.get('flow_result'), numeric_fields)
        if hidromet or getattr(dialog, '_hidrocaumax_hidromet', None):
            from .hidromet_controller import restore_hidromet
            imported_pd = None if is_ordinary else _imported_rainfall(hidromet)
            if imported_pd is not None:
                _set_text_quiet(dialog.txtRainfall, repr(float(imported_pd)))
                dialog.txtRainfall.hasBeenEdited = hidromet['manual'] is not None
            elif not result.get('inputs'):
                dialog.txtRainfall.hasBeenEdited = False
            restore_hidromet(dialog, deepcopy(hidromet))
            edits = getattr(dialog, '_hidrocaumax_intermediate_edits', None)
            if is_ordinary and edits is not None:
                edits.overrides.pop('pd', None)
        sections = getattr(dialog, '_hidrocaumax_rational_sections', None)
        if sections is not None:
            sections.refresh_derived_rainfall()
        historical = result.get('climate_change')
        field = getattr(dialog, 'txtClimateChangeCcc', None)
        if field is not None and historical:
            _set_text_quiet(field, f"{historical['factor']:.2f}".replace('.', ','))
            field.setToolTip('Ccc recuperado del proyecto. Recalcula y selecciona '
                             'de nuevo la alternativa antes de un nuevo caudal.')

    # Keep the native SNCZI Calculate button usable: CAUMAX only disables its
    # report action when X/Y change, and does not automatically re-enable
    # Calculate. Rational Calculate must remain disabled until the native
    # intermediate-parameter computation has been run again.
    report = getattr(dialog, 'btnReport', None)
    if report is not None:
        report.setEnabled(False)
        report.setToolTip('Resultado histórico recuperado del proyecto. Recalcula en CAUMAX para crear un nuevo informe nativo.')
    if kind == 'rational':
        native_calculate = getattr(dialog, 'btnCalculate', None)
        if native_calculate is not None:
            native_calculate.setEnabled(False)
            native_calculate.setToolTip('Vuelve a calcular las variables intermedias del Método Racional antes de calcular el caudal.')
    dialog.setProperty('HidroCAUMAX/restored_project_kind', kind)
    analysis = getattr(saved, 'analysis', None)
    if kind == 'rational' and getattr(analysis, 'cell_width', None):
        dialog._hidrocaumax_restored_terrain = dict(
            query=query, coordinates=(dialog.txtX.text(), dialog.txtY.text()),
            resolution=min(analysis.cell_width, analysis.cell_height), original=None,
            corrector_period=query.period)
    if edits is not None:
        # A linked storm can read these values before the next bridge scan.
        # Restore the historical Q independently of the editor's preview.
        edits.sync(force=True)
        _set_text_quiet(dialog.txtResultFlow, _print_number(query.flow), clear_missing=True)
        _set_text_quiet(dialog.txtResultReturnPeriod, _print_number(query.period), clear_missing=True)
    return imported_pd is not None


def refresh_restored_terrain(binding, display, terrain, iface):
    """Follow an explicit grid switch without inventing a native basinCalc.

    On first display keep the accepted snapshot, including edited cells. A
    new grid may change the analytical inputs but cannot enable native reports.
    """
    dialog = binding.dialog
    saved = getattr(dialog, '_hidrocaumax_restored_terrain', None)
    if not saved or getattr(dialog, 'basinCalc', None) is not None:
        return
    from .rational_basin import same_rational_reference, rational_query_with_flow
    from .rational_course_marker import sync_course_marker
    query, coordinates = saved['query'], saved['coordinates']
    current = getattr(display, '_native_query', display.query)
    if (coordinates != (dialog.txtX.text(), dialog.txtY.text())
            or not same_rational_reference(query, current)):
        return
    sync_course_marker(dialog, display.analysis, iface)
    fingerprint, resolution, area, tc = terrain
    same_grid = math.isclose(resolution, saved['resolution'], rel_tol=0, abs_tol=1e-9)
    if same_grid and saved['original'] is not None:
        return
    torrentiality = display.rational_torrentiality_input()
    # While restoring a grid the controller can finish with an empty source
    # instead of the initial None. Both represent an unavailable I1/Id.
    if torrentiality is not None and not torrentiality[1] and torrentiality[2] is None:
        torrentiality = None
    ordinary = dialog.chkOrdinaryMaxFlood.isChecked()
    hidromet = None if ordinary else getattr(dialog, '_hidrocaumax_hidromet', None)
    pd = _imported_rainfall(hidromet)
    period = hidromet['period'] if hidromet else query.period
    precipitation = ((fingerprint, 'hidromet', pd) if pd is not None else
                     display.rational_precipitation_input(period) if period else None)
    sources = (display.rational_p0_input(), torrentiality, precipitation)
    if same_grid:
        saved['original'] = terrain, sources
        return
    saved['resolution'] = resolution
    historical = query.rational_context.get('flow_result') or {}
    changes = {'area': area, 'tc': tc}
    for key, source in zip(('p0', 'torrentiality', 'pd'), sources):
        if key == 'p0' and source is not None and source[1] == 'none':
            # No selected raster: retain the native/manual P₀ input.
            continue
        if source is not None and source[0] == fingerprint:
            changes[key] = source[2]
        elif key in ('p0', 'pd'):
            changes[key] = None
    edits = binding.intermediate_edits
    if edits is not None:
        edits.accept_terrain()
    try:
        same_period = float(dialog.comboReturnPeriod.currentText().replace(',', '.')) == period
    except ValueError:
        same_period = False
    # The historic Q can have been accepted by an older CAUMAX build.
    # Returning to the exact original grid and sources must also recover
    # that Q and its frequency curve, not a reconstruction from rounded cells.
    prior = historical.get('inputs') or {}
    if (saved['original'] == (terrain, sources) and (not edits or not edits.active)
            and period == query.period
            and (pd is None or pd == prior.get('txtRainfall'))
            and prior.get('txtArea') == area and prior.get('txtConcentrationTime') == tc
            and (same_period or ordinary)
            and ordinary == bool(historical.get('frequency', {}).get('accepted_ordinary'))):
        _restore_effective_inputs(dialog, historical)
        _set_text_quiet(dialog.txtResultFlow, _print_number(query.flow), clear_missing=True)
        _set_text_quiet(dialog.txtResultReturnPeriod, _print_number(query.period), clear_missing=True)
        display.update_rational_query(rational_query_with_flow(current, historical))
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        return
    _recalculate_restored(binding, display, current, period, changes, historical)


def _restored_period_factor(query, period):
    """FT belongs to a return period. Never reuse another period's coefficient."""
    if period == query.period:
        result = query.rational_context.get('flow_result') or {}
        factor = (result.get('inputs') or {}).get('txtP0CorrectorReturnPeriod')
        if factor is not None:
            return factor
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
                           QgsPointXY, QgsProject)
    from .rational_manual_correctors import query_correctors

    point = QgsPointXY(query.x, query.y)
    target = QgsCoordinateReferenceSystem('EPSG:25830')
    if query.crs != target:
        try:
            point = QgsCoordinateTransform(query.crs, target, QgsProject.instance()).transform(point)
        except QgsCsException:
            return None
    values, _, _ = query_correctors(point, period, keys={'ft'})
    return values.get('ft')


def restore_station_change(binding, state):
    """Switch rainfall on a restored form without pretending CAUMAX has a basinCalc."""
    from .rational_basin import same_rational_reference
    dialog = binding.dialog
    saved = getattr(dialog, '_hidrocaumax_restored_terrain', None)
    if (binding.basin_ready or not saved or getattr(dialog, 'basinCalc', None) is not None
            or saved['coordinates'] != (dialog.txtX.text(), dialog.txtY.text())
            or dialog.chkOrdinaryMaxFlood.isChecked()):
        return False
    display = binding.basin_display_ref() if binding.basin_display_ref else None
    query = saved['query']
    if display is not None and getattr(display, '_disposed', False):
        display = None
    current = getattr(display, '_native_query', query)
    if not same_rational_reference(query, current):
        return False
    period = state['period']
    pd = _imported_rainfall(state)
    if pd is None:
        # A previously imported station value in txtRainfall can never serve
        # as the CEDEX reference. Prefer the active basin's own daily means.
        source = display.rational_precipitation_input(period) if display else None
        if source is not None:
            pd = source[2]
        else:
            from .flow_quantiles import estimate_flow, PERIODS
            rain = query.rational_context['native']['rainfall_mm']
            pd = estimate_flow(period, [rain.get(str(t)) for t in PERIODS])['flow']
    historical = query.rational_context.get('flow_result') or {}
    changes = {'pd': pd}
    if period != saved.get('corrector_period', query.period):
        changes['ft'] = _restored_period_factor(query, period)
        saved['corrector_period'] = period
    _recalculate_restored(binding, display, current, period, changes, historical)
    return True


def _recalculate_restored(binding, display, current, period, changes, historical):
    """Recompute dependent fields after replacing inputs on a portable snapshot."""
    from .rational_intermediate_edits import ROWS
    from .rational_manual import calculate_manual
    from .rational_basin import capture_effective_inputs, capture_effective_input_edits, rational_query_with_flow

    dialog = binding.dialog
    edits = binding.intermediate_edits
    ordinary = dialog.chkOrdinaryMaxFlood.isChecked()
    hidromet = None if ordinary else getattr(dialog, '_hidrocaumax_hidromet', None)
    native = {key: getattr(dialog, name).text() for key, name in ROWS.items()
              if hasattr(dialog, name) and key not in ('id', 'computed_rainfall')}
    climate = historical.get('climate_change')
    if climate and climate['period'] != period:
        climate = None
    native['ccc'] = (climate['factor'] - 1.) * 100. if climate else 0.
    try:
        same_period = float(dialog.comboReturnPeriod.currentText().replace(',', '.')) == period
    except ValueError:
        same_period = False
    result = calculate_manual(changes, period=period, native=native,
                              exact_area=bool((current.rational_context or {}).get('small_basin')))
    for key in (*changes, 'fra', 'corrected', 'fa', 'intensity', 'computed_rainfall',
                'kt', 'p0_corrected', 'c'):
        name = 'txtIntensityFactor' if key == 'fa' else ROWS[key]
        widget = getattr(dialog, name, None)
        value = result.values.get(key)
        _set_text_quiet(widget, repr(float(value)) if value is not None else None, clear_missing=True)
        if key in changes and widget is not None:
            widget.hasBeenEdited = key == 'pd' and bool(hidromet) and hidromet['manual'] is not None
    if binding.decimal_presentation is not None:
        binding.decimal_presentation.sync()
    if edits is not None:
        edits.sync(force=True)
        if edits.active:
            result = edits.result
    # MCO needs a new frequency fit. Keep it pending until recalculation.
    accepted = None
    if not ordinary and same_period and result.flow is not None and result.period == period:
        inputs = capture_effective_inputs(dialog)
        if inputs is not None:
            accepted = dict(flow=round(result.flow, 2), period=period, inputs=inputs,
                            input_edits=capture_effective_input_edits(dialog))
            if climate:
                accepted['climate_change'] = climate
    _set_text_quiet(dialog.txtResultFlow, None if accepted is None else f"{accepted['flow']:.2f}",
                    clear_missing=True)
    if hidromet:
        _set_text_quiet(dialog.txtResultReturnPeriod, _print_number(period) if accepted else None,
                        clear_missing=True)
    if display is not None:
        display.update_rational_query(rational_query_with_flow(current, accepted, period))
        if hidromet and hasattr(display, 'set_rational_storm_inputs'):
            from .rational_storm_inputs import read_native_storm_inputs, runoff_context_from_effective_inputs
            runoff = runoff_context_from_effective_inputs(accepted['inputs']) if accepted else None
            display.set_rational_storm_inputs(read_native_storm_inputs(dialog), runoff_context=runoff)
            display.set_rational_precipitation_defaults(period, result.values['computed_rainfall'])
    if binding.decimal_presentation is not None:
        binding.decimal_presentation.sync()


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
        imported = _restore_native_snapshot(native, saved, kind)
        small = kind == 'rational' and (saved.query.rational_context or {}).get('small_basin')
        local_ready = not small or getattr(native, '_hidrocaumax_small_terrain', None) is not None
        message = 'Consulta recuperada. La ventana de cuenca contiene los resultados.'
        # Use the original controls after restoring X/Y, T and MCO but before
        # linking the panel, so a failed run cannot erase the saved analysis.
        # A fresh native run would replace the selected fit or manual Pd with CEDEX.
        ready = False
        if not local_ready:
            message += ' Se conservan los resultados guardados. Revisa la disponibilidad del MDT25.'
        elif imported:
            message += ' Se ha recuperado la precipitación de HidroMET sin repetir el cálculo.'
        else:
            try:
                bridge = plugin._rational_layers if kind == 'rational' else plugin._bridge
                ready = bridge.calculate_restored_flow(native)
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                ready = False
        if ready:
            message += ' Caudal actualizado en CAUMAX.'
            if not small:
                native.btnReport.setToolTip('')
            if kind == 'rational':
                native.btnCalculate.setToolTip('')
        elif not imported and local_ready:
            message += ' Revisa el punto, el periodo y las capas antes de repetir el cálculo del caudal.'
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
        results.show()
        results.raise_()
        results.activateWindow()
        # Never fabricate an original CAUMAX calculation from a saved JSON.
        try:
            from qgis.core import Qgis
            native.bar.pushMessage('HidroCAUMAX', message,
                level=Qgis.Info if ready or imported else Qgis.Warning, duration=12)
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


def open_native_session(plugin, saved, *, project=None):
    """Route a validated project to the official modal dialog.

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
    if kind == 'free_basin':
        return plugin._show_free_analysis(saved.query, saved=saved, project=project)
    action = _native_action(plugin.iface, kind)
    if getattr(plugin, '_opening_saved_project', False):
        raise ValueError('Ya se está abriendo un proyecto guardado.')
    if any(_is_native_dialog(w, kind) and w.isVisible()
           for w in QApplication.topLevelWidgets()):
        raise ValueError('Cierra primero el diálogo de ' +
                         ('SNCZI' if kind == 'snczi' else 'Método Racional') +
                         ' que ya está abierto; sus datos no se modificarán.')
    previous = project.apply_settings() if project else None
    plugin._opening_saved_project = True

    def rollback():
        if previous:
            from .project_calculation_settings import restore_settings
            restore_settings(previous)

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
                panel = plugin._rational_layers.restore_manual_application(native, saved)
            else:
                panel = _show_restored_basin(plugin, native, saved, kind)
            if project:
                project.restore_view(panel)
        except Exception as error:
            rollback()
            QMessageBox.critical(plugin.iface.mainWindow(), 'Abrir proyecto', str(error))
        finally:
            plugin._opening_saved_project = False

    try:
        QTimer.singleShot(0, attached)
        # CAUMAX 3 runs QDialog.exec() synchronously. The timer restores the
        # project within that modal event loop, not after it has closed.
        action.trigger()
    except Exception:
        rollback()
        plugin._opening_saved_project = False
        raise
    # The guard is normally released by attached(). If the native QAction
    # returned without entering its modal loop, the queued callback still
    # owns the guard until it runs. This prevents a second stale invocation.

