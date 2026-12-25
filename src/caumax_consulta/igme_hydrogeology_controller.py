"""Connect the IGME analysis in both runoff views to QGIS layers and exports."""

import os
from pathlib import Path
from uuid import uuid4
from zlib import crc32

from qgis.PyQt.QtCore import QByteArray, QObject, QSignalBlocker, QTimer, QVariant
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    Qgis, QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,
    QgsFeature, QgsField, QgsFillSymbol, QgsGeometry, QgsProject, QgsRendererCategory,
    QgsTask, QgsVectorFileWriter, QgsVectorLayer,
)

from .basin_hydrology import basin_fingerprint
from .delineation_cleanup import IGME_OWNER
from .generated_cleanup import register_dataset
from .igme_hydrogeology_source import IGME_ATTRIBUTION
from .storage_layout import results_directory
from .working_crops import remove_vector_crop, track_working_crop
from .map_canvas import register_layer


_BUFFER_METRES = 500
_TITLE = 'HidroCAUMAX · Permeabilidad IGME 1:200.000 · Recorte cuenca'
_CATALOG = 'https://mapas.igme.es/servicios/es/servicio/IGME_Permeabilidad_200/'
_FIELDS = ('CODIGO', 'DENOMINACION', 'DESCRIPCION', 'PERME')


def _export_directory():
    if os.name == 'nt':
        return Path('C:/HidroCAUMAX/Permeabilidad_Recortes')
    return results_directory('Permeabilidad_Recortes')


def _vector(features, crs_wkt, name):
    layer = QgsVectorLayer('MultiPolygon', name, 'memory')
    layer.setCrs(QgsCoordinateReferenceSystem.fromWkt(crs_wkt))
    provider = layer.dataProvider()
    provider.addAttributes([QgsField(name, QVariant.String) for name in _FIELDS])
    layer.updateFields()
    records = []
    for item in features:
        polygon = QgsGeometry()
        polygon.fromWkb(QByteArray(item.geometry_wkb))
        if polygon.isEmpty():
            continue
        polygon.convertToMultiType()
        feature = QgsFeature(layer.fields())
        feature.setAttributes([item.code, item.name, item.description, item.family if item.family != 'AGUA' else None])
        feature.setGeometry(polygon)
        records.append(feature)
    if not provider.addFeatures(records)[0]:
        raise ValueError('QGIS no pudo preparar los polígonos de permeabilidad.')
    layer.updateExtents()
    return layer


def _write(layer, path):
    if path.exists() or path.is_symlink():
        raise ValueError('Ya existe un archivo con ese nombre.')
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = 'GPKG'
    options.layerName = 'Permeabilidad_IGME'
    options.fileEncoding = 'UTF-8'
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, str(path), QgsProject.instance().transformContext(), options)
    if result[0] != QgsVectorFileWriter.NoError:
        raise ValueError(f'No se pudo guardar la capa de permeabilidad. {result[1]}')


def _style(layer, features, *, buffer=False):
    classes = {feature.code: feature for feature in features}
    colors = []
    for code, feature in sorted(classes.items()):
        source_color = getattr(feature, 'color', None)
        if isinstance(source_color, (tuple, list)):
            color = QColor(*source_color[:3])
        else:
            color = QColor(source_color) if source_color else QColor.fromHsv(crc32(code.encode('utf-8')) % 360, 116, 190)
        if not color.isValid():
            color = QColor('#789fa3')
        symbol = QgsFillSymbol.createSimple({'color': color.name(),
            'outline_color': color.darker(165).name(), 'outline_width': '0.14', 'joinstyle': 'round'})
        colors.append(QgsRendererCategory(code, symbol, f'{code} · {feature.name}'))
    layer.setRenderer(QgsCategorizedSymbolRenderer(_FIELDS[0], colors))
    layer.setOpacity(.34 if buffer else .62)
    layer.triggerRepaint()


class _HydrogeologyTask(QgsTask):
    def __init__(self, analysis, callback):
        super().__init__('Recortar la permeabilidad del IGME', QgsTask.CanCancel)
        self.geometry = bytes(analysis.geometry_wkb)
        self.crs_wkt = str(analysis.crs_wkt)
        self.callback = callback
        self.result = None
        self.error = ''

    def run(self):
        from .igme_hydrogeology import analyze_hydrogeology

        try:
            self.result = analyze_hydrogeology(self.geometry, self.crs_wkt,
                                              buffer_m=_BUFFER_METRES, cancelled=self.isCanceled)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        callback, self.callback = self.callback, None
        if callback is not None:
            callback(self, success)


class IgmeHydrogeologyController(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget.igme_hydrogeology_widget
        self.project = QgsProject.instance()
        self.analysis = self._key = self.result = self._task = None
        self._layers, self._paths = {}, {}
        self._show_on_map = False
        self.group_panel = getattr(dialog.basin_hydrology_widget, 'group_comparison', None)
        self._group_layer_id = None
        self._show_group_on_map = False
        if self.group_panel is not None:
            self.group_panel.igme_clip_requested.connect(self._toggle_group_clip)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._calculate)
        self.widget.clip_requested.connect(self._toggle_clip)
        self.widget.export_requested.connect(self.export)
        self.widget.buffer_changed.connect(self._toggle_buffer)
        self._map_link = dialog._vector_map_link.register(
            self.widget.table, self._basin_layer, lambda feature: str(feature[_FIELDS[0]]),
            self.show_clip)
        dialog.basin_hydrology_widget.soil_analysis_changed.connect(self.set_analysis)
        self.widget.set_actions_enabled(clip=False)

    def set_analysis(self, analysis):
        key = None if analysis is None else (
            basin_fingerprint(analysis), analysis.cell_width, analysis.cell_height)
        if key == self._key:
            return
        self._cancel()
        self._map_link.clear()
        self._remove_group_clip()
        if self.group_panel is not None:
            self.group_panel.set_igme_result(None)
            self.group_panel.set_status('igme', 'Consultando el mapa de permeabilidad del IGME…' if analysis is not None else 'Pendiente de cálculo.')
            self.group_panel.igme_clip.setEnabled(False)
        self.project.removeMapLayers(list(self._layers.values()))
        self._layers.clear()
        self._paths.clear()
        self.analysis, self._key, self.result = analysis, key, None
        radius = getattr(analysis, 'study_radius_m', None)
        self._title = (_TITLE.replace('Recorte cuenca', f'Círculo de {radius:g} m')
                       if radius else _TITLE)
        self.widget.set_rows(())
        self.widget.set_summary('')
        self.widget.set_actions_enabled(clip=False)
        self.widget.set_status('' if analysis is None else 'Consultando el mapa de permeabilidad del IGME…')
        if analysis is not None:
            self._timer.start(0)

    def _calculate(self):
        if self.analysis is None or self._task is not None:
            return
        task = _HydrogeologyTask(self.analysis, self._finished)
        self._task = task
        self.widget.set_actions_enabled(clip=False)
        self.widget.set_status('Recortando la permeabilidad en el círculo de estudio…'
                               if getattr(self.analysis, 'study_radius_m', None) else
                               'Recortando la permeabilidad con la divisoria activa…')
        if QgsApplication.taskManager().addTask(task) == 0:
            self._finished(task, False)

    def _finished(self, task, success):
        if task is not self._task:
            return
        self._task = None
        if not success:
            self.widget.set_actions_enabled(clip=True)
            error = task.error or 'No se pudo completar el recorte de permeabilidad.'
            self.widget.set_status(error + '\nPulsa «Recorte capa IGME» para volver a consultar el servicio.')
            if self.group_panel is not None:
                self.group_panel.set_status('igme', error + ' · Pulsa «Recortar» para reintentar.')
                self.group_panel.igme_clip.setEnabled(True)
            return
        self.show_result(task.result)

    def show_result(self, result):
        self.result = result
        if self.group_panel is not None:
            self.group_panel.set_igme_result(result)
            self.group_panel.set_status('igme', '' if result.features else 'Sin cobertura de permeabilidad del IGME.')
            self.group_panel.igme_clip.setEnabled(bool(result.features))
            if self._show_group_on_map:
                self._show_group_clip()
        self.widget.set_rows((row.code, row.name, row.description, row.area_km2, row.percent)
                             for row in self.result.rows)
        self.widget.set_summary(self.result.summary)
        ready = bool(self.result.features)
        outside = ('Sin cobertura de permeabilidad del IGME en el círculo de estudio.'
                   if getattr(self.analysis, 'study_radius_m', None) else
                   'La divisoria queda fuera de la cobertura de permeabilidad del IGME.')
        self.widget.set_status('' if ready else outside)
        self.widget.set_actions_enabled(clip=ready, export=ready, buffer=bool(self.result.buffered_features))
        if self._show_on_map:
            self.show_clip()

    def _remove_group_clip(self):
        if self._group_layer_id:
            self.project.removeMapLayer(self._group_layer_id)
            self._group_layer_id = None

    def _toggle_group_clip(self):
        if self._group_layer_id and self.project.mapLayer(self._group_layer_id):
            self._show_group_on_map = False
            self._remove_group_clip()
            return
        self._show_group_on_map = True
        if self.result is None:
            self._calculate()
        else:
            self._show_group_clip()

    def _show_group_clip(self):
        from .hydrologic_groups import COLORS, igme_group
        if self.group_panel is None or self.result is None or not self.result.features:
            return
        self._remove_group_clip()
        # Keep the original permeability layer intact. The derived layer
        # contains only polygons that the Po engine can classify as A–D.
        features = [f for f in self.result.features if igme_group(f.code, f.family) in COLORS]
        if not features:
            self.group_panel.set_status('igme', 'No hay suelo clasificable en A–D en esta cuenca.')
            return
        layer = _vector(features, self.result.crs_wkt,
                        'HidroCAUMAX · Grupos hidrológicos IGME-Permeabilidad · Recorte cuenca')
        provider = layer.dataProvider()
        provider.addAttributes([QgsField('GRUPO', QVariant.String)])
        layer.updateFields()
        field = layer.fields().indexFromName('GRUPO')
        changes = {f.id(): {field: igme_group(str(f['CODIGO']), str(f['PERME']))}
                   for f in layer.getFeatures()}
        if not provider.changeAttributeValues(changes):
            self.group_panel.set_status('igme', 'No se pudo asignar el grupo a los polígonos IGME.')
            return
        categories = []
        for group, color in COLORS.items():
            symbol = QgsFillSymbol.createSimple({'color': color, 'outline_color': color,
                                                 'outline_width': '0.1'})
            categories.append(QgsRendererCategory(group, symbol, group))
        layer.setRenderer(QgsCategorizedSymbolRenderer('GRUPO', categories))
        layer.setAttribution(IGME_ATTRIBUTION + ' · Clasificación SIOSE2CN')
        layer.setAttributionUrl(_CATALOG)
        layer.setReadOnly(True)
        layer.setCustomProperty('HidroCAUMAX/igmeGroups', True)
        from .po_layer_group import add
        add(self.project, layer)
        self._group_layer_id = layer.id()
        self.group_panel.igme_transparency.bind('igme_groups', self.project, layer)

    def _toggle_clip(self):
        if self._basin_layer() is None:
            self.show_clip()
        else:
            remove_vector_crop(self, IGME_OWNER)

    def show_clip(self):
        self._show_on_map = True
        if self.result is None:
            self._calculate()
            return
        try:
            if self.result.features:
                self._show_layer('basin', self.result.features)
            self._toggle_buffer(self.widget.buffer_check.isChecked())
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def _basin_layer(self):
        return self.project.mapLayer(self._layers.get('basin', ''))

    def _show_layer(self, kind, features):
        root = self.project.layerTreeRoot()
        layer = self.project.mapLayer(self._layers.get(kind, ''))
        if layer is not None:
            root.findLayer(layer.id()).setItemVisibilityChecked(True)
            return
        is_buffer = kind == 'buffer'
        name = f'{self._title} · Buffer {_BUFFER_METRES} m' if is_buffer else self._title
        path = self._paths.get(kind)
        if path is None:
            work = results_directory('Permeabilidad_Trabajo', create=True)
            path = work / f'IGME_{kind}_{uuid4().hex}.gpkg'
            _write(_vector(features, self.result.crs_wkt, name), path)
            self._paths[kind] = path
            register_dataset(path, project=self.project)
            track_working_crop(self.dialog, path, None, self.project)
        layer = QgsVectorLayer(f'{path}|layername=Permeabilidad_IGME', name, 'ogr')
        if not layer.isValid():
            raise ValueError('QGIS no pudo abrir el recorte de permeabilidad.')
        layer.setReadOnly(True)
        layer.setAttribution(IGME_ATTRIBUTION)
        layer.setAttributionUrl(_CATALOG)
        layer.setCustomProperty(IGME_OWNER, kind)
        _style(layer, features, buffer=is_buffer)
        register_layer(self.project, layer, False)
        above = root.findLayer(self._layers.get('basin', '')) if is_buffer else None
        position = root.children().index(above) + 1 if above in root.children() else 0
        root.insertLayer(position, layer).setExpanded(False)
        self._layers[kind] = layer.id()

    def _toggle_buffer(self, checked):
        if self.result is None:
            return
        if checked and not self._show_on_map:
            self.show_clip()
            return
        try:
            if checked and self.result.buffered_features:
                self._show_layer('buffer', self.result.buffered_features)
            elif not checked:
                band = self.project.layerTreeRoot().findLayer(self._layers.get('buffer', ''))
                if band is not None:
                    band.setItemVisibilityChecked(False)
        except (OSError, RuntimeError, ValueError) as error:
            with QSignalBlocker(self.widget.buffer_check):
                self.widget.buffer_check.setChecked(False)
            self._notify(str(error))

    def export(self):
        if self.analysis is None or self.result is None or not self.result.features:
            return
        try:
            folder = _export_directory()
            folder.mkdir(parents=True, exist_ok=True)
            radius = getattr(self.analysis, 'study_radius_m', None)
            if radius:
                stem = f'Permeabilidad_IGME_Circulo{radius:g}m'
            else:
                x, y = self.analysis.cell_width, self.analysis.cell_height
                size = f'{x:g}m' if x == y else f'{x:g}x{y:g}m'
                stem = f'Permeabilidad_IGME_MDT{size}'
            target = folder / f'{stem}.gpkg'
            index = 2
            while target.exists() or target.with_suffix('.qml').exists():
                target = folder / f'{stem}_{index}.gpkg'
                index += 1
            _write(_vector(self.result.features, self.result.crs_wkt, self._title), target)
            layer = QgsVectorLayer(str(target), self._title, 'ogr')
            if layer.isValid():
                _style(layer, self.result.features)
                layer.saveNamedStyle(str(target.with_suffix('.qml')))
            self._notify(f'Recorte de permeabilidad guardado en {target}.', Qgis.Success)
        except (OSError, RuntimeError, ValueError) as error:
            self._notify(str(error))

    def _cancel(self):
        self._timer.stop()
        task, self._task = self._task, None
        if task is not None:
            task.callback = None
            task.cancel()

    def clear(self):
        self._show_on_map = False
        self._show_group_on_map = False
        self.set_analysis(None)

    def dispose(self):
        self._remove_group_clip()
        self._cancel()
        self._map_link.clear()

    def _notify(self, text, level=Qgis.Warning):
        if hasattr(self.dialog.iface, 'messageBar'):
            self.dialog.iface.messageBar().pushMessage('HidroCAUMAX', text, level=level, duration=10)

