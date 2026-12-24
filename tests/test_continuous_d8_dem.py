import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta import continuous_d8_dem as dem
from caumax_consulta.dem_provider import NODATA, _epsg


class ContinuousD8DemTests(unittest.TestCase):
    def fixture(self):
        mask = np.zeros((12, 20), dtype=np.uint8)
        mask[4, 4] = mask[5, 5] = 1
        return SimpleNamespace(mask=mask, transform=(3_899_800., 25., 0., 2_400_000., 0., -25.),
                               crs_wkt=_epsg(3035).ExportToWkt())

    def test_reads_only_the_basin_and_one_cell_halo_from_the_needed_tile(self):
        basin = self.fixture()
        elevation = 527.5
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(dem, '_open_tile', return_value=object()) as opened, \
             patch.object(dem, '_sample_tile', side_effect=lambda _, xy, cancelled: np.full(len(xy), elevation)):
            path = Path(temporary)/'recorte.tif'
            seen = []
            self.assertEqual(dem.download_basin_dem(basin, path, progress=seen.append), path)
            dataset = gdal.Open(str(path))
            self.assertEqual(dataset.GetGeoTransform(), basin.transform)
            cells = dataset.ReadAsArray()
            self.assertEqual(dataset.GetMetadataItem('MDT_SOURCE_RESOLUTION_M'), '25')
            self.assertIn('10 m bilinear grid', dataset.GetMetadataItem('MDT_DISTRIBUTION_GRID'))
            dataset = None
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(opened.call_args.args[:2], (2_900_000, 2_500_000))
        expected = np.full(basin.mask.shape, NODATA)
        expected[3:6, 3:6] = expected[4:7, 4:7] = elevation
        np.testing.assert_array_equal(cells, expected)
        self.assertEqual((seen[0], seen[-1]), (0, 100))

    def test_source_data_nodata_is_not_filled(self):
        dataset = gdal.GetDriverByName('MEM').Create('', 3, 3, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((0, 10, 0, 30, 0, -10))
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-32768)
        band.WriteArray(np.array([[100, 101, 102], [103, -32768, 105], [106, 107, 108]], dtype=np.float32))
        with self.assertRaisesRegex(ValueError, 'cotas ausentes'):
            dem._sample_tile(dataset, np.array([[5., 25.], [15., 15.]]), lambda: False)
        values = dem._sample_tile(dataset, np.array([[15., 25.], [25., 5.]]), lambda: False)
        np.testing.assert_array_equal(values, [101., 108.])

    def test_native_five_metres_requests_only_required_windows_and_ignores_voids_away(self):
        basin = self.fixture()
        basin.crs_wkt = _epsg(25830).ExportToWkt()
        basin.transform = (850_000.42, 5., 0., 4_655_250.96, 0., -5.)
        basin.outlet = SimpleNamespace(x=850_022.92, y=4_655_228.46)
        option = SimpleNamespace(resolution_m=5., available=True, url='coverage', metadata_url='catalogue',
                                 collection_id='EL.ElevationGridCoverage_25830_5_PB')

        def download(source, bounds, wkt, destination, **kwargs):
            west, south, east, north = bounds
            dataset = gdal.GetDriverByName('GTiff').Create(str(destination), 4, 4, 1, gdal.GDT_Float32)
            dataset.SetGeoTransform((west, 5, 0, north, 0, -5))
            dataset.SetProjection(wkt)
            band = dataset.GetRasterBand(1)
            band.SetNoDataValue(NODATA)
            cells = np.full((4, 4), 123, dtype=np.float32)
            cells[0, 3] = cells[3, 0] = NODATA
            band.WriteArray(cells)
            band = dataset = None
            return destination

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(dem, 'discover_resolutions', return_value=[option]) as discover, \
             patch.object(dem, '_open_tile') as european_source, \
             patch.object(dem, 'download_dem', side_effect=download) as native_source:
            path = Path(temporary)/'recorte.tif'
            dem.download_basin_dem(basin, path)
            raster = gdal.Open(str(path))
            values = raster.ReadAsArray()
            self.assertEqual(raster.GetGeoTransform(), basin.transform)
            self.assertEqual(raster.GetMetadataItem('MDT_PROVIDER'), dem.PROVIDER_5)
            self.assertEqual(raster.GetMetadataItem('MDT_SOURCE_RESOLUTION_M'), '5')
            raster = None
        self.assertEqual(discover.call_args.kwargs['resolutions'], (5.,))
        european_source.assert_not_called()
        native_source.assert_called_once()
        np.testing.assert_allclose(native_source.call_args.args[1],
                                   (850_015.42, 4_655_215.96, 850_035.42, 4_655_235.96))
        self.assertTrue(native_source.call_args.kwargs['allow_partial'])
        self.assertEqual(np.count_nonzero(values != NODATA), 14)

    def test_unavailable_native_five_metres_does_not_enlarge_eudem_cells(self):
        basin = self.fixture()
        basin.transform = (850_000., 5., 0., 4_655_250., 0., -5.)
        basin.outlet = SimpleNamespace(x=850_022., y=4_655_228.)
        with patch.object(dem, 'discover_resolutions', return_value=[]), \
             patch.object(dem, '_open_tile') as european_source:
            with self.assertRaisesRegex(ValueError, 'MDT05 nativo'):
                dem.download_basin_dem(basin, Path('recorte.tif'))
            european_source.assert_not_called()

    def test_requires_halo_and_keeps_previous_file_on_failure(self):
        basin = self.fixture()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)/'recorte.tif'
            path.write_bytes(b'original')
            with patch.object(dem, '_open_tile', side_effect=ValueError('fallo de descarga')) as opened:
                with self.assertRaisesRegex(ValueError, 'fallo de descarga'):
                    dem.download_basin_dem(basin, path)
                self.assertEqual(path.read_bytes(), b'original')
                basin.mask[0, 4] = 1
                with self.assertRaisesRegex(ValueError, 'borde exterior'):
                    dem.download_basin_dem(basin, path)
                self.assertEqual(opened.call_count, 1)

    def test_cancelled_before_opening_a_source(self):
        with patch.object(dem, '_open_tile') as opened:
            with self.assertRaises(InterruptedError):
                dem.download_basin_dem(self.fixture(), Path('recorte.tif'), cancelled=lambda: True)
            opened.assert_not_called()
