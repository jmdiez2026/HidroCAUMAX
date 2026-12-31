"""Numerical checks for the exact limits and areas of altitude classes."""

import math
import unittest

from caumax_consulta.hypsometry_distribution import altitude_edges, interval_areas


class HypsometryDistributionTests(unittest.TestCase):
    def test_exact_decimal_limits_leave_no_extra_class(self):
        self.assertEqual(altitude_edges(.3, .6, .1), (.3, .4, .5, .6))
        self.assertEqual(altitude_edges(-.21, .14, .1), (-.21, -.11, -.01, .09, .14))
        self.assertEqual(altitude_edges(641.73, 649.25, 10), (641.73, 649.25))

    def test_interior_boundaries_go_to_next_class_and_maximum_stays_in_last(self):
        rows = interval_areas([-.21, -.12, -.11, -.01, .09, .14, math.nan], .1, cell_area=25.)
        self.assertEqual(tuple(row[:2] for row in rows),
                         ((-.21, -.11), (-.11, -.01), (-.01, .09), (.09, .14)))
        self.assertEqual(tuple(row[2] * 1e6 for row in rows), (50., 25., 25., 50.))
        self.assertAlmostEqual(sum(row[3] for row in rows), 100.)

    def test_floor_places_weighted_depressions_in_first_class(self):
        elevations = [.2, .3, .35, .85, 1.35, 1.6, 20., 30., math.nan, 40.]
        weights = [1., 2., 3., 4., 5., 6., 0., math.inf, 4., math.nan]
        raw = interval_areas(elevations, .5, weights=weights)
        projected = interval_areas(elevations, .5, weights=weights, altitude_floor=.35)
        self.assertEqual(tuple(row[:2] for row in raw), ((.2, .7), (.7, 1.2), (1.2, 1.6)))
        self.assertEqual(tuple(row[:2] for row in projected), ((.35, .85), (.85, 1.35), (1.35, 1.6)))
        for rows in (raw, projected):
            for row, expected in zip(rows, (6., 4., 11.)):
                self.assertAlmostEqual(row[2] * 1e6, expected)
                self.assertAlmostEqual(row[3], 100. * expected / 21.)
        self.assertEqual(elevations[0], .2)

    def test_floor_anchors_range_even_without_a_cell_at_closure(self):
        rows = interval_areas([104., 109.], 2., altitude_floor=103.)
        self.assertEqual(tuple(row[:2] for row in rows), ((103., 105.), (105., 107.), (107., 109.)))
        self.assertEqual(tuple(row[3] for row in rows), (50., 0., 50.))

    def test_flat_terrain_uses_only_its_exact_elevation(self):
        self.assertEqual(interval_areas([110., 110.], 2., cell_area=25.), ((110., 110., .00005, 100.),))
        self.assertEqual(interval_areas([108., 109.], 2., weights=[10., 15.], altitude_floor=110.),
                         ((110., 110., .000025, 100.),))

    def test_invalid_ranges_and_excessive_bin_counts_are_rejected(self):
        for args in ((2., 1., 1.), (0., math.inf, 1.), (0., 2., -1.), (0., 2., math.nan)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                altitude_edges(*args)
        self.assertEqual(len(altitude_edges(0., 4096., 1.)), 4097)
        with self.assertRaisesRegex(ValueError, '4096'):
            altitude_edges(0., 4096.1, 1.)
        self.assertEqual(interval_areas([math.nan, 5.], 1., weights=[10., 0.]), ())
