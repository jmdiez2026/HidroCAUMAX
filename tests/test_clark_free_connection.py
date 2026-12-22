"""Reopening an event must keep Clark bound to the active free delineation."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from qgis.core import QgsRectangle
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAction, QFileDialog, QMainWindow, QMessageBox

from caumax_consulta import free_basin_products
from caumax_consulta.basin_hydrology import basin_raster_mean
from caumax_consulta.clark_context import capture
from caumax_consulta.clark_dialog import ClarkDialog
from caumax_consulta.native_plugin import NativeCaumaxPlugin
from caumax_consulta.portable_project import unpack_project
from caumax_consulta.project_native_restore import open_native_session
import test_free_basin_chain as free


class ClarkFreeConnection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        free.FreeBasinChain.setUpClass()

    def setUp(self):
        case = self.case = free.FreeBasinChain()
        case.setUp()
        self.addCleanup(case.doCleanups)
        main = self.main = QMainWindow()
        canvas = QgsMapCanvas(main)
        canvas.setDestinationCrs(case.crs)
        canvas.setExtent(QgsRectangle(399000, 4648000, 401000, 4651000))
        bar = QgsMessageBar(main)
        iface = SimpleNamespace(mapCanvas=lambda:canvas, mainWindow=lambda:main, messageBar=lambda:bar,
                                activeLayer=lambda:None, setActiveLayer=Mock(), layerTreeView=Mock())
        plugin = self.plugin = NativeCaumaxPlugin(iface)
        plugin._enabled = True
        plugin.free_basin_action = plugin.clark_action = plugin.satellite_action = QAction(main)
        self.held = set(case.project.mapLayers())
        # A local threshold raster is supplied below. Avoid unrelated online downloads.
        self.enterContext(patch('caumax_consulta.igme_hydrogeology_controller.IgmeHydrogeologyController._calculate'))
        self.enterContext(patch('caumax_consulta.clc2000_controller.Clc2000Controller._calculate'))
        self.enterContext(patch('caumax_consulta.native_layers_view.terrain_background'))
        self.enterContext(patch('caumax_consulta.boundary_layers.storage_directory', return_value=case.directory))
        self.enterContext(patch('caumax_consulta.storage_layout.results_directory', return_value=case.directory))
        self.enterContext(patch.object(ClarkDialog, '_submit_job', lambda dialog, job:job.finished(job.run())))

    def close_study(self):
        self.plugin._close_dialogs()
        self.case.project.removeMapLayers(list(set(self.case.project.mapLayers())-self.held))
        QTest.qWait(80)

    def tearDown(self):
        self.close_study()
        self.main.close()

    def save(self, clark, name):
        path = self.case.directory / (name+'.hidrocuenca')
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            clark.save_project_button.click()
        self.assertTrue(path.is_file(), clark.status.text())
        return path

    def test_free_basin_with_manual_event_remains_live_after_reopening_and_resaving(self):
        case, plugin = self.case, self.plugin
        basin = plugin._free_basin_ready(free_basin_products.build_layers(case.source, case.directory))
        case._wait(basin)
        water = basin.basin_hydrology_widget
        water.set_po_source('adr100')
        water.set_result('p0', basin_raster_mean(basin.analysis, case.source.dem_path, statistics=True))
        basin._auto_hydrology_timer.stop()
        basin.hydrograph_button.click()
        c = plugin._clark_dialog
        c.clark.setChecked(True)
        c.modclark.setChecked(True)
        c.tc.setValue(.5)
        c.dt.setValue(1.)
        c.storm_mode.setCurrentIndex(c.storm_mode.findData('manual'))
        c.count.setEditText('3')
        c._choose_interval(c.count, activated=True)
        values = ['30', '125', '65']
        for i, value in enumerate(values, 1):
            c.rain_table.item(i, 1).setText(value)
        c.run.click()
        self.assertIsNotNone(c._result, c.status.text())
        q = c._result['methods']['modclark_ki']['q'].copy()
        original = self.save(c, 'original')
        self.close_study()
        for path in (case.source.dem_path, case.source.directions_path):
            Path(path).rename(path+'.old')
        project = unpack_project(original)
        d = open_native_session(plugin, project.saved, project=project)
        case._wait(d)
        plugin._toolbar_tool('clark')
        c = plugin._clark_dialog
        self.assertIsNotNone(c._result, c.status.text())
        self.assertEqual(c._dialogs, [d])
        self.assertIs(c._context.analysis, d.analysis)
        self.assertEqual(c._context, capture(d))
        self.assertEqual(c.rain_table.manual_values(), values)
        np.testing.assert_array_equal(c._result['methods']['modclark_ki']['q'], q)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as ask:
            d.hydrograph_button.click()
            ask.assert_not_called()
        d.set_free_flow(dict(period=25., flow=8.14))
        copied = self.save(c, 'con_caudal')
        self.close_study()
        # A standalone project can be open before the user picks a live basin.
        plugin._show_clark()
        c = plugin._clark_dialog
        c.load_saved_project(original)
        self.assertIsNotNone(c._result, c.status.text())
        project = unpack_project(copied)
        d = open_native_session(plugin, project.saved, project=project)
        case._wait(d)
        self.assertEqual(d._free_flow['result']['flow'], 8.14)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            plugin._show_clark(preferred=d)
        self.assertIs(c._dialogs[c.basin.currentIndex()], d)
        self.assertIs(c._context.analysis, d.analysis)
        self.assertEqual(c.rain_table.manual_values(), values)
        self.assertIsNotNone(c._result, c.status.text())
        np.testing.assert_array_equal(c._result['methods']['modclark_ki']['q'], q)
        # The study remains editable while the background reader is running.
        with patch.object(c, '_submit_job'):
            c.refresh_context(preferred=d)
        task = c._task
        ok = task.run()
        d._clark_project_path = str(original)
        task.finished(ok)
        self.assertIsNone(c._result)
        self.assertIn('cambiaron', c.status.text())
