"""Exercise climate table, GeoTIFFs, map styling and raster edits in PyQGIS."""

from dataclasses import replace
from functools import partial
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsRasterLayer

import test_basin_analysis_tabs as analysis_fixture
from caumax_consulta.agroclimate_controller import _AnalysisTask
from caumax_consulta.agroclimate_source import AgroClass, AgroSource
from caumax_consulta.agroclimate_widget import _CELLS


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
        self.ui._select_tab(self.dialog, self.dialog.analysis_tab_ids.index(5))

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

    def test_free_basin_interpretation_follows_checked_climate_rows(self):
        for dialog in self.ui.dialogs:
            widget = dialog._agroclimate_controller.widget
            self.assertIsNone(widget.interpretation)
            self.assertFalse(widget.table.isColumnHidden(_CELLS))
            self.assertEqual(
                [button.text() for button in (widget.clip_button, widget.export_button, widget.edit_button)],
                ['Recortar capas', 'Exportar capas', 'Editar ráster'])
        self.enterContext(patch('caumax_consulta.agroclimate_controller.results_directory',
                                side_effect=self.results_directory))
        self.enterContext(patch('caumax_consulta.agroclimate_interpretation.AgroclimateRequest.start'))
        self.enterContext(patch('caumax_consulta.basin_runoff_interpretation.BasinRunoffRequest.start'))
        self.enterContext(patch('caumax_consulta.hypsometry_interpretation.HypsometryRequest.start'))
        fixture = self.ui.fixture
        fixture.query = replace(fixture.query, source_kind='free_basin', flow=None, period=None)
        self.dialog = self.ui.fixture.make_dialog()
        self.controller = self.dialog._agroclimate_controller
        widget = self.controller.widget
        self.ui._show(self.dialog)
        self.dialog.resize(390, 650)
        self.ui._select_tab(self.dialog, self.dialog.analysis_tab_ids.index(5))
        controls = (widget.clip_button, widget.export_button, widget.ramp_button,
                    widget.buffer_check, widget.edit_button)
        self.assertEqual([control.text() for control in controls],
                         ['Recortar', 'Exportar', 'Rampa', 'Buffer', 'Editar'])
        self.assertEqual([widget._toolbar.getItemPosition(widget._toolbar.indexOf(control))[0]
                          for control in controls], [0] * len(controls),
                         (widget.width(), [control.sizeHint().width() for control in controls]))
        for control in controls:
            self.assertGreaterEqual(control.width(), control.sizeHint().width())
        self.dialog.resize(520, 650)
        self.prepare()

        self.assertTrue(widget.table.isColumnHidden(_CELLS))
        self.assertGreater(widget._rows['temperature_mean'].cells, 0)
        interpretation = widget.interpretation
        self.assertTrue(interpretation.isVisible())
        self.assertEqual(interpretation.title(), 'Interpretación IA')
        layout = widget.layout()
        self.assertEqual(layout.indexOf(interpretation), layout.indexOf(widget.table) + 1)
        answer = interpretation.answer.text
        message = 'Marca las variables que quieras interpretar.'
        temperature_row = widget._indices['temperature_mean']
        climate_row = widget._indices['papadakis']
        temperature = widget.table.item(temperature_row, 0)
        climate = widget.table.item(climate_row, 0)
        temperature_name = widget.table.item(temperature_row, 2).text()
        climate_name = widget.table.item(climate_row, 2).text()

        widget.focus_key('papadakis')
        self.assertEqual(answer(), message)
        temperature.setCheckState(Qt.Checked)
        self.assertIn(temperature_name, answer())
        self.assertIn('-2', answer())
        self.assertIn(widget.table.item(temperature_row, 4).text(), answer())
        self.assertNotIn(climate_name, answer())
        climate.setCheckState(Qt.Checked)
        self.assertIn(temperature_name, answer())
        self.assertIn(climate_name, answer())
        self.assertIn('Primera clase', answer())
        scroll = self.dialog.body_scroll
        QTest.qWait(120)
        vertical = scroll.verticalScrollBar()
        QTest.keyClick(vertical, Qt.Key_End)
        QTest.keyClick(vertical, Qt.Key_PageUp)
        text = interpretation.answer
        scroll.ensureWidgetVisible(text, 0, 0)
        QTest.qWait(20)
        viewport = scroll.viewport()
        bounds = text.rect().translated(text.mapTo(viewport, QPoint()))
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertTrue(viewport.rect().contains(bounds), (viewport.rect(), bounds))
        temperature.setCheckState(Qt.Unchecked)
        self.assertNotIn(temperature_name, answer())
        self.assertIn(climate_name, answer())

        header = widget.table.horizontalHeader()
        header.sectionClicked.emit(0)
        self.assertIn(temperature_name, answer())
        self.assertIn(climate_name, answer())
        header.sectionClicked.emit(0)
        self.assertEqual(answer(), message)

        temperature.setCheckState(Qt.Checked)
        rows = dict(widget._rows)
        rows['temperature_mean'] = replace(rows['temperature_mean'], value=-3.25)
        widget.set_rows(rows)
        self.assertIn('-3,25', answer())
        self.assertNotIn(climate_name, answer())
        QTest.qWait(700)
        request = interpretation._request
        self.assertIsNotNone(request)
        context = request.context
        self.assertEqual(set(context), {'purpose', 'summary'})
        submitted = json.loads(context['summary'])
        self.assertEqual([(row['variable'], row['valor']) for row in submitted], [(temperature_name, -3.25)])
        self.assertNotIn(str(self.folder), context['summary'])
        self.assertNotIn(self.controller._results['temperature_mean'].source_path, context['summary'])
        widget.set_rows({})
        self.assertIsNone(interpretation._request)
        self.assertNotIn('-3,25', answer())
        self.assertNotIn(climate_name, answer())

    def test_selected_crops_toggle_independently_in_both_basin_dialogs(self):
        key, other = 'temperature_mean', 'papadakis'
        self.enterContext(patch('caumax_consulta.agroclimate_controller.results_directory',
                                side_effect=self.results_directory))
        for dialog in self.ui.dialogs:
            with self.subTest(source=dialog.query.source_kind):
                self.dialog = dialog
                self.ui._show(dialog)
                self.ui._select_tab(dialog, dialog.analysis_tab_ids.index(5))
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
