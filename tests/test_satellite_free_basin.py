"""A free outlet keeps its identity between Satélite and the live basin."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from qgis.PyQt.QtWidgets import QDialog, QMessageBox

from caumax_consulta import portable_project, satellite_dialog, satellite_session
from caumax_consulta.boundary_layers import boundary_key
from caumax_consulta.burn_po_panel import BurnPoPanel
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.native_plugin import NativeCaumaxPlugin
import test_free_basin_chain as chain
import test_satellite_dialog as satellite


class SatelliteFreeBasinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        satellite.DialogTests.setUpClass()

    def setUp(self):
        self.ui = satellite.DialogTests()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.addCleanup(self.ui.tearDown)
        self.d = self.ui.d

    def test_project_reconnects_only_to_active_outlet_and_grid(self):
        f = chain.FreeBasinChain()
        f.setUp()
        self.addCleanup(f.doCleanups)
        grid = f.grid(2)
        query = NativeQuery(None, None, *f.click, f.crs, grid.directions_path,
                            grid.dem_path, 'Cuenca libre', source_kind='free_basin')
        path = f.directory / 'Cierre.hidrocuenca'
        state = dict(original_checked=True, smooth_checked=False, degree=3)
        plugin = NativeCaumaxPlugin(self.ui.iface)
        self.d._area_source = plugin._satellite_basin
        with patch.object(portable_project.settings_api, 'capture_settings', return_value={}), \
                patch.object(portable_project, 'results_directory', return_value=f.directory):
            portable_project.save_basin(SimpleNamespace(), path, grid.analysis, query, state)
            self.d._open_basin_project(path, False)
        self.assertIsNotNone(self.d._basin_project, self.d.status.text())
        key = boundary_key(grid.analysis, query)
        self.assertEqual(self.d._area.boundary, key)
        self.assertIn('2304 m²', self.d.area_info.text())
        provider = self.d._burn_basin_provider(key)
        panel = BurnPoPanel(self.d, provider)
        self.addCleanup(panel.dispose)
        self.assertIs(panel.context()[0], self.d._basin_project)
        # A different click in the same MDT cell has the same polygon.
        live = QDialog(self.d)
        live.analysis, live.query = grid.analysis, query
        live._disposed = live._resolution_pending = live._surface_pending = live._saving_project = False
        live._surface_valid = True
        live._internal_po_controller = SimpleNamespace(
            clc=SimpleNamespace(result=SimpleNamespace(features=[1])), _overrides={})
        live.basin_hydrology_widget = SimpleNamespace(po_soil_choice=lambda: self.d._basin_project.choice)
        live._boundary_layers = SimpleNamespace(key=boundary_key(grid.analysis, replace(query, x=query.x+.1)))
        plugin._dialogs['free_basin'] = live
        self.assertIsNone(plugin._satellite_basin(key, self.d._area))
        self.assertIs(panel.context()[0], self.d._basin_project)
        live._boundary_layers.key = key
        self.assertIs(panel.context()[0], live)
        # A QGIS layer and its portable copy have distinct layer IDs. Reusing
        # the very same outlet should never prompt to discard its imagery.
        layer = satellite_session.frozen_layer(self.d._area)
        f.project.addMapLayer(layer)
        live._delineation_cleared = False
        live._sync_boundary_layers = Mock()
        live.smooth_check = SimpleNamespace(isChecked=lambda: False)
        live._boundary_layers.layers = {'original': layer}
        plugin._satellite = self.d
        self.d._query_result = dict(boundary=key)
        with patch.object(plugin, '_show_satellite') as show, patch.object(QMessageBox, 'question') as ask:
            plugin._open_free_tool(live, 'satellite')
            ask.assert_not_called()
            show.assert_called_once_with()
        live._base_geometry_wkb = grid.analysis.geometry_wkb
        live.analysis = f.source.analysis
        self.assertIsNone(plugin._satellite_basin(key, self.d._area))
        self.assertIs(panel.context()[0], self.d._basin_project)
        with patch.object(plugin, '_show_satellite') as show, \
                patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as ask:
            plugin._open_free_tool(live, 'satellite')
            ask.assert_called_once()
            show.assert_not_called()
        self.d._query_result = None
        live._boundary_layers.key = boundary_key(live.analysis, query)
        self.assertIs(panel.context()[0], self.d._basin_project)

    def test_replacing_layer_preserves_pair_before_review(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(0)
        d._search_timer.stop()
        d._show_dates([[{'date': '2023-05-02'}, {'date': '2023-05-06'}]])
        shape = (d._grid['height'], d._grid['width'])
        images = [np.full(shape, value, np.float32) for value in (.2, .6)]
        with patch.object(satellite_dialog.satellite_sentinel, 'fetch', side_effect=images):
            d.save.click()
            task = self.ui.complete()
        self.assertFalse(task.error, task.error)
        pair, area = d._query_result, d._area
        self.assertIsNone(d._burn_review)
        self.ui.project.removeMapLayer(self.ui.layer.id())
        self.assertIs(d._query_result, pair)
        self.assertEqual(d._read_area(), area)
        self.assertTrue(d.save_satellite.isEnabled())
        path = Path(self.ui.temp.name) / 'Consulta.hidrosatelite'
        with patch.object(satellite_dialog.QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            d.save_satellite.click()
            task = self.ui.complete()
        self.assertFalse(task.error, task.error)
        self.assertTrue(path.is_file())
