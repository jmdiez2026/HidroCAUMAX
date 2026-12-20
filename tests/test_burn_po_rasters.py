"""Verify that fire comparisons reuse and own the exact active GeoTIFFs."""
import gc
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta import burn_po, internal_po
from caumax_consulta.igme_hydrogeology_source import IGME_SOURCE_ID
import test_burn_po as fixture


class ComparisonRasterTests(unittest.TestCase):
    def setUp(self):
        case = fixture.BurnPoTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        f = self.f = case.f
        igme = SimpleNamespace(source_id=IGME_SOURCE_ID, crs_wkt=f.wkt, features=[
            SimpleNamespace(code='C-A', family='C', geometry_wkb=f.analysis.geometry_wkb)])
        self.sources = dict(hysogs=f.soil, igme=igme)
        self.args = (f.analysis, f.dem, self.sources, case.clc,
                     dict(checked=['hysogs', 'igme'], active='igme', aggregate='mean'),
                     {}, np.array([[3, 4], [2, -1]]), case.grid, ['2026-07-01', '2026-09-01'])

    def test_only_active_method_is_saved_and_no_cells_are_recomputed(self):
        with patch.object(internal_po, 'compute_internal_po', wraps=internal_po.compute_internal_po) as run:
            result = burn_po.evaluate(*self.args, keep_rasters=True)
        pair = result['rasters']
        self.addCleanup(pair.close)
        self.assertEqual(run.call_count, 4)
        self.assertEqual(set(pair.initial.parent.iterdir()), {pair.initial, pair.supervised})
        self.assertNotEqual(result['adjusted']['igme']['mean_mm'], result['adjusted']['hysogs']['mean_mm'])
        arrays = []
        for path, key in ((pair.initial, 'baseline'), (pair.supervised, 'adjusted')):
            ds = gdal.Open(str(path))
            self.assertEqual(ds.GetGeoTransform(), self.f.transform)
            self.assertTrue(ds.GetSpatialRef().IsSame(self.f.crs))
            self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), -9999)
            self.assertTrue(ds.GetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT'))
            arrays.append(ds.ReadAsArray())
            self.assertAlmostEqual(arrays[-1].mean(), result[key]['igme']['mean_mm'])
            ds = None
        np.testing.assert_array_equal(arrays[1], [[15, 15], list(arrays[0][1])])
        pair.close()
        pair.close()
        self.assertFalse(pair.initial.parent.exists())
        self.assertTrue(self.f.dem.exists())
        self.assertTrue(self.f.soil.exists())

    def test_default_and_discarded_results_leave_no_temporary_rasters(self):
        self.assertNotIn('rasters', burn_po.evaluate(*self.args))
        result = burn_po.evaluate(*self.args, keep_rasters=True)
        directory = result['rasters'].initial.parent
        del result
        gc.collect()
        self.assertFalse(directory.exists())

    def test_cancellation_after_first_raster_removes_the_work_directory(self):
        paths = []
        compute = internal_po.compute_internal_po

        def finish_first(*args, **kwargs):
            output = compute(*args, **kwargs)
            paths.append(args[4])
            return output

        with patch.object(internal_po, 'compute_internal_po', side_effect=finish_first):
            with self.assertRaises(InterruptedError):
                burn_po.evaluate(*self.args, keep_rasters=True, cancelled=lambda: bool(paths))
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0].parent.exists())

    def test_failed_second_move_removes_partial_pair(self):
        moved = []
        rename = Path.rename

        def fail_second(path, target):
            if moved:
                raise OSError('Second raster unavailable')
            moved.append(rename(path, target))
            return moved[0]

        with patch.object(Path, 'rename', fail_second):
            with self.assertRaisesRegex(OSError, 'Second raster'):
                burn_po.evaluate(*self.args, keep_rasters=True)
        self.assertFalse(moved[0].parent.exists())
