"""Independent QGIS map picker for an arbitrary watershed outlet."""
from pathlib import Path
from types import SimpleNamespace
import math

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                                 QLineEdit, QPushButton, QProgressBar, QVBoxLayout)
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsDataSourceUri, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsTask, QgsVectorLayer)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint, QgsMapToolPan, QgsMessageBar, QgsVertexMarker

from .free_basin import build_free_basin
from .locality_search import LocalitySearch
from .storage_layout import results_directory

CRS = 'EPSG:25830'
BASEMAPS = (('Google Relieve', 'p'), ('Google Road', 'm'),
            ('Google Hybrid', 'y'), ('Google Satellite', 's'), ('Sin fondo', ''))


class FreeBasinTask(QgsTask):
    progress_text = pyqtSignal(str, float)

    def __init__(self, x, y, directory, callback):
        super().__init__('HidroCAUMAX · Delineado Cuenca', QgsTask.CanCancel)
        self.x, self.y, self.directory, self.callback = x, y, directory, callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = build_free_basin(self.x, self.y, self.directory, self.isCanceled,
                lambda text, value: (self.setProgress(value), self.progress_text.emit(text, value)))
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback is not None:
            self.callback(self, success)


class FreeBasinDialog(QDialog):
    """Navigation never selects an outlet; only a left click in pick mode does."""

    def __init__(self, iface, on_result, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface, self.on_result = iface, on_result
        self.setObjectName('HidroCAUMAXDelineadoCuenca')
        self.setWindowTitle('HidroCAUMAX · Delineado Cuenca')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(960, 680)
        self._task = None
        self._disposed = False
        self._base = None
        self._references = []
        self._marker = None
        self._picked = None
        layout = QVBoxLayout(self)
        self.messages = QgsMessageBar(self)
        layout.addWidget(self.messages)
        row = QHBoxLayout()
        row.addWidget(QLabel('Fondo'))
        self.background = QComboBox(self)
        for label, style in BASEMAPS:
            self.background.addItem(label, style)
        row.addWidget(self.background)
        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor('#f2f4f4'))
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem(CRS))
        # Reuse the production CartoCiudad lookup, pointing its navigation at
        # this dialog's canvas rather than at the main QGIS project.
        adapter = SimpleNamespace(mapCanvas=lambda: self.canvas, messageBar=lambda: self.messages)
        self.locality = LocalitySearch(adapter, self)
        row.addWidget(self.locality)
        self.open_file = QPushButton('Abrir shape o ráster…', self)
        self.open_file.clicked.connect(self._choose_file)
        row.addWidget(self.open_file)
        row.addStretch()
        layout.addLayout(row)
        coords = QHBoxLayout()
        coords.addWidget(QLabel('ETRS89 / UTM 30N (EPSG:25830)'))
        self.x_field, self.y_field = QLineEdit(self), QLineEdit(self)
        self.x_field.setPlaceholderText('X (m)')
        self.y_field.setPlaceholderText('Y (m)')
        for label, field in (('X', self.x_field), ('Y', self.y_field)):
            field.setMaximumWidth(135)
            coords.addWidget(QLabel(label))
            coords.addWidget(field)
        self.zoom_button = QPushButton('Localizar', self)
        self.zoom_button.clicked.connect(self._zoom_coordinates)
        coords.addWidget(self.zoom_button)
        self.pan_button = QPushButton('Desplazar', self)
        self.pick_button = QPushButton('Seleccionar cierre', self)
        for button in (self.pan_button, self.pick_button):
            button.setCheckable(True)
            coords.addWidget(button)
        coords.addStretch()
        layout.addLayout(coords)
        layout.addWidget(self.canvas, 1)
        self.instruction = QLabel('Haz clic con el botón izquierdo en el punto exacto de cierre. '
                                  'La rueda del ratón permite acercar o alejar.', self)
        self.instruction.setWordWrap(True)
        layout.addWidget(self.instruction)
        attribution = QLabel('Cartografía: © Google y proveedores de imágenes · Búsqueda: CartoCiudad (IGN)', self)
        layout.addWidget(attribution)
        bottom = QHBoxLayout()
        self.status = QLabel('Esperando un clic en el mapa.', self)
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.hide()
        bottom.addWidget(self.progress)
        self.cancel_button = QPushButton('Cancelar cálculo', self)
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self._cancel)
        bottom.addWidget(self.cancel_button)
        close = QPushButton('Cerrar', self)
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        layout.addLayout(bottom)
        self._pan_tool = QgsMapToolPan(self.canvas)
        self._pick_tool = QgsMapToolEmitPoint(self.canvas)
        self._pick_tool.canvasClicked.connect(self._click)
        self.pan_button.clicked.connect(lambda: self._set_pick(False))
        self.pick_button.clicked.connect(lambda: self._set_pick(True))
        self.background.currentIndexChanged.connect(self._change_background)
        self._set_pick(True)
        self._change_background()
        try:
            main = iface.mapCanvas()
            extent = QgsCoordinateTransform(main.mapSettings().destinationCrs(),
                self.canvas.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(main.extent())
            if extent.isEmpty() or extent.width() <= 0 or extent.height() <= 0:
                raise ValueError('Extensión vacía')
        except Exception:
            extent = QgsRectangle(100000, 3950000, 900000, 4900000)
        self.canvas.setExtent(extent)
        self.canvas.refresh()
        self.finished.connect(self.dispose)

    def _set_pick(self, enabled):
        self.pick_button.setChecked(bool(enabled))
        self.pan_button.setChecked(not enabled)
        self.canvas.setMapTool(self._pick_tool if enabled else self._pan_tool)

    def _change_background(self, *_):
        style = self.background.currentData()
        previous_base = self._base
        self._base = None
        if style:
            uri = QgsDataSourceUri()
            uri.setParam('type', 'xyz')
            uri.setParam('url', 'https://mt1.google.com/vt/lyrs=' + style + '&x={x}&y={y}&z={z}')
            uri.setParam('zmin', '0')
            uri.setParam('zmax', '20')
            layer = QgsRasterLayer(bytes(uri.encodedUri()).decode('utf-8'), self.background.currentText(), 'wms')
            if layer.isValid():
                self._base = layer
            else:
                self.status.setText('No se pudo inicializar el fondo; usa una capa local o cambia de mapa.')
        self._refresh_layers()
        # Keep the old provider alive until canvas.setLayers has detached it.
        del previous_base

    def _refresh_layers(self):
        self.canvas.setLayers(self._references + ([self._base] if self._base is not None else []))
        self.canvas.refresh()

    def _zoom_coordinates(self, *_):
        try:
            x, y = (float(field.text().strip().replace(',', '.')) for field in (self.x_field, self.y_field))
            if not all(math.isfinite(v) for v in (x, y)):
                raise ValueError
        except ValueError:
            self.status.setText('Introduce coordenadas X e Y válidas en EPSG:25830.')
            return
        self.canvas.setExtent(QgsRectangle(x-750, y-750, x+750, y+750))
        self.canvas.refresh()
        self.status.setText('Coordenadas localizadas. Haz clic en el punto exacto para calcular.')

    def _choose_file(self, *_):
        path, _ = QFileDialog.getOpenFileName(self, 'Cartografía de referencia', '',
            'Capas GIS (*.shp *.gpkg *.geojson *.tif *.tiff *.asc *.vrt *.img);;Todos los archivos (*)')
        if path:
            try:
                self.load_reference(path)
            except Exception as error:
                self.status.setText(str(error))

    def load_reference(self, path):
        name = Path(path).stem
        layer = QgsVectorLayer(path, name, 'ogr')
        if not layer.isValid():
            layer = QgsRasterLayer(path, name, 'gdal')
        if not layer.isValid() or not layer.crs().isValid():
            raise ValueError('No se puede abrir la capa o no tiene un CRS válido.')
        extent = QgsCoordinateTransform(layer.crs(), self.canvas.mapSettings().destinationCrs(),
                                        QgsProject.instance()).transformBoundingBox(layer.extent())
        if extent.isEmpty():
            centre = extent.center()
            extent = QgsRectangle(centre.x()-250, centre.y()-250, centre.x()+250, centre.y()+250)
        else:
            extent.scale(1.12)
        self._references.insert(0, layer)
        self._refresh_layers()
        self.canvas.setExtent(extent)
        self.canvas.refresh()
        self.status.setText('Capa localizada. Haz clic para elegir el cierre.')

    def _click(self, point, button):
        if self._disposed or self._task is not None or button != Qt.LeftButton:
            return
        x, y = float(point.x()), float(point.y())
        if not all(math.isfinite(v) for v in (x, y)):
            return
        self._picked = (x, y)
        if self._marker is None:
            self._marker = QgsVertexMarker(self.canvas)
            self._marker.setColor(QColor('#fa341c'))
            self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
            self._marker.setIconSize(17)
            self._marker.setPenWidth(3)
        self._marker.setCenter(QgsPointXY(x, y))
        self.x_field.setText(f'{x:.3f}')
        self.y_field.setText(f'{y:.3f}')
        try:
            directory = results_directory('DelineadoCuenca', create=True)
            task = self._task = FreeBasinTask(x, y, directory, self._completed)
            task.progress_text.connect(self._progress)
            self.progress.setValue(0)
            self.progress.show()
            self.cancel_button.setEnabled(True)
            self.status.setText('Delineando el punto seleccionado…')
            if not QgsApplication.taskManager().addTask(task):
                raise RuntimeError('No se pudo iniciar el cálculo de la cuenca.')
        except Exception as error:
            self._task = None
            self.cancel_button.setEnabled(False)
            self.progress.hide()
            self.status.setText(str(error))

    def _progress(self, text, value):
        if not self._disposed and self._task is not None:
            self.status.setText(text)
            self.progress.setValue(round(value))

    def _cancel(self):
        if self._task is not None:
            self._task.cancel()
            self.cancel_button.setEnabled(False)
            self.status.setText('Cancelando…')

    def _completed(self, task, success):
        if self._disposed or task is not self._task:
            return
        self._task = None
        self.cancel_button.setEnabled(False)
        if not success:
            self.progress.hide()
            self.status.setText(task.error or 'Cálculo cancelado. Selecciona de nuevo el cierre.')
            return
        self.progress.setValue(100)
        try:
            self.on_result(task.result, (task.x, task.y), self.canvas.extent())
        except Exception as error:
            self.status.setText('No se ha podido abrir el análisis: ' + str(error))
            return
        self.accept()

    def dispose(self, *_):
        if self._disposed:
            return
        self._disposed = True
        self.locality.dispose()
        if self._task is not None:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self._references.clear()
        self._base = None
