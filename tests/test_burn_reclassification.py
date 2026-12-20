"""Integration of the compact supervision controls with the P₀ panel."""
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import osr
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QMessageBox

from caumax_consulta.satellite_burn_dialog import BurnReviewDialog
from caumax_consulta.satellite_burn_review import NO_DATA


class ReclassificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(BurnReviewDialog, '_select_background'))
        self.original = np.array([[0, 2, 3], [NO_DATA, 4, 2]], np.int8)
        d = self.dialog = BurnReviewDialog(
            self.original, (400000, 20, 0, 4500000, 0, -20), crs.ExportToWkt(),
            folder, ['2026-07-23', '2026-09-08'], basin_source=lambda: None)
        d.po_panel.timer.stop()
        d.show()
        self.app.processEvents()
        self.requests = []
        self.enterContext(patch.object(
            d.po_panel, 'schedule', side_effect=lambda: self.requests.append(d.po_panel.pending())))

    def tearDown(self):
        d = self.dialog
        d._saved_history = len(d.review.history)
        d.close()
        d.deleteLater()

    def test_view_and_transparency_do_not_request_recalculation(self):
        d = self.dialog
        for mode in ('reviewed', 'status', 'automatic'):
            d.view.setCurrentIndex(d.view.findData(mode))
            self.assertEqual(d.revert_all_button.isEnabled(), mode == 'reviewed')
            self.assertEqual(d.apply_selection.isEnabled(), mode == 'reviewed')
        d.class_transparency_slider.setValue(42)
        self.assertEqual(d.editor.class_transparency, 42)
        self.assertFalse(hasattr(d, 'class_transparency_label'))
        self.assertLess(d.class_choice.geometry().right(), d.apply_selection.x())
        self.assertLess(d.apply_selection.geometry().bottom(), d.fit_button.y())
        self.assertLess(d.class_transparency_slider.geometry().right(), d.po_panel.show_button.x())
        self.assertEqual(self.requests, [])
        self.assertEqual(d.po_panel.pending(), 5)

    def test_only_completed_edits_request_a_single_update_after_confirmation(self):
        d = self.dialog
        d.view.setCurrentIndex(d.view.findData('reviewed'))
        d.tool.setCurrentIndex(d.tool.findData('polygon'))
        d.apply_selection.click()  # No vertices selected.
        d.tool.setCurrentIndex(d.tool.findData('class'))
        d.source_class.setCurrentIndex(d.source_class.findData(2))
        d.class_choice.setCurrentIndex(d.class_choice.findData(3))
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.No):
            d.apply_selection.click()
        self.assertEqual(self.requests, [])
        self.assertFalse(d.review.history)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            d.apply_selection.click()
        self.assertEqual(self.requests, [0])
        self.assertEqual(d.review.history[-1]['scope'], 'automatic_pending')
        self.assertEqual(d.review.history[-1]['pixels'], 3)
        np.testing.assert_array_equal(d.review.reviewed, [[0, 3, 3], [NO_DATA, 4, 3]])
        d.tool.setCurrentIndex(d.tool.findData('polygon'))
        d.action.setCurrentIndex(d.action.findData('revert'))
        d.editor._points = [(-1, -1), (4, -1), (4, 3), (-1, 3)]
        d.apply_selection.click()
        self.assertEqual(self.requests, [0, 0])
        np.testing.assert_array_equal(d.review.reviewed, self.original)
        np.testing.assert_array_equal(d.review.status, np.where(self.original == NO_DATA, 0, 1))
