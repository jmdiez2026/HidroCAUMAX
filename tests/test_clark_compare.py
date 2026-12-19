import unittest
from datetime import datetime
import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QHeaderView
from caumax_consulta.clark_compare import ComparisonPanel,SavedHydrograph,_axis_ticks,_axis_fmt


class ClarkCompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QgsApplication.instance() or QgsApplication([],False)

    def test_adaptive_integer_y_axis_ticks(self):
        ticks=_axis_ticks(120.05)
        self.assertGreater(len(ticks),5)
        self.assertTrue(all(abs(v-round(v))<1e-9 for v in ticks))
        self.assertTrue(all(len(_axis_fmt(v).partition(',')[2])<=1 for v in ticks))
        self.assertGreaterEqual(ticks[-1],120.05)

    def test_compact_table_and_two_decimal_discharge(self):
        panel=ComparisonPanel()
        panel.slots=[
            SavedHydrograph('Clark','clark.csv',datetime(2026,12,19),60.,np.array([0.,.019,.355,1.234])),
            SavedHydrograph('ModClark','modclark.csv',datetime(2026,12,19),60.,np.array([0.,.032,.107,2.345]))
        ]
        panel.refresh()
        self.assertEqual(panel.table.item(1,1).text(),'0,02')
        self.assertEqual(panel.table.item(2,1).text(),'0,36')
        self.assertEqual(panel.table.item(2,2).text(),'0,11')
        self.assertEqual(panel.table.horizontalHeader().sectionResizeMode(0),QHeaderView.Interactive)
        self.assertFalse(panel.table.horizontalHeader().stretchLastSection())
        self.assertLess(panel.table.columnWidth(0),150)
        panel.plot.resize(640,300)
        panel.plot.show()
        self.app.processEvents()
        self.assertFalse(panel.plot.grab().isNull())
        panel.close()


if __name__=='__main__':
    unittest.main()
