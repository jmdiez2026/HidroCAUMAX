"""Present native CAUMAX numeric edits with a decimal comma without changing its data.

CAUMAX 3.0 parses QLineEdit.text() with float() and has native textChanged
handlers which also parse the signal's *string* argument. Changing the native
widgets to comma text therefore breaks both calculations and dependent fields.
This UI-only editor delegates edits using canonical dot strings, so neither
CAUMAX files nor their widget values or signals are modified.
The intensity-factor row presents corrected daily intensity in mm/h while
the native field retains the dimensionless multiplier needed by CAUMAX.
"""
import math
import re

from qgis.PyQt.QtCore import QEvent, QObject
from qgis.PyQt.QtWidgets import QLineEdit, QStyle, QStyleOptionFrame

from .rational_frequency import interpolated_return_period_factor, estimated_runoff_coefficient


# Only the rational dialog's native numeric fields. Do not attach to plugins'
# own widgets or to arbitrary QGIS text fields.
DECIMAL_FIELDS = (
    'txtX', 'txtY', 'txtArea', 'txtConcentrationTime', 'txtDistance',
    'txtHighest', 'txtLowest', 'txtRainfall', 'txtRainfallCorrection',
    'txtCorrectedRainfall', 'txtIntensityFactor', 'txtI1Id',
    'txtIntensity', 'txtCFactor', 'txtUniformity', 'txtP0',
    'txtP0Corrector', 'txtP0CorrectorReturnPeriod', 'txtCorrectedP0',
    'txtResultFlow', 'txtResultReturnPeriod',
)
_NUMERIC = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z')


def decimal_display(text):
    """Only change dots in whole numeric strings, not arbitrary messages."""
    value = str(text)
    return value.replace('.', ',') if _NUMERIC.fullmatch(value) else value


def format_decimal(value, specification='g'):
    """Format a number for a label; keep paths, links and stored data separate."""
    return format(value, specification).replace('.', ',')


def canonical_numeric(text):
    """Convert the Spanish decimal comma into CAUMAX's native float syntax."""
    return str(text).replace(',', '.')


class _FieldPresentation(QObject):
    def _display(self, text):
        # Todas las variables intermedias usan dos decimales *solo en pantalla*.
        # CAUMAX conserva sus números y precisión originales en el campo nativo.
        if (self.native.objectName() in DECIMAL_FIELDS[2:-2]
                and _NUMERIC.fullmatch(str(text))):
            try:
                value = float(text)
                if math.isfinite(value):
                    if (self.native.objectName() == 'txtArea'
                            and getattr(self.native.window(), '_hidrocaumax_small_terrain', None)):
                        return f'{value:.6f}'.rstrip('0').rstrip('.').replace('.', ',')
                    return f'{value:.2f}'.replace('.', ',')
            except (TypeError, ValueError, OverflowError):
                pass
        # CAUMAX originally displays Q rounded to an integer. Maintain two
        # decimals in the visual output, including already populated fields.
        if self.native.objectName() == 'txtResultFlow' and _NUMERIC.fullmatch(str(text)):
            try:
                value = float(text)
                if math.isfinite(value):
                    return f'{value:.2f}'.replace('.', ',')
            except (TypeError, ValueError, OverflowError):
                pass
        return decimal_display(text)

    def __init__(self, native):
        super().__init__(native)
        self.native = native
        self._writing = False
        self.edit_hint = None
        self.effective_text = None
        self.editor = QLineEdit(native)
        self.editor.setObjectName('hidrocaumax_decimal_' + native.objectName())
        self.editor.setFrame(False)
        self.editor.setTextMargins(5, 0, 3, 0)
        self.editor.setAlignment(native.alignment())
        self.editor.setFont(native.font())
        self.editor.setPalette(native.palette())
        self.editor.setReadOnly(native.isReadOnly())
        self.editor.setToolTip(native.toolTip())
        self.editor.setText(self._display(native.text()))
        self.editor.textChanged.connect(self._dispatch_edit)
        native.textChanged.connect(self._native_changed)
        native.installEventFilter(self)
        self._fit()
        self.editor.show()
        self.editor.raise_()

    def _dispatch_edit(self, text):
        # The editable rational rows have their own textEdited handler.
        # In particular, Id is never written to CAUMAX's dimensionless Fa.
        if self.edit_hint is None:
            self._user_edited(text)

    def _fit(self):
        self._fit_native()
        if self.edit_hint is not None:
            self.editor.setReadOnly(False)
            self.editor.setToolTip(self.edit_hint)

    def _fit_native(self):
        native = self.native
        editor = self.editor
        # Cover the complete native text area. A fixed x=3 inset left a sliver
        # of the unrounded native number visible beside the localized value.
        # Keep the native frame, with clear padding *inside* the child editor.
        option = QStyleOptionFrame()
        native.initStyleOption(option)
        contents = native.style().subElementRect(QStyle.SE_LineEditContents, option, native)
        editor.setGeometry(contents)
        editor.setFont(native.font())
        editor.setAlignment(native.alignment())
        editor.setPalette(native.palette())
        editor.setReadOnly(native.isReadOnly())
        editor.setToolTip(native.toolTip())
        # The native parent's enabled state also disables the child editor.
        editor.raise_()

    def _native_changed(self, text):
        if self._writing:
            return
        localized = self.effective_text
        if localized is None:
            localized = self._display(text)
        if self.editor.text() != localized:
            cursor = self.editor.cursorPosition()
            self.editor.blockSignals(True)
            try:
                self.editor.setText(localized)
                if self.editor.hasFocus():
                    self.editor.setCursorPosition(min(cursor, len(localized)))
            finally:
                self.editor.blockSignals(False)

    def _user_edited(self, text):
        localized = decimal_display(text)
        if localized != text:
            position = self.editor.cursorPosition()
            self.editor.blockSignals(True)
            try:
                self.editor.setText(localized)
                self.editor.setCursorPosition(min(position, len(localized)))
            finally:
                self.editor.blockSignals(False)
        canonical = canonical_numeric(localized)
        self._writing = True
        try:
            # CAUMAX's original textChanged callbacks get 14.75, not 14,75.
            self.native.setText(canonical)
        finally:
            self._writing = False
        # CAUMAX may sanitize an incomplete input (e.g. an invalid tc); its
        # authoritative widget must always win over the temporary editor.
        if self.native.text() != canonical:
            self._native_changed(self.native.text())

    def eventFilter(self, watched, event):
        if watched is self.native:
            if event.type() in (
                QEvent.Resize, QEvent.Show, QEvent.StyleChange,
                QEvent.FontChange, QEvent.PaletteChange, QEvent.EnabledChange,
            ):
                self._fit()
            elif event.type() == QEvent.FocusIn and self.native.isEnabled():
                self.editor.setFocus()
        return False

    def dispose(self):
        try:
            self.native.removeEventFilter(self)
            self.native.textChanged.disconnect(self._native_changed)
            self.editor.textChanged.disconnect(self._dispatch_edit)
            self.editor.hide()
            self.editor.setParent(None)
            self.editor.deleteLater()
        except (AttributeError, RuntimeError, TypeError):
            pass


class _ConsultedRainfallResult(_FieldPresentation):
    """Show an informational result without writing the native field."""

    def __init__(self, native, tooltip):
        self._consulted_active = False
        self._consulted_value = None
        self._consulted_tooltip = tooltip
        super().__init__(native)

    def _display(self, text):
        if self._consulted_active:
            return (format_decimal(self._consulted_value, '.2f')
                    if self._consulted_value is not None else '')
        return super()._display(text)

    def _fit_native(self):
        super()._fit_native()
        if self._consulted_active:
            self.editor.setReadOnly(True)
            self.editor.setToolTip(self._consulted_tooltip)

    def _user_edited(self, text):
        if self._consulted_active:
            self._native_changed(self.native.text())
        else:
            super()._user_edited(text)

    def set_consulted_value(self, value, *, active):
        if (value, active) != (self._consulted_value, self._consulted_active):
            self._consulted_value, self._consulted_active = value, active
            self._native_changed(self.native.text())
            self._fit()


class _DailyIntensityPresentation(_ConsultedRainfallResult):
    """Display Id = corrected daily rainfall / 24 without overwriting Fa.

    CAUMAX reads txtIntensityFactor directly for flow, frequency curves,
    reports and saved calculations. Its native value must remain the
    dimensionless multiplier, including CAUMAX's original rounding.
    """
    def __init__(self, native, corrected_rainfall):
        self.corrected_rainfall = corrected_rainfall
        self._native_read_only = native.isReadOnly()
        # A read-only child can propagate unhandled keys to its QLineEdit
        # parent. Protect that editor too; setText() by CAUMAX still works.
        native.setReadOnly(True)
        super().__init__(
            native, 'Id-T = Pd-T × FRA × multiplicador Ccc / 24. '
            'Valor informativo para el periodo interpolado; el caudal conserva '
            'el ajuste nativo de CAUMAX.')
        corrected_rainfall.textChanged.connect(self._native_changed)

    def _display(self, _native_factor):
        if self._consulted_active:
            return super()._display(_native_factor)
        try:
            rainfall = float(canonical_numeric(self.corrected_rainfall.text()))
        except (TypeError, ValueError, OverflowError):
            return ''
        if not math.isfinite(rainfall) or rainfall < 0:
            return ''
        return format_decimal(max(0.0, rainfall) / 24.0, '.2f')

    def _fit_native(self):
        super()._fit_native()
        self.editor.setReadOnly(True)
        self.editor.setAccessibleName('Intensidad diaria: Id-T (mm/h)')
        if self._consulted_active:
            return
        self.editor.setToolTip(
            'Intensidad media diaria corregida: Id = precipitación corregida / 24. '
            'Se actualiza automáticamente y se muestra con dos decimales. '
            'Para calcular la intensidad de lluvia, CAUMAX conserva internamente '
            'el multiplicador adimensional obtenido de Tc e I1/Id.')

    def _user_edited(self, _text):
        # Also reject programmatic writes to the presentation: they must not
        # trigger native hasBeenEdited flags, K ownership or flow recalculation.
        self._native_changed(self.native.text())

    def dispose(self):
        try:
            self.corrected_rainfall.textChanged.disconnect(self._native_changed)
            self.native.setReadOnly(self._native_read_only)
        except (AttributeError, RuntimeError, TypeError):
            pass
        super().dispose()


class _RainfallPresentation(_FieldPresentation):
    """Display mean Pd(T) while native Q still uses the six support periods."""
    def __init__(self, native):
        self._consulted_mean = None
        super().__init__(native)

    def _display(self, text):
        if self._consulted_mean is not None:
            return format_decimal(self._consulted_mean, '.2f')
        return super()._display(text)

    def _fit_native(self):
        super()._fit_native()
        if self._consulted_mean is not None:
            self.editor.setReadOnly(True)
            self.editor.setToolTip(
                'Pd-T media interpolada para el periodo seleccionado en la cuenca activa. '
                'El caudal para periodos intermedios conserva el ajuste de CAUMAX.')

    def _user_edited(self, text):
        if self._consulted_mean is not None:
            self._native_changed(self.native.text())
        else:
            super()._user_edited(text)

    def set_consulted_mean(self, value):
        if value != self._consulted_mean:
            self._consulted_mean = value
            self._native_changed(self.native.text())
            self._fit()


class RationalDecimalPresentation:
    """Reversible comma-decimal front end for one live native rational dialog."""
    def __init__(self, dialog, *, climate_factor=None, on_consulted_intensity=None):
        self.fields = []
        self._rainfall = None
        self._dialog = dialog
        self._climate_factor = climate_factor or (lambda: 1.0)
        self._on_consulted_intensity = on_consulted_intensity
        self._consulted_mean = None
        self._consulted_results = {}
        self._consulted_signals = []
        self._consulted_ft = None
        for name in DECIMAL_FIELDS:
            native = getattr(dialog, name, None)
            if isinstance(native, QLineEdit):
                rainfall = getattr(dialog, 'txtCorrectedRainfall', None)
                if name == 'txtIntensityFactor' and isinstance(rainfall, QLineEdit):
                    field = _DailyIntensityPresentation(native, rainfall)
                    self._consulted_results[name] = field
                    self.fields.append(field)
                elif name in ('txtCorrectedRainfall', 'txtIntensity', 'txtP0CorrectorReturnPeriod',
                              'txtCorrectedP0', 'txtCFactor'):
                    formula = {
                        'txtCorrectedRainfall': 'Pd-T × FRA × multiplicador Ccc',
                        'txtIntensity': 'Id-T × Fa (factor de intensidad nativo)',
                        'txtP0CorrectorReturnPeriod': 'FT: interpolación lineal en ln(T) de los valores regionales CAUMAX',
                        'txtCorrectedP0': "Po' = Po × βm × FT",
                        'txtCFactor': "C: fórmula 5.2-IC aplicada a la precipitación corregida y Po'",
                    }[name]
                    field = _ConsultedRainfallResult(
                        native, formula + '. Valor informativo para el periodo interpolado; '
                        'el caudal conserva el ajuste nativo de CAUMAX.')
                    self._consulted_results[name] = field
                    self.fields.append(field)
                elif name == 'txtRainfall':
                    self._rainfall = _RainfallPresentation(native)
                    self.fields.append(self._rainfall)
                else:
                    self.fields.append(_FieldPresentation(native))

        # Re-evaluate dependent estimates when an effective input changes.
        # FT is sampled separately at the current outlet and return period.
        for name in ('txtRainfallCorrection', 'txtIntensityFactor',
                     'txtP0', 'txtP0Corrector'):
            field = getattr(dialog, name, None)
            if isinstance(field, QLineEdit):
                field.textChanged.connect(self._update_consulted_results)
                self._consulted_signals.append(field.textChanged)

    @staticmethod
    def _nonnegative(value):
        try:
            number = float(canonical_numeric(value))
            return number if math.isfinite(number) and number >= 0 else None
        except (TypeError, ValueError, OverflowError):
            return None

    def _read_number(self, name):
        field = getattr(self._dialog, name, None)
        return self._nonnegative(field.text()) if field is not None else None

    def _update_consulted_results(self, *_):
        mean = self._consulted_mean
        corrected = daily = intensity = corrected_p0 = runoff = None
        ft = self._consulted_ft if mean is not None else None
        if mean is not None:
            fra = self._read_number('txtRainfallCorrection')
            ccc = self._nonnegative(self._climate_factor())
            fa = self._read_number('txtIntensityFactor')
            if fra is not None and ccc is not None and ccc > 0:
                corrected = self._nonnegative(mean * fra * ccc)
                if corrected is not None:
                    daily = corrected / 24.0
                    if fa is not None:
                        intensity = self._nonnegative(daily * fa)
            if ft is not None:
                p0 = self._read_number('txtP0')
                beta = self._read_number('txtP0Corrector')
                if p0 is not None and beta is not None:
                    corrected_p0 = self._nonnegative(p0 * beta * ft)
                    if corrected is not None and corrected_p0 is not None:
                        runoff = estimated_runoff_coefficient(corrected, corrected_p0)
        for name, value in (('txtCorrectedRainfall', corrected),
                            ('txtIntensityFactor', daily), ('txtIntensity', intensity),
                            ('txtP0CorrectorReturnPeriod', ft),
                            ('txtCorrectedP0', corrected_p0), ('txtCFactor', runoff)):
            field = self._consulted_results.get(name)
            if field is not None:
                field.set_consulted_value(value, active=mean is not None)
        if self._on_consulted_intensity is not None:
            self._on_consulted_intensity(intensity, active=mean is not None)

    def set_consulted_rainfall(self, value, *, period=None):
        self._consulted_mean = self._nonnegative(value)
        self._consulted_ft = (
            interpolated_return_period_factor(self._dialog, period)
            if self._consulted_mean is not None and period is not None else None)
        if self._rainfall is not None:
            self._rainfall.set_consulted_mean(self._consulted_mean)
        self._update_consulted_results()

    def consulted_values(self):
        """Unrounded estimates presented instead of empty native fields."""
        if self._consulted_mean is None:
            return {}
        values = {'txtRainfall': self._consulted_mean}
        for name, field in self._consulted_results.items():
            if field._consulted_active:
                values[name] = field._consulted_value
        return values

    def intermediate_fields(self):
        """Use the same reversible editors for the two HidroCAUMAX rows."""
        fields = {field.native.objectName(): field for field in self.fields}
        for name in ('txtClimateChangeCcc', 'txtComputedRainfall'):
            if name not in fields:
                fields[name] = _FieldPresentation(getattr(self._dialog, name))
                self.fields.append(fields[name])
        return fields

    def sync(self):
        """Refresh fields written with blockSignals(True) by original CAUMAX.

        Its calculator intentionally suppresses textChanged on I1/Id and I;
        the presentation must not infer that an unchanged signal means an
        unchanged numeric value.
        """
        self._update_consulted_results()
        for field in self.fields:
            try:
                field._native_changed(field.native.text())
                field._fit()
            except RuntimeError:
                continue

    def dispose(self):
        for signal in self._consulted_signals:
            try:
                signal.disconnect(self._update_consulted_results)
            except (RuntimeError, TypeError):
                pass
        self._consulted_signals.clear()
        if self._on_consulted_intensity is not None:
            self._on_consulted_intensity(None, active=False)
            self._on_consulted_intensity = None
        for field in reversed(self.fields):
            field.dispose()
        self.fields.clear()
