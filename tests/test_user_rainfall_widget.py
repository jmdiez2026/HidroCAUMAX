"""Manual SCS entry and the irregular event shared with ModClark."""

import unittest

from qgis.PyQt.QtCore import QItemSelectionModel, Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QApplication
from qgis.core import QgsApplication

from caumax_consulta.runoff_comparison import scs_runoff_depth
from caumax_consulta.user_rainfall_widget import UserRainfallWidget


class UserRainfallWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.widget = UserRainfallWidget()
        self.widget.resize(420, 710)
        self.widget.show()
        self.app.processEvents()
        self.addCleanup(self.widget.close)

    def test_irregular_intervals_produce_exact_rain_intensity_and_SCS(self):
        w = self.widget
        w.interval_count.setValue(3)
        w.table.setCurrentIndex(w.model.index(0, 2))
        w.table.paste_text('2,5\t10,25\n5\t0\n7,5\t4,75')
        self.assertEqual(w.rainfall(), ((2.5, 7.5, 15.), (10.25, 0., 4.75)))
        self.assertIsNone(w.runoff_snapshot())
        self.assertIsNotNone(w.plot.result)
        self.assertIn('Umbral Po', w.status_label.text())

        rainfall = w.plot.result
        w.set_runoff_context({'threshold_mm': 4.})
        self.assertIs(w.plot.result, rainfall)
        self.assertIn('Po básico: 4 mm', w.po_label.text())
        runoff = w.runoff_snapshot()
        self.assertEqual(runoff.total_mm, scs_runoff_depth(15., 4.))
        self.assertEqual(runoff.incremental_mm[1], 0.)
        self.assertEqual(w.model.index(0, 4).data(Qt.UserRole), 10.25 / (2.5 / 60))
        self.assertEqual(w.model.index(2, 5).data(Qt.UserRole), 15.)
        self.assertEqual(w.model.index(2, 6).data(Qt.UserRole), runoff.total_mm)
        self.assertEqual(w.model.index(2, 7).data(Qt.UserRole), runoff.incremental_mm[2])
        self.assertEqual(w.model.index(2, 8).data(Qt.UserRole), runoff.incremental_mm[2] / 4.75)

        w.ordinate.setCurrentIndex(w.ordinate.findData('intensity'))
        self.assertAlmostEqual(w.plot._runoff_bar_value(runoff.incremental_mm[2], rainfall.blocks[2]),
                               runoff.incremental_mm[2] / (7.5 / 60))
        self.assertTrue(all(label.isdigit() for _, label in w.plot._time_ticks()))
        w.moisture_combo.setCurrentIndex(w.moisture_combo.findData('wet'))
        self.assertEqual(w.runoff_snapshot().threshold_mm, 4. * .4417)
        self.assertIs(w.plot.result, rainfall)
        w.set_runoff_context(None)
        self.assertIsNone(w.runoff_snapshot())
        self.assertIs(w.plot.result, rainfall)

    def test_copy_paste_is_atomic_and_draft_distinguishes_blank_from_zero(self):
        w = self.widget
        self.assertEqual(w.snapshot()['depths_mm'], [None] * 6)
        self.assertIsNone(w.rainfall())
        w.interval_count.setValue(3)
        index = w.model.index(0, 3)
        w.table.setCurrentIndex(index)
        w.table.paste_text('1,23456789123456\n\n0')
        self.assertIsNone(w.rainfall())
        self.assertIn('intervalo 2', w.status_label.text())
        self.assertEqual(w.model.index(2, 3).data(Qt.UserRole), 0.)
        self.assertIsNone(w.model.index(2, 5).data(Qt.UserRole))

        state = w.snapshot()
        for invalid in ('2,8\n-1', '2\nNaN', '1\n2\n3\n4'):
            with self.subTest(data=invalid), self.assertRaises(ValueError):
                w.table.paste_text(invalid)
            self.assertEqual(w.snapshot(), state)

        w.table.selectionModel().select(index, QItemSelectionModel.ClearAndSelect)
        QTest.keyClick(w.table, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(QApplication.clipboard().text(), '1,23456789123456')
        QApplication.clipboard().setText('0,135')
        w.table.setCurrentIndex(w.model.index(1, 3))
        QTest.keyClick(w.table, Qt.Key_V, Qt.ControlModifier)
        self.assertEqual(w.rainfall(), ((10., 20., 30.), (1.23456789123456, .135, 0.)))

    def test_restore_draft_and_apply_a_common_interval(self):
        w = self.widget
        edits = QSignalSpy(w.changed)
        saved = dict(durations_minutes=[1., 7.125, 3.], depths_mm=[0., 2.34, None],
                     antecedent_moisture='dry')
        w.restore(saved)
        w.set_runoff_context({'threshold_mm': 3.})
        self.assertEqual(len(edits), 0)
        self.assertEqual(w.snapshot(), saved)
        self.assertIn('Po de cálculo: 7,2573 mm', w.po_label.text())
        self.assertFalse(w.model.flags(w.model.index(0, 4)) & Qt.ItemIsEditable)
        self.assertTrue(w.model.flags(w.model.index(0, 2)) & Qt.ItemIsEditable)
        w.common_duration.setText('2,5')
        w.common_duration.editingFinished.emit()
        self.assertEqual(w.snapshot()['durations_minutes'], [2.5] * 3)
        self.assertEqual(w.snapshot()['depths_mm'], saved['depths_mm'])
        self.assertEqual(len(edits), 1)
        self.assertFalse(w.model.setData(w.model.index(0, 2), '0,001'))
        self.assertEqual(w.snapshot()['durations_minutes'], [2.5] * 3)
        w.restore(None)
        self.assertEqual(w.snapshot(), dict(durations_minutes=[10.] * 6, depths_mm=[None] * 6,
                                           antecedent_moisture='normal'))
        self.assertEqual(len(edits), 1)

    def test_outlying_finite_draft_remains_editable_without_overflowing_the_plot(self):
        w = self.widget
        draft = dict(durations_minutes=[1440.], depths_mm=[1.79e308], antecedent_moisture='normal')
        w.restore(draft)
        self.assertEqual(w.snapshot(), draft)
        self.assertIsNone(w.plot.result)
        self.assertIn('rango numérico del gráfico', w.status_label.text())
        self.assertTrue(w.model.setData(w.model.index(0, 3), '0'))
        self.assertEqual(w.rainfall(), ((1440.,), (0.,)))
        self.assertIsNotNone(w.plot.result)
