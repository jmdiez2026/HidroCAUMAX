"""Editable intermediate values on the original Método racional form."""

from functools import partial

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLineEdit

from .native_decimal import format_decimal
from .hidromet_controller import active_state, estimate
from .rational_manual import calculate_manual, checked, FORMULAS, intensity_factor, number
from .rational_small import terrain_for


ROWS = {
    'area': 'txtArea', 'tc': 'txtConcentrationTime', 'distance': 'txtDistance',
    'highest': 'txtHighest', 'lowest': 'txtLowest', 'pd': 'txtRainfall',
    'ccc': 'txtClimateChangeCcc', 'fra': 'txtRainfallCorrection',
    'corrected': 'txtCorrectedRainfall', 'id': 'txtIntensityFactor',
    'torrentiality': 'txtI1Id', 'intensity': 'txtIntensity',
    'computed_rainfall': 'txtComputedRainfall', 'c': 'txtCFactor',
    'kt': 'txtUniformity', 'p0': 'txtP0', 'beta': 'txtP0Corrector',
    'ft': 'txtP0CorrectorReturnPeriod', 'p0_corrected': 'txtCorrectedP0',
}


KEYS = {name: key for key, name in ROWS.items()}


class RationalIntermediateEdits:
    """Keep automatic sources intact, including CAUMAX's hidden Fa multiplier.

    Each editor has two possible sources: the current automatic value and
    an explicit user edit. Only textEdited creates an override. A native
    recalculation, a changed raster or a refresh must never create one.
    """
    @classmethod
    def attach(cls, dialog, presentation, on_changed):
        if not all(isinstance(getattr(dialog, name, None), QLineEdit) for name in ROWS.values()):
            return None
        return cls(dialog, presentation, on_changed)

    def __init__(self, dialog, presentation, on_changed):
        self.dialog = dialog
        self.presentation = presentation
        self.on_changed = on_changed
        self.on_rainfall_edit = None
        self.overrides = {}
        self._terrain_tc = False
        self.result = None
        self._signature = None
        self._original_sources = None
        self._signals = []
        self._previous = {}
        fields = presentation.intermediate_fields()
        self.rows = {key: fields[name] for key, name in ROWS.items()}
        for key, field in self.rows.items():
            parent = field.native
            self._previous[key] = (parent.isReadOnly(), parent.isEnabled(), parent.focusPolicy())
            parent.setReadOnly(True)
            parent.setFocusPolicy(Qt.NoFocus)
            for signal, slot in ((field.editor.textEdited, partial(self._edited, key)),
                                 (field.editor.editingFinished, partial(self._finished, key))):
                signal.connect(slot)
                self._signals.append((signal, slot))
        dialog._hidrocaumax_intermediate_edits = self
        self.sync(force=True)

    @property
    def active(self):
        return bool(self.overrides) or active_state(self.dialog) is not None

    def _base(self):
        values = {key: field.native.text() for key, field in self.rows.items()}
        # Id and P(Tc) are derived from the exact inputs. The underlying
        # txtIntensityFactor is Fa, which must never be treated as mm/h.
        values.pop('id')
        values.pop('computed_rainfall')
        for name, value in self.presentation.consulted_values().items():
            values[KEYS[name]] = value
        return values

    def owns_native(self, widget):
        """Only our own read-only backing fields can accept automatic transfers."""
        return any(row.native is widget for row in self.rows.values())

    def accept_terrain(self, *, area=True):
        """A new terrain supersedes the previous A/Tc pair, not other user edits."""
        self._terrain_tc = True
        removed = self.overrides.pop('tc', None) is not None
        if area:
            removed |= self.overrides.pop('area', None) is not None
        return removed

    def _edited(self, key, text):
        if key in ('distance', 'highest', 'lowest', 'tc'):
            self._terrain_tc = False
        if text.strip():
            self.overrides[key] = text
        else:
            self.overrides.pop(key, None)
        if key == 'pd' and self.on_rainfall_edit is not None:
            try:
                value = checked('pd', text) if text.strip() else None
            except ValueError:
                pass  # Keep the last valid quantile while editing an incomplete number.
            else:
                self.on_rainfall_edit(value)
        self.sync(force=True)
        if key not in self.overrides:
            # Backspace restores the formula. Subsequent typing replaces
            # that restored result instead of appending to it.
            self.rows[key].editor.selectAll()

    def _finished(self, key):
        if key in self.overrides:
            self._render(key, finished=True)

    def _render(self, key, *, finished=False):
        field = self.rows[key]
        hint = 'Escribe para sustituir el valor automático.'
        text = None
        if self.result is not None:
            value = self.result.values[key]
            text = '' if value is None else format_decimal(value, '.2f')
            if key == 'area' and value is not None and terrain_for(self.dialog) is not None:
                text = format_decimal(value, '.6f').rstrip('0').rstrip(',')
            if key in self.overrides:
                hint = 'Valor manual. Borra la casilla para recuperar el valor automático.'
                if value is None or (field.editor.hasFocus() and not finished):
                    text = self.overrides[key]
            if key in self.result.errors:
                hint = self.result.errors[key] + '\n' + hint
            if key == 'area' and 'area_limit' in self.result.errors:
                hint = self.result.errors['area_limit'] + '\n' + hint
        marker = ''
        if key in self.overrides:
            marker = 'error' if key in self.result.errors else 'manual'
        field.editor.setProperty('hidrocaumaxOverride', marker)
        field.edit_hint = (hint + '\n' + FORMULAS.get(key, '')).strip()
        field.effective_text = text
        field._native_changed(field.native.text())
        field._fit()

    def sync(self, *, force=False):
        for field in self.rows.values():
            if not field.native.isEnabledTo(self.dialog):
                field.native.setEnabled(True)
        combo = getattr(self.dialog, 'comboReturnPeriod', None)
        period = combo.currentText() if combo is not None else ''
        ordinary = getattr(self.dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None and ordinary.isChecked():
            period = self.dialog.txtResultReturnPeriod.text()
        base = self._base()
        station = active_state(self.dialog)
        signature = (base, period, dict(self.overrides), id(station))
        if not force and signature == self._signature:
            return
        self._signature = signature
        was_active = self.result is not None
        if self.active:
            if not was_active:
                self._original_sources = dict(base)
            # CAUMAX can leave I and C from the last flow in their widgets
            # while refreshing the basin for another period. Never reuse
            # those results with new rainfall, new Tc or a different Po.
            current = dict(base)
            for target, sources in (
                    ('intensity', ('tc', 'torrentiality', 'corrected')),
                    ('p0_corrected', ('p0', 'beta', 'ft')),
                    ('c', ('corrected', 'p0', 'beta', 'ft', 'p0_corrected'))):
                if any(base.get(k) != self._original_sources.get(k) for k in sources):
                    current.pop(target, None)
            edits = self.overrides
            imported = station is not None and 'pd' not in edits
            if imported:
                # Treat station Pd as a fresh input so FRA and Ccc are applied
                # once, but leave the editor free of any manual override.
                edits = dict(edits, pd=estimate(station, float(period.replace(',', '.'))))
            if self._terrain_tc and {'distance', 'highest', 'lowest'} & edits.keys():
                edits = dict(edits, tc=base['tc'])
            self.result = calculate_manual(edits, period=period, native=current,
                                           exact_area=terrain_for(self.dialog) is not None)
            if imported:
                self.result.origins['pd'] = 'hidromet'
        else:
            self.result = self._original_sources = None
        for key in self.rows:
            self._render(key)
        if self.active or was_active:
            self.on_changed(self.result)

    def reset(self):
        self._terrain_tc = False
        if self.active or self.result is not None:
            self.overrides.clear()
            self.sync(force=True)

    def effective_inputs(self):
        """Return effective numbers using the original input snapshot schema."""
        values = self.result.values
        snapshot = {name: values[key] for key, name in ROWS.items()
                    if key not in ('ccc', 'computed_rainfall', 'id')}
        try:
            if {'tc', 'distance', 'highest', 'lowest', 'torrentiality'} & self.overrides.keys():
                factor = intensity_factor(values['tc'], values['torrentiality'])
            else:
                factor = number(self.dialog.txtIntensityFactor.text())
        except (ValueError, ArithmeticError, TypeError):
            factor = None
        snapshot['txtIntensityFactor'] = factor
        return snapshot

    def edited_names(self):
        names = {ROWS[key] for key in self.overrides if key != 'id'}
        if active_state(self.dialog):
            names.add('txtRainfall')
        return names

    def dispose(self):
        for signal, slot in self._signals:
            signal.disconnect(slot)
        self._signals.clear()
        for key, field in self.rows.items():
            read_only, enabled, focus = self._previous[key]
            field.native.setReadOnly(read_only)
            field.native.setEnabled(enabled)
            field.native.setFocusPolicy(focus)
            field.edit_hint = field.effective_text = None
        del self.dialog._hidrocaumax_intermediate_edits
