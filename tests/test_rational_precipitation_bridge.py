"""Active-basin precipitation reaches native Q without changing its reference."""

import ast
from contextlib import contextmanager, redirect_stdout
from dataclasses import replace
from io import StringIO
import math
import os
from pathlib import Path
from types import MethodType, SimpleNamespace
import unittest

from qgis.PyQt.QtGui import QPalette, QTextDocument
from qgis.PyQt.QtWidgets import QLabel, QLineEdit

from caumax_consulta.rational_frequency import PERIODS, capture_frequency, frequency_from_query
import test_rational_morphology_auto as morphology_fixtures
import test_rational_frequency as frequency_fixtures


class RationalPrecipitationBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        morphology_fixtures.RationalMorphologyAutoTests.setUpClass()

    def setUp(self):
        self.fixture = morphology_fixtures.RationalMorphologyAutoTests()
        self.fixture.setUp()
        self.native, self.bridge = self.fixture.native, self.fixture.bridge
        self.binding, self.detail = self.fixture.binding, self.fixture.detail
        self.original = dict(zip(PERIODS, (40., 50., 60., 70., 88.05, 110.)))
        self.native.basinCalc.rain = self.original
        self.native.btnCalculateParameters.clicked.connect(
            lambda: setattr(self.native.basinCalc, 'rain', self.original))
        self.values = dict(self.original)
        self.source = 'rain-v1'
        self.fingerprint = 'basin-500'
        self.ready = True
        self.requested = []
        self.query_period = 100
        query = replace(self.detail.query, rational_context={
            'fingerprint': 'native-test', 'native': {'rainfall_mm': {
                str(p): value for p, value in self.original.items()}}})
        self.detail._native_query = self.detail.query = query
        self.detail.rational_precipitation_input = self.read_period
        self.detail.rational_precipitation_series = lambda: (
            (self.fingerprint, self.source, dict(self.values)) if self.ready else None)
        label = self.native.labelRainfall = QLabel('Precipitación (mm)', self.native.body)
        label.setObjectName('labelRainfall')
        self.native.body.layout().addWidget(label)
        self.binding.value_presentation.refresh_widgets()
        self.bridge.register_basin_display(self.native, self.detail)
        self.fixture.flush(70)
        self.assertEqual(self.fixture.stages, [])

    def tearDown(self):
        self.fixture.tearDown()

    def read_period(self, period):
        self.requested.append(period)
        return (self.fingerprint, self.source, self.values.get(period)) if self.ready else None

    def update(self):
        self.detail.basin_hydrology_widget.changed.emit()
        self.fixture.flush(70)

    def change_native_period_quietly(self, text, *, ordinary=False):
        combo = self.native.comboReturnPeriod
        old = combo.blockSignals(True)
        if combo.findText(text) < 0:
            combo.addItem(text)
        combo.setCurrentText(text)
        combo.blockSignals(old)
        checkbox = self.native.chkOrdinaryMaxFlood
        old = checkbox.blockSignals(True)
        checkbox.setChecked(ordinary)
        checkbox.blockSignals(old)
        self.binding.value_presentation._period_changed()

    def test_equal_original_is_black_with_pale_cell_and_plain_black_cedex_annotation(self):
        field = self.native.txtRainfall
        editor = field.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall')
        for widget in (field, editor):
            self.assertEqual(widget.palette().color(QPalette.Text).name(), '#000000')
            self.assertEqual(widget.palette().color(QPalette.Base).name(), '#eaf4ff')
            self.assertFalse(widget.font().bold())
        label = self.native.labelRainfall
        text = QTextDocument()
        text.setHtml(label.text())
        self.assertIn('Precipitación: Pd-T (mm) [CEDEX]', text.toPlainText())
        annotation = text.find('[CEDEX]').charFormat()
        self.assertFalse(annotation.fontItalic())
        self.assertEqual(annotation.foreground().color().name(), '#000000')
        self.assertFalse(label.font().bold())
        self.assertFalse(field.hasBeenEdited)
        self.assertIs(self.native.basinCalc.rain, self.original)

    def test_source_edit_and_new_terrain_use_precise_native_period_mean_and_one_flow(self):
        source = Path(os.environ.get('HIDROCAUMAX_CAUMAX_SOURCE', '')) / 'rationalmethoddialog.py'
        if not source.is_file():
            self.skipTest('Original CAUMAX source is needed for rainfallChanged')
        node = next(n for n in ast.parse(source.read_text(encoding='utf-8-sig')).body
                    if isinstance(n, ast.ClassDef) and n.name == 'RationalMethodDialog')
        slot = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == 'rainfallChanged')
        namespace = {}
        exec(compile(ast.Module(body=[slot], type_ignores=[]), str(source), 'exec'), namespace)
        self.native.rainfallChanged = MethodType(namespace['rainfallChanged'], self.native)
        self.native.txtRainfall.textChanged.connect(self.native.rainfallChanged)
        self.values[100] = 105.39123456789012
        self.source = 'edited-raster'
        with redirect_stdout(StringIO()):
            self.update()
        self.assertEqual(float(self.native.txtRainfall.text()), self.values[100])
        self.assertEqual(self.native.txtCorrectedRainfall.text(), '96.96')
        self.assertEqual(self.fixture.stages, [('flow', '0.70')])
        field = self.native.txtRainfall
        self.assertEqual(field.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall').text(), '105,39')
        self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
        self.assertEqual(field.palette().color(QPalette.Base).name(), '#eaf4ff')
        self.fingerprint, self.values[100] = 'basin-25', 112.4
        with redirect_stdout(StringIO()):
            self.fixture.activate(25, 15.93, 3.70)
        self.assertEqual(float(field.text()), 112.4)
        self.assertEqual(self.fixture.stages, [('flow', '0.70')] + self.fixture.native_cycle())
        self.update()
        self.assertEqual(self.fixture.stages, [('flow', '0.70')] + self.fixture.native_cycle())
        self.assertIs(self.native.basinCalc.rain, self.original)

    def test_querying_other_period_does_not_transfer_its_rainfall_or_recalculate_q(self):
        self.query_period = 200
        self.requested.clear()
        self.update()
        self.assertTrue(self.requested)
        self.assertEqual(set(self.requested), {100.})
        self.assertEqual(float(self.native.txtRainfall.text()), 88.05)
        self.assertEqual(self.native.comboReturnPeriod.currentText(), '100')
        self.assertEqual(self.fixture.stages, [])

    def test_interpolated_and_ordinary_flows_use_all_quantiles_only_inside_context(self):
        self.values = {period: value + 20 for period, value in self.original.items()}
        self.source = 'active-basin'
        for text, ordinary in (('12.5', False), ('100', True)):
            with self.subTest(period=text, ordinary=ordinary):
                self.change_native_period_quietly(text, ordinary=ordinary)
                self.native.txtRainfall.clear()
                self.native.txtRainfall.setEnabled(False)
                self.binding.recalculation_timer.stop()
                context = self.native._hidrocaumax_precipitation_context()
                self.assertIs(self.native.basinCalc.rain, self.original)
                with context:
                    self.assertEqual(self.native.basinCalc.rain, self.values)
                    self.assertIsNot(self.native.basinCalc.rain, self.original)
                    self.assertEqual(self.original[100], 88.05)
                self.assertIs(self.native.basinCalc.rain, self.original)
                self.assertEqual(self.native.txtRainfall.text(), '')
                self.assertFalse(self.native.txtRainfall.isEnabled())

    def test_mco_native_fit_excludes_user_pd_but_direct_events_keep_it(self):
        self.change_native_period_quietly('100', ordinary=True)
        self.binding.recalculation_timer.stop()
        self.bridge._external_series(self.binding).update({2: 39., 5: 56., 10: 71.})
        self.binding.precipitation_reference = dict(self.original)
        self.binding.precipitation_reference[10] = 50.52
        self.values = {**self.binding.precipitation_reference, 2: 39., 5: 56., 10: 71.}
        with self.native._hidrocaumax_precipitation_context():
            self.assertEqual(self.native.basinCalc.rain, self.binding.precipitation_reference)
        self.assertIs(self.native.basinCalc.rain, self.original)
        self.assertEqual(self.bridge._climate_frequency_series(self.binding), self.values)

    def test_intermediate_period_displays_consulted_rain_without_overriding_native_fit(self):
        # The sampler is the same one CAUMAX uses for its fitted Q anchors.
        namespace = dict(ZONES='zones', ZONE_NAME_FIELD='zone',
                         getValueAtPoint=lambda _layer, _point, field:
                         {'zone': 21, 25: 1.17, 100: 1.44}[field])
        exec('def factorsFromRainfall(self, *args): pass', namespace)
        self.native.factorsFromRainfall = MethodType(namespace['factorsFromRainfall'], self.native)
        self.native.outletPoint = lambda: (1., 2.)
        self.native.p0CorrectorsReturnPeriod = list(PERIODS)
        self.values[30.] = 58.86
        self.detail.rational_precipitation_series = lambda: (
            (self.fingerprint, self.source, {period: self.values[period] for period in PERIODS})
            if self.ready else None)
        self.change_native_period_quietly('30')
        self.native.txtRainfall.clear()
        self.native.txtRainfall.setEnabled(False)
        self.query_period = 200
        self.requested.clear()
        self.update()
        editor = self.native.txtRainfall.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall')
        self.assertEqual(set(self.requested), {30.})
        self.assertEqual(editor.text(), '58,86')
        self.assertTrue(editor.isReadOnly())
        corrected = self.native.txtCorrectedRainfall.findChild(
            QLineEdit, 'hidrocaumax_decimal_txtCorrectedRainfall')
        daily = self.native.txtIntensityFactor.findChild(
            QLineEdit, 'hidrocaumax_decimal_txtIntensityFactor')
        self.assertEqual(corrected.text(), '54,15')
        self.assertEqual(daily.text(), '2,26')
        ft = self.native.txtP0CorrectorReturnPeriod.findChild(
            QLineEdit, 'hidrocaumax_decimal_txtP0CorrectorReturnPeriod')
        self.assertEqual(ft.text(), '1,21')
        self.assertEqual(self.native.txtP0CorrectorReturnPeriod.text(), '1.44')
        self.assertEqual(self.native.txtCorrectedRainfall.text(), '81.01')
        self.assertEqual(self.native.txtIntensityFactor.text(), '4.45')
        self.assertEqual(self.native.txtRainfall.text(), '')
        with self.native._hidrocaumax_precipitation_context():
            self.assertEqual(set(self.native.basinCalc.rain), set(PERIODS))
        self.assertIs(self.native.basinCalc.rain, self.original)
        self.ready = False
        self.update()
        self.assertEqual(editor.text(), '')

    def test_intermediate_period_without_analysis_uses_current_basin_quantiles(self):
        self.detail.close()
        self.assertIsNone(self.binding.basin_display_ref)
        self.bridge._clear_linked_precipitation(self.binding)
        self.native.txtRainfall.clear()
        self.native.txtRainfall.setEnabled(False)
        self.native.btnCalculateParameters.clicked.connect(
            lambda: setattr(self.native.basinCalc, 'rain', self.original))
        combo = self.native.comboReturnPeriod
        editor = self.native.txtRainfall.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall')
        for period, expected in (('30', '72,37'), ('50', '79,03')):
            with self.subTest(period=period):
                combo.addItem(period)
                combo.setCurrentText(period)
                self.fixture.flush(70)
                self.assertEqual(editor.text(), expected)
                self.assertEqual(self.native.txtRainfall.text(), '')
                self.assertIs(self.native.basinCalc.rain, self.original)
        self.native.txtX.setText('342400.1')
        self.assertEqual(editor.text(), '')

    def test_closed_analysis_keeps_its_committed_quantiles_for_another_period(self):
        self.values = {period: mean + 10 for period, mean in self.original.items()}
        self.update()
        self.detail.close()
        self.native.txtRainfall.clear()
        self.native.txtRainfall.setEnabled(False)
        self.native.comboReturnPeriod.addItem('30')
        self.native.comboReturnPeriod.setCurrentText('30')
        self.fixture.flush(70)
        editor = self.native.txtRainfall.findChild(QLineEdit, 'hidrocaumax_decimal_txtRainfall')
        self.assertEqual(editor.text(), '82,37')
        self.assertEqual(self.native.txtRainfall.text(), '')

    def test_native_period_change_applies_its_basin_mean_before_the_single_flow(self):
        self.values[25] = 74.123456789
        self.query_period = 200
        observed = []

        def native_parameter_fields():
            self.native.basinCalc.rain = self.original
            period = float(self.native.comboReturnPeriod.currentText())
            self.native.txtRainfall.setText(f'{self.original[period]:.2f}')
            self.native.txtRainfall.hasBeenEdited = False

        def native_flow():
            observed.append((self.native.comboReturnPeriod.currentText(), self.native.txtRainfall.text()))
            self.bridge.calculation_started(self.native, 'flow')
            self.native.txtResultFlow.setText('27.00')
            self.native.txtResultReturnPeriod.setText(self.native.comboReturnPeriod.currentText())
            self.bridge.calculation_finished(self.native, 'flow', dict(
                completed=True, flow_writes=['27.00'], period_writes=['25']))

        self.native.btnCalculateParameters.clicked.connect(native_parameter_fields)
        self.native.btnCalculate.clicked.disconnect()
        self.native.btnCalculate.clicked.connect(native_flow)
        self.native.comboReturnPeriod.addItem('25')
        self.native.comboReturnPeriod.setCurrentText('25')
        self.fixture.flush(100)
        self.assertEqual(observed, [('25', repr(self.values[25]))])
        self.assertEqual(self.native.txtResultReturnPeriod.text(), '25')
        self.assertEqual(self.query_period, 200)
        self.fixture.flush(70)
        self.assertEqual(len(observed), 1)

    def test_grid_and_p0_wait_for_pd_and_restore_same_series_after_parameters(self):
        self.ready = False
        self.detail.p0_result = ('basin-25', 'adr100', 24.15)
        self.fixture.activate(25, 16., 3.9)
        self.assertEqual(self.fixture.stages, [])
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.ready = True
        self.fingerprint = 'basin-25'
        self.values[100] = 106.123456
        self.native.btnCalculateParameters.clicked.connect(
            lambda: self.native.txtRainfall.setText('88.05'))
        observed = []
        self.native.btnCalculate.clicked.connect(lambda: observed.append(
            (self.native.txtRainfall.text(), self.native.txtP0.text())))
        self.update()
        self.update()
        self.assertEqual(self.fixture.stages, self.fixture.native_cycle())
        self.assertEqual(observed, [('106.123456', '24.15')])

    def test_missing_quantile_blocks_old_q_and_never_partially_replaces_reference(self):
        self.change_native_period_quietly('12.5')
        self.native.txtRainfall.clear()
        self.native.txtRainfall.setEnabled(False)
        del self.values[500]
        self.update()
        self.assertEqual(self.native.txtResultFlow.text(), '')
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.assertIn('seis cuantiles', self.binding.error.text())
        with self.assertRaises(ValueError):
            self.native._hidrocaumax_precipitation_context()
        self.assertIs(self.native.basinCalc.rain, self.original)
        self.assertEqual(self.fixture.stages, [])
        self.values[500] = 125.
        self.update()
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.fixture.stages, [('flow', '0.70')])

    def test_reference_restored_on_exception_and_when_plugin_stops_inside_calculation(self):
        self.change_native_period_quietly('12.5')
        self.native.txtRainfall.clear()
        self.native.txtRainfall.setEnabled(False)
        self.values = {period: value + 10 for period, value in self.original.items()}
        self.source = 'fine-basin'
        context = self.native._hidrocaumax_precipitation_context()
        with self.assertRaisesRegex(RuntimeError, 'native failure'):
            with context:
                self.assertEqual(self.native.basinCalc.rain, self.values)
                raise RuntimeError('native failure')
        self.assertIs(self.native.basinCalc.rain, self.original)
        with self.native._hidrocaumax_precipitation_context():
            self.bridge.stop()
            self.assertIs(self.native.basinCalc.rain, self.original)
        self.assertFalse(hasattr(self.native, '_hidrocaumax_precipitation_context'))
        self.assertFalse(hasattr(self.native, '_hidrocaumax_precipitation_series'))

    def test_direct_period_with_valid_pd_remains_available_when_another_quantile_is_missing(self):
        del self.values[500]
        self.values[100] = 105.39
        self.source = 'partial-source'
        self.update()
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertIsNone(self.binding.precipitation_blocked)
        self.assertEqual(float(self.native.txtRainfall.text()), 105.39)
        self.assertEqual(self.fixture.stages, [('flow', '0.70')])
        self.assertEqual(self.native._hidrocaumax_precipitation_series(), {100.: 105.39})
        with self.native._hidrocaumax_precipitation_context():
            self.assertIs(self.native.basinCalc.rain, self.original)

    def test_other_period_edit_refreshes_active_partial_series_even_when_pd_is_unchanged(self):
        del self.values[500]
        self.detail.rational_precipitation_series = lambda *, partial=False: (
            (self.fingerprint, self.source, dict(self.values)) if partial else None)
        self.update()
        self.assertEqual(self.native._hidrocaumax_precipitation_series(), self.values)
        self.fixture.stages.clear()
        self.values[5] = 62.125
        self.update()
        self.assertEqual(float(self.native.txtRainfall.text()), self.original[100])
        self.assertEqual(self.native._hidrocaumax_precipitation_series(), self.values)
        self.assertEqual(self.fixture.stages, [('flow', '0.70')])
        self.assertIs(self.native.basinCalc.rain, self.original)
        self.detail.close()
        self.change_native_period_quietly('30')
        with self.assertRaises(ValueError):
            with self.native._hidrocaumax_precipitation_context():
                self.fail('La interpolación no debe mezclar series de cuencas distintas.')
        self.assertIs(self.native.basinCalc.rain, self.original)

    def test_closing_analysis_during_pending_rain_does_not_authorize_mixed_basin_inputs(self):
        self.values[100] = 108.05
        self.update()
        self.ready = False
        self.fixture.activate(25, 15.93, 3.70, geometry_tag=2)
        self.assertIsNotNone(self.binding.precipitation_blocked)
        inputs = self.native.txtArea.text(), self.native.txtRainfall.text()
        self.detail.close()
        self.fixture.flush(70)
        self.assertEqual((self.native.txtArea.text(), self.native.txtRainfall.text()), inputs)
        self.assertIsNotNone(self.binding.precipitation_blocked)
        self.assertFalse(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.native.txtResultFlow.text(), '')
        with self.assertRaises(ValueError):
            self.native._hidrocaumax_precipitation_context()
        self.assertIs(self.native.basinCalc.rain, self.original)
        self.assertIsNone(self.native._hidrocaumax_precipitation_series())

    def test_closing_valid_rain_keeps_inputs_and_allows_later_native_recalculation(self):
        self.values[100] = 108.05
        self.update()
        self.detail.close()
        self.fixture.flush(70)
        self.assertIsNone(self.binding.precipitation_blocked)
        self.assertTrue(self.native.btnCalculate.isEnabled())
        self.assertEqual(self.native.txtRainfall.text(), '108.05')
        self.assertEqual(self.native._hidrocaumax_precipitation_series(), self.values)
        self.native.txtP0Corrector.setText('0.80')
        self.fixture.flush(70)
        self.assertEqual(self.fixture.stages, [('flow', '0.70'), ('flow', '0.80')])

    def test_stopping_with_pending_rain_requires_native_parameters_without_replacing_geometry(self):
        self.values[100] = 108.05
        self.update()
        self.ready = False
        self.fixture.activate(25, 15.93, 3.70, geometry_tag=2)
        calculator = self.native.basinCalc
        geometry = calculator.basinGeometry
        self.bridge.stop()
        self.assertIs(self.native.basinCalc, calculator)
        self.assertIs(calculator.basinGeometry, geometry)
        self.assertIs(calculator.rain, self.original)
        self.assertEqual(self.native.txtRainfall.text(), '')
        self.assertEqual(self.native.txtResultFlow.text(), '')
        self.assertFalse(self.native.btnCalculate.isEnabled())
        count = len(self.fixture.stages)
        self.native.btnCalculate.click()
        self.assertEqual(len(self.fixture.stages), count)

    def test_ccc_applies_one_factor_to_native_rainfall_and_resets_on_period_change(self):
        from caumax_consulta.basin_hydrology import basin_fingerprint
        dialog = self.native
        dialog.txtClimateChangeCcc = QLineEdit('0,00', dialog)
        dialog.txtClimateChangeCcc.setReadOnly(True)
        data = dict(factor=1.2, period=100., rcp='RCP4.5', horizon='2011-2040',
                    fingerprint=basin_fingerprint(self.detail.analysis),
                    valid_fraction=1., sources=[str(Path(self.fixture.fixture.temp.name) / 'cedex.asc')],
                    edited=False)
        original = dialog.txtRainfall.text()
        self.bridge._apply_climate_selection(self.binding, self.detail, data)
        self.fixture.flush(70)
        self.assertEqual(dialog.txtClimateChangeCcc.text(), '20,00')
        self.assertEqual(dialog.txtRainfall.text(), original)
        self.assertAlmostEqual(float(dialog.txtCorrectedRainfall.text()), float(original)*.92*1.2)
        self.assertEqual(self.fixture.stages, [('flow', '0.70')])
        self.assertEqual(self.binding.flow_result['climate_change']['factor'], 1.2)
        self.assertIs(dialog.basinCalc.rain, self.original)
        self.detail.p0_result = (data['fingerprint'], 'adr100', 22.)
        self.update()
        self.assertEqual(self.fixture.stages, [('flow', '0.70')] + self.fixture.native_cycle())
        self.assertEqual(self.binding.flow_result['climate_change']['factor'], 1.2)
        self.assertEqual(dialog.txtClimateChangeCcc.text(), '20,00')
        with self.assertRaises(ValueError):
            self.bridge._apply_climate_selection(self.binding, self.detail,
                dict(data, fingerprint='a'*64))
        self.change_native_period_quietly('25')
        self.bridge._sync_climate_context(self.binding)
        self.assertIsNone(self.binding.climate_adjustment.selection)
        self.assertEqual(dialog.txtClimateChangeCcc.text(), '0,00')

    def test_return_to_original_mean_keeps_black_and_retains_background(self):
        self.values[100], self.source = 105., 'new-source'
        self.update()
        self.assertEqual(self.native.txtRainfall.palette().color(QPalette.Text).name(), '#000000')
        self.values[100], self.source = 88.05, 'original-values'
        self.update()
        self.assertFalse(self.native.txtRainfall.hasBeenEdited)
        self.assertEqual(self.native.txtRainfall.palette().color(QPalette.Text).name(), '#000000')
        self.assertEqual(self.native.txtRainfall.palette().color(QPalette.Base).name(), '#eaf4ff')


@unittest.skipUnless((frequency_fixtures.NATIVE_SOURCE / 'rationalmethoddialog.py').is_file(),
                     'Fuente nativa CAUMAX no disponible')
class RationalPrecipitationFrequencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        frequency_fixtures.NativeFormulaTests.setUpClass()

    def setUp(self):
        self.fixture = frequency_fixtures.NativeFormulaTests()
        self.fixture.setUp()

    def tearDown(self):
        self.fixture.tearDown()

    def test_native_formula_uses_ccc_corrected_precipitation_without_mutating_sources(self):
        from caumax_consulta.rational_climate import RationalClimateAdjustment
        dialog = self.fixture.owner
        dialog.txtRainfall = QLineEdit('92.10', dialog)
        dialog.txtClimateChangeCcc = QLineEdit('0,00', dialog)
        adjustment = RationalClimateAdjustment(dialog)
        data = dict(factor=1.2, period=100., rcp='RCP8.5', horizon='2071-2100',
                    fingerprint='a'*64, valid_fraction=1.,
                    sources=[str(Path(__file__).resolve().parent / 'official.asc')], edited=False)
        original = dialog.basinCalc.rain
        dialog.calculate()
        baseline = self.fixture.events[-1]['accepted_flow']
        adjustment.select(data, 'basis', None)
        adjustment.update_corrected(True)
        dialog.calculate()
        result = self.fixture.events[-1]['accepted_flow']
        intensity, runoff = dialog.factorsFromRainfall(92.1*.92*1.2, 42.15*.70*1.44, 3.28)
        self.assertAlmostEqual(result, dialog.getFlow(runoff, intensity))
        self.assertGreater(result, baseline)
        self.assertIs(dialog.basinCalc.rain, original)
        adjustment.reset()
        dialog.calculate()
        self.assertAlmostEqual(self.fixture.events[-1]['accepted_flow'], baseline)

    def test_official_frequency_uses_active_quantiles_after_original_rain_is_restored(self):
        dialog = self.fixture.owner
        original = dialog.basinCalc.rain
        active = {p: value * 1.3 for p, value in original.items()}
        dialog.txtCorrectedRainfall.setText(f'{active[100] * .92:.2f}')
        dialog.calculate()
        dialog._hidrocaumax_precipitation_series = lambda: dict(active)
        curve = capture_frequency(dialog, self.fixture.events[-1])
        for period in (2, 5, 10, 25, 500):
            intensity, runoff = dialog.factorsFromRainfall(
                active[period] * .92, 42.15 * .70 * self.fixture.corrections[period], 3.28)
            self.assertAlmostEqual(curve.flow_at(period), dialog.getFlow(runoff, intensity))
        self.assertIs(dialog.basinCalc.rain, original)
        self.assertEqual(curve.accepted_flow, self.fixture.events[-1]['accepted_flow'])

    def test_nonofficial_frequency_preserves_native_supporting_flows_with_active_series(self):
        dialog = self.fixture.owner
        original = dialog.basinCalc.rain
        active = {p: value * 1.3 for p, value in original.items()}

        @contextmanager
        def context():
            dialog.basinCalc.rain = dict(active)
            try:
                yield
            finally:
                dialog.basinCalc.rain = original

        dialog._hidrocaumax_precipitation_context = context
        dialog.period = 12.5
        dialog.calculate()
        event = self.fixture.events[-1]
        self.assertEqual(len(event['supporting_flows']), 6)
        self.assertIs(dialog.basinCalc.rain, original)
        curve = capture_frequency(dialog, event, rainfall={p: 999. for p in PERIODS})
        for period, flow in zip(PERIODS, event['supporting_flows']):
            self.assertEqual(curve.flow_at(period), flow)
        self.assertEqual(curve.accepted_period, 12.5)
        self.assertEqual(curve.accepted_flow, event['accepted_flow'])

    def test_partial_direct_quantile_does_not_fill_other_anchors_with_original_rain(self):
        dialog = self.fixture.owner
        original = dialog.basinCalc.rain
        dialog.calculate()
        curve = capture_frequency(dialog, self.fixture.events[-1], rainfall={100.: 105.39})
        self.assertEqual(curve.accepted_flow, self.fixture.events[-1]['accepted_flow'])
        self.assertEqual([point.period for point in curve.points if point.flow is not None], [100.])
        self.assertIs(dialog.basinCalc.rain, original)

    def test_equal_period_and_flow_do_not_imply_that_ordinary_mode_was_selected(self):
        dialog = self.fixture.owner
        dialog.period = self.fixture.corrections['tmco']
        dialog.calculate()
        normal = capture_frequency(dialog, self.fixture.events[-1], include_ordinary=True)
        self.assertIsNotNone(normal.ordinary_flood)
        self.assertFalse(normal.accepted_ordinary)
        dialog.chkOrdinaryMaxFlood.setChecked(True)
        dialog.calculate()
        ordinary = capture_frequency(dialog, self.fixture.events[-1], include_ordinary=True)
        self.assertTrue(ordinary.accepted_ordinary)
        self.assertEqual(normal.accepted_period, ordinary.accepted_period)
        self.assertEqual(normal.accepted_flow, ordinary.accepted_flow)

    def test_saved_curve_keeps_actual_q_and_defaults_missing_mode_to_false(self):
        frequency = dict(flows=[1., 2., 3., 4., 99., 100.], maximum_period=500,
                         ordinary_flood=dict(period=3.5, flow=1.5))
        query = SimpleNamespace(period=100., flow=21.23,
                                rational_context=dict(flow_result=dict(frequency=frequency)))
        curve = frequency_from_query(query)
        self.assertEqual(curve.accepted_flow, 21.23)
        self.assertEqual(curve.flow_at(100.), 21.23)
        self.assertFalse(curve.accepted_ordinary)
        frequency['accepted_ordinary'] = True
        curve = frequency_from_query(query)
        self.assertTrue(curve.accepted_ordinary)
        self.assertEqual(curve.accepted_flow, query.flow)

    def test_active_mco_at_standard_period_keeps_both_native_results_distinct(self):
        dialog = self.fixture.owner
        self.fixture.corrections['tmco'] = 5.
        dialog.period = 5.
        dialog.chkOrdinaryMaxFlood.setChecked(True)
        dialog.calculate()
        event = self.fixture.events[-1]
        curve = capture_frequency(dialog, event)  # Active MCO needs no opt-in.
        self.assertTrue(curve.accepted_ordinary)
        self.assertEqual(len(curve.points), 6)
        self.assertEqual(curve.flow_at(5.), event['supporting_flows'][1])
        self.assertEqual(curve.ordinary_flood.period, 5.)
        self.assertEqual(curve.ordinary_flood.flow, event['accepted_flow'])
        self.assertNotEqual(curve.flow_at(5.), curve.ordinary_flood.flow)
        query = SimpleNamespace(period=5., flow=curve.accepted_flow,
                                rational_context={'flow_result': {'frequency': {
                                    'flows': list(event['supporting_flows']), 'maximum_period': 500,
                                    'accepted_ordinary': True}}})
        restored = frequency_from_query(query)
        self.assertEqual(len(restored.points), 6)
        self.assertEqual(restored.flow_at(5.), curve.flow_at(5.))
        self.assertEqual(restored.ordinary_flood, curve.ordinary_flood)


if __name__ == '__main__':
    unittest.main()
