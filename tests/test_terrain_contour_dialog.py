"""Contour controls and real QGIS layers in the shared basin analysis."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import unittest
from unittest.mock import patch

import test_drainage_dialog as drainage_fixture

from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, QSize, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import (QgsGeometry, QgsMapRendererSequentialJob, QgsMapSettings,
                       QgsRasterLayer, QgsVectorLayer, QgsWkbTypes)

from caumax_consulta.hypsometry import curve_plot_point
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
        self.fixture.query = replace(self.fixture.query, source_kind='rational')
        self.dialogs['rational'] = self.fixture.make_dialog()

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

    def test_controls_start_off_and_fit_on_the_left_of_transparency(self):
        for kind, dialog in self.dialogs.items():
            with self.subTest(kind=kind):
                panel = dialog.hypsometry_widget
                self.assertFalse(panel.contours_check.isChecked())
                self.assertTrue(panel.contours_check.isEnabled())
                self.assertEqual(panel.contour_interval.value(), 10)
                self.assertEqual(self.owned_layers(), [])
                dialog.show()
                for width in (680, 420):
                    with self.subTest(width=width):
                        dialog.resize(width, 900)
                        QTest.qWait(100)
                        dialog._fit_rows()
                        QTest.qWait(150)
                        check = panel.contours_check
                        slider = panel.opacity_slider
                        left = check.mapTo(panel.canvas, QPoint())
                        right = slider.mapTo(panel.canvas, QPoint())
                        self.assertTrue(check.isVisible())
                        self.assertLessEqual(right.x() + slider.width(), panel.canvas.width())
                        if panel.controls_wrapped:
                            self.assertLessEqual(left.x(), right.x())
                            self.assertLess(left.y() + check.height(), right.y())
                        else:
                            self.assertLessEqual(left.x() + check.width(), right.x())
                            self.assertLessEqual(abs(left.y() + check.height() / 2
                                                     - right.y() - slider.height() / 2), 3)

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
        self.assertEqual([node.layerId() for node in group.findLayers()], [snzi_id])
        rational.hypsometry_widget.contours_check.click()
        self.wait_for(lambda: len(self.owned_layers()) == 2,
                      'IC-5.2 no conservó la capa de curvas de SNZI')
        rational_id, = {layer.id() for layer in self.owned_layers()} - {snzi_id}
        self.assertIs(root.findGroup(HYPSOMETRY_GROUP), group)
        self.assertEqual({node.layerId() for node in group.findLayers()}, {snzi_id, rational_id})

        snzi.hypsometry_widget.contours_check.click()
        self.assertEqual([layer.id() for layer in self.owned_layers()], [rational_id])
        self.assertIs(root.findGroup(HYPSOMETRY_GROUP), group)
        self.assertEqual([node.layerId() for node in group.findLayers()], [rational_id])
        rational.hypsometry_widget.contours_check.click()
        self.assertIsNone(root.findGroup(HYPSOMETRY_GROUP))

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
                panel.select_quantile(len(panel.plot_data()['x']) // 2)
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
