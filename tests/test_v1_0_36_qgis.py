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
        self.addCleanup(setattr, self, 'layer', None)
        self.assertTrue(self.layer.isValid())

    def test_auto_stretch_has_many_interpolated_colors_and_continuous_legend(self):
        before_hash = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.assertEqual(po_style.apply_po_style(self.layer), 'terrain')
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

    def test_other_po_palettes_and_pd_are_continuous_with_distinct_colors(self):
        original = self.source.read_bytes()
        for key in ('contrast', 'contrast_max', 'terrain'):
            with self.subTest(key=key):
                self.assertEqual(po_style.apply_po_style(self.layer, key), key)
                ramp = self.layer.renderer().shader().rasterShaderFunction()
                self.assertEqual(len(ramp.colorRampItemList()), 129)
                self.assertTrue(ramp.legendSettings().useContinuousLegend())
        self.assertEqual(po_style.apply_pd_style(self.layer), 'contrast_max')
        rainfall_ramp = self.layer.renderer().shader().rasterShaderFunction()
        self.assertEqual(rainfall_ramp.classificationMode(), QgsColorRampShader.Continuous)
        items = rainfall_ramp.colorRampItemList()
        self.assertEqual((items[0].value, items[-1].value), (1., 150.))
        self.assertAlmostEqual(items[64].value, 75.5)
        self.assertEqual(items[0].color.name(), '#f2f7f8')
        self.assertEqual(items[-1].color.name(), '#344e84')
        self.assertEqual(self.source.read_bytes(), original)

    def test_ramp_change_preserves_user_opacity_and_source(self):
        original = self.source.read_bytes()
        for kind, apply, initial in (('po', po_style.apply_po_style, .84),
                                     ('pd', po_style.apply_pd_style, .90)):
            with self.subTest(kind=kind):
                layer = QgsRasterLayer(str(self.source), kind, 'gdal')
                apply(layer)
                self.assertAlmostEqual(layer.renderer().opacity(), initial)
                layer.renderer().setOpacity(.43)
                for key, _ in po_style.ramp_labels(kind):
                    apply(layer, key)
                    self.assertAlmostEqual(layer.renderer().opacity(), .43)
                    self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'), key)
        self.assertEqual(self.source.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
