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
    MAX_BLOCKS, PATTERN_IDS, STANDARD_DURATIONS_MINUTES, StormConfig, StormInputs,
    areal_factor, calculate_storm, factor_at, idf_point, intensity_at,
    normalise_config, normalise_inputs, resolve_duration_config, _alternating_positions,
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

    def test_six_patterns_keep_expected_peak_and_odd_even_order(self):
        # Fixed permutations: corrected central pattern, original displaced
        # patterns. The uniform shape has no source rank.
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
                'alternating': [6, 4, 2, 1, 3, 5],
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

    def test_six_block_reference_has_larger_preceding_block_and_later_peak(self):
        # User's six 51-minute increments (descending magnitude, in mm).
        ranked = [28.03, 9.84, 6.70, 5.16, 4.22, 3.58]
        center, positions = _alternating_positions(6, .5)
        arranged = [None] * 6
        for position, depth in zip(positions, ranked):
            arranged[position] = depth
        self.assertEqual(center, 3)
        self.assertEqual(arranged, [3.58, 5.16, 9.84, 28.03, 6.70, 4.22])
        self.assertNear(math.fsum(arranged), math.fsum(ranked))
        result = calculate_storm(self.inputs, block_count=6, block_minutes=51)
        self.assertEqual(result.peak_block_index, 4)
        self.assertEqual(result.blocks[3].start_minutes, 153.)
        self.assertEqual(result.blocks[3].end_minutes, 204.)
        self.assertEqual([row.increment_index for row in result.blocks], [6, 4, 2, 1, 3, 5])
        self.assertGreater(result.blocks[2].depth_mm, result.blocks[4].depth_mm)
        self.assertNear(result.blocks[-1].cumulative_mm, result.total_depth_mm)

    def test_central_alternating_order_for_even_and_odd_counts(self):
        for count in range(1, 41):
            with self.subTest(count=count):
                result = calculate_storm(self.inputs, block_count=count,
                                         block_minutes=30/count)
                center = count // 2
                self.assertEqual(result.peak_block_index, center + 1)
                ranked = sorted(result.increments, key=lambda row: (-row.depth_mm, row.index))
                self.assertEqual(result.blocks[center].increment_index, ranked[0].index)
                if center > 0:
                    self.assertEqual(result.blocks[center-1].increment_index, ranked[1].index)
                if center + 1 < count:
                    self.assertEqual(result.blocks[center+1].increment_index, ranked[2].index)
                for offset in range(1, min(center, count-center-1)+1):
                    self.assertGreaterEqual(result.blocks[center-offset].depth_mm,
                                            result.blocks[center+offset].depth_mm)
                self.assertNear(math.fsum(row.depth_mm for row in result.blocks),
                                result.total_depth_mm)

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
        # Legacy API calls retain their original explicit N*dt duration.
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

    def test_selected_tc_retains_full_precision_and_exact_last_endpoint(self):
        tc = 0.123456789012345
        duration = tc * 60
        resolved = resolve_duration_config(concentration_time_h=tc, block_count=3)
        self.assertEqual(resolved.duration_mode, 'tc')
        self.assertEqual(resolved.duration_hours, tc)
        self.assertEqual(resolved.duration_minutes, duration)
        self.assertEqual(resolved.block_minutes, duration / 3)
        self.assertNotEqual(resolved.block_count * resolved.block_minutes, duration)
        with self.assertRaises(FrozenInstanceError):
            resolved.duration_hours = 1
        for pattern in PATTERN_IDS:
            with self.subTest(pattern=pattern):
                result = calculate_storm(
                    dict(self.inputs, concentration_time_h=tc), block_count=3,
                    block_minutes=round(resolved.block_minutes, 2),
                    duration_mode='tc', duration_hours=12, pattern=pattern)
                self.assertEqual(result.duration_minutes, duration)
                self.assertEqual(result.config.block_minutes, duration / 3)
                self.assertEqual(result.blocks[-1].end_minutes, duration)
                self.assertEqual(result.increments[-1].duration_minutes, duration)
                self.assertEqual(result.total_depth_mm, result.tc_point.depth_mm)
                self.assertNear(math.fsum(row.depth_mm for row in result.blocks),
                                result.total_depth_mm)

    def test_tc_tracks_new_inputs_while_custom_duration_remains_unchanged(self):
        first = calculate_storm(self.inputs, duration_mode='tc', block_count=7)
        changed_inputs = dict(self.inputs, concentration_time_h=4.111234567890123)
        updated = calculate_storm(changed_inputs, duration_mode='tc', duration_hours=.5,
                                  block_count=7)
        self.assertEqual(first.duration_minutes, 30)
        self.assertEqual(updated.duration_minutes, changed_inputs['concentration_time_h'] * 60)
        self.assertNotEqual(first.total_depth_mm, updated.total_depth_mm)
        hours = 1.23456789012345
        custom = calculate_storm(self.inputs, duration_mode='custom', duration_hours=hours,
                                 block_count=17)
        custom_updated = calculate_storm(changed_inputs, duration_mode='custom',
                                         duration_hours=hours, block_count=17)
        self.assertEqual(custom.duration_minutes, hours * 60)
        self.assertEqual(custom.blocks, custom_updated.blocks)
        self.assertEqual(custom.increments, custom_updated.increments)
        self.assertNotEqual(custom.tc_point, custom_updated.tc_point)
        self.assertEqual(custom.total_depth_mm,
                         idf_point(self.inputs, hours * 60).depth_mm)

    def test_changing_count_changes_only_subdivision_of_selected_duration(self):
        hours = 4.111234567890123
        initial = resolve_duration_config(duration_mode='custom', duration_hours=hours)
        updated = resolve_duration_config(duration_mode='custom', duration_hours=hours,
                                           block_count=29, changed='block_count',
                                           block_minutes=round(initial.block_minutes, 2))
        self.assertEqual(initial.duration_hours, updated.duration_hours)
        self.assertEqual(initial.duration_minutes, updated.duration_minutes)
        self.assertEqual(updated.block_count, 29)
        self.assertEqual(updated.block_minutes, hours * 60 / 29)
        self.assertNotEqual(updated.block_minutes, round(updated.block_minutes, 2))

    def test_editing_interval_chooses_nearest_valid_count_and_keeps_duration(self):
        # D=30: N=2.5 rounds upwards, extremes choose the nearest valid N.
        for requested, count in ((12., 3), (12.01, 2), (11.99, 3),
                                  (40., 1), (1e300, 1), (1e-300, MAX_BLOCKS)):
            with self.subTest(requested=requested):
                resolved = resolve_duration_config(
                    concentration_time_h=.5, block_minutes=requested, changed='block_minutes')
                self.assertEqual(resolved.duration_minutes, 30)
                self.assertEqual(resolved.duration_hours, .5)
                self.assertEqual(resolved.block_count, count)
                self.assertEqual(resolved.block_minutes, 30 / count)

    def test_missing_tc_stays_pending_and_first_custom_duration_initialises_from_tc(self):
        pending = resolve_duration_config(duration_hours=8, block_count=13)
        self.assertIsNone(pending.duration_hours)
        self.assertIsNone(pending.duration_minutes)
        self.assertIsNone(pending.block_minutes)
        self.assertEqual(pending.block_count, 13)
        hours = .123456789012345
        custom = resolve_duration_config(concentration_time_h=hours, duration_mode='custom')
        self.assertEqual(custom.duration_hours, hours)
        selected = resolve_duration_config(concentration_time_h=2, duration_mode='custom',
                                            duration_hours=custom.duration_hours)
        self.assertEqual(custom, selected)

    def test_selected_duration_rejects_nonfinite_or_out_of_domain_without_clamping(self):
        for mode, field in (('tc', 'concentration_time_h'), ('custom', 'duration_hours')):
            for value in (0, -1, 24.00001, math.nan, math.inf, 1e308, True, '2'):
                with self.subTest(mode=mode, value=value), self.assertRaises(ValueError):
                    resolve_duration_config(duration_mode=mode, **{field: value})
        for settings in ({'duration_mode': 'unknown'}, {'changed': 'unknown'},
                         {'duration_mode': 'custom'}, {'block_count': 0},
                         {'block_count': 2.5}, {'block_count': True},
                         {'concentration_time_h': 5e-324, 'block_count': MAX_BLOCKS}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                resolve_duration_config(**settings)
        for minutes in (None, 0, -1, True, '3', math.nan, math.inf):
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                resolve_duration_config(concentration_time_h=1, block_minutes=minutes,
                                         changed='block_minutes')
        for hours in (24.00001, math.nan, math.inf):
            with self.subTest(hours=hours), self.assertRaises(ValueError):
                calculate_storm(self.inputs, duration_mode='custom', duration_hours=hours)
        self.assertEqual(resolve_duration_config(concentration_time_h=24).duration_minutes, 1440)
        with self.assertRaises(ValueError):
            calculate_storm(self.inputs, duration_hours=1)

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
