"""Shared basin tools for native CAUMAX raster and rational-method contexts."""
import traceback
import math
from html import escape
from pathlib import Path
from .storage_layout import results_directory
from dataclasses import replace
from copy import deepcopy
from types import SimpleNamespace

from qgis.PyQt.QtCore import Qt, QTimer, QSettings, QEvent, QLocale, QPoint, QRect, QSize, QSignalBlocker, pyqtSignal
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QPalette
from qgis.PyQt.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QDialog, QDialogButtonBox,
    QComboBox, QDoubleSpinBox, QSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QMessageBox,
    QHeaderView, QLabel, QLayout, QPlainTextEdit, QProgressBar, QPushButton, QSlider,
    QTableWidgetItem, QVBoxLayout, QScrollArea, QSizePolicy, QStyledItemDelegate, QTabWidget, QWidget,
)
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
    QgsGeometry, QgsMessageLog, QgsPointXY, QgsProject, QgsRasterLayer, QgsTask, QgsWkbTypes,
)
from qgis.gui import QgsRubberBand, QgsVertexMarker

from .analysis_pin import AnalysisPinButton
from .boundary_layers import DEFAULT_BOUNDARY_TRANSPARENCY, boundary_fill_alpha
from .course_terrain import CENTRAL_SLOPE, MEAN_SLOPE, PROFILE_HEIGHTS
from .parameter_schema import (
    FREE_MORPHOLOGY_TABLE_METRICS, MORPHOLOGY_TABLE_METRICS, format_value,
    free_morphometry_metrics, free_morphometry_values,
    interpret_value, interpretation_reference, morphology_table_label, morphology_table_value,
)
from .drainage_threshold import DENSITY_PFAFSTETTER, DENSITY_RECOMMENDED, manual_step, recommended_threshold
from .metrics import shape_metrics
from .morphology_table import (InterpretationDelegate, InterpretationHeader, MorphologyTable, SubscriptDelegate,
                               compact_parameter_width, fit_morphology_rows)
from .morphology_viewer import MORPHOLOGY_VIEWER_NAME
from .outlet_hypsometry import OUTLET_HYPSOMETRY, outlet_elevation, outlet_hypsometry
from .drainage_panel import DrainageControls, DrainageStatusLabel, suggested_drainage_export_filename
from .flow_quantiles import is_rational_query, is_free_basin_query
from .native_decimal import format_decimal
from .resolution_action_style import (
    D8_ACTION_ICON, D8_ACTION_TEXT, D8_RATIONAL_TOOLTIP, style_resolution_action,
)
from .consultation_paths import (
    CONSULTATION_FILTER, OPEN_PROJECT_FILTER, project_filename,
    consultation_directory, default_consultation_path,
    application_directory, default_application_path,
)


TERRAIN_ACTION_STYLE = ('QPushButton { background-color: #62368F; color: white; border: 1px solid #502A77; '
    'border-radius: 3px; padding: 2px 6px; min-height: 0px; }'
    'QPushButton:hover { background-color: #7444A3; }'
    'QPushButton:pressed { background-color: #502A77; }'
    'QPushButton:disabled { background-color: #E8DEEF; color: #604B72; '
    'border-color: #C8B2D8; }')

BLUE_BUTTON_STYLE = '''
QPushButton { background-color: #D9F0FF; color: #17374B; border: 1px solid #7EB4D0;
              border-radius: 3px; padding: 6px 14px; min-height: 20px; }
QPushButton:hover { background-color: #C7E8FF; }
QPushButton:pressed { background-color: #B1DDF6; }
QPushButton:disabled { background-color: #EEF6FB; color: #8A9EA8; border-color: #C6DAE5; }
'''


def _available_screen_geometry(window):
    """Use Qt logical coordinates and the anchor's actual monitor work area."""
    try:
        handle = window.windowHandle() if window is not None else None
        screen = handle.screen() if handle is not None else None
        if screen is None and window is not None:
            screen = QApplication.screenAt(window.frameGeometry().center())
        if screen is not None:
            return QRect(screen.availableGeometry())
    except (AttributeError, RuntimeError):
        pass
    return QRect(QApplication.desktop().availableGeometry(window))


def _initial_basin_frame(available, *, source_frame=None, source_client_top=None,
                         fallback_frame=None, minimum_width=380, minimum_frame_height=1):
    """Plan an exterior frame without assuming a title or taskbar height."""
    if source_frame is not None and not source_frame.isEmpty():
        width, right = source_frame.width(), source_frame.right()
        top = source_frame.top() if source_client_top is None else source_client_top
    else:
        target = (fallback_frame.intersected(available)
                  if fallback_frame is not None else QRect(available))
        if target.isEmpty():
            target = QRect(available)
        width = max(minimum_width, round(target.width() * .36))
        right, top = target.right(), target.top()
    width = max(1, min(width, available.width()))
    right = max(available.left() + width - 1, min(right, available.right()))
    minimum_frame_height = max(1, min(minimum_frame_height, available.height()))
    top = max(available.top(), min(top, available.bottom() - minimum_frame_height + 1))
    return QRect(right - width + 1, top, width, available.bottom() - top + 1)


def _apply_basin_frame(dialog, frame, target):
    """Resize the client to fit the target frame, including its decorations."""
    from .native_dialog_resize import _visible_frame

    border_width = max(0, frame.width() - dialog.width())
    border_height = max(0, frame.height() - dialog.height())
    width = max(1, target.width() - border_width)
    height = max(1, target.height() - border_height)
    dialog.setMinimumSize(min(dialog.minimumWidth(), width), min(dialog.minimumHeight(), height))
    dialog.resize(width, height)
    actual = _visible_frame(dialog)
    destination = QPoint(target.right() - actual.width() + 1, target.top())
    if actual.topLeft() != destination:
        dialog.move(dialog.pos() + destination - actual.topLeft())


def _delineated_basin_frame(available, *, source_frame=None):
    """Match the delineation picker, with a right-column fallback on direct opening."""
    if source_frame is not None and not source_frame.isEmpty():
        return _initial_basin_frame(available, source_frame=source_frame)
    width = min(available.width(), max(380, round(available.width() * .24)))
    return QRect(available.right() - width + 1, available.top(), width, available.height())


def _rational_morphology_color(key):
    """Mix the existing selection blue with white, keeping text opaque."""
    fraction = {'area_km2': .50, 'tc_h': .50, 'tc_10_85_h': .875}.get(key)
    if fraction is None:
        return None
    base = QColor('#D9F0FF')
    return QColor(*(round(channel + (255 - channel) * fraction)
                    for channel in (base.red(), base.green(), base.blue())))


class _RationalMorphologyColors:
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        color = _rational_morphology_color(MORPHOLOGY_TABLE_METRICS[index.row()].key)
        if color is not None:
            # Selection retains the three intentional row backgrounds. Qt's
            # focus indicator still identifies the current keyboard cell.
            option.backgroundBrush = QBrush(color)
            option.palette.setColor(QPalette.Highlight, color)
            option.palette.setColor(QPalette.HighlightedText, QColor('#17202A'))


class _RationalMorphologyDelegate(_RationalMorphologyColors, QStyledItemDelegate):
    pass


class _RationalInterpretationDelegate(_RationalMorphologyColors, InterpretationDelegate):
    pass


def _compact_resolution(width, height=None, *, repeat_unit=True):
    height = width if height is None else height
    number = lambda value: format(float(value), 'g').replace('.', ',')
    unit = 'm' if repeat_unit else ''
    return f'{number(width)}{unit}x{number(height)}m'


class NotesBox(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFixedHeight(88)

    def setText(self, text):
        self.setPlainText(text)

    def text(self):
        return self.toPlainText()


class AnalysisTask(QgsTask):
    def __init__(self, query, callback, outlet=None):
        super().__init__('CAUMAX: cuenca y parámetros morfológicos', QgsTask.CanCancel)
        self.query, self.callback = query, callback
        self.outlet = tuple(outlet) if outlet is not None else (query.x, query.y)
        self.result = None
        self.error = self.trace = ''

    def run(self):
        try:
            from .terrain import analyze_basin
            self.result = analyze_basin(
                self.query.directions_path, self.query.dem_path,
                *self.outlet, cancelled=self.isCanceled, upstream_only=False,
                allow_different_extents=is_rational_query(self.query),
                follow_d8_course=is_free_basin_query(self.query),
            )
            if is_rational_query(self.query):
                from .rational_basin import validate_rational_analysis
                self.result = validate_rational_analysis(self.result, self.query)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error, self.trace = str(error), traceback.format_exc()
            return False

    def finished(self, success):
        self.callback(self, success)


class FlowAnimationTask(QgsTask):
    def __init__(self, directions, dem, analysis, max_elevation_m, callback):
        super().__init__('HidroCAUMAX: preparar animación D8', QgsTask.CanCancel)
        self.directions, self.dem = directions, dem
        self.analysis, self.max_elevation_m = analysis, max_elevation_m
        self.callback = callback
        self.data = None
        self.error = ''

    def run(self):
        try:
            from .flow_animation_data import load_flow_animation
            self.data = load_flow_animation(
                self.directions, self.dem, self.analysis, max_elevation_m=self.max_elevation_m,
                cancelled=self.isCanceled, variable_speed=True)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)


class BasinDialog(QDialog):
    active_resolution_changed = pyqtSignal(str)
    torrentiality_changed = pyqtSignal()
    free_climate_changed = pyqtSignal()

    def __init__(self, query, iface, parent=None, saved_session=None, *, rational_d8_handler=None, initial_analysis=None):
        # Independent title bars, but keep IC-5.2 in QGIS's window group so
        # focusing the native calculator cannot put its analysis behind QGIS.
        source_window = parent.window() if parent is not None else None
        independent_window = isinstance(source_window, QDialog)
        qgis_owner = (iface.mainWindow() if independent_window and is_rational_query(query)
                      else None)
        super().__init__(qgis_owner if independent_window else parent)
        self.setObjectName('CaumaxCuencaHidrograficaDialog')
        self.setWindowTitle('HidroCAUMAX · Cuenca hidrográfica · Análisis de cuenca' if is_free_basin_query(query) else
                            'HidroCAUMAX · IC-5.2-Análisis Cuenca' if is_rational_query(query)
                            else 'HidroCAUMAX · SNCZI-Análisis Cuenca')
        self.setStyleSheet(BLUE_BUTTON_STYLE)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self._retain_free_analysis = False
        self.setModal(False)
        self.setWindowModality(Qt.NonModal)
        self._place_once = True
        self._initial_placement_done = False
        if is_rational_query(query) or is_free_basin_query(query):
            self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.query, self.iface = query, iface
        self._free_flow = None
        self._free_climate = None
        self.analysis = None
        self._flow_animation_task = None
        self._flow_animation = None
        self._flow_animation_map = None
        self._interpretations_valid = False
        self._base_geometry_wkb = None
        self._pending_external_basin = None
        self._outlet_selector = None
        self._outlet_apply_pending = False
        self._outlet_offer_pending = False
        self._outlet_manual_token = None
        self._outlet_dismissed_token = None
        self._delineation_cleared = False
        self._new_selection_handler = None
        self._new_selection_pending = None
        self._rational_input_handler = None
        self._incoming_rational_query = None
        self._free_maximum = deepcopy(saved_session.smoothing_state.get('free_maximum')) if saved_session else None
        self._saved_hidromet = (saved_session.smoothing_state.get('hidromet') if saved_session
                                else getattr(parent, '_hidrocaumax_hidromet', None))
        self._surface_task = None
        self._surface_generation = 0
        self._surface_pending = False
        self._surface_requested = False
        self._surface_valid = True
        self._surface_preferences = {}
        self._surface_flow_preferences = {}
        self._grid_visibility_by_resolution = {}
        self._disposed = False
        self._task = None
        self._rubber = self._grid = self._course = self._marker = self._smooth = None
        self._original_marker = self._snap_link = None
        self._parent_connections = []
        self.preview_geometries = {}
        self._smoothing_ready = False
        self._smoothing_error = ''
        self._smoothing_loading = False
        self._map_data = {}
        self._restored = False
        self._course_layers = None
        self._boundary_layers = None
        self._boundary_adopt_existing = True
        self._terrain_layers = None
        self._drainage_layers = None
        self._drainage_state = None
        self._base_drainage_state = None
        self._drainage_controller = None
        self._drainage_loading = False
        self._quantiles_loading = False
        self._basin_hydrology_controller = None
        self._basin_hydrology_loading = False
        self._legacy_area_generation = 0
        self._legacy_area_task = None
        self._outlet_hypsometry_task = None
        self._density_recovery_task = None
        self._density_edit_pending = False
        self._density_timer = QTimer(self)
        self._density_timer.setSingleShot(True)
        self._density_timer.setInterval(300)
        self._density_timer.timeout.connect(self._apply_density_threshold)
        self._density_manual = None
        self._clip_edit_task = None
        self._clip_editor = None
        self._retirable_crops = {}
        self._po_work_files = set()
        self._surface_edit_state = None
        self._po_clip_generation = 0
        self._po_clip_task = None
        self._po_clip_path = None
        self._po_visible_path = None
        self._po_clip_fingerprint = None
        self._po_clip_source = None
        self._po500_clip_generation = 0
        self._po500_clip_task = None
        self._po500_clip_path = None
        self._po500_visible_path = None
        self._po500_clip_fingerprint = None
        self._po500_clip_source = None
        self._po_internal_clip_generation = 0
        self._po_internal_clip_task = None
        self._po_internal_clip_path = None
        self._po_internal_visible_path = None
        self._po_internal_clip_fingerprint = None
        self._po_internal_clip_source = None
        self._pd_clip_generation = 0
        self._pd_clip_task = None
        self._pd_clip_path = None
        self._pd_visible_path = None
        self._pd_clip_fingerprint = None
        self._pd_clip_period = None
        self._pd_clip_source = None
        self._auto_hydrology_timer = QTimer(self)
        self._auto_hydrology_timer.setSingleShot(True)
        self._auto_hydrology_timer.timeout.connect(self._calculate_auto_basin_hydrology)
        self._drainage_timer = QTimer(self)
        self._drainage_timer.setSingleShot(True)
        self._drainage_timer.setInterval(500)
        self._drainage_timer.timeout.connect(self._prepare_drainage)
        self._resolution_controller = None
        self._active_resolution_key = None
        self._po_mdt_pending = None
        self._po_comparison_target = None
        self._resolution_pending = False
        self._delineation_origin = None
        self._mdt2_request = None
        self._saving_project = False
        self._resolution_loading = False
        self._resolution_discovering = False
        self._smoothing_timer = QTimer(self)
        self._smoothing_timer.setSingleShot(True)
        self._smoothing_timer.setInterval(100)
        self._smoothing_timer.timeout.connect(self._update_smoothing)
        outer = QVBoxLayout(self)
        # Showing a different page must not replace the user's window size.
        outer.setSizeConstraint(QLayout.SetNoConstraint)
        self.setMinimumSize(380, 280)
        free_basin = is_free_basin_query(query)
        self._responsive_rational = is_rational_query(query) or free_basin
        self.analysis_header_scroll = QScrollArea(self)
        self.analysis_header_scroll.setFrameShape(QFrame.NoFrame)
        self.analysis_header_scroll.setWidgetResizable(True)
        if self._responsive_rational:
            self.analysis_header_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.analysis_header = QWidget(self.analysis_header_scroll)
        header_layout = QVBoxLayout(self.analysis_header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        self.analysis_header_scroll.setWidget(self.analysis_header)
        self.analysis_header_scroll.viewport().installEventFilter(self)
        outer.addWidget(self.analysis_header_scroll)

        self.analysis_tabs = QTabWidget(self)
        self.analysis_tabs.setObjectName('HidroCAUMAXAnalysisTabs')
        self.analysis_tabs.tabBar().setStyleSheet('QTabBar::tab { padding: 4px 6px; }')
        self._tab_scroll_positions = {}
        self._active_analysis_tab = -1
        self._analysis_scroll_pending = False
        self._raster_scroll_anchor = None
        self._analysis_scroll_restore = QTimer(self)
        self._analysis_scroll_restore.setSingleShot(True)
        self._analysis_scroll_restore.timeout.connect(self._restore_analysis_scroll)
        discharge_tab = ('Caudales Máximos (Qp-T)' if self._responsive_rational else
                         'Caudales Máximos (Qci-n)')
        analysis_titles = ['Morfología' if free_basin else 'Morfometría', 'Lluvias Máximas (Pd-T)', discharge_tab,
                           'Umbral Po', 'Escorrentía SCS' if free_basin else 'Aguacero Bloques', 'Agroclimático']
        # Stable section IDs are also stored in .hidrocuenca projects.
        self.analysis_tab_ids = (0, 1, 5, 3, 4) if free_basin else (0, 1, 5, 2, 3, 4)
        page_inset = 0 if free_basin else 4
        for section in self.analysis_tab_ids:
            page = QWidget(self.analysis_tabs)
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(page_inset, page_inset, page_inset, page_inset)
            self.analysis_tabs.addTab(page, analysis_titles[section])
            self._tab_scroll_positions[section] = (0, 0)
        outer.addWidget(self.analysis_tabs, 1)
        self.analysis_content = QWidget(self.analysis_tabs)
        content_layout = QVBoxLayout(self.analysis_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        self.body_scroll = QScrollArea(self.analysis_content)
        if free_basin:
            self.body_scroll.setFrameShape(QFrame.NoFrame)
        self.body_scroll.setWidgetResizable(True)
        for bar in (self.body_scroll.horizontalScrollBar(), self.body_scroll.verticalScrollBar()):
            bar.rangeChanged.connect(self._queue_analysis_scroll_restore)
            bar.actionTriggered.connect(self._stop_analysis_scroll_restore)
            bar.sliderPressed.connect(self._stop_analysis_scroll_restore)
        body = QWidget(self.body_scroll)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(4, 2, 4, 3)
        layout.setSpacing(4)
        if self._responsive_rational:
            # Use the visible scroll width even while controls are switching rows.
            body.setMinimumWidth(1)
            self.analysis_header.setMinimumWidth(1)
            self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.body_scroll.viewport().installEventFilter(self)
        self.body_scroll.setWidget(body)
        content_layout.addWidget(self.body_scroll, 1)
        self.context_header = QWidget(self.analysis_header)
        context_header_layout = QHBoxLayout(self.context_header)
        context_header_layout.setContentsMargins(0, 0, 0, 0)
        context_header_layout.setSpacing(12)
        self.context_mdt = QLabel('MDT activo: calculando…', self.context_header)
        self.context_point = QLabel(self.context_header)
        for label in (self.context_mdt, self.context_point):
            label.setTextFormat(Qt.PlainText)
            label.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            label.setMinimumWidth(0)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.context_mdt.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        context_header_layout.addWidget(self.context_mdt)
        context_header_layout.addWidget(self.context_point, 1)
        self.context_header.installEventFilter(self)
        self.context = QLabel(self)
        self.context.setTextFormat(Qt.PlainText)
        self.context.setWordWrap(True)
        self.context.hide()
        # The analysis tab already names the section: present the live
        # table directly, without a redundant group frame or title row.
        self._morphology_dialog = self._maximum_dialog = None
        self.morphology_button = QPushButton(MORPHOLOGY_VIEWER_NAME, body)
        self.morphology_button.setToolTip(
            'Altimetría, hipsometría, rásteres de drenaje y clasificación Pfafstetter del MITECO.'
            if free_basin else
            'Dimensiones, histogramas, hipsometría, TRI, pendientes y clasificación Pfafstetter del MITECO.')
        self.morphology_button.setAutoDefault(False)
        self.morphology_button.setEnabled(False)
        self.morphology_button.clicked.connect(self._open_morphology)
        style_resolution_action(self.morphology_button,'free_basin_1.svg')
        layout.addWidget(self.morphology_button)
        columns = ('Parámetro', 'Valor') if free_basin else ('Parámetro', 'Valor', 'Interpretación')
        self._table_metrics = FREE_MORPHOLOGY_TABLE_METRICS if free_basin else MORPHOLOGY_TABLE_METRICS
        self.table = MorphologyTable(len(self._table_metrics), len(columns), body,
                                     copyable=free_basin, compact_rows=free_basin)
        self.table.setAccessibleName('Morfología de la cuenca')
        self.morphology_group = self.table  # Preserve section visibility and existing callers.
        self.table.setHorizontalHeaderLabels(columns)
        if not free_basin:
            self.table.setHorizontalHeader(InterpretationHeader(self.table))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectItems if free_basin else QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(False)
        self.table.setWordWrap(not free_basin)
        self.table.setStyleSheet('''
            QTableWidget { background-color: white; color: #17202A; }
            QTableWidget::item { background-color: white; }
            QTableWidget::item:selected { background-color: #D9F0FF; color: #17202A; }
            QHeaderView::section { background-color: white; color: #17202A; padding: 2px 4px; }
        ''')
        if is_rational_query(query):
            # Item roles provide the three row colours; a global white item
            # stylesheet would otherwise hide those backgrounds.
            self.table.setStyleSheet('''
                QTableWidget { background-color: white; color: #17202A; }
                QHeaderView::section { background-color: white; color: #17202A; padding: 2px 4px; }
            ''')
            palette = self.table.palette()
            palette.setColor(QPalette.Highlight, QColor('#D9F0FF'))
            palette.setColor(QPalette.HighlightedText, QColor('#17202A'))
            self.table.setPalette(palette)
            self.table.setItemDelegate(_RationalMorphologyDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(20)
        if free_basin:
            self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
            self.table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.Stretch)
        else:
            header.setSectionResizeMode(QHeaderView.Fixed)
            interpretation_delegate = (_RationalInterpretationDelegate if is_rational_query(query)
                                       else InterpretationDelegate)
            self.table.setItemDelegateForColumn(2, interpretation_delegate(self.table))
        self.table.setMinimumHeight(280)
        for row, metric in enumerate(self._table_metrics):
            name = metric.label if free_basin else morphology_table_label(metric)
            if free_basin and metric.key == 'main_course_mean_slope':
                self.table.setItemDelegateForRow(row, SubscriptDelegate(name.index('JL') + 1, self.table))
            cells = (name, 'Calculando…', '')
            for column, text in enumerate(cells[:len(columns)]):
                item = QTableWidgetItem(text)
                item.setToolTip('' if column == 2 else metric.definition)
                if is_rational_query(query):
                    color = _rational_morphology_color(metric.key)
                    if color is not None:
                        item.setBackground(color)
                        item.setForeground(QColor('#17202A'))
                        if column != 2:
                            action = ('Se aplica automáticamente al Método Racional al cambiar '
                                      'la cuenca activa del MDT mejorado.' if metric.key != 'tc_10_85_h'
                                      else 'Selecciona esta fila para aplicar el valor al Método '
                                           'Racional previa confirmación.')
                            item.setToolTip(metric.definition + '\n\n' + action)
                if column == 1:
                    item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(row, column, item)
        self.table.row_chosen.connect(self._offer_rational_input)
        self._row_timer = QTimer(self)
        self._row_timer.setSingleShot(True)
        self._row_timer.timeout.connect(self._fit_rows)
        self.table.horizontalHeader().sectionResized.connect(lambda *args: self._row_timer.start(80))
        self.table.viewport().installEventFilter(self)
        layout.addWidget(self.table)
        self.runoff_interpretation = self.hypsometry_interpretation = None
        self._morphometry_interpretations = ()
        if free_basin:
            density_controls = QHBoxLayout()
            self._density_manual = QCheckBox('Umbral inicio de cauce', body)
            self._density_manual.setToolTip(
                'Marca la casilla para fijar el área de inicio de cauce en este MDT. '
                'Al desmarcarla se sigue el D8 desde las cabeceras Pfafstetter hasta el cierre. '
                'Si la red oficial no se puede ajustar al MDT, se usa el umbral recomendado.')
            self._density_threshold = QDoubleSpinBox(body)
            self._density_threshold.setLocale(QLocale(QLocale.Spanish, QLocale.Spain))
            self._density_threshold.setDecimals(2)
            self._density_threshold.setGroupSeparatorShown(True)
            self._density_threshold.setKeyboardTracking(False)
            self._density_threshold.setSuffix(' km²')
            self._density_threshold.setAccessibleName('Umbral inicio de cauce en km²')
            self._density_manual.setEnabled(False)
            self._density_threshold.setEnabled(False)
            self._density_manual.toggled.connect(self._density_threshold.setEnabled)
            self._density_manual.toggled.connect(lambda _: self._density_timer.start())
            self._density_threshold.valueChanged.connect(lambda _: self._density_timer.start())
            density_controls.addWidget(self._density_manual)
            density_controls.addWidget(self._density_threshold)
            density_source = QLabel('Automático Pfastetter MITECO', body)
            density_source.setWordWrap(True)
            density_controls.addWidget(density_source, 1)
            layout.addLayout(density_controls)
            from .basin_runoff_interpretation import BasinRunoffInterpretation
            self.runoff_interpretation = BasinRunoffInterpretation(body)
        from .terrain_raster_panel import TerrainRasterPanel
        self.terrain_raster_panel = TerrainRasterPanel(self, interactive=free_basin, iface=self.iface)
        if not free_basin:
            layout.addWidget(self.terrain_raster_panel)
        from .course_terrain_widget import CourseTerrainWidget
        self.course_terrain_widget = CourseTerrainWidget(self, free_basin=free_basin)
        from .hypsometry import HypsometricWidget
        self.hypsometry_widget = HypsometricWidget(
            self, free_basin=free_basin, course_profile=self.course_terrain_widget if free_basin else None)
        self.hypsometry_widget.elevation_selection_changed.connect(self._stop_flow_animation)
        self.hypsometry_widget.dimensionless_check.toggled.connect(self._hypsometry_mode_changed)
        layout.addWidget(self.hypsometry_widget)
        if free_basin:
            self.hypsometry_widget.view_3d_button.clicked.connect(lambda: self._open_morphology(hypsometry=True))
            self.hypsometry_widget.distribution.view_requested.connect(lambda: self._open_morphology(altitude=True))
            self.course_terrain_widget.view_3d_button.clicked.connect(lambda: self._open_morphology(profile=True))
            self.hypsometry_widget.outlet_minimum_changed.connect(self._change_altimetry_reference)
            from .hypsometry_interpretation import HypsometryInterpretation
            self.hypsometry_interpretation = HypsometryInterpretation(self.hypsometry_widget)
            self.hypsometry_widget.layout().addWidget(self.hypsometry_interpretation)
            self._morphometry_interpretations = (self.runoff_interpretation, self.hypsometry_interpretation)
        self.course_terrain_widget.recovered.connect(self._course_terrain_recovered)
        self.course_terrain_widget.selection_reset_requested.connect(self.hypsometry_widget.clear_point_selection)
        self.hypsometry_widget.selection_reset_requested.connect(self.course_terrain_widget.clear_selection)
        layout.addWidget(self.course_terrain_widget)
        if free_basin:
            layout.addWidget(self.runoff_interpretation)
            layout.addWidget(self.terrain_raster_panel)
            self.terrain_raster_panel.installEventFilter(self)
            self.terrain_raster_panel.distribution_layout_changing.connect(self._preserve_raster_scroll)
            self.terrain_raster_panel.view_3d_button.clicked.connect(lambda: self._open_morphology(raster=True))
        from .flow_quantiles import FlowQuantileWidget
        self.quantiles_widget = FlowQuantileWidget(self, show_rational_summary=False)
        self.quantiles_widget.changed.connect(self._quantiles_changed)
        self.rational_frequency_widget = None
        discharge_widget = self.quantiles_widget
        if self._responsive_rational:
            from .rational_frequency_dialog import BasinRationalFrequencyWidget

            self.quantiles_widget.hide()
            self.rational_frequency_widget = BasinRationalFrequencyWidget(body)
            discharge_widget = self.rational_frequency_widget
        layout.addWidget(discharge_widget)
        from .basin_hydrology_widget import BasinHydrologyWidget
        from .basin_vector_table_link import BasinVectorTableLink
        self.basin_hydrology_widget = BasinHydrologyWidget(body, free_basin=free_basin)
        self.basin_hydrology_widget.set_rational_precipitation_style(self._responsive_rational)
        if is_rational_query(query):
            self._seed_rational_precipitation_queries(query)
        from .climate_cedex_panel import ClimateCedexPanel
        hydrology = self.basin_hydrology_widget
        self._climate_panel = ClimateCedexPanel(
            self, hydrology.rainfall_group,
            rational_application=self._responsive_rational, show_catalogue_method=not free_basin,
            inline_application=free_basin)
        rainfall_layout = hydrology.rainfall_group.layout()
        rainfall_layout.insertWidget(rainfall_layout.indexOf(hydrology.precipitation_export) + 1,
                                     self._climate_panel)
        from .basin_torrentiality_controller import BasinTorrentialityController
        self._torrentiality_controller = BasinTorrentialityController(self)
        from .basin_erosivity_controller import BasinErosivityController
        self._erosivity_controller = BasinErosivityController(self)
        self._vector_map_link = BasinVectorTableLink(self)
        from .soil_basin_controller import SoilBasinController
        self._soil_basin_controller = SoilBasinController(self)
        from .clc2000_controller import Clc2000Controller
        self._clc2000_controller = Clc2000Controller(self)
        from .internal_po_controller import InternalPoController
        self.basin_hydrology_widget.enable_internal_po()
        if free_basin:
            hydrology.siose_controls.coverage_map.setStyleSheet(
                'QPushButton { padding: 3px 14px; min-height: 0px; }')
            self._soil_basin_controller.restrict_map_selection(hydrology.group_comparison)
        self._internal_po_controller = InternalPoController(self)
        from .internal_po_highlight import InternalPoHighlight
        self._internal_po_highlight = InternalPoHighlight(self)
        from .po_comparison import PoComparison
        self._po_comparison = PoComparison(self)
        from .po_auto_preview import AutoPoPreview
        self._po_auto_preview = AutoPoPreview(self, preserve_initial=saved_session is not None)
        from .igme_hydrogeology_controller import IgmeHydrogeologyController
        self._igme_hydrogeology_controller = IgmeHydrogeologyController(self)
        # P₀ and all six precipitation means are computed automatically in
        # background. The active basin/closure is the only calculation input.
        if self.rational_frequency_widget is not None:
            self.rational_frequency_widget.form_rainfall_changed.connect(self._show_form_rainfall)
            self.rational_frequency_widget.set_query(query)
            self.basin_hydrology_widget.changed.connect(self._sync_frequency_rainfall)
        self.basin_hydrology_widget.changed.connect(self._basin_hydrology_changed)
        self.basin_hydrology_widget.cancel_requested.connect(self._cancel_basin_hydrology)
        self.basin_hydrology_widget.po_action_requested.connect(self._po_action)
        self.basin_hydrology_widget.po_source_ramp_requested.connect(
            lambda source, key: self._set_po_ramp(key, self._po_kind(source)))
        self.basin_hydrology_widget.po_source_buffer_changed.connect(
            lambda source, visible: self._show_clip_buffer(self._po_kind(source), visible))
        self.basin_hydrology_widget.po_source_scale_requested.connect(
            lambda source: self._choose_clip_scale(self._po_kind(source)))
        self.basin_hydrology_widget.po_source_auto_scale_requested.connect(
            lambda source: self._reset_clip_scale(self._po_kind(source)))
        self.basin_hydrology_widget.po_source_changed.connect(self._po_source_changed)
        self.basin_hydrology_widget.po_source_retired.connect(self._po_source_retired)
        # Apply defaults only on user clicks. Restoring a project or changing
        # the MDT manually must preserve the user's chosen resolution.
        for source, target in (('miteco500', '500'), ('adr100', '25'),
                               ('internal', '25'), ('siose', '25')):
            self.basin_hydrology_widget.po_source_checks[source].clicked.connect(
                lambda checked, src=source, key=target: self._po_mdt_clicked(src, key, checked))
        self.basin_hydrology_widget.pd_clip_requested.connect(
            lambda period: self._toggle_official_crop('pd', period))
        self.basin_hydrology_widget.pd_export_requested.connect(self._export_pd_clip)
        self.basin_hydrology_widget.pd_edit_requested.connect(lambda: self._edit_clipped_raster('pd'))
        self.basin_hydrology_widget.pd_period_changed.connect(self._pd_period_changed)
        self._restore_clip_styles({})
        self.basin_hydrology_widget.pd_ramp_requested.connect(self._set_pd_ramp)
        self.basin_hydrology_widget.clip_scale_requested.connect(
            lambda kind: self._choose_clip_scale(kind) if kind not in ('po', 'po500', 'po_internal') else None)
        self.basin_hydrology_widget.clip_auto_scale_requested.connect(
            lambda kind: self._reset_clip_scale(kind) if kind not in ('po', 'po500', 'po_internal') else None)
        self.basin_hydrology_widget.buffer_changed.connect(
            lambda kind, visible: self._show_clip_buffer(kind, visible) if kind not in ('po', 'po500', 'po_internal') else None)
        from .agroclimate_controller import AgroclimateController

        self._agroclimate_controller = AgroclimateController(self, free_basin=free_basin)
        climate = self._agroclimate_controller.widget
        self.storm_blocks_widget = None
        self.scs_calculation_widget = None
        self._storm_export_controller = None
        self._snczi_storm_controller = None
        self._storm_inputs = None
        self._storm_input_message = ''
        self._storm_native_bound = False
        from .rational_storm_inputs import saved_native_runoff_context, saved_native_storm_inputs
        from .storm_blocks_widget import StormBlocksWidget
        from .storm_blocks_export import StormBlocksExportController

        self.storm_blocks_widget = StormBlocksWidget(body, show_scs_runoff=free_basin)
        self.storm_blocks_widget.set_source_context('rational' if is_rational_query(query)
                                                    else 'free_basin' if is_free_basin_query(query) else 'snczi')
        runoff_context = None
        if is_rational_query(query):
            self._storm_inputs = saved_native_storm_inputs(query)
            runoff_context = saved_native_runoff_context(query, period=self._storm_inputs.get('return_period'))
        self.storm_blocks_widget.set_inputs(self._storm_inputs, runoff_context=runoff_context)
        self.storm_blocks_widget.changed.connect(self._storm_controls_changed)
        self._storm_export_controller = StormBlocksExportController(self.storm_blocks_widget, parent=self)
        storm_section = self.storm_blocks_widget
        if free_basin:
            from .scs_calculation_widget import SCSCalculationWidget

            self.scs_calculation_widget = SCSCalculationWidget(self.storm_blocks_widget, body)
            self.scs_calculation_widget.changed.connect(self._storm_controls_changed)
            storm_section = self.scs_calculation_widget
        if not is_rational_query(query):
            from .snczi_storm_controller import SNCZIStormController
            self._snczi_storm_controller = SNCZIStormController(self, self._set_snczi_storm_inputs)
        terrain_sections = (self.morphology_button, self.morphology_group)
        if free_basin:
            terrain_sections += (self._density_manual, self._density_threshold, density_source,
                                 self.hypsometry_widget, self.course_terrain_widget,
                                 self.runoff_interpretation, self.terrain_raster_panel)
        else:
            terrain_sections += (self.terrain_raster_panel, self.hypsometry_widget, self.course_terrain_widget)
        self._analysis_sections = (*terrain_sections, discharge_widget, self.basin_hydrology_widget, climate)
        self._analysis_sections_by_tab = {
            0: terrain_sections,
            1: (self.basin_hydrology_widget,),
            2: (discharge_widget,),
            3: (self.basin_hydrology_widget,),
            5: (climate,),
        }
        self._analysis_sections += (storm_section,)
        self._analysis_sections_by_tab[4] = (storm_section,)
        layout.addWidget(self.basin_hydrology_widget)
        layout.addWidget(climate)
        layout.addWidget(storm_section)
        self.progress = QProgressBar(self)
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.status = NotesBox(self)
        self.status.setText('Delimitando la cuenca y calculando sus parámetros…')
        # Keep diagnostics for reports and saved results, without a visible notes box.
        self.status.hide()
        smoothing = QGroupBox('Edición de la Divisoria' if free_basin else 'Suavizado divisoria', self)
        smoothing_layout = QHBoxLayout(smoothing)
        smoothing_layout.setContentsMargins(6, 4, 6, 5)
        smoothing_layout.setSpacing(4)
        smoothing_details = QVBoxLayout()
        smoothing_details.setSpacing(3)
        smoothing_layout.addLayout(smoothing_details, 1)
        smoothing_layout.setAlignment(smoothing_details, Qt.AlignTop)
        controls = QHBoxLayout()
        self.cell_grid_check = QCheckBox('Malla' if free_basin else 'Ver Malla', smoothing if free_basin else self)
        self.cell_grid_check.setChecked(True)
        self.cell_grid_check.toggled.connect(self._grid_visibility_changed)
        self._resolution_grid_control = None if free_basin else self.cell_grid_check
        self.original_check = QCheckBox('Contorno', smoothing)
        self.original_check.setChecked(True)
        self.original_check.setToolTip('Mostrar u ocultar el contorno rojo de la divisoria original.'
                                      if free_basin else 'Mostrar la divisoria original y su relleno de celdas.')
        self.transparency_label = QLabel('Transparencia', smoothing)
        self.contour_transparency = QSlider(Qt.Horizontal, smoothing)
        self.contour_transparency.setRange(0, 100)
        self.contour_transparency.setValue(DEFAULT_BOUNDARY_TRANSPARENCY)
        self.contour_transparency.setFixedWidth(42 if free_basin else 94)
        self.contour_transparency.setToolTip(
            f'Transparencia del relleno de la cuenca: {DEFAULT_BOUNDARY_TRANSPARENCY} %')
        self.contour_transparency.valueChanged.connect(self._contour_transparency_changed)
        self.smooth_check = QCheckBox('Suavizado' if free_basin else 'Suavizada', smoothing)
        self.smoothing_degree = QSpinBox(smoothing)
        self.smoothing_degree.setRange(1, 45)
        self.smoothing_degree.setSingleStep(1)
        self.smoothing_degree.setValue(3)
        self.smoothing_degree.setToolTip('Grado entero de 1 a 45. Recalcula automáticamente morfología, hipsometría, P₀ y Pd sobre la divisoria activa.')
        degree_label = QLabel('Grado:', smoothing)
        # The blue cross is the accepted outlet of the currently displayed
        # basin, not the yellow originally clicked D8 selection.
        self.export_closure_button = QPushButton('Guardar cierre' if free_basin else 'Guardar Cierre', smoothing)
        self.export_closure_button.setToolTip(
            'Guardar la posición exacta de la cruz azul como SHP de punto '
            'con círculo verde intenso en disco, sin añadirla a QGIS.')
        self.export_button = QPushButton('Guardar divisoria' if free_basin else 'Guardar Divisoria', smoothing)
        self.export_button.setToolTip(
            'Guardar los polígonos de la divisoria activa como SHP o GPKG.')
        # Approved models: confirmed geographic outlet (3) and
        # watershed outline with save emblem (2). 16 px fits both buttons.
        for button, icon_name in (
                (self.export_closure_button, 'guardar_cierre_modelo3.svg'),
                (self.export_button, 'guardar_divisoria_modelo2.svg')):
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / icon_name)))
            button.setIconSize(QSize(16, 16))
        for export_control in (self.export_closure_button, self.export_button):
            export_control.setStyleSheet(
                'QPushButton { padding: 2px 3px; min-height: 0px; }')
            export_font = export_control.font()
            export_font.setPointSizeF(8.)
            export_control.setFont(export_font)
            export_control.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
            export_control.setEnabled(False)
        self.export_closure_button.clicked.connect(self._export_green_closure)
        self.export_button.clicked.connect(self._export)
        boundary_controls = (self.original_check, self.transparency_label,
                             self.contour_transparency, self.smooth_check)
        degree_controls = (degree_label, self.smoothing_degree)
        self.closure_label = None
        self.cancel_delineation_button = None
        if free_basin:
            self.closure_label = QLabel(smoothing)
            self.closure_label.setTextFormat(Qt.PlainText)
            self.closure_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.closure_label.hide()
            cancel = self.cancel_delineation_button = QPushButton('Cancelar delineado', smoothing)
            style_resolution_action(cancel, 'outlet/cancelar-delineado-stop.svg')
            cancel.setStyleSheet(cancel.styleSheet() + 'QPushButton { padding: 1px 3px; }')
            cancel.setAutoDefault(False)
            cancel.setToolTip('Detener el cálculo del MDT solicitado y recuperar la última cuenca activa.')
            cancel.setEnabled(False)
            cancel.clicked.connect(self._cancel_mdt_delineation)
            boundary_controls = (self.cell_grid_check, *boundary_controls, self.closure_label)
        self._smoothing_controls = boundary_controls if free_basin else (*boundary_controls, *degree_controls)
        self._smoothing_controls_layout = controls
        controls.setSpacing(3 if free_basin else 4)
        for control in self._smoothing_controls:
            controls.addWidget(control, int(control is self.closure_label))
        controls.addStretch()
        smoothing_details.addLayout(controls)
        self._smoothing_rows = [controls]
        for _ in self._smoothing_controls[1:]:
            overflow = QHBoxLayout()
            overflow.setSpacing(controls.spacing())
            overflow.addStretch()
            smoothing_details.addLayout(overflow)
            self._smoothing_rows.append(overflow)
        self._smoothing_row_sizes = (len(self._smoothing_controls),)
        if free_basin:
            self._smoothing_degree_controls = (cancel, *degree_controls)
            self._smoothing_degree_row = QGridLayout()
            self._smoothing_degree_row.setHorizontalSpacing(controls.spacing())
            for column, control in enumerate(self._smoothing_degree_controls):
                self._smoothing_degree_row.addWidget(control, 0, column, Qt.AlignLeft | Qt.AlignVCenter)
            self._smoothing_degree_row.setColumnStretch(len(self._smoothing_degree_controls), 1)
            smoothing_details.addLayout(self._smoothing_degree_row)
        self.smoothing_status = QLabel(smoothing)
        self.smoothing_status.setTextFormat(Qt.RichText if self._responsive_rational else Qt.PlainText)
        self.smoothing_status.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.smoothing_status.setWordWrap(True)
        self.smoothing_status.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.smoothing_status.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum)
        self.smoothing_status.setContentsMargins(5, 3, 5, 3)
        self.smoothing_status.setStyleSheet('QLabel { background-color: #FFFFFF; border: 1px solid #C8CDD2; }')
        if not free_basin:
            self.smoothing_status.setText('Original: rojo y malla de celdas.')
            smoothing_details.addWidget(self.smoothing_status, 0, Qt.AlignTop)
            export_column = QVBoxLayout()
            export_column.setSpacing(2)
            export_column.addWidget(self.export_closure_button)
            export_column.addWidget(self.export_button)
            smoothing_layout.addLayout(export_column)
            smoothing_layout.setAlignment(export_column, Qt.AlignTop)
        for control in (self.original_check, self.smooth_check, self.smoothing_degree):
            control.setEnabled(False)
        self.original_check.toggled.connect(
            self._original_contour_toggled if free_basin else self._queue_smoothing)
        self.smooth_check.toggled.connect(self._queue_smoothing)
        self.smoothing_degree.valueChanged.connect(self._queue_smoothing)
        resolution_group = QGroupBox('Resolución MDT', self)
        self.resolution_group = resolution_group
        resolution_layout = QVBoxLayout(resolution_group)
        if free_basin:
            for section in (resolution_group, smoothing):
                section.setFlat(True)
                section.layout().setContentsMargins(0, 2, 0, 0)
            smoothing.setStyleSheet('QCheckBox { spacing: 3px; }')
            resolution_group.setStyleSheet(
                'QGroupBox[flat="true"] { border: none; margin-top: 1.15em; font-weight: bold; } '
                'QGroupBox[flat="true"]::title { subcontrol-origin: margin; left: 0; }')
        resolution_help = QLabel('La aplicación CAUMAX original utiliza MDT de tamaño de celda 500mx500m. La malla de 100 m se obtiene por media de bloques de 4 × 4 celdas del MDT25 del CNIG. Todos los cálculos se actualizarán automáticamente', resolution_group)
        self.resolution_help = resolution_help
        resolution_help.setVisible(not free_basin)
        self._update_context()
        resolution_help.setWordWrap(True)
        resolution_layout.addWidget(resolution_help)
        self._modules_group = None
        if free_basin:
            self._caumax_file_layer = None
            self._modules_group = QGroupBox('Módulos HidroCAUMAX', self)
            modules = self._modules_group
            links = QGridLayout(modules)
            links.setSpacing(3)
            links.setHorizontalSpacing(2)
            margins = links.contentsMargins()
            links.setContentsMargins(3, margins.top(), 3, margins.bottom())
            self.satellite_button = QPushButton('Satélite', modules)
            self.hydrograph_button = QPushButton('Hidrograma', modules)
            self.hydrograph_button.setToolTip('Clark y ModClark con la divisoria activa.')
            self.free_rational_button = QPushButton('Método Racional', modules)
            self.free_rational_button.setToolTip(
                'Cierre en la red negra CAUMAX de 10 a 50 km². '
                'El cálculo IC-5.2 comprueba también el área delineada y el Tc.')
            self.maximum_button = QPushButton('Consulta de máximos', modules)
            self.maximum_button.setToolTip(
                'Cierre en la red violeta CAUMAX de más de 50 km². '
                'Consulta Qci-n del SNCZI en el cierre y a lo largo del curso principal.')
            self.maximum_button.clicked.connect(self._open_free_maximum)
            self.hydraulics_button = QPushButton('Hidráulica', modules)
            self.hydraulics_button.setToolTip('Abrir la hidráulica de cauces con el cierre, el MDT y el D8 de la cuenca activa.')
            actions = ((self.satellite_button, 'satellite.svg'), (self.hydrograph_button, 'free_basin_1.svg'),
                       (self.free_rational_button, 'rational_shortcut.svg'),
                       (self.maximum_button, 'free_basin_1.svg'),
                       (self.hydraulics_button, '../hydraulics/tool_20.svg'))
            self._module_buttons = tuple(button for button, _ in actions)
            self._module_columns = 0
            for button, icon in actions:
                style_resolution_action(button, icon)
                button.setIconSize(QSize(13, 13))
                font = button.font()
                font.setStretch(QFont.SemiCondensed)
                button.setFont(font)
                button.setAutoDefault(False)
                button.setEnabled(False)
            self._layout_module_controls(4)
        self.pin_button = AnalysisPinButton(
            resolution_group, self, source_window if independent_window else None,
            'rational' if is_rational_query(query) else 'snczi', icon_size=14 if free_basin else 19)
        if not self.pin_button.isWindow():
            resolution_group.installEventFilter(self)
        self._resolution_checks_widget = QWidget(resolution_group)
        self._resolution_checks_layout = QGridLayout(self._resolution_checks_widget)
        self._resolution_checks_layout.setContentsMargins(0, 0, 0, 0)
        self._resolution_checks_layout.setHorizontalSpacing(6)
        self._resolution_layout_columns = None
        self._resolution_checks_widget.installEventFilter(self)
        resolution_layout.addWidget(self._resolution_checks_widget)
        self.resolution_status = QLabel('El MDT original estará disponible al terminar el cálculo.', resolution_group)
        self.resolution_status.setWordWrap(True)
        if free_basin:
            resolution_layout.addWidget(smoothing)
            resolution_layout.addWidget(self.resolution_status)
            resolution_layout.addWidget(self.smoothing_status)
            self.smoothing_status.hide()
        resolution_actions = QGridLayout()
        resolution_actions.setContentsMargins(0, 0, 0, 0)
        resolution_actions.setHorizontalSpacing(3)
        resolution_actions.setVerticalSpacing(3)
        self.view3d_button = QPushButton('Escena 3D' if free_basin else 'Vista 3D', resolution_group)
        self.view3d_button.setObjectName('HidroCAUMAXVista3D')
        self.view3d_button.setAutoDefault(False)
        self.view3d_button.setStyleSheet(TERRAIN_ACTION_STYLE)
        self.view3d_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'vista_3d.svg')))
        self.view3d_button.setIconSize(QSize(15, 15))
        self.view3d_button.setToolTip(
            'Guarda la divisoria, la red y el MDT de 5 m en VISTA3D y abre el visor en el navegador. '
            'Si faltan datos, consulta la cobertura del IGN y de Sentinel-2.')
        self.view3d_button.setEnabled(False)
        from .view3d_controller import ViewController
        self._view3d = ViewController(self)
        self.view3d_button.clicked.connect(self._view3d.start)
        self.new_selection_button = QPushButton('Nuevo cierre' if free_basin else 'Nuevo punto', resolution_group)
        self.new_selection_button.setObjectName('HidroCAUMAXNuevaSeleccion')
        self.new_selection_button.setToolTip(
            'Activa Seleccionar en mapa del Método Racional. Al elegir un cierre, '
            'se calculan las variables intermedias y el caudal con el coeficiente '
            'de P₀ recomendado para la región.'
            if is_rational_query(query) else
            'Activa Seleccionar en mapa de CAUMAX; cuando se consulta el nuevo '
            'punto válido, vuelve a calcular automáticamente la cuenca.')
        self.new_selection_button.clicked.connect(self._new_selection)
        self.new_selection_button.setEnabled(False)
        self.outlet_adjust_button = self.clear_delineation_button = None
        if free_basin:
            self.new_selection_button.setToolTip(
                'Borrar los delineados de trabajo e iniciar una cuenca con un nuevo punto de cierre.')
        else:
            self.outlet_adjust_button = QPushButton('Ajuste de punto', resolution_group)
            self.outlet_adjust_button.setToolTip(
                'Ajustar manualmente el punto de cierre con las direcciones o un clic en '
                'el mapa; recalcula toda la cuenca al aplicar.')
            self.outlet_adjust_button.setEnabled(False)
            self.outlet_adjust_button.clicked.connect(self._open_outlet_selection)
            self.clear_delineation_button = QPushButton('Borrar', resolution_group)
            self.clear_delineation_button.setToolTip(
                'Retirar todas las capas de divisoria, MDT y curso principal generadas '
                'en esta sesión; conserva los cálculos y las capas del usuario.')
            self.clear_delineation_button.setEnabled(False)
            self.clear_delineation_button.clicked.connect(self._clear_delineation)
        # Both basin analyses use the header action while retaining their own
        # D8 query context and auxiliary window.
        maximum_flow_query = not self._responsive_rational
        self.d8_open_button = None
        if not free_basin and (maximum_flow_query or rational_d8_handler is not None):
            self.d8_open_button = QPushButton(D8_ACTION_TEXT, resolution_group)
            if maximum_flow_query:
                self.d8_open_button.setObjectName('HidroCAUMAXGenerarD8Caudales')
                self.d8_open_button.setToolTip(
                    'Generar Esri-D8 para la cuenca activa del SNCZI (red violeta >50 km²). '
                    'Usa la resolución MDT marcada arriba; no cambia el Método Racional.')
            else:
                self.d8_open_button.setObjectName('HidroCAUMAXGenerarD8Racional')
                self.d8_open_button.setToolTip(D8_RATIONAL_TOOLTIP)
                self.d8_open_button.clicked.connect(lambda checked=False: rational_d8_handler())
            self.d8_open_button.setEnabled(False)
        self.flow_animation_button = QPushButton('Flujo D8', resolution_group)
        self.flow_animation_button.setObjectName('HidroCAUMAXFlujoD8')
        self.flow_animation_button.setStyleSheet(TERRAIN_ACTION_STYLE)
        self.flow_animation_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'flujo_d8.svg')))
        self.flow_animation_button.setIconSize(QSize(15, 15))
        self.flow_animation_button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self.flow_animation_button.setEnabled(False)
        self.flow_animation_button.clicked.connect(self._open_flow_animation)
        styles = [
            (self.new_selection_button, 'nueva_seleccion_mapa_renovar.svg'),
        ]
        if not free_basin:
            styles.extend(((self.outlet_adjust_button, 'ajuste_cierre_modelo4.svg'),
                           (self.clear_delineation_button, 'borrar_delineado_modelo1.svg')))
        if self.d8_open_button is not None:
            styles.append((self.d8_open_button, D8_ACTION_ICON))
        if free_basin:
            self._resolution_action_buttons = (
                self.new_selection_button, self.export_closure_button, self.export_button,
                self.flow_animation_button)
        else:
            self._resolution_action_buttons = (self.view3d_button, *(button for button, _ in styles))
        for button, icon_name in styles:
            style_resolution_action(button, icon_name)
        self.view3d_button.setFont(self.new_selection_button.font())
        self.view3d_button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        self._resolution_view3d_controls = None
        if free_basin:
            self._resolution_view3d_controls = QWidget(self._resolution_checks_widget)
            view3d_controls = QHBoxLayout(self._resolution_view3d_controls)
            view3d_controls.setContentsMargins(0, 0, 0, 0)
            view3d_controls.setSpacing(self._resolution_checks_layout.horizontalSpacing())
            view3d_controls.addWidget(self.view3d_button)
        self._resolution_actions_layout = resolution_actions
        self._resolution_actions_scroll = None
        self._resolution_action_columns = len(self._resolution_action_buttons)
        self._resolution_animation_column = self._resolution_action_columns + 1
        for index, button in enumerate(self._resolution_action_buttons):
            resolution_actions.addWidget(button, 0, index, Qt.AlignLeft | Qt.AlignVCenter)
            resolution_actions.setColumnStretch(index, 0)
        resolution_actions.setColumnStretch(self._resolution_action_columns, 1)
        self._resolution_animation_slot = (0, True)
        if free_basin:
            # Keep one row even if the user resizes the analysis very narrowly.
            row = QWidget(resolution_group)
            row.setLayout(resolution_actions)
            resolution_actions.setSizeConstraint(QLayout.SetMinimumSize)
            scroll = self._resolution_actions_scroll = QScrollArea(resolution_group)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setWidget(row)
            resolution_layout.addWidget(scroll)
        else:
            resolution_actions.addWidget(self.flow_animation_button,
                                         self._resolution_animation_slot[0], self._resolution_animation_column,
                                         Qt.AlignRight | Qt.AlignVCenter)
            resolution_layout.addLayout(resolution_actions)
        self.resolution_checkboxes = {}
        self._resolution_buttons = QButtonGroup(self)
        self._resolution_buttons.setExclusive(True)
        if not free_basin:
            resolution_layout.addWidget(self.resolution_status)
        self.context_frame = QFrame(resolution_group)
        self.context_frame.setObjectName('HidroCAUMAXResolutionContext')
        self.context_frame.setStyleSheet('QFrame#HidroCAUMAXResolutionContext { '
            'background-color: #FFFFFF; border: 1px solid #C8CDD2; }')
        context_layout = QVBoxLayout(self.context_frame)
        context_layout.setContentsMargins(6,6,6,6)
        context_layout.setSpacing(3)
        context_layout.addWidget(self.context_header)
        context_layout.addWidget(self.context)
        resolution_layout.addWidget(self.context_frame)
        self.context_frame.hide()
        self.resolution_progress = QProgressBar(resolution_group)
        self.resolution_progress.setRange(0, 100)
        self.resolution_progress.hide()
        resolution_layout.addWidget(self.resolution_progress)
        self.resolution_refresh_button = QPushButton('Actualizar opciones', resolution_group)
        self.resolution_refresh_button.setEnabled(False)
        self.resolution_refresh_button.clicked.connect(self._refresh_resolutions)
        self.resolution_refresh_button.hide()
        header_layout.addWidget(resolution_group)
        if not free_basin:
            header_layout.addWidget(smoothing)
        # The maximum-flow query already owns its verified outlet, native 500 m
        # watershed and fine-resolution variants. Reuse that same controller for
        # Esri-D8: never borrow the independent rational-method context.
        self._d8_window = None
        # d8_open_button was created above; do not overwrite its reference.
        self.d8_resolution_combo = None
        self.d8_context_label = None
        self.d8_cancel_button = None
        if maximum_flow_query:
            # There is only one resolution selector, in the main dialog.
            # The auxiliary window contains ONLY the D8 generation group.
            self._d8_window = QDialog(self)
            self._d8_window.setObjectName('HidroCAUMAXCaudalesD8Dialog')
            self._d8_window.setWindowTitle('HidroCAUMAX · Generación de capas D8')
            self._d8_window.setModal(False)
            self._d8_window.setWindowModality(Qt.NonModal)
            d8_layout = QVBoxLayout(self._d8_window)
            d8_layout.setContentsMargins(8, 8, 8, 8)
            drainage_group = DrainageControls(self._d8_window)
            d8_layout.addWidget(drainage_group)
            self._d8_window.resize(760, 260)
            self.d8_open_button.clicked.connect(self._open_maximum_flow_d8)
        else:
            # The rational-method panel already provides D8 tools independently.
            drainage_group = DrainageControls(self)
            drainage_group.hide()
        self.drainage_group = drainage_group
        for name in ('drainage_prepare_button','drainage_threshold','drainage_auto',
                     'drainage_visible','dem_export_button','directions_export_button',
                     'network_export_button','drainage_status','drainage_progress',
                     '_drainage_controls','_drainage_controls_layout','_drainage_exports_widget'):
            setattr(self,name,getattr(drainage_group,name))
        drainage_group.prepare_requested.connect(self._prepare_drainage)
        drainage_group.threshold_changed.connect(self._drainage_threshold_changed)
        drainage_group.automatic_changed.connect(self._drainage_auto_changed)
        drainage_group.visibility_changed.connect(self._drainage_visibility_changed)
        drainage_group.export_requested.connect(self._export_hydrology)
        self._refresh_drainage_controls()
        reports = QGroupBox('', self)
        self._analysis_report_group = reports
        reports.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Fixed)
        report_layout = QGridLayout(reports)
        report_layout.setContentsMargins(6,4,6,4)
        report_layout.setSpacing(4)
        # Save and open the current consultation first; PDF output is last.
        # Keep the existing save/open/report handlers and closing controls.
        self.save_project_button = QPushButton(
            'Guardar' if self._responsive_rational else 'Guardar consulta Caudales SNZI',
            reports)
        self.save_project_button.setEnabled(False)
        self.save_project_button.setMinimumWidth(0)
        self.save_project_button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.save_project_button.setToolTip('Guarda la consulta con la última resolución del MDT aplicada a la divisoria.')
        self.save_project_button.clicked.connect(self._choose_save_project)
        self.open_project_button = QPushButton(
            'Abrir' if self._responsive_rational else 'Abrir Consulta', reports)
        self.open_project_button.clicked.connect(self._choose_open_project)
        self.report_button = QPushButton('Informe (PDF)', reports)
        self.report_button.setEnabled(False)
        self.report_button.clicked.connect(self._report)
        buttons = QDialogButtonBox(reports)
        buttons.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Fixed)
        self.close_button = buttons.addButton('Cerrar', QDialogButtonBox.RejectRole)
        buttons.rejected.connect(self.close)
        # Compact vector icons reproduce the three selected designs without
        # changing the text, positions or native save/open/report connections.
        for button, icon_name in (
                (self.save_project_button, 'guardar_consulta_modelo3.svg'),
                (self.open_project_button, 'abrir_consulta_modelo2.svg'),
                (self.report_button, 'informe_pdf_modelo1.svg')):
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / icon_name)))
            button.setIconSize(QSize(16, 16))
        report_buttons = (self.save_project_button, self.open_project_button,
                          self.report_button, self.close_button)
        for button in report_buttons:
            # Measure the native button before applying either compact style.
            baseline = QPushButton(button.text(), reports)
            baseline.setFont(button.font())
            baseline.setIcon(button.icon())
            baseline.setIconSize(button.iconSize())
            baseline.ensurePolished()
            previous_height = round(baseline.sizeHint().height() * .90)
            baseline.setParent(None)
            baseline.deleteLater()
            button.setStyleSheet('QPushButton { padding: 0px 6px; }')
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.setFixedHeight(max(1, round(previous_height * .80)))
        self.close_button.setStyleSheet('QPushButton { background-color: #FADBD8; color: #742A2A; '
            'border: 1px solid #D69A9A; border-radius: 3px; padding: 0px 6px; } '
            'QPushButton:hover { background-color: #F5C6C2; } '
            'QPushButton:pressed { background-color: #EDB0AA; } '
            'QPushButton:disabled { background-color: #F8ECEA; color: #A79390; border-color: #E3CBC7; }')
        self._report_layout = report_layout
        self.project_save_row = QWidget(reports)
        save_row = QHBoxLayout(self.project_save_row)
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.setSpacing(6)
        self.project_management_label = QLabel('Manejo Proyecto', self.project_save_row)
        title_font = QFont(self.font())
        title_font.setBold(True)
        self.project_management_label.setFont(title_font)
        save_row.addWidget(self.project_management_label)
        save_row.addWidget(self.save_project_button)
        self._report_contents = (self.project_save_row, self.open_project_button, self.report_button, buttons)
        self._report_columns = None
        self._layout_report_controls(4)
        if free_basin:
            outer.addWidget(self._modules_group)
        outer.addWidget(reports)
        self.analysis_tabs.setCurrentIndex(0)
        self.analysis_tabs.currentChanged.connect(self._show_analysis_tab)
        self._show_analysis_tab(self.analysis_tabs.currentIndex())
        if is_free_basin_query(query):
            from .free_basin_rational import FreeClimate
            self._free_climate = FreeClimate(self)
            self.open_project_button.setToolTip('Abrir otra cuenca de cierre libre.')
            self.report_button.setToolTip('Informe de la divisoria activa y de los cálculos disponibles.')
            self.new_selection_button.setToolTip('Elegir un nuevo cierre libre en el mapa.')
            self._boundary_adopt_existing = False
        self.finished.connect(self.dispose)
        tree = QgsProject.instance().layerTreeRoot()
        self._preview_signals = (
            self.iface.mapCanvas().destinationCrsChanged,
            self.iface.mapCanvas().extentsChanged,
            tree.visibilityChanged, tree.addedChildren, tree.removedChildren,
            self.hypsometry_widget.opacity_slider.valueChanged,
        )
        for signal in self._preview_signals:
            signal.connect(self._preview)
        project = QgsProject.instance()
        self._caumax_network_signals = (project.layersAdded, project.layersRemoved) if free_basin else ()
        for signal in self._caumax_network_signals:
            signal.connect(self._refresh_caumax_modules)
        project.writeProject.connect(self._preserve_working_crops)
        # A change of point still invalidates SNCZI, even when pinned.
        if (parent is not None and not is_rational_query(query)
                and saved_session is None):
            if independent_window:
                source_window.destroyed.connect(self._source_destroyed)
            for name in ('txtX', 'txtY'):
                field = getattr(parent, name, None)
                if field is not None:
                    self._connect_parent(field.textChanged, self._parent_query_changed)
            for button in getattr(parent, 'buttonsAndLayers', {}):
                self._connect_parent(button.toggled, self._parent_query_changed)
        self._qgis_window = getattr(self.iface, 'mainWindow', lambda: None)()
        self._placement_origin = None
        self._delineation_target = None
        if parent is not None:
            origin = parent.window()
            if isinstance(origin, QDialog) and origin is not self._qgis_window:
                self._placement_origin = origin
        self._placement_timer = QTimer(self)
        self._placement_timer.setSingleShot(True)
        self._placement_timer.timeout.connect(self._place_beside_map)
        if self._qgis_window is not None:
            self._qgis_window.installEventFilter(self)
        available = _available_screen_geometry(self._placement_origin or self._qgis_window or self)
        initial_width = (_delineated_basin_frame(available).width() if free_basin
                         else round(available.width() * .36))
        self.resize(initial_width, available.height())
        self._row_timer.start(0)
        from .delineation_cleanup import register_dialog
        register_dialog(self)
        if initial_analysis is not None:
            if not is_free_basin_query(query) or saved_session is not None:
                raise ValueError('El análisis precalculado solo se admite para el cierre libre nuevo.')
            self._task = SimpleNamespace(result=initial_analysis)
            self._completed(self._task, True)
        elif saved_session is None:
            self._start()
        else:
            self._restore_session(saved_session)

    def _show_analysis_tab(self, position):
        if self._disposed or position < 0:
            return
        index = self.analysis_tab_ids[position]
        horizontal = self.body_scroll.horizontalScrollBar()
        vertical = self.body_scroll.verticalScrollBar()
        previous = self._active_analysis_tab
        if previous == 3 and index != 3:
            self._vector_map_link.clear()
            if hasattr(self, "_internal_po_highlight"):
                self._internal_po_highlight.clear()
        if previous >= 0 and not self._analysis_scroll_restore.isActive():
            self._tab_scroll_positions[previous] = (horizontal.value(), vertical.value())
        self._raster_scroll_anchor = None
        self._active_analysis_tab = index
        self._analysis_scroll_pending = True
        # Both views use the same live controls, including when a page
        # shows a subset of the analysis.
        page_layout = self.analysis_tabs.widget(position).layout()
        page_layout.addWidget(self.analysis_content)
        self.analysis_content.show()
        tab_sections = self._analysis_sections_by_tab[index]
        hydrology = self.basin_hydrology_widget
        only_p0 = index == 3
        if only_p0:
            self._po_auto_preview.enter()
        only_rainfall = index == 1
        hydrology.p0_group.setVisible(not only_rainfall)
        hydrology.clc2000_widget.setVisible(not only_rainfall)
        hydrology.siose_widget.setVisible(not only_rainfall)
        hydrology.soil_groups_box.setVisible(not only_rainfall)
        hydrology.igme_hydrogeology_widget.setVisible(not only_rainfall and not hydrology._internal_enabled)
        hydrology.rainfall_group.setVisible(not only_p0)
        hydrology.layout().setAlignment(hydrology.p0_group, Qt.AlignTop if only_p0 else Qt.Alignment())
        for section in self._analysis_sections:
            section.setVisible(section in tab_sections)
        self.terrain_raster_panel.set_interpretation_active(index == 0)
        if index == 5:
            self._agroclimate_controller.enter()
        if index == 4 and is_free_basin_query(self.query):
            self._refresh_snczi_storm_inputs()
        page_layout.activate()
        self.body_scroll.widget().layout().activate()
        self._row_timer.start(0)
        # Reapply after Qt updates the scroll ranges for the shorter or longer page.
        self._restore_analysis_scroll()
        self._queue_analysis_scroll_restore()

    def set_rational_storm_inputs(self, inputs, message='', runoff_context=None):
        """Publish the current native fields without reading rainfall rasters."""
        if self._disposed or self.storm_blocks_widget is None or not self._responsive_rational:
            return
        self._storm_native_bound = True
        self._storm_inputs = deepcopy(inputs)
        self._storm_input_message = str(message)
        self.storm_blocks_widget.set_inputs(self._storm_inputs, message=message, runoff_context=runoff_context)

    def _seed_rational_precipitation_queries(self, query, saved_state=None):
        from .rational_storm_inputs import saved_calculation_rainfall_mm
        hydrology = self.basin_hydrology_widget
        hydrology.preserve_saved_query_inputs(saved_state)
        hydrology.set_rational_query_defaults(
            query.period, saved_calculation_rainfall_mm(query), refresh=False)

    def set_rational_precipitation_defaults(self, period, precipitation):
        if self._responsive_rational and not self._disposed:
            self.basin_hydrology_widget.set_rational_query_defaults(period, precipitation)

    def _set_snczi_storm_inputs(self, inputs, message='', *, runoff_context=None):
        """Publish the committed basin inputs outside the native rational dialog."""
        if self._disposed or is_rational_query(self.query) or self.storm_blocks_widget is None:
            return
        self._storm_inputs = deepcopy(inputs)
        self._storm_input_message = str(message)
        self.storm_blocks_widget.set_inputs(self._storm_inputs, message=message, runoff_context=runoff_context)
        if not (self._smoothing_loading or self._basin_hydrology_loading or self._quantiles_loading):
            # Derived storm inputs do not change the map. Retain the saved
            # offline image when the original MDT is unavailable on reopening.
            self._cache_variant_state()

    def _refresh_snczi_storm_inputs(self):
        controller = getattr(self, '_snczi_storm_controller', None)
        if controller is not None:
            controller.refresh()

    def _block_storm_inputs(self, message='Esperando a que termine la actualización de la cuenca activa.'):
        if getattr(self, 'storm_blocks_widget', None) is None:
            return
        self._storm_input_message = message
        self.storm_blocks_widget.set_inputs(self._storm_inputs, message=self._storm_input_message)
        if self.scs_calculation_widget is not None:
            self.scs_calculation_widget.manual.set_runoff_context(None)

    def _storm_controls_changed(self):
        if self._disposed or self._smoothing_loading or self.analysis is None:
            return
        self._restored = False
        self._cache_variant_state()

    def _preserve_raster_scroll(self):
        panel = self.terrain_raster_panel
        if self._disposed or self._active_analysis_tab != 0 or not panel.isVisible():
            return
        if self._raster_scroll_anchor is None:
            self._raster_scroll_anchor = panel.mapTo(self.body_scroll.viewport(), QPoint()).y()
        self._analysis_scroll_pending = True
        self._queue_analysis_scroll_restore()

    def _queue_analysis_scroll_restore(self, *_):
        if self._analysis_scroll_pending and not self._disposed:
            self._analysis_scroll_restore.start(0)

    def _stop_analysis_scroll_restore(self, *_):
        self._analysis_scroll_pending = False
        self._raster_scroll_anchor = None
        self._analysis_scroll_restore.stop()

    def _restore_analysis_scroll(self):
        if self._disposed:
            return
        if self._raster_scroll_anchor is not None:
            self.body_scroll.widget().layout().activate()
            self._restore_raster_scroll()
            if not self.terrain_raster_panel.distribution_loading:
                self._stop_analysis_scroll_restore()
            return
        x, y = self._tab_scroll_positions[self._active_analysis_tab]
        self.body_scroll.horizontalScrollBar().setValue(x)
        self.body_scroll.verticalScrollBar().setValue(y)

    def _restore_raster_scroll(self):
        offset = self._raster_scroll_anchor
        if offset is None or self._disposed:
            return
        viewport = self.body_scroll.viewport()
        current = self.terrain_raster_panel.mapTo(viewport, QPoint()).y()
        vertical = self.body_scroll.verticalScrollBar()
        vertical.setValue(vertical.value() + current - offset)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_row_timer'):
            self._row_timer.start(0 if self._responsive_rational else 80)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._initial_placement_done:
            self._placement_timer.start(0)

    def set_delineation_placement(self, picker):
        """Take the current visible frame of the picker as the opening anchor."""
        from .native_dialog_resize import _visible_frame

        available = _available_screen_geometry(picker)
        self._delineation_target = _delineated_basin_frame(available, source_frame=_visible_frame(picker))
        self._initial_placement_done = False
        _apply_basin_frame(self, _visible_frame(self), self._delineation_target)
        if self.isVisible():
            self._placement_timer.start(0)

    def retain_free_analysis_on_close(self):
        """Allow the outlet dialog to reopen this analysis with its live MDT."""
        self._retain_free_analysis = True
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        QgsProject.instance().aboutToBeCleared.connect(self._close_free_analysis_for_project_change)

    def _close_free_analysis_for_project_change(self):
        self.dispose()
        self.close()

    def done(self, result):
        if (result == QDialog.Rejected and self._retain_free_analysis
                and not self._disposed and not self._delineation_cleared and self.analysis is not None):
            self._close_outlet_selection()
            self._stop_flow_animation()
            for dialog in (self._morphology_dialog, self._maximum_dialog, self._d8_window):
                if dialog is not None:
                    dialog.close()
            self._view3d.stop()
            self.hypsometry_widget.clear_selection()
            self.hide()
            return
        super().done(result)

    def eventFilter(self, watched, event):
        if watched is getattr(self, 'terrain_raster_panel', None) and event.type() == QEvent.Move:
            # The panel may move even when Qt leaves the scrollbar range unchanged.
            self._restore_raster_scroll()
        if (watched is getattr(self, 'resolution_group', None)
                and event.type() in (QEvent.Resize, QEvent.Show)):
            # Use the free end of the group title, above the explanatory text.
            pin = self.pin_button
            top = watched.contentsMargins().top() + watched.layout().contentsMargins().top()
            pin.setFixedHeight(min(25, max(1, top - 2)))
            pin.move(max(0, watched.width() - pin.width() - 3), 0)
        follows_qgis = (watched is getattr(self, '_qgis_window', None)
                        and not getattr(self, '_initial_placement_done', True))
        if (not getattr(self, '_disposed', True) and follows_qgis
                and event.type() in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.WindowStateChange)):
            self._placement_timer.start(0)
        if (hasattr(self, '_row_timer')
                and watched in (self.table.viewport(), getattr(self, '_resolution_checks_widget', None),
                                getattr(self, 'context_header', None), self.body_scroll.viewport(),
                                self.analysis_header_scroll.viewport())
                and event.type() == QEvent.Resize):
            self._row_timer.start(0)
        return super().eventFilter(watched, event)

    def _place_beside_map(self):
        """Apply the one-time frame for this analysis window."""
        if self._disposed or not self.isVisible() or self._initial_placement_done:
            return
        if self.isMaximized() or self.isMinimized():
            self._initial_placement_done = True
            return
        from .native_dialog_resize import _visible_frame

        frame = _visible_frame(self)
        if (target := getattr(self, '_delineation_target', None)) is not None:
            _apply_basin_frame(self, frame, target)
            self._initial_placement_done = True
            return
        if is_free_basin_query(getattr(self, 'query', None)):
            available = _available_screen_geometry(self._qgis_window or self)
            _apply_basin_frame(self, frame, _delineated_basin_frame(available))
            self._initial_placement_done = True
            return
        origin = self._placement_origin
        try:
            if origin is not None and (not origin.isVisible() or origin.isMinimized()):
                origin = None
        except RuntimeError:
            origin = None
        anchor = self._qgis_window or origin or self
        available = _available_screen_geometry(anchor)
        source_frame = _visible_frame(origin) if origin is not None else None
        source_top = origin.mapToGlobal(QPoint(0, 0)).y() if origin is not None else None
        fallback = _visible_frame(self._qgis_window) if self._qgis_window is not None else None
        if source_frame is not None and fallback is not None:
            # Keep QGIS' right edge even if the user moved the calculation.
            source_frame.moveRight(fallback.right())
            screen = QApplication.screenAt(QPoint(fallback.right(), source_top))
            if screen is not None:
                available = screen.availableGeometry()
        border_width = max(0, frame.width() - self.width())
        border_height = max(0, frame.height() - self.height())
        target = _initial_basin_frame(available, source_frame=source_frame,
            source_client_top=source_top, fallback_frame=fallback,
            minimum_width=self.minimumWidth() + border_width,
            minimum_frame_height=(1 if origin is not None else self.minimumHeight()) + border_height)
        _apply_basin_frame(self, frame, target)
        self._initial_placement_done = True

    def _fit_rows(self):
        if self._disposed:
            return
        if self._responsive_rational:
            self._fit_rational_width()
        self._fit_module_controls()
        self._fit_report_controls()
        width = self._usable_body_width()
        self.hypsometry_widget.fit_width(width)
        self.course_terrain_widget.fit_width(width)
        self.basin_hydrology_widget.fit_width(width)
        self._layout_resolution_options()
        self._fit_resolution_actions()
        self._fit_context_header()
        self._fit_smoothing_controls()
        self._fit_analysis_header()
        self._fit_drainage_controls()
        if is_free_basin_query(self.query):
            if self._active_analysis_tab == 4:
                self.storm_blocks_widget.fit_width(width)
            return
        width = self.table.viewport().width()
        header = self.table.horizontalHeader()
        blocked = header.blockSignals(True)
        try:
            # Remove the separate unit column and give its space to comments.
            # Parameter names may wrap but must never be truncated.
            metrics = self.table.fontMetrics()
            value_labels = [self.table.item(row, 1).text()
                            for row in range(self.table.rowCount())]
            value_width = max(
                metrics.horizontalAdvance('Valor') + 18,
                *(metrics.horizontalAdvance(text) + 16 for text in value_labels))
            value_width = min(value_width, max(72, round(width * .22)))
            name_width = compact_parameter_width(self.table, width)
            widths = (name_width, value_width,
                      max(20, width - name_width - value_width))
            for column, value in enumerate(widths):
                self.table.setColumnWidth(column, value)
        finally:
            header.blockSignals(blocked)
        self.table.itemDelegateForColumn(2).wrap_full = self._responsive_rational and width < 500
        fit_morphology_rows(self.table)

    def _fit_analysis_header(self):
        scroll = self.analysis_header_scroll
        header_layout = self.analysis_header.layout()
        # At ordinary heights the header is fully visible. A short window
        # can scroll it separately without obscuring the tabs or their footer.
        minimum = header_layout.minimumSize()
        width = scroll.viewport().width()
        horizontal_bar = 0
        if not self._responsive_rational and width < minimum.width():
            width = minimum.width()
            horizontal_bar = scroll.horizontalScrollBar().sizeHint().height()
        required = max(minimum.height(), header_layout.heightForWidth(width))
        if self.analysis_header.minimumHeight() != required:
            self.analysis_header.setMinimumHeight(required)
        layout = self.layout()
        margins = layout.contentsMargins()
        available = (self.height() - margins.top() - margins.bottom() - layout.spacing()
                     - self.analysis_tabs.minimumSizeHint().height())
        height = min(required + horizontal_bar, max(1, available))
        if is_free_basin_query(self.query):
            # Keep the active tab usable even when the point and MDT controls wrap.
            height = min(height, max(100, int(self.height() * .52)))
        if scroll.minimumHeight() != height or scroll.maximumHeight() != height:
            scroll.setFixedHeight(height)

    def _usable_body_width(self):
        margins = self.body_scroll.widget().layout().contentsMargins()
        return max(1, self.body_scroll.viewport().width() - margins.left() - margins.right())

    @staticmethod
    def _usable_group_width(group, nested=None):
        margins = [group.contentsMargins(), group.layout().contentsMargins()]
        if nested is not None:
            margins.append(nested.contentsMargins())
        return max(1, group.width() - sum(margin.left() + margin.right() for margin in margins))

    def _fit_rational_width(self):
        body = self.body_scroll.widget()
        width = self._usable_body_width()
        font = QFont(self.font())
        size = font.pointSizeF()
        if 0 < size and width < 600:
            font.setPointSizeF(max(min(8., size), round(size * (0.82 + 0.18 * width / 600.) * 4) / 4))
        for panel in (body, self.analysis_header):
            if panel.font() != font:
                panel.setFont(font)

    def _fit_module_controls(self):
        group = self._modules_group
        if group is None:
            return
        layout = group.layout()
        available = self._usable_group_width(group)
        spacing = layout.horizontalSpacing()
        widths = [button.sizeHint().width() for button in self._module_buttons[:-1]]
        columns = next((count for count in (4, 2)
                        if sum(max(widths[col::count]) for col in range(count))
                        + spacing * (count - 1) <= available), 1)
        self._layout_module_controls(columns)

    def _layout_module_controls(self, columns):
        if columns == self._module_columns:
            return
        layout = self._modules_group.layout()
        layout.setColumnStretch(self._module_columns, 0)
        for button in self._module_buttons:
            layout.removeWidget(button)
        principal = self._module_buttons[:-1]
        for index, button in enumerate(principal):
            row, col = divmod(index, columns)
            layout.addWidget(button, row, col, Qt.AlignLeft)
        last_row = (len(principal) + columns - 1) // columns
        layout.addWidget(self.hydraulics_button, last_row, 0, 1, columns, Qt.AlignLeft)
        layout.setColumnStretch(columns, 1)
        self._module_columns = columns

    def _fit_report_controls(self):
        available = self._usable_group_width(self._analysis_report_group)
        buttons = (self.save_project_button, self.open_project_button, self.report_button, self.close_button)
        font = QFont(self.body_scroll.widget().font())
        for button in buttons:
            if button.font() != font:
                button.setFont(font)
        title_font = QFont(font)
        title_font.setBold(True)
        self.project_management_label.setFont(title_font)
        widths = [max(widget.minimumSizeHint().width(), widget.sizeHint().width())
                  for widget in self._report_contents]
        spacing = self._report_layout.horizontalSpacing()
        if sum(widths) + spacing * 3 <= available:
            columns = 4
        elif max(widths[::2]) + max(widths[1::2]) + spacing <= available:
            columns = 2
        else:
            columns = 1
        self._layout_report_controls(columns)

    def _layout_report_controls(self, columns):
        if columns == self._report_columns:
            return
        self._report_columns = columns
        layout = self._report_layout
        for widget in self._report_contents:
            layout.removeWidget(widget)
        for index in range(5):
            layout.setColumnStretch(index, 0)
        layout.setColumnStretch(3 if columns == 4 else columns - 1, 1)
        for index, widget in enumerate(self._report_contents):
            close = index == len(self._report_contents) - 1
            col = 4 if close and columns == 4 else index % columns
            layout.addWidget(widget, index // columns, col,
                             Qt.AlignRight if close else Qt.AlignLeft)

    def _fit_resolution_actions(self):
        """Keep the actions readable across the width of the window."""
        buttons = self._resolution_action_buttons
        scroll = self._resolution_actions_scroll
        animation = self.flow_animation_button if scroll is None else None
        all_buttons = (*buttons, animation) if animation is not None else buttons
        layout = self._resolution_actions_layout
        spacing = layout.horizontalSpacing()
        available = (max(1, self._usable_group_width(self.resolution_group, layout) - 2 * spacing)
                     if scroll is None else scroll.width())
        font = QFont(self.font())
        points = font.pointSizeF() if font.pointSizeF() > 0 else 10.
        if not self._responsive_rational:
            points = min(points, 8.5)
        minimum = min(points, 8.)
        while True:
            font.setPointSizeF(points)
            for button in all_buttons:
                button.setFont(font)
            widths = [max(button.sizeHint().width(), button.minimumSizeHint().width())
                      for button in buttons]
            required = sum(widths) + spacing * (len(buttons) - 1)
            extra = animation.sizeHint().width() + 2 * spacing if animation is not None else 0
            if required + extra <= available or points <= minimum:
                break
            points = max(minimum, points - .25)
        if animation is not None:
            self._wrap_resolution_actions(widths, available)
        height = max(25, max(button.fontMetrics().height() for button in all_buttons) + 7)
        for button in all_buttons:
            button.setMinimumWidth(0)
            button.setMaximumWidth(16777215)
            button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
            button.setFixedHeight(height)
        if scroll is not None:
            bar_height = scroll.horizontalScrollBar().sizeHint().height() if required > available else 0
            scroll.setFixedHeight(height + bar_height)

    def _wrap_resolution_actions(self, widths, available):
        buttons = self._resolution_action_buttons
        animation = self.flow_animation_button
        layout = self._resolution_actions_layout
        spacing = layout.horizontalSpacing()
        required = sum(widths) + spacing * (len(buttons) - 1)
        if required <= available:
            columns = len(buttons)
        elif max(widths[::2]) + max(widths[1::2]) + spacing <= available:
            columns = 2
        else:
            columns = 1
        self._layout_resolution_actions(columns)
        action_row = (len(buttons) - 1) // columns
        required = sum(max(widths[column::columns]) for column in range(columns))
        required += spacing * (columns - 1)
        same_row = required + animation.sizeHint().width() + 2 * spacing <= available
        slot = (action_row if same_row else action_row + 1, same_row)
        if slot != self._resolution_animation_slot:
            self._resolution_animation_slot = slot
            layout.removeWidget(animation)
            if same_row:
                layout.addWidget(animation, slot[0], self._resolution_animation_column,
                                 Qt.AlignRight | Qt.AlignVCenter)
            else:
                layout.addWidget(animation, slot[0], 0, 1, self._resolution_animation_column + 1,
                                 Qt.AlignRight | Qt.AlignVCenter)

    def _layout_resolution_actions(self, columns):
        if columns == self._resolution_action_columns:
            return
        self._resolution_action_columns = columns
        layout = self._resolution_actions_layout
        controls = self._resolution_action_buttons
        for control in controls:
            layout.removeWidget(control)
        for index, control in enumerate(controls):
            row, col = divmod(index, columns)
            layout.addWidget(control, row, col, Qt.AlignLeft | Qt.AlignVCenter)

    def set_new_selection_handler(self, handler, pending=None):
        """The native host starts and reports the active CAUMAX map pick."""
        self._new_selection_handler = handler
        self._new_selection_pending = pending
        self.new_selection_button.setEnabled(callable(handler) and not self._disposed)

    def _new_selection(self, *args):
        if self._disposed or not callable(self._new_selection_handler):
            return
        if self._saving_project:
            self._set_resolution_status_text(
                'Espera a que termine el guardado antes de seleccionar un nuevo punto.')
            return
        try:
            started = bool(self._new_selection_handler())
            if self._disposed:
                return
            if started:
                if is_free_basin_query(self.query):
                    self.resolution_status.clear()
                    self.resolution_status.hide()
                else:
                    self._set_resolution_status_text(
                        'Método Racional: selecciona el nuevo cierre en el mapa. '
                        'Cuando termine el cálculo, abre IC-5.2 Análisis Cuenca.'
                        if is_rational_query(self.query) else
                        'Nuevo punto activo: haz clic en el mapa de QGIS. '
                        'CAUMAX consultará el caudal y HidroCAUMAX recalculará '
                        'automáticamente la nueva cuenca.')
            else:
                self._set_resolution_status_text(
                    'No se pudo activar la selección de punto en CAUMAX.')
        except (RuntimeError, ValueError, AttributeError) as error:
            self._set_resolution_status_text('No se puede seleccionar: ' + str(error))

    def _fit_smoothing_controls(self):
        """Keep the smoothing controls and export labels legible as the dialog resizes."""
        if is_free_basin_query(self.query):
            self._fit_divisoria_controls()
            return
        self.original_check.setText('Contorno')
        self.original_check.setToolTip('Divisoria original · contorno de celdas')
        group = self.export_button.parentWidget()
        controls = self._smoothing_controls
        buttons = (self.export_closure_button, self.export_button)
        group_width = self._usable_group_width(group)
        slider_width = min(94, max(42, group_width // 6)) if self._responsive_rational else 94
        font = QFont(self.body_scroll.widget().font() if self._responsive_rational else self.font())
        points = font.pointSizeF() if font.pointSizeF() > 0 else 10.
        minimum = min(points, 8.)
        spacing = self._smoothing_controls_layout.spacing()
        while True:
            font.setPointSizeF(points)
            for control in (*controls, *buttons):
                if control.font() != font:
                    control.setFont(font)
            export_width = max(max(button.sizeHint().width(), button.minimumSizeHint().width())
                               for button in buttons)
            available = group_width - export_width - group.layout().spacing()
            widths = [max(control.sizeHint().width(), control.minimumSizeHint().width())
                      for control in controls]
            widths[2] = slider_width
            needed = sum(widths) + spacing * (len(controls) - 1)
            if needed <= available or self._responsive_rational or points <= minimum:
                break
            points = max(minimum, points - .25)
        if needed > available:
            slider_width = min(slider_width, max(40, available - widths[1] - spacing))
            widths[2] = slider_width
        self.contour_transparency.setFixedWidth(slider_width)
        self._wrap_smoothing_controls(widths, available, (1, 3, 4, len(controls)))
        # Keep the existing type size. Measure the unmodified compact QGIS
        # button at the final font, then increase its natural height by 5%.
        # Do not compound the increase when the dialog is resized again.
        for button in buttons:
            native = QPushButton(button.text(), group)
            native.setFont(button.font())
            native.setStyleSheet(button.styleSheet())
            native.setIcon(button.icon())
            native.setIconSize(button.iconSize())
            native.ensurePolished()
            original_height = native.sizeHint().height()
            native.setParent(None)
            native.deleteLater()
            requested = max(button.fontMetrics().height() + 4,
                            round(original_height * 1.05))
            if button.minimumHeight() != requested or button.maximumHeight() != requested:
                button.setFixedHeight(requested)

    def _fit_divisoria_controls(self):
        controls = self._smoothing_controls
        available = self._usable_group_width(self.original_check.parentWidget())
        spacing = self._smoothing_controls_layout.spacing()
        font = self._resolution_checks_widget.font()
        for control in (*controls, *self._smoothing_degree_controls):
            if control.font() != font:
                control.setFont(font)
        height = self.smoothing_degree.sizeHint().height()
        button = self.cancel_delineation_button
        self.smoothing_degree.setFixedHeight(height)
        button.setFixedHeight(height)
        icon_size = min(19, max(1, height - 4))
        button.setIconSize(QSize(icon_size, icon_size))
        widths = [0 if control.isHidden() else
                  min(control.maximumWidth(), max(control.sizeHint().width(), control.minimumSizeHint().width()))
                  for control in controls]
        if not self.closure_label.isHidden():
            closure_width = self.closure_label.fontMetrics().horizontalAdvance(self.closure_label.text())
            self.closure_label.setWordWrap(closure_width > available)
            widths[-1] = min(available, closure_width)
            self.closure_label.setMinimumHeight(self.closure_label.heightForWidth(widths[-1]))
        self._wrap_smoothing_controls(widths, available, (2, 4, len(controls)))

        # Start Grado beneath Suavizado. On narrow dialogs the left-aligned
        # STOP button and spin box still need to fit without overlapping.
        index = controls.index(self.smooth_check)
        row_start = 0
        for count in self._smoothing_row_sizes:
            if row_start + count > index:
                break
            row_start += count
        left = sum(widths[row_start:index]) + (index - row_start) * spacing
        degree_width = sum(control.sizeHint().width() for control in self._smoothing_degree_controls[1:]) + spacing
        self._smoothing_degree_row.setColumnMinimumWidth(0, max(0, min(left, available - degree_width) - spacing))

    def _wrap_smoothing_controls(self, widths, available, breaks):
        spacing = self._smoothing_controls_layout.spacing()
        sizes = []
        start = 0
        while start < len(widths):
            stop = next((end for end in reversed(breaks) if end > start
                         and sum(widths[start:end]) + spacing * (end - start - 1) <= available),
                        start + 1)
            sizes.append(stop - start)
            start = stop
        self._flow_smoothing_controls(tuple(sizes))

    def _flow_smoothing_controls(self, sizes):
        if sizes == self._smoothing_row_sizes:
            return
        self._smoothing_row_sizes = sizes
        controls = self._smoothing_controls
        for row in self._smoothing_rows:
            for control in controls:
                row.removeWidget(control)
        offset = 0
        for row, count in zip(self._smoothing_rows, sizes):
            for control in controls[offset:offset + count]:
                row.insertWidget(row.count() - 1, control, int(control is self.closure_label))
            offset += count

    def _fit_drainage_controls(self):
        # Native maximum-flow controls are fitted in their modeless D8 window.
        if not self.drainage_group.isHidden():
            self.drainage_group.fit_to_width()

    def _update_context(self):
        query,analysis = self.query,self.analysis
        rational = is_rational_query(query)
        coordinates = lambda value: format_decimal(value, '.3f').rstrip('0').rstrip(',')
        self.context_point.setText(
            f'Punto de cierre original: X={coordinates(query.x)}; Y={coordinates(query.y)} · '
            f'{query.crs.authid() or query.crs.description()}')
        if analysis is not None:
            self.context_mdt.setText('MDT activo: '+_compact_resolution(analysis.cell_width,analysis.cell_height))
        if is_free_basin_query(query):
            crs = query.crs.authid().replace(':', '') or query.crs.description()
            self.closure_label.setText(f'Cierre X{query.x:.2f} Y{query.y:.2f} {crs}'.rstrip())
            self.closure_label.setToolTip(query.crs.description())
            self.closure_label.setVisible(analysis is not None)
            if hasattr(self, '_row_timer'):
                self._row_timer.start(0)
            help_text = ''
            reference = getattr(self._resolution_controller, 'variants', {}).get('25', {}).get('analysis')
            if analysis is not None and (analysis.cell_count < 10 or
                    (reference is not None and not 0.5 <= analysis.area_m2 / reference.area_m2 <= 2)):
                help_text = ('⚠ Revisa el cierre con «Nuevo cierre». La celda puede estar fuera del cauce '
                              f'({analysis.cell_count} celdas aportantes).')
            self.resolution_help.setText(help_text)
        elif rational:
            native = getattr(query, 'rational_context', None) or {}
            transform = native.get('geotransform')
            resolution = (_compact_resolution(abs(float(transform[1])), abs(float(transform[5])))
                          if isinstance(transform, (list, tuple)) and len(transform) == 6 else 'nativo')
            self.resolution_help.setText(
                'El método racional utiliza el MDT ' + resolution + '. Aquí puede seleccionar '
                'otras resoluciones para actualizar la morfología, la hipsometría '
                'y las medias de P₀ y Pd de la cuenca. La malla de 100 m promedia 4 × 4 celdas del MDT25 del CNIG. '
                'Con Método Racional abierto, el P₀ medio '
                'se aplica al cálculo del caudal.')
        else:
            self.resolution_help.setText(
                'La aplicación CAUMAX original utiliza MDT de tamaño de celda 500mx500m. '
                'La malla de 100 m se obtiene por media de bloques de 4 × 4 celdas del MDT25 del CNIG. '
                'Todos los cálculos se actualizarán automáticamente')
        self.resolution_help.setVisible(bool(self.resolution_help.text()))
        snap = analysis.diagnostics.get('outlet_snap') if analysis is not None else None
        context = ''
        if snap and not rational:
            context = (
                f"Desplazamiento desde el punto original: {format_decimal(snap['distance_m'], '.2f')} m. "
                'Mapa: original naranja; cierre ajustado azul.'
                '\nCierre aproximado a centro de celda; no es una sección topográfica exacta. '
                'La referencia sigue siendo el punto original.')
        self.context.setText(context)
        self.context.setVisible(bool(context))
        self._fit_context_header()

    def _fit_context_header(self):
        """Keep both complete identifiers on one line whenever space permits."""
        available = self.context_header.contentsRect().width()-12
        font = QFont(self.font())
        points = font.pointSizeF()
        if points <= 0:
            points = 10.
            font.setPointSizeF(points)
        minimum = min(points, max(8., points*.70))
        labels = (self.context_mdt,self.context_point)
        def required():
            metrics = QFontMetrics(font)
            return sum(metrics.horizontalAdvance(label.text()) for label in labels)+4
        while required() > available and points > minimum:
            points = max(minimum, points-.25)
            font.setPointSizeF(points)
        for label in labels:
            if label.font() != font:
                label.setFont(font)
            label.setToolTip(label.text())
        self.context_mdt.setMinimumWidth(QFontMetrics(font).horizontalAdvance(self.context_mdt.text())+2)
        # Very narrow windows retain every coordinate by wrapping the right
        # label; ordinary widths display both labels in the same first line.
        self.context_point.setWordWrap(required() > available)

    def _render_interpretations(self):
        """Use the same local, current-value interpretation as the PDF."""
        if is_free_basin_query(self.query):
            return
        ready = (not self._disposed and self._interpretations_valid and self.analysis is not None
                 and self._surface_valid and not self._surface_pending
                 and not self._resolution_pending and self._task is None)
        values = dict(self.analysis.values) if ready else {}
        if ready:
            values['cell_resolution'] = (self.analysis.cell_width, self.analysis.cell_height)
        self.table.horizontalHeaderItem(2).setText('Interpretación')
        for row, metric in enumerate(self._table_metrics):
            text = interpret_value(metric.key, values.get(metric.key), values) if ready else ''
            self.table.item(row, 2).setText(text)
            detail = text + '\n\n' + interpretation_reference(metric.key) if text else ''
            self.table.item(row, 2).setToolTip(
                '<qt>' + escape(detail).replace('\n', '<br>') + '</qt>' if detail else '')
        self._row_timer.start(0)

    def _clear_interpretations(self):
        """Do not retain comments from an earlier basin while recalculating."""
        self._interpretations_valid = False
        self._refresh_snczi_storm_inputs()
        if is_free_basin_query(self.query):
            return
        for row in range(self.table.rowCount()):
            self.table.item(row, 2).setText('')
            self.table.item(row, 2).setToolTip('')
        self._row_timer.start(0)

    def _source_destroyed(self):
        # The native fields are about to be deleted by Qt. Disconnecting
        # their bound signals later can dereference freed widgets in PyQt.
        self._parent_connections.clear()

    def _connect_parent(self, signal, slot):
        signal.connect(slot)
        self._parent_connections.append((signal, slot))

    def _parent_query_changed(self, *args):
        # The native point picker changes X, Y and the selected flow in several
        # Qt signals. While our Nuevo punto owns the picker, preserve this
        # window and its previous results until CAUMAX confirms a *valid*
        # complete query. The host then replaces it atomically.
        if callable(self._new_selection_pending) and self._new_selection_pending():
            return
        self.reject()

    def set_rational_input_handler(self, handler):
        self._rational_input_handler = handler
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)

    def set_rational_climate_handler(self, read_period, apply_record, read_selection, read_ready=None):
        if self._responsive_rational and self._climate_panel is not None:
            self._climate_panel.set_link(read_period, apply_record, read_selection, read_ready)

    def rational_p0_input(self):
        """Return the selected raw P₀, including a missing value for that source."""
        if (self._disposed or self.analysis is None or self._delineation_cleared
                or self._task is not None or not self._surface_valid
                or self._surface_pending or self._resolution_pending):
            return None
        from .basin_hydrology import basin_fingerprint
        state = self.basin_hydrology_widget.snapshot() or {}
        if state.get('basin_fingerprint') != basin_fingerprint(self.analysis):
            return None
        source = state.get('po_source', 'miteco500')
        if source == 'none':
            # Keep the native rational input; never transfer an unchecked raster.
            return state['basin_fingerprint'], source, None
        key = BasinDialog._po_result_key(BasinDialog._po_kind(source))
        record = state.get(key) or {}
        mean = record.get('mean_mm') if record.get('status') in ('ok', 'partial') else None
        if source in ('internal','siose'):
            from .po_soil import applied_basin_mean
            mean = applied_basin_mean(state.get('po_soil'),state.get('po_'+source+'_info',{}),record,source=source)
        return state['basin_fingerprint'], source, mean

    def _rational_precipitation_state(self):
        if (not (is_rational_query(self.query) or is_free_basin_query(self.query))
                or self._disposed or self.analysis is None
                or self._delineation_cleared or self._task is not None
                or not self._surface_valid or self._surface_pending or self._resolution_pending):
            return None
        from .basin_hydrology import basin_fingerprint
        state = self.basin_hydrology_widget.snapshot()
        if state is None or state['basin_fingerprint'] != basin_fingerprint(self.analysis):
            return None
        return state

    def rational_precipitation_input(self, period):
        """Mean for the calculator's T; a separate chart query cannot change T."""
        from .basin_hydrology_widget import estimate_precipitation_input
        state = self._rational_precipitation_state()
        if state is None:
            return None
        estimated = estimate_precipitation_input(state, period)
        if estimated is None:
            return None
        return state['basin_fingerprint'], estimated['source_identity'], estimated['mean_mm']

    def rational_precipitation_series(self, *, partial=False):
        """Use the same daily quantiles as the visible rainfall table."""
        from hashlib import sha256
        import json
        from .basin_hydrology import PERIODS, effective_rainfall
        state = self._rational_precipitation_state()
        if state is None:
            return None
        series, sources = {}, []
        records = effective_rainfall(state)
        for period in PERIODS:
            record = records.get(str(period)) or {}
            value = record.get('mean_mm')
            if (record.get('status') not in ('ok', 'partial', 'external') or isinstance(value, bool)
                    or not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0):
                if partial:
                    continue
                return None
            series[period] = float(value)
            sources.append((period, record.get('source_path'), record.get('edited_clip_sha256'), value))
        if not series:
            return None
        identity = sha256(json.dumps((state['basin_fingerprint'], sources),
                                     ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
        return state['basin_fingerprint'], identity, series

    def rational_torrentiality_input(self):
        if not (is_rational_query(self.query) or is_free_basin_query(self.query)):
            return None
        return self._torrentiality_controller.rational_input()

    def rational_morphology_input(self):
        """Expose committed full-precision terrain A/Tc to the rational host."""
        if (not is_rational_query(self.query) or self._disposed or self.analysis is None
                or self._delineation_cleared or self._task is not None
                or not self._interpretations_valid or not self._surface_valid
                or self._surface_pending or self._resolution_pending):
            return None
        analysis = self.analysis
        area, time = (analysis.values.get(key) for key in ('area_km2', 'tc_h'))
        resolution = min(analysis.cell_width, analysis.cell_height)
        if not all(isinstance(value, (int, float)) and math.isfinite(value) and value > 0
                   for value in (area, resolution)):
            return None
        # A committed terrain with no valid Tc differs from a pending result:
        # the host must invalidate the preceding flow instead of keeping it.
        if not isinstance(time, (int, float)) or not math.isfinite(time) or time <= 0.25:
            time = None
        from .basin_hydrology import basin_fingerprint
        return basin_fingerprint(analysis), resolution, area, time

    def _offer_rational_input(self, row):
        if (not is_rational_query(self.query) or self._rational_input_handler is None
                or self._disposed or self.analysis is None
                or not self._interpretations_valid or not self._surface_valid
                or self._task is not None or self._surface_pending or self._resolution_pending):
            return
        if not 0 <= row < len(self._table_metrics):
            return
        metric = self._table_metrics[row]
        if metric.key != 'tc_10_85_h':
            return
        analysis = self.analysis
        value = analysis.values.get(metric.key)
        if value is None or not math.isfinite(value) or value <= 0:
            return
        target = 'Área (A)' if metric.key == 'area_km2' else 'Tiempo de concentración'
        choice = QMessageBox.question(
            self, 'Aplicar al Método Racional',
            f'¿Quieres aplicar «{metric.label}» ({format_decimal(value, ".3f")} {metric.unit}) '
            f'al campo «{target}» del Método Racional? Se recalculará el caudal.',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if choice != QMessageBox.Yes or self._disposed:
            return
        if analysis is not self.analysis or self._surface_pending or self._resolution_pending:
            return
        try:
            self._rational_input_handler(metric.key, value)
        except ValueError as error:
            QMessageBox.warning(self, 'Aplicar al Método Racional', str(error))

    def update_rational_query(self, query):
        """Keep the detail window and its active terrain while native Q changes."""
        from .rational_basin import same_rational_reference

        if self._disposed:
            return
        self._sync_project_hidromet()
        pending = self._incoming_rational_query
        if pending is not None and same_rational_reference(pending, query):
            self._incoming_rational_query = query
            return
        native = getattr(self, '_native_query', self.query)
        if same_rational_reference(native, query):
            if pending is not None:
                task, self._task = self._task, None
                self._incoming_rational_query = None
                if task is not None:
                    task.cancel()
                self.progress.hide()
            if native == query:
                return
            self._native_query = query
            flow = dict(flow=query.flow, period=query.period, rational_context=query.rational_context)
            self.query = replace(self.query, **flow)
            controller = self._resolution_controller
            if controller is not None:
                controller.base_query = replace(controller.base_query, **flow)
                for variant in controller.variants.values():
                    variant['query'] = replace(variant['query'], **flow)
            self._quantiles_loading = True
            try:
                self.quantiles_widget.set_query(self.query)
            finally:
                self._quantiles_loading = False
            self.rational_frequency_widget.set_query(self.query)
            if self.analysis is not None and not (self._surface_pending or self._smoothing_error):
                self._show_smoothing_summary()
            return

        # A new closing point replaces the current terrain only after analysis
        # has independently verified the snapshot of the native watershed.
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self._incoming_rational_query = query
        self._set_resolution_status_text('Calculando la nueva cuenca del Método Racional…')
        self.progress.show()
        self._start(query)

    def _start(self, query=None):
        # Yesterday's resolution choices are populated only after a valid
        # initial basin; keep the controls visible while it is being computed.
        if not self.resolution_checkboxes:
            self._resolution_options([
                {'key': key, 'resolution': float(key), 'available': False,
                 'label': 'MDT ' + key + ' m',
                 'status': 'Preparando cuenca de referencia'}
                for key in ('500', '100', '25', '5', '2')
            ])
        try:
            query = self.query if query is None else query
            directions = QgsRasterLayer(str(query.directions_path), 'Direcciones de drenaje', 'gdal')
            if not directions.isValid() or not directions.crs().isValid():
                raise ValueError('Las direcciones de drenaje no tienen un sistema de referencia válido.')
            point = QgsCoordinateTransform(query.crs, directions.crs(), QgsProject.instance()).transform(
                QgsPointXY(query.x, query.y))
            task = AnalysisTask(query, self._completed, (point.x(), point.y()))
            self._task = task
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('No se pudo iniciar el cálculo de la cuenca.')
        except Exception as error:
            self._task = None
            self._failed(str(error))

    def _failed(self, message):
        self.progress.hide()
        if self._incoming_rational_query is not None:
            self._incoming_rational_query = None
            if self.analysis is not None:
                self._set_resolution_status_text('No se pudo actualizar la cuenca del Método Racional. ' + message)
                return
        self._clear_interpretations()
        self.context_mdt.setText('MDT activo: cálculo no disponible')
        for row, metric in enumerate(self._table_metrics):
            self.table.item(row, 1).setText(morphology_table_value(metric.key, None))
        self.status.setText(message)
        self._set_resolution_status_text(message)
        self._row_timer.start(0)

    def _completed(self, task, success):
        if self._disposed or task is not self._task:
            return
        self._task = None
        self.progress.hide()
        if not success:
            self._failed(task.error or 'Cálculo cancelado.')
            if task.trace:
                QgsMessageLog.logMessage(task.trace, 'CAUMAX · Cuenca', Qgis.Warning)
            return
        if self._incoming_rational_query is not None:
            incoming, self._incoming_rational_query = self._incoming_rational_query, None
            self._preserve_working_crops()
            self._cancel_basin_hydrology()
            self._clear_local_delineation()
            if self._resolution_controller is not None:
                self._resolution_controller.dispose()
                self._resolution_controller = None
            self._drainage_state = self._base_drainage_state = self._pending_external_basin = None
            self._active_resolution_key = None
            self._boundary_adopt_existing = True
            self._delineation_cleared = False
            self._surface_valid = True
            self.query = self._native_query = incoming
            self._saved_hidromet = getattr(self._rational_project_origin(), '_hidrocaumax_hidromet', None)
            self._seed_rational_precipitation_queries(incoming)
        self.analysis = task.result
        self._base_geometry_wkb = bytes(self.analysis.geometry_wkb)
        self._display_analysis()
        from .boundary_smoothing import suggested_degree
        original = QgsGeometry()
        original.fromWkb(bytes(self.analysis.geometry_wkb))
        try:
            degree = suggested_degree(original, self.analysis.cell_width, self.analysis.cell_height,
                                      QgsPointXY(self.analysis.outlet_x, self.analysis.outlet_y))
        except ValueError:
            degree = 3.0
        self.smoothing_degree.blockSignals(True)
        self.smoothing_degree.setValue(max(1, round(degree)))
        self.smoothing_degree.blockSignals(False)
        self._update_smoothing()
        self._setup_resolutions()
        if self._pending_external_basin is not None:
            pending, self._pending_external_basin = self._pending_external_basin, None
            self.adopt_refined_basin(*pending)
        # New native basin: no clicks needed. Refined/smoothed transitions
        # compute these statistics as part of their complete SurfaceTask.
        self._auto_hydrology_timer.start(0)

    def _display_analysis(self, quantile_snapshot=None, *, surface_po=None):
        self._stop_flow_animation()
        self._cancel_legacy_area_recovery()
        self._cancel_density_recovery()
        self._cancel_outlet_hypsometry_recovery()
        self._invalidate_po_clip(surface_po)
        self._invalidate_pd_clip()
        self._interpretations_valid = True
        key = f'{min(self.analysis.cell_width, self.analysis.cell_height):g}'
        visible = self._grid_visibility_by_resolution.get(key, self._default_grid_visible(key))
        self.cell_grid_check.blockSignals(True)
        self.cell_grid_check.setChecked(visible)
        self.cell_grid_check.blockSignals(False)
        for widget in (self.table, self.hypsometry_widget, self.quantiles_widget):
            widget.setEnabled(not self._surface_pending)
        self.hypsometry_widget.set_analysis(self.analysis)
        self.hypsometry_widget.bind_qgis_map(
            self.iface if not self._delineation_cleared else None,
            getattr(self.query, 'dem_path', ''), getattr(self.query, 'directions_path', ''))
        self.terrain_raster_panel.set_context(
            None if self._delineation_cleared else self.analysis,
            self.query.dem_path, self.query.directions_path)
        try:
            canvas = self.iface.mapCanvas() if not self._delineation_cleared else None
        except (AttributeError, RuntimeError):
            canvas = None
        self.course_terrain_widget.set_analysis(self.analysis, self.query.dem_path, canvas)
        if is_free_basin_query(self.query):
            means = self.course_terrain_widget.slope_means
            metrics = {key: means.get(key) for key in (MEAN_SLOPE, CENTRAL_SLOPE)}
            self.analysis.values.update(metrics)
            self.analysis.diagnostics.update(metrics)
        self.hypsometry_widget.sync_course_selection()
        self._basin_hydrology_loading = True
        self.basin_hydrology_widget.set_analysis(self.analysis)
        self._basin_hydrology_loading = False
        self._quantiles_loading=True
        self.quantiles_widget.set_query(self.query, snapshot=quantile_snapshot)
        previous_flow = self._free_flow
        self._free_flow = None
        if self.rational_frequency_widget is not None:
            self.rational_frequency_widget.set_query(self.query)
            if surface_po is not None and previous_flow is not None and is_free_basin_query(self.query):
                # Surface refresh can finish just after switching back to a
                # cached grid. Retain the last Qp only for that exact footprint.
                from .free_basin_rational import flow_record
                if previous_flow == flow_record(self.analysis, previous_flow['result']):
                    self.set_free_flow(previous_flow['result'])
        if self._surface_pending:
            self.quantiles_widget.course_profile.clear()
        else:
            self.quantiles_widget.bind_basin(self.analysis, self.iface)
        self._quantiles_loading=False
        self._update_context()
        self.progress.hide()
        self._update_morphometry_values()
        self._sync_density_controls()
        self._reset_morphometry_readings()
        self._recover_outlet_hypsometry()
        self._recover_free_drainage_density()
        self._render_interpretations()
        crs = QgsCoordinateReferenceSystem.fromWkt(self.analysis.crs_wkt)
        summary = (
            f'Malla de drenaje: {format_decimal(self.analysis.cell_width)} × {format_decimal(self.analysis.cell_height)} m. '
            f"Centro de celda de cierre: X={format_decimal(self.analysis.outlet_x, '.3f')}; Y={format_decimal(self.analysis.outlet_y, '.3f')} "
            f'({crs.authid() or crs.description()}).'
        )
        if self.analysis.notes:
            summary += '\n' + '\n'.join(self.analysis.notes)
        if self.analysis.diagnostics.get('analysis_surface'):
            summary += '\nCálculos actualizados sobre la divisoria suavizada activa.'
        else:
            summary += '\nCálculos sobre la divisoria original de celdas.'
        self.status.setText(summary)
        self.report_button.setEnabled(True)
        self.save_project_button.setEnabled(True)
        self.original_check.setEnabled(True)
        self.smooth_check.setEnabled(True)
        self.smoothing_degree.setEnabled(self.smooth_check.isChecked())
        if not self._delineation_cleared:
            free_basin = is_free_basin_query(self.query)
            if not free_basin:
                if self._terrain_layers is None:
                    from .terrain_layers import TerrainLayers
                    self._terrain_layers = TerrainLayers(self.iface, retain_variants=True)
                try:
                    self._terrain_layers.update(self.analysis, self.query)
                    if self._terrain_layers.note:
                        self.status.setText(self.status.text() + '\n' + self._terrain_layers.note)
                except Exception as error:
                    self.status.setText(self.status.text() + '\nNo se ha podido representar el relieve: ' + str(error))
            # A published ESRI-D8 result replaces the course group in the
            # native workflows. Free-basin archives can hold private D8 data.
            if free_basin or self._drainage_state is None:
                if self._course_layers is None:
                    from .course_layers import CourseLayers
                    self._course_layers = CourseLayers(self.iface)
                self._course_layers.update(self.analysis, self.query)
                if free_basin:
                    from .free_basin_cleanup import tag_layer
                    for layer in self._course_layers.layers.values():
                        tag_layer(layer, self.query)
                if self._course_layers.note:
                    self.status.setText(self.status.text() + '\n' + self._course_layers.note)
        self._display_drainage_layers()
        self._refresh_basin_hydrology_controls()

    def _setup_resolutions(self, resolution_state=None):
        self._po_mdt_pending = None
        self._close_outlet_selection()
        self._mdt2_request = None
        from .resolution_controller import ResolutionController, base_variant_key
        if self._resolution_controller is not None:
            self._resolution_controller.dispose()
        if resolution_state:
            variants = resolution_state['variants']
            base_key = base_variant_key(variants, resolution_state['active_key'])
            base = variants[base_key]
            base_analysis, base_query = base['analysis'], base['query']
        else:
            base_analysis, base_query = self.analysis, self.query
        controller = ResolutionController(base_analysis, base_query,
            self._resolution_options, self._resolution_result, self._resolution_status,
            self._resolution_error, parent=self)
        self._resolution_controller = controller
        self._outlet_manual_token = self._outlet_dismissed_token = None
        self._active_resolution_key = resolution_state['active_key'] if resolution_state else controller.active_key
        self.resolution_refresh_button.setEnabled(True)
        if resolution_state:
            self._resolution_loading = True
            try:
                controller.restore(resolution_state)
            finally:
                self._resolution_loading = False
        else:
            self._resolution_options(controller.options)
            self._cache_variant_state()
            self._resolution_discovering = True
            self._refresh_mdt2_choice()
            self.save_project_button.setEnabled(False)
            controller.discover()

    def _hypsometry_mode_changed(self, *args):
        if self._smoothing_loading or self._disposed:
            return
        self._map_data = {}
        self._restored = False
        self._cache_variant_state()

    def _quantiles_changed(self,*args):
        if self._quantiles_loading or self._smoothing_loading or self._disposed:return
        state = self.quantiles_widget.snapshot()
        if state is None:
            return
        self.quantiles_widget.course_profile.set_period(state['input_period'], state['extrapolate'])
        self._render_interpretations()
        self._refresh_snczi_storm_inputs()
        self._cache_variant_state()

    def set_free_flow(self, result):
        """Display a returned IC-5.2 calculation without changing the outlet query."""
        from .free_basin_rational import flow_record
        snapshot = flow_record(self.analysis, result)
        if snapshot != self._free_flow:
            accepted = snapshot['result']
            view = replace(self.query, period=accepted['period'], flow=accepted['flow'],
                           rational_context={'flow_result': accepted})
            self.rational_frequency_widget.set_query(view)
            self._free_flow = snapshot

    def _show_form_rainfall(self, form):
        if is_free_basin_query(self.query):
            return  # The rational snapshot must not rewrite this basin's rainfall table.
        # A fitted station quantile is an alternative to the CEDEX series.
        # Copying it into the table as an edit would destroy the reference.
        state = self._saved_hidromet
        if state and (state['choice'] != 'cedex' or state['manual'] is not None):
            return
        self.basin_hydrology_widget.show_form_rainfall(form)

    def _sync_frequency_rainfall(self):
        # Also refresh when a saved study is restored with recalculation paused.
        self.rational_frequency_widget.set_hydrology(self.basin_hydrology_widget.snapshot())

    def _basin_hydrology_changed(self, *args):
        if self._basin_hydrology_loading or self._smoothing_loading or self._disposed:
            return
        self._render_interpretations()
        self._refresh_snczi_storm_inputs()
        self._cache_variant_state()

    def _basin_hydrology_busy(self, *, include_editor=True):
        # R is a separate rainfall-erosivity result. Downloading its source or
        # calculating its mean must not block K, P0/Pd or the rational workflow.
        # Its crop/editor still owns the map during a mutation, like the other
        # crop tools. A changed basin cancels/discards the independent R task.
        erosivity_editing = any(item is not None for item in (
            self._erosivity_controller._crop_task,
            self._erosivity_controller._edit_task,
            self._erosivity_controller._editor))
        return bool(self._surface_pending or (include_editor and self._clip_editor is not None)
                    or self._clip_edit_task is not None or
                    self._torrentiality_controller.busy or
                    erosivity_editing or
                    (self._basin_hydrology_controller and self._basin_hydrology_controller.busy))

    def _resume_pending_po_reference(self):
        """Resume a cancelled P₀ request when no SurfaceTask will replace it."""
        if (self._resolution_loading or self._surface_pending or not self._surface_valid
                or self._delineation_cleared or self.analysis is None):
            return
        widget = self.basin_hydrology_widget
        source = widget.selected_po_source()
        if source not in ('miteco500', 'adr100', 'external'):
            return
        state = widget.snapshot()
        # A completed record without coverage is a result, not a pending request.
        if state and state.get(self._po_result_key(self._po_kind(source))) is None:
            self._auto_hydrology_timer.start(0)

    def _calculate_auto_basin_hydrology(self):
        """Calculate only the explicitly applied reference and independent Pd."""
        if (self._disposed or self.analysis is None or self._surface_pending
                or self._resolution_pending or not self._surface_valid):
            return
        if self._basin_hydrology_controller and self._basin_hydrology_controller.busy:
            return
        if (self._drainage_timer.isActive() or (self._drainage_controller and self._drainage_controller.busy)
                or self._po_clip_task is not None or self._po500_clip_task is not None
                or self._po_internal_clip_task is not None):
            self._auto_hydrology_timer.start(250)
            return
        widget=self.basin_hydrology_widget
        state=widget.snapshot() or {}
        source=widget.selected_po_source()
        if source=='miteco500' and state.get('po_miteco_result') is None:
            self._calculate_basin_hydrology('po500')
        elif source in ('adr100','external') and state.get('p0_result') is None:
            self._calculate_basin_hydrology('p0')
        elif len(state.get('rainfall_results') or {})!=6:
            self._calculate_basin_hydrology('rainfall')

    def _calculate_basin_hydrology(self, kind):
        if (self._disposed or self.analysis is None or self._saving_project
                or self._resolution_pending or self._surface_pending or not self._surface_valid
                or self._clip_editor is not None or self._clip_edit_task is not None
                or self._erosivity_controller._editor is not None
                or self._po_clip_task is not None or self._po500_clip_task is not None
                or self._po_internal_clip_task is not None):
            return
        if self._drainage_timer.isActive() or (self._drainage_controller and self._drainage_controller.busy):
            self.basin_hydrology_widget.set_busy(False, 'Espera a que termine la actualización de la cuenca y su red.')
            return
        try:
            from .basin_hydrology import source_paths
            if self._basin_hydrology_controller is None:
                from .basin_hydrology_controller import BasinHydrologyController
                self._basin_hydrology_controller = BasinHydrologyController(
                    self._basin_hydrology_ready, self._basin_hydrology_status,
                    self._basin_hydrology_failed, self)
            # CAUMAX's configured source paths are resolved on the GUI thread.
            sources=source_paths(self.query)
            if kind=='p0':
                widget = self.basin_hydrology_widget
                path = (widget.external_po_path if widget.selected_po_source() == 'external'
                        else sources.get('po_sources', {}).get('adr100', ''))
                sources = dict(sources, p0=path)
            self._basin_hydrology_controller.calculate(kind, self.analysis, sources)
            self._refresh_basin_hydrology_controls()
        except Exception as error:
            self._basin_hydrology_failed(str(error))

    def _suspend_morphometry(self, on):
        self.terrain_raster_panel.suspend(on)
        if self._density_manual is not None:
            density_ready = not on and not self._saving_project and not self._delineation_cleared
            self._density_manual.setEnabled(density_ready)
            self._density_threshold.setEnabled(density_ready and self._density_manual.isChecked())
        for panel in self._morphometry_interpretations:
            panel.suspend(on)

    def _refresh_basin_hydrology_controls(self):
        self._refresh_cancel_delineation()
        busy = self._basin_hydrology_busy()
        drainage_busy = bool(self._drainage_timer.isActive()
            or (self._drainage_controller and self._drainage_controller.busy))
        available = self.analysis is not None and not self._resolution_pending and self._surface_valid
        self._suspend_morphometry(self._surface_pending or not available)
        recovering_legacy_areas = self._legacy_area_task is not None
        editing = (self._clip_editor is not None
                   or self._torrentiality_controller._editor is not None
                   or self._erosivity_controller._editor is not None)
        self.course_terrain_widget.setEnabled(not editing)
        self.basin_hydrology_widget.cancel_button.setText('Cancelar edición' if editing else 'Cancelar cálculo')
        self.basin_hydrology_widget.set_busy(busy, 'Edición del recorte en curso.' if editing else '')
        if not busy:
            self.basin_hydrology_widget.setEnabled(available and not self._saving_project and not drainage_busy)
        else:
            self.basin_hydrology_widget.setEnabled(True)
        self.report_button.setEnabled(available and not busy and not drainage_busy
            and not self._saving_project and not recovering_legacy_areas)
        self.save_project_button.setEnabled(available and not busy and not drainage_busy
            and not self._saving_project and not self._resolution_discovering
            and not recovering_legacy_areas)
        self.resolution_refresh_button.setEnabled(not busy and not self._saving_project and not self._resolution_pending)
        self._set_export_enabled(available and self._smoothing_ready and not busy and not self._saving_project)
        self._refresh_drainage_controls()
        self._refresh_outlet_button()
        self._torrentiality_controller.refresh()
        self._erosivity_controller.refresh()
        self.basin_hydrology_widget.cancel_button.setVisible(
            busy or self._erosivity_controller.busy)
        if self._storm_native_bound and self._torrentiality_controller.storm_pending:
            self._block_storm_inputs('Esperando al factor de torrencialidad de la cuenca activa.')
        self._refresh_snczi_storm_inputs()
        self._po_auto_preview.schedule()

    def _cancel_legacy_area_recovery(self):
        """Cancel out-of-date D8 area reconstruction when the basin changes."""
        self._legacy_area_generation += 1
        task, self._legacy_area_task = self._legacy_area_task, None
        if task is not None:
            task.cancel()

    def _start_legacy_area_recovery(self):
        """Recover real D8 upstream areas from original rasters when needed.

        For historic consultations without these data, only official original
        D8 and MDT files are accepted. Missing files leave saved Qci intact.
        """
        from .course_flow_profile import main_course_areas
        from .legacy_course_areas import LegacyD8AreaTask
        if (self._disposed or self.analysis is None or self._surface_pending
                or self._resolution_pending or is_rational_query(self.query)
                or not self.analysis.main_course_wkb or main_course_areas(self.analysis)):
            return
        if self._legacy_area_task is not None:
            return
        direction = str(getattr(self.query, 'directions_path', '') or '').split('|', 1)[0]
        dem = str(getattr(self.query, 'dem_path', '') or '').split('|', 1)[0]
        if not Path(direction).is_file() or not Path(dem).is_file():
            profile = self.quantiles_widget.course_profile
            profile._area_note = ('La aportación específica requiere las capas '
                                  'D8 y MDT originales para esta consulta antigua.')
            if profile._rows:
                profile._update_coverage()
            return
        task = LegacyD8AreaTask(
            self._legacy_area_generation, self.analysis, direction, dem,
            self._legacy_area_finished)
        self._legacy_area_task = task
        self._refresh_basin_hydrology_controls()
        QgsApplication.taskManager().addTask(task)

    def _legacy_area_finished(self, task, success):
        """Publish only areas matching the unchanged active native D8 course."""
        if (self._disposed or task is not self._legacy_area_task
                or task.generation != self._legacy_area_generation
                or task.analysis is not self.analysis):
            return
        self._legacy_area_task = None
        profile = self.quantiles_widget.course_profile
        if not success:
            profile._area_note = (
                'Aportación específica no calculada: ' +
                (task.error or 'recálculo D8 cancelado.'))
            if profile._rows:
                profile._update_coverage()
            self._refresh_basin_hydrology_controls()
            return
        from .course_flow_profile import course_centres, main_course_areas
        from types import SimpleNamespace
        # The worker has verified every native D8 centre. Preserve all old
        # morphometry, Qci rasters/samples and saved statistics byte-for-byte.
        diagnostics = dict(self.analysis.diagnostics)
        diagnostics['main_course_areas_b64'] = task.result
        proposed = SimpleNamespace(diagnostics=diagnostics)
        if len(main_course_areas(proposed)) != len(
                course_centres(self.analysis.main_course_wkb, self.analysis.crs_wkt)):
            profile._area_note = 'Las áreas D8 recuperadas no coinciden con el curso.'
            if profile._rows:
                profile._update_coverage()
            self._refresh_basin_hydrology_controls()
            return
        # A concurrent terrain profile or crop edit still belongs to this
        # basin. Preserve its identity while adding the validated D8 areas.
        self.analysis.diagnostics['main_course_areas_b64'] = task.result
        profile.set_upstream_areas(
            self.analysis, note='Áreas D8 originales recuperadas de la consulta antigua.')
        if self._resolution_controller is not None:
            key = self._active_resolution_key
            if key in self._resolution_controller.variants:
                self._resolution_controller.variants[key]['analysis'] = self.analysis
        self._cache_variant_state()
        self._refresh_basin_hydrology_controls()

    def _invalidate_po_clip(self, surface_po=None):
        """Keep a restored preview bound to its button after an unchanged surface refresh."""
        from .basin_hydrology import basin_fingerprint
        fingerprint = basin_fingerprint(self.analysis) if surface_po is not None else None
        self._internal_po_highlight.clear()
        for kind in ('po', 'po500', 'po_internal'):
            self._cancel_clip_edit(kind)
            prefix = '_' + kind
            generation = prefix + '_clip_generation'
            setattr(self, generation, getattr(self, generation) + 1)
            task = getattr(self, prefix + '_clip_task')
            if task is not None:
                task.cancel()
                setattr(self, prefix + '_clip_task', None)
            layer = self._active_clip_layer(kind) if surface_po is not None else None
            if layer is not None:
                record = surface_po.get(kind) or {}
                source = str(record.get('source_path') or '').split('|', 1)[0]
                view_mdt = self._po_reference_view_mdt(kind)
                if (source and source == getattr(self, prefix + '_clip_source')
                        and fingerprint == getattr(self, prefix + '_clip_fingerprint')
                        and (view_mdt is None or
                             layer.customProperty('HidroCAUMAX/po_view_mdt_metres') == view_mdt)):
                    self._restore_crop_actions(kind, None)
                    continue
                self._detach_po_views((kind,))
            for suffix in ('_clip_task', '_clip_path', '_visible_path', '_clip_fingerprint', '_clip_source'):
                setattr(self, prefix + suffix, None)
            if hasattr(self, 'basin_hydrology_widget'):
                self._restore_crop_actions(kind, None)
                self.basin_hydrology_widget.set_clip_buffer_available(kind, False)

    def _clip_uses_improved_mdt(self):
        return max(self.analysis.cell_width, self.analysis.cell_height) < 500 - 1e-6

    def _clip_buffer_metres(self, kind=None):
        from .po_clip import reference_crop_buffer

        return reference_crop_buffer(self.analysis.cell_width, self.analysis.cell_height,
                                     fine=kind in ('po', 'po500'))

    @staticmethod
    def _po_kind(source):
        return {'miteco500': 'po500', 'internal': 'po_internal', 'siose': 'po_siose', 'adr100': 'po', 'external': 'po'}[source]

    @staticmethod
    def _po_result_key(kind):
        return {'po': 'p0_result', 'po500': 'po_miteco_result', 'po_internal': 'po_internal_result', 'po_siose': 'po_siose_result'}[kind]

    def _po_source_changed(self, source):
        if source == 'external':
            from .po_style import RAMP_DEFAULTS
            self._clip_styles['po'] = {'key': RAMP_DEFAULTS['po'], 'fixed_range': None}
            self.basin_hydrology_widget.set_clip_scale('po', None)
            self._po_auto_preview.enter()
            self._po_auto_preview.force()
        if self._po_mdt_pending and source != self._po_mdt_pending[0]:
            self._po_mdt_pending = None
        self._map_data = {}
        self._restored = False
        controller=self._basin_hydrology_controller
        task=getattr(controller,'_task',None)
        if task is not None and task.kind in ('p0','po500','po_sources','both'):
            if (task.kind,source) not in (('p0','adr100'),('po500','miteco500')):
                controller.cancel()
                self._refresh_basin_hydrology_controls()
        if source != 'internal':
            self._internal_po_controller.timer.stop()
            self._internal_po_controller._cancel()
        else:
            self._internal_po_controller.schedule()
        self._auto_hydrology_timer.start(0)

    def _po_source_retired(self, source, payload):
        # Invalidate the old calculation immediately, but retain its map until
        # a replacement has actually been published. An explicit deselection
        # with no successor still removes the previous preview.
        kind=self._po_kind(source)
        project=QgsProject.instance()
        old=payload.get('record') or {}
        info=payload.get('info') or {}
        switching = self.basin_hydrology_widget.selected_po_source() != 'none'
        paths=[info.get('clip')]
        if kind in ('po_internal','po_siose') and old.get('source_path'):
            base=Path(old['source_path'])
            paths.extend((base,base.with_suffix('.classes.tif')))
        if kind=='po_siose':
            controls=self.basin_hydrology_widget.siose_controls
            controls.cancel_auto()
            controls.auto_key=None
            controls.auto_status=''
            layer=controls.layer('po')
            if layer:
                from .po_clip import clip_layer_path
                paths.append(clip_layer_path(layer))
            if switching:
                if controls.preview_task:
                    controls.preview_task.cancel()
                    controls.preview_task=None
                controls.remove_coverage_map()
            else:
                controls.detach_preview()
        else:
            if kind=='po_internal':
                self._internal_po_controller.timer.stop()
                self._internal_po_controller._cancel()
                self._internal_po_controller._failed=None
            self._cancel_po_preview_task(kind)
            paths.extend((getattr(self,'_'+kind+'_visible_path',None),getattr(self,'_'+kind+'_clip_path',None)))
            if not switching:
                self._detach_po_views((kind,))
        for value in paths:
            if value and Path(value).absolute() in self._retirable_crops:
                self._po_work_files.add(Path(value).absolute())
        self._cache_variant_state()
        if not switching:
            # A different source may still own the map while this one was
            # pending. Release its provider before checking files on disk.
            self._prune_po_previews(None)

    def _po_mdt_clicked(self, source, target, checked):
        if (not checked or self._disposed or self._saving_project
                or self.basin_hydrology_widget.selected_po_source() != source):
            return
        self._po_auto_preview.initial_pending = False
        if is_free_basin_query(self.query):
            return  # The user selected this grid explicitly, independently of P₀.
        self._po_mdt_pending = (source, target)
        self._try_po_mdt_default()

    def _try_po_mdt_default(self):
        if not self._po_mdt_pending:
            return
        source, target = self._po_mdt_pending
        if (self._disposed or self._saving_project or self.analysis is None
                or self.basin_hydrology_widget.selected_po_source() != source):
            self._po_mdt_pending = None
            return
        if self._resolution_controller is None or self._resolution_discovering:
            return
        self._po_mdt_pending = None
        if self._active_resolution_key == target and not self._resolution_pending:
            self._po_auto_preview.schedule()
            return
        choice = self.resolution_checkboxes.get(target)
        if choice is None or not choice.isEnabled():
            self.iface.messageBar().pushMessage(
                'HidroCAUMAX', f'No se dispone de MDT{target} para esta cuenca. Se conserva el MDT activo.',
                level=Qgis.Warning, duration=7)
            self._po_auto_preview.schedule()
            return
        choice.setChecked(True)
        self._po_comparison_target = (source, target)
        self._select_resolution(target)

    def _po_action(self, source, action):
        # Ignore a queued button signal from a source which is no longer active.
        if source != self.basin_hydrology_widget.selected_po_source():
            return
        kind = self._po_kind(source)
        if action == 'clip':
            if self._po_auto_preview.started:
                self._po_auto_preview.force()
            else:
                self._toggle_official_crop(kind)
        elif action == 'export':
            self._export_po_clip(kind)
        elif action == 'edit':
            self._edit_clipped_raster(kind)

    def _toggle_official_crop(self, kind, period=None):
        """Only a second press for this product and return period removes the preview."""
        from .po_clip import PO_KINDS, clip_layer_path, removable_clip

        if not self._can_start_official_crop(kind):
            return
        layer = self._active_clip_layer(kind)
        if layer is not None and (kind != 'pd' or
                                  layer.customProperty('HidroCAUMAX/return_period') == period):
            project = QgsProject.instance()
            path = clip_layer_path(layer)
            warning = removable_clip(layer)
            if warning:
                self.iface.messageBar().pushMessage('HidroCAUMAX', warning, level=Qgis.Warning, duration=6)
                return
            if kind in PO_KINDS and self._internal_po_highlight._kind == kind:
                self._internal_po_highlight.clear()
            project.removeMapLayer(layer.id())
            for suffix in ('_clip_path', '_visible_path', '_clip_fingerprint', '_clip_source'):
                setattr(self, '_' + kind + suffix, None)
            if kind == 'pd':
                self._pd_clip_period = None
            self.basin_hydrology_widget.set_clip_buffer_available(kind, False)
            self._restore_crop_actions(kind, period)
            self._map_data = {}
            self._restored = False
            self._cache_variant_state()
            self._retire_working_crop(path, project)
            message = 'Recorte retirado de QGIS.'
            if not path.exists():
                message = 'Recorte eliminado de QGIS y del disco.'
            elif self._crop_record(kind, period).get('edited_clip_path'):
                message += ' Se conserva la edición utilizada en el cálculo.'
            else:
                message += ' Se conserva el archivo protegido o en uso.'
            self.iface.messageBar().pushMessage('HidroCAUMAX', message, level=Qgis.Info, duration=5)
            return

        # A committed edit is part of the calculation. Validate and redisplay
        # its own TIFF instead of silently substituting the original raster.
        record = self._crop_record(kind, period)
        if record.get('edited_clip_path') and Path(record['edited_clip_path']).is_file():
            try:
                previous = getattr(self, '_' + kind + '_clip_path')
                self._show_edited_crop(kind, record, period)
                self._cache_variant_state()
                if previous != getattr(self, '_' + kind + '_visible_path'):
                    self._retire_working_crop(previous, QgsProject.instance())
            except (OSError, ValueError, RuntimeError) as error:
                QMessageBox.warning(self, 'Recorte de capa', str(error))
            return
        if kind == 'pd':
            self._clip_pd_to_basin(period)
        else:
            self._clip_po_to_basin(kind)

    def _clip_po_to_basin(self, kind='po'):
        """Crop the raster identified by this card, independent of the selected P₀."""
        from .basin_hydrology import source_paths

        if not self._can_start_official_crop(kind):
            return
        if kind == 'po_internal' or (kind == 'po' and self.basin_hydrology_widget.selected_po_source() == 'external'):
            self._start_official_crop(kind, source=self._crop_record(kind).get('source_path'))
            return
        source_id = 'miteco500' if kind == 'po500' else 'adr100'
        source = (source_paths(self.query).get('po_sources') or {}).get(source_id)
        self._start_official_crop(kind, source=source)

    def _can_start_official_crop(self, kind):
        prefix = '_' + kind
        return (not self._disposed and self.analysis is not None
                and not self._resolution_pending and not self._saving_project
                and not self._basin_hydrology_busy() and self._surface_valid
                and (kind != 'po_internal' or not self._internal_po_controller.busy)
                and getattr(self, prefix + '_clip_task') is None)

    def _start_official_crop(self, kind, period=None, *, source=None, preview_only=False,
                             automatic=False, buffer_override=None, request_key=None):
        from .basin_hydrology import basin_fingerprint
        from .po_clip import PoClipTask, po_filename_for_grid
        from uuid import uuid4

        prefix = '_' + kind
        is_po = kind in ('po', 'po500', 'po_internal')
        if not self._can_start_official_crop(kind):
            return
        title = 'Recortar capa Po' if is_po else 'Recorte capa Pd-T CEDEX'
        record = self._crop_record(kind, period)
        if kind == 'pd':
            source = str(record.get('source_path') or '').split('|', 1)[0]
        if ((kind == 'pd' and record.get('status') not in ('ok', 'partial'))
                or not source or not Path(source).is_file()):
            missing = ('El ráster P₀ de esta alternativa no está disponible en disco.' if is_po
                       else f'No se encuentra una capa CEDEX válida para T={period} años.')
            QMessageBox.warning(self, title, missing)
            return
        try:
            folder = results_directory('PoRecortes' if is_po else 'PdRecortes', create=True)
            folder.mkdir(parents=True, exist_ok=True)
            name = 'Po_Cuenca_' if is_po else f'Pd_T{period}_Cuenca_'
            filename = name + uuid4().hex + '.tif'
            destination = folder / (po_filename_for_grid(filename, source) if is_po else filename)
            generation = getattr(self, prefix + '_clip_generation') + 1
            previous = getattr(self, prefix + '_visible_path')
            task = PoClipTask(
                generation, source, self.analysis.geometry_wkb, self.analysis.crs_wkt,
                destination, self._official_crop_finished, kind=kind,
                buffer_metres=(buffer_override if buffer_override is not None else
                               self._internal_po_controller.metres if kind == 'po_internal'
                               else self._clip_buffer_metres(kind)),
                buffer_all_touched=kind in ('po', 'po500', 'po_internal') or self._clip_uses_improved_mdt(),
                restore_official_for=(self.analysis if not preview_only and kind != 'po_internal' and
                                      (is_po or previous or record.get('edited_clip_path')) else None),
                verify_po_clip_for=self.analysis if automatic and is_po else None)
            task.auto_request = request_key if automatic else None
            task.selected_period = period
            task.basin_fingerprint = basin_fingerprint(self.analysis)
            setattr(self, prefix + '_clip_generation', generation)
            setattr(self, prefix + '_clip_task', task)
            if is_po:
                self.basin_hydrology_widget.set_po_clipping(True, kind=kind)
            else:
                self.basin_hydrology_widget.set_pd_clipping(True)
            if QgsApplication.taskManager().addTask(task) == 0:
                raise RuntimeError('QGIS no pudo iniciar el recorte.')
        except (OSError, ValueError, RuntimeError) as error:
            setattr(self, prefix + '_clip_task', None)
            self._restore_crop_actions(kind, period)
            if automatic:
                self._po_auto_preview.fail(request_key,error)
            else:
                QMessageBox.warning(self, title, str(error))

    def _restore_crop_actions(self, kind, period):
        widget = self.basin_hydrology_widget
        if kind in ('po', 'po500', 'po_internal'):
            widget.set_po_clipping(False, kind=kind)
            widget.set_clip_export_available(getattr(self, '_' + kind + '_clip_path') is not None, kind=kind)
        else:
            widget.set_pd_clipping(False)
            widget.set_pd_clip_export_available(
                self._pd_clip_path is not None and self._pd_clip_period == period, period)

    def _official_crop_finished(self, task, success):
        """Prepare new raster and statistics before retiring the previous layer."""
        from .basin_hydrology import basin_fingerprint
        from .basin_hydrology_widget import _normalise
        from .po_clip import (BUFFER_BAND_PROPERTY, BUFFER_METRES_PROPERTY, discard_crop_output,
                              publish_clipped_raster, retain_latest_clip)

        kind, period = task.kind, task.selected_period
        prefix = '_' + kind
        if self._disposed or task is not getattr(self, prefix + '_clip_task'):
            if not getattr(task, 'preserve_generated_files', False):
                discard_crop_output(task.result)
            return
        setattr(self, prefix + '_clip_task', None)
        self._restore_crop_actions(kind, period)
        current = self._crop_record(kind, period)
        request = getattr(task, 'auto_request', None)
        auto = self._po_auto_preview
        if request is not None and not auto.is_current(request):
            discard_crop_output(task.result)
            auto.schedule()
            return
        if (task.generation != getattr(self, prefix + '_clip_generation')
                or self.analysis is None or not self._surface_valid or self._resolution_pending
                or basin_fingerprint(self.analysis) != task.basin_fingerprint
                or (kind == 'pd'
                    and (str(current.get('source_path') or '').split('|', 1)[0] != task.source
                         or period != self.basin_hydrology_widget.selected_pd_period()))):
            discard_crop_output(task.result)
            return
        label = {'po': ('P₀ externo' if self.basin_hydrology_widget.selected_po_source() == 'external' else 'P₀ AdrLBallesteros'), 'po500': 'P₀ MITECO', 'po_internal': 'P₀ interno'}.get(kind, f'Pd-T CEDEX T={period} años')
        if not success:
            discard_crop_output(task.result)
            if request is not None:
                auto.fail(request, task.error or 'No se pudo completar el recorte.')
            else:
                QMessageBox.warning(self, f'Recorte de {label}', task.error or 'No se pudo completar el recorte.')
            return

        project = QgsProject.instance()
        old_visible = getattr(self, prefix + '_visible_path')
        if kind == 'pd' and self._pd_clip_period != period:
            # Switching T is a request for another product, not a second click.
            old_visible = None
        layer = None
        try:
            stats = task.official_stats
            if stats is not None:
                snapshot = self.basin_hydrology_widget.snapshot()
                if kind in ('po', 'po500', 'po_internal'):
                    snapshot[self._po_result_key(kind)] = stats
                else:
                    snapshot['rainfall_results'][str(period)] = stats
                _normalise(snapshot)
            # References initially show the actual basin footprint, not its fringe.
            visible = (self.basin_hydrology_widget.buffer_visible(kind) if request is not None
                       else kind not in ('po', 'po500') and self._clip_uses_improved_mdt())
            layer = publish_clipped_raster(
                task.result, kind, period, project=project, replace_previous=False,
                view_geometry=(self.analysis.geometry_wkb, self.analysis.crs_wkt),
                show_buffer=visible,
                view_mdt_metres=self._po_reference_view_mdt(kind))
            self._apply_clip_style(layer, kind)
        except (OSError, ValueError, RuntimeError) as error:
            discard_crop_output(task.result, layer, project)
            if request is not None:
                auto.fail(request, error)
            else:
                QMessageBox.warning(self, f'Recorte de {label}', str(error))
            return

        setattr(self, prefix + '_clip_path', Path(task.result))
        setattr(self, prefix + '_visible_path', Path(task.result))
        setattr(self, prefix + '_clip_fingerprint', task.basin_fingerprint)
        setattr(self, prefix + '_clip_source', task.source)
        if kind == 'pd':
            self._pd_clip_period = period
        if stats is not None:
            self._apply_official_crop_stats(kind, stats, period)
        self.basin_hydrology_widget.set_clip_buffer_available(
            kind, layer.customProperty(BUFFER_BAND_PROPERTY, 0), visible=visible,
            metres=(layer.customProperty(BUFFER_METRES_PROPERTY, 0) or
                    (self._clip_buffer_metres(kind) if kind in ('po','po500') else 0)))
        self._restore_crop_actions(kind, period)
        self._cache_variant_state()
        self._track_working_crop(task.path, layer, project)
        retain_latest_clip(project, kind, layer.id())
        self._forget_crop_preview(old_visible)
        self._retire_working_crop(old_visible, project)
        if request is not None:
            self._prune_po_previews(kind)
            node = project.layerTreeRoot().findLayer(layer.id())
            if node is not None:
                node.setItemVisibilityChecked(True)
        description = f'Recorte de {label} desde el ráster original visible en QGIS.'
        if kind in ('po', 'po500'):
            effective = layer.customProperty('HidroCAUMAX/po_mask_cell_metres')
            if effective is not None:
                description += f' Máscara visual: {float(effective):g} m; P₀ en malla nativa.'
        self.iface.messageBar().pushMessage(
            'HidroCAUMAX', description,
            level=Qgis.Info, duration=8)

    def _track_working_crop(self, path, layer, project):
        from .po_clip import tracked_crop_files
        key = Path(path).absolute()
        # Edits are user data. Only their display masks may be discarded.
        is_po = layer is not None and layer.customProperty('HidroCAUMAX/hydrology_clipped') in (
            'po', 'po500', 'po_internal', 'po_siose')
        edited = (key.name.startswith(('Po_Editado_', 'P0_SIOSE_edit_')) or
                  (is_po and bool(layer.customProperty('HidroCAUMAX/hydrology_edited', False))))
        files = tracked_crop_files(key, layer, project, views_only=edited)
        if files:
            self._retirable_crops.setdefault(key, {}).update(files)
            if is_po or (key.parent == results_directory('PoRecortes').absolute() and
                          key.name.startswith(('Po_Interno_', 'Po_SIOSE_AR_', 'Po_SIOSE_vista_', 'Po_Cuenca_'))):
                self._po_work_files.add(key)

    def _retire_superseded_po(self, project, current):
        """Review only P₀ datasets registered by this dialog, never enumerate the disk."""
        retained = set()
        if current is not None:
            from .po_clip import clip_layer_path
            retained.add(clip_layer_path(current).absolute())
            kind = current.customProperty('HidroCAUMAX/hydrology_clipped')
            state = self.basin_hydrology_widget.snapshot() or {}
            record = state.get(self._po_result_key(kind)) or {}
            if record.get('source_path'):
                source = Path(record['source_path']).absolute()
                retained.update((source, source.with_suffix('.classes.tif')))
            if record.get('edited_clip_path'):
                retained.add(Path(record['edited_clip_path']).absolute())
        for path in self._po_work_files - retained:
            self._forget_crop_preview(path)
            self._retire_working_crop(path, project)
        self._po_work_files.intersection_update(self._retirable_crops)

    def _preserve_working_crops(self, *args):
        from .generated_cleanup import preserve_group_files
        preserve_group_files(QgsProject.instance())
        self._internal_po_highlight.clear()
        # A QGIS or analysis-project save can reference a working TIFF or VRT.
        # The current dialog will no longer retire its earlier crops on repeat.
        self._retirable_crops.clear()
        self._po_work_files.clear()

    def _retire_working_crop(self, path, project, *, views_only=False):
        from .po_clip import retire_crop_files
        if path is None:
            return
        key = Path(path).absolute()
        files = self._retirable_crops.get(key)
        if not files:
            return
        if views_only:
            from .generated_cleanup import _family
            keep = {str(item.resolve()) for item in _family(key)}
            retire_crop_files({name: info for name, info in files.items() if name not in keep}, project)
            return
        controller = self._resolution_controller
        states = [self.get_smoothing_state()]
        if controller is not None:
            states.extend(variant.get('smoothing_state') or {} for variant in controller.variants.values())
        for state in states:
            factors = [state.get(name) or {} for name in ('torrentiality', 'erosivity')]
            clips = [*(state.get('hydrology_clips') or {}).values(), *(factor.get('clip') for factor in factors)]
            hydrology = state.get('basin_hydrology') or {}
            records = [hydrology.get('p0_result'), hydrology.get('po_miteco_result'), hydrology.get('po_internal_result'),hydrology.get('po_siose_result'),
                       *(hydrology.get('rainfall_results') or {}).values(),
                       *(factor.get('result') for factor in factors)]
            if any(record and record.get('path') and Path(record['path']).absolute() == key for record in clips):
                return
            if any(record and record.get('source_path') and
                   (Path(str(record['source_path']).split('|',1)[0]).absolute() == key or
                    Path(str(record['source_path']).split('|',1)[0]).absolute().with_suffix('.classes.tif') == key)
                   for record in records):
                return
            if any(record and record.get('edited_clip_path') and
                   Path(record['edited_clip_path']).absolute() == key for record in records):
                # The saved pixels still support a result, but the generated
                # VRT and mask are disposable as soon as the layer is gone.
                self._retire_working_crop(path, project, views_only=True)
                return
        self._retirable_crops.pop(key, None)
        retire_crop_files(files, project)

    def _cancel_po_preview_task(self, kind):
        prefix = '_' + kind
        task = getattr(self, prefix + '_clip_task')
        if task is not None:
            task.cancel()
            setattr(self, prefix + '_clip_task', None)
            setattr(self, prefix + '_clip_generation', getattr(self, prefix + '_clip_generation') + 1)
            self._restore_crop_actions(kind, None)

    def _forget_crop_preview(self, path):
        if path is None or self._resolution_controller is None:
            return
        key = Path(path).absolute()
        for variant in self._resolution_controller.variants.values():
            state = variant.get('smoothing_state') or {}
            clips = state.get('hydrology_clips') or {}
            for kind in ('po', 'po500', 'po_internal'):
                entry = clips.get(kind)
                if entry and Path(entry.get('path', '')).absolute() == key:
                    clips.pop(kind, None)

    def _prune_po_previews(self, keep):
        for kind in ('po','po500','po_internal'):
            if kind != keep:
                self._cancel_po_preview_task(kind)
        self._detach_po_views(tuple(k for k in ('po','po500','po_internal') if k != keep))
        if keep != 'po_siose':
            self.basin_hydrology_widget.siose_controls.detach_preview()
        # Old plugin-owned layers from a prior dialogue may remain in QGIS.
        # Remove only its recorte views, never source layers or user exports.
        from .po_clip import removable_clip
        project=QgsProject.instance()
        current=(self.basin_hydrology_widget.siose_controls.layer('po') if keep=='po_siose'
                 else self._active_clip_layer(keep) if keep else None)
        current_id=current.id() if current else None
        for layer in tuple(project.mapLayers().values()):
            if (isinstance(layer,QgsRasterLayer) and
                layer.customProperty('HidroCAUMAX/hydrology_clipped') in
                    ('po','po500','po_internal','po_siose') and
                layer.id()!=current_id and not removable_clip(layer)):
                project.removeMapLayer(layer.id())
        if current or keep is None:
            self._cache_variant_state()
            self._retire_superseded_po(project, current)

    def _detach_po_views(self, kinds=('po', 'po500', 'po_internal')):
        """A different MDT changes the basin. Keep cached TIFFs for a return to this grid."""
        from .po_clip import clip_layer_path, removable_clip
        project = QgsProject.instance()
        self._internal_po_highlight.clear()
        for kind in kinds:
            layer = self._active_clip_layer(kind)
            path = getattr(self, '_' + kind + '_visible_path') or getattr(self, '_' + kind + '_clip_path')
            if layer is not None:
                if removable_clip(layer):
                    continue
                path = clip_layer_path(layer)
                project.removeMapLayer(layer.id())
            if getattr(self, '_po_auto_preview', None) and self._po_auto_preview.started:
                for suffix in ('_clip_path', '_visible_path', '_clip_fingerprint', '_clip_source'):
                    setattr(self, '_' + kind + suffix, None)
                self._forget_crop_preview(path)
                self._retire_working_crop(path, project)
                self._restore_crop_actions(kind, None)
            elif path is not None:
                self._retire_working_crop(path, project, views_only=True)

    def _export_po_clip(self, kind='po'):
        from .basin_hydrology import basin_fingerprint
        from .po_clip import PO_EXPORT_FILENAME, export_po_clip, po_filename_for_grid
        from .improved_storage import generated_layers_directory
        prefix = '_' + kind
        path = getattr(self, prefix + '_clip_path')
        record = self._crop_record(kind)
        if (self._disposed or path is None or not path.is_file()
                or self.analysis is None or getattr(self, prefix + '_clip_task') is not None
                or getattr(self, prefix + '_clip_fingerprint') != basin_fingerprint(self.analysis)
                or getattr(self, prefix + '_clip_source') != str(record.get('source_path') or '').split('|', 1)[0]):
            QMessageBox.warning(
                self, 'Exportar capa Po',
                'Primero genera el recorte de P₀ correspondiente a la cuenca activa.')
            return
        try:
            # Only IC-5.2 P₀ exports default to the dedicated PoRecortes folder;
            # SNZI consultations keep their existing Capas_Generadas default.
            directory = (results_directory('PoRecortes', create=True)
                         if is_rational_query(self.query)
                         else generated_layers_directory())
            name = 'Umbral Escorrentia Po_interno.tif' if kind == 'po_internal' else PO_EXPORT_FILENAME
            suggested = directory / po_filename_for_grid(name, path)
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, 'Exportar capa Po', str(error))
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, 'Exportar Umbral Po de la Cuenca', str(suggested),
            'GeoTIFF (*.tif)')
        if not destination:
            return
        if not Path(destination).suffix:
            destination += '.tif'
        try:
            digest = self._crop_edit_digest(record)
            target = export_po_clip(path, destination, expected_sha256=digest)
            # Use the permanent TIFF in saved consultations and PDF reports,
            # but keep _po_visible_path pointing at the layer already in QGIS.
            setattr(self, prefix + '_clip_path', Path(target))
            self._remember_edited_export(kind, target)
            self.iface.messageBar().pushMessage(
                'HidroCAUMAX', 'Umbral Po exportado: ' + str(target),
                level=Qgis.Info, duration=8)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, 'Exportar capa Po', str(error))

    def _set_po_ramp(self, key, kind='po'):
        self._change_clip_style(kind, str(key), self._clip_styles[kind]['fixed_range'])

    def _set_pd_ramp(self, key):
        self._change_clip_style('pd', str(key), self._clip_styles['pd']['fixed_range'])

    def _restore_clip_styles(self, state):
        from .po_style import RAMP_DEFAULTS
        self._clip_styles = deepcopy(state.get('hydrology_clip_styles') or {
            kind: {'key': key, 'fixed_range': None} for kind, key in RAMP_DEFAULTS.items()})
        self._clip_styles.setdefault('po_internal', {'key': RAMP_DEFAULTS['po_internal'], 'fixed_range': None})
        self._clip_styles.setdefault('po500', {'key': RAMP_DEFAULTS['po'], 'fixed_range': None})
        for kind, style in self._clip_styles.items():
            self.basin_hydrology_widget.set_clip_scale(kind, style['fixed_range'])

    def _active_clip_layer(self, kind):
        from .po_clip import clip_layer_path
        prefix = '_' + kind
        path = getattr(self, prefix + '_visible_path') or getattr(self, prefix + '_clip_path')
        if path is None:
            return None
        source = Path(path).resolve()
        return next((layer for layer in QgsProject.instance().mapLayers().values()
                     if isinstance(layer, QgsRasterLayer) and layer.isValid()
                     and layer.customProperty('HidroCAUMAX/hydrology_clipped') == kind
                     and clip_layer_path(layer).resolve() == source), None)

    def _po_reference_view_mdt(self, kind):
        if kind in ('po', 'po500'):
            return max(float(self.analysis.cell_width), float(self.analysis.cell_height))
        return None

    def _publish_clip_view(self, path, kind, period=None, *, use_buffer_default=False, **options):
        from .po_clip import BUFFER_BAND_PROPERTY, BUFFER_METRES_PROPERTY, publish_clipped_raster

        widget = self.basin_hydrology_widget
        geometry = (self.analysis.geometry_wkb, self.analysis.crs_wkt)
        visible = (kind not in ('po', 'po500') and self._clip_uses_improved_mdt()
                   if use_buffer_default else widget.buffer_visible(kind))
        if kind == 'po_internal':
            info = (widget.snapshot() or {}).get('po_internal_info') or {}
            options.setdefault('soil_method', info.get('soil_method'))
        layer = publish_clipped_raster(path, kind, period, view_geometry=geometry,
                                       show_buffer=visible, view_mdt_metres=self._po_reference_view_mdt(kind), **options)
        widget.set_clip_buffer_available(kind, layer.customProperty(BUFFER_BAND_PROPERTY, 0),
                                         visible=visible, metres=layer.customProperty(BUFFER_METRES_PROPERTY, 0))
        return layer

    def _show_clip_buffer(self, kind, visible):
        from .po_clip import set_buffer_visible

        if self._disposed:
            return
        if kind in ('po','po500','po_internal') and self._po_auto_preview.started:
            self._po_auto_preview.schedule()
            return
        if kind == 'k':
            self._torrentiality_controller.show_buffer(visible)
            return
        if kind == 'r':
            self._erosivity_controller.show_buffer(visible)
            return
        layer = self._active_clip_layer(kind)
        if layer is not None:
            set_buffer_visible(layer, visible)
            self._map_data = {}
            self._restored = False

    def _supervised_po_clip(self, kind):
        if kind != 'po_internal':
            return False
        state = self.basin_hydrology_widget.snapshot() or {}
        scenario = (state.get('po_internal_info') or {}).get('burn_scenario') or {}
        return scenario.get('approved') is True

    def _apply_clip_style(self, layer, kind, display_range=None):
        from .po_style import apply_raster_style
        if kind == 'po' and self.basin_hydrology_widget.selected_po_source() == 'external':
            name = Path(self._crop_record(kind).get('source_path', '')).stem
            layer.setName(f'HidroCAUMAX · P₀ externo · {name} · Recorte cuenca')
        if self._supervised_po_clip(kind):
            from .po_layer_group import place
            from .po_clip import internal_po_layer_name, SOIL_METHOD_PROPERTY
            # This palette describes the supervised raster only. Leave the user's
            # normal palette and fixed limits intact for the original scenario.
            apply_raster_style(layer, kind=kind, key='burned')
            soil_method = layer.customProperty(SOIL_METHOD_PROPERTY, '')
            layer.setName(internal_po_layer_name('CLC', soil_method) + ' · Reclasificado'
                          if soil_method else 'Umbral Po interno // Reclasificado · Recorte cuenca')
            layer.setCustomProperty('HidroCAUMAX/po_supervised', True)
            metadata = layer.metadata()
            metadata.setAbstract('Umbral de escorrentía P₀ en mm tras la supervisión del incendio. '
                                 'Los colores representan el umbral de cada celda. La severidad se consulta en Satélite.')
            layer.setMetadata(metadata)
            place(QgsProject.instance(), layer)
            return
        style = self._clip_styles[kind]
        apply_raster_style(layer, kind=kind, key=style['key'],
                           limits=style['fixed_range'] or display_range)

    def _publish_restored_clip(self, path, kind, period, display_range, preserve_existing):
        from .po_style import ramp_labels
        project = QgsProject.instance()
        existing_ids = set(project.mapLayers())
        layer = self._publish_clip_view(path, kind, period, register_generated=False,
                                        use_buffer_default=self._active_clip_layer(kind) is None)
        if layer.id() not in existing_ids:
            # Newly created views are ours. A TIFF restored from a project or
            # an exported file must never become disposable by being opened.
            from .po_clip import tracked_crop_files
            views = tracked_crop_files(path, layer, project, views_only=True)
            if views:
                self._retirable_crops.setdefault(Path(path).absolute(), {}).update(views)
        if preserve_existing and layer.id() in existing_ids and not self._supervised_po_clip(kind):
            # Old JSON did not contain styling. Respect an existing QGIS layer
            # and reuse its HidroCAUMAX palette for the report when available.
            key = layer.customProperty('HidroCAUMAX/ramp_key', '')
            if key in dict(ramp_labels(kind)):
                self._clip_styles[kind]['key'] = key
        else:
            self._apply_clip_style(layer, kind, display_range)

    def _choose_clip_scale(self, kind):
        from .basin_hydrology_widget import choose_fixed_clip_scale
        layer = self._active_clip_layer(kind)
        if layer is None:
            return
        initial = self._clip_styles[kind]['fixed_range'] or layer.customProperty(
            'HidroCAUMAX/ramp_display_range_mm', None)
        layer_id = layer.id()
        limits = choose_fixed_clip_scale(self, kind, initial)
        active = None if self._disposed else self._active_clip_layer(kind)
        if limits is not None and active is not None and active.id() == layer_id:
            self._change_clip_style(kind, self._clip_styles[kind]['key'], list(limits))

    def _reset_clip_scale(self, kind):
        self._change_clip_style(kind, self._clip_styles[kind]['key'], None)

    def set_common_po_scale(self, key, limits):
        for kind in ('po', 'po500', 'po_internal'):
            self._clip_styles[kind] = {'key': key, 'fixed_range': list(limits)}
            self.basin_hydrology_widget.set_clip_scale(kind, limits)
            layer = self._active_clip_layer(kind)
            if layer is not None:
                self._apply_clip_style(layer, kind)
        self._map_data = {}
        self._restored = False
        self._cache_variant_state()

    def _change_clip_style(self, kind, key, fixed_range):
        from .po_style import apply_raster_style
        title = 'Rampa P₀' if kind in ('po', 'po500', 'po_internal') else 'Rampa Pd'
        layer = self._active_clip_layer(kind)
        if self._disposed:
            return
        if layer is None:
            path = getattr(self, '_' + kind + '_clip_path')
            if path is not None:
                label = 'P₀' if kind in ('po', 'po500', 'po_internal') else 'Pd-T'
                QMessageBox.warning(self, title, f'El recorte {label} no está visible en QGIS.')
            return
        try:
            apply_raster_style(layer, kind=kind, key=key, limits=fixed_range)
        except (ValueError, RuntimeError) as error:
            QMessageBox.warning(self, title, str(error))
            return
        previous = self._clip_styles[kind]
        self._clip_styles[kind] = {'key': key, 'fixed_range': fixed_range}
        self.basin_hydrology_widget.set_clip_scale(kind, fixed_range)
        self._map_data = {}
        self._restored = False
        # A fixed scale applies to other loaded periods of the same basin.
        # Clearing it restores the automatic range on those layers too.
        if fixed_range is not None or previous['fixed_range'] is not None:
            fingerprint = layer.customProperty('HidroCAUMAX/hydrology_basin_fingerprint')
            if fingerprint:
                for other in QgsProject.instance().mapLayers().values():
                    if (other is not layer and isinstance(other, QgsRasterLayer) and other.isValid()
                            and other.customProperty('HidroCAUMAX/hydrology_clipped') == kind
                            and other.customProperty('HidroCAUMAX/hydrology_basin_fingerprint') == fingerprint):
                        try:
                            self._apply_clip_style(other, kind)
                        except (ValueError, RuntimeError) as error:
                            QMessageBox.warning(self, title, f'{other.name()}: {error}')
        self._cache_variant_state()

    def _invalidate_pd_clip(self):
        """Drop stale Pd clipping output when basin/source/period changes."""
        self._cancel_clip_edit('pd')
        self._pd_clip_generation += 1
        task, self._pd_clip_task = self._pd_clip_task, None
        if task is not None:
            task.cancel()
        self._pd_clip_path = None
        self._pd_visible_path = None
        self._pd_clip_fingerprint = None
        self._pd_clip_period = None
        self._pd_clip_source = None
        if hasattr(self, 'basin_hydrology_widget'):
            self.basin_hydrology_widget.set_pd_clipping(False)
            self.basin_hydrology_widget.set_pd_clip_export_available(False)
            self.basin_hydrology_widget.set_clip_buffer_available('pd', False)

    def _pd_period_changed(self, period):
        """Selecting another official CEDEX raster invalidates its old export."""
        was_busy = self._basin_hydrology_busy()
        # The previous map layer stays visible until the new period is ready.
        # Re-selecting its T before another crop still allows a second click.
        previous = self._pd_visible_path
        self._invalidate_pd_clip()
        self._pd_visible_path = previous
        if was_busy and not self._basin_hydrology_busy() and not self._disposed:
            self._refresh_basin_hydrology_controls()

    def _clip_pd_to_basin(self, period):
        """Generate a fresh crop from the selected official CEDEX raster."""
        from .flow_quantiles import PERIODS

        period = int(period)
        if period not in PERIODS:
            QMessageBox.warning(self, 'Recorte capa Pd-T CEDEX',
                                'El período de retorno seleccionado no es oficial.')
            return
        self._start_official_crop('pd', period)

    def _export_pd_clip(self):
        """Export the generated selected CEDEX raster as a GeoTIFF."""
        from .basin_hydrology import basin_fingerprint
        from .po_clip import export_pd_clip, suggested_pd_export_filename
        from .improved_storage import generated_layers_directory
        period = self.basin_hydrology_widget.selected_pd_period()
        state = self.basin_hydrology_widget.snapshot() or {}
        current = (state.get('rainfall_results') or {}).get(str(period)) or {}
        path = self._pd_clip_path
        if (self._disposed or path is None or not path.is_file()
                or self.analysis is None or self._pd_clip_period != period
                or basin_fingerprint(self.analysis) != self._pd_clip_fingerprint
                or str(current.get('source_path') or '').split('|', 1)[0]
                   != self._pd_clip_source):
            QMessageBox.warning(
                self, 'Exportar capa Pd-T CEDEX',
                'Primero recorta la capa Pd-T del período seleccionado.')
            return
        try:
            directory = (results_directory('PdRecortes', create=True)
                         if is_rational_query(self.query)
                         else generated_layers_directory())
            suggested = directory / suggested_pd_export_filename(period)
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, 'Exportar capa Pd-T CEDEX', str(error))
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, f'Exportar Pd-T CEDEX T={period} años', str(suggested),
            'GeoTIFF (*.tif)')
        if not destination:
            return
        if not Path(destination).suffix:
            destination += '.tif'
        try:
            digest = self._crop_edit_digest(self._crop_record('pd', period))
            saved = export_pd_clip(path, destination, expected_sha256=digest)
            self._pd_clip_path = Path(saved)
            self._remember_edited_export('pd', saved, period)
            self.iface.messageBar().pushMessage(
                'HidroCAUMAX',
                f'Pd-T CEDEX T={period} exportado: {saved}',
                level=Qgis.Info, duration=8)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, 'Exportar capa Pd-T CEDEX', str(error))

    def _crop_record(self, kind, period=None):
        state = self.basin_hydrology_widget.snapshot() or {}
        if kind in ('po', 'po500', 'po_internal'):
            return state.get(self._po_result_key(kind)) or {}
        return (state.get('rainfall_results') or {}).get(str(period)) or {}

    @staticmethod
    def _crop_edit_digest(record):
        digest = record.get('edited_clip_sha256')
        if record.get('edited_clip_path') and not digest:
            raise ValueError('La aplicación guardada carece de la huella del TIFF editado.')
        return digest

    def _set_crop_record(self, kind, record, period=None):
        widget = self.basin_hydrology_widget
        if kind == 'po':
            widget.set_result('p0', record)
        elif kind in ('po500', 'po_internal'):
            widget.set_result(kind, record)
        else:
            rainfall = widget.snapshot()['rainfall_results']
            rainfall[str(period)] = record
            widget.set_result('rainfall', rainfall)

    def _remember_edited_export(self, kind, destination, period=None):
        record = self._crop_record(kind, period)
        if record.get('edited_clip_path'):
            record['edited_clip_path'] = str(Path(destination).absolute())
            self._set_crop_record(kind, record, period)

    def _cancel_clip_edit(self, kind=None):
        editor = self._clip_editor
        cancelled = editor is not None and (kind is None or editor.model.grid.kind == kind)
        if cancelled:
            self._clip_editor = None
            editor.reject()
        task = self._clip_edit_task
        if task is not None and (kind is None or task.grid.kind == kind):
            self._clip_edit_task = None
            task.cancel()
            return True
        return cancelled

    def _edit_clipped_raster(self, kind):
        if (self._disposed or self.analysis is None
                or self._resolution_pending or self._saving_project
                or (kind == 'po_internal' and self._internal_po_controller.busy)
                or any(task is not None for task in (
                    self._po_clip_task, self._po500_clip_task, self._po_internal_clip_task, self._pd_clip_task))
                or self._basin_hydrology_busy() or not self._surface_valid):
            return
        from .basin_hydrology import basin_fingerprint
        from .crop_buffer_view import basin_cell_mask
        from .crop_edit import read_edit_grid
        from .crop_editor_dialog import CropEditorDialog

        widget = self.basin_hydrology_widget
        period = widget.selected_pd_period() if kind == 'pd' else None
        record = self._crop_record(kind, period)
        prefix = '_' + kind
        path = getattr(self, prefix + '_clip_path')
        source = str(record.get('source_path') or '').split('|', 1)[0]
        fingerprint = basin_fingerprint(self.analysis)
        analysis = self.analysis
        label = {'po': ('P₀ externo' if self.basin_hydrology_widget.selected_po_source() == 'external' else 'P₀ AdrLBallesteros'), 'po500': 'P₀ MITECO', 'po_internal': 'P₀ interno'}.get(kind, f'Pd-T · T={period} años')
        try:
            if (path is None or not source or getattr(self,prefix+'_clip_fingerprint') != fingerprint
                    or getattr(self,prefix+'_clip_source') != source
                    or (kind == 'pd' and self._pd_clip_period != period)):
                raise ValueError('Primero genera el recorte de la cuenca y del período activos.')
            grid = read_edit_grid(path, source, kind, fingerprint,
                                  expected_sha256=self._crop_edit_digest(record))
            canvas = getattr(self.iface, 'mapCanvas', lambda: None)()
            native_crs = QgsCoordinateReferenceSystem.fromWkt(grid.crs_wkt)
            basin_mask = basin_cell_mask(grid, analysis.geometry_wkb, analysis.crs_wkt) if grid.buffered else None
            editor = CropEditorDialog(
                grid, label, self, canvas=canvas, native_crs=native_crs, basin_mask=basin_mask,
                on_save=lambda dialog: self._start_clip_edit(dialog, analysis, period, label),
            )
            editor.setAttribute(Qt.WA_DeleteOnClose)
            editor.finished.connect(
                lambda result: self._finish_clip_editor(editor, result, analysis, period, label))
            self._clip_editor = editor
            self._refresh_basin_hydrology_controls()
            editor.show()
        except (ValueError,RuntimeError,OSError) as error:
            self._cancel_clip_edit()
            self._refresh_basin_hydrology_controls()
            QMessageBox.warning(self,'Editar ráster '+label,str(error))

    def _finish_clip_editor(self, editor, result, analysis, period, label):
        if self._clip_editor is not editor:
            return
        self._clip_editor = None
        if self._disposed:
            return
        if result != QDialog.Accepted:
            self._cancel_clip_edit(editor.model.grid.kind)
            self._refresh_basin_hydrology_controls()
        elif editor.model.edits:
            self._start_clip_edit(editor, analysis, period, label)
        else:
            self._refresh_basin_hydrology_controls()

    def _start_clip_edit(self, editor, analysis, period, label):
        from .crop_edit import CropEditTask
        from .po_clip import po_filename_for_grid
        from uuid import uuid4

        keep_editor = self._clip_editor is editor
        if (self._disposed or self._basin_hydrology_busy(include_editor=not keep_editor)
                or not editor.model.edits):
            return
        grid = editor.model.grid
        kind = grid.kind
        prefix = '_' + kind
        is_po = kind in ('po', 'po500', 'po_internal')
        try:
            if (self.analysis is not analysis or self._resolution_pending or self._saving_project
                    or not self._surface_valid or getattr(self,prefix+'_clip_path') != grid.path
                    or (kind == 'pd' and self.basin_hydrology_widget.selected_pd_period() != period)):
                raise ValueError('La cuenca o el recorte han cambiado. Vuelve a abrir la edición.')
            folder = results_directory('PoRecortes' if is_po else 'PdRecortes', create=True)
            folder.mkdir(parents=True, exist_ok=True)
            name = 'Po_Editado_' if is_po else f'Pd_T{period}_Editado_'
            filename = name + uuid4().hex + '.tif'
            destination = folder / (po_filename_for_grid(filename, grid.path) if is_po else filename)
            task = CropEditTask(analysis, grid, editor.model.edits, destination, period,
                                self._crop_edit_finished, keep_grid=keep_editor)
            self._clip_edit_task = task
            if keep_editor:
                editor.set_saving(True)
            self._refresh_basin_hydrology_controls()
            QgsApplication.taskManager().addTask(task)
        except (ValueError,RuntimeError,OSError) as error:
            task = self._clip_edit_task
            self._clip_edit_task = None
            if task is not None:
                task.cancel()
            if keep_editor:
                editor.save_failed()
            self._refresh_basin_hydrology_controls()
            QMessageBox.warning(self,'Editar ráster '+label,str(error))

    def _apply_official_crop_stats(self, kind, stats, period=None):
        self._map_data = {}
        self._restored = False
        self._set_crop_record(kind, stats, period)

    def _show_edited_crop(self, kind, record, period=None, *, display_range=None,
                          preserve_existing=False):
        """Validate an edited TIFF before displaying it and enabling its controls."""
        from .basin_hydrology import basin_fingerprint
        from .crop_edit import inspect_edited_clip
        prefix = '_' + kind
        source = str(record.get('source_path') or '').split('|', 1)[0]
        fingerprint = basin_fingerprint(self.analysis)
        path = inspect_edited_clip(record['edited_clip_path'], kind, source, fingerprint,
                                   expected_sha256=self._crop_edit_digest(record))
        self._publish_restored_clip(path, kind, period, display_range, preserve_existing)
        setattr(self, prefix + '_clip_path', path)
        setattr(self, prefix + '_visible_path', path)
        setattr(self, prefix + '_clip_source', source)
        setattr(self, prefix + '_clip_fingerprint', fingerprint)
        if kind in ('po', 'po500', 'po_internal'):
            self.basin_hydrology_widget.set_clip_export_available(True, kind=kind)
        else:
            self._pd_clip_period = period
            self.basin_hydrology_widget.set_pd_clip_export_available(True, period)

    def _crop_edit_finished(self, task, success):
        from .basin_hydrology import basin_fingerprint
        from .basin_hydrology_widget import _normalise
        from .po_clip import clip_layer_path
        kind,period = task.grid.kind,task.period
        prefix = '_' + kind
        editor = self._clip_editor if task is self._clip_edit_task else None
        stale = (self._disposed or task is not self._clip_edit_task
            or self.analysis is not task.analysis or not self._surface_valid
            or self._resolution_pending or self._surface_pending
            or self.analysis is None
            or basin_fingerprint(self.analysis) != task.grid.fingerprint
            or getattr(self,prefix+'_clip_path') != task.grid.path
            or (kind == 'pd' and self.basin_hydrology_widget.selected_pd_period() != period))
        if stale:
            if task is self._clip_edit_task:
                self._clip_edit_task = None
                if not self._disposed:
                    if editor is not None:
                        editor.save_failed()
                    self._refresh_basin_hydrology_controls()
            if not getattr(task, 'preserve_generated_files', False):
                task.discard_result()
            return
        self._clip_edit_task = None
        self._refresh_basin_hydrology_controls()
        if not success:
            task.discard_result()
            if editor is not None:
                editor.save_failed()
            if task.error:
                QMessageBox.warning(self,'Editar ráster',task.error)
            return
        project = QgsProject.instance()
        old_path = getattr(self,prefix+'_clip_path')
        old_visible = getattr(self,prefix+'_visible_path')
        old_record = self._crop_record(kind, period)
        old_info = self.basin_hydrology_widget.snapshot().get('po_internal_info')
        old_map_data, old_restored = self._map_data, self._restored
        new_layer = None
        try:
            # Validate the complete new statistics before changing the map/state.
            snapshot = self.basin_hydrology_widget.snapshot()
            if kind in ('po', 'po500', 'po_internal'):
                snapshot[self._po_result_key(kind)] = task.result
            else:
                snapshot['rainfall_results'][str(period)] = task.result
            _normalise(snapshot)
            previous = [layer for layer in project.mapLayers().values()
                if isinstance(layer,QgsRasterLayer)
                and layer.customProperty('HidroCAUMAX/hydrology_clipped') == kind
                and old_visible is not None
                and clip_layer_path(layer).resolve() == Path(old_visible).resolve()]
            opacity = previous[0].renderer().opacity() if previous and previous[0].renderer() else None
            # Register for cleanup only after the complete state is committed.
            new_layer = self._publish_clip_view(task.path, kind, period,
                                                register_generated=False, replace_previous=False)
            self._apply_clip_style(new_layer, kind)
            if opacity is not None:
                new_layer.renderer().setOpacity(opacity)
                new_layer.triggerRepaint()
            old_node = project.layerTreeRoot().findLayer(previous[0].id()) if previous else None
            new_node = project.layerTreeRoot().findLayer(new_layer.id())
            if old_node is not None and new_node is not None:
                new_node.setItemVisibilityChecked(old_node.itemVisibilityChecked())
            setattr(self,prefix+'_clip_path',task.path)
            setattr(self,prefix+'_visible_path',task.path)
            self._map_data = {}
            self._restored = False
            self._basin_hydrology_loading = True
            try:
                if kind == 'po_internal':
                    self._internal_po_controller.edited(task.result, task.internal_po_rows)
                else:
                    self._set_crop_record(kind,task.result,period)
            finally:
                self._basin_hydrology_loading = False
            self._cache_variant_state()
        except (ValueError,RuntimeError,OSError) as error:
            setattr(self,prefix+'_clip_path',old_path)
            setattr(self,prefix+'_visible_path',old_visible)
            self._map_data, self._restored = old_map_data, old_restored
            self._basin_hydrology_loading = True
            try:
                if kind == 'po_internal':
                    self.basin_hydrology_widget.set_internal_po_result(old_record, old_info)
                else:
                    self._set_crop_record(kind,old_record,period)
            finally:
                self._basin_hydrology_loading = False
            if new_layer is not None:
                project.removeMapLayer(new_layer.id())
            task.discard_result()
            if editor is not None:
                editor.save_failed()
            QMessageBox.warning(self,'Editar ráster',str(error))
            return
        from .generated_cleanup import register_dataset
        register_dataset(task.path, project=project)
        self._track_working_crop(task.path, new_layer, project)
        from .po_clip import retain_latest_clip
        retain_latest_clip(project, kind, new_layer.id())
        if editor is not None:
            editor.use_saved_grid(task.saved_grid)
            task.saved_grid = None
        self.iface.messageBar().pushMessage('HidroCAUMAX',
            'Recorte editado y estadísticos actualizados. Se conserva el ráster oficial.',
            level=Qgis.Info,duration=8)

    def _preserve_surface_edits(self, state):
        """Preserve edits only on the exact same geometry and official source."""
        previous,self._surface_edit_state = self._surface_edit_state,None
        if not previous or previous.get('basin_fingerprint') != state.get('basin_fingerprint'):
            return
        for key in ('po_internal_result', 'po_internal_info'):
            if previous.get(key) is not None:
                state[key] = previous[key]
        for key in ('p0_result', 'po_miteco_result'):
            p0 = previous.get(key) or {}
            if p0.get('edited_clip_path') and p0.get('source_path') == (state.get(key) or {}).get('source_path'):
                state[key] = p0
        for period,record in (previous.get('rainfall_results') or {}).items():
            if (record.get('edited_clip_path') and record.get('source_path') ==
                    (state['rainfall_results'].get(period) or {}).get('source_path')):
                state['rainfall_results'][period] = record

    def _basin_hydrology_status(self, text, progress):
        if not self._disposed:
            self.basin_hydrology_widget.set_busy(True, f'{text} {progress:.0f} %')

    def _basin_hydrology_ready(self, fingerprint, kind, result):
        if self._disposed or self.analysis is None:
            return
        from .basin_hydrology import basin_fingerprint
        if fingerprint == basin_fingerprint(self.analysis):
            selected=self.basin_hydrology_widget.selected_po_source()
            if (kind=='p0' and selected not in ('adr100','external') or kind=='po500' and selected!='miteco500'):
                self._refresh_basin_hydrology_controls()
                self._auto_hydrology_timer.start(0)
                return
            try:
                if kind in ('both', 'po_sources') and 'po_miteco' in result:
                    state = self.basin_hydrology_widget.snapshot() or {}
                    result = dict(result)
                    for state_key, result_key in (('p0_result', 'p0'), ('po_miteco_result', 'po_miteco')):
                        previous = state.get(state_key) or {}
                        if (previous.get('edited_clip_path') and result[result_key] is not None
                                and previous.get('source_path') == result[result_key].get('source_path')):
                            result[result_key] = previous
                self.basin_hydrology_widget.set_result(kind, result)
                self._cache_variant_state()
            except Exception as error:
                self._basin_hydrology_failed(str(error))
                return
        self._refresh_basin_hydrology_controls()
        self._auto_hydrology_timer.start(0)

    def _basin_hydrology_failed(self, text):
        if not self._disposed:
            self._refresh_basin_hydrology_controls()
            self.basin_hydrology_widget.set_busy(False, text)

    def _cancel_basin_hydrology(self):
        self._auto_hydrology_timer.stop()
        was_busy = self._basin_hydrology_busy() or self._erosivity_controller.busy
        was_editing = (self._clip_editor is not None
                       or self._torrentiality_controller._editor is not None
                       or self._erosivity_controller._editor is not None)
        self._torrentiality_controller.cancel()
        self._erosivity_controller.cancel()
        if self._surface_pending:
            self._cancel_surface()
            self._surface_valid = False
            self._refresh_basin_hydrology_controls()
            self.basin_hydrology_widget.set_busy(False, 'Recálculo cancelado. Cambia el grado para volver a calcular la cuenca.')
            return
        self._cancel_clip_edit()
        if self._basin_hydrology_controller is not None:
            self._basin_hydrology_controller.cancel()
        if was_busy and not self._disposed:
            self._refresh_basin_hydrology_controls()
            text = ('Edición cancelada. Se conservan los resultados anteriores.' if was_editing else
                    'Cálculo cancelado. Se conservan los resultados anteriores.')
            self.basin_hydrology_widget.set_busy(False, text)

    def _normalise_drainage_encoding(self):
        # Portable projects may remember the old TauDEM display choice. Every
        # current display/export uses the CAUMAX/ESRI direction model.
        for state in (self._drainage_state,self._base_drainage_state):
            if state is not None:
                state['flow_encoding'] = 'caumax'

    def _display_drainage_layers(self):
        self._normalise_drainage_encoding()
        if self._delineation_cleared or is_free_basin_query(self.query):
            return
        if self._drainage_layers is None:
            from .drainage_layers import DrainageLayers
            self._drainage_layers = DrainageLayers(self.iface)
        visible = bool((self._drainage_state or {}).get('network_visible',
                       (self._drainage_state or {}).get('metadata',{}).get('visible',True)))
        published = self._drainage_layers.update(
            self.analysis, self._drainage_state, visible=visible)
        if (self._drainage_state is not None and
                all(published.get(kind) is not None
                    for kind in ('network', 'directions', 'dem'))):
            self._drainage_layers.publish()
        if self._drainage_state is not None:
            # Publication is complete: purge every earlier course group (also
            # from a previous maximum-flow or rational query) and leave only
            # this ESRI-D8 result. Do not remove any shared MDT/D8 source.
            from .course_layers import retire_other_course_groups
            retire_other_course_groups(iface=self.iface)

    def _open_maximum_flow_d8(self, *args):
        """Show D8 controls for THIS native maximum-flow watershed only."""
        if self._disposed or self._d8_window is None:
            return
        # The main resolution checkboxes are the sole selector.
        self._refresh_drainage_controls()
        self._d8_window.show()
        self._d8_window.raise_()
        self._d8_window.activateWindow()
        QTimer.singleShot(0, self.drainage_group.fit_to_width)

    def _sync_d8_resolution_options(self):
        """Mirror native basin resolutions without creating another controller."""
        combo = self.d8_resolution_combo
        controller = self._resolution_controller
        if combo is None:
            return
        options = controller.options if controller is not None else ()
        combo.blockSignals(True)
        try:
            combo.clear()
            for option in options:
                key = str(option['key'])
                if key == '0.5':
                    continue
                combo.addItem(_compact_resolution(option['resolution']), key)
                idx = combo.count() - 1
                combo.setItemData(idx, option.get('status', ''), Qt.ToolTipRole)
                # Refuse a resolution without verified DEM availability.
                combo.model().item(idx).setEnabled(bool(option.get('available')))
            current_key = (controller.requested_key if self._resolution_pending
                and controller is not None and controller.requested_key is not None
                else self._active_resolution_key)
            index = combo.findData(current_key)
            # A legacy project may still contain an active 0.5 m grid. Do
            # not show a different resolution as checked for that project.
            combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(False)
        combo.setEnabled(bool(controller and not controller.busy
            and not self._saving_project and not self._resolution_pending))

    def _select_d8_resolution(self, index):
        """Apply the user's choice through the existing native basin selector."""
        combo = self.d8_resolution_combo
        if (combo is None or index < 0 or self._disposed
                or self._saving_project or self._resolution_pending):
            return
        key = combo.itemData(index)
        if key is not None and key in self.resolution_checkboxes:
            choice = self.resolution_checkboxes[key]
            if choice.isEnabled():
                # QButtonGroup remains the source of truth for both displays.
                choice.setChecked(True)
                self._select_resolution(key)

    def _refresh_maximum_flow_d8_context(self):
        if self.d8_context_label is None:
            return
        analysis = self.analysis
        if analysis is None:
            self.d8_context_label.setText('Esperando la delimitación de la cuenca CAUMAX.')
        else:
            self.d8_context_label.setText(
                f'Cuenca de la consulta de caudales máximos: '
                f'{analysis.area_m2 / 1e6:.3f} km² · '
                f'punto X={self.query.x:.2f}; Y={self.query.y:.2f} · '
                f'MDT activo: {_compact_resolution(analysis.cell_width, analysis.cell_height)}. '
                'La red D8 se obtiene de esta cuenca, no de Método Racional.')
        if self.d8_cancel_button is not None:
            self.d8_cancel_button.setVisible(bool(
                self._drainage_controller and self._drainage_controller.busy))
        if hasattr(self, 'd8_outlet_button'):
            self.d8_outlet_button.setEnabled(bool(
                self.outlet_adjust_button and self.outlet_adjust_button.isEnabled()))

    def _refresh_drainage_controls(self):
        if hasattr(self, '_view3d'):
            self._view3d.refresh()
        if not hasattr(self,'drainage_prepare_button'):
            return
        self._refresh_maximum_flow_d8_context()
        self._normalise_drainage_encoding()
        analysis = self.analysis
        busy = bool(self._drainage_controller and self._drainage_controller.busy)
        improved = bool(analysis is not None and min(analysis.cell_width,analysis.cell_height)<500)
        # A maximum-flow watershed may generate a D8 network at its selected
        # native 500 m resolution, too; never force another combo choice.
        eligible = bool(analysis is not None and (improved or not is_rational_query(self.query)))
        allowed = eligible and not self._resolution_pending and not self._saving_project and not self._basin_hydrology_busy()
        if self.d8_open_button is not None:
            self.d8_open_button.setEnabled(bool(
                analysis is not None and not self._resolution_pending
                and not self._saving_project and not self._disposed))
        state = self._drainage_state
        exported_dem = (state or {}).get('metadata',{}).get('exports',{}).get('dem','')
        source_available = bool(analysis is not None and (Path(self.query.dem_path).is_file()
                                or (exported_dem and Path(exported_dem).is_file())))
        self._drainage_loading = True
        if analysis is not None and not busy:
            minimum = analysis.cell_width*analysis.cell_height
            recommended = (float(state['recommended_threshold_area_m2']) if state else
                recommended_threshold(analysis.area_m2, minimum))
            chosen = float(state['threshold_area_m2']) if state else recommended
            self.drainage_threshold.setRange(minimum/1e6,max(analysis.area_m2*2,chosen,recommended)/1e6)
            self.drainage_threshold.setSingleStep(manual_step(analysis.area_m2, minimum)/1e6)
            self.drainage_threshold.setValue(chosen/1e6)
        if state and not busy:
            self.drainage_auto.setChecked(state['automatic'])
            self.drainage_visible.setChecked(state.get('network_visible',state.get('metadata',{}).get('visible',True)))
        elif not state and not busy:
            self.drainage_auto.setChecked(True)
            self.drainage_visible.setChecked(True)
        self._drainage_loading = False
        self.drainage_prepare_button.setEnabled(allowed and source_available and not busy)
        self.drainage_threshold.setEnabled(bool(state) and allowed and source_available and not busy)
        self.drainage_auto.setEnabled(bool(state) and allowed and source_available and not busy)
        self.drainage_visible.setEnabled(bool(state))
        for button in (self.dem_export_button,self.directions_export_button,self.network_export_button):
            button.setEnabled(bool(state) and not busy and not self._resolution_pending)
        if not eligible:
            self.drainage_status.setText('Selecciona un MDT válido para preparar sus capas.')
        elif state and not busy:
            self.drainage_status.setText(
                f"Esri-D8 · umbral {format_decimal(state['threshold_area_m2']/1e6)} km² · "
                f"{len(state['features'])} tramos. Cada archivo se exporta por separado.")
        elif not busy:
            self.drainage_status.setText('Esri-D8 seleccionado. Pulsa Generar capas D8.')

    def _prepare_drainage(self, *args):
        self._drainage_timer.stop()
        self._view3d.refresh()
        if self._disposed or self.analysis is None or self._resolution_pending or self._saving_project or self._basin_hydrology_busy():
            return
        if (min(self.analysis.cell_width, self.analysis.cell_height) >= 500
                and is_rational_query(self.query)):
            return
        try:
            from .taudem_engine import probe_taudem
            info = probe_taudem(bin_dir=None)
            if not info.get('available'):
                self.drainage_status.setText(info.get('reason','No se pueden preparar las herramientas de Esri-D8. Comprueba la instalación del complemento.'))
                return
            if self._drainage_controller is None:
                from .drainage_controller import DrainageController
                self._drainage_controller = DrainageController(self._drainage_ready,
                    self._drainage_status,self._drainage_failed,self)
            controller = self._resolution_controller
            reference = controller.base_analysis if controller is not None else self.analysis
            key = self._active_resolution_key or str(self.analysis.cell_width)
            cache = controller.cache_dir/'taudem'/key if controller is not None else Path(self.query.dem_path).parent/'taudem'
            automatic = self.drainage_auto.isChecked()
            threshold = None if automatic else self.drainage_threshold.value()*1e6
            self.report_button.setEnabled(False)
            self.save_project_button.setEnabled(False)
            self._set_export_enabled(False)
            source_query=self.query
            if not Path(source_query.dem_path).is_file() and self._drainage_state:
                exported=self._drainage_state.get('metadata',{}).get('exports',{}).get('dem','')
                if exported and Path(exported).is_file():source_query=replace(source_query,dem_path=exported)
            self._drainage_controller.prepare(key,self.analysis,source_query,reference,cache,
                threshold_area_m2=threshold,automatic=automatic,
                encoding='caumax',bin_dir=None)
            # As soon as generation has been queued, clear the former 500 m
            # display and its private outline files. Preserve source rasters.
            if (self._drainage_controller.busy
                    and min(self.analysis.cell_width, self.analysis.cell_height) < 500):
                from .improved_result_cleanup import retire_500m_results
                retire_500m_results(self.iface)
            self._refresh_drainage_controls()
        except Exception as error:
            self._drainage_failed(str(error))

    def _drainage_status(self,text,progress):
        if not self._disposed:
            self.drainage_status.setText(text)
            self.drainage_progress.setValue(int(progress))
            self.drainage_progress.show()

    def _drainage_ready(self,key,products,state):
        if self._disposed or key != (self._active_resolution_key or str(self.analysis.cell_width)):
            return
        self._close_outlet_selection()
        previous = self.analysis
        live_visibility = (self._drainage_layers.visibility()
            if self._drainage_state is not None and self._drainage_layers is not None
            else {'network':self.drainage_visible.isChecked(),'directions':False})
        state['metadata']['visible'] = live_visibility['network']
        state['network_visible'] = live_visibility['network']
        state['directions_visible'] = live_visibility['directions']
        self._drainage_state = state
        self._base_drainage_state = deepcopy(state)
        self.analysis = products.analysis
        self._base_geometry_wkb = bytes(self.analysis.geometry_wkb)
        self.query = replace(self.query,dem_path=str(products.dem_path),directions_path=str(products.caumax_d8_path))
        controller = self._resolution_controller
        if controller is not None:
            controller.variants[key].update(analysis=self.analysis,query=self.query,smoothing_state=None)
        self._map_data = {}
        self._restored = False
        self._display_analysis()
        # At this point the actual ESRI-D8 result has been registered. Keep
        # only this published generation, not obsolete earlier D8 groups.
        if (self._drainage_layers is not None and self._drainage_layers._group
                is not None and
                self._drainage_layers._group.customProperty(
                    'HidroCAUMAX/drainage_published', False)):
            from .drainage_layers import prune_managed_drainage
            prune_managed_drainage(
                keep_owner=self._drainage_layers.owner_key,
                protected_paths=tuple(path for path in
                    (getattr(products, 'dem_path', None),
                     getattr(products, 'caumax_d8_path', None),
                     getattr(products, 'tau_d8_path', None)) if path),
                preserve_published=False)
        if (previous.geometry_wkb != self.analysis.geometry_wkb
                or previous.outlet_x != self.analysis.outlet_x or previous.outlet_y != self.analysis.outlet_y):
            self.preview_geometries = {}
        self._update_smoothing()
        # The improved analysis and its layers are now available; retire only
        # old plugin-owned 500 m display results, never source DEM/D8 rasters.
        from .improved_result_cleanup import retire_500m_results
        retired = retire_500m_results(self.iface)
        if retired:
            QgsMessageLog.logMessage(
                f'Retiradas {retired} capas de resultados de 500x500 m.',
                'HidroCAUMAX', Qgis.Info)
        self._refresh_drainage_controls()
        self.drainage_progress.hide()
        self.report_button.setEnabled(True)
        self.save_project_button.setEnabled(True)
        self._cache_variant_state()

        if self.smooth_check.isChecked():
            self._queue_smoothing()

    def _drainage_failed(self,text):
        if self._disposed:return
        self.drainage_progress.hide()
        self._refresh_drainage_controls()
        self.drainage_status.setText(text)
        self.report_button.setEnabled(self.analysis is not None)
        self.save_project_button.setEnabled(self.analysis is not None)
        self._set_export_enabled(self._smoothing_ready)

    def _cancel_drainage(self):
        self._drainage_timer.stop()
        if self._drainage_controller is not None:self._drainage_controller.cancel()
        if hasattr(self,'drainage_progress'):self.drainage_progress.hide()
        self._refresh_drainage_controls()
        if hasattr(self,'report_button'):
            self.report_button.setEnabled(self.analysis is not None)
            self.save_project_button.setEnabled(self.analysis is not None)
            self._set_export_enabled(self._smoothing_ready)

    def _drainage_threshold_changed(self,*args):
        if self._drainage_loading or not self._drainage_state:return
        self._drainage_loading=True
        self.drainage_auto.setChecked(False)
        self._drainage_loading=False
        self._mark_drainage_pending()
        self._drainage_timer.start()

    def _mark_drainage_pending(self):
        self._view3d.stop()
        self.view3d_button.setEnabled(False)
        for name in ('report_button','save_project_button','export_button',
                     'export_closure_button','network_export_button'):
            button=getattr(self,name,None)
            if button is not None:button.setEnabled(False)

    def _drainage_auto_changed(self,automatic):
        if self._drainage_loading or not self._drainage_state:return
        if automatic:
            self._drainage_loading=True
            self.drainage_threshold.setValue(self._drainage_state['recommended_threshold_area_m2']/1e6)
            self._drainage_loading=False
            self._mark_drainage_pending()
            self._drainage_timer.start()
        else:
            self._drainage_state['automatic']=False
            self._drainage_state['metadata']['automatic']=False
            self._cache_variant_state()

    def _drainage_visibility_changed(self,visible):
        if self._drainage_loading or not self._drainage_state:return
        self._drainage_state['metadata']['visible']=bool(visible)
        self._drainage_state['network_visible']=bool(visible)
        self._display_drainage_layers()
        self._map_data={};self._restored=False

    def _export_hydrology(self,kind):
        if self._drainage_state is None:return
        if self._drainage_timer.isActive():
            self._drainage_timer.stop()
            self._prepare_drainage()
            return
        if self._drainage_controller is not None and self._drainage_controller.busy:return
        state=self._drainage_state
        products=self._drainage_controller.products.get(self._active_resolution_key) if self._drainage_controller else None
        if products is None:
            paths={k:state[k] for k in ('dem_path','tau_d8_path','caumax_d8_path','network_path')}
            exported=state['metadata'].get('exports',{})
            for key,export_key in (('dem_path','dem'),('tau_d8_path','directions_taudem'),('caumax_d8_path','directions_caumax'),('network_path','network')):
                if not Path(paths[key]).is_file() and exported.get(export_key):paths[key]=exported[export_key]
            products=SimpleNamespace(analysis=self.analysis,metadata=state['metadata'],**paths)
        suggested = suggested_drainage_export_filename(kind, products.analysis.cell_width)
        filters='Shapefile (*.shp)' if kind=='network' else 'GeoTIFF (*.tif *.tiff)'
        from .improved_storage import export_directory, record_exports
        destination,_=QFileDialog.getSaveFileName(self,'Exportar capa hidrológica',str(export_directory()/suggested),filters)
        if not destination:return
        try:
            from .hydro_export import export_dem,export_directions,export_network
            if kind=='dem':path=export_dem(products,destination)
            elif kind=='directions':path=export_directions(products,destination,encoding='caumax')
            else:path=export_network(products,destination,snapshot=state)
            export_key='directions_caumax' if kind=='directions' else kind
            state['metadata'].setdefault('exports',{})[export_key]=str(path)
            self.drainage_status.setText('Archivo guardado: '+str(path))
            self._cache_variant_state()
            if Path(path).is_file():
                try:
                    record_exports(state['metadata']['exports'])
                except OSError as error:
                    self.drainage_status.setText('Archivo guardado: '+str(path)+
                        '. No se ha podido conservar para futuras actualizaciones: '+str(error))
        except Exception as error:
            QMessageBox.critical(self,'Exportar capa hidrológica',str(error))

    def _resolution_options(self, options):
        if self._resolution_discovering:
            self._resolution_discovering = False
            if not self._saving_project and not self._resolution_pending and not self._basin_hydrology_busy():
                self.save_project_button.setEnabled(self.analysis is not None)
        while self._resolution_checks_layout.count():
            self._resolution_checks_layout.takeAt(0)
        view3d_controls = self._resolution_view3d_controls
        previous_mdt2 = self.resolution_checkboxes.get('2')
        if view3d_controls is not None and previous_mdt2 is not None:
            view3d_controls.layout().removeWidget(previous_mdt2)
        for box in self.resolution_checkboxes.values():
            self._resolution_buttons.removeButton(box)
            box.hide()
            box.deleteLater()
        self.resolution_checkboxes = {}
        self._resolution_layout_columns = None
        free_basin = is_free_basin_query(self.query)
        hidden = {'1', '0.5'} if free_basin else {'0.5'}
        displayed = [option for option in options if str(option['key']) not in hidden]
        mdt2 = next((option for option in displayed if option['key'] == '2'), None)
        mdt5 = next((option for option in displayed if option['key'] == '5'), None)
        if mdt2 is not None and mdt5 is not None:
            displayed.remove(mdt2)
            displayed.insert(displayed.index(mdt5) + 1, mdt2)
        for option in displayed:
            key = option['key']
            text = _compact_resolution(option['resolution'], repeat_unit=not free_basin)
            box = QCheckBox(text, self._resolution_checks_widget)
            box.setMinimumWidth(box.sizeHint().width())
            box.setToolTip(option.get('label','') + '\n' + option.get('status',''))
            box.setEnabled(bool(option.get('available')) and not self._saving_project)
            self._resolution_buttons.addButton(box)
            box.setChecked(key == self._active_resolution_key)
            box.clicked.connect(lambda checked=False, key=key: self._select_resolution(key))
            self.resolution_checkboxes[key] = box
            if view3d_controls is not None and key == '2':
                view3d_controls.layout().insertWidget(0, box)
        self._refresh_mdt2_choice()
        self._layout_resolution_options()
        self._refresh_outlet_button()
        self._sync_d8_resolution_options()
        if free_basin and not self._resolution_pending:
            self._free_status()
        if self._po_mdt_pending and not self._resolution_discovering:
            QTimer.singleShot(0, self._try_po_mdt_default)

    def _free_status(self):
        if self.analysis is not None:
            controller = self._resolution_controller
            product = controller.watersheds.get(self._active_resolution_key) if controller else None
            distance = getattr(product, 'nearby_channel_distance', None)
            text = ('' if distance is None else
                    f'Hay un cauce con mayor aportación a {distance:.0f} m. Revísalo con «Nuevo cierre».')
            self._set_resolution_status_text(text)

    def _refresh_mdt2_choice(self):
        for key in ('2', '1', '0.5'):
            box = self.resolution_checkboxes.get(key)
            if box is not None:
                box.setEnabled(self.analysis is not None and self._resolution_controller is not None
                               and not self._resolution_discovering and not self._saving_project)

    def _choose_local_mdt2(self, status, key='2'):
        notice = QMessageBox(QMessageBox.Information, f'MDT de {key} m', str(status), parent=self)
        notice.setTextFormat(Qt.PlainText)
        notice.setInformativeText(f'Puedes seleccionar uno o varios GeoTIFF o COG nativos del MDT de {key} m '
                                  'que cubran la cuenca. Se conserva la cuenca activa mientras tanto.')
        label = 'Elegir archivos MDT02…' if key == '2' else f'Elegir archivos de {key} m…'
        choose = notice.addButton(label, QMessageBox.AcceptRole)
        catalogue = None
        if key == '2':
            catalogue = notice.addButton('Abrir MDT02 del CNIG…', QMessageBox.ActionRole)
            notice.setInformativeText(notice.informativeText() +
                '\nDescarga las hojas del CNIG y vuelve a marcar 2×2 m. '
                'Se reconocen los nombres originales en Descargas y en '
                + str(results_directory('MDT02')) + '.')
        cancel = notice.addButton(QMessageBox.Cancel)
        for button in notice.buttons():
            button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            button.setFixedHeight(max(22, button.fontMetrics().height() + 6))
        notice.setDefaultButton(choose)
        notice.setEscapeButton(cancel)
        notice.exec_()
        if catalogue is not None and notice.clickedButton() is catalogue and not self._disposed:
            from qgis.PyQt.QtCore import QUrl
            from qgis.PyQt.QtGui import QDesktopServices
            from .national_mdt2 import CNIG_URL
            if not QDesktopServices.openUrl(QUrl(CNIG_URL)):
                QMessageBox.information(self, 'Centro de Descargas del CNIG', CNIG_URL)
            return ()
        if notice.clickedButton() is not choose or self._disposed:
            return ()
        paths, _ = QFileDialog.getOpenFileNames(self, f'Elegir archivos de {key} m', '',
                                               'GeoTIFF o COG (*.tif *.tiff *.TIF *.TIFF)')
        return tuple(paths)

    def _layout_resolution_options(self):
        """Wrap legacy resolution labels instead of clipping the checkbox text."""
        controls = list(self.resolution_checkboxes.values())
        if self._resolution_grid_control is not None:
            controls.insert(0, self._resolution_grid_control)
        if self._resolution_view3d_controls is not None:
            mdt2 = self.resolution_checkboxes.get('2')
            if mdt2 is None:
                controls.append(self._resolution_view3d_controls)
            else:
                controls[controls.index(mdt2)] = self._resolution_view3d_controls
        if not controls:
            return
        columns = len(controls)
        available = (self._usable_group_width(self.resolution_group) if self._responsive_rational
                     else max(1, self._resolution_checks_widget.contentsRect().width()))
        spacing = self._resolution_checks_layout.horizontalSpacing()
        widths = [box.minimumSizeHint().width() for box in controls]
        while columns > 1:
            required = sum(max(widths[column::columns]) for column in range(columns))
            if required+spacing*(columns-1) <= available:
                break
            columns -= 1
        if columns == self._resolution_layout_columns:
            return
        while self._resolution_checks_layout.count():
            self._resolution_checks_layout.takeAt(0)
        for column in range(max(len(controls), self._resolution_checks_layout.columnCount())):
            self._resolution_checks_layout.setColumnStretch(column,0)
            self._resolution_checks_layout.setColumnMinimumWidth(column,0)
        alignment = Qt.AlignLeft
        if self._resolution_view3d_controls is not None:
            alignment |= Qt.AlignVCenter
        for index, control in enumerate(controls):
            self._resolution_checks_layout.addWidget(
                control, index // columns, index % columns, alignment)
        self._resolution_checks_layout.setColumnStretch(columns, 1)
        self._resolution_layout_columns = columns

    def _set_resolution_status_text(self, text):
        text = str(text)
        completed = (
            text == 'Consulta de resoluciones terminada.'
            or (text.startswith('MDT de ')
                and text.endswith(' m: todos los cálculos actualizados automáticamente.'))
        )
        self.resolution_status.setText('' if completed else text)
        self.resolution_status.setVisible(bool(text) and not completed)

    def _resolution_status(self, text):
        if self._disposed:
            return
        self._set_resolution_status_text(str(text))
        controller = self._resolution_controller
        if controller is not None:
            self.resolution_progress.setValue(int(controller.progress))
            self.resolution_progress.setVisible(controller.busy or self._saving_project)

    def _resolution_error(self, text):
        self._po_comparison_target = None
        if self._disposed:
            return
        request, self._mdt2_request = self._mdt2_request, None
        was_pending = self._resolution_pending
        self._resolution_pending = False
        if not self._surface_pending:
            self._delineation_origin = None
        self._resolution_discovering = False
        self.resolution_progress.hide()
        controller = self._resolution_controller
        if controller is not None:
            self._resolution_options(controller.options)
        status = str(text)
        if was_pending and self.analysis is not None and is_free_basin_query(self.query):
            status += '\nSe conserva la cuenca y el MDT anteriores.'
        self._set_resolution_status_text(status)
        if self._saving_project:
            return
        self.resolution_refresh_button.setEnabled(True)
        self.report_button.setEnabled(self.analysis is not None)
        self.save_project_button.setEnabled(self.analysis is not None)
        self._set_export_enabled(self._smoothing_ready)
        self._refresh_basin_hydrology_controls()
        if was_pending:
            self._resume_pending_po_reference()
        if request is not None and is_free_basin_query(self.query):
            if (str(text) == 'Ajuste del cierre cancelado.' or
                    self.analysis.diagnostics.get('supervised_outlet')):
                # A rejected closure or a failed coverage check leaves the
                # active basin in place. Local sheets have their own button.
                return
        if request is not None:
            reason = str(text) + '\nSe conserva la cuenca y el MDT anteriores.'
            key, automatic = request
            if (automatic and controller is not None
                    and not getattr(controller, 'outlet_selection_context', None)):
                paths = self._choose_local_mdt2(reason) if key == '2' else self._choose_local_mdt2(reason, key)
                if paths and controller is self._resolution_controller:
                    self._select_resolution(key, local_mdt2=paths)
                return
            QMessageBox.warning(self, f'MDT de {key} m'.replace('.', ','), reason)
            if self._disposed or controller is not self._resolution_controller:
                return
        if self._outlet_apply_pending:
            self._resume_outlet_selection(str(text))
        if (controller is not None and getattr(controller, 'outlet_selection_context', None)
                and self._outlet_dismissed_token != (controller,getattr(controller,'_generation',None))):
            self._outlet_offer_pending = True
            QTimer.singleShot(0, self._offer_outlet_selection)

    def _refresh_outlet_button(self):
        controller = self._resolution_controller
        if self.outlet_adjust_button is not None:
            self.outlet_adjust_button.setEnabled(bool(controller is not None and not getattr(controller, 'busy', False)
                and not self._resolution_pending and not self._saving_project
                and not self._basin_hydrology_busy()
                and not (self._drainage_controller and self._drainage_controller.busy)))
        if self.clear_delineation_button is not None:
            self.clear_delineation_button.setEnabled(bool(self.analysis is not None
                and not self._disposed and not self._saving_project and not self._delineation_cleared))
        self._refresh_flow_animation_button()
        if self._outlet_offer_pending:
            QTimer.singleShot(0, self._offer_outlet_selection)

    def _offer_outlet_selection(self):
        controller = self._resolution_controller
        if (self._outlet_offer_pending and not self._disposed and controller is not None
                and getattr(controller, 'outlet_selection_context', None)
                and not controller.busy and not self._saving_project
                and not self._resolution_pending and not self._basin_hydrology_busy()
                and not (self._drainage_controller and self._drainage_controller.busy)):
            self._outlet_offer_pending = False
            self._open_outlet_selection()

    def _close_outlet_selection(self):
        if self._outlet_apply_pending and self._outlet_manual_token is not None:
            self._outlet_dismissed_token = self._outlet_manual_token
        self._outlet_apply_pending = self._outlet_offer_pending = False
        dialog, self._outlet_selector = self._outlet_selector, None
        if dialog is not None:
            dialog.reject()

    def _open_outlet_selection(self, *args):
        controller = self._resolution_controller
        if (self._disposed or controller is None or controller.busy or self._saving_project
                or self._resolution_pending or self._basin_hydrology_busy()):
            return
        if self._outlet_selector is not None:
            self._outlet_selector.raise_()
            self._outlet_selector.activateWindow()
            return
        try:
            from .outlet_selection import OutletSelectionDialog
            context = controller.selection_context()
            dialog = OutletSelectionDialog(self.iface, context, self, persistent=True)
            dialog.setAttribute(Qt.WA_DeleteOnClose)
            self._outlet_selector = dialog
            self._outlet_dismissed_token = None
            dialog.applied.connect(lambda: self._apply_outlet_selection(dialog, controller, dialog.context))
            def finished(*args):
                if self._outlet_selector is dialog:
                    if self._outlet_apply_pending and self._outlet_manual_token is not None:
                        self._outlet_dismissed_token = self._outlet_manual_token
                    self._outlet_selector = None
                    self._outlet_apply_pending = False
            dialog.finished.connect(finished)
            dialog.show()
        except Exception as error:
            QMessageBox.warning(self, 'Ajuste de punto', str(error))

    def _apply_outlet_selection(self, dialog, controller, context):
        if (self._disposed or controller is not self._resolution_controller
                or self._outlet_selector is not dialog or self._saving_project
                or self._resolution_pending or controller.busy):
            return
        point = dialog.selection()
        if point is None:
            return
        self._clear_interpretations()
        self._outlet_apply_pending = True
        self._outlet_manual_token = None
        self._delineation_cleared = False
        self._cache_variant_state()
        self._remember_delineation_origin()
        self._cancel_drainage()
        self._cancel_basin_hydrology()
        self._cancel_surface()
        self._resolution_pending = True
        self._block_storm_inputs()
        self._clear_interpretations()
        self.resolution_progress.show()
        self._refresh_basin_hydrology_controls()
        try:
            if not controller.select_outlet(
                    context, *point,
                    confirm_different=lambda analysis: self._confirm_different_outlet(dialog, analysis)):
                self._resolution_pending = False
                self._delineation_origin = None
                self._refresh_basin_hydrology_controls()
                self._resume_outlet_selection()
            else:
                self._outlet_manual_token = (controller,controller._generation)
        except Exception as error:
            self._resolution_error(str(error))

    def _confirm_different_outlet(self, dialog, analysis):
        if self._disposed or self._outlet_selector is not dialog:
            return False
        area = format_decimal(analysis.area_m2 / 1e6, '.3f')
        return QMessageBox.question(
            dialog, 'Confirmar cuenca distinta',
            f'El cierre elegido delimita una cuenca de {area} km² que no corresponde '
            'a la consulta original. ¿Quieres aplicar este cierre?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def _resume_outlet_selection(self, message=''):
        dialog, controller = self._outlet_selector, self._resolution_controller
        if (not self._outlet_apply_pending or dialog is None or controller is None
                or self._disposed or controller.busy or self._resolution_pending
                or self._basin_hydrology_busy()
                or (self._drainage_controller and self._drainage_controller.busy)):
            return
        try:
            dialog.rebind(controller.selection_context())
            dialog.set_busy(False, message)
        except Exception as error:
            dialog.set_busy(True, 'No se puede reabrir el cierre aplicado: ' + str(error))
        self._outlet_apply_pending = False

    def _clear_delineation(self):
        from .delineation_cleanup import clear_delineations
        clear_delineations()

    def _flow_animation_available(self):
        return (self.analysis is not None and not self._disposed and not self._delineation_cleared
                and not self._resolution_pending and not self._surface_pending and self._surface_valid
                and callable(getattr(self.iface, 'mapCanvas', None))
                and bool(getattr(self.query, 'directions_path', None))
                and bool(getattr(self.query, 'dem_path', None)))

    def _open_morphology(self, *, hypsometry=False, altitude=False, profile=False, raster=False):
        if (hypsometry or altitude or profile or raster) and not self._flow_animation_available():
            return
        from .morphology_dialog import MorphologyDialog
        if self._morphology_dialog is None:
            self._morphology_dialog = MorphologyDialog(self)
        if is_free_basin_query(self.query):
            self._morphology_dialog.set_outlet_minimum(self.hypsometry_widget.use_outlet_minimum)
        if hypsometry:
            self._morphology_dialog.show_hypsometry()
        elif altitude:
            self._morphology_dialog.show_altitude()
        elif profile:
            self._morphology_dialog.show_course_profile(self.course_terrain_widget)
        elif raster:
            self._morphology_dialog.show_terrain_raster(self.terrain_raster_panel)
        else:
            self._morphology_dialog.prepare_general_open()
        self._morphology_dialog.show()
        self._morphology_dialog.raise_()
        self._morphology_dialog.sync()

    def _change_altimetry_reference(self, use_outlet_minimum):
        if self._disposed:
            return
        if self._morphology_dialog is not None:
            self._morphology_dialog.set_outlet_minimum(use_outlet_minimum)
        if self.analysis is not None and not self._delineation_cleared:
            self._update_morphometry_values()
            self._reset_morphometry_readings()
            self._map_data = {}
            self._restored = False
            self._cache_variant_state()

    def _reset_morphometry_readings(self):
        analysis = None if self._delineation_cleared else self.analysis
        for panel in self._morphometry_interpretations:
            panel.reset(analysis, use_outlet_minimum=self.hypsometry_widget.use_outlet_minimum)

    def _open_free_maximum(self):
        from .basin_maximum import MaximumDialog
        if self._maximum_dialog is None:
            self._maximum_dialog = MaximumDialog(self)
        self._maximum_dialog.show()
        self._maximum_dialog.raise_()
        self._maximum_dialog.sync()

    def _refresh_caumax_modules(self, *_):
        if self._disposed or not hasattr(self, 'maximum_button'):
            return
        category = None
        ready = self._flow_animation_available()
        self.hydraulics_button.setEnabled(ready)
        if ready:
            from .caumax_network import installed_network, outlet_class, project_network

            project = QgsProject.instance()
            layer = project_network(project)
            if layer is None:
                if self._caumax_file_layer is None:
                    self._caumax_file_layer = installed_network()
                layer = self._caumax_file_layer
            category = outlet_class(layer, self.analysis, project)
        self.maximum_button.setEnabled(category == 2)
        self.free_rational_button.setEnabled(category == 1 and self.analysis.area_m2 < 50e6)

    def _refresh_flow_animation_button(self):
        self._view3d.refresh()
        ready = self._flow_animation_available()
        self.morphology_button.setEnabled(ready)
        if self.hypsometry_widget.view_3d_button is not None:
            self.hypsometry_widget.view_3d_button.setEnabled(ready)
            self.hypsometry_widget.distribution.view_3d_button.setEnabled(ready)
        self.course_terrain_widget.set_3d_available(ready)
        self._refresh_caumax_modules()
        for dialog in (self._morphology_dialog, self._maximum_dialog):
            if dialog is not None and dialog.isVisible():
                dialog.sync()
        preparing = self._flow_animation_task is not None
        self.flow_animation_button.setEnabled(self._flow_animation_available() and not preparing)
        self.flow_animation_button.setToolTip(
            'Preparando el recorrido de las celdas hacia el cierre…' if preparing else
            'Anima el drenaje hacia el cierre de la cuenca activa. Una cota seleccionada '
            'en la curva hipsométrica limita las celdas que aportan.')

    def _open_flow_animation(self):
        if not self._flow_animation_available() or self._flow_animation_task is not None:
            return
        if self._flow_animation is not None:
            self._flow_animation.show()
            self._flow_animation.raise_()
            self._flow_animation.activateWindow()
            return
        from .flow_animation_map import FlowAnimationMap

        self._flow_animation_map = FlowAnimationMap(QgsProject.instance())
        self._flow_animation_map.apply(
            course=self._course_layers.layers if self._course_layers else {},
            outlines=self._boundary_layers.layers if self._boundary_layers else {},
            relief=self._terrain_layers.layers if self._terrain_layers else (),
            smoothed=self.smooth_check.isChecked())
        directions = Path(str(self.query.directions_path).split('|', 1)[0])
        dem = Path(str(self.query.dem_path).split('|', 1)[0])
        task = FlowAnimationTask(directions, dem, self.analysis,
                                 self.hypsometry_widget.selected_elevation_m(),
                                 self._flow_animation_finished)
        self._flow_animation_task = task
        self._refresh_flow_animation_button()
        if QgsApplication.taskManager().addTask(task) == 0:
            self._flow_animation_task = None
            self._restore_flow_animation_map()
            self._refresh_flow_animation_button()
            QMessageBox.warning(self, 'Flujo D8', 'No se pudo iniciar la preparación de la animación.')

    def _flow_animation_finished(self, task, success):
        if task is not self._flow_animation_task:
            return
        self._flow_animation_task = None
        self._refresh_flow_animation_button()
        if (not self._flow_animation_available() or task.analysis is not self.analysis
                or task.isCanceled() or task.max_elevation_m != self.hypsometry_widget.selected_elevation_m()):
            self._restore_flow_animation_map()
            return
        if not success:
            self._restore_flow_animation_map()
            QMessageBox.warning(self, 'Flujo D8', task.error or 'No se pudo preparar la animación.')
            return
        from .flow_animation_dialog import FlowAnimationDialog
        try:
            dialog = FlowAnimationDialog(self.iface.mapCanvas(), task.data, self,
                                         max_elevation_m=task.max_elevation_m)
        except (RuntimeError, ValueError) as error:
            self._restore_flow_animation_map()
            QMessageBox.warning(self, 'Flujo D8', str(error))
            return
        self._flow_animation = dialog
        dialog.finished.connect(self._flow_animation_closed)
        dialog.show()

    def _flow_animation_closed(self, _result):
        self._flow_animation = None
        self._restore_flow_animation_map()

    def _restore_flow_animation_map(self):
        view, self._flow_animation_map = self._flow_animation_map, None
        if view is not None:
            view.restore()

    def _stop_flow_animation(self):
        task, self._flow_animation_task = self._flow_animation_task, None
        if task is not None:
            task.cancel()
            self._refresh_flow_animation_button()
        dialog, self._flow_animation = self._flow_animation, None
        if dialog is not None:
            dialog.dispose()
        self._restore_flow_animation_map()

    def _update_morphometry_values(self):
        free_basin = is_free_basin_query(self.query)
        values = self.analysis.values
        if free_basin:
            use_outlet_minimum = self.hypsometry_widget.use_outlet_minimum
            values = free_morphometry_values(self.analysis, use_outlet_minimum=use_outlet_minimum)
            metrics = free_morphometry_metrics(use_outlet_minimum=use_outlet_minimum)
            if self._table_metrics is not metrics:
                for row, (previous, metric) in enumerate(zip(self._table_metrics, metrics)):
                    if previous != metric:
                        self.table.item(row, 0).setText(metric.label)
                        for column in (0, 1):
                            self.table.item(row, column).setToolTip(metric.definition)
                self._table_metrics = metrics
        for row, metric in enumerate(self._table_metrics):
            value = morphology_table_value(metric.key, values.get(metric.key),
                                           group_cell_count=free_basin, precision=metric.precision)
            self.table.item(row, 1).setText(value)
            if free_basin and metric.key == 'drainage_density':
                threshold = self.analysis.diagnostics.get('drainage_density_threshold_m2')
                label, detail = metric.label, ''
                if value != 'n.d.' and self.analysis.diagnostics.get('drainage_density_source') == DENSITY_PFAFSTETTER:
                    label = label.replace(' · ', ' [Pafstetter MITECO] · ', 1)
                    detail = (' Longitud de los recorridos D8 desde las cabeceras de la red oficial Pfafstetter '
                              'hasta el cierre, dividida por el área de la cuenca. '
                              'Cada tramo compartido se cuenta una vez.')
                elif (value != 'n.d.' and isinstance(threshold, (int, float))
                        and math.isfinite(threshold) and threshold > 0):
                    area = QLocale(QLocale.Spanish, QLocale.Spain).toString(
                        float(threshold) / 1e6, 'f', 2)
                    label = label.replace(' · ', f' [{area} km²] · ', 1)
                    detail = f' Umbral de área de inicio de corrientes aplicado {area} km².'
                detail += ' Puedes cambiarlo en Umbral inicio de cauce bajo la tabla.'
                self.table.item(row, 0).setText(label)
                for column in (0, 1):
                    self.table.item(row, column).setToolTip(metric.definition + detail)

    def _cancel_density_recovery(self):
        self._density_timer.stop()
        task, self._density_recovery_task = self._density_recovery_task, None
        self._density_edit_pending = False
        if task is not None:
            task.cancel()

    def _recover_free_drainage_density(self):
        if (self._delineation_cleared or self._density_recovery_task is not None
                or not is_free_basin_query(self.query)):
            return
        diagnostics = self.analysis.diagnostics
        manual_m2 = diagnostics.get('drainage_density_manual_m2')
        source = diagnostics.get('drainage_density_source')
        current = source in (DENSITY_PFAFSTETTER, DENSITY_RECOMMENDED)
        if 'drainage_density' not in diagnostics or (manual_m2 is None and not current):
            self._start_drainage_density(manual_m2)

    def _sync_density_controls(self):
        if self._density_manual is None:
            return
        analysis = self.analysis
        manual_m2 = analysis.diagnostics.get('drainage_density_manual_m2')
        cell_area = analysis.cell_width * analysis.cell_height
        applied = analysis.diagnostics.get('drainage_density_threshold_m2')
        value = manual_m2 if manual_m2 is not None else (
            applied if applied is not None else recommended_threshold(analysis.area_m2, cell_area))
        with QSignalBlocker(self._density_manual), QSignalBlocker(self._density_threshold):
            self._density_manual.setChecked(manual_m2 is not None)
            self._density_threshold.setRange(min(cell_area, analysis.area_m2) / 1e6,
                                             max(analysis.area_m2, value) / 1e6)
            self._density_threshold.setSingleStep(max(.01, manual_step(analysis.area_m2, cell_area) / 1e6))
            self._density_threshold.setValue(value / 1e6)
        # Conservar el umbral original cuando la cifra en km² se ha redondeado.
        self._density_display = self._density_threshold.value(), value
        self._density_threshold.setEnabled(self._density_manual.isEnabled() and manual_m2 is not None)

    def _apply_density_threshold(self):
        if (self._disposed or self.analysis is None or self._delineation_cleared
                or self._resolution_pending or self._surface_pending or not self._surface_valid
                or self._saving_project):
            return
        self._cancel_density_recovery()
        selected = None
        if self._density_manual.isChecked():
            displayed, previous = self._density_display
            value = self._density_threshold.value()
            cell_area = self.analysis.cell_width * self.analysis.cell_height
            area = self.analysis.area_m2
            selected = previous if value == displayed else min(max(value * 1e6, min(area, cell_area)), area)
        if selected != self.analysis.diagnostics.get('drainage_density_manual_m2'):
            self._start_drainage_density(selected, edited=True)
        else:
            self._update_morphometry_values()
            self._sync_density_controls()
            self._recover_free_drainage_density()

    def _start_drainage_density(self, manual_m2=None, *, edited=False):
        analysis = self.analysis
        dem_path, d8_path = self.query.dem_path, self.query.directions_path
        if not all(path and (str(path).startswith('/vsi') or Path(path).is_file())
                   for path in (dem_path, d8_path)):
            if edited:
                self._sync_density_controls()
                QMessageBox.warning(self, 'Densidad de drenaje',
                                    'Esta consulta no tiene un MDT y direcciones D8 disponibles.')
            return
        from .basin_morphology import recover_drainage_density

        def complete(error, result=None):
            if (self._disposed or self.analysis is not analysis or self._delineation_cleared
                    or self._density_recovery_task is not task):
                return
            self._density_recovery_task = None
            self._density_edit_pending = False
            if self._density_timer.isActive():
                return
            if result is None or error is not None:
                if edited:
                    self._update_morphometry_values()
                    self._sync_density_controls()
                    if error is not None and not isinstance(error, InterruptedError):
                        QMessageBox.warning(self, 'Densidad de drenaje', str(error))
                return
            density, threshold, source = result
            analysis.diagnostics.update(drainage_density=density, drainage_density_source=source)
            if threshold is None:
                analysis.diagnostics.pop('drainage_density_threshold_m2', None)
            else:
                analysis.diagnostics['drainage_density_threshold_m2'] = threshold
            if manual_m2 is None:
                analysis.diagnostics.pop('drainage_density_manual_m2', None)
            else:
                analysis.diagnostics['drainage_density_manual_m2'] = threshold
            self._update_morphometry_values()
            self._sync_density_controls()
            self.runoff_interpretation.reset(analysis)
            self._cache_variant_state()

        task = QgsTask.fromFunction('HidroCAUMAX · Calcular densidad de drenaje',
            recover_drainage_density, on_finished=complete, analysis=analysis,
            dem_path=dem_path, d8_path=d8_path, manual_m2=manual_m2)
        self._density_recovery_task = task
        self._density_edit_pending = edited
        if QgsApplication.taskManager().addTask(task) == 0:
            self._density_recovery_task = None
            self._density_edit_pending = False
            if edited:
                self._update_morphometry_values()
                self._sync_density_controls()
                QMessageBox.warning(self, 'Densidad de drenaje', 'No se pudo iniciar el cálculo.')
        elif edited:
            row = next(row for row, metric in enumerate(self._table_metrics) if metric.key == 'drainage_density')
            self.table.item(row, 1).setText('Calculando…')

    def _cancel_outlet_hypsometry_recovery(self):
        task, self._outlet_hypsometry_task = self._outlet_hypsometry_task, None
        if task is not None:
            task.cancel()

    def _recover_outlet_hypsometry(self):
        if (self._disposed or self.analysis is None or self._delineation_cleared
                or self._outlet_hypsometry_task is not None or not is_free_basin_query(self.query)):
            return
        analysis = self.analysis
        current = outlet_hypsometry(analysis)
        if current is not None and not current['approximate'] and analysis.diagnostics.get('hypsometric_curve'):
            return
        dem_path, d8_path = self.query.dem_path, self.query.directions_path
        if not all(path and (str(path).startswith('/vsi') or Path(path).is_file())
                   for path in (dem_path, d8_path)):
            return
        from .outlet_hypsometry import recover_altimetry

        def complete(error, result=None):
            if self._outlet_hypsometry_task is not task:
                return
            self._outlet_hypsometry_task = None
            if (error is not None or result is None or self._disposed
                    or self._delineation_cleared or self.analysis is not analysis):
                return
            diagnostics = analysis.diagnostics
            adjusted, observed = result
            if observed is not None and (observed['zmin_m'], observed['zmax_m']) == (analysis.z_min, analysis.z_max):
                diagnostics.setdefault('hypsometric_curve', observed)
            if adjusted is not None:
                closure = adjusted['curve']['zmin_m']
                existing = outlet_elevation(diagnostics)
                if existing is None or math.isclose(closure, existing, rel_tol=0, abs_tol=1e-6):
                    if existing is None:
                        diagnostics['main_outlet_z_m'] = closure
                    diagnostics[OUTLET_HYPSOMETRY] = adjusted
            self.hypsometry_widget.refresh_distribution()
            self._reset_morphometry_readings()
            self._update_morphometry_values()
            self._cache_variant_state()

        task = QgsTask.fromFunction('HidroCAUMAX · Hipsometría con referencia al cierre',
            recover_altimetry, on_finished=complete, analysis=analysis,
            dem_path=dem_path, d8_path=d8_path)
        self._outlet_hypsometry_task = task
        if QgsApplication.taskManager().addTask(task) == 0:
            self._outlet_hypsometry_task = None

    def _course_terrain_recovered(self, analysis, metrics, heights):
        if self._disposed or self.analysis is not analysis:
            return
        analysis.values.update(metrics)
        if is_free_basin_query(self.query):
            analysis.diagnostics.update(metrics)
        analysis.diagnostics[PROFILE_HEIGHTS] = heights
        if is_free_basin_query(self.query):
            self.hypsometry_widget.refresh_distribution()
            self._reset_morphometry_readings()
            self._recover_outlet_hypsometry()
        self._update_morphometry_values()
        self._render_interpretations()
        if is_rational_query(self.query) and {'area_km2', 'tc_h'}.intersection(metrics):
            self.active_resolution_changed.emit(
                f'{min(analysis.cell_width, analysis.cell_height):g}')

    def _clear_local_delineation(self):
        if self._disposed:
            return
        self._cancel_density_recovery()
        self._cancel_outlet_hypsometry_recovery()
        self._delineation_cleared = True
        self._block_storm_inputs()
        self.terrain_raster_panel.clear()
        for panel in self._morphometry_interpretations:
            panel.reset(None)
        self._soil_basin_controller.clear()
        self._torrentiality_controller.clear()
        self._erosivity_controller.clear()
        self._internal_po_controller.set_analysis(None)
        self._clc2000_controller.clear()
        self._igme_hydrogeology_controller.clear()
        if self._agroclimate_controller is not None:
            self._agroclimate_controller.clear()
        self._stop_flow_animation()
        self.hypsometry_widget.bind_qgis_map(None, '')
        self.hypsometry_widget.clear_contours()
        self.course_terrain_widget.unbind_map()
        self._cancel_clip_edit()
        self._close_outlet_selection()
        self._outlet_offer_pending = False
        self._saving_project = False
        self._cancel_surface()
        self._drainage_timer.stop()
        for controller in (self._resolution_controller, self._drainage_controller,
                           self._basin_hydrology_controller):
            if controller is not None:
                controller.cancel()
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
        self._resolution_pending = self._resolution_discovering = False
        self._delineation_origin = None
        self._mdt2_request = None
        self._refresh_mdt2_choice()
        self.progress.hide()
        self.resolution_progress.hide()
        if hasattr(self, 'drainage_progress'):
            self.drainage_progress.hide()
        self._remove_preview()
        for layers in (self._course_layers,self._boundary_layers,
                       self._terrain_layers,self._drainage_layers):
            if layers is not None:
                layers.remove()
        self._map_data = {}
        self._restored = False
        self._set_resolution_status_text('Delineados de la sesión retirados. Los cálculos se conservan. Puedes usar «Ajuste de punto» o elegir otra resolución para dibujar de nuevo esta cuenca.')
        self._refresh_basin_hydrology_controls()
        self._refresh_outlet_button()

    def _refresh_resolutions(self):
        self._close_outlet_selection()
        if self._resolution_controller is not None and not self._saving_project:
            self._mdt2_request = None
            self._resolution_discovering = True
            self._refresh_mdt2_choice()
            self.save_project_button.setEnabled(False)
            self._resolution_controller.discover()

    def _cache_variant_state(self):
        controller = self._resolution_controller
        key = self._active_resolution_key
        if (controller is not None and key in controller.variants and self.analysis is not None
                and self._surface_valid and not self._surface_pending):
            controller.variants[key]['analysis'] = self.analysis
            controller.variants[key]['smoothing_state'] = self.get_smoothing_state()

    def _leave_resolution(self, key):
        from .project_panels import remember_panels
        remember_panels(self)
        if key != self._active_resolution_key:
            self._stop_flow_animation()
        self._delineation_cleared = False
        self._cancel_drainage()
        self._cancel_basin_hydrology()
        self._cancel_surface()

    def _remember_delineation_origin(self):
        if self.cancel_delineation_button is None or self._delineation_origin is not None:
            return
        controller, key = self._resolution_controller, self._active_resolution_key
        variant = controller.variants.get(key) if controller is not None else None
        if variant is not None:
            self._delineation_origin = SimpleNamespace(
                key=key, variant=dict(variant), watershed=controller.watersheds.get(key), applied=False)

    def _can_cancel_delineation(self):
        origin = self._delineation_origin
        return (not self._disposed and not self._saving_project and self._resolution_controller is not None
                and (self._resolution_pending or (self._surface_pending and origin is not None and origin.applied)))

    def _refresh_cancel_delineation(self):
        if self.cancel_delineation_button is not None:
            self.cancel_delineation_button.setEnabled(self._can_cancel_delineation())

    def _cancel_mdt_delineation(self):
        if not self._can_cancel_delineation():
            return
        controller = self._resolution_controller
        origin, self._delineation_origin = self._delineation_origin, None
        self._mdt2_request = None  # An explicit cancellation must not offer a new MDT download.
        controller.cancel()
        if origin is not None and origin.applied:
            self._leave_resolution(origin.key)
            self._resolution_pending = False
            controller.variants[origin.key] = origin.variant
            if origin.watershed is not None:
                controller.watersheds[origin.key] = origin.watershed
            else:
                controller.watersheds.pop(origin.key, None)
            controller.active_key = origin.key
            was_loading, self._resolution_loading = self._resolution_loading, True
            try:
                self._resolution_result(origin.key, origin.variant['analysis'], origin.variant['query'])
            finally:
                self._resolution_loading = was_loading
        self._resolution_error('Delineado cancelado.')

    def _select_resolution(self, key, *, local_mdt2=None):
        # A later explicit resolution choice supersedes any deferred P₀ default.
        self._po_mdt_pending = None
        controller = self._resolution_controller
        if self._disposed or self._saving_project or controller is None:
            return
        if key in ('2', '1', '0.5'):
            if self.analysis is None or self._resolution_discovering:
                return
            if self._resolution_pending and controller.requested_key == key:
                return
            option = next((item for item in controller.options if item['key'] == key), {})
            regional = getattr(controller, 'can_try_automatic_mdt2',
                               getattr(controller, 'can_try_regional_mdt2', None))
            if (not local_mdt2 and not option.get('available')
                    and not (key == '2' and callable(regional) and regional() is True)):
                checked_key = (controller.requested_key if self._resolution_pending else None)
                checked = self.resolution_checkboxes.get(checked_key or self._active_resolution_key)
                if checked is not None:
                    checked.setChecked(True)
                reason = option.get('status') or f'No hay cobertura automática comprobada de MDT de {key} m.'
                local_mdt2 = (self._choose_local_mdt2(reason) if key == '2'
                              else self._choose_local_mdt2(reason, key))
                if (not local_mdt2 or self._disposed or self._saving_project
                        or self._resolution_discovering or controller is not self._resolution_controller):
                    return
            choice = self.resolution_checkboxes.get(key)
            if local_mdt2 and choice is not None:
                choice.setChecked(True)
        self._close_outlet_selection()
        # A different MDT can fail while coverage is being checked. Keep current
        # workers and layers until the replacement has been validated.
        defer_switch = key in ('2', '1', '0.5') or (key in ('500', '200', '100', '25', '5') and
                                                    is_free_basin_query(self.query))
        if not defer_switch or key == self._active_resolution_key:
            self._leave_resolution(key)
        self._cache_variant_state()
        if (key == self._active_resolution_key
                and not local_mdt2 and not controller.needs_reference_check(key)):
            if self._resolution_pending:
                self._mdt2_request = None
                controller.cancel()
                self._resolution_pending = False
                self._delineation_origin = None
                self.resolution_progress.hide()
                self.resolution_refresh_button.setEnabled(True)
                self.report_button.setEnabled(True)
                self.save_project_button.setEnabled(not self._resolution_discovering)
                self._set_export_enabled(self._smoothing_ready)
                self._set_resolution_status_text('Se mantiene el MDT activo; descarga anterior cancelada.')
            if getattr(controller, 'is_portable_variant', lambda k: False)(key):
                self._refresh_basin_hydrology_controls()
                self._resume_pending_po_reference()
            else:
                self._queue_smoothing()
            return
        if self._resolution_pending and controller.requested_key == key:
            return
        if not defer_switch:
            self._clear_interpretations()
        self._remember_delineation_origin()
        self._resolution_pending = True
        self._refresh_cancel_delineation()
        self._block_storm_inputs()
        self._suspend_morphometry(True)
        self._refresh_flow_animation_button()
        self._render_interpretations()
        self.basin_hydrology_widget.setEnabled(False)
        self.report_button.setEnabled(False)
        self.save_project_button.setEnabled(False)
        self._set_export_enabled(False)
        self.resolution_progress.show()
        self.resolution_refresh_button.setEnabled(False)
        self._mdt2_request = (key, not local_mdt2) if key in ('2', '1', '0.5') else None
        if local_mdt2:
            try:
                controller.select(key, local_mdt2=local_mdt2)
            except (OSError, ValueError) as error:
                self._resolution_error(str(error))
        else:
            controller.select(key)
        self._sync_d8_resolution_options()
        self._refresh_drainage_controls()

    def _resolution_result(self, key, analysis, query):
        if self._disposed:
            return
        request, self._mdt2_request = self._mdt2_request, None
        if not self._outlet_apply_pending:
            self._close_outlet_selection()
        previous_hydrology = self.basin_hydrology_widget.snapshot() or {}
        external_path = self.basin_hydrology_widget.external_po_path
        # The P₀ selector may move a single study between MDT500 and MDT25.
        # Carry only the numerical references, never the old rasters or statistics.
        target, self._po_comparison_target = self._po_comparison_target, None
        references = (self.basin_hydrology_widget.po_references()
                      if target == (previous_hydrology.get('po_source'), key)
                      and key != self._active_resolution_key
                      and not self._outlet_apply_pending and not self._resolution_loading else {})
        previous_quantiles = self.quantiles_widget.snapshot() or {}
        deferred_free_switch = (key in ('500', '100', '5') and is_free_basin_query(query) and self._resolution_pending
                             and key != self._active_resolution_key)
        if deferred_free_switch or (key in ('2', '1', '0.5') and request is not None):
            self._leave_resolution(key)
        # A manual outlet can replace the current resolution in the controller.
        # Do not write the previous basin/smoothing back over that new result.
        if key != self._active_resolution_key or analysis is self.analysis:
            self._cache_variant_state()
        if key != self._active_resolution_key:
            self._detach_po_views()
        controller = self._resolution_controller
        state = controller.variants[key].get('smoothing_state')
        self._drainage_state = deepcopy(state.get('drainage_state')) if state else None
        self._base_drainage_state = deepcopy((state or {}).get('base_drainage_state') or self._drainage_state)
        self.analysis, self.query = analysis, query
        self._base_geometry_wkb = bytes((state or {}).get('base_geometry_wkb', analysis.geometry_wkb))
        self._surface_valid = True
        self._active_resolution_key = key
        if self._resolution_pending and self._delineation_origin is not None:
            self._delineation_origin.applied = True
        self._resolution_pending = False
        self.resolution_refresh_button.setEnabled(True)
        self._display_analysis()
        if state:
            cached = state.get('basin_hydrology') or {}
            if (previous_hydrology.get('po_source') == 'external' and cached.get('po_source') == 'external'
                    and (cached.get('p0_result') or {}).get('source_path') != external_path):
                state = dict(state, basin_hydrology=dict(cached, p0_result=None))
            self._apply_smoothing_snapshot(state, restore_user_rainfall=False)
            if 'po_source' in previous_hydrology:
                self.basin_hydrology_widget.set_po_source(previous_hydrology['po_source'])
        else:
            self._basin_hydrology_loading = self._quantiles_loading = True
            hydrology = self.basin_hydrology_widget.snapshot()
            if previous_hydrology.get('po_source') == 'external':
                hydrology['p0_result'] = None
            hydrology.update({k:previous_hydrology[k] for k in
                ('input_period', 'input_precipitation', 'extrapolate', 'po_source', 'po_soil') if k in previous_hydrology})
            self.basin_hydrology_widget.set_analysis(self.analysis, state=hydrology)
            quantiles = self.quantiles_widget.snapshot()
            if quantiles is not None:
                quantiles.update({k:previous_quantiles[k] for k in
                    ('input_period', 'input_flow', 'extrapolate') if k in previous_quantiles})
                self.quantiles_widget.restore(quantiles)
            self._basin_hydrology_loading = self._quantiles_loading = False
            self._map_data = {}
            self._restored = False
            from .boundary_smoothing import suggested_degree
            source = QgsGeometry()
            source.fromWkb(bytes(analysis.geometry_wkb))
            try:
                degree = suggested_degree(source,analysis.cell_width,analysis.cell_height,
                                          QgsPointXY(analysis.outlet_x,analysis.outlet_y))
                self.smoothing_degree.blockSignals(True)
                self.smoothing_degree.setValue(max(1, round(degree)))
                self.smoothing_degree.blockSignals(False)
            except ValueError:
                pass
            self._update_smoothing()
        self._resolution_options(controller.options)
        self.resolution_progress.hide()
        self._cache_variant_state()
        portable = state and getattr(controller, 'is_portable_variant', lambda k: False)(key)
        if not self._resolution_loading and not portable:
            self._queue_smoothing()
        else:
            from .project_panels import restore_cached_panels
            restore_cached_panels(self)
            self._resume_pending_po_reference()
        if not self._surface_pending:
            self._delineation_origin = None
            self._refresh_cancel_delineation()
        if references:
            self.basin_hydrology_widget.restore_po_references(references)
        self._resume_outlet_selection()
        self._po_auto_preview.schedule()

    def adopt_refined_basin(self, key, analysis, source_query):
        """Reuse the panel's verified fine delineation in this rational dialog.

        Preserve this dialog's native CAUMAX flow, period and cell provenance.
        Never import a new flow estimate from the terrain-only panel.
        """
        if self._disposed or not is_rational_query(getattr(self, '_native_query', self.query)):
            return False
        controller = self._resolution_controller
        if controller is None or self.analysis is None:
            self._pending_external_basin = (key, analysis, source_query)
            return False
        try:
            # The native calculator may have rounded its display point to 0.1 m.
            if (abs(float(source_query.x) - float(controller.base_query.x)) > 0.11
                    or abs(float(source_query.y) - float(controller.base_query.y)) > 0.11
                    or source_query.crs.toWkt() != controller.base_query.crs.toWkt()):
                return False
            key = str(key)
            if key not in {item['key'] for item in controller.options}:
                return False
            if key == controller._base_key:
                # The panel shows the 500 m reference for information. Restore
                # our actual verified native rational basin; never replace it
                # with the parallel terrain controller's re-polygonization.
                if self._active_resolution_key != key:
                    return bool(controller.select(key))
                return True
            if (self._active_resolution_key == key and self.analysis is analysis):
                return True
            # Independently check that the imported high-resolution watershed
            # overlaps the actual native Rational-method 500 m reference.
            base_crs = QgsCoordinateReferenceSystem.fromWkt(controller.base_analysis.crs_wkt)
            fine_crs = QgsCoordinateReferenceSystem.fromWkt(analysis.crs_wkt)
            original = QgsGeometry()
            original.fromWkb(bytes(controller.base_analysis.geometry_wkb))
            refined = QgsGeometry()
            refined.fromWkb(bytes(analysis.geometry_wkb))
            if fine_crs != base_crs:
                refined.transform(QgsCoordinateTransform(fine_crs, base_crs,
                                                          QgsProject.instance()))
            overlap = original.intersection(refined)
            common_area = overlap.area() if not overlap.isNull() else 0
            if (original.area() <= 0 or refined.area() <= 0
                    or common_area <= .5 * original.area()
                    or common_area <= .5 * refined.area()):
                self._set_resolution_status_text(
                    'La divisoria refinada no acredita correspondencia espacial '
                    'con la cuenca racional original. Selecciona el MDT aquí para recalcular.')
                return False
            query = replace(controller.base_query, dem_path=source_query.dem_path,
                            directions_path=source_query.directions_path)
            self._cancel_basin_hydrology()
            self._cancel_drainage()
            self._cancel_surface()
            self._cache_variant_state()
            controller.variants[key] = dict(analysis=analysis, query=query,
                smoothing_state=None, metadata={'provider': 'HidroCAUMAX',
                'source': 'panel racional; pendiente de comprobación D8 frente a la base nativa'})
            # Do not pretend the raster-chain proof against the native CAUMAX
            # base was executed. An explicit later selection reruns that proof.
            controller._automatic_references.pop(key, None)
            for item in controller.options:
                if item['key'] == key:
                    item['available'] = True
                    item['status'] = 'Divisoria importada; revalidar al seleccionar de nuevo'
            self._resolution_result(key, analysis, query)
            return True
        except (AttributeError, RuntimeError, TypeError, ValueError, OSError) as error:
            self._set_resolution_status_text('No se ha podido sincronizar la cuenca: ' + str(error))
            return False

    def _resolution_metadata(self, key=None):
        controller = self._resolution_controller
        key = key or self._active_resolution_key
        if controller is None:
            return {}
        option = next((o for o in controller.options if o['key'] == key), {})
        return dict(active_key=key, label=option.get('label',''), resolution=option.get('resolution'),
                    provider=option.get('provider',''),
                    source=option.get('metadata_url') or option.get('url',''))

    def _queue_smoothing(self, *args):
        if self._smoothing_loading or self._disposed or self._saving_project:
            return
        if self.analysis is None:
            return
        self._remember_delineation_origin()
        if self._delineation_origin is not None and not self._resolution_pending:
            self._delineation_origin.applied = True
        self._stop_flow_animation()
        self._cancel_legacy_area_recovery()
        self._cancel_density_recovery()
        self._cancel_outlet_hypsometry_recovery()
        self._sync_density_controls()
        self._cancel_clip_edit()
        self._clear_interpretations()
        if self._base_geometry_wkb is None:
            self._base_geometry_wkb = bytes(self.analysis.geometry_wkb)
        self._cancel_drainage()
        self.hypsometry_widget._cancel_selection()
        self.hypsometry_widget.cancel_contours()
        self.course_terrain_widget.unbind_map()
        self.quantiles_widget.course_profile.clear()
        if self._basin_hydrology_controller is not None:
            self._basin_hydrology_controller.cancel()
        self._cancel_surface()
        self._surface_pending = True
        self._block_storm_inputs()
        self._suspend_morphometry(True)
        self._surface_requested = True
        self._surface_valid = False
        self._clear_interpretations()
        snapshot = self.basin_hydrology_widget.snapshot() or {}
        if snapshot:
            self._surface_edit_state = snapshot
            self._surface_preferences = {k:snapshot[k] for k in
                ('input_period', 'input_precipitation', 'extrapolate', 'po_source', 'po_soil') if k in snapshot}
        self._surface_flow_preferences = {k:v for k,v in (self.quantiles_widget.snapshot() or {}).items()
                                         if k in ('input_period', 'input_flow', 'extrapolate')}
        self._basin_hydrology_loading = True
        self.basin_hydrology_widget.set_analysis(None, pending_po_source=self._surface_preferences.get('po_source'))
        self._basin_hydrology_loading = False
        for widget in (self.table, self.hypsometry_widget, self.quantiles_widget):
            widget.setEnabled(False)
        self._smoothing_ready = False
        self._set_export_enabled(False)
        self._map_data = {}
        self._restored = False
        self.smoothing_degree.setEnabled(self.analysis is not None and self.smooth_check.isChecked())
        self.smoothing_status.setText('Recalculando toda la cuenca con la divisoria activa…')
        self._refresh_basin_hydrology_controls()
        self._smoothing_timer.start()

    def _update_smoothing(self):
        if self._disposed or self.analysis is None:
            return
        self._smoothing_timer.stop()
        if self._boundary_layers is None:
            from .boundary_layers import BoundaryLayers
            self._boundary_layers = BoundaryLayers()
        if self._boundary_adopt_existing:
            self._boundary_adopt_existing = False
            existing = self._boundary_layers.existing_state(self.analysis, self.query)
            if existing:
                for kind, control in (('original', self.original_check), ('suavizada', self.smooth_check)):
                    if kind in existing['visibility']:
                        control.blockSignals(True)
                        control.setChecked(existing['visibility'][kind])
                        control.blockSignals(False)
                if isinstance(existing['degree'], (int, float)):
                    self.smoothing_degree.blockSignals(True)
                    self.smoothing_degree.setValue(int(existing['degree']))
                    self.smoothing_degree.blockSignals(False)
                if self.smooth_check.isChecked():
                    self._queue_smoothing()
                    self._smoothing_timer.stop()
        self._smoothing_ready = False
        self._set_export_enabled(False)
        self.preview_geometries = {}
        self._smoothing_error = ''
        try:
            from .boundary_smoothing import smooth_boundary
            original = QgsGeometry()
            original.fromWkb(bytes(self._base_geometry_wkb or self.analysis.geometry_wkb))
            if self.original_check.isChecked():
                self.preview_geometries['original'] = QgsGeometry(original)
            if self.smooth_check.isChecked():
                self.preview_geometries['suavizada'] = smooth_boundary(
                    original, self.smoothing_degree.value(), self.analysis.cell_width,
                    self.analysis.cell_height, QgsPointXY(self.analysis.outlet_x, self.analysis.outlet_y))
            self._sync_boundary_layers()
            self._preview()
            self._show_smoothing_summary()
            if self._surface_requested:
                self._start_surface_recalculation()
        except Exception as error:
            self._smoothing_error = str(error)
            self.preview_geometries = {}
            self._remove_preview()
            if self._boundary_layers is not None:
                self._boundary_layers.set_visibility({'original': self.original_check.isChecked(), 'suavizada': False})
            self.smoothing_status.setText('No se puede aplicar este grado: ' + str(error))
            self.smoothing_status.show()
            if self._surface_requested:
                self._surface_pending = self._surface_requested = False
                self._surface_valid = False
                self._refresh_basin_hydrology_controls()

    def _cancel_surface(self):
        self._surface_generation += 1
        task, self._surface_task = self._surface_task, None
        if task is not None:
            task.cancel()
        self._smoothing_timer.stop()
        self._surface_pending = self._surface_requested = False

    def _start_surface_recalculation(self):
        from .surface_recalculation import SurfaceTask
        from .basin_hydrology import source_paths
        from .flow_quantiles import _source_paths
        self._surface_requested = False
        geometry = self.preview_geometries.get('suavizada') if self.smooth_check.isChecked() else None
        surface = bytes(geometry.asWkb()) if geometry is not None else None
        flow_query = SimpleNamespace(x=self.query.x, y=self.query.y, period=self.query.period,
            flow=self.query.flow, crs_wkt=self.query.crs.toWkt(),
            source_kind=getattr(self.query,'source_kind','caumax_raster'))
        task = SurfaceTask(self._surface_generation, self.analysis, self.query,
            surface, self.smoothing_degree.value(), dict(source_paths(self.query), external_path=self.basin_hydrology_widget.external_po_path,
                po_selection=self._surface_preferences.get('po_source','none')),
            flow_query, [] if is_rational_query(self.query) else _source_paths(self.query), self._surface_finished,
            drainage_source=deepcopy(self._base_drainage_state or self._drainage_state))
        task.update.connect(self._surface_status)
        self._surface_task = task
        QgsApplication.taskManager().addTask(task)

    def _surface_status(self, generation, text, percent):
        if self._disposed or generation != self._surface_generation:
            return
        self.smoothing_status.setText(f'{text} {percent:.0f} %')
        self.basin_hydrology_widget.set_busy(True, f'{text} {percent:.0f} %')
        self._set_resolution_status_text(f'{text} {percent:.0f} %')
        self.resolution_progress.setValue(round(percent))
        self.resolution_progress.show()

    def _surface_finished(self, task, success):
        if (self._disposed or task is not self._surface_task
                or task.generation != self._surface_generation):
            return
        self._surface_task = None
        self._surface_pending = False
        if success or not self._resolution_pending:
            self._delineation_origin = None
        if not success:
            self._surface_valid = False
            self._smoothing_error = task.error or 'Recálculo cancelado.'
            self.smoothing_status.setText('No se publican resultados parciales: ' + self._smoothing_error)
            self._set_resolution_status_text(self._smoothing_error)
            self.resolution_progress.hide()
            self._refresh_basin_hydrology_controls()
            self.basin_hydrology_widget.set_busy(False, self._smoothing_error)
            if task.trace:
                QgsMessageLog.logMessage(task.trace, 'HidroCAUMAX', Qgis.Warning)
            self._resume_outlet_selection(self._smoothing_error)
            return
        if not self._outlet_apply_pending and not self._outlet_offer_pending:
            self._close_outlet_selection()
        self.analysis = task.result['analysis']
        if self._base_drainage_state is None and self._drainage_state is not None:
            self._base_drainage_state = deepcopy(self._drainage_state)
        if task.result.get('drainage') is not None:
            self._drainage_state = task.result['drainage']
        self._surface_valid = True
        quantiles = (dict(task.result['quantiles'], **self._surface_flow_preferences)
                     if task.result.get('quantiles') is not None else None)
        self._display_analysis(quantile_snapshot=quantiles, surface_po={
            'po': task.result['p0'], 'po500': task.result.get('po_miteco'),
            'po_internal': (self._surface_edit_state or {}).get('po_internal_result')})
        self._basin_hydrology_loading = True
        state = self.basin_hydrology_widget.snapshot()
        state.update(self._surface_preferences)
        state['p0_result'], state['rainfall_results'] = task.result['p0'], task.result['rainfall']
        state['po_miteco_result'] = task.result.get('po_miteco')
        self._preserve_surface_edits(state)
        self.basin_hydrology_widget.set_analysis(self.analysis, state=state)
        self._basin_hydrology_loading = False
        for widget in (self.table, self.hypsometry_widget, self.quantiles_widget):
            widget.setEnabled(True)
        self._map_data = {}
        self._preview()
        self._show_smoothing_summary()
        self._refresh_basin_hydrology_controls()
        self._cache_variant_state()
        if self._resolution_pending:
            self._remember_delineation_origin()
        issues = []
        thresholds = []
        if task.result.get('p0') is not None:
            thresholds.append(('P₀ externo' if self._surface_preferences.get('po_source') == 'external' else 'P₀ AdrLBallesteros',task.result['p0']))
        if task.result.get('po_miteco') is not None:
            thresholds.append(('P₀ MITECO', task.result['po_miteco']))
        for label, result in thresholds + [
                (f'Pd T={period}', result) for period,result in task.result['rainfall'].items()]:
            if result.get('status') != 'ok':
                issues.append(label + (' parcial' if result.get('status') == 'partial' else ' no disponible'))
        if quantiles is not None and any(value is None for value in quantiles['flows']):
            issues.append('cuantiles CAUMAX incompletos')
        self._set_resolution_status_text(
            'Recálculo terminado con incidencias: ' + '; '.join(issues) + '.' if issues else
            f'MDT de {format_decimal(self.analysis.cell_width)} m: todos los cálculos actualizados automáticamente.')
        self.resolution_progress.hide()
        self._resume_outlet_selection()
        from .project_panels import restore_cached_panels
        restore_cached_panels(self)

    def _contour_transparency_changed(self, value):
        """Adjust the fill without changing the boundary or the cell grid."""
        self.contour_transparency.setToolTip(
            f'Transparencia del relleno de la cuenca: {value} %')
        if self._disposed or self._smoothing_loading:
            return
        if self._rubber is not None:
            try:
                self._style_basin_fill(self._analytical_raster_visible())
                self.iface.mapCanvas().viewport().update()
            except RuntimeError:
                pass
        self._map_data = {}
        self._restored = False
        if self.analysis is not None:
            self._cache_variant_state()

    def _original_contour_toggled(self, checked):
        if (self._smoothing_loading or self._disposed or self._saving_project
                or self._delineation_cleared or self.analysis is None):
            return
        if checked:
            original = QgsGeometry()
            original.fromWkb(bytes(self._base_geometry_wkb or self.analysis.geometry_wkb))
            self.preview_geometries['original'] = original
        else:
            self.preview_geometries.pop('original', None)
        if self._boundary_layers is not None:
            self._boundary_layers.set_visibility({'original': checked})
        self._map_data = {}
        self._restored = False
        self._preview()
        self._cache_variant_state()

    def _style_basin_fill(self, analytical):
        alpha = 0 if analytical else boundary_fill_alpha(self.contour_transparency.value())
        self._rubber.setFillColor(QColor(255, 35, 35, alpha))

    def _style_boundary_overlays(self, analytical):
        if self._rubber is not None:
            outline = 'original' in self.preview_geometries and self._preview_outline_visible('original')
            self._rubber.setStrokeColor(QColor(190, 0, 0, 220 if outline else 0))
            self._style_basin_fill(analytical)
        if self._grid is not None:
            self._grid.setColor(QColor(220, 0, 0, 24 if analytical else 120))
        if self._smooth is not None:
            self._smooth.setStrokeColor(QColor(0, 80, 210, 255))
            self._smooth.setFillColor(QColor(0, 80, 210, 0))

    def _default_grid_visible(self, key):
        return is_free_basin_query(self.query) or key in ('500', '100', '25')

    def _grid_visibility_changed(self, checked):
        if self._smoothing_loading or self._disposed or self.analysis is None:
            return
        key = f'{min(self.analysis.cell_width, self.analysis.cell_height):g}'
        self._grid_visibility_by_resolution[key] = bool(checked)
        self._map_data = {}
        self._restored = False
        self._preview()
        self._cache_variant_state()

    def _geometry_stats(self):
        stats = {}
        base = QgsGeometry()
        base.fromWkb(bytes(self._base_geometry_wkb or self.analysis.geometry_wkb))
        for kind, geometry in self.preview_geometries.items():
            shape = shape_metrics(geometry.area(), geometry.length())
            stats[kind] = dict(area_km2=geometry.area()/1e6, perimeter_km=geometry.length()/1000,
                               kc=shape.compactness, ic=shape.circularity,
                               delta_area_pct=100*(geometry.area()/base.area()-1),
                               delta_perimeter_pct=100*(geometry.length()/base.length()-1))
        return stats

    def _show_smoothing_summary(self):
        if is_free_basin_query(self.query):
            self.smoothing_status.clear()
            self.smoothing_status.hide()
            return
        lines = []
        flow_summary = None
        stats = self._geometry_stats()
        if 'suavizada' in stats:
            values = stats['suavizada']
            lines.append(f"Suavizada · grado {self.smoothing_degree.value():g}: "
                         f"área {format_decimal(values['area_km2'], '.3f')} km²; "
                         f"perímetro {format_decimal(values['perimeter_km'], '.3f')} km; "
                         f"Kc {format_decimal(values['kc'], '.4f')}; Ic {format_decimal(values['ic'], '.4f')}.")
            lines.append(f"Variación: área {format_decimal(values['delta_area_pct'], '+.3f')} %; "
                         f"perímetro {format_decimal(values['delta_perimeter_pct'], '+.3f')} %.")
        elif 'original' in stats:
            values = stats['original']
            summary = (f"A={format_decimal(values['area_km2'], '.2f')} km²; "
                       f"P={format_decimal(values['perimeter_km'], '.2f')} km; "
                       f"Kc={format_decimal(values['kc'], '.2f')}; Ic={format_decimal(values['ic'], '.2f')}.")
            lines.append(summary)
        flow, period = self.query.flow, self.query.period
        if lines and is_rational_query(self.query) and flow is not None and period is not None:
            flow_summary = (f"Para T={format_decimal(period, '.10g')} -> "
                            f"Qp={format_decimal(flow, '.2f')} m3/s")
            lines[0] += ' ' + flow_summary + '.'
        if self.smooth_check.isChecked():
            sigma = min(self.analysis.cell_width, self.analysis.cell_height) * self.smoothing_degree.value() / 15
            lines.append(f'Gauss gradual · escala {format_decimal(sigma)} m · sección de cierre fija.')
        if not stats:
            lines.append('Selecciona al menos una divisoria para exportarla.')
        lines.append('Original: rojo y malla de celdas.')
        if self._surface_pending:
            lines.append('Recalculando morfología, hipsometría, P₀ y Pd; espera al resultado completo.')
        elif self.analysis.diagnostics.get('analysis_surface'):
            lines.append('Morfología, hipsometría, P₀ y Pd recalculados sobre la divisoria suavizada activa.')
        if is_rational_query(self.query):
            markup = [escape(line) for line in lines]
            if flow_summary is not None:
                highlighted = ('<span style="font-weight: bold; background-color: #DDFBFF;">'
                               + escape(flow_summary) + '</span>')
                markup[0] = markup[0].replace(escape(flow_summary), highlighted, 1)
            self.smoothing_status.setText('<br>'.join(markup))
        else:
            self.smoothing_status.setText('\n'.join(lines))

    def _snapshot_hydrology_clips(self):
        """Only persist clips still tied to the active geometry and sources."""
        if self.analysis is None:
            return None
        from .basin_hydrology import basin_fingerprint
        fingerprint = basin_fingerprint(self.analysis)
        hydrology = self.basin_hydrology_widget.snapshot() or {}
        saved = {'po': None, 'pd': None}
        for kind in ('po', 'po500', 'po_internal'):
            p0 = hydrology.get(self._po_result_key(kind)) or {}
            source = str(p0.get('source_path') or '').split('|', 1)[0]
            path = getattr(self, '_' + kind + '_clip_path')
            if (path is not None and path.is_file() and source
                    and getattr(self, '_' + kind + '_clip_fingerprint') == fingerprint
                    and getattr(self, '_' + kind + '_clip_source') == source
                    and p0.get('status') in ('ok', 'partial')):
                saved[kind] = dict(path=str(path.absolute()), source_path=source,
                                   basin_fingerprint=fingerprint)
        period = self._pd_clip_period
        rain = ((hydrology.get('rainfall_results') or {}).get(str(period)) or {})
        source = str(rain.get('source_path') or '').split('|', 1)[0]
        if (self._pd_clip_path is not None and self._pd_clip_path.is_file()
                and self._pd_clip_fingerprint == fingerprint
                and period in (2, 5, 10, 25, 100, 500)
                and self._pd_clip_source and source == self._pd_clip_source
                and rain.get('status') in ('ok', 'partial')):
            saved['pd'] = dict(path=str(self._pd_clip_path.absolute()),
                               source_path=source, basin_fingerprint=fingerprint,
                               period=int(period))
        return saved if any(saved.values()) else None

    def _restore_hydrology_clips(self, state):
        """Restore existing hydrology TIFFs as visible layers, without recomputing.

        An absent, moved or replaced file is reported but never stops opening
        the rest of the portable consultation.
        """
        if self.analysis is None or self._disposed:
            return
        clips = dict(state.get('hydrology_clips') or {})
        from .basin_hydrology import basin_fingerprint, po_source_id
        from .po_clip import inspect_clipped_raster
        from .po_style import RAMP_DEFAULTS

        fingerprint = basin_fingerprint(self.analysis)
        issues = []
        if clips.get('po') and not clips.get('po500') and po_source_id(clips['po']['source_path']) == 'miteco500':
            clips['po500'] = clips.pop('po')
        for kind in ('po', 'po500', 'po_internal', 'pd'):
            if kind != 'pd' and (self._po_auto_preview.started or
                    self.basin_hydrology_widget.selected_po_source() == 'none'):
                continue
            selected = self.basin_hydrology_widget.selected_pd_period() if kind == 'pd' else None
            edited = self._crop_record(kind, selected)
            record = clips.get(kind)
            saved_style = (state.get('hydrology_clip_styles') or {}).get(kind) or {}
            preserve_existing = (not saved_style and self._clip_styles[kind] ==
                                 {'key': RAMP_DEFAULTS[kind], 'fixed_range': None})
            # A range cached in fixed mode is not the automatic range if the
            # user later cleared the setting in another resolution variant.
            saved_range = ((record or {}).get('display_range')
                           if saved_style.get('fixed_range') is None else None)
            try:
                if edited.get('edited_clip_path'):
                    edit_range = saved_range if record and record['path'] == edited['edited_clip_path'] else None
                    self._show_edited_crop(kind, edited, selected, display_range=edit_range,
                                           preserve_existing=preserve_existing)
                    continue
                if record is None:
                    continue
                path = inspect_clipped_raster(
                    record['path'], kind, record['source_path'],
                    fingerprint=fingerprint)
                period = record.get('period') if kind == 'pd' else None
                if kind == 'pd' and period != selected:
                    raise ValueError('El período seleccionado no coincide con el recorte Pd-T.')
                self._publish_restored_clip(path, kind, period, saved_range, preserve_existing)
                if kind in ('po', 'po500', 'po_internal'):
                    setattr(self, '_' + kind + '_clip_path', path)
                    setattr(self, '_' + kind + '_visible_path', path)
                    setattr(self, '_' + kind + '_clip_source', record['source_path'])
                    setattr(self, '_' + kind + '_clip_fingerprint', fingerprint)
                    self.basin_hydrology_widget.set_clip_export_available(True, kind=kind)
                else:
                    self._pd_clip_path = path
                    self._pd_visible_path = path
                    self._pd_clip_source = record['source_path']
                    self._pd_clip_fingerprint = fingerprint
                    self._pd_clip_period = period
                    self.basin_hydrology_widget.set_pd_clip_export_available(True, period)
            except (ValueError, RuntimeError, OSError) as error:
                issues.append({'po': ('P₀ externo' if self.basin_hydrology_widget.selected_po_source() == 'external' else 'P₀ AdrLBallesteros'), 'po500': 'P₀ MITECO', 'po_internal': 'P₀ interno', 'pd': 'Pd-T CEDEX'}[kind] +
                              ': ' + str(error))
        if issues:
            try:
                self.iface.messageBar().pushMessage(
                    'HidroCAUMAX', 'No se han recuperado algunos recortes: ' +
                    '; '.join(issues), level=Qgis.Warning, duration=12)
            except (RuntimeError, AttributeError):
                self.status.setText(
                    self.status.text() + '\nRecortes no recuperados: ' + '; '.join(issues))

    def _record_clip_display_ranges(self, clips):
        for kind, record in clips.items():
            if record is None:
                continue
            layer = self._active_clip_layer(kind)
            limits = (layer.customProperty('HidroCAUMAX/ramp_display_range_mm', None)
                      if layer else None)
            if limits is not None:
                record['display_range'] = list(limits)

    def _rational_project_origin(self):
        # A pinned analysis can outlive the native window that opened it.
        from qgis.PyQt import sip
        origin = self._placement_origin
        return origin if origin is not None and not sip.isdeleted(origin) else None

    def _sync_project_hidromet(self):
        origin = self._rational_project_origin()
        if origin is not None and hasattr(origin, '_hidrocaumax_hidromet'):
            self._saved_hidromet = origin._hidrocaumax_hidromet

    def get_smoothing_state(self):
        self._normalise_drainage_encoding()
        state = dict(original_checked=self.original_check.isChecked(), smooth_checked=self.smooth_check.isChecked(),
                    contour_transparency=self.contour_transparency.value(),
                    degree=self.smoothing_degree.value(),
                    base_geometry_wkb=bytes(self._base_geometry_wkb or self.analysis.geometry_wkb),
                    cell_grid_visible=self.cell_grid_check.isChecked(),
                    geometry_wkb={kind:bytes(geometry.asWkb()) for kind,geometry in self.preview_geometries.items()},
                    stats=self._geometry_stats(),
                    course_visibility=self._course_layers.visibility() if self._course_layers else {'main':True,'central':False},
                    resolution_metadata=self._resolution_metadata(), **self._map_data)
        state['hypsometric_dimensionless'] = self.hypsometry_widget.is_dimensionless()
        if is_free_basin_query(self.query):
            state['hypsometry_outlet_minimum'] = self.hypsometry_widget.use_outlet_minimum
        hypso_selection = self.hypsometry_widget.selection_state()
        state['hypsometric_selected_index'] = (
            None if is_free_basin_query(self.query) else hypso_selection['selected_index'])
        state['hypsometric_opacity'] = hypso_selection['opacity']
        state['pd_clip_period'] = self.basin_hydrology_widget.selected_pd_period()
        if self._free_flow is not None and is_free_basin_query(self.query):
            state['free_flow'] = deepcopy(self._free_flow)
        if self._free_climate is not None and self._free_climate.selection():
            state['free_climate'] = deepcopy(self._free_climate.record)
        if is_free_basin_query(self.query) and self._free_maximum is not None:
            state['free_maximum'] = deepcopy(self._free_maximum)
        if is_rational_query(self.query):
            # The imported distribution belongs to the study, not to the
            # displayed CEDEX raster, the rainfall chart or an individual MDT.
            self._sync_project_hidromet()
        if (is_rational_query(self.query) or is_free_basin_query(self.query)) and self._saved_hidromet is not None:
            state['hidromet'] = deepcopy(self._saved_hidromet)
        torrentiality = self._torrentiality_controller.snapshot()
        if torrentiality is not None:
            state['torrentiality'] = torrentiality
        erosivity = self._erosivity_controller.snapshot()
        if erosivity is not None:
            state['erosivity'] = erosivity
        if self.storm_blocks_widget is not None:
            controls = self.storm_blocks_widget.snapshot()
            if self.scs_calculation_widget is not None:
                controls['user_rainfall'] = self.scs_calculation_widget.user_rainfall_snapshot()
            state['storm_blocks'] = dict(version=1,
                controls=controls,
                inputs=None if self._storm_input_message else deepcopy(self._storm_inputs))
        clips = self._snapshot_hydrology_clips()
        if clips is not None:
            state['hydrology_clips'] = clips
        from .po_style import RAMP_DEFAULTS
        if any(style['key'] != RAMP_DEFAULTS[kind] or style['fixed_range'] is not None
               for kind, style in self._clip_styles.items()):
            state['hydrology_clip_styles'] = deepcopy(self._clip_styles)
            if self._clip_styles['po_internal'] == {'key': RAMP_DEFAULTS['po_internal'], 'fixed_range': None}:
                state['hydrology_clip_styles'].pop('po_internal')
            if clips is not None:
                self._record_clip_display_ranges(clips)
        quantiles = self.quantiles_widget.snapshot()
        if quantiles is not None:
            state['flow_quantiles'] = deepcopy(quantiles)
        if not is_rational_query(self.query):
            profile = self.quantiles_widget.course_profile.snapshot()
            if profile is not None:
                state['course_flow_profile'] = profile
        if self.analysis is not None:
            hydrology = self.basin_hydrology_widget.snapshot()
            if hydrology is not None:
                state['basin_hydrology'] = deepcopy(hydrology)
        if self._drainage_state is not None:
            drainage = deepcopy(self._drainage_state)
            if self._drainage_layers is not None:
                visibility=self._drainage_layers.visibility()
                drainage['network_visible']=bool(visibility.get('network',True))
                drainage['directions_visible']=bool(visibility.get('directions',False))
                drainage['metadata']['visible']=drainage['network_visible']
            state['drainage_state'] = drainage
        if self._base_drainage_state is not None:
            state['base_drainage_state'] = deepcopy(self._base_drainage_state)
        return state

    def _geometry(self, wkb):
        geometry = QgsGeometry()
        geometry.fromWkb(bytes(wkb))
        transform = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem.fromWkt(self.analysis.crs_wkt),
            self.iface.mapCanvas().mapSettings().destinationCrs(), QgsProject.instance(),
        )
        geometry.transform(transform)
        return geometry, transform

    def _sync_boundary_layers(self):
        """Keep real outlines independently of the temporary canvas overlays."""
        if self._delineation_cleared:
            return
        try:
            if self._boundary_layers is None:
                from .boundary_layers import BoundaryLayers
                self._boundary_layers = BoundaryLayers()
            original = QgsGeometry()
            original.fromWkb(bytes(self._base_geometry_wkb or self.analysis.geometry_wkb))
            self._boundary_layers.update(self.analysis, self.query, original,
                self.preview_geometries.get('suavizada'), degree=self.smoothing_degree.value(),
                visibility={'original': self.original_check.isChecked(), 'suavizada': self.smooth_check.isChecked()})
            if is_free_basin_query(self.query):
                from .free_basin_cleanup import tag_layer
                self._boundary_layers.set_opacity(1.)
                for layer in self._boundary_layers.layers.values():
                    tag_layer(layer, self.query)
        except Exception as error:
            self.status.setText(self.status.text() + '\nNo se ha podido conservar la divisoria como capa: ' + str(error))

    def _preview_group_visible(self):
        """A hidden result must not leave independent canvas drawings behind."""
        from .boundary_layers import OWNER_PROPERTY
        key = getattr(self._boundary_layers, 'key', None)
        if key is None:
            return True  # The first outline has not been published yet.
        tree = QgsProject.instance().layerTreeRoot()
        return any(group.customProperty(OWNER_PROPERTY) == key and group.isVisible()
                   for group in tree.findGroups(recursive=True))

    def _preview_outline_visible(self, kind):
        """Honor the outline's own checkbox without coupling it to the grid."""
        controller = self._boundary_layers
        if controller is None or controller.key is None:
            return True
        layer = controller.layers.get(kind)
        if layer is None:
            return False
        try:
            node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
            return node is not None and node.isVisible()
        except RuntimeError:
            return False

    def _analytical_raster_visible(self):
        """Read visibility only; never reorder or alter the user's layers."""
        for node in QgsProject.instance().layerTreeRoot().findLayers():
            layer = node.layer()
            if (not node.isVisible() or not isinstance(layer, QgsRasterLayer)
                    or not layer.isValid()):
                continue
            owned = (layer.customProperty('HidroCAUMAX/hydrology_clipped') in ('po', 'po500', 'po_internal', 'pd', 'k')
                     or layer.customProperty('HidroCAUMAX/hypsometry_selection_owner') == 'true')
            if owned and layer.renderer() is not None and layer.renderer().opacity() > 0:
                return True
        return False

    def _preview(self, *args):
        from .delineation_cleanup import register_overlay
        if self._disposed:
            return
        if self.analysis is not None:
            # The detailed dialog owns the drawing, even when its group is
            # hidden. Synchronize from real cell sizes, not a provisional key.
            self.active_resolution_changed.emit(
                f'{min(self.analysis.cell_width, self.analysis.cell_height):g}')
        if self._delineation_cleared or not self._preview_group_visible():
            self._remove_preview()
            # Removing the live drawing does not invalidate calculated geometry.
            self._smoothing_ready = bool(self.preview_geometries)
            self._set_export_enabled(self._smoothing_ready and self._surface_valid
                and not self._basin_hydrology_busy() and not self._resolution_pending
                and not self._saving_project)
            return
        self._remove_preview()
        self._smoothing_ready = False
        self._set_export_enabled(False)
        if self._disposed or self.analysis is None:
            return
        canvas = self.iface.mapCanvas()
        try:
            polygon, transform = self._geometry(self._base_geometry_wkb or self.analysis.geometry_wkb)
            if (is_free_basin_query(self.query)
                    or ('original' in self.preview_geometries and self._preview_outline_visible('original'))):
                self._rubber = register_overlay(canvas, QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry))
                self._rubber.setWidth(2)
                self._rubber.setToGeometry(polygon, None)
            if self.cell_grid_check.isChecked() and self.analysis.grid_wkb:
                mesh, _ = self._geometry(self.analysis.grid_wkb)
                self._grid = register_overlay(canvas, QgsRubberBand(canvas, QgsWkbTypes.LineGeometry))
                self._grid.setWidth(1)
                self._grid.setToGeometry(mesh, None)
            if 'suavizada' in self.preview_geometries and self._preview_outline_visible('suavizada'):
                smooth, _ = self._geometry(self.preview_geometries['suavizada'].asWkb())
                self._smooth = register_overlay(canvas, QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry))
                self._smooth.setWidth(3)
                self._smooth.setToGeometry(smooth, None)
            self._style_boundary_overlays(self._analytical_raster_visible())
            self._marker = register_overlay(canvas, QgsVertexMarker(canvas))
            self._marker.setCenter(transform.transform(QgsPointXY(self.analysis.outlet_x, self.analysis.outlet_y)))
            self._marker.setIconType(QgsVertexMarker.ICON_CROSS)
            self._marker.setColor(QColor(0, 70, 180))
            self._marker.setIconSize(12)
            self._marker.setPenWidth(3)
            snap = self.analysis.diagnostics.get('outlet_snap')
            if is_free_basin_query(self.query) and not snap:
                click_transform = QgsCoordinateTransform(self.query.crs,
                    canvas.mapSettings().destinationCrs(), QgsProject.instance())
                self._original_marker = register_overlay(canvas, QgsVertexMarker(canvas))
                self._original_marker.setCenter(click_transform.transform(QgsPointXY(self.query.x, self.query.y)))
                self._original_marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
                self._original_marker.setColor(QColor('#fa341c'))
                self._original_marker.setIconSize(16)
                self._original_marker.setPenWidth(3)
            if snap:
                original_point = transform.transform(QgsPointXY(snap['original_x'], snap['original_y']))
                snapped_point = transform.transform(QgsPointXY(self.analysis.outlet_x, self.analysis.outlet_y))
                if snap['distance_m'] > 1e-9:
                    self._snap_link = register_overlay(canvas, QgsRubberBand(canvas, QgsWkbTypes.LineGeometry))
                    self._snap_link.setColor(QColor(225, 120, 0, 230))
                    self._snap_link.setWidth(2)
                    self._snap_link.setLineStyle(Qt.DashLine)
                    self._snap_link.setToGeometry(QgsGeometry.fromPolylineXY([original_point, snapped_point]), None)
                self._original_marker = register_overlay(canvas, QgsVertexMarker(canvas))
                self._original_marker.setCenter(original_point)
                self._original_marker.setIconType(QgsVertexMarker.ICON_CIRCLE)
                self._original_marker.setColor(QColor(225, 120, 0))
                self._original_marker.setIconSize(12)
                self._original_marker.setPenWidth(3)
            canvas.viewport().repaint()
            self._smoothing_ready = bool(self.preview_geometries)
            self._set_export_enabled(self._smoothing_ready and self._surface_valid and not self._basin_hydrology_busy()
                                          and not self._resolution_pending and not self._saving_project)
        except Exception as error:
            self._remove_preview()
            self.status.setText(self.status.text() + '\nNo se ha podido representar la vista previa: ' + str(error))

    def _remove_preview(self):
        from .delineation_cleanup import PREVIEW_ATTRIBUTES, remove_overlay
        for name in PREVIEW_ATTRIBUTES:
            item = getattr(self, name, None)
            setattr(self, name, None)
            remove_overlay(item)

    def _report(self):
        if self.analysis is not None and not self._disposed:
            from .reports import ask_basin_pdf
            try:
                state = self._state_for_output()
                state['clip_report_ramps'] = {kind: style['key']
                                               for kind, style in self._clip_styles.items()}
                self._record_clip_display_ranges(state.get('hydrology_clips') or {})
                ask_basin_pdf(self, self.analysis, self.query, smoothing_state=state)
            except Exception as error:
                if not self._disposed:
                    QMessageBox.critical(self, 'Informe de la cuenca', str(error))

    def _set_export_enabled(self, enabled):
        """Keep green closure and basin polygon actions synchronized."""
        self.export_button.setEnabled(bool(enabled))
        self.export_closure_button.setEnabled(bool(enabled))
        self._view3d.refresh()

    def _export_green_closure(self, *args):
        if (self.analysis is None or self._disposed or not self._smoothing_ready
                or self._resolution_pending or not self._surface_valid
                or self._basin_hydrology_busy() or self._saving_project):
            return
        from .closure_layers import export_green_course_closure
        from .improved_storage import suggested_closure_shapefile
        analysis = self.analysis
        try:
            suggested = suggested_closure_shapefile()
        except OSError as error:
            QMessageBox.critical(self, 'Guardar Cierre',
                                 'No se pudo crear Capas_Generadas: ' + str(error))
            return
        destination, _ = QFileDialog.getSaveFileName(
            self, 'Exportar Cierre · cruz azul',
            str(suggested), 'Shapefile (*.shp)',
            options=QFileDialog.DontConfirmOverwrite)
        if not destination:
            return
        if not Path(destination).suffix:
            destination += '.shp'
        try:
            path, _saved = export_green_course_closure(analysis, destination)
            self.status.setText(
                'Cierre de la cruz azul exportado como punto verde: ' + str(path))
            try:
                self.iface.messageBar().pushMessage(
                    'HidroCAUMAX', 'Cierre verde guardado en disco: ' + str(path),
                    level=Qgis.Info, duration=7)
            except (AttributeError, RuntimeError):
                pass
        except Exception as error:
            QMessageBox.critical(self, 'Exportar Cierre', str(error))

    def _export(self):
        if (self.analysis is not None and not self._disposed and self._smoothing_ready
                and not self._resolution_pending and self._surface_valid and not self._basin_hydrology_busy()):
            from .smooth_export import choose_export_destination
            choose_export_destination(self, self.analysis, self.query, self.preview_geometries,
                                      self.smoothing_degree.value(),
                                      use_outlet_minimum=self.hypsometry_widget.use_outlet_minimum)

    def _state_for_output(self):
        self._close_outlet_selection()
        if self._density_edit_pending or self._density_timer.isActive():
            raise ValueError('Espera a que termine el cálculo de densidad de drenaje.')
        if self._legacy_area_task is not None:
            raise ValueError(
                'Espera a que termine la recuperación de las áreas D8 de la consulta '
                'antigua para guardar sus resultados completos.')
        if not self._surface_valid:
            raise ValueError('Espera al recálculo completo de la divisoria activa. ' + self._smoothing_error)
        if self._basin_hydrology_busy() or self._internal_po_controller.busy:
            raise ValueError('Espera a que termine el cálculo de P₀ o de precipitación media.')
        if self._drainage_timer.isActive():
            self._drainage_timer.stop()
            self._prepare_drainage()
            raise ValueError('Espera a que se actualice la red con el umbral elegido antes de guardar.')
        if self._drainage_controller is not None and self._drainage_controller.busy:
            raise ValueError('Espera a que termine la preparación de las capas hidrológicas.')
        if self._resolution_pending:
            raise ValueError('Espera a que termine el cálculo del MDT seleccionado.')
        if self._smoothing_timer.isActive():
            self._smoothing_timer.stop()
            self._update_smoothing()
        if self.analysis is None:
            raise ValueError('Todavía no hay una cuenca calculada.')
        if (self.original_check.isChecked() or self.smooth_check.isChecked()) and not self._smoothing_ready:
            raise ValueError('La divisoria actual no está disponible. ' + self._smoothing_error)
        if not self._restored or not self._map_data.get('map_png'):
            from .map_capture import capture_basin_map
            analysis, query = self.analysis, self.query
            snapshot = self.get_smoothing_state()
            captured = capture_basin_map(self.iface, analysis, query, snapshot)
            if self._disposed:
                raise InterruptedError('La consulta se cerró durante la captura del mapa.')
            current = self.get_smoothing_state()
            if (self.analysis is not analysis or self.query is not query
                    or any(current[key] != snapshot[key] for key in
                           ('original_checked','smooth_checked','degree','geometry_wkb','course_visibility','resolution_metadata','cell_grid_visible','contour_transparency'))
                    or current.get('drainage_state') != snapshot.get('drainage_state')
                    or current.get('hypsometric_dimensionless') != snapshot.get('hypsometric_dimensionless')
                    or current.get('hypsometry_outlet_minimum') != snapshot.get('hypsometry_outlet_minimum')
                    or current.get('hypsometric_selected_index') != snapshot.get('hypsometric_selected_index')
                    or current.get('hypsometric_opacity') != snapshot.get('hypsometric_opacity')):
                raise ValueError('La consulta ha cambiado durante la captura. Vuelve a generar el informe o guardar el proyecto.')
            if current.get('flow_quantiles') != snapshot.get('flow_quantiles'):
                raise ValueError('La consulta ha cambiado durante la captura. Vuelve a generar el informe o guardar el proyecto.')
            if current.get('basin_hydrology') != snapshot.get('basin_hydrology'):
                raise ValueError('La precipitación o el P₀ han cambiado durante la captura. Vuelve a guardar.')
            if any(current.get(key) != snapshot.get(key) for key in
                   ('hydrology_clip_styles', 'hydrology_clips')):
                raise ValueError('Los recortes o su escala han cambiado durante la captura. Vuelve a guardar.')
            self._map_data = captured
        # Save every currently available graph, including the longitudinal
        # Qci profile not previously included in exported consultation PDFs.
        from .report_charts import capture_available_charts
        state = self.get_smoothing_state()
        state['chart_snapshots'] = capture_available_charts(self)
        course = self.quantiles_widget.course_profile
        profile = course.snapshot() if not is_rational_query(self.query) else None
        if profile is not None:
            state['course_flow_profile'] = profile
        return state

    def save_project(self, destination):
        """Save the applied delineation, independently of other cached or available DEMs."""
        from .portable_project import save_basin
        self._internal_po_highlight.clear()
        if self._resolution_discovering or self._resolution_pending or self._saving_project:
            raise ValueError('Espera a que termine la operación en curso antes de guardar.')
        if self._delineation_cleared:
            raise ValueError('Delimita la cuenca antes de guardar el proyecto.')
        controller, key = self._resolution_controller, self._active_resolution_key
        self._saving_project = True
        try:
            state = self._state_for_output()
            if self._disposed or controller is not self._resolution_controller or key != self._active_resolution_key:
                raise ValueError('La cuenca ha cambiado durante el guardado. Vuelve a guardar.')
            resolution_state = None
            if controller is not None:
                if key != controller.active_key or key not in controller.variants:
                    raise ValueError('La resolución seleccionada aún no tiene una divisoria calculada.')
                # Use the same fresh snapshot (including charts, edits and clips) for
                # the session and its only variant. Never traverse the other grids.
                variant = dict(analysis=self.analysis, query=self.query, smoothing_state=state)
                resolution_state = dict(active_key=key, options=controller.options, variants={key: variant})
            saved = save_basin(self, destination, self.analysis, self.query, state,
                               resolution_state=resolution_state)
            if Path(destination).suffix.lower() == '.json':
                self._preserve_working_crops()
            return saved
        finally:
            self._saving_project = False

    def load_project(self, source):
        """No permitir restaurar un JSON de otro método en la ventana actual."""
        from .session_store import load_session
        from .project_session_routing import classify_session
        from types import SimpleNamespace
        from .project_files import is_portable
        bundle = None
        if is_portable(source):
            from .portable_project import unpack_project
            bundle = unpack_project(source, allow_manual=False)
        saved = bundle.saved if bundle else load_session(source)
        current = classify_session(SimpleNamespace(query=self.query))
        incoming = classify_session(saved)
        if incoming != current:
            raise ValueError('Este proyecto corresponde a otro método hidrológico. '
                             'Utiliza «Abrir proyecto» de la barra superior para '
                             'abrir su diálogo SNCZI o IC-5.2 adecuado.')
        native = self.parentWidget()
        # Independent basin windows are parented to QGIS, not to the native
        # calculator. Use the actual calculator to replace or clear an import.
        if incoming == 'rational':
            origin = self._rational_project_origin()
            if origin is not None and (saved.query.rational_context.get('small_basin')
                                       or getattr(origin, '_hidrocaumax_small_terrain', None)
                                       or 'hidromet' in saved.smoothing_state
                                       or getattr(origin, '_hidrocaumax_hidromet', None)):
                native = origin
        if (incoming == 'rational' and native is not None
                and getattr(native, 'basinCalc', None) is not None):
            raise ValueError('Hay un cálculo nativo del Método Racional activo. '
                             'Cierra esta ventana y utiliza «Abrir proyecto» '
                             'de la barra para cargar otra aplicación.')
        # A free outlet owns its grid. Like the toolbar opener, leave the
        # settings for the native CAUMAX drainage networks untouched.
        previous = bundle.apply_settings() if bundle and incoming != 'free_basin' else None
        try:
            self._restore_session(saved)
            from .project_native_restore import _is_native_dialog, _restore_native_snapshot
            if incoming != 'free_basin' and native is not None and _is_native_dialog(native, incoming):
                _restore_native_snapshot(native, saved, incoming)
            if bundle:
                bundle.restore_view(self)
        except Exception:
            if previous:
                from .project_calculation_settings import restore_settings
                restore_settings(previous)
            raise
        return saved

    def _restore_session(self, saved):
        self._portable_project_path = None
        self._clark_episode_cache = None
        self._clark_project_path = None
        self._clark_episode_dir = None
        self._project_panel_cache = {}
        self._preserve_working_crops()
        self._clear_interpretations()
        self._saving_project = False
        self._cancel_drainage()
        self._cancel_basin_hydrology()
        self._cancel_surface()
        self._surface_valid = True
        if self._drainage_controller is not None:
            self._drainage_controller.dispose()
            self._drainage_controller=None
        self._saving_project = False
        self._resolution_pending = False
        self._delineation_origin = None
        self._resolution_discovering = False
        if self._resolution_controller is not None:
            self._resolution_controller.dispose()
        task, self._task = self._task, None
        self._incoming_rational_query = None
        if task is not None:
            task.cancel()
        self._smoothing_timer.stop()
        for signal, slot in self._parent_connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._parent_connections.clear()
        self._remove_preview()
        self.analysis, self.query = saved.analysis, saved.query
        if is_rational_query(self.query):
            self._native_query = self.query
        self._delineation_cleared = False
        state = saved.smoothing_state
        if is_free_basin_query(self.query):
            use_outlet_minimum = state.get('hypsometry_outlet_minimum', True)
            with QSignalBlocker(self.hypsometry_widget):
                self.hypsometry_widget.set_outlet_minimum(use_outlet_minimum)
            if self._morphology_dialog is not None:
                self._morphology_dialog.set_outlet_minimum(use_outlet_minimum)
        self._free_maximum = deepcopy(state.get('free_maximum'))
        self._saved_hidromet = deepcopy(state.get('hidromet'))
        if is_rational_query(self.query):
            self._seed_rational_precipitation_queries(self.query, state.get('basin_hydrology'))
        self._restore_clip_styles(state)
        self._drainage_state = deepcopy(state.get('drainage_state'))
        self._base_drainage_state = deepcopy(state.get('base_drainage_state') or self._drainage_state)
        self._display_analysis(quantile_snapshot=state.get('flow_quantiles'))
        self._apply_smoothing_snapshot(state, restore_user_rainfall=False)
        self._setup_resolutions(getattr(saved,'resolution_state',None))
        if self.scs_calculation_widget is not None:
            controls = (state.get('storm_blocks') or {}).get('controls', {})
            self.scs_calculation_widget.restore_user_rainfall(controls.get('user_rainfall'))
        # Restoring a resolution binds its analysis again and cancels prior
        # workers. Recover legacy areas only after that final active binding.
        self._start_legacy_area_recovery()
        self.analysis_tabs.setCurrentIndex(0)

    def _apply_smoothing_snapshot(self, state, *, restore_user_rainfall=True):
        self._boundary_adopt_existing = False
        self._smoothing_loading = True
        self._base_geometry_wkb = bytes(state.get('base_geometry_wkb', self.analysis.geometry_wkb))
        key = f'{min(self.analysis.cell_width, self.analysis.cell_height):g}'
        visible = bool(state.get('cell_grid_visible', self._default_grid_visible(key)))
        self._grid_visibility_by_resolution[key] = visible
        self.cell_grid_check.setChecked(visible)
        self.original_check.setChecked(state['original_checked'])
        self.contour_transparency.setValue(state.get('contour_transparency', DEFAULT_BOUNDARY_TRANSPARENCY))
        self.smooth_check.setChecked(state['smooth_checked'])
        self.smoothing_degree.setValue(max(1, round(state['degree'])))
        self.hypsometry_widget.set_dimensionless(state.get('hypsometric_dimensionless',False))
        self.hypsometry_widget.restore_selection_state(
            state.get('hypsometric_selected_index'),
            state.get('hypsometric_opacity', 70))
        if is_rational_query(self.query):
            self.quantiles_widget.set_query(self.query)
        elif state.get('flow_quantiles'):
            self.quantiles_widget.restore(state['flow_quantiles'])
        if state.get('course_flow_profile') and not is_rational_query(self.query):
            self.quantiles_widget.course_profile.restore_snapshot(state['course_flow_profile'])
        self.basin_hydrology_widget.set_analysis(self.analysis, state=state.get('basin_hydrology'))
        if self._free_climate is not None:
            self._free_climate.select(state.get('free_climate'))
            self._climate_panel.refresh_context()
        if state.get('free_flow') and is_free_basin_query(self.query):
            self.set_free_flow(state['free_flow']['result'])
        self._torrentiality_controller.restore(state.get('torrentiality'))
        self._erosivity_controller.restore(state.get('erosivity'))
        storm = state.get('storm_blocks')
        controls = dict(storm['controls']) if storm is not None else {}
        user_rainfall = controls.pop('user_rainfall', None)
        if self.storm_blocks_widget is not None and storm is not None:
            self.storm_blocks_widget.restore(controls)
            # A cached MDT's saved inputs cannot replace fields currently
            # being displayed in the live CAUMAX calculation.
            if is_rational_query(self.query) and not self._storm_native_bound:
                self._storm_inputs = deepcopy(storm['inputs'])
                # Older storm snapshots stored native Fa in the Id label.
                # Correct that presentation only from the same accepted
                # native inputs; an unrelated MDT draft must stay separate.
                from .rational_storm_inputs import saved_native_runoff_context, saved_native_storm_inputs
                effective = saved_native_storm_inputs(self.query)
                runoff_context = None
                if isinstance(self._storm_inputs, dict) and all(
                        self._storm_inputs.get(key) == value for key, value in effective.items()
                        if key != 'daily_intensity_mm_h'):
                    self._storm_inputs['daily_intensity_mm_h'] = effective['daily_intensity_mm_h']
                    # Restore Po-II from this same calculation. The widget
                    # applies the selected antecedent moisture exactly once.
                    runoff_context = saved_native_runoff_context(self.query, period=effective['return_period'])
                self._storm_input_message = ''
                self.storm_blocks_widget.set_inputs(self._storm_inputs, runoff_context=runoff_context)
        if restore_user_rainfall and self.scs_calculation_widget is not None:
            self.scs_calculation_widget.restore_user_rainfall(user_rainfall)
        selected_pd = state.get('pd_clip_period', 100)
        index = self.basin_hydrology_widget.pd_period_combo.findData(selected_pd)
        if index >= 0:
            self.basin_hydrology_widget.pd_period_combo.setCurrentIndex(index)
        self._smoothing_loading = False
        self._map_data = {key:state[key] for key in ('map_png','map_caption','map_extent') if key in state}
        # A saved PNG remains the offline fallback. When the source DEM is
        # present, the next report captures its current relief style.
        self._restored = not (self._terrain_layers is not None and self._terrain_layers.layers)
        self._drainage_state = deepcopy(state.get('drainage_state'))
        self._base_drainage_state = deepcopy(state.get('base_drainage_state') or self._drainage_state)
        self._display_drainage_layers()
        self._refresh_drainage_controls()
        self.preview_geometries = {}
        for kind, wkb in state.get('geometry_wkb',{}).items():
            geometry = QgsGeometry()
            geometry.fromWkb(bytes(wkb))
            self.preview_geometries[kind] = geometry
        if (self._course_layers is not None and not self._delineation_cleared
                and (self._drainage_state is None or is_free_basin_query(self.query))):
            self._course_layers.update(self.analysis,self.query,visibility=state.get('course_visibility'))
        self._sync_boundary_layers()
        self._preview()
        self._show_smoothing_summary()
        self._restore_hydrology_clips(state)
        self._internal_po_controller.schedule()
        if (self.smooth_check.isChecked()
                and float(state['degree']) != self.smoothing_degree.value()):
            self._queue_smoothing()
        self._refresh_snczi_storm_inputs()

    def _export_consultation_layers(self):
        """Export the current closure and basin without prompting for two paths.

        The JSON consultation remains authoritative and is never rolled back
        because an optional SHP could not be written. Existing files are never
        overwritten; callers receive separate warnings for each export.
        """
        from .closure_layers import export_green_course_closure, suggested_course_closure_path
        from .smooth_export import export_previewed, _suggested_basin_destination, basin_geometry
        from qgis.core import QgsGeometry

        errors, saved = [], []
        analysis, query = self.analysis, self.query
        closure = suggested_course_closure_path(analysis)
        try:
            if closure.exists():
                errors.append('Guardar Cierre: ya existe ' + closure.name)
            else:
                export_green_course_closure(analysis, closure)
                saved.append(closure.name)
        except Exception as error:
            errors.append('Guardar Cierre: ' + str(error))

        try:
            destination = _suggested_basin_destination(analysis, query)
            # Preserve the selected original/smoothed contours when available.
            # When neither is checked, still export the unmodified basin.
            geometries = {
                kind: QgsGeometry(geometry)
                for kind, geometry in self.preview_geometries.items()
                if kind in ('original', 'suavizada') and not geometry.isNull()
            }
            if not geometries:
                geometries = {'original': basin_geometry(analysis)}
            from .smooth_export import _export_destinations
            targets = _export_destinations(geometries, destination)
            existing = [path.name for path in targets.values() if path.exists()]
            if existing:
                errors.append('Guardar Divisoria: ya existe ' + ', '.join(existing))
            else:
                export_previewed(analysis, query, geometries, destination,
                                 self.smoothing_degree.value(), add_to_project=False,
                                 use_outlet_minimum=self.hypsometry_widget.use_outlet_minimum)
                saved.extend(path.name for path in targets.values())
        except Exception as error:
            errors.append('Guardar Divisoria: ' + str(error))
        return saved, errors

    def _finish_save_consultation(self, destination):
        """Save the portable project before exporting the two default SHPs."""
        saved_path = self.save_project(destination)
        try:
            exported, errors = self._export_consultation_layers()
        except Exception as error:
            exported, errors = [], ['Exportaciones automáticas: ' + str(error)]
        if errors:
            QMessageBox.warning(
                self, 'Guardar Aplicación' if is_rational_query(self.query) else 'Guardar Consulta',
                'Consulta guardada en:\n' + str(saved_path) +
                '\n\nArchivos SHP: ' +
                (', '.join(exported) if exported else 'ninguno nuevo') +
                '\n\nIncidencias:\n' + '\n'.join(errors))
        else:
            self.status.setText(
                ('Aplicación guardada' if is_rational_query(self.query)
                 else 'Consulta guardada') +
                ' con cierre y divisoria en Capas_Generadas.')
        return saved_path

    def _choose_save_project(self, *, parent=None):
        self._close_outlet_selection()
        if self._internal_po_controller.busy:
            self.basin_hydrology_widget.set_internal_po_status(
                'Espera a que termine el cálculo del Po interno antes de guardar.')
            return
        if self._basin_hydrology_busy():
            self.basin_hydrology_widget.set_busy(True, 'Espera a que termine el cálculo antes de guardar el proyecto.')
            return
        if (self._drainage_timer.isActive()
                or (self._drainage_controller is not None and self._drainage_controller.busy)):
            if self._drainage_timer.isActive():self._prepare_drainage()
            self.drainage_status.setText('Espera a que termine la actualización de la red antes de guardar el proyecto.')
            return
        try:
            # Always use the current QGIS profile (default on the user's
            # installation), not the Python home or plugin installation path.
            if is_free_basin_query(self.query):
                from .storage_layout import results_directory
                suggested = results_directory('DelineadoCuenca', create=True) / (
                    f'Cuenca_X{self.query.x:.0f}_Y{self.query.y:.0f}_MDT{self.analysis.cell_width:g}.hidrocuenca')
            else:
                suggested = (default_application_path(self.analysis)
                             if is_rational_query(self.query)
                             else default_consultation_path())
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.critical(
                parent or self, 'Guardar Aplicación' if is_rational_query(self.query) else 'Guardar Consulta',
                'No se puede crear la carpeta de consultas de HidroCAUMAX: ' + str(error))
            return
        destination, _ = QFileDialog.getSaveFileName(
            parent or self, 'Guardar Aplicación' if is_rational_query(self.query) else 'Guardar Consulta',
            str(suggested), CONSULTATION_FILTER)
        if destination:
            try:
                effective = project_filename(destination)
                if effective != destination and Path(effective).exists():
                    answer = QMessageBox.question(parent or self, 'Guardar proyecto',
                        'Ya existe el archivo:\n' + effective + '\n¿Quieres sustituirlo?',
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                    if answer != QMessageBox.Yes:
                        return
                self._finish_save_consultation(effective)
                if not self._disposed and self._active_resolution_key:
                    self._set_resolution_status_text(
                        f'Proyecto guardado con la divisoria del MDT de {self._active_resolution_key} m.')
            except Exception as error:
                if not self._disposed:
                    QMessageBox.critical(parent or self, 'Guardar proyecto', str(error))

    def _choose_open_project(self):
        free = is_free_basin_query(self.query)
        title = 'Abrir cuenca de cierre libre' if free else (
            'Abrir Aplicación' if is_rational_query(self.query) else 'Abrir Consulta')
        try:
            folder = (results_directory('DelineadoCuenca', create=True) if free else
                      application_directory() if is_rational_query(self.query)
                      else consultation_directory())
        except OSError as error:
            QMessageBox.critical(
                self, title,
                'No se puede abrir la carpeta correspondiente de HidroCAUMAX: ' + str(error))
            return
        # *.json includes historic *.caumax.json sessions; the session's
        # source_kind is validated before any window is modified.
        if free:
            from .example_projects import choose_project_file

            source = choose_project_file(self, folder, OPEN_PROJECT_FILTER, title=title)
        else:
            source, _ = QFileDialog.getOpenFileName(self, title, str(folder), OPEN_PROJECT_FILTER)
        if source:
            try:
                self.load_project(source)
            except Exception as error:
                QMessageBox.critical(self, 'Abrir proyecto', str(error))

    def dispose(self, *args, preserve_generated_files=False):
        if self._disposed:
            return
        self._disposed = True
        if self._retain_free_analysis:
            self._retain_free_analysis = False
            QgsProject.instance().aboutToBeCleared.disconnect(self._close_free_analysis_for_project_change)
            self.setAttribute(Qt.WA_DeleteOnClose)
        self._clark_episode_cache = None
        for dialog in (self._morphology_dialog,self._maximum_dialog):
            if dialog is not None:
                dialog.stop()
                dialog.close()
        self._view3d.stop()
        if self._climate_panel is not None:
            self._climate_panel.dispose()
        if self._snczi_storm_controller is not None:
            self._snczi_storm_controller.dispose()
        if self._storm_export_controller is not None:
            self._storm_export_controller.dispose()
        if self.storm_blocks_widget is not None:
            self.storm_blocks_widget.dispose()
        if preserve_generated_files:
            # A worker may already have finalized a file whose callback is queued.
            for task in (self._po_clip_task, self._po500_clip_task, self._po_internal_clip_task, self._pd_clip_task, self._clip_edit_task):
                if task is not None:
                    task.preserve_generated_files = True
        self._soil_basin_controller.dispose(preserve_generated_files=preserve_generated_files)
        self._torrentiality_controller.dispose(preserve_generated_files=preserve_generated_files)
        self._erosivity_controller.dispose(preserve_generated_files=preserve_generated_files)
        self.terrain_raster_panel.dispose()
        for panel in self._morphometry_interpretations:
            panel.stop()
        self._po_auto_preview.dispose()
        self._po_comparison.dispose()
        self._internal_po_highlight.dispose()
        self._internal_po_controller.dispose()
        for section in self.basin_hydrology_widget.po_reference_panels.values():
            section.cancel()
        self._clc2000_controller.dispose()
        self._igme_hydrogeology_controller.dispose()
        self._vector_map_link.dispose()
        if self._agroclimate_controller is not None:
            self._agroclimate_controller.dispose()
        self._stop_flow_animation()
        for signal in self._preview_signals:
            try:
                signal.disconnect(self._preview)
            except (RuntimeError, TypeError):
                pass
        self._preview_signals = ()
        for signal in self._caumax_network_signals:
            try:
                signal.disconnect(self._refresh_caumax_modules)
            except (RuntimeError, TypeError):
                pass
        self._caumax_network_signals = ()
        self._caumax_file_layer = None
        try:
            QgsProject.instance().writeProject.disconnect(self._preserve_working_crops)
        except (RuntimeError, TypeError):
            pass
        self._cancel_legacy_area_recovery()
        self._cancel_density_recovery()
        self._cancel_outlet_hypsometry_recovery()
        self._invalidate_po_clip()
        self._invalidate_pd_clip()
        self.hypsometry_widget.dispose(preserve_generated_files=preserve_generated_files)
        self.course_terrain_widget.clear()
        self.quantiles_widget.course_profile.dispose()
        from .delineation_cleanup import unregister_dialog
        unregister_dialog(self)
        self._close_outlet_selection()
        self._placement_timer.stop()
        self._row_timer.stop()
        self._stop_analysis_scroll_restore()
        if self._qgis_window is not None:
            self._qgis_window.removeEventFilter(self)
        self._smoothing_timer.stop()
        self._cancel_surface()
        self._drainage_timer.stop()
        if self._d8_window is not None:
            self._d8_window.close()
        if self._basin_hydrology_controller is not None:
            self._basin_hydrology_controller.dispose()
        if self._drainage_controller is not None:
            self._drainage_controller.dispose()
        if self._resolution_controller is not None:
            self._resolution_controller.dispose()
        task, self._task = self._task, None
        if task is not None:
            try:
                task.cancel()
            except RuntimeError:
                pass
        self._remove_preview()
        for signal, slot in self._parent_connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._parent_connections.clear()
