"""The four-tab free basin hands its active grid to both tools, also after reopening."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.core import QgsRectangle
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAction, QMainWindow

from caumax_consulta import clark_context, free_basin, free_basin_products, native_layers_view, portable_project
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.native_plugin import NativeCaumaxPlugin
from caumax_consulta.project_native_restore import open_native_session
from caumax_consulta.satellite_basin_link import matches_area, read_basin_project
from caumax_consulta.satellite_dialog import SatelliteDialog
import test_free_basin_chain as chain


class MultiGridLinks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        chain.FreeBasinChain.setUpClass()

    def setUp(self):
        self.basin = f = chain.FreeBasinChain()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.existing = set(f.project.mapLayers())
        self.window = QMainWindow()
        canvas = QgsMapCanvas(self.window)
        canvas.setDestinationCrs(f.crs)
        canvas.setExtent(QgsRectangle(399000, 4648000, 401000, 4651000))
        bar = QgsMessageBar(self.window)
        iface = SimpleNamespace(mapCanvas=lambda: canvas, mainWindow=lambda: self.window,
                                messageBar=lambda: bar, activeLayer=lambda: None,
                                setActiveLayer=Mock(), layerTreeView=Mock())
        self.plugin = p = NativeCaumaxPlugin(iface)
        p._enabled = True
        p.free_basin_action = p.clark_action = p.satellite_action = QAction(self.window)
        self.enterContext(patch.object(native_layers_view, 'terrain_background'))
        self.enterContext(patch('caumax_consulta.igme_hydrogeology_controller.IgmeHydrogeologyController._calculate'))
        self.enterContext(patch('caumax_consulta.clc2000_controller.Clc2000Controller._calculate'))
        self.enterContext(patch.object(SatelliteDialog, '_reset_dates'))
        self.enterContext(patch('caumax_consulta.boundary_layers.storage_directory', return_value=f.directory))
        self.enterContext(patch.object(portable_project, 'results_directory', return_value=f.directory))

    def close_study(self):
        self.plugin._release_satellite()
        self.plugin._release_clark()
        self.plugin._close_dialogs()
        project = self.basin.project
        project.removeMapLayers(list(set(project.mapLayers()) - self.existing))
        QTest.qWait(80)

    def tearDown(self):
        self.close_study()
        self.window.close()

    def check_links(self, d, step, tab, *, toolbar=False):
        f = self.basin
        f._wait(d)
        self.assertEqual(d._active_resolution_key, str(step), d.status.text())
        self.assertEqual((d.query.x, d.query.y), f.click)
        self.assertEqual(d.analysis_tabs.count(), 4)
        with patch.object(d._po_auto_preview, 'enter'), patch.object(d._agroclimate_controller, 'enter'):
            d.analysis_tabs.setCurrentIndex(tab)
            self.assertTrue(d.hydrograph_button.isVisible() and d.satellite_button.isVisible())
            f._check_consumers(self.plugin, d, toolbar=toolbar)
        sat, hydro = self.plugin._satellite, self.plugin._clark_dialog._context
        self.assertTrue(matches_area(sat._area, hydro.analysis))
        self.assertEqual(sat._area.boundary, d._boundary_layers.key)
        self.assertIs(sat._burn_basin_provider(sat._area.boundary)(), d)
        self.assertEqual(hydro.analysis.cell_width, step)
        self.assertEqual(hydro.area, 24 * 24 * step**2)
        self.assertEqual(hydro.dem_path, d.query.dem_path)
        for path in (hydro.directions, hydro.dem_path):
            self.assertTrue(Path(path).is_file())
        self.assertEqual(hydro.fingerprint, basin_fingerprint(d.analysis))
        self.assertEqual(d.analysis_tabs.currentIndex(), tab)
        return sat._area.boundary, hydro.fingerprint

    def test_change_grid_then_reopen_each_active_resolution_offline(self):
        f = self.basin
        grids = [f.source, f.grid(5), f.grid(2)]
        d = self.plugin._free_basin_ready(free_basin_products.build_layers(grids[0], f.directory))
        links, saved = {}, {}
        with patch.object(free_basin, 'build_free_basin', side_effect=grids[1:]) as build:
            for step, tab in ((25, 0), (5, 1), (2, 2)):
                if step != 25:
                    d.resolution_checkboxes[str(step)].click()
                links[step] = self.check_links(d, step, tab, toolbar=step == 5)
                if step != 25:
                    self.assertEqual(build.call_args.args[:2], f.click)
                # Each portable project embeds only the grid active at save time.
                saved[step] = d.save_project(f.directory / f'Cierre-{step}m.hidrocuenca')
        self.assertEqual(len(set(links.values())), 3)
        self.close_study()
        for grid in grids:
            for path in (grid.dem_path, grid.directions_path):
                Path(path).rename(str(path) + '.original')
        with patch.object(free_basin, 'build_free_basin', side_effect=AssertionError('unexpected download')) as build:
            for step, tab in ((2, 2), (5, 1), (25, 0)):
                with self.subTest(step=step):
                    satellite = read_basin_project(saved[step])
                    project = portable_project.unpack_project(saved[step])
                    hydro = clark_context.capture_saved(project.saved)
                    self.assertEqual((satellite.free_key, hydro.fingerprint), links[step])
                    self.assertEqual(hydro.analysis.geometry_wkb, satellite.analysis.geometry_wkb)
                    self.assertEqual(satellite.analysis.cell_width, step)
                    d = open_native_session(self.plugin, project.saved, project=project)
                    f._wait(d)
                    self.assertEqual(d.analysis_tabs.currentIndex(), tab)
                    self.assertEqual(self.check_links(d, step, 3, toolbar=step != 5), links[step])
                    self.close_study()
            build.assert_not_called()
