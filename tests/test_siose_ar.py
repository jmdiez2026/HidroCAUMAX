from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from osgeo import ogr, osr, gdal
from caumax_consulta.siose_ar import read_inventory, make_cover, propose, RULES, NAMES
from caumax_consulta.internal_po import compute_internal_po


class SioseTests(unittest.TestCase):
    def test_equivalences(self):
        for code in NAMES:
            for attrs in [(), (31,), (32,), (47,), (31,32)]:
                codes, key = propose((int(code),attrs))
                if key:
                    self.assertIn(RULES[key].code,codes)
        self.assertEqual(propose((231,(31,)))[1],'22110')
        self.assertEqual(propose((232,(32,)))[1],'22320')
        for k in [(210,(31,)),(231,(31,32)),(320,()),(316,(47,)),(999,())]:
            self.assertIsNone(propose(k)[1])

    def test_gpkg_and_mixed_raster(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            ref = osr.SpatialReference()
            ref.ImportFromEPSG(25830)
            geom = ogr.CreateGeometryFromWkt('POLYGON ((400010 4500010,400030 4500010,400030 4500030,400010 4500030,400010 4500010))')
            analysis = SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()), crs_wkt=ref.ExportToWkt(),
                                       area_m2=400,cell_width=5,cell_height=5)
            path = folder / 'siose.gpkg'
            ds = ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
            for table, rows in [('T_POLIGONOS',[('p',)]),('T_VALORES',[('p',210,'31',60.),('p',231,'31',40.)])]:
                spatial = table=='T_POLIGONOS'
                layer = ds.CreateLayer('SAR_20_01_'+table,ref if spatial else None,
                                       ogr.wkbPolygon if spatial else ogr.wkbNone)
                for name,kind in [('ID_POLYGON',ogr.OFTString),('ID_COBERTURA',ogr.OFTInteger),
                                  ('ID_ATRIBUTOS',ogr.OFTString),('SUPERF_POR',ogr.OFTReal)][:len(rows[0])]:
                    layer.CreateField(ogr.FieldDefn(name,kind))
                for row in rows:
                    f = ogr.Feature(layer.GetLayerDefn())
                    for i,value in enumerate(row):
                        f.SetField(i,value)
                    if spatial:
                        f.SetGeometry(geom)
                    self.assertEqual(layer.CreateFeature(f),0)
                    f = None
                layer = None
            ds = None
            inventory = read_inventory(path,analysis)
            self.assertAlmostEqual(inventory[2][210,(31,)],240.)
            with self.assertRaises(ValueError):
                make_cover(inventory,{},analysis.crs_wkt)
            cover = make_cover(inventory,{(210,(31,)):'21100-cereales-R',(231,(31,)):'22110'},analysis.crs_wkt)
            for name,value in [('dem',100),('soil',3)]:
                ds = gdal.GetDriverByName('GTiff').Create(str(folder/(name+'.tif')),8,8,1,gdal.GDT_Float32)
                ds.SetGeoTransform((400000,5,0,4500040,0,-5))
                ds.SetProjection(ref.ExportToWkt())
                ds.GetRasterBand(1).Fill(value)
                ds = None
            target = folder/'po.tif'
            result = compute_internal_po(analysis,folder/'dem.tif',folder/'soil.tif',cover,target)
            self.assertAlmostEqual(result['stats']['mean_mm'],16.)
            self.assertTrue((gdal.Open(str(target)).ReadAsArray()==16).all())
