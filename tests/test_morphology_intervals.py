"""Numerical and active-grid checks for automatic and user-sized intervals."""
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import ogr

from caumax_consulta import basin_morphology as morph
from caumax_consulta.terrain import analyze_basin


class MorphologyIntervals(unittest.TestCase):
    def field(self, values, width, weights=None, stride=1):
        data = np.asarray(values, dtype=float)
        return morph._distribution('Altitud','m',data,np.isfinite(data),weights,4.,stride,width)

    def test_decimal_boundaries_and_negative_elevations(self):
        field = self.field([[-.21,-.2,-.1,0.,.1,.2,.3,.4,np.nan]],.1)
        np.testing.assert_array_equal(field.edges,[-.3,-.2,-.1,0.,.1,.2,.3,.4])
        np.testing.assert_array_equal(field.area,[4.]*6+[8.])
        np.testing.assert_array_equal(field.image,[[1,2,3,4,5,6,7,7,0]])
        self.assertEqual((field.minimum,field.maximum,field.width),(-.21,.4,.1))

    def test_partial_cells_and_full_resolution_histogram(self):
        values = [[740.31,745.,np.nan],[750.,751.,785.]]
        weights = np.array([[.25,.75,12.],[2.,4.,.5]])
        field = self.field(values,5.,weights,stride=2)
        np.testing.assert_array_equal(field.area,[.25,.75,6.,0.,0.,0.,0.,0.,.5])
        np.testing.assert_array_equal(field.image,[[1,0]])
        self.assertEqual(field.valid_m2,7.5)
        auto = self.field(values,0.,weights)
        np.testing.assert_array_equal(auto.edges,np.linspace(740.31,785.,13))
        self.assertEqual(auto.width,0.)
        self.assertEqual((field.mean,field.deviation),(auto.mean,auto.deviation))

    def test_flat_terrain_uses_one_bin(self):
        for value in (0.,-2.,.6):
            field = self.field([[value,value]],2.)
            self.assertEqual(field.area.tolist(),[8.])
            self.assertEqual(field.edges.tolist(),[2.*(value//2),2.*(value//2+1)])
            self.assertEqual(field.image.tolist(),[[1,1]])

    def test_many_classes_keep_the_last_map_index_and_transparency(self):
        n = morph.MAX_INTERVALS
        field = self.field([[np.nan,0.,255.,n]],1.)
        np.testing.assert_array_equal(field.image,[[0,1,256,n]])
        self.assertEqual(field.area[-1],4.)
        self.assertEqual(len(field.area),n)
        with self.assertRaisesRegex(ValueError,'4096'):
            self.field([[0.,n+1]],1.)

    def test_invalid_widths_fail_before_allocation(self):
        for width in (-1.,float('nan'),float('inf'),1.e-300):
            with self.subTest(width=width), self.assertRaises(ValueError):
                morph.distribution_edges(0.,2.,width)


class MorphologyReclassification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from test_free_basin_chain import FreeBasinChain
        FreeBasinChain.setUpClass()
        cls.fixture = FreeBasinChain

    def test_reclassification_matches_full_run_on_weighted_basin(self):
        fixture = self.fixture()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        source = fixture.source
        inset = ogr.CreateGeometryFromWkb(bytes(source.analysis.geometry_wkb)).Buffer(-10.)
        analysis = analyze_basin(source.directions_path, source.dem_path, *fixture.click,
                                 surface_wkb=inset.ExportToWkb())
        args = analysis,source.dem_path,source.directions_path
        widths = {'Altitud':5.,'Pendiente D8':.25,'TRI de Riley':.1}
        result = morph.calculate(*args,widths=widths)
        self.assertEqual({field.name:field.width for field in result.distributions},widths)
        sections = [section[1] for section in result.sections]
        self.assertEqual(result.section_statistics.maximum, max(sections))
        self.assertAlmostEqual(result.section_statistics.median, np.median(sections))
        with patch.object(morph,'_network',side_effect=AssertionError), \
                patch.object(morph,'_dimensions',side_effect=AssertionError), \
                patch('caumax_consulta.morphology_relief.sample',side_effect=AssertionError):
            for field in result.distributions:
                updated = morph.reclassify(*args,field.name,field.width)
                self.assertAlmostEqual(updated.valid_m2,580.**2)
                np.testing.assert_array_equal(updated.area,field.area)
                np.testing.assert_array_equal(updated.edges,field.edges)
                np.testing.assert_array_equal(updated.image,field.image)
                self.assertEqual(updated.statistics, field.statistics)
                self.assertEqual(field.statistics.mean, field.mean)
                self.assertLessEqual(field.statistics.minimum, field.statistics.p25)
                self.assertLessEqual(field.statistics.p25, field.statistics.median)
                self.assertLessEqual(field.statistics.median, field.statistics.p90)
                self.assertLessEqual(field.statistics.p90, field.statistics.maximum)
                with patch.object(morph, '_statistics', side_effect=AssertionError):
                    automatic = morph.reclassify(*args, field.name, 0., previous=field)
                self.assertIs(automatic.statistics, field.statistics)
                self.assertEqual(automatic.deviation, field.deviation)
            auto = morph.reclassify(*args,'Altitud',0.)
            self.assertEqual(len(auto.area),12)
            with self.assertRaises(InterruptedError):
                morph.reclassify(*args,'Altitud',2.,cancelled=lambda:True)
