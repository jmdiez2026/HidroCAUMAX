"""Shared R-USLE calculation, crop, export and editing for both basin dialogs."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtWidgets import QDialog, QFileDialog
from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsTask

from .basin_factor_clip import toggle_factor_preview, track_factor_preview
from .basin_hydrology import basin_fingerprint
from .basin_erosivity import (R_UNITS, erosivity_mean, erosivity_result, normalise_snapshot,
                              source_path, unavailable_result)
from .storage_layout import results_directory


class ErosivityTask(QgsTask):
    def __init__(self, analysis, query, source, key, callback):
        super().__init__('HidroCAUMAX: erosividad R-USLE de la cuenca', QgsTask.CanCancel)
        self.analysis, self.query = analysis, query
        self.source, self.key, self.callback = source, key, callback
        self.result, self.error = None, ''

    def run(self):
        try:
            if not self.source:
                from .erosivity_source import ensure_source
                self.source = str(ensure_source(self.analysis, self.query,
                    cancelled=self.isCanceled, progress=lambda value: self.setProgress(value * .5)))
            self.result = erosivity_mean(self.analysis, self.source,
                cancelled=self.isCanceled, progress=lambda value: self.setProgress(50 + value * .5))
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)


class BasinErosivityController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog, self.widget = dialog, dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        from .erosivity_source import upgrade_legacy_erosivity_style
        for layer in self.project.mapLayers().values():
            upgrade_legacy_erosivity_style(layer)
        self._disposed = False
        self._basis = self._key = self._record = None
        self._paused_key = None
        self._status = ''
        self._clip_after_mean = False
        self._task = self._crop_task = self._edit_task = self._editor = None
        self._clip_path = self._clip_digest = self._clip_id = None
        self._preview_paths = ()
        self._edited_buffer = None
        self._generation = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._calculate)
        self.widget.soil_analysis_changed.connect(self.set_analysis)
        self.widget.r_clip_requested.connect(self.clip)
        self.widget.r_export_requested.connect(self.export)
        self.widget.r_edit_requested.connect(self.edit)
        self.project.layersAdded.connect(self.schedule)
        self.project.layersRemoved.connect(self.schedule)
        dialog.active_resolution_changed.connect(self.schedule)

    @property
    def busy(self):
        return any(item is not None for item in
                   (self._task, self._crop_task, self._edit_task, self._editor))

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
            # A layer notification is not consent to retry a cancelled R task.
            # A changed context passes the key guard; clip() explicitly retries.
            self._timer.start(0)

    def refresh(self):
        analysis, source, key = self._context()
        ready = bool(analysis is not None and key == self._key and self._record
                     and self._record.get('status') in ('ok', 'partial')
                     and Path(self._record['source_path']).is_file())
        retry = bool(analysis is not None and not self.busy and not ready)
        self.widget.set_r_clip_available((ready or retry) and not self.dialog._saving_project)
        clipping = self._crop_task is not None or self._edit_task is not None or self._editor is not None
        self.widget.set_r_clipping(clipping)
        self.widget.set_r_clip_export_available(
            bool(analysis is not None and self._clip_path and self._clip_path.is_file()))
        if analysis is None:
            self.widget.set_erosivity_result(None, status='Pendiente de la cuenca activa.')
        elif self._record is not None:
            self.widget.set_erosivity_result(self._record, status=self._status)
        elif self._status:
            self.widget.set_erosivity_result(None, status=self._status)
        self.schedule()

    def _refresh_dialog(self):
        if not self._disposed and not self.dialog._disposed:
            self.dialog._refresh_basin_hydrology_controls()

    def _calculate(self):
        analysis, source, key = self._context()
        if (analysis is None or self.dialog._saving_project or self._crop_task is not None
                or self._edit_task is not None or self._editor is not None
                or key == self._key or key == self._paused_key):
            return
        self._cancel_mean()
        self._drop_clip()
        self._key, self._record = key, None
        self._paused_key = None
        self._status = ''
        self.widget.set_erosivity_result(None, status='Calculando R-USLE en la cuenca…')
        task = ErosivityTask(analysis, self.dialog.query, source, key, self._calculated)
        self._task = task
        self._refresh_dialog()
        try:
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el cálculo de R-USLE.')
        except RuntimeError as error:
            self._task = None
            self._clip_after_mean = False
            self._commit(unavailable_result(analysis, source, str(error)))
            self._refresh_dialog()

    def _calculated(self, task, success):
        if self._disposed or task is not self._task:
            return
        self._task = None
        _, _, key = self._context()
        if task.key != key:
            self._clip_after_mean = False
            self.schedule()
            self._refresh_dialog()
            return
        if success:
            self._commit(task.result)
        else:
            self._commit(unavailable_result(self.dialog.analysis, task.source,
                task.error or 'Cálculo de R-USLE cancelado.'))
        clip_after_mean, self._clip_after_mean = self._clip_after_mean, False
        self._refresh_dialog()
        if clip_after_mean and self._record['status'] in ('ok', 'partial'):
            self.clip()

    def _commit(self, record):
        self._record = erosivity_result(record)
        self._status = ('' if self._record['status'] in ('ok', 'partial') else
                        ' '.join(self._record['notes']) + ' Pulsa Recortar capa R para reintentar.')
        self.widget.set_erosivity_result(self._record, status=self._status)
        self.dialog._map_data = {}
        self.dialog._restored = False
        self.dialog._cache_variant_state()

    def clip(self):
        from .po_clip import PoClipTask

        analysis, source, key = self._context()
        if toggle_factor_preview(self, 'r', key):
            return
        if (key != self._key or not self._record
                or self._record['status'] not in ('ok', 'partial')
                or not Path(self._record['source_path']).is_file()):
            self._key = self._paused_key = None
            self._clip_after_mean = True
            self._calculate()
            return
        try:
            destination = results_directory('Factor R_Recortes', create=True) / ('R_Cuenca_' + uuid4().hex + '.tif')
            self._generation += 1
            source = self._record['source_path']
            task = PoClipTask(self._generation, source, analysis.geometry_wkb,
                analysis.crs_wkt, destination, self._clipped, kind='r', restore_official_for=analysis,
                buffer_metres=self.dialog._clip_buffer_metres(),
                buffer_all_touched=self.dialog._clip_uses_improved_mdt())
            task.context_key = key
            self._crop_task = task
            self._refresh_dialog()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el recorte R.')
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
            self._notify(task.error or 'No se pudo recortar la capa R.', Qgis.Warning)
        else:
            try:
                self._adopt_clip(task.result, task.official_stats,
                                 self.dialog._clip_uses_improved_mdt())
                self._notify('Recorte de R-USLE visible en QGIS.')
            except (OSError, ValueError, RuntimeError) as error:
                discard_crop_output(task.result)
                self._notify(str(error), Qgis.Warning)
        self._refresh_dialog()

    def _adopt_clip(self, path, record, buffer_visible, *, register_generated=True, commit=True):
        from .po_clip import BUFFER_BAND_PROPERTY, clipped_raster_sha256, publish_clipped_raster

        analysis = self.dialog.analysis
        record = erosivity_result(record)
        normalise_snapshot(dict(version=1, basin_fingerprint=basin_fingerprint(analysis), result=record), analysis)
        previous_ids = () if register_generated else set(self.project.mapLayers())
        layer = publish_clipped_raster(path, 'r', project=self.project,
            register_generated=register_generated,
            view_geometry=(analysis.geometry_wkb, analysis.crs_wkt), show_buffer=buffer_visible,
            style_limits=(record['minimum'], record['maximum']))
        digest = clipped_raster_sha256(path)
        if record.get('edited_clip_path'):
            record['edited_clip_sha256'] = digest
        self._clip_path, self._clip_id, self._clip_digest = Path(path), layer.id(), digest
        self._status = ''
        self.widget.set_clip_buffer_available('r', bool(layer.customProperty(BUFFER_BAND_PROPERTY, 0)),
                                             visible=buffer_visible)
        if commit:
            self._commit(record)
        else:
            self._record = record
            self.widget.set_erosivity_result(record)
        track_factor_preview(self, layer, register_generated, previous_ids)

    def show_buffer(self, visible):
        from .po_clip import set_buffer_visible

        layer = self.project.mapLayer(self._clip_id) if self._clip_id else None
        if layer is not None:
            set_buffer_visible(layer, visible)
            self.dialog._map_data = {}
            self.dialog._restored = False

    def export(self):
        from .po_clip import clipped_raster_sha256
        from .basin_erosivity import export_erosivity_clip

        analysis, _, key = self._context()
        if (analysis is None or self.busy or not self._clip_path or key != self._key
                or not self._clip_path.is_file()):
            return
        try:
            suggested = results_directory('Factor R_Recortes', create=True) / 'Factor_R_Cuenca.tif'
            destination, _ = QFileDialog.getSaveFileName(self.dialog, 'Exportar capa R',
                                                        str(suggested), 'GeoTIFF (*.tif)')
            if not destination:
                return
            if not Path(destination).suffix:
                destination += '.tif'
            path = export_erosivity_clip(self._clip_path, destination,
                self.project.mapLayer(self._clip_id), expected_sha256=self._clip_digest)
            self._clip_path = Path(path)
            self._clip_digest = clipped_raster_sha256(path)
            if self._record.get('edited_clip_path'):
                self._record['edited_clip_path'] = str(self._clip_path.absolute())
                self._record['edited_clip_sha256'] = self._clip_digest
            self.dialog._cache_variant_state()
            self._notify('Capa R exportada: ' + str(path))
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
            source = self._record['source_path']
            grid = read_edit_grid(self._clip_path, source, 'r', self._basis[0],
                                  expected_sha256=self._clip_digest)
            mask = basin_cell_mask(grid, analysis.geometry_wkb, analysis.crs_wkt) if grid.buffered else None
            editor = CropEditorDialog(grid, 'R-USLE', self.dialog,
                canvas=self.dialog.iface.mapCanvas(), native_crs=QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt),
                basin_mask=mask, on_save=lambda current: self._save_edit(current, analysis, key),
                unit=self._record.get('source_units', R_UNITS), minimum=0.)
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
            self._notify('La cuenca o el recorte R han cambiado. Vuelve a abrir la edición.', Qgis.Warning)
            return
        keep_editor = self._editor is editor
        try:
            path = results_directory('Factor R_Recortes', create=True) / ('R_Editado_' + uuid4().hex + '.tif')
            task = CropEditTask(analysis, editor.model.grid, editor.model.edits, path, None,
                                self._edit_saved, keep_grid=keep_editor)
            task.context_key = key
            self._edit_task = task
            if keep_editor:
                editor.set_saving(True)
            self._refresh_dialog()
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo guardar la edición de R.')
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
                self._adopt_clip(task.path, task.result, self.widget.buffer_visible('r'))
                if editor is not None:
                    if task.saved_grid is not None:
                        from .crop_edit import _stamp
                        task.saved_grid.crop_stamp = _stamp(task.path)
                    editor.use_saved_grid(task.saved_grid)
                    task.saved_grid = None
                self._notify('R-USLE actualizado con la edición del recorte.')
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
                                 sha256=self._clip_digest, buffer_visible=self.widget.buffer_visible('r'))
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
        self._paused_key = None
        self._status = ''
        _, source, key = self._context()
        # A saved consultation is a historical calculation, including when
        # the currently configured original is elsewhere or unavailable.
        # Keep its result until the basin/source changes after restoration.
        self._key = key
        self.widget.set_erosivity_result(self._record)
        clip = state.get('clip')
        if clip:
            try:
                from .po_clip import inspect_clipped_raster, clipped_raster_sha256
                path = inspect_clipped_raster(clip['path'], 'r', clip['source_path'], fingerprint=self._basis[0])
                if clipped_raster_sha256(path) != clip['sha256']:
                    raise ValueError('El recorte R ha cambiado desde que se guardó la aplicación.')
                self._adopt_clip(path, self._record, clip['buffer_visible'],
                                 register_generated=False, commit=False)
            except (OSError, ValueError, RuntimeError) as error:
                self._status = str(error)
                self.widget.set_erosivity_result(self._record, status=self._status)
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
        self._clip_after_mean = False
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
            self._key = None
            self._paused_key = self._context()[2]
            self._status = 'Cálculo de R-USLE cancelado. Pulsa Recortar capa R para reintentar.'
            self.widget.set_erosivity_result(self._record, status=self._status)

    def _drop_clip(self):
        layer_id, self._clip_id = self._clip_id, None
        self._clip_path = self._clip_digest = None
        self._preview_paths = ()
        self._edited_buffer = None
        if layer_id and self.project.mapLayer(layer_id) is not None:
            self.project.removeMapLayer(layer_id)
        self.widget.set_r_clip_export_available(False)
        self.widget.set_clip_buffer_available('r', False, visible=False)

    def clear(self):
        self.cancel()
        self._drop_clip()
        self._basis = self._key = self._record = None
        self._paused_key = None
        self._status = ''
        self.widget.set_erosivity_result(None)
        self.widget.set_r_clip_available(False)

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
