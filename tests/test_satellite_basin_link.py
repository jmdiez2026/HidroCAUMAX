"""Reassociate a saved satellite scene and keep P₀ visible while the basin loads."""
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
from osgeo import ogr, osr
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QDialog

from caumax_consulta import burn_po_panel
from caumax_consulta.native_plugin import NativeCaumaxPlugin
from caumax_consulta.satellite_basin_link import matches_area
from caumax_consulta.satellite_burn_review import BurnReview


class SatelliteBasinLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        outline = ogr.CreateGeometryFromWkt('POLYGON ((360000 4600000,360000 4599960,'
                                            '360040 4599960,360040 4600000,360000 4600000))')
        self.area = SimpleNamespace(wkt=ref.ExportToWkt(), basin_polygon=bytes(outline.ExportToWkb()))
        self.analysis = SimpleNamespace(crs_wkt=self.area.wkt, area_m2=1600., cell_width=20., cell_height=20.,
                                        geometry_wkb=self.area.basin_polygon)

    def test_only_unique_matching_outline_can_recover_renamed_layer(self):
        a = SimpleNamespace(_disposed=False, analysis=self.analysis, _boundary_layers=SimpleNamespace(key='new'))
        plugin = SimpleNamespace(_dialogs={1: a}, _saved_dialogs=[])
        lookup = NativeCaumaxPlugin._satellite_basin
        self.assertIs(lookup(plugin, 'old', self.area), a)
        b = SimpleNamespace(_disposed=False, analysis=self.analysis, _boundary_layers=SimpleNamespace(key='other'))
        plugin._saved_dialogs.append(b)
        self.assertIsNone(lookup(plugin, 'old', self.area))
        self.assertIs(lookup(plugin, 'new', self.area), a)
        a._delineation_cleared = True
        self.assertIs(lookup(plugin, 'old', self.area), b)

    def test_same_size_elsewhere_does_not_match_even_if_layer_id_is_reused(self):
        self.analysis.geometry_wkb = bytes(ogr.CreateGeometryFromWkt(
            'POLYGON ((360100 4600000,360100 4599960,360140 4599960,360140 4600000,360100 4600000))'
        ).ExportToWkb())
        d = SimpleNamespace(_disposed=False, analysis=self.analysis, _boundary_layers=SimpleNamespace(key='old'))
        plugin = SimpleNamespace(_dialogs={1: d}, _saved_dialogs=[])
        self.assertIsNone(NativeCaumaxPlugin._satellite_basin(plugin, 'old', self.area))
        self.assertTrue(matches_area(self.area, self.analysis, self.area.basin_polygon))

    def test_keep_snapshot_during_reconnection_until_fresh_result_arrives(self):
        host = QDialog()
        self.addCleanup(host.deleteLater)
        host.review = BurnReview(np.array([[4, 3], [3, 4]], dtype=np.int8))
        host.grid = dict(width=2, height=2, gt=(360000, 20, 0, 4600000, 0, -20), wkt=self.area.wkt)
        host.dates = ['2026-07-23', '2026-09-08']
        choice = {'checked': ['hysogs'], 'active': 'hysogs'}
        saved = dict(choice=choice, analysis=vars(self.analysis),
                     scenario=dict(burned_km2=.0016, burned_pct=100., observed_pct=100.),
                     baseline={'hysogs': dict(mean_mm=47.75)}, adjusted={'hysogs': dict(mean_mm=8.25)})
        basin = None
        panel = burn_po_panel.BurnPoPanel(host, lambda: basin)
        self.addCleanup(panel.dispose)
        panel.restore_snapshot({'po': saved}, self.area)
        panel.calculate()
        self.assertTrue(panel.timer.isActive())
        self.assertIn('47,75 mm', panel.status.text())
        self.assertIn('8,25 mm', panel.status.text())

        basin = QDialog()
        self.addCleanup(basin.deleteLater)
        basin._disposed = basin._resolution_pending = basin._surface_pending = basin._saving_project = False
        basin._surface_valid = True
        basin.analysis = self.analysis
        basin.query = SimpleNamespace(dem_path=Path(__file__))
        basin.basin_hydrology_widget = SimpleNamespace(po_soil_choice=lambda: choice)
        basin._internal_po_controller = SimpleNamespace(
            clc=SimpleNamespace(result=None), _overrides={}, project=object(), apply_burn=Mock())
        panel.calculate()
        self.assertTrue(panel.timer.isActive())
        self.assertIs(panel.result, saved)
        self.assertFalse(panel.apply_button.isEnabled())

        # Deliver the worker result explicitly so the test needs no sleep or network.
        basin._internal_po_controller.clc.result = SimpleNamespace(features=[1])
        with patch.object(burn_po_panel, 'inputs', return_value={}), \
                patch.object(burn_po_panel, 'QgsApplication') as application, \
                patch.object(burn_po_panel, 'QgsTask') as task:
            panel.calculate()
            application.taskManager().addTask.assert_called_once()
            self.assertIs(panel.result, saved)
            finish = task.fromFunction.call_args.kwargs['on_finished']
            finish(None, dict(saved, baseline={'hysogs': dict(mean_mm=31.)},
                              adjusted={'hysogs': dict(mean_mm=6.)}))
        self.assertIsNone(panel.archived)
        self.assertIn('31,00 mm', panel.status.text())
        self.assertIn('6,00 mm', panel.status.text())
        self.assertFalse(panel.apply_button.isEnabled())
        basin._internal_po_controller.apply_burn.assert_not_called()

