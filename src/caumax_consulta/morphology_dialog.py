"""Shared, read-only exploration of the currently displayed basin."""
from pathlib import Path

from qgis.core import QgsApplication, QgsTask
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QEvent, QLocale, QRectF, QSignalBlocker, QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPainter
from qgis.PyQt.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog,
    QDoubleSpinBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QSizePolicy, QSlider, QSplitter, QStyle, QStyleOptionComboBox, QStyleOptionSpinBox,
    QStylePainter, QTableWidgetItem, QToolTip,
    QVBoxLayout, QWidget)

from .basin_morphology import (
    calculate, distribution_edges, hypsometric_curve, hypsometric_statistics, reclassify,
)
from .chart_export import ChartContextMenu
from .chart_viewer_map import ChartViewerMap
from .contour_levels import suggest_contour_interval
from .dialog_edge_resize import install_dialog_edge_resize
from .morphology_ai import MorphologyAI
from .morphology_background import BACKGROUND_OPTIONS
from .morphology_contours import build_contours
from .drainage_threshold import recommended_threshold
from .flow_quantiles import is_free_basin_query
from .hypsometry import HYPSOMETRY_HIGHLIGHT_COLOR
from .hypsometry_distribution import altitude_edges, initial_interval
from .map_canvas import clear_selection_labels
from .morphology_charts import FREE_BASIN_HIGHLIGHT, HIGHLIGHT, draw_plot, export, fmt, _ramp
from .morphology_export_data import workbook_dataset
from .morphology_map import BasinMap, PROFILE_MODE
from .morphology_raster_view import RASTER_MODE
from .morphology_sentinel import SentinelSearchRow
from .morphology_table import MorphologyResultsTable
from .morphology_threshold_ui import MorphologyThreshold
from .morphology_viewer import MORPHOLOGY_VIEWER_NAME
from .morphology_geomorphons import (
    GEOMORPHONS, Geomorphons, LANDFORMS, LANDFORM_COLORS, calculate_forms, scale_description,
)
from .pfafstetter import MODE, METRICS, Official, OfficialTask


_STATISTICS = (('Media', 'mean'), ('Mediana', 'median'), ('Mínimo', 'minimum'),
               ('Máximo', 'maximum'), ('Percentil 90', 'p90'), ('Percentil 25', 'p25'))
_QGIS_PICK_TOOLTIP = 'Activa o pausa la selección con clic en QGIS. Esc devuelve la herramienta anterior.'
_CHART_PICK_TOOLTIP = 'Con Desplazar mapa, pasa el ratón por QGIS o haz clic para fijar la selección. Esc pausa el enlace.'
_BACKGROUNDS = (('Relieve de la cuenca', 'basin'), ('Relieve de la zona', 'area'),
                ('Relieve sombreado multidireccional', 'multidirectional'),
                ('Sin fondo', 'plain')) + BACKGROUND_OPTIONS
_GENERAL_BACKGROUNDS = ('area', 'multidirectional')
_RASTER_PRODUCTS = {
    'Pendiente D8': 'slope',
    'TRI de Riley': 'tri',
    'tpi': 'tpi',
    GEOMORPHONS: 'geomorphons',
    'direction': 'direction',
    'accumulation': 'accumulation',
}
_FREE_MODES = {
    MODE: MODE,
    'Altitud': 'Altimetría',
    'Hipsometría': 'Hipsometría',
    'Pendiente D8': 'Pendiente',
    'TRI de Riley': 'TRI',
    'tpi': 'TPI',
    GEOMORPHONS: GEOMORPHONS,
    'direction': 'Dirección flujo D8',
    'accumulation': 'Acumulación flujo',
}


class _Compute(QgsTask):
    def __init__(self, analysis, dem, directions, threshold, callback, widths, variable=None, *,
                 previous=None, with_thresholds=False, outlet_adjusted=False):
        super().__init__(f'HidroCAUMAX · {MORPHOLOGY_VIEWER_NAME}', QgsTask.CanCancel)
        self.args = (analysis,dem,directions,threshold)
        self.callback = callback
        self.widths = widths
        self.variable = variable
        self.previous = previous
        self.with_thresholds = with_thresholds
        self.outlet_adjusted = outlet_adjusted
        self.error = ''
        self.result = None

    def run(self):
        try:
            if self.variable==GEOMORPHONS:
                self.result = calculate_forms(*self.args[:3],self.isCanceled)
            elif self.variable:
                self.result = reclassify(*self.args[:3],self.variable,self.widths[self.variable],
                                         cancelled=self.isCanceled,previous=self.previous,
                                         with_thresholds=self.with_thresholds,outlet_adjusted=self.outlet_adjusted)
            else:
                self.result = calculate(*self.args,cancelled=self.isCanceled,progress=self.setProgress,
                                        widths=self.widths,with_thresholds=self.with_thresholds,
                                        outlet_adjusted=self.outlet_adjusted)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback:
            self.callback(self,success)


class _DisplayTerrainTask(QgsTask):
    def __init__(self, analysis, resolution, dem_paths, callback, *, buffer_m=0):
        super().__init__(f'Preparar MDT de {resolution} m para el dibujo', QgsTask.CanCancel)
        self.analysis = analysis
        self.resolution = resolution
        self.dem_paths = dem_paths
        self.buffer_m = buffer_m
        self.callback = callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            from .morphology_display_terrain import prepare_display_terrain
            self.result = prepare_display_terrain(self.analysis, self.resolution, self.isCanceled,
                lambda _, percent: self.setProgress(percent), dem_paths=self.dem_paths,
                buffer_m=self.buffer_m)
            return not self.isCanceled()
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        if self.callback:
            self.callback(self, success)


class _Interval(QDoubleSpinBox):
    def __init__(self,parent):
        super().__init__(parent)
        locale = QLocale(QLocale.Spanish,QLocale.Spain)
        locale.setNumberOptions(QLocale.OmitGroupSeparator | QLocale.RejectGroupSeparator)
        self.setLocale(locale)
        self.setDecimals(3)
        self.setRange(.001,100000)
        self.setSingleStep(1.)
        self.setKeyboardTracking(False)
        self.setSuffix(' m')

    def validate(self,text,pos):
        return super().validate(text.replace('.',','),pos)

    def valueFromText(self,text):
        return super().valueFromText(text.replace('.',','))

    def textFromValue(self,value):
        return fmt(value)


class _ContourInterval(_Interval):
    """Keep the spin arrows and unit visible without reserving the entire numeric range."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.lineEdit().textChanged.connect(self.updateGeometry)
        self.valueChanged.connect(self.updateGeometry)

    def setValue(self, value):
        super().setValue(value)
        # Automatic values are assigned with the spin box signals blocked.
        if self.signalsBlocked():
            self.updateGeometry()

    def sizeHint(self):
        option = QStyleOptionSpinBox()
        self.initStyleOption(option)
        metrics = self.fontMetrics()
        text = QSize(metrics.horizontalAdvance(self.text()) + 8, metrics.height())
        width = self.style().sizeFromContents(QStyle.CT_SpinBox, option, text, self).width()
        return QSize(width, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()


class _ViewerStatus(QLabel):
    """Reserve space for progress and errors only while they are displayed."""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText('')


class _ViewerCombo(QComboBox):
    """Keep the original mode and popup entries while fitting the selected title."""

    def __init__(self, parent):
        super().__init__(parent)
        self._caption = ''
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)

    def set_caption(self, title):
        if self._caption != title:
            self._caption = title
            self.setToolTip(title)
            self.updateGeometry()
            self.update()

    def _label_width(self, option):
        rect = self.style().subControlRect(QStyle.CC_ComboBox, option, QStyle.SC_ComboBoxEditField, self)
        return max(0, rect.width() - 3)

    def sizeHint(self):
        size = super().sizeHint()
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        trim = self.width() - self._label_width(option)
        size.setWidth(self.fontMetrics().horizontalAdvance(self._caption or self.currentText()) + trim)
        return size

    def showPopup(self):
        width = max((self.fontMetrics().horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        self.view().setMinimumWidth(width + 32)
        super().showPopup()

    def paintEvent(self, event):
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.currentText = self.fontMetrics().elidedText(
            self._caption or option.currentText, Qt.ElideRight, self._label_width(option))
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)


class _CompactButton(QPushButton):
    def sizeHint(self):
        size = super().sizeHint()
        size.setHeight(round(.8 * size.height()))
        return size

    def minimumSizeHint(self):
        return self.sizeHint()

    def fit_height(self):
        self.ensurePolished()
        self.setFixedHeight(self.sizeHint().height())

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self.fit_height()


class _Chart(QWidget):
    def __init__(self,dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self.setMinimumSize(310,190)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.hit = None
        self.chart_menu = ChartContextMenu(
            self, 'Morfología de la cuenca', dataset=lambda: workbook_dataset(dialog),
            available=lambda: dialog.data is not None and dialog.table.rowCount() > 0)

    def paintEvent(self, event):
        d = self.dialog
        if d.data is None:
            return
        painter = QPainter(self)
        try:
            mode = d.mode_key
            rect = QRectF(self.rect())
            self.hit = draw_plot(painter,rect,d.data,d.analysis,mode,d.field,d.active_row,d.relative.isChecked(),
                      d.plot_metric.currentText(),highlight_opacity=d.highlight_opacity,
                      highlight_color=d.highlight_color, threshold=d.threshold_filter.overlay)
        finally:
            painter.end()

    def row_at(self,pos):
        d = self.dialog
        if d.data and self.hit:
            index = self.hit.index(pos)
            if index is not None:
                return index+(len(d.data.dimensions) if d.mode_key=='Dimensiones' else 0)

    def mouseMoveEvent(self,event):
        row = self.row_at(event.pos())
        self.setCursor(Qt.PointingHandCursor if row is not None else Qt.ArrowCursor)
        self.dialog.hint(self,event.globalPos(),row)

    def leaveEvent(self,event):
        self.dialog.clear_chart_hover('results')
        self.dialog.preview_row(None)
        super().leaveEvent(event)

    def mousePressEvent(self,event):
        row = self.row_at(event.pos())
        if row is not None and event.button()==Qt.LeftButton:
            self.dialog.select_row(row)


class MorphologyDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle(f'HidroCAUMAX · {MORPHOLOGY_VIEWER_NAME}')
        self.resize(1060,790)
        self.data = self.analysis = self.task = self.field = None
        self._display_terrain = self._terrain_resolution = self._terrain_task = None
        self._buffer_task = self._buffer_terrain = self._map_terrain_cache = None
        self.hovered = None
        self.forms_error = ''
        self.selected = self.dimension_row = -1
        self.contours = None
        self.widths = {}
        self.description = ''
        self.statistics = ()
        self.official_task = self.official = None
        self.metrics = {}
        self._morphology_export = None
        self.basin = parent
        self.course_profile = None
        self.terrain_raster_panel = None
        self._raster_transparency = 0
        self._previous_highlight_transparency = None
        self._free_basin = is_free_basin_query(parent.query)
        self._chart_source = getattr(parent, 'hypsometry_widget', None) if self._free_basin else None
        self._chart_entry = self._chart_hover = None
        self._chart_map = ChartViewerMap(self)
        self._chart_picking = False
        self.use_outlet_minimum = self._free_basin
        self._outlet_changed = False
        self._link_on_show = True
        self._map_only = False
        self._chart_view = False
        self._general_background = None
        self._automatic_link = self._paused_automatic_link = None
        self.highlight_color = FREE_BASIN_HIGHLIGHT if self._free_basin else HIGHLIGHT
        root = QVBoxLayout(self)
        root.setContentsMargins(8,8,8,8)
        self.title = None
        if not self._free_basin:
            self.title = QLabel(self)
            self.title.setStyleSheet('font-weight: bold; color:#064e64; font-size:15px;')
            root.addWidget(self.title)
        terrain_row = self._terrain_row = QHBoxLayout()
        if self._free_basin:
            terrain_row.setSpacing(2)
        self._terrain_label = QLabel('Resolución MDT' if self._free_basin else 'MDT del dibujo', self)
        terrain_row.addWidget(self._terrain_label)
        self._parameters_panel = QWidget(self) if self._free_basin else None
        self.terrain_resolution_checks = {}
        self._terrain_buttons = QButtonGroup(self)
        separator = 'x' if self._free_basin else ' × '
        for resolution in (25, 5, 2):
            check = QCheckBox(f'{resolution}{separator}{resolution} m', self)
            check.setToolTip('Resolución del relieve en 2D y 3D. Se comprueba la cobertura al elegirla.')
            check.clicked.connect(lambda _, step=resolution: self._select_display_terrain(step))
            check.setEnabled(False)
            self._terrain_buttons.addButton(check, resolution)
            self.terrain_resolution_checks[resolution] = check
            terrain_row.addWidget(check)
        feedback_label = _ViewerStatus if self._free_basin else QLabel
        self._terrain_feedback = feedback_label(self)
        self._terrain_feedback.setTextFormat(Qt.PlainText)
        if self._free_basin:
            self._terrain_feedback.hide()
            controls = QHBoxLayout(self._parameters_panel)
            controls.setContentsMargins(0, 0, 0, 0)
            controls.setSpacing(4)
            self._parameters_panel.hide()
        else:
            self._terrain_feedback.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            terrain_row.addWidget(self._terrain_feedback, 1)
            root.addLayout(terrain_row)
            controls = QHBoxLayout()
        toolbar_combo = _ViewerCombo if self._free_basin else QComboBox
        self.mode = toolbar_combo(self)
        self._initial_mode = 'Altitud'
        if not self._free_basin:
            self.mode.setMinimumWidth(146)
            self.mode.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        if not self._free_basin:
            controls.addWidget(self.mode)
        self.relative = QCheckBox('Adimensional',self)
        self.relative.toggled.connect(self.metric_changed)
        self.plot_metric = QComboBox(self)
        self.plot_metric.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.plot_metric.setAccessibleName('Magnitud del gráfico')
        self.plot_metric.currentIndexChanged.connect(self.metric_changed)
        controls.addWidget(self.plot_metric)
        controls.addWidget(self.relative)
        self.threshold_filter = MorphologyThreshold(self, _Interval(self))
        controls.addWidget(self.threshold_filter)
        controls.addStretch()
        self.requery = QPushButton('Actualizar MITECO',self)
        self.requery.setToolTip('Consultar de nuevo las cuencas y los tramos Pfafstetter oficiales.')
        self.requery.clicked.connect(self.load_official)
        self.context = QPushButton('Entorno WMS',self)
        self.context.setToolTip('Ver los ríos y cuencas del entorno en el mapa oficial 2D.')
        self.context.clicked.connect(self.show_context)
        for control in (self.context,self.requery):
            controls.addWidget(control)
            control.hide()
        self.start_label = QLabel('Inicio de cauce D8')
        controls.addWidget(self.start_label)
        self.threshold = QDoubleSpinBox(self)
        self.threshold.setDecimals(2)
        self.threshold.setSuffix(' m²')
        self.threshold.setToolTip('Superficie aportante mínima para incluir un cauce en esta vista.')
        controls.addWidget(self.threshold)
        self.apply = QPushButton('Recalcular red',self)
        self.apply.clicked.connect(self.compute)
        controls.addWidget(self.apply)
        if not self._free_basin:
            root.addLayout(controls)
        settings = controls if self._free_basin else QHBoxLayout()
        self.interval_label = QLabel('Amplitud',self)
        self.interval = _Interval(self)
        self.interval.setMinimum(0)
        self.interval.setSpecialValueText('Automática')
        self.interval.setAccessibleName('Amplitud de los intervalos')
        self.interval.setToolTip('Escribe la amplitud y pulsa Intro. El valor cero restablece las clases automáticas.')
        self.interval.valueChanged.connect(self.change_interval)
        self.automatic = QPushButton('Auto',self)
        self.automatic.setToolTip('Recuperar los 12 intervalos automáticos de esta variable')
        self.automatic.clicked.connect(lambda: self.interval.setValue(0))
        for control in (self.interval_label,self.interval,self.automatic):
            settings.insertWidget(settings.indexOf(self.threshold_filter),control)
        if not self._free_basin:
            settings.addStretch()
        transparency_label = QLabel('Transparencia' if self._free_basin else 'Transparencia del resaltado',self)
        self.highlight_transparency = QSlider(Qt.Horizontal,self)
        self.highlight_transparency.setRange(0,100)
        self.highlight_transparency.setValue(85 if self._free_basin else 15)
        self.highlight_transparency.setFixedWidth(64 if self._free_basin else 104)
        self.highlight_transparency.setAccessibleName('Transparencia del resaltado')
        self.highlight_transparency.setToolTip('Con 0 % el resaltado es opaco. Con 100 % es invisible.')
        transparency_label.setBuddy(self.highlight_transparency)
        self.highlight_percentage = None
        self.highlight_transparency.valueChanged.connect(self._change_highlight_transparency)
        if not self._free_basin:
            self.highlight_percentage = QLabel(f'{self.highlight_transparency.value()} %',self)
            self.highlight_percentage.setMinimumWidth(self.highlight_percentage.fontMetrics().horizontalAdvance('100 %'))
            self.highlight_percentage.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
            for control in (transparency_label, self.highlight_transparency, self.highlight_percentage):
                settings.addWidget(control)
            settings.addStretch()
        self.show_contours = QCheckBox('Curvas de nivel',self)
        self.show_contours.setChecked(self._free_basin)
        self.show_contours.setToolTip('Curvas interpoladas en el MDT de la vista.' if self._free_basin else
                                      'Curvas interpoladas en el MDT de la vista. Se rotula cada quinta cota.')
        self._manual_contour_geometry = None
        self.contour_interval = _ContourInterval(self) if self._free_basin else _Interval(self)
        self.contour_interval.setAccessibleName('Equidistancia de curvas de nivel')
        self.contour_interval.setValue(5.)
        self.contour_interval.valueChanged.connect(self._edit_contour_interval)
        self.show_contours.toggled.connect(self.update_contours)
        contour_settings = terrain_row if self._free_basin else settings
        contour_settings.addWidget(self.show_contours)
        contour_settings.addWidget(QLabel('Intervalo' if self._free_basin else 'cada',self))
        contour_settings.addWidget(self.contour_interval)
        self.contour_labels = None
        if self._free_basin:
            self.contour_interval.setToolTip('Intervalo propuesto según el desnivel de la cuenca. '
                                             'Escribe otra equidistancia en metros y pulsa Intro para cambiarla.')
            self.contour_labels = QCheckBox('Etiquetas', self)
            self.contour_labels.setToolTip('Mostrar la altitud en las curvas maestras, cada cinco intervalos.')
            self.contour_labels.toggled.connect(self._label_contours)
            self.contour_labels.setEnabled(False)
            contour_settings.addWidget(self.contour_labels)
        if not self._free_basin:
            root.addLayout(settings)
        self.split = QSplitter(Qt.Horizontal,self)
        left = QWidget(self.split)
        stack = QVBoxLayout(left)
        stack.setContentsMargins(0,0,0,0)
        self.view = QComboBox(self)
        self.view.setAccessibleName('Vista del mapa')
        self.view.addItem('2D', '2d')
        self.view.addItem('3D', '3d')
        self.view.setCurrentIndex(1)
        self.background = toolbar_combo(self)
        self.background.setAccessibleName('Fondo del mapa')
        if self._free_basin:
            self.background.currentTextChanged.connect(self.background.set_caption)
        for label,key in _BACKGROUNDS:
            self.background.addItem(label,key)
        self.show_buffer = QCheckBox('Buffer', self)
        self.show_buffer.setToolTip('Muestra el terreno junto a la divisoria dentro de la distancia elegida.')
        self.buffer_width = QDoubleSpinBox(self)
        self.buffer_width.setAccessibleName('Anchura del buffer')
        self.buffer_width.setDecimals(2)
        self.buffer_width.setRange(.01, 50)
        self.buffer_width.setSingleStep(.1)
        self.buffer_width.setSuffix(' km')
        self.buffer_width.setValue(1.)
        self.buffer_width.setKeyboardTracking(False)
        self.buffer_width.setEnabled(False)
        today = QDate.currentDate()
        self.sentinel_date = QDateEdit(today.addDays(-1), self)
        self.sentinel_date.setAccessibleName('Fecha Sentinel-2')
        self.sentinel_date.setDisplayFormat('dd/MM/yyyy')
        self.sentinel_date.setDateRange(QDate(2015, 6, 23), today)
        self.sentinel_date.setKeyboardTracking(False)
        self.sentinel_date.setCalendarPopup(True)
        self._date_label = QLabel('Fecha Sentinel-2', self)
        self._date_label.setBuddy(self.sentinel_date)
        self._date_label.hide()
        self.sentinel_date.hide()
        self._buffer_feedback = feedback_label(self)
        self._buffer_feedback.setTextFormat(Qt.PlainText)
        self.map = BasinMap(self)
        self.sentinel_search = SentinelSearchRow(self, self._date_label, self.sentinel_date) if self._free_basin else None
        self.chart = _Chart(self)
        tools = self._view_row = QHBoxLayout()
        tools.setSpacing(2 if self._free_basin else 4)
        tools.addWidget(QLabel('Vista', self))
        tools.addWidget(self.view)
        if self._free_basin:
            tools.addWidget(self.mode)
        tools.addWidget(QLabel('Fondo', self))
        tools.addWidget(self.background,0 if self._free_basin else 1)
        if self._free_basin:
            tools.addWidget(transparency_label)
            tools.addWidget(self.highlight_transparency)
        self.rotate = QPushButton('Girar',self)
        self.rotate.setCheckable(True)
        self.rotate.setToolTip('Arrastra con el botón derecho o activa Girar y arrastra con el izquierdo. '
                               'En 3D, mantén Mayús para voltear la figura sobre el eje de la vista.')
        self.rotate.setAutoDefault(False)
        self.rotate.toggled.connect(self.map.set_rotation_mode)
        tools.addWidget(self.rotate)
        self.view.currentIndexChanged.connect(self.map.refresh)
        self.background.currentIndexChanged.connect(self._change_background)
        if self.sentinel_search is None:
            self.sentinel_date.dateChanged.connect(self.map.refresh)
        self.show_buffer.toggled.connect(self._change_buffer)
        self.buffer_width.valueChanged.connect(self._change_buffer)
        if not self._free_basin:
            for label, help_text, steps in (('−', 'Alejar', -1), ('+', 'Acercar', 1)):
                button = QPushButton(label, self)
                button.setAccessibleName(help_text)
                button.setToolTip(help_text)
                button.setFixedWidth(30)
                button.clicked.connect(lambda _, delta=steps: self.map.zoom_by(delta))
                tools.addWidget(button)
        self.fit_button = QPushButton('Encajar', self)
        self.fit_button.setAccessibleName('Volver a la cuenca completa')
        self.fit_button.setToolTip('Volver a la cuenca completa')
        self.fit_button.clicked.connect(self.map.fit)
        tools.addWidget(self.fit_button)
        if self._free_basin:
            for button, name, asset in ((self.rotate, 'Voltear en 3D', 'visor_3d_voltear.svg'),
                                        (self.fit_button, 'Encajar', 'visor_3d_encajar.svg')):
                button.setAccessibleName(name)
                button.setText('')
                button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / asset)))
                button.setIconSize(QSize(18, 18))
                button.setFixedWidth(30)
            self.rotate.setToolTip('Voltear en 3D. Activa el botón y arrastra con el izquierdo o arrastra '
                                   'con el derecho. Mantén Mayús para girar sobre el eje de la vista.')
            self.fit_button.setToolTip('Encajar la cuenca completa. Usa la rueda del ratón para acercar o alejar.')
            for button in (self.apply,self.automatic,self.rotate,self.fit_button,self.context,self.requery):
                button.setStyleSheet('padding: 3px 4px;')
            tools.addStretch()
            terrain_row.addWidget(self.show_buffer)
            terrain_row.addWidget(self.buffer_width)
            terrain_row.addStretch()
            root.addLayout(terrain_row)
            root.addLayout(tools)
            root.addWidget(self._parameters_panel)
            root.addWidget(self.sentinel_search)
            self._buffer_feedback.hide()
            root.addWidget(self._terrain_feedback)
            root.addWidget(self._buffer_feedback)
        else:
            self.fit_button.setFixedWidth(self.fit_button.sizeHint().width())
            stack.addLayout(tools)
            surroundings = QHBoxLayout()
            for control in (self.show_buffer, self.buffer_width, self._date_label, self.sentinel_date):
                surroundings.addWidget(control)
            self._buffer_feedback.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            surroundings.addWidget(self._buffer_feedback, 1)
            stack.addLayout(surroundings)
        self.link = None
        self.legend = QLabel(self)
        self.legend.setWordWrap(True)
        self.legend.setStyleSheet('color:#21455c; padding:3px;')
        panels = QSplitter(Qt.Vertical,left)
        panels.setChildrenCollapsible(False)
        panels.setHandleWidth(7)
        panels.setStyleSheet('QSplitter::handle:vertical {background:#ccdce0; border:2px solid #eef4f5;}')
        upper = QWidget(panels)
        group = QVBoxLayout(upper)
        group.setContentsMargins(0,0,0,0)
        group.addWidget(self.map,1)
        group.addWidget(self.legend)
        group.addWidget(self.threshold_filter.summary)
        panels.addWidget(self.chart)
        panels.setSizes([290,250])
        stack.addWidget(panels)
        right = QWidget(self.split)
        self.results_pane = right
        if self._free_basin:
            self.results_toggle = _CompactButton('Resultados', self)
            self.results_toggle.setCheckable(True)
            self.results_toggle.setChecked(True)
            self.results_toggle.setToolTip('Mostrar u ocultar la tabla, los estadísticos y la interpretación IA.')
            # Hiding the pane lets QSplitter restore its previous width on show.
            self.split.setCollapsible(1, False)
            self.results_toggle.toggled.connect(right.setVisible)
            terrain_row.addWidget(self.results_toggle)
        results = QVBoxLayout(right)
        results.setContentsMargins(0,0,0,0)
        self.table = MorphologyResultsTable(self.split, right)
        self.table.setMouseTracking(True)
        self.table.cellEntered.connect(lambda row, col: self.preview_result_row(row))
        self.table.viewportEntered.connect(lambda: self.preview_result_row(None))
        self.table.cellClicked.connect(self._pin_result_row)
        self.table.viewport().installEventFilter(self)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet(
            f'QTableWidget {{selection-background-color:{self.highlight_color}; selection-color:#203449;}}'
        )
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.itemSelectionChanged.connect(self.row_changed)
        results.addWidget(self.table, 1)
        self.statistics_box = QGroupBox('Estadísticos', right)
        grid = QGridLayout(self.statistics_box)
        grid.setContentsMargins(8,3,8,6)
        grid.setVerticalSpacing(2)
        self._stat_values = {}
        for index, (label, key) in enumerate(_STATISTICS):
            row, pair = divmod(index, 2)
            grid.addWidget(QLabel(label, self.statistics_box), row, pair*2)
            value = QLabel(self.statistics_box)
            value.setTextFormat(Qt.PlainText)
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setAccessibleName(label)
            self._stat_values[key] = value
            grid.addWidget(value, row, pair*2+1)
        self.statistics_box.hide()
        results.addWidget(self.statistics_box)
        self.interpretation = MorphologyAI(self)
        results.addWidget(self.interpretation.panel)
        root.addWidget(self.split,1)
        self.status = _ViewerStatus(self)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.PlainText)
        self.legend.setTextFormat(Qt.PlainText)
        self.status.setMinimumHeight(52)
        self.status.setStyleSheet('background:#e8f4f3;color:#14414a;padding:6px;')
        root.addWidget(self.status)
        actions = QHBoxLayout()
        self.reset = self.csv = None
        if not self._free_basin:
            self.reset = QPushButton('Mostrar todo', self)
            self.reset.clicked.connect(self.clear_highlight)
            actions.addWidget(self.reset)
        action_button = _CompactButton if self._free_basin else QPushButton
        self.qgis = action_button('Ver en QGIS', self)
        self.qgis.setToolTip('Muestra u oculta la capa vinculada en el mapa de QGIS.')
        self.qgis.clicked.connect(self.show_qgis)
        self.qgis.setEnabled(False)
        actions.addWidget(self.qgis)
        self.pick = action_button('Seleccionar en QGIS', self)
        self.pick.setCheckable(True)
        self.pick.setEnabled(False)
        self.pick.setToolTip(_QGIS_PICK_TOOLTIP)
        self.pick.clicked.connect(self.pick_qgis)
        if self._free_basin:
            self.pick.hide()
        else:
            actions.addWidget(self.pick)
        actions.addStretch()
        self.export_excel = action_button('Exportar Excel', self)
        self.export_excel.setToolTip('Guarda la tabla, la gráfica vinculada y la vista de la cuenca en una hoja.')
        self.export_excel.clicked.connect(lambda: self._save_view('xlsx'))
        self.save_image = action_button('Guardar imagen', self)
        self.save_image.setToolTip('Guarda la vista de la cuenca en PNG a triple resolución.')
        self.save_image.clicked.connect(lambda: self._save_view('png'))
        for button in (self.export_excel,self.save_image):
            button.setEnabled(False)
            button.hide()
        if self._free_basin:
            menu = self.map.image_menu
            image_action = menu.addAction(self.save_image.text(), self.save_image.click)
            menu.aboutToShow.connect(lambda: image_action.setEnabled(self.save_image.isEnabled()))
        else:
            self.csv = QPushButton('Exportar CSV', self)
            self.csv.clicked.connect(lambda: self.save('csv'))
            actions.addWidget(self.csv)
        self.pdf = action_button('Informe PDF' if self._free_basin else 'Informe morfológico (PDF)', self)
        padding = '5px 2px' if self._free_basin else '5px 10px'
        self.pdf.setStyleSheet(f'background:#086f62;color:white;padding:{padding};border-radius:3px;')
        self.pdf.clicked.connect(lambda: self.save('pdf'))
        (terrain_row if self._free_basin else actions).addWidget(self.pdf)
        if self._free_basin:
            actions.setSpacing(2)
            for button in (self.qgis, self.pick):
                button.setStyleSheet('padding: 5px 2px;')
            toolbar_font = self.font()
            if toolbar_font.pointSizeF() > 10:
                toolbar_font.setPointSizeF(10)
                for row in (terrain_row, tools):
                    for index in range(row.count()):
                        widget = row.itemAt(index).widget()
                        if widget is not None and widget is not self.results_toggle:
                            widget.setFont(toolbar_font)
        else:
            close = QPushButton('Cerrar', self)
            close.clicked.connect(self.close)
            actions.addWidget(close)
        root.addLayout(actions)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            if isinstance(button, _CompactButton):
                button.fit_height()
        install_dialog_edge_resize(self)
        self.finished.connect(self.stop)
        if self._chart_source is not None:
            self._chart_source.altitude_interval_changed.connect(self._update_chart_link)
            self._chart_source.curve_elevation_changed.connect(self._update_chart_link)
        if self._free_basin:
            self._bind_terrain_panel(getattr(parent, 'terrain_raster_panel', None))

    @property
    def mode_key(self):
        return self.mode.currentData() or self._initial_mode

    @property
    def raster_product(self):
        return _RASTER_PRODUCTS.get(self.mode_key) if self._free_basin else None

    @property
    def raster_mode(self):
        return self.mode_key == RASTER_MODE or self.raster_product is not None

    def select_mode(self, key):
        index = self.mode.findData(key)
        if index != -1:
            self.mode.setCurrentIndex(index)

    def _mode_changed(self):
        if self.raster_mode:
            self._pause_automatic_map_link()
            product = self.raster_product
            if product is not None and self.terrain_raster_panel is not None:
                self.terrain_raster_panel.activate_raster(product)
        elif self.terrain_raster_panel is not None:
            self.terrain_raster_panel.cancel_map_activation()
        self.render_data()
        if not self.raster_mode and self.isVisible() and self._paused_automatic_link is not None:
            self._start_free_map_link()

    @property
    def active_row(self):
        if self.threshold_filter.active:
            return -1
        if self.linked_chart_mode == 'Hipsometría' and self.data is not None:
            elevation = self._chart_source.viewer_curve_elevation()
            heights = hypsometric_curve(self.data, self.analysis).get('elevation_m', ())
            if elevation is not None and len(heights):
                return min(range(len(heights)), key=lambda index: abs(heights[index] - elevation))
            return -1
        if self.hovered is None:
            return self.selected
        if self.mode_key=='Dimensiones':
            return self.hovered-len(self.data.dimensions)
        return self.hovered

    @property
    def highlight_opacity(self):
        return (100-self.highlight_transparency.value())/100

    def _change_highlight_transparency(self,value):
        if self.highlight_percentage is not None:
            self.highlight_percentage.setText(f'{value} %')
        self.map.update()
        self.chart.update()
        if self.link and (self.selected>=0 or self.threshold_filter.active):
            self.link.schedule()

    @property
    def display_terrain(self):
        if self.data is None:
            return None
        return self._display_terrain or self.data.terrain

    @property
    def background_date(self):
        if self.sentinel_search is not None:
            return self.sentinel_search.date
        return self.sentinel_date.date().toString(Qt.ISODate)

    @property
    def buffer_distance(self):
        return 1000 * self.buffer_width.value() if self.show_buffer.isChecked() else 0.

    @property
    def map_terrain(self):
        terrain = self.display_terrain
        if terrain is None:
            return None
        distance = self.buffer_distance
        if self.background.currentData() == 'area' and not distance:
            return terrain
        if distance and self._buffer_terrain is not None:
            terrain = self._buffer_terrain
        key = (id(terrain), distance)
        if self._map_terrain_cache is None or self._map_terrain_cache[0] != key:
            from .morphology_buffer import clip_terrain
            masked = clip_terrain(terrain, self.analysis.geometry_wkb, distance, self.analysis.crs_wkt)
            self._map_terrain_cache = key, masked
        return self._map_terrain_cache[1]

    def _change_background(self):
        dated = self.background.currentData() == 'sentinel'
        if self.sentinel_search is not None:
            self.sentinel_search.setVisible(dated)
        else:
            self._date_label.setVisible(dated)
            self.sentinel_date.setVisible(dated)
        self.map.terrain_changed()
        if self.link:
            self.link.schedule()

    def _terrain_paths(self):
        paths = [self.basin.query.dem_path]
        controller = getattr(self.basin, '_resolution_controller', None)
        if controller is not None:
            paths.extend(variant['query'].dem_path for variant in controller.variants.values())
        return tuple(dict.fromkeys(paths))

    def _cancel_buffer(self):
        task, self._buffer_task = self._buffer_task, None
        if task is not None:
            task.callback = None
            task.cancel()

    def _change_buffer(self):
        from .morphology_buffer import covers_buffer

        terrain = self.display_terrain
        distance = self.buffer_distance
        self.buffer_width.setEnabled(bool(distance and terrain is not None))
        if self._buffer_task is not None and distance == self._buffer_task.buffer_m:
            return
        self._cancel_buffer()
        self._buffer_feedback.clear()
        self._buffer_feedback.setToolTip('')
        self.map.terrain_changed()
        if not distance or terrain is None:
            return
        geometry = self.analysis.geometry_wkb
        if covers_buffer(self._buffer_terrain or terrain, geometry, distance):
            return
        resolution = self._active_terrain_resolution()
        resolution = int(resolution) if resolution in (25, 5, 2) else 25
        task = self._buffer_task = _DisplayTerrainTask(
            self.analysis, resolution, self._terrain_paths(), self._buffer_finished,
            buffer_m=distance)
        self._buffer_feedback.setText('Preparando el relieve de los alrededores…')
        if not QgsApplication.taskManager().addTask(task):
            task.error = 'No se pudo iniciar la preparación del buffer.'
            self._buffer_finished(task, False)

    def _buffer_finished(self, task, success):
        if task is not self._buffer_task:
            return
        self._buffer_task = None
        if self.data is None or self.analysis is not self.basin.analysis or task.buffer_m != self.buffer_distance:
            return
        if success and task.result is not None:
            self._buffer_terrain = task.result.terrain
            self._buffer_feedback.clear()
            self.map.terrain_changed()
        else:
            self._buffer_feedback.setText('Vista parcial del buffer')
            self._buffer_feedback.setToolTip(task.error or 'Preparación del buffer cancelada.')

    def _update_background_controls(self):
        has_terrain = self.display_terrain is not None
        self.view.model().item(1).setEnabled(has_terrain)
        for key in ('basin', 'area', 'multidirectional'):
            index = self.background.findData(key)
            if index >= 0:
                self.background.model().item(index).setEnabled(has_terrain)
        self.show_buffer.setEnabled(has_terrain)
        if not has_terrain:
            self.view.setCurrentIndex(0)
            if self.background.currentData() in ('basin', 'area', 'multidirectional'):
                self.background.setCurrentIndex(self.background.findData('plain'))

    def _active_terrain_resolution(self):
        if self._terrain_resolution is not None:
            return self._terrain_resolution
        if self.analysis is not None and self.display_terrain is not None:
            if self.analysis.cell_width == self.analysis.cell_height:
                return self.analysis.cell_width

    def _sync_terrain_buttons(self):
        active = self._active_terrain_resolution()
        self._terrain_buttons.setExclusive(False)
        for resolution, check in self.terrain_resolution_checks.items():
            check.setEnabled(self.data is not None)
            check.setChecked(resolution == active)
        self._terrain_buttons.setExclusive(True)
        if self._terrain_task is not None:
            text = f'Preparando el relieve de {self._terrain_task.resolution} m…'
        elif not self._free_basin:
            text = f'Relieve activo de {fmt(active)} m' if active is not None else ''
        else:
            text = ''
        self._terrain_feedback.setText(text)
        self._terrain_feedback.setToolTip('')

    def _cancel_display_terrain(self):
        task, self._terrain_task = self._terrain_task, None
        if task is not None:
            task.callback = None
            task.cancel()
            self._sync_terrain_buttons()

    def _select_display_terrain(self, resolution):
        if self._terrain_task is not None and self._terrain_task.resolution == resolution:
            self._sync_terrain_buttons()
            return
        self._cancel_display_terrain()
        self._sync_terrain_buttons()
        if self.data is None:
            return
        if self.data.terrain is not None and self.analysis.cell_width == self.analysis.cell_height == resolution:
            self._apply_display_terrain(None, None)
            return
        if self._terrain_resolution == resolution:
            self._apply_display_terrain(self._display_terrain, resolution)
            return
        task = self._terrain_task = _DisplayTerrainTask(
            self.analysis, resolution, self._terrain_paths(), self._display_terrain_finished)
        self._sync_terrain_buttons()
        if not QgsApplication.taskManager().addTask(task):
            task.error = 'No se pudo iniciar la preparación del relieve.'
            self._display_terrain_finished(task, False)

    def _display_terrain_finished(self, task, success):
        if task is not self._terrain_task:
            return
        self._terrain_task = None
        if task.analysis is not self.analysis or self.analysis is not self.basin.analysis or not self.data:
            return
        if success and task.result is not None:
            self._apply_display_terrain(task.result.terrain, task.result.resolution)
            self._terrain_feedback.setToolTip(task.result.provider)
        else:
            self._sync_terrain_buttons()
            text = ('Preparación del relieve cancelada.' if task.isCanceled() else
                    f'MDT de {task.resolution} m no disponible.')
            self._terrain_feedback.setText(text)
            self._terrain_feedback.setToolTip(task.error)

    def _apply_display_terrain(self, terrain, resolution):
        changed = self._display_terrain is not terrain
        self._display_terrain, self._terrain_resolution = terrain, resolution
        self._sync_terrain_buttons()
        if changed:
            self._cancel_buffer()
            self._buffer_terrain = self._map_terrain_cache = None
            if self.link:
                self.link.new_grid()
                self.link.schedule()
        self._update_background_controls()
        self.show_contours.setEnabled(self.display_terrain is not None)
        self.contour_interval.setEnabled(self.display_terrain is not None)
        self._change_buffer()
        if changed and self.show_contours.isChecked():
            self.contours = None
            self.update_contours()
        self.interpretation.schedule()
        self.map.update()

    def eventFilter(self,obj,event):
        if obj is self.table.viewport() and event.type()==QEvent.Leave:
            self.preview_result_row(None)
        return super().eventFilter(obj,event)

    def preview_result_row(self, row):
        if self.linked_chart_mode == 'Hipsometría':
            self.apply_chart_altitude(self._result_elevation(row), 'results')
        else:
            self.preview_row(row)

    def _result_elevation(self, row):
        heights = hypsometric_curve(self.data, self.analysis).get('elevation_m', ()) if self.data else ()
        return float(heights[row]) if row is not None and 0 <= row < len(heights) else None

    def _pin_result_row(self, row, _column):
        if self.linked_chart_mode == 'Hipsometría':
            self.apply_chart_altitude(self._result_elevation(row), 'results', pin=True)

    def preview_row(self,row):
        if row is not None and (self.mode_key == PROFILE_MODE or self.raster_mode or self.threshold_filter.active
                                or not 0 <= row < self.table.rowCount()):
            row = None
        if row == self.hovered:
            return
        if self.hovered is not None:
            previous = self.table.item(self.hovered,0)
            if previous is not None:
                previous.setData(Qt.BackgroundRole,None)
        self.hovered = row
        if row is not None:
            color = '#ffd0dc' if self.highlight_color == HIGHLIGHT else self.highlight_color
            self.table.item(row,0).setBackground(QColor(color))
        self.map.update()
        self.chart.update()

    def load_forms(self):
        query = self.basin.query
        task = self.task = _Compute(self.analysis,query.dem_path,query.directions_path,
                                    self.data.threshold,self._completed,{},GEOMORPHONS)
        self.interval_controls(False)
        if not QgsApplication.taskManager().addTask(task):
            self._completed(task,False)

    def show_context(self):
        if self.data and self.data.official and self.data.official.picture:
            self.view.setCurrentIndex(0)
            self.background.setCurrentIndex(self.background.findData('plain'))
            self.map.context()

    def load_official(self):
        if not self.data or self.official_task is not None:
            return
        self.requery.setEnabled(False)
        self.official_task = OfficialTask(self.analysis,self.data.extent,self.official_finished)
        self.status.setText('Consultando ríos y cuencas del MITECO…')
        if not QgsApplication.taskManager().addTask(self.official_task):
            self.official_finished(self.official_task,False)

    def official_finished(self,task,success):
        if self.official_task is not task:
            return
        self.official_task = None
        self.requery.setEnabled(True)
        if (not self.data or not self.isVisible() or self.basin._disposed or
                task.analysis is not self.basin.analysis or task.analysis is not self.analysis):
            return
        result = task.result if success else Official(notice='Consulta cancelada. Pulsa Actualizar MITECO.')
        result.prepare()
        self.data.official = self.official = result
        self.map.cache = None
        if self.link:
            self.link.new_grid()
        if self.mode_key==MODE:
            self.render_data()

    def official_rows(self):
        result = self.data.official
        rows = result.rows if result else ()
        self._rows(['Río y código','Subcuenca','Área (ha)','Cauce (m)'],[
            (r.name+'\n'+r.river,r.code,self._table_number(r.inside_m2/1e4,3,previous_digits=5),
             fmt(r.length_m,2)) for r in rows])
        self.table.verticalHeader().show()
        self.table.setWordWrap(False)
        self.table.horizontalHeaderItem(2).setToolTip('Superficie de la subcuenca dentro de la divisoria activa')
        self.table.horizontalHeaderItem(3).setToolTip('Longitud del tramo oficial dentro de la divisoria activa')
        self.table.verticalHeader().setDefaultSectionSize(2*self.table.fontMetrics().height()+6)
        for i,r in enumerate(rows):
            item = self.table.item(i,1)
            if not r.polygons:
                item.setToolTip('El cauce cruza la divisoria. Su subcuenca queda fuera.')
            else:
                item.setToolTip('Subcuenca oficial · '+r.code+' · '+fmt(r.area_km2,5)+' km²'+
                                (' · Contiene el cierre' if r.outlet else ''))
            if r.outlet:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
        self.context.setEnabled(bool(result and result.picture))
        self.legend.setText('Pulsa el mapa para identificar una subcuenca.' if self._map_only else
                            'Cada barra corresponde a una fila. Las áreas y longitudes se recortan a la divisoria.')
        if result is None:
            self.legend.setText('Consultando la cartografía oficial del MITECO…')
            self.status.setText('Consultando la cartografía oficial del MITECO…')
            return
        parts = []
        if result.principal:
            parts.append('Cuenca principal en el cierre · '+result.principal)
        codes = [r for r in rows if r.outlet]
        for r in codes:
            parts.append('Subcuenca · '+r.name+' · '+r.code)
            if r.area_km2 is not None:
                parts.append('Área oficial '+fmt(r.area_km2,4)+' km²')
        wms_codes = {label.split(' · ')[-1] for label in result.subbasin.split(' / ')}
        if result.subbasin and wms_codes!={r.code for r in codes}:
            parts.append('Subcuenca WMS · '+result.subbasin)
        if not rows:
            self.legend.setText('Sin mediciones de intersección disponibles. Consulta el aviso del servicio.')
        if rows:
            coverage = 100*sum(r.inside_m2 for r in rows)/self.data.area
            parts.append('Cobertura '+fmt(coverage,2)+' %')
            if not any(r.length_m for r in rows) and result.picture:
                self.legend.setText('Ningún tramo oficial cruza la divisoria. Pulsa Entorno WMS para ver los ríos cercanos.')
        if result.notice:
            parts.append(result.notice)
        if self._chart_view or (self._map_only and rows):
            self.status.setText(result.notice or '')
        else:
            self.status.setText('    |    '.join(parts) or 'Sin clasificación oficial para esta zona.')

    def select_row(self,row):
        if row is not None and 0 <= row < self.table.rowCount():
            QToolTip.hideText()
            self.threshold_filter.check.setChecked(False)
            self.preview_row(None)
            self.table.selectRow(row)
            self.table.scrollToItem(self.table.item(row,0))
            self._pin_result_row(row, 0)

    def pick_qgis(self,checked):
        if self.qgis_chart_mode:
            self._chart_picking = checked
            if not checked:
                self._chart_map.clear_hover()
            return
        if self.link:
            if checked:
                self.link.start_picking()
            else:
                self.link.stop_picking()

    def show_qgis(self):
        self._automatic_link = self._paused_automatic_link = None
        if self.link and self.link.visible:
            self.link.hide()
        else:
            self._show_qgis()
            if self.link and self.link.resume_picking and not self.qgis_chart_mode:
                self.link.start_picking()
        if self.qgis_chart_mode:
            self._configure_chart_picker()

    def _show_qgis(self):
        if not self.data:
            return
        from .morphology_layer import MorphologyLayer
        try:
            if self.link is None:
                self.link = MorphologyLayer(self)
            self.link.show()
            self.pick.setEnabled(True)
        except (RuntimeError, ValueError, OSError) as exc:
            if self.link:
                self.link.stop_picking()
            self.pick.setEnabled(False)
            self.link = None
            self.status.setText('No se pudo mostrar la capa. '+str(exc))

    def _pause_automatic_map_link(self):
        if self.link is not None and self.link is self._automatic_link and self.link.visible:
            self.link.hide()
            self._paused_automatic_link = self.link

    def _start_free_map_link(self):
        if not self._link_on_show or not self._free_basin or self.raster_mode:
            return
        if self.link is None or self.link is self._paused_automatic_link:
            self._paused_automatic_link = None
            self._show_qgis()
            self._automatic_link = self.link
        if self.link and self.link.visible:
            self.link.start_picking()
            self.link.schedule()

    def showEvent(self,event):
        super().showEvent(event)
        self._configure_chart_picker()
        if self.data and self.analysis is self.basin.analysis:
            self._update_chart_link()
            self._start_free_map_link()
            self._change_buffer()
            self.interpretation.schedule()
            self.threshold_filter.refresh()

    def hideEvent(self,event):
        self._chart_map.release()
        self.clear_chart_hover()
        if self.terrain_raster_panel is not None:
            self.terrain_raster_panel.cancel_map_activation()
        self._cancel_display_terrain()
        self._cancel_buffer()
        if self.sentinel_search is not None:
            self.map.stop()
        self.threshold_filter.cancel()
        if self._morphology_export:
            self._morphology_export.cancel()
        self.interpretation.stop()
        if self.link:
            self.link.stop_picking()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            if self.qgis_chart_mode and self.pick.isChecked():
                self._chart_map.pause()
                event.accept()
                return
            if self.link:
                handled = self.link.escape_picking()
            else:
                canvas = getattr(self.basin.iface, 'mapCanvas', lambda: None)()
                handled = clear_selection_labels(canvas)
            if handled:
                event.accept()
                return
        super().keyPressEvent(event)

    def stop(self,*_,keep_picker=False):
        self._chart_map.release()
        self.clear_chart_hover()
        self.map.clear_profile_hover()
        self._cancel_display_terrain()
        self._cancel_buffer()
        self.threshold_filter.cancel()
        if self._morphology_export:
            self._morphology_export.cancel()
        self.map.stop()
        self.interpretation.stop()
        if self.official_task is not None:
            self.official_task.callback = None
            self.official_task.cancel()
            self.official_task = None
            self.requery.setEnabled(True)
        if self.link and not keep_picker:
            self.link.timer.stop()
            self.link.stop_picking()
        if self.task is not None:
            self.task.callback = None
            variable = self.task.variable
            self.task.cancel()
            self.task = None
            if self.data:
                self.interval_controls(True)
                if variable!=GEOMORPHONS:
                    self.render_data()

    def sync(self):
        basin = self.basin
        ready = basin._flow_animation_available()
        if not ready:
            self.stop()
            self.analysis = None
            self._display_terrain = self._terrain_resolution = None
            self._buffer_terrain = self._map_terrain_cache = None
            self._busy('Esperando a que finalice el cálculo de la divisoria activa…')
            self.apply.setEnabled(False)
            return
        if self.analysis is basin.analysis and (self.data is not None or self.task is not None):
            if self._outlet_changed:
                self.compute()
                return
            if (self.mode_key == GEOMORPHONS and not self.raster_mode and self.data
                    and self.data.geomorphons is None and not self.task):
                self.render_data()
            if self.mode_key==MODE and not self.official:
                self.load_official()
            return
        self.stop()
        self._display_terrain = self._terrain_resolution = None
        self._buffer_terrain = self._map_terrain_cache = None
        self.link = self.contours = self.official = None
        self._automatic_link = self._paused_automatic_link = None
        self.widths = {}
        a = self.analysis = basin.analysis
        if self.title is not None:
            self.title.setText(f'Morfología    ·    {fmt(a.area_m2/1e6,6)} km²    ·    MDT {fmt(a.cell_width)} m'
                               f'    ·    X {fmt(a.outlet_x)}    Y {fmt(a.outlet_y)}')
        cell=a.cell_width*a.cell_height
        self.threshold.setRange(min(cell,a.area_m2),max(cell,a.area_m2))
        self.threshold.setSingleStep(max(cell,a.area_m2*.001))
        self.threshold.setValue(min(a.area_m2,recommended_threshold(a.area_m2,cell)))
        self.compute()

    def prepare_general_open(self):
        restore_layout = self._chart_view or self._map_only or self.qgis_chart_mode is not None
        self._set_chart_entry(None)
        self._set_chart_view(False)
        if restore_layout:
            self._map_only = False
            self.render_data()
        if self._initial_mode in (PROFILE_MODE, RASTER_MODE):
            self._initial_mode = 'Altitud'
            if self.mode_key in (PROFILE_MODE, RASTER_MODE):
                self.select_mode(self._initial_mode)
        if self._link_on_show:
            return
        self._link_on_show = True
        if self.isVisible() and self.data and self.analysis is self.basin.analysis:
            self._start_free_map_link()

    def show_hypsometry(self):
        self._show_chart_3d('Hipsometría', map_only=True, link_chart=True)

    def show_altitude(self):
        self._show_chart_3d('Altitud', map_only=True, link_chart=True)

    def set_outlet_minimum(self, enabled):
        """Apply the analysis window's altitude reference without changing its physical MDT."""
        enabled = self._free_basin and bool(enabled)
        if self.use_outlet_minimum == enabled:
            return
        self.use_outlet_minimum = enabled
        self._outlet_changed = True
        self.clear_chart_hover()
        if self.isVisible():
            self.sync()

    @property
    def linked_chart_mode(self):
        mode = self.qgis_chart_mode
        return mode if mode != PROFILE_MODE else None

    @property
    def qgis_chart_mode(self):
        mode = self.mode_key
        return mode if self._chart_source is not None and mode == self._chart_entry else None

    def _set_chart_entry(self, mode):
        if mode != self._chart_entry:
            self._chart_map.release()
            self.clear_chart_hover()
            self._chart_entry = mode

    def _configure_chart_picker(self):
        if self.qgis_chart_mode:
            ready = self.isVisible() and self._chart_map.bind()
            self.pick.setToolTip(_CHART_PICK_TOOLTIP)
            self.pick.setEnabled(ready and self.data is not None)
            self.pick.setChecked(ready and self._chart_picking)
        else:
            self._chart_map.release()
            self.pick.setToolTip(_QGIS_PICK_TOOLTIP)
            visible_layer = self.link is not None and self.link.visible
            self.pick.setEnabled(visible_layer)
            canvas = self._chart_map.canvas
            if canvas is not None and not sip.isdeleted(canvas):
                picker = self.link.picker if visible_layer else None
                self.pick.setChecked(picker is not None and canvas.mapTool() is picker)

    def linked_altimetry(self):
        if self.linked_chart_mode == 'Altitud':
            return self._chart_source.distribution
        return None

    def chart_highlight(self):
        if self.threshold_filter.active:
            return None
        if self.linked_chart_mode == 'Altitud':
            return self._chart_source.viewer_altitude_interval()
        if self.linked_chart_mode == 'Hipsometría':
            elevation = self._chart_source.viewer_curve_elevation()
            if elevation is not None:
                return elevation, QColor(HYPSOMETRY_HIGHLIGHT_COLOR)
        return None

    def _update_chart_link(self, _selection=None):
        if not self.isVisible() or not self.linked_chart_mode:
            return
        if self.linked_chart_mode == 'Altitud':
            self.set_interval(self._chart_source.contour_interval.value())
            self.export_excel.setEnabled(self.data is not None and bool(self._chart_source.distribution.rows))
        self.map.update()
        self.chart.update()

    def apply_chart_altitude(self, elevation, origin, *, pin=False, point=None):
        mode = self.linked_chart_mode
        if mode is None:
            return False
        if elevation is None:
            self.clear_chart_hover(origin)
            return False
        if self.threshold_filter.active:
            if not pin:
                self.clear_chart_hover(origin)
                return False
            self.threshold_filter.check.setChecked(False)
        self._chart_hover = None if pin else (mode, origin)
        if mode == 'Altitud':
            return self._chart_source.set_viewer_altitude(elevation, pin=pin)
        return self._chart_source.set_viewer_hypsometry(elevation, pin=pin, point=point)

    def clear_chart_hover(self, origin=None):
        if self._chart_hover is None:
            return
        mode, previous = self._chart_hover
        if origin is not None and origin != previous:
            return
        self._chart_hover = None
        if mode == 'Altitud':
            self._chart_source.set_viewer_altitude(None)
        else:
            self._chart_source.set_viewer_hypsometry(None)

    def show_course_profile(self, profile):
        if self.course_profile is not profile:
            self.course_profile = profile
            profile.view_3d_changed.connect(self._update_course_profile)
        if self.mode.count() and self.mode.findData(PROFILE_MODE) == -1:
            raster_index = self.mode.findData(RASTER_MODE)
            index = self.mode.count() if raster_index == -1 else raster_index
            self.mode.insertItem(index, PROFILE_MODE, PROFILE_MODE)
        self._show_chart_3d(PROFILE_MODE, link_chart=True)

    def _update_course_profile(self):
        if self.mode_key == PROFILE_MODE:
            self.map.update()

    def _bind_terrain_panel(self, panel):
        if panel is self.terrain_raster_panel:
            return
        if self.terrain_raster_panel is not None:
            self.terrain_raster_panel.raster_3d_changed.disconnect(self._sync_terrain_raster)
        self.terrain_raster_panel = panel
        if panel is not None:
            panel.raster_3d_changed.connect(self._sync_terrain_raster)

    def show_terrain_raster(self, raster_panel):
        self._bind_terrain_panel(raster_panel)
        if self.mode.count() and self.mode.findData(RASTER_MODE) == -1:
            self.mode.addItem(RASTER_MODE, RASTER_MODE)
        self._show_chart_3d(RASTER_MODE, map_only=True)
        self._update_terrain_raster()

    def current_terrain_raster(self):
        if not self.raster_mode or self.terrain_raster_panel is None:
            return None
        raster = self.terrain_raster_panel.raster_3d_data()
        product = self.raster_product
        if raster is None or (product is not None and raster['key'] != product):
            return None
        layer = raster['layer']
        if sip.isdeleted(layer) or not layer.isValid() or layer.renderer() is None:
            return None
        return raster

    def _terrain_raster_legend(self, raster):
        if raster is None:
            return 'Selecciona un ráster en Morfología y Drenaje.'
        return raster.get('title', raster['layer'].name())

    def _sync_terrain_raster(self):
        product = self.raster_product
        if product is not None and self.terrain_raster_panel.active_raster_key not in (None, product):
            self.select_mode(RASTER_MODE)
        else:
            self._update_terrain_raster()

    def _update_terrain_raster(self):
        if not self.raster_mode:
            return
        raster = self.current_terrain_raster()
        if self._free_basin and self.mode_key == RASTER_MODE:
            title = (raster.get('title') or raster['layer'].name()) if raster else ''
            self.mode.setToolTip(f'{RASTER_MODE} · {title}' if title else RASTER_MODE)
        self.legend.setText(self._terrain_raster_legend(raster))
        self.map.update()

    def _set_raster_transparency(self, active):
        slider = self.highlight_transparency
        previous = self._previous_highlight_transparency
        if active and previous is None:
            self._previous_highlight_transparency = slider.value()
            slider.setAccessibleName('Transparencia del ráster')
            slider.setToolTip('Ajusta la transparencia del ráster completo entre 0 % y 100 %.')
            slider.setValue(self._raster_transparency)
        elif not active and previous is not None:
            self._raster_transparency = slider.value()
            self._previous_highlight_transparency = None
            slider.setAccessibleName('Transparencia del resaltado')
            slider.setToolTip('Con 0 % el resaltado es opaco. Con 100 % es invisible.')
            slider.setValue(previous)

    def _set_chart_view(self, enabled):
        enabled = self._free_basin and enabled
        if enabled == self._chart_view:
            return
        self._chart_view = enabled
        self._terrain_label.setText('MDT' if enabled else 'Resolución MDT')
        origin, target = (self._terrain_row, self._view_row) if enabled else (self._view_row, self._terrain_row)
        origin.removeWidget(self.pdf)
        target.addWidget(self.pdf)
        if enabled:
            self._parameters_panel.hide()
            self.qgis.hide()
            self.legend.hide()

        previous = selected = self.background.currentData()
        if enabled and selected in _GENERAL_BACKGROUNDS:
            self._general_background = selected
            selected = 'basin'
        elif not enabled and self._general_background is not None:
            selected, self._general_background = self._general_background, None
        with QSignalBlocker(self.background):
            self.background.clear()
            for label, key in _BACKGROUNDS:
                if not enabled or key not in _GENERAL_BACKGROUNDS:
                    self.background.addItem(label, key)
            self.background.setCurrentIndex(self.background.findData(selected))
            if self.data is not None:
                self._update_background_controls()
        self.background.set_caption(self.background.currentText())
        if self.background.currentData() != previous:
            self._change_background()
        self.threshold_filter.refresh()

    def _show_chart_3d(self, mode, *, map_only=False, link_chart=False):
        if self._free_basin:
            self._link_on_show = False
            self._pause_automatic_map_link()
            if link_chart and self.link is not None and self.link.visible:
                self.link.stop_picking()
        # The entry point selects the layout, independently of the variable.
        previous = self._map_only
        previous_chart_view = self._chart_view
        previous_link = self.qgis_chart_mode
        self._set_chart_entry(mode if link_chart else None)
        self._chart_picking = link_chart
        self._map_only = self._free_basin and map_only
        self._set_chart_view(True)
        self._initial_mode = mode
        current = self.mode_key
        self.select_mode(self._initial_mode)
        if current == self.mode_key and (previous != self._map_only
                                                   or previous_chart_view != self._chart_view
                                                   or previous_link != self.qgis_chart_mode):
            self.render_data()
        if self.isVisible():
            self._configure_chart_picker()
        self.view.setCurrentIndex(self.view.findData('3d'))

    def _busy(self,message):
        self.preview_row(None)
        self.data = self.field = self.contours = None
        self.threshold_filter.refresh()
        self._sync_terrain_buttons()
        self.show_buffer.setEnabled(False)
        self.buffer_width.setEnabled(False)
        self._buffer_feedback.clear()
        self.interpretation.stop()
        self.statistics = ()
        self.statistics_box.hide()
        self.show_contours.setEnabled(False)
        self.contour_interval.setEnabled(False)
        if self.contour_labels is not None:
            self.contour_labels.setEnabled(False)
        self.interval_controls(False)
        if not self.analysis:
            self.link = None
        self.map.mesh = self.map.base = self.map.cache = self.map.photo = None
        self.qgis.setEnabled(False)
        if not self.link:
            self.pick.setEnabled(False)
            self.qgis.setText('Ver en QGIS')
        self.status.setText(message)
        self.table.setRowCount(0)
        self.export_excel.setEnabled(False)
        self.save_image.setEnabled(False)
        for control in (self.mode,self.reset,self.csv,self.pdf,self.relative,self.apply,self.threshold):
            if control is not None:
                control.setEnabled(False)
        self.map.update()
        self.chart.update()

    def compute(self,*_):
        self.stop(keep_picker=True)
        self._outlet_changed = False
        self._busy('Analizando las cotas, las secciones y la conectividad D8…')
        query = self.basin.query
        task = self.task = _Compute(self.analysis,query.dem_path,query.directions_path,
                                    self.threshold.value(),self._completed,self.widths.copy(),
                                    with_thresholds=self._free_basin, outlet_adjusted=self.use_outlet_minimum)
        if not QgsApplication.taskManager().addTask(task):
            self.task = None
            self.status.setText('No se pudo iniciar el cálculo de morfología.')
            self.apply.setEnabled(True)

    def _completed(self,task,success):
        if task is not self.task:
            return
        self.task = None
        if self.basin._disposed or not self.isVisible():
            return
        if self.analysis is not self.basin.analysis or not self.basin._flow_animation_available():
            self.sync()
            return
        if task.variable==GEOMORPHONS:
            self.data.geomorphons = task.result if success else None
            self.forms_error = '' if success else (task.error or 'Cálculo cancelado.')
            self.map.cache = None
            if self.link:
                self.link.new_grid()
            self.interval_controls(True)
            self.render_data()
            return
        if task.variable:
            self.interval_controls(True)
            if success and task.result is not None:
                fields = self.data.distributions
                index = next(i for i,f in enumerate(fields) if f.name==task.variable)
                fields[index] = task.result
                self.widths[task.variable] = task.result.width
                self.map.cache = None
                if self.link:
                    self.link.new_grid()
                self.render_data()
            else:
                self.set_interval(self.field.width)
                self.interpretation.schedule()
                self.status.setText(task.error or 'Reclasificación cancelada.')
            return
        self.apply.setEnabled(True)
        self.threshold.setEnabled(True)
        if not success or task.result is None:
            self.status.setText(task.error or 'Cálculo cancelado.')
            return
        self.data = task.result
        self._sync_terrain_buttons()
        self.forms_error = ''
        self.data.official = self.official
        if not self.mode.count():
            west,south,east,north = self.data.extent
            self.map.angle = -67 if north-south > east-west else -22
        if self.link:
            self.link.new_grid()
        self.interval_controls(True)
        self.show_contours.setEnabled(self.display_terrain is not None)
        self.contour_interval.setEnabled(self.display_terrain is not None)
        if self._manual_contour_geometry != self.analysis.geometry_wkb and (
                self._free_basin or not self.show_contours.isChecked()):
            self._manual_contour_geometry = None
            height = self.data.distributions[0]
            with QSignalBlocker(self.contour_interval):
                self.contour_interval.setValue(suggest_contour_interval(height.minimum,height.maximum))
        self._update_background_controls()
        self._change_buffer()
        for control in (self.mode,self.reset,self.csv,self.pdf,self.relative):
            if control is not None:
                control.setEnabled(True)
        previous = self.mode_key
        with QSignalBlocker(self.mode):
            self.mode.clear()
            if self._free_basin:
                modes = _FREE_MODES.items()
            else:
                names = ('Dimensiones', *(field.name for field in self.data.distributions),
                         'Hipsometría', MODE, GEOMORPHONS)
                modes = ((name, name) for name in names)
            for key, label in modes:
                self.mode.addItem(label, key)
            if self.course_profile is not None:
                self.mode.addItem(PROFILE_MODE, PROFILE_MODE)
            if self.terrain_raster_panel is not None:
                self.mode.addItem(RASTER_MODE, RASTER_MODE)
            self.select_mode(previous)
        self.render_data()
        self.update_contours()
        if self.link is None or self.link is self._paused_automatic_link:
            self._start_free_map_link()

    def interval_controls(self,enabled):
        for widget in (self.mode,self.interval,self.automatic,self.apply,self.qgis,self.pdf,self.csv):
            if widget is not None:
                widget.setEnabled(enabled)
        self.export_excel.setEnabled(enabled and self._free_basin and self.table.rowCount() > 0)
        self.save_image.setEnabled(enabled and self._free_basin and self.data is not None)

    def set_interval(self,width):
        self.interval.blockSignals(True)
        self.interval.setValue(width)
        self.interval.blockSignals(False)

    def change_interval(self,width):
        if self.linked_chart_mode == 'Altitud':
            source = self._chart_source
            if self.field is None:
                return
            minimum, maximum = self.field.minimum, self.field.maximum
            try:
                altitude_edges(minimum, maximum, width)
            except ValueError as exc:
                self.set_interval(source.contour_interval.value())
                self.status.setText(str(exc))
                return
            source.contour_interval.setValue(width or initial_interval(minimum, maximum))
            self.set_interval(source.contour_interval.value())
            self.status.setText('')
            return
        field = self.field
        if not self.data or not field or field.name==GEOMORPHONS or width == field.width or self.task:
            return
        try:
            edges = altitude_edges if self._free_basin and field.name == 'Altitud' else distribution_edges
            edges(field.minimum,field.maximum,width)
        except ValueError as exc:
            self.set_interval(field.width)
            self.status.setText(str(exc))
            return
        query = self.basin.query
        self.interval_controls(False)
        self.interpretation.stop()
        self.status.setText('Recalculando los intervalos sobre la malla original…')
        task = self.task = _Compute(self.analysis,query.dem_path,query.directions_path,
                                    self.data.threshold,self._completed,{field.name:width},field.name,
                                    previous=field,with_thresholds=self._free_basin,
                                    outlet_adjusted=self.use_outlet_minimum)
        if not QgsApplication.taskManager().addTask(task):
            self._completed(task,False)

    def _edit_contour_interval(self, interval):
        self.update_contours()
        if self._free_basin and self.data and self.contour_interval.value() == interval:
            self._manual_contour_geometry = self.analysis.geometry_wkb

    def _label_contours(self, checked):
        if self.contours is None:
            return
        # Label visibility never requires a second pass over the terrain.
        self.contours.show_labels = checked
        self.map.cache = self.map.preview_texture = None
        self.map.update()
        if self.link:
            self.link.schedule()

    def update_contours(self,*_):
        if not self.data:
            return
        interval = self.contour_interval.value()
        if self.show_contours.isChecked() and self.display_terrain is not None:
            try:
                labels = self.contour_labels.isChecked() if self.contour_labels is not None else None
                self.contours = build_contours(self.display_terrain, interval, show_labels=labels)
            except ValueError as exc:
                if self.contours:
                    with QSignalBlocker(self.contour_interval):
                        self.contour_interval.setValue(self.contours.interval)
                else:
                    self.show_contours.setChecked(False)
                self.status.setText(str(exc))
                return
        else:
            self.contours = None
        if self.contour_labels is not None:
            self.contour_labels.setEnabled(self.contours is not None)
        self.interpretation.schedule()
        self.status.setText(self.description)
        self.map.update()
        if self.link:
            self.link.schedule()

    def metric_changed(self,*_):
        self.metrics[self.mode_key] = self.plot_metric.currentText()
        self._update_statistics()
        self.interpretation.schedule()
        self.threshold_filter.refresh()
        self.chart.update()

    def _update_statistics(self):
        data = self.data
        mode = self.mode_key
        values = None
        title = 'Estadísticos'
        if data is not None and mode == 'Dimensiones':
            values = data.section_statistics
            title = 'Estadísticos de anchura'
            km = self.plot_metric.currentText() == 'Anchura (km)'
            unit, factor = ('km', .001) if km else ('m', 1.)
        elif data is not None and mode == 'Hipsometría':
            field = data.distributions[0]
            values, unit, factor = hypsometric_statistics(data), field.unit, 1.
            title = 'Estadísticos de altitud'
        elif self.field is not None and mode != GEOMORPHONS:
            values, unit, factor = self.field.statistics, self.field.unit, 1.
        self.statistics = tuple((label, getattr(values, key) * factor, unit)
                                for label, key in _STATISTICS) if values is not None else ()
        self.statistics_box.setVisible(bool(self.statistics))
        if self.statistics:
            self.statistics_box.setTitle(title)
            for (_, key), (_, value, unit) in zip(_STATISTICS, self.statistics):
                self._stat_values[key].setText(fmt(value, 3) + ' ' + unit)

    def _table_number(self, value, digits, *, previous_digits=None):
        if self._free_basin and value is not None:
            return f'{value:.{digits}f}'.replace('.', ',')
        return fmt(value, digits if previous_digits is None else previous_digits)

    def _rows(self,headers,rows):
        table=self.table
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        centered = range(len(headers)-2,len(headers)) if self._free_basin else range(0)
        for column in centered:
            table.horizontalHeaderItem(column).setTextAlignment(Qt.AlignCenter)
        table.setRowCount(len(rows))
        for i,row in enumerate(rows):
            for j,text in enumerate(row):
                item=QTableWidgetItem(str(text))
                if j in centered:
                    item.setTextAlignment(Qt.AlignCenter)
                elif j:
                    item.setTextAlignment(Qt.AlignRight|Qt.AlignVCenter)
                item.setToolTip(str(text))
                table.setItem(i,j,item)

    def render_data(self,*_):
        mode = self.mode_key
        profile_mode = mode == PROFILE_MODE
        raster_mode = self.raster_mode
        linked_chart = profile_mode or raster_mode
        chart_mode = self.linked_chart_mode
        if self._chart_hover is not None and self._chart_hover[0] != chart_mode:
            self.clear_chart_hover()
        if not profile_mode:
            self.map.clear_profile_hover()
        if self._free_basin:
            self.mode.set_caption(self.mode.currentText() or _FREE_MODES.get(mode, mode))
            show_results = not self._map_only and not raster_mode
            self.results_toggle.setVisible(show_results)
            self.results_pane.setVisible(show_results and self.results_toggle.isChecked())
            self.chart.setVisible(not self._map_only and not linked_chart)
            self.interpretation.panel.setVisible(not self._map_only and not linked_chart)
            self.legend.setVisible(not self._chart_view and not raster_mode)
            for control in (self.qgis, self.threshold_filter):
                control.setVisible(not self._chart_view and not linked_chart)
        self._configure_chart_picker()
        self.relative.setVisible(mode == 'Hipsometría' and (not self._map_only or chart_mode == mode))
        self.plot_metric.setVisible(not self._map_only and not linked_chart and mode != 'Hipsometría')
        data = self.data
        if data is None:
            return
        self.preview_row(None)
        self.hovered = None
        self.selected = self.dimension_row = -1
        self.chart.hit = None
        self._set_raster_transparency(raster_mode)
        self.field = None if raster_mode else next((field for field in data.distributions if field.name == mode), None)
        if mode == GEOMORPHONS and not raster_mode:
            self.field = data.geomorphons or Geomorphons.empty(data.distributions[0].image.shape)
        else:
            self.forms_error = ''
        for control in (self.start_label,self.threshold,self.apply):
            control.setVisible(not self._chart_view and not linked_chart and mode not in (MODE,GEOMORPHONS))
        for control in (self.context,self.requery):
            control.setVisible(mode==MODE)
        self.table.setWordWrap(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.plot_metric.blockSignals(True)
        self.plot_metric.clear()
        self.plot_metric.addItems({'Dimensiones':['Anchura (m)','Anchura (km)'],
                                   MODE:METRICS, GEOMORPHONS:['Área (ha)','Área (m²)','% válido']}.get(
                                       mode,['% válido','Área (ha)','Área (m²)']))
        self.plot_metric.setCurrentText(self.metrics.get(mode,''))
        self.plot_metric.blockSignals(False)
        for control in (self.interval_label,self.interval,self.automatic):
            control.setVisible(not self._chart_view and self.field is not None and mode!=GEOMORPHONS)
        if self._parameters_panel is not None:
            options = self._parameters_panel.findChildren(QWidget, options=Qt.FindDirectChildrenOnly)
            self._parameters_panel.setVisible(any(not widget.isHidden() for widget in options))
        if self.field and mode!=GEOMORPHONS:
            self.interval.setSuffix(' '+self.field.unit)
            width = self._chart_source.contour_interval.value() if chart_mode == 'Altitud' else self.field.width
            self.set_interval(width)
        self.table.blockSignals(True)
        self.table.clearSelection()
        self.table.scrollToTop()
        if raster_mode:
            self._rows(['Indicador','Valor','Unidad'], [])
            self._update_terrain_raster()
            self.status.clear()
        elif mode=='Dimensiones':
            rows = []
            for name,unit,value,_ in data.dimensions:
                if unit == 'km²':
                    text = self._table_number(value,3,previous_digits=5)
                elif unit == '%':
                    text = self._table_number(value,2,previous_digits=5)
                else:
                    text = fmt(value,5)
                rows.append((name,text,unit))
            rows.extend(('Anchura a '+fmt(x,2)+' m',fmt(w,3),'m') for x,w,*_ in data.sections)
            self._rows(['Indicador','Valor','Unidad'],rows)
            for i,(_,_,_,definition) in enumerate(data.dimensions):
                self.table.item(i,0).setToolTip(definition)
            origin = 'cierre' if data.outlet_hypsometry is not None else 'mínimo'
            self.legend.setText('● Naranja · cierre     ▲ Cota máxima     Azul · curso principal\n'
                                f'Discontinua · eje desde el {origin}     Granate · anchura máxima')
            self.status.setText(data.note+' Pulsa en el gráfico para recorrer las secciones.')
        elif mode==MODE:
            self.official_rows()
        elif mode==GEOMORPHONS:
            f = self.field
            self._rows(['Forma del relieve','Área (ha)','% válido'], [
                (f'{i} · {name}',self._table_number(area/1e4,3,previous_digits=5),
                 self._table_number(100*area/f.valid_m2,2) if f.valid_m2 else '—')
                for i,(name,area) in enumerate(zip(LANDFORMS,f.area),1)
            ] if data.geomorphons is not None else [])
            for i,color in enumerate(LANDFORM_COLORS[:self.table.rowCount()]):
                self.table.item(i,0).setData(Qt.DecorationRole,QColor(color))
            if data.geomorphons is not None:
                self.status.setText(scale_description(self.analysis)+' Cobertura válida '+
                                    fmt(100*f.valid_m2/data.area,2)+' %.')
                self.legend.setText('Pasa el ratón para localizar una forma. Pulsa para fijar la selección.')
            else:
                self.legend.setText(self.forms_error or 'Calculando formas del relieve sobre el MDT…')
                self.status.setText(scale_description(self.analysis))
        elif profile_mode:
            profile = self.course_profile
            rows = []
            if profile is not None and len(profile.rows):
                length = profile.rows[-1, 0]
                rows = [('Longitud total (L)', fmt(length, 3), 'km'),
                        ('Longitud L10–85', fmt(.75 * length, 3), 'km')]
            self._rows(['Indicador','Valor','Unidad'], rows)
            self.legend.clear()
            self.status.clear()
        elif mode=='Hipsometría':
            curve=hypsometric_curve(data,self.analysis)
            self._rows(['Superficie superior (%)','Cota (m)'],
                [(self._table_number(100*x,2),fmt(h,2))
                 for x,h in zip(curve.get('fraction',[]),curve.get('elevation_m',[]))])
            self.legend.setText('Amarillo · Superficie bajo la cota. Fíjala en QGIS, el relieve o la curva de Análisis de cuenca.'
                                if chart_mode else
                                'Pulsa el mapa, una fila o la curva para marcar el terreno desde esa cota hacia arriba.')
            reference = (' La cota del cierre fija el mínimo de la distribución.'
                         if getattr(data, 'outlet_hypsometry', None) is not None else '')
            self.status.setText('La curva indica qué parte de la superficie válida se encuentra a partir de cada cota. '
                'La opción adimensional normaliza tanto la superficie como el desnivel.' + reference)
        else:
            f=self.field
            self._rows(['Intervalo ('+f.unit+')','Área (ha)','% válido'],[
                (fmt(f.edges[i],3 if f.width else 5)+' – '+fmt(f.edges[i+1],3 if f.width else 5),
                 self._table_number(v/1e4,3,previous_digits=5),self._table_number(100*v/f.valid_m2,2))
                for i,v in enumerate(f.area)])
            colors = _ramp(len(f.area),False)
            for i,color in enumerate(colors):
                self.table.item(i,0).setData(Qt.DecorationRole,color)
            count = str(len(f.area))+' intervalos' if len(f.area)>1 else '1 intervalo'
            prompt = ('Pulsa el mapa para resaltar una zona.' if self._map_only else
                      'Pulsa el mapa, una barra o una fila para resaltar la zona.')
            self.legend.setText(count+' · '+prompt)
            definition={'TRI de Riley':'Raíz de la suma de las diferencias cuadráticas con las ocho celdas vecinas.',
                        'Pendiente D8':'Máximo descenso local entre ocho vecinos. Las depresiones aportan pendiente cero.',
                        'Altitud':'Distribución de cotas ponderada por la superficie de cada celda.'}[mode]
            if mode=='Altitud' and getattr(data,'outlet_hypsometry',None) is not None:
                definition += ' La cota del cierre fija el mínimo de la distribución.'
            self.status.setText(f'{definition} Media {fmt(f.mean)} {f.unit} · desviación típica {fmt(f.deviation)} {f.unit}'
                                f' · cobertura válida {fmt(100*f.valid_m2/data.area,2)} %.')
        if self._chart_view and mode != MODE:
            self.status.setText('')
        if chart_mode == 'Altitud':
            self.legend.setText('Explora la altitud en QGIS, el relieve o el histograma. Pulsa para fijar la franja.')
        self._update_statistics()
        if not self._map_only:
            self.table.fit_columns(wrap_labels=mode=='Dimensiones')
        self.table.blockSignals(False)
        distribution = self.linked_altimetry()
        has_export = bool(distribution.rows) if distribution is not None else self.table.rowCount() > 0
        self.export_excel.setEnabled(self._free_basin and has_export)
        self.save_image.setEnabled(self._free_basin)
        self.description = self.status.text()
        self.interpretation.schedule()
        self.threshold_filter.refresh()
        self.map.update()
        self.chart.update()
        if self.link and self.data:
            self.link.schedule()
        if mode==MODE and not self.official:
            self.load_official()
        if (mode == GEOMORPHONS and not raster_mode and data.geomorphons is None
                and not self.task and not self.forms_error):
            self.load_forms()

    def clear_highlight(self):
        self.clear_chart_hover()
        if self.linked_chart_mode == 'Altitud':
            self._chart_source.clear_viewer_altitude_selection()
        elif self.linked_chart_mode == 'Hipsometría':
            self._chart_source.clear_point_selection()
        elif self.mode_key == PROFILE_MODE and self.course_profile is not None:
            self.course_profile.clear_selection()
        self.threshold_filter.check.setChecked(False)
        self.render_data()

    def hint(self,widget,pos,row):
        self.preview_result_row(row)
        table = self.table
        if row is None or not 0 <= row < table.rowCount():
            QToolTip.hideText()
            return
        text = '\n'.join(table.horizontalHeaderItem(i).text()+'  '+table.item(row,i).text()
                         for i in range(table.columnCount()))
        if self.field:
            text += '\nÁrea  '+fmt(self.field.area[row],5)+' m²'
        QToolTip.showText(pos,text,widget)

    def section_row(self,station):
        rows = self.data.sections
        i = min(range(len(rows)),key=lambda j:abs(rows[j][0]-station))
        return len(self.data.dimensions)+i

    def row_changed(self):
        if not self.data:
            return
        row = self.table.currentRow()
        if self.linked_chart_mode == 'Hipsometría':
            self._pin_result_row(row, 0)
            return
        if row >= 0:
            self.threshold_filter.check.setChecked(False)
        if self.mode_key=='Dimensiones':
            count = len(self.data.dimensions)
            self.dimension_row = row if row < count else -1
            row = row-count if row>=count else -1
        self.highlight(row)

    def highlight(self,index):
        self.preview_row(None)
        self.selected=index
        if self.mode_key=='Dimensiones' and index>=0:
            s,width,*_=self.data.sections[index]
            self.legend.setText(f'Sección a {fmt(s,2)} m del origen del eje. Anchura continua de {fmt(width,2)} m.')
        elif self.dimension_row>=0:
            self.legend.setText(self.data.dimensions[self.dimension_row][3])
        elif index>=0 and self.mode_key==GEOMORPHONS:
            f = self.field
            message = LANDFORMS[index]+' · '+fmt(f.area[index],5)+' m²'
            if f.valid_m2:
                message += ' · '+fmt(100*f.area[index]/f.valid_m2,2)+' % válido'
            if f.area[index] and not (f.image==index+1).any():
                message += ' · Forma ausente de la muestra gráfica.'
            self.legend.setText(message)
        elif index>=0 and self.field:
            f = self.field
            label = self.table.item(index,0).text()+' '+f.unit
            if f.area[index]<=0:
                self.legend.setText(label+' · Sin superficie en este intervalo.')
            elif not (f.image==index+1).any():
                self.legend.setText(label+' · La muestra del mapa no contiene estas celdas.')
            else:
                self.legend.setText('● '+label+' · '+fmt(f.area[index],2)+' m² · '+
                                    fmt(100*f.area[index]/f.valid_m2,2)+' % válido')
        elif index>=0 and self.mode_key=='Hipsometría':
            self.legend.setText('Terreno ≥ '+self.table.item(index,1).text()+' m · '+
                                self.table.item(index,0).text()+' % de superficie por encima')
        elif index>=0 and self.mode_key==MODE:
            row = self.data.official.rows[index]
            self.legend.setText(row.name+' · '+row.river+' · Subcuenca '+row.code+
                                ' · '+fmt(row.inside_m2/1e4,5)+' ha y '+fmt(row.length_m,2)+' m de cauce dentro')
        self.map.update()
        self.chart.update()
        if self.link and self.data:
            self.link.schedule()

    def _save_view(self, suffix):
        if self._morphology_export is None:
            from .morphology_export import MorphologyExport
            self._morphology_export = MorphologyExport(self)
        self._morphology_export.save(suffix)

    def save(self,suffix):
        if self.data is None:
            return
        path,_=QFileDialog.getSaveFileName(self,'Guardar morfología','Morfologia_cuenca.'+suffix,
                                           suffix.upper()+' (*.'+suffix+')')
        if not path or self.data is None:
            return
        target=Path(path if path.lower().endswith('.'+suffix) else path+'.'+suffix)
        try:
            export(target,self.data,self.analysis,self.contours)
        except (ValueError,RuntimeError,OSError) as exc:
            QMessageBox.warning(self, MORPHOLOGY_VIEWER_NAME, str(exc))
