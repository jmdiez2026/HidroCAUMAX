"""Meteosat H40B. Exercise actual GDAL georeferencing with local EUMETView fixtures."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import satellite_rainfall as h40


def _domain(*timestamps):
    return (f'<DomainValues xmlns="urn:dimensions" xmlns:ows="http://www.opengis.net/ows/1.1">'
            f'<ows:Identifier>time</ows:Identifier><Limit>10000</Limit><Sort>asc</Sort>'
            f'<Domain>{",".join(timestamps)}</Domain><Size>{len(timestamps)}</Size>'
            f'</DomainValues>').encode()


def _geotiff(window, *, shift=0., missing=False):
    x, y, width, height = window
    name = f'/vsimem/hidrocaumax_h40b_test_{uuid4().hex}.tif'
    ds = gdal.GetDriverByName('GTiff').Create(name, width, height, 2, gdal.GDT_Float64)
    try:
        wgs = osr.SpatialReference()
        wgs.ImportFromEPSG(4326)
        ds.SetProjection(wgs.ExportToWkt())
        ds.SetGeoTransform((x + shift, h40._STEP, 0., y, 0., -h40._STEP))
        rates = np.full((height, width), -99.)
        if not missing:
            rates[:, :width//2] = 0.
            rates[:height//2, width//2:] = 17.4
            rates[height//2:, width//2:] = 200.
            rates[height//2, :] = -99.
            rates[height//2+1, :] = 201.
        ds.GetRasterBand(1).SetNoDataValue(-99.)
        ds.GetRasterBand(1).WriteArray(rates)
        ds.GetRasterBand(2).Fill(86.)
        ds = None
        return bytes(gdal.VSIGetMemFileBuffer_unsafe(name))
    finally:
        ds = None
        gdal.Unlink(name)


class RainfallTests(unittest.TestCase):
    bounds = (-5., 40., -4., 42.)
    scene = dict(product='h40b', date='2026-12-15T16:30Z')

    def setUp(self):
        self.open = self.enterContext(patch.object(h40, 'urlopen'))
        self.progress = []
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        self.grid = dict(width=24, height=28, wkt=crs.ExportToWkt(),
                         gt=(340000., 1000., 0., 4729000., 0., -1000.))

    def search(self, start='2026-12-15', end='2026-12-15'):
        return h40.search('h40b', self.bounds, start, end, 100, lambda: False)

    def fetch(self):
        return h40.fetch('h40b', self.scene, self.grid, True, lambda: False, self.progress.append)

    def test_only_real_instants_with_gaps_latest_first_and_empty_windows(self):
        self.open.side_effect = [
            io.BytesIO(_domain('2026-12-15T15:10:00.000Z', '2026-12-15T15:30:00.000Z')),
            io.BytesIO(_domain())]
        self.assertEqual([s['date'] for s in self.search()],
                         ['2026-12-15T15:30Z', '2026-12-15T15:10Z'])
        self.assertEqual(self.search(), [])
        url = urlsplit(self.open.call_args.args[0].full_url)
        self.assertEqual(url.netloc, 'view.eumetsat.int')
        self.assertEqual(parse_qs(url.query)['time'], ['2026-12-15T00:00:00Z/2026-12-15T23:59:59Z'])

    def test_large_windows_never_truncate_the_latest_slots(self):
        self.open.side_effect = [io.BytesIO(_domain('2026-10-17T22:10:00.000Z')),
                                 io.BytesIO(_domain('2026-12-16T21:40:00.000Z'))]
        self.assertEqual([s['date'] for s in self.search('2026-10-17', '2026-12-16')],
                         ['2026-12-16T21:40Z', '2026-10-17T22:10Z'])
        self.assertEqual([parse_qs(urlsplit(call.args[0].full_url).query)['time'][0]
                          for call in self.open.call_args_list],
                         ['2026-10-17T00:00:00Z/2026-12-15T23:59:59Z',
                          '2026-12-16T00:00:00Z/2026-12-16T23:59:59Z'])

    def test_numeric_physical_rates_utc_orientation_and_no_interpolated_peaks(self):
        self.open.return_value = io.BytesIO(_geotiff(h40._window(self.grid)))
        result = self.fetch()
        self.assertEqual(result.shape, (28, 24))
        self.assertEqual(result.dtype, np.float32)
        self.assertEqual(result[0, 0], 0.)
        self.assertAlmostEqual(result[0, -1], 17.4, places=5)
        self.assertEqual(result[-1, -1], 200.)
        self.assertTrue(np.isnan(result).any())
        np.testing.assert_array_equal(np.unique(result[np.isfinite(result)]),
                                      np.array([0., 17.4, 200.], dtype=np.float32))
        params = parse_qs(urlsplit(self.open.call_args.args[0].full_url).query)
        self.assertIn('time("2026-12-15T16:30:00Z")', params['subset'])
        self.assertEqual(params['coverageId'], ['mtg_fd__h40b'])
        self.assertEqual(self.progress[-1], 100.)

    def test_missing_coverage_invalid_georeferencing_and_catalogue_errors(self):
        window = h40._window(self.grid)
        for data in (b'<ExceptionReport/>', _geotiff(window, shift=.5), _geotiff(window, missing=True)):
            self.open.return_value = io.BytesIO(data)
            with self.assertRaises(ValueError):
                self.fetch()
        self.open.side_effect = HTTPError('', 404, 'missing', {}, None)
        with self.assertRaisesRegex(ValueError, 'hora UTC'):
            self.fetch()
        for data in (b'<ExceptionReport/>', b'<!DOCTYPE test>', _domain('2026-02-31T08:20:00Z')):
            with self.assertRaises(ValueError):
                h40._times(data)

    def test_gateway_retry_is_bounded_and_keeps_the_exact_time(self):
        self.enterContext(patch.object(h40, 'sleep'))
        self.open.side_effect = [HTTPError('', 503, 'transient', {}, None),
                                 io.BytesIO(_geotiff(h40._window(self.grid)))]
        self.assertTrue(np.isfinite(self.fetch()).any())
        first, retry = self.open.call_args_list
        self.assertEqual(first.args[0].full_url, retry.args[0].full_url)
        self.open.reset_mock()
        self.open.side_effect = HTTPError('', 502, 'gateway', {}, None)
        with self.assertRaisesRegex(RuntimeError, 'HTTP 502'):
            self.fetch()
        self.assertEqual(self.open.call_count, 2)
        self.open.reset_mock()
        self.open.side_effect = HTTPError('', 503, 'busy', {'Retry-After': '60'}, None)
        with self.assertRaisesRegex(RuntimeError, 'HTTP 503'):
            self.fetch()
        self.open.assert_called_once()

    def test_cancellation_and_invalid_inputs_before_network(self):
        with self.assertRaises(InterruptedError):
            h40.fetch('h40b', self.scene, self.grid, False, lambda: True, self.progress.append)
        with self.assertRaises(ValueError):
            self.search('2026-12-15', '2026-12-14')
        with self.assertRaises(ValueError):
            h40.fetch('h40b', dict(self.scene, date='2026-12-15'), self.grid,
                      False, lambda: False, self.progress.append)
        self.open.assert_not_called()
