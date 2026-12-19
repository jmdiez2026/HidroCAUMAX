"""Collapsed river search keeps native selection, zoom and grid controls."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QSignalBlocker, Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QSizePolicy, QToolButton
from qgis.core import QgsApplication

from caumax_consulta.rational_dialog_sections import (
    RIVER_TOGGLE_NAME, install_compact_rational_sections,
)
from test_rational_dialog_layout import native_fixture


class RationalCompactSectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.dialog = native_fixture()
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.app.processEvents()
        self.controller = None

    def tearDown(self):
        if self.controller is not None:
            self.controller.dispose()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def install(self):
        self.controller = install_compact_rational_sections(self.dialog)
        self.app.processEvents()
        return self.controller.river_toggle

    def _new_rational_form(self):
        self.dialog.basinCalc = None
        self.dialog.txtArea.clear()
        self.dialog.txtResultFlow.clear()
        self.dialog.txtResultReturnPeriod.clear()
        self.dialog.chkOrdinaryMaxFlood.setChecked(False)

    def test_new_rational_form_defaults_to_25_only_once(self):
        self._new_rational_form()
        combo = self.dialog.comboReturnPeriod
        self.assertEqual(combo.currentText(), '100')
        self.install()
        self.assertEqual(combo.currentText(), '25')
        self.assertFalse(self.dialog.chkOrdinaryMaxFlood.isChecked())
        self.assertEqual(self.dialog.txtResultFlow.text(), '')
        combo.setCurrentText('50')
        self.assertEqual(combo.currentText(), '50')
        self.install()
        self.assertEqual(combo.currentText(), '50')
        self.controller.dispose()
        self.install()
        self.assertEqual(combo.currentText(), '50')

    def test_preexisting_result_keeps_return_period(self):
        # The fixture contains an existing calculation at T=100.
        self.install()
        self.assertEqual(self.dialog.comboReturnPeriod.currentText(), '100')
        self.assertEqual(self.dialog.txtResultReturnPeriod.text(), '100')
        self.assertEqual(self.dialog.txtResultFlow.text(), '25.08')

    def test_mco_selection_is_not_reset(self):
        self._new_rational_form()
        self.dialog.chkOrdinaryMaxFlood.setChecked(True)
        self.install()
        self.assertTrue(self.dialog.chkOrdinaryMaxFlood.isChecked())
        self.assertEqual(self.dialog.comboReturnPeriod.currentText(), '100')

    def test_restored_period_after_attach_is_not_reset(self):
        self._new_rational_form()
        self.install()
        self.assertEqual(self.dialog.comboReturnPeriod.currentText(), '25')
        # Project restoration sets the saved period after its native window is attached.
        with QSignalBlocker(self.dialog.comboReturnPeriod):
            self.dialog.comboReturnPeriod.setCurrentText('100')
        self.install()
        self.assertEqual(self.dialog.comboReturnPeriod.currentText(), '100')

    def test_initially_folded_and_native_zoom_works_after_mouse_or_keyboard_expansion(self):
        river, zoom = self.dialog.comboRiverName, self.dialog.btnZoomToRiverName
        river.setCurrentIndex(1)
        changed = QSignalSpy(river.currentIndexChanged)
        clicked = QSignalSpy(zoom.clicked)
        toggle = self.install()
        self.assertEqual(toggle.text(), 'Búsqueda de ríos')
        self.assertFalse(toggle.isChecked())
        self.assertEqual(toggle.layoutDirection(), Qt.RightToLeft)
        self.assertFalse(toggle.icon().isNull())
        self.assertFalse(river.isVisible())
        self.assertFalse(zoom.isVisible())
        QTest.mouseClick(toggle, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(river.isVisible())
        self.assertTrue(zoom.isVisible())
        self.assertTrue(toggle.isChecked())
        self.assertFalse(toggle.icon().isNull())
        self.assertEqual(river.currentIndex(), 1)
        QTest.mouseClick(zoom, Qt.LeftButton)
        self.assertEqual(len(clicked), 1)
        QTest.keyClick(toggle, Qt.Key_Space)
        self.assertFalse(river.isVisible())
        QTest.keyClick(toggle, Qt.Key_Space)
        self.assertTrue(river.isVisible())
        self.assertEqual(len(changed), 0)

    def test_repeated_install_keeps_user_expansion_and_creates_one_toggle(self):
        toggle = self.install()
        toggle.setChecked(True)
        for _ in range(3):
            self.assertIs(install_compact_rational_sections(self.dialog), self.controller)
        self.assertTrue(toggle.isChecked())
        self.assertEqual(len(self.dialog.findChildren(QToolButton, RIVER_TOGGLE_NAME)), 1)

    def test_final_40_pixel_gap_is_removed_without_moving_grid_items(self):
        grid = self.dialog.groupBox_5.layout()
        positions = {grid.itemAt(i).widget().objectName(): grid.getItemPosition(i)
                     for i in range(grid.count()) if grid.itemAt(i).widget() is not None}
        rain_row = positions['txtRainfall'][0]
        intensity_row = positions['txtIntensity'][0]
        spacer = next(grid.itemAt(i).spacerItem() for i in range(grid.count())
                      if grid.itemAt(i).spacerItem() is not None)
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.install()
        self.assertEqual(spacer.sizeHint().height(), 0)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Fixed)
        for i in range(grid.count()):
            widget = grid.itemAt(i).widget()
            if widget is None or widget.objectName() not in positions:
                continue
            row, col, rs, cs = positions[widget.objectName()]
            if widget.objectName().startswith('label') and widget.objectName() != 'label_20' and col == 0:
                cs = 2
            shifted = row + int(row > rain_row)
            shifted += int(shifted > intensity_row + 1)
            self.assertEqual(grid.getItemPosition(i), (shifted, col, rs, cs))
        field = self.dialog.txtClimateChangeCcc
        self.assertEqual(field.text(), '0,00')
        self.assertTrue(field.isReadOnly())
        self.assertEqual(grid.getItemPosition(grid.indexOf(field)), (rain_row + 1, 2, 1, 1))
        self.assertEqual(self.dialog.txtCorrectedP0.text(), '20.98')
        self.controller.dispose()
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Expanding)
        self.assertFalse(hasattr(self.dialog, 'txtClimateChangeCcc'))
        self.assertEqual({grid.itemAt(i).widget().objectName(): grid.getItemPosition(i)
                          for i in range(grid.count()) if grid.itemAt(i).widget() is not None}, positions)

    def test_labels_widths_and_footer_are_reversible_without_changing_values(self):
        names = {
            'groupBox_2': 'Periodo de retorno (entre 2 y 500; desplegable o manual)',
            'chkOrdinaryMaxFlood': 'Máxima Crecida Ordinaria (MCO)',
            'label_2': 'Área: A (km2)',
            'labelCorrectedRainfall': 'Precipitación corregida: Pd-T · FRA · [1+(Ccc/100)] (mm)',
            'label_7': 'Tiempo de concentración: Tc (h)',
            'label_12': 'Factor Reductor Área: FRA (adim.)',
            'label_19': 'Umbral de Escorrentía: Po (mm)',
            'label_13': 'Intensidad diaria: Id-T (mm/h)',
            'label_20': 'Coeficiente corrector Po por Región: βm (adim.)',
            'label_11': 'Coeficiente corrector Po por Periodo de Retorno: FT (adim.)',
            'label_21': "Umbral de Escorrentía Corregido: Po' (mm)",
            'labelIntensity': 'Intensidad de cálculo: I_Tc-T (mm/h)',
            'labelCFactor': 'Coeficiente de escorrentía: C (adim.)',
            'label_17': 'Coeficiente de uniformidad: Kt (adim.)',
        }
        original = {}
        for name in names:
            widget = getattr(self.dialog, name)
            original[name] = widget.title() if name == 'groupBox_2' else widget.text()
        values = {name: getattr(self.dialog, name).text()
                  for _, _, name, _ in __import__('test_rational_dialog_layout').VARIABLES}
        buttons = ('btnReport', 'btnCalculate', 'btnClose')
        heights = {name: getattr(self.dialog, name).height() for name in buttons}
        self.install()
        for name, desired in names.items():
            widget = getattr(self.dialog, name)
            self.assertEqual(widget.title() if name == 'groupBox_2' else widget.text(), desired)
        for name in ('labelCorrectedRainfall', 'label_11', 'label_13', 'labelIntensity'):
            self.assertTrue(getattr(self.dialog, name).wordWrap())
        self.assertFalse(self.dialog.label_20.wordWrap())
        self.assertEqual(self.dialog.findChild(type(self.dialog.label_2), 'labelClimateChangeCcc').text(),
                         'Tasa de Cambio por Cambio Climático: Ccc (%)')
        self.assertEqual(self.dialog.labelClimateChangeCcc.text(),
                         'Tasa de Cambio por Cambio Climático: Ccc (%)')
        self.assertEqual(self.dialog.labelComputedRainfall.text(),
                         'Precipitación de cálculo: P_Tc-T (mm)')
        self.assertEqual(self.dialog.txtComputedRainfall.text(), '49,00')
        self.dialog.txtIntensity.setText('12,50')
        self.app.processEvents()
        self.assertEqual(self.dialog.txtComputedRainfall.text(), '51,39')
        self.dialog.txtConcentrationTime.setText('5,00')
        self.app.processEvents()
        self.assertEqual(self.dialog.txtComputedRainfall.text(), '62,50')
        values['txtIntensity'] = '12,50'
        values['txtConcentrationTime'] = '5,00'
        from caumax_consulta.rational_value_styles import apply_rational_value_styles
        styles = apply_rational_value_styles(self.dialog)
        self.assertEqual(self.dialog.label_13.text(), 'Intensidad diaria: Id-T (mm/h)')
        self.assertEqual(self.dialog.label_12.text(), 'Factor Reductor Área: FRA (adim.)')
        styles.dispose()
        widths = {getattr(self.dialog, name).maximumWidth()
                  for name in values}
        self.assertEqual(len(widths), 1)
        self.assertGreaterEqual(next(iter(widths)), 64)
        for name in buttons:
            self.assertGreater(getattr(self.dialog, name).height(), heights[name])
        self.assertEqual({name: getattr(self.dialog, name).text() for name in values}, values)
        self.controller.dispose()
        self.assertFalse(hasattr(self.dialog, 'txtClimateChangeCcc'))
        for name, text in original.items():
            widget = getattr(self.dialog, name)
            self.assertEqual(widget.title() if name == 'groupBox_2' else widget.text(), text)

    def test_calculation_rainfall_refreshes_when_native_intensity_signals_are_blocked(self):
        self.install()
        dialog = self.dialog
        dialog.txtIntensity.clear()
        self.app.processEvents()
        self.assertEqual(dialog.txtComputedRainfall.text(), '')
        with QSignalBlocker(dialog.txtIntensity), QSignalBlocker(dialog.txtConcentrationTime):
            dialog.txtIntensity.setText('8.19')
            dialog.txtConcentrationTime.setText('6.349')
        self.assertEqual(dialog.txtComputedRainfall.text(), '')
        self.controller.refresh_derived_rainfall()
        self.assertEqual(dialog.txtComputedRainfall.text(), '52,00')

    def test_dispose_restores_native_search_and_layout_then_new_attachment_starts_folded(self):
        root = self.dialog.layout()
        count, index = root.count(), root.indexOf(self.dialog.groupBox)
        title = self.dialog.groupBox.title()
        self.install().setChecked(True)
        self.controller.dispose()
        self.assertEqual(root.count(), count)
        self.assertEqual(root.indexOf(self.dialog.groupBox), index)
        self.assertEqual(self.dialog.groupBox.title(), title)
        self.assertTrue(self.dialog.comboRiverName.isVisible())
        self.assertIsNone(self.dialog.findChild(QToolButton, RIVER_TOGGLE_NAME))
        self.install()
        self.assertFalse(self.dialog.comboRiverName.isVisible())


if __name__ == '__main__':
    unittest.main()
