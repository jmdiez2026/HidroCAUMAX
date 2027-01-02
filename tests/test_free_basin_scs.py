"""The free outlet reuses the real SCS chart without opening Método Racional."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from qgis.PyQt.QtCore import Qt
from qgis.core import QgsApplication

import test_free_basin_chain as outlets
from test_basin_hydrology_widget import PERIODS, result, saved_state
from caumax_consulta import free_basin_products
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.runoff_comparison import scs_runoff_depth


class FreeBasinSCSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.enterContext(patch('caumax_consulta.basin_erosivity_controller.BasinErosivityController._calculate'))
        case = outlets.FreeBasinChain()
        case.setUp()
        self.addCleanup(case.doCleanups)
        plugin, window, held = case._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(lambda: case.project.removeMapLayers(list(set(case.project.mapLayers()) - held)))
        self.addCleanup(plugin._close_dialogs)
        self.dialog = plugin._free_basin_ready(
            free_basin_products.build_layers(case.source, case.directory))
        case._wait(self.dialog)
        self.hydrology = self.dialog.basin_hydrology_widget
        self.storm = self.dialog.storm_blocks_widget
        self.area = self.dialog.analysis.area_m2
        self.fingerprint = basin_fingerprint(self.dialog.analysis)
        self.enterContext(patch.object(self.dialog._torrentiality_controller, 'rational_input',
                                       return_value=(self.fingerprint, 'I1/Id', 9.25)))
        self.rain = (32.8, 42.8, 50.6, 61.0789, 77.87, 99.67)
        self.restore_po(4.56789)
        self.storm.recalculate()

    def restore_po(self, value):
        state = saved_state(basin_fingerprint=self.fingerprint, basin_area_m2=self.area,
                            rainfall_results={str(t): result(p, area=self.area)
                                              for t, p in zip(PERIODS, self.rain)},
                            input_period=25., p0_result=None,
                            po_miteco_result=result(value, area=self.area))
        self.hydrology.restore(state)

    def test_selected_basic_po_drives_SCS_without_a_rational_coefficient(self):
        w = self.storm
        self.assertIsNotNone(w.result, w.status_label.text())
        self.assertEqual(w.result.inputs.precipitation_mm, self.rain[3])
        self.assertEqual(w.result.inputs.torrentiality, 9.25)
        self.assertEqual(w.result.inputs.area_km2, self.area / 1e6)
        self.assertIsNone(self.dialog._free_flow)
        self.assertTrue(w.moisture_combo.isEnabled())
        self.assertTrue(w.block_plot.show_scs_runoff)
        rainfall = w.result
        for key, factor in (('normal', 1.), ('wet', .4417), ('dry', 2.4191)):
            w.moisture_combo.setCurrentIndex(w.moisture_combo.findData(key))
            runoff = w.runoff_snapshot()
            self.assertIs(w.result, rainfall)
            self.assertAlmostEqual(runoff.threshold_mm, 4.56789 * factor)
            self.assertAlmostEqual(sum(runoff.incremental_mm),
                                   scs_runoff_depth(rainfall.total_depth_mm, 4.56789 * factor))
            self.assertEqual(w.block_table.columnCount(), 8)
            self.assertEqual(w.block_table.item(w.block_table.rowCount() - 1, 5).data(Qt.UserRole),
                             runoff.total_mm)

    def test_po_change_missing_zero_and_refresh_after_guard_only_update_runoff(self):
        w = self.storm
        rainfall = w.result
        self.assertIsNotNone(w.runoff_snapshot())
        self.restore_po(None)
        self.assertIs(w.result, rainfall)
        self.assertIsNone(w.runoff_snapshot())
        self.assertEqual(w.block_table.columnCount(), 5)
        self.assertIn('Umbral Po', w.status_label.text())
        self.restore_po(0.)
        self.assertIs(w.result, rainfall)
        self.assertEqual(w.runoff_snapshot().total_mm, rainfall.total_depth_mm)
        self.assertFalse(w.status_label.text())
        w.set_runoff_context(None)
        self.dialog._refresh_snczi_storm_inputs()
        self.assertEqual(w.runoff_snapshot().threshold_mm, 0.)
        self.hydrology.period_spin.setValue(100)
        w.recalculate()
        self.assertEqual(w.result.inputs.precipitation_mm, self.rain[4])

    def test_pending_po_edit_suspends_only_runoff_and_restores_moisture_from_current_source(self):
        w = self.storm
        w.moisture_combo.setCurrentIndex(w.moisture_combo.findData('wet'))
        controls = w.snapshot()
        rainfall = w.result
        editor = SimpleNamespace(model=SimpleNamespace(grid=SimpleNamespace(kind='po500')))
        with patch.object(self.dialog, '_clip_editor', editor):
            self.dialog._refresh_snczi_storm_inputs()
            self.assertIs(w.result, rainfall)
            self.assertIsNone(w.runoff_snapshot())
            self.assertIsNone(w.block_plot.runoff)
        self.restore_po(7.5)
        w.restore(controls)
        self.dialog._refresh_snczi_storm_inputs()
        w.recalculate()
        self.assertAlmostEqual(w.runoff_snapshot().threshold_mm, 7.5 * .4417)
        self.assertTrue(w.block_plot.show_scs_runoff)
