"""IC-5.2 row colours, automatic A/Tc handoff and explicit central-course Tc."""

from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import QRect, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QMessageBox, QStyle, QStyleOptionViewItem

import test_rational_basin_dialog as fixture
from caumax_consulta.basin_dialog import BasinDialog


class RationalMorphologyRowTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = self.case.dialog
        self.values = dict(area_km2=14.25123456789, tc_h=3.30123456789,
                           tc_10_85_h=2.79123456789)
        self.dialog.analysis = replace(self.dialog.analysis,
            values=dict(self.dialog.analysis.values, **self.values))
        self.dialog._display_analysis()
        self.dialog.show()
        self.dialog.analysis_tabs.setCurrentIndex(2)
        self.case.fixture.app.processEvents()

    def test_three_rows_have_opaque_lightened_background_in_every_column(self):
        table = self.dialog.table
        for row, expected in enumerate(('#ecf8ff', '#ecf8ff', '#f6fbff')):
            for column in range(3):
                with self.subTest(row=row, column=column):
                    item = table.item(row, column)
                    self.assertEqual(item.background().color().name(), expected)
                    self.assertEqual(item.background().color().alpha(), 255)
                    self.assertEqual(item.foreground().color().name(), '#17202a')
                    # Check actual delegate painting: QSS must not hide the
                    # background role or replace it when the row is selected.
                    index = table.model().index(row, column)
                    delegate = table.itemDelegateForColumn(column) or table.itemDelegate()
                    for selected in (False, True):
                        image = QImage(250, 56, QImage.Format_ARGB32)
                        image.fill(QColor('magenta'))
                        painter = QPainter(image)
                        option = QStyleOptionViewItem()
                        option.rect = QRect(0, 0, image.width(), image.height())
                        option.widget = table
                        option.palette = table.palette()
                        option.state = QStyle.State_Enabled | QStyle.State_Active
                        if selected:
                            option.state |= QStyle.State_Selected
                        delegate.paint(painter, option, index)
                        painter.end()
                        self.assertEqual(image.pixelColor(245, 50).name(), expected)
        for row in (0, 1):
            self.assertIn('automáticamente', table.item(row, 0).toolTip())
            self.assertNotIn('confirmación', table.item(row, 0).toolTip())
        self.assertIn('confirmación', table.item(2, 0).toolTip())

    def test_first_two_rows_do_not_prompt_and_third_keeps_full_precision(self):
        handler = Mock()
        self.dialog.set_rational_input_handler(handler)
        table = self.dialog.table
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes) as confirm:
            for row in (0, 1):
                rect = table.visualItemRect(table.item(row, 1))
                QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=rect.center())
                QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=rect.center())
            confirm.assert_not_called()
            handler.assert_not_called()
            table.setCurrentCell(2, 1)
            QTest.keyClick(table, Qt.Key_Return)
        confirm.assert_called_once()
        self.assertIn('L10-85', confirm.call_args.args[2])
        handler.assert_called_once_with('tc_10_85_h', self.values['tc_10_85_h'])

    def test_refusing_third_row_does_not_apply_any_value(self):
        handler = Mock()
        self.dialog.set_rational_input_handler(handler)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No) as confirm:
            self.dialog._offer_rational_input(2)
        confirm.assert_called_once()
        handler.assert_not_called()

    def test_committed_morphology_handoff_uses_raw_numbers_and_rejects_pending_state(self):
        stamp, resolution, area, time = self.dialog.rational_morphology_input()
        self.assertTrue(stamp)
        self.assertEqual(resolution, 25)
        self.assertEqual(area, self.values['area_km2'])
        self.assertEqual(time, self.values['tc_h'])
        self.assertNotEqual(float(self.dialog.table.item(0, 1).text().replace(',', '.')), area)
        for name, pending in (('_resolution_pending', True), ('_surface_pending', True),
                              ('_surface_valid', False), ('_interpretations_valid', False),
                              ('_delineation_cleared', True), ('_task', object())):
            previous = getattr(self.dialog, name)
            try:
                setattr(self.dialog, name, pending)
                self.assertIsNone(self.dialog.rational_morphology_input(), name)
            finally:
                setattr(self.dialog, name, previous)

    def test_late_recovered_main_course_time_notifies_rational_host(self):
        changes = QSignalSpy(self.dialog.active_resolution_changed)
        analysis = self.dialog.analysis
        self.dialog._course_terrain_recovered(analysis, {'tc_h': 4.123456789}, [])
        self.assertEqual(len(changes), 1)
        self.assertEqual(list(changes[0]), ['25'])
        self.assertEqual(self.dialog.rational_morphology_input()[3], 4.123456789)

    def test_committed_missing_or_invalid_tc_remains_distinct_from_pending_analysis(self):
        analysis = self.dialog.analysis
        for value in (None, float('nan'), 0., .25, -1.):
            with self.subTest(tc=value):
                self.dialog.analysis = replace(analysis, values=dict(analysis.values, tc_h=value))
                result = self.dialog.rational_morphology_input()
                self.assertIsNotNone(result)
                self.assertIsNone(result[3])

    def test_snczi_keeps_original_colours_and_no_rational_handoff(self):
        query = replace(self.case.fixture.query, source_kind='caumax_raster', rational_context=None)
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            other = BasinDialog(query, self.case.iface)
        self.case.dialogs.append(other)
        for row in range(3):
            for column in range(3):
                self.assertEqual(other.table.item(row, column).background().style(), Qt.NoBrush)
        self.assertIn('QTableWidget::item { background-color: white; }', other.table.styleSheet())
        self.assertIsNone(other.rational_morphology_input())
        handler = Mock()
        other.set_rational_input_handler(handler)
        with patch.object(QMessageBox, 'question') as confirm:
            other._offer_rational_input(2)
        confirm.assert_not_called()
        handler.assert_not_called()


if __name__ == '__main__':
    unittest.main()
