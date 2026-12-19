"""Keep the CLC2000 table and QGIS vector layers tied to the active basin."""

from dataclasses import replace
from pathlib import Path
from uuid import uuid4

from qgis.PyQt.QtCore import QByteArray, QObject, QSignalBlocker, QStandardPaths, QTimer, QVariant, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsEditorWidgetSetup, QgsFeature, QgsField, QgsFillSymbol, QgsGeometry, QgsProject, QgsRendererCategory,
    QgsSettings, QgsTask, QgsVectorFileWriter, QgsVectorLayer,
)

from .basin_hydrology import basin_fingerprint
from .clc2000_source import CLC_ATTRIBUTION, CLC_DATASET_URL, CLC_LEGEND
from .delineation_cleanup import CLC_OWNER
from .generated_cleanup import register_dataset
from .storage_layout import results_directory
from .working_crops import remove_vector_crop, track_working_crop


CLC_BUFFER_METRES = 500
_FILTERS = 'Shapefile (*.shp);;GeoPackage (*.gpkg)'
_TITLE = 'HidroCAUMAX · Usos del suelo CLC2000 · Recorte cuenca'
_CODE, _USE = 'CODIGO_CLC', 'USO_SUELO'
_LOCAL_SOURCE_SETTING = 'HidroCAUMAX/clc2000/local_source'
_CNIG_ARCHIVE = 'CLC2000_GPKG.ZIP'


def _find_cnig_archive():
    folders = [results_directory('CLC2000')]
    downloads = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    if downloads:
        folders.append(Path(downloads))
    for folder in folders:
        path = folder / _CNIG_ARCHIVE
        if path.is_file():
            return str(path)
    return None


def _render(layer, classes, palette, *, buffer=False):
    categories = []
    for code, name in sorted(classes.items()):
        color = QColor(CLC_LEGEND.get(code, ('', '#9a9a9a'))[1])
        if palette == 'contraste':
            color = color.darker(150)
        elif palette == 'suave':
            color = color.lighter(145)
        symbol = QgsFillSymbol.createSimple({
            'color': color.name(), 'outline_color': color.darker(175).name(),
            'outline_width': '0.14', 'joinstyle': 'round',
        })
        categories.append(QgsRendererCategory(code, symbol, f'{code} · {name}'))
    layer.setRenderer(QgsCategorizedSymbolRenderer(_CODE, categories))
    layer.setOpacity(0.35 if buffer else 0.63)
    layer.triggerRepaint()


def _write_layer(layer, path):
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = 'ESRI Shapefile' if path.suffix.lower() == '.shp' else 'GPKG'
    options.fileEncoding = 'UTF-8'
    if options.driverName == 'GPKG':
        options.layerName = 'CLC2000'
    outcome = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(path), QgsProject.instance().transformContext(), options)
    if outcome[0] != QgsVectorFileWriter.NoError:
        raise ValueError(f'No se pudo guardar la capa CLC2000. {outcome[1]}')


def _prepare_layer(features, crs_wkt, name):
    layer = QgsVectorLayer('MultiPolygon', name, 'memory')
    layer.setCrs(QgsCoordinateReferenceSystem.fromWkt(crs_wkt))
    provider = layer.dataProvider()
    provider.addAttributes([QgsField(_CODE, QVariant.String, len=3),
                            QgsField(_USE, QVariant.String, len=180)])
    national = any(item.national_code for item in features)
    if national:
        provider.addAttributes([QgsField('CLC_NAC', QVariant.String, len=5)])
    inferred = any(item.inferred_code for item in features)
    if inferred:
        provider.addAttributes([QgsField('SNCZI_EST', QVariant.String, len=5)])
    layer.updateFields()
    records = []
    for item in features:
        geom = QgsGeometry()
        geom.fromWkb(QByteArray(item.geometry_wkb))
        if geom.isEmpty():
            continue
        geom.convertToMultiType()
        feature = QgsFeature(layer.fields())
        feature.setAttributes([item.code, item.name] + ([item.national_code] if national else [])
                              + ([item.inferred_code] if inferred else []))
        feature.setGeometry(geom)
        records.append(feature)
    if not provider.addFeatures(records)[0]:
        raise ValueError('QGIS no pudo preparar los polígonos CLC2000.')
    layer.updateExtents()
    return layer


class _ClipTask(QgsTask):
    def __init__(self, analysis, source_path, callback):
        super().__init__('Recortar usos del suelo CLC2000', QgsTask.CanCancel)
        self.geometry = bytes(analysis.geometry_wkb)
        self.crs_wkt = str(analysis.crs_wkt)
        self.source_path = source_path
        self.cnig_archive = False
        self.callback = callback
        self.result = None
        self.error = ''

    def run(self):
        from .clc2000 import clip_basin

        try:
            self.result = clip_basin(self.geometry, self.crs_wkt, buffer_m=CLC_BUFFER_METRES,
                                    source_path=self.source_path, cancelled=self.isCanceled,
                                    refine=True, cnig_archive=self.cnig_archive)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class Clc2000Controller(QObject):
    crop_changed = pyqtSignal()

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget.clc2000_widget
        self.project = QgsProject.instance()
        self.analysis = self.key = self.result = self._task = None
        self._source_path = QgsSettings().value(_LOCAL_SOURCE_SETTING, '', type=str) or None
        self._source_selected = False
        self._layers, self._paths = {}, {}
        self._show_on_map = False
        self._map_link = dialog._vector_map_link.register(
            self.widget.table, self._basin_layer, lambda feature: str(feature[_CODE]), None)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._calculate)
        dialog.basin_hydrology_widget.soil_analysis_changed.connect(self.set_analysis)
        self.widget.clip_requested.connect(self._toggle_clip)
        self.widget.export_requested.connect(self.export)
        self.widget.edit_requested.connect(self.edit)
        self.widget.buffer_changed.connect(self._toggle_buffer)
        self.widget.palette_changed.connect(self._apply_palette)
        self.widget.wms_requested.connect(self._open_wms)
        self.widget.set_actions_enabled(clip=False)

    def _open_wms(self, key):
        from .clc2000_wms import add_land_cover_wms_layer

        try:
            layer = add_land_cover_wms_layer(project=self.project, historical=key == 'corine2000')
            self.widget.transparency.bind(key, self.project, layer)
            activate = getattr(self.dialog.iface, 'setActiveLayer', None)
            if callable(activate):
                activate(layer)
            node = self.project.layerTreeRoot().findLayer(layer.id())
            if node is not None:
                node.setExpanded(False)
        except RuntimeError as error:
            self._notify(str(error))

    def set_analysis(self, analysis):
        key = None if analysis is None else (
            basin_fingerprint(analysis), analysis.cell_width, analysis.cell_height)
        if key == self.key:
            return
        self._cancel()
        self._retire_layers()
        self.analysis, self.key, self.result = analysis, key, None
        radius = getattr(analysis, 'study_radius_m', None)
        self._title = (_TITLE.replace('Recorte cuenca', f'Círculo de {radius:g} m')
                       if radius else _TITLE)
        self._show_on_map = False
        self._source_selected = False
        self.widget.set_rows(())
        self.widget.table.setToolTip('')
        self.widget.set_actions_enabled(clip=analysis is not None)
        self.widget.set_status('' if analysis is None else 'Consultando el inventario CLC2000…')
        self.widget.set_download_visible(False)
        if analysis is not None:
            self._timer.start(0)

    def _cancel(self):
        self._timer.stop()
        task, self._task = self._task, None
        if task is not None:
            task.callback = None
            task.cancel()

    @property
    def uses_cnig_archive(self):
        return (not self._source_selected and self._source_path is not None
                and Path(self._source_path).name.upper() == _CNIG_ARCHIVE)

    def _calculate(self, *, discover=True):
        if self.analysis is None or self._task is not None:
            return
        if self._source_path is not None and not Path(self._source_path).is_file():
            self._discard_local_source(self._source_path)
        if self._source_path is None and discover:
            self._source_path = _find_cnig_archive()
        task = _ClipTask(self.analysis, self._source_path, self._finished)
        task.cnig_archive = self.uses_cnig_archive
        self._task = task
        if task.cnig_archive or task.source_path is None:
            self.widget.set_status('Buscando CLC2000 de 5 cifras… La primera consulta nacional '
                                   'puede descargar unos 250 MB. Se reutilizan en las siguientes consultas.')
        else:
            self.widget.set_status('Calculando las superficies CLC2000 dentro del círculo…'
                                   if getattr(self.analysis, 'study_radius_m', None) else
                                   'Calculando las superficies CLC2000 dentro de la divisoria activa…')
        self.widget.set_download_visible(False)
        self.widget.set_actions_enabled(clip=False)
        if QgsApplication.taskManager().addTask(task) == 0:
            self._finished(task, False)

    def _discard_local_source(self, path):
        self._source_path = None
        self._source_selected = False
        settings = QgsSettings()
        if settings.value(_LOCAL_SOURCE_SETTING, '', type=str) == str(path):
            settings.remove(_LOCAL_SOURCE_SETTING)

    def _finished(self, task, success):
        if task is not self._task:
            return
        self._task = None
        if not success:
            if task.source_path is not None and not task.isCanceled():
                self._discard_local_source(task.source_path)
                self._calculate(discover=False)
                return
            detail = task.error or 'No se pudo obtener el recorte CLC2000.'
            self.widget.set_status(detail + '\nPulsa «Recortar» para elegir el archivo vectorial CLC2000.')
            self.widget.set_download_visible(not task.isCanceled())
            self.crop_changed.emit()
            self.widget.set_actions_enabled(clip=True)
            if self._show_on_map and not task.isCanceled():
                self._notify('El recorte no está disponible. Pulsa «Recortar» para elegir un archivo CLC2000.')
            return
        complete = task.result.uncovered_km2 <= max(1e-6, task.result.area_km2 * 1e-6)
        if task.source_path is not None and not complete:
            if not self._source_selected:
                self._discard_local_source(task.source_path)
                self._calculate(discover=False)
                return
            settings = QgsSettings()
            if settings.value(_LOCAL_SOURCE_SETTING, '', type=str) == str(task.source_path):
                settings.remove(_LOCAL_SOURCE_SETTING)
        self.result = task.result
        self._show_summary(self.result.rows)
        self.crop_changed.emit()
        ready = bool(self.result.features)
        if (ready and complete and task.source_path is not None and Path(task.source_path).is_file()
                and any(row.code and row.area_km2 > 0 for row in self.result.rows)):
            self._source_path = str(task.source_path)
            QgsSettings().setValue(_LOCAL_SOURCE_SETTING, self._source_path)
        self.widget.set_download_visible(False)
        self.widget.set_actions_enabled(clip=True, export=ready, edit=ready,
                                        buffer=bool(self.result.buffered_features), palette=ready)
        if self._show_on_map:
            self._show_layers()

    def _show_summary(self, rows):
        self._map_link.clear()
        values = [(row.code or None, row.name, row.area_km2, row.percent) for row in rows]
        self.widget.set_rows(values)
        name = self.result.source_name
        source = f'Fuente: {name}' if name else ''
        self.widget.table.setToolTip(source)
        outside = ('Sin cobertura CLC2000 en el círculo de estudio.'
                   if getattr(self.analysis, 'study_radius_m', None) else
                   'La divisoria queda fuera de la cobertura CLC2000.')
        self.widget.set_status(source if any(row.code for row in rows) else outside)

    def _toggle_clip(self):
        if self._basin_layer() is None:
            self.show_clip()
            return
        remove_vector_crop(self, CLC_OWNER)
        if self._basin_layer() is None:
            self.widget.edit_button.setText('Editar capa')

    def show_clip(self):
        if self.analysis is None:
            return
        self._show_on_map = True
        if self.result is not None and self.result.features:
            self._show_layers()
        elif self._task is None and not self._timer.isActive():
            path, _ = QFileDialog.getOpenFileName(
                self.dialog, 'Seleccionar la capa CLC2000', '',
                'Capas vectoriales CLC2000 (*.gpkg *.shp *.zip)')
            if path:
                self._source_path = path
                self._source_selected = True
                self._calculate()

    def _layer(self, kind):
        return self.project.mapLayer(self._layers.get(kind, ''))

    def _basin_layer(self):
        return self._layer('basin')

    def _make_map_layer(self, kind, features):
        layer = self._layer(kind)
        if layer is not None:
            return layer
        is_buffer = kind == 'buffer'
        name = f'{self._title} · Buffer {CLC_BUFFER_METRES} m' if is_buffer else self._title
        path = self._paths.get(kind)
        if path is None:
            folder = results_directory('CLC2000Recortes', create=True)
            path = folder / f'CLC2000_{kind}_{uuid4().hex}.gpkg'
            if path.exists() or path.is_symlink():
                raise ValueError('Ya existe un archivo con ese nombre.')
            _write_layer(_prepare_layer(features, self.result.crs_wkt, name), path)
            self._paths[kind] = path
            register_dataset(path, project=self.project)
            track_working_crop(self.dialog, path, None, self.project)
        layer = QgsVectorLayer(f'{path}|layername=CLC2000', name, 'ogr')
        if not layer.isValid():
            raise ValueError('QGIS no pudo abrir el recorte vectorial CLC2000.')
        layer.setAttribution(self.result.attribution or CLC_ATTRIBUTION)
        layer.setAttributionUrl(self.result.source_url or CLC_DATASET_URL)
        layer.setCustomProperty(CLC_OWNER, kind)
        layer.setReadOnly(is_buffer)
        if not is_buffer:
            self.bind_edition(layer)
        self.project.addMapLayer(layer, False)
        root = self.project.layerTreeRoot()
        above = root.findLayer(self._layers.get('basin', '')) if is_buffer else None
        position = root.children().index(above) + 1 if above in root.children() else 0
        node = root.insertLayer(position, layer)
        node.setExpanded(False)
        self._layers[kind] = layer.id()
        return layer

    def bind_edition(self, layer):
        """Restore the CLC editor and the dependent fields on reopened crops."""
        from .clc2000 import CLC_NAMES

        code_field = layer.fields().indexFromName(_CODE)
        use_field = layer.fields().indexFromName(_USE)
        if code_field < 0 or use_field < 0:
            raise ValueError('Faltan campos en el recorte de CLC2000.')
        entries = [{f'{code} · {label}': code} for code, label in CLC_NAMES.items()]
        layer.setEditorWidgetSetup(code_field, QgsEditorWidgetSetup('ValueMap', {'map': entries}))
        form = layer.editFormConfig()
        form.setReadOnly(use_field, True)
        for field in ('CLC_NAC', 'SNCZI_EST'):
            if layer.fields().indexFromName(field) >= 0:
                form.setReadOnly(layer.fields().indexFromName(field), True)
        layer.setEditFormConfig(form)
        self.widget.transparency.bind("basin", self.project, layer)
        layer.editingStarted.connect(self._editing_started)
        layer.editingStopped.connect(self._editing_stopped)
        layer.attributeValueChanged.connect(self._code_changed)

    def _show_layers(self):
        try:
            if self.result.features:
                layer = self._make_map_layer('basin', self.result.features)
                self.project.layerTreeRoot().findLayer(layer.id()).setItemVisibilityChecked(True)
            self._toggle_buffer(self.widget.buffer_check.isChecked())
            self._apply_palette(self.widget.selected_palette())
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def _toggle_buffer(self, checked):
        if self.result is None or not self._show_on_map:
            return
        try:
            layer = self._layer('buffer')
            if checked and layer is None and self.result.buffered_features:
                layer = self._make_map_layer('buffer', self.result.buffered_features)
                self._apply_palette(self.widget.selected_palette())
            if layer is not None:
                self.project.layerTreeRoot().findLayer(layer.id()).setItemVisibilityChecked(checked)
        except (OSError, RuntimeError, ValueError) as error:
            with QSignalBlocker(self.widget.buffer_check):
                self.widget.buffer_check.setChecked(False)
            self._notify(str(error))

    def _apply_palette(self, palette):
        for kind in ('basin', 'buffer'):
            layer = self._layer(kind)
            if layer is not None:
                classes = {str(f[_CODE]): str(f[_USE]) for f in layer.getFeatures()}
                _render(layer, classes, palette, buffer=kind == 'buffer')
                self.widget.transparency.bind(kind, self.project, layer)

    def export(self):
        if self.result is None or not self.result.features:
            return
        try:
            layer = self._layer('basin')
            if layer is not None and layer.isEditable() and layer.isModified():
                self._notify('Guarda la edición antes de exportar el recorte CLC2000.')
                return
            folder = results_directory('Capas_Generadas', create=True)
            filename, selected = QFileDialog.getSaveFileName(
                self.dialog, 'Exportar capa CLC', str(folder / 'Usos del suelo CLC2000.shp'), _FILTERS)
            if not filename:
                return
            path = Path(filename)
            if path.suffix.lower() not in ('.shp', '.gpkg'):
                path = path.with_suffix('.gpkg' if selected.startswith('GeoPackage') else '.shp')
            protected = list(self._paths.values())
            if self._source_path is not None:
                protected.append(Path(self._source_path))
            if any(path.resolve() == source.resolve() for source in protected):
                raise ValueError('Elige un archivo distinto de la capa de origen y del recorte de trabajo.')
            strict = _prepare_layer(self.result.features, self.result.crs_wkt, self._title)
            _write_layer(strict, path)
            self._notify(f'Recorte CLC2000 exportado a {path}.', Qgis.Success)
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def edit(self):
        if self.result is None:
            return
        self._show_on_map = True
        self._show_layers()
        layer = self._layer('basin')
        if layer is None:
            return
        if layer.isEditable():
            try:
                self._summarize_edition(layer)
                if not layer.commitChanges():
                    raise ValueError('No se pudo guardar la edición CLC2000. ' + ' '.join(layer.commitErrors()))
            except (RuntimeError, ValueError) as error:
                self._notify(str(error))
            return
        if not layer.startEditing():
            self._notify('QGIS no pudo iniciar la edición vectorial CLC2000.')
            return
        self.dialog.iface.setActiveLayer(layer)
        self.dialog.iface.showAttributeTable(layer)

    def _editing_started(self):
        if self.sender() is self._layer('basin'):
            self.widget.edit_button.setText('Guardar edición')

    def _code_changed(self, feature_id, index, value):
        from .clc2000 import CLC_NAMES

        layer = self.sender()
        if index != layer.fields().indexFromName(_CODE):
            return
        use_index = layer.fields().indexFromName(_USE)
        if str(value) in CLC_NAMES:
            layer.changeAttributeValue(feature_id, use_index, CLC_NAMES[str(value)])
            for field in ('CLC_NAC', 'SNCZI_EST'):
                index = layer.fields().indexFromName(field)
                if index >= 0 and not str(layer.getFeature(feature_id)[index]).startswith(str(value)):
                    layer.changeAttributeValue(feature_id, index, '')

    def _summarize_edition(self, layer):
        from .clc2000 import CLCFeature, clipped_edition

        index = layer.fields().indexFromName('CLC_NAC')
        estimate = layer.fields().indexFromName('SNCZI_EST')
        features = tuple(CLCFeature(str(feature[_CODE]), str(feature[_USE]),
                                    bytes(feature.geometry().asWkb()),
                                    str(feature[index]) if index >= 0 else '',
                                    str(feature[estimate]) if estimate >= 0 else '')
                         for feature in layer.getFeatures() if feature.hasGeometry())
        return clipped_edition(features, bytes(self.analysis.geometry_wkb), self.result.crs_wkt)

    def _editing_stopped(self):
        layer = self._layer('basin')
        if self.sender() is not layer or self.result is None or self.analysis is None:
            return
        self.widget.edit_button.setText('Editar capa')
        try:
            edited = self._summarize_edition(layer)
            self.result = replace(edited, buffered_features=self.result.buffered_features,
                                  source_name=self.result.source_name, source_url=self.result.source_url,
                                  attribution=self.result.attribution)
            self._show_summary(edited.rows)
            self.crop_changed.emit()
            self.widget.set_actions_enabled(clip=True, export=bool(edited.features), edit=True,
                buffer=bool(self.result.buffered_features), palette=True)
            self._apply_palette(self.widget.selected_palette())
        except (RuntimeError, ValueError) as error:
            self.widget.set_status(str(error))
            self.widget.set_actions_enabled(clip=True, edit=True, palette=True,
                                            buffer=bool(self.result.buffered_features))
            self._notify(str(error))

    def _retire_layers(self):
        self._map_link.clear()
        for kind, layer_id in self._layers.items():
            layer = self.project.mapLayer(layer_id)
            if layer is None:
                continue
            if kind == 'basin' and layer.isEditable() and layer.isModified():
                self.project.layerTreeRoot().findLayer(layer_id).setItemVisibilityChecked(False)
                self._notify('La edición CLC2000 anterior sigue abierta en QGIS para que puedas guardarla.')
            else:
                self.project.removeMapLayer(layer_id)
        self._layers.clear()
        self._paths.clear()
        self.widget.edit_button.setText('Editar capa')

    def clear(self):
        self._show_on_map = False
        self.set_analysis(None)

    def dispose(self):
        self._cancel()
        self._map_link.clear()

    def _notify(self, text, level=Qgis.Warning):
        if hasattr(self.dialog.iface, 'messageBar'):
            self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=8)
