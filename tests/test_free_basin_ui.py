import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from osgeo import ogr, osr
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRectangle, QgsCoordinateTransform, QgsVectorLayer, QgsFeature)
from qgis.gui import QgsMapCanvas

from caumax_consulta import free_basin_dialog as picker
from caumax_consulta.boundary_layers import BoundaryLayers
from caumax_consulta.continuous_d8_outlet import OutletSuggestion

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

    def test_locate_is_optional_and_map_click_starts_task(self):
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

    def test_both_closures_are_visible_before_choosing_the_channel(self):
        d = self.dialog
        task = SimpleNamespace(x=400502., y=4600532., result=None)
        suggestion = OutletSuggestion(400522., 4600532., 20., 3500000.)
        d._show_review(task, suggestion, 6250.)
        self.assertTrue(d.review_panel.isVisible())
        self.assertTrue(d._marker.isVisible())
        self.assertTrue(all(item.isVisible() for item in d._comparison))
        self.assertIn('20 m', d.review_text.text())
        self.assertFalse(d.methods.isEnabled())
        d.on_result.assert_not_called()
        with patch.object(d, '_start') as start:
            d.use_channel_button.click()
        self.assertEqual(start.call_args.args[0], QgsPointXY(suggestion.x, suggestion.y))
        self.assertFalse(start.call_args.kwargs['suggest_outlet'])
        self.assertFalse(d.review_panel.isVisible())
        self.assertTrue(d.methods.isEnabled())
        self.assertEqual(d._comparison, ())

    def test_can_keep_original_when_suggested_channel_is_truncated(self):
        d = self.dialog
        result = Mock()
        original = SimpleNamespace(x=400502., y=4600532., result=result)
        suggestion = OutletSuggestion(400522., 4600532., 20., 3500000.)
        retry = SimpleNamespace(isCanceled=lambda: False, choice=None,
            review=(original, suggestion, 6250.), error='La red D8 toca el límite del ráster.')
        d._task = retry
        d._completed(retry, False)
        self.assertTrue(d.review_panel.isVisible())
        self.assertIn('límite', d.status.text())
        d.keep_click_button.click()
        d.on_result.assert_called_once_with(result)

    def _start_input(self, expected):
        d = self.dialog
        with patch.object(picker,'results_directory',return_value=Path(tempfile.gettempdir())), \
                patch.object(picker.QgsApplication,'taskManager',return_value=Mock()) as manager:
            d.delineate_button.click()
            self.assertIsNotNone(d._task, d.status.text())
            self.assertTrue(d._task.standalone)
            self.assertAlmostEqual(d._task.x, expected.x(), places=7)
            self.assertAlmostEqual(d._task.y, expected.y(), places=7)
            d.delineate_button.click()
            manager.return_value.addTask.assert_called_once()
            d.cancel_button.click()
            d._task.finished(False)
            self.assertIsNone(d._task)
            self.assertTrue(d.entry.isEnabled())

    def test_coordinates_no_second_click_and_geographic_transformation(self):
        d = self.dialog
        self.assertTrue(d.pick_button.isChecked())
        self.assertFalse(d.entry.isVisible())
        d.pan_button.click()
        d._click(QgsPointXY(400500,4600500), Qt.LeftButton)
        self.assertIsNone(d._task)
        d.coord_button.click()
        self.assertTrue(d.coordinates.isVisible())
        d.y_field.setText('4600500.54321')
        for value in ('', 'nan', 'inf', '9800000'):
            d.x_field.setText(value)
            d.delineate_button.click()
            self.assertIsNone(d._task)
            self.assertTrue(d.status.text())
        d.x_field.setText('400501,1234567')
        self._start_input(QgsPointXY(400501.1234567,4600500.54321))
        wgs = QgsCoordinateReferenceSystem('EPSG:4326')
        d.coord_crs.setCrs(wgs)
        d.x_field.setText('-3.00123')
        d.y_field.setText('40,94567')
        expected = QgsCoordinateTransform(wgs, d.canvas.mapSettings().destinationCrs(),
                                          QgsProject.instance()).transform(QgsPointXY(-3.00123,40.94567))
        d.zoom_button.click()
        self.assertIsNone(d._task)
        self.assertAlmostEqual(d.canvas.extent().center().x(),expected.x())
        self._start_input(expected)
        self.assertEqual(d.y_field.text(),'40,94567')

    @staticmethod
    def _shape(path, coords):
        dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(path))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25830)
        layer = dataset.CreateLayer(path.stem, srs, ogr.wkbPoint)
        layer.CreateField(ogr.FieldDefn('nombre', ogr.OFTString))
        for i,(x,y) in enumerate(coords):
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField('nombre', f'Punto {i}')
            geom = ogr.Geometry(ogr.wkbPoint)
            geom.AddPoint_2D(x,y)
            feature.SetGeometry(geom)
            layer.CreateFeature(feature)
        dataset = None

    def _wait_point(self):
        for _ in range(80):
            QTest.qWait(30)
            if self.dialog.delineate_button.isEnabled():
                return
        self.fail(self.dialog.status.text())

    def test_select_shp_and_change_file_with_same_fid(self):
        d = self.dialog
        prior = set(QgsProject.instance().mapLayers())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'cierres.shp'
            self._shape(path, [(400010.,4600100.), (400505.456789,4600500.)])
            d.point_button.click()
            self.assertFalse(d.delineate_button.isEnabled())
            with patch.object(picker.QFileDialog,'getOpenFileName',return_value=(str(path),'')):
                d.points.open_file.click()
            QTest.qWait(450)
            self.assertFalse(d.delineate_button.isEnabled())
            d.points.features.setFeature(1)
            self._wait_point()
            self.assertIsNone(d._task)
            self._start_input(QgsPointXY(400505.456789,4600500.))
            d.points.features.setFeature(0)
            QTest.qWait(350)
            self._wait_point()
            self._start_input(QgsPointXY(400010.,4600100.))
            other = Path(folder)/'otro.shp'
            self._shape(other, [(400123.,4600456.)])
            d.points.load_file(other)
            self._wait_point()
            self._start_input(QgsPointXY(400123.,4600456.))
            self.assertEqual(set(QgsProject.instance().mapLayers()),prior)
            d.pick_button.click()
            self.assertFalse(d.entry.isVisible())
            self.assertFalse(d._marker.isVisible())
            d.dispose()

    def test_selected_project_feature_and_multipoint(self):
        d = self.dialog
        layer = QgsVectorLayer('MultiPoint?crs=EPSG:25830', 'Varios', 'memory')
        features=[]
        for wkt in ('MULTIPOINT((400110 4600110))','MULTIPOINT((400201 4600201),(400202 4600202))'):
            f = QgsFeature()
            f.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(f)
        ok, added = layer.dataProvider().addFeatures(features)
        self.assertTrue(ok)
        layer.selectByIds([added[1].id()])
        project = QgsProject.instance()
        project.addMapLayer(layer)
        try:
            d.point_button.click()
            d.points.layers.setLayer(layer)
            self._wait_point()
            self.assertEqual(d.points.part.count(),2)
            d.points.part.setCurrentIndex(1)
            self._start_input(QgsPointXY(400202,4600202))
            layer.dataProvider().deleteFeatures([added[1].id()])
            d.delineate_button.click()
            self.assertIsNone(d._task)
        finally:
            project.removeMapLayer(layer.id())
        self.app.processEvents()
        self.assertFalse(d.delineate_button.isEnabled())

    def test_bad_shape_cannot_reuse_previous_point(self):
        d = self.dialog
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'valid.shp'
            self._shape(path, [(400122.,4600456.)])
            d.load_reference(path)
            self.assertTrue(d.point_button.isChecked())
            self._wait_point()
            bad = Path(folder)/'unknown.shp'
            self._shape(bad, [(400321.,4600654.)])
            bad.with_suffix('.prj').unlink()
            with patch.object(picker.QFileDialog,'getOpenFileName',return_value=(str(bad),'')):
                d.points.open_file.click()
            self.assertIn('proyección',d.status.text())
            self.assertFalse(d.delineate_button.isEnabled())
            self.assertFalse(d._marker.isVisible())
            with self.assertRaisesRegex(ValueError, 'proyección'):
                d.load_reference(bad)
            empty = Path(folder)/'empty.shp'
            self._shape(empty, [])
            with self.assertRaisesRegex(ValueError, 'vacía'):
                d.points.load_file(empty)
            d.dispose()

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
