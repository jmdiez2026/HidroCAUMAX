"""Hit-test and highlight classes on a basin's clipped polygon layer."""

from collections import defaultdict

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtGui import QColor
from qgis.core import (
    QgsCoordinateTransform, QgsCsException, QgsGeometry, QgsSpatialIndex, QgsWkbTypes,
)
from qgis.gui import QgsMapCanvas, QgsRubberBand

from .delineation_cleanup import register_overlay, remove_overlay


_DATA_SIGNALS = ('attributeValueChanged', 'geometryChanged', 'featureAdded', 'featureDeleted',
                 'editingStopped', 'dataChanged')


class BasinVectorSelection(QObject):
    def __init__(self, canvas, parent=None):
        super().__init__(parent)
        self._canvas = canvas if isinstance(canvas, QgsMapCanvas) else None
        self._layer = self._key_for_feature = self._key = self._highlight = None
        self._index = None
        self._ids_by_key = {}
        self._keys_by_id = {}
        self._repaint_timer = QTimer(self)
        self._repaint_timer.setSingleShot(True)
        self._repaint_timer.timeout.connect(self._render_highlight)
        if self._canvas is not None:
            self._canvas.layersChanged.connect(self._render_highlight)
            self._canvas.destinationCrsChanged.connect(self._render_highlight)

    @property
    def layer(self):
        return self._layer if self._layer is not None and not sip.isdeleted(self._layer) else None

    def set_layer(self, layer, key_for_feature=None):
        current = self.layer
        if layer is current and key_for_feature == self._key_for_feature:
            return
        if current is not None:
            for name in _DATA_SIGNALS:
                getattr(current, name).disconnect(self._invalidate)
            current.crsChanged.disconnect(self._render_highlight)
            current.destroyed.disconnect(self._forget_layer)
        self._forget_layer()
        self._layer = layer
        self._key_for_feature = key_for_feature
        if layer is not None:
            for name in _DATA_SIGNALS:
                getattr(layer, name).connect(self._invalidate)
            layer.crsChanged.connect(self._render_highlight)
            layer.destroyed.connect(self._forget_layer)

    def is_visible(self):
        layer, canvas = self.layer, self._canvas
        return (layer is not None and canvas is not None and not sip.isdeleted(canvas)
                and layer in canvas.layers() and layer.isInScaleRange(canvas.scale()))

    def key_at(self, map_point):
        """Return the class at a point in the current canvas CRS."""
        if not self.is_visible():
            return None
        try:
            canvas, layer = self._canvas, self.layer
            settings = canvas.mapSettings()
            transform = QgsCoordinateTransform(settings.destinationCrs(), layer.crs(),
                                               settings.transformContext())
            point = QgsGeometry.fromPointXY(transform.transform(map_point))
            self._ensure_index()
            boundary_key = None
            for fid in sorted(self._index.intersects(point.boundingBox())):
                geometry = self._index.geometry(fid)
                if geometry.contains(point):
                    return self._keys_by_id[fid]
                if boundary_key is None and geometry.intersects(point):
                    boundary_key = self._keys_by_id[fid]
            return boundary_key
        except (RuntimeError, ValueError, QgsCsException):
            return None

    def highlight(self, key):
        """Outline every polygon with the selected class in the canvas."""
        self._repaint_timer.stop()
        self._key = key
        self._render_highlight()

    def clear(self):
        self.highlight(None)

    def dispose(self):
        self.set_layer(None)
        canvas, self._canvas = self._canvas, None
        if canvas is not None and not sip.isdeleted(canvas):
            canvas.layersChanged.disconnect(self._render_highlight)
            canvas.destinationCrsChanged.disconnect(self._render_highlight)

    def _forget_layer(self, *_):
        self.clear()
        self._layer = self._key_for_feature = None
        self._index = None
        self._ids_by_key.clear()
        self._keys_by_id.clear()

    def _invalidate(self, *_):
        self._index = None
        self._ids_by_key.clear()
        self._keys_by_id.clear()
        if self._key is not None:
            self._repaint_timer.start(0)

    def _ensure_index(self):
        if self._index is not None:
            return
        index = QgsSpatialIndex(flags=QgsSpatialIndex.FlagStoreFeatureGeometries)
        ids_by_key = defaultdict(list)
        keys_by_id = {}
        for feature in self.layer.getFeatures():
            key = self._key_for_feature(feature)
            if key is not None and feature.hasGeometry() and index.addFeature(feature):
                keys_by_id[feature.id()] = key
                ids_by_key[key].append(feature.id())
        self._index, self._ids_by_key, self._keys_by_id = index, ids_by_key, keys_by_id

    def _render_highlight(self):
        remove_overlay(self._highlight)
        self._highlight = None
        if self._key is None or not self.is_visible():
            return
        try:
            self._ensure_index()
            feature_ids = self._ids_by_key.get(self._key, ())
            if not feature_ids:
                return
            canvas = self._canvas
            geometries = [self._index.geometry(fid) for fid in feature_ids]
            geometry = QgsGeometry.collectGeometry(geometries) if len(geometries) > 1 else geometries[0]
            self._highlight = band = register_overlay(
                canvas, QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry))
            band.setStrokeColor(QColor('#a35502'))
            band.setFillColor(QColor(255, 195, 21, 100))
            band.setWidth(2)
            band.setAcceptedMouseButtons(Qt.NoButton)
            band.setToGeometry(geometry, self.layer.crs())
        except (RuntimeError, ValueError, QgsCsException):
            remove_overlay(self._highlight)
            self._highlight = None
