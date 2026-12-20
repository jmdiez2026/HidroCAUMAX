"""Prepare the native basin for a Clark save, without a second file dialog or SHPs."""
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QObject, QTimer

from .clark_context import capture
from .flow_quantiles import is_free_basin_query


_CANCELLED = 'Se canceló la preparación del proyecto de cuenca.'
_CHANGED = 'La cuenca, el MDT o el P₀ han cambiado. Pulsa Actualizar antes de guardar.'


def _available(dialog):
    return not ((isinstance(dialog, QObject) and sip.isdeleted(dialog)) or dialog._disposed)


def _identity(context):
    # The basin fingerprint covers geometry and CRS, not the selected resolution or P₀.
    a = context.analysis
    return (context.fingerprint, a.cell_width, a.cell_height, a.cell_count, a.area_m2,
            a.outlet_x, a.outlet_y, context.dem_path, context.directions,
            context.po_mean, context.po_label, context.po_path)


def _check_inputs(dialog, expected):
    if dialog._internal_po_controller.busy:
        raise ValueError('Espera a que termine el cálculo del P₀ interno.')
    if dialog._basin_hydrology_busy() or dialog._resolution_discovering:
        raise ValueError('Espera a que termine el análisis de la cuenca.')
    if dialog._drainage_timer.isActive() or (dialog._drainage_controller and dialog._drainage_controller.busy):
        raise ValueError('Espera a que termine la actualización de la red de drenaje.')
    if _identity(capture(dialog)) != expected:
        raise ValueError(_CHANGED)


def prepare_live_basin(dialog, destination, context, callback):
    """Run on the GUI thread. Complete once with None or an error string and return cancel().

    The native resolution controller and surface tasks deliver their callbacks on the
    GUI thread. With a complete cache the entire operation can finish synchronously.
    """
    controller = None
    locked = finished = False
    timer = None

    def finish(error=None):
        nonlocal finished
        if finished:
            return
        finished = True
        if timer is not None:
            timer.stop()
            timer.deleteLater()
        try:
            if not error:
                if not _available(dialog):
                    raise ValueError(_CANCELLED)
                if (controller is not dialog._resolution_controller
                        or active_key != dialog._active_resolution_key
                        or (locked and not dialog._saving_project)):
                    raise ValueError(_CHANGED)
                _check_inputs(dialog, expected)
                dialog.save_project(destination)
        except Exception as exc:
            error = str(exc) or _CANCELLED
        finally:
            try:
                if locked and _available(dialog) and dialog._saving_project:
                    dialog._saving_project = False
                    dialog.original_check.setEnabled(True)
                    dialog.smooth_check.setEnabled(True)
                    dialog.smoothing_degree.setEnabled(dialog.smooth_check.isChecked())
                    if controller is dialog._resolution_controller:
                        dialog._resolution_options(controller.options)
                        dialog.resolution_progress.hide()
                    dialog._refresh_basin_hydrology_controls()
            except Exception as exc:
                error = error or str(exc) or _CANCELLED
            callback(error)

    def cancel():
        if finished:
            return
        try:
            # Never cancel a replacement dialog's work or another save.
            if locked and _available(dialog):
                if controller._ensure_ready is ready:
                    controller.cancel()
                if dialog._save_surface_callback is finish:
                    dialog._cancel_save_surfaces()
        finally:
            finish(_CANCELLED)

    def check_pending():
        # Native cancel(), dispose() and project replacement drop pending callbacks.
        if (not _available(dialog) or not dialog._saving_project
                or controller is not dialog._resolution_controller
                or active_key != dialog._active_resolution_key
                or not ((controller._ensure_ready is ready and controller.busy)
                        or dialog._save_surface_callback is finish)):
            cancel()

    def ready(variants):
        if finished:
            return
        try:
            if (not _available(dialog) or not dialog._saving_project
                    or controller is not dialog._resolution_controller
                    or active_key != dialog._active_resolution_key):
                raise ValueError(_CANCELLED)
            if controller.last_errors:
                raise ValueError('Faltan resoluciones del MDT. ' + ' '.join(controller.last_errors.values()))
            if not required.issubset(variants):
                raise ValueError('No se han preparado todas las resoluciones disponibles del MDT.')
            dialog._prepare_resolution_states(finish)
        except Exception as exc:
            finish(str(exc) or _CANCELLED)

    try:
        if not _available(dialog):
            raise ValueError(_CANCELLED)
        if Path(destination).suffix.lower() != '.hidrocuenca' or is_free_basin_query(dialog.query):
            raise ValueError('Selecciona una consulta o aplicación para guardar una cuenca completa.')
        controller = dialog._resolution_controller
        active_key = dialog._active_resolution_key
        expected = _identity(context)
        if dialog._saving_project or (controller and controller.busy):
            raise ValueError('Hay otra operación de cuenca en curso. Espera a que termine.')
        dialog._close_outlet_selection()
        _check_inputs(dialog, expected)
        if not dialog.save_project_button.isEnabled():
            raise ValueError('Espera a que se habilite Guardar en Análisis Cuenca.')
        if controller is None:
            finish()
        else:
            # Same two phases as BasinDialog._choose_save_project. The native saver
            # validates all variants and embeds maps, panel state and original rasters.
            required = {o['key'] for o in controller.options if o.get('available')}
            dialog._cache_variant_state()
            locked = dialog._saving_project = True
            for widget in (dialog.original_check, dialog.smooth_check, dialog.smoothing_degree,
                           dialog.basin_hydrology_widget, dialog.save_project_button,
                           dialog.report_button, dialog.resolution_refresh_button):
                widget.setEnabled(False)
            dialog._set_export_enabled(False)
            dialog._refresh_drainage_controls()
            dialog._resolution_options(controller.options)
            timer = QTimer(QCoreApplication.instance())
            timer.timeout.connect(check_pending)
            timer.start(200)
            if not controller.ensure_all(ready):
                finish(_CANCELLED)
    except Exception as exc:
        finish(str(exc) or _CANCELLED)
    return cancel
