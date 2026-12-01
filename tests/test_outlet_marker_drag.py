"""Exercise the outlet drag through a real QGIS map canvas."""

import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsPointXY,
                       QgsProject, QgsRectangle)
from qgis.gui import QgsMapCanvas, QgsMapToolPan

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.outlet_selection import OutletSelectionDialog


class OutletMarkerDragTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], True)
        cls.app.initQgis()

    def setUp(self):
        self.directory = self.enterContext(tempfile.TemporaryDirectory(prefix='outlet_drag_'))
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.transform = (500000, 25, 0, 4700000, 0, -25)
        self.canvas = QgsMapCanvas()
        self.canvas.resize(440, 440)
        self.canvas.setDestinationCrs(self.crs)
        self.canvas.setExtent(QgsRectangle(499975, 4699750, 500250, 4700025))
        self.canvas.show()
        self.project_layers = set(QgsProject.instance().mapLayers())
        self.dem = self._raster('dem.tif', 100, gdal.GDT_Float32)
        self.directions = self._raster('directions.tif', 4, gdal.GDT_Byte)
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.dialog = None
        self.app.processEvents()

    def tearDown(self):
        if self.dialog is not None:
            self.dialog.reject()
            self.dialog.deleteLater()
        self.canvas.stopRendering()
        self.canvas.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        sip.delete(self.canvas)
        self.assertEqual(set(QgsProject.instance().mapLayers()), self.project_layers)

    def _raster(self, name, value, dtype):
        path = Path(self.directory) / name
        raster = gdal.GetDriverByName('GTiff').Create(str(path), 9, 9, 1, dtype)
        raster.SetGeoTransform(self.transform)
        raster.SetProjection(self.crs.toWkt())
        raster.GetRasterBand(1).WriteArray(np.full((9, 9), value))
        raster = None
        return path

    def _native(self, row, col):
        return tuple(gdal.ApplyGeoTransform(self.transform, col + .5, row + .5))

    def _open(self, *, enabled=True, auto=False):
        x, y = self._native(4, 4)
        context = dict(dem_path=str(self.dem), directions_path=str(self.directions),
                       crs_wkt=self.crs.toWkt(), original_x=x, original_y=y,
                       search_radius_m=65.0, resolution_key='25' if enabled else '5',
                       enable_reference_course_snap=enabled)
        self.dialog = OutletSelectionDialog(SimpleNamespace(mapCanvas=lambda: self.canvas),
                                            context, persistent=True)
        if enabled and not auto:
            self.dialog.reference_snap_check.setChecked(False)
        self.dialog.pick_button.click()
        self.tool = self.canvas.mapTool()
        self.viewport = self.canvas.viewport()
        self.clicks = []
        self.tool.canvasClicked.connect(lambda point, button: self.clicks.append((point, button)))
        return self.dialog

    def _pixel(self, row, col):
        return self.tool.toCanvasCoordinates(QgsPointXY(*self._native(row, col)))

    def _move_with_left_pressed(self, position):
        QCoreApplication.sendEvent(self.viewport, QMouseEvent(
            QEvent.MouseMove, QPointF(position), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))

    def _wait_for_snap(self, dialog):
        for _ in range(160):
            if not dialog._reference_snap_timer.isActive() and dialog._reference_snap_task is None:
                return
            QTest.qWait(20)
        self.fail('La propuesta D8 no terminó: ' + dialog.status_label.text())

    def test_drag_changes_only_the_preview_then_proposes_one_cell_on_release(self):
        before = {path: path.read_bytes() for path in (self.dem, self.directions)}
        dialog = self._open()
        self.assertIn('arrastra la cruz azul', dialog.status_label.text())
        offset = QPoint(5, 2)
        start = self._pixel(4, 4) + offset
        finish = self._pixel(4, 6) + offset
        QTest.mousePress(self.viewport, Qt.LeftButton, pos=start)
        self._move_with_left_pressed(finish)
        self.assertEqual(self.clicks, [])
        self.assertEqual(dialog._candidate, self._native(4, 4))
        self.assertEqual(self.tool.toCanvasCoordinates(dialog._marker.center()), finish - offset)
        self.assertIsNone(dialog.selection())

        QTest.mouseRelease(self.viewport, Qt.LeftButton, pos=finish)
        self.assertEqual(len(self.clicks), 1)
        self.assertEqual(dialog._candidate, self._native(4, 6))
        self.assertEqual(dialog._marker.center(), QgsPointXY(*self._native(4, 6)))
        self.assertIsNone(dialog.selection())
        dialog.apply_button.click()
        self.assertEqual(dialog.selection(), self._native(4, 6))
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_drag_uses_the_same_automatic_preview_once_on_release(self):
        lookups = []

        def verify_course(context, x, y, cancelled):
            lookups.append((x, y))
            return dict(x=x, y=y, reference_distance_m=0.0)

        with patch('caumax_consulta.reference_outlet_snap.propose_reference_course_outlet', verify_course):
            dialog = self._open(auto=True)
            self._wait_for_snap(dialog)
            self.assertEqual(lookups, [self._native(4, 4)])
            start, finish = self._pixel(4, 4), self._pixel(4, 6)
            QTest.mousePress(self.viewport, Qt.LeftButton, pos=start)
            self._move_with_left_pressed(finish)
            QTest.qWait(dialog.REFERENCE_SNAP_DELAY_MS + 20)
            self.assertEqual(len(lookups), 1)
            self.assertEqual(self.clicks, [])
            QTest.mouseRelease(self.viewport, Qt.LeftButton, pos=finish)
            self.assertFalse(dialog.apply_button.isEnabled())
            self._wait_for_snap(dialog)
            self.assertEqual(len(self.clicks), 1)
            self.assertEqual(len(lookups), 2)
            self.assertEqual(dialog._candidate, self._native(4, 6))
            self.assertIsNone(dialog.selection())

    def test_escape_right_button_and_leaving_the_viewport_restore_the_pending_marker(self):
        dialog = self._open()
        for cancel in (lambda: QTest.keyClick(self.canvas, Qt.Key_Escape),
                       lambda: self._press_right_while_dragging(),
                       lambda: QCoreApplication.sendEvent(self.viewport, QEvent(QEvent.Leave))):
            with self.subTest(cancel=cancel):
                start, finish = self._pixel(4, 4), self._pixel(4, 6)
                QTest.mousePress(self.viewport, Qt.LeftButton, pos=start)
                self._move_with_left_pressed(finish)
                self.assertEqual(self.tool.toCanvasCoordinates(dialog._marker.center()), finish)
                cancel()
                QTest.mouseRelease(self.viewport, Qt.LeftButton, pos=finish)
                self.assertEqual(dialog._marker.center(), QgsPointXY(*self._native(4, 4)))
                self.assertEqual(dialog._candidate, self._native(4, 4))
                self.assertEqual(self.clicks, [])

    def _press_right_while_dragging(self):
        QCoreApplication.sendEvent(self.viewport, QMouseEvent(
            QEvent.MouseButtonPress, QPointF(self._pixel(4, 6)),
            Qt.RightButton, Qt.LeftButton | Qt.RightButton, Qt.NoModifier))
        QCoreApplication.sendEvent(self.viewport, QMouseEvent(
            QEvent.MouseButtonRelease, QPointF(self._pixel(4, 6)),
            Qt.RightButton, Qt.LeftButton, Qt.NoModifier))

    def test_replacing_the_map_tool_restores_the_pending_marker(self):
        dialog = self._open()
        QTest.mousePress(self.viewport, Qt.LeftButton, pos=self._pixel(4, 4))
        self._move_with_left_pressed(self._pixel(4, 6))
        self.canvas.setMapTool(self.pan)
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertEqual(dialog._marker.center(), QgsPointXY(*self._native(4, 4)))
        self.assertEqual(self.clicks, [])

    def test_drop_outside_the_allowed_radius_cannot_be_applied(self):
        dialog = self._open()
        QTest.mousePress(self.viewport, Qt.LeftButton, pos=self._pixel(4, 4))
        finish = self._pixel(4, 8)
        self._move_with_left_pressed(finish)
        QTest.mouseRelease(self.viewport, Qt.LeftButton, pos=finish)
        self.assertEqual(len(self.clicks), 1)
        self.assertFalse(dialog.apply_button.isEnabled())
        self.assertIn('radio permitido', dialog.status_label.text())
        self.assertIsNone(dialog.selection())

    def test_disabled_context_keeps_native_single_click_handling(self):
        dialog = self._open(enabled=False)
        QTest.mousePress(self.viewport, Qt.LeftButton, pos=self._pixel(4, 4))
        self._move_with_left_pressed(self._pixel(4, 6))
        QTest.mouseRelease(self.viewport, Qt.LeftButton, pos=self._pixel(4, 6))
        self.assertEqual(len(self.clicks), 1)
        self.assertEqual(dialog._marker.center(), QgsPointXY(*self._native(4, 4)))
        self.assertNotIn('arrastrar', dialog.pick_button.toolTip())

    def test_enabled_context_keeps_native_single_click_handling_away_from_marker(self):
        dialog = self._open()
        QTest.mouseClick(self.viewport, Qt.LeftButton, pos=self._pixel(4, 6))
        self.assertEqual(len(self.clicks), 1)
        self.assertEqual(dialog._candidate, self._native(4, 6))
        self.assertIsNone(dialog.selection())


if __name__ == '__main__':
    unittest.main()
