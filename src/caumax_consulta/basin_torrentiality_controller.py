"""Shared I1/Id calculation, crop, export and editing for both basin dialogs."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtWidgets import QDialog, QFileDialog
from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsTask

from .basin_factor_clip import toggle_factor_preview, track_factor_preview
from .basin_hydrology import basin_fingerprint
from .basin_torrentiality import normalise_snapshot, ratio_result, source_path, torrentiality_mean
from .storage_layout import results_directory


class TorrentialityTask(QgsTask):
    def __init__(self, analysis, source, key, callback):
        super().__init__('HidroCAUMAX: torrencialidad I1/Id de la cuenca', QgsTask.CanCancel)
        self.analysis, self.source, self.key, self.callback = analysis, source, key, callback
        self.result, self.error = None, ''

    def run(self):
        try:
            self.result = torrentiality_mean(self.analysis, self.source,
                cancelled=self.isCanceled, progress=self.setProgress)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)


class BasinTorrentialityController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog, self.widget = dialog, dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self._disposed = False
        self._basis = self._key = self._record = None
        self._task = self._crop_task = self._edit_task = self._editor = None
        self._clip_path = self._clip_digest = self._clip_id = None
        self._preview_paths = ()
        self._edited_buffer = None
        self._generation = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._calculate)
        self.widget.soil_analysis_changed.connect(self.set_analysis)
        self.widget.k_clip_requested.connect(self.clip)
        self.widget.k_export_requested.connect(self.export)
        self.widget.k_edit_requested.connect(self.edit)
        self.project.layersAdded.connect(self.schedule)
        self.project.layersRemoved.connect(self.schedule)
        dialog.active_resolution_changed.connect(self.schedule)

    @property
    def busy(self):
        return any(item is not None for item in
                   (self._task, self._crop_task, self._edit_task, self._editor))

    @property
    def storm_pending(self):
        """The native K must be confirmed for this basin before making a storm."""
        if self._disposed:
            return False
        if self._task is not None or self._edit_task is not None:
            return True
        if self._basis is None:
            return False
        _, _, key = self._context()
        return self._record is None or self._key != key

    @staticmethod
    def _basin_key(analysis):
        if analysis is None:
            return None
        return (basin_fingerprint(analysis), float(analysis.cell_width), float(analysis.cell_height))

    def _context(self):
        dialog = self.dialog
        if (self._disposed or dialog._disposed or dialog.analysis is None
                or not dialog._surface_valid or dialog._surface_pending
                or dialog._resolution_pending or dialog._delineation_cleared):
            return None, '', None
        analysis = dialog.analysis
        source = source_path(dialog.query, self.project)
        try:
            stat = Path(source).stat() if source else None
            stamp = (stat.st_size, stat.st_mtime_ns) if stat else None
        except OSError:
            stamp = None
        return analysis, source, (*self._basin_key(analysis), source, stamp)

    def set_analysis(self, analysis):
        basis = self._basin_key(analysis)
        if basis != self._basis:
            self.clear()
            self._basis = basis
        self.schedule()

    def schedule(self, *_):
        if not self._disposed and not self.dialog._disposed and self._basis is not None:
            self._timer.start(0)

    def refresh(self):
        analysis, source, _ = self._context()
        ready = bool(analysis is not None and self._record
                     and (source or self._clip_id or self._record.get('edited_clip_path'))
                     and self._record.get('status') in ('ok', 'partial'))
        self.widget.set_k_clip_available(ready and not self.dialog._saving_project)
        clipping = self._crop_task is not None or self._edit_task is not None or self._editor is not None
        self.widget.set_k_clipping(clipping)
        self.widget.set_k_clip_export_available(
            bool(analysis is not None and self._clip_path and self._clip_path.is_file()))
        if analysis is None:
            self.widget.set_torrentiality_result(None, status='Pendiente de la cuenca activa.')
        elif self._record is not None:
            self.widget.set_torrentiality_result(self._record)
        self.schedule()

    def _refresh_dialog(self):
        if not self._disposed and not self.dialog._disposed:
            self.dialog._refresh_basin_hydrology_controls()

    def _calculate(self):
        analysis, source, key = self._context()
        if (analysis is None or self.dialog._saving_project or self._crop_task is not None
                or self._edit_task is not None or self._editor is not None or key == self._key):
            return
        self._cancel_mean()
        self._drop_clip()
        self._key, self._record = key, None
        if not source:
            from .basin_hydrology import _result
            record = _result('', analysis.area_m2)
            record['notes'] = ['No se encuentra la capa I1Id del grupo CAPAS_CAUMAX.']
            self._commit(record)
            self._refresh_dialog()
            return
        self.widget.set_torrentiality_result(None, status='Calculando I1/Id en la cuenca…')
        task = TorrentialityTask(analysis, source, key, self._calculated)
        self._task = task
        self._refresh_dialog()
        try:
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el cálculo de I1/Id.')
        except RuntimeError as error:
            self._task = None
            self.widget.set_torrentiality_result(None, status=str(error))
            self._refresh_dialog()

    def _calculated(self, task, success):
        if self._disposed or task is not self._task:
            return
        self._task = None
        _, _, key = self._context()
        if task.key != key:
            self.schedule()
            self._refresh_dialog()
            return
        if success:
            self._commit(task.result)
        else:
            self.widget.set_torrentiality_result(None,
                status=task.error or 'Cálculo de I1/Id cancelado.')
        self._refresh_dialog()

    def _commit(self, record):
        self._record = ratio_result(record)
        self.widget.set_torrentiality_result(self._record)
        self.dialog._map_data = {}
        self.dialog._restored = False
        self.dialog._cache_variant_state()
        self.dialog.torrentiality_changed.emit()

    def rational_input(self):
        analysis, _, key = self._context()
        if (analysis is None or key != self._key or self._task is not None
                or self._crop_task is not None or self._edit_task is not None
                or self._record is None):
            return None
        return self._basis[0], self._record['source_path'], self._record['mean']

    def clip(self):
        from .po_clip import PoClipTask

        analysis, source, key = self._context()
        if toggle_factor_preview(self, 'k', key):
            return
        if not source or not self._record or self._record['status'] not in ('ok', 'partial'):
            return
        try:
            destination = results_directory('KRecortes', create=True) / ('K_Cuenca_' + uuid4().hex + '.tif')
            self._generation += 1
            task = PoClipTask(self._generation, source, analysis.geometry_wkb,
                analysis.crs_wkt, destination, self._clipped, kind='k', restore_official_for=analysis,
                buffer_metres=self.dialog._clip_buffer_metres(),
                buffer_all_touched=self.dialog._clip_uses_improved_mdt())
            task.context_key = key
            self._crop_task = task
            self._refresh_dialog()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el recorte K.')
        except (OSError, ValueError, RuntimeError) as error:
            self._crop_task = None
            self._refresh_dialog()
            self._notify(str(error), Qgis.Warning)

    def _clipped(self, task, success):
        from .po_clip import discard_crop_output

        analysis, _, key = self._context()
        if self._disposed or task is not self._crop_task:
            if not getattr(task, 'preserve_generated_files', False):
                discard_crop_output(task.result)
            return
        self._crop_task = None
        if analysis is None or key != task.context_key or task.generation != self._generation:
            discard_crop_output(task.result)
            self._refresh_dialog()
            return
        if not success:
            discard_crop_output(task.result)
            self._notify(task.error or 'No se pudo recortar la capa K.', Qgis.Warning)
        else:
            try:
                self._adopt_clip(task.result, task.official_stats,
                                 self.dialog._clip_uses_improved_mdt())
                self._notify('Recorte de K (I1/Id) visible en QGIS.')
            except (OSError, ValueError, RuntimeError) as error:
                discard_crop_output(task.result)
                self._notify(str(error), Qgis.Warning)
        self._refresh_dialog()

    def _adopt_clip(self, path, record, buffer_visible, *, register_generated=True, commit=True):
        from .po_clip import BUFFER_BAND_PROPERTY, clipped_raster_sha256, publish_clipped_raster

        analysis = self.dialog.analysis
        record = ratio_result(record)
        normalise_snapshot(dict(version=1, basin_fingerprint=basin_fingerprint(analysis), result=record), analysis)
        previous_ids = () if register_generated else set(self.project.mapLayers())
        layer = publish_clipped_raster(path, 'k', project=self.project,
            register_generated=register_generated,
            view_geometry=(analysis.geometry_wkb, analysis.crs_wkt), show_buffer=buffer_visible)
        digest = clipped_raster_sha256(path)
        if record.get('edited_clip_path'):
            record['edited_clip_sha256'] = digest
        self._clip_path, self._clip_id, self._clip_digest = Path(path), layer.id(), digest
        self.widget.set_clip_buffer_available('k', bool(layer.customProperty(BUFFER_BAND_PROPERTY, 0)),
                                             visible=buffer_visible)
        if commit:
            self._commit(record)
        else:
            self._record = record
            self.widget.set_torrentiality_result(record)
        track_factor_preview(self, layer, register_generated, previous_ids)

    def show_buffer(self, visible):
        from .po_clip import set_buffer_visible

        layer = self.project.mapLayer(self._clip_id) if self._clip_id else None
        if layer is not None:
            set_buffer_visible(layer, visible)
            self.dialog._map_data = {}
            self.dialog._restored = False

    def export(self):
        from .po_clip import clipped_raster_sha256, export_clipped_raster, raster_renderer_xml

        analysis, _, key = self._context()
        if (analysis is None or self.busy or not self._clip_path or key != self._key
                or not self._clip_path.is_file()):
            return
        try:
            suggested = results_directory('KRecortes', create=True) / 'K_I1Id_Cuenca.tif'
            destination, _ = QFileDialog.getSaveFileName(self.dialog, 'Exportar capa K',
                                                        str(suggested), 'GeoTIFF (*.tif)')
            if not destination:
                return
            if not Path(destination).suffix:
                destination += '.tif'
            path = export_clipped_raster(self._clip_path, destination, label='K (I1/Id)',
                expected_sha256=self._clip_digest,
                renderer_xml=raster_renderer_xml(self.project.mapLayer(self._clip_id)))
            self._clip_path = Path(path)
            self._clip_digest = clipped_raster_sha256(path)
            if self._record.get('edited_clip_path'):
                self._record['edited_clip_path'] = str(self._clip_path.absolute())
                self._record['edited_clip_sha256'] = self._clip_digest
            self.dialog._cache_variant_state()
            self._notify('Capa K exportada: ' + str(path))
        except (OSError, ValueError, RuntimeError) as error:
            self._notify(str(error), Qgis.Warning)

    def edit(self):
        from .crop_buffer_view import basin_cell_mask
        from .crop_edit import read_edit_grid
        from .crop_editor_dialog import CropEditorDialog

        analysis, source, key = self._context()
        if analysis is None or self.busy or not self._clip_path or key != self._key:
            return
        try:
            grid = read_edit_grid(self._clip_path, source, 'k', self._basis[0],
                                  expected_sha256=self._clip_digest)
            mask = basin_cell_mask(grid, analysis.geometry_wkb, analysis.crs_wkt) if grid.buffered else None
            editor = CropEditorDialog(grid, 'K (I1/Id)', self.dialog,
                canvas=self.dialog.iface.mapCanvas(), native_crs=QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt),
                basin_mask=mask, on_save=lambda current: self._save_edit(current, analysis, key),
                unit='I1/Id', minimum=1e-12)
            editor.setAttribute(Qt.WA_DeleteOnClose)
            editor.finished.connect(lambda result: self._editor_closed(editor, result, analysis, key))
            self._editor = editor
            self._refresh_dialog()
            editor.show()
        except (OSError, ValueError, RuntimeError) as error:
            self._notify(str(error), Qgis.Warning)

    def _editor_closed(self, editor, result, analysis, key):
        if self._editor is not editor:
            return
        self._editor = None
        if self._disposed:
            return
        if result == QDialog.Accepted and editor.model.edits:
            self._save_edit(editor, analysis, key)
        elif self._edit_task is not None:
            self._edit_task.cancel()
            self._edit_task = None
        self._refresh_dialog()

    def _save_edit(self, editor, analysis, key):
        from .crop_edit import CropEditTask

        if self._disposed or self._edit_task is not None or not editor.model.edits:
            return
        current, _, current_key = self._context()
        if current is not analysis or key != current_key or self._clip_path != editor.model.grid.path:
            editor.save_failed()
            self._notify('La cuenca o el recorte K han cambiado. Vuelve a abrir la edición.', Qgis.Warning)
            return
        keep_editor = self._editor is editor
        try:
            path = results_directory('KRecortes', create=True) / ('K_Editado_' + uuid4().hex + '.tif')
            task = CropEditTask(analysis, editor.model.grid, editor.model.edits, path, None,
                                self._edit_saved, keep_grid=keep_editor)
            task.context_key = key
            self._edit_task = task
            if keep_editor:
                editor.set_saving(True)
            self._refresh_dialog()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo guardar la edición de K.')
        except (OSError, ValueError, RuntimeError) as error:
            self._edit_task = None
            if keep_editor:
                editor.save_failed()
            self._refresh_dialog()
            self._notify(str(error), Qgis.Warning)

    def _edit_saved(self, task, success):
        _, _, key = self._context()
        if (self._disposed or task is not self._edit_task or key != task.context_key
                or self._clip_path != task.grid.path):
            if task is self._edit_task:
                self._edit_task = None
                if self._editor is not None and not self._disposed:
                    self._editor.save_failed()
                self._refresh_dialog()
            if not getattr(task, 'preserve_generated_files', False):
                task.discard_result()
            return
        self._edit_task = None
        editor = self._editor
        if success:
            try:
                self._adopt_clip(task.path, task.result, self.widget.buffer_visible('k'))
                if editor is not None:
                    if task.saved_grid is not None:
                        from .crop_edit import _stamp
                        task.saved_grid.crop_stamp = _stamp(task.path)
                    editor.use_saved_grid(task.saved_grid)
                    task.saved_grid = None
                self._notify('K (I1/Id) actualizado con la edición del recorte.')
            except (OSError, ValueError, RuntimeError) as error:
                task.discard_result()
                if editor is not None:
                    editor.save_failed()
                self._notify(str(error), Qgis.Warning)
        else:
            task.discard_result()
            if editor is not None:
                editor.save_failed()
            if task.error:
                self._notify(task.error, Qgis.Warning)
        self._refresh_dialog()

    def snapshot(self):
        if self._basis is None or self._record is None:
            return None
        state = dict(version=1, basin_fingerprint=self._basis[0], result=deepcopy(self._record))
        if self._clip_path and self._clip_digest:
            state['clip'] = dict(path=str(self._clip_path.absolute()), source_path=self._record['source_path'],
                                 sha256=self._clip_digest, buffer_visible=self.widget.buffer_visible('k'))
        return state

    def restore(self, state):
        if state is None:
            self.schedule()
            return
        analysis = self.dialog.analysis
        state = normalise_snapshot(state, analysis)
        self.cancel()
        self._drop_clip()
        self._basis = self._basin_key(analysis)
        self._record = state['result']
        _, source, key = self._context()
        # A saved consultation is a historical calculation, including when
        # the currently configured original is elsewhere or unavailable.
        # Keep its result until the basin/source changes after restoration.
        self._key = key
        self.widget.set_torrentiality_result(self._record)
        clip = state.get('clip')
        if clip:
            try:
                from .po_clip import inspect_clipped_raster, clipped_raster_sha256
                path = inspect_clipped_raster(clip['path'], 'k', clip['source_path'], fingerprint=self._basis[0])
                if clipped_raster_sha256(path) != clip['sha256']:
                    raise ValueError('El recorte K ha cambiado desde que se guardó la aplicación.')
                self._adopt_clip(path, self._record, clip['buffer_visible'],
                                 register_generated=False, commit=False)
            except (OSError, ValueError, RuntimeError) as error:
                self.widget.set_torrentiality_result(self._record, status=str(error))
        self.refresh()

    def _notify(self, text, level=Qgis.Info):
        self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=8)

    def _cancel_mean(self):
        task, self._task = self._task, None
        if task is not None:
            task.cancel()

    def cancel(self):
        self._timer.stop()
        was_calculating = self._task is not None
        self._cancel_mean()
        self._generation += 1
        for name in ('_crop_task', '_edit_task'):
            task = getattr(self, name)
            setattr(self, name, None)
            if task is not None:
                task.cancel()
        editor, self._editor = self._editor, None
        if editor is not None:
            editor.reject()
        if was_calculating and not self._disposed:
            self.widget.set_torrentiality_result(self._record, status='Cálculo de I1/Id cancelado.')

    def _drop_clip(self):
        layer_id, self._clip_id = self._clip_id, None
        self._clip_path = self._clip_digest = None
        self._preview_paths = ()
        self._edited_buffer = None
        if layer_id and self.project.mapLayer(layer_id) is not None:
            self.project.removeMapLayer(layer_id)
        self.widget.set_k_clip_export_available(False)
        self.widget.set_clip_buffer_available('k', False, visible=False)

    def clear(self):
        self.cancel()
        self._drop_clip()
        self._basis = self._key = self._record = None
        self.widget.set_torrentiality_result(None)
        self.widget.set_k_clip_available(False)

    def dispose(self, preserve_generated_files=False):
        for task in (self._crop_task, self._edit_task):
            if task is not None:
                task.preserve_generated_files = bool(preserve_generated_files)
        self._disposed = True
        self.cancel()
        for signal in (self.project.layersAdded, self.project.layersRemoved):
            try:
                signal.disconnect(self.schedule)
            except (TypeError, RuntimeError):
                pass
