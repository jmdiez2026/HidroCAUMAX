"""Summarize, clip and export HYSOGs for the active basin."""
from pathlib import Path
from uuid import uuid4
from weakref import WeakKeyDictionary, ref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QTimer, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsGeometry, QgsPalettedRasterRenderer, QgsProject,
                       QgsRasterLayer, QgsTask, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsRubberBand

from .basin_hydrology import basin_fingerprint
from .delineation_cleanup import register_overlay, remove_overlay
from .map_services import (HYSOGS_GROUPS, HYSOGS_ORIGINAL_URL,
                           soil_reference_layer, soil_reference_path)
from .soil_basin import HYSOGS_NO_DATA
from .storage_layout import results_directory
from .working_crops import retire_working_crop, track_working_crop
from .map_canvas import register_layer


SOIL_CROP_PROPERTY = 'HidroCAUMAX/soil_basin_clip'
_HYSOGS_TITLE = 'HYSOGs250m · Grupos hidrológicos'
_GROUP_LABELS = {**HYSOGS_GROUPS, HYSOGS_NO_DATA: 'Sin datos'}
_GROUP_CODES = {label: code for code, label in _GROUP_LABELS.items()}
_MAP_OWNERS = WeakKeyDictionary()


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
                    self.analysis, self.source, self.destination, summarize=True, four_groups=True,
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
        # A failed task may have rejected an already existing destination.
        # clip_soil_categories returns its summary only after writing a new file.
        if self.destination is None or self.summary is None:
            return
        from .generated_cleanup import _family

        for path in _family(self.destination):
            try:
                path.unlink()
            except OSError:
                pass


class SoilMapTask(QgsTask):
    def __init__(self, analysis, key, callback, *, code=None, point=None):
        super().__init__('Localizar grupo HYSOGs en la cuenca', QgsTask.CanCancel)
        self.analysis, self.key, self.callback = analysis, key, callback
        self.code, self.point = code, point
        self.selection, self.error = None, ''

    def run(self):
        from .soil_basin import hysogs_map_selection

        try:
            self.selection = hysogs_map_selection(
                self.analysis, self.key[1], code=self.code, point=self.point, four_groups=True, cancelled=self.isCanceled)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class SoilBasinController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.project = QgsProject.instance()
        self._fingerprint = self._summary_key = None
        self.project_source = None
        self.summary = None
        self._task = self._summary_task = None
        self._clip_id = self._clip_key = self._clip_path = None
        self._summary_timer = QTimer(self.widget)
        self._summary_timer.setSingleShot(True)
        self._summary_timer.timeout.connect(self._start_summary)
        self.widget.soil_groups_clip_requested.connect(self._toggle_clip)
        self.widget.soil_groups_export_requested.connect(self.export)
        self.widget.soil_analysis_changed.connect(self.set_analysis)
        self.project.layersAdded.connect(self._schedule_summary)
        self.project.layersRemoved.connect(self._schedule_summary)
        self._selection_task = self._map_basin = self._map_crs = self._press = None
        self._highlight = self._highlight_geometry = None
        self._group_comparison = None
        self._syncing_map = False
        self.widget.soil_group_selected.connect(self._group_selected)
        canvas = dialog.iface.mapCanvas()
        self._canvas = canvas if isinstance(canvas, QgsMapCanvas) else None
        self._viewport = self._canvas.viewport() if self._canvas is not None else None
        dialog.installEventFilter(self)
        if self._viewport is not None:
            self._viewport.installEventFilter(self)
            self._canvas.destinationCrsChanged.connect(self._render_highlight)

    def restrict_map_selection(self, comparison):
        self._group_comparison = comparison
        comparison.table.installEventFilter(self)
        comparison.checks['hysogs'].toggled.connect(self._hysogs_toggled)

    def _hysogs_toggled(self, checked):
        if not checked:
            self._clear_map_selection()

    def _map_selection_visible(self):
        comparison = self._group_comparison
        return (not self.dialog._disposed and self.dialog.isVisible() and
                (comparison is None or
                 (comparison.checks['hysogs'].isChecked() and comparison.table.isVisible())))

    def set_analysis(self, analysis):
        fingerprint = basin_fingerprint(analysis) if analysis is not None else None
        if fingerprint != self._fingerprint:
            self.cancel()
            self._clear_map_selection()
            self._map_basin = self._map_crs = None
            self._fingerprint = fingerprint
            self.project_source = None
            self._summary_key = None
            self.summary = None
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
        return dialog.analysis, self.project_source or soil_reference_path(self.project, 'groups')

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
        self._clear_map_selection()
        self._map_basin = self._map_crs = self._summary_key = None
        self.summary = None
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

    def _toggle_clip(self):
        layer = self.project.mapLayer(self._clip_id) if self._clip_id else None
        if layer is None:
            self.start()
            return
        path = self._clip_path
        if (layer.customProperty(SOIL_CROP_PROPERTY) != 'groups'
                or Path(layer.source().split('|', 1)[0]) != path):
            self._notify('La capa HYSOGs ha cambiado de origen. Se conserva en QGIS.', Qgis.Warning)
            return
        if layer.isValid() and layer.dataProvider().isEditable():
            self._notify('Finaliza la edición de HYSOGs antes de retirar el recorte.', Qgis.Warning)
            return
        self._clear_map_selection()
        self._remove_clip()
        retire_working_crop(self.dialog, path, self.project)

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
            from .hydrologic_groups import COLORS
            palette = tuple((code, QColor(COLORS[group]).getRgb(), group)
                            for code, group in enumerate('ABCD', 1))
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
            if not getattr(task, 'preserve_generated_files', False):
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
        self.show_summary(task.analysis, task.key, task.summary)

    def show_summary(self, analysis, key, result):
        self.summary = result
        rows = [(HYSOGS_GROUPS[item.code], item.area_m2 / 1e6, item.percent) for item in result.classes]
        remaining = max(0., result.basin_area_m2 - result.valid_area_m2)
        if remaining > result.basin_area_m2 * 1e-6:
            rows.append(('Sin datos', remaining / 1e6, 100. * remaining / result.basin_area_m2))
        if key != self._summary_key:
            self._map_basin = QgsGeometry()
            self._map_basin.fromWkb(bytes(analysis.geometry_wkb))
            self._map_crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
        self._summary_key = key
        self.widget.set_soil_groups_status('')
        self.widget.set_soil_groups_summary(rows)

    def _map_owner(self):
        owner = _MAP_OWNERS.get(self._canvas)
        return owner() if owner is not None else None

    def _take_map_focus(self):
        if self._canvas is None or sip.isdeleted(self._canvas):
            return
        previous = self._map_owner()
        if previous is not self:
            _MAP_OWNERS[self._canvas] = ref(self)
            if previous is not None and not sip.isdeleted(previous):
                previous._clear_map_selection()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.dialog:
            if kind == QEvent.WindowActivate:
                self._take_map_focus()
            elif kind == QEvent.Hide:
                self._clear_map_selection()
        elif self._group_comparison is not None and watched is self._group_comparison.table:
            if kind == QEvent.Hide:
                self._clear_map_selection()
        elif (watched is self._viewport and self._map_selection_visible() and self._map_basin is not None
              and kind in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                           QEvent.MouseButtonDblClick, QEvent.MouseMove)):
            owner = self._map_owner()
            if owner is None or sip.isdeleted(owner) or not owner._map_selection_visible():
                self._take_map_focus()
                owner = self
            if owner is self:
                tool = self._canvas.mapTool()
                if ((tool is not None and not isinstance(tool, QgsMapToolPan))
                        or kind == QEvent.MouseButtonDblClick):
                    self._press = None
                elif kind == QEvent.MouseButtonPress:
                    self._press = (event.pos() if event.button() == Qt.LeftButton
                                   and event.modifiers() == Qt.NoModifier else None)
                elif kind == QEvent.MouseMove and self._press is not None:
                    if (event.pos() - self._press).manhattanLength() > 4:
                        self._press = None
                elif kind == QEvent.MouseButtonRelease:
                    press, self._press = self._press, None
                    if (press is not None and event.button() == Qt.LeftButton
                            and event.modifiers() == Qt.NoModifier
                            and (event.pos() - press).manhattanLength() <= 4):
                        self._select_on_map(event.pos())
        return super().eventFilter(watched, event)

    def _select_on_map(self, pos):
        if self.dialog._vector_map_link.has_map_target():
            return
        try:
            canvas_crs = self._canvas.mapSettings().destinationCrs()
            operation = QgsCoordinateTransform(canvas_crs, self._map_crs, self.project)
            point = operation.transform(self._canvas.getCoordinateTransform().toMapCoordinates(pos.x(), pos.y()))
            if not self._map_basin.intersects(QgsGeometry.fromPointXY(point)):
                return
        except (RuntimeError, ValueError, QgsCsException):
            return
        self._start_map_selection(point=(point.x(), point.y()))

    def _group_selected(self, group):
        if self._syncing_map:
            return
        self._cancel_map_task()
        self._highlight_geometry = None
        self._render_highlight()
        if group in _GROUP_CODES and self._map_selection_visible():
            self.dialog._vector_map_link.prefer_soil()
            self._take_map_focus()
            self._start_map_selection(code=_GROUP_CODES[group])

    def _start_map_selection(self, **selection):
        if self._canvas is None or not self._map_selection_visible():
            return
        analysis, source = self._active_context()
        if analysis is None or source is None:
            return
        key = (basin_fingerprint(analysis), source)
        if key != self._summary_key:
            return
        self._cancel_map_task()
        task = SoilMapTask(analysis, key, self._finish_map_selection, **selection)
        self._selection_task = task
        try:
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo localizar el grupo HYSOGs.')
        except RuntimeError as error:
            self._selection_task = None
            self._notify(str(error), Qgis.Warning)

    def _finish_map_selection(self, task, success):
        if task is not self._selection_task:
            return
        self._selection_task = None
        if not self._is_current(task) or not self._map_selection_visible():
            return
        if not success:
            if task.error and not task.isCanceled():
                self._notify(task.error, Qgis.Warning)
            return
        if task.selection is None:
            return
        if task.point is not None:
            self._syncing_map = True
            try:
                if self.widget.select_soil_group(_GROUP_LABELS[task.selection.code]) is False:
                    return
            finally:
                self._syncing_map = False
        geometry = QgsGeometry()
        geometry.fromWkb(task.selection.geometry_wkb)
        self._highlight_geometry = None if geometry.isEmpty() else geometry
        self._render_highlight()

    def _render_highlight(self):
        remove_overlay(self._highlight)
        self._highlight = None
        if (self._highlight_geometry is None or self._canvas is None
                or sip.isdeleted(self._canvas) or not self._map_selection_visible()):
            return
        try:
            self._highlight = band = register_overlay(
                self._canvas, QgsRubberBand(self._canvas, QgsWkbTypes.PolygonGeometry))
            if self._group_comparison is None:
                band.setStrokeColor(QColor('#a35502'))
                band.setFillColor(QColor(255, 195, 21, 100))
            else:
                band.setStrokeColor(QColor('#007c80'))
                band.setFillColor(QColor(Qt.transparent))
            band.setWidth(2)
            band.setToGeometry(self._highlight_geometry, self._map_crs)
        except (RuntimeError, ValueError, QgsCsException):
            remove_overlay(self._highlight)
            self._highlight = None

    def _cancel_map_task(self):
        task, self._selection_task = self._selection_task, None
        if task is not None:
            task.cancel()

    def _clear_map_selection(self):
        self._press = None
        self._cancel_map_task()
        self._highlight_geometry = None
        self._render_highlight()
        self._syncing_map = True
        try:
            self.widget.select_soil_group(None)
        finally:
            self._syncing_map = False

    def _show_clip(self, task):
        from .generated_cleanup import register_dataset

        radius = getattr(task.analysis, 'study_radius_m', None)
        suffix = f'Círculo de {radius:g} m' if radius else 'Recorte cuenca'
        title = 'HidroCAUMAX · ' + _HYSOGS_TITLE + ' · ' + suffix
        layer = QgsRasterLayer(str(task.destination), title, 'gdal')
        if not layer.isValid():
            del layer
            raise ValueError('QGIS no puede abrir el recorte HYSOGs.')
        colors = [QgsPalettedRasterRenderer.Class(code, QColor(*rgba), label)
                  for code, rgba, label in task.palette]
        renderer = QgsPalettedRasterRenderer(layer.dataProvider(), 1, colors)
        renderer.setOpacity(task.opacity)
        layer.setRenderer(renderer)
        layer.setAttribution('Ross et al. (2018), HYSOGs250m, ORNL DAAC')
        layer.setAttributionUrl(HYSOGS_ORIGINAL_URL)
        layer.setCustomProperty(SOIL_CROP_PROPERTY, 'groups')
        manual_key = SOIL_CROP_PROPERTY + '/manual'
        if radius:
            layer.setCustomProperty(manual_key, True)
        previous = [item.id() for item in self.project.mapLayers().values()
                    if item.customProperty(SOIL_CROP_PROPERTY) == 'groups'
                    and bool(item.customProperty(manual_key, False)) == bool(radius)]
        register_layer(self.project, layer, False)
        try:
            if radius:
                node = self.project.layerTreeRoot().insertLayer(0, layer)
            else:
                from .po_layer_group import insert
                node = insert(self.project, layer)
            if node is None:
                raise RuntimeError('No se pudo añadir el recorte HYSOGs al panel de capas.')
            node.setExpanded(False)
            register_dataset(task.destination, project=self.project)
            track_working_crop(self.dialog, task.destination, layer, self.project)
        except (OSError, RuntimeError, ValueError):
            self.project.removeMapLayer(layer.id())
            raise
        self._clip_id, self._clip_key, self._clip_path = layer.id(), task.key, task.destination
        # A manual reference circle must not retire another dialog's basin crop.
        self.project.removeMapLayers(previous)
        self.widget.soil_transparency.bind("crop", self.project, layer)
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
            suggested = folder / 'Grupos Hidrológicos HYSOGs.tif'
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
        self._clip_path = None
        if layer_id and self.project.mapLayer(layer_id) is not None:
            self.project.removeMapLayer(layer_id)
        self.widget.set_soil_groups_export_available(False)

    def _cancel_summary(self):
        task, self._summary_task = self._summary_task, None
        if task is not None:
            task.cancel()

    def cancel(self, *, preserve_generated_files=False):
        self._summary_timer.stop()
        self._cancel_summary()
        task, self._task = self._task, None
        if task is not None:
            if preserve_generated_files:
                task.preserve_generated_files = True
            task.cancel()
            self.widget.set_soil_clipping(False)

    def clear(self):
        self.set_analysis(None)

    def dispose(self, *, preserve_generated_files=False):
        self.cancel(preserve_generated_files=preserve_generated_files)
        self._clear_map_selection()
        if self._group_comparison is not None:
            self._group_comparison.table.removeEventFilter(self)
            self._group_comparison.checks['hysogs'].toggled.disconnect(self._hysogs_toggled)
            self._group_comparison = None
        self.dialog.removeEventFilter(self)
        if self._canvas is not None and not sip.isdeleted(self._canvas):
            self._canvas.destinationCrsChanged.disconnect(self._render_highlight)
            if self._map_owner() is self:
                _MAP_OWNERS.pop(self._canvas, None)
        if self._viewport is not None and not sip.isdeleted(self._viewport):
            self._viewport.removeEventFilter(self)
        self._canvas = self._viewport = self._map_basin = self._map_crs = None
        self.project.layersAdded.disconnect(self._schedule_summary)
        self.project.layersRemoved.disconnect(self._schedule_summary)

    def _notify(self, text, level):
        self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=10)

