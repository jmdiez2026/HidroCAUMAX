"""The continuous network must cross tiles without reading the whole source."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import continuous_d8_grid as grid
from caumax_consulta.basin import _visit_upstream


class ContinuousD8Tests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(3035)

    def raster(self, values, *, step=25):
        rows, cols = values.shape
        raster = gdal.GetDriverByName('GTiff').Create(
            str(self.folder / 'source.tif'), cols, rows, 1, gdal.GDT_Byte,
            options=['TILED=YES', 'BLOCKXSIZE=128', 'BLOCKYSIZE=128'])
        raster.SetProjection(self.crs.ExportToWkt())
        raster.SetGeoTransform((0, step, 0, 100000, 0, -step))
        raster.GetRasterBand(1).SetNoDataValue(255)
        raster.GetRasterBand(1).WriteArray(values)
        return raster

    @staticmethod
    def point(row, col, step=25):
        return col * step + 1., 100000 - row * step - 1.

    def test_exact_outlet_and_tributaries_cross_source_tiles(self):
        values = np.zeros((1024, 1024), dtype=np.uint8)
        values[80:300, 127] = 4  # Main stem flows south across two tile seams.
        values[170, 128:309] = 16  # Tributary enters the stem across its tile seam.
        values[180, 90:127] = 1
        values[179, 89] = 2
        values[301:310, 127] = 4  # Downstream of the closure. Not contributing.
        values[80:300, 75] = 4  # A separate neighbouring drainage.
        source = self.raster(values)
        progress = []
        with patch.object(grid, '_read', wraps=grid._read) as read:
            branch = grid.trace_basin(source, *self.point(300, 127), progress=progress.append)
        self.assertEqual(branch.cell_count, 440)
        self.assertEqual(branch.cell_count, int(branch.mask.sum()))
        self.assertEqual(branch.window, (88, 79, 222, 223))
        self.assertEqual(branch.transform, (88 * 25, 25, 0, 100000 - 79 * 25, 0, -25))
        self.assertEqual((branch.outlet.row, branch.outlet.col), (300, 127))
        self.assertEqual(progress, [0, 440])
        self.assertLess(read.call_count, 15)
        self.assertTrue(all(call.args[3:] == (128, 128) for call in read.call_args_list))
        self.assertEqual(branch.directions[221, 39], 0)
        self.assertEqual(branch.directions[222, 39], 255)

        x, y = self.point(300, 127)
        expected = _visit_upstream(source.GetRasterBand(1), 300, 127, lambda: False, lambda _: None)
        np.testing.assert_array_equal(branch.mask[1:-1, 1:-1], expected[0])
        np.testing.assert_array_equal(branch.directions[branch.mask == 0], 255)
        self.assertEqual(branch.outlet.x, x + 11.5)
        self.assertEqual(branch.outlet.y, y - 11.5)

    def test_accepts_a_source_providing_only_the_gdal_reader_interface(self):
        values = np.zeros((256, 256), dtype=np.int32)
        values[60:160, 130] = 4
        windows = []

        def read(x, y, width, height):
            windows.append((x, y, width, height))
            return values[y:y+height, x:x+width]

        band = SimpleNamespace(XSize=256, YSize=256, GetBlockSize=lambda: (64, 64),
            GetNoDataValue=lambda: -9999, GetMaskFlags=lambda: gdal.GMF_NODATA, ReadAsArray=read)
        source = SimpleNamespace(RasterCount=1, RasterXSize=256, RasterYSize=256,
            GetGeoTransform=lambda **kwargs: (0, 25, 0, 100000, 0, -25),
            GetProjectionRef=self.crs.ExportToWkt, GetRasterBand=lambda _: band)
        basin = grid.trace_basin(source, *self.point(160, 130))
        self.assertEqual(basin.cell_count, 101)
        self.assertEqual(len(windows), 3)
        self.assertEqual(set(windows), {(128, y, 64, 64) for y in (0, 64, 128)})

    def test_headwater_has_no_minimum_area(self):
        with self.subTest('single valid sink'):
            source = self.raster(np.zeros((12, 12), dtype=np.uint8))
            branch = grid.trace_basin(source, *self.point(6, 6))
            self.assertEqual(branch.cell_count, 1)
            self.assertEqual(branch.window, (5, 5, 3, 3))
            self.assertFalse(branch.adjacent_nodata)

    def test_missing_directions_reject_the_outlet_and_any_possible_hidden_inflow(self):
        values = np.zeros((12, 12), dtype=np.uint8)
        values[3, 6] = 4
        values[2, 6] = 255
        values[7, 7] = 255
        source = self.raster(values)
        with self.assertRaisesRegex(ValueError, 'cierre.*NoData'):
            grid.trace_basin(source, *self.point(7, 7))
        with self.assertRaisesRegex(ValueError, 'sin cobertura'):
            grid.trace_basin(source, *self.point(4, 6))
        branch = grid.trace_basin(source, *self.point(4, 6), reject_adjacent_nodata=False)
        self.assertTrue(branch.adjacent_nodata)
        self.assertEqual(branch.cell_count, 2)

    def test_rejects_reachable_cycle_raster_edge_and_oversized_crop(self):
        values = np.zeros((12, 12), dtype=np.uint8)
        values[5, 4], values[5, 5] = 1, 16
        values[0:4, 7] = 4
        values[6:10, 7] = 4
        source = self.raster(values)
        with self.assertRaisesRegex(ValueError, 'ciclo'):
            grid.trace_basin(source, *self.point(5, 4))
        with self.assertRaisesRegex(ValueError, 'límite de la red'):
            grid.trace_basin(source, *self.point(4, 7))
        with self.assertRaisesRegex(ValueError, 'supera el límite'):
            grid.trace_basin(source, *self.point(10, 7), max_window_cells=9)

    def test_recodes_and_exports_aligned_directions_atomically(self):
        values = np.zeros((12, 12), dtype=np.uint8)
        values[5, 5], values[7, 5] = 7, 3  # TauDEM from north and south.
        source = self.raster(values)
        branch = grid.trace_basin(source, *self.point(6, 5), encoding='taudem')
        path = self.folder / 'crop.tif'
        self.assertEqual(grid.write_directions(path, branch, metadata={'SOURCE': 'test'}), path)
        output = gdal.Open(str(path))
        self.assertEqual(output.GetRasterBand(1).GetNoDataValue(), 255)
        self.assertEqual(output.GetGeoTransform(), branch.transform)
        self.assertEqual(output.GetMetadataItem('SOURCE'), 'test')
        np.testing.assert_array_equal(output.ReadAsArray()[:, 1], [255, 4, 0, 64, 255])
        output = None
        original = path.read_bytes()
        with self.assertRaises(InterruptedError):
            grid.write_directions(path, branch, cancelled=lambda: True)
        self.assertEqual(path.read_bytes(), original)

    def test_native_five_meter_crop_keeps_the_source_grid_and_halo(self):
        values = np.zeros((12, 12), dtype=np.uint8)
        values[3:7, 5] = 4
        source = self.raster(values, step=5)
        branch = grid.trace_basin(source, *self.point(7, 5, step=5), expected_step=5)
        self.assertEqual(branch.cell_count, 5)
        self.assertEqual(branch.window, (4, 2, 3, 7))
        self.assertEqual(branch.transform, (20, 5, 0, 99990, 0, -5))
        self.assertEqual((branch.outlet.x, branch.outlet.y), (27.5, 99962.5))
        self.assertEqual((branch.outlet.width, branch.outlet.height), (5, 5))
        np.testing.assert_array_equal(branch.directions[:, 1], [255, 4, 4, 4, 4, 0, 255])
        with self.assertRaisesRegex(ValueError, '25 × 25'):
            grid.trace_basin(source, *self.point(7, 5, step=5), expected_step=25)

    def test_enforced_resolution_rejects_mismatched_and_rectangular_grids(self):
        source = self.raster(np.zeros((12, 12), dtype=np.uint8))
        with self.assertRaisesRegex(ValueError, '5 × 5'):
            grid.trace_basin(source, *self.point(6, 6), expected_step=5)
        source.SetGeoTransform((0, 5, 0, 100000, 0, -25))
        with self.assertRaisesRegex(ValueError, '5 × 5 m o 25 × 25'):
            grid.trace_basin(source, *self.point(6, 6, step=5))

    def test_cancellation_and_resolution(self):
        source = self.raster(np.zeros((12, 12), dtype=np.uint8), step=30)
        with self.assertRaisesRegex(ValueError, '25 × 25'):
            grid.trace_basin(source, *self.point(6, 6))
        with self.assertRaises(InterruptedError):
            grid.trace_basin(source, *self.point(6, 6), cancelled=lambda: True)


if __name__ == '__main__':
    unittest.main()
