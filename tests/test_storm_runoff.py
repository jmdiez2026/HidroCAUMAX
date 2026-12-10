"""Pure SCS-CN runoff using the existing immutable design-storm output."""
from types import SimpleNamespace
import math
import unittest

from caumax_consulta.storm_blocks import calculate_storm, PATTERN_IDS
from caumax_consulta.storm_runoff import (
    calculate_runoff, cumulative_runoff, normalise_snczi_correction,
)


def specimen(depths, minutes=10):
    rows = []
    p = 0.
    for i, depth in enumerate(depths, 1):
        p += depth
        rows.append(SimpleNamespace(index=i, start_minutes=(i-1)*minutes,
                                    end_minutes=i*minutes, depth_mm=depth, cumulative_mm=p))
    return SimpleNamespace(blocks=tuple(rows), duration_minutes=len(rows)*minutes, total_depth_mm=p)


class StormRunoffTests(unittest.TestCase):
    def test_crossing_interpolation_and_exact_classical_equation(self):
        r = calculate_runoff(specimen([5., 10., 20., 15.]), 20.)
        self.assertEqual(r.retention_mm, 100.)
        self.assertAlmostEqual(r.curve_number, 25400 / 354)
        self.assertAlmostEqual(r.threshold_time_minutes, 22.5)
        self.assertEqual(r.threshold_block_index, 3)
        self.assertEqual([b.runoff_mm for b in r.blocks[:2]], [0., 0.])
        self.assertAlmostEqual(r.blocks[2].runoff_mm, 225 / 115)
        self.assertAlmostEqual(r.runoff_total_mm, 900 / 130)
        self.assertAlmostEqual(r.global_coefficient, 900 / 130 / 50)
        self.assertAlmostEqual(r.blocks[3].incremental_coefficient, (900/130 - 225/115)/15)

    def test_equality_and_threshold_not_reached(self):
        for p0, expected in ((20., 20.), (25., None)):
            r = calculate_runoff(specimen([10., 10.]), p0)
            self.assertEqual(r.threshold_time_minutes, expected)
            self.assertEqual(r.runoff_total_mm, 0.)
            self.assertEqual(r.global_coefficient, 0.)

    def test_zero_threshold_and_zero_rain(self):
        r = calculate_runoff(specimen([0., 4., 0., 5.]), 0.)
        self.assertEqual(r.curve_number, 100.)
        self.assertEqual(r.threshold_time_minutes, 0.)
        self.assertEqual(r.runoff_total_mm, 9.)
        self.assertEqual(r.global_coefficient, 1.)
        self.assertIsNone(r.blocks[0].incremental_coefficient)
        self.assertIsNone(r.blocks[0].cumulative_coefficient)
        self.assertIsNone(r.blocks[2].incremental_coefficient)
        self.assertEqual(r.blocks[2].runoff_mm, 0.)

    def test_patterns_conserve_total_effective_rain_but_change_timing(self):
        inputs = dict(area_km2=27.25, precipitation_mm=66.,
                      concentration_time_h=6.58, torrentiality=10., return_period=100.)
        results = []
        for pattern in PATTERN_IDS:
            storm = calculate_storm(inputs, duration_mode='tc', block_count=17, pattern=pattern)
            r = calculate_runoff(storm, 15.)
            self.assertEqual(len(r.blocks), len(storm.blocks))
            self.assertAlmostEqual(sum(row.runoff_mm for row in r.blocks), r.runoff_total_mm)
            self.assertAlmostEqual(r.runoff_total_mm, cumulative_runoff(storm.total_depth_mm, 15.))
            self.assertTrue(all(0 <= row.runoff_mm <= row.precipitation_mm+1e-10 for row in r.blocks))
            self.assertTrue(all(row.incremental_coefficient is None or
                                0 <= row.incremental_coefficient <= 1 for row in r.blocks))
            results.append(r)
        self.assertTrue(all(math.isclose(r.runoff_total_mm, results[0].runoff_total_mm) for r in results))
        self.assertNotEqual(results[0].threshold_time_minutes, results[-1].threshold_time_minutes)

    def test_bad_threshold_and_incoherent_blocks(self):
        for bad in (None, float('nan'), -1., float('inf'), True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                calculate_runoff(specimen([5., 6.]), bad)
        bad_storm = specimen([5., 6.])
        bad_storm.blocks[1].cumulative_mm = 30.
        with self.assertRaises(ValueError):
            calculate_runoff(bad_storm, 2.)

    def test_snczi_correction_is_explicit_and_context_bound(self):
        saved = dict(version=1, fingerprint='a'*64, period=100., factor=1.5)
        self.assertEqual(normalise_snczi_correction(saved), saved)
        for invalid in (dict(saved, factor=0.), dict(saved, period=1.),
                        dict(saved, fingerprint='invalid'), dict(saved, factor=True)):
            with self.assertRaises(ValueError):
                normalise_snczi_correction(invalid)


if __name__ == '__main__':
    unittest.main()
