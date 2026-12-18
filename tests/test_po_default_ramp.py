"""Po defaults use arena → olivar; Pd and explicit palettes keep their meaning."""
import os
from pathlib import Path
import tempfile
import unittest
import numpy as np
from osgeo import gdal, osr
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import QgsApplication, QgsRasterLayer
from caumax_consulta.po_style import apply_raster_style, ramp_labels, RAMP_DEFAULTS


class DefaultRampTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def test_actual_raster_renderers_and_explicit_choice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'threshold.tif'
            ds = gdal.GetDriverByName('GTiff').Create(str(path), 8, 8, 1, gdal.GDT_Float32)
            ref = osr.SpatialReference()
            ref.ImportFromEPSG(25830)
            ds.SetProjection(ref.ExportToWkt())
            ds.SetGeoTransform((400000, 25, 0, 4600000, 0, -25))
            ds.GetRasterBand(1).WriteArray(np.arange(64,dtype=np.float32).reshape(8,8))
            ds = None
            before = path.read_bytes()
            # SIOSE uses exactly the po_internal renderer, also on re-clipping.
            for kind in ('po','po500','po_internal'):
                with self.subTest(kind=kind):
                    layer = QgsRasterLayer(str(path),'Po','gdal')
                    self.assertTrue(layer.isValid())
                    apply_raster_style(layer,kind=kind)
                    self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'),'terrain')
                    stops = layer.renderer().shader().rasterShaderFunction().colorRampItemList()
                    self.assertEqual((stops[0].color.name(),stops[-1].color.name()),
                                     ('#f2e8d3','#526c55'))
                    self.assertIn('arena → olivar',dict(ramp_labels(kind))['terrain'])
                    self.assertIn('multicolor',dict(ramp_labels(kind)))
                    apply_raster_style(layer,kind=kind,key='multicolor')
                    self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'),'multicolor')
                    del layer
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(RAMP_DEFAULTS['pd'],'contrast_max')


if __name__ == '__main__':
    unittest.main()
