from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal,osr
from qgis.core import QgsApplication,QgsProject,QgsRasterLayer
from caumax_consulta import map_services as maps
from caumax_consulta import reference_weather as weather

class NewReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)
        cls.app.initQgis()

    def test_exact_catalogues(self):
        self.assertEqual(len(maps.CLIMATE_SERVICE.layers),24)
        self.assertEqual(len({(s.rcp,s.horizon,s.period) for s in maps.CLIMATE_SERVICE.layers}),24)
        self.assertEqual({s.layer_id for s in maps.WEATHER_SERVICE.layers},set(weather.PRODUCTS))
        self.assertEqual(len(maps.WEATHER_SERVICE.layers),10)
        service=next(s for s in maps.WMS_SERVICES if s.service_id=='igme')
        spec=next(s for s in service.layers if s.layer_id=='permeability_200')
        self.assertEqual(spec.name,'0')
        self.assertIn('IGME_Permeabilidad_200',spec.url)

    def test_latest_uses_actual_stamp_and_no_future(self):
        provider,_=weather.PRODUCTS['gibs_precipitation']
        now=datetime(2026,12,18,12,0,tzinfo=timezone.utc)
        scenes=[{'date':d,'product':'gibs_precipitation'} for d in ('2026-12-19','2026-12-17','2026-12-18')]
        def fetch(pid,scene,grid,*args):
            self.assertEqual(scene['date'],'2026-12-18')
            return np.full((4,grid['height'],grid['width']),255,dtype=np.uint8)
        with tempfile.TemporaryDirectory() as folder, patch.object(provider,'search',return_value=scenes), patch.object(provider,'fetch',side_effect=fetch):
            path,stamp,_=weather.latest_weather_image('gibs_precipitation',(400000,4600000,420000,4620000),folder,now=now)
            self.assertEqual(stamp,'2026-12-18')
            ds=gdal.Open(path)
            self.assertEqual(ds.RasterCount,4)
            self.assertEqual(ds.GetMetadataItem('OBSERVACION_UTC'),stamp)
            ds=None

    def test_climate_group_is_not_flat_and_retains_native_percentage(self):
        p=QgsProject.instance()
        old=set(p.mapLayers())
        crs=osr.SpatialReference();crs.ImportFromEPSG(25830)
        with tempfile.TemporaryDirectory() as folder:
            path=str(Path(folder)/'cc.tif')
            ds=gdal.GetDriverByName('GTiff').Create(path,2,2,1,gdal.GDT_Float32)
            ds.SetProjection(crs.ExportToWkt());ds.SetGeoTransform((400000,1000,0,4600000,0,-1000))
            ds.GetRasterBand(1).WriteArray(np.array([[-10,0],[20,5]],dtype=np.float32));ds=None
            try:
                spec=maps.CLIMATE_SERVICE.layers[0]
                with patch('caumax_consulta.climate_coverage.resolve_operational_sources',return_value=([(path,1.)],{})):
                    prepared,failures=maps._prepare_layers([(maps.CLIMATE_SERVICE,(spec,))],QgsRasterLayer)
                self.assertFalse(failures)
                self.assertEqual(len(prepared),1)
                maps._publish_layers(p,prepared,(maps.CLIMATE_SERVICE,))
                group=p.layerTreeRoot().findGroup('Cambio climático')
                self.assertIsNotNone(group)
                self.assertEqual(len(group.findLayers()),1)
                self.assertFalse(group.isVisible())
                self.assertEqual(group.findLayers()[0].layer().source(),path)
            finally:
                p.removeMapLayers(list(set(p.mapLayers())-old))
                maps.clear_reference_layers(p)
