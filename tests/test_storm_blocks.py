"""Physical invariants and fixed references from the original HidroMet core.

References: jmdiez2026/Hidromet-ESP at
775a79e59786e5466a48d1abfe8a416549c3d8cc,
tests/test_design_rainfall_core.cjs. No Qt/QGIS or network is required.
"""

from copy import deepcopy
from dataclasses import FrozenInstanceError, replace
import math
import unittest

from caumax_consulta.storm_blocks import (
    PATTERN_IDS, STANDARD_DURATIONS_MINUTES, StormConfig, StormInputs,
    areal_factor, calculate_storm, factor_at, idf_point, intensity_at,
    normalise_config, normalise_inputs,
)


class StormBlocksTests(unittest.TestCase):
    def setUp(self):
        self.inputs = dict(area_km2=3, precipitation_mm=84.32,
                           concentration_time_h=0.5, torrentiality=10,
                           return_period=50)

    def assertNear(self, actual, expected, tolerance=1e-12):
        self.assertLessEqual(abs(actual - expected), tolerance * max(1, abs(expected)))

    def test_published_idf_hourly_anchor_and_original_numeric_references(self):
        for ratio in (1, 5, 8, 9, 10, 12):
            self.assertNear(intensity_at(60, 5, ratio), 5 * ratio, 1e-14)
        self.assertNear(intensity_at(30, 5, 10), 73.84302487429966, 1e-14)
        no_reduction = dict(self.inputs, area_km2=1, precipitation_mm=100)
        at_24h = idf_point(no_reduction, 1440)
        self.assertNear(at_24h.depth_mm, 113.23770303406963, 1e-14)
        # Published rounded coefficients must not be changed to force P24=Pd.
        self.assertNotEqual(at_24h.depth_mm, no_reduction['precipitation_mm'])

    def test_areal_reduction_is_applied_once_to_raw_pd(self):
        self.assertEqual(areal_factor(0.1), 1)
        self.assertEqual(areal_factor(1), 1)
        self.assertNear(areal_factor(100), 13 / 15, 1e-14)
        original = calculate_storm(dict(self.inputs, area_km2=1))
        large = calculate_storm(dict(self.inputs, area_km2=100))
        self.assertNear(large.adjusted_daily_precipitation_mm, 84.32 * 13 / 15)
        self.assertNear(large.daily_intensity_mm_h, 84.32 * 13 / 15 / 24)
        self.assertNear(large.total_depth_mm, original.total_depth_mm * 13 / 15)
        self.assertEqual(large.inputs.precipitation_mm, 84.32)

    def test_original_hidromet_five_block_example_without_rounding(self):
        result = calculate_storm(self.inputs, block_count=5, block_minutes=6)
        self.assertNear(result.average_intensity_mm_h, 50.23660508629416, 1e-14)
        self.assertNear(result.total_depth_mm, 25.11830254314708, 1e-14)
        expected = (2.9008092314748595, 4.901104395157086, 11.265825014517988,
                    3.586257849441459, 2.4643060525556884)
        for block, depth in zip(result.blocks, expected):
            self.assertNear(block.depth_mm, depth, 1e-14)
        self.assertEqual([row.increment_index for row in result.blocks], [4, 2, 1, 3, 5])
        self.assertEqual(result.peak_block_index, 3)
        self.assertNear(result.peak_intensity_mm_h, 112.65825014517988, 1e-14)
        self.assertEqual(result.blocks[-1].end_minutes, 30)

    def test_six_patterns_keep_original_peak_and_odd_even_order(self):
        # Fixed permutations of the original JS engine, not another ordering
        # implementation in the test. The uniform shape has no source rank.
        expected = {
            5: {
                'alternating': [4, 2, 1, 3, 5],
                'early': [3, 1, 2, 4, 5],
                'late': [5, 4, 2, 1, 3],
                'front-loaded': [1, 2, 3, 4, 5],
                'back-loaded': [5, 4, 3, 2, 1],
                'uniform': [None] * 5,
            },
            6: {
                'alternating': [5, 3, 1, 2, 4, 6],
                'early': [3, 1, 2, 4, 5, 6],
                'late': [6, 5, 4, 2, 1, 3],
                'front-loaded': [1, 2, 3, 4, 5, 6],
                'back-loaded': [6, 5, 4, 3, 2, 1],
                'uniform': [None] * 6,
            },
        }
        for count, patterns in expected.items():
            for pattern, indices in patterns.items():
                with self.subTest(count=count, pattern=pattern):
                    result = calculate_storm(self.inputs, block_count=count,
                                             block_minutes=30 / count, pattern=pattern)
                    self.assertEqual([row.increment_index for row in result.blocks], indices)
                    if pattern == 'uniform':
                        self.assertTrue(all(row.depth_mm == result.total_depth_mm / count
                                            for row in result.blocks))
                    else:
                        self.assertEqual(indices[result.peak_block_index - 1], 1)

    def test_volume_nonnegative_depths_and_unit_conversion_in_all_shapes(self):
        cases = ((1, 1, 60), (2, 5, 7.5), (10, 9, 3), (1440, 12, 1), (3, 10, 0.1))
        for count, ratio, step in cases:
            for pattern in PATTERN_IDS:
                with self.subTest(count=count, ratio=ratio, pattern=pattern):
                    result = calculate_storm(dict(self.inputs, torrentiality=ratio),
                                             block_count=count, block_minutes=step, pattern=pattern)
                    self.assertEqual(len(result.blocks), count)
                    self.assertNear(math.fsum(row.depth_mm for row in result.blocks),
                                    result.total_depth_mm)
                    self.assertNear(result.blocks[-1].cumulative_mm, result.total_depth_mm)
                    self.assertNear(math.fsum(row.depth_mm for row in result.increments),
                                    result.total_depth_mm)
                    self.assertLessEqual(abs(result.mass_balance_error_mm),
                                         max(1, result.total_depth_mm) * 1e-12)
                    if pattern != 'uniform':
                        self.assertEqual(sorted(row.depth_mm for row in result.blocks),
                                         sorted(row.depth_mm for row in result.increments))
                    previous = 0
                    for index, row in enumerate(result.blocks, 1):
                        self.assertEqual(row.index, index)
                        self.assertGreaterEqual(row.depth_mm, 0)
                        self.assertGreaterEqual(row.cumulative_mm, previous)
                        self.assertNear(row.intensity_mm_h * step / 60, row.depth_mm)
                        self.assertEqual(row.start_minutes, (index - 1) * step)
                        self.assertEqual(row.end_minutes, index * step)
                        previous = row.cumulative_mm

    def test_tc_is_an_independent_marker_and_period_is_only_provenance(self):
        short = calculate_storm(self.inputs)
        long = calculate_storm(dict(self.inputs, concentration_time_h=3.7, return_period=100))
        self.assertEqual(short.duration_minutes, 30)
        self.assertEqual(long.duration_minutes, 30)
        self.assertEqual(short.blocks, long.blocks)
        self.assertEqual(short.total_depth_mm, long.total_depth_mm)
        self.assertEqual(long.tc_point.duration_minutes, 222)
        self.assertLess(long.tc_point.intensity_mm_h, short.tc_point.intensity_mm_h)
        self.assertIn(long.tc_point, long.idf)
        self.assertTrue(set(STANDARD_DURATIONS_MINUTES).issubset(
            {point.duration_minutes for point in long.idf}))
        self.assertEqual(idf_point(long.inputs, 222), long.tc_point)
        without_period = dict(self.inputs)
        without_period.pop('return_period')
        self.assertEqual(calculate_storm(without_period).blocks, short.blocks)

    def test_flat_ratio_and_single_block_have_no_hidden_multiplier(self):
        result = calculate_storm(dict(self.inputs, torrentiality=1), block_minutes=7)
        for row in result.blocks:
            self.assertNear(row.intensity_mm_h, result.daily_intensity_mm_h)
        for pattern in PATTERN_IDS:
            single = calculate_storm(self.inputs, block_count=1, block_minutes=30, pattern=pattern)
            self.assertEqual(single.blocks[0].depth_mm, single.total_depth_mm)
            self.assertEqual(single.peak_block_index, 1)
            self.assertNear(single.blocks[0].intensity_mm_h, single.average_intensity_mm_h)

    def test_inputs_config_and_results_are_independent_immutable_snapshots(self):
        original = deepcopy(self.inputs)
        result = calculate_storm(self.inputs)
        self.assertEqual(self.inputs, original)
        self.inputs['precipitation_mm'] = 999
        self.assertEqual(result.inputs.precipitation_mm, 84.32)
        with self.assertRaises(FrozenInstanceError):
            result.blocks[0].depth_mm = 0
        with self.assertRaises(FrozenInstanceError):
            result.inputs.precipitation_mm = 0
        self.assertEqual(calculate_storm(result.inputs), result)
        self.assertEqual(normalise_inputs(original), result.inputs)
        self.assertEqual(normalise_config(), StormConfig())
        self.assertEqual(normalise_config({'block_count': 6, 'pattern': 'early'}),
                         StormConfig(6, 3, 'early'))
        self.assertEqual(normalise_config(StormConfig(5, 6, 'late')), StormConfig(5, 6, 'late'))

    def test_missing_nonfinite_boolean_and_out_of_scope_native_values_are_rejected(self):
        invalid = {
            'area_km2': (0, -1, 1e15, math.nan, math.inf, True),
            'precipitation_mm': (0, -1, math.nan, math.inf, True, '84.32'),
            'concentration_time_h': (0, -1, 24.00001, math.nan, math.inf, True),
            'torrentiality': (0.9, -1, math.nan, math.inf, True),
            'return_period': (1, -1, math.nan, math.inf, True),
        }
        for key, values in invalid.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    calculate_storm(dict(self.inputs, **{key: value}))
        for values in (None, {}, [], 'inputs', replace(StormInputs(**self.inputs), torrentiality=0)):
            with self.subTest(inputs=values), self.assertRaises(ValueError):
                normalise_inputs(values)
        for missing in ('area_km2', 'precipitation_mm', 'concentration_time_h', 'torrentiality'):
            values = dict(self.inputs)
            values.pop(missing)
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                calculate_storm(values)

    def test_block_ranges_reject_shortening_or_overlong_designs(self):
        for settings in ({'block_count': 0}, {'block_count': 1441}, {'block_count': 2.5},
                         {'block_count': True}, {'block_count': math.inf},
                         {'block_minutes': 0}, {'block_minutes': -1},
                         {'block_minutes': math.nan}, {'block_minutes': math.inf},
                         {'block_minutes': True}, {'block_minutes': 144.1},
                         {'pattern': 'invented'}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                calculate_storm(self.inputs, **settings)
            with self.subTest(saved=settings), self.assertRaises(ValueError):
                normalise_config(settings)
        for config in ([], 5, 'storm'):
            with self.subTest(config=config), self.assertRaises(ValueError):
                normalise_config(config)
        self.assertEqual(calculate_storm(self.inputs, block_count=3, block_minutes=0.1).
                         duration_minutes, 3 * 0.1)

    def test_nonmonotone_idf_and_numerical_overflow_are_not_clipped(self):
        with self.assertRaisesRegex(ValueError, 'crecientes'):
            calculate_storm(dict(self.inputs, torrentiality=100), block_count=24, block_minutes=60)
        with self.assertRaises(ValueError):
            calculate_storm(dict(self.inputs, torrentiality=1e308))
        with self.assertRaises(ValueError):
            calculate_storm(dict(self.inputs, precipitation_mm=1e308, torrentiality=1e100))
        for minutes in (0, -1, 1441, math.inf):
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                factor_at(minutes, 10)


if __name__ == '__main__':
    unittest.main()
