"""Reversible, dialog-local access to terrain generation in Método racional.

The native calculator and installed CAUMAX files remain untouched. Coordinates
belong to the canvas CRS at entry time; a later canvas CRS change does not
reinterpret the numbers already present in the fields.
"""
from copy import deepcopy
from dataclasses import dataclass, field
from contextlib import contextmanager, nullcontext
import math
from pathlib import Path
import sys
import weakref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtGui import QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QApplication, QBoxLayout, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsCsException)

from .rational_export import (BUTTON_NAME as SAVE_BUTTON_NAME,
    ACTION_FRAME_NAME, ACTION_BUTTON_STYLE, EXPORT_OWNER_PROPERTY, application_button,
    SAVE_ACTION_ROW_NAME, compact_gea_button, _place_export_button)
from .rational_frequency import (PERIODS, _capture_ordinary_flood, use_cedex_mco, capture_frequency,
                                 frequency_for_result, rational_anchors)
from .rational_manual_dialog import (MANUAL_BUTTON_NAME, MANUAL_PROPERTY, MANUAL_STYLE,
                                      RationalManualMode)
from .caumax_bridge import ANALYSIS_BUTTON_COLORS, BASIN_ANALYSIS_ACCENT, LOGO_PATH
from .rational_basin import rational_query_with_flow, same_rational_reference
from .rational_small import terrain_for
from .hidromet_controller import active_state, estimate, install_hidromet, restore_hidromet
from .rational_value_styles import (CAPTION_COLOR, apply_rational_value_styles, rational_style_base,
                                    rational_value_weight)
from .resolution_action_style import (
    D8_ACTION_ICON, D8_ACTION_TEXT, D8_RATIONAL_TOOLTIP, style_resolution_action,
)


RATIONAL_CRS = 'EPSG:25830'  # CAUMAX's native outletPoint() is UTM 30N, never canvas CRS.
BUTTON_NAME = 'btnGenerarCapasResolucionMejoradaHidroCAUMAX'
PANEL_NAME = 'HidroCAUMAXRationalLayersContainer'
BASIN_BUTTON_NAME = 'btnCuencaHidrograficaRacionalHidroCAUMAX'
BASIN_BUTTON_STYLE = '''
QPushButton { border: 1px solid #12395F; border-radius: 3px; padding: 1px 3px; }
''' + ANALYSIS_BUTTON_COLORS + BASIN_ANALYSIS_ACCENT
_FLOW_INPUTS = ('txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtRainfall',
                'txtIntensityFactor', 'txtP0', 'txtP0Corrector', 'txtUniformity',
                'txtCorrectedRainfall', 'txtP0CorrectorReturnPeriod', 'txtRainfallCorrection')
_MORPHOLOGY_FIELDS = {'area_km2': 'txtArea', 'tc_h': 'txtConcentrationTime',
                      'tc_10_85_h': 'txtConcentrationTime'}
_MORPHOLOGY_LABELS = {'txtArea': 'label_2', 'txtConcentrationTime': 'label_7',
                      'txtI1Id': 'label_14', 'txtP0': 'label_19'}
_MORPHOLOGY_DECIMALS = 'HidroCAUMAX/morphology_display_decimals'
_TORRENTIALITY_DECIMALS = 'HidroCAUMAX/torrentiality_display_decimals'
_PRECIPITATION_DECIMALS = 'HidroCAUMAX/precipitation_display_decimals'
_PRECIPITATION_CONTEXT = '_hidrocaumax_precipitation_context'
_PRECIPITATION_SERIES = '_hidrocaumax_precipitation_series'
_MISSING = object()
_PERIOD_INDEPENDENT_EDITS = ('txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtIntensityFactor', 'txtP0')


@dataclass(frozen=True)
class RationalTerrainQuery:
    x: float
    y: float
    crs: QgsCoordinateReferenceSystem
    dem_path: str
    directions_path: str
    source_kind: str = 'rational'
    flow: float | None = None
    period: float | None = None
    cell: object = None


def _native_module(dialog):
    for cls in type(dialog).__mro__:
        if cls.__name__ == 'RationalMethodDialog' and cls.__module__.endswith('.rationalmethoddialog'):
            return sys.modules.get(cls.__module__)
    return None


def _number(text):
    text = str(text).strip().replace('\u00a0', '').replace(' ', '')
    if ',' in text:
        text = text.replace('.', '').replace(',', '.')
    try:
        value = float(text)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError('Selecciona un punto de cálculo o introduce sus coordenadas X e Y.') from error
    if not math.isfinite(value):
        raise ValueError('Las coordenadas del punto de cálculo deben ser finitas.')
    return value


def _layer_paths(dialog):
    terrain = terrain_for(dialog)
    if terrain is not None:
        return terrain.paths
    module = _native_module(dialog)
    layers = sys.modules.get(module.__name__.rsplit('.', 1)[0] + '.layers') if module is not None else None
    if layers is None or not all(hasattr(layers, name) for name in ('getLayerPath', 'MDT', 'FLOWDIRS')):
        raise ValueError('CAUMAX no expone la configuración activa del MDT y las direcciones de flujo.')
    paths = []
    for key, label in ((layers.MDT, 'MDT'), (layers.FLOWDIRS, 'direcciones de flujo')):
        try:
            raw = layers.getLayerPath(key)
            if not raw:
                raise ValueError
            path = Path(raw).expanduser()
            if not path.is_file():
                raise ValueError
        except (OSError, ValueError, TypeError, KeyError) as error:
            raise ValueError(f'No se encuentra el archivo de {label} configurado en CAUMAX.') from error
        paths.append(str(path.resolve()))
    return tuple(paths)


@dataclass
class _Binding:
    dialog: object
    container: object
    scroll: object
    error: object
    input_crs: object
    connections: list = field(default_factory=list)
    panel: object = None
    layers_dialog: object = None
    exact_point: object = None
    exact_fields: object = None
    picked_point_request: object = None
    automatic_p0_text: str | None = None
    recalculation_timer: object = None
    recalculate_parameters: bool = False
    basin_parameters_pending: bool = False
    coordinates_edited: bool = False
    period_editing: bool = False
    automatic_running: bool = False
    body_scroll: object = None
    body_host: object = None
    body_items: list = field(default_factory=list)
    native_compact_layouts: list = field(default_factory=list)
    collapsed_geometry: object = None
    auto_geometry: object = None
    fitting: bool = False
    basin_button: object = None
    d8_button: object = None
    application_button: object = None
    pending_save: object = None
    manual_button: object = None
    point_button: object = None
    manual_mode: object = None
    small: object = None
    native_height: object = None
    native_width: object = None
    native_layout_controller: object = None
    fitted_height: object = None
    fitted_width: object = None
    decimal_presentation: object = None
    intermediate_edits: object = None
    hidromet: object = None
    previous_flow: object = None
    value_presentation: object = None
    hidden_native_outline: object = None
    native_outline_visibility: object = None
    basin_display_ref: object = None
    basin_display_query: object = None
    basin_display_basis: object = None
    applied_basin_p0: tuple | None = None
    climate_adjustment: object = None
    climate_report_tooltip: object = None
    morphology_basis: object = None
    morphology_signature: tuple | None = None
    morphology_refined: bool = False
    morphology_inputs: dict = field(default_factory=dict)
    morphology_sync_queued: bool = False
    morphology_blocked: object = None
    torrentiality_inputs: dict = field(default_factory=dict)
    torrentiality_basis: object = None
    torrentiality_signature: tuple | None = None
    torrentiality_sync_queued: bool = False
    p0_inputs: dict = field(default_factory=dict)
    p0_blocked: str | None = None
    precipitation_inputs: dict = field(default_factory=dict)
    precipitation_basis: object = None
    precipitation_signature: object = None
    precipitation_sync_queued: bool = False
    precipitation_series: object = None
    precipitation_series_signature: object = None
    precipitation_reference: object = None
    rainfall_sync_key: object = None
    precipitation_blocked: object = None
    precipitation_active: object = None
    precipitation_context: object = None
    previous_precipitation_context: object = None
    precipitation_series_reader: object = None
    previous_precipitation_series_reader: object = None
    storm_sync_queued: bool = False
    p0_basis: object = None
    action_row: object = None
    basin_ready: bool = False
    parameters_validated: bool = False
    basin_stamp: object = None
    source_signature: object = None
    generation: int = 0
    calculating: set = field(default_factory=set)
    parameter_start: object = None
    flow_start: object = None
    flow_result: object = None
    pending_ordinary: object = None
    cedex_fit: object = None
    flow_signature: object = None
    query_opened: bool = False
    basin_message: str = 'Primero calcula las variables intermedias en Método racional.'


class RationalLayersBridge(QObject):
    """Own the native buttons and an independent, modeless D8-generation window."""
    def __init__(self, iface, on_basin_requested=None, on_query_started=None,
                 on_basin_refined=None, on_open_project=None):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self.on_basin_requested = on_basin_requested
        self.on_query_started = on_query_started
        self.on_basin_refined = on_basin_refined
        self.on_open_project = on_open_project
        self._running = False
        self._bindings = {}
        self._pinned_manual = set()
        # Separate studies by outlet and source files, including their revisions.
        self._external_pd = {}
        from .recommended_p0 import RecommendedP0Presentation
        self._recommended_p0 = RecommendedP0Presentation(self)
        self.timer = QTimer(self)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self.scan)

    def start(self):
        self._running = True
        self._recommended_p0.start()
        self.scan()
        if not self.timer.isActive():
            self.timer.start()

    def stop(self):
        self._running = False
        self._recommended_p0.stop()
        self._external_pd.clear()
        self.timer.stop()
        for key in tuple(self._bindings):
            self._detach(key)
        for dialog in tuple(self._pinned_manual):
            if not sip.isdeleted(dialog):
                dialog.reject()  # Emit finished even when temporarily hidden.
        self._pinned_manual.clear()

    def _canvas_crs(self):
        return QgsCoordinateReferenceSystem(self.iface.mapCanvas().mapSettings().destinationCrs())

    @staticmethod
    def _native_crs():
        return QgsCoordinateReferenceSystem(RATIONAL_CRS)

    @staticmethod
    def _fields(dialog):
        return dialog.txtX.text(), dialog.txtY.text()

    def _study_point(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            raise ValueError('El diálogo de generación de capas ya está cerrado.')
        fields = self._fields(binding.dialog)
        x, y = map(_number, fields)
        # CAUMAX original reads txtX/txtY directly as EPSG:25830 and looks up
        # BASINS / climatic data with those exact coordinates. Do not silently
        # reinterpret the same numbers using the current QGIS canvas CRS.
        crs = self._native_crs()
        if binding.exact_point is not None and binding.exact_fields == fields:
            x, y, point_crs = binding.exact_point
            if QgsCoordinateReferenceSystem(point_crs) != crs:
                raise ValueError('El punto de cierre no está en el CRS nativo EPSG:25830.')
        if not crs.isValid():
            raise ValueError('No está disponible el CRS EPSG:25830 del Método racional.')
        if -180 <= x <= 180 and -90 <= y <= 90:
            raise ValueError('CAUMAX necesita coordenadas UTM EPSG:25830 en metros, '
                             'no longitudes/latitudes en grados. Selecciona el punto en el mapa.')
        return x, y, crs

    def _context(self, binding):
        x, y, crs = self._study_point(binding)
        dem, directions = _layer_paths(binding.dialog)
        return RationalTerrainQuery(x, y, crs, dem, directions)

    def _save_point(self, binding):
        from .rational_point import save_point

        def read_point():
            if binding.manual_mode.active:
                panel = binding.manual_mode.panel
                if panel.point is None:
                    raise ValueError('Selecciona el punto de estudio en el modo manual.')
                return panel.point.x(), panel.point.y(), panel.crs
            return self._study_point(binding)

        save_point(binding.dialog, read_point)

    def start_map_selection(self, native_dialog):
        """Activate CAUMAX's existing picker without changing the current query.

        Starting the picker does not invalidate results or alter map layers.
        A completed pick triggers the native parameter and flow calculations.
        """
        binding = self._bindings.get(id(native_dialog))
        if (not self._running or binding is None or binding.calculating
                or native_dialog.property(MANUAL_PROPERTY)):
            return False
        selector = getattr(native_dialog, 'btnGetPoint', None)
        tool = getattr(native_dialog, 'tool', None)
        if (selector is None or not callable(getattr(selector, 'click', None))
                or not callable(getattr(selector, 'isEnabled', None))
                or tool is None or not hasattr(tool, 'canvasClicked')):
            return False
        try:
            if not selector.isEnabled():
                return False
            canvas = self.iface.mapCanvas()
            if canvas.mapTool() is not tool:
                selector.click()
            return canvas.mapTool() is tool
        except (AttributeError, RuntimeError, TypeError):
            return False

    def _coordinates_changed(self, binding):
        if binding.small is not None and binding.small.check.isChecked():
            binding.small.clear()
        binding.dialog._hidrocaumax_restored_terrain = None
        if getattr(binding.dialog, '_hidrocaumax_hidromet', None):
            restore_hidromet(binding.dialog, None)
            binding.intermediate_edits.sync(force=True)
        if binding.intermediate_edits is not None:
            binding.intermediate_edits.reset()
        binding.exact_point = binding.exact_fields = None
        binding.picked_point_request = None
        binding.input_crs = self._native_crs()
        binding.coordinates_edited = True
        binding.recalculation_timer.stop()
        binding.recalculate_parameters = False
        self._invalidate_basin(binding, 'Las coordenadas han cambiado. Vuelve a calcular las variables intermedias.')
        self._clear_native_flow(binding)
        self._refresh(binding)

    def _coordinates_committed(self, binding):
        if binding.coordinates_edited and not binding.picked_point_request:
            self._schedule_recalculation(binding, parameters=True)

    def _point_clicked(self, binding, point, button=Qt.LeftButton):
        if binding.dialog.property(MANUAL_PROPERTY):
            return
        try:
            x, y = float(point.x()), float(point.y())
            entered = tuple(map(_number, self._fields(binding.dialog)))
            # The native slot runs first and rounds the click to one decimal.
            if not all(math.isfinite(value) for value in (x, y)) or any(
                    abs(a-b) > .051 for a, b in zip(entered, (x, y))):
                return
            canvas_crs = self._canvas_crs()
            native_crs = self._native_crs()
            if not canvas_crs.isValid() or not native_crs.isValid():
                raise ValueError('El lienzo o el sistema EPSG:25830 no tiene un CRS válido.')
            if canvas_crs != native_crs:
                # Native CAUMAX updatePoint() writes raw canvas X/Y, while
                # outletPoint() always interprets the fields as EPSG:25830.
                native_pt = QgsCoordinateTransform(
                    canvas_crs, native_crs, QgsProject.instance()
                ).transform(QgsPointXY(x, y))
                x, y = native_pt.x(), native_pt.y()
            # Preserve the clicked cell's actual position in *both* CAUMAX
            # and the refined result: stock CAUMAX rounds to one decimal.
            # Using the rounded native fields only in CAUMAX previously made
            # its basin and HidroCAUMAX's basin use slightly different closes.
            binding.dialog.txtX.setText(f'{x:.8f}'.rstrip('0').rstrip('.'))
            binding.dialog.txtY.setText(f'{y:.8f}'.rstrip('0').rstrip('.'))
            # Use exactly what the native calculator reads.
            fields = self._fields(binding.dialog)
            actual_x, actual_y = map(_number, fields)
            binding.input_crs = native_crs
            binding.exact_point = (actual_x, actual_y, QgsCoordinateReferenceSystem(native_crs))
            binding.exact_fields = fields
            self._refresh(binding)
            if button == Qt.LeftButton and not binding.calculating:
                binding.picked_point_request = (binding.generation, fields)
                if getattr(binding.dialog.tool, 'complete', None) is None:
                    self._queue_picked_point(binding)
        except (AttributeError, RuntimeError, TypeError, ValueError, QgsCsException):
            return

    def _queue_picked_point(self, binding):
        request = binding.picked_point_request
        if request is not None:
            # The native release handler restores the dialog and normal map tool.
            QTimer.singleShot(0, lambda: self._calculate_picked_point(binding, request))

    def _calculate_picked_point(self, binding, request):
        dialog = binding.dialog
        if (not self._running or self._bindings.get(id(dialog)) is not binding
                or binding.picked_point_request is not request):
            return
        binding.picked_point_request = None
        generation, fields = request
        if binding.calculating or generation != binding.generation or fields != self._fields(dialog):
            return
        if self._selected_period(dialog) is None and not dialog.chkOrdinaryMaxFlood.isChecked():
            return
        parameters = getattr(dialog, 'btnCalculateParameters', None)
        flow = getattr(dialog, 'btnCalculate', None)
        if parameters is None or flow is None or not parameters.isEnabled():
            return
        binding.automatic_running = True
        try:
            parameters.click()
            if (self._bindings.get(id(dialog)) is not binding or binding.calculating
                    or binding.generation != generation + 1 or fields != self._fields(dialog)
                    or not binding.parameters_validated or not binding.basin_ready or not flow.isEnabled()):
                return
            if self._set_regional_corrector(binding):
                flow.click()
        except (AttributeError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, str(error))
        finally:
            binding.automatic_running = False

    def _automatic_error(self, binding, detail):
        if self._bindings.get(id(binding.dialog)) is binding:
            binding.error.setText(detail)
            binding.error.show()

    def _set_regional_corrector(self, binding):
        from .recommended_p0 import apply_recommended_mean

        dialog = binding.dialog
        corrector = dialog.txtP0Corrector
        try:
            apply_recommended_mean(dialog, point=dialog.basinCalc.pt)
        except ValueError as error:
            if corrector.text() == binding.automatic_p0_text:
                corrector.clear()
            binding.automatic_p0_text = None
            self._automatic_error(binding, f'{error} Introduce el coeficiente para calcular el caudal.')
            return False
        binding.automatic_p0_text = corrector.text()
        self._update_native_value_reference(binding, mean=corrector.text())
        return True

    @staticmethod
    def _selected_period(dialog):
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None and ordinary.isChecked():
            return None
        combo = getattr(dialog, 'comboReturnPeriod', None)
        try:
            period = float(combo.currentText().replace(',', '.')) if combo is not None else 0
        except ValueError:
            return None
        return period if 2 <= period <= 500 else None

    def _period_text_changed(self, binding):
        dialog = binding.dialog
        if binding.calculating or binding.automatic_running:
            return
        editor = dialog.comboReturnPeriod.lineEdit()
        if editor is not None and editor.isModified() and not dialog.chkOrdinaryMaxFlood.isChecked():
            if not binding.period_editing:
                # The editable combo reports each key. Never send a temporary
                # value such as 2 while the user is still typing 25.
                binding.period_editing = True
                binding.recalculation_timer.stop()
                binding.pending_save = None
                binding.application_button.setEnabled(False)
                self._clear_native_flow(binding)
                self._invalidate_flow(binding, notify=False)
            return
        self._commit_period(binding)

    def _commit_period(self, binding):
        binding.period_editing = False
        self._hydrology_changed(binding, period=True)

    def _schedule_recalculation(self, binding, *, parameters=False):
        if (binding.dialog.property(MANUAL_PROPERTY) or binding.period_editing
                or binding.automatic_running or binding.calculating
                or ((binding.morphology_blocked is not None or binding.precipitation_blocked is not None
                     or binding.p0_blocked is not None)
                    and not parameters)):
            return
        if parameters and not binding.basin_ready:
            try:
                self._study_point(binding)
            except ValueError:
                return
        binding.recalculate_parameters |= parameters
        if binding.basin_ready or binding.recalculate_parameters:
            binding.recalculation_timer.start()

    def _native_inputs_ready(self, binding):
        if (binding.morphology_blocked is not None or binding.precipitation_blocked is not None
                or binding.p0_blocked is not None):
            return False
        dialog = binding.dialog
        period = self._selected_period(dialog)
        if period is None and not dialog.chkOrdinaryMaxFlood.isChecked():
            return False
        required = ('txtArea', 'txtConcentrationTime', 'txtIntensityFactor', 'txtUniformity',
                    'txtP0', 'txtP0Corrector', 'txtRainfallCorrection')
        if period in PERIODS:
            required += ('txtCorrectedRainfall', 'txtP0CorrectorReturnPeriod')
        try:
            values = {name: float(getattr(dialog, name).text()) for name in required}
        except (AttributeError, TypeError, ValueError):
            return False
        return (all(math.isfinite(value) and value >= 0 for value in values.values())
                and values['txtArea'] > 0 and values['txtConcentrationTime'] > 0)

    def _recalculate_native(self, binding):
        dialog = binding.dialog
        if (not self._running or self._bindings.get(id(dialog)) is not binding
                or dialog.property(MANUAL_PROPERTY)
                or binding.period_editing or binding.calculating or binding.automatic_running
                or binding.picked_point_request):
            return
        binding.automatic_running = True
        try:
            if binding.basin_parameters_pending:
                # The grid or P₀ can change again during the debounce interval.
                display = self._linked_basin(binding)
                free = binding.small.source_basin() if binding.small is not None else None
                if display is None and free is None:
                    return
                if ((display is not None and not self._basin_input_matches(binding, display))
                        or getattr(display or free, '_resolution_pending', False)
                        or getattr(display or free, '_surface_pending', False)
                        or binding.morphology_blocked or binding.p0_blocked or binding.precipitation_blocked):
                    return
            if ((binding.recalculate_parameters or binding.basin_parameters_pending)
                    and not self._recalculate_native_parameters(binding)):
                return
            owner = binding.basin_display_ref
            if owner is not None:
                self._apply_linked_p0(binding, owner, refresh=True, schedule=False)
                self._apply_linked_precipitation(binding, owner, automatic=True, schedule=False)
                self._refresh_climate_rain(binding, strict=False)
            elif binding.small is not None and binding.small.source_basin() is not None:
                self._apply_linked_p0(binding, None, schedule=False)
                self._apply_linked_torrentiality(binding, None, automatic=True, schedule=False)
                if binding.p0_blocked is not None:
                    return
                if not self._apply_linked_precipitation(binding, None, automatic=True, schedule=False):
                    return
                self._refresh_climate_rain(binding, strict=False)
            else:
                self._refresh_unlinked_consulted_rainfall(binding)
            if binding.intermediate_edits is not None and binding.intermediate_edits.active:
                binding.intermediate_edits.sync(force=True)
                return
            flow = getattr(dialog, 'btnCalculate', None)
            if binding.basin_ready and flow is not None and flow.isEnabled() and self._native_inputs_ready(binding):
                flow.click()
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, 'No se pudo completar el cálculo automático. ' + str(error))
        finally:
            binding.automatic_running = False
            if binding.small is not None:
                binding.small.resume_source_refresh()

    def _recalculate_native_parameters(self, binding):
        dialog = binding.dialog
        parameters = getattr(dialog, 'btnCalculateParameters', None)
        if parameters is None or not parameters.isEnabled():
            return False
        if self._selected_period(dialog) is None and not dialog.chkOrdinaryMaxFlood.isChecked():
            return False
        try:
            if binding.small is not None and binding.small.check.isChecked():
                self._study_point(binding)
            else:
                self._context(binding)
        except ValueError:
            return False
        # CAUMAX writes its original 500 m inputs during the click. Replay the
        # current terrain and any edits through its native dependency slots.
        same_basin = binding.basin_ready
        edits = []
        if same_basin:
            names = _PERIOD_INDEPENDENT_EDITS
            if binding.basin_parameters_pending and not binding.recalculate_parameters:
                names += ('txtRainfall',)
            for name in names:
                widget = getattr(dialog, name, None)
                if getattr(widget, 'hasBeenEdited', False):
                    edits.append((widget, widget.text()))
        parameters.click()
        if not binding.basin_ready or self._bindings.get(id(dialog)) is not binding:
            return False
        # Even an unchanged series must be applied again after the native reset.
        binding.precipitation_signature = None
        for widget, value in edits:
            widget.setText(value)
            if not getattr(widget, 'hasBeenEdited', False):
                mark_as_edited = getattr(dialog, 'setTextBoxAsEdited', None)
                if callable(mark_as_edited):
                    mark_as_edited(widget)
        return same_basin or self._set_regional_corrector(binding)

    def _refresh(self, binding):
        if binding.panel is not None:
            binding.panel.refresh_context()

    @staticmethod
    def _source_signature(dialog):
        result = []
        for path in _layer_paths(dialog):
            info = Path(path).stat()
            result.append((path, info.st_size, info.st_mtime_ns))
        return tuple(result)

    @staticmethod
    def _basin_stamp(dialog):
        calculator = getattr(dialog, 'basinCalc', None)
        point = getattr(calculator, 'pt', None)
        mask = getattr(calculator, 'basinCells', None)
        geometries = getattr(calculator, 'basinGeometry', None)
        if calculator is None or point is None or mask is None or geometries is None:
            raise ValueError('Todavía no hay una cuenca calculada por Método racional.')
        x, y = float(point.x()), float(point.y())
        entered = tuple(map(_number, (dialog.txtX.text(), dialog.txtY.text())))
        if not all(math.isclose(a, b, rel_tol=0, abs_tol=1e-7) for a, b in zip(entered, (x, y))):
            raise ValueError('El punto actual no coincide con la cuenca calculada. Recalcula las variables intermedias.')
        area = float(calculator.area)
        if not math.isfinite(area) or not 0 < area <= 50e6:
            raise ValueError('La cuenca calculada debe tener una superficie positiva de hasta 50 km².')
        return (id(calculator), id(mask), id(geometries), x, y, area,
                tuple(getattr(mask, 'shape', ())), tuple(calculator.geoTransform))

    def _flow_signature(self, binding):
        dialog = binding.dialog
        fields = tuple((name, getattr(dialog, name).text()) for name in _FLOW_INPUTS
                       if callable(getattr(getattr(dialog, name, None), 'text', None)))
        period = getattr(dialog, 'comboReturnPeriod', None)
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        # Typing in the form before picking a point must not require terrain files.
        source = binding.source_signature if binding.basin_ready else None
        return (binding.generation, self._fields(dialog), source, fields,
                period.currentText() if period is not None else None,
                ordinary.isChecked() if ordinary is not None else None,
                binding.precipitation_series_signature,
                binding.climate_adjustment.signature if binding.climate_adjustment else None)

    def _notify_query_changed(self, binding):
        display = self._linked_basin(binding)
        if display is not None:
            query = binding.basin_display_query
            if query is not None:
                display.update_rational_query(rational_query_with_flow(
                    query, None, self._selected_period(binding.dialog)))
            return
        if binding.query_opened:
            binding.query_opened = False
            if self.on_query_started is not None:
                self.on_query_started(binding.dialog)

    @staticmethod
    def _clear_native_flow(binding):
        dialog = binding.dialog
        for name in ('txtResultFlow', 'txtResultReturnPeriod'):
            field = getattr(dialog, name, None)
            if field is not None:
                field.clear()
        for name in ('btnReport', 'btnFrequencyLaw', 'btnFitInfo'):
            control = getattr(dialog, name, None)
            if control is not None:
                control.setEnabled(False)

    @staticmethod
    def _capture_flow_inputs(binding, accepted):
        from .rational_basin import capture_effective_inputs, capture_effective_input_edits
        inputs = capture_effective_inputs(binding.dialog)
        if inputs is not None:
            edits = capture_effective_input_edits(binding.dialog)
            # CAUMAX also sets hasBeenEdited after an automatic CEDEX transfer.
            # Explicit editor input takes precedence, even for an identical Pd.
            owned = binding.precipitation_inputs.get('txtRainfall', {}).get('owned', False)
            overridden = 'pd' in getattr(binding.intermediate_edits, 'overrides', {})
            manual = overridden or bool(active_state(binding.dialog)) or ('txtRainfall' in edits and not owned)
            accepted.update(inputs=inputs, input_edits=edits,
                            manual_rainfall=inputs['txtRainfall'] is not None and manual)
        return inputs

    @staticmethod
    def _store_frequency(accepted, frequency):
        if frequency is None:
            return
        points = {point.period: point for point in frequency.points}
        accepted['frequency'] = {
            'flows': [points[p].flow for p in PERIODS],
            'maximum_period': 25 if accepted['period'] <= 25 and
            points[100].origin == 'No aplicable' else 500,
            'accepted_ordinary': frequency.accepted_ordinary,
        }
        ordinary = frequency.ordinary_flood
        if ordinary is not None:
            accepted['frequency']['ordinary_flood'] = dict(period=ordinary.period, flow=ordinary.flow)

    def _reference_rainfall(self, binding):
        """Original CEDEX series of the active basin, before any Pd overrides."""
        basis = binding.precipitation_basis or binding.rainfall_sync_key
        if (binding.precipitation_reference is not None and binding.basin_ready
                and basis is not None and basis[0] == self._display_basis(binding)):
            return binding.precipitation_reference
        if binding.precipitation_active is not None:
            return binding.precipitation_active[1]
        return getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None)

    def _reference_flows(self, binding, accepted, *, edited=None):
        """Keep the original CEDEX anchors separate from the authoritative Qp."""
        snapshot = accepted.get('frequency')
        if not snapshot or not (self._external_series(binding) or accepted.get('manual_rainfall')):
            return ()
        rain = self._reference_rainfall(binding)
        # A saved Qp is valid only for the external Pd that produced it.
        external = self._study_rainfall(binding) if active_state(binding.dialog) else self._external_series(binding)
        snapshot['external_pd'] = [external.get(p) for p in PERIODS]
        snapshot['cedex_flows'] = [None] * len(PERIODS)
        if not rain:
            return ()
        try:
            if edited is not None and 'ccc' in binding.intermediate_edits.overrides:
                from .rational_climate import corrected_precipitation
                factor = 1. + edited.values['ccc'] / 100.
                rain = {p: corrected_precipitation(v, 1., factor)
                        for p, v in rain.items() if v is not None}
            elif binding.climate_adjustment is not None and binding.climate_adjustment.selection is not None:
                rain = binding.climate_adjustment.scaled_series(rain)
            reference = rational_anchors(binding.dialog, rain, inputs=accepted.get('inputs') if edited else None)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError):
            return ()
        snapshot['cedex_flows'] = [reference[p].flow if p <= snapshot['maximum_period'] else None
                                   for p in PERIODS]
        return tuple(reference.values())

    def _finalize_ordinary(self, binding, accepted, anchors):
        if anchors:
            # The CEDEX fit is invariant across edits of the external Pd series.
            key = (binding.basin_stamp, binding.source_signature, anchors)
            if binding.cedex_fit is None or binding.cedex_fit[0] != key:
                ordinary = _capture_ordinary_flood(binding.dialog, anchors, None, None, fitted=False)
                binding.cedex_fit = key, ordinary
            ordinary = binding.cedex_fit[1]
            if ordinary is not None and ordinary.period <= accepted['frequency']['maximum_period']:
                accepted['frequency']['cedex_ordinary_flood'] = dict(period=ordinary.period, flow=ordinary.flow)
        # Resolve the regional MCO before the same accepted result is published
        # to the basin header and its saved application, even without a CEDEX fit.
        if use_cedex_mco(accepted):
            binding.dialog.txtResultFlow.setText(f"{accepted['flow']:.2f}")

    def _edited_frequency(self, binding, accepted, result):
        """Use the accepted event and the active basin's own supporting Pd values."""
        try:
            if 'ccc' in binding.intermediate_edits.overrides:
                from .rational_climate import corrected_precipitation
                rain = self._study_rainfall(binding)
                if rain is None:
                    rain = binding.dialog.basinCalc.rain
                factor = 1. + result.values['ccc'] / 100.
                rain = {p: corrected_precipitation(v, 1., factor) for p, v in rain.items()
                        if v is not None}
            else:
                rain = self._climate_frequency_series(binding)
            frequency = frequency_for_result(
                binding.dialog, accepted['period'], accepted['flow'],
                rainfall=rain, inputs=accepted['inputs'])
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError, ArithmeticError):
            return
        self._store_frequency(accepted, frequency)
        reference = self._reference_flows(binding, accepted, edited=result)
        if frequency.accepted_ordinary:
            self._finalize_ordinary(binding, accepted, reference)
            return
        # A native GEV fit is expensive. Keep the table live while typing and
        # fit only the last edit, or immediately when opening the analysis.
        binding.pending_ordinary = (accepted, frequency, reference)
        if self._linked_basin(binding) is not None:
            QTimer.singleShot(450, lambda: self._finish_edited_ordinary(binding, accepted))

    def _finish_edited_ordinary(self, binding, accepted):
        pending = binding.pending_ordinary
        if (pending is None or pending[0] is not accepted or binding.flow_result is not accepted
                or not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or sip.isdeleted(binding.dialog) or binding.calculating or not binding.basin_ready
                or binding.flow_signature != self._flow_signature(binding)):
            return
        binding.pending_ordinary = None
        anchors = [point for point in pending[1].points if point.period in PERIODS]
        if not any(pd is not None for pd in accepted['frequency'].get('external_pd', ())):
            ordinary = _capture_ordinary_flood(binding.dialog, anchors, accepted['period'],
                                               accepted['flow'], fitted=False)
            if ordinary is not None:
                accepted['frequency']['ordinary_flood'] = dict(period=ordinary.period, flow=ordinary.flow)
        self._finalize_ordinary(binding, accepted, pending[2])
        if 'ordinary_flood' in accepted['frequency'] or 'cedex_ordinary_flood' in accepted['frequency']:
            self._publish_linked_query(binding)

    def _intermediates_changed(self, binding, result):
        """Apply an explicit edit without running CAUMAX over the edited cells."""
        dialog = binding.dialog
        if binding.calculating or binding.period_editing:
            return
        binding.pending_ordinary = None
        controls = [getattr(dialog, name, None) for name in
                    ('btnReport', 'btnFrequencyLaw', 'btnFitInfo')]
        controls = [button for button in controls if button is not None]
        if binding.value_presentation is not None:
            binding.value_presentation.sync()
        if result is None:
            previous, binding.previous_flow = binding.previous_flow, None
            self._clear_native_flow(binding)
            binding.flow_result = binding.flow_signature = None
            if previous is not None and previous[0] == self._flow_signature(binding):
                _, flow, period, accepted, enabled = previous
                dialog.txtResultFlow.setText(flow)
                dialog.txtResultReturnPeriod.setText(period)
                binding.flow_result = accepted
                binding.flow_signature = previous[0] if accepted is not None else None
                for button, state in zip(controls, enabled):
                    button.setEnabled(state)
                if not flow and binding.basin_ready:
                    self._schedule_recalculation(binding)
            elif binding.basin_ready:
                self._schedule_recalculation(binding)
        else:
            if binding.previous_flow is None:
                binding.previous_flow = (
                    self._flow_signature(binding), dialog.txtResultFlow.text(),
                    dialog.txtResultReturnPeriod.text(), binding.flow_result,
                    [button.isEnabled() for button in controls])
            # CAUMAX's PDF and fit read the unedited native basin directly.
            for button in controls:
                button.setEnabled(False)
            binding.flow_result = binding.flow_signature = None
            valid = (result.flow is not None and not binding.recalculate_parameters
                     and not binding.basin_parameters_pending
                     and binding.morphology_blocked is None and binding.precipitation_blocked is None
                     and binding.p0_blocked is None)
            dialog.txtResultFlow.setText(f'{result.flow:.2f}' if valid else '')
            if not dialog.chkOrdinaryMaxFlood.isChecked():
                dialog.txtResultReturnPeriod.setText(f'{result.period:g}' if valid else '')
            if valid and binding.basin_ready:
                accepted = dict(flow=float(dialog.txtResultFlow.text()), period=result.period)
                if self._capture_flow_inputs(binding, accepted) is not None:
                    self._edited_frequency(binding, accepted, result)
                climate = binding.climate_adjustment
                if climate.selection is not None and 'ccc' not in binding.intermediate_edits.overrides:
                    accepted['climate_change'] = dict(climate.selection)
                binding.flow_result = accepted
                binding.flow_signature = self._flow_signature(binding)
        self._publish_linked_query(binding)
        self._queue_linked_storm_inputs(binding)

    def _invalidate_flow(self, binding, *, notify=True):
        binding.pending_ordinary = None
        binding.flow_result = binding.flow_signature = None
        sections = getattr(getattr(binding, 'native_layout_controller', None), 'sections', None)
        if sections is not None:
            sections.set_interpolated_result(None)
        if notify:
            self._notify_query_changed(binding)

    def _invalidate_basin(self, binding, message, *, keep_climate=False):
        self._set_consulted_rainfall(binding, None)
        if not keep_climate:
            self._reset_climate(binding)
        binding.basin_parameters_pending = False
        binding.basin_ready = binding.parameters_validated = False
        self._unblock_p0(binding)
        binding.basin_stamp = binding.source_signature = None
        binding.pending_save = None
        binding.generation += 1
        binding.basin_message = message
        self._invalidate_flow(binding)
        if binding.basin_button is not None:
            if binding.dialog.property(MANUAL_PROPERTY):
                self._sync_basin(binding)
            else:
                binding.basin_button.setEnabled(False)
                binding.basin_button.setToolTip(message)
                binding.application_button.setEnabled(False)
        if binding.d8_button is not None:
            binding.d8_button.setEnabled(False)
            binding.d8_button.setToolTip(message)

    def _hydrology_changed(self, binding, *, period=False, basin_parameters=False):
        if not binding.calculating and not binding.automatic_running:
            # Keep the request while waiting for P₀ or Pd. Unlike a period
            # change, it must not prevent the pending rainfall from arriving.
            if basin_parameters and not binding.dialog.property(MANUAL_PROPERTY):
                binding.basin_parameters_pending = True
            if binding.period_editing:
                return
            if period:
                self._select_external_pd(binding)
                self._set_consulted_rainfall(binding, None)
            self._sync_climate_context(binding)
            if not period and binding.basin_ready:
                self._refresh_climate_rain(binding, strict=False)
            if binding.basin_ready or binding.flow_result is not None:
                self._clear_native_flow(binding)
            self._invalidate_flow(binding)
            self._sync_basin(binding)
            if period:
                self._refresh_unlinked_consulted_rainfall(binding)
                if self._selected_period(binding.dialog) is not None or binding.dialog.chkOrdinaryMaxFlood.isChecked():
                    self._schedule_recalculation(binding, parameters=True)
                else:
                    binding.recalculation_timer.stop()
            elif binding.basin_ready or binding.recalculate_parameters:
                self._schedule_recalculation(binding)
            edits = binding.intermediate_edits
            if edits is not None and (edits.active or edits.result is not None):
                if period and binding.dialog.chkOrdinaryMaxFlood.isChecked():
                    edits.reset()
                else:
                    edits.sync(force=True)
            if period:
                self._refresh_restored_station(binding)

    def _accept_parameters(self, binding, *, observed):
        button = getattr(binding.dialog, 'btnCalculate', None)
        if button is None or not button.isEnabled():
            raise ValueError('Primero completa el cálculo de variables intermedias en Método racional.')
        binding.basin_stamp = self._basin_stamp(binding.dialog)
        binding.source_signature = self._source_signature(binding.dialog)
        binding.basin_ready = True
        binding.parameters_validated = observed
        self._select_external_pd(binding)
        self._update_native_value_reference(binding)
        if (binding.morphology_blocked is not None
                and binding.morphology_blocked[3] != self._display_basis(binding)):
            self._unblock_morphology(binding)
        binding.basin_message = ('Abrir la cuenca delineada por Método racional. '
                                 'El caudal queda pendiente hasta completar su cálculo.')
        self._refresh_unlinked_consulted_rainfall(binding)

    def _update_native_value_reference(self, binding, *, mean=None):
        presentation = binding.value_presentation
        if presentation is None or not binding.basin_ready or binding.basin_stamp is None:
            return
        dialog = binding.dialog
        rain = getattr(getattr(dialog, 'basinCalc', None), 'rain', None)
        if isinstance(rain, dict):
            presentation.set_rainfall_references(rain)
        identity = self._display_basis(binding)
        corrector = getattr(dialog, 'txtP0Corrector', None)
        if (mean is None and not presentation.has_native_mean(identity)
                and corrector is not None and not getattr(corrector, 'hasBeenEdited', False)):
            mean = corrector.text()
        p0 = getattr(getattr(dialog, 'basinCalc', None), 'p0', None)
        if p0 is None:
            original = getattr(dialog, 'txtP0', None)
            p0 = self._native_input_reference(binding, 'txtP0', original.text() if original is not None else '')
        period_corrector = getattr(dialog, 'txtP0CorrectorReturnPeriod', None)
        presentation.accept_native_reference(
            identity=identity, p0=p0, mean_corrector=mean, period=self._selected_period(dialog),
            period_corrector=period_corrector.text() if period_corrector is not None else None)

    def _sync_basin(self, binding):
        if binding.dialog.property(MANUAL_PROPERTY):
            binding.application_button.setEnabled(True)
            binding.point_button.setEnabled(True)
            binding.d8_button.setEnabled(False)
            binding.basin_button.setEnabled(True)
            binding.basin_button.setToolTip(
                'Consultar caudales, lluvias, umbral Po, aguacero y datos agroclimáticos en Modo Manual.')
            binding.error.hide()
            return
        if binding.period_editing:
            return
        self._queue_linked_storm_inputs(binding)
        if binding.calculating:
            binding.basin_button.setEnabled(False)
            binding.application_button.setEnabled(False)
            binding.d8_button.setEnabled(False)
            return
        if binding.basin_ready:
            try:
                if (self._source_signature(binding.dialog) != binding.source_signature
                        or self._basin_stamp(binding.dialog) != binding.basin_stamp):
                    raise ValueError('La cuenca o las capas de cálculo han cambiado. Recalcula las variables intermedias.')
                self._sync_climate_context(binding)
                if binding.flow_result is not None and self._flow_signature(binding) != binding.flow_signature:
                    self._invalidate_flow(binding)
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
                self._invalidate_basin(binding, str(error))
        binding.basin_button.setEnabled(binding.basin_ready and self.on_basin_requested is not None)
        source = binding.small.source_basin() if binding.small is not None else None
        binding.basin_button.setToolTip(
            'Volver a la cuenca delineada. Se cerrará el formulario modal del Método racional.'
            if source is not None and binding.basin_ready else binding.basin_message)
        display = self._linked_basin(binding)
        pending = display is not None and (
            getattr(display, '_resolution_pending', False) or getattr(display, '_saving_project', False))
        binding.application_button.setEnabled(
            binding.basin_button.isEnabled() and not pending and binding.pending_save is None)
        binding.d8_button.setEnabled(binding.basin_ready and not pending)
        binding.d8_button.setToolTip(
            'Espera a que termine la actualización de la cuenca.' if pending else
            D8_RATIONAL_TOOLTIP if binding.basin_ready else binding.basin_message)

    def calculation_started(self, dialog, stage):
        """Receive the reversible native-calculation observer's start signal."""
        binding = self._bindings.get(id(dialog))
        if binding is None or not self._running:
            return
        binding.recalculation_timer.stop()
        binding.recalculate_parameters = False
        if stage == 'parameters':
            self._invalidate_basin(binding, 'Calculando las variables intermedias de la cuenca…',
                                   keep_climate=binding.automatic_running and binding.basin_parameters_pending)
            try:
                binding.parameter_start = (binding.generation, self._fields(dialog), self._source_signature(dialog))
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                binding.parameter_start = None
        elif stage == 'flow':
            self._invalidate_flow(binding)
            try:
                self._sync_basin(binding)
                binding.flow_start = self._flow_signature(binding) if binding.basin_ready else None
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                binding.flow_start = None
        else:
            return
        binding.calculating.add(stage)
        binding.basin_button.setEnabled(bool(binding.dialog.property(MANUAL_PROPERTY)))
        binding.d8_button.setEnabled(False)

    def calculation_finished(self, dialog, stage, event):
        binding = self._bindings.get(id(dialog))
        if binding is None or not self._running:
            return
        binding.calculating.discard(stage)
        try:
            if stage == 'parameters':
                current = (binding.generation, self._fields(dialog), self._source_signature(dialog))
                if (event.get('completed') and event.get('ready_writes')
                        and event['ready_writes'][-1] is True and current == binding.parameter_start):
                    self._accept_parameters(binding, observed=True)
                    if not binding.automatic_running:
                        # Explicit native parameter calculation starts from
                        # its own fields. An automatic refresh keeps
                        # the edited values and their restore ownership.
                        self._clear_linked_morphology(binding)
                        self._clear_linked_torrentiality(binding)
                        self._clear_linked_p0(binding)
                        self._clear_linked_precipitation(binding)
                    binding.coordinates_edited = False
                    binding.error.hide()
                else:
                    detail = event.get('failure_reason')
                    message = (str(detail) if detail else
                               'El cálculo de variables intermedias no se ha completado. '
                               'Vuelve a calcularlo.')
                    self._invalidate_basin(binding, message)
                    if detail:
                        binding.error.setText(message)
                        binding.error.show()
                binding.parameter_start = None
            elif stage == 'flow':
                signature = self._flow_signature(binding)
                flow_writes, period_writes = event.get('flow_writes', []), event.get('period_writes', [])
                if (binding.basin_ready and event.get('completed') and flow_writes and period_writes
                        and signature == binding.flow_start
                        and str(flow_writes[-1]) == dialog.txtResultFlow.text()
                        and str(period_writes[-1]) == dialog.txtResultReturnPeriod.text()):
                    flow, period = _number(flow_writes[-1]), _number(period_writes[-1])
                    if flow >= 0 and 1 < period <= 500:
                        binding.flow_result = dict(flow=flow, period=period)
                        effective = self._capture_flow_inputs(binding, binding.flow_result)
                        if effective is not None and binding.value_presentation is not None:
                            binding.flow_result['corrected_p0_reference'] = (
                                binding.value_presentation.corrected_p0_reference)
                        binding.flow_signature = signature
                        climate = binding.climate_adjustment
                        if climate is not None and climate.selection is not None:
                            binding.flow_result['climate_change'] = dict(climate.selection)
                        try:
                            external = self._external_series(binding)
                            if external and dialog.chkOrdinaryMaxFlood.isChecked():
                                # The native MCO fit used only CEDEX. Recalculate
                                # the direct Qp from each period's own Pd.
                                event = dict(event, supporting_flows=())
                            frequency = capture_frequency(
                                dialog, event, include_ordinary=not external,
                                rainfall=self._climate_frequency_series(binding))
                        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                            frequency = None
                        self._store_frequency(binding.flow_result, frequency)
                        reference = self._reference_flows(binding, binding.flow_result)
                        self._finalize_ordinary(binding, binding.flow_result, reference)
                        binding.error.hide()
                binding.flow_start = None
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            if stage == 'parameters':
                self._invalidate_basin(binding, str(error))
            else:
                self._invalidate_flow(binding)
        self._sync_basin(binding)
        self._guard_climate_report(binding)
        if binding.intermediate_edits is not None and binding.intermediate_edits.active:
            binding.intermediate_edits.sync(force=True)
        # CAUMAX blocks textChanged on I1/Id and intensity during calculation.
        # Refresh both the comma overlay and the rainfall derived from I and Tc.
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if binding.native_layout_controller is not None:
            sections = binding.native_layout_controller.sections
            sections.refresh_derived_rainfall()
            accepted = binding.flow_result
            if accepted is not None:
                selected = self._selected_period(dialog)
                sections.set_interpolated_result(accepted['period'] if selected not in PERIODS else None)
            else:
                sections.set_interpolated_result(None)
        if binding.value_presentation is not None:
            binding.value_presentation.sync()
        self._publish_linked_query(binding)
        self._refresh_unlinked_consulted_rainfall(binding)
        if (stage == 'parameters' and binding.basin_ready and not binding.automatic_running
                and binding.intermediate_edits is not None and not binding.intermediate_edits.active):
            self._schedule_recalculation(binding)
        owner = binding.basin_display_ref
        if owner is not None and binding.basin_ready:
            refresh = stage == 'parameters' and not binding.automatic_running
            self._queue_linked_morphology(binding, refresh=refresh)
            self._queue_linked_torrentiality(binding)
            self._queue_linked_precipitation(binding)
        if binding.small is not None:
            binding.small.resume_source_refresh()

    def _request_basin(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return
        if binding.manual_mode is not None and binding.manual_mode.active:
            binding.manual_mode.panel.open_storm()
            return
        self._sync_basin(binding)
        if not binding.basin_ready or binding.calculating or self.on_basin_requested is None:
            return
        try:
            self._finish_edited_ordinary(binding, binding.flow_result)
            source = binding.small.source_basin() if binding.small is not None else None
            if source is not None:
                # The free study already owns the MDT. Opening a rational study
                # here would fork the project and lose its linked panels.
                self._publish_linked_query(binding)
                if binding.dialog.isModal() and not binding.dialog.close():
                    return
                if source.isMinimized():
                    source.showNormal()
                source.show()
                source.raise_()
                source.activateWindow()
                return source
            display = self._linked_basin(binding)
            if display is not None:
                self._publish_linked_query(binding)
                display.show()
                display.raise_()
                display.activateWindow()
                return display
            from .rational_basin import capture_rational_query

            query = capture_rational_query(binding.dialog, flow_result=binding.flow_result,
                                           parameters_validated=binding.parameters_validated)
            self._sync_basin(binding)
            if not binding.basin_ready:
                raise ValueError(binding.basin_message)
            self.on_basin_requested(binding.dialog, query)
            self._compact_native_layout(binding)
            binding.query_opened = True
            binding.error.hide()
            return self._linked_basin(binding)
        except Exception as error:
            binding.error.setText('No se pudo abrir la cuenca de Método racional: ' + str(error))
            binding.error.show()

    def scan(self):
        if not self._running:
            return
        for key, binding in tuple(self._bindings.items()):
            try:
                self._group_save_button(binding)
                self._sync_basin(binding)
                if binding.pending_save is not None:
                    self._finish_application_save(binding)
                if binding.decimal_presentation is not None:
                    binding.decimal_presentation.sync()
                if binding.intermediate_edits is not None and not binding.calculating and not binding.period_editing:
                    binding.intermediate_edits.sync()
                if binding.layers_dialog is not None and binding.layers_dialog.isVisible():
                    self._refresh(binding)
            except RuntimeError:
                self._detach(key)
        for dialog in QApplication.topLevelWidgets():
            try:
                if (not isinstance(dialog, QDialog) or not dialog.isVisible()
                        or _native_module(dialog) is None or id(dialog) in self._bindings
                        or not isinstance(dialog.layout(), QVBoxLayout)
                        or not all(hasattr(dialog, name) for name in ('horizontalLayout_2', 'txtX', 'txtY'))
                        or dialog.findChild(QWidget, PANEL_NAME) is not None
                        or dialog.findChild(QPushButton, BUTTON_NAME) is not None):
                    continue
                self._attach(dialog)
            except (AttributeError, RuntimeError, TypeError):
                continue

    def _attach(self, dialog):
        from .native_dialog_resize import keep_rational_dialog_native
        native_layout_controller = keep_rational_dialog_native(dialog)
        native_height = dialog.height()
        native_width = dialog.width()
        container = QWidget(dialog)
        container.setObjectName(PANEL_NAME)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(container)
        frame.setObjectName(ACTION_FRAME_NAME)
        frame.setStyleSheet(f'QFrame#{ACTION_FRAME_NAME} {{ border: 1px solid #7EB4D0; '
                           'border-radius: 3px; background-color: #F2F9FD; }')
        # Two GEA rows: Abrir and the logo above the manual-mode toggle.
        rows = QHBoxLayout(frame)
        rows.setContentsMargins(3, 1, 3, 1)
        rows.setSpacing(2)
        save_row = QHBoxLayout()
        save_row.setObjectName(SAVE_ACTION_ROW_NAME)
        save_row.setContentsMargins(0, 0, 0, 0)
        save_row.setSpacing(2)
        action_row = QHBoxLayout()
        action_row.setObjectName('HidroCAUMAXPrimaryActions')
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(2)
        save_application = application_button(frame)
        save_application.setEnabled(False)
        basin_button = QPushButton('IC-5.2 Análisis Cuenca', frame)
        basin_button.setObjectName(BASIN_BUTTON_NAME)
        # Model 3 chosen by the user: watershed outline with a magnifying glass,
        # to the left of the caption. The native basin request is unchanged.
        basin_button.setIcon(QIcon(str(
            Path(__file__).parent / 'assets' / 'ic52_analisis_cuenca_modelo3.svg')))
        compact_gea_button(basin_button)
        basin_button.setLayoutDirection(Qt.LeftToRight)
        basin_button.setStyleSheet(BASIN_BUTTON_STYLE)
        basin_button.setEnabled(False)
        d8_button = QPushButton(D8_ACTION_TEXT, frame)
        d8_button.setObjectName(BUTTON_NAME)
        style_resolution_action(d8_button, D8_ACTION_ICON)
        # This native shortcut uses the dark GEA palette; the original basin
        # action keeps its own appearance, icon, compact font and callback.
        d8_button.setStyleSheet(d8_button.styleSheet() + ANALYSIS_BUTTON_COLORS)
        compact_gea_button(d8_button)
        d8_button.setToolTip(D8_RATIONAL_TOOLTIP)
        d8_button.setEnabled(False)
        action_row.addWidget(basin_button, 1)
        point_button = QPushButton('Guardar punto', frame)
        point_button.setObjectName('btnGuardarPuntoRacionalHidroCAUMAX')
        point_button.setAutoDefault(False)
        point_button.setStyleSheet(ACTION_BUTTON_STYLE)
        point_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'guardar_punto_modelo_a.svg')))
        point_button.setToolTip('Guardar el punto de estudio con X, Y y SRC en un nuevo GeoPackage.')
        compact_gea_button(point_button)
        action_row.addWidget(point_button, 1)
        save_row.addWidget(d8_button, 1)
        logo = QLabel(frame)
        logo.setObjectName('HidroCAUMAXSharedGEALogo')
        logo.setToolTip('GEA · Universidad de Valladolid')
        logo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        logo.setAlignment(Qt.AlignCenter)
        pixmap = QPixmap(str(LOGO_PATH))
        if not pixmap.isNull():
            pixel_ratio = frame.devicePixelRatioF()
            height = save_application.minimumHeight()
            logo_pixmap = pixmap.scaledToHeight(round(height * pixel_ratio), Qt.SmoothTransformation)
            logo_pixmap.setDevicePixelRatio(pixel_ratio)
            logo.setPixmap(logo_pixmap)
        manual_button = QPushButton('Modo Manual', frame)
        manual_button.setObjectName(MANUAL_BUTTON_NAME)
        manual_button.setStyleSheet(MANUAL_STYLE)
        manual_button.setToolTip('Aplicar el Método racional sin delimitar una cuenca; punto opcional.')
        compact_gea_button(manual_button)
        logo_column = QVBoxLayout()
        logo_column.setObjectName('HidroCAUMAXGEAManualColumn')
        logo_column.setContentsMargins(0, 0, 0, 0)
        logo_column.setSpacing(2)
        left_top = QHBoxLayout()
        left_top.setContentsMargins(0, 0, 0, 0)
        left_top.setSpacing(2)
        left_top.addWidget(save_application, 1)
        left_top.addWidget(logo)
        logo_column.addLayout(left_top)
        logo_column.addWidget(manual_button)
        rows.addLayout(logo_column)
        buttons_column = QVBoxLayout()
        buttons_column.setObjectName('HidroCAUMAXGEATwoRows')
        buttons_column.setContentsMargins(0, 0, 0, 0)
        buttons_column.setSpacing(2)
        buttons_column.addLayout(action_row)
        buttons_column.addLayout(save_row)
        rows.addLayout(buttons_column, 1)
        layout.addWidget(frame)
        error = QLabel(container)
        error.setTextFormat(Qt.PlainText)
        error.setWordWrap(True)
        error.hide()
        layout.addWidget(error)
        # Do not enlarge or rearrange the native CAUMAX window: the full D8
        # section belongs to its own independently resizable dialog.
        dialog.layout().addWidget(container)
        binding = _Binding(dialog, container, None, error, self._native_crs())
        from .rational_climate import RationalClimateAdjustment
        binding.climate_adjustment = RationalClimateAdjustment(dialog)
        from .native_decimal import RationalDecimalPresentation
        sections = getattr(native_layout_controller, 'sections', None)
        binding.decimal_presentation = RationalDecimalPresentation(
            dialog, climate_factor=lambda: binding.climate_adjustment.factor,
            on_consulted_intensity=getattr(sections, 'set_consulted_intensity', None))
        from .rational_intermediate_edits import RationalIntermediateEdits
        binding.intermediate_edits = RationalIntermediateEdits.attach(
            dialog, binding.decimal_presentation,
            lambda result: self._intermediates_changed(binding, result))
        if binding.intermediate_edits is not None:
            binding.intermediate_edits.on_rainfall_edit = lambda value: self._form_pd_edited(binding, value)
        binding.value_presentation = apply_rational_value_styles(dialog)
        if binding.intermediate_edits is not None:
            binding.hidromet = install_hidromet(
                dialog, lambda state: self._hidromet_changed(binding, state),
                lambda: self._selected_period(dialog))
        binding.previous_precipitation_context = vars(dialog).get(_PRECIPITATION_CONTEXT, _MISSING)
        binding.precipitation_context = lambda: self._prepare_precipitation_context(binding)
        setattr(dialog, _PRECIPITATION_CONTEXT, binding.precipitation_context)
        binding.previous_precipitation_series_reader = vars(dialog).get(_PRECIPITATION_SERIES, _MISSING)
        binding.precipitation_series_reader = lambda: self._current_precipitation_series(binding)
        setattr(dialog, _PRECIPITATION_SERIES, binding.precipitation_series_reader)
        binding.basin_button, binding.action_row = basin_button, action_row
        binding.d8_button = d8_button
        binding.application_button = save_application
        binding.manual_button = manual_button
        binding.point_button = point_button
        binding.manual_mode = RationalManualMode(dialog, self.iface, container, manual_button)
        binding.recalculation_timer = QTimer(container)
        binding.recalculation_timer.setSingleShot(True)
        binding.recalculation_timer.setInterval(350)
        from .rational_small_controller import SmallBasinController
        binding.small = SmallBasinController.install(self, binding)
        self._connect(binding, binding.recalculation_timer.timeout,
                      lambda: self._recalculate_native(binding))
        self._group_save_button(binding)
        binding.native_height = native_height
        binding.native_width = native_width
        binding.native_layout_controller = native_layout_controller
        key = id(dialog)
        self._bindings[key] = binding
        self._connect(binding, manual_button.clicked, lambda *_: self._toggle_manual(binding))
        self._connect(binding, point_button.clicked, lambda *_: self._save_point(binding))
        self._connect(binding, save_application.clicked,
                      lambda checked=False: self._save_application(binding))
        self._connect(binding, basin_button.clicked, lambda checked=False: self._request_basin(binding))
        self._connect(binding, d8_button.clicked,
                      lambda checked=False: self.open_layers_dialog(binding.dialog))
        for field_widget in (dialog.txtX, dialog.txtY):
            self._connect(binding, field_widget.textChanged, lambda *unused: self._coordinates_changed(binding))
        for field in binding.decimal_presentation.fields:
            if field.native in (dialog.txtX, dialog.txtY):
                self._connect(binding, field.editor.editingFinished, lambda: self._coordinates_committed(binding))
        for name in _FLOW_INPUTS:
            signal = getattr(getattr(dialog, name, None), 'textChanged', None)
            if signal is not None:
                self._connect(binding, signal, lambda *unused: self._hydrology_changed(binding))
                if name in _MORPHOLOGY_LABELS or name == 'txtRainfall':
                    self._connect(binding, signal,
                                  lambda *unused, field_name=name:
                                  self._morphology_edited(binding, field_name))
                elif name == 'txtIntensityFactor':
                    self._connect(binding, signal,
                                  lambda *unused: self._torrentiality_factor_edited(binding))
        combo = getattr(dialog, 'comboReturnPeriod', None)
        if combo is not None:
            self._connect(binding, combo.currentTextChanged, lambda *_: self._period_text_changed(binding))
            editor = combo.lineEdit()
            if editor is not None:
                def commit_edited_period(*unused):
                    if binding.period_editing:
                        self._commit_period(binding)
                self._connect(binding, editor.editingFinished, commit_edited_period)
                self._connect(binding, combo.activated, commit_edited_period)
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None:
            self._connect(binding, ordinary.toggled, lambda *_: self._commit_period(binding))
        intensity_changed = getattr(getattr(dialog, 'txtIntensity', None), 'textChanged', None)
        if intensity_changed is not None:
            self._connect(binding, intensity_changed,
                          lambda *unused: self._queue_linked_storm_inputs(binding))
        canvas = self.iface.mapCanvas()
        canvas_signal = getattr(canvas, 'destinationCrsChanged', None)
        if canvas_signal is not None:
            self._connect(binding, canvas_signal, lambda *unused: self._refresh(binding), external_sender=canvas)
        tool = getattr(dialog, 'tool', None)
        click_signal = getattr(tool, 'canvasClicked', None)
        if click_signal is not None:
            self._connect(binding, click_signal, lambda point, *rest: self._point_clicked(binding, point, *rest),
                          external_sender=tool)
            complete_signal = getattr(tool, 'complete', None)
            if complete_signal is not None:
                self._connect(binding, complete_signal, lambda *_: self._queue_picked_point(binding),
                              external_sender=tool)
        self._connect(binding, dialog.finished, lambda *unused: self._detach(key, native_closed=True))
        self._connect(binding, dialog.destroyed,
                      lambda *unused: self._detach(key, destroying=True, native_closed=True))
        try:
            self._accept_parameters(binding, observed=False)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            pass
        self._sync_basin(binding)
        # Let Qt refresh the nested group boxes' cached minimum sizes before
        # the queued height fit; fitting in the same turn keeps empty space.
        self._compact_native_layout(binding)
        QTimer.singleShot(0, lambda: self._fit_native_height(binding))
        # A new form may already have a point. Opened projects have their own
        # synchronous path once X/Y, return period and layer settings are restored.
        if all(value.strip() for value in self._fields(dialog)):
            generation = binding.generation
            QTimer.singleShot(0, lambda: self._calculate_on_open(binding, generation))

    def _calculate_on_open(self, binding, generation):
        dialog = binding.dialog
        if (not self._running or self._bindings.get(id(dialog)) is not binding
                or binding.generation != generation or binding.picked_point_request
                or binding.basin_ready or binding.recalculation_timer.isActive()
                or not dialog.isVisible() or dialog.property(MANUAL_PROPERTY)
                or dialog.property('HidroCAUMAX/restored_project_kind')):
            return
        try:
            self._study_point(binding)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return
        self.calculate_restored_flow(dialog)

    @staticmethod
    def _group_save_button(binding):
        button = binding.dialog.findChild(QPushButton, SAVE_BUTTON_NAME)
        # A foreign or historical standalone export controller stays untouched.
        if button is not None and button.property(EXPORT_OWNER_PROPERTY):
            _place_export_button(binding.dialog, button)
        point_button = getattr(binding, 'point_button', None)
        buttons = [point_button or binding.application_button, binding.d8_button, binding.basin_button]
        frame = binding.dialog.findChild(QFrame, ACTION_FRAME_NAME)
        if (button is not None and frame is not None
                and frame.isAncestorOf(button)):
            buttons.append(button)
        # Align the two pairs with the same heights and readable widths.
        if all(isinstance(item, QPushButton) for item in buttons):
            # Keep the 5% increase stable across repeated attachment/refresh.
            for item in buttons:
                if item.property('hidrocaumax_base_gea_height') is None:
                    item.setProperty('hidrocaumax_base_gea_height', item.minimumHeight())
            common = round(max(item.property('hidrocaumax_base_gea_height') for item in buttons) * 1.05)
            # Equal widths within each column, rather than stretching both
            # columns to the longest caption. Preserve complete captions.
            analysis_pair = (binding.basin_button, binding.d8_button)
            save_pair = [buttons[0]]
            if button in buttons:
                save_pair.append(button)
            for pair in (analysis_pair, save_pair):
                width = max(item.sizeHint().width() for item in pair)
                for item in pair:
                    if item.minimumHeight() != common or item.maximumHeight() != common:
                        item.setFixedHeight(common)
                    if item.minimumWidth() != width:
                        item.setMinimumWidth(width)
            binding.application_button.setFixedHeight(common)
            binding.application_button.setMinimumWidth(binding.application_button.sizeHint().width())
            manual = getattr(binding, 'manual_button', None)
            if isinstance(manual, QPushButton):
                manual.setFixedHeight(common)
                manual.setMinimumWidth(max(manual.sizeHint().width(),
                    manual.fontMetrics().horizontalAdvance('Modo automático') + 12))
            sections = getattr(binding.dialog, '_hidrocaumax_rational_sections', None)
            if sections is not None:
                sections.set_result_button_height(common)
            logo = frame.findChild(QLabel, 'HidroCAUMAXSharedGEALogo') if frame is not None else None
            if logo is not None:
                pixmap = logo.pixmap()
                ratio = logo.devicePixelRatioF()
                height = round((common if getattr(binding, 'manual_button', None) is not None
                                else 2 * common + 2) * ratio)
                if pixmap is None or pixmap.height() != height:
                    original = QPixmap(str(LOGO_PATH))
                    if not original.isNull():
                        image = original.scaledToHeight(height, Qt.SmoothTransformation)
                        image.setDevicePixelRatio(ratio)
                        logo.setPixmap(image)

    def _set_manual_footer(self, binding, manual):
        # Keep each button in its original layout so the independent export
        # bridge can attach its button before or after a mode switch.
        frame = binding.container.findChild(QFrame, ACTION_FRAME_NAME)
        logo = frame.findChild(QVBoxLayout, 'HidroCAUMAXGEAManualColumn')
        actions = frame.findChild(QVBoxLayout, 'HidroCAUMAXGEATwoRows')
        direction = QBoxLayout.LeftToRight if manual else QBoxLayout.TopToBottom
        logo.setDirection(direction)
        actions.setDirection(direction)
        binding.d8_button.setVisible(not manual)
        boundary = frame.findChild(QPushButton, SAVE_BUTTON_NAME)
        if boundary is not None and boundary.property(EXPORT_OWNER_PROPERTY):
            boundary.setVisible(not manual)
        binding.pending_save = None
        self._group_save_button(binding)

    def _toggle_manual(self, binding):
        mode = binding.manual_mode
        if mode.active:
            self._set_manual_footer(binding, False)
            mode.deactivate()
            self._sync_basin(binding)
            QTimer.singleShot(0, lambda: self._fit_native_height(binding))
            return
        if binding.calculating:
            binding.error.setText('Espera a que termine el cálculo nativo antes de cambiar de modo.')
            binding.error.show()
            return
        binding.recalculation_timer.stop()
        binding.recalculate_parameters = False
        binding.basin_parameters_pending = False
        binding.picked_point_request = None
        # Manual studies are independent of the DEM and flow-direction layers.
        if binding.small is not None:
            binding.small.cancel()
        mode.activate()
        self._set_manual_footer(binding, True)
        binding.error.hide()
        self._sync_basin(binding)

    def _save_application(self, binding):
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or binding.pending_save is not None):
            return
        if binding.manual_mode.active:
            binding.manual_mode.panel.save_application()
            return
        source = binding.small.source_basin() if binding.small is not None else None
        if source is not None:
            self._sync_basin(binding)
            if (not binding.basin_ready or binding.calculating or binding.automatic_running
                    or binding.recalculation_timer.isActive() or not source.save_project_button.isEnabled()
                    or source._basin_hydrology_busy() or source._internal_po_controller.busy
                    or binding.small.source_basin() is not source):
                self._automatic_error(binding, 'Espera a que termine el cálculo de la cuenca y vuelve a guardar.')
                return
            self._finish_edited_ordinary(binding, binding.flow_result)
            self._publish_linked_query(binding)
            source._choose_save_project(parent=binding.dialog)
            return
        # The detailed IC-5.2 window owns the current resolutions, maps and
        # hydrology. On first use its analysis can still be running.
        display = self._request_basin(binding)
        if display is None:
            return
        binding.pending_save = (binding.basin_display_ref, binding.generation,
                                self._selected_period(binding.dialog))
        binding.application_button.setEnabled(False)
        self._finish_application_save(binding)

    def _finish_application_save(self, binding):
        owner, generation, period = binding.pending_save
        display = self._linked_basin(binding)
        if (display is None or binding.basin_display_ref is not owner or binding.manual_mode.active
                or generation != binding.generation or period != self._selected_period(binding.dialog)
                or not binding.basin_ready or getattr(display, '_saving_project', False)):
            binding.pending_save = None
            return
        if (binding.calculating or binding.automatic_running or binding.recalculation_timer.isActive()
                or getattr(display, '_task', None) is not None
                or getattr(display, '_incoming_rational_query', None) is not None
                or getattr(display, '_resolution_pending', False)
                or any(timer is not None and timer.isActive() for timer in
                       (getattr(display, '_auto_hydrology_timer', None),
                        getattr(display, '_drainage_timer', None)))):
            return
        if getattr(display, 'analysis', None) is None:
            binding.pending_save = None
            self._automatic_error(binding, 'No hay un análisis de cuenca válido para guardar.')
            return
        if not display.save_project_button.isEnabled():
            return
        # Clear the request before the modal file chooser re-enters scan().
        binding.pending_save = None
        if (not self._basin_input_matches(binding, display)
                or getattr(display, '_native_query', display.query) != binding.basin_display_query):
            self._automatic_error(binding, 'Ha cambiado la consulta. Vuelve a pulsar Guardar APLICACIÓN.')
            return
        display.save_project_button.click()

    def calculate_restored_flow(self, dialog):
        """Run the two native stages in order for a prefilled automatic form."""
        binding = self._bindings.get(id(dialog))
        button = getattr(dialog, 'btnCalculateParameters', None)
        flow = getattr(dialog, 'btnCalculate', None)
        if (binding is None or binding.calculating or binding.period_editing or binding.automatic_running
                or button is None or not button.isEnabled() or flow is None
                or dialog.property(MANUAL_PROPERTY)
                or (self._selected_period(dialog) is None and not dialog.chkOrdinaryMaxFlood.isChecked())):
            return False
        fields = self._fields(dialog)
        corrector = getattr(dialog, 'txtP0Corrector', None)
        value = corrector.text().strip() if corrector is not None else ''
        edited = [(field, field.text()) for name in _PERIOD_INDEPENDENT_EDITS
                  for field in [getattr(dialog, name, None)] if getattr(field, 'hasBeenEdited', False)]
        binding.automatic_running = True
        try:
            button.click()
            if (self._bindings.get(id(dialog)) is not binding or binding.calculating
                    or fields != self._fields(dialog) or not binding.parameters_validated
                    or not binding.basin_ready or not flow.isEnabled()):
                return False
            for field, text in edited:
                field.setText(text)
                field.hasBeenEdited = True
            if value:
                corrector.setText(value)
            elif not self._set_regional_corrector(binding):
                return False
            source = binding.small.source_basin() if binding.small is not None else None
            if source is not None:
                self._apply_linked_p0(binding, None, schedule=False)
                self._apply_linked_torrentiality(binding, None, automatic=True, schedule=False)
                if binding.p0_blocked is not None:
                    return False
                station = deepcopy(getattr(source, '_saved_hidromet', None))
                if station:
                    period = self._selected_period(dialog)
                    if station['period'] != period:
                        station.update(period=period, manual=None)
                        self._store_free_station(binding, station)
                    restore_hidromet(dialog, station)
                    binding.intermediate_edits.sync(force=True)
                if not self._apply_linked_precipitation(binding, None, automatic=True, schedule=False):
                    return False
                climate = getattr(source, '_free_climate', None)
                chosen = climate.selection() if climate is not None else None
                if chosen is not None:
                    from .free_basin_rational import climate_record
                    record = climate_record(source.analysis, self._selected_period(dialog), chosen)
                    if binding.climate_adjustment is None or not hasattr(dialog, 'txtClimateChangeCcc'):
                        raise ValueError('No se puede trasladar Ccc a esta versión del Método racional.')
                    binding.climate_adjustment.select(record, self._display_basis(binding), source.analysis)
                    self._refresh_climate_rain(binding)
                    self._guard_climate_report(binding)
            flow.click()
            return binding.flow_result is not None
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, str(error))
            return False
        finally:
            binding.automatic_running = False
            if binding.small is not None:
                binding.small.resume_source_refresh()

    def restore_manual_application(self, dialog, data):
        binding = self._bindings.get(id(dialog))
        if binding is None:
            raise ValueError('No se pudo activar el formulario del Método racional.')
        if not binding.manual_mode.active:
            self._toggle_manual(binding)
        if not binding.manual_mode.active:
            raise ValueError('No se pudo activar el modo manual.')
        binding.manual_mode.panel.restore_application(data)
        return binding.manual_mode.panel

    def _fit_native_height(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return
        try:
            self._compact_native_layout(binding)
            dialog = binding.dialog
            # Complete the initial fit after GEA, rich labels and compact
            # margins have settled. Earlier Show events see a partial layout.
            binding.native_layout_controller.fit(finalize_initial=True)
            binding.fitted_height = dialog.height()
            binding.fitted_width = dialog.width()
        except RuntimeError:
            pass

    @staticmethod
    def _connect(binding, signal, slot, *, external_sender=None):
        signal.connect(slot)
        binding.connections.append((signal, slot, external_sender))

    def _compact_native_layout(self, binding):
        """Reduce vertical whitespace of native CAUMAX layouts, reversibly.

        Do not change the native widgets' input values, font sizes or heights.
        Only inherited layout spacing/margins change, and everything is restored
        when the native dialog is detached.
        """
        if (getattr(binding.dialog, '_hidrocaumax_rational_layout', None) is not None
                or binding.native_compact_layouts):
            return
        root = binding.dialog.layout()
        seen = set()

        def visit(layout):
            if layout is None or id(layout) in seen:
                return
            seen.add(id(layout))
            m = layout.contentsMargins()
            margins = (m.left(), m.top(), m.right(), m.bottom())
            binding.native_compact_layouts.append((layout, layout.spacing(), margins))
            layout.setSpacing(min(3, max(0, layout.spacing())))
            if layout is not root:
                layout.setContentsMargins(margins[0], min(margins[1], 2),
                                          margins[2], min(margins[3], 2))
            for index in range(layout.count()):
                item = layout.itemAt(index)
                widget = item.widget()
                if widget is binding.container:
                    continue
                child = item.layout() or (widget.layout() if widget is not None else None)
                if child is not None:
                    visit(child)

        visit(binding.body_host.layout() if binding.body_host is not None else root)
        if binding.body_host is not None:
            visit(root)
        root.invalidate()
        root.activate()

    def _restore_native_layout(self, binding):
        for layout, spacing, margins in reversed(binding.native_compact_layouts):
            try:
                layout.setSpacing(spacing)
                layout.setContentsMargins(*margins)
            except RuntimeError:
                pass
        binding.native_compact_layouts.clear()

    def _notify_basin_refined(self, binding, key, analysis, query):
        if self._bindings.get(id(binding.dialog)) is not binding:
            return
        from .rational_course_marker import sync_course_marker
        if hasattr(binding.dialog, 'maxDistanceMarker'):
            sync_course_marker(binding.dialog, analysis, self.iface)
        self.set_active_basin_resolution(binding.dialog, key)
        if self.on_basin_refined is not None:
            self.on_basin_refined(binding.dialog, key, analysis, query)

    @staticmethod
    def _linked_basin(binding):
        display = binding.basin_display_ref() if binding.basin_display_ref is not None else None
        if (display is not None and not sip.isdeleted(display) and not getattr(display, '_disposed', False)
                and callable(getattr(display, 'update_rational_query', None))):
            return display
        return None

    @staticmethod
    def _display_basis(binding):
        return binding.basin_stamp[3:5], binding.source_signature

    def _publish_linked_query(self, binding):
        if (binding.small is not None and binding.basin_ready and not binding.calculating
                and binding.flow_result is not None):
            basin = binding.small.source_basin()
            if basin is not None:
                try:
                    basin.set_free_flow(binding.flow_result)
                    period = binding.flow_result.get('period')
                    if period is not None and 2 <= period <= 500 and float(period).is_integer():
                        basin.basin_hydrology_widget.period_spin.setValue(int(period))
                except (TypeError, ValueError, RuntimeError) as error:
                    self._automatic_error(binding, 'No se pudo devolver el caudal a la cuenca. ' + str(error))
        display = self._linked_basin(binding)
        if display is None or not binding.basin_ready or binding.calculating:
            return
        try:
            basis = self._display_basis(binding)
            if binding.basin_display_basis == basis and binding.basin_display_query is not None:
                query = rational_query_with_flow(binding.basin_display_query, binding.flow_result,
                                                 self._selected_period(binding.dialog))
            else:
                from .rational_basin import capture_rational_query

                query = capture_rational_query(binding.dialog, flow_result=binding.flow_result,
                                               parameters_validated=binding.parameters_validated)
                binding.applied_basin_p0 = None
            display.update_rational_query(query)
            binding.basin_display_query, binding.basin_display_basis = query, basis
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, 'No se pudo actualizar el análisis de cuenca. ' + str(error))

    def _basin_input_matches(self, binding, display):
        self._sync_basin(binding)
        return (self._linked_basin(binding) is display and binding.basin_ready and not binding.calculating
                and binding.basin_display_basis == self._display_basis(binding)
                and same_rational_reference(getattr(display, '_native_query', display.query),
                                            binding.basin_display_query))

    @staticmethod
    def _accepts_transfer(binding, widget):
        edits = binding.intermediate_edits
        return widget is not None and (not widget.isReadOnly()
            or (edits is not None and edits.owns_native(widget)))

    def _apply_morphology_input(self, binding, display, key, value):
        if not self._basin_input_matches(binding, display):
            raise ValueError('Completa el cálculo del cierre actual en Método Racional antes de aplicar el parámetro.')
        if key == 'area_km2' and value > 50:
            raise ValueError('El Método Racional admite una superficie de hasta 50 km².')
        field = getattr(binding.dialog, _MORPHOLOGY_FIELDS[key], None)
        if not self._accepts_transfer(binding, field) or not field.isEnabled():
            raise ValueError('El campo del Método Racional no está disponible para editar.')
        # A deliberate Tc(L10-85) transfer owns the field from this point on.
        # Redrawing the same terrain must not immediately replace that choice.
        state = self._remember_morphology_input(binding, _MORPHOLOGY_FIELDS[key])
        if binding.intermediate_edits is not None:
            binding.intermediate_edits.accept_terrain(area=False)
        self._morphology_edited(binding, _MORPHOLOGY_FIELDS[key], explicit=True)
        if key == 'area_km2' and terrain_for(binding.dialog) is not None:
            field.setText(repr(float(value)))
        else:
            field.setText(f'{value:.3f}' if value >= .001 else f'{value:g}')
        self._mark_morphology_input(binding, state)
        state['manual_field_style'] = self._manual_native_style(state)
        if binding.intermediate_edits is not None:
            binding.intermediate_edits.sync(force=True)
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        self._schedule_recalculation(binding)

    @staticmethod
    def _same_morphology_value(text, value):
        try:
            return _number(text) == value
        except (TypeError, ValueError, OverflowError):
            return False

    @staticmethod
    def _morphology_style(widget, original, color=None):
        # Preserve local font/background rules as well as the inherited QGIS
        # theme. The native calculator still owns hasBeenEdited and its slots.
        original = rational_style_base(original)
        style = (f'color: {color}; ' if color else '') + f'font-weight: {rational_value_weight(widget)};'
        if '{' in original:
            kind = 'QLabel' if isinstance(widget, QLabel) else 'QLineEdit'
            return original + f'\n{kind} {{ {style} }}'
        return (original.rstrip().rstrip(';') + '; ' if original.strip() else '') + style

    @staticmethod
    def _transferred_input_states(binding, name):
        if name == 'txtRainfall':
            return binding.precipitation_inputs
        if name == 'txtI1Id':
            return binding.torrentiality_inputs
        if name == 'txtP0':
            return binding.p0_inputs
        return binding.morphology_inputs

    @staticmethod
    def _manual_native_style(state):
        """Keep the native manual color, without retaining our font override."""
        widget = state['field']
        original = next((record[1] for record in state['styles'] if record[0] is widget), '')
        original = rational_style_base(original)
        color = 'red' if getattr(widget, 'hasBeenEdited', False) else 'black'
        if '{' in original:
            return original + f'\nQLineEdit {{ color: {color}; }}'
        return (original.rstrip().rstrip(';') + '; ' if original.strip() else '') + f'color: {color};'

    @staticmethod
    def _native_input_reference(binding, name, fallback):
        # A field may already contain a manual choice when the analysis first
        # links it. Compare with the frozen CAUMAX values, at the calculator's
        # original display precision, rather than treating that edit as native.
        context = getattr(binding.basin_display_query, 'rational_context', None) or {}
        native = context.get('native') or {}
        if name == 'txtRainfall':
            try:
                period = float(binding.dialog.comboReturnPeriod.currentText())
                value = float(native['rainfall_mm'][str(int(period))])
                if period in PERIODS and math.isfinite(value):
                    return f'{value:.2f}'
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                pass
            return fallback
        key, divisor, precision = {
            'txtArea': ('area_m2', 1e6, 3),
            'txtConcentrationTime': ('tc_h', 1., 3),
            'txtI1Id': ('i1id', 1., 2),
            'txtP0': ('p0_mm', 1., 2),
        }[name]
        try:
            value = float(native[key]) / divisor
            if math.isfinite(value):
                return f'{value:.{precision}f}'
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
        return fallback

    def _morphology_edited(self, binding, name, *, explicit=False):
        if binding.automatic_running or binding.calculating:
            return
        states = self._transferred_input_states(binding, name)
        state = states.get(name)
        if state is None:
            return
        field_widget = state['field']
        if explicit or field_widget.text() != state['applied_text']:
            state['owned'] = False
            if name == 'txtI1Id':
                state['factor_owned'] = False
            if not explicit:
                # The label follows manual edits too, including a deliberate
                # return to the original native value. Keep restoration styles
                # separate from the initial reference used by the marker.
                self._mark_morphology_input(binding, state)
                state['manual_field_style'] = self._manual_native_style(state)

    def _remember_morphology_input(self, binding, name):
        field_widget = getattr(binding.dialog, name)
        states = self._transferred_input_states(binding, name)
        decimals_property = (_PRECIPITATION_DECIMALS if name == 'txtRainfall' else
                             _TORRENTIALITY_DECIMALS if name == 'txtI1Id' else
                             None if name == 'txtP0' else _MORPHOLOGY_DECIMALS)
        state = states.get(name)
        if state is None:
            state = dict(field=field_widget, original_text=field_widget.text(),
                         reference_text=self._native_input_reference(binding, name, field_widget.text()),
                         original_edited=getattr(field_widget, 'hasBeenEdited', False),
                         applied_text=None, owned=True, styles=[],
                         decimals=field_widget.property(decimals_property) if decimals_property else None,
                         decimals_property=decimals_property)
            states[name] = state
        elif not state['owned'] or field_widget.text() != state['applied_text']:
            # A later real terrain change may supersede a manual choice. Its
            # immediate predecessor, not an older auto value, is the fallback.
            state['original_text'] = field_widget.text()
            state['original_edited'] = getattr(field_widget, 'hasBeenEdited', False)
            state['owned'] = True
        label = _MORPHOLOGY_LABELS.get(name)
        widgets = [field_widget,
                   binding.dialog.findChild(QLabel, label) if label else None,
                   field_widget.findChild(QWidget, 'hidrocaumax_decimal_' + name)]
        for widget in widgets:
            if widget is not None and not any(record[0] is widget for record in state['styles']):
                state['styles'].append([widget, widget.styleSheet(), None])
        return state

    def _mark_morphology_input(self, binding, state):
        field_widget = state['field']
        try:
            changed = not self._same_morphology_value(field_widget.text(), _number(state['reference_text']))
        except (TypeError, ValueError, OverflowError):
            changed = field_widget.text() != state['reference_text']
        if changed:
            marker = getattr(binding.dialog, 'setTextBoxAsEdited', None)
            if callable(marker):
                marker(field_widget)
            else:
                field_widget.hasBeenEdited = True
        elif not (state['original_edited'] and field_widget.text() == state['original_text']):
            field_widget.hasBeenEdited = False
        if state['decimals_property']:
            field_widget.setProperty(state['decimals_property'], 2)
        for record in state['styles']:
            widget, original, _ = record
            if not sip.isdeleted(widget):
                color = CAPTION_COLOR if isinstance(widget, QLabel) else ('red' if changed else None)
                if widget is field_widget and not changed and not getattr(field_widget, 'hasBeenEdited', False):
                    color = 'black'
                record[2] = self._morphology_style(widget, original, color)
                widget.setStyleSheet(record[2])
        state['applied_text'] = field_widget.text()

    @staticmethod
    def _release_morphology_styles(state):
        field_widget = state['field']
        if state['decimals_property'] and not sip.isdeleted(field_widget):
            field_widget.setProperty(state['decimals_property'], state['decimals'])
        for widget, original, applied in state['styles']:
            if (not sip.isdeleted(widget) and applied is not None
                    and rational_style_base(widget.styleSheet()) == rational_style_base(applied)):
                widget.setStyleSheet(state.get('manual_field_style', original)
                                     if widget is field_widget else original)

    def _clear_transferred_inputs(self, binding, states, *, restore_values=False):
        """Restore only values still owned by the requested input transfer."""
        changed = False
        retained = {}
        running = binding.automatic_running
        binding.automatic_running = True
        try:
            for name, state in states.items():
                field_widget = state['field']
                if restore_values and not state['owned'] and not sip.isdeleted(field_widget):
                    # The analysis no longer owns this value, but its label
                    # must continue to describe the user's actual native input.
                    retained[name] = state
                    continue
                if (restore_values and not sip.isdeleted(field_widget) and state['owned']
                        and field_widget.text() == state['applied_text']):
                    try:
                        changed |= not self._same_morphology_value(field_widget.text(), _number(state['original_text']))
                    except (TypeError, ValueError, OverflowError):
                        changed |= field_widget.text() != state['original_text']
                    field_widget.setText(state['original_text'])
                    field_widget.hasBeenEdited = state['original_edited']
                    if state['original_edited'] and state.get('manual_field_style'):
                        state['owned'] = False
                        self._mark_morphology_input(binding, state)
                        retained[name] = state
                        continue
                    # The native textChanged marker fires during restoration.
                    # Restore its previous presentation after those callbacks.
                    for widget, original, _ in state['styles']:
                        if widget is field_widget:
                            field_widget.setStyleSheet(original)
                self._release_morphology_styles(state)
        finally:
            binding.automatic_running = running
        states.clear()
        states.update(retained)
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if changed and not running:
            self._hydrology_changed(binding)
        return changed

    def _clear_linked_morphology(self, binding, *, restore_values=False):
        binding.morphology_signature = binding.morphology_basis = None
        binding.morphology_refined = False
        return self._clear_transferred_inputs(binding, binding.morphology_inputs,
                                              restore_values=restore_values)

    def _clear_linked_torrentiality(self, binding, *, restore_values=False):
        binding.torrentiality_signature = binding.torrentiality_basis = None
        mode = None
        state = binding.torrentiality_inputs.get('txtI1Id')
        if (restore_values and state is not None and state['owned'] and state.get('factor_owned')
                and state['field'].text() == state['applied_text']):
            mode = state.get('factor_mode')
        running = binding.automatic_running
        binding.automatic_running = True
        try:
            changed = self._clear_transferred_inputs(binding, binding.torrentiality_inputs,
                                                     restore_values=restore_values)
            if mode is not None:
                field_widget, field_enabled, factor, enabled, edited, text, style = mode
                if not sip.isdeleted(factor):
                    if edited:
                        changed |= factor.text() != text
                        factor.setText(text)
                    factor.hasBeenEdited = edited
                    factor.setStyleSheet(style)
                    factor.setEnabled(enabled)
                if not sip.isdeleted(field_widget):
                    field_widget.setEnabled(field_enabled)
        finally:
            binding.automatic_running = running
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if changed and not running:
            self._hydrology_changed(binding)
        return changed

    def _clear_linked_p0(self, binding, *, restore_values=False):
        binding.p0_basis = None
        self._unblock_p0(binding)
        return self._clear_transferred_inputs(binding, binding.p0_inputs,
                                              restore_values=restore_values)

    def _block_p0(self, binding):
        message = 'El Po de la capa seleccionada está pendiente o no es válido para la cuenca activa.'
        first = binding.p0_blocked is None
        binding.p0_blocked = message
        binding.recalculation_timer.stop()
        binding.dialog.btnCalculate.setEnabled(False)
        if first:
            self._clear_native_flow(binding)
            self._invalidate_flow(binding)
        self._automatic_error(binding, message)
        self._queue_linked_storm_inputs(binding)

    @staticmethod
    def _unblock_p0(binding):
        message = binding.p0_blocked
        if message is None:
            return False
        binding.p0_blocked = None
        button = getattr(binding.dialog, 'btnCalculate', None)
        if button is not None and not sip.isdeleted(button):
            button.setEnabled(bool(binding.basin_ready and binding.morphology_blocked is None
                                   and binding.precipitation_blocked is None))
        if binding.error is not None and binding.error.text() == message:
            binding.error.hide()
        return True

    def _torrentiality_factor_edited(self, binding):
        if binding.automatic_running or binding.calculating:
            return
        state = binding.torrentiality_inputs.get('txtI1Id')
        if state is not None:
            state['owned'] = state['factor_owned'] = False

    def _block_morphology_area(self, binding):
        """An out-of-range fine basin must not keep an older displayed Q."""
        message = ('La cuenca del MDT mejorado supera 50 km², límite del Método Racional de CAUMAX. '
                   'No se trasladan el área ni el tiempo de concentración y se retira el caudal anterior. '
                   'Selecciona una cuenca válida o vuelve al MDT de 500 × 500 m.')
        self._block_morphology(binding, message)

    def _block_morphology(self, binding, message):
        """A confirmed unusable terrain cannot leave the preceding flow active."""
        previous = binding.morphology_blocked
        button = getattr(binding.dialog, 'btnCalculate', None)
        if previous is not None and previous[2] == message:
            if button is not None:
                button.setEnabled(False)
            return
        enabled = (previous[1] if previous is not None else
                   button.isEnabled() if button is not None else False)
        binding.morphology_blocked = (button, enabled,
                                      message, self._display_basis(binding))
        binding.morphology_signature = None
        binding.recalculation_timer.stop()
        self._clear_native_flow(binding)
        self._invalidate_flow(binding)
        if button is not None:
            button.setEnabled(False)
        self._automatic_error(binding, message)
        self._queue_linked_storm_inputs(binding)

    @staticmethod
    def _unblock_morphology(binding):
        state = binding.morphology_blocked
        if state is None:
            return False
        binding.morphology_blocked = None
        button, enabled, message, _ = state
        if button is not None and not sip.isdeleted(button) and not button.isEnabled():
            button.setEnabled(bool(enabled and binding.basin_ready and binding.precipitation_blocked is None
                                   and binding.p0_blocked is None))
        if binding.error is not None and binding.error.text() == message:
            binding.error.hide()
        return True

    def _queue_linked_morphology(self, binding, *, refresh=False):
        owner_ref = binding.basin_display_ref
        if owner_ref is None or binding.morphology_sync_queued:
            return
        binding.morphology_sync_queued = True

        def apply():
            binding.morphology_sync_queued = False
            # A new detail window can replace the old owner before this turn.
            # Read the current owner rather than dropping its initial update.
            current_owner = binding.basin_display_ref
            if current_owner is not None:
                after_click = refresh and current_owner is owner_ref
                self._apply_linked_morphology(binding, current_owner, refresh=after_click)
                # The hydrology signal may have arrived while the surface
                # was still pending. Read the committed selection again.
                self._apply_linked_p0(binding, current_owner, refresh=after_click)
                if binding.basin_parameters_pending and not binding.recalculation_timer.isActive():
                    self._schedule_recalculation(binding)

        QTimer.singleShot(0, apply)

    def _apply_linked_morphology(self, binding, owner_ref, *, refresh=False):
        """Copy the committed terrain A and Tc(L) together on every grid change.

        Native field signals remain active so rainfall reduction, intensity
        and uniformity follow their original CAUMAX implementation. Only the
        cooperative flow scheduler is suspended while both inputs change.
        """
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or owner_ref is not binding.basin_display_ref
                or binding.automatic_running or binding.calculating):
            return
        display = self._linked_basin(binding)
        reader = getattr(display, 'rational_morphology_input', None)
        if (not callable(reader)
                or getattr(getattr(display, 'query', None), 'source_kind', None) != 'rational'):
            return
        result = reader()
        if result is None:
            return
        if not self._basin_input_matches(binding, display):
            if (not binding.basin_ready and not binding.dialog.property(MANUAL_PROPERTY)
                    and getattr(binding.dialog, '_hidrocaumax_restored_terrain', None)):
                from .project_native_restore import refresh_restored_terrain
                refresh_restored_terrain(binding, display, result, self.iface)
            return
        from .rational_course_marker import sync_course_marker
        sync_course_marker(binding.dialog, getattr(display, 'analysis', None), self.iface)
        fingerprint, resolution, area, tc = result
        try:
            resolution, area = float(resolution), float(area)
        except (TypeError, ValueError, OverflowError):
            return
        if (not all(math.isfinite(value) for value in (resolution, area))
                or not 0 < resolution <= 500 or area <= 0):
            return
        basis = self._display_basis(binding)
        if binding.morphology_basis is not None and binding.morphology_basis != basis:
            self._clear_linked_morphology(binding)
        binding.morphology_basis = basis
        coarse = math.isclose(resolution, 500., rel_tol=0, abs_tol=1e-9)
        binding.morphology_refined |= not coarse
        try:
            tc = float(tc)
        except (TypeError, ValueError, OverflowError):
            tc = float('nan')
        if not math.isfinite(tc) or tc <= 0.25:
            self._block_morphology(binding,
                'El curso D8 del MDT activo no proporciona un Tc(L) válido: faltan cotas continuas, '
                'la pendiente de extremos no es positiva o Tc es ≤ 0,25 h. '
                'Se retira el caudal anterior. Selecciona una variante con Tc(L) válido para volver a calcular.')
            return
        if area > 50:
            self._block_morphology_area(binding)
            return
        blocked = self._unblock_morphology(binding)
        if coarse and not binding.morphology_refined:
            # Opening the initial 500 m analysis retains the native inputs.
            if blocked:
                self._hydrology_changed(binding)
            return
        signature = (fingerprint, resolution, area, tc)
        if signature == binding.morphology_signature:
            return
        values = (('txtArea', area), ('txtConcentrationTime', tc))
        for name, _ in values:
            widget = getattr(binding.dialog, name, None)
            if not self._accepts_transfer(binding, widget) or not widget.isEnabled():
                return  # Both fields belong to the same committed terrain.
        states = [(self._remember_morphology_input(binding, name), value) for name, value in values]
        binding.morphology_basis = basis
        binding.morphology_signature = signature
        edits = binding.intermediate_edits
        binding.automatic_running = True
        try:
            if edits is not None:
                edits.accept_terrain()
            for state, value in states:
                widget = state['field']
                if not self._same_morphology_value(widget.text(), value):
                    # Shortest round-trip representation retains analysis
                    # precision; the decimal overlay controls visible digits.
                    widget.setText(repr(value))
                self._mark_morphology_input(binding, state)
        finally:
            binding.automatic_running = False
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if edits is not None and not edits.active and edits.result is not None:
            edits.sync(force=True)
        # A manual parameter click also replays these inputs. It already ran
        # the first stage, so only the flow needs to follow in that case.
        self._hydrology_changed(binding, basin_parameters=not refresh)

    def _queue_linked_torrentiality(self, binding, owner_ref=None):
        current = binding.basin_display_ref
        if (current is None or binding.torrentiality_sync_queued
                or (owner_ref is not None and owner_ref is not current)):
            return
        binding.torrentiality_sync_queued = True

        def apply():
            binding.torrentiality_sync_queued = False
            current_owner = binding.basin_display_ref
            if current_owner is not None:
                self._apply_linked_torrentiality(binding, current_owner)
                # Confirmation matters even when K has the same numeric
                # value as the previous basin or the previous raster edit.
                self._queue_linked_storm_inputs(binding)

        QTimer.singleShot(0, apply)

    def _apply_linked_torrentiality(self, binding, owner_ref, *, automatic=False, schedule=True):
        """Apply basin I1/Id to its native input, never to uniformity K."""
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or owner_ref is not binding.basin_display_ref
                or binding.calculating or (binding.automatic_running and not automatic)):
            return
        free = binding.small.source_basin() if owner_ref is None and binding.small is not None else None
        display = free or self._linked_basin(binding)
        reader = getattr(display, 'rational_torrentiality_input', None)
        if (not callable(reader) or (free is None
                and getattr(getattr(display, 'query', None), 'source_kind', None) != 'rational')):
            return
        result = reader()
        if result is None or (free is None and not self._basin_input_matches(binding, display)):
            return
        fingerprint, source, mean = result
        if mean is None:
            self._clear_linked_torrentiality(binding, restore_values=True)
            return
        try:
            mean = float(mean)
        except (TypeError, ValueError, OverflowError):
            return
        if not math.isfinite(mean) or mean <= 0:
            return
        basis = self._display_basis(binding)
        if binding.torrentiality_basis is not None and binding.torrentiality_basis != basis:
            self._clear_linked_torrentiality(binding)
        signature = (basis, fingerprint, str(source), mean)
        if signature == binding.torrentiality_signature:
            return
        field_widget = getattr(binding.dialog, 'txtI1Id', None)
        if not self._accepts_transfer(binding, field_widget):
            return
        previous = binding.torrentiality_inputs.get('txtI1Id')
        capture_mode = (previous is None or not previous.get('factor_owned')
                        or not previous['owned'] or field_widget.text() != previous['applied_text'])
        state = self._remember_morphology_input(binding, 'txtI1Id')
        factor = getattr(binding.dialog, 'txtIntensityFactor', None)
        if capture_mode and factor is not None:
            state['factor_mode'] = (field_widget, field_widget.isEnabled(), factor,
                                    factor.isEnabled(), getattr(factor, 'hasBeenEdited', False),
                                    factor.text(), factor.styleSheet())
        state['factor_owned'] = True
        binding.torrentiality_basis = basis
        binding.torrentiality_signature = signature
        changed = not self._same_morphology_value(field_widget.text(), mean)
        previous_factor = factor.text() if factor is not None else None
        running = binding.automatic_running
        binding.automatic_running = True
        try:
            field_widget.setEnabled(True)
            if factor is not None:
                # Basin I1/Id becomes the selected source of intensity. Leave
                # subsequent Tc changes to the original native derivative.
                factor.hasBeenEdited = False
            if changed:
                field_widget.setText(repr(mean))
            else:
                native_slot = getattr(binding.dialog, 'i1idChanged', None)
                if callable(native_slot):
                    native_slot()
            if factor is not None:
                factor.hasBeenEdited = False
                original_style = state['factor_mode'][-1] if state.get('factor_mode') else factor.styleSheet()
                factor.setStyleSheet(self._morphology_style(factor, original_style, 'black'))
                changed |= factor.text() != previous_factor
            self._mark_morphology_input(binding, state)
        finally:
            binding.automatic_running = running
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if changed and schedule:
            self._hydrology_changed(binding)

    def _clear_linked_precipitation(self, binding):
        self._set_consulted_rainfall(binding, None)
        binding.precipitation_basis = binding.precipitation_signature = None
        binding.precipitation_reference = None
        binding.precipitation_series = binding.precipitation_series_signature = None
        self._unblock_precipitation(binding)
        return self._clear_transferred_inputs(binding, binding.precipitation_inputs)

    def _set_consulted_rainfall(self, binding, value):
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.set_consulted_rainfall(
                value, period=self._selected_period(binding.dialog) if value is not None else None)

    def _refresh_unlinked_consulted_rainfall(self, binding):
        """Display Pd(T) from this basin even if its analysis window is closed."""
        if (self._linked_basin(binding) is not None or not binding.basin_ready
                or binding.calculating or binding.precipitation_active is not None):
            return
        period = self._selected_period(binding.dialog)
        if period is None or period in PERIODS or binding.precipitation_blocked is not None:
            self._set_consulted_rainfall(binding, None)
            return
        state = active_state(binding.dialog)
        if state:
            self._set_consulted_rainfall(binding, estimate(state, period))
            return
        rain = self._study_rainfall(binding)
        if rain is None or (binding.precipitation_basis is not None
                            and binding.precipitation_basis[0] != self._display_basis(binding)):
            rain = getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None)
        mean = self._interpolated_rainfall(period, rain)
        self._set_consulted_rainfall(binding, mean)

    @staticmethod
    def _interpolated_rainfall(period, rain):
        from .flow_quantiles import estimate_flow
        if not isinstance(rain, dict):
            return None
        try:
            means = [float(rain[p]) if rain.get(p) is not None else None for p in PERIODS]
            return estimate_flow(period, means)['flow']
        except (TypeError, ValueError, OverflowError):
            return None

    def _block_precipitation(self, binding, *, period=None):
        message = ((f'La precipitación de la cuenca activa para T={period:g} años está pendiente '
                    'o no es válida. El caudal se actualizará cuando esté disponible ese dato.')
                   if period in PERIODS else
                   ('La precipitación de la cuenca activa está pendiente o incompleta. '
                    'Se necesitan los seis cuantiles CEDEX para calcular un período interpolado '
                    'o la crecida ordinaria; no se mezclan con precipitaciones de otra cuenca.'))
        button = getattr(binding.dialog, 'btnCalculate', None)
        first = binding.precipitation_blocked is None
        binding.precipitation_blocked = message
        self._set_consulted_rainfall(binding, None)
        binding.precipitation_signature = None
        binding.precipitation_series = binding.precipitation_series_signature = None
        binding.recalculation_timer.stop()
        if button is not None:
            button.setEnabled(False)
        if first:
            self._clear_native_flow(binding)
            self._invalidate_flow(binding)
        self._automatic_error(binding, message)
        self._queue_linked_storm_inputs(binding)

    def _queue_linked_storm_inputs(self, binding):
        """Publish current native inputs to the linked basin analysis together."""
        if binding.basin_display_ref is None or binding.storm_sync_queued:
            return
        binding.storm_sync_queued = True

        def publish():
            try:
                if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
                    return
                display = self._linked_basin(binding)
                setter = getattr(display, 'set_rational_storm_inputs', None)
                if not callable(setter):
                    return
                if (not binding.basin_ready and getattr(binding.dialog, '_hidrocaumax_hidromet', None)
                        and binding.dialog.property('HidroCAUMAX/restored_project_kind')):
                    return  # Keep the saved event until the native basin is ready.
                from .rational_basin import capture_effective_inputs
                from .rational_storm_inputs import (
                    calculation_rainfall_mm, read_native_storm_inputs, runoff_context_from_effective_inputs,
                    saved_native_runoff_context,
                )

                message = ''
                if (getattr(display, '_resolution_pending', False)
                        or getattr(display, '_surface_pending', False)
                        or getattr(display, '_delineation_cleared', False)
                        or getattr(display, '_task', None) is not None
                        or not getattr(display, '_surface_valid', True)):
                    message = 'Esperando a que termine la actualización de la cuenca activa.'
                elif binding.calculating or binding.recalculate_parameters:
                    message = 'Esperando a que CAUMAX termine de actualizar las variables intermedias.'
                elif binding.morphology_blocked is not None:
                    message = binding.morphology_blocked[2]
                elif binding.precipitation_blocked is not None:
                    message = binding.precipitation_blocked
                elif binding.p0_blocked is not None:
                    message = binding.p0_blocked
                elif binding.basin_parameters_pending:
                    message = 'Esperando a que CAUMAX actualice las variables intermedias.'
                elif getattr(getattr(display, '_torrentiality_controller', None), 'storm_pending', False):
                    message = 'Esperando al factor de torrencialidad de la cuenca activa.'
                elif not binding.basin_ready or not self._basin_input_matches(binding, display):
                    message = 'Completa las variables intermedias del Método Racional para esta cuenca.'
                storm_inputs = read_native_storm_inputs(binding.dialog)
                effective = capture_effective_inputs(binding.dialog)
                runoff_context = None
                flow_result = binding.flow_result
                flow_current = flow_result is not None and binding.flow_signature == self._flow_signature(binding)
                if flow_result is None:
                    runoff_context = saved_native_runoff_context(
                        binding.basin_display_query, current_inputs=effective,
                        period=storm_inputs.get('return_period'))
                elif flow_current:
                    if flow_result.get('inputs') == effective:
                        runoff_context = runoff_context_from_effective_inputs(effective)
                setter(storm_inputs, message=message, runoff_context=runoff_context)
                rainfall_setter = getattr(display, 'set_rational_precipitation_defaults', None)
                if callable(rainfall_setter):
                    period = self._selected_period(binding.dialog)
                    if period is None and flow_current and binding.dialog.chkOrdinaryMaxFlood.isChecked():
                        period = flow_result['period']
                    precipitation = None
                    if not message and period is not None:
                        edits = binding.intermediate_edits
                        if edits is not None and edits.active:
                            precipitation = edits.result.values['computed_rainfall']
                        else:
                            intensity = getattr(binding.dialog, 'txtIntensity', None)
                            precipitation = calculation_rainfall_mm(
                                intensity.text() if intensity is not None else None,
                                storm_inputs['concentration_time_h'])
                    rainfall_setter(period, precipitation)
            finally:
                # _basin_input_matches calls _sync_basin. Keep the guard until
                # publication finishes so it cannot enqueue itself forever.
                binding.storm_sync_queued = False

        QTimer.singleShot(0, publish)

    @staticmethod
    def _unblock_precipitation(binding):
        message = binding.precipitation_blocked
        if message is None:
            return False
        binding.precipitation_blocked = None
        button = getattr(binding.dialog, 'btnCalculate', None)
        if button is not None and not sip.isdeleted(button):
            button.setEnabled(bool(binding.basin_ready and binding.morphology_blocked is None
                                   and binding.p0_blocked is None))
        if binding.error is not None and binding.error.text() == message:
            binding.error.hide()
        return True

    def _external_series(self, binding):
        if not binding.basin_ready or binding.basin_stamp is None:
            return {}
        return self._external_pd.setdefault(self._display_basis(binding), {})

    def _refresh_restored_station(self, binding):
        state = getattr(binding.dialog, '_hidrocaumax_hidromet', None)
        if (binding.basin_ready or not state or self._selected_period(binding.dialog) is None
                or not getattr(binding.dialog, '_hidrocaumax_restored_terrain', None)):
            return False
        from .project_native_restore import restore_station_change
        return restore_station_change(binding, state)

    @staticmethod
    def _store_free_station(binding, state):
        source = binding.small.source_basin() if binding.small is not None else None
        if source is not None:
            source._saved_hidromet = deepcopy(state)
            source._refresh_snczi_storm_inputs()

    def _hidromet_changed(self, binding, state):
        """Switch Pd source at the current T, preserving independent CEDEX edits."""
        restore_hidromet(binding.dialog, state)
        self._store_free_station(binding, state)
        binding.precipitation_signature = binding.previous_flow = None
        self._unblock_precipitation(binding)
        self._select_external_pd(binding)
        if self._refresh_restored_station(binding):
            return
        if binding.basin_display_ref is not None:
            self._apply_linked_precipitation(binding, binding.basin_display_ref, automatic=True, schedule=False)
        else:
            self._refresh_unlinked_consulted_rainfall(binding)
        binding.intermediate_edits.sync(force=True)
        self._queue_linked_storm_inputs(binding)
        if state['choice'] == 'cedex':
            self._schedule_recalculation(binding)

    def _select_external_pd(self, binding):
        """A change of T must never copy one period's explicit Pd to another."""
        edits = binding.intermediate_edits
        if edits is None:
            return
        period = self._selected_period(binding.dialog)
        state = getattr(binding.dialog, '_hidrocaumax_hidromet', None)
        if state:
            if binding.hidromet:
                binding.hidromet.refresh()
            if period is not None and state['period'] != period:
                state.update(period=period, manual=None)
                self._store_free_station(binding, state)
                edits.overrides.pop('pd', None)
            if active_state(binding.dialog):
                return
        value = self._external_series(binding).get(period)
        if value is not None and self._linked_basin(binding) is None:
            edits.overrides['pd'] = str(value).replace('.', ',')
        elif edits.overrides.pop('pd', None) is not None:
            edits.sync(force=True)

    def _form_pd_edited(self, binding, value):
        period = self._selected_period(binding.dialog)
        state = getattr(binding.dialog, '_hidrocaumax_hidromet', None)
        if state and period is not None and (state['choice'] != 'cedex' or not binding.basin_ready):
            state.update(period=period, manual=value)
            self._store_free_station(binding, state)
            self._refresh_restored_station(binding)
            return
        if period not in PERIODS or not binding.basin_ready or binding.basin_stamp is None:
            return
        series = self._external_series(binding)
        previous = series.get(period)
        if value is None:
            series.pop(period, None)
        else:
            series[period] = value
        display = self._linked_basin(binding)
        source = binding.small.source_basin() if binding.small is not None else None
        if source is not None:
            source.basin_hydrology_widget._edit_rainfall({period: value})
        if display is not None and binding.basin_display_basis == self._display_basis(binding):
            panel = getattr(display, 'basin_hydrology_widget', None)
            if hasattr(panel, '_edit_rainfall'):
                panel._edit_rainfall({period: value})
        elif (display is None and value is None and previous is not None
              and binding.precipitation_reference is not None
              and binding.precipitation_basis is not None
              and binding.precipitation_basis[0] == self._display_basis(binding)):
            # Closing the table retains its last transfer in the native widget.
            # Dropping the editor override alone would reveal that old external Pd.
            if binding.precipitation_basis[1] != period:
                self._clear_transferred_inputs(binding, binding.precipitation_inputs)
                binding.precipitation_basis = (self._display_basis(binding), period)
            binding.precipitation_series = self._study_rainfall(binding)
            binding.precipitation_series_signature = None
            binding.previous_flow = None
            self._write_precipitation_mean(binding, binding.precipitation_reference.get(period))
            self._hydrology_changed(binding)

    def _rainfall_edited(self, binding, owner_ref, changes):
        # A table edit at the form's T supersedes just that one override.
        if binding.basin_display_ref is not owner_ref:
            return
        if (binding.basin_ready and binding.basin_stamp is not None
                and binding.basin_display_basis == self._display_basis(binding)):
            series = self._external_series(binding)
            for period, value in changes.items():
                if value is None:
                    series.pop(period, None)
                else:
                    series[period] = value
        edits = binding.intermediate_edits
        if (edits is not None and not active_state(binding.dialog) and 'pd' in edits.overrides
                and self._selected_period(binding.dialog) in changes):
            edits.overrides.pop('pd')
            edits.sync(force=True)

    def _sync_external_series(self, binding, display):
        """Transfer all previous T entries, even if IC-5.2 is opened only now."""
        reader = getattr(display, '_rational_precipitation_state', None)
        state = reader() if callable(reader) else None
        if state is None:
            return
        series = self._external_series(binding)
        key = (self._display_basis(binding), state['basin_fingerprint'])
        if binding.rainfall_sync_key != key:
            binding.rainfall_sync_key = key
            # A restored study already has the authoritative values for its T.
            series.update({int(t): pd for t, pd in state.get('rainfall_overrides', {}).items()})
            if series:
                display.basin_hydrology_widget._edit_rainfall(series)
        binding.precipitation_reference = {
            int(t): row['mean_mm'] for t, row in state['rainfall_results'].items()
            if row.get('mean_mm') is not None}

    def _study_rainfall(self, binding):
        """Overlay form entries for supporting Qp, including before opening IC-5.2."""
        state = active_state(binding.dialog)
        if state:
            return {p: estimate(state, p) for p in PERIODS}
        series = self._external_series(binding)
        # A table can have supplied its reference before the first transfer.
        origin = binding.precipitation_basis or binding.rainfall_sync_key
        same = (origin is not None and binding.basin_ready and binding.basin_stamp is not None
                and origin[0] == self._display_basis(binding))
        if same and binding.precipitation_reference is not None:
            return {**binding.precipitation_reference, **series}
        values = binding.precipitation_series if same else None
        if not series:
            return values
        if values is None:
            values = getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None)
        return {**(values or {}), **series}

    def _queue_linked_precipitation(self, binding, owner_ref=None):
        current = binding.basin_display_ref
        if (current is None or binding.precipitation_sync_queued
                or (owner_ref is not None and owner_ref is not current)):
            return
        binding.precipitation_sync_queued = True

        def apply():
            binding.precipitation_sync_queued = False
            current_owner = binding.basin_display_ref
            if current_owner is not None:
                self._apply_linked_precipitation(binding, current_owner)

        QTimer.singleShot(0, apply)

    @staticmethod
    def _valid_precipitation_series(result, *, partial=False):
        if result is None:
            return None
        try:
            fingerprint, source, values = result
            if (not values or not set(values).issubset(PERIODS)
                    or (not partial and len(values) != len(PERIODS))):
                return None
            values = {period: float(values[period]) for period in PERIODS if period in values}
            if not all(math.isfinite(value) and value >= 0 for value in values.values()):
                return None
            return fingerprint, str(source), values
        except (KeyError, TypeError, ValueError, OverflowError):
            return None

    def _apply_linked_precipitation(self, binding, owner_ref, *, automatic=False, schedule=True):
        """Use the native period, independently of the analysis query spinner."""
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or owner_ref is not binding.basin_display_ref or binding.calculating
                or (not automatic and (binding.automatic_running
                    or (binding.recalculate_parameters and not binding.basin_parameters_pending)))):
            return False
        free = binding.small.source_basin() if owner_ref is None and binding.small is not None else None
        display = free or self._linked_basin(binding)
        reader = getattr(display, 'rational_precipitation_input', None)
        series_reader = getattr(display, 'rational_precipitation_series', None)
        if (not callable(reader) or (free is None
                and getattr(getattr(display, 'query', None), 'source_kind', None) != 'rational')):
            return True
        if free is None and not self._basin_input_matches(binding, display):
            self._set_consulted_rainfall(binding, None)
            return True  # A previous consultation cannot replace a new native basin.
        basis = self._display_basis(binding)
        if binding.precipitation_basis is not None and binding.precipitation_basis[0] != basis:
            self._clear_linked_precipitation(binding)
        self._sync_external_series(binding, display)
        period = self._selected_period(binding.dialog)
        direct = period in PERIODS
        state = active_state(binding.dialog)
        if state:
            self._unblock_precipitation(binding)
            self._set_consulted_rainfall(binding, None if direct else estimate(state, period))
            return True
        series = None
        if callable(series_reader):
            # Only direct events can use a partial series. Interpolation and
            # MCO still require every quantile of the current basin.
            if direct:
                try:
                    series = self._valid_precipitation_series(series_reader(partial=True), partial=True)
                except TypeError:  # Older analysis dialogs only expose complete series.
                    series = self._valid_precipitation_series(series_reader())
            else:
                series = self._valid_precipitation_series(series_reader())
        result = reader(period) if period is not None else None
        try:
            fingerprint, source, mean = result
            mean = float(mean)
            valid = math.isfinite(mean) and mean >= 0
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid and not direct and period is not None and series is not None:
            mean = self._interpolated_rainfall(period, series[2])
            valid = mean is not None
        self._set_consulted_rainfall(binding, mean if valid and not direct else None)
        if not direct and series is None:
            self._block_precipitation(binding)
            return False
        if direct:
            if not valid:
                self._block_precipitation(binding, period=period)
                return False
            if series is None or fingerprint != series[0] or period not in series[2]:
                # The direct native formula needs only Pd(T). Other anchors
                # remain unavailable instead of borrowing the native basin's
                # old rainfall when some active-basin quantiles are missing.
                series = (fingerprint, str(source), {period: mean})
            widget = getattr(binding.dialog, 'txtRainfall', None)
            if widget is None or not widget.isEnabled():
                return False
        old_series = binding.precipitation_series_signature
        series_signature = ((basis, series[0], series[1], tuple(series[2].items()))
                            if series is not None else None)
        signature = (basis, period, (fingerprint, str(source), mean) if direct else None,
                     series_signature)
        blocked = self._unblock_precipitation(binding)
        if signature == binding.precipitation_signature:
            if blocked and schedule:
                self._hydrology_changed(binding)
            return True
        if binding.precipitation_basis != (basis, period):
            self._clear_transferred_inputs(binding, binding.precipitation_inputs)
        binding.precipitation_basis = (basis, period)
        binding.precipitation_signature = signature
        binding.precipitation_series = series[2] if series is not None else None
        binding.precipitation_series_signature = series_signature
        changed = old_series is not None and old_series != series_signature
        if old_series is None and series is not None:
            original = getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', {})
            try:
                changed = (len(series[2]) != len(PERIODS)
                           or any(float(original[p]) != series[2][p] for p in PERIODS))
            except (KeyError, TypeError, ValueError, OverflowError):
                changed = not direct
        if direct:
            changed |= self._write_precipitation_mean(binding, mean)
        elif binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        if not changed and not blocked and binding.flow_result is not None:
            # A newly linked series identical to the accepted native inputs
            # changes provenance, not Q; retain that verified result.
            binding.flow_signature = self._flow_signature(binding)
        if (changed or blocked) and schedule and not binding.automatic_running:
            self._hydrology_changed(binding)
        return True

    def _write_precipitation_mean(self, binding, mean):
        """Transfer the active basin mean through the native rainfall and correction slots."""
        running = binding.automatic_running
        binding.automatic_running = True
        try:
            state = self._remember_morphology_input(binding, 'txtRainfall')
            widget = state['field']
            changed = not self._same_morphology_value(widget.text(), mean)
            if changed:
                # With no CEDEX observation, clearing must also clear the old Q.
                widget.setText('' if mean is None else repr(mean))
            self._mark_morphology_input(binding, state)
        finally:
            binding.automatic_running = running
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        return changed

    def _restore_precipitation_rain(self, binding):
        active = binding.precipitation_active
        binding.precipitation_active = None
        if active is not None:
            calculator, original, replacement = active
            if getattr(calculator, 'rain', None) is replacement:
                calculator.rain = original

    @contextmanager
    def _precipitation_rain_context(self, binding, values):
        calculator = getattr(binding.dialog, 'basinCalc', None)
        original = getattr(calculator, 'rain', None)
        if calculator is None or not isinstance(original, dict):
            yield
            return
        if binding.precipitation_active is not None:
            yield
            return
        replacement = dict(original)
        replacement.update(values)
        binding.precipitation_active = (calculator, original, replacement)
        calculator.rain = replacement
        try:
            yield
        finally:
            self._restore_precipitation_rain(binding)

    def _guard_climate_report(self, binding):
        # The unmodified CAUMAX PDF recalculates corrected rainfall internally
        # without the CEDEX factor. Never let it publish a contradictory Q.
        # HidroCAUMAX's basin report includes the accepted Q and Ccc provenance.
        button = getattr(binding.dialog, 'btnReport', None)
        if button is None:
            return
        climate = binding.climate_adjustment
        if terrain_for(binding.dialog) is not None:
            if binding.climate_report_tooltip is None:
                binding.climate_report_tooltip = button.toolTip()
            button.setEnabled(False)
            button.setToolTip('Para esta divisoria D8, genera el informe desde Análisis Cuenca.')
        elif climate is not None and climate.selection is not None and climate.factor != 1.0:
            if binding.climate_report_tooltip is None:
                binding.climate_report_tooltip = button.toolTip()
            button.setEnabled(False)
            button.setToolTip('Con Ccc distinto de 1,00, exporta el informe desde HidroCAUMAX · '
                              'Análisis Cuenca. El informe original de CAUMAX no incorpora Ccc.')
        elif binding.climate_report_tooltip is not None:
            button.setToolTip(binding.climate_report_tooltip)
            binding.climate_report_tooltip = None

    def _reset_climate(self, binding):
        climate = binding.climate_adjustment
        if climate is None:
            return False
        changed = climate.reset()
        self._guard_climate_report(binding)
        if changed and binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        return changed

    def _sync_climate_context(self, binding):
        climate = binding.climate_adjustment
        if climate is None or climate.selection is None:
            return
        record = climate.selection
        invalid = (not binding.basin_ready or
                   self._selected_period(binding.dialog) != record['period'] or
                   climate.basis != self._display_basis(binding))
        display = self._linked_basin(binding)
        if not invalid and display is not None:
            analysis = getattr(display, 'analysis', None)
            invalid = (analysis is None or getattr(display, '_resolution_pending', False)
                       or getattr(display, '_surface_pending', False)
                       or getattr(display, '_delineation_cleared', False)
                       or getattr(display, '_task', None) is not None
                       or not getattr(display, '_surface_valid', True))
            if not invalid and analysis is not climate.analysis:
                from .basin_hydrology import basin_fingerprint
                invalid = basin_fingerprint(analysis) != record['fingerprint']
                if not invalid:
                    climate.analysis = analysis
        if invalid and self._reset_climate(binding):
            self._clear_native_flow(binding)
            self._invalidate_flow(binding)
            self._schedule_recalculation(binding)

    def _refresh_climate_rain(self, binding, *, strict=True):
        climate = binding.climate_adjustment
        if climate is None or climate.selection is None:
            return
        try:
            climate.update_corrected(self._selected_period(binding.dialog) in PERIODS)
            if binding.decimal_presentation is not None:
                binding.decimal_presentation.sync()
        except ValueError as error:
            if strict:
                self._clear_native_flow(binding)
                self._invalidate_flow(binding)
                self._automatic_error(binding, str(error))
                raise

    def _climate_frequency_series(self, binding):
        values = self._study_rainfall(binding)
        climate = binding.climate_adjustment
        if climate is not None and climate.selection is not None:
            if values is None:
                values = getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None)
            return climate.scaled_series(values)
        return values

    def _apply_climate_selection(self, binding, display, record, *, free=False):
        linked = binding.small.source_basin() if free else self._linked_basin(binding)
        if linked is not display:
            raise ValueError('Esta consulta ya no pertenece al Método racional activo.')
        if record is None:
            if self._reset_climate(binding):
                self._hydrology_changed(binding)
            return
        from .rational_climate import validate_climate_selection
        from .basin_hydrology import basin_fingerprint

        data = validate_climate_selection(record)
        analysis = getattr(display, 'analysis', None)
        if (analysis is None or (not free and not self._basin_input_matches(binding, display))
                or data['period'] != self._selected_period(binding.dialog)
                or data['fingerprint'] != basin_fingerprint(analysis)
                or getattr(display, '_resolution_pending', False)
                or getattr(display, '_surface_pending', False)
                or getattr(display, '_delineation_cleared', False)
                or getattr(display, '_task', None) is not None
                or not getattr(display, '_surface_valid', True)
                or binding.recalculate_parameters or binding.automatic_running):
            raise ValueError('La cuenca, resolución o T han cambiado. Calcula otra vez las alternativas Ccc.')
        climate = binding.climate_adjustment
        if climate is None or getattr(binding.dialog, 'txtClimateChangeCcc', None) is None:
            raise ValueError('El campo Ccc no está disponible en este Método racional.')
        previous, basis, previous_analysis = climate.selection, climate.basis, climate.analysis
        try:
            climate.select(data, self._display_basis(binding), analysis)
            climate.update_corrected(data['period'] in PERIODS)
        except ValueError:
            if previous is not None:
                climate.select(previous, basis, previous_analysis)
                climate.update_corrected(previous['period'] in PERIODS)
            else:
                climate.reset()
            raise
        self._guard_climate_report(binding)
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        self._hydrology_changed(binding)

    def _prepare_precipitation_context(self, binding):
        """Prepare before the observer starts; restore before it publishes Q."""
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return nullcontext()
        owner_ref = binding.basin_display_ref
        if owner_ref is not None:
            self._apply_linked_p0(binding, owner_ref, refresh=True, schedule=False)
            accepted = self._apply_linked_precipitation(binding, owner_ref, automatic=True, schedule=False)
            if not accepted and binding.precipitation_blocked is not None:
                raise ValueError(binding.precipitation_blocked)
        if binding.precipitation_blocked is not None:
            raise ValueError(binding.precipitation_blocked)
        if binding.p0_blocked is not None:
            raise ValueError(binding.p0_blocked)
        self._sync_climate_context(binding)
        self._refresh_climate_rain(binding)
        if self._selected_period(binding.dialog) in PERIODS:
            return nullcontext()  # Direct CAUMAX formula uses txtCorrectedRainfall.
        if binding.dialog.chkOrdinaryMaxFlood.isChecked() and self._external_series(binding):
            # External results are individual events, never part of a GEV fit.
            values = self._reference_rainfall(binding)
            if not values or any(values.get(t) is None for t in PERIODS):
                self._block_precipitation(binding)
                raise ValueError(binding.precipitation_blocked)
        else:
            values = self._study_rainfall(binding)
        if values is not None and len(values) != len(PERIODS):
            # A closed analysis can leave a valid but incomplete direct
            # series. Never fill gaps for a new fitted event from another basin.
            raise ValueError('Se necesitan los seis cuantiles CEDEX para calcular el caudal interpolado o la MCO.')
        climate = binding.climate_adjustment
        if climate is not None and climate.selection is not None and climate.factor != 1.0:
            if values is None:
                values = getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None)
            if not isinstance(values, dict):
                self._automatic_error(binding, 'No hay cuantiles Pd válidos para aplicar Ccc.')
                raise ValueError('No hay cuantiles Pd válidos para aplicar Ccc.')
            values = climate.scaled_series(values)
        return self._precipitation_rain_context(binding, dict(values)) if values is not None else nullcontext()

    def _current_precipitation_series(self, binding):
        if (self._running and self._bindings.get(id(binding.dialog)) is binding
                and binding.basin_ready and binding.precipitation_blocked is None):
            if active_state(binding.dialog) or self._external_series(binding) or (
                    binding.precipitation_series is not None and binding.precipitation_basis is not None
                    and binding.precipitation_basis[0] == self._display_basis(binding)):
                values = self._climate_frequency_series(binding)
                return dict(values) if values is not None else None
            climate = binding.climate_adjustment
            if climate is not None and climate.selection is not None:
                values = climate.scaled_series(getattr(getattr(binding.dialog, 'basinCalc', None), 'rain', None))
                return dict(values) if values is not None else None
        return None

    def _apply_linked_p0(self, binding, owner_ref, *, refresh=False, schedule=True):
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or owner_ref is not binding.basin_display_ref):
            return
        free = binding.small.source_basin() if owner_ref is None and binding.small is not None else None
        display = free or self._linked_basin(binding)
        read_p0 = getattr(display, 'rational_p0_input', None)
        result = read_p0() if callable(read_p0) else None
        if result is None:
            return
        fingerprint, source, mean = result
        text = f'{mean:.2f}' if mean is not None and math.isfinite(mean) and mean >= 0 else None
        current = (fingerprint, source, text)
        if free is None and not self._basin_input_matches(binding, display):
            return
        native = binding.dialog
        field = getattr(native, 'txtP0', None)
        if not self._accepts_transfer(binding, field) or not field.isEnabled():
            return
        basis = self._display_basis(binding)
        if binding.p0_basis is not None and binding.p0_basis != basis:
            self._clear_linked_p0(binding)
        previous = binding.applied_basin_p0
        if text is None:
            if source in ('external', 'adr100', 'miteco500', 'internal', 'siose'):
                self._block_p0(binding)
            elif previous != current or binding.p0_blocked is not None:
                was_selected = binding.p0_blocked is not None or (previous is not None and previous[1] != 'none')
                binding.applied_basin_p0 = current
                self._clear_linked_p0(binding, restore_values=True)
                if schedule and was_selected and not refresh:
                    self._hydrology_changed(binding, basin_parameters=True)
            return
        recovered = self._unblock_p0(binding)
        if not refresh and current == previous and not recovered:
            return
        binding.applied_basin_p0 = current
        state = self._remember_morphology_input(binding, 'txtP0')
        binding.p0_basis = basis
        changed = not self._same_morphology_value(field.text(), float(text))
        running = binding.automatic_running
        binding.automatic_running = True
        try:
            if changed:
                field.setText(text)
            self._mark_morphology_input(binding, state)
        finally:
            binding.automatic_running = running
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        # Switching layers counts even when both means round to the same P₀.
        selected = not refresh and (recovered or current != previous)
        if schedule and (selected or changed or recovered or binding.flow_result is None):
            self._hydrology_changed(binding, basin_parameters=selected)

    def sync_free_basin_inputs(self, binding, source, *, climate=False):
        """Refresh from the committed basin that owns the form's D8 study."""
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or not binding.basin_ready or binding.dialog.property(MANUAL_PROPERTY)
                or binding.small is None or binding.small.source_basin() is not source):
            return
        try:
            self._apply_linked_p0(binding, None)
            self._apply_linked_torrentiality(binding, None)
            self._apply_linked_precipitation(binding, None)
            if climate:
                # The period entered in the form owns its calculation. A
                # rainfall query for another period cannot change that T.
                selection = source._free_climate.selection()
                if selection is None or selection['period'] == self._selected_period(binding.dialog):
                    self._apply_climate_selection(binding, source, selection, free=True)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, str(error))

    def register_basin_display(self, native_dialog, dialog):
        """Let a live detailed preview own the drawing, not the native overlay."""
        binding = self._bindings.get(id(native_dialog))
        if binding is None:
            return
        owner_ref = weakref.ref(dialog)
        binding.basin_parameters_pending = False
        binding.basin_display_ref = owner_ref
        binding.rainfall_sync_key = None
        binding.basin_display_query = getattr(dialog, '_native_query', getattr(dialog, 'query', None))
        binding.basin_display_basis = self._display_basis(binding) if binding.basin_ready else None
        native = (getattr(binding.basin_display_query, 'rational_context', None) or {}).get('native', {})
        if binding.value_presentation is not None and isinstance(native.get('rainfall_mm'), dict):
            binding.value_presentation.set_rainfall_references(native['rainfall_mm'])
        binding.applied_basin_p0 = None
        self._queue_linked_morphology(binding)
        self._queue_linked_torrentiality(binding)
        self._queue_linked_precipitation(binding)
        if self._linked_basin(binding) is not None:
            self._queue_linked_storm_inputs(binding)
            dialog.set_rational_input_handler(
                lambda key, value: self._apply_morphology_input(binding, dialog, key, value))
            climate_handler = getattr(dialog, 'set_rational_climate_handler', None)
            if callable(climate_handler):
                climate_handler(
                    lambda: self._selected_period(binding.dialog),
                    lambda record: self._apply_climate_selection(binding, dialog, record),
                    lambda: binding.climate_adjustment.selection if binding.climate_adjustment else None,
                    lambda: binding.basin_ready and not binding.calculating
                    and not binding.recalculate_parameters and not binding.automatic_running)
            if callable(getattr(dialog, 'rational_p0_input', None)):
                sync_p0 = lambda: self._apply_linked_p0(binding, owner_ref)
                dialog.basin_hydrology_widget.changed.connect(sync_p0, Qt.QueuedConnection)
            if callable(getattr(dialog, 'rational_precipitation_input', None)):
                table = getattr(dialog.basin_hydrology_widget, 'rainfall_table', None)
                if hasattr(table, 'edits_requested'):
                    self._connect(binding, table.edits_requested,
                                  lambda changes: self._rainfall_edited(binding, owner_ref, changes),
                                  external_sender=table)
                self._connect(binding, dialog.basin_hydrology_widget.changed,
                              lambda *unused: self._queue_linked_precipitation(binding, owner_ref),
                              external_sender=dialog.basin_hydrology_widget)
            torrentiality = getattr(dialog, 'torrentiality_changed', None)
            if torrentiality is not None:
                self._connect(binding, torrentiality,
                              lambda *unused: self._queue_linked_torrentiality(binding, owner_ref),
                              external_sender=dialog)
        release = lambda *unused: self._release_basin_display(binding, owner_ref)
        dialog.finished.connect(release)
        dialog.destroyed.connect(release)

    def _release_basin_display(self, binding, owner_ref):
        if (self._bindings.get(id(binding.dialog)) is not binding
                or binding.basin_display_ref is not owner_ref):
            return
        binding.pending_save = None
        if binding.basin_parameters_pending:
            binding.basin_parameters_pending = False
            if not binding.recalculate_parameters:
                binding.recalculation_timer.stop()
        # Closing the analysis keeps its transferred values in CAUMAX; retain
        # their red labels/precision presentation until a native reset, a new
        # terrain transition, or unloading the integration.
        binding.morphology_signature = None
        binding.torrentiality_signature = None
        binding.precipitation_signature = None
        # A pending rain update may already accompany a new area/Tc. Closing
        # its analysis cannot certify the previous rainfall for that basin.
        # Keep the block until another committed analysis or native reset.
        self._unblock_morphology(binding)
        if binding.p0_blocked is not None:
            self._clear_linked_p0(binding, restore_values=True)
        binding.basin_display_ref = None
        binding.basin_display_query = binding.basin_display_basis = None
        binding.applied_basin_p0 = None
        self._refresh_unlinked_consulted_rainfall(binding)
        owner = owner_ref()
        try:
            analysis = getattr(owner, 'analysis', None)
            if analysis is None or getattr(owner, '_delineation_cleared', False):
                return
            # Closing a fine or unchecked result must not bring a hidden
            # native 500 m polygon back over the currently visible layers.
            if (min(analysis.cell_width, analysis.cell_height) == 500
                    and owner._preview_group_visible()
                    and owner._preview_outline_visible('original')):
                self._restore_native_outline(binding)
        except (AttributeError, RuntimeError):
            pass

    def set_active_basin_resolution(self, native_dialog, key):
        """Keep the native coarse overlay in step with the displayed basin.

        Both the D8 panel and the detailed basin dialog can select a
        resolution. The native rubber band is a canvas item, so switching a
        layer-tree group off cannot hide it. A live detailed preview supplies
        its own 500 m drawing too; suppress the duplicate native polygon for
        as long as that preview owns the basin display.
        """
        binding = self._bindings.get(id(native_dialog))
        if binding is None:
            return
        self._queue_linked_morphology(binding)
        self._queue_linked_torrentiality(binding)
        self._queue_linked_precipitation(binding)
        owner = binding.basin_display_ref() if binding.basin_display_ref is not None else None
        detailed = owner is not None and getattr(owner, 'analysis', None) is not None
        # CAUMAX retains its native red polygon after a fine delineation.
        # Temporarily hide it so QGIS shows the selected improved watershed,
        # not the superposition of a coarse and a fine basin. Preserve the
        # user's native visibility for returning to a native-only 500 m view.
        original = getattr(binding.dialog, 'rubberBand', None)
        try:
            if (original is not None and callable(getattr(original, 'setVisible', None))
                    and callable(getattr(original, 'isVisible', None))):
                if str(key) == '500' and not detailed:
                    self._restore_native_outline(binding)
                else:
                    if binding.hidden_native_outline is not original:
                        self._restore_native_outline(binding)
                        binding.hidden_native_outline = original
                        binding.native_outline_visibility = bool(original.isVisible())
                    original.setVisible(False)
        except RuntimeError:
            binding.hidden_native_outline = binding.native_outline_visibility = None

    @staticmethod
    def _restore_native_outline(binding):
        original, previous = binding.hidden_native_outline, binding.native_outline_visibility
        binding.hidden_native_outline = binding.native_outline_visibility = None
        if original is not None and previous is not None:
            try:
                original.setVisible(bool(previous))
            except RuntimeError:
                pass

    def open_layers_dialog(self, native_dialog):
        """Open the complete D8 tools in a separate, non-modal QGIS window."""
        binding = self._bindings.get(id(native_dialog))
        if not self._running or binding is None:
            return
        from .improved_layers import remove_improved_folder_group
        remove_improved_folder_group()
        existing = binding.layers_dialog
        if existing is not None:
            try:
                existing.show()
                existing.raise_()
                existing.activateWindow()
                return
            except RuntimeError:
                binding.layers_dialog = binding.panel = binding.scroll = None
        window = None
        try:
            # Qt.Window gives a real floating dialog even with a QDialog parent.
            # Non-modal is intentional: users must be able to inspect the QGIS
            # map and use the manual outlet-selection tools while it is open.
            from .rational_layers_dialog import RationalLayersDialog
            window = RationalLayersDialog(binding.dialog, Qt.Window)
            window.setObjectName('HidroCAUMAXRationalLayersDialog')
            window.setWindowTitle('HidroCAUMAX · Generación capas resolución mejorada')
            window.setModal(False)
            window.setAttribute(Qt.WA_DeleteOnClose, True)
            layout = QVBoxLayout(window)
            layout.setContentsMargins(9, 9, 9, 9)
            scroll = QScrollArea(window)
            scroll.setObjectName('HidroCAUMAXRationalLayersScroll')
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            from .rational_layers_panel import RationalLayersPanel
            panel = RationalLayersPanel(
                self.iface, lambda: self._context(binding), scroll,
                on_basin_refined=lambda key, analysis, query:
                    self._notify_basin_refined(binding, key, analysis, query))
            scroll.setWidget(panel)
            layout.addWidget(scroll, 1)
            footer = QHBoxLayout()
            footer.addStretch(1)
            close_button = QPushButton('Cerrar', window)
            close_button.setObjectName('HidroCAUMAXRationalLayersClose')
            close_button.clicked.connect(window.close)
            footer.addWidget(close_button)
            layout.addLayout(footer)
            binding.layers_dialog, binding.scroll, binding.panel = window, scroll, panel
            window.finished.connect(lambda *unused: self._layers_closed(binding, window))
            window.fit_content(panel, scroll)
            binding.error.hide()
            window.show()
            self._refresh(binding)
        except Exception as error:
            if window is not None:
                try:
                    window.close()
                except RuntimeError:
                    pass
            if binding.panel is not None:
                self._layers_closed(binding, binding.layers_dialog)
            binding.error.setText('No se pudo abrir la generación de capas: ' + str(error))
            binding.error.show()

    @staticmethod
    def _layers_closed(binding, window):
        """Cancel workers and release the panel whenever its window closes."""
        if binding.layers_dialog is not window:
            return
        panel = binding.panel
        binding.layers_dialog = binding.scroll = binding.panel = None
        if panel is not None:
            try:
                panel.dispose()
            except RuntimeError:
                pass

    def _detach(self, key, *, destroying=False, native_closed=False):
        binding = self._bindings.pop(key, None)
        if binding is None:
            return
        if binding.small is not None:
            binding.small.dispose(destroying)
        if binding.manual_mode is not None:
            try:
                pinned = binding.manual_mode.deactivate(destroying=destroying, keep_pinned=native_closed)
                if pinned is not None:
                    self._pinned_manual.add(pinned)
                    pinned.finished.connect(lambda *args: self._pinned_manual.discard(pinned))
            except RuntimeError:
                pass
        self._restore_precipitation_rain(binding)
        if getattr(binding.dialog, _PRECIPITATION_CONTEXT, None) is binding.precipitation_context:
            if binding.previous_precipitation_context is _MISSING:
                delattr(binding.dialog, _PRECIPITATION_CONTEXT)
            else:
                setattr(binding.dialog, _PRECIPITATION_CONTEXT, binding.previous_precipitation_context)
        if getattr(binding.dialog, _PRECIPITATION_SERIES, None) is binding.precipitation_series_reader:
            if binding.previous_precipitation_series_reader is _MISSING:
                delattr(binding.dialog, _PRECIPITATION_SERIES)
            else:
                setattr(binding.dialog, _PRECIPITATION_SERIES, binding.previous_precipitation_series_reader)
        if not destroying:
            if self._reset_climate(binding):
                self._clear_native_flow(binding)
                binding.flow_result = binding.flow_signature = None
            binding.recalculation_timer.stop()
            if binding.precipitation_blocked is not None:
                # Leaving the integration cannot make a newer A/Tc and older
                # Pd a valid native calculation. Require fresh parameters,
                # while preserving the original calculator and its geometry.
                binding.basin_ready = binding.parameters_validated = False
                binding.flow_result = binding.flow_signature = None
                running = binding.automatic_running
                binding.automatic_running = True
                try:
                    rain = getattr(binding.dialog, 'txtRainfall', None)
                    if rain is not None:
                        rain.clear()
                    self._clear_native_flow(binding)
                    button = getattr(binding.dialog, 'btnCalculate', None)
                    if button is not None:
                        button.setEnabled(False)
                finally:
                    binding.automatic_running = running
            self._unblock_morphology(binding)
            self._clear_linked_morphology(binding)
            self._clear_linked_torrentiality(binding)
            self._clear_linked_p0(binding)
            self._clear_linked_precipitation(binding)
            if binding.intermediate_edits is not None:
                if binding.intermediate_edits.active:
                    self._clear_native_flow(binding)
                binding.intermediate_edits.dispose()
            if binding.hidromet is not None:
                binding.hidromet.dispose()
            if binding.value_presentation is not None:
                binding.value_presentation.dispose()
            if binding.decimal_presentation is not None:
                binding.decimal_presentation.dispose()
        for signal, slot, external_sender in binding.connections:
            if destroying and (external_sender is None or sip.isdeleted(external_sender)):
                continue  # Qt disconnects native child signals during destruction.
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if binding.layers_dialog is not None:
            try:
                binding.layers_dialog.close()
            except RuntimeError:
                pass
        if binding.panel is not None:
            self._layers_closed(binding, binding.layers_dialog)
        if destroying:
            return
        try:
            restore_height = binding.dialog.height() == binding.fitted_height
            restore_width = binding.dialog.width() == binding.fitted_width
            button = binding.container.findChild(QPushButton, SAVE_BUTTON_NAME)
            if button is not None and button.property(EXPORT_OWNER_PROPERTY):
                _place_export_button(binding.dialog, button, grouped=False)
            self._restore_native_layout(binding)
            self._restore_native_outline(binding)
            binding.dialog.layout().removeWidget(binding.container)
            binding.container.setParent(None)
            binding.container.deleteLater()
            if binding.native_layout_controller is not None:
                binding.native_layout_controller.dispose()
            elif restore_height and binding.native_height is not None:
                binding.dialog.layout().activate()
                binding.dialog.resize(binding.native_width if restore_width else binding.dialog.width(),
                                      binding.native_height)
        except RuntimeError:
            pass
