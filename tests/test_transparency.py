import unittest
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer, QgsRasterLayer
from osgeo import gdal
from caumax_consulta.layer_transparency import LayerTransparency


class TransparencyTests(unittest.TestCase):
    def test_independent_raster_and_vector(self):
        self.__class__.app = app = QgsApplication.instance() or QgsApplication([], False)
        app.initQgis()
        project = QgsProject()
        path = '/vsimem/hidro_transparency.tif'
        self.addCleanup(gdal.Unlink, path)
        ds = gdal.GetDriverByName('GTiff').Create(path, 3, 3, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((0, 1, 0, 3, 0, -1))
        ds.SetProjection("EPSG:4326")
        ds.GetRasterBand(1).Fill(1)
        ds = None
        raster = QgsRasterLayer(path, 'HYSOGs', 'gdal')
        vector = QgsVectorLayer('Polygon?crs=EPSG:4326', 'CLC2000', 'memory')
        project.addMapLayers([vector, raster])
        clc = LayerTransparency(None, 'CLC2000', 37)
        soil = LayerTransparency(None, 'HYSOGs', 38)
        clc.bind('basin', project, vector)
        soil.bind('crop', project, raster)
        self.assertAlmostEqual(vector.opacity(), .63)
        self.assertAlmostEqual(raster.renderer().opacity(), .62)
        for value in (0, 50, 100):
            clc.slider.setValue(value)
            self.assertAlmostEqual(vector.opacity(), 1-value/100)
            soil.slider.setValue(100-value)
            self.assertAlmostEqual(raster.renderer().opacity(), value/100)
            self.assertAlmostEqual(vector.opacity(), 1-value/100)
            self.assertEqual(clc.percent.text(), f'{value} %')
        project.removeAllMapLayers()
        clc.slider.setValue(25)
        soil.slider.setValue(75)
