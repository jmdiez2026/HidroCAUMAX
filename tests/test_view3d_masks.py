"""The offline viewer keeps the georeference and the basin on both index grids."""
from base64 import b64decode
import json
from pathlib import Path
import re
import tempfile
import unittest
import zlib

import numpy as np
from osgeo import gdal, osr

from caumax_consulta import view3d_imagery, view3d_scene


def _unpack(zone):
    raw = zlib.decompress(b64decode(zone['src']))
    return np.frombuffer(raw, dtype=np.uint8).reshape(zone['height'], zone['width'])


class View3DMasksTests(unittest.TestCase):
    def test_html_includes_both_index_masks_and_extent_without_imagery(self):
        mask = np.ones((7, 11), dtype=bool)
        mask[:2, :3] = mask[3:6, 4:7] = False
        gt = (500000., 5., 0., 4700000., 0., -5.)
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        grid = dict(width=11, height=7, gt=gt, wkt=crs.ExportToWkt())
        hydro = dict(mask=mask, directions=np.zeros_like(mask, np.uint8), outlet_rc=(6, 10),
                     threshold=1, stream_length_m=5., stream_count=1, method='D8',
                     order=mask.astype(np.uint8), path=[[500047.5, 4699967.5], [500052.5, 4699967.5]],
                     outlet=[500052.5, 4699967.5])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'Hidrologia').mkdir()
            dem, path = folder / 'test.tif', folder / 'scene.html'
            ds = gdal.GetDriverByName('GTiff').Create(str(dem), 11, 7, 1, gdal.GDT_Float32)
            ds.SetGeoTransform(gt)
            ds.SetProjection(grid['wkt'])
            ds.GetRasterBand(1).WriteArray(np.arange(mask.size).reshape(mask.shape))
            ds = None
            view3d_scene.write_scene(path, dem, hydro, {}, 'Ensayo', [], mask.sum()*25,
                                     lambda: False, lambda _: None)
            html = path.read_text(encoding='utf-8')
            self.assertNotIn('@@VIEW_', html)
            self.assertNotIn('<script src=', html)
            bar = html.partition('id="satProducts"')[2].partition('</div>')[0]
            self.assertEqual(re.findall(r'<button id="([^"]+)">([^<]+)</button>', bar), [
                ('h40b', 'Meteosat H40B'), ('ssm', 'Sentinel 1-SSM'), ('nbr', 'Sentinel 2-NBR'),
                ('ndvi', 'NDVI'), ('ndmi', 'NDMI')])
            self.assertIn('<option value="1" selected>1× real</option>', html)
            for control in ('datesBtn', 'areaBtn', 'guideBtn', 'saveScene', 'findDates', 'areasCsv'):
                self.assertEqual(html.count(f'id="{control}"'), 1)
            payload = html.partition('id="sceneData">')[2]
            data, _ = json.JSONDecoder().raw_decode(payload)
        self.assertEqual(data['scenes'], [])
        self.assertEqual(data['products'], {'h40b': [], 'ssm': []})
        self.assertEqual(data['gridInfo'], dict(width=11, height=7, gt=list(gt)))
        np.testing.assert_allclose(data['bbox'], view3d_imagery._lonlat(grid))
        west, south, east, north = data['bbox']
        self.assertAlmostEqual(west, -3.)
        self.assertLess(west, east)
        self.assertTrue(42 < south < north < 43)
        self.assertEqual(set(data['zones']), {'ndvi', 'ndmi'})
        np.testing.assert_array_equal(_unpack(data['zones']['ndvi']), mask[::2, ::2])
        np.testing.assert_array_equal(_unpack(data['zones']['ndmi']), mask[1::4, 1::4])

    def test_weather_zone_weights_follow_the_basin_even_on_partial_pixels(self):
        # 2 km x 1 km. Only one 5 m cell contributes in the eastern half.
        grid = dict(width=400, height=200, gt=(0., 5., 0., 1000., 0., -5.), wkt='')
        mask = np.ones((200, 400), bool)
        mask[:, 200:] = False
        mask[-1, -1] = True
        zone = view3d_scene._weather_zone(grid, mask)
        self.assertEqual((zone['width'], zone['height']), (2, 1))
        weights = np.frombuffer(zlib.decompress(b64decode(zone['src'])), dtype='<u4')
        np.testing.assert_array_equal(weights, [40000, 1])
        self.assertEqual(weights.sum(), mask.sum())

    def test_weather_values_keep_units_dates_and_nodata_without_overflow(self):
        obs = {'h40b': [dict(date='2026-03-16T00:10Z', values=np.array([[200., 0., np.nan]]))],
               'ssm': [dict(date='2026-03-11', values=np.array([[100., 54.123, 101.]]))]}
        products = view3d_scene._products({'products': obs}, dict(width=3, height=1))
        for key, expected in [('h40b', [200000, 0, -32768]), ('ssm', [100000, 54123, -32768])]:
            item, = products[key]
            self.assertEqual(item['date'], obs[key][0]['date'])
            np.testing.assert_array_equal(
                np.frombuffer(zlib.decompress(b64decode(item['src'])), dtype='<i4'), expected)

    def test_capped_and_small_grids_share_pixel_centres_with_mean(self):
        for rows, cols in ((2, 2), (9, 5101)):
            mask = np.arange(rows * cols).reshape(rows, cols) % 3 == 1
            grid = dict(width=cols, height=rows, gt=(0., 5., 0., 0., 0., -5.), wkt='')
            zones = view3d_scene._zones(grid, mask)
            for key, step in (('ndvi', 10), ('ndmi', 20)):
                target = view3d_imagery._grid(grid, step)
                inside = _unpack(zones[key])
                self.assertEqual(inside.shape, (target['height'], target['width']))
                self.assertLessEqual(max(inside.shape), 2048)
                self.assertTrue(np.all(inside <= 1))
                if inside.size > 1:
                    image = np.where(inside, .75, .25)
                    image.flat[0] = np.nan
                    scene = {'date': '2026-03-16', key: image}
                    result = view3d_scene._imagery({'scenes': [scene]}, mask, lambda: False)
                    item = result['scenes'][0][2 if key == 'ndvi' else 3]
                    self.assertEqual(item['mean'], .75)
