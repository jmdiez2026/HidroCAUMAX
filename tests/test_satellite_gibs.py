"""Offline GIBS contract tests: no network or private geometry is used."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import satellite_gibs as gibs


def _png(pixels):
    """Produce a genuine RGBA PNG in memory for the GetMap fixture."""
    _, height, width = pixels.shape
    src = gdal.GetDriverByName('MEM').Create('', width, height, 4)
    for i, channel in enumerate(pixels, 1):
        src.GetRasterBand(i).WriteArray(channel)
        src.GetRasterBand(i).SetColorInterpretation(gdal.GCI_RedBand + i - 1)
    path = f'/vsimem/hidrocaumax_fixture_{uuid4().hex}.png'
    try:
        gdal.GetDriverByName('PNG').CreateCopy(path, src)
        return bytes(gdal.VSIGetMemFileBuffer_unsafe(path))
    finally:
        gdal.Unlink(path)


def _catalogue():
    extent = '2024-02-26/2024-02-29/P1D,2024-03-03,2024-03-05/2024-03-06/P1D'
    layers = ''.join(f'<Layer><Name>{name}</Name><Extent name="time">{extent}</Extent></Layer>'
                     for name in gibs._LAYERS.values())
    return f'<WMT_MS_Capabilities><Layer>{layers}</Layer></WMT_MS_Capabilities>'.encode()


class GibsTests(unittest.TestCase):
    key = 'gibs_lst_day'
    bounds = (-5., 39., -2., 42.)
    day = '2024-02-29'

    def setUp(self):
        self.enterContext(patch.object(gibs, '_CATALOGUE', None))
        self.requests = []
        self.network = self.enterContext(patch.object(gibs, 'urlopen', side_effect=self.respond))
        self.crs = osr.SpatialReference()
        self.crs.ImportFromEPSG(25830)
        self.grid = dict(width=24, height=16, wkt=self.crs.ExportToWkt(),
                         gt=(428000., 1000., 0., 4488000., 0., -1000.))
        self.cancelled = False
        self.progress = []
        self.empty = False

    def respond(self, request, timeout):
        parts = urlsplit(request.full_url)
        self.assertEqual(parts.scheme, 'https')
        self.assertEqual(parts.netloc, 'gibs.earthdata.nasa.gov')
        self.assertTrue(0 < timeout <= 30)
        params = dict((k, v[0]) for k, v in parse_qs(parts.query, keep_blank_values=True).items())
        self.requests.append(params)
        if params['REQUEST'] == 'GetCapabilities':
            return io.BytesIO(_catalogue())
        self.assertEqual(params['REQUEST'], 'GetMap')
        h, w = int(params['HEIGHT']), int(params['WIDTH'])
        pixels = np.zeros((4, h, w), dtype=np.uint8)
        pixels[0] = np.arange(w)
        pixels[1] = np.arange(h)[:, None]
        pixels[2] = 192
        if not self.empty:
            pixels[3, :, w//2:] = 255
        return io.BytesIO(_png(pixels))

    def search(self, first=day, last=day, key=key):
        return gibs.search(key, self.bounds, first, last, 0, lambda: self.cancelled)

    def fetch(self, **overrides):
        args = dict(product=self.key, scene={'date': self.day}, grid=self.grid, mask_clouds=True,
                    cancel=lambda: self.cancelled, progress=self.progress.append)
        return gibs.fetch(**dict(args, **overrides))

    def test_inclusive_dates_skip_gaps_and_reuse_only_the_global_catalogue(self):
        for item in gibs.PRODUCTS:
            self.assertTrue(item['id'].startswith('gibs_'))
            self.assertEqual(item['kind'], 'rgb')
            self.assertIn('sin valores brutos', item['note'])
            self.assertTrue(item['legend'].startswith('https://gibs.earthdata.nasa.gov/legends/'))
            rows = self.search('2024-02-28', '2024-03-05', item['id'])
            self.assertEqual([r['date'] for r in rows], [
                '2024-03-05', '2024-03-03', '2024-02-29', '2024-02-28'])
        self.assertEqual(self.search('2024-03-01', '2024-03-02'), [])
        self.assertEqual(self.search()[0]['date'], self.day)
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn('BBOX', self.requests[0])
        with self.assertRaises(ValueError):
            self.fetch(scene=dict(date='2024-03-01'))
        with self.assertRaises(ValueError):
            self.fetch(scene=dict(date=self.day, product='gibs_snow'))
        self.assertEqual(len(self.requests), 1)

    def test_wms_lon_lat_order_reprojection_preserves_colours_and_alpha(self):
        result = self.fetch(scene=self.search()[0])
        self.assertEqual(result.shape, (4, 16, 24))
        self.assertEqual(result.dtype, np.uint8)
        query = self.requests[-1]
        self.assertEqual(query['TIME'], self.day)
        self.assertEqual(query['VERSION'], '1.1.1')
        self.assertEqual(query['SRS'], 'EPSG:4326')
        self.assertEqual(query['LAYERS'], 'MODIS_Aqua_Land_Surface_Temp_Day')
        self.assertEqual(query['TRANSPARENT'], 'TRUE')
        self.assertEqual(query['FORMAT'], 'image/png')
        left, bottom, right, top = map(float, query['BBOX'].split(','))
        self.assertTrue(-5 < left < right < -2 and 39 < bottom < top < 42)
        w, h = int(query['WIDTH']), int(query['HEIGHT'])
        wgs = osr.SpatialReference()
        wgs.ImportFromEPSG(4326)
        for crs in (self.crs, wgs):
            crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        to_wgs = osr.CoordinateTransformation(self.crs, wgs)
        for row, col in ((1, 1), (6, 14), (10, 20), (14, 23)):
            x, y = gdal.ApplyGeoTransform(self.grid['gt'], col + .5, row + .5)
            lon, lat, _ = to_wgs.TransformPoint(x, y)
            j = int((lon - left) * w / (right - left))
            i = int((top - lat) * h / (top - bottom))
            self.assertEqual(list(result[:, row, col]), [j, i, 192, 255] if j >= w//2 else [0]*4)
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(self.progress[-1], 100.)

    def test_smap_has_distinct_products_coarse_resolution_and_no_numeric_rgb_claim(self):
        keys = {
            'gibs_smap_observed': 'SMAP_L3_Passive_Enhanced_Day_Soil_Moisture',
            'gibs_smap_surface': 'SMAP_L4_Analyzed_Surface_Soil_Moisture',
            'gibs_smap_root': 'SMAP_L4_Analyzed_Root_Zone_Soil_Moisture',
        }
        grid = dict(self.grid, width=8, height=8, gt=(400000., 9000., 0., 4500000., 0., -9000.))
        for key, layer in keys.items():
            item = gibs._BY_ID[key]
            self.assertEqual((item['category'], item['kind'], item['resolution']), ('soil', 'rgb', 9000))
            # Use a fully opaque fixture and retain the resolved GetMap request.
            with patch.object(gibs, '_decode', side_effect=lambda data, w, h: self.opaque(w, h)):
                image = self.fetch(product=key, scene=self.search(key=key)[0], grid=grid)
            self.assertEqual(image.shape, (4, 8, 8))
            self.assertEqual(self.requests[-1]['LAYERS'], layer)
            self.assertEqual(self.requests[-1]['TIME'], self.day)

    def opaque(self, width, height):
        ds = gdal.GetDriverByName('MEM').Create('', width, height, 4)
        for i in range(1, 5):
            band = ds.GetRasterBand(i)
            band.SetColorInterpretation(gdal.GCI_RedBand + i - 1)
            band.Fill(255)
        return ds

    def test_empty_images_service_errors_and_incorrect_sizes_do_not_produce_results(self):
        self.empty = True
        with self.assertRaisesRegex(ValueError, '2024-02-29.*píxeles visibles'):
            self.fetch()
        self.network.side_effect = lambda *a, **k: io.BytesIO(b'<ServiceException/>')
        with self.assertRaisesRegex(ValueError, 'PNG'):
            self.fetch()
        with self.assertRaisesRegex(ValueError, 'PNG'):
            gibs._decode(_png(np.zeros((4, 4, 4), dtype=np.uint8)), 5, 5)
        self.assertNotIn(100., self.progress)

    def test_limits_and_cancellation(self):
        for first, last in [('2024-01-01', '2025-01-01'), ('2024-02-31', self.day), ('2024-03-01', self.day)]:
            with self.assertRaises(ValueError):
                self.search(first, last)
        with self.assertRaises(ValueError):
            self.search(key='unknown')
        with self.assertRaises(ValueError):
            gibs.search(self.key, (0, 0, 0, 0), self.day, self.day, 0, lambda: False)
        self.cancelled = True
        with self.assertRaises(InterruptedError):
            self.search()
        self.network.assert_not_called()
        self.cancelled = False
        with self.assertRaises(ValueError):
            self.fetch(grid=dict(self.grid, width=4096, height=4096))
        self.assertEqual(len(self.requests), 1)
        with self.assertRaises(InterruptedError):
            self.fetch(progress=lambda p: setattr(self, 'cancelled', True))
        self.assertEqual(len(self.requests), 1)

    def test_failures_are_not_cached(self):
        self.network.side_effect = TimeoutError('sin conexión')
        with self.assertRaisesRegex(RuntimeError, 'NASA GIBS'):
            self.search()
        for xml in (b'<!ENTITY malicious>', b'<not-xml', b'<ServiceException/>'):
            self.network.side_effect = lambda *a, **k: io.BytesIO(xml)
            with self.assertRaises(ValueError):
                self.search()
        self.network.side_effect = self.respond
        self.assertEqual(len(self.search()), 1)
