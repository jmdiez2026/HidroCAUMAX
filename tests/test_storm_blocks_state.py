"""Portable selected durations and lossless legacy design-storm migration."""

from copy import deepcopy
import json
import math
import unittest

from caumax_consulta.storm_blocks import calculate_storm, resolve_duration_config
from caumax_consulta.storm_blocks_state import normalise_controls, normalise_storm_state


def legacy_controls(**changes):
    value = dict(version=1, block_count=16, block_minutes=5., pattern='early',
                 labels=False, grid=True, show_accumulated=True, ordinate='intensity',
                 idf_style=dict(color='#173d52', width=3., line_style='solid'),
                 block_style=dict(color='#347bd5', width=1.5, line_style='dashed'))
    value.update(changes)
    return value


def inputs():
    return dict(area_km2=3., precipitation_mm=84.321987654321,
                daily_intensity_mm_h=2.67,
                concentration_time_h=4.111234567890123, torrentiality=9.123456789012,
                return_period=100.)


class StormBlocksStateTests(unittest.TestCase):
    def test_v1_migrates_to_custom_without_changing_saved_storm(self):
        legacy = legacy_controls()
        original = deepcopy(legacy)
        migrated = normalise_controls(legacy)
        self.assertEqual(legacy, original)
        self.assertEqual(migrated['version'], 4)
        self.assertEqual(migrated['duration_mode'], 'custom')
        self.assertEqual(migrated['duration_hours'], 80 / 60)
        self.assertEqual(migrated['block_minutes'], 5.)
        self.assertTrue(migrated['pluviogram_table_expanded'])
        self.assertFalse(migrated['idf_table_expanded'])
        self.assertFalse(migrated['show_scs_runoff'])
        self.assertEqual(migrated['antecedent_moisture'], 'normal')
        for key in ('block_count', 'block_minutes', 'pattern', 'labels', 'grid',
                    'show_accumulated', 'ordinate', 'idf_style', 'block_style'):
            self.assertEqual(migrated[key], legacy[key])
        self.assertEqual(normalise_controls(migrated), migrated)
        old_result = calculate_storm(inputs(), block_count=16, block_minutes=5., pattern='early')
        new_result = calculate_storm(
            inputs(), block_count=migrated['block_count'], block_minutes=migrated['block_minutes'],
            pattern=migrated['pattern'], duration_mode=migrated['duration_mode'],
            duration_hours=migrated['duration_hours'])
        self.assertEqual(old_result, new_result)

    def test_v3_round_trip_keeps_unrounded_duration_and_scs_preference(self):
        config = normalise_controls(legacy_controls())
        tc = inputs()['concentration_time_h']
        resolved = resolve_duration_config(concentration_time_h=tc, block_count=29)
        config.update(duration_mode='tc', duration_hours=resolved.duration_hours,
                      block_count=resolved.block_count, block_minutes=resolved.block_minutes,
                      pluviogram_table_expanded=True, idf_table_expanded=True,
                      show_scs_runoff=True)
        state = dict(version=1, controls=config, inputs=inputs())
        serialized = json.dumps(state, allow_nan=False)
        checked = normalise_storm_state(json.loads(serialized))
        self.assertEqual(checked, state)
        self.assertEqual(checked['controls']['duration_hours'], tc)
        self.assertTrue(checked['controls']['show_scs_runoff'])
        self.assertNotEqual(checked['controls']['block_minutes'],
                            round(checked['controls']['block_minutes'], 2))
        checked['controls']['idf_style']['color'] = '#000000'
        checked['inputs']['precipitation_mm'] = 1.
        self.assertEqual(state['controls']['idf_style']['color'], '#173d52')
        self.assertEqual(state['inputs']['precipitation_mm'], inputs()['precipitation_mm'])

    def test_v2_migrates_with_scs_runoff_display_disabled(self):
        v3 = normalise_controls(legacy_controls())
        v2 = dict(v3)
        v2['version'] = 2
        for key in ('show_scs_runoff', 'show_runoff_coefficient', 'show_precipitation',
                    'show_threshold', 'antecedent_moisture'):
            v2.pop(key)
        migrated = normalise_controls(v2)
        self.assertEqual(migrated['version'], 4)
        self.assertFalse(migrated['show_scs_runoff'])
        self.assertEqual(migrated['antecedent_moisture'], 'normal')

    def test_v4_coefficient_axis_and_legend_round_trip_and_v3_migration(self):
        value = normalise_controls(legacy_controls())
        v3 = dict(value, version=3)
        for key in ('show_runoff_coefficient', 'show_precipitation',
                    'show_threshold', 'antecedent_moisture'):
            v3.pop(key)
        self.assertEqual(normalise_controls(v3), value)
        value.update(show_runoff_coefficient=True, show_accumulated=True,
                     show_precipitation=False, show_threshold=False)
        checked = normalise_controls(value)
        self.assertTrue(checked['show_runoff_coefficient'])
        self.assertFalse(checked['show_accumulated'])
        self.assertFalse(checked['show_precipitation'])
        self.assertFalse(checked['show_threshold'])
        self.assertEqual(normalise_controls(checked), checked)

    def test_v4_antecedent_moisture_defaults_to_normal_and_round_trips(self):
        controls = normalise_controls(legacy_controls())
        controls.pop('antecedent_moisture')
        previous = dict(version=1, controls=controls, inputs=inputs())
        migrated = normalise_storm_state(previous)
        self.assertEqual(migrated['controls'], dict(controls, antecedent_moisture='normal'))
        self.assertNotIn('antecedent_moisture', controls)
        for moisture in ('normal', 'dry', 'wet'):
            with self.subTest(moisture=moisture):
                selected = dict(controls, antecedent_moisture=moisture, show_scs_runoff=True)
                state = dict(previous, controls=selected)
                self.assertEqual(normalise_storm_state(json.loads(json.dumps(state))), state)
        for invalid in (None, True, 1, 'humid', ['dry'], {}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, 'humedad antecedente'):
                normalise_controls(dict(controls, antecedent_moisture=invalid))

    def test_pending_durations_and_missing_inputs_remain_pending(self):
        config = normalise_controls(legacy_controls())
        for mode in ('tc', 'custom'):
            with self.subTest(mode=mode):
                config.update(duration_mode=mode, duration_hours=None, block_minutes=None)
                state = dict(version=1, controls=config, inputs=None)
                self.assertEqual(normalise_storm_state(state), state)
                state['inputs'] = {key: None for key in inputs()}
                self.assertEqual(normalise_storm_state(state), state)
                legacy_inputs = {key: value for key, value in inputs().items()
                                 if key != 'daily_intensity_mm_h'}
                migrated = normalise_storm_state(dict(version=1, controls=config,
                                                      inputs=legacy_inputs))
                self.assertEqual(migrated['inputs']['daily_intensity_mm_h'], None)
                self.assertEqual({key: value for key, value in migrated['inputs'].items()
                                  if key != 'daily_intensity_mm_h'}, legacy_inputs)
        for invalid in (dict(config, block_minutes=3.), dict(config, duration_hours=1.)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                normalise_controls(invalid)

    def test_zero_duration_draft_survives_without_becoming_a_valid_storm(self):
        config = normalise_controls(legacy_controls())
        config.update(duration_mode='custom', duration_hours=0., block_minutes=0.)
        self.assertEqual(normalise_controls(config), config)
        state = dict(version=1, controls=config, inputs=inputs())
        checked = normalise_storm_state(json.loads(json.dumps(state, allow_nan=False)))
        self.assertEqual(checked, state)
        with self.assertRaisesRegex(ValueError, 'mayor que cero'):
            calculate_storm(checked['inputs'], duration_mode='custom',
                            duration_hours=checked['controls']['duration_hours'])

    def test_legacy_invalid_domain_draft_is_preserved_and_calculation_still_rejects_it(self):
        migrated = normalise_controls(legacy_controls(block_count=1000, block_minutes=3.))
        self.assertEqual(migrated['duration_hours'], 50)
        self.assertEqual(migrated['block_count'], 1000)
        self.assertEqual(migrated['block_minutes'], 3.)
        self.assertEqual(normalise_controls(migrated), migrated)
        with self.assertRaisesRegex(ValueError, '24 horas'):
            calculate_storm(inputs(), block_count=migrated['block_count'],
                            duration_mode=migrated['duration_mode'],
                            duration_hours=migrated['duration_hours'])

    def test_nonfinite_corrupted_and_inconsistent_controls_are_rejected(self):
        original = normalise_controls(legacy_controls())
        bad_values = (
            ('version', True), ('version', 5), ('duration_mode', 'legacy'),
            ('duration_hours', None), ('duration_hours', 0), ('duration_hours', -1),
            ('duration_hours', True), ('duration_hours', '1'),
            ('duration_hours', math.nan), ('duration_hours', math.inf),
            ('duration_hours', 10 ** 400), ('duration_hours', 1e308),
            ('block_minutes', 0), ('block_minutes', True), ('block_minutes', math.nan),
            ('block_minutes', math.inf), ('block_minutes', 10 ** 400),
            ('block_minutes', 5.01), ('block_count', 17), ('block_count', False),
            ('pluviogram_table_expanded', 1), ('idf_table_expanded', 'true'),
            ('show_scs_runoff', 1), ('show_runoff_coefficient', 1), ('show_threshold', 'true'),
        )
        for key, value in bad_values:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                normalise_controls(dict(original, **{key: value}))
        missing = dict(original)
        missing.pop('duration_mode')
        for config in (None, [], missing, dict(original, unexpected=True)):
            with self.subTest(config=config), self.assertRaises(ValueError):
                normalise_controls(config)
        for minutes in (.001, .123, 1441., math.nan, math.inf, True):
            with self.subTest(legacy_minutes=minutes), self.assertRaises(ValueError):
                normalise_controls(legacy_controls(block_minutes=minutes))

    def test_inputs_stay_independent_and_unavailable_values_are_not_replaced(self):
        original = dict(version=1, controls=legacy_controls(), inputs=inputs())
        original['inputs']['precipitation_mm'] = None
        original['inputs']['concentration_time_h'] = 25.
        checked = normalise_storm_state(original)
        self.assertIsNone(checked['inputs']['precipitation_mm'])
        self.assertEqual(checked['inputs']['concentration_time_h'], 25.)
        self.assertEqual(checked['controls']['duration_mode'], 'custom')
        for number in (math.nan, math.inf, True, '84.32', 10 ** 400):
            state = deepcopy(original)
            state['inputs']['precipitation_mm'] = number
            with self.subTest(number=number), self.assertRaises(ValueError):
                normalise_storm_state(state)


if __name__ == '__main__':
    unittest.main()
