"""Reference rainfall series for the manual 5.2-IC analysis, without a basin or DEM."""
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from weakref import ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QDialog, QDialogButtonBox, QGridLayout, QLabel, QLineEdit, QVBoxLayout,
)
from qgis.core import (
    QgsApplication, QgsCoordinateReferenceSystem, QgsPointXY, QgsTask,
)

from .basin_hydrology import basin_raster_mean, source_paths
from .rational_frequency import FrequencyPoint, PERIODS, RationalFrequency
from .rational_manual import checked, rainfall_anchors
from .rational_manual_correctors import query_correctors
from .rational_manual_point import _zone_climate, study_polygon


@dataclass(frozen=True)
class ManualContext:
    """Only the sampling footprint is spatial. Catchment data stay in ManualResult."""

    x: float | None = None
    y: float | None = None
    scenario: str | None = None
    horizon: str | None = None
    dem_path: str = ''
    rainfall: dict = field(default_factory=dict)
    rainfall_records: dict = field(default_factory=dict)
    climate: dict = field(default_factory=dict)
    climate_notes: dict = field(default_factory=dict)
    correctors: dict = field(default_factory=dict)
    manual_periods: frozenset = frozenset()
    manual_climate_periods: frozenset = frozenset()
    loading: bool = False
    errors: tuple = ()
    # Effective values and the original CEDEX series have distinct lifetimes.
    cedex: dict | None = None
    hidromet_active: bool = False


def manual_rainfall_curve(result, context):
    """Include the current period exactly once, even between two CEDEX layers."""
    rain = dict(getattr(context, 'rainfall', {}))
    edits = set(getattr(context, 'manual_periods', ()))
    period = result.period if result else None
    pd = result.values.get('pd') if result else None
    if period is not None:
        # A custom T with no raster value still needs an editable Pd cell.
        rain.setdefault(period, None)
    if period is not None and (pd is not None or result.origins.get('pd') == 'manual'):
        rain[period] = pd
        # Both imported and typed values belong to the editable external column.
        if result.origins.get('pd') in ('manual', 'hidromet'):
            edits.add(period)
        else:
            edits.discard(period)
    periods = sorted(set(PERIODS).union(rain))
    points = tuple(FrequencyPoint(t, rain.get(t), 'manual' if t in edits else 'raster')
                   for t in periods)
    return RationalFrequency(points, period, pd)


def _sample_series(zone, paths, context, cancelled):
    """GDAL-only work. No live map layer, widget or project enters the worker."""
    rainfall, records, climate, notes, errors = {}, {}, {}, {}, []
    for t in PERIODS:
        if cancelled():
            raise InterruptedError()
        try:
            record = basin_raster_mean(zone, paths[str(t)], statistics=True, profile=True,
                                       cancelled=cancelled)
            records[t] = record
            if record.get('mean_mm') is not None:
                rainfall[t] = checked('pd', record['mean_mm'])
            else:
                errors.append(f'Pd de {t} años sin cobertura válida.')
        except InterruptedError:
            raise
        except (KeyError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError) as error:
            errors.append(f'Pd de {t} años · {error}')
        if context.scenario is None or t < 10:
            continue
        try:
            rate, note = _zone_climate(zone, t, context.scenario, context.horizon,
                                       cancelled=cancelled)
            climate[t], notes[t] = checked('ccc', rate), note
        except InterruptedError:
            raise
        except (KeyError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError) as error:
            errors.append(f'Ccc de {t} años · {error}')
    return replace(context, rainfall=rainfall, rainfall_records=records, climate=climate,
                   climate_notes=notes, loading=False, errors=tuple(errors))


class _SeriesTask(QgsTask):
    def __init__(self, owner, zone, paths, context):
        super().__init__('HidroCAUMAX · Series de lluvia del círculo de estudio', QgsTask.CanCancel)
        self.owner = ref(owner)
        self.zone, self.paths, self.context = zone, paths, context

    def run(self):
        try:
            self.context = _sample_series(self.zone, self.paths, self.context, self.isCanceled)
            return True
        except InterruptedError:
            return False
        except Exception as error:
            # An exception must never escape a QgsTask thread.
            self.context = replace(self.context, loading=False, errors=(str(error),))
            return False

    def finished(self, ok):
        owner = self.owner()
        if owner is not None and not sip.isdeleted(owner) and owner.task is self:
            owner.task = None
            owner.base = replace(self.context, loading=False)
            owner.changed.emit()


class ManualSeries(QObject):
    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.base = ManualContext()
        self.task = None
        self.edits = {}
        self.sampled_pd = {}
        self.current_pd = None
        self.hidromet_state = None
        self.hidromet_pd = {}
        self._requested = False

    def set_location(self, point, scenario, horizon, dem_path):
        old = self.base
        x, y = (point.x(), point.y()) if point is not None else (None, None)
        if (x, y, dem_path, scenario, horizon) == (old.x, old.y, old.dem_path, old.scenario, old.horizon):
            return
        self.cancel()
        if (x, y, dem_path) != (old.x, old.y, old.dem_path):
            self.edits.clear()
            self.sampled_pd.clear()
            self.current_pd = None
        else:
            self.edits = {k: v for k, v in self.edits.items() if k[0] == 'pd'}
        self.base = ManualContext(x, y, scenario, horizon, dem_path)
        self._requested = False

    def set_rainfall(self, period, value):
        # The six return periods belong to the study. An extra custom T is
        # kept in the current form, as in earlier manual applications.
        if period in PERIODS:
            key = ('pd', int(period))
            if value is None:
                self.edits.pop(key, None)
            else:
                self.edits[key] = value

    def cedex(self):
        return {**self.base.rainfall, **self.sampled_pd}

    def set_hidromet(self, state):
        """Store the fit independently of both point samples and table edits."""
        values = {}
        if state and state['choice'] != 'cedex':
            from .hidromet_controller import estimate
            values = {t: estimate(state, t) for t in PERIODS}
        self.hidromet_state = state
        self.hidromet_pd = values

    def imported_rainfall(self, period):
        if period is None or not self.hidromet_pd:
            return None
        if period in self.hidromet_pd:
            return self.hidromet_pd[period]
        # Evaluate the fit at the exact custom T, without interpolating anchors.
        from .hidromet_controller import estimate
        return estimate(self.hidromet_state, period)

    def interpolated_rainfall(self, period):
        if period is None or period in PERIODS:
            return None
        anchors = rainfall_anchors(period)
        if not any(('pd', t) in self.edits for t, _ in anchors):
            return None
        original = self.cedex()
        terms = []
        for t, weight in anchors:
            value = self.edits.get(('pd', t), original.get(t))
            if value is None:
                return None
            terms.append(value * weight)
        return sum(terms)

    def ensure_series(self):
        if self._requested or self.base.x is None:
            return
        self._requested = True
        point = QgsPointXY(self.base.x, self.base.y)
        geometry = study_polygon(point)
        zone = SimpleNamespace(geometry_wkb=bytes(geometry.asWkb()), area_m2=geometry.area(),
                               crs_wkt=QgsCoordinateReferenceSystem('EPSG:25830').toWkt())
        # Resolve CAUMAX settings and the region on the GUI thread.
        paths = source_paths({'source_kind': 'rational', 'dem_path': self.base.dem_path})
        correctors = {t: query_correctors(point, t)[0] for t in PERIODS}
        self.base = replace(self.base, loading=True, correctors=correctors)
        self.task = _SeriesTask(self, zone, paths['rainfall'], self.base)
        QgsApplication.taskManager().addTask(self.task)

    def context(self, result, *, include_edits=True):
        base = self.base
        cedex = self.cedex()
        rain, climate = dict(cedex), dict(base.climate)
        if base.scenario is None:
            climate = dict.fromkeys(PERIODS, 0.)
        if result is not None and result.origins.get('ccc') == 'manual':
            rate = result.values.get('ccc')
            climate = {} if rate is None else dict.fromkeys(PERIODS, rate)
        rain.update(self.hidromet_pd)
        manual, rates = set(self.hidromet_pd), set()
        if include_edits:
            for (key, t), value in self.edits.items():
                if key == 'pd':
                    rain[t] = value
                    manual.add(t)
                else:
                    climate[t] = value
                    rates.add(t)
        # Never backfill an invalid or pending draft in the main calculation.
        if result is not None and result.period is not None:
            t = result.period
            if self.current_pd is not None:
                cedex[t] = self.current_pd
            elif result.origins.get('pd') == 'raster' and result.values.get('pd') is not None:
                cedex[t] = result.values['pd']
            for key, series, edits in (('pd', rain, manual), ('ccc', climate, rates)):
                series.pop(t, None)
                edits.discard(t)
                if result.values.get(key) is not None:
                    series[t] = result.values[key]
                    if result.origins.get(key) in ('manual', 'hidromet'):
                        edits.add(t)
        return replace(base, rainfall=rain, cedex=cedex, climate=climate, manual_periods=frozenset(manual),
                       manual_climate_periods=frozenset(rates), hidromet_active=bool(self.hidromet_pd))

    def cancel(self):
        task, self.task = self.task, None
        if task is not None and not sip.isdeleted(task):
            task.cancel()


def _decimal(value):
    return '' if value is None else format(value, '.12g').replace('.', ',')


class SeriesEditor(QDialog):
    """Additional observations affect only the two frequency tables."""

    def __init__(self, parent, series, result):
        super().__init__(parent)
        self.setWindowTitle('Datos por periodo de retorno')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.series, self.inputs = series, {}
        layout = QVBoxLayout(self)
        help_label = QLabel('Completa o sustituye los valores para las curvas de lluvia y caudal. '
                            'Borra una cifra para recuperar el valor de referencia. El periodo activo '
                            'se edita en el Método racional.', self)
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        grid = QGridLayout()
        layout.addLayout(grid)
        for column, title in enumerate(('T (años)', 'Pd (mm)', 'Ccc (%)')):
            grid.addWidget(QLabel(title), 0, column)
        base = series.context(result, include_edits=False)
        periods = set(PERIODS)
        active = result.period if result else None
        if active is not None:
            periods.add(active)
        for row, t in enumerate(sorted(periods), 1):
            grid.addWidget(QLabel(_decimal(t)), row, 0)
            for column, (key, values) in enumerate((('pd', base.rainfall), ('ccc', base.climate)), 1):
                edit = QLineEdit(self)
                edit.setObjectName(f'ManualSeries_{key}_{t:g}')
                edit.setAlignment(Qt.AlignRight)
                reference = _decimal(values.get(t))
                if t == active:
                    edit.setText(reference)
                    edit.setReadOnly(True)
                    edit.setStyleSheet('background: #e7f3ed;')
                    edit.setToolTip('Periodo del formulario principal')
                else:
                    edit.setPlaceholderText(reference or 'Sin dato')
                    edit.setText(_decimal(series.edits.get((key, t))))
                    self.inputs[key, t] = edit
                if key == 'ccc' and t in base.climate_notes:
                    edit.setToolTip(base.climate_notes[t])
                grid.addWidget(edit, row, column)
        self.message = QLabel(self)
        self.message.setWordWrap(True)
        self.message.setStyleSheet('color: #a12222;')
        self.message.hide()
        layout.addWidget(self.message)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText('Aplicar')
        buttons.button(QDialogButtonBox.Cancel).setText('Cancelar')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(430, self.sizeHint().height())

    def accept(self):
        edits = dict(self.series.edits)
        for (key, t), edit in self.inputs.items():
            raw = edit.text().strip()
            if not raw:
                edits.pop((key, t), None)
                continue
            try:
                edits[key, t] = checked(key, raw)
            except ValueError as error:
                self.message.setText(f'T = {t:g} años · {error}')
                self.message.show()
                edit.setFocus()
                edit.selectAll()
                return
        self.series.edits = edits
        self.series.changed.emit()
        super().accept()
