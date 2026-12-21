"""Real mouse and keyboard gestures in the raster editor, with no network calls."""
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QPointF, Qt, QEvent
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest

from caumax_consulta.satellite_burn_dialog import BurnReviewDialog, polygon_mask


class PolygonDrawingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(BurnReviewDialog, '_select_background'))
        self.d = d = BurnReviewDialog(np.zeros((100, 140), np.int8),
                                    (400000, 20, 0, 4500000, 0, -20), '', folder,
                                    ['2026-07-23', '2026-09-08'])
        self.e = d.editor
        d.show()
        d.view.setCurrentIndex(d.view.findData('reviewed'))
        d.tool.setCurrentIndex(d.tool.findData('polygon'))
        self.app.processEvents()
        self.e.resetTransform()
        self.e.scale(4, 4)
        self.e.centerOn(70, 50)
        self.addCleanup(d.deleteLater)
        self.addCleanup(d.hide)

    def pos(self, x, y):
        return self.e.mapFromScene(QPointF(x, y))

    def click(self, *points):
        for point in points:
            QTest.mouseClick(self.e.viewport(), Qt.LeftButton, pos=self.pos(*point))
            self.app.processEvents()

    def base_polygon(self):
        # Non-straight common side with two bends passing through cell centres.
        self.click((15, 20), (60, 20), (60, 35), (70, 45), (60, 55), (60, 80), (15, 80))
        QTest.keyClick(self.e, Qt.Key_Return)
        self.assertTrue(self.d.polygon_prompt.isVisible())
        self.d.polygon_prompt.colours[3].click()
        self.app.processEvents()
        self.assertEqual(len(self.d.review.polygons()), 1)
        self.assertTrue(self.d.follow_edge.isEnabled())
        self.assertTrue(all(item.isVisible() for item in self.e.guides.items))
        self.d.follow_edge.click()

    def test_enter_exit_and_return_share_every_cell_on_a_bent_boundary(self):
        self.base_polygon()
        self.click((30, 30), (100, 30), (100, 70))
        self.assertEqual(self.e._points[0], (60, 30))
        before = self.d.review.reviewed.copy()
        self.e.guides.hover((35, 70))
        self.assertTrue(self.e.guides.preview.isVisible())
        self.assertFalse(self.e.guides.closed)
        self.click((35, 70))
        self.assertTrue(self.d.polygon_prompt.isVisible())
        self.assertEqual(self.e._points, [(60, 30), (100, 30), (100, 70), (60, 70),
                                          (60, 55), (70, 45), (60, 35)])
        np.testing.assert_array_equal(self.d.review.reviewed, before)
        second = polygon_mask(before.shape, self.e._points)
        self.assertFalse(np.any((before == 3) & second))
        self.assertTrue(((before == 3) | second)[30:70, 15:100].all())
        self.d.polygon_prompt.colours[4].click()
        self.assertTrue((self.d.review.reviewed[second] == 4).all())
        self.assertEqual(self.d.polygon_table.rowCount(), 2)
        self.d.polygon_table.selectRow(0)
        self.d.polygon_history.colours[2].click()
        self.assertTrue((self.d.review.reviewed[before == 3] == 2).all())
        self.assertTrue((self.d.review.reviewed[second] == 4).all())
        self.assertEqual(self.d.review.polygons()[0]['assigned_code'], 2)

    def test_freehand_and_toggling_mid_draft(self):
        self.base_polygon()
        self.d.follow_edge.click()
        QTest.mousePress(self.e.viewport(), Qt.LeftButton, pos=self.pos(110, 75))
        event = QMouseEvent(QEvent.MouseMove, QPointF(self.pos(105, 70)),
                            Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(self.e.viewport(), event)
        QTest.mouseRelease(self.e.viewport(), Qt.LeftButton, pos=self.pos(100, 65))
        self.d.follow_edge.click()
        self.click((61, 65), (60, 25))
        self.assertEqual(self.e._points, [(110, 75), (105, 70), (100, 65), (60, 65),
                                          (60, 55), (70, 45), (60, 35), (60, 25)])
        self.d.follow_edge.click()
        self.click((100, 25))
        QTest.mouseClick(self.e.viewport(), Qt.RightButton, pos=self.pos(100, 25))
        self.assertEqual(self.e._points[-1], (60, 25))
        QTest.keyClick(self.e, Qt.Key_Escape)
        self.assertFalse(self.e._points)
        self.assertTrue(self.d.isVisible())
        self.assertEqual(self.d.polygon_table.rowCount(), 1)

    def test_free_drawing_double_click_cancel_and_escape(self):
        self.click((20, 15), (90, 15), (90, 65))
        QTest.mouseDClick(self.e.viewport(), Qt.LeftButton, pos=self.pos(20, 65))
        self.assertTrue(self.d.polygon_prompt.isVisible())
        self.d.polygon_prompt.reject()
        self.assertEqual(len(self.e._points), 4)
        self.click((20, 15))
        self.assertTrue(self.d.polygon_prompt.isVisible())
        QTest.keyClick(self.d.polygon_prompt, Qt.Key_Escape)
        self.assertFalse(self.e._points)
        self.assertTrue(self.d.isVisible())
        self.assertFalse(self.d.review.history)

    def test_cancel_auto_close_keeps_free_side_and_allows_retry(self):
        self.base_polygon()
        self.click((60, 30), (95, 30), (95, 65), (60, 65))
        self.assertTrue(self.d.polygon_prompt.isVisible())
        self.d.polygon_prompt.reject()
        self.assertEqual(self.e._points, [(60, 30), (95, 30), (95, 65)])
        self.click((95, 70), (40, 70))
        self.assertTrue(self.d.polygon_prompt.isVisible())
        self.d.polygon_prompt.colours[0].click()
        self.assertEqual(self.d.review.polygons()[-1]['assigned_code'], 0)
        self.assertFalse(self.e._points)
