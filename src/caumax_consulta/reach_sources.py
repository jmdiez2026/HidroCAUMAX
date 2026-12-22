"""Read the current hydrologic calculations on the UI thread, without changing them."""
from dataclasses import dataclass
from datetime import datetime
import math
from types import SimpleNamespace

from osgeo import osr

from .clark_output import NAMES
from .rational_frequency import frequency_from_query


@dataclass(frozen=True)
class ReachSource:
    label: str
    outlet: tuple[float, float]
    peak: float
    inflow: tuple[float, ...] | None = None
    dt: float | None = None
    start: datetime | None = None


def _outlet(x, y, wkt):
    """Hydraulic terrain and drainage are in ETRS89 / UTM zone 30N."""
    source = osr.SpatialReference()
    if not wkt or source.ImportFromWkt(wkt):
        raise ValueError('Falta el sistema de referencia del cierre.')
    target = osr.SpatialReference()
    target.ImportFromEPSG(25830)
    for crs in (source, target):
        crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    x, y = float(x), float(y)
    if not source.IsSame(target):
        x, y, _ = osr.CoordinateTransformation(source, target).TransformPoint(x, y)
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError('Cierre fuera del sistema de referencia.')
    return x, y


def _hydrographs(dialog):
    if (dialog is None or dialog._disposed or dialog._task is not None
            or dialog._result is None or dialog._context is None):
        return
    from .clark_dialog import _capture_source
    result, context = dialog._result, dialog._context
    index = dialog.basin.currentIndex()
    if not 0 <= index < len(dialog._dialogs):
        return
    # A linked basin can change while the hydrograph window remains open.
    current = _capture_source(dialog._dialogs[index])
    if (current.fingerprint != context.fingerprint or current.po_mean != context.po_mean
            or current.po_path != context.po_path or current.directions != context.directions
            or current.area != result['area_m2']):
        return
    event = result['event']
    if (dialog.storm_mode.currentData() == 'synthetic'
            and (event.rain_ends != current.storm_ends or event.rain_mm != current.storm_depths)):
        return
    analysis = context.analysis
    outlet = _outlet(analysis.outlet_x, analysis.outlet_y, analysis.crs_wkt)
    if outlet != _outlet(current.analysis.outlet_x, current.analysis.outlet_y, current.analysis.crs_wkt):
        return
    dt = float(event.step_seconds)
    if not math.isfinite(dt) or dt <= 0:
        return
    for name, data in result['methods'].items():
        # No graphical origin row: each q is the mean over a full model interval.
        flow = tuple(map(float, data['q']))
        peak = float(data['peak_m3s'])
        if (not flow or len(flow) != len(result['rain']) or peak <= 0
                or not all(math.isfinite(q) and q >= 0 for q in flow)
                or not math.isclose(peak, max(flow), rel_tol=1e-10)):
            continue
        label = f"{NAMES[name]} · {event.start:%d/%m/%Y %H:%M}"
        yield ReachSource(label, outlet, peak, flow, dt, event.start)


def _quantiles(model, outlet, name='Método racional'):
    if model is None:
        return
    # Use only calculated anchors. Do not interpolate a missing discharge.
    for period, flow in model.known:
        if math.isfinite(flow) and flow > 0 and 2 <= period <= 500:
            stamp = f'{period:g}'.replace('.', ',')
            yield ReachSource(f'{name} · T = {stamp} años', outlet, float(flow))


def _basin_results(display):
    if (display._disposed or display.analysis is None or not display._surface_valid
            or display._surface_pending or display._resolution_pending
            or getattr(display, '_delineation_cleared', False)
            or getattr(display, '_incoming_rational_query', None) is not None):
        return
    query = display.query
    if query.source_kind == 'free_basin':
        from .free_basin_rational import flow_record
        official = getattr(display, '_free_maximum', None)
        if official:
            point = official['point']
            click = _outlet(point['x'], point['y'], point['crs_wkt'])
            for period, flow in zip(official['periods'], official['flows']):
                if flow is not None and math.isfinite(flow) and flow > 0:
                    yield ReachSource(f'SNCZI · celda del clic · T = {period} años', click, flow)
        saved = getattr(display, '_free_flow', None)
        if not saved or flow_record(display.analysis, saved['result']) != saved:
            return
        panel = display.rational_frequency_widget
        if panel.frequency is None or panel._calculation_identity != (None, saved['result']):
            return
        analysis = display.analysis
        outlet = _outlet(analysis.outlet_x, analysis.outlet_y, analysis.crs_wkt)
        yield from _quantiles(panel.frequency.model, outlet, 'IC-5.2 · Cierre libre')
        return
    if query.source_kind != 'rational':
        return
    context = query.rational_context
    accepted = context['flow_result']
    if (context['flow_status'] != 'calculated' or not accepted
            or accepted['period'] != query.period or accepted['flow'] != query.flow):
        return
    # The live model already discards Q values after edits to external Pd.
    panel = display.rational_frequency_widget
    if (panel.frequency is None or panel._calculation_identity !=
            (context['fingerprint'], accepted)):
        return
    point = context['outlet']
    outlet = _outlet(point['x'], point['y'], context['crs_wkt'])
    yield from _quantiles(panel.frequency.model, outlet)


def _rational(bridge, binding):
    if binding.calculating:
        return
    if binding.manual_mode.active:
        panel = binding.manual_mode.panel
        if (panel._disposed or panel.point is None or panel.result is None
                or panel._refresh_timer.isActive()):
            return
        from .rational_manual_discharge import manual_frequency
        outlet = _outlet(panel.point.x(), panel.point.y(), panel.crs.toWkt())
        model = manual_frequency(panel.result, panel.series.context(panel.result))
        yield from _quantiles(model, outlet, 'Método racional manual')
        return
    result = binding.flow_result
    if (not binding.basin_ready or not result or binding.automatic_running
            or binding.recalculation_timer.isActive() or binding.picked_point_request
            or binding.flow_signature != bridge._flow_signature(binding)
            or binding.basin_stamp != bridge._basin_stamp(binding.dialog)
            or binding.source_signature != bridge._source_signature(binding.dialog)):
        return
    display = bridge._linked_basin(binding)
    if display is not None:
        if (binding.basin_display_basis == bridge._display_basis(binding)
                and display.query.rational_context.get('flow_result') == result):
            yield from _basin_results(display)
        return
    # The native calculation may be complete before Análisis Cuenca is opened.
    x, y, crs = bridge._study_point(binding)
    query = SimpleNamespace(period=result['period'], flow=result['flow'],
                            rational_context={'flow_result': result})
    yield from _quantiles(frequency_from_query(query), _outlet(x, y, crs.toWkt()))


def sources(plugin):
    """Return immutable, independently verified scenarios from still-open studies."""
    scenarios = []
    def collect(candidates):
        try:
            scenarios.extend(candidates)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError, RuntimeError,
                ArithmeticError, OSError):
            # A closing source dialog or an incomplete study cannot supply a rate.
            return
    collect(_hydrographs(getattr(plugin, '_clark_dialog', None)))
    bridge = getattr(plugin, '_rational_layers', None)
    bindings = getattr(bridge, '_bindings', {})
    for binding in bindings.values():
        collect(_rational(bridge, binding))
    for native, display in getattr(plugin, '_dialogs', {}).items():
        if id(native) not in bindings:
            collect(_basin_results(display))
    for display in getattr(plugin, '_saved_dialogs', ()):
        collect(_basin_results(display))
    return list(dict.fromkeys(scenarios))
