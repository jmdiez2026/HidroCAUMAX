"""Exercise the actual QGIS tree and registry with a private, offline project."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtWidgets import QAction, QMenu
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

from caumax_consulta import map_services as maps
from caumax_consulta.base_layers import ensure_base_layers, protected_nodes
from caumax_consulta.map_services import ROOT_PROPERTY, ROOT_TITLE
from caumax_consulta.native_layers_view import TERRAIN_PROPERTY
from caumax_consulta.native_plugin import NativeCaumaxPlugin


class BaseLayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.root = self.project.layerTreeRoot()
        self.menu = QMenu('Complementos')
        self.official = self.menu.addMenu('&CAUMAX').addAction('&Cargar capas de CAUMAX…')
        self.events = []
        self.official.triggered.connect(self.load_official)
        update = QAction('Actualizar', self.menu)
        update.triggered.connect(lambda: self.events.append('update'))
        self.loader = SimpleNamespace(project=self.project, busy=False,
                                      load=Mock(side_effect=self.load_references))
        self.plugin = SimpleNamespace(
            iface=SimpleNamespace(pluginMenu=lambda: self.menu, mainWindow=lambda: None),
            update_action=update, _map_services=self.loader)

    def tearDown(self):
        self.project.clear()
        self.menu.deleteLater()

    def add_layer(self, parent, name):
        layer = QgsVectorLayer('Point?crs=EPSG:25830', name, 'memory')
        self.project.addMapLayer(layer, False)
        return parent.addLayer(layer)

    def load_official(self):
        self.events.append('official')
        self.add_layer(self.root.addGroup('CAUMAX_CAPAS'), 'Red')

    def load_references(self):
        self.events.append('references')
        group = self.root.addGroup(ROOT_TITLE)
        group.setCustomProperty(ROOT_PROPERTY, 'v1')
        self.add_layer(group, 'Referencia').setItemVisibilityChecked(False)

    def test_logo_is_repeatable_and_keeps_child_visibility(self):
        click = NativeCaumaxPlugin._load_native_caumax_layers
        click(self.plugin)
        self.assertEqual(self.events, ['update', 'official', 'references'])
        initial_ids = set(self.project.mapLayers())
        self.assertEqual(len(initial_ids), 3)
        for node in self.root.children():
            node.setItemVisibilityChecked(False)
        click(self.plugin)
        self.assertEqual(self.events, ['update', 'official', 'references', 'update'])
        self.assertEqual(initial_ids, set(self.project.mapLayers()))
        self.assertEqual([n.name() for n in self.root.children()],
                         ['CAUMAX_CAPAS', ROOT_TITLE, 'Google Terrain'])
        self.assertEqual(protected_nodes(self.project), tuple(self.root.children()))
        self.assertTrue(all(node.isVisible() for node in self.root.children()))
        self.assertFalse(self.root.findGroup(ROOT_TITLE).findLayers()[0].itemVisibilityChecked())

    def test_nested_entries_promoted_preserving_existing_layers(self):
        wrapper = self.root.addGroup('Análisis')
        overlay = self.add_layer(wrapper, 'Divisoria')
        self.add_layer(wrapper.addGroup('CAUMAX_CAPAS'), 'Red')
        group = wrapper.addGroup('Anterior')
        group.setCustomProperty(ROOT_PROPERTY, 'v1')
        self.add_layer(group, 'Referencia')
        terrain = self.add_layer(wrapper, 'Google Terrain')
        terrain.layer().setCustomProperty(TERRAIN_PROPERTY, True)
        before = set(self.project.mapLayers())
        self.assertEqual(len(protected_nodes(self.project)), 3)
        self.assertEqual(self.root.children(), [wrapper])
        ensure_base_layers(self.plugin, warn=False)
        self.assertEqual(self.events, [])
        self.assertEqual([n.name() for n in self.root.children()],
                         ['Análisis', 'CAUMAX_CAPAS', ROOT_TITLE, 'Google Terrain'])
        self.assertEqual(wrapper.children(), [overlay])
        self.assertEqual(before, set(self.project.mapLayers()))

    def test_cleanup_recovery_skips_updater_and_busy_loader(self):
        self.loader.busy = True
        self.official.setEnabled(False)
        with patch('caumax_consulta.base_layers.QMessageBox.warning') as warning:
            ensure_base_layers(self.plugin, warn=False)
            warning.assert_not_called()
        self.assertEqual(self.events, [])
        self.assertEqual([n.name() for n in self.root.children()], ['Google Terrain'])
        self.loader.busy = False
        self.official.setEnabled(True)
        ensure_base_layers(self.plugin, warn=False)
        self.assertEqual(self.events, ['official', 'references'])
        self.assertEqual([n.name() for n in self.root.children()],
                         ['CAUMAX_CAPAS', ROOT_TITLE, 'Google Terrain'])

    def test_async_catalogue_publishes_once_in_the_correct_position(self):
        manager = SimpleNamespace(addTask=Mock())
        service = next(s for s in maps.WMS_SERVICES if s.service_id == 'corine')
        loader = maps.ReferenceLayerLoader(
            self.plugin.iface, services=(service,), project=self.project,
            layer_factory=lambda uri, title, provider: QgsVectorLayer(
                'Point?crs=EPSG:25830', title, 'memory'))
        self.addCleanup(loader.dispose)
        self.plugin._map_services = loader
        with patch.object(QgsApplication, 'taskManager', return_value=manager):
            ensure_base_layers(self.plugin)
            self.assertTrue(loader.busy)
            ensure_base_layers(self.plugin)
            task = next(iter(loader._tasks))
            self.assertTrue(task.run())
            task.finished(True)
            self.assertFalse(loader.busy)
            ensure_base_layers(self.plugin)
            manager.addTask.assert_called_once()
        self.assertEqual(self.events, ['official'])
        self.assertEqual([n.name() for n in self.root.children()],
                         ['CAUMAX_CAPAS', ROOT_TITLE, 'Google Terrain'])
        self.assertEqual(len(self.root.findGroup(ROOT_TITLE).findLayers()), len(service.layers))
