"""Numerical integration checks for supervised fire scenarios."""
import unittest
import numpy as np
from osgeo import gdal
from caumax_consulta import burn_po, internal_po
from caumax_consulta.clc2000 import clipped_edition
import test_internal_po as fixture


class BurnPoTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.InternalPoTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.configure(20, width=2, height=2)
        self.f.uses = self.f.clc(('31200', self.f.land))
        self.clc = clipped_edition(self.f.uses.features, self.f.analysis.geometry_wkb, self.f.wkt)
        self.grid = dict(width=2, height=2, gt=self.f.transform, wkt=self.f.wkt)

    def simulate(self, scenario, name):
        candidate = burn_po.overlay_crop(self.clc, scenario, self.f.analysis)
        target = self.f.folder / name
        stats = internal_po.compute_internal_po(self.f.analysis, self.f.dem, self.f.soil, candidate, target)
        return stats, gdal.Open(str(target)).ReadAsArray()

    def scenario(self, classes, grid=None):
        return burn_po.make_scenario(np.asarray(classes), grid or self.grid, self.f.analysis, ['2026-07-01','2026-09-01'])

    def test_only_two_high_classes_preserve_low_and_missing(self):
        self.f.soil = self.f.raster('groups.tif', [[1,2],[3,4]])
        baseline = self.f.compute()
        before = gdal.Open(str(self.f.target)).ReadAsArray()
        scenario = self.scenario([[4,3],[2,-1]])
        self.assertAlmostEqual(scenario['burned_pct'],50)
        self.assertAlmostEqual(scenario['observed_pct'],75)
        self.assertFalse(scenario['approved'])
        _, after = self.simulate(scenario, 'after.tif')
        np.testing.assert_array_equal(after, [[15,8], list(before[1])])

    def test_all_groups_official_values(self):
        self.f.soil = self.f.raster('groups.tif', [[1,2],[3,4]])
        scenario = self.scenario([[4,3],[3,4]])
        result, after = self.simulate(scenario, 'all.tif')
        np.testing.assert_array_equal(after, [[15,8],[6,4]])
        self.assertAlmostEqual(result['stats']['mean_mm'],8.25)

    def test_mixed_mdt_cell_weights_area(self):
        grid = dict(self.grid, width=4,height=4,
                    gt=(self.f.transform[0],10,0,self.f.transform[3],0,-10))
        data=np.zeros((4,4),dtype=np.int8);data[0,0]=4
        scenario = self.scenario(data,grid)
        result,after = self.simulate(scenario,'mixed.tif')
        np.testing.assert_allclose(after,[[24.75,31],[31,31]])
        self.assertAlmostEqual(result['stats']['mean_mm'],29.4375)

    def test_reject_other_basin(self):
        s=self.scenario([[3,4],[0,-1]])
        self.f.configure(25,width=2,height=2)
        with self.assertRaises(ValueError):
            burn_po.scenario_geometry(s,self.f.analysis)

    def test_bulk_reclassification_updates_burned_area_and_po(self):
        from caumax_consulta.satellite_burn_review import BurnReview
        self.f.soil = self.f.raster('groups.tif', [[1,2],[3,4]])
        initial = np.array([[1,2],[3,4]], dtype=np.int8)
        review = BurnReview(initial)
        review.assign(review.class_mask(2), 3)
        scenario = self.scenario(review.reviewed)
        self.assertAlmostEqual(scenario['burned_pct'], 100)
        result, after = self.simulate(scenario, 'class_all.tif')
        np.testing.assert_array_equal(after, [[15,8],[6,4]])
        self.assertAlmostEqual(result['stats']['mean_mm'], 8.25)
        review.assign(review.class_mask(3), 2)
        scenario = self.scenario(review.reviewed)
        self.assertAlmostEqual(scenario['burned_pct'], 25)
        self.f.compute()
        before = gdal.Open(str(self.f.target)).ReadAsArray()
        _, after = self.simulate(scenario, 'class_one.tif')
        np.testing.assert_array_equal(after, [[before[0,0],before[0,1]],[before[1,0],4]])
        np.testing.assert_array_equal(review.automatic, initial)
