"""Qt interaction and raster editor integration for the basic P₀ table."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.crop_edit import EditGrid
from caumax_consulta.crop_editor_dialog import CropEditorDialog, _CropValueDialog


class SncziSelectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)

    def open_table(self, dialog):
        dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
        dialog.show()
        index = dialog.operation.findText('Tablas CLC-SNCZI')
        self.assertGreaterEqual(index, 0)
        dialog.operation.setCurrentIndex(index)
        self.app.processEvents()
        self.assertFalse(dialog.apply_button.isEnabled())
        return dialog.snczi

    def search(self, selector, text):
        selector.search.setText(text)
        self.app.processEvents()
        return [r for r in range(selector.table.rowCount()) if not selector.table.isRowHidden(r)]

    def click(self, selector, row, column):
        table = selector.table
        pos = table.visualItemRect(table.item(row, column)).center()
        self.assertTrue(table.viewport().rect().contains(pos))
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
        self.app.processEvents()

    def test_search_toggle_and_return_to_previous_value(self):
        apply = Mock()
        dialog = _CropValueDialog(None, 1, '12', apply, kind='po')
        self.addCleanup(dialog.deleteLater)
        dialog.value.setText('10,5')
        selector = self.open_table(dialog)
        self.assertFalse(selector.search.actions()[0].icon().isNull())
        self.assertEqual(selector.table.rowCount(), 178)
        self.assertEqual(selector.table.columnCount(), 8)
        row, = self.search(selector, 'ZONAS quemadas')
        self.assertEqual([selector.table.item(row, col).text() for col in (0, 1, 4, 5, 6, 7)],
                         ['33400', 'Zonas quemadas', '15', '8', '6', '4'])
        self.click(selector, row, 1)
        self.assertIsNone(selector.value)
        self.click(selector, row, 6)
        self.assertTrue(dialog.apply_button.isEnabled())
        self.assertEqual((selector.value, dialog.value.text()), (6, '6'))
        self.assertEqual(selector.table.selectedItems(), [selector.table.item(row, 6)])
        self.click(selector, row, 6)
        self.assertFalse(dialog.apply_button.isEnabled())
        self.assertEqual((selector.value, dialog.value.text()), (None, '10,5'))
        self.assertEqual(selector.table.selectedItems(), [])
        self.click(selector, row, 7)
        self.assertEqual(selector.value, 4)
        self.assertEqual(self.search(selector, '33400'), [row])
        self.assertEqual(selector.value, 4)
        self.assertEqual(self.search(selector, 'sin resultados'), [])
        self.assertIsNone(selector.value)
        dialog.accept()
        apply.assert_not_called()
        self.assertEqual(len(self.search(selector, 'MINERA extraccion')), 1)
        self.assertEqual(len(self.search(selector, '211 cereales')), 3)
        dialog.operation.setCurrentIndex(dialog.operation.findData('value'))
        self.assertEqual(dialog.value.text(), '10,5')
        self.assertFalse(dialog.value.isReadOnly())
        self.assertTrue(dialog.apply_button.isEnabled())
        dialog.reject()
        apply.assert_not_called()

    def test_three_po_layers_assign_zero_to_a_selection_only_on_apply(self):
        for kind in ('po', 'po500', 'po_internal'):
            with self.subTest(kind=kind):
                raw = np.array([[10., 11., 12.]])
                grid = EditGrid(path=Path('clip.tif'), source=Path('base.tif'), source_text='base.tif',
                                kind=kind, fingerprint='x', transform=(0, 1, 0, 0, 0, -1), origin=(0, 0),
                                scale=1, offset=0, nodata=-9999, raw=raw, original=raw.copy(),
                                valid=raw > 0, source_stamp='', crop_stamp='')
                editor = CropEditorDialog(grid, 'P₀')
                self.addCleanup(editor.deleteLater)
                editor.setAttribute(Qt.WA_DontShowOnScreen, True)
                editor.show()
                editor._pick_cells(np.array([[True, False, True]]), False)

                def choose(dialog):
                    selector = self.open_table(dialog)
                    row, = self.search(selector, '51220 almacenamiento')
                    self.click(selector, row, 4)
                    self.click(selector, row, 5)
                    self.assertEqual(selector.value, 0)
                    self.assertEqual(editor.model.edits, {})
                    self.assertTrue(dialog.apply_button.isEnabled())
                    dialog.apply_button.click()
                    return dialog.result()

                with patch.object(_CropValueDialog, 'exec', new=choose):
                    editor._request_value(editor)
                self.assertEqual(editor.model.edits, {(0, 0): 0., (0, 2): 0.})
                np.testing.assert_array_equal(grid.raw, grid.original)
                editor.reject()

    def test_other_rasters_do_not_offer_snczi(self):
        for kind in ('pd', 'ccc', 'clc', ''):
            dialog = _CropValueDialog(None, 1, '10', Mock(), kind=kind)
            self.addCleanup(dialog.deleteLater)
            self.assertEqual(dialog.operation.findData('snczi'), -1)
