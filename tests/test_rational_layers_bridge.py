"""Live Qt lifecycle and coordinate contracts for the native drainage panel."""
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip, uic
from qgis.PyQt.QtCore import QEvent, QObject, QRect, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QIcon, QPalette, QPixmap
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry,
                       QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint, QgsRubberBand

from caumax_consulta.caumax_bridge import LOGO_PATH, NativeQuery
# Import before patch.dict(sys.modules) so the restored package and its mocks
# always refer to the same project opener across consecutive tests.
from caumax_consulta import project_native_restore
from caumax_consulta.rational_layers_bridge import BASIN_BUTTON_NAME, BUTTON_NAME, PANEL_NAME, RationalLayersBridge


class _PointTool(QObject):
    canvasClicked = pyqtSignal(object, object)


class _CompletingMapTool(QgsMapToolEmitPoint):
    complete = pyqtSignal()


class RationalMethodDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        root = QVBoxLayout(self)
        self.body = QWidget(self)
        body = QVBoxLayout(self.body)
        self.txtX, self.txtY = QLineEdit(self.body), QLineEdit(self.body)
        self.txtX.setObjectName('txtX')
        self.txtY.setObjectName('txtY')
        body.addWidget(self.txtX)
        body.addWidget(self.txtY)
        root.addWidget(self.body)
        self.horizontalLayout_2 = QHBoxLayout()
        self.btnClose = QPushButton('Cerrar', self)
        self.horizontalLayout_2.addStretch()
        self.horizontalLayout_2.addWidget(self.btnClose)
        root.addLayout(self.horizontalLayout_2)
        self.basinCalc = None
        self.btnCalculate = QPushButton('Calcular caudal', self)
        self.btnCalculate.hide()
        self.txtP0, self.txtResultFlow, self.txtResultReturnPeriod = (QLineEdit(text,self)
                                                                  for text in ('12','27','100'))
        for field in (self.txtP0,self.txtResultFlow,self.txtResultReturnPeriod):
            field.hide()
        self.comboReturnPeriod = QComboBox(self)
        self.comboReturnPeriod.addItems(['5','100'])
        self.comboReturnPeriod.setCurrentText('100')
        self.comboReturnPeriod.hide()
        self.comboReturnPeriod.currentTextChanged.connect(lambda *_:self.btnCalculate.setEnabled(False))
        self.chkOrdinaryMaxFlood = QCheckBox(self)
        self.chkOrdinaryMaxFlood.hide()
        self.tool = _PointTool(self)
        self.tool.canvasClicked.connect(self.updatePoint)

    def updatePoint(self, point, *unused):
        self.txtX.setText(f'{point.x():.1f}')
        self.txtY.setText(f'{point.y():.1f}')


RationalMethodDialog.__module__ = '_hidro_rational_layers_test.rationalmethoddialog'


class HeldPanel(QWidget):
    def __init__(self, iface, context_getter, parent, on_basin_refined=None):
        super().__init__(parent)
        self.context_getter = context_getter
        self.refresh_context = Mock()
        self.dispose = Mock()
        layout = QVBoxLayout(self)
        label = QLabel('Generación capas resolución mejorada', self)
        label.setMinimumHeight(300)
        layout.addWidget(label)


class RationalLayersBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()
        font_path = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts/segoeui.ttf'
        if font_path.is_file():
            QFontDatabase.addApplicationFont(str(font_path))

    def setUp(self):
        screen = patch('caumax_consulta.native_dialog_resize._available_geometry',
                       return_value=QRect(0, 0, 1920, 1080))
        screen.start()
        self.addCleanup(screen.stop)
        self.window = QMainWindow()
        # Match the native QGIS Windows dialog and avoid a missing offscreen
        # system font inflating the action row after its queued logo update.
        self.window.setFont(QFont('Segoe UI', 8))
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas)
        self.temp = tempfile.TemporaryDirectory()
        self.paths = {}
        for key in ('MDT', 'FLOWDIRS'):
            path = Path(self.temp.name)/(key+'.tif')
            path.write_bytes(b'Only the file path contract is read by the bridge.')
            self.paths[key] = str(path)
        native = ModuleType(RationalMethodDialog.__module__)
        native.RationalMethodDialog = RationalMethodDialog
        layers = ModuleType('_hidro_rational_layers_test.layers')
        layers.MDT, layers.FLOWDIRS = 'MDT', 'FLOWDIRS'
        layers.getLayerPath = self.paths.__getitem__
        panel_module = ModuleType('caumax_consulta.rational_layers_panel')
        panel_module.RationalLayersPanel = HeldPanel
        self.modules = patch.dict(sys.modules, {
            native.__name__: native, layers.__name__: layers,
            panel_module.__name__: panel_module,
        })
        self.modules.start()
        loader = patch('caumax_consulta.improved_layers.load_improved_layers', return_value={'failed': []})
        self.load_improved = loader.start()
        self.addCleanup(loader.stop)
        self.dialog = RationalMethodDialog(self.window)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.txtX.setText('342324.8')
        self.dialog.txtY.setText('4709533.9')
        self.dialog.resize(650, 600)
        self.dialog.show()
        self.app.processEvents()
        self.bridge = RationalLayersBridge(self.iface)

    def tearDown(self):
        self.bridge.stop()
        self.dialog.close()
        sip.delete(self.dialog)
        self.modules.stop()
        self.temp.cleanup()
        self.canvas.setLayers([])
        sip.delete(self.canvas)
        sip.delete(self.window)
        self.app.processEvents()

    def attach(self, expand=False):
        self.bridge.start()
        binding = self.bridge._bindings[id(self.dialog)]
        if expand:
            self.bridge.open_layers_dialog(self.dialog)
            self.app.processEvents()
        return binding

    def native_picker(self, *, complete_on_release=False):
        picker_type = _CompletingMapTool if complete_on_release else QgsMapToolEmitPoint
        self.dialog.tool = picker_type(self.canvas)
        self.dialog.tool.canvasClicked.connect(self.dialog.updatePoint)
        if complete_on_release:
            self.dialog.tool.complete.connect(lambda: self.canvas.unsetMapTool(self.dialog.tool))
        self.dialog.btnGetPoint = QPushButton('Seleccionar en mapa', self.dialog)
        clicked = Mock(side_effect=lambda checked=False:
                       self.canvas.setMapTool(self.dialog.tool))
        self.dialog.btnGetPoint.clicked.connect(clicked)
        return clicked

    def native_automatic_calculation(self, *, complete_on_release=False):
        self.native_picker(complete_on_release=complete_on_release)
        dialog = self.dialog
        dialog.btnCalculateParameters = QPushButton('Calcular variables intermedias', dialog)
        dialog.txtP0Corrector = QLineEdit(dialog.body)
        dialog.txtP0Corrector.setObjectName('txtP0Corrector')
        dialog.body.layout().addWidget(dialog.txtP0Corrector)
        dialog.btnCalculate.setEnabled(False)
        stages = []

        def parameters():
            stages.append(('parameters', dialog.txtX.text(), dialog.txtY.text()))
            dialog.txtResultFlow.clear()
            dialog.txtResultReturnPeriod.clear()
            self.complete_parameters(self.bridge._bindings[id(dialog)])

        def flow():
            stages.append(('flow', dialog.txtP0Corrector.text()))
            self.bridge.calculation_started(dialog, 'flow')
            dialog.txtResultFlow.setText('27.00')
            dialog.txtResultReturnPeriod.setText('100')
            self.bridge.calculation_finished(dialog, 'flow', dict(
                completed=True, flow_writes=['27.00'], period_writes=['100']))

        dialog.btnCalculateParameters.clicked.connect(parameters)
        dialog.btnCalculate.clicked.connect(flow)
        self.bridge.on_basin_requested = Mock()
        return stages

    def test_prefilled_dialog_computes_once_even_after_rescan(self):
        stages = self.native_automatic_calculation()
        with patch('caumax_consulta.recommended_p0.apply_recommended_mean',
                   side_effect=lambda dialog, point: dialog.txtP0Corrector.setText('0.8')):
            self.attach()
            QTest.qWait(20)
            self.bridge.scan()
            QTest.qWait(20)
        self.assertEqual(stages, [('parameters', '342324.8', '4709533.9'), ('flow', '0.8')])

    def test_dialog_without_a_point_waits_for_selection(self):
        self.dialog.txtX.clear()
        stages = self.native_automatic_calculation()
        self.attach()
        QTest.qWait(20)
        self.assertEqual(stages, [])

    def test_editable_return_period_runs_only_after_the_user_commits(self):
        native = self.dialog
        combo = native.comboReturnPeriod
        combo.setEditable(True)
        native.body.layout().addWidget(combo)
        combo.show()
        combo.setCurrentText('')
        stages = self.native_automatic_calculation()
        binding = self.attach()
        binding.recalculation_timer.setInterval(10)
        inputs = []
        native.btnCalculateParameters.clicked.connect(
            lambda: inputs.append((combo.currentText(), native.chkOrdinaryMaxFlood.isChecked())))
        native.activateWindow()
        editor = combo.lineEdit()
        editor.setFocus()

        with patch.object(self.bridge, '_native_inputs_ready', return_value=True), \
                patch('caumax_consulta.recommended_p0.apply_recommended_mean',
                      side_effect=lambda dialog, point: dialog.txtP0Corrector.setText('0.8')):
            QTest.keyClick(editor, Qt.Key_2)
            QTest.qWait(40)
            self.bridge.scan()
            self.assertTrue(binding.period_editing)
            self.assertEqual(stages, [])
            QTest.keyClick(editor, Qt.Key_5)
            QTest.qWait(40)
            self.assertEqual(stages, [])
            QTest.keyClick(editor, Qt.Key_Return)
            QTest.qWait(40)
            self.assertFalse(binding.period_editing)
            self.assertEqual([stage[0] for stage in stages], ['parameters', 'flow'])
            self.assertEqual(inputs, [('25', False)])

            native.chkOrdinaryMaxFlood.setChecked(True)
            QTest.qWait(40)
            self.assertEqual([stage[0] for stage in stages], ['parameters', 'flow'] * 2)
            self.assertEqual(inputs, [('25', False), ('25', True)])
            native.chkOrdinaryMaxFlood.setChecked(False)
            combo.setCurrentIndex(combo.findText('5'))
            QTest.qWait(40)
            self.assertEqual([stage[0] for stage in stages], ['parameters', 'flow'] * 3)
            self.assertEqual(inputs[-1], ('5', False))

    def test_entered_coordinates_require_a_complete_committed_point(self):
        native = self.dialog
        native.txtX.clear()
        native.txtY.clear()
        stages = self.native_automatic_calculation()
        binding = self.attach()
        binding.recalculation_timer.setInterval(10)
        x = native.findChild(QLineEdit, 'hidrocaumax_decimal_txtX')
        y = native.findChild(QLineEdit, 'hidrocaumax_decimal_txtY')
        native.activateWindow()
        x.setFocus()

        with patch.object(self.bridge, '_native_inputs_ready', return_value=True), \
                patch('caumax_consulta.recommended_p0.apply_recommended_mean',
                      side_effect=lambda dialog, point: dialog.txtP0Corrector.setText('0.8')):
            QTest.keyClicks(x, '342400,10')
            y.setFocus()
            QTest.qWait(40)
            self.assertEqual(stages, [])
            QTest.keyClicks(y, '4709600,80')
            QTest.qWait(40)
            self.assertEqual(stages, [])
            QTest.keyClick(y, Qt.Key_Return)
            QTest.qWait(40)
        self.assertEqual(stages, [('parameters', '342400.10', '4709600.80'), ('flow', '0.8')])

    def test_map_pick_calculates_parameters_regional_p0_and_flow_once(self):
        stages = self.native_automatic_calculation(complete_on_release=True)
        binding = self.attach()
        self.assertFalse(binding.basin_button.isEnabled())
        self.assertTrue(self.bridge.start_map_selection(self.dialog))
        point = QgsPointXY(342400.1, 4709600.8)

        def apply_mean(owner, *, point):
            stages.append(('regional_p0', point.x(), point.y()))
            owner.txtP0Corrector.setText('0.70')
            return True

        with patch('caumax_consulta.recommended_p0.apply_recommended_mean',
                   side_effect=apply_mean) as recommendation:
            self.dialog.tool.canvasClicked.emit(point, Qt.LeftButton)
            self.dialog.tool.canvasClicked.emit(point, Qt.LeftButton)
            QTest.qWait(20)
            self.assertEqual(stages, [])
            self.dialog.tool.complete.emit()
            self.dialog.tool.complete.emit()
            QTest.qWait(20)
            self.bridge.scan()
            QTest.qWait(20)
            recommendation.assert_called_once_with(self.dialog, point=self.dialog.basinCalc.pt)

        self.assertEqual(stages, [
            ('parameters', '342400.1', '4709600.8'),
            ('regional_p0', point.x(), point.y()), ('flow', '0.70'),
        ])
        self.assertEqual(binding.flow_result, dict(flow=27., period=100.))
        self.assertTrue(binding.basin_button.isEnabled())
        query = object()
        with patch('caumax_consulta.rational_basin.capture_rational_query', return_value=query) as capture:
            binding.basin_button.click()
        capture.assert_called_once_with(self.dialog, flow_result=binding.flow_result, parameters_validated=True)
        self.bridge.on_basin_requested.assert_called_once_with(self.dialog, query)

    def test_map_pick_without_a_regional_recommendation_leaves_manual_flow_available(self):
        stages = self.native_automatic_calculation()
        binding = self.attach()
        self.assertTrue(self.bridge.start_map_selection(self.dialog))
        with patch('caumax_consulta.recommended_p0.apply_recommended_mean',
                   side_effect=ValueError('No hay valor recomendado.')) as recommendation:
            self.dialog.tool.canvasClicked.emit(QgsPointXY(342400.1, 4709600.8), Qt.LeftButton)
            QTest.qWait(20)
            recommendation.assert_called_once_with(self.dialog, point=self.dialog.basinCalc.pt)

        self.assertEqual(stages, [('parameters', '342400.1', '4709600.8')])
        self.assertEqual(self.dialog.txtP0Corrector.text(), '')
        self.assertTrue(self.dialog.btnCalculate.isEnabled())
        self.assertTrue(binding.basin_button.isEnabled())
        self.assertIsNone(binding.flow_result)
        self.assertIn('Introduce el coeficiente', binding.error.text())

    def test_manual_parameter_recalculation_preserves_user_p0_and_does_not_calculate_flow(self):
        stages = self.native_automatic_calculation()
        binding = self.attach()
        self.complete_parameters(binding)
        self.dialog.txtP0Corrector.setText('0.82')
        with patch('caumax_consulta.recommended_p0.apply_recommended_mean') as recommendation:
            self.dialog.btnCalculateParameters.click()
            QTest.qWait(20)
            recommendation.assert_not_called()

        self.assertEqual(stages, [('parameters', '342324.8', '4709533.9')])
        self.assertEqual(self.dialog.txtP0Corrector.text(), '0.82')
        self.assertTrue(binding.basin_button.isEnabled())
        self.assertIsNone(binding.flow_result)

    def test_confirmed_morphology_and_native_edits_recalculate_in_the_same_window(self):
        stages = self.native_automatic_calculation()
        native = self.dialog
        initial = dict(txtArea='14.040', txtConcentrationTime='3.300', txtIntensityFactor='4.45',
                       txtUniformity='1.24', txtRainfallCorrection='0.92',
                       txtCorrectedRainfall='81.01', txtP0CorrectorReturnPeriod='1.44')
        for name, value in initial.items():
            field = QLineEdit(value, native)
            field.setObjectName(name)
            setattr(native, name, field)
        native.txtP0Corrector.setText('0.70')
        binding = self.attach()
        self.complete_parameters(binding)
        point = native.basinCalc.pt
        x, y = point.x(), point.y()
        native_query = NativeQuery(None, 100, x, y, self.canvas.mapSettings().destinationCrs(),
                                   self.paths['FLOWDIRS'], self.paths['MDT'], 'Cuenca',
                                   source_kind='rational', rational_context={'fingerprint': 'test'})
        detail = QDialog(native)
        detail.setAttribute(Qt.WA_DontShowOnScreen)
        detail._native_query = detail.query = native_query
        detail.set_rational_input_handler = Mock()
        detail.update_rational_query = Mock()
        detail.show()
        self.bridge.register_basin_display(native, detail)
        apply = detail.set_rational_input_handler.call_args.args[0]
        self.bridge.on_query_started = Mock()
        binding.query_opened = True
        binding.recalculation_timer.setInterval(20)

        apply('area_km2', 14.25)
        apply('tc_h', 3.60)
        apply('tc_10_85_h', 2.85)
        QTest.qWait(70)
        self.assertEqual(native.txtArea.text(), '14.250')
        self.assertEqual(native.txtConcentrationTime.text(), '2.850')
        self.assertEqual(stages, [('flow', '0.70')])
        self.assertEqual(detail.update_rational_query.call_args.args[0].flow, 27.)

        native.txtP0Corrector.setText('')
        QTest.qWait(70)
        self.assertIsNone(binding.flow_result)
        self.assertEqual(len(stages), 1)
        native.txtP0Corrector.setText('0.85')
        QTest.qWait(70)
        self.assertEqual(stages[-1], ('flow', '0.85'))
        self.assertEqual(len(stages), 2)
        self.assertTrue(native.isVisible() and detail.isVisible())
        self.bridge.on_query_started.assert_not_called()
        detail.close()

    def test_selected_basin_p0_is_applied_and_recalculates_automatically(self):
        from caumax_consulta.basin_dialog import BasinDialog
        from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget

        stages = self.native_automatic_calculation()
        native = self.dialog
        cycle = [('parameters', native.txtX.text(), native.txtY.text()), ('flow', '1.45')]
        for name, value in dict(txtArea='14.040', txtConcentrationTime='3.300', txtIntensityFactor='4.45',
                                txtUniformity='1.24', txtRainfallCorrection='0.92',
                                txtCorrectedRainfall='81.01', txtP0CorrectorReturnPeriod='1.44').items():
            setattr(native, name, QLineEdit(value, native))
        native.txtP0.setObjectName('txtP0')
        native.txtP0Corrector.setText('1.45')

        def mark_edited(field):
            field.setStyleSheet('color: red;')
            field.hasBeenEdited = True

        native.setTextBoxAsEdited = mark_edited
        binding = self.attach()
        self.complete_parameters(binding)
        native.basinCalc.p0 = 12
        point = native.basinCalc.pt
        query = NativeQuery(None, 100, point.x(), point.y(), self.canvas.mapSettings().destinationCrs(),
                            self.paths['FLOWDIRS'], self.paths['MDT'], 'Cuenca',
                            source_kind='rational', rational_context={'fingerprint': 'test'})
        detail = QDialog(native)
        detail.query = query
        detail.update_rational_query = Mock()
        detail.set_rational_input_handler = Mock()
        detail.basin_hydrology_widget = hydrology = BasinHydrologyWidget(detail)
        detail.analysis = SimpleNamespace(geometry_wkb=native.basinCalc.basinGeometry[0].asWkb(),
                                          crs_wkt=query.crs.toWkt(), area_m2=5625.,
                                          cell_width=500., cell_height=500.)
        detail._surface_valid = True
        detail._disposed = detail._delineation_cleared = detail._surface_pending = detail._resolution_pending = False
        detail._task = None
        detail.rational_p0_input = lambda: BasinDialog.rational_p0_input(detail)
        self.bridge.register_basin_display(native, detail)
        binding.recalculation_timer.setInterval(20)
        hydrology.set_analysis(detail.analysis)
        result = dict(mean_mm=23.4959329553, source_path='Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif',
                      basin_area_m2=5625., covered_area_m2=5625.,
                      valid_area_m2=5625., coverage_fraction=1., valid_fraction=1., pixel_count=9,
                      status='ok', notes=[])
        self.assertEqual(hydrology.selected_po_source(), 'miteco500')
        hydrology.set_result('po_sources', {
            'p0': result,
            'po_miteco': dict(result, mean_mm=18.2176,
                              source_path='Po_Spain_CLC2000_500x500_30N_MITECO.tif'),
        })
        QTest.qWait(70)
        self.assertEqual(native.txtP0.text(), '18.22')
        self.assertEqual(stages, cycle)
        hydrology.set_po_source('adr100')
        QTest.qWait(70)
        self.assertIn('23,50 mm', hydrology.p0_label.text())
        self.assertEqual(native.txtP0.text(), '23.50')
        self.assertEqual(native.findChild(QLineEdit, 'hidrocaumax_decimal_txtP0').text(), '23,50')
        self.assertTrue(native.txtP0.hasBeenEdited)
        self.assertEqual(native.txtP0.palette().color(QPalette.Text).name(), '#000000')
        self.assertIn('font-weight: normal;', native.txtP0.styleSheet())
        self.assertEqual(stages, cycle * 2)
        self.assertEqual(detail.update_rational_query.call_args.args[0].flow, 27.)

        hydrology.precipitation_spin.setValue(110)
        QTest.qWait(70)
        self.assertEqual(stages, cycle * 2)
        hydrology.set_result('p0', dict(result, mean_mm=28.21))
        QTest.qWait(70)
        self.assertEqual(native.txtP0.text(), '28.21')
        self.assertEqual(stages, cycle * 3)

        hydrology.set_result('po500', None)
        hydrology.set_po_source('miteco500')
        QTest.qWait(70)
        self.assertFalse(native.btnCalculate.isEnabled())
        self.assertIsNone(binding.flow_result)
        self.assertEqual(stages, cycle * 3)
        hydrology.set_po_source('adr100')
        QTest.qWait(70)
        self.assertTrue(native.btnCalculate.isEnabled())
        self.assertEqual(native.txtP0.text(), '28.21')
        self.assertEqual(stages, cycle * 4)

        # The internal mean is also basic P₀. Await it instead of using the
        # previously selected grid, and keep the native regional correction.
        hydrology.enable_internal_po()
        hydrology.set_po_source('internal')
        QTest.qWait(70)
        self.assertFalse(native.btnCalculate.isEnabled())
        hydrology.set_internal_po_result(dict(result, mean_mm=13.582, source_path='Po_Interno.tif'), {})
        QTest.qWait(70)
        self.assertTrue(native.btnCalculate.isEnabled())
        self.assertEqual(native.txtP0.text(), '13.58')
        self.assertEqual(stages, cycle * 5)

        native.txtX.setText('342400.1')
        hydrology.set_result('po_internal', dict(result, mean_mm=99.99))
        QTest.qWait(70)
        self.assertEqual(native.txtP0.text(), '13.58')
        self.assertEqual(stages, cycle * 5)
        detail.close()

    def test_rational_new_selection_uses_native_picker_without_resetting_current_layers(self):
        from caumax_consulta.native_plugin import NativeCaumaxPlugin

        clicked = self.native_picker()
        binding = self.attach(expand=True)
        self.complete_parameters(binding)
        binding.query_opened = True
        binding.panel.refresh_context.reset_mock()
        calculator = self.dialog.basinCalc
        coordinates = (self.dialog.txtX.text(), self.dialog.txtY.text())
        generation, stamp = binding.generation, binding.basin_stamp
        project = QgsProject.instance()
        reference = QgsVectorLayer('Point?crs=EPSG:25830', 'Reference layer', 'memory')
        project.addMapLayer(reference)
        self.addCleanup(lambda layer_id=reference.id(): project.removeMapLayer(layer_id))
        before_layers = set(project.mapLayers())
        before_tree = project.layerTreeRoot().dump()
        plugin = NativeCaumaxPlugin.__new__(NativeCaumaxPlugin)
        QObject.__init__(plugin)
        plugin._enabled = True
        plugin.iface = self.iface
        plugin._dialogs = {}
        plugin._updates = SimpleNamespace(check=Mock())
        plugin._rational_layers = self.bridge
        query = SimpleNamespace(source_kind='rational')
        child = QDialog(self.dialog)
        child.set_new_selection_handler = Mock()
        with patch('caumax_consulta.native_plugin.BasinDialog', return_value=child), \
             patch('caumax_consulta.native_plugin.clear_delineations') as cleanup:
            plugin._open_basin(self.dialog, query)
            child.set_new_selection_handler.assert_called_once()
            start, = child.set_new_selection_handler.call_args.args
            self.assertTrue(start())
            self.assertIs(self.canvas.mapTool(), self.dialog.tool)
            self.assertTrue(start())
            clicked.assert_called_once()
            cleanup.assert_not_called()
            plugin._enabled = False
            self.assertFalse(start())
        self.assertEqual(set(project.mapLayers()), before_layers)
        self.assertEqual(project.layerTreeRoot().dump(), before_tree)
        self.assertIs(self.dialog.basinCalc, calculator)
        self.assertEqual((self.dialog.txtX.text(), self.dialog.txtY.text()), coordinates)
        self.assertEqual((binding.generation, binding.basin_stamp), (generation, stamp))
        self.assertTrue(binding.query_opened)
        self.assertTrue(binding.basin_ready)
        binding.panel.refresh_context.assert_not_called()
        child.close()
        sip.delete(child)

    def test_rational_picker_click_preserves_precision_and_requires_parameter_recalculation(self):
        self.native_picker()
        self.bridge.on_basin_requested = Mock()
        self.bridge.on_query_started = changed = Mock()
        binding = self.attach()
        self.complete_parameters(binding)
        binding.query_opened = True
        self.assertTrue(self.bridge.start_map_selection(self.dialog))
        changed.assert_not_called()
        point = QgsPointXY(342400.12345678, 4709600.87654321)
        self.dialog.tool.canvasClicked.emit(point, Qt.LeftButton)
        self.assertEqual(self.dialog.txtX.text(), '342400.12345678')
        self.assertEqual(self.dialog.txtY.text(), '4709600.87654321')
        self.assertFalse(binding.basin_ready)
        self.assertFalse(binding.basin_button.isEnabled())
        changed.assert_called_once_with(self.dialog)
        self.bridge.on_basin_requested.assert_not_called()

    def test_rational_new_selection_rejects_unavailable_or_busy_picker(self):
        clicked = self.native_picker()
        self.assertFalse(self.bridge.start_map_selection(self.dialog))
        binding = self.attach()
        self.dialog.setProperty('HidroCAUMAX/manual_mode', True)
        self.assertFalse(self.bridge.start_map_selection(self.dialog))
        self.dialog.setProperty('HidroCAUMAX/manual_mode', False)
        self.dialog.btnGetPoint.setEnabled(False)
        self.assertFalse(self.bridge.start_map_selection(self.dialog))
        self.dialog.btnGetPoint.setEnabled(True)
        binding.calculating.add('parameters')
        self.assertFalse(self.bridge.start_map_selection(self.dialog))
        binding.calculating.clear()
        clicked.assert_not_called()
        self.dialog.btnGetPoint.clicked.disconnect(clicked)
        self.assertFalse(self.bridge.start_map_selection(self.dialog))
        self.bridge.stop()
        self.assertFalse(self.bridge.start_map_selection(self.dialog))

    def test_improved_folder_is_not_loaded_when_opening_or_reopening_d8_dialog(self):
        binding = self.attach(expand=True)
        self.load_improved.assert_not_called()
        first = binding.layers_dialog
        self.bridge.open_layers_dialog(self.dialog)
        self.load_improved.assert_not_called()
        self.assertIs(binding.layers_dialog, first)

    def native_outline(self, visible=True):
        outline = QgsRubberBand(self.canvas, QgsWkbTypes.PolygonGeometry)
        outline.setColor(QColor(255, 0, 0))
        outline.setWidth(6)
        outline.setToGeometry(QgsGeometry.fromWkt(
            'POLYGON ((342000 4709000,342500 4709000,342500 4709500,'
            '342000 4709500,342000 4709000))'), None)
        outline.setVisible(visible)
        self.dialog.rubberBand = outline
        return outline

    def test_active_resolution_hides_coarse_native_overlay_without_changing_saved_layers(self):
        binding = self.attach()
        original = self.native_outline()
        original_geometry = bytes(original.asGeometry().asWkb())
        native_calculator = self.dialog.basinCalc
        project = QgsProject.instance()
        root = project.layerTreeRoot()
        group = root.addGroup('Saved 500 m basin')
        layer = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Saved boundary', 'memory')
        project.addMapLayer(layer, False)
        group.addLayer(layer)
        group.setItemVisibilityChecked(False)
        self.addCleanup(root.removeChildNode, group)
        self.addCleanup(project.removeMapLayer, layer.id())
        layer_ids = set(project.mapLayers())
        tree = root.dump()
        # A native canvas overlay is independent of a disabled 500 m group.
        self.assertTrue(original.isVisible())
        for key, visible in (('500', True), ('25', False), ('5', False), ('500', True)):
            with self.subTest(resolution=key):
                self.bridge.set_active_basin_resolution(self.dialog, key)
                self.assertEqual(original.isVisible(), visible)
                self.assertIs(self.dialog.rubberBand, original)
                self.assertEqual(bytes(original.asGeometry().asWkb()), original_geometry)
                self.assertIs(self.dialog.basinCalc, native_calculator)
                self.assertEqual(set(project.mapLayers()), layer_ids)
                self.assertEqual(root.dump(), tree)
        self.assertIsNone(binding.hidden_native_outline)

    def test_native_outline_preserves_initial_hidden_state_and_restores_on_bridge_stop(self):
        for initially_visible in (False, True):
            with self.subTest(initially_visible=initially_visible):
                binding = self.attach()
                original = self.native_outline(initially_visible)
                self.bridge.set_active_basin_resolution(self.dialog, '25')
                self.bridge.set_active_basin_resolution(self.dialog, '5')
                self.assertFalse(original.isVisible())
                self.assertEqual(binding.native_outline_visibility, initially_visible)
                self.bridge.stop()
                self.assertEqual(original.isVisible(), initially_visible)
                sip.delete(original)
                self.dialog.rubberBand = None

    def test_native_host_links_detailed_dialog_resolution_without_opening_d8_panel(self):
        from caumax_consulta.native_plugin import NativeCaumaxPlugin

        class DetailedBasin(QDialog):
            active_resolution_changed = pyqtSignal(str)

        binding = self.attach()
        original = self.native_outline()
        plugin = NativeCaumaxPlugin.__new__(NativeCaumaxPlugin)
        QObject.__init__(plugin)
        plugin._enabled = True
        plugin.iface = self.iface
        plugin._dialogs = {}
        plugin._updates = SimpleNamespace(check=Mock())
        plugin._rational_layers = self.bridge
        child = DetailedBasin(self.dialog)
        child._active_resolution_key = '500'  # The controller has not initialized yet.
        child.analysis = SimpleNamespace(cell_width=25., cell_height=25.)
        with patch('caumax_consulta.native_plugin.BasinDialog', return_value=child) as factory:
            plugin._open_basin(self.dialog, SimpleNamespace(source_kind='rational'))
        self.assertFalse(original.isVisible())
        self.assertIsNone(binding.panel)
        for key, visible in (('500', False), ('25', False), ('5', False), ('500', False)):
            child._active_resolution_key = key
            child.analysis = SimpleNamespace(cell_width=float(key), cell_height=float(key))
            child.active_resolution_changed.emit(key)
            self.assertEqual(original.isVisible(), visible)
        factory.call_args.kwargs['rational_d8_handler']()
        self.assertIsNotNone(binding.layers_dialog)
        self.assertEqual(binding.panel.context_getter().crs.authid(), 'EPSG:25830')
        child.close()
        sip.delete(child)

    def test_native_resolution_link_waits_for_analysis_before_hiding_outline(self):
        from caumax_consulta.native_plugin import NativeCaumaxPlugin

        class DetailedBasin(QDialog):
            active_resolution_changed = pyqtSignal(str)

        self.attach()
        original = self.native_outline()
        plugin = NativeCaumaxPlugin.__new__(NativeCaumaxPlugin)
        QObject.__init__(plugin)
        plugin._rational_layers = self.bridge
        child = DetailedBasin(self.dialog)
        child._active_resolution_key = '25'
        child.analysis = None
        plugin._link_rational_resolution(self.dialog, child)
        self.assertTrue(original.isVisible())
        child.active_resolution_changed.emit('25')
        self.assertFalse(original.isVisible())
        sip.delete(child)

    def test_d8_panel_notifies_after_synchronizing_the_same_native_outline(self):
        binding = self.attach()
        original = self.native_outline()
        received = []
        self.bridge.on_basin_refined = lambda native, key, analysis, query: received.append(
            (native, key, original.isVisible()))
        for key in ('25', '5', '500'):
            self.bridge._notify_basin_refined(binding, key, object(), object())
        self.assertEqual(received, [(self.dialog, '25', False),
                                    (self.dialog, '5', False), (self.dialog, '500', True)])

    def test_native_footer_has_direct_d8_access_without_cleanup(self):
        binding = self.attach()
        self.assertEqual({button.text() for button in binding.container.findChildren(QPushButton)},
                         {'Guardar punto', 'Guardar', 'IC-5.2 Análisis Cuenca', 'Generar capas D8', 'Modo Manual'})
        self.assertFalse(binding.application_button.icon().isNull())

    def test_manual_mode_switch_does_not_modify_native_coordinates_or_calculation(self):
        binding = self.attach()
        original = (self.dialog.txtX.text(), self.dialog.txtY.text(), self.dialog.txtP0.text(),
                    self.dialog.txtResultFlow.text())
        binding.manual_button.click()
        self.app.processEvents()
        panel = binding.manual_mode.panel
        self.assertIsNotNone(panel)
        self.assertTrue(self.dialog.body.isHidden())
        self.assertEqual(panel.climate_combo.currentText(), 'Sin cambio climático')
        self.assertEqual(panel.fields['ccc'].text(), '0,00')
        self.assertTrue(all(not field.text() for key, field in panel.fields.items() if key != 'ccc'))
        self.bridge.scan()
        self.assertTrue(binding.basin_button.isEnabled())
        self.assertFalse(binding.d8_button.isEnabled())
        with patch.object(panel, 'open_storm') as opened:
            binding.basin_button.click()
            opened.assert_called_once_with()
        panel.fields['area'].setText('3')
        panel.fields['tc'].setText('1')
        panel.fields['intensity'].setText('20')
        panel.fields['c'].setText('0,5')
        self.assertIsNotNone(panel.result.flow)
        self.assertEqual(original, (self.dialog.txtX.text(), self.dialog.txtY.text(),
                                   self.dialog.txtP0.text(), self.dialog.txtResultFlow.text()))
        binding.manual_button.click()
        self.app.processEvents()
        self.assertIsNone(binding.manual_mode.panel)
        self.assertFalse(self.dialog.body.isHidden())
        self.assertEqual(original, (self.dialog.txtX.text(), self.dialog.txtY.text(),
                                   self.dialog.txtP0.text(), self.dialog.txtResultFlow.text()))

    def test_analysis_toolbar_leaves_native_calculate_button_unchanged(self):
        button = self.dialog.btnCalculate
        original_size = QSize(19, 13)
        button.setIconSize(original_size)
        text, style = button.text(), button.styleSheet()
        clicked = Mock()
        button.clicked.connect(clicked)
        self.assertTrue(button.icon().isNull())
        binding = self.attach()
        self.app.processEvents()
        self.assertIs(self.dialog.btnCalculate, button)
        self.assertTrue(button.icon().isNull())
        self.assertEqual(button.iconSize(), original_size)
        self.assertFalse(binding.basin_button.icon().isNull())
        self.assertIn('background-color: #174A79', binding.basin_button.styleSheet())
        self.assertIn('color: #00E5FF; border-color: #00E5FF', binding.basin_button.styleSheet())
        self.assertNotIn('#00E5FF', binding.d8_button.styleSheet())
        self.assertEqual(binding.action_row.indexOf(binding.basin_button), 0)
        self.assertEqual(binding.action_row.spacing(), 2)
        self.assertEqual((button.text(), button.styleSheet()), (text, style))
        button.setEnabled(True)
        button.click()
        clicked.assert_called_once()
        self.assertIsNone(self.dialog.findChild(QPushButton, 'btnCalcularFrecuenciaHidroCAUMAX'))
        self.bridge.stop()
        self.assertTrue(button.icon().isNull())
        self.assertEqual(button.iconSize(), original_size)
        # Preserve a pre-existing icon too, rather than always clearing it.
        pixmap = QPixmap(12, 12)
        pixmap.fill(Qt.red)
        original_icon = QIcon(pixmap)
        button.setIcon(original_icon)
        self.attach()
        self.bridge.stop()
        self.assertEqual(button.icon().cacheKey(), original_icon.cacheKey())
        self.assertEqual(button.iconSize(), original_size)

    def test_study_point_geopackage(self):
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        binding = self.attach()
        self.assertIsNone(self.dialog.findChild(QPushButton, 'btnAbrirAplicacionRacionalHidroCAUMAX'))
        self.assertEqual(binding.point_button.text(), 'Guardar punto')
        self.assertFalse(binding.point_button.icon().isNull())
        point = QgsPointXY(342324.84321, 4709533.91234)
        self.dialog.tool.canvasClicked.emit(point, Qt.LeftButton)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'estudio.gpkg'
            with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(dest.with_suffix('')), '')), \
                    patch.object(QMessageBox, 'warning') as warning:
                binding.point_button.click()
                warning.assert_not_called()
                binding.point_button.click()
                warning.assert_called_once()
            from osgeo import ogr
            dataset = ogr.Open(str(dest))
            layer = dataset.GetLayerByName('punto_estudio')
            self.assertEqual(layer.GetFeatureCount(), 1)
            self.assertEqual(layer.GetSpatialRef().GetAuthorityCode(None), '25830')
            feature = layer.GetNextFeature()
            geometry = feature.GetGeometryRef()
            self.assertEqual((geometry.GetX(), geometry.GetY()), (point.x(), point.y()))
            self.assertEqual((feature['X'], feature['Y'], feature['SRC']), (point.x(), point.y(), 'EPSG:25830'))
            del geometry, feature, layer, dataset

    def test_open_from_rational_validates_before_replacing(self):
        from caumax_consulta import native_plugin
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        native = Mock()
        native.basinCalc = None
        owner = SimpleNamespace(_enabled=True, _rational_layers=SimpleNamespace(_bindings={}),
                                _dialogs={}, iface=self.iface)
        saved = SimpleNamespace(query=SimpleNamespace(source_kind='rational',rational_context={'valid':True}))
        with patch.object(QFileDialog,'getOpenFileName',return_value=('','')), \
                patch('caumax_consulta.session_store.load_session') as loader:
            native_plugin.NativeCaumaxPlugin._open_from_rational(owner,native)
            loader.assert_not_called();native.reject.assert_not_called()
        with patch.object(QFileDialog,'getOpenFileName',return_value=('rational.json','')), \
                patch('caumax_consulta.session_store.load_session',return_value=saved) as loader, \
                patch.object(project_native_restore,'open_native_session') as restore:
            native_plugin.NativeCaumaxPlugin._open_from_rational(owner,native)
            native.reject.assert_called_once()
            self.app.processEvents()
            restore.assert_called_once_with(owner,saved,project=None)
            loader.assert_called_once_with('rational.json',allow_manual=True)

    def test_gea_two_rows_order_and_restore_on_detach(self):
        from caumax_consulta.rational_export import RationalExportBridge, BUTTON_NAME as SAVE_NAME
        self.dialog.resize(900, self.dialog.height())
        self.dialog.rubberBand = None
        exporter = RationalExportBridge(self.iface)
        try:
            exporter.start()
            button = self.dialog.findChild(QPushButton, SAVE_NAME)
            binding = self.attach()
            self.app.processEvents()
            save_row = binding.container.findChild(QHBoxLayout, 'HidroCAUMAXSecondaryActions')
            self.assertEqual(save_row.indexOf(binding.application_button), -1)
            self.assertEqual(save_row.indexOf(button), 1)
            self.assertEqual(save_row.indexOf(binding.d8_button), 0)
            self.assertEqual(binding.action_row.indexOf(binding.point_button), 1)
            self.assertEqual(binding.action_row.indexOf(binding.basin_button), 0)
            frame = binding.container.findChild(QWidget, 'HidroCAUMAXRationalActionFrame')
            strip = frame.layout()
            self.assertIsInstance(strip, QHBoxLayout)
            logo = frame.findChild(QLabel, 'HidroCAUMAXSharedGEALogo')
            manual_column = frame.findChild(QVBoxLayout, 'HidroCAUMAXGEAManualColumn')
            self.assertEqual(strip.indexOf(manual_column), 0)
            left_top = manual_column.itemAt(0).layout()
            self.assertEqual(left_top.indexOf(binding.application_button), 0)
            self.assertEqual(left_top.indexOf(logo), 1)
            self.assertEqual(binding.application_button.text(), 'Guardar')
            self.assertFalse(binding.application_button.icon().isNull())
            self.assertEqual(manual_column.indexOf(binding.manual_button), 1)
            self.assertEqual(binding.manual_button.text(), 'Modo Manual')
            self.assertIn('#16532b', binding.manual_button.styleSheet())
            self.assertEqual(binding.manual_button.palette().color(QPalette.ButtonText).name(), '#39ff14')
            column = frame.findChild(QVBoxLayout, 'HidroCAUMAXGEATwoRows')
            self.assertEqual(strip.indexOf(column), 1)
            self.assertEqual(column.indexOf(save_row), 1)
            self.assertEqual(column.indexOf(binding.action_row), 0)
            self.assertAlmostEqual(logo.pixmap().height() / logo.pixmap().devicePixelRatioF(),
                                   binding.application_button.minimumHeight(), delta=1)
            buttons = (binding.basin_button, binding.point_button, binding.d8_button, button)
            centers = [b.mapTo(frame, b.rect().center()).y() for b in buttons]
            self.assertEqual(binding.application_button.mapTo(frame, binding.application_button.rect().center()).y(), centers[0])
            self.assertEqual(centers[0], centers[1])
            self.assertEqual(centers[2], centers[3])
            self.assertEqual(binding.manual_button.mapTo(frame, binding.manual_button.rect().center()).y(), centers[2])
            self.assertGreater(centers[2], centers[0])
            self.assertEqual(len({b.height() for b in buttons}), 1)
            self.assertEqual({b.iconSize().height() for b in buttons}, {15})
            for previous, following in ((buttons[0], buttons[1]), (buttons[2], buttons[3])):
                self.assertLess(previous.mapTo(frame, previous.rect().topRight()).x(),
                                following.mapTo(frame, following.rect().topLeft()).x())
            clicked = Mock()
            with patch.object(exporter, 'export_dialog', clicked):
                button.setEnabled(True)
                button.click()
            clicked.assert_called_once_with(self.dialog)
            self.bridge.stop()
            self.assertGreaterEqual(self.dialog.horizontalLayout_2.indexOf(button), 0)
        finally:
            exporter.stop()

    def test_compact_gea_has_no_extra_vertical_space_or_truncated_labels(self):
        from caumax_consulta.rational_export import RationalExportBridge
        previous_font = QFont(self.app.font())
        self.addCleanup(self.app.setFont, previous_font)
        fixture_font = QFont('DejaVu Sans', 8)
        self.app.setFont(fixture_font)
        self.dialog.setFont(fixture_font)
        self.dialog.resize(608, self.dialog.height())
        self.dialog.rubberBand = None
        exporter = RationalExportBridge(self.iface)
        try:
            exporter.start()
            binding = self.attach()
            self.app.processEvents()
            buttons = (binding.application_button,
                       self.dialog.findChild(QPushButton, 'btnExportarCuencaAuxiliar'),
                       binding.d8_button, binding.basin_button)
            self.assertTrue(all(b is not None for b in buttons))
            self.assertEqual(binding.action_row.spacing(), 2)
            frame = binding.container.findChild(QWidget, 'HidroCAUMAXRationalActionFrame')
            self.assertIsInstance(frame.layout(), QHBoxLayout)
            margins = frame.layout().contentsMargins()
            self.assertLessEqual(margins.top() + margins.bottom(), 2)
            self.assertEqual(frame.layout().spacing(), 2)
            self.assertEqual(len({b.height() for b in buttons}), 1)
            for b in buttons:
                self.assertFalse(b.icon().isNull())
                self.assertEqual(b.iconSize(), QSize(15, 15))
                self.assertGreaterEqual(b.width(), b.sizeHint().width(), b.text())
                self.assertLessEqual(b.height(), 25)
            self.assertEqual(frame.layout().direction(), QHBoxLayout.LeftToRight)
            self.assertLessEqual(frame.height(), 2 * max(b.height() for b in buttons) + 6)
            self.assertLessEqual(self.dialog.width(), 608)
            self.assertLessEqual(self.dialog.height(), 600)
        finally:
            exporter.stop()

    def test_exporter_loaded_after_strip_joins_once_and_can_unload_first(self):
        from caumax_consulta.rational_export import RationalExportBridge, BUTTON_NAME as SAVE_NAME
        self.dialog.rubberBand = None
        binding = self.attach()
        exporter = RationalExportBridge(self.iface)
        try:
            exporter.start()
            button = self.dialog.findChild(QPushButton, SAVE_NAME)
            for _ in range(3):
                self.bridge.scan()
                exporter.scan()
            self.app.processEvents()
            save_row = binding.container.findChild(QHBoxLayout, 'HidroCAUMAXSecondaryActions')
            self.assertIsNotNone(save_row)
            self.assertEqual(save_row.indexOf(binding.application_button), -1)
            self.assertEqual(save_row.indexOf(button), 1)
            self.assertEqual(save_row.indexOf(binding.d8_button), 0)
            self.assertEqual(binding.action_row.indexOf(binding.point_button), 1)
            self.assertEqual(binding.action_row.indexOf(binding.basin_button), 0)
            self.assertEqual(binding.action_row.indexOf(button), -1)
            self.assertLessEqual(self.dialog.width(), 650)
            self.assertLessEqual(self.dialog.height(), 600)
            self.assertEqual(len(self.dialog.findChildren(QPushButton, SAVE_NAME)), 1)
            exporter.stop()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.bridge.scan()
            self.assertIsNone(self.dialog.findChild(QPushButton, SAVE_NAME))
            self.assertTrue(binding.container.isVisible())
        finally:
            exporter.stop()

    def test_native_initial_size_is_kept_with_actions_and_restores_on_unload(self):
        self.app.processEvents()
        original = self.dialog.size()
        original_spacing = self.dialog.layout().spacing()
        binding = self.attach()
        self.app.processEvents()
        self.assertLess(self.dialog.width(), original.width())
        self.assertLessEqual(binding.application_button.geometry().right(), binding.application_button.parentWidget().width())
        self.assertLessEqual(self.dialog.height(), original.height())
        self.assertGreater(self.dialog.maximumWidth(), self.dialog.minimumWidth())
        self.assertGreater(self.dialog.maximumHeight(), self.dialog.minimumHeight())
        self.bridge.stop()
        self.app.processEvents()
        self.assertEqual(self.dialog.size(), original)
        self.assertEqual(self.dialog.layout().spacing(), original_spacing)

    def test_manual_native_resize_is_preserved_by_bridge_scan_and_fit(self):
        binding = self.attach()
        self.app.processEvents()
        desired = self.dialog.size() + QSize(100, 60)
        self.dialog.resize(desired)
        self.app.processEvents()
        for _ in range(3):
            self.bridge.scan()
            binding.native_layout_controller.fit()
            self.app.processEvents()
        self.assertEqual(self.dialog.size(), desired)
        self.assertTrue(binding.container.isVisible())

    def test_native_initial_size_is_independent_of_export_load_order_and_manual_changes(self):
        from caumax_consulta.rational_export import (RationalExportBridge,
            BUTTON_NAME as SAVE_NAME, EXPORT_SIZE_SNAPSHOT_PROPERTY)
        from test_rational_original_layout import native_form
        original_font = self.app.font()
        self.addCleanup(self.app.setFont, original_font)
        self.app.setFont(QFont('DejaVu Sans', 8))
        for order, manual in (('export-first', False), ('layers-first', False),
                              ('export-first', True)):
            with self.subTest(order=order, manual=manual):
                self.bridge.stop()
                self.dialog.close()
                sip.delete(self.dialog)
                self.dialog = native_form()
                self.dialog.setFont(QFont('DejaVu Sans', 8))
                self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
                self.dialog.basinCalc = None
                self.dialog.rubberBand = None
                native_name = type(self.dialog).__module__
                native = ModuleType(native_name)
                native.RationalMethodDialog = type(self.dialog)
                layers_name = native_name.rsplit('.', 1)[0] + '.layers'
                layers = ModuleType(layers_name)
                layers.MDT, layers.FLOWDIRS = 'MDT', 'FLOWDIRS'
                layers.getLayerPath = self.paths.__getitem__
                with patch.dict(sys.modules, {native_name: native, layers_name: layers}):
                    self.dialog.show()
                    for _ in range(5):
                        self.app.processEvents()
                    initial = self.dialog.size()
                    expected = QSize(initial)
                    exporter = RationalExportBridge(self.iface)
                    try:
                        if order == 'export-first':
                            exporter.start()
                            if manual:
                                expected = self.dialog.size() + QSize(80, 60)
                                self.dialog.resize(expected)
                                self.app.processEvents()
                            self.bridge.start()
                        else:
                            self.bridge.start()
                            exporter.start()
                        for _ in range(6):
                            self.app.processEvents()
                        binding = self.bridge._bindings[id(self.dialog)]
                        self.assertEqual(binding.native_layout_controller.original_size, expected)
                        if manual:
                            self.assertEqual(self.dialog.size(), expected)
                        else:
                            # Complete one-line captions and four result actions
                            # take precedence over the former 70% width target.
                            # Linux fonts can make that intrinsic minimum wider
                            # than CAUMAX's 608 px initial size.
                            self.assertLessEqual(self.dialog.width(),
                                                 max(expected.width(), self.dialog.minimumWidth()))
                            self.assertLessEqual(self.dialog.height(), expected.height())
                        fitted = self.dialog.size()
                        button = self.dialog.findChild(QPushButton, SAVE_NAME)
                        self.assertIsNone(button.property(EXPORT_SIZE_SNAPSHOT_PROPERTY))
                        binding.native_layout_controller.fit()
                        self.bridge.scan()
                        self.app.processEvents()
                        self.assertEqual(self.dialog.size(), fitted)
                    finally:
                        exporter.stop()
                        self.bridge.stop()
                    self.app.processEvents()
                    self.assertEqual(self.dialog.size(), expected)

    def complete_parameters(self, binding):
        self.bridge.calculation_started(self.dialog,'parameters')
        x,y=map(float,(self.dialog.txtX.text(),self.dialog.txtY.text()))
        self.dialog.basinCalc=SimpleNamespace(
            pt=QgsPointXY(x,y),area=5625.,basinCells=np.ones((3,3),dtype=np.uint8),
            basinGeometry=[QgsGeometry.fromWkt('POLYGON ((0 0,75 0,75 75,0 75,0 0))')],
            geoTransform=(x-37.5,25.,0.,y+37.5,0.,-25.))
        self.dialog.btnCalculate.setEnabled(True)
        self.bridge.calculation_finished(self.dialog,'parameters',dict(completed=True,ready_writes=[False,True]))

    def test_native_decimal_presentation_keeps_native_python_inputs_unchanged(self):
        x, y = '342324.84321', '4709533.91234'
        self.dialog.txtX.setText(x)
        self.dialog.txtY.setText(y)
        binding = self.attach()
        for field, value, shown in (('txtX', x, '342324,84'), ('txtY', y, '4709533,91')):
            editor = self.dialog.findChild(QLineEdit, 'hidrocaumax_decimal_' + field)
            self.assertIsNotNone(editor)
            self.assertEqual(editor.text(), shown)
            self.assertEqual(getattr(self.dialog, field).text(), value)
        self.assertEqual(self.bridge._study_point(binding)[:2], (float(x), float(y)))
        self.assertIsNotNone(binding.decimal_presentation)
        self.bridge.stop()
        self.assertIsNone(self.dialog.findChild(QLineEdit, 'hidrocaumax_decimal_txtX'))
        self.assertEqual((self.dialog.txtX.text(), self.dialog.txtY.text()), (x, y))

    def test_lazy_idempotent_binding_and_independent_current_query(self):
        original_items = [self.dialog.layout().itemAt(i) for i in range(self.dialog.layout().count())]
        binding = self.attach()
        self.bridge.start()
        self.assertIs(self.dialog.findChild(QPushButton, BUTTON_NAME), binding.d8_button)
        self.assertEqual(len(self.dialog.findChildren(QPushButton, BUTTON_NAME)), 1)
        self.assertIsNone(binding.panel)
        self.assertIsNone(self.dialog.basinCalc)
        self.assertEqual(self.dialog.layout().itemAt(len(original_items)).widget(), binding.container)
        self.bridge.open_layers_dialog(self.dialog)
        query = binding.panel.context_getter()
        self.assertEqual((query.x, query.y), (342324.8, 4709533.9))
        self.assertEqual(query.crs.authid(), 'EPSG:25830')
        self.assertEqual(Path(query.dem_path), Path(self.paths['MDT']))
        self.assertEqual(Path(query.directions_path), Path(self.paths['FLOWDIRS']))
        self.assertIsNone(self.dialog.basinCalc)
        panel = binding.panel
        self.bridge.stop()
        panel.dispose.assert_called_once()
        self.assertIsNone(self.dialog.findChild(QWidget, PANEL_NAME))
        self.assertEqual(self.dialog.layout().count(), len(original_items))
        for index, item in enumerate(original_items):
            self.assertIs(self.dialog.layout().itemAt(index), item)

    def test_input_edits_refresh_immediately_and_keep_new_paths_without_old_calculator(self):
        binding = self.attach(expand=True)
        self.dialog.basinCalc = SimpleNamespace(pt=QgsPointXY(1, 2), crs='old', area=1)
        binding.panel.refresh_context.reset_mock()
        self.dialog.txtX.setText('342325,25')
        binding.panel.refresh_context.assert_called_once()
        new_path = Path(self.temp.name)/'new-mdt.tif'
        new_path.write_bytes(b'new')
        self.paths['MDT'] = str(new_path)
        self.bridge.scan()
        self.assertEqual(binding.panel.refresh_context.call_count, 2)
        query = binding.panel.context_getter()
        self.assertEqual(query.x, 342325.25)
        self.assertEqual(Path(query.dem_path), new_path)

    def test_exact_click_and_crs_at_entry_survive_canvas_crs_change(self):
        binding = self.attach(expand=True)
        point = QgsPointXY(342324.84321, 4709533.91234)
        self.dialog.tool.canvasClicked.emit(point, Qt.LeftButton)
        self.assertEqual(self.dialog.txtX.text(), '342324.84321')
        self.assertEqual(self.dialog.txtY.text(), '4709533.91234')
        query = binding.panel.context_getter()
        self.assertEqual((query.x, query.y), (point.x(), point.y()))
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:4326'))
        self.assertEqual(binding.panel.context_getter().crs.authid(), 'EPSG:25830')
        self.dialog.txtX.setText('-4.7')
        self.dialog.txtY.setText('41.6')
        with self.assertRaisesRegex(ValueError, 'UTM EPSG:25830'):
            binding.panel.context_getter()
        geo_point = QgsPointXY(-4.7, 41.6)
        from qgis.core import QgsCoordinateTransform, QgsProject
        expected = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem('EPSG:4326'),
            QgsCoordinateReferenceSystem('EPSG:25830'),
            QgsProject.instance()).transform(geo_point)
        self.dialog.tool.canvasClicked.emit(geo_point, Qt.LeftButton)
        query = binding.panel.context_getter()
        self.assertEqual(query.crs.authid(), 'EPSG:25830')
        self.assertAlmostEqual(query.x, expected.x(), places=7)
        self.assertAlmostEqual(query.y, expected.y(), places=7)
        self.assertAlmostEqual(float(self.dialog.txtX.text()), query.x, places=8)
        self.assertAlmostEqual(float(self.dialog.txtY.text()), query.y, places=8)

    def test_invalid_fields_paths_and_crs_fail_before_generation(self):
        binding = self.attach(expand=True)
        for invalid in ('', 'nan', 'inf', 'texto'):
            self.dialog.txtX.setText(invalid)
            with self.assertRaises(ValueError):
                binding.panel.context_getter()
        self.dialog.txtX.setText('1')
        for name in ('MDT', 'FLOWDIRS'):
            old = self.paths[name]
            self.paths[name] = ''
            with self.assertRaisesRegex(ValueError, 'archivo'):
                binding.panel.context_getter()
            self.paths[name] = old
        with patch.object(self.bridge, '_native_crs', return_value=QgsCoordinateReferenceSystem()):
            with self.assertRaisesRegex(ValueError, 'EPSG:25830'):
                binding.panel.context_getter()

    def test_independent_d8_dialog_preserves_native_layout_and_reopens(self):
        original = [self.dialog.layout().itemAt(i).widget() or self.dialog.layout().itemAt(i).layout()
                    for i in range(self.dialog.layout().count())]
        listener = Mock()
        self.dialog.btnClose.clicked.connect(listener)
        binding = self.attach()
        self.complete_parameters(binding)
        self.assertTrue(binding.d8_button.isEnabled())
        QTest.qWait(30)  # Settle queued logo sizes before measuring the parent.
        native_geometry = QRect(self.dialog.geometry())
        native_body = self.dialog.body
        binding.d8_button.click()
        self.app.processEvents()
        window = binding.layers_dialog
        panel = binding.panel
        self.assertIsInstance(window, QDialog)
        self.assertTrue(window.isVisible())
        self.assertFalse(window.isModal())
        self.assertEqual(window.objectName(), 'HidroCAUMAXRationalLayersDialog')
        self.assertIs(binding.scroll.parentWidget(), window)
        self.assertIs(native_body.parentWidget(), self.dialog)
        self.assertIsNone(binding.body_scroll)
        self.assertEqual(self.dialog.geometry(), native_geometry)
        for index, item in enumerate(original):
            current = self.dialog.layout().itemAt(index)
            self.assertIs(current.widget() or current.layout(), item)

        # Opening twice focuses the same dialog without duplicating it.
        binding.d8_button.click()
        self.app.processEvents()
        self.assertIs(binding.layers_dialog, window)
        window.close()
        self.app.processEvents()
        panel.dispose.assert_called_once()
        self.assertIsNone(binding.layers_dialog)
        self.assertIsNone(binding.panel)

        self.bridge.open_layers_dialog(self.dialog)
        self.app.processEvents()
        self.assertIsNotNone(binding.panel)
        self.assertIsNot(binding.layers_dialog, window)
        next_panel = binding.panel
        self.dialog.txtX.setText('')
        self.assertFalse(binding.d8_button.isEnabled())
        self.dialog.btnClose.click()
        listener.assert_called_once()
        self.dialog.close()
        next_panel.dispose.assert_called_once()
        self.assertFalse(self.bridge._bindings)

    def test_foreign_named_control_is_not_adopted(self):
        foreign = QPushButton('Ajeno', self.dialog)
        foreign.setObjectName(BUTTON_NAME)
        self.bridge.start()
        self.assertFalse(self.bridge._bindings)
        self.bridge.stop()
        self.assertIs(self.dialog.findChild(QPushButton, BUTTON_NAME), foreign)

    def test_direct_native_destruction_disposes_the_panel_without_finished_signal(self):
        self.bridge.start()
        victim = RationalMethodDialog(self.window)
        victim.setAttribute(Qt.WA_DontShowOnScreen)
        victim.show()
        self.bridge.scan()
        binding = self.bridge._bindings[id(victim)]
        self.bridge.open_layers_dialog(victim)
        dispose = binding.panel.dispose
        victim_id = id(victim)
        sip.delete(victim)
        dispose.assert_called_once()
        self.assertNotIn(victim_id, self.bridge._bindings)

    def test_independent_d8_window_fits_screens_without_resizing_native_ui(self):
        root = Path(__file__).resolve().parents[1]
        source = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', str(root.parent/'inputs/caumax/caumax')))
        ui = source/'rationalmethoddialog.ui'
        if not ui.is_file():
            self.skipTest('Fuentes originales de CAUMAX no disponibles')
        self.dialog.close()
        sip.delete(self.dialog)
        self.dialog = RationalMethodDialog.__new__(RationalMethodDialog)
        QDialog.__init__(self.dialog, self.window)
        uic.loadUi(str(ui), self.dialog)
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.app.processEvents()
        original = [self.dialog.layout().itemAt(i).widget() or self.dialog.layout().itemAt(i).layout()
                    for i in range(self.dialog.layout().count())]
        original_width = self.dialog.width()
        original_height = self.dialog.height()
        binding = self.attach()
        self.app.processEvents()
        self.app.processEvents()
        # Keep the observed native dimensions, expanding only for their own
        # intrinsic minimum; the separately resizable D8 window cannot reflow it.
        self.assertLessEqual(self.dialog.width(), max(original_width, self.dialog.minimumWidth()))
        self.assertLessEqual(self.dialog.height(), original_height)
        self.assertGreater(self.dialog.maximumWidth(), self.dialog.minimumWidth())
        self.assertGreater(self.dialog.maximumHeight(), self.dialog.minimumHeight())
        native_geometry = QRect(self.dialog.geometry())
        for width, height in ((800, 600), (1200, 900)):
            with self.subTest(screen=(width, height)):
                screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, width, height))
                with patch.object(self.dialog, 'screen', return_value=screen):
                    self.bridge.open_layers_dialog(self.dialog)
                    self.app.processEvents()
                    window = binding.layers_dialog
                    self.assertIsNotNone(window)
                    self.assertTrue(window.isVisible())
                    self.assertLessEqual(window.width(), width)
                    self.assertLessEqual(window.height(), height)
                    # This fixture contains only a short label; the window now
                    # follows its content instead of keeping a fixed 560 px height.
                    self.assertGreater(binding.scroll.height(), 40)
                    self.assertGreater(binding.scroll.width(), 300)
                    self.assertEqual(self.dialog.geometry(), native_geometry)
                    current = [self.dialog.layout().itemAt(i).widget()
                               or self.dialog.layout().itemAt(i).layout()
                               for i in range(self.dialog.layout().count())]
                    for item in original:
                        if item is self.dialog.groupBox_5:
                            self.assertTrue(any(scroll.widget() is item
                                                for scroll in self.dialog.findChildren(QScrollArea)))
                        else:
                            self.assertIn(item, current)
                    window.close()
                    self.app.processEvents()
                    self.assertIsNone(binding.layers_dialog)

    def test_basin_button_opens_native_basin_before_flow_exists(self):
        requested=Mock();self.bridge.on_basin_requested=requested
        binding=self.attach()
        self.assertFalse(binding.basin_button.isEnabled())
        self.complete_parameters(binding)
        self.app.processEvents()
        self.assertTrue(binding.basin_button.isEnabled())
        self.assertEqual(binding.basin_button.text(),'IC-5.2 Análisis Cuenca')
        self.assertFalse(binding.basin_button.icon().isNull())
        self.assertEqual(binding.action_row.indexOf(binding.basin_button), 0)
        self.assertEqual(binding.action_row.indexOf(binding.point_button), 1)
        save_row = binding.container.findChild(QHBoxLayout, 'HidroCAUMAXSecondaryActions')
        self.assertEqual(save_row.indexOf(binding.application_button), -1)
        self.assertEqual(save_row.indexOf(binding.d8_button), 0)
        self.assertEqual(binding.application_button.text(), 'Guardar')
        self.assertEqual(len(self.dialog.findChildren(QPushButton,BASIN_BUTTON_NAME)),1)
        query=object();calculator=self.dialog.basinCalc
        with patch('caumax_consulta.rational_basin.capture_rational_query',return_value=query) as capture:
            binding.basin_button.click()
        capture.assert_called_once_with(self.dialog,flow_result=None,parameters_validated=True)
        requested.assert_called_once_with(self.dialog,query)
        self.assertIs(self.dialog.basinCalc,calculator)
        self.assertIsNone(binding.panel)

    def test_manual_footer_is_one_row_with_early_and_late_boundary_button(self):
        from caumax_consulta.rational_export import RationalExportBridge, BUTTON_NAME as SAVE_NAME
        self.dialog.rubberBand = None
        exporter = RationalExportBridge(self.iface)
        try:
            binding = self.attach()
            save = binding.application_button
            original = (save.text(), save.toolTip(), save.styleSheet())
            for cycle in range(2):
                binding.manual_button.click()
                if cycle == 0:
                    exporter.start()
                for _ in range(2):
                    exporter.scan()
                    self.bridge.scan()
                    self.app.processEvents()
                boundary = self.dialog.findChild(QPushButton, SAVE_NAME)
                self.assertEqual(binding.manual_button.text(), 'Modo automático')
                self.assertEqual(save.text(), 'Guardar')
                self.assertIn('#D9F0FF', save.styleSheet())
                for button in (boundary, binding.d8_button):
                    self.assertFalse(button.isEnabled())
                    self.assertTrue(button.isHidden())
                visible = [save, binding.manual_button, binding.basin_button, binding.point_button]
                for b in visible:
                    self.assertTrue(b.isEnabled() and b.isVisible(), b.text())
                self.assertEqual(len({b.geometry().center().y() for b in visible}), 1)
                for left, right in zip(visible, visible[1:]):
                    self.assertLess(left.geometry().right(), right.geometry().left())
                for button in visible:
                    self.assertGreaterEqual(button.width(), button.sizeHint().width())
                with patch.object(binding.manual_mode.panel, 'open_storm') as opened:
                    binding.basin_button.click()
                    opened.assert_called_once_with()
                binding.manual_button.click()
                self.bridge.scan()
                exporter.scan()
                self.app.processEvents()
                self.assertEqual((save.text(), save.toolTip(), save.styleSheet()), original)
                self.assertTrue(binding.d8_button.isVisible() and boundary.isVisible())
                self.assertEqual(save.y(), binding.basin_button.y())
                self.assertLess(save.y(), binding.d8_button.y())
        finally:
            exporter.stop()

    def test_manual_save_shortcut_uses_manual_form_without_a_point(self):
        binding = self.attach()
        binding.manual_button.click()
        with patch.object(binding.manual_mode.panel, 'save_application') as save:
            binding.application_button.click()
            save.assert_called_once_with()
        self.assertNotIn('Guardar punto de estudio',
                         [button.text() for button in binding.container.findChildren(QPushButton)])

    def test_open_project_recovers_manual_footer_and_inputs_without_creating_a_basin(self):
        from caumax_consulta import native_plugin
        from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
        binding = self.attach()
        binding.manual_button.click()
        panel = binding.manual_mode.panel
        for key, text in dict(area='3', tc='0,5', pd='86,81', torrentiality='10',
                              p0='8,27', beta='1', ft='1').items():
            panel.fields[key].setText(text)
        expected = panel.result
        self.assertAlmostEqual(expected.flow, 30.10, places=2)
        folder = Path(self.temp.name)
        filename = str(folder / 'aplicacion.hidrocuenca')
        plugin = SimpleNamespace(iface=self.iface, _rational_layers=self.bridge,
                                 clear_layers_action=Mock(), _clear_generated_layers=Mock(),
                                 _rational_inputs=Mock(), _rational=Mock(), _updates=Mock())
        action = Mock()
        action.trigger.side_effect = lambda: (self.dialog.show(), self.app.processEvents())
        with patch('caumax_consulta.consultation_paths.application_directory', return_value=folder), \
                patch('caumax_consulta.consultation_paths.consultation_directory', return_value=folder), \
                patch('caumax_consulta.storage_layout.results_root', return_value=folder), \
                patch.object(QFileDialog, 'getSaveFileName', return_value=(filename, '')), \
                patch('caumax_consulta.example_projects.choose_portable_project',
                      return_value=('other', None)), \
                patch.object(QFileDialog, 'getOpenFileName', return_value=(filename, '')), \
                patch.object(project_native_restore, '_native_action', return_value=action) as route, \
                patch.object(project_native_restore, '_show_restored_basin') as basin, \
                patch.object(QMessageBox, 'critical') as error:
            binding.application_button.click()
            binding.manual_button.click()
            self.dialog.hide()
            native_plugin.NativeCaumaxPlugin._open_saved_project(plugin)
            self.app.processEvents()
            plugin._clear_generated_layers.assert_called_once_with()
            error.assert_not_called()
            route.assert_called_once_with(self.iface, 'rational')
            basin.assert_not_called()
        self.assertTrue(binding.manual_mode.active)
        self.assertEqual(binding.manual_mode.panel.result, expected)
        self.assertEqual(binding.manual_button.text(), 'Modo automático')
        self.assertTrue(binding.application_button.isEnabled())

    def _save_fixture(self):
        detail = QDialog(self.dialog)
        detail.analysis = object()
        detail.save_project_button = QPushButton(detail)
        saved = Mock()
        detail.save_project_button.clicked.connect(saved)
        detail.query = NativeQuery(None, 100, 1, 2, self.canvas.mapSettings().destinationCrs(),
                                   self.paths['FLOWDIRS'], self.paths['MDT'], 'Cuenca',
                                   source_kind='rational', rational_context={'fingerprint': 'test'})
        detail.set_rational_input_handler = Mock()
        detail.update_rational_query = Mock()
        self.bridge.on_basin_requested = Mock(
            side_effect=lambda native, query: self.bridge.register_basin_display(native, detail))
        binding = self.attach()
        self.assertFalse(binding.application_button.isEnabled())
        self.complete_parameters(binding)
        self.assertTrue(binding.application_button.isEnabled())
        return binding, detail, saved

    def test_normal_save_opens_detail_once_and_waits_for_current_analysis(self):
        binding, detail, saved = self._save_fixture()
        detail._task = object()
        with patch('caumax_consulta.rational_basin.capture_rational_query', return_value=detail.query):
            binding.application_button.click()
            binding.application_button.click()
        self.bridge.on_basin_requested.assert_called_once_with(self.dialog, detail.query)
        self.assertFalse(binding.application_button.isEnabled())
        saved.assert_not_called()
        detail._task = None
        detail.save_project_button.setEnabled(False)
        self.bridge.scan()
        saved.assert_not_called()
        detail.save_project_button.setEnabled(True)
        self.bridge.scan()
        self.bridge.scan()
        saved.assert_called_once()
        with patch('caumax_consulta.rational_layers_bridge.rational_query_with_flow',
                   return_value=detail.query):
            binding.application_button.click()
        self.assertEqual(saved.call_count, 2)
        self.assertEqual(self.bridge.on_basin_requested.call_count, 1)

    def test_pending_save_discarded_on_study_change(self):
        binding, detail, saved = self._save_fixture()
        detail._task = object()
        with patch('caumax_consulta.rational_basin.capture_rational_query', return_value=detail.query):
            binding.application_button.click()
        self.dialog.txtX.setText('345678')
        detail._task = None
        self.bridge.scan()
        self.assertIsNone(binding.pending_save)
        saved.assert_not_called()

    def test_pending_save_discarded_on_period_change(self):
        binding, detail, saved = self._save_fixture()
        detail._task = object()
        with patch('caumax_consulta.rational_basin.capture_rational_query', return_value=detail.query):
            binding.application_button.click()
        self.dialog.comboReturnPeriod.setCurrentText('5')
        detail._task = None
        self.bridge.scan()
        self.assertIsNone(binding.pending_save)
        saved.assert_not_called()

    def test_frequency_anchors_are_captured_from_the_successful_native_calculation(self):
        binding = self.attach()
        self.complete_parameters(binding)
        self.dialog.txtResultFlow.setText('27')
        self.dialog.txtResultReturnPeriod.setText('100')
        self.bridge.calculation_started(self.dialog, 'flow')
        event = dict(completed=True, flow_writes=['27'], period_writes=['100'],
                     accepted_flow=27, accepted_period=100, supporting_flows=[2, 5, 9, 15, 27, 38])
        with patch.object(binding.native_layout_controller.sections, 'refresh_derived_rainfall') as refresh:
            self.bridge.calculation_finished(self.dialog, 'flow', event)
        refresh.assert_called_once_with()
        self.assertEqual(binding.flow_result['frequency'],
                         dict(flows=[2, 5, 9, 15, 27, 38], maximum_period=500,
                              accepted_ordinary=False))
        self.dialog.txtP0.setText('13')
        self.assertIsNone(binding.flow_result)

    def test_active_mco_uses_the_same_unmixed_peak_in_form_and_basin_query(self):
        from caumax_consulta.rational_frequency import FrequencyPoint, ORDINARY_FLOOD, PERIODS
        binding, detail, _ = self._save_fixture()
        dialog = self.dialog
        dialog.chkOrdinaryMaxFlood.setChecked(True)
        self.bridge.register_basin_display(dialog, detail)
        dialog.basinCalc.rain = dict(zip(PERIODS, (32.8, 42.8, 50.6, 61.07, 77.87, 99.67)))
        reference = {t: FrequencyPoint(t, q, 'CEDEX') for t, q in
                     zip(PERIODS, (6.02, 9.29, 11.86, 14.81, 19.52, 24.99))}
        ordinary = FrequencyPoint(3.5, 8.17, ORDINARY_FLOOD)
        edits = self.bridge._external_series(binding)
        edits[2] = 39.
        for pd5 in (None, 56.):
            with self.subTest(pd5=pd5):
                if pd5 is not None:
                    edits[5] = pd5
                self.bridge.calculation_started(dialog, 'flow')
                dialog.txtResultFlow.setText('9.15')
                dialog.txtResultReturnPeriod.setText('3.5')
                event = dict(completed=True, flow_writes=['9.15'], period_writes=['3.5'],
                             accepted_flow=9.15, accepted_period=3.5,
                             supporting_flows=[p.flow for p in reference.values()])
                direct = dict(reference)
                direct[2] = FrequencyPoint(2., 7.5, 'Externo')
                if pd5 is not None:
                    direct[5] = FrequencyPoint(5., 11.5, 'Externo')
                with patch('caumax_consulta.rational_frequency.rational_anchors', return_value=direct) as anchors, \
                        patch('caumax_consulta.rational_layers_bridge.rational_anchors', return_value=reference), \
                        patch('caumax_consulta.rational_layers_bridge._capture_ordinary_flood', return_value=ordinary):
                    self.bridge.calculation_finished(dialog, 'flow', event)
                query = detail.update_rational_query.call_args.args[0]
                self.assertEqual(dialog.txtResultFlow.text(), '8.17')
                self.assertEqual(query.flow, 8.17)
                self.assertEqual(query.rational_context['flow_result'], binding.flow_result)
                series = binding.flow_result['frequency']
                self.assertEqual(series['cedex_ordinary_flood']['flow'], 8.17)
                self.assertAlmostEqual(series['ordinary_flood']['flow'], 8.17)
                self.assertEqual(anchors.call_args.kwargs['supporting'], ())
                self.assertEqual(series['flows'], [p.flow for p in direct.values()])

    def test_only_new_accepted_flow_with_unchanged_inputs_is_attached_to_the_basin(self):
        self.bridge.on_basin_requested=Mock()
        binding=self.attach();self.complete_parameters(binding)
        self.bridge.calculation_started(self.dialog,'flow')
        self.bridge.calculation_finished(self.dialog,'flow',dict(completed=True,flow_writes=[],period_writes=[]))
        self.assertIsNone(binding.flow_result)
        self.assertTrue(binding.basin_ready)
        self.assertEqual(self.dialog.txtResultFlow.text(),'27')
        self.bridge.calculation_started(self.dialog,'flow')
        self.bridge.calculation_finished(self.dialog,'flow',dict(completed=True,flow_writes=['27'],period_writes=['100']))
        self.assertEqual(binding.flow_result,dict(flow=27.,period=100.))
        with patch('caumax_consulta.rational_basin.capture_rational_query',return_value=object()) as capture:
            binding.basin_button.click()
        self.assertEqual(capture.call_args.kwargs['flow_result'],dict(flow=27.,period=100.))
        changed=Mock();self.bridge.on_query_started=changed
        self.dialog.txtP0.setText('13')
        changed.assert_called_once_with(self.dialog)
        self.assertIsNone(binding.flow_result)
        self.assertTrue(binding.basin_ready)
        self.dialog.comboReturnPeriod.setCurrentText('5')
        self.assertFalse(self.dialog.btnCalculate.isEnabled())
        self.assertTrue(binding.basin_button.isEnabled())
        with patch('caumax_consulta.rational_basin.capture_rational_query',return_value=object()) as capture:
            binding.basin_button.click()
        capture.assert_called_once_with(self.dialog,flow_result=None,parameters_validated=True)
        self.dialog.txtResultReturnPeriod.setText('5')
        self.bridge.calculation_started(self.dialog,'flow')
        self.dialog.txtP0.setText('14')
        self.bridge.calculation_finished(self.dialog,'flow',dict(completed=True,flow_writes=['27'],period_writes=['5']))
        self.assertIsNone(binding.flow_result)
        self.assertTrue(binding.basin_ready)

    def test_recalculation_coordinates_and_source_changes_invalidate_the_native_basin(self):
        self.bridge.on_basin_requested=Mock()
        changed=Mock();self.bridge.on_query_started=changed
        binding=self.attach();self.complete_parameters(binding)
        binding.query_opened=True
        self.bridge.calculation_started(self.dialog,'parameters')
        changed.assert_called_once_with(self.dialog)
        self.assertFalse(binding.basin_button.isEnabled())
        self.bridge.calculation_finished(self.dialog,'parameters',dict(completed=True,ready_writes=[False]))
        self.assertFalse(binding.basin_ready)
        self.bridge.scan()
        self.assertFalse(binding.basin_button.isEnabled())
        self.complete_parameters(binding)
        self.dialog.txtX.setText('342400')
        self.assertFalse(binding.basin_ready)
        self.complete_parameters(binding)
        binding.query_opened=True;changed.reset_mock()
        replacement=Path(self.temp.name)/'new-source.tif'
        replacement.write_bytes(b'New configured source')
        self.paths['MDT']=str(replacement)
        self.bridge.scan()
        changed.assert_called_once_with(self.dialog)
        self.assertFalse(binding.basin_ready)
        self.assertFalse(binding.basin_button.isEnabled())

    def test_repeated_attachment_and_close_remove_both_owned_controls(self):
        self.bridge.on_basin_requested=Mock()
        binding=self.attach();self.complete_parameters(binding)
        self.bridge.scan();self.bridge.start()
        self.assertEqual(len(self.dialog.findChildren(QPushButton,BASIN_BUTTON_NAME)),1)
        self.bridge.stop()
        self.assertIsNone(self.dialog.findChild(QPushButton,BASIN_BUTTON_NAME))
        self.assertIsNone(self.dialog.findChild(QPushButton,BUTTON_NAME))


if __name__ == '__main__':
    unittest.main()
