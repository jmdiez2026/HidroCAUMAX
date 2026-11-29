"""Actual PyQGIS/GDAL verification of automatically stretched, smooth P₀ ramps."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np
from osgeo import gdal, osr
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import (QgsApplication, QgsRasterLayer, QgsColorRampShader)
from caumax_consulta import po_style


class PoGradualRampTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='hc_v136_po_')
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / 'recorte_p0.tif'
        # Mostly 19–24 mm, with real extremes and genuine NoData.
        values = np.linspace(19., 24., 1600, dtype=np.float32).reshape((40, 40))
        values[0, 0] = 1.
        values[-1, -1] = 150.
        values[0, -1] = -9999.
        ds = gdal.GetDriverByName('GTiff').Create(str(self.source), 40, 40,
                                                   1, gdal.GDT_Float32)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        ds.SetProjection(crs.ExportToWkt())
        ds.SetGeoTransform((345000., 100., 0., 4700000., 0., -100.))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999.)
        band.WriteArray(values)
        band.FlushCache()
        ds = None
        self.layer = QgsRasterLayer(str(self.source), 'Recorte P₀', 'gdal')
        self.assertTrue(self.layer.isValid())

    def test_auto_stretch_has_many_interpolated_colors_and_continuous_legend(self):
        before_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.assertEqual(po_style.apply_po_style(self.layer), 'original')
        renderer = self.layer.renderer()
        shader = renderer.shader().rasterShaderFunction()
        self.assertIsInstance(shader, QgsColorRampShader)
        self.assertEqual(shader.colorRampType(), QgsColorRampShader.Interpolated)
        self.assertEqual(shader.classificationMode(), QgsColorRampShader.Continuous)
        self.assertEqual(len(shader.colorRampItemList()), po_style.PO_GRADUAL_STOPS)
        self.assertTrue(shader.legendSettings().useContinuousLegend())
        display = self.layer.customProperty('HidroCAUMAX/po_display_range_mm')
        actual = self.layer.customProperty('HidroCAUMAX/po_true_range_mm')
        self.assertEqual(len(display), 2)
        self.assertEqual(len(actual), 2)
        self.assertLess(actual[0], display[0])
        self.assertLess(display[1], actual[1])
        self.assertGreater(display[1] - display[0], 3.0)
        self.assertLess(display[1] - display[0], 7.0)
        colors = {item.color.name() for item in shader.colorRampItemList()}
        self.assertGreater(len(colors), 80)
        self.assertEqual(before_hash, hashlib.sha256(self.source.read_bytes()).hexdigest())
        dataset = gdal.Open(str(self.source))
        self.assertEqual(dataset.GetRasterBand(1).GetNoDataValue(), -9999.)
        self.assertEqual(dataset.GetRasterBand(1).ReadAsArray()[0, 0], 1.)
        dataset = None

    def test_other_po_palettes_are_equally_smooth_and_pd_remains_unchanged(self):
        for key in ('contrast', 'contrast_max', 'terrain'):
            with self.subTest(key=key):
                self.assertEqual(po_style.apply_po_style(self.layer, key), key)
                ramp = self.layer.renderer().shader().rasterShaderFunction()
                self.assertEqual(len(ramp.colorRampItemList()), 129)
                self.assertTrue(ramp.legendSettings().useContinuousLegend())
        self.assertEqual(po_style.apply_pd_style(self.layer), 'contrast')
        rainfall_ramp = self.layer.renderer().shader().rasterShaderFunction()
        self.assertEqual(rainfall_ramp.classificationMode(), QgsColorRampShader.Quantile)


if __name__ == '__main__':
    unittest.main()
