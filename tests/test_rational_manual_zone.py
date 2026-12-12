"""Manual study circle with real GDAL grids independent of the installed MDT."""
import math
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject)

from caumax_consulta.rational_manual_point import query_zone, study_polygon


class StudyZoneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()
        cls.crs = QgsCoordinateReferenceSystem('EPSG:25830')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.centre = QgsPointXY(350000, 4680000)
        self.zone = study_polygon(self.centre)

    def raster(self, name, cells, transform=None, epsg=25830):
        path = str(self.folder / (name + '.tif'))
        data = np.asarray(cells, dtype=np.float64)
        ds = gdal.GetDriverByName('GTiff').Create(path, data.shape[1], data.shape[0],
                                                 1, gdal.GDT_Float64)
        ds.SetGeoTransform(transform or (349500, 500, 0, 4680500, 0, -500))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(epsg)
        ds.SetProjection(srs.ExportToWkt())
        band = ds.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(data)
        band.FlushCache()
        band = ds = None
        return path

    def test_radius_is_metric_and_the_centroid_is_the_requested_point(self):
        box = self.zone.boundingBox()
        self.assertAlmostEqual(box.width(), 1000)
        self.assertAlmostEqual(box.height(), 1000)
        self.assertLess(self.centre.distance(self.zone.centroid().asPoint()), .0001)
        self.assertAlmostEqual(self.zone.area(), math.pi * 500**2, delta=11.)
        self.assertTrue(self.zone.isGeosValid())

    def test_log_period_interpolation_and_disabled_climate_do_not_need_a_dem(self):
        low = self.raster('t25', [[50, 60], [70, 80]])
        high = self.raster('t100', [[90, 100], [110, 120]])
        k = self.raster('i1id', [[8, 10], [12, 14]])
        with patch('caumax_consulta.basin_hydrology.source_paths',
                   return_value={'rainfall': {'25': low, '100': high}}), \
                patch('caumax_consulta.basin_torrentiality.source_path', return_value=k), \
                patch('caumax_consulta.climate_cedex.resolve_complete_sources') as climate:
            values, notes, errors = query_zone(self.zone, self.crs, 30, None, None)
            climate.assert_not_called()
        self.assertEqual(errors, {})
        self.assertAlmostEqual(values['pd'], 65 + 40 * math.log(30 / 25) / math.log(100 / 25))
        self.assertIn('ln(T)', notes['pd'])
        self.assertEqual(values['ccc'], 0)
        self.assertAlmostEqual(values['torrentiality'], 11)
        self.assertNotIn('area', values)
        self.assertNotIn('tc', values)

    def test_off_centre_pixel_overlap_is_weighted_by_actual_area(self):
        # A vertical pixel boundary at half a radius leaves a circular
        # segment of known area on the right, with both pixel centres outside.
        high = self.raster('t100', [[30, 90]], (348250, 2000, 0, 4680500, 0, -1000))
        with patch('caumax_consulta.basin_hydrology.source_paths',
                   return_value={'rainfall': {'100': high}}):
            values, notes, errors = query_zone(self.zone, self.crs, 100, None, None, keys=['pd'])
        fraction = (math.acos(.5) - .5 * math.sqrt(.75)) / math.pi
        self.assertEqual(errors, {})
        self.assertAlmostEqual(values['pd'], 30 + 60 * fraction, delta=.0003)
        self.assertNotIn('parcial', notes['pd'])

    def test_partial_and_absent_values_are_independent(self):
        high = self.raster('t100', [[0, 60], [90, -9999]])
        k = self.raster('i1id', [[-9999, -9999], [-9999, -9999]])
        with patch('caumax_consulta.basin_hydrology.source_paths',
                   return_value={'rainfall': {'100': high}}), \
                patch('caumax_consulta.basin_torrentiality.source_path', return_value=k):
            values, notes, errors = query_zone(self.zone, self.crs, 100, None, None)
        self.assertEqual(set(errors), {'torrentiality'})
        self.assertEqual(set(values), {'pd', 'ccc'})
        self.assertAlmostEqual(values['pd'], 50)
        self.assertIn('Cobertura parcial', notes['pd'])
        self.assertIn('75,00 %', notes['pd'])

    def test_negative_climate_rates_and_valid_common_coverage(self):
        low = self.raster('ccc10', [[-40, -20], [-9999, 20]])
        high = self.raster('ccc100', [[-30, -10], [25, -9999]])
        with patch('caumax_consulta.climate_cedex.resolve_complete_sources',
                   return_value=[(low, .5), (high, .5)]), \
                patch('caumax_consulta.climate_coverage.resolve_operational_sources') as extended:
            values, notes, errors = query_zone(self.zone, self.crs, math.sqrt(1000), 'RCP4.5',
                                               '2041-2070', keys=['ccc'])
            extended.assert_not_called()
        self.assertEqual(errors, {})
        self.assertEqual(set(values), {'ccc'})
        self.assertAlmostEqual(values['ccc'], -25)
        self.assertIn('50,00 %', notes['ccc'])

    def test_unavailable_official_climate_uses_labelled_extension_only_when_needed(self):
        empty = self.raster('ccc100', [[-9999, -9999], [-9999, -9999]])
        extension = self.raster('kriging', [[-20, -10], [0, 10]])
        with patch('caumax_consulta.climate_cedex.resolve_complete_sources',
                   return_value=[(empty, 1.)]), \
                patch('caumax_consulta.climate_coverage.resolve_operational_sources',
                      return_value=([(extension, 1.)], {'spatial_methods': ['ordinary_kriging']})):
            values, notes, errors = query_zone(self.zone, self.crs, 100, 'RCP4.5',
                                               '2041-2070', keys=['ccc'])
        self.assertEqual(errors, {})
        self.assertAlmostEqual(values['ccc'], -5)
        self.assertIn('estimada', notes['ccc'])
        self.assertIn('ordinary_kriging', notes['ccc'])

    def test_crs_change_large_cells_and_low_period_no_climate_extrapolation(self):
        ll = QgsCoordinateTransform(self.crs, QgsCoordinateReferenceSystem('EPSG:4326'),
                                    QgsProject.instance()).transform(self.centre)
        k = self.raster('k_ll', [[8.5]], (ll.x() - .02, .04, 0, ll.y() + .02, 0, -.04), 4326)
        with patch('caumax_consulta.basin_torrentiality.source_path', return_value=k):
            values, _, errors = query_zone(self.zone, self.crs, 5, 'RCP8.5', '2041-2070',
                                           keys=['torrentiality', 'ccc'])
        self.assertEqual(set(errors), {'ccc'})
        self.assertIn('10', errors['ccc'])
        self.assertEqual(set(values), {'torrentiality'})
        self.assertAlmostEqual(values['torrentiality'], 8.5)


if __name__ == '__main__':
    unittest.main()
