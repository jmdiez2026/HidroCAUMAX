"""Pruebas de pintura e interacción Qt con imágenes de colores conocidos."""
import unittest

from qgis.PyQt.QtCore import QEvent, QPoint, Qt
from qgis.PyQt.QtGui import QColor, QImage, QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QToolButton
from qgis.core import QgsApplication

from caumax_consulta.satellite_compare import SatelliteCompare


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
        self.assertTrue(self.buttons['Solo A'].isChecked())
        self.assertFalse(self.buttons['Solo B'].isEnabled())
        self.assertFalse(self.buttons['Lado a lado'].isEnabled())
        self.assertFalse(self.buttons['Diferencia'].isVisible())
        self.assertEqual(self.color(.5), '#154b48')
        self.widget.set_images(QImage(), self.second, '', '18/06/2025')
        self.assertTrue(self.buttons['Solo B'].isChecked())
        self.assertEqual(self.color(.5), '#e5b66e')
        self.pair()
        self.assertTrue(self.buttons['Cortina'].isChecked())
        self.widget.clear()
        self.app.processEvents()
        self.assertTrue(all(not b.isEnabled() and not b.isChecked() for b in self.buttons.values()))
        self.assertEqual(self.view.grab().toImage(), empty)
        self.assertFalse(self.view._cache)
        self.assertFalse(self.view.images)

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

    def test_single_modes_and_difference_never_show_a_previous_image(self):
        self.pair(self.diff)
        for label, color in [('Solo A', '#154b48'), ('Solo B', '#e5b66e'), ('Diferencia', '#5f6298')]:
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
        self.assertLessEqual(self.widget.width(), 600)
        self.assertLessEqual(self.widget.height(), 260)
        self.assertGreater(self.view.height(), 170)
        for button in self.buttons.values():
            self.assertTrue(button.isVisible())
            self.assertGreaterEqual(button.width(), button.fontMetrics().horizontalAdvance(button.text()) + 8)
        before = self.view.grab().toImage()
        self.widget.set_images(self.first, self.second, '22/08/2020', '14/09/2023', self.diff)
        after = self.view.grab().toImage()
        half = before.width() // 2
        for start in (0, half):
            self.assertNotEqual(before.copy(start, 0, half, 50), after.copy(start, 0, half, 50))
