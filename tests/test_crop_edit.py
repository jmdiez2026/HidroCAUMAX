"""Real GeoTIFF editing: exact areas, original integrity and failure recovery."""
from pathlib import Path
import os
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLineEdit

import test_basin_hydrology as fixture
from test_rational_basin import _app
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.crop_edit import read_edit_grid, prepare_edited_clip, inspect_edited_clip
from caumax_consulta.crop_editor_dialog import CropEditModel, CropEditorDialog
from caumax_consulta.po_clip import clip_po_to_basin


class CropEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.fixture = fixture.BasinHydrologyTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.folder = self.fixture.folder

    def grid(self, values=((10, 30),), *, kind='po', analysis=None, **kwargs):
        source = self.fixture.raster(values, **kwargs)
        analysis = analysis or self.fixture.rectangle(0, 500, len(values[0])*500, 1000)
        path = self.folder / (source.stem + '-clip.tif')
        clip_po_to_basin(source, analysis.geometry_wkb, analysis.crs_wkt, path, kind=kind)
        return analysis, read_edit_grid(path, source, kind, basin_fingerprint(analysis))

    def test_exact_boundary_weights_and_sequential_edits_for_both_products(self):
        for kind in ('po', 'po500', 'pd'):
            with self.subTest(kind=kind):
                # The last 100 m of the second pixel has no displayed centre,
                # but must still contribute to the basin mean.
                analysis = self.fixture.rectangle(0, 500, 600, 1000)
                analysis, grid = self.grid(kind=kind, analysis=analysis)
                original, crop = grid.source.read_bytes(), grid.path.read_bytes()
                target = self.folder / (kind + '-edit.tif')
                result = prepare_edited_clip(analysis, grid, {(0, 0): 40}, target)
                self.assertAlmostEqual(result['mean_mm'], (40*250000+30*50000)/300000)
                self.assertEqual(result['valid_area_m2'], 300000)
                self.assertEqual(result['source_path'], str(grid.source))
                again = read_edit_grid(target, grid.source, kind, grid.fingerprint)
                restored = prepare_edited_clip(analysis, again, {(0, 0): 10},
                                               self.folder / (kind + '-restored.tif'))
                self.assertAlmostEqual(restored['mean_mm'], (10*250000+30*50000)/300000)
                self.assertEqual(grid.source.read_bytes(), original)
                self.assertEqual(grid.path.read_bytes(), crop)
                dataset = gdal.Open(str(target))
                self.assertEqual(dataset.GetGeoTransform(), grid.transform)
                self.assertEqual(dataset.GetRasterBand(1).GetNoDataValue(), grid.nodata)
                dataset = None

    def test_scale_offset_and_mask_survive_edits_in_physical_mm(self):
        analysis, grid = self.grid(((0, 1, -9999, 3),), scale=2, offset=10,
                                   mask=[[255, 255, 255, 0]])
        self.assertEqual(grid.valid.tolist(), [[True, True, False, False]])
        target = self.folder / 'scaled.tif'
        result = prepare_edited_clip(analysis, grid, {(0, 0): 20}, target)
        self.assertEqual(result['mean_mm'], 16)
        ds = gdal.Open(str(target))
        band = ds.GetRasterBand(1)
        self.assertEqual(band.ReadAsArray().tolist(), [[5, 1, grid.nodata, grid.nodata]])
        self.assertEqual(band.GetMaskBand().ReadAsArray().tolist(), [[255, 255, 0, 0]])
        band = ds = None
        again = read_edit_grid(target, grid.source, 'po', grid.fingerprint)
        self.assertEqual(again.physical(0, 0), 20)
        np.testing.assert_array_equal(grid.valid, again.valid)

    def test_two_po_layers_keep_independent_identity_style_and_original_cells(self):
        from qgis.core import QgsProject
        from caumax_consulta.po_clip import inspect_clipped_raster, publish_clipped_raster
        from caumax_consulta.po_style import apply_raster_style, recolor_clipped_layer
        from caumax_consulta.raster_report_preview import render_clip_map
        analysis, grid100 = self.grid(((10, 30),), kind='po')
        _, grid500 = self.grid(((20, 40),), kind='po500', analysis=analysis)
        project = QgsProject()
        try:
            layer100 = publish_clipped_raster(grid100.path, 'po', project=project, register_generated=False)
            layer500 = publish_clipped_raster(grid500.path, 'po500', project=project, register_generated=False)
            self.assertEqual(len(project.mapLayers()), 2)
            self.assertEqual(layer500.customProperty('HidroCAUMAX/ramp_kind'), 'po500')
            self.assertEqual(layer100.customProperty('HidroCAUMAX/ramp_kind'), 'po')
            bytes100, bytes500 = grid100.path.read_bytes(), grid500.path.read_bytes()
            apply_raster_style(layer500, key='terrain_warm', kind='po500', limits=[10., 50.])
            self.assertEqual(recolor_clipped_layer(grid500.path, 'po500', 'blue_red', project=project), 1)
            self.assertEqual(layer100.customProperty('HidroCAUMAX/ramp_key'), 'terrain')
            self.assertIs(publish_clipped_raster(grid500.path, 'po500', project=project,
                                               register_generated=False), layer500)
            self.assertEqual(len(project.mapLayers()), 2)
            self.assertEqual(inspect_clipped_raster(grid500.path, 'po500', grid500.source,
                                                   fingerprint=grid500.fingerprint), grid500.path)
            with self.assertRaisesRegex(ValueError, 'ráster original'):
                inspect_clipped_raster(grid500.path, 'po500', grid100.source,
                                       fingerprint=grid500.fingerprint)
            preview = render_clip_map(grid500.path, kind='po500')
            self.assertTrue(preview['png'].startswith(b'\x89PNG'))
            self.assertEqual(grid100.path.read_bytes(), bytes100)
            self.assertEqual(grid500.path.read_bytes(), bytes500)
        finally:
            project.removeAllMapLayers()

    def test_invalid_values_and_nodata_never_create_a_file(self):
        analysis, grid = self.grid(((10, -9999),))
        for edits in ({(0, 0): -1}, {(0, 0): float('nan')}, {(0, 0): float('inf')},
                      {(0, 1): 20}, {(2, 0): 20}, {}):
            target = self.folder / 'invalid.tif'
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                prepare_edited_clip(analysis, grid, edits, target)
            self.assertFalse(target.exists())

    def test_existing_destination_or_source_is_never_overwritten(self):
        analysis, grid = self.grid()
        for target in (grid.source, grid.path):
            before = target.read_bytes()
            with self.assertRaises(ValueError):
                prepare_edited_clip(analysis, grid, {(0, 0): 40}, target)
            self.assertEqual(target.read_bytes(), before)

    def test_destination_created_during_recalculation_is_not_overwritten(self):
        analysis, grid = self.grid()
        target = self.folder / 'occupied.tif'
        def progress(percent):
            if not target.exists():
                target.write_bytes(b'other operation owns this destination')
        with self.assertRaises(FileExistsError):
            prepare_edited_clip(analysis, grid, {(0, 0): 40}, target, progress=progress)
        self.assertEqual(target.read_bytes(), b'other operation owns this destination')
        self.assertFalse(list(self.folder.glob('.hc-edit-*')))

    def test_cancel_after_statistics_leaves_originals_and_no_partial_file(self):
        analysis, grid = self.grid()
        cancelled = [False]
        def progress(percent):
            cancelled[0] = percent >= 100
        target = self.folder / 'cancelled.tif'
        with self.assertRaises(InterruptedError):
            prepare_edited_clip(analysis, grid, {(0, 0): 40}, target,
                                cancelled=lambda: cancelled[0], progress=progress)
        self.assertFalse(target.exists())
        self.assertFalse(list(self.folder.glob('.hc-edit-*')))

    def test_reopening_rejects_changed_official_source(self):
        analysis, grid = self.grid()
        target = self.folder / 'edited.tif'
        prepare_edited_clip(analysis, grid, {(0, 0): 40}, target)
        stat = grid.source.stat()
        os.utime(grid.source, ns=(stat.st_atime_ns, stat.st_mtime_ns+10000000))
        with self.assertRaisesRegex(ValueError, 'fuente original ha cambiado'):
            inspect_edited_clip(target, 'po', str(grid.source), grid.fingerprint)

    def test_reopening_rejects_changed_official_external_mask(self):
        original_option = gdal.GetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK')
        try:
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', 'NO')
            analysis, grid = self.grid(mask=[[255, 255]])
        finally:
            gdal.SetThreadLocalConfigOption('GDAL_TIFF_INTERNAL_MASK', original_option)
        target = self.folder / 'edited-external-mask.tif'
        result = prepare_edited_clip(analysis, grid, {(0, 0): 40}, target)
        source_bytes = grid.source.read_bytes()
        mask = gdal.Open(str(grid.source) + '.msk', gdal.GA_Update)
        self.assertIsNotNone(mask)
        mask.GetRasterBand(1).WriteArray(np.array([[255, 0]], dtype=np.uint8))
        mask = None
        self.assertEqual(grid.source.read_bytes(), source_bytes)
        with self.assertRaisesRegex(ValueError, 'fuente original ha cambiado'):
            inspect_edited_clip(target, 'po', str(grid.source), grid.fingerprint,
                               expected_sha256=result['edited_clip_sha256'])

    def test_mismatched_basin_and_tampered_crop_are_rejected(self):
        analysis, grid = self.grid()
        different = self.fixture.rectangle(0, 500, 500, 1000)
        with self.assertRaisesRegex(ValueError, 'cuenca'):
            prepare_edited_clip(different, grid, {(0, 0): 40}, self.folder/'bad.tif')
        ds = gdal.Open(str(grid.path), gdal.GA_Update)
        ds.GetRasterBand(1).WriteArray(np.array([[99., 30.]]))
        ds = None
        with self.assertRaisesRegex(ValueError, 'no coinciden'):
            read_edit_grid(grid.path, grid.source, 'po', grid.fingerprint)

    def test_edit_clears_stale_cached_raster_statistics(self):
        analysis, grid = self.grid()
        ds = gdal.Open(str(grid.path), gdal.GA_Update)
        ds.GetRasterBand(1).ComputeStatistics(False)
        ds = None
        grid = read_edit_grid(grid.path, grid.source, 'po', grid.fingerprint)
        target = self.folder/'statistics.tif'
        prepare_edited_clip(analysis, grid, {(0, 0): 100}, target)
        ds = gdal.Open(str(target))
        self.assertIsNone(ds.GetRasterBand(1).GetMetadataItem('STATISTICS_MAXIMUM'))
        self.assertEqual(ds.GetRasterBand(1).ComputeStatistics(False)[1], 100)
        ds = None

    def test_qt_model_accepts_decimal_comma_and_protects_invalid_cells(self):
        _, grid = self.grid(((10, -9999),))
        model = CropEditModel(grid)
        self.assertTrue(model.setData(model.index(0, 0), '12,5'))
        self.assertEqual(model.edits, {(0, 0): 12.5})
        self.assertFalse(model.setData(model.index(0, 1), '20'))
        self.assertFalse(model.flags(model.index(0, 1)) & Qt.ItemIsEditable)
        for value in ('nan', 'inf', '-2', 'abc'):
            self.assertFalse(model.setData(model.index(0, 0), value))
        self.assertTrue(model.setData(model.index(0, 0), '10'))
        self.assertEqual(model.edits, {})

    def test_compact_editor_keeps_values_legible_without_a_canvas(self):
        parent = QDialog()
        parent.setAttribute(Qt.WA_DontShowOnScreen)
        parent.resize(900, 600)
        parent.show()
        self.addCleanup(parent.close)
        for kind, label in (('po', 'P₀'), ('pd', 'Pd-T')):
            with self.subTest(kind=kind):
                analysis, grid = self.grid(((103.125, 210.375),), kind=kind)
                original, crop = grid.source.read_bytes(), grid.path.read_bytes()
                dialog = CropEditorDialog(grid, label, parent)
                dialog.setAttribute(Qt.WA_DontShowOnScreen)
                self.addCleanup(dialog.deleteLater)
                dialog.show()
                self.app.processEvents()

                model, view = dialog.model, dialog.view
                # The offscreen Windows backend can substitute an unusually large font.
                target = max(round(0.6 * parent.width()), dialog.minimumSizeHint().width())
                self.assertAlmostEqual(dialog.width(), target, delta=8)
                metrics = view.fontMetrics()
                self.assertLessEqual(view.columnWidth(0), metrics.horizontalAdvance('8888888888') + 12)
                self.assertLessEqual(view.rowHeight(0), metrics.height() + 6)
                self.assertGreaterEqual(view.rowHeight(0), metrics.height() + 2)
                first = model.index(0, 0)
                self.assertEqual(first.data(), '103,125')
                self.assertGreaterEqual(view.columnWidth(0), metrics.horizontalAdvance(first.data()) + 6)
                precise = '812,375123456789'
                self.assertTrue(model.setData(first, precise))
                self.assertEqual(first.data(), precise)
                self.assertIn(precise, first.data(Qt.ToolTipRole))
                QTest.mouseClick(dialog.undo_edits, Qt.LeftButton)
                self.assertEqual(first.data(), '103,125')
                self.assertTrue(model.setData(model.index(0, 1), '250,625'))
                save = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
                QTest.mouseClick(save, Qt.LeftButton)
                self.assertEqual(dialog.result(), QDialog.Accepted)
                result = prepare_edited_clip(analysis, grid, model.edits, self.folder / (kind + '-new.tif'))
                self.assertAlmostEqual(result['mean_mm'], (103.125 + 250.625) / 2)
                self.assertEqual(grid.source.read_bytes(), original)
                self.assertEqual(grid.path.read_bytes(), crop)

    def test_save_with_invalid_active_cell_leaves_the_dialog_open_for_correction(self):
        _, grid = self.grid()
        dialog = CropEditorDialog(grid, 'P₀')
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        model = dialog.model
        model.setData(model.index(0, 0), '12,5')
        cell = model.index(0, 1)
        button = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Save)
        dialog.view.setCurrentIndex(cell)
        dialog.view.edit(cell)
        dialog.view.findChild(QLineEdit).setText('-3')
        QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.view.currentIndex(), cell)
        self.assertEqual(model.edits, {(0, 0): 12.5})
        self.assertEqual(model.data(cell, Qt.EditRole), '-3')
        self.assertIn('no negativo', dialog.status.text())

        dialog.view.edit(cell)
        editor = self.app.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        editor.setText('35,5')
        QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        self.assertEqual(model.edits, {(0, 0): 12.5, (0, 1): 35.5})


if __name__ == '__main__':
    unittest.main()
