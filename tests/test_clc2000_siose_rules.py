"""SIOSE 2005 CODE labels, including real IGN samples from Catalonia and Castilla y León."""
from fractions import Fraction
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from caumax_consulta.clc2000_siose_rules import (
    infer_mosaic_242, infer_mosaic_243, infer_snczi, parse_siose,
)
from caumax_consulta.internal_po_rules import _TABLE


class SioseCodeTests(unittest.TestCase):
    def test_nested_shares_and_attributes(self):
        labels = parse_siose(' I(75EDU(53EDFea_23OCT_19VAP_05ZAU)_25EAI(EDFea))  ')
        self.assertEqual(len(labels), 5)
        self.assertEqual(sum(row.percent for row in labels), 100)
        self.assertEqual(labels[0], ('EDF', {'ea'}, Fraction(159, 4), 'EDU'))
        self.assertEqual(labels[-1], ('EDF', {'ea'}, 25, 'EAI'))
        self.assertEqual(parse_siose('LOLabsc'), (('LOL', {'ab', 'sc'}, 100, ''),))

    def test_ign_labels_from_lleida_and_priorat(self):
        labels = parse_siose('I(62CHLrr_13LFNrr_09PST_06UER(CHLrr)_05SDNze_05NRV(EDFea))')
        self.assertEqual(labels[3], ('CHL', {'rr'}, 6, 'UER'))
        priorat = ('I(38A(80MTR_15CNF_05PST)_18LFNabsc_17MTR_08PSTpc_06SDNze_'
                   '05MTRpc_04A(60MTR_35CNF_05PST)_04LVIsc)')
        trees = sum(row.percent for row in parse_siose(priorat) if row.name == 'CNF')
        self.assertEqual(trees, Fraction(71, 10))

    def test_bad_labels_never_supply_partial_matches(self):
        for value in (None, '', 22310, ' ', 'LOLscrr', 'LOLzz', '50LOLsc',
                      'R(75LOLsc_20MTR)', 'I(80LOLsc_25MTR)', 'A(70LOLsc_MTR)',
                      'R(80LOLsc_20I(70MTR_20PST))', 'R(75LOLsc_25PST',
                      'I(60LOLsc_40PST)MTR', 'I(LOLsc_)', 'LOLsc,', 'I()',
                      'A(' * 20 + 'LOLsc' + ')' * 20):
            with self.subTest(value=value):
                self.assertEqual(parse_siose(value), ())
                self.assertEqual(infer_snczi('223', value), '')


class SioseInferenceTests(unittest.TestCase):
    def check_codes(self, examples):
        official = {row[0][:5] for row in _TABLE}
        for family, label, expected in examples:
            with self.subTest(family=family, label=label):
                code = infer_snczi(family, label)
                self.assertEqual(code, expected)
                if code:
                    self.assertIn(code, official)
                    self.assertEqual(code[:3], str(family))
                    self.assertFalse(code.endswith('00'))

    def test_irrigated_and_dry_crops(self):
        self.check_codes([
            (212, 'I(62CHLrr_13LFNrr_09PST_06UER(CHLrr)_05SDNze_05NRV(EDFea))', '21210'),
            ('212', 'CHLsc', ''), ('221', 'LVIabsc', '22110'),
            ('221', 'OVD(70LVIrn_30LOLsc)', '22120'),
            ('222', 'LFNsc', '22210'), ('222', 'I(91LFNrr_09CHLrr)', '22220'),
            ('222', 'LFCrr', '22221'), ('222', 'LFC', ''),
            ('223', 'LOLscab', '22310'), ('223', 'LOLfzrr', '22320'),
            ('223', 'I(40LOLsc_30LOLrr_30LOLabrr)', '22320'),
            ('223', 'I(50LOLsc_50LOLrr)', ''), ('221', 'I(75PST_25LVIrr)', ''),
        ])

    def test_agricultural_mosaics_have_consistent_irrigation_and_substantial_shares(self):
        self.check_codes([
            ('241', 'R(70CHLsc_30LVIsc)', '24110'), ('241', 'I(70CHLrr_30LFNrr)', '24120'),
            ('241', 'I(70CHLrr_30LFNsc)', ''), ('241', 'CHLrr', ''),
            ('242', 'I(55CHLsc_45PRDsc)', '24211'), ('242', 'I(55LOLsc_45LVIsc)', '24212'),
            ('242', 'R(65CHLsc_35LOLabsc)', '24213'), ('242', 'R(50CHLrn_50PRDrr)', '24221'),
            ('242', 'I(58LFCrr_42LFNrr)', '24222'), ('242', 'I(50CHLrr_50LFNrr)', '24223'),
            ('242', 'I(60CHLrr_40LFNsc)', ''), ('242', 'I(98CHLrr_02LFNsc)', ''),
            ('242', 'I(65CHLrr_35LFN)', ''), ('242', 'I(51PST_49LVIsc)', ''),
            ('242', 'CHLsc', ''), ('242', 'I(65CHLrr_35PST)', ''),
            ('243', 'I(65CHLsc_35MTR)', ''), ('243', 'LFCrr', ''),
            ('243', 'PRDsc', ''), ('243', 'PST', ''),
            ('244', 'DHS(70PST_20FDC_10MTR)', '24410'), ('244', 'DHS(75CHLsc_25FDP)', '24420'),
            ('244', 'I(75CHLsc_25FDP)', ''),
        ])

    def test_mosaic_242_uses_clipped_areas_not_field_counts(self):
        examples = [
            ([('CHLsc', 55), ('PRDsc', 20), ('PST', 25)], '24211'),
            ([('LVIsc', 65), ('LFNsc', 15), ('CHLsc', 5)], '24212'),
            ([('LVIsc', 65), ('CHLsc', 25)], '24213'),
            ([('CHLrn', 30), ('I(90PRDrr_10EDFea)', 60)], '24221'),
            ([('LFCrr', 35), ('LFNrr', 40), ('PST', 25)], '24222'),
            ([('CHLrr', 60), ('LOLrn', 35)], '24223'),
            ([('LOLsc', 50), ('LFNrn', 25), ('MTR', 25)], ''),
            ([('CHLsc', 73), ('LVIsc', 15), ('PST', 12)], ''),
            ([('CHLsc', 50), ('LVIsc', 34), ('MTR', 16)], ''),
            ([('CHLsc', 65), ('PRDrr', 20), ('PST', 15)], ''),
            ([('CHLsc', 99), ('CHLsc', 1)], ''),
            ([('LVIsc', 30), ('LOLsc', 40)], ''),
        ]
        for rows, expected in examples:
            with self.subTest(rows=rows):
                self.assertEqual(infer_mosaic_242(rows, area_m2=100), expected)
                self.assertEqual(infer_mosaic_242(reversed(rows), area_m2=100), expected)
        self.assertEqual(infer_mosaic_242([('LVIsc', 30), ('LOLsc', 40)]), '24212')
        self.assertEqual(infer_mosaic_242([('LVIsc', 30), ('LOLsc', 40), (None, 30)]), '')

    def test_mosaic_242_rejects_bad_areas_and_overlapping_totals(self):
        for area in (0, -1, 'bad', float('nan'), float('inf'), 99):
            with self.subTest(area=area):
                rows = [('LVIsc', 50), ('LOLsc', 50)]
                self.assertEqual(infer_mosaic_242(rows, area_m2=area), '')
        for row in (None, ('LFNsc', -1), ('LFNsc', float('nan')), ('LFNsc', 'bad')):
            self.assertEqual(infer_mosaic_242([('LVIsc', 50), ('LOLsc', 50), row]), '')
        self.assertEqual(infer_mosaic_242([]), '')

    def test_mosaic_243_combines_natural_land_and_compatible_crops(self):
        examples = [
            ([('MTR', 50), ('LFNsc', 25), ('LFCrr', 5)], '24310'),
            ([('PST', 18), ('CNF', 30), ('I(90CHLrn_10MTR)', 42)], '24320'),
            ([('PRD', 40), ('FDC', 25), ('MTR', 15), ('PST', 20)], '24330'),
            ([('PRDsc', 35), ('PST', 65)], ''),
            ([('PST', 75), ('FDC', 25)], ''),
            ([('PRD', 50), ('CHLsc', 15), ('MTR', 35)], ''),
            ([('LFNsc', 50), ('CHL', 15), ('MTR', 35)], ''),
            ([('LFNsc', 50), ('CHLrr', 6), ('MTR', 44)], ''),
            ([('LFCrr', 17), ('MTR', 60), ('PST', 23)], ''),
            ([('LFCrr', 76), ('MTR', 24)], ''),
            ([('LFCrr', 30), ('MTR', 30)], ''),
            ([('CHLrr', 55), ('MTR', 60)], ''),
        ]
        for rows, expected in examples:
            with self.subTest(rows=rows):
                self.assertEqual(infer_mosaic_243(rows, area_m2=100), expected)
                self.assertEqual(infer_mosaic_243(reversed(rows), area_m2=100), expected)
        self.assertEqual(infer_mosaic_243([('LFCrr', 30), ('MTR', 30)]), '24320')
        self.assertEqual(infer_mosaic_243([]), '')

    def test_broad_leaves_plantations_and_riparian_forest(self):
        self.check_codes([
            ('311', 'I(66FDP_24MTR_10FDCfr)', '31110'), ('311', 'FDC', '31120'),
            ('311', 'I(87FDPpl_09CNFpl_04MTR)', '31130'), ('311', 'FDCpl', '31130'),
            ('311', 'I(48FDC_37FDP_15PST)', '31140'),
            ('311', 'A(40FDCfr_30FDPfr_30ACU)', '31150'), ('311', 'FDCfrpl', ''),
            ('311', 'I(92MTRfr_08A(60FDCfr_35MTRfr_05PST))', ''),
            ('311', 'EPU(65FDC_35ZAU)', ''), ('311', 'CNFpl', ''),
        ])

    def test_transitional_woodland_requires_trees_and_shrubs(self):
        self.check_codes([
            ('324', 'A(80MTR_20FDC)', '32410'), ('324', 'A(65MTR_25CNF_10PST)', '32420'),
            ('324', 'I(60A(80MTR_20FDC)_40A(70MTR_30CNF))', '32430'),
            ('324', 'A(80MTR_20PST)', ''), ('324', 'CNF', ''),
            ('323', 'I(49MTR_46MTRpc_05UER(CHLrr))', ''), ('323', 'MTR', ''),
            ('312', 'CNF', ''), ('321', 'PSTam', ''),
        ])

    def test_named_associations_and_other_land_uses(self):
        self.check_codes([
            ('112', 'I(69UEN(60EDFva_25ZAU_15VAP)_31EPU(ZAU))', '11210'),
            ('112', 'UDS(50EDFva_50ZAU)', '11220'),
            ('121', 'IPO(80EDFnv_20VAP)', '12110'),
            ('121', 'I(47TCO(ZEV)_46TCO(EDFem)_07EDU(EDFem))', ''),
            ('122', 'NRV(VAP)', '12210'), ('122', 'NRF(VAP)', '12220'),
            ('142', 'ECG(90ZAU_10EDFea)', '14210'), ('142', 'EDP(OCT)', '14220'),
            ('331', 'PDA', '33110'), ('331', 'I(75RMB_25MTRfr)', ''),
            ('332', 'CCH', '33220'), ('332', 'CLCcu', '33230'),
            ('333', 'SDNze', '33320'), ('333', 'SDN', ''),
            ('512', 'ALG', '51210'), ('512', 'AEM', '51220'),
        ])

    def test_no_invented_subtype_or_overwrite(self):
        for code in ('31150', '31100', 31110, '3111', None, 'XYZ', 222, 243, 244, '313'):
            with self.subTest(code=code):
                self.assertEqual(infer_snczi(code, 'FDP'), '')


if __name__ == '__main__':
    unittest.main()
