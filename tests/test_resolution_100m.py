"""Derived terrain from discovery to selection, project storage and reopening."""
from dataclasses import replace
from unittest.mock import patch
import unittest

import numpy as np
from osgeo import gdal
from caumax_consulta import resolution_controller as rc
from caumax_consulta.session_store import _resolution_header
import test_resolution_controller as fixture


class DerivedResolutionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.ResolutionControllerTests.setUpClass()

    def setUp(self):
        self.case = fixture.ResolutionControllerTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)

    def test_select_cache_and_reopen_100m(self):
        case = self.case
        c = case.controller()
        case.discover(c)
        option = c.options[1]
        self.assertEqual(option['key'], '100')
        self.assertIn('MDT25', option['label'])
        self.assertIn('4×4', option['status'])
        self.assertTrue(c.select('100'))
        case.wait(lambda: not c.busy)
        self.assertEqual(case.errors, [])
        self.assertEqual(c.active_key, '100')
        self.assertEqual(case.snap_options[-1]['refinement_reference']['cell_width'], 500)
        active = c.variants['100']
        self.assertEqual(active['analysis'].cell_width, 100)
        self.assertEqual(active['metadata']['native_resolution'], 25)
        self.assertEqual(active['metadata']['output_resolution'], 100)
        self.assertIn('4×4', active['analysis'].notes[0])
        self.assertEqual(active['analysis'].diagnostics['dem_hydrology']['output_resolution'], (100, 100))
        self.assertTrue(c.select('500'))
        self.assertTrue(c.select('100'))
        self.assertEqual(len(case.downloads), 1)
        completed = []
        c.ensure_all(completed.append)
        case.wait(lambda: bool(completed))
        state = dict(active_key='100', options=c.options, variants=completed[0])
        self.assertEqual(_resolution_header(state)[0], '100')
        restored = case.controller()
        with patch.object(rc, '_download_dem', side_effect=AssertionError('unexpected download')):
            self.assertTrue(restored.restore(state))
            self.assertEqual(restored.active_key, '100')
            self.assertEqual(restored.variants['100']['analysis'].cell_width, 100)
            self.assertEqual([o['key'] for o in restored.options].count('100'), 1)

    def test_old_project_reuses_25m_dem_without_network(self):
        case = self.case
        c = case.controller()
        path = case.folder / 'existing25.tif'
        # Original reference with the controller's 2 km margin on all sides.
        ds = gdal.GetDriverByName('GTiff').Create(str(path), 180, 180, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((-2000., 25., 0., 2500., 0., -25.))
        ds.SetProjection(case.query.crs.toWkt())
        values = np.indices((180, 180))[0].astype(np.float32)
        ds.GetRasterBand(1).WriteArray(values)
        ds = None
        saved = dict(active_key='500', options=[c.options[0], dict(
            key='25', resolution=25., provider='IGN', label='MDT25', available=True)],
            variants={'500': c.variants['500'], '25': dict(
                analysis=fixture.sample(25), query=replace(case.query, dem_path=str(path)), smoothing_state=None)})
        with patch('caumax_consulta.dem_provider._open_url', side_effect=AssertionError('unexpected network')), \
                patch.object(rc, '_download_dem', side_effect=case.production_download):
            self.assertTrue(c.restore(saved))
            self.assertEqual(c.active_key, '500')
            self.assertEqual([o['key'] for o in c.options], ['500', '100', '25'])
            self.assertTrue(c.select('100'))
            case.wait(lambda: not c.busy)
            self.assertEqual(case.errors, [])
            self.assertEqual(c.active_key, '100')
        ds = gdal.Open(str(c.variants['100']['query'].dem_path))
        self.assertEqual(ds.GetGeoTransform(), (-2000., 100., 0., 2500., 0., -100.))
        self.assertEqual(ds.ReadAsArray()[0, 0], 1.5)
        ds = None

    def test_missing_source_and_native_100m_are_distinct(self):
        case = self.case
        case.catalog[0] = fixture.option(25, available=False)
        c = case.controller()
        case.discover(c)
        self.assertFalse(c.options[1]['available'])
        self.assertFalse(c.select('100'))
        self.assertEqual(case.downloads, [])
        self.assertEqual(c.active_key, '500')
        case.errors.clear()
        case.base = fixture.sample(100)
        native = case.controller()
        case.discover(native)
        self.assertEqual(native.active_key, '100')
        self.assertEqual([o['key'] for o in native.options].count('100'), 1)
        self.assertNotIn('Derivado', native.options[0]['label'])
