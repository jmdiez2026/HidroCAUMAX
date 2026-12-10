"""Qt interaction and source separation for the runoff tab."""
import unittest
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from test_rational_basin import _app
from caumax_consulta.storm_blocks import calculate_storm
from caumax_consulta.storm_runoff_widget import StormRunoffWidget


class RunoffWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def storm(self, pattern='alternating'):
        return calculate_storm(dict(area_km2=27.25, precipitation_mm=66.,
            concentration_time_h=6.58, torrentiality=10., return_period=100.),
            duration_mode='tc', block_count=10, pattern=pattern)

    def make(self, rational):
        w = StormRunoffWidget(rational)
        self.addCleanup(w.close)
        w.resize(650, 850)
        w.show()
        self.app.processEvents()
        return w

    def test_table_and_both_charts_follow_selected_interval(self):
        w = self.make(True)
        storm = self.storm()
        w.set_rational(storm, 15.)
        self.assertEqual(w.table.rowCount(), 10)
        w.table.setCurrentCell(2, 0)
        self.assertEqual(w.incremental_plot.selected, 2)
        self.assertEqual(w.accumulated_plot.selected, 2)
        for plot, row in ((w.incremental_plot, 5), (w.accumulated_plot, 7)):
            rect = plot.plot_rect()
            point = QPoint(round(rect.left() + (row + .5)/10 * rect.width()),
                           round(rect.center().y()))
            QTest.mouseClick(plot, Qt.LeftButton, pos=point)
            self.assertEqual(w.table.currentRow(), row)
            self.assertEqual(w.incremental_plot.selected, row)
            self.assertEqual(w.accumulated_plot.selected, row)
        old = w.result.runoff_total_mm
        w.set_rational(storm, 20.)
        self.assertLess(w.result.runoff_total_mm, old)
        w.set_rational(None, None, message='Pendiente')
        self.assertEqual(w.table.rowCount(), 0)
        self.assertIsNone(w.incremental_plot.result)
        self.assertIsNone(w.accumulated_plot.result)

    def test_snczi_requires_its_own_correction_and_resets_on_T_change(self):
        w = self.make(False)
        storm = self.storm()
        basis = ('a'*64, 100.)
        w.set_snczi(storm, 12., 1., basis)
        self.assertIsNone(w.result)
        w.factor_edit.setText('1,5')
        self.assertEqual(w.result.p0_corrected_mm, 18.)
        saved = w.correction_snapshot()
        w.set_snczi(storm, 16., 1., basis)
        self.assertEqual(w.result.p0_corrected_mm, 24.)
        w.set_snczi(storm, 16., 1., ('a'*64, 25.))
        self.assertIsNone(w.result)
        self.assertEqual(w.factor_edit.text(), '')
        w.restore_correction(saved)
        w.set_snczi(storm, 12., 1., basis)
        self.assertEqual(w.result.p0_corrected_mm, 18.)


if __name__ == '__main__':
    unittest.main()
