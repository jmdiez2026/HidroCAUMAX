"""Use a private QGIS project and synthetic rasters only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from osgeo import gdal
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsGeometry, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsVectorLayer)
from qgis.PyQt.QtCore import QTimer

from caumax_consulta import generated_cleanup as cleanup, group_cleanup as groups
from caumax_consulta import clean_layers_ui as ui, po_layer_group


class GroupCleanupTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.project = QgsProject()
        self.addCleanup(self.project.clear)
        self.root = self.project.layerTreeRoot()
        self.before = Mock()
        self.store = None
        self.patch('caumax_consulta.storage_layout.results_root', return_value=self.base)
        self.patch('caumax_consulta.group_cleanup.mkdtemp', return_value=str(self.base / 'frames'))
        self.patch('caumax_consulta.generated_cleanup._cancel_plugin_tasks')
        self.patch('caumax_consulta.generated_cleanup._clear_native_rational_overlays')
        self.patch('caumax_consulta.delineation_cleanup._participants', new=())
        self.patch('caumax_consulta.delineation_cleanup._dialogs', new=())
        self.patch('caumax_consulta.delineation_cleanup.clear_canvas_overlays')

    def patch(self, name, **kwargs):
        p = patch(name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def raster(self, path, product='PO_INTERNAL_CLIP'):
        path.parent.mkdir(parents=True, exist_ok=True)
        ds = gdal.GetDriverByName('GTiff').Create(str(path), 8, 8, 1, gdal.GDT_Float32)
        ds.SetGeoTransform((450000, 5, 0, 4450000, 0, -5))
        ds.SetProjection(QgsCoordinateReferenceSystem('EPSG:25830').toWkt())
        ds.SetMetadataItem('HIDROCAUMAX_PRODUCT', product)
        ds.GetRasterBand(1).Fill(17.)
        ds = None
        layer = QgsRasterLayer(str(path), 'Nombre cambiado por el usuario', 'gdal')
        self.assertTrue(layer.isValid())
        return layer

    def crop(self, register=True, name=None):
        path = self.base/'PoRecortes'/(name or f'Po_Cuenca_{uuid4().hex}_25x25.tif')
        layer = self.raster(path)
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po_internal')
        po_layer_group.add(self.project, layer)
        if register:
            cleanup.register_dataset(path, self.project)
        return path

    def animate(self):
        group = self.root.insertGroup(0, groups.ANIMATION_GROUP)
        timer = QTimer()
        timer.start(500)
        self.addCleanup(timer.stop)
        self.store = groups.AnimationFrames(self.project, timer)
        frame = Path(self.store.name)/'frame-14.tif'
        dem = self.base/'MDT.tif'
        for path, kind in ((frame, 'CLARK_MODCLARK'), (dem, 'MDT')):
            layer = self.raster(path, kind)
            layer.setCustomProperty('HidroCAUMAX/clark_modclark', True)
            self.project.addMapLayer(layer, False)
            group.insertLayer(0, layer)
        self.store.remember(frame)
        return frame, dem

    def run_cleanup(self, answer, *, interactive=True):
        def release():
            self.before()
            if self.store:
                # The actual animation dialog unloads its raster before dispose.
                self.project.removeMapLayers([layer.id() for layer in self.project.mapLayers().values()
                                              if layer.customProperty('HidroCAUMAX/clark_modclark', False)])
                self.store.cleanup()

        def decide(parent, paths):
            self.assertTrue(all(path.is_relative_to(self.base) for path in paths))
            if self.store:
                self.assertFalse(self.store.timer.isActive())
            return answer() if callable(answer) else answer
        with patch.object(QgsProject, 'instance', return_value=self.project), \
                patch.object(ui, '_choose_cleanup', side_effect=decide) as confirm:
            message = ui.confirm_cleanup(None, delete_group_files=interactive, before_clear=release)
        return message, confirm

    def test_explicit_delete_both_groups_preserves_original_and_foreign_file(self):
        frame, dem = self.animate()
        unrelated = frame.with_name('notas.txt')
        unrelated.write_text('archivo ajeno')
        crop = self.crop()
        message, confirm = self.run_cleanup(True)
        confirm.assert_called_once()
        self.assertIn('Archivos borrados: 2', message)
        self.assertFalse(crop.exists())
        self.assertFalse(frame.exists())
        self.assertTrue(dem.is_file())
        self.assertTrue(unrelated.is_file())
        self.assertIsNone(self.root.findGroup(groups.ANIMATION_GROUP))
        self.assertIsNone(self.root.findGroup(groups.PO_GROUP))
        self.assertNotIn(str(crop.resolve()), cleanup._registry(self.project))

    def test_cancel_does_not_close_or_change_layers(self):
        frame, _ = self.animate()
        crop = self.crop()
        ids = set(self.project.mapLayers())
        self.assertIsNone(self.run_cleanup(None)[0])
        self.before.assert_not_called()
        self.assertEqual(ids, set(self.project.mapLayers()))
        self.assertTrue(self.store.timer.isActive())
        self.assertTrue(frame.exists() and crop.exists())

    def test_unload_only_preserves_both_files(self):
        frame, _ = self.animate()
        crop = self.crop()
        self.run_cleanup(False)
        self.assertFalse(self.project.mapLayers())
        self.assertTrue(frame.exists() and crop.exists())

    def test_automatic_open_never_asks_or_deletes_crops(self):
        crop = self.crop()
        self.run_cleanup(True, interactive=False)[1].assert_not_called()
        self.assertTrue(crop.exists())

    def test_saved_modified_external_and_shared(self):
        saved = self.crop()
        cleanup.preserve_group_files(self.project)
        original = self.crop(register=False)
        exported = self.crop(name='Po elegido por el usuario.tif')
        shared = self.crop()
        copy = QgsRasterLayer(str(shared), 'Copia del usuario', 'gdal')
        self.project.addMapLayer(copy)
        external_id = copy.id()
        group = self.root.findGroup(groups.PO_GROUP)
        other = QgsVectorLayer('Point?crs=EPSG:25830', 'HidroCAUMAX · Umbral P₀', 'memory')
        self.project.addMapLayer(other, False)
        group.insertLayer(0, other)
        modified = self.crop()

        def replace_before_accepting():
            import os
            stat = modified.stat()
            os.utime(modified, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
            return True

        self.run_cleanup(replace_before_accepting)
        self.assertTrue(all(path.exists() for path in (saved, original, exported, modified, shared)))
        self.assertIsNotNone(self.project.mapLayer(external_id))
        self.assertEqual(group.findLayers()[0].layerId(), other.id())

    def test_unrelated_group_and_marked_empty_group(self):
        official = self.root.insertGroup(0, groups.ANIMATION_GROUP)
        layer = QgsVectorLayer('Point', 'Cierre · caudal medio del intervalo', 'memory')
        self.project.addMapLayer(layer, False)
        official.insertLayer(0, layer)
        po_layer_group.group(self.project)
        self.run_cleanup(True)[1].assert_not_called()
        self.assertIsNone(self.root.findGroup(groups.PO_GROUP))
        self.assertEqual(self.root.findGroup(groups.ANIMATION_GROUP), official)
        self.assertTrue(official.findLayers())

    def test_real_po_preview_and_alpha_are_retired_together(self):
        from caumax_consulta.po_clip import publish_clipped_raster, CLIP_VIEW_FILES_PROPERTY
        path = self.base/'PoRecortes'/f'Po_Cuenca_{uuid4().hex}.tif'
        raw = self.raster(path)
        geometry = QgsGeometry.fromRect(QgsRectangle(450005, 4449970, 450035, 4449995))
        view = (geometry.asWkb(), raw.crs().toWkt())
        del raw
        layer = publish_clipped_raster(path, 'po_internal', project=self.project, view_geometry=view)
        views = [Path(p) for p in layer.customProperty(CLIP_VIEW_FILES_PROPERTY)]
        self.assertEqual(len(views), 2)
        message, confirm = self.run_cleanup(True)
        confirm.assert_called_once()
        self.assertFalse(any(p.exists() for p in [path, *views]), message)

    def test_saved_qgis_source_never_offered_for_removal(self):
        crop = self.crop()
        frame, _ = self.animate()
        self.assertTrue(self.project.write(str(self.base/'proyecto.qgs')))
        self.run_cleanup(True)[1].assert_not_called()
        self.assertTrue(crop.exists() and frame.exists())

    def test_siose_preview_tracks_both_generated_views(self):
        from caumax_consulta.siose_controls import SioseControls
        path = self.base/'PoRecortes'/f'Po_SIOSE_AR_{uuid4().hex}.recorte.tif'
        raw = self.raster(path)
        geometry = QgsGeometry.fromRect(QgsRectangle(450005, 4449970, 450035, 4449995))
        basin = SimpleNamespace(geometry_wkb=geometry.asWkb(), crs_wkt=raw.crs().toWkt())
        del raw
        control = SimpleNamespace(
            project=self.project, layer=lambda _: None, style=None,
            parent=SimpleNamespace(analysis=basin, _track_working_crop=Mock()),
            w=SimpleNamespace(po_soil_choice=lambda: {'active':'igme'}),
            buffer=SimpleNamespace(isChecked=lambda: False),
            publish=lambda kind, layer: po_layer_group.add(self.project, layer))
        SioseControls.display(control, path, 100, generated=True)
        files = set(map(Path, cleanup.group_files(self.project)))
        self.assertTrue(set(p.suffix for p in files) >= {'.tif', '.vrt'})
        self.assertTrue(any(p.name.endswith('_alfa.tif') for p in files))
        message, confirm = self.run_cleanup(True)
        confirm.assert_called_once()
        self.assertFalse(any(p.exists() for p in files), message)
