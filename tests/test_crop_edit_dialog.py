"""Functional Qt/QGIS editing and session lifecycle, on disposable rasters."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np
from qgis.PyQt.QtWidgets import QDialog

import test_rational_basin_dialog as fixture
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.crop_editor_dialog import CropEditorDialog
from caumax_consulta.session_store import load_session, save_session


class CropEditDialogTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = self.case.dialog
        self.widget = self.dialog.basin_hydrology_widget
        self.folder = self.case.fixture.folder
        self.project = self.case.project
        self.case.iface.messageBar = lambda: self.bar
        self.bar = Mock()
        # The fixture renders a stable 25 m basin but does not request the
        # optional climate calculation. Start it explicitly, as the user does
        # through the live dialog, then complete the actual QgsTask.
        self.dialog._calculate_basin_hydrology('both')
        calculation = self.case.manager.tasks[-1]
        calculated = calculation.run()
        self.assertTrue(calculated, calculation.error)
        calculation.finished(calculated)
        self.dialog._auto_hydrology_timer.stop()
        self.warnings = patch('caumax_consulta.basin_dialog.QMessageBox.warning').start()
        self.addCleanup(patch.stopall)
        output = patch('caumax_consulta.basin_dialog.results_directory', return_value=self.folder)
        output.start()
        self.addCleanup(output.stop)
        self.originals = {p: Path(p).read_bytes() for p in
                          [self.case.sources['p0'], *self.case.sources['rainfall'].values()]}

    def crop(self, kind):
        if kind == 'po':
            self.dialog._clip_po_to_basin()
        else:
            self.dialog._clip_pd_to_basin(self.widget.selected_pd_period())
        task = self.case.manager.tasks[-1]
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        return getattr(self.dialog, '_' + kind + '_clip_path')

    def begin_edit(self, kind, value=1000):
        def accept(editor):
            row, col = np.argwhere(editor.model.grid.valid)[0]
            self.assertTrue(editor.model.setData(editor.model.index(int(row), int(col)), str(value)))
            return QDialog.Accepted
        with patch.object(CropEditorDialog, 'exec_', accept):
            self.dialog._edit_clipped_raster(kind)
        task = self.dialog._clip_edit_task
        self.assertIsInstance(task, CropEditTask, str(self.warnings.call_args))
        self.assertFalse(self.widget.po_edit_button.isEnabled())
        self.assertFalse(self.widget.pd_edit_button.isEnabled())
        return task

    def finish_edit(self, task):
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        self.assertIsNone(self.dialog._clip_edit_task)

    def assert_originals(self):
        for path, data in self.originals.items():
            self.assertEqual(Path(path).read_bytes(), data)

    def test_edit_po_and_pd_preserves_native_calculator_and_root_layers(self):
        native_before = deepcopy(self.dialog.query.rational_context)
        native_flow = self.dialog.query.flow
        tree = self.project.layerTreeRoot()
        official = tree.addGroup('CAUMAX_CAPAS')
        bridge = self.project.layerTreeRegistryBridge()
        bridge.setLayerInsertionPoint(official, 0)
        self.addCleanup(bridge.setLayerInsertionPoint, tree, 0)
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                path = self.crop(kind)
                old_layer = next(l for l in self.project.mapLayers().values() if l.source() == str(path))
                old_id = old_layer.id()
                old_layer.renderer().setOpacity(.42)
                tree.findLayer(old_id).setItemVisibilityChecked(False)
                before = self.widget.snapshot()
                task = self.begin_edit(kind)
                self.finish_edit(task)
                self.assertNotIn(old_id, self.project.mapLayers())
                layer = next(l for l in self.project.mapLayers().values() if l.source() == str(task.path))
                node = tree.findLayer(layer.id())
                self.assertIs(node.parent(), tree)
                self.assertFalse(node.itemVisibilityChecked())
                self.assertAlmostEqual(layer.renderer().opacity(), .42)
                self.assertTrue(layer.name().endswith(' · Editado'))
                after = self.widget.snapshot()
                if kind == 'po':
                    self.assertNotEqual(before['p0_result']['mean_mm'], after['p0_result']['mean_mm'])
                    self.assertEqual(before['rainfall_results'], after['rainfall_results'])
                else:
                    self.assertEqual(before['p0_result'], after['p0_result'])
                    for period in ('2', '5', '10', '25', '500'):
                        self.assertEqual(before['rainfall_results'][period], after['rainfall_results'][period])
        self.assertEqual(official.children(), [])
        self.assertEqual(self.dialog.query.rational_context, native_before)
        self.assertEqual(self.dialog.query.flow, native_flow)
        self.assert_originals()

    def test_cancel_editor_and_running_task_preserves_previous_state(self):
        path = self.crop('po')
        before = self.widget.snapshot()
        with patch.object(CropEditorDialog, 'exec_', return_value=QDialog.Rejected):
            self.dialog._edit_clipped_raster('po')
        self.assertIsNone(self.dialog._clip_edit_task)
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        self.dialog._cancel_basin_hydrology()
        task.finished(False)
        self.assertFalse(task.path.exists())
        self.assertEqual(self.widget.snapshot(), before)
        self.assertEqual(self.dialog._po_clip_path, path)
        self.assert_originals()

    def test_period_change_discards_pending_pd_edit(self):
        self.crop('pd')
        before = self.widget.snapshot()
        task = self.begin_edit('pd')
        self.assertTrue(task.run(), task.error)
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        task.finished(True)
        self.assertFalse(task.path.exists())
        self.assertEqual(self.widget.snapshot(), before)
        self.assertIsNone(self.dialog._pd_clip_path)
        self.assert_originals()

    def test_recalculation_cannot_race_with_an_edit(self):
        self.crop('po')
        task = self.begin_edit('po')
        count = len(self.case.manager.tasks)
        self.dialog._calculate_basin_hydrology('both')
        self.assertEqual(len(self.case.manager.tasks), count)
        self.finish_edit(task)

    def test_publication_failure_restores_stats_and_old_layer(self):
        path = self.crop('po')
        before, layers = self.widget.snapshot(), set(self.project.mapLayers())
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        with patch.object(self.dialog, '_cache_variant_state', side_effect=ValueError('fallo simulado')):
            task.finished(True)
        self.assertTrue(self.warnings.called)
        self.assertEqual(self.widget.snapshot(), before)
        self.assertEqual(self.dialog._po_clip_path, path)
        self.assertEqual(set(self.project.mapLayers()), layers)
        self.assertFalse(task.path.exists())
        self.assert_originals()

    def test_save_reopen_and_switch_pd_period_preserves_each_edit(self):
        for kind in ('po', 'pd'):
            self.crop(kind)
            self.finish_edit(self.begin_edit(kind))
        snapshot = self.widget.snapshot()
        state = self.dialog.get_smoothing_state()
        path = self.folder/'edicion.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        saved = load_session(path)
        reopened = self.case.make_dialog(saved)
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), snapshot)
        self.assertTrue(reopened.basin_hydrology_widget.po_edit_button.isEnabled())
        self.assertTrue(reopened.basin_hydrology_widget.pd_edit_button.isEnabled())
        edited = self.dialog._pd_clip_path
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(100))
        self.dialog._clip_pd_to_basin(100)
        self.assertEqual(self.dialog._pd_clip_path, edited)
        self.assertEqual(self.widget.snapshot(), snapshot)
        self.assert_originals()

    def test_unchanged_surface_preserves_edits_but_other_geometry_does_not(self):
        self.crop('po')
        self.finish_edit(self.begin_edit('po'))
        before = self.widget.snapshot()['p0_result']
        self.dialog._queue_smoothing()
        self.dialog._smoothing_timer.stop()
        self.dialog._update_smoothing()
        surface = next(task for task in reversed(self.case.manager.tasks)
                       if not isinstance(task, CropEditTask))
        self.case.publish(surface)
        self.assertEqual(self.widget.snapshot()['p0_result'], before)
        self.dialog.smooth_check.setChecked(True)
        self.dialog.smoothing_degree.setValue(21)
        self.dialog._smoothing_timer.stop()
        self.dialog._update_smoothing()
        surface = next(task for task in reversed(self.case.manager.tasks)
                       if task is not surface and not isinstance(task, CropEditTask))
        self.case.publish(surface)
        self.assertNotIn('edited_clip_path', self.widget.snapshot()['p0_result'])

    def test_close_cancels_edit_and_preserves_existing_crop(self):
        path = self.crop('po')
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        self.dialog.dispose()
        task.finished(True)
        self.assertFalse(task.path.exists())
        self.assertTrue(path.is_file())
        self.assert_originals()

    def test_clean_layers_removes_the_edit_copy_not_the_official_raster(self):
        self.crop('po')
        task = self.begin_edit('po')
        self.finish_edit(task)
        from caumax_consulta.generated_cleanup import delete_generated, deletion_plan

        plan = deletion_plan(self.project, roots=[])
        self.assertIn(str(task.path.resolve()), plan['files'])
        # This dialog fixture uses a list-backed task manager so asynchronous
        # work can be completed synchronously. Cleanup itself is real.
        with patch('caumax_consulta.generated_cleanup._cancel_plugin_tasks'):
            result = delete_generated(plan, self.project)
        self.assertFalse(task.path.exists())
        self.assertFalse(result['failed'], result['failed'])
        self.assert_originals()


if __name__ == '__main__':
    unittest.main()
