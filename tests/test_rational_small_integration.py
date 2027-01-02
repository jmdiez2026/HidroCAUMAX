"""Small rational watersheds through the actual CAUMAX form and calculator."""
import ast
from functools import partial
import math
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import osr
from qgis.PyQt import sip, uic
from qgis.PyQt.QtCore import QObject, QSettings, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QIntValidator
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QMainWindow, QSizePolicy
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY,
                       QgsWkbTypes)
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMessageBar, QgsRubberBand, QgsVertexMarker

from caumax_consulta.basin_dialog import AnalysisTask
from caumax_consulta.rational_inputs import RationalInputsBridge
from caumax_consulta.rational_layers_bridge import RationalLayersBridge
from caumax_consulta.rational_small import SmallTerrain
from caumax_consulta.terrain import analyze_basin
from test_rational_basin import _write
from test_rational_inputs import NATIVE_SOURCE, native_class
from test_rational_layers_bridge import _CompletingMapTool


PERIODS = (2, 5, 10, 25, 100, 500)


@unittest.skipUnless(all((NATIVE_SOURCE / name).is_file() for name in
    ('rationalmethoddialog.ui', 'rationalmethoddialog.py', 'basincalculator.py')),
    'Set HIDROCAUMAX_CAUMAX_SOURCE to the CAUMAX 3.0 source directory')
class SmallRationalIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        profile = str(self.root / 'profile.ini')

        class TestSettings(QSettings):
            def __init__(self):
                super().__init__(profile, QSettings.IniFormat)

        self.settings = TestSettings()
        self.settings.setValue('/caumax/basinsize', 10)
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas,
                                messageBar=Mock())
        self._rasters()
        native = self._native_module(iface)
        self.dialog = native.RationalMethodDialog()
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.queries = []
        self.inputs = RationalInputsBridge(iface)
        self.layers = RationalLayersBridge(iface, lambda _, query: self.queries.append(query))
        self.inputs.calculation_started.connect(self.layers.calculation_started)
        self.inputs.calculation_finished.connect(self.layers.calculation_finished)
        self.inputs.start()
        self.layers.start()
        self.binding = self.layers._bindings[id(self.dialog)]
        self.binding.recalculation_timer.setInterval(10)
        self.terrain = SimpleNamespace(analysis=analyze_basin(self.fine[1], self.fine[0], *self.point),
                                       dem_path=self.fine[0], directions_path=self.fine[1])
        storage = patch('caumax_consulta.rational_small_controller.results_directory', return_value=self.root)
        storage.start()
        self.addCleanup(storage.stop)
        task = patch('caumax_consulta.free_basin_dialog.build_free_basin', return_value=self.terrain)
        self.builder = task.start()
        self.addCleanup(task.stop)

    def tearDown(self):
        self.layers.stop()
        self.inputs.stop()
        self.dialog.close()
        sip.delete(self.window)
        self.app.processEvents()

    def _rasters(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        grid = (349000, 500, 0, 4650500, 0, -500)
        self.paths = {}
        climate = {'P0': 12., 'i1id': 9.}
        climate.update({f'RAIN_{t}': 40. + 10 * i for i, t in enumerate(PERIODS)})
        for key, value in dict(climate, MDT=100., FLOWDIRS=0).items():
            self.paths[key] = str(self.root / f'{key}.tif')
            data = np.full((4, 4), value)
            if key == 'MDT':
                data += np.arange(4)[::-1]
            if key == 'FLOWDIRS':
                data[2, 1:3] = 1
            _write(self.paths[key], data, grid, crs)
        # 24 rows drain into the central column and then south. No vector network.
        row, col = np.indices((26, 26))
        z = 200. + abs(col - 12) + (24 - row)
        directions = np.zeros_like(row)
        directions[1:25, 1:12] = 1
        directions[1:25, 13:25] = 16
        directions[1:25, 12] = 4
        self.fine = (str(self.root / 'mdt25.tif'), str(self.root / 'd8.tif'))
        transform = (350000, 25, 0, 4650000, 0, -25)
        _write(self.fine[0], z, transform, crs)
        _write(self.fine[1], directions, transform, crs, 255)
        self.point = (350307.25, 4649384.75)  # Deliberately off the centre of (24,12).

    def _native_module(self, iface):
        # Isolate the external plugin's settings, layer catalogue and map tool.
        # Execute its original Qt signal connections, parameter and Q calculations.
        layers = ModuleType('_small_test.layers')
        layers.__dict__.update({key: key for key in self.paths}, I1ID='i1id',
                               getLayerPath=self.paths.__getitem__)
        calc = ModuleType('_small_test.basincalculator')
        calc.BasinCalculator = native_class()
        calc.BasinCalculator.__module__ = calc.__name__
        calc.BasinCalculator.__init__.__globals__.update(vars(layers))
        native = ModuleType('_small_test.rationalmethoddialog')
        for module in (layers, calc, native):
            sys.modules[module.__name__] = module
            self.addCleanup(sys.modules.pop, module.__name__)
        self.zone = 21
        self.warnings = Mock()

        def value(layer, point, field=None):
            if layer == 'zones':
                return self.zone if field == 'name' else 1.
            return {'basins': 1, 'MDT': 101}.get(layer)

        source = NATIVE_SOURCE / 'rationalmethoddialog.py'
        widget, base = uic.loadUiType(str(source.with_suffix('.ui')))
        native.__dict__.update(
            {f'CP0T{t}': t for t in PERIODS}, __file__=str(source), BASE=base, WIDGET=widget,
            os=os, math=math, partial=partial, iface=iface, QgsPointXY=QgsPointXY,
            QgsGeometry=QgsGeometry, QgsRubberBand=QgsRubberBand, QgsVertexMarker=QgsVertexMarker,
            QgsMessageBar=QgsMessageBar, QColor=QColor, QIcon=QIcon, QApplication=QApplication,
            QSizePolicy=QSizePolicy, Qt=Qt, QIntValidator=QIntValidator, QMessageBox=self.warnings,
            GEOMETRY_POLYGON=QgsWkbTypes.PolygonGeometry, QgsWkbTypes=QgsWkbTypes,
            PointMapTool=_CompletingMapTool,
            QSettings=type(self.settings), waitcursor=lambda f: f, riverNames=lambda: [],
            BasinCalculator=calc.BasinCalculator, getValueAtPoint=value, ZONES='zones',
            ZONE_NAME_FIELD='name', ZONE_BETA='beta', BASINS='basins', MDT='MDT',
            FLOW_500='flow500', isOriginalFlowdirs=lambda: True, usesOnlyDefaultLayers=lambda: True)
        tree = ast.parse(source.read_text(encoding='utf-8-sig'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'RationalMethodDialog')
        exec(compile(ast.Module(body=[cls], type_ignores=[]), str(source), 'exec'), vars(native))
        return native

    def _wait_until(self, predicate):
        for _ in range(150):
            QTest.qWait(20)
            if predicate():
                return
        self.fail(self.binding.error.text() or self.binding.basin_message)

    def test_exact_small_catchment_parameters_peak_period_and_capture(self):
        d = self.dialog
        original_paths = dict(self.paths)
        check = self.binding.small.check
        self.assertFalse(check.isChecked())
        check.click()
        d.btnGetPoint.click()
        d.tool.canvasClicked.emit(QgsPointXY(*self.point), Qt.LeftButton)
        d.tool.complete.emit()
        self._wait_until(lambda: self.binding.flow_result is not None)
        self.assertEqual(self.builder.call_args.args[:2], self.point)
        self.assertEqual(d.basinCalc.cellsize, 25)
        self.assertEqual(d.basinCalc.area, 360000)
        self.assertEqual(float(d.txtRainfallCorrection.text()), 1.)
        self.assertEqual(float(d.txtCorrectedRainfall.text()), 70.)
        first = float(d.txtResultFlow.text())
        self.assertGreater(first, 0)
        d.comboReturnPeriod.setCurrentText('100')
        self._wait_until(lambda: d.txtResultReturnPeriod.text() == '100')
        self.builder.assert_called_once()
        self.assertGreater(float(d.txtResultFlow.text()), first)
        self.assertEqual(float(d.txtCorrectedRainfall.text()), 80.)
        self.warnings.warning.assert_not_called()
        self.binding.basin_button.click()
        self.assertEqual(len(self.queries), 1, self.binding.error.text())
        query, = self.queries
        self.assertEqual((query.x, query.y), self.point)
        self.assertEqual((query.dem_path, query.directions_path), self.fine)
        self.assertIs(query.rational_context['small_basin'], True)
        self.assertEqual(SmallTerrain.from_context(query.rational_context), d._hidrocaumax_small_terrain)
        self.assertEqual(query.period, 100)
        self.assertEqual(query.flow, float(d.txtResultFlow.text()))
        task = AnalysisTask(query, lambda *_: None)
        self.assertTrue(task.run(), task.error)
        self.assertEqual(task.result.cell_count, 576)
        self.assertEqual((task.result.outlet_x, task.result.outlet_y), (350312.5, 4649387.5))
        check.click()
        self.assertIsNone(d.basinCalc)
        self.assertFalse(d.txtResultFlow.text())
        self.assertFalse(self.binding.basin_button.isEnabled())
        d.btnCalculateParameters.click()
        self.assertEqual(d.basinCalc.cellsize, 500)
        self.assertFalse(d.btnCalculate.isEnabled())
        self.assertIn('inferior a 10', self.warnings.warning.call_args.args[2])
        self.assertEqual(self.settings.value('/caumax/basinsize'), 10)
        self.assertEqual(self.paths, original_paths)

    def test_existing_free_outlet_reuses_terrain_and_selected_po(self):
        from caumax_consulta.rational_small import SmallTerrain
        terrain = SmallTerrain.from_result(*self.point, self.terrain)
        self.assertTrue(self.binding.small.use_delineation(terrain, period=25, po=17.36))
        self.builder.assert_not_called()
        self.assertEqual(self.dialog.basinCalc.cellsize, 25)
        self.assertEqual(self.dialog.basinCalc.area, self.terrain.analysis.area_m2)
        self.assertEqual(float(self.dialog.txtP0.text()), 17.36)
        self.assertEqual(self.dialog.comboReturnPeriod.currentText(), '25')
        self.binding.basin_button.click()
        query, = self.queries
        self.assertEqual((query.x, query.y), self.point)
        self.assertEqual((query.dem_path, query.directions_path), self.fine)
        self.assertEqual(self.settings.value('/caumax/basinsize'), 10)

    def test_free_origin_retains_station_manual_pd_and_owns_save_and_return(self):
        from qgis.PyQt.QtWidgets import QDialog
        from caumax_consulta.hidromet_rainfall import load_package, selected_pd
        from caumax_consulta.rational_small import SmallTerrain
        source = QDialog(self.window)
        source.setAttribute(Qt.WA_DontShowOnScreen)
        source.analysis = self.terrain.analysis
        source._disposed = source._delineation_cleared = False
        source._resolution_pending = source._surface_pending = False
        source._surface_valid = True
        source._saved_hidromet = dict(choice='gumbel', period=25., manual=None,
            package=load_package(Path(__file__).parent/'fixtures'/'hidromet.hidromet'))
        source._torrentiality_controller = Mock()
        source._torrentiality_controller.rational_input.return_value = None
        source.set_free_flow = Mock()
        source._refresh_snczi_storm_inputs = Mock()
        source.basin_hydrology_widget = Mock()
        source.save_project_button = Mock()
        source._basin_hydrology_busy = Mock(return_value=False)
        source._internal_po_controller = SimpleNamespace(busy=False)
        source._choose_save_project = Mock()
        terrain = SmallTerrain.from_result(*self.point, self.terrain)
        self.assertTrue(self.binding.small.use_delineation(terrain, period=25, po=17.36, source=source))
        self.assertAlmostEqual(self.binding.flow_result['inputs']['txtRainfall'],
                               selected_pd(source._saved_hidromet,25), places=2)
        source.set_free_flow.assert_called()
        self.assertIsNot(source._saved_hidromet,self.dialog._hidrocaumax_hidromet)
        self.layers._form_pd_edited(self.binding,101.)
        self.assertEqual(source._saved_hidromet['manual'],101.)
        source._refresh_snczi_storm_inputs.assert_called()
        source.basin_hydrology_widget._edit_rainfall.assert_not_called()
        self.binding.application_button.click()
        source._choose_save_project.assert_called_once_with(parent=self.dialog)
        self.binding.basin_button.click()
        self.assertTrue(source.isVisible())
        self.assertEqual(self.queries,[])

    def test_free_origin_recalculates_when_the_active_basin_inputs_change(self):
        from qgis.PyQt.QtWidgets import QDialog, QSpinBox
        from caumax_consulta.basin_hydrology import basin_fingerprint

        class Hydrology(QObject):
            changed = pyqtSignal()

        class Source(QDialog):
            torrentiality_changed = pyqtSignal()
            free_climate_changed = pyqtSignal()

        source = Source(self.window)
        source.analysis = self.terrain.analysis
        source._disposed = source._delineation_cleared = False
        source._resolution_pending = source._surface_pending = False
        source._surface_valid = True
        source._saved_hidromet = None
        source.basin_hydrology_widget = Hydrology(source)
        source.basin_hydrology_widget.period_spin = QSpinBox(source)
        source.basin_hydrology_widget.period_spin.setRange(2, 500)
        source.set_free_flow = Mock()
        fingerprint = basin_fingerprint(source.analysis)
        po, i1id = 16.25, 9.5
        rain = {period: 40. + 10 * i for i, period in enumerate(PERIODS)}
        selection = None
        source.rational_p0_input = lambda: (fingerprint, 'miteco500', po)
        source.rational_torrentiality_input = lambda: (fingerprint, 'I1/Id', i1id)
        source.rational_precipitation_input = lambda period: (fingerprint, 'CEDEX', rain.get(period))
        source.rational_precipitation_series = lambda **_: (fingerprint, 'CEDEX', rain)
        source._free_climate = SimpleNamespace(selection=lambda: selection)

        terrain = SmallTerrain.from_result(*self.point, self.terrain)
        self.assertTrue(self.binding.small.use_delineation(terrain, period=25, po=po, source=source),
                        self.binding.error.text())
        initial = self.binding.flow_result['flow']
        self.assertAlmostEqual(float(self.dialog.txtP0.text()), 16.25)
        self.assertAlmostEqual(float(self.dialog.txtI1Id.text()), 9.5)
        source.set_free_flow.reset_mock()
        po, i1id = 7.5, 11.25
        rain[25] = 90.
        source.basin_hydrology_widget.changed.emit()
        source.torrentiality_changed.emit()
        self._wait_until(lambda: self.binding.flow_result is not None
                         and self.binding.flow_result['flow'] > initial)
        self.assertEqual(source.set_free_flow.call_count, 1)
        self.assertEqual(float(self.dialog.txtP0.text()), 7.5)
        self.assertEqual(float(self.dialog.txtI1Id.text()), 11.25)
        self.assertEqual(float(self.dialog.txtRainfall.text()), 90.)

        previous = self.binding.flow_result['flow']
        selection = dict(period=25., factor=1.1, fingerprint=fingerprint,
                         rcp='RCP4.5', horizon='2041-2070', valid_fraction=1.,
                         sources=[self.fine[0]] * 2)
        source.free_climate_changed.emit()
        self._wait_until(lambda: self.binding.flow_result is not None
                         and self.binding.flow_result['flow'] > previous)
        self.assertEqual(self.binding.flow_result['climate_change']['factor'], 1.1)

        po = None
        source.basin_hydrology_widget.changed.emit()
        self._wait_until(lambda: self.binding.p0_blocked is not None)
        self.assertIsNone(self.binding.flow_result)
        self.assertFalse(self.dialog.txtResultFlow.text())
        self.assertFalse(self.dialog.btnCalculate.isEnabled())
        po = 8.25
        source.basin_hydrology_widget.changed.emit()
        self._wait_until(lambda: self.binding.flow_result is not None and self.binding.p0_blocked is None)
        self.assertEqual(float(self.dialog.txtP0.text()), 8.25)

        self.dialog.comboReturnPeriod.setCurrentText('100')
        self._wait_until(lambda: self.binding.flow_result is not None
                         and self.binding.flow_result['period'] == 100)
        self.assertEqual(float(self.dialog.txtP0.text()), 8.25)
        self.assertEqual(float(self.dialog.txtI1Id.text()), 11.25)
        self.assertEqual(float(self.dialog.txtRainfall.text()), rain[100])

    def test_entered_point_keeps_regional_limit(self):
        self.zone = 72
        d = self.dialog
        d.comboReturnPeriod.setCurrentText('100')
        d.txtX.setText(str(self.point[0]))
        d.txtY.setText(str(self.point[1]))
        self.binding.small.check.click()
        self._wait_until(lambda: self.warnings.warning.called)
        self.assertIn('25 años', self.warnings.warning.call_args.args[2])
        self.assertFalse(self.binding.basin_ready)
        self.assertFalse(d.btnCalculate.isEnabled())
        self.assertFalse(d.txtResultFlow.text())

    def test_portable_project_reuses_its_own_grid_without_a_download(self):
        from caumax_consulta import portable_project, project_native_restore
        d = self.dialog
        self.binding.small.check.click()
        d.txtX.setText(str(self.point[0]))
        d.txtY.setText(str(self.point[1]))
        d.btnCalculateParameters.click()
        self._wait_until(lambda: self.binding.flow_result is not None)
        self.binding.basin_button.click()
        query, = self.queries
        task = AnalysisTask(query, lambda *_: None)
        self.assertTrue(task.run(), task.error)
        saved = SimpleNamespace(analysis=task.result, query=query, resolution_state=None,
                                smoothing_state=dict(original_checked=True, smooth_checked=False, degree=3))
        path = self.root / 'Prueba.hidrocuenca'
        portable_project.save_saved_basin(saved, path)
        self.binding.small.check.click()
        for source in self.fine:
            Path(source).rename(source + '.bak')
        with patch.object(portable_project, 'results_directory', return_value=self.root):
            reopened = portable_project.unpack_project(path).saved
        project_native_restore._restore_native_snapshot(d, reopened, 'rational')
        self.assertTrue(self.binding.small.check.isChecked())
        local = d._hidrocaumax_small_terrain
        self.assertNotEqual(local.paths, self.fine)
        self.assertTrue(self.layers.calculate_restored_flow(d), self.binding.error.text())
        self.assertEqual(d.basinCalc.cellsize, 25)
        self.assertEqual(d.basinCalc.area, 360000)
        self.assertEqual(float(d.txtResultFlow.text()), query.flow)
        self.builder.assert_called_once()

    def test_failed_or_superseded_request_cannot_publish_a_previous_result(self):
        from threading import Event
        d = self.dialog
        self.binding.small.check.click()
        d.txtX.setText(str(self.point[0]))
        d.txtY.setText(str(self.point[1]))
        started, release = Event(), Event()

        def held(*args):
            started.set()
            release.wait(3)
            return self.terrain

        self.builder.side_effect = held
        d.btnCalculateParameters.click()
        self._wait_until(started.is_set)
        try:
            d.txtX.setText(str(self.point[0]+25))
        finally:
            release.set()
        self.assertIsNone(self.binding.small.task)
        self.builder.side_effect = ValueError('MDT25 sin cobertura')
        d.btnCalculateParameters.click()
        self._wait_until(lambda: 'sin cobertura' in self.binding.error.text())
        self.assertIsNone(d.basinCalc)
        self.assertFalse(d.btnCalculate.isEnabled())
        self.assertFalse(d.txtResultFlow.text())
        self.assertIsNone(d._hidrocaumax_small_terrain)


class SmallBasinLimitsTest(unittest.TestCase):
    def test_exclude_incomplete_area_invalid_slope_and_short_travel(self):
        from caumax_consulta.rational_small import check_basin
        for args, reason in (
                ((10, 6250, True, 1.), 'borde'),
                ((1, 625, False, None), 'aportaciones'),
                ((80000, 50e6, False, 2.), '50 km'),
                ((10, 6250, False, None), 'desnivel'),
                ((10, 6250, False, float('nan')), 'desnivel'),
                ((10, 6250, False, None, .25), 'tramos')):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, reason):
                check_basin(*args)
        check_basin(400, 250000, False, .251)
