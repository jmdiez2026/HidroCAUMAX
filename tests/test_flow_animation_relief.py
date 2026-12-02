"""Verify that the animated relief uses the MDT heights and paints real frames."""

import unittest
from unittest.mock import Mock

import numpy as np

from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QMouseEvent, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsApplication

from caumax_consulta.flow_animation_relief import FlowAnimationRelief


def color_pixels(image, color):
    rgb = image.convertToFormat(QImage.Format_RGB32)
    size = rgb.sizeInBytes()
    buffer = rgb.constBits().asstring(size)
    pixels = np.frombuffer(buffer, dtype=np.uint32).reshape(rgb.height(), -1)
    rows, cols = np.nonzero(pixels[:, :rgb.width()] == QColor(color).rgb())
    return np.column_stack((cols, rows))


class FlowAnimationReliefTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def make_view(self, terrain, outlet):
        relief = FlowAnimationRelief(terrain, outlet)
        relief.resize(476, 268)
        relief.show()
        self.addCleanup(relief.close)
        self.app.processEvents()
        return relief

    def test_perspective_animates_arrows_over_the_cached_terrain(self):
        east = np.arange(500000., 500600., 100.)
        north = np.arange(4700600., 4700000., -100.)
        elevations = np.array([
            [np.nan, 1460, 1435, 1475, 1450, np.nan],
            [1520, 1420, 1395, 1426, 1380, 1450],
            [1480, 1375, 1320, 1380, 1360, 1410],
            [1425, 1350, 1300, 1350, 1320, 1395],
            [1450, 1310, 1280, 1330, 1310, 1345],
            [np.nan, 1295, 1255, 1300, 1290, np.nan],
        ])
        relief = self.make_view((east, north, elevations), (east[2], north[-1]))
        initial = relief.grab().toImage()
        terrain = relief._cache
        self.assertGreater(len(relief._faces), 25)
        self.assertEqual(relief._sample_height(east[[2]], north[[2]]).item(), 1320.)
        high, low = relief._coordinates(
            np.asarray([east[2], east[2]]), np.asarray([north[2], north[2]]), np.asarray([1450., 1300.])
        )
        self.assertLess(relief._project(np.array([high]))[0][0, 1],
                        relief._project(np.array([low]))[0][0, 1])
        relief.set_palette(('#fdf4d5', '#efa34c', '#f34c69', '#be42b8'))
        relief.set_frame(east[1:3], north[1:3], np.array([3., 9.]), dx=[100., 0.], dy=[0., -100.])
        first_frame = relief.grab().toImage()
        self.assertNotEqual(first_frame, initial)
        self.assertIs(relief._cache, terrain)
        relief.set_frame(east[1:3] + 45, north[1:3] - 25, [3., 9.], dx=[100., 0.], dy=[0., -100.])
        second_frame = relief.grab().toImage()
        self.assertNotEqual(second_frame, first_frame)
        self.assertIs(relief._cache, terrain)
        pixels = {second_frame.pixelColor(x, y).name()
                  for y in range(0, second_frame.height(), 2) for x in range(0, second_frame.width(), 2)}
        self.assertTrue({'#efa34c', '#be42b8'} & pixels)

        start = QPoint(120, 110)
        target = QPoint(175, 136)
        QTest.mousePress(relief, Qt.LeftButton, pos=start)
        movement = QMouseEvent(QEvent.MouseMove, QPointF(target), Qt.NoButton,
                               Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(relief, movement)
        QTest.mouseRelease(relief, Qt.LeftButton, pos=target)
        self.assertNotEqual(relief.grab().toImage(), second_frame)
        self.assertIsNot(relief._cache, terrain)
        relief.zoom_in()
        relief.reset_view()
        self.assertEqual(relief.grab().toImage(), second_frame)

    def test_zoom_controls_share_the_mouse_wheel_scale_and_limits(self):
        axes = np.arange(0., 500., 100.)
        heights = 1000. + np.add.outer(axes * .2, axes * .1)
        relief = self.make_view((axes, axes[::-1], heights), (axes[-1], 0.))
        initial = relief.grab().toImage()

        relief.zoom_in()
        closer = relief.grab().toImage()
        self.assertNotEqual(closer, initial)
        relief.zoom_out()
        self.assertEqual(relief.grab().toImage(), initial)

        pos = QPoint(120, 110)
        wheel = QWheelEvent(QPointF(pos), QPointF(relief.mapToGlobal(pos)), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        self.app.sendEvent(relief, wheel)
        self.assertTrue(wheel.isAccepted())
        self.assertEqual(relief.grab().toImage(), closer)

        for _ in range(30):
            relief.zoom_in()
        self.assertEqual(relief._zoom, 4.)
        for _ in range(30):
            relief.zoom_out()
        self.assertEqual(relief._zoom, .55)
        relief.reset_view()
        self.assertEqual(relief.grab().toImage(), initial)

    def test_single_cell_still_shows_its_exit(self):
        relief = self.make_view((np.array([500000.]), np.array([4700000.]), np.array([[1525.]])),
                                (500000., 4700000.))
        relief.set_frame([500000.], [4700000.], [1.], dx=[0.], dy=[0.])
        image = relief.grab().toImage()
        self.assertFalse(image.isNull())
        self.assertIn(QColor('#603291'), [
            image.pixelColor(round(relief.width() * image.devicePixelRatio() / 2) + dx,
                             round(relief.height() * image.devicePixelRatio() / 2) + dy)
            for dx in range(-18, 19) for dy in range(-18, 19)
        ])

    def test_arrow_length_width_styles_and_opacity_change_the_rendered_frame(self):
        axes = np.arange(0., 500., 100.)
        heights = 1000. + np.add.outer(axes * .2, axes * .1)
        relief = self.make_view((axes, axes[::-1], heights), (axes[-1], 0.))
        terrain = relief._cache
        background = relief.grab().toImage()
        relief.set_frame([200.], [200.], [9.], dx=[100.], dy=[0.])
        midpoint, heading = relief._screen(relief._project(
            np.vstack((relief._particles, relief._headings)))[0]) * background.devicePixelRatio()
        direction = (heading - midpoint) / np.linalg.norm(heading - midpoint)

        def extent(image, axis):
            x0, y0 = np.round(midpoint).astype(int)
            radius = round(60 * image.devicePixelRatio())
            pixels = np.asarray([
                (x, y) for y in range(max(0, y0 - radius), min(image.height(), y0 + radius))
                for x in range(max(0, x0 - radius), min(image.width(), x0 + radius))
                if image.pixel(x, y) != background.pixel(x, y)
            ])
            return (pixels - midpoint) @ axis

        default = relief.grab().toImage()
        relief.set_arrow_style(size_scale=2.)
        longer = relief.grab().toImage()
        self.assertGreater(np.ptp(extent(longer, direction)),
                           np.ptp(extent(default, direction)) + 5.)
        relief.set_arrow_style(width_scale=2.5)
        thicker = relief.grab().toImage()
        normal = (-direction[1], direction[0])
        self.assertGreater(np.ptp(extent(thicker, normal)), np.ptp(extent(default, normal)))
        self.assertNotEqual(thicker, longer)

        relief.set_arrow_style(style='dot')
        dot = relief.grab().toImage()
        relief.set_direction_arrows(False)
        relief.set_arrow_style()
        self.assertEqual(relief.grab().toImage(), dot)
        relief.set_direction_arrows(True)
        relief.set_arrow_style(style='trail')
        trail = relief.grab().toImage()
        self.assertLess(extent(trail, direction).min(), extent(default, direction).min())
        self.assertNotEqual(trail, dot)

        relief.set_symbol_visibility(.5)
        dim = relief.grab().toImage()
        self.assertNotEqual(dim, trail)
        self.assertNotEqual(dim, background)
        relief.set_symbol_visibility(1., False)
        self.assertNotEqual(relief.grab().toImage(), trail)
        relief.set_symbol_visibility(0.)
        self.assertEqual(relief.grab().toImage(), background)
        relief.set_arrow_style()
        relief.set_symbol_visibility()
        self.assertEqual(relief.grab().toImage(), default)
        self.assertIs(relief._cache, terrain)

    def test_longest_route_highlight_is_double_the_standard_arrow_above_other_marks(self):
        axes = np.arange(0., 500., 100.)
        heights = 1000. + np.add.outer(axes * .2, axes * .1)
        relief = self.make_view((axes, axes[::-1], heights), (axes[-1], 0.))
        backdrop = relief.grab().toImage()
        relief.set_frame([200.], [200.], [1.], dx=[100.], dy=[0.])
        relief.set_highlighted_particle((200., 200., 100., 0.))

        standard = Mock()
        screen = relief._screen(relief._project(relief._particles)[0])
        relief._draw_headings(standard, screen, np.array([0]))
        highlight = Mock()
        relief._draw_highlighted_particle(highlight)
        for ordinary, large in zip(standard.drawLines.call_args.args[0],
                                   highlight.drawLines.call_args.args[0]):
            self.assertAlmostEqual(large.length(), 2. * ordinary.length())
        ordinary_pen = standard.setPen.call_args.args[0]
        large_pen = highlight.setPen.call_args.args[0]
        self.assertAlmostEqual(large_pen.widthF(), 2. * ordinary_pen.widthF())
        self.assertEqual(large_pen.color(), QColor('#FFEA24'))
        self.assertEqual(highlight.setPen.call_args_list[0].args[0].color(), QColor('#17130B'))

        arrow = relief.grab().toImage()
        yellow = color_pixels(arrow, '#FFEA24')
        self.assertGreater(len(yellow), 0)
        self.assertGreater(len(color_pixels(arrow, '#17130B')), 0)
        relief.set_palette(('#ff82d9', '#fb59b1', '#a53888', '#752c6c'))
        for style in ('dot', 'trail'):
            with self.subTest(style=style):
                relief.set_arrow_style(style=style)
                np.testing.assert_array_equal(color_pixels(relief.grab().toImage(), '#FFEA24'), yellow)

        relief.set_frame([], [], [], dx=[], dy=[])
        relief.set_symbol_visibility(1., False)
        unoutlined = relief.grab().toImage()
        np.testing.assert_array_equal(color_pixels(unoutlined, '#FFEA24'), yellow)
        self.assertEqual(len(color_pixels(unoutlined, '#17130B')), 0)
        relief.set_symbol_visibility(.25, False)
        dim = relief.grab().toImage()
        self.assertNotEqual(dim, unoutlined)
        self.assertNotEqual(dim, backdrop)

    def test_longest_route_highlight_moves_with_the_particle_and_camera_then_clears(self):
        axes = np.arange(0., 500., 100.)
        heights = 1000. + np.add.outer(axes * .2, axes * .1)
        relief = self.make_view((axes, axes[::-1], heights), (axes[-1], 0.))
        backdrop = relief.grab().toImage()
        relief.set_highlighted_particle((100., 250., 100., 0.))
        first = color_pixels(relief.grab().toImage(), '#FFEA24')
        relief.set_highlighted_particle((135., 250., 100., 0.))
        second = color_pixels(relief.grab().toImage(), '#FFEA24')
        self.assertGreater(np.linalg.norm(first.mean(axis=0) - second.mean(axis=0)), 4.)

        start, target = QPoint(120, 110), QPoint(175, 136)
        QTest.mousePress(relief, Qt.LeftButton, pos=start)
        movement = QMouseEvent(QEvent.MouseMove, QPointF(target), Qt.NoButton,
                               Qt.LeftButton, Qt.NoModifier)
        self.app.sendEvent(relief, movement)
        QTest.mouseRelease(relief, Qt.LeftButton, pos=target)
        rotated = color_pixels(relief.grab().toImage(), '#FFEA24')
        self.assertGreater(np.linalg.norm(rotated.mean(axis=0) - second.mean(axis=0)), 4.)
        relief.zoom_in()
        zoomed = color_pixels(relief.grab().toImage(), '#FFEA24')
        self.assertGreater(np.linalg.norm(zoomed.mean(axis=0) - rotated.mean(axis=0)), 4.)
        relief.reset_view()
        np.testing.assert_array_equal(color_pixels(relief.grab().toImage(), '#FFEA24'), second)

        for missing in (None, (np.nan, 250., 100., 0.), (100., 250., None, 0.)):
            with self.subTest(missing=missing):
                relief.set_highlighted_particle((135., 250., 100., 0.))
                relief.set_highlighted_particle(missing)
                self.assertEqual(relief.grab().toImage(), backdrop)
