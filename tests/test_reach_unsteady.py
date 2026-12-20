import unittest

import numpy as np

from caumax_consulta import reach_unsteady as model


def rectangular(bed, width=4., walls=5.):
    profile = np.array([[0, walls], [0, 0], [width, 0], [width, walls]])
    return [profile+[0, z] for z in bed]


class UnsteadyTests(unittest.TestCase):
    def test_exact_section_integrals_and_inverse(self):
        rectangle = model._section(rectangular([3.])[0])
        triangle = model._section([[0, 3], [3, 0], [6, 3]])
        geom = model._Geometry([rectangle, triangle])
        stage = np.array([4.5, 2.])
        area, width, pressure = geom.at_stage(stage)
        np.testing.assert_allclose(area, [6., 4.])
        np.testing.assert_allclose(width, [4., 4.])
        np.testing.assert_allclose(pressure/model._G, [4.5, 8./3.])
        h, w, radius = geom.at_area(area)
        np.testing.assert_allclose(h, stage)
        np.testing.assert_allclose(w, width)
        np.testing.assert_allclose(radius, [6./7., 1./np.sqrt(2.)])

    def test_lake_at_rest_variable_bed_unequal_widths_and_dry_bank(self):
        sections = [model._section(p) for p in [
            [[0, 5], [6, 0], [13, 3]], [[0, 4], [2, 1], [4, 1], [8, 4]],
            *rectangular([.5, 4.])]]
        faces = model._Geometry([model._interface(a, b) for a, b in zip(sections, sections[1:])])
        mass, left, right, _ = model._flux(faces, np.array([2., 2., 2., 4.]), np.zeros(4))
        for flux in (mass, left, right):
            np.testing.assert_allclose(flux, 0., atol=1.e-13)

    def test_dry_reach_stays_dry(self):
        stations = [0, 13, 45, 50]
        bed = [100., 99.87, 99.55, 99.5]
        out = model.solve_unsteady(stations, rectangular(bed), [0., 0.], 60.)
        np.testing.assert_allclose(out['stage'], [bed]*3)
        for name in ('velocity', 'q', 'froude', 'outflow', 'volume_in', 'balance_error'):
            np.testing.assert_allclose(out[name], 0.)

    def test_flood_wave_propagates_with_conservative_boundary_volumes(self):
        stations = np.linspace(0., 1000., 21)
        bed = 95.-.001*stations
        inflow = [0, 0, 5, 10, 20, 35, 40, 35, 20, 10, 5]+[0]*22
        out = model.solve_unsteady(stations, rectangular(bed, 10), inflow, 60.)
        np.testing.assert_array_equal(out['inflow'], [0]+inflow)
        np.testing.assert_array_equal(out['times'], np.arange(len(inflow)+1)*60)
        self.assertTrue(np.all(out['stage'] >= bed-1.e-8))
        np.testing.assert_allclose(out['q'][:3], 0.)
        self.assertGreater(out['substeps'], len(inflow))
        self.assertGreater(out['outflow'].argmax(), out['inflow'].argmax())
        self.assertGreater(out['outflow'].max(), 0.)
        self.assertLess(out['outflow'].max(), max(inflow))
        self.assertAlmostEqual(out['volume_in'], sum(inflow)*60.)
        self.assertAlmostEqual(out['volume_out'], out['outflow'].sum()*60.)
        lengths = np.r_[25., np.full(19, 50.), 25.]
        self.assertAlmostEqual(out['volume_stored'], 10.*(out['stage'][-1]-bed) @ lengths)
        self.assertAlmostEqual(out['balance_error'], 0., places=7)

    def test_uniform_flow_approaches_manning_depth(self):
        x = np.arange(0., 201., 20.)
        bed = -.001*x
        out = model.solve_unsteady(x, rectangular(bed), [8]*30, 60., manning=.025)
        depth = out['stage'][-1, 5]-bed[5]
        area = 4*depth
        radius = area/(4+2*depth)
        self.assertAlmostEqual(area*radius**(2./3.)*np.sqrt(.001)/.025, 8., delta=.04)
        self.assertAlmostEqual(out['outflow'][-1], 8., delta=.001)

    def test_jump_at_change_from_steep_to_mild_bed(self):
        x = np.arange(0., 201., 5.)
        bed = -.02*np.minimum(x, 80.)-.0002*np.maximum(x-80., 0.)
        out = model.solve_unsteady(x, rectangular(bed), [8]*20, 20., manning=.02)
        fr = out['froude'][-1]
        depth = out['stage'][-1]-bed
        jumps = (fr[:-1] > 1.) & (fr[1:] < 1.) & (np.diff(depth) > .1)
        self.assertTrue(np.any(jumps))
        self.assertTrue(np.all(np.isfinite(out['velocity'])))
        self.assertAlmostEqual(out['balance_error'], 0., places=7)

    def test_warnings_for_exceeded_lateral_limits(self):
        out = model.solve_unsteady([0., 30.], rectangular([10., 10.], walls=.1), [10], 60.)
        self.assertIn('paredes verticales', ' '.join(out['warnings']))

    def test_invalid_inputs_and_cancellation(self):
        profiles = rectangular([3., 2.])
        for x, q, dt in (([0, 0], [1], 1), ([0, 1], [-1], 10), ([0, 2], [1], 0)):
            with self.assertRaises(ValueError):
                model.solve_unsteady(x, profiles, q, dt)
        with self.assertRaises(ValueError):
            model.solve_unsteady([0, 3], [profiles[0], [[0, 0], [1, np.nan]]], [1], 60.)
        seen = []
        with self.assertRaises(InterruptedError):
            model.solve_unsteady([0, 30], profiles, [1, 2], 60.,
                                 cancelled=lambda:bool(seen), progress=seen.append)
        self.assertEqual(seen, [50.])
