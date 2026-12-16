"""Vista 3D terrain must remain independent of the active D8 resolution."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta import view3d_dem as viewer


class Terrain3DTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bounds = (350000, 4617000, 350100, 4617100)
        self.target = self.root / 'VISTA3D' / 'cuenca' / 'MDT_5m.tif'
        self.cache = self.root / 'VISTA3D' / 'cache'
        self.srs = viewer.provider._epsg(25830)
        self.query = SimpleNamespace(dem_path=None)
        self.analysis = SimpleNamespace(cell_width=25.)
        self.progress = []
        # Never inspect the user's QGIS cache or make network requests in unit tests.
        self.enterContext(patch.object(viewer.tempfile, 'gettempdir', return_value=tmp.name))
        self.discover = self.enterContext(patch.object(viewer.provider, 'discover_resolutions',
                                                       return_value=[]))
        self.download = self.enterContext(patch.object(viewer.provider, 'download_dem',
                                                       side_effect=AssertionError('unexpected download')))

    def prepare(self, **kwargs):
        return viewer.prepare_dem(self.target, self.analysis, self.query, self.bounds,
                                  cache_dir=self.cache, progress=self.progress.append, **kwargs)

    def make_dem(self, name='test.tif', *, step=5, origin=(349500, 4617600),
                 size=220, epsg=25830, gap=None, mask=False, official=False,
                 declared=None, scale=None):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        raster = gdal.GetDriverByName('GTiff').Create(str(path), size, size, 1, gdal.GDT_Float32)
        raster.SetProjection(viewer.provider._epsg(epsg).ExportToWkt())
        raster.SetGeoTransform((origin[0], step, 0, origin[1], 0, -step))
        if official:
            raster.SetMetadataItem('MDT_PROVIDER', viewer.provider.PROVIDER)
            raster.SetMetadataItem('MDT_COLLECTION', 'EL.ElevationGridCoverage_25830_5_PB')
        raster.SetMetadataItem('MDT_NATIVE_RESOLUTION_M', str(declared or step))
        band = raster.GetRasterBand(1)
        if scale:
            band.SetScale(scale)
            band.SetOffset(30.)
        data = np.arange(size**2, dtype=np.float32).reshape(size, size) / 100
        if gap is not None:
            if mask:
                band.CreateMaskBand(gdal.GMF_PER_DATASET)
                valid = np.full(data.shape, 255, dtype=np.uint8)
                valid[gap] = 0
                band.GetMaskBand().WriteArray(valid)
            else:
                band.SetNoDataValue(-9999.)
                data[gap] = -9999.
        band.WriteArray(data)
        band = raster = None
        return path

    def test_offline_with_no_dem_never_opens_the_catalogue(self):
        with self.assertRaisesRegex(ConnectionError, 'sin conexión'):
            self.prepare(online=False)
        self.discover.assert_not_called()
        self.download.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_project_variant_preserves_real_5m_when_active_dem_is_coarser(self):
        self.query.dem_path = self.make_dem('mdt25.tif', step=25)
        source = self.make_dem('nativo 5 m.tif', origin=(349000, 4618100), size=420)
        original = source.read_bytes()
        path = self.prepare(candidates=(str(source) + '|layerid=0',))
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(self.progress[-1], 100)
        self.assertEqual(self.analysis.cell_width, 25.)
        self.assertEqual(self.query.dem_path.name, 'mdt25.tif')
        self.assertEqual(path, self.target)
        out = gdal.Open(str(path))
        self.assertEqual(out.GetGeoTransform(), (349500, 5, 0, 4617600, 0, -5))
        self.assertTrue(out.GetSpatialRef().IsSame(self.srs))
        src = gdal.Open(str(source))
        np.testing.assert_array_equal(out.ReadAsArray(), src.ReadAsArray(100, 100, 220, 220))
        src = out = None
        self.assertEqual(original, source.read_bytes())
        self.assertFalse(self.cache.exists())  # Private terrain never shared between projects.
        self.discover.assert_not_called()

    def test_all_official_cached_data_are_independent_copies(self):
        source = self.make_dem('HidroCAUMAX/dem_variants/prev/resolution_5/extent_0/mdt.tif',
                               official=True)
        first = self.prepare()
        self.assertTrue(list(self.cache.glob('MDT05_*.tif')))
        source.unlink()
        self.target = self.root/'second.tif'
        second = self.prepare()
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertFalse(first.samefile(second))
        self.discover.assert_not_called()

    def test_coarse_fake_wrong_crs_incomplete_and_untrusted_cache_rejected(self):
        self.make_dem('VISTA3D/cache/MDT05_user.tif')
        for options in (dict(step=25), dict(step=2), dict(declared=25),
                        dict(epsg=25829), dict(origin=(350025, 4617095)),
                        dict(gap=(105, 105)), dict(gap=(105, 105), mask=True)):
            with self.subTest(**options):
                self.query.dem_path = self.make_dem(**options)
                with self.assertRaisesRegex(ValueError, 'MDT nativo de 5 m'):
                    self.prepare()
                self.assertFalse(self.target.exists())

    def test_signed_nodata_in_optional_margin_preserves_native_interior(self):
        self.query.dem_path = self.make_dem(gap=(0, 0), scale=.1, epsg=3042)
        out = gdal.Open(str(self.prepare()))
        self.assertEqual(out.GetGeoTransform(), (350000, 5, 0, 4617100, 0, -5))
        self.assertEqual((out.RasterXSize, out.RasterYSize), (20, 20))
        self.assertTrue(out.GetSpatialRef().IsSame(self.srs))
        self.assertAlmostEqual(out.ReadAsArray()[0, 0], 52.1)
        self.discover.assert_not_called()

    def test_discover_and_download_only_5m_reuse_offline(self):
        option = SimpleNamespace(resolution_m=5, available=True)
        self.discover.return_value = [SimpleNamespace(resolution_m=25, available=True), option]

        def download(selected, bounds, wkt, destination, cancelled, progress):
            self.assertIs(selected, option)
            self.assertEqual(bounds, (349500, 4616500, 350600, 4617600))
            self.assertTrue(viewer.provider._reference(wkt).IsSame(self.srs))
            self.assertFalse(cancelled())
            return self.make_dem(destination, official=True)

        self.download.side_effect = download
        self.prepare()
        self.target = self.root/'second.tif'
        self.prepare()
        self.assertEqual(self.discover.call_count, 1)
        self.assertEqual(self.download.call_count, 1)

    def test_no_write_on_cancellation_or_if_output_already_exists(self):
        self.query.dem_path = self.make_dem()
        with self.assertRaises(InterruptedError):
            self.prepare(cancelled=lambda: bool(self.progress and self.progress[-1] >= 99))
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.target.parent.iterdir()), [])
        self.target.write_bytes(b'original')
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertEqual(self.target.read_bytes(), b'original')

    def test_grid_size_and_finite_bounds_checked_before_network(self):
        for bounds in ((0, 0, 40965, 50), (0, 0, 25000, 25000), (0, 0, 0, 20),
                       (350000, float('nan'), 350100, 4617100)):
            self.bounds = bounds
            with self.assertRaises(ValueError):
                self.prepare()
        self.assertEqual(viewer._window((0, 0, 40960, 10)), ((0, -2, 8192, 2), 0))
        self.discover.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_native_25_m_selected_without_upsampling(self):
        self.query.dem_path = self.make_dem('mdt25.tif', step=25, origin=(349500, 4617600), size=44, declared=25)
        path = self.prepare(step=25, online=False)
        ds = gdal.Open(str(path))
        self.assertEqual(ds.GetGeoTransform()[1::4], (25., -25.))
        self.assertEqual(ds.GetMetadataItem('MDT_NATIVE_RESOLUTION_M'), '25')
        self.download.assert_not_called()
        self.assertIsNotNone(viewer._window((0, 0, 100000, 100000), step=25))
        with self.assertRaises(ValueError):
            viewer._window((0, 0, 100000, 100000), step=5)
