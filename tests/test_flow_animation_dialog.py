"""Verify timer-driven D8 playback and temporary drawing on a real QGIS canvas."""

import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QImage
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QLabel
from qgis.core import (
    QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject, QgsRectangle,
)
from qgis.gui import QgsMapCanvas

from caumax_consulta.flow_animation_dialog import FlowAnimationDialog


class _Animation:
    cell_count = 2
    outlet_x = 500100.
    outlet_y = 4700100.

    terrain = (np.linspace(500000., 500200., 7),
               np.linspace(4700200., 4700000., 7),
               (np.arange(49) + 1100.).reshape(7, 7))

    @property
    def crs_wkt(self):
        return QgsCoordinateReferenceSystem('EPSG:25830').toWkt()

    def frame_with_direction(self, progress):
        if progress >= 1.:
            return (np.empty(0),) * 5
        x = np.array([500010. + 90. * progress, 500020. + 80. * progress])
        y = np.array([4700060. + 40. * progress, 4700070. + 30. * progress])
        return x, y, np.array([1., 1.]), np.array([90., 80.]), np.array([40., 30.])


class FlowAnimationDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.canvas = QgsMapCanvas()
        self.canvas.resize(400, 400)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        self.canvas.setExtent(QgsRectangle(500000., 4700000., 500200., 4700200.))
        self.canvas.show()
        self.app.processEvents()
        self.addCleanup(self.canvas.close)

    def test_autoplay_moves_particles_on_the_canvas_and_pause_allows_seek(self):
        original_layers = set(QgsProject.instance().mapLayers())
        dialog = FlowAnimationDialog(self.canvas, _Animation(), max_elevation_m=1320.5)
        self.addCleanup(dialog.dispose)
        dialog.show()
        self.app.processEvents()
        self.assertIn('Aportes a cota ≤ 1320,50 m', [label.text() for label in dialog.findChildren(QLabel)])
        overlay = dialog._overlay
        self.assertIn(overlay, self.canvas.scene().items())
        start = overlay._groups[0][0]
        QTest.qWait(170)
        self.assertGreater(dialog.progress_slider.value(), 0)
        self.assertGreater(overlay._groups[0][0][0], start[0])
        dialog.play_button.click()
        position = dialog.progress_slider.value()
        QTest.qWait(90)
        self.assertEqual(dialog.progress_slider.value(), position)
        dialog.progress_slider.setValue(500)
        self.assertEqual(dialog.progress_label.text(), '50 %')
        self.assertAlmostEqual(overlay._groups[0][0][0], 500055.)
        point = self.canvas.mapSettings().mapToPixel().transform(*overlay._groups[0][0])
        image = self.canvas.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        x, y = round(point.x() * ratio), round(point.y() * ratio)
        self.assertIn(QColor('#64DFFF'), [
            image.pixelColor(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        ])
        dialog.progress_slider.setValue(1000)
        self.assertFalse(any(overlay._groups))
        self.assertEqual(overlay._outlet, (_Animation.outlet_x, _Animation.outlet_y))
        dialog.dispose()
        self.app.processEvents()
        self.assertNotIn(overlay, self.canvas.scene().items())
        self.assertEqual(set(QgsProject.instance().mapLayers()), original_layers)

    def test_parent_destruction_clears_the_animation_overlay(self):
        parent = QDialog()
        dialog = FlowAnimationDialog(self.canvas, _Animation(), parent)
        dialog.show()
        self.app.processEvents()
        overlay = dialog._overlay
        self.assertIn(overlay, self.canvas.scene().items())
        sip.delete(parent)
        self.app.processEvents()
        self.assertNotIn(overlay, self.canvas.scene().items())

    def test_paused_frame_is_reprojected_when_map_crs_changes(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.play_button.click()
        dialog.progress_slider.setValue(500)
        source = self.canvas.mapSettings().destinationCrs()
        destination = QgsCoordinateReferenceSystem('EPSG:3857')
        transform = QgsCoordinateTransform(source, destination, QgsProject.instance())
        extent = transform.transformBoundingBox(self.canvas.extent())
        expected = transform.transform(500055., 4700080.)
        self.canvas.setDestinationCrs(destination)
        self.canvas.setExtent(extent)
        self.app.processEvents()
        self.assertEqual(dialog.progress_slider.value(), 500)
        x, y = dialog._overlay._groups[0][0]
        self.assertAlmostEqual(x, expected.x())
        self.assertAlmostEqual(y, expected.y())

    def test_selecting_ramp_and_relief_updates_the_active_view(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.play_button.click()
        dialog.progress_slider.setValue(350)
        heading = dialog._overlay._heading_groups[0][0]
        position = dialog._overlay._groups[0][0]
        self.assertAlmostEqual(heading[0] - position[0], 90.)
        self.assertAlmostEqual(heading[1] - position[1], 40.)
        dialog.palette_combo.setCurrentIndex(1)
        self.assertEqual(dialog._overlay._palette[0], '#F4D6FF')
        dialog.relief_check.setChecked(True)
        self.app.processEvents()
        self.assertFalse(dialog._overlay.isVisible())
        self.assertTrue(dialog._relief.isVisible())
        before = dialog._relief.grab().toImage()
        dialog.progress_slider.setValue(750)
        self.assertNotEqual(dialog._relief.grab().toImage(), before)
        dialog.relief_check.setChecked(False)
        self.assertTrue(dialog._overlay.isVisible())
        self.assertFalse(dialog._relief.isVisible())
        self.assertAlmostEqual(dialog._overlay._groups[0][0][0], 500077.5)

    def test_video_uses_selected_speed_and_restores_paused_playback(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.play_button.click()
        dialog.progress_slider.setValue(370)
        dialog.speed_combo.setCurrentIndex(0)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'flujo.avi'
            images = self._export_sample(dialog, path)
            self.assertEqual(len(images), 6)
            self.assertNotEqual(images[0], images[3])
            self.assertEqual(dialog.progress_slider.value(), 370)
            self.assertFalse(dialog._timer.isActive())
            self.assertIn('guardado', dialog.video_status.text())

    def test_video_records_the_visible_relief(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.relief_check.setChecked(True)
        self.app.processEvents()
        expected = dialog._relief.grab().size()
        if expected.width() > 1280 or expected.height() > 720:
            expected = expected.scaled(1280, 720, Qt.KeepAspectRatio)
        with tempfile.TemporaryDirectory() as temporary:
            images = self._export_sample(dialog, Path(temporary) / 'relieve.avi')
        self.assertEqual(len(images), 3)
        self.assertEqual(images[0].size(), expected)
        self.assertNotEqual(images[0], images[1])

    def test_closing_dialog_retires_unfinished_video(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        dialog.show()
        module = 'caumax_consulta.flow_animation_dialog'
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            path = folder / 'flujo.avi'
            path.write_bytes(b'archivo anterior')
            with patch(f'{module}.QFileDialog.getSaveFileName', return_value=(str(path), '')):
                dialog.video_button.click()
            self.assertIsNotNone(dialog._video_export)
            dialog.dispose()
            self.app.processEvents()
            self.assertEqual(path.read_bytes(), b'archivo anterior')
            self.assertEqual(list(folder.iterdir()), [path])

    def _export_sample(self, dialog, path):
        module = 'caumax_consulta.flow_animation_dialog'
        with patch(f'{module}.QFileDialog.getSaveFileName', return_value=(str(path), '')), \
                patch(f'{module}._PLAYBACK_MS', 125):
            dialog.video_button.click()
            for _ in range(100):
                self.app.processEvents()
                if dialog._video_export is None:
                    break
                QTest.qWait(20)
        self.assertIsNone(dialog._video_export)
        contents = path.read_bytes()
        self.assertEqual(contents[0:4] + contents[8:12], b'RIFFAVI ')
        count = struct.unpack_from('<I', contents, contents.index(b'avih') + 24)[0]
        position = contents.index(b'movi') + 4
        images = []
        for _ in range(count):
            tag, length = struct.unpack_from('<4sI', contents, position)
            self.assertEqual(tag, b'00dc')
            image = QImage.fromData(contents[position + 8:position + 8 + length], 'JPEG')
            self.assertFalse(image.isNull())
            images.append(image)
            position += 8 + length + (length % 2)
        self.assertEqual(contents[position:position + 4], b'idx1')
        return images


if __name__ == '__main__':
    unittest.main()
