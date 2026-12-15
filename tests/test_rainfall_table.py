"""Editing and spreadsheet transfers for Pd, without using a project."""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLineEdit, QTableWidgetItem, QTableWidgetSelectionRange

from caumax_consulta.rainfall_table import EXTERNAL_COLOR, RainfallTable


class RainfallTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.table = table = RainfallTable(4, 5)
        self.changes = []
        table.edits_requested.connect(self.changes.append)
        for row, period in enumerate((2, 5, 10, 25)):
            for col, value in enumerate((str(period), '', '', '', '')):
                item = QTableWidgetItem(value)
                item.setToolTip('Origen del dato')
                table.setItem(row, col, item)
            table.set_row_source(row, period, None if row == 3 else 45.601, 56.75 if row == 1 else None)
        table.resize(720, 210)
        table.show()
        table.setCurrentCell(0, 4)
        table.setFocus()
        self.app.processEvents()
        self.addCleanup(table.deleteLater)
        self.addCleanup(table.close)
        clipboard = self.app.clipboard()
        self.addCleanup(clipboard.setText, clipboard.text())

    def _editor(self):
        QTest.keyClick(self.table, Qt.Key_F2)
        self.app.processEvents()
        return next(e for e in self.table.findChildren(QLineEdit) if e.isVisible())

    def _paste(self, text, target=None):
        self.app.clipboard().setText(text)
        QTest.keyClick(target or self.table, Qt.Key_V, Qt.ControlModifier)
        self.app.processEvents()

    def test_only_mean_editable_colors_preserved_during_selection(self):
        table = self.table
        self.assertEqual(self.changes, [])
        self.assertEqual([table.item(r, 4).text() for r in range(4)], ['', '56,75', '', ''])
        self.assertEqual([table.item(r, 1).text() for r in range(4)], ['45,60'] * 3 + ['—'])
        table.setStyleSheet('QTableWidget::item:selected { background-color: #003366; color: white; }')
        for row, color in ((0, '#ffffff'), (1, EXTERNAL_COLOR)):
            table.setCurrentCell(row, 4)
            self.app.processEvents()
            item = table.item(row, 4)
            self.assertIn('Pd externa', item.toolTip())
            self.assertEqual(item.background().color().name(), color)
            rect = table.visualItemRect(item)
            image = table.viewport().grab(rect).toImage()
            self.assertEqual(image.pixelColor(rect.width() - 6, 5).name(), color)
            for column in range(5):
                self.assertEqual(bool(table.item(row, column).flags() & Qt.ItemIsEditable), column == 4)

    def test_editor_commits_only_changed_data(self):
        QTest.keyClick(self._editor(), Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.changes, [])
        editor = self._editor()
        QTest.keyClicks(editor, '34,567')
        QTest.keyClick(editor, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.changes, [{2: 34.567}])
        self.table.setCurrentCell(3, 4)
        editor = self._editor()
        self.assertEqual(editor.text(), '')
        QTest.keyClicks(editor, '51.2')
        QTest.keyClick(editor, Qt.Key_Escape)
        self.app.processEvents()
        self.assertEqual(self.changes, [{2: 34.567}])

    def test_direct_typing_and_double_click_survive_refresh(self):
        table = self.table

        def refresh(changes):
            for period, mean in changes.items():
                row = (2, 5, 10, 25).index(period)
                table.setItem(row, 4, QTableWidgetItem(str(mean)))
                table.set_row_source(row, period, 45.601, mean)

        table.edits_requested.connect(refresh)
        QTest.keyClick(table, Qt.Key_9)
        editor = next(e for e in table.findChildren(QLineEdit) if e.isVisible())
        QTest.keyClicks(editor, '9,99')
        QTest.keyClick(editor, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.changes, [{2: 99.99}])
        pos = table.visualItemRect(table.item(2, 4)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=pos)
        editor = next(e for e in table.findChildren(QLineEdit) if e.isVisible())
        QTest.keyClicks(editor, '30.40')
        QTest.keyClick(editor, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.changes, [{2: 99.99}, {10: 30.4}])
        self.assertEqual(table.item(2, 4).text(), '30,40')
        self.assertEqual(table.currentRow(), 2)

    def test_partial_raster_refresh_does_not_replace_a_draft(self):
        editor = self._editor()
        QTest.keyClicks(editor, '38,')
        self.table.setItem(0, 1, QTableWidgetItem('44,00'))
        self.table.set_row_source(0, 2, 44., None)
        self.app.processEvents()
        self.assertEqual(editor.text(), '38,')
        QTest.keyClicks(editor, '4')
        QTest.keyClick(editor, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(self.changes, [{2: 38.4}])

    def test_paste_is_atomic_and_refuses_invalid_or_overflowing_data(self):
        self.table.setCurrentCell(1, 4)
        for invalid in ('9\n-1', 'NaN', 'inf', '4\t2\n3\t6', '1\n2\n3\n4', '3,2,1'):
            self._paste(invalid)
        self.assertEqual(self.changes, [])
        self._paste('0\r\n57,89\r\n60.123\r\n')
        self.assertEqual(self.changes, [{5: 0., 10: 57.89, 25: 60.123}])
        self.table.setCurrentCell(0, 0)
        self._paste('52')
        self.assertEqual(len(self.changes), 1)

    def test_column_pasted_while_editing_and_delete_selected_means(self):
        self._paste('42,2\r\n52,6\r\n', self._editor())
        self.assertEqual(self.changes, [{2: 42.2, 5: 52.6}])
        self.table.setRangeSelected(QTableWidgetSelectionRange(0, 4, 2, 4), True)
        QTest.keyClick(self.table, Qt.Key_C, Qt.ControlModifier)
        self.assertEqual(self.app.clipboard().text(), '\n56,75\n')
        QTest.keyClick(self.table, Qt.Key_Delete)
        self.assertEqual(self.changes[-1], {2: None, 5: None, 10: None})
