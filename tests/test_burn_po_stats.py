"""Comparison on the MDT grid, including fractional cells and missing P₀."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import burn_po, internal_po
from caumax_consulta.burn_po_stats import build_comparison
import test_internal_po as fixture


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.InternalPoTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.configure(20, width=2, height=2)

    def scenario(self, classes, gt=None):
        grid = dict(width=len(classes[0]), height=len(classes), gt=gt or self.f.transform, wkt=self.f.wkt)
        return burn_po.make_scenario(classes, grid, self.f.analysis, ['2026-07-01', '2026-09-01'])

    def pair(self, a, b, **kwargs):
        return SimpleNamespace(initial=self.f.raster('initial.tif', a),
                               supervised=self.f.raster('supervised.tif', b, **kwargs))

    def test_histogram_and_tolerance_across_blocks(self):
        pair = self.pair([[10, 10], [10, 10]], [[8, 9], [11, 12]])
        scenario = self.scenario([[4, 3], [0, 2]])
        with patch.object(internal_po, '_BLOCK', 1):
            data = build_comparison(pair, self.f.analysis, scenario)
        self.assertEqual(data['gt'], self.f.transform)
        self.assertEqual(data['difference'].dtype, np.float32)
        np.testing.assert_array_equal(data['difference'], [[-2, -1], [1, 2]])
        zones = data['zones']
        self.assertEqual(list(zones), ['Cuenca', 'Zona quemada', 'Resto de cuenca'])
        np.testing.assert_array_equal(zones['Zona quemada'].mask, [[True, True], [False, False]])
        stats = zones['Cuenca'].stats(1)
        self.assertEqual((stats['loss_pct'], stats['stable_pct'], stats['gain_pct']), (25, 50, 25))
        self.assertEqual(stats['stable_ha'], .08)
        self.assertEqual(zones['Cuenca'].stats(2)['stable_pct'], 100)
        self.assertEqual(zones['Zona quemada'].stats(0)['difference_mm'], -1.5)
        self.assertEqual(zones['Resto de cuenca'].stats(0)['difference_mm'], 1.5)
        for invalid in (-1, float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                zones['Cuenca'].stats(invalid)

    def test_weights_clip_perimeter_and_basin_on_different_grids(self):
        self.f.configure(20, width=2, height=2, boundary=(.25, 0, 2, 2))
        pair = self.pair([[20, 10], [20, 10]], [[8, 10], [20, 10]])
        # Half a cell wide, but only one quarter falls inside the basin.
        gt = (self.f.origin[0], 10, 0, self.f.origin[1], 0, -20)
        scenario = self.scenario([[4, 0, 0, 0], [0, 0, 0, 0]], gt)
        zones = build_comparison(pair, self.f.analysis, scenario)['zones']
        all_cells = zones['Cuenca'].stats(0)
        burned = zones['Zona quemada'].stats(0)
        other = zones['Resto de cuenca'].stats(0)
        self.assertAlmostEqual(all_cells['area_ha'], .14)
        self.assertAlmostEqual(all_cells['valid_ha'], .14)
        self.assertAlmostEqual(all_cells['initial_mm'], (600 * 20 + 800 * 10) / 1400)
        self.assertAlmostEqual(all_cells['difference_mm'], -12 * 300 / 1400)
        self.assertAlmostEqual(burned['loss_ha'], .01)
        self.assertAlmostEqual(other['loss_ha'], .02)
        self.assertAlmostEqual(burned['valid_ha'] + other['valid_ha'], all_cells['valid_ha'])
        self.assertTrue(zones['Zona quemada'].mask[0, 0] and zones['Resto de cuenca'].mask[0, 0])

    def test_exact_20_m_fire_pixel_split_across_four_25_m_cells(self):
        self.f.configure(25, width=2, height=2)
        pair = self.pair([[10, 10], [10, 10]], [[9, 8], [13, 14]])
        gt = (self.f.origin[0], 20, 0, self.f.origin[1], 0, -20)
        scenario = self.scenario([[0, 0, 0], [0, 3, 0], [0, 0, 0]], gt)
        with patch.object(internal_po, '_BLOCK', 1):
            zones = build_comparison(pair, self.f.analysis, scenario)['zones']
        burned = zones['Zona quemada'].stats(0)
        # Areas of the four intersected parts are 25, 75, 75 and 225 m².
        self.assertAlmostEqual(burned['valid_ha'], .04)
        self.assertAlmostEqual(burned['loss_pct'], 25)
        self.assertAlmostEqual(burned['difference_mm'], 2.375)
        self.assertAlmostEqual(zones['Resto de cuenca'].stats(0)['valid_ha'], .21)

    def test_missing_and_zero_are_distinct_and_stats_use_common_support(self):
        pair = self.pair([[0, -9999], [3, 10]], [[2, 4], [-9999, -1]])
        data = build_comparison(pair, self.f.analysis, self.scenario([[0, 4], [3, 3]]))
        np.testing.assert_equal(data['initial'], [[0, np.nan], [3, 10]])
        np.testing.assert_equal(data['supervised'], [[2, 4], [np.nan, np.nan]])
        np.testing.assert_equal(data['difference'], [[2, np.nan], [np.nan, np.nan]])
        whole = data['zones']['Cuenca'].stats(0)
        self.assertEqual(whole['coverage_pct'], 25)
        self.assertEqual((whole['initial_mm'], whole['supervised_mm'], whole['gain_pct']), (0, 2, 100))
        empty = data['zones']['Zona quemada'].stats(0)
        self.assertEqual(empty['coverage_pct'], 0)
        self.assertEqual(empty['stable_ha'], 0)
        for key in ('initial_mm', 'supervised_mm', 'difference_mm', 'loss_pct', 'stable_pct', 'gain_pct'):
            self.assertIsNone(empty[key])

    def test_scale_offset_mask_and_zones_without_area(self):
        pair = self.pair([[10, 10], [10, 10]], [[6, 6], [6, 6]])
        dataset = gdal.Open(str(pair.supervised), gdal.GA_Update)
        band = dataset.GetRasterBand(1)
        band.SetScale(2.)
        band.SetOffset(-1.)
        band.CreateMaskBand(gdal.GMF_PER_DATASET)
        band.GetMaskBand().WriteArray(np.array([[255, 0], [255, 255]], np.uint8))
        band = dataset = None
        data = build_comparison(pair, self.f.analysis, self.scenario([[4, 4], [3, 3]]))
        self.assertNotIn('Resto de cuenca', data['zones'])
        stats = data['zones']['Zona quemada'].stats(1)
        self.assertEqual(stats['coverage_pct'], 75)
        self.assertEqual(stats['supervised_mm'], 11)
        self.assertEqual(stats['stable_pct'], 100)
        data = build_comparison(pair, self.f.analysis, self.scenario([[0, 0], [1, 2]]))
        self.assertNotIn('Zona quemada', data['zones'])

    def test_reject_grid_crs_mismatch_and_cancel(self):
        scenario = self.scenario([[4, 3], [0, 2]])
        a = [[0, 0], [1, 1]]
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25831)
        pair = self.pair(a, a, gt=(360001, 20, 0, 4600000, 0, -20))
        with self.assertRaisesRegex(ValueError, 'misma malla'):
            build_comparison(pair, self.f.analysis, scenario)
        with self.assertRaisesRegex(ValueError, 'CRS'):
            build_comparison(self.pair(a, a, wkt=crs.ExportToWkt()), self.f.analysis, scenario)
        with self.assertRaisesRegex(ValueError, 'misma malla'):
            build_comparison(self.pair(a, [[1, 2]]), self.f.analysis, scenario)
        with self.assertRaises(InterruptedError):
            build_comparison(self.pair(a, a), self.f.analysis, scenario, cancelled=lambda: True)
