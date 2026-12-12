"""Native CAUMAX source, live updates and portable storm configuration."""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtWidgets import QLineEdit

from caumax_consulta.rational_basin import EFFECTIVE_INPUT_FIELDS, rational_query_with_flow
from caumax_consulta.rational_storm_inputs import (
    read_native_storm_inputs, runoff_context_from_effective_inputs, saved_calculation_rainfall_mm,
    saved_native_storm_inputs,
)
from caumax_consulta.session_store import load_session, save_session
from caumax_consulta.storm_blocks import calculate_storm
from caumax_consulta.storm_blocks_state import normalise_storm_state
from caumax_consulta.storm_blocks_widget import StormBlocksWidget
import test_rational_basin_dialog as basin_fixtures
import test_rational_morphology_auto as native_fixtures


def inputs(**changes):
    values = dict(area_km2=15.9312345678, precipitation_mm=80.7654321987,
                  daily_intensity_mm_h=73.93 / 24,
                  concentration_time_h=3.7045678912, torrentiality=9.123456789,
                  return_period=100.)
    values.update(changes)
    return values


class StormNativeSourceTests(unittest.TestCase):
    def test_reads_actual_precipitation_not_corrected_rain_or_original_raster_mean(self):
        def field(text):
            return SimpleNamespace(text=lambda: text)

        native = SimpleNamespace(
            txtArea=field('15,9312345678'), txtRainfall=field('80,7654321987'),
            txtIntensityFactor=field('2,67'),
            txtCorrectedRainfall=field('73,93'), txtConcentrationTime=field('3,7045678912'),
            txtI1Id=field('9,123456789'), txtUniformity=field('1,29'),
            comboReturnPeriod=SimpleNamespace(currentText=lambda: '100'),
            chkOrdinaryMaxFlood=SimpleNamespace(isChecked=lambda: False),
            basinCalc=SimpleNamespace(rain={100: 111.}, area=999., tc=8., i1Id=12.))
        self.assertEqual(read_native_storm_inputs(native), inputs())
        native.txtRainfall = field('')
        self.assertIsNone(read_native_storm_inputs(native)['precipitation_mm'])
        native.txtRainfall = field('nan')
        self.assertIsNone(read_native_storm_inputs(native)['precipitation_mm'])

    def test_saved_copy_requires_actual_native_input_capture(self):
        context = dict(native=dict(rainfall_mm=200., rainfall={100: 200.}),
                       flow_result=dict(flow=25., period=100.))
        query = SimpleNamespace(rational_context=context, period=100.)
        self.assertTrue(all(value is None for value in saved_native_storm_inputs(query).values()))
        context['flow_result']['inputs'] = dict(txtArea=15.9312345678,
            txtRainfall=80.7654321987, txtConcentrationTime=3.7045678912,
            txtIntensityFactor=2.67, txtI1Id=9.123456789,
            txtCorrectedRainfall=73.93, txtUniformity=1.29)
        self.assertEqual(saved_native_storm_inputs(query), inputs())
        self.assertIsNone(saved_calculation_rainfall_mm(query))
        context['flow_result']['inputs']['txtIntensity'] = 12.5
        self.assertEqual(saved_calculation_rainfall_mm(query), 46.31)
        del context['flow_result']['inputs']['txtRainfall']
        self.assertIsNone(saved_native_storm_inputs(query)['precipitation_mm'])

    def test_daily_intensity_uses_corrected_rainfall_not_native_factor(self):
        # The corrected rainfall already includes the accepted corrections.
        # Fa remains dimensionless; neither it nor I(Tc) is an Id substitute.
        fields = dict(txtRainfall=80., txtCorrectedRainfall=96.123456,
                      txtIntensityFactor=2.67, txtIntensity=18.75)
        for corrected, expected in ((96.123456, 96.123456 / 24), (0., 0.),
                                    (None, None), ('', None), ('nan', None), (-1., None)):
            with self.subTest(corrected=corrected):
                fields['txtCorrectedRainfall'] = corrected
                before = deepcopy(fields)
                native = SimpleNamespace(**{
                    name: SimpleNamespace(text=lambda value=value: value)
                    for name, value in fields.items()})
                query = SimpleNamespace(period=100., rational_context={
                    'flow_result': {'inputs': fields}})
                for actual in (read_native_storm_inputs(native), saved_native_storm_inputs(query)):
                    self.assertEqual(actual['daily_intensity_mm_h'], expected)
                    self.assertEqual(actual['precipitation_mm'], 80.)
                self.assertEqual(fields, before)


class StormLiveBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        native_fixtures.RationalMorphologyAutoTests.setUpClass()

    def setUp(self):
        self.fixture = native_fixtures.RationalMorphologyAutoTests()
        self.fixture.setUp()
        self.native = self.fixture.native
        self.bridge = self.fixture.bridge
        self.binding = self.fixture.binding
        self.widget = StormBlocksWidget(self.fixture.detail)
        self.fixture.detail.set_rational_storm_inputs = self.widget.set_inputs
        self.bridge.register_basin_display(self.native, self.fixture.detail)
        self.fixture.flush(160)

    def tearDown(self):
        self.widget.dispose()
        self.fixture.tearDown()
        self.fixture.doCleanups()

    def test_manual_native_edits_and_mdt_transfer_refresh_without_rewriting_inputs(self):
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 88.05)
        corrected = float(self.native.txtCorrectedRainfall.text())
        self.assertAlmostEqual(self.widget.inputs['daily_intensity_mm_h'], corrected / 24.)
        daily_label = f'{corrected / 24.:.2f}'.replace('.', ',')
        self.assertIn(f'Id-T = {daily_label} mm/h', self.widget.inputs_label.text())
        self.fixture.activate(25, 15.9312345678, 3.7045678912)
        self.fixture.flush(160)
        self.assertEqual(self.widget.result.inputs.area_km2, 15.9312345678)
        self.assertEqual(self.widget.result.inputs.concentration_time_h, 3.7045678912)
        self.native.txtRainfall.setText('80.7654321987')
        self.native.txtI1Id.setText('9.123456789')
        self.fixture.flush(220)
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 80.7654321987)
        self.assertEqual(self.widget.result.inputs.torrentiality, 9.123456789)
        values = {name: getattr(self.native, name).text() for name in (
            'txtArea', 'txtRainfall', 'txtConcentrationTime', 'txtI1Id')}
        self.fixture.stages.clear()
        self.widget.block_count.setValue(12)
        self.widget.block_minutes.setValue(4.)
        self.widget.pattern_combo.setCurrentIndex(self.widget.pattern_combo.findData('late'))
        # A native refresh can restart the calculation timer while these
        # edits are pending. Wait for the requested result, up to 1 s.
        for _ in range(50):
            self.fixture.flush(20)
            if self.widget.result and self.widget.result.config.pattern == 'late':
                break
        self.assertIsNotNone(self.widget.result, self.widget.status_label.text())
        self.assertEqual(self.widget.result.config.pattern, 'late')
        self.assertEqual(self.widget.result.duration_minutes,
                         self.widget.result.inputs.concentration_time_h * 60.)
        self.assertAlmostEqual(self.widget.result.config.block_minutes * self.widget.result.config.block_count,
                               self.widget.result.duration_minutes)
        self.assertEqual(self.fixture.stages, [])
        self.assertEqual({name: getattr(self.native, name).text() for name in values}, values)

    def test_pending_precipitation_never_exposes_previous_storm(self):
        self.assertIsNotNone(self.widget.result)
        self.bridge._block_precipitation(self.binding, period=100)
        self.fixture.flush(160)
        self.assertIsNone(self.widget.result)
        self.assertFalse(self.widget.export_button.isEnabled())
        self.widget.block_count.setValue(8)
        self.fixture.flush(160)
        self.assertIsNone(self.widget.result)
        self.bridge._unblock_precipitation(self.binding)
        self.native.txtRainfall.setText('81.23456789')
        self.fixture.flush(220)
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 81.23456789)

    def test_native_rainfall_defaults_use_current_manual_period_and_calculation_rainfall(self):
        published = []
        self.fixture.detail.set_rational_precipitation_defaults = lambda *values: published.append(values)
        self.native.txtIntensity = QLineEdit('12.5', self.native)
        self.native.comboReturnPeriod.setEditable(True)
        self.native.comboReturnPeriod.setEditText('30')
        self.fixture.flush(160)
        self.assertEqual(published[-1], (30., 41.25))
        self.bridge._block_precipitation(self.binding)
        self.fixture.flush()
        self.assertEqual(published[-1], (30., None))
        self.native.chkOrdinaryMaxFlood.setChecked(True)
        self.fixture.flush()
        self.assertEqual(published[-1], (None, None))

    def test_missing_native_precipitation_stays_missing_after_period_change(self):
        self.native.txtRainfall.clear()
        self.fixture.flush(220)
        self.assertIsNone(self.widget.result)
        self.assertIn('Pd (mm)', self.widget.status_label.text())
        self.assertFalse(self.widget.export_button.isEnabled())

    def test_scanning_pending_surface_cannot_republish_previous_values(self):
        detail = self.fixture.detail
        for flag, pending in (('_resolution_pending', True), ('_surface_pending', True),
                              ('_surface_valid', False), ('_delineation_cleared', True)):
            with self.subTest(flag=flag):
                original = getattr(detail, flag)
                setattr(detail, flag, pending)
                self.bridge.scan()
                self.fixture.flush(160)
                self.assertIsNone(self.widget.result)
                self.assertFalse(self.widget.export_button.isEnabled())
                setattr(detail, flag, original)
                self.bridge.scan()
                self.fixture.flush(160)
                self.assertIsNotNone(self.widget.result)

    def test_new_precipitation_waits_for_confirmed_K_even_when_K_number_is_unchanged(self):
        detail = self.fixture.detail
        detail._torrentiality_controller = SimpleNamespace(storm_pending=True)
        self.native.txtRainfall.setText('80.7654321987')
        self.fixture.flush(160)
        self.assertIsNone(self.widget.result)
        self.assertIn('torrencialidad', self.widget.status_label.text())
        self.assertFalse(self.widget.export_button.isEnabled())
        detail._torrentiality_controller.storm_pending = False
        detail.torrentiality_result = ('confirmed-basin', 'I1Id.tif', 9.)
        detail.torrentiality_changed.emit()
        self.fixture.flush(160)
        self.assertEqual(self.widget.result.inputs.precipitation_mm, 80.7654321987)
        self.assertEqual(self.widget.result.inputs.torrentiality, 9.)


class StormPortableApplicationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = basin_fixtures.RationalBasinDialogTests()
        self.fixture.setUp()
        self.dialog = self.fixture.dialog
        self.widget = self.dialog.storm_blocks_widget
        self.dialog.set_rational_storm_inputs(inputs())
        self.widget.recalculate()

    def tearDown(self):
        self.fixture.tearDown()
        self.fixture.doCleanups()

    def configure(self):
        config = self.widget.snapshot()
        config.update(block_count=16, block_minutes=5., duration_mode='custom',
                      duration_hours=16 * 5 / 60, pattern='early',
                      labels=False, grid=False, show_accumulated=False, ordinate='intensity')
        config['idf_style'] = dict(color='#173d52', width=3., line_style='solid')
        self.widget.restore(config)
        return config

    def test_six_block_pluviogram_and_peak_in_rational_dialog(self):
        self.dialog.set_rational_storm_inputs(inputs(
            area_km2=1., precipitation_mm=80.4, daily_intensity_mm_h=3.35,
            concentration_time_h=5.1, torrentiality=9.))
        self.widget.block_count.setValue(6)
        self.widget.recalculate()
        self.assertEqual(self.widget.result.peak_block_index, 4)
        self.assertEqual([self.widget.block_table.item(i, 2).text() for i in range(6)],
                         ['3,58', '5,16', '9,84', '28,03', '6,70', '4,22'])

    def test_save_open_restores_configuration_and_exact_inputs_without_raster_reads(self):
        config = self.configure()
        path = self.fixture.fixture.folder / 'aguacero.caumax.json'
        save_session(path, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        with patch('osgeo.gdal.Open', side_effect=AssertionError('Offline storm read a raster')):
            saved = load_session(path)
        self.assertEqual(saved.smoothing_state['storm_blocks']['inputs'], inputs())
        restored = self.fixture.make_dialog(saved)
        restored.storm_blocks_widget.recalculate()
        self.assertEqual(restored.storm_blocks_widget.snapshot(), dict(config, labels=True))
        self.assertEqual(restored.storm_blocks_widget.result,
                         calculate_storm(inputs(), block_count=16, block_minutes=5., pattern='early'))

    def test_live_moisture_uses_the_basic_po_despite_updates_to_rational_factors(self):
        fields = dict(txtP0=14., txtP0Corrector=.7, txtP0CorrectorReturnPeriod=1.44,
                      txtCorrectedP0=14.112, txtCFactor=.51)

        def update(**edits):
            fields.update(edits)
            self.dialog.set_rational_storm_inputs(
                inputs(), runoff_context=runoff_context_from_effective_inputs(fields))
            return self.widget.runoff_snapshot()

        combo = self.widget.moisture_combo
        combo.setCurrentIndex(combo.findData('wet'))
        first = update()
        self.assertAlmostEqual(first.threshold_mm, 14 * .4417)
        self.assertEqual(update(txtP0Corrector=.9, txtP0CorrectorReturnPeriod=1.25,
                                txtCorrectedP0=15.75, txtCFactor=.41), first)
        self.assertEqual(update(txtCorrectedP0=12.34), first)
        self.assertAlmostEqual(update(txtP0=8.275).threshold_mm, 8.275 * .4417)
        combo.setCurrentIndex(combo.findData('normal'))
        self.assertEqual(self.widget.runoff_snapshot().threshold_mm, 8.275)

    def test_saved_storm_restores_moisture_and_the_matching_basic_po_once(self):
        event = inputs()
        fields = dict.fromkeys(EFFECTIVE_INPUT_FIELDS)
        fields.update(txtArea=event['area_km2'], txtRainfall=event['precipitation_mm'],
                      txtConcentrationTime=event['concentration_time_h'], txtCorrectedRainfall=73.93,
                      txtI1Id=event['torrentiality'], txtIntensityFactor=2.67, txtRainfallCorrection=.91,
                      txtUniformity=1.03, txtP0=8.275, txtP0Corrector=.7, txtP0CorrectorReturnPeriod=1.44,
                      txtCorrectedP0=15.1, txtCFactor=.51)
        query = rational_query_with_flow(
            self.dialog.query, dict(flow=15., period=100., inputs=fields, input_edits=['txtP0', 'txtCorrectedP0']))
        self.dialog.set_rational_storm_inputs(event, runoff_context=dict(threshold_mm=8.275, coefficient=.51))
        combo = self.widget.moisture_combo
        combo.setCurrentIndex(combo.findData('wet'))
        path = self.fixture.fixture.folder / 'aguacero-humedad.caumax.json'
        save_session(path, self.dialog.analysis, query, self.dialog.get_smoothing_state())
        saved = load_session(path)
        restored = self.fixture.make_dialog(saved)
        widget = restored.storm_blocks_widget
        widget.recalculate()
        self.assertEqual(widget.moisture_combo.currentData(), 'wet')
        self.assertAlmostEqual(widget.runoff_snapshot().threshold_mm, 8.275 * .4417)
        widget.moisture_combo.setCurrentIndex(widget.moisture_combo.findData('normal'))
        self.assertEqual(widget.runoff_snapshot().threshold_mm, 8.275)
        self.assertEqual(restored.query.rational_context['flow_result']['inputs'], fields)
        other = deepcopy(saved.smoothing_state)
        other['storm_blocks']['inputs']['concentration_time_h'] = 1.5
        restored._apply_smoothing_snapshot(other)
        widget.recalculate()
        self.assertIsNone(widget.runoff_snapshot())

    def test_live_native_inputs_take_precedence_over_a_cached_mdt_copy(self):
        state = self.dialog.get_smoothing_state()
        state['storm_blocks']['inputs'] = inputs(precipitation_mm=17., area_km2=2.)
        state['storm_blocks']['controls']['pattern'] = 'back-loaded'
        self.dialog._apply_smoothing_snapshot(state)
        self.widget.recalculate()
        self.assertEqual(self.widget.result.inputs.precipitation_mm, inputs()['precipitation_mm'])
        self.assertEqual(self.widget.result.inputs.area_km2, inputs()['area_km2'])
        self.assertEqual(self.widget.result.config.pattern, 'back-loaded')

    def test_old_storm_snapshot_reads_Id_from_matching_effective_native_capture(self):
        state = self.dialog.get_smoothing_state()
        state['storm_blocks']['inputs']['daily_intensity_mm_h'] = 2.67  # Legacy Fa.
        context = deepcopy(self.dialog.query.rational_context)
        fields = dict(txtArea=15.9312345678, txtRainfall=80.7654321987,
                      txtConcentrationTime=3.7045678912, txtIntensityFactor=2.67,
                      txtI1Id=9.123456789, txtIntensity=12.5)
        context['flow_result'] = dict(inputs=fields, period=100.)
        self.dialog.query = replace(self.dialog.query, period=100., rational_context=context)
        self.dialog._storm_native_bound = False
        for corrected, expected in ((73.93, 73.93 / 24.), (None, None)):
            with self.subTest(corrected=corrected):
                fields['txtCorrectedRainfall'] = corrected
                original_fields = deepcopy(fields)
                self.dialog._apply_smoothing_snapshot(state)
                self.widget.recalculate()
                self.assertEqual(self.widget.inputs['daily_intensity_mm_h'], expected)
                self.assertEqual(self.widget.result, calculate_storm(inputs(), duration_mode='tc'))
                self.assertEqual(fields, original_fields)
                self.assertEqual(state['storm_blocks']['inputs']['daily_intensity_mm_h'], 2.67)

    def test_old_storm_snapshot_does_not_mix_Id_from_another_native_calculation(self):
        state = self.dialog.get_smoothing_state()
        context = deepcopy(self.dialog.query.rational_context)
        context['flow_result'] = dict(inputs={
            'txtArea': 15.9312345678, 'txtRainfall': 80.7654321987,
            'txtConcentrationTime': 8., 'txtI1Id': 9.123456789,
            'txtCorrectedRainfall': 120.}, period=100.)
        self.dialog.query = replace(self.dialog.query, period=100., rational_context=context)
        self.dialog._storm_native_bound = False
        self.dialog._apply_smoothing_snapshot(state)
        self.assertEqual(self.widget.inputs, inputs())

    def test_pending_native_inputs_are_not_saved_as_a_valid_calculation(self):
        self.dialog.set_rational_storm_inputs(inputs(), message='Actualizando las variables…')
        state = self.dialog.get_smoothing_state()['storm_blocks']
        self.assertIsNone(state['inputs'])
        self.assertIsNone(self.widget.result)
        self.assertFalse(self.widget.export_button.isEnabled())
        self.assertIsNone(normalise_storm_state(state)['inputs'])

    def test_smoothing_change_clears_storm_immediately_before_native_poll(self):
        self.assertIsNotNone(self.widget.result)
        self.dialog._queue_smoothing()
        self.assertIsNone(self.widget.result)
        self.assertFalse(self.widget.export_button.isEnabled())
        self.widget.block_count.setValue(12)
        self.widget.recalculate()
        self.assertIsNone(self.widget.result)
        self.assertIsNone(self.dialog.get_smoothing_state()['storm_blocks']['inputs'])

    def test_unconfirmed_torrentiality_blocks_before_native_poll_and_after_task_failure(self):
        controller = self.dialog._torrentiality_controller
        controller._basis = controller._basin_key(self.dialog.analysis)
        controller._record = None
        controller._key = controller._context()[2]
        self.assertTrue(controller.storm_pending)
        controller._refresh_dialog()
        self.assertIsNone(self.widget.result)
        self.assertFalse(self.widget.export_button.isEnabled())
        self.assertIn('torrencialidad', self.widget.status_label.text())
        controller._task = None  # A failed/cancelled mean is still unconfirmed.
        self.assertTrue(controller.storm_pending)

    def test_invalid_duration_draft_survives_save_but_has_no_exportable_result(self):
        # A legacy application may contain an invalid draft. The new duration
        # controls keep D fixed, so changing N or dt cannot create this draft.
        legacy = self.widget.snapshot()
        for key in ('duration_mode', 'duration_hours', 'pluviogram_table_expanded', 'idf_table_expanded'):
            legacy.pop(key)
        legacy.update(version=1, block_count=1000, block_minutes=3.)
        self.widget.restore(legacy)
        self.widget.recalculate()
        self.assertIsNone(self.widget.result)
        state = self.dialog.get_smoothing_state()['storm_blocks']
        self.assertEqual(normalise_storm_state(state)['controls']['block_count'], 1000)
        path = self.fixture.fixture.folder / 'aguacero-borrador.caumax.json'
        save_session(path, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        restored = self.fixture.make_dialog(load_session(path))
        restored.storm_blocks_widget.recalculate()
        self.assertEqual(restored.storm_blocks_widget.block_count.value(), 1000)
        self.assertIsNone(restored.storm_blocks_widget.result)
        self.assertFalse(restored.storm_blocks_widget.export_button.isEnabled())

    def test_corrupted_saved_inputs_and_styles_are_rejected(self):
        original = self.dialog.get_smoothing_state()['storm_blocks']
        for value in (float('nan'), float('inf'), True, '80.76'):
            with self.subTest(value=value):
                state = deepcopy(original)
                state['inputs']['precipitation_mm'] = value
                with self.assertRaises(ValueError):
                    normalise_storm_state(state)
        for key, value in (('width', 7.), ('color', 'red'), ('line_style', 'unknown')):
            with self.subTest(key=key):
                state = deepcopy(original)
                state['controls']['idf_style'][key] = value
                with self.assertRaises(ValueError):
                    normalise_storm_state(state)


if __name__ == '__main__':
    unittest.main()
