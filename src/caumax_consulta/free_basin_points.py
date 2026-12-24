"""Outlet coordinates and point-layer selection for the independent basin map."""
import math
from pathlib import Path

from qgis.PyQt.QtCore import QSignalBlocker, pyqtSignal
from qgis.PyQt.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel,
                                 QPushButton, QSizePolicy, QWidget)
from qgis.core import (QgsCoordinateTransform, QgsCsException, QgsExpression, QgsFeatureRequest,
                       QgsMapLayerProxyModel, QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsFeaturePickerWidget, QgsMapLayerComboBox


def to_map_point(point, source, target):
    """Transform original coordinates directly, never via a screen pixel or a rounded label."""
    if not source.isValid():
        raise ValueError('Indica el sistema de referencia de las coordenadas.')
    if not all(math.isfinite(v) for v in (point.x(), point.y())):
        raise ValueError('Las coordenadas del cierre no son válidas.')
    if source.isGeographic() and (abs(point.x()) > 180 or abs(point.y()) > 90):
        raise ValueError('Indica la longitud en X y la latitud en Y, en grados decimales.')
    try:
        transformed = QgsCoordinateTransform(source, target, QgsProject.instance()).transform(point)
    except QgsCsException as error:
        raise ValueError('No se puede transformar el punto al sistema del MDT.') from error
    if not all(math.isfinite(v) for v in (transformed.x(), transformed.y())):
        raise ValueError('El cierre no se puede situar sobre el MDT.')
    return transformed


def read_coordinates(x_text, y_text, source, target):
    try:
        x, y = (float(text.strip().replace(',', '.')) for text in (x_text, y_text))
    except ValueError as error:
        raise ValueError('Introduce las dos coordenadas. Usa coma o punto para los decimales.') from error
    return to_map_point(QgsPointXY(x, y), source, target)


def _check_layer(layer):
    if (not layer or not layer.isValid() or not isinstance(layer, QgsVectorLayer)
            or layer.geometryType() != QgsWkbTypes.PointGeometry):
        raise ValueError('Elige una capa de puntos para indicar el cierre.')
    if not layer.crs().isValid():
        raise ValueError('La capa no tiene un SRC válido. Asígnalo en QGIS antes de elegir el punto.')


def check_shp_projection(path):
    path = Path(path)
    if path.suffix.lower() == '.shp' and not any(
            path.with_suffix(ext).is_file() for ext in ('.prj', '.PRJ', '.qpj', '.QPJ')):
        raise ValueError('El SHP no tiene archivo de proyección. Asigna el SRC en QGIS y elige esa capa.')


def _point_parts(feature):
    if not feature.isValid():
        raise ValueError('Selecciona el punto de cierre en la lista.')
    geometry = feature.geometry()
    if geometry.isEmpty():
        raise ValueError('El registro seleccionado no tiene coordenadas. Elige otro punto.')
    return geometry.asMultiPoint() if geometry.isMultipart() else [geometry.asPoint()]


class PointSource(QWidget):
    """Allow project layers or a private SHP, without importing it into the user's project."""
    changed = pyqtSignal()
    error = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self._file = None
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.open_file = QPushButton('Abrir SHP…', self)
        self.open_file.setAutoDefault(False)
        self.open_file.clicked.connect(self._choose)
        row.addWidget(self.open_file)
        self.layers = QgsMapLayerComboBox(self)
        self.layers.setFilters(QgsMapLayerProxyModel.PointLayer)
        self.layers.setAllowEmptyLayer(True, 'Elige una capa de puntos')
        self.layers.setShowCrs(True)
        self.layers.setLayer(None)
        self.layers.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.layers.setMinimumContentsLength(12)
        self.layers.setAccessibleName('Capa de puntos')
        row.addWidget(self.layers, 2)
        row.addWidget(QLabel('Punto', self))
        self.features = QgsFeaturePickerWidget(self)
        self.features.setAllowNull(True)
        self.features.setFetchGeometry(True)
        self.features.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.features.setMinimumWidth(132)
        self.features.setToolTip('Busca un punto por su identificador o su nombre.')
        self.features.setEnabled(False)
        row.addWidget(self.features, 2)
        self.part = QComboBox(self)
        self.part.setAccessibleName('Punto de la geometría múltiple')
        self.part.hide()
        row.addWidget(self.part)
        self.layers.layerChanged.connect(self._layer_changed)
        self.features.featureChanged.connect(self._feature_changed)
        self.part.currentIndexChanged.connect(lambda *_: self.changed.emit())

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Abrir puntos de cierre', '',
                                              'Shapefile de puntos (*.shp *.SHP)')
        if path:
            try:
                self.load_file(path)
            except (ValueError, RuntimeError) as error:
                self.layers.setLayer(None)
                self.error.emit(str(error))

    def load_file(self, path):
        path = Path(path)
        check_shp_projection(path)
        self.use_layer(QgsVectorLayer(str(path), path.stem, 'ogr'))

    def use_layer(self, layer):
        _check_layer(layer)
        if not any(layer.getFeatures(QgsFeatureRequest().setLimit(1))):
            raise ValueError('La capa de puntos está vacía.')
        previous = self._file
        with QSignalBlocker(self.layers):
            self._file = layer
            self.layers.setAdditionalLayers([layer])
            self.layers.setLayer(layer)
        self._layer_changed(layer)
        del previous

    def _layer_changed(self, layer):
        self.features.setLayer(None)
        self.features.setEnabled(False)
        self.part.hide()
        if layer is None:
            self.changed.emit()
            return
        try:
            _check_layer(layer)
            # Let QGIS query its provider as the user types, even for large files.
            fields = {field.name().casefold(): field.name() for field in layer.fields()}
            name = next((fields[key] for key in ('nombre', 'name', 'estacion', 'codigo', 'código', 'id')
                         if key in fields), next(iter(fields.values()), None))
            display = "'FID ' || $id"
            if name:
                display += " || ' · ' || coalesce(to_string(" + QgsExpression.quotedColumnRef(name) + "), '')"
            self.features.setLayer(layer)
            self.features.setDisplayExpression(display)
            self.features.setEnabled(True)
            if layer.selectedFeatureCount() == 1:
                self.features.setFeature(next(iter(layer.selectedFeatureIds())))
            else:
                first = list(layer.getFeatures(QgsFeatureRequest().setLimit(2)))
                if not first:
                    raise ValueError('La capa de puntos está vacía.')
                if len(first) == 1:
                    self.features.setFeature(first[0].id())
        except (RuntimeError, ValueError) as error:
            self.changed.emit()
            self.error.emit(str(error))
            return
        self.changed.emit()

    def _feature_changed(self, feature):
        with QSignalBlocker(self.part):
            self.part.clear()
            if feature.isValid() and not feature.geometry().isEmpty() and feature.geometry().isMultipart():
                self.part.addItems([f'Parte {i+1}' for i, _ in enumerate(_point_parts(feature))])
            self.part.setVisible(self.part.count() > 1)
        self.changed.emit()

    def point(self, target):
        layer = self.layers.currentLayer()
        _check_layer(layer)
        feature = self.features.feature()
        if self.features.layer() is not layer or not feature.isValid():
            raise ValueError('Selecciona un punto de la capa para delinear su cuenca.')
        # Read again in case a feature has been edited or removed in QGIS.
        parts = _point_parts(layer.getFeature(feature.id()))
        index = self.part.currentIndex() if len(parts) > 1 else 0
        if not 0 <= index < len(parts):
            raise ValueError('Selecciona una parte del registro de puntos.')
        return to_map_point(QgsPointXY(parts[index]), layer.crs(), target)

    def dispose(self):
        self.blockSignals(True)
        self.features.setLayer(None)
        self.layers.setAdditionalLayers([])
        self._file = None
