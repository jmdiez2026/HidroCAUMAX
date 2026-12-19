import unittest
from caumax_consulta.po_soil import applied_basin_mean
from caumax_consulta.siose_coverage import approved,issue,signature

class SioseCoverageTests(unittest.TestCase):
    def setUp(self):
        self.choice=dict(checked=['igme'],active='igme')
        self.info=dict(log='siose.json',clip='po.tif',resolution=[25,25],soil_method='igme')
        self.stats=dict(mean_mm=34.,valid_fraction=.85,basin_area_m2=4000.,status='partial')

    def test_only_explicit_approval_transfers_partial(self):
        self.assertIsNone(applied_basin_mean(self.choice,self.info,self.stats,source='siose'))
        self.assertEqual(applied_basin_mean(self.choice,{},self.stats,source='internal'),34.)
        self.assertIn('85,00 %',issue(self.choice,self.info,self.stats))
        token=signature(self.choice,self.info,self.stats)
        self.info['partial_approval']=token
        self.assertTrue(approved(self.choice,self.info,self.stats))
        self.assertEqual(applied_basin_mean(self.choice,self.info,self.stats,source='siose'),34.)
        for key,value in [('mean_mm',34.1),('valid_fraction',.86),('edited_clip_sha256','a'*64)]:
            self.assertIsNone(applied_basin_mean(self.choice,self.info,dict(self.stats,**{key:value}),source='siose'))
        self.assertEqual(applied_basin_mean(self.choice,self.info,dict(self.stats,valid_fraction=.99),source='siose'),34.)

    def test_aggregate_checks_both_rasters_and_invalidates_approval(self):
        choice=dict(checked=['hysogs','igme'],active='igme',aggregate='mean')
        stats=dict(self.stats,valid_fraction=1.,status='ok')
        self.info['soil_comparison']={'hysogs':dict(mean_mm=22.,valid_fraction=.7)}
        self.assertIsNone(applied_basin_mean(choice,self.info,stats,source='siose'))
        self.info['partial_approval']=signature(choice,self.info,stats)
        self.assertEqual(applied_basin_mean(choice,self.info,stats,source='siose'),28.)
        self.assertIsNone(applied_basin_mean(dict(choice,aggregate='min'),self.info,stats,source='siose'))
        self.info['soil_comparison']['hysogs']['valid_fraction']=None
        self.assertIsNone(signature(choice,self.info,stats))
        self.assertIsNone(applied_basin_mean(choice,self.info,stats,source='siose'))
