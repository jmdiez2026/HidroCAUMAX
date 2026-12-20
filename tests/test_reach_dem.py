import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import reach_dem


class ReachDemTests(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.root = Path(cache.name)
        self.out = self.root / 'tramo.tif'
        self.line = [(500016, 4600019), (500049, 4600049), (500076, 4600021)]
        self.source = self.root / 'original.tif'
        self.heights = np.arange(400, dtype='float32').reshape(20, 20)

    def terrain(self, step=5, epsg=25830, missing=False):
        ds = gdal.GetDriverByName('GTiff').Create(str(self.source), 20, 20, 1, gdal.GDT_Float32)
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(epsg)
        ds.SetProjection(ref.ExportToWkt())
        ds.SetGeoTransform((500000, step, 0, 4600100, 0, -step))
        band = ds.GetRasterBand(1)
        band.SetScale(.5)
        band.SetOffset(30.)
        band.SetNoDataValue(-9999)
        values = self.heights.copy()
        if missing:
            values[10, 10] = -9999
        band.WriteArray(values)
        band = ds = None

    def test_local_reach_includes_bend_and_margin_preserving_physical_heights(self):
        self.terrain()
        before = self.source.read_bytes()
        progress = []
        output = reach_dem.prepare_dem(self.line, 10, self.out, self.source, progress=progress.append)
        self.assertEqual(output, self.out)
        self.assertEqual(progress[-1], 100)
        self.assertEqual(self.source.read_bytes(), before)
        ds = gdal.Open(str(output))
        self.assertEqual(ds.GetGeoTransform(), (500005, 5, 0, 4600060, 0, -5))
        self.assertEqual(ds.GetSpatialRef().GetAuthorityCode(None), '25830')
        np.testing.assert_array_equal(ds.ReadAsArray(), self.heights[8:19, 1:18]*.5 + 30.)
        ds = None

    def test_rejects_bad_resolution_geographic_crs_gaps_and_missing_coverage(self):
        for options in ({'step':25}, {'epsg':4326}, {'missing':True}):
            with self.subTest(**options):
                self.terrain(**options)
                with self.assertRaises(ValueError):
                    reach_dem.prepare_dem(self.line, 10, self.out, self.source)
                self.assertFalse(self.out.exists())
        self.terrain()
        with self.assertRaises(ValueError):
            reach_dem.prepare_dem(self.line, 25, self.out, self.source)
        self.assertFalse(self.out.exists())

    def test_no_download_for_invalid_or_missing_route(self):
        with patch.object(reach_dem.dem_provider, 'discover_resolutions') as discover:
            for path, margin in (([], 10), ([(1,2)], 10), ([(1,2)]*2, 10),
                                 ([(1,2), (float('nan'),1)], 10), (self.line, 0),
                                 (self.line, float('inf'))):
                with self.assertRaises(ValueError):
                    reach_dem.prepare_dem(path, margin, self.out)
            discover.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_ign_uses_only_native_five_metres_for_selected_reach(self):
        native = SimpleNamespace(available=True, resolution_m=5.)
        def download(option, bounds, crs, destination, **kwargs):
            self.assertIs(option, native)
            self.assertEqual(bounds, (500005, 4600005, 500090, 4600060))
            self.assertEqual(osr.SpatialReference(wkt=crs).GetAuthorityCode(None), '25830')
            self.assertFalse(self.out.exists())
            Path(destination).write_bytes(b'validated by dem_provider')
            return destination
        with patch.object(reach_dem.dem_provider, 'discover_resolutions', return_value=[native]) as discover, \
                patch.object(reach_dem.dem_provider, 'download_dem', side_effect=download):
            self.assertEqual(reach_dem.prepare_dem(self.line, 10, self.out), self.out)
            self.assertEqual(discover.call_args.kwargs['resolutions'], (5.,))
        self.assertTrue(self.out.is_file())

    def test_no_coarser_fallback_or_overwrite(self):
        other = SimpleNamespace(resolution_m=25., available=True)
        with patch.object(reach_dem.dem_provider, 'discover_resolutions', return_value=[other]), \
                patch.object(reach_dem.dem_provider, 'download_dem') as download:
            with self.assertRaises(ValueError):
                reach_dem.prepare_dem(self.line, 10, self.out)
            download.assert_not_called()
        self.out.write_bytes(b'original')
        with self.assertRaises(FileExistsError):
            reach_dem.prepare_dem(self.line, 10, self.out)
        self.assertEqual(self.out.read_bytes(), b'original')

    def test_cancellation_does_not_publish_a_partial_file(self):
        self.terrain()
        progress = []
        with self.assertRaises(InterruptedError):
            reach_dem.prepare_dem(self.line, 10, self.out, self.source,
                                  cancelled=lambda: bool(progress and progress[-1] > 0),
                                  progress=progress.append)
        self.assertEqual(list(self.root.iterdir()), [self.source])
