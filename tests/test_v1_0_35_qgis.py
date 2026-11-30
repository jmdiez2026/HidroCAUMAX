"""PyQGIS integration checks for actual raster previews and longitudinal axes.

Uses isolated synthetic GeoTIFFs, never modifies user data or CAUMAX sources.
"""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np
try:
    from osgeo import gdal, osr
    from qgis.PyQt.QtGui import QImage
    from qgis.core import QgsApplication
except ImportError as error:
    raise unittest.SkipTest('PyQGIS/GDAL unavailable: ' + str(error)) from error
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from caumax_consulta import raster_report_preview as preview
from caumax_consulta import reports
from caumax_consulta import course_flow_profile as cp


class NewQgisFunctions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='hc135_')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def raster(self, kind):
        name = 'p0_clip.tif' if kind == 'po' else 'pd100_clip.tif'
        file = self.root / name
        ds = gdal.GetDriverByName('GTiff').Create(str(file), 4, 3, 1, gdal.GDT_Float32)
        srs = osr.SpatialReference(); srs.ImportFromEPSG(25830)
        ds.SetProjection(srs.ExportToWkt())
        ds.SetGeoTransform((450000, 100, 0, 4700000, 0, -100))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(np.array([[21, 22, -9999, -9999], [25, 30, 40, -9999],
                                  [45, 50, 55, 60]], dtype=np.float32))
        ds.SetMetadataItem('HIDROCAUMAX_PRODUCT', 'PO_BASIN_CLIP' if kind == 'po' else 'PD_BASIN_CLIP')
        ds.SetMetadataItem('HIDROCAUMAX_SOURCE', f'{self.root}/{kind}_source.tif')
        ds.SetMetadataItem('HIDROCAUMAX_BASIN_FINGERPRINT', 'f'*64)
        ds = None
        return file

    def test_map_png_is_valid_and_does_not_change_geotiff(self):
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                file = self.raster(kind)
                original = hashlib.sha256(file.read_bytes()).hexdigest()
                first = preview.render_clip_map(file, key='contrast', kind=kind)
                second = preview.render_clip_map(file, key='terrain', kind=kind)
                self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), original)
                self.assertTrue(first['png'].startswith(b'\x89PNG\r\n\x1a\n'))
                self.assertFalse(QImage.fromData(first['png'], 'PNG').isNull())
                self.assertNotEqual(first['png'], second['png'])
                self.assertAlmostEqual(first['fraction_valid'], 9 / 12)
                self.assertEqual((first['min'], first['max']), (21., 60.))
                self.assertEqual((first['width'], first['height']), (4, 3))
                if kind == 'pd':
                    self.assertEqual((first['display_min'], first['display_max']), (21., 60.))
                else:
                    self.assertGreater(first['display_min'], 21.)
                    self.assertLess(first['display_max'], 60.)

    def test_report_contains_the_verified_raster_map_and_actual_values(self):
        file = self.raster('po')
        state = {'hydrology_clips': {'po': {
            'path': str(file), 'source_path': f'{self.root}/po_source.tif',
            'basin_fingerprint': 'f'*64}},
            'clip_report_ramps': {'po': 'contrast_max'}}
        html = reports._saved_hydrology_clips_report_html(state)
        self.assertIn('data:image/png;base64,', html)
        self.assertIn('21', html)
        self.assertIn('60', html)
        self.assertIn('EPSG:25830', html)
        self.assertIn('GeoTIFF', html)

    def test_rainfall_report_uses_its_own_palette_and_real_range(self):
        file = self.raster('pd')
        state = {'hydrology_clips': {'pd': {
            'path': str(file), 'source_path': f'{self.root}/pd_source.tif',
            'period': 100, 'basin_fingerprint': 'f'*64}},
            'clip_report_ramps': {'pd': 'contrast'}}
        html = reports._saved_hydrology_clips_report_html(state)
        self.assertIn('data:image/png;base64,', html)
        self.assertIn('Azules de lluvia', html)
        self.assertIn('rango real', html)
        self.assertNotIn('percentiles 2-98', html)

    def test_no_crop_report_does_not_invent_maps(self):
        html = reports._saved_hydrology_clips_report_html({})
        self.assertNotIn('data:image/png', html)
        self.assertIn('No se han generado recortes', html)

    def test_pdf_device_contains_actual_png_image_object(self):
        """Avoid valid but blank Qt PDFs when data: URLs are unsupported."""
        import base64
        file = self.raster('po')
        image = preview.render_clip_map(file, key='contrast_max')['png']
        html = ('<html><body><h1>Raster P0</h1>'
                '<img src="data:image/png;base64,' +
                base64.b64encode(image).decode('ascii') +
                '" width="480" height="280"></body></html>')
        destination = self.root / 'image_report.pdf'
        reports._write_document(destination, html)
        content = destination.read_bytes()
        self.assertTrue(content.startswith(b'%PDF'))
        self.assertIn(b'/Subtype /Image', content)
        self.assertGreater(len(content), 1500)

    def test_longitudinal_axes_end_at_last_official_sample(self):
        chart = cp._ProfilePlot(None)
        self.addCleanup(chart.close)
        chart.resize(590, 252)
        rows = [(float(d), 100+d, 200-d, (float(d),)*6)
                for d in (0., 1., 2.5, 3.5, 9., 22.)]
        chart.show_profile(rows, [45., 32., 25., 19., None, None], 3)
        axis_end, _ = chart.frame()
        self.assertGreaterEqual(axis_end, 3.5)
        self.assertLess(axis_end, 5.)
        self.assertEqual(cp.extend_headwater_profile([10., None, None], [100., 40., 10.]),
                         ([10., None, None], [False]*3))


if __name__ == '__main__':
    unittest.main()
