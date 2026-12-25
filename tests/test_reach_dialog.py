"""Exercise both toolbar routes in QGIS, using only a synthetic valley."""
from pathlib import Path
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal, ogr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas, QgsMapToolPan
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow

from caumax_consulta import reach_dialog
from caumax_consulta.native_plugin import NativeCaumaxPlugin


class ReachDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        from test_reach_run import PrepareReachTests
        self.valley = fixture = PrepareReachTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.window = QMainWindow()
        self.addCleanup(self.window.close)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.project = QgsProject.instance()
        original = set(self.project.mapLayers())
        def cleanup():
            self.project.removeMapLayers(list(set(self.project.mapLayers())-original))
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.addCleanup(cleanup)
        layer = QgsVectorLayer('LineString?crs=EPSG:25830', 'Eje hacia aguas abajo', 'memory')
        feature = QgsFeature()
        feature.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(*fixture.start), QgsPointXY(*fixture.end)]))
        layer.dataProvider().addFeature(feature)
        layer.updateExtents()
        self.project.addMapLayer(layer)
        self.layer = layer
        iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas,
                                messageBar=lambda: Mock())
        self.plugin = SimpleNamespace(iface=iface, _reach_dialog=None)
        for mock in (patch.object(reach_dialog, 'sources', return_value=[fixture.peak, fixture.hydro]),
                     patch.object(reach_dialog, 'results_directory', return_value=fixture.folder)):
            mock.start()
            self.addCleanup(mock.stop)
        self.dialog = d = reach_dialog.ReachDialog(self.plugin)
        self.plugin._reach_dialog = d
        self.addCleanup(NativeCaumaxPlugin._release_hydraulics, self.plugin)
        d.show()
        d.network.setCurrentIndex(d.network.findData(layer.id()))
        d.dem.addItem('MDT05', [str(fixture.dem)])
        d.dem.setCurrentIndex(1)
        d.width.setValue(60)
        d.spacing.setValue(20)
        d.length.setValue(80)
        self.app.processEvents()

    def run_dialog(self):
        d = self.dialog
        d.run.click()
        deadline = time.monotonic()+15
        while d._task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNone(d._task, d.status.text())
        self.assertTrue(d.run.isEnabled())
        self.assertEqual(len(d._windows), 1, d.status.text())
        return d._windows[0]

    def test_steady_peak_transfer(self):
        d = self.dialog
        self.assertTrue(d.peak.isReadOnly())
        self.assertIn('Permanente', d.mode.text())
        viewer = self.run_dialog()
        self.assertEqual(viewer.discharge.value(), self.valley.peak.peak)
        self.assertTrue(viewer.mixed_regime_button.isChecked())
        self.assertEqual(viewer.multi_direction.currentText(), 'Aguas abajo')
        self.assertEqual(viewer.multi_count.value(), 4)
        self.assertEqual(viewer.multi_spacing.value(), 20.)
        self.assertTrue(Path(viewer.dem_path.text()).exists())
        self.assertEqual(viewer._closure_point.x(), self.valley.x)
        viewer._auto_timer.stop()
        viewer._execute_run(automatic=True)
        self.assertTrue(viewer.last_results, viewer._auto_last_error)
        self.assertEqual(len(viewer.last_results['sections']), 5)

    def test_linked_h13_uses_native_d8_and_a_saved_or_active_basin_without_reframing(self):
        from caumax_consulta import session_store, terrain

        directions = self.valley.folder / 'existing-d8.tif'
        dem = gdal.Open(str(self.valley.dem))
        flow = gdal.GetDriverByName('GTiff').Create(str(directions), 201, 201, 1, gdal.GDT_Byte)
        flow.SetGeoTransform(dem.GetGeoTransform())
        flow.SetProjection(dem.GetProjection())
        grid = np.zeros((201, 201), dtype=np.uint8)
        grid[100, 65:100] = 1  # east towards the existing closure
        grid[92:100, 85] = 4   # a tributary towards the main line
        flow.GetRasterBand(1).WriteArray(grid)
        flow = dem = None
        analysis = terrain.analyze_basin(directions, self.valley.dem, *self.valley.start)
        query = SimpleNamespace(dem_path=str(self.valley.dem), directions_path=str(directions))
        owner = QMainWindow(self.window)
        owner.analysis, owner.query = analysis, query
        owner._flow_animation_available = lambda: True
        self.canvas.setExtent(QgsRectangle(500400, 4600400, 500700, 4600600))
        before = self.canvas.extent()
        for saved in (False, True):
            with self.subTest(saved=saved), patch.object(session_store, 'load_session',
                    return_value=SimpleNamespace(analysis=analysis, query=query)) as load, \
                    patch('caumax_consulta.taudem_engine.prepare_d8', side_effect=AssertionError('D8 must be reused')):
                self.dialog.open_basin(saved_path='test.hidrocuenca') if saved else self.dialog.open_basin(owner)
                deadline = time.monotonic() + 10
                while self.dialog._task is not None and time.monotonic() < deadline:
                    QTest.qWait(20)
                self.assertIsNone(self.dialog._task)
                self.assertEqual(len(self.dialog._windows), 1)
                viewer = self.dialog._windows[0]
                self.assertEqual(Path(viewer.dem_path.text()), self.valley.dem)
                self.assertEqual((viewer._closure_point.x(), viewer._closure_point.y()), self.valley.start)
                self.assertEqual(viewer.discharge.value(), 0)
                self.assertEqual(self.canvas.extent(), before)
                network = ogr.Open(viewer.network_path.text())
                layer = network.GetLayer(0)
                self.assertEqual(layer.GetFeatureCount(), 2)
                feature = layer.GetNextFeature()
                self.assertEqual(feature['principal'], 1)
                self.assertEqual(feature.GetGeometryRef().GetPoints()[-1], self.valley.start)
                feature = layer = network = None
                if saved:
                    load.assert_called_once_with('test.hidrocuenca')
                else:
                    load.assert_not_called()
                viewer.close()
                self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_pick_endpoint_and_replay_transient(self):
        d = self.dialog
        d.scenario.setCurrentIndex(1)
        self.assertIn('Transitorio', d.mode.text())
        d.extent.setCurrentIndex(1)
        d.pick_end.click()
        self.assertIsNot(self.canvas.mapTool(), self.pan)
        d._tool.canvasClicked.emit(QgsPointXY(*self.valley.end), Qt.LeftButton)
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertEqual(d._end, self.valley.end)
        viewer = self.run_dialog()
        self.assertAlmostEqual(viewer.result['volume_in'], 50.)
        self.assertAlmostEqual(viewer.result['balance_error'], 0.)
        viewer.time.setValue(3)
        viewer.animate.click()
        self.assertIsNotNone(viewer.map_view, viewer.map_note.text())
        ids = set(viewer.map_view.ids)
        self.assertEqual(len(ids), 3)
        viewer.time.setValue(0)
        viewer.time.setValue(4)
        self.assertTrue(ids <= set(self.project.mapLayers()))
        viewer.close()
        self.assertFalse(ids & set(self.project.mapLayers()))
        self.assertTrue(self.project.mapLayer(self.layer.id()))

    def test_escape_from_map_pick(self):
        d = self.dialog
        d.extent.setCurrentIndex(1)
        d.pick_end.click()
        self.assertFalse(d.isVisible())
        QTest.keyClick(self.canvas, Qt.Key_Escape)
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertTrue(d.isVisible())
        self.assertIsNone(d._end)

    def test_reject_stale_source_and_restore_map_on_close(self):
        d = self.dialog
        with patch.object(reach_dialog, 'sources', return_value=[]):
            d.run.click()
        self.assertIn('Actualiz', d.status.text())
        self.assertIsNone(d._task)
        d.scenario.setCurrentIndex(2)
        d.pick_start.click()
        d.dispose()
        self.assertIs(self.canvas.mapTool(), self.pan)
