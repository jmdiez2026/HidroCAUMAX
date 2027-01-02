"""Real Qt/GDAL rational-basin controls, surface variants and portable state."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QObject, QPoint, Qt, QSize
from qgis.PyQt.QtGui import QFont, QTextDocument
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QFileDialog, QDialog, QMainWindow, QMessageBox, QPushButton
from qgis.core import QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsWkbTypes
from qgis.gui import QgsMapCanvas, QgsRubberBand

from test_flow_quantiles import snapshot as raster_snapshot
from test_rational_basin import rational_fixture, _write
from caumax_consulta import flow_quantiles, rational_basin
from caumax_consulta.basin_dialog import AnalysisTask, BasinDialog, FlowAnimationTask
from caumax_consulta.resolution_controller import ResolutionController, base_variant_key
from caumax_consulta.session_store import load_session, save_session
from caumax_consulta.terrain import analyze_basin


class RationalBasinDialogTests(unittest.TestCase):
    def setUp(self):
        context = rational_fixture()
        self.fixture = f = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        # A genuine 25 m native MDT catches the old implicit 500 m baseline.
        f.transform = (0, 25, 0, 225, 0, -25)
        f.calc.geoTransform = f.transform
        f.calc.pt = QgsPointXY(112.5, 112.5)
        f.calc.area = 49 * 25 ** 2
        f.dialog.txtX.setText(112.5); f.dialog.txtY.setText(112.5)
        _write(f.paths['MDT'], f.calc.mdt, f.transform, f.reference)
        _write(f.paths['FLOWDIRS'], f.calc.dirs, f.transform, f.reference)
        f.analysis = analyze_basin(f.paths['FLOWDIRS'], f.paths['MDT'], 112.5, 112.5)
        geometry = QgsGeometry(); geometry.fromWkb(f.analysis.geometry_wkb)
        f.calc.basinGeometry = geometry.asGeometryCollection()
        f.query = rational_basin.capture_rational_query(f.dialog)
        self.project = QgsProject.instance()
        self.initial_ids = set(self.project.mapLayers())
        self.initial_groups = list(self.project.layerTreeRoot().children())
        self.canvas = QgsMapCanvas(); self.canvas.setDestinationCrs(f.query.crs)
        self.iface = SimpleNamespace(mapCanvas=lambda: self.canvas)
        self.dialogs = []
        self.manager = SimpleNamespace(tasks=[])
        self.manager.addTask = lambda task: self.manager.tasks.append(task)
        self.patchers = [
            patch('caumax_consulta.boundary_layers.storage_directory',
                  return_value=f.folder / 'boundaries'),
            patch('caumax_consulta.basin_dialog.QgsApplication.taskManager', return_value=self.manager),
            patch('caumax_consulta.flow_quantiles.sample_quantiles',
                  side_effect=AssertionError('Rational work must never sample Q rasters')),
            patch('caumax_consulta.flow_quantiles._source_paths',
                  side_effect=AssertionError('Rational work must never discover Q rasters')),
        ]
        values = 10 + np.arange(81, dtype=np.float32).reshape(9, 9) ** 2
        p0 = f.folder / 'p0.tif'; _write(p0, values, f.transform, f.reference)
        rainfall = {}
        for index, period in enumerate((2, 5, 10, 25, 100, 500)):
            path = f.folder / f'pd{period}.tif'
            _write(path, values + index * 20, f.transform, f.reference)
            rainfall[str(period)] = str(path)
        self.sources = dict(p0=str(p0), rainfall=rainfall)
        self.patchers.append(patch('caumax_consulta.basin_hydrology.source_paths', return_value=self.sources))
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.dialog = self.make_dialog()

    def tearDown(self):
        for dialog in self.dialogs:
            if not sip.isdeleted(dialog):
                dialog.dispose(); dialog.close(); dialog.deleteLater()
        self.fixture.app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        self.canvas.setLayers([]); sip.delete(self.canvas)
        for layer_id in set(self.project.mapLayers()) - self.initial_ids:
            self.project.removeMapLayer(layer_id)
        for node in list(self.project.layerTreeRoot().children()):
            if node not in self.initial_groups:
                self.project.layerTreeRoot().removeChildNode(node)

    def make_dialog(self, saved=None, query=None):
        with patch.object(BasinDialog, '_start'), patch.object(BasinDialog, '_setup_resolutions'):
            dialog = BasinDialog(query or self.fixture.query, self.iface, saved_session=saved)
        dialog.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.dialogs.append(dialog)
        if saved is None:
            dialog.analysis = self.fixture.analysis
            dialog._active_resolution_key = '25'
            dialog._display_analysis(); dialog._update_smoothing()
        return dialog

    def test_advanced_morphology_uses_the_same_terrain_in_rational_and_snczi(self):
        query = self.fixture.query
        snapshot = raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            snczi = self.make_dialog(query=replace(
                query, source_kind='caumax_raster', rational_context=None, period=100, flow=40.))
        outputs = []
        self.manager.addTask = lambda task: self.manager.tasks.append(task) or len(self.manager.tasks)
        for dialog in (self.dialog, snczi):
            dialog.show()
            dialog.analysis_tabs.setCurrentIndex(0)
            self.assertTrue(dialog.morphology_button.isEnabled())
            dialog.morphology_button.click()
            explorer = dialog._morphology_dialog
            task = explorer.task
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            self.assertIs(explorer.analysis, dialog.analysis)
            self.assertEqual(explorer.data.area, 49 * 25 ** 2)
            self.assertEqual(explorer.data.connected, explorer.data.area)
            outputs.append(explorer.data.dimensions)
            explorer.close()
        self.assertEqual(outputs[0], outputs[1])

    def publish(self, task):
        success = task.run()
        self.assertTrue(success, task.error + '\n' + task.trace)
        task.finished(success)

    def test_only_central_course_time_offers_its_value_to_rational(self):
        dialog = self.dialog
        measured = dict(area_km2=14.25, tc_h=3.30, tc_10_85_h=2.79)
        dialog.analysis = replace(dialog.analysis, values=dict(dialog.analysis.values, **measured))
        dialog._display_analysis()
        handler = Mock()
        dialog.set_rational_input_handler(handler)
        dialog.show()
        dialog.analysis_tabs.setCurrentIndex(0)
        self.fixture.app.processEvents()
        table = dialog.table
        self.assertEqual([table.item(row, 0).text() for row in range(3)], [
            'Área de la cuenca [km²]', 'Tiempo de concentración (L) [h]',
            'Tiempo de concentración (L10-85) [h]'])
        with patch.object(QMessageBox, 'question', side_effect=[
                QMessageBox.No, QMessageBox.Yes]) as confirm:
            for row in (0, 0, 1, 2, 2, 3):
                item = table.item(row, 1)
                table.scrollToItem(item)
                QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=table.visualItemRect(item).center())
                self.assertTrue(item.isSelected())
        self.assertEqual(confirm.call_count, 2)
        self.assertIn('L10-85', confirm.call_args_list[0].args[2])
        self.assertIn('L10-85', confirm.call_args_list[1].args[2])
        self.assertEqual(handler.call_args_list, [call('tc_10_85_h', measured['tc_10_85_h'])])

    def test_rainfall_queries_use_rational_defaults_and_keep_independent_user_edits(self):
        query = replace(self.fixture.query, period=30.)
        dialog = self.make_dialog(query=query)
        dialog.analysis_tabs.setCurrentIndex(1)
        widget = dialog.basin_hydrology_widget
        self.assertEqual(widget._period_label.text(), 'Consultar T -> Pd-T')
        self.assertEqual(widget._precipitation_label.text(), 'Consultar Pd-T -> T')
        self.assertEqual(widget.period_spin.value(), 30.)
        self.assertIsNone(widget.snapshot()['input_precipitation'])
        self.assertEqual(widget.precipitation_spin.text(), 'Pendiente')
        self.assertIn('Pendiente de P_Tc-T', widget.inverse_label.text())
        dialog.set_rational_precipitation_defaults(30., 52.10)
        self.assertEqual(widget.precipitation_spin.value(), 52.10)
        widget.period_spin.setValue(70.)
        dialog.set_rational_precipitation_defaults(32., 62.50)
        self.assertEqual(widget.period_spin.value(), 70.)
        self.assertEqual(widget.precipitation_spin.value(), 62.50)
        widget.precipitation_spin.setValue(65.)
        dialog.set_rational_precipitation_defaults(40., None)
        self.assertEqual(widget.snapshot()['input_period'], 70.)
        self.assertEqual(widget.snapshot()['input_precipitation'], 65.)

    def test_native_flow_updates_the_current_and_cached_dem_without_reopening(self):
        dialog = self.dialog
        controller = self.controller_with_fine_variant()
        controller.base_query = dialog.query
        native_query = dialog.query
        fine = controller.variants['5']
        dialog.analysis, dialog.query = fine['analysis'], fine['query']
        dialog._native_query = native_query
        dialog._display_analysis()
        dialog._update_smoothing()
        dialog.show()
        dialog.analysis_tabs.setCurrentIndex(0)
        summary_document = QTextDocument()
        summary_document.setHtml(dialog.smoothing_status.text())
        initial_summary = summary_document.toPlainText().splitlines()[0]
        self.assertNotIn('Qp=', initial_summary)
        new_query = rational_basin.rational_query_with_flow(native_query, {'flow': 103.90, 'period': 25})
        number_of_tasks = len(self.manager.tasks)
        with patch.object(dialog, 'reject') as closed:
            dialog.update_rational_query(new_query)
        closed.assert_not_called()
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.analysis_tabs.currentIndex(), 0)
        self.assertIs(dialog.analysis, fine['analysis'])
        self.assertEqual(dialog.query.dem_path, fine['query'].dem_path)
        self.assertEqual((dialog.query.flow, dialog.query.period), (103.90, 25))
        self.assertEqual(controller.base_query.flow, 103.90)
        self.assertTrue(all(variant['query'].flow == 103.90 for variant in controller.variants.values()))
        self.assertEqual(dialog.rational_frequency_widget.frequency.model.accepted_flow, 103.90)
        summary_document.setHtml(dialog.smoothing_status.text())
        self.assertEqual(summary_document.toPlainText().splitlines()[0],
                         initial_summary + ' Para T=25 -> Qp=103,90 m3/s.')
        self.assertEqual(len(self.manager.tasks), number_of_tasks)

    def test_ic52_opens_morphometry_tab_and_highlights_only_accepted_flow_summary(self):
        dialog = self.dialog
        self.assertEqual(dialog.analysis_tabs.currentIndex(), 0)
        self.assertEqual(dialog.analysis_tabs.tabText(0), 'Morfometría')
        query = rational_basin.rational_query_with_flow(dialog.query, {'flow': 21.23, 'period': 35})
        dialog.update_rational_query(query)
        self.assertEqual(dialog.smoothing_status.textFormat(), Qt.RichText)
        document = QTextDocument()
        document.setHtml(dialog.smoothing_status.text())
        text = document.toPlainText()
        self.assertIn('Para T=35 -> Qp=21,23 m3/s', text)
        highlighted = document.find('Para T=35 -> Qp=21,23 m3/s').charFormat()
        self.assertEqual(highlighted.fontWeight(), QFont.Bold)
        self.assertEqual(highlighted.background().color().name(), '#ddfbff')
        ordinary = document.find('A=').charFormat()
        self.assertNotEqual(ordinary.fontWeight(), QFont.Bold)
        self.assertEqual(ordinary.background().style(), Qt.NoBrush)
        self.assertEqual(dialog.analysis_tabs.currentIndex(), 0)

    def test_rational_basin_uses_fixed_shapefile_names(self):
        dialog = self.dialog
        dialog._set_export_enabled(True)
        with patch('caumax_consulta.storage_layout.results_root', return_value=self.fixture.folder), \
                patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')) as chooser:
            dialog.export_closure_button.click()
            dialog.export_button.click()
        folder = self.fixture.folder / 'Capas_Generadas'
        self.assertEqual([Path(call.args[2]) for call in chooser.call_args_list], [
            folder / 'IC-5.2 Método Racional Punto de Cierre.shp',
            folder / 'IC-5.2 Método Racional Divisoria.shp',
        ])

    def fine_variant(self, resolution=5):
        f = self.fixture
        x, y = self.dialog.query.x, self.dialog.query.y
        transform = (x - 4.5 * resolution, resolution, 0, y + 4.5 * resolution, 0, -resolution)
        dem = f.folder / f'dem{resolution}.tif'
        directions = f.folder / f'directions{resolution}.tif'
        _write(dem, f.calc.mdt, transform, f.reference)
        _write(directions, f.calc.dirs, transform, f.reference)
        query = replace(self.dialog.query, dem_path=str(dem), directions_path=str(directions))
        analysis = analyze_basin(directions, dem, query.x, query.y)
        return dict(analysis=analysis, query=query, smoothing_state=None)

    def controller_with_fine_variant(self):
        dialog = self.dialog
        controller = SimpleNamespace(variants={
            '25': dict(analysis=dialog.analysis, query=dialog.query,
                       smoothing_state=dialog.get_smoothing_state()),
            '5': self.fine_variant()},
            options=[dict(key=k, resolution=float(k), available=True) for k in ('25', '5')],
            base_analysis=dialog.analysis, progress=0, busy=False, requested_key=None,
            cancel=lambda: None, dispose=lambda: None)
        dialog._resolution_controller = controller
        return controller

    def linked_native_overlay(self):
        """Real basin preview and native rubber band, without a D8 panel."""
        from caumax_consulta.native_plugin import NativeCaumaxPlugin
        from caumax_consulta.rational_layers_bridge import RationalLayersBridge, _Binding

        controller = self.controller_with_fine_variant()
        f = self.fixture
        x, y = self.dialog.query.x, self.dialog.query.y
        transform = (x - 2250, 500, 0, y + 2250, 0, -500)
        dem, directions = f.folder / 'coarse-overlay-mdt.tif', f.folder / 'coarse-overlay-d8.tif'
        _write(dem, f.calc.mdt, transform, f.reference)
        _write(directions, f.calc.dirs, transform, f.reference)
        query = replace(self.dialog.query, dem_path=str(dem), directions_path=str(directions))
        analysis = analyze_basin(directions, dem, x, y)
        controller.variants['500'] = dict(analysis=analysis, query=query, smoothing_state=None)
        controller.options.insert(0, dict(key='500', resolution=500., available=True))
        native = QDialog()
        native.basinCalc = f.calc
        native.rubberBand = QgsRubberBand(self.canvas, QgsWkbTypes.PolygonGeometry)
        geometry = QgsGeometry()
        geometry.fromWkb(analysis.geometry_wkb)
        native.rubberBand.setToGeometry(geometry, None)
        native.rubberBand.setWidth(6)
        native.rubberBand.show()
        self.addCleanup(lambda: None if sip.isdeleted(native) else sip.delete(native))
        # The production bridge and host are used; only discovery of the
        # unrelated native Qt controls is bypassed for this raster fixture.
        bridge = RationalLayersBridge.__new__(RationalLayersBridge)
        QObject.__init__(bridge, native)
        # This fixture exercises overlay ownership without native input
        # controls; queued P0/morphology calculations are intentionally idle.
        bridge._running = False
        binding = _Binding(native, None, None, None, None, None)
        binding.connections = []
        bridge._bindings = {id(native): binding}
        plugin = NativeCaumaxPlugin.__new__(NativeCaumaxPlugin)
        QObject.__init__(plugin, native)
        plugin._rational_layers = bridge
        self.dialog._active_resolution_key = '500'  # Provisional controller default.
        plugin._link_rational_resolution(native, self.dialog)
        return native, bridge, binding, controller

    def test_real_resolution_preview_hides_native_coarse_overlay_and_restores_on_close(self):
        native, bridge, binding, controller = self.linked_native_overlay()
        original = native.rubberBand
        native_geometry = bytes(original.asGeometry().asWkb())
        self.assertEqual(self.dialog.analysis.cell_width, 25)
        self.assertFalse(original.isVisible())  # Actual 25 m, despite provisional key 500.
        calculator = native.basinCalc
        for key in ('500', '25', '5', '500'):
            with self.subTest(resolution=key):
                variant = controller.variants[key]
                self.dialog._resolution_result(key, variant['analysis'], variant['query'])
                self.dialog.cell_grid_check.setChecked(True)
                self.dialog._preview()
                self.assertFalse(original.isVisible())
                self.assertIs(native.basinCalc, calculator)
                self.assertEqual(bytes(original.asGeometry().asWkb()), native_geometry)
                self.assertTrue(self.dialog._rubber.isVisible())
                self.assertTrue(self.dialog._grid.isVisible())
                expected, _ = self.dialog._geometry(self.dialog._base_geometry_wkb)
                self.assertEqual(bytes(self.dialog._rubber.asGeometry().asWkb()), bytes(expected.asWkb()))
                grid, _ = self.dialog._geometry(self.dialog.analysis.grid_wkb)
                self.assertEqual(bytes(self.dialog._grid.asGeometry().asWkb()), bytes(grid.asWkb()))
        self.dialog.show()
        self.dialog.close()
        self.assertTrue(original.isVisible())
        self.assertIsNone(binding.basin_display_ref)

    def test_hidden_500_group_cannot_restore_native_overlay_from_panel_or_dialog_close(self):
        from caumax_consulta.boundary_layers import OWNER_PROPERTY

        native, bridge, binding, controller = self.linked_native_overlay()
        variant = controller.variants['500']
        self.dialog._resolution_result('500', variant['analysis'], variant['query'])
        tree = self.project.layerTreeRoot()
        group = next(group for group in tree.findGroups(recursive=True)
                     if group.customProperty(OWNER_PROPERTY) == self.dialog._boundary_layers.key)
        layer_ids = set(self.project.mapLayers())
        group.setItemVisibilityChecked(False)
        self.assertFalse(native.rubberBand.isVisible())
        self.assertIsNone(self.dialog._rubber)
        self.assertIsNone(self.dialog._grid)
        bridge.on_basin_refined = None
        bridge._notify_basin_refined(binding, '500', variant['analysis'], variant['query'])
        self.assertFalse(native.rubberBand.isVisible())
        self.assertEqual(set(self.project.mapLayers()), layer_ids)
        self.dialog.show()
        self.dialog.close()
        self.assertFalse(native.rubberBand.isVisible())
        self.assertIsNone(binding.basin_display_ref)

    def test_rational_resolution_context_keeps_coordinates_without_adjustment_notes(self):
        dialog = self.dialog
        diagnostics = dict(dialog.analysis.diagnostics, outlet_snap=dict(
            distance_m=856.81, reference_mismatch_override=True))
        dialog.analysis = replace(dialog.analysis, diagnostics=diagnostics)
        dialog._update_context()

        self.assertIn('Punto de cierre original: X=112,5; Y=112,5', dialog.context_point.text())
        text = dialog.context.text()
        self.assertEqual(text, '')
        self.assertTrue(dialog.context.isHidden())

    def test_longitudinal_profile_links_chart_and_map_and_uses_same_slope_as_table(self):
        dialog = self.dialog
        profile = dialog.course_terrain_widget
        dialog.analysis_tabs.setCurrentIndex(0)
        dialog.show()
        self.canvas.resize(400, 400)
        self.canvas.setExtent(QgsRectangle(0, 0, 225, 225))
        self.canvas.show()
        self.fixture.app.processEvents()
        self.assertTrue(dialog.quantiles_widget.rational_label.isHidden())
        self.assertEqual(profile.limits[:2], (0., profile.rows[-1, 0]))
        self.assertEqual(profile.axis_title, 'Altitud (m)')
        profile.plot.resize(580, 280)
        point = profile.plot.xy(profile.rows[0, 0], profile.heights[0]).toPoint()
        QTest.mouseClick(profile.plot, Qt.LeftButton, pos=point)
        self.assertEqual(profile.selected, 0)
        self.assertIsNotNone(profile._marker)
        self.assertFalse(profile._marker.childItems())
        self.assertIn('Abscisado 0,000 km', profile.details(profile.selected))
        x, y = profile.rows[-1, 1:]
        pixel = self.canvas.getCoordinateTransform().transform(float(x), float(y))
        QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                         pos=QPoint(round(pixel.x()), round(pixel.y())))
        self.assertEqual(profile.selected, len(profile.rows) - 1)

        full_altitude_limits = profile.limits[2:]
        full_length_axis = profile.limits[:2]
        self.assertIn('Longitud total (L)', profile.summary.toolTip())
        self.assertNotIn('Longitud L10-85', profile.summary.toolTip())
        self.assertEqual(profile.central_values.size, 0)
        profile.central_check.click()
        self.assertEqual(profile.limits[:2], full_length_axis)
        self.assertEqual(profile.limits[2:], full_altitude_limits)
        self.assertIn('Longitud L10-85', profile.summary.toolTip())
        self.assertEqual(profile.selected, len(profile.rows) - 1)
        profile.slope_check.click()
        self.assertEqual(profile.axis_title, 'Pendiente (m/m)')
        self.assertTrue(profile.central_check.isChecked())
        self.assertEqual(profile.limits[:2], full_length_axis)
        self.assertAlmostEqual(float(np.mean(profile.slopes[profile.visible])),
                               dialog.analysis.values['main_course_mean_slope'])
        self.assertAlmostEqual(profile.slope_means['main_course_mean_slope_10_85'],
                               dialog.analysis.values['main_course_mean_slope_10_85'])
        self.assertIn('Pendiente media (L10-85)', profile.summary.toolTip())
        full_slope_limits = profile.limits[2:]
        profile.central_check.click()
        self.assertEqual(profile.limits[2:], full_slope_limits)
        self.assertEqual(profile.central_values.size, 0)
        self.assertIn('Pendiente media (L)', profile.summary.toolTip())
        self.assertNotIn('Pendiente media (L10-85)', profile.summary.toolTip())
        labels = [dialog.table.item(row, 0).text() for row in range(dialog.table.rowCount())]
        self.assertIn('Pendiente media curso principal (J) [m/m]', labels)
        self.assertIn('Pendiente media curso principal 10%-85% (J10-85) [m/m]', labels)

    def test_longitudinal_profile_highlights_course_from_outlet_and_clears_both_charts(self):
        from qgis.PyQt.QtGui import QColor
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform
        from caumax_consulta.course_terrain_widget import HIGHLIGHT_COLOR
        from caumax_consulta.hypsometry import curve_chart_rect

        query = self.fixture.query
        snapshot = raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            snzi = self.make_dialog(query=replace(
                query, source_kind='caumax_raster', rational_context=None, period=100, flow=40.))

        def locate_color(profile, station, value, color):
            image = profile.plot.grab().toImage()
            point = (profile.plot.xy(station, value) * image.devicePixelRatio()).toPoint()
            return any(image.pixelColor(point.x() + dx, point.y() + dy) == QColor(color)
                       for dx in (-2, -1, 0, 1, 2) for dy in (-2, -1, 0, 1, 2))

        def select_elevation(curve):
            curve.select_quantile(len(curve.plot_data()['x']) // 2)
            task = curve._selection_task
            self.assertIsNotNone(task)
            self.assertTrue(task.run(), task.error)
            task.finished(True)
            self.assertIsNotNone(curve.selected_elevation_m())
            self.assertIsNotNone(curve._selection_layer)
            return curve._selection_layer.id()

        for dialog in (self.dialog, snzi):
            with self.subTest(source=dialog.query.source_kind):
                dialog.analysis_tabs.setCurrentIndex(0)
                dialog.show()
                self.canvas.resize(400, 400)
                self.canvas.setDestinationCrs(query.crs)
                self.canvas.setExtent(QgsRectangle(0, 0, 225, 225))
                self.canvas.show()
                self.fixture.app.processEvents()
                profile, curve = dialog.course_terrain_widget, dialog.hypsometry_widget
                profile.plot.resize(580, 280)
                curve.canvas.resize(580, 280)
                maps = set(self.project.mapLayers())

                index = len(profile.rows) - 2
                point = profile.plot.xy(profile.rows[index, 0], profile.values[index]).toPoint()
                QTest.mouseClick(profile.plot, Qt.LeftButton, pos=point)
                self.assertEqual(profile.selected, index)
                highlight = profile._highlight
                vertices = highlight.asGeometry().asPolyline()
                self.assertEqual(len(vertices), index + 1)
                for vertex, row in zip(vertices, profile.rows):
                    np.testing.assert_allclose((vertex.x(), vertex.y()), row[1:])
                mid_station = np.mean(profile.rows[:2, 0])
                mid_value = np.mean(profile.values[:2])
                self.assertTrue(locate_color(profile, mid_station, mid_value, HIGHLIGHT_COLOR))
                end_station = np.mean(profile.rows[-2:, 0])
                end_value = np.mean(profile.values[-2:])
                self.assertFalse(locate_color(profile, end_station, end_value, HIGHLIGHT_COLOR))
                QTest.mouseMove(profile.plot, profile.plot.xy(end_station, end_value).toPoint())
                self.assertIs(profile._highlight, highlight)
                self.assertEqual(profile.selected, index)
                self.assertEqual(set(self.project.mapLayers()), maps)

                # Zoom in on the midpoint of a diagonal, outside the tolerance
                # of the individual centres but directly on the course.
                i = len(profile.rows) - 2
                x, y = np.mean(profile.rows[i:, 1:], axis=0)
                self.canvas.setExtent(QgsRectangle(x - 25, y - 25, x + 25, y + 25))
                pixel = self.canvas.getCoordinateTransform().transform(float(x), float(y))
                profile.clear_selection()
                QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                                 pos=QPoint(round(pixel.x()), round(pixel.y())))
                self.assertIn(profile.selected, (i, i + 1))
                self.assertIsNotNone(profile._highlight)
                target_crs = QgsCoordinateReferenceSystem.fromEpsgId(4326)
                self.canvas.setDestinationCrs(target_crs)
                transform = QgsCoordinateTransform(query.crs, target_crs, self.project)
                vertex = profile._highlight.asGeometry().asPolyline()[-1]
                expected = transform.transform(QgsPointXY(*profile.rows[profile.selected, 1:]))
                self.assertLess(vertex.distance(expected), 1e-8)

                profile.central_check.setChecked(True)
                profile.slope_check.setChecked(True)
                curve.opacity_slider.setValue(32)
                chart_point = profile.plot.chart_rect().center().toPoint()
                curve_point = curve_chart_rect(curve.canvas.plot_bounds(),
                                               compact=curve.canvas.compact).center().toPoint()
                for plot, position in ((profile.plot, chart_point), (curve.canvas, curve_point)):
                    shade_id = select_elevation(curve)
                    profile.select(index)
                    self.assertIsNotNone(profile._highlight)
                    QTest.mouseDClick(plot, Qt.LeftButton, pos=position)
                    self.assertIsNone(profile.selected)
                    self.assertIsNone(profile._marker)
                    self.assertIsNone(profile._highlight)
                    self.assertIsNone(curve.selected_elevation_m())
                    self.assertIsNone(self.project.mapLayer(shade_id))
                    self.assertEqual(curve.opacity_slider.value(), 32)
                    self.assertTrue(profile.central_check.isChecked())
                    self.assertTrue(profile.slope_check.isChecked())
                profile.select(index)
                dialog._clear_local_delineation()
                self.assertIsNone(profile.selected)
                self.assertIsNone(profile._highlight)
                dialog.hide()

    def test_flow_animation_uses_the_selected_elevation_in_both_basin_dialogs(self):
        from qgis.PyQt.QtGui import QFont, QFontDatabase

        font = None
        native_font = Path('C:/Windows/Fonts/segoeui.ttf')
        if native_font.is_file():
            font_id = QFontDatabase.addApplicationFont(str(native_font))
            if font_id >= 0:
                self.addCleanup(QFontDatabase.removeApplicationFont, font_id)
                font = QFont('Segoe UI', 9)
        query = self.fixture.query
        snapshot = raster_snapshot()
        snapshot['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=snapshot):
            snzi = self.make_dialog(query=replace(
                query, source_kind='caumax_raster', rational_context=None, flow=10, period=5))

        for dialog in (self.dialog, snzi):
            with self.subTest(source=dialog.query.source_kind):
                if font is not None:
                    dialog.setFont(font)
                dialog._initial_placement_done = True
                dialog.resize(780, 700)
                dialog.show()
                QTest.qWait(120)
                dialog._fit_rows()
                self.fixture.app.processEvents()
                button = dialog.flow_animation_button
                self.assertEqual(button.text(), 'Flujo D8')
                self.assertFalse(button.icon().isNull())
                self.assertIn('#62368F', button.styleSheet())
                self.assertTrue(button.isEnabled())
                layout = dialog._resolution_actions_layout
                clear = dialog.clear_delineation_button
                self.assertEqual(layout.getItemPosition(layout.indexOf(button))[0],
                                 layout.getItemPosition(layout.indexOf(clear))[0])
                self.assertGreater(button.geometry().left(), clear.geometry().right())
                self.assertLessEqual(abs(button.geometry().right() - layout.contentsRect().right()), 1)

                curve = dialog.hypsometry_widget
                elevations = dialog.analysis.diagnostics['hypsometric_curve']['elevation_m']
                index = len(elevations) // 2
                curve.select_quantile(index)
                ids = set(self.project.mapLayers())
                button.click()
                task = self.manager.tasks[-1]
                self.assertIsInstance(task, FlowAnimationTask)
                self.assertEqual(task.max_elevation_m, elevations[index])
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                playback = dialog._flow_animation
                self.assertIsNotNone(playback)
                self.assertFalse(playback.isModal())
                self.assertEqual(playback.speed_value_label.text(), '0,13×')
                self.assertTrue(playback.settings_panel.isVisible())
                self.assertEqual(playback.arrow_style_combo.currentData(), 'arrow')
                self.assertEqual(playback.density_spin.value(), 100)
                self.assertEqual(playback.arrow_size_spin.value(), 130)
                self.assertAlmostEqual(playback.start_slow_spin.value(), 1.8)
                self.assertTrue(playback.outline_check.isChecked())
                self.assertFalse(playback.auto_settings_check.isChecked())
                self.assertFalse(playback.color_by_concentration_check.isChecked())
                self.assertFalse(playback.relief_check.isChecked())
                QTest.qWait(120)
                self.assertEqual(playback.progress_slider.value(), 0)
                self.assertEqual(playback._progress, 0)
                self.assertEqual(playback.play_button.text(), 'Reproducir')
                self.assertFalse(playback._timer.isActive())
                playback.play_button.click()
                self.assertTrue(playback._timer.isActive())
                QTest.qWait(120)
                self.assertGreater(playback._progress, 0)
                self.assertEqual(set(self.project.mapLayers()), ids)

                curve.restore_selection_state()
                self.assertIsNone(dialog._flow_animation)
                button.click()
                pending = self.manager.tasks[-1]
                self.assertIsNone(pending.max_elevation_m)
                dialog._clear_local_delineation()
                self.assertTrue(pending.isCanceled())
                self.assertFalse(button.isEnabled())

    def test_longitudinal_axes_use_exact_extremes_and_readable_ticks(self):
        from qgis.PyQt.QtCore import QRectF
        from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QFontMetrics
        from caumax_consulta.course_terrain_widget import CENTRAL_COLOR, ENDPOINT_COLOR, FULL_COLOR

        dialog = self.dialog
        dialog.analysis_tabs.setCurrentIndex(0)
        dialog.show()
        self.fixture.app.processEvents()
        profile = dialog.course_terrain_widget
        native_font = Path('C:/Windows/Fonts/segoeui.ttf')
        if native_font.is_file():
            font_id = QFontDatabase.addApplicationFont(str(native_font))
            if font_id >= 0:
                self.addCleanup(QFontDatabase.removeApplicationFont, font_id)
                profile.header.setFont(QFont('Segoe UI', 9))
        # Use a course that spans enough kilometres to exercise integer ticks.
        stations = np.linspace(0, 15.9, 17)
        profile.rows = np.column_stack((stations, stations * 1000, np.zeros(len(stations))))
        heights = 857.8 + 503.8 * (stations / stations[-1]) ** 1.5
        profile._set_heights(heights)
        for width in (320, 420, 710, 320):
            with self.subTest(width=width):
                profile.slope_check.setChecked(False)
                profile.central_check.setChecked(False)
                profile.plot.resize(width, 280)
                profile.plot.layout().activate()
                box = profile.plot.chart_rect()
                checks = (profile.central_check, profile.slope_check)
                self.assertEqual([check.text() for check in profile.plot.findChildren(type(checks[0]))],
                                 ['L10-85', 'Pendiente'])
                self.assertTrue(all(check.parentWidget() is profile.header and check.isVisible()
                                    for check in checks))
                self.assertTrue(all(0 <= check.geometry().top()
                                    and check.mapTo(profile.plot, check.rect().bottomLeft()).y() < box.top()
                                    for check in checks))
                self.assertFalse(profile.summary.geometry().intersects(profile.central_check.geometry()))
                button = profile.export.button
                self.assertIs(button.parentWidget(), profile.header)
                self.assertLess(profile.slope_check.geometry().right(), button.x())
                self.assertLessEqual(abs(button.geometry().center().y()
                                         - profile.slope_check.geometry().center().y()), 1)
                self.assertLessEqual(button.geometry().right(), profile.header.rect().right())
                horizontal = list(profile.plot.horizontal_ticks(box))
                vertical = list(profile.plot.vertical_ticks())
                self.assertTrue(horizontal and vertical)
                self.assertTrue(all(value == int(value) for value in horizontal + vertical[1:-1]))
                self.assertEqual((vertical[0], vertical[-1]), (heights[0], heights[-1]))
                self.assertGreater(len(vertical), 5, (vertical, box))
                if width == 710:
                    self.assertGreater(len(horizontal), 6)
                for slope in (False, True):
                    profile.slope_check.setChecked(slope)
                    profile.central_check.setChecked(True)
                    profile.plot.layout().activate()
                    self.assertGreaterEqual(profile.summary.width(), profile.summary.sizeHint().width())
                    self.assertIn('Cota del cierre (0 km) · 857,80 m', profile.summary.toolTip())
                    self.assertIn('857,80 m', profile.closure_label.text())
                    self.assertFalse(profile.closure_label.geometry().intersects(button.geometry()))
                    self.assertLess(profile.closure_label.mapTo(profile.plot, profile.closure_label.rect().bottomLeft()).y(),
                                    profile.plot.chart_rect().top())
                    # Platform font metrics can leave about 60 px for the narrow plot.
                    self.assertGreaterEqual(len(profile.plot.vertical_ticks()), 6, (
                        slope, profile.plot.size(), profile.plot.chart_rect(), profile.plot.fontMetrics().height(),
                        profile.header.size(), profile.header.layout().minimumSize(),
                    ))
                    plot = profile.plot
                    bounds = tuple(float(function(profile.values)) for function in (np.nanmin, np.nanmax))
                    self.assertEqual(profile.limits, (0., stations[-1], *bounds))
                    self.assertEqual(profile._export_dataset()[2][0].y_range, bounds)
                    chart = plot.chart_rect()
                    self.assertAlmostEqual(plot.xy(0., bounds[0], chart).y(), chart.bottom())
                    self.assertAlmostEqual(plot.xy(0., bounds[1], chart).y(), chart.top())
                    for value in bounds:
                        label = plot._vertical_label(value, slope, bounds)
                        self.assertLessEqual(len(label.partition(',')[2]), 4 if slope else 2)
                        self.assertAlmostEqual(float(label.replace(',', '.')), value, places=4 if slope else 2)
                    label_spacing = QFontMetrics(plot._axis_font()).height() + 1
                    roomy_height = max(220, 12 * label_spacing)
                    for chart_height in (79, 95, 200, roomy_height):
                        chart = QRectF(plot.chart_rect())
                        chart.setHeight(chart_height)
                        ticks = plot.vertical_ticks(chart)
                        labels = plot.vertical_tick_labels(chart, ticks)
                        self.assertGreaterEqual(len(ticks), 7)
                        self.assertEqual((ticks[0], ticks[-1]), bounds)
                        self.assertEqual((labels[0], labels[-1]), bounds)
                        positions = np.array([plot.xy(0., value, chart).y() for value in labels])
                        self.assertTrue(np.all(-np.diff(positions) >= label_spacing - 1e-9))
                        if chart_height == 79:
                            self.assertLess(len(labels), len(ticks))
                        else:
                            marked = np.array([plot.xy(0., value, chart).y() for value in ticks])
                            if chart_height == roomy_height or np.all(-np.diff(marked) >= label_spacing - 1e-9):
                                self.assertEqual(list(labels), list(ticks))
                    self.assertFalse(profile.summary.geometry().intersects(button.geometry()))
                    self.assertLess(profile.summary.mapTo(profile.plot, profile.summary.rect().bottomLeft()).y(),
                                    profile.plot.chart_rect().top())
                    self.assertEqual(box.left(), profile.plot.chart_rect().left())
                    self.assertEqual(box.right(), profile.plot.chart_rect().right())
                    self.assertEqual(horizontal, list(profile.plot.horizontal_ticks()))
                    endpoints = (stations[-1] * .10, stations[-1] * .85)
                    np.testing.assert_allclose(profile.central_stations[[0, -1]], endpoints)
                    np.testing.assert_allclose(profile.central_values[[0, -1]],
                                               np.interp(endpoints, stations, profile.values))
                    image = profile.plot.grab().toImage()
                    def check_color(station, target, tolerance=0):
                        value = np.interp(station, stations, profile.values)
                        point = (profile.plot.xy(station, value) * image.devicePixelRatio()).toPoint()
                        target = QColor(target)
                        colors = (image.pixelColor(point.x() + dx, point.y() + dy)
                                  for dx in (-1, 0, 1) for dy in (-1, 0, 1))
                        difference = min(abs(color.red() - target.red()) +
                                         abs(color.green() - target.green()) +
                                         abs(color.blue() - target.blue()) for color in colors)
                        self.assertLessEqual(difference, tolerance, (
                            slope, station, point, image.size(), profile.plot.size(), profile.plot.chart_rect()))
                    check_color(stations[-1] * .04, FULL_COLOR, 70)
                    check_color(stations[-1] * .5, CENTRAL_COLOR)
                    for endpoint in endpoints:
                        check_color(endpoint, ENDPOINT_COLOR)
                    profile.central_check.setChecked(False)
                profile.slope_check.setChecked(False)

        # A clipped segment may begin in a NoData gap without losing the full axis.
        heights[1:4] = np.nan
        profile._set_heights(heights)
        profile.central_check.setChecked(True)
        self.assertTrue(np.isnan(profile.central_values[0]))
        self.assertEqual(profile.limits, (0., stations[-1], np.nanmin(heights), np.nanmax(heights)))

    def test_flat_longitudinal_profile_shows_only_its_real_value(self):
        profile = self.dialog.course_terrain_widget
        stations = np.linspace(0, 3., 7)
        profile.rows = np.column_stack((stations, stations * 1000, np.zeros(len(stations))))
        profile._set_heights(np.full(len(stations), 821.123456))
        profile.central_check.setChecked(True)
        for slope, expected in ((False, 821.123456), (True, 0.)):
            with self.subTest(slope=slope):
                profile.slope_check.setChecked(slope)
                chart = profile.plot.chart_rect()
                self.assertEqual(profile.limits, (0., 3., expected, expected))
                self.assertEqual(list(profile.plot.vertical_ticks(chart)), [expected])
                self.assertEqual(profile.plot.xy(1.5, expected, chart).y(), chart.center().y())
                self.assertIsNone(profile._export_dataset()[2][0].y_range)
                self.assertFalse(profile.plot.grab().isNull())

        # Distinct values close enough for a conventional tolerance still have two ends.
        lower = 821.123456
        upper = np.nextafter(lower, np.inf)
        profile.slope_check.setChecked(False)
        profile._set_heights(np.array([lower] * 6 + [upper]))
        self.assertEqual(profile.limits[2:], (lower, upper))
        self.assertEqual(list(profile.plot.vertical_ticks()), [lower, upper])
        labels = [profile.plot._vertical_label(value, False, (lower, upper)) for value in (lower, upper)]
        self.assertNotEqual(*labels)
        slopes = (-0.00001, 0.00001)
        self.assertEqual([profile.plot._vertical_label(value, True, slopes) for value in slopes],
                         ['-0,00001', '0,00001'])

    def test_three_chart_buttons_export_the_visible_modes_as_linked_workbooks(self):
        import xml.etree.ElementTree as ET
        from zipfile import ZipFile
        from test_basin_hydrology_widget import result

        dialog = self.dialog
        profile = dialog.course_terrain_widget
        profile.central_check.setChecked(True)
        profile.slope_check.setChecked(True)
        hypsometry = dialog.hypsometry_widget
        hypsometry.set_dimensionless(True)
        hydrology = dialog.basin_hydrology_widget
        hydrology.set_result('rainfall', {str(period): result(29 + index * 6, area=dialog.analysis.area_m2)
                                          for index, period in enumerate((2, 5, 10, 25, 100, 500))})
        dialog.show()
        self.fixture.app.processEvents()
        for control, name, charts, expected_header in (
                (hypsometry.export, 'Hipsometría', 1, 'Área relativa (a/A)'),
                (profile.export, 'Perfil', 1, 'Pendiente (m/m)'),
                (hydrology.precipitation_export, 'Pd-T', 2, 'Pd media (mm)')):
            with self.subTest(name=name):
                dialog.analysis_tabs.setCurrentIndex(1 if name == 'Pd-T' else 0)
                self.fixture.app.processEvents()
                button = control.button
                self.assertEqual(button.text(), 'Exportar XLS')
                self.assertTrue(button.isEnabled())
                if control is hydrology.precipitation_export:
                    self.assertLess(button.geometry().bottom(), hydrology.plots.y())
                path = self.fixture.folder / (name + '.xlsx')
                with patch('caumax_consulta.chart_export.QFileDialog.getSaveFileName',
                           return_value=(str(path), 'Libro de Excel (*.xlsx)')), \
                        patch.object(self.manager, 'addTask', return_value=1) as submit:
                    button.click()
                task = submit.call_args.args[0]
                self.assertFalse(button.isEnabled())
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.assertTrue(button.isEnabled())
                with ZipFile(path) as workbook:
                    sheet = ET.fromstring(workbook.read('xl/worksheets/sheet1.xml'))
                    self.assertIn(expected_header, [node.text for node in sheet.findall('.//{*}t')])
                    names = [name for name in workbook.namelist() if name.startswith('xl/charts/chart')]
                    self.assertEqual(len(names), charts)
                    for part in names:
                        chart = ET.fromstring(workbook.read(part))
                        formulas = chart.findall('.//{*}ser//{*}f')
                        self.assertTrue(formulas)
                        self.assertTrue(all(node.text.startswith('Datos!$') for node in formulas))
                        if control is profile.export:
                            lines = chart.findall('.//{*}ser/{*}spPr/{*}ln')
                            self.assertEqual(len(lines), 3)
                            self.assertGreater(int(lines[0].get('w')), 0)
                            self.assertEqual(lines[0].get('w'), lines[1].get('w'))
                            marker = chart.find('.//{*}ser/{*}marker/{*}spPr/{*}solidFill/{*}srgbClr')
                            self.assertEqual(marker.get('val').lower(), 'ffdb4d')

    def test_rational_window_resizes_and_keeps_actions_and_user_geometry(self):
        from qgis.PyQt.QtGui import QFont, QFontDatabase
        from caumax_consulta.basin_hydrology import basin_raster_mean

        dialog = self.dialog
        # Some Windows Qt offscreen runs expose no system fonts. Measure the
        # same legible sizes as QGIS instead of fallback box glyphs.
        if not QFontDatabase().families():
            native_font = Path('C:/Windows/Fonts/segoeui.ttf')
            if native_font.is_file():
                font_id = QFontDatabase.addApplicationFont(str(native_font))
                if font_id >= 0:
                    self.addCleanup(QFontDatabase.removeApplicationFont, font_id)
                    app = self.fixture.app
                    self.addCleanup(app.setFont, app.font())
                    app.setFont(QFont('Segoe UI', 9))
                    dialog = self.make_dialog()
        self.assertEqual(dialog.cell_grid_check.text(), 'Ver Malla')
        self.assertTrue(dialog.windowFlags() & Qt.WindowMaximizeButtonHint)
        host = QMainWindow()
        host.setAttribute(Qt.WA_DontShowOnScreen)
        host.setGeometry(10, 10, 780, 560)
        self.addCleanup(host.close)
        dialog._qgis_window = host
        host.installEventFilter(dialog)
        host.show()
        dialog.show()
        QTest.qWait(20)
        self.assertTrue(dialog._initial_placement_done)
        options = [dict(key=key, resolution=float(key), available=key in ('500', '25', '5'))
                   for key in ('500', '25', '5', '2', '0.5')]
        dialog._resolution_options(options)
        dialog._resolution_options(options)
        self.assertEqual(tuple(dialog.resolution_checkboxes), ('500', '25', '5', '2'))
        self.assertFalse(any('Aplicar' in button.text()
                             for button in dialog.resolution_group.findChildren(QPushButton)))
        resolution_controls = (dialog.cell_grid_check, *dialog.resolution_checkboxes.values())
        buttons = dialog._resolution_action_buttons
        self.assertEqual(tuple(button.text() for button in buttons),
                         ('Vista 3D', 'Nuevo punto', 'Ajuste de punto', 'Borrar'))
        self.assertIs(buttons[0], dialog.view3d_button)
        self.assertIs(dialog.view3d_button.parentWidget(), dialog.resolution_group)
        self.assertIsNone(dialog.morphology_group.findChild(QPushButton, 'HidroCAUMAXVista3D'))
        controls = buttons
        footer = (dialog.save_project_button, dialog.open_project_button,
                  dialog.report_button, dialog.close_button)
        body = dialog.body_scroll.widget()
        self.assertIs(dialog.morphology_group, dialog.table)
        self.assertIs(dialog.table.parentWidget(), body)
        self.assertEqual(body.layout().indexOf(dialog.morphology_button), 0)
        self.assertEqual(body.layout().indexOf(dialog.table), 1)
        self.assertLessEqual(body.layout().contentsMargins().top(), 2)
        self.assertLessEqual(body.layout().spacing(), 4)
        viewport = dialog.body_scroll.viewport()
        hydrology = dialog.basin_hydrology_widget
        hydrology.set_result('both', {
            'p0': basin_raster_mean(dialog.analysis, self.sources['p0'], statistics=True),
            'rainfall': {period: basin_raster_mean(dialog.analysis, path, statistics=True, profile=True)
                         for period, path in self.sources['rainfall'].items()},
        })
        # A fresh basin deliberately has no active P₀ toolbar until a source is chosen.
        hydrology.set_po_source('adr100')
        prefix = 'po' if hydrology.selected_po_source() == 'adr100' else 'po_miteco'
        crop_controls = (*(getattr(hydrology, prefix + '_' + suffix)
                           for suffix in ('clip_button', 'ramp_button', 'export_button', 'edit_button')),
                         hydrology.pd_clip_button, hydrology.pd_period_combo,
                         hydrology.pd_ramp_button, hydrology.pd_export_button,
                         hydrology.pd_edit_button)

        def assert_contained(control):
            name = control.objectName() or type(control).__name__
            self.assertTrue(control.isVisible(), name)
            box = control.geometry()
            parent = control.parentWidget().rect()
            self.assertGreaterEqual(box.left(), parent.left(), name)
            self.assertLessEqual(box.right(), parent.right(), name)

        for width, height in ((650, 825), (430, 600), (380, 600), (520, 600), (900, 700)):
            with self.subTest(width=width, height=height):
                dialog.resize(width, height)
                dialog.analysis_tabs.setCurrentIndex(0)
                QTest.qWait(110)
                dialog._fit_rows()
                hypsometry = dialog.hypsometry_widget
                slider, check, button = (hypsometry.opacity_slider, hypsometry.dimensionless_check,
                                         hypsometry.export.button)
                self.assertIs(button.parentWidget(), hypsometry.canvas)
                self.assertLess(slider.geometry().right(), check.x())
                self.assertLess(check.geometry().right(), button.x())
                self.assertLessEqual(abs(button.geometry().center().y()
                                         - check.geometry().center().y()), 1)
                self.assertLessEqual(button.geometry().right(), hypsometry.canvas.rect().right())
                QTest.qWait(20)
                self.assertEqual(dialog.size(), QSize(width, height))
                self.assertEqual(body.width(), viewport.width())
                self.assertFalse(dialog.body_scroll.horizontalScrollBar().isVisible())
                self.assertEqual(dialog.body_scroll.horizontalScrollBar().maximum(), 0)
                self.assertGreater(dialog.body_scroll.verticalScrollBar().maximum(), 0)
                for control in (*controls, *resolution_controls, *dialog._smoothing_controls):
                    assert_contained(control)
                    self.assertGreaterEqual(control.width(), control.minimumSizeHint().width(),
                                            getattr(control, 'text', lambda: '')())
                for item_index in range(body.layout().count()):
                    section = body.layout().itemAt(item_index).widget()
                    if section is not None and section.isVisible():
                        assert_contained(section)
                assert_contained(dialog.hypsometry_widget.canvas)
                assert_contained(dialog.course_terrain_widget.plot)
                dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(3))
                QTest.qWait(20)
                for section in (hydrology.p0_group, hydrology.p0_label,
                                hydrology.p0_statistics_label, *crop_controls[:4]):
                    assert_contained(section)
                dialog.analysis_tabs.setCurrentIndex(1)
                QTest.qWait(20)
                for section in (hydrology.rainfall_group, *crop_controls[4:],
                                hydrology.rainfall_table, hydrology.period_spin,
                                hydrology.precipitation_spin,
                                hydrology.forward_label, hydrology.inverse_label,
                                hydrology.plots):
                    assert_contained(section)
                self.assertEqual(hydrology.rainfall_table.horizontalScrollBar().maximum(), 0)
                option_layout = dialog._resolution_checks_layout
                option_positions = [option_layout.getItemPosition(option_layout.indexOf(control))[:2]
                                    for control in resolution_controls]
                self.assertEqual(option_positions, sorted(set(option_positions)))
                self.assertEqual(len({control.height() for control in (*controls, dialog.flow_animation_button)}), 1)
                action_layout = dialog._resolution_actions_layout
                positions = [action_layout.getItemPosition(action_layout.indexOf(control))[:2]
                             for control in controls]
                self.assertEqual(positions, sorted(set(positions)))
                if width >= 650:
                    self.assertEqual(option_positions, [(0, column) for column in range(5)])
                    self.assertEqual(positions, [(0, column) for column in range(len(buttons))])
                for first, second, first_pos, second_pos in zip(
                        controls, controls[1:], positions, positions[1:]):
                    if first_pos[0] == second_pos[0]:
                        self.assertLess(first.geometry().right(), second.x())
                        self.assertLessEqual(abs(first.geometry().center().y()
                                                 - second.geometry().center().y()), 1)
                    else:
                        self.assertLess(first.geometry().bottom(), second.y())
                dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(5))
                QTest.qWait(20)
                footer_group = dialog.report_button.parentWidget()
                assert_contained(footer_group)
                self.assertTrue(dialog.rect().contains(footer_group.geometry()))
                self.assertLess(dialog.body_scroll.geometry().bottom(), footer_group.y())
                footer_layout = footer_group.layout()
                footer_widgets = (dialog.project_save_row, *footer[1:3], dialog.close_button.parentWidget())
                footer_positions = [
                    footer_layout.getItemPosition(footer_layout.indexOf(control))[:2]
                    for control in footer_widgets
                ]
                self.assertEqual(footer_positions, sorted(set(footer_positions)))
                positions = [control.mapTo(footer_group, control.rect().center())
                             for control in footer]
                for control in footer:
                    self.assertTrue(footer_group.rect().contains(
                        control.mapTo(footer_group, control.rect().bottomRight())))
                # Manejo Proyecto shares the save row; narrow layouts may wrap.
                if width >= 900:
                    self.assertEqual({row for row, _ in footer_positions}, {0})
                    self.assertLessEqual(max(pos.y() for pos in positions)
                                         - min(pos.y() for pos in positions), 1)
                    self.assertEqual([pos.x() for pos in positions],
                                     sorted({pos.x() for pos in positions}))
        user_geometry = dialog.geometry()
        host.setGeometry(30, 40, 740, 530)
        dialog._resolution_status('Prueba tras actualizar la cuenca.')
        QTest.qWait(100)
        self.assertEqual(dialog.geometry(), user_geometry)

    def test_report_buttons_order_and_consulta_names(self):
        """Keep save/open consultation before PDF; Cerrar stays on the right."""
        from qgis.PyQt.QtWidgets import QDialogButtonBox

        dialog = self.dialog
        dialog.show()
        self.fixture.app.processEvents()
        controls = dialog._analysis_report_group.layout()
        self.assertEqual(dialog.save_project_button.text(), 'Guardar')
        self.assertEqual(dialog.open_project_button.text(), 'Abrir')
        self.assertEqual(dialog.report_button.text(), 'Informe (PDF)')
        self.assertIs(controls.itemAt(0).widget(), dialog.project_save_row)
        self.assertIs(dialog.project_save_row.layout().itemAt(0).widget(), dialog.project_management_label)
        self.assertIs(dialog.project_save_row.layout().itemAt(1).widget(), dialog.save_project_button)
        self.assertIs(controls.itemAt(1).widget(), dialog.open_project_button)
        self.assertIs(controls.itemAt(2).widget(), dialog.report_button)
        closing_group = controls.itemAt(controls.count() - 1).widget()
        self.assertIsInstance(closing_group, QDialogButtonBox)
        self.assertIs(dialog.close_button.parentWidget(), closing_group)
        # Confirm the chosen vector assets are available and Qt can render them.
        icon_folder = Path(__file__).resolve().parents[1] / 'src' / 'caumax_consulta' / 'assets'
        for button, icon_filename in (
                (dialog.save_project_button, 'guardar_consulta_modelo3.svg'),
                (dialog.open_project_button, 'abrir_consulta_modelo2.svg'),
                (dialog.report_button, 'informe_pdf_modelo1.svg')):
            self.assertTrue((icon_folder / icon_filename).is_file())
            self.assertEqual(button.iconSize(), QSize(16, 16))
            self.assertFalse(button.icon().isNull())
            self.assertFalse(button.icon().pixmap(QSize(16, 16)).isNull())
        self.assertTrue(dialog.close_button.icon().isNull())
        # Compare with native, unmodified QGIS button hints to verify that all
        # four actions are scaled independently (including the red Cerrar).
        from qgis.PyQt.QtWidgets import QPushButton
        for button in (dialog.save_project_button, dialog.open_project_button,
                       dialog.report_button, dialog.close_button):
            native = QPushButton(button.text(), button.parentWidget())
            native.setFont(button.font())
            native.setIcon(button.icon())
            native.setIconSize(button.iconSize())
            native.ensurePolished()
            expected = max(1, round(round(native.sizeHint().height() * .90) * .80))
            # Qt 5 may adjust the effective native hint after the dialog is polished.
            # The compact target remains within 4 physical pixels.
            self.assertLessEqual(abs(button.height() - expected), 4)
            self.assertLessEqual(abs(button.maximumHeight() - expected), 4)
            self.assertLessEqual(button.minimumHeight(), button.maximumHeight())
            native.deleteLater()

    def test_po_exports_use_fixed_name_in_both_dialogs_and_preserve_bytes(self):
        import hashlib
        from caumax_consulta.basin_hydrology import basin_fingerprint

        baseline_layers = set(self.project.mapLayers())
        dialog = self.dialog
        widget = dialog.basin_hydrology_widget
        widget.set_po_source('adr100')
        original = Path(self.sources['p0'])
        expected_sha = hashlib.sha256(original.read_bytes()).hexdigest()
        cases = ((dialog.query, 'PoRecortes'),
                 (SimpleNamespace(source_kind='caumax_raster'), 'Capas_Generadas'))
        for query, folder in cases:
            with self.subTest(folder=folder):
                with (
                    patch.object(dialog, 'query', query),
                    patch.object(dialog, '_po_clip_path', original),
                    patch.object(dialog, '_po_clip_fingerprint', basin_fingerprint(dialog.analysis)),
                    patch.object(dialog, '_po_clip_source', str(original)),
                    patch.object(dialog, '_crop_record', return_value={'source_path': str(original)}),
                    patch.object(dialog.iface, 'messageBar', create=True),
                    patch.object(widget, '_busy', False),
                    patch('caumax_consulta.storage_layout.results_root',
                          return_value=self.fixture.folder),
                    patch.object(QFileDialog, 'getSaveFileName',
                                 side_effect=lambda *args: (args[2], args[3])) as chooser,
                    patch.object(QMessageBox, 'warning') as warning,
                ):
                    widget.set_clip_export_available(True)
                    widget.po_export_button.click()
                warning.assert_not_called()
                chooser.assert_called_once()
                output = self.fixture.folder / folder / 'Umbral Escorrentia Po.tif'
                self.assertEqual(Path(chooser.call_args.args[2]), output)
                self.assertEqual(chooser.call_args.args[3], 'GeoTIFF (*.tif)')
                self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), expected_sha)
        self.assertEqual(set(self.project.mapLayers()), baseline_layers)

    def test_pd_exports_use_selected_period_in_both_dialogs_and_preserve_bytes(self):
        import hashlib
        from caumax_consulta.basin_hydrology import basin_fingerprint
        from caumax_consulta.po_clip import export_pd_clip, suggested_pd_export_filename

        self.assertEqual(suggested_pd_export_filename(50), 'Pd-T50.tif')
        baseline_layers = set(self.project.mapLayers())
        dialog = self.dialog
        widget = dialog.basin_hydrology_widget
        cases = ((dialog.query, 100, 'PdRecortes'),
                 (SimpleNamespace(source_kind='caumax_raster'), 25, 'Capas_Generadas'))
        for query, period, folder in cases:
            with self.subTest(period=period, folder=folder):
                widget.pd_period_combo.setCurrentIndex(widget.pd_period_combo.findData(period))
                source = self.sources['rainfall'][str(period)]
                with (
                    patch.object(dialog, 'query', query),
                    patch.object(dialog, '_pd_clip_path', Path(source)),
                    patch.object(dialog, '_pd_clip_period', period),
                    patch.object(dialog, '_pd_clip_source', source),
                    patch.object(dialog, '_pd_clip_fingerprint', basin_fingerprint(dialog.analysis)),
                    patch.object(widget, '_busy', False),
                    patch.object(widget, 'snapshot', return_value={
                        'rainfall_results': {str(period): {'source_path': source}}}),
                    patch('caumax_consulta.storage_layout.results_root',
                          return_value=self.fixture.folder),
                    patch.object(QFileDialog, 'getSaveFileName', return_value=('', '')) as chooser,
                ):
                    widget.set_pd_clip_export_available(True, period)
                    widget.pd_export_button.click()
                chooser.assert_called_once()
                self.assertEqual(Path(chooser.call_args.args[2]), self.fixture.folder / folder /
                                 f'Pd-T{period}.tif')
                self.assertEqual(chooser.call_args.args[3], 'GeoTIFF (*.tif)')

        original = Path(self.sources['rainfall']['100'])
        expected_hash = hashlib.sha256(original.read_bytes()).hexdigest()
        exported = self.fixture.folder / 'Pd-T100.tif'
        self.assertEqual(export_pd_clip(original, exported), exported)
        self.assertEqual(hashlib.sha256(exported.read_bytes()).hexdigest(),
                         expected_hash)
        with self.assertRaisesRegex(ValueError, 'existe'):
            export_pd_clip(original, exported)
        self.assertEqual(set(self.project.mapLayers()), baseline_layers)

    def test_guardar_aplicacion_proposes_ic52_portable_project_and_abrir_uses_same_directory(self):
        from caumax_consulta.consultation_paths import (
            CONSULTATION_FILTER, OPEN_PROJECT_FILTER, application_directory, default_application_path)
        dialog = self.dialog
        profile = self.fixture.folder / 'QGIS3' / 'profiles' / 'default'
        root = profile / 'HidroCAUMAX'
        old = root / 'Proyectos'
        old.mkdir(parents=True, exist_ok=True)
        old_file = old / 'aplicacion-anterior.json'
        old_file.write_text('{"schema":"legacy"}', encoding='utf-8')
        computed = SimpleNamespace(outlet_x=347325.23, outlet_y=4682199.84)
        proposed = default_application_path(computed, profile_root=profile)
        new_folder = root / 'IC-5.2 Aplicaciones'
        self.assertEqual(proposed, new_folder /
            'IC-5.2 Método Racional_X347325_Y4682200.hidrocuenca')
        self.assertFalse(old.exists())
        self.assertEqual((new_folder / old_file.name).read_text(encoding='utf-8'),
                         '{"schema":"legacy"}')
        self.assertEqual(application_directory(profile_root=profile), new_folder)
        with patch('caumax_consulta.basin_dialog.default_application_path',
                   return_value=proposed) as proposed_fn, \
             patch('caumax_consulta.basin_dialog.QFileDialog.getSaveFileName',
                   return_value=('', '')) as chooser:
            dialog._choose_save_project()
        proposed_fn.assert_called_once_with(dialog.analysis)
        chooser.assert_called_once_with(
            dialog, 'Guardar Aplicación', str(proposed), CONSULTATION_FILTER)
        with patch('caumax_consulta.basin_dialog.application_directory',
                   return_value=new_folder) as destination, \
             patch('caumax_consulta.basin_dialog.QFileDialog.getOpenFileName',
                   return_value=('', '')) as chooser:
            dialog._choose_open_project()
        destination.assert_called_once_with()
        chooser.assert_called_once_with(
            dialog, 'Abrir Aplicación', str(new_folder), OPEN_PROJECT_FILTER)

    def test_initial_task_checks_exact_native_basin_before_publishing(self):
        task = AnalysisTask(self.fixture.query, lambda *args: None)
        with patch('caumax_consulta.terrain.analyze_basin', wraps=analyze_basin) as terrain:
            self.assertTrue(task.run(), task.error)
        self.assertFalse(terrain.call_args.kwargs['upstream_only'])
        self.assertEqual(task.result.geometry_wkb, self.fixture.analysis.geometry_wkb)
        self.assertEqual(task.result.cell_count, 49)
        changed = replace(self.fixture.analysis, basin=replace(self.fixture.analysis.basin,
                           area_m2=self.fixture.analysis.area_m2 + 625))
        rejected = AnalysisTask(self.fixture.query, lambda *args: None)
        with patch('caumax_consulta.terrain.analyze_basin', return_value=changed):
            self.assertFalse(rejected.run())
        self.assertIn('área', rejected.error)

    def test_pending_native_flow_keeps_terrain_and_rainfall_functional(self):
        dialog = self.dialog
        # A 25 m study starts without a reference layer. Select the fixture
        # raster explicitly so the surface worker can compute its mean.
        self.sources['po_sources'] = {'adr100': self.sources['p0']}
        dialog.basin_hydrology_widget.set_po_source('adr100')
        self.assertIn('método racional', dialog.resolution_help.text())
        self.assertNotIn('Cierre automático', dialog.context.text())
        self.assertTrue(dialog.context.isHidden())
        self.assertIsNone(dialog.query.flow)
        self.assertIn('25mx25m', dialog.resolution_help.text())
        self.assertNotIn('500mx500m', dialog.resolution_help.text())
        self.assertTrue(dialog.quantiles_widget.table.isHidden())
        self.assertTrue(dialog.quantiles_widget.plots.isHidden())
        self.assertIsNone(dialog.rational_frequency_widget.frequency)
        self.assertTrue(dialog.quantiles_widget.course_profile.isHidden())
        self.assertIsNone(dialog.quantiles_widget.snapshot())
        dialog.smooth_check.setChecked(True); dialog.smoothing_degree.setValue(21)
        dialog._smoothing_timer.stop(); dialog._update_smoothing()
        self.assertTrue(dialog._surface_pending)
        self.publish(self.manager.tasks[-1])
        self.assertLess(dialog.analysis.area_m2, self.fixture.analysis.area_m2)
        self.assertIsNone(dialog.query.flow)
        self.assertIsNone(dialog.quantiles_widget.snapshot())
        hydrology = dialog.basin_hydrology_widget.snapshot()
        self.assertEqual(hydrology['p0_result']['status'], 'ok')
        self.assertEqual(dialog.rational_p0_input()[1:], ('adr100', hydrology['p0_result']['mean_mm']))
        self.assertEqual(len(hydrology['rainfall_results']), 6)
        self.assertAlmostEqual(hydrology['basin_area_m2'], dialog.analysis.area_m2)
        self.assertNotIn('flow_quantiles', dialog.get_smoothing_state())
        self.assertTrue(dialog.report_button.isEnabled())

    def test_custom_extents_open_smooth_and_return_to_original_native_surface(self):
        f = self.fixture
        f.calc.mdt = np.pad(f.calc.mdt, ((0, 2), (0, 1)), constant_values=180)
        f.calc.basinCells = np.pad(f.calc.basinCells, ((0, 2), (0, 1)))
        f.paths['MDT'] = f.folder / 'custom_mdt.tif'
        _write(f.paths['MDT'], f.calc.mdt, f.transform, f.reference)
        query = rational_basin.capture_rational_query(f.dialog)
        task = AnalysisTask(query, lambda *_: None)
        self.assertTrue(task.run(), task.error)
        dialog = self.dialog
        dialog.query, dialog.analysis = query, task.result
        dialog._display_analysis()
        original = task.result.geometry_wkb
        dialog.smooth_check.setChecked(True); dialog.smoothing_degree.setValue(21)
        dialog._smoothing_timer.stop(); dialog._update_smoothing()
        self.publish(self.manager.tasks[-1])
        self.assertLess(dialog.analysis.area_m2, query.rational_context['area_m2'])
        dialog.smooth_check.setChecked(False)
        dialog._smoothing_timer.stop(); dialog._update_smoothing()
        self.publish(self.manager.tasks[-1])
        self.assertEqual(dialog.analysis.geometry_wkb, original)
        self.assertIs(rational_basin.validate_rational_analysis(dialog.analysis, query), dialog.analysis)

    def test_smoothed_pending_project_round_trips_without_flow_or_raster_reads(self):
        dialog = self.dialog
        dialog.smooth_check.setChecked(True); dialog.smoothing_degree.setValue(17)
        dialog._smoothing_timer.stop(); dialog._update_smoothing()
        self.publish(self.manager.tasks[-1])
        path = self.fixture.folder / 'rational.caumax.json'
        save_session(path, dialog.analysis, dialog.query, dialog.get_smoothing_state())
        with patch('osgeo.gdal.Open', side_effect=AssertionError('Offline load read a raster')):
            saved = load_session(path)
        self.assertEqual(saved.query.rational_context, dialog.query.rational_context)
        self.assertIsNone(saved.query.flow)
        self.assertNotIn('flow_quantiles', saved.smoothing_state)
        restored = self.make_dialog(saved)
        self.assertEqual(restored.analysis, dialog.analysis)
        self.assertIsNone(restored.quantiles_widget.snapshot())
        self.assertEqual(restored.basin_hydrology_widget.snapshot(), dialog.basin_hydrology_widget.snapshot())

    def test_mdt2_lets_both_entry_points_choose_local_files_without_discarding_the_basin(self):
        query = self.fixture.query
        quantiles = raster_snapshot()
        quantiles['point'] = dict(x=query.x, y=query.y, crs_wkt=query.crs.toWkt())
        with patch('caumax_consulta.flow_quantiles.sample_quantiles', return_value=quantiles):
            snzi = self.make_dialog(query=replace(
                query, source_kind='caumax_raster', rational_context=None, flow=10, period=5))
        status = 'CNIG no publica cobertura automática de MDT02 en esta zona.'
        files = [str(self.fixture.folder / name) for name in ('mdt02-a.tif', 'mdt02-b.tiff')]
        # A custom 5 m baseline can be presented first by the controller.
        options = [dict(key=key, resolution=float(key), available=key in ('500', '25', '5'), status=status)
                   for key in ('5', '500', '25', '2', '0.5')]

        def act_on_notice(notice, choose):
            self.assertIn(status, notice.text())
            self.assertIn('GeoTIFF o COG', notice.informativeText())
            for control in notice.buttons():
                self.assertEqual(control.maximumHeight(), max(22, control.fontMetrics().height() + 6))
                self.assertEqual(control.minimumHeight(), control.maximumHeight())
            button = (next(button for button in notice.buttons() if button.text() == 'Elegir archivos MDT02…')
                      if choose else notice.button(QMessageBox.Cancel))
            button.click()
            return notice.result()

        for dialog in (self.dialog, snzi):
            with self.subTest(source=dialog.query.source_kind):
                controller = SimpleNamespace(options=options, variants={}, busy=False, requested_key=None,
                    outlet_selection_context=None, can_try_regional_mdt2=lambda: False,
                    select=Mock(), cancel=Mock(), dispose=Mock(), discover=Mock())
                dialog._resolution_controller = controller
                dialog._resolution_options(options)
                keys = tuple(dialog.resolution_checkboxes)
                self.assertEqual(keys[keys.index('5') + 1], '2')
                self.assertEqual(dialog.resolution_checkboxes['2'].text(), '2mx2m')
                self.assertNotIn('0.5', keys)
                dialog._refresh_resolutions()
                self.assertFalse(dialog.resolution_checkboxes['2'].isEnabled())
                dialog._resolution_options(options)
                self.assertTrue(dialog.resolution_checkboxes['2'].isEnabled())

                before = dialog.analysis, dialog.query, set(self.project.mapLayers())
                with patch.object(dialog, '_leave_resolution') as leave, \
                        patch.object(QFileDialog, 'getOpenFileNames', return_value=([], '')) as picker:
                    with patch.object(QMessageBox, 'exec_', new=lambda notice: act_on_notice(notice, False)):
                        dialog.resolution_checkboxes['2'].click()
                    picker.assert_not_called()
                    with patch.object(QMessageBox, 'exec_', new=lambda notice: act_on_notice(notice, True)):
                        dialog.resolution_checkboxes['2'].click()
                    picker.assert_called_once()
                    self.assertTrue(dialog.resolution_checkboxes['25'].isChecked())
                    self.assertFalse(dialog.resolution_checkboxes['2'].isChecked())
                    self.assertFalse(dialog._resolution_pending)
                    controller.select.assert_not_called()
                    picker.return_value = (files, 'GeoTIFF o COG')
                    with patch.object(QMessageBox, 'exec_', new=lambda notice: act_on_notice(notice, True)):
                        dialog.resolution_checkboxes['2'].click()
                    controller.select.assert_called_once_with('2', local_mdt2=tuple(files))
                    self.assertTrue(dialog._resolution_pending)
                    leave.assert_not_called()
                self.assertIs(dialog.analysis, before[0])
                self.assertIs(dialog.query, before[1])
                self.assertEqual(set(self.project.mapLayers()), before[2])

    def test_mdt2_regional_failure_offers_local_sheets_and_restores_active_choice(self):
        dialog = self.dialog
        options = [dict(key=key, resolution=float(key), available=key != '2') for key in ('25', '5', '2')]
        controller = SimpleNamespace(options=options, variants={}, busy=False, requested_key=None,
            outlet_selection_context=None, can_try_regional_mdt2=lambda: True,
            select=Mock(), cancel=Mock(), dispose=Mock())
        dialog._resolution_controller = controller
        dialog._resolution_options(options)
        reason = 'El MDT02 regional no cubre toda la extensión.'
        paths = ('hoja.tif',)
        previous = dialog.analysis
        with patch.object(dialog, '_choose_local_mdt2', return_value=paths) as local, \
                patch.object(QMessageBox, 'warning') as warning, \
                patch.object(dialog, '_leave_resolution') as leave:
            dialog.resolution_checkboxes['2'].click()
            controller.select.assert_called_once_with('2')
            local.assert_not_called()
            dialog._resolution_error(reason)
            self.assertEqual(controller.select.call_args_list, [call('2'), call('2', local_mdt2=paths)])
            self.assertIn(reason, local.call_args.args[0])
            self.assertTrue(dialog._resolution_pending)
            self.assertTrue(dialog.resolution_checkboxes['2'].isChecked())
            controller.outlet_selection_context = {'resolution_key': '2'}
            dialog._resolution_error('El cierre necesita ajuste en la malla de 2 m.')
            self.assertIn('El cierre necesita ajuste', warning.call_args.args[-1])
            self.assertTrue(dialog._outlet_offer_pending)
            self.assertFalse(dialog._resolution_pending)
            local.assert_called_once()
            leave.assert_not_called()
        self.assertIs(dialog.analysis, previous)
        self.assertTrue(dialog.resolution_checkboxes['25'].isChecked())
        self.assertTrue(dialog.report_button.isEnabled())
        self.assertTrue(dialog.save_project_button.isEnabled())

    def test_verified_mdt2_replaces_basin_only_when_result_is_ready(self):
        dialog = self.dialog
        active = dialog.analysis
        accepted = rational_basin.capture_rational_query(self.fixture.dialog,
                    flow_result=dict(flow=17.25, period=100))
        dialog.query = accepted
        fine = self.fine_variant(2)
        options = [dict(key=key, resolution=float(key), available=True) for key in ('25', '5', '2')]
        controller = SimpleNamespace(options=options, variants={}, busy=False, requested_key=None,
                                     select=Mock(), cancel=Mock(), dispose=Mock())
        dialog._resolution_controller = controller
        dialog._resolution_options(options)
        with patch.object(dialog, '_choose_local_mdt2') as local:
            dialog.resolution_checkboxes['2'].click()
        local.assert_not_called()
        controller.select.assert_called_once_with('2')
        self.assertIs(dialog.analysis, active)
        self.assertEqual(dialog._active_resolution_key, '25')
        controller.variants['2'] = fine
        dialog._resolution_result('2', fine['analysis'], fine['query'])
        self.assertEqual(dialog._active_resolution_key, '2')
        self.assertEqual(dialog.analysis.cell_width, 2.)
        self.assertEqual(dialog.query.flow, 17.25)
        self.assertEqual(dialog.query.rational_context, accepted.rational_context)
        self.assertTrue(dialog.resolution_checkboxes['2'].isChecked())
        self.assertFalse(dialog._resolution_pending)

    def test_resolution_selection_retains_accepted_native_flow(self):
        accepted = rational_basin.capture_rational_query(self.fixture.dialog,
                    flow_result=dict(flow=17.25, period=100))
        self.dialog.query = accepted
        self.dialog._display_analysis()
        controller = self.controller_with_fine_variant()
        variant = controller.variants['5']
        self.dialog._resolution_result('5', variant['analysis'], variant['query'])
        self.dialog._smoothing_timer.stop(); self.dialog._update_smoothing()
        self.publish(self.manager.tasks[-1])
        self.assertEqual(self.dialog.analysis.cell_width, 5)
        self.assertEqual(self.dialog.query.flow, 17.25)
        self.assertEqual(self.dialog.query.rational_context, accepted.rational_context)
        self.assertEqual(self.dialog.rational_frequency_widget.frequency.model.accepted_flow, 17.25)
        self.assertIn('25mx25m', self.dialog.resolution_help.text())
        self.assertIn('5mx5m', self.dialog.context_mdt.text())
        self.assertIsNone(self.dialog.quantiles_widget.snapshot())
        self.assertNotIn('flow_quantiles', self.dialog.get_smoothing_state())

    def test_save_uses_active_variant_without_discovering_flow_sources(self):
        controller = self.controller_with_fine_variant()
        controller.active_key = '25'
        self.dialog._active_resolution_key = controller.active_key
        initial_count = len(self.manager.tasks)
        with patch('caumax_consulta.portable_project.save_basin') as saved, \
                patch.object(flow_quantiles, '_source_paths', side_effect=AssertionError) as discover:
            self.dialog.save_project(self.fixture.folder / 'active.hidrocuenca')
        saved.assert_called_once()
        state = saved.call_args.kwargs['resolution_state']
        self.assertEqual(state['active_key'], '25')
        self.assertEqual(set(state['variants']), {'25'})
        self.assertIs(state['variants']['25']['analysis'], self.dialog.analysis)
        self.assertIsNone(controller.variants['5']['smoothing_state'])
        self.assertIsNone(controller.variants['5']['query'].flow)
        # The active snapshot can refresh CLC clips, but must never delineate another grid.
        self.assertFalse(any(isinstance(task, AnalysisTask) for task in self.manager.tasks[initial_count:]))
        discover.assert_not_called()

    def test_restore_controller_uses_native_custom_resolution_and_area_after_manual_change(self):
        f = self.fixture
        manual = replace(f.analysis, basin=replace(f.analysis.basin, area_m2=10000),
            diagnostics={'outlet_snap': dict(method='manual_cell_d8',
                selection_mode='user_selected_cell', explicit_user_choice=True,
                reference_area_m2=f.analysis.area_m2)})
        variants = {'25': dict(analysis=manual, query=f.query), '5': self.fine_variant()}
        self.assertEqual(base_variant_key(variants, '5'), '25')
        fine = variants['5']
        controller = ResolutionController(fine['analysis'], fine['query'],
                     lambda *args: None, lambda *args: None, lambda *args: None, lambda *args: None)
        self.addCleanup(controller.dispose)
        controller.restore(dict(active_key='5', variants=variants,
            options=[dict(key=k, resolution=float(k), available=True) for k in variants]))
        self.assertEqual(controller._base_key, '25')
        self.assertEqual(controller.reference_area_m2, f.query.rational_context['area_m2'])
        self.assertIn('método racional', controller._base_option()['label'])

    def test_switching_origin_clears_stale_flow_table_and_allows_raster_restore(self):
        widget = flow_quantiles.FlowQuantileWidget()
        self.addCleanup(widget.deleteLater)
        query = replace(self.fixture.query, flow=10, period=5, source_kind='caumax_raster', rational_context=None)
        widget.set_query(query, snapshot=raster_snapshot())
        self.assertIsNotNone(widget.snapshot())
        widget.set_query(self.fixture.query, snapshot=raster_snapshot())
        widget.restore(raster_snapshot())
        self.assertIsNone(widget.snapshot())
        self.assertTrue(widget.flow_spin.isHidden())
        self.assertTrue(widget.table.isHidden())
        widget.set_query(query, snapshot=raster_snapshot())
        self.assertEqual(widget.snapshot()['input_flow'], 10)
        self.assertTrue(widget.rational_label.isHidden())
        self.assertFalse(widget.table.isHidden())
        fractional = replace(self.fixture.query, flow=.0012345, period=3.2)
        widget.set_query(fractional)
        self.assertIn('0,0012345 m³/s', widget.rational_label.text())
        self.assertIn('T = 3,2 años', widget.rational_label.text())


class RationalSamplingGuardTests(unittest.TestCase):
    def test_sampling_and_discovery_short_circuit_even_with_explicit_paths(self):
        query = SimpleNamespace(source_kind='rational', flow=None, period=None)
        with patch('caumax_consulta.flow_quantiles._sample', side_effect=AssertionError('Q read')), \
                patch('caumax_consulta.flow_quantiles.importlib.import_module', side_effect=AssertionError('Q lookup')):
            self.assertIsNone(flow_quantiles.sample_quantiles(query, ['unsafe.tif'] * 6))
            self.assertEqual(flow_quantiles._source_paths(query, ['unsafe.tif'] * 6), [''] * 6)


if __name__ == '__main__':
    unittest.main()
