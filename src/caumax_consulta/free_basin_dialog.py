"""Independent QGIS map picker for an arbitrary watershed outlet."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import math

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog,
                                 QHBoxLayout, QLabel, QLineEdit, QPushButton, QProgressBar,
                                 QSizePolicy, QVBoxLayout, QWidget)
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsSettings,
                       QgsCoordinateTransform, QgsDataSourceUri, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsTask, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import (QgsMapCanvas, QgsMapToolEmitPoint, QgsMapToolPan, QgsMessageBar,
                      QgsProjectionSelectionWidget, QgsRubberBand, QgsVertexMarker)

from .continuous_d8_outlet import OutletChoiceRequired
from .free_basin import build_free_basin
from .supervised_outlet import ReviewNeeded, ReviewSession
from .free_basin_points import PointSource, check_shp_projection, read_coordinates
from .locality_search import LocalitySearch
from .storage_layout import results_directory

CRS = 'EPSG:25830'
PENINSULA = (-90000, 3930000, 1090000, 4900000)
BASEMAPS = (('Google Terrain', 'p'), ('Google Road', 'm'),
            ('Google Hybrid', 'y'), ('Google Satellite', 's'), ('Sin fondo', ''))


class FreeBasinTask(QgsTask):
    progress_text = pyqtSignal(str, float)

    def __init__(self, x, y, directory, callback, *, standalone=False, reference=None,
                 source='mdt25', d8_path=None, suggest_outlet=False, session=None):
        super().__init__('HidroCAUMAX · Cuenca hidrográfica', QgsTask.CanCancel)
        self.standalone = standalone
        self.reference = reference
        self.source, self.d8_path, self.suggest_outlet = source, d8_path, suggest_outlet
        self.network = None
        self.session = session or (ReviewSession() if source == 'supervised' else None)
        self.choice = None
        self.x, self.y, self.directory, self.callback = x, y, directory, callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            def progress(text, value):
                self.setProgress(value)
                self.progress_text.emit(text, value)
            precomputed = self.source in ('mdd25', 'local_d8')
            previous_grid = (self.reference is not None and not
                self.reference.analysis.diagnostics.get('dem_hydrology', {}).get('precomputed_d8'))
            if previous_grid:
                from .free_basin_products import redelineate
                self.result = redelineate(self.reference, self.x, self.y, self.directory,
                                          self.isCanceled, progress, click_epsg=25830,
                                          review_session=self.session)
            elif self.standalone and precomputed:
                from .continuous_d8 import delineate
                self.result = delineate(self.x, self.y, self.directory, self.isCanceled, progress,
                                        d8_path=self.d8_path, suggest_outlet=self.suggest_outlet)
            elif self.standalone:
                from .free_basin_products import delineate
                self.result = delineate(self.x, self.y, self.directory, self.isCanceled, progress,
                                        step=5. if self.source == 'mdt5' else 25.,
                                        review_session=self.session)
            else:
                self.result = build_free_basin(self.x, self.y, self.directory, self.isCanceled, progress)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except ReviewNeeded as request:
            self.network = request.network
            return False
        except OutletChoiceRequired as choice:
            self.choice = choice
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback is not None:
            self.callback(self, success)


class FreeBasinDialog(QDialog):
    """All outlet sources share the same projected coordinates and D8 task."""

    def __init__(self, iface, on_result, parent=None):
        super().__init__(parent or iface.mainWindow())
        self.iface, self.on_result = iface, on_result
        self.setObjectName('HidroCAUMAXDelineadoCuenca')
        self.setWindowTitle('HidroCAUMAX · Cuenca hidrográfica')
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.resize(960, 680)
        self._task = None
        self._disposed = False
        self._base = None
        self._references = []
        self._reference = None
        self._marker = None
        self._picked = None
        self._review = None
        self._comparison = ()
        layout = QVBoxLayout(self)
        self.messages = QgsMessageBar(self)
        layout.addWidget(self.messages)
        row = QHBoxLayout()
        row.addWidget(QLabel('Fondo'))
        self.background = QComboBox(self)
        for label, style in BASEMAPS:
            self.background.addItem(label, style)
        row.addWidget(self.background)
        peninsula = QPushButton('Península', self)
        peninsula.clicked.connect(lambda: self._overview())
        row.addWidget(peninsula)
        self.canvas = QgsMapCanvas(self)
        self.canvas.setCanvasColor(QColor('#f2f4f4'))
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem(CRS))
        # Reuse the production CartoCiudad lookup, pointing its navigation at
        # this dialog's canvas rather than at the main QGIS project.
        adapter = SimpleNamespace(mapCanvas=lambda: self.canvas, messageBar=lambda: self.messages)
        self.locality = LocalitySearch(adapter, self)
        self.locality.field.setFixedWidth(192)
        row.addWidget(self.locality)
        self.open_file = QPushButton('Añadir capa de referencia…', self)
        self.open_file.clicked.connect(self._choose_file)
        row.addWidget(self.open_file)
        row.addStretch()
        layout.addLayout(row)
        self.methods = QWidget(self)
        modes = QHBoxLayout(self.methods)
        modes.setContentsMargins(0, 0, 0, 0)
        modes.addWidget(QLabel('<b>Punto de cierre</b>'))
        self.pick_button = QPushButton('Con el ratón', self)
        self.coord_button = QPushButton('Coordenadas', self)
        self.point_button = QPushButton('SHP de puntos', self)
        self.pan_button = QPushButton('Desplazar', self)
        self._modes = QButtonGroup(self)
        for button in (self.pick_button, self.coord_button, self.point_button, self.pan_button):
            button.setCheckable(True)
            button.setStyleSheet('QPushButton { padding: 5px 10px; } '
                'QPushButton:checked { background: #126854; color: white; border-radius: 3px; }')
            self._modes.addButton(button)
        for button in (self.pick_button, self.coord_button, self.point_button):
            modes.addWidget(button)
        modes.addStretch()
        self.position_label = QLabel('ETRS89 / UTM 30N', self)
        self.position_label.setMinimumWidth(0)
        self.position_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.position_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        modes.addWidget(self.position_label, 8)
        modes.addWidget(self.pan_button)
        layout.addWidget(self.methods)

        self.entry = QWidget(self)
        inputs = QHBoxLayout(self.entry)
        inputs.setContentsMargins(0, 0, 0, 0)
        self.coordinates = QWidget(self)
        coords = QHBoxLayout(self.coordinates)
        coords.setContentsMargins(0, 0, 0, 0)
        coords.addWidget(QLabel('SRC'))
        self.coord_crs = QgsProjectionSelectionWidget(self)
        self.coord_crs.setCrs(QgsCoordinateReferenceSystem(CRS))
        self.coord_crs.setDialogTitle('Sistema de referencia del punto de cierre')
        self.coord_crs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.coord_crs.setMinimumWidth(170)
        coords.addWidget(self.coord_crs, 2)
        self.x_field, self.y_field = QLineEdit(self), QLineEdit(self)
        self.x_field.setPlaceholderText('X (m)')
        self.y_field.setPlaceholderText('Y (m)')
        for label, field in (('X', self.x_field), ('Y', self.y_field)):
            field.setMinimumWidth(94)
            field.setAccessibleName('Coordenada ' + label)
            field.textChanged.connect(self._clear_preview)
            coords.addWidget(QLabel(label))
            coords.addWidget(field, 1)
        self.coord_crs.crsChanged.connect(self._crs_changed)
        self.x_field.returnPressed.connect(self.y_field.setFocus)
        self.y_field.returnPressed.connect(self._zoom_coordinates)
        inputs.addWidget(self.coordinates, 1)
        self.points = PointSource(self)
        self.points.changed.connect(self._point_changed)
        self.points.error.connect(self._point_error)
        inputs.addWidget(self.points, 1)
        self.zoom_button = QPushButton('Localizar', self)
        self.zoom_button.clicked.connect(self._locate)
        inputs.addWidget(self.zoom_button)
        self.delineate_button = QPushButton('Delinear cuenca', self)
        self.delineate_button.setStyleSheet('QPushButton { background:#126854; color:white; '
            'font-weight:bold; padding:6px 12px; border-radius:3px; } '
            'QPushButton:disabled { background:#c7d5d4; color:#4e605f; }')
        self.delineate_button.clicked.connect(self._delineate_input)
        inputs.addWidget(self.delineate_button)
        layout.addWidget(self.entry)
        layout.addWidget(self.canvas, 1)
        self.instruction = QLabel(self)
        self.instruction.setWordWrap(True)
        layout.addWidget(self.instruction)
        self.review_panel = QWidget(self)
        review = QVBoxLayout(self.review_panel)
        review.setContentsMargins(0, 0, 0, 0)
        self.review_text = QLabel(self.review_panel)
        self.review_text.setWordWrap(True)
        review.addWidget(self.review_text)
        actions = QHBoxLayout()
        self.keep_click_button = QPushButton('Conservar el clic', self.review_panel)
        self.use_channel_button = QPushButton('Usar el cauce cercano', self.review_panel)
        discard = QPushButton('Cancelar elección', self.review_panel)
        self.keep_click_button.clicked.connect(lambda: self._choose_outlet(False))
        self.use_channel_button.clicked.connect(lambda: self._choose_outlet(True))
        discard.clicked.connect(self._dismiss_review)
        for button in (self.keep_click_button, self.use_channel_button, discard):
            actions.addWidget(button)
        actions.addStretch()
        review.addLayout(actions)
        self.review_panel.hide()
        layout.addWidget(self.review_panel)
        self.source_row = QWidget(self)
        sources = QHBoxLayout(self.source_row)
        sources.setContentsMargins(0, 0, 0, 0)
        sources.addWidget(QLabel('Red de drenaje', self))
        self.d8_source = QComboBox(self)
        self.d8_source.setObjectName('HidroCAUMAXD8Source')
        self.d8_source.addItem('Supervisado · 100 → 25 m · Ajustar al cauce', 'supervised')
        self.d8_source.addItem('Oficial MITECO · 25 × 25 m (España)', 'mdd25')
        self.d8_source.addItem('Calcular desde MDT05 · 5 × 5 m', 'mdt5')
        self.d8_source.addItem('Red D8 local · 5 × 5 m o 25 × 25 m', 'local_d8')
        self.d8_source.addItem('Calcular desde MDT25 · 25 × 25 m', 'mdt25')
        sources.addWidget(self.d8_source)
        self.d8_file = QPushButton('Elegir ráster D8…', self)
        self.d8_file.clicked.connect(self._choose_d8_file)
        sources.addWidget(self.d8_file)
        sources.addStretch()
        settings = QgsSettings()
        self._d8_path = settings.value('HidroCAUMAX/continuousD8File', '', type=str)
        source_index = self.d8_source.findData(settings.value('HidroCAUMAX/continuousD8ModeV2', 'supervised', type=str))
        self.d8_source.setCurrentIndex(max(0, source_index))
        self.d8_source.currentIndexChanged.connect(self._source_changed)
        self._source_changed()
        layout.addWidget(self.source_row)
        self.keep_grid = QCheckBox(self)
        self.keep_grid.hide()
        layout.addWidget(self.keep_grid)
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
        self._modes.buttonClicked.connect(self._set_mode)
        self.canvas.xyCoordinates.connect(self._position)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.background.currentIndexChanged.connect(self._change_background)
        self._set_pick(True)
        self._change_background()
        try:
            main = iface.mapCanvas()
            extent = QgsCoordinateTransform(main.mapSettings().destinationCrs(),
                self.canvas.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(main.extent())
            if (extent.isEmpty() or not extent.intersects(QgsRectangle(*PENINSULA))
                    or extent.width() > 2000000 or extent.width() < 5):
                raise ValueError('Extensión vacía')
        except Exception:
            extent = QgsRectangle(*PENINSULA)
        self.canvas.setExtent(extent)
        self.canvas.refresh()
        self.finished.connect(self.dispose)

    def _overview(self):
        self.canvas.setExtent(QgsRectangle(*PENINSULA))
        self.canvas.refresh()

    def show_reference(self, result):
        from .watershed_layers import framed_extent, map_layers
        layers = map_layers(result)
        self._reference = result
        precomputed = result.analysis.diagnostics.get('dem_hydrology', {}).get('precomputed_d8')
        self.keep_grid.setText(f'Conservar MDT de {result.analysis.cell_width:g} m y su red D8')
        self.keep_grid.setChecked(not precomputed)
        self.keep_grid.setVisible(not precomputed)
        self.keep_grid.setToolTip('A 25 o 5 m, se amplía la cobertura si el nuevo cierre lo necesita. '
            'Desmarca esta opción para usar la fuente de drenaje seleccionada.')
        self._set_mode(self._modes.checkedButton())
        self._references.extend(layers)
        self._refresh_layers()
        self.canvas.setExtent(framed_extent(layers[1], self.canvas))
        self.canvas.refresh()
        self.status.setText('La red azul y la divisoria anterior sirven de referencia. Elige el nuevo cierre.')

    def _choose_d8_file(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Red de direcciones Esri D8', self._d8_path,
                                              'Ráster de direcciones (*.tif *.tiff *.vrt *.adf)')
        if path:
            self._d8_path = path
            QgsSettings().setValue('HidroCAUMAX/continuousD8File', path)
            self._source_changed()

    def _source_changed(self, *_):
        mode = self.d8_source.currentData()
        if hasattr(self, 'keep_grid'):
            self.keep_grid.setChecked(False)
        QgsSettings().setValue('HidroCAUMAX/continuousD8ModeV2', mode)
        self.d8_file.setVisible(mode == 'local_d8')
        self.d8_file.setToolTip(self._d8_path or 'Direcciones Esri D8 en su malla nativa, con toda la cabecera.')

    def _set_pick(self, enabled):
        self._set_mode(self.pick_button if enabled else self.pan_button)

    def _set_mode(self, button):
        if self._disposed or self._task is not None:
            return
        button.setChecked(True)
        manual, shape = button is self.coord_button, button is self.point_button
        # Hide the previous set of controls before sizing the new row.
        if not manual:
            self.coordinates.hide()
        if not shape:
            self.points.hide()
        if manual or shape:
            (self.coordinates if manual else self.points).show()
        self.entry.setVisible(manual or shape)
        self.delineate_button.setEnabled(True)
        self.zoom_button.setEnabled(True)
        self.canvas.setMapTool(self._pick_tool if button is self.pick_button else self._pan_tool)
        self._clear_preview()
        self._refresh_layers()
        if manual:
            self.instruction.setText('Indica el SRC y las dos coordenadas. «Localizar» permite comprobar el punto. '
                                     '«Delinear cuenca» usa los valores escritos sin tener que pulsar en el mapa.')
            self.x_field.setFocus()
        elif shape:
            self.instruction.setText('Abre un SHP o elige una capa de QGIS. Selecciona un punto y pulsa '
                                     '«Delinear cuenca» para usar su posición exacta.')
            self._point_changed()
        elif button is self.pick_button:
            self.instruction.setText('Acércate con la rueda y haz clic en el punto de cierre. '
                'Al terminar el cálculo D8 se abrirá Análisis de cuenca. Allí podrás cambiar el MDT '
                'y usar la misma divisoria en Satélite e Hidrograma.')
            self.status.setText('Esperando un clic en el mapa.')
        else:
            self.instruction.setText('Arrastra para desplazarte y usa la rueda para acercarte. '
                                     'Vuelve a «Con el ratón» para elegir el cierre.')
            self.status.setText('Desplazamiento activo.')

    def _position(self, point):
        if (self._task is None and self._review is None and not self._disposed
                and not self.entry.isVisible()):
            self.position_label.setText(f'X {point.x():.2f}   Y {point.y():.2f}   ·   EPSG:25830')

    def _crs_changed(self, crs):
        self.x_field.setPlaceholderText('Longitud (°)' if crs.isGeographic() else 'X')
        self.y_field.setPlaceholderText('Latitud (°)' if crs.isGeographic() else 'Y')
        self._clear_preview()

    def _clear_preview(self, *_):
        if not self._disposed and self._task is None and self._review is None:
            if self._marker is not None:
                self._marker.hide()
            self.position_label.setText('ETRS89 / UTM 30N')
            self.status.clear()

    def _point_error(self, message):
        if not self._disposed and self._task is None:
            self._clear_preview()
            if self.point_button.isChecked():
                self.delineate_button.setEnabled(False)
                self.zoom_button.setEnabled(False)
            self.status.setText(message)

    def _point_changed(self):
        if (self._disposed or self._task is not None or self._review is not None
                or not self.point_button.isChecked()):
            return
        self._refresh_layers()
        self._clear_preview()
        self.delineate_button.setEnabled(self._locate())
        self.zoom_button.setEnabled(self.delineate_button.isEnabled())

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
        layer = self.points.layers.currentLayer() if self.point_button.isChecked() else None
        self.canvas.setLayers(([layer] if layer is not None else []) +
                              self._references + ([self._base] if self._base is not None else []))
        self.canvas.refresh()

    def _coordinates(self):
        return read_coordinates(self.x_field.text(), self.y_field.text(), self.coord_crs.crs(),
                                self.canvas.mapSettings().destinationCrs())

    def _input_point(self):
        if self.point_button.isChecked():
            return self.points.point(self.canvas.mapSettings().destinationCrs())
        return self._coordinates()

    def _preview(self, point):
        if not QgsRectangle(*PENINSULA).contains(point):
            raise ValueError('El cierre queda fuera del ámbito peninsular. Comprueba el SRC y el orden X, Y.')
        x, y = point.x(), point.y()
        self._mark(point)
        self.canvas.setExtent(QgsRectangle(x-750, y-750, x+750, y+750))
        self.canvas.refresh()
        self.status.setText('Punto localizado. Pulsa «Delinear cuenca» para calcular la divisoria.')

    def _locate(self, *_):
        try:
            self._preview(self._input_point())
            return True
        except (ValueError, RuntimeError) as error:
            self._point_error(str(error))
            return False

    def _zoom_coordinates(self, *_):
        try:
            self._preview(self._coordinates())
        except (ValueError, RuntimeError) as error:
            self._point_error(str(error))

    def _delineate_input(self, *_):
        if self._disposed or self._task is not None:
            return
        try:
            point = self._input_point()
            self._preview(point)
        except (ValueError, RuntimeError) as error:
            self._point_error(str(error))
            return
        self._start(point)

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
        check_shp_projection(path)
        layer = QgsVectorLayer(str(path), name, 'ogr')
        if layer.isValid() and layer.geometryType() == QgsWkbTypes.PointGeometry:
            self._set_mode(self.point_button)
            self.points.use_layer(layer)
            return
        if not layer.isValid():
            layer = QgsRasterLayer(str(path), name, 'gdal')
        if not layer.isValid() or not layer.crs().isValid():
            raise ValueError('No se puede abrir la capa o no tiene un CRS válido.')
        extent = QgsCoordinateTransform(layer.crs(), self.canvas.mapSettings().destinationCrs(),
                                        QgsProject.instance()).transformBoundingBox(layer.extent())
        if extent.isEmpty():
            centre = extent.center()
            extent = QgsRectangle(centre.x()-250, centre.y()-250, centre.x()+250, centre.y()+250)
        else:
            extent.scale(1.12)
        self._set_pick(True)
        self._references.insert(0, layer)
        self._refresh_layers()
        self.canvas.setExtent(extent)
        self.canvas.refresh()
        self.status.setText('Capa localizada. Haz clic para elegir el cierre.')

    def _click(self, point, button):
        if (self._disposed or self._task is not None or self._review is not None
                or button != Qt.LeftButton or not self.pick_button.isChecked()):
            return
        self._start(point)

    def _mark(self, point):
        if self._marker is None:
            self._marker = QgsVertexMarker(self.canvas)
            self._marker.setColor(QColor('#fa341c'))
            self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
            self._marker.setIconSize(17)
            self._marker.setPenWidth(3)
        self._marker.setCenter(QgsPointXY(point))
        self._marker.show()
        self.position_label.setText(f'X {point.x():.3f}   Y {point.y():.3f}   ·   EPSG:25830')

    def _busy(self, busy):
        for control in (self.entry, self.methods, self.keep_grid, self.open_file, self.source_row):
            control.setEnabled(not busy and self._review is None)
        self.cancel_button.setEnabled(busy)
        self.progress.setVisible(busy)

    def _start(self, point, *, suggest_outlet=True, review=None, resume=None):
        x, y = float(point.x()), float(point.y())
        if not all(math.isfinite(v) for v in (x, y)) or not QgsRectangle(*PENINSULA).contains(point):
            self.status.setText('Elige un punto de cierre en el ámbito peninsular.')
            return
        mode = self.d8_source.currentData()
        if mode == 'local_d8' and not Path(self._d8_path).is_file():
            self.status.setText('Elige primero el ráster local de direcciones D8.')
            return
        self._picked = (x, y)
        if not self.coord_button.isChecked():
            self.coord_crs.setCrs(QgsCoordinateReferenceSystem(CRS))
            self.x_field.setText(repr(x))
            self.y_field.setText(repr(y))
        self._mark(point)
        try:
            directory = (resume.directory if resume else
                         results_directory('DelineadoCuenca', uuid4().hex[:12], create=True))
            task = self._task = FreeBasinTask(x, y, directory, self._completed, standalone=True,
                reference=self._reference if self.keep_grid.isChecked() else None,
                source=mode, d8_path=self._d8_path if mode == 'local_d8' else None,
                suggest_outlet=suggest_outlet and mode != 'supervised',
                session=resume.session if resume else None)
            task.review = review
            task.progress_text.connect(self._progress)
            self.progress.setValue(0)
            self._busy(True)
            self.status.setText('Delineando el punto seleccionado…')
            if not QgsApplication.taskManager().addTask(task):
                raise RuntimeError('No se pudo iniciar el cálculo de la cuenca.')
        except Exception as error:
            self._task = None
            self._busy(False)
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
        self._busy(False)
        if task.isCanceled():
            self.status.setText('Cálculo cancelado. Selecciona de nuevo el cierre.')
            return
        if getattr(task, 'network', None) is not None:
            from .supervised_outlet_dialog import choose_outlet
            chosen = choose_outlet(task.network, self)
            if self._disposed:
                return
            if chosen is None:
                self.status.setText('Ajuste cancelado. Elige otro punto de cierre.')
                return
            task.session.chosen = chosen
            self._start(QgsPointXY(task.x, task.y), resume=task)
            return
        if task.choice is not None:
            self._show_review(task, task.choice.suggestion, task.choice.original_area_m2)
            return
        if not success:
            message = task.error or 'No se pudo delinear la cuenca.'
            previous = task.review
            if previous is not None:
                self._show_review(*previous)
            self.status.setText(message)
            return
        suggestion = getattr(task.result, 'outlet_suggestion', None)
        if task.suggest_outlet and suggestion is not None:
            analysis = task.result.analysis
            crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
            transform = QgsCoordinateTransform(crs, self.canvas.destinationCrs(), QgsProject.instance())
            point = transform.transform(QgsPointXY(suggestion.x, suggestion.y))
            suggestion = replace(suggestion, x=point.x(), y=point.y())
            self._show_review(task, suggestion, analysis.area_m2)
            return
        result = task.result
        if task.review is not None:
            original, suggestion, area_m2 = task.review
            if (task.x, task.y) == (suggestion.x, suggestion.y):
                analysis = result.analysis
                diagnostics = dict(analysis.diagnostics, outlet_choice={
                    'original': [original.x, original.y], 'chosen': [suggestion.x, suggestion.y],
                    'crs': CRS, 'distance_m': suggestion.distance_m, 'original_area_m2': area_m2,
                })
                analysis = replace(analysis, diagnostics=diagnostics, notes=(*analysis.notes,
                    f'Cierre elegido en el cauce D8 a {suggestion.distance_m:.0f} m del clic original.'))
                result = replace(result, terrain=replace(result.terrain, analysis=analysis))
        self._open_result(result)

    def _open_result(self, result):
        self.progress.setValue(100)
        try:
            self.on_result(result)
        except Exception as error:
            self.status.setText('No se ha podido abrir el análisis: ' + str(error))
            return
        self.accept()

    def _show_review(self, task, suggestion, original_area_m2):
        self._review = (task, suggestion, original_area_m2)
        original = QgsPointXY(task.x, task.y)
        proposed = QgsPointXY(suggestion.x, suggestion.y)
        self._mark(original)
        marker = QgsVertexMarker(self.canvas)
        marker.setColor(QColor('#075ba7'))
        marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
        marker.setIconSize(17)
        marker.setPenWidth(3)
        marker.setCenter(proposed)
        line = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        line.setColor(QColor('#075ba7'))
        line.setLineStyle(Qt.DashLine)
        line.setWidth(2)
        line.setToGeometry(QgsGeometry.fromPolylineXY([original, proposed]), None)
        self._comparison = (marker, line)
        candidate = f'{suggestion.area_m2/1e6:.3f}'.replace('.', ',')
        original_area = (f'{original_area_m2:,.0f} m²' if original_area_m2 < 10000
                         else f'{original_area_m2/1e6:.3f} km²').replace(',', ' ').replace('.', ',')
        self.review_text.setText(
            f'<b style="color:#a72917">Cruz roja</b> · Clic exacto: {original_area}. '
            f'<b style="color:#075ba7">Círculo azul</b> · Cauce a {suggestion.distance_m:.0f} m. '
            f'Aportación estimada en la zona comprobada: {candidate} km² o más.')
        self.review_panel.show()
        extent = self.canvas.extent()
        if (not extent.contains(original) or not extent.contains(proposed)
                or suggestion.distance_m < 40*self.canvas.mapUnitsPerPixel()):
            extent = QgsRectangle(original, proposed)
            extent.grow(max(25., suggestion.distance_m))
            self.canvas.setExtent(extent)
            self.canvas.refresh()
        self.canvas.setMapTool(self._pan_tool)
        self._busy(False)
        self.status.setText('Compara los dos puntos y elige el cierre.')

    def _dismiss_review(self):
        for item in self._comparison:
            self.canvas.scene().removeItem(item)
        self._comparison = ()
        self._review = None
        self.review_panel.hide()
        if not self._disposed:
            self._set_mode(self._modes.checkedButton())
            self._busy(False)
            self.status.setText('Elige un punto de cierre en el mapa.')

    def _choose_outlet(self, use_channel):
        review = self._review
        if review is None:
            return
        task, suggestion, _ = review
        self._dismiss_review()
        if not use_channel and task.result is not None:
            self._open_result(task.result)
            return
        point = QgsPointXY(suggestion.x, suggestion.y) if use_channel else QgsPointXY(task.x, task.y)
        self._start(point, suggest_outlet=False, review=review if use_channel else None)

    def dispose(self, *_):
        if self._disposed:
            return
        self._disposed = True
        self._dismiss_review()
        self.locality.dispose()
        if self._task is not None:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        self.canvas.stopRendering()
        self.canvas.setLayers([])
        self.points.dispose()
        self._references.clear()
        self._base = None
