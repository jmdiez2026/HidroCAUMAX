"""Collapsed river search keeps native selection, zoom and grid controls."""

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QSizePolicy, QToolButton
from qgis.core import QgsApplication

from caumax_consulta.rational_dialog_sections import (
    RIVER_TOGGLE_NAME, install_compact_rational_sections,
)
from test_rational_dialog_layout import native_fixture


class RationalCompactSectionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.dialog = native_fixture()
        self.dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.dialog.show()
        self.app.processEvents()
        self.controller = None

    def tearDown(self):
        if self.controller is not None:
            self.controller.dispose()
        sip.delete(self.dialog)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.app.processEvents()

    def install(self):
        self.controller = install_compact_rational_sections(self.dialog)
        self.app.processEvents()
        return self.controller.river_toggle

    def test_initially_folded_and_native_zoom_works_after_mouse_or_keyboard_expansion(self):
        river, zoom = self.dialog.comboRiverName, self.dialog.btnZoomToRiverName
        river.setCurrentIndex(1)
        changed = QSignalSpy(river.currentIndexChanged)
        clicked = QSignalSpy(zoom.clicked)
        toggle = self.install()
        self.assertEqual(toggle.text(), 'Búsqueda de ríos')
        self.assertFalse(toggle.isChecked())
        self.assertEqual(toggle.arrowType(), Qt.RightArrow)
        self.assertFalse(river.isVisible())
        self.assertFalse(zoom.isVisible())
        QTest.mouseClick(toggle, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(river.isVisible())
        self.assertTrue(zoom.isVisible())
        self.assertEqual(toggle.arrowType(), Qt.DownArrow)
        self.assertEqual(river.currentIndex(), 1)
        QTest.mouseClick(zoom, Qt.LeftButton)
        self.assertEqual(len(clicked), 1)
        QTest.keyClick(toggle, Qt.Key_Space)
        self.assertFalse(river.isVisible())
        QTest.keyClick(toggle, Qt.Key_Space)
        self.assertTrue(river.isVisible())
        self.assertEqual(len(changed), 0)

    def test_repeated_install_keeps_user_expansion_and_creates_one_toggle(self):
        toggle = self.install()
        toggle.setChecked(True)
        for _ in range(3):
            self.assertIs(install_compact_rational_sections(self.dialog), self.controller)
        self.assertTrue(toggle.isChecked())
        self.assertEqual(len(self.dialog.findChildren(QToolButton, RIVER_TOGGLE_NAME)), 1)

    def test_final_40_pixel_gap_is_removed_without_moving_grid_items(self):
        grid = self.dialog.groupBox_5.layout()
        positions = [grid.getItemPosition(i) for i in range(grid.count())]
        spacer = next(grid.itemAt(i).spacerItem() for i in range(grid.count())
                      if grid.itemAt(i).spacerItem() is not None)
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.install()
        self.assertEqual(spacer.sizeHint().height(), 0)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Fixed)
        self.assertEqual([grid.getItemPosition(i) for i in range(grid.count())], positions)
        self.assertEqual(self.dialog.txtCorrectedP0.text(), '20.98')
        self.controller.dispose()
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Expanding)

    def test_dispose_restores_native_search_and_layout_then_new_attachment_starts_folded(self):
        root = self.dialog.layout()
        count, index = root.count(), root.indexOf(self.dialog.groupBox)
        title = self.dialog.groupBox.title()
        self.install().setChecked(True)
        self.controller.dispose()
        self.assertEqual(root.count(), count)
        self.assertEqual(root.indexOf(self.dialog.groupBox), index)
        self.assertEqual(self.dialog.groupBox.title(), title)
        self.assertTrue(self.dialog.comboRiverName.isVisible())
        self.assertIsNone(self.dialog.findChild(QToolButton, RIVER_TOGGLE_NAME))
        self.install()
        self.assertFalse(self.dialog.comboRiverName.isVisible())


if __name__ == '__main__':
    unittest.main()
