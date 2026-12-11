"""SCS-MOPU runoff comparison and incremental storm-block runoff."""

import unittest

from caumax_consulta.runoff_comparison import (
    compare_runoff_depths, scs_interval_runoff, scs_runoff_depth,
)


class RunoffComparisonTests(unittest.TestCase):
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
