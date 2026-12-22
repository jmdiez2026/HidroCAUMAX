"""Manual 5.2-IC dependencies, override precedence and no stale results."""
import math
import unittest

from caumax_consulta.rational_manual import calculate_manual, rainfall_anchors, RULES


class ManualRationalTests(unittest.TestCase):
    def test_native_edits_keep_mdt25_cell_area_only_in_small_basin_mode(self):
        native = dict(area=.123125, c=.5, intensity=48.703, kt=1.02)
        small = calculate_manual(period=25, native=native, exact_area=True)
        standard = calculate_manual(period=25, native=native)
        self.assertAlmostEqual(small.flow, .5 * 48.70 * .123125 * 1.02 / 3.6)
        self.assertAlmostEqual(standard.flow, .5 * 48.70 * .12 * 1.02 / 3.6)

    def test_empty_and_point_only(self):
        empty = calculate_manual(period=100)
        self.assertTrue(all(v is None for v in empty.values.values()))
        self.assertIsNone(empty.flow)
        data = calculate_manual(sampled={'pd': 86.81, 'ccc': 0., 'torrentiality': 10.}, period=100)
        self.assertEqual({k for k, v in data.values.items() if v is not None},
                         {'pd', 'ccc', 'torrentiality'})
        self.assertIsNone(data.flow)

    def test_all_dependencies_follow_the_native_equations(self):
        inputs = dict(area='3', distance='5707', highest='862', lowest='809',
                      pd='86,81', ccc='0', torrentiality='10', p0='14',
                      beta='0,70', ft='1,44')
        result = calculate_manual(inputs, period=100)
        v = result.values
        tc = .3 * ((5707/1000) / ((862-809)/5707)**.25)**.76
        self.assertAlmostEqual(v['tc'], tc)
        self.assertAlmostEqual(v['fra'], 1 - math.log10(3)/15)
        self.assertAlmostEqual(v['corrected'], 86.81 * v['fra'])
        self.assertAlmostEqual(v['id'], v['corrected']/24)
        self.assertAlmostEqual(v['intensity'], v['id'] * 10**((28**.1-tc**.1)/(28**.1-1)))
        self.assertAlmostEqual(v['computed_rainfall'], v['intensity'] * tc)
        self.assertAlmostEqual(v['p0_corrected'], 14*.7*1.44)
        ratio = v['corrected']/v['p0_corrected']
        self.assertAlmostEqual(v['c'], (ratio-1)*(ratio+23)/(ratio+11)**2)
        self.assertAlmostEqual(v['kt'], 1+tc**1.25/(tc**1.25+14))
        self.assertAlmostEqual(result.flow, v['c']*v['intensity']*3*v['kt']/3.6)

    def test_overrides_are_authoritative_and_every_dependent_field_is_recomputed(self):
        manual = dict(area=3, tc=1, pd=50, ccc=10, torrentiality=10, p0=10, beta=1, ft=1)
        first = calculate_manual(manual, period=30)
        second = calculate_manual(dict(manual, tc=2, pd=70), period=30)
        self.assertNotEqual(first.flow, second.flow)
        self.assertEqual(second.values['tc'], 2)
        self.assertEqual(second.origins['tc'], 'manual')
        third = calculate_manual(dict(manual, intensity=20, c=.5, kt=1.1), period=30)
        self.assertAlmostEqual(third.flow, .5*20*3*1.1/3.6)
        fourth = calculate_manual(dict(manual, intensity='-'), period=30)
        self.assertIsNone(fourth.flow)
        self.assertIn('intensity', fourth.errors)
        self.assertIsNone(fourth.values['computed_rainfall'])
        self.assertEqual(calculate_manual(dict(manual, c=0), period=30).flow, 0)
        self.assertIsNone(calculate_manual(dict(manual, area=51), period=30).flow)
        self.assertIsNone(calculate_manual(manual, period=501).flow)

    def test_bypass_missing_geometry_and_invalid_slope(self):
        values = dict(distance=500, highest=100, lowest=100)
        result = calculate_manual(values, period=100)
        self.assertIsNone(result.values['tc'])
        self.assertIn('tc', result.errors)
        result = calculate_manual(dict(values, tc=2), period=100)
        self.assertEqual(result.values['tc'], 2)

    def test_log_interpolation_and_no_extrapolation(self):
        self.assertEqual(rainfall_anchors(100), ((100, 1.),))
        anchors = rainfall_anchors(30)
        self.assertEqual([x[0] for x in anchors], [25,100])
        self.assertAlmostEqual(anchors[1][1], math.log(30/25)/math.log(100/25))
        self.assertAlmostEqual(sum(x[1] for x in anchors), 1)
        for t in (1, 501, 'nan'):
            with self.assertRaises(ValueError):
                rainfall_anchors(t)


if __name__ == '__main__':
    unittest.main()
