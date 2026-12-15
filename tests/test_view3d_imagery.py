"""3D imagery. Offline tests using real GDAL and synthetic public service replies."""
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import view3d_imagery as images


class ImageryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        self.grid = dict(width=8, height=8, wkt=crs.ExportToWkt(),
                         gt=(440000, 5, 0, 4474000, 0, -5))
        self.ortho = np.arange(8 * 8 * 3, dtype=np.uint8).reshape((8, 8, 3))
        self.days = ['2025-03-21', '2025-07-14']
        self.ticks = []

    def make(self, output='vista', **options):
        self.ticks.clear()
        result = images.prepare(self.grid, self.folder / output, lambda: False, self.ticks.append,
                                cache=self.folder / 'cache', **options)
        self.assertEqual(self.ticks, sorted(self.ticks))
        self.assertEqual(self.ticks[-1], 100)
        return result

    def fake_band(self, name, asset):
        pixel = 20 if name in ('scl', 'swir16') else 10
        side = 40 // pixel
        grid = images._grid(self.grid, pixel)
        ds = gdal.GetDriverByName('MEM').Create('', side, side, 1, gdal.GDT_UInt16)
        ds.SetProjection(grid['wkt'])
        ds.SetGeoTransform(grid['gt'])
        values = {'red': 2000, 'green': 1000, 'blue': 500, 'nir': 4000, 'swir16': 1000,
                  'scl': [[4, 9], [6, 4]]}
        arr = np.broadcast_to(np.asarray(values[name], dtype=np.uint16), (side, side)).copy()
        ds.GetRasterBand(1).WriteArray(arr)
        return ds

    def catalogue(self):
        assets = {k: dict(scale=.0001, offset=0., nodata=0.)
                  for k in ('red', 'green', 'blue', 'nir', 'swir16', 'scl')}
        return [dict(date=d, items=[dict(id='tile-' + d, cloud=2., assets=assets)])
                for d in reversed(self.days)]

    def test_all_products_jpeg_and_indices_share_the_footprint_and_are_cached(self):
        with patch.object(images, '_reachable', return_value=True), \
             patch.object(images, '_orthophoto', return_value=self.ortho), \
             patch.object(images.s2, '_open', side_effect=self.fake_band), \
             patch.object(images.s2, 'search', return_value=self.catalogue()):
            result = self.make()
        self.assertEqual(result['warnings'], [])
        self.assertEqual([s['date'] for s in result['scenes']], self.days)
        scene = result['scenes'][0]
        self.assertEqual(scene['natural'].shape, (4, 4, 3))
        self.assertEqual(scene['infra'].shape, (4, 4, 3))
        self.assertEqual(scene['ndmi'].shape, (2, 2))
        self.assertEqual(scene['ndvi'].shape, (4, 4))
        self.assertAlmostEqual(scene['ndvi'][0, 0], 1/3)
        self.assertAlmostEqual(scene['ndmi'][0, 0], .6)
        self.assertGreater(scene['infra'][0, 0, 0], scene['natural'][0, 0, 0])
        self.assertTrue(np.isnan(scene['ndmi'][0, 1]))
        self.assertTrue(np.isnan(scene['ndvi'][0, 3]))
        self.assertEqual(tuple(scene['infra'][0, 3]), (0, 0, 0))
        out = self.folder / 'vista'
        sources = json.loads((out / 'Fuentes_imagenes.json').read_text(encoding='utf-8'))
        self.assertEqual(len(sources), 9)
        for name in sources:
            self.assertTrue((out / name).is_file())
            ds = gdal.Open(str(out / name))
            self.assertEqual(images._bounds(dict(gt=ds.GetGeoTransform(), height=ds.RasterYSize,
                                                width=ds.RasterXSize)), images._bounds(self.grid))
            ds = None
        with patch.object(images, '_reachable', side_effect=AssertionError('unexpected network')):
            cached = self.make('nueva')
        self.assertEqual(cached['warnings'], [])
        np.testing.assert_array_equal(result['ortho'], cached['ortho'])
        for key in images._KEYS:
            np.testing.assert_array_equal(scene[key], cached['scenes'][0][key])

    def test_choose_existing_acquisitions_and_honour_explicit_date(self):
        grid = images._grid(self.grid, 10)
        values = np.full((4, 4), .4, np.float32)
        days = ['2022-01-20', *self.days]
        files = []
        for n, day in enumerate(days):
            path = self.folder / f'capa{n}.tif'
            images._save(path, grid, 'ndvi', day, values, 'Prueba')
            files.append(path)
        # Multiple project observations are sorted without mixing days.
        recent = self.make(files=files, online=False)
        self.assertEqual([row['date'] for row in recent['scenes']], self.days)
        historical = self.make('anterior', files=files, online=False, dates=days[:1])
        self.assertEqual([row['date'] for row in historical['scenes']], days[:1])

    def test_pnoa_only_keeps_usable_imagery_on_catalogue_failure(self):
        with patch.object(images, '_reachable', return_value=True), \
             patch.object(images, '_orthophoto', return_value=self.ortho), \
             patch.object(images.s2, 'search', side_effect=ValueError('Fuera de cobertura')):
            result = self.make()
        self.assertEqual(result['scenes'], [])
        np.testing.assert_array_equal(result['ortho'], self.ortho)
        self.assertTrue((self.folder / 'vista' / 'PNOA_MA.tif').exists())
        self.assertTrue(any('Fuera de cobertura' in w for w in result['warnings']))

    def test_existing_satellite_layers_ignore_delta_and_offer_partial_products(self):
        grid = images._grid(self.grid, 10)
        values = np.full((4, 4), .4, np.float32)
        src = self.folder / 'capa.tif'
        delta = self.folder / 'otra.tif'
        foreign = self.folder / 'lejos.tif'
        local = self.folder / '20250321_NDMI_20m.tif'
        images._save(src, grid, 'ndvi', self.days[0], values, 'Prueba')
        images._save(delta, grid, 'ndvi', self.days[1], values, 'Prueba')
        ds = gdal.Open(str(delta), gdal.GA_Update)
        ds.SetMetadataItem('DATE_A', self.days[0])
        ds = None
        images._save(foreign, dict(grid, gt=(445000, 10, 0., 4474000, 0., -10)),
                     'ndvi', self.days[1], values, 'Otra cuenca')
        images._save(local, images._grid(self.grid, 20), 'ndmi', self.days[0],
                     np.full((2, 2), -.1, np.float32), 'Prueba')
        ds = gdal.Open(str(local), gdal.GA_Update)
        ds.SetMetadata({})
        ds = None
        with patch.object(images, 'urlopen', side_effect=AssertionError('offline')):
            result = self.make(files=[src, delta, foreign, local], online=False)
        self.assertEqual(len(result['scenes']), 1)
        scene = result['scenes'][0]
        self.assertEqual(scene['date'], self.days[0])
        self.assertIsNone(scene['infra'])
        self.assertIsNone(scene['natural'])
        self.assertAlmostEqual(scene['ndmi'][0, 0], -.1)
        self.assertAlmostEqual(scene['ndvi'][0, 0], .4)
        self.assertIsNone(result['ortho'])

    def test_offline_unreachable_cancel_and_service_failure(self):
        with patch.object(images, 'urlopen', side_effect=OSError('Sin red')) as request:
            result = self.make()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(result['scenes'], [])
        self.assertIsNone(result['ortho'])
        with self.assertRaises(InterruptedError):
            images.prepare(self.grid, self.folder, lambda: True, self.ticks.append)
        with patch.object(images, '_reachable', return_value=True), \
             patch.object(images, '_orthophoto', side_effect=TimeoutError('Sin servicio')), \
             patch.object(images.s2, 'search', side_effect=ValueError('Sin cobertura')):
            result = self.make()
        self.assertTrue(any('Sin servicio' in w for w in result['warnings']))
        self.assertTrue(any('Sin cobertura' in w for w in result['warnings']))

    def test_wms_image_and_exact_bounds_on_odd_sized_grid(self):
        grid = images._grid(dict(self.grid, width=9, height=11), 10)
        self.assertEqual(images._bounds(grid), (440000, 4473945, 440045, 4474000))
        name = '/vsimem/ortho_hidrocaumax_test.jpg'
        source = gdal.GetDriverByName('MEM').Create('', 8, 8, 3, gdal.GDT_Byte)
        source.WriteArray(self.ortho.transpose(2, 0, 1))
        gdal.GetDriverByName('JPEG').CreateCopy(name, source)
        try:
            raw = bytes(gdal.VSIGetMemFileBuffer_unsafe(name))
        finally:
            gdal.Unlink(name)
        with patch.object(images, 'urlopen', return_value=BytesIO(raw)) as req:
            img = images._orthophoto(self.grid, lambda: False)
        query = parse_qs(urlsplit(req.call_args.args[0].full_url).query)
        self.assertEqual(query['CRS'], ['EPSG:25830'])
        self.assertEqual(query['LAYERS'], ['OI.OrthoimageCoverage'])
        self.assertEqual(tuple(map(float, query['BBOX'][0].split(','))), images._bounds(self.grid))
        self.assertEqual(img.shape, (8, 8, 3))
        with patch.object(images, 'urlopen', return_value=BytesIO(b'<ServiceException/>')):
            with self.assertRaises(ValueError):
                images._orthophoto(self.grid, lambda: False)
