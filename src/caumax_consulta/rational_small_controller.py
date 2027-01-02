"""Automatic MDT25 outlet selection in the native Método racional form."""
from pathlib import Path
from uuid import uuid4
from weakref import ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QSizePolicy
from qgis.core import QgsApplication, QgsGeometry

from .free_basin_dialog import FreeBasinTask
from .rational_small import SmallTerrain, correct_area, terrain_for
from .storage_layout import results_directory


class SmallBasinController:
    """One local pair per dialog and one cancellable terrain request per point."""

    def __init__(self, bridge, binding, group):
        self.bridge, self.binding, self.dialog = bridge, binding, binding.dialog
        self._source = None
        self._source_connections = []
        self._source_pending = self._source_climate_changed = False
        self._source_timer = QTimer(self.dialog)
        self._source_timer.setSingleShot(True)
        self._source_timer.timeout.connect(self._refresh_source_inputs)
        self.task = None
        self.check = QCheckBox('Cuenca pequeña · MDT25', group)
        self.check.setObjectName('HidroCAUMAXSmallBasin')
        self.check.setToolTip(
            'Para cierres fuera de la red negra. Marca el punto o introduce X e Y. '
            'Se descarga el MDT25 del IGN y se calcula D8 desde la celda marcada, '
            'sin aplicar el mínimo del MDT de 500 m ni cambiar las capas de CAUMAX.')
        self._default_tip = self.check.toolTip()
        self.status = QLabel(group)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.row = QHBoxLayout()
        self.row.addWidget(self.check)
        self.row.addWidget(self.status, 1)
        group.layout().addLayout(self.row, group.layout().rowCount(), 0, 1, -1)
        self.check.toggled.connect(self.toggle)
        self.dialog.txtArea.textChanged.connect(self._area_changed)
        self.dialog._hidrocaumax_small_controller = self

    @classmethod
    def install(cls, bridge, binding):
        group = getattr(binding.dialog, 'groupBox_3', None)
        if group is not None and isinstance(group.layout(), QGridLayout):
            return cls(bridge, binding, group)
        return None

    def _area_changed(self, text):
        if terrain_for(self.dialog) and text and not self.binding.calculating:
            try:
                correct_area(self.dialog)
            except ValueError:
                pass  # The editor handles incomplete text.

    def _status(self, message):
        self.status.setToolTip(message)
        self.status.setText(self.status.fontMetrics().elidedText(
            message, Qt.ElideRight, max(120, self.status.width())))

    def _show_terrain_controls(self, visible):
        self.check.setVisible(visible)
        self.status.setVisible(visible)

    def toggle(self, enabled):
        if not enabled:
            self.clear()
        self.bridge._coordinates_changed(self.binding)
        self.binding.error.hide()
        self.binding.coordinates_edited = False
        self._status('Indica el cierre fuera de la red' if enabled else '')
        if enabled and all(field.strip() for field in self.bridge._fields(self.dialog)):
            self.bridge._schedule_recalculation(self.binding, parameters=True)

    def cancel(self):
        if self.task is not None:
            task, self.task = self.task, None
            task.callback = None
            task.cancel()
            self._status('')

    def clear(self):
        self.cancel()
        self._disconnect_source()
        self.dialog._hidrocaumax_small_terrain = None
        self._show_terrain_controls(True)
        self.check.setText('Cuenca pequeña · MDT25')
        self.check.setToolTip(self._default_tip)
        self.dialog.basinCalc = None
        self.dialog.btnCalculate.setEnabled(False)
        outline = getattr(self.dialog, 'rubberBand', None)
        if outline is not None:
            outline.setToGeometry(QgsGeometry())
        marker = getattr(self.dialog, 'maxDistanceMarker', None)
        if marker is not None:
            if marker.scene() is not None:
                marker.scene().removeItem(marker)
            self.dialog.maxDistanceMarker = None
        # No stale area, rainfall, slope or discharge from the previous outlet
        # while a new download is running or after a failed delineation.
        from .rational_basin import EFFECTIVE_INPUT_FIELDS
        for name in (*EFFECTIVE_INPUT_FIELDS, 'txtComputedRainfall'):
            widget = getattr(self.dialog, name, None)
            if widget is not None:
                with QSignalBlocker(widget):
                    widget.clear()
                widget.hasBeenEdited = False
        self.binding.decimal_presentation.sync()
        self._status('')

    def defer(self, stage):
        """Consumed by the native calculation observer before either stage runs."""
        if not self.check.isChecked():
            return False
        if self.task is not None:
            return True
        try:
            x, y, _ = self.bridge._study_point(self.binding)
            terrain = terrain_for(self.dialog)
            if terrain is not None and (x, y) == (terrain.x, terrain.y):
                return False
            if stage != 'parameters':
                raise ValueError('Calcula primero las variables intermedias de la cuenca pequeña.')
            self.binding.recalculation_timer.stop()
            self.binding.error.hide()
            self.dialog.btnCalculate.setEnabled(False)
            self.bridge._clear_native_flow(self.binding)
            directory = results_directory('CuencaPequena', create=True) / uuid4().hex[:12]
            task = FreeBasinTask(x, y, directory, self._finished)
            self.task = task
            task.progress_text.connect(
                lambda text, value: self._progress(task, text, value), Qt.QueuedConnection)
            self._status('Preparando MDT25…')
            if not QgsApplication.taskManager().addTask(task):
                raise RuntimeError('No se pudo iniciar el cálculo del MDT25.')
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self.task = None
            self._fail(str(error))
        return True

    def _progress(self, task, text, value):
        if self.task is task:
            self._status(f'{value:.0f} % · {text}')

    def _fail(self, text):
        self._status('Revisa el cierre')
        self.bridge._automatic_error(self.binding, text)

    def _finished(self, task, success):
        if self.task is not task:
            return
        self.task = None
        task.callback = None
        if not success or task.result is None:
            self._fail(task.error or 'Delineado cancelado.')
            return
        try:
            if self.bridge._study_point(self.binding)[:2] != (task.x, task.y):
                return
            terrain = SmallTerrain.from_result(task.x, task.y, task.result)
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._fail(str(error))
            return
        self._activate(terrain)
        self.binding.picked_point_request = (self.binding.generation, self.bridge._fields(self.dialog))
        self.bridge._queue_picked_point(self.binding)

    def _activate(self, terrain):
        self.dialog.basinCalc = None
        self.dialog._hidrocaumax_small_terrain = terrain
        self.check.setText('Cuenca pequeña · MDT25' if terrain.step == 25
                           else f'Cuenca libre · {terrain.step:g} m')
        area = f'{terrain.cells * terrain.step**2 / 1e6:.8f}'.rstrip('0').rstrip('.').replace('.', ',')
        self._status(f'D8 · {terrain.cells} celdas · {area} km²')

    def source_basin(self):
        """A new outlet or a replacement grid ends the link to the original analysis."""
        if self._source is not None:
            owner, analysis, terrain = self._source
            basin = owner()
            if (basin is not None and not sip.isdeleted(basin) and not basin._disposed
                    and basin.analysis is analysis
                    and not basin._resolution_pending and not basin._surface_pending
                    and not basin._delineation_cleared and basin._surface_valid
                    and terrain_for(self.dialog) is terrain and self.check.isChecked()):
                return basin

    def _watch_source(self, source):
        hydrology = getattr(source, 'basin_hydrology_widget', None)
        for owner, name, slot in (
                (hydrology, 'changed', self._source_inputs_changed),
                (source, 'torrentiality_changed', self._source_inputs_changed),
                (source, 'free_climate_changed', self._source_ccc_changed)):
            signal = getattr(owner, name, None) if isinstance(owner, QObject) else None
            if signal is not None:
                signal.connect(slot)
                self._source_connections.append((signal, slot))

    def _disconnect_source(self):
        self._source = None
        self._source_pending = self._source_climate_changed = False
        if not sip.isdeleted(self._source_timer):
            self._source_timer.stop()
        for signal, slot in self._source_connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._source_connections.clear()

    def _source_ccc_changed(self):
        self._source_climate_changed = True
        self._source_inputs_changed()

    def _source_inputs_changed(self, *_):
        self._source_pending = True
        self.resume_source_refresh()

    def resume_source_refresh(self):
        if self._source_pending and not (self.binding.calculating or self.binding.automatic_running
                                         or self.binding.period_editing or self.binding.recalculate_parameters):
            self._source_timer.start()

    def _refresh_source_inputs(self):
        source = self.source_basin()
        if (self.binding.calculating or self.binding.automatic_running or self.binding.period_editing
                or self.binding.recalculate_parameters):
            return
        self._source_pending = False
        climate, self._source_climate_changed = self._source_climate_changed, False
        if source is not None:
            self.bridge.sync_free_basin_inputs(self.binding, source, climate=climate)

    def use_delineation(self, terrain, *, period, po, source=None):
        """Start the native calculation on the already validated local pair."""
        if self.task is not None or self.dialog.basinCalc is not None:
            raise ValueError('El Método racional ya tiene un cálculo en curso.')
        with QSignalBlocker(self.check):
            self.check.setChecked(True)
        self.dialog.txtX.setText(repr(float(terrain.x)))
        self.dialog.txtY.setText(repr(float(terrain.y)))
        if self.bridge._study_point(self.binding)[:2] != (terrain.x, terrain.y):
            raise ValueError('El formulario no conserva el cierre elegido.')
        self._disconnect_source()
        self._activate(terrain)
        self._source = (ref(source), source.analysis, terrain) if source is not None else None
        self._show_terrain_controls(source is None)
        if period is not None and 2 <= period <= 500 and float(period).is_integer():
            self.dialog.comboReturnPeriod.setCurrentText(str(int(period)))
        self.binding.recalculation_timer.stop()
        self.binding.coordinates_edited = False
        # A live source transfers these inputs after CAUMAX establishes its
        # native references, so deselecting a layer can restore the defaults.
        if po is not None and not callable(getattr(source, 'rational_p0_input', None)):
            self.dialog.txtP0.setText(f'{po:.2f}')
            self.dialog.txtP0.hasBeenEdited = True
        if source is not None and not callable(getattr(source, 'rational_torrentiality_input', None)):
            factor = source._torrentiality_controller.rational_input()
            if factor is not None and factor[2] is not None:
                self.dialog.txtI1Id.setText(f'{factor[2]:.2f}')
                self.dialog.txtI1Id.hasBeenEdited = True
        result = self.bridge.calculate_restored_flow(self.dialog)
        if source is not None:
            self._watch_source(source)
        return result

    def restore(self, context):
        self.cancel()
        self._disconnect_source()
        self.dialog._hidrocaumax_small_terrain = None
        self._show_terrain_controls(True)
        with QSignalBlocker(self.check):
            self.check.setChecked(bool(context.get('small_basin')))
        if self.check.isChecked():
            terrain = SmallTerrain.from_context(context)
            if not all(Path(path).is_file() for path in terrain.paths):
                self._status(f'MDT de {terrain.step:g} m pendiente')
                return
            self._activate(terrain)
        else:
            self._status('')

    def dispose(self, destroying):
        self.cancel()
        self._disconnect_source()
        if destroying:
            return
        if self.check.isChecked():
            self.dialog.basinCalc = None
            self.dialog.btnCalculate.setEnabled(False)
        self.dialog.txtArea.textChanged.disconnect(self._area_changed)
        del self.dialog._hidrocaumax_small_controller
        self.dialog._hidrocaumax_small_terrain = None
        self.check.parentWidget().layout().removeItem(self.row)
        for widget in (self.check, self.status):
            widget.hide()
            widget.deleteLater()
        self.row.deleteLater()
