"""Maps and map tools used by the free outlet picker on QGIS's main canvas."""
from datetime import date
from urllib.parse import urlsplit

from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsApplication, QgsDataSourceUri, QgsProject, QgsRasterLayer
from qgis.gui import QgsMapToolEmitPoint

from .outlet_cartography import RELIEF_SOURCES, classification_layer, relief_layer
from .map_canvas import register_layer
from .native_layers_view import TERRAIN_PROPERTY
from .outlet_sentinel import (SENTINEL_ATTRIBUTION, SENTINEL_DATE_PROPERTY, SENTINEL_KEY,
                              SENTINEL_LABEL, SentinelBackgroundTask, SentinelCatalogTask,
                              discard_image, sentinel_search_range, visible_window)
from .terrain_fallback import (FALLBACK_PROPERTY, RELIEF_KEY, TEMPORARY_BASE_PROPERTY,
                               TerrainFallback, google_parameters, use_terrain_crs)

CLASSIFICATION_PROPERTY = 'HidroCAUMAX/outlet_pfafstetter'

class ProjectOutletTool(QgsMapToolEmitPoint):
    """Use the original map coordinate on release and ignore a dragged click."""

    escape_pressed = pyqtSignal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self._pressed = None
        self.setCursor(Qt.CrossCursor)

    def canvasPressEvent(self, event):
        self._pressed = event.pos() if event.button() == Qt.LeftButton else None

    def canvasMoveEvent(self, event):
        if self._pressed is not None and (
                event.pos() - self._pressed).manhattanLength() > QApplication.startDragDistance():
            self._pressed = None

    def canvasReleaseEvent(self, event):
        pressed, self._pressed = self._pressed, None
        if (event.button() == Qt.LeftButton and pressed is not None
                and (event.pos() - pressed).manhattanLength() <= QApplication.startDragDistance()):
            self.canvasClicked.emit(event.originalMapPoint(), Qt.LeftButton)

    def deactivate(self):
        self._pressed = None
        super().deactivate()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            event.accept()
            self.escape_pressed.emit()
        else:
            super().keyPressEvent(event)


def google_basemap(label, style):
    uri = QgsDataSourceUri()
    uri.setParam('type', 'xyz')
    uri.setParam('url', 'https://mt1.google.com/vt/lyrs=' + style + '&x={x}&y={y}&z={z}')
    uri.setParam('zmin', '0')
    uri.setParam('zmax', '20')
    layer = QgsRasterLayer(bytes(uri.encodedUri()).decode('utf-8'), label, 'wms')
    layer.setAttribution('© Google y proveedores de imágenes')
    return layer


def _google_style(layer):
    if layer is None or layer.providerType() != 'wms':
        return None
    uri = QgsDataSourceUri()
    uri.setEncodedUri(layer.source())
    if uri.param('type') != 'xyz':
        return None
    style = google_parameters(uri.param('url')).get('lyrs', [None])[0]
    return style if style in ('p', 'm', 'y', 's') else None


class ProjectPickerLayers:
    """Basemap and official cartography controls for the QGIS canvas."""

    def __init__(self, canvas, terrain_status):
        self.canvas = canvas
        self.project = QgsProject.instance()
        self.basemap_id = None
        self.terrain_id = None
        self.hidden_bases = set()
        self.terrain_status = terrain_status
        self.terrain_watch = TerrainFallback(canvas, self._active_terrain, self._use_relief, self._find_relief)
        self._sentinel_day = None
        self._sentinel_status = None
        self._sentinel_request = None
        self._sentinel_task = None
        self._sentinel_image = None
        self._sentinel_range = None
        self._sentinel_catalog = None
        self._sentinel_search = None
        self._sentinel_search_bounds = None
        self._sentinel_scenes = {}
        self._sentinel_timer = QTimer(canvas)
        self._sentinel_timer.setSingleShot(True)
        self._sentinel_timer.setInterval(450)
        self._sentinel_timer.timeout.connect(self._request_sentinel)
        canvas.extentsChanged.connect(self._schedule_sentinel)
        canvas.destinationCrsChanged.connect(self._schedule_sentinel)

    def change_background(self, label, style, *, date=None, sentinel_days=None,
                          sentinel_catalog=None, sentinel_status=None):
        if self.canvas.theme() and style is not None:
            raise ValueError('El lienzo sigue un tema de mapa. Usa «Capas de GIS» o cambia el tema en QGIS.')
        if style == SENTINEL_KEY and sentinel_days is not None:
            self._set_sentinel_range(date, sentinel_days, sentinel_catalog, sentinel_status)
            return
        self.restore_background()
        if style is None:
            return
        if style == SENTINEL_KEY:
            self._select_sentinel(date, sentinel_status)
            return
        if style in ('p', RELIEF_KEY):
            use_terrain_crs(self.canvas, self.project)
        visible = self._visible_bases()
        matching = next((node.layer() for node, code in visible if code == style), None)
        if matching is None:
            layer = relief_layer(style) if style in RELIEF_SOURCES else google_basemap(label, style)
            if not layer.isValid() and style != 'p':
                raise ValueError('No se pudo cargar el fondo. Revisa las capas de QGIS.')
            self._add_basemap(layer)
            matching = layer
        for node, code in visible:
            if code and code != style:
                self.hidden_bases.add(node.layerId())
                node.setItemVisibilityChecked(False)
        if style == 'p' and not matching.customProperty(TERRAIN_PROPERTY, False):
            self.terrain_id = matching.id()
            self.terrain_watch.start()

    def _visible_bases(self):
        root = self.project.layerTreeRoot()
        return [(node, RELIEF_KEY if node.layer().customProperty(FALLBACK_PROPERTY, False)
                 else _google_style(node.layer())) for node in root.findLayers()
                if node.isVisible() and node.layer() is not None]

    def _select_sentinel(self, day, status):
        self._sentinel_day = self._parse_sentinel_day(day).isoformat()
        self._sentinel_status = status
        self._request_sentinel()

    @staticmethod
    def _parse_sentinel_day(day):
        try:
            return date.fromisoformat(day)
        except (TypeError, ValueError) as error:
            raise ValueError('Selecciona una fecha válida de Sentinel-2.') from error

    def _set_sentinel_range(self, day, days, catalog, status):
        start, end = sentinel_search_range(self._parse_sentinel_day(day).isoformat(), days)
        previous_range = self._sentinel_range
        if previous_range is None:
            self.restore_background()
        self._sentinel_status = status
        self._sentinel_catalog = catalog
        window = (end, days)
        self._sentinel_range = window
        if window != previous_range:
            self._cancel_sentinel_search()
            self._cancel_sentinel()
            self._sentinel_search_bounds = None
            if self._sentinel_day and not start <= self._sentinel_day <= end:
                self._sentinel_day = None
                self._clear_sentinel_image()
            if previous_range is not None:
                self._schedule_sentinel()
                return
        elif self._sentinel_search is None and self._sentinel_search_bounds is not None:
            self._publish_sentinel_choices()
        self._request_sentinel()

    def _schedule_sentinel(self):
        if self._sentinel_range is not None or self._sentinel_day is not None:
            self._sentinel_timer.start()

    def _notify_sentinel(self, state, message):
        if self._sentinel_status is not None:
            self._sentinel_status(state, message)

    def _cancel_sentinel(self):
        task, self._sentinel_task = self._sentinel_task, None
        if task is not None:
            self._sentinel_request = None
            task.cancel()

    def _cancel_sentinel_search(self):
        task, self._sentinel_search = self._sentinel_search, None
        if task is not None:
            task.cancel()

    def _sentinel_view(self):
        if self.canvas.theme():
            raise ValueError('Desactiva el tema de mapa de QGIS para mostrar Sentinel-2.')
        return visible_window(self.canvas, self.project)

    def _request_sentinel(self):
        if self._sentinel_range is None and self._sentinel_day is None:
            return
        try:
            view = self._sentinel_view()
        except ValueError as error:
            self._cancel_sentinel()
            self._sentinel_request = None
            if self._sentinel_range is not None:
                self._sentinel_catalog_unavailable(str(error))
                return
            self._notify_sentinel('unavailable', str(error))
            return
        if self._sentinel_range is not None:
            self._request_sentinel_catalog(view)
        else:
            self._start_sentinel_image(view)

    def _request_sentinel_catalog(self, view):
        if self._sentinel_search_bounds == view.bounds:
            if self._sentinel_search is None and self._sentinel_day in self._sentinel_scenes:
                self._start_sentinel_image(view)
            return
        self._cancel_sentinel_search()
        self._cancel_sentinel()
        self._sentinel_search_bounds = view.bounds
        task = self._sentinel_search = SentinelCatalogTask(
            *self._sentinel_range, view, self._sentinel_catalog_finished)
        self._notify_sentinel('catalog', 'Buscando imágenes Sentinel-2 en la zona y el intervalo elegidos…')
        if not QgsApplication.taskManager().addTask(task):
            self._sentinel_catalog_unavailable('No se pudo iniciar la búsqueda de imágenes Sentinel-2.')

    def _sentinel_catalog_finished(self, task, success):
        if task is not self._sentinel_search:
            return
        self._sentinel_search = None
        try:
            view = self._sentinel_view()
        except ValueError as error:
            self._sentinel_catalog_unavailable(str(error))
            return
        if task.window.bounds != view.bounds:
            self._sentinel_search_bounds = None
            self._schedule_sentinel()
            return
        if not success:
            self._sentinel_catalog_unavailable(task.error or 'Búsqueda de Sentinel-2 cancelada.')
            return
        if not task.result:
            self._sentinel_catalog_unavailable(
                'No hay imágenes Sentinel-2 para el intervalo y la zona visibles.', retry=False)
            return
        previous = self._sentinel_scenes.get(self._sentinel_day)
        self._sentinel_scenes = {scene['date']: scene for scene in task.result}
        day = self._sentinel_day
        if day not in self._sentinel_scenes:
            day = next(iter(self._sentinel_scenes))
            self._clear_sentinel_image()
        elif previous != self._sentinel_scenes[day]:
            self._sentinel_request = None
        self._sentinel_day = day
        self._publish_sentinel_choices()
        self._start_sentinel_image(view)

    def _publish_sentinel_choices(self):
        if self._sentinel_catalog is not None:
            day = self._sentinel_day if self._sentinel_day in self._sentinel_scenes else None
            self._sentinel_catalog(tuple(self._sentinel_scenes), day)

    def _sentinel_catalog_unavailable(self, message, *, retry=True):
        self._cancel_sentinel_search()
        self._cancel_sentinel()
        if retry:
            self._sentinel_search_bounds = None
        self._sentinel_scenes.clear()
        self._clear_sentinel_image()
        self._publish_sentinel_choices()
        self._notify_sentinel('unavailable', message)

    def select_sentinel_image(self, day):
        if (self._sentinel_range is None or self._sentinel_search is not None
                or day not in self._sentinel_scenes or day == self._sentinel_day):
            return
        self._cancel_sentinel()
        self._clear_sentinel_image()
        self._sentinel_day = day
        self._request_sentinel()

    def _start_sentinel_image(self, view):
        if self._sentinel_request is not None and self._sentinel_request.covers(view):
            if self._sentinel_task is None:
                self._notify_sentinel('ready', f'Sentinel-2 · {self._sentinel_day} (UTC)')
            return
        self._cancel_sentinel()
        window = self._sentinel_request = view.padded()
        day = self._sentinel_day
        if self._sentinel_range is None:
            task = SentinelBackgroundTask(day, window, self._sentinel_finished)
        else:
            task = SentinelBackgroundTask(day, window, self._sentinel_finished,
                                          scene=self._sentinel_scenes[day])
        self._sentinel_task = task
        self._notify_sentinel('loading', f'Preparando la imagen Sentinel-2 del {day}…')
        if not QgsApplication.taskManager().addTask(task):
            self._sentinel_task = None
            self._sentinel_request = None
            self._notify_sentinel('unavailable', 'No se pudo iniciar la consulta de Sentinel-2.')

    def _sentinel_finished(self, task, success):
        if task is not self._sentinel_task or task.day != self._sentinel_day:
            return
        self._sentinel_task = None
        try:
            view = self._sentinel_view()
            catalog_moved = self._sentinel_range is not None and self._sentinel_search_bounds != view.bounds
            if catalog_moved or not task.window.covers(view):
                self._sentinel_request = None
                self._schedule_sentinel()
                return
        except ValueError as error:
            self._sentinel_request = None
            if self._sentinel_range is not None:
                self._sentinel_catalog_unavailable(str(error))
                return
            self._notify_sentinel('unavailable', str(error))
            return
        if not success or task.result is None:
            self._sentinel_request = None
            self._notify_sentinel('unavailable', task.error or 'Consulta de Sentinel-2 cancelada.')
            return
        layer = QgsRasterLayer(str(task.result), f'{SENTINEL_LABEL} · {task.day}', 'gdal')
        if not layer.isValid() or layer.renderer() is None:
            self._sentinel_request = None
            self._notify_sentinel('unavailable', 'QGIS no pudo abrir la imagen Sentinel-2 descargada.')
            return
        layer.renderer().setAlphaBand(4)
        layer.setAttribution(SENTINEL_ATTRIBUTION)
        layer.setCustomProperty(SENTINEL_DATE_PROPERTY, task.day)
        self._remove(self.basemap_id)
        self._add_basemap(layer)
        discard_image(self._sentinel_image)
        self._sentinel_image, task.result = task.result, None
        for node, style in self._visible_bases():
            if style:
                self.hidden_bases.add(node.layerId())
                node.setItemVisibilityChecked(False)
        self._notify_sentinel('ready', f'Sentinel-2 · {task.day} (UTC)')

    def _add_basemap(self, layer):
        root = self.project.layerTreeRoot()
        layer.setCustomProperty(TEMPORARY_BASE_PROPERTY, True)
        register_layer(self.project, layer, False)
        root.addLayer(layer)
        self.basemap_id = layer.id()
        if root.hasCustomLayerOrder():
            order = [other for other in root.customLayerOrder() if other != layer]
            root.setCustomLayerOrder([*order, layer])

    def _active_terrain(self):
        node = self.project.layerTreeRoot().findLayer(self.terrain_id or '')
        if node is not None and node.isVisible() and node.layer() is not None:
            return node.layer()
        return None

    def _find_relief(self):
        for layer_id in self.hidden_bases:
            layer = self.project.mapLayer(layer_id)
            if layer is not None and layer.customProperty(FALLBACK_PROPERTY, False):
                return layer
        return None

    def _use_relief(self, terrain, relief):
        if relief is not None:
            use_terrain_crs(self.canvas, self.project)
            if self.basemap_id == terrain.id():
                self._remove(self.basemap_id)
            else:
                node = self.project.layerTreeRoot().findLayer(terrain.id())
                self.hidden_bases.add(terrain.id())
                node.setItemVisibilityChecked(False)
            self.terrain_id = None
            self.terrain_watch.stop()
            node = self.project.layerTreeRoot().findLayer(relief.id())
            if node is None:
                self._add_basemap(relief)
            else:
                node.setItemVisibilityChecked(True)
        self.terrain_status(relief is not None)

    def set_classification(self, keys, cancelled=lambda: False):
        if self.canvas.theme():
            if keys:
                raise ValueError('El lienzo sigue un tema de mapa. Desactiva el tema para mostrar la clasificación.')
            return
        root = self.project.layerTreeRoot()
        existing = {node.layer().customProperty(CLASSIFICATION_PROPERTY): node
                    for node in root.findLayers() if node.layer() and
                    node.layer().customProperty(CLASSIFICATION_PROPERTY)}
        missing = {}
        for key in keys:
            if key not in existing:
                layer = classification_layer(key)
                if cancelled():
                    return
                if not layer.isValid():
                    raise ValueError('El WMS del MITECO no ha podido cargar «' + layer.name() + '».')
                layer.setCustomProperty(CLASSIFICATION_PROPERTY, key)
                missing[key] = layer
        if missing:
            group = root.findGroup('HidroCAUMAX · Clasificación Cuencas')
            if group is None:
                group = root.insertGroup(0, 'HidroCAUMAX · Clasificación Cuencas')
                group.setExpanded(False)
            group.setItemVisibilityChecked(True)
            for key, layer in missing.items():
                register_layer(self.project, layer, False)
                existing[key] = group.insertLayer(0, layer) if key == 'rivers' else group.addLayer(layer)
            if root.hasCustomLayerOrder():
                overlays = [existing[key].layer() for key in ('rivers','basins') if key in existing]
                order = [layer for layer in root.customLayerOrder() if layer not in overlays]
                root.setCustomLayerOrder([*overlays, *order])
        for node in root.findLayers():
            layer = node.layer()
            if layer is None or layer.providerType() != 'wms' or not node.isVisible() or node in existing.values():
                continue
            uri = QgsDataSourceUri()
            uri.setEncodedUri(layer.source())
            host = urlsplit(uri.param('url')).hostname
            if host == 'gis.miteco.gob.es' and uri.param('layers').split(':')[-1] in (
                    'rios_pfaf_cx','subcuencas_pfaf_cx'):
                node.setItemVisibilityChecked(False)
        for key, node in existing.items():
            if key in keys:
                node.setItemVisibilityCheckedParentRecursive(True)
            else:
                node.setItemVisibilityChecked(False)

    def _remove(self, layer_id):
        if layer_id and self.project.mapLayer(layer_id):
            self.project.removeMapLayer(layer_id)

    def _restore_base_visibility(self):
        root = self.project.layerTreeRoot()
        for layer_id in self.hidden_bases:
            node = root.findLayer(layer_id)
            if node is not None:
                node.setItemVisibilityChecked(True)
        self.hidden_bases.clear()

    def _clear_sentinel_image(self):
        self._sentinel_request = None
        if self._sentinel_image is not None:
            self._remove(self.basemap_id)
            self.basemap_id = None
            discard_image(self._sentinel_image)
            self._sentinel_image = None
            self._restore_base_visibility()

    def restore_background(self):
        self._sentinel_timer.stop()
        self._sentinel_day = self._sentinel_status = self._sentinel_request = None
        self._sentinel_range = self._sentinel_catalog = self._sentinel_search_bounds = None
        self._sentinel_scenes.clear()
        self._cancel_sentinel_search()
        self._cancel_sentinel()
        self.terrain_id = None
        self.terrain_watch.stop()
        self._clear_sentinel_image()
        self._remove(self.basemap_id)
        self.basemap_id = None
        self._restore_base_visibility()

    def dispose(self):
        self.restore_background()
        self.canvas.extentsChanged.disconnect(self._schedule_sentinel)
        self.canvas.destinationCrsChanged.disconnect(self._schedule_sentinel)
        self._sentinel_timer.deleteLater()
        self.terrain_watch.deleteLater()
