"""Initial overlay geometry and subsequent user control in both basin dialogs."""
import ctypes
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QRect, QSettings, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QLineEdit, QMainWindow, QRadioButton

import test_rational_basin_dialog as fixtures
from caumax_consulta import analysis_pin
from caumax_consulta.native_dialog_resize import _visible_frame
from caumax_consulta.basin_dialog import (
    BasinDialog, _available_screen_geometry, _initial_basin_frame,
)


class BasinPlacementGeometryTests(unittest.TestCase):
    def test_pin_matches_native_minimize_rectangle_on_a_left_hand_monitor(self):
        def read_caption(hwnd, message, unused, pointer):
            self.assertEqual((hwnd.value, message), (101, 0x033F))
            info = ctypes.cast(pointer, ctypes.POINTER(analysis_pin._TitleBarInfoEx)).contents
            self.assertEqual(info.size, ctypes.sizeof(info))
            info.state[2] = state
            info.rect[2] = analysis_pin.wintypes.RECT(-820, 22, -751, 67)

        dialog = SimpleNamespace(winId=lambda: 101)
        pin = SimpleNamespace(winId=lambda: 102)
        with patch.object(ctypes, 'windll', create=True) as dll:
            user = dll.user32
            user.SendMessageW.side_effect = read_caption
            user.SetWindowPos.return_value = True
            for state in (0x8000, 0x10000):  # missing or off screen
                self.assertFalse(analysis_pin._place_on_caption(dialog, pin))
            user.SetWindowPos.assert_not_called()
            state = 0
            self.assertTrue(analysis_pin._place_on_caption(dialog, pin))
            hwnd, _, x, y, width, height, flags = user.SetWindowPos.call_args.args
            self.assertEqual((hwnd.value, x, y, width, height), (102, -889, 22, 69, 45))
            self.assertTrue(flags & 0x10)  # SWP_NOACTIVATE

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
        from tempfile import TemporaryDirectory
        from pathlib import Path
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings = QSettings(str(Path(folder.name) / 'pins.ini'), QSettings.IniFormat)
        settings = patch('caumax_consulta.analysis_pin.QSettings', return_value=self.settings)
        settings.start()
        self.addCleanup(settings.stop)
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

    def test_both_analyses_align_to_qgis_below_the_unchanged_source_caption(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source = QDialog(self.host)
                source.setObjectName('RationalMethodDialog' if kind == 'rational' else 'MaxFlowDialog')
                source.setWindowTitle('Método racional' if kind == 'rational' else 'Mapa de caudales máximos')
                source.setAttribute(Qt.WA_DontShowOnScreen)
                source.setGeometry(150, 30, 600, 450)
                if kind == 'rational':
                    source.setFixedSize(source.size())
                source.show()
                self.addCleanup(source.close)
                self.app.processEvents()
                previous = (source.geometry(), source.minimumSize(), source.maximumSize())
                dialog = self.make_dialog(kind, source)
                self.show(dialog)
                frame = _visible_frame(dialog)
                self.assertIs(dialog._placement_origin, source)
                self.assertEqual(frame.width(), _visible_frame(source).width())
                self.assertEqual(frame.right(), _visible_frame(self.host).right())
                self.assertEqual(frame.top(), source.mapToGlobal(QPoint()).y())
                self.assertEqual(frame.bottom(), _available_screen_geometry(source).bottom())
                self.assertEqual((source.geometry(), source.minimumSize(), source.maximumSize()), previous)
                self.assertGreater(dialog.maximumWidth(), dialog.width())
                self.assertGreater(dialog.maximumHeight(), dialog.height())
                dialog.hide()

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

    def _open_pair(self, kind):
        source = QDialog(self.host)
        source.setAttribute(Qt.WA_DontShowOnScreen)
        source.show()
        dialog = self.make_dialog(kind, source)
        self.show(dialog)
        return source, dialog

    def test_pin_renders_both_green_icons_on_white_with_and_without_windows_caption(self):
        for kind, platform in (('rational', 'windows'), ('snczi', 'offscreen')):
            with self.subTest(platform=platform), patch.object(analysis_pin, 'QApplication') as qt:
                qt.platformName.return_value = platform
                source, dialog = self._open_pair(kind)
                pin = dialog.pin_button
                self.assertEqual(pin.isWindow(), platform == 'windows')
                if pin.isWindow():
                    self.assertIs(pin.parentWidget(), dialog)
                    self.assertTrue(dialog.windowFlags() & Qt.WindowMinimizeButtonHint)
                    self.assertFalse(pin.isVisible())  # The fixture has no physical caption.
                    pin.resize(46, 30)
                else:
                    self.assertIs(pin.parentWidget(), dialog.resolution_group)
                    self.assertTrue(pin.isVisible())
                images = []
                for pinned in (True, False):
                    pin.setChecked(pinned)
                    image = pin.grab().toImage()
                    pixels = [image.pixelColor(x, y).getRgb() for x in range(image.width())
                              for y in range(image.height())]
                    self.assertGreater(pixels.count((255, 255, 255, 255)), len(pixels) // 2)
                    self.assertGreater(pixels.count((8, 117, 62, 255)), 3)  # #08753e
                    images.append(image)
                self.assertNotEqual(*images)
                source.close()

    def test_unpinned_analysis_closes_only_with_its_source(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source, dialog = self._open_pair(kind)
                pin = dialog.pin_button
                self.assertTrue(pin.isChecked())
                self.assertFalse(pin.icon().isNull())
                if pin.isWindow():
                    self.assertFalse(pin.isVisible())  # WA_DontShowOnScreen suppresses the title bar.
                else:
                    self.assertTrue(pin.isVisible())
                    self.assertLess(pin.geometry().bottom(), dialog.resolution_help.geometry().top())
                    self.assertLessEqual(pin.geometry().right(), dialog.resolution_group.width())
                dialog.resize(520, 425)
                dialog.move(65, 75)
                dialog.analysis_tabs.setCurrentIndex(1)
                self.app.processEvents()
                previous = dialog.geometry()
                if pin.isWindow():
                    pin.click()
                else:
                    QTest.mouseClick(pin, Qt.LeftButton)
                self.app.processEvents()
                self.assertFalse(pin.isChecked())
                self.assertFalse(dialog.windowFlags() & Qt.WindowStaysOnTopHint)
                self.assertTrue(dialog.isVisible())
                self.assertEqual(dialog.geometry(), previous)
                self.assertEqual(dialog.analysis_tabs.currentIndex(), 1)
                another = QDialog(self.host)
                another.setAttribute(Qt.WA_DontShowOnScreen)
                another.show()
                another.reject()
                source.hide()
                self.app.processEvents()
                self.assertTrue(dialog.isVisible())
                source.show()
                source.close()
                self.assertTrue(dialog._disposed)
                self.assertFalse(dialog.isVisible())

    def test_pin_is_remembered_per_method_and_can_be_reactivated(self):
        source, dialog = self._open_pair('snczi')
        dialog.pin_button.click()
        dialog.close()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(source.isVisible())
        source.reject()  # No callback on the deleted analysis.
        source, dialog = self._open_pair('snczi')
        other, rational = self._open_pair('rational')
        self.assertFalse(dialog.pin_button.isChecked())
        self.assertFalse(dialog.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(rational.pin_button.isChecked())
        dialog.pin_button.click()
        self.assertTrue(dialog.windowFlags() & Qt.WindowStaysOnTopHint)
        source.reject()
        self.assertTrue(dialog.isVisible())
        self.assertTrue(rational.isVisible())
        other.close()

    def test_unpinned_hidden_analysis_is_disposed_when_source_closes(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source, dialog = self._open_pair(kind)
                dialog.pin_button.click()
                dialog.hide()
                source.reject()
                self.assertTrue(dialog._disposed)

    def test_unpinned_source_destroyed_without_finished_and_maximized_toggle(self):
        from qgis.PyQt import sip
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source, dialog = self._open_pair(kind)
                dialog.showMaximized()
                self.app.processEvents()
                dialog.pin_button.click()
                self.app.processEvents()
                self.assertTrue(dialog.isMaximized())
                sip.delete(source)
                self.assertFalse(dialog.isVisible())
                self.assertTrue(dialog._disposed)

    def test_native_source_destroyed_keeps_analysis_and_user_position(self):
        from qgis.PyQt import sip

        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                source = QDialog(self.host)
                source.setAttribute(Qt.WA_DontShowOnScreen)
                source.setAttribute(Qt.WA_DeleteOnClose)
                # The official SNCZI dialog owns the fields connected to the
                # basin. Their signal wrappers cannot outlive their senders.
                source.txtX, source.txtY = QLineEdit(source), QLineEdit(source)
                source.buttonsAndLayers = {QRadioButton(source): 'flow_5'}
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
                self.assertFalse(dialog._parent_connections)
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
                dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(4))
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
