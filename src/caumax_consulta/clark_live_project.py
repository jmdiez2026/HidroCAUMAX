"""Prepare the native basin for a Clark save, without a second file dialog or SHPs."""
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject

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
    """Save only the current delineation on the GUI thread, before the episode worker."""
    error = None
    try:
        if not _available(dialog):
            raise ValueError(_CANCELLED)
        if Path(destination).suffix.lower() != '.hidrocuenca' or is_free_basin_query(dialog.query):
            raise ValueError('Selecciona una consulta o aplicación para guardar una cuenca completa.')
        controller = dialog._resolution_controller
        if dialog._saving_project or (controller and controller.busy):
            raise ValueError('Hay otra operación de cuenca en curso. Espera a que termine.')
        dialog._close_outlet_selection()
        _check_inputs(dialog, _identity(context))
        if not dialog.save_project_button.isEnabled():
            raise ValueError('Espera a que se habilite Guardar en Análisis Cuenca.')
        dialog.save_project(destination)
    except Exception as exc:
        error = str(exc) or _CANCELLED
    callback(error)
    # The caller retains the cancellation hook until the worker takes ownership.
    return lambda: None
