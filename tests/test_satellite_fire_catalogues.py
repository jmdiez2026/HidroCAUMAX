import unittest
from unittest.mock import patch
from xml.etree import ElementTree
from caumax_consulta import satellite_fire_catalogues as c
from caumax_consulta.satellite_firms_dialog import FireCataloguesTask

DATES=['2022-06-01','2022-07-01']
BOUNDS=[-6.7,41.5,-5.7,42.1]

def fake(url,**kw):
    if url.startswith(c.CDSE) and 'clms_ba_global' in url:
        return dict(type='FeatureCollection',features=[dict(id='burnmonth',collection='clms_ba_global_300m_monthly_v4_cog',properties={'datetime':'2022-06-01T00:00:00Z'})],links=[])
    if url.startswith(c.CDSE):
        return dict(type='FeatureCollection',features=[dict(id='scene1',collection='sentinel-1-grd',properties={'datetime':'2022-06-12T12:00:00Z'}),
                dict(id='wrong',collection='sentinel-1-grd',properties={'datetime':'2021-06-12T12:00:00Z'})],links=[dict(rel='next')])
    if url.startswith(c.CMR):
        return dict(feed=dict(entry=[dict(title='granule',time_start='2022-06-07T12:00:00Z')]))
    if url.startswith(c.CLMS):
        return dict(title='CLMS monthly',UID='identifier')
    if url.startswith(c.EFFIS_WMS):
        return ElementTree.fromstring('<WMS_Capabilities><Layer><Name>ba</Name><Title>Burnt areas</Title></Layer></WMS_Capabilities>')
    if url.startswith(c.OPEN_DATA):
        return dict(result=dict(items=[dict(_about='https://datos.gob.es/catalogo/incendios-egif',title=[{'_value':'EGIF'}])]))
    raise AssertionError(url)

class CataloguesTests(unittest.TestCase):
    def test_all_sources_and_scopes(self):
        with patch.object(c,'_get',side_effect=fake):
            r=c.query_catalogues(DATES,BOUNDS)
        self.assertEqual(len(r),6)
        self.assertTrue(all(x['status']=='queried' for x in r))
        self.assertEqual(r[0]['scope'],'bbox_dates')
        self.assertEqual(len(r[0]['rows']),1)
        self.assertTrue(r[0]['limited'])
        self.assertEqual(len(r[1]['rows']),2)
        self.assertEqual(r[2]['rows'][0]['resolution_m'],300)
        self.assertEqual(r[3]['scope'],'catalogue')
        self.assertTrue(r[4]['rows'][0]['catalogue_url'].startswith('https://datos.gob.es/es/catalogo/'))

    def test_failure_is_explicit_and_partial(self):
        def one_failure(url,**kw):
            if url.startswith(c.CMR) or 'cmr.earthdata.nasa.gov/stac/' in url:
                raise OSError('network')
            return fake(url,**kw)
        with patch.object(c,'_get',side_effect=one_failure):
            r=c.query_catalogues(DATES,BOUNDS)
        self.assertEqual(r[1]['status'],'unavailable')
        self.assertEqual(r[0]['status'],'queried')
        self.assertEqual(r[1]['rows'],[])

    def test_cancellation_and_invalid_bounds(self):
        with patch.object(c,'_get') as net:
            with self.assertRaises(InterruptedError): c.query_catalogues(DATES,BOUNDS,cancel=lambda:True)
            with self.assertRaises(ValueError): c.query_catalogues(DATES,[0,0,0,0])
            net.assert_not_called()

    def test_task_uses_callback_and_reports_results(self):
        called=[]
        task=FireCataloguesTask(DATES,BOUNDS,lambda t,ok:called.append((t,ok)))
        with patch.object(c,'_get',side_effect=fake):
            self.assertTrue(task.run())
        task.finished(True)
        self.assertEqual(called,[(task,True)])
        self.assertIsNone(task.callback)

if __name__=='__main__': unittest.main()
