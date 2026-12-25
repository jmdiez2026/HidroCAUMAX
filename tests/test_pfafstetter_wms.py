"""Contracts for the two MITECO WMS operations and partial results."""
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from caumax_consulta import pfafstetter as pf
from caumax_consulta.dem_provider import _epsg


class PfafstetterWmsTests(unittest.TestCase):
    def setUp(self):
        self.basin = SimpleNamespace(crs_wkt=_epsg(25830).ExportToWkt(),
                                     outlet_x=354219.,outlet_y=4618655.)
        self.bounds = (354189.,4618640.,354249.,4618670.)

    def test_crossing_without_matching_polygon_is_selectable_as_a_line(self):
        row = SimpleNamespace(polygons=(),lines=(((0,0),(0,10),(10,10)),))
        result = pf.Official(rows=(row,))
        result.prepare()
        self.assertEqual(result.locate(.5,4,1),0)
        self.assertIsNone(result.locate(5,5,1))

    @patch.object(pf,'urlopen')
    def test_feature_info_at_outlet_preserves_prefix_and_all_codes(self,http):
        http.return_value = BytesIO(('Results for FeatureType\n------------\n'
            'cod_mar = A\ncod_pfafrio = 0004\nnom_rio = Río principal\n------------\n'
            'cod_mar = A\ncod_pfafcuen = 000411\nnom_rio = Uno\n------------\n'
            'cod_mar = M\ncod_pfafcuen = 000412\nnom_rio = Dos\n------------\n').encode())
        self.assertEqual(pf.identify(self.basin),('Río principal · A0004','Uno · A000411 / Dos · M000412'))
        url = urlsplit(http.call_args.args[0].full_url)
        self.assertEqual(url.hostname,'gis.miteco.gob.es')
        params = parse_qs(url.query)
        self.assertEqual(params['request'],['GetFeatureInfo'])
        self.assertEqual(params['x'],params['y'])
        self.assertEqual(params['x'],['50'])
        self.assertEqual(params['srs'],['EPSG:25830'])
        self.assertEqual(params['bbox'],['354218.5000,4618654.5000,354219.5000,4618655.5000'])
        self.assertEqual(params['query_layers'],['cuencas_rios_comp_pfaf,subcuencas_pfaf_cx'])

    @patch.object(pf,'_get')
    def test_wms_context_rejects_exception_or_different_dimensions(self,get):
        header = b'\x89PNG\r\n\x1a\n'+bytes(8)
        side = (1200).to_bytes(4,'big')
        get.return_value = header+side*2
        extent,image = pf.context_map(self.basin,self.bounds)
        self.assertEqual(extent,(353419.,4617855.,355019.,4619455.))
        self.assertEqual(image,get.return_value)
        params = get.call_args.args[0]
        self.assertEqual(params['request'],'GetMap')
        self.assertEqual(params['layers'],'cuencas_rios_comp_pfaf,subcuencas_pfaf_cx,rios_pfaf_cx')
        for get.return_value in (b'<ServiceException/>',header+side+bytes(4)):
            with self.assertRaisesRegex(ValueError,'WMS'):
                pf.context_map(self.basin,self.bounds)
        with self.assertRaisesRegex(ValueError,'cierre'):
            pf.identify(self.basin)

    @patch('caumax_consulta.pfafstetter_data.classify')
    @patch.object(pf,'identify')
    @patch.object(pf,'context_map')
    def test_wfs_failure_keeps_wms_identification_without_local_lengths(self,context,identify,classify):
        context.return_value = (self.bounds,b'image')
        identify.return_value = ('Duero · A1004','Tramo · A10041')
        classify.side_effect = ValueError('Respuesta parcial')
        task = pf.OfficialTask(self.basin,self.bounds,None)
        self.assertTrue(task.run())
        self.assertEqual(task.result.principal,'Duero · A1004')
        self.assertEqual(task.result.png,b'image')
        self.assertEqual(task.result.rows,())
        self.assertIn('Respuesta parcial',task.result.notice)
        self.assertIn('WFS',task.result.notice)

    @patch('caumax_consulta.pfafstetter_data.classify')
    @patch.object(pf,'_get',side_effect=TimeoutError())
    def test_wms_failure_does_not_discard_clips_or_identify_by_guess(self,get,classify):
        classify.return_value = (object(),)
        task = pf.OfficialTask(self.basin,self.bounds,None)
        self.assertTrue(task.run())
        self.assertEqual(task.result.rows,classify.return_value)
        self.assertFalse(task.result.principal)
        self.assertFalse(task.result.png)
        self.assertIn('WMS',task.result.notice)
        task.cancel()
        self.assertFalse(task.run())
        classify.assert_called_once()
