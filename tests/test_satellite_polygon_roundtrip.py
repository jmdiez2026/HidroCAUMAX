"""Overlapping supervised polygons remain editable after reopening a satellite archive."""
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QTableWidget

from caumax_consulta import satellite_dialog as ui
import test_satellite_dialog as fixtures


class PolygonRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.DialogTests.setUpClass()

    def setUp(self):
        self.fx = fixtures.DialogTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.addCleanup(self.fx.tearDown)
        self.enterContext(patch.object(ui.QMessageBox, 'question', return_value=ui.QMessageBox.Yes))

    def reopen(self, path):
        fx = self.fx
        fx.d.dispose()
        fx.d.close()
        fx.d = dialog = ui.SatelliteDialog(fx.iface)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        dialog.folder.setText(fx.temp.name)
        with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            dialog.open_satellite.click()
            task = fx.complete()
        self.assertEqual(task.mode, 'archive_open')
        self.assertFalse(task.error, task.error)
        view = dialog._burn_review
        self.assertIsNotNone(view, dialog.status.text())
        view.po_panel.timer.stop()
        self.assertFalse(view.has_unsaved_changes())
        self.assertEqual(view.view.currentData(), 'reviewed')
        self.assertIsInstance(view.polygon_table, QTableWidget)
        table = view.polygon_table
        self.assertEqual(table.rowCount(), 2)
        self.assertEqual([table.item(i, 0).text() for i in range(2)], ['1', '2'])
        return view

    def choose(self, combo, code):
        index = combo.findData(code)
        self.assertGreaterEqual(index, 0, code)
        combo.setCurrentIndex(index)

    def select(self, view, row):
        view.polygon_table.selectRow(row)
        self.assertTrue(view.editor._highlight.isVisible())
        self.assertTrue(view.polygon_toggle.isEnabled())
        shape = view.editor._highlight.polygon()
        self.assertEqual([(point.x(), point.y()) for point in shape], self.vertices[row])

    def test_edit_overlapping_polygons_after_two_archive_openings(self):
        view = self.fx._open_fire_review()
        view.po_panel.timer.stop()
        original = view.review.automatic.copy()
        self.choose(view.view, 'reviewed')
        self.choose(view.tool, 'polygon')
        self.choose(view.action, 'assign')
        self.assertTrue(view.class_choice.isEnabled())
        y, x = (n // 2 for n in original.shape)
        first = np.s_[y-4:y+1, x-4:x+1]
        second = np.s_[y-1:y+4, x-1:x+4]
        expected = original.copy()
        self.vertices = []
        for row, (slices, code) in enumerate(((first, 0), (second, 2))):
            self.choose(view.class_choice, code)
            ys, xs = slices
            view.editor._points = [(xs.start, ys.start), (xs.stop, ys.start),
                                   (xs.stop, ys.stop), (xs.start, ys.stop)]
            self.vertices.append(list(view.editor._points))
            view.apply_selection.click()
            expected[slices] = code
            np.testing.assert_array_equal(view.review.reviewed, expected)
            self.assertEqual(view.polygon_table.rowCount(), row + 1)

        view = self.reopen(self.fx._save_from_review('Solapados'))
        np.testing.assert_array_equal(view.review.reviewed, expected)
        # In this 100-cell basin, the two 5×5 patches overlap by four cells.
        self.assertAlmostEqual(view.po_panel.archived.perimeter['burned_pct'], 54.)
        # Disabling the later polygon must uncover the earlier correction.
        self.select(view, 1)
        view.polygon_toggle.click()
        first_only = original.copy()
        first_only[first] = 0
        np.testing.assert_array_equal(view.review.reviewed, first_only)
        self.select(view, 1)
        view.polygon_toggle.click()
        np.testing.assert_array_equal(view.review.reviewed, expected)

        # Editing the earlier polygon must preserve the later one in the overlap.
        self.select(view, 0)
        self.assertEqual(view.polygon_class.currentData(), 0)
        self.choose(view.polygon_class, 3)
        view.polygon_modify.click()
        self.assertTrue(view.has_unsaved_changes())
        first_only[first] = 3
        expected = first_only.copy()
        expected[second] = 2
        np.testing.assert_array_equal(view.review.reviewed, expected)
        np.testing.assert_array_equal(view.review.automatic, original)

        view = self.reopen(self.fx._save_from_review('Modificados'))
        self.assertAlmostEqual(view.po_panel.archived.perimeter['burned_pct'], 75.)
        self.select(view, 0)
        self.assertEqual(view.polygon_class.currentData(), 3)
        np.testing.assert_array_equal(view.review.reviewed, expected)
        self.select(view, 1)
        view.polygon_toggle.click()
        np.testing.assert_array_equal(view.review.reviewed, first_only)
        np.testing.assert_array_equal(view.review.automatic, original)
