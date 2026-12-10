"""Real Qt/GDAL R-USLE lifecycle in both basin analysis contexts."""
from copy import deepcopy
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QFileDialog
from qgis.core import QgsMapRendererSequentialJob, QgsMapSettings, QgsRasterLayer

import test_rational_basin_dialog as fixture
from caumax_consulta.basin_hydrology import basin_fingerprint
from caumax_consulta.basin_erosivity import R_BAND_UNIT, R_UNITS, erosivity_mean
from caumax_consulta.basin_erosivity_controller import ErosivityTask
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.po_clip import PoClipTask, clipped_raster_sha256
from caumax_consulta.session_store import load_session, save_session


class ErosivityDialogTests(unittest.TestCase):
    def setUp(self):
        self.selected_source = ''
        source = patch('caumax_consulta.basin_erosivity_controller.source_path',
                       side_effect=lambda *_: str(self.selected_source))
        source.start()
        self.addCleanup(source.stop)
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.app, self.folder = self.case.fixture.app, self.case.fixture.folder
        self.project, self.manager = self.case.project, self.case.manager
        self.bar = Mock()
        self.case.iface.messageBar = lambda: self.bar
        output = patch('caumax_consulta.basin_erosivity_controller.results_directory',
                       return_value=self.folder)
        self.output = output.start()
        self.addCleanup(output.stop)
        self.source = self.folder / 'factor-r.tif'
        self.selected_source = self.source
        values = np.full((9, 9), 100., dtype=np.float64)
        values[0, 0] = 0.
        values[4, 4] = 300.
        fixture._write(self.source, values, self.case.fixture.transform, self.case.fixture.reference)
        data = gdal.Open(str(self.source), gdal.GA_Update)
        data.GetRasterBand(1).SetUnitType(R_BAND_UNIT)
        data.GetRasterBand(1).SetNoDataValue(0.)
        data = None
        self.original = self.source.read_bytes()
        self.source_layer = QgsRasterLayer(str(self.source), 'Factor R · INES')
        self.project.addMapLayer(self.source_layer)
        self.dialog = self.case.dialog
        self.dialog._auto_hydrology_timer.stop()

    def assert_precip2_style(self, layer):
        renderer = layer.renderer()
        self.assertEqual(renderer.type(), 'singlebandpseudocolor')
        items = renderer.shader().rasterShaderFunction().colorRampItemList()
        from caumax_consulta.erosivity_source import PRECIP2_COLORS, RAMP_STYLE
        self.assertEqual(tuple(item.color.name() for item in items), PRECIP2_COLORS)
        self.assertEqual(layer.customProperty('HidroCAUMAX/r_style'), RAMP_STYLE)
        self.assertEqual(renderer.shader().rasterShaderFunction().sourceColorRamp().properties()['schemeName'],
                         'ncl/precip2_17lev')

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
        self.controller = self.dialog._erosivity_controller
        self.drain()
        return self.dialog


    def complete_mean(self):
        task = self.controller._task
        self.assertIsInstance(task, ErosivityTask)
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
        self.assertTrue(self.widget.r_clip_button.isEnabled())
        self.widget.r_clip_button.click()
        task = self.controller._crop_task
        self.assertIsInstance(task, PoClipTask, str(self.bar.pushMessage.call_args))
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.drain()
        self.assertIsNotNone(self.controller._clip_path)
        self.assertTrue(self.widget.r_export_button.isEnabled())
        self.assertTrue(self.widget.r_edit_button.isEnabled())
        return self.controller._clip_path


    def test_automatic_mean_and_active_mdt_replacement_in_both_contexts(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.open_kind(kind)
                record = self.complete_mean()
                expected = erosivity_mean(self.dialog.analysis, self.source)['mean']
                self.assertAlmostEqual(record['mean'], expected)
                self.assertEqual(self.widget.r_value_label.text(), f'{expected:.2f}'.replace('.', ','))
                self.assertIsNone(getattr(self.dialog, 'rational_erosivity_input', None))
                initial = record['mean']
                task_count = len([task for task in self.manager.tasks if isinstance(task, ErosivityTask)])
                self.controller.refresh()
                self.drain()
                self.assertEqual(len([task for task in self.manager.tasks if isinstance(task, ErosivityTask)]),
                                 task_count)
                self.change_resolution()
                record = self.complete_mean()
                self.assertNotEqual(record['mean'], initial)
                self.assertAlmostEqual(record['mean'], erosivity_mean(self.dialog.analysis, self.source)['mean'])
                self.assertEqual(self.source.read_bytes(), self.original)

    def test_opening_either_context_updates_owned_legacy_reference_without_raster_reads(self):
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind):
                self.source_layer.setCustomProperty('HidroCAUMAX/r_style', 'blue-continuous-v1')
                self.source_layer.setCustomProperty('HidroCAUMAX/r_display_range', [100., 300.])
                with patch.object(self.source_layer.dataProvider(), 'bandStatistics',
                                  side_effect=AssertionError('No raster reads while opening')):
                    self.open_kind(kind)
                self.assert_precip2_style(self.source_layer)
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
                old.finished(True)
                self.assertIs(self.controller._task, current)
                self.assertIsNone(self.controller._record)
                self.assertTrue(current.run(), current.error)
                self.dialog.dispose()
                current.finished(True)
                self.drain()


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
                self.assert_precip2_style(layer)
                buffered = self.render(layer)
                self.assertEqual(buffered.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(self.visible_pixels(buffered), 0)
                self.assertIs(self.project.layerTreeRoot().findLayer(layer.id()).parent(),
                              self.project.layerTreeRoot())
                self.assertEqual(layer.customProperty('HidroCAUMAX/hydrology_clipped'), 'r')
                self.assertTrue(self.widget.r_buffer_check.isEnabled())
                self.widget.r_buffer_check.click()
                self.assertEqual(layer.renderer().alphaBand(), 2)
                self.assertLess(self.visible_pixels(self.render(layer)), self.visible_pixels(buffered))
                self.widget.r_edit_button.click()
                editor = self.controller._editor
                self.assertIsNotNone(editor, str(self.bar.pushMessage.call_args))
                self.assertEqual(editor.model.unit, self.controller._record['source_units'])
                self.assertFalse(editor.isModal())
                row, col = map(int, np.argwhere(editor.model.basin_mask & editor.model.grid.valid)[0])
                self.assertTrue(editor.model.setData(editor.model.index(row, col), '155,123456789'))
                editor.accept()
                task = self.controller._edit_task
                self.assertIsInstance(task, CropEditTask, str(self.bar.pushMessage.call_args))
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.drain()
                self.assertNotEqual(self.controller._record['mean'], initial_mean)
                self.assertNotEqual(self.controller._clip_path, crop)
                self.assertEqual(self.controller._record['edited_clip_path'], str(self.controller._clip_path))
                self.assert_precip2_style(self.project.mapLayer(self.controller._clip_id))
                self.assertEqual(self.controller._record['edited_clip_sha256'], self.controller._clip_digest)
                self.assertEqual(self.source.read_bytes(), self.original)
                export = self.folder / f'R-export-{kind}.tif'
                with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(export), '')):
                    self.widget.r_export_button.click()
                self.assertTrue(export.is_file(), str(self.bar.pushMessage.call_args))
                self.assertTrue(export.with_suffix('.qml').is_file())
                standalone = QgsRasterLayer(str(export), 'R exportado', 'gdal')
                self.assertTrue(standalone.isValid())
                self.assertEqual(standalone.renderer().type(), 'singlebandpseudocolor')
                exported_ramp = standalone.renderer().shader().rasterShaderFunction().sourceColorRamp()
                self.assertEqual(exported_ramp.properties()['schemeName'], 'ncl/precip2_17lev')
                self.assertTrue(exported_ramp.isDiscrete())
                self.assertEqual(standalone.renderer().alphaBand(), -1)
                self.output.assert_called_with('Factor R_Recortes', create=True)
                self.assertEqual(clipped_raster_sha256(export), self.controller._clip_digest)
                self.assertEqual(self.controller._record['edited_clip_path'], str(export))
                before = self.controller.snapshot()
                self.assertEqual(before['clip']['path'], str(export))
                self.assertEqual(self.dialog.query.flow, initial_flow)
                self.assertEqual(self.dialog.query.rational_context, initial_reference)
                session = self.folder / f'R-roundtrip-{kind}.caumax.json'
                save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
                saved = load_session(session)
                self.assertEqual(saved.smoothing_state['erosivity'], before)
                self.dialog.dispose(preserve_generated_files=True)
                reopened = self.case.make_dialog(saved=saved, query=saved.query)
                reopened._auto_hydrology_timer.stop()
                self.dialog = reopened
                self.widget = reopened.basin_hydrology_widget
                self.controller = reopened._erosivity_controller
                self.drain()
                self.assertEqual(self.controller.snapshot(), before)
                self.assertIsNone(self.controller._task)
                self.assertTrue(self.widget.r_export_button.isEnabled())
                self.assertTrue(self.widget.r_edit_button.isEnabled())
                self.assertFalse(self.widget.r_buffer_check.isChecked())
                self.assert_precip2_style(self.project.mapLayer(self.controller._clip_id))

    def test_r_export_refuses_an_existing_qml_without_creating_a_tiff(self):
        self.open_kind('rational')
        self.complete_mean()
        crop = self.crop()
        export = self.folder / 'existing-style-r.tif'
        style = export.with_suffix('.qml')
        style.write_text('existing unrelated style', encoding='utf-8')
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(export), '')):
            self.widget.r_export_button.click()
        self.assertFalse(export.exists())
        self.assertEqual(style.read_text(encoding='utf-8'), 'existing unrelated style')
        self.assertEqual(self.controller._clip_path, crop)
        self.assertIn('Ya existe la simbología QML', str(self.bar.pushMessage.call_args))

    def test_failed_r_export_removes_only_its_new_style(self):
        self.open_kind('rational')
        self.complete_mean()
        crop = self.crop()
        export = self.folder / 'failed-r.tif'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(export), '')), patch(
                'caumax_consulta.po_clip.export_clipped_raster', side_effect=OSError('Sin espacio')):
            self.widget.r_export_button.click()
        self.assertFalse(export.exists())
        self.assertFalse(export.with_suffix('.qml').exists())
        self.assertEqual(self.controller._clip_path, crop)

    def test_cancelled_mean_stays_paused_until_explicit_crop_retry(self):
        self.open_kind('rational')
        old = self.controller._task
        self.widget.cancel_button.click()
        self.controller.refresh()
        self.drain()
        self.assertTrue(old.isCanceled())
        self.assertIsNone(self.controller._task)
        self.assertIsNone(self.controller._key)
        self.assertIsNone(self.controller._crop_task)
        self.assertIn('Recortar capa R', self.widget.r_status_label.text())
        self.assertTrue(self.widget.r_clip_button.isEnabled())
        unrelated = QgsRasterLayer(str(self.source), 'Referencia ajena a la consulta R')
        self.project.addMapLayer(unrelated)
        self.drain()
        self.assertIsNone(self.controller._task, 'Añadir una capa no debe reanudar R cancelado')
        self.project.removeMapLayer(unrelated.id())
        self.drain()
        self.assertIsNone(self.controller._task, 'Retirar una capa no debe reanudar R cancelado')
        old.finished(False)
        self.drain()
        self.assertIsNone(self.controller._task)
        self.widget.r_clip_button.click()
        self.assertIsInstance(self.controller._task, ErosivityTask)
        self.assertIsNot(self.controller._task, old)
        self.complete_mean()
        crop = self.controller._crop_task
        self.assertIsInstance(crop, PoClipTask)
        self.assertTrue(crop.run(), crop.error)
        crop.finished(True)
        self.drain()
        self.assertIsNotNone(self.controller._clip_path)

    def test_missing_historical_crop_warning_survives_refresh_without_recalculation(self):
        self.open_kind('rational')
        self.complete_mean()
        crop = self.crop()
        session = self.folder / 'R-missing-crop.json'
        save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        saved = load_session(session)
        before = self.controller.snapshot()
        self.dialog.dispose(preserve_generated_files=True)
        # Windows cannot remove a TIFF while QGIS still owns its provider.
        # Simulate the missing historical file after closing those map layers.
        self.project.clear()
        self.drain()
        crop.unlink()
        self.dialog = self.case.make_dialog(saved=saved, query=saved.query)
        self.dialog._auto_hydrology_timer.stop()
        self.controller = self.dialog._erosivity_controller
        self.widget = self.dialog.basin_hydrology_widget
        self.drain()
        warning = self.widget.r_status_label.text()
        self.assertIn('no se encuentra', warning)
        self.assertIsNone(self.controller._task)
        self.assertEqual(self.controller._record, before['result'])
        self.controller.refresh()
        self.drain()
        self.assertEqual(self.widget.r_status_label.text(), warning)
        self.assertIsNone(self.controller._task)
        self.assertFalse(self.widget.r_export_button.isEnabled())


    def test_stale_crop_is_discarded_after_another_mdt_becomes_active(self):
        self.open_kind('rational')
        self.complete_mean()
        self.widget.r_clip_button.click()
        old = self.controller._crop_task
        self.assertTrue(old.run(), old.error)
        path = old.result
        self.assertTrue(path.is_file())
        self.change_resolution()
        old.finished(True)
        self.assertFalse(path.exists())
        self.assertIsNone(self.controller._clip_path)
        self.assertFalse(self.widget.r_export_button.isEnabled())
        self.complete_mean()


    def test_stale_editor_result_unlocks_the_editor_after_source_changes(self):
        self.open_kind('rational')
        self.complete_mean()
        self.crop()
        self.widget.r_edit_button.click()
        editor = self.controller._editor
        self.assertIsNotNone(editor)
        row, col = map(int, np.argwhere(editor.model.basin_mask & editor.model.grid.valid)[0])
        self.assertTrue(editor.model.setData(editor.model.index(row, col), '15'))
        editor._request_save()
        task = self.controller._edit_task
        self.assertIsInstance(task, CropEditTask)
        self.assertTrue(editor._saving)
        self.assertTrue(task.run(), task.error)
        replacement = self.folder / 'replacement-r.tif'
        replacement.write_bytes(self.source.read_bytes())
        self.selected_source = replacement
        self.source_layer.setDataSource(str(replacement), 'Factor R · INES', 'gdal')
        task.finished(True)
        self.assertIsNone(self.controller._edit_task)
        self.assertFalse(task.path.exists())
        self.assertFalse(editor._saving, 'A stale worker must not leave the editor permanently saving')
        self.assertTrue(editor.view.isEnabled())


    def test_saved_snapshot_is_preserved_when_another_source_is_configured(self):
        self.open_kind('rational')
        self.complete_mean()
        session = self.folder / 'R-offline.caumax.json'
        before = self.controller.snapshot()
        save_session(session, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        saved = load_session(session)
        unavailable = str(self.folder / 'another-installation' / 'i1id.tif')
        available = self.folder / 'another-valid-r.tif'
        fixture._write(available, np.full((9, 9), 27.), self.case.fixture.transform,
                       self.case.fixture.reference)
        data = gdal.Open(str(available), gdal.GA_Update)
        data.GetRasterBand(1).SetUnitType(R_BAND_UNIT)
        data = None
        self.assertNotEqual(erosivity_mean(self.dialog.analysis, available)['mean'],
                            before['result']['mean'])
        for source in (unavailable, str(available)):
            with self.subTest(source=source), patch(
                    'caumax_consulta.basin_erosivity_controller.source_path', return_value=source):
                self.dialog.dispose(preserve_generated_files=True)
                reopened = self.case.make_dialog(saved=saved, query=saved.query)
                reopened._auto_hydrology_timer.stop()
                self.dialog = reopened
                self.controller = reopened._erosivity_controller
                self.widget = reopened.basin_hydrology_widget
                self.drain()
                self.assertEqual(self.controller.snapshot(), before)
                self.assertIsNone(self.controller._task)

    def test_R_download_does_not_block_K_Pd_P0_or_report_in_either_context(self):
        from caumax_consulta.basin_hydrology import basin_raster_mean
        from caumax_consulta.basin_torrentiality_controller import TorrentialityTask
        k_source = self.folder / 'i1id.tif'
        fixture._write(k_source, np.full((9, 9), 9.), self.case.fixture.transform,
                       self.case.fixture.reference)
        data = gdal.Open(str(k_source), gdal.GA_Update)
        data.GetRasterBand(1).SetUnitType('1')
        data = None
        layer = QgsRasterLayer(str(k_source), 'I1Id')
        self.project.addMapLayer(layer, False)
        self.project.layerTreeRoot().addGroup('CAPAS_CAUMAX').addLayer(layer)
        for kind in ('rational', 'snczi'):
            with self.subTest(kind=kind), patch(
                    'caumax_consulta.basin_torrentiality_controller.results_directory',
                    return_value=self.folder):
                self.open_kind(kind)
                pending = self.controller._task
                self.assertIsInstance(pending, ErosivityTask)
                k = self.dialog._torrentiality_controller
                task = k._task
                self.assertIsInstance(task, TorrentialityTask)
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.widget.set_result('both', dict(
                    p0=basin_raster_mean(self.dialog.analysis, self.case.sources['p0']),
                    rainfall={period: basin_raster_mean(self.dialog.analysis, source)
                              for period, source in self.case.sources['rainfall'].items()}))
                self.dialog._refresh_basin_hydrology_controls()
                self.drain()
                self.assertIs(self.controller._task, pending)
                for control in (self.widget.k_clip_button, self.widget.po_clip_button,
                                self.widget.pd_clip_button, self.dialog.report_button):
                    self.assertTrue(control.isEnabled())
                self.widget.k_clip_button.click()
                crop = k._crop_task
                self.assertIsInstance(crop, PoClipTask)
                self.assertTrue(crop.run(), crop.error)
                crop.finished(True)
                self.drain()
                self.assertIs(self.controller._task, pending)
                self.assertTrue(self.widget.k_export_button.isEnabled())
                self.assertTrue(self.widget.pd_clip_button.isEnabled())
                self.assertTrue(self.dialog.report_button.isEnabled())



if __name__ == '__main__':
    unittest.main()
