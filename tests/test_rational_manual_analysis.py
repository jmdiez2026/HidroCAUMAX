"""Integration of IC-5.2 manual tabs, missing data and editable frequency series."""
import os
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.core import QgsApplication, QgsPointXY

from caumax_consulta.rational_manual import calculate_manual
from caumax_consulta.rational_manual_series import (
    ManualContext, ManualSeries, SeriesEditor, _SeriesTask, _sample_series,
)
from caumax_consulta.rational_manual_storm import ManualStormDialog


def result(period=100, **edits):
    inputs = dict(area=3, tc=.5, pd=86.81, torrentiality=10, p0=8.27, beta=1, ft=1)
    return calculate_manual({**inputs, **edits}, {'ccc': 0.}, period)


class ManualAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = ManualStormDialog()
        self.window.update_result(result())
        self.window.resize(1000, 800)
        self.window.show()
        self.tabs = self.window.analysis_tabs
        self.app.processEvents()

    def tearDown(self):
        self.window.dispose()
        sip.delete(self.window)
        self.app.processEvents()

    def show_page(self, index):
        self.tabs.setCurrentIndex(index)
        self.app.processEvents()

    def test_all_five_tabs_without_point_and_live_form(self):
        w = self.window
        self.assertEqual([self.tabs.tabText(i) for i in range(self.tabs.count())], [
            'Lluvias Máximas (Pd-T)', 'Agroclimático', 'Caudales Máximos (Qp-T)',
            'Umbral Po', 'Aguacero Bloques'])
        self.assertEqual((w.RAIN, w.AGRO), (0, 1))
        self.assertEqual(self.tabs.currentIndex(), w.STORM)
        self.assertIn('30,10', w.header.text())
        self.show_page(w.DISCHARGE)
        self.assertEqual(w.discharge.frequency.model.known, ((100, result().flow),))
        self.show_page(w.THRESHOLD)
        self.assertTrue(w.hydrology.threshold_table.isVisible())
        self.assertIn('8,27', w.hydrology.summary.text())
        self.show_page(w.RAIN)
        self.assertTrue(w.hydrology.basin_hydrology_widget.rainfall_group.isVisible())
        self.assertFalse(w.hydrology.threshold_table.isVisible())
        self.assertEqual(w.hydrology._curve.known, ((100, 86.81),))
        self.show_page(w.AGRO)
        self.assertFalse(w.agro.widget.isEnabled())
        self.show_page(w.THRESHOLD)
        w.update_result(result(p0=14, period=37.5))
        self.assertIn('14,00', w.hydrology.summary.text())
        self.assertEqual(w.discharge.frequency.model.accepted_period, 37.5)
        self.assertEqual(w.hydrology._curve.known, ((37.5, 86.81),))
        self.show_page(w.STORM)
        w.storm_blocks_widget.recalculate()
        self.assertEqual(w.storm_blocks_widget.runoff_snapshot().threshold_mm, 14)
        w.update_result(result(pd='-'))
        self.assertIsNone(w.discharge.frequency)
        self.assertFalse(w.hydrology._curve.known)
        self.assertIsNone(w.storm_blocks_widget.result)

    def test_all_tabs_are_visible_in_a_narrow_qgis_window(self):
        for width in (552, 380, 1000):
            self.window.resize(width, 810)
            self.app.processEvents()
            bar = self.tabs.tabBar()
            self.assertIn((self.tabs.tabText(0), self.tabs.tabText(1)), (
                ('Lluvias Máximas (Pd-T)', 'Agroclimático'),
                ('Lluvias', 'Agroclimático'), ('Pd-T', 'Agroclima')))
            for i, label in enumerate(self.window.TAB_TITLES):
                self.assertEqual(self.tabs.tabToolTip(i), label)
                self.assertGreaterEqual(bar.tabRect(i).left(), 0)
                self.assertLess(bar.tabRect(i).right(), self.tabs.width())
            self.assertEqual(self.tabs.currentIndex(), self.window.STORM)

    def test_series_editor_validates_all_edits_and_never_replaces_selected_event(self):
        w = self.window
        self.show_page(w.DISCHARGE)
        dialog = SeriesEditor(w, w.series, w.result)
        self.assertNotIn(('pd', 100), dialog.inputs)
        dialog.inputs['pd', 25].setText('64,85')
        dialog.inputs['ccc', 25].setText('-100')
        dialog.accept()
        self.assertEqual(w.series.edits, {})
        dialog.inputs['ccc', 25].setText('-5')
        dialog.accept()
        self.assertEqual(len(w.discharge.frequency.model.known), 2)
        self.assertEqual(w.discharge.frequency.model.flow_at(100), result().flow)
        self.assertEqual(w.discharge.frequency.model.flow_at(25), result(25, pd=64.85, ccc=-5).flow)
        self.show_page(w.RAIN)
        self.assertEqual(w.hydrology._curve.known, ((25, 64.85), (100, 86.81)))
        w.update_result(result(25, pd=77.3))
        self.assertEqual(w.hydrology._curve.flow_at(25), 77.3)
        self.assertEqual(w.discharge.frequency.model.flow_at(25), w.result.flow)
        w.update_result(result())
        self.assertEqual(w.hydrology._curve.flow_at(25), 64.85)
        dialog = SeriesEditor(w, w.series, w.result)
        dialog.inputs['pd', 25].clear()
        dialog.accept()
        self.assertEqual(w.hydrology._curve.known, ((100, 86.81),))

    def test_new_location_and_cancelled_tasks_do_not_repopulate_old_data(self):
        series = ManualSeries(self.window)
        series.set_location(QgsPointXY(350000, 4600000), 'RCP4.5', '2041-2070', '')
        series.edits = {('pd', 25): 43, ('ccc', 25): 15}
        series.set_location(QgsPointXY(350000, 4600000), None, None, '')
        self.assertEqual(series.edits, {('pd', 25): 43})
        old = _SeriesTask(series, None, {}, ManualContext(rainfall={100: 101}))
        series.task = old
        series.set_location(QgsPointXY(310000, 4620000), None, None, '')
        self.assertTrue(old.isCanceled())
        old.finished(True)
        self.assertFalse(series.edits)
        self.assertEqual(series.base.x, 310000)
        self.assertFalse(series.base.rainfall)
        self.assertEqual(series.context(result(ccc=12)).climate[5], 12)
        self.assertNotIn(100, series.context(result(pd='-')).rainfall)

    def test_missing_rain_does_not_invent_zero_or_prevent_other_quantiles(self):
        paths = {str(t): str(t) for t in (2, 5, 10, 25, 100, 500)}
        def sample(zone, path, **kwargs):
            return {'mean_mm': None if path == '10' else float(path), 'statistics': {}}
        target = 'caumax_consulta.rational_manual_series.'
        with patch(target + 'basin_raster_mean', side_effect=sample), \
                patch(target + '_zone_climate', return_value=(-2., 'CEDEX')) as climate:
            context = _sample_series(None, paths, ManualContext(scenario='RCP4.5'), lambda: False)
        self.assertNotIn(10, context.rainfall)
        self.assertIn(500, context.rainfall)
        self.assertEqual(set(context.climate), {10, 25, 100, 500})
        self.assertEqual(climate.call_count, 4)
        self.assertEqual(context.climate[25], -2.)
        self.assertTrue(context.errors)
        with self.assertRaises(InterruptedError):
            _sample_series(None, paths, context, lambda: True)


if __name__ == '__main__':
    unittest.main()
