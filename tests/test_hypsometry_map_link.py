"""Exercise chart and map clicks in both Qt basin-analysis dialogs."""
from dataclasses import replace
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from qgis.PyQt.QtGui import QMouseEvent
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QGraphicsRectItem, QGraphicsSimpleTextItem
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsRectangle
from qgis.gui import QgsMapToolEmitPoint, QgsMapToolPan

import test_drainage_dialog as fixture
from caumax_consulta.basin_dialog import BasinDialog
from caumax_consulta.course_terrain import PROFILE_HEIGHTS
from caumax_consulta.crop_edit import CropEditTask
from caumax_consulta.delineation_cleanup import register_overlay
from caumax_consulta.hypsometric_selection import AltitudeSelectionTask
from caumax_consulta.hypsometry import _curve_detail_lines, curve_plot_point
from caumax_consulta.po_clip import PoClipTask
from caumax_consulta.soil_basin_controller import SoilClipTask
from caumax_consulta.terrain import analyze_basin


class HypsometryMapLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass()

    def setUp(self):
        private_storage = tempfile.TemporaryDirectory(prefix='hidrocaumax_hipsometria_')
        self.addCleanup(private_storage.cleanup)
        root = Path(private_storage.name)
        self.enterContext(patch('caumax_consulta.storage_layout.results_root', return_value=root))
        self.enterContext(patch('caumax_consulta.boundary_layers.storage_directory',
                                return_value=root / 'boundaries'))
        self.fixture = fixture.DrainageDialogTests()
        with patch.object(fixture.DrainageDialogTests, 'make_dialog', return_value=None):
            self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.addCleanup(self.fixture.tearDown)
        self.canvas = self.fixture.canvas
        self.canvas.resize(460, 440)
        chart_crs = QgsCoordinateReferenceSystem('EPSG:3857')
        self.canvas.setDestinationCrs(chart_crs)
        self.to_map = QgsCoordinateTransform(self.fixture.crs, chart_crs, self.fixture.project)
        self.canvas.setExtent(self.to_map.transformBoundingBox(
            QgsRectangle(499970, 4699850, 500150, 4700030)))
        self.pan = QgsMapToolPan(self.canvas)
        self.canvas.setMapTool(self.pan)
        self.canvas.show()

        elevation = 100 + np.arange(25, dtype=np.float32).reshape(5, 5)
        elevation[1, 1] = -9999  # A cell in the delineation with missing elevation.
        self.dem = self.fixture.raster('hypsometric-dem.tif', elevation, gdal.GDT_Float32, -9999)
        self.sources = {path: path.read_bytes() for path in (self.dem, self.fixture.directions)}
        self.analysis = analyze_basin(self.fixture.directions, self.dem,
                                      self.fixture.query.x, self.fixture.query.y)

    def open_dialog(self, source_kind, title):
        query = replace(self.fixture.query, dem_path=str(self.dem), source_kind=source_kind)
        if source_kind == 'free_basin':
            query = replace(query, flow=None, period=None)
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            dialog = BasinDialog(query, self.fixture.iface)
        self.fixture.dialogs.append(dialog)
        dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
        dialog.analysis = self.analysis
        dialog._active_resolution_key = '25'
        dialog._display_analysis()
        dialog.analysis_tabs.setCurrentIndex(0)
        dialog.show()
        self.fixture.app.processEvents()
        self.assertIn(title, dialog.windowTitle())
        self.assertTrue(dialog.hypsometry_widget.isVisible())
        return dialog.hypsometry_widget

    def map_click(self, x, y):
        point = self.to_map.transform(QgsPointXY(x, y))
        pixel = self.canvas.getCoordinateTransform().transform(point.x(), point.y())
        QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                         pos=QPoint(round(pixel.x()), round(pixel.y())))
        return point

    def mouse_move(self, surface, pixel):
        QCoreApplication.sendEvent(surface, QMouseEvent(
            QEvent.MouseMove, QPointF(pixel), QPointF(surface.mapToGlobal(pixel)),
            Qt.NoButton, Qt.NoButton, Qt.NoModifier))

    def map_move(self, x, y):
        point = self.to_map.transform(QgsPointXY(x, y))
        pixel = self.canvas.getCoordinateTransform().transform(point.x(), point.y())
        self.mouse_move(self.canvas.viewport(), QPoint(round(pixel.x()), round(pixel.y())))

    def chart_position(self, widget, index):
        plot = widget.canvas
        point = curve_plot_point(widget.plot_data(), plot.plot_bounds(), index,
                                 compact=plot.compact, font_family=plot.font().family())
        return point.toPoint()

    def wait_for(self, widget, condition):
        for _ in range(160):
            if condition():
                return
            QTest.qWait(25)
        self.fail('La actualización de la selección hipsométrica no terminó. '
                  + widget.canvas.toolTip())

    def assert_clean_map(self):
        labels = [item.text() for item in self.canvas.scene().items() if isinstance(item, QGraphicsSimpleTextItem)]
        self.assertFalse(any('Área sobre la cota' in text or 'Abscisado' in text for text in labels))

    def assert_hypsometry_idle(self, widget):
        self.assertFalse(widget._hover.active)
        self.assertIsNone(widget._hover.selection)
        self.assertIsNone(widget._hover._layer_id)
        self.assertIsNone(widget.selection_state()['selected_index'])
        self.assertIsNone(widget._selection_task)
        self.assertIsNone(widget._selection_layer)
        self.assertIsNone(widget._map_selection.marker)
        self.assertIsNone(widget.selection_label)
        self.assert_clean_map()

    def assert_chart_details(self, widget, elevation, fraction):
        self.assert_clean_map()
        label = widget.selection_label
        self.assertTrue(label.isVisible())
        text = label.text()
        self.assertIn('Altitud', text)
        self.assertIn('Área', text)
        for expected, unit, decimals in (
                (elevation, 'm', 2),
                (self.analysis.area_m2 / 1e6 * fraction, 'km²', 3),
                (fraction * 100, '%', 2)):
            digits = rf'(-?\d+(?:[,.]\d+)?)\s*{unit}(?!\w)'
            match = re.search(digits, text)
            self.assertIsNotNone(match, (unit, text))
            tolerance = .5 * 10 ** -decimals + 1e-10
            self.assertAlmostEqual(float(match.group(1).replace(',', '.')), expected, delta=tolerance)
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertIs(widget._map_selection.marker.scene(), self.canvas.scene())

    def check_chart_and_map(self, source_kind, title):
        widget = self.open_dialog(source_kind, title)
        self.assertIsNone(self.fixture.dialogs[-1].hypsometry_interpretation)
        self.assertEqual(self.analysis.diagnostics['dem_missing_cells'], 1)
        curve = self.analysis.diagnostics['hypsometric_curve']

        # A reprojected map click reads the original cell rather than a nearby
        # percentile sample or the value of the visible hillshade.
        point = self.map_click(500087.5, 4699937.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        selected = widget.selection_state()['selected_index']
        self.assertIsNotNone(selected)
        self.assertAlmostEqual(curve['elevation_m'][selected], 113.0, delta=.06)
        fraction = float(np.interp(113.0, curve['elevation_m'][::-1], curve['fraction'][::-1]))
        self.assert_chart_details(widget, 113.0, fraction)
        marker = widget._map_selection.marker
        self.assertLessEqual(marker.center().distance(point), 2 * self.canvas.mapUnitsPerPixel())

        # Both a NoData cell inside the basin and one outside it are ignored.
        for x, y in ((500037.5, 4699962.5), (500012.5, 4699987.5)):
            self.map_click(x, y)
            self.assertEqual(widget.selection_state()['selected_index'], selected)
            self.assertIs(widget._map_selection.marker, marker)

        # A click on the main course still operates both graphs without map labels.
        dialog = self.fixture.dialogs[-1]
        profile = dialog.course_terrain_widget
        self.assertIsNone(profile._hover)
        self.map_click(500037.5, 4699912.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None and
                      widget._map_selection.marker is not marker)
        self.assertIsNotNone(profile.selected)
        self.assertEqual(profile.heights[profile.selected], 116.0)
        self.assertEqual(widget.selected_elevation_m(), 116.0)
        self.assert_clean_map()
        self.assertIs(profile._marker.scene(), self.canvas.scene())
        self.assertIn('Altitud 116,00 m', profile.details(profile.selected))
        station = profile.selected
        selected = widget.selection_state()['selected_index']
        marker = widget._map_selection.marker

        # A CAUMAX/custom tool continues receiving its own clicks.
        native_clicks = []
        custom_tool = QgsMapToolEmitPoint(self.canvas)
        custom_tool.canvasClicked.connect(lambda point, button: native_clicks.append(point))
        self.canvas.setMapTool(custom_tool)
        self.map_click(*profile.rows[0 if station else -1, 1:])
        self.assertEqual(len(native_clicks), 1)
        self.assertEqual(widget.selection_state()['selected_index'], selected)
        self.assertEqual(profile.selected, station)
        self.assertIs(self.canvas.mapTool(), custom_tool)
        self.canvas.setMapTool(self.pan)

        # Clicking the curve changes the native raster selection and puts the
        # marker at a real cell inside the active basin without changing tools.
        target = self.chart_position(widget, 44)
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=target)
        self.wait_for(widget, lambda: widget._selection_layer is not None and
                      widget._map_selection.marker is not None and widget._map_selection.marker is not marker)
        updated = widget.selection_state()['selected_index']
        self.assertNotEqual(updated, selected)
        self.assertLessEqual(abs(updated - 44), 2)
        selected_elevation = curve['elevation_m'][updated]
        self.assert_chart_details(widget, selected_elevation, curve['fraction'][updated])
        column = 1 if selected_elevation <= 116.5 else 2
        expected_anchor = self.to_map.transform(QgsPointXY(500000 + (column + .5) * 25, 4699912.5))
        self.assertLess(widget._map_selection.marker.center().distance(expected_anchor), 1e-6)
        widget.set_dimensionless(True)
        self.assert_chart_details(widget, selected_elevation, curve['fraction'][updated])
        self.assertIn('(a/A)', widget.selection_label.text())
        self.assertEqual(widget._selection_layer.renderer().classes()[0].color.name(), '#fafe02')

        previous_extent = self.canvas.extent()
        self.canvas.setExtent(self.to_map.transformBoundingBox(
            QgsRectangle(499970, 4700010, 499985, 4700025)))
        self.fixture.app.processEvents()
        self.assert_clean_map()
        self.assertLess(widget._map_selection.marker.center().distance(expected_anchor), 1e-6)
        self.canvas.setExtent(previous_extent)

        target = self.chart_position(widget, updated)
        QTest.mouseDClick(widget.canvas, Qt.LeftButton, pos=target)
        self.assertIsNone(widget.selection_state()['selected_index'])
        self.assertIsNone(widget._map_selection.marker)
        self.assertIsNone(widget._selection_layer)

        # A session clear must retire the canvas observer and any graphics.
        self.map_click(500087.5, 4699937.5)
        self.wait_for(widget, lambda: widget._map_selection.marker is not None)
        self.assertTrue(dialog.clear_delineation_button.isEnabled())
        dialog.clear_delineation_button.click()
        self.assertIsNone(widget._map_selection.marker)
        self.assertIsNone(widget._selection_layer)
        self.map_click(500087.5, 4699937.5)
        self.assertIsNone(widget.selection_state()['selected_index'])
        self.assertIs(self.canvas.mapTool(), self.pan)
        self.assertEqual({path: path.read_bytes() for path in self.sources}, self.sources)

    def test_ic52_map_and_chart(self):
        self.check_chart_and_map('rational', 'IC-5.2')

    def test_snzi_map_and_chart(self):
        self.check_chart_and_map('caumax_raster', 'SNCZI')

    def test_free_basin_map_selection_requires_activation_and_respects_the_tool(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        profile = self.fixture.dialogs[-1].course_terrain_widget
        tool = QgsMapToolEmitPoint(self.canvas)
        self.canvas.setMapTool(tool)
        self.map_click(500037.5, 4699912.5)
        self.assertIsNone(profile.selected)
        self.assertIsNone(widget.selected_elevation_m())
        self.canvas.setMapTool(self.pan)
        self.map_click(500037.5, 4699912.5)
        self.assertEqual(profile.heights[profile.selected], 116.0)
        self.assert_hypsometry_idle(widget)

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        selected = widget.selection_state()['selected_index']
        self.canvas.setMapTool(tool)
        self.map_click(500087.5, 4699937.5)
        self.assertEqual(widget.selection_state()['selected_index'], selected)
        self.canvas.setMapTool(self.pan)
        self.map_click(500037.5, 4699912.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 116.0)
        self.assertEqual(profile.heights[profile.selected], 116.0)
        self.assertTrue(widget._hover.active)
        self.assert_clean_map()

    def test_curve_hover_previews_before_the_click_that_enables_map_hover(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        profile = self.fixture.dialogs[-1].course_terrain_widget
        preview = widget._hover
        project = self.fixture.project

        def verify_map_idle():
            self.map_move(500087.5, 4699937.5)
            QTest.qWait(80)
            self.assert_hypsometry_idle(widget)
            self.assertIsNone(profile._highlight)
            self.assertIsNone(profile._marker)

        verify_map_idle()
        self.mouse_move(widget.canvas, self.chart_position(widget, 92))
        self.wait_for(widget, lambda: preview._layer_id is not None)
        self.assertFalse(preview.active)
        self.assertIsNone(widget.selected_elevation_m())
        QCoreApplication.sendEvent(widget.canvas, QEvent(QEvent.Leave))
        self.assert_hypsometry_idle(widget)

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        first = widget.selection_state()['selected_index']
        self.assertTrue(preview.active)
        self.assertIsNotNone(first)
        self.wait_for(widget, lambda: widget._selection_layer is not None)

        # A click outside the curve does not count towards the toggle.
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=QPoint(2, 2))
        self.assertTrue(preview.active)
        self.assertEqual(widget.selection_state()['selected_index'], first)

        self.map_click(500087.5, 4699937.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        fixed_id = widget._selection_layer.id()
        self.map_move(500037.5, 4699912.5)
        self.wait_for(widget, lambda: preview._layer_id is not None)
        preview_id = preview._layer_id

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 63))
        self.assert_hypsometry_idle(widget)
        self.assertIsNone(project.mapLayer(fixed_id))
        self.assertIsNone(project.mapLayer(preview_id))
        verify_map_idle()

        # The next pair of clicks can also use the same point.
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertTrue(preview.active)
        QTest.mouseClick(widget.canvas, Qt.LeftButton,
                         pos=self.chart_position(widget, widget.selection_state()['selected_index']))
        self.assert_hypsometry_idle(widget)

    def test_hover_links_the_curve_and_map_and_clears_on_leaving(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        dialog = self.fixture.dialogs[-1]
        dialog.body_scroll.ensureWidgetVisible(widget.canvas, 0, 0)
        self.fixture.app.processEvents()
        profile = dialog.course_terrain_widget
        preview = widget._hover
        bounds = self.canvas.extent()
        project = self.fixture.project
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        selected = widget.selection_state()['selected_index']
        elevation = widget.selected_elevation_m()
        fixed_id = widget._selection_layer.id()
        fixed = project.layerTreeRoot().findLayer(fixed_id)
        project.setDirty(False)

        self.mouse_move(widget.canvas, self.chart_position(widget, 92))
        self.wait_for(widget, lambda: preview._layer_id is not None)
        layer_id = preview._layer_id
        layer = project.mapLayer(layer_id)
        self.assertEqual(widget.selected_elevation_m(), elevation)
        self.assertIsNone(widget._selection_task)
        self.assertIsNotNone(profile._highlight)
        self.assertIsNone(widget.selection_label)
        self.assertFalse(fixed.itemVisibilityChecked())
        before = preview.count
        self.mouse_move(widget.canvas, self.chart_position(widget, 65))
        self.wait_for(widget, lambda: preview.count is not None and preview.count > before)
        self.assertEqual(preview._layer_id, layer_id)
        self.assertIs(project.mapLayer(layer_id), layer)
        image = layer.renderer().block(1, layer.extent(), layer.width(), layer.height()).image()
        self.assertEqual(sum(image.pixelColor(x, y).alpha() > 0
                             for x in range(image.width()) for y in range(image.height())), preview.count)

        QCoreApplication.sendEvent(widget.canvas, QEvent(QEvent.Leave))
        self.assertIsNone(preview.selection)
        self.assertIsNone(project.mapLayer(layer_id))
        self.assertTrue(fixed.itemVisibilityChecked())
        self.assertAlmostEqual(profile._selected_sample(profile.heights), elevation)
        self.assertIsNone(widget.selection_label)

        self.map_move(500087.5, 4699937.5)
        self.wait_for(widget, lambda: preview.selection is not None and preview.selection[0] == 113.)
        self.assertIsNotNone(profile._highlight)
        self.map_move(500037.5, 4699912.5)
        self.wait_for(widget, lambda: preview.selection is not None and preview.selection[0] == 116.)
        self.assertEqual(widget.selection_state()['selected_index'], selected)
        self.map_move(500037.5, 4699962.5)  # NoData inside the basin.
        self.wait_for(widget, lambda: preview.selection is None)
        self.assertTrue(fixed.itemVisibilityChecked())
        self.map_move(500087.5, 4699937.5)
        self.wait_for(widget, lambda: preview.selection is not None)
        QCoreApplication.sendEvent(self.canvas.viewport(), QEvent(QEvent.Leave))
        self.assertIsNone(preview.selection)
        self.assertTrue(fixed.itemVisibilityChecked())
        self.assertIsNone(widget.selection_label)
        self.assertFalse(project.isDirty())
        self.assertEqual(self.canvas.extent(), bounds)
        self.assertIs(self.canvas.mapTool(), self.pan)

    def test_curve_hover_after_removing_the_hypsometry_group_in_qgis(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        project = self.fixture.project
        root = project.layerTreeRoot()
        widget.contour_interval.setValue(2.)
        self.wait_for(widget, lambda: len(widget._distribution_rows) == 3)
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        fixed_id = widget._selection_layer.id()
        widget._pin_interval(2)
        self.wait_for(widget, lambda: widget._band_hover._layer_id is not None)
        band_id = widget._band_hover._layer_id

        group = root.findLayer(fixed_id).parent()
        group.parent().removeChildNode(group)
        self.wait_for(widget, lambda: project.mapLayer(fixed_id) is None and project.mapLayer(band_id) is None)
        widget.opacity_slider.setValue(65)
        self.mouse_move(widget.canvas, self.chart_position(widget, 65))
        preview = widget._hover
        self.wait_for(widget, lambda: preview.count is not None)
        preview_id = preview._layer_id
        self.assertIsNotNone(project.mapLayer(preview_id))
        self.assertIsNone(project.mapLayer(fixed_id))
        self.assertIsNone(project.mapLayer(band_id))

        dialog = self.fixture.dialogs[-1]
        dialog.retain_free_analysis_on_close()
        dialog.reject()
        self.assert_hypsometry_idle(widget)
        self.assertIsNone(widget._band_hover._layer_id)
        self.assertIsNone(project.mapLayer(preview_id))
        self.assertIsNone(root.findGroup('HidroCAUMAX · Hipsometría'))

    def test_saved_and_hidden_free_analysis_reopen_without_a_hypsometry_selection(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        preview = widget._hover
        widget.restore_selection_state(81, opacity=45)
        self.assertEqual(widget.opacity_slider.value(), 55)
        self.assert_hypsometry_idle(widget)

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertTrue(preview.active)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        fixed_id = widget._selection_layer.id()

        # Closing the dialogue may hide this same instance for later reopening.
        dialog = self.fixture.dialogs[-1]
        dialog.retain_free_analysis_on_close()
        self.map_move(500087.5, 4699937.5)
        self.wait_for(widget, lambda: preview._layer_id is not None)
        dialog.reject()
        self.assertFalse(dialog.isVisible())
        self.assert_hypsometry_idle(widget)
        self.assertIsNone(self.fixture.project.mapLayer(fixed_id))
        dialog.show()
        self.fixture.app.processEvents()
        self.assertTrue(dialog.isVisible())
        self.map_move(500087.5, 4699937.5)
        self.map_click(500087.5, 4699937.5)
        QTest.qWait(80)
        self.assert_hypsometry_idle(widget)

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertTrue(preview.active)
        widget.clear_selection()
        self.assert_hypsometry_idle(widget)

    def test_free_basin_curve_updates_the_interpolated_course_on_map_and_profile(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        dialog = self.fixture.dialogs[-1]
        profile = dialog.course_terrain_widget
        self.wait_for(widget, lambda: profile._task is None and dialog._outlet_hypsometry_task is None)
        reading = dialog.hypsometry_interpretation.answer.text()
        self.assertFalse(widget.is_dimensionless())
        self.assertIn('Curva adimensional', reading)
        start, end = profile.rows
        bounds = self.canvas.extent()
        curve = self.analysis.diagnostics['hypsometric_curve']
        lengths = []
        for target in (81, 63):
            QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, target))
            self.wait_for(widget, lambda: widget._selection_layer is not None)
            index = widget.selection_state()['selected_index']
            elevation = widget.selected_elevation_m()
            fraction = (elevation - 112.) / 4.
            self.assertTrue(0 < fraction < 1)
            distance, x, y = start + fraction * (end - start)
            lengths.append(distance)
            endpoint = self.to_map.transform(QgsPointXY(x, y))
            line = profile._highlight.asGeometry().asPolyline()
            self.assertLess(line[0].distance(self.to_map.transform(QgsPointXY(*start[1:]))), 1e-6)
            self.assertLess(line[-1].distance(endpoint), 1e-6)
            self.assertLess(profile._marker.center().distance(endpoint), 1e-6)
            self.assertAlmostEqual(profile._selected_sample(profile.heights), elevation)
            self.assertIsNone(widget._map_selection.marker)
            percent = f'{100 * curve["fraction"][index]:.2f}'.replace('.', ',')
            area = f'{widget.plot_data()["area_km2"] * curve["fraction"][index]:.3f}'.replace('.', ',')
            station = f'{distance:.3f}'.replace('.', ',')
            altitude = f'{elevation:.2f}'.replace('.', ',')
            expected = (f'Altitud {altitude} m', f'Área por encima {area} km² ({percent} %)',
                        f'Abscisado {station} km')
            self.assertIsNone(widget.selection_label)
            self.assertEqual(_curve_detail_lines(widget.plot_data(), *widget._selected_elevation_fraction(),
                                                widget._course_station), expected)
            widget.set_dimensionless(True)
            self.assertEqual(_curve_detail_lines(widget.plot_data(), *widget._selected_elevation_fraction(),
                                                widget._course_station), expected)
            self.assertEqual(dialog.hypsometry_interpretation.answer.text(), reading)
            QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, index))
            self.assert_hypsometry_idle(widget)
        self.assertLess(lengths[0], lengths[1])
        self.assertEqual(self.canvas.extent(), bounds)
        self.assertIs(self.canvas.mapTool(), self.pan)

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 0))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertIsNone(profile.selected)
        self.assertIsNone(profile._highlight)
        self.assertEqual(_curve_detail_lines(widget.plot_data(), *widget._selected_elevation_fraction(),
                                            widget._course_station)[-1], 'Abscisado —')
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 0))
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertIsNotNone(profile._highlight)
        QTest.mouseDClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertIsNone(profile._highlight)
        self.assertIsNone(profile._marker)
        self.assertIsNone(widget.selection_label)

    def test_free_basin_chart_links_a_recovered_legacy_course(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        profile = self.fixture.dialogs[-1].course_terrain_widget
        self.analysis.diagnostics.pop(PROFILE_HEIGHTS)
        profile.set_analysis(self.analysis, self.dem, self.canvas)
        self.assertIsNotNone(profile._task)
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 70))
        self.wait_for(widget, lambda: profile._highlight is not None and widget._selection_layer is not None)
        self.assertIsNone(widget._map_selection.marker)
        self.assertEqual(_curve_detail_lines(widget.plot_data(), *widget._selected_elevation_fraction(),
                                            widget._course_station)[-1], 'Abscisado 0,023 km')

    def test_histogram_marks_its_exact_color_band_without_clearing_the_curve_cota(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        distribution = widget.distribution
        heading = distribution.layout().itemAt(0).widget()
        self.assertEqual(heading.text(), 'Altimetría')
        self.assertTrue(heading.font().bold())
        self.assertFalse(distribution.show_heading)
        self.assertIsNone(distribution.export)
        widget.contour_interval.setValue(2.5)
        self.assertEqual(distribution.amplitude_spin.value(), 2.5)
        distribution.amplitude_spin.stepUp()
        self.assertEqual(widget.contour_interval.value(), 3.5)
        distribution.amplitude_spin.setValue(2.)
        self.assertEqual(widget.contour_interval.value(), 2.)
        self.wait_for(widget, lambda: len(widget._distribution_rows) == 3)
        distribution.table_button.click()
        table = distribution.table
        self.assertTrue(table.isVisible())
        data = widget.plot_data()
        minimum = f'{data["zmin_m"]:.1f}'.replace('.', ',')
        maximum = f'{data["zmax_m"]:.1f}'.replace('.', ',')
        self.assertEqual(table.item(0, 0).text(), f'{minimum}–114')
        self.assertEqual(table.item(1, 0).text(), '114–116')
        self.assertEqual(table.item(2, 0).text(), f'116–{maximum}')
        self.assertEqual(table.item(0, 1).textAlignment(), Qt.AlignCenter)
        self.assertEqual(table.item(0, 2).textAlignment(), Qt.AlignCenter)
        menu = distribution.chart_menu.build_menu()
        self.assertTrue(next(action for action in menu.actions() if action.text() == 'Exportar XLS').isEnabled())
        menu.deleteLater()
        plot = distribution.plot
        dialog = self.fixture.dialogs[-1]
        dialog.body_scroll.ensureWidgetVisible(plot, 0, 0)
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        project = self.fixture.project
        fixed_id = widget._selection_layer.id()
        fixed = project.layerTreeRoot().findLayer(fixed_id)
        canvas_state = self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()
        preview = widget._band_hover

        def position(index, inside_bar=False):
            chart = plot.chart_rect()
            left, right = plot._positions(chart)[index:index + 2]
            x = (left + right) / 2
            y = chart.bottom() - 3 if inside_bar else chart.center().y()
            return QPoint(round(x), round(y))

        for index, interval, count in ((0, (112., 114., False), 5),
                                       (1, (114., 116., False), 0),
                                       (2, (116., data['zmax_m'], True), 3)):
            self.mouse_move(plot, position(index))
            self.wait_for(widget, lambda: preview.interval == interval and preview.count == count)
            self.assertEqual(widget._display_interval(), interval)
            self.assertTrue(fixed.isVisible())
            layer = project.mapLayer(preview._layer_id)
            image = layer.renderer().block(1, layer.extent(), layer.width(), layer.height()).image()
            colored = [(image.pixelColor(x, y).name(), image.pixelColor(x, y).alpha())
                       for y in range(image.height()) for x in range(image.width())
                       if image.pixelColor(x, y).alpha() > 0]
            self.assertEqual(colored, [(widget.distribution.color_for_index(index), 255)] * count)
            layer_order = [node.layerId() for node in fixed.parent().findLayers()]
            self.assertLess(layer_order.index(layer.id()), layer_order.index(fixed_id))
        self.assertEqual(table.item(0, 0).background().style(), Qt.NoBrush)

        selected_bar = position(2, inside_bar=True)
        QTest.mouseClick(plot, Qt.LeftButton, pos=selected_bar)
        self.wait_for(widget, lambda: preview.count == 3)
        self.assertEqual(widget._display_interval(), (116., data['zmax_m'], True))
        self.assertTrue(fixed.isVisible())
        widget.opacity_slider.setValue(65)
        self.assertAlmostEqual(project.mapLayer(fixed_id).renderer().opacity(), .35)
        self.assertEqual(project.mapLayer(preview._layer_id).renderer().opacity(), 1.)
        highlighted = preview._layer_id

        QCoreApplication.sendEvent(plot, QEvent(QEvent.Leave))
        self.assertIsNone(widget._display_interval())
        self.assertIsNone(preview._layer_id)
        self.assertIsNone(project.mapLayer(highlighted))
        self.assertTrue(fixed.isVisible())

        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.assertIsNone(project.mapLayer(fixed_id))
        self.assertIsNone(widget._display_interval())

        # A click can highlight a bar without any preceding mouse move.
        QTest.mouseClick(plot, Qt.LeftButton, pos=selected_bar)
        self.wait_for(widget, lambda: preview._layer_id is not None)
        self.assertEqual(widget._display_interval(), (116., data['zmax_m'], True))
        QCoreApplication.sendEvent(plot, QEvent(QEvent.Leave))
        self.assertIsNone(widget._display_interval())
        self.assertIsNone(preview._layer_id)
        self.assertEqual((self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()), canvas_state)

    def test_outlet_minimum_switch_updates_all_altimetry_without_changing_catchment_area(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        dialog = self.fixture.dialogs[-1]
        distribution = widget.distribution
        check = distribution.outlet_minimum_check
        self.assertTrue(check.isChecked())
        self.assertEqual(check.text(), 'Altitud mínima en cierre')
        self.wait_for(widget, lambda: dialog._outlet_hypsometry_task is None and bool(distribution.rows))
        closure = self.analysis.diagnostics['main_outlet_z_m']
        observed_minimum = self.analysis.values['zmin_m']
        self.assertLess(observed_minimum, closure)
        area = sum(row[2] for row in widget._distribution_rows)
        view = (self.canvas.extent(), self.canvas.scale(), self.canvas.rotation())

        for enabled, minimum in ((True, closure), (False, observed_minimum), (True, closure)):
            if check.isChecked() != enabled:
                check.click()
            self.wait_for(widget, lambda: bool(distribution.rows) and distribution.rows[0][0] == minimum)
            self.assertEqual(widget.plot_data()['zmin_m'], minimum)
            self.assertEqual(widget._workbook_sheets()[0].rows[-1][1], minimum)
            self.assertEqual(dialog.get_smoothing_state()['hypsometry_outlet_minimum'], enabled)
            self.assertAlmostEqual(sum(row[2] for row in widget._distribution_rows), area)
            self.assertAlmostEqual(sum(row[3] for row in widget._distribution_rows), 100.)
            self.assertTrue(distribution.table.item(0, 0).text().startswith(distribution.axis_tick(minimum, extreme=True)))
            self.assertEqual(dialog.table.item(5, 1).text(), f'{minimum:.2f}'.replace('.', ','))
            minimum_label = 'Altitud del cierre · Hmín (m)' if enabled else 'Altitud mínima del MDT · Hmín (m)'
            self.assertEqual(dialog.table.item(5, 0).text(), minimum_label)
            self.assertIn(f'Mínimo {minimum:g} m'.replace('.', ','), dialog.hypsometry_interpretation.answer.text())
            widget._pin_interval(0)
            self.wait_for(widget, lambda: widget._band_hover._layer_id is not None)
            self.assertEqual(widget._band_hover.interval[0], minimum)

        distribution.amplitude_spin.setValue(.1)
        self.wait_for(widget, lambda: len(distribution.rows) > 30)
        self.assertEqual(distribution.table.height(), 189)
        self.assertEqual(distribution.axis_tick(653.8), '654')
        self.assertEqual(distribution.axis_tick(620.88928, extreme=True), '620,9')
        self.assertEqual((self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()), view)

    def test_table_altimetry_releases_its_band_on_exit_and_preserves_a_viewer_pin(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        distribution = widget.distribution
        distribution.amplitude_spin.setValue(2.)
        self.wait_for(widget, lambda: len(distribution.rows) == 3)
        distribution.table_button.click()
        table = distribution.table
        altitude_updates = []
        widget.altitude_interval_changed.connect(altitude_updates.append)
        maximum = distribution.rows[-1][1]
        minimum = distribution.rows[0][0]
        view = self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()

        first_row = table.visualItemRect(table.item(0, 0)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=first_row)
        self.wait_for(widget, lambda: widget._band_hover.count == 5)
        self.assertEqual((widget._display_interval(), distribution.active_index), ((minimum, 114., False), 0))
        self.assertEqual(altitude_updates[-1][0], (-float('inf'), 114., False))
        self.assertEqual(altitude_updates[-1][1].name(), distribution.color_for_index(0))
        highlighted = widget._band_hover._layer_id
        QCoreApplication.sendEvent(table.viewport(), QEvent(QEvent.Leave))
        self.assertIsNone(widget._display_interval())
        self.assertIsNone(distribution.active_index)
        self.assertIsNone(altitude_updates[-1])
        self.assertIsNone(self.fixture.project.mapLayer(highlighted))

        # Hover in the table restores the viewer's pin upon leaving the dialog table.
        self.assertTrue(widget.set_viewer_altitude(minimum, pin=True))
        last_row = table.visualItemRect(table.item(2, 0)).center()
        self.mouse_move(table.viewport(), last_row)
        self.wait_for(widget, lambda: widget._band_hover.count == 3)
        QCoreApplication.sendEvent(table.viewport(), QEvent(QEvent.Leave))
        self.wait_for(widget, lambda: widget._band_hover.count == 5)
        self.assertEqual(distribution.active_index, 0)

        # A raw elevation at an interior break belongs to the upper interval.
        self.assertTrue(widget.set_viewer_altitude(116.))
        self.wait_for(widget, lambda: widget._band_hover.count == 3)
        self.assertEqual(distribution.active_index, 2)
        self.assertEqual(altitude_updates[-1][0], (116., maximum, True))
        self.assertEqual(altitude_updates[-1][1].name(), distribution.color_for_index(2))
        self.assertFalse(widget.set_viewer_altitude(None))
        self.wait_for(widget, lambda: widget._band_hover.count == 5)
        self.assertEqual(distribution.active_index, 0)

        self.assertTrue(widget.set_viewer_altitude(maximum, pin=True))
        self.assertTrue(widget.set_viewer_altitude(minimum - .5))
        self.assertEqual(distribution.active_index, 0)
        self.assertFalse(widget.set_viewer_altitude(float('nan')))
        self.assertEqual(distribution.active_index, 2)
        self.assertEqual(widget._interval_pinned, 2)
        self.assertTrue(widget.set_viewer_altitude(minimum))
        widget._pin_interval(2)
        self.assertIsNone(widget.viewer_altitude_interval())
        self.assertIsNone(widget._band_hover._layer_id)
        self.assertEqual((self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()), view)

    def test_viewer_hypsometry_uses_exact_elevation_with_a_separate_pinned_band(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        widget.distribution.amplitude_spin.setValue(2.)
        self.wait_for(widget, lambda: len(widget.distribution.rows) == 3)
        self.assertTrue(widget.set_viewer_altitude(116., pin=True))
        band = widget.viewer_altitude_interval()
        view = self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()
        data = widget.plot_data()
        elevation = data['zmin_m'] + .31724 * (data['zmax_m'] - data['zmin_m'])
        self.assertNotIn(elevation, data['elevations'])
        pos = self.fixture.query.x, self.fixture.query.y
        elevation_updates = []
        widget.curve_elevation_changed.connect(elevation_updates.append)

        self.assertTrue(widget.set_viewer_hypsometry(elevation, pin=True, point=pos))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(elevation_updates[-1], elevation)
        fraction = np.interp(elevation, data['elevations'][::-1], data['fractions'][::-1])
        self.assertAlmostEqual(widget._selected_elevation_fraction()[1], fraction)
        self.assertEqual(widget.viewer_altitude_interval(), band)
        marker = widget._map_selection.marker
        self.assertLess(marker.center().distance(self.to_map.transform(QgsPointXY(*pos))), 1e-6)
        fixed = self.fixture.project.layerTreeRoot().findLayer(widget._selection_layer.id())

        self.assertTrue(widget.set_viewer_hypsometry(data['zmax_m']))
        self.wait_for(widget, lambda: widget._hover._layer_id is not None)
        self.assertEqual(elevation_updates[-1], data['zmax_m'])
        self.assertFalse(fixed.isVisible())
        self.assertFalse(widget.set_viewer_hypsometry(None))
        self.assertEqual(elevation_updates[-1], elevation)
        self.assertTrue(fixed.isVisible())
        self.assertEqual(widget.viewer_altitude_interval(), band)
        widget.clear_viewer_altitude_selection()
        self.assertIsNone(widget.viewer_altitude_interval())
        self.assertEqual(widget.viewer_curve_elevation(), elevation)
        self.assertTrue(fixed.isVisible())
        self.assertEqual((self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()), view)

    def test_linked_qgis_points_use_native_cells_and_keep_the_two_selections_independent(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        distribution = widget.distribution
        distribution.amplitude_spin.setValue(2.)
        self.wait_for(widget, lambda: len(distribution.rows) == 3)
        view = self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()
        high, low = (500037.5, 4699912.5), (500087.5, 4699937.5)
        dataset = gdal.Open(str(self.dem))
        self.assertEqual(widget.qgis_elevation_at(high, dataset=dataset), 116.)
        self.assertEqual(widget.qgis_elevation_at(low, dataset=dataset), 113.)
        for invalid in (None, (500037.5, 4699962.5), (500012.5, 4699987.5)):
            self.assertIsNone(widget.qgis_elevation_at(invalid, dataset=dataset))

        self.assertTrue(widget.set_qgis_altitude(116., pin=True))
        band = widget.viewer_altitude_interval()
        self.assertEqual(band[0], (116., widget.plot_data()['zmax_m'], True))
        self.assertEqual(band[1].name(), distribution.color_for_index(2))
        plot = distribution.plot
        chart = plot.chart_rect()
        left, right = plot._positions(chart)[:2]
        self.mouse_move(plot, QPoint(round((left + right) / 2), round(chart.center().y())))
        self.assertEqual(distribution.active_index, 0)
        QCoreApplication.sendEvent(plot, QEvent(QEvent.Leave))
        self.assertEqual(widget.viewer_altitude_interval(), band)
        self.assertTrue(widget.set_qgis_altitude(113.))
        self.assertEqual(distribution.active_index, 0)
        self.assertFalse(widget.set_qgis_altitude(None))
        self.assertEqual(widget.viewer_altitude_interval(), band)

        self.assertTrue(widget.set_qgis_hypsometry(113., pin=True, point=low))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        marker = widget._map_selection.marker
        self.assertLess(marker.center().distance(self.to_map.transform(QgsPointXY(*low))), 1e-6)
        self.assertTrue(widget.set_qgis_hypsometry(116.))
        self.wait_for(widget, lambda: widget.viewer_curve_elevation() == 116.)
        self.assertEqual(widget.viewer_altitude_interval(), band)
        self.assertFalse(widget.set_qgis_hypsometry(None))
        self.assertEqual(widget.viewer_curve_elevation(), 113.)

        # A QGIS leave can arrive just after the pointer enters the viewer.
        self.assertTrue(widget.set_viewer_altitude(113.))
        self.assertFalse(widget.set_qgis_altitude(None))
        self.assertEqual(distribution.active_index, 0)
        self.assertTrue(widget.set_viewer_hypsometry(116.))
        self.assertFalse(widget.set_qgis_hypsometry(None))
        self.wait_for(widget, lambda: widget.viewer_curve_elevation() == 116.)
        self.assertEqual((self.canvas.extent(), self.canvas.scale(), self.canvas.rotation()), view)

    def test_outlet_minimum_switch_recovers_the_observed_curve_from_an_older_project(self):
        measured_minimum = self.analysis.diagnostics.pop('hypsometric_curve')['zmin_m']
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        widget.distribution.outlet_minimum_check.click()
        self.wait_for(widget, lambda: bool(widget._distribution_rows))
        self.assertEqual(widget.plot_data()['zmin_m'], measured_minimum)
        self.assertEqual(widget._distribution_rows[0][0], measured_minimum)
        self.assertEqual(self.analysis.diagnostics['hypsometric_curve']['zmin_m'], measured_minimum)

    def test_free_basin_profile_hover_links_map_and_restores_fixed_selection(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        dialog = self.fixture.dialogs[-1]
        profile = dialog.course_terrain_widget
        plot = profile.plot
        dialog.body_scroll.ensureWidgetVisible(plot, 0, 0)
        self.fixture.app.processEvents()
        start, end = profile.rows
        extent = self.canvas.extent()
        project = self.fixture.project
        project.setDirty(False)

        outlet_pixel = plot.xy(.1 * end[0], float(profile.heights.mean())).toPoint()
        upstream_pixel = plot.xy(.9 * end[0], float(profile.heights.mean())).toPoint()
        QTest.mouseClick(plot, Qt.LeftButton, pos=outlet_pixel)
        self.assertEqual(profile.selected, 0)

        self.mouse_move(plot, upstream_pixel)
        self.wait_for(widget, lambda: profile._hover.index == 1)
        self.assertEqual(profile.selected, 0)
        upstream = self.to_map.transform(QgsPointXY(*end[1:]))
        self.assertLess(profile._marker.center().distance(upstream), 1e-6)
        self.assertLess(profile._highlight.asGeometry().asPolyline()[-1].distance(upstream), 1e-6)
        QCoreApplication.sendEvent(plot, QEvent(QEvent.Leave))
        self.assertIsNone(profile._hover.index)
        self.assertIsNone(profile._highlight)

        self.map_move(*end[1:])
        self.wait_for(widget, lambda: profile._hover.index == 1)
        self.assertEqual(profile._display_selection(), (1, 0.))
        self.map_move(499980, 4700020)
        self.wait_for(widget, lambda: profile._hover.index is None)
        self.assertEqual(profile._display_selection(), (0, 0.))
        self.assertIsNone(profile._highlight)
        self.assertEqual(extent, self.canvas.extent())
        self.assertFalse(project.isDirty())

        # With both previews active, the actual D8 station takes precedence
        # temporarily and the fixed interpolated station remains recoverable.
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        fixed_station = profile._display_selection()
        self.assertTrue(0 < fixed_station[1] < 1)
        self.map_move(*end[1:])
        self.wait_for(widget, lambda: profile._hover.index == 1 and
                      widget._hover.selection is not None)
        self.assertEqual(profile._display_selection(), (1, 0.))
        self.assertLess(profile._marker.center().distance(upstream), 1e-6)
        QCoreApplication.sendEvent(self.canvas.viewport(), QEvent(QEvent.Leave))
        self.assertEqual(profile._display_selection(), fixed_station)
        self.assertIsNone(profile._hover.index)
        self.assertIsNone(widget._hover.selection)
        self.assertEqual(extent, self.canvas.extent())
        self.assertIs(self.canvas.mapTool(), self.pan)

        QTest.mouseDClick(plot, Qt.LeftButton, pos=outlet_pixel)
        self.assertIsNone(profile.selected)
        self.assertIsNone(profile._highlight)
        self.assertIsNone(profile._marker)
        self.assert_hypsometry_idle(widget)

    def test_graph_clicks_leave_view_fixed_and_pan_drag_still_works(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        profile = self.fixture.dialogs[-1].course_terrain_widget
        canvas, viewport = self.canvas, self.canvas.viewport()
        canvas.setRotation(16)

        def view():
            return (QgsRectangle(canvas.extent()), QgsRectangle(canvas.mapSettings().extent()),
                    QgsPointXY(canvas.center()), canvas.scale(), canvas.rotation(),
                    canvas.mapSettings().destinationCrs())

        def drag(start, delta):
            end = start + QPoint(delta, 0)
            QTest.mousePress(viewport, Qt.LeftButton, pos=start)
            QCoreApplication.sendEvent(viewport, QMouseEvent(
                QEvent.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
                Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
            QTest.mouseRelease(viewport, Qt.LeftButton, pos=end)

        before = view()
        changes = []
        canvas.extentsChanged.connect(lambda: changes.append(view()))
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.map_click(500087.5, 4699937.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        point = self.to_map.transform(QgsPointXY(500037.5, 4699912.5))
        pixel = self.pan.toCanvasCoordinates(point)
        drag(pixel, 3)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 116.)
        self.assertEqual(profile.heights[profile.selected], 116.)
        drag(QPoint(15, 20), 1)  # A miss outside the basin must not recenter either.
        QTest.mouseDClick(viewport, Qt.LeftButton, pos=pixel)
        QTest.mouseRelease(viewport, Qt.LeftButton, pos=pixel)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(view(), before)
        self.assertFalse(changes)
        drag(pixel, 30)
        self.assertNotEqual(view(), before)
        self.assertEqual(widget.selected_elevation_m(), 116.)
        moved = view()
        QTest.keyClick(viewport, Qt.Key_Escape)
        self.map_click(500087.5, 4699937.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        self.assertEqual(widget.selected_elevation_m(), 113.)
        self.assertEqual(view(), moved)
        self.assertIs(canvas.mapTool(), self.pan)

    def test_escape_removes_only_plugin_callouts_including_old_marker_children(self):
        widget = self.open_dialog('free_basin', 'Análisis de cuenca')
        QTest.mouseClick(widget.canvas, Qt.LeftButton, pos=self.chart_position(widget, 81))
        self.map_click(500037.5, 4699912.5)
        self.wait_for(widget, lambda: widget._selection_layer is not None)
        marker = self.fixture.dialogs[-1].course_terrain_widget._marker
        scene = self.canvas.scene()
        elevation = register_overlay(self.canvas, scene.addRect(1, 2, 30, 40))
        profile = QGraphicsRectItem(marker)
        foreign = scene.addRect(0, 0, 20, 20)
        for box in (elevation, profile, foreign):
            QGraphicsSimpleTextItem('Abscisado 1 km', box)
        QTest.keyClick(self.canvas.viewport(), Qt.Key_Escape)
        self.assertTrue(sip.isdeleted(elevation))
        self.assertTrue(sip.isdeleted(profile))
        self.assertIs(marker.scene(), scene)
        self.assertIs(foreign.scene(), scene)
        self.assertEqual(foreign.childItems()[0].text(), 'Abscisado 1 km')

    def test_map_cleanup_preserves_displayed_raster_and_late_task_outputs(self):
        for kind, title in (('rational', 'IC-5.2'), ('caumax_raster', 'SNCZI')):
            with self.subTest(kind=kind):
                widget = self.open_dialog(kind, title)
                dialog = self.fixture.dialogs[-1]
                self.map_click(500087.5, 4699937.5)
                self.wait_for(widget, lambda: widget._selection_layer is not None)
                selected_id = widget._selection_layer.id()
                selected_path = Path(widget._selection_path)
                self.addCleanup(selected_path.unlink, missing_ok=True)
                expected = {selected_path: selected_path.read_bytes()}

                # The worker has saved each file but its GUI callback is still queued.
                def completed_path(product):
                    path = self.fixture.folder / f'{kind}-{product}.tif'
                    expected[path] = self.sources[self.dem]
                    path.write_bytes(expected[path])
                    return path

                geometry, crs = self.analysis.geometry_wkb, self.analysis.crs_wkt
                crops = []
                for crop_kind in ('po', 'pd'):
                    path = completed_path(crop_kind)
                    task = PoClipTask(0, self.dem, geometry, crs, path,
                                      dialog._official_crop_finished, kind=crop_kind)
                    task.selected_period = 100 if crop_kind == 'pd' else None
                    task.result = path
                    setattr(dialog, f'_{crop_kind}_clip_task', task)
                    crops.append(task)
                edit = CropEditTask(self.analysis, SimpleNamespace(kind='po'), {},
                                    completed_path('edited'), None, dialog._crop_edit_finished)
                edit.result = {}
                dialog._clip_edit_task = edit
                soil = SoilClipTask(self.analysis, str(self.dem), dialog._soil_basin_controller.finish,
                                    destination=completed_path('soil'))
                dialog._soil_basin_controller._task = soil
                shade = AltitudeSelectionTask(widget._selection_generation, self.dem, geometry,
                                              crs, 100, 120, widget._selection_finished)
                shade.result = {'path': str(completed_path('shade'))}
                widget._selection_task = shade

                dialog.dispose(preserve_generated_files=True)
                dialog.close()
                for task in (*crops, edit, soil, shade):
                    task.finished(False)

                self.assertIsNone(self.fixture.project.mapLayer(selected_id))
                self.assertIsNone(widget._map_selection.marker)
                self.assertEqual({path: path.read_bytes() for path in expected}, expected)
