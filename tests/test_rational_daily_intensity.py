"""Id is a read-only view; CAUMAX keeps Fa for formulas and persistence."""
import json
import math
import os
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QRect, Qt
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QDialog, QLineEdit
from qgis.core import QgsApplication

from caumax_consulta.basin_archive import _native_values
from caumax_consulta.native_decimal import DECIMAL_FIELDS, RationalDecimalPresentation
from caumax_consulta.native_dialog_resize import keep_rational_dialog_native
from caumax_consulta.project_native_restore import _restore_effective_inputs
from caumax_consulta.rational_basin import capture_effective_input_edits, capture_effective_inputs
from caumax_consulta.rational_frequency import PERIODS, capture_frequency
from caumax_consulta.rational_value_styles import apply_rational_value_styles
from test_rational_dialog_layout import native_fixture


# capture_frequency deliberately uses the native formula's module to resolve
# its raster sampler. This spy verifies the Fa argument without reading maps.
ZONES = 'daily-intensity-test-zones'
ZONE_NAME_FIELD = 'zone'


def getValueAtPoint(_layer, _point, field):
    return 21 if field == ZONE_NAME_FIELD else 1.0


def _record_native_factor(self, _rainfall, _p0, factor):
    self.recorded_factors.append(factor)
    return factor, 1.0


class RationalDailyIntensityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.previous_font = self.app.font()
        self.app.setFont(QFont('DejaVu Sans', 9))
        self.dialog = native_fixture()
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        for name, value in {
            'txtArea': '45.500', 'txtConcentrationTime': '6.560',
            'txtRainfall': '71.85', 'txtRainfallCorrection': '0.89',
            'txtCorrectedRainfall': '63.91', 'txtIntensityFactor': '3.00',
            'txtI1Id': '10.00', 'txtIntensity': '7.99',
        }.items():
            getattr(self.dialog, name).setText(value)
        for name in DECIMAL_FIELDS:
            getattr(self.dialog, name).hasBeenEdited = False
        self.original_label = self.dialog.label_13.text()
        self.source = self.dialog.txtCorrectedRainfall
        self.factor = self.dialog.txtIntensityFactor
        self.source_connections_before = self.source.receivers(self.source.textChanged)
        self.presentation = RationalDecimalPresentation(self.dialog)
        self.styles = apply_rational_value_styles(self.dialog)
        self.layout_controller = None
        self.dialog.show()
        self.flush()

    def tearDown(self):
        if self.styles is not None:
            self.styles.dispose()
        if self.presentation is not None:
            self.presentation.dispose()
        if self.layout_controller is not None:
            self.layout_controller.dispose()
        self.dialog.close()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()
        self.app.setFont(self.previous_font)

    def flush(self):
        for _ in range(5):
            self.app.processEvents()

    def editor(self):
        return self.factor.findChild(QLineEdit, 'hidrocaumax_decimal_txtIntensityFactor')

    def test_daily_value_and_caption_leave_native_factor_and_intensity_intact(self):
        writes = QSignalSpy(self.factor.textChanged)
        native_before = {name: getattr(self.dialog, name).text() for name in DECIMAL_FIELDS}
        self.presentation.sync()
        self.styles.sync()
        self.assertEqual(self.dialog.label_13.text(), 'Intensidad diaria: Id-T (mm/h)')
        self.assertEqual(self.editor().text(), '2,66')
        self.assertTrue(self.editor().isReadOnly())
        self.assertTrue(self.factor.isReadOnly())
        self.assertEqual(self.factor.text(), '3.00')
        # This is the original CAUMAX formula reading its real controls, not
        # the two-decimal Id presentation. It must still give 7.99, not 7.08.
        intensity = float(self.source.text()) / 24 * float(self.factor.text())
        self.assertAlmostEqual(intensity, 7.98875)
        self.assertEqual(f'{intensity:.2f}', '7.99')
        self.assertEqual(self.dialog.txtIntensity.text(), '7.99')
        self.assertEqual(native_before, {name: getattr(self.dialog, name).text() for name in DECIMAL_FIELDS})
        self.assertFalse(self.factor.hasBeenEdited)
        self.assertEqual(len(writes), 0)

    def test_interpolated_rain_displays_corrected_daily_and_storm_intensity_without_native_writes(self):
        dialog = self.dialog
        dialog.txtRainfall.clear()
        self.source.clear()
        dialog.txtIntensity.clear()
        dialog.txtRainfallCorrection.setText('0.92')
        self.factor.setText('4.45')
        native_before = {name: getattr(dialog, name).text() for name in DECIMAL_FIELDS}
        writes = [QSignalSpy(getattr(dialog, name).textChanged)
                  for name in ('txtRainfall', 'txtCorrectedRainfall', 'txtIntensityFactor', 'txtIntensity')]
        self.presentation.set_consulted_rainfall(58.86)

        def editor(name):
            return getattr(dialog, name).findChild(QLineEdit, 'hidrocaumax_decimal_' + name)

        expected = {'txtRainfall': '58,86', 'txtCorrectedRainfall': '54,15',
                    'txtIntensityFactor': '2,26', 'txtIntensity': '10,04'}
        for name, value in expected.items():
            self.assertEqual(editor(name).text(), value)
            self.assertTrue(editor(name).isReadOnly())
        self.assertEqual(native_before, {name: getattr(dialog, name).text() for name in DECIMAL_FIELDS})
        self.assertTrue(all(len(spy) == 0 for spy in writes))
        self.factor.setText('3')
        self.assertEqual(editor('txtIntensity').text(), '6,77')
        dialog.txtRainfallCorrection.setText('1')
        self.assertEqual(editor('txtCorrectedRainfall').text(), '58,86')
        self.assertEqual(editor('txtIntensity').text(), '7,36')
        self.presentation._climate_factor = lambda: 1.2
        self.presentation.sync()
        self.assertEqual(editor('txtCorrectedRainfall').text(), '70,63')
        self.assertEqual(editor('txtIntensity').text(), '8,83')
        self.presentation.set_consulted_rainfall(None)
        for name in expected:
            self.assertEqual(editor(name).text(), '')

    def test_interpolated_period_displays_ft_threshold_and_runoff_without_changing_q(self):
        dialog = self.dialog
        dialog.p0CorrectorsReturnPeriod = list(PERIODS)
        dialog.outletPoint = lambda: (1., 2.)
        dialog.factorsFromRainfall = MethodType(_record_native_factor, dialog)
        regional = {25: 1.17, 100: 1.44}
        dialog.txtRainfallCorrection.setText('0.89')
        dialog.txtP0.setText('18.22')
        dialog.txtP0Corrector.setText('0.70')
        dialog.txtRainfall.clear()
        for name in ('txtCorrectedRainfall', 'txtIntensity', 'txtCFactor',
                     'txtP0CorrectorReturnPeriod', 'txtCorrectedP0'):
            getattr(dialog, name).clear()
        dialog.txtResultFlow.setText('34.83')
        dialog.txtResultReturnPeriod.setText('30')
        native_before = {name: getattr(dialog, name).text() for name in DECIMAL_FIELDS}
        writes = [QSignalSpy(getattr(dialog, name).textChanged)
                  for name in DECIMAL_FIELDS]

        def editor(name):
            return getattr(dialog, name).findChild(QLineEdit, 'hidrocaumax_decimal_' + name)

        def sample(_layer, _point, field):
            return 21 if field == ZONE_NAME_FIELD else regional.get(field)

        with patch.dict(_record_native_factor.__globals__, {'getValueAtPoint': sample}):
            self.presentation.set_consulted_rainfall(58.86, period=30)
            ft = 1.17 + .27 * math.log(30/25) / math.log(100/25)
            threshold = 18.22 * .70 * ft
            ratio = 58.86 * .89 / threshold
            runoff = (ratio - 1) * (ratio + 23) / (ratio + 11)**2
            for name, value in (('txtP0CorrectorReturnPeriod', ft),
                                ('txtCorrectedP0', threshold), ('txtCFactor', runoff)):
                self.assertEqual(editor(name).text(), f'{value:.2f}'.replace('.', ','))
                self.assertTrue(editor(name).isReadOnly())
            self.assertEqual(native_before, {name: getattr(dialog, name).text() for name in DECIMAL_FIELDS})
            self.assertTrue(all(len(spy) == 0 for spy in writes))
            # Editing Po or its regional multiplier refreshes the estimates.
            dialog.txtP0.setText('23.50')
            dialog.txtP0Corrector.setText('0.80')
            threshold = 23.50 * .80 * ft
            self.assertEqual(editor('txtCorrectedP0').text(), f'{threshold:.2f}'.replace('.', ','))
            dialog.txtP0.setText('1000')
            self.assertEqual(editor('txtCFactor').text(), '0,00')
            # No stale regional factor survives a missing support value.
            regional.pop(100)
            self.presentation.set_consulted_rainfall(58.86, period=30)
            for name in ('txtP0CorrectorReturnPeriod', 'txtCorrectedP0', 'txtCFactor'):
                self.assertEqual(editor(name).text(), '')
        self.presentation.set_consulted_rainfall(None)
        dialog.txtP0CorrectorReturnPeriod.setText('1.44')
        dialog.txtCorrectedP0.setText('20.98')
        dialog.txtCFactor.setText('0.32')
        self.assertEqual(editor('txtP0CorrectorReturnPeriod').text(), '1,44')
        self.assertEqual(editor('txtCorrectedP0').text(), '20,98')
        self.assertEqual(editor('txtCFactor').text(), '0,32')
        self.assertEqual(dialog.txtResultFlow.text(), '34.83')
        self.assertEqual(dialog.txtResultReturnPeriod.text(), '30')

    def test_corrected_precipitation_changes_immediately_include_valid_zero(self):
        writes = QSignalSpy(self.factor.textChanged)
        for source, expected in (('48', '2,00'), ('71.8512345678901', '2,99'),
                                 ('0', '0,00'), ('-0.0', '0,00'), ('63.91', '2,66')):
            with self.subTest(source=source):
                self.source.setText(source)
                self.assertEqual(self.editor().text(), expected)
                self.assertEqual(self.factor.text(), '3.00')
        self.assertEqual(len(writes), 0)

    def test_empty_invalid_negative_and_nonfinite_source_clear_previous_value(self):
        for invalid in ('', ' ', 'no disponible', 'nan', 'inf', '-inf', '1e999', '-0.01'):
            with self.subTest(source=invalid):
                self.source.setText('63.91')
                self.assertEqual(self.editor().text(), '2,66')
                self.source.setText(invalid)
                self.assertEqual(self.editor().text(), '')
                self.presentation.sync()
                self.assertEqual(self.editor().text(), '')
                self.assertEqual(self.factor.text(), '3.00')

    def test_blocked_native_writes_are_refreshed_by_existing_sync(self):
        for field, text in ((self.source, '72.24'), (self.factor, '4.75')):
            old = field.blockSignals(True)
            field.setText(text)
            field.blockSignals(old)
        self.assertEqual(self.editor().text(), '2,66')
        self.presentation.sync()
        self.assertEqual(self.editor().text(), '3,01')
        self.assertEqual(self.factor.text(), '4.75')
        self.assertFalse(self.factor.hasBeenEdited)

    def test_keyboard_and_programmatic_editor_writes_cannot_edit_fa_or_k_mode(self):
        native_writes = []

        def native_manual_edit(text):
            native_writes.append(text)
            self.factor.hasBeenEdited = True
            self.dialog.txtI1Id.setEnabled(False)

        self.factor.textChanged.connect(native_manual_edit)
        editor = self.editor()
        editor.setFocus()
        editor.selectAll()
        QTest.keyClicks(editor, '9,99')
        editor.setText('17,25')
        self.presentation.sync()
        self.assertEqual(editor.text(), '2,66')
        self.assertEqual(self.factor.text(), '3.00')
        self.assertFalse(self.factor.hasBeenEdited)
        self.assertTrue(self.dialog.txtI1Id.isEnabled())
        self.assertEqual(native_writes, [])
        for enabled in (False, True):
            self.factor.setEnabled(enabled)
            self.presentation.sync()
            self.assertTrue(editor.isReadOnly())
        self.assertTrue(self.factor.isReadOnly())

    def test_frequency_curve_passes_native_fa_to_all_six_native_anchors(self):
        dialog = self.dialog
        dialog.recorded_factors = []
        dialog.factorsFromRainfall = MethodType(_record_native_factor, dialog)
        dialog.getFlow = lambda runoff, intensity: runoff * intensity
        dialog.outletPoint = lambda: (402979.28558904, 4696700.28308305)
        dialog.p0CorrectorsReturnPeriod = list(PERIODS)
        dialog.basinCalc = SimpleNamespace(rain={period: 71.85 for period in PERIODS})
        event = dict(completed=True, accepted_period=100., accepted_flow=25.08,
                     flow_writes=[dialog.txtResultFlow.text()],
                     period_writes=[dialog.txtResultReturnPeriod.text()])
        curve = capture_frequency(dialog, event)
        self.assertIsNotNone(curve)
        self.assertEqual(dialog.recorded_factors, [3.] * 6)
        self.assertEqual(curve.accepted_flow, 25.08)
        self.assertEqual(self.editor().text(), '2,66')
        self.assertEqual(self.factor.text(), '3.00')

    def test_archived_inputs_and_quiet_restore_preserve_fa_and_manual_flags(self):
        captured = capture_effective_inputs(self.dialog)
        self.assertEqual(captured['txtIntensityFactor'], 3.)
        self.assertNotIn('txtIntensityFactor', capture_effective_input_edits(self.dialog))
        self.assertEqual(_native_values(self.dialog)['txtIntensityFactor'], '3.00')
        captured['txtIntensityFactor'] = 4.25
        captured['txtCorrectedRainfall'] = 48.
        restored = json.loads(json.dumps(dict(inputs=captured, input_edits=['txtIntensityFactor'])))
        writes = QSignalSpy(self.factor.textChanged)
        _restore_effective_inputs(self.dialog, restored)
        self.presentation.sync()
        self.assertEqual(self.factor.text(), '4.25')
        self.assertTrue(self.factor.hasBeenEdited)
        self.assertEqual(self.editor().text(), '2,00')
        self.assertTrue(self.editor().isReadOnly())
        self.assertEqual(len(writes), 0)
        self.assertEqual(capture_effective_inputs(self.dialog), captured)
        self.assertEqual(_native_values(self.dialog)['txtIntensityFactor'], '4.25')

    def test_dispose_restores_label_native_editability_and_disconnects_source(self):
        self.factor.hasBeenEdited = True
        self.styles.dispose()
        self.presentation.dispose()
        self.assertEqual(self.dialog.label_13.text(), self.original_label)
        self.assertEqual(self.factor.text(), '3.00')
        self.assertFalse(self.factor.isReadOnly())
        self.assertTrue(self.factor.hasBeenEdited)
        self.assertIsNone(self.editor())
        self.assertEqual(self.source.receivers(self.source.textChanged), self.source_connections_before)
        self.source.setText('144')
        self.assertEqual(self.factor.text(), '3.00')
        # Reattachment must install one editor and one fresh source listener.
        self.presentation = RationalDecimalPresentation(self.dialog)
        self.styles = apply_rational_value_styles(self.dialog)
        self.assertEqual(self.editor().text(), '6,00')
        self.assertEqual(len(self.factor.findChildren(QLineEdit, 'hidrocaumax_decimal_txtIntensityFactor')), 1)

    def test_new_caption_keeps_native_size_and_row_geometry(self):
        self.layout_controller = keep_rational_dialog_native(self.dialog)
        self.flush()
        # Compare only this new label against the same form with its other
        # established HidroCAUMAX styles already applied.
        self.dialog.label_13.setText(self.original_label)
        self.layout_controller.fit()
        self.flush()
        self.assertEqual(self.dialog.label_13.text(), self.original_label)
        size = self.dialog.size()
        names = ('label_13', 'txtIntensityFactor', 'txtRainfall',
                 'txtP0Corrector', 'btnRecommendedValues', 'btnCalculate')
        positions = {name: QRect(getattr(self.dialog, name).geometry()) for name in names}
        self.styles.sync()
        self.layout_controller.fit()
        self.flush()
        self.assertEqual(self.dialog.label_13.text(), 'Intensidad diaria: Id-T (mm/h)')
        self.assertEqual(self.dialog.size(), size)
        self.assertLess(self.dialog.minimumHeight(), self.dialog.maximumHeight())
        self.assertEqual(positions, {name: getattr(self.dialog, name).geometry() for name in names})

    def test_older_native_dialog_without_corrected_rainfall_keeps_editable_fa(self):
        dialog = QDialog()
        dialog.txtIntensityFactor = QLineEdit('3.00', dialog)
        dialog.txtIntensityFactor.setObjectName('txtIntensityFactor')
        presentation = RationalDecimalPresentation(dialog)
        try:
            editor = dialog.txtIntensityFactor.findChild(QLineEdit, 'hidrocaumax_decimal_txtIntensityFactor')
            self.assertFalse(editor.isReadOnly())
            self.assertEqual(editor.text(), '3,00')
            editor.setText('4,25')
            self.assertEqual(dialog.txtIntensityFactor.text(), '4.25')
        finally:
            presentation.dispose()
            sip.delete(dialog)


if __name__ == '__main__':
    unittest.main()
