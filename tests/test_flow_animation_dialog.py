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

    def frame_with_direction(self, progress, *, density=None):
        if progress >= 1.:
            return (np.empty(0),) * 5
        x = np.array([500010. + 90. * progress, 500020. + 80. * progress])
        y = np.array([4700060. + 40. * progress, 4700070. + 30. * progress])
        return x, y, np.array([1., 1.]), np.array([90., 80.]), np.array([40., 30.])


class _DenseAnimation(_Animation):
    origins = tuple(axis.ravel() for axis in np.meshgrid(
        np.linspace(500020., 500180., 17), np.linspace(4700020., 4700180., 13),
    ))
    cell_count = len(origins[0])

    def frame_with_direction(self, progress, *, density=None):
        if progress >= 1.:
            return (np.empty(0),) * 5
        x, y = self.origins
        if density is not None:
            indexes = np.linspace(0, len(x) - 1, num=round(len(x) * density), dtype=int)
            x, y = x[indexes], y[indexes]
        dx, dy = self.outlet_x - x, self.outlet_y - y
        return x + dx * progress, y + dy * progress, np.ones_like(x), dx, dy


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

    def _paused_dialog(self, data):
        dialog = FlowAnimationDialog(self.canvas, data)
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.play_button.click()
        return dialog

    def _visible_frame(self, dialog):
        self.app.processEvents()
        view = dialog._relief if dialog.relief_check.isChecked() else self.canvas.viewport()
        return view.grab().toImage()

    @staticmethod
    def _use_linear_motion(dialog):
        dialog.auto_settings_check.setChecked(False)
        dialog.start_slow_spin.setValue(1.)

    def test_autoplay_moves_particles_on_the_canvas_and_pause_allows_seek(self):
        original_layers = set(QgsProject.instance().mapLayers())
        dialog = FlowAnimationDialog(self.canvas, _Animation(), max_elevation_m=1320.5)
        self.addCleanup(dialog.dispose)
        self._use_linear_motion(dialog)
        dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('arrow'))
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
        self._use_linear_motion(dialog)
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
        self._use_linear_motion(dialog)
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

    def test_arrow_options_change_the_paused_frame_in_map_and_relief(self):
        dialog = self._paused_dialog(_DenseAnimation())
        dialog.auto_settings_check.setChecked(False)
        dialog.progress_slider.setValue(220)
        for relief in (False, True):
            with self.subTest(relief=relief):
                dialog.relief_check.setChecked(relief)
                dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('arrow'))
                for control in (dialog.density_spin, dialog.arrow_size_spin, dialog.arrow_width_spin,
                                dialog.opacity_spin):
                    with self.subTest(control=control.accessibleName() or control.objectName()):
                        control.setValue(control.minimum())
                        before = self._visible_frame(dialog)
                        control.setValue(control.maximum())
                        self.assertNotEqual(self._visible_frame(dialog), before)
                dialog.outline_check.setChecked(True)
                before = self._visible_frame(dialog)
                dialog.outline_check.setChecked(False)
                self.assertNotEqual(self._visible_frame(dialog), before)
                before = self._visible_frame(dialog)
                dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('dot'))
                self.assertNotEqual(self._visible_frame(dialog), before)
                self.assertEqual(dialog.progress_slider.value(), 220)

    def test_automatic_settings_preserve_manual_choices_until_reset(self):
        data = _DenseAnimation()
        with patch.object(data, 'frame_with_direction', wraps=data.frame_with_direction) as sample:
            dialog = self._paused_dialog(data)
            dialog.settings_button.click()
            self.assertTrue(dialog.auto_settings_check.isChecked())
            self.assertTrue(dialog.auto_settings_check.isVisible())
            controls = (dialog.density_spin, dialog.arrow_size_spin, dialog.arrow_width_spin,
                        dialog.start_slow_spin, dialog.opacity_spin)
            self.assertTrue(all(not control.isEnabled() for control in controls))
            self.assertTrue(dialog.speed_combo.isEnabled())
            dialog.progress_slider.setValue(400)
            self.assertIsNone(sample.call_args.kwargs['density'])
            self.assertAlmostEqual(sample.call_args.args[0], .4 / (1.8 - .8 * .4))

            dialog.auto_settings_check.setChecked(False)
            self.assertTrue(all(control.isEnabled() for control in controls))
            manual_values = (43, 150, 67, 3., 72)
            for control, value in zip(controls, manual_values):
                control.setValue(value)
            dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('dot'))
            dialog.outline_check.setChecked(False)
            dialog.speed_combo.setCurrentIndex(dialog.speed_combo.findData(.5))
            dialog.palette_combo.setCurrentIndex(1)
            self.assertAlmostEqual(sample.call_args.kwargs['density'], .43)
            self.assertAlmostEqual(sample.call_args.args[0], .4 / (3. - 2. * .4))

            dialog.auto_settings_check.setChecked(True)
            self.assertIsNone(sample.call_args.kwargs['density'])
            dialog.auto_settings_check.setChecked(False)
            self.assertEqual(tuple(control.value() for control in controls), manual_values)
            self.assertEqual(dialog.arrow_style_combo.currentData(), 'dot')
            self.assertFalse(dialog.outline_check.isChecked())
            self.assertAlmostEqual(sample.call_args.kwargs['density'], .43)

            dialog.reset_settings_button.click()
            self.assertTrue(dialog.auto_settings_check.isChecked())
            self.assertEqual(tuple(control.value() for control in controls), (100, 100, 100, 1.8, 100))
            self.assertEqual(dialog.arrow_style_combo.currentData(), 'trail')
            self.assertTrue(dialog.outline_check.isChecked())
            self.assertEqual(dialog.speed_combo.currentData(), 1.)
            self.assertEqual(dialog.palette_combo.currentText(), 'Azul')
            self.assertEqual(dialog.progress_slider.value(), 400)
            self.assertIsNone(sample.call_args.kwargs['density'])

    def test_slowest_speed_advances_and_can_be_exported_at_its_full_duration(self):
        dialog = self._paused_dialog(_Animation())
        slow = min(dialog.speed_combo.itemData(index) for index in range(dialog.speed_combo.count()))
        self.assertLess(slow, .5)

        positions = []
        with patch.object(dialog, '_elapsed') as elapsed:
            elapsed.restart.return_value = 2000
            for rate in (1., slow):
                index = dialog.speed_combo.findData(rate)
                self.assertGreaterEqual(index, 0)
                dialog.speed_combo.setCurrentIndex(index)
                dialog.progress_slider.setValue(0)
                dialog._advance()
                positions.append(dialog.progress_slider.value())
        self.assertGreater(positions[0], positions[1])
        self.assertGreater(positions[1], 0)

        from caumax_consulta import flow_animation_dialog as module
        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(module.QFileDialog, 'getSaveFileName',
                             return_value=(str(Path(temporary) / 'lento.avi'), '')), \
                patch.object(module.FlowVideoExport, 'start'):
            dialog._save_video()
            exporter = dialog._video_export
            self.assertIsNotNone(exporter)
            try:
                duration = module._PLAYBACK_MS / (1000 * slow)
                self.assertAlmostEqual(exporter.frame_count / exporter.fps, duration, delta=1 / exporter.fps)
            finally:
                exporter.cancel()
        self.assertEqual(dialog.progress_slider.value(), positions[1])
        self.assertFalse(dialog._timer.isActive())
        with tempfile.TemporaryDirectory() as temporary:
            images = self._export_sample(dialog, Path(temporary) / 'lento.avi', playback_ms=20)
        self.assertGreater(len(images), 2)
        self.assertNotEqual(images[0], images[len(images) // 2])
        self.assertEqual(dialog.progress_slider.value(), positions[1])

    def test_video_uses_selected_speed_and_restores_paused_playback(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.play_button.click()
        dialog.progress_slider.setValue(370)
        dialog.speed_combo.setCurrentIndex(dialog.speed_combo.findData(.5))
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
        dialog.speed_combo.setCurrentIndex(dialog.speed_combo.findData(1.))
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

    def test_video_uses_the_selected_arrow_style_in_map_and_relief(self):
        dialog = self._paused_dialog(_DenseAnimation())
        dialog.auto_settings_check.setChecked(False)
        dialog.density_spin.setValue(dialog.density_spin.maximum())
        dialog.speed_combo.setCurrentIndex(dialog.speed_combo.findData(1.))
        with tempfile.TemporaryDirectory() as temporary:
            for relief in (False, True):
                with self.subTest(relief=relief):
                    dialog.relief_check.setChecked(relief)
                    dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('arrow'))
                    regular = self._export_sample(dialog, Path(temporary) / f'regular-{relief}.avi')
                    dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('dot'))
                    alternative = self._export_sample(dialog, Path(temporary) / f'alternative-{relief}.avi')
                    self.assertEqual(len(regular), len(alternative))
                    self.assertNotEqual(regular[0], alternative[0])
                    self.assertEqual(dialog.arrow_style_combo.currentData(), 'dot')
                    self.assertEqual(dialog.density_spin.value(), dialog.density_spin.maximum())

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

    def _export_sample(self, dialog, path, *, playback_ms=125):
        module = 'caumax_consulta.flow_animation_dialog'
        with patch(f'{module}.QFileDialog.getSaveFileName', return_value=(str(path), '')), \
                patch(f'{module}._PLAYBACK_MS', playback_ms):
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
