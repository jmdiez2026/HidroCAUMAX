"""Reversible presentation of native rational inputs and derived values.

This controller never changes a numerical input, invokes a calculator, or
changes an edit flag. Its reference is supplied only by a native calculation
or by the explicit reference saved with a historical result.
"""

import math
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtWidgets import QLabel, QLineEdit

from .native_decimal import DECIMAL_FIELDS
from .rational_precipitation_link import install_precipitation_link


FINAL_FIELDS = frozenset(('txtArea', 'txtIntensity', 'txtCFactor', 'txtUniformity'))
CORRECTOR_COLOR = '#003366'
RAINFALL_BACKGROUND = '#FFF2F2'
CLIMATE_BACKGROUND = '#ECF8FF'
_ATTRIBUTE = '_hidrocaumax_rational_value_styles'
_LABELS = ('label', 'label_18', 'label_4', 'label_3', 'label_14', 'labelIntensity',
           'label_10', 'label_7', 'labelCorrectedRainfall', 'label_12', 'label_11',
           'label_19', 'labelCFactor', 'label_9', 'label_17', 'label_2', 'labelRainfall',
           'label_20', 'label_21', 'label_8', 'label_13', 'label_5', 'label_6')
_MARK_START = '/* HidroCAUMAX rational values */'
_MARK_END = '/* End HidroCAUMAX rational values */'
_MANAGED = re.compile(re.escape(_MARK_START) + r'.*?' + re.escape(_MARK_END), re.DOTALL)
_UNSET = object()


def rational_style_base(style):
    """Remove only this controller's rule, preserving other owners' styles."""
    return _MANAGED.sub('', str(style)).strip()


def rational_value_weight(widget):
    name = widget.objectName().removeprefix('hidrocaumax_decimal_')
    return 'bold' if name in FINAL_FIELDS else 'normal'


def _number(value):
    try:
        value = float(str(value).replace(',', '.'))
        return value if math.isfinite(value) and value >= 0 else None
    except (TypeError, ValueError, OverflowError):
        return None


class RationalValueStyles(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self._records = {}
        self._connections = []
        self._labels = {}
        self._label_formats = {}
        self._precipitation_links = []
        self._syncing = False
        self._disposed = False
        self._native_identity = None
        self._native_p0 = self._native_mean = None
        self._native_periods = {}
        self._saved_period = None
        self.corrected_p0_reference = None
        self.rainfall_reference = None
        self._rainfall_references = {}
        self._discover()
        combo = getattr(dialog, 'comboReturnPeriod', None)
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        for owner, name in ((combo, 'currentTextChanged'), (ordinary, 'toggled')):
            signal = getattr(owner, name, None)
            if signal is not None:
                self._connect(signal, self._period_changed)
        self.sync()

    def _connect(self, signal, slot):
        signal.connect(slot)
        self._connections.append((signal, slot))

    def _discover(self):
        widgets = []
        for name in (*DECIMAL_FIELDS, 'txtClimateChangeCcc'):
            field = getattr(self.dialog, name, None)
            if isinstance(field, QLineEdit):
                widgets.append(field)
                editor = field.findChild(QLineEdit, 'hidrocaumax_decimal_' + name)
                if editor is not None:
                    widgets.append(editor)
        for name in _LABELS:
            label = self.dialog.findChild(QLabel, name)
            if label is not None:
                widgets.append(label)
        for widget in widgets:
            if id(widget) in self._records:
                continue
            self._records[id(widget)] = [widget, rational_style_base(widget.styleSheet()), None]
            widget.installEventFilter(self)
            if isinstance(widget, QLineEdit) and not widget.objectName().startswith('hidrocaumax_decimal_'):
                self._connect(widget.textChanged, self.sync)
            name = widget.objectName()
            if isinstance(widget, QLabel) and name in (
                    'label_13', 'label_17', 'label_20', 'labelRainfall',
                    'label_12', 'label_19', 'label_11', 'label_21'):
                text = widget.text()
                if name == 'labelRainfall':
                    link = install_precipitation_link(widget, getattr(self.dialog, 'txtRainfall', None))
                    self._precipitation_links.append(link)
                    # The link owns its text, including the image height that
                    # follows the native cell. Do not retain a stale HTML copy.
                    continue
                elif name == 'label_13':
                    if not all(isinstance(getattr(self.dialog, field, None), QLineEdit)
                               for field in ('txtIntensityFactor', 'txtCorrectedRainfall')):
                        continue
                    desired = 'Factor de Intensidad (mm/h)'
                else:
                    desired = {
                        'label_17': 'Coeficiente de uniformidad (Kt)',
                        'label_12': 'Factor Reductor Área (FRA)',
                        'label_19': 'Umbral de Escorrentía Po (mm)',
                        'label_20': 'Coeficiente corrector Po por Región (𝛽𝑚)',
                        'label_11': 'Coeficiente corrector de Po por Periodo de Retorno (FT)',
                        'label_21': "Umbral de Escorrentía Corregido Po' (mm)",
                    }[name]
                self._labels[name] = (widget, text, desired)

    def _period(self):
        ordinary = getattr(self.dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None and ordinary.isChecked():
            return None
        combo = getattr(self.dialog, 'comboReturnPeriod', None)
        period = _number(combo.currentText()) if combo is not None else None
        return period if period in (2, 5, 10, 25, 100, 500) else None

    def accept_native_reference(self, *, identity, p0, mean_corrector=None,
                                period=None, period_corrector=None):
        """Record native, period-specific inputs; edits never call this method."""
        if identity != self._native_identity:
            self._native_identity = identity
            self._native_p0 = self._native_mean = None
            self._native_periods.clear()
        value = _number(p0)
        if value is not None:
            self._native_p0 = float(f'{value:.2f}')
        mean = _number(mean_corrector)
        if mean is not None:
            self._native_mean = mean
        factor = _number(period_corrector)
        if period in (2, 5, 10, 25, 100, 500) and factor is not None:
            self._native_periods[float(period)] = factor
        self._period_changed()

    def has_native_mean(self, identity):
        return identity == self._native_identity and self._native_mean is not None

    def set_corrected_p0_reference(self, value):
        """Restore an explicit historical reference without inferring one."""
        self._native_identity = None
        self._native_p0 = self._native_mean = None
        self._native_periods.clear()
        self._saved_period = self._period()
        self.corrected_p0_reference = _number(value)
        self.sync()

    def set_rainfall_references(self, values):
        """Use immutable native quantiles, at CAUMAX's original precision."""
        self._rainfall_references = {}
        for key, raw in values.items():
            period, value = _number(key), _number(raw)
            if period in (2, 5, 10, 25, 100, 500) and value is not None:
                self._rainfall_references[period] = float(f'{value:.2f}')
        self.rainfall_reference = self._rainfall_references.get(self._period())
        self.sync()

    def set_rainfall_reference(self, value):
        period, value = self._period(), _number(value)
        self.set_rainfall_references({period: value} if period is not None and value is not None else {})

    def _period_changed(self, *unused):
        period = self._period()
        self.rainfall_reference = self._rainfall_references.get(period)
        if self._native_identity is not None:
            values = self._native_p0, self._native_mean, self._native_periods.get(period)
            self.corrected_p0_reference = (float(f'{math.prod(values):.2f}')
                                           if all(value is not None for value in values) else None)
        elif period != self._saved_period:
            self.corrected_p0_reference = None
        self.sync()

    def sync(self, *unused):
        if self._disposed or self._syncing or sip.isdeleted(self.dialog):
            return
        self._syncing = True
        try:
            corrected = getattr(self.dialog, 'txtCorrectedP0', None)
            actual = _number(corrected.text()) if corrected is not None else None
            different = (actual is not None and self.corrected_p0_reference is not None
                         and not math.isclose(actual, self.corrected_p0_reference,
                                              rel_tol=0, abs_tol=1e-10))
            rainfall = getattr(self.dialog, 'txtRainfall', None)
            rain_value = _number(rainfall.text()) if rainfall is not None else None
            rain_changed = (rain_value is not None and self.rainfall_reference is not None
                            and not math.isclose(rain_value, self.rainfall_reference,
                                                 rel_tol=0, abs_tol=1e-10))
            for record in self._records.values():
                widget, base, applied = record
                if sip.isdeleted(widget):
                    continue
                current = widget.styleSheet()
                if current != applied:
                    base = record[1] = rational_style_base(current)
                name = widget.objectName().removeprefix('hidrocaumax_decimal_')
                precipitation_input = name in ('txtRainfall', 'txtClimateChangeCcc')
                color = (('red' if rain_changed else CORRECTOR_COLOR) if precipitation_input else
                         CORRECTOR_COLOR if name == 'txtP0Corrector' else
                         'red' if different and name in ('txtCorrectedP0', 'label_21') else None)
                declarations = f'font-weight: {rational_value_weight(widget)};'
                if color:
                    declarations += f' color: {color};'
                if precipitation_input:
                    background = RAINFALL_BACKGROUND if name == 'txtRainfall' else CLIMATE_BACKGROUND
                    declarations += f' background-color: {background};'
                rule = f'\n{_MARK_START}\n'
                if '{' in base:
                    kind = 'QLabel' if isinstance(widget, QLabel) else 'QLineEdit'
                    rule += f'{kind} {{ {declarations} }}'
                else:
                    if base and not base.endswith(';'):
                        base += ';'
                    rule += declarations
                style = base + rule + f'\n{_MARK_END}'
                record[2] = style
                if current != style:
                    widget.setStyleSheet(style)
            for widget, _original, desired in self._labels.values():
                if not sip.isdeleted(widget) and widget.text() != desired:
                    widget.setText(desired)
        finally:
            self._syncing = False

    def refresh_widgets(self):
        # A historical restore may precede the decimal overlay installation.
        # Discover at that lifecycle boundary, never on every style/text event:
        # the analysis window can be a large descendant tree of this dialog.
        self._discover()
        self.sync()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.StyleChange, QEvent.FontChange, QEvent.EnabledChange, QEvent.Show):
            self.sync()
        return False

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        for signal, slot in self._connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._connections.clear()
        for widget, base, applied in self._records.values():
            if not sip.isdeleted(widget):
                widget.removeEventFilter(self)
                if widget.styleSheet() == applied:
                    widget.setStyleSheet(base)
        for name, (widget, original, desired) in self._labels.items():
            if not sip.isdeleted(widget) and widget.text() == desired:
                widget.setText(original)
                if name in self._label_formats:
                    widget.setTextFormat(self._label_formats[name])
        for link in self._precipitation_links:
            link.dispose()
        self._precipitation_links.clear()
        self._records.clear()
        if not sip.isdeleted(self.dialog) and getattr(self.dialog, _ATTRIBUTE, None) is self:
            delattr(self.dialog, _ATTRIBUTE)


def apply_rational_value_styles(dialog, *, corrected_p0_reference=_UNSET, rainfall_reference=_UNSET):
    """Style a native dialog, optionally restoring its saved comparison value."""
    controller = getattr(dialog, _ATTRIBUTE, None)
    if controller is None or controller._disposed:
        controller = RationalValueStyles(dialog)
        setattr(dialog, _ATTRIBUTE, controller)
    else:
        controller.refresh_widgets()
    if corrected_p0_reference is not _UNSET:
        controller.set_corrected_p0_reference(corrected_p0_reference)
    if rainfall_reference is not _UNSET:
        controller.set_rainfall_reference(rainfall_reference)
    controller.sync()
    return controller
