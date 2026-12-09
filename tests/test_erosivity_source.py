"""Numerical WCS source: native grid, provenance, bounded I/O and safe cache."""
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import numpy as np
from osgeo import gdal, ogr, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import erosivity_source as source


class ErosivitySourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.addCleanup(patch.stopall)
        patch.object(source, '_cache_folder', return_value=self.folder / 'cache').start()
        self.requests = []
        self.responses = []
        self.response_sizes = []
        self.server = patch.object(source, 'urlopen', side_effect=self.response).start()

    def basin(self, x=400000, y=4500000, width=200, height=200, epsg=25830):
        crs = osr.SpatialReference(); crs.ImportFromEPSG(epsg)
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for px, py in ((x, y), (x + width, y), (x + width, y + height),
                       (x, y + height), (x, y)):
            ring.AddPoint_2D(px, py)
        geometry = ogr.Geometry(ogr.wkbPolygon); geometry.AddGeometry(ring)
        return SimpleNamespace(geometry_wkb=bytes(geometry.ExportToWkb()),
            crs_wkt=crs.ExportToWkt(), area_m2=width * height, cell_width=500, cell_height=500)

    def response(self, request, timeout):
        params = parse_qs(urlparse(request.full_url).query)
        self.requests.append(params)
        subsets = {s[0]: tuple(map(float, s[s.index('(') + 1:-1].split(',')))
                   for s in params['subset']}
        xmin, xmax = subsets['E']; ymin, ymax = subsets['N']
        width, height = round((xmax - xmin) / 25), round((ymax - ymin) / 25)
        width += getattr(self, 'response_extra_column', 0)
        # A continuous numeric raster, including provider NoData; the test
        # does not derive values from any INES/model formula.
        values = np.full((height, width), 137.125, dtype=np.float32)
        values[0, 0] = 0
        values[-1, -1] = 246.75
        if getattr(self, 'empty_response', False):
            values.fill(0)
        if getattr(self, 'mosaic_sentinels', False):
            values[0, 1:4] = [-3.0, -3.4028230607370965e38, np.nan]
        path = self.folder / 'response.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), width, height, 1,
            getattr(self, 'response_type', gdal.GDT_Float32),
            options=getattr(self, 'response_options', []))
        crs = osr.SpatialReference(); crs.ImportFromEPSG(25830)
        dataset.SetProjection(crs.ExportToWkt())
        dataset.SetGeoTransform((xmin, 25, 0, ymax, 0, -25))
        dataset.GetRasterBand(1).SetNoDataValue(0)
        dataset.GetRasterBand(1).WriteArray(values)
        dataset = None
        self.responses.append(values)
        content = path.read_bytes()
        self.response_sizes.append(len(content))
        return io.BytesIO(content)

    def test_native_values_units_and_grid_survive_fine_mdt_and_offline_cache(self):
        basin = self.basin()
        progress = []
        path = source.ensure_source(basin, {'source_kind': 'rational'}, progress=progress.append)
        raw = path.read_bytes()
        self.assertEqual(len(self.requests), 1)
        request = self.requests[0]
        self.assertEqual(request['coverageId'], ['INES__FactorR'])
        self.assertEqual(request['format'], ['image/tiff'])
        self.assertEqual(request['geotiff:compression'], ['Deflate'])
        self.assertEqual(request['geotiff:tiling'], ['true'])
        self.assertEqual(request['geotiff:tilewidth'], ['256'])
        self.assertEqual(request['geotiff:tileheight'], ['256'])
        self.assertFalse(any('scale' in key.lower() or 'style' in key.lower() for key in request))
        dataset = gdal.Open(str(path))
        self.assertEqual(dataset.GetRasterBand(1).GetNoDataValue(), 0)
        self.assertEqual(dataset.GetRasterBand(1).GetUnitType(), 'hJ cm m-2 h-1')
        np.testing.assert_array_equal(dataset.ReadAsArray(), self.responses[0])
        self.assertEqual((dataset.GetGeoTransform()[1], dataset.GetGeoTransform()[5]), (25, -25))
        metadata = source.source_metadata(path)
        self.assertEqual(metadata['source_units'], '10²·J·cm·m⁻²·h⁻¹ (media anual)')
        self.assertIn('MITECO', metadata['source_label'])
        self.assertIn('2022', metadata['source_period'])
        self.assertEqual(progress[-1], 100)
        dataset = None
        basin.cell_width = basin.cell_height = 5
        self.server.side_effect = AssertionError('The cached source must work offline')
        self.assertEqual(source.ensure_source(basin), path)
        self.assertEqual(path.read_bytes(), raw)

    def test_source_has_full_native_buffer_and_reprojects_canary_basin(self):
        basin = self.basin(x=350000, y=3130000, epsg=32628)
        window = source._source_window(basin)
        bounds = source._bounds(window)
        src = osr.SpatialReference(); src.ImportFromEPSG(32628)
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        operation = osr.CoordinateTransformation(src, source._reference())
        # Interior and four 1 km buffer extremes must be available to both
        # native and improved-MDT crop paths, without assuming UTM30 metres
        # equal the basin's UTM28 coordinates.
        for x, y in ((350000 - 1000, 3130000), (350200 + 1000, 3130200),
                     (350000, 3130000 - 1000), (350200, 3130200 + 1000)):
            east, north, _ = operation.TransformPoint(x, y)
            self.assertLessEqual(bounds[0], east)
            self.assertGreaterEqual(bounds[2], east)
            self.assertLessEqual(bounds[1], north)
            self.assertGreaterEqual(bounds[3], north)
        path = source.ensure_source(basin)
        dataset = gdal.Open(str(path))
        self.assertEqual(dataset.GetSpatialRef().GetAuthorityCode(None), '25830')
        self.assertEqual(dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_BUFFER_M'), '1000.0')

    def test_cancelled_multitile_source_never_becomes_a_usable_partial_cache(self):
        patch.object(source, '_TILE_SIDE', 64).start()
        calls = []
        with self.assertRaises(InterruptedError):
            source.ensure_source(self.basin(), cancelled=lambda: bool(calls),
                                 progress=lambda value: calls.append(value))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(list((self.folder / 'cache').iterdir()), [])
        self.assertLess(calls[0], 100)

    def test_cancel_limits_and_outside_extent_stop_before_network(self):
        with self.assertRaises(InterruptedError):
            source.ensure_source(self.basin(), cancelled=lambda: True)
        with self.assertRaisesRegex(ValueError, 'fuera'):
            source.ensure_source(self.basin(x=4000000))
        with patch.object(source, 'MAX_SOURCE_CELLS', 4):
            with self.assertRaisesRegex(ValueError, 'ocho millones'):
                source.ensure_source(self.basin())
        self.server.assert_not_called()

    def test_rejects_non_raster_or_oversized_service_response(self):
        for body in (b'<ExceptionReport>offline</ExceptionReport>', b'II*\x00' + b'0' * 50):
            with self.subTest(body=body[:4]):
                self.server.side_effect = lambda *a, **k: io.BytesIO(body)
                with self.assertRaises(ValueError):
                    source._download('https://iepnb.gob.es/geoserver/INES/wcs',
                                     self.folder / 'bad.tif', 20, lambda: False)

    def test_padded_geotiff_from_real_ines_response_fits_without_changing_pixels(self):
        # Reproduced against INES near Palencia: 521 x 637 requested pixels,
        # stored as four uncompressed 512 x 512 blocks, exceed the former
        # requested-pixels-only budget despite being the exact valid subset.
        window = (55221, 7538, 55742, 8175)
        self.response_options = ['TILED=YES', 'BLOCKXSIZE=512', 'BLOCKYSIZE=512']
        with patch.object(source, '_source_window', return_value=window):
            path = source.ensure_source(self.basin())
        self.assertGreater(self.response_sizes[0], 521 * 637 * 8 + 1048576)
        dataset = gdal.Open(str(path))
        self.assertEqual((dataset.RasterXSize, dataset.RasterYSize), (521, 637))
        self.assertEqual(dataset.GetRasterBand(1).DataType, gdal.GDT_Float32)
        self.assertEqual(dataset.GetGeoTransform(), source._transform(window))
        np.testing.assert_array_equal(dataset.ReadAsArray(), self.responses[0])
        source._validate_dataset(dataset, window, cached=True)

    def test_block_budget_still_rejects_an_incorrect_window_and_leaves_no_cache(self):
        self.response_options = ['TILED=YES', 'BLOCKXSIZE=512', 'BLOCKYSIZE=512']
        self.response_extra_column = 1
        with self.assertRaisesRegex(ValueError, 'ventana numérica solicitada'):
            source.ensure_source(self.basin())
        self.assertEqual(list((self.folder / 'cache').iterdir()), [])

    def test_no_classified_raster_can_replace_the_continuous_source(self):
        window = source._source_window(self.basin())
        path = self.folder / 'classes.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), window[2] - window[0],
            window[3] - window[1], 1, gdal.GDT_Byte)
        dataset.SetProjection(source._reference().ExportToWkt())
        dataset.SetGeoTransform(source._transform(window))
        dataset.GetRasterBand(1).SetNoDataValue(0)
        dataset.GetRasterBand(1).Fill(3)
        with self.assertRaisesRegex(ValueError, 'tipo'):
            source._validate_dataset(dataset, window)
        dataset = None

    def test_ui_source_lookup_never_downloads_or_returns_a_previous_basin_subset(self):
        project = SimpleNamespace(mapLayers=lambda: {})
        self.assertEqual(source.source_path({}, project), '')
        path = source.ensure_source(self.basin())
        self.server.reset_mock()
        # A cache existing on disk alone is insufficient to identify a new
        # analysis. The worker must derive its exact source window.
        self.assertEqual(source.source_path({'dem_path': str(path)}, project), '')
        self.server.assert_not_called()

    def test_empty_ocean_byte_tiles_stay_nodata_in_the_float32_cache(self):
        # INES actually returns Byte for a wholly empty mosaic window; it
        # must neither corrupt R type inference nor break coastal buffers.
        self.empty_response = True
        self.response_type = gdal.GDT_Byte
        path = source.ensure_source(self.basin())
        dataset = gdal.Open(str(path))
        self.assertEqual(dataset.GetRasterBand(1).DataType, gdal.GDT_Float32)
        self.assertEqual(dataset.GetRasterBand(1).GetNoDataValue(), 0)
        self.assertFalse(dataset.ReadAsArray().any())

    def test_negative_mosaic_sentinels_are_missing_and_valid_r_is_unchanged(self):
        self.mosaic_sentinels = True
        path = source.ensure_source(self.basin())
        dataset = gdal.Open(str(path))
        values = dataset.ReadAsArray()
        raw = self.responses[0]
        valid = np.isfinite(raw) & (raw > 0)
        np.testing.assert_array_equal(values[valid], raw[valid])
        np.testing.assert_array_equal(values[0, :4], [0, 0, 0, 0])
        self.assertIn('negative', dataset.GetMetadataItem('HIDROCAUMAX_R_SOURCE_NODATA'))


if __name__ == '__main__':
    unittest.main()
