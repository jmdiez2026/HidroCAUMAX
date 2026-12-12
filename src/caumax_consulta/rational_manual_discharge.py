"""Peak-flow frequency for a manual 5.2-IC calculation without a watershed."""

from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

from .native_decimal import format_decimal
from .rational_frequency import FrequencyPoint, PERIODS, RationalFrequency
from .rational_frequency_dialog import RationalFrequencyWidget
from .rational_manual import calculate_manual


def _anchor(result, context, period):
    """Keep the live event intact and apply each other period's own rainfall."""
    if period == result.period:
        return FrequencyPoint(period, result.flow, 'Método racional manual',
                              'Periodo y caudal del formulario, con todos los valores introducidos.'
                              if result.flow is not None else 'Completa el cálculo en el formulario.')

    rainfall = getattr(context, 'rainfall', {}).get(period)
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
    inputs['ccc'] = rates.get(period, default_rate)
    if inputs['ccc'] is None:
        return FrequencyPoint(period, None, 'Sin datos', 'Falta Ccc para este periodo.')
    for key in ('beta', 'ft'):
        inputs[key] = values[key] if result.origins[key] == 'manual' else regional.get(key)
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
        layout.addStretch()
        self.update_result(None)

    def update_result(self, result, context=None):
        if self._disposed:
            return
        model = manual_frequency(result, context)
        notes = []
        if getattr(context, 'loading', False):
            notes.append('Consultando los datos del punto de estudio…')
        elif model is None:
            errors = result.errors if result is not None else {}
            notes.append(errors.get('area_limit') or errors.get('period') or
                         'Completa los datos del método racional para calcular el caudal punta.')
        elif len(model.known) == 1:
            notes.append('Para trazar la curva, completa los datos de otros periodos.')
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
        if self.frequency is not None and self.frequency.model == model:
            return
        previous = self.frequency
        self._clear()
        if model is not None:
            self.frequency = view = RationalFrequencyWidget(model, self, embedded=True, manual=True)
            view.labels_check.setChecked(self._labels)
            if previous is not None:
                # Preserve a query typed by the user, recomputing its value
                # from the new curve. Default values follow the active event.
                for old, new, default, refresh in (
                        (previous.period_spin, view.period_spin, previous.model.accepted_period,
                         view.estimate_forward),
                        (previous.flow_spin, view.flow_spin, previous.model.accepted_flow,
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
