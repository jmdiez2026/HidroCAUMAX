"""IDENA 2024 WCS and native-grid validation, without network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs,urlsplit
from osgeo import gdal
import numpy as np
from caumax_consulta import navarra_mdt2 as nav
from caumax_consulta.dem_provider import _epsg
from caumax_consulta.local_mdt2 import LocalMdt2CoverageError

XML = f"""<wcs:CoverageDescriptions xmlns:wcs="{nav._NS['wcs']}" xmlns:gml="{nav._NS['gml']}">
<wcs:CoverageDescription><wcs:CoverageId>{nav.COVERAGE_ID}</wcs:CoverageId>
<gml:boundedBy><gml:Envelope srsName="{nav._CRS}" axisLabels="E N">
<gml:lowerCorner>539160.375 4639999.625</gml:lowerCorner>
<gml:upperCorner>686574.375 4796999.625</gml:upperCorner></gml:Envelope></gml:boundedBy>
<gml:RectifiedGrid><gml:offsetVector>2.0 0.0</gml:offsetVector>
<gml:offsetVector>0.0 -2.0</gml:offsetVector></gml:RectifiedGrid>
</wcs:CoverageDescription></wcs:CoverageDescriptions>"""

class NavarraTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.dest = self.folder/'output.tif'
        self.bounds = (610000,4740000,612008,4740010)
        self.wkt = _epsg(25830).ExportToWkt()
        self.calls = []

    def fixture(self, url, path, limit, deadline, cancelled):
        params = parse_qs(urlsplit(url).query)
        self.calls.append(params)
        if params['REQUEST']==['DescribeCoverage']:
            path.write_text(XML)
        else:
            assert params['COVERAGEID']==[nav.COVERAGE_ID]
            w,e=[float(x) for x in params['SUBSET'][0][2:-1].split(',')]
            s,n=[float(y) for y in params['SUBSET'][1][2:-1].split(',')]
            width,height=round((e-w)/2),round((n-s)/2)
            ds=gdal.GetDriverByName('GTiff').Create(str(path),width,height,1,gdal.GDT_Float32)
            ds.SetGeoTransform((w,2,0,n,0,-2))
            ds.SetSpatialRef(_epsg(25830))
            band=ds.GetRasterBand(1)
            band.SetNoDataValue(-9999)
            # Use coordinates rather than a tile constant to verify both sides of seam.
            values=700+np.arange(width)*.1+(w-610000)*.05
            band.WriteArray(np.tile(values,(height,1)))
            band=ds=None
        return path.stat().st_size

    def test_native_mosaic_covers_window_and_records_2024_source(self):
        progress=[]
        with patch.object(nav,'_request',side_effect=self.fixture):
            nav.prepare_navarra_mdt2(self.bounds,self.wkt,self.dest,progress=progress.append)
        self.assertEqual(len(self.calls),3)
        ds=gdal.Open(str(self.dest))
        self.assertEqual(ds.GetGeoTransform(),(610000,2,0,4740010,0,-2))
        self.assertEqual((ds.RasterXSize,ds.RasterYSize),(1004,5))
        self.assertEqual(ds.GetMetadataItem('MDT_PROVIDER'),nav.PROVIDER)
        self.assertEqual(ds.GetMetadataItem('MDT_VALID_PIXEL_FRACTION'),'1')
        np.testing.assert_allclose(ds.ReadAsArray()[0],700+np.arange(1004)*.1,rtol=1e-6)
        self.assertEqual((progress[0],progress[-1]),(0,100))
        self.assertEqual(progress,sorted(progress))
        ds=None

    def test_wrong_grid_and_nodata_leave_previous_result_untouched(self):
        self.dest.write_bytes(b'old terrain')
        for mode in ('wrong','nodata'):
            def bad(url,path,limit,deadline,cancelled):
                size=self.fixture(url,path,limit,deadline,cancelled)
                if path.suffix=='.tif':
                    ds=gdal.Open(str(path),gdal.GA_Update)
                    if mode=='wrong':
                        gt=list(ds.GetGeoTransform());gt[1]=5;ds.SetGeoTransform(gt)
                    else:
                        ds.GetRasterBand(1).Fill(-9999)
                    ds=None
                return size
            with self.subTest(mode=mode),patch.object(nav,'_request',side_effect=bad):
                with self.assertRaises((nav.NavarraMdt2Unavailable,LocalMdt2CoverageError)):
                    nav.prepare_navarra_mdt2(self.bounds,self.wkt,self.dest)
            self.assertEqual(self.dest.read_bytes(),b'old terrain')

    def test_outside_and_cancelled_do_not_access_network(self):
        outside=(420000,4660000,420100,4660100)
        self.assertFalse(nav.can_try_navarra_mdt2(outside,self.wkt))
        self.assertTrue(nav.can_try_navarra_mdt2(self.bounds,self.wkt))
        with patch.object(nav,'_request',side_effect=AssertionError('unexpected network')):
            with self.assertRaises(nav.NavarraMdt2Unavailable):
                nav.prepare_navarra_mdt2(outside,self.wkt,self.dest)
            with self.assertRaises(InterruptedError):
                nav.prepare_navarra_mdt2(self.bounds,self.wkt,self.dest,cancelled=lambda:True)
