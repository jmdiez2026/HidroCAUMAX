"""Offline checks for the national sheet index and verified regional coverage."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

from caumax_consulta import national_mdt2 as national, peninsula_sources as resources
from caumax_consulta.dem_provider import _epsg, _transform_bounds


class NationalMDT02(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.out = self.folder/'result.tif'
        self.box = (440000,4473000,440008,4473008)
        self.wkt = _epsg(25830).ExportToWkt()

    def raster(self, name, x, y, values, step, epsg=25830):
        path = self.folder/name
        h,w = values.shape
        ds = gdal.GetDriverByName('GTiff').Create(str(path),w,h,1,gdal.GDT_Float32)
        ds.SetProjection(_epsg(epsg).ExportToWkt())
        ds.SetGeoTransform((x,step,0,y,0,-step))
        b = ds.GetRasterBand(1)
        b.SetNoDataValue(-9999)
        b.WriteArray(values)
        b = ds = None
        return path

    def test_exact_intersections_and_special_sheets(self):
        def sheet(code, x):
            ring = [[x,4472998],[x+5,4472998],[x+5,4473010],[x,4473010],[x,4472998]]
            return {'properties':{'numero':code},
                    'geometry':{'type':'Polygon','coordinates':[ring]}}
        features = [sheet('0559-4',440004),sheet('0559-3',440000),sheet('0559-4',440004),
                    sheet('0540-1',440010),sheet('0914C-1',440006),sheet('bad',440006)]
        with patch.object(national,'_features',return_value=features) as request:
            self.assertEqual(national.sheets(self.box), ('0559-3','0559-4','0914C-1'))
            self.assertIn('BBOX=440000,4473000,440008,4473008',request.call_args.args[0])

    def test_two_files_in_download_folder_are_joined_and_other_products_ignored(self):
        for i in range(2):
            self.raster(f'MDT02-ETRS89-HU30-0559-{i+3}-COB2.TIF',440000+4*i,4473008,
                        np.full((4,2),100+i),2)
        (self.folder/'MDT05-ETRS89-HU30-0559-3-COB2.tif').write_bytes(b'Not MDT02')
        (self.folder/'MDT02-ETRS89-HU30-0001-3-COB2.TIF').write_bytes(b'Other area')
        with patch.object(national,'_directories',return_value=[self.folder]), \
                patch.object(national,'sheets',return_value=('0559-3','0559-4')), \
                patch.object(national,'_regional',side_effect=AssertionError):
            national.prepare_mdt2(self.box,self.wkt,self.out)
        ds = gdal.Open(str(self.out))
        self.assertIn('CNIG',ds.GetMetadataItem('MDT_PROVIDER'))
        self.assertEqual(ds.GetMetadataItem('MDT_SOURCE_COUNT'),'2')
        np.testing.assert_array_equal(ds.ReadAsArray(),np.array([[100,100,101,101]]*4))

    def test_native_utm_west_and_east(self):
        for epsg,x,y in [(25829,540000,4750000),(25831,436000,4605000)]:
            with self.subTest(epsg=epsg):
                name = f'MDT02-ETRS89-H{epsg-25800}-0914C-1-COB2.tif'
                self.raster(name,x-32,y+32,np.full((32,32),epsg-25000),2,epsg)
                bounds = _transform_bounds((x,y,x+8,y+8),_epsg(epsg),_epsg(25830))
                with patch.object(national,'_directories',return_value=[self.folder]), \
                        patch.object(national,'sheets',side_effect=ConnectionError), \
                        patch.object(national,'_regional',side_effect=AssertionError):
                    national.prepare_mdt2(bounds,self.wkt,self.out)
                ds = gdal.Open(str(self.out))
                self.assertEqual(ds.GetGeoTransform()[1],2)
                self.assertTrue(np.all(ds.ReadAsArray()==epsg-25000))
                ds = None

    def test_missing_sheet_or_false_native_step_does_not_replace_active_grid(self):
        self.out.write_bytes(b'keep active grid')
        for step in (2,5):
            self.raster('MDT02-ETRS89-HU30-0559-4-COB2.tif',440000,4473008,np.ones((4,2)),step)
            with patch.object(national,'_directories',return_value=[self.folder]), \
                    patch.object(national,'sheets',return_value=('0559-3','0559-4')), \
                    patch.object(national,'_regional',return_value=()):
                with self.assertRaisesRegex(ValueError,'0559-3, 0559-4'):
                    national.prepare_mdt2(self.box,self.wkt,self.out)
            self.assertEqual(self.out.read_bytes(),b'keep active grid')

    def test_cancel_does_not_trigger_a_second_request(self):
        with patch.object(national,'_directories',return_value=[]), \
                patch.object(national,'_regional',return_value=[lambda *a,**k: self.cancel()]), \
                patch.object(national,'sheets',side_effect=AssertionError):
            with self.assertRaises(InterruptedError):
                national.prepare_mdt2(self.box,self.wkt,self.out)
        self.assertFalse(self.out.exists())

    def cancel(self):
        raise InterruptedError

    def test_regional_mean_is_four_valid_native_cells_or_nothing(self):
        values = np.arange(64,dtype=np.float32).reshape(8,8)+500
        for void in (False,True):
            if void:
                values[1,2]=-9999
            p=self.raster('eus.tif',440000,4473008,values,1)
            with patch.object(resources,'_read',return_value=p.read_bytes()):
                def run():
                    resources._prepare('Test',1,resources._EUS,self.box,self.wkt,
                                       self.out,lambda:False,lambda p:None)
                if void:
                    with self.assertRaisesRegex(ValueError,'NoData'):
                        run()
                else:
                    run()
                ds = gdal.Open(str(self.out))
                self.assertEqual(ds.GetGeoTransform(),(440000.,2.,0.,4473008.,0.,-2.))
                self.assertEqual(float(ds.GetMetadataItem('MDT_NATIVE_RESOLUTION_M')),1.)
                self.assertEqual(ds.GetMetadataItem('MDT_AGGREGATION'),'mean_2x2')
                self.assertEqual(ds.ReadAsArray()[0,0],504.5)
                ds = None

    def test_native_metre_preserves_every_elevation_and_rejects_coarser_input(self):
        values = np.arange(64,dtype=np.float32).reshape(8,8)+500
        path=self.raster('eus.tif',525000,4743008,values,1)
        bounds=(525000,4743000,525008,4743008)
        with patch.object(resources,'_read',return_value=path.read_bytes()):
            national.prepare_mdt1(bounds,self.wkt,self.out,lambda:False,lambda p:None)
        ds=gdal.Open(str(self.out))
        self.assertEqual(ds.GetGeoTransform(),(525000.,1.,0.,4743008.,0.,-1.))
        np.testing.assert_array_equal(ds.ReadAsArray(),values)
        ds=None
        with self.assertRaises(ValueError):
            resources._prepare('Test',2,resources._ICGC,bounds,self.wkt,
                               self.out,lambda:False,lambda p:None,output_step=1)

    def test_native_half_metre_uses_the_catalonia_coverage(self):
        bounds = (828000, 4677000, 828004, 4677004)
        values = np.arange(64, dtype=np.float32).reshape(8, 8) + 990
        tile = self.raster('icgc.tif', bounds[0], bounds[3], values, .5)

        def download_window(url, path, target, aligned, step, cancelled, progress, budget):
            self.assertTrue(url.endswith('model-elevacions-terreny-lidar-catalunya-50cm-2021-2023.tif'))
            self.assertEqual(step, .5)
            copyfile(tile, path)
            return True

        with patch.object(resources, '_clip', side_effect=download_window):
            national.prepare_fine_mdt(bounds, self.wkt, self.out, lambda: False, lambda _: None, step=.5)
        with gdal.Open(str(self.out)) as result:
            self.assertEqual(result.GetGeoTransform()[1:6], (.5, 0., bounds[3], 0., -.5))
            self.assertEqual(result.GetMetadataItem('MDT_NATIVE_RESOLUTION_M'), '0.5')
            np.testing.assert_array_equal(result.ReadAsArray(), values)
        self.assertEqual(list(resources.public_sources(self.box, output_step=.5)), [])

    def test_mask_unmarked_zeros_outside_geoEuskadi(self):
        path=self.raster('eus.tif',440000,4473008,np.zeros((8,8)),1)
        with patch.object(resources,'_read',return_value=path.read_bytes()):
            with self.assertRaisesRegex(ValueError,'cobertura'):
                list(resources._euskadi(self.box,self.folder,lambda:False,lambda p:None))

    def test_wfs_cannot_redirect_to_an_arbitrary_raster(self):
        props={'hoja':'0640','link_tif':'https://example.org/fake.tif'}
        with patch.object(resources,'_features',return_value=[{'properties':props}]):
            self.assertEqual(list(resources._icv_urls((734000,4420100,735000,4421500),
                                                      lambda:False)),[])

    def test_no_change_to_qgis_http_configuration_on_failure(self):
        key='GDAL_HTTP_TIMEOUT'
        old=gdal.GetThreadLocalConfigOption(key)
        with self.assertRaises(InterruptedError):
            with resources._http_settings():
                self.assertEqual(gdal.GetThreadLocalConfigOption(key),'25')
                raise InterruptedError
        self.assertEqual(gdal.GetThreadLocalConfigOption(key),old)
