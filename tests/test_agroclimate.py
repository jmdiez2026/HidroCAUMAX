from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta.agroclimate import (
    ClimateClass, climate_bounds, clip_agroclimate_raster, clip_agroclimate_source,
    read_climate_edit_grid, save_agroclimate_edit, summarize_agroclimate_raster,
)


class AgroclimateTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.reference = osr.SpatialReference()
        self.reference.ImportFromEPSG(25830)
        self.crs_wkt = self.reference.ExportToWkt()
        self.transform = (500000, 10, 0, 4700000, 0, -10)

    @staticmethod
    def rectangle(x0, y0, x1, y1):
        geometry = ogr.CreateGeometryFromWkt(
            f'POLYGON (({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0}))')
        return bytes(geometry.ExportToWkb())

    def raster(self, values, *, scale=None, offset=None, nodata=None):
        path = self.root / 'fuente.tif'
        array = np.asarray(values, dtype=np.int16)
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), array.shape[1], array.shape[0],
                                                        1, gdal.GDT_Int16)
        dataset.SetGeoTransform(self.transform)
        dataset.SetProjection(self.crs_wkt)
        band = dataset.GetRasterBand(1)
        if scale is not None:
            band.SetScale(scale)
        if offset is not None:
            band.SetOffset(offset)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        band.WriteArray(array)
        band = dataset = None
        return path

    def source(self, values, classes):
        return SimpleNamespace(values=np.asarray(values, dtype=float), classes=classes,
            transform=self.transform, crs_wkt=self.crs_wkt, provenance='MAPA · ensayo')

    def test_numeric_weights_negative_values_native_grid_and_valid_count(self):
        source = self.raster([[0, -32768, 3], [8, 10, 12]], scale=2, offset=-4, nodata=-32768)
        geometry = self.rectangle(500005, 4699992, 500028, 4700000)
        output = clip_agroclimate_raster(source, geometry, self.crs_wkt,
            self.root/'temperatura.tif', unit='°C')
        stats = output.statistics
        self.assertEqual(stats.unit, '°C')
        self.assertEqual(stats.pixel_count, 2)
        self.assertAlmostEqual(stats.coverage_percent, 100 * 13 / 23)
        self.assertAlmostEqual(stats.mean, (-4 * 5 + 2 * 8) / 13)
        self.assertEqual((stats.minimum, stats.maximum), (-4, 2))
        raster = gdal.Open(str(output.path))
        self.assertEqual(raster.GetGeoTransform(), self.transform)
        np.testing.assert_array_equal(raster.ReadAsArray(), [[-4., np.nan, 2.]])
        self.assertEqual(summarize_agroclimate_raster(output.path, geometry, self.crs_wkt), stats)

    def test_nominal_dominance_uses_area_and_has_no_mean(self):
        source = self.source([[1, 2, 1]], [ClimateClass(1, 'Verano corto'), ClimateClass(2, 'Verano cálido')])
        geometry = self.rectangle(500006, 4699990, 500024, 4700000)
        crop = clip_agroclimate_source(source, geometry, self.crs_wkt,
            self.root/'verano.tif', kind='categorical')
        self.assertIsNone(crop.statistics.mean)
        self.assertEqual(crop.statistics.dominant_label, 'Verano cálido')
        self.assertEqual(crop.statistics.pixel_count, 3)
        self.assertAlmostEqual(crop.statistics.dominant_percent, 100 * 10 / 18)

    def test_bounded_and_open_intervals_do_not_use_category_codes_as_values(self):
        geometry = self.rectangle(500005, 4699990, 500020, 4700000)
        classes = [ClimateClass(100, '10 a 20 °C', 10., 20.), ClimateClass(900, '20 a 30 °C', 20., 30.)]
        crop = clip_agroclimate_source(self.source([[100, 900]], classes), geometry,
            self.crs_wkt, self.root/'media.tif', kind='interval', unit='°C')
        self.assertAlmostEqual(crop.statistics.mean_lower, (10 * 5 + 20 * 10) / 15)
        self.assertAlmostEqual(crop.statistics.mean_upper, (20 * 5 + 30 * 10) / 15)
        self.assertAlmostEqual(crop.statistics.mean, (15 * 5 + 25 * 10) / 15)
        open_classes = [classes[0], ClimateClass(900, '20 °C o más', 20., None)]
        opened = clip_agroclimate_source(self.source([[100, 900]], open_classes), geometry,
            self.crs_wkt, self.root/'intervalo_abierto.tif', kind='interval', unit='°C').statistics
        self.assertIsNone(opened.mean)
        self.assertIsNone(opened.mean_upper)
        self.assertAlmostEqual(opened.mean_lower, crop.statistics.mean_lower)

    def test_edit_buffer_cells_and_recompute_only_strict_area_without_changing_original(self):
        source = self.raster([[3, 5, 7], [9, 11, 13]])
        geometry = self.rectangle(500010, 4699990, 500020, 4700000)
        crop = clip_agroclimate_raster(source, geometry, self.crs_wkt, self.root/'strict.tif',
            buffer_destination=self.root/'expanded.tif', buffer_metres=10, unit='°C')
        self.assertEqual(crop.statistics.mean, 5.)
        self.assertEqual(climate_bounds(geometry, self.crs_wkt, buffer_metres=10),
                         (500000, 4699980, 500030, 4700010))
        strict = read_climate_edit_grid(crop)
        buffer = read_climate_edit_grid(crop, buffered=True)
        self.assertFalse(strict.valid[0, 0])
        self.assertTrue(buffer.valid[0, 0])
        self.assertEqual(strict.transform, buffer.transform)
        edited = save_agroclimate_edit(crop, buffer, {(0, 0): -25, (0, 1): -10},
            geometry, self.crs_wkt, self.root/'edited.tif', buffer_destination=self.root/'edited_buffer.tif')
        self.assertEqual(edited.statistics.mean, -10.)
        self.assertEqual(edited.statistics.pixel_count, 1)
        self.assertEqual(read_climate_edit_grid(edited, buffered=True).physical(0, 0), -25.)
        self.assertFalse(read_climate_edit_grid(edited).valid[0, 0])
        self.assertEqual(read_climate_edit_grid(crop).physical(0, 1), 5.)
        self.assertEqual(gdal.Open(str(source)).ReadAsArray()[0, 1], 5.)
        different = self.rectangle(500010, 4699990, 500019, 4700000)
        with self.assertRaisesRegex(ValueError, 'divisoria'):
            save_agroclimate_edit(crop, buffer, {(0, 1): 7}, different, self.crs_wkt,
                self.root/'changed.tif', buffer_destination=self.root/'changed_buffer.tif')

    def test_invalid_category_or_nodata_cannot_be_edited_and_output_is_not_overwritten(self):
        source = self.source([[1, 2, 9]], [ClimateClass(1, 'A'), ClimateClass(2, 'B')])
        geometry = self.rectangle(500000, 4699990, 500030, 4700000)
        path = self.root/'classes.tif'
        crop = clip_agroclimate_source(source, geometry, self.crs_wkt, path, kind='categorical')
        self.assertEqual(crop.statistics.pixel_count, 2)
        grid = read_climate_edit_grid(crop)
        for edits in ({(0, 0): 3}, {(0, 2): 1}):
            with self.assertRaisesRegex(ValueError, 'válid'):
                save_agroclimate_edit(crop, grid, edits, geometry, self.crs_wkt, self.root/'out.tif')
        with self.assertRaisesRegex(ValueError, 'nuevos'):
            clip_agroclimate_source(source, geometry, self.crs_wkt, path, kind='categorical')
        self.assertEqual(read_climate_edit_grid(crop).physical(0, 0), 1.)


if __name__ == '__main__':
    unittest.main()
