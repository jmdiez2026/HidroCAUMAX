"""One portable file, opened alternately in the hydrograph and basin dialogs."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from qgis.PyQt.QtWidgets import QFileDialog, QMainWindow, QMessageBox

from caumax_consulta.agroclimate import clip_agroclimate_raster
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.clark_dialog import ClarkDialog
from caumax_consulta.clark_project import project_has_episode
from caumax_consulta.project_files import MANIFEST
from test_clark_manual_project import _submit_now
from test_rational_basin import _write
import test_snczi_storm as snczi
import test_storm_blocks_integration as rational


class BasinEpisodeRoundTripTests(unittest.TestCase):
    def test_ic52_clark_manual(self):
        self.round_trip('rational', {'clark'}, 'manual')

    def test_snczi_modclark_manual(self):
        self.round_trip('caumax_raster', {'modclark_ki'}, 'manual')

    def test_ic52_both_synthetic(self):
        self.round_trip('rational', {'clark', 'modclark_ki'}, 'synthetic')

    def open_hydrograph(self):
        dialog = ClarkDialog(self.iface, lambda: [])
        self.addCleanup(dialog.close)
        self.addCleanup(dialog.dispose)
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(self.path), '')), \
                patch.object(QMessageBox, 'warning') as warning, \
                patch('caumax_consulta.clark_dialog.solve', side_effect=AssertionError('recomputed')):
            dialog.open_project_button.click()
            warning.assert_not_called()
        self.assertIsNotNone(dialog._context, dialog.status.text())
        return dialog

    def round_trip(self, kind, methods, mode):
        if kind == 'rational':
            study = rational.StormPortableApplicationTests()
            study.setUp()
            self.addCleanup(study.tearDown)
            case = study.fixture
        else:
            study = snczi.SNCZIStormTests()
            study.setUp()
            self.addCleanup(study.doCleanups)
            case = study.case.case
        basin = study.dialog
        inputs = case.fixture
        self.path = inputs.folder / 'Proyecto.hidrocuenca'
        main = QMainWindow()
        self.addCleanup(main.close)
        self.iface = SimpleNamespace(mainWindow=lambda: main)
        self.enterContext(patch.object(ClarkDialog, '_submit_job', _submit_now))
        blank = dict(version=1, crs='', rotation=0., extent=None, layers=[], groups=[])
        for name, value in (
                ('portable_project.results_directory', inputs.folder),
                ('storage_layout.results_root', inputs.folder),
                ('storage_layout.results_directory', inputs.folder),
                ('portable_project.capture_map', blank),
                ('project_calculation_settings.capture_settings', {}),
                ('map_capture.capture_basin_map', {}),
                ('report_charts.capture_available_charts', [])):
            self.enterContext(patch('caumax_consulta.' + name, return_value=value))

        # Seed real local grids so the three openings need no external services.
        po = inputs.folder / 'umbral.tif'
        _write(po, np.full((9, 9), 13.75), inputs.transform, inputs.reference)
        water = basin.basin_hydrology_widget
        water.set_po_source('adr100')
        water.set_result('p0', basin_raster_mean(basin.analysis, str(po), statistics=True))
        pd = {period: basin_raster_mean(basin.analysis, path)
              for period, path in case.sources['rainfall'].items()}
        water.set_result('rainfall', pd)
        basin._auto_hydrology_timer.stop()
        temp = inputs.folder / 'temperatura.tif'
        _write(temp, np.full((9, 9), 19.), inputs.transform, inputs.reference)
        crop = clip_agroclimate_raster(temp, basin.analysis.geometry_wkb, basin.analysis.crs_wkt,
                                      inputs.folder / 'recorte.tif', unit='°C')
        basin._agroclimate_controller._results['temperature_mean'] = crop
        blocks = basin.storm_blocks_widget
        blocks.block_count.setValue(6)
        blocks.recalculate()
        synthetic = blocks.result
        self.assertEqual(len(synthetic.blocks), 6)
        basin.save_project(self.path)
        self.assertFalse(project_has_episode(self.path))
        with ZipFile(self.path) as archive:
            native = json.loads(archive.read(MANIFEST))

        run = self.open_hydrograph()
        self.assertIsNone(run._result)
        run.clark.setChecked('clark' in methods)
        run.modclark.setChecked('modclark_ki' in methods)
        run.tc.setValue(1.25)
        run.c.setValue(.27)
        run.dt.setValue(1.)
        run.storm_mode.setCurrentIndex(run.storm_mode.findData(mode))
        if mode == 'manual':
            run.start_time.setCurrentIndex(0)
            run.end.setDate(run.start.date())
            run.end_time.setCurrentIndex(60)
            run.count.setEditText('4')
            run._choose_interval(run.count, activated=True)
            values = ['4,25', '0', '24,65', '7,8']
            for row, value in enumerate(values, 1):
                run.rain_table.item(row, 1).setText(value)
        else:
            self.assertEqual(run.storm_data()[1], tuple(block.depth_mm for block in synthetic.blocks))
        run.suggest_end()
        run.run.click()
        self.assertIsNotNone(run._result, run.status.text())
        self.assertEqual(set(run._result['methods']), methods)
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(self.path), '')), \
                patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            run.save_project_button.click()
        self.assertTrue(project_has_episode(self.path), run.status.text())
        with ZipFile(self.path) as archive:
            combined = json.loads(archive.read(MANIFEST))
            for key in ('session', 'settings', 'panels', 'map', 'tab'):
                self.assertEqual(combined[key], native[key], key)
            for name, record in native['files'].items():
                self.assertEqual(combined['files'][name], record)

        # Reload from disk, never from the still-open original basin.
        # As in the original basin fixture, hold MDT discovery and quantile
        # sampling for the blank dialog until the saved project is loaded.
        with patch('caumax_consulta.flow_quantiles.sample_quantiles',
                   return_value=basin.quantiles_widget.snapshot() if kind != 'rational' else None):
            restored = case.make_dialog(query=basin.query)
        with patch.object(restored, '_setup_resolutions'):
            restored.load_project(self.path)
        restored.storm_blocks_widget.recalculate()
        self.assertEqual(restored.storm_blocks_widget.result, synthetic)
        self.assertEqual(restored.rational_p0_input(), basin.rational_p0_input())
        self.assertEqual(restored.query.source_kind, kind)
        climate = restored._agroclimate_controller._results['temperature_mean']
        self.assertEqual(climate.statistics, crop.statistics)
        self.assertTrue(climate.path.is_file())
        self.assertNotEqual(climate.path, crop.path)
        saved_pd = restored.basin_hydrology_widget.snapshot()['rainfall_results']
        for period, record in pd.items():
            self.assertEqual(saved_pd[period]['mean_mm'], record['mean_mm'])
        restored.save_project(self.path)
        self.assertTrue(project_has_episode(self.path))

        reopened = self.open_hydrograph()
        self.assertIsNotNone(reopened._result, reopened.status.text())
        self.assertEqual(reopened.storm_mode.currentData(), mode)
        self.assertEqual(reopened.storm_data(), run.storm_data())
        self.assertEqual(reopened.tc.value(), 1.25)
        self.assertEqual(reopened.c.value(), .27)
        self.assertEqual(reopened._context.po_mean, 13.75)
        self.assertEqual(reopened.clark.isChecked(), 'clark' in methods)
        self.assertEqual(reopened.modclark.isChecked(), 'modclark_ki' in methods)
        if mode == 'manual':
            self.assertEqual(reopened.rain_table.manual_values(), values)
        self.assertEqual(set(reopened._result['methods']), methods)
        for key in methods:
            np.testing.assert_array_equal(reopened._result['methods'][key]['q'],
                                          run._result['methods'][key]['q'])
