"""Verify closure-relative hypsometry without changing the saved raw terrain."""
import base64
import struct
from types import SimpleNamespace
import unittest

import numpy as np

from caumax_consulta.hypsometry_data import build_hypsometric_curve
from caumax_consulta.outlet_hypsometry import build_outlet_hypsometry, outlet_hypsometry


class OutletHypsometryTests(unittest.TestCase):
    def test_exact_weighted_projection_retains_area_and_cells(self):
        elevations = np.array([90., 95., 100., 150.])
        weights = np.array([1., 2., 4., 3.])
        result = build_outlet_hypsometry(elevations, 1e-5, 100., weights)
        curve = result['curve']
        self.assertEqual(curve['valid_count'], 4)
        self.assertEqual(curve['area_km2'], 1e-5)
        self.assertEqual(curve['population'], 'valid_cell_area')
        self.assertEqual((curve['zmin_m'], curve['zmax_m']), (100., 150.))
        self.assertEqual((curve['elevation_m'][-1], curve['elevation_m'][0]), (100., 150.))
        self.assertEqual((result['zmean_m'], result['zmedian_m']), (115., 100.))
        self.assertAlmostEqual(curve['hi_exact'], .3)
        self.assertFalse(result['approximate'])
        np.testing.assert_array_equal(elevations, [90., 95., 100., 150.])

    def test_old_profile_can_estimate_only_the_clamped_part_of_saved_mean(self):
        raw = build_hypsometric_curve([0., 10.], .01)
        packed = base64.b64encode(struct.pack('<2d', 5., 10.)).decode('ascii')
        analysis = SimpleNamespace(values=dict(zmean_m=5., zmedian_m=5.),
                                   diagnostics=dict(hypsometric_curve=raw, main_course_heights_b64=packed))
        result = outlet_hypsometry(analysis)
        self.assertIs(result['approximate'], True)
        self.assertEqual(result['curve']['zmin_m'], 5.)
        self.assertAlmostEqual(result['zmean_m'], 6.25)
        self.assertAlmostEqual(result['curve']['hi_exact'], .25)
        self.assertEqual(raw['zmin_m'], 0.)
        exact = build_outlet_hypsometry([0., 10.], .01, 5.)
        self.assertEqual(exact['zmean_m'], 7.5)
        self.assertEqual(exact['curve']['hi_exact'], .5)

    def test_no_values_below_closure_reuses_exact_legacy_statistics(self):
        raw = build_hypsometric_curve([5., 10.], .01)
        analysis = SimpleNamespace(values=dict(zmean_m=7.5, zmedian_m=7.5),
                                   diagnostics=dict(hypsometric_curve=raw, main_outlet_z_m=5.))
        result = outlet_hypsometry(analysis)
        self.assertIs(result['approximate'], False)
        self.assertEqual(result['curve']['hi_exact'], .5)

    def test_all_cotas_at_closure_keep_area_and_undefined_hi(self):
        result = build_outlet_hypsometry([90., 95., 100.], .01, 100.)
        curve = result['curve']
        self.assertEqual((curve['zmin_m'], curve['zmax_m']), (100., 100.))
        self.assertEqual((result['zmean_m'], result['zmedian_m']), (100., 100.))
        self.assertEqual(curve['valid_count'], 3)
        self.assertIsNone(curve['hi_exact'])


if __name__ == '__main__':
    unittest.main()
