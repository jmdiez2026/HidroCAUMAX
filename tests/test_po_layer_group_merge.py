"""Keep one tree group across repeated calculations and project restoration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from qgis.core import QgsApplication, QgsProject, QgsVectorLayer

from caumax_consulta import po_layer_group as po


class PoTreeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.project = QgsProject()
        self.addCleanup(self.project.clear)
        self.root = self.project.layerTreeRoot()

    def layer(self, group, title, *, managed=True):
        layer = QgsVectorLayer('Point?crs=EPSG:25830', title, 'memory')
        if managed:
            layer.setCustomProperty('HidroCAUMAX/clc2000_basin_clip', 'basin')
        self.project.addMapLayer(layer, False)
        return group.addLayer(layer)

    def test_merge_hidden_legacy_and_active_groups(self):
        hidden = self.root.addGroup(po.NAME)
        old = self.layer(hidden, 'CLC anterior')
        old.setCustomProperty('user/note', 'retained')
        old_id = old.layerId()
        hidden.setItemVisibilityChecked(False)
        active = self.root.addGroup(po.NAME)
        current = self.layer(active, 'CLC actual')
        empty = self.root.addGroup(po.NAME)
        empty.setCustomProperty('HidroCAUMAX/result_group_v1', 'po')
        self.assertEqual(po.group(self.project), active)
        self.assertEqual(self.root.children(), [active])
        self.assertTrue(current.isVisible())
        self.assertFalse(active.findLayer(old_id).isVisible())
        self.assertEqual(active.findLayer(old_id).customProperty('user/note'), 'retained')
        self.assertEqual(len(self.project.mapLayers()), 2)
        self.assertEqual(po.group(self.project), active)
        self.assertEqual(len(active.children()), 2)

    def test_user_group_and_external_nodes_are_untouched(self):
        other = self.root.addGroup(po.NAME)
        foreign = self.layer(other, 'Ajena', managed=False)
        other.setItemVisibilityChecked(False)
        active = po.group(self.project)
        self.assertNotEqual(active, other)
        mixed = self.root.addGroup('HidroCAUMAX · Umbral P₀')
        nested = mixed.addGroup('Del usuario')
        node = self.layer(mixed, 'Resultado')
        key = node.layerId()
        self.assertEqual(po.group(self.project), active)
        self.assertEqual(list(mixed.children()), [nested])
        self.assertEqual(other.children(), [foreign])
        self.assertFalse(other.itemVisibilityChecked())
        self.assertIsNotNone(active.findLayer(key))
        self.assertEqual(len(self.project.mapLayers()), 2)

    def test_reopening_does_not_duplicate_a_layer_or_group(self):
        layer = self.layer(self.root, 'Umbral Po').layer()
        first = po.place(self.project, layer)
        first.parent().setItemVisibilityChecked(False)
        second = po.place(self.project, layer)
        self.assertEqual(first, second)
        self.assertTrue(second.isVisible())
        self.assertEqual(self.root.children(), [first.parent()])
        other = self.root.addGroup(po.NAME)
        other.addLayer(layer)
        self.assertEqual(po.place(self.project, layer), first)
        self.app.processEvents()
        self.assertEqual(len(self.root.children()), 1)
        self.assertEqual(len(self.root.findLayers()), 1)
        self.assertEqual(self.project.mapLayer(layer.id()), layer)

    def test_restore_keeps_one_group_without_losing_registered_layers(self):
        from caumax_consulta.project_map import capture_map, restore_map
        with TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            for title in ('Grupo A', 'Grupo B'):
                self.layer(self.root.addGroup(po.NAME), title)
            data = capture_map(self.project, Path(folder))
            self.assertEqual(len(data['groups']), 2)
            self.project.clear()
            restored = restore_map(self.project, data)
            self.assertEqual(len(self.root.children()), 1)
            self.assertEqual({layer.name() for layer in restored}, {'Grupo A', 'Grupo B'})
            self.assertEqual(len(self.root.findLayers()), 2)
            self.project.clear()
