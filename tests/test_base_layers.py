"""Exercise the actual QGIS tree and registry with a private, offline project."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QAction, QMenu
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapCanvas

from caumax_consulta import map_services as maps
from caumax_consulta.base_layers import ensure_base_layers, protected_nodes
from caumax_consulta.layer_order import create_result_group
from caumax_consulta.map_services import ROOT_PROPERTY, ROOT_TITLE
from caumax_consulta.native_layers_view import TERRAIN_PROPERTY
from caumax_consulta.native_plugin import NativeCaumaxPlugin
from caumax_consulta.terrain_fallback import FALLBACK_PROPERTY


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
        group = self.root.addGroup('CAUMAX_CAPAS')
        self.add_layer(group, 'Red')
        self.add_layer(group.addGroup('Cartografía'), 'Mapas raster del IGN')

    def load_references(self):
        self.events.append('references')
        if self.root.findGroup(ROOT_TITLE) is not None:
            return
        group = self.root.addGroup(ROOT_TITLE)
        group.setCustomProperty(ROOT_PROPERTY, 'v1')
        self.add_layer(group, 'Referencia').setItemVisibilityChecked(False)

    def test_logo_is_repeatable_and_keeps_child_visibility(self):
        click = NativeCaumaxPlugin._load_native_caumax_layers
        click(self.plugin)
        self.assertEqual(self.events, ['update', 'official', 'references'])
        initial_ids = set(self.project.mapLayers())
        self.assertEqual(len(initial_ids), 4)
        official = self.root.findGroup('CAUMAX_CAPAS')
        self.assertTrue(official.itemVisibilityChecked())
        self.assertTrue(all(not node.itemVisibilityChecked() for node in official.findLayers()))
        ign = official.findGroup('Cartografía').findLayers()[0]
        ign.setItemVisibilityChecked(True)
        self.assertTrue(ign.isVisible())
        for node in self.root.children():
            node.setItemVisibilityChecked(False)
        click(self.plugin)
        self.assertEqual(self.events, ['update', 'official', 'references', 'update', 'references'])
        self.assertEqual(initial_ids, set(self.project.mapLayers()))
        self.assertEqual([n.name() for n in self.root.children()],
                         [ROOT_TITLE, 'CAUMAX_CAPAS', 'Google Terrain'])
        self.assertEqual(protected_nodes(self.project), tuple(self.root.children()))
        self.assertTrue(all(node.isVisible() for node in self.root.children()))
        self.assertFalse(self.root.findGroup(ROOT_TITLE).findLayers()[0].itemVisibilityChecked())
        self.assertTrue(ign.isVisible())
        create_result_group(self.project, 'Delineado', 20)
        self.assertEqual([n.name() for n in self.root.children()],
                         ['Delineado', ROOT_TITLE, 'CAUMAX_CAPAS', 'Google Terrain'])

    def test_logo_initializes_an_unframed_map_with_terrain_and_preserves_a_later_view(self):
        canvas = QgsMapCanvas()
        self.addCleanup(canvas.deleteLater)
        canvas.setAttribute(Qt.WA_DontShowOnScreen)
        canvas.resize(960, 450)
        canvas.freeze(True)
        bridge = QgsLayerTreeMapCanvasBridge(self.root, canvas)
        bridge.setAutoSetupOnFirstLayer(False)
        self.plugin.iface.mapCanvas = lambda: canvas
        click = NativeCaumaxPlugin._load_native_caumax_layers

        # Affected projects already have Terrain ticked and an uninitialized view.
        ensure_base_layers(self.plugin)
        terrain = self.root.findLayers()[-1].layer()
        self.assertTrue(self.root.findLayer(terrain.id()).isVisible())
        self.assertFalse(self.project.crs().isValid())
        self.assertTrue(canvas.extent().isEmpty())

        click(self.plugin)
        bridge.setCanvasLayers()
        target = QgsCoordinateReferenceSystem('EPSG:25830')
        self.assertEqual(canvas.mapSettings().destinationCrs(), target)
        self.assertEqual(self.project.crs(), target)
        transform = QgsCoordinateTransform(QgsCoordinateReferenceSystem('EPSG:4326'), target, self.project)
        self.assertTrue(canvas.extent().contains(transform.transform(QgsPointXY(-3.7, 40.4))))
        self.assertIn(terrain, canvas.layers())

        canvas.setExtent(QgsRectangle(100000, 5900000, 130000, 5920000))
        canvas.setRotation(24)
        extent = QgsRectangle(canvas.extent())
        click(self.plugin)
        self.assertEqual(canvas.extent(), extent)
        self.assertEqual(canvas.rotation(), 24)
        self.assertEqual(canvas.mapSettings().destinationCrs(), target)

    def test_logo_and_cleanup_keep_the_active_ign_fallback(self):
        click = NativeCaumaxPlugin._load_native_caumax_layers
        click(self.plugin)
        terrain = self.root.children()[-1]
        terrain.setItemVisibilityChecked(False)
        relief = self.add_layer(self.root, 'Relieve sombreado · Topónimos IGN')
        relief.layer().setCustomProperty(FALLBACK_PROPERTY, True)
        official = self.root.findGroup('CAUMAX_CAPAS')
        official.setItemVisibilityChecked(False)
        click(self.plugin)
        ensure_base_layers(self.plugin, warn=False)
        self.assertTrue(official.isVisible())
        self.assertFalse(terrain.isVisible())
        self.assertTrue(relief.isVisible())
        self.assertEqual(protected_nodes(self.project)[-2:], (terrain, relief))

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
                         ['Análisis', ROOT_TITLE, 'CAUMAX_CAPAS', 'Google Terrain'])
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
                         [ROOT_TITLE, 'CAUMAX_CAPAS', 'Google Terrain'])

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
                         [ROOT_TITLE, 'CAUMAX_CAPAS', 'Google Terrain'])
        self.assertEqual(len(self.root.findGroup(ROOT_TITLE).findLayers()), len(service.layers))

        # A project may contain some references from an earlier session.
        kept, missing = self.root.findGroup(ROOT_TITLE).findLayers()
        kept.parent().setItemVisibilityChecked(True)
        kept.setItemVisibilityChecked(True)
        removed_id = missing.layerId()
        removed_key = missing.layer().customProperty(maps.LAYER_PROPERTY)
        self.project.removeMapLayer(removed_id)
        existing_ids = set(self.project.mapLayers())
        click = NativeCaumaxPlugin._load_native_caumax_layers
        with patch.object(QgsApplication, 'taskManager', return_value=manager):
            click(self.plugin)
            self.assertTrue(loader.busy)
            click(self.plugin)
            self.assertEqual(manager.addTask.call_count, 2)
            task = next(iter(loader._tasks))
            self.assertEqual(tuple(spec.layer_id for _, specs in task.pending for spec in specs),
                             (removed_key,))
            self.assertTrue(task.run())
            task.finished(True)
            click(self.plugin)
            self.assertEqual(manager.addTask.call_count, 2)
        self.assertTrue(existing_ids <= set(self.project.mapLayers()))
        self.assertEqual(len(self.project.mapLayers()), len(existing_ids) + 1)
        self.assertTrue(kept.isVisible())
