"""Offline checks for the NASA GIBS v1.3 classes used in basin statistics."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.satellite_gibs_classes import GIBS_CLASSES


class GibsClassTests(unittest.TestCase):
    def test_unique_visible_colours_and_units_per_layer(self):
        sizes = {key: (unit, len(rows)) for key, (unit, rows) in GIBS_CLASSES.items()}
        self.assertEqual(sizes, {
            'gibs_lst_day': ('K', 252), 'gibs_lst_night': ('K', 252),
            'gibs_cloud_fraction': ('%', 101), 'gibs_cloud_top': ('K', 160),
            'gibs_precipitation': ('mm/h', 220), 'gibs_snow': ('NDSI', 100),
        })
        for key, (_, rows) in GIBS_CLASSES.items():
            with self.subTest(key=key):
                self.assertEqual(len({rgb for _, _, rgb in rows}), len(rows))
                for low, high, rgb in rows:
                    self.assertRegex(rgb, r'^[0-9a-f]{6}$')
                    self.assertTrue(high is None or high >= low)

    def test_discrete_values_and_transparent_snow_zero(self):
        for key, start in (('gibs_snow', 1), ('gibs_cloud_fraction', 0)):
            self.assertEqual([(lo, hi) for lo, hi, _ in GIBS_CLASSES[key][1]],
                             [(i, i) for i in range(start, 101)])
        self.assertNotIn('00ff00', {rgb for _, _, rgb in GIBS_CLASSES['gibs_snow'][1]})

    def test_colours_are_product_specific_and_temperatures_are_scaled(self):
        self.assertEqual(GIBS_CLASSES['gibs_lst_day'], GIBS_CLASSES['gibs_lst_night'])
        self.assertIn((275., 275.6, '66ff12'), GIBS_CLASSES['gibs_lst_day'][1])
        self.assertIn((50, 50, '00dc00'), GIBS_CLASSES['gibs_cloud_fraction'][1])
        self.assertIn((255, 255.5, '00dc00'), GIBS_CLASSES['gibs_cloud_top'][1])

    def test_imerg_rain_and_snow_have_unbounded_top_classes(self):
        rows = GIBS_CLASSES['gibs_precipitation'][1]
        self.assertEqual([(lo, rgb) for lo, hi, rgb in rows if hi is None],
                         [(53.0884, '330000'), (53.0884, '3a0330')])
        self.assertEqual({rgb for lo, _, rgb in rows if lo == .1}, {'00764e', 'b1faee'})
        self.assertTrue(all(lo >= .1 for lo, _, _ in rows))
        self.assertFalse({'808080', 'bfbfbf'} & {rgb for _, _, rgb in rows})


if __name__ == '__main__':
    unittest.main()
