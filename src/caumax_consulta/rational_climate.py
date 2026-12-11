"""A single, explicit, basin-bound climate adjustment of the native rational flow.

The native Pd and FRA are authoritative and are never scaled in-place. The
corrected direct-period field is derived once from their product. A custom
period keeps CAUMAX's existing frequency fitting and uses the selected scalar
in its temporary rainfall series.
"""
import math
from pathlib import PureWindowsPath, Path

from .climate_cedex import SCENARIOS, HORIZONS, period_anchors, coverage_notice


def validate_climate_selection(record):
    """JSON-compatible provenance for the one selected CEDEX alternative."""
    if not isinstance(record, dict):
        raise ValueError('Selecciona una única alternativa Ccc válida.')
    names = ('factor', 'period', 'rcp', 'horizon', 'fingerprint', 'valid_fraction', 'sources')
    if not all(name in record for name in names):
        raise ValueError('La alternativa Ccc no contiene sus datos de procedencia.')
    try:
        if any(isinstance(record[name], bool) for name in ('factor', 'period', 'valid_fraction')):
            raise ValueError('Valores booleanos no válidos.')
        factor, period, fraction = (float(record[name]) for name in
                                    ('factor', 'period', 'valid_fraction'))
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('El coeficiente Ccc, T o su cobertura no son números válidos.') from error
    if (not math.isfinite(factor) or factor <= 0 or not math.isfinite(fraction)
            or not 0 < fraction <= 1):
        raise ValueError('El coeficiente Ccc o su cobertura no son válidos.')
    anchors = period_anchors(period)
    if period > 500:
        raise ValueError('El Método racional admite T hasta 500 años.')
    if record['rcp'] not in SCENARIOS or record['horizon'] not in HORIZONS:
        raise ValueError('Escenario u horizonte CEDEX no válido.')
    fingerprint = record['fingerprint']
    if (not isinstance(fingerprint, str) or len(fingerprint) != 64
            or any(c not in '0123456789abcdef' for c in fingerprint)):
        raise ValueError('La alternativa Ccc no identifica la cuenca activa.')
    sources = record['sources']
    if (not isinstance(sources, (list, tuple)) or len(sources) != len(anchors)
            or any(not isinstance(s, str) or not s or len(s) > 4096 or
                   '\x00' in s or not (Path(s).is_absolute() or PureWindowsPath(s).is_absolute())
                   for s in sources)):
        raise ValueError('No se han identificado las fuentes CEDEX originales.')
    if type(record.get('edited', False)) is not bool:
        raise ValueError('La marca de edición Ccc no es válida.')
    result = dict(factor=factor, period=period, rcp=record['rcp'],
                horizon=record['horizon'], fingerprint=fingerprint,
                valid_fraction=fraction, sources=list(sources),
                edited=record.get('edited', False))
    if 'data_basis' in record:
        spatial = record['data_basis'] == 'official_mean_spatial_extension'
        if record['data_basis'] not in ('official_mean_complete', 'official_mean_spatial_extension'):
            raise ValueError('Procedencia climática no reconocida.')
        try:
            portions = [record[k] for k in ('significant_fraction', 'non_significant_fraction')]
            if any(isinstance(v, bool) for v in portions):
                raise ValueError('Cobertura booleana.')
            significant, extra = map(float, portions)
            estimated = float(record['estimated_fraction']) if spatial else 0.
            if (not all(math.isfinite(v) and 0 <= v <= 1 for v in (significant, extra, estimated))
                    or not math.isclose(significant + extra + estimated, fraction, rel_tol=0, abs_tol=1e-8)):
                raise ValueError('Coberturas incoherentes.')
            references = record['significant_sources']
            if (not isinstance(references, (list, tuple)) or len(references) != len(anchors)
                    or any(not isinstance(s, str) or not s or len(s) > 4096 or '\x00' in s
                           or not (Path(s).is_absolute() or PureWindowsPath(s).is_absolute()) for s in references)):
                raise ValueError('Fuentes significativas ausentes.')
        except (KeyError, TypeError, ValueError, OverflowError) as error:
            raise ValueError('La cobertura climática completa no contiene una procedencia válida.') from error
        result.update(data_basis=record['data_basis'], significant_fraction=significant,
                      non_significant_fraction=extra, significant_sources=list(references))
        if spatial:
            try:
                official = float(record['official_fraction'])
                methods = record['spatial_methods']
                rmse, distance = (float(record[k]) for k in ('spatial_cv_rmse_percent', 'spatial_max_distance_km'))
                sources_official = record['official_sources']
                if (isinstance(record['estimated_fraction'], bool) or isinstance(record['official_fraction'], bool)
                        or not math.isfinite(official) or not 0 <= official <= 1
                        or not math.isclose(official, significant + extra, rel_tol=0, abs_tol=1e-8)
                        or not isinstance(methods, (list, tuple)) or not methods
                        or any(m not in ('ordinary_kriging', 'regression_kriging_altitude') for m in methods)
                        or not all(math.isfinite(v) and v >= 0 for v in (rmse, distance))
                        or not isinstance(sources_official, (list, tuple)) or len(sources_official) != len(anchors)
                        or any(not isinstance(s, str) or not s or len(s)>4096 or '\x00' in s
                               or not (Path(s).is_absolute() or PureWindowsPath(s).is_absolute()) for s in sources_official)):
                    raise ValueError('Estimación incoherente.')
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                raise ValueError('La estimación espacial no contiene una procedencia válida.') from error
            result.update(official_fraction=official, estimated_fraction=estimated,
                          official_sources=list(sources_official), spatial_methods=list(methods),
                          spatial_cv_rmse_percent=rmse, spatial_max_distance_km=distance)
    return result


def corrected_precipitation(pd, fra, factor):
    values = tuple(float(v) for v in (pd, fra, factor))
    if (not all(math.isfinite(v) for v in values) or values[0] < 0
            or values[1] < 0 or values[2] <= 0):
        raise ValueError('Pd, FRA y Ccc deben ser valores hidrológicos válidos.')
    result = math.prod(values)
    if not math.isfinite(result):
        raise ValueError('La precipitación corregida no es finita.')
    return result


def _write(field, text):
    if field is None or field.text() == text:
        return
    blocked = field.blockSignals(True)
    try:
        field.setText(text)
    finally:
        field.blockSignals(blocked)


class RationalClimateAdjustment:
    def __init__(self, dialog):
        self.dialog = dialog
        self.selection = None
        self.basis = None
        self.analysis = None
        self._native_corrected = None
        self._last_written = None

    @property
    def factor(self):
        return self.selection['factor'] if self.selection else 1.0

    @property
    def signature(self):
        if self.selection is None:
            return None
        data = self.selection
        return (data['factor'], data['period'], data['rcp'], data['horizon'],
                data['fingerprint'], data['valid_fraction'], tuple(data['sources']), data['edited'])

    def select(self, record, basis, analysis):
        self.selection = validate_climate_selection(record)
        self.basis, self.analysis = basis, analysis
        self._display()

    def _display(self):
        field = getattr(self.dialog, 'txtClimateChangeCcc', None)
        if field is None:
            return
        # Show the relative precipitation change; the rational calculation
        # continues using the equivalent factor 1 + Ccc / 100.
        _write(field, f'{100 * (self.factor - 1):.2f}'.replace('.', ','))
        text = ('Ccc muestra el incremento porcentual de precipitación. '
                'El cálculo nativo aplica el multiplicador 1 + Ccc / 100.')
        if self.selection:
            data = self.selection
            text += (f"\n{data['rcp']} · {data['horizon']} · T={data['period']:g} años"
                     f"\nCcc = {100 * (data['factor'] - 1):.2f} %; multiplicador interno = "
                     f"{data['factor']:.12g}; área válida = "
                     f"{100 * data['valid_fraction']:.2f} %")
            if coverage_notice(data):
                text += '\n' + coverage_notice(data)
        field.setToolTip(text)

    def restore_corrected(self):
        field = getattr(self.dialog, 'txtCorrectedRainfall', None)
        if (field is not None and self._last_written is not None
                and field.text() == self._last_written):
            _write(field, self._native_corrected or '')
        self._native_corrected = self._last_written = None

    def reset(self):
        changed = self.selection is not None
        self.restore_corrected()
        self.selection = self.basis = self.analysis = None
        self._display()
        return changed

    def update_corrected(self, direct):
        """Do not compound Ccc, overwrite Pd, or change the no-climate path."""
        if self.selection is None:
            return
        if not direct or self.factor == 1.0:
            self.restore_corrected()
            return
        dialog = self.dialog
        field = getattr(dialog, 'txtCorrectedRainfall', None)
        if field is None:
            raise ValueError('CAUMAX no expone la precipitación corregida.')
        current = field.text()
        if current != self._last_written:
            self._native_corrected = current
        try:
            pd = float(dialog.txtRainfall.text())
            fra = float(dialog.txtRainfallCorrection.text())
            value = corrected_precipitation(pd, fra, self.factor)
        except (AttributeError, TypeError, ValueError, OverflowError) as error:
            self.restore_corrected()
            raise ValueError('Completa Pd y FRA antes de aplicar Ccc.') from error
        text = repr(value)
        _write(field, text)
        self._last_written = text

    def scaled_series(self, values):
        if values is None or self.factor == 1.0:
            return values
        return {key: corrected_precipitation(value, 1.0, self.factor)
                for key, value in values.items()}
