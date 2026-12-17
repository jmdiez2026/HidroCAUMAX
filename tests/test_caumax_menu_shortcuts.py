"""The toolbar mirrors official CAUMAX QAction objects without duplicating calculations."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import QTimer, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow, QToolButton
from qgis.core import QgsApplication

from caumax_consulta.caumax_menu_shortcuts import CaumaxMenuShortcut, install_toolbar_shortcut


class ShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        self.window = QMainWindow()
        self.plugins = self.window.menuBar().addMenu('Complementos')
        self.iface = SimpleNamespace(pluginMenu=lambda: self.plugins)
        self.source = self.plugins.addMenu('&CAUMAX')
        self.maximum = self.source.addMenu('Mapa de caudales máximos')
        self.rational = self.source.addMenu('Método racional')
        self.actions = [
            self.maximum.addAction('Consulta de capas de caudales máximos'),
            self.maximum.addAction('Interpolación de cuantiles'),
            self.rational.addAction('Método racional'),
            self.rational.addAction('Configurar capas de cálculo')]
        self.max_shortcut = self.make('Consulta Máximos (naturales)', 'Mapa de caudales máximos')
        self.rational_shortcut = self.make('Método Racional', 'Método racional')

    def make(self, title, source_title):
        return CaumaxMenuShortcut(self.iface, title, source_title, QIcon(), self.window)

    def tearDown(self):
        self.max_shortcut.dispose()
        self.rational_shortcut.dispose()
        self.window.close()
        self.window.deleteLater()

    def test_selected_icons_and_toolbar_dropdown_widgets(self):
        assets = Path(__file__).resolve().parents[1] / 'src/caumax_consulta/assets'
        toolbar = self.window.addToolBar('HidroCAUMAX')
        toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        main = toolbar.addAction('HidroCAUMAX v.1.0')
        reference = toolbar.addAction('Capas')
        for menu, filename in ((self.max_shortcut, 'max_shortcut.svg'),
                               (self.rational_shortcut, 'rational_shortcut.svg')):
            icon = QIcon(str(assets / filename))
            self.assertFalse(icon.pixmap(24, 24).isNull())
            menu.setIcon(icon)
            action = install_toolbar_shortcut(toolbar, reference, menu, filename, menu.title())
            button = toolbar.widgetForAction(action)
            self.assertEqual(button.popupMode(), QToolButton.InstantPopup)
            self.assertIs(action.menu(), menu)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonTextBesideIcon)
            self.assertIs(button.defaultAction(), action)
        self.assertEqual(toolbar.actions(), [main, self.max_shortcut.menuAction(),
                                             self.rational_shortcut.menuAction(), reference])
        self.window.resize(1000, 180)
        self.window.show()
        self.app.processEvents()
        for menu in (self.max_shortcut, self.rational_shortcut):
            opened = Mock()
            menu.aboutToShow.connect(opened)
            QTimer.singleShot(100, menu.close)
            QTest.mouseClick(toolbar.widgetForAction(menu.menuAction()), Qt.LeftButton)
            opened.assert_called_once()

    def test_native_action_identity_and_order(self):
        self.assertEqual(self.max_shortcut.actions(), self.actions[:2])
        self.assertEqual(self.rational_shortcut.actions(), self.actions[2:])

    def test_callback_only_once(self):
        for action in self.max_shortcut.actions() + self.rational_shortcut.actions():
            callback = Mock()
            action.triggered.connect(callback)
            action.trigger()
            callback.assert_called_once()

    def test_enabled_and_checked_state_shared(self):
        action = self.actions[0]
        action.setEnabled(False)
        action.setCheckable(True)
        action.setChecked(True)
        shortcut_action = self.max_shortcut.actions()[0]
        self.assertFalse(shortcut_action.isEnabled())
        self.assertTrue(shortcut_action.isChecked())

    def test_new_native_actions_are_reflected_on_open(self):
        extra = self.maximum.addAction('Nueva acción')
        self.max_shortcut.aboutToShow.emit()
        self.assertEqual(self.max_shortcut.actions(), self.actions[:2] + [extra])

    def test_inactive_and_reloaded_plugin(self):
        self.plugins.removeAction(self.source.menuAction())
        self.max_shortcut.aboutToShow.emit()
        self.assertEqual(len(self.max_shortcut.actions()), 1)
        self.assertFalse(self.max_shortcut.actions()[0].isEnabled())
        new_source = self.plugins.addMenu('CAUMAX')
        new_menu = new_source.addMenu('Mapa de caudales maximos')
        new_action = new_menu.addAction('Consulta')
        self.max_shortcut.aboutToShow.emit()
        self.assertEqual(self.max_shortcut.actions(), [new_action])

    def test_refresh_preserves_native_action_parent(self):
        parent = self.actions[0].parent()
        self.max_shortcut.refresh()
        self.assertIs(self.actions[0].parent(), parent)
        self.assertIn(self.actions[0], self.maximum.actions())


if __name__ == '__main__':
    unittest.main()
