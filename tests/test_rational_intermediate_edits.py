"""Edits on the normal Método racional panel, using real Qt input events."""
import os
from types import MethodType, SimpleNamespace
import unittest
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QSignalBlocker
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

from caumax_consulta.rational_basin import capture_effective_inputs, capture_effective_input_edits
from caumax_consulta.rational_layers_bridge import RationalLayersBridge
from caumax_consulta.rational_frequency import PERIODS
from caumax_consulta.rational_intermediate_edits import ROWS
from caumax_consulta.rational_storm_inputs import (
    read_native_storm_inputs, runoff_context_from_effective_inputs,
)
from test_rational_dialog_layout import native_fixture


class RationalIntermediateEditsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.dialog = d = native_fixture()
        for name, value in dict(txtArea=3, txtConcentrationTime=.5, txtDistance=5707,
                                txtHighest=862, txtLowest=809, txtRainfall=86.81,
                                txtRainfallCorrection=.97, txtCorrectedRainfall=84.21,
                                txtIntensityFactor=14.77, txtI1Id=10, txtIntensity=51.82,
                                txtCFactor=.5, txtUniformity=1.03, txtP0=14,
                                txtP0Corrector=.70, txtP0CorrectorReturnPeriod=1.44,
                                txtCorrectedP0=14.11, txtResultFlow=22.24).items():
            getattr(d, name).setText(str(value))
        d.show()
        self.app.setActiveWindow(d)
        self.app.processEvents()
        self.bridge = RationalLayersBridge(SimpleNamespace(mainWindow=lambda: None,
                                                           mapCanvas=lambda: None))
        self.bridge.start()
        if id(d) not in self.bridge._bindings:
            self.bridge._attach(d)
        self.binding = self.bridge._bindings[id(d)]
        self.edits = self.binding.intermediate_edits
        self.fields = {key: field.editor for key, field in self.edits.rows.items()}
        self.app.processEvents()

    def tearDown(self):
        self.bridge.stop()
        self.dialog.close()
        sip.delete(self.dialog)
        self.app.processEvents()

    def enter(self, key, text=''):
        field = self.fields[key]
        field.setFocus()
        self.app.processEvents()
        field.selectAll()
        if text:
            QTest.keyClicks(field, text)
        else:
            QTest.keyClick(field, Qt.Key_Backspace)
        self.app.processEvents()

    def test_one_form_all_nineteen_editors_survive_refresh_and_restore(self):
        d = self.dialog
        self.assertTrue(d.btnCalculateParameters.isVisible() and d.btnGetPoint.isVisible())
        self.assertEqual(self.binding.manual_button.text(), 'Modo Manual')
        self.assertEqual(len(self.fields), 19)
        inputs = dict(area=2, tc=1.5, distance=6900, highest=910, lowest=711, pd=95, ccc=-8,
                      fra=.91, corrected=75, id=2.8, torrentiality=9, intensity=40,
                      computed_rainfall=55, c=.35, kt=1.09, p0=15, beta=.75, ft=1.33,
                      p0_corrected=13)
        for key, value in inputs.items():
            field = self.fields[key]
            self.assertTrue(field.isEnabled() and not field.isReadOnly(), key)
            self.enter(key, str(value).replace('.', ','))
        d.btnClose.setFocus()
        self.bridge.scan()
        self.binding.native_layout_controller.sections.refresh_derived_rainfall()
        self.app.processEvents()
        for key, value in inputs.items():
            self.assertEqual(float(self.fields[key].text().replace(',', '.')), value, key)
        self.assertEqual(d.txtResultFlow.text(), '8.48')
        self.assertEqual(d.txtIntensityFactor.text(), '14.77')
        self.assertEqual(capture_effective_inputs(d)['txtArea'], 2.)
        self.assertIn('txtCFactor', capture_effective_input_edits(d))
        self.assertEqual(read_native_storm_inputs(d)['daily_intensity_mm_h'], 2.8)
        self.assertFalse(d.btnReport.isEnabled())
        self.bridge.stop()
        self.assertTrue(d.txtArea.isEnabled())
        self.assertFalse(d.txtHighest.isEnabled())
        self.assertFalse(hasattr(d, '_hidrocaumax_intermediate_edits'))

    def test_storm_uses_the_basic_po_editor_independently_of_rational_corrections(self):
        def threshold():
            return runoff_context_from_effective_inputs(capture_effective_inputs(self.dialog))['threshold_mm']

        self.assertEqual(threshold(), 14.)
        self.enter('ft', '1,25')
        self.enter('beta', '0,9')
        self.assertEqual(threshold(), 14.)
        self.enter('p0_corrected', '8,275')
        self.assertEqual(threshold(), 14.)
        self.enter('p0', '20,25')
        self.assertEqual(threshold(), 20.25)
        self.enter('p0')
        self.assertEqual(threshold(), 14.)

    def test_direct_coefficient_recalculates_q_and_clear_restores_native_result(self):
        d = self.dialog
        self.enter('c', '0,60')
        self.assertEqual(d.txtResultFlow.text(), '26.69')
        self.assertEqual(self.fields['intensity'].text(), '51,82')
        self.enter('c', '-')
        self.assertFalse(d.txtResultFlow.text())
        self.enter('c', '0')
        self.assertEqual(d.txtResultFlow.text(), '0.00')
        self.enter('c')
        self.assertFalse(self.edits.active)
        self.assertEqual(self.fields['c'].text(), '0,50')
        self.assertEqual(d.txtResultFlow.text(), '22.24')
        self.assertTrue(d.btnReport.isEnabled())

    def test_geometry_and_explicit_tc_then_new_point(self):
        self.enter('distance', '4000')
        derived = self.fields['tc'].text()
        self.assertNotEqual(derived, '0,50')
        self.enter('tc', '1,20')
        self.enter('highest', '900')
        self.assertEqual(self.fields['tc'].text(), '1,20')
        self.enter('tc')
        self.assertNotEqual(self.fields['tc'].text(), derived)
        self.dialog.txtX.setText('401000')
        self.assertFalse(self.edits.active)
        self.assertFalse(self.dialog.txtResultFlow.text())

    def test_override_daily_intensity_and_climate_are_independent_of_fa(self):
        self.enter('id', '4.00')
        self.assertEqual(self.fields['intensity'].text(), '59,07')
        self.enter('ccc', '20')
        self.assertEqual(self.fields['corrected'].text(), '101,05')
        self.assertEqual(self.fields['id'].text(), '4,00')
        self.enter('id')
        self.assertEqual(self.fields['id'].text(), '4,21')
        self.assertEqual(self.dialog.txtIntensityFactor.text(), '14.77')
        self.enter('computed_rainfall', '44')
        self.enter('intensity', '10')
        self.assertEqual(self.fields['computed_rainfall'].text(), '44,00')
        self.enter('computed_rainfall')
        self.assertEqual(self.fields['computed_rainfall'].text(), '5,00')

    def test_changed_automatic_rain_replaces_previous_intensity_but_keeps_manual_c(self):
        self.enter('c', '0,60')
        with QSignalBlocker(self.dialog.txtCorrectedRainfall):
            self.dialog.txtCorrectedRainfall.setText('60')
        self.bridge.scan()
        self.assertEqual(self.fields['id'].text(), '2,50')
        self.assertNotEqual(self.fields['intensity'].text(), '51,82')
        self.assertEqual(float(self.fields['c'].text().replace(',', '.')), .6)
        self.assertNotEqual(self.dialog.txtResultFlow.text(), '26.69')

    def _ready_basin(self):
        binding, bridge = self.binding, self.bridge
        binding.basin_ready = True
        binding.basin_stamp = (1, 2, 3, 335452., 4661651., 3e6)
        binding.source_signature = (('mdt', 500, 101),)
        bridge._source_signature = lambda dialog: binding.source_signature
        bridge._basin_stamp = lambda dialog: binding.basin_stamp

    def test_complete_editor_accepts_terrain_area_and_full_course_tc_as_a_pair(self):
        from qgis.PyQt.QtWidgets import QDialog
        self._ready_basin()
        b, bridge, d = self.binding, self.bridge, self.dialog
        d.basinCalc = SimpleNamespace(rain=dict.fromkeys(PERIODS, 86.81))
        d.txtArea.setText('14.5')
        d.txtConcentrationTime.setText('4.01')
        display = QDialog(d)
        display.update_rational_query = lambda query: None
        b.basin_display_ref = owner = weakref.ref(display)
        b.basin_display_basis = bridge._display_basis(b)
        from caumax_consulta.caumax_bridge import NativeQuery
        from qgis.core import QgsCoordinateReferenceSystem
        b.basin_display_query = display.query = NativeQuery(
            None, 100, 335452., 4661651., QgsCoordinateReferenceSystem('EPSG:25830'),
            'dir.tif', 'mdt.tif', 'cuenca', source_kind='rational', rational_context={'fingerprint': 'test'})
        self.assertTrue(d.txtArea.isReadOnly() and d.txtConcentrationTime.isReadOnly())

        def activate(grid, area, tc):
            display.rational_morphology_input = lambda: (str(grid), grid, area, tc)
            bridge.set_active_basin_resolution(d, str(grid))
            self.app.processEvents()
            b.recalculation_timer.stop()

        activate(25, 12.575625, 3.729999)
        self.assertEqual((self.fields['area'].text(), self.fields['tc'].text()), ('12,58', '3,73'))
        self.assertEqual(float(d.txtArea.text()), 12.575625)
        self.assertEqual(float(d.txtConcentrationTime.text()), 3.729999)
        self.enter('c', '0,51')
        self.enter('tc', '2,96')
        self.enter('area', '17')
        activate(25, 12.575625, 3.729999)
        self.assertEqual(self.edits.result.values['tc'], 2.96)
        self.assertEqual(self.edits.result.values['area'], 17.)
        activate(5, 11., 3.45)
        self.assertEqual(self.edits.result.values['area'], 11.)
        self.assertEqual(self.edits.result.values['tc'], 3.45)
        self.assertEqual(self.edits.result.values['c'], .51)
        bridge._apply_morphology_input(b, display, 'tc_10_85_h', 2.5)
        self.assertEqual(self.edits.result.values['tc'], 2.5)
        activate(500, 14.5, 4.01)
        self.assertEqual((self.fields['area'].text(), self.fields['tc'].text()), ('14,50', '4,01'))
        self.assertEqual(self.edits.result.values['c'], .51)
        bridge._release_basin_display(b, owner)

    def test_edited_frequency_uses_each_pd_and_shared_effective_inputs(self):
        d = self.dialog
        # A small deterministic native calculator with a regional MCO. The
        # secondary fit must not mutate the native dialog or borrow old rain.
        values = {'zone': 21, 'tmco': 3.5, **dict.fromkeys(PERIODS, 1.)}
        namespace = dict(getValueAtPoint=lambda layer, point, field: values[field],
                         ZONES='zones', ZONE_NAME_FIELD='zone', ORDINARY_PEAK_DISCHARGE_FIELD='tmco')
        exec('def factorsFromRainfall(self, pd, threshold, factor): return pd * factor / 24., 0.5',
             namespace)
        d.factorsFromRainfall = MethodType(namespace['factorsFromRainfall'], d)
        d.outletPoint = lambda: (1., 2.)
        d.p0CorrectorsReturnPeriod = list(PERIODS)
        d.getSquaredDiff = MethodType(lambda self: None, d)
        d.setFittedValues = MethodType(lambda self, ts, qs: setattr(self, 'fitted', qs), d)
        d._getInterpolatedFlow = MethodType(lambda self, t: sum(self.fitted[:2]) / 2., d)
        d.basinCalc = SimpleNamespace(rain=dict.fromkeys(PERIODS, 999.))
        rain = dict(zip(PERIODS, (40., 55., 60., 70., 86.81, 102.)))
        self._ready_basin()
        self.binding.precipitation_basis = (self.bridge._display_basis(self.binding), 100)
        self.binding.precipitation_reference = rain
        self.bridge._external_series(self.binding)[2] = 45.
        self.edits._edited('area', '4,5')
        self.edits._edited('pd', '91,25')
        accepted = self.binding.flow_result
        self.assertTrue(accepted['manual_rainfall'])
        self.assertEqual(accepted['inputs']['txtRainfall'], 91.25)
        self.assertEqual(accepted['frequency']['flows'][4], accepted['flow'])

        def q(pd):
            intensity = pd * accepted['inputs']['txtRainfallCorrection'] * 14.77 / 24.
            return .5 * float(f'{intensity:.2f}') * 4.5 * 1.03 / 3.6

        frequency = accepted['frequency']
        self.assertEqual(frequency['external_pd'], [45., None, None, None, 91.25, None])
        self.assertAlmostEqual(frequency['flows'][0], q(45.))
        self.assertAlmostEqual(frequency['flows'][1], q(rain[5]))
        for i, t in enumerate(PERIODS):
            self.assertAlmostEqual(frequency['cedex_flows'][i], q(rain[t]))
        self.bridge._finish_edited_ordinary(self.binding, accepted)
        self.assertEqual(frequency['ordinary_flood']['period'], 3.5)
        # A T2 override alone must not supply a mixed MCO with the T5 raster.
        self.assertEqual(frequency['ordinary_flood'], frequency['cedex_ordinary_flood'])
        self.assertEqual(frequency['cedex_ordinary_flood']['period'], 3.5)
        self.assertAlmostEqual(frequency['cedex_ordinary_flood']['flow'], (q(40.) + q(55.)) / 2)
        self.assertFalse(hasattr(d, 'fitted'))
        self.assertEqual(d.basinCalc.rain, dict.fromkeys(PERIODS, 999.))
        del rain[5]
        self.edits._edited('pd', '94')
        partial = self.binding.flow_result
        self.assertIsNone(partial['frequency']['flows'][1])
        self.assertIsNone(partial['frequency']['cedex_flows'][1])
        self.bridge._finish_edited_ordinary(self.binding, partial)
        self.assertNotIn('ordinary_flood', partial['frequency'])
        self.assertNotIn('cedex_ordinary_flood', partial['frequency'])
        values['zone'] = 72
        self.edits._edited('pd', '95')
        self.assertIsNone(self.binding.flow_result['frequency']['flows'][-1])
        self.assertIsNone(self.binding.flow_result['frequency']['cedex_flows'][-1])

    def test_external_pd_follows_the_outlet_before_the_analysis_opens(self):
        from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
        from test_basin_hydrology_widget import saved_state
        binding, bridge, d = self.binding, self.bridge, self.dialog
        original = dict(zip(PERIODS, [32.8, 42.8, 50.6, 61.07, 77.87, 99.67]))
        d.basinCalc = SimpleNamespace(rain=original.copy())
        self._ready_basin()
        # The same sequence can be entered without ever opening the table.
        self.enter('pd', '86,90')
        d.comboReturnPeriod.setCurrentText('25')
        self.assertNotIn('pd', self.edits.overrides)
        self.enter('pd', '68,40')
        d.comboReturnPeriod.setCurrentText('100')
        self.assertEqual(self.edits.result.values['pd'], 86.9)
        self.assertEqual(bridge._external_series(binding), {100: 86.9, 25: 68.4})
        expected = dict(original)
        expected.update({25: 68.4, 100: 86.9})
        self.assertEqual(bridge._study_rainfall(binding), expected)
        self.assertEqual(d.basinCalc.rain, original)
        # Custom periods use the edited anchors too.
        d.comboReturnPeriod.setCurrentText('50')
        self.assertAlmostEqual(bridge._interpolated_rainfall(50, bridge._study_rainfall(binding)), 77.65)
        panel = BasinHydrologyWidget()
        self.addCleanup(panel.deleteLater)
        panel.restore(saved_state(tuple(original.values())))
        display = SimpleNamespace(basin_hydrology_widget=panel,
                                  _rational_precipitation_state=panel.snapshot)
        bridge._sync_external_series(binding, display)
        self.assertEqual(bridge._study_rainfall(binding), expected)
        self.assertEqual(panel.snapshot()['rainfall_overrides'], {'25': 68.4, '100': 86.9})
        self.assertEqual(panel.rainfall_table.item(4, 1).text(), '77,87')
        self.assertEqual(panel.rainfall_table.item(4, 4).text(), '86,90')
        # A new closing point does not inherit these entries.
        binding.basin_stamp = (1, 2, 3, 339000., 4661651., 3e6)
        self.assertEqual(bridge._external_series(binding), {})
        self.assertIsNone(bridge._study_rainfall(binding))

    def test_clearing_form_pd_after_analysis_closes_restores_that_basins_cedex(self):
        from qgis.PyQt.QtWidgets import QDialog
        from caumax_consulta.basin_dialog import BasinDialog
        from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
        from test_basin_hydrology_widget import saved_state
        b, bridge, d = self.binding, self.bridge, self.dialog
        self._ready_basin()
        # A refined analysis has a different CEDEX mean than the original native basin.
        d.basinCalc = SimpleNamespace(rain=dict.fromkeys(PERIODS, 86.81))
        d.txtRainfall.textChanged.connect(
            lambda text: d.txtCorrectedRainfall.setText(f'{float(text) * .97:.2f}' if text else ''))
        display = QDialog(d)
        b.basin_display_ref = owner = weakref.ref(display)
        b.basin_display_basis = bridge._display_basis(b)
        b.basin_display_query = display.query = SimpleNamespace(
            x=335452., y=4661651., source_kind='rational', rational_context={'fingerprint': 'test'})
        panel = display.basin_hydrology_widget = BasinHydrologyWidget(display)
        panel.restore(saved_state((32.8, 42.8, 50.6, 61.07, 77.8734, 99.67)))
        panel._edit_rainfall({25: 68.4, 100: 91.25})
        display._rational_precipitation_state = panel.snapshot
        display.rational_precipitation_input = MethodType(BasinDialog.rational_precipitation_input, display)
        display.rational_precipitation_series = MethodType(BasinDialog.rational_precipitation_series, display)
        display.update_rational_query = lambda query: None
        self.assertTrue(bridge._apply_linked_precipitation(b, owner, schedule=False))
        bridge._release_basin_display(b, owner)
        self.assertEqual(self.fields['pd'].text(), '91,25')
        b.recalculation_timer.stop()
        self.enter('pd')
        self.assertEqual(bridge._external_series(b), {25: 68.4})
        self.assertEqual(float(d.txtRainfall.text()), 77.8734)
        self.assertEqual(self.fields['pd'].text(), '77,87')
        self.assertEqual(d.txtCorrectedRainfall.text(), '75.54')
        self.assertEqual(b.precipitation_series, bridge._study_rainfall(b))
        self.assertTrue(b.recalculation_timer.isActive())
        self.assertFalse(d.txtResultFlow.text())
        self.enter('pd', '98,95')
        self.enter('pd')
        self.assertEqual(float(d.txtRainfall.text()), 77.8734)
        self.assertEqual(d.basinCalc.rain[100], 86.81)
        d.comboReturnPeriod.setCurrentText('25')
        self.assertEqual(self.edits.result.values['pd'], 68.4)
        self.enter('pd')
        self.assertEqual(float(d.txtRainfall.text()), 61.07)
        self.assertEqual(bridge._external_series(b), {})

    def test_table_edit_replaces_only_the_corresponding_pd_override(self):
        self.edits._edited('pd', '91,25')
        self.edits._edited('area', '4,5')
        owner = self.binding.basin_display_ref
        self.bridge._rainfall_edited(self.binding, owner, {2: 40})
        self.assertIn('pd', self.edits.overrides)
        self.bridge._rainfall_edited(self.binding, owner, {self.edits.result.period: 88.25})
        self.assertNotIn('pd', self.edits.overrides)
        self.assertIn('area', self.edits.overrides)

    def test_automatic_rain_transfer_is_not_a_manual_override(self):
        d = self.dialog
        d.txtRainfall.hasBeenEdited = True
        self.bridge._remember_morphology_input(self.binding, 'txtRainfall')
        accepted = {}
        self.bridge._capture_flow_inputs(self.binding, accepted)
        self.assertIn('txtRainfall', accepted['input_edits'])
        self.assertFalse(accepted['manual_rainfall'])
        self.edits._edited('pd', d.txtRainfall.text())
        self.bridge._capture_flow_inputs(self.binding, accepted)
        self.assertTrue(accepted['manual_rainfall'])
        self.edits._edited('pd', '')
        self.bridge._capture_flow_inputs(self.binding, accepted)
        self.assertFalse(accepted['manual_rainfall'])

    def test_partial_inputs_no_terrain_or_coordinates_required(self):
        d = self.dialog
        d.txtX.clear()
        d.txtY.clear()
        for name in ROWS.values():
            if name != 'txtClimateChangeCcc':
                getattr(d, name).clear()
        for key, text in [('area', '3'), ('c', '0,5'), ('intensity', '20')]:
            self.enter(key, text)
        self.assertFalse(d.txtResultFlow.text())
        self.enter('kt', '1,2')
        self.assertEqual(d.txtResultFlow.text(), '10.00')
        self.enter('area', '51')
        self.assertFalse(d.txtResultFlow.text())
        self.enter('area', '3')
        self.assertEqual(d.txtResultFlow.text(), '10.00')
