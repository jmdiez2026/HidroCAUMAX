"""Transient, map-resolution selection of the actual internal Po raster classes."""
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QPixmap
from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException,
    QgsGeometry, QgsMapClippingRegion, QgsMapRendererParallelJob, QgsMapSettings,
    QgsPalettedRasterRenderer, QgsProject, QgsRasterLayer,
)
from qgis.gui import QgsMapCanvas

from .delineation_cleanup import register_overlay, remove_overlay


_KIND = 'po_internal'
_FIELDS = ('group', 'code', 'description', 'slope', 'tillage')


def _mask_layer(path, fingerprint, selection):
    """Match the class index to its actual Po product, never to its numerical Po value."""
    from .internal_po_hover import open_classes
    dataset, labels = open_classes(path, fingerprint)
    dataset = None
    ids = [index for index, label in enumerate(labels) if isinstance(label, dict) and
           tuple(label.get(key) for key in _FIELDS[:len(selection)]) == selection]
    if not ids:
        raise ValueError('No se encuentra esta clase en el ráster de Po actual.')
    layer = QgsRasterLayer(str(Path(path).with_suffix('.classes.tif')), 'Selección de Po', 'gdal')
    if not layer.isValid():
        raise ValueError('No se puede visualizar el ráster de clases de Po.')
    colour = QColor(255, 0, 155, 190)
    classes = [QgsPalettedRasterRenderer.Class(key, colour, str(key)) for key in ids]
    layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(), 1, classes))
    return layer


def _settings(canvas, mask, analysis):
    """Let QGIS sample just the current view, reproject, and exclude the buffer."""
    settings = QgsMapSettings(canvas.mapSettings())
    settings.setBackgroundColor(QColor(Qt.transparent))
    settings.setLayers([mask])
    basin = QgsGeometry()
    basin.fromWkb(analysis.geometry_wkb)
    crs = QgsCoordinateReferenceSystem()
    if not crs.createFromWkt(analysis.crs_wkt) or basin.isEmpty():
        raise ValueError('No se puede localizar la cuenca de Po.')
    if crs != settings.destinationCrs():
        basin.transform(QgsCoordinateTransform(crs, settings.destinationCrs(), settings.transformContext()))
    region = QgsMapClippingRegion(basin)
    region.setFeatureClip(QgsMapClippingRegion.FeatureClippingType.ClipPainterOnly)
    settings.setClippingRegions([region])
    return settings


class InternalPoHighlight(QObject):
    """A private raster renderer and canvas pixmap. Neither enters the project."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.widget = dialog.basin_hydrology_widget
        self.table = self.widget.po_internal_table
        canvas = getattr(dialog.iface, 'mapCanvas', lambda: None)()
        self.canvas = canvas if isinstance(canvas, QgsMapCanvas) else None
        self.project = QgsProject.instance()
        self._mask = self._item = self._job = self._selection = self._source = self._layer_id = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._render)
        self._connections = []
        if self.canvas is None:
            return
        self._connections = [
            (self.table.highlight_requested, self.toggle),
            (self.project.layersRemoved, self._removed),
            (self.project.layerTreeRoot().visibilityChanged, self._visibility),
            (self.widget.changed, self._state_changed),
            (self.canvas.extentsChanged, self._refresh),
            (self.canvas.destinationCrsChanged, self._refresh),
            (self.canvas.rotationChanged, self._refresh),
        ]
        for signal, callback in self._connections:
            signal.connect(callback)

    def toggle(self, selection):
        previous = self._selection
        self.clear(deselect=selection == previous)
        if self.canvas is None or selection == previous or self.dialog._disposed:
            return
        state = self.widget.snapshot() or {}
        path = (state.get('po_internal_result') or {}).get('source_path')
        if not path:
            return
        self._selection = selection
        self._source = path, state['basin_fingerprint']
        layer = self.dialog._active_clip_layer(_KIND)
        if layer is None and self.dialog._po_internal_clip_task is None:
            self.dialog._clip_po_to_basin(_KIND)
        self._render()

    def _state_changed(self):
        if self._source is not None:
            state = self.widget.snapshot() or {}
            path = (state.get('po_internal_result') or {}).get('source_path')
            if self._source != (path, state.get('basin_fingerprint')):
                self.clear()

    def _removed(self, ids):
        if self._layer_id in ids:
            self.clear()

    def _visibility(self, *_):
        if self._layer_id:
            node = self.project.layerTreeRoot().findLayer(self._layer_id)
            if node is None or not node.isVisible():
                self.clear()

    def _refresh(self):
        if self._selection is not None:
            self._stop_render()
            self._timer.start(80)

    def _render(self):
        if self._selection is None or self.dialog._disposed or sip.isdeleted(self.canvas):
            return
        layer = self.dialog._active_clip_layer(_KIND)
        if layer is None:
            if self.dialog._po_internal_clip_task is not None:
                self._timer.start(80)
            else:
                self.clear()
            return
        try:
            if self._mask is None:
                node = self.project.layerTreeRoot().findLayer(layer.id())
                if node is not None and not node.isVisible():
                    node.setItemVisibilityCheckedParentRecursive(True)
                self._layer_id = layer.id()
                self._mask = _mask_layer(*self._source, self._selection)
            settings = _settings(self.canvas, self._mask, self.dialog.analysis)
            self._job = QgsMapRendererParallelJob(settings)
            self._job.finished.connect(self._finished)
            self._job.start()
        except (ValueError, OSError, RuntimeError, QgsCsException) as error:
            self.clear()
            self.dialog.iface.messageBar().pushMessage(
                'Selección de Po', str(error), level=Qgis.Warning, duration=6)

    def _finished(self):
        job = self._job
        if job is None or job != self.sender():
            return
        self._job = None
        image = job.renderedImage()
        job.deleteLater()
        if self._selection is None or sip.isdeleted(self.canvas) or image.isNull():
            return
        item = self.canvas.scene().addPixmap(QPixmap.fromImage(image))
        self._item = register_overlay(self.canvas, item)
        item.setPos(self.canvas.mapToScene(0, 0))
        item.setAcceptedMouseButtons(Qt.NoButton)
        item.setZValue(100)

    def _stop_render(self):
        self._timer.stop()
        remove_overlay(self._item)
        self._item = None
        if self._job is not None:
            job, self._job = self._job, None
            job.finished.disconnect(self._finished)
            job.cancel()
            job.deleteLater()

    def clear(self, *, deselect=True):
        self._stop_render()
        if deselect and self._selection is not None and not sip.isdeleted(self.table):
            self.table.clearSelection()
        self._mask = self._selection = self._source = self._layer_id = None

    def dispose(self):
        self.clear()
        for signal, callback in self._connections:
            try:
                signal.disconnect(callback)
            except (TypeError, RuntimeError):
                pass
        self._connections = []
