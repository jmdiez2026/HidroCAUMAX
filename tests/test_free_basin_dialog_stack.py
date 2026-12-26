"""The two free delineation dialogs share a column without reframing QGIS."""

import unittest
from unittest.mock import patch

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsRectangle
from qgis.PyQt.QtCore import QRect
from qgis.PyQt.QtGui import QScreen
from qgis.PyQt.QtTest import QTest

from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.caumax_bridge import NativeQuery
from caumax_consulta.free_basin_dialog import ProjectPickerLayers, SENTINEL_KEY
from caumax_consulta.native_dialog_resize import _visible_frame

import test_free_basin_chain as fixtures


class FreeBasinDialogStackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.FreeBasinChain.setUpClass()
        cls.app = fixtures.FreeBasinChain.app

    def setUp(self):
        fixture = fixtures.FreeBasinChain()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.plugin, self.window, _ = fixture._free_analysis_plugin()
        self.addCleanup(self.window.close)
        self.addCleanup(self.plugin._close_dialogs)
        self.canvas = self.plugin.iface.mapCanvas()
        self.window.setCentralWidget(self.canvas)

        screen = self.app.primaryScreen()
        # Give the native dialogs desktop-sized space even under offscreen Qt,
        # and reserve a strip at the bottom to exercise the taskbar limit.
        self.work = screen.availableGeometry().adjusted(0, 0, 0, -37)
        self.work.setWidth(max(1280, self.work.width()))
        self.enterContext(patch.object(QScreen, 'availableGeometry', lambda _: QRect(self.work)))
        self.window.resize(min(1080, self.work.width() - 20), self.work.height() - 120)
        self.window.move(self.work.left() + 10, self.work.top() + 26)
        self.window.show()
        self.app.processEvents()

        viewport = QgsCoordinateReferenceSystem('EPSG:3857')
        self.canvas.setDestinationCrs(viewport)
        transform = QgsCoordinateTransform(fixture.crs, viewport, fixture.project)
        extent = transform.transformBoundingBox(QgsRectangle(399000, 4648000, 401000, 4651000))
        self.canvas.setExtent(extent)
        self.canvas.setRotation(19.)
        self.canvas.freeze(True)
        self.app.processEvents()
        self.map_view = self._map_view()

        source = fixture.source
        self.query = NativeQuery(None, None, *fixture.click, fixture.crs, source.directions_path,
                                 source.dem_path, 'Cierre libre', source_kind='free_basin')
        self.enterContext(patch.object(ProjectPickerLayers, 'set_classification'))

    def _map_view(self):
        return (QgsRectangle(self.canvas.extent()), QgsPointXY(self.canvas.center()), self.canvas.scale(),
                self.canvas.rotation(), self.canvas.mapSettings().destinationCrs())

    def _open_analysis(self):
        with patch.object(BasinDialog, '_start'):
            return self.plugin._show_free_analysis(self.query, picker_background=True)

    def _open_picker(self):
        self.assertTrue(self.plugin._open_free_basin())
        return self.plugin._free_basin_picker

    def _assert_stacked(self, picker, analysis, after=None):
        right = min(_visible_frame(self.window).right(), self.work.right())
        for _ in range(50):
            QTest.qWait(20)
            top, bottom = _visible_frame(picker), _visible_frame(analysis)
            expected = QRect(top.left(), top.bottom() + 1, top.width(), self.work.bottom() - top.bottom())
            if top.right() == right and bottom == expected and (after is None or after(top)):
                break
        self.assertGreater(expected.height(), 0)
        self.assertEqual(bottom, expected)
        if after is not None:
            self.assertTrue(after(top), top)
        self.assertEqual(top.right(), right)
        self.assertEqual(self._map_view(), self.map_view)
        return top

    def test_native_stack_tracks_sentinel_row_and_late_width_change(self):
        picker = self._open_picker()
        analysis = self._open_analysis()
        compact = self._assert_stacked(picker, analysis)
        self.assertLess(_visible_frame(self.window).bottom(), self.work.bottom())

        with patch.object(picker._project_map, 'change_background'):
            picker.background.setCurrentIndex(picker.background.findData(SENTINEL_KEY))
            self.assertTrue(picker.sentinel_date_row.isVisible())
            sentinel = self._assert_stacked(picker, analysis, lambda frame: frame.height() > compact.height())

            # A second layout pass can widen the dialog once the catalogue
            # controls and their status text have been laid out.
            date_row = picker.sentinel_date_row.layout()
            padding = max(0, picker.width() - date_row.minimumSize().width())
            notice = picker.sentinel_notice
            notice.setMinimumWidth(max(1, notice.minimumSizeHint().width()) + padding + 24)
            self._assert_stacked(picker, analysis, lambda frame: frame.width() > sentinel.width())

            picker.background.setCurrentIndex(0)
            self.assertFalse(picker.sentinel_date_row.isVisible())
            self._assert_stacked(picker, analysis, lambda frame: frame == compact)

    def test_opening_picker_later_attaches_to_live_analysis(self):
        analysis = self._open_analysis()
        picker = self._open_picker()
        self._assert_stacked(picker, analysis)

        picker.close()
        QTest.qWait(80)
        self.assertTrue(analysis.isVisible())
        self.assertEqual(self._map_view(), self.map_view)
        reopened = self._open_picker()
        self.assertIsNot(reopened, picker)
        self._assert_stacked(reopened, analysis)
