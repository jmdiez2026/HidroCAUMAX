"""The official reaches seed the D8 tree without duplicating its common links."""
import math
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import ogr

from caumax_consulta import pfafstetter_data
from caumax_consulta.dem_provider import _epsg
from caumax_consulta.flow_animation_data import _flow_tree
from caumax_consulta.pfafstetter_drainage import pfafstetter_nodes
from test_pfafstetter_data import feature, response


class PfafstetterDrainageTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(pfafstetter_data, 'urlopen')
        self.http = patcher.start()
        self.addCleanup(patcher.stop)
        self.grid = (0., 300., 5., 5.)
        self.shape = (60, 50)
        codes = np.zeros(self.shape, dtype=np.uint8)
        self.west = [(10+i, 5+i) for i in range(20)]
        self.east = [(10+i, 45-i) for i in range(20)]
        self.common = [(row, 25) for row in range(30, 58)]
        self.unmapped = [(45, col) for col in range(4, 25)]
        for route, code in ((self.west, 2), (self.east, 8), (self.common, 4), (self.unmapped, 1)):
            for row, col in route:
                codes[row, col] = code
        self.outlet = self._node(self.common[-1])
        self.downstream, _, self.distance, _ = _flow_tree(codes, codes > 0, self.outlet, 5., 5., lambda: False)
        shape = ogr.CreateGeometryFromWkt('POLYGON ((0 0,250 0,250 250,0 250,0 0))')
        self.analysis = SimpleNamespace(geometry_wkb=shape.ExportToWkb(), crs_wkt=_epsg(25830).ExportToWkt())
        self.left = feature('00101', 'LINESTRING (27.5 247.5,127.5 147.5)')
        self.right = feature('00102', 'LINESTRING (227.5 247.5,127.5 147.5)')
        self.trunk = feature('00103', 'LINESTRING (127.5 147.5,127.5 -10)')

    def _node(self, cell):
        row, col = cell
        return row * self.shape[1] + col

    def selection(self, cancelled=lambda: False):
        return pfafstetter_nodes(self.analysis, self.grid, self.shape, self.downstream, self.outlet, cancelled)

    def test_two_headwaters_share_only_one_downstream_route(self):
        self.http.return_value = response(self.trunk, self.right, self.left)
        selected = self.selection()
        expected = [self._node(cell) for cell in self.west + self.east + self.common[:-1]]
        self.assertCountEqual(selected, expected)
        self.assertAlmostEqual(sum(self.distance[selected] - self.distance[self.downstream[selected]]),
                               40 * math.hypot(5., 5.) + 27 * 5.)
        params = parse_qs(urlsplit(self.http.call_args.args[0].full_url).query)
        self.assertEqual(params['typeNames'], ['agua:rios_pfaf_cx'])

    def test_official_reach_entering_the_divisoria_uses_its_first_inside_point(self):
        crossing_boundary = feature('00104', 'LINESTRING (27.5 330,27.5 247.5,127.5 147.5)')
        self.http.return_value = response(crossing_boundary, self.trunk)
        expected = [self._node(cell) for cell in self.west + self.common[:-1]]
        self.assertCountEqual(self.selection(), expected)

    def test_crossing_without_matching_route_does_not_seed_the_d8_network(self):
        crossing = feature('00104', 'LINESTRING (27.5 247.5,20 147.5,127.5 147.5)')
        self.http.return_value = response(crossing)
        self.assertIsNone(self.selection())

    def test_unavailable_official_data_falls_back_but_cancellation_survives(self):
        self.http.side_effect = TimeoutError()
        self.assertIsNone(self.selection())
        self.http.reset_mock()
        with self.assertRaises(InterruptedError):
            self.selection(lambda: True)
        self.http.assert_not_called()


if __name__ == '__main__':
    unittest.main()
