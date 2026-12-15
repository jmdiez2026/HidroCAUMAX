"""Headwater marker changes on real QGIS canvases and D8 resolution switches."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QDialog
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsGeometry, QgsPointXY, QgsProject)
from qgis.gui import QgsMapCanvas, QgsVertexMarker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from caumax_consulta.delineation_cleanup import clear_canvas_overlays
from caumax_consulta.rational_course_marker import sync_course_marker


class CourseMarkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.canvas = QgsMapCanvas()
        self.canvas.setDestinationCrs(self.crs)
        self.iface = SimpleNamespace(mapCanvas=lambda: self.canvas)
        self.dialog = QDialog()
        self.dialog.outletMarker = QgsVertexMarker(self.canvas)
        self.dialog.outletMarker.setCenter(QgsPointXY(389000, 4550000))
        self.dialog.maxDistanceMarker = QgsVertexMarker(self.canvas)
        self.dialog.maxDistanceMarker.setColor(QColor(0, 255, 0))
        self.dialog.maxDistanceMarker.setCenter(QgsPointXY(389500, 4550500))
        self.dialog.basinCalc = SimpleNamespace(xMaxDistance=389500, yMaxDistance=4550500)
        self.addCleanup(sip.delete, self.canvas)
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(clear_canvas_overlays)

    def course(self, resolution, head, *, reverse=False):
        outlet = self.dialog.outletMarker.center()
        points = [outlet, QgsPointXY(389223, 4550090), head]
        line = QgsGeometry.fromPolylineXY(points[::-1] if reverse else points)
        return SimpleNamespace(main_course_wkb=bytes(line.asWkb()), cell_width=resolution,
                               cell_height=resolution, crs_wkt=self.crs.toWkt(),
                               outlet_x=outlet.x(), outlet_y=outlet.y())

    def markers(self):
        return [item for item in self.canvas.scene().items() if isinstance(item, QgsVertexMarker)]

    def test_native_cross_moves_without_ghosts_or_native_recalculation(self):
        marker = self.dialog.maxDistanceMarker
        for size in (500, 25, 5, 2, 500):
            with self.subTest(size=size):
                head = QgsPointXY(389000 + size, 4550000 + size)
                sync_course_marker(self.dialog, self.course(size, head), self.iface)
                self.assertIs(marker, self.dialog.maxDistanceMarker)
                self.assertEqual(marker.center(), head)
                self.assertTrue(marker.isVisible())
                self.assertEqual(len(self.markers()), 2)
                self.assertEqual(self.dialog.outletMarker.center(), QgsPointXY(389000, 4550000))
                self.assertEqual(self.dialog.basinCalc.xMaxDistance, 389500)

    def test_canvas_transform_is_applied_and_missing_course_removes_the_old_cross(self):
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:3857'))
        point = QgsPointXY(390050, 4550150)
        analysis = self.course(5, point, reverse=True)
        sync_course_marker(self.dialog, analysis, self.iface)
        expected = QgsCoordinateTransform(self.crs, self.canvas.mapSettings().destinationCrs(),
                                          QgsProject.instance()).transform(point)
        self.assertAlmostEqual(self.dialog.maxDistanceMarker.center().distance(expected), 0.)
        sync_course_marker(self.dialog, SimpleNamespace(main_course_wkb=b''), self.iface)
        self.assertIsNone(self.dialog.maxDistanceMarker)
        self.assertEqual(self.markers(), [self.dialog.outletMarker])
        sync_course_marker(self.dialog, analysis, self.iface)
        self.assertAlmostEqual(self.dialog.maxDistanceMarker.center().distance(expected), 0.)
        clear_canvas_overlays()
        self.assertIsNone(self.dialog.maxDistanceMarker)
        self.assertEqual(self.markers(), [self.dialog.outletMarker])

    def test_native_marker_already_removed_is_recreated_once(self):
        marker = self.dialog.maxDistanceMarker
        sip.delete(marker)
        analysis = self.course(25, QgsPointXY(390000, 4550300))
        sync_course_marker(self.dialog, analysis, self.iface)
        self.assertEqual(len(self.markers()), 2)
        self.assertIsNot(self.dialog.maxDistanceMarker, marker)
        sync_course_marker(self.dialog, None, self.iface)
        self.assertEqual(len(self.markers()), 1)
