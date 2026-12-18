"""Offscreen checks for manual Pd/T, circle-only Po and the two soil panels."""
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import QgsApplication, QgsPointXY
from qgis.gui import QgsMapCanvas

from caumax_consulta.basin_hydrology import basin_fingerprint, po_source_statistics
from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_dialog import ManualRationalPanel
from caumax_consulta.rational_manual_hydrology import ManualHydrologyWidget
from caumax_consulta.rational_manual_series import ManualContext
from caumax_consulta.rational_manual_session import manual_document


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
        self.assertEqual(w.rainfall_table.item(4, 4).text(), '75,00')
        self.assertEqual(w.plots.state.query['cedex'], ())
        self.assertEqual(w.plots.state.query['external'], ((25, 50), (50, 75), (100, 100)))
        self.assertEqual(w.plots.export_dataset()[1], ((25, 50), (50, 75), (100, 100)))
        self.assertFalse(w.plots.grab().isNull())
        self.assertIn('—', w.forward_label.text())
        self.assertIn('Sin datos del CEDEX', w.reference_notice.text())
        self.assertFalse(w.period_spin.isEnabled())
        w.period_spin.setValue(12)
        self.assertIn('—', w.forward_label.text())
        w.precipitation_spin.setValue(62.5)
        self.assertIn('—', w.inverse_label.text())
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

    def test_external_pd_keeps_cedex_mean_and_extremes_visible(self):
        record = dict(statistics=dict(min_mm=22, max_mm=44, stddev_mm=6), valid_fraction=.9,
                      status='partial', source_path='p.tif')
        context = ManualContext(rainfall={25: 40, 100: 41}, rainfall_records={25: record, 100: record})
        result = calculate_manual(dict(pd=77, ccc=0), period=100)
        self.panel.update_result(result, context)
        table = self.widget.rainfall_table
        self.assertEqual(table.columnCount(), 5)
        self.assertEqual(table.horizontalHeaderItem(1).text(), 'Pd-CEDEX (mm)')
        self.assertEqual(table.horizontalHeaderItem(4).text(), 'Pd-Externo (mm)')
        self.assertEqual(table.item(3, 4).text(), '')
        self.assertIn('90,00 %', table.item(3, 1).toolTip())
        self.assertEqual(table.item(3, 1).background().color().name(), '#ffffff')
        self.assertEqual(table.item(3, 2).text(), '22,00')
        self.assertEqual(table.item(4, 1).text(), '41,00')
        self.assertEqual(table.item(4, 2).text(), '22,00')
        self.assertEqual(table.item(4, 3).text(), '44,00')
        self.assertEqual(table.item(4, 4).text(), '77,00')
        self.assertEqual(table.item(4, 4).background().color().name(), '#dceeff')
        self.assertFalse(table.item(4, 1).flags() & Qt.ItemIsEditable)
        self.assertEqual(context.rainfall[100], 41)
        self.assertEqual(self.widget.plots.state.query['cedex'], ((25, 40), (100, 41)))
        self.assertEqual(self.widget.plots.state.query['external'], ((100, 77),))
        self.assertEqual(self.widget.plots.state.known, ((25, 40), (100, 41)))
        self.assertTrue(self.widget.period_spin.isEnabled())
        self.assertTrue(self.widget.reference_notice.isVisible())
        self.assertIn('41,00', self.widget.forward_label.text())
        self.widget.precipitation_spin.setValue(40.5)
        self.assertIn('50,00', self.widget.inverse_label.text())
        self.assertEqual(result.values['pd'], 77.)
        self.assertEqual(self.widget.plots.export_dataset()[1][-1], (100, 77, 41, 77))
        result = calculate_manual(dict(pd='?', ccc=0), period=100)
        self.panel.update_result(result, context)
        self.assertEqual(table.item(4, 1).text(), '41,00')
        self.assertEqual(table.item(4, 4).text(), '')

    def test_main_form_collects_each_period_before_the_analysis_opens(self):
        owner = QDialog()
        self.addCleanup(sip.delete, owner)
        panel = ManualRationalPanel(owner, None)
        self.addCleanup(panel.dispose)
        for t, rain in [('100', '90,125'), ('25', '60'), ('5', '0')]:
            panel.period_combo.setCurrentText(t)
            panel.fields['pd'].setText(rain)
        self.assertIsNone(panel._storm)
        data = manual_document(panel)
        self.assertEqual(dict((t, v) for _, t, v in data['series_edits']), {100: 90.125, 25: 60, 5: 0})
        panel.restore_application(data)
        panel.period_combo.setCurrentText('50')
        self.assertAlmostEqual(panel.result.values['pd'], (90.125 + 60.) / 2)
        panel.period_combo.setCurrentText('100')
        self.assertEqual(panel.result.values['pd'], 90.125)
        panel.open_storm()
        storm = panel._storm
        storm.analysis_tabs.setCurrentIndex(storm.RAIN)
        w = storm.hydrology.basin_hydrology_widget
        self.assertEqual([w.rainfall_table.item(i, 4).text() for i in range(6)],
                         ['', '0,00', '', '60,00', '90,12', ''])
        self.assertEqual(w.plots.state.query['external'], ((5, 0), (25, 60), (100, 90.125)))
        panel.period_combo.setCurrentText('50')
        w.rainfall_table.edits_requested.emit({100: 80.})
        self.assertEqual(panel.result.values['pd'], 70.)
        panel.period_combo.setCurrentText('100')
        self.assertEqual(panel.result.values['pd'], 80.)
        panel.fields['pd'].clear()
        self.assertNotIn(('pd', 100), panel.series.edits)

    def test_new_study_point_clears_external_rain_only_when_the_location_changes(self):
        owner = QDialog()
        self.addCleanup(sip.delete, owner)
        panel = ManualRationalPanel(owner, None)
        self.addCleanup(panel.dispose)
        with patch.object(panel, '_draw_marker'), patch.object(panel, '_sample_point'):
            point = QgsPointXY(350250, 4679750)
            panel.select_point(point)
            panel.fields['pd'].setText('115')
            panel.select_point(point)
            self.assertEqual(panel.result.values['pd'], 115.)
            panel.select_point(QgsPointXY(350251, 4679750))
            self.assertFalse(panel.series.edits)
            self.assertIsNone(panel.result.values['pd'])

    def test_paste_including_active_period_recalculates_and_round_trips(self):
        owner = QDialog()
        self.addCleanup(sip.delete, owner)
        panel = ManualRationalPanel(owner, None)
        self.addCleanup(panel.dispose)
        for key, text in dict(area='3', tc='0,5', pd='75', torrentiality='10',
                              p0='8,27', beta='1', ft='1').items():
            panel.fields[key].setText(text)
        before = panel.result.flow
        panel.open_storm()
        storm = panel._storm
        storm.analysis_tabs.setCurrentIndex(storm.DISCHARGE)
        storm.analysis_tabs.setCurrentIndex(storm.RAIN)
        table = storm.hydrology.basin_hydrology_widget.rainfall_table
        table.setCurrentCell(3, 4)
        clipboard = self.app.clipboard()
        self.addCleanup(clipboard.setText, clipboard.text())
        clipboard.setText('61,2\n86,81\n110.25')
        QTest.keyClick(table, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(panel.result.values['pd'], 86.81)
        self.assertGreater(panel.result.flow, before)
        self.assertEqual(storm.discharge.frequency.model.accepted_flow, panel.result.flow)
        self.assertEqual([table.item(i, 4).text() for i in (3, 4, 5)], ['61,20', '86,81', '110,25'])
        data = manual_document(panel)
        panel.restore_application(data)
        panel.open_storm()
        panel._storm.analysis_tabs.setCurrentIndex(storm.RAIN)
        table = panel._storm.hydrology.basin_hydrology_widget.rainfall_table
        self.assertEqual([table.item(i, 4).text() for i in (3, 4, 5)],
                         ['61,20', '86,81', '110,25'])
        panel.period_combo.setCurrentText('25')
        self.assertEqual(panel.result.values['pd'], 61.2)
        panel.period_combo.setCurrentText('5')
        self.assertIsNone(panel.result.values['pd'])
        panel.period_combo.setCurrentText('100')
        self.assertEqual(panel.result.values['pd'], 86.81)
        table.setCurrentCell(4, 4)
        QTest.keyClick(table, Qt.Key_Delete)
        self.assertIsNone(panel.result.values['pd'])
        self.assertNotIn(('pd', 100), panel._storm.series.edits)
        self.assertEqual(table.item(4, 4).text(), '')
        self.assertEqual(table.item(5, 4).text(), '110,25')
        panel.fields['pd'].setText('87,4')
        panel.period_combo.setCurrentText('25')
        self.assertEqual(panel.result.values['pd'], 61.2)
        panel.period_combo.setCurrentText('100')
        self.assertEqual(panel.result.values['pd'], 87.4)

    def test_intermediate_period_allows_edits_and_reverts_to_interpolation(self):
        owner = QDialog()
        self.addCleanup(sip.delete, owner)
        panel = ManualRationalPanel(owner, None, initial_period=3.5)
        self.addCleanup(panel.dispose)
        panel.open_storm()
        storm = panel._storm
        storm.analysis_tabs.setCurrentIndex(storm.RAIN)
        table = storm.hydrology.basin_hydrology_widget.rainfall_table
        self.assertEqual(table.item(1, 0).text(), '3,5')
        self.assertEqual(table.item(1, 4).text(), '')
        table.edits_requested.emit({3.5: 55.125})
        self.assertEqual(panel.result.values['pd'], 55.125)
        self.assertEqual(table.item(1, 4).text(), '55,12')
        self.assertEqual(manual_document(panel)['series_edits'], [])
        panel.sampled['pd'] = 48.67
        table.edits_requested.emit({3.5: None})
        self.assertEqual(panel.result.values['pd'], 48.67)
        self.assertEqual(table.item(1, 1).text(), '48,67')
        self.assertEqual(table.item(1, 1).background().color().name(), '#ffffff')
        table.edits_requested.emit({3.5: 55.125})
        panel.period_combo.setCurrentText('100')
        self.assertIsNone(panel.result.values['pd'])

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
            self.assertNotIn('Mediana', w.p0_statistics_label.text())
            for field in ('Máx.', 'Mín.', 'Desv.'):
                self.assertIn(field, w.p0_statistics_label.text())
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

