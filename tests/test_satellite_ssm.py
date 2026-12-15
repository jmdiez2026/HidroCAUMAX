"""Offline tests of the public STAC contract and the original packed SSM GeoTIFF."""
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import numpy as np
from osgeo import gdal, osr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import satellite_ssm as ssm


KEY = 's1_ssm'
DAY = '2025-08-31'
IDENTIFIER = 'c_gls_SSM1km_202508310000_CEURO_S1CSAR_V1.2.1_cog'
FILENAME = 'c_gls_SSM1km-SSM_202508310000_CEURO_S1CSAR_V1.2.1.tiff'
URL = ('https://download.dataspace.copernicus.eu/odata/v1/'
       f'Products(c5cb5860-df22-4604-b329-cf8bbcaae319)/Nodes({IDENTIFIER})/Nodes({FILENAME})/$value')
SCENE = dict(product=KEY, date=DAY, id=IDENTIFIER, filename=FILENAME, href=URL)


def _catalogue():
    return dict(links=[], features=[dict(
        collection='clms_ssm_europe_1km_daily_v1_cog', id=IDENTIFIER,
        properties={'datetime': DAY + 'T00:00:00.000000Z'},
        assets={'ssm': {'data_type': 'uint8', 'raster:scale': .5, 'nodata': 255.,
                        'alternate': {'https': {'href': URL}}}})])


def _grid():
    source, target = osr.SpatialReference(), osr.SpatialReference()
    source.ImportFromEPSG(4326)
    target.ImportFromEPSG(3857)
    source.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(source, target)
    x, y, _ = transform.TransformPoint(0., 45.)
    step = transform.TransformPoint(1 / 112, 45.)[0] - x
    dy = y - transform.TransformPoint(0., 45. - 1 / 112)[1]
    return dict(width=12, height=1, wkt=target.ExportToWkt(), gt=(x, step, 0., y, 0., -dy))


def _fixture(path):
    # Sparse TIFF with one populated tile of the native 1/112 degree grid.
    ds = gdal.GetDriverByName('GTiff').Create(str(path), 6832, 4144, 1, gdal.GDT_Byte,
                                              options=['TILED=YES', 'SPARSE_OK=YES'])
    ds.SetGeoTransform((-11., 1 / 112, 0., 72., 0., -1 / 112))
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(4326)
    ds.SetProjection(crs.ExportToWkt())
    band = ds.GetRasterBand(1)
    band.SetScale(.5)
    band.SetNoDataValue(255)
    row = np.array([[0, 1, 100, 200, 201, 241, 242, 251, 252, 253, 254, 255]], dtype=np.uint8)
    band.WriteArray(row, 11 * 112, 27 * 112)
    band = ds = None


class SoilMoistureTests(unittest.TestCase):
    def setUp(self):
        self.environment = self.enterContext(patch.dict(os.environ, {
            'HIDROCAUMAX_CDSE_' + k: '' for k in ('TOKEN', 'ACCESS_KEY', 'SECRET_KEY')}))
        self.opener = self.enterContext(patch.object(ssm, 'build_opener')).return_value.open
        self.grid = _grid()
        self.progress = []
        self.bounds = (-4.9, 41.1, -4.8, 41.2)
        self.cancel = lambda: False

    def _file(self):
        path = Path(self.enterContext(TemporaryDirectory())) / FILENAME
        _fixture(path)
        return path

    def _search(self, entries):
        self.opener.return_value = io.BytesIO(json.dumps(entries).encode())
        return ssm.search(KEY, self.bounds, '2025-08-30', DAY, 0, self.cancel)

    def _fetch(self, **kwargs):
        return ssm.fetch(KEY, SCENE, self.grid, True, self.cancel, self.progress.append, **kwargs)

    def test_only_published_dates_no_secret_or_location_in_search(self):
        self.environment['HIDROCAUMAX_CDSE_TOKEN'] = 'example'
        self.assertTrue(ssm.available_credentials())
        scenes = self._search(_catalogue())
        self.assertEqual(len(scenes), 1)
        for key, value in SCENE.items():
            self.assertEqual(scenes[0][key], value)
        req = self.opener.call_args.args[0]
        self.assertNotIn('Authorization', req.headers)
        opts = parse_qs(urlsplit(req.full_url).query)
        self.assertNotIn('bbox', opts)
        self.assertEqual(opts['collections'], ['clms_ssm_europe_1km_daily_v1_cog'])
        self.assertEqual(opts['datetime'], ['2025-08-30T00:00:00Z/2025-08-31T23:59:59Z'])
        self.assertNotIn('example', str(scenes))

    def test_invalid_or_partial_catalogue(self):
        data = _catalogue()
        data['features'][0]['assets']['ssm']['raster:scale'] = 1.
        with self.assertRaisesRegex(ValueError, 'codificación'):
            self._search(data)
        with self.assertRaisesRegex(ValueError, 'incompleta'):
            self._search(dict(links=[dict(rel='next')], features=[]))

    def test_area_dates_and_cancel_before_request(self):
        self.assertEqual(ssm.search(KEY, (-17., 27., -16., 28.), DAY, DAY, 100., self.cancel), [])
        with self.assertRaises(ValueError):
            ssm.search(KEY, self.bounds, '2023-08-01', DAY, 100., self.cancel)
        with self.assertRaises(InterruptedError):
            ssm.search(KEY, self.bounds, DAY, DAY, 0, lambda: True)
        with self.assertRaises(InterruptedError):
            ssm.fetch(KEY, SCENE, self.grid, False, lambda: True, self.progress.append)
        self.opener.assert_not_called()

    def test_local_and_remote_return_identical_saturation_and_masks(self):
        path = self._file()
        local = ssm.fetch_local(KEY, SCENE, self.grid, path, self.cancel, self.progress.append)
        self.opener.assert_not_called()
        self.assertEqual(local.dtype, np.float32)
        np.testing.assert_equal(local, [[0., .5, 50., 100.] + [np.nan] * 8])
        self.opener.return_value = io.BytesIO(path.read_bytes())
        np.testing.assert_equal(self._fetch(token='Bearer example'), local)
        req = self.opener.call_args.args[0]
        self.assertEqual(req.full_url, URL)
        self.assertEqual(req.headers['Authorization'], 'Bearer example')
        self.assertEqual(self.progress[-1], 100.)

    def test_other_file_or_no_pass(self):
        path = self._file()
        with self.assertRaisesRegex(ValueError, 'día seleccionado'):
            ssm.fetch_local(KEY, SCENE, self.grid, path.with_name(FILENAME.replace('SSM_', 'NOISE_')),
                            self.cancel, self.progress.append)
        self.grid['gt'] = (250000., 1000., 0., 4000000., 0., -1000.)
        with self.assertRaisesRegex(ValueError, 'No hay observaciones'):
            ssm.fetch_local(KEY, SCENE, self.grid, path, self.cancel, self.progress.append)
        self.opener.assert_not_called()

    def test_no_anonymous_or_untrusted_download(self):
        self.assertFalse(ssm.available_credentials())
        with self.assertRaisesRegex(ValueError, 'token'):
            self._fetch()
        for bad in (dict(href=URL.replace('download.', 'other.')), dict(date='2025-08-30'),
                    dict(href=URL.replace('-SSM_', '-NOISE_'))):
            with self.assertRaises(ValueError):
                ssm.fetch(KEY, {**SCENE, **bad}, self.grid, False, self.cancel, self.progress.append,
                          token='example')
        self.opener.assert_not_called()

    def test_denial_and_wrong_response(self):
        self.opener.side_effect = HTTPError(URL, 401, 'message', {}, io.BytesIO())
        with self.assertRaisesRegex(ValueError, 'Renueva') as error:
            self._fetch(token='example')
        self.assertNotIn('example', str(error.exception))
        self.opener.side_effect = None
        self.opener.return_value = io.BytesIO(b'<html>log in</html>')
        with self.assertRaisesRegex(ValueError, 'GeoTIFF'):
            self._fetch(token='example')

    def test_configured_s3_only_targets_the_original_ssm_asset(self):
        self.environment['HIDROCAUMAX_CDSE_ACCESS_KEY'] = 'example-id'
        self.assertFalse(ssm.available_credentials())
        self.environment['HIDROCAUMAX_CDSE_SECRET_KEY'] = 'test-secret'
        self.assertTrue(ssm.available_credentials())
        self.opener.return_value = io.BytesIO(self._file().read_bytes())
        with patch.object(ssm, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
            self._fetch()
        req = self.opener.call_args.args[0]
        self.assertEqual(urlsplit(req.full_url).hostname, 'eodata.dataspace.copernicus.eu')
        self.assertTrue(req.full_url.endswith(f'/2025/08/31/{IDENTIFIER}/{FILENAME}'))
        self.assertIn('example-id/20260101/default/s3/aws4_request', req.headers['Authorization'])
        self.assertNotIn('test-secret', str(req.headers))


if __name__ == '__main__':
    unittest.main()
