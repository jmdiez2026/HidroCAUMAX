"""P₀ polygon gestures on a real canvas in a different CRS from the crop."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import test_crop_map_editor as fixture
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsPointXY

from caumax_consulta.crop_map_tool import CropMapTool


class CropPolygonToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.CropMapEditorTests.setUpClass()

    def setUp(self):
        self.fx = fx = fixture.CropMapEditorTests()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.addCleanup(fx.tearDown)
        self.canvas, self.view = fx.canvas, fx.viewport
        self.completed, self.picked, self.actions = [], [], []

    def install(self, grid=None):
        tool = CropMapTool(self.canvas, grid or self.fx.grid, self.fx.native_crs)
        self.addCleanup(tool.dispose)
        tool.polygonFinished.connect(self.completed.append)
        tool.cellsPicked.connect(lambda mask, toggle: self.picked.append(mask))
        tool.contextRequested.connect(self.actions.append)
        tool.editRequested.connect(self.actions.append)
        tool.set_mode('freehand')
        self.canvas.setMapTool(tool)
        return tool

    def test_return_cancel_resume_right_click_and_escape_do_not_select(self):
        tool = self.install()
        for cell in ((0, 0), (0, 3), (2, 3)):
            self.fx.click_cell(*cell)
        QTest.keyClick(self.canvas, Qt.Key_Return)
        self.assertEqual(len(self.completed), 1)
        np.testing.assert_allclose(self.completed[0], [(.5, .5), (3.5, .5), (3.5, 2.5)], atol=.02)
        tool.finish_polygon(False)
        self.assertTrue(tool.has_polygon)
        QTest.mouseClick(self.view, Qt.RightButton, pos=self.fx.pixel(2, 3))
        self.fx.click_cell(2, 0)
        QTest.keyClick(self.canvas, Qt.Key_Enter)
        self.assertEqual(len(self.completed), 2)
        np.testing.assert_allclose(self.completed[1], [(.5, .5), (3.5, .5), (.5, 2.5)], atol=.02)
        tool.finish_polygon(True)
        self.assertFalse(tool.has_polygon)
        self.fx.click_cell(2, 0)
        QTest.keyClick(self.canvas, Qt.Key_Escape)
        self.assertFalse(tool.has_polygon)
        self.assertIs(self.canvas.mapTool(), tool)
        self.assertFalse(self.picked or self.actions)

    def test_freehand_drag_can_continue_by_click_then_close_at_start_or_double_click(self):
        for kind in ('po500', 'po_internal'):
            with self.subTest(kind=kind):
                tool = self.install(replace(self.fx.grid, kind=kind))
                self.completed.clear()
                self.fx.stroke([(420010, 4649990), (420090, 4649990), (420090, 4649940)])
                self.assertFalse(self.completed)
                self.fx.click_cell(2, 0)
                self.fx.click_cell(-.1, -.1)
                self.assertEqual(len(self.completed), 1)
                self.assertEqual(len(self.completed[0]), 4)
                tool.finish_polygon(True)
                self.fx.click_cell(0, 0)
                self.fx.click_cell(2, 3)
                QTest.mouseDClick(self.view, Qt.LeftButton, pos=self.fx.pixel(2, 0))
                self.assertEqual(len(self.completed), 2)
                self.assertEqual(len(self.completed[1]), 3)
                tool.finish_polygon(True)
                self.assertFalse(self.picked or self.actions)

    def test_follow_crosses_polygon_and_cancel_reopens_before_auto_close(self):
        tool = self.install()
        tool.set_polygons([dict(sequence=11, enabled=True, vertices=[(0, 0), (2, 0), (2, 3), (0, 3)])])
        tool.set_follow_edge(True)
        self.fx.click_cell(0, 1)
        self.fx.click_cell(0, 3)
        self.fx.click_cell(2, 3)
        self.fx.click_cell(2, 1)
        self.assertEqual(len(self.completed), 1)
        np.testing.assert_allclose(self.completed[0], [(2, .5), (3.5, .5), (3.5, 2.5), (2, 2.5)], atol=.02)
        tool.finish_polygon(False)
        self.fx.click_cell(1, 1)
        self.assertEqual(len(self.completed), 2)
        self.assertEqual(self.completed[0][:-1], self.completed[1][:-1])
        self.assertNotEqual(self.completed[0][-1], self.completed[1][-1])
        tool.finish_polygon(True)
        self.assertFalse(tool.has_polygon or self.picked)

    def test_temporary_pan_hides_guides_but_retains_grid_points_across_rotation(self):
        tool = self.install()
        self.fx.click_cell(0, 0)
        overlay = tool._polygon_overlay
        self.canvas.setMapTool(self.fx.pan)
        self.assertFalse(overlay.isVisible())
        self.canvas.setRotation(30)
        self.canvas.setMapTool(tool)
        self.assertTrue(overlay.isVisible())
        self.fx.click_cell(0, 3)
        self.fx.click_cell(2, 3)
        QTest.keyClick(self.canvas, Qt.Key_Return)
        self.assertEqual(len(self.completed), 1)
        np.testing.assert_allclose(self.completed[0], [(.5, .5), (3.5, .5), (3.5, 2.5)], atol=.02)

    def test_numbering_highlight_disabled_row_locate_reprojection_and_cleanup(self):
        tool = self.install()
        rows = [dict(sequence=5, enabled=False, vertices=[(0, 0), (1, 0), (1, 1), (0, 1)]),
                dict(sequence=9, enabled=True, vertices=[(2, 0), (3, 0), (3, 1), (2, 1)])]
        tool.set_polygons(rows)
        overlay = tool._polygon_overlay
        self.assertEqual(set(tool._draft.edges), {9})

        def numbers():
            with patch.object(overlay, '_number', wraps=overlay._number) as render:
                self.canvas.grab()
                return {call.args[2] for call in render.call_args_list}

        self.assertEqual(numbers(), {2})
        tool.highlight_polygon(5, locate=True)
        self.assertEqual(numbers(), {1, 2})
        self.assertLess(self.canvas.center().distance(self.fx.canvas_cell(0, 0)), .01)
        tool.highlight_polygon(None)
        self.assertEqual(numbers(), {2})
        tool.set_follow_edge(True)
        QCoreApplication.sendEvent(self.view, QMouseEvent(QEvent.MouseMove,
            QPointF(self.fx.pixel(0, 1.5)), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
        self.assertIsNotNone(overlay._marker)
        self.assertFalse(tool.has_polygon)
        self.canvas.setDestinationCrs(self.fx.native_crs)
        tool.highlight_polygon(9, locate=True)
        self.assertLess(self.canvas.center().distance(QgsPointXY(420062.5, 4649987.5)), .01)
        tool.set_mode('rectangle')
        self.assertEqual(numbers(), {2})
        tool.highlight_polygon(None)
        self.assertFalse(overlay.isVisible())
        tool.dispose()
        self.assertTrue(sip.isdeleted(overlay))

    def test_non_po_freehand_keeps_immediate_cell_selection(self):
        for grid in (replace(self.fx.grid, kind='pd'),
                     SimpleNamespace(valid=self.fx.grid.valid, transform=self.fx.grid.transform)):
            self.install(grid)
            self.picked.clear()
            self.fx.stroke([(420024, 4649997), (420027, 4649997), (420027, 4649948), (420024, 4649948)])
            self.assertEqual(len(self.picked), 1)
            self.assertEqual(set(zip(*np.nonzero(self.picked[0]))), {(0, 0), (0, 1), (1, 0), (2, 0), (2, 1)})
            self.assertFalse(self.completed)
