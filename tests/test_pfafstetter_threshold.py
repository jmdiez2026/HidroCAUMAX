"""Verify that the automatic cutoff refers to the official D8-matched head."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import ogr

from caumax_consulta import pfafstetter_data
from caumax_consulta.dem_provider import _epsg
from caumax_consulta.pfafstetter_threshold import pfafstetter_threshold
from test_pfafstetter_data import feature, response


class PfafstetterThresholdTests(unittest.TestCase):
    def setUp(self):
        requests = patch.object(pfafstetter_data, 'urlopen')
        self.http = requests.start()
        self.addCleanup(requests.stop)
        grid_top, cell = 240., 5.
        self.grid = (0., grid_top, cell, cell)
        self.mass = np.zeros((48, 48))
        basin = ogr.CreateGeometryFromWkt('POLYGON ((75 0,195 0,195 230,75 230,75 0))')
        course = ogr.Geometry(ogr.wkbLineString)
        for index in range(40):
            y = 12.5 + index * cell
            course.AddPoint_2D(102.5, y)
            self.mass[int((grid_top - y) / cell), 20] = (40 - index) * cell**2
        self.basin = SimpleNamespace(geometry_wkb=basin.ExportToWkb(),
                                     main_course_wkb=course.ExportToWkb(),
                                     crs_wkt=_epsg(25830).ExportToWkt(),
                                     outlet_x=102.5, outlet_y=12.5)

    def threshold(self, cancelled=lambda:False):
        return pfafstetter_threshold(self.basin, self.grid, self.mass, cancelled)

    def test_connected_complete_river_uses_exact_area_of_matched_cell(self):
        # Parts have opposite digitisation directions and the downstream end is
        # outside the basin. The closest actual head cell is index 28.
        river = feature('00101', 'MULTILINESTRING ((101 80,101 -10),(104 152.5,101 80))',
                        cod_pfafcuen=None)
        self.http.return_value = response(river)
        self.assertEqual(self.threshold(), 300.)
        params = parse_qs(urlsplit(self.http.call_args.args[0].full_url).query)
        self.assertEqual(params['typeNames'], ['agua:rios_comp_pfaf'])

    def test_basin_boundary_cannot_become_a_generated_headwater(self):
        crossing = feature('00101', 'LINESTRING (102.5 -10,102.5 245)')
        self.http.return_value = response(crossing)
        self.assertIsNone(self.threshold())

    def test_nearby_endpoints_do_not_match_disconnected_corridor(self):
        crossing = feature('00101', 'LINESTRING (102.5 -10,170 25,170 145,104 152.5)')
        self.http.return_value = response(crossing)
        self.assertIsNone(self.threshold())

    def test_two_distinct_plausible_headwaters_require_fallback(self):
        first = feature('00101', 'LINESTRING (102.5 -10,102.5 152.5)')
        second = feature('00102', 'LINESTRING (102.5 -10,102.5 112.5)', cod_pfafrio='0020')
        self.http.return_value = response(first, second)
        self.assertIsNone(self.threshold())

    def test_unavailable_official_data_falls_back_but_cancellation_survives(self):
        self.http.side_effect = TimeoutError()
        self.assertIsNone(self.threshold())
        self.http.reset_mock()
        with self.assertRaises(InterruptedError):
            self.threshold(lambda:True)
        self.http.assert_not_called()

    def test_analysis_without_native_course_does_not_query_service(self):
        del self.basin.main_course_wkb
        self.assertIsNone(self.threshold())
        self.http.assert_not_called()


if __name__ == '__main__':
    unittest.main()
