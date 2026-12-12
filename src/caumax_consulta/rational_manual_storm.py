"""Live IC-5.2 storm analysis for a manual calculation without a delineated basin."""

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QFrame, QLabel, QPushButton, QScrollArea, QTabWidget,
    QVBoxLayout, QWidget,
)

from .native_decimal import format_decimal
from .runoff_comparison import compare_runoff_depths
from .storm_blocks import MANUAL_FORMULA_DESCRIPTION
from .storm_blocks_export import StormBlocksExportController
from .storm_blocks_widget import StormBlocksWidget


def _show(value, unit, precision='.2f'):
    return '—' if value is None else f'{format_decimal(value, precision)} {unit}'


class ManualStormDialog(QDialog):
    """Keep the live storm controls when the user returns to the manual form."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('HidroCAUMAXManualStorm')
        self.setWindowTitle('HidroCAUMAX · IC-5.2 Análisis Cuenca · Modo Manual')
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self._disposed = False
        self._coefficient = None
        outer = QVBoxLayout(self)
        self.header = QLabel(self)
        self.header.setWordWrap(True)
        self.header.setTextFormat(Qt.PlainText)
        self.header.setStyleSheet(
            'QLabel { background: #e7f3ed; color: #15583b; border-left: 4px solid #197047; '
            'padding: 7px; font-weight: bold; }')
        self.header.setToolTip('El área procede del Método racional. El círculo de estudio '
                               'solo se utiliza para consultar los rásteres.')
        outer.addWidget(self.header)

        self.analysis_tabs = QTabWidget(self)
        self.analysis_tabs.setObjectName('HidroCAUMAXAnalysisTabs')
        self.analysis_tabs.tabBar().setStyleSheet('QTabBar::tab { padding: 4px 8px; }')
        self.body_scroll = QScrollArea(self.analysis_tabs)
        self.body_scroll.setFrameShape(QFrame.NoFrame)
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.analysis_tabs.addTab(self.body_scroll, 'Aguacero Bloques')
        outer.addWidget(self.analysis_tabs, 1)

        body = QWidget()
        body.setMinimumWidth(1)
        layout = QVBoxLayout(body)
        self.storm_blocks_widget = storm = StormBlocksWidget(body)
        layout.addWidget(storm)
        self.body_scroll.setWidget(body)
        storm.source_label.setToolTip(MANUAL_FORMULA_DESCRIPTION)
        storm.scs_runoff_check.setChecked(True)
        self._storm_export_controller = StormBlocksExportController(storm, parent=self)
        self.comparison = QLabel(storm.block_panel)
        self.comparison.setWordWrap(True)
        self.comparison.setTextFormat(Qt.PlainText)
        self.comparison.setStyleSheet('QLabel { color: #154e70; font-weight: bold; }')
        self.comparison.setToolTip(
            'Ambos métodos usan la lluvia total del aguacero seleccionado. '
            'El cálculo racional aplica C × P. SCS-MOPU usa el umbral básico Po.')
        panel = storm.block_panel.layout()
        panel.insertWidget(panel.indexOf(storm.block_plot), self.comparison)
        storm.result_changed.connect(self._update_comparison)

        close = QPushButton('Cerrar', self)
        close.setAutoDefault(False)
        close.clicked.connect(self.reject)
        outer.addWidget(close, 0, Qt.AlignRight)
        self.setMinimumSize(380, 280)
        screen = QApplication.desktop().availableGeometry(parent or self)
        self.resize(min(890, int(screen.width() * .94)), min(945, int(screen.height() * .88)))
        self.update_result(None)

    def update_result(self, result):
        """Publish the complete current snapshot, including missing fields."""
        if self._disposed:
            return
        values = result.values if result is not None else {}
        period = result.period if result is not None else None
        flow = result.flow if result is not None else None
        self.header.setText('     ·     '.join((
            'Modo Manual', 'T = ' + _show(period, 'años', 'g'),
            'A = ' + _show(values.get('area'), 'km²'),
            'Tc = ' + _show(values.get('tc'), 'h'),
            'Q = ' + _show(flow, 'm³/s'),
        )))
        if result is not None and any(result.origins.get(key) == 'manual'
                                      for key in ('fa', 'intensity', 'computed_rainfall')):
            self.header.setText(self.header.text() + '\nLa curva IDF utiliza Id e I1/Id para cada duración. '
                                'Los valores fijados solo para Tc se conservan en el formulario.')
        self._coefficient = values.get('c')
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
            runoff = dict(coefficient=self._coefficient, threshold_mm=values['p0'])
        self.storm_blocks_widget.set_inputs(inputs, message=message, runoff_context=runoff)
        # A change in C or Po alone updates SCS without rebuilding the IDF.
        self._update_comparison()

    def _update_comparison(self):
        storm = self.storm_blocks_widget
        runoff = storm.runoff_snapshot()
        if storm.result is None:
            self.comparison.clear()
            self.comparison.hide()
            return
        if runoff is None:
            text = 'Introduce el umbral básico Po para calcular la escorrentía SCS.'
        elif self._coefficient is None:
            text = 'Completa C o los correctores de Po para comparar con el Método racional.'
        else:
            event = compare_runoff_depths(
                runoff.rainfall_mm, self._coefficient, runoff.threshold_mm)
            text = ('Racional (C = ' + format_decimal(self._coefficient, '.4f') + ') = '
                    + _show(event.rational_runoff_mm, 'mm')
                    + '     ·     SCS-MOPU = ' + _show(event.scs_runoff_mm, 'mm')
                    + '     ·     Diferencia = ' + _show(event.difference_mm, 'mm'))
        self.comparison.setText(text)
        self.comparison.show()

    def dispose(self):
        """Stop the shared controllers when the manual calculation is discarded."""
        if self._disposed:
            return
        self._disposed = True
        self._storm_export_controller.dispose()
        self.storm_blocks_widget.dispose()
        self.close()
