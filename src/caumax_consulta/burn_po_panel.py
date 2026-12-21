"""Preview the hydrological effect of supervised burn classes without applying it."""
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import (QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                                QPushButton, QVBoxLayout, QFileDialog, QToolButton)
from qgis.core import QgsApplication, QgsTask

from . import burn_po
from .satellite_burn_icons import set_review_icon
from .po_soil import NAMES, applied_basin_mean, inputs


_READY = 'Supervisión completa. Pulse «Aplicar P₀ supervisado» para activar el escenario.'


class _PendingBasin(ValueError):
    """The source is still being prepared. Retry without starting a worker."""


class _NoBasin(_PendingBasin):
    """Only the satellite outline is available."""


class BurnPoPanel(QGroupBox):
    def __init__(self, review_dialog, basin_source):
        super().__init__('P₀ posincendio · Norma 5.2-IC (33400)', review_dialog)
        self.review_dialog = review_dialog
        self.basin_source = basin_source
        self.linked = getattr(basin_source, 'project_basin', None)
        self._preparing = False
        self._prepare_error = ''
        self._automatic = False
        self.area = getattr(basin_source, 'area', None)
        self.task = None
        self.comparison = None
        self.result = None
        self.archived = None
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
        # The map command lives beside the class transparency slider.
        self.show_button = QPushButton('Mostrar perímetro en QGIS', review_dialog)
        self.show_button.clicked.connect(self.show_perimeter)
        self.apply_button = QPushButton('Aplicar P₀ supervisado')
        self.apply_button.setStyleSheet("""
            QPushButton {border:1px solid #bec7c3; border-radius:4px; padding:3px 8px;}
            QPushButton:enabled {
                background:qlineargradient(x1:0,y1:0,x2:0.18,y2:1,stop:0 #ecfff1,
                    stop:0.38 #bcf2cf,stop:0.47 #ddfbe7,stop:0.56 #aff0c4,stop:1 #92e4b0);
                color:#073f29; border-color:#3a9963; font-weight:bold;
            }
            QPushButton:enabled:hover {background:#cafbd8; border-color:#107844;}
            QPushButton:enabled:pressed {background:#80d59d;}
            QPushButton:disabled {background:#eef1f0; color:#808985;}
        """)
        self.apply_button.clicked.connect(self.apply)
        self.generate_button = QPushButton('Generar capa P₀ supervisado')
        self.generate_button.setToolTip(
            'Compara el P₀ inicial y el supervisado del método activo y guarda cada GeoTIFF. '
            'Requiere completar la supervisión. No modifica la cuenca.')
        self.generate_button.clicked.connect(self.generate)
        for button, icon in ((self.show_button, 'boundary'), (self.apply_button, 'applypo'),
                             (self.generate_button, 'classes')):
            set_review_icon(button, icon)
            button.setAutoDefault(False)
        row.addWidget(self.apply_button)
        row.addWidget(self.generate_button)
        self.link_button = QToolButton(self)
        self.link_button.setText('Vincular cuenca…')
        self.link_button.setToolTip('Leer el MDT, los usos y los grupos de un .hidrocuenca sin cambiar el proyecto.')
        self.link_button.clicked.connect(self._link)
        self.link_button.hide()
        row.addWidget(self.link_button)
        self.retry_button = QToolButton(self)
        self.retry_button.setText('Reintentar P₀')
        self.retry_button.clicked.connect(self._retry)
        self.retry_button.hide()
        row.addWidget(self.retry_button)
        row.addStretch()
        layout.addLayout(row)
        self.show_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.generate_button.setEnabled(False)
        self.schedule()

    def _link(self):
        from .satellite_basin_link import read_portable_basin
        path, _ = QFileDialog.getOpenFileName(self, 'Vincular cuenca para P₀', '',
                                              'Cuenca HidroCAUMAX (*.hidrocuenca)')
        if not path or self.disposed:
            return
        try:
            self.linked = read_portable_basin(path, self.area)
        except (ValueError, RuntimeError, OSError, TypeError, KeyError) as error:
            QMessageBox.warning(self, 'Vincular cuenca', str(error))
            return
        if self._preparing:
            job, self.task = self.task, None
            self._preparing = False
            job.cancel()
        self._automatic = False
        self._retry()

    def _retry(self):
        self._prepare_error = ''
        self.retry_button.hide()
        self.schedule()

    def context(self):
        try:
            return self._live_context()
        except (ValueError, RuntimeError, OSError):
            if self.linked is None:
                raise
            basin = self.linked
            return (basin, None, basin.analysis, basin.clc, basin.choice, basin.overrides,
                    basin.dem, ('portable', id(basin)))

    def _live_context(self):
        d = self.basin_source() if self.basin_source else None
        if d is None or sip.isdeleted(d) or d._disposed or getattr(d, '_delineation_cleared', False):
            raise _NoBasin('Para calcular P₀ inicial y posincendio, abre el análisis de esta divisoria '
                                'o vincula su archivo .hidrocuenca.' if self.area is not None else
                                'Para calcular los dos P₀, abre el análisis de la cuenca correspondiente.')
        if d.analysis is None or d._resolution_pending or d._surface_pending or not d._surface_valid or d._saving_project:
            raise _PendingBasin('Esperando a que finalice el cálculo de la divisoria y el MDT…')
        controller = d._internal_po_controller
        analysis = d.analysis
        clc = controller.clc.result
        if not clc or not clc.features:
            raise _PendingBasin('Esperando al recorte CLC2000 de esa cuenca…')
        widget = d.basin_hydrology_widget
        choice = widget.po_soil_choice()
        overrides = dict(controller._overrides or {})
        from pathlib import Path
        dem = Path(str(d.query.dem_path).split('|',1)[0])
        if not dem.is_file():
            raise ValueError('El MDT activo no está disponible.')
        key = (id(d), id(analysis), id(clc), str(dem), repr(choice), repr(sorted(overrides.items())))
        return d, controller, analysis, clc, choice, overrides, dem, key

    def _matches(self, key):
        return key == self.key and np.array_equal(self.last_classes, self.review_dialog.review.reviewed)

    def _context_error(self, error):
        if self.archived is None:
            self.status.setText(str(error))
        elif self.result is not None:
            self.render()
            if not isinstance(error, _PendingBasin):
                self.status.setText(self.status.text() + '\n' + str(error))
        else:
            self.status.setText('Perímetro guardado. ' + str(error))
        self.link_button.setVisible(self.area is not None)
        if isinstance(error, _PendingBasin) and not self.disposed:
            self.timer.start(1500)

    def restore_snapshot(self, state, area):
        if not ('po' in state or 'perimeter' in state):
            return
        self.timer.stop()
        self.last_classes = self.review_dialog.review.reviewed.copy()
        if 'po' in state:
            self.result = state['po']
            self.archived = SimpleNamespace(analysis=SimpleNamespace(**self.result['analysis']))
            self.render()
        else:
            self.archived = SimpleNamespace(analysis=SimpleNamespace(
                geometry_wkb=area.basin_polygon, crs_wkt=area.wkt, area_m2=area.basin_km2*1e6))
            self.archived.perimeter = state['perimeter']
            self.status.setText('Perímetro guardado. Preparando el P₀ inicial y posincendio…')
            self.show_button.setEnabled(state['perimeter']['burned_km2'] > 0)
        # A consultation may finish opening after the images. Keep the saved
        # comparison usable until a new computation actually succeeds.
        self.timer.start(250)

    def schedule(self, *_):
        if self.disposed:
            return
        if self.archived is not None:
            if np.array_equal(self.last_classes, self.review_dialog.review.reviewed):
                if self.result is not None:
                    self.render()
                if self.task is None:
                    self.timer.start(250)
                return
            self.archived = None
        if self._preparing:
            # The worker prepares terrain and land cover independently of edits.
            return
        if self.result is not None or self.task is not None:
            try:
                if self._matches(self.context()[-1]):
                    # Confirmations can change the pending count without
                    # changing a single pixel of the hydrological input.
                    if self.result is not None:
                        self.render()
                    return
            except (ValueError, RuntimeError, OSError):
                pass
        if self.task is not None:
            old, self.task = self.task, None
            old.cancel()
        self._clear_comparison()
        self.result = self.key = self.last_classes = None
        self.show_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.status.setText('Actualizando la propuesta de P₀…')
        self.timer.start(250)

    def _prepare_inputs(self):
        from . import satellite_auto_po
        self.link_button.show()
        if self._prepare_error:
            self._context_error(_PendingBasin(self._prepare_error))
            return
        area, project = self.area, self.linked
        try:
            sources = satellite_auto_po.snapshot_sources()
        except (OSError, ValueError, RuntimeError) as error:
            self._failed_inputs(error)
            return
        self.status.setText('Preparando P₀ inicial y posincendio con ' +
                            ('el MDT de la cuenca y CLC2000…' if project is not None else
                             'MDT25 del IGN, CLC2000 y HYSOGs…'))

        def work(task):
            if project is not None:
                return satellite_auto_po._land_cover(project.analysis, sources, task.isCanceled)
            return satellite_auto_po.prepare_basin(area, sources, cancelled=task.isCanceled,
                                                   progress=task.setProgress)

        def done(error, result=None):
            if self.disposed or sip.isdeleted(self) or self.task is not job:
                return
            self.task = None
            self._preparing = False
            if error or result is None:
                self._failed_inputs(error or 'Operación cancelada.')
                return
            if project is not None:
                project.clc = result
            else:
                self.linked = result
                self._automatic = True
            self.calculate()

        job = QgsTask.fromFunction('HidroCAUMAX · Datos para P₀', work, on_finished=done)
        self.task = job
        self._preparing = True
        if not QgsApplication.taskManager().addTask(job):
            self.task = None
            self._preparing = False
            self._failed_inputs('QGIS no pudo iniciar la preparación.')

    def _failed_inputs(self, error):
        self._prepare_error = f'No se pudo preparar el P₀. {error}'
        self.retry_button.show()
        # Poll for a newly opened basin, but never repeat a failed download.
        self._context_error(_PendingBasin(self._prepare_error))

    def calculate(self):
        if self.disposed or self.task is not None:
            return
        self.timer.stop()
        try:
            d, controller, analysis, clc, choice, overrides, dem, key = self.context()
            if d is self.linked:
                if getattr(d, 'po_error', ''):
                    raise ValueError(d.po_error)
                if clc is None:
                    self._prepare_inputs()
                    return
            # A linked file is read-only. Reconnect automatically if its
            # analysis later becomes available, without recomputing on each tick.
            if self.result is not None and self.key and self.key[0] == 'portable':
                if self._matches(key):
                    self.timer.start(1500)
                    return
                self.archived = SimpleNamespace(analysis=SimpleNamespace(**self.result['analysis']))
            soil = d.sources if d is self.linked else inputs(d, controller.project, choice)
            self.link_button.setVisible(d is self.linked)
            self.retry_button.hide()
        except _NoBasin as error:
            if self.area is not None and self.result is None:
                self._prepare_inputs()
            else:
                self._context_error(error)
            return
        except (ValueError, RuntimeError, OSError) as error:
            self._context_error(error)
            return
        review = self.review_dialog.review
        classes = review.reviewed.copy()
        grid = dict(self.review_dialog.grid)
        dates = list(self.review_dialog.dates)
        if self.result is None:
            self.status.setText('Calculando el P₀ inicial y posincendio…')
        # Keep all QGIS objects on the main thread. The worker receives only
        # the frozen analysis, CLC records, input files, and numpy classification.
        def work(task):
            return burn_po.evaluate(analysis, dem, soil, clc, choice, overrides,
                                    classes, grid, dates, cancelled=task.isCanceled,
                                    progress=task.setProgress, keep_rasters=True)
        def done(error, result=None):
            if self.disposed or sip.isdeleted(self) or self.task is not job:
                return
            self.task = None
            if error or not result:
                self.retry_button.show()
                self._context_error('No se pudo calcular la alternativa: ' + str(error or 'cancelada'))
                return
            try:
                if not self._matches(self.context()[-1]):
                    self.schedule()
                    return
            except (ValueError, RuntimeError, OSError) as exc:
                self._context_error(exc)
                return
            result['analysis'] = {name: getattr(analysis, name) for name in (
                'geometry_wkb', 'crs_wkt', 'area_m2', 'cell_width', 'cell_height')}
            result['analysis']['geometry_wkb'] = bytes(analysis.geometry_wkb)
            if d is self.linked and self._automatic:
                result['automatic_mdt25'] = True
            self._clear_comparison()
            self.archived = None
            self.result = result
            self.render()
            if d is self.linked:
                self.timer.start(1500)
        job = QgsTask.fromFunction('HidroCAUMAX · Comparación P₀ posincendio', work, on_finished=done)
        self.key, self.last_classes = key, classes
        self.task = job
        if not QgsApplication.taskManager().addTask(job):
            self.task = None
            self._context_error('No se pudo iniciar la evaluación P₀ posincendio.')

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
        label = ('Clasificación automática' if np.array_equal(self.last_classes, self.review_dialog.review.automatic)
                 else 'Reclasificación supervisada')
        lines = [f"{label} · Zona propuesta: {scenario['burned_km2']:.3f} km² ({scenario['burned_pct']:.2f} % de la cuenca). "
                 f"Cobertura evaluada: {scenario['observed_pct']:.1f} %. "
                 "Los píxeles no evaluables mantienen el uso original.",
                 'P₀ inicial → P₀ posincendio (A=15 · B=8 · C=6 · D=4 mm en zonas quemadas):']
        for method in result['choice']['checked']:
            a, b = result['baseline'].get(method, {}), result['adjusted'].get(method, {})
            lines.append(f"{NAMES[method]}: {self._value(a.get('mean_mm'))} → {self._value(b.get('mean_mm'))}.")
        lines.append('P₀ según la selección de grupos: ' +
                     self._value(self._applied(result['baseline'])) + ' → ' +
                     self._value(self._applied(result['adjusted'])))
        lines.append(f'{pending:,} píxeles pendientes. «Aplicar Re-clasificación» confirmará los pendientes.'
                     if pending else _READY)
        if self.archived is not None:
            lines[-1] = 'P₀ archivado. Para aplicarlo, abre la cuenca correspondiente y verifica la propuesta.'
        elif self.key and self.key[0] == 'portable':
            lines[-1] = 'Puedes guardar la propuesta en Satélite. Para aplicarla, abre el análisis de la cuenca.'
        if result.get('automatic_mdt25'):
            lines.append('Estimación automática con MDT25 del IGN, CLC2000 y HYSOGs.')
        elif self.key and self.key[0] == 'portable' and self.archived is None:
            lines.append(f"Cuenca vinculada en modo lectura · MDT de {result['analysis']['cell_width']:g} m.")
        if scenario['observed_pct'] < 100:
            lines.append('Cobertura parcial: la superficie no observada podría contener otras zonas quemadas.')
        self.status.setText('\n'.join(lines))
        self.show_button.setEnabled(scenario['burned_km2'] > 0)
        ready = not pending and scenario['observed_pct'] > 0
        self.apply_button.setEnabled(self.archived is None and self.key is not None
                                     and self.key[0] != 'portable' and ready
                                     and self._applied(result['adjusted']) is not None)
        method = result['choice']['active']
        if (ready and result.get('rasters') is not None and
                all(result[stage][method].get('mean_mm') is not None for stage in ('baseline', 'adjusted'))):
            self.generate_button.setEnabled(True)
        else:
            self._clear_comparison()

    def _clear_comparison(self):
        self.generate_button.setEnabled(False)
        dialog, self.comparison = self.comparison, None
        if dialog is not None and not sip.isdeleted(dialog):
            dialog.reject()

    def generate(self):
        if self.disposed or not self.generate_button.isEnabled():
            return
        try:
            d = self._current()
            if self.pending():
                raise ValueError('Completa la supervisión antes de generar la capa de P₀.')
            if self.comparison is not None:
                self.comparison.raise_()
                self.comparison.activateWindow()
                return
            from .burn_po_compare import BurnPoComparison
            dialog = BurnPoComparison(self, d.analysis, self.result, self.review_dialog.output_folder)
            self.comparison = dialog
            dialog.finished.connect(self._comparison_closed)
            dialog.show()
            dialog.prepare()
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'Comparación de P₀', str(error))

    def _comparison_closed(self, *_):
        self.comparison = None

    def _current(self):
        if self.archived is not None and np.array_equal(self.last_classes, self.review_dialog.review.reviewed):
            return self.archived
        try:
            context = self.context()
        except (ValueError, RuntimeError, OSError):
            self.schedule()
            raise
        if self.result is None or not self._matches(context[-1]):
            self.schedule()
            raise ValueError('Los datos han cambiado. Espere a que se actualice la alternativa.')
        return context[0]

    def show_perimeter(self):
        try:
            d = self._current()
            from qgis.core import (QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry,
                                   QgsProject, QgsVectorLayer, QgsFillSymbol, QgsSingleSymbolRenderer)
            scenario = self.result['scenario'] if self.result else d.perimeter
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
        if self.archived is not None or (self.key and self.key[0] == 'portable'):
            return
        try:
            d = self._current()
            if self.pending():
                raise ValueError('Confirme o corrija todos los píxeles pendientes antes de aplicar.')
            proposal = self.result
            scenario = deepcopy(proposal['scenario'])
            if self._applied(self.result['adjusted']) is None:
                raise ValueError('No hay P₀ posincendio válido para la selección de grupos.')
            if QMessageBox.question(self, 'Aplicar P₀ posincendio',
                    f"¿Aplicar el P₀ supervisado a la cuenca ({scenario['burned_pct']:.2f} % quemado, "
                    f"{scenario['observed_pct']:.1f} % observado)? Se mantienen los usos originales "
                    "fuera del perímetro y podrá restaurar el P₀ original.") != QMessageBox.Yes:
                return
            # The modal confirmation runs a nested Qt event loop.
            if self._current() is not d or self.pending() or self.result is not proposal:
                raise ValueError('Los datos han cambiado. Revise la nueva propuesta antes de aplicarla.')
            from .satellite_burn_io import export_review
            review = self.review_dialog
            folder = export_review(review.output_folder, review.review, review.score,
                                   review.grid, review.dates, provenance=review.provenance)
            scenario.update(approved=True, review_folder=str(folder))
            d._internal_po_controller.apply_burn(scenario)
            # Applying to a basin does not update the user's satellite archive.
            if getattr(review, '_satellite_owner', None) is None:
                review._saved_history = len(review.review.history)
                review._context_dirty = False
            self.status.setText(self.status.text().replace(
                _READY, 'Escenario confirmado. Consulta el P₀ actualizado en Análisis Cuenca.'))
            self.apply_button.setEnabled(False)
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, 'P₀ posincendio', str(error))

    def dispose(self, *_):
        self.disposed = True
        self.linked = None
        self.link_button.hide()
        self._clear_comparison()
        self.result = self.last_classes = None
        self.timer.stop()
        if self.task is not None:
            self.task.cancel()
            self.task = None
