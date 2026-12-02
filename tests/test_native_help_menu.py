"""Exercise the shared Help menu and the independent About version lookup."""

from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QTimer, Qt, pyqtSignal
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QDialog, QMainWindow, QToolButton
from qgis.core import QgsApplication

from caumax_consulta import native_plugin as native


class _AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.release_states = []

    def set_release_version(self, version=None, *, status='pending'):
        self.release_states.append((version, status))


class _Checker(QObject):
    completed = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.published_version = None
        self.busy = False
        self.disposed = False
        self.requests = 0

    def check(self):
        if self.disposed or self.busy:
            return False
        self.busy = True
        self.requests += 1
        return True

    def resolve(self, status, version=None):
        if version is not None:
            self.published_version = version
        self.busy = False
        self.completed.emit(status, '')

    def cancel(self):
        if self.busy:
            self.resolve('cancelled')

    def dispose(self):
        self.disposed = True
        self.cancel()


class NativeHelpMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.iface = SimpleNamespace(
            mainWindow=lambda: self.window,
            addToolBar=self.window.addToolBar,
            addPluginToMenu=Mock(), removePluginMenu=Mock(), messageBar=Mock(),
        )
        for name in ('CaumaxBridge', 'RationalExportBridge', 'RationalInputsBridge',
                     'RationalFrequencyBridge', 'RationalLayersBridge', 'VisibleDemController',
                     'UpdateNotifier', 'NativeLayersView', 'NativeDialogResize'):
            mocked = patch.object(native, name)
            mocked.start()
            self.addCleanup(mocked.stop)
        for target in ('caumax_consulta.improved_storage.prepare_export_directory',
                       'caumax_consulta.improved_storage.preserve_exports',
                       'caumax_consulta.consultation_paths.application_directory',
                       'caumax_consulta.native_plugin.NativeCaumaxPlugin._tidy_legacy_layers'):
            mocked = patch(target)
            mocked.start()
            self.addCleanup(mocked.stop)

        self.plugin = native.NativeCaumaxPlugin(self.iface)
        self.plugin.initGui()
        self.plugin._updates.check.reset_mock()
        self.window.resize(1000, 400)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        if self.plugin is not None:
            self.plugin.unload()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def _menu(self):
        return self.plugin.help_action.menu()

    def test_toolbar_click_opens_the_same_two_item_help_menu(self):
        action = self.plugin.help_action
        menu = self._menu()
        button = self.plugin._toolbar.widgetForAction(action)
        self.assertIsInstance(button, QToolButton)
        self.assertIs(button.defaultAction(), action)
        self.assertEqual(button.popupMode(), QToolButton.InstantPopup)
        self.assertEqual(action.iconText(), 'Ayuda')
        self.assertIn(call('HidroCAUMAX', action), self.iface.addPluginToMenu.call_args_list)
        self.assertIs(self.plugin._toolbar.actions()[-1], action)
        self.assertEqual([item.text() for item in menu.actions()],
                         ['Manual de Usuario', 'Acerca de HidroCAUMAX'])

        opened = QSignalSpy(menu.aboutToShow)
        QTimer.singleShot(25, menu.close)
        QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(len(opened), 1)
        self.assertIsNone(self.plugin._manual)
        self.assertIsNone(self.plugin._about)

    def test_manual_keeps_existing_pdf_viewer_and_reuses_it(self):
        with patch('caumax_consulta.manual_dialog.ManualDialog') as factory:
            manual = self._menu().actions()[0]
            manual.trigger()
            manual.trigger()
            factory.assert_called_once_with(self.window)
            viewer = factory.return_value
            self.assertEqual(viewer.show.call_count, 2)
            self.assertEqual(viewer.raise_.call_count, 2)
            self.assertEqual(viewer.activateWindow.call_count, 2)
        self.assertIsNone(self.plugin._about)
        self.plugin._updates.check.assert_not_called()

    def test_about_refreshes_the_remote_version_without_running_the_updater(self):
        with patch.object(native, 'UpdateChecker', _Checker), \
                patch('caumax_consulta.about_dialog.AboutDialog', _AboutDialog):
            about = self._menu().actions()[1]
            about.trigger()
            dialog = self.plugin._about
            checker = self.plugin._about_checker
            self.assertIsInstance(dialog, _AboutDialog)
            self.assertTrue(dialog.isVisible())
            self.assertEqual(dialog.release_states[-1], (None, 'pending'))
            self.assertEqual(checker.requests, 1)

            checker.resolve('error')
            self.assertEqual(dialog.release_states[-1], (None, 'unavailable'))
            about.trigger()
            self.assertIs(self.plugin._about, dialog)
            self.assertEqual(checker.requests, 2)

            checker.resolve('available', '1.0.87')
            self.assertEqual(dialog.release_states[-1], ('1.0.87', 'available'))
            about.trigger()
            checker.resolve('timeout')
            self.assertEqual(dialog.release_states[-1], ('1.0.87', 'cached'))
        self.assertIsNone(self.plugin._manual)
        self.plugin._updates.check.assert_not_called()

    def test_unload_disposes_pending_about_check_and_removes_help_menu(self):
        with patch.object(native, 'UpdateChecker', _Checker), \
                patch('caumax_consulta.about_dialog.AboutDialog', _AboutDialog):
            menu = self._menu()
            action = self.plugin.help_action
            menu.actions()[1].trigger()
            dialog = self.plugin._about
            checker = self.plugin._about_checker
            self.assertTrue(checker.busy)
            self.plugin.unload()
            self.plugin = None
            self.iface.removePluginMenu.assert_any_call('HidroCAUMAX', action)
            self.assertTrue(checker.disposed)
            self.assertFalse(checker.busy)
            self.app.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertTrue(sip.isdeleted(dialog))
            self.assertTrue(sip.isdeleted(menu))
