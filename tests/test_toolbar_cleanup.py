"""Exercise the actual QGIS tree and provider release using only temporary GIS files."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from osgeo import gdal
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer

from caumax_consulta import toolbar_cleanup as cleanup
from caumax_consulta.map_services import ROOT_PROPERTY, ROOT_TITLE


class ToolbarCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'HidroCAUMAX'
        self.root.mkdir()
        self.project = QgsProject()
        self.addCleanup(self.project.clear)
        self.tree = self.project.layerTreeRoot()
        nested = self.tree.addGroup('Otras capas')
        official = nested.addGroup('CAUMAX_CAPAS')
        refs = self.tree.addGroup(ROOT_TITLE)
        refs.setCustomProperty(ROOT_PROPERTY, 'v1')
        self.original = self.raster(self.root / 'base.tif', official)
        self.original_id = official.findLayers()[0].layerId()
        self.add(QgsVectorLayer('Point', 'Referencia', 'memory'), refs)
        self.add(QgsVectorLayer('Point', 'Google Terrain', 'memory'), nested)
        self.add(QgsRasterLayer(str(self.original), 'Copia de base', 'gdal'), nested)
        self.output = self.raster(self.root / 'resultado.tif', nested)
        self.external = self.raster(self.root.parent / 'externo.tif', nested)
        self.unrelated = self.root / 'sin cargar.tif'
        self.unrelated.write_bytes(b'prueba')
        self.add(QgsVectorLayer('Point', 'Capa manual', 'memory'), self.tree)
        self.before = Mock()
        self.confirm = Mock(return_value=True)
        for key, value in {
            'QgsProject': Mock(instance=Mock(return_value=self.project)),
            'results_root': Mock(return_value=self.root),
            '_confirm': self.confirm,
            'ensure_base_layers': Mock(),
            '_cancel_plugin_tasks': Mock(),
        }.items():
            change = patch.object(cleanup, key, value)
            change.start()
            self.addCleanup(change.stop)

    def add(self, layer, group):
        self.assertTrue(layer.isValid())
        self.project.addMapLayer(layer, False)
        group.addLayer(layer)

    def raster(self, path, group):
        ds = gdal.GetDriverByName('GTiff').Create(str(path), 3, 3, 1, gdal.GDT_Byte)
        ds.SetGeoTransform((100., 1., 0., 200., 0., -1.))
        ds.GetRasterBand(1).Fill(5)
        ds = None
        self.add(QgsRasterLayer(str(path), path.name, 'gdal'), group)
        return path

    def clean(self):
        return cleanup.clear_toolbar(None, None, None, self.before)

    def test_explicit_cleanup_releases_providers_and_keeps_shared_and_external_files(self):
        message = self.clean()
        self.assertIn('Capas retiradas de QGIS: 4.', message)
        self.assertEqual([n.name() for n in self.tree.children()],
                         ['CAUMAX_CAPAS', ROOT_TITLE, 'Google Terrain'])
        self.assertTrue(all(n.itemVisibilityChecked() for n in self.tree.children()))
        self.assertEqual(len(self.project.mapLayers()), 3)
        self.assertTrue(self.project.mapLayer(self.original_id).isValid())
        self.assertFalse(self.output.exists(), message)
        for file in (self.original, self.external, self.unrelated):
            self.assertTrue(file.is_file())
        self.assertIn('No hay capas', self.clean())
        self.confirm.assert_called_once()

    def test_clark_disposal_must_not_remove_a_frame_moved_into_the_base(self):
        plugin = Mock()
        panel = plugin._clark_dialog.animation
        panel._raster_id = self.original_id
        panel._point_id = self.project.mapLayersByName('Capa manual')[0].id()
        def release():
            self.assertIsNone(panel._raster_id)
            self.assertIsNotNone(panel._point_id)
            self.project.removeMapLayer(panel._point_id)
        cleanup.clear_toolbar(plugin, None, None, release)
        self.assertTrue(self.project.mapLayer(self.original_id).isValid())
        self.assertTrue(self.original.is_file())
        self.assertFalse(self.output.exists())

    def test_cancel_keeps_tree_and_disk_untouched(self):
        self.confirm.return_value = False
        before = self.tree.dump()
        self.assertIsNone(self.clean())
        self.assertEqual(self.tree.dump(), before)
        self.assertTrue(self.output.is_file())
        self.before.assert_not_called()

    def test_changes_during_confirmation_abort_the_cleanup(self):
        def changed(*args):
            self.add(QgsVectorLayer('Point', 'Nueva', 'memory'), self.tree)
            return True
        self.confirm.side_effect = changed
        self.assertIn('cambiaron', self.clean())
        self.assertTrue(self.output.is_file())
        self.before.assert_not_called()
