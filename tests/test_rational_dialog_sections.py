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
        self.assertEqual(toggle.layoutDirection(), Qt.RightToLeft)
        self.assertFalse(toggle.icon().isNull())
        self.assertFalse(river.isVisible())
        self.assertFalse(zoom.isVisible())
        QTest.mouseClick(toggle, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(river.isVisible())
        self.assertTrue(zoom.isVisible())
        self.assertTrue(toggle.isChecked())
        self.assertFalse(toggle.icon().isNull())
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
        positions = {grid.itemAt(i).widget().objectName(): grid.getItemPosition(i)
                     for i in range(grid.count()) if grid.itemAt(i).widget() is not None}
        rain_row = positions['txtRainfall'][0]
        intensity_row = positions['txtIntensity'][0]
        spacer = next(grid.itemAt(i).spacerItem() for i in range(grid.count())
                      if grid.itemAt(i).spacerItem() is not None)
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.install()
        self.assertEqual(spacer.sizeHint().height(), 0)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Fixed)
        for i in range(grid.count()):
            widget = grid.itemAt(i).widget()
            if widget is None or widget.objectName() not in positions:
                continue
            row, col, rs, cs = positions[widget.objectName()]
            if widget.objectName().startswith('label') and widget.objectName() != 'label_20' and col == 0:
                cs = 2
            shifted = row + int(row > rain_row)
            shifted += int(shifted > intensity_row + 1)
            self.assertEqual(grid.getItemPosition(i), (shifted, col, rs, cs))
        field = self.dialog.txtClimateChangeCcc
        self.assertEqual(field.text(), '0,00')
        self.assertTrue(field.isReadOnly())
        self.assertEqual(grid.getItemPosition(grid.indexOf(field)), (rain_row + 1, 2, 1, 1))
        self.assertEqual(self.dialog.txtCorrectedP0.text(), '20.98')
        self.controller.dispose()
        self.assertEqual(spacer.sizeHint().height(), 40)
        self.assertEqual(spacer.sizePolicy().verticalPolicy(), QSizePolicy.Expanding)
        self.assertFalse(hasattr(self.dialog, 'txtClimateChangeCcc'))
        self.assertEqual({grid.itemAt(i).widget().objectName(): grid.getItemPosition(i)
                          for i in r