"""Full-resolution satellite previews and aligned zoom masks on the output grid."""
import unittest

import numpy as np

import test_satellite_output as fixtures
from caumax_consulta import satellite_area, satellite_output


class SatellitePreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.SatelliteOutputTests.setUpClass()

    def test_large_odd_grid_keeps_a_b_difference_and_one_row_basin(self):
        # The former 2-pixel sampling step missed this entire basin. The odd
        # width also exercises Qt's row padding on the two grayscale masks.
        case = fixtures.SatelliteOutputTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        layer = case.boundary(wkt='POLYGON ((350000 4661000,360730 4661000,360730 4661010,'
                                  '350000 4661010,350000 4661000))')
        area = satellite_area.freeze_area(layer, 650, case.project)
        grid = area.grid(10)
        a = np.zeros((131, 1203), dtype=np.float32)
        b = a.copy()
        a[65, 1111], b[65, 1111] = -1., 1.
        b[65, 1113] = np.nan
        result = case.run_download(a, b, area=area)

        first, second, difference = result['previews']
        for image, colour in zip((first, second, difference), ('#294277', '#06472e', '#003e48')):
            self.assertEqual((image.width(), image.height()), (1203, 131))
            self.assertEqual(image.pixelColor(1111, 65).name(), colour)
        self.assertEqual(first.pixelColor(1113, 65).alpha(), 255)
        self.assertEqual(second.pixelColor(1113, 65).alpha(), 0)
        self.assertEqual(difference.pixelColor(1113, 65).alpha(), 0)
        for name, levels in (('Cuenca', [54, 255, 54]), ('Solo buffer', [255, 54, 255])):
            opacity = result['emphasis'][name]
            self.assertEqual(opacity.size(), first.size())
            self.assertEqual([opacity.pixelColor(1111, y).red() for y in (64, 65, 66)], levels)
        self.assertEqual(result['stats']['zones']['Cuenca']['valid_cells'], 1072)
        delta, _ = case.geotiff(result, 2, grid)
        self.assertEqual(delta[65, 1111], 2.)
        self.assertEqual(delta[65, 1113], satellite_output.NODATA)

    def test_rgba_keeps_odd_pixels_and_alpha_independent_of_source_lifetime(self):
        data = np.zeros((4, 1203, 7), dtype=np.uint8)
        data[:, 1201, 5] = [12, 35, 91, 128]
        image = satellite_output._preview(data, satellite_output.INDEX)
        data.fill(0)
        self.assertEqual((image.width(), image.height()), (7, 1203))
        self.assertEqual(image.pixelColor(5, 1201).getRgb(), (12, 35, 91, 128))
        self.assertEqual(image.pixelColor(5, 1202).alpha(), 0)
