"""Hydrologic group aggregation and compact exclusive method UI."""
import unittest
from types import SimpleNamespace
from caumax_consulta.hydrologic_groups import igme_balance, igme_group, summarize_hysogs, summarize_igme, interpretation

class GroupsTest(unittest.TestCase):
    def test_siose2cn_mapping(self):
        for lithology in 'CQDVMIE':
            for suffix, group in [('MA','A'),('A','A'),('M','B'),('B','C'),('MB','D')]:
                self.assertEqual(igme_group(lithology+'-'+suffix),group)
        self.assertEqual(igme_group('AGUA*','AGUA'),'Agua')
        self.assertEqual(igme_group('X-A','ALTA'),'Sin datos')
    def test_water_and_uncovered(self):
        result=SimpleNamespace(rows=[SimpleNamespace(code=c,family='',area_km2=a,percent=100*a)
                                     for c,a in [('D-A',.5),('Q-M',.2),('AGUA*',.1),('',.2)]])
        rows=summarize_igme(result)
        self.assertAlmostEqual(sum(r[2] for r in igme_balance(result)),100)
        self.assertEqual(dict((r[0],r[2]) for r in rows),{'A':50,'B':20,'C':0,'D':0})
        self.assertIn('SIOSE2CN',interpretation('igme',rows))
    def test_dual_groups(self):
        rows,dual=summarize_hysogs([('A',1,20),('B/D',3,60),('D',.5,10),('Sin datos',.5,10)])
        self.assertEqual(dict((r[0],r[2]) for r in rows)['D'],70)
        self.assertIn('B/D 60,0 %',interpretation('hysogs',rows,dual))
        self.assertIn('Sin datos: 10,0 %',interpretation('hysogs',rows,dual))

if __name__=='__main__': unittest.main()
