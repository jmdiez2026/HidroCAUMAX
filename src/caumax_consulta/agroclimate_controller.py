"""Coordinate the SNCZI climate table, GeoTIFFs and map actions."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import partial
import os
from pathlib import Path
from uuid import uuid4
from zlib import crc32

from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    Qgis, QgsApplication, QgsColorRampShader, QgsCoordinateReferenceSystem, QgsGradientColorRamp, QgsGradientStop,
    QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer, QgsRasterShader,
    QgsSingleBandPseudoColorRenderer, QgsTask,
)

from .agroclimate import climate_bounds, clip_agroclimate_source, read_climate_edit_grid, save_agroclimate_edit
from .agroclimate_info import DESCRIPTIONS
from .agroclimate_source import AGROCLIMATE_BY_KEY, AGROCLIMATE_VARIABLES, get_source
from .agroclimate_widget import AgroclimateRow, AgroclimateWidget
from .basin_hydrology import basin_fingerprint
from .delineation_cleanup import CLIMATE_OWNER
from .generated_cleanup import register_dataset
from .layer_order import retire_other_result_groups
from .po_clip import export_clipped_raster
from .storage_layout import results_directory
from .working_crops import retire_working_crop, track_working_crop
from .map_canvas import register_layer


_GROUP_TITLE = 'HidroCAUMAX · Agroclimatología · Recortes de cuenca'
_BUFFER_METRES = 500
_PALETTES = {
    'blue': ('#edf6fb', '#7bb7d5', '#164f83'),
    'warm': ('#fff1c8', '#e9894d', '#a33525'),
    'green': ('#f2edc2', '#8eb578', '#245940'),
    'purple': ('#f2ebf6', '#ab87bd', '#532e73'),
    'contrast': ('#2764a1', '#fff6db', '#ab2f32'),
}
_WARM = frozenset(('temperature_min', 'temperature_mean', 'temperature_max', 'warm_period',
                   'dry_period', 'r_factor'))
_GREEN = frozenset(('turc_rainfed', 'turc_irrigated', 'aridity'))


def _export_directory():
    if os.name == 'nt':
        return Path('C:/HidroCAUMAX/Agroclimatologia_Recortes')
    return results_directory('Agroclimatologia_Recortes')


def _new_export_path(directory, variable, suffix):
    stem = f'{Path(variable.filename).stem}_{suffix}'
    candidate = directory / (stem + '.tif')
    sequence = 2
    while candidate.exists() or candidate.with_suffix('.qml').exists():
        candidate = directory / f'{stem}_{sequence}.tif'
        sequence += 1
    return candidate


def _palette_for(key, palette):
    if palette != 'auto':
        return _PALETTES[palette]
    return _PALETTES['warm' if key in _WARM else 'green' if key in _GREEN else 'blue']


def _style(layer, key, crop, palette):
    provider = layer.dataProvider()
    colors = _palette_for(key, palette)
    if crop.categories:
        entries = []
        categories = crop.categories
        if crop.kind == 'interval':
            categories = sorted(categories, key=lambda item: (
                float('-inf') if item.lower is None else item.lower,
                float('inf') if item.upper is None else item.upper))
            gradient = QgsGradientColorRamp(QColor(colors[0]), QColor(colors[-1]), False,
                                             [QgsGradientStop(.5, QColor(colors[1]))])
        for index, category in enumerate(categories):
            stable = crc32(category.label.encode('utf-8'))
            if crop.kind == 'interval':
                portion = index / (len(categories) - 1) if len(categories) > 1 else .5
                color = gradient.color(portion)
            elif palette == 'auto':
                color = QColor.fromHsv(stable % 360, 145, 215)
            else:
                start = QColor(colors[0])
                color = QColor.fromHsv((max(0, start.hsvHue()) + stable % 90 - 45) % 360,
                                       (125, 185, 225)[stable % 3], (210, 170)[stable % 2])
            entries.append(QgsPalettedRasterRenderer.Class(int(category.code), color, category.label))
        renderer = QgsPalettedRasterRenderer(provider, 1, entries)
    else:
        low, high = crop.statistics.minimum, crop.statistics.maximum
        top = high if high > low else low + max(.001, abs(low) * 1e-6)
        gradient = QgsColorRampShader(low, top)
        gradient.setColorRampType(QgsColorRampShader.Interpolated)
        unit = crop.statistics.unit
        values = (low, (low + high) / 2, high) if high > low else (low,)
        swatches = colors if len(values) == 3 else (colors[1],)
        gradient.setColorRampItemList([QgsColorRampShader.ColorRampItem(
            value, QColor(color), f'{value:.2f} {unit}'.rstrip().replace('.', ','))
            for value, color in zip(values, swatches)])
        shader = QgsRasterShader(low, top)
        shader.setRasterShaderFunction(gradient)
        renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
        renderer.setClassificationMin(low)
        renderer.setClassificationMax(top)
    renderer.setOpacity(.84)
    layer.setRenderer(renderer)
    layer.triggerRepaint()


class _AnalysisTask(QgsTask):
    item_ready = pyqtSignal(str, object, str)

    def __init__(self, analysis, keys, callback):
        super().__init__('Recortar las variables agroclimáticas', QgsTask.CanCancel)
        self.geometry = bytes(analysis.geometry_wkb)
        self.crs_wkt = str(analysis.crs_wkt)
        self.keys = tuple(keys)
        self.callback = callback
        self.error = ''

    def _clip(self, key, bounds, folder):
        variable = AGROCLIMATE_BY_KEY[key]
        if self.isCanceled():
            raise InterruptedError('Cálculo agroclimático cancelado.')
        source = get_source(key, bounds, cancelled=self.isCanceled)
        return clip_agroclimate_source(source, self.geometry, self.crs_wkt, folder / f'{key}.tif',
            unit=variable.unit, kind=variable.kind, buffer_destination=folder / f'{key}_buffer.tif',
            buffer_metres=_BUFFER_METRES, cancelled=self.isCanceled)

    def run(self):
        try:
            bounds = climate_bounds(self.geometry, self.crs_wkt, buffer_metres=_BUFFER_METRES)
            folder = results_directory('Agroclimatologia_Trabajo', uuid4().hex, create=True)
            with ThreadPoolExecutor(max_workers=3) as executor:
                requests = {executor.submit(self._clip, key, bounds, folder): key for key in self.keys}
                for future in as_completed(requests):
                    if self.isCanceled():
                        for waiting in requests:
                            waiting.cancel()
                        break
                    try:
                        result, error = future.result(), ''
                    except Exception as failure:
                        # The other independently available variables remain usable.
                        result, error = None, str(failure)
                    self.item_ready.emit(requests[future], result, error)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class _EditTask(QgsTask):
    def __init__(self, analysis, crop, grid, edits, callback):
        super().__init__('Guardar la copia editada del ráster agroclimático', QgsTask.CanCancel)
        self.geometry = bytes(analysis.geometry_wkb)
        self.crs_wkt = str(analysis.crs_wkt)
        self.crop, self.grid, self.edits, self.callback = crop, grid, edits, callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            folder = results_directory('Agroclimatologia_Trabajo', uuid4().hex, create=True)
            self.result = save_agroclimate_edit(self.crop, self.grid, self.edits, self.geometry,
                self.crs_wkt, folder / 'edicion.tif', buffer_destination=folder / 'edicion_buffer.tif',
                cancelled=self.isCanceled)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class AgroclimateController(QObject):
    def __init__(self, dialog, *, study_radius_m=None, show_interpretation=False):
        super().__init__(dialog)
        self.dialog = dialog
        self._study_radius_m = study_radius_m
        parameters = [(variable.key, variable.title, variable.unit) for variable in AGROCLIMATE_VARIABLES]
        self.widget = AgroclimateWidget(parameters, dialog, descriptions=DESCRIPTIONS,
                                        show_interpretation=show_interpretation)
        self.project = QgsProject.instance()
        self.analysis = self._key = self._task = self._edit = self._editor = None
        self._active_once = False
        self._editor_key = None
        self._results, self._errors, self._layer_ids, self._palettes = {}, {}, {}, {}
        self._visible_keys = set()
        self._edited_keys = set()
        self._retired_keys = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(lambda: self._start())
        self.widget.clip_requested.connect(self._toggle_clips)
        self.widget.export_requested.connect(self.export)
        self.widget.ramp_requested.connect(self.ramp)
        self.widget.buffer_changed.connect(self._buffer_changed)
        self.widget.edit_requested.connect(self.edit)
        if study_radius_m is None:
            dialog.basin_hydrology_widget.soil_analysis_changed.connect(self.set_analysis)
            self._idle_status = 'La tabla se calcula con la divisoria activa.'
        else:
            self._idle_status = ''
        self.widget.set_status(self._idle_status)

    def enter(self):
        self._active_once = True
        if self.analysis is not None and not (self._task or self._results or self._errors):
            self._timer.start(0)

    def set_analysis(self, analysis):
        key = None if analysis is None else basin_fingerprint(analysis)
        if analysis is not None and self._study_radius_m is None:
            key = (key, analysis.cell_width, analysis.cell_height)
        if key == self._key:
            return
        self._cancel()
        self._retire_layers()
        self.analysis, self._key = analysis, key
        self._results.clear()
        self._errors.clear()
        self._edited_keys.clear()
        self._retired_keys.clear()
        self.widget.set_rows({})
        self.widget.set_busy(False)
        self.widget.set_status(self._idle_status)
        if analysis is not None and self._active_once:
            self._timer.start(0)

    def _start(self, keys=None):
        if self.analysis is None or self._task is not None:
            return
        keys = keys or tuple(AGROCLIMATE_BY_KEY)
        task = _AnalysisTask(self.analysis, keys, self._finish)
        self._task = task
        task.item_ready.connect(partial(self._received, task))
        self.widget.set_busy(True, 'Consultando el servicio agroclimático del MAPA…')
        if QgsApplication.taskManager().addTask(task) == 0:
            self._finish(task, False)

    def _received(self, task, key, crop, error):
        if task is not self._task:
            return
        if error:
            self._errors[key] = error
        else:
            self._errors.pop(key, None)
            # Only the analysis task produces disposable working TIFFs. Never
            # register exports, edited grids or an existing file on reopening.
            try:
                for path in (crop.path, crop.buffer_path):
                    if path is not None:
                        register_dataset(path, project=self.project)
                        track_working_crop(self.dialog, path, None, self.project)
            except (OSError, ValueError, RuntimeError) as failure:
                self._notify(f'No se pudo registrar el recorte agroclimático: {failure}')
            self._results[key] = crop
            self._retired_keys.discard(key)
            if key in self._visible_keys and crop.statistics.pixel_count:
                self._safe_show(key)
        self._refresh()

    def _finish(self, task, success):
        if task is not self._task:
            return
        self._task = None
        self.widget.set_busy(False)
        self._refresh()
        if not success:
            self.widget.set_status(task.error or 'No se pudo completar el cálculo agroclimático.')

    def _refresh(self):
        rows = {key: AgroclimateRow(status='Fuente no disponible', detail=error)
                for key, error in self._errors.items()}
        for key, crop in self._results.items():
            stats = crop.statistics
            if not stats.pixel_count:
                rows[key] = AgroclimateRow(cells=0, status='Sin cobertura', unit=stats.unit)
                continue
            if stats.mean is not None:
                value = stats.mean
                if crop.kind == 'interval':
                    status = 'Media estimada (intervalos)'
                else:
                    status = 'Media de muestras' if key == 'r_factor' else 'Media de zonas'
            else:
                value = stats.dominant_label
                status = f'Clase dominante · {stats.dominant_percent:.1f} %'.replace('.', ',')
            zone = 'de la cuenca' if self._study_radius_m is None else 'del círculo'
            details = [f'Cobertura {zone}: {stats.coverage_percent:.1f} %'.replace('.', ',')]
            details.append(crop.source_path)
            if crop.kind == 'interval' and (stats.mean_lower is not None or stats.mean_upper is not None):
                for label, bound in (('Inferior', stats.mean_lower), ('Superior', stats.mean_upper)):
                    if bound is not None:
                        details.append(f'Límite {label.lower()} de la media: {bound:.2f} {stats.unit}'.replace('.', ','))
            if key in self._edited_keys:
                status += ' · editado'
            if key in self._errors:
                details.append(self._errors[key])
            rows[key] = AgroclimateRow(value=value, cells=stats.pixel_count, status=status,
                ready=key not in self._retired_keys, editable=True, unit=stats.unit, detail='\n'.join(details),
                dominant_percent=stats.dominant_percent if stats.mean is None else None,
                estimated=crop.kind == 'interval' and stats.mean is not None)
        self.widget.set_rows(rows)
        if self._task is None:
            count = len(self._results)
            self.widget.set_status(f'{count} de {len(AGROCLIMATE_VARIABLES)} variables consultadas. '
                                   'Se cuentan las celdas válidas del ráster agroclimático.')

    def _toggle_clips(self, keys):
        if self._editor_key in keys:
            self.widget.set_status('Cierra el editor del ráster antes de retirar su recorte.')
            return
        show, remove = [], []
        for key in keys:
            layer = self.project.mapLayer(self._layer_ids.get(key, ''))
            if layer is None:
                show.append(key)
                continue
            crop = self._results[key]
            if (layer.customProperty(CLIMATE_OWNER) != key or
                    Path(layer.source().split('|', 1)[0]) not in (crop.path, crop.buffer_path)):
                self.widget.set_status('La capa ha cambiado de origen. Se conserva en QGIS.')
                return
            if layer.isEditable() or layer.dataProvider().isEditable():
                self.widget.set_status('Finaliza la edición del ráster antes de retirar el recorte.')
                return
            remove.append(key)
        for key in remove:
            self._visible_keys.discard(key)
            self.project.removeMapLayer(self._layer_ids.pop(key))
            if key not in self._edited_keys:
                # Preserve the statistics row, but request fresh files next
                # time even if a saved project still references the old pair.
                self._retired_keys.add(key)
                crop = self._results[key]
                for path in (crop.path, crop.buffer_path):
                    if path is not None:
                        retire_working_crop(self.dialog, path, self.project)
        if remove:
            self._remove_empty_group()
        if remove or show:
            self._refresh()
        if remove and not show:
            self.widget.set_status('Recortes retirados de QGIS. Se conservan las estadísticas y las ediciones.')
        self.show_clips(show)

    def show_clips(self, keys):
        self._visible_keys.update(keys)
        pending = []
        for key in keys:
            if key not in self._results or key in self._retired_keys:
                pending.append(key)
            elif self._results[key].statistics.pixel_count:
                self._safe_show(key)
        if pending:
            self._start(pending)

    def _safe_show(self, key):
        try:
            self._show_raster(key)
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def _group(self):
        root = self.project.layerTreeRoot()
        for group in root.findGroups(recursive=False):
            if group.customProperty(CLIMATE_OWNER) == str(id(self)):
                return group
        title = (_GROUP_TITLE if self._study_radius_m is None else
                 f'HidroCAUMAX · Agroclimatología · Círculo de radio {self._study_radius_m:g} m')
        group = root.insertGroup(0, title)
        group.setCustomProperty(CLIMATE_OWNER, str(id(self)))
        group.setExpanded(False)
        return group

    def _show_raster(self, key):
        crop = self._results[key]
        checked = self.widget.buffer_check.isChecked()
        path = (crop.buffer_path if checked else None) or crop.path
        previous = self.project.mapLayer(self._layer_ids.get(key, ''))
        if previous is not None and previous.source() == str(path):
            self.project.layerTreeRoot().findLayer(previous.id()).setItemVisibilityChecked(True)
            return
        variable = AGROCLIMATE_BY_KEY[key]
        layer = QgsRasterLayer(str(path), f'Clima · {variable.title}', 'gdal')
        if not layer.isValid():
            raise ValueError(f'QGIS no pudo abrir el recorte de {variable.title}.')
        _style(layer, key, crop, self._palettes.get(key, 'auto'))
        layer.setCustomProperty(CLIMATE_OWNER, key)
        layer.setAttribution('Ministerio de Agricultura, Pesca y Alimentación · SIGA')
        layer.setAttributionUrl('https://www.mapa.gob.es/es/cartografia-y-sig/ide/directorio_datos_servicios/agricultura/')
        register_layer(self.project, layer, False)
        group = self._group()
        group.addLayer(layer).setExpanded(False)
        self._layer_ids[key] = layer.id()
        if previous is not None:
            self.project.removeMapLayer(previous.id())
        if self._study_radius_m is None:
            retire_other_result_groups(self.project, group, CLIMATE_OWNER)

    def _retire_layers(self):
        self.project.removeMapLayers(list(self._layer_ids.values()))
        self._layer_ids.clear()
        self._remove_empty_group()

    def _remove_empty_group(self):
        for group in self.project.layerTreeRoot().findGroups(recursive=False):
            if group.customProperty(CLIMATE_OWNER) == str(id(self)) and not group.children():
                group.parent().removeChildNode(group)

    def _buffer_changed(self, _checked):
        for key in (self._visible_keys & self._results.keys()) - self._retired_keys:
            if self._results[key].statistics.pixel_count:
                self._safe_show(key)

    def ramp(self, key, palette):
        if key not in self._results:
            return
        self._palettes[key] = palette
        self.widget.set_palette(key, palette)
        layer = self.project.mapLayer(self._layer_ids.get(key, ''))
        if layer is not None:
            _style(layer, key, self._results[key], palette)
        else:
            self.show_clips((key,))

    def export(self, keys):
        if self.analysis is None:
            return
        directory = _export_directory()
        if self._study_radius_m is None:
            x, y = self.analysis.cell_width, self.analysis.cell_height
            suffix = f'MDT{x:g}m' if x == y else f'MDT{x:g}x{y:g}m'
        else:
            suffix = f'Circulo_R{self._study_radius_m:g}m'
        errors, written = [], []
        try:
            directory.mkdir(parents=True, exist_ok=True)
            for key in keys:
                crop = self._results.get(key)
                if crop is None or key in self._retired_keys or not crop.statistics.pixel_count:
                    continue
                item = AGROCLIMATE_BY_KEY[key]
                target = _new_export_path(directory, item, suffix)
                try:
                    export_clipped_raster(crop.path, target, label=item.title)
                    layer = QgsRasterLayer(str(target), item.title, 'gdal')
                    if layer.isValid():
                        _style(layer, key, crop, self._palettes.get(key, 'auto'))
                        layer.saveNamedStyle(str(target.with_suffix('.qml')))
                    written.append(target)
                except (OSError, RuntimeError, ValueError) as error:
                    errors.append(f'{item.title}: {error}')
        except OSError as error:
            errors.append(str(error))
        if errors:
            self._notify('\n'.join(errors))
        if written:
            self._notify(f'{len(written)} recortes guardados en {directory}.', Qgis.Success)

    def edit(self, key):
        from .crop_editor_dialog import CropEditorDialog

        if self._editor is not None:
            self._editor.raise_()
            self._editor.activateWindow()
            return
        crop = self._results.get(key)
        if crop is None:
            return
        try:
            grid = read_climate_edit_grid(crop)
            crs = QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt)
            choices = {category.code: category.label for category in crop.categories}
            self.show_clips((key,))
            editor = CropEditorDialog(grid, AGROCLIMATE_BY_KEY[key].title, self.dialog,
                canvas=self.dialog.iface.mapCanvas() if self.dialog.iface is not None else None,
                native_crs=crs,
                on_save=partial(self._save_edit, key), unit=crop.statistics.unit,
                minimum=None if key.startswith('temperature_') else 0, categories=choices)
            self._editor = editor
            self._editor_key = key
            editor.finished.connect(partial(self._editor_closed, editor))
            editor.show()
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def _save_edit(self, key, editor):
        if self._editor is not editor or self._edit is not None or self.analysis is None:
            return
        crop = self._results[key]
        task = _EditTask(self.analysis, crop, editor.model.grid, dict(editor.model.edits),
                         partial(self._finish_edit, key, editor))
        self._edit = task
        editor.set_saving(True)
        if QgsApplication.taskManager().addTask(task) == 0:
            self._finish_edit(key, editor, task, False)

    def _finish_edit(self, key, editor, task, success):
        if self._edit is not task or self._editor is not editor:
            return
        self._edit = None
        if success:
            try:
                grid = read_climate_edit_grid(task.result)
                self._results[key] = task.result
                self._edited_keys.add(key)
                self._safe_show(key)
                self._refresh()
                editor.use_saved_grid(grid)
                return
            except (OSError, RuntimeError, ValueError) as error:
                task.error = str(error)
        editor.save_failed()
        self._notify(task.error or 'No se pudo guardar la edición agroclimática.')

    def _editor_closed(self, editor, _result):
        if self._editor is editor:
            self._editor = None
            self._editor_key = None
            if self._edit is not None:
                self._edit.callback = None
                self._edit.cancel()
                self._edit = None
        editor.deleteLater()

    def _cancel(self):
        self._timer.stop()
        task, self._task = self._task, None
        if task is not None:
            task.callback = None
            task.cancel()
        if self._editor is not None:
            self._editor.reject()

    def clear(self):
        self._visible_keys.clear()
        self.set_analysis(None)

    def dispose(self):
        self._cancel()
        if self.widget.interpretation is not None:
            self.widget.interpretation.stop()

    def _notify(self, text, level=Qgis.Warning):
        if hasattr(self.dialog.iface, 'messageBar'):
            self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=10)
