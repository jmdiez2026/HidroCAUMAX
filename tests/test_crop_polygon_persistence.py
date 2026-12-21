"""Editable P₀ outlines travel inside the edited TIFF, including portable projects."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta import crop_edit, portable_project, session_store
from caumax_consulta.crop_editor_dialog import CropEditModel
from caumax_consulta.polygon_drawing import polygon_mask
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.po_clip import clip_po_to_basin
import test_internal_po as internal
import test_session_store as sessions


class CropPolygonPersistenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sessions.SessionStoreTests.setUpClass()

    def setUp(self):
        self.fx = sessions.SessionStoreTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.folder = self.fx.folder
        self.history = dict(polygons=[dict(vertices=[[0., 0.], [1., 0.], [1., 1.], [0., 1.]],
                                           value=41.25, enabled=True)])

    def grid(self, kind):
        src, clip = self.folder / (kind + '.tif'), self.folder / (kind + '-clip.tif')
        self.fx.raster(src, np.full((5, 5), 20.), gdal.GDT_Float64, -9999.)
        a = self.fx.analysis
        clip_po_to_basin(src, a.geometry_wkb, a.crs_wkt, clip, kind=kind)
        return crop_edit.read_edit_grid(clip, src, kind, basin_fingerprint(a))

    def test_task_snapshot_clear_and_independent_geotiff(self):
        for kind in ('po', 'po500', 'pd'):
            with self.subTest(kind=kind):
                grid = self.grid(kind)
                self.assertEqual(grid.polygon_history, {})
                grid.polygon_history = deepcopy(self.history)
                path = self.folder / (kind + '-edited.tif')
                task = crop_edit.CropEditTask(self.fx.analysis, grid, {(0, 0): 41.25},
                                               path, None, lambda *_: None, keep_grid=True)
                grid.polygon_history['polygons'][0]['value'] = 999
                self.assertTrue(task.run(), task.error)
                expected = {} if kind == 'pd' else self.history
                self.assertEqual(task.saved_grid.polygon_history, expected)
                self.assertFalse(Path(str(path) + '.aux.xml').exists())
                reopened = crop_edit.read_edit_grid(path, grid.source, kind, grid.fingerprint,
                                                     expected_sha256=task.result['edited_clip_sha256'])
                self.assertEqual(reopened.polygon_history, expected)
                self.assertEqual(reopened.physical(0, 0), 41.25)
                reopened.polygon_history = {}
                cleared = path.with_suffix('.cleared.tif')
                crop_edit.prepare_edited_clip(self.fx.analysis, reopened, {(0, 0): 20.}, cleared)
                self.assertIsNone(gdal.Open(str(cleared)).GetMetadataItem(crop_edit._POLYGON_TAG))

    def test_portable_project_rebinds_original_and_keeps_history(self):
        grid = self.grid('po')
        model = CropEditModel(grid)
        vertices = [(0., 0.), (1., 0.), (1., 1.), (0., 1.)]
        model.apply_operation(polygon_mask(grid.raw.shape, vertices), 'value', '41,25', vertices=vertices)
        edited = self.folder / 'edited.tif'
        stats = crop_edit.prepare_edited_clip(self.fx.analysis, grid, model.edits, edited)
        hydro = self.fx.basin_hydrology_fixture()
        hydro.update(po_source='adr100', p0_result=stats)
        saved = session_store.load_session(self.fx.save(state=dict(self.fx.state, basin_hydrology=hydro)))
        path = self.folder / 'Polígonos.hidrocuenca'
        portable_project.save_saved_basin(saved, path)
        for original in (grid.source, grid.path, edited):
            original.unlink()
        with patch.object(portable_project, 'results_directory', return_value=self.folder):
            project = portable_project.unpack_project(path)
        record = project.saved.smoothing_state['basin_hydrology']['p0_result']
        self.assertTrue(Path(record['edited_clip_path']).is_relative_to(project.folder))
        recovered = crop_edit.read_edit_grid(record['edited_clip_path'], record['source_path'],
                                              'po', grid.fingerprint, expected_sha256=record['edited_clip_sha256'])
        self.assertEqual(recovered.polygon_history, grid.polygon_history)
        self.assertEqual(recovered.physical(0, 0), 41.25)
        self.assertEqual(record['mean_mm'], stats['mean_mm'])
        restored = CropEditModel(recovered)
        first, = restored.patches.rows()
        restored.patches.change(first, enabled=False)
        self.assertEqual(restored.edits, {(0, 0): 20.})
        restored.patches.change(first, enabled=True)
        self.assertEqual(restored.edits, {})
        restored.patches.change(first, values=39.)
        self.assertEqual(restored.edits, {(0, 0): 39.})

    def test_history_only_save_does_not_round_a_scaled_cell(self):
        grid = self.grid('po')
        ds = gdal.Open(str(grid.source), gdal.GA_Update)
        ds.GetRasterBand(1).SetScale(.01)
        ds.GetRasterBand(1).SetOffset(.5)
        ds = None
        grid = crop_edit.read_edit_grid(grid.path, grid.source, 'po', grid.fingerprint)
        grid.polygon_history = self.history
        grid.polygon_history['polygons'][0]['enabled'] = False
        target = self.folder / 'history-only.tif'
        crop_edit.prepare_edited_clip(self.fx.analysis, grid, {(0, 0): grid.physical(0, 0)}, target)
        restored = crop_edit.read_edit_grid(target, grid.source, 'po', grid.fingerprint)
        np.testing.assert_array_equal(restored.raw, grid.raw)
        self.assertEqual(restored.polygon_history, grid.polygon_history)

    def test_internal_po_resize_keeps_values_without_misaligned_outlines(self):
        fx = internal.InternalPoTests()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        fx.configure(5, boundary=(2, 2, 4, 4))
        fx.uses = fx.clc(('112', fx.land), outer=(('312', (0, 0, 6, 6)),))
        fx.compute(buffer_metres=5)
        grid = fx.edit_grid(fx.target, 5)
        grid.polygon_history = self.history
        task = crop_edit.CropEditTask(fx.analysis, grid, {(0, 0): 41.25}, fx.folder / 'edited.tif',
                                       None, lambda *_: None, keep_grid=True)
        self.assertTrue(task.run(), task.error)
        self.assertEqual(task.saved_grid.polygon_history, self.history)
        larger = fx.folder / 'larger.tif'
        fx.compute(larger, buffer_metres=10)
        new = fx.edit_grid(larger, 10)
        target = fx.folder / 'resized.tif'
        crop_edit.transplant_internal_po_edits(fx.analysis, task.saved_grid, new, target)
        moved = crop_edit.read_edit_grid(target, larger, 'po_internal', new.fingerprint)
        self.assertEqual(moved.physical(1, 1), 41.25)
        self.assertEqual(moved.polygon_history, {})

    def test_malformed_and_oversized_history_is_rejected(self):
        grid = self.grid('po')
        grid.polygon_history = self.history
        target = self.folder / 'edited.tif'
        with patch.object(crop_edit, '_MAX_POLYGON_JSON', 12), self.assertRaises(ValueError):
            crop_edit.prepare_edited_clip(self.fx.analysis, grid, {(0, 0): 41.25}, target)
        self.assertFalse(target.exists())
        crop_edit.prepare_edited_clip(self.fx.analysis, grid, {(0, 0): 41.25}, target)
        with patch.object(crop_edit, '_MAX_POLYGON_JSON', 12), self.assertRaises(ValueError):
            crop_edit.read_edit_grid(target, grid.source, 'po', grid.fingerprint)
        for value in ('not JSON', '[]', '{"version":1,"grid":{},"history":[]}'):
            ds = gdal.Open(str(target), gdal.GA_Update)
            ds.SetMetadataItem(crop_edit._POLYGON_TAG, value)
            ds = None
            with self.subTest(value=value), self.assertRaises(ValueError):
                crop_edit.read_edit_grid(target, grid.source, 'po', grid.fingerprint)
