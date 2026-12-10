"""Initial tiled/overlay geometry and subsequent user control in both basin dialogs."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QMainWindow

import test_rational_basin_dialog as fixtures
from caumax_consulta.basin_dialog import (
    BasinDialog, _available_screen_geometry, _initial_basin_frame, _rational_pair_frames,
)


class BasinPlacementGeometryTests(unittest.TestCase):
    def test_reference_composition_uses_logical_work_area_and_adjacent_frames(self):
        available = QRect(-1920, 40, 1920, 960)
        rational, analysis = _rational_pair_frames(
            available, rational_minimum=400, analysis_minimum=500)
        self.assertEqual(rational.width(), 442)
        self.assertEqual(analysis.width(), 595)
        self.assertEqual(rational.right(), available.right())
        self.assertEqual(analysis.right() + 1, rational.left())
        for frame in (rational, analysis):
            self.assertEqual(frame.top(), available.top())
            self.assertEqual(frame.bottom(), available.bottom())
            self.assertTrue(available.contains(frame))

    def test_readable_minimum_widths_override_the_percentages(self):
        available = QRect(0, 30, 1280, 900)
        rational, analysis = _rational_pair_frames(
            available, rational_minimum=490, analysis_minimum=610)
        self.assertEqual(rational.width(), 490)
        self.assertEqual(analysis.width(), 610)
        self.assertIsNone(_rational_pair_frames(
            available, rational_minimum=700, analysis_minimum=610))

    def test_source_exterior_width_and_right_match_below_title_to_work_area_bottom(self):
        available = QRect(1920, 40, 1280, 920)
        source = QRect(2390, 80, 608, 700)
        frame = _initial_basin_frame(available, source_frame=source, source_client_top=112)
        self.assertEqual(frame.width(), source.width())
        self.assertEqual(frame.right(), source.right())
        self.assertEqual(frame.top(), 112)
        self.assertEqual(frame.bottom(), available.bottom())
        self.assertTrue(available.contains(frame))

    def test_negative_monitor_coordinates_and_nonstandard_taskbar_are_respected(self):
        available = QRect(-1600, -900, 1600, 853)
        source = QRect(-1000, -850, 600, 700)
        frame = _initial_basin_frame(available, source_frame=source, source_client_top=-814)
        self.assertEqual(frame.left(), source.left())
        self.assertEqual(frame.top(), -814)
        self.assertEqual(frame.bottom(), -48)
        self.assertEqual(frame.width(), 600)

    def test_outside_or_oversized_source_is_clamped_to_the_selected_work_area(self):
        available = QRect(1920, 30, 1280, 930)
        for source, client_top in ((QRect(1800, -50, 600, 800), -18),
                                   (QRect(3000, 100, 700, 700), 132),
                                   (QRect(1900, 0, 1700, 1100), 32),
                                   (QRect(2390, 1100, 600, 700), 1132)):
            with self.subTest(source=source):
                frame = _initial_basin_frame(available, source_frame=source,
                                             source_client_top=client_top, minimum_frame_height=38)
                self.assertTrue(available.contains(frame))
                self.assertEqual(frame.bottom(), available.bottom())
                self.assertEqual(frame.width(), min(source.width(), available.width()))
                self.assertGreaterEqual(frame.height(), 38)

    def test_screen_work_area_is_already_in_logical_coordinates_at_high_DPI(self):
        available = QRect(1920, 24, 1280, 936)
        screen = SimpleNamespace(availableGeometry=lambda: available, devicePixelRatio=lambda: 2.)
        window = SimpleNamespace(windowHandle=lambda: SimpleNamespace(screen=lambda: screen))
        self.assertEqual(_available_screen_geometry(window), available)


class BasinDialogPlacementTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.app = self.case.fixture.app
        self.host = QMainWindow()
        self.host.setAttribute(Qt.WA_DontShowOnScreen)
        self.host.setGeometry(10, 10, 760, 550)
        self.host.show()
        self.addCleanup(self.host.close)
        self.case.iface.mainWindow = lambda: self.host

    def make_dialog(self, kind, parent):
        query = self.case.fixture.query
        if kind == 'snczi':
            query = replace(query, source_kind='caumax_raster', rational_context=None)
        with (patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'),
              patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=fixtures.raster_snapshot())):
            dialog = BasinDialog(query, self.case.iface, parent)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        self.case.dialogs.append(dialog)
        return dialog

    def show(self, dialog):
        dialog.show()
        QTest.qWait(20)
        self.app.processEvents()
        self.assertTrue(dialog._initial_placement_done)

    def test_rational_pair_is_adjacent_and_preserves_resize_constraints(self):
        source = QDialog(self.host)
        source.setObjectName('RationalMethodDialog')
        source.setWindowTitle('Método racional')
        source.setAttribute(Qt.WA_DontShowOnScreen)
        source.setGeometry(150, 30, 440, 450)
        source.show()
        self.addCleanup(source.close)
        self.app.processEvents()
        limits = (source.minimumSize(), source.maximumSize())
        available = QRect(0, 0, 1920, 1000)
        with patch('caumax_consulta.basin_dialog._available_screen_geometry',
                   return_value=available):
            dialog = self.make_dialog('rational', source)
            self.show(dialog)
        native, analysis = source.frameGeometry(), dialog.frameGeometry()
        self.assertIs(dialog._placement_origin, source)
        self.assertEqual(native.right(), available.right())
        self.assertEqual(analysis.right() + 1, native.left())
        for frame in (native, analysis):
            self.assertEqual(frame.top(), available.top())
            self.assertEqual(frame.bottom(), available.bottom())
            self.assertTrue(available.contains(frame))
        self.assertEqual((source.minimumSize(), source.maximumSize()), limits)
        self.assertGreater(dialog.maximumWidth(), dialog.width())
        self.assertGreater(dialog.maximumHeight(), dialog.height())

    def test_snczi_keeps_overlay_without_changing_native_geometry(self):
        source = QDialog(self.host)
        source.setObjectName('MaxFlowDialog')
        source.setAttribute(Qt.WA_DontShowOnScreen)
        source.setGeometry(150, 30, 600, 450)
        source.show()
        self.addCleanup(source.close)
        self.app.processEvents()
        previous = (source.geometry(), source.minimumSize(), source.maximumSize())
        dialog = self.make_dialog('snczi', source)
        self.show(dialog)
        frame = dialog.frameGeometry()
        self.assertIs(dialog._placement_origin, source)
        self.assertEqual(frame.width(), source.frameGeometry().width())
        self.assertEqual(frame.right(), source.frameGeometry().right())
        self.assertEqual(frame.top(), source.mapToGlobal(QPoint()).y())
        self.assertEqual(frame.bottom(), _available_screen_geometry(source).bottom())
        self.assertEqual((source.geometry(), source.minimumSize(), source.maximumSize()), previous)

    def test_independent_title_bars_allow_both_dialogs_to_raise(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source = QDialog(self.host)
                source.setAttribute(Qt.WA_DontShowOnScreen)
                source.setGeometry(150, 30, 600, 450)
                source.show()
                self.addCleanup(source.close)
                dialog = self.make_dialog(kind, source)
                self.show(dialog)
                # Only IC-5.2 shares the QGIS window group with its native
                # calculator; SNCZI keeps its original independent ownership.
                self.assertIs(dialog.parentWidget(), self.host if kind == 'rational' else None)
                self.assertTrue(dialog.isWindow())
                self.assertTrue(bool(dialog.windowFlags() & Qt.WindowStaysOnTopHint))
                self.assertFalse(dialog.isModal())
                self.assertIs(dialog._placement_origin, source)
                source.raise_()
                source.activateWindow()
                self.app.processEvents()
                self.assertTrue(source.isVisible())
                self.assertTrue(dialog.isVisible())
                dialog.raise_()
                dialog.activateWindow()
                self.app.processEvents()
                self.assertTrue(dialog.isVisible())
                source.close()
                self.app.processEvents()
                from qgis.PyQt import sip
                self.assertFalse(sip.isdeleted(dialog))
                self.assertTrue(dialog.isVisible())

    def test_native_source_destroyed_keeps_analysis_and_user_position(self):
        from qgis.PyQt import sip

        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source = QDialog(self.host)
                source.setAttribute(Qt.WA_DontShowOnScreen)
                source.setAttribute(Qt.WA_DeleteOnClose)
                source.show()
                dialog = self.make_dialog(kind, source)
                self.show(dialog)
                dialog.resize(510, 420)
                dialog.move(65, 75)
                self.app.processEvents()
                chosen = dialog.geometry()

                source.close()
                QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                self.app.processEvents()

                self.assertTrue(sip.isdeleted(source))
                self.assertFalse(sip.isdeleted(dialog))
                self.assertTrue(dialog.isVisible())
                self.assertEqual(dialog.geometry(), chosen)
                dialog.close()

    def test_user_geometry_survives_parent_QGIS_tab_and_hide_show_events_in_both_accesses(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source = QDialog(self.host)
                source.setAttribute(Qt.WA_DontShowOnScreen)
                source.setGeometry(120, 25, 610, 450)
                source.show()
                self.addCleanup(source.close)
                dialog = self.make_dialog(kind, source)
                self.show(dialog)
                dialog.resize(510, 420)
                dialog.move(65, 75)
                self.app.processEvents()
                chosen = dialog.geometry()
                source.setGeometry(100, 40, 560, 420)
                self.host.setGeometry(25, 35, 720, 510)
                dialog.analysis_tabs.setCurrentIndex(5)
                dialog._resolution_status('Actualización de la cuenca.')
                dialog.hide()
                dialog.show()
                dialog._place_beside_map()
                QTest.qWait(100)
                self.assertEqual(dialog.geometry(), chosen)
                dialog.hide()

    def test_QGIS_parent_is_fallback_instead_of_full_width_origin(self):
        dialog = self.make_dialog('snczi', self.host)
        self.show(dialog)
        self.assertIsNone(dialog._placement_origin)
        available = _available_screen_geometry(self.host)
        frame = dialog.frameGeometry()
        self.assertEqual(frame.right(), min(self.host.frameGeometry().right(), available.right()))
        self.assertEqual(frame.bottom(), available.bottom())
        self.assertLess(frame.width(), self.host.frameGeometry().width())
        self.assertTrue(available.contains(frame))

    def test_parentless_session_without_QGIS_window_uses_current_screen_once(self):
        self.case.iface.mainWindow = lambda: None
        dialog = self.make_dialog('rational', None)
        self.show(dialog)
        available = _available_screen_geometry(dialog)
        self.assertEqual(dialog.frameGeometry().right(), available.right())
        self.assertEqual(dialog.frameGeometry().bottom(), available.bottom())
        self.assertTrue(available.contains(dialog.frameGeometry()))
        dialog.resize(450, 320)
        dialog.move(70, 50)
        chosen = dialog.geometry()
        dialog.hide()
        self.show(dialog)
        self.assertEqual(dialog.geometry(), chosen)


if __name__ == '__main__':
    unittest.main()
