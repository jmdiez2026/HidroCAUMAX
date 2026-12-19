"""Preview the hydrological effect of supervised burn classes without applying it."""
from copy import deepcopy

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import (QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                                QPushButton, QVBoxLayout)
from qgis.core import QgsApplication, QgsTask

from . import burn_po
from .satellite_burn_icons import set_review_icon
from .po_soil import NAMES, applied_basin_mean, inputs


class BurnPoPanel(QGroupBox):
    def __init__(self, review_dialog, basin_source):
        super().__init__('P₀ posincendio · Norma 5.2-IC (33400)', review_dialog)
        self.review_dialog = review_dialog
        self.basin_source = basin_source
        self.task = None
        self.result = None
        self.key = None
        self.last_classes = None
        self.disposed = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.calculate)
        layout = QVBoxLayout(self)
        self.status = QLabel('Preparando la comparación P₀…')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        self.refresh_button = QPushButton('Recalcular alternativa')
        self.refresh_button.clicked.connect(self.refresh)
        self.show_button = QPushButton('Mostrar perímetro en QGIS')
        self.show_button.clicked.connect(self.show_perimeter)
        self.apply_button = QPushButton('Aplicar P₀ supervisado')
        self.apply_button.clicked.connect(self.apply)
        for button, icon in ((self.refresh_button, 'calc'), (self.show_button, 'boundary'),
                             (self.apply_button, 'applypo')):
            set_review_icon(button, icon)
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)
        self.show_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.schedule()

    def context(self):
        d = self.basin_source() if self.basin_source else None
        if d is None or sip.isdeleted(d) or d._disposed or d.analysis is None:
            raise ValueError('Seleccione en Satélite la divisoria de una consulta de cuenca abierta.')
        if d._resolution_pending or d._surface_pending or not d._surface_valid or d._saving_project:
            raise ValueError('Espere a que finalice el cálculo de la divisoria y el MDT.')
        controller = d._internal_po_controller
        analysis = d.analysis
        clc = controller.clc.result
        if not clc or not clc.features:
            raise ValueError('Espere al recorte CLC2000 de esa cuenca.')
        widget = d.basin_hydrology_widget
        choice = widget.po_soil_choice()
        overrides = dict(controller._overrides or {})
        from pathlib import Path
        dem = Path(str(d.query.dem_path).split('|',1)[0])
        if not dem.is_file():
            raise ValueError('El MDT activo no está disponible.')
        key = (id(d), id(analysis), id(clc), str(dem), repr(choice), repr(sorted(overrides.items())))
        return d, controller, analysis, clc, choice, overrides, dem, key

    def refresh(self, *_):
        self.result = None
        self.schedule()

    def schedule(self, *_):
        if self.disposed:
            return
        if self.result is not None:
            import numpy as np
            try:
                if self.context()[-1] == self.key and np.array_equal(
                        self.last_classes, self.review_dialog.review.reviewed):
                    self.render()
                    return
            except (ValueError, RuntimeError, OSError):
                pass
        if self.task is not None:
            self.task.cancel()
            self.task = None
        self.result = None
        self.show_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.status.setText('Actualizando la propuesta de P₀…')
        self.timer.start(250)

    def calculate(self):
        if self.disposed:
            return
        try:
            d, controller, analysis, clc, choice, overrides, dem, key = self.context()
            soil = inputs(d, controller.project, choice)
        except (ValueError, RuntimeError, OSError) as error:
            self.status.setText(str(error))
            return
        review = self.review_dialog.review
        classes = review.reviewed.copy()
        grid = dict(self.review_dialog.grid)
        dates = list(self.review_dialog.dates)
        # Keep all QGIS objects on the main thread. The worker receives only
        # the frozen analysis, CLC records, input files, and numpy classification.
        def work(task):
            return burn_po.evaluate(analysis, dem, soil, clc, choice, overrides,
                                    classes, grid, dates, cancelled=task.isCanceled,
                                    progress=task.setProgress)
        def done(error, result=None):
            if self.disposed or sip.isdeleted(self) or self.task is not job:
                return
            self.task = None
            if error or not result:
                self.status.setText('No se pudo calcular la alternativa: ' + str(error or 'cancelada'))
                return
            try:
                if self.context()[-1] != key:
                    self.schedule()
                    return
            except (ValueError, RuntimeError, OSError) as exc:
                self.status.setText(str(exc))
                return
            self.result, self.key, self.last_classes = result, key, classes
            self.render()
        job = QgsTask.fromFunction('HidroCAUMAX · Comparación P₀ posincendio', work, on_finished=done)
        self.task = job
        if not QgsApplication.taskManager().addTask(job):
            self.task = None
            self.status.setText('No se pudo iniciar la evaluación P₀ posincendio.')

    @staticmethod
    def _value(value):
        return 'no disponible' if value is None else f'{value:.2f} mm'.replace('.', ',')

    def _applied(self, results):
        choice = self.result['choice']
        active = choice['active']
        stats = dict(results.get(active, {}), status='ok')
        return applied_basin_mean(choice, dict(soil_method=active, soil_comparison=results), stats)

    def pending(self):
        review = self.review_dialog.review
        return int(((review.automatic >= 0) & (review.status == 0)).sum())

    def render(self):
        result = self.result
        if result is None:
            return
        scenario = result['scenario']
        pending = self.pending()
        lines = [f"Zona propuesta: {scenario['burned_km2']:.3f} km² ({scenario['burned_pct']:.2f} % de la cuenca). "
                 f"Cobertura evaluada: {scenario['observed_pct']:.1f} %. "
                 "Los píxeles no evaluables mantienen el uso original.",
                 'P₀ de partida → P₀ posincendio (A=15 · B=8 · C=6 · D=4 mm en zonas quemadas):']
        for method in result['choice']['checked']:
            a, b = result['baseline'].get(method, {}), result['adjusted'].get(method, {})
            lines.append(f"{NAMES[method]}: {self._value(a.get('mean_mm'))} → {self._value(b.get('mean_mm'))}.")
        lines.append('P₀ aplicado según la selección de grupos: ' +
                     self._value(self._applied(result['baseline'])) + ' → ' +
                     self._value(self._applied(result['adjusted'])))
        lines.append(f'{pending:,} píxeles pendientes de supervisión. No se altera el Método Racional.'
                     if pending else 'Supervisión completa. Pulse Aplicar para activar el escenario.')
        if scenario['observed_pct'] < 100:
            lines.append('Cobertura parcial: la superficie no observada podría contener otras zonas quemadas.')
        self.status.setText('\n'.join(lines))
        self.show_button.setEnabled(scenario['burned_km2'] > 0)
        self.apply_button.setEnabled(not pending and scenario['observed_pct'] > 0
                                     and self._applied(result['adjusted']) is not None)

    def _current(self):
        if self.result is None or self.context()[-1] != self.key:
            raise ValueError('El resultado ya no corresponde a los datos activos. Recalcule la alternativa.')
        return self.context()[0]

    def show_perimeter(self):
        try:
            d = self._current()
            from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,
                                   QgsProject, QgsVectorLayer, QgsFillSymbol, QgsSingleSymbolRenderer)
            scenario = self.result['scenario']
            burn_po.scenario_geometry(scenario, d.analysis)
            layer = QgsVectorLayer('MultiPolygon', 'HidroCAUMAX · Zonas quemadas · ' +
                                  ' / '.join(scenario['dates']), 'memory')
            crs = QgsCoordinateReferenceSystem()
            if not crs.createFromWkt(scenario['crs_wkt']):
                raise ValueError('No se pudo proyectar el perímetro.')
            layer.setCrs(crs)
            geometry = QgsGeometry()
            geometry.fromWkb(bytes.fromhex(scenario['geometry_wkb']))
            if geometry.isEmpty():
                raise ValueError('No hay zonas quemadas para mostrar.')
            geometry.convertToMultiType()
            feature = QgsFeature()
            feature.setGeometry(geometry)
            ok, _ = layer.dataProvider().addFeatures([feature])
            if not ok:
                raise ValueError('No se pudo incorporar el perímetro.')
            layer.updateExtents()
            layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
                {'color':'221,79,31,90','outline_color':'165,40,15,255','outline_width':'0.45'})))
            from .po_layer_group import add
            add(QgsProject.instance(), layer)
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'Perímetro de incendio', str(error))

    def apply(self):
        try:
            d = self._current()
            if self.pending():
                raise ValueError('Confirme o corrija todos los píxeles pendientes antes de aplicar.')
            scenario = deepcopy(self.result['scenario'])
            if self._applied(self.result['adjusted']) is None:
                raise ValueError('No hay P₀ posincendio válido para la selección de grupos.')
            if QMessageBox.question(self, 'Aplicar P₀ posincendio',
                    f"¿Aplicar el P₀ supervisado a la cuenca ({scenario['burned_pct']:.2f} % quemado, "
                    f"{scenario['observed_pct']:.1f} % observado)? Se mantienen los usos originales "
                    "fuera del perímetro y podrá restaurar el P₀ original.") != QMessageBox.Yes:
                return
            from .satellite_burn_io import export_review
            review = self.review_dialog
            folder = export_review(review.output_folder, review.review, review.score,
                                   review.grid, review.dates, provenance=review.provenance)
            scenario.update(approved=True, review_folder=str(folder))
            d._internal_po_controller.apply_burn(scenario)
            review._saved_history = len(review.review.history)
            review._context_dirty = False
            self.status.setText(self.status.text() + '\nEscenario confirmado. P₀ interno se está recalculando.')
            self.apply_button.setEnabled(False)
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'P₀ posincendio', str(error))

    def dispose(self, *_):
        self.disposed = True
        self.timer.stop()
        if self.task is not None:
            self.task.cancel()
            self.task = None
