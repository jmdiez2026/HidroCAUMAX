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
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QIcon, QPixmap
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QPushButton,
    QVBoxLayout, QWidget,
)
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry,
                       QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolEmitPoint, QgsRubberBand

from caumax_consulta.caumax_bridge import LOGO_PATH
from caumax_consulta.rational_layers_bridge import BASIN_BUTTON_NAME, BUTTON_NAME, FREQUENCY_BUTTON_NAME, PANEL_NAME, RationalLayersBridge


class _PointTool(QObject):
    canvasClicked = pyqtSignal(object, object)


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
            binding.button.click()
            self.app.processEvents()
        return binding

    def native_picker(self):
        self.dialog.tool = QgsMapToolEmitPoint(self.canvas)
        self.dialog.tool.canvasClicked.connect(self.dialog.updatePoint)
        self.dialog.btnGetPoint = QPushButton('Seleccionar en mapa', self.dialog)
        clicked = Mock(side_effect=lambda checked=False:
                       self.canvas.setMapTool(self.dialog.tool))
        self.dialog.btnGetPoint.clicked.connect(clicked)
        return clicked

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
        binding.button.click()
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
        with patch('caumax_consulta.native_plugin.BasinDialog', return_value=child):
            plugin._open_basin(self.dialog, SimpleNamespace(source_kind='rational'))
        self.assertFalse(original.isVisible())
        self.assertIsNone(binding.panel)
        for key, visible in (('500', False), ('25', False), ('5', False), ('500', False)):
            child._active_resolution_key = key
            child.analysis = SimpleNamespace(cell_width=float(key), cell_height=float(key))
            child.active_resolution_changed.emit(key)
            self.assertEqual(original.isVisible(), visible)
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

    def test_explicit_apply_configures_native_layers_and_retires_stale_calculation(self):
        from caumax_consulta.native_plugin import NativeCaumaxPlugin

        class DetailedBasin(QDialog):
            active_resolution_changed = pyqtSignal(str)

            def set_apply_caumax_sources_handler(self, handler):
                self.apply_sources = handler

        binding = self.attach()
        self.complete_parameters(binding)
        binding.query_opened = True
        self.bridge.on_query_started = Mock()
        self.dialog.btnReport = QPushButton('Informe', self.dialog)
        self.dialog.btnFrequencyLaw = QPushButton('Ley de frecuencia', self.dialog)
        self.dialog.btnFitInfo = QPushButton('Ajuste', self.dialog)
        self.dialog.calcParameters = Mock()
        self.dialog.calculate = Mock()
        original_coordinates = self.dialog.txtX.text(), self.dialog.txtY.text()
        original_p0 = self.dialog.txtP0.text()
        plugin = NativeCaumaxPlugin.__new__(NativeCaumaxPlugin)
        QObject.__init__(plugin)
        plugin._rational_layers = self.bridge
        child = DetailedBasin(self.dialog)
        child.analysis = SimpleNamespace(cell_width=5., cell_height=5.)
        plugin._link_rational_resolution(self.dialog, child)
        query = object()
        with patch('caumax_consulta.rational_source_recovery.apply_active_rational_pair',
                   return_value=(('mdt.tif', 'd8.tif'), True)) as activate:
            message = child.apply_sources(query, child.analysis)
        activate.assert_called_once_with(self.dialog, query, child.analysis)
        self.assertIn('5 × 5 m', message)
        self.assertIn('Calcular variables intermedias', message)
        self.assertIsNone(self.dialog.basinCalc)
        self.assertFalse(binding.basin_ready)
        self.assertFalse(self.dialog.btnCalculate.isEnabled())
        self.assertFalse(self.dialog.btnReport.isEnabled())
        self.assertFalse(self.dialog.btnFrequencyLaw.isEnabled())
        self.assertFalse(self.dialog.btnFitInfo.isEnabled())
        self.assertEqual(self.dialog.txtResultFlow.text(), '')
        self.assertEqual(self.dialog.txtP0.text(), original_p0)
        self.assertEqual((self.dialog.txtX.text(), self.dialog.txtY.text()), original_coordinates)
        self.dialog.calcParameters.assert_not_called()
        self.dialog.calculate.assert_not_called()
        self.bridge.on_query_started.assert_not_called()
        self.assertIs(binding.basin_display_ref(), child)
        sip.delete(child)

    def test_native_apply_rejects_busy_or_unbound_dialog_before_touching_sources(self):
        binding = self.attach()
        child = QDialog(self.dialog)
        analysis = SimpleNamespace(cell_width=5., cell_height=5.)
        with patch('caumax_consulta.rational_source_recovery.apply_active_rational_pair') as activate:
            with self.assertRaisesRegex(ValueError, 'no está disponible'):
                self.bridge.apply_basin_sources(self.dialog, child, object(), analysis)
            self.bridge.register_basin_display(self.dialog, child)
            binding.calculating.add('flow')
            with self.assertRaisesRegex(ValueError, 'no está disponible'):
                self.bridge.apply_basin_sources(self.dialog, child, object(), analysis)
            activate.assert_not_called()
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

    def test_red_clean_button_is_last_at_right_and_uses_shared_cleanup(self):
        binding = self.attach()
        self.app.processEvents()
        clean = binding.clean_button
        self.assertIs(binding.action_row.itemAt(binding.action_row.count()-1).widget(), clean)
        self.assertEqual(clean.text(), 'Limpiar capas')
        self.assertFalse(clean.icon().isNull())
        self.assertIn('#FADBD8', clean.styleSheet())
        self.assertIn('padding: 2px 6px', clean.styleSheet())
        self.assertLess(binding.closure_button.geometry().right(), clean.x())
        frame = clean.parentWidget()
        right_margin = frame.layout().contentsMargins().right()
        self.assertLessEqual(frame.width() - 1 - clean.geometry().right(), right_margin + 2)
        with patch('caumax_consulta.clean_layers_ui.confirm_cleanup', return_value='Limpieza terminada') as cleanup:
            clean.click()
        cleanup.assert_called_once_with(self.dialog)
        self.assertEqual(binding.error.text(), 'Limpieza terminada')

    def test_separate_gea_calculate_leaves_native_button_unchanged_and_cleans_up(self):
        button = self.dialog.btnCalculate
        original_size = QSize(19, 13)
        button.setIconSize(original_size)
        text, style = button.text(), button.styleSheet()
        clicked = Mock()
        button.clicked.connect(clicked)
        self.assertTrue(button.icon().isNull())
        requested = Mock()
        self.bridge.on_frequency_requested = requested
        binding = self.attach()
        self.app.processEvents()
        self.assertIs(self.dialog.btnCalculate, button)
        self.assertTrue(button.icon().isNull())
        self.assertEqual(button.iconSize(), original_size)
        self.assertFalse(binding.frequency_button.icon().isNull())
        self.assertEqual(binding.frequency_button.text(), 'Calcular Q vs. T')
        self.assertEqual(binding.action_row_bottom.indexOf(binding.frequency_button), 0)
        self.assertEqual(binding.action_row_bottom.indexOf(binding.basin_button), 1)
        self.assertEqual(binding.action_row_bottom.indexOf(binding.button), 2)
        self.assertEqual(binding.action_row.indexOf(binding.clean_button), 3)
        self.assertEqual(binding.action_row.spacing(), 6)
        self.assertEqual(binding.action_row_bottom.spacing(), 6)
        self.assertEqual((button.text(), button.styleSheet()), (text, style))
        button.setEnabled(True)
        button.click()
        clicked.assert_called_once()
        self.bridge.scan()
        binding.frequency_button.click()
        requested.assert_called_once_with(self.dialog)
        clicked.assert_called_once()
        button.setEnabled(False)
        self.bridge.scan()
        self.assertFalse(binding.frequency_button.isEnabled())
        self.bridge.stop()
        self.assertIsNone(self.dialog.findChild(QPushButton, FREQUENCY_BUTTON_NAME))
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

    def test_four_blue_buttons_share_one_gea_logo_and_restore_export_on_detach(self):
        from caumax_consulta.rational_export import RationalExportBridge, BUTTON_NAME as SAVE_NAME
        self.dialog.rubberBand = None
        exporter = RationalExportBridge(self.iface)
        try:
            exporter.start()
            button = self.dialog.findChild(QPushButton, SAVE_NAME)
            self.assertIsNotNone(button)
            binding = self.attach()
            self.app.processEvents()
            self.assertFalse(button.icon().isNull())
            self.assertTrue(button.isVisible())
            self.assertEqual(self.dialog.horizontalLayout_2.indexOf(button), -1)
            self.assertEqual(binding.action_row.indexOf(button), 1)
            self.assertEqual(binding.action_row_bottom.indexOf(binding.basin_button), 1)
            self.assertEqual(binding.action_row_bottom.indexOf(binding.button), 2)
            self.assertEqual(len(self.dialog.findChildren(QPushButton, SAVE_NAME)), 1)
            self.assertEqual(binding.container.findChildren(QPushButton, SAVE_NAME), [button])
            logos = binding.container.findChildren(QLabel, 'HidroCAUMAXSharedGEALogo')
            self.assertEqual(len(logos), 1)
            logo = logos[0]
            logo_pixmap = logo.pixmap()
            self.assertFalse(logo_pixmap.isNull())
            original = QPixmap(str(LOGO_PATH))
            self.assertEqual(logo_pixmap.size(), original.scaledToHeight(logo_pixmap.height()).size())
            top_buttons = (binding.closure_button, button, binding.complete_button)
            bottom_buttons = (binding.frequency_button, binding.basin_button, binding.button)
            strip = logo.parentWidget().layout()
            self.assertEqual(strip.getItemPosition(strip.indexOf(logo)), (0, 0, 2, 1))
            self.assertLess(logo.geometry().right(), top_buttons[0].x())
            self.assertEqual(top_buttons[0].x(), bottom_buttons[0].x())
            self.assertLessEqual(abs(logo.y() - top_buttons[0].y()), 1)
            self.assertLessEqual(abs(logo.geometry().bottom()
                                     - bottom_buttons[0].geometry().bottom()), 1)
            self.assertEqual(len({b.geometry().center().y() for b in top_buttons}), 1)
            self.assertEqual(len({b.geometry().center().y() for b in bottom_buttons}), 1)
            self.assertGreater(bottom_buttons[0].geometry().center().y(),
                               top_buttons[0].geometry().center().y())
            for row in ((*top_buttons, binding.clean_button), bottom_buttons):
                for previous, following in zip(row, row[1:]):
                    self.assertLess(previous.geometry().right(), following.x())
            for b in (*top_buttons, *bottom_buttons):
                self.assertFalse(b.icon().isNull())
                self.assertIn('#D9F0FF', b.styleSheet())
                self.assertIn('padding: 2px 6px', b.styleSheet())
                # No elided text and both rows use a uniform compact height.
                self.assertGreaterEqual(b.width(), b.sizeHint().width())
                self.assertEqual(b.iconSize(), QSize(18, 18))
                # Offscreen Qt may defer geometry after reparenting a fixed-size
                # button; validate readable actual height and compact styling.
                self.assertGreaterEqual(b.height(), b.fontMetrics().height() + 2)
                self.assertLessEqual(b.height(), 32, b.text())
                self.assertEqual(b.minimumHeight(), b.maximumHeight())
            self.assertLessEqual(binding.button.geometry().right(), binding.button.parentWidget().width())
            self.dialog.resize(self.dialog.width() + 120, self.dialog.height())
            self.app.processEvents()
            self.assertEqual(top_buttons[0].x(), bottom_buttons[0].x())
            clicked = Mock()
            with patch.object(exporter, 'export_dialog', clicked):
                button.setEnabled(True)
                button.click()
            clicked.assert_called_once_with(self.dialog)
            self.bridge.stop()
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(self.dialog.horizontalLayout_2.indexOf(button), 0)
            self.assertFalse(button.icon().isNull())
        finally:
            exporter.stop()
        self.assertIsNone(self.dialog.findChild(QPushButton, SAVE_NAME))

    def test_compact_gea_has_no_extra_vertical_space_or_truncated_labels(self):
        from caumax_consulta.rational_export import RationalExportBridge
        self.dialog.rubberBand = None
        exporter = RationalExportBridge(self.iface)
        try:
            exporter.start()
            binding = self.attach()
            self.app.processEvents()
            buttons = (binding.frequency_button, binding.basin_button,
                       binding.button, binding.closure_button,
                       self.dialog.findChild(QPushButton, 'btnExportarCuencaAuxiliar'),
                       binding.complete_button, binding.clean_button)
            self.assertTrue(all(b is not None for b in buttons))
            self.assertEqual(binding.action_row.spacing(), 6)
            self.assertEqual(binding.action_row_bottom.spacing(), 6)
            frame = binding.container.findChild(QWidget, 'HidroCAUMAXRationalActionFrame')
            self.assertIsNotNone(frame)
            margins = frame.layout().contentsMargins()
            self.assertLessEqual(margins.top() + margins.bottom(), 6)
            self.assertEqual(frame.layout().verticalSpacing(), 3)
            self.assertEqual(frame.layout().horizontalSpacing(), 6)
            heights = {b.height() for b in buttons}
            # Button heights may differ by a few pixels before the offscreen
            # parent has propagated child geometry. Both rows stay compact.
            self.assertLessEqual(max(heights) - min(heights), 6)
            self.assertLessEqual(max(heights), 32)
            for b in buttons:
                self.assertFalse(b.icon().isNull())
                self.assertEqual(b.iconSize(), QSize(18, 18))
                self.assertGreaterEqual(b.width(), b.sizeHint().width(), b.text())
                self.assertGreaterEqual(b.height(), b.fontMetrics().height() + 2)
                self.assertLessEqual(b.height(), b.fontMetrics().height() + 11)
            self.assertLessEqual(frame.height(), 2 * max(heights) + 22)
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
            self.assertEqual(binding.action_row.indexOf(button), 1)
            self.assertEqual(len(self.dialog.findChildren(QPushButton, SAVE_NAME)), 1)
            exporter.stop()
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.bridge.scan()
            self.assertIsNone(self.dialog.findChild(QPushButton, SAVE_NAME))
            self.assertTrue(binding.container.isVisible())
        finally:
            exporter.stop()

    def test_native_height_fits_content_preserves_width_and_restores_on_unload(self):
        self.app.processEvents()
        original = self.dialog.size()
        original_spacing = self.dialog.layout().spacing()
        binding = self.attach()
        self.app.processEvents()
        self.assertGreaterEqual(self.dialog.width(), original.width())
        self.assertLessEqual(binding.clean_button.geometry().right(), binding.clean_button.parentWidget().width())
        self.assertLess(self.dialog.height(), original.height())
        self.bridge.stop()
        self.app.processEvents()
        self.assertEqual(self.dialog.size(), original)
        self.assertEqual(self.dialog.layout().spacing(), original_spacing)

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
        binding = self.attach()
        editor = self.dialog.findChild(QLineEdit, 'hidrocaumax_decimal_txtX')
        self.assertIsNotNone(editor)
        self.assertEqual(editor.text(), '342324,8')
        self.assertEqual(self.dialog.txtX.text(), '342324.8')
        self.assertIsNotNone(binding.decimal_presentation)
        self.bridge.stop()
        self.assertIsNone(self.dialog.findChild(QLineEdit, 'hidrocaumax_decimal_txtX'))
        self.assertEqual(self.dialog.txtX.text(), '342324.8')

    def test_lazy_idempotent_binding_and_independent_current_query(self):
        original_items = [self.dialog.layout().itemAt(i) for i in range(self.dialog.layout().count())]
        binding = self.attach()
        self.bridge.start()
        self.assertEqual(len(self.dialog.findChildren(QPushButton, BUTTON_NAME)), 1)
        self.assertIsNone(binding.panel)
        self.assertIsNone(self.dialog.basinCalc)
        self.assertEqual(self.dialog.layout().itemAt(len(original_items)).widget(), binding.container)
        binding.button.click()
        query = binding.panel.context_getter()
        self.assertEqual((query.x, query.y), (342324.8, 4709533.9))
        self.assertEqual(query.crs.authid(), 'EPSG:25830')
        self.assertEqual(query.dem_path, self.paths['MDT'])
        self.assertEqual(query.directions_path, self.paths['FLOWDIRS'])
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
        self.assertEqual(query.dem_path, str(new_path))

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
        original = [self.dialog.layout().itemAt(i)
                    for i in range(self.dialog.layout().count())]
        listener = Mock()
        self.dialog.btnClose.clicked.connect(listener)
        binding = self.attach()
        QTest.qWait(30)  # Settle queued logo sizes before measuring the parent.
        native_geometry = QRect(self.dialog.geometry())
        native_body = self.dialog.body
        binding.button.click()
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
            self.assertIs(self.dialog.layout().itemAt(index), item)

        # Clicking twice focuses the same dialog, it does not duplicate it.
        binding.button.click()
        self.app.processEvents()
        self.assertIs(binding.layers_dialog, window)
        window.close()
        self.app.processEvents()
        panel.dispose.assert_called_once()
        self.assertIsNone(binding.layers_dialog)
        self.assertIsNone(binding.panel)

        binding.button.click()
        self.app.processEvents()
        self.assertIsNotNone(binding.panel)
        self.assertIsNot(binding.layers_dialog, window)
        next_panel = binding.panel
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
        binding.button.click()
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
        original = [self.dialog.layout().itemAt(i)
                    for i in range(self.dialog.layout().count())]
        original_width = self.dialog.width()
        binding = self.attach()
        self.app.processEvents()
        self.app.processEvents()
        # Nested native group boxes update their cached minimum on a later
        # layout event. The fit must use that settled size, not leave a gap.
        self.assertGreaterEqual(self.dialog.width(), original_width)
        self.assertEqual(self.dialog.height(), self.dialog.minimumSizeHint().height())
        native_geometry = QRect(self.dialog.geometry())
        for width, height in ((800, 600), (1200, 900)):
            with self.subTest(screen=(width, height)):
                screen = SimpleNamespace(availableGeometry=lambda: QRect(0, 0, width, height))
                with patch.object(self.dialog, 'screen', return_value=screen):
                    binding.button.click()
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
                    for index, item in enumerate(original):
                        self.assertIs(self.dialog.layout().itemAt(index), item)
                    window.close()
                    self.app.processEvents()
                    self.assertIsNone(binding.layers_dialog)

    def test_basin_button_precedes_generation_and_opens_native_basin_before_flow_exists(self):
        requested=Mock();self.bridge.on_basin_requested=requested
        binding=self.attach()
        self.assertFalse(binding.basin_button.isEnabled())
        self.complete_parameters(binding)
        self.app.processEvents()
        self.assertTrue(binding.basin_button.isEnabled())
        self.assertEqual(binding.basin_button.text(),'IC-5.2 Análisis Cuenca')
        self.assertFalse(binding.basin_button.icon().isNull())
        self.assertEqual(binding.action_row_bottom.indexOf(binding.frequency_button), 0)
        self.assertEqual(binding.action_row_bottom.indexOf(binding.basin_button), 1)
        self.assertEqual(binding.action_row_bottom.indexOf(binding.button), 2)
        self.assertEqual(binding.action_row.indexOf(binding.closure_button), 0)
        self.assertEqual(binding.action_row.indexOf(binding.complete_button), 1)
        self.assertEqual(binding.closure_button.text(), 'Guardar Cierre')
        self.assertEqual(binding.complete_button.text(), 'Guardar IC-5.2')
        self.assertEqual(binding.button.text(), 'Mejorar resolución MDT')
        self.assertFalse(binding.button.icon().isNull())
        self.assertEqual(len(self.dialog.findChildren(QPushButton,BASIN_BUTTON_NAME)),1)
        query=object();calculator=self.dialog.basinCalc
        with patch('caumax_consulta.rational_basin.capture_rational_query',return_value=query) as capture:
            binding.basin_button.click()
        capture.assert_called_once_with(self.dialog,flow_result=None,parameters_validated=True)
        requested.assert_called_once_with(self.dialog,query)
        self.assertIs(self.dialog.basinCalc,calculator)
        self.assertIsNone(binding.panel)

    def test_new_gea_buttons_save_rational_closure_and_complete_basin(self):
        from caumax_consulta import rational_layers_bridge as ui
        from caumax_consulta import closure_layers
        current = self.attach()
        self.dialog.txtX.setText('353387,14651812')
        self.dialog.txtY.setText('4725249,11019012')
        callback = Mock()
        self.bridge.on_complete_basin_requested = callback
        self.assertEqual(current.complete_button.text(), 'Guardar IC-5.2')
        self.assertEqual(current.closure_button.text(), 'Guardar Cierre')
        current.complete_button.click()
        callback.assert_called_once_with(self.dialog)
        # Exercise the actual SHP writer, not a mock of the imported module:
        # saved closures must be valid on disk but absent from the QGIS tree.
        from qgis.core import QgsProject, QgsVectorLayer
        output = Path(self.temp.name) / 'Cierre_353387_4725249.shp'
        with patch.object(ui.QFileDialog, 'getSaveFileName',
                          return_value=(str(output), 'Shapefile (*.shp)')) as chooser, \
             patch.object(ui.QMessageBox, 'warning') as warnings:
            current.closure_button.click()
        warnings.assert_not_called()
        chooser.assert_called_once()
        self.assertEqual(Path(chooser.call_args.args[2]).name,
            'IC-5.2 Método Racional_Cierre_CursoPrincipal_X353387_Y4725249.shp')
        self.assertTrue(output.is_file(), f'No se generó el SHP: {current.error.text()}')
        saved = QgsVectorLayer(str(output), 'Cierre verificado', 'ogr')
        try:
            self.assertTrue(saved.isValid())
            self.assertEqual(saved.featureCount(), 1)
            point = next(saved.getFeatures()).geometry().asPoint()
            self.assertAlmostEqual(point.x(), 353387.14651812, places=6)
            self.assertAlmostEqual(point.y(), 4725249.11019012, places=6)
            self.assertEqual(saved.crs().authid(), 'EPSG:25830')
        finally:
            if saved.dataProvider() is not None:
                saved.dataProvider().forceReload()
            sip.delete(saved)
        self.assertFalse(any(
            layer.source().split('|', 1)[0] == str(output)
            for layer in QgsProject.instance().mapLayers().values()))
        self.assertIn(str(output), current.error.text())

    def test_default_rational_closure_filename_uses_selected_actual_coordinates(self):
        from caumax_consulta import rational_layers_bridge as ui
        binding = self.attach()
        self.dialog.txtX.setText('338325,6')
        self.dialog.txtY.setText('4600621,8')
        with patch('caumax_consulta.storage_layout.results_root', return_value=Path(self.temp.name)), \
                patch.object(ui.QFileDialog, 'getSaveFileName', return_value=('', '')) as chooser:
            binding.closure_button.click()
        self.assertEqual(chooser.call_count, 1)
        suggested = Path(chooser.call_args.args[2])
        self.assertEqual(suggested, Path(self.temp.name) / 'Capas_Generadas' /
                         'IC-5.2 Método Racional_Cierre_CursoPrincipal_X338326_Y4600622.shp')
        self.assertEqual(chooser.call_args.args[3], 'Shapefile (*.shp)')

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
        self.assertTrue(binding.button.isEnabled())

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
