"""Meaningful presentation checks on native fields and decimal overlays."""

import unittest

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPalette
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDialog, QLabel, QLineEdit, QVBoxLayout

from caumax_consulta.native_decimal import DECIMAL_FIELDS, RationalDecimalPresentation
from caumax_consulta.rational_value_styles import FINAL_FIELDS, apply_rational_value_styles
import test_rational_layers_bridge as fixtures


class RationalValueStylesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.RationalLayersBridgeTests.setUpClass()
        cls.app = fixtures.RationalLayersBridgeTests.app

    def setUp(self):
        self.dialog = QDialog()
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        layout = QVBoxLayout(self.dialog)
        for name in (*DECIMAL_FIELDS, 'txtClimateChangeCcc', 'txtComputedRainfall'):
            field = QLineEdit('1.00', self.dialog)
            field.setObjectName(name)
            field.setStyleSheet('color: black;')
            field.hasBeenEdited = False
            layout.addWidget(field)
            setattr(self.dialog, name, field)
        for name, title in (('label_2', 'Área (A) (km²)'),
                            ('labelIntensity', 'Intensidad (I) (mm/h)'),
                            ('labelCFactor', 'Coeficiente de escorrentía (C)'),
                            ('label_17', 'Coeficiente de uniformidad (K)'),
                            ('label_20', 'Coeficiente corrector de P0'),
                            ('label_21', 'P0 corregido (mm)'),
                            ('labelClimateChangeCcc', 'Cambio climático'),
                            ('labelComputedRainfall', 'Precipitación de cálculo'),
                            ('label_8', 'Distancia al punto más alejado'),
                            ('label_3', 'X')):
            label = QLabel(title, self.dialog)
            label.setObjectName(name)
            label.setStyleSheet('color: #173D52;')
            layout.addWidget(label)
            setattr(self.dialog, name, label)
        self.dialog.comboReturnPeriod = QComboBox(self.dialog)
        self.dialog.comboReturnPeriod.addItems(['25', '100', '150'])
        self.dialog.comboReturnPeriod.setCurrentText('100')
        self.dialog.chkOrdinaryMaxFlood = QCheckBox(self.dialog)
        self.dialog.txtP0.setText('12.00')
        self.dialog.txtP0Corrector.setText('0.70')
        self.dialog.txtP0CorrectorReturnPeriod.setText('1.44')
        self.dialog.txtCorrectedP0.setText('12.10')
        for name in ('txtIntensity', 'txtCFactor', 'txtUniformity', 'txtCorrectedP0'):
            getattr(self.dialog, name).setEnabled(False)
        self.presentation = RationalDecimalPresentation(self.dialog)
        self.controller = apply_rational_value_styles(self.dialog)
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.controller.dispose()
        self.presentation.dispose()
        self.dialog.close()
        self.dialog.deleteLater()
        self.app.processEvents()

    def editor(self, name):
        return getattr(self.dialog, name).findChild(QLineEdit, 'hidrocaumax_decimal_' + name)

    def test_exact_four_final_values_are_bold_including_disabled_overlays(self):
        values = {name: getattr(self.dialog, name).text() for name in DECIMAL_FIELDS}
        for name in DECIMAL_FIELDS:
            with self.subTest(field=name):
                field = getattr(self.dialog, name)
                self.assertEqual(field.font().bold(), name in FINAL_FIELDS)
                self.assertEqual(self.editor(name).font().bold(), name in FINAL_FIELDS)
                for widget in (field, self.editor(name)):
                    self.assertEqual(widget.palette().color(QPalette.Text).name(), '#000000')
                self.assertFalse(field.hasBeenEdited)
        for label in self.dialog.findChildren(QLabel):
            self.assertFalse(label.font().bold())
            self.assertEqual(label.palette().color(QPalette.WindowText).name(),
                             '#c00000' if label.objectName() == 'labelClimateChangeCcc' else '#000000')
        for name in ('txtClimateChangeCcc', 'txtComputedRainfall'):
            self.assertFalse(getattr(self.dialog, name).font().bold())
        self.assertEqual(self.dialog.label_20.text(), 'Coeficiente corrector Po por Región: βm (adim.)')
        self.assertEqual(self.dialog.label_17.text(), 'Coeficiente de uniformidad: Kt (adim.)')
        self.assertEqual(values, {name: getattr(self.dialog, name).text() for name in DECIMAL_FIELDS})

    def test_native_manual_red_style_cannot_override_black_or_area_bold(self):
        field = self.dialog.txtP0Corrector
        field.setText('0.82')
        field.hasBeenEdited = True
        field.setStyleSheet('color: red;')  # Original CAUMAX manual-edit marker.
        self.assertEqual(field.palette().color(QPalette.Text).name(), '#000000')
        self.assertEqual(self.editor('txtP0Corrector').palette().color(QPalette.Text).name(), '#000000')
        self.assertTrue(field.hasBeenEdited)
        self.assertEqual(field.text(), '0.82')
        self.dialog.txtArea.setStyleSheet('color: red; font-weight: normal;')
        self.assertTrue(self.dialog.txtArea.font().bold())
        self.assertTrue(self.editor('txtArea').font().bold())
        self.assertEqual(self.dialog.txtArea.palette().color(QPalette.Text).name(), '#000000')
        self.assertFalse(self.dialog.label_2.font().bold())

    def test_corrected_p0_follows_native_result_signals_and_keeps_reference_immutable(self):
        self.controller.accept_native_reference(identity='basin', p0=12., mean_corrector=.70,
                                                period=100., period_corrector=1.44)
        self.assertEqual(self.controller.corrected_p0_reference, 12.10)
        self.dialog.txtP0.setText('24.19')
        self.dialog.txtP0Corrector.setText('0.82')
        self.assertEqual(self.controller.corrected_p0_reference, 12.10)
        self.dialog.txtCorrectedP0.setText('28.56')
        for field in (self.dialog.txtCorrectedP0, self.editor('txtCorrectedP0')):
            self.assertEqual(field.palette().color(QPalette.Disabled, QPalette.Text).name(), '#000000')
            self.assertFalse(field.font().bold())
        self.assertEqual(self.dialog.label_21.palette().color(QPalette.WindowText).name(), '#000000')
        self.assertFalse(self.dialog.label_21.font().bold())
        self.dialog.txtCorrectedP0.setText('12.10')
        self.assertNotIn('color: red;', self.dialog.txtCorrectedP0.styleSheet())
        self.assertNotIn('color: red;', self.dialog.label_21.styleSheet())

    def test_period_changes_require_the_corresponding_native_correction(self):
        self.controller.accept_native_reference(identity='basin', p0=12., mean_corrector=.70,
                                                period=100., period_corrector=1.44)
        self.dialog.txtP0Corrector.setText('0.85')
        self.dialog.comboReturnPeriod.setCurrentText('25')
        self.assertIsNone(self.controller.corrected_p0_reference)
        self.controller.accept_native_reference(identity='basin', p0=12., period=25., period_corrector=1.20)
        self.assertEqual(self.controller.corrected_p0_reference, 10.08)
        self.dialog.txtCorrectedP0.setText('10.08')
        self.assertNotIn('color: red;', self.dialog.label_21.styleSheet())
        self.dialog.chkOrdinaryMaxFlood.setChecked(True)
        self.assertIsNone(self.controller.corrected_p0_reference)
        self.dialog.chkOrdinaryMaxFlood.setChecked(False)
        self.assertEqual(self.controller.corrected_p0_reference, 10.08)
        self.dialog.comboReturnPeriod.setCurrentText('150')
        self.assertIsNone(self.controller.corrected_p0_reference)

    def test_dispose_restores_labels_and_owned_styles_without_changing_values(self):
        self.dialog.txtP0Corrector.setText('0.82')
        self.dialog.txtP0Corrector.hasBeenEdited = True
        self.dialog.txtP0Corrector.setStyleSheet('color: red;')
        self.controller.set_corrected_p0_reference(9.)
        self.controller.dispose()
        self.assertEqual(self.dialog.label_20.text(), 'Coeficiente corrector de P0')
        self.assertEqual(self.dialog.label_17.text(), 'Coeficiente de uniformidad (K)')
        for label in self.dialog.findChildren(QLabel):
            self.assertEqual(label.styleSheet(), 'color: #173D52;')
        self.assertEqual(self.dialog.txtP0Corrector.styleSheet(), 'color: red;')
        self.assertEqual(self.dialog.txtP0Corrector.text(), '0.82')
        self.assertTrue(self.dialog.txtP0Corrector.hasBeenEdited)
        for name in DECIMAL_FIELDS:
            self.assertNotIn('HidroCAUMAX rational values', getattr(self.dialog, name).styleSheet())
            self.assertFalse(getattr(self.dialog, name).font().bold())
        self.assertNotIn('color: red;', self.dialog.txtCorrectedP0.styleSheet())
        self.assertNotIn('color: red;', self.dialog.label_21.styleSheet())


    def test_caption_color_and_four_bold_values_survive_native_theme_and_disabled_changes(self):
        for name in ('label_2', 'label_8', 'label_21', 'labelClimateChangeCcc', 'labelComputedRainfall'):
            label = getattr(self.dialog, name)
            label.setStyleSheet(f'QLabel#{name}, QLabel#{name}:disabled {{ color: blue; font-weight: bold; }}')
            for enabled in (False, True):
                label.setEnabled(enabled)
                expected = '#c00000' if name == 'labelClimateChangeCcc' else '#000000'
                self.assertEqual(label.palette().color(QPalette.WindowText).name(), expected)
                self.assertFalse(label.font().bold())
        for name in (*FINAL_FIELDS, 'txtComputedRainfall', 'txtClimateChangeCcc'):
            field = getattr(self.dialog, name)
            field.setStyleSheet(f'QLineEdit#{name}, QLineEdit#{name}:disabled '
                                '{ color: blue; background: white; font-weight: bold; }')
            for enabled in (False, True):
                field.setEnabled(enabled)
                self.assertEqual(field.font().bold(), name in FINAL_FIELDS)
                expected = '#c00000' if name == 'txtClimateChangeCcc' else '#000000'
                self.assertEqual(field.palette().color(QPalette.Text).name(), expected)
                if name in DECIMAL_FIELDS:
                    self.assertEqual(self.editor(name).font().bold(), name in FINAL_FIELDS)
                if name == 'txtClimateChangeCcc':
                    self.assertEqual(field.palette().color(QPalette.Base).name(), '#fff1f1')
        self.assertEqual(self.dialog.label_3.palette().color(QPalette.WindowText).name(), '#000000')


if __name__ == '__main__':
    unittest.main()
