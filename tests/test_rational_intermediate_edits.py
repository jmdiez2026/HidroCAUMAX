"""Edits on the normal Método racional panel, using real Qt input events."""
import os
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QSignalBlocker
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

from caumax_consulta.rational_basin import capture_effective_inputs, capture_effective_input_edits
from caumax_consulta.rational_layers_bridge import RationalLayersBridge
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
