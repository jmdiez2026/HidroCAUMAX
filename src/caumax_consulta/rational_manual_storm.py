"""Live IC-5.2 manual analysis without terrain or a delineated basin."""

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QTabWidget,
    QVBoxLayout, QWidget,
)

from .analysis_pin import AnalysisPinButton
from .native_decimal import format_decimal
from .rational_export import application_button
from .rational_manual_series import ManualSeries, SeriesEditor
from .storm_blocks import MANUAL_FORMULA_DESCRIPTION
from .storm_blocks_export import StormBlocksExportController
from .storm_blocks_widget import StormBlocksWidget


def _show(value, unit, precision='.2f'):
    return '—' if value is None else f'{format_decimal(value, precision)} {unit}'


class ManualStormDialog(QDialog):
    """Retain the live pages and user settings for the lifetime of the manual form."""

    active_rainfall_edited = pyqtSignal(object)
    RAIN, AGRO, DISCHARGE, THRESHOLD, STORM = range(5)
    # Older portable projects used the original tab positions as section IDs.
    analysis_tab_ids = (0, 4, 1, 2, 3)
    TAB_TITLES = ('Lluvias Máximas (Pd-T)', 'Agroclimático', 'Caudales Máximos (Qp-T)',
                  'Umbral Po', 'Aguacero Bloques')
    SHORT_TITLES = ('Lluvias', 'Agroclimático', 'Caudales', 'Umbral Po', 'Aguacero Bloques')
    MINI_TITLES = ('Pd-T', 'Agroclima', 'Qp-T', 'Po', 'Bloques')

    def __init__(self, parent=None, *, iface=None, series=None):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXManualStorm')
        self.setWindowTitle('HidroCAUMAX · IC-5.2 Análisis Cuenca · Modo Manual')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self._disposed = False
        self.iface = iface
        self.result = None
        self.series = series if series is not None else ManualSeries(self)
        self.discharge = self.hydrology = self.agro = None
        self._pages = []
        self._hydrology_scroll = None
        outer = QVBoxLayout(self)
        banner = QFrame(self)
        banner.setObjectName('HidroCAUMAXManualSummary')
        banner.setStyleSheet('QFrame#HidroCAUMAXManualSummary { background: #e7f3ed; '
                             'border-left: 4px solid #197047; }')
        summary = QHBoxLayout(banner)
        summary.setContentsMargins(7, 3, 4, 3)
        self.header = QLabel(banner)
        self._summary = ()
        self._summary_note = ''
        self.header.setWordWrap(True)
        self.header.setTextFormat(Qt.PlainText)
        self.header.setStyleSheet('QLabel { color: #15583b; font-weight: bold; }')
        self.header.setToolTip('El área procede del Método racional. El círculo de estudio '
                               'solo se utiliza para consultar los rásteres.')
        summary.addWidget(self.header, 1)
        # Manual studies are owned by the form until its bridge releases them.
        self.pin_button = AnalysisPinButton(banner, self, None, 'manual', default=False)
        if not self.pin_button.isWindow():
            summary.addWidget(self.pin_button, 0, Qt.AlignTop)
        self.save_project_button = application_button(banner)
        summary.addWidget(self.save_project_button, 0, Qt.AlignTop | Qt.AlignRight)
        outer.addWidget(banner)

        self.analysis_tabs = QTabWidget(self)
        self.analysis_tabs.setObjectName('HidroCAUMAXAnalysisTabs')
        self.analysis_tabs.tabBar().setStyleSheet('QTabBar::tab { padding: 4px 8px; }')
        self.analysis_tabs.setUsesScrollButtons(True)
        for title in self.TAB_TITLES:
            page = QWidget(self.analysis_tabs)
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(2, 2, 2, 2)
            self._pages.append(page)
            tab = self.analysis_tabs.addTab(page, title)
            self.analysis_tabs.setTabToolTip(tab, title)
        self.analysis_tabs.setCurrentIndex(self.STORM)
        self.body_scroll = QScrollArea(self.analysis_tabs)
        self.body_scroll.setFrameShape(QFrame.NoFrame)
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._pages[self.STORM].layout().addWidget(self.body_scroll)
        outer.addWidget(self.analysis_tabs, 1)

        body = QWidget()
        body.setMinimumWidth(1)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.storm_blocks_widget = storm = StormBlocksWidget(body, show_scs_runoff=True)
        layout.addWidget(storm)
        self.body_scroll.setWidget(body)
        storm.source_label.setToolTip(MANUAL_FORMULA_DESCRIPTION)
        self._storm_export_controller = StormBlocksExportController(storm, parent=self)

        footer = QHBoxLayout()
        self.edit_series = QPushButton('Editar Pd y Ccc por periodo…', self)
        self.edit_series.setAutoDefault(False)
        self.edit_series.clicked.connect(self._edit_series)
        footer.addWidget(self.edit_series)
        self.series_status = QLabel(self)
        self.series_status.setWordWrap(True)
        footer.addWidget(self.series_status, 1)
        close = QPushButton('Cerrar', self)
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        footer.addWidget(close)
        outer.addLayout(footer)
        self.series.changed.connect(self._refresh_pages)
        self.analysis_tabs.currentChanged.connect(self._enter_page)
        self.setMinimumSize(380, 280)
        screen = QApplication.desktop().availableGeometry(parent or self)
        self.resize(min(890, int(screen.width() * .94)), min(945, int(screen.height() * .88)))
        if series is None:
            self.update_result(None)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not hasattr(self, 'analysis_tabs'):
            return
        tabs = self.analysis_tabs
        # A QGIS side window is often only 550 px wide. Keep all five
        # destinations in view and retain their full names as tooltips.
        metrics = tabs.tabBar().fontMetrics()
        margin = 3 if event.size().width() < 450 else 9
        self.layout().setContentsMargins(margin, 8, margin, 8)
        self._fit_summary()
        available = event.size().width() - 2 * margin - 4
        titles = self.MINI_TITLES
        for candidate in (self.TAB_TITLES, self.SHORT_TITLES):
            if sum(metrics.horizontalAdvance(t) + 20 for t in candidate) <= available:
                titles = candidate
                break
        for index, title in enumerate(titles):
            if tabs.tabText(index) != title:
                tabs.setTabText(index, title)

    def _fit_summary(self):
        if not self._summary:
            return
        # Wrap between quantities rather than inside values or unit names.
        lines = [self._summary[0]]
        for field in self._summary[1:]:
            joined = lines[-1] + ' · ' + field
            if self.header.fontMetrics().horizontalAdvance(joined) <= self.header.width():
                lines[-1] = joined
            else:
                lines.append(field)
        self.header.setText('\n'.join(lines) + self._summary_note)

    @staticmethod
    def _scroll(widget, page):
        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(widget)
        page.layout().addWidget(scroll)
        return scroll

    def _enter_page(self, index):
        if self._disposed or index < 0:
            return
        page = self._pages[index]
        if index not in (self.RAIN, self.THRESHOLD) and self.hydrology is not None:
            self.hydrology.show_threshold(False)
        if index == self.DISCHARGE and self.discharge is None:
            from .rational_manual_discharge import ManualDischargeWidget
            self.discharge = ManualDischargeWidget(page)
            self._scroll(self.discharge, page)
        elif index in (self.RAIN, self.THRESHOLD):
            if self.hydrology is None:
                from .rational_manual_hydrology import ManualHydrologyWidget
                self.hydrology = ManualHydrologyWidget(page, iface=self.iface)
                table = self.hydrology.basin_hydrology_widget.rainfall_table
                table.edits_requested.connect(self._edit_rainfall)
                self._hydrology_scroll = self._scroll(self.hydrology, page)
            else:
                page.layout().addWidget(self._hydrology_scroll)
                self._hydrology_scroll.show()
            self.hydrology.show_threshold(index == self.THRESHOLD)
            self._hydrology_scroll.verticalScrollBar().setValue(0)
        elif index == self.AGRO and self.agro is None:
            from .rational_manual_agro import ManualAgroWidget
            self.agro = ManualAgroWidget(page, iface=self.iface)
            self._scroll(self.agro, page)
        self._refresh_pages()
        if index == self.AGRO:
            self.agro.enter()

    def _refresh_pages(self):
        if self._disposed:
            return
        index = self.analysis_tabs.currentIndex()
        frequency = index in (self.DISCHARGE, self.RAIN)
        if frequency or index == self.THRESHOLD:
            self.series.ensure_series()
        context = self.series.context(self.result)
        self.edit_series.setVisible(frequency)
        self.edit_series.setEnabled(not context.loading)
        self.series_status.setToolTip('\n'.join(context.errors))
        message = ''
        if frequency:
            if context.loading:
                message = 'Consultando el círculo de estudio…'
            elif context.x is None:
                message = 'Sin punto de estudio. Puedes completar la serie a mano.'
            elif context.errors:
                message = 'Faltan datos en la serie. Consulta el detalle aquí o complétalos a mano.'
            elif context.scenario and not all(t in context.climate for t in (2, 5)):
                message = 'Sin extrapolar Ccc fuera de la cobertura CEDEX.'
            else:
                message = 'Valores de referencia del círculo de 500 m.'
        self.series_status.setText(message)
        for widget in (self.discharge, self.hydrology, self.agro):
            if widget is not None:
                widget.update_result(self.result, context)

    def _edit_rainfall(self, changes):
        """Publish the complete paste once, including the main form's period."""
        if self._disposed:
            return
        for period, value in changes.items():
            self.series.set_rainfall(period, value)
        if self.result is not None and self.result.period in changes:
            # The panel recalculates and refreshes all the tabs synchronously.
            self.active_rainfall_edited.emit(changes[self.result.period])
        else:
            self.series.changed.emit()

    def _edit_series(self):
        dialog = SeriesEditor(self, self.series, self.result)
        dialog.exec_()
        dialog.deleteLater()

    def update_result(self, result, *, point=None, scenario=None, horizon=None, dem_path=''):
        """Publish the complete current snapshot, including missing fields."""
        if self._disposed:
            return
        self.result = result
        self.series.set_location(point, scenario, horizon, dem_path)
        self._refresh_pages()
        values = result.values if result is not None else {}
        period = result.period if result is not None else None
        flow = result.flow if result is not None else None
        self._summary = (
            'Modo Manual', 'T = ' + _show(period, 'años', 'g'),
            'A = ' + _show(values.get('area'), 'km²'),
            'Tc = ' + _show(values.get('tc'), 'h'),
            'Q = ' + _show(flow, 'm³/s'),
        )
        self._summary_note = ''
        if result is not None and any(result.origins.get(key) == 'manual'
                                      for key in ('fa', 'intensity', 'computed_rainfall')):
            self._summary_note = ('\nLa curva IDF utiliza Id e I1/Id para cada duración. '
                                  'Los valores fijados solo para Tc se conservan en el formulario.')
        self._fit_summary()
        inputs = dict(area_km2=values.get('area'), return_period=period,
                      precipitation_mm=values.get('pd'), concentration_time_h=values.get('tc'),
                      torrentiality=values.get('torrentiality'),
                      daily_intensity_mm_h=values.get('id'),
                      manual_daily_intensity_mm_h=values.get('id'))
        message = ''
        if period is None:
            message = 'Introduce un periodo de retorno entre 2 y 500 años en el Método racional.'
        elif values.get('id') is None and all(values.get(key) is not None for key in
                                              ('area', 'pd', 'tc', 'torrentiality')):
            message = 'Completa la intensidad diaria Id-T o sus datos de cálculo en el Método racional.'
        runoff = None
        if not message and all(values.get(key) is not None
                               for key in ('area', 'pd', 'tc', 'torrentiality', 'id', 'p0')):
            runoff = dict(coefficient=values.get('c'), threshold_mm=values['p0'])
        self.storm_blocks_widget.set_inputs(inputs, message=message, runoff_context=runoff)

    def dispose(self):
        """Stop the shared controllers when the manual calculation is discarded."""
        if self._disposed:
            return
        self._disposed = True
        self.series.cancel()
        for widget in (self.discharge, self.hydrology, self.agro):
            if widget is not None:
                widget.dispose()
        self._storm_export_controller.dispose()
        self.storm_blocks_widget.dispose()
        if self.isVisible():
            self.close()
