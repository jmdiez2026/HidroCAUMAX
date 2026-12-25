"""Switch an active Google Terrain background after its tile requests fail."""

import re
from urllib.parse import parse_qs, urlsplit

from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCsException, QgsNetworkAccessManager, QgsTask)

from .command_crs import WORKING_CRS
from .outlet_cartography import relief_layer


RELIEF_KEY = 'ign_hillshade'
FALLBACK_PROPERTY = 'HidroCAUMAX/startup_terrain_fallback'
TEMPORARY_BASE_PROPERTY = 'HidroCAUMAX/outlet_basemap'
FALLBACK_MESSAGE = 'Google Terrain no ha cargado. Se muestra Relieve sombreado · Topónimos IGN.'
FALLBACK_UNAVAILABLE = 'Google Terrain no ha cargado y el relieve del IGN tampoco está disponible.'


def use_terrain_crs(canvas, project):
    """Use ETRS89 / UTM 30N in QGIS, retaining the geographic centre and scale."""
    target = QgsCoordinateReferenceSystem(WORKING_CRS)
    previous = canvas.mapSettings().destinationCrs()
    if previous == target and project.crs() == target:
        return
    extent = canvas.extent()
    center = None
    scale = canvas.scale()
    if previous.isValid() and previous != target and extent.isFinite() and not extent.isEmpty():
        try:
            center = QgsCoordinateTransform(previous, target, project).transform(extent.center())
        except QgsCsException:
            return  # Keep the existing geographic view if it cannot be projected.
    if project.crs() != target:
        project.setCrs(target)
    if canvas.mapSettings().destinationCrs() != target:
        canvas.setDestinationCrs(target)
    if center is not None:
        canvas.setCenter(center)
        if scale > 0:
            canvas.zoomScale(scale, True)


def google_parameters(url):
    address = urlsplit(url)
    if address.hostname not in ('mt.google.com', 'mt0.google.com', 'mt1.google.com',
                                'mt2.google.com', 'mt3.google.com'):
        return {}
    if address.path.startswith('/vt/lyrs='):
        return parse_qs(address.path.removeprefix('/vt/'))
    if address.path in ('/vt', '/vt/'):
        return parse_qs(address.query)
    return {}


def google_tile(url):
    """Return the Google Terrain tile coordinates in a rendered XYZ request."""
    parameters = google_parameters(url)
    coordinates = [parameters.get(axis, [''])[0] for axis in ('z', 'x', 'y')]
    if parameters.get('lyrs') == ['p'] and all(value.isascii() and value.isdigit() for value in coordinates):
        return tuple(coordinates)
    return None


class _ReliefTask(QgsTask):
    def __init__(self, callback):
        super().__init__('Cargar relieve sombreado del IGN', QgsTask.CanCancel)
        self.callback = callback
        self.layer = None
        self.gui_thread = QgsApplication.instance().thread()

    def run(self):
        layer = relief_layer(RELIEF_KEY)
        if not layer.isValid() or self.isCanceled():
            return False
        layer.moveToThread(self.gui_thread)
        self.layer = layer
        return True

    def finished(self, success):
        self.callback(self, self.layer if success else None)


class TerrainFallback(QObject):
    """Observe real QGIS tile replies and ignore callbacks for superseded layers."""

    def __init__(self, canvas, active_terrain, apply_relief, find_relief, parent=None):
        super().__init__(parent or canvas)
        self.canvas = canvas
        self.active_terrain = active_terrain
        self.apply_relief = apply_relief
        self.find_relief = find_relief
        self._manager = QgsNetworkAccessManager.instance()
        self._log = QgsApplication.messageLog()
        self._watching = False
        self._terrain = None
        self._errors = set()
        self._successes = set()
        self._task = None
        self._attempted = False
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(750)
        self._settle.timeout.connect(self._use_relief)

    def start(self):
        if not self._watching:
            self._watching = True
            self._manager.finished.connect(self._reply, Qt.QueuedConnection)
            self._log.messageReceived[str, str, Qgis.MessageLevel].connect(self._wms_error, Qt.QueuedConnection)
            self.canvas.layersChanged.connect(self.sync)
            self.canvas.extentsChanged.connect(self._new_view)
            self.canvas.renderStarting.connect(self._new_view)
            self.sync()

    def stop(self):
        if self._watching:
            self._watching = False
            self._manager.finished.disconnect(self._reply)
            self._log.messageReceived[str, str, Qgis.MessageLevel].disconnect(self._wms_error)
            self.canvas.layersChanged.disconnect(self.sync)
            self.canvas.extentsChanged.disconnect(self._new_view)
            self.canvas.renderStarting.disconnect(self._new_view)
        self.reset()

    def reset(self):
        self._new_view()
        self._terrain = None
        self._attempted = False
        if self._task is not None:
            task, self._task = self._task, None
            task.cancel()

    def _new_view(self):
        self._settle.stop()
        self._errors.clear()
        self._successes.clear()

    def sync(self):
        terrain = self.active_terrain() if self._watching and not self.canvas.theme() else None
        if self._terrain is not terrain:
            self.reset()
            self._terrain = terrain
        if terrain is not None and not terrain.isValid() and not self._attempted:
            self._settle.start(0)
        return terrain

    def _record_failure(self, tile):
        self._errors.add(tile)
        self._successes.discard(tile)
        if not self._settle.isActive():
            self._settle.start(self._settle.interval())

    def _reply(self, reply):
        request = reply.request()
        tile = google_tile(request.url().toString())
        if tile is None or self.sync() is None or self._attempted:
            return
        error = reply.error()
        status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) or 0
        if error == QNetworkReply.OperationCanceledError or 300 <= status < 400:
            return
        mime = bytes(reply.rawHeader(b'Content-Type')).lower()
        if (error != QNetworkReply.NoError or status == 204 or status >= 400 or mime.startswith(b'text/')
                or mime.startswith((b'application/xml', b'application/json'))
                or reply.rawHeader(b'Content-Length') == b'0'):
            self._record_failure(tile)
        elif 200 <= status < 300:
            self._successes.add(tile)

    def _wms_error(self, message, tag, level):
        # The WMS provider logs decode failures for 200 replies instead of
        # forwarding an error to the canvas. Match the URL, not translated text.
        if tag != 'WMS' or level != Qgis.Warning or not self._watching:
            return
        for url in re.findall(r'https?://[^\s<>()\[\]]+', message):
            tile = google_tile(url.rstrip('.,'))
            if tile is not None and self.sync() is not None and not self._attempted:
                self._record_failure(tile)

    def _use_relief(self):
        terrain = self.sync()
        if (terrain is None or self._attempted or (terrain.isValid()
                and (not self._errors or self._successes - self._errors))):
            return
        self._attempted = True
        existing = self.find_relief()
        if existing is not None and existing.isValid():
            self.apply_relief(terrain, existing)
            return
        self._task = _ReliefTask(self._relief_ready)
        QgsApplication.taskManager().addTask(self._task)

    def _relief_ready(self, task, layer):
        terrain = self.sync()
        if self._task is not task:
            return
        self._task = None
        if terrain is not None:
            self.apply_relief(terrain, layer)
