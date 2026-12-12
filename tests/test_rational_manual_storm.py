"""Live rainfall, runoff and export from the independent manual dialog."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from zipfile import ZipFile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel
from qgis.core import QgsApplication

from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_storm import ManualStormDialog
from caumax_consulta.runoff_comparison import scs_runoff_depth
from caumax_consulta.storm_blocks import (
    MANUAL_FORMULA_DESCRIPTION, areal_factor, calculate_storm, idf_point,
)


def manual_result(period=100, **edits):
    values = dict(area=1, tc=5.1, pd=80.4, ccc=0, torrentiality=9,
                  p0=14, beta=.7, ft=1.44)
    values.update(edits)
    return calculate_manual({k: v for k, v in values.items() if v is not None}, period=period)


class ManualStormTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = ManualStormDialog()
        self.storm = self.window.storm_blocks_widget
        self.storm.block_count.setValue(6)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.dispose()
        sip.delete(self.window)
        self.app.processEvents()

    def show_result(self, **edits):
        result = manual_result(**edits)
        self.window.update_result(result)
        self.storm.recalculate()
        self.app.processEvents()
        return result

    def test_six_blocks_with_basic_po_and_no_extra_comparison(self):
        tabs = self.window.analysis_tabs
        self.assertEqual(tabs.tabText(tabs.currentIndex()), 'Aguacero Bloques')
        w = self.storm
        result = self.show_result()
        self.assertEqual([round(b.depth_mm, 2) for b in w.result.blocks],
                         [3.58, 5.16, 9.84, 28.03, 6.70, 4.22])
        self.assertTrue(w.scs_runoff_check.isEnabled())
        self.assertTrue(w.block_plot.show_scs_runoff)
        self.assertEqual(w.block_table.columnCount(), 8)
        runoff = w.runoff_snapshot()
        self.assertEqual(runoff.threshold_mm, 14)
        self.assertNotEqual(runoff.threshold_mm, result.values['p0_corrected'])
        self.assertAlmostEqual(sum(runoff.incremental_mm), scs_runoff_depth(w.result.total_depth_mm, 14))
        self.assertAlmostEqual(runoff.total_mm, 16.69, places=2)
        self.assertFalse(any('Racional (C =' in label.text() or 'Diferencia =' in label.text()
                             for label in w.block_panel.findChildren(QLabel)))
        self.assertIn('Q = 2,05 m³/s', self.window.header.text())
        self.assertIn('A = 1,00 km²', self.window.header.text())

    def test_moisture_uses_only_basic_po_across_rational_updates(self):
        self.show_result()
        w = self.storm
        w.moisture_combo.setCurrentIndex(w.moisture_combo.findData('dry'))
        first = w.runoff_snapshot()
        self.assertAlmostEqual(first.threshold_mm, 14 * 2.4191)
        for override in (dict(beta=.9), dict(ft=1.2), dict(p0_corrected=17.8)):
            with self.subTest(override=override):
                self.window.update_result(manual_result(**override))
                self.assertEqual(w.runoff_snapshot(), first)
        self.window.update_result(manual_result(p0=8.275, p0_corrected=17.8))
        self.assertAlmostEqual(w.runoff_snapshot().threshold_mm, 8.275 * 2.4191)
        w.moisture_combo.setCurrentIndex(w.moisture_combo.findData('normal'))
        self.assertEqual(w.runoff_snapshot().threshold_mm, 8.275)

    def test_effective_daily_intensity_applies_once_in_manual_only(self):
        w = self.storm
        result = self.show_result(period=37, area=3, ccc=20, fra=.8)
        storm = w.result
        self.assertEqual(storm.inputs.area_km2, 3.)
        self.assertEqual(storm.inputs.return_period, 37)
        self.assertEqual(storm.inputs.precipitation_mm, 80.4)
        self.assertAlmostEqual(storm.adjusted_daily_precipitation_mm, 80.4 * .8 * 1.2)
        self.assertEqual(storm.daily_intensity_mm_h, result.values['id'])
        self.assertAlmostEqual(idf_point(storm.inputs, 60).intensity_mm_h, result.values['id'] * 9)
        for sample in w.idf_plot.curve:
            self.assertAlmostEqual(sample.intensity_mm_h, sample.factor * result.values['id'])
        native = dict(w.inputs)
        native.pop('manual_daily_intensity_mm_h')
        self.assertAlmostEqual(calculate_storm(native).daily_intensity_mm_h, 80.4 * areal_factor(3) / 24)
        self.show_result(area=3, id=5.2, ccc=20)
        self.assertEqual(w.result.daily_intensity_mm_h, 5.2)
        self.assertAlmostEqual(w.result.adjusted_daily_precipitation_mm, 124.8)
        self.assertIn('5,20 mm/h', w.inputs_label.text())

    def test_single_duration_override_is_identified_without_rescaling_the_idf(self):
        manual = self.show_result(intensity=55)
        self.assertIn('La curva IDF utiliza Id e I1/Id', self.window.header.text())
        self.assertEqual(self.storm.result.daily_intensity_mm_h, manual.values['id'])
        self.show_result()
        self.assertNotIn('La curva IDF', self.window.header.text())

    def test_duration_and_presentation_survive_updates_and_reopening(self):
        w = self.storm
        self.show_result()
        w.duration_mode_combo.setCurrentIndex(w.duration_mode_combo.findData('custom'))
        w.duration_hours.setValue(2.)
        w.pattern_combo.setCurrentIndex(w.pattern_combo.findData('uniform'))
        w.block_count.setValue(8)
        w.scs_runoff_check.setChecked(False)
        self.window.close()
        self.window.update_result(manual_result(period=25, tc=1, pd=55, area=7))
        self.window.show()
        QTest.qWait(170)
        self.assertEqual(w.result.duration_minutes, 120.)
        self.assertEqual(w.result.inputs.concentration_time_h, 1)
        self.assertEqual(w.result.inputs.return_period, 25)
        self.assertEqual(w.result.inputs.area_km2, 7)
        self.assertEqual(w.result.config.pattern, 'uniform')
        self.assertEqual(len(w.result.blocks), 8)
        self.assertFalse(w.block_plot.show_scs_runoff)
        self.assertAlmostEqual(w.runoff_snapshot().rainfall_mm, w.result.total_depth_mm)

    def test_po_or_coefficient_alone_update_and_clear_without_rebuilding_rainfall(self):
        self.show_result()
        storm = self.storm
        previous = storm.result
        self.window.update_result(manual_result(c=0, p0=0))
        self.assertIs(previous, storm.result)
        self.assertAlmostEqual(storm.runoff_snapshot().total_mm, previous.total_depth_mm)
        self.assertIn('Q = 0,00 m³/s', self.window.header.text())
        self.window.update_result(manual_result(beta=None, ft=None))
        self.assertEqual(storm.runoff_snapshot().threshold_mm, 14)
        self.assertTrue(storm.scs_runoff_check.isEnabled())
        self.window.update_result(manual_result(p0=None))
        self.assertIsNone(storm.runoff_snapshot())
        self.assertFalse(storm.scs_runoff_check.isEnabled())
        self.assertEqual(storm.block_table.columnCount(), 5)
        self.assertFalse(storm.block_plot.show_scs_runoff)

    def test_invalid_drafts_and_pending_updates_never_reuse_previous_storm(self):
        for changes in (dict(period=1), dict(tc=None), dict(id='-'), dict(ccc=None), dict(pd=None)):
            with self.subTest(changes=changes):
                self.show_result()
                self.window.update_result(manual_result(**changes))
                self.assertIsNone(self.storm.result)
                self.assertIsNone(self.storm.runoff_snapshot())
                self.assertFalse(self.storm.export_button.isEnabled())
                self.assertEqual(self.storm.block_table.rowCount(), 0)
                self.assertFalse(self.storm.scs_runoff_check.isEnabled())
        self.window.update_result(manual_result())
        self.window.dispose()
        QTest.qWait(150)
        self.assertIsNone(self.storm.result)

    def test_xlsx_uses_actual_pd_effective_id_and_basic_po(self):
        self.show_result(area=3, ccc=20, id=5.2, p0=12)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'manual.xlsx'
            target = 'caumax_consulta.storm_blocks_export.'
            with patch(target + 'QSettings'), patch(target + '_export_filters',
                       return_value=(('Excel', '.xlsx'),)), patch(
                       target + 'QFileDialog.getSaveFileName', return_value=(str(path), 'Excel')), patch(
                       target + 'QMessageBox.warning') as warning:
                self.storm.block_export_button.click()
                warning.assert_not_called()
            with ZipFile(path) as book:
                sheet = ElementTree.fromstring(book.read('xl/worksheets/sheet1.xml'))
                labels = ''.join(node.text or '' for node in sheet.findall('.//{*}t'))
                self.assertIn(MANUAL_FORMULA_DESCRIPTION, labels)
                self.assertIn('Pd = 80,4 mm', labels)
                self.assertIn('Pd corregida = 124,8', labels)
                self.assertEqual(float(sheet.find(".//{*}c[@r='M6']/{*}v").text), 12.)
                self.assertAlmostEqual(float(sheet.find(".//{*}c[@r='Q41']/{*}v").text),
                                       self.storm.result.total_depth_mm)
