"""Metric display masks on the sampled terrain grid."""
import unittest

import numpy as np
from osgeo import ogr, osr

from caumax_consulta import morphology_buffer as buffer
from caumax_consulta.morphology_relief import Terrain


class MorphologyBufferTests(unittest.TestCase):
    def setUp(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        self.wkt = crs.ExportToWkt()
        geometry = ogr.CreateGeometryFromWkt(
            'MULTIPOLYGON (((400000 4600000,400040 4600000,400040 4600040,400000 4600040,400000 4600000),'
            '(400010 4600010,400010 4600030,400030 4600030,400030 4600010,400010 4600010)),'
            '((400060 4600000,400070 4600000,400070 4600010,400060 4600010,400060 4600000)))')
        self.geometry = bytes(geometry.ExportToWkb())
        # Display sampling may have unequal cell dimensions after downsampling.
        heights = np.arange(16*45, dtype=np.float32).reshape(16, 45)
        heights[self.cell(5, 22)] = np.nan
        pixels = np.full((16, 45, 4), 255, np.uint8)
        self.terrain = Terrain((399990, 4599988, 400080, 4600052), heights, pixels)

    @staticmethod
    def cell(x, y):
        return (50-y)//4, (x+9)//2

    def test_round_fringe_preserves_holes_islands_nodata_and_source(self):
        source = self.terrain
        heights, pixels = source.heights.copy(), source.pixels.copy()
        strict, expanded = (buffer.clip_terrain(source, self.geometry, distance, self.wkt)
                            for distance in (0, 6))
        for surface in (strict, expanded):
            self.assertEqual(surface.extent, source.extent)
            self.assertEqual(surface.heights.shape, source.heights.shape)
            self.assertEqual(surface.heights.dtype, source.heights.dtype)
            visible = np.isfinite(surface.heights)
            np.testing.assert_array_equal(visible, surface.pixels[:, :, 3] == 255)
            np.testing.assert_array_equal(surface.heights[visible], heights[visible])
            self.assertFalse(visible[self.cell(5, 22)])    # missing elevation
            self.assertTrue(visible[self.cell(65, 6)])    # island
            self.assertFalse(visible[self.cell(19, 22)])  # remaining hole
            self.assertFalse(visible[self.cell(-5, -6)])  # beyond the round corner
        for point in ((-5, -2), (11, 22), (45, 6)):
            self.assertTrue(np.isnan(strict.heights[self.cell(*point)]))
            self.assertTrue(np.isfinite(expanded.heights[self.cell(*point)]))
        np.testing.assert_array_equal(source.heights, heights)
        np.testing.assert_array_equal(source.pixels, pixels)

    def test_bounds_and_spatial_coverage_are_clipped_to_available_context(self):
        self.assertEqual(buffer.buffer_bounds(self.geometry, 1000), (399000, 4599000, 401070, 4601040))
        self.assertEqual(buffer.visible_extent(self.terrain, self.geometry, 1000), self.terrain.extent)
        self.assertEqual(buffer.visible_extent(self.terrain, self.geometry, 6),
                         (399994, 4599994, 400076, 4600046))
        self.assertTrue(buffer.covers_buffer(self.terrain, self.geometry, 10))
        self.assertFalse(buffer.covers_buffer(self.terrain, self.geometry, 11))
        self.assertFalse(buffer.covers_buffer(None, self.geometry, 1))

    def test_subpixel_basin_without_cell_centres_uses_intersecting_cell(self):
        tiny = ogr.CreateGeometryFromWkt(
            'POLYGON ((400000 4600000,400000.2 4600000,400000.2 4600000.2,400000 4600000))')
        result = buffer.clip_terrain(self.terrain, tiny.ExportToWkb(), 0, self.wkt)
        self.assertEqual(np.isfinite(result.heights).sum(), 1)

    def test_metre_mask_rejects_non_metric_coordinates_or_invalid_distance(self):
        geographic = osr.SpatialReference()
        geographic.ImportFromEPSG(4326)
        with self.assertRaisesRegex(ValueError, 'métrico'):
            buffer.clip_terrain(self.terrain, self.geometry, 1000, geographic.ExportToWkt())
        for value in (float('nan'), float('inf'), -1):
            with self.assertRaises(ValueError):
                buffer.clip_terrain(self.terrain, self.geometry, value, self.wkt)
