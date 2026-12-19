"""Pruebas de pintura e interacción Qt con imágenes de colores conocidos."""
import unittest

from qgis.PyQt.QtCore import QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QMouseEvent, QPainterPath, QWheelEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QToolButton
from qgis.core import QgsApplication

from caumax_consulta.satellite_compare import SatelliteCompare
from caumax_consulta.satellite_output import DELTA, INDEX, WATER


def _image(color, width=600, height=300):
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(QColor(color))
    return image


class SatelliteCompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.widget = SatelliteCompare()
        self.widget.resize(600, 260)
        self.widget.show()
        self.addCleanup(self.widget.deleteLater)
        self.addCleanup(self.widget.close)
        self.app.processEvents()
        self.view = self.widget._viewer
        self.buttons = {button.text(): button for button in self.widget.findChildren(QToolButton)}
        self.first = _image('#154b48')
        self.second = _image('#e5b66e')
        self.diff = _image('#5f6298')

    def pair(self, difference=None):
        self.widget.set_images(self.first, self.second, '20/06/2022', '18/06/2025', difference)
        self.app.processEvents()

    def color(self, x, y=0.5):
        snapshot = self.view.grab().toImage()
        return snapshot.pixelColor(int(snapshot.width() * x), int(snapshot.height() * y)).name()

    def test_empty_one_date_either_slot_and_clear(self):
        empty = self.view.grab().toImage()
        self.assertTrue(all(not b.isEnabled() for b in self.buttons.values()))
        self.widget.set_images(self.first, None, '20/06/2022', '', self.diff)
        self.assertTrue(self.buttons['Escenario A'].isChecked())
        self.assertFalse(self.buttons['Escenario B'].isEnabled())
        self.assertFalse(self.buttons['Lado a lado'].isEnabled())
        self.assertFalse(self.buttons['Diferencia'].isVisible())
        self.assertEqual(self.color(.5), '#154b48')
        self.widget.set_images(QImage(), self.second, '', '18/06/2025')
        self.assertTrue(self.buttons['Escenario B'].isChecked())
        self.assertEqual(self.color(.5), '#e5b66e')
        self.pair()
        self.assertTrue(self.buttons['Cortina'].isChecked())
        self.widget.clear()
        self.app.processEvents()
        self.assertTrue(all(not b.isEnabled() and not b.isChecked() for b in self.buttons.values()))
        self.assertEqual(self.view.grab().toImage(), empty)
        self.assertFalse(self.view._cache)
        self.assertFalse(self.view.images)

    def test_wheel_keeps_pointer_fixed_and_zoom_is_shared_until_reset(self):
        self.pair(self.diff)
        self.buttons['Escenario A'].click()
        view = self.view
        frame = view._frame()
        point = QPoint(int(frame.width() * .68), frame.center().y())

        def position():
            target = view._target('a', frame)
            return (point.x() - target.x()) / target.width()

        before = position()
        event = QWheelEvent(QPointF(point), QPointF(view.mapToGlobal(point)), QPoint(), QPoint(0, 120),
                            Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        self.app.sendEvent(view, event)
        self.assertTrue(event.isAccepted())
        self.assertGreater(view.zoom, 1)
        self.assertAlmostEqual(position(), before, delta=.002)
        center, zoom = view._center, view.zoom
        for mode in ('Cortina', 'Lado a lado', 'Escenario B', 'Diferencia', 'Escenario A'):
            self.buttons[mode].click()
            self.assertEqual((view._center, view.zoom), (center, zoom))
        self.buttons['Ajustar'].click()
        self.assertEqual(view.zoom, 1.)
        self.assertEqual(view._center, QPointF(.5, .5))
        self.assertFalse(self.buttons['−'].isEnabled())
        self.buttons['+'].click()
        self.buttons['−'].click()
        self.assertEqual(view.zoom, 1.)
        QTest.keyClick(view, Qt.Key_Plus)
        self.assertGreater(view.zoom, 1.)
        QTest.keyClick(view, Qt.Key_0)
        self.assertEqual(view.zoom, 1.)

    def test_pan_both_panes_clips_each_to_its_own_frame_and_bounds_cache(self):
        self.pair(self.diff)
        self.buttons['Lado a lado'].click()
        view = self.view
        for _ in range(15):
            self.buttons['+'].click()
        self.assertEqual(view.zoom, view.MAX_ZOOM)
        self.assertFalse(self.buttons['+'].isEnabled())
        left, right = view._panes()
        start = right.center()
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        QTest.mouseRelease(view, Qt.LeftButton, pos=start + QPoint(40, 25))
        self.assertLess(view._center.x(), .5)
        self.assertLess(view._center.y(), .5)
        for pos, color in ((.1, '#154b48'), (.49, '#154b48'), (.51, '#e5b66e'), (.9, '#e5b66e')):
            self.assertEqual(self.color(pos), color)
        for key in ('a', 'b'):
            pixmap = view._cache[key][1]
            self.assertLessEqual(pixmap.width(), left.width() * view.devicePixelRatioF() + 1)
            self.assertLessEqual(pixmap.height(), left.height() * view.devicePixelRatioF() + 1)
        self.buttons['Cortina'].click()
        p = view._frame().center()
        center = view._center
        QTest.mousePress(view, Qt.LeftButton, pos=p)
        QTest.mouseRelease(view, Qt.LeftButton, pos=p + QPoint(100, 0))
        self.assertEqual(view._center, center)
        self.assertGreater(view.fraction, .6)
        self.assertEqual(self.color(.6, .7), '#154b48')
        self.pair()
        self.assertEqual(view.zoom, 1.)

    def test_native_pixel_detail_survives_zoom_and_zone_mask(self):
        src = _image('#ffffff', 3000, 1500)
        for x in range(1493, 1507):
            for y in range(740, 760):
                src.setPixelColor(x, y, QColor('#112233'))
        self.widget.set_images(src, None, '13/08/2026', '')
        self.app.processEvents()
        self.view.magnify(20)
        self.assertEqual(self.color(.5), '#112233')
        self.assertEqual(self.color(.7), '#ffffff')
        alpha = QImage(src.size(), QImage.Format_Grayscale8)
        alpha.fill(0)
        self.widget.emphasize(alpha)
        self.assertEqual(self.color(.5), '#eef3f6')
        self.widget.emphasize(None)
        self.assertEqual(self.color(.5), '#112233')

    def test_drag_swipe_over_same_registered_grid_and_recenter(self):
        self.pair()
        self.assertEqual(self.color(.6), '#e5b66e')
        self.assertEqual(self.color(.4), '#154b48')
        center = self.view.rect().center()
        right = QPoint(int(self.view.width() * .72), center.y())
        QTest.mousePress(self.view, Qt.LeftButton, pos=center)
        self.app.sendEvent(self.view, QMouseEvent(QEvent.MouseMove, right,
                                                  Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
        self.assertEqual(self.color(.6), '#154b48')
        QTest.mouseRelease(self.view, Qt.LeftButton, pos=right)
        self.assertEqual(self.color(.6), '#154b48')
        QTest.mouseDClick(self.view, Qt.LeftButton, pos=right)
        self.assertEqual(self.color(.6), '#e5b66e')

    def test_keyboard_extremes_step_and_center_with_preserved_position_on_resize(self):
        self.pair()
        QTest.keyClick(self.view, Qt.Key_End)
        self.assertEqual(self.color(.7), '#154b48')
        QTest.keyClick(self.view, Qt.Key_Home)
        self.assertEqual(self.color(.3), '#e5b66e')
        QTest.keyClick(self.view, Qt.Key_Space)
        QTest.keyClick(self.view, Qt.Key_Right, Qt.ShiftModifier)
        self.assertEqual(self.color(.535, .7), '#154b48')
        self.widget.resize(1000, 550)
        self.app.processEvents()
        self.assertEqual(self.color(.535, .7), '#154b48')
        QTest.keyClick(self.view, Qt.Key_Left, Qt.ShiftModifier)
        self.assertEqual(self.color(.535, .7), '#e5b66e')

    def test_side_by_side_fits_both_at_the_same_scale(self):
        self.pair()
        QTest.mouseClick(self.buttons['Lado a lado'], Qt.LeftButton)
        self.assertEqual(self.color(.25), '#154b48')
        self.assertEqual(self.color(.75), '#e5b66e')
        self.assertEqual(self.color(.25, .92), '#eef3f6')
        self.assertEqual(self.color(.75, .92), '#eef3f6')
        self.widget.resize(940, 510)
        self.app.processEvents()
        self.assertEqual(self.color(.25), '#154b48')
        self.assertEqual(self.color(.75), '#e5b66e')
        self.assertEqual(self.color(.25, .92), '#eef3f6')
        self.assertEqual(self.color(.75, .92), '#eef3f6')

    def test_basin_outline_tracks_every_panel_including_zero_rain_and_zoom(self):
        blank = _image('#eff4f7', 14, 10)
        path = QPainterPath()
        path.addRect(.3, .2, .4, .6)
        self.widget.set_images(blank, blank, 'A', 'B', blank, outline=path)
        self.app.processEvents()
        view = self.view
        for zoom in (1., 1.5):
            view.magnify(zoom)
            for name in ('Cortina', 'Lado a lado', 'Escenario A', 'Escenario B', 'Diferencia'):
                with self.subTest(mode=name, zoom=zoom):
                    self.buttons[name].click()
                    snapshot = view.grab().toImage()
                    ratio = snapshot.devicePixelRatioF()
                    for pane in view._panes():
                        target = view._target('a', pane)
                        y = round(ratio * pane.center().y())
                        for frac in (.3, .7):
                            x = round(ratio * (target.x() + frac * target.width()))
                            colors = [snapshot.pixelColor(x + off, y) for off in (-1, 0, 1)]
                            self.assertTrue(any(c.red() - c.green() > 100 for c in colors))
        self.widget.clear()
        self.assertIsNone(view.outline)

    def test_single_modes_and_difference_never_show_a_previous_image(self):
        self.pair(self.diff)
        for label, color in [('Escenario A', '#154b48'), ('Escenario B', '#e5b66e'), ('Diferencia', '#5f6298')]:
            with self.subTest(label=label):
                QTest.mouseClick(self.buttons[label], Qt.LeftButton)
                self.assertEqual(self.color(.35), color)
                self.assertEqual(self.color(.65), color)
                self.assertEqual(sum(b.isChecked() for b in self.buttons.values()), 1)
        self.assertIn('B − A · 18/06/2025 − 20/06/2022', self.view.accessibleDescription())
        self.diff.fill(QColor('#678abc'))
        self.pair(self.diff)
        self.assertEqual(self.color(.5), '#678abc')
        self.pair()
        self.assertFalse(self.buttons['Diferencia'].isVisible())
        self.assertTrue(self.buttons['Cortina'].isChecked())
        self.assertEqual(self.color(.35), '#154b48')
        self.assertEqual(self.color(.65), '#e5b66e')

    def test_transparent_pixels_do_not_uncover_the_other_date(self):
        self.second.fill(Qt.transparent)
        self.pair()
        self.assertEqual(self.color(.35), '#154b48')
        self.assertEqual(self.color(.65), '#eef3f6')
        self.first.fill(Qt.transparent)
        self.second.fill(QColor('#e5b66e'))
        self.pair()
        self.assertEqual(self.color(.35), '#eef3f6')
        self.assertEqual(self.color(.65), '#e5b66e')

    def test_portrait_images_are_not_stretched_and_swipe_follows_image_width(self):
        self.first = _image('#154b48', 200, 400)
        self.second = _image('#e5b66e', 200, 400)
        self.pair()
        self.assertEqual(self.color(.25), '#eef3f6')
        self.assertEqual(self.color(.45), '#154b48')
        self.assertEqual(self.color(.55), '#e5b66e')
        QTest.mouseClick(self.view, Qt.LeftButton,
                         pos=QPoint(self.view.width() // 2 + 41, self.view.height() // 2))
        self.assertEqual(self.color(.55, .7), '#154b48')
        self.assertEqual(self.color(.75), '#eef3f6')

    def test_controls_fit_and_both_dates_are_drawn(self):
        self.pair(self.diff)
        # The two complete scenario captions need more room at high system font sizes.
        # The toolbar must remain compact enough for the 825 px satellite dialog.
        self.assertLessEqual(self.widget.width(), 700)
        self.assertLessEqual(self.widget.height(), 260)
        self.assertGreater(self.view.height(), 170)
        for button in self.buttons.values():
            self.assertTrue(button.isVisible())
            self.assertEqual(button.height(), round(button.sizeHint().height() * .95))
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 8)
        before = self.view.grab().toImage()
        self.widget.set_images(self.first, self.second, '22/08/2020', '14/09/2023', self.diff)
        after = self.view.grab().toImage()
        half = before.width() // 2
        for start in (0, half):
            self.assertNotEqual(before.copy(start, 0, half, 50), after.copy(start, 0, half, 50))

    def test_scale_matches_index_and_difference_when_switching_modes(self):
        scale = self.widget.scale
        self.assertTrue(scale.isHidden())
        self.widget.set_images(self.first, self.second, 'A', 'B', self.diff,
                               ramp=INDEX, difference_ramp=DELTA, units='NDVI')
        self.app.processEvents()
        self.assertTrue(scale.isVisible())
        self.assertIn('0,45', scale.toolTip())
        for mode in ('Diferencia', 'Escenario A', 'Escenario B', 'Lado a lado', 'Cortina'):
            with self.subTest(mode=mode):
                QTest.mouseClick(self.buttons[mode], Qt.LeftButton)
                diff = mode == 'Diferencia'
                ramp = DELTA if diff else INDEX
                self.assertEqual(scale.accessibleName(), 'NDVI · B − A' if diff else 'NDVI')
                self.assertEqual('descenso' in scale.accessibleDescription(), diff)
                self.assertEqual([colour.name() for _, colour, _ in scale.stops],
                                 [colour for _, colour in ramp])
                self.assertEqual([pos for pos, _, _ in scale.stops],
                                 [(value - ramp[0][0]) / (ramp[-1][0] - ramp[0][0]) for value, _ in ramp])
                # The final pixels of the painted strip should match the high end of each ramp.
                image = scale.grab().toImage()
                pixel = image.pixelColor(image.width() - 1, image.height() // 8)
                target = QColor(ramp[-1][1])
                self.assertLessEqual(max(abs(a - b) for a, b in zip(pixel.getRgb(), target.getRgb())), 2)

    def test_no_old_scale_on_reload_non_numeric_or_missing_difference_palette(self):
        scale = self.widget.scale
        self.widget.set_images(self.first, self.second, 'A', 'B', self.diff, ramp=INDEX, units='NBR')
        self.buttons['Diferencia'].click()
        self.assertTrue(scale.isHidden())
        self.widget.set_images(self.first, None, 'A', '', ramp=WATER, units='NDMI')
        self.assertTrue(scale.isVisible())
        self.assertEqual(scale.accessibleName(), 'NDMI')
        self.assertIn('−0,5', scale.accessibleDescription())
        self.pair()
        self.assertTrue(scale.isHidden())
        self.assertFalse(scale.stops)
        self.widget.set_images(self.first, None, 'A', '', ramp=INDEX, units='NDVI')
        self.widget.clear()
        self.assertTrue(scale.isHidden())
        self.assertFalse(scale.toolTip())

    def test_scale_is_compact_at_minimum_width(self):
        self.pair(self.diff)
        minimum = self.widget.minimumSizeHint().width()
        self.widget.set_images(self.first, self.second, 'A', 'B', self.diff,
                               ramp=WATER, difference_ramp=DELTA, units='NDMI')
        self.buttons['Diferencia'].click()
        self.widget.resize(minimum, 260)
        self.app.processEvents()
        scale = self.widget.scale
        self.assertLessEqual(self.widget.minimumSizeHint().width(), minimum)
        self.assertLessEqual(scale.height(), scale.fontMetrics().height() + 16)
        self.assertLess(self.view.geometry().bottom(), scale.geometry().top())
        self.assertIn('−0,35', scale.accessibleDescription())
        self.assertIn('+0,35', scale.accessibleDescription())
        self.assertFalse(scale.grab().isNull())
