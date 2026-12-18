"""CODIIGE is a separate catalogue; exact GML mosaic fractions feed P0."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from osgeo import ogr,osr,gdal
from caumax_consulta.siose_wfs import (CATALOG,FORMAT,tagged,default_rule,candidate_rules,parse_page,inventory,bounds_for)
from caumax_consulta.siose_ar import RULES,make_cover,propose,candidate_keys,read_inventory
from caumax_consulta.internal_po import compute_internal_po


def sample(parts):
    mosaic=''.join(f'<lcv:mosaic><lcv:LandCoverValue><lcv:class xlink:href="https://registro.idee.es/codelist/CODIIGEValue/{code}"/><lcv:coveredPercentage>{pct}</lcv:coveredPercentage></lcv:LandCoverValue></lcv:mosaic>' for code,pct in parts)
    return f'''<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:lcv="http://inspire.ec.europa.eu/schemas/lcv/4.0" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:xlink="http://www.w3.org/1999/xlink" numberMatched="1" numberReturned="1"><wfs:member><lcv:LandCoverUnit gml:id="one"><lcv:geometry><gml:Surface srsName="http://www.opengis.net/def/crs/EPSG/0/4258"><gml:patches><gml:PolygonPatch><gml:exterior><gml:LinearRing><gml:posList>42.600 -4.880 42.600 -4.878 42.602 -4.878 42.602 -4.880 42.600 -4.880</gml:posList></gml:LinearRing></gml:exterior></gml:PolygonPatch></gml:patches></gml:Surface></lcv:geometry><lcv:landCoverObservation><lcv:LandCoverObservation>{mosaic}<lcv:observationDate>2016-01-01T00:00:00</lcv:observationDate></lcv:LandCoverObservation></lcv:landCoverObservation></lcv:LandCoverUnit></wfs:member></wfs:FeatureCollection>'''.encode()

class WfsTests(unittest.TestCase):
    def test_namespace_and_all_candidates(self):
        self.assertEqual(len(CATALOG),46)
        self.assertEqual(default_rule(tagged(312)),'31200')
        self.assertIn('31120',propose((312,()))[0])
        self.assertNotIn('31120',propose((tagged(312),()))[0])
        self.assertIsNone(default_rule(tagged(353)))
        self.assertIsNone(default_rule(tagged(999)))
        for c in CATALOG:
            self.assertTrue(candidate_rules(tagged(c)))
            self.assertTrue(set(candidate_keys((tagged(c),())))<=RULES.keys())
    def test_gml_validation(self):
        data,count=parse_page(sample([(312,60),(210,40)]),lambda:False)
        self.assertEqual(count,1)
        self.assertEqual(data['one']['parts'],[[210,.4],[312,.6]])
        with self.assertRaises(ValueError): parse_page(sample([(312,60)]),lambda:False)
        with self.assertRaises(ValueError): parse_page(b'<error/>',lambda:False)
    def test_mixed_po(self):
        data,_=parse_page(sample([(312,60),(210,40)]),lambda:False)
        ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
        geom=ogr.CreateGeometryFromWkt('POLYGON ((345820 4718150,345920 4718150,345920 4718250,345820 4718250,345820 4718150))')
        a=SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=ref.ExportToWkt(),area_m2=10000,cell_width=25,cell_height=25)
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp);path=tmp/'wfs.json'
            path.write_text(json.dumps({'format':FORMAT,'bounds':bounds_for(a),'features':data}))
            inv=read_inventory(path,a)
            self.assertAlmostEqual(sum(inv[2].values()),10000,places=3)
            selected={k:default_rule(k[0]) for k in inv[2]}
            cover=make_cover(inv,selected,a.crs_wkt)
            for n,v in [('dem',100),('soil',3)]:
                ds=gdal.GetDriverByName('GTiff').Create(str(tmp/(n+'.tif')),12,12,1,gdal.GDT_Float32)
                ds.SetGeoTransform((345725,25,0,4718375,0,-25));ds.SetProjection(a.crs_wkt);ds.GetRasterBand(1).Fill(v);ds=None
            out=compute_internal_po(a,tmp/'dem.tif',tmp/'soil.tif',cover,tmp/'po.tif')
            self.assertAlmostEqual(out['stats']['mean_mm'],.6*31+.4*14,places=5)
            self.assertAlmostEqual(sum(r['percent'] for r in out['rows']),100,places=5)
