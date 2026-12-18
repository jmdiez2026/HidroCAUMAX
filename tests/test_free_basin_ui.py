import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRectangle)
from qgis.gui import QgsMapCanvas

from caumax_consulta import free_basin_dialog as picker
from caumax_consulta.boundary_layers import BoundaryLayers

class FreePickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)
        cls.app.initQgis()

    def setUp(self):
        self.main=QMainWindow()
        self.canvas=QgsMapCanvas(self.main)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.canvas.setExtent(QgsRectangle(400000,4600000,401000,4601000))
        self.iface=SimpleNamespace(mainWindow=lambda:self.main,mapCanvas=lambda:self.canvas)
        with patch.object(picker,'BASEMAPS',(('Sin fondo',''),)):
            self.dialog=picker.FreeBasinDialog(self.iface, Mock())
        self.dialog.show()
        self.app.processEvents()

    def tearDown(self):
        self.dialog.dispose()
        self.dialog.close()
        self.main.close()

    def test_coordinates_are_navigation_only_and_click_starts_task(self):
        with patch.object(picker,'FreeBasinTask') as task, \
             patch.object(picker,'results_directory',return_value=Path(tempfile.gettempdir())), \
             patch.object(picker.QgsApplication,'taskManager',return_value=Mock()):
            self.dialog.x_field.setText('400500,25')
            self.dialog.y_field.setText('4600500')
            self.dialog._zoom_coordinates()
            task.assert_not_called()
            self.assertAlmostEqual(self.dialog.canvas.extent().center().x(),400500.25)
            self.dialog._click(QgsPointXY(400500,4600500),Qt.RightButton)
            task.assert_not_called()
            self.dialog._click(QgsPointXY(400502,4600532),Qt.LeftButton)
            task.assert_called_once()
            self.assertEqual(self.dialog._picked,(400502.,4600532.))
            self.assertIsNotNone(self.dialog._marker)
            self.dialog._click(QgsPointXY(400503,4600533),Qt.LeftButton)
            task.assert_called_once()

    def test_shapefile_is_real_and_visible(self):
        p=QgsProject.instance()
        prior=set(p.mapLayers())
        crs=QgsCoordinateReferenceSystem('EPSG:25830')
        geom=QgsGeometry.fromWkt('POLYGON((400000 4600000,400100 4600000,400100 4600100,400000 4600100,400000 4600000))')
        query=SimpleNamespace(x=400050,y=4600050,crs=crs,source_kind='free_basin')
        analysis=SimpleNamespace(crs_wkt=crs.toWkt(),cell_width=25.,cell_height=25.,
            outlet_x=400062.5,outlet_y=4600062.5)
        with tempfile.TemporaryDirectory() as directory:
            try:
                layers=BoundaryLayers(directory).update(analysis,query,geom)
                layer=layers['original']
                self.assertTrue(layer.isValid())
                self.assertTrue(layer.source().lower().endswith('.shp'))
                self.assertTrue(p.layerTreeRoot().findLayer(layer.id()).isVisible())
                self.assertEqual(layer.featureCount(),1)
                self.assertAlmostEqual(next(layer.getFeatures()).geometry().area(),10000.)
            finally:
                p.removeMapLayers(list(set(p.mapLayers())-prior))
