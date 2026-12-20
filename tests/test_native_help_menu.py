"""Exercise the shared Help menu and its dialog lifecycle."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QTimer, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtTest import QSignalSpy, QTest
from qgis.PyQt.QtWidgets import QDialog, QMainWindow, QToolButton
from qgis.core import QgsApplication

from caumax_consulta import native_plugin as native
from caumax_consulta.about_dialog import AboutDialog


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
                     'RationalLayersBridge', 'VisibleDemController',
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
        self.assertEqual(self.plugin._toolbar.actions()[-2:], [action, self.plugin._locality_action])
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

    def test_about_reuses_its_dialog_without_running_the_updater(self):
        about = self._menu().actions()[1]
        about.trigger()
        dialog = self.plugin._about
        self.assertIsInstance(dialog, AboutDialog)
        self.assertTrue(dialog.isVisible())
        about.trigger()
        self.assertIs(self.plugin._about, dialog)
        self.assertIsNone(self.plugin._manual)
        self.plugin._updates.check.assert_not_called()

    def test_unload_removes_about_dialog_and_help_menu(self):
        menu = self._menu()
        action = self.plugin.help_action
        menu.actions()[1].trigger()
        dialog = self.plugin._about
        self.plugin.unload()
        self.plugin = None
        self.iface.removePluginMenu.assert_any_call('HidroCAUMAX', action)
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertTrue(sip.isdeleted(dialog))
        self.assertTrue(sip.isdeleted(menu))

    def test_application_icon_is_restored_only_from_caumax_until_unload(self):
        def image(icon):
            return icon.pixmap(32, 32).toImage()

        def swatch(color):
            pixmap = QPixmap(32, 32)
            pixmap.fill(QColor(color))
            return pixmap

        self.addCleanup(QgsApplication.setWindowIcon, QgsApplication.windowIcon())
        self.plugin.unload()
        self.plugin = None
        with TemporaryDirectory() as folder:
            qgis_logo = Path(folder) / 'qgis-reference.png'
            self.assertTrue(swatch('#589632').save(str(qgis_logo)))
            icon_path = patch.object(QgsApplication, 'appIconPath', return_value=str(qgis_logo))
            icon_path.start()
            self.addCleanup(icon_path.stop)
            official = image(QIcon(QgsApplication.appIconPath()))
            self.assertFalse(official.isNull())
            caumax_module = Path(folder) / '__init__.py'
            logo = caumax_module.parent / 'resources' / 'cedex_icon.png'
            logo.parent.mkdir()
            self.assertTrue(swatch('#123e98').save(str(logo)))
            caumax_icon = QIcon(str(logo))
            unrelated = QIcon(swatch('#ba5972'))
            with patch.dict(sys.modules, {'caumax': SimpleNamespace(__file__=str(caumax_module))}):
                QgsApplication.setWindowIcon(caumax_icon)
                self.window.setWindowIcon(caumax_icon)
                caumax_dialog = QDialog(self.window)
                caumax_dialog.setWindowIcon(caumax_icon)
                self.plugin = native.NativeCaumaxPlugin(self.iface)
                self.plugin.initGui()
                self.app.processEvents()
                self.assertEqual(image(QgsApplication.windowIcon()), official)
                self.assertEqual(image(self.window.windowIcon()), official)
                self.assertEqual(image(caumax_dialog.windowIcon()), image(caumax_icon))

                QgsApplication.setWindowIcon(unrelated)
                self.app.processEvents()
                self.assertEqual(image(QgsApplication.windowIcon()), image(unrelated))
                QgsApplication.setWindowIcon(QIcon(str(logo)))
                self.app.processEvents()
                self.assertEqual(image(QgsApplication.windowIcon()), official)
                self.assertEqual(image(caumax_dialog.windowIcon()), image(caumax_icon))

                self.plugin.unload()
                self.plugin = None
                QgsApplication.setWindowIcon(caumax_icon)
                self.app.processEvents()
                self.assertEqual(image(QgsApplication.windowIcon()), image(caumax_icon))
