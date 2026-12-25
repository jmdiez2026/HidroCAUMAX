"""Retain the last working P₀ map only until its successor is ready."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import numpy as np
from osgeo import gdal
from qgis.core import QgsProject, QgsRasterLayer, QgsSingleBandPseudoColorRenderer, QgsVectorLayer

import test_basin_hydrology_dialog as hydrology
from caumax_consulta import po_clip
from caumax_consulta.generated_cleanup import register_dataset
from caumax_consulta.storage_layout import results_directory


class PoReplacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hydrology.BasinHydrologyDialogTests.setUpClass()

    def setUp(self):
        results = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(results.cleanup)
        self.root = Path(results.name)
        private = patch('caumax_consulta.storage_layout.WINDOWS_RESULTS_ROOT', results.name)
        private.start()
        self.addCleanup(private.stop)
        self.fixture = f = hydrology.BasinHydrologyDialogTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        self.dialog = d = f.dialog
        self.widget = d.basin_hydrology_widget
        self.project = QgsProject.instance()
        d.iface.messageBar = lambda: Mock()
        d.iface.setActiveLayer = Mock()
        d._po_auto_preview.started = True
        self.sources = {}
        for source, value in (('adr100', 20.), ('miteco500', 30.)):
            filename = Path(f.sources['po_sources'][source]).name
            self.sources[source] = f.raster(filename, np.full((5, 5), value), gdal.GDT_Float32, -9999)

    def start_crop(self, source):
        d, w = self.dialog, self.widget
        w.set_po_source(source, user=True)
        kind = d._po_kind(source)
        name = 'p0' if kind == 'po' else 'po500'
        w.set_result(name, self.fixture.stats(20. if name == 'p0' else 30., path=str(self.sources[source])))
        d._po_auto_preview.sync()
        task = getattr(d, '_' + kind + '_clip_task')
        self.assertIsInstance(task, po_clip.PoClipTask)
        return task

    def complete(self, source):
        task = self.start_crop(source)
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        layer = self.dialog._active_clip_layer(task.kind)
        self.assertIsNotNone(layer)
        self.assertEqual(po_clip.clip_layer_path(layer), task.path)
        return layer

    def family(self, layer):
        return [po_clip.clip_layer_path(layer), *map(Path, layer.customProperty(po_clip.CLIP_VIEW_FILES_PROPERTY, []))]

    def test_failed_or_cancelled_replacement_preserves_map_until_success(self):
        old = self.complete('miteco500')
        key, files = old.id(), self.family(old)
        self.assertEqual(len(files), 3)
        task = self.start_crop('adr100')
        task.cancel()
        task.finished(False)
        self.assertTrue(self.project.mapLayer(key))
        self.assertTrue(all(path.is_file() for path in files))
        self.dialog._po_auto_preview.failed = None
        new = self.complete('adr100')
        self.assertIsNone(self.project.mapLayer(key))
        self.assertIn('30,00 mm', self.widget.po_miteco_label.text())
        self.assertIn('Referencia', self.widget.po_miteco_statistics_label.text())
        self.assertIn('20,00 mm', self.widget.p0_label.text())
        self.assertIsNone(self.widget.snapshot()['po_miteco_result'])
        self.assertFalse(any(path.exists() for path in files))
        self.assertTrue(all(path.is_file() for path in self.family(new)))
        self.assertTrue(all(path.is_file() for path in self.sources.values()))

    def test_saved_files_and_shared_copy_survive(self):
        old = self.complete('adr100')
        files = self.family(old)
        self.dialog._preserve_working_crops()
        new = self.complete('miteco500')
        self.assertTrue(all(path.is_file() for path in files))
        clip = po_clip.clip_layer_path(new)
        shared = QgsRasterLayer(str(clip), 'Otra capa', 'gdal')
        self.project.addMapLayer(shared)
        self.complete('adr100')
        self.assertTrue(clip.is_file())
        self.assertTrue(shared.isValid())

    def test_deselect_pending_and_preserve_manual_edits(self):
        old = self.complete('miteco500')
        files = self.family(old)
        edit = self.fixture.raster('Po_Editado_' + uuid4().hex + '.tif',
                                    np.full((5, 5), 14.), gdal.GDT_Float32, -9999)
        register_dataset(edit, self.project)
        self.dialog._track_working_crop(edit, None, self.project)
        self.start_crop('adr100')
        self.widget.set_po_source('none', user=True)
        self.assertFalse(any(path.exists() for path in files))
        self.assertTrue(edit.exists())
        self.assertTrue(all(path.is_file() for path in self.sources.values()))

    def test_siose_and_internal_companions_are_replaced(self):
        old = self.complete('adr100')
        files = self.family(old)
        d, w = self.dialog, self.widget
        controls = w.siose_controls
        w.set_po_source('siose', user=True)
        # The drainage fixture redirects results_root independently of the OS.
        # Only files in the active PoRecortes directory are eligible for retirement.
        folder = results_directory('PoRecortes', create=True)
        self.assertEqual(folder.parent, self.fixture.folder)
        previous = []
        for method in ('Interno', 'SIOSE_AR'):
            source = folder / f'Po_{method}_{uuid4().hex}.tif'
            for path in (source, source.with_suffix('.classes.tif')):
                self.fixture.raster(path, np.full((5,5), 14.), gdal.GDT_Float32, -9999)
                register_dataset(path, self.project)
                d._track_working_crop(path, None, self.project)
                previous.append(path)
        view = source.with_suffix('.recorte.tif')
        self.fixture.raster(view, np.full((5,5), 14.), gdal.GDT_Float32, -9999)
        controls.display(view, 0, generated=True)
        with patch.object(w, 'snapshot', return_value={'po_siose_result': {'source_path':str(source)}}), \
                patch.object(d, 'get_smoothing_state', return_value={}):
            controls._commit_preview()
        self.assertFalse(any(path.exists() for path in files + previous[:2]))
        self.assertTrue(all(path.exists() for path in previous[2:] + [view]))
        self.complete('miteco500')
        self.assertFalse(any(path.exists() for path in previous + [view]))
        self.assertIsNone(controls.layer('po'))

    def test_internal_po_names_and_common_scale_follow_the_published_raster(self):
        dialog = self.dialog
        controls = self.widget.siose_controls
        self.widget.set_po_source('siose', user=True)
        inventory = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Inventario SIOSE AR', 'memory')
        controls.publish('vector', inventory)
        self.addCleanup(self.project.removeMapLayer, inventory.id())
        layer_id = None
        for method, suffix in (('igme', 'IGME'), ('hysogs', 'HYSOGs')):
            data = self.fixture.raster(f'{method}.tif', np.arange(25.).reshape(5, 5), gdal.GDT_Float32, -9999)
            dataset = gdal.Open(str(data), gdal.GA_Update)
            dataset.SetMetadataItem(po_clip.SOIL_METHOD_METADATA, method)
            dataset = None
            view = Path(data).with_suffix('.recorte.tif')
            po_clip.clip_po_to_basin(data, dialog.analysis.geometry_wkb, dialog.analysis.crs_wkt,
                                    view, kind='po_internal')
            if layer_id:
                self.project.removeMapLayer(layer_id)
            clc = po_clip.publish_clipped_raster(view, 'po_internal', register_generated=False)
            layer_id = clc.id()
            self.assertEqual(clc.name(), f'HidroCAUMAX · Umbral Po interno CLC-{suffix}')
            controls.display(view, 0)
            siose = controls.layer('po')
            self.assertIsInstance(siose, QgsRasterLayer)
            self.assertIsInstance(siose.renderer(), QgsSingleBandPseudoColorRenderer)
            self.assertEqual(siose.name(), f'HidroCAUMAX · Umbral Po interno SIOSE-{suffix}')
            self.assertFalse(self.project.layerTreeRoot().findLayer(inventory.id()).isVisible())
        dialog._po_internal_visible_path = view
        with patch('caumax_consulta.basin_hydrology_widget.choose_fixed_clip_scale', return_value=(0., 80.)):
            controls.choose_common_scale()
        self.assertEqual(clc.customProperty('HidroCAUMAX/ramp_display_range_mm'), [0., 80.])
        self.assertEqual(siose.customProperty('HidroCAUMAX/ramp_display_range_mm'), [0., 80.])
        self.assertEqual(clc.customProperty('HidroCAUMAX/ramp_key'), siose.customProperty('HidroCAUMAX/ramp_key'))
        self.project.removeMapLayer(layer_id)
