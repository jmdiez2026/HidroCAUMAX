"""Exercise the actual satellite download writer without contacting a provider."""
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from osgeo import ogr, osr
from qgis.core import QgsApplication

from caumax_consulta import satellite_archive as storage, satellite_output, satellite_sentinel
from caumax_consulta.satellite_area import StudyArea


class SatelliteArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / 'Consulta de la cuenca.hidrosat'
        self.out = self.root / 'Reapertura'
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25830)
        def poly(left, right):
            return bytes(ogr.CreateGeometryFromWkt(
                f'POLYGON(({left} 4200000,{right} 4200000,{right} 4200100,{left} 4200100,{left} 4200000))'
            ).ExportToWkb())
        self.area = StudyArea('caso',poly(400000,400100),srs.ExportToWkt(),
                              (400000,4200000,400100,4200100),(-4.,37.,-3.,38.),
                              20, .006, .01, poly(400020,400080))
        self.state = {'area':asdict(self.area), 'zone':'Cuenca', 'dates':('A', 'B'),
                      'edited':np.array([[1,2],[-1,4]],dtype=np.int8)}

    def example(self, key='s2_ndvi', pair=True):
        product = next(p for p in satellite_sentinel.PRODUCTS if p['id']==key)
        grid = self.area.grid(20)
        scenes = [{'date':'2024-07-01'}, {'date':'2024-10-01'}][:2 if pair else 1]
        def fetch(key, scene, *_):
            if key=='s2_rgb':
                return np.full((4,5,5), 255, np.uint8)
            return np.full((5,5), .7 if scene == scenes[0] else .1, np.float32)
        def fire(scene,*_):
            return {k:fetch(k,scene) for k in satellite_sentinel.FIRE_KEYS}
        with patch.object(satellite_sentinel,'fetch_fire',side_effect=fire):
            return satellite_output.download(SimpleNamespace(fetch=fetch),product,scenes,self.area,
                grid,self.root,False,lambda:False,lambda _:None)

    def test_roundtrip_offline_zones_and_original_files(self):
        result = self.example()
        original = result['folder']
        (original/'personal.txt').write_text('extra',encoding='utf-8')
        self.state['access_token'] = 'never save'
        storage.save_archive(self.path,result,self.state)
        with ZipFile(self.path) as z:
            self.assertNotIn('personal.txt',z.namelist())
            self.assertNotIn(b'never save',z.read('hidrosat.json'))
        moved = original.rename(self.root/'movida')
        restored, state = storage.load_archive(self.path,self.out)
        self.assertEqual(restored['grid'],result['grid'])
        self.assertEqual(restored['stats'],result['stats'])
        self.assertEqual(StudyArea(**state['area']),self.area)
        self.assertEqual(state['dates'],('A','B'))
        np.testing.assert_array_equal(state['edited'],self.state['edited'])
        self.assertEqual(restored['previews'],result['previews'])
        self.assertEqual(restored['emphasis'],result['emphasis'])
        for zone,values in result['zone_values'].items():
            np.testing.assert_array_equal(restored['zone_values'][zone],values)
        for row in result['rows']:
            self.assertEqual((restored['folder']/row['file']).read_bytes(),(moved/row['file']).read_bytes())
        again,_=storage.load_archive(self.path,self.out)
        self.assertNotEqual(again['folder'],restored['folder'])

    def test_rgb_single(self):
        result = self.example('s2_rgb',False)
        storage.save_archive(self.path,result,self.state)
        restored,_=storage.load_archive(self.path,self.out)
        self.assertEqual(restored['previews'],result['previews'])
        self.assertEqual(len(restored['rows']),1)

    def test_fire_proposal_and_auxiliaries(self):
        result = self.example('s2_nbr')
        self.assertTrue(result['fire']['ready'],result['fire'])
        from caumax_consulta.satellite_burn_io import _read
        band = result['folder'] / 'revision_incendios' / 'propuesta_automatica' / 'dnbr_incendio.tif'
        np.testing.assert_array_equal(_read(band,result['grid']),result['fire_classification']['dnbr'])
        storage.save_archive(self.path,result,self.state)
        restored,_=storage.load_archive(self.path,self.out)
        for key in ('classes','score','dnbr'):
            np.testing.assert_allclose(restored['fire_classification'][key],result['fire_classification'][key],
                                       equal_nan=True)
        for obs in result['fire']['observations']:
            for name in obs['files'].values():
                self.assertTrue((restored['folder']/name).is_file())

    def test_cancel_corruption_and_path_escape(self):
        result=self.example()
        self.path.write_bytes(b'old')
        with self.assertRaises(InterruptedError):
            storage.save_archive(self.path,result,self.state,cancelled=lambda:True)
        self.assertEqual(self.path.read_bytes(),b'old')
        with self.assertRaises(ValueError):
            storage.load_archive(self.path,self.out)
        storage.save_archive(self.path,result,self.state)
        with ZipFile(self.path,'a') as z:
            z.writestr('../outside','unsafe')
        with self.assertRaises(ValueError):
            storage.load_archive(self.path,self.out)
        self.assertEqual(list(self.out.iterdir()),[])
