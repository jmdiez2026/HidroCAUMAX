"""Reversible, dialog-local access to terrain generation in Método racional.

The native calculator and installed CAUMAX files remain untouched. Coordinates
belong to the canvas CRS at entry time; a later canvas CRS change does not
reinterpret the numbers already present in the fields.
"""
from dataclasses import dataclass, field
import math
from pathlib import Path
import sys
import weakref

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QTimer, Qt
from qgis.PyQt.QtGui import QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QApplication, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsCsException)

from .rational_export import (BUTTON_NAME as SAVE_BUTTON_NAME,
    ACTION_FRAME_NAME, ACTION_BUTTON_STYLE, EXPORT_OWNER_PROPERTY, SAVE_CLOSURE_NAME,
    compact_gea_button, _place_export_button)
from .rational_frequency import PERIODS, capture_frequency
from .caumax_bridge import ANALYSIS_BUTTON_COLORS, LOGO_PATH
from .rational_basin import rational_query_with_flow, same_rational_reference


RATIONAL_CRS = 'EPSG:25830'  # CAUMAX's native outletPoint() is UTM 30N, never canvas CRS.
BUTTON_NAME = 'btnGenerarCapasResolucionMejoradaHidroCAUMAX'
PANEL_NAME = 'HidroCAUMAXRationalLayersContainer'
BASIN_BUTTON_NAME = 'btnCuencaHidrograficaRacionalHidroCAUMAX'
BASIN_BUTTON_STYLE = '''
QPushButton { border: 1px solid #12395F; border-radius: 3px; padding: 2px 6px; }
''' + ANALYSIS_BUTTON_COLORS
_FLOW_INPUTS = ('txtArea', 'txtConcentrationTime', 'txtI1Id', 'txtRainfall',
                'txtIntensityFactor', 'txtP0', 'txtP0Corrector', 'txtUniformity',
                'txtCorrectedRainfall', 'txtP0CorrectorReturnPeriod', 'txtRainfallCorrection')
_MORPHOLOGY_FIELDS = {'area_km2': 'txtArea', 'tc_h': 'txtConcentrationTime',
                      'tc_10_85_h': 'txtConcentrationTime'}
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
    coordinates_edited: bool = False
    automatic_running: bool = False
    body_scroll: object = None
    body_host: object = None
    body_items: list = field(default_factory=list)
    native_compact_layouts: list = field(default_factory=list)
    collapsed_geometry: object = None
    auto_geometry: object = None
    fitting: bool = False
    basin_button: object = None
    closure_button: object = None
    native_height: object = None
    native_width: object = None
    fitted_height: object = None
    fitted_width: object = None
    decimal_presentation: object = None
    hidden_native_outline: object = None
    native_outline_visibility: object = None
    basin_display_ref: object = None
    basin_display_query: object = None
    basin_display_basis: object = None
    applied_basin_p0: tuple | None = None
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
    flow_signature: object = None
    query_opened: bool = False
    basin_message: str = 'Primero calcula las variables intermedias en Método racional.'


class RationalLayersBridge(QObject):
    """Own the native buttons and an independent, modeless D8-generation window."""
    def __init__(self, iface, on_basin_requested=None, on_query_started=None,
                 on_basin_refined=None):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self.on_basin_requested = on_basin_requested
        self.on_query_started = on_query_started
        self.on_basin_refined = on_basin_refined
        self._running = False
        self._bindings = {}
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
        self.timer.stop()
        for key in tuple(self._bindings):
            self._detach(key)

    def _canvas_crs(self):
        return QgsCoordinateReferenceSystem(self.iface.mapCanvas().mapSettings().destinationCrs())

    @staticmethod
    def _native_crs():
        return QgsCoordinateReferenceSystem(RATIONAL_CRS)

    @staticmethod
    def _fields(dialog):
        return dialog.txtX.text(), dialog.txtY.text()

    def _context(self, binding):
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
        dem, directions = _layer_paths(binding.dialog)
        return RationalTerrainQuery(x, y, crs, dem, directions)

    def start_map_selection(self, native_dialog):
        """Activate CAUMAX's existing picker without changing the current query.

        Starting the picker does not invalidate results or alter map layers.
        A completed pick triggers the native parameter and flow calculations.
        """
        binding = self._bindings.get(id(native_dialog))
        if not self._running or binding is None or binding.calculating:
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
        return True

    @staticmethod
    def _selected_period(dialog):
        ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
        if ordinary is not None and ordinary.isChecked():
            return None
        combo = getattr(dialog, 'comboReturnPeriod', None)
        try:
            period = float(combo.currentText()) if combo is not None else 0
        except ValueError:
            return None
        return period if 2 <= period <= 500 else None

    def _schedule_recalculation(self, binding, *, parameters=False):
        if binding.automatic_running or binding.calculating:
            return
        binding.recalculate_parameters |= parameters
        if binding.basin_ready or binding.recalculate_parameters:
            binding.recalculation_timer.start()

    def _native_inputs_ready(self, binding):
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
                or binding.calculating or binding.automatic_running or binding.picked_point_request):
            return
        binding.automatic_running = True
        try:
            if binding.recalculate_parameters and not self._recalculate_native_parameters(binding):
                return
            flow = getattr(dialog, 'btnCalculate', None)
            if binding.basin_ready and flow is not None and flow.isEnabled() and self._native_inputs_ready(binding):
                flow.click()
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            self._automatic_error(binding, 'No se pudo completar el cálculo automático. ' + str(error))
        finally:
            binding.automatic_running = False

    def _recalculate_native_parameters(self, binding):
        dialog = binding.dialog
        parameters = getattr(dialog, 'btnCalculateParameters', None)
        if parameters is None or not parameters.isEnabled():
            return False
        if self._selected_period(dialog) is None and not dialog.chkOrdinaryMaxFlood.isChecked():
            return False
        try:
            self._context(binding)
        except ValueError:
            return False
        # A period change updates its rainfall and regional multiplier. Keep
        # manual edits that belong to this same basin and apply to any period.
        same_basin = binding.basin_ready
        edits = []
        if same_basin:
            for name in _PERIOD_INDEPENDENT_EDITS:
                widget = getattr(dialog, name, None)
                if getattr(widget, 'hasBeenEdited', False):
                    edits.append((widget, widget.text()))
        parameters.click()
        if not binding.basin_ready:
            return False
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
        return (binding.generation, self._fields(dialog), self._source_signature(dialog), fields,
                period.currentText() if period is not None else None,
                ordinary.isChecked() if ordinary is not None else None)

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

    def _invalidate_flow(self, binding):
        binding.flow_result = binding.flow_signature = None
        self._notify_query_changed(binding)

    def _invalidate_basin(self, binding, message):
        binding.basin_ready = binding.parameters_validated = False
        binding.basin_stamp = binding.source_signature = None
        binding.generation += 1
        binding.basin_message = message
        self._invalidate_flow(binding)
        if binding.basin_button is not None:
            binding.basin_button.setEnabled(False)
            binding.basin_button.setToolTip(message)

    def _hydrology_changed(self, binding, *, period=False):
        if not binding.calculating and not binding.automatic_running:
            if binding.basin_ready or binding.flow_result is not None:
                self._clear_native_flow(binding)
            self._invalidate_flow(binding)
            self._sync_basin(binding)
            if binding.basin_ready or binding.recalculate_parameters:
                self._schedule_recalculation(binding, parameters=period)

    def _accept_parameters(self, binding, *, observed):
        button = getattr(binding.dialog, 'btnCalculate', None)
        if button is None or not button.isEnabled():
            raise ValueError('Primero completa el cálculo de variables intermedias en Método racional.')
        binding.basin_stamp = self._basin_stamp(binding.dialog)
        binding.source_signature = self._source_signature(binding.dialog)
        binding.basin_ready = True
        binding.parameters_validated = observed
        binding.basin_message = ('Abrir la cuenca delineada por Método racional. '
                                 'El caudal queda pendiente hasta completar su cálculo.')

    def _sync_basin(self, binding):
        if binding.calculating:
            binding.basin_button.setEnabled(False)
            return
        if binding.basin_ready:
            try:
                if (self._source_signature(binding.dialog) != binding.source_signature
                        or self._basin_stamp(binding.dialog) != binding.basin_stamp):
                    raise ValueError('La cuenca o las capas de cálculo han cambiado. Recalcula las variables intermedias.')
                if binding.flow_result is not None and self._flow_signature(binding) != binding.flow_signature:
                    self._invalidate_flow(binding)
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
                self._invalidate_basin(binding, str(error))
        binding.basin_button.setEnabled(binding.basin_ready and self.on_basin_requested is not None)
        binding.basin_button.setToolTip(binding.basin_message)

    def calculation_started(self, dialog, stage):
        """Receive the reversible native-calculation observer's start signal."""
        binding = self._bindings.get(id(dialog))
        if binding is None or not self._running:
            return
        binding.recalculation_timer.stop()
        binding.recalculate_parameters = False
        if stage == 'parameters':
            self._invalidate_basin(binding, 'Calculando las variables intermedias de la cuenca…')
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
        binding.basin_button.setEnabled(False)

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
                        binding.flow_signature = signature
                        try:
                            frequency = capture_frequency(dialog, event, include_ordinary=True)
                        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
                            frequency = None
                        if frequency is not None:
                            points = {point.period: point for point in frequency.points}
                            binding.flow_result['frequency'] = {
                                'flows': [points[p].flow for p in PERIODS],
                                'maximum_period': 25 if period <= 25 and
                                points[100].origin == 'No aplicable' else 500,
                            }
                            ordinary = frequency.ordinary_flood
                            if ordinary is not None:
                                binding.flow_result['frequency']['ordinary_flood'] = {
                                    'period': ordinary.period, 'flow': ordinary.flow,
                                }
                        binding.error.hide()
                binding.flow_start = None
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            if stage == 'parameters':
                self._invalidate_basin(binding, str(error))
            else:
                self._invalidate_flow(binding)
        self._sync_basin(binding)
        # CAUMAX intentionally blocks textChanged on I1/Id and intensity.
        # Their numeric values still change, so refresh the comma overlay.
        if binding.decimal_presentation is not None:
            binding.decimal_presentation.sync()
        self._publish_linked_query(binding)
        owner = binding.basin_display_ref
        if owner is not None and binding.basin_ready:
            refresh = stage == 'parameters' and not binding.automatic_running
            QTimer.singleShot(0, lambda: self._apply_linked_p0(binding, owner, refresh=refresh))

    def _request_basin(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return
        self._sync_basin(binding)
        if not binding.basin_ready or binding.calculating or self.on_basin_requested is None:
            return
        try:
            display = self._linked_basin(binding)
            if display is not None:
                self._publish_linked_query(binding)
                display.show()
                display.raise_()
                display.activateWindow()
                return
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
                if binding.decimal_presentation is not None:
                    binding.decimal_presentation.sync()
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
        native_height = dialog.height()
        native_width = dialog.width()
        container = QWidget(dialog)
        container.setObjectName(PANEL_NAME)
        container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(container)
        frame.setObjectName(ACTION_FRAME_NAME)
        frame.setStyleSheet(f'QFrame#{ACTION_FRAME_NAME} {{ border: 1px solid #7EB4D0; '
                           'border-radius: 3px; background-color: #F2F9FD; }')
        rows = QGridLayout(frame)
        rows.setContentsMargins(5, 3, 5, 3)
        rows.setHorizontalSpacing(6)
        rows.setVerticalSpacing(3)
        rows.setColumnStretch(1, 1)
        action_row = QHBoxLayout()
        action_row.setObjectName('HidroCAUMAXPrimaryActions')
        action_row.setContentsMargins(0, 0, 0, 0)
        action_row.setSpacing(6)
        rows.addLayout(action_row, 0, 1)
        closure_button = QPushButton('Guardar Cierre', frame)
        closure_button.setObjectName(SAVE_CLOSURE_NAME)
        closure_button.setStyleSheet(ACTION_BUTTON_STYLE)
        closure_button.setIcon(QIcon(str(
            Path(__file__).parent / 'assets' / 'guardar_cierre_modelo3.svg')))
        compact_gea_button(closure_button)
        closure_button.setToolTip('Guardar el punto exacto seleccionado en un SHP amarillo y cargarlo en QGIS.')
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
        action_row.addWidget(basin_button, 0, Qt.AlignLeft)
        action_row.addWidget(closure_button, 0, Qt.AlignLeft)
        action_row.addStretch()
        logo = QLabel(frame)
        logo.setObjectName('HidroCAUMAXSharedGEALogo')
        logo.setToolTip('GEA · Universidad de Valladolid')
        logo.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        pixmap = QPixmap(str(LOGO_PATH))
        if not pixmap.isNull():
            previous_height = closure_button.minimumHeight() + rows.verticalSpacing() + basin_button.minimumHeight()
            pixel_ratio = frame.devicePixelRatioF()
            logo_pixmap = pixmap.scaledToHeight(round(previous_height * .60 * pixel_ratio), Qt.SmoothTransformation)
            logo_pixmap.setDevicePixelRatio(pixel_ratio)
            logo.setPixmap(logo_pixmap)
        rows.addWidget(logo, 0, 0, Qt.AlignVCenter)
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
        from .native_decimal import RationalDecimalPresentation
        binding.decimal_presentation = RationalDecimalPresentation(dialog)
        binding.basin_button, binding.action_row = basin_button, action_row
        binding.closure_button = closure_button
        binding.recalculation_timer = QTimer(container)
        binding.recalculation_timer.setSingleShot(True)
        binding.recalculation_timer.setInterval(350)
        self._connect(binding, binding.recalculation_timer.timeout,
                      lambda: self._recalculate_native(binding))
        self._group_save_button(binding)
        binding.native_height = native_height
        binding.native_width = native_width
        key = id(dialog)
        self._bindings[key] = binding
        self._connect(binding, closure_button.clicked,
                      lambda checked=False: self._save_closure(binding))
        self._connect(binding, basin_button.clicked, lambda checked=False: self._request_basin(binding))
        for field_widget in (dialog.txtX, dialog.txtY):
            self._connect(binding, field_widget.textChanged, lambda *unused: self._coordinates_changed(binding))
        for field in binding.decimal_presentation.fields:
            if field.native in (dialog.txtX, dialog.txtY):
                self._connect(binding, field.editor.editingFinished, lambda: self._coordinates_committed(binding))
        for name in _FLOW_INPUTS:
            signal = getattr(getattr(dialog, name, None), 'textChanged', None)
            if signal is not None:
                self._connect(binding, signal, lambda *unused: self._hydrology_changed(binding))
        for name, signal_name in (('comboReturnPeriod', 'currentTextChanged'), ('chkOrdinaryMaxFlood', 'toggled')):
            signal = getattr(getattr(dialog, name, None), signal_name, None)
            if signal is not None:
                self._connect(binding, signal, lambda *unused: self._hydrology_changed(binding, period=True))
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
        self._connect(binding, dialog.finished, lambda *unused: self._detach(key))
        self._connect(binding, dialog.destroyed, lambda *unused: self._detach(key, destroying=True))
        try:
            self._accept_parameters(binding, observed=False)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            pass
        self._sync_basin(binding)
        # Let Qt refresh the nested group boxes' cached minimum sizes before
        # the queued height fit; fitting in the same turn keeps empty space.
        self._compact_native_layout(binding)
        QTimer.singleShot(0, lambda: self._fit_native_height(binding))

    @staticmethod
    def _group_save_button(binding):
        button = binding.dialog.findChild(QPushButton, SAVE_BUTTON_NAME)
        # A foreign or historical standalone export controller stays untouched.
        if button is not None and button.property(EXPORT_OWNER_PROPERTY):
            _place_export_button(binding.dialog, button)

    def _save_closure(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return
        try:
            from .improved_storage import suggested_closure_shapefile
            from .closure_layers import export_closure
            x, y = map(_number, self._fields(binding.dialog))
            suggested = suggested_closure_shapefile()
            path, selected = QFileDialog.getSaveFileName(
                binding.dialog, 'Guardar Cierre · SHP', str(suggested),
                'Shapefile (*.shp)')
            if not path:
                return
            if not Path(path).suffix:
                path += '.shp'
            target, _ = export_closure(x, y, self._native_crs(), path)
            binding.error.setText('Sección de cierre guardada en disco: ' + str(target))
            binding.error.show()
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(binding.dialog, 'Guardar Cierre', str(error))

    def _fit_native_height(self, binding):
        if not self._running or self._bindings.get(id(binding.dialog)) is not binding:
            return
        try:
            self._compact_native_layout(binding)
            dialog = binding.dialog
            dialog.layout().activate()
            # Native expanding spacers have a large preferred height; their
            # minimum excludes that empty space without changing any widget.
            height = max(1, dialog.minimumSizeHint().height())
            needed = binding.container.minimumSizeHint().width() + 16
            dialog.resize(max(binding.native_width, needed), height)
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
        if binding.native_compact_layouts:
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

    def _apply_morphology_input(self, binding, display, key, value):
        if not self._basin_input_matches(binding, display):
            raise ValueError('Completa el cálculo del cierre actual en Método Racional antes de aplicar el parámetro.')
        if key == 'area_km2' and value > 50:
            raise ValueError('El Método Racional admite una superficie de hasta 50 km².')
        field = getattr(binding.dialog, _MORPHOLOGY_FIELDS[key], None)
        if field is None or field.isReadOnly() or not field.isEnabled():
            raise ValueError('El campo del Método Racional no está disponible para editar.')
        field.setText(f'{value:.3f}' if value >= .001 else f'{value:g}')
        mark_as_edited = getattr(binding.dialog, 'setTextBoxAsEdited', None)
        if callable(mark_as_edited) and not getattr(field, 'hasBeenEdited', False):
            mark_as_edited(field)
        self._schedule_recalculation(binding)

    def _apply_linked_p0(self, binding, owner_ref, *, refresh=False):
        if (not self._running or self._bindings.get(id(binding.dialog)) is not binding
                or owner_ref is not binding.basin_display_ref):
            return
        display = self._linked_basin(binding)
        read_p0 = getattr(display, 'rational_p0_input', None)
        result = read_p0() if callable(read_p0) else None
        if result is None:
            return
        fingerprint, source, mean = result
        text = f'{mean:.2f}' if mean is not None else None
        previous = binding.applied_basin_p0
        current = (fingerprint, source, text)
        if (not refresh and current == previous) or not self._basin_input_matches(binding, display):
            return
        native = binding.dialog
        field = getattr(native, 'txtP0', None)
        if field is None or field.isReadOnly() or not field.isEnabled():
            return
        binding.applied_basin_p0 = current
        if text is None:
            # A completed result with no valid cells replaces a previous mean.
            # Restore the native P₀ only when the automatic value is still in use.
            native_p0 = getattr(native.basinCalc, 'p0', None)
            if (previous is not None and previous[-1] == field.text()
                    and native_p0 is not None and math.isfinite(native_p0)):
                field.setText(f'{native_p0:.2f}')
                field.setStyleSheet('color: black;')
                field.hasBeenEdited = False
                self._schedule_recalculation(binding)
            return
        changed = field.text() != text or not getattr(field, 'hasBeenEdited', False)
        field.setText(text)
        if not getattr(field, 'hasBeenEdited', False):
            native.setTextBoxAsEdited(field)
        if changed or binding.flow_result is None:
            self._schedule_recalculation(binding)

    def register_basin_display(self, native_dialog, dialog):
        """Let a live detailed preview own the drawing, not the native overlay."""
        binding = self._bindings.get(id(native_dialog))
        if binding is None:
            return
        owner_ref = weakref.ref(dialog)
        binding.basin_display_ref = owner_ref
        binding.basin_display_query = getattr(dialog, '_native_query', getattr(dialog, 'query', None))
        binding.basin_display_basis = self._display_basis(binding) if binding.basin_ready else None
        binding.applied_basin_p0 = None
        if self._linked_basin(binding) is not None:
            dialog.set_rational_input_handler(
                lambda key, value: self._apply_morphology_input(binding, dialog, key, value))
            if callable(getattr(dialog, 'rational_p0_input', None)):
                sync_p0 = lambda: self._apply_linked_p0(binding, owner_ref)
                dialog.basin_hydrology_widget.changed.connect(sync_p0, Qt.QueuedConnection)
                QTimer.singleShot(0, sync_p0)
        release = lambda *unused: self._release_basin_display(binding, owner_ref)
        dialog.finished.connect(release)
        dialog.destroyed.connect(release)

    def _release_basin_display(self, binding, owner_ref):
        if (self._bindings.get(id(binding.dialog)) is not binding
                or binding.basin_display_ref is not owner_ref):
            return
        binding.basin_display_ref = None
        binding.basin_display_query = binding.basin_display_basis = None
        binding.applied_basin_p0 = None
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

    def _detach(self, key, *, destroying=False):
        binding = self._bindings.pop(key, None)
        if binding is None:
            return
        if not destroying:
            binding.recalculation_timer.stop()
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
            if restore_height and binding.native_height is not None:
                binding.dialog.layout().activate()
                binding.dialog.resize(binding.native_width if restore_width else binding.dialog.width(),
                                      binding.native_height)
        except RuntimeError:
            pass
