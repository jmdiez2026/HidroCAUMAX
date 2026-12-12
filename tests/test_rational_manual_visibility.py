"""Use actual QGIS layer-tree nodes to verify manual-mode visibility."""

import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from qgis.PyQt import sip
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

from caumax_consulta.native_layers_view import TERRAIN_PROPERTY
from caumax_consulta.rational_manual_visibility import ManualVisibility


class ManualVisibilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.root = self.project.layerTreeRoot()
        self.official = self.root.addGroup('CAUMAX_CAPAS')
        self.canvas = Mock()
        self.mode = ManualVisibility(self.project, SimpleNamespace(mapCanvas=lambda: self.canvas))

    def tearDown(self):
        self.mode.restore()
        sip.delete(self.project)

    def layer(self, group, title, checked=True):
        layer = QgsVectorLayer('LineString?crs=EPSG:25830', title, 'memory')
        self.project.addMapLayer(layer, False)
        node = group.addLayer(layer)
        node.setItemVisibilityChecked(checked)
        return node

    def test_native_layer_and_only_that_layer_are_hidden_and_restored(self):
        network = self.layer(self.official, 'Red 10 km²')
        rivers = self.layer(self.official, 'Ríos')
        other = self.layer(self.root.addGroup('Resultados'), 'Red 10 km²')
        terrain = self.layer(self.root, 'Google Terrain')
        self.official.setExpanded(False)
        self.mode.activate()
        self.mode.activate()
        self.assertFalse(network.itemVisibilityChecked())
        self.assertTrue(all(node.isVisible() for node in (rivers, other, terrain)))
        self.assertFalse(self.official.isExpanded())
        self.canvas.refresh.assert_called_once()
        self.mode.restore()
        self.mode.restore()
        self.assertTrue(network.isVisible())
        self.assertTrue(terrain.isVisible())
        self.assertEqual(self.canvas.refresh.call_count, 2)

    def test_group_children_keep_their_own_states_and_nested_relief_is_restored(self):
        network = self.official.addGroup('Hidrografía').addGroup('Red 10 km2')
        small = self.layer(network, 'Red 10 - 50 km²')
        large = self.layer(network, 'Red > 50 km²', False)
        basemaps = self.root.addGroup('Fondos')
        terrain = self.layer(basemaps, 'Google Relieve', False)
        basemaps.setItemVisibilityChecked(False)
        self.mode.activate()
        self.assertFalse(network.itemVisibilityChecked())
        self.assertFalse(small.isVisible())
        self.assertTrue(small.itemVisibilityChecked())
        self.assertFalse(large.itemVisibilityChecked())
        self.assertTrue(terrain.isVisible())
        self.mode.restore()
        self.assertFalse(basemaps.itemVisibilityChecked())
        self.assertFalse(terrain.itemVisibilityChecked())
        self.assertTrue(small.isVisible())
        self.assertFalse(large.isVisible())

    def test_no_layer_is_created_and_user_visibility_edits_are_preserved(self):
        hidden = self.layer(self.official, 'RED 10 km^2', False)
        self.mode.activate()
        self.assertEqual(len(self.project.mapLayers()), 1)
        self.mode.restore()
        self.assertFalse(hidden.itemVisibilityChecked())
        hidden.setItemVisibilityChecked(True)
        self.mode.activate()
        hidden.setItemVisibilityChecked(True)
        hidden.setItemVisibilityChecked(False)
        self.mode.restore()
        self.assertFalse(hidden.itemVisibilityChecked())

    def test_exclusive_basemap_selection_and_a_subsequent_user_override(self):
        bases = self.root.addGroup('Fondos')
        previous = self.layer(bases, 'Satélite')
        terrain = self.layer(bases, 'Relieve renombrado', False)
        terrain.layer().setCustomProperty(TERRAIN_PROPERTY, True)
        third = self.layer(bases, 'Cartografía', False)
        bases.setIsMutuallyExclusive(True, 0)
        self.mode.activate()
        self.assertTrue(terrain.isVisible())
        self.mode.restore()
        self.assertTrue(previous.isVisible())
        self.assertFalse(terrain.isVisible())
        self.mode.activate()
        third.setItemVisibilityChecked(True)
        self.mode.restore()
        self.assertTrue(third.isVisible())
        self.assertFalse(previous.isVisible())

    def test_removing_the_layer_or_clearing_the_project_is_safe(self):
        network = self.layer(self.official, 'Red 10 km²')
        self.mode.activate()
        self.project.removeMapLayer(network.layer().id())
        self.mode.restore()
        self.layer(self.official, 'Red 10 km²')
        self.mode.activate()
        self.project.clear()
        self.mode.restore()
        self.assertFalse(self.project.mapLayers())
