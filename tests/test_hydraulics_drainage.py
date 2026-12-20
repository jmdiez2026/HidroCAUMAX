from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta import taudem_runtime
from caumax_consulta.hydraulics import drainage


class DrainageTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / 'Red hidráulica'
        self.out.mkdir()
        self.reference = osr.SpatialReference()
        self.reference.ImportFromEPSG(25830)
        self.steps = []

    def raster(self, data, kind=gdal.GDT_Byte, nodata=255):
        path = self.root / 'entrada.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(
            str(path), data.shape[1], data.shape[0], 1, kind)
        dataset.SetGeoTransform((360000, 10, 0, 4600000, 0, -10))
        dataset.SetProjection(self.reference.ExportToWkt())
        dataset.GetRasterBand(1).SetNoDataValue(nodata)
        dataset.GetRasterBand(1).WriteArray(data)
        dataset = None
        return str(path)

    def generate(self, directions, cancelled=lambda: False):
        # Keep the actual topological accumulation, CRS, mask and file writer.
        product = SimpleNamespace(caumax_d8_path=self.raster(directions))
        with patch.object(drainage.taudem_engine, 'prepare_d8', return_value=product):
            return drainage.generate('mdt.tif', str(self.out), cancelled, self.steps.append)

    def test_downstream_links_at_confluence_and_disconnected_sector(self):
        d8 = np.full((5, 1004), 255, dtype=np.uint8)
        d8[0, :1000] = d8[2, :1000] = 1
        d8[0, 1000], d8[2, 1000] = 2, 128
        d8[1, 1001:] = [1, 1, 0]
        d8[4, :] = 16  # Independent channel going west out of the grid.
        source = ogr.Open(self.generate(d8))
        layer = source.GetLayer()
        self.assertTrue(layer.GetSpatialRef().IsSame(self.reference))
        self.assertEqual(layer.GetFeatureCount(), 4)
        reaches = {}
        for feature in layer:
            line = feature.GetGeometryRef()
            points = line.GetPoints()
            reaches[points[0]] = points[-1], feature['cel_ini'], feature['cel_fin']
            self.assertAlmostEqual(feature['area_km2'], feature['cel_fin'] * 0.0001)
            self.assertAlmostEqual(feature['long_m'], line.Length())
        layer = source = None
        join = (370015., 4599985.)
        for y in (4599995., 4599975.):
            self.assertEqual(reaches[(369995., y)], (join, 1000, 2003))
        self.assertEqual(reaches[join], ((370035., 4599985.), 2003, 2005))
        self.assertEqual(reaches[(360045., 4599955.)], ((360005., 4599955.), 1000, 1004))
        self.assertEqual(self.steps, sorted(self.steps))
        self.assertEqual((self.steps[0], self.steps[-1]), (0, 100))

    def test_no_spurious_segment_across_nodata_or_grid_edge(self):
        d8 = np.ones((2, 1001), dtype=np.uint8)
        d8[0, 1000] = 255
        d8[1, 0] = 255
        with self.assertRaisesRegex(ValueError, '1000 celdas'):
            self.generate(d8)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_cancellation_leaves_no_shapefile_components(self):
        d8 = np.ones((1, 1010), dtype=np.uint8)
        with self.assertRaises(InterruptedError):
            self.generate(d8, lambda: bool(self.steps) and self.steps[-1] >= 78)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_cycle_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'ciclo'):
            self.generate(np.array([[1, 16]], dtype=np.uint8))
        self.assertEqual(list(self.out.iterdir()), [])

    @unittest.skipUnless(taudem_runtime._windows_x64() and
                         (Path(taudem_runtime.__file__).parent / 'vendor' /
                          taudem_runtime.BUNDLE_NAME).is_file(), 'Requiere TauDEM integrado')
    def test_native_taudem_valley_drainage(self):
        y, x = np.indices((70, 70))
        valley = 500 + 4 * np.abs(x - 35) - y
        dem = self.raster(valley, gdal.GDT_Float32, -9999)
        with patch.object(taudem_runtime, '_default_cache', return_value=self.root / 'motor'):
            path = drainage.generate(dem, str(self.out), lambda: False, self.steps.append)
        dataset = ogr.Open(path)
        layer = dataset.GetLayer()
        self.assertGreater(layer.GetFeatureCount(), 0)
        for feature in layer:
            start, *_, end = feature.GetGeometryRef().GetPoints()
            self.assertGreater(start[1], end[1])
            self.assertGreaterEqual(feature['cel_ini'], 1000)
            self.assertGreater(feature['cel_fin'], feature['cel_ini'])
        layer = dataset = None
