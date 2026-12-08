"""R-USLE: exact original-grid statistics, edits and portable provenance."""
from copy import deepcopy
import math
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

import test_basin_hydrology as fixture
from test_rational_basin import _app
from caumax_consulta.basin_erosivity import (
    R_BAND_UNIT, R_UNITS, erosivity_mean, erosivity_result, normalise_snapshot,
)
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.crop_edit import read_edit_grid, prepare_edited_clip, inspect_edited_clip
from caumax_consulta.po_clip import (
    clip_po_to_basin, clipped_raster_sha256, export_clipped_raster, inspect_clipped_raster,
)


class BasinErosivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.fixture = fixture.BasinHydrologyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.folder = self.fixture.folder

    def raster(self, values, *, unit=R_BAND_UNIT, **kwargs):
        source = self.fixture.raster(values, **kwargs)
        data = gdal.Open(str(source), gdal.GA_Update)
        data.GetRasterBand(1).SetUnitType(unit)
        data = None
        return source

    def test_exact_partial_pixel_stats_use_active_geometry_not_MDT_resolution(self):
        source = self.raster([[100., 200.]])
        original = source.read_bytes()
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        basin.cell_width = basin.cell_height = 500
        result = erosivity_mean(basin, source)
        self.assertAlmostEqual(result['mean'], 400 / 3)
        self.assertEqual((result['minimum'], result['maximum']), (100., 200.))
        self.assertAlmostEqual(result['stddev'], math.sqrt(20000 / 9))
        self.assertEqual(result['valid_area_m2'], 375000.)
        self.assertEqual(result['status'], 'ok')
        self.assertNotIn('mean_mm', result)
        self.assertNotIn('statistics', result)
        basin.cell_width = basin.cell_height = 5
        self.assertEqual(erosivity_mean(basin, source), result)
        changed = self.fixture.rectangle(500, 500, 750, 1000)
        self.assertEqual(erosivity_mean(changed, source)['mean'], 200.)
        self.assertEqual(source.read_bytes(), original)

    def test_nodata_masks_nonfinite_negative_and_true_zero_remain_distinct(self):
        source = self.raster([[0., 100., np.nan, -2., 500.]], nodata=0.,
                             mask=[[255, 255, 255, 255, 0]])
        basin = self.fixture.rectangle(0, 500, 2500, 1000)
        result = erosivity_mean(basin, source)
        self.assertEqual(result['mean'], 100.)
        self.assertEqual(result['valid_fraction'], .2)
        self.assertEqual(result['status'], 'partial')
        zero = self.raster([[0., 100.]])
        result = erosivity_mean(self.fixture.rectangle(0, 500, 1000, 1000), zero)
        self.assertEqual((result['mean'], result['minimum'], result['maximum'], result['stddev']),
                         (50., 0., 100., 50.))

    def test_scale_offset_original_R_units_and_rejection_of_mm_or_ratio(self):
        basin = self.fixture.rectangle(0, 500, 1000, 1000)
        source = self.raster([[1., 3.]], scale=10., offset=5.)
        result = erosivity_mean(basin, source)
        self.assertEqual((result['mean'], result['minimum'], result['maximum'], result['stddev']),
                         (25., 15., 35., 10.))
        self.assertTrue(result['source_units'])
        for unit in ('mm', '1', 'MJ mm ha-1 h-1 yr-1'):
            with self.subTest(unit=unit):
                result = erosivity_mean(basin, self.raster([[100., 200.]], unit=unit))
                self.assertEqual(result['status'], 'unavailable')
                self.assertIsNone(result['mean'])

    def test_crop_and_zero_edit_keep_grid_originals_stats_units_and_hash(self):
        source = self.raster([[100., 200., 0.]], nodata=0.)
        basin = self.fixture.rectangle(0, 500, 1500, 1000)
        crop = self.folder / 'R-clip.tif'
        clip_po_to_basin(source, basin.geometry_wkb, basin.crs_wkt, crop, kind='r')
        data = gdal.Open(str(crop))
        self.assertEqual(data.GetMetadataItem('HIDROCAUMAX_PRODUCT'), 'R_BASIN_CLIP')
        self.assertEqual(data.GetRasterBand(1).GetNoDataValue(), -9999.)
        self.assertEqual(data.GetRasterBand(1).ReadAsArray().tolist(), [[100., 200., -9999.]])
        self.assertEqual(data.GetGeoTransform()[1:6], (500., 0., 1000., 0., -500.))
        data = None
        source_before, crop_before = source.read_bytes(), crop.read_bytes()
        grid = read_edit_grid(crop, source, 'r', basin_fingerprint(basin))
        target = self.folder / 'R-edited.tif'
        record = erosivity_result(prepare_edited_clip(basin, grid, {(0, 0): 0.}, target))
        self.assertEqual((record['mean'], record['minimum'], record['maximum'], record['stddev']),
                         (100., 0., 200., 100.))
        self.assertEqual(inspect_edited_clip(target, 'r', str(source), grid.fingerprint,
                                            expected_sha256=record['edited_clip_sha256']), target)
        data = gdal.Open(str(target))
        self.assertEqual(data.GetRasterBand(1).GetUnitType(), R_BAND_UNIT)
        self.assertEqual(data.GetRasterBand(1).ReadAsArray()[0, 0], 0.)
        self.assertEqual(data.GetRasterBand(1).GetNoDataValue(), -9999.)
        data = None
        exported = self.folder / 'R-export.tif'
        export_clipped_raster(target, exported, label='R', expected_sha256=record['edited_clip_sha256'])
        self.assertEqual(clipped_raster_sha256(exported), record['edited_clip_sha256'])
        self.assertEqual(inspect_clipped_raster(exported, 'r', str(source), fingerprint=grid.fingerprint), exported)
        with self.assertRaises(ValueError):
            export_clipped_raster(target, exported, label='R')
        for value in (-1., float('nan')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                prepare_edited_clip(basin, grid, {(0, 0): value}, self.folder / 'invalid.tif')
        self.assertEqual(source.read_bytes(), source_before)
        self.assertEqual(crop.read_bytes(), crop_before)

    def test_buffer_edit_is_excluded_from_all_basin_statistics(self):
        values = np.full((5, 5), 400.)
        values[2, 2] = 100.
        source = self.raster(values, transform=(0, 100, 0, 500, 0, -100))
        basin = self.fixture.rectangle(200, 200, 300, 300)
        crop = self.folder / 'R-buffer.tif'
        clip_po_to_basin(source, basin.geometry_wkb, basin.crs_wkt, crop, kind='r',
                         buffer_metres=150, buffer_all_touched=True)
        grid = read_edit_grid(crop, source, 'r', basin_fingerprint(basin))
        outside = next(tuple(map(int, point)) for point in np.argwhere(grid.valid)
                       if tuple(point) != (2, 2))
        result = erosivity_result(prepare_edited_clip(basin, grid, {outside: 9999.},
                                                     self.folder / 'R-buffer-edited.tif'))
        self.assertEqual((result['mean'], result['minimum'], result['maximum'], result['stddev']),
                         (100., 100., 100., 0.))

    def test_snapshot_is_offline_and_validates_geometry_statistics_and_clip_hash(self):
        source = self.raster([[100., 200.]])
        basin = self.fixture.rectangle(0, 500, 750, 1000)
        record = erosivity_mean(basin, source)
        saved = dict(version=1, basin_fingerprint=basin_fingerprint(basin), result=record,
                     clip=dict(path=str(self.folder / 'R-export.tif'), source_path=str(source),
                               sha256='a' * 64, buffer_visible=False))
        source.unlink()
        with patch.object(gdal, 'Open', side_effect=AssertionError('Historical restore must be offline')):
            self.assertEqual(normalise_snapshot(saved, basin), saved)
        for key, value in (('mean', float('nan')), ('minimum', 1000.), ('stddev', 10000.),
                           ('source_units', False), ('maximum', None)):
            invalid = deepcopy(saved)
            invalid['result'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                normalise_snapshot(invalid, basin)
        with self.assertRaisesRegex(ValueError, 'otra cuenca'):
            normalise_snapshot(saved, self.fixture.rectangle(0, 500, 500, 1000))
        invalid = deepcopy(saved)
        invalid['clip']['source_path'] = '/different-source.tif'
        with self.assertRaises(ValueError):
            normalise_snapshot(invalid, basin)


if __name__ == '__main__':
    unittest.main()
