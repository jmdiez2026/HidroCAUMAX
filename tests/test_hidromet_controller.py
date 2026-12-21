"""Station rainfall on the normal (non-manual) Método racional panel."""
from pathlib import Path
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtGui import QIcon, QIntValidator
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QMessageBox

from caumax_consulta.hidromet_dialog import HidrometDialog
from caumax_consulta.hidromet_controller import install_hidromet
from caumax_consulta.hidromet_rainfall import load_package, quantiles
from caumax_consulta.rational_basin import capture_effective_inputs
from caumax_consulta.rational_frequency import PERIODS
from caumax_consulta.rational_precipitation_link import LOGO_PATH
from caumax_consulta.rational_storm_inputs import read_native_storm_inputs
import test_rational_intermediate_edits as fixtures


FILE = Path(__file__).parent / 'fixtures' / 'hidromet.hidromet'


class HidrometFormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.RationalIntermediateEditsTests.setUpClass()

    def setUp(self):
        self.fx = fixtures.RationalIntermediateEditsTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.d, self.b = self.fx.dialog, self.fx.binding
        self.package = load_package(FILE)

    def choose(self, choice):
        def answer():
            selector = QApplication.activeModalWidget()
            if isinstance(selector, HidrometDialog) and choice:
                selector.options[choice].click()
                selector.apply.click()
            elif selector:
                selector.reject()

        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(FILE), '')):
            QTimer.singleShot(0, answer)
            self.b.hidromet.button.click()
        self.fx.app.setActiveWindow(self.d)  # Simulate closing a modal on the offscreen platform.
        self.fx.app.processEvents()

    def test_import_button_uses_the_official_hidromet_logo(self):
        button = self.b.hidromet.button
        self.assertEqual(button.text(), 'HidroMET')
        self.assertFalse(button.icon().isNull())
        size = button.iconSize()
        self.assertEqual(button.icon().pixmap(size).toImage(),
                         QIcon(str(LOGO_PATH)).pixmap(size).toImage())

    def test_six_choices_formulas_and_cedex(self):
        self.assertTrue(self.b.hidromet.button.isVisible())
        self.assertIn('[CEDEX]', self.d.labelRainfall.text())
        self.fx._ready_basin()
        for choice, value in quantiles(self.package, 100).items():
            self.choose(choice)
            self.assertIn('[HidroMET]', self.d.labelRainfall.text())
            self.assertAlmostEqual(self.fx.edits.result.values['pd'], value)
            self.assertNotIn('pd', self.fx.edits.overrides)
            inputs = capture_effective_inputs(self.d)
            self.assertAlmostEqual(inputs['txtRainfall'], value)
            self.assertAlmostEqual(inputs['txtCorrectedRainfall'], value * .97)
            self.assertAlmostEqual(self.b.flow_result['inputs']['txtRainfall'], value)
            self.assertAlmostEqual(read_native_storm_inputs(self.d)['daily_intensity_mm_h'], value*.97/24.)
            self.assertEqual(self.d.txtRainfall.text(), '86.81')
        self.choose('cedex')
        self.assertIn('[CEDEX]', self.d.labelRainfall.text())
        self.assertEqual(self.fx.fields['pd'].text(), '86,81')
        self.assertFalse(self.fx.edits.active)

    def test_change_period_direct_quantile_manual_edit_and_clear(self):
        self.fx._ready_basin()
        self.fx.enter('pd', '98,21')
        self.choose('mean')
        self.fx.enter('pd', '105,78')
        self.assertEqual(self.d._hidrocaumax_hidromet['manual'], 105.78)
        self.assertEqual(self.fx.bridge._external_series(self.b), {100: 98.21})
        self.assertEqual(self.fx.bridge._study_rainfall(self.b)[100], 105.78)
        self.d.comboReturnPeriod.setCurrentText('37.5')
        self.assertIsNone(self.d._hidrocaumax_hidromet['manual'])
        self.assertEqual(self.d._hidrocaumax_hidromet['period'], 37.5)
        expected = quantiles(self.package, 37.5)['mean']
        self.assertAlmostEqual(self.fx.edits.result.values['pd'], expected)
        self.fx.enter('pd', '95,304')
        self.assertEqual(self.fx.edits.result.values['pd'], 95.304)
        self.fx.enter('pd')
        self.assertAlmostEqual(self.fx.edits.result.values['pd'], expected)
        self.fx.enter('ccc', '10')
        self.assertAlmostEqual(self.fx.edits.result.values['corrected'], expected * .97 * 1.10)
        self.assertEqual(self.fx.bridge._study_rainfall(self.b),
                         {t: quantiles(self.package, t)['mean'] for t in PERIODS})
        self.d.comboReturnPeriod.setCurrentText('100')
        self.choose('cedex')
        self.assertAlmostEqual(self.fx.edits.result.values['pd'], 98.21)

    def test_cancel_invalid_file_and_mco(self):
        self.choose(None)
        self.assertFalse(self.fx.edits.active)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(FILE.parent), '')), \
                patch.object(QMessageBox, 'warning') as warning:
            self.b.hidromet.button.click()
            warning.assert_called_once()
        self.assertFalse(self.fx.edits.active)
        self.choose('log_pearson_iii')
        state = self.d._hidrocaumax_hidromet
        self.choose(None)
        self.assertIs(self.d._hidrocaumax_hidromet, state)
        self.d.chkOrdinaryMaxFlood.setChecked(True)
        self.assertFalse(self.fx.edits.active)
        self.assertIsNone(self.fx.edits.result)
        self.assertIn('[CEDEX]', self.d.labelRainfall.text())
        self.d.chkOrdinaryMaxFlood.setChecked(False)
        self.assertTrue(self.fx.edits.active)
        self.assertIn('[HidroMET]', self.d.labelRainfall.text())

    def test_native_integer_validator_accepts_decimal_comma_and_is_restored(self):
        native = fixtures.native_fixture()
        self.addCleanup(native.deleteLater)
        combo = native.comboReturnPeriod
        original = QIntValidator(1, 500, combo)
        combo.setValidator(original)
        controller = install_hidromet(native, None, None)
        combo.lineEdit().selectAll()
        QTest.keyClicks(combo.lineEdit(), '37,5')
        self.assertEqual(combo.currentText(), '37.5')
        controller.dispose()
        self.assertIs(combo.validator(), original)
