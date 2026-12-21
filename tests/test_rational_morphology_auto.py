"""Transfer committed fine-terrain morphology without replacing native logic."""

import ast
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import math
import os
from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import Mock

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QLabel, QLineEdit
from qgis.core import QgsGeometry

from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.rational_value_styles import rational_style_base
import test_rational_layers_bridge as fixtures


PROPERTY = 'HidroCAUMAX/morphology_display_decimals'


class _UpdateSignal(QObject):
    changed = pyqtSignal()


class RationalMorphologyAutoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.RationalLayersBridgeTests.setUpClass()
        cls.app = fixtures.RationalLayersBridgeTests.app

    def setUp(self):
        self.fixture = fixtures.RationalLayersBridgeTests()
        self.fixture.setUp()
        self.native = native = self.fixture.dialog
        self.bridge = self.fixture.bridge
        self.stages = self.fixture.native_automatic_calculation()
        initial = dict(txtArea='14.040', txtConcentrationTime='3.300', txtI1Id='9.00',
                       txtIntensityFactor='4.45', txtUniformity='1.24', txtRainfall='88.05',
                       txtRainfallCorrection='0.92', txtCorrectedRainfall='81.01',
                       txtP0CorrectorReturnPeriod='1.44')
        for name, value in initial.items():
            widget = QLineEdit(value, native.body)
            widget.setObjectName(name)
            widget.hasBeenEdited = False
            widget.setStyleSheet('color: black;')
            native.body.layout().addWidget(widget)
            setattr(native, name, widget)
        for name, title in (('label_2', 'Área (A) (km²)'),
                            ('label_7', 'Tiempo de concentración (h)'),
                            ('label_14', 'Factor de torrencialidad (I1/Id)'),
                            ('label_19', 'P0 (mm)')):
            label = QLabel(title, native.body)
            label.setObjectName(name)
            label.setStyleSheet('color: #173D52;')
            native.body.layout().addWidget(label)
            setattr(native, name, label)
        native.txtP0.setObjectName('txtP0')
        native.txtP0Corrector.setText('0.70')

        def mark(field):
            field.hasBeenEdited = True
            field.setStyleSheet('color: red;')

        native.setTextBoxAsEdited = mark
        for field in (native.txtArea, native.txtConcentrationTime):
            field.textChanged.connect(lambda *unused, widget=field: mark(widget))
        self.binding = self.fixture.attach()
        self.fixture.complete_parameters(self.binding)
        self.binding.recalculation_timer.setInterval(20)
        self.details = []
        self.detail = self.new_detail()
        self.bridge.register_basin_display(native, self.detail)
        self.flush()

    def tearDown(self):
        for detail in self.details:
            if not sip.isdeleted(detail):
                detail.close()
        self.fixture.tearDown()
        self.fixture.doCleanups()

    def flush(self, milliseconds=0):
        for _ in range(4):
            self.app.processEvents()
        if milliseconds:
            QTest.qWait(milliseconds)
            self.app.processEvents()

    def new_detail(self, *, source_kind='rational'):
        native = self.native
        point = native.basinCalc.pt
        query = NativeQuery(None, 100, point.x(), point.y(),
                            self.fixture.canvas.mapSettings().destinationCrs(),
                            self.fixture.paths['FLOWDIRS'], self.fixture.paths['MDT'], 'Cuenca',
                            source_kind=source_kind, rational_context={'fingerprint': 'native-test'})
        detail = QDialog(native)
        detail.setAttribute(Qt.WA_DontShowOnScreen)
        detail._native_query = detail.query = query
        detail.update_rational_query = Mock()
        detail.set_rational_input_handler = Mock()
        detail._disposed = detail._delineation_cleared = False
        detail._surface_pending = detail._resolution_pending = False
        detail._surface_valid = detail._interpretations_valid = True
        detail._task = None
        detail.analysis = self.analysis(500, 18.5, 4.1)
        detail.rational_morphology_input = lambda: BasinDialog.rational_morphology_input(detail)
        detail.torrentiality_result = None
        detail.rational_torrentiality_input = lambda: detail.torrentiality_result
        detail._torrentiality_signals = _UpdateSignal(detail)
        detail.torrentiality_changed = detail._torrentiality_signals.changed
        detail.p0_result = None
        detail.rational_p0_input = lambda: detail.p0_result
        detail.basin_hydrology_widget = _UpdateSignal(detail)
        detail.show()
        self.details.append(detail)
        return detail

    def analysis(self, resolution, area, tc, *, geometry_tag=0):
        side = 75 + geometry_tag
        geometry = QgsGeometry.fromWkt(
            f'POLYGON ((0 0,{side} 0,{side} {side},0 {side},0 0))')
        return SimpleNamespace(
            geometry_wkb=geometry.asWkb(),
            crs_wkt=self.fixture.canvas.mapSettings().destinationCrs().toWkt(),
            cell_width=resolution, cell_height=resolution,
            values={'area_km2': area, 'tc_h': tc, 'tc_10_85_h': 2.85})

    def activate(self, resolution, area, tc, *, geometry_tag=0, wait=True):
        self.detail.analysis = self.analysis(resolution, area, tc, geometry_tag=geometry_tag)
        self.bridge.set_active_basin_resolution(self.native, str(resolution))
        if wait:
            self.flush(70)

    def native_cycle(self, corrector='0.70'):
        return [('parameters', self.native.txtX.text(), self.native.txtY.text()), ('flow', corrector)]

    def texts(self):
        return self.native.txtArea.text(), self.native.txtConcentrationTime.text()

    def test_initial_native_resolution_preserves_existing_inputs_and_does_not_calculate(self):
        self.activate(500, 18.5, 4.1)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertEqual(self.stages, [])
        self.assertEqual(rational_style_base(self.native.label_2.styleSheet()), 'color: #173D52;')
        self.assertIsNone(self.native.txtArea.property(PROPERTY))

    def test_committed_grid_reads_p0_even_when_last_change_was_during_transition(self):
        self.detail.p0_result = ('old', 'internal', None)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.detail._resolution_pending = True
        self.detail.p0_result = None
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertEqual(self.stages, [])
        self.detail._resolution_pending = False
        self.detail.p0_result = ('new', 'internal', 26.28)
        self.activate(25, 48.74, 4.76)
        self.assertEqual(self.native.txtP0.text(), '26.28')
        self.assertFalse(self.binding.error.isVisible())
        self.assertEqual(self.stages, self.native_cycle())

    def test_explicit_parameter_click_on_refined_basin_does_not_repeat_itself(self):
        self.detail.p0_result = ('new', 'adr100', 24.15)
        self.activate(25, 16., 3.9)
        self.stages.clear()
        self.native.btnCalculateParameters.click()
        self.flush(100)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertEqual(self.native.txtP0.text(), '24.15')

    def test_later_grid_replaces_pending_request_and_manual_mode_never_clicks(self):
        from caumax_consulta.rational_manual_dialog import MANUAL_PROPERTY

        self.activate(25, 16., 3.9, wait=False)
        self.flush()
        self.detail._resolution_pending = True
        self.flush(70)
        self.assertEqual(self.stages, [])
        self.detail._resolution_pending = False
        self.activate(5, 17., 4.2)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertEqual(self.texts(), ('17.0', '4.2'))
        self.native.setProperty(MANUAL_PROPERTY, True)
        self.detail.p0_result = ('new', 'internal', 23.)
        self.activate(25, 16., 3.9)
        self.native.setProperty(MANUAL_PROPERTY, False)
        self.assertEqual(self.stages, self.native_cycle())

    def test_combined_changes_wait_for_latest_p0_then_restore_inputs_after_native_reset(self):
        native = self.native
        observed = []

        def reset_inputs():
            for name, value in (('txtArea', '14.040'), ('txtConcentrationTime', '3.300'),
                                ('txtI1Id', '9.00'), ('txtP0', '12.00')):
                field = getattr(native, name)
                field.setText(value)
                field.hasBeenEdited = False

        native.btnCalculateParameters.clicked.connect(reset_inputs)
        native.btnCalculate.clicked.connect(
            lambda: observed.append((*self.texts(), native.txtI1Id.text(), native.txtP0.text())))
        self.detail.p0_result = ('new', 'internal', None)
        self.detail.torrentiality_result = ('new', 'i1id.tif', 11.1)
        self.activate(25, 48.74213, 4.76123)
        self.assertEqual(self.stages, [])
        self.assertFalse(native.btnCalculate.isEnabled())
        self.detail.p0_result = ('new', 'internal', 26.278)
        for _ in range(3):
            self.detail.basin_hydrology_widget.changed.emit()
            self.bridge.set_active_basin_resolution(native, '25')
        self.flush(70)
        self.assertEqual(observed, [('48.74213', '4.76123', '11.1', '26.28')])
        self.detail.basin_hydrology_widget.changed.emit()
        self.bridge.scan()
        self.flush(70)
        self.assertEqual(self.stages, self.native_cycle())

    def test_p0_source_change_with_equal_mean_and_return_to_native_are_not_lost(self):
        for step, source in enumerate(('miteco500', 'adr100', 'none', 'adr100'), 1):
            self.detail.p0_result = ('same', source, None if source == 'none' else 12.)
            self.detail.basin_hydrology_widget.changed.emit()
            self.flush(70)
            self.assertEqual(self.stages, self.native_cycle() * step)
        self.detail.p0_result = ('same', 'internal', None)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.detail.p0_result = ('same', 'none', None)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.stages, self.native_cycle() * 5)

    def test_fine_terrain_transfers_full_precision_both_fields_and_runs_both_stages_once(self):
        area, tc = 15.931234567890123, 3.704567890123456
        calculator = self.native.basinCalc
        others = (self.native.comboReturnPeriod.currentText(), self.native.txtP0.text(),
                  self.native.txtP0Corrector.text(), self.native.txtRainfall.text())
        self.activate(25, area, tc)
        self.assertEqual(float(self.native.txtArea.text()), area)
        self.assertEqual(float(self.native.txtConcentrationTime.text()), tc)
        for name, label, shown in (('txtArea', 'label_2', '15,93'),
                                   ('txtConcentrationTime', 'label_7', '3,70')):
            field = getattr(self.native, name)
            editor = field.findChild(QLineEdit, 'hidrocaumax_decimal_' + name)
            self.assertEqual(editor.text(), shown)
            self.assertEqual(editor.palette().color(QPalette.Text).name(), '#000000')
            self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
            self.assertEqual(getattr(self.native, label).palette().color(QPalette.WindowText).name(), '#000000')
            self.assertTrue(field.hasBeenEdited)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertIsNot(self.native.basinCalc, calculator)
        self.assertEqual((self.native.comboReturnPeriod.currentText(), self.native.txtP0.text(),
                          self.native.txtP0Corrector.text(), self.native.txtRainfall.text()), others)
        self.bridge.scan()
        self.bridge.set_active_basin_resolution(self.native, '25')
        self.flush(70)
        self.assertEqual(self.stages, self.native_cycle())

    def test_repeated_preview_preserves_manual_tc_10_85_until_actual_terrain_changes(self):
        self.activate(25, 15.93, 3.70)
        apply = self.detail.set_rational_input_handler.call_args.args[0]
        apply('tc_10_85_h', 2.85)
        self.flush(70)
        self.assertEqual(self.native.txtConcentrationTime.text(), '2.850')
        for _ in range(4):
            self.bridge.set_active_basin_resolution(self.native, '25')
        self.flush(70)
        self.assertEqual(self.native.txtConcentrationTime.text(), '2.850')
        self.assertEqual(self.stages, self.native_cycle() + [('flow', '0.70')])
        self.activate(5, 16.012345, 3.912345, geometry_tag=1)
        self.assertEqual(float(self.native.txtConcentrationTime.text()), 3.912345)
        self.assertEqual(self.stages, self.native_cycle() + [('flow', '0.70')] + self.native_cycle())

    def test_every_grid_change_including_500_uses_both_current_metrics(self):
        self.activate(25, 15.9312, 3.7045)
        self.activate(5, 16.0444, 3.8123)
        self.activate(500, 40., 9.)
        self.assertEqual(self.texts(), ('40.0', '9.0'))
        self.assertEqual(self.stages, self.native_cycle() * 3)
        self.assertTrue(self.native.txtArea.hasBeenEdited)
        self.assertTrue(self.native.txtConcentrationTime.hasBeenEdited)
        self.assertEqual(self.native.txtArea.property(PROPERTY), 2)
        self.assertEqual(self.native.txtConcentrationTime.property(PROPERTY), 2)
        self.activate(500, 40., 9.)
        self.assertEqual(self.texts(), ('40.0', '9.0'))
        self.assertEqual(self.stages, self.native_cycle() * 3)

    def test_explicit_central_tc_lasts_until_next_resolution(self):
        self.activate(25, 15.93, 3.70)
        apply = self.detail.set_rational_input_handler.call_args.args[0]
        apply('tc_10_85_h', 2.85)
        self.flush(70)
        self.assertEqual(self.native.txtConcentrationTime.text(), '2.850')
        self.activate(500, 14., 3.)
        self.assertEqual(self.texts(), ('14.0', '3.0'))
        self.assertTrue(self.native.txtConcentrationTime.hasBeenEdited)
        self.assertEqual(self.native.txtConcentrationTime.palette().color(QPalette.Text).name(), '#000000')

    def test_invalid_pending_stale_or_snzi_analysis_cannot_replace_the_pair(self):
        for area, tc in ((float('nan'), 3.), (15., None), (51., 3.), (0., 3.), (15., -1.)):
            with self.subTest(area=area, tc=tc):
                self.activate(25, area, tc)
                self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.detail._resolution_pending = True
        self.activate(25, 15.93, 3.70)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.detail._resolution_pending = False
        self.detail._native_query = replace(self.detail.query,
                                             rational_context={'fingerprint': 'other-basin'})
        self.activate(25, 15.93, 3.70)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.detail._native_query = self.detail.query
        self.detail.query = replace(self.detail.query, source_kind='caumax_raster')
        self.activate(25, 15.93, 3.70)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertEqual(self.stages, [])

    def test_queued_update_uses_latest_analysis_and_replacement_owner(self):
        self.activate(25, 15.93, 3.70, wait=False)
        replacement = self.new_detail()
        replacement.analysis = self.analysis(5, 16.4321, 3.8765, geometry_tag=3)
        self.bridge.register_basin_display(self.native, replacement)
        self.detail.close()  # Closing the replaced owner must not unlink the new one.
        self.detail = replacement
        self.flush(70)
        self.assertEqual(tuple(map(float, self.texts())), (16.4321, 3.8765))
        self.assertEqual(self.stages, self.native_cycle())

    def test_out_of_range_fine_basin_removes_old_flow_until_valid_terrain_is_restored(self):
        self.activate(25, 15.93, 3.70)
        previous = self.texts()
        self.assertTrue(self.native.txtResultFlow.text())
        self.activate(5, 51.25, 4.20)
        self.assertEqual(self.texts(), previous)
        self.assertEqual(self.native.txtResultFlow.text(), '')
        self.assertEqual(self.native.txtResultReturnPeriod.text(), '')
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.assertTrue(self.binding.error.isVisible())
        self.assertIn('50 km²', self.binding.error.text())
        self.native.txtP0Corrector.setText('0.80')
        self.flush(70)
        self.assertEqual(self.stages, self.native_cycle())
        self.activate(500, 14., 3.)
        self.assertEqual(self.texts(), ('14.0', '3.0'))
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertFalse(self.binding.error.isVisible())
        self.assertEqual(self.stages, self.native_cycle() + self.native_cycle('0.80'))

    def test_invalid_committed_tc_blocks_previous_flow_until_valid_terrain_recovers(self):
        self.activate(25, 15.93, 3.70)
        previous = self.texts()
        for resolution, tc in ((5, None), (2, .25), (25, float('nan')), (500, None)):
            with self.subTest(resolution=resolution, tc=tc):
                self.activate(resolution, 16., tc)
                self.assertEqual(self.texts(), previous)
                self.assertEqual(self.native.txtResultFlow.text(), '')
                self.assertEqual(self.native.txtResultReturnPeriod.text(), '')
                self.assertIsNone(self.binding.flow_result)
                self.assertFalse(self.native.btnCalculate.isEnabled())
                self.assertIn('Tc(L)', self.binding.error.text())
                self.assertTrue(self.binding.error.isVisible())
                self.native.txtP0Corrector.setText('0.80')
                self.flush(70)
                self.assertEqual(self.stages, self.native_cycle())
        # A different blocking cause must retain the original enabled state.
        self.activate(5, 51., 4.)
        self.assertIn('50 km²', self.binding.error.text())
        self.activate(500, 40., 4.123456789)
        self.assertEqual(self.texts(), ('40.0', '4.123456789'))
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertFalse(self.binding.error.isVisible())
        self.assertEqual(self.stages, self.native_cycle() + self.native_cycle('0.80'))

    def test_initial_invalid_coarse_tc_blocks_without_replacing_native_inputs(self):
        self.activate(500, 18.5, None)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.native.txtResultFlow.text(), '')
        self.activate(500, 18.5, 4.1)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertEqual(len(self.stages), 1)

    def test_raster_course_endpoints_drive_transfers_and_invalid_paths_block(self):
        import numpy as np
        from test_terrain import TerrainTests
        terrain_case = TerrainTests()
        terrain_case.setUp()
        self.addCleanup(terrain_case.tearDown)
        x, y = float(self.native.txtX.text()), float(self.native.txtY.text())

        def terrain(resolution, length, drop, *, missing=False):
            cells = round(length / resolution)
            directions = np.zeros((3, cells + 3), dtype=np.uint8)
            directions[1, 1:cells + 1] = 1
            elevations = np.full((3, cells + 3), 150., dtype=np.float32)
            elevations[1, 1:cells + 2] = np.linspace(150. + drop, 150., cells + 1)
            # Neither global basin extremes nor unrelated high ground define J.
            elevations[0, :] = 9999.
            directions[0, cells] = 4  # Short high tributary, within the basin.
            directions[2, cells + 1] = 64
            elevations[2, cells + 1] = 100.  # Lower than the actual outlet.
            if missing:
                elevations[1, cells // 2 + 1] = -9999.
            transform = (x - (cells + 1.5) * resolution, resolution, 0.,
                         y + 1.5 * resolution, 0., -resolution)
            return terrain_case.analyze(directions, elevations, row=1, col=cells + 1,
                                        transform=transform)

        def activate(analysis):
            self.detail.analysis = analysis
            self.bridge.set_active_basin_resolution(self.native, f'{analysis.cell_width:g}')
            self.flush(70)

        coarse = terrain(500, 5000, 100)
        activate(coarse)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        for resolution, length, drop in ((25, 4000, 80), (5, 4500, 90)):
            analysis = terrain(resolution, length, drop)
            expected = .3 * (length / 1000) ** .76 * (drop / length) ** -.19
            self.assertAlmostEqual(analysis.values['tc_path_slope'], drop / length)
            self.assertAlmostEqual(analysis.values['tc_h'], expected)
            self.assertEqual(analysis.values['zmax_m'], 9999.)
            self.assertEqual(analysis.values['zmin_m'], 100.)
            activate(analysis)
            self.assertEqual(float(self.native.txtConcentrationTime.text()), analysis.values['tc_h'])
        previous = self.texts()
        for analysis in (terrain(2, 20, 10), terrain(25, 4000, 0),
                         terrain(25, 4000, 80, missing=True), terrain(500, 5000, 0)):
            self.assertIsNone(analysis.values['tc_h'])
            activate(analysis)
            self.assertEqual(self.texts(), previous)
            self.assertEqual(self.native.txtResultFlow.text(), '')
            self.assertFalse(self.native.btnCalculate.isEnabled())
        activate(coarse)
        self.assertEqual(float(self.native.txtConcentrationTime.text()), coarse.values['tc_h'])
        self.assertEqual(float(self.native.txtArea.text()), coarse.values['area_km2'])
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.stages, self.native_cycle() * 3)

    def test_original_caumax_callbacks_update_dependent_inputs_before_one_flow_calculation(self):
        source = os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', '')
        path = Path(source) / 'rationalmethoddialog.py'
        if not source or not path.is_file():
            self.skipTest('Set HIDROCAUMAX_CAUMAX_SOURCE to exercise original native slots')
        module = ast.parse(path.read_text(encoding='utf-8-sig'))
        owner = next(node for node in module.body
                     if isinstance(node, ast.ClassDef) and node.name == 'RationalMethodDialog')
        names = {'areaChanged', 'concentrationTimeChanged', 'calculateIntensityFactor'}
        callbacks = [node for node in owner.body
                     if isinstance(node, ast.FunctionDef) and node.name in names]
        self.assertEqual({node.name for node in callbacks}, names)
        namespace = {'math': math}
        exec(compile(ast.Module(body=callbacks, type_ignores=[]), str(path), 'exec'), namespace)
        native = self.native
        for name in names:
            setattr(native, name, MethodType(namespace[name], native))
        native.returnPeriod = lambda: 100
        native.allReturns = [2, 5, 10, 25, 100, 500]
        native.txtArea.textChanged.connect(native.areaChanged)
        native.txtConcentrationTime.textChanged.connect(native.concentrationTimeChanged)
        fields = ('txtRainfallCorrection', 'txtCorrectedRainfall', 'txtIntensityFactor', 'txtUniformity')
        before = {name: getattr(native, name).text() for name in fields}
        observed = []
        native.btnCalculate.clicked.connect(
            lambda: observed.append({name: getattr(native, name).text() for name in fields}))
        with redirect_stdout(StringIO()):
            self.activate(25, 1.23456789012345, .612345678901234)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertEqual(len(observed), 1)
        for name in fields:
            with self.subTest(field=name):
                self.assertNotEqual(observed[0][name], before[name])
                self.assertTrue(math.isfinite(float(observed[0][name])))
                self.assertEqual(observed[0][name], getattr(native, name).text())
        self.assertEqual(float(native.txtArea.text()), 1.23456789012345)
        self.assertEqual(float(native.txtConcentrationTime.text()), .612345678901234)

    def test_close_preserves_transfer_markers_but_unload_restores_owned_presentation(self):
        self.activate(25, 15.931234, 3.704567)
        retained = self.texts()
        self.detail.close()
        self.flush()
        self.assertEqual(self.texts(), retained)
        self.assertEqual(self.native.label_2.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertEqual(self.native.txtArea.property(PROPERTY), 2)
        self.bridge.stop()
        self.flush()
        self.assertEqual(self.texts(), retained)
        self.assertEqual(self.native.label_2.styleSheet(), 'color: #173D52;')
        self.assertEqual(self.native.label_7.styleSheet(), 'color: #173D52;')
        self.assertIsNone(self.native.txtArea.property(PROPERTY))
        self.assertIsNone(self.native.findChild(QLineEdit, 'hidrocaumax_decimal_txtArea'))

    def test_same_metrics_on_new_grid_recalculate_once_and_ignore_closed_owner(self):
        self.activate(25, 14.04, 3.3)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertEqual(self.stages, self.native_cycle())
        self.activate(5, 16.43, 3.87, wait=False)
        self.detail.close()
        self.flush(70)
        self.assertEqual(self.texts(), ('14.040', '3.300'))
        self.assertEqual(self.stages, self.native_cycle())

    def test_torrentiality_applies_i1id_and_batches_with_morphology_without_writing_uniformity(self):
        uniformity = self.native.txtUniformity.text()
        self.activate(25, 15.93, 3.70, wait=False)
        mean = 8.123456789012345
        self.detail.torrentiality_result = ('fine-basin', 'i1id.tif', mean)
        self.detail.torrentiality_changed.emit()
        self.flush(70)
        self.assertEqual(float(self.native.txtI1Id.text()), mean)
        self.assertEqual(self.native.txtUniformity.text(), uniformity)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertEqual(self.native.label_14.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertFalse(self.native.label_14.font().bold())
        editor = self.native.txtI1Id.findChild(QLineEdit, 'hidrocaumax_decimal_txtI1Id')
        self.assertEqual(editor.text(), '8,12')
        self.assertFalse(editor.font().bold())
        self.detail.torrentiality_changed.emit()
        self.flush(70)
        self.assertEqual(self.stages, self.native_cycle())

    def test_native_i1id_callback_returns_intensity_to_derived_and_restores_owned_manual_mode(self):
        source = os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', '')
        path = Path(source) / 'rationalmethoddialog.py'
        if not source or not path.is_file():
            self.skipTest('Set HIDROCAUMAX_CAUMAX_SOURCE to exercise original native slots')
        module = ast.parse(path.read_text(encoding='utf-8-sig'))
        owner = next(node for node in module.body
                     if isinstance(node, ast.ClassDef) and node.name == 'RationalMethodDialog')
        names = {'i1idChanged', 'concentrationTimeChanged', 'calculateIntensityFactor', 'intensityChanged'}
        callbacks = [node for node in owner.body
                     if isinstance(node, ast.FunctionDef) and node.name in names]
        namespace = {'math': math}
        exec(compile(ast.Module(body=callbacks, type_ignores=[]), str(path), 'exec'), namespace)
        native = self.native
        for name in names:
            setattr(native, name, MethodType(namespace[name], native))
        native.txtI1Id.textChanged.connect(native.i1idChanged)
        native.txtIntensityFactor.textChanged.connect(native.intensityChanged)
        native.txtConcentrationTime.textChanged.connect(native.concentrationTimeChanged)
        native.txtI1Id.setEnabled(False)
        native.txtIntensityFactor.setText('7.50')
        native.txtIntensityFactor.hasBeenEdited = True
        native.txtIntensityFactor.setStyleSheet('color: red;')
        self.binding.recalculation_timer.stop()
        self.detail.torrentiality_result = ('base-basin', 'i1id.tif', 8.123456)
        self.detail.torrentiality_changed.emit()
        self.flush(70)
        self.assertTrue(native.txtI1Id.isEnabled())
        self.assertFalse(native.txtIntensityFactor.hasBeenEdited)
        self.assertFalse(native.txtIntensityFactor.isEnabled())
        first_factor = native.txtIntensityFactor.text()
        self.assertNotEqual(first_factor, '7.50')
        self.activate(25, 15.93, 3.70)
        self.assertNotEqual(native.txtIntensityFactor.text(), first_factor)
        self.assertEqual(self.stages, [('flow', '0.70')] + self.native_cycle())
        self.detail.torrentiality_result = ('fine-basin', 'missing-i1id.tif', None)
        self.detail.torrentiality_changed.emit()
        self.flush(70)
        self.assertEqual(native.txtI1Id.text(), '9.00')
        self.assertFalse(native.txtI1Id.isEnabled())
        self.assertEqual(native.txtIntensityFactor.text(), '7.50')
        self.assertTrue(native.txtIntensityFactor.hasBeenEdited)
        self.assertTrue(native.txtIntensityFactor.isEnabled())
        self.assertEqual(self.stages, [('flow', '0.70')] + self.native_cycle() + [('flow', '0.70')])

    def test_p0_caption_and_edited_value_stay_black_also_at_500(self):
        font = self.native.label_19.font()
        font.setBold(True)
        self.native.label_19.setFont(font)
        self.detail.p0_result = ('native-basin', 'p0.tif', 24.194)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertEqual(self.native.txtP0.text(), '24.19')
        self.assertEqual(self.native.label_19.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertEqual(self.native.txtP0.palette().color(QPalette.Text).name(), '#000000')
        self.assertTrue(self.native.txtP0.hasBeenEdited)
        self.assertFalse(self.native.label_19.font().bold())
        self.assertFalse(self.native.txtP0.font().bold())
        self.assertEqual(self.stages, self.native_cycle())
        self.detail.p0_result = ('native-basin', 'p0-edited.tif', 12.)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertEqual(float(self.native.txtP0.text()), 12.)
        self.assertFalse(self.native.txtP0.hasBeenEdited)
        self.assertNotIn('color: red;', self.native.label_19.styleSheet())
        self.assertEqual(self.stages, self.native_cycle() * 2)

    def test_equal_native_values_do_not_acquire_automatic_red_markers(self):
        self.activate(25, 14.04, 3.3)
        self.detail.torrentiality_result = ('fine-basin', 'i1id.tif', 9.)
        self.detail.torrentiality_changed.emit()
        self.flush(70)
        for name, label in (('txtArea', 'label_2'), ('txtConcentrationTime', 'label_7'),
                            ('txtI1Id', 'label_14')):
            self.assertFalse(getattr(self.native, name).hasBeenEdited)
            self.assertNotIn('color: red;', getattr(self.native, label).styleSheet())
        self.assertEqual(self.stages, self.native_cycle())
        self.activate(5, 15.93, 3.70)
        self.activate(25, 14.04, 3.3)
        self.assertFalse(self.native.txtArea.hasBeenEdited)
        self.assertFalse(self.native.txtConcentrationTime.hasBeenEdited)
        self.assertNotIn('color: red;', self.native.label_2.styleSheet())
        self.assertNotIn('color: red;', self.native.label_7.styleSheet())

    def test_manual_return_to_original_unmarks_all_four_labels_and_values(self):
        self.activate(25, 15.93, 3.70, wait=False)
        self.detail.torrentiality_result = ('fine-basin', 'i1id.tif', 8.12)
        self.detail.p0_result = ('fine-basin', 'p0.tif', 24.19)
        self.detail.torrentiality_changed.emit()
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        for name, label, value in (('txtArea', 'label_2', '14.04'),
                                   ('txtConcentrationTime', 'label_7', '3.3'),
                                   ('txtI1Id', 'label_14', '9.00'),
                                   ('txtP0', 'label_19', '12')):
            field = getattr(self.native, name)
            field.setText(value)
            self.assertFalse(field.hasBeenEdited)
            self.assertNotIn('color: red;', field.styleSheet())
            self.assertNotIn('color: red;', getattr(self.native, label).styleSheet())
            self.assertEqual(field.font().bold(), name == 'txtArea')
            self.assertFalse(getattr(self.native, label).font().bold())
        self.activate(500, 14.04, 3.3)
        self.assertEqual(tuple(map(float, self.texts())), (14.04, 3.3))
        self.assertNotIn('color: red;', self.native.label_2.styleSheet())
        self.assertNotIn('color: red;', self.native.label_7.styleSheet())
        self.bridge.stop()
        self.assertFalse(self.native.txtArea.font().bold())
        self.assertFalse(self.native.txtArea.hasBeenEdited)
        self.assertEqual(float(self.native.txtArea.text()), 14.04)

    def test_manual_tc_10_85_before_any_refinement_marks_and_tracks_original_reference(self):
        apply = self.detail.set_rational_input_handler.call_args.args[0]
        apply('tc_10_85_h', 2.85)
        self.flush(70)
        self.assertEqual(self.native.txtConcentrationTime.text(), '2.850')
        self.assertEqual(self.native.label_7.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertFalse(self.native.label_7.font().bold())
        self.assertFalse(self.native.txtConcentrationTime.font().bold())
        self.activate(500, 18.5, 4.1)
        self.assertEqual(self.native.txtConcentrationTime.text(), '2.850')
        self.assertEqual(self.native.label_7.palette().color(QPalette.WindowText).name(), '#000000')
        self.native.txtConcentrationTime.setText('3.300')
        self.assertFalse(self.native.txtConcentrationTime.hasBeenEdited)
        self.assertNotIn('color: red;', self.native.label_7.styleSheet())
        self.assertNotIn('color: red;', self.native.txtConcentrationTime.styleSheet())

    def test_existing_manual_inputs_are_compared_with_the_frozen_native_reference(self):
        query = replace(self.detail.query, rational_context={
            'fingerprint': 'native-test',
            'native': {'area_m2': 14.04e6, 'tc_h': 3.3, 'i1id': 9., 'p0_mm': 12.}})
        self.detail._native_query = self.detail.query = query
        self.binding.basin_display_query = query
        for name, value in (('txtArea', '15.93'), ('txtConcentrationTime', '3.70'),
                            ('txtI1Id', '8.12'), ('txtP0', '24.19')):
            field = getattr(self.native, name)
            field.setText(value)
            self.native.setTextBoxAsEdited(field)
        self.binding.recalculation_timer.stop()
        self.activate(25, 15.93, 3.70, wait=False)
        self.detail.torrentiality_result = ('fine-basin', 'i1id.tif', 8.12)
        self.detail.p0_result = ('fine-basin', 'p0.tif', 24.19)
        self.detail.torrentiality_changed.emit()
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        for name, label in (('txtArea', 'label_2'), ('txtConcentrationTime', 'label_7'),
                            ('txtI1Id', 'label_14'), ('txtP0', 'label_19')):
            self.assertTrue(getattr(self.native, name).hasBeenEdited)
            self.assertEqual(getattr(self.native, label).palette().color(QPalette.WindowText).name(), '#000000')
            self.assertFalse(getattr(self.native, label).font().bold())

    def test_automatic_p0_result_keeps_corrected_p0_black_on_native_result_signal(self):
        field = self.native.txtCorrectedP0 = QLineEdit('12.10', self.native.body)
        field.setObjectName('txtCorrectedP0')
        self.native.body.layout().addWidget(field)
        label = self.native.label_21 = QLabel('P0 corregido (mm)', self.native.body)
        label.setObjectName('label_21')
        self.native.body.layout().addWidget(label)
        self.binding.value_presentation.refresh_widgets()
        self.assertEqual(self.binding.value_presentation.corrected_p0_reference, 12.10)
        self.assertNotIn('color: red;', label.styleSheet())
        # The native calculation publishes its derived result after the P0
        # transfer. The presenter reacts to that signal, without calculating Q.
        self.native.btnCalculate.clicked.connect(lambda: field.setText('24.38'))
        self.detail.p0_result = ('native-basin', 'p0.tif', 24.19)
        self.detail.basin_hydrology_widget.changed.emit()
        self.flush(70)
        self.assertEqual(self.stages, self.native_cycle())
        self.assertEqual(field.text(), '24.38')
        self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
        self.assertEqual(label.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertFalse(field.font().bold())
        self.assertFalse(label.font().bold())
        field.setText('12.10')
        self.assertNotIn('color: red;', field.styleSheet())
        self.assertNotIn('color: red;', label.styleSheet())


if __name__ == '__main__':
    unittest.main()
