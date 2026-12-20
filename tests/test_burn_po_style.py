"""Verify physical colours on real GDAL/QGIS rasters without changing data."""
from pathlib import Path
import tempfile
import unittest

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtGui import QColor
from qgis.core import QgsApplication, QgsRasterLayer

from caumax_consulta.po_style import apply_raster_style, ramp_labels, RAMP_DEFAULTS


class BurnPoStyleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance()
        if cls.app is None:
            cls.app = QgsApplication([], False)
            cls.app.initQgis()

    def _layer(self, values):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'po.tif'
        ds = gdal.GetDriverByName('GTiff').Create(str(path), len(values), 1, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((360000., 25., 0., 4600000., 0., -25.))
        ds.GetRasterBand(1).SetNoDataValue(-9999)
        ds.GetRasterBand(1).WriteArray(np.array([values], dtype=np.float32))
        ds = None
        layer = QgsRasterLayer(str(path), 'P₀')
        self.assertTrue(layer.isValid())
        self.assertEqual(apply_raster_style(layer, kind='po_internal', key='burned'), 'burned')
        return layer

    def test_fire_anchors_and_nodata_survive_real_render(self):
        values = [4, 6, 8, 15, 20, 27, 38, 95, -9999]
        layer = self._layer(values)
        renderer = layer.renderer()
        renderer.setOpacity(1.)
        block = renderer.block(1, layer.extent(), len(values), 1)
        colors = [QColor.fromRgba(block.color(0, i)) for i in range(len(values))]
        self.assertEqual([c.name() for c in colors[:4]],
                         ['#38262c', '#781927', '#c12817', '#f25118'])
        self.assertEqual(colors[-1].alpha(), 0)
        self.assertGreater(colors[7].green(), colors[7].red())
        np.testing.assert_array_equal(gdal.Open(layer.source()).ReadAsArray(), [values])

    def test_small_burn_uses_true_range_and_does_not_change_default(self):
        layer = self._layer([4, 6, 8, 15] + [38] * 500 + [95])
        self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_display_range_mm'), [4., 95.])
        self.assertNotIn('burned', dict(ramp_labels('po_internal')))
        self.assertEqual(RAMP_DEFAULTS['po_internal'], 'terrain')
        layer.renderer().setOpacity(.63)
        self.assertEqual(apply_raster_style(layer, kind='po_internal'), 'terrain')
        self.assertAlmostEqual(layer.renderer().opacity(), .63)
        with self.assertRaises(ValueError):
            apply_raster_style(layer, kind='pd', key='burned')

    def test_constant_threshold_and_edited_range(self):
        layer = self._layer([8, 8, 8])
        items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].color.name(), '#c12817')
        apply_raster_style(layer, kind='po_internal', key='burned', limits=(6., 16.))
        items = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
        self.assertEqual([item.value for item in items], [6., 8., 15., 16.])
        self.assertEqual(items[1].color.name(), '#c12817')
