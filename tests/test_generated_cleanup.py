"""Removing generated layers from QGIS leaves all files on disk intact."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from osgeo import gdal, ogr, osr
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer

from caumax_consulta import generated_cleanup as cleanup
from caumax_consulta import improved_layers, map_services
from caumax_consulta.layer_order import EXPORT_OWNER_PROPERTY


class GeneratedCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = QgsProject()
        self.addCleanup(self.project.clear)

    def raster(self, path, *, product=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        dataset = gdal.GetDriverByName('GTiff').Create(str(path), 3, 3, 1, gdal.GDT_Float32)
        dataset.SetGeoTransform((300000, 5, 0, 4700000, 0, -5))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        dataset.SetProjection(crs.ExportToWkt())
        dataset.GetRasterBand(1).Fill(100)
        if product is not None:
            dataset.SetMetadataItem('HIDROCAUMAX_PRODUCT', product)
        dataset = None
        layer = QgsRasterLayer(str(path), path.stem, 'gdal')
        self.assertTrue(layer.isValid())
        return layer

    def vector_export(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(path))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        layer = dataset.CreateLayer(path.stem, crs, ogr.wkbLineString)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkt('LINESTRING (300000 4700000,300005 4700005)'))
        self.assertEqual(layer.CreateFeature(feature), ogr.OGRERR_NONE)
        feature = layer = dataset = None
        vector = QgsVectorLayer(str(path), 'Red de drenaje exportada', 'ogr')
        self.assertTrue(vector.isValid())
        return vector

    def test_removes_loaded_results_and_keeps_generated_files_inside_and_outside(self):
        managed = self.root / 'HidroCAUMAX'
        cache = self.root / 'temp_qgis'
        external = self.root / 'trabajos' / 'Proyecto docente'
        official_group = self.project.layerTreeRoot().addGroup('CAUMAX_CAPAS')
        official = self.raster(self.root / 'datos' / 'MDT_original.tif')
        self.project.addMapLayer(official, False)
        official_group.addLayer(official)
        cleanup.register_dataset(Path(official.source()), self.project)
        foreign = self.raster(external / 'MDT_5x5m.tif')
        foreign.setName('HidroCAUMAX · MDT 5 m')
        self.project.addMapLayer(foreign)

        model = self.raster(managed / 'ResolucionMejorada' / 'MDT_25m.tif', product='ELEVATION')
        model.setCustomProperty('HidroCAUMAX/drainage_owner', 'test')
        exported = self.vector_export(external / 'Capas' / 'red.shp')
        legacy = self.raster(external / 'capa_antes_exportada.tif', product='ELEVATION')
        cached = self.raster(cache / 'work' / 'previous_display.tif')
        outputs = (model, exported, legacy, cached)
        for layer in outputs:
            self.project.addMapLayer(layer)
        cleanup.register_dataset(Path(exported.source().split('|', 1)[0]), self.project)
        unloaded = external / 'cierre_no_cargado.shp'
        unloaded.write_bytes(b'export not loaded')
        unloaded.with_suffix('.dbf').write_bytes(b'companion data')
        cleanup.register_dataset(unloaded, self.project)
        for path in (managed / 'CopiasSeguridad' / 'previous.tif',
                     cache / 'work' / 'cache.bin',
                     external / 'Resumen.pdf'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'generated file outside the active layer tree')

        remaining_ids = {official.id(), foreign.id()}
        contents = {path: path.read_bytes() for path in self.root.rglob('*') if path.is_file()}
        registry = self.project.customVariables()
        with (patch.object(cleanup, '_owned_storage_roots', return_value=(managed, cache)),
              patch.object(Path, 'unlink', side_effect=AssertionError('Limpiar capas no elimina archivos'))):
            self.assertEqual(cleanup.clear_loaded_layers(self.project), len(outputs))
            self.assertEqual(cleanup.clear_loaded_layers(self.project), 0)
        self.assertEqual(set(self.project.mapLayers()), remaining_ids)
        self.assertEqual(self.project.customVariables(), registry)
        for path, content in contents.items():
            with self.subTest(path=path):
                self.assertEqual(path.read_bytes(), content)

    def test_detaches_edited_crops_exports_and_legacy_imports_by_ownership(self):
        tree = self.project.layerTreeRoot()
        group = tree.addGroup('HidroCAUMAX mejoradas')
        group.setCustomProperty(improved_layers.GROUP_PROPERTY, True)
        imported = self.raster(self.root / 'legacy' / 'imported.tif')
        imported.setCustomProperty(improved_layers.SOURCE_PROPERTY, 'legacy import')
        self.project.addMapLayer(imported, False)
        group.addLayer(imported)
        # A foreign layer sharing even the same source must keep its own tree node.
        foreign = QgsRasterLayer(imported.source(), 'Mi ráster', 'gdal')
        self.project.addMapLayer(foreign, False)
        group.addLayer(foreign)
        exported = QgsVectorLayer('LineString?crs=EPSG:25830', 'Divisoria exportada', 'memory')
        exported.setCustomProperty(EXPORT_OWNER_PROPERTY, 'HidroCAUMAX')
        self.project.addMapLayer(exported)
        edited = self.raster(self.root / 'another' / 'edited.tif')
        edited.setCustomProperty('HidroCAUMAX/hydrology_edited', True)
        self.project.addMapLayer(edited)
        crop = self.raster(self.root / 'another' / 'crop.tif')
        crop.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po')
        self.project.addMapLayer(crop)
        reference = self.raster(self.root / 'data' / 'reference.tif')
        reference.setCustomProperty(map_services.SERVICE_PROPERTY, 'test')
        reference.setCustomProperty(map_services.LAYER_PROPERTY, 'raster')
        self.project.addMapLayer(reference)
        contents = {Path(layer.source()): Path(layer.source()).read_bytes()
                    for layer in (imported, edited, crop, reference)}
        foreign_id = foreign.id()

        self.assertEqual(cleanup.clear_loaded_layers(self.project), 5)
        self.assertEqual(set(self.project.mapLayers()), {foreign_id})
        self.assertIsNotNone(tree.findLayer(foreign_id))
        self.assertIsNone(tree.findGroup('HidroCAUMAX mejoradas'))
        for path, content in contents.items():
            self.assertEqual(path.read_bytes(), content)


if __name__ == '__main__':
    unittest.main()
