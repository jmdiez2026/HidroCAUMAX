"""Verify timer-driven D8 playback and temporary drawing on a real QGIS canvas."""

import math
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

from caumax_consulta import flow_animation_dialog as animation_module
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

    def frame_with_direction(self, progress, *, density=None, concentration=False):
        if progress >= 1.:
            return (np.empty(0),) * 5
        x = np.array([500010. + 90. * progress, 500020. + 80. * progress])
        y = np.array([4700060. + 40. * progress, 4700070. + 30. * progress])
        weights = np.array([.05, 1.]) if concentration else np.ones(2)
        return x, y, weights, np.array([90., 80.]), np.array([40., 30.])

    def farthest_particle(self, progress):
        if progress >= 1.:
            return None
        return 500010. + 90. * progress, 4700060. + 40. * progress, 90., 40.


class _DenseAnimation(_Animation):
    origins = tuple(axis.ravel() for axis in np.meshgrid(
        np.linspace(500020., 500180., 17), np.linspace(4700020., 4700180., 13),
    ))
    cell_count = len(origins[0])

    def frame_with_direction(self, progress, *, density=None, concentration=False):
        if progress >= 1.:
            return (np.empty(0),) * 5
        x, y = self.origins
        if density is not None:
            indexes = np.linspace(0, len(x) - 1, num=round(len(x) * density), dtype=int)
            x, y = x[indexes], y[indexes]
        dx, dy = self.outlet_x - x, self.outlet_y - y
        weights = np.linspace(.05, 1., len(x)) if concentration else np.ones_like(x)
        return x + dx * progress, y + dy * progress, weights, dx, dy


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
        return dialog

    def _visible_frame(self, dialog):
        self.app.processEvents()
        view = dialog._relief if dialog.relief_check.isChecked() else self.canvas.viewport()
        return view.grab().toImage()

    @staticmethod
    def _has_yellow_arrow(image):
        image = image.convertToFormat(QImage.Format_RGB888)
        raw = np.frombuffer(image.constBits().asstring(image.sizeInBytes()), dtype=np.uint8)
        rgb = raw.reshape(image.height(), image.bytesPerLine())[:, :3 * image.width()]
        red, green, blue = rgb.reshape(-1, 3).T
        # MJPEG can shift the stroke's RGB values from its painted #FFEA24.
        return np.any((red >= 215) & (green >= 185) & (blue <= 95))

    @staticmethod
    def _use_linear_motion(dialog):
        dialog.auto_settings_check.setChecked(False)
        dialog.start_slow_spin.setValue(1.)
        dialog.color_by_concentration_check.setChecked(False)

    def assert_default_settings(self, dialog):
        self.assertTrue(dialog.settings_button.isChecked())
        self.assertTrue(dialog.settings_panel.isVisible())
        self.assertTrue(dialog.auto_settings_check.isChecked())
        for check in (dialog.color_by_concentration_check, dialog.relief_check):
            self.assertFalse(check.isChecked(), check.text())
        self.assertTrue(dialog.outline_check.isChecked())
        controls = (dialog.density_spin, dialog.arrow_size_spin, dialog.arrow_width_spin, dialog.opacity_spin)
        self.assertEqual(tuple(control.value() for control in controls), (100, 130, 100, 100))
        self.assertTrue(all(not control.isEnabled() for control in controls))
        self.assertFalse(dialog.manual_controls.isVisible())
        self.assertTrue(dialog.start_slow_spin.isVisible())
        self.assertTrue(dialog.start_slow_spin.isEnabled())
        self.assertEqual(dialog.start_slow_spin.value(), 1.8)
        self.assertTrue(dialog.speed_slider.isEnabled())
        self.assertEqual(dialog._settings.style, 'trail')
        self.assertEqual(dialog.arrow_style_combo.currentData(), 'arrow')
        self.assertEqual(dialog.palette_combo.currentText(), 'Azul')
        self.assertEqual(dialog.speed_value_label.text(), '0,13×')
        self.assertAlmostEqual(dialog.playback_rate(), .13, delta=.0006)

    def test_initial_settings_are_expanded_and_frame_zero_remains_paused(self):
        dialog = self._paused_dialog(_Animation())
        self.assert_default_settings(dialog)
        self.assertFalse(dialog._timer.isActive())
        self.assertEqual(dialog.play_button.text(), 'Reproducir')
        self.assertTrue(any(map(len, dialog._overlay._groups)))
        self.assertFalse(dialog.phase_label.isVisible())
        QTest.qWait(120)
        self.assertEqual(dialog.progress_slider.value(), 0)
        self.assertEqual(dialog.progress_label.text(), '0 % · 0/720')

    def test_playback_button_turns_red_only_while_playing_and_controls_remain_compact(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        play = dialog.play_button
        ready_style = play.styleSheet()
        red = QColor('#b91c1c').rgb()

        def middle_row():
            image = play.grab().toImage()
            return {image.pixel(x, image.height() // 2) for x in range(image.width())}

        dialog.show()
        self.app.processEvents()
        self.assertEqual(play.text(), 'Reproducir')
        self.assertNotIn(red, middle_row())
        frame_buttons = (dialog.start_button, dialog.back_frame_button,
                         dialog.forward_frame_button, dialog.end_button)
        self.assertEqual({button.height() for button in frame_buttons}, {play.height()})
        for button in (dialog.reset_settings_button, dialog.video_button, dialog.close_button):
            self.assertTrue(button.isVisible(), button.text())
            self.assertLessEqual(button.height(), play.height() + 2, button.text())

        play.click()
        self.assertTrue(dialog._timer.isActive())
        self.assertEqual(play.text(), 'Pausar')
        self.assertIn(red, middle_row())
        play.click()
        self.assertFalse(dialog._timer.isActive())
        self.assertEqual(play.text(), 'Reproducir')
        self.assertEqual(play.styleSheet(), ready_style)
        self.assertNotIn(red, middle_row())
        play.click()
        self.assertTrue(dialog._timer.isActive())
        self.assertEqual(play.text(), 'Pausar')
        self.assertIn(red, middle_row())

    def test_play_moves_particles_on_the_canvas_and_pause_allows_seek(self):
        original_layers = set(QgsProject.instance().mapLayers())
        dialog = FlowAnimationDialog(self.canvas, _Animation(), max_elevation_m=1320.5)
        self.addCleanup(dialog.dispose)
        self._use_linear_motion(dialog)
        dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('arrow'))
        dialog.set_playback_rate(1.)
        dialog.show()
        self.app.processEvents()
        self.assertIn('Aportes a cota ≤ 1320,50 m', [label.text() for label in dialog.findChildren(QLabel)])
        overlay = dialog._overlay
        self.assertIn(overlay, self.canvas.scene().items())
        start = overlay._groups[0][0]
        dialog.play_button.click()
        QTest.qWait(170)
        self.assertGreater(dialog.progress_slider.value(), 0)
        self.assertGreater(overlay._groups[0][0][0], start[0])
        dialog.play_button.click()
        position = dialog.progress_slider.value()
        QTest.qWait(90)
        self.assertEqual(dialog.progress_slider.value(), position)
        dialog.progress_slider.sliderPressed.emit()
        dialog.progress_slider.setValue(500)
        dialog.progress_slider.sliderReleased.emit()
        self.assertFalse(dialog._timer.isActive())
        self.assertTrue(dialog.progress_label.text().startswith('50 %'))
        self.assertAlmostEqual(overlay._groups[0][0][0], 500055.)
        point = self.canvas.mapSettings().mapToPixel().transform(*overlay._groups[0][1])
        image = self.canvas.viewport().grab().toImage()
        ratio = image.devicePixelRatio()
        x, y = round(point.x() * ratio), round(point.y() * ratio)
        self.assertIn(QColor('#64DFFF'), [
            image.pixelColor(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
        ])
        dialog.play_button.click()
        dialog.progress_slider.sliderPressed.emit()
        self.assertFalse(dialog._timer.isActive())
        dialog.progress_slider.setValue(700)
        dialog.progress_slider.sliderReleased.emit()
        self.assertTrue(dialog._timer.isActive())
        dialog.progress_slider.setValue(1000)
        self.assertFalse(dialog._timer.isActive())
        self.assertFalse(any(map(len, overlay._groups)))
        self.assertIsNone(overlay._highlight)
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

    def test_logarithmic_speed_slider_has_continuous_positions_and_full_range(self):
        dialog = self._paused_dialog(_Animation())
        slider = dialog.speed_slider
        slider.setValue(slider.minimum())
        self.assertAlmostEqual(dialog.playback_rate(), .01, places=7)
        slider.setValue((slider.minimum() + slider.maximum()) // 2)
        self.assertAlmostEqual(dialog.playback_rate(), .2, delta=.005)
        slider.setValue(slider.maximum())
        self.assertAlmostEqual(dialog.playback_rate(), 4., places=7)
        dialog.set_playback_rate(.23)
        first_tick = slider.value()
        self.assertAlmostEqual(dialog.playback_rate(), .23, delta=.005)
        dialog.set_playback_rate(.24)
        self.assertGreater(slider.value(), first_tick)
        self.assertAlmostEqual(dialog.playback_rate(), .24, delta=.005)

    def test_transport_pauses_and_steps_independently_of_playback_speed(self):
        dialog = self._paused_dialog(_Animation())
        slider = dialog.progress_slider
        last_tick = slider.maximum()
        last_frame = round(24 * animation_module._PLAYBACK_MS / 1000)
        frame_ticks = last_tick / last_frame
        dialog.set_playback_rate(.01)
        slider.setValue(400)
        dialog.play_button.click()
        dialog.start_button.click()
        self.assertEqual(slider.value(), 0)
        self.assertFalse(dialog._timer.isActive())
        dialog.back_frame_button.click()
        self.assertEqual(slider.value(), 0)

        dialog.play_button.click()
        for _ in range(6):
            dialog.forward_frame_button.click()
        self.assertEqual(slider.value(), round(6 * frame_ticks))
        self.assertIn(f'6/{last_frame}', dialog.progress_label.text())
        self.assertFalse(dialog._timer.isActive())
        dialog.set_playback_rate(4.)
        dialog.back_frame_button.click()
        self.assertEqual(slider.value(), round(5 * frame_ticks))

        dialog.play_button.click()
        dialog.end_button.click()
        self.assertEqual(slider.value(), last_tick)
        self.assertFalse(dialog._timer.isActive())
        dialog.forward_frame_button.click()
        self.assertEqual(slider.value(), last_tick)
        dialog.back_frame_button.click()
        self.assertEqual(slider.value(), round(last_tick - frame_ticks))
        dialog.end_button.click()
        dialog.play_button.click()
        self.assertEqual(slider.value(), 0)
        self.assertTrue(dialog._timer.isActive())

    def test_zoom_controls_center_the_map_and_frame_the_basin_in_the_canvas_crs(self):
        data = _Animation()
        data.map_extent = (499950., 4699950., 500250., 4700250.)
        dialog = self._paused_dialog(data)
        original = self.canvas.extent()
        dialog.zoom_in_button.click()
        self.app.processEvents()
        zoomed = self.canvas.extent()
        self.assertFalse(dialog._timer.isActive())
        self.assertEqual(dialog.progress_slider.value(), 0)
        self.assertLess(zoomed.width(), original.width())
        self.assertAlmostEqual(zoomed.center().x(), original.center().x(), places=5)
        self.assertAlmostEqual(zoomed.center().y(), original.center().y(), places=5)
        dialog.zoom_out_button.click()
        self.app.processEvents()
        self.assertGreater(self.canvas.extent().width(), zoomed.width())

        source = self.canvas.mapSettings().destinationCrs()
        destination = QgsCoordinateReferenceSystem('EPSG:3857')
        transform = QgsCoordinateTransform(source, destination, QgsProject.instance())
        expected = transform.transformBoundingBox(QgsRectangle(*data.map_extent))
        self.canvas.setDestinationCrs(destination)
        self.canvas.setExtent(QgsRectangle(-10000., -10000., 10000., 10000.))
        dialog.reset_view_button.click()
        self.app.processEvents()
        fitted = self.canvas.extent()
        self.assertTrue(fitted.contains(expected))
        self.assertLess(fitted.width(), 2 * expected.width())

    def test_open_frames_map_once_and_matches_zoom_button_height(self):
        self.canvas.setExtent(QgsRectangle(0., 0., 1000., 1000.))
        self.canvas.setRotation(12.)
        data = _Animation()
        data.map_extent = (499950., 4699950., 500250., 4700250.)
        crs = self.canvas.mapSettings().destinationCrs()
        dialog = self._paused_dialog(data)
        fitted = self.canvas.extent()
        self.assertTrue(fitted.contains(QgsRectangle(*data.map_extent)))
        self.assertEqual(self.canvas.rotation(), 12.)
        self.assertEqual(self.canvas.mapSettings().destinationCrs(), crs)
        self.assertEqual(dialog.reset_view_button.height(), dialog.zoom_in_button.height())
        self.assertEqual(dialog.reset_view_button.height(), dialog.zoom_out_button.height())
        dialog.zoom_in_button.click()
        zoomed = self.canvas.extent()
        dialog.hide()
        dialog.show()
        QTest.qWait(150)
        self.assertEqual(self.canvas.extent(), zoomed)

    def test_relief_zoom_controls_restore_camera_without_changing_map_extent(self):
        dialog = self._paused_dialog(_DenseAnimation())
        dialog.relief_check.setChecked(True)
        dialog.progress_slider.setValue(250)
        initial = self._visible_frame(dialog)
        extent = self.canvas.extent()
        dialog.zoom_in_button.click()
        zoomed = self._visible_frame(dialog)
        self.assertNotEqual(zoomed, initial)
        dialog.zoom_out_button.click()
        self.assertNotEqual(self._visible_frame(dialog), zoomed)
        dialog.reset_view_button.click()
        self.assertEqual(self._visible_frame(dialog), initial)
        self.assertEqual(self.canvas.extent(), extent)

    def test_color_by_concentration_repaints_each_view_at_the_same_position(self):
        data = _DenseAnimation()
        with patch.object(data, 'frame_with_direction', wraps=data.frame_with_direction) as sample:
            dialog = self._paused_dialog(data)
            self.assertFalse(dialog.color_by_concentration_check.isChecked())
            dialog.progress_slider.setValue(250)
            for relief in (False, True):
                with self.subTest(relief=relief):
                    dialog.relief_check.setChecked(relief)
                    dialog.color_by_concentration_check.setChecked(True)
                    colored = self._visible_frame(dialog)
                    position = sample.call_args.args[0]
                    self.assertTrue(sample.call_args.kwargs['concentration'])
                    dialog.color_by_concentration_check.setChecked(False)
                    self.assertNotEqual(self._visible_frame(dialog), colored)
                    self.assertFalse(sample.call_args.kwargs.get('concentration', False))
                    self.assertEqual(sample.call_args.args[0], position)
                    self.assertEqual(dialog.progress_slider.value(), 250)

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
            controls = (dialog.density_spin, dialog.arrow_size_spin, dialog.arrow_width_spin,
                        dialog.start_slow_spin, dialog.opacity_spin)
            dialog.auto_settings_check.setChecked(True)
            self.assertTrue(all(not control.isEnabled() for control in controls
                                if control is not dialog.start_slow_spin))
            self.assertTrue(dialog.speed_slider.isEnabled())
            dialog.progress_slider.setValue(400)
            self.assertEqual(sample.call_args.kwargs['density'], dialog._settings.density)
            self.assertAlmostEqual(sample.call_args.args[0], .4 / (1.8 - .8 * .4))

            dialog.auto_settings_check.setChecked(False)
            self.assertTrue(all(control.isEnabled() for control in controls))
            manual_values = (43, 150, 67, 3., 72)
            for control, value in zip(controls, manual_values):
                control.setValue(value)
            dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('dot'))
            dialog.outline_check.setChecked(False)
            dialog.set_playback_rate(.5)
            dialog.palette_combo.setCurrentIndex(1)
            self.assertAlmostEqual(sample.call_args.kwargs['density'], .43)
            self.assertAlmostEqual(sample.call_args.args[0], .4 / (3. - 2. * .4))

            dialog.auto_settings_check.setChecked(True)
            self.assertEqual(sample.call_args.kwargs['density'], dialog._settings.density)
            self.assertAlmostEqual(dialog.playback_rate(), .5, delta=.002)
            dialog.auto_settings_check.setChecked(False)
            self.assertEqual(tuple(control.value() for control in controls), manual_values)
            self.assertEqual(dialog.arrow_style_combo.currentData(), 'dot')
            self.assertFalse(dialog.outline_check.isChecked())
            self.assertAlmostEqual(sample.call_args.kwargs['density'], .43)
            self.assertEqual(dialog._overlay.spacing, 0.)

            dialog.color_by_concentration_check.setChecked(True)
            dialog.relief_check.setChecked(True)
            dialog.reset_settings_button.click()
            self.assert_default_settings(dialog)
            self.assertEqual(dialog.progress_slider.value(), 400)
            self.assertFalse(dialog._timer.isActive())
            self.assertEqual(sample.call_args.kwargs['density'], dialog._settings.density)

    def test_automatic_view_scales_trajectory_budget_without_resetting_progress(self):
        data = _DenseAnimation()
        data.origins = tuple(axis.ravel() for axis in np.meshgrid(
            np.linspace(500020., 500180., 61), np.linspace(4700020., 4700180., 43),
        ))
        data.cell_count = len(data.origins[0])
        dialog = self._paused_dialog(data)
        dialog.set_playback_rate(.5)
        dialog.progress_slider.setValue(250)
        density = dialog._settings.density
        self.assertLess(density, .3)
        self.assertGreaterEqual(dialog._overlay.spacing, 16.)
        dialog.zoom_in_button.click()
        QTest.qWait(170)
        self.assertGreater(dialog._settings.density, density)
        self.assertEqual(dialog.progress_slider.value(), 250)
        self.assertAlmostEqual(dialog.playback_rate(), .5, delta=.002)
        self.assertFalse(dialog._timer.isActive())

    def test_channel_phase_pacing_is_configurable_and_preserves_playback_duration(self):
        data = _Animation()
        data.channel_entry_progress = .45
        dialog = self._paused_dialog(data)
        dialog.set_playback_rate(.5)
        self.assertEqual(dialog.phase_label.text(), 'Fase de ladera')
        initial_rate = dialog.playback_rate()
        pace = dialog._settings.routed_progress
        times = np.linspace(0., 1., 1001)
        routed = np.array([pace(time) for time in times])
        self.assertEqual((routed[0], routed[-1]), (0., 1.))
        velocities = np.diff(routed) * 1000.
        self.assertTrue(np.all(velocities > 0.))
        self.assertTrue(np.all(np.diff(velocities) >= -1e-8))
        self.assertLess(float(np.max(np.diff(velocities))), .01)
        self.assertLess(pace(.20), .20)
        self.assertGreater((1. - pace(.90)) / .10, 1.)
        self.assertGreater(times[np.flatnonzero(routed >= .45)[0]], .45)
        dialog.progress_slider.setValue(780)
        self.assertEqual(dialog.phase_label.text(), 'Fase de cauces')
        dialog.start_slow_spin.setValue(1.)
        self.assertEqual(dialog.playback_rate(), initial_rate)
        self.assertEqual(dialog.progress_slider.value(), 780)
        self.assertEqual(dialog._settings.routed_progress(.20), .20)

    def test_longest_route_keeps_a_yellow_arrow_even_in_point_mode(self):
        dialog = self._paused_dialog(_Animation())
        self._use_linear_motion(dialog)
        dialog.arrow_style_combo.setCurrentIndex(dialog.arrow_style_combo.findData('dot'))
        dialog.density_spin.setValue(20)
        dialog.palette_combo.setCurrentIndex(1)
        dialog.progress_slider.setValue(350)
        projection = self.canvas.mapSettings().mapToPixel()
        tip, ahead = (projection.transform(*point) for point in dialog._overlay._highlight)
        dx, dy = ahead.x() - tip.x(), ahead.y() - tip.y()
        distance = math.hypot(dx, dy)
        # A pixel behind the single-size arrow still lies on the double-size yellow shaft.
        x, y = tip.x() - 15. * dx / distance, tip.y() - 15. * dy / distance
        image = self._visible_frame(dialog)
        ratio = image.devicePixelRatio()
        x, y = round(x * ratio), round(y * ratio)
        self.assertIn(QColor('#FFEA24'), [
            image.pixelColor(x + off_x, y + off_y)
            for off_x in (-1, 0, 1) for off_y in (-1, 0, 1)
        ])
        dialog.progress_slider.setValue(1000)
        self.assertIsNone(dialog._overlay._highlight)

    def test_slowest_speed_advances_and_can_be_exported_at_its_full_duration(self):
        dialog = self._paused_dialog(_Animation())
        dialog.speed_slider.setValue(dialog.speed_slider.minimum())
        slow = dialog.playback_rate()
        self.assertAlmostEqual(slow, .01, places=7)

        positions = []
        with patch.object(dialog, '_elapsed') as elapsed:
            elapsed.restart.return_value = 3000
            for rate in (1., slow):
                dialog.set_playback_rate(rate)
                dialog.progress_slider.setValue(0)
                dialog._advance()
                positions.append(dialog.progress_slider.value())
        self.assertGreater(positions[0], positions[1])
        self.assertGreater(positions[1], 0)

        with tempfile.TemporaryDirectory() as temporary, \
                patch.object(animation_module.QFileDialog, 'getSaveFileName',
                             return_value=(str(Path(temporary) / 'lento.avi'), '')), \
                patch.object(animation_module.FlowVideoExport, 'start'):
            dialog._save_video()
            exporter = dialog._video_export
            self.assertIsNotNone(exporter)
            try:
                duration = animation_module._PLAYBACK_MS / (1000 * slow)
                self.assertAlmostEqual(exporter.frame_count / exporter.fps, duration, delta=1 / exporter.fps)
            finally:
                exporter.cancel()
        self.assertEqual(dialog.progress_slider.value(), positions[1])
        self.assertFalse(dialog._timer.isActive())
        with tempfile.TemporaryDirectory() as temporary:
            images = self._export_sample(dialog, Path(temporary) / 'lento.avi', playback_ms=5)
        self.assertGreater(len(images), 2)
        self.assertNotEqual(images[0], images[len(images) // 2])
        self.assertEqual(dialog.progress_slider.value(), positions[1])

    def test_video_uses_selected_speed_and_restores_paused_playback(self):
        dialog = self._paused_dialog(_Animation())
        dialog.progress_slider.setValue(370)
        dialog.set_playback_rate(.5)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'flujo.avi'
            images = self._export_sample(dialog, path)
            self.assertEqual(len(images), 6)
            self.assertNotEqual(images[0], images[3])
            self.assertTrue(self._has_yellow_arrow(images[0]))
            self.assertFalse(self._has_yellow_arrow(images[-1]))
            self.assertEqual(dialog.progress_slider.value(), 370)
            self.assertFalse(dialog._timer.isActive())
            self.assertIn('guardado', dialog.video_status.text())

    def test_video_records_the_visible_relief(self):
        dialog = FlowAnimationDialog(self.canvas, _Animation())
        self.addCleanup(dialog.dispose)
        dialog.show()
        dialog.set_playback_rate(1.)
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
        self.assertTrue(self._has_yellow_arrow(images[0]))
        self.assertFalse(self._has_yellow_arrow(images[-1]))

    def test_video_uses_the_selected_arrow_style_in_map_and_relief(self):
        dialog = self._paused_dialog(_DenseAnimation())
        dialog.auto_settings_check.setChecked(False)
        dialog.density_spin.setValue(dialog.density_spin.maximum())
        dialog.set_playback_rate(1.)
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

    def test_video_respects_color_by_concentration(self):
        dialog = self._paused_dialog(_DenseAnimation())
        dialog.progress_slider.setValue(250)
        dialog.set_playback_rate(1.)
        with tempfile.TemporaryDirectory() as temporary:
            dialog.color_by_concentration_check.setChecked(True)
            concentration = self._export_sample(dialog, Path(temporary) / 'concentracion.avi')
            dialog.color_by_concentration_check.setChecked(False)
            uniform = self._export_sample(dialog, Path(temporary) / 'uniforme.avi')
        self.assertEqual(len(concentration), len(uniform))
        self.assertNotEqual(concentration[0], uniform[0])
        self.assertFalse(dialog.color_by_concentration_check.isChecked())
        self.assertEqual(dialog.progress_slider.value(), 250)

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
