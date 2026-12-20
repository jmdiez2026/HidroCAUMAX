from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from osgeo import ogr, osr, gdal
from caumax_consulta.siose_ar import read_inventory, make_cover, propose, RULES, NAMES
from caumax_consulta.internal_po import compute_internal_po


class SioseTests(unittest.TestCase):
    def test_grass_product_does_not_identify_permanent_meadow(self):
        from caumax_consulta.siose_ar import candidate_keys, conflicts, native_review_required
        dry=['21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N']
        wet=['21210-R','21210-N']
        for attrs,arable in [((),dry+wet),((31,),dry),((32,),wet)]:
            k=(200,attrs,(),14)
            self.assertEqual(candidate_keys(k),['23100']+arable)
            self.assertTrue(native_review_required(k))
            self.assertIsNone(propose(k)[1])
            k=(210,attrs,(),14)
            self.assertEqual(candidate_keys(k),arable)
            self.assertFalse(conflicts(k))
            self.assertTrue(native_review_required(k))
            for c in (290,300,301,302):
                k=(c,attrs,(),14)
                self.assertEqual(candidate_keys(k),candidate_keys((c,attrs)))
                self.assertTrue(native_review_required(k))
        self.assertEqual(candidate_keys((280,(),(),14)),[])
        self.assertEqual(candidate_keys((290,())),['23100','23100-arbolados','24330'])
        for c in (290,300,301,302):
            for k in [(c,(37,)),(c,(),(),17),(c,(37,),(),14)]:
                self.assertTrue(conflicts(k))
                self.assertEqual(candidate_keys(k),[])
                self.assertTrue(native_review_required(k))
            for k in [(c,(38,)),(c,(),(),22)]:
                self.assertIn('23100-abandonados',candidate_keys(k))
                self.assertNotIn('21100-abandonadas',candidate_keys(k))
                self.assertTrue(native_review_required(k))
        self.assertIn('32100',candidate_keys((300,(38,))))
        self.assertIn('32311',candidate_keys((301,(38,))))
        self.assertIn('24410',candidate_keys((302,(38,))))
        self.assertEqual(candidate_keys((200,(37,),(),14)),dry+wet)
        self.assertEqual(candidate_keys((200,(38,),(),14)),['21100-abandonadas','23100-abandonados'])

    def test_grass_legacy_requires_review_at_recalculation(self):
        import json
        from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
        from caumax_consulta.siose_wfs import tagged
        cases=[((200,(),(),14),'23100'),((290,(37,)),'21100-cereales-R'),
               ((300,(38,)),'21100-abandonadas'),((290,()),'24330'),
               ((tagged(240),()),'24330'),((tagged(240),()),'23100-arbolados')]
        with tempfile.TemporaryDirectory() as tmp:
            for sig,rule in cases:
                log=Path(tmp)/'old.json'
                log.write_text(json.dumps({'rules':[dict(coverage=sig[0],attributes=sig[1],
                    crop_group=sig[3] if len(sig)>3 else None,rule=rule,proposed_rules=[rule],justification='')]}))
                _,saved,notes=read_approved_rules(log)
                self.assertEqual(saved,{sig:rule})
                with self.assertRaises(ValueError):
                    write_approved_po(None,None,None,None,({},{},{sig:1.},1.),None,
                        saved,notes,Path(tmp)/'test.tif',0,lambda:False)

    def test_community_services_not_cover(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, COMMUNITY_USE_CODES
        for u in COMMUNITY_USE_CODES:
            for c in (101,104,111,121):
                k=(c,(),(u,))
                self.assertTrue(native_review_required(k))
                self.assertIsNone(propose(k)[1])
                self.assertEqual('14220' in candidate_keys(k),u in (3340,3410))
                if u not in (3340,3410):
                    self.assertTrue({'12100','12120'} <= set(candidate_keys(k)))
            for c in (112,143,200,300,310,514,999):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
            self.assertEqual(candidate_keys((122,(),(u,))),[])
            self.assertNotIn('14210',candidate_keys((102,(),(u,))))
            self.assertNotIn('12120',candidate_keys((121,(26,),(u,))))
            self.assertEqual(candidate_keys((104,(47,),(u,))),[])
        self.assertIn('14210',candidate_keys((102,(),(3410,3431))))
        self.assertIn('14220',candidate_keys((102,(),(3410,))))
        self.assertNotIn('14220',candidate_keys((102,(),(3320,))))

    def test_utility_signatures_distinguish_activity_and_cover(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, propose, UTILITY_USE_CODES
        for u in UTILITY_USE_CODES:
            for c in (101,104,111,121):
                k=(c,(),(u,))
                self.assertTrue(native_review_required(k))
                self.assertIsNone(propose(k)[1])
                self.assertEqual('13200' in candidate_keys(k),u==4331)
                if u != 4331:
                    self.assertTrue({'12100','12120'} <= set(candidate_keys(k)))
            for c in (102,112,143,200,290,310,514,999):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
            self.assertEqual(candidate_keys((122,(),(u,))),[])
        for u in (4331,4332,4340):
            self.assertEqual(candidate_keys((133,(),(u,))),['13200'])
            for state in (26,29,47):
                self.assertEqual(candidate_keys((133,(state,),(u,))),[])
            self.assertEqual(candidate_keys((133,(28,),(u,))),['13300'])
        self.assertNotIn('12120',candidate_keys((121,(26,),(4200,))))
        self.assertEqual(candidate_keys((104,(47,),(4332,))),[])
        self.assertEqual(candidate_keys((106,(),(4321,))),['51220','51210','12120'])

    def test_native_over_water_attribute_does_not_identify_water_fraction(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, conflicts, OVER_WATER_COVERS
        from caumax_consulta.siose_wfs_crosswalk import native_channel_rows
        for cov in OVER_WATER_COVERS:
            sig=(cov,(46,))
            self.assertTrue(native_review_required(sig))
            self.assertFalse(conflicts(sig))
            self.assertIsNone(propose(sig)[1])
            self.assertIn('51110',candidate_keys(sig))
            self.assertNotIn('51120',candidate_keys(sig))
        self.assertIn('31150',candidate_keys((312,(41,46))))
        self.assertEqual(candidate_keys((302,(46,),(1600,))),candidate_keys((302,(46,))))
        self.assertEqual(candidate_keys((312,(46,47))),['33400','51110'])
        for key in [(999,(46,)),(511,(46,)),(141,(46,)),(330,(46,)),(320,(46,90)),(312,(31,46))]:
            self.assertTrue(conflicts(key))
            self.assertEqual(candidate_keys(key),[])
        for flags in [(52,),(53,)]:
            self.assertTrue(native_review_required((511,flags)))
            self.assertEqual(candidate_keys((511,flags)),['51110'])
            self.assertIsNone(propose((511,flags))[1])
        self.assertFalse(native_review_required((511,(51,))))
        self.assertEqual(candidate_keys((511,(52,53))),[])
        self.assertEqual(candidate_keys((999,(),(6320,))),[])
        self.assertEqual(sum(r[2]=='—' for r in native_channel_rows()),5)

    def test_native_road_cover_does_not_inherit_parcel_use_or_unsealed_profile(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, road_review
        from caumax_consulta.siose_wfs_crosswalk import native_road_rows, rows
        for cov in (140,142,143,144):
            for use in ((),(4111,),(5000,),(1200,)):
                sig=(cov,(),use)
                self.assertEqual(candidate_keys(sig),['12200'])
                self.assertTrue(native_review_required(sig))
                self.assertIsNone(propose(sig)[1])
        for cov in (142,143,144):
            self.assertEqual(candidate_keys((cov,(),(4122,))),['12200'])
        self.assertEqual(candidate_keys((140,(),(4122,))),['12220','12200'])
        self.assertTrue(road_review((104,(),(4112,))))
        self.assertFalse(road_review((104,(),(1120,))))
        self.assertFalse(road_review((141,())))
        self.assertTrue(road_review((142,(28,))))
        self.assertEqual(candidate_keys((142,(28,))),['13300'])
        self.assertEqual(candidate_keys((140,(26,28))),[])
        self.assertEqual(propose((141,()))[1],'12210')
        native=rows()[2]
        self.assertIn('condicionada',next(row for row in native if row[0]=='144')[5])
        self.assertEqual(len(native_road_rows()),21)

    def test_rural_uses_and_unidentified_urban_cover(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, conflicts, ATTRS
        from caumax_consulta.siose_wfs_crosswalk import NATIVE, rows
        self.assertIn(26,ATTRS)
        for cov in (101,104,111,121):
            for use in (1120,1200,1410):
                sig=(cov,(),(use,))
                keys=candidate_keys(sig)
                self.assertIn('12100',keys)
                self.assertEqual('12100-granjas' in keys,use==1120)
                self.assertTrue(native_review_required(sig))
                self.assertIsNone(propose(sig)[1])
        for sig in [(122,()),(122,(),(1120,)),(122,(),(5000,)),(122,(26,))]:
            self.assertEqual(candidate_keys(sig),[])
            self.assertTrue(native_review_required(sig))
        self.assertEqual(candidate_keys((121,())),['11200'])
        self.assertNotIn('13300',candidate_keys((121,(),(6100,))))
        self.assertEqual(candidate_keys((121,(28,))),['13300'])
        for sig in [(101,(26,),(1120,)),(111,(29,),(1200,)),(121,(28,))]:
            self.assertTrue(native_review_required(sig))
            self.assertFalse(conflicts(sig))
            self.assertNotIn('33300',candidate_keys(sig))
            self.assertNotIn('21100-abandonadas',candidate_keys(sig))
        self.assertTrue(conflicts((101,(26,28))))
        self.assertEqual(candidate_keys((101,(26,28))),[])
        self.assertTrue(conflicts((210,(26,))))
        self.assertEqual(candidate_keys((106,(),(1410,))),candidate_keys((106,())))
        self.assertEqual(candidate_keys((313,(),(1200,))),candidate_keys((313,())))
        self.assertNotIn('12100',candidate_keys((210,(31,),(1120,))))
        self.assertNotIn('122',NATIVE[113].split())
        self.assertEqual(NATIVE[354],'330')
        self.assertEqual(next(row for row in rows()[2] if row[0]=='122')[3],'Supervisión obligatoria')

    def test_abandoned_woody_crops_not_arable_abandonment(self):
        from caumax_consulta.siose_ar import candidate_keys, abandoned_vine_olive
        vine = ['22100','32100','32200','32210','32300','32311','32312','32400','23100-abandonados']
        olive = ['32300','32311','32312','32200','32210']
        for c, crop, expected in ((231,10,vine),(232,15,olive)):
            for key in ((c,(38,)),(c,(),(),22),(200,(38,),(),crop)):
                with self.subTest(key=key):
                    self.assertEqual(abandoned_vine_olive(key),c)
                    self.assertEqual(candidate_keys(key),expected)
                    self.assertIsNone(propose(key)[1])
            self.assertIsNone(abandoned_vine_olive((c,(),(6200,))))
            self.assertEqual(candidate_keys((c,(38,47))),['33400'])
            self.assertEqual(candidate_keys((c,(31,32,38))),[])
        self.assertEqual(propose((231,(31,)))[1],'22110')
        self.assertEqual(propose((232,(32,)))[1],'22320')
        self.assertEqual(candidate_keys((210,(38,)))[0],'21100-abandonadas')

    def test_abandoned_fruits_and_other_permanent_crops(self):
        from caumax_consulta.siose_ar import abandoned_woody_crop, candidate_keys
        from caumax_consulta.siose_wfs import needs_justification
        for c, crop in ((222,11),(223,12),(224,13),(241,None)):
            signatures = [(c,(38,)),(c,(),(),22)]
            if crop is not None:
                signatures.append((200,(38,),(),crop))
            for key in signatures:
                with self.subTest(key=key):
                    self.assertEqual(abandoned_woody_crop(key),c)
                    keys = candidate_keys(key)
                    self.assertNotIn('21100-abandonadas',keys)
                    self.assertIn('32400',keys)
                    self.assertIn('23100-abandonados',keys)
                    self.assertIsNone(propose(key)[1])
            self.assertIsNone(abandoned_woody_crop((c,(),(6200,))))
            self.assertEqual(candidate_keys((c,(38,47))),['33400'])
            self.assertEqual(candidate_keys((c,(31,32,38))),[])
        self.assertIn('31100',candidate_keys((224,())))
        self.assertIn('31100',candidate_keys((200,(31,),(),13)))
        self.assertTrue(needs_justification(224,'31100'))
        self.assertTrue(needs_justification(200,'31100'))
        self.assertNotIn('24100',candidate_keys((241,())))
        for regime in ((),(31,),(32,)):
            for rule in candidate_keys((241,regime)):
                self.assertTrue(needs_justification(241,rule))
            self.assertIsNone(propose((241,regime))[1])

    def test_native_grass_shrub_conditioned_profiles(self):
        from caumax_consulta.siose_ar import candidate_keys, propose
        from caumax_consulta.siose_wfs import needs_justification
        from caumax_consulta.siose_wfs_crosswalk import NATIVE
        self.assertEqual(NATIVE[320],'300')
        self.assertEqual(NATIVE[240],'290')
        for c in (300,301,320):
            self.assertIn('33300',candidate_keys((c,())))
            self.assertTrue(needs_justification(c,'33300'))
            self.assertIsNone(propose((c,()))[1])
        for r in ('32200','32210','32220','32300','32320'):
            self.assertIn(r,candidate_keys((301,())))
            self.assertTrue(needs_justification(301,r))
        self.assertEqual(candidate_keys((301,(42,)))[:2],['24410','24400'])
        self.assertIn('32311',candidate_keys((301,(42,))))
        self.assertEqual(candidate_keys((301,(47,))),['33400'])

    def test_native_green_cover_does_not_prove_golf(self):
        from caumax_consulta.siose_ar import candidate_keys, USES
        from caumax_consulta.siose_wfs import needs_justification
        self.assertEqual(USES[3431],'14210')
        self.assertEqual(propose((102,())),(['14100','14210'],None))
        self.assertEqual(propose((102,(),(3431,))),(['14210','14100'],None))
        self.assertEqual(propose((102,(),(3441,))),(['14100'],None))
        self.assertEqual(candidate_keys((102,())),['14100','14210'])
        self.assertTrue(needs_justification(102,'14210'))
        self.assertTrue(needs_justification(102,'14100'))
        self.assertEqual(RULES['14210'].flat.values,(79,32,18,13))

    def test_linear_railway_not_automatically_complex(self):
        from caumax_consulta.siose_ar import candidate_keys, USES
        from caumax_consulta.siose_wfs import needs_justification
        self.assertEqual(USES[4121],'12200')
        self.assertEqual(USES[4122],'12220')
        self.assertEqual(propose((145,())),(['12200','12220'],None))
        self.assertEqual(propose((145,(),(4121,))),(['12200','12220'],None))
        self.assertEqual(propose((145,(),(4122,))),(['12220','12200'],None))
        self.assertEqual(set(candidate_keys((145,(),(4121,4122)))),{'12200','12220'})
        self.assertTrue(needs_justification(145,'12220'))
        self.assertFalse(needs_justification(145,'12200'))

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
            for table, rows in [('T_POLIGONOS',[('p','parcel1')]),('T_VALORES',[('p',210,'31',60.),('p',231,'31',40.)])]:
                spatial = table=='T_POLIGONOS'
                layer = ds.CreateLayer('SAR_20_01_'+table,ref if spatial else None,
                                       ogr.wkbPolygon if spatial else ogr.wkbNone)
                fields = [('ID_POLYGON',ogr.OFTString),('ID_PARCELA',ogr.OFTString)] if spatial else [
                    ('ID_POLYGON',ogr.OFTString),('ID_COBERTURA',ogr.OFTInteger),
                    ('ID_ATRIBUTOS',ogr.OFTString),('SUPERF_POR',ogr.OFTReal)]
                for name,kind in fields:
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
            import sqlite3
            with sqlite3.connect(path) as db:
                db.execute('ALTER TABLE SAR_20_01_T_VALORES ADD COLUMN DA_CPROD_GRUPO INTEGER')
                db.execute('ALTER TABLE SAR_20_01_T_VALORES ADD COLUMN SUPERF_POR_SINREDONDEO REAL')
                db.execute('UPDATE SAR_20_01_T_VALORES SET DA_CPROD_GRUPO=1 WHERE ID_COBERTURA=210')
            db.close()
            revised = read_inventory(path,analysis)
            self.assertAlmostEqual(revised[2][210,(31,),(),1],240.)
            with sqlite3.connect(path) as db:
                db.execute('UPDATE SAR_20_01_T_VALORES SET DA_CPROD_GRUPO=33 WHERE ID_COBERTURA=210')
            db.close()
            specialized = read_inventory(path,analysis)
            self.assertAlmostEqual(specialized[2][210,(31,),(),33],240.)
            from caumax_consulta.siose_ar import candidate_keys,native_review_required
            self.assertTrue(native_review_required((210,(31,),(),33)))
            self.assertNotIn('21100-viveros',candidate_keys((210,(31,),(),33)))

            with sqlite3.connect(path) as db:
                db.execute("UPDATE SAR_20_01_T_VALORES SET ID_COBERTURA=312, ID_ATRIBUTOS='40', DA_CPROD_GRUPO=19 WHERE ID_COBERTURA=210")
            db.close()
            forest = read_inventory(path,analysis)
            signature = (312,(40,),(),19)
            self.assertAlmostEqual(forest[2][signature],240.)
            self.assertTrue(native_review_required(signature))
            self.assertIn('32400-claras',candidate_keys(signature))
            self.assertIn('31130',candidate_keys(signature))
            self.assertIsNone(propose(signature)[1])
            with sqlite3.connect(path) as db:
                db.execute("UPDATE SAR_20_01_T_VALORES SET ID_COBERTURA=210, ID_ATRIBUTOS='31', DA_CPROD_GRUPO=24 WHERE ID_COBERTURA=312")
                db.execute("CREATE TABLE SAR_20_01_T_USOS_MULTIPLES_AGRUPADOS (ID_PARCELA TEXT, USO INTEGER)")
                db.execute("INSERT INTO SAR_20_01_T_USOS_MULTIPLES_AGRUPADOS VALUES ('parcel1',1600)")
            db.close()
            multi = read_inventory(path,analysis)
            self.assertAlmostEqual(multi[2][210,(31,),(1600,),24],240.)
            self.assertAlmostEqual(multi[2][231,(31,),(1600,)],160.)
            self.assertIn('24420',candidate_keys((210,(31,),(1600,),24)))
            self.assertIn('21100-cereales-R',candidate_keys((210,(31,),(1600,),24)))
            self.assertNotIn('24420',candidate_keys((231,(31,),(1600,))))

            target = folder/'po.tif'
            result = compute_internal_po(analysis,folder/'dem.tif',folder/'soil.tif',cover,target)
            self.assertAlmostEqual(result['stats']['mean_mm'],16.)
            self.assertTrue((gdal.Open(str(target)).ReadAsArray()==16).all())

    def test_fire_priority_and_explicit_review(self):
        for code in NAMES:
            self.assertEqual(propose((int(code),(31,47),(1600,))),
                             ([],None) if code in ('105','106','111','132','133','400','412') else (['33400'],None))
        self.assertNotIn('33400',propose((330,()))[0])
        self.assertNotIn('33400',propose((316,(45,)))[0])
        for band in (RULES['33400'].flat,RULES['33400'].steep):
            self.assertEqual(band.values,(15,8,6,4))
        self.assertEqual(propose((101,(),(4130,)))[0][0],'12400')
        self.assertEqual(propose((300,(),(1600,)))[0][0],'24410')
        for code in NAMES:
            choices, default = propose((int(code),()))
            self.assertEqual(bool(choices),code not in ('122','999'))
            self.assertTrue(set(choices) <= {r.code for r in RULES.values()})

    def test_parcel_context_and_partial_burn(self):
        import sqlite3
        from caumax_consulta.siose_ar import _parcel_uses
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.execute('CREATE TABLE T_USOS_MULTIPLES_AGRUPADOS(ID_PARCELA TEXT,USO INT)')
        db.executemany('INSERT INTO T_USOS_MULTIPLES_AGRUPADOS VALUES (?,?)',
                       [('p',1600),('p',1110),('other',3431)])
        self.assertEqual(dict(_parcel_uses(db,{'id':'p'})),{'p':{1600,1110}})
        burned, intact = (316,(47,)),(316,())
        inv = ({'x':(b'',100)},{'x':[(burned,.25),(intact,.75)]},{burned:25,intact:75},100)
        cover = make_cover(inv,{burned:'33400',intact:'31200'},'')
        self.assertEqual(cover.features[0].siose_rule.flat.values[2],24.75)

    def test_catalogue_and_all_attributes(self):
        from caumax_consulta.siose_ar import ATTRS, CROPS, USES, candidate_keys
        self.assertEqual((len(NAMES),len(ATTRS),len(USES),len(CROPS)), (62,20,86,26))
        for code in NAMES:
            for a in [()] + [(i,) for i in ATTRS]:
                k = (int(code),a)
                keys = candidate_keys(k)
                self.assertTrue(set(keys) <= RULES.keys(),k)
                auto = propose(k)[1]
                if auto:
                    self.assertIn(auto,keys)
                self.assertEqual('33400' in keys,47 in a and code not in ('105','106','111','132','133','400','412'))
        for u in USES:
            self.assertTrue(set(candidate_keys((101,(),(u,)))) <= RULES.keys())
        self.assertEqual(candidate_keys((999,())),[])
        self.assertEqual(candidate_keys((302,()))[0],'23100-arbolados')
        self.assertEqual(candidate_keys((302,(),(1600,)))[0],'24410')
        self.assertEqual(candidate_keys((210,(),(1600,)))[0],'24420')

    def test_native_industry_signatures(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, INDUSTRY_USE_CODES
        from caumax_consulta.siose_wfs_crosswalk import native_industry_rows
        for u in INDUSTRY_USE_CODES:
            for c in (101,104,111,121):
                sig=(c,(),(u,))
                keys=candidate_keys(sig)
                self.assertTrue({'12110','12100'} <= set(keys),sig)
                self.assertIsNone(propose(sig)[1])
                self.assertTrue(native_review_required(sig))
                self.assertEqual('12300' in keys,u==2220)
                self.assertNotIn('13100',keys)
                self.assertNotIn('12100-granjas',keys)
                self.assertNotIn('12110',candidate_keys((121,(26,),(u,))))
                self.assertEqual(candidate_keys((104,(28,),(u,))),['13300'])
                self.assertEqual(candidate_keys((104,(47,),(u,))),[])
            for c in (102,106,112,132,133,143,200,290,310,515,999,122):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())),(c,u))
        self.assertIn('12100-granjas',candidate_keys((101,(27,),(2310,)))) # nave permits conditional farm alternative, NOT proof
        self.assertNotIn('12300',candidate_keys((101,(26,),(2220,))))
        self.assertEqual(len(native_industry_rows()),420)

    def test_native_recreation_signatures(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required
        from caumax_consulta.siose_wfs_crosswalk import native_recreation_rows
        for c in (101,104,121):
            self.assertIn('14220',candidate_keys((c,(),(3133,))))
            self.assertTrue({'12120','14220'} <= set(candidate_keys((c,(),(3422,)))))
            self.assertNotIn('14200',candidate_keys((c,(),(3450,))))
        self.assertEqual(candidate_keys((102,(),(3441,))),['14100'])
        self.assertEqual(candidate_keys((102,(),(3431,))),['14210','14100'])
        self.assertIn('14220',candidate_keys((102,(),(3442,))))
        self.assertNotIn('14210',candidate_keys((102,(),(3432,))))
        for c in (102,112):
            self.assertTrue(native_review_required((c,())))
        for c in (105,143,290,300,310,122,999):
            for u in (3133,3431,3442):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
        self.assertEqual(candidate_keys((104,(47,),(3133,))),[])
        self.assertEqual(candidate_keys((104,(28,),(3133,))),['13300'])
        self.assertNotIn('14220',candidate_keys((104,(26,),(3133,))))
        self.assertEqual(len(native_recreation_rows()),212)

    def test_native_urban_signatures(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required
        from caumax_consulta.siose_wfs_crosswalk import native_urban_rows
        for c in (101,104):
            sig=(c,(),(5000,))
            self.assertTrue(set(('11100','11200','11210','11220')) <= set(candidate_keys(sig)))
            self.assertIsNone(propose(sig)[1])
            self.assertTrue(native_review_required(sig))
            self.assertEqual(candidate_keys((c,(47,),(5000,))),[])
            self.assertEqual(candidate_keys((c,(28,),(5000,))),['13300'])
        self.assertEqual(candidate_keys((121,(),(5000,))),['11200'])
        self.assertEqual(candidate_keys((122,(),(5000,))),[])
        for c in (101,104,111,121):
            for u in (3110,3120,3131,3132,3140):
                self.assertTrue({'12100','12120'} <= set(candidate_keys((c,(),(u,)))))
        for c in (101,104,111):
            self.assertTrue({'14200','14220'} <= set(candidate_keys((c,(),(3131,)))))
        for c in (102,105,112,143,290,300,301,302,330,999):
            for u in (5000,3110,3131):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
        self.assertEqual(len(native_urban_rows()),119)

    def test_native_port_air_components(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required
        for c in (101,104,111):
            self.assertIn('12400',candidate_keys((c,(),(4130,))))
            self.assertIn('12300',candidate_keys((c,(),(4140,))))
            for u in (4130,4140):
                self.assertIsNone(propose((c,(),(u,)))[1])
                self.assertTrue(native_review_required((c,(),(u,))))
                self.assertEqual(propose((c,(47,),(u,))),([],None))
                self.assertEqual(candidate_keys((c,(28,),(u,))),['13300'])
            for a in (26,29):
                self.assertNotIn('12300',candidate_keys((c,(a,),(4140,))))
                self.assertIn('12400',candidate_keys((c,(a,),(4130,))))
        self.assertIn('12300',candidate_keys((121,(),(4140,))))
        self.assertNotIn('12400',candidate_keys((121,(),(4130,))))
        for c in (102,112,122,290,300,301,302,330,140,511,513,515,523):
            for u in (4130,4140):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
        self.assertIn('12400',candidate_keys((104,(),(4130,4140))))
        self.assertIn('12300',candidate_keys((104,(),(4130,4140))))

    def test_native_wetland_and_peat_signatures(self):
        from caumax_consulta.siose_ar import candidate_keys, wetland_review, native_review_required, conflicts
        self.assertEqual(candidate_keys((400,())),['41100','41200','32400-empantanadas'])
        self.assertEqual(propose((400,()))[1],None)
        self.assertTrue(native_review_required((400,())))
        self.assertEqual(propose((412,())),(['41200'],'41200'))
        self.assertFalse(wetland_review((412,())))
        for c in (400,412):
            for flag in (46,47,51,52,53,38,40):
                self.assertTrue(conflicts((c,(flag,))))
                self.assertEqual(propose((c,(flag,))),([],None))
            self.assertEqual(propose((c,(),(),14)),([],None))
            for u in (6310,6320,1330,1110,1200,1410):
                self.assertEqual(candidate_keys((c,(),(u,))),candidate_keys((c,())))
                self.assertIsNone(propose((c,(),(u,)))[1])
                self.assertTrue(native_review_required((c,(),(u,))))
        for c in (290,300,312,513,999):
            self.assertNotIn('41200',candidate_keys((c,(),(6320,))))

    def test_specific_snczi_rows(self):
        from caumax_consulta.siose_ar import candidate_keys as keys
        self.assertEqual(keys((210,(31,),(),1)),['21100-cereales-R','21100-cereales-N'])
        self.assertEqual(keys((210,(31,),(),4)),['21100-hortalizas-R','21100-hortalizas-N'])
        self.assertEqual(keys((210,(32,),(),1)),['21210-R','21210-N'])
        self.assertEqual(keys((210,(32,),(),2)),['21300'])
        self.assertNotIn('21300',keys((210,(32,))))
        self.assertEqual(keys((200,(32,),(),15)),['22320'])
        self.assertEqual(keys((210,(38,)))[0],'21100-abandonadas')
        self.assertEqual(keys((300,(38,)))[0],'23100-abandonados')
        self.assertEqual(keys((101,(),(1120,)))[0],'12100-granjas')
        self.assertNotIn('22222',keys((224,(32,))))
        self.assertEqual(keys((316,(45,)))[0],'32400-claras')

    def test_herbaceous_fallow_and_abandonment_are_distinct(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, conflicts
        dry=['21100-cereales-R','21100-cereales-N','21100-hortalizas-R','21100-hortalizas-N']
        wet=['21210-R','21210-N']
        for c in (200,210):
            for flag,expected in [((),dry+wet),((31,),dry),((32,),wet)]:
                for key in ((c,tuple(sorted(flag+(37,)))),(c,flag,(),17)):
                    self.assertEqual(candidate_keys(key),expected,key)
                    self.assertTrue(native_review_required(key),key)
                    self.assertIsNone(propose(key)[1])
                    self.assertNotIn('21300',candidate_keys(key))
                    self.assertNotIn('21100-viveros',candidate_keys(key))
            for key in ((c,(32,37),(),2),(c,(37,),(),2)):
                self.assertIn('21300',candidate_keys(key))
                self.assertTrue(native_review_required(key))
                self.assertIsNone(propose(key)[1])
            for key in ((c,(37,38)),(c,(38,),(),17),(c,(37,),(),22)):
                self.assertTrue(conflicts(key),key)
                self.assertEqual(candidate_keys(key),[],key)
            for key in ((c,(38,),(),1),(c,(38,),(),2)):
                self.assertEqual(candidate_keys(key),['21100-abandonadas','23100-abandonados'])
                self.assertTrue(native_review_required(key))
        self.assertEqual(candidate_keys((210,(38,))),['21100-abandonadas','23100-abandonados'])
        self.assertEqual(candidate_keys((200,(38,))),[])
        self.assertEqual(candidate_keys((210,())),dry+wet)
        for group in (3,6,7,9):
            self.assertEqual(candidate_keys((210,(31,),(),group)),dry)
            self.assertTrue(native_review_required((210,(31,),(),group)))

    def test_herbaceous_review_legacy_and_gate(self):
        import json
        from caumax_consulta.siose_ar_dialog import read_approved_rules, write_approved_po
        from caumax_consulta.siose_ar import RULES
        pairs=[((210,(37,)), '21100-viveros'),((210,(38,)), '21100-abandonadas'),
               ((210,(31,)), '21100-cereales-R'),((210,(32,),(),1),'21210-R'),
               ((200,(32,37),(),2),'21300')]
        with tempfile.TemporaryDirectory() as tmp:
            for sig,rule in pairs:
                with self.subTest(sig=sig,rule=rule):
                    log=Path(tmp)/'old.json'
                    log.write_text(json.dumps({'rules':[dict(coverage=sig[0],attributes=sig[1],
                        crop_group=sig[3] if len(sig)>3 else None,rule=rule,proposed_rules=[rule],justification='')]}))
                    _,saved,notes=read_approved_rules(log)
                    self.assertEqual(saved,{sig:rule})
                    with self.assertRaises(ValueError):
                        write_approved_po(None,None,None,None,({},{},{sig:1.},1.),None,
                            saved,notes,Path(tmp)/'test.tif',0,lambda:False)
        for key,flat,steep in [('21100-abandonadas',(20,14,11,8),(16,10,7,5)),
                                ('23100-abandonados',(58,25,12,7),(24,14,8,6)),
                                ('21300',(47,25,16,13),(47,25,16,13))]:
            self.assertEqual((RULES[key].flat.values,RULES[key].steep.values),(flat,steep))

    def test_permanent_product_is_not_physical_cover_or_fallow(self):
        from caumax_consulta.siose_ar import candidate_keys, native_review_required, conflicts, PERMANENT
        from caumax_consulta.siose_ar_dialog import write_approved_po, read_approved_rules
        import json
        for group,cov in PERMANENT.items():
            for regime in ((),(31,),(32,)):
                sig=(200,regime,(),group)
                self.assertTrue(native_review_required(sig))
                self.assertIsNone(propose(sig)[1])
                self.assertTrue(candidate_keys(sig))
                for k in (sig,(cov,regime,(),group)):
                    bad=(k[0],tuple(sorted(regime+(37,))),(),group)
                    self.assertTrue(conflicts(bad))
                    self.assertEqual(candidate_keys(bad),[])
                rule=candidate_keys(sig)[0]
                with tempfile.TemporaryDirectory() as folder:
                    log=Path(folder)/'prior.json'
                    log.write_text(json.dumps({'rules':[dict(coverage=200,attributes=regime,
                        crop_group=group,rule=rule,proposed_rules=[rule],justification='')]}))
                    _,saved,notes=read_approved_rules(log)
                    self.assertEqual(saved,{sig:rule})
                    with self.assertRaisesRegex(ValueError,'justificación'):
                        write_approved_po(None,None,None,None,({},{},{sig:1.},1.),None,
                            saved,notes,Path(folder)/'po.tif',0,lambda:False)
        for group in (None,12,13):
            for attrs in ((),(31,),(32,)):
                sig=(223,attrs,(),group)
                self.assertFalse(conflicts(sig))
                self.assertIn('31100',candidate_keys(sig))
                self.assertTrue(native_review_required(sig))
                self.assertEqual('22220' in candidate_keys(sig),31 not in attrs)
                self.assertEqual('22210' in candidate_keys(sig),32 not in attrs)
        self.assertTrue(native_review_required((222,())))
        self.assertFalse(native_review_required((222,(31,))))
        self.assertFalse(native_review_required((222,(32,))))
        self.assertEqual(propose((231,(31,)))[1],'22110')
        self.assertEqual(propose((232,(32,)))[1],'22320')
        for stem in ('221','223'):
            for k in (stem+'10',stem+'20'):
                self.assertEqual(RULES[k].flat.values,RULES[stem+'00'].flat.values)
                self.assertEqual(RULES[k].steep.values,RULES[stem+'00'].steep.values)

    def test_conflicts_and_fire(self):
        from caumax_consulta.siose_ar import candidate_keys, conflicts
        for key in [(232,(31,32)),(511,(51,52)),(231,(31,),(),15),
                    (210,(31,),(),2),(232,(32,),(),9999),(141,(90,))]:
            self.assertTrue(conflicts(key))
            self.assertEqual(propose(key),([],None))
        for flag in [43,44,45]:
            self.assertNotIn('33400',candidate_keys((316,(flag,))))
            self.assertEqual(candidate_keys((316,(flag,47))),['33400'])

    def test_fire_spatial_fraction_fine_grid(self):
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25830)
        def rect(x0,x1):
            return bytes(ogr.CreateGeometryFromWkt(
                f'POLYGON (({x0} 10,{x1} 10,{x1} 30,{x0} 30,{x0} 10))').ExportToWkb())
        analysis = SimpleNamespace(geometry_wkb=rect(10,30), crs_wkt=ref.ExportToWkt(),
                                   area_m2=400,cell_width=5,cell_height=5)
        a,b = (316,(47,)),(316,())
        inv = ({'a':(rect(10,11),20),'b':(rect(11,30),380)},
               {'a':[(a,1.)],'b':[(b,1.)]},{a:20,b:380},400)
        cover = make_cover(inv,{a:'33400',b:'31200'},analysis.crs_wkt)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name,value in [('dem',100),('soil',3)]:
                ds = gdal.GetDriverByName('GTiff').Create(str(folder/(name+'.tif')),8,8,1,gdal.GDT_Float32)
                ds.SetGeoTransform((0,5,0,40,0,-5))
                ds.SetProjection(ref.ExportToWkt())
                ds.GetRasterBand(1).Fill(value)
                ds = None
            target = folder/'po.tif'
            result = compute_internal_po(analysis,folder/'dem.tif',folder/'soil.tif',cover,target)
            self.assertAlmostEqual(result['stats']['mean_mm'],29.75)
            self.assertTrue((gdal.Open(str(target)).ReadAsArray()[:,0]==26).all())

    def test_candidate_consistency_across_crop_groups(self):
        from caumax_consulta.siose_ar import ATTRS, CROPS, candidate_keys, conflicts
        for c in NAMES:
            for group in [None,*CROPS]:
                for attrs in [(),(31,32),(47,42),*((i,) for i in ATTRS)]:
                    k = (int(c),attrs,(),group)
                    proposed, default = propose(k)
                    keys = candidate_keys(k)
                    self.assertEqual(set(proposed),{RULES[v].code for v in keys},k)
                    if default:
                        self.assertIn(default,keys)
                        self.assertFalse(conflicts(k))
                    self.assertEqual('33400' in keys,47 in attrs and k[0] not in (105,106,111,132,133,400,412),k)
