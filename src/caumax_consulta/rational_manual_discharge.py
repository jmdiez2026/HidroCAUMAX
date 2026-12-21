"""Peak-flow frequency for a manual 5.2-IC calculation without a watershed."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

from .native_decimal import format_decimal
from .rational_frequency import FrequencyPoint, PERIODS, RationalFrequency
from .rational_frequency_dialog import PeakFlowTable, RationalFrequencyWidget
from .rational_manual_series import manual_rainfall_curve
from .rational_manual import calculate_manual


def _anchor(result, context, period):
    """Keep the live event intact and apply each other period's own rainfall."""
    if period == result.period:
        return FrequencyPoint(period, result.flow, 'Método racional manual',
                              'Periodo y caudal del formulario, con todos los valores introducidos.'
                              if result.flow is not None else 'Completa el cálculo en el formulario.')

    return _rainfall_anchor(result, context, period, getattr(context, 'rainfall', {}).get(period))


def _rainfall_anchor(result, context, period, rainfall):
    """Recompute a supporting event from the raw Pd of one source."""
    if rainfall is None:
        return FrequencyPoint(period, None, 'Sin datos', 'Falta Pd para este periodo.')
    regional = getattr(context, 'correctors', {}).get(period, {})
    rates = getattr(context, 'climate', {})
    # These are the inputs common to the same basin at all return periods.
    # In particular, never transfer I(Tc), C or a corrected rainfall from
    # the chosen event to a different return period.
    values = result.values
    inputs = {k: values[k] for k in ('area', 'tc', 'fra', 'torrentiality', 'fa', 'kt', 'p0')
              if values[k] is not None or result.origins[k] == 'manual'}
    inputs['pd'] = rainfall
    if result.origins['ccc'] == 'manual':
        default_rate = values['ccc']
    else:
        default_rate = None if getattr(context, 'scenario', None) else 0.
    active = period == result.period
    inputs['ccc'] = values['ccc'] if active else rates.get(period, default_rate)
    if inputs['ccc'] is None:
        return FrequencyPoint(period, None, 'Sin datos', 'Falta Ccc para este periodo.')
    for key in ('beta', 'ft'):
        inputs[key] = values[key] if active or result.origins[key] == 'manual' else regional.get(key)
    if active and result.origins['p0_corrected'] == 'manual':
        inputs['p0_corrected'] = values['p0_corrected']
    event = calculate_manual(inputs, period=period)
    if event.flow is None:
        message = ('Faltan correctores de Po para este periodo.'
                   if inputs['beta'] is None or inputs['ft'] is None
                   else 'Revisa los datos comunes del método racional.')
        return FrequencyPoint(period, None, 'Sin datos', message)
    terms = (('Pd', 'pd', ' mm'), ('Ccc', 'ccc', ' %'), ('βm', 'beta', ''),
             ('FT', 'ft', ''), ('C', 'c', ''), ('I(Tc)', 'intensity', ' mm/h'))
    note = ' · '.join(f'{name} = {format_decimal(event.values[key], ".3f")}{unit}'
                      for name, key, unit in terms)
    return FrequencyPoint(period, event.flow, 'Método racional', note)


def manual_frequency(result, context=None):
    """The graph requires at least one valid flow, including a valid zero."""
    if result is None or result.period is None or 'area_limit' in result.errors:
        return None
    points = tuple(_anchor(result, context, t) for t in sorted({*PERIODS, result.period}))
    if result.flow is not None:
        return RationalFrequency(points, result.period, result.flow)
    # A missing CEDEX quantile at T should not suppress valid other periods.
    first = next((p for p in points if p.flow is not None), None)
    if first is not None:
        return RationalFrequency(points, first.period, first.flow)
    return None


def manual_comparison(result, context, model):
    """Separate the reference Qp from the effective manual calculation."""
    if result is None or result.period is None or 'area_limit' in result.errors:
        return (), ()
    selected = {point.period: point for point in model.points} if model else {}
    external_periods = getattr(context, 'manual_periods', ())
    originals = getattr(context, 'cedex', None)
    if originals is None:
        # Legacy contexts can provide original means in the sampling records.
        originals = {t: pd for t, pd in getattr(context, 'rainfall', {}).items()
                     if t not in external_periods}
        for t, record in getattr(context, 'rainfall_records', {}).items():
            if record.get('mean_mm') is not None:
                originals[t] = record['mean_mm']

    cedex, external = [], []
    for period in sorted({*PERIODS, result.period}):
        active = period == result.period
        rainfall = result.values['pd'] if active else getattr(context, 'rainfall', {}).get(period)
        manual = result.origins['pd'] in ('manual', 'hidromet') if active else period in external_periods
        point = selected.get(period)
        if manual and rainfall is not None and point and point.flow is not None:
            external.append(FrequencyPoint(period, point.flow, 'Externo', point.note))
        original = originals.get(period)
        if active and result.origins['pd'] == 'raster':
            original = rainfall
        if original is None:
            continue
        # The accepted external event remains untouched. Recompute the CEDEX
        # reference with its own Pd, including at the active return period.
        if manual or rainfall != original or point is None:
            # An invalid shared operand must not be bypassed to supply a
            # reference for the same invalid event.
            if active and set(result.errors) - {'pd'}:
                continue
            point = _rainfall_anchor(result, context, period, original)
        if point.flow is not None:
            cedex.append(FrequencyPoint(period, point.flow, 'CEDEX', point.note))
    return tuple(cedex), tuple(external)


class ManualDischargeWidget(QWidget):
    """Reuse the linked Qp table, plot and bidirectional frequency queries."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.frequency = None
        self._disposed = False
        self._labels = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.heading = QLabel('Caudales máximos del Método Racional IC-5.2', self)
        self.heading.setWordWrap(True)
        font = self.heading.font()
        font.setBold(True)
        self.heading.setFont(font)
        layout.addWidget(self.heading)
        self.pending = QLabel(self)
        self.pending.setWordWrap(True)
        layout.addWidget(self.pending)
        self.pending_table = PeakFlowTable(self)
        layout.addWidget(self.pending_table, 0, Qt.AlignLeft)
        layout.addStretch()
        self.update_result(None)

    def update_result(self, result, context=None):
        if self._disposed:
            return
        model = manual_frequency(result, context)
        cedex, external = manual_comparison(result, context, model)
        notes = []
        if model is None and cedex:
            notes.append('Solo se muestran los caudales de referencia del CEDEX.')
        if getattr(context, 'loading', False):
            notes.append('Consultando los datos del punto de estudio…')
        elif model is None:
            errors = result.errors if result is not None else {}
            notes.append(errors.get('area_limit') or errors.get('period') or
                         'Completa los datos del método racional para calcular el caudal punta.')
        elif len(cedex) == 1:
            notes.append('Para trazar la curva se necesitan caudales Qp-CEDEX de al menos dos periodos.')
        if result is not None:
            common = [f'{name} = {format_decimal(result.values[key])}'
                      for key, name in (('beta', 'βm'), ('ft', 'FT'))
                      if result.origins[key] == 'manual' and result.values[key] is not None]
            if common:
                notes.append(' · '.join(common) + ' en todos los periodos.')
            if any(result.origins[k] == 'manual' for k in
                   ('corrected', 'id', 'intensity', 'p0_corrected', 'c')):
                notes.append('Las magnitudes derivadas que has fijado solo se aplican al periodo del formulario.')
        self.pending.setText(' '.join(notes))
        self.pending.setVisible(bool(notes))
        rainfall = manual_rainfall_curve(result, context)
        self.pending_table.setVisible(model is None)
        if model is None:
            self.pending_table.set_pending(rainfall)
            self.pending_table.set_comparison(cedex, external)
        if self.frequency is not None and self.frequency.model == model:
            self.frequency.table.set_rainfall(rainfall)
            self.frequency.set_comparison(cedex, external)
            self.frequency._queue_table_fit()
            return
        previous = self.frequency
        self._clear()
        if model is not None:
            self.frequency = view = RationalFrequencyWidget(model, self, embedded=True, manual=True)
            view.table.set_rainfall(rainfall)
            view.set_comparison(cedex, external)
            view.labels_check.setChecked(self._labels)
            if (previous is not None and previous.query_model.accepted_flow is not None
                    and view.query_model.accepted_flow is not None):
                # Preserve a query typed by the user, recomputing its value
                # from the new curve. Default values follow the active event.
                for old, new, default, refresh in (
                        (previous.period_spin, view.period_spin, previous.query_model.accepted_period,
                         view.estimate_forward),
                        (previous.flow_spin, view.flow_spin, previous.query_model.accepted_flow,
                         view.estimate_inverse)):
                    if old.value() != round(default, old.decimals()):
                        new.setValue(old.value())
                        refresh(add=False)
            self.layout().insertWidget(self.layout().count() - 1, view)

    def _clear(self):
        if self.frequency is not None:
            self._labels = self.frequency.labels_check.isChecked()
            self.layout().removeWidget(self.frequency)
            self.frequency.hide()
            self.frequency.deleteLater()
            self.frequency = None

    def dispose(self):
        self._disposed = True
        self._clear()
