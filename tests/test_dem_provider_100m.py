"""Use real GeoTIFF tiles to check the MDT25 → 100 m provider offline."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import gdal

from caumax_consulta import dem_provider as provider


class DerivedTerrainTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.crs = provider._epsg(25830)
        self.wkt = self.crs.ExportToWkt()
        collection = 'EL.ElevationGridCoverage_25830_25_PB'
        self.native = provider.ResolutionOption(
            25., 'MDT25', provider.PROVIDER, provider.API_BASE + '/collections/' + collection + '/coverage',
            collection, self.wkt, True, 'Verificado', provider.CNIG_CATALOGUE_URL)
        self.option = provider.derive_100m(self.native)
        self.bounds = (350009, 4699806, 350297, 4699998)
        self.target = self.folder / 'mdt100.tif'
        self.tiles = []
        self.step = 25
        self.gap = False

    def serve(self, url, path, cancelled, progress):
        self.assertIn('_25_PB/coverage?', url)
        bounds = parse_qs(urlsplit(url).query)['bbox'][0]
        left, bottom, right, top = map(float, bounds.split(','))
        width, height = round((right - left) / self.step), round((top - bottom) / self.step)
        self.tiles.append((width, height))
        ds = gdal.GetDriverByName('GTiff').Create(str(path), width, height, 1, gdal.GDT_Float32)
        ds.SetProjection(self.wkt)
        ds.SetGeoTransform((left, self.step, 0, top, 0, -self.step))
        y, x = np.indices((height, width))
        values = (y + (4700000 - top) / self.step) * 12 + x + (left - 350000) / self.step
        if self.gap:
            values[1, 1] = provider.NODATA
        ds.GetRasterBand(1).SetNoDataValue(provider.NODATA)
        ds.GetRasterBand(1).WriteArray(values)
        ds = None
        progress(1.)

    def test_exact_means_across_tile_seams_and_cached_source(self):
        progress = []
        with patch.object(provider, '_fetch_tiff', self.serve), patch.object(provider, 'TILE_PIXELS', 8):
            provider.download_dem(self.option, self.bounds, self.wkt, self.target, progress=progress.append)
            self.assertEqual(self.tiles, [(10, 10), (6, 10)])  # one-cell halo
            reused = provider.download_dem(self.option, self.bounds, self.wkt, self.folder / 'cached.tif')
            self.assertEqual(len(self.tiles), 2)
        self.assertEqual(reused.read_bytes(), self.target.read_bytes())
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 100)
        ds = gdal.Open(str(self.target))
        self.assertTrue(ds.GetSpatialRef().IsSame(self.crs))
        self.assertEqual(ds.GetGeoTransform(), (350000, 100, 0, 4700000, 0, -100))
        self.assertEqual(ds.GetRasterBand(1).GetNoDataValue(), provider.NODATA)
        np.testing.assert_array_equal(ds.ReadAsArray(), [[19.5, 23.5, 27.5], [67.5, 71.5, 75.5]])
        self.assertEqual(ds.GetMetadataItem('MDT_NATIVE_RESOLUTION_M'), '25.0')
        self.assertEqual(ds.GetMetadataItem('MDT_OUTPUT_RESOLUTION_M'), '100.0')
        self.assertEqual(ds.GetMetadataItem('MDT_COLLECTION'), self.native.collection_id)
        self.assertIn('mean_4x4', ds.GetMetadataItem('MDT_AGGREGATION'))
        ds = None

    def test_one_missing_cell_or_incorrect_source_preserves_previous_file(self):
        self.target.write_bytes(b'previous result')
        with patch.object(provider, '_fetch_tiff', self.serve):
            self.gap = True
            with self.assertRaisesRegex(ValueError, 'NoData'):
                provider.download_dem(self.option, self.bounds, self.wkt, self.target)
            self.gap = False
            self.step = 100
            with self.assertRaisesRegex(ValueError, 'resolución'):
                provider.download_dem(self.option, self.bounds, self.wkt, self.target)
        self.assertEqual(self.target.read_bytes(), b'previous result')

    def test_cancellation_between_tiles_removes_partial_output(self):
        with patch.object(provider, '_fetch_tiff', self.serve), patch.object(provider, 'TILE_PIXELS', 8):
            with self.assertRaises(InterruptedError):
                provider.download_dem(self.option, self.bounds, self.wkt, self.target,
                                      cancelled=lambda: bool(self.tiles))
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.folder.iterdir()))

    def test_option_never_mistaken_for_a_native_collection(self):
        self.assertNotIn(100., provider.TARGET_RESOLUTIONS)
        self.assertEqual(self.option.resolution_m, 100.)
        self.assertIn('MDT25', self.option.title)
        self.assertFalse(provider.derive_100m(replace(self.native, available=False)).available)
        with self.assertRaises(ValueError):
            provider.derive_100m(replace(self.native, resolution_m=200.))
        fake = replace(self.option, collection_id='EL.ElevationGridCoverage_25830_100_PB')
        with patch.object(provider, '_fetch_tiff') as download:
            with self.assertRaises(ValueError):
                provider.download_dem(fake, self.bounds, self.wkt, self.target)
            download.assert_not_called()

    def test_project_mdt25_can_be_used_offline_without_modifying_it(self):
        source = self.folder / 'original.tif'
        self.serve(self.native.url + '?bbox=349975,4699775,350325,4700025', source,
                   lambda: False, lambda _: None)
        original = source.read_bytes()
        option = provider.derive_100m(replace(self.native, url='', collection_id=''), local_path=source)
        with patch.object(provider, '_fetch_tiff') as download:
            provider.download_dem(option, self.bounds, self.wkt, self.target)
            ds = gdal.Open(str(self.target))
            np.testing.assert_array_equal(ds.ReadAsArray(), [[19.5, 23.5, 27.5], [67.5, 71.5, 75.5]])
            self.assertEqual(ds.GetMetadataItem('MDT_SOURCE_FILE'), source.name)
            self.assertEqual(ds.GetMetadataItem('MDT_DOWNLOAD_TILES'), '0')
            ds = None
            with self.assertRaisesRegex(ValueError, 'Actualiza'):
                provider.download_dem(option, (349900, 4699800, 350300, 4700000), self.wkt, self.target)
            with self.assertRaisesRegex(ValueError, 'destino distinto'):
                provider.download_dem(option, self.bounds, self.wkt, source)
            download.assert_not_called()
        self.assertEqual(source.read_bytes(), original)

    def test_remote_fallback_when_project_grid_is_too_small(self):
        source = self.folder / 'small.tif'
        self.serve(self.native.url + '?bbox=350000,4699900,350100,4700000', source,
                   lambda: False, lambda _: None)
        self.tiles.clear()
        option = provider.derive_100m(self.native, local_path=source)
        with patch.object(provider, '_fetch_tiff', self.serve):
            provider.download_dem(option, self.bounds, self.wkt, self.target)
        self.assertEqual(self.tiles, [(14, 10)])
        ds = gdal.Open(str(self.target))
        self.assertEqual(ds.GetMetadataItem('MDT_SOURCE_URL'), self.native.url)
        ds = None
