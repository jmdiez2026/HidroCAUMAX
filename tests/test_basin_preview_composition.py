"""Real Qt/QGIS regressions for readable rasters beneath basin previews."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal

import test_drainage_dialog as fixture
from qgis.core import QgsRasterLayer

from caumax_consulta.hypsometric_selection import altitude_mask
from caumax_consulta.po_clip import publish_clipped_raster


class BasinPreviewCompositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        self.storage = tempfile.TemporaryDirectory(
            prefix='hidrocaumax_composition_', ignore_cleanup_errors=True)
        self.addCleanup(self.storage.cleanup)
        storage_patch = patch(
            'caumax_consulta.boundary_layers.storage_directory',
            return_value=Path(self.storage.name) / 'boundaries')
        storage_patch.start()
        self.addCleanup(storage_patch.stop)
        self.fixture = fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.dialog = self.fixture.dialog
        self.project = self.fixture.project
        self.tree = self.project.layerTreeRoot()
        self.dialog.contour_transparency.setValue(67)
        self.dialog.cell_grid_check.setChecked(True)
        self.assert_preview(False)

    def raster_path(self, name):
        return self.fixture.raster(
            name + '.tif', np.arange(25, dtype=np.float32).reshape(5, 5) + 21,
            gdal.GDT_Float32, -9999)

    def publish_crop(self, kind='po'):
        path = self.raster_path(kind)
        layer = publish_clipped_raster(
            path, kind=kind, period=100 if kind == 'pd' else None,
            project=self.project, register_generated=False)
        return layer, path

    def assert_preview(self, analytical, *, grid=True):
        # Exercise the connected Qt signals; never call _preview() in the test.
        self.fixture.app.processEvents()
        rubber = self.dialog._rubber
        self.assertIsNotNone(rubber)
        self.assertTrue(rubber.isVisible())
        normal_alpha = round(
            255 * (100 - self.dialog.contour_transparency.value()) / 100)
        self.assertEqual(rubber.fillColor().alpha(),
                         0 if analytical else normal_alpha)
        self.assertEqual(rubber.strokeColor().getRgb(), (190, 0, 0, 220))
        self.assertEqual(rubber.width(), 2)
        if grid:
            self.assertIsNotNone(self.dialog._grid)
            self.assertTrue(self.dialog._grid.isVisible())
            self.assertEqual(self.dialog._grid.strokeColor().getRgb(),
                             (220, 0, 0, 24 if analytical else 120))
            self.assertEqual(self.dialog._grid.width(), 1)
        else:
            self.assertIsNone(self.dialog._grid)

    def assert_saved_controls(self, transparency=67, grid=True):
        self.assertEqual(self.dialog.contour_transparency.value(), transparency)
        self.assertEqual(self.dialog.cell_grid_check.isChecked(), grid)
        saved = self.dialog._state_for_output()
        self.assertEqual(saved['contour_transparency'], transparency)
        self.assertEqual(saved['cell_grid_visible'], grid)

    def test_crops_stay_at_root_and_reopening_repairs_grouped_layer(self):
        group = self.tree.addGroup('CAUMAX_CAPAS')
        for kind in ('po', 'pd'):
            layer, path = self.publish_crop(kind)
            node = self.tree.findLayer(layer.id())
            self.assertEqual(node.parent(), self.tree)
            group.insertChildNode(0, node.clone())
            self.tree.removeChildNode(node)
            self.assertEqual(self.tree.findLayer(layer.id()).parent(), group)
            before = set(self.project.mapLayers())
            restored = publish_clipped_raster(
                path, kind=kind, period=100 if kind == 'pd' else None,
                project=self.project, register_generated=False)
            self.assertEqual(restored.id(), layer.id())
            self.assertEqual(self.tree.findLayer(layer.id()).parent(), self.tree)
            self.assertEqual(set(self.project.mapLayers()), before)
            self.assertTrue(self.tree.findLayer(layer.id()).isVisible())
        self.assertEqual(len(group.children()), 0)

    def test_each_clip_keeps_the_latest_layer_without_removing_files_or_manual_layers(self):
        native_group = self.tree.addGroup('CAUMAX_CAPAS')
        manual_path = self.raster_path('manual')
        manual = QgsRasterLayer(str(manual_path), 'HidroCAUMAX · Umbral P₀ · Recorte cuenca', 'gdal')
        self.project.addMapLayer(manual, False)
        native_group.addLayer(manual)
        new_ids = set()
        for kind, periods in (('po', (None, None)), ('pd', (100, 25))):
            before, after = (self.raster_path(f'{kind}{suffix}') for suffix in ('-first', '-last'))
            old = publish_clipped_raster(before, kind, periods[0], self.project, register_generated=False)
            old_id, original_bytes = old.id(), before.read_bytes()
            with self.assertRaises(ValueError):
                publish_clipped_raster(before.with_name('missing.tif'), kind, periods[1], self.project)
            self.assertIsNotNone(self.project.mapLayer(old_id))
            newest = publish_clipped_raster(after, kind, periods[1], self.project, register_generated=False)
            self.assertIsNone(self.project.mapLayer(old_id))
            self.assertEqual(before.read_bytes(), original_bytes)
            self.assertEqual(self.tree.findLayer(newest.id()).parent(), self.tree)
            new_ids.add(newest.id())
        self.assertEqual({layer.id() for layer in self.project.mapLayers().values()
                          if layer.customProperty('HidroCAUMAX/hydrology_clipped')}, new_ids)
        self.assertEqual(self.tree.findLayer(manual.id()).parent(), native_group)

    def test_po_publication_hide_and_removal_update_only_preview(self):
        layer, path = self.publish_crop()
        original_bytes = path.read_bytes()
        source = layer.source()
        layer_ids = set(self.project.mapLayers())
        self.assert_preview(True)
        self.assert_saved_controls()

        node = self.tree.findLayer(layer.id())
        node.setItemVisibilityChecked(False)
        self.assert_preview(False)
        node.setItemVisibilityChecked(True)
        self.assert_preview(True)
        self.assertEqual(set(self.project.mapLayers()), layer_ids)
        self.assertEqual(layer.source(), source)
        self.assert_saved_controls()

        self.project.removeMapLayer(layer.id())
        self.assert_preview(False)
        self.assert_saved_controls()
        self.assertEqual(path.read_bytes(), original_bytes)

    def test_pd_uses_analytical_preview_but_unowned_raster_does_not(self):
        # Even a similarly named user raster must not activate the special style.
        user_path = self.raster_path('user_raster')
        user_layer = QgsRasterLayer(str(user_path), 'HidroCAUMAX · User raster', 'gdal')
        self.assertTrue(user_layer.isValid())
        self.project.addMapLayer(user_layer)
        self.assert_preview(False)

        layer, _ = self.publish_crop('pd')
        self.assert_preview(True)
        self.tree.findLayer(layer.id()).setItemVisibilityChecked(False)
        self.assert_preview(False)
        self.assertTrue(self.tree.findLayer(user_layer.id()).isVisible())
        self.assert_saved_controls()

    def test_hidden_parent_and_zero_opacity_raster_do_not_change_preview(self):
        transparent = QgsRasterLayer(
            str(self.raster_path('transparent')), 'Transparent P0', 'gdal')
        transparent.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po')
        transparent.renderer().setOpacity(0)
        self.project.addMapLayer(transparent)
        self.assert_preview(False)

        group = self.tree.addGroup('Hidden analytical raster')
        group.setItemVisibilityChecked(False)
        hidden = QgsRasterLayer(str(self.raster_path('hidden')), 'Hidden P0', 'gdal')
        hidden.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po')
        self.project.addMapLayer(hidden, False)
        node = group.addLayer(hidden)
        self.assertTrue(node.itemVisibilityChecked())
        self.assertFalse(node.isVisible())
        self.assert_preview(False)
        group.setItemVisibilityChecked(True)
        self.assert_preview(True)
        group.setItemVisibilityChecked(False)
        self.assert_preview(False)
        self.assert_saved_controls()

    def test_hypsometric_full_transparency_restores_normal_preview(self):
        widget = self.dialog.hypsometry_widget
        result = altitude_mask(
            str(self.fixture.dem), self.dialog.analysis.geometry_wkb,
            self.dialog.analysis.crs_wkt, -float('inf'), 115)
        self.addCleanup(Path(result['path']).unlink, missing_ok=True)
        self.assertGreater(result['count'], 0)
        widget._selected_index = 60
        task = SimpleNamespace(result=result,
                               generation=widget._selection_generation, error='')
        widget._selection_task = task
        widget._selection_finished(task, True)
        layer = widget._selection_layer
        self.assertIsNotNone(layer)
        self.assert_preview(True)
        self.assertEqual(widget.opacity_slider.value(), 30)
        self.assert_saved_controls()

        widget.opacity_slider.setValue(100)
        self.assertAlmostEqual(layer.renderer().opacity(), 0)
        self.assertEqual(widget.selection_state()['opacity'], 0)
        self.assert_preview(False)
        widget.opacity_slider.setValue(0)
        self.assertAlmostEqual(layer.renderer().opacity(), 1)
        self.assertEqual(widget.selection_state()['opacity'], 100)
        self.assert_preview(True)

        widget.restore_selection_state(selected_index=None, opacity=70)
        self.assertIsNone(widget._selection_layer)
        self.assertEqual(widget.opacity_slider.value(), 30)
        self.assert_preview(False)
        self.assert_saved_controls()

    def test_user_grid_and_transparency_choices_survive_analytical_preview(self):
        layer, _ = self.publish_crop()
        self.assert_preview(True)
        self.dialog.cell_grid_check.setChecked(False)
        self.assert_preview(True, grid=False)
        self.assert_saved_controls(grid=False)

        self.dialog.contour_transparency.setValue(42)
        self.assert_preview(True, grid=False)
        self.assert_saved_controls(transparency=42, grid=False)
        self.dialog.cell_grid_check.setChecked(True)
        self.assert_preview(True)
        self.assert_saved_controls(transparency=42)

        self.tree.findLayer(layer.id()).setItemVisibilityChecked(False)
        self.assert_preview(False)
        self.assert_saved_controls(transparency=42)


if __name__ == '__main__':
    unittest.main()
