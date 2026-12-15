"""SNCZI Anejo II, Tabla 2 and the five CLC classes of the example basin."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from caumax_consulta.clc2000_source import CLC_LEGEND
from caumax_consulta.internal_po_rules import (_TABLE, options_for, resolve_rule,
                                                validate_overrides)


class InternalPoRulesTests(unittest.TestCase):
    def test_complete_table_and_every_clc_family(self):
        # Counts per printed page (290–294), including same-value aliases
        # and the rows split across page breaks in codes 24211 and 24410.
        self.assertEqual(sum(len(entry) - 2 for entry in _TABLE), 38 + 37 + 27 + 36 + 40)
        national = {entry[0][:5] for entry in _TABLE}
        self.assertEqual(len(national), 106)
        self.assertEqual({code[:3] for code in national}, set(CLC_LEGEND))
        for code in national | set(CLC_LEGEND):
            with self.subTest(code=code):
                choices = options_for(code)
                self.assertTrue(choices)
                self.assertEqual(len(choices), len({r.key for r in choices}))
                self.assertEqual(len(choices), len({r.label for r in choices}))
                for rule in choices:
                    self.assertTrue(rule.code.startswith(code))
                    self.assertEqual(resolve_rule(code, {code: rule.key}), rule)
                    for band in (rule.flat, rule.steep):
                        self.assertEqual(len(band.values), 4)
                        self.assertTrue(all(isinstance(x, int) and x >= 0 for x in band.values))
                    if rule.needs_slope:
                        self.assertEqual((rule.flat.slope, rule.steep.slope), ('< 3 %', '≥ 3 %'))
                        self.assertIn((rule.flat.tillage, rule.steep.tillage),
                                      (('—', '—'), ('R/N', 'R'), ('R/N', 'N')))
                    else:
                        self.assertEqual(rule.flat, rule.steep)
                        self.assertEqual((rule.flat.slope, rule.flat.tillage), ('—', '—'))

    def test_group_c_in_example_basin(self):
        for code, snczi, flat, steep in (
                (112, '11200', 8, 8), (142, '14200', 18, 18),
                (211, '21100', 14, 10), (243, '24310', 13, 9), (312, '31200', 31, 31)):
            with self.subTest(code=code):
                choice = resolve_rule(code)
                self.assertEqual(choice.code, snczi)
                self.assertEqual((choice.flat.values[2], choice.steep.values[2]), (flat, steep))
                self.assertEqual(bool(choice.note), code in (142, 211, 243))

    def test_sports_areas_including_golf_and_specific_national_subtypes(self):
        self.assertEqual([o.code for o in options_for('142')], ['14200', '14210', '14220'])
        self.assertEqual(resolve_rule('142').flat.values, (79, 32, 18, 13))
        self.assertEqual(resolve_rule('14210').flat.values, (79, 32, 18, 13))
        self.assertEqual(resolve_rule('142', {'142': '14220'}).flat.values, (53, 23, 14, 10))
        self.assertEqual(resolve_rule('14220', {'142': '14200'}).flat.values, (53, 23, 14, 10))
        for code in ('11210', '11220', '31210', '31220'):
            self.assertEqual(resolve_rule(code).code, code)
            self.assertEqual(resolve_rule(code).flat, resolve_rule(code[:3]).flat)

    def test_dry_farming_crop_and_orientation_are_independent_of_the_soil_group(self):
        expected = {
            '21100-cereales-R': ((34, 21, 14, 12), (29, 17, 10, 8)),
            '21100-cereales-N': ((34, 21, 14, 12), (32, 19, 12, 10)),
            '21100-viveros': ((0, 0, 0, 0), (0, 0, 0, 0)),
            '21100-hortalizas-R': ((29, 19, 14, 11), (23, 13, 8, 6)),
            '21100-hortalizas-N': ((29, 19, 14, 11), (25, 16, 11, 8)),
            '21100-abandonadas': ((20, 14, 11, 8), (16, 10, 7, 5)),
        }
        for code in ('211', '21100'):
            self.assertEqual(resolve_rule(code).key, '21100-cereales-R')
            self.assertEqual({o.key: (o.flat.values, o.steep.values) for o in options_for(code)}, expected)
            chosen = resolve_rule(code, {code: '21100-hortalizas-N'})
            self.assertEqual((chosen.flat.tillage, chosen.steep.tillage), ('R/N', 'N'))
            self.assertFalse(chosen.note)

    def test_mosaic_subtypes(self):
        choices = {o.key: (o.flat.values, o.steep.values) for o in options_for('243')}
        self.assertEqual(choices, {
            '24310-R': ((30, 19, 13, 10), (26, 15, 9, 6)),
            '24310-N': ((30, 19, 13, 10), (28, 17, 11, 8)),
            '24320-R': ((47, 25, 16, 13), (37, 20, 12, 9)),
            '24320-N': ((47, 25, 16, 13), (42, 23, 14, 11)),
            '24330': ((120, 55, 22, 14), (70, 33, 18, 13)),
        })
        self.assertEqual(resolve_rule('24320', {'243': '24330'}).code, '24320')
        self.assertEqual(resolve_rule('24320', {'24320': '24320-N'}).steep.tillage, 'N')
        for code in ('242', '243', '331', '512'):
            padded = code + '00'
            self.assertTrue(resolve_rule(padded).note)
            self.assertEqual(options_for(code), options_for(padded))
            self.assertNotEqual(resolve_rule(padded).code, padded)

    def test_table_page_breaks_and_corrected_codes(self):
        self.assertEqual(resolve_rule('24211').steep.values, (26, 15, 9, 6))
        self.assertEqual(resolve_rule('24211').flat.values, (30, 19, 13, 10))
        self.assertEqual(resolve_rule('24410').steep.values, (53, 23, 14, 9))
        self.assertEqual(resolve_rule('24410').flat.values, (80, 35, 17, 10))
        self.assertEqual(resolve_rule('33230').steep.values, (3, 3, 3, 3))
        self.assertEqual(resolve_rule('33230').flat.values, (5, 5, 5, 5))
        self.assertIsNone(resolve_rule('22230'))
        self.assertEqual(resolve_rule('51120').description, 'Canales artificiales')
        self.assertEqual(resolve_rule('51220').description, 'Embalses')
        self.assertEqual(resolve_rule('51220').flat.values, (0, 0, 0, 0))
        self.assertEqual(resolve_rule('41200').flat.values, (248, 99, 25, 16))

    def test_missing_data_and_invalid_overrides(self):
        for code in (None, '', '2', '999', '21199', '211.0', '211A'):
            self.assertEqual(options_for(code), ())
            self.assertIsNone(resolve_rule(code))
        self.assertEqual(validate_overrides(None), {})
        overrides = {'211': '21100-hortalizas-N', '24300': '24330'}
        self.assertEqual(validate_overrides(overrides), overrides)
        for invalid in ([], {'999': '14200'}, {'142': '21100-viveros'}, {'211': None},
                        {'24320': '24310-R'}, {211: '21100-cereales-N'}):
            with self.assertRaises(ValueError):
                validate_overrides(invalid)
        with self.assertRaises(ValueError):
            resolve_rule('211', {'211': '24330'})


if __name__ == '__main__':
    unittest.main()
