"""Pick an arbitrary watershed outlet on the internal map or QGIS's canvas."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QEvent, QPoint, QSignalBlocker, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon
from qgis.PyQt.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog,
                                 QHBoxLayout, QLabel, QLineEdit, QPushButton, QProgressBar,
                                 QSizePolicy, QSpinBox, QStyle, QStyleOptionComboBox, QToolButton,
                                 QVBoxLayout, QWidget)
from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsSettings,
                       QgsCoordinateTransform, QgsCsException, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsTask, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import (QgsMapCanvas, QgsMapToolEmitPoint, QgsMapToolPan, QgsMessageBar,
                      QgsProjectionSelectionWidget, QgsRubberBand, QgsVertexMarker)

from .continuous_d8_outlet import OutletChoiceRequired
from .free_basin import build_free_basin
from .supervised_outlet import ReviewNeeded, ReviewSession
from .free_basin_points import PointSource, check_shp_projection, read_coordinates, to_map_point
from .free_basin_project_map import ProjectOutletTool, ProjectPickerLayers, google_basemap
from .locality_search import LocalitySearch
from .native_dialog_resize import _visible_frame
from .outlet_cartography import CLASSIFICATION_OPTIONS, RELIEF_SOURCES
from .outlet_sentinel import (SENTINEL_FIRST_DAY, SENTINEL_KEY, SENTINEL_LABEL,
                              SENTINEL_MAX_SEARCH_DAYS, SENTINEL_SEARCH_DAYS)
from .storage_layout import results_directory
from .terrain_fallback import FALLBACK_MESSAGE, FALLBACK_UNAVAILABLE, RELIEF_KEY

CRS = 'EPSG:25830'
PENINSULA = (-90000, 3930000, 1090000, 4900000)
BASEMAPS = (('Google Terrain', 'p'), ('Google Road', 'm'),
            ('Google Hybrid', 'y'), ('Google Satellite', 's'), ('Sin fondo', ''))

PROJECT_BASEMAPS = (('Capas de GIS', None), ('Google Satellite', 's'), ('Google Terrain', 'p'),
                    ('Google Hybrid', 'y'), ('Google Road', 'm'),
                    *((label, key) for key, (label, _) in RELIEF_SOURCES.items()),
                    (SENTINEL_LABEL, SENTINEL_KEY))
D8_CHOICES = (
    ('Supervisado · Resolución adaptativa', 'supervised'),
    ('Oficial MITECO · 25 × 25 m (España)', 'mdd25'),
    ('Cuencas pequeñas, a partir de MDT05', 'mdt5'),
)
ICON_DIR = Path(__file__).parent / 'assets' / 'outlet'
_OUTLET_INSTRUCTION = 'Ubica el punto de cierre con el ratón, por las coordenadas o cargando shape-punto.'
_PAN_INSTRUCTION = 'Desplazamiento activo. Pulsa el botón "Con el ratón" para marcar el cierre'


def picker_icon(name):
    return QIcon(str(ICON_DIR / (name + '.svg')))


class FreeBasinTask(QgsTask):
    progress_text = pyqtSignal(str, float)

    def __init__(self, x, y, directory, callback, *, standalone=False, reference=None,
                 source='mdt25', d8_path=None, suggest_outlet=False, session=None, persist_vectors=True):
        super().__init__('HidroCAUMAX · Cuenca hidrográfica', QgsTask.CanCancel)
        self.standalone = standalone
        self.persist_vectors = persist_vectors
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
                                          review_session=self.session, persist_vectors=self.persist_vectors)
            elif self.standalone and precomputed:
                from .continuous_d8 import delineate
                self.result = delineate(self.x, self.y, self.directory, self.isCanceled, progress,
                                        d8_path=self.d8_path, suggest_outlet=self.suggest_outlet,
                                        persist_vectors=self.persist_vectors)
            elif self.standalone:
                from .free_basin_products import delineate
                self.result = delineate(self.x, self.y, self.directory, self.isCanceled, progress,
                                        step=5. if self.source == 'mdt5' else 25.,
                                        review_session=self.session, persist_vectors=self.persist_vectors)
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

    def __init__(self, iface, on_result, parent=None, *, project_canvas=False, on_clear=None, on_analysis=None):
        super().__init__(parent or iface.mainWindow())
        self.iface, self.on_result = iface, on_result
        self.on_clear = on_clear
        self.on_analysis = on_analysis
        self.clear_delineation_button = None
        self.analysis_button = None
        self._analysis_available = False
        self.project_canvas = project_canvas
        self._project_window = iface.mainWindow() if project_canvas else None
        self.working_crs = QgsCoordinateReferenceSystem(CRS)
        self.setObjectName('HidroCAUMAXDelineadoCuenca')
        self.setWindowTitle('HidroCAUMAX · Cuenca delineado' if project_canvas
                            else 'HidroCAUMAX · Cuenca hidrográfica')
        self.setAttribute(Qt.WA_DeleteOnClose)
        if not project_canvas:
            self.resize(960, 680)
        self._task = None
        self._disposed = False
        self._base = None
        self._references = []
        self._reference = None
        self._marker = None
        self._marked_point = None
        self._picked = None
        self._review = None
        self._supervised_review = None
        self._comparison = ()
        self._previous_tool = None
        self._classification_generation = 0
        self._classification_ready = False
        self._sentinel_generation = 0
        if project_canvas:
            self._geometry_timer = QTimer(self)
            self._geometry_timer.setSingleShot(True)
            self._geometry_timer.timeout.connect(self._align_project_dialog)
        layout = QVBoxLayout(self)
        if project_canvas:
            layout.setContentsMargins(10,8,10,8)
            layout.setSpacing(5)
        self.messages = QgsMessageBar(self)
        layout.addWidget(self.messages)
        if project_canvas:
            step_one = self._add_step(layout, 1, 'Localiza en el mapa principal de QGIS el sector de estudio.')
        row = QHBoxLayout()
        if project_canvas:
            row.setSpacing(4)
        row.addWidget(QLabel('Fondo'))
        self.background = QComboBox(self)
        for label, style in PROJECT_BASEMAPS if project_canvas else BASEMAPS:
            self.background.addItem(label, style)
        row.addWidget(self.background)
        overview = QPushButton('Vista inicial' if project_canvas else 'Península', self)
        overview.clicked.connect(self._overview)
        if project_canvas:
            self.classification = QComboBox(self)
            self.classification.setAccessibleName('Clasificación Cuencas')
            self.classification.setToolTip('Clasificación oficial Pfafstetter modificada · WMS del MITECO')
            for label, keys in CLASSIFICATION_OPTIONS:
                self.classification.addItem(label, keys)
            self.classification.setCurrentIndex(self.classification.findData(()))
            classification_label = self._add_label_icon(row, 'espana', 'Clasificación Cuencas', 17)
            classification_label.setWordWrap(True)
            row.addWidget(self.classification)
            self.classification.currentIndexChanged.connect(self._queue_classification)
        else:
            row.addWidget(overview)
        self.canvas = iface.mapCanvas() if project_canvas else QgsMapCanvas(self)
        self._project_map = ProjectPickerLayers(self.canvas, self._terrain_status) if project_canvas else None
        if not project_canvas:
            self.canvas.setCanvasColor(QColor('#f2f4f4'))
            self.canvas.setDestinationCrs(self.working_crs)
        # CartoCiudad navigates on the same canvas where the outlet is picked.
        adapter = SimpleNamespace(mapCanvas=lambda: self.canvas, messageBar=lambda: self.messages)
        self.locality = LocalitySearch(adapter, self)
        self.locality.field.setFixedWidth(96 if project_canvas else 192)
        row.addWidget(self.locality)
        self.open_file = None
        if project_canvas:
            crs_label = QLabel('EPSG:25830-ETRS89/UTM30N', self)
            crs_label.setWordWrap(True)
            row.addWidget(crs_label)
        else:
            self.open_file = QPushButton('Añadir capa de referencia…', self)
            self.open_file.clicked.connect(self._choose_file)
            row.addWidget(self.open_file)
        row.addStretch()
        layout.addLayout(row)
        if project_canvas:
            self.sentinel_date_row = self._date_controls()
            layout.addWidget(self.sentinel_date_row)
            self._outlet_step = self._add_step(layout, 2, _OUTLET_INSTRUCTION)
            self._outlet_step.setWordWrap(True)
        self.methods = QWidget(self)
        modes = QHBoxLayout(self.methods)
        modes.setContentsMargins(0, 0, 0, 0)
        if project_canvas:
            label = self._add_label_icon(modes, 'cierre', 'Punto de\ncierre', 21, icon_first=False)
            label.setAccessibleName('Punto de cierre')
            label.setStyleSheet('color: black; font-weight: normal;')
        else:
            modes.addWidget(QLabel('<b>Punto de cierre</b>'))
        self.pick_button = QPushButton('Con el ratón', self)
        self.coord_button = QPushButton('Coordenadas', self)
        self.point_button = QPushButton('SHP punto' if project_canvas else 'SHP de puntos', self)
        self.pan_button = QPushButton('Desplazar', self)
        self._modes = QButtonGroup(self)
        outlet_buttons = (self.pick_button, self.coord_button, self.point_button)
        for button in (*outlet_buttons, self.pan_button):
            button.setCheckable(True)
            button.setStyleSheet('QPushButton { padding: 5px 10px; } '
                'QPushButton:checked { background: #126854; color: white; border-radius: 3px; }')
            self._modes.addButton(button)
        for button in outlet_buttons:
            modes.addWidget(button)
        self.position_label = QLabel('X\u00a0—  Y\u00a0—' if project_canvas else 'ETRS89 / UTM 30N', self)
        if project_canvas:
            for button, icon in ((self.pick_button, 'raton'), (self.coord_button, 'coord'),
                                 (self.point_button, 'shp'), (self.pan_button, 'mano')):
                button.setIcon(picker_icon(icon))
                button.setIconSize(QSize(18,18))
                button.setStyleSheet('QPushButton { padding: 5px 8px; } '
                    'QPushButton:checked { background: #d7eee8; color: #155e54; border-radius: 3px; }')
            for button in outlet_buttons:
                height = round(round(button.sizeHint().height() * .9) * .95)
                button.setStyleSheet(
                    'QPushButton { padding: 2px 8px; background: #256247; color: #fff; '
                    'border: 1px solid #1e523b; border-radius: 3px; } '
                    'QPushButton:hover { background: #2e7152; } '
                    'QPushButton:checked, QPushButton:pressed { background: #10432e; border-color: #52a67a; } '
                    'QPushButton:focus { border-color: #8cdfae; } '
                    'QPushButton:disabled { background: #647d70; color: #e2e8e4; border-color: #647d70; }')
                button.setFixedHeight(round(height * .95))
            self.pan_button.setToolTip('Desplazar el mapa principal (Esc)')
            overview.setIcon(picker_icon('vista-inicial'))
            overview.setIconSize(QSize(18,18))
            overview.setToolTip('Encuadrar España peninsular')
            self.position_label.setWordWrap(True)
            self.position_label.setMinimumWidth(self.fontMetrics().horizontalAdvance('Y 8888888,88') + 8)
            modes.addWidget(self.position_label)
            modes.addStretch()
            layout.addWidget(self.methods)
            navigation = QHBoxLayout()
            navigation.setContentsMargins(0,0,0,0)
            navigation.addSpacing(modes.itemAt(0).sizeHint().width()+modes.itemAt(1).sizeHint().width()+2*modes.spacing())
            navigation.addWidget(self.pan_button)
            navigation.addWidget(overview)
            clear = self.clear_delineation_button = QPushButton('Borrar', self)
            clear.setIcon(picker_icon('borrar-delineado'))
            clear.setIconSize(overview.iconSize())
            clear.setFixedHeight(overview.sizeHint().height())
            clear.setToolTip('Quitar el delineado y elegir otro cierre sin cambiar la vista del mapa')
            clear.setEnabled(callable(self.on_clear))
            clear.clicked.connect(self._request_clear)
            navigation.addWidget(clear)
            analysis = self.analysis_button = QPushButton('Análisis Cuenca', self)
            analysis.setFixedHeight(clear.height())
            analysis.setToolTip('Abrir el análisis de la cuenca delineada')
            analysis.setEnabled(False)
            analysis.clicked.connect(self._request_analysis)
            navigation.addWidget(analysis)
            navigation.addStretch()
            layout.addLayout(navigation)
        else:
            modes.addStretch()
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
        if not project_canvas:
            layout.addWidget(self.canvas, 1)
        self.instruction = QLabel(self)
        self.instruction.setWordWrap(True)
        self.instruction.setVisible(not project_canvas)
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
        source_label = QLabel('MDT de base' if project_canvas else 'Red de drenaje', self)
        sources.addWidget(source_label)
        self.d8_source = QComboBox(self)
        self.d8_source.setObjectName('HidroCAUMAXD8Source')
        for label, key in D8_CHOICES:
            if project_canvas:
                self.d8_source.addItem(picker_icon(f'd8-{key}'), label, key)
            else:
                self.d8_source.addItem(label, key)
        if not project_canvas:
            self.d8_source.addItem('Red D8 local · 5 × 5 m o 25 × 25 m', 'local_d8')
            self.d8_source.addItem('Calcular desde MDT25 · 25 × 25 m', 'mdt25')
        sources.addWidget(self.d8_source)
        if project_canvas:
            source_label.setBuddy(self.d8_source)
            self.d8_source.setAccessibleName(source_label.text())
            self.d8_source.setIconSize(QSize(17, 17))
            self.d8_source.setFixedHeight(round(self.d8_source.sizeHint().height() * .95))
            self.d8_help = QToolButton(self.source_row)
            self.d8_help.setObjectName('HidroCAUMAXAyudaD8')
            self.d8_help.setIcon(picker_icon('d8-info'))
            self.d8_help.setIconSize(QSize(18, 18))
            self.d8_help.setAutoRaise(True)
            self.d8_help.setAccessibleName('Ayuda del MDT de base')
            self.d8_help.setToolTip('Comparar las opciones de MDT de base')
            self.d8_help.clicked.connect(self._show_d8_help)
            sources.addWidget(self.d8_help)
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
        if not project_canvas:
            layout.addWidget(self.source_row)
        self.keep_grid = QCheckBox(self)
        self.keep_grid.hide()
        layout.addWidget(self.keep_grid)
        self.attribution = QLabel('Mapas © Google y sus proveedores · Búsqueda CartoCiudad (IGN)', self)
        layout.addWidget(self.attribution)
        bottom = QHBoxLayout()
        self.status = QLabel('Esperando un clic en el mapa.', self)
        self.status.setWordWrap(True)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 100)
        self.progress.hide()
        if project_canvas:
            progress_row = QHBoxLayout()
            progress_row.addWidget(self.status, 1)
            progress_row.addWidget(self.progress)
            layout.addLayout(progress_row)
            bottom.addWidget(self.source_row, 1)
        else:
            bottom.addWidget(self.status, 1)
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
        self._pick_tool = ProjectOutletTool(self.canvas) if project_canvas else QgsMapToolEmitPoint(self.canvas)
        self._pick_tool.canvasClicked.connect(self._click)
        self._modes.buttonClicked.connect(self._set_mode)
        self.canvas.xyCoordinates.connect(self._position)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.background.currentIndexChanged.connect(self._change_background)
        if project_canvas:
            self._pick_tool.escape_pressed.connect(self._escape_to_pan)
            self.canvas.mapToolSet.connect(self._tool_changed)
            self.canvas.destinationCrsChanged.connect(self._redraw_markers)
            QgsProject.instance().aboutToBeCleared.connect(self.reject)
        self._set_pick(not project_canvas)
        self._change_background()
        if not project_canvas:
            self._initial_extent()
        else:
            step_one.setWordWrap(True)
            self._fit_project_dropdowns()
            width = layout.minimumSize().width()
            self.resize(width, layout.totalHeightForWidth(width))
            self.background.currentTextChanged.connect(self._fit_project_dropdowns)
            self.classification.currentTextChanged.connect(self._fit_project_dropdowns)
            self.installEventFilter(self)
            self._project_window.installEventFilter(self)
        self.finished.connect(self.dispose)

    def _add_step(self, layout, number, instruction):
        row = QHBoxLayout()
        row.setSpacing(4)
        row.addWidget(QLabel(f'<b>Paso {number}.</b>', self), 0, Qt.AlignTop)
        text = QLabel(instruction, self)
        row.addWidget(text, 1)
        layout.addLayout(row)
        return text

    def _add_label_icon(self, layout, icon, text, size, *, icon_first=True):
        label = QLabel(text,self)
        glyph = QLabel(self)
        glyph.setPixmap(picker_icon(icon).pixmap(QSize(size,size)))
        for widget in (glyph,label) if icon_first else (label,glyph):
            layout.addWidget(widget)
        return label

    def _date_controls(self):
        controls = QWidget(self)
        row = QHBoxLayout(controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        label = QLabel('Fecha final', controls)
        today = QDate.currentDate()
        self.sentinel_date = QDateEdit(today.addDays(-1), controls)
        self.sentinel_date.setObjectName('HidroCAUMAXFechaSentinel2')
        self.sentinel_date.setAccessibleName('Fecha final Sentinel-2')
        self.sentinel_date.setToolTip('Último día incluido en la búsqueda de imágenes Sentinel-2.')
        self.sentinel_date.setDisplayFormat('dd/MM/yyyy')
        self.sentinel_date.setDateRange(QDate(SENTINEL_FIRST_DAY.year, SENTINEL_FIRST_DAY.month,
                                             SENTINEL_FIRST_DAY.day), today)
        self.sentinel_date.setCalendarPopup(True)
        self.sentinel_date.setKeyboardTracking(False)
        self.sentinel_date.dateChanged.connect(self._change_sentinel_search)
        label.setBuddy(self.sentinel_date)
        duration = QLabel('Días de búsqueda', controls)
        self.sentinel_days = QSpinBox(controls)
        self.sentinel_days.setObjectName('HidroCAUMAXDiasSentinel2')
        self.sentinel_days.setAccessibleName(duration.text())
        self.sentinel_days.setRange(1, SENTINEL_MAX_SEARCH_DAYS)
        self.sentinel_days.setValue(SENTINEL_SEARCH_DAYS)
        self.sentinel_days.setKeyboardTracking(False)
        self.sentinel_days.valueChanged.connect(self._change_sentinel_search)
        duration.setBuddy(self.sentinel_days)
        image = QLabel('Imagen', controls)
        self.sentinel_images = QComboBox(controls)
        self.sentinel_images.setObjectName('HidroCAUMAXImagenSentinel2')
        self.sentinel_images.setAccessibleName('Imagen Sentinel-2')
        self.sentinel_images.setPlaceholderText('—')
        self.sentinel_images.setEnabled(False)
        self.sentinel_images.currentIndexChanged.connect(self._change_sentinel_image)
        image.setBuddy(self.sentinel_images)
        self.sentinel_notice = QLabel(controls)
        self.sentinel_notice.setTextFormat(Qt.PlainText)
        for widget in (label, self.sentinel_date, duration, self.sentinel_days,
                       image, self.sentinel_images, self.sentinel_notice):
            row.addWidget(widget)
        row.addStretch()
        controls.hide()
        return controls

    def showEvent(self, event):
        super().showEvent(event)
        if self.project_canvas:
            self._queue_project_geometry(0)
            # Windows may report the final visible frame after Show.
            if QApplication.platformName() == 'windows':
                QTimer.singleShot(120, self._queue_project_geometry)
            if not self._classification_ready:
                self._classification_ready = True
                self._queue_classification()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self:
            if kind in (QEvent.FontChange, QEvent.StyleChange):
                self._fit_project_dropdowns()
            elif kind == QEvent.LayoutRequest:
                self._queue_project_geometry()
        elif watched is self._project_window and kind in (QEvent.Move, QEvent.Resize, QEvent.Show,
                                                           QEvent.WindowStateChange):
            self._queue_project_geometry()
        return super().eventFilter(watched, event)

    def _queue_project_geometry(self, delay=25):
        if not self._disposed and self.isVisible():
            self._geometry_timer.start(delay)

    def _fit_project_dropdowns(self, *_):
        samples = ((self.background, self.background.currentText()),
                   (self.classification, self.classification.currentText()),
                   (self.sentinel_images, '88/88/8888'))
        for combo, sample in samples:
            option = QStyleOptionComboBox()
            combo.initStyleOption(option)
            metrics = combo.fontMetrics()
            style = combo.style()
            text = QSize(metrics.horizontalAdvance(sample) + 6, metrics.height())
            combo.setFixedWidth(style.sizeFromContents(QStyle.CT_ComboBox, option, text, combo).width())
            widest = max((metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())),
                         default=text.width())
            combo.view().setMinimumWidth(max(combo.width(), widest + 16))
        self.layout().invalidate()
        self._queue_project_geometry()

    def _align_project_dialog(self):
        window = self._project_window
        if (self._disposed or not self.isVisible() or self.isMinimized() or sip.isdeleted(window)
                or not window.isVisible() or window.isMinimized()):
            return
        layout = self.layout()
        layout.activate()
        width = layout.minimumSize().width()
        height = max(layout.minimumSize().height(), layout.totalHeightForWidth(width))
        size = QSize(width, height)
        if self.size() != size:
            self.resize(size)
            if QApplication.platformName() == 'windows':
                self._queue_project_geometry(30)
        corner = QPoint(_visible_frame(window).right(), window.mapToGlobal(QPoint()).y())
        frame = _visible_frame(self)
        screen = QApplication.screenAt(corner) or window.screen() or QApplication.primaryScreen()
        right, top = corner.x(), corner.y()
        if screen is not None:
            available = screen.availableGeometry()
            right = max(available.left() + frame.width() - 1, min(right, available.right()))
            top = max(available.top(), min(top, available.bottom() - frame.height() + 1))
        origin = QPoint(right - frame.width() + 1, top)
        if origin != frame.topLeft():
            self.move(self.pos() + origin - frame.topLeft())

    def _queue_classification(self, *_):
        self._classification_generation += 1
        generation = self._classification_generation
        QTimer.singleShot(0,lambda: self._apply_classification(generation))

    def _apply_classification(self, generation):
        def cancelled():
            return self._disposed or generation != self._classification_generation
        if cancelled():
            return
        keys = self.classification.currentData()
        try:
            self._project_map.set_classification(keys,cancelled)
        except ValueError as error:
            if not cancelled():
                self.messages.pushWarning('Clasificación Cuencas',str(error))

    def keyPressEvent(self,event):
        if self.project_canvas and event.key()==Qt.Key_Escape:
            self._escape_to_pan()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _escape_to_pan(self):
        if not self.busy:
            self._set_pick(False)

    @property
    def busy(self):
        return self._task is not None or self._review is not None or self._supervised_review is not None

    def _request_clear(self):
        if not self._disposed and not self.busy and callable(self.on_clear):
            self.on_clear()

    def set_analysis_available(self, available):
        self._analysis_available = available
        if self.analysis_button is not None:
            self.analysis_button.setEnabled(available and not self.busy)

    def _request_analysis(self):
        if (not self._disposed and not self.busy and callable(self.on_analysis)
                and self.on_analysis()):
            self._leave_for_analysis()

    def reset_delineation(self):
        """Return to pan after the plugin clears the basin, preserving the map and input layers."""
        if self._disposed or self.busy or not self.project_canvas:
            return False
        self._reference = self._picked = self._marked_point = None
        self.keep_grid.setChecked(False)
        self.keep_grid.hide()
        self.keep_grid.setText('')
        self.keep_grid.setToolTip('')
        if self._marker is not None:
            if not sip.isdeleted(self._marker):
                self.canvas.scene().removeItem(self._marker)
            self._marker = None
        self.review_panel.hide()
        self.review_text.clear()
        self.progress.reset()
        self.x_field.clear()
        self.y_field.clear()
        self.coord_crs.setCrs(self.working_crs)
        self._set_mode(self.pan_button)
        return True

    def _initial_extent(self):
        try:
            main = self.iface.mapCanvas()
            extent = QgsCoordinateTransform(main.mapSettings().destinationCrs(),
                self.canvas.mapSettings().destinationCrs(), QgsProject.instance()).transformBoundingBox(main.extent())
            if (extent.isEmpty() or not extent.intersects(QgsRectangle(*PENINSULA))
                    or extent.width() > 2000000 or extent.width() < 5):
                raise ValueError('Extensión vacía')
        except Exception:
            extent = QgsRectangle(*PENINSULA)
        self.canvas.setExtent(extent)
        self.canvas.refresh()

    def _overview(self):
        try:
            self._frame(QgsRectangle(*PENINSULA), self.working_crs)
        except QgsCsException:
            self._set_status('No se pudo encuadrar la Península en el SRC de QGIS.')

    def _frame(self, extent, crs):
        transform = QgsCoordinateTransform(crs, self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
        self.canvas.setExtent(transform.transformBoundingBox(extent))
        self.canvas.refresh()

    def show_reference(self, result):
        self._reference = result
        can_keep_grid = self._can_keep_reference_grid()
        self.keep_grid.setText(f'Conservar MDT de {result.analysis.cell_width:g} m y su red D8')
        self.keep_grid.setChecked(can_keep_grid)
        self.keep_grid.setVisible(can_keep_grid)
        self.keep_grid.setToolTip('Reutiliza el MDT y sus direcciones D8. '
                                  'La cobertura se amplía si el nuevo cierre lo necesita y hay datos.')
        self._set_mode(self._modes.checkedButton())
        if self.project_canvas:
            self._set_status('Elige el nuevo punto de cierre.')
            return
        from .watershed_layers import map_layers
        self._references.extend(map_layers(result))
        self._refresh_layers()
        self._set_status('La red azul y la divisoria anterior sirven de referencia. Elige el nuevo cierre.')

    def _can_keep_reference_grid(self):
        if self._reference is None:
            return False
        analysis = self._reference.analysis
        if analysis.diagnostics.get('dem_hydrology', {}).get('precomputed_d8'):
            return False
        return (not self.project_canvas
                or (self.d8_source.currentData() == 'mdt5'
                    and math.isclose(analysis.cell_width, 5.) and math.isclose(analysis.cell_height, 5.)))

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
            self.keep_grid.setVisible(self._can_keep_reference_grid())
        QgsSettings().setValue('HidroCAUMAX/continuousD8ModeV2', mode)
        self.d8_file.setVisible(mode == 'local_d8')
        self.d8_file.setToolTip(self._d8_path or 'Direcciones Esri D8 en su malla nativa, con toda la cabecera.')

    def _show_d8_help(self):
        from .outlet_drainage_help import DrainageHelpDialog

        guide = DrainageHelpDialog(self)
        try:
            guide.exec_()
        finally:
            guide.deleteLater()

    def _set_pick(self, enabled):
        self._set_mode(self.pick_button if enabled else self.pan_button)

    def _set_mode(self, button):
        if self._disposed or self.busy:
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
        self._set_tool(self._pick_tool if button is self.pick_button else self._pan_tool)
        self._clear_preview()
        self._refresh_layers()
        if self.project_canvas:
            self.instruction.setVisible(manual or shape)
            self._update_outlet_step(self.canvas.mapTool())
        if manual:
            self.instruction.setText('Indica el SRC y las dos coordenadas. «Localizar» permite comprobar el punto. '
                                     '«Delinear cuenca» usa los valores escritos sin tener que pulsar en el mapa.')
            self.x_field.setFocus()
        elif shape:
            self.instruction.setText('Abre un SHP o elige una capa de QGIS. Selecciona un punto y pulsa '
                                     '«Delinear cuenca» para usar su posición exacta.')
            self._point_changed()
        elif button is self.pick_button:
            self.instruction.setText(('Usa el mapa principal de QGIS y haz clic en el punto de cierre. '
                if self.project_canvas else 'Acércate con la rueda y haz clic en el punto de cierre. ') +
                'Al terminar el cálculo D8 se abrirá Análisis de cuenca. Allí podrás cambiar el MDT '
                'y usar la misma divisoria en Satélite e Hidrograma.')
            self._set_status('Esperando un clic en QGIS.' if self.project_canvas
                                else 'Esperando un clic en el mapa.')
        else:
            self.instruction.setText('Arrastra para desplazarte y usa la rueda para acercarte. '
                                     'Vuelve a «Con el ratón» para elegir el cierre.')
            self._set_status('' if self.project_canvas else 'Desplazamiento activo.')

    def _update_outlet_step(self, tool):
        instruction = _OUTLET_INSTRUCTION
        if self.pan_button.isChecked() and tool is self._pan_tool:
            instruction += '\n' + _PAN_INSTRUCTION
        self._outlet_step.setText(instruction)

    def _set_tool(self, tool):
        current = self.canvas.mapTool()
        if self.project_canvas and current not in (self._pick_tool, self._pan_tool):
            self._previous_tool = current
        self.canvas.setMapTool(tool)

    def _tool_changed(self, current, previous):
        self._update_outlet_step(current)
        if (previous is self._pick_tool and current not in (self._pick_tool, self._pan_tool)
                and not self.busy and not self._disposed):
            self._set_status('Pulsa «Con el ratón» para volver a seleccionar en QGIS.')

    def _resume_project_click(self):
        if self.project_canvas and self.pick_button.isChecked() and self.canvas.mapTool() is self._pan_tool:
            self._set_tool(self._pick_tool)

    def _position(self, point):
        if self.busy or self._disposed or self.entry.isVisible():
            return
        if self.project_canvas:
            if self.canvas.mapTool() not in (self._pick_tool, self._pan_tool):
                return
            try:
                point = self._from_canvas(point)
            except ValueError:
                return
        self._display_position(point,2)

    def _crs_changed(self, crs):
        self.x_field.setPlaceholderText('Longitud (°)' if crs.isGeographic() else 'X')
        self.y_field.setPlaceholderText('Latitud (°)' if crs.isGeographic() else 'Y')
        self._clear_preview()

    def _clear_preview(self, *_):
        if not self._disposed and not self.busy:
            if self._marker is not None:
                self._marker.hide()
            self._marked_point = None
            self.position_label.setText('X\u00a0—  Y\u00a0—' if self.project_canvas else 'ETRS89 / UTM 30N')
            self._set_status('')

    def _point_error(self, message):
        if not self._disposed and not self.busy:
            self._clear_preview()
            if self.point_button.isChecked():
                self.delineate_button.setEnabled(False)
                self.zoom_button.setEnabled(False)
            self._set_status(message)

    def _set_status(self, message):
        self.status.setText(message)
        if self.project_canvas:
            self.status.setVisible(bool(message))

    def _point_changed(self):
        if self._disposed or self.busy or not self.point_button.isChecked():
            return
        self._refresh_layers()
        self._clear_preview()
        self.delineate_button.setEnabled(self._locate(reframe=not self.project_canvas))
        self.zoom_button.setEnabled(self.delineate_button.isEnabled())

    def _change_background(self, *_):
        style = self.background.currentData()
        if self.project_canvas:
            self._sentinel_generation += 1
            sentinel = style == SENTINEL_KEY
            self.sentinel_date_row.setVisible(sentinel)
            try:
                if sentinel:
                    self._show_sentinel_background()
                else:
                    self._set_sentinel_images((), None)
                    self._project_map.change_background(self.background.currentText(), style)
            except ValueError as error:
                if sentinel:
                    self._set_sentinel_images((), None)
                    self.sentinel_notice.setText('Imagen no disponible')
                    self.sentinel_notice.setToolTip(str(error))
                    self.attribution.hide()
                    self.messages.pushWarning('Sentinel-2', str(error))
                    return
                with QSignalBlocker(self.background):
                    self.background.setCurrentIndex(0)
                self._fit_project_dropdowns()
                self._project_map.change_background(self.background.currentText(), None)
                self._set_status(str(error))
                style = None
            if style in RELIEF_SOURCES:
                text = 'Relieve y cartografía © ' + RELIEF_SOURCES[style][1]
            else:
                text = 'Mapas © Google y sus proveedores' if style and not sentinel else ''
            self.attribution.setText(text)
            self.attribution.setVisible(bool(text))
            return
        previous_base = self._base
        self._base = None
        if style:
            layer = google_basemap(self.background.currentText(), style)
            if layer.isValid():
                self._base = layer
            else:
                self._set_status('No se pudo inicializar el fondo; usa una capa local o cambia de mapa.')
        self._refresh_layers()
        # Keep the old provider alive until canvas.setLayers has detached it.
        del previous_base

    def _change_sentinel_search(self, *_):
        if self.background.currentData() == SENTINEL_KEY:
            self._change_background()

    def _change_sentinel_image(self, *_):
        day = self.sentinel_images.currentData()
        if day is not None and self.background.currentData() == SENTINEL_KEY:
            self._project_map.select_sentinel_image(day)

    def _set_sentinel_images(self, dates, selected_day):
        combo = self.sentinel_images
        with QSignalBlocker(combo):
            combo.clear()
            for day in sorted(set(dates), reverse=True):
                label = QDate.fromString(day, Qt.ISODate).toString('dd/MM/yyyy')
                combo.addItem(label, day)
            index = combo.findData(selected_day)
            combo.setCurrentIndex(index if index >= 0 else (0 if combo.count() else -1))
        combo.setEnabled(bool(combo.count()))

    def _show_sentinel_background(self):
        date = self.sentinel_date.date().toString(Qt.ISODate)
        days = self.sentinel_days.value()
        generation = self._sentinel_generation
        self.sentinel_images.setEnabled(False)
        self.sentinel_notice.setText('Buscando imágenes…')
        self.sentinel_notice.setToolTip('')

        def status(state, message):
            if self._disposed or generation != self._sentinel_generation:
                return
            if state == 'catalog':
                self.sentinel_images.setEnabled(False)
            labels = {'catalog': 'Buscando imágenes…', 'loading': 'Cargando imagen…', 'ready': 'Imagen disponible',
                      'unavailable': 'Imagen no disponible'}
            self.sentinel_notice.setText(labels.get(state, ''))
            self.sentinel_notice.setToolTip(message)

        def catalog(dates, selected_day):
            if not self._disposed and generation == self._sentinel_generation:
                self._set_sentinel_images(dates, selected_day)

        self._project_map.change_background(self.background.currentText(), SENTINEL_KEY, date=date,
                                            sentinel_days=days, sentinel_catalog=catalog, sentinel_status=status)

    def _refresh_layers(self):
        if self.project_canvas:
            return
        layer = self.points.layers.currentLayer() if self.point_button.isChecked() else None
        self.canvas.setLayers(([layer] if layer is not None else []) +
                              self._references + ([self._base] if self._base is not None else []))
        self.canvas.refresh()

    def _terrain_status(self, showing_relief):
        if showing_relief:
            self._sentinel_generation += 1
            with QSignalBlocker(self.background):
                self.background.setCurrentIndex(self.background.findData(RELIEF_KEY))
            self.sentinel_date_row.hide()
            self.attribution.setText('Relieve y cartografía © ' + RELIEF_SOURCES[RELIEF_KEY][1])
        self.messages.pushMessage('HidroCAUMAX', FALLBACK_MESSAGE if showing_relief else FALLBACK_UNAVAILABLE,
                                  level=Qgis.Info if showing_relief else Qgis.Warning, duration=8)
        if showing_relief:
            self._fit_project_dropdowns()

    def _coordinates(self):
        return read_coordinates(self.x_field.text(), self.y_field.text(), self.coord_crs.crs(),
                                self.working_crs)

    def _input_point(self):
        if self.point_button.isChecked():
            return self.points.point(self.working_crs)
        return self._coordinates()

    def _preview(self, point, *, reframe):
        if not QgsRectangle(*PENINSULA).contains(point):
            raise ValueError('El cierre queda fuera del ámbito peninsular. Comprueba el SRC y el orden X, Y.')
        self._mark(point)
        if reframe:
            x, y = point.x(), point.y()
            self._frame(QgsRectangle(x-750, y-750, x+750, y+750), self.working_crs)
        self._set_status('Punto localizado. Pulsa «Delinear cuenca» para calcular la divisoria.')

    def _locate(self, *_, reframe=True):
        try:
            self._preview(self._input_point(), reframe=reframe)
            return True
        except (ValueError, RuntimeError, QgsCsException) as error:
            self._point_error(str(error))
            return False

    def _zoom_coordinates(self, *_):
        try:
            self._preview(self._coordinates(), reframe=True)
        except (ValueError, RuntimeError, QgsCsException) as error:
            self._point_error(str(error))

    def _delineate_input(self, *_):
        if self._disposed or self.busy:
            return
        try:
            point = self._input_point()
            self._preview(point, reframe=not self.project_canvas)
        except (ValueError, RuntimeError, QgsCsException) as error:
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
                self._set_status(str(error))

    def load_reference(self, path):
        name = Path(path).stem
        check_shp_projection(path)
        layer = QgsVectorLayer(str(path), name, 'ogr')
        if layer.isValid() and layer.geometryType() == QgsWkbTypes.PointGeometry:
            self._set_mode(self.point_button)
            self.points.use_layer(layer)
            return
        if self.project_canvas:
            raise ValueError('Usa las capas del proyecto de QGIS para consultar la cartografía de referencia.')
        if not layer.isValid():
            layer = QgsRasterLayer(str(path), name, 'gdal')
        if not layer.isValid() or not layer.crs().isValid():
            raise ValueError('No se puede abrir la capa o no tiene un CRS válido.')
        self._set_pick(True)
        self._references.insert(0, layer)
        self._refresh_layers()
        self._set_status('Capa de referencia cargada. Haz clic para elegir el cierre.')

    def _click(self, point, button):
        if (self._disposed or self.busy
                or button != Qt.LeftButton or not self.pick_button.isChecked()):
            return
        if self.project_canvas:
            if self.canvas.mapTool() is not self._pick_tool:
                return
            try:
                point = self._from_canvas(point)
            except ValueError as error:
                self._set_status(str(error))
                return
        self._start(point)

    def _from_canvas(self, point):
        return to_map_point(point, self.canvas.mapSettings().destinationCrs(), self.working_crs)

    def _to_canvas(self, point):
        return to_map_point(point, self.working_crs, self.canvas.mapSettings().destinationCrs())

    def _mark(self, point):
        centre = self._to_canvas(point)
        if self._marker is None:
            self._marker = QgsVertexMarker(self.canvas)
            self._marker.setColor(QColor('#fa341c'))
            self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
            self._marker.setIconSize(17)
            self._marker.setPenWidth(3)
        self._marked_point = QgsPointXY(point)
        self._marker.setCenter(centre)
        self._marker.show()
        self._display_position(point,3)

    def _display_position(self,point,decimals):
        if self.project_canvas:
            self.position_label.setText(f'X\u00a0{point.x():.2f}  Y\u00a0{point.y():.2f}')
        else:
            self.position_label.setText(
                f'X {point.x():.{decimals}f}   Y {point.y():.{decimals}f}   ·   EPSG:25830')

    def _redraw_markers(self):
        try:
            if self._marked_point is not None:
                self._marker.setCenter(self._to_canvas(self._marked_point))
                self._marker.show()
            if self._review is not None:
                self._place_comparison()
        except ValueError as error:
            for item in (self._marker, *self._comparison):
                if item is not None:
                    item.hide()
            self._set_status(str(error))

    def _busy(self, busy):
        for control in (self.entry, self.methods, self.keep_grid, self.open_file, self.source_row):
            if control is not None:
                control.setEnabled(not busy and self._review is None and self._supervised_review is None)
        if self.clear_delineation_button is not None:
            self.clear_delineation_button.setEnabled(not busy and not self.busy and callable(self.on_clear))
        if self.analysis_button is not None:
            self.analysis_button.setEnabled(self._analysis_available and not busy and not self.busy)
        self.cancel_button.setEnabled(busy)
        self.progress.setVisible(busy or self._supervised_review is not None)

    def _start(self, point, *, suggest_outlet=True, review=None, resume=None):
        x, y = float(point.x()), float(point.y())
        if not all(math.isfinite(v) for v in (x, y)) or not QgsRectangle(*PENINSULA).contains(point):
            self._set_status('Elige un punto de cierre en el ámbito peninsular.')
            return
        mode = self.d8_source.currentData()
        if mode == 'local_d8' and not Path(self._d8_path).is_file():
            self._set_status('Elige primero el ráster local de direcciones D8.')
            return
        self._picked = (x, y)
        if not self.coord_button.isChecked():
            self.coord_crs.setCrs(QgsCoordinateReferenceSystem(CRS))
            self.x_field.setText(repr(x))
            self.y_field.setText(repr(y))
        try:
            self._mark(point)
            directory = (resume.directory if resume else
                         results_directory('DelineadoCuenca', uuid4().hex[:12], create=True))
            reference = self._reference if self.keep_grid.isChecked() and self._can_keep_reference_grid() else None
            task = self._task = FreeBasinTask(x, y, directory, self._completed, standalone=True,
                reference=reference,
                source=mode, d8_path=self._d8_path if mode == 'local_d8' else None,
                suggest_outlet=suggest_outlet and mode != 'supervised',
                session=resume.session if resume else None, persist_vectors=not self.project_canvas)
            task.review = review
            task.progress_text.connect(self._progress)
            self.progress.setValue(0)
            self._busy(True)
            if self.project_canvas and self.canvas.mapTool() is self._pick_tool:
                self._set_tool(self._pan_tool)
            self._set_status('Delineando el punto seleccionado…')
            if self.project_canvas:
                from .free_basin_cleanup import remember_work
                remember_work(task, directory)
            if not QgsApplication.taskManager().addTask(task):
                raise RuntimeError('No se pudo iniciar el cálculo de la cuenca.')
        except Exception as error:
            self._task = None
            self._busy(False)
            self._resume_project_click()
            self._set_status(str(error))

    def _progress(self, text, value):
        if not self._disposed and self._task is not None:
            self._set_status(text)
            self.progress.setValue(round(value))

    def _cancel(self):
        if self._task is not None:
            self._task.cancel()
            self.cancel_button.setEnabled(False)
            self._set_status('Cancelando…')

    def _completed(self, task, success):
        if self._disposed or task is not self._task:
            return
        self._task = None
        self._busy(False)
        if task.isCanceled():
            self._resume_project_click()
            self._set_status('Cálculo cancelado. Selecciona de nuevo el cierre.')
            return
        if getattr(task, 'network', None) is not None:
            self._review_network(task)
            return
        if task.choice is not None:
            self._show_review(task, task.choice.suggestion, task.choice.original_area_m2)
            return
        if not success:
            message = task.error or 'No se pudo delinear la cuenca.'
            previous = task.review
            if previous is not None:
                self._show_review(*previous)
            else:
                self._resume_project_click()
            self._set_status(message)
            return
        suggestion = getattr(task.result, 'outlet_suggestion', None)
        if task.suggest_outlet and suggestion is not None:
            analysis = task.result.analysis
            crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
            try:
                point = to_map_point(QgsPointXY(suggestion.x, suggestion.y), crs, self.working_crs)
            except ValueError as error:
                self._resume_project_click()
                self._set_status(str(error))
                return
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

    def _review_network(self, task):
        from .supervised_outlet_dialog import OutletReviewDialog, choose_outlet

        if not self.project_canvas:
            self.progress.show()
            try:
                chosen = choose_outlet(task.network, self, progress_bar=self.progress)
            finally:
                self.progress.hide()
            self._resume_network(task, chosen)
            return
        dialog = OutletReviewDialog(task.network, self, project_map=self.canvas,
                                    progress_bar=self.progress)
        self._supervised_review = dialog
        self._busy(False)
        self._set_status('Revisa la propuesta de cierre sobre el mapa de QGIS.')
        self._align_project_dialog()
        dialog.finished.connect(lambda code: self._network_review_finished(task, dialog, code))
        dialog.show()
        dialog.raise_()

    def _network_review_finished(self, task, dialog, code):
        if self._supervised_review is not dialog:
            return
        self._supervised_review = None
        dialog.deleteLater()
        self._busy(False)
        self._resume_network(task, dialog.point if code == QDialog.Accepted else None)

    def _resume_network(self, task, chosen):
        if self._disposed:
            return
        if chosen is None:
            self._resume_project_click()
            self._set_status('Ajuste cancelado. Elige otro punto de cierre.')
            return
        task.session.chosen = chosen
        self._start(QgsPointXY(task.x, task.y), resume=task)

    def _open_result(self, result):
        self.progress.setValue(100)
        try:
            self.on_result(result)
        except Exception as error:
            self._resume_project_click()
            self._set_status('No se ha podido abrir el análisis: ' + str(error))
            return
        if self.project_canvas:
            self._leave_for_analysis()
        else:
            self.accept()

    def _leave_for_analysis(self):
        self._set_pick(False)
        self._set_status('')
        # Keep the selected background and its controller alive in QGIS.
        self.hide()

    def _show_review(self, task, suggestion, original_area_m2):
        self._review = (task, suggestion, original_area_m2)
        original = QgsPointXY(task.x, task.y)
        try:
            self._mark(original)
            original_on_map = self._to_canvas(original)
            proposed_on_map = self._to_canvas(QgsPointXY(suggestion.x, suggestion.y))
        except ValueError as error:
            self._dismiss_review()
            self._set_status(str(error))
            return
        marker = QgsVertexMarker(self.canvas)
        marker.setColor(QColor('#075ba7'))
        marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
        marker.setIconSize(17)
        marker.setPenWidth(3)
        line = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        line.setColor(QColor('#075ba7'))
        line.setLineStyle(Qt.DashLine)
        line.setWidth(2)
        self._comparison = (marker, line)
        self._place_comparison(original_on_map, proposed_on_map)
        candidate = f'{suggestion.area_m2/1e6:.3f}'.replace('.', ',')
        original_area = (f'{original_area_m2:,.0f} m²' if original_area_m2 < 10000
                         else f'{original_area_m2/1e6:.3f} km²').replace(',', ' ').replace('.', ',')
        self.review_text.setText(
            f'<b style="color:#a72917">Cruz roja</b> · Clic exacto: {original_area}. '
            f'<b style="color:#075ba7">Círculo azul</b> · Cauce a {suggestion.distance_m:.0f} m. '
            f'Aportación estimada en la zona comprobada: {candidate} km² o más.')
        self.review_panel.show()
        extent = self.canvas.extent()
        if (not extent.contains(original_on_map) or not extent.contains(proposed_on_map)
                or original_on_map.distance(proposed_on_map) < 40*self.canvas.mapUnitsPerPixel()):
            extent = QgsRectangle(original, QgsPointXY(suggestion.x, suggestion.y))
            extent.grow(max(25., suggestion.distance_m))
            try:
                self._frame(extent, self.working_crs)
            except QgsCsException:
                # The two locations are already visible as map graphics.
                pass
        if not self.project_canvas or self.canvas.mapTool() is self._pick_tool:
            self._set_tool(self._pan_tool)
        self._busy(False)
        self._set_status('Compara los dos puntos y elige el cierre.')

    def _place_comparison(self, original=None, proposed=None):
        if original is None:
            task, suggestion, _ = self._review
            original = self._to_canvas(QgsPointXY(task.x, task.y))
            proposed = self._to_canvas(QgsPointXY(suggestion.x, suggestion.y))
        marker, line = self._comparison
        marker.setCenter(proposed)
        marker.show()
        line.setToGeometry(QgsGeometry.fromPolylineXY([original, proposed]), None)
        line.show()

    def _dismiss_review(self):
        for item in self._comparison:
            self.canvas.scene().removeItem(item)
        self._comparison = ()
        self._review = None
        self.review_panel.hide()
        if not self._disposed:
            self._set_mode(self._modes.checkedButton())
            self._busy(False)
            self._set_status('Elige un punto de cierre en el mapa.')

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
        review, self._supervised_review = self._supervised_review, None
        if review is not None:
            review.reject()
            review.deleteLater()
        self._dismiss_review()
        self.locality.dispose()
        if self._task is not None:
            self._task.callback = None
            self._task.cancel()
            self._task = None
        if self.project_canvas:
            self._geometry_timer.stop()
            if not sip.isdeleted(self._project_window):
                self._project_window.removeEventFilter(self)
            self.removeEventFilter(self)
            project = QgsProject.instance()
            project.aboutToBeCleared.disconnect(self.reject)
            self.canvas.xyCoordinates.disconnect(self._position)
            self.canvas.destinationCrsChanged.disconnect(self._redraw_markers)
            self.canvas.mapToolSet.disconnect(self._tool_changed)
            current = self.canvas.mapTool()
            if current in (self._pick_tool, self._pan_tool):
                if self._previous_tool is not None and not sip.isdeleted(self._previous_tool):
                    self.canvas.setMapTool(self._previous_tool)
                else:
                    self.canvas.unsetMapTool(current)
            if self._marker is not None:
                self.canvas.scene().removeItem(self._marker)
                self._marker = None
            self._pick_tool.deleteLater()
            self._pan_tool.deleteLater()
            self._project_map.dispose()
        else:
            self.canvas.stopRendering()
            self.canvas.setLayers([])
        self.points.dispose()
        self._references.clear()
        self._base = None
