import math
import unittest

import numpy as np

from caumax_consulta.terrain_drainage import compute_drainage_metric


class TerrainDrainageTests(unittest.TestCase):
    def setUp(self):
        self.directions = np.array([[1, 2, 255, 255], [1, 1, 4, 0], [255, 64, 1, 0]], dtype=np.uint8)
        self.dem = np.array([[15., 11., 0., 0.], [3., 13., 6., 0.], [0., 5., 4., 1.]])
        self.valid = np.isfinite(self.dem)
        self.basin = np.array([[1, 1, 0, 0], [1, 1, 1, 0], [0, 0, 1, 1]], dtype=bool)

    def metric(self, key, **kwargs):
        return compute_drainage_metric(
            key, self.dem, self.valid, self.directions, 2., 4., basin_mask=self.basin, **kwargs)

    def test_slope_follows_pointer_at_rectangular_spacing(self):
        self.valid[2, 2] = False
        result = self.metric('slope')
        self.assertAlmostEqual(result[0, 0], 200.)
        self.assertAlmostEqual(result[0, 1], 500. / math.hypot(2., 4.), places=4)
        self.assertEqual(result[1, 0], 0.)
        self.assertTrue(np.isnan(result[[1, 2, 2], [2, 2, 3]]).all())
        self.assertTrue(np.isnan(result[~self.basin]).all())

    def test_direction_preserves_terminal_zero_and_missing_elevation(self):
        self.valid[2, 2] = False
        result = self.metric('direction')
        np.testing.assert_array_equal(result[self.basin], self.directions[self.basin])
        self.assertTrue(np.isnan(result[~self.basin]).all())

    def test_accumulation_counts_only_active_basin_and_includes_cell(self):
        self.valid[2, 2] = False
        result = self.metric('accumulation')
        np.testing.assert_array_equal(result[self.basin], [1, 2, 1, 2, 5, 6, 7])
        self.assertTrue(np.isnan(result[~self.basin]).all())

    def test_cycle_and_cancellation_remain_detectable(self):
        self.directions[2, 3] = 16
        with self.assertRaisesRegex(ValueError, 'ciclo'):
            self.metric('accumulation')
        with self.assertRaises(InterruptedError):
            self.metric('slope', cancelled=lambda: True)
