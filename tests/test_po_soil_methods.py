"""Numerical comparison and provenance of CLC/SIOSE P0 hydrologic groups."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from osgeo import gdal, ogr, osr
from caumax_consulta.po_soil import calculate, normalise_choice, applied_basin_mean, choice_key
from caumax_consulta.internal_po import internal_po_statistics
from caumax_consulta.igme_hydrogeology import HydrogeologyFeature, HydrogeologyResult
from caumax_consulta.igme_hydrogeology_source import IGME_SOURCE_ID

def rectangle(x0,y0,x1,y1):
    return bytes(ogr.CreateGeometryFromWkt(f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))').ExportToWkb())

class TestPoSoil(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.folder=Path(self.temp.name)
        srs=osr.SpatialReference();srs.ImportFromEPSG(25830);self.wkt=srs.ExportToWkt()
        geom=rectangle(400050,4600050,400150,4600150)
        self.analysis=SimpleNamespace(geometry_wkb=geom,crs_wkt=self.wkt,area_m2=10000.,cell_width=25.,cell_height=25.)
        self.clc=SimpleNamespace(crs_wkt=self.wkt,buffered_features=(),features=[
            SimpleNamespace(geometry_wkb=geom,po_code='31200')])
        self.dem=self.raster('dem.tif',100.);self.soil=self.raster('soil.tif',3)
        f=HydrogeologyFeature('C-MA','Permeabilidad muy alta','',geom,'MUY ALTA')
        self.igme=HydrogeologyResult((),'',(f,),(),self.wkt,.01,0,0,IGME_SOURCE_ID)
    def raster(self,name,value):
        path=self.folder/name
        ds=gdal.GetDriverByName('GTiff').Create(str(path),8,8,1,gdal.GDT_Float32)
        ds.SetGeoTransform((400000,25,0,4600200,0,-25));ds.SetProjection(self.wkt);ds.GetRasterBand(1).Fill(value)
        ds=None
        return path
    def test_both_criteria_apply_exactly_one(self):
        sources=dict(hysogs=self.soil,igme=self.igme)
        checked=['hysogs','igme']
        records={}
        for active,group in [('hysogs','C'),('igme','A')]:
            path=self.folder/(active+'.tif')
            out=calculate(self.analysis,self.dem,sources,self.clc,path,dict(checked=checked,active=active))
            self.assertEqual(out['soil_method'],active)
            self.assertEqual({row['group'] for row in out['rows']},{group})
            self.assertEqual(set(out['soil_comparison']),set(checked))
            self.assertAlmostEqual(out['stats']['mean_mm'],out['soil_comparison'][active]['mean_mm'])
            ds=gdal.Open(str(path));self.assertEqual(ds.GetMetadataItem('HIDROCAUMAX_SOIL_METHOD'),active)
            ds=None
            stats=internal_po_statistics(self.analysis,path)
            self.assertEqual(stats['rows'],out['rows'])
            records[active]=out
        self.assertNotEqual(records['igme']['stats']['mean_mm'],records['hysogs']['stats']['mean_mm'])
        self.assertEqual(records['igme']['soil_comparison'],records['hysogs']['soil_comparison'])
        self.assertEqual(len(list(self.folder.glob('*.classes.tif'))),2)
    def test_igme_without_hysogs(self):
        out=calculate(self.analysis,self.dem,dict(hysogs=None,igme=self.igme),self.clc,
            self.folder/'only.tif',dict(checked=['igme','hysogs'],active='igme'))
        self.assertIsNotNone(out['stats']['mean_mm'])
        self.assertIsNone(out['soil_comparison']['hysogs']['mean_mm'])
        self.assertTrue(out['soil_comparison']['hysogs']['error'])
    def test_hysogs_four_groups_clip_and_selection(self):
        from caumax_consulta.soil_basin import clip_soil_categories,hysogs_map_selection
        import numpy as np
        src=gdal.Open(str(self.soil),gdal.GA_Update)
        raw=np.array([[1,2,3,4],[11,12,13,14]]*2,dtype=np.float32)
        src.GetRasterBand(1).WriteArray(raw,2,2)
        src=None
        target=self.folder/'ad.tif'
        clip_soil_categories(self.analysis,self.soil,target,summarize=True,four_groups=True)
        raster=gdal.Open(str(target))
        self.assertEqual(set(raster.ReadAsArray().flatten()),{1,2,3,4})
        self.assertEqual(raster.GetRasterBand(1).GetNoDataValue(),0)
        self.assertEqual((raster.ReadAsArray()==4).sum(),10)
        raster=None
        selected=hysogs_map_selection(self.analysis,self.soil,code=4,four_groups=True)
        self.assertAlmostEqual(ogr.CreateGeometryFromWkb(selected.geometry_wkb).GetArea(),6250)
        self.assertTrue(np.array_equal(gdal.Open(str(self.soil)).ReadAsArray()[2:6,2:6],raw))

    def test_rational_aggregate_of_two_basin_means(self):
        choice=dict(checked=['hysogs','igme'],active='igme')
        stats=dict(status='partial',mean_mm=34.70)
        info=dict(soil_method='igme',soil_comparison={
            'igme':dict(mean_mm=35), 'hysogs':dict(mean_mm=23.88)})
        for mode,expected in [('max',34.70),('min',23.88),('mean',29.29)]:
            selected=dict(choice,aggregate=mode)
            self.assertEqual(choice_key(selected),choice_key(choice))
            self.assertEqual(normalise_choice(selected)['aggregate'],mode)
            self.assertAlmostEqual(applied_basin_mean(selected,info,stats),expected)
            self.assertIsNone(applied_basin_mean(selected,{},stats))
            self.assertIsNone(applied_basin_mean(selected,info,dict(status='unavailable')))
        self.assertAlmostEqual(applied_basin_mean(choice,info,stats),34.70)
        with self.assertRaises(ValueError):
            normalise_choice(dict(checked=['igme'],active='igme',aggregate='mean'))

    def test_choice_validated(self):
        for bad in (dict(checked=[],active='igme'), dict(checked=['hysogs'],active='igme')):
            with self.assertRaises(ValueError):normalise_choice(bad)

if __name__=='__main__':unittest.main()
