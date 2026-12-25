"""Launch steady or transient channel hydraulics from an active study."""
import math
from pathlib import Path
import tempfile

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QProgressBar, QProgressDialog, QPushButton, QSpinBox,
    QStyle, QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsFeatureRequest, QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsMapToolEmitPoint

from .clark_dialog import _Job
from .reach_sources import sources, ReachSource
from .storage_layout import results_directory


def _xy(point):
    if point is None:
        return 'Sin seleccionar'
    return ('X = %.1f   Y = %.1f m' % point).replace('.', ',')


def _line_parts(layer):
    """Snapshot the selected linework in the GUI thread before starting a task."""
    if layer is None or not layer.isValid() or not layer.crs().isValid():
        raise ValueError('Actualice las capas y elija una red de drenaje con SRC definido.')
    target = QgsCoordinateReferenceSystem('EPSG:25830')
    request = QgsFeatureRequest().setNoAttributes()
    request.setDestinationCrs(target, QgsProject.instance().transformContext())
    if layer.selectedFeatureCount():
        request.setFilterFids(layer.selectedFeatureIds())
    parts = []
    for feature in layer.getFeatures(request):
        geometry = feature.geometry()
        if geometry.isEmpty():
            continue
        for line in geometry.asMultiPolyline() if geometry.isMultipart() else [geometry.asPolyline()]:
            if len(line) > 1:
                parts.append([(p.x(), p.y()) for p in line])
    if not parts:
        raise ValueError('La red no contiene líneas utilizables.')
    return parts


def _configure_steady(dialog, run):
    """Transfer the directed reach, its adjusted closure and peak to Tool 13."""
    source = run['source']
    path = run['path']
    count = len(run['sections']) - 1
    step = math.floor(run['sections'][-1].station / count * 100) / 100
    if not dialog.multi_spacing.minimum() <= step <= dialog.multi_spacing.maximum():
        raise ValueError('La separación de secciones queda fuera del intervalo admisible.')
    if not dialog.discharge.minimum() <= source.peak <= dialog.discharge.maximum():
        raise ValueError('Qp fuera del intervalo admitido por el cálculo permanente.')
    dialog.output_directory.setText(str(Path(run['dem']).parent))
    dialog.dem_path.setText(str(run['dem']))
    dialog.network_path.setText(str(run['axis']))
    dialog.outlet_mode.setCurrentIndex(dialog.outlet_mode.findData('map'))
    dialog.hydraulic_prediction_mode.setCurrentIndex(0)
    dialog.discharge.setValue(source.peak)
    dialog.manning.setValue(run['manning'])
    dialog.section_width.setValue(int(run['width']))
    dialog.calculation_mode.setCurrentIndex(1)
    dialog.multi_direction.setCurrentIndex(1)
    dialog.multi_count.setValue(count)
    dialog.multi_spacing.setValue(step)
    dialog.mixed_regime_button.setChecked(True)
    dialog._closure_point = QgsPointXY(*path[0])
    dialog._closure_point_crs = QgsCoordinateReferenceSystem('EPSG:25830')
    dialog.picked_outlet_label.setText('Cierre ajustado · ' + _xy(path[0]))
    dialog._show_closure_marker(dialog._closure_point, dialog._closure_point_crs)


def _configure_basin(dialog, analysis, dem, network):
    dialog.output_directory.setText(str(network.parent))
    dialog.dem_path.setText(str(dem))
    dialog.network_path.setText(str(network))
    dialog._basin_network = str(network)
    dialog.outlet_mode.setCurrentIndex(dialog.outlet_mode.findData('map'))
    dialog._closure_point = QgsPointXY(analysis.outlet_x, analysis.outlet_y)
    dialog._closure_point_crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
    dialog.picked_outlet_label.setText('Cierre D8 de la cuenca · ' + _xy((analysis.outlet_x, analysis.outlet_y)))
    dialog._show_closure_marker(dialog._closure_point, dialog._closure_point_crs)
    dialog.discharge.setMinimum(0.)
    dialog.discharge.setSpecialValueText('Indica un caudal')
    dialog.discharge.setValue(0.)
    step = f'{analysis.cell_width:g}'.replace('.', ',')
    dialog._set_drainage_generation_status(f'Cuenca delineada · MDT {step} m · Red de la divisoria activa.')


class _PointPicker(QgsMapToolEmitPoint):
    """Let Escape abort the pick without losing the previous tool or selection."""
    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.canvasClicked.emit(QgsPointXY(), Qt.RightButton)
            return
        super().keyPressEvent(event)


class ReachDialog(QDialog):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.setWindowTitle('HidroCAUMAX · 13. Hidráulica')
        self.setModal(False)
        self.resize(665, 565)
        self._task = self._tool = self._previous = None
        self._manual_start = self._end = None
        self._linked_progress = None
        self._windows = []
        self._disposed = False
        layout = QVBoxLayout(self)
        self.form = QWidget()
        form = QFormLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        layout.addWidget(self.form)

        def pair(a, b):
            row = QHBoxLayout()
            row.addWidget(a, 1)
            row.addWidget(b)
            return row

        def number(low, high, value, suffix, digits=0):
            control = QDoubleSpinBox() if digits else QSpinBox()
            if digits:
                control.setDecimals(digits)
            control.setRange(low, high)
            control.setValue(value)
            control.setSuffix(suffix)
            return control

        self.scenario = QComboBox()
        self.scenario.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.scenario.setMinimumContentsLength(22)
        refresh = QPushButton('Actualizar')
        refresh.setIcon(self.style().standardIcon(QStyle.SP_BrowserReload))
        refresh.clicked.connect(self.refresh)
        form.addRow('Caudal de entrada', pair(self.scenario, refresh))
        self.mode = QLabel()
        self.mode.setWordWrap(True)
        self.mode.setStyleSheet('background:#e2f4ff;color:#133c60;padding:6px;border-radius:4px;')
        form.addRow(self.mode)
        self.peak = number(0., 1.e6, 0., ' m³/s', 4)
        self.peak.setSpecialValueText('Introduzca un caudal positivo')
        self.start_label = QLabel()
        self.pick_start = QPushButton('Marcar cierre en QGIS')
        self.pick_start.clicked.connect(lambda: self._pick(True))
        form.addRow('Caudal punta (Qp)', self.peak)
        form.addRow('Cierre · EPSG:25830', pair(self.start_label, self.pick_start))
        self.network = QComboBox()
        self.network.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.network.setMinimumContentsLength(22)
        self.network.setToolTip('Utilice líneas conectadas en el sentido del flujo. Si hay una selección solo se usan las líneas seleccionadas.')
        form.addRow('Eje del cauce', self.network)
        self.extent = QComboBox()
        self.extent.addItems(['Longitud fluvial aguas abajo', 'Punto final en el mapa'])
        self.length = number(10., 100000., 2000., ' m', 1)
        self.length.setSingleStep(100)
        self.pick_end = QPushButton('Marcar final en QGIS')
        self.pick_end.clicked.connect(lambda: self._pick(False))
        self.end_label = QLabel()
        self.end_label.setWordWrap(True)
        end_row = QHBoxLayout()
        end_row.addWidget(self.extent, 1)
        end_row.addWidget(self.length)
        end_row.addWidget(self.pick_end)
        form.addRow('Fin del tramo', end_row)
        form.addRow('', self.end_label)
        self.extent.currentIndexChanged.connect(self._set_extent)
        self.dem = QComboBox()
        self.dem.addItem('IGN · MDT05 del tramo (descarga automática)', None)
        self.dem.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.dem.setMinimumContentsLength(20)
        browse = QPushButton('Abrir GeoTIFF…')
        browse.clicked.connect(self._browse)
        form.addRow('MDT de 5 × 5 m', pair(self.dem, browse))
        self.width = number(10, 10000, 150, ' m')
        self.spacing = number(5, 10000, 100, ' m')
        self.manning = number(.005, .300, .035, '', 4)
        self.manning.setSingleStep(.001)
        form.addRow('Ancho de cada sección', self.width)
        form.addRow('Separación máxima', self.spacing)
        form.addRow('Rugosidad de Manning n', self.manning)
        note = QLabel('Se ajusta el cierre al cauce hasta 50 m. Revise las secciones y la rugosidad. '
                      'El MDT puede representar la superficie del agua y ocultar el lecho sumergido.')
        note.setWordWrap(True)
        note.setStyleSheet('background:#fff5da;color:#63470b;padding:6px;')
        form.addRow(note)
        self.status = QLabel()
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        layout.addStretch()
        actions = QHBoxLayout()
        self.single = QPushButton('Sección independiente')
        self.single.clicked.connect(lambda: self._steady(None))
        self.saved_basin = QPushButton('Abrir cuenca guardada…')
        self.saved_basin.clicked.connect(self._pick_saved_basin)
        self.run = QPushButton('Preparar tramo')
        self.run.setStyleSheet('QPushButton:enabled{background:#13745f;color:white;font-weight:bold;padding:6px 12px;border-radius:4px;}')
        self.run.clicked.connect(self._prepare)
        self.stop = QPushButton('Cancelar cálculo')
        self.stop.clicked.connect(self._cancel)
        self.stop.hide()
        self.close_button = QPushButton('Cerrar')
        self.close_button.clicked.connect(self.close)
        actions.addWidget(self.single)
        actions.addWidget(self.saved_basin)
        actions.addStretch()
        for button in (self.run, self.stop, self.close_button):
            actions.addWidget(button)
        layout.addLayout(actions)
        self.scenario.currentIndexChanged.connect(self._set_source)
        self._set_extent()
        self.refresh()

    def refresh(self):
        if self._task is not None:
            return
        self._restore_map()
        old = self.scenario.currentData()
        self.scenario.blockSignals(True)
        self.scenario.clear()
        for source in sources(self.plugin):
            i = self.scenario.count()
            self.scenario.addItem(source.label + ' · ' + _xy(source.outlet), source)
            self.scenario.setItemData(i, _xy(source.outlet), Qt.ToolTipRole)
            if source == old:
                self.scenario.setCurrentIndex(i)
        self.scenario.addItem('Caudal punta manual y cierre en el mapa', None)
        self.scenario.blockSignals(False)
        previous = self.network.currentData()
        self.network.clear()
        self.network.addItem('Generar red D8 en el sector del tramo', None)
        for layer in QgsProject.instance().mapLayers().values():
            if isinstance(layer, QgsVectorLayer) and layer.geometryType() == QgsWkbTypes.LineGeometry:
                self.network.addItem(layer.name(), layer.id())
        if previous:
            self.network.setCurrentIndex(max(0, self.network.findData(previous)))
        self._set_source()
        self.status.setText('Calcule el Método Racional o un hidrograma y pulse Actualizar para usar sus resultados.'
                            if self.scenario.count() == 1 else '')

    def _set_source(self, *_):
        source = self.scenario.currentData()
        self.peak.setReadOnly(source is not None)
        self.pick_start.setVisible(source is None)
        if source is not None:
            self.peak.setValue(source.peak)
        else:
            self.peak.setValue(0)
        self.start_label.setText(_xy(source.outlet if source else self._manual_start))
        self.mode.setText('Transitorio · Hidrograma completo Q(t) · Saint-Venant 1D. Inicio en seco y salida abierta.'
                          if source and source.inflow is not None else
                          'Permanente · Qp constante · Perfil por pasos con detección de régimen mixto y resalto.')

    def _set_extent(self, *_):
        by_point = self.extent.currentIndex() == 1
        self.length.setVisible(not by_point)
        self.pick_end.setVisible(by_point)
        self.end_label.setVisible(by_point)
        self.end_label.setText(_xy(self._end))

    def _browse(self):
        files, _ = QFileDialog.getOpenFileNames(self, 'Seleccionar MDT de 5 m', '', 'GeoTIFF (*.tif *.tiff)')
        if files:
            if self.dem.count() > 1:
                self.dem.removeItem(1)
            self.dem.addItem(Path(files[0]).name if len(files) == 1 else f'{len(files)} hojas de MDT05', files)
            self.dem.setCurrentIndex(1)

    def _pick(self, start):
        self._restore_map()
        canvas = self.iface.mapCanvas()
        self._previous = canvas.mapTool()
        self._tool = _PointPicker(canvas)
        self._tool.canvasClicked.connect(lambda point, button: self._picked(start, point, button))
        self._tool.deactivated.connect(self._interrupted)
        canvas.setMapTool(self._tool)
        self.hide()

    def _interrupted(self):
        if self._tool is not None:
            self._previous = self._tool = None
            if not self._disposed:
                self.show()

    def _restore_map(self):
        if self._tool is None:
            return
        canvas = self.iface.mapCanvas()
        tool, previous = self._tool, self._previous
        self._tool = self._previous = None
        if canvas.mapTool() is tool:
            canvas.unsetMapTool(tool)
            if previous is not None and not sip.isdeleted(previous):
                canvas.setMapTool(previous)
        tool.deleteLater()

    def _picked(self, start, point, button):
        try:
            if button == Qt.LeftButton:
                crs = self.iface.mapCanvas().mapSettings().destinationCrs()
                transform = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem('EPSG:25830'), QgsProject.instance())
                location = transform.transform(QgsPointXY(point))
                coords = location.x(), location.y()
                if start:
                    self._manual_start = coords
                    self.start_label.setText(_xy(coords))
                else:
                    self._end = coords
                    self._set_extent()
                self.status.clear()
        except Exception as exc:
            self.status.setText('No se pudo transformar el punto. ' + str(exc))
        finally:
            self._restore_map()
            self.show()
            self.raise_()

    def _cancel(self):
        if self._task is not None:
            self._task.cancel()
            self.stop.setEnabled(False)
            self.status.setText('Cancelando…')

    def _prepare(self):
        if self._disposed or self._task is not None:
            return
        from .reach_run import prepare_reach
        source = self.scenario.currentData()
        try:
            if source is None:
                if not self._manual_start or self.peak.value() <= 0:
                    raise ValueError('Indique un Qp positivo y marque el punto de cierre.')
                source = ReachSource('Qp manual', self._manual_start, self.peak.value())
            elif source not in sources(self.plugin):
                raise ValueError('El cálculo ha cambiado. Pulse Actualizar y vuelva a elegir el caudal.')
            by_point = self.extent.currentIndex() == 1
            if by_point and not self._end:
                raise ValueError('Marque en QGIS un punto final situado aguas abajo del cierre.')
            length = None if by_point else self.length.value()
            end = self._end if by_point else None
            width, spacing = self.width.value(), self.spacing.value()
            if length and length > spacing * 100:
                raise ValueError(f'Para 100 intervalos como máximo, use una separación de al menos {math.ceil(length / 100)} m.')
            network_id = self.network.currentData()
            lines = _line_parts(QgsProject.instance().mapLayer(network_id)) if network_id else None
            dem = self.dem.currentData()
            manning = self.manning.value()
            root = results_directory('Hidraulica', create=True)
        except Exception as exc:
            self.status.setText(str(exc))
            return

        def work(task):
            folder = Path(tempfile.mkdtemp(prefix='Tramo_', dir=root))
            try:
                return prepare_reach(source, lines, length, end, width, spacing, manning, dem, folder,
                                     cancelled=task.isCanceled, progress=task.setProgress)
            except Exception:
                try:
                    folder.rmdir()  # only a still-empty folder created by this run
                except OSError:
                    pass
                raise

        def done(error, run=None):
            if self._disposed or sip.isdeleted(self) or self._task is not job:
                return
            self._task = None
            self._busy(False)
            if job.isCanceled():
                self.status.setText('Cálculo cancelado.')
                return
            if error or run is None:
                self.status.setText('No se pudo preparar el tramo. ' + str(error or 'Sin resultado.'))
                return
            try:
                self._display(run)
            except Exception as exc:
                self.status.setText(f'No se pudo mostrar el resultado. {exc}\nCarpeta del tramo · {run["dem"].parent}')

        job = _Job('HidroCAUMAX · Simulación del tramo aguas abajo', work, done)
        self._task = job
        self._busy(True)
        self.status.setText('Preparando el tramo, el MDT de 5 m y las secciones…')
        job.progressChanged.connect(self._update_progress)
        if not QgsApplication.taskManager().addTask(job):
            self._task = None
            self._busy(False)
            self.status.setText('No se pudo iniciar el cálculo hidráulico.')

    def _update_progress(self, percent):
        if self._task is not None and not self._disposed:
            self.progress.setValue(round(percent))

    def _busy(self, busy):
        for widget in (self.form, self.single, self.saved_basin, self.run):
            widget.setEnabled(not busy)
        self.progress.setValue(0)
        self.progress.setVisible(busy)
        self.stop.setEnabled(busy)
        self.stop.setVisible(busy)

    def _track(self, viewer):
        viewer.setAttribute(Qt.WA_DeleteOnClose)
        viewer.setWindowIcon(self.windowIcon())
        self._windows.append(viewer)
        viewer.destroyed.connect(lambda *_: self._windows.remove(viewer) if viewer in self._windows else None)
        viewer.show()
        viewer.raise_()

    def _steady(self, run):
        from .hydraulics import HydraulicDialog
        viewer = HydraulicDialog(self.iface, self.iface.mainWindow())
        if run is not None:
            try:
                _configure_steady(viewer, run)
            except Exception:
                viewer.close()
                viewer.deleteLater()
                raise
        self._track(viewer)
        if run is not None:
            viewer._schedule_auto_recalculation()

    def _pick_saved_basin(self):
        file, _ = QFileDialog.getOpenFileName(self, 'Abrir cuenca HidroCAUMAX', '',
                                             'Proyectos HidroCAUMAX (*.hidrocuenca *.json)')
        if file:
            self.open_basin(saved_path=file)

    def open_basin(self, owner=None, *, saved_path=None):
        if self._disposed or self._task is not None:
            return
        if owner is not None and not owner._flow_animation_available():
            owner._set_resolution_status_text('Espera a que termine el cálculo de la divisoria y el D8.')
            return
        initial = (owner.analysis, owner.query) if owner is not None else None

        def work(task):
            from .hydraulics.basin_drainage import build_network
            if initial is None:
                from .session_store import load_session
                saved = load_session(saved_path)
                analysis, query = saved.analysis, saved.query
            else:
                analysis, query = initial
            dem = Path(str(query.dem_path or '').split('|', 1)[0])
            directions = Path(str(query.directions_path or '').split('|', 1)[0])
            if not dem.is_file() or not directions.is_file():
                raise ValueError('El proyecto debe incluir el MDT y las direcciones D8 de la divisoria.')
            root = results_directory('Hidraulica', create=True)
            folder = Path(tempfile.mkdtemp(prefix='Cuenca_', dir=root))
            try:
                network = build_network(analysis, dem, directions, folder, task.isCanceled, task.setProgress)
                return analysis, dem, network
            except Exception:
                try:
                    folder.rmdir()
                except OSError:
                    pass
                raise

        def done(error, result=None):
            if self._disposed or self._task is not job:
                return
            self._task = None
            self._linked_progress = None
            indicator.canceled.disconnect(job.cancel)
            indicator.close()
            indicator.deleteLater()
            self._busy(False)
            if job.isCanceled():
                return
            if owner is not None and (sip.isdeleted(owner) or not owner._flow_animation_available()
                                      or owner.analysis is not initial[0] or owner.query is not initial[1]):
                self.iface.messageBar().pushWarning('13. Hidráulica', 'La cuenca cambió. Abre Hidráulica de nuevo.')
                return
            if error or result is None:
                self.iface.messageBar().pushWarning('13. Hidráulica', str(error or 'Falta la red D8.'))
                return
            from .hydraulics import HydraulicDialog
            viewer = HydraulicDialog(self.iface, self.iface.mainWindow())
            _configure_basin(viewer, *result)
            self._track(viewer)

        indicator = self._linked_progress = QProgressDialog(
            'Preparando el cauce y la red D8 de la cuenca…', 'Cancelar', 0, 100, self.iface.mainWindow())
        indicator.setWindowTitle('HidroCAUMAX · 13. Hidráulica')
        indicator.setAutoClose(False)
        job = self._task = _Job('HidroCAUMAX · Red D8 de la cuenca para Hidráulica', work, done)
        indicator.canceled.connect(job.cancel)
        def display_progress(value):
            if self._linked_progress is indicator:
                indicator.setValue(round(value))
        job.progressChanged.connect(display_progress)
        self._busy(True)
        if not QgsApplication.taskManager().addTask(job):
            done('QGIS no pudo iniciar la preparación.')
            return
        indicator.show()

    def _display(self, run):
        sections = run['sections']
        info = (f'{len(sections)} secciones · {sections[-1].station:.1f} m · '
                + str(run['dem'].parent))
        self.status.setText('\n'.join([info, *run['warnings']]))
        if run['result'] is None:
            self._steady(run)
            return
        from .reach_results import ReachResults
        result = run['result']
        result['warnings'] = list(run['warnings']) + list(result['warnings'])
        viewer = ReachResults(self.iface, [s.station for s in sections], [s.points for s in sections],
                              result, run['source'].start, self.iface.mainWindow())
        viewer.setWindowTitle(viewer.windowTitle() + ' · ' + run['source'].label)
        viewer.attach_map(run['dem'], sections)
        self._track(viewer)

    def done(self, code):
        self._cancel()
        self._restore_map()
        super().done(code)

    def dispose(self):
        self._disposed = True
        self._cancel()
        self._restore_map()
        if self._linked_progress is not None:
            self._linked_progress.close()
            self._linked_progress.deleteLater()
            self._linked_progress = None
        for window in list(self._windows):
            if not sip.isdeleted(window):
                window.close()
        self.close()
