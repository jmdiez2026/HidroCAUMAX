"""Applying and restoring fire scenarios with the Umbral Po tab hidden."""
from types import MethodType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import QgsApplication, QgsProject

from caumax_consulta import internal_po_controller as controller
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.basin_hydrology_widget import BasinHydrologyWidget
from caumax_consulta.po_auto_preview import AutoPoPreview
import test_burn_po as fixture


class BurnPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        case = fixture.BurnPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        f = self.f = case.f
        self.scenario = case.scenario([[4, 3], [0, -1]])
        self.scenario['approved'] = True
        d = self.dialog = QDialog()
        self.addCleanup(d.deleteLater)
        d.analysis = f.analysis
        d.query = SimpleNamespace(dem_path=f.dem)
        d._disposed = d._resolution_pending = d._surface_pending = False
        d._saving_project = d._delineation_cleared = False
        d._surface_valid = True
        d._clip_editor = d._clip_edit_task = d._po_internal_clip_task = None
        d._po_internal_visible_path = d._po_internal_clip_path = None
        d._po_internal_clip_fingerprint = basin_fingerprint(f.analysis)
        w = d.basin_hydrology_widget = BasinHydrologyWidget(d)
        w.enable_internal_po()
        d._clc2000_controller = SimpleNamespace(
            result=case.clc, crop_changed=Mock(), _source_path=None, uses_cnig_archive=False,
            key=(d._po_internal_clip_fingerprint, f.analysis.cell_width, f.analysis.cell_height))
        d._po_kind = lambda source: 'po_internal'
        d._crop_record = lambda kind, period=None: w.snapshot().get('po_internal_result') or {}
        d._active_clip_layer = lambda kind: None
        d._basin_hydrology_busy = lambda: False
        d._can_start_official_crop = lambda kind: True
        d._cancel_po_preview_task = Mock()
        d._start_official_crop = Mock()
        d._track_working_crop = Mock()
        d._restore_crop_actions = Mock()
        c = d._internal_po_controller = controller.InternalPoController(d)
        self.addCleanup(c.dispose)
        a = d._po_auto_preview = AutoPoPreview(d)
        self.addCleanup(a.dispose)
        w.set_analysis(f.analysis)
        w.set_po_soil_choice(dict(active='hysogs', checked=['hysogs']))
        w.set_po_source('adr100')
        w.po_internal_buffer_check.setChecked(True)
        a._removed_sources.add('internal')
        self.jobs = []
        self.enterContext(patch.object(controller, 'inputs', return_value={'hysogs': f.soil}))
        self.enterContext(patch.object(controller, 'results_directory', return_value=f.folder))
        self.enterContext(patch.object(controller, 'register_dataset'))
        self.enterContext(patch.object(controller.QgsApplication, 'taskManager',
                                     return_value=SimpleNamespace(addTask=self.jobs.append)))

    def complete(self):
        c = self.dialog._internal_po_controller
        c.timer.stop()
        c._calculate()
        self.assertTrue(self.jobs, self.dialog.basin_hydrology_widget.po_internal_status_label.text())
        job = self.jobs.pop()
        self.assertTrue(job.run(), job.error)
        job.finished(True)
        self.dialog._po_auto_preview.sync()
        return job

    def test_apply_and_restore_update_mean_and_request_fresh_basin_rasters(self):
        d = self.dialog
        w, a, c = d.basin_hydrology_widget, d._po_auto_preview, d._internal_po_controller
        self.assertFalse(w.isVisible())
        c.apply_burn(self.scenario)
        self.assertTrue(a.started)
        self.assertFalse(a.removed_by_user('internal'))
        self.assertFalse(w.buffer_visible('po_internal'))
        self.assertEqual(w.selected_po_source(), 'internal')
        self.assertIsNone(d._po_internal_clip_fingerprint)
        job = self.complete()
        self.assertEqual(w.snapshot()['po_internal_result']['mean_mm'], 18.5)
        self.assertIn('18,50', w.po_internal_label.text())
        self.assertTrue(w.snapshot()['po_internal_info']['burn_scenario']['approved'])
        request = d._start_official_crop.call_args.kwargs
        self.assertEqual(request['source'], str(job.path))
        self.assertEqual(request['buffer_override'], 0)
        self.assertTrue(request['automatic'])
        self.assertTrue(a.is_current(request['request_key']))

        # A later user deletion still suppresses spontaneous map recreation.
        d._po_internal_visible_path = job.path
        a._pending_removals['internal'] = ('po_internal', job.path)
        d._start_official_crop.reset_mock()
        a.sync()
        d._start_official_crop.assert_not_called()
        c.clear_burn()
        self.assertFalse(a.is_current(request['request_key']))
        restored = self.complete()
        self.assertNotEqual(job.path, restored.path)
        self.assertEqual(w.snapshot()['po_internal_result']['mean_mm'], 31.)
        self.assertNotIn('burn_scenario', w.snapshot()['po_internal_info'])
        self.assertEqual(d._start_official_crop.call_args.kwargs['source'], str(restored.path))

    def test_unapproved_proposal_does_not_change_map_or_selection(self):
        d = self.dialog
        with self.assertRaises(ValueError):
            d._internal_po_controller.apply_burn(dict(self.scenario, approved=False))
        self.assertEqual(d.basin_hydrology_widget.selected_po_source(), 'adr100')
        self.assertFalse(d._po_auto_preview.started)
        d._start_official_crop.assert_not_called()

    def test_real_clip_and_fire_renderer_in_hidden_group(self):
        from caumax_consulta import basin_dialog, po_layer_group
        d = self.dialog
        project = QgsProject()
        self.addCleanup(project.clear)
        self.enterContext(patch.object(QgsProject, 'instance', return_value=project))
        self.enterContext(patch.object(basin_dialog, 'results_directory', return_value=self.f.folder))
        self.enterContext(patch('caumax_consulta.boundary_layers.storage_directory',
                                return_value=self.f.folder))
        self.enterContext(patch('caumax_consulta.generated_cleanup.register_dataset'))
        d._po_internal_clip_generation = 0
        d._clip_styles = {'po_internal': dict(key='terrain', fixed_range=None)}
        d.iface = Mock()
        for name in ('_start_official_crop', '_official_crop_finished', '_active_clip_layer',
                     '_apply_clip_style', '_supervised_po_clip', '_po_reference_view_mdt'):
            setattr(d, name, MethodType(getattr(basin_dialog.BasinDialog, name), d))
        for name in ('_cache_variant_state', '_forget_crop_preview', '_retire_working_crop',
                     '_prune_po_previews'):
            setattr(d, name, Mock())
        group = po_layer_group.group(project)
        group.setItemVisibilityChecked(False)

        def finish_clip():
            self.complete()
            task = self.jobs.pop()
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            layer = d._active_clip_layer('po_internal')
            self.assertIsNotNone(layer, d.iface.messageBar().pushMessage.call_args)
            node = group.findLayer(layer.id())
            self.assertIsNotNone(node)
            self.assertEqual(node.parent().name(), 'HidroCAUMAX · Umbral Po')
            self.assertTrue(node.isVisible())
            self.assertEqual(len(project.mapLayers()), 1)
            return layer, gdal.Open(str(task.result)).ReadAsArray()

        d._internal_po_controller.apply_burn(self.scenario)
        layer, values = finish_clip()
        self.assertEqual(layer.name(), 'HidroCAUMAX · Umbral Po interno CLC-HYSOGs · Reclasificado')
        self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'), 'burned')
        self.assertTrue(layer.customProperty('HidroCAUMAX/po_supervised'))
        np.testing.assert_array_equal(values, [[6, 6], [31, 31]])
        d._internal_po_controller.clear_burn()
        original, values = finish_clip()
        self.assertEqual(original.customProperty('HidroCAUMAX/ramp_key'), 'terrain')
        self.assertNotIn('Reclasificado', original.name())
        np.testing.assert_array_equal(values, [[31, 31], [31, 31]])
