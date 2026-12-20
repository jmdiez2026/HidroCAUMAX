"""Functional tests for the standalone hydraulic section in HidroCAUMAX."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPointXY,
                       QgsProject, QgsVectorLayer, QgsCoordinateReferenceSystem)
from qgis.gui import QgsMapCanvas, QgsMapToolPan
from qgis.PyQt.QtCore import Qt, QEvent
from qgis.PyQt.QtWidgets import QMainWindow, QMessageBox
from caumax_consulta.hydraulics import HydraulicDialog
from caumax_consulta.hydraulics.hydraulic_tool import HydraulicComputationError, GROUP_NAME


class HydraulicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def test_normal_depth_roundtrip(self):
        section = [(0., 4.), (20., 0.), (40., 4.)]
        result = HydraulicDialog._solve_manning(section, 17., .035, .003)
        inverse = HydraulicDialog._solve_discharge_for_level(section, result['water_level'], .035, .003)
        self.assertAlmostEqual(inverse['discharge'], 17.)
        self.assertAlmostEqual(result['area'] * result['velocity'], 17.)
        with self.assertRaises(HydraulicComputationError):
            HydraulicDialog._solve_manning(section, 1.e6, .035, .003)

    def _open(self):
        # GDAL's provider pool can retain a DBF handle briefly on Windows.
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.addCleanup(self.window.close)
        iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas,
                                messageBar=lambda: Mock())
        self.project = QgsProject.instance()
        before = set(self.project.mapLayers())
        def cleanup():
            self.project.removeMapLayers(list(set(self.project.mapLayers())-before))
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.addCleanup(cleanup)
        self.network = QgsVectorLayer('LineString?crs=EPSG:25830', 'Red de Drenaje Sector', 'memory')
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(360000, 4600000), QgsPointXY(360000, 4599600)]))
        self.network.dataProvider().addFeature(f)
        self.network.updateExtents()
        self.network.setCustomProperty('HidroCAUMAX/drainage_role', 'network')
        self.project.addMapLayer(self.network)
        path = self.folder / 'MDT.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), 121, 121, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((359697.5, 5, 0, 4600102.5, 0, -5))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        dataset.SetProjection(crs.ExportToWkt())
        y, x = np.indices((121, 121))
        dataset.GetRasterBand(1).WriteArray(500 + 0.6 * np.abs(x - 60) - y * .005)
        dataset = None
        dialog = HydraulicDialog(iface, self.window)
        self.addCleanup(dialog.close)
        dialog.output_directory.setText(str(self.folder))
        dialog.dem_path.setText(str(path))
        dialog.section_width.setValue(100)
        dialog.discharge.setValue(13.)
        dialog.manual_slope.setChecked(True)
        dialog.slope_ratio.setValue(.001)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_project_input_single_multiple_and_layer_isolation(self):
        d = self._open()
        self.assertEqual(d.network_path.text(), 'QGIS:' + self.network.id())
        self.assertTrue(d.network_path.isVisible())
        self.assertIsNotNone(d.generate_network_icon.pixmap())
        self.assertIsNotNone(d.pick_outlet_icon.pixmap())
        root = self.project.layerTreeRoot()
        other = root.insertGroup(0, GROUP_NAME)
        self.addCleanup(root.removeChildNode, other)
        unrelated = QgsVectorLayer('Point?crs=EPSG:25830', 'Puntos del proyecto', 'memory')
        self.project.addMapLayer(unrelated, False)
        other.addLayer(unrelated)
        d._activate_closure_pick()
        d._on_closure_canvas_clicked(QgsPointXY(360002., 4599900.), Qt.LeftButton)
        self.assertAlmostEqual(d._closure_point.x(), 360000.)
        d._execute_run(automatic=True)
        self.assertTrue(d.last_results, d._auto_last_error)
        self.assertEqual(d.last_results['mode'], 'single')
        self.assertAlmostEqual(d.last_results['metadata']['discharge'], 13.)
        d.calculation_mode.setCurrentIndex(1)
        d.multi_direction.setCurrentIndex(1)
        d.multi_spacing.setValue(40.)
        d.multi_count.setValue(3)
        with patch.object(d, '_open_generated_report') as report, patch.object(QMessageBox, 'critical') as error:
            d._run()
        self.assertFalse(error.called, str(error.call_args))
        report.assert_called_once()
        self.assertTrue(Path(report.call_args.args[0]).is_file())
        self.assertEqual(d.last_results['mode'], 'multiple')
        self.assertEqual([s['signed_m'] for s in d.last_results['sections']], [0., 40., 80., 120.])
        self.assertTrue(self.project.mapLayer(unrelated.id()))
        self.assertTrue(self.project.mapLayer(self.network.id()))
        self.assertTrue((self.folder/'HIDRÁULICA').is_dir())
        d.close()
        self.assertIs(self.canvas.mapTool(), self.pan)

    def test_close_cancels_pending_generation(self):
        d = self._open()
        pending = Mock()
        d._drainage_task = pending
        d.close()
        pending.cancel.assert_called_once()
        self.assertIsNone(d._drainage_task)
