"""Event area generating direct runoff, independent of routing to the outlet."""
from datetime import datetime, timedelta
import unittest

from caumax_consulta.clark_engine import Event, solve


class RunoffAreaTests(unittest.TestCase):
    def run_event(self, depths, thresholds, minutes=180):
        start = datetime(2026, 10, 19, 0, 20)
        ends = tuple(300 * (i+1) for i in range(len(depths)))
        event = Event(start, start + timedelta(minutes=minutes), 60, ends, depths)
        areas = (100_000., 350_000., 550_000.)
        mean = sum(a*p for a, p in zip(areas, thresholds)) / sum(areas)
        return solve(event, sum(areas), 1., .213, mean, ['clark', 'modclark_ki'],
                     distances=(0., 500., 1000.), cell_areas=areas,
                     po_cells=thresholds)['methods']

    def test_only_cells_exceeding_their_local_threshold_count_once(self):
        # 10 mm of rain. The middle cell only activates after the second
        # interval, while the last just reaches its threshold.
        result = self.run_event((4., 4., 2., 0.), (0., 7., 10.))['modclark_ki']
        self.assertEqual(result['contributing_area_m2'], 450_000.)
        self.assertAlmostEqual(result['contributing_area_pct'], 45.)
        self.assertAlmostEqual(result['generated_m3'], 1000. + 350. * 9. / 38.)
        self.assertAlmostEqual(result['error_m3'], 0.)

    def test_partial_runoff_below_basin_mean_threshold(self):
        thresholds = [p*2.4191 for p in (8., 35., 38.)]
        methods = self.run_event((28.8,), thresholds)
        self.assertEqual(methods['clark']['generated_m3'], 0.)
        self.assertNotIn('contributing_area_m2', methods['clark'])
        self.assertEqual(methods['modclark_ki']['contributing_area_m2'], 100_000.)
        self.assertAlmostEqual(methods['modclark_ki']['contributing_area_pct'], 10.)
        self.assertGreater(methods['modclark_ki']['peak_m3s'], 0.)

    def test_zero_threshold_requires_positive_rainfall(self):
        for rain, fraction in ((0., 0.), (.001, 1.)):
            with self.subTest(rain=rain):
                result = self.run_event((rain,), (0., 0., 0.))['modclark_ki']
                self.assertEqual(result['contributing_area_m2'], fraction * 1_000_000.)
                self.assertEqual(result['contributing_area_pct'], fraction * 100.)

    def test_area_includes_runoff_still_in_transit(self):
        result = self.run_event((3.,), (10., 10., 2.), minutes=5)['modclark_ki']
        self.assertEqual(result['volume_m3'], 0.)
        self.assertGreater(result['transit_m3'], 0.)
        self.assertEqual(result['contributing_area_m2'], 550_000.)
        self.assertAlmostEqual(result['contributing_area_pct'], 55.)
