"""Save the approved fire scenario together with the actual P₀ grid and its basin."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.core import QgsApplication

import test_session_store as fixtures
from caumax_consulta import burn_po, internal_po, portable_project, session_store
from caumax_consulta.clc2000 import CLCFeature, clipped_edition


class BurnProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        f = self.fixture = fixtures.SessionStoreTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        # The fixture has eight 500 m cells surrounding a hole. Burn four.
        classes = np.zeros((5, 5), np.int8)
        classes[1, 1:4] = 4
        classes[2, 1] = 3
        grid = dict(width=5, height=5, gt=(340000, 500, 0, 4648000, 0, -500), wkt=f.crs.toWkt())
        scenario = burn_po.make_scenario(classes, grid, f.analysis, ['2026-07-23', '2026-09-08'])
        scenario.update(approved=True, review_folder=str(f.folder / 'revision_incendios'))
        self.scenario = scenario
        self.assertAlmostEqual(scenario['burned_pct'], 50.)
        soil = f.folder / 'groups.tif'
        f.raster(soil, np.full((5, 5), 3), gdal.GDT_Byte, 255)
        conifers = CLCFeature('312', 'Coníferas', f.analysis.geometry_wkb, '31200')
        crop = clipped_edition((conifers,), f.analysis.geometry_wkb, f.analysis.crs_wkt)
        burned = burn_po.overlay_crop(crop, scenario, f.analysis)
        self.raster = f.folder / 'supervisado.tif'
        result = internal_po.compute_internal_po(f.analysis, f.dem_path, soil, burned, self.raster)
        self.assertAlmostEqual(result['stats']['mean_mm'], 18.5)
        hydro = f.basin_hydrology_fixture()
        hydro.update(po_source='internal', p0_result=None, rainfall_results={},
                     po_internal_result=result['stats'], po_internal_info=dict(
                         burn_scenario=scenario, codes=['31200', '33400'], rows=result['rows'],
                         soil_method='hysogs', buffer_metres=500, notes=result['notes']))
        self.state = dict(f.state, basin_hydrology=hydro)

    def check_reopened(self, saved):
        hydro = saved.smoothing_state['basin_hydrology']
        self.assertEqual(hydro['po_source'], 'internal')
        self.assertAlmostEqual(hydro['po_internal_result']['mean_mm'], 18.5)
        info = hydro['po_internal_info']
        self.assertEqual({row['code'] for row in info['rows']}, {'31200', '33400'})
        fire = info['burn_scenario']
        self.assertIs(fire['approved'], True)
        self.assertEqual(fire['dates'], self.scenario['dates'])
        self.assertEqual(fire['geometry_wkb'], self.scenario['geometry_wkb'])
        self.assertAlmostEqual(fire['burned_km2'], 1.)
        self.assertFalse(burn_po.scenario_geometry(fire, saved.analysis).IsEmpty())

    def test_json_preserves_supervision_without_reopening_source_files(self):
        f = self.fixture
        session_store.save_session(f.path, f.analysis, f.query, self.state)
        self.raster.unlink()
        self.check_reopened(session_store.load_session(f.path))

    def test_portable_project_recovers_supervision_and_embedded_raster(self):
        f = self.fixture
        path = f.folder / 'incendio.hidrocuenca'
        with patch.object(portable_project.settings_api, 'capture_settings', return_value={}), \
                patch.object(portable_project, 'results_directory', return_value=f.folder):
            portable_project.save_basin(SimpleNamespace(), path, f.analysis, f.query, self.state)
            self.raster.unlink()
            bundle = portable_project.unpack_project(path)
        self.check_reopened(bundle.saved)
        hydro = bundle.saved.smoothing_state['basin_hydrology']
        source = Path(hydro['po_internal_result']['source_path'])
        self.assertIn(bundle.folder, source.parents)
        ds = gdal.Open(str(source))
        values = ds.ReadAsArray()
        self.assertEqual(np.count_nonzero(values == 6.), 4)
        self.assertEqual(np.count_nonzero(values == 31.), 4)
        ds = None
