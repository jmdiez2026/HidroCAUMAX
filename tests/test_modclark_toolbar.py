import time
import unittest
from types import SimpleNamespace
from qgis.core import QgsApplication
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow, QAction
from caumax_consulta.native_plugin import NativeCaumaxPlugin


class HydrographToolbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)

    def setUp(self):
        window = QMainWindow()
        self.addCleanup(window.close)
        plugin = SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: window),
                                 MENU=NativeCaumaxPlugin.MENU, _show_toolbar=lambda: None)
        for attr in ('action', 'open_action', 'reference_action', 'layers_action', 'satellite_action',
                     'clark_action', 'hydraulics_action', 'clear_layers_action', 'update_action', 'help_action'):
            setattr(plugin, attr, QAction(window))
        NativeCaumaxPlugin._create_toolbar(plugin)
        self.plugin = plugin

    def test_modclark_immediately_before_satellite(self):
        plugin = self.plugin
        toolbar = plugin._toolbar
        actions = toolbar.actions()
        i = actions.index(plugin.satellite_action)
        self.assertEqual(actions[i-3:i], [plugin.max_flow_action, plugin.rational_menu_action,
                                          plugin.clark_action])
        button = toolbar.widgetForAction(plugin.clark_action)
        self.assertEqual(button.text(), 'Hidrograma ModClark')
        self.assertFalse(button.icon().isNull())
        self.assertIs(actions[i + 1], plugin.open_action)
        self.assertNotIn(plugin.hydraulics_action, actions)

    def test_toolbar_keeps_manual_draft_and_result_until_explicit_refresh(self):
        from test_clark_dialog import ClarkDialogTests

        plugin = self.plugin
        plugin._dialogs, plugin._saved_dialogs, plugin._clark_dialog = {}, [], None
        plugin._release_clark = lambda *_: NativeCaumaxPlugin._release_clark(plugin)
        plugin.clark_action.triggered.connect(lambda: NativeCaumaxPlugin._show_clark(plugin))
        button = plugin._toolbar.widgetForAction(plugin.clark_action)
        button.click()
        dialog = plugin._clark_dialog
        self.addCleanup(dialog.close)
        self.assertIsNone(dialog._context)

        # A basin with a synthetic storm arrives while the window is empty.
        fixture, _ = ClarkDialogTests._dialog_with_storm(self)
        plugin._dialogs['basin'] = fixture._dialogs[0]
        button.click()
        self.assertIsNotNone(dialog._context)
        self.assertEqual(dialog.storm_mode.currentData(), 'synthetic')
        dialog.storm_mode.setCurrentIndex(dialog.storm_mode.findData('manual'))
        dialog.count.setEditText('3')
        dialog.count.lineEdit().editingFinished.emit()
        dialog.rain_table.paste_text('12,456\n0')
        button.click()
        self.assertIs(plugin._clark_dialog, dialog)
        self.assertEqual(dialog.storm_mode.currentData(), 'manual')
        self.assertEqual(dialog.rain_table.manual_values(), ['12,456', '0', ''])

        dialog.rain_table.item(3, 1).setText('50')
        dialog.run.click()
        deadline = time.monotonic() + 10
        while dialog._task is not None and time.monotonic() < deadline:
            QTest.qWait(20)
        result = dialog._result
        self.assertIsNotNone(result, dialog.status.text())
        button.click()
        self.assertIs(dialog._result, result)
        self.assertEqual(dialog.storm_data()[1], (12.456, 0., 50.))
        plugin._dialogs['basin'].analysis.values['tc_h'] = 2.
        dialog.refresh_button.click()
        self.assertIsNone(dialog._result)
        self.assertEqual(dialog._context.tc, 2.)
