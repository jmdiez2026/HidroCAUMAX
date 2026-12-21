"""Use the active .hidrocuenca outline without restoring project state."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from osgeo import ogr, osr
from qgis.core import QgsApplication, QgsProject

from caumax_consulta import po_soil, portable_project
from caumax_consulta.clc2000 import CLCFeature, clipped_edition
from caumax_consulta.igme_hydrogeology import (HydrogeologyFeature, HydrogeologyResult,
                                               HydrogeologyRow, IGME_SOURCE_ID)
from caumax_consulta.satellite_basin_link import read_basin_project, read_portable_basin
import test_crop_edit_dialog as fixture


class SatelliteBasinProjectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root / 'Divisoria.hidrocuenca'
        self.enterContext(patch.object(portable_project, 'results_directory', return_value=self.root))

    def check_saved_project(self, snczi):
        case = fixture.CropEditDialogTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        if snczi:
            case.open_snczi_clip_dialog()
        dialog = case.dialog
        outline = bytes(dialog.analysis.geometry_wkb)
        dialog._clc2000_controller.result = clipped_edition(
            (CLCFeature('312', 'Bosque', outline),), outline, dialog.analysis.crs_wkt)
        area = dialog.analysis.area_m2 / 1e6
        dialog._igme_hydrogeology_controller.result = HydrogeologyResult(
            (HydrogeologyRow('C-A', 'Calizas', '', area, 100., 'C'),), '',
            (HydrogeologyFeature('C-A', 'Calizas', '', outline, 'C'),), (),
            dialog.analysis.crs_wkt, area, 0., 0., IGME_SOURCE_ID)
        with patch.object(portable_project.settings_api, 'capture_settings', return_value={}):
            portable_project.save_basin(dialog, self.path, dialog.analysis,
                                        dialog.query, dialog.get_smoothing_state())
        original = self.path.read_bytes()
        before = set(QgsProject.instance().mapLayers())
        with patch.object(portable_project.PortableProject, 'restore_view') as view, \
                patch.object(portable_project.PortableProject, 'apply_settings') as settings:
            data = read_basin_project(self.path)
        view.assert_not_called()
        settings.assert_not_called()
        self.assertEqual(before, set(QgsProject.instance().mapLayers()))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(data.analysis.geometry_wkb, outline)
        self.assertEqual(data.analysis.cell_width, dialog.analysis.cell_width)
        self.assertEqual(data.clc.features[0].code, '312')
        self.assertEqual(data.sources['igme'].features[0].code, 'C-A')
        self.assertEqual(data.choice, dialog.basin_hydrology_widget.po_soil_choice())
        self.assertEqual(data.po_error, '')
        self.assertTrue(data.dem.is_file())
        self.assertTrue(data.dem.is_relative_to(self.root))
        self.assertTrue(data.sources['hysogs'].is_file())

    def test_ic52_project(self):
        self.check_saved_project(False)

    def test_snczi_project(self):
        self.check_saved_project(True)

    def stub_basin(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        outline = ogr.CreateGeometryFromWkt('POLYGON ((0 0, 0 25, 25 25, 25 0, 0 0))')
        analysis = SimpleNamespace(geometry_wkb=bytes(outline.ExportToWkb()),
                                   crs_wkt=ref.ExportToWkt(), cell_width=25., cell_height=25.)
        project = SimpleNamespace(saved=SimpleNamespace(analysis=analysis, smoothing_state={},
                                  query=SimpleNamespace(dem_path=__file__)), panels={})
        self.enterContext(patch.object(portable_project, 'unpack_project', return_value=project))
        return project, SimpleNamespace(wkt=analysis.crs_wkt, basin_polygon=analysis.geometry_wkb)

    def test_missing_clc_allows_new_query_but_not_linking(self):
        project, area = self.stub_basin()
        context = read_basin_project(self.path)
        self.assertIs(context.analysis, project.saved.analysis)
        self.assertIsNone(context.clc)
        self.assertEqual(context.po_error, '')
        self.assertEqual(context.choice, dict(active='igme', checked=['hysogs', 'igme']))
        with self.assertRaisesRegex(ValueError, 'CLC2000'):
            read_portable_basin(self.path, area)
        area.basin_polygon = bytes(ogr.CreateGeometryFromWkt(
            'POLYGON ((0 0, 0 30, 30 30, 30 0, 0 0))').ExportToWkb())
        with self.assertRaisesRegex(ValueError, 'no coincide'):
            read_portable_basin(self.path, area)

    def test_missing_terrain_and_soil_keep_the_outline(self):
        project, area = self.stub_basin()
        project.saved.query.dem_path = self.root / 'missing.tif'
        project.saved.smoothing_state = {'basin_hydrology': {'po_source': 'internal'}}
        with patch('caumax_consulta.map_services.soil_reference_path', return_value=None):
            context = read_basin_project(self.path)
        self.assertIsNone(context.dem)
        self.assertEqual(context.choice, po_soil.DEFAULT)
        self.assertIn('MDT', context.po_error)
        self.assertIn('HYSOGs', context.po_error)
        self.assertEqual(context.analysis.geometry_wkb, area.basin_polygon)

    def test_missing_igme_keeps_the_saved_selection_for_the_worker(self):
        project, _ = self.stub_basin()
        choice = {'checked': ['igme'], 'active': 'igme'}
        project.saved.smoothing_state = {'basin_hydrology': {'po_soil': choice}}
        with patch('caumax_consulta.igme_hydrogeology.analyze_hydrogeology') as fetch:
            data = read_basin_project(self.path)
            self.assertEqual(data.choice, choice)
            self.assertEqual(data.po_error, '')
            fetch.assert_not_called()
            po_soil.source_for('igme', data.sources, data.analysis, 0, lambda: False)
            fetch.assert_called_once()

    def test_project_without_basin_is_rejected(self):
        project, _ = self.stub_basin()
        project.saved = {}
        with self.assertRaisesRegex(ValueError, 'divisoria'):
            read_basin_project(self.path)
