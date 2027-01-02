"""Read design-storm inputs from the committed SNCZI and free-basin analyses.

No native rational field or raster is read here.  The shared rainfall widget
already owns the spatial Pd(T) estimator, including edited cells, while the
torrentiality controller verifies that I1/Id belongs to the active basin.
"""
from copy import deepcopy
import math

from qgis.PyQt.QtCore import QObject

from .basin_hydrology import basin_fingerprint
from .basin_hydrology_widget import estimate_precipitation_input
from .flow_quantiles import is_free_basin_query, is_rational_query
from .native_decimal import format_decimal


_PO_CLIPS = ('po', 'po500', 'po_internal', 'po_siose')


def _number(value, *, zero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or (value < 0 if zero else value <= 0):
        return None
    return float(value)


def _edit_kind(item):
    grid = getattr(item, 'grid', None)
    if grid is None:
        grid = getattr(getattr(item, 'model', None), 'grid', None)
    return getattr(grid, 'kind', None)


def _rainfall_pending(dialog):
    free = is_free_basin_query(dialog.query)
    controller = getattr(dialog, '_basin_hydrology_controller', None)
    if controller is not None and controller.busy:
        task = getattr(controller, '_task', None)
        po_only = ('p0', 'po500', 'po_sources') if free else ('p0',)
        if getattr(task, 'kind', None) not in po_only:
            return True
    if getattr(dialog, '_pd_clip_task', None) is not None:
        return True
    po_edits = _PO_CLIPS if free else ('po',)
    for name in ('_clip_edit_task', '_clip_editor'):
        item = getattr(dialog, name, None)
        if item is not None and _edit_kind(item) not in po_edits:
            return True
    return False


def free_basin_runoff_context(dialog):
    """Use only the basic P₀ of the selected source on the active footprint."""
    controller = getattr(dialog, '_basin_hydrology_controller', None)
    if (controller is not None and controller.busy
            and getattr(getattr(controller, '_task', None), 'kind', None) != 'rainfall'):
        return None
    if any(_edit_kind(getattr(dialog, name, None)) in _PO_CLIPS
           for name in ('_clip_edit_task', '_clip_editor')):
        return None
    # This accessor already verifies the footprint, handles soil adjustments
    # and excludes deselected, unavailable and pending surfaces.
    record = dialog.rational_p0_input()
    if record is None or record[1] == 'none':
        return None
    if record[1] == 'internal' and dialog._internal_po_controller.busy:
        return None
    threshold = _number(record[2], zero=True)
    return None if threshold is None else dict(coefficient=None, threshold_mm=threshold)


def _read_inputs(dialog):
    analysis = dialog.analysis
    if (analysis is None or getattr(dialog, '_delineation_cleared', False)
            or getattr(dialog, '_task', None) is not None
            or not getattr(dialog, '_surface_valid', False)
            or not getattr(dialog, '_interpretations_valid', False)
            or getattr(dialog, '_surface_pending', False)
            or getattr(dialog, '_resolution_pending', False)):
        return None, 'Esperando a que termine la actualización de la cuenca SNCZI activa.', None

    free = is_free_basin_query(dialog.query)
    quantiles = dialog.basin_hydrology_widget.snapshot() if free else dialog.quantiles_widget.snapshot()
    period = _number(quantiles.get('input_period') if quantiles is not None else dialog.query.period)
    if period is not None and period <= 1:
        period = None
    values = analysis.values
    inputs = dict(area_km2=_number(values.get('area_km2')),
                  precipitation_mm=None,
                  concentration_time_h=_number(values.get('tc_h')),
                  torrentiality=None, return_period=period)
    if free:
        inputs['tc_10_85_h'] = _number(values.get('tc_10_85_h'))
    fingerprint = basin_fingerprint(analysis)
    basis = (fingerprint, float(analysis.cell_width), float(analysis.cell_height),
             inputs['area_km2'], inputs['concentration_time_h'], period)
    if inputs['area_km2'] is None or inputs['concentration_time_h'] is None:
        return inputs, 'Faltan A o Tc(L) válidos de la cuenca SNCZI activa.', basis
    if period is None:
        if free:
            return inputs, 'Elige el período de retorno en Lluvias Máximas.', basis
        return inputs, 'Falta un período de retorno válido en la consulta Q-T de SNCZI.', basis

    errors = []
    precipitation_identity = None
    station = getattr(dialog, '_saved_hidromet', None) if free else None
    if station and station.get('choice') != 'cedex':
        # Use the same uncorrected quantile as IC-5.2. The synthetic storm
        # applies its own areal reduction and still uses this basin's A, Tc, K.
        from .hidromet_rainfall import selected_pd
        try:
            inputs['precipitation_mm'] = selected_pd(station, period)
            precipitation_identity = ('hidromet', station['choice'], inputs['precipitation_mm'])
        except (KeyError, ValueError, TypeError, ArithmeticError):
            errors.append('Revisa la lluvia de HidroMET para el período elegido.')
    elif _rainfall_pending(dialog):
        errors.append('Esperando a Pd(T) de la cuenca activa en Lluvias Máximas.')
    else:
        state = quantiles if free else dialog.basin_hydrology_widget.snapshot()
        state_area = _number((state or {}).get('basin_area_m2'))
        active_area = _number(analysis.area_m2)
        if (state is None or state.get('basin_fingerprint') != fingerprint
                or state_area is None or active_area is None
                or not math.isclose(state_area, active_area, rel_tol=1e-8, abs_tol=1e-5)):
            errors.append('Esperando a las lluvias máximas de la cuenca SNCZI activa.')
        else:
            try:
                estimated = estimate_precipitation_input(state, period)
            except (ValueError, TypeError, KeyError, ArithmeticError):
                estimated = None
            mean = _number((estimated or {}).get('mean_mm'), zero=True)
            if mean is None:
                years = format_decimal(period, '.12g')
                errors.append(f'Pd(T{years}) no está disponible en Lluvias Máximas.')
            else:
                inputs['precipitation_mm'] = mean
                precipitation_identity = estimated['source_identity']

    controller = dialog._torrentiality_controller
    torrentiality_identity = None
    if controller.busy or controller.storm_pending:
        errors.append('Esperando al factor de torrencialidad de la cuenca SNCZI activa.')
    else:
        current = controller.rational_input()
        if current is not None and current[0] == fingerprint:
            mean = _number(current[2])
            if mean is not None:
                inputs['torrentiality'] = mean
                torrentiality_identity = tuple(current)
        if inputs['torrentiality'] is None:
            errors.append('Falta I1/Id válido de la cuenca SNCZI activa.')
    identity = (basis, precipitation_identity, torrentiality_identity)
    return inputs, ' '.join(errors), identity


class SNCZIStormController(QObject):
    """Publish storm inputs plus a separate runoff context for free outlets.

    Construction only connects the K commit signal: BasinDialog is still being
    built then. Its existing lifecycle calls refresh after hydrology, period,
    terrain and task-state changes. A refresh is synchronous so stale plots
    disappear before a new asynchronous computation starts.
    """
    def __init__(self, dialog, publish):
        super().__init__(dialog)
        self.dialog = dialog
        self._publish = publish
        self._disposed = False
        self._refreshing = False
        self._last = None
        dialog.torrentiality_changed.connect(self.refresh)

    def refresh(self, *_):
        dialog = self.dialog
        if (self._disposed or self._refreshing or dialog._disposed
                or is_rational_query(dialog.query)):
            return
        self._refreshing = True
        try:
            inputs, message, identity = _read_inputs(dialog)
            widget = dialog.storm_blocks_widget
            context = {}
            if is_free_basin_query(dialog.query):
                message = message.replace('cuenca SNCZI', 'cuenca')
                runoff_context = free_basin_runoff_context(dialog)
                calculation = getattr(dialog, 'scs_calculation_widget', None)
                if calculation is not None:
                    calculation.manual.set_runoff_context(runoff_context)
                context['runoff_context'] = runoff_context if not message else None
                identity = (identity, dialog.basin_hydrology_widget.selected_po_source())
            state = (inputs, message, identity, context)
            # A separate lifecycle guard may have invalidated the widget since
            # the last identical publication. Always release that guard once
            # all three committed basin data sources are current again.
            already_displayed = (widget.inputs == inputs and widget._input_message == message
                                 and (not context or widget._runoff_context == context['runoff_context']))
            if self._last == state and already_displayed:
                return
            self._publish(deepcopy(inputs), message=message, **context)
            self._last = deepcopy(state)
        finally:
            self._refreshing = False

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        try:
            self.dialog.torrentiality_changed.disconnect(self.refresh)
        except (TypeError, RuntimeError):
            pass
        self._publish = None
