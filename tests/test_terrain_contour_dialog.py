"""Contour controls and real QGIS layers in the shared basin analysis."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import test_drainage_dialog as drainage_fixture

from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, QRectF, QSize, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import (QgsExpression, QgsExpressionContext, QgsGeometry, QgsMapRendererSequentialJob,
                       QgsMapSettings, QgsRasterLayer, QgsRectangle, QgsVectorLayer, QgsWkbTypes)
from qgis.gui import QgsLayerTreeMapCanvasBridge

from caumax_consulta.hypsometry import HypsometricWidget, curve_chart_rect, curve_plot_point
from caumax_consulta.terrain import analyze_basin


CONTOUR_OWNER = 'HidroCAUMAX/hypsometry_contours_owner'
HYPSOMETRY_GROUP = 'HidroCAUMAX · Hipsometría'


class TerrainContourDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        drainage_fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        # QGIS on Windows can cache a GeoPackage handle after layer removal.
        outputs = self.enterContext(TemporaryDirectory(prefix='hidrocaumax_contour_dialog_',
                                                        ignore_cleanup_errors=True))
        self.enterContext(patch('caumax_consulta.storage_layout.results_root', return_value=Path(outputs)))
        self.fixture = drainage_fixture.DrainageDialogTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.project = self.fixture.project
        self.dialogs = {'caumax_raster': self.fixture.dialog}
        self.fixture.dialog.analysis_tabs.setCurrentIndex(0)
        self.fixture.query = replace(self.fixture.query, source_kind='rational')
        self.dialogs['rational'] = self.fixture.make_dialog()
        self.dialogs['rational'].analysis_tabs.setCurrentIndex(0)

    def owned_layers(self):
        return [layer for layer in self.project.mapLayers().values()
                if str(layer.customProperty(CONTOUR_OWNER, '')).lower() == 'true']

    def wait_for(self, condition, message):
        deadline = monotonic() + 8
        while monotonic() < deadline:
            value = condition()
            if value:
                return value
            QTest.qWait(20)
        self.fail(message)

    def test_free_basin_compacts_interval_and_enables_labels_when_contours_are_checked(self):
        panel = HypsometricWidget(free_basin=True)
        self.assertEqual(panel.curve_title.alignment() & Qt.AlignHorizontal_Mask, Qt.AlignLeft)
        self.addCleanup(panel.close)
        self.addCleanup(panel.dispose)
        dialog = self.fixture.dialog
        panel.set_analysis(dialog.analysis)
        panel.bind_qgis_map(dialog.iface, self.fixture.dem)
        panel.show()
        for width in (680, 420, 322, 680):
            panel.resize(width, 420)
            panel.fit_width(width)
            QTest.qWait(20)
            spin = panel.contour_interval
            self.assertEqual(spin.height(), round(.9 * spin.sizeHint().height()))
            self.assertEqual(spin.value(), .5)
            self.assertEqual(spin.text(), '0,5 m')
            controls = (panel.contours_check, panel.interval_label, spin, panel.contour_labels_check,
                        panel.opacity_slider, panel.dimensionless_check)
            rectangles = [control.rect().translated(control.mapTo(panel.canvas, QPoint()))
                          for control in controls]
            centers = [rect.center().y() for rect in rectangles]
            self.assertLessEqual(max(centers) - min(centers), 1)
            self.assertTrue(all(left.right() < right.left()
                                for left, right in zip(rectangles, rectangles[1:])))
            self.assertTrue(all(panel.canvas.rect().contains(rect) for rect in rectangles))
            button = panel.view_3d_button
            self.assertEqual(button.text(), 'Visor 3D')
            self.assertIs(button.parentWidget(), panel.canvas)
            chart = curve_chart_rect(panel.canvas.plot_bounds(), compact=panel.canvas.compact,
                                     data=panel.plot_data(), font_family=panel.canvas.font().family())
            self.assertTrue(chart.contains(QRectF(button.geometry())))
            self.assertLessEqual(chart.right() - button.geometry().right(), 5)
            self.assertLessEqual(button.geometry().top() - chart.top(), 4)

        self.assertFalse(panel.contour_labels_check.isChecked())
        panel.contours_check.click()
        self.assertTrue(panel.contour_labels_check.isChecked())
        layer = self.wait_for(lambda: self.project.mapLayer(panel._contour_layer_id or ''),
                              'QGIS no cargó las curvas de nivel')
        self.assertTrue(layer.labelsEnabled())
        panel.contour_labels_check.click()
        self.assertFalse(layer.labelsEnabled())
        panel.contours_check.click()
        panel.contours_check.click()
        self.assertTrue(panel.contour_labels_check.isChecked())

    def test_controls_start_off_and_fit_on_the_left_of_transparency(self):
        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                panel = dialog.hypsometry_widget
                self.assertFalse(panel.contours_check.isChecked())
                self.assertTrue(panel.contours_check.isEnabled())
                self.assertEqual(panel.contour_interval.value(), 10)
                self.assertFalse(panel.contour_labels_check.isChecked())
                self.assertTrue(panel.contour_labels_check.isEnabled())
                self.assertEqual(self.owned_layers(), [])
                dialog.show()
                for width in (680, 420):
                    with self.subTest(width=width):
                        # The outer dialog may enforce its own minimum width.
                        panel.setFixedWidth(width)
                        spin = panel.contour_interval
                        spin.setValue(10)
                        dialog.resize(width, 900)
                        QTest.qWait(100)
                        dialog._fit_rows()
                        panel.fit_width(width)
                        QTest.qWait(150)
                        check = panel.contours_check
                        slider = panel.opacity_slider
                        left = check.mapTo(panel.canvas, QPoint())
                        right = slider.mapTo(panel.canvas, QPoint())
                        self.assertEqual(panel.canvas.width(), width)
                        self.assertEqual(spin.text(), '10 m')
                        metrics = spin.fontMetrics()
                        available = spin.lineEdit().width()
                        needed = metrics.horizontalAdvance(spin.text())
                        self.assertLessEqual(needed, available)
                        self.assertLessEqual(available - needed, metrics.horizontalAdvance('00 '))
                        expected_slider = 56 if width == 420 and panel.canvas.compact else 75
                        self.assertEqual(slider.width(), expected_slider)
                        for control in (check, panel.contour_labels_check, spin, slider,
                                        panel.dimensionless_check, panel.export.button):
                            position = control.mapTo(panel.canvas, QPoint())
                            self.assertTrue(control.isVisible())
                            self.assertGreaterEqual(position.x(), 0)
                            self.assertLessEqual(position.x() + control.width(), panel.canvas.width())
                        if panel.controls_wrapped:
                            self.assertLessEqual(left.x(), right.x())
                            self.assertLess(left.y() + check.height(), right.y())
                        else:
                            self.assertLessEqual(left.x() + check.width(), right.x())
                            self.assertLessEqual(abs(left.y() + check.height() / 2
                                                     - right.y() - slider.height() / 2), 3)
                        spin.setValue(1999.9 if width == 680 else .1)
                        QTest.qWait(150)
                        self.assertEqual(spin.text(), '1999,9 m' if width == 680 else '0,1 m')
                        self.assertLessEqual(spin.fontMetrics().horizontalAdvance(spin.text()),
                                             spin.lineEdit().width())

    def test_labels_only_follow_main_contours_without_rebuilding_on_toggle(self):
        dem = self.fixture.folder / 'dem_desplazado.tif'
        dataset = gdal.Translate(str(dem), str(self.fixture.dem))
        self.assertIsNotNone(dataset)
        band = dataset.GetRasterBand(1)
        band.WriteArray(band.ReadAsArray() + 100)
        band = dataset = None

        def find_contours(panel):
            return self.wait_for(lambda: self.project.mapLayer(panel._contour_layer_id or ''),
                                 'QGIS no cargó las curvas de nivel para etiquetar')

        def altitude_labels(layer):
            settings = layer.labeling().settings()
            self.assertTrue(settings.isExpression)
            expression = QgsExpression(settings.fieldName)
            self.assertFalse(expression.hasParserError(), expression.parserErrorString())
            context = QgsExpressionContext()
            context.setFields(layer.fields())
            labels = set()
            for feature in layer.getFeatures():
                context.setFeature(feature)
                value = expression.evaluate(context)
                self.assertFalse(expression.hasEvalError(), expression.evalErrorString())
                if isinstance(value, str) and value:
                    labels.add(value)
            return labels

        for kind, dialog in self.dialogs.items():
            panel = dialog.hypsometry_widget
            with self.subTest(kind=kind):
                labels = panel.contour_labels_check
                try:
                    labels.click()
                    self.assertTrue(labels.isChecked())
                    self.assertEqual(self.owned_layers(), [])
                    panel.contours_check.click()
                    fallback = find_contours(panel)
                    self.assertTrue(fallback.labelsEnabled())
                    self.assertEqual(altitude_labels(fallback), {'110 m'})

                    panel.contour_interval.setValue(1)
                    layer = find_contours(panel)
                    layer_id = layer.id()
                    self.assertTrue(layer.labelsEnabled())
                    self.assertGreater(layer.featureCount(), 2)
                    self.assertEqual(altitude_labels(layer), {'110 m', '115 m'})

                    labels.click()
                    self.assertFalse(layer.labelsEnabled())
                    self.assertIs(self.project.mapLayer(layer_id), layer)
                    labels.click()
                    self.assertTrue(layer.labelsEnabled())
                    QTest.qWait(panel._contour_timer.interval() + 20)
                    self.assertIs(self.project.mapLayer(layer_id), layer)
                    self.assertEqual([item.id() for item in self.owned_layers()], [layer_id])

                    panel.contour_interval.setValue(.9)
                    self.assertEqual(panel.contour_interval.text(), '0,9 m')
                    regenerated = find_contours(panel)
                    self.assertIsNone(self.project.mapLayer(layer_id))
                    self.assertTrue(regenerated.labelsEnabled())
                    self.assertEqual(altitude_labels(regenerated), {'108 m', '112,5 m', '117 m'})

                    newer = analyze_basin(self.fixture.directions, dem, dialog.query.x, dialog.query.y)
                    panel.set_analysis(newer)
                    panel.bind_qgis_map(dialog.iface, dem)
                    refreshed = find_contours(panel)
                    self.assertTrue(refreshed.labelsEnabled())
                    self.assertEqual(altitude_labels(refreshed), {'207 m', '211,5 m', '216 m'})
                    panel.contours_check.click()
                    self.assertEqual(self.owned_layers(), [])
                finally:
                    panel.clear_contours()

    def test_real_contours_interval_changes_and_cleanup_for_each_entry(self):
        reference = QgsVectorLayer('LineString?crs=EPSG:25830', 'Curvas de otro origen', 'memory')
        self.assertTrue(reference.isValid())
        self.project.addMapLayer(reference)
        reference_id = reference.id()
        mdt_before = self.fixture.dem.read_bytes()
        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                panel = dialog.hypsometry_widget
                dialog.show()
                self.fixture.app.processEvents()
                self.assertEqual(self.owned_layers(), [])
                panel.contours_check.click()
                layer = self.wait_for(lambda: next(iter(self.owned_layers()), None),
                                      'QGIS no cargó las curvas de nivel iniciales de 10 m')
                self.assertEqual(len(self.owned_layers()), 1)
                self.assertIsInstance(layer, QgsVectorLayer)
                self.assertEqual(layer.geometryType(), QgsWkbTypes.LineGeometry)
                self.assertEqual(layer.crs(), self.fixture.crs)
                polygon = QgsGeometry()
                polygon.fromWkb(bytes(dialog.analysis.geometry_wkb))
                self.assertFalse(polygon.isEmpty())
                tolerance = polygon.buffer(0.001, 4)
                features = list(layer.getFeatures())
                self.assertTrue(features)
                self.assertTrue(all(tolerance.contains(feature.geometry()) for feature in features))
                self.assertTrue(all(float(feature['cota_m']) % 10 == 0 for feature in features))

                panel.contour_interval.setValue(3)

                def updated_contours():
                    layers = self.owned_layers()
                    if len(layers) == 1:
                        levels = [float(feature['cota_m']) for feature in layers[0].getFeatures()]
                        if levels and all(level % 3 == 0 for level in levels):
                            return levels
                levels = self.wait_for(updated_contours, 'QGIS no actualizó la equidistancia a 3 m')
                self.assertTrue(any(level % 10 != 0 for level in levels))
                self.assertIsNotNone(self.project.mapLayer(reference_id))

                # Resetting a graph selection leaves the independent line overlay in place.
                current_id = self.owned_layers()[0].id()
                for width in (680, 420):
                    with self.subTest(width=width):
                        dialog.resize(width, 900)
                        QTest.qWait(100)
                        dialog._fit_rows()
                        canvas = panel.canvas
                        point = curve_plot_point(panel.plot_data(), canvas.plot_bounds(), 50,
                                                 compact=canvas.compact)
                        pos = QPoint(round(point.x()), round(point.y()))
                        QTest.mouseClick(canvas, Qt.LeftButton, Qt.NoModifier, pos)
                        self.assertIsNotNone(panel.selected_elevation_m())
                        QTest.mouseDClick(canvas, Qt.LeftButton, Qt.NoModifier, pos)
                        self.assertIsNone(panel.selected_elevation_m())
                        self.assertEqual([layer.id() for layer in self.owned_layers()], [current_id])
                        self.assertTrue(panel.contours_check.isChecked())

                panel.contours_check.click()
                self.assertEqual(self.owned_layers(), [])
                self.assertIsNotNone(self.project.mapLayer(reference_id))

                panel.contours_check.click()
                self.assertEqual(panel.contour_interval.value(), 3)
                self.wait_for(updated_contours, 'QGIS no conservó la equidistancia de 3 m')
                dialog.close()
                self.fixture.app.processEvents()
                self.assertEqual(self.owned_layers(), [])
                self.assertIsNotNone(self.project.mapLayer(reference_id))

        self.assertEqual(self.fixture.dem.read_bytes(), mdt_before)

    def test_disabling_one_analysis_preserves_contours_in_the_other(self):
        snzi = self.dialogs['caumax_raster']
        rational = self.dialogs['rational']
        root = self.project.layerTreeRoot()
        snzi.show()
        rational.show()
        self.fixture.app.processEvents()
        snzi.hypsometry_widget.contours_check.click()
        snzi_layer = self.wait_for(lambda: next(iter(self.owned_layers()), None),
                                   'SNZI no cargó las curvas con el intervalo inicial')
        snzi_id = snzi_layer.id()
        group = root.findGroup(HYPSOMETRY_GROUP)
        self.assertIsNotNone(group)
        self.assertFalse(group.isExpanded())
        self.assertEqual([node.layerId() for node in group.findLayers()], [snzi_id])
        group.setExpanded(True)
        rational.hypsometry_widget.contours_check.click()
        self.wait_for(lambda: len(self.owned_layers()) == 2,
                      'IC-5.2 no conservó la capa de curvas de SNZI')
        rational_id, = {layer.id() for layer in self.owned_layers()} - {snzi_id}
        self.assertIs(root.findGroup(HYPSOMETRY_GROUP), group)
        self.assertTrue(group.isExpanded())
        self.assertEqual({node.layerId() for node in group.findLayers()}, {snzi_id, rational_id})

        snzi.hypsometry_widget.contours_check.click()
        self.assertEqual([layer.id() for layer in self.owned_layers()], [rational_id])
        self.assertIs(root.findGroup(HYPSOMETRY_GROUP), group)
        self.assertEqual([node.layerId() for node in group.findLayers()], [rational_id])
        rational.hypsometry_widget.contours_check.click()
        self.assertIsNone(root.findGroup(HYPSOMETRY_GROUP))

    def test_disabling_contours_repaints_cached_canvas_in_both_dialogs(self):
        x, y = 500000., 4700000.
        dem = self.fixture.folder / 'contour_preview_dem5.tif'
        directions = self.fixture.folder / 'contour_preview_d85.tif'
        for source, target in ((self.fixture.dem, dem), (self.fixture.directions, directions)):
            dataset = gdal.Translate(str(target), str(source), outputBounds=(x, y, x + 25, y - 25))
            self.assertIsNotNone(dataset)
            dataset = None

        canvas = self.fixture.canvas
        root = self.project.layerTreeRoot()
        bridge = QgsLayerTreeMapCanvasBridge(root, canvas)
        bridge.setAutoSetupOnFirstLayer(False)
        canvas.setAttribute(Qt.WA_DontShowOnScreen)
        canvas.setCanvasColor(Qt.white)
        canvas.setCachingEnabled(True)
        canvas.resize(400, 400)
        canvas.show()

        def frame():
            QTest.qWait(120)
            canvas.waitWhileRendering()
            QTest.qWait(20)
            return canvas.viewport().grab().toImage()

        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                dialog.query = replace(dialog.query, x=x + 12.5, y=y - 12.5,
                                       dem_path=str(dem), directions_path=str(directions))
                dialog.analysis = analyze_basin(directions, dem, dialog.query.x, dialog.query.y)
                dialog._active_resolution_key = '5'
                dialog._drainage_state = None
                dialog._display_analysis()
                dialog.show()
                panel = dialog.hypsometry_widget
                panel.contour_interval.setValue(1)
                canvas.setExtent(QgsRectangle(x, y - 25, x + 25, y))
                canvas.refresh()
                without_contours = frame()

                panel.contours_check.click()
                layer = self.wait_for(lambda: next(iter(self.owned_layers()), None),
                                      'Las curvas no se crearon tras activar la casilla')
                layer_id = layer.id()
                self.wait_for(lambda: layer_id in {layer.id() for layer in canvas.layers()},
                              'El lienzo no recibió las curvas activadas')
                self.assertNotEqual(frame(), without_contours)

                panel.contours_check.click()
                self.wait_for(lambda: layer_id not in {layer.id() for layer in canvas.layers()},
                              'El lienzo conserva la capa al desactivar la casilla')
                self.assertIsNone(self.project.mapLayer(layer_id))
                self.assertIsNone(root.findGroup(HYPSOMETRY_GROUP))
                self.assertEqual(frame(), without_contours,
                                 'El lienzo conserva los píxeles de las curvas retiradas')

    def test_map_overlays_are_visible_with_a_hidden_insertion_group_and_custom_order(self):
        # Reuse the same D8 codes and elevations on a finer native grid.
        fine = self.dialogs['rational']
        x, y = 500000., 4700000.
        dem = self.fixture.folder / 'dem_mdt2.tif'
        directions = self.fixture.folder / 'd8_mdt2.tif'
        for source, target in ((self.fixture.dem, dem), (self.fixture.directions, directions)):
            dataset = gdal.Translate(str(target), str(source), outputBounds=(x, y, x + 10, y - 10))
            self.assertIsNotNone(dataset)
            dataset = None
        fine.query = replace(fine.query, x=x + 5, y=y - 5, dem_path=str(dem),
                             directions_path=str(directions))
        fine.analysis = analyze_basin(directions, dem, fine.query.x, fine.query.y)
        fine._active_resolution_key = '2'
        fine._drainage_state = None
        fine._display_analysis()
        self.assertEqual((fine.analysis.cell_width, fine.analysis.cell_height), (2., 2.))

        root = self.project.layerTreeRoot()
        background = QgsRasterLayer(str(self.fixture.dem), 'Fondo ajeno y opaco', 'gdal')
        unrelated = QgsVectorLayer('LineString?crs=EPSG:25830', 'Vía ajena', 'memory')
        for layer in (background, unrelated):
            self.assertTrue(layer.isValid())
            self.project.addMapLayer(layer, False)
            root.insertLayer(0, layer)
        original_order = root.customLayerOrder()
        original_custom = root.hasCustomLayerOrder()
        self.addCleanup(root.setHasCustomLayerOrder, original_custom)
        self.addCleanup(root.setCustomLayerOrder, original_order)
        root.setHasCustomLayerOrder(True)
        base_order = [background, unrelated] + [layer for layer in root.layerOrder()
                                                if layer not in (background, unrelated)]
        root.setCustomLayerOrder(base_order)
        base_ids = [layer.id() for layer in base_order]
        hidden = root.addGroup('CAUMAX_CAPAS')
        hidden.setItemVisibilityChecked(False)
        bridge = self.project.layerTreeRegistryBridge()
        self.addCleanup(bridge.setLayerInsertionPoint, root, 0)
        bridge.setLayerInsertionPoint(hidden, 0)

        def render(analysis, included):
            geometry = QgsGeometry()
            geometry.fromWkb(bytes(analysis.geometry_wkb))
            settings = QgsMapSettings()
            settings.setDestinationCrs(self.fixture.crs)
            settings.setOutputSize(QSize(150, 150))
            settings.setExtent(geometry.boundingBox())
            settings.setLayers([layer for layer in root.layerOrder()
                                if layer.id() in included and root.findLayer(layer.id()).isVisible()])
            job = QgsMapRendererSequentialJob(settings)
            job.start()
            job.waitForFinished()
            return job.renderedImage()

        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind, resolution=dialog.analysis.cell_width):
                panel = dialog.hypsometry_widget
                dialog.show()
                self.fixture.app.processEvents()
                panel.contour_interval.setValue(1)
                panel.contours_check.click()
                curves = self.wait_for(lambda: self.project.mapLayer(panel._contour_layer_id or ''),
                                       'QGIS no generó las curvas de nivel de 1 m')
                group = root.findGroup(HYPSOMETRY_GROUP)
                self.assertIsNotNone(group)
                self.assertIs(root.children()[0], group)
                self.assertTrue(group.itemVisibilityChecked())
                curves_id = curves.id()
                displaced_by = root.insertGroup(0, 'Grupo ajeno colocado arriba')
                self.assertIs(root.children()[1], group)
                data = panel.plot_data()
                index = len(data['x']) // 2
                if kind == 'free_basin':
                    plot = panel.canvas
                    point = curve_plot_point(data, plot.plot_bounds(), index, compact=plot.compact,
                                             font_family=plot.font().family())
                    QTest.mouseClick(plot, Qt.LeftButton, pos=point.toPoint())
                else:
                    panel.select_quantile(index)
                shade = self.wait_for(lambda: panel._selection_layer,
                                      'QGIS no generó el sombreado hipsométrico')
                self.assertEqual(shade.rasterUnitsPerPixelX(), dialog.analysis.cell_width)
                self.assertEqual(shade.renderer().classes()[0].color.name(), '#fafe02')
                group = root.findGroup(HYPSOMETRY_GROUP)
                self.assertIs(root.children()[0], group)
                self.assertIs(root.children()[1], displaced_by)
                self.assertIs(self.project.mapLayer(curves_id), curves)
                nodes = [root.findLayer(layer.id()) for layer in (curves, shade)]
                self.assertEqual([node.parent() for node in nodes], [group, group])
                self.assertEqual(group.children(), nodes)
                self.assertTrue(all(node.isVisible() for node in nodes))
                order = [layer.id() for layer in root.layerOrder()]
                own_ids = [curves.id(), shade.id()]
                self.assertLess(order.index(curves.id()), order.index(shade.id()))
                self.assertLess(order.index(shade.id()), order.index(background.id()))
                foreign_ids = [layer_id for layer_id in order if layer_id not in own_ids]
                self.assertEqual(foreign_ids, base_ids)
                self.assertFalse(hidden.isVisible())

                only_background = {background.id()}
                shaded = only_background | {shade.id()}
                self.assertNotEqual(render(dialog.analysis, shaded),
                                    render(dialog.analysis, only_background))
                self.assertNotEqual(render(dialog.analysis, shaded | {curves.id()}),
                                    render(dialog.analysis, shaded))

                panel.clear_selection()
                self.assertIs(root.findGroup(HYPSOMETRY_GROUP), group)
                self.assertEqual([node.layerId() for node in group.findLayers()], [own_ids[0]])
                panel.contours_check.click()
                self.assertEqual(self.owned_layers(), [])
                self.assertIsNone(self.project.mapLayer(own_ids[1]))
                self.assertIsNone(root.findGroup(HYPSOMETRY_GROUP))
                self.assertEqual([layer.id() for layer in root.layerOrder()], base_ids)


if __name__ == '__main__':
    unittest.main()
