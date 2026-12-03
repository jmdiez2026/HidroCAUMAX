"""Summarize, clip and export HYSOGs for the active basin."""
from pathlib import Path
from uuid import uuid4

from qgis.PyQt.QtCore import QTimer
from qgis.core import Qgis, QgsApplication, QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer, QgsTask
from qgis.PyQt.QtWidgets import QFileDialog

from .basin_hydrology import basin_fingerprint
from .map_services import (HYSOGS_GROUPS, HYSOGS_ORIGINAL_URL, hysogs_style_classes,
                           soil_reference_layer, soil_reference_path)
from .storage_layout import results_directory


SOIL_CROP_PROPERTY = 'HidroCAUMAX/soil_basin_clip'
_HYSOGS_TITLE = 'HYSOGs250m · Grupos hidrológicos'


class SoilClipTask(QgsTask):
    def __init__(self, analysis, source, callback, *, destination=None, palette=(), opacity=0.62):
        operation = 'Recortar' if destination is not None else 'Consultar'
        super().__init__(f'{operation} {_HYSOGS_TITLE}', QgsTask.CanCancel)
        self.analysis, self.source, self.callback = analysis, source, callback
        self.destination, self.palette, self.opacity = destination, palette, opacity
        self.fingerprint = basin_fingerprint(analysis)
        self.summary, self.error = None, ''

    @property
    def key(self):
        return self.fingerprint, self.source

    def run(self):
        from .soil_basin import clip_soil_categories, summarize_hysogs

        try:
            if self.destination is None:
                self.summary = summarize_hysogs(self.analysis, self.source, cancelled=self.isCanceled)
            else:
                self.summary = clip_soil_categories(
                    self.analysis, self.source, self.destination, summarize=True,
                    palette={code: rgba for code, rgba, _ in self.palette}, cancelled=self.isCanceled)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)

    def discard(self):
        if self.destination is None:
            return
        from .generated_cleanup import _family

        for path in _family(self.destination):
            try:
                path.unlink()
            except OSError:
                pass


class SoilBasinController:
    def __init__(self, dialog):
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self._fingerprint = self._summary_key = None
        self._task = self._summary_task = None
        self._clip_id = self._clip_key = None
        self._summary_timer = QTimer(self.widget)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.timeout.connect(self._start_summary)
        self.widget.soil_groups_clip_requested.connect(self.start)
        self.widget.soil_groups_export_requested.connect(self.export)
        self.widget.soil_analysis_changed.connect(self.set_analysis)
        self.project.layersAdded.connect(self._schedule_summary)
        self.project.layersRemoved.connect(self._schedule_summary)

    def set_analysis(self, analysis):
        fingerprint = basin_fingerprint(analysis) if analysis is not None else None
        if fingerprint != self._fingerprint:
            self.cancel()
            self._fingerprint = fingerprint
            self._summary_key = None
            self._remove_clip()
            self.widget.set_soil_groups_summary(())
        self.widget.set_soil_clip_available(analysis is not None)
        self._schedule_summary()

    def _schedule_summary(self, *_):
        if self._fingerprint is not None and not self.dialog._disposed:
            self._summary_timer.start(0)

    def _active_context(self):
        dialog = self.dialog
        if (dialog._disposed or dialog.analysis is None or not dialog._surface_valid
                or dialog._surface_pending or dialog._resolution_pending):
            return None, None
        return dialog.analysis, soil_reference_path(self.project, 'groups')

    def _start_summary(self):
        if self._task is not None:
            return
        analysis, source = self._active_context()
        if analysis is None:
            return
        key = (basin_fingerprint(analysis), source)
        if self._clip_key is not None and (self._clip_key != key or self.project.mapLayer(self._clip_id) is None):
            self._remove_clip()
        if key == self._summary_key or (self._summary_task is not None and self._summary_task.key == key):
            return
        self._cancel_summary()
        self.widget.set_soil_groups_summary(())
        if source is None:
            self.widget.set_soil_groups_status('Cobertura HYSOGs250m no disponible.')
            return
        task = SoilClipTask(analysis, source, self._finish_summary)
        self._summary_task = task
        self.widget.set_soil_groups_status('Calculando la superficie de los grupos HYSOGs…')
        try:
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar la consulta HYSOGs.')
        except RuntimeError as error:
            self._summary_task = None
            self.widget.set_soil_groups_status(str(error))

    def _finish_summary(self, task, success):
        if task is not self._summary_task:
            return
        self._summary_task = None
        if not self._is_current(task):
            return
        if success:
            self._show_summary(task)
        elif not task.isCanceled():
            self.widget.set_soil_groups_status(task.error or 'No se pudo consultar la cobertura HYSOGs.')

    def start(self):
        analysis, source = self._active_context()
        if analysis is None or self._task is not None:
            return
        if source is None:
            self._notify('No se encuentra la cobertura HYSOGs250m.', Qgis.Warning)
            return
        self._summary_timer.stop()
        self._cancel_summary()
        try:
            folder = results_directory('SuelosRecortes', create=True)
            reference = soil_reference_layer(self.project, 'groups')
            palette = tuple((int(item.value), item.color.getRgb(), item.label)
                            for item in hysogs_style_classes(reference) if item.value in HYSOGS_GROUPS)
            opacity = reference.renderer().opacity() if reference is not None else 0.62
            task = SoilClipTask(analysis, source, self.finish, destination=folder / f'HYSOGs_{uuid4().hex}.tif',
                                palette=palette, opacity=opacity)
            self._task = task
            self.widget.set_soil_clipping(True)
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el recorte HYSOGs.')
        except (OSError, RuntimeError, ValueError) as error:
            self._task = None
            self.widget.set_soil_clipping(False)
            self._notify(str(error), Qgis.Warning)
            self._schedule_summary()

    def _is_current(self, task):
        analysis, source = self._active_context()
        return analysis is not None and (basin_fingerprint(analysis), source) == task.key

    def finish(self, task, success):
        if task is not self._task:
            task.discard()
            return
        self._task = None
        self.widget.set_soil_clipping(False)
        if not self._is_current(task):
            task.discard()
            self._schedule_summary()
            return
        if not success:
            task.discard()
            if not task.isCanceled():
                self._notify(task.error or 'No se pudo completar el recorte HYSOGs.', Qgis.Warning)
            self._schedule_summary()
            return
        try:
            self._show_clip(task)
        except (OSError, RuntimeError, ValueError) as error:
            task.discard()
            self._notify(str(error), Qgis.Warning)
            self._schedule_summary()

    def _show_summary(self, task):
        result = task.summary
        rows = [(HYSOGS_GROUPS[item.code], item.area_m2 / 1e6, item.percent) for item in result.classes]
        remaining = max(0., result.basin_area_m2 - result.valid_area_m2)
        if remaining > result.basin_area_m2 * 1e-6:
            rows.append(('Sin datos', remaining / 1e6, 100. * remaining / result.basin_area_m2))
        self._summary_key = task.key
        self.widget.set_soil_groups_status('')
        self.widget.set_soil_groups_summary(rows)

    def _show_clip(self, task):
        from .generated_cleanup import register_dataset

        title = 'HidroCAUMAX · ' + _HYSOGS_TITLE + ' · Recorte cuenca'
        layer = QgsRasterLayer(str(task.destination), title, 'gdal')
        if not layer.isValid():
            del layer
            raise ValueError('QGIS no puede abrir el recorte HYSOGs.')
        labels = {code: label for code, _, label in task.palette}
        colors = [QgsPalettedRasterRenderer.Class(item.value, item.color,
                    labels.get(item.value, HYSOGS_GROUPS[item.value]))
                  for item in hysogs_style_classes(layer) if item.value in HYSOGS_GROUPS]
        renderer = QgsPalettedRasterRenderer(layer.dataProvider(), 1, colors)
        renderer.setOpacity(task.opacity)
        layer.setRenderer(renderer)
        layer.setAttribution('Ross et al. (2018), HYSOGs250m, ORNL DAAC')
        layer.setAttributionUrl(HYSOGS_ORIGINAL_URL)
        layer.setCustomProperty(SOIL_CROP_PROPERTY, 'groups')
        previous = [item.id() for item in self.project.mapLayers().values()
                    if item.customProperty(SOIL_CROP_PROPERTY) == 'groups']
        self.project.addMapLayer(layer, False)
        try:
            node = self.project.layerTreeRoot().insertLayer(0, layer)
            if node is None:
                raise RuntimeError('No se pudo añadir el recorte HYSOGs al panel de capas.')
            node.setExpanded(True)
            register_dataset(task.destination, project=self.project)
        except (OSError, RuntimeError, ValueError):
            self.project.removeMapLayer(layer.id())
            raise
        self._clip_id, self._clip_key = layer.id(), task.key
        self.project.removeMapLayers(previous)
        self.widget.set_soil_groups_export_available(True)
        self._show_summary(task)
        self._notify('Recorte HYSOGs visible en QGIS.', Qgis.Success)

    def export(self):
        from .po_clip import clipped_raster_sha256, export_clipped_raster

        analysis, source = self._active_context()
        layer = self.project.mapLayer(self._clip_id) if self._clip_id else None
        if analysis is None or layer is None or (basin_fingerprint(analysis), source) != self._clip_key:
            self.widget.set_soil_groups_export_available(False)
            self._notify('Genera primero el recorte HYSOGs de la cuenca activa.', Qgis.Warning)
            return
        try:
            folder = results_directory('ExportacionesSuelos', create=True)
            suggested = folder / 'HYSOGs_Recorte_Cuenca.tif'
            target, _ = QFileDialog.getSaveFileName(
                self.dialog, 'Exportar HYSOGs', str(suggested), 'GeoTIFF (*.tif *.tiff)')
            if not target:
                return
            target = Path(target)
            if not target.suffix:
                target = target.with_suffix('.tif')
            path = Path(layer.source())
            exported = export_clipped_raster(path, target, label='HYSOGs', expected_sha256=clipped_raster_sha256(path))
            self._notify('HYSOGs exportado: ' + str(exported), Qgis.Success)
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error), Qgis.Warning)

    def _remove_clip(self):
        layer_id, self._clip_id, self._clip_key = self._clip_id, None, None
        if layer_id and self.project.mapLayer(layer_id) is not None:
            self.project.removeMapLayer(layer_id)
        self.widget.set_soil_groups_export_available(False)

    def _cancel_summary(self):
        task, self._summary_task = self._summary_task, None
        if task is not None:
            task.cancel()

    def cancel(self):
        self._summary_timer.stop()
        self._cancel_summary()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            self.widget.set_soil_clipping(False)

    def clear(self):
        self.set_analysis(None)

    def dispose(self):
        self.cancel()
        self.project.layersAdded.disconnect(self._schedule_summary)
        self.project.layersRemoved.disconnect(self._schedule_summary)

    def _notify(self, text, level):
        self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=10)
