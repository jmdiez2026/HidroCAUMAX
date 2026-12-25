"""MITECO WFS contracts, local metric clips and terminal errors without network."""
from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from osgeo import ogr, osr

from caumax_consulta import pfafstetter_data as pf
from caumax_consulta.dem_provider import _epsg


def feature(code, geometry, **extras):
    props = dict(cod_mar='A', cod_pfafcuen=code, cod_pfafrio='0010', nom_rio='Río de prueba',
                 area_ctr_km2=5.5, area_cu_km2=1000, long_tramo_m=5000)
    props.update(extras)
    return dict(type='Feature',geometry=json.loads(ogr.CreateGeometryFromWkt(geometry).ExportToJson()),
                properties=props)


def response(*features, **extras):
    result = dict(type='FeatureCollection',totalFeatures=len(features),
                  numberMatched=len(features),numberReturned=len(features),features=features,
                  crs={'type':'name','properties':{'name':'urn:ogc:def:crs:EPSG::25830'}})
    result.update(extras)
    return BytesIO(json.dumps(result).encode())


class PfafstetterDataTests(unittest.TestCase):
    def setUp(self):
        net = patch.object(pf,'urlopen')
        self.http = net.start()
        self.addCleanup(net.stop)
        self.geom = ogr.CreateGeometryFromWkt('POLYGON ((0 0,10 0,10 10,0 10,0 0),'
                                              '(1 1,1 2,3 2,3 1,1 1))')
        self.basin = SimpleNamespace(geometry_wkb=self.geom.ExportToWkb(),
                                     crs_wkt=_epsg(25830).ExportToWkt(),outlet_x=9.,outlet_y=2.)
        self.left = feature('00101', 'POLYGON ((-5 -2,8 -2,8 12,-5 12,-5 -2))')
        self.right = feature('00102', 'POLYGON ((8 -1,13 -1,13 11,8 11,8 -1))',
                             nom_rio=' ',area_ctr_km2=None)

    def test_intersections_holes_clipped_length_and_request_scope(self):
        line = feature('00101', 'LINESTRING (-2 1.5,7 1.5)')
        outside = feature('00102', 'LINESTRING (11 0,13 2)')
        self.http.side_effect = [response(self.left,self.right),response(line,outside)]
        right,left = pf.classify(self.basin)
        self.assertTrue(right.outlet)
        self.assertFalse(left.outlet)
        self.assertEqual(right.name,'Sin nombre')
        self.assertEqual((left.name,left.code,left.river),('Río de prueba','A00101','A0010'))
        self.assertIsNone(right.area_km2)
        self.assertEqual(left.area_km2,5.5)
        self.assertEqual((left.inside_m2,right.inside_m2),(78.,20.))
        self.assertEqual(len(left.polygons),1)
        self.assertEqual(len(left.polygons[0]),2)
        self.assertEqual(len(left.polygons[0][0][0]),2)
        self.assertEqual(left.polygons[0][0][0],left.polygons[0][0][-1])
        self.assertEqual((left.length_m,len(left.lines)),(5.,2))
        self.assertEqual((right.length_m,right.lines),(0.,()))
        self.assertEqual(self.http.call_count,2)
        for call,layer in zip(self.http.call_args_list,('subcuencas_pfaf_cx','rios_pfaf_cx')):
            url = urlsplit(call.args[0].full_url)
            params = parse_qs(url.query)
            self.assertEqual(url.hostname,'gis.miteco.gob.es')
            self.assertEqual(params['typeNames'],['agua:'+layer])
            self.assertEqual(params['bbox'],['0.0,0.0,10.0,10.0,EPSG:25830'])
            self.assertEqual(params['srsName'],['EPSG:25830'])
            self.assertGreater(call.kwargs['timeout'],0)

    def test_multipart_and_empty_river_layer(self):
        poly = feature('00105','MULTIPOLYGON (((0 5,0 8,2 8,2 5,0 5)),'
                               '((8 5,8 8,10 8,10 5,8 5)))')
        self.http.side_effect = [response(poly),response(crs=None)]
        record, = pf.classify(self.basin)
        self.assertEqual(len(record.polygons),2)
        self.assertEqual((record.inside_m2,record.length_m),(12.,0.))

    def test_geometries_reprojected_to_basin_not_left_in_wfs_crs(self):
        a,b = _epsg(25830),_epsg(25829)
        transform = osr.CoordinateTransformation(a,b)
        active = ogr.CreateGeometryFromWkt('POLYGON ((300000 4500000,300000 4500100,'
            '300100 4500100,300100 4500000,300000 4500000))')
        active.Transform(transform)
        x,y,_ = transform.TransformPoint(300050,4500050)
        self.basin = SimpleNamespace(geometry_wkb=active.ExportToWkb(),crs_wkt=b.ExportToWkt(),
                                     outlet_x=x,outlet_y=y)
        poly = feature('00109','POLYGON ((299990 4499990,299990 4500110,'
                       '300110 4500110,300110 4499990,299990 4499990))')
        line = feature('00109','LINESTRING (299990 4500050,300110 4500050)')
        self.http.side_effect = [response(poly),response(line)]
        record, = pf.classify(self.basin)
        self.assertTrue(record.outlet)
        self.assertAlmostEqual(record.inside_m2,active.GetArea(),places=3)
        self.assertAlmostEqual(record.length_m,100,delta=.5)
        self.assertAlmostEqual(record.lines[0][0][0],x,delta=60.)
        bbox = parse_qs(urlsplit(self.http.call_args_list[0].args[0].full_url).query)['bbox'][0]
        self.assertAlmostEqual(float(bbox.split(',')[0]),300000,delta=10.)

    def test_no_coverage_and_no_assignment_to_wrong_code(self):
        touching = feature('00100','POLYGON ((-1 0,-1 10,0 10,0 0,-1 0))')
        self.http.side_effect = [response(touching),response()]
        self.assertEqual(pf.classify(self.basin),())
        unmatched = feature('00109','LINESTRING (0 6,5 6)')
        self.http.side_effect = [response(self.left),response(unmatched)]
        row,crossing = pf.classify(self.basin)
        self.assertFalse(row.lines)
        self.assertEqual((crossing.code,crossing.inside_m2,crossing.length_m),('A00109',0.,5.))
        self.assertFalse(crossing.polygons)

    def test_refuse_partial_invalid_or_inconsistent_results(self):
        for bad in (response(self.left,numberMatched=2),response(self.left,crs=None),
                    response(self.left,self.left),response(dict(self.left,geometry=None)),
                    response(dict(self.left,properties={})),BytesIO(b'{"type":'),
                    response(self.left,feature('00099','POLYGON ((0 0,5 0,5 10,0 10,0 0))'))):
            self.http.side_effect = [bad]
            with self.assertRaisesRegex(ValueError,'Pfafstetter'):
                pf.classify(self.basin)
        line = feature('00101','LINESTRING (0 6,5 6)',cod_pfafrio='0020')
        self.http.side_effect = [response(self.left),response(line)]
        with self.assertRaisesRegex(ValueError,'no coincide'):
            pf.classify(self.basin)

    def test_cancellation_and_network_limits(self):
        with self.assertRaises(InterruptedError):
            pf.classify(self.basin,lambda:True)
        self.http.assert_not_called()
        self.http.side_effect = [response(self.left)]
        with self.assertRaises(InterruptedError):
            pf.classify(self.basin,lambda:self.http.called)
        self.http.side_effect = [TimeoutError()]
        with self.assertRaisesRegex(ValueError,'conexión'):
            pf.classify(self.basin)
        self.http.side_effect = [response(self.left)]
        with patch.object(pf,'_MAX_BYTES',10),self.assertRaisesRegex(ValueError,'MiB'):
            pf.classify(self.basin)
