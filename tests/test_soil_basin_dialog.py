"""Verify the soil controls in both real QGIS basin dialogues."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsGeometry, QgsPointXY, QgsRasterLayer, QgsRectangle
from qgis.gui import QgsMapToolPan, QgsMapToolZoom

import test_rational_basin_dialog as fixture
from caumax_consulta import map_services, storage_layout
from caumax_consulta.soil_basin_controller import SOIL_CROP_PROPERTY
from caumax_consulta.delineation_cleanup import clear_delineation_layers


class SoilBasinDialogTests(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RationalBasinDialogTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.addCleanup(self.case.tearDown)
        self.case.iface.messageBar = lambda: self.bar
        self.bar = Mock()
        self.project = self.case.project
        self.folder = self.case.fixture.folder
        output = patch('caumax_consulta.soil_basin_controller.results_directory', return_value=self.folder)
        output.start()
        self.addCleanup(output.stop)
        self.source = self.folder / 'hysogs-test.tif'
        values = np.full((9, 9), 3, np.uint8)
        values[:, 5:] = 12
        source = gdal.GetDriverByName('GTiff').Create(str(self.source), 9, 9, 1, gdal.GDT_Byte)
        source.SetGeoTransform(self.case.fixture.transform)
        source.SetProjection(self.case.fixture.reference.ExportToWkt())
        band = source.GetRasterBand(1)
        colors = gdal.ColorTable()
        colors.SetColorEntry(3, (49, 74, 160, 255))
        colors.SetColorEntry(12, (118, 212, 81, 255))
        band.SetRasterColorTable(colors)
        band.SetNoDataValue(255)
        band.WriteArray(values)
        band = source = None

    def complete(self, button):
        button.click()
        task = self.case.manager.tasks[-1]
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        return task

    def test_group_cut_and_summary_are_available_in_ic52_and_snzi(self):
        from test_rational_basin_dialog import raster_snapshot

        query = self.case.fixture.query
        snzi = replace(query, source_kind='caumax_raster', rational_context=None, flow=40., period=100)
        snapshot = raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            snzi_dialog = self.case.make_dialog(query=snzi)
        official = self.project.layerTreeRoot().addGroup('CAUMAX_CAPAS')
        original = self.source.read_bytes()
        with patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=self.source):
            for dialog in (self.case.dialog, snzi_dialog):
                with self.subTest(origin=dialog.query.source_kind):
                    if dialog is snzi_dialog:
                        self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX · SNCZI-Análisis Cuenca')
                    else:
                        self.assertEqual(dialog.windowTitle(), 'HidroCAUMAX · IC-5.2-Análisis Cuenca')
                    dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(3))
                    widget = dialog.basin_hydrology_widget
                    layers_before = set(self.project.mapLayers())
                    dialog._soil_basin_controller._start_summary()
                    summary = self.case.manager.tasks[-1]
                    self.assertIsNone(summary.destination)
                    self.assertTrue(summary.run(), summary.error)
                    summary.finished(True)
                    table = widget.soil_groups_table
                    self.assertEqual([table.item(row, 0).text() for row in range(table.rowCount())], list('ABCD'))
                    for row in range(table.rowCount()):
                        for column in (1, 2):
                            self.assertEqual(table.item(row, column).textAlignment(), Qt.AlignCenter)
                    self.assertEqual(set(self.project.mapLayers()), layers_before)
                    self.assertFalse(widget.soil_groups_export_button.isEnabled())
                    task = self.complete(widget.soil_groups_clip_button)
                    groups = [layer for layer in self.project.mapLayers().values()
                              if layer.customProperty(SOIL_CROP_PROPERTY) == 'groups']
                    self.assertEqual(len(groups), 1)
                    layer = groups[0]
                    self.assertEqual(Path(layer.source()), task.destination)
                    self.assertFalse(official.findLayer(layer.id()))
                    node = self.project.layerTreeRoot().findLayer(layer.id())
                    self.assertTrue(node.isVisible())
                    self.assertFalse(node.isExpanded())
                    self.assertEqual(layer.renderer().type(), 'paletted')
                    self.assertLess(layer.renderer().opacity(), 1.)
                    classes = {int(item.value): item.color.getRgb() for item in layer.renderer().classes()}
                    self.assertEqual(set(classes), {1, 2, 3, 4})
                    self.assertEqual([item.label for item in layer.renderer().classes()], list('ABCD'))
                    self.assertEqual(len(set(classes.values())), 4)
                    clip = gdal.Open(str(task.destination))
                    self.assertEqual(set(np.unique(clip.ReadAsArray())) - {0}, {3, 4})
                    clip = None
                    self.assertTrue(widget.soil_groups_export_button.isEnabled())
                    node.setExpanded(True)
                    layers_after_clip = set(self.project.mapLayers())
                    output = self.folder / f'HYSOGs_{dialog.query.source_kind}'
                    with (
                        patch.object(storage_layout, 'results_root', return_value=self.folder),
                        patch('caumax_consulta.soil_basin_controller.results_directory',
                              wraps=storage_layout.results_directory),
                        patch('caumax_consulta.soil_basin_controller.QFileDialog.getSaveFileName',
                              return_value=(str(output), '')) as chooser,
                    ):
                        widget.soil_groups_export_button.click()
                    chooser.assert_called_once()
                    self.assertEqual(Path(chooser.call_args.args[2]),
                                     self.folder / 'ExportacionesSuelos' /
                                     'Grupos Hidrológicos HYSOGs.tif')
                    self.assertEqual(chooser.call_args.args[3], 'GeoTIFF (*.tif *.tiff)')
                    self.assertEqual(output.with_suffix('.tif').read_bytes(), task.destination.read_bytes())
                    self.assertEqual(set(self.project.mapLayers()), layers_after_clip)
                    self.assertTrue(node.isExpanded())
                    self.assertAlmostEqual(task.summary.coverage_percent, 100.)
                    self.assertAlmostEqual(sum(record.percent for record in task.summary.classes), 100.)
                    rows = table.rowCount()
                    clip_id = layer.id()
                    widget.soil_groups_clip_button.click()
                    self.assertIsNone(self.project.mapLayer(clip_id))
                    self.assertFalse(task.destination.exists())
                    self.assertTrue(output.with_suffix('.tif').exists())
                    self.assertEqual(table.rowCount(), rows)
                    self.assertFalse(widget.soil_groups_export_button.isEnabled())
                    new_task = self.complete(widget.soil_groups_clip_button)
                    self.assertNotEqual(new_task.destination, task.destination)
                    self.assertTrue(new_task.destination.exists())
            self.assertEqual(self.source.read_bytes(), original)
            self.assertGreaterEqual(clear_delineation_layers(self.project), 1)
            self.assertFalse(any(layer.customProperty(SOIL_CROP_PROPERTY)
                                 for layer in self.project.mapLayers().values()))

    def test_rows_and_pan_clicks_link_to_a_temporary_in_basin_highlight_in_both_dialogues(self):
        from test_rational_basin_dialog import raster_snapshot

        query = self.case.fixture.query
        snzi = replace(query, source_kind='caumax_raster', rational_context=None, flow=40., period=100)
        snapshot = raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            snzi_dialog = self.case.make_dialog(query=snzi)
        canvas = self.case.canvas
        canvas.resize(360, 360)
        canvas.setExtent(QgsRectangle(0, 0, 225, 225))
        canvas.show()
        pan = QgsMapToolPan(canvas)
        zoom = QgsMapToolZoom(canvas, False)
        canvas.setMapTool(pan)
        initial_layers = set(self.project.mapLayers())
        original = self.source.read_bytes()

        def run(task):
            self.assertIsNotNone(task)
            self.assertTrue(task.run(), task.error)
            task.finished(True)

        with patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=self.source):
            for dialog in (self.case.dialog, snzi_dialog):
                with self.subTest(origin=dialog.query.source_kind):
                    dialog.show()
                    self.case.fixture.app.processEvents()
                    controller = dialog._soil_basin_controller
                    controller._start_summary()
                    run(controller._summary_task)
                    widget = dialog.basin_hydrology_widget
                    table = widget.soil_groups_table
                    self.assertTrue(widget.select_soil_group('C'))
                    run(controller._selection_task)
                    c_area = controller._highlight.asGeometry().area()
                    self.assertGreater(c_area, 0)
                    self.assertLess(c_area, dialog.analysis.area_m2)
                    points = (QgsPointXY(*gdal.ApplyGeoTransform(self.case.fixture.transform, col + .5, row + .5))
                              for row in range(9) for col in range(5, 9))
                    point = next(point for point in points
                                 if controller._map_basin.contains(QgsGeometry.fromPointXY(point)))
                    pixel = canvas.getCoordinateTransform().transform(point)
                    pos = QPoint(round(pixel.x()), round(pixel.y()))

                    canvas.setMapTool(zoom)
                    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                    self.assertIsNone(controller._selection_task)
                    self.assertIs(canvas.mapTool(), zoom)
                    canvas.setExtent(QgsRectangle(0, 0, 225, 225))
                    canvas.setMapTool(pan)
                    pixel = canvas.getCoordinateTransform().transform(point)
                    pos = QPoint(round(pixel.x()), round(pixel.y()))
                    QTest.mousePress(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
                    QTest.mouseMove(canvas.viewport(), pos + QPoint(15, 0))
                    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, pos + QPoint(15, 0))
                    self.assertIsNone(controller._selection_task)
                    canvas.setExtent(QgsRectangle(0, 0, 225, 225))
                    pixel = canvas.getCoordinateTransform().transform(point)
                    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier,
                                     QPoint(round(pixel.x()), round(pixel.y())))
                    run(controller._selection_task)
                    self.assertEqual(table.item(table.selectionModel().selectedRows()[0].row(), 0).text(), 'D')
                    self.assertTrue(controller._highlight.asGeometry().contains(QgsGeometry.fromPointXY(point)))
                    self.assertAlmostEqual(controller._highlight.asGeometry().area() + c_area,
                                           dialog.analysis.area_m2)
                    self.assertIs(canvas.mapTool(), pan)
                    self.assertEqual(set(self.project.mapLayers()), initial_layers)

                    self.assertTrue(widget.select_soil_group('C'))
                    pending = controller._selection_task
                    dialog.hide()
                    pending.finished(True)
                    self.assertIsNone(controller._highlight)
                    self.assertFalse(table.selectionModel().selectedRows())
        self.assertEqual(self.source.read_bytes(), original)

    def test_rejected_crop_destination_is_never_discarded(self):
        from caumax_consulta.soil_basin_controller import SoilClipTask

        original = self.source.read_bytes()
        task = SoilClipTask(self.case.dialog.analysis, self.source, None, destination=self.source)
        self.assertFalse(task.run())
        task.discard()
        self.assertEqual(self.source.read_bytes(), original)

    def test_free_basin_hysogs_highlight_is_limited_to_its_visible_table(self):
        dialog = self.case.make_dialog(query=replace(
            self.case.fixture.query, source_kind='free_basin', rational_context=None))
        self.case.iface.activeLayer = lambda: None
        data = gdal.Open(str(self.source), gdal.GA_Update)
        data.GetRasterBand(1).Fill(3)
        data = None
        controller = dialog._soil_basin_controller
        comparison = dialog.basin_hydrology_widget.group_comparison
        canvas = self.case.canvas
        canvas.resize(360, 360)
        canvas.setExtent(QgsRectangle(0, 0, 225, 225))
        canvas.show()
        pan = QgsMapToolPan(canvas)
        canvas.setMapTool(pan)
        dialog.show()
        self.case.fixture.app.processEvents()
        initial_layers = set(self.project.mapLayers())
        pixel = canvas.getCoordinateTransform().transform(dialog.query.x, dialog.query.y)
        click = QPoint(round(pixel.x()), round(pixel.y()))

        def map_click():
            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, Qt.NoModifier, click)
            return controller._selection_task

        with (patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=self.source),
              patch.object(dialog._po_auto_preview, 'enter')):
            controller._start_summary()
            summary = controller._summary_task
            self.assertTrue(summary.run(), summary.error)
            summary.finished(True)
            self.assertIsNone(map_click())
            self.assertIsNone(controller._highlight)

            dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(3))
            comparison.checks['igme'].setChecked(True)
            self.assertIsNone(map_click())
            comparison.checks['hysogs'].setChecked(True)
            self.assertTrue(comparison.table.isVisible())
            task = map_click()
            self.assertIsNotNone(task)
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            self.assertAlmostEqual(controller._highlight.asGeometry().area(), dialog.analysis.area_m2)
            self.assertEqual(controller._highlight.strokeColor().name(), '#007c80')
            self.assertEqual(controller._highlight.fillColor().alpha(), 0)
            self.assertEqual(set(self.project.mapLayers()), initial_layers)

            pending = map_click()
            self.assertTrue(pending.run(), pending.error)
            dialog.analysis_tabs.setCurrentIndex(0)
            self.assertTrue(pending.isCanceled())
            pending.finished(True)
            self.assertIsNone(controller._highlight)
            self.assertIsNone(map_click())

            dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(3))
            pending = map_click()
            self.assertIsNotNone(pending)
            comparison.checks['igme'].setChecked(True)
            self.assertTrue(pending.isCanceled())
            self.assertIsNone(map_click())

    def test_outdated_group_tasks_do_not_publish(self):
        dialog = self.case.dialog
        widget = dialog.basin_hydrology_widget
        with patch('caumax_consulta.soil_basin_controller.soil_reference_path', return_value=self.source):
            self.assertFalse(hasattr(widget, 'soil_group'))
            widget.soil_groups_clip_button.click()
            pending = self.case.manager.tasks[-1]
            self.assertTrue(pending.run(), pending.error)
            widget.set_analysis(None)
            pending.finished(True)
            self.assertFalse(pending.destination.exists())
            self.assertEqual(widget.soil_groups_table.rowCount(), 0)
            self.assertFalse(widget.soil_groups_export_button.isEnabled())
            self.assertFalse(any(layer.customProperty(SOIL_CROP_PROPERTY)
                                 for layer in self.project.mapLayers().values()))

    def test_bundled_hysogs_reference_precedes_corine_and_keeps_dual_codes(self):
        layer = QgsRasterLayer(str(map_services.HYSOGS_SERVICE.path), 'HYSOGs250m', 'gdal')
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.crs().authid(), 'EPSG:4326')
        self.assertTrue(layer.extent().xMinimum() < -18.1 and layer.extent().yMinimum() < 28.)
        self.assertTrue(layer.extent().xMaximum() > 4.3 and layer.extent().yMaximum() > 43.8)
        map_services.style_hysogs(layer)
        self.assertEqual([item.value for item in layer.renderer().classes()], [1, 2, 3, 4, 11, 12, 13, 14])
        catalog = [service.service_id for service in map_services.REFERENCE_SERVICES]
        self.assertLess(catalog.index('hysogs250m'), catalog.index('corine'))


class SoilsProfileTests(unittest.TestCase):
    def test_results_and_caches_are_separate_from_default_profile(self):
        folder = Path('profiles') / storage_layout.SOILS_PREVIEW_PROFILE
        with patch.object(storage_layout, 'os', SimpleNamespace(name='nt')):
            self.assertEqual(storage_layout.results_root(folder), folder / 'HidroCAUMAX')
            self.assertEqual(storage_layout.results_root(Path('profiles/default')),
                             Path(storage_layout.WINDOWS_RESULTS_ROOT))
        with patch.object(storage_layout, 'is_soils_preview_profile', return_value=True):
            self.assertEqual(storage_layout.temporary_namespace('hc_gis'), 'hc_gis_suelos')
