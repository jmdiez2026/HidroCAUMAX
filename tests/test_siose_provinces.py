import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from osgeo import ogr, osr
from caumax_consulta.siose_provinces import (
    CATALOGUE_DATA, editions, import_package, local_package, manifest, provinces,
)
from caumax_consulta.siose_ar import read_inventory


def analysis(x0,x1):
    ref=osr.SpatialReference()
    ref.ImportFromEPSG(25830)
    geom=ogr.CreateGeometryFromWkt(f'POLYGON (({x0} 4500000,{x1} 4500000,{x1} 4500010,{x0} 4500010,{x0} 4500000))')
    return SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=ref.ExportToWkt(),
                           area_m2=(x1-x0)*10)


def database(path,a):
    ref=osr.SpatialReference()
    ref.ImportFromWkt(a.crs_wkt)
    ds=ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
    layer=ds.CreateLayer('T_POLIGONOS',ref,ogr.wkbPolygon)
    layer.CreateField(ogr.FieldDefn('ID_POLYGON',ogr.OFTString))
    f=ogr.Feature(layer.GetLayerDefn()); f.SetField('ID_POLYGON','same')
    f.SetGeometry(ogr.CreateGeometryFromWkb(a.geometry_wkb)); layer.CreateFeature(f)
    f=None; layer=None
    layer=ds.CreateLayer('T_VALORES',None,ogr.wkbNone)
    for name,kind in [('ID_POLYGON',ogr.OFTString),('ID_COBERTURA',ogr.OFTInteger),
                      ('ID_ATRIBUTOS',ogr.OFTString),('SUPERF_POR',ogr.OFTReal)]:
        layer.CreateField(ogr.FieldDefn(name,kind))
    f=ogr.Feature(layer.GetLayerDefn())
    for i,value in enumerate(('same',210,'31',100.)):
        f.SetField(i,value)
    layer.CreateFeature(f); f=None; layer=None; ds=None


class CatalogueTests(unittest.TestCase):
    def test_snapshot(self):
        rows=[line.split() for line in CATALOGUE_DATA.strip().splitlines()]
        ids=[c.split(':')[1] for r in rows for c in r[1:]]
        self.assertEqual(len(ids),92)
        self.assertEqual(len(set(ids)),92)
        for code in range(1,53):
            self.assertTrue(editions(str(code).zfill(2),''))
        self.assertEqual(editions('47','Valladolid')[0].year,2020)
        self.assertEqual(editions('25','Lleida')[0].year,2018)

    def test_exact_intersection_and_multiple_provinces(self):
        ref=osr.SpatialReference(); ref.ImportFromEPSG(4326)
        ref.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        a=analysis(400000,400020)
        src=osr.SpatialReference(); src.ImportFromWkt(a.crs_wkt)
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        def feature(code,x0,x1):
            geom=ogr.CreateGeometryFromWkb(analysis(x0,x1).geometry_wkb)
            geom.Transform(osr.CoordinateTransformation(src,ref))
            return dict(geometry=json.loads(geom.ExportToJson()),properties=dict(
                nationallevelname='Provincia',nationalcode='3407'+code+'00000',nameunit=code))
        data=dict(numberMatched=3,features=[feature('47',400000,400010),
                  feature('49',400010,400020),feature('05',401000,401010)])
        self.assertEqual(provinces(a,get=lambda _:data),[('47','47'),('49','49')])

    def test_import_and_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); cache=root/'cache'; cache.mkdir()
            packages=[editions('47','Valladolid')[0],editions('49','Zamora')[0]]
            files=[]
            for pkg,a in zip(packages,[analysis(400000,400010),analysis(400010,400020)]):
                src=root/('SAR'+str(pkg.year)+'_'+pkg.code+'_test.gpkg')
                database(src,a)
                zip_path=src.with_suffix('.ZIP')
                with zipfile.ZipFile(zip_path,'w') as archive:
                    archive.write(src,'../../original.gpkg')
                files.append(import_package(pkg,zip_path,cache))
                self.assertEqual(local_package(pkg,cache),files[-1])
                self.assertFalse((root/'original.gpkg').exists())
            path=manifest(packages,files,cache)
            inv=read_inventory(path,analysis(400000,400020))
            self.assertEqual(set(inv[0]),{'47:same','49:same'})
            self.assertAlmostEqual(sum(inv[2].values()),200.)
            files[0].touch()
            with self.assertRaisesRegex(ValueError,'ha cambiado'):
                read_inventory(path,analysis(400000,400020))


if __name__=='__main__':
    unittest.main()
