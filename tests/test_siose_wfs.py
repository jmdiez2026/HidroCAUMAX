"""CODIIGE is a separate catalogue; exact GML mosaic fractions feed P0."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import patch
from io import BytesIO
from urllib.parse import parse_qs,urlsplit
from urllib.error import HTTPError
import xml.etree.ElementTree as ET
from osgeo import ogr,osr,gdal
from caumax_consulta.siose_wfs import (CATALOG,FORMAT,tagged,default_rule,candidate_rules,parse_page,inventory,bounds_for,
    profile_status,choice_reason,needs_justification,CONTEXT_ONLY)
from caumax_consulta.siose_ar import RULES,make_cover,propose,candidate_keys,read_inventory
from caumax_consulta.internal_po import compute_internal_po


def sample(parts):
    mosaic=''.join(f'<lcv:mosaic><lcv:LandCoverValue><lcv:class xlink:href="https://registro.idee.es/codelist/CODIIGEValue/{code}"/><lcv:coveredPercentage>{pct}</lcv:coveredPercentage></lcv:LandCoverValue></lcv:mosaic>' for code,pct in parts)
    return f'''<wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs/2.0" xmlns:lcv="http://inspire.ec.europa.eu/schemas/lcv/4.0" xmlns:gml="http://www.opengis.net/gml/3.2" xmlns:xlink="http://www.w3.org/1999/xlink" numberMatched="1" numberReturned="1"><wfs:member><lcv:LandCoverUnit gml:id="one"><lcv:geometry><gml:Surface srsName="http://www.opengis.net/def/crs/EPSG/0/4258"><gml:patches><gml:PolygonPatch><gml:exterior><gml:LinearRing><gml:posList>42.600 -4.880 42.600 -4.878 42.602 -4.878 42.602 -4.880 42.600 -4.880</gml:posList></gml:LinearRing></gml:exterior></gml:PolygonPatch></gml:patches></gml:Surface></lcv:geometry><lcv:landCoverObservation><lcv:LandCoverObservation>{mosaic}<lcv:observationDate>2016-01-01T00:00:00</lcv:observationDate></lcv:LandCoverObservation></lcv:landCoverObservation></lcv:LandCoverUnit></wfs:member></wfs:FeatureCollection>'''.encode()

class WfsTests(unittest.TestCase):
    def test_three_concurrent_tiles_and_deterministic_merge(self):
        from threading import Barrier, get_ident
        from caumax_consulta import siose_wfs as w
        barrier=Barrier(3,timeout=5)
        owner=get_ident()
        updates=[]
        def progress(value):
            self.assertEqual(get_ident(),owner)
            updates.append(value)
        def response(request,**kw):
            x=float(parse_qs(urlsplit(request.full_url).query)['BBOX'][0].split(',')[1])
            barrier.wait()
            return BytesIO(sample([(312,100)]).replace(b'id="one"',f'id="p{x}"'.encode()))
        with TemporaryDirectory() as tmp, patch.object(w,'bounds_for',return_value=(42.,-5.,42.02,-4.86)), \
                patch.object(w,'urlopen',side_effect=response),patch.object(w,'_enrich',side_effect=lambda a,r,*args:r):
            record=json.loads(w.fetch(None,tmp,progress=progress).read_text())
            longitudes=[float(pid[1:]) for pid in record['features']]
            self.assertEqual(len(longitudes),3)
            self.assertEqual(longitudes,sorted(longitudes))
            self.assertEqual(updates,sorted(updates))
            self.assertEqual(updates[-1],100)

    def test_contained_tile_reuse_and_forced_refresh(self):
        from caumax_consulta import siose_wfs as w
        bounds=(42.59,-4.89,42.61,-4.87)
        def response(*args,**kw):
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp, patch.object(w,'bounds_for',return_value=bounds) as box, \
                patch.object(w,'urlopen',side_effect=response) as http,patch.object(w,'_enrich',side_effect=lambda a,r,*args:r):
            first=w.fetch(None,tmp)
            box.return_value=(42.6001,-4.8799,42.6019,-4.8781)
            second=w.fetch(None,tmp)
            self.assertNotEqual(first,second)
            self.assertEqual(json.loads(first.read_text())['features'],json.loads(second.read_text())['features'])
            self.assertEqual(http.call_count,1)
            w.fetch(None,tmp,force_refresh=True)
            self.assertEqual(http.call_count,2)
            box.return_value=(42.6001,-4.8799,42.611,-4.8781)
            w.fetch(None,tmp)
            self.assertEqual(http.call_count,3)

    def test_auxiliary_concurrent_failure_isolation(self):
        from threading import Barrier
        from time import monotonic
        from caumax_consulta import siose_wfs as w,siose_wfs_attributes as attrs,siose_wfs_auxiliary as aux
        gate=Barrier(3,timeout=5)
        def read(*args,**kwargs):
            gate.wait()
            return {'status':'ok'}
        def fail(*args,**kwargs):
            gate.wait()
            raise OSError('sin servicio')
        with patch.object(aux,'fetch',side_effect=read),patch.object(attrs,'fetch_sigpac',side_effect=fail), \
                patch.object(attrs,'fetch_mfe',side_effect=read):
            data=w._enrich(None,{'features':{'one':{'parts':[[210,.5],[312,.5]]}}},lambda:False,monotonic()+70)
            self.assertEqual(data['auxiliary_clc2018']['status'],'ok')
            self.assertEqual(data['auxiliary_mfe']['status'],'ok')
            self.assertEqual(data['auxiliary_sigpac']['status'],'unavailable')

    def test_cached_geometry_isolated_across_grid_and_evidence_changes(self):
        from caumax_consulta import siose_layers,siose_wfs_auxiliary as aux
        data,_=parse_page(sample([(312,100)]),lambda:False)
        ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
        g=ogr.CreateGeometryFromWkt('POLYGON ((345000 4717000,347000 4717000,347000 4719000,345000 4719000,345000 4717000))')
        a=SimpleNamespace(geometry_wkb=bytes(g.ExportToWkb()),crs_wkt=ref.ExportToWkt(),
                          area_m2=g.GetArea(),cell_width=25,cell_height=25)
        record={'format':FORMAT,'bounds':bounds_for(a),'features':data}
        with TemporaryDirectory() as tmp,patch.object(siose_layers,'_last_pair',None), \
                patch.object(aux,'refine_inventory',wraps=aux.refine_inventory) as refine:
            path=Path(tmp)/'mask.json'
            path.write_text(json.dumps(record))
            first=siose_layers.load_pair(path,a,0,lambda:False)
            first[0][0].clear()
            a.cell_width=a.cell_height=5
            second=siose_layers.load_pair(path,a,0,lambda:False)
            self.assertTrue(second[0][0])
            self.assertEqual(refine.call_count,1)
            with self.assertRaises(InterruptedError):
                siose_layers.load_pair(path,a,0,lambda:True)
            data['one']['parts']=[[210,1.]]
            path.write_text(json.dumps(record))
            third=siose_layers.load_pair(path,a,0,lambda:False)
            self.assertNotEqual(second[0][2],third[0][2])
            self.assertEqual(refine.call_count,2)

    def test_automatic_rule_reuses_only_identical_evidence(self):
        from caumax_consulta import siose_controls as ui, siose_wfs_auxiliary as aux
        ui._automatic_rule.cache_clear()
        self.addCleanup(ui._automatic_rule.cache_clear)
        first=(tagged(210),(),(),None,'{"detail":"CLC2018 211","candidate_rules":["21100-cereales-R"]}')
        second=first[:4]+('{"detail":"CLC2018 212","candidate_rules":["21210-R"]}',)
        with patch.object(aux,'recommend',wraps=aux.recommend) as recommend:
            value=ui._automatic_rule(first)
            self.assertEqual(value,ui._automatic_rule(first))
            ui._automatic_rule(second)
            self.assertEqual(recommend.call_count,2)

    def test_elapsed_progress_and_cache_metrics(self):
        from caumax_consulta import siose_controls as ui
        with patch.object(ui,'monotonic',side_effect=[0.,1.,3.,5.]):
            tracker=ui._WfsProgress()
            tracker.update('tiles',53,3,2,75)
            line,_=tracker.display()
            self.assertIn('75 %',line)
            self.assertIn('53 polígonos',line)
            self.assertIn('2 en caché',line)
            self.assertIn('00:03',line)
            self.assertIn('Teselas WFS: 4.00 s',tracker.display()[1])

    def test_large_pages_follow_next_and_show_records_before_tile_completion(self):
        from caumax_consulta import siose_wfs as w, siose_controls as ui
        from threading import get_ident
        tracker = ui._WfsProgress()
        owner = get_ident()
        updates, requests = [], []
        def update(value):
            self.assertEqual(get_ident(),owner)
            updates.append(value)
        def response(request,**kw):
            query = parse_qs(urlsplit(request.full_url).query)
            start,count = (int(query[key][0]) for key in ('STARTINDEX','COUNT'))
            requests.append((start,count))
            if start == 50:
                status,_ = tracker.display()
                self.assertIn('1 página', status)
                self.assertIn('50 registros leídos', status)
                self.assertNotIn('0 %', status)
                self.assertEqual(tracker.tiles, 0)
            return self._page_at(start,min(count,412-start),412)
        with TemporaryDirectory() as tmp, patch.object(w,'bounds_for',return_value=(42.6,-4.88,42.602,-4.878)), \
                patch.object(w,'urlopen',side_effect=response),patch.object(w,'_enrich',side_effect=lambda a,r,*args:r):
            path = w.fetch(None,tmp,progress=tracker.reporter(SimpleNamespace(setProgress=update),.85))
            self.assertEqual(requests,[(0,50),(50,100),(150,200),(350,200)])
            self.assertEqual((tracker.pages,tracker.records,tracker.tiles),(4,412,1))
            self.assertEqual(updates[-1],85)
            self.assertEqual(len(json.loads(path.read_text())['features']),412)

    def test_large_page_rejection_falls_back_to_one_at_same_offset(self):
        from caumax_consulta import siose_wfs as w
        seen=[]
        def respond(request,**kw):
            query=parse_qs(urlsplit(request.full_url).query)
            start,count=(int(query[key][0]) for key in ('STARTINDEX','COUNT'))
            seen.append((start,count))
            if start==150 and count>1:
                raise HTTPError(request.full_url,413 if count>50 else 503,'Limit',{},BytesIO())
            return self._page_at(start,min(count,151-start),151)
        with TemporaryDirectory() as tmp, patch.object(w,'bounds_for',return_value=(42.6,-4.88,42.602,-4.878)), \
                patch.object(w,'urlopen',side_effect=respond),patch.object(w,'_enrich',side_effect=lambda a,r,*args:r), \
                patch.object(w.time,'monotonic',side_effect=iter(i*.1 for i in range(5000))),patch.object(w.time,'sleep'):
            data=json.loads(w.fetch(None,tmp).read_text())
        self.assertEqual(seen[2:],[(150,n) for n in (200,50,25,12,6,3,1)])
        self.assertEqual(len(data['features']),151)

    def test_server_page_cap_and_resumed_large_checkpoints(self):
        from caumax_consulta import siose_wfs as w, siose_controls as ui
        seen=[]
        def respond(request,**kw):
            query=parse_qs(urlsplit(request.full_url).query)
            start,count=(int(query[key][0]) for key in ('STARTINDEX','COUNT'))
            seen.append((start,count))
            return self._page_at(start,min(count,125,378-start),378)
        with TemporaryDirectory() as tmp, patch.object(w,'bounds_for',return_value=(42.6,-4.88,42.602,-4.878)), \
                patch.object(w,'urlopen',side_effect=respond),patch.object(w,'_enrich',side_effect=lambda a,r,*args:r):
            with patch.object(w,'MAX_WFS_REQUESTS',3), self.assertRaises(RuntimeError):
                w.fetch(None,tmp)
            self.assertEqual(seen,[(0,50),(50,100),(150,200)])
            seen.clear()
            tracker=ui._WfsProgress()
            path=w.fetch(None,tmp,progress=tracker.reporter(SimpleNamespace(setProgress=lambda v:None)))
            self.assertEqual(seen,[(275,50),(325,50),(375,50)])
            self.assertEqual((tracker.resumed,tracker.records),(3,378))
            self.assertEqual(set(json.loads(path.read_text())['features']),{f'polygon-{i}' for i in range(378)})

    def test_force_refresh_bypasses_both_cache_and_tiles(self):
        from caumax_consulta import siose_wfs
        with TemporaryDirectory() as tmp, patch.object(siose_wfs, 'bounds_for',
                return_value=(42.600, -4.880, 42.602, -4.878)), patch.object(
                siose_wfs, '_enrich', side_effect=lambda a, record, c, d: record), patch.object(
                siose_wfs, 'upgrade_cached', side_effect=lambda p, a, c: p), patch.object(
                siose_wfs, 'urlopen', side_effect=lambda *a, **k: BytesIO(sample([(312,100)]))) as request:
            original = siose_wfs.fetch(None, tmp)
            self.assertEqual(request.call_count, 1)
            saved = original.read_bytes()
            self.assertEqual(siose_wfs.fetch(None, tmp), original)
            self.assertEqual(request.call_count, 1)
            refreshed = siose_wfs.fetch(None, tmp, force_refresh=True)
            self.assertNotEqual(refreshed, original)
            self.assertEqual(request.call_count, 2)
            self.assertEqual(original.read_bytes(), saved)
            self.assertEqual(refreshed.read_bytes(), saved)

    def test_divisoria_excludes_unneeded_tiles_and_separates_cache_masks(self):
        from caumax_consulta import siose_wfs
        bounds=(0.,0.,.09,.11)
        # Diagonal pairs share the exact same bounding rectangle. The other
        # two tiles are unnecessary for each geometry.
        a=ogr.CreateGeometryFromWkt('MULTIPOLYGON (((0 0,.02 0,.02 .02,0 .02,0 0)),((.07 .09,.09 .09,.09 .11,.07 .11,.07 .09)))')
        b=ogr.CreateGeometryFromWkt('MULTIPOLYGON (((0 .09,.02 .09,.02 .11,0 .11,0 .09)),((.07 0,.09 0,.09 .02,.07 .02,.07 0)))')
        requested=[]
        def response(request,**kw):
            tile=tuple(map(float,parse_qs(urlsplit(request.full_url).query)['BBOX'][0].split(',')[:4]))
            requested.append(tile)
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',return_value=bounds), patch.object(
                siose_wfs,'_request_geometry',return_value=a) as geom, patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record),patch.object(
                siose_wfs,'upgrade_cached',side_effect=lambda p,a,c:p),patch.object(siose_wfs,'urlopen',side_effect=response):
            first=siose_wfs.fetch(object(),tmp)
            self.assertEqual(len(requested),2)
            self.assertTrue(all(siose_wfs._tile_intersects(a,t) for t in requested))
            self.assertIn('query_mask',json.loads(first.read_text()))
            prior=requested[:];requested.clear()
            geom.return_value=b
            second=siose_wfs.fetch(object(),tmp)
            self.assertNotEqual(first,second)
            self.assertEqual(len(requested),2)
            self.assertFalse(set(prior)&set(requested))
            self.assertTrue(all(siose_wfs._tile_intersects(b,t) for t in requested))
            geom.return_value=a;requested.clear()
            self.assertEqual(siose_wfs.fetch(object(),tmp),first)
            self.assertFalse(requested)

    def test_ows_exception_and_truncated_xml_are_retried_not_cached(self):
        from caumax_consulta import siose_wfs
        bodies=[b'<html>Backend fetch failed</html>',b'<ows:ExceptionReport xmlns:ows="http://www.opengis.net/ows/1.1"/>',b'<wfs:FeatureCollection',sample([(312,100)])]
        requested=[]
        def response(request,**kw):
            query=parse_qs(urlsplit(request.full_url).query)
            requested.append((int(query['STARTINDEX'][0]),int(query['COUNT'][0])))
            return BytesIO(bodies.pop(0))
        with TemporaryDirectory() as tmp,patch.object(siose_wfs,'bounds_for',return_value=(42.6,-4.88,42.602,-4.878)),patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record),patch.object(siose_wfs,'urlopen',side_effect=response),patch.object(
                siose_wfs.time,'monotonic',side_effect=iter(i*.25 for i in range(10000))),patch.object(siose_wfs.time,'sleep'):
            result=siose_wfs.fetch(None,tmp)
            self.assertEqual(list(json.loads(result.read_text())['features']),['one'])
            self.assertEqual(requested,[(0,50),(0,25),(0,12),(0,6)])

    def test_explicit_buffer_does_not_reuse_basin_only_cache(self):
        from caumax_consulta import siose_layers,siose_wfs
        from types import SimpleNamespace
        geom=ogr.CreateGeometryFromWkt('POLYGON ((0 0,10 0,10 10,0 10,0 0))')
        shape={'p':(bytes(geom.ExportToWkb()),100.)}
        inside=(shape,{}, {},100.)
        ring=(shape,{}, {},100.)
        incomplete=(inside,({}, {}, {},100.))
        complete=(inside,ring)
        self.assertTrue(siose_layers.covers_request(incomplete,0))
        self.assertFalse(siose_layers.covers_request(incomplete,500))
        self.assertTrue(siose_layers.covers_request(complete,500))
        with TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/'old.json';old.write_text(json.dumps({'format':FORMAT,'paging_revision':siose_wfs.PAGING_REVISION}))
            fresh=root/'new.json';fresh.touch()
            with patch.object(siose_layers,'expanded',return_value=None),patch.object(
                    siose_layers,'load_pair',side_effect=lambda p,*a:complete if p==fresh else incomplete),patch.object(
                    siose_wfs,'fetch',return_value=fresh) as fetch:
                path,pair=siose_layers.wfs_pair(None,500,root,lambda:False,lambda x:None,old)
                self.assertEqual(path,fresh)
                self.assertTrue(siose_layers.covers_request(pair,500))
                self.assertFalse(fetch.call_args.kwargs['force_refresh'])

    def test_coverage_union_and_retry_incomplete_live_cache(self):
        from caumax_consulta import siose_layers, siose_wfs
        def inv(polygons):
            shapes = {str(i): (bytes(ogr.CreateGeometryFromWkt(wkt).ExportToWkb()), 0)
                      for i,wkt in enumerate(polygons)}
            return shapes, {}, {}, 100.
        half = 'POLYGON ((0 0,5 0,5 10,0 10,0 0))'
        other = 'POLYGON ((5 0,10 0,10 10,5 10,5 0))'
        partial = (inv([half, half]), None)
        complete = (inv([half, other]), None)
        self.assertAlmostEqual(siose_layers.coverage_percent(partial[0]), 50.)
        self.assertAlmostEqual(siose_layers.coverage_percent(complete[0]), 100.)
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            live = root/'cache'; live.mkdir()
            old = live/'old.json'; old.write_text(json.dumps({'format':FORMAT,'paging_revision':siose_wfs.PAGING_REVISION}))
            fresh = live/'new.json'; fresh.touch()
            portable = root/'portable.json'; portable.touch()
            with patch.object(siose_layers,'expanded',return_value=None), patch.object(
                    siose_layers,'load_pair',side_effect=lambda path,*a: complete if path==fresh else partial), patch.object(
                    siose_wfs,'fetch',return_value=fresh) as fetch:
                path,pair = siose_layers.wfs_pair(None,0,live,lambda:False,lambda x:None,old)
                self.assertEqual(path,fresh)
                self.assertEqual(pair,complete)
                self.assertTrue(fetch.call_args.kwargs['force_refresh'])
                fetch.reset_mock()
                path,pair = siose_layers.wfs_pair(None,0,live,lambda:False,lambda x:None,portable)
                self.assertEqual(path,portable)
                self.assertEqual(pair,partial)
                fetch.assert_not_called()
                path,pair = siose_layers.wfs_pair(None,0,live,lambda:False,lambda x:None,portable,force_refresh=True)
                self.assertEqual(path,fresh)
                self.assertTrue(fetch.call_args.kwargs['force_refresh'])

    def test_real_service_page_local_number_matched_does_not_truncate(self):
        from caumax_consulta import siose_wfs
        seen=[]
        def response(request,**kwargs):
            query=parse_qs(urlsplit(request.full_url).query)
            start=int(query['STARTINDEX'][0]); count=int(query['COUNT'][0])
            seen.append((start,count))
            root=ET.fromstring(sample([(312,100)]))
            root[0][0].set(siose_wfs.GML+'id',f'polygon-{start}')
            root.set('numberMatched','1')
            if start<2:
                root.set('next',siose_wfs.URL+'?SERVICE=WFS&STARTINDEX='+str(start+1))
            else:
                root.attrib.pop('next',None)
            return BytesIO(ET.tostring(root))
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',
                return_value=(42.600,-4.880,42.602,-4.878)), patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record), patch.object(
                siose_wfs,'urlopen',side_effect=response):
            target=siose_wfs.fetch(None,tmp)
            record=json.loads(target.read_text())
            self.assertEqual(list(record['features']),['polygon-0','polygon-1','polygon-2'])
            self.assertEqual(record['paging_revision'],siose_wfs.PAGING_REVISION)
            self.assertEqual(seen,[(0,50),(1,50),(2,50)])

    def test_page_retry_reduces_count_on_backend_503(self):
        from caumax_consulta import siose_wfs
        counts=[]
        def response(request,**kwargs):
            count=int(parse_qs(urlsplit(request.full_url).query)['COUNT'][0])
            counts.append(count)
            if count==50:
                raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',
                return_value=(42.600,-4.880,42.602,-4.878)), patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record), patch.object(
                siose_wfs,'urlopen',side_effect=response), patch.object(
                siose_wfs.time,'sleep',side_effect=lambda t:None):
            self.assertTrue(siose_wfs.fetch(None,tmp).is_file())
            self.assertEqual(counts,[50,25])

    @staticmethod
    def _page_at(start, size, total):
        from caumax_consulta import siose_wfs
        from copy import deepcopy
        root=ET.fromstring(sample([(312,100)]))
        prototype=root[0]
        root.remove(prototype)
        for i in range(start,start+size):
            member=deepcopy(prototype)
            member[0].set(siose_wfs.GML+'id',f'polygon-{i}')
            root.append(member)
        root.set('numberReturned',str(size))
        root.set('numberMatched',str(total))
        if start+size<total:
            root.set('next',siose_wfs.URL+'?STARTINDEX='+str(start+size))
        return BytesIO(ET.tostring(root))

    def test_backend_503_at_offset_48_recovers_at_count_one(self):
        # Exact failure signature supplied by the user: 503 at STARTINDEX=48
        # even with COUNT=5. The successful page must not be skipped.
        from caumax_consulta import siose_wfs
        seen=[]
        def response(request,**kwargs):
            query=parse_qs(urlsplit(request.full_url).query)
            start=int(query['STARTINDEX'][0]); count=int(query['COUNT'][0])
            seen.append((start,count))
            if start==0:
                return self._page_at(0,48,49)
            self.assertEqual(start,48)
            if count>1:
                raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return self._page_at(48,1,49)
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',
                return_value=(39.859085269899395,-0.36797836478505846,39.867931554202386,-0.35628303868415917)), patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record), patch.object(
                siose_wfs,'urlopen',side_effect=response), patch.object(
                siose_wfs.time,'monotonic',side_effect=iter(i*.25 for i in range(10000))), patch.object(
                siose_wfs.time,'sleep'):
            target=siose_wfs.fetch(None,tmp)
            self.assertEqual(len(json.loads(target.read_text())['features']),49)
        self.assertEqual(seen,[(0,50),(48,50),(48,25),(48,12),(48,6),(48,3),(48,1)])

    def test_resume_from_last_confirmed_page_after_persistent_503(self):
        from caumax_consulta import siose_wfs
        seen=[]; failed=True
        def response(request,**kwargs):
            query=parse_qs(urlsplit(request.full_url).query)
            start=int(query['STARTINDEX'][0]);count=int(query['COUNT'][0])
            seen.append((start,count))
            if start==0: return self._page_at(0,2,3)
            if failed: raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return self._page_at(2,1,3)
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',
                return_value=(42.600,-4.880,42.602,-4.878)), patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record), patch.object(
                siose_wfs,'MAX_TILE_DEPTH',0), patch.object(siose_wfs,'urlopen',side_effect=response), patch.object(
                siose_wfs.time,'monotonic',side_effect=iter(i*.25 for i in range(10000))), patch.object(
                siose_wfs.time,'sleep'):
            with self.assertRaisesRegex(RuntimeError,'Reintentar P₀'):
                siose_wfs.fetch(None,tmp)
            self.assertFalse(list(Path(tmp).glob('SIOSE_AR_WFS_*.json')))
            self.assertTrue(list(Path(tmp).glob('.*_tiles/*_pages/0.json')))
            failed=False
            seen.clear()
            result=siose_wfs.fetch(None,tmp)
            self.assertEqual(seen,[(2,50)])
            self.assertEqual(len(json.loads(result.read_text())['features']),3)

    def test_subdivision_resumes_completed_children_without_failed_parent(self):
        from caumax_consulta import siose_wfs
        bounds=(42.600,-4.880,42.602,-4.878)
        seen=[]; failed=True
        def response(request,**kwargs):
            query=parse_qs(urlsplit(request.full_url).query)
            tile=tuple(map(float,query['BBOX'][0].split(',')[:4]))
            seen.append(tile)
            # Parent fails even at COUNT=1; first child succeeds, second
            # remains unavailable on the initial attempt.
            if tile==bounds or failed and tile[1]>bounds[1]:
                raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp, patch.object(siose_wfs,'bounds_for',return_value=bounds), patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record), patch.object(
                siose_wfs,'MAX_TILE_DEPTH',1), patch.object(siose_wfs,'urlopen',side_effect=response), patch.object(
                siose_wfs.time,'monotonic',side_effect=iter(i*.25 for i in range(10000))), patch.object(
                siose_wfs.time,'sleep'):
            with self.assertRaisesRegex(RuntimeError,'Reintentar P₀'):
                siose_wfs.fetch(None,tmp)
            first_child=(bounds[0],bounds[1],(bounds[0]+bounds[2])/2,(bounds[1]+bounds[3])/2)
            self.assertIn(first_child,seen)
            failed=False
            seen.clear()
            result=siose_wfs.fetch(None,tmp)
            self.assertNotIn(bounds,seen)
            self.assertNotIn(first_child,seen)
            self.assertEqual(len(seen),2)
            self.assertEqual(len(json.loads(result.read_text())['features']),1)

    def test_persistent_first_tile_does_not_starve_other_tiles(self):
        from caumax_consulta import siose_wfs
        bounds=(42.60,-4.97,42.62,-4.88)
        failed=True
        seen=[]
        def response(request,**kwargs):
            tile=tuple(map(float,parse_qs(urlsplit(request.full_url).query)['BBOX'][0].split(',')[:4]))
            seen.append(tile)
            if failed and tile[1]==bounds[1]:
                raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp,patch.object(siose_wfs,'bounds_for',return_value=bounds),patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record),patch.object(
                siose_wfs,'MAX_TILE_DEPTH',0),patch.object(siose_wfs,'MAX_PAGE_ATTEMPTS',1),patch.object(
                siose_wfs,'urlopen',side_effect=response):
            with self.assertRaisesRegex(RuntimeError,'1 teselas completas verificadas; 1 pendientes'):
                siose_wfs.fetch(None,tmp)
            self.assertEqual(len(seen),2)
            self.assertFalse(list(Path(tmp).glob('SIOSE_AR_WFS_*.json')))
            records=[json.loads(p.read_text()) for p in Path(tmp).glob('.*_tiles/*.json')]
            self.assertEqual(sum('features' in r for r in records),1)
            self.assertEqual(sum(r.get('deferred') is True for r in records),1)
            first=seen[0];seen.clear();failed=False
            result=siose_wfs.fetch(None,tmp)
            self.assertEqual(seen,[first])
            self.assertEqual(len(json.loads(result.read_text())['features']),1)

    def test_budget_exhaustion_prioritizes_unknown_tiles_at_next_retry(self):
        from caumax_consulta import siose_wfs
        bounds=(42.60,-4.97,42.62,-4.88)
        seen=[]
        failed=True
        def response(request,**kwargs):
            tile=tuple(map(float,parse_qs(urlsplit(request.full_url).query)['BBOX'][0].split(',')[:4]))
            seen.append(tile)
            if failed and tile[1]==bounds[1]:
                raise HTTPError(request.full_url,503,'Backend fetch failed',{},BytesIO())
            return BytesIO(sample([(312,100)]))
        with TemporaryDirectory() as tmp,patch.object(siose_wfs,'bounds_for',return_value=bounds),patch.object(
                siose_wfs,'_enrich',side_effect=lambda a,record,c,d:record),patch.object(
                siose_wfs,'MAX_TILE_DEPTH',0),patch.object(siose_wfs,'MAX_WFS_REQUESTS',1),patch.object(
                siose_wfs,'urlopen',side_effect=response),patch.object(
                siose_wfs.time,'monotonic',side_effect=iter(i*.1 for i in range(10000))),patch.object(siose_wfs.time,'sleep'):
            with self.assertRaisesRegex(RuntimeError,'Límite de tiempo o peticiones WFS agotado'):
                siose_wfs.fetch(None,tmp)
            self.assertEqual(len(seen),1)
            first=seen[0];seen.clear()
            with self.assertRaisesRegex(RuntimeError,'1 teselas completas verificadas'):
                siose_wfs.fetch(None,tmp)
            self.assertEqual(len(seen),1)
            self.assertNotEqual(seen[0],first)
            self.assertFalse(list(Path(tmp).glob('SIOSE_AR_WFS_*.json')))
            seen.clear();failed=False
            result=siose_wfs.fetch(None,tmp)
            self.assertEqual(seen,[first])
            self.assertEqual(len(json.loads(result.read_text())['features']),1)

    def test_reject_skipped_repeated_and_inconsistent_pages(self):
        from caumax_consulta.siose_wfs import _collect_pages,PaginationError
        def read(pages):
            return _collect_pages(lambda start:pages[start],lambda:False)
        with self.assertRaises(PaginationError):
            read({0:({'a':{}},1,2)})
        with self.assertRaises(PaginationError):
            read({0:({'a':{}},1,1),1:({'a':{}},1,None)})
        with self.assertRaises(PaginationError):
            read({0:({'a':{}},5,1),1:({},0,None)})
        self.assertEqual(read({0:({'a':{}},None,None),1:({},None,None)}),{'a':{}})
        self.assertEqual(read({0:({'a':{}},2,None),1:({'b':{}},2,None)}),{'a':{},'b':{}})

    def test_next_offset_and_crs_urn(self):
        from caumax_consulta import siose_wfs
        root=ET.fromstring(sample([(312,100)]))
        for el in root.iter():
            if 'srsName' in el.attrib:
                el.set('srsName','urn:ogc:def:crs:EPSG::4258')
        root.set('next',siose_wfs.URL+'?STARTINDEX=1')
        records,matched,offset=siose_wfs.parse_page(ET.tostring(root),lambda:False,include_next=True)
        self.assertEqual(set(records),{'one'})
        self.assertEqual((matched,offset),(1,1))
        root.set('next','https://invalid.example/other?STARTINDEX=1')
        with self.assertRaises(siose_wfs.PaginationError):
            siose_wfs.parse_page(ET.tostring(root),lambda:False,include_next=True)

    def test_old_live_wfs_cache_is_not_reused_even_with_complete_coverage(self):
        from caumax_consulta import siose_layers, siose_wfs
        geom=ogr.CreateGeometryFromWkt('POLYGON ((0 0,10 0,10 10,0 10,0 0))')
        complete=({'one':(bytes(geom.ExportToWkb()),100.)},{},{},100.)
        with TemporaryDirectory() as tmp:
            root=Path(tmp); old=root/'old.json'; old.write_text(json.dumps({'format':FORMAT}))
            new=root/'new.json'
            with patch.object(siose_layers,'expanded',return_value=None), patch.object(
                    siose_layers,'load_pair',return_value=(complete,None)) as load, patch.object(
                    siose_wfs,'fetch',return_value=new) as fetch:
                path,pair=siose_layers.wfs_pair(None,0,root,lambda:False,lambda x:None,old)
                self.assertEqual(path,new)
                self.assertEqual(load.call_count,1)
                self.assertEqual(load.call_args.args[0],new)
                fetch.assert_called_once()
                self.assertFalse(fetch.call_args.kwargs['force_refresh'])
                self.assertTrue(old.exists())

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
    def test_hydrological_identifiability_and_semantics(self):
        for c in CATALOG:
            keys=candidate_rules(tagged(c))
            profiles={(RULES[k].flat.values,RULES[k].steep.values) for k in keys}
            if profile_status(tagged(c))=='stable':
                self.assertEqual(len(profiles),1,c)
                self.assertTrue(choice_reason(tagged(c),keys[0]).startswith('Perfil P₀ coincidente'))
            elif profile_status(tagged(c))=='provisional':
                self.assertGreater(len(profiles),1,c)
                self.assertTrue(choice_reason(tagged(c),keys[0]).startswith('Provisional WFS'))
        for code in (220,353,999):
            self.assertIsNone(default_rule(tagged(code)))
            self.assertTrue(needs_justification(tagged(code)))
        self.assertEqual(profile_status(tagged(312)),'provisional')
        self.assertEqual(profile_status(tagged(210)),'provisional')
        self.assertEqual(default_rule(tagged(150)),'21210-R')
        self.assertNotIn('12100-granjas',candidate_rules(tagged(130)))
        self.assertNotIn('23100',candidate_rules(tagged(320)))

    def test_documentary_hydrological_review(self):
        from caumax_consulta.siose_wfs_validation import AUDIT, profile_ranges, rows
        self.assertEqual(set(AUDIT),set(CATALOG))
        self.assertEqual(len(rows()),46)
        for c in CATALOG:
            keys=candidate_rules(tagged(c))
            # Every table range is exactly the enumerated range for that slope and soil.
            for j,(lo,hi) in enumerate(profile_ranges(c)):
                values=[(RULES[k].flat.values+RULES[k].steep.values)[j] for k in keys]
                self.assertEqual((lo,hi),(min(values),max(values)),c)
            self.assertTrue(AUDIT[c][1] and AUDIT[c][2])
        self.assertEqual(profile_status(tagged(130)),'provisional')
        self.assertIn('11100',candidate_rules(tagged(113)))
        for code in (111,112,113):
            self.assertIn(tagged(code),CONTEXT_ONLY)
        self.assertIn('12110',candidate_rules(tagged(171)))
        self.assertNotIn('21100-viveros',candidate_rules(tagged(210)))
        self.assertIn('21100-viveros',candidate_rules(tagged(122)))
        self.assertIn('24110',candidate_rules(tagged(250)))
        self.assertIn('24120',candidate_rules(tagged(250)))
        self.assertIn('24230-R',candidate_rules(tagged(210)))
        self.assertIn('22223',candidate_rules(tagged(220)))
        self.assertIn('22100',candidate_rules(tagged(236)))
        self.assertIn('22300',candidate_rules(tagged(236)))
        # Retain the target SNCZI values, even where an external local
        # SIOSE–CLC methodology supplies a different P0 table.
        self.assertEqual(RULES['33110'].flat.values,(152,152,152,152))
        self.assertEqual(RULES['12400'].flat.values,(24,14,8,6))
        self.assertEqual(RULES['21100-cereales-R'].flat.values,(34,21,14,12))

        for c in (311,312,313):
            self.assertIn('32400-claras',candidate_rules(tagged(c)))
            self.assertEqual(profile_ranges(c)[2],(8,31))
        self.assertEqual(profile_ranges(233)[2],(19,19))
        self.assertEqual(profile_ranges(234)[6],(15,15))
        self.assertEqual(profile_ranges(320)[5],(14,33))
        self.assertEqual(profile_ranges(150)[2],(8,22))

    def test_overlap_duplicate_gap_and_conflicts(self):
        data,_=parse_page(sample([(312,100)]),lambda:False)
        data['duplicate']=dict(data['one'])
        ref=osr.SpatialReference();ref.ImportFromEPSG(25830)
        geom=ogr.CreateGeometryFromWkt('POLYGON ((345000 4717000,347000 4717000,347000 4719000,345000 4719000,345000 4717000))')
        a=SimpleNamespace(geometry_wkb=bytes(geom.ExportToWkb()),crs_wkt=ref.ExportToWkt(),area_m2=4000000,
                          cell_width=25,cell_height=25)
        record={'format':FORMAT,'bounds':bounds_for(a),'features':data}
        def read():
            return inventory(record,a,lambda:False)
        shapes,values,areas,area=read()
        self.assertEqual(len(shapes),1)
        self.assertEqual(set(shapes),set(values))
        self.assertEqual(area,4000000)
        original=sum(areas.values())
        self.assertTrue(0<original<area/2)
        data['duplicate']['observation_date']='2015-01-01'
        with self.assertRaisesRegex(ValueError,'Solape WFS'):
            read()
        data['duplicate']=dict(data['one'],parts=[[210,1.]])
        with self.assertRaisesRegex(ValueError,'Solape WFS'):
            read()
        inner=ogr.CreateGeometryFromWkt('POLYGON ((42.6005 -4.8795,42.6005 -4.8785,42.6015 -4.8785,42.6015 -4.8795,42.6005 -4.8795))')
        data['duplicate']['wkb']=bytes(inner.ExportToWkb()).hex()
        data['third']=dict(data['one'])
        shapes,values,areas,total=read()
        self.assertEqual(set(shapes),{'one'})
        self.assertAlmostEqual(sum(areas.values())/original,.75,places=5)
        self.assertEqual(total,area)
        record['features']=dict(reversed(list(data.items())))
        self.assertEqual(read()[2],areas)

    def test_wfs_required_approval_provenance(self):
        from caumax_consulta.siose_ar_dialog import read_approved_rules
        with TemporaryDirectory() as tmp:
            log=Path(tmp)/'po.siose.json'
            for code,rule in [(220,'21220'),(353,'32400')]:
                rec={'rules':[{'coverage':tagged(code),'attributes':[],'rule':rule,'justification':''}]}
                log.write_text(json.dumps(rec))
                with self.assertRaises(ValueError):
                    read_approved_rules(log)
                rec['rules'][0]['justification']='Provisional WFS · hipótesis no revisada'
                log.write_text(json.dumps(rec))
                with self.assertRaises(ValueError):
                    read_approved_rules(log)
                rec['rules'][0]['justification']='Revisión del uso por el operador, con documentación de campo'
                log.write_text(json.dumps(rec))
                self.assertEqual(read_approved_rules(log)[1],{(tagged(code),()):rule})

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


