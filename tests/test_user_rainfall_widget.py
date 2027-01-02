"""Manual SCS entry and the irregular event shared with ModClark."""

import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QItemSelectionModel, QPoint, Qt
from qgis.PyQt.QtGui import QFont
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
        self.enterContext(patch('caumax_consulta.storm_runoff_interpretation.StormRunoffRequest.start'))
        self.widget = UserRainfallWidget()
        self.widget.resize(420, 710)
        self.widget.show()
        self.app.processEvents()
        self.addCleanup(self.widget.close)

    def test_manual_controls_share_a_row_table_fills_plot_and_interpretation_is_adjacent(self):
        w = self.widget
        font = QFont(w.font())
        font.setPointSize(12)
        w.setFont(font)
        w.restore(dict(durations_minutes=[5., 10.], depths_mm=[2., 8.], antecedent_moisture='normal'))
        w.set_runoff_context({'threshold_mm': 3.})
        for width in (410, 458, 620, 410):
            with self.subTest(width=width):
                w.resize(width, 710)
                QTest.qWait(70)
                editors = w.interval_count, w.common_duration, w.moisture_combo
                self.assertEqual(len({control.mapTo(w, QPoint()).y() for control in editors}), 1)
                for label in w._interval_controls[::2]:
                    self.assertGreaterEqual(label.width(), label.fontMetrics().horizontalAdvance(label.text()))
                self.assertEqual(w._interval_scroll.horizontalScrollBar().maximum(), 0)
                self.assertEqual(w.table.width(), w.plot.width())
                self.assertAlmostEqual(w.table.horizontalHeader().length(), w.table.viewport().width(), delta=2)
                self.assertEqual(w.interpretation.y() - w.plot.geometry().bottom() - 1, w.layout().spacing())
        self.assertEqual(w.interpretation.title(), 'Interpretación IA')
        reading = w.interpretation.answer.text()
        for expected in ('Normal Po-II', '3,00 mm', '10,00 mm de lluvia', '2,23 mm', '5,00 min'):
            self.assertIn(expected, reading)

    def test_rainfall_header_pastes_from_first_row_and_only_skips_a_text_header(self):
        w = self.widget
        w.interval_count.setValue(3)
        header = w.table.horizontalHeader()
        clipboard = QApplication.clipboard()
        self.addCleanup(clipboard.setText, clipboard.text())

        def paste_from_header(text):
            w.table.setCurrentIndex(w.model.index(2, 3))
            point = QPoint(header.sectionViewportPosition(3) + header.sectionSize(3) // 2,
                           header.height() // 2)
            QTest.mouseClick(header.viewport(), Qt.LeftButton, pos=point)
            self.assertEqual((w.table.currentIndex().row(), w.table.currentIndex().column()), (0, 3))
            clipboard.setText(text)
            QTest.keyClick(w.table, Qt.Key_V, Qt.ControlModifier)

        paste_from_header('0\n0,25\n1,6')
        self.assertEqual(w.snapshot()['depths_mm'], [0., .25, 1.6])
        paste_from_header('Lluvia medida en mm\n2,2\n0\n4,1')
        self.assertEqual(w.snapshot()['depths_mm'], [2.2, 0., 4.1])
        paste_from_header('Estimación\n3,2\n\n0')
        self.assertEqual(w.snapshot()['depths_mm'], [3.2, None, 0.])
        self.assertIsNone(w.rainfall())

        before = w.snapshot()
        for bad in ('-1\n2\n0', 'NaN\n2\n0', 'Inf\n2\n0', '1e999\n2\n0',
                    'Medición\n2,4\nsin dato\n0'):
            with self.subTest(data=bad):
                paste_from_header(bad)
                self.assertEqual(w.snapshot(), before)
                self.assertIn('no negativa', w.status_label.text())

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
