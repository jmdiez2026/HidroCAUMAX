import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from osgeo import gdal, ogr, osr

from caumax_consulta.soil_basin import (HYSOGS_NO_DATA, clip_soil_categories,
                                       hysogs_map_selection, summarize_hysogs)


class SoilBasinTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.transform = (340000., 100., 0., 4600000., 0., -100.)
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)

    def make_source(self, values, *, transform=None, crs=None, nodata=None):
        source = self.root / 'original.tif'
        data = np.asarray(values, dtype=np.uint8)
        dataset = gdal.GetDriverByName('GTiff').Create(
            str(source), data.shape[1], data.shape[0], 1, gdal.GDT_Byte)
        dataset.SetGeoTransform(self.transform if transform is None else transform)
        dataset.SetProjection((self.crs if crs is None else crs).ExportToWkt())
        colors = gdal.ColorTable()
        colors.SetColorEntry(1, (23, 124, 128, 255))
        colors.SetColorEntry(14, (215, 139, 157, 255))
        band = dataset.GetRasterBand(1)
        band.SetRasterColorTable(colors)
        band.SetRasterColorInterpretation(gdal.GCI_PaletteIndex)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        band.WriteArray(data)
        band = dataset = None
        return source

    def basin(self, points, *, transform=None, crs=None):
        transform = self.transform if transform is None else transform
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for col, row in (*points, points[0]):
            ring.AddPoint_2D(*gdal.ApplyGeoTransform(transform, col, row))
        polygon = ogr.Geometry(ogr.wkbPolygon)
        polygon.AddGeometry(ring)
        if crs is not None:
            polygon.Segmentize(.0001)
            self.assertEqual(polygon.Transform(osr.CoordinateTransformation(crs, self.crs)), 0)
        return SimpleNamespace(geometry_wkb=polygon.ExportToWkb(),
                               crs_wkt=self.crs.ExportToWkt(), area_m2=polygon.GetArea())

    def test_hysogs_exact_area_table_retains_original_grid_and_dual_codes(self):
        source = self.make_source([
            [255, 255, 255, 255, 255, 255],
            [255, 1, 2, 3, 4, 255],
            [255, 11, 12, 13, 14, 255],
        ], nodata=255)
        original = source.read_bytes()
        basin = self.basin(((1.5, 1), (4.5, 1), (4.5, 3), (1.5, 3)))
        target = self.root / 'clipped.tif'
        expected = summarize_hysogs(basin, source)
        self.assertFalse(target.exists())
        summary = clip_soil_categories(basin, source, target, summarize=True,
                                      palette={14: (0, 0, 0, 255)})
        self.assertEqual(summary, expected)

        dataset = gdal.Open(str(target))
        self.assertEqual(dataset.GetGeoTransform(), (340100., 100., 0., 4599900., 0., -100.))
        band = dataset.GetRasterBand(1)
        self.assertEqual(band.DataType, gdal.GDT_Byte)
        self.assertEqual(band.GetRasterColorTable().GetColorEntry(14), (215, 139, 157, 255))
        np.testing.assert_array_equal(band.ReadAsArray(), [[1, 2, 3, 4], [11, 12, 13, 14]])
        band = dataset = None
        self.assertEqual(summary.basin_area_m2, 60000.)
        self.assertEqual(summary.valid_area_m2, 60000.)
        self.assertEqual(summary.coverage_percent, 100.)
        self.assertEqual([(row.code, row.area_m2) for row in summary.classes],
                         [(1, 5000.), (2, 10000.), (3, 10000.), (4, 5000.),
                          (11, 5000.), (12, 10000.), (13, 10000.), (14, 5000.)])
        self.assertAlmostEqual(sum(row.percent for row in summary.classes), 100.)
        self.assertEqual(source.read_bytes(), original)

    def test_hysogs_coverage_excludes_nodata_and_unclassified_codes(self):
        source = self.make_source([[1, 255], [4, 99]], nodata=255)
        basin = self.basin(((0, 0), (2, 0), (2, 2), (0, 2)))
        target = self.root / 'clipped.tif'
        summary = clip_soil_categories(basin, source, target, summarize=True)
        self.assertEqual(summary.coverage_percent, 50.)
        self.assertEqual([(row.code, row.percent) for row in summary.classes],
                         [(1, 25.), (4, 25.)])
        dataset = gdal.Open(str(target))
        np.testing.assert_array_equal(dataset.ReadAsArray(), [[1, 255], [4, 255]])
        dataset = None

    def test_map_selection_matches_class_areas_and_supports_uncovered_basin(self):
        source = self.make_source([[1, 12], [255, 12]], nodata=255)
        original = source.read_bytes()
        analysis = self.basin(((.25, 0), (2.5, 0), (2.5, 1.75), (.25, 1.75)))
        summary = summarize_hysogs(analysis, source)
        expected_areas = {item.code: item.area_m2 for item in summary.classes}
        expected_areas[HYSOGS_NO_DATA] = analysis.area_m2 - summary.valid_area_m2
        for code, grid_point in ((1, (.4, .5)), (12, (1.5, 1.5)),
                                 (HYSOGS_NO_DATA, (.6, 1.4)), (HYSOGS_NO_DATA, (2.3, .7))):
            with self.subTest(code=code, point=grid_point):
                point = gdal.ApplyGeoTransform(self.transform, *grid_point)
                picked = hysogs_map_selection(analysis, source, point=point)
                self.assertEqual(picked, hysogs_map_selection(analysis, source, code=code))
                self.assertEqual(picked.code, code)
                geometry = ogr.CreateGeometryFromWkb(picked.geometry_wkb)
                self.assertTrue(geometry.IsValid())
                self.assertAlmostEqual(geometry.GetArea(), expected_areas[code])
        outside = gdal.ApplyGeoTransform(self.transform, .1, .7)
        self.assertIsNone(hysogs_map_selection(analysis, source, point=outside))
        self.assertEqual(source.read_bytes(), original)

    def test_map_selection_handles_geographic_source_and_points_in_basin_crs(self):
        geographic = osr.SpatialReference()
        geographic.ImportFromEPSG(4326)
        geographic.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = (-4.2, .0025, 0., 41.7, 0., -.0025)
        source = self.make_source([[1, 2], [3, 4]], transform=transform, crs=geographic)
        analysis = self.basin(((.5, .15), (1.8, .15), (1.8, 1.8), (.5, 1.8)),
                              transform=transform, crs=geographic)
        to_basin = osr.CoordinateTransformation(geographic, self.crs)
        point = to_basin.TransformPoint(*gdal.ApplyGeoTransform(transform, 1.4, .5))[:2]
        selection = hysogs_map_selection(analysis, source, point=point)
        self.assertEqual(selection.code, 2)
        geometry = ogr.CreateGeometryFromWkb(selection.geometry_wkb)
        basin_polygon = ogr.CreateGeometryFromWkb(bytes(analysis.geometry_wkb))
        self.assertLess(basin_polygon.Intersection(geometry).SymDifference(geometry).GetArea(), .001)
        summary = summarize_hysogs(analysis, source)
        expected = next(item.area_m2 for item in summary.classes if item.code == 2)
        self.assertAlmostEqual(geometry.GetArea() / expected, 1., places=4)

    def test_summary_reports_no_coverage_as_zero_and_unstyled_clip_embeds_palette(self):
        source = self.root / 'unstyled.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(source), 1, 1, 1, gdal.GDT_Byte)
        dataset.SetGeoTransform(self.transform)
        dataset.SetProjection(self.crs.ExportToWkt())
        dataset.GetRasterBand(1).WriteArray(np.array([[3]], dtype=np.uint8))
        dataset = None
        outside = self.basin(((2, 0), (3, 0), (3, 1), (2, 1)))
        summary = summarize_hysogs(outside, source)
        self.assertEqual((summary.classes, summary.coverage_percent, summary.valid_area_m2), ((), 0., 0.))
        inside = self.basin(((0, 0), (1, 0), (1, 1), (0, 1)))
        target = self.root / 'clipped.tif'
        colors = {3: (232, 150, 41, 255)}
        clip_soil_categories(inside, source, target, summarize=True, palette=colors)
        dataset = gdal.Open(str(target))
        self.assertEqual(dataset.GetRasterBand(1).GetRasterColorTable().GetColorEntry(3), colors[3])

    def test_lucas_mask_retains_valid_zero_and_rejects_cells_outside_divisoria(self):
        source = self.make_source([[0, 2, 3], [4, 11, 12], [13, 14, 15]])
        basin = self.basin(((0, 0), (3, 0), (3, 1), (1, 1), (1, 3), (0, 3)))
        target = self.root / 'clipped.tif'
        self.assertIsNone(clip_soil_categories(basin, source, target))
        dataset = gdal.Open(str(target))
        band = dataset.GetRasterBand(1)
        self.assertEqual(band.GetNoDataValue(), 255.)
        np.testing.assert_array_equal(band.ReadAsArray(), [[0, 2, 3], [4, 255, 255], [13, 255, 255]])
        np.testing.assert_array_equal(band.GetMaskBand().ReadAsArray(),
                                      [[255, 255, 255], [255, 0, 0], [255, 0, 0]])
        band = dataset = None

    def test_geographic_source_retains_native_degrees_after_basin_reprojection(self):
        geographic = osr.SpatialReference()
        geographic.ImportFromEPSG(4326)
        geographic.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = (-4.2, .0025, 0., 41.7, 0., -.0025)
        source = self.make_source([[1, 2], [3, 4]], transform=transform, crs=geographic)
        basin = self.basin(((1.1, 1.1), (1.2, 1.1), (1.2, 1.2), (1.1, 1.2)),
                           transform=transform, crs=geographic)
        target = self.root / 'clipped.tif'
        clip_soil_categories(basin, source, target)
        dataset = gdal.Open(str(target))
        self.assertEqual((dataset.RasterXSize, dataset.RasterYSize), (1, 1))
        self.assertAlmostEqual(dataset.GetGeoTransform()[1], .0025)
        self.assertTrue(dataset.GetSpatialRef().IsSame(geographic))
        np.testing.assert_array_equal(dataset.ReadAsArray(), [[4]])
        dataset = None

    def test_destination_created_during_work_is_not_overwritten(self):
        source = self.make_source([[1]])
        basin = self.basin(((0, 0), (1, 0), (1, 1), (0, 1)))
        target = self.root / 'clipped.tif'

        def claim_destination():
            if list(self.root.glob('.hc-soil-*.tif')):
                target.write_bytes(b'archivo del usuario')
            return False

        with self.assertRaises(FileExistsError):
            clip_soil_categories(basin, source, target, cancelled=claim_destination)
        self.assertEqual(target.read_bytes(), b'archivo del usuario')
        self.assertFalse(list(self.root.glob('.hc-soil-*')))


if __name__ == '__main__':
    unittest.main()
