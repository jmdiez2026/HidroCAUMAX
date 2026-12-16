"""Sentinel-2 catalogue, mosaics and actual GDAL windows, without network."""
import json
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import satellite_sentinel as s2


def running():
    return False


def feature(day='2025-06-29', tile='30TVK', cloud=8, offset_applied=True, version=0):
    name = f"S2C_{tile}_{day.replace('-', '')}_{version}_L2A"
    href = f'{s2._BUCKET}{tile[:2]}/{tile[2]}/{tile[3:]}/2025/6/{name}/'
    return dict(id=name, collection='sentinel-2-l2a',
                properties={'datetime': day + 'T11:20:24.459000Z', 'eo:cloud_cover': cloud,
                            'grid:code': 'MGRS-' + tile, 'earthsearch:boa_offset_applied': offset_applied,
                            'created': f'2025-07-0{version + 1}T00:00:00Z'},
                assets={key: {'href': href + band + '.tif',
                              'raster:bands': [dict(scale=.0001, offset=-.1, nodata=0)]}
                        for key, band in s2._BANDS.items()})


def scene(*features):
    return {'date': '2025-06-29', 'items': [s2._item(f, 's2_ndvi') for f in features]}


class CatalogueTests(TestCase):
    def search(self, cancel=running):
        return s2.search('s2_rgb', (-3.69, 40.40, -3.67, 40.42), '2025-06-27', '2025-06-29', 10, cancel)

    def test_inclusive_dates_cloud_filter_pagination_and_duplicate_versions(self):
        requests = []
        pages = [dict(features=[feature(), feature(cloud=10, tile='30TVL'), feature(cloud=17, tile='30TVM')],
                      links=[dict(rel='next', href='https://earth-search.aws.element84.com/v1/search?next=abc%2C4')]),
                 dict(features=[feature(version=1), feature(day='2025-06-27'), feature(day='2025-06-26')])]
        def send(params, cancel):
            requests.append(dict(params))
            return pages.pop(0)
        with patch.object(s2, '_page', side_effect=send):
            dates = self.search()
        self.assertEqual(requests[1]['next'], 'abc,4')
        self.assertEqual(requests[0]['datetime'], '2025-06-27T00:00:00Z/2025-06-29T23:59:59.999999Z')
        self.assertEqual(json.loads(requests[0]['query']), {'eo:cloud_cover': {'lte': 10}})
        self.assertEqual([d['date'] for d in dates], ['2025-06-29', '2025-06-27'])
        self.assertIn('2 teselas', dates[0]['detail'])
        self.assertEqual([i['id'] for i in dates[0]['items']],
                         [feature(version=1)['id'], feature(tile='30TVL')['id']])
        json.dumps(dates, allow_nan=False)

    def test_bad_assets_rejected_before_gdal_or_external_calls(self):
        bad = feature()
        bad['assets']['red']['href'] = 'file:///local.tif'
        missing = feature()
        missing['assets'] = {'red-jp2': {}}
        with patch.object(s2, '_page', return_value=dict(features=[bad, missing])):
            self.assertEqual(self.search(), [])
        with patch.object(gdal, 'OpenEx') as op:
            for url in ('file:///local.tif', s2._BUCKET + '../other.tif',
                        feature()['assets']['red']['href'] + '?redirect=invalid'):
                with self.assertRaises(ValueError):
                    s2._open('red', dict(href=url))
            op.assert_not_called()

    def test_cancel_and_limits(self):
        with patch.object(s2, '_page') as send:
            with self.assertRaises(InterruptedError):
                self.search(lambda: True)
            send.assert_not_called()
            send.return_value = dict(numberMatched=10_000, features=[])
            with self.assertRaisesRegex(ValueError, 'intervalo'):
                self.search()
            send.return_value = dict(features=[], links=[dict(rel='next', href='https://invalid/?next=token')])
            with self.assertRaisesRegex(ValueError, 'completar'):
                self.search()


class WindowTests(TestCase):
    def setUp(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        self.grid = dict(width=4, height=4, wkt=crs.ExportToWkt(), gt=(440000, 10, 0, 4474000, 0, -10))
        self.raw = {'nir': 4000, 'red': 2000, 'green': 1000, 'blue': 500, 'swir16': 1000,
                    'swir22': 6000, 'scl': np.array([[4, 9], [3, 6]])}
        self.ticks = []

    def source(self, name, asset):
        step = 20 if name in ('scl', 'swir16', 'swir22') else 10
        side = 40 // step
        dst = gdal.GetDriverByName('MEM').Create('', side, side, 1, gdal.GDT_UInt16)
        dst.SetProjection(self.grid['wkt'])
        dst.SetGeoTransform((440000, step, 0, 4474000, 0, -step))
        values = np.broadcast_to(np.asarray(self.raw[name], dtype=np.uint16), (side, side)).copy()
        if '30TVL' in asset['href']:
            if name == 'scl':
                values[:] = 4
            if name == 'red':
                values[:] = 4000
        dst.GetRasterBand(1).WriteArray(values)
        dst.GetRasterBand(1).SetNoDataValue(0)
        return dst

    def fetch(self, product, items, *, mask=True, cancel=running):
        with patch.object(s2, '_open', side_effect=self.source):
            return s2.fetch(product, items, self.grid, mask, cancel, self.ticks.append)

    def test_indices_resampling_and_radiometric_offset_once(self):
        self.assertEqual([p['resolution'] for p in s2.PRODUCTS], [10, 10, 20, 20, 20])
        for product, expected in [('s2_ndvi', 1/3), ('s2_ndmi', .6), ('s2_nbr', -.2), ('s2_bsi', -.2)]:
            with self.subTest(product=product):
                step = 10 if product == 's2_ndvi' else 20
                self.grid.update(width=40 // step, height=40 // step, gt=(440000, step, 0, 4474000, 0, -step))
                data = self.fetch(product, scene(feature()), mask=False)
                self.assertEqual(data.dtype, np.float32)
                np.testing.assert_allclose(data, expected, atol=1e-6)
        other = self.fetch('s2_ndvi', scene(feature(offset_applied=False)), mask=False)
        np.testing.assert_allclose(other, .5, atol=1e-6)
        mirbi = self.fetch('s2_mirbi', scene(feature()), mask=False)
        np.testing.assert_allclose(mirbi, 10 * .6 - 9.8 * .1 + 2., atol=1e-6)

    def test_fire_stack_strict_mask_and_consistent_mosaic(self):
        with patch.object(s2, '_open', side_effect=self.source):
            stack = s2.fetch_fire(scene(feature()), self.grid, running, self.ticks.append)
            # Class 4 is valid. Cloud, shadow and water are excluded.
            for array in stack.values():
                self.assertTrue(np.isfinite(array[:2, :2]).all())
                self.assertFalse(np.isfinite(array[2:, :]).any())
                self.assertFalse(np.isfinite(array[:, 2:]).any())
            stack = s2.fetch_fire(scene(feature(), feature(tile='30TVL', cloud=9)),
                                  self.grid, running, lambda p: None)
        np.testing.assert_allclose(stack['s2_ndvi'][:2, :2], 1/3, atol=1e-6)
        np.testing.assert_allclose(stack['s2_ndvi'][2:, :], 0, atol=1e-6)
        self.assertTrue(all(np.isfinite(a).all() for a in stack.values()))
        self.assertEqual(self.ticks, sorted(self.ticks))

    def test_mosaic_fills_masked_pixels_without_mixing_bands(self):
        items = scene(feature(tile='30TVL', cloud=9), feature())
        with patch.object(s2, '_BLOCK', 2):
            data = self.fetch('s2_ndvi', items)
        np.testing.assert_allclose(data[:2, :2], 1/3, atol=1e-6)
        np.testing.assert_allclose(data[2:, 2:], 1/3, atol=1e-6)
        np.testing.assert_allclose(data[2:, :2], 0.)
        np.testing.assert_allclose(data[:2, 2:], 0.)
        self.assertEqual(sorted(self.ticks), self.ticks)
        self.assertEqual((self.ticks[0], self.ticks[-1]), (0., 100.))

    def test_rgb_alpha_clouds_no_data_and_nodata_indices(self):
        self.raw['red'] = np.full((4, 4), 2000)
        self.raw['red'][0, 0] = 0
        data = self.fetch('s2_rgb', scene(feature()))
        self.assertEqual((data.shape, data.dtype), ((4, 4, 4), np.uint8))
        self.assertTrue(data[0, 1, 1] > data[1, 1, 1] > data[2, 1, 1])
        self.assertEqual(data[3, 0, 0], 0)
        self.assertFalse(data[3, :2, 2:].any())
        self.assertEqual(data[3, 3, 3], 255)
        index = self.fetch('s2_ndvi', scene(feature()))
        np.testing.assert_array_equal(np.isfinite(index), data[3] > 0)

    def test_mask_retains_water_and_snow(self):
        self.assertEqual(np.flatnonzero(s2._clear(np.arange(12))).tolist(), [2, 4, 5, 6, 7, 11])

    def test_mask_applies_before_averaging_at_coarse_resolution(self):
        self.grid.update(width=1, height=1, gt=(440000, 40, 0, 4474000, 0, -40))
        items = scene(feature())
        for ix in range(4):
            with self.subTest(clear_quadrant=ix):
                scl = self.raw['scl'] = np.full((2, 2), 9)
                scl.flat[ix] = 4
                valid = np.repeat(np.repeat(scl == 4, 2, axis=0), 2, axis=1)
                self.raw['nir'] = np.where(valid, 4000, 9000)
                self.raw['red'] = np.where(valid, 1000, 9000)
                self.raw['swir16'] = np.where(scl == 4, 2000, 9000)
                self.raw['swir22'] = np.where(scl == 4, 6000, 9000)
                np.testing.assert_allclose(self.fetch('s2_ndvi', items), .6, atol=1e-6)
                np.testing.assert_allclose(self.fetch('s2_ndmi', items), 1/3, atol=1e-6)
                np.testing.assert_allclose(self.fetch('s2_nbr', items), -.2, atol=1e-6)
                np.testing.assert_allclose(self.fetch('s2_ndvi', items, mask=False), 3/59, atol=1e-6)
                self.assertEqual(self.fetch('s2_rgb', items)[0, 0, 0], round(255 * np.sqrt(.1 / .32)))
        self.raw['scl'][:] = 3
        self.assertTrue(np.isnan(self.fetch('s2_ndvi', items)).all())
        self.assertFalse(self.fetch('s2_rgb', items)[3].any())

    def test_missing_scl_skipped_only_when_masking(self):
        missing = feature()
        del missing['assets']['scl']
        with self.assertRaisesRegex(ValueError, 'SCL'):
            self.fetch('s2_ndvi', scene(missing))
        np.testing.assert_allclose(self.fetch('s2_ndvi', scene(missing), mask=False), 1/3, atol=1e-6)
        mosaic = scene(missing, feature(tile='30TVL', cloud=9))
        np.testing.assert_allclose(self.fetch('s2_ndvi', mosaic), 0.)

    def test_mask_stays_on_native_samples_across_utm_zones_and_window_edges(self):
        source_crs, dest_crs = osr.SpatialReference(), osr.SpatialReference()
        source_crs.ImportFromEPSG(25830)
        dest_crs.ImportFromEPSG(25831)
        x, y, _ = osr.CoordinateTransformation(source_crs, dest_crs).TransformPoint(440000, 4474000)
        self.grid.update(width=2, height=2, wkt=dest_crs.ExportToWkt(), gt=(x + 2, 20, 0, y, 0, -20))
        original = self.source
        def source(name, asset):
            ds = original(name, asset)
            ds.SetProjection(source_crs.ExportToWkt())
            return ds
        self.source = source
        valid = np.repeat(np.repeat(s2._clear(self.raw['scl']), 2, axis=0), 2, axis=1)
        self.raw['nir'] = np.where(valid, 4000, 9000)
        self.raw['red'] = np.where(valid, 1000, 9000)
        items = scene(feature())
        whole = self.fetch('s2_ndvi', items)
        self.assertTrue(np.isfinite(whole).any())
        np.testing.assert_allclose(whole[np.isfinite(whole)], .6, atol=1e-6)
        with patch.object(s2, '_BLOCK', 2):
            np.testing.assert_allclose(self.fetch('s2_ndvi', items), whole, equal_nan=True)

    def test_partial_coverage_and_zero_denominator_are_no_data(self):
        self.grid.update(width=8, height=8)
        index = self.fetch('s2_ndvi', scene(feature()), mask=False)
        self.assertEqual(np.isfinite(index).sum(), 16)
        self.assertTrue(np.isnan(index[4:, :]).all())
        self.assertTrue(np.isnan(index[:, 4:]).all())
        empty = np.full((2, 2), np.nan, np.float32)
        s2._merge(empty, [np.zeros_like(empty), np.zeros_like(empty)])
        self.assertTrue(np.isnan(empty).all())

    def test_cancel_preserves_thread_settings_and_rejects_oversize(self):
        old = gdal.GetThreadLocalConfigOption('GDAL_HTTP_TIMEOUT')
        with self.assertRaises(InterruptedError):
            self.fetch('s2_rgb', scene(feature()), cancel=lambda: bool(self.ticks and self.ticks[-1] > 0))
        self.assertEqual(gdal.GetThreadLocalConfigOption('GDAL_HTTP_TIMEOUT'), old)
        self.grid.update(width=6000, height=6000)
        with self.assertRaises(ValueError):
            self.fetch('s2_ndvi', scene(feature()))
