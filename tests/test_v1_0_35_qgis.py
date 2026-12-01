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
    from qgis.core import QgsApplication, QgsRasterLayer
except ImportError as error:
    raise unittest.SkipTest('PyQGIS/GDAL unavailable: ' + str(error)) from error
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from caumax_consulta import raster_report_preview as preview
from caumax_consulta import reports
from caumax_consulta import po_style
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

    def raster(self, kind, *, values=None, scale=None, offset=None, name=None):
        name = name or ('p0_clip.tif' if kind == 'po' else 'pd100_clip.tif')
        file = self.root / name
        if values is None:
            values = [[21, 22, -9999, -9999], [25, 30, 40, -9999], [45, 50, 55, 60]]
        values = np.asarray(values, dtype=np.float32)
        rows, columns = values.shape
        ds = gdal.GetDriverByName('GTiff').Create(str(file), columns, rows, 1, gdal.GDT_Float32)
        srs = osr.SpatialReference(); srs.ImportFromEPSG(25830)
        ds.SetProjection(srs.ExportToWkt())
        ds.SetGeoTransform((450000, 100, 0, 4700000, 0, -100))
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        if scale is not None:
            band.SetScale(scale)
        if offset is not None:
            band.SetOffset(offset)
        band.WriteArray(values)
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
                # The nine valid pixels are too few for the QGIS P₀ histogram
                # stretch, so both products use the complete range here.
                self.assertEqual((first['display_min'], first['display_max']), (21., 60.))

    def test_map_and_pdf_agree_in_physical_mm_with_scale_and_offset(self):
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                file = self.raster(kind, scale=2, offset=10)
                source_bytes = file.read_bytes()
                layer = QgsRasterLayer(str(file), kind, 'gdal')
                try:
                    po_style.apply_raster_style(layer, kind=kind)
                    result = preview.render_clip_map(file, kind=kind)
                    self.assertEqual((result['min'], result['max']), (52., 130.))
                    self.assertEqual([result['display_min'], result['display_max']],
                                     layer.customProperty('HidroCAUMAX/ramp_display_range_mm'))
                    self.assertEqual(file.read_bytes(), source_bytes)
                finally:
                    layer = None

    def test_external_mask_excludes_raw_outlier_from_physical_range(self):
        file = self.raster('pd', values=[[5., 999.], [20., 25.]], scale=-2, offset=50)
        mask_option = gdal.GetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK')
        try:
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', 'NO')
            dataset = gdal.Open(str(file), gdal.GA_Update)
            band = dataset.GetRasterBand(1)
            self.assertEqual(band.CreateMaskBand(gdal.GMF_PER_DATASET), gdal.CE_None)
            band.GetMaskBand().WriteArray(np.array([[255, 0], [255, 255]], dtype=np.uint8))
            band = dataset = None
        finally:
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', mask_option)
        self.assertTrue(Path(str(file) + '.msk').is_file())
        layer = QgsRasterLayer(str(file), 'Pd-T', 'gdal')
        try:
            po_style.apply_raster_style(layer, kind='pd')
            result = preview.render_clip_map(file, kind='pd')
            self.assertEqual((result['min'], result['max']), (0., 40.))
            self.assertEqual(result['fraction_valid'], .75)
            self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_display_range_mm'), [0., 40.])
        finally:
            layer = None

    def test_downsampled_pdf_uses_qgis_histogram_and_original_extrema_for_po(self):
        values = np.linspace(19., 24., 1600).reshape((40, 40))
        values[0, 0], values[-1, -1], values[0, -1] = 1., 150., -9999.
        file = self.raster('po', values=values)
        layer = QgsRasterLayer(str(file), 'P₀', 'gdal')
        try:
            po_style.apply_raster_style(layer, kind='po')
            result = preview.render_clip_map(file, kind='po', max_width=8, max_height=8)
            self.assertEqual((result['min'], result['max']), (1., 150.))
            self.assertGreater(result['display_min'], 1.)
            self.assertLess(result['display_max'], 150.)
            self.assertEqual([result['display_min'], result['display_max']],
                             layer.customProperty('HidroCAUMAX/ramp_display_range_mm'))
        finally:
            layer = None

    def test_fixed_mm_bounds_match_qgis_pdf_and_allow_comparing_two_periods(self):
        limits = (0., 200.)
        for name, values in (('pd5.tif', [[10, 25], [30, 60]]),
                             ('pd100.tif', [[40, 90], [110, 150]])):
            file = self.raster('pd', values=values, name=name)
            layer = QgsRasterLayer(str(file), 'Pd-T', 'gdal')
            try:
                po_style.apply_raster_style(layer, kind='pd', limits=limits)
                result = preview.render_clip_map(file, kind='pd', limits=limits)
                self.assertEqual((result['display_min'], result['display_max']), limits)
                self.assertEqual(list(limits), layer.customProperty('HidroCAUMAX/ramp_display_range_mm'))
                self.assertEqual((result['min'], result['max']), (values[0][0], values[-1][-1]))
            finally:
                layer = None

    def test_nodata_hatch_is_distinct_from_valid_uniform_cells_and_their_legend(self):
        file = self.raster('pd', values=[[10., -9999.], [10., 10.]])
        result = preview.render_clip_map(file, kind='pd', key='contrast')
        self.assertEqual((result['display_min'], result['display_max']), (10., 10.))
        image = QImage.fromData(result['png'], 'PNG')
        valid_color = image.pixelColor(300, 75).name()
        self.assertEqual(valid_color, '#95c6dd')
        hatch = {image.pixelColor(x, y).name() for x in range(530, 546) for y in range(60, 76)}
        swatch = {image.pixelColor(x, y).name() for x in range(333, 349) for y in range(452, 468)}
        self.assertEqual(hatch, {'#f0f1f1', '#a5adb1'})
        self.assertEqual(swatch, hatch)
        self.assertEqual(image.pixelColor(340, 425).name(), valid_color)
        self.assertEqual(image.pixelColor(155, 425).name(), '#ffffff')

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

    def test_report_prefers_each_saved_palette_and_fixed_limits(self):
        file = self.raster('pd')
        state = {'hydrology_clips': {'pd': {
            'path': str(file), 'source_path': f'{self.root}/pd_source.tif',
            'period': 100, 'basin_fingerprint': 'f'*64, 'display_range': [22., 58.]}},
            'hydrology_clip_styles': {'pd': {'key': 'terrain', 'fixed_range': [0., 125.]}},
            'clip_report_ramps': {'pd': 'contrast'}}
        html = reports._saved_hydrology_clips_report_html(state)
        self.assertIn('Montaña húmeda', html)
        self.assertIn('0,00 a 125,00 mm (escala fija', html)
        state['hydrology_clip_styles']['pd']['fixed_range'] = None
        html = reports._saved_hydrology_clips_report_html(state)
        self.assertIn('22,00 a 58,00 mm', html)

    def test_close_fixed_limits_have_distinct_legend_labels(self):
        file = self.raster('pd')
        limits = (21.001, 21.004)
        layer = QgsRasterLayer(str(file), 'Pd-T', 'gdal')
        try:
            po_style.apply_raster_style(layer, kind='pd', limits=limits)
            legend = layer.renderer().shader().rasterShaderFunction().legendSettings()
            self.assertEqual((legend.minimumLabel(), legend.maximumLabel()),
                             ('21,001 mm', '21,004 mm'))
        finally:
            layer = None
        state = {'hydrology_clips': {'pd': {
            'path': str(file), 'source_path': f'{self.root}/pd_source.tif',
            'period': 100, 'basin_fingerprint': 'f'*64}},
            'hydrology_clip_styles': {'pd': {'key': 'contrast', 'fixed_range': limits}}}
        self.assertIn('21,001 a 21,004 mm', reports._saved_hydrology_clips_report_html(state))

    def test_large_finite_limits_keep_ramp_stops_and_preview_finite(self):
        file = self.raster('pd')
        layer = QgsRasterLayer(str(file), 'Pd-T', 'gdal')
        for limits in ((1.0e307, 1.7e308), (-1.7e308, 1.7e308)):
            with self.subTest(limits=limits):
                po_style.apply_raster_style(layer, kind='pd', limits=limits)
                shader = layer.renderer().shader().rasterShaderFunction()
                stops = [item.value for item in shader.colorRampItemList()]
                self.assertTrue(np.all(np.isfinite(stops)))
                self.assertEqual((stops[0], stops[-1]), limits)
                self.assertLess(len(shader.legendSettings().maximumLabel()), 20)
                result = preview.render_clip_map(file, kind='pd', limits=limits)
                self.assertEqual((result['display_min'], result['display_max']), limits)
        layer = None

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
