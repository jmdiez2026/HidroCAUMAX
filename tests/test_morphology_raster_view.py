"""Verify that the 3D texture and selection use the native raster classes."""
import unittest

import numpy as np

from caumax_consulta.morphology_raster_view import native_values, selection_mask
from caumax_consulta.terrain_distribution import RasterData


class MorphologyRasterViewTests(unittest.TestCase):
    def setUp(self):
        values = np.array([[-2., 4., 128.], [0., 4., 64.]], dtype=np.float32)
        valid = np.array([[True, True, False], [True, True, True]])
        self.data = RasterData('tpi', 'm', (100., 200., 130., 220.), values, valid, None, -2., 64., 100.)

    def test_native_sampling_keeps_classes_with_different_terrain_bounds(self):
        terrain = (95., 195., 135., 225.)
        x = np.array([97., 105., 115., 125., 115., 125., 130.])
        y = np.array([215., 215., 215., 215., 205., 205., 205.])
        result = native_values(self.data, terrain, (x - 95.) / 40., (225. - y) / 30.)
        np.testing.assert_array_equal(result, [np.nan, -2., 4., np.nan, 4., 64., np.nan])
        np.testing.assert_array_equal(selection_mask(result, (4., 4., True)),
                                      [False, False, True, False, True, False, False])

    def test_interval_mask_does_not_bleed_into_the_next_bin(self):
        values = np.array([-2., 0., 2., 4., 64., np.nan])
        np.testing.assert_array_equal(selection_mask(values, (-2., 4., False)),
                                      [True, True, True, False, False, False])
        np.testing.assert_array_equal(selection_mask(values, (4., 64., True)),
                                      [False, False, False, True, True, False])
