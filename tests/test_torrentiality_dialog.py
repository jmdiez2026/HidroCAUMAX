"""Real Qt/GDAL I1/Id lifecycle in the IC-5.2 and SNCZI basin dialogs."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import (QgsMapRendererSequentialJob, QgsMapSettings,
                       QgsPalettedRasterRenderer, QgsRasterLayer)

import test_rational_basin_dialog as fixture
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.basin_torrentiality import torrentiality_mean
from caumax_consulta.basin_torrentiality_controller import TorrentialityTask
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.po_clip import (K_RENDERER_METADATA, PoClipTask, clip_po_to_basin,
                                    clipped_raster_sha256)
from caumax_consulta.session_store import load_session, save_session


class TorrentialityDialogTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.app, self.folder = self.case.fixture.app, self.case.fixture.folder
        self.project, self.manager = self.case.project, self.case.manager
        self.bar = Mock()
        self.case.iface.messageBar = lambda: self.bar
        output = patch('caumax_consulta.basin_torrentiality_controller.results_directory',
                       return_value=self.folder)
        output.start()
        self.addCleanup(output.stop)
        self.source = self.folder / 'i1id.tif'
        values = np.full((9, 9), 9., dtype=np.float64)
        values[0, 0] = -9999.
        values[4, 4] = 3.
        fixture._write(self.source, values, self.case.fixture.transform, self.case.fixture.reference)
        data = gdal.Open(str(self.source), gdal.GA_Update)
        data.GetRasterBand(1).SetUnitType('1')
        data = None
        self.original = self.source.read_bytes()
        self.group = self.project.layerTreeRoot().addGroup('CAPAS_CAUMAX')
        self.add_styled_source()
        self.dialog = self.case.dialog
        self.dialog._auto_hydrology_timer.stop()

    def add_styled_source(self):
        self.source_layer = QgsRasterLayer(str(self.source), 'I1Id')
        self.assertTrue(self.source_layer.isValid())
        colors = ((3., '#126db8', 'Clase baja'), (9., '#37bf86', 'Clase nueve'),
                  (15.123456789, '#9e43bb', 'Clase editada'))
        classes = []
        for value, color, label in colors:
            color = QColor(color)
            color.setAlpha(210)
            classes.append(QgsPalettedRasterRenderer.Class(value, color, label))
        self.source_layer.setRenderer(QgsPalettedRasterRenderer(self.source_layer.dataProvider(), 1, classes))
        self.source_layer.renderer().setOpacity(.73)
        self.style = self.style_signature(self.source_layer)
        self.project.addMapLayer(self.source_layer, False)
        self.group.addLayer(self.source_layer)

    @staticmethod
    def style_signature(layer):
        renderer = layer.renderer()
        return (renderer.type(), renderer.opacity(),
                tuple((item.value, item.color.rgba(), item.label) for item in renderer.classes())
                if isinstance(renderer, QgsPalettedRasterRenderer) else ())

    def assert_original_style(self, layer):
        self.assertEqual(self.style_signature(layer), self.style)

    @staticmethod
    def render(layer):
        settings = QgsMapSettings()
        settings.setDestinationCrs(layer.crs())
        settings.setLayers([layer])
        settings.setExtent(layer.extent())
        settings.setOutputSize(QSize(layer.width(), layer.height()))
        settings.setBackgroundColor(QColor(0, 0, 0, 0))
        job = QgsMapRendererSequentialJob(settings)
        job.start()
        job.waitForFinished()
        return job.renderedImage()

    @staticmethod
    def visible_pixels(image):
        return sum(image.pixelColor(x, y).alpha() > 0
                   for x in range(image.width()) for y in range(image.height()))

    def drain(self):
        for _ in range(3):
            self.app.processEvents()

    def open_kind(self, kind):
        # A separate live form for each context avoids cross-form ownership of
        # the singleton preview layer while still exercising the same code.
        if self.dialog is not None:
            self.dialog.dispose()
        query = self.case.fixture.query
        if kind == 'snczi':
            query = replace(query, source_kind='caumax_raster', rational_context=None,
                            period=100, flow=40.)
        quantiles = fixture.raster_snapshot()
        quantiles.update(point=dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt()),
                         input_flow=query.flow, input_period=query.period)
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=quantiles):
            self.dialog = self.case.make_dialog(query=query)
        self.dialog._auto_hydrology_timer.stop()
        self.widget = self.dialog.basin_hydrology_widget
        self.controller = self.dialog._torrentiality_controller
        self.drain()
        return self.dialog

    def complete_mean(self):
        task = self.controller._task
        self.assertIsInstance(task, TorrentialityTask)
        self.assertIn(task, self.manager.tasks)
        success = task.run()
        self.assertTrue(success, task.error)
        task.finished(success)
        self.drain()
        self.assertIsNone(self.controller._task)
        return self.controller._record

    def change_resolution(self, resolution=5):
        variant = self.case.fine_variant(resolution)
        query = replace(self.dialog.query, dem_path=variant['query'].dem_path,
                        directions_path=variant['query'].directions_path)
        self.dialog.analysis, self.dialog.query = variant['analysis'], query
        self.dialog._active_resolution_key = str(resolution)
        quantiles = fixture.raster_snapshot()
        quantiles.update(point=dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt()),
                         input_flow=query.flow, input_period=query.period)
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=quantiles):
            self.dialog._display_analysis()
        self.dialog._update_smoothing()
        self.dialog._auto_hydrology_timer.stop()
        self.dialog.active_resolution_changed.emit(str(resolution))
        self.drain()

    def crop(self):
        self.assertTrue(self.widget.k_clip_button.isEnabled())
        self.widget.k_clip_button.click()
        task = self.controller._crop_task
        self.assertIsInstance(task, PoClipTask, str(self.bar.pushMessage.call_args))
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.drain()
        self.assertIsNotNone(self.controller._clip_path)
        self.assertTrue(self.widget.k_export_button.isEnabled())
        self.assertTrue(self.widget.k_edit_button.isEnabled())
        return self.controller._clip_path

    def test_automatic_mean_and_active_mdt_replacement_in_both_contexts(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                changed = Mock()
                self.dialog.torrentiality_changed.connect(changed)
                record = self.complete_mean()
                expected = torrentiality_mean(self.dialog.analysis, self.source)['mean']
                self.assertAlmostEqual(record['mean'], expected)
                self.assertEqual(self.widget.k_factor_label.text(), 'Factor de Torrencialidad: K (I1/Id) =')
                self.assertFalse(self.widget.k_factor_label.wordWrap())
                self.assertEqual(self.widget.k_value_label.text(), f'{expected:.2f}'.replace('.', ','))
                self.assertEqual(changed.call_count, 1)
                value = self.dialog.rational_torrentiality_input()
                if kind == 'rational':
                    self.assertEqual(value, (basin_fingerprint(self.dialog.analysis), str(self.source), expected))
                else:
                    self.assertIsNone(value)
                initial = record['mean']
                task_count = len([task for task in self.manager.tasks if isinstance(task, TorrentialityTask)])
                self.controller.refresh()
                self.drain()
                self.assertEqual(len([task for task in self.manager.tasks if isinstance(task, TorrentialityTask)]),
                                 task_count)
                self.change_resolution()
                self.assertIsNone(self.dialog.rational_torrentiality_input())
                record = self.complete_mean()
                self.assertNotEqual(record['mean'], initial)
                self.assertAlmostEqual(record['mean'], torrentiality_mean(self.dialog.analysis, self.source)['mean'])
                self.assertEqual(changed.call_count, 2)
                self.assertEqual(self.source.read_bytes(), self.original)

    def test_late_old_basin_result_and_disposed_callback_are_ignored(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                old = self.controller._task
                self.assertTrue(old.run(), old.error)
                self.change_resolution()
                current = self.controller._task
                self.assertIsNot(current, old)
                self.assertTrue(old.isCanceled())
                changed = Mock()
                self.dialog.torrentiality_changed.connect(changed)
                old.finished(True)
                self.assertIs(self.controller._task, current)
                self.assertIsNone(self.controller._record)
                changed.assert_not_called()
                self.assertTrue(current.run(), current.error)
                self.dialog.dispose()
                current.finished(True)
                self.drain()
                changed.assert_not_called()

    def test_clip_edit_export_and_snapshot_restore_in_both_contexts(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                self.complete_mean()
                initial_mean = self.controller._record['mean']
                initial_flow = self.dialog.query.flow
                initial_reference = deepcopy(self.dialog.query.rational_context)
                crop = self.crop()
                layer = self.project.mapLayer(self.controller._clip_id)
                self.assert_original_style(layer)
                data = gdal.Open(str(crop), gdal.GA_ReadOnly)
                self.assertIn('Clase nueve', data.GetMetadataItem(K_RENDERER_METADATA))
                data = None
                buffered = self.render(layer)
                self.assertEqual(buffered.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(self.visible_pixels(buffered), 0)
                self.assertIs(self.project.layerTreeRoot().findLayer(layer.id()).parent(),
                              self.project.layerTreeRoot())
                self.assertEqual(layer.customProperty('HidroCAUMAX/hydrology_clipped'), 'k')
                self.assertTrue(self.widget.k_buffer_check.isEnabled())
                self.widget.k_buffer_check.click()
                self.assertEqual(layer.renderer().alphaBand(), 2)
                self.assertLess(self.visible_pixels(self.render(layer)), self.visible_pixels(buffered))
                self.widget.k_edit_button.click()
                editor = self.controller._editor
                self.assertIsNotNone(editor, str(self.bar.pushMessage.call_args))
                self.assertEqual(editor.model.unit, 'I1/Id')
                self.assertFalse(editor.isModal())
                row, col = map(int, np.argwhere(editor.model.basin_mask & editor.model.grid.valid)[0])
                self.assertTrue(editor.model.setData(editor.model.index(row, col), '15,123456789'))
                editor.accept()
                task = self.controller._edit_task
                self.assertIsInstance(task, CropEditTask, str(self.bar.pushMessage.call_args))
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.drain()
                self.assertNotEqual(self.controller._record['mean'], initial_mean)
                self.assertNotEqual(self.controller._clip_path, crop)
                self.assertEqual(self.controller._record['edited_clip_path'], str(self.controller._clip_path))
                self.assert_original_style(self.project.mapLayer(self.controller._clip_id))
                self.assertEqual(self.controller._record['edited_clip_sha256'], self.controller._clip_digest)
                self.assertEqual(self.source.read_bytes(), self.original)
                export = self.folder / f'K-export-{kind}.tif'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(export), '')):
                    self.widget.k_export_button.click()
                self.assertTrue(export.is_file(), str(self.bar.pushMessage.call_args))
                self.assertEqual(clipped_raster_sha256(export), self.controller._clip_digest)
                self.assertEqual(self.controller._record['edited_clip_path'], str(export))
                before = self.controller.snapshot()
                self.assertEqual(before['clip']['path'], str(export))
                self.assertEqual(self.dialog.query.flow, initial_flow)
                self.assertEqual(self.dialog.query.rational_context, initial_reference)
                session = self.folder / f'K-roundtrip-{kind}.caumax.json'
                save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
                saved = load_session(session)
                self.assertEqual(saved.smoothing_state['torrentiality'], before)
                self.dialog.dispose(preserve_generated_files=True)
                reopened = self.case.make_dialog(saved=saved, query=saved.query)
                reopened._auto_hydrology_timer.stop()
                self.dialog = reopened
                self.widget = reopened.basin_hydrology_widget
                self.controller = reopened._torrentiality_controller
                self.drain()
                self.assertEqual(self.controller.snapshot(), before)
                self.assertIsNone(self.controller._task)
                self.assertTrue(self.widget.k_export_button.isEnabled())
                self.assertTrue(self.widget.k_edit_button.isEnabled())
                self.assertFalse(self.widget.k_buffer_check.isChecked())
                self.assert_original_style(self.project.mapLayer(self.controller._clip_id))

    def test_factor_value_stays_immediately_after_its_label_in_both_dialogs(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                self.complete_mean()
                self.dialog.analysis_tabs.setCurrentIndex(2)
                self.dialog.show()
                self.drain()
                # The first show applies the requested CAUMAX overlay. This
                # test measures the K row after an explicit user-sized view.
                self.assertTrue(self.dialog._initial_placement_done)
                self.dialog.resize(1100, 950)
                self.drain()
                label, value = self.widget.k_factor_label, self.widget.k_value_label
                self.assertLessEqual(value.geometry().left() - label.geometry().right(), 8)
                self.assertLess(label.width(), self.widget.k_group.width() * .8)
                self.assertTrue(value.font().bold())

    def test_legacy_crop_keeps_hash_then_export_restores_style_without_original_in_both_dialogs(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                self.complete_mean()
                analysis = self.dialog.analysis
                legacy = self.folder / f'K-legacy-{kind}.tif'
                clip_po_to_basin(self.source, analysis.geometry_wkb, analysis.crs_wkt, legacy,
                                 kind='k', buffer_metres=500)
                digest = clipped_raster_sha256(legacy)
                self.controller._adopt_clip(legacy, self.controller._record, False,
                                           register_generated=False, commit=False)
                self.assertEqual(clipped_raster_sha256(legacy), digest)
                self.assert_original_style(self.project.mapLayer(self.controller._clip_id))
                self.controller.refresh()
                self.drain()
                exported = self.folder / f'K-legacy-export-{kind}.tif'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(exported), '')):
                    self.widget.k_export_button.click()
                data = gdal.Open(str(exported), gdal.GA_ReadOnly)
                self.assertIn('Clase nueve', data.GetMetadataItem(K_RENDERER_METADATA))
                data = None
                self.assertEqual(clipped_raster_sha256(exported), self.controller._clip_digest)
                session = self.folder / f'K-offline-style-{kind}.json'
                save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
                saved = load_session(session)
                expected = self.controller.snapshot()
                self.dialog.dispose(preserve_generated_files=True)
                self.project.removeMapLayer(self.source_layer.id())
                backup = self.source.with_suffix('.offline')
                self.source.rename(backup)
                try:
                    reopened = self.case.make_dialog(saved=saved, query=saved.query)
                    reopened._auto_hydrology_timer.stop()
                    self.dialog = reopened
                    self.widget = reopened.basin_hydrology_widget
                    self.controller = reopened._torrentiality_controller
                    self.drain()
                    self.assertEqual(self.controller.snapshot(), expected)
                    layer = self.project.mapLayer(self.controller._clip_id)
                    self.assertIsNotNone(layer)
                    self.assert_original_style(layer)
                    self.assertEqual(layer.renderer().alphaBand(), 2)
                    self.assertGreater(self.visible_pixels(self.render(layer)), 0)
                    self.assertEqual(clipped_raster_sha256(legacy), digest)
                    self.dialog.dispose(preserve_generated_files=True)
                finally:
                    backup.rename(self.source)
                    self.add_styled_source()

    def test_stale_crop_is_discarded_after_another_mdt_becomes_active(self):
        self.open_kind('rational')
        self.complete_mean()
        self.widget.k_clip_button.click()
        old = self.controller._crop_task
        self.assertTrue(old.run(), old.error)
        path = old.result
        self.assertTrue(path.is_file())
        self.change_resolution()
        old.finished(True)
        self.assertFalse(path.exists())
        self.assertIsNone(self.controller._clip_path)
        self.assertFalse(self.widget.k_export_button.isEnabled())
        self.complete_mean()

    def test_stale_editor_result_unlocks_the_editor_after_source_changes(self):
        self.open_kind('rational')
        self.complete_mean()
        self.crop()
        self.widget.k_edit_button.click()
        editor = self.controller._editor
        self.assertIsNotNone(editor)
        row, col = map(int, np.argwhere(editor.model.basin_mask & editor.model.grid.valid)[0])
        self.assertTrue(editor.model.setData(editor.model.index(row, col), '15'))
        editor._request_save()
        task = self.controller._edit_task
        self.assertIsInstance(task, CropEditTask)
        self.assertTrue(editor._saving)
        self.assertTrue(task.run(), task.error)
        replacement = self.folder / 'replacement-i1id.tif'
        replacement.write_bytes(self.source.read_bytes())
        self.source_layer.setDataSource(str(replacement), 'I1Id', 'gdal')
        task.finished(True)
        self.assertIsNone(self.controller._edit_task)
        self.assertFalse(task.path.exists())
        self.assertFalse(editor._saving, 'A stale worker must not leave the editor permanently saving')
        self.assertTrue(editor.view.isEnabled())

    def test_saved_snapshot_is_preserved_when_another_source_is_configured(self):
        self.open_kind('rational')
        self.complete_mean()
        session = self.folder / 'K-offline.caumax.json'
        before = self.controller.snapshot()
        save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        saved = load_session(session)
        unavailable = str(self.folder / 'another-installation' / 'i1id.tif')
        available = self.folder / 'another-valid-i1id.tif'
        fixture._write(available, np.full((9, 9), 27.), self.case.fixture.transform,
                       self.case.fixture.reference)
        self.assertNotEqual(torrentiality_mean(self.dialog.analysis, available)['mean'],
                            before['result']['mean'])
        for source in (unavailable, str(available)):
            with self.subTest(source=source), patch(
                    'caumax_consulta.basin_torrentiality_controller.source_path', return_value=source):
                self.dialog.dispose(preserve_generated_files=True)
                reopened = self.case.make_dialog(saved=saved, query=saved.query)
                reopened._auto_hydrology_timer.stop()
                self.dialog = reopened
                self.controller = reopened._torrentiality_controller
                self.widget = reopened.basin_hydrology_widget
                self.drain()
                self.assertEqual(self.controller.snapshot(), before)
                self.assertIsNone(self.controller._task)


if __name__ == '__main__':
    unittest.main()
