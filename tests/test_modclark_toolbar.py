import unittest
from types import SimpleNamespace
from qgis.core import QgsApplication
from qgis.PyQt.QtWidgets import QMainWindow, QAction
from caumax_consulta.native_plugin import NativeCaumaxPlugin


class HydrographToolbarTests(unittest.TestCase):
    def test_modclark_immediately_before_satellite(self):
        self.app = QgsApplication.instance() or QgsApplication([], False)
        window = QMainWindow()
        plugin = SimpleNamespace(iface=SimpleNamespace(mainWindow=lambda: window),
                                 MENU=NativeCaumaxPlugin.MENU, _show_toolbar=lambda: None)
        for attr in ('action', 'open_action', 'reference_action', 'satellite_action',
                     'clark_action', 'hydraulics_action', 'clear_layers_action', 'update_action', 'help_action'):
            setattr(plugin, attr, QAction(window))
        NativeCaumaxPlugin._create_toolbar(plugin)
        toolbar = plugin._toolbar
        actions = toolbar.actions()
        i = actions.index(plugin.satellite_action)
        self.assertEqual(actions[i-3:i], [plugin.max_flow_action, plugin.rational_menu_action,
                                          plugin.clark_action])
        button = toolbar.widgetForAction(plugin.clark_action)
        self.assertEqual(button.text(), 'Hidrograma ModClark')
        self.assertFalse(button.icon().isNull())
        self.assertIs(actions[i + 1], plugin.hydraulics_action)
        hydraulic = toolbar.widgetForAction(plugin.hydraulics_action)
        self.assertEqual(hydraulic.text(), '13. Hidráulica')
        self.assertFalse(hydraulic.icon().isNull())
        window.close()
