"""Numerical invariants of the terrain, sections and Strahler calculations."""
import math
import unittest

import numpy as np

from caumax_consulta.basin_morphology import _dimensions, _distribution, _network


class MorphologyTests(unittest.TestCase):
    def test_width_does_not_span_a_hole(self):
        # A long arrow with a centred hole. Only one continuous interval counts.
        outer = np.array([(0,-2),(10,-2),(13,0),(10,2),(0,2),(0,-2)])
        hole = np.array([(3,-1),(7,-1),(7,1),(3,1),(3,-1)])
        far, length, sections, widest = _dimensions(
            (outer,hole),np.array([0.,0.]),lambda:False)
        self.assertEqual(far,(13.,0.))
        self.assertEqual(length,13.)
        self.assertAlmostEqual(sections[widest][1],4.)
        x,width,p,q = min(sections,key=lambda s:abs(s[0]-5.))
        self.assertTrue(3 < x < 7)
        self.assertAlmostEqual(width,1.)
        self.assertAlmostEqual(math.dist(p,q),1.)

    def test_histogram_uses_actual_area_and_valid_cells_even_for_constant_terrain(self):
        values = np.array([[0.,6.,12.],[np.nan,6.,12.]])
        weights = np.array([[4.,1.,2.],[10.,2.,1.]])
        valid = np.isfinite(values)
        d = _distribution('Cota','m',values,valid,weights,25.,1)
        self.assertEqual(d.valid_m2,10.)
        self.assertEqual(d.mean,5.4)
        self.assertEqual(d.image[1,0],0)
        np.testing.assert_array_equal(d.area, np.bincount(d.image[valid],weights=weights[valid])[1:])
        flat = _distribution('Cota','m',np.ones_like(values),valid,None,25.,2)
        self.assertEqual(flat.area.tolist(),[125.])
        self.assertEqual(flat.deviation,0.)
        self.assertEqual(flat.statistics.median, 1.)
        self.assertIsNone(_distribution('Cota','m',values,valid & False,None,25.,1))

    def test_native_statistics_do_not_depend_on_classes_or_display_sampling(self):
        values = np.array([[20., 0., np.nan], [30., 10., -9999.]])
        weights = np.array([[7, 1, 50], [1, 1, 1000]])
        valid = np.isfinite(values) & (values != -9999.)
        field = _distribution('Altitud', 'm', values, valid, weights, 25., 2, 50.)
        self.assertEqual(field.image.tolist(), [[1, 0]])
        self.assertEqual(field.area.tolist(), [10.])
        stats = field.statistics
        self.assertEqual((stats.minimum, stats.maximum, stats.mean), (0., 30., 18.))
        np.testing.assert_allclose((stats.p25, stats.median, stats.p90), (12.5, 18.75, 28.75))
        plain = _distribution('Altitud', 'm', values, valid, None, 25., 1).statistics
        self.assertEqual((plain.minimum, plain.maximum, plain.mean), (0., 30., 15.))
        self.assertEqual((plain.p25, plain.median, plain.p90), (7.5, 15., 27.))

    def test_strahler_y_has_two_first_order_streams_and_one_second_order(self):
        directions = np.array([[2,0,8],[0,4,0],[0,0,0]],dtype='uint8')
        def network(threshold):
            return _network(directions,np.ones_like(directions,bool),7,10.,10.,None,
                            threshold,1,lambda:False)
        orders, raster, connected = network(100)
        self.assertEqual(connected,400.)
        np.testing.assert_allclose(orders, [(1,2,20*math.sqrt(2)),(2,1,10.)])
        np.testing.assert_array_equal(raster,[[1,0,1],[0,2,0],[0,2,0]])
        self.assertEqual(network(300)[0],[(1,1,10.)])
        self.assertEqual(network(500)[0],[])
