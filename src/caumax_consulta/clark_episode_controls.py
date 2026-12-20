"""Editable Clark episode settings. Capture on the GUI thread, restore without recalculation."""
from contextlib import ExitStack
from datetime import datetime, timedelta
import math

import numpy as np
from qgis.PyQt.QtCore import QDateTime, QSignalBlocker

from .clark_engine import MAX_STEPS, _number
from .clark_compare import SavedHydrograph, NAMES

_FACTORS = {'I': 2.4191, 'II': 1., 'III': .4417}


def capture_controls(d):
    """Keep the original editable rain intervals separately from the computed time series."""
    t, a = d.rain_table, d.animation
    manual = t.manual_values()
    if t._manual:
        manual.extend(t._manual_values[len(t._ends):])  # temporarily shortened period
    comparisons = [None if s is None else dict(name=s.name, path=s.path, start=s.start.isoformat(),
                   step=s.step, q=s.discharge.tolist()) for s in d.comparison.slots]
    return dict(
        clark=d.clark.isChecked(), modclark=d.modclark.isChecked(),
        tc_h=d.tc.value(), coefficient=d.c.value(), k_h=d._storage_hours(),
        po_edited=d._po_edited, po_ii_mm=d._base_po(), po_effective_mm=d._effective_po(),
        moisture=('I', 'II', 'III')[d.moisture.currentIndex()], po_factor=d.moisture.currentData(),
        mode=d.storm_mode.currentData(), storm_label=d._storm_label if d._result is not None else '',
        start=d._instant().isoformat(), end=d._instant(True).isoformat(),
        count=d.count.currentText(), minutes=d.minutes.currentText(), by_count=d._by_count,
        manual_period=[dt.isoformat() for dt in d._manual_period] if d._manual_period else [],
        imported=list(d._imported or ()), manual=manual, ends=list(t._ends),
        table_start=(t._start or d._instant()).isoformat(), table_manual=t._manual,
        dt_min=d.dt.value(), iso=d.iso.value(), automatic_end=d.recession_mode.currentData(),
        recession=d.recession.value(), sim_end=d.sim_end.dateTime().toPyDateTime().isoformat(),
        auto=d.auto_recalculate.isChecked(), calculated=d._calculated_once,
        cumulative=d.rain_cumulative.isChecked(), axis=d.axis_minutes.value(),
        amplitude=d.area_amplitude.value(), histogram=d.area_mode.currentData(),
        visible=dict(d.time_area_plot.visible), split=d.input_splitter.sizes(), tab=d.tabs.currentIndex(),
        rain_row=t.currentRow(), series_row=d.table.currentIndex().row(), area_row=d.area_table.currentIndex().row(),
        variable=a.variable.currentData(), frame=a.slider.value(), stride=a.stride.value(),
        speed=a.speed.value(), loop=a.loop.isChecked(), comparison_step=d.comparison.step.value(),
        comparisons=comparisons, comparison_row=d.comparison.table.currentRow())


def _check(valid):
    if not valid:
        raise ValueError('Configuración del episodio incompatible con la cuenca o con el cálculo guardado.')


def _date(text, whole_minute=False):
    dt = datetime.fromisoformat(text)
    _check(dt.tzinfo is None and dt >= datetime(1752, 9, 14))
    if whole_minute:
        _check(dt.second == dt.microsecond == 0)
    return dt


def _numeric(x):
    return type(x) in (int, float) and math.isfinite(x)


def _check_times(times, start):
    _check(isinstance(times, list) and len(times) <= MAX_STEPS)
    previous = 0.
    for value in times:
        _check(_numeric(value) and previous < value)
        previous = value
    if times:
        start + timedelta(seconds=times[-1]+30)  # displayed dates round to minutes


def validate_controls(state, context, result):
    """Only plain-data checks here. No Qt mutation before all controls have been checked."""
    try:
        _validate(state, context, result)
    except (AttributeError, IndexError, KeyError, TypeError, OverflowError) as error:
        raise ValueError('Configuración de Clark o ModClark incompleta o no válida.') from error


def _validate(s, context, result):
    for key in ('clark', 'modclark', 'po_edited', 'by_count', 'table_manual', 'automatic_end',
                'auto', 'calculated', 'cumulative', 'histogram', 'loop'):
        _check(type(s[key]) is bool)
    for key, lo, hi in (('iso', 1, MAX_STEPS), ('recession', 0, 9999), ('axis', 1, 1440),
                        ('tab', 0, 5), ('frame', 0, MAX_STEPS), ('stride', 1, 1000),
                        ('speed', 250, 5000), ('comparison_step', 1, 1440),
                        ('rain_row', -1, MAX_STEPS), ('series_row', -1, MAX_STEPS),
                        ('area_row', -1, MAX_STEPS*3), ('comparison_row', -1, MAX_STEPS*2)):
        _check(type(s[key]) is int and lo <= s[key] <= hi)
    for key, lo, hi in (('tc_h', 0, 10000), ('coefficient', .01, 100), ('dt_min', .02, 60000000),
                        ('amplitude', 1, 60000000)):
        _check(_numeric(s[key]) and lo <= s[key] <= hi)
    _check(s['mode'] in ('manual', 'synthetic') and s['k_h'] == s['tc_h']*s['coefficient'])
    _check(s['moisture'] in _FACTORS and s['po_factor'] == _FACTORS[s['moisture']])
    po = s['po_ii_mm']
    if s['po_edited']:
        _check(context.po_mean is not None and _numeric(po) and 0 <= po <= 10000)
    else:
        _check(po == context.po_mean)
    _check(s['po_effective_mm'] == (None if po is None else po*s['po_factor']))
    start, end = _date(s['start'], True), _date(s['end'], True)
    sim_end = _date(s['sim_end'])
    _check(len(s['manual_period']) in (0, 2))
    period = [_date(v, True) for v in s['manual_period']]
    _check_times(s['ends'], _date(s['table_start'], True))
    _check_times(s['imported'], period[0] if period else start)
    _check(isinstance(s['manual'], list) and len(s['manual']) <= MAX_STEPS)
    for value in [s['storm_label'], s['count'], s['minutes'], *s['manual']]:
        _check(isinstance(value, str) and len(value) <= 32767)
    _check(s['variable'] in ('runoff_inc', 'loss_inc', 'routed_q', 'runoff_cum', 'loss_cum'))
    _check(len(s['split']) == 2 and all(type(v) is int and 0 <= v < 100000 for v in s['split']))
    _check(all(k in NAMES and type(v) is bool for k, v in s['visible'].items()))
    _check(len(s['comparisons']) == 2)
    for other in s['comparisons']:
        if other is None:
            continue
        _check(other['name'] in NAMES.values() and isinstance(other['path'], str) and len(other['path']) <= 32767)
        _check(_numeric(other['step']) and other['step'] > 0 and 1 <= len(other['q']) <= MAX_STEPS)
        _date(other['start']) + timedelta(seconds=other['step']*len(other['q']))
        _check(all(_numeric(x) and 0 <= x < 1.e20 for x in other['q']))
    if result is None:  # an editable draft can contain empty cells or an unfinished period
        return
    e = result['event']
    expected = {key for key, on in (('clark', s['clark']), ('modclark_ki', s['modclark'])) if on}
    _check(set(result['methods']) == expected and s['frame'] < len(result['rain']))
    _check(e.start == start and e.step_seconds == s['dt_min']*60 and list(e.rain_ends) == s['ends'])
    _check(e.end.replace(microsecond=0) == sim_end.replace(microsecond=0))
    _check(result['tc_h'] == s['tc_h'] and result['r_h'] == s['k_h'])
    _check(result['po_ii_mm'] == po and result['po_mean_mm'] == s['po_effective_mm'])
    _check(result['antecedent_moisture'] == s['moisture'] and result['po_factor'] == s['po_factor'])
    if s['mode'] == 'manual':
        _check(s['table_manual'] and period == [start, end] and int(s['count']) == len(s['ends']))
        _check(not s['imported'] or s['imported'] == s['ends'])
        _check([_number(x) for x in s['manual'][:len(s['ends'])]] == list(e.rain_mm))
    else:
        _check(not s['table_manual'] and list(context.storm_ends) == s['ends'])
        _check(list(context.storm_depths) == list(e.rain_mm))


def restore_controls(d, s):
    """Restore after selecting the basin, before installing the saved result and grid."""
    d._recalc_timer.stop()
    d._calculated_once = False
    start, end = _date(s['start']), _date(s['end'])
    manual = s['mode'] == 'manual'
    with ExitStack() as stack:
        for field in (d.storm_mode, d.start, d.start_time, d.end, d.end_time, d.po_threshold,
                      d.tc, d.c, d.moisture, d.dt, d.recession_mode, d.recession, d.auto_recalculate,
                      d.iso, d.clark, d.modclark, d.sim_end, d.area_amplitude):
            stack.enter_context(QSignalBlocker(field))
        d.tc.setValue(s['tc_h'])
        d.c.setValue(s['coefficient'])
        d.r.setValue(d._storage_hours())
        d.clark.setChecked(s['clark'])
        d.modclark.setChecked(s['modclark'])
        d._po_edited = s['po_edited']
        d.po_threshold.setValue(s['po_ii_mm'] or 0.)
        d.restore_po.setEnabled(d._po_edited)
        d.moisture.setCurrentIndex(d.moisture.findData(s['po_factor']))
        d.storm_mode.setCurrentIndex(d.storm_mode.findData(s['mode']))
        d.storm_mode.setToolTip(d.storm_mode.currentText())
        d.start.setDate(start.date())
        d.start_time.setCurrentIndex(start.hour*60 + start.minute)
        d._set_final(end)
        d._by_count = s['by_count']
        d._imported = tuple(s['imported']) or None
        d._manual_period = tuple(_date(dt) for dt in s['manual_period']) or None
        if manual:
            d._manual_period = (start, end)
        d.minutes.setEditText(s['minutes'])
        d.count.setEditText(s['count'])
        d.dt.setValue(s['dt_min'])
        d.recession_mode.setCurrentIndex(d.recession_mode.findData(s['automatic_end']))
        d.recession.setValue(s['recession'])
        d.sim_end.setEnabled(not s['automatic_end'])
        d.recession.setEnabled(s['automatic_end'])
        d.auto_recalculate.setChecked(s['auto'])
        # Clear any prior manual cache. Restore even rows temporarily outside the current period.
        t = d.rain_table
        t.set_schedule(True, (), start, s['manual'])
        d._update_moisture()
        d._storm_mode_changed()
        if d._error or (manual and tuple(s['ends']) != t._ends):
            # A draft can have an incomplete date; never round-trip exact times via minute text.
            t.set_schedule(s['table_manual'], s['ends'], _date(s['table_start']), s['manual']
                           if s['table_manual'] else [str(v).replace('.', ',') for v in d._context.storm_depths])
            d._refresh_rain_preview()
        d._iso_default = len(s['ends']) or None
        d.iso.setValue(s['iso'])
        d.area_amplitude.setValue(s['amplitude'])
        d.sim_end.setDateTime(QDateTime(_date(s['sim_end'])))
        d._calculated_once = s['calculated']
        d._storm_label = s['storm_label']
    d._recalc_timer.stop()
    d.rain_cumulative.setChecked(s['cumulative'])
    d.axis_minutes.setValue(s['axis'])
    d.area_mode.setCurrentIndex(d.area_mode.findData(s['histogram']))


def restore_view(d, s):
    """Restore local view preferences only. Do not start playback or create QGIS layers."""
    a = d.animation
    a.speed.setValue(s['speed'])
    a.stride.setValue(s['stride'])
    a.loop.setChecked(s['loop'])
    a.variable.setCurrentIndex(a.variable.findData(s['variable']))
    a.slider.setValue(s['frame'])
    d.time_area_plot.visible.update(s['visible'])
    d.time_area_plot.update()
    compare = d.comparison
    compare.step.setValue(s['comparison_step'])
    compare.slots = [None if item is None else SavedHydrograph(
        item['name'], item['path'], _date(item['start']), item['step'], np.asarray(item['q'], dtype=float))
        for item in s['comparisons']]
    compare.refresh()
    if s['comparison_row'] >= 0:
        compare.select_row(s['comparison_row'])
    if 0 < s['rain_row'] < d.rain_table.rowCount():
        d.rain_table.setCurrentCell(s['rain_row'], 1)
    d._link_plot_row(d.table, s['series_row'])
    d._link_plot_row(d.area_table, s['area_row'])
    d.input_splitter.setSizes(s['split'])
    d.tabs.setCurrentIndex(s['tab'])
