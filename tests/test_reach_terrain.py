import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
from osgeo import gdal, osr

from caumax_consulta.reach_terrain import (cross_sections, crossing_sections,
                                          path_length, route_downstream)


class ReachTraceTests(unittest.TestCase):
    def setUp(self):
        # Parts arrive out of order. An upstream tributary joins at (20, 0).
        self.network = [[(20, 0), (20, 10), (40, 10)],
                        [(20, -40), (20, 0)],
                        [(0, 0), (0, 0), (20, 0)]]

    def test_partial_edges_and_distance_along_bends(self):
        path = route_downstream(self.network, (5, 1), length=33)
        self.assertEqual(path, [(5, 0), (20, 0), (20, 10), (28, 10)])
        self.assertAlmostEqual(path_length(path), 33)
        clicked = route_downstream(self.network, (5, 1), end=(28, 12))
        self.assertEqual(clicked, path)
        self.assertEqual(route_downstream(self.network, (20, 0), length=10),
                         [(20, 0), (20, 10)])

    def test_both_picks_inside_one_oblique_segment(self):
        path = route_downstream([[(0, 0), (30, 40)]], (6, 8), end=(21, 28), tolerance=0)
        self.assertAlmostEqual(path_length(path), 25)
        self.assertEqual(path, [(6, 8), (21, 28)])

    def test_never_extends_beyond_actual_network(self):
        with self.assertRaisesRegex(ValueError, 'termina'):
            route_downstream(self.network, (0, 0), length=51)
        with self.assertRaisesRegex(ValueError, 'aguas abajo'):
            route_downstream(self.network, (10, 0), end=(0, 0))
        with self.assertRaisesRegex(ValueError, 'aguas abajo'):
            route_downstream(self.network, (10, 0), end=(20, -10))
        with self.assertRaisesRegex(ValueError, 'punto final'):
            route_downstream(self.network, (0, 0), end=(80, 10), tolerance=5)

    def test_disconnected_crossing_and_ambiguous_point(self):
        lines = [[(0, 0), (10, 0)], [(5, -5), (5, 5)]]
        with self.assertRaisesRegex(ValueError, 'aguas abajo'):
            route_downstream(lines, (1, 0), end=(5, 4))
        with self.assertRaisesRegex(ValueError, 'equidistante'):
            route_downstream(lines, (5, 0), length=3)
        gap = [[(0, 0), (10, 0)], [(10.5, 0), (20, 0)]]
        with self.assertRaisesRegex(ValueError, 'termina'):
            route_downstream(gap, (0, 0), length=15, tolerance=10)

    def test_click_disambiguates_fork_only_if_one_possible_route(self):
        split = self.network + [[(20, 0), (30, -10)]]
        with self.assertRaisesRegex(ValueError, 'bifurcación'):
            route_downstream(split, (0, 0), length=30)
        self.assertEqual(route_downstream(split, (0, 0), end=(30, -10)),
                         [(0, 0), (20, 0), (30, -10)])
        joined = split + [[(30, -10), (40, 10)]]
        with self.assertRaisesRegex(ValueError, 'bifurcación'):
            route_downstream(joined, (0, 0), end=(40, 10))

    def test_bad_inputs_and_loop(self):
        for args in ({}, {'length': 10, 'end': (20, 0)}, {'length': 0},
                     {'length': math.inf}, {'end': (math.nan, 0)},
                     {'length': 10, 'tolerance': -2}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                route_downstream(self.network, (0, 0), **args)
        with self.assertRaisesRegex(ValueError, 'ciclo'):
            route_downstream([[(0, 0), (5, 0), (5, 5), (0, 0)]], (0, 0), length=50)
        with self.assertRaisesRegex(ValueError, 'válidos'):
            route_downstream([[], [(0, 0)]], (0, 0), length=30)


class ReachSectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dem = Path(tmp.name)/'sector.tif'
        self.path = [(500020., 4600050.), (500080., 4600050.)]

    def write_dem(self, epsg=25830, step=5, gap=False):
        ds = gdal.GetDriverByName('GTiff').Create(str(self.dem), 20, 20, 1, gdal.GDT_Float32)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(epsg)
        ds.SetProjection(crs.ExportToWkt())
        ds.SetGeoTransform((500000., step, 0., 4600100., 0., -step))
        band = ds.GetRasterBand(1)
        # A physical plane z = 100 + 0.1*x_local + 0.2*y_local
        y, x = np.indices((20, 20))
        values = (2.5+x*5)*.2+(97.5-y*5)*.4
        band.SetScale(.5)
        band.SetOffset(100.)
        band.SetNoDataValue(-9999.)
        if gap:
            values[9, 3] = -9999.
        band.WriteArray(values)
        band = ds = None

    def test_equal_chainages_left_to_right_and_bilinear_elevations(self):
        self.write_dem()
        sections = cross_sections(self.path, self.dem, spacing=24, width=31)
        self.assertEqual([s.station for s in sections], [0, 20, 40, 60])
        self.assertEqual(sections[0].center, self.path[0])
        self.assertEqual(sections[-1].center, self.path[-1])
        self.assertEqual(crossing_sections(sections), [])
        for s in sections:
            self.assertEqual(s.coords[len(s.coords)//2], s.center)
            self.assertEqual(s.points[0][0], 0.)
            self.assertEqual(s.points[-1][0], 31.)
            self.assertTrue(all(b[0]-a[0] <= 5 for a,b in zip(s.points, s.points[1:])))
            for (x,y), (distance,z) in zip(s.coords, s.points):
                self.assertEqual(x, s.center[0])
                self.assertEqual(y, 4600065.5-distance)
                self.assertAlmostEqual(z, 100+.1*(x-500000)+.2*(y-4600000), places=5)

    def test_smooth_tangent_at_bend_and_detect_crossing_cuts(self):
        self.write_dem()
        bend = [(500030., 4600050.), (500050., 4600050.), (500050., 4600070.)]
        sections = cross_sections(bend, self.dem, spacing=20, width=50)
        x,y = sections[1].coords[0]
        self.assertAlmostEqual(x, 500050.-25/math.sqrt(2))
        self.assertAlmostEqual(y, 4600050.+25/math.sqrt(2))
        self.assertIn((0, 2), crossing_sections(sections))

    def test_required_coverage_resolution_crs_and_finite_values(self):
        for options, message in (({'epsg':4326}, '25830'), ({'step':25}, '5 × 5'),
                                 ({'gap':True}, 'sin datos')):
            with self.subTest(**options):
                self.write_dem(**options)
                with self.assertRaisesRegex(ValueError, message):
                    cross_sections(self.path, self.dem, 20, 30)
        self.write_dem()
        with self.assertRaisesRegex(ValueError, 'cobertura'):
            cross_sections(self.path, self.dem, 20, 110)
        with self.assertRaisesRegex(ValueError, '100 intervalos'):
            cross_sections(self.path, self.dem, .5, 30)
        with self.assertRaises(InterruptedError):
            cross_sections(self.path, self.dem, 20, 30, cancelled=lambda: True)
        for spacing, width in ((0, 10), (5, -2), (math.inf, 15), (10, math.nan)):
            with self.assertRaises(ValueError):
                cross_sections(self.path, self.dem, spacing, width)
