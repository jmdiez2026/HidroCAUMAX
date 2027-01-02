"""Functional Qt/QGIS editing and session lifecycle, on disposable rasters."""
from copy import deepcopy
from dataclasses import replace
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import (QApplication, QDialogButtonBox, QFileDialog, QLineEdit,
                                QMessageBox, QPushButton)
from qgis.core import Qgis, QgsPointXY, QgsRasterLayer, QgsRectangle

import test_rational_basin_dialog as fixture
from test_crop_map_editor import submit_value
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.po_clip import PoClipTask
from caumax_consulta.session_store import load_session, save_session


class CropEditDialogTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.dialog = self.case.dialog
        self.widget = self.dialog.basin_hydrology_widget
        self.folder = self.case.fixture.folder
        self.project = self.case.project
        self.case.iface.messageBar = lambda: self.bar
        self.bar = Mock()
        self.po500_source = str(self.folder / 'fixture-miteco-500.tif')
        fixture._write(Path(self.po500_source), np.full((5, 5), 17, dtype=np.float32),
                       (self.dialog.query.x - 1250, 500, 0, self.dialog.query.y + 1250, 0, -500),
                       self.case.fixture.reference)
        self.source_overrides = {}
        sources = patch('caumax_consulta.basin_hydrology.source_paths', side_effect=self.source_paths)
        sources.start()
        self.addCleanup(sources.stop)
        # The fixture renders a stable 25 m basin but does not request the
        # optional climate calculation. Start it explicitly, as the user does
        # through the live dialog, then complete the actual QgsTask.
        self.dialog._calculate_basin_hydrology('both')
        calculation = self.case.manager.tasks[-1]
        calculated = calculation.run()
        self.assertTrue(calculated, calculation.error)
        calculation.finished(calculated)
        self.dialog._auto_hydrology_timer.stop()
        self.warnings = patch('caumax_consulta.basin_dialog.QMessageBox.warning').start()
        self.addCleanup(patch.stopall)
        output = patch('caumax_consulta.basin_dialog.results_directory', return_value=self.folder)
        output.start()
        self.addCleanup(output.stop)
        self.originals = {p: Path(p).read_bytes() for p in
                          [self.case.sources['p0'], self.po500_source, *self.case.sources['rainfall'].values()]}

    def source_paths(self, _query):
        return dict(self.case.sources, po_sources={
            'adr100': self.source_overrides.get('adr100', self.case.sources['p0']),
            'miteco500': self.source_overrides.get('miteco500', self.po500_source),
        })

    def crop(self, kind):
        if kind in ('po', 'po500'):
            self.dialog._clip_po_to_basin(kind)
        else:
            self.dialog._clip_pd_to_basin(self.widget.selected_pd_period())
        task = self.case.manager.tasks[-1]
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        return getattr(self.dialog, '_' + kind + '_clip_path')

    def begin_edit(self, kind, value=1000):
        previous_tool = self.case.canvas.mapTool()
        self.dialog._edit_clipped_raster(kind)
        editor = self.dialog._clip_editor
        self.assertIsNotNone(editor, str(self.warnings.call_args))
        self.assertFalse(editor.isModal())
        self.assertIsNot(self.case.canvas.mapTool(), previous_tool)
        row, col = np.argwhere(editor.model.basin_mask)[0]
        self.assertTrue(editor.model.setData(editor.model.index(int(row), int(col)), str(value)))
        editor.accept()
        self.assertIsNone(self.dialog._clip_editor)
        self.assertIs(self.case.canvas.mapTool(), previous_tool)
        task = self.dialog._clip_edit_task
        self.assertIsInstance(task, CropEditTask, str(self.warnings.call_args))
        self.assertFalse(self.widget.po_edit_button.isEnabled())
        self.assertFalse(self.widget.po_miteco_edit_button.isEnabled())
        self.assertFalse(self.widget.pd_edit_button.isEnabled())
        return task

    def finish_edit(self, task):
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        self.assertIsNone(self.dialog._clip_edit_task)

    def assert_originals(self):
        for path, data in self.originals.items():
            self.assertEqual(Path(path).read_bytes(), data)

    def assert_undo_preserves_saved_crop(self, kind, path):
        baseline = (self.widget.snapshot(), path.read_bytes(), len(self.case.manager.tasks))
        canvas = self.case.canvas
        prior_tool = canvas.mapTool()
        self.control(kind, 'edit_button').click()
        editor = self.dialog._clip_editor
        self.assertIsNotNone(editor)
        self.assertIs(canvas.mapTool(), editor._map_tool)
        self.assertEqual(canvas.cursor().shape(), Qt.CrossCursor)
        row, col = map(int, np.argwhere(editor.model.basin_mask)[0])
        index = editor.model.index(row, col)
        original_value = index.data()
        self.assertTrue(editor.model.setData(index, '2468,5'))
        self.assertEqual(index.data(), '2468,5')
        undo = next(button for button in editor.findChildren(QPushButton)
                    if button.text() == 'Deshacer')
        undo.click()
        self.assertEqual(index.data(), original_value)
        self.assertFalse(editor.model.edits)
        self.assertIs(canvas.mapTool(), editor._map_tool)
        editor.accept()
        self.assertIs(canvas.mapTool(), prior_tool)
        self.assertIsNone(self.dialog._clip_edit_task)
        self.assertIsNone(self.dialog._clip_editor)
        self.assertEqual(getattr(self.dialog, f'_{kind}_clip_path'), path)
        self.assertEqual((self.widget.snapshot(), path.read_bytes(), len(self.case.manager.tasks)), baseline)

    def test_native_500_clips_keep_the_fringe_on_disk_and_toggle_only_the_map(self):
        self.verify_native_buffer()

    def test_snczi_500_clips_share_the_same_buffer_controls_and_statistics(self):
        self.verify_native_buffer(snczi=True)

    def test_existing_500_metre_buffers_remain_visible_and_editable(self):
        self.verify_native_buffer(legacy=True)

    def test_rational_improved_mdt_crops_start_with_their_500_metre_buffer_visible(self):
        for resolution in (25, 5):
            with self.subTest(resolution=resolution):
                self.verify_improved_buffer(resolution)

    def test_snczi_improved_mdt_crops_start_with_their_500_metre_buffer_visible(self):
        for resolution in (25, 5):
            with self.subTest(resolution=resolution):
                self.verify_improved_buffer(resolution, snczi=True)

    def verify_improved_buffer(self, resolution, *, snczi=False):
        from caumax_consulta.basin_hydrology import basin_raster_mean
        from caumax_consulta.po_clip import BUFFER_METADATA, clip_layer_path
        from qgis.core import QgsGeometry

        if resolution == 5:
            variant = self.case.fine_variant()
            query, analysis = variant['query'], variant['analysis']
        else:
            query, analysis = self.case.fixture.query, self.case.fixture.analysis
        self.assertEqual((analysis.cell_width, analysis.cell_height), (resolution, resolution))
        basin = QgsGeometry()
        basin.fromWkb(analysis.geometry_wkb)
        expanded = basin.buffer(495, 16)
        target = SimpleNamespace(geometry_wkb=bytes(expanded.asWkb()), crs_wkt=analysis.crs_wkt,
                                 area_m2=expanded.area())

        # The basin and its enlarged footprint cross the 500 m source pixels
        # away from their edges. A centre-only cutline for the buffer would
        # drop the diagonal neighbours and leave part of the footprint empty.
        center_x, center_y = query.x + 5, query.y + 5
        self.assertTrue(basin.contains(QgsPointXY(center_x, center_y)))
        transform = (center_x - 1750, 500, 0, center_y + 1750, 0, -500)
        sources = {}
        for kind, offset in (('po', 10), ('po500', 20), ('pd', 40)):
            path = self.folder / f'{kind}-source-500-for-{resolution}.tif'
            values = np.arange(49, dtype=np.float32).reshape(7, 7) + offset
            fixture._write(path, values, transform, self.case.fixture.reference)
            sources[kind] = str(path)
            self.originals[str(path)] = path.read_bytes()
        self.case.sources['p0'] = sources['po']
        self.po500_source = sources['po500']
        self.case.sources['rainfall'].update(dict.fromkeys(self.case.sources['rainfall'], sources['pd']))

        snapshot = fixture.raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            if snczi:
                query = replace(query, source_kind='caumax_raster', rational_context=None,
                                flow=40., period=100)
            self.dialog = self.case.make_dialog(query=query)
            self.dialog.analysis = analysis
            self.dialog._active_resolution_key = str(resolution)
            self.dialog._display_analysis()
        self.widget = self.dialog.basin_hydrology_widget
        self.dialog._calculate_basin_hydrology('both')
        task = self.case.manager.tasks[-1]
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        before = self.widget.snapshot()

        for kind, mean in (('po', 34), ('po500', 44), ('pd', 64)):
            with self.subTest(kind=kind):
                path = self.crop(kind)
                check = self.control(kind, 'buffer_check')
                self.assertTrue(check.isEnabled())
                self.assertTrue(check.isChecked())
                layer = self.dialog._active_clip_layer(kind)
                self.assertEqual(clip_layer_path(layer).resolve(), path.resolve())
                self.assertIs(self.project.layerTreeRoot().findLayer(layer.id()).parent(),
                              self.project.layerTreeRoot())
                self.assertEqual(layer.renderer().alphaBand(), -1)
                raw = gdal.Open(str(path), gdal.GA_ReadOnly)
                self.assertEqual(raw.GetMetadataItem(BUFFER_METADATA), '500')
                self.assertEqual(raw.GetGeoTransform()[1:3], (500., 0.))
                self.assertEqual(raw.GetGeoTransform()[4:6], (0., -500.))
                values = raw.ReadAsArray()
                visible = gdal.Open(layer.source(), gdal.GA_ReadOnly)
                strict = visible.GetRasterBand(2).ReadAsArray() == 255
                valid = values != raw.GetRasterBand(1).GetNoDataValue()
                self.assertEqual(np.count_nonzero(strict & valid), 1)
                row, col = map(int, np.argwhere(valid & ~strict)[0])
                strict_row, strict_col = map(int, np.argwhere(strict & valid)[0])
                raw = visible = None
                self.assertAlmostEqual(basin_raster_mean(analysis, path)['mean_mm'], mean)
                self.assertAlmostEqual(basin_raster_mean(target, path)['valid_fraction'], 1.0)
                shown = layer.renderer().block(1, layer.extent(), values.shape[1], values.shape[0])
                self.assertGreater(QColor.fromRgba(shown.color(row, col)).alpha(), 0)
                check.click()
                self.assertFalse(check.isChecked())
                self.assertEqual(layer.renderer().alphaBand(), 2)
                hidden = layer.renderer().block(1, layer.extent(), values.shape[1], values.shape[0])
                self.assertEqual(QColor.fromRgba(hidden.color(row, col)).alpha(), 0)
                self.assertGreater(QColor.fromRgba(hidden.color(strict_row, strict_col)).alpha(), 0)
                destination = self.folder / f'export-{kind}-{resolution}.tif'
                with patch('caumax_consulta.improved_storage.generated_layers_directory',
                           return_value=self.folder), patch.object(
                               QFileDialog, 'getSaveFileName', return_value=(str(destination), '')):
                    self.control(kind, 'export_button').click()
                self.assertFalse(self.warnings.called, str(self.warnings.call_args))
                self.assertEqual(destination.read_bytes(), path.read_bytes())
                self.assertEqual(self.widget.snapshot(), before)
                self.crop(kind)
                self.assertTrue(check.isChecked())
                self.assertEqual(self.dialog._active_clip_layer(kind).renderer().alphaBand(), -1)
        self.assert_originals()

    def verify_native_buffer(self, *, snczi=False, legacy=False):
        from caumax_consulta.basin_hydrology import basin_raster_mean
        from caumax_consulta.po_clip import BUFFER_METADATA, clip_layer_path
        from qgis.core import QgsGeometry

        f = self.case.fixture
        query = self.dialog.query
        transform = (query.x - 2250, 500, 0, query.y + 2250, 0, -500)
        directions = self.folder / 'fixture-d8-500.tif'
        dem = self.folder / 'fixture-dem-500.tif'
        fixture._write(directions, f.calc.dirs, transform, f.reference)
        fixture._write(dem, f.calc.mdt, transform, f.reference)
        query = replace(query, dem_path=str(dem), directions_path=str(directions))
        if snczi:
            query = replace(query, source_kind='caumax_raster', rational_context=None,
                            flow=40., period=100)
            with patch('caumax_consulta.flow_quantiles.sample_quantiles',
                       return_value=fixture.raster_snapshot()):
                self.dialog = self.case.make_dialog(query=query)
            self.widget = self.dialog.basin_hydrology_widget
        self.dialog.query = query
        self.dialog.analysis = analysis = fixture.analyze_basin(directions, dem, query.x, query.y)
        self.assertEqual((analysis.cell_width, analysis.cell_height), (500., 500.))
        basin = QgsGeometry()
        basin.fromWkb(analysis.geometry_wkb)
        revised = basin.buffer(700, 16)
        extended = SimpleNamespace(geometry_wkb=bytes(revised.asWkb()), crs_wkt=analysis.crs_wkt,
                                   area_m2=revised.area())
        hydrology_transform = (transform[0] - 500, 500, 0, transform[3] + 500, 0, -500)
        for kind, offset in (('po', 10), ('po500', 20), ('pd', 40)):
            path = self.folder / (kind + '-oficial-500.tif')
            values = np.full((11, 11), 99. + offset, dtype=np.float32)
            values[2:-2, 2:-2] = offset
            fixture._write(path, values, hydrology_transform, f.reference)
            self.originals[str(path)] = path.read_bytes()
            if kind == 'po':
                self.case.sources['p0'] = str(path)
            elif kind == 'po500':
                self.po500_source = str(path)
            else:
                self.case.sources['rainfall'].update(dict.fromkeys(self.case.sources['rainfall'], str(path)))
        snapshot = fixture.raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            self.dialog._display_analysis()
        self.dialog._update_smoothing()
        self.dialog.show()
        self.case.fixture.app.processEvents()
        self.dialog._calculate_basin_hydrology('both')
        task = self.case.manager.tasks[-1]
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        before = self.widget.snapshot()
        for kind, mean in (('po', 10), ('po500', 20), ('pd', 40)):
            with self.subTest(kind=kind):
                if snczi:
                    section = 3 if kind in ('po', 'po500') else 1
                    self.dialog.analysis_tabs.setCurrentIndex(self.dialog.analysis_tab_ids.index(section))
                    self.case.fixture.app.processEvents()
                check = self.control(kind, 'buffer_check')
                self.assertFalse(check.isChecked())
                if legacy:
                    with patch.object(self.dialog, '_clip_buffer_metres', return_value=500):
                        path = self.crop(kind)
                else:
                    self.crop(kind)
                    check.click()
                    self.assertTrue(check.isChecked())
                    path = self.crop(kind)
                self.assertFalse(check.isChecked())
                root_bytes = path.read_bytes()
                layer = self.dialog._active_clip_layer(kind)
                self.assertEqual(clip_layer_path(layer).resolve(), path.resolve())
                self.assertFalse(check.isChecked())
                self.assertEqual(layer.renderer().alphaBand(), 2)
                self.assertIs(self.project.layerTreeRoot().findLayer(layer.id()).parent(),
                              self.project.layerTreeRoot())
                raster = gdal.Open(str(path), gdal.GA_ReadOnly)
                mask_view = gdal.Open(layer.source(), gdal.GA_ReadOnly)
                self.assertEqual(raster.GetMetadataItem(BUFFER_METADATA), '500' if legacy else '1000')
                crop_x, step_x, rotation_x, crop_y, rotation_y, step_y = raster.GetGeoTransform()
                self.assertEqual((step_x, rotation_x, rotation_y, step_y), (500., 0., 0., -500.))
                for shift in ((crop_x - hydrology_transform[0]) / step_x,
                              (crop_y - hydrology_transform[3]) / step_y):
                    self.assertAlmostEqual(shift, round(shift))
                values = raster.ReadAsArray()
                opaque = mask_view.GetRasterBand(2).ReadAsArray() == 255
                valid = values != raster.GetRasterBand(1).GetNoDataValue()
                skirt = valid & ~opaque
                self.assertEqual(np.count_nonzero(skirt), 32 if legacy else 68)
                self.assertEqual(np.count_nonzero(opaque), 49)
                row, col = map(int, np.argwhere(skirt)[0])
                raster = mask_view = None
                self.assertAlmostEqual(basin_raster_mean(analysis, path)['mean_mm'], mean)
                coverage = basin_raster_mean(extended, path)['valid_fraction']
                if legacy:
                    self.assertLess(coverage, 0.99)
                else:
                    self.assertAlmostEqual(coverage, 1.0)
                self.assertTrue(check.isEnabled())
                if kind in ('po', 'po500'):
                    export_button = self.control(kind, 'export_button')
                    self.assertIs(check.parentWidget(), export_button.parentWidget())
                    layout = check.parentWidget().layout()
                    distance = self.control(kind, 'buffer_metres')
                    self.assertEqual(distance.text(), '500 m' if legacy else '1000 m')
                    self.assertTrue(distance.isReadOnly())
                    self.assertEqual(layout.itemAt(0).layout().indexOf(check), 1)
                    self.assertEqual(layout.itemAt(0).layout().indexOf(distance), 2)
                    self.assertEqual(layout.itemAt(1).layout().indexOf(export_button), 2)
                else:
                    self.assertIs(check.parentWidget(), self.widget.pd_edit_button.parentWidget())
                    layout = check.parentWidget().layout()
                    self.assertLess(layout.indexOf(check), layout.indexOf(self.widget.pd_edit_button))
                initial = layer.renderer().block(1, layer.extent(), values.shape[1], values.shape[0])
                self.assertEqual(QColor.fromRgba(initial.color(row, col)).alpha(), 0)
                check.click()
                self.assertIs(self.dialog._active_clip_layer(kind), layer)
                self.assertEqual(layer.renderer().alphaBand(), -1)
                shown = layer.renderer().block(1, layer.extent(), values.shape[1], values.shape[0])
                self.assertGreater(QColor.fromRgba(shown.color(row, col)).alpha(), 0)
                check.click()
                self.assertEqual(layer.renderer().alphaBand(), 2)
                strict = layer.renderer().block(1, layer.extent(), values.shape[1], values.shape[0])
                self.assertEqual(QColor.fromRgba(strict.color(row, col)).alpha(), 0)
                if kind == 'po':
                    self.widget.po_ramp_requested.emit('terrain_warm')
                elif kind == 'po500':
                    self.widget.po_source_ramp_requested.emit('miteco500', 'blue_red')
                else:
                    self.widget.pd_ramp_requested.emit('terrain')
                self.assertEqual(layer.renderer().alphaBand(), 2)
                self.assertEqual(path.read_bytes(), root_bytes)
                self.assertEqual(self.widget.snapshot(), before)
                self.dialog._edit_clipped_raster(kind)
                editor = self.dialog._clip_editor
                self.assertIsNotNone(editor)
                np.testing.assert_array_equal(editor.model.basin_mask, opaque & editor.model.grid.valid)
                selection = np.zeros_like(opaque)
                selection[row, col] = True
                editor._pick_cells(selection, False)
                with submit_value('p90'):
                    editor.assign_value.click()
                self.assertEqual(editor.model.edits[(row, col)], mean)
                self.finish_edit(self.dialog._clip_edit_task)
                self.assertIs(self.dialog._clip_editor, editor)
                self.assertEqual(editor.model.grid.physical(row, col), mean)
                self.assertTrue(editor.model.setData(editor.model.index(row, col), '850'))
                editor.accept()
                task = self.dialog._clip_edit_task
                self.finish_edit(task)
                edited = self.dialog._active_clip_layer(kind)
                self.assertEqual(edited.renderer().alphaBand(), 2)
                self.assertAlmostEqual(basin_raster_mean(analysis, task.path)['mean_mm'], mean)
                output = self.folder / (kind + '-exportado.tif')
                with patch('caumax_consulta.improved_storage.generated_layers_directory',
                           return_value=self.folder), patch.object(
                               QFileDialog, 'getSaveFileName', return_value=(str(output), '')):
                    self.control(kind, 'export_button').click()
                self.assertEqual(output.read_bytes(), task.path.read_bytes())
                self.assertEqual(path.read_bytes(), root_bytes)
                check.click()
                self.assertEqual(edited.renderer().alphaBand(), -1)
                before = self.widget.snapshot()
        self.assert_originals()

    def test_edit_po_and_pd_preserves_native_calculator_and_root_layers(self):
        native_before = deepcopy(self.dialog.query.rational_context)
        native_flow = self.dialog.query.flow
        tree = self.project.layerTreeRoot()
        official = tree.addGroup('CAUMAX_CAPAS')
        bridge = self.project.layerTreeRegistryBridge()
        bridge.setLayerInsertionPoint(official, 0)
        self.addCleanup(bridge.setLayerInsertionPoint, tree, 0)
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                self.crop(kind)
                check = self.control(kind, 'buffer_check')
                self.assertTrue(check.isEnabled())
                self.assertTrue(check.isChecked())
                check.click()
                old_layer = self.dialog._active_clip_layer(kind)
                old_id = old_layer.id()
                old_layer.renderer().setOpacity(.42)
                tree.findLayer(old_id).setItemVisibilityChecked(False)
                before = self.widget.snapshot()
                task = self.begin_edit(kind)
                self.finish_edit(task)
                self.assertNotIn(old_id, self.project.mapLayers())
                layer = self.dialog._active_clip_layer(kind)
                node = tree.findLayer(layer.id())
                self.assertIs(node.parent(), tree)
                self.assertFalse(node.itemVisibilityChecked())
                self.assertAlmostEqual(layer.renderer().opacity(), .42)
                self.assertFalse(check.isChecked())
                self.assertEqual(layer.renderer().alphaBand(), 2)
                self.assertTrue(layer.name().endswith(' · Editado'))
                after = self.widget.snapshot()
                if kind == 'po':
                    self.assertNotEqual(before['p0_result']['mean_mm'], after['p0_result']['mean_mm'])
                    self.assertEqual(before['rainfall_results'], after['rainfall_results'])
                else:
                    self.assertEqual(before['p0_result'], after['p0_result'])
                    for period in ('2', '5', '10', '25', '500'):
                        self.assertEqual(before['rainfall_results'][period], after['rainfall_results'][period])
                self.assert_undo_preserves_saved_crop(kind, task.path)
        self.assertEqual(official.children(), [])
        self.assertEqual(self.dialog.query.rational_context, native_before)
        self.assertEqual(self.dialog.query.flow, native_flow)
        self.assert_originals()

    def open_snczi_clip_dialog(self):
        state = self.widget.snapshot()
        query = replace(self.dialog.query, source_kind='caumax_raster',
                        rational_context=None, period=100, flow=40.)
        quantiles = fixture.raster_snapshot()
        quantiles.update(point=dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt()),
                         input_flow=query.flow, input_period=query.period)
        with patch('caumax_consulta.flow_quantiles.sample_quantiles',
                   return_value=quantiles):
            self.dialog = self.case.make_dialog(query=query)
        self.widget = self.dialog.basin_hydrology_widget
        self.widget.set_analysis(self.dialog.analysis, state=state)
        return query

    def test_snczi_clip_tools_edit_export_and_restore_both_products(self):
        query = self.open_snczi_clip_dialog()
        tree = self.project.layerTreeRoot()
        official = tree.addGroup('CAUMAX_CAPAS')
        bridge = self.project.layerTreeRegistryBridge()
        bridge.setLayerInsertionPoint(official, 0)
        self.addCleanup(bridge.setLayerInsertionPoint, tree, 0)
        saved = {}
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                button = self.control(kind, 'edit_button')
                self.assertFalse(button.isHidden())
                self.assertFalse(button.isEnabled())
                self.crop(kind)
                self.assertTrue(button.isEnabled())
                self.assertTrue(self.control(kind, 'ramp_button').isEnabled())
                self.assertTrue(self.control(kind, 'export_button').isEnabled())
                task = self.begin_edit(kind)
                self.finish_edit(task)
                self.assert_undo_preserves_saved_crop(kind, task.path)
                destination = self.folder / f'snczi-export-{kind}.tif'
                with patch('caumax_consulta.improved_storage.generated_layers_directory',
                           return_value=self.folder), patch.object(
                               QFileDialog, 'getSaveFileName', return_value=(str(destination), '')):
                    self.control(kind, 'export_button').click()
                self.assertFalse(self.warnings.called, str(self.warnings.call_args))
                self.assertEqual(destination.read_bytes(), task.path.read_bytes())
                saved[kind] = destination
        self.assertEqual(official.children(), [])
        path = self.folder / 'consulta-snczi-editada.json'
        save_session(path, self.dialog.analysis, query, self.dialog.get_smoothing_state())
        reopened = self.case.make_dialog(load_session(path), query=query)
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), self.widget.snapshot())
        for kind, destination in saved.items():
            self.assertEqual(getattr(reopened, f'_{kind}_clip_path'), destination)
            self.assertTrue(getattr(reopened.basin_hydrology_widget, f'{kind}_edit_button').isEnabled())
            self.assertIs(tree.findLayer(reopened._active_clip_layer(kind).id()).parent(), tree)
        self.assertEqual(reopened.query.flow, query.flow)
        self.assertEqual(reopened.quantiles_widget.snapshot(), self.dialog.quantiles_widget.snapshot())
        self.assert_originals()

    def test_cancel_editor_and_running_task_preserves_previous_state(self):
        path = self.crop('po')
        before = self.widget.snapshot()
        self.dialog._edit_clipped_raster('po')
        self.dialog._clip_editor.reject()
        self.assertIsNone(self.dialog._clip_edit_task)
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        self.dialog._cancel_basin_hydrology()
        task.finished(False)
        self.assertFalse(task.path.exists())
        self.assertEqual(self.widget.snapshot(), before)
        self.assertEqual(self.dialog._po_clip_path, path)
        self.assert_originals()

    def test_period_change_discards_pending_pd_edit(self):
        self.crop('pd')
        before = self.widget.snapshot()
        task = self.begin_edit('pd')
        self.assertTrue(task.run(), task.error)
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        task.finished(True)
        self.assertFalse(task.path.exists())
        self.assertEqual(self.widget.snapshot(), before)
        self.assertIsNone(self.dialog._pd_clip_path)
        self.assertTrue(self.widget.pd_clip_button.isEnabled())
        self.assert_originals()

    def test_changing_period_closes_modeless_pd_editor_and_releases_the_map(self):
        self.crop('pd')
        before = self.widget.snapshot()
        previous_tool = self.case.canvas.mapTool()
        self.dialog._edit_clipped_raster('pd')
        editor = self.dialog._clip_editor
        self.assertIsNotNone(editor)
        row, col = np.argwhere(editor.model.basin_mask)[0]
        self.assertTrue(editor.model.setData(editor.model.index(int(row), int(col)), '13,5'))
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        self.assertIsNone(self.dialog._clip_editor)
        self.assertIsNone(self.dialog._clip_edit_task)
        self.assertIs(self.case.canvas.mapTool(), previous_tool)
        self.assertTrue(self.widget.pd_clip_button.isEnabled())
        self.assertEqual(self.widget.snapshot(), before)
        self.assert_originals()

    def test_ic52_applies_raster_edits_from_map_and_table_and_can_undo(self):
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                self.verify_automatic_crop_save(kind)

    def test_snczi_applies_raster_edits_from_map_and_table_and_can_undo(self):
        self.open_snczi_clip_dialog()
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                self.verify_automatic_crop_save(kind)

    def verify_automatic_crop_save(self, kind):
        source_crop = self.crop(kind)
        original_bytes = source_crop.read_bytes()
        period = self.widget.selected_pd_period() if kind == 'pd' else None
        before = self.dialog._crop_record(kind, period)['mean_mm']
        source_layer = self.dialog._active_clip_layer(kind)
        layer_id = source_layer.id()
        ramp = source_layer.customProperty('HidroCAUMAX/ramp_key')
        scale_property = 'HidroCAUMAX/ramp_display_range_mm'
        old_scale = source_layer.customProperty(scale_property)
        canvas = self.case.canvas
        canvas.resize(500, 400)
        canvas.setExtent(QgsRectangle(0, 0, 225, 225))
        canvas.show()
        self.case.fixture.app.processEvents()
        self.dialog._edit_clipped_raster(kind)
        editor = self.dialog._clip_editor
        self.assertIsNotNone(editor)
        grid = editor.model.grid
        cells = [tuple(map(int, cell)) for cell in np.argwhere(editor.model.basin_mask)[:2]]
        initial = {cell: grid.physical(*cell) for cell in cells}
        for (row, col), modifiers in zip(cells, (Qt.NoModifier, Qt.ControlModifier)):
            x, y = gdal.ApplyGeoTransform(grid.transform, col + .5, row + .5)
            pixel = canvas.mapSettings().mapToPixel().transform(QgsPointXY(x, y))
            position = QPoint(round(pixel.x()), round(pixel.y()))
            self.assertTrue(canvas.viewport().rect().contains(position))
            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, modifiers, pos=position)
        self.assertEqual(np.count_nonzero(editor.selection_mask), len(cells))
        with submit_value('value', '16000,5'):
            QTest.mouseClick(canvas.viewport(), Qt.RightButton, pos=position)
        self.assertEqual(editor.model.edits, dict.fromkeys(cells, 16000.5))
        self.assertEqual(source_crop.read_bytes(), original_bytes)
        task = self.dialog._clip_edit_task
        self.assertIsNotNone(task)
        self.assertFalse(editor.assign_value.isEnabled())
        self.assertEqual(self.dialog._crop_record(kind, period)['mean_mm'], before)
        self.finish_edit(task)
        self.assertIs(self.dialog._clip_editor, editor)
        self.assertEqual(np.count_nonzero(editor.selection_mask), len(cells))
        self.assertEqual(editor.model.grid.path, task.path)
        self.assertFalse(editor.model.edits)
        edited = gdal.Open(str(task.path), gdal.GA_ReadOnly)
        value = edited.GetRasterBand(1).ReadAsArray(col, row, 1, 1).item()
        edited = None
        self.assertEqual(value, 16000.5)
        self.assertNotEqual(self.dialog._crop_record(kind, period)['mean_mm'], before)
        layer = self.dialog._active_clip_layer(kind)
        self.assertNotEqual(layer.id(), layer_id)
        self.assertIsNone(self.project.mapLayer(layer_id))
        self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'), ramp)
        self.assertGreater(layer.customProperty(scale_property)[-1], old_scale[-1])

        row, col = cells[0]
        index = editor.model.index(row, col)
        editor.view.scrollTo(index)
        center = editor.view.visualRect(index).center()
        QTest.mouseClick(editor.view.viewport(), Qt.LeftButton, pos=center)
        QTest.mouseDClick(editor.view.viewport(), Qt.LeftButton, pos=center)
        field = editor.view.findChild(QLineEdit)
        self.assertIsNotNone(field)
        field.setText('17001,5')
        QTest.keyClick(field, Qt.Key_Return)
        QTest.qWait(5)
        next_task = self.dialog._clip_edit_task
        self.assertIsNotNone(next_task)
        self.assertEqual(next_task.grid.path, task.path)
        self.finish_edit(next_task)
        self.assertEqual(editor.model.grid.physical(row, col), 17001.5)
        self.assertEqual(editor.model.grid.physical(*cells[1]), 16000.5)

        editor.undo_edits.click()
        undo_task = self.dialog._clip_edit_task
        self.assertIsNotNone(undo_task)
        self.assertEqual(undo_task.edits, initial)
        self.finish_edit(undo_task)
        self.assertEqual(editor.model.grid.path, undo_task.path)
        self.assertAlmostEqual(self.dialog._crop_record(kind, period)['mean_mm'], before)
        for cell, value in initial.items():
            self.assertEqual(editor.model.grid.physical(*cell), value)
        editor.undo_edits.click()
        self.assertIsNone(self.dialog._clip_edit_task)
        editor.reject()

        destination = self.folder / f'exported-auto-{kind}.tif'
        with patch('caumax_consulta.improved_storage.generated_layers_directory',
                   return_value=self.folder), patch.object(
                       QFileDialog, 'getSaveFileName', return_value=(str(destination), '')):
            self.control(kind, 'export_button').click()
        self.assertEqual(destination.read_bytes(), undo_task.path.read_bytes())
        self.assertEqual(source_crop.read_bytes(), original_bytes)
        self.assert_originals()

    def test_auto_save_can_retry_after_a_failed_publication(self):
        source = self.crop('po')
        self.dialog._edit_clipped_raster('po')
        editor = self.dialog._clip_editor
        cell = tuple(map(int, np.argwhere(editor.model.basin_mask)[0]))
        initial = editor.model.grid.physical(*cell)
        selected = np.zeros_like(editor.selection_mask)
        selected[cell] = True
        editor._pick_cells(selected, False)
        with submit_value('add', '10'):
            editor.assign_value.click()
        task = self.dialog._clip_edit_task
        self.assertTrue(task.run(), task.error)
        with patch.object(self.dialog, '_cache_variant_state', side_effect=ValueError('fallo simulado')):
            task.finished(True)
        self.assertTrue(self.warnings.called)
        self.assertFalse(task.path.exists())
        self.assertIs(self.dialog._clip_editor, editor)
        self.assertTrue(editor.assign_value.isEnabled())
        self.assertEqual(editor.model.edits, {cell: initial + 10})
        self.assertEqual(self.dialog._po_clip_path, source)

        self.warnings.reset_mock()
        editor._save_button.click()
        retry = self.dialog._clip_edit_task
        self.assertIsNotNone(retry)
        self.assertEqual(retry.edits, task.edits)
        self.finish_edit(retry)
        self.assertIsNone(self.dialog._clip_editor)
        self.assertEqual(self.dialog._po_clip_path, retry.path)

    def test_cancel_pending_auto_save_preserves_the_last_applied_copy(self):
        self.crop('pd')
        self.dialog._edit_clipped_raster('pd')
        editor = self.dialog._clip_editor
        cell = tuple(map(int, np.argwhere(editor.model.basin_mask)[0]))
        selected = np.zeros_like(editor.selection_mask)
        selected[cell] = True
        editor._pick_cells(selected, False)
        with submit_value('add', '10'):
            editor.assign_value.click()
        applied = self.dialog._clip_edit_task
        self.finish_edit(applied)
        before = self.widget.snapshot()
        with submit_value('add', '20'):
            editor.assign_value.click()
        cancelled = self.dialog._clip_edit_task
        self.assertTrue(cancelled.run(), cancelled.error)
        editor.reject()
        self.assertIsNone(self.dialog._clip_edit_task)
        self.assertIsNone(self.dialog._clip_editor)
        cancelled.finished(True)
        self.assertFalse(cancelled.path.exists())
        self.assertEqual(self.dialog._pd_clip_path, applied.path)
        self.assertEqual(self.widget.snapshot(), before)

    def test_recalculation_cannot_race_with_an_edit(self):
        self.crop('po')
        task = self.begin_edit('po')
        count = len(self.case.manager.tasks)
        self.dialog._calculate_basin_hydrology('both')
        self.assertEqual(len(self.case.manager.tasks), count)
        self.finish_edit(task)

    def test_publication_failure_restores_stats_and_old_layer(self):
        path = self.crop('po')
        before, layers = self.widget.snapshot(), set(self.project.mapLayers())
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        with patch.object(self.dialog, '_cache_variant_state', side_effect=ValueError('fallo simulado')):
            task.finished(True)
        self.assertTrue(self.warnings.called)
        self.assertEqual(self.widget.snapshot(), before)
        self.assertEqual(self.dialog._po_clip_path, path)
        self.assertEqual(set(self.project.mapLayers()), layers)
        self.assertFalse(task.path.exists())
        self.assert_originals()

    def test_save_reopen_and_switch_pd_period_preserves_each_edit(self):
        for kind in ('po', 'pd'):
            self.crop(kind)
            self.finish_edit(self.begin_edit(kind))
        snapshot = self.widget.snapshot()
        state = self.dialog.get_smoothing_state()
        path = self.folder/'edicion.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        saved = load_session(path)
        reopened = self.case.make_dialog(saved)
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), snapshot)
        self.assertTrue(reopened.basin_hydrology_widget.po_edit_button.isEnabled())
        self.assertTrue(reopened.basin_hydrology_widget.pd_edit_button.isEnabled())
        edited = self.dialog._pd_clip_path
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(100))
        self.assertEqual(self.widget.snapshot(), snapshot)
        self.assertTrue(edited.is_file())
        self.assertEqual(reopened._pd_clip_path, edited)
        self.assert_originals()

    def test_rational_crops_use_new_palettes_and_retain_explicit_choices(self):
        self.verify_default_and_explicit_clip_palettes(self.dialog.query)

    def test_snczi_crops_use_new_palettes_and_retain_explicit_choices(self):
        self.verify_default_and_explicit_clip_palettes(self.open_snczi_clip_dialog())

    def verify_default_and_explicit_clip_palettes(self, query):
        from caumax_consulta.po_style import ramp_labels

        default_styles = {'po': ('terrain', ('#f2e8d3', '#526c55')),
                          'pd': ('contrast_max', ('#f2f7f8', '#344e84'))}
        explicit_styles = {'po': ('original', ('#f4eddd', '#457683')),
                           'pd': ('contrast', ('#f2f8fb', '#286386'))}

        def verify_style(dialog, kind, expected):
            key, colors = expected
            layer = dialog._active_clip_layer(kind)
            self.assertIsNotNone(layer)
            self.assertEqual(layer.customProperty('HidroCAUMAX/ramp_key'), key)
            shader = layer.renderer().shader().rasterShaderFunction()
            stops = shader.colorRampItemList()
            self.assertEqual((stops[0].color.name(), stops[-1].color.name()), colors)
            return layer

        for kind, expected in default_styles.items():
            with self.subTest(kind=kind, stage='new'):
                self.crop(kind)
                verify_style(self.dialog, kind, expected)
        self.assertNotIn('hydrology_clip_styles', self.dialog.get_smoothing_state())

        for kind, expected in explicit_styles.items():
            with self.subTest(kind=kind, stage='recrop'):
                key, _ = expected
                label = dict(ramp_labels(kind))[key]
                menu = self.control(kind, 'ramp_button').menu()
                next(action for action in menu.actions() if action.text() == label).trigger()
                verify_style(self.dialog, kind, expected)
                previous = getattr(self.dialog, f'_{kind}_clip_path')
                self.assertNotEqual(self.crop(kind), previous)
                self.assertFalse(previous.exists())
                verify_style(self.dialog, kind, expected)

        state = self.dialog.get_smoothing_state()
        self.assertEqual(state['hydrology_clip_styles'], {
            **{kind: {'key': key, 'fixed_range': None}
               for kind, (key, _) in explicit_styles.items()},
            'po500': {'key': 'terrain', 'fixed_range': None},
        })
        path = self.folder / 'paletas-elegidas.json'
        save_session(path, self.dialog.analysis, query, state)
        for kind in explicit_styles:
            self.project.removeMapLayer(self.dialog._active_clip_layer(kind).id())
        reopened = self.case.make_dialog(load_session(path), query=query)
        for kind, expected in explicit_styles.items():
            with self.subTest(kind=kind, stage='reopen'):
                verify_style(reopened, kind, expected)
        self.assert_originals()

    def test_fixed_pd_scale_applies_to_latest_period_and_survives_reopen(self):
        from caumax_consulta.po_clip import clip_layer_path

        scale_property = 'HidroCAUMAX/ramp_display_range_mm'
        po = self.crop('po')
        pd100 = self.crop('pd')
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        pd25 = self.crop('pd')
        layers = {clip_layer_path(layer): layer for layer in self.project.mapLayers().values()
                  if clip_layer_path(layer) in (po, pd100, pd25)}
        self.assertEqual(set(layers), {po, pd25})
        original_ranges = {path: list(layer.customProperty(scale_property))
                           for path, layer in layers.items()}
        original_crops = {path: path.read_bytes() for path in (po, pd100, pd25)}
        stats = self.widget.snapshot()
        limits = [7.25, 99.875]
        self.dialog._map_data = {'map_png': b'previous map'}
        self.dialog._restored = True
        with patch('caumax_consulta.basin_hydrology_widget.choose_fixed_clip_scale',
                   return_value=tuple(limits)):
            self.widget.clip_scale_requested.emit('pd')
        self.widget.pd_ramp_requested.emit('terrain')
        self.assertEqual(list(layers[pd25].customProperty(scale_property)), limits)
        self.assertEqual(layers[pd25].customProperty('HidroCAUMAX/ramp_key'), 'terrain')
        self.assertEqual(list(layers[po].customProperty(scale_property)), original_ranges[po])
        self.assertEqual(self.widget.snapshot(), stats)

        state = self.dialog.get_smoothing_state()
        self.assertNotIn('map_png', state)
        self.assertEqual(state['hydrology_clips']['pd']['display_range'], limits)
        path = self.folder / 'paletas-fijas.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        reopened = self.case.make_dialog(load_session(path))
        self.assertEqual(reopened.get_smoothing_state()['hydrology_clip_styles']['pd'],
                         {'key': 'terrain', 'fixed_range': limits})
        self.assertEqual(reopened.basin_hydrology_widget.selected_pd_period(), 25)
        reopened.basin_hydrology_widget.clip_auto_scale_requested.emit('pd')
        self.assertEqual(list(layers[pd25].customProperty(scale_property)), original_ranges[pd25])
        self.assertEqual(reopened.get_smoothing_state()['hydrology_clip_styles']['pd']['fixed_range'], None)
        self.assertEqual({path: path.read_bytes() for path in original_crops}, original_crops)
        self.assert_originals()

    def test_edited_po_reopens_with_its_chosen_automatic_palette_and_range(self):
        self.crop('po')
        state = self.dialog.get_smoothing_state()
        self.assertNotIn('hydrology_clip_styles', state)
        self.assertNotIn('display_range', state['hydrology_clips']['po'])
        self.widget.po_ramp_requested.emit('terrain_warm')
        task = self.begin_edit('po')
        self.finish_edit(task)
        state = self.dialog.get_smoothing_state()
        limits = state['hydrology_clips']['po']['display_range']
        self.assertEqual(state['hydrology_clip_styles']['po'],
                         {'key': 'terrain_warm', 'fixed_range': None})
        path = self.folder / 'paleta-po.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        layer = self.dialog._active_clip_layer('po')
        self.project.removeMapLayer(layer.id())
        reopened = self.case.make_dialog(load_session(path))
        restored = reopened._active_clip_layer('po')
        self.assertIsNotNone(restored)
        self.assertEqual(restored.customProperty('HidroCAUMAX/ramp_key'), 'terrain_warm')
        self.assertEqual(list(restored.customProperty('HidroCAUMAX/ramp_display_range_mm')), limits)
        self.assert_originals()

    def test_legacy_consultation_respects_a_palette_already_loaded_in_qgis(self):
        from caumax_consulta.po_style import apply_raster_style

        self.crop('pd')
        state = self.dialog.get_smoothing_state()
        self.assertNotIn('hydrology_clip_styles', state)
        path = self.folder / 'consulta-sin-estilo.json'
        save_session(path, self.dialog.analysis, self.dialog.query, state)
        layer = self.dialog._active_clip_layer('pd')
        apply_raster_style(layer, kind='pd', key='terrain')
        layer.renderer().setOpacity(.42)
        renderer = layer.renderer()
        reopened = self.case.make_dialog(load_session(path))
        restored = reopened._active_clip_layer('pd')
        self.assertIs(restored.renderer(), renderer)
        self.assertAlmostEqual(restored.renderer().opacity(), .42)
        self.assertEqual(reopened.get_smoothing_state()['hydrology_clip_styles']['pd']['key'], 'terrain')

    def test_reopening_with_changed_sources_keeps_stats_and_rejects_clip_files(self):
        for kind in ('po', 'pd'):
            self.crop(kind)
            self.finish_edit(self.begin_edit(kind))
        snapshot = self.widget.snapshot()
        path = self.folder / 'edited-stale.json'
        save_session(path, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        for source in (self.case.sources['p0'], self.case.sources['rainfall']['100']):
            stamp = Path(source).stat()
            os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))

        self.bar.reset_mock()
        reopened = self.case.make_dialog(load_session(path))
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), snapshot)
        self.assertIsNone(reopened._po_clip_path)
        self.assertIsNone(reopened._pd_clip_path)
        widget = reopened.basin_hydrology_widget
        for button in (widget.po_edit_button, widget.po_export_button,
                       widget.pd_edit_button, widget.pd_export_button):
            self.assertFalse(button.isEnabled())
        warnings = [call.args[1] for call in self.bar.pushMessage.call_args_list
                    if call.kwargs.get('level') == Qgis.Warning]
        self.assertTrue(any('P₀' in message and 'Pd-T' in message for message in warnings), warnings)
        self.assert_originals()

    def test_reopening_with_changed_edited_pixels_keeps_stats_and_rejects_clip(self):
        self.crop('po')
        edited = self.begin_edit('po')
        self.finish_edit(edited)
        snapshot = self.widget.snapshot()
        path = self.folder / 'edited-pixels-changed.json'
        save_session(path, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        self.project.removeMapLayer(self.dialog._active_clip_layer('po').id())
        row, col = next(iter(edited.edits))
        dataset = gdal.Open(str(edited.path), gdal.GA_Update)
        self.assertIsNotNone(dataset)
        band = dataset.GetRasterBand(1)
        value = band.ReadAsArray(col, row, 1, 1)
        self.assertEqual(band.WriteArray(value + 10, col, row), gdal.CE_None)
        band = dataset = None

        self.bar.reset_mock()
        reopened = self.case.make_dialog(load_session(path))
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), snapshot)
        self.assertIsNone(reopened._po_clip_path)
        self.assertFalse(reopened.basin_hydrology_widget.po_edit_button.isEnabled())
        self.assertFalse(reopened.basin_hydrology_widget.po_export_button.isEnabled())
        warnings = [call.args[1] for call in self.bar.pushMessage.call_args_list
                    if call.kwargs.get('level') == Qgis.Warning]
        self.assertTrue(any('P₀' in message for message in warnings), warnings)
        self.assert_originals()

    def request_fresh_crop(self, kind):
        # Exercise the transactional source replacement separately from the
        # on/off button, which now retires a displayed clip on a second click.
        if kind == 'pd':
            self.dialog._clip_pd_to_basin(self.widget.selected_pd_period())
        else:
            self.dialog._clip_po_to_basin(kind)

    def recrop(self, kind):
        count = len(self.case.manager.tasks)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes) as prompt:
            self.request_fresh_crop(kind)
        prompt.assert_not_called()
        self.assertEqual(len(self.case.manager.tasks), count + 1)
        task = self.case.manager.tasks[-1]
        self.assertIsInstance(task, PoClipTask)
        return task

    def click_new_crop(self, kind):
        self.control(kind, 'clip_button').click()
        task = getattr(self.dialog, '_' + kind + '_clip_task')
        self.assertIsInstance(task, PoClipTask, str(self.warnings.call_args))
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        layer = self.dialog._active_clip_layer(kind)
        self.assertIsNotNone(layer)
        self.assertTrue(self.project.layerTreeRoot().findLayer(layer.id()).itemVisibilityChecked())
        return layer

    def verify_crop_toggle(self):
        from caumax_consulta.po_clip import CLIP_VIEW_FILES_PROPERTY, clip_layer_path
        kinds = ('po', 'po500', 'pd')
        layers = {kind: self.click_new_crop(kind).id() for kind in kinds}
        for kind in kinds:
            with self.subTest(kind=kind):
                layer = self.project.mapLayer(layers[kind])
                path = clip_layer_path(layer)
                views = list(map(Path, layer.customProperty(CLIP_VIEW_FILES_PROPERTY, [])))
                self.assertTrue(path.is_file())
                self.assertTrue(views and all(file.is_file() for file in views))
                before = self.widget.snapshot()
                count = len(self.case.manager.tasks)
                self.control(kind, 'clip_button').click()
                self.assertEqual(len(self.case.manager.tasks), count)
                self.assertIsNone(self.project.mapLayer(layers[kind]))
                self.assertFalse(path.exists())
                self.assertFalse(any(file.exists() for file in views))
                self.assertIsNone(getattr(self.dialog, '_' + kind + '_clip_path'))
                self.assertNotIn(kind, [k for k, v in (self.dialog._snapshot_hydrology_clips() or {}).items() if v])
                for suffix in ('edit_button', 'export_button', 'buffer_check', 'ramp_button'):
                    self.assertFalse(self.control(kind, suffix).isEnabled(), suffix)
                self.assertEqual(before, self.widget.snapshot())
                for other in kinds:
                    if kind != other:
                        self.assertIsNotNone(self.project.mapLayer(layers[other]))
                replacement = self.click_new_crop(kind)
                self.assertNotEqual(path, clip_layer_path(replacement))
                layers[kind] = replacement.id()
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        self.assert_originals()

    def test_rational_toggle_removes_only_selected_crop_then_recreates_it(self):
        self.verify_crop_toggle()

    def test_snczi_toggle_removes_only_selected_crop_then_recreates_it(self):
        self.open_snczi_clip_dialog()
        self.verify_crop_toggle()

    def test_toggle_pd_changes_period_and_removes_only_the_selected_product(self):
        from caumax_consulta.po_clip import clip_layer_path
        old = self.click_new_crop('pd')
        path, old_id = clip_layer_path(old), old.id()
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        self.assertTrue(path.is_file())
        new = self.click_new_crop('pd')
        self.assertEqual(new.customProperty('HidroCAUMAX/return_period'), 25)
        self.assertIsNone(self.project.mapLayer(old_id))
        selected_path = clip_layer_path(new)
        self.widget.pd_clip_button.click()
        self.assertFalse(selected_path.exists())
        self.assertTrue(path.is_file())
        self.assertIsNone(self.dialog._pd_clip_path)
        self.assert_originals()

    def test_toggle_does_not_discard_applied_edits_or_exports(self):
        from caumax_consulta.po_clip import clip_layer_path
        self.click_new_crop('po')
        edit = self.begin_edit('po')
        self.finish_edit(edit)
        previous = self.dialog._active_clip_layer('po')
        view, layer_id = Path(previous.source()), previous.id()
        summary = self.widget.snapshot()
        self.widget.po_clip_button.click()
        self.assertIsNone(self.project.mapLayer(layer_id))
        self.assertFalse(view.exists())
        self.assertTrue(edit.path.exists())
        self.assertEqual(summary, self.widget.snapshot())
        self.widget.po_clip_button.click()
        self.assertEqual(edit.path, clip_layer_path(self.dialog._active_clip_layer('po')))
        target = self.folder / 'conservar.tif'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            self.widget.po_export_button.click()
        saved = target.read_bytes()
        self.widget.po_clip_button.click()
        self.assertEqual(target.read_bytes(), saved)
        self.assertFalse(edit.path.exists())
        self.assert_originals()

    def test_rational_fixed_po_cards_keep_independent_sources_and_native_settings(self):
        self.verify_fixed_po_cards()

    def test_snczi_fixed_po_cards_keep_independent_sources_and_native_settings(self):
        self.open_snczi_clip_dialog()
        self.verify_fixed_po_cards()

    def test_missing_adr_card_does_not_substitute_the_available_miteco_source(self):
        self.source_overrides['adr100'] = str(self.folder / 'missing-100.tif')
        current = self.widget.snapshot()
        count = len(self.case.manager.tasks)
        self.widget.po_clip_button.click()
        self.assertEqual(len(self.case.manager.tasks), count)
        self.assertTrue(self.warnings.called)
        self.assertIsNone(self.dialog._po_clip_path)
        self.assertEqual(self.widget.snapshot(), current)
        self.warnings.reset_mock()
        self.widget.po_miteco_clip_button.click()
        task = self.case.manager.tasks[-1]
        self.assertEqual(task.kind, 'po500')
        self.assertEqual(task.source, self.po500_source)
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertIsNone(self.dialog._po_clip_path)
        self.assertIsNotNone(self.dialog._po500_clip_path)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))

    def control(self, kind, suffix, widget=None):
        prefix = 'po_miteco' if kind == 'po500' else kind
        return getattr(widget or self.widget, prefix + '_' + suffix)

    def verify_fixed_po_cards(self):
        from caumax_consulta.po_style import ramp_labels

        official = self.folder / 'source-500.tif'
        reference = self.folder / 'source-100.tif'
        for path, metres, n, value in ((official, 500, 5, 17), (reference, 100, 21, 42)):
            fixture._write(path, np.full((n, n), value, dtype=np.float32),
                           (self.dialog.query.x - n * metres / 2, metres, 0,
                            self.dialog.query.y + n * metres / 2, 0, -metres),
                           self.case.fixture.reference)
        self.source_overrides.update(adr100=str(reference), miteco500=str(official))
        originals = {path: path.read_bytes() for path in (official, reference)}
        group = self.project.layerTreeRoot().addGroup('CAUMAX_CAPAS')
        official_layer = QgsRasterLayer(str(official), 'P0', 'gdal')
        self.project.addMapLayer(official_layer, False)
        group.addLayer(official_layer)
        query = self.dialog.query
        native_context = deepcopy(query.rational_context)
        state = self.widget.snapshot()
        state.update(p0_result=None, po_miteco_result=None)
        self.widget.set_analysis(self.dialog.analysis, state=state)
        self.dialog._auto_hydrology_timer.stop()
        rainfall = deepcopy(state['rainfall_results'])
        paths, layer_ids = {}, {}
        for kind, source, suffix, value in (('po', reference, '100x100', 42),
                                             ('po500', official, '500x500', 17)):
            with self.subTest(kind=kind):
                # The card chooses its own raster even when the other source
                # is selected as the input for the rational calculation.
                self.widget.set_po_source('miteco500' if kind == 'po' else 'adr100')
                self.dialog._auto_hydrology_timer.stop()
                button = self.control(kind, 'clip_button')
                self.assertTrue(button.isEnabled())
                count = len(self.case.manager.tasks)
                with patch('caumax_consulta.po_crop_source.choose_po_crop_source',
                           side_effect=AssertionError('Fixed cards must not open a chooser')):
                    button.click()
                self.assertEqual(len(self.case.manager.tasks), count + 1)
                task = self.case.manager.tasks[-1]
                self.assertEqual((task.kind, Path(task.source)), (kind, source))
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.assertFalse(self.warnings.called, str(self.warnings.call_args))
                self.assertEqual(self.dialog._crop_record(kind)['mean_mm'], value)
                paths[kind] = getattr(self.dialog, '_' + kind + '_clip_path')
                self.assertTrue(paths[kind].name.endswith('_' + suffix + '.tif'))
                layer_ids[kind] = self.dialog._active_clip_layer(kind).id()
                for action in ('edit_button', 'export_button', 'ramp_button', 'buffer_check'):
                    self.assertTrue(self.control(kind, action).isEnabled())
                with patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')) as chooser:
                    self.control(kind, 'export_button').click()
                self.assertEqual(Path(chooser.call_args.args[2]).name,
                                 'Umbral Escorrentia Po_' + suffix + '.tif')
        self.assertNotEqual(layer_ids['po'], layer_ids['po500'])
        for layer_id in layer_ids.values():
            self.assertIsNotNone(self.project.mapLayer(layer_id))
        first_check, second_check = self.control('po', 'buffer_check'), self.control('po500', 'buffer_check')
        previous_second = second_check.isChecked()
        first_check.click()
        self.assertEqual(second_check.isChecked(), previous_second)
        for kind, key in (('po', 'terrain_warm'), ('po500', 'blue_red')):
            label = dict(ramp_labels(kind))[key]
            next(action for action in self.control(kind, 'ramp_button').menu().actions()
                 if action.text() == label).trigger()
        self.assertEqual(self.dialog._active_clip_layer('po').customProperty('HidroCAUMAX/ramp_key'), 'terrain_warm')
        self.assertEqual(self.dialog._active_clip_layer('po500').customProperty('HidroCAUMAX/ramp_key'), 'blue_red')
        saved = {}
        for kind, other in (('po', 'po500'), ('po500', 'po')):
            other_record = deepcopy(self.dialog._crop_record(other))
            other_layer = self.dialog._active_clip_layer(other).id()
            edited = self.begin_edit(kind)
            self.finish_edit(edited)
            self.assertEqual(self.dialog._crop_record(other), other_record)
            self.assertEqual(self.dialog._active_clip_layer(other).id(), other_layer)
            self.assertIn('edited_clip_path', self.dialog._crop_record(kind))
            self.assert_undo_preserves_saved_crop(kind, edited.path)
            destination = self.folder / ('saved-' + kind + '.tif')
            with patch('caumax_consulta.improved_storage.generated_layers_directory', return_value=self.folder), \
                    patch.object(QFileDialog, 'getSaveFileName', return_value=(str(destination), '')):
                self.control(kind, 'export_button').click()
            self.assertEqual(destination.read_bytes(), edited.path.read_bytes())
            saved[kind] = destination
        after = self.widget.snapshot()
        self.assertEqual(after['rainfall_results'], rainfall)
        self.assertIs(self.dialog.query, query)
        self.assertEqual(query.rational_context, native_context)
        self.assertIs(self.project.mapLayer(official_layer.id()), official_layer)
        self.assertEqual({path: path.read_bytes() for path in originals}, originals)
        path = self.folder / 'consultation-two-po-cards.json'
        save_session(path, self.dialog.analysis, query, self.dialog.get_smoothing_state())
        reopened = self.case.make_dialog(load_session(path), query=query)
        self.assertEqual(reopened.basin_hydrology_widget.snapshot(), after)
        for kind, target in saved.items():
            self.assertEqual(getattr(reopened, '_' + kind + '_clip_path'), target)
            self.assertTrue(self.control(kind, 'edit_button', reopened.basin_hydrology_widget).isEnabled())
            self.assertEqual(reopened._clip_styles[kind], self.dialog._clip_styles[kind])

    def test_rational_recrop_replaces_work_copies_and_preserves_exports(self):
        self.verify_recrop_replaces_work_copies()

    def test_snczi_recrop_replaces_work_copies_and_preserves_exports(self):
        self.open_snczi_clip_dialog()
        self.verify_recrop_replaces_work_copies()

    def verify_recrop_replaces_work_copies(self):
        project = self.project
        root = project.layerTreeRoot()
        for kind in ('po', 'po500', 'pd'):
            with self.subTest(kind=kind):
                period = self.widget.selected_pd_period() if kind == 'pd' else None
                official = self.dialog._crop_record(kind, period)
                original_crop = self.crop(kind)
                dataset = gdal.Open(str(original_crop), gdal.GA_ReadOnly)
                original_pixels = dataset.ReadAsArray()
                dataset = None
                edited = self.begin_edit(kind, value=20000)
                self.finish_edit(edited)
                previous = self.dialog._active_clip_layer(kind)
                old_layer = previous.id()
                old_view = Path(previous.source().split('|', 1)[0])
                edited_bytes = edited.path.read_bytes()
                exported = self.folder / f'permanent-{kind}.tif'
                with patch('caumax_consulta.improved_storage.generated_layers_directory',
                           return_value=self.folder), patch.object(
                               QFileDialog, 'getSaveFileName', return_value=(str(exported), '')):
                    self.control(kind, 'export_button').click()
                self.assertEqual(exported.read_bytes(), edited_bytes)
                before = self.widget.snapshot()
                self.assertNotEqual(self.dialog._crop_record(kind, period)['mean_mm'], official['mean_mm'])

                failed = self.recrop(kind)
                self.assertTrue(failed.run(), failed.error)
                self.assertIsNotNone(project.mapLayer(old_layer))
                self.assertEqual(edited.path.read_bytes(), edited_bytes)
                self.assertTrue(old_view.is_file())
                failed.finished(False)
                self.assertEqual(self.widget.snapshot(), before)
                self.assertEqual(self.dialog._active_clip_layer(kind).id(), old_layer)
                self.assertEqual(edited.path.read_bytes(), edited_bytes)
                self.assertFalse(failed.path.exists())
                self.assertTrue(self.warnings.called)
                self.warnings.reset_mock()

                ready = self.recrop(kind)
                self.assertTrue(ready.run(), ready.error)
                self.assertEqual(self.widget.snapshot(), before)
                ready.finished(True)
                self.assertFalse(self.warnings.called, str(self.warnings.call_args))
                self.assertEqual(self.dialog._crop_record(kind, period), official)
                self.assertEqual(getattr(self.dialog, f'_{kind}_clip_path'), ready.path)
                dataset = gdal.Open(str(ready.path), gdal.GA_ReadOnly)
                np.testing.assert_array_equal(dataset.ReadAsArray(), original_pixels)
                dataset = None
                self.assertFalse(edited.path.exists())
                self.assertFalse(old_view.exists())
                self.assertEqual(exported.read_bytes(), edited_bytes)
                self.assertIsNone(project.mapLayer(old_layer))
                layer = self.dialog._active_clip_layer(kind)
                self.assertIsNotNone(layer)
                self.assertEqual(root.findLayer(layer.id()).parent(), root)
                self.assertEqual([current.id() for current in project.mapLayers().values()
                                  if current.customProperty('HidroCAUMAX/hydrology_clipped') == kind],
                                 [layer.id()])
        self.assert_originals()

    def test_recrop_preserves_edits_referenced_by_a_saved_consultation(self):
        edits = {}
        for kind in ('po', 'pd'):
            self.crop(kind)
            edit = self.begin_edit(kind)
            self.finish_edit(edit)
            edits[kind] = (edit.path, edit.path.read_bytes())
        state = self.dialog.get_smoothing_state()
        consultation = self.folder / 'con-ediciones.caumax.json'
        with patch.object(self.dialog, '_state_for_output', return_value=state):
            self.dialog.save_project(consultation)
        for kind, (path, data) in edits.items():
            with self.subTest(kind=kind):
                previous_layer = self.dialog._active_clip_layer(kind).id()
                recrop = self.recrop(kind)
                self.assertTrue(recrop.run(), recrop.error)
                recrop.finished(True)
                self.assertEqual(path.read_bytes(), data)
                self.assertIsNone(self.project.mapLayer(previous_layer))
        reopened = self.case.make_dialog(load_session(consultation))
        for kind, (path, _) in edits.items():
            self.assertEqual(getattr(reopened, f'_{kind}_clip_path'), path)
            self.assertIsNotNone(reopened._active_clip_layer(kind))
        self.assert_originals()

    def test_recrop_preserves_the_tiff_referenced_by_a_complete_basin_archive(self):
        from zipfile import ZipFile
        from caumax_consulta.basin_archive import save_complete_basin

        self.crop('po')
        edit = self.begin_edit('po')
        self.finish_edit(edit)
        previous = self.dialog._active_clip_layer('po').id()
        payload = edit.path.read_bytes()
        archive = self.folder / 'con-recorte-editado.hidrocuenca'
        with patch('caumax_consulta.improved_storage.export_directory',
                   return_value=self.folder / 'resolucion-mejorada'):
            path, manifest = save_complete_basin(archive, project=self.project, sessions=[self.dialog])
        self.assertEqual(path, archive)
        self.assertEqual(len(manifest['native_sessions']), 1)
        extracted = self.folder / 'consulta-del-archivo.caumax.json'
        with ZipFile(archive) as bundle:
            extracted.write_bytes(bundle.read(manifest['native_sessions'][0]))
        self.assertEqual(Path(load_session(extracted).smoothing_state['hydrology_clips']['po']['path']),
                         edit.path)

        recrop = self.recrop('po')
        self.assertTrue(recrop.run(), recrop.error)
        recrop.finished(True)
        self.assertIsNone(self.project.mapLayer(previous))
        self.assertEqual(edit.path.read_bytes(), payload)

    def test_recrop_preserves_the_tiff_and_view_needed_by_a_saved_qgis_project(self):
        consultation = self.folder / 'consulta-antes-del-recorte.caumax.json'
        save_session(consultation, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        self.dialog = self.case.make_dialog(load_session(consultation))
        self.widget = self.dialog.basin_hydrology_widget
        self.crop('po')
        edit = self.begin_edit('po')
        self.finish_edit(edit)
        previous = self.dialog._active_clip_layer('po')
        previous_layer = previous.id()
        view = Path(previous.source().split('|', 1)[0])
        self.assertTrue(view.is_file())
        native_project = self.folder / 'con-recorte-editado.qgz'
        self.addCleanup(self.project.setFileName, self.project.fileName())
        self.addCleanup(self.project.setDirty, self.project.isDirty())
        self.assertTrue(self.project.write(str(native_project)))
        edit_bytes = edit.path.read_bytes()

        recrop = self.recrop('po')
        self.assertTrue(recrop.run(), recrop.error)
        recrop.finished(True)
        self.assertIsNone(self.project.mapLayer(previous_layer))
        self.assertEqual(edit.path.read_bytes(), edit_bytes)
        self.assertTrue(view.is_file())
        self.assert_originals()

    def test_recrop_preserves_a_tiff_used_by_an_unrelated_vrt_layer(self):
        self.crop('po')
        edit = self.begin_edit('po')
        self.finish_edit(edit)
        preview_id = self.dialog._active_clip_layer('po').id()
        vrt = self.folder / 'capa-independiente.vrt'
        dataset = gdal.BuildVRT(str(vrt), [str(edit.path)])
        self.assertIsNotNone(dataset)
        dataset.FlushCache()
        previous = dataset.ReadAsArray()
        dataset = None
        external = QgsRasterLayer(str(vrt), 'Capa independiente', 'gdal')
        self.assertTrue(external.isValid())
        self.assertFalse(external.customProperty('HidroCAUMAX/hydrology_clipped'))
        self.project.addMapLayer(external)

        recrop = self.recrop('po')
        self.assertTrue(recrop.run(), recrop.error)
        recrop.finished(True)
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        self.assertIsNone(self.project.mapLayer(preview_id))
        self.assertIs(self.project.mapLayer(external.id()), external)
        self.assertTrue(edit.path.is_file())
        dataset = gdal.Open(str(vrt), gdal.GA_ReadOnly)
        np.testing.assert_array_equal(dataset.ReadAsArray(), previous)

    def test_recrop_ignores_empty_vrt_units_and_preserves_units_and_geometry_changes(self):
        from xml.etree import ElementTree as ET
        from caumax_consulta import generated_cleanup

        self.crop('po')
        compare = generated_cleanup._matches_reviewed_file
        for change in ('empty_unit', 'unit', 'geometry'):
            with self.subTest(change=change):
                old_tiff = self.dialog._po_clip_path
                old_layer = self.dialog._active_clip_layer('po')
                old_layer_id = old_layer.id()
                old_view = Path(old_layer.source().split('|', 1)[0])
                self.assertEqual(old_view.suffix, '.vrt')
                rewritten = []

                def check_after_provider_rewrite(path, stamp, identity=None):
                    if path == old_view.resolve() and not rewritten:
                        tree = ET.fromstring(path.read_bytes())
                        band = tree.find('./VRTRasterBand[@band="1"]')
                        unit = band.find('UnitType')
                        if change == 'unit':
                            if unit is None:
                                unit = ET.SubElement(band, 'UnitType')
                            unit.text = 'cm'
                        elif unit is None:
                            band.insert(1, ET.Element('UnitType'))
                        else:
                            self.assertFalse(unit.text)
                            band.remove(unit)
                        if change == 'geometry':
                            source = next(element for element in band
                                          if element.tag in ('SimpleSource', 'ComplexSource'))
                            window = source.find('DstRect')
                            window.set('xOff', str(float(window.get('xOff')) + 1))
                        path.write_bytes(ET.tostring(tree, encoding='utf-8'))
                        rewritten.append(path)
                    return compare(path, stamp, identity)

                with patch.object(generated_cleanup, '_matches_reviewed_file',
                                  side_effect=check_after_provider_rewrite):
                    self.crop('po')
                self.assertEqual(rewritten, [old_view.resolve()])
                self.assertIsNone(self.project.mapLayer(old_layer_id))
                self.assertNotEqual(self.dialog._po_clip_path, old_tiff)
                self.assertEqual(old_view.exists(), change != 'empty_unit')
                self.assertEqual(old_tiff.exists(), change != 'empty_unit')
        self.assert_originals()

    def test_recrop_task_rejection_keeps_the_edited_raster_and_allows_retry(self):
        for kind in ('po', 'pd'):
            with self.subTest(kind=kind):
                self.crop(kind)
                edit = self.begin_edit(kind)
                self.finish_edit(edit)
                previous = self.dialog._active_clip_layer(kind).id()
                before = self.widget.snapshot()
                button = self.control(kind, 'clip_button')
                with patch.object(self.case.manager, 'addTask', return_value=0) as rejected:
                    self.request_fresh_crop(kind)
                rejected.assert_called_once()
                self.assertIsNone(getattr(self.dialog, f'_{kind}_clip_task'))
                self.assertEqual(self.widget.snapshot(), before)
                self.assertTrue(edit.path.is_file())
                self.assertEqual(self.dialog._active_clip_layer(kind).id(), previous)
                self.assertTrue(button.isEnabled())
                self.assertTrue(self.control(kind, 'edit_button').isEnabled())
                self.assertTrue(self.control(kind, 'export_button').isEnabled())
                self.warnings.reset_mock()
                retry = self.recrop(kind)
                self.assertTrue(retry.run(), retry.error)
                retry.finished(True)
                self.assertIsNone(self.project.mapLayer(previous))

    def test_recrop_publication_failure_keeps_previous_edited_layer(self):
        self.crop('po')
        edit = self.begin_edit('po')
        self.finish_edit(edit)
        previous_layer = self.dialog._active_clip_layer('po').id()
        before = self.widget.snapshot()
        recrop = self.recrop('po')
        self.assertTrue(recrop.run(), recrop.error)
        with patch.object(self.dialog, '_apply_clip_style', side_effect=ValueError('fallo simulado')):
            recrop.finished(True)
        self.assertTrue(self.warnings.called)
        self.assertFalse(recrop.path.exists())
        self.assertEqual(self.widget.snapshot(), before)
        self.assertEqual(self.dialog._active_clip_layer('po').id(), previous_layer)
        self.assertTrue(edit.path.is_file())

    def test_missing_edited_period_recovers_official_clip_after_success(self):
        official = self.widget.snapshot()['rainfall_results']['100']
        self.crop('po')
        self.finish_edit(self.begin_edit('po'))
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(25))
        self.crop('pd')
        self.finish_edit(self.begin_edit('pd', value=1200))
        self.widget.pd_period_combo.setCurrentIndex(self.widget.pd_period_combo.findData(100))
        self.crop('pd')
        edited = self.begin_edit('pd')
        self.finish_edit(edited)
        before = self.widget.snapshot()
        self.assertNotEqual(before['rainfall_results']['100']['mean_mm'], official['mean_mm'])
        self.project.removeMapLayer(self.dialog._active_clip_layer('pd').id())
        edited.path.unlink()

        failed = self.recrop('pd')
        self.assertTrue(failed.run(), failed.error)
        failed.finished(False)
        self.assertEqual(self.widget.snapshot(), before)
        self.assertFalse(failed.path.exists())

        recovery = self.recrop('pd')
        self.assertIsNot(recovery, failed)
        self.assertTrue(recovery.run(), recovery.error)
        self.assertEqual(self.widget.snapshot(), before)
        recovery.finished(True)
        expected = deepcopy(before)
        expected['rainfall_results']['100'] = official
        self.assertEqual(self.widget.snapshot(), expected)
        self.assertTrue(self.dialog._pd_clip_path.is_file())
        self.assertNotEqual(self.dialog._pd_clip_path, edited.path)
        layer = self.dialog._active_clip_layer('pd')
        tree = self.project.layerTreeRoot()
        self.assertEqual(tree.findLayer(layer.id()).parent(), tree)
        self.assert_originals()

    def test_unchanged_surface_preserves_edits_but_other_geometry_does_not(self):
        self.crop('po')
        self.finish_edit(self.begin_edit('po'))
        before = self.widget.snapshot()['p0_result']
        self.dialog._queue_smoothing()
        self.dialog._smoothing_timer.stop()
        self.dialog._update_smoothing()
        surface = next(task for task in reversed(self.case.manager.tasks)
                       if not isinstance(task, CropEditTask))
        self.case.publish(surface)
        self.assertEqual(self.widget.snapshot()['p0_result'], before)
        self.dialog.smooth_check.setChecked(True)
        self.dialog.smoothing_degree.setValue(21)
        self.dialog._smoothing_timer.stop()
        self.dialog._update_smoothing()
        surface = next(task for task in reversed(self.case.manager.tasks)
                       if task is not surface and not isinstance(task, CropEditTask))
        self.case.publish(surface)
        self.assertNotIn('edited_clip_path', self.widget.snapshot()['p0_result'])

    def test_close_cancels_edit_and_preserves_existing_crop(self):
        path = self.crop('po')
        task = self.begin_edit('po')
        self.assertTrue(task.run(), task.error)
        self.dialog.dispose()
        task.finished(True)
        self.assertFalse(task.path.exists())
        self.assertTrue(path.is_file())
        self.assert_originals()

    def test_clean_layers_unloads_edited_crop_and_keeps_both_raster_files(self):
        original_crop = self.crop('po')
        task = self.begin_edit('po')
        self.finish_edit(task)
        from caumax_consulta.generated_cleanup import clear_loaded_layers

        layer_id = self.dialog._active_clip_layer('po').id()
        previous = {path: path.read_bytes() for path in (original_crop, task.path)}
        with patch('caumax_consulta.generated_cleanup._cancel_plugin_tasks'):
            self.assertGreaterEqual(clear_loaded_layers(self.project), 1)
        self.assertIsNone(self.project.mapLayer(layer_id))
        self.assertEqual({path: path.read_bytes() for path in previous}, previous)
        self.assert_originals()

    def test_clean_layers_keeps_user_export_after_loading_it_on_the_map(self):
        self.crop('po')
        edited = self.begin_edit('po')
        self.finish_edit(edited)
        permanent = self.folder / 'user-preserved-po.tif'
        edited_bytes = edited.path.read_bytes()
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(permanent), '')):
            self.dialog._export_po_clip()
        self.assertFalse(self.warnings.called, str(self.warnings.call_args))
        self.assertEqual(permanent.read_bytes(), edited_bytes)
        path = self.folder / 'consulta-exportada.json'
        save_session(path, self.dialog.analysis, self.dialog.query, self.dialog.get_smoothing_state())
        reopened = self.case.make_dialog(load_session(path))
        self.assertEqual(reopened._po_visible_path, permanent)
        permanent_layer = reopened._active_clip_layer('po').id()

        from caumax_consulta.generated_cleanup import clear_loaded_layers

        with patch('caumax_consulta.generated_cleanup._cancel_plugin_tasks'):
            self.assertGreaterEqual(clear_loaded_layers(self.project), 1)
        self.assertNotIn(permanent_layer, self.project.mapLayers())
        self.assertEqual(edited.path.read_bytes(), edited_bytes)
        self.assertEqual(permanent.read_bytes(), edited_bytes)
        self.assert_originals()


if __name__ == '__main__':
    unittest.main()
