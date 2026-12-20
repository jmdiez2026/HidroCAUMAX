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
        self.assertEqual(recommend(kw[0],context_info(kw))[0],'21100-cereales-R')
        self.assertIn('21210-R',context_info(kw)['candidate_rules'])
        self.assertEqual(result[1]['mosaic'],inventory[1]['mosaic'])
        self.assertIn('sin verificar',recommend(kw[0],context_info(kw))[1])
    def test_herbaceous_context_is_not_a_crop_or_regime_observation(self):
        for family in ('211','212','213','242'):
            for regime in (None,'S:2017','R:2017','R:2026'):
                with self.subTest(family=family,regime=regime):
                    original=inv([('x',self.one,[(210,1.)])])
                    doc={'auxiliary_clc2018':data([(family,self.one)])}
                    if regime: doc['auxiliary_sigpac']=data([(regime,self.one)])
                    refined=refine_inventory(original,doc,self.analysis)
                    key=refined[1]['x'][0][0]
                    self.assertEqual(refined[0],original[0])
                    self.assertEqual(sum(refined[2].values()),10000)
                    rule,note=recommend(key[0],context_info(key))
                    self.assertEqual(rule,'21100-cereales-R')
                    self.assertEqual(decision_status(key[0],rule,note),'provisional')
                    self.assertFalse(has_user_evidence(note))

    def test_herbaceous_alternatives_and_historical_profiles(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        code=tagged(210)
        expected={
            '21100-cereales-R':((34,21,14,12),(29,17,10,8)),
            '21100-cereales-N':((34,21,14,12),(32,19,12,10)),
            '21100-hortalizas-R':((29,19,14,11),(23,13,8,6)),
            '21100-hortalizas-N':((29,19,14,11),(25,16,11,8)),
            '21100-abandonadas':((20,14,11,8),(16,10,7,5)),
            '21210-R':((47,25,16,13),(37,20,12,9)),
            '21210-N':((47,25,16,13),(42,23,14,11)),
            '21300':((47,25,16,13),(47,25,16,13)),
            '24230-R':((37,22,14,11),(31,17,10,8)),
            '24230-N':((37,22,14,11),(34,20,13,10)),
        }
        self.assertEqual(set(candidate_rules(code)),set(expected))
        for rule,profile in expected.items():
            self.assertEqual((RULES[rule].flat.values,RULES[rule].steep.values),profile)
            if rule!='21100-cereales-R':
                with self.assertRaises(ValueError):
                    decision_note(code,rule,manual=True)
                self.assertEqual(decision_status(code,rule,'Auxiliar WFS · SIGPAC 2017'),'provisional')
                note=decision_note(code,rule,'Ensayo sintético: cultivo, régimen, fecha, geometría y laboreo verificados.',manual=True)
                self.assertEqual(decision_status(code,rule,note),'supervisada')

    def test_crown_cover_dense_and_open(self):
        inventory=inv([('dense',self.one,[(312,1.)]),('open',self.two,[(312,1.)])])
        d={'auxiliary_clc2018':data([('312',self.one),('324',self.two)]),
           'auxiliary_mfe':data([('dense',self.one),('open',self.two)])}
        result=refine_inventory(inventory,d,self.analysis)
        dense=result[1]['dense'][0][0];open_=result[1]['open'][0][0]
        self.assertEqual(recommend(dense[0],context_info(dense))[0],'31200')
        self.assertEqual(recommend(open_[0],context_info(open_))[0],'31200')
        self.assertIn('32400-claras',context_info(open_)['candidate_rules'])
        self.assertIn('sin verificar',recommend(open_[0],context_info(open_))[1])
        self.assertIn('MFE FCC',recommend(open_[0],context_info(open_))[1])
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
            self.assertAlmostEqual(result['stats']['mean_mm'],14.0,places=5)
            # Same geometry; a supervised irrigated profile changes the raster.
            wet=refined[1]['wet'][0][0]
            decision_note(wet[0],'21210-R','Ensayo sintético: riego permanente acreditado por fuente de campaña 2017, geometría íntegra y laboreo R.',manual=True)
            selected[wet]='21210-R'
            supervised=make_cover(refined,selected,a.crs_wkt)
            checked=compute_internal_po(a,tmp/'dem.tif',tmp/'soil.tif',supervised,tmp/'checked.tif')
            self.assertAlmostEqual(checked['stats']['mean_mm'],15.0,places=5)
            self.assertAlmostEqual(sum(r['percent'] for r in result['rows']),100,places=5)

    def test_composite_codes_are_not_homogeneous_even_with_full_overlap(self):
        for code,family,regime,initial in (
                (236,'242','R:2026','24212'), (236,'223',None,'24212'),
                (250,'241',None,'24230-R'), (250,'242','S:2026','24230-R'),
                (250,'242','R:2026','24230-R'),
                (260,'244',None,'24310-R'), (260,'243','R:2026','24310-R'),
                (340,'333',None,'32400'), (340,'321',None,'32400'),
                (340,'324',None,'32400'), (340,'244',None,'32400')):
            with self.subTest(code=code, family=family, regime=regime):
                original=inv([('x',self.one,[(code,1.)])])
                doc={'auxiliary_clc2018':data([(family,self.one)])}
                if regime:
                    doc['auxiliary_sigpac']=data([(regime,self.one)])
                result=refine_inventory(original,doc,self.analysis)
                self.assertEqual(result[0],original[0])
                self.assertEqual(sum(result[2].values()),10000)
                key=result[1]['x'][0][0]
                rule,note=recommend(key[0],context_info(key))
                self.assertEqual(rule,initial)
                self.assertIn('CLC2018 '+family,note)
                if regime:
                    self.assertIn('SIGPAC 2026',note)
                self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertFalse(has_user_evidence(note))

    def test_mosaic_provenance_and_native_namespace(self):
        from caumax_consulta.siose_ar import candidate_keys, propose
        self.assertIn('24212',propose((260,(31,)))[0])
        self.assertNotIn('24212',candidate_keys((tagged(260),())))
        self.assertEqual(propose((302,(),(1600,)))[0][0],'24410')
        for code,alternative in ((260,'24410'),(340,'33300')):
            cov=tagged(code)
            self.assertEqual(decision_status(cov,alternative,'Auxiliar WFS · CLC2018'),'provisional')
            self.assertEqual(decision_status(cov,alternative,'Revisión documentada de prueba'),'supervisada')
            self.assertIn('Mosaico',recommend(cov,None)[1])
        self.assertEqual(decision_status(tagged(312),'31200','Auxiliar WFS · CLC2018'),'provisional')

    def test_mosaic_profile_sensitivity(self):
        from caumax_consulta.siose_ar import RULES
        from caumax_consulta.siose_wfs import candidate_rules
        for code,counts,spread in (
                (236,(11,4),(58,20,8,4,49,17,9,6)),
                (250,(10,8),(76,29,9,5,49,18,9,8)),
                (260,(8,6),(90,36,9,4,44,18,9,7)),
                (340,(21,9),(80,38,14,11,52,20,14,11))):
            vectors=[RULES[k].flat.values+RULES[k].steep.values for k in candidate_rules(tagged(code))]
            self.assertEqual((len(vectors),len(set(vectors))),counts)
            self.assertEqual(tuple(max(col)-min(col) for col in zip(*vectors)),spread)

    def test_bare_terrain_clc_family_does_not_determine_rambla(self):
        for code, family, expected in [(352,'331','33200'),(352,'332','33200'),
                                       (354,'331','33300'),(354,'333','33300')]:
            with self.subTest(code=code,family=family):
                original=inv([('x',self.one,[(code,1.)])])
                refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                key=refined[1]['x'][0][0]
                info=context_info(key)
                if family=='331':
                    self.assertEqual(info['candidate_rules'],['33120'])
                rule,note=recommend(key[0],info)
                self.assertEqual(rule,expected)
                self.assertIn('CLC2018 '+family,note)
                self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertEqual(decision_status(key[0],'33120','Auxiliar WFS · CLC2018 331'),'provisional')
                hypothesis=decision_note(key[0],'33120',manual=True)
                self.assertFalse(has_user_evidence(hypothesis))
                self.assertEqual(decision_status(key[0],'33120',hypothesis),'provisional')
                observed=decision_note(key[0],'33120','Cauce torrencial identificado, ejemplo sintético 2017',manual=True)
                self.assertEqual(decision_status(key[0],'33120',observed),'supervisada')
                self.assertEqual(refined[0],original[0])
                self.assertEqual(sum(refined[2].values()),10000.)

    def test_urban_clc_family_does_not_determine_polygon_sealing(self):
        defaults={111:'11100',112:'11200',113:'11200'}
        expected={
            (111,'111'):['11100'],(111,'112'):['11200'],
            (112,'111'):['11100'],(112,'112'):['11200'],
            (113,'111'):['11100'],(113,'112'):['11200','11210','11220'],
        }
        for code in (111,112,113):
            original=inv([('x',self.one,[(code,1.)])])
            for family in ('111','112'):
                with self.subTest(code=code,family=family):
                    refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                    key=refined[1]['x'][0][0]
                    info=context_info(key)
                    self.assertEqual(info['candidate_rules'],expected[(code,family)])
                    rule,note=recommend(key[0],info)
                    self.assertEqual(rule,defaults[code])
                    self.assertIn('sellado',note)
                    self.assertIn('CLC2018 '+family,note)
                    self.assertEqual(decision_status(key[0],rule,note),'provisional')
                    self.assertEqual(decision_status(key[0],rule,'Auxiliar WFS · CLC2018 '+family),'provisional')
                    self.assertEqual(refined[0],original[0])
                    self.assertEqual(sum(refined[2].values()),10000.)

    def test_grass_shrub_auxiliary_is_context_not_structure(self):
        from caumax_consulta.siose_wfs import candidate_rules, needs_justification
        for code,initial,families in ((320,'32100',('321','333','231','322')),
                                      (330,'32300',('322','323','333','321','324'))):
            original=inv([('x',self.one,[(code,1.)])])
            for family in families:
                refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                key=refined[1]['x'][0][0]
                info=context_info(key)
                self.assertIn('CLC2018 '+family,info['detail'])
                self.assertEqual(refined[0],original[0])
                self.assertEqual(sum(refined[2].values()),10000.)
                self.assertEqual(recommend(key[0],info)[0],initial)
                self.assertEqual(decision_status(key[0],initial,'Auxiliar WFS · anterior'),'provisional')
            self.assertFalse(needs_justification(tagged(code),initial))
            for rule in candidate_rules(tagged(code))[1:]:
                self.assertTrue(needs_justification(tagged(code),rule))
                for note in ('','Auxiliar WFS · CLC2018','Hipótesis WFS'):
                    with self.assertRaisesRegex(ValueError,'formación vegetal'):
                        decision_note(tagged(code),rule,note,manual=True)
                evidence='Ejemplo sintético: formación delimitada, cobertura y fecha 2017'
                self.assertEqual(decision_note(tagged(code),rule,evidence,manual=True),evidence)
        mixed=inv([('x',self.one,[(320,.6),(330,.4)])])
        self.assertEqual(refine_inventory(mixed,{'auxiliary_clc2018':data([('333',self.one)])},self.analysis),mixed)

    def test_vine_olive_profile_equivalence_and_abandonment(self):
        from caumax_consulta.siose_wfs import candidate_rules, profile_status, has_user_evidence
        from caumax_consulta.siose_wfs_auxiliary import recommend
        from caumax_consulta.siose_ar import candidate_keys
        from caumax_consulta.siose_ar_dialog import write_approved_po, read_approved_rules
        import json
        crop=([75,34,19,14],[62,28,15,10])
        for c, native, rules in ((233,231,('22100','22110','22120')),
                                 (234,232,('22300','22310','22320'))):
            wfs=tagged(c)
            self.assertEqual(set(candidate_rules(wfs)),set(rules))
            self.assertEqual(profile_status(wfs),'stable')
            rule,note=recommend(wfs,None)
            self.assertEqual(rule,rules[0])
            self.assertIn('cubierta de calles',note)
            self.assertFalse(has_user_evidence(note))
            original=inv([('x',self.one,[(c,1.)])])
            for rule in rules:
                self._check_four_groups(original,{(wfs,()):rule},((.5,crop[0]),(.75,crop[1])))
            key=(native,(38,))
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                      {'x':[(key,1.)]},{key:10000.},10000.)
            vectors={'22100':crop,'32100':([80,35,17,10],[53,23,14,9]),
                     '32200':([76,34,22,16],)*2,'32210':([76,34,22,16],)*2,
                     '32300':([60,24,14,10],)*2,'32311':([75,34,22,16],)*2,
                     '32312':([60,24,14,10],)*2,'32400':([75,34,22,16],)*2,
                     '23100-abandonados':([58,25,12,7],[24,14,8,6])}
            for rule in candidate_keys(key):
                flat,steep=vectors[rule]
                self._check_four_groups(original,{key:rule},((.5,flat),(.75,steep)))
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,original,None,{key:rule},{key:''},
                                          target,0,lambda:False)
                    self.assertFalse(target.exists())
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[{'coverage':native,'attributes':[38],
                    'rule':'21100-abandonadas','proposed_rules':['21100-abandonadas'],'justification':''}]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(saved[key],'21100-abandonadas')
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,original,None,saved,notes,
                                      Path(folder)/'po.tif',0,lambda:False)
        mixed=inv([('x',self.one,[(233,.6),(234,.4)])])
        self.assertEqual(refine_inventory(mixed,{'auxiliary_clc2018':data([('323',self.one)])},self.analysis),mixed)
        self._check_four_groups(mixed,{(tagged(233),()):'22100',(tagged(234),()):'22300'},
                                ((.5,crop[0]),(.75,crop[1])),fractional=True)

    def test_meadow_profile_identity_does_not_certify_wooded_or_mosaic(self):
        from caumax_consulta.siose_wfs import candidate_rules, default_rule, needs_justification, decision_note, has_user_evidence, profile_status
        from caumax_consulta.siose_wfs_crosswalk import native_grass_rows
        from caumax_consulta.siose_ar import RULES
        code=tagged(240)
        self.assertEqual(default_rule(code),'23100')
        self.assertEqual(profile_status(code),'stable')
        self.assertEqual(set(candidate_rules(code)),{'23100','23100-arbolados','24330'})
        expected=([120,55,22,14],[70,33,18,13])
        original=inv([('x',self.one,[(240,1.)])])
        for k in candidate_rules(code):
            self.assertEqual((list(RULES[k].flat.values),list(RULES[k].steep.values)),expected)
            self._check_four_groups(original,{(code,()):k},((.5,expected[0]),(.75,expected[1])))
            if k != '23100':
                self.assertTrue(needs_justification(code,k))
                for note in ('','Auxiliar WFS · CLC2018 231','Hipótesis WFS'):
                    with self.assertRaisesRegex(ValueError,'Justifique prado'):
                        decision_note(code,k,note,manual=True)
        for family in ('231','321','243'):
            refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
            rule,note=recommend(code,context_info(refined[1]['x'][0][0]))
            self.assertEqual(rule,'23100')
            self.assertFalse(has_user_evidence(note))
        rows=native_grass_rows()
        self.assertTrue(any(x[0]=='290' and x[2]=='—' and '37 discordante' in x[1] for x in rows))
        self.assertTrue(any(x[0]=='200' and x[2]=='21210-N' and 'DA14' in x[1] for x in rows))

    def test_grass_shrub_profiles_four_groups(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        alpine=([120,55,22,14],[70,33,18,13])
        mediterranean=([57,25,12,7],[24,14,8,6])
        sparse=([58,25,12,7],[24,14,8,6])
        mesic=([76,34,22,16],)*2
        open_shrub=([60,24,14,10],)*2
        vectors={'32100':([80,35,17,10],[53,23,14,9]),
                 '32100-alpinos':alpine,'32100-llanuras':alpine,'32110':alpine,
                 '32111':alpine,'32112':mediterranean,
                 '32121':([79,35,17,10],[53,23,14,9]),'32122':mediterranean,
                 '33300':sparse,'32200':mesic,'32210':mesic,'32220':open_shrub,
                 '32300':open_shrub,'32311':([75,34,22,16],)*2,'32312':open_shrub,
                 '32320':([40,17,8,5],)*2}
        for c in (320,330):
            original=inv([('x',self.one,[(c,1.)])])
            for rule in candidate_rules(tagged(c)):
                with self.subTest(c=c,rule=rule):
                    flat,steep=vectors[rule]
                    self.assertEqual(list(RULES[rule].flat.values),flat)
                    self.assertEqual(list(RULES[rule].steep.values),steep)
                    self._check_four_groups(original,{(tagged(c),()):rule},((.5,flat),(.75,steep)))
        for c in (300,301,320):
            native=(c,())
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                      {'x':[(native,1.)]},{native:10000.},10000.)
            self._check_four_groups(original,{native:'33300'},((.5,sparse[0]),(.75,sparse[1])))
        for rule in ('32200','32210','32220','32300','32320'):
            native=(301,())
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                      {'x':[(native,1.)]},{native:10000.},10000.)
            flat,steep=vectors[rule]
            self._check_four_groups(original,{native:rule},((.5,flat),(.75,steep)))

    def test_native_mine_restoration_and_product_stockpile(self):
        from caumax_consulta.siose_ar import propose, candidate_keys, mining_review, native_review_required
        self.assertEqual(propose((132,())),(['13100'],'13100'))
        self.assertFalse(mining_review((132,())))
        self.assertEqual(propose((133,())),(['13200'],'13200'))
        for u in (1300,1310,1320,1330):
            self.assertEqual(propose((132,(),(u,))),(['13100'],None))
            self.assertEqual(propose((133,(),(u,))),(['13200','13100'],None))
            self.assertTrue(native_review_required((133,(),(u,))))
            for cov in (101,104,111):
                key=(cov,(),(u,))
                self.assertIn('13100',candidate_keys(key))
                self.assertIsNone(propose(key)[1])
                self.assertTrue(native_review_required(key))
                for flag in (26,29):
                    self.assertNotIn('13100',candidate_keys((cov,(flag,),(u,))))
            for cov in (121,290,300,320,330,513,514,999):
                self.assertNotIn('13100',candidate_keys((cov,(),(u,))))
        for flags in ((26,),(29,),(26,28),(47,)):
            self.assertEqual(propose((132,flags,(1330,))),([],None))
            self.assertTrue(native_review_required((132,flags,(1330,))))
        self.assertEqual(propose((132,(28,),(1330,))),(['13300'],None))
        self.assertEqual(propose((133,(26,),(1330,))),(['13200'],None))
        self.assertEqual(propose((133,(28,),(1330,))),(['13300'],None))
        for u in (4321,4322,4331,4332,4340):
            self.assertEqual(propose((133,(),(1330,u))),(['13200'],None))
        self.assertIn('12110',candidate_keys((101,(),(1330,2170))))
        self.assertNotIn('12110',candidate_keys((132,(),(2170,))))

    def test_mine_recalculation_requires_specific_evidence_and_preserves_fractions(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification
        active=(132,()); former=(132,(26,),(1330,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(active,.6),(former,.4)]},{active:6000.,former:4000.},10000.)
        cases=[('23100',[57.6,27.4,12.4,8.6],[37.6,18.6,10.8,8.2]),
               ('33300',[32.8,15.4,8.4,5.8],[19.2,11.,6.8,5.4])]
        for rule,flat,steep in cases:
            self._check_four_groups(original,{active:'13100',former:rule},
                ((.5,flat),(.75,steep),(1.,steep)),fractional=True)
        for key,rule in [(former,'13100'),((133,(),(1330,)),'13100'),
                        ((133,(),(1330,)),'13200'),((101,(),(1330,)),'13100'),
                        ((104,(),(1330,)),'12100')]:
            for note in ('','Auxiliar WFS · CLC2018 131','Hipótesis WFS · anterior'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'132 ZEX'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        with TemporaryDirectory() as folder:
            old=Path(folder)/'old.json'
            old.write_text(json.dumps({'rules':[dict(coverage=132,attributes=[26],uses=[1330],
                rule='13100',proposed_rules=['13100'])]}))
            self.assertEqual(read_approved_rules(old)[1],{former:'13100'})
        code=tagged(123)
        original=inv([('x',self.one,[(123,1.)])])
        for family in ('121','231','324','333','512'):
            result=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
            rule,note=recommend(code,context_info(result[1]['x'][0][0]))
            self.assertEqual(rule,'13100')
            self.assertFalse(has_user_evidence(note))
            self.assertEqual(result[0],original[0])
            self.assertEqual(sum(result[2].values()),10000.)
        self.assertFalse(needs_justification(code,'13100'))
        for rule in ('13200','12110','23100','32400','33300','51210'):
            self.assertTrue(needs_justification(code,rule))
            for note in ('','Auxiliar WFS · CLC2018 231','Hipótesis WFS'):
                with self.assertRaisesRegex(ValueError,'depósito de estériles'):
                    decision_note(code,rule,note,manual=True)
            reason='Ensayo: cubierta actual identificada y geometría concordante 2017'
            self.assertEqual(decision_note(code,rule,reason,manual=True),reason)

    def test_mining_waste_requires_observed_deposit(self):
        from caumax_consulta.siose_wfs import candidate_rules, needs_justification, profile_status
        code=tagged(123)
        self.assertEqual(candidate_rules(code),['13100','13200'])
        self.assertEqual(profile_status(code),'provisional')
        self.assertTrue(needs_justification(code,'13200'))
        original=inv([('x',self.one,[(123,1.)])])
        for family in ('131','132','512','332','324'):
            with self.subTest(family=family):
                refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                key=refined[1]['x'][0][0]
                info=context_info(key)
                self.assertIn('CLC2018 '+family,info['detail'])
                self.assertEqual(bool(info.get('conflict')),family not in ('131','132'))
                rule,note=recommend(code,info)
                self.assertEqual(rule,'13100')
                self.assertEqual(decision_status(code,rule,note),'provisional')
                self.assertEqual(refined[0],original[0])
                self.assertEqual(sum(refined[2].values()),10000.)
        for note in ('','Auxiliar WFS · CLC2018 132','Hipótesis WFS','Perfil P₀ coincidente'):
            with self.assertRaisesRegex(ValueError,'depósito de estériles'):
                decision_note(code,'13200',note,manual=True)
        reason='Ejemplo sintético: depósito de estériles delimitado 2017'
        self.assertEqual(decision_note(code,'13200',reason,manual=True),reason)
        self.assertEqual(decision_status(code,'13200',reason),'supervisada')
        self.assertEqual(decision_status(code,'13100','Perfil P₀ coincidente'),'provisional')
        mixed=inv([('x',self.one,[(123,.6),(114,.4)])])
        self.assertEqual(refine_inventory(mixed,{'auxiliary_clc2018':data([('132',self.one)])},self.analysis),mixed)
        for cov,text in ((114,'compactación'),(130,'fracción sellada')):
            self.assertEqual(profile_status(tagged(cov)),'stable' if cov==114 else 'provisional')
            self.assertIn(text,recommend(tagged(cov),None)[1])

    def test_mine_industry_green_profiles_four_groups(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        vectors={'14100':[53,23,14,10],'13100':[16,9,6,5],
                 '13200':[20,11,8,6],'12110':[12,7,5,4],'12100':[6,4,3,3]}
        for code in (114,123,130):
            original=inv([('x',self.one,[(code,1.)])])
            for rule in candidate_rules(tagged(code)):
                with self.subTest(code=code,rule=rule):
                    expected=vectors[rule]
                    self.assertEqual(list(RULES[rule].flat.values),expected)
                    self.assertEqual(list(RULES[rule].steep.values),expected)
                    self._check_four_groups(original,{(tagged(code),()):rule},((.5,expected),(.75,expected)))
        native=(102,())
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(native,1.)]},{native:10000.},10000.)
        for rule,expected in (('14100',vectors['14100']),('14210',[79,32,18,13])):
            self._check_four_groups(original,{native:rule},((.5,expected),(.75,expected)))
        original=inv([('x',self.one,[(123,.6),(114,.4)])])
        selected={(tagged(123),()):'13100',(tagged(114),()):'14100'}
        expected=[.6*a+.4*b for a,b in zip(vectors['13100'],vectors['14100'])]
        self._check_four_groups(original,selected,((.5,expected),(.75,expected)),fractional=True)

    def test_transport_context_and_unsealed_airfields(self):
        from caumax_consulta.siose_wfs import candidate_rules, needs_justification
        for code,default,families in ((161,'12200',('122',)),(163,'12400',('121','124','142'))):
            original=inv([('x',self.one,[(code,1.)])])
            for family in families:
                refined=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                key=refined[1]['x'][0][0]
                info=context_info(key)
                self.assertIn('CLC2018 '+family,info['detail'])
                rule,note=recommend(key[0],info)
                self.assertEqual(rule,default)
                self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertEqual(refined[0],original[0])
        cov=tagged(163)
        self.assertEqual(candidate_rules(cov),['12400','14200','14220','12100'])
        for rule in candidate_rules(cov)[1:]:
            self.assertTrue(needs_justification(cov,rule))
            for note in ('','Auxiliar WFS · CLC2018','Hipótesis WFS'):
                with self.assertRaisesRegex(ValueError,'pista no sellada'):
                    decision_note(cov,rule,note,manual=True)
            note='Ficha de prueba de aeródromo no sellado, ocupación y actividad, 2017'
            self.assertEqual(decision_note(cov,rule,note,manual=True),note)
        self.assertEqual(candidate_rules(tagged(162)),['12300'])
        self.assertIn('dársenas',recommend(tagged(162),None)[1])

    def test_linear_road_evidence_and_historical_choices(self):
        from caumax_consulta.siose_wfs import needs_justification
        from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
        code=tagged(161)
        self.assertFalse(needs_justification(code,'12200'))
        for rule in ('12210','12220','33300'):
            self.assertTrue(needs_justification(code,rule))
            for reason in ('','Auxiliar WFS · CLC2018','Hipótesis WFS · anterior'):
                with self.assertRaisesRegex(ValueError,'tipo de vía'):
                    decision_note(code,rule,reason,manual=True)
            why='Ficha sintética: tipo de vía, firme, geometría, fecha y fuente'
            self.assertEqual(decision_note(code,rule,why,manual=True),why)
        for c,uses,rule in ((144,[4111],'33300'),(143,[5000],'11200'),
                            (142,[],'12200'),(140,[4122],'12220'),
                            (104,[4122],'12220'),(code,[],'12220')):
            with self.subTest(c=c,rule=rule),TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=c,attributes=[],uses=uses,
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,selected,notes=read_approved_rules(path)
                key=next(iter(selected))
                self.assertEqual(selected[key],rule)
                target=Path(folder)/'po.tif'
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                      selected,notes,target,0,lambda:False)
                self.assertFalse(target.exists())

    def test_linear_road_mixture_keeps_supplied_area_and_slope(self):
        # A purely synthetic 20/80 fraction, not inferred from a centerline.
        path=(144,(),(1200,)); forest=(316,(),(1200,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(path,.2),(forest,.8)]},{path:2000.,forest:8000.},10000.)
        self._check_four_groups(original,{path:'12200',forest:'31200'},
            ((.5,[72.2,37.8,25,18.6]),(.75,[72.2,37.8,25,18.6])),fractional=True)
        # Unsupported former candidate is a counterfactual, not a recommendation.
        self._check_four_groups(original,{path:'33300',forest:'31200'},
            ((.5,[83.6,42.6,27.2,19.8]),(.75,[76.8,40.4,26.4,19.6])),fractional=True)

    def test_transport_profiles_and_port_mosaic(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        expected={'12200':[1]*4,'12210':[1]*4,'12220':[12,7,5,4],
                  '12300':[1]*4,'12400':[24,14,8,6],
                  '14200':[79,32,18,13],'14220':[53,23,14,10],'12100':[6,4,3,3]}
        for code in (161,162,163):
            original=inv([('x',self.one,[(code,1.)])])
            for rule in candidate_rules(tagged(code)):
                self.assertEqual(list(RULES[rule].flat.values),expected[rule])
                self.assertEqual(list(RULES[rule].steep.values),expected[rule])
                self._check_four_groups(original,{(tagged(code),()):rule},
                                        ((.5,expected[rule]),(.75,expected[rule])))
        original=inv([('x',self.one,[(162,.6),(515,.4)])])
        selected={(tagged(162),()):'12300',(tagged(515),()):'52300'}
        self._check_four_groups(original,selected,((.5,[.6]*4),(.75,[.6]*4)),fractional=True)

    def test_transport_undocumented_rules_cannot_be_written(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        for code,rule in ((102,'14210'),(tagged(123),'13200'),(tagged(163),'14220'),(145,'12220'),(tagged(320),'32112'),(tagged(330),'33300'),(300,'33300'),(301,'32200'),(320,'33300')):
            key=(code,())
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                      {'x':[(key,1.)]},{key:10000.},10000.)
            with self.subTest(code=code), TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,original,None,{key:rule},{key:''},
                                      target,0,lambda:False)
                self.assertFalse(target.exists())

    def test_service_complex_clc_family_is_only_context(self):
        cases = {140: ('12120', ('121', '141', '142')),
                 150: ('21210-R', ('112', '212', '242')),
                 171: ('12120', ('121',)),
                 172: ('13200', ('121', '132', '512'))}
        for code, (default, families) in cases.items():
            original = inv([('x', self.one, [(code, 1.)])])
            for family in families:
                with self.subTest(code=code, family=family):
                    refined = refine_inventory(original, {'auxiliary_clc2018': data([(family, self.one)])}, self.analysis)
                    key = refined[1]['x'][0][0]
                    info = context_info(key)
                    self.assertIn('CLC2018 ' + family, info['detail'])
                    rule, note = recommend(key[0], info)
                    self.assertEqual(rule, default)
                    self.assertEqual(decision_status(key[0], rule, note), 'provisional')
                    self.assertEqual(decision_status(key[0], rule, 'Auxiliar WFS · anterior'), 'provisional')
                    self.assertEqual(refined[0], original[0])
                    self.assertEqual(sum(refined[2].values()), 10000.)
                    if code == 172 and family == '512':
                        self.assertTrue(info['conflict'])
                        self.assertNotIn('51220', info.get('candidate_rules', []))
        # A mixed WFS polygon still has no component-specific geometry.
        original = inv([('x', self.one, [(150, .6), (140, .4)])])
        refined = refine_inventory(original, {'auxiliary_clc2018': data([('242', self.one)])}, self.analysis)
        self.assertEqual(refined, original)

    def test_service_complex_profiles_all_groups_and_slope_bands(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        flat = {'12120': [6,4,3,3], '12100': [6,4,3,3], '12110': [12,7,5,4],
                '14100': [53,23,14,10], '14220': [53,23,14,10],
                '14200': [79,32,18,13], '14210': [79,32,18,13],
                '11200': [24,14,8,6], '13200': [20,11,8,6],
                '21210-R': [47,25,16,13], '21210-N': [47,25,16,13], '24223': [106,48,22,15], '24120': [106,48,22,15], '11210': [24,14,8,6], '11220': [24,14,8,6]}
        steep = dict(flat, **{'21210-R': [37,20,12,9], '21210-N': [42,23,14,11], '24223': [75,33,18,14], '24120': [75,33,18,14]})
        for code in (140, 150, 171, 172):
            original = inv([('x', self.one, [(code, 1.)])])
            for rule in candidate_rules(tagged(code)):
                with self.subTest(code=code, rule=rule):
                    self.assertEqual(list(RULES[rule].flat.values), flat[rule])
                    self.assertEqual(list(RULES[rule].steep.values), steep[rule])
                    self._check_four_groups(original, {(tagged(code), ()): rule}, ((.5, flat[rule]), (.75, steep[rule])))

    def test_urban_profiles_four_soil_groups_and_slope_bands(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        profiles={'11100':[1,1,1,1], '11200':[24,14,8,6],
                  '11210':[24,14,8,6], '11220':[24,14,8,6]}
        for code in (111,112,113):
            original=inv([('x',self.one,[(code,1.)])])
            for rule in candidate_rules(tagged(code)):
                with self.subTest(code=code,rule=rule):
                    expected=profiles[rule]
                    self.assertEqual(list(RULES[rule].flat.values),expected)
                    self.assertEqual(list(RULES[rule].steep.values),expected)
                    self._check_four_groups(original,{(tagged(code),()):rule},((.5,expected),(.75,expected)))

    def test_bare_terrain_profiles_at_slope_boundary(self):
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar import RULES
        vectors={
            '33110': ([152]*4,[152]*4),
            '33120': ([15,8,6,4],[15,8,6,4]),
            '33200': ([2]*4,[2]*4), '33210': ([2]*4,[2]*4),
            '33220': ([4]*4,[2]*4), '33230': ([5]*4,[3]*4),
            '33300': ([58,25,12,7],[24,14,8,6]),
            '33310': ([58,25,12,7],[24,14,8,6]),
            '33330': ([58,25,12,7],[24,14,8,6]),
            '33320': ([15,8,6,4],[15,8,6,4]),
        }
        for code in (351,352,354):
            original=inv([('x',self.one,[(code,1.)])])
            for rule in candidate_rules(tagged(code)):
                with self.subTest(code=code,rule=rule):
                    flat,steep=vectors[rule]
                    self.assertEqual(tuple(RULES[rule].flat.values),tuple(flat))
                    self.assertEqual(tuple(RULES[rule].steep.values),tuple(steep))
                    self._check_four_groups(original,{(tagged(code),()):rule},((.5,flat),(.75,steep)))
        # Equal cover fractions, distinct P0 even where the soil group matches.
        mixed=inv([('x',self.one,[(351,.5),(352,.5)])])
        self._check_four_groups(mixed,{(tagged(351),()):'33110',(tagged(352),()):'33120'},
                                ((.5,[83.5,80,79,78]),(.75,[83.5,80,79,78])),fractional=True)

    def test_wetland_overlap_cannot_establish_wooded_swamp(self):
        original=inv([('x',self.one,[(411,1.)])])
        for family in ('324','411'):
            doc={'auxiliary_clc2018':data([(family,self.one)])}
            key=refine_inventory(original,doc,self.analysis)[1]['x'][0][0]
            info=context_info(key)
            if family=='324':
                self.assertEqual(info['candidate_rules'],['32400-empantanadas'])
            rule,note=recommend(key[0],info)
            self.assertEqual(rule,'41100')
            self.assertIn('CLC2018 '+family,note)
            self.assertEqual(decision_status(key[0],rule,note),'provisional')
        for note in ('','Auxiliar WFS · CLC2018 324','Hipótesis WFS'):
            with self.assertRaisesRegex(ValueError,'empantanada'):
                decision_note(tagged(411),'32400-empantanadas',note,manual=True)

    def test_native_salt_extraction_is_not_web_evaporation(self):
        from caumax_consulta.siose_ar import propose, candidate_keys
        from caumax_consulta.siose_ar_dialog import write_approved_po
        self.assertEqual(propose((423,())),(['42200','13100'],None))
        self.assertEqual(candidate_keys((tagged(414),())),['42200'])
        self.assertEqual(candidate_keys((tagged(413),())),['42100'])
        for key,rule in [((423,()),'42200'),((423,()),'13100'),((tagged(411),()),'32400-empantanadas')]:
            with TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError,'salinera|justificación'):
                write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                  {key:rule},{key:''},Path(tmp)/'test.tif',0,lambda:False)

    def test_wetland_salt_raster_both_slope_bands(self):
        for code,rule,vector in [(tagged(411),'41100',[2]*4),
                                 (tagged(411),'32400-empantanadas',[60,24,14,10]),
                                 (tagged(413),'42100',[2]*4),(tagged(414),'42200',[5]*4),
                                 (423,'13100',[16,9,6,5]),(423,'42200',[5]*4)]:
            key=(code,())
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},{'x':[(key,1.)]},{key:10000.},10000.)
            self._check_four_groups(original,{key:rule},((.5,vector),(.75,vector)))
        mixed=inv([('x',self.one,[(413,.6),(414,.4)])])
        self._check_four_groups(mixed,{(tagged(413),()):'42100',(tagged(414),()):'42200'},
                                ((.5,[3.2]*4),(.75,[3.2]*4)),fractional=True)

    def test_water_use_does_not_replace_native_cover(self):
        from caumax_consulta.siose_ar import candidate_keys, propose
        from caumax_consulta.siose_wfs_crosswalk import NATIVE
        self.assertEqual([NATIVE[c] for c in (512,513,514)],['513','514','105 106 515'])
        for uses in ((),(1410,),(3421,),(3441,),(5000,)):
            for code in (105,106):
                self.assertEqual(propose((code,(),uses)),(['51220','51210'],None))
        self.assertNotIn('51220',candidate_keys((101,(),(1410,))))
        self.assertEqual(candidate_keys((513,())),['51210','52100'])
        self.assertEqual(candidate_keys((514,())),['51220'])
        self.assertEqual(candidate_keys((515,())),['51120'])
        self.assertEqual(candidate_keys((105,(51,52))),[])

    def test_lakes_canals_and_reservoirs_same_threshold_not_same_use(self):
        from caumax_consulta.siose_wfs import candidate_rules, AUTO_PREFIXES
        for code,options in [(512,['51210','52100']),(513,['51220']),(514,['51220','51210','51120'])]:
            cov=tagged(code)
            self.assertEqual(candidate_rules(cov),options)
            rule,note=recommend(cov,None)
            self.assertEqual(rule,options[0])
            self.assertTrue(note.startswith(AUTO_PREFIXES))
            self.assertEqual(decision_status(cov,rule,note),'stable')
            for option in options:
                with self.subTest(code=code,option=option):
                    chosen=decision_note(cov,option,manual=True)
                    self.assertFalse(has_user_evidence(chosen))
                    self.assertEqual(decision_status(cov,option,chosen),'stable')
                    if option!=rule:
                        self.assertFalse(chosen.startswith(AUTO_PREFIXES))
                    original=inv([('x',self.one,[(code,1.)])])
                    self._check_four_groups(original,{(cov,()):option},((.5,[0]*4),(.75,[0]*4)))
        mixed=inv([('x',self.one,[(121,.75),(514,.25)])])
        selected={(tagged(121),()):'12100-granjas',(tagged(514),()):'51220'}
        self._check_four_groups(mixed,selected,((.75,[18,10.5,6,4.5]),),fractional=True)

    def test_legacy_pool_requires_review_without_losing_other_rows(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        with TemporaryDirectory() as tmp:
            log=Path(tmp)/'old.json'
            log.write_text(json.dumps({'rules':[
                dict(coverage=105,attributes=[],rule='14220',proposed_rules=['14220','11220']),
                dict(coverage=515,attributes=[],rule='51120')]}))
            self.assertEqual(read_approved_rules(log)[1],{(105,()):'14220',(515,()):'51120'})
            key=(105,())
            for rule in ('14220','51220','51210'):
                with self.assertRaisesRegex(ValueError,'piscina'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                      {key:rule},{key:''},Path(tmp)/'test.tif',0,lambda:False)

    def test_facilities_never_infer_nursery_or_grant_auxiliary_status(self):
        for code,family,expected in [(121,'121','12100-granjas'),(121,'512','12100-granjas'),
                                     (122,'121','12100'),(122,'211','12100'),(122,'324','12100')]:
            with self.subTest(code=code,family=family):
                original=inv([('x',self.one,[(code,1.)])])
                doc={'auxiliary_clc2018':data([(family,self.one)])}
                key=refine_inventory(original,doc,self.analysis)[1]['x'][0][0]
                info=context_info(key)
                if family=='211':
                    self.assertEqual(info['candidate_rules'],['21100-viveros'])
                if family in ('324','512'):
                    self.assertIn('sin fila directa',info['detail'])
                    self.assertIn('incompatible',key[4])  # portable signature unchanged
                rule,note=recommend(key[0],info)
                self.assertEqual(rule,expected)
                self.assertIn('CLC2018 '+family,note)
                self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertEqual(decision_status(key[0],rule,'Auxiliar WFS · CLC2018'),'provisional')

    def test_rural_profiles_and_old_open_urban_decisions_require_evidence(self):
        from caumax_consulta.siose_wfs import needs_justification
        from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
        for code,initial,alt in [(121,'12100-granjas','12100'),(122,'12100','12120')]:
            self.assertFalse(needs_justification(tagged(code),initial))
            self.assertTrue(needs_justification(tagged(code),alt))
            for note in ('','Auxiliar WFS · CLC2018','Hipótesis WFS · anterior'):
                with self.assertRaisesRegex(ValueError,'instalación'):
                    decision_note(tagged(code),alt,note,manual=True)
            why='Ficha sintética: instalación, cubierta, drenaje y fecha de prueba'
            self.assertEqual(decision_note(tagged(code),alt,why,manual=True),why)
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'old.json'
            path.write_text(json.dumps({'rules':[
                dict(coverage=121,attributes=[],rule='13300',proposed_rules=['13300','11200']),
                dict(coverage=122,attributes=[],rule='33300',proposed_rules=['14100','33300'])]}))
            # read_approved_rules keeps the existing project readable.
            self.assertEqual(read_approved_rules(path)[1],{(121,()):'13300',(122,()):'33300'})
            for key,rule in [((121,()),'11200'),((122,()),'33300'),((101,(26,),(1120,)),'12100-granjas'),
                             ((tagged(121),()),'12100'),((tagged(122),()),'12120')]:
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                      {key:rule},{key:''},Path(tmp)/'test.tif',0,lambda:False)

    def test_rural_native_mixture_preserves_explicit_fractions(self):
        # A parcel's 1120 use cannot make its other cover components granjas.
        farm=(101,(),(1120,)); paved=(104,(),(1120,)); water=(106,(),(1410,))
        original=({ 'x': (bytes(self.one.ExportToWkb()),self.one.GetArea())},
                  {'x': [(farm,.4),(paved,.4),(water,.2)]},
                  {farm:4000.,paved:4000.,water:2000.},10000.)
        self._check_four_groups(original,{farm:'12100-granjas',paved:'12100',water:'51220'},
                               ((.5,[12,7.2,4.4,3.6]),(.75,[12,7.2,4.4,3.6])),fractional=True)

    def test_nursery_zero_requires_evidence_in_both_sources(self):
        from caumax_consulta.siose_wfs import needs_justification
        from caumax_consulta.siose_ar_dialog import write_approved_po
        rule='21100-viveros'
        self.assertFalse(needs_justification(tagged(122)))
        self.assertTrue(needs_justification(tagged(122),rule))
        for note in ('','   ','Auxiliar WFS · CLC2018 211','Hipótesis WFS · anterior'):
            with self.assertRaises(ValueError):
                decision_note(tagged(122),rule,note,manual=True)
            with TemporaryDirectory() as tmp:
                target=Path(tmp)/'po.tif'
                for key in [(tagged(122),()),(210,(31,))]:
                    with self.assertRaisesRegex(ValueError,'vivero de secano'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                          {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        why='Ficha de prueba de vivero en secano de 2016'
        self.assertEqual(decision_note(tagged(122),rule,why,manual=True),why)

    def test_facility_profiles_across_three_percent_and_valid_zero(self):
        from caumax_consulta.siose_ar import candidate_keys
        self.assertEqual(candidate_keys((tagged(121),())),['12100-granjas','12100'])
        self.assertEqual(candidate_keys((tagged(122),())),['12100','12120','21100-viveros'])
        for code,rule,expected in [(121,'12100-granjas',[24,14,8,6]),(121,'12100',[6,4,3,3]),
                                   (122,'12100',[6,4,3,3]),(122,'12120',[6,4,3,3]),
                                   (122,'21100-viveros',[0,0,0,0])]:
            with self.subTest(rule=rule):
                original=inv([('x',self.one,[(code,1.)])])
                self._check_four_groups(original,{(tagged(code),()):rule},((.5,expected),(.75,expected)))
        original=inv([('x',self.one,[(121,.6),(122,.4)])])
        selected={(tagged(121),()):'12100-granjas',(tagged(122),()):'21100-viveros'}
        self._check_four_groups(original,selected,((.75,[14.4,8.4,4.8,3.6]),),fractional=True)

    def test_nuts_and_citrus_native_crosswalk(self):
        from caumax_consulta.siose_wfs_crosswalk import rows
        from caumax_consulta.siose_ar import propose
        summary,_,native=rows()
        forward={r[0]:r[2] for r in summary}
        reverse={r[0]:r[2] for r in native}
        self.assertEqual([forward[c] for c in ('231','232','235')],['222','223 224','200 241'])
        self.assertEqual(reverse['224'],'150; 220; 232; 250')
        self.assertIn('220 solo si cultivo protegido',next(r[5] for r in native if r[0]=='224'))
        for cov,wet in [(222,['22221']),(223,['22223','22222','22220']),(224,['22223'])]:
            self.assertEqual(propose((cov,(31,))),(['22210']+(['31100'] if cov in (223,224) else []),None))
            self.assertEqual(propose((cov,(32,))),(wet+(['31100'] if cov in (223,224) else []),None))
            self.assertEqual(propose((cov,(31,32)))[0],[])
        self.assertEqual(propose((231,(31,)))[1],'22110')
        self.assertEqual(propose((232,(32,)))[1],'22320')

    def test_carob_is_not_automatically_dense_forest(self):
        from caumax_consulta.siose_wfs import candidate_rules, needs_justification
        from caumax_consulta.siose_ar_dialog import write_approved_po
        code=tagged(232)
        original=inv([('x',self.one,[(232,1.)])])
        self.assertIn('31100',candidate_rules(code))
        self.assertTrue(needs_justification(code,'31100'))
        refined=refine_inventory(original,{'auxiliary_clc2018':data([('311',self.one)])},self.analysis)
        key=refined[1]['x'][0][0]
        self.assertEqual(recommend(code,context_info(key))[0],'22210')
        self.assertEqual(refined[0],original[0])
        for note in ('','Auxiliar WFS · CLC2018 311','Hipótesis WFS · sin fuente'):
            with self.assertRaises(ValueError):
                decision_note(code,'31100',note)
        reason='Ejemplo sintético: algarrobo, frondosa espesa comprobada, fuente, geometría y fecha 2017'
        self.assertEqual(decision_note(code,'31100',reason),reason)
        self._check_four_groups(original,{(code,()):'31100'},((.5,[90,47,31,23]),(.75,[90,47,31,23])))
        for native in ((224,()),(200,(31,),(),13),(241,())):
            rule='22200' if native[0]==241 else '31100'
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{native:1.},1.),None,
                                      {native:rule},{native:''},target,0,lambda:False)
                self.assertFalse(target.exists())
        mixed=inv([('x',self.one,[(232,.6),(231,.4)])])
        self.assertEqual(refine_inventory(mixed,{'auxiliary_clc2018':data([('311',self.one)])},self.analysis),mixed)
        self._check_four_groups(mixed,{(code,()):'31100',(tagged(231),()):'22221'},
                                ((.5,[92,45,27.4,19.8]),(.75,[86,41.8,26.2,19.4])),fractional=True)

    def test_abandoned_fruit_profiles_and_historical_decisions(self):
        from caumax_consulta.siose_ar import candidate_keys, RULES
        from caumax_consulta.siose_ar_dialog import write_approved_po, read_approved_rules
        checked=set()
        for c in (222,223,224,241):
            key=(c,(38,))
            original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                      {'x':[(key,1.)]},{key:10000.},10000.)
            for rule in candidate_keys(key):
                if rule not in checked:
                    r=RULES[rule]
                    self._check_four_groups(original,{key:rule},((.5,r.flat.values),(.75,r.steep.values)))
                    checked.add(rule)
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,original,None,{key:rule},{key:''},
                                          target,0,lambda:False)
                    self.assertFalse(target.exists())
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[{'coverage':c,'attributes':[38],
                    'rule':'21100-abandonadas','proposed_rules':['21100-abandonadas'],'justification':''}]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(saved[key],'21100-abandonadas')
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,original,None,saved,notes,
                                      Path(folder)/'po.tif',0,lambda:False)
        with TemporaryDirectory() as folder:
            path=Path(folder)/'legacy.json'
            # Select the actual historical row identifier.
            from caumax_consulta.internal_po_rules import options_for
            legacy=options_for('24100')[0].key
            path.write_text(json.dumps({'rules':[{'coverage':241,'attributes':[],
                'rule':legacy,'proposed_rules':[legacy],'justification':''}]}))
            _,saved,notes=read_approved_rules(path)
            self.assertEqual(saved[(241,())],legacy)
            with self.assertRaisesRegex(ValueError,'justificación'):
                write_approved_po(None,None,None,None,({},{},{(241,()):1.},1.),None,saved,notes,
                                  Path(folder)/'po.tif',0,lambda:False)

    def test_fruit_declaration_is_not_observed_irrigation(self):
        for code,regime,initial in [(231,'S','22221'),(232,'R','22210'),(235,'S','22200')]:
            original=inv([('x',self.one,[(code,1.)])])
            for observed in (None,'2016-01-01','2026-03-01'):
                doc={'features':{'x':{'observation_date':observed}},
                     'auxiliary_clc2018':data([('222',self.one)]),
                     'auxiliary_sigpac':data([(regime+':2026',self.one)])}
                key=refine_inventory(original,doc,self.analysis)[1]['x'][0][0]
                info=context_info(key)
                self.assertNotIn(initial,info['candidate_rules'])
                rule,note=recommend(key[0],info)
                self.assertEqual(rule,initial)
                self.assertIn('SIGPAC 2026',note)
                self.assertIn('sin verificar',note)
                self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertEqual(decision_status(key[0],rule,'Auxiliar WFS · CLC2018'),'provisional')
                self.assertEqual(decision_status(key[0],rule,'Ficha agronómica de prueba'),'supervisada')

    def test_fruit_regime_alternatives_require_documented_evidence(self):
        from caumax_consulta.siose_wfs import candidate_rules, needs_justification, default_rule
        from caumax_consulta.siose_wfs_attributes import compatible_rules
        from caumax_consulta.siose_ar import RULES
        for code in (231,232):
            tagged_code=tagged(code)
            self.assertEqual(default_rule(tagged_code),'22221' if code==231 else '22210')
            for rule in candidate_rules(tagged_code):
                if rule==default_rule(tagged_code):
                    continue
                self.assertTrue(needs_justification(tagged_code,rule))
                for note in ('','Auxiliar WFS · SIGPAC 2017','Hipótesis WFS · no verificada'):
                    with self.assertRaises(ValueError):
                        decision_note(tagged_code,rule,note,manual=True)
                evidence='Prueba sintética: identidad, régimen, cubierta, fecha y geometría comprobadas'
                self.assertEqual(decision_note(tagged_code,rule,evidence),evidence)
        self.assertIn('22220',compatible_rules(232,regime='R'))
        self.assertNotIn('22220',compatible_rules(232,regime='S'))
        self.assertEqual(RULES['22220'].flat.values,(95,42,22,15))
        self.assertEqual(RULES['22220'].steep.values,(80,34,19,14))
        original=inv([('x',self.one,[(232,1.)])])
        self._check_four_groups(original,{(tagged(232),()):'22220'},
            ((.5,[95,42,22,15]),(.75,[80,34,19,14])))

    def test_fruit_threshold_by_regime_and_slope(self):
        from caumax_consulta.siose_ar import RULES
        for rule in ('22200','22210','22221','22222','22223'):
            with self.subTest(rule=rule):
                cases=(((.5,[75,34,19,14]),(.75,[62,28,15,10])) if rule=='22210'
                       else ((.5,[95,42,22,15]),(.75,[80,34,19,14])))
                self.assertEqual(RULES[rule].flat.values,tuple(cases[0][1]))
                self.assertEqual(RULES[rule].steep.values,tuple(cases[1][1]))
                code={'22200':235,'22221':231}.get(rule,232)
                original=inv([('x',self.one,[(code,1.)])])
                self._check_four_groups(original,{(tagged(code),()):rule},cases)

    def test_crop_associations_native_codes_and_exact_profile_pairs(self):
        from caumax_consulta.siose_ar import RULES, candidate_keys, propose
        for native in range(251,261):
            self.assertEqual(propose((native,(31,)))[0][0],'24212')
            self.assertEqual(propose((native,(32,)))[0][0],'24222')
            self.assertIsNone(propose((native,(31,)))[1])
            self.assertIsNone(propose((native,(32,)))[1])
            self.assertNotIn('24230-R',candidate_keys((native,(32,))))
            self.assertNotIn('24222',candidate_keys((native,(31,))))
            self.assertEqual(candidate_keys((native,(31,32))),[])
        for left,right in [('24110','24213'),('24120','24223'),
                           ('24212','22100'),('24212','22210'),('24212','22300'),
                           ('24222','22223')]:
            for tier in ('flat','steep'):
                self.assertEqual(getattr(RULES[left],tier).values,getattr(RULES[right],tier).values)
        self.assertNotEqual(RULES['24230-R'].steep.values,RULES['24230-N'].steep.values)

    def test_associated_crops_and_unknown_abandonment_require_evidence(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import candidate_rules
        for c,types in {251:['22100','22300'],252:['22100','22222'],253:['22100','22223'],
                        254:['22100','22221'],255:['22300','22223'],256:['22300','22222'],
                        257:['22300','22221'],258:['22221','22222'],259:['22221','22223'],
                        260:['22222','22223']}.items():
            active=(c,())
            self.assertTrue(set(types)<=set(candidate_keys(active)))
            self.assertIsNone(propose(active)[1])
            self.assertTrue(native_review_required(active))
            self.assertEqual(candidate_keys((c,(37,))),[])
            self.assertEqual(candidate_keys((c,(36,))),[])
            self.assertEqual(candidate_keys((c,(47,))),['33400'])
            self.assertEqual(candidate_keys((c,(),(1600,))),candidate_keys(active))
            for key in [(c,(38,)),(c,(),(),22)]:
                rules=candidate_keys(key)
                self.assertIn('32400',rules)
                self.assertNotIn('21100-abandonadas',rules)
                self.assertNotIn('22300',rules)
                self.assertFalse(any(r.startswith('242') for r in rules))
                self.assertTrue(native_review_required(key))
                with TemporaryDirectory() as folder:
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rules[0]},{key:''},Path(folder)/'po.tif',0,lambda:False)
        self.assertEqual(candidate_keys((200,(),(),16)),candidate_keys((251,())))
        self.assertEqual(candidate_keys((200,(38,),(),16)),candidate_keys((251,(38,))))
        for key in ((200,(38,)),(200,(),(),22),(200,(38,),(),19)):
            self.assertEqual(candidate_keys(key),[])
            self.assertTrue(native_review_required(key))
        self.assertNotIn('32400',candidate_keys((251,(),(6200,))))
        for rule in candidate_rules(tagged(236)):
            if rule=='24212':
                self.assertEqual(decision_status(tagged(236),rule,decision_note(tagged(236),rule)), 'provisional')
                continue
            for note in ('','Auxiliar WFS · CLC2018 242','Hipótesis WFS · prueba'):
                if not has_user_evidence(note):
                    with self.assertRaisesRegex(ValueError,'Justifique'):
                        decision_note(tagged(236),rule,note)
            self.assertEqual(decision_status(tagged(236),rule,decision_note(tagged(236),rule,
                'Ejemplo sintético: composición, régimen, geometría y fecha 2017')),'supervisada')

    def test_huerta_protected_and_evidence(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose
        from caumax_consulta.siose_wfs import candidate_rules
        from caumax_consulta.siose_ar_dialog import write_approved_po
        for key in [(280,()), (280,(32,)), (280,(),(1600,))]:
            self.assertEqual(candidate_keys(key), ['21210-R','21210-N','24120','24223'])
            self.assertIsNone(propose(key)[1])
            self.assertTrue(native_review_required(key))
        for key in [(280,(31,)),(280,(38,)),(280,(),(),22),(210,(31,36)),
                    (210,(36,37)),(210,(36,38)),(200,(36,),(),2),(300,(36,)),(280,(),(),1)]:
            self.assertEqual(candidate_keys(key), [], key)
        self.assertEqual(candidate_keys((210,(36,))), ['21220','21210-R','21210-N'])
        self.assertEqual(candidate_keys((223,(36,))), ['21220','22222','22223'])
        self.assertEqual(candidate_keys((280,(36,47))), ['33400'])
        for key,rule in [((280,()),'21210-R'),((210,(36,)),'21220'),((223,(36,)),'22223'),((210,()),'21220')]:
            with TemporaryDirectory() as folder:
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        {key:rule},{key:''},Path(folder)/'po.tif',0,lambda:False)
        for code in (150,220):
            for rule in candidate_rules(tagged(code)):
                if code == 150 and rule == '21210-R':
                    continue
                for note in ('','Auxiliar WFS · anterior','Hipótesis WFS · anterior','Provisional WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'Justifique'):
                        decision_note(tagged(code),rule,note)
                self.assertEqual(decision_status(tagged(code),rule,decision_note(tagged(code),rule,
                    'Ejemplo sintético: fecha, fracción cubierta, cultivo y geometría')),'supervisada')

    def test_protected_legacy_decisions_not_automatic(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        for c,attrs,rule in [(280,[],'21100-hortalizas-R'),(210,[36],'21100-cereales-R')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=c,attributes=attrs,
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(list(saved.values()),[rule])
                key=next(iter(saved))
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        saved,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_protected_profiles_and_declared_fraction(self):
        from caumax_consulta.siose_ar import RULES
        pairs = {
            '22100':([75,34,19,14],[62,28,15,10]),
            '22200':([95,42,22,15],[80,34,19,14]),
            '22221':([95,42,22,15],[80,34,19,14]),
            '22222':([95,42,22,15],[80,34,19,14]),
            '22300':([75,34,19,14],[62,28,15,10]),
            '21220':([0]*4,[0]*4),
        }
        original=inv([('x',self.one,[(220,1.)])])
        for rule,(flat,steep) in pairs.items():
            self.assertEqual(list(RULES[rule].flat.values),flat)
            self.assertEqual(list(RULES[rule].steep.values),steep)
            self._check_four_groups(original,{(tagged(220),()):rule},((.5,flat),(.75,steep)))
        original=inv([('x',self.one,[(220,.6),(210,.4)])])
        self._check_four_groups(original,{(tagged(220),()):'21220',(tagged(210),()):'21210-R'},
            ((.5,[18.8,10,6.4,5.2]),(.75,[14.8,8,4.8,3.6])),fractional=True)

    def test_multifunction_and_parcel_activity_do_not_replace_cover(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose
        from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
        for group in (24,25):
            for attrs in ((),(31,),(32,),(38,)):
                key=(200,attrs,(),group)
                self.assertEqual(candidate_keys(key),[])
                self.assertTrue(native_review_required(key))
            for key,expected in [((210,(31,),(),group),['21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N']),
                                 ((210,(32,),(),group),['21210-R','21210-N']),((232,(31,),(),group),['22310']),
                                 ((141,(),(),group),['12210']),((514,(),(1600,),group),['51220'])]:
                self.assertEqual(candidate_keys(key),expected)
                self.assertIsNone(propose(key)[1])
                self.assertTrue(native_review_required(key))
            self.assertEqual(candidate_keys((200,(47,),(),group)),['33400'])
        for key in ((210,(31,),(1600,),24),(302,(),(1600,),25),(301,(42,)),(313,(),(1600,))):
            self.assertTrue(native_review_required(key))
            self.assertIn('24400',candidate_keys(key))
            self.assertIsNone(propose(key)[1])
        for key,rule in [((210,(31,),(1600,),24),'21100-cereales-R'),((302,(),(1600,),25),'23100-arbolados'),
                         ((313,(),(1600,)),'31110')]:
            self.assertIn(rule,candidate_keys(key))
        for key in ((101,(),(1600,),25),(232,(),(1600,)),(210,(36,),(1600,),24),(514,(),(1600,),25)):
            self.assertFalse(any(c.startswith('244') for c in candidate_keys(key)),key)
        self.assertTrue(native_review_required((302,())))
        self.assertIn('32400-claras',candidate_keys((302,())))
        for key,rule in [((200,(),(),24),'24100'),((302,(),(1600,),25),'24410'),
                         ((210,(31,),(1600,),24),'24420'),((101,(),(1600,),25),'11100')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=key[0],attributes=key[1],uses=key[2],
                    crop_group=key[3],rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(saved,{key:rule})
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        saved,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_multifunction_sensitivity_and_explicit_component_fractions(self):
        from caumax_consulta.siose_ar import RULES
        pairs={'23100-arbolados':([120,55,22,14],[70,33,18,13]),
               '24410':([80,35,17,10],[53,23,14,9]),
               '24420':([80,35,17,10],[53,23,14,9]),
               '31100':([90,47,31,23],[90,47,31,23]),
               '32400-claras':([40,17,8,5],[40,17,8,5])}
        sig=(302,(),(1600,),24)
        for k,(flat,steep) in pairs.items():
            src=({'x':(bytes(self.one.ExportToWkb()),10000.)},{'x':[(sig,1.)]},{sig:10000.},10000.)
            self.assertEqual(list(RULES[k].flat.values),flat)
            self.assertEqual(list(RULES[k].steep.values),steep)
            self._check_four_groups(src,{sig:k},((.5,flat),(.75,steep)))
        key1=(210,(31,),(1600,),24);key2=(310,(),(1600,),25)
        mixed=({'x':(bytes(self.one.ExportToWkb()),10000.)},
               {'x':[(key1,.6),(key2,.4)]},{key1:6000.,key2:4000.},10000.)
        self._check_four_groups(mixed,{key1:'21100-cereales-R',key2:'31100'},
            ((.5,[56.4,31.4,20.8,16.4]),(.75,[53.4,29.,18.4,14.])),fractional=True)

    def test_forest_rotation_products_and_old_approvals(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose, conflicts
        from caumax_consulta.siose_ar_dialog import write_approved_po
        for cov in (310,312,313,316):
            for group in (19,20,21):
                k=(cov,(),(),group)
                self.assertTrue(native_review_required(k))
                self.assertEqual(candidate_keys(k),candidate_keys((cov,())))
                self.assertIsNone(propose(k)[1])
                self.assertTrue(all(x.startswith(('311','312','313','324')) for x in candidate_keys(k)))
                self.assertIn('32400-claras',candidate_keys(k))
            for flag in (43,45):
                keys=candidate_keys((cov,(flag,)))
                self.assertIn('32400-claras',keys)
                self.assertTrue(all(k.startswith('324') for k in keys))
                self.assertEqual(candidate_keys((cov,(flag,47))),['33400'])
        for cov in (200,210,222,241):
            for group in (19,20,21):
                k=(cov,(),(),group)
                self.assertTrue(conflicts(k))
                self.assertEqual(candidate_keys(k),[])
                self.assertTrue(native_review_required(k))
        self.assertEqual(candidate_keys((320,(),(),21)),candidate_keys((320,())))
        self.assertIn('31130',candidate_keys((310,(40,),(),19)))
        self.assertIn('32410',candidate_keys((312,(40,),(),19)))
        self.assertIn('31150',candidate_keys((312,(40,41),(),20)))
        self.assertEqual(candidate_keys((312,(40,45),(),19)),[])
        self.assertNotIn('33300',candidate_keys((316,(44,),(),21)))
        self.assertEqual(candidate_keys((241,(47,),(),19)),['33400'])
        for key,rule in [((312,(40,),(),19),'31130'),((316,(45,),(),20),'33300'),
                         ((241,(),(),19),'22200'),((310,(),(),21),'31100')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=key[0],attributes=key[1],crop_group=key[3],
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(saved,{key:rule})
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        saved,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_forest_rotation_wfs_context_and_profile_sensitivity(self):
        from caumax_consulta.siose_ar import RULES
        initial={311:'31100',312:'31200',313:'31300'}
        alternate={311:'32410',312:'32420',313:'32430'}
        for code in initial:
            source=inv([('x',self.one,[(code,1.)])])
            for forest,clc in [('dense',str(code)),('open','324')]:
                result=refine_inventory(source,{'features':{'x':{'observation_date':'2017-01-01'}},
                    'auxiliary_clc2018':data([(clc,self.one)]), 'auxiliary_mfe':data([(forest,self.one)])}, self.analysis)
                k=result[1]['x'][0][0]
                self.assertIn('MFE FCC',context_info(k)['detail'])
                rule,note=recommend(k[0],context_info(k))
                self.assertEqual(rule,initial[code]);self.assertEqual(decision_status(k[0],rule,note),'provisional')
                self.assertEqual(result[0],source[0])
            for rule in (alternate[code],'32400-claras'):
                for note in ('','Auxiliar WFS · CLC2018 324','Hipótesis WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'Justifique'):
                        decision_note(tagged(code),rule,note)
                self.assertEqual(decision_status(tagged(code),rule,decision_note(tagged(code),rule,
                    'Ensayo sintético: altura, FCC, cubierta y fecha')),'supervisada')
        for rule,flat,steep in [('31100',[90,47,31,23],[90,47,31,23]),
                    ('31130',[94,42,22,15],[79,34,19,14]),('31150',[76,34,22,16],[76,34,22,16]),
                    ('32410',[75,34,22,16],[75,34,22,16]),('32400-claras',[40,17,8,5],[40,17,8,5])]:
            self.assertEqual(list(RULES[rule].flat.values),flat)
            self.assertEqual(list(RULES[rule].steep.values),steep)
            self._check_four_groups(inv([('x',self.one,[(311,1.)])]),{(tagged(311),()):rule},((.5,flat),(.75,steep)))
        key1=(312,(40,),(),19);key2=(312,(45,),(),19)
        mixed=({'x':(bytes(self.one.ExportToWkb()),10000.)},
               {'x':[(key1,.6),(key2,.4)]},{key1:6000.,key2:4000.},10000.)
        self._check_four_groups(mixed,{key1:'31130',key2:'32400-claras'},
            ((.5,[72.4,32.,16.4,11.]),(.75,[63.4,27.2,14.6,10.4])),fractional=True)

    def test_nave_requires_evidence_without_inferring_activity(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, nave_review, propose
        for uses in ((), (1120,), (4200,), (2310,), (1120,2310)):
            key=(101,(27,),uses)
            self.assertTrue(native_review_required(key))
            self.assertIsNone(propose(key)[1])
            self.assertTrue({'12100-granjas','12100','12110','12120'} <= set(candidate_keys(key)))
            self.assertTrue(set(candidate_keys((101,(),uses))) <= set(candidate_keys(key)))
        for c in (102,104,111,121,122):
            self.assertEqual(candidate_keys((c,(27,))),candidate_keys((c,())))
        self.assertEqual(candidate_keys((101,(27,28))),['13300'])
        self.assertFalse(candidate_keys((101,(26,27,28))))
        self.assertFalse(candidate_keys((210,(27,))))
        self.assertFalse(candidate_keys((101,(27,47))))
        self.assertFalse(candidate_keys((210,(27,47))))
        self.assertFalse(nave_review((101,())))
        self.assertFalse(nave_review((tagged(121),(27,))))
        self.assertTrue(nave_review((101,(27,29))))

    def test_nave_profiles_notes_and_declared_fraction(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import default_rule, choice_reason, profile_status
        nave=(101,(27,)); grass=(300,())
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(nave,.2),(grass,.8)]},{nave:2000.,grass:8000.},10000.)
        for rule,flat,steep in [('12100-granjas',[68.8,30.8,15.2,9.2],[47.2,21.2,12.8,8.4]),
                                ('12100',[65.2,28.8,14.2,8.6],[43.6,19.2,11.8,7.8]),
                                ('12110',[66.4,29.4,14.6,8.8],[44.8,19.8,12.2,8.])]:
            selected={nave:rule,grass:'32100'}
            self._check_four_groups(original,selected,((.5,flat),(.75,steep),(1.,steep)),fractional=True)
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                for note in ('','Auxiliar WFS · Catastro currentUse 2_agriculture','Hipótesis WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'27'):
                        write_approved_po(None,None,None,None,original,None,selected,{nave:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        for code,initial,status in [(121,'12100-granjas','provisional'),(130,'12110','provisional')]:
            source=inv([('x',self.one,[(code,1.)])])
            result=refine_inventory(source,{'features':{'x':{'observation_date':'2017-01-01'}},
                'auxiliary_clc2018':data([('121',self.one)])},self.analysis)
            key=result[1]['x'][0][0]
            key_rule,note=recommend(key[0],context_info(key))
            self.assertEqual(default_rule(tagged(code)),initial)
            self.assertEqual(profile_status(tagged(code)),status)
            self.assertEqual(key_rule,initial)
            self.assertFalse(has_user_evidence(note))
            self.assertEqual(result[0],source[0])
        self.assertIn('27',choice_reason(tagged(130),'12110'))

    def test_vessels_and_waste_active_cover_not_water_by_parcel_use(self):
        from caumax_consulta.siose_ar import candidate_keys, propose, native_review_required
        from caumax_consulta.siose_wfs import needs_justification, default_rule
        for attrs in ((),(51,),(52,),(53,),(26,),(29,)):
            sig=(106,attrs)
            self.assertTrue(native_review_required(sig))
            self.assertEqual(propose(sig),(['51220','51210'],None))
        self.assertEqual(candidate_keys((106,(),(4321,))),['51220','51210','12120'])
        self.assertEqual(candidate_keys((106,(26,),(4321,))),['51220','51210'])
        self.assertEqual(candidate_keys((106,(),(4331,))),['51220','51210'])
        self.assertEqual(candidate_keys((106,(28,))),['13300'])
        for sig in ((106,(51,52)),(106,(26,28)),(106,(47,)),(105,(47,)),(133,(47,)),(133,(26,28))):
            self.assertEqual(candidate_keys(sig),[])
        for cov in (101,104,111,133,999):
            self.assertNotIn('51220',candidate_keys((cov,(),(4321,))))
        self.assertEqual(propose((133,())),(['13200'],'13200'))
        self.assertTrue(native_review_required((133,(),(4321,))))
        self.assertEqual(candidate_keys((133,(),(4321,))),['13200'])
        code=tagged(172)
        self.assertEqual(default_rule(code),'13200')
        self.assertFalse(needs_justification(code,'13200'))
        self.assertTrue(needs_justification(code,'12120'))
        for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS · anterior'):
            with self.assertRaisesRegex(ValueError,'residuos'):
                decision_note(code,'12120',note)
        evidence='Ensayo: vaso de tratamiento biológico, geometría y fecha 2017, ficha de la instalación.'
        self.assertEqual(decision_note(code,'12120',evidence),evidence)

    def test_vessel_profiles_fractions_and_legacy_evidence(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        basin=(106,(),(4321,)); waste=(133,(),(4331,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(basin,.25),(waste,.75)]},{basin:2500.,waste:7500.},10000.)
        for rule,expected in [('51220',[15,8.25,6,4.5]),('12120',[16.5,9.25,6.75,5.25])]:
            selected={basin:rule,waste:'13200'}
            self._check_four_groups(original,selected,((.5,expected),(.75,expected),(1.,expected)),fractional=True)
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                for note in ('','Auxiliar WFS · CLC2018 512','Hipótesis WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'106 BET'):
                        write_approved_po(None,None,None,None,original,None,selected,{basin:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
                old=Path(folder)/'old.json'
                old.write_text(json.dumps({'rules':[dict(coverage=106,attributes=[],uses=[4321],
                    rule=rule,proposed_rules=['51220','51210','12120'])]}))
                self.assertEqual(read_approved_rules(old)[1],{basin:rule})
        code=tagged(172); key=(code,())
        for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS · anterior'):
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        {key:'12120'},{key:note},target,0,lambda:False)
                self.assertFalse(target.exists())
        original=inv([('x',self.one,[(172,1.)])])
        for family in ('121','512'):
            result=refine_inventory(original,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
            key=result[1]['x'][0][0]
            rule,note=recommend(code,context_info(key))
            self.assertEqual(rule,'13200')
            self.assertFalse(has_user_evidence(note))
            self.assertEqual(result[0],original[0])
            self.assertEqual(sum(result[2].values()),10000.)

    def test_energy_native_candidates_and_no_parcel_propagation(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, energy_review, propose
        self.assertTrue(energy_review((111,())))
        self.assertIsNone(propose((111,()))[1])
        for use in (2400,2410,2420,2430,2441,2442,2443,2444):
            for cov in (101,111):
                key=(cov,(),(use,))
                self.assertTrue(native_review_required(key))
                self.assertIsNone(propose(key)[1])
                self.assertTrue({'12100','12110','12120'} <= set(candidate_keys(key)))
            for cov in (104,121,300,320,514,142,999):
                self.assertEqual(candidate_keys((cov,(),(use,))),candidate_keys((cov,())))
            for cov in (300,320,514,142,999):
                self.assertFalse(energy_review((cov,(),(use,))))
        self.assertEqual(candidate_keys((111,(28,),(2442,))),['13300'])
        self.assertFalse(candidate_keys((111,(26,28),(2442,))))
        self.assertFalse(candidate_keys((111,(47,),(2442,))))
        self.assertFalse(candidate_keys((999,(),(2442,))))
        self.assertFalse(energy_review((tagged(171),(),(2442,))))

    def test_energy_profiles_fraction_and_legacy_evidence(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import decision_note, needs_justification, default_rule
        panel=(111,(),(2442,)); grass=(300,(),(2442,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(panel,.2),(grass,.8)]},{panel:2000.,grass:8000.},10000.)
        for rule,flat,steep in [('12120',[65.2,28.8,14.2,8.6],[43.6,19.2,11.8,7.8]),
                                ('12110',[66.4,29.4,14.6,8.8],[44.8,19.8,12.2,8.])]:
            selected={panel:rule,grass:'32100'}
            self._check_four_groups(original,selected,((.5,flat),(.75,steep),(1.,steep)),fractional=True)
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                for note in ('','Auxiliar WFS · IMD 2018','Hipótesis WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'111 OCT'):
                        write_approved_po(None,None,None,None,original,None,selected,{panel:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        c=tagged(171)
        self.assertEqual(default_rule(c),'12120')
        self.assertFalse(needs_justification(c,'12120'))
        for r in ('12100','12110'):
            self.assertTrue(needs_justification(c,r))
            for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS · anterior'):
                with self.assertRaisesRegex(ValueError,'energética'):
                    decision_note(c,r,note)
            self.assertEqual(decision_note(c,r,'Ensayo: recinto de producción, ortofoto 2017 y plano de drenaje.'),'Ensayo: recinto de producción, ortofoto 2017 y plano de drenaje.')
        original=inv([('x',self.one,[(171,1.)])])
        refined=refine_inventory(original,{'auxiliary_clc2018':data([('121',self.one)])},self.analysis)
        key=refined[1]['x'][0][0]
        rule,note=recommend(c,context_info(key))
        self.assertEqual(rule,'12120')
        self.assertFalse(has_user_evidence(note))
        self.assertEqual(refined[0],original[0])
        self.assertEqual(sum(refined[2].values()),10000.)

    def test_special_crop_signatures_and_legacy_evidence(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose
        from caumax_consulta.siose_ar_dialog import write_approved_po
        dry=['21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N']
        wet=['21210-R','21210-N']
        for c,g in ((200,31),(210,31),(200,33),(210,33),(210,32)):
            for attrs,expected in [((),dry+wet),((31,),dry),((32,),wet),((36,),['21220']+wet)]:
                key=(c,attrs,(),g)
                self.assertEqual(candidate_keys(key),expected)
                self.assertIsNone(propose(key)[1])
                self.assertTrue(native_review_required(key))
        for c,g in ((200,32),(241,32),(200,34),(241,34)):
            self.assertEqual(candidate_keys((c,(31,),(),g)),['22210']+dry)
            self.assertEqual(candidate_keys((c,(32,),(),g)),['22223']+wet)
            self.assertEqual(candidate_keys((c,(36,),(),g)),['21220','22223']+wet)
            self.assertNotIn('24100',candidate_keys((c,(),(),g)))
            self.assertNotIn('31100',candidate_keys((c,(),(),g)))
        for key in [(210,(38,),(),31),(241,(38,),(),34),(200,(37,),(),32),(200,(31,32),(),33),
                    (210,(),(),34),(222,(),(),32),(280,(),(),33),(241,(),(),31)]:
            self.assertEqual(candidate_keys(key),[],key)
            self.assertTrue(native_review_required(key))
        self.assertEqual(candidate_keys((200,(47,38),(),34)),['33400'])
        self.assertEqual(candidate_keys((241,(31,))),['22210']+dry)
        for key,rule in [((200,(31,),(),31),'21100-cereales-R'),((241,(32,),(),34),'22223'),
                         ((200,(31,),(),33),'21100-viveros'),((210,(38,),(),31),'21100-abandonadas')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=key[0],attributes=key[1],crop_group=key[3],
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(saved,{key:rule})
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        saved,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_special_crop_wfs_context_and_profiles(self):
        from caumax_consulta.siose_ar import RULES
        from caumax_consulta.siose_wfs import candidate_rules
        code=tagged(235)
        pairs={
            '21100-cereales-R':([34,21,14,12],[29,17,10,8]),
            '21100-cereales-N':([34,21,14,12],[32,19,12,10]),
            '21100-hortalizas-R':([29,19,14,11],[23,13,8,6]),
            '21100-hortalizas-N':([29,19,14,11],[25,16,11,8]),
            '21210-R':([47,25,16,13],[37,20,12,9]),
            '21210-N':([47,25,16,13],[42,23,14,11]),
            '22200':([95,42,22,15],[80,34,19,14]),
            '22210':([75,34,19,14],[62,28,15,10]),
            '22223':([95,42,22,15],[80,34,19,14]),
        }
        original=inv([('x',self.one,[(235,1.)])])
        self.assertEqual(set(candidate_rules(code)),set(pairs))
        for rule,(flat,steep) in pairs.items():
            self.assertEqual(list(RULES[rule].flat.values),flat)
            self.assertEqual(list(RULES[rule].steep.values),steep)
            if rule!='22200':
                for note in ('','Auxiliar WFS · anterior','Hipótesis WFS · anterior'):
                    with self.assertRaisesRegex(ValueError,'Justifique'):
                        decision_note(code,rule,note)
                self.assertEqual(decision_status(code,rule,decision_note(code,rule,
                    'Caso sintético: especie, cubierta, geometría, riego, laboreo, fecha y fuente')),'supervisada')
            self._check_four_groups(original,{(code,()):rule},((.5,flat),(.75,steep)))
        for family,regime in [('211','S'),('212','R'),('222','S')]:
            refined=refine_inventory(original,{'features':{'x':{'observation_date':'2017-01-01'}},
                     'auxiliary_clc2018':data([(family,self.one)]),
                     'auxiliary_sigpac':data([(regime+':2017',self.one)])},self.analysis)
            key=refined[1]['x'][0][0]
            info=context_info(key)
            self.assertIn('CLC2018 '+family,info['detail'])
            rule,note=recommend(key[0],info)
            self.assertEqual(rule,'22200')
            self.assertEqual(decision_status(key[0],rule,note),'provisional')
            self.assertEqual(refined[0],original[0])
        self.assertIn('21100-hortalizas-R',compatible_rules(235,regime='S'))
        self.assertIn('21210-N',compatible_rules(235,regime='R'))
        self.assertNotIn('21100-hortalizas-R',compatible_rules(235,regime='R'))
        # Synthetic declared component fractions, not inferred species or area.
        key1=(200,(31,),(),33);key2=(241,(32,),(),32)
        mixed=({'x':(bytes(self.one.ExportToWkb()),10000.)},
               {'x':[(key1,.6),(key2,.4)]},{key1:6000.,key2:4000.},10000.)
        self._check_four_groups(mixed,{key1:'21100-hortalizas-R',key2:'22223'},
            ((.5,[55.4,28.2,17.2,12.6]),(.75,[45.8,21.4,12.4,9.2])),fractional=True)

    def test_channel_attribute_requires_evidence_and_respects_fractions(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po, read_approved_rules
        from caumax_consulta.siose_wfs import choice_reason, profile_status
        self.assertEqual(profile_status(tagged(511)),'stable')
        self.assertIn('esporádico',choice_reason(tagged(511),'51110'))
        self.assertIn('transmisión',choice_reason(tagged(511),'51110'))
        # An independently declared 20% component is counted once, whether
        # ground actually is riparian soil or a confirmed channel.
        canopy=(312,(41,46)); pasture=(300,())
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(canopy,.2),(pasture,.8)]},{canopy:2000.,pasture:8000.},10000.)
        for rule,flat,steep in [('31150',[79.2,34.8,18.,11.2],[57.6,25.2,15.6,10.4]),
                               ('51110',[64.,28.,13.6,8.],[42.4,18.4,11.2,7.2])]:
            selected={canopy:rule,pasture:'32100'}
            self._check_four_groups(original,selected,((.5,flat),(.75,steep)),fractional=True)
            with TemporaryDirectory() as folder:
                target=Path(folder)/'po.tif'
                with self.assertRaisesRegex(ValueError,'cauce o suelo de ribera'):
                    write_approved_po(None,None,None,None,original,None,selected,{},target,0,lambda:False)
                self.assertFalse(target.exists())
        for coverage,attrs,rule in [(320,[46],'32300'),(511,[52],'51110'),(511,[46],'51110')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'old.json'
                path.write_text(json.dumps({'rules':[dict(coverage=coverage,attributes=attrs,
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,selected,notes=read_approved_rules(path)
                key=next(iter(selected))
                with self.assertRaisesRegex(ValueError,'cauce o suelo de ribera'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                                      selected,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_association_legacy_decisions_not_automatic(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po, read_approved_rules
        for c,attrs,crop,rule in [(251,[38],None,'21100-abandonadas'),(200,[],22,'23100-abandonados'),
                (251,[],None,'24230-R'),(200,[],16,'24212')]:
            with TemporaryDirectory() as folder:
                path=Path(folder)/'legacy.json'
                path.write_text(json.dumps({'rules':[dict(coverage=c,attributes=attrs,crop_group=crop,
                    rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(path)
                self.assertEqual(list(saved.values()),[rule])
                key=next(iter(saved))
                with self.assertRaisesRegex(ValueError,'justificación'):
                    write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                        saved,notes,Path(folder)/'po.tif',0,lambda:False)

    def test_association_profiles_and_declared_fraction(self):
        original=inv([('x',self.one,[(236,.6),(233,.4)])])
        selected={(tagged(236),()):'24222',(tagged(233),()):'22100'}
        self._check_four_groups(original,selected,((.5,[87,38.8,20.8,14.6]),
            (.75,[72.8,31.6,17.4,12.4])),fractional=True)

    def test_crop_composites_do_not_inherit_the_campaign_or_the_first_candidate(self):
        # Even a declaration in the observation year does not identify
        # component layout, crop dominance, irrigation fractions or tillage.
        for code,initial in [(236,'24212'),(250,'24230-R')]:
            orig=inv([('x',self.one,[(code,1.)])])
            for observed in (None,'2016-01-01T00:00:00','2026-03-01'):
                doc={'features':{'x':{'observation_date':observed}},
                     'auxiliary_clc2018':data([('242',self.one)]),
                     'auxiliary_sigpac':data([('R:2026',self.one)])}
                key=refine_inventory(orig,doc,self.analysis)[1]['x'][0][0]
                info=context_info(key)
                self.assertNotIn(initial,info['candidate_rules'])
                self.assertIn('SIGPAC 2026',info['detail'])
                for choices in (info['candidate_rules'],list(reversed(info['candidate_rules']))):
                    rule,note=recommend(key[0],dict(info,candidate_rules=choices))
                    self.assertEqual(rule,initial)
                    self.assertEqual(decision_status(key[0],rule,note),'provisional')
                self.assertEqual(decision_status(key[0],initial,'Auxiliar WFS · CLC2018'),'provisional')

    def test_crop_partial_overlapping_and_mixed_evidence(self):
        crop=inv([('x',self.one,[(236,1.)]),('y',self.two,[(250,1.)]),
                  ('z',self.three,[(236,.55),(250,.45)])])
        partial=rectangle(self.x,self.y,self.x+97,self.y+100)
        doc={'auxiliary_sigpac':data([('R:2017',partial),('S:2017',self.two),
                                       ('R:2017',self.two),('R:2017',self.three)])}
        self.assertEqual(refine_inventory(crop,doc,self.analysis),crop)

    def test_composite_crop_raster_respects_fractions_and_three_percent(self):
        original=inv([('x',self.one,[(236,.6),(250,.4)])])
        selected={k:recommend(k[0],None)[0] for k in original[2]}
        cases=((.5,[59.8,29.2,17,12.8]),(.75,[49.6,23.6,13,9.2]))
        self._check_four_groups(original,selected,cases,fractional=True)

    def test_agroforestry_at_three_percent_in_all_four_groups(self):
        # Record the engine convention for the 24420 boundary, not a new table.
        original=inv([('x',self.one,[(260,1.)])])
        cases=((.5,[80,35,17,10]),(.75,[53,23,14,9]),(1.,[53,23,14,9]))
        self._check_four_groups(original,{(tagged(260),()):'24420'},cases)

    def test_community_raster_evidence_and_profiles(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        compound=(104,(),(3410,)); road=(143,(),(3410,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(compound,.6),(road,.4)]},{compound:6000.,road:4000.},10000.)
        for rule,expected in [('12100',[4.,2.8,2.2,2.2]),('14220',[32.2,14.2,8.8,6.4])]:
            self._check_four_groups(original,{compound:rule,road:'12200'},
                                    ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [(compound,'14220'),((122,(),(3310,)),'12120'),((121,(26,),(3330,)),'12120')]:
            for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaises(ValueError):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())

    def test_utility_raster_evidence_and_profiles(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        waste=(133,(),(4331,)); treatment=(104,(),(4332,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(waste,.6),(treatment,.4)]},{waste:6000.,treatment:4000.},10000.)
        expected=[14.4,8.2,6.,4.8]
        self._check_four_groups(original,{waste:'13200',treatment:'12120'},
                                ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [(treatment,'12120'),((122,(),(4332,)),'12120'),((133,(26,),(4331,)),'13200')]:
            for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaises(ValueError):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())

    def test_industry_evidence_and_four_groups(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification, candidate_rules, profile_status
        from caumax_consulta.siose_wfs_validation import profile_ranges
        factory=(104,(),(2220,)); road=(143,(),(2220,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(factory,.7),(road,.3)]},{factory:7000.,road:3000.},10000.)
        for rule,expected in [('12110',[8.7,5.2,3.8,3.1]),('12100',[4.5,3.1,2.4,2.4]),('12300',[1.,1.,1.,1.])]:
            self._check_four_groups(original,{road:'12200',factory:rule},
                ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [((104,(),(2170,)),'12110'),(factory,'12300'),
                         ((tagged(130),()),'12100'),((tagged(130),()),'12300')]:
            for note in ('','Auxiliar WFS · CLC2018 121','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        code=tagged(130)
        self.assertEqual(candidate_rules(code),['12110','12100'])
        self.assertEqual(profile_status(code),'provisional')
        self.assertEqual(profile_ranges(130),((6,12),(4,7),(3,5),(3,4))*2)
        for alt in ('12100','12300','13300'):
            self.assertTrue(needs_justification(code,alt))
            with self.assertRaisesRegex(ValueError,'Justifique'):
                decision_note(code,alt,'Auxiliar WFS · CLC2018 121',manual=True)
        source=inv([('x',self.one,[(130,1.)])])
        for family in ('121','123','133'):
            refined=refine_inventory(source,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
            key=refined[1]['x'][0][0]
            choice,note=recommend(code,context_info(key))
            self.assertEqual(choice,'12110')
            self.assertFalse(has_user_evidence(note))
            self.assertEqual(refined[0],source[0])
            self.assertEqual(sum(refined[2].values()),10000.)

    def test_recreation_evidence_and_four_groups(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification
        golf=(102,(),(3431,)); road=(143,(),(3431,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(golf,.6),(road,.4)]},{golf:6000.,road:4000.},10000.)
        for rule,expected in [('14210',[47.8,19.6,11.2,8.2]),('14220',[32.2,14.2,8.8,6.4])]:
            self._check_four_groups(original,{road:'12200',golf:rule},
                ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [((102,()),'14100'),((112,()),'14220'),((104,(),(3133,)),'14220'),
                         ((tagged(140),()),'14210'),((tagged(114),()),'14220')]:
            for note in ('','Auxiliar WFS · CLC2018 142','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        for code,initial in ((140,'12120'),(114,'14100')):
            for alt in ('14210','14220','14200'):
                self.assertTrue(needs_justification(tagged(code),alt))
                with self.assertRaisesRegex(ValueError,'Justifique'):
                    decision_note(tagged(code),alt,'Auxiliar WFS · CLC2018 142',manual=True)
            source=inv([('x',self.one,[(code,1.)])])
            for family in ('121','141','142'):
                refined=refine_inventory(source,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                choice,note=recommend(tagged(code),context_info(refined[1]['x'][0][0]))
                self.assertEqual(choice,initial)
                self.assertFalse(has_user_evidence(note))
                self.assertEqual(refined[0],source[0])

    def test_urban_residential_commercial_gate(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification
        road=(143,(),(5000,)); garden=(102,(),(5000,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(road,.6),(garden,.4)]},{road:6000.,garden:4000.},10000.)
        expected=[21.8,9.8,6.2,4.6]
        self._check_four_groups(original,{road:'12200',garden:'14100'},
              ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [((104,(),(5000,)),'11200'),((101,(),(3110,)),'12100'),
                         ((101,()),'11100'),(garden,'14100'),((tagged(113),()),'11210')]:
            for note in ('','Auxiliar WFS · CLC2018 112','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'5000 residencial'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        for code,initial in ((111,'11100'),(112,'11200'),(113,'11200')):
            tagged_code=tagged(code)
            self.assertFalse(needs_justification(tagged_code,initial))
            for alt in ('11100' if code!=111 else '11200','11210','11220','12100'):
                self.assertTrue(needs_justification(tagged_code,alt))
                with self.assertRaisesRegex(ValueError,'Justifique'):
                    decision_note(tagged_code,alt,'Auxiliar WFS · CLC2018 112',manual=True)
            source=inv([('x',self.one,[(code,1.)])])
            for family in ('111','112','121'):
                refined=refine_inventory(source,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                choice,note=recommend(tagged_code,context_info(refined[1]['x'][0][0]))
                self.assertEqual(choice,initial)
                self.assertFalse(has_user_evidence(note))
                self.assertEqual(refined[0],source[0])
                self.assertEqual(sum(refined[2].values()),10000.)

    def test_port_air_four_groups_and_supervision(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification
        air=(104,(),(4130,)); grass=(290,(),(4130,))
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(air,.6),(grass,.4)]},{air:6000.,grass:4000.},10000.)
        self._check_four_groups(original,{air:'12400',grass:'23100'},
            ((.5,[62.4,30.4,13.6,9.2]),(.75,[42.4,21.6,12.,8.8]),(1.,[42.4,21.6,12.,8.8])),fractional=True)
        for key,rule in [(air,'12400'),(grass,'23100'),((121,(),(4140,)),'12300')]:
            for note in ('','Auxiliar WFS · CLC2018 124','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'4130/4140'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        for code,initial in ((162,'12300'),(163,'12400')):
            tagged_code=tagged(code)
            self.assertFalse(needs_justification(tagged_code,initial))
            for alternative in ('12100','14200','52300','23100'):
                self.assertTrue(needs_justification(tagged_code,alternative))
                with self.assertRaisesRegex(ValueError,'Justifique'):
                    decision_note(tagged_code,alternative,'Auxiliar WFS · CLC2018 123',manual=True)
            source=inv([('x',self.one,[(code,1.)])])
            for family in ('123','124','142','523'):
                refined=refine_inventory(source,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                choice,note=recommend(tagged_code,context_info(refined[1]['x'][0][0]))
                self.assertEqual(choice,initial)
                self.assertFalse(has_user_evidence(note))
                self.assertEqual(refined[0],source[0])
                self.assertEqual(sum(refined[2].values()),10000.)
        self.assertNotEqual(decision_status(tagged(162),'12300','Auxiliar WFS · CLC2018 123'),'auxiliar')

    def test_wetland_peat_supervision_and_four_groups(self):
        from caumax_consulta.siose_ar_dialog import write_approved_po
        from caumax_consulta.siose_wfs import needs_justification
        hum=(400,()); peat=(412,())
        original=({'x':(bytes(self.one.ExportToWkb()),10000.)},
                  {'x':[(hum,.7),(peat,.3)]},{hum:7000.,peat:3000.},10000.)
        for rule,expected in [('41100',[75.8,31.1,8.9,6.2]),
                              ('32400-empantanadas',[116.4,46.5,17.3,11.8])]:
            self._check_four_groups(original,{hum:rule,peat:'41200'},
                ((.5,expected),(.75,expected),(1.,expected)),fractional=True)
        for key,rule in [(hum,'41100'),(hum,'41200'),(hum,'32400-empantanadas'),
                         ((412,(),(1330,)),'41200'),((412,(47,)),'33400'),
                         ((400,(52,)),'41100')]:
            for note in ('','Auxiliar WFS · CLC2018 412','Hipótesis WFS'):
                with TemporaryDirectory() as folder:
                    target=Path(folder)/'po.tif'
                    with self.assertRaisesRegex(ValueError,'humedal/turbera'):
                        write_approved_po(None,None,None,None,({},{},{key:1.},1.),None,
                            {key:rule},{key:note},target,0,lambda:False)
                    self.assertFalse(target.exists())
        for code,initial in ((411,'41100'),(412,'41200')):
            tagged_code=tagged(code)
            self.assertFalse(needs_justification(tagged_code,initial))
            for alternative in ('23100','32100','41100' if code==412 else '41200','32400-empantanadas'):
                self.assertTrue(needs_justification(tagged_code,alternative))
                with self.assertRaisesRegex(ValueError,'[Jj]ustifi'):
                    decision_note(tagged_code,alternative,'Auxiliar WFS · CLC2018 412',manual=True)
            source=inv([('x',self.one,[(code,1.)])])
            for family in ('411','412','324','231'):
                refined=refine_inventory(source,{'auxiliary_clc2018':data([(family,self.one)])},self.analysis)
                choice,note=recommend(tagged_code,context_info(refined[1]['x'][0][0]))
                self.assertEqual(choice,initial)
                self.assertFalse(has_user_evidence(note))
                self.assertEqual(refined[0],source[0])
                self.assertEqual(sum(refined[2].values()),10000.)
        self.assertNotEqual(decision_status(tagged(412),'41200','Auxiliar WFS · CLC2018 412'),'auxiliar')

    def _check_four_groups(self,original,selected,cases,*,fractional=False):
        import numpy as np
        from osgeo import gdal
        from caumax_consulta.siose_ar import make_cover
        from caumax_consulta.internal_po import compute_internal_po
        a=SimpleNamespace(geometry_wkb=bytes(self.one.ExportToWkb()),crs_wkt=self.analysis.crs_wkt,
                          area_m2=10000,cell_width=25,cell_height=25)
        cover=make_cover(original,selected,a.crs_wkt)
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            for i,(rise,expected) in enumerate(cases):
                # 25 m spacing, exact slopes 2%, 3%, 4%. One column for each group.
                for name,row in [('dem',100+rise*np.arange(6)),('soil',[1,1,2,3,4,4])]:
                    ds=gdal.GetDriverByName('GTiff').Create(str(tmp/(name+'.tif')),6,6,1,gdal.GDT_Float32)
                    ds.SetGeoTransform((self.x-25,25,0,self.y+125,0,-25))
                    ds.SetProjection(a.crs_wkt)
                    ds.GetRasterBand(1).WriteArray(np.tile(row,(6,1)))
                    ds=None
                target=tmp/f'po{i}.tif'
                result=compute_internal_po(a,tmp/'dem.tif',tmp/'soil.tif',cover,target)
                actual=gdal.Open(str(target)).ReadAsArray()
                if fractional:
                    np.testing.assert_allclose(actual,np.tile(expected,(4,1)),atol=1e-5)
                else:
                    np.testing.assert_array_equal(actual,np.tile(expected,(4,1)))
                self.assertAlmostEqual(result['stats']['mean_mm'],sum(expected)/4,places=5)
                self.assertAlmostEqual(result['stats']['valid_fraction'],1.)
                self.assertAlmostEqual(sum(r['percent'] for r in result['rows']),100.)

    def test_mosaic_review_retains_manual_rule_and_raster(self):
        from osgeo import gdal
        from caumax_consulta.siose_ar_dialog import write_approved_po
        combined=rectangle(self.x,self.y,self.x+200,self.y+100)
        a=SimpleNamespace(geometry_wkb=bytes(combined.ExportToWkb()),crs_wkt=self.analysis.crs_wkt,
                          area_m2=20000,cell_width=25,cell_height=25)
        original=inv([('farm',self.one,[(260,1.)]),('scrub',self.two,[(340,1.)])])
        doc={'auxiliary_clc2018':data([('244',self.one),('333',self.two)])}
        refined=refine_inventory(original,doc,a)
        key=refined[1]['farm'][0][0]
        with TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            src=tmp/'wfs.json'
            src.write_text(json.dumps(doc))
            for name,value in [('dem',100),('soil',3)]:
                ds=gdal.GetDriverByName('GTiff').Create(str(tmp/(name+'.tif')),12,8,1,gdal.GDT_Float32)
                ds.SetGeoTransform((self.x-50,25,0,self.y+150,0,-25))
                ds.SetProjection(a.crs_wkt)
                ds.GetRasterBand(1).Fill(value)
                ds=None
            for manual,expected in ((False,17.5),(True,19.5)):
                choices={k:recommend(k[0],context_info(k)) for k in refined[2]}
                if manual:
                    choices[key]=('24410','Supuesto supervisado de prueba, pasto adehesado')
                selected={k:v[0] for k,v in choices.items()}
                target=tmp/f'po_{manual}.tif'
                result=write_approved_po(a,tmp/'dem.tif',tmp/'soil.tif',src,refined,None,
                    selected,{k:v[1] for k,v in choices.items()},target,0,lambda:False)
                self.assertAlmostEqual(result['stats']['mean_mm'],expected)
                self.assertAlmostEqual(result['stats']['valid_fraction'],1.)
                self.assertAlmostEqual(gdal.Open(str(target)).ReadAsArray().mean(),expected)
                log,saved,_=read_approved_rules(target.with_suffix('.siose.json'))
                self.assertEqual(saved,selected)
                statuses={r['cod_iige']:r['status'] for r in log['rules']}
                self.assertEqual(statuses,{260:'supervisada' if manual else 'provisional',340:'provisional'})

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
        with self.assertRaises(ValueError):
            decision_note(tagged(210),'21210-R',manual=True)
        note=decision_note(tagged(210),'21100-cereales-R',manual=True)
        self.assertFalse(has_user_evidence(note));self.assertEqual(decision_status(tagged(210),'21100-cereales-R',note),'provisional')
        self.assertEqual(compatible_rules(231,regime='S'),['22210'])
        self.assertEqual(compatible_rules(231,regime='R'),['22221'])
        self.assertNotIn('33400',compatible_rules(311,forest='open'))

if __name__=='__main__':unittest.main()
