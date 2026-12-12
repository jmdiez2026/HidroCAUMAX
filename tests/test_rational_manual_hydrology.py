"""Offscreen checks for manual Pd/T, circle-only Po and the two soil panels."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.core import QgsApplication
from qgis.gui import QgsMapCanvas

from caumax_consulta.basin_hydrology import basin_fingerprint, po_source_statistics
from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_hydrology import ManualHydrologyWidget
from caumax_consulta.rational_manual_series import ManualContext


class ManualHydrologyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.canvas = QgsMapCanvas()
        self.panel = ManualHydrologyWidget(iface=SimpleNamespace(mapCanvas=lambda: self.canvas))
        self.widget = self.panel.basin_hydrology_widget
        self.panel.resize(840, 1000)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.dispose()
        sip.delete(self.panel)
        sip.delete(self.canvas)
        self.app.processEvents()

    def test_manual_series_custom_period_queries_and_live_export_without_point(self):
        result = calculate_manual(dict(area=3, pd=75, p0=8.27, beta=1, ft=1, ccc=0), period=50)
        context = ManualContext(rainfall={25: 50, 100: 100}, manual_periods=frozenset({25, 100}))
        self.panel.update_result(result, context)
        self.app.processEvents()
        w = self.widget
        self.assertTrue(w.rainfall_group.isVisible())
        self.assertFalse(w.p0_group.isVisible())
        self.assertEqual(w.rainfall_table.rowCount(), 7)
        self.assertEqual(w.rainfall_table.item(4, 5).text(), 'Manual')
        self.assertEqual(w.plots.export_dataset()[1], ((25, 50), (50, 75), (100, 100)))
        self.assertFalse(w.plots.grab().isNull())
        self.assertIn('75,00', w.forward_label.text())
        w.period_spin.setValue(12)
        self.assertIn('—', w.forward_label.text())
        w.precipitation_spin.setValue(62.5)
        self.assertIn('35,36', w.inverse_label.text())
        self.panel.show_threshold(True)
        self.app.processEvents()
        self.assertEqual(self.panel.summary.y(), 0)
        self.assertLess(self.panel.threshold_table.y() - self.panel.summary.height(), 20)
        self.assertIn('8,27', self.panel.summary.text())
        self.assertEqual(self.panel.threshold_table.item(4, 4).text(), '8,27')
        self.assertIn('Selecciona un punto', self.panel.summary.text())
        self.assertFalse(w.rainfall_group.isVisible())
        self.panel.show_threshold(False)
        self.assertEqual(w.period_spin.value(), 12)
        self.panel.update_result(None, ManualContext())
        self.assertIsNone(w.plots.export_dataset())

    def test_user_pd_hides_spatial_statistics_for_that_period_only(self):
        record = dict(statistics=dict(min_mm=22, max_mm=44, stddev_mm=6), valid_fraction=.9,
                      status='partial', source_path='p.tif')
        context = ManualContext(rainfall={25: 40, 100: 41}, rainfall_records={25: record, 100: record})
        result = calculate_manual(dict(pd=77, ccc=0), period=100)
        self.panel.update_result(result, context)
        table = self.widget.rainfall_table
        self.assertEqual(table.item(3, 5).text(), 'Parcial')
        self.assertEqual(table.item(3, 2).text(), '22,00')
        self.assertEqual(table.item(4, 1).text(), '77,00')
        self.assertEqual(table.item(4, 2).text(), '—')
        self.assertEqual(table.item(4, 5).text(), 'Manual')
        self.assertEqual(context.rainfall[100], 41)
        result = calculate_manual(dict(pd='?', ccc=0), period=100)
        self.panel.update_result(result, context)
        self.assertEqual(table.item(4, 1).text(), '—')

    def test_circle_soil_panels_never_set_area_or_po_and_reject_stale_response(self):
        result = calculate_manual(dict(area=3, p0=8.27, beta=1, ft=1), period=100)
        context = ManualContext(335452., 4661651.)
        self.panel.show_threshold(True)
        with patch.object(self.panel._po, 'calculate') as calculate:
            self.panel.update_result(result, context)
            self.panel.update_result(result, context)
            self.assertEqual(calculate.call_count, 1)
            w = self.widget
            self.assertTrue(w.p0_group.isVisible())
            self.assertTrue(w.clc2000_widget.isVisible())
            self.assertTrue(w.igme_hydrogeology_widget.isVisible())
            zone = self.panel.analysis
            self.assertAlmostEqual(zone.area_m2, 785398, delta=15)
            stats = po_source_statistics(zone)
            key = basin_fingerprint(zone)
            self.panel._po_ready(key, 'po_sources', stats)
            self.assertIn('100 m', w.p0_label.text())
            self.assertIn('500 m', w.po_miteco_label.text())
            self.assertIn('Mediana', w.p0_statistics_label.text())
            self.assertNotIn('cuenca', w.p0_label.text())
            self.assertEqual(result.values['area'], 3)
            self.assertEqual(result.values['p0'], 8.27)
            self.panel.update_result(result, ManualContext(351844., 4678666.))
            self.panel._po_ready(key, 'po_sources', stats)
            self.assertIn('Calculando', w.p0_statistics_label.text())
            self.panel.update_result(result, ManualContext())
            self.assertFalse(w.p0_group.isVisible())
            self.assertIsNone(self.panel.analysis)
            self.assertIsNone(self.panel._soil_basin_controller._fingerprint)


if __name__ == '__main__':
    unittest.main()
