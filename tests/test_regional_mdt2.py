"""Exercise the regional tile catalogue and actual native-resolution GDAL mosaics."""

from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import URLError

import numpy as np
from osgeo import gdal

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta import regional_mdt2 as regional
from caumax_consulta.dem_provider import _epsg


INDEX = regional.REGIONAL_MDT2_INDEX
BASE = 'https://ss3.scayle.es/lidaroutput/mdt02/integrado/'
WEST = BASE + 'mdt02_338_4602.tiff'
EAST = BASE + 'mdt02_340_4602.tiff'
AWAY = BASE + 'mdt02_344_4602.tiff'


class Response(BytesIO):
    def __init__(self, content, length=None):
        super().__init__(content)
        self.headers = {'Content-Length': str(len(content) if length is None else length)}


class RegionalMdt2Tests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix='hidrocaumax_regional_test_')
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.destination = self.folder / 'mdt.tif'
        self.bounds = (339994, 4600600, 340004, 4600606)
        self.wkt = _epsg(25830).ExportToWkt()

    def tile(self, value, left, top=4602000, epsg=None):
        path = self.folder / f'source_{left}_{top}.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), 1000, 1000, 1, gdal.GDT_Float32,
                                                      options=['COMPRESS=DEFLATE'])
        dataset.SetGeoTransform((left, 2, 0, top, 0, -2))
        if epsg:
            dataset.SetSpatialRef(_epsg(epsg))
        band = dataset.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.Fill(value)
        band = dataset = None
        return path.read_bytes()

    def network(self, index, **kwargs):
        self.urls = []
        replies = dict(kwargs.get('tiles', {}))
        replies[INDEX] = index if isinstance(index, bytes) else '\n'.join(index).encode('ascii')

        def respond(request, timeout):
            self.urls.append(request.full_url)
            self.assertGreater(timeout, 0)
            data = replies[request.full_url]
            if isinstance(data, Exception):
                raise data
            return data if isinstance(data, Response) else Response(data)

        return patch.object(regional._OPENER, 'open', side_effect=respond)

    def prepare(self, **kwargs):
        return regional.prepare_regional_mdt2(self.bounds, self.wkt, self.destination, **kwargs)

    def test_intersection_check_does_not_access_the_network(self):
        with patch.object(regional._OPENER, 'open', side_effect=AssertionError('unexpected network request')):
            self.assertTrue(regional.can_try_regional_mdt2(self.bounds, self.wkt))
            self.assertFalse(regional.can_try_regional_mdt2((450000, 4100000, 451000, 4101000), self.wkt))
            self.assertFalse(regional.can_try_regional_mdt2(self.bounds, ''))
            self.assertFalse(regional.can_try_regional_mdt2((0, 0, 0, 1), self.wkt))

    def test_downloads_only_intersecting_official_tiles_and_keeps_native_values(self):
        west = self.tile(705.25, 338000)
        east = self.tile(709.75, 340000, epsg=25830)
        progress = []
        with self.network([AWAY, EAST, WEST, WEST, 'https://externo.invalid/mdt02_338_4602.tiff'],
                          tiles={WEST: west, EAST: east}):
            self.assertEqual(self.prepare(progress=progress.append), self.destination)
        self.assertEqual(self.urls, [INDEX, WEST, EAST])
        self.assertEqual(progress, sorted(progress))
        self.assertEqual((progress[0], progress[-1]), (0, 100))
        raster = gdal.Open(str(self.destination))
        self.assertEqual(raster.GetGeoTransform(), (339994, 2, 0, 4600606, 0, -2))
        self.assertTrue(raster.GetSpatialRef().IsSame(_epsg(25830)))
        self.assertIn('SCAYLE', raster.GetMetadataItem('MDT_PROVIDER'))
        self.assertIn('CC BY', raster.GetMetadataItem('MDT_ATTRIBUTION'))
        np.testing.assert_array_equal(raster.ReadAsArray(), np.tile([705.25] * 3 + [709.75] * 2, (3, 1)))
        raster = None
        self.assertEqual((self.folder / 'source_338000_4602000.tif').read_bytes(), west)

    def test_ascii_fallback_combines_partial_quadrants_when_tiff_missing(self):
        # The west tile is absent from the integrated index. Two published
        # flight sheets jointly cover it, with NoData in the opposite halves.
        self.bounds=(338000,4601992,338008,4602000)
        west_a='https://ss3.scayle.es/lidaroutput/mdt02/ce/338_4602.asc'
        west_b='https://ss3.scayle.es/lidaroutput/mdt02/ne/338_4602.asc'
        def ascii_tile(value,left_half,name):
            raster=self.folder/(name+'.tif')
            ds=gdal.GetDriverByName('GTiff').Create(str(raster),1000,1000,1,gdal.GDT_Float32)
            ds.SetGeoTransform((338000,2,0,4602000,0,-2))
            band=ds.GetRasterBand(1)
            band.SetNoDataValue(-9999)
            values=np.full((1000,1000),-9999,dtype=np.float32)
            if left_half:
                values[:,:2]=value
            else:
                values[:,2:]=value
            band.WriteArray(values)
            band=ds=None
            file=self.folder/(name+'.asc')
            out=gdal.Translate(str(file),str(raster),format='AAIGrid')
            out=None
            return file.read_bytes()
        files={west_a:ascii_tile(705,True,'a'),west_b:ascii_tile(710,False,'b')}
        files.update({u:(west_a if i==0 else west_b if i==1 else '# empty').encode() for i,u in enumerate(regional._ASC_INDEXES)})
        with self.network([AWAY],tiles=files):
            regional.prepare_extended_regional_mdt2(self.bounds,self.wkt,self.destination)
        raster=gdal.Open(str(self.destination))
        np.testing.assert_array_equal(raster.ReadAsArray(),np.tile([705,705,710,710],(4,1)))
        self.assertIn('ASC',raster.GetMetadataItem('MDT_PROVIDER'))
        self.assertIn(west_a,self.urls); self.assertIn(west_b,self.urls)
        raster=None

    def test_grid_naming_assigns_the_documented_western_utm_zone(self):
        self.bounds = (698002, 4660000, 698008, 4660004)
        self.wkt = _epsg(25829).ExportToWkt()
        tile_url = BASE + 'mdt02_698_4662.tiff'
        with self.network([tile_url], tiles={tile_url: self.tile(612, 698000, 4662000)}):
            self.prepare()
        raster = gdal.Open(str(self.destination))
        self.assertTrue(raster.GetSpatialRef().IsSame(_epsg(25829)))
        np.testing.assert_array_equal(raster.ReadAsArray(), np.full((2, 3), 612))
        raster = None

    def test_no_coverage_and_partial_coverage_do_not_replace_existing_product(self):
        self.destination.write_bytes(b'old terrain')
        for manifest, tiles in [([AWAY], {}), ([WEST], {WEST: self.tile(702, 338000)}),
                                ([WEST, EAST], {WEST: self.tile(702, 338000), EAST: self.tile(-9999, 340000)})]:
            with self.subTest(manifest=manifest), self.network(manifest, tiles=tiles):
                with self.assertRaises(regional.RegionalMdt2Unavailable):
                    self.prepare()
            self.assertEqual(self.destination.read_bytes(), b'old terrain')

    def test_preserves_error_category_when_service_response_is_invalid(self):
        west = self.tile(700, 338000)
        for manifest, tile_case in [(b'<html>Error</html>', {}),
                                    ([WEST], {WEST: URLError('offline')}),
                                    ([WEST], {WEST: Response(west, len(west) + 1)}),
                                    ([WEST], {WEST: self.tile(700, 340000)}),
                                    ([WEST], {WEST: self.tile(700, 338000, epsg=25829)})]:
            with self.subTest(manifest=manifest), self.network(manifest, tiles=tile_case):
                with self.assertRaises(regional.RegionalMdt2ServiceError):
                    self.prepare()
            self.assertFalse(self.destination.exists())

    def test_cancellation_and_cell_limit_stop_before_network(self):
        with patch.object(regional._OPENER, 'open', side_effect=AssertionError('unexpected network request')):
            with self.assertRaises(InterruptedError):
                self.prepare(cancelled=lambda: True)
            self.bounds = (330000, 4570000, 380000, 4620000)
            with self.assertRaisesRegex(ValueError, 'límite.*celdas'):
                self.prepare()
        self.assertFalse(self.destination.exists())


if __name__ == '__main__':
    unittest.main()
