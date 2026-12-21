"""Clark and the live basin save the same event without changing the block storm."""
from datetime import datetime
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtCore import QDate
from qgis.PyQt.QtWidgets import QFileDialog, QMainWindow

from caumax_consulta import portable_project
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.clark_dialog import ClarkDialog
from caumax_consulta.clark_project import project_has_episode
from test_rational_basin import _write
import test_snczi_storm as snczi
import test_storm_blocks_integration as rational


def _submit_now(dialog, task):
    # The basin fixtures hold background work. Run the real Clark jobs in order.
    task.finished(task.run())


class ClarkManualProjectTests(unittest.TestCase):
    def test_ic52_manual_rain_survives_resave_from_live_analysis(self):
        study = rational.StormPortableApplicationTests()
        study.setUp()
        self.addCleanup(study.tearDown)
        self.round_trip(study.dialog, study.fixture)

    def test_snczi_manual_rain_survives_resave_from_live_analysis(self):
        study = snczi.SNCZIStormTests()
        study.setUp()
        self.addCleanup(study.doCleanups)
        self.round_trip(study.dialog, study.case.case)

    def clark(self, *basins):
        dialog = ClarkDialog(self.iface, lambda: list(basins))
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.dispose)
        return dialog

    def round_trip(self, basin, case):
        inputs = case.fixture
        main = QMainWindow()
        self.addCleanup(main.close)
        self.iface = SimpleNamespace(mainWindow=lambda: main)
        self.enterContext(patch.object(ClarkDialog, '_submit_job', _submit_now))
        # Isolate application preferences and map rendering from the project data.
        empty_map = dict(version=1, crs='', rotation=0., extent=None, layers=[], groups=[])
        for name, value in (
                ('portable_project.results_directory', inputs.folder),
                ('storage_layout.results_directory', inputs.folder),
                ('portable_project.capture_map', empty_map),
                ('project_calculation_settings.capture_settings', {}),
                ('map_capture.capture_basin_map', {}),
                ('report_charts.capture_available_charts', [])):
            self.enterContext(patch('caumax_consulta.' + name, return_value=value))

        po = inputs.folder / 'po-project.tif'
        _write(po, np.full((9, 9), 13.75), inputs.transform, inputs.reference)
        widget = basin.basin_hydrology_widget
        widget.set_po_source('adr100')
        widget.set_result('p0', basin_raster_mean(basin.analysis, str(po), statistics=True))
        basin._auto_hydrology_timer.stop()
        blocks = basin.storm_blocks_widget
        blocks.block_count.setValue(6)
        blocks.recalculate()
        synthetic = blocks.result
        self.assertEqual(len(synthetic.blocks), 6)

        live = self.clark(basin)
        live.clark.setChecked(True)
        live.modclark.setChecked(True)
        live.moisture.setCurrentIndex(2)
        live.tc.setValue(1.25)
        live.c.setValue(.27)
        live.dt.setValue(1.)
        live.start.setDate(QDate(2026, 10, 19))
        live.start_time.setCurrentIndex(23 * 60 + 45)
        live.storm_mode.setCurrentIndex(live.storm_mode.findData('manual'))
        live.end.setDate(QDate(2026, 10, 20))
        live.end_time.setCurrentIndex(45)
        live.count.setEditText('4')
        live._choose_interval(live.count, activated=True)
        values = ['4,25', '0', '24,65', '7,8']
        for row, value in enumerate(values, 1):
            live.rain_table.item(row, 1).setText(value)
        live.run.click()
        self.assertIsNotNone(live._result, live.status.text())

        original = inputs.folder / 'Clark.hidrocuenca'
        copy = inputs.folder / 'Análisis.hidrocuenca'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(original), '')):
            live.save_project_button.click()
        self.assertTrue(original.is_file(), live.status.text())
        self.assertTrue(project_has_episode(original))
        basin.save_project(copy)
        self.assertTrue(project_has_episode(copy))
        self.assertEqual(blocks.result, synthetic)
        original.rename(inputs.folder / 'apartado.hidrocuenca')

        bundle = portable_project.unpack_project(copy, allow_manual=False)
        restored = case.make_dialog(saved=bundle.saved, query=bundle.saved.query)
        bundle.restore_view(restored)
        restored.storm_blocks_widget.recalculate()
        self.assertEqual(restored.storm_blocks_widget.result, synthetic)
        self.assertEqual(restored.rational_p0_input(), basin.rational_p0_input())
        self.assertEqual(restored.query.source_kind, basin.query.source_kind)

        # Both opening the file in Clark and launching it from the restored
        # analysis must display the original editable manual series.
        with patch('caumax_consulta.clark_dialog.solve', side_effect=AssertionError('recomputed')):
            direct = self.clark()
            direct.load_saved_project(copy)
            linked = self.clark(restored)
            current = self.clark(basin)
        for dialog in (direct, linked, current):
            self.assertIsNotNone(dialog._result, dialog.status.text())
            self.assertEqual(dialog._context.fingerprint, live._context.fingerprint)
            self.assertEqual(dialog._context.po_mean, 13.75)
            self.assertEqual(dialog._context.po_label, live._context.po_label)
            self.assertEqual(dialog._context.area, basin.analysis.area_m2)
            self.assertEqual(dialog._context.tc, live._context.tc)
            self.assertEqual(dialog.tc.value(), 1.25)
            self.assertEqual(dialog.c.value(), .27)
            self.assertEqual(dialog.moisture.currentIndex(), 2)
            self.assertEqual(dialog._instant(), datetime(2026, 10, 19, 23, 45))
            self.assertEqual(dialog._instant(True), datetime(2026, 10, 20, 0, 45))
            self.assertEqual(dialog.storm_mode.currentData(), 'manual')
            self.assertEqual(dialog.rain_table.manual_values(), values)
            self.assertEqual(dialog.storm_data()[:2], ((900., 1800., 2700., 3600.), (4.25, 0., 24.65, 7.8)))
            for method in ('clark', 'modclark_ki'):
                np.testing.assert_array_equal(dialog._result['methods'][method]['q'],
                                              live._result['methods'][method]['q'])
            dialog.storm_mode.setCurrentIndex(dialog.storm_mode.findData('synthetic'))
            self.assertEqual(dialog.storm_data()[1], tuple(block.depth_mm for block in synthetic.blocks))
            dialog.storm_mode.setCurrentIndex(dialog.storm_mode.findData('manual'))
            self.assertEqual(dialog.rain_table.manual_values(), values)
