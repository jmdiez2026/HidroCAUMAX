"""Rainfall and threshold panels for a manual study, independent of any D8 basin."""
from math import isfinite
from types import SimpleNamespace

from qgis.PyQt.QtCore import QLocale, QSignalBlocker, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QHeaderView, QLabel, QScrollArea, QTableWidget,
                                QTableWidgetItem, QVBoxLayout, QWidget)
from qgis.gui import QgsMapCanvas
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsPointXY,
                       QgsProject)

from .basin_hydrology import basin_fingerprint
from .basin_hydrology_controller import BasinHydrologyController
from .basin_hydrology_widget import BasinHydrologyWidget, PrecipitationPlotInputs
from .native_decimal import format_decimal
from .rational_frequency import FrequencyPoint, PERIODS, RationalFrequency
from .rational_manual_series import manual_rainfall_curve
from .rational_manual_point import STUDY_RADIUS_M, study_polygon


def _text(number, unit='', precision='.2f'):
    return '—' if number is None else format_decimal(number, precision) + unit


def _circle(x, y):
    polygon = study_polygon(QgsPointXY(x, y))
    return SimpleNamespace(geometry_wkb=bytes(polygon.asWkb()), area_m2=polygon.area(),
                           crs_wkt=QgsCoordinateReferenceSystem('EPSG:25830').toWkt(),
                           study_radius_m=STUDY_RADIUS_M, cell_width=None, cell_height=None)


class ManualHydrologyWidget(QWidget):
    """Retain the native paired graphs, exports and soil tools across both tabs."""

    _surface_valid = True
    _surface_pending = _resolution_pending = False

    def __init__(self, parent=None, iface=None):
        super().__init__(parent)
        self.iface = iface
        self.setMinimumWidth(1)
        self._can_map = (callable(getattr(iface, 'mapCanvas', None))
                         and isinstance(iface.mapCanvas(), QgsMapCanvas))
        self.analysis = self._point = self._erosivity = None
        self._disposed = self._threshold = self._soil_started = self._r_started = False
        self._defaults = None
        self._curve = manual_rainfall_curve(None, None)
        self._cedex, self._external = (), ()
        self._soil_controllers = ()
        self._po_records = {}
        self._r_record = None
        self._vector_map_link = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel(self)
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setStyleSheet('QLabel { color: #154e70; font-weight: bold; padding: 3px; }')
        layout.addWidget(self.summary, 0, Qt.AlignTop)
        self.threshold_table = table = QTableWidget(0, 5, self)
        table.setHorizontalHeaderLabels(('T (años)', 'Po (mm)', 'βm', 'FT', 'Po′ (mm)'))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().hide()
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        table.setToolTip('Po′ = Po × βm × FT. Se respeta el valor del formulario en el periodo elegido.')
        layout.addWidget(table)
        self.basin_hydrology_widget = w = BasinHydrologyWidget(self)
        w.setMinimumWidth(1)
        layout.addWidget(w)
        layout.addStretch(1)
        # No basin-specific raster editing or input transfer. The spatial references
        # can never set a manual value or change the catchment area.
        for control in (*w._po_action_bars.values(), *w.po_source_checks.values(),
                        *w._pd_buttons, *w._k_buttons, *w._r_buttons,
                        w.status_label, w.k_status_label):
            control.hide()
        w.p0_group.setTitle('Umbrales de referencia en el círculo de 500 m')
        w.po_instruction_label.setText(
            'El cálculo usa el Po del formulario. Las dos medias del círculo sirven para comparar.')
        w.igme_hydrogeology_widget.setTitle('Permeabilidad del círculo de estudio · IGME 1:200.000')
        for widget in (w.clc2000_widget, w.igme_hydrogeology_widget, w.p0_group):
            for item in widget.findChildren(QWidget):
                if item.toolTip():
                    item.setToolTip(item.toolTip().replace('la divisoria activa', 'el círculo de estudio')
                                    .replace('de la divisoria', 'del círculo')
                                    .replace('de la cuenca', 'del círculo'))
        w.rainfall_group.setTitle('Precipitaciones máximas diarias · Pd-T')
        for field in (w.period_spin, w.precipitation_spin):
            field.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
        w.period_spin.setDecimals(2)
        w.period_spin.setRange(2, 500)
        w.period_spin.valueChanged.connect(self._query)
        w.precipitation_spin.valueChanged.connect(self._query)
        w.k_title_label.setText('Torrencialidad del Método racional')
        self._po = BasinHydrologyController(self._po_ready, lambda *_: None, self._po_error, self)
        self.show_threshold(False)

    @property
    def body_scroll(self):
        # The same widget can be reparented to either tab's scroll area.
        ancestor = self.parentWidget()
        while ancestor is not None and not isinstance(ancestor, QScrollArea):
            ancestor = ancestor.parentWidget()
        return ancestor or self

    def ensureWidgetVisible(self, *args):
        # A standalone panel has no scroll container.
        pass

    def show_threshold(self, enabled):
        if self._disposed:
            return
        self._threshold = bool(enabled)
        w = self.basin_hydrology_widget
        if not enabled and self._vector_map_link is not None:
            self._vector_map_link.clear()
            self._soil_basin_controller._clear_map_selection()
        self.threshold_table.setVisible(enabled)
        w.setVisible(not enabled or self.analysis is not None)
        w.rainfall_group.setVisible(not enabled)
        w.p0_group.setVisible(enabled and self.analysis is not None)
        for widget in (w.clc2000_widget, w.igme_hydrogeology_widget):
            widget.setVisible(enabled and self.analysis is not None and self._can_map)
        self.summary.setText(getattr(self, '_po_summary' if enabled else '_pd_summary', ''))
        self._load_visible_sources()

    def update_result(self, result, context):
        if self._disposed:
            return
        w = self.basin_hydrology_widget
        point = getattr(context, 'x', None), getattr(context, 'y', None)
        point = point if all(v is not None and isfinite(v) for v in point) else None
        if self._point != point:
            self._point = point
            self._reset_sources()
            self._defaults = None
            self.analysis = _circle(*point) if point else None
        values = result.values if result else {}
        period = result.period if result else None
        self._curve = manual_rainfall_curve(result, context)
        self._pd_summary = '     ·     '.join((
            'Pd-T = ' + _text(values.get('pd'), ' mm'),
            'FRA = ' + _text(values.get('fra')),
            'Ccc = ' + _text(values.get('ccc'), ' %'),
            'Pd corregida = ' + _text(values.get('corrected'), ' mm')))
        if getattr(context, 'loading', False):
            self._pd_summary += '\nConsultando las capas del círculo de 500 m…'
        self._po_summary = '     ·     '.join((
            'Po = ' + _text(values.get('p0'), ' mm'), 'βm = ' + _text(values.get('beta')),
            'FT = ' + _text(values.get('ft')), "Po′ = " + _text(values.get('p0_corrected'), ' mm'),
            'C = ' + _text(values.get('c'), precision='.4f')))
        if values.get('p0') is None:
            self._po_summary += '\nIntroduce el umbral básico Po en el Método racional.'
        if point is None:
            self._po_summary += '\nSelecciona un punto en el mapa para consultar los suelos del entorno.'
        w.r_group.setVisible(point is not None)
        w.k_value_label.setText(_text(values.get('torrentiality')))
        w.k_result_row.fit_contents()
        defaults = period, values.get('pd')
        if defaults != self._defaults:
            self._defaults = defaults
            with QSignalBlocker(w.period_spin), QSignalBlocker(w.precipitation_spin):
                w.period_spin.setValue(period if period is not None else 100)
                w.precipitation_spin.setMinimum(-.01)
                w.precipitation_spin.setSpecialValueText('Pendiente')
                w.precipitation_spin.setValue(-.01 if defaults[1] is None else defaults[1])
        self._ccc = values.get('ccc')
        self._table(context)
        self._thresholds(result, context)
        self._query()
        self.show_threshold(self._threshold)

    def _thresholds(self, result, context):
        table = self.threshold_table
        table.setRowCount(len(self._curve.points))
        values = result.values if result else {}
        origins = result.origins if result else {}
        for row, point in enumerate(self._curve.points):
            t, po = point.period, values.get('p0')
            current = t == self._curve.accepted_period
            source = getattr(context, 'correctors', {}).get(t, {})
            beta, ft = (values.get(k) if current or origins.get(k) == 'manual' else source.get(k)
                        for k in ('beta', 'ft'))
            corrected = values.get('p0_corrected') if current else (
                None if None in (po, beta, ft) else po * beta * ft)
            for column, value in enumerate((t, po, beta, ft, corrected)):
                item = QTableWidgetItem(_text(value, precision='.2f' if column else 'g'))
                item.setTextAlignment(Qt.AlignCenter)
                if current:
                    item.setBackground(QColor('#dceeff'))
                table.setItem(row, column, item)
        table.verticalHeader().setDefaultSectionSize(table.fontMetrics().height() + 6)
        table.setFixedHeight(table.horizontalHeader().sizeHint().height()
                             + table.verticalHeader().length() + 2 * table.frameWidth())

    def _table(self, context):
        w = self.basin_hydrology_widget
        table = w.rainfall_table
        table.setRowCount(len(self._curve.points))
        records = getattr(context, 'rainfall_records', {})
        cedex = getattr(context, 'cedex', None)
        if cedex is None:
            manual = getattr(context, 'manual_periods', ())
            cedex = {t: pd for t, pd in getattr(context, 'rainfall', {}).items() if t not in manual}
        cedex_points, external_points = [], []
        for column in (2, 3):
            table.setColumnHidden(column, not records and self.analysis is None)
        for row, point in enumerate(self._curve.points):
            t, pd = point.period, point.flow
            data = records.get(t, {})
            original = cedex.get(t, data.get('mean_mm'))
            external = pd if point.origin == 'manual' else None
            if original is not None:
                cedex_points.append((t, original))
            if external is not None:
                external_points.append((t, external))
            stats = data.get('statistics') or {}
            cells = [_text(t, precision='g'), '', _text(stats.get('min_mm')), _text(stats.get('max_mm')), '']
            tip = [str(data.get('source_path') or '')]
            if data.get('valid_fraction') is not None:
                tip.append('Superficie válida del círculo ' + _text(100 * data['valid_fraction'], ' %'))
            rate = getattr(context, 'climate', {}).get(t)
            if t == self._curve.accepted_period:
                rate = self._ccc
            if rate is not None:
                tip.append('Ccc = ' + _text(rate, ' %'))
            for column, cell in enumerate(cells):
                item = QTableWidgetItem(cell)
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip('\n'.join(filter(None, tip)))
                if column == 0 and t == self._curve.accepted_period:
                    font = table.font()
                    font.setBold(True)
                    item.setFont(font)
                table.setItem(row, column, item)
            table.set_row_source(row, t, original, external)
        self._cedex, self._external = tuple(cedex_points), tuple(external_points)
        w.show_rainfall_reference(has_external=bool(self._external), has_cedex=bool(self._cedex))
        w.method_label.setText(
            ('Las medias CEDEX y los estadísticos corresponden al círculo de 500 m. '
             if self.analysis else '')
            + 'Escribe o pega los valores en Pd-Externo. Cada dato externo tiene prioridad para su periodo. '
            + ('Pulsa Supr para recuperar el cuantil de HidroMET.'
               if getattr(context, 'hidromet_active', False)
               else 'Pulsa Supr para volver a usar la Pd del CEDEX.'))
        w._rainfall_rows_timer.start(0)
        w.plots.selected = None

    def _query(self, *_):
        w = self.basin_hydrology_widget
        period, pd = w.period_spin.value(), w.precipitation_spin.value()
        if self._defaults and self._defaults[0] is not None and round(self._defaults[0], 2) == period:
            period = self._defaults[0]
        if self._defaults and self._defaults[1] is not None and round(self._defaults[1], 2) == pd:
            pd = self._defaults[1]
        reference = RationalFrequency(tuple(FrequencyPoint(t, value, 'CEDEX')
                                            for t, value in self._cedex), period, pd)
        try:
            estimate = reference.flow_at(period)
        except ValueError:
            estimate = None
        try:
            solutions, intervals = reference.periods_at(pd) if pd >= 0 else ((), ())
        except ValueError:
            solutions, intervals = (), ()
        w.forward_label.setText('Pd = <b>' + _text(estimate, ' mm') + '</b>')
        years = [_text(t) for t in solutions] + [_text(a) + '–' + _text(b) for a, b in intervals]
        w.inverse_label.setText('T = <b>' + (', '.join(years) + ' años' if years else '—') + '</b>')
        w.plots.state = PrecipitationPlotInputs(
            dict(input_period=period, input_flow=pd, cedex=self._cedex, external=self._external),
            self._cedex, dict(flow=estimate),
            dict(solutions=[dict(period=t) for t in solutions],
                 intervals=[dict(min_period=a, max_period=b) for a, b in intervals])) if self._cedex or self._external else None
        w.precipitation_export.set_available(bool(self._cedex or self._external))
        w.plots.update()
        w._statistics_layout_timer.start(0)

    def _reset_sources(self):
        self._po.cancel()
        if self._erosivity is not None:
            self._erosivity.cancel()
            self._erosivity = None
        self.analysis = None
        self._r_record = None
        self._soil_started = self._r_started = False
        for controller in self._soil_controllers:
            controller.clear()
        w = self.basin_hydrology_widget
        w.set_erosivity_result(None, 'Pendiente de consulta.')
        self._show_po({}, 'Pendiente de consulta.')

    def ensure_soil_controllers(self):
        if self._can_map and not self._soil_controllers:
            from .basin_vector_table_link import BasinVectorTableLink
            from .soil_basin_controller import SoilBasinController
            from .clc2000_controller import Clc2000Controller
            from .igme_hydrogeology_controller import IgmeHydrogeologyController
            self._vector_map_link = BasinVectorTableLink(self)
            self._soil_basin_controller = SoilBasinController(self)
            self._clc2000_controller = Clc2000Controller(self)
            self._igme_hydrogeology_controller = IgmeHydrogeologyController(self)
            self._soil_controllers = (self._soil_basin_controller, self._clc2000_controller,
                                      self._igme_hydrogeology_controller)

    def _load_visible_sources(self):
        if self._disposed or self.analysis is None or not self.isVisible():
            return
        w = self.basin_hydrology_widget
        if self._threshold and not self._soil_started:
            self._soil_started = True
            self._show_po({}, 'Calculando en el círculo…')
            self._po.calculate('po_sources', self.analysis, {})
            if self._can_map:
                self.ensure_soil_controllers()
                w.soil_analysis_changed.emit(self.analysis)
            else:
                w.set_soil_groups_status('Abre el análisis en QGIS para consultar los grupos hidrológicos.')
        if not self._threshold and not self._r_started:
            from .basin_erosivity import source_path
            from .basin_erosivity_controller import ErosivityTask
            self._r_started = True
            w.set_erosivity_result(None, 'Consultando el factor R en el círculo…')
            src = source_path(None, QgsProject.instance())
            self._erosivity = ErosivityTask(self.analysis, None, src, self._point, self._r_ready)
            if QgsApplication.taskManager().addTask(self._erosivity) == 0:
                self._r_ready(self._erosivity, False)

    def _r_ready(self, task, success):
        if self._disposed or task is not self._erosivity:
            return
        self._erosivity = None
        status = '' if success else task.error or 'Factor R no disponible.'
        if success and task.result.get('status') == 'partial':
            status = 'Cobertura parcial del círculo de estudio.'
        self._r_record = task.result if success else None
        self.basin_hydrology_widget.set_erosivity_result(self._r_record, status)

    def _po_ready(self, key, kind, results):
        if not self._disposed and self.analysis is not None and key == basin_fingerprint(self.analysis):
            self._show_po(results, '')

    def _po_error(self, message):
        self._show_po({}, message)

    def _show_po(self, results, message):
        self._po_records = results
        w = self.basin_hydrology_widget
        for record, title, label, stats, coverage in (
            (results.get('p0'), '100 m · AdrLBallesteros', w.p0_label,
             w.p0_statistics_label, w.coverage_label),
            (results.get('po_miteco'), '500 m · MITECO', w.po_miteco_label,
             w.po_miteco_statistics_label, w.po_miteco_coverage_label),
        ):
            mean = record.get('mean_mm') if record else None
            label.setText('<b>' + title + '</b><br>Po medio = ' + _text(mean, ' mm'))
            label.setToolTip(record.get('source_path', '') if record else '')
            metrics = (record or {}).get('statistics')
            stats.setText(message or (' · '.join(
                key + ' ' + _text(metrics[field], ' mm') for key, field in (
                    ('Máx.', 'max_mm'), ('Mín.', 'min_mm'),
                    ('Desv.', 'stddev_mm'))) if metrics else 'Sin datos en el círculo.'))
            coverage.setVisible(bool(record))
            coverage.setText('Superficie válida ' + _text(100 * record['valid_fraction'], ' %')
                             if record else '')
        w._statistics_layout_timer.start(0)

    def showEvent(self, event):
        super().showEvent(event)
        self._load_visible_sources()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.basin_hydrology_widget.fit_width(event.size().width())

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._reset_sources()
        self._po.dispose()
        for controller in self._soil_controllers:
            controller.dispose()
        if self._vector_map_link is not None:
            self._vector_map_link.dispose()
