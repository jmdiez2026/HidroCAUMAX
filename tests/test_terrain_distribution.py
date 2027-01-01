"""Distribution and map lookup share the active native cells."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta.terrain_distribution import distribution, load_raster


class TerrainDistributionTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'producto.tif'
        reference = osr.SpatialReference()
        reference.ImportFromEPSG(25830)
        self.crs = reference.ExportToWkt()

    def read(self, key, values, *, unit='', nodata=-9999, datatype=gdal.GDT_Float32,
             polygon=None, weighted=False):
        rows, cols = len(values), len(values[0])
        dataset = gdal.GetDriverByName('GTiff').Create(str(self.path), cols, rows, 1, datatype)
        dataset.SetProjection(self.crs)
        dataset.SetGeoTransform((350000, 10, 0, 4700000, 0, -20))
        band = dataset.GetRasterBand(1)
        band.SetUnitType(unit)
        band.SetNoDataValue(nodata)
        band.WriteArray(np.asarray(values))
        band = dataset = None
        if polygon is None:
            right, bottom = 350000 + 10 * cols, 4700000 - 20 * rows
            polygon = (f'POLYGON ((350000 4700000, {right} 4700000, {right} {bottom}, '
                       f'350000 {bottom}, 350000 4700000))')
        analysis = SimpleNamespace(
            crs_wkt=self.crs, geometry_wkb=ogr.CreateGeometryFromWkt(polygon).ExportToWkb(),
            cell_width=10, cell_height=20, outlet_x=350005, outlet_y=4699990,
            diagnostics={'terrain_weighting': 'exact_polygon_cell_overlap'} if weighted else {})
        return load_raster(key, self.path, analysis)

    def test_signed_intervals_and_cached_raster(self):
        data = self.read('tpi', [[-2, -1, 0, 1], [2, -9999, np.nan, 0]])
        self.path.unlink()
        self.assertEqual(data.unit, 'm')
        self.assertEqual(data.extent, (350000, 4699960, 350040, 4700000))
        result = distribution(data, 1)
        self.assertAlmostEqual(result.valid_area_km2, .0012)
        self.assertAlmostEqual(sum(row.percent for row in result.rows), 100)
        self.assertEqual(result.class_at(350020, 4700000), 2)
        self.assertEqual(result.class_at(350005, 4699970), 3)
        self.assertEqual(result.class_at(350015, 4699970), -1)
        self.assertIsNone(data.value_at(350040, 4699990))
        np.testing.assert_array_equal(result.class_indices(), [[1, 2, 3, 4], [4, 0, 0, 3]])
        np.testing.assert_array_equal(result.class_indices(2), [[1, 3]])
        self.assertEqual(len(distribution(data, 1e20).rows), 1)
        with self.assertRaisesRegex(ValueError, 'intervalos'):
            distribution(data, 1e-10)
        with self.assertRaises(InterruptedError):
            distribution(data, cancelled=lambda: True)

    def test_terminal_direction_and_absent_codes(self):
        data = self.read('direction', [[0, 1, 128, 255, 3]], datatype=gdal.GDT_Byte, nodata=255)
        result = distribution(data)
        self.assertTrue(result.categorical)
        self.assertEqual([row.code for row in result.rows], [0, 1, 128])
        self.assertIn('Sin salida', result.rows[0].label)
        self.assertIn('Noreste', result.rows[-1].label)
        np.testing.assert_array_equal(result.class_indices(), [[1, 2, 3, 0, 0]])
        self.assertEqual(result.class_at(350025, 4699990), 2)
        forms = distribution(self.read('geomorphons', [[2, 2, 10]], datatype=gdal.GDT_Byte, nodata=255))
        self.assertEqual([row.code for row in forms.rows], [2, 10])
        self.assertIn('Cumbre', forms.rows[0].label)
        self.assertAlmostEqual(forms.rows[0].percent, 200 / 3)

    def test_smoothed_partial_cells_and_slope_units(self):
        polygon = ('POLYGON ((350000 4700000, 350012.5 4700000, 350012.5 4699980, '
                   '350000 4699980, 350000 4700000))')
        data = self.read('slope', [[1, 9, 20]], unit='degree', polygon=polygon, weighted=True)
        self.assertEqual(data.unit, '°')
        result = distribution(data, 5)
        self.assertEqual([row.percent for row in result.rows], [80, 20])
        self.assertAlmostEqual(result.valid_area_km2, .00025)
        plain = self.read('slope', [[1, 9, 20]], unit='%', polygon=polygon)
        self.assertEqual(plain.unit, '%')
        self.assertEqual(plain.maximum, 1)
        self.assertEqual(len(distribution(plain).rows), 1)
        self.assertAlmostEqual(distribution(plain).valid_area_km2, .0002)

    def test_integer_width_and_native_large_count(self):
        data = self.read('accumulation', [[1, 2, 3, 4, 0]], datatype=gdal.GDT_UInt32, nodata=0)
        self.assertEqual([r.label for r in distribution(data, 2).rows], ['1 – 2', '3 – 4'])
        np.testing.assert_array_equal(distribution(data, 1).class_indices(), [[1, 2, 3, 4, 0]])
        large = self.read('accumulation', [[1, 17000001]], datatype=gdal.GDT_UInt32, nodata=0)
        self.assertEqual(large.value_at(350015, 4699990), 17000001)
        self.assertLessEqual(len(distribution(large).rows), 12)

    def test_hillshade_classes_start_at_zero_and_keep_the_final_level(self):
        data = self.read('hillshade', [[0, 1, 5, 10, 255]], datatype=gdal.GDT_Byte, nodata=255)
        result = distribution(data, 5)
        self.assertEqual([row.label for row in result.rows], ['0 – 4', '5 – 9', '10'])
        np.testing.assert_array_equal(result.class_indices(), [[1, 1, 2, 3, 0]])
