"""SCS-MOPU runoff comparison and incremental storm-block runoff."""

import unittest
from types import SimpleNamespace

from caumax_consulta.runoff_comparison import (
    antecedent_threshold_mm, compare_runoff_depths, scs_interval_runoff, scs_runoff_depth, storm_runoff,
)


class RunoffComparisonTests(unittest.TestCase):
    def test_moisture_factors_use_basic_po_without_rounding(self):
        for base in (0., 8.27, 14.112978, 250.):
            for key, multiplier in (('normal', 1.), ('dry', 2.4191), ('wet', .4417)):
                self.assertEqual(antecedent_threshold_mm(base, key), base * multiplier)
        for base in (None, True, -1., float('nan'), float('inf'), 1.e308):
            with self.assertRaises(ValueError):
                antecedent_threshold_mm(base, 'dry')
        with self.assertRaises(ValueError):
            antecedent_threshold_mm(14., 'very wet')

    def test_scs_interval_runoff_is_the_difference_of_cumulative_depths(self):
        cumulative = (2.5, 8.0, 22.0, 40.0)
        threshold = 10.0
        increments = scs_interval_runoff(cumulative, threshold)
        expected = tuple(
            scs_runoff_depth(current, threshold)
            - scs_runoff_depth(previous, threshold)
            for previous, current in zip((0.0, *cumulative[:-1]), cumulative)
        )
        self.assertEqual(increments, expected)
        self.assertAlmostEqual(sum(increments), scs_runoff_depth(cumulative[-1], threshold))
        self.assertTrue(all(value >= 0 for value in increments))

    def test_storm_runoff_summary_uses_first_positive_interval_and_full_depth(self):
        depths = (1.81, 2.30, 3.16, 5.09, 22.22, 7.55, 3.89, 2.67, 2.03, 1.63)
        cumulative = 0.0
        blocks = []
        for index, depth in enumerate(depths):
            cumulative += depth
            blocks.append(SimpleNamespace(depth_mm=depth, cumulative_mm=cumulative,
                                          start_minutes=index * 39.36))
        result = storm_runoff(blocks, 18.27)
        self.assertAlmostEqual(result.rainfall_mm, 52.35)
        self.assertAlmostEqual(result.total_mm, scs_runoff_depth(52.35, 18.27))
        self.assertAlmostEqual(sum(result.incremental_mm), result.total_mm)
        self.assertEqual(result.onset_index, 4)
        self.assertAlmostEqual(result.onset_minutes, 157.44)
        self.assertEqual(result.interval_coefficients[:4], (0., 0., 0., 0.))
        for index, depth in enumerate(depths):
            self.assertAlmostEqual(result.interval_coefficients[index],
                                   result.incremental_mm[index] / depth)
        dry = storm_runoff(blocks, 100.)
        self.assertIsNone(dry.onset_minutes)
        self.assertEqual(dry.total_mm, 0.0)
        self.assertEqual(dry.event_coefficient, 0.0)
        self.assertFalse(any(dry.interval_coefficients))

    def test_threshold_zero_makes_interval_runoff_equal_interval_rainfall(self):
        cumulative = (2.5, 8.0, 22.0, 40.0)
        self.assertEqual(scs_interval_runoff(cumulative, 0), (2.5, 5.5, 14.0, 18.0))

    def test_event_comparison_uses_the_same_scs_equation(self):
        comparison = compare_runoff_depths(40.0, .35, 10.0)
        self.assertEqual(comparison.scs_runoff_mm, scs_runoff_depth(40.0, 10.0))

    def test_rejects_nonfinite_negative_or_decreasing_cumulative_rainfall(self):
        for values, threshold in (((1., 0.5), 1.), ((1., float('nan')), 1.),
                                  ((1.,), -1.), ((), float('inf'))):
            with self.subTest(values=values, threshold=threshold), self.assertRaises(ValueError):
                scs_interval_runoff(values, threshold)


if __name__ == '__main__':
    unittest.main()
