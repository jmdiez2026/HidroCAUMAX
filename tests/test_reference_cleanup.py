"""Explicit cleanup detaches reference maps while preserving their sources."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from osgeo import gdal
from qgis.PyQt.QtCore import QCoreApplication, QEvent
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer

from caumax_consulta import generated_cleanup as cleanup, map_services as maps
from caumax_consulta.delineation_cleanup import clear_delineations


class ReferenceCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / 'reference.tif'
        dataset = gdal.GetDriverByName('GTiff').Create(str(self.path), 3, 3, 1, gdal.GDT_Byte)
        dataset.SetGeoTransform((0, 5, 0, 15, 0, -5))
        dataset.GetRasterBand(1).Fill(10)
        dataset = None
        self.project = QgsProject()
        self.addCleanup(self.project.clear)

    def references(self):
        group = self.project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        group.setCustomProperty(maps.ROOT_PROPERTY, 'v1')
        po = QgsRasterLayer(str(self.path), 'Po España', 'gdal')
        po.setCustomProperty(maps.SERVICE_PROPERTY, 'po_clc2000')
        po.setCustomProperty(maps.LAYER_PROPERTY, 'runoff_threshold')
        self.project.addMapLayer(po, False)
        group.addLayer(po)
        satellite = QgsVectorLayer('Point?crs=EPSG:25830', 'Google Satellite', 'memory')
        satellite.setCustomProperty(maps.SERVICE_PROPERTY, 'google_satellite')
        satellite.setCustomProperty(maps.LAYER_PROPERTY, 'satellite')
        self.project.addMapLayer(satellite)
        return group

    def loader(self, project):
        loader = maps.ReferenceLayerLoader(SimpleNamespace(messageBar=lambda: None),
            project=project, services=(maps.WMS_SERVICES[-1],),
            layer_factory=lambda uri, title, provider: QgsRasterLayer(str(self.path), title, 'gdal'))
        self.addCleanup(loader.dispose)
        return loader

    def test_reference_only_cleanup_removes_group_and_satellite_keeps_data(self):
        self.references()
        original = self.path.read_bytes()
        cleanup.register_dataset(self.path, self.project)
        self.assertEqual(cleanup.clear_loaded_layers(self.project), 2)
        self.assertFalse(self.project.mapLayers())
        self.assertFalse(self.project.layerTreeRoot().children())
        self.assertEqual(self.path.read_bytes(), original)

    def test_foreign_layer_in_reference_group_and_shared_source_survive(self):
        group = self.references()
        foreign = QgsRasterLayer(str(self.path), 'Po España', 'gdal')
        self.project.addMapLayer(foreign, False)
        group.addLayer(foreign)
        cleanup.register_dataset(self.path, self.project)
        self.assertEqual(cleanup.clear_loaded_layers(self.project), 2)
        self.assertEqual(list(self.project.mapLayers()), [foreign.id()])
        self.assertEqual(group.findLayers()[0].layerId(), foreign.id())
        self.assertTrue(self.path.exists())

    def test_automatic_new_basin_cleanup_preserves_references(self):
        self.references()
        identifiers = set(self.project.mapLayers())
        clear_delineations(close_dialogs=True, project=self.project)
        self.assertEqual(set(self.project.mapLayers()), identifiers)

    def test_pending_load_is_cancelled_only_in_target_project_and_late_results_stay_out(self):
        loader = self.loader(self.project)
        other_project = QgsProject()
        self.addCleanup(other_project.clear)
        other = self.loader(other_project)
        with patch.object(maps.QgsApplication, 'taskManager',
                          return_value=SimpleNamespace(addTask=Mock())):
            loader.load()
            other.load()
            task = next(iter(loader._tasks))
            self.assertTrue(task.run())
            self.assertTrue(maps.references_loading(self.project))
            self.assertEqual(cleanup.clear_loaded_layers(self.project), 0)
            self.assertTrue(task.isCanceled())
            self.assertFalse(loader.busy)
            self.assertTrue(other.busy)
            task.finished(True)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            self.assertFalse(self.project.mapLayers())
            loader.load()
            retry = next(iter(loader._tasks))
            self.assertTrue(retry.run())
            retry.finished(True)
            self.assertTrue(loader.has_references)
        other.cancel()
        for task in tuple(other._retiring):
            task.finished(False)

    def test_cleanup_also_prunes_empty_nested_reference_groups(self):
        root = self.project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        root.setCustomProperty(maps.ROOT_PROPERTY, 'v1')
        child = root.addGroup('SNCZI')
        child.setCustomProperty(maps.SERVICE_PROPERTY, 'snczi')
        self.assertEqual(cleanup.clear_loaded_layers(self.project), 0)
        self.assertFalse(self.project.layerTreeRoot().children())


if __name__ == '__main__':
    unittest.main()
