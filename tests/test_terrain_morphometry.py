import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.terrain_morphometry import compute_terrain_metric


class TerrainMorphometryTest(unittest.TestCase):
    def test_tri_tpi_and_nodata_neighbourhood(self):
        dem = np.zeros((5, 5))
        dem[2, 2] = 4
        valid = np.ones(dem.shape, dtype=bool)
        tri = compute_terrain_metric('tri', dem, valid, 2, 3)
        tpi = compute_terrain_metric('tpi', dem, valid, 2, 3)
        self.assertAlmostEqual(tri[2, 2], math.sqrt(8 * 4**2), places=5)
        self.assertEqual(tpi[2, 2], 4)
        self.assertEqual(tpi[2, 3], -0.5)
        valid[1, 1] = False
        tri = compute_terrain_metric('tri', dem, valid, 2, 3)
        self.assertTrue(np.isnan(tri[1, 1]))
        self.assertTrue(np.isnan(tri[2, 2]))
        self.assertEqual(tri[2, 3], 4)

    def test_curvatures_differentiate_profile_and_planform_on_rectangular_grid(self):
        y, x = np.indices((7, 7), dtype=float)
        y, x = (y - 3) * 3, (x - 3) * 2
        valid = np.ones(x.shape, dtype=bool)
        for key, along_flow, along_contour in (
                ('profile_curvature', -2 / 2**1.5, 0), ('plan_curvature', 0, -2)):
            with self.subTest(key=key):
                self.assertAlmostEqual(compute_terrain_metric(key, x + x**2, valid,
                                                               2, 3)[3, 3], along_flow)
                self.assertAlmostEqual(compute_terrain_metric(key, x + y**2, valid,
                                                               2, 3)[3, 3], along_contour)
                self.assertEqual(compute_terrain_metric(key, x * 0, valid, 2, 3)[3, 3], 0)

    def test_geomorphon_standard_landform_codes(self):
        y, x = np.indices((13, 13), dtype=float) - 6
        distance = np.hypot(y, x)
        valid = np.ones(x.shape, dtype=bool)
        for dem, expected in ((x * 0, 1), (-distance, 2), (-abs(x), 3), (x, 6),
                              (abs(x), 9), (distance, 10)):
            with self.subTest(expected=expected):
                self.assertEqual(compute_terrain_metric('geomorphons', dem, valid,
                                                         2, 3)[6, 6], expected)

    def test_halo_keeps_local_metrics_consistent_across_tiles(self):
        y, x = np.indices((18, 19), dtype=float)
        dem = x + y + 7 * np.sin(y / 2) * np.cos(x / 2)
        valid = np.ones(dem.shape, dtype=bool)
        valid[6, 5] = False
        for key in ('tri', 'tpi', 'profile_curvature', 'plan_curvature',
                    'geomorphons', 'hillshade'):
            with self.subTest(key=key):
                whole = compute_terrain_metric(key, dem, valid, 2, 3)
                tile = compute_terrain_metric(key, dem[2:17, 1:16], valid[2:17, 1:16], 2, 3)
                np.testing.assert_array_equal(tile[5:-5, 5:-5], whole[7:12, 6:11])
                self.assertTrue(np.isnan(whole[6, 5]))
        flat = compute_terrain_metric('hillshade', dem * 0, valid, 2, 3)
        np.testing.assert_array_equal(flat[9:12, 9:12], np.full((3, 3), 181))

    def test_cancellation(self):
        dem = np.ones((3, 3))
        with self.assertRaises(InterruptedError):
            compute_terrain_metric('geomorphons', dem, dem != 0, 2, 3, cancelled=lambda: True)
