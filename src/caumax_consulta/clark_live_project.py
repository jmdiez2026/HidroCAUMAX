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


def same_basin(a, b):
    """Compare live and portable inputs without relying on extracted raster paths."""
    return (a.fingerprint == b.fingerprint and a.po_mean == b.po_mean and a.po_label == b.po_label
            and all(getattr(a.analysis, key) == getattr(b.analysis, key)
                    for key in ('cell_width', 'cell_height', 'outlet_x', 'outlet_y')))


def episode_owners(dialogs, source, destination, context):
    """Only update the source basin or an open view of the same destination."""
    owners = []
    for dialog in dialogs:
        if not hasattr(dialog, 'save_project') or not _available(dialog):
            continue
        path = getattr(dialog, '_clark_project_path', None) or getattr(dialog, '_portable_project_path', None)
        if dialog is not source:
            if not path or Path(path).absolute() != destination.absolute():
                continue
            try:
                if not same_basin(capture(dialog), context):
                    continue
            except (ValueError, RuntimeError, KeyError, AttributeError):
                continue
        owners.append((dialog, dialog.analysis))
    return owners


def link_saved_episode(owners, destination, cache):
    """Commit only after the project write succeeds, leaving synthetic blocks untouched."""
    for dialog, analysis in owners:
        if _available(dialog) and dialog.analysis is analysis:
            dialog._clark_episode_cache = cache
            dialog._clark_episode_dir = Path(cache.path()) / 'episodio'
            dialog._clark_project_path = str(destination.absolute())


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
        # A staging file must never become the path used to reopen Clark.
        original = getattr(dialog, '_clark_project_path', None)
        try:
            dialog.save_project(destination)
        finally:
            dialog._clark_project_path = original
    except Exception as exc:
        error = str(exc) or _CANCELLED
    callback(error)
    # The caller retains the cancellation hook until the worker takes ownership.
    return lambda: None
