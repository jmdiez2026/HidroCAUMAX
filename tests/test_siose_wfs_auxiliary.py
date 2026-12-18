"""Refinement remains on SIOSE geometry, with conservative evidence and provenance."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
from osgeo import ogr,osr

from caumax_consulta.siose_wfs import tagged, decision_note, decision_status, has_user_evidence
from caumax_consulta.siose_wfs_auxiliary import refine_inventory,context_info,recommend,VERSION
from caumax_consulta.siose_wfs_attributes import compatible_rules
from caumax_consulta.siose_ar_dialog import source_digest,same_source,read_approved_rules

def rectangle(x0,y0,x1,y1):
    return ogr.CreateGeometryFromWkt(f'POLYGON (({x0} {y0},{x1} {y0},{x1} {y1},{x0} {y1},{x0} {y0}))')

def data(entries):
    return {'version':VERSION,'status':'ok','epsg':25830,'features':[{'code':c,'wkb':bytes(g.ExportToWkb()).hex()} for c,g in entries]}

def inv(polygons):
    shapes={};values={};areas={};total=0
    for pid,g,components in polygons:
        a=g.GetArea();shapes[pid]=(bytes(g.ExportToWkb()),a);total+=a
        values[pid]=[((tagged(c),()),f) for c,f in components]
        for k,f in values[pid]:areas[k]=areas.get(k,0)+a*f
    return shapes,values,areas,total

class AuxiliaryTests(unittest.TestCase):
    def setUp(self):
        self.x=345000;self.y=4718000
        self.one=rectangle(self.x,self.y,self.x+100,self.y+100)
        self.two=rectangle(self.x+100,self.y,self.x+200,self.y+100)
        self.three=rectangle(self.x+200,self.y,self.x+300,self.y+100)
        ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
        whole=rectangle(self.x,self.y,self.x+300,self.y+100)
        self.analysis=SimpleNamespace(geometry_wkb=bytes(whole.ExportToWkb()),crs_wkt=ref.ExportToWkt(),area_m2=30000)
    def test_regadio_secano_different_polygons_same_class(self):
        inventory=inv([('dry',self.one,[(210,1.)]),('wet',self.two,[(210,1.)]),('mosaic',self.three,[(210,.5),(312,.5)])])
        result=refine_inventory(inventory,{'auxiliary_clc2018':data([('211',self.one),('212',self.two),('212',self.three)]),
            'auxiliary_sigpac':data([('S:2026',self.one),('R:2026',self.two),('R:2026',self.three)])},self.analysis)
        self.assertEqual(result[0],inventory[0]);self.assertEqual(sum(result[2].values()),30000)
        kd=result[1]['dry'][0][0];kw=result[1]['wet'][0][0]
        self.assertNotEqual(kd,kw)
        self.assertIn('secano',context_info(kd)['detail']);self.assertIn('regadío',context_info(kw)['detail'])
        self.assertEqual(recommend(kd[0],context_info(kd))[0],'21100-cereales-R')
        self.assertEqual(recommend(kw[0],context_info(kw))[0],'21210-R')
        self.assertEqual(result[1]['mosaic'],inventory[1]['mosaic'])
        self.assertIn('Revisar atributos y laboreo',recommend(kw[0],context_info(kw))[1])
    def test_crown_cover_dense_and_open(self):
        inventory=inv([('dense',self.one,[(312,1.)]),('open',self.two,[(312,1.)])])
        d={'auxiliary_clc2018':data([('312',self.one),('324',self.two)]),
           'auxiliary_mfe':data([('dense',self.one),('open',self.two)])}
        result=refine_inventory(inventory,d,self.analysis)
        dense=result[1]['dense'][0][0];open_=result[1]['open'][0][0]
        self.assertEqual(recommend(dense[0],context_info(dense))[0],'31200')
        self.assertEqual(recommend(open_[0],context_info(open_))[0],'32420')
        self.assertIn('32400-claras',context_info(open_)['candidate_rules'])
        self.assertIn('Fuente de otra fecha',recommend(open_[0],context_info(open_))[1])
    def test_conflict_and_insufficient_support(self):
        inventory=inv([('x',self.one,[(210,1.)]),('y',self.two,[(312,1.)])])
        uncovered=rectangle(self.x+100,self.y,self.x+170,self.y+100)
        result=refine_inventory(inventory,{'auxiliary_clc2018':data([('211',self.one),('312',uncovered)]),
             'auxiliary_sigpac':data([('R:2026',self.one)])},self.analysis)
        k=result[1]['x'][0][0];self.assertTrue(context_info(k)['conflict'])
        self.assertEqual(recommend(k[0],context_info(k))[0],'21100-cereales-R')
        self.assertEqual(result[1]['y'],inventory[1]['y'])
    def test_no_forced_decision_for_greenhouse_or_fire(self):
        original=inv([('x',self.one,[(220,1.)]),('y',self.two,[(353,1.)])])
        result=refine_inventory(original,{'auxiliary_clc2018':data([('212',self.one),('334',self.two)])},self.analysis)
        self.assertEqual(result[1],original[1])
        self.assertIsNone(recommend(tagged(220),None)[0])
        self.assertIsNone(recommend(tagged(353),None)[0])
    def test_pure_parcels_raster_po(self):
        from osgeo import gdal
        from caumax_consulta.siose_ar import make_cover
        from caumax_consulta.internal_po import compute_internal_po
        combined=rectangle(self.x,self.y,self.x+200,self.y+100)
        a=SimpleNamespace(geometry_wkb=bytes(combined.ExportToWkb()),crs_wkt=self.analysis.crs_wkt,
                          area_m2=20000,cell_width=25,cell_height=25)
        original=inv([('dry',self.one,[(210,1.)]),('wet',self.two,[(210,1.)])])
        refined=refine_inventory(original,{'auxiliary_clc2018':data([('211',self.one),('212',self.two)]),
                                          'auxiliary_sigpac':data([('S:2026',self.one),('R:2026',self.two)])},a)
        selected={k:recommend(k[0],context_info(k))[0] for k in refined[2]}
        cover=make_cover(refined,selected,a.crs_wkt)
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            for name,value in [('dem',100),('soil',3)]:
                ds=gdal.GetDriverByName('GTiff').Create(str(tmp/(name+'.tif')),12,8,1,gdal.GDT_Float32)
                ds.SetGeoTransform((self.x-50,25,0,self.y+150,0,-25));ds.SetProjection(a.crs_wkt)
                ds.GetRasterBand(1).Fill(value);ds=None
            result=compute_internal_po(a,tmp/'dem.tif',tmp/'soil.tif',cover,tmp/'po.tif')
            self.assertAlmostEqual(result['stats']['mean_mm'],15.0,places=5)
            self.assertAlmostEqual(sum(r['percent'] for r in result['rows']),100,places=5)

    def test_scope_and_log_context(self):
        with TemporaryDirectory() as tmp:
            src=Path(tmp)/'source.json';src.write_text('a')
            copied=Path(tmp)/'copy.json';copied.write_text('a')
            record={'source_sha256':source_digest(src)}
            self.assertTrue(same_source(record,copied))
            copied.write_text('b');self.assertFalse(same_source(record,copied))
            context=json.dumps({'detail':'SIGPAC 2026','candidate_rules':['21210-R','21210-N']})
            log=Path(tmp)/'log.json'
            log.write_text(json.dumps({'rules':[{'coverage':tagged(210),'attributes':[],'wfs_context':context,
                                                'rule':'21210-R','justification':'Provisional WFS · SIGPAC'}]}))
            self.assertEqual(read_approved_rules(log)[1],{(tagged(210),(),(),None,context):'21210-R'})
        note=decision_note(tagged(210),'21210-R',manual=True)
        self.assertFalse(has_user_evidence(note));self.assertEqual(decision_status(tagged(210),'21210-R',note),'provisional')
        self.assertEqual(compatible_rules(231,regime='S'),['22210'])
        self.assertEqual(compatible_rules(231,regime='R'),['22221'])
        self.assertNotIn('33400',compatible_rules(311,forest='open'))

if __name__=='__main__':unittest.main()
