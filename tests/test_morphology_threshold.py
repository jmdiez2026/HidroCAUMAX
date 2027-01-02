"""Threshold areas come from native observations, independently of display classes."""
import gc
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from weakref import ref

import numpy as np

from caumax_consulta import basin_morphology as morph
from caumax_consulta import morphology_threshold as thresholds
from caumax_consulta.morphology_geomorphons import GEOMORPHONS, Geomorphons
from caumax_consulta.morphology_threshold_views import select_view_threshold, view_threshold_unit


class MorphologyThresholdTests(unittest.TestCase):
    def field(self, values, weights=None, *, stride=1, name='Altitud', width=100., **kwargs):
        array = np.asarray(values, dtype=float)
        if weights is not None:
            weights = np.asarray(weights, dtype=float)
        return morph._distribution(name, '%' if name == 'Pendiente D8' else 'm',
            array, np.ones_like(array, bool), weights, 4., stride, width, with_thresholds=True, **kwargs)

    def test_exact_area_and_hypsometry_ignore_bins_and_invalid_cells(self):
        values = [[0.,1.5,2.1,2.1],[np.nan,3.,4.,5.]]
        weights = [[1.,1.,.25,.75],[50.,1.,np.nan,0.]]
        field = self.field(values,weights)
        self.assertEqual(len(field.area),1)
        data = SimpleNamespace(distributions=[field])
        for mode in ('Altitud','Hipsometría'):
            result = morph.threshold_result(data,mode,2.1)
            self.assertEqual(result.mask.dtype,np.bool_)
            np.testing.assert_array_equal(result.mask,[[0,0,1,1],[0,1,0,0]])
            self.assertEqual((result.area_m2,result.area_ha,result.valid_m2,result.percent),
                             (2.,.0002,4.,50.))
            self.assertEqual(morph.threshold_result(data,mode,2.1,'>').area_m2,1.)
            self.assertEqual(morph.threshold_result(data,mode,2.1,'≤').area_m2,3.)

    def test_subsampled_maps_preserve_all_cells_and_ties_in_both_indexes(self):
        values = [[20.,0.,np.nan],[30.,10.,20.]]
        for name,weights,area,total in (
                ('TRI de Riley',[[7,1,50],[1,1,2]],10.,12.),
                ('Pendiente D8',None,12.,20.)):
            field = self.field(values,weights,stride=2,name=name)
            data = SimpleNamespace(distributions=[field])
            result = morph.threshold_result(data,name,20.,'≥')
            self.assertEqual(result.mask.shape,field.image.shape)
            np.testing.assert_array_equal(result.mask,[[1,0]])
            self.assertEqual(result.unit,field.unit)
            self.assertEqual(result.area_m2,area)
            self.assertEqual(result.valid_m2,total)
            self.assertAlmostEqual(result.percent,100*area/total)
            self.assertEqual(morph.threshold_result(data,name,20.,'<').area_m2,total-area)
            # The maximum is in an unsampled cell. Its contribution is still exact.
            maximum = morph.threshold_result(data,name,30.)
            self.assertFalse(maximum.mask.any())
            self.assertEqual(maximum.area_m2,1. if weights else 4.)
            self.assertEqual(morph.threshold_result(data,name,31.).percent,0.)
            self.assertEqual(morph.threshold_result(data,name,-10.).percent,100.)

    def test_geomorphons_filter_by_area_percentage(self):
        coverage = np.array([[1, 1, 2], [2, 2, 2], [2, 2, 2]], dtype=np.uint8)
        field = Geomorphons(np.array([1250., 4375., *([0.] * 8)]), coverage)
        self.assertEqual(view_threshold_unit(GEOMORPHONS, '% válido'), '%')
        result = select_view_threshold(None, field, GEOMORPHONS, '% válido', 50.)
        self.assertEqual(result.indices, (1,))
        np.testing.assert_array_equal(result.mask, coverage == 2)
        self.assertIn('77,78 %', result.summary)

    def test_width_change_reuses_samples_but_changed_surface_invalidates_them(self):
        values = [[-3.,0.,1.],[2.,4.,8.]]
        original = self.field(values,stride=2)
        changed = self.field(values,stride=2,width=2.,previous=original)
        self.assertIs(changed.samples,original.samples)
        values[1][1] = -1.
        updated = self.field(values,stride=2,width=2.,previous=original)
        self.assertIsNot(updated.samples,original.samples)
        data = SimpleNamespace(distributions=[updated])
        self.assertEqual(morph.threshold_result(data,'Altitud',0.).area_m2,16.)

    def test_invalid_queries_and_opt_in_only(self):
        field = self.field([[1.]])
        data = SimpleNamespace(distributions=[field])
        for invalid in (np.nan,np.inf,None,''):
            with self.assertRaises(ValueError):
                morph.threshold_result(data,'Altitud',invalid)
        with self.assertRaises(ValueError):
            morph.threshold_result(data,'Pendiente D8',1.)
        self.assertIsNone(self.field([[np.nan,np.inf]]))
        normal = morph._distribution('Altitud','m',np.ones((2,2)),np.ones((2,2),bool),None,4.,1)
        self.assertIsNone(normal.samples)
        with self.assertRaises(ValueError):
            morph.threshold_result(SimpleNamespace(distributions=[normal]),'Altitud',1.)

    @patch.object(thresholds,'_MEMORY_LIMIT',8)
    def test_disk_backed_index_cancels_and_releases_storage(self):
        with self.assertRaises(InterruptedError):
            calls = iter((False,False,True))
            self.field([[1.,2.,3.]],stride=2,cancelled=lambda:next(calls))
        field = self.field([[1.,2.,3.]],[[.25,1.,2.]],stride=2)
        self.assertIsInstance(field.samples.ordered,np.memmap)
        self.assertIsInstance(field.samples.cumulative,np.memmap)
        reference = ref(field.samples.ordered)
        result = morph.threshold_result(SimpleNamespace(distributions=[field]),'Altitud',2.)
        self.assertEqual(result.area_m2,3.)
        del field
        gc.collect()
        self.assertIsNone(reference())
