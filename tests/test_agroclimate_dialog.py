"""Exercise climate table, GeoTIFFs, map styling and raster edits in PyQGIS."""

from dataclasses import replace
from functools import partial
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.core import QgsRasterLayer

import test_basin_analysis_tabs as analysis_fixture
from caumax_consulta.agroclimate_controller import _AnalysisTask
from caumax_consulta.agroclimate_source import AgroClass, AgroSource


class AgroclimateDialogTests(TestCase):
    @classmethod
    def setUpClass(cls):
        analysis_fixture.BasinAnalysisTabTests.setUpClass()

    def setUp(self):
        self.ui = analysis_fixture.BasinAnalysisTabTests()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.addCleanup(self.ui.fixture.tearDown)
        self.dialog = self.ui.dialogs[0]
        self.controller = self.dialog._agroclimate_controller
        self.widget = self.controller.widget
        self.folder = self.ui.fixture.folder
        self.ui._show(self.dialog)
        self.ui._select_tab(self.dialog, 5)

    def source(self, key, *_args, **_kwargs):
        classes = (AgroClass(1, 'Primera clase'), AgroClass(2, 'Segunda clase')) if key == 'papadakis' else ()
        return AgroSource(np.full((6, 6), 1 if classes else -2., np.float32),
                          (499500, 250, 0, 4700500, 0, -250),
                          self.dialog.analysis.crs_wkt, classes, 'Fuente georreferenciada de prueba')

    def results_directory(self, *parts, create=False):
        path = self.folder.joinpath(*parts)
        if create:
            path.mkdir(parents=True, exist_ok=True)
        return path

    def prepare(self, keys=('temperature_mean', 'papadakis')):
        controller = self.controller
        task = _AnalysisTask(self.dialog.analysis, keys, controller._finish)
        controller._task = task
        task.item_ready.connect(partial(controller._received, task))
        with patch('caumax_consulta.agroclimate_controller.get_source', side_effect=self.source):
            self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(controller._errors, controller._errors)
        self.assertEqual(controller._results['temperature_mean'].statistics.mean, -2)

    def test_selected_crops_toggle_independently_in_both_basin_dialogs(self):
        key, other = 'temperature_mean', 'papadakis'
        self.enterContext(patch('caumax_consulta.agroclimate_controller.results_directory',
                                side_effect=self.results_directory))
        for dialog in self.ui.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self.dialog = dialog
                self.ui._show(dialog)
                self.ui._select_tab(dialog, 5)
                self.controller = controller = dialog._agroclimate_controller
                self.prepare()
                widget = controller.widget
                for variable in (key, other):
                    widget.table.item(widget._indices[variable], 0).setCheckState(Qt.Checked)
                widget.clip_button.click()
                widget.buffer_check.setChecked(True)
                ids = dict(controller._layer_ids)
                crop = controller._results[key]
                widget.table.item(widget._indices[other], 0).setCheckState(Qt.Unchecked)
                widget.clip_button.click()
                self.assertIsNone(controller.project.mapLayer(ids[key]))
                self.assertIsNotNone(controller.project.mapLayer(ids[other]))
                self.assertFalse(crop.path.exists())
                self.assertFalse(crop.buffer_path.exists())
                self.assertTrue(controller._results[other].path.is_file())
                self.assertEqual(widget._rows[key].value, -2)
                self.assertFalse(widget.export_button.isEnabled())
                widget.buffer_check.setChecked(False)
                self.assertNotIn(key, controller._layer_ids)
                # The shared dialog fixture holds the network scheduler.
                widget.clip_button.click()
                controller._start.assert_called_with([key])
                self.prepare((key,))
                replacement = controller._results[key]
                self.assertNotEqual(crop.path, replacement.path)
                self.assertTrue(replacement.path.is_file())
                self.assertIsNotNone(controller.project.mapLayer(controller._layer_ids[key]))
                dialog._preserve_working_crops()
                widget.clip_button.click()
                self.assertNotIn(key, controller._layer_ids)
                self.assertTrue(replacement.path.is_file())
                self.assertTrue(replacement.buffer_path.is_file())
                controller.clear()

    def test_selected_crops_export_with_style_and_keep_only_strict_cells(self):
        with patch('caumax_consulta.agroclimate_controller.results_directory',
                   side_effect=self.results_directory), patch(
                   'caumax_consulta.agroclimate_controller._export_directory', return_value=self.folder):
            self.prepare()
            controller, widget = self.controller, self.widget
            widget.focus_key('temperature_mean')
            widget.table.item(widget.table.currentRow(), 0).setCheckState(Qt.Checked)
            widget.clip_button.click()
            layer = controller.project.mapLayer(controller._layer_ids['temperature_mean'])
            self.assertEqual(layer.source(), str(controller._results['temperature_mean'].path))
            widget.ramp_requested.emit('temperature_mean', 'warm')
            self.assertEqual(controller._palettes['temperature_mean'], 'warm')
            widget.buffer_check.setChecked(True)
            layer = controller.project.mapLayer(controller._layer_ids['temperature_mean'])
            self.assertEqual(layer.source(), str(controller._results['temperature_mean'].buffer_path))
            widget.export_button.click()
            exports = list(self.folder.glob('Temperatura_Media_Anual_MDT*.tif'))
            self.assertEqual(len(exports), 1)
            self.assertTrue(exports[0].with_suffix('.qml').is_file())
            ds = gdal.Open(str(exports[0]))
            strict = gdal.Open(str(controller._results['temperature_mean'].path))
            np.testing.assert_array_equal(ds.ReadAsArray(), strict.ReadAsArray())
            ds = strict = None
            raster = QgsRasterLayer(str(exports[0]), 'Exportado', 'gdal')
            self.assertTrue(raster.isValid())
            widget.clip_button.click()
            self.assertTrue(exports[0].is_file())
            self.assertTrue(exports[0].with_suffix('.qml').is_file())
            controller.clear()

    def test_signed_raster_edit_and_recalculation_on_resolution_change(self):
        # Use the real edit worker with a held scheduler so the test controls completion.
        scheduled = []
        manager = SimpleNamespace(addTask=lambda task: (scheduled.append(task) or 1))
        with patch('caumax_consulta.agroclimate_controller.results_directory',
                   side_effect=self.results_directory), patch(
                   'caumax_consulta.agroclimate_controller.QgsApplication.taskManager', return_value=manager):
            self.prepare()
            controller = self.controller
            original = controller._results['temperature_mean'].path
            controller.edit('temperature_mean')
            editor = controller._editor
            self.assertIsNotNone(editor)
            row, col = map(int, np.argwhere(editor.model.grid.valid)[0])
            self.assertTrue(editor.model.setData(editor.model.index(row, col), '-5'))
            widget = controller.widget
            widget.focus_key('temperature_mean')
            widget.table.item(widget.table.currentRow(), 0).setCheckState(Qt.Checked)
            widget.clip_button.click()
            self.assertIn('editor', widget.status_label.text())
            self.assertTrue(original.is_file())
            self.assertIn('temperature_mean', controller._layer_ids)
            controller._save_edit('temperature_mean', editor)
            task = scheduled.pop()
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            self.assertIn('temperature_mean', controller._edited_keys)
            self.assertLess(controller._results['temperature_mean'].statistics.mean, -2)
            self.assertNotEqual(controller._results['temperature_mean'].path, original)
            self.assertTrue(original.is_file())
            editor.reject()
            edited = controller._results['temperature_mean']
            widget.clip_button.click()
            self.assertNotIn('temperature_mean', controller._layer_ids)
            self.assertTrue(edited.path.is_file())
            widget.clip_button.click()
            layer = controller.project.mapLayer(controller._layer_ids['temperature_mean'])
            self.assertEqual(layer.source(), str(edited.path))
            self.assertEqual(widget._rows['temperature_mean'].value, edited.statistics.mean)
            finer = replace(self.dialog.analysis,
                            basin=replace(self.dialog.analysis.basin, cell_width=5, cell_height=5))
            self.dialog.basin_hydrology_widget.set_analysis(finer)
            self.assertIs(controller.analysis, finer)
            self.assertFalse(controller._results)
            self.assertTrue(controller._timer.isActive())
            self.assertIsNone(controller._editor)
            controller.clear()
