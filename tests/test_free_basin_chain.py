"""An arbitrary outlet, its D8 network and its consumers in a clean QGIS project."""
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.gui import QgsMapCanvas, QgsMessageBar
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QAction, QLabel, QMainWindow, QPushButton

from caumax_consulta import free_basin, free_basin_products
from caumax_consulta.drainage_threshold import DENSITY_PFAFSTETTER, DENSITY_RECOMMENDED
from caumax_consulta.native_plugin import NativeCaumaxPlugin
from caumax_consulta.portable_project import unpack_project
from caumax_consulta.project_native_restore import open_native_session
from caumax_consulta.satellite_dialog import SatelliteDialog
from caumax_consulta.terrain import analyze_basin


class FreeBasinChain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        calibration = patch('caumax_consulta.pfafstetter_drainage.pfafstetter_nodes', return_value=None)
        self.density_calibration = calibration.start()
        self.addCleanup(calibration.stop)
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.project = QgsProject.instance()
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.project.setCrs(self.crs)
        self.click = (400308.25, 4649382.75)
        self.source = self.grid(25)

    def grid(self, step):
        # The outlet is deliberately off centre. All 24 x 24 interior cells
        # converge on its column, then drain south. The outer ring stays dry.
        row, col = np.indices((26, 26))
        z = 200. + abs(col-12) + (24-row)
        codes = np.zeros_like(row)
        codes[1:25, 1:12] = 1
        codes[1:25, 13:25] = 16
        codes[1:25, 12] = 4
        x, y = self.click
        for name, array, dtype in (('mdt', z, gdal.GDT_Float32), ('d8', codes, gdal.GDT_Byte)):
            path = self.directory / f'{name}_{step}.tif'
            ds = gdal.GetDriverByName('GTiff').Create(str(path), 26, 26, 1, dtype)
            ds.SetProjection(self.crs.toWkt())
            ds.SetGeoTransform(((x//step-12)*step, step, 0, (y//step+25)*step, 0, -step))
            ds.GetRasterBand(1).WriteArray(array)
            ds = None
        dem = str(self.directory / f'mdt_{step}.tif')
        d8 = str(self.directory / f'd8_{step}.tif')
        return SimpleNamespace(analysis=analyze_basin(d8, dem, x, y), dem_path=dem,
                               directions_path=d8, metadata={})

    def test_morphology_matches_active_mdt_and_quantiles_are_at_original_click(self):
        from caumax_consulta.basin_morphology import calculate
        from caumax_consulta.basin_maximum import closure_quantiles
        s = self.source
        args = (s.analysis,s.dem_path,s.directions_path)
        data = calculate(*args)
        self.assertEqual(data.area,360000.)
        self.assertEqual(data.connected,data.area)
        self.assertEqual(len(data.distributions),3)
        for field,key in zip(data.distributions,('zmean_m','tri_m','slope_d8_pct')):
            self.assertAlmostEqual(field.mean,s.analysis.values[key])
            self.assertAlmostEqual(field.area.sum(),s.analysis.area_m2)
        density = next(value for label, _, value, _ in data.dimensions if label == 'Densidad de drenaje')
        self.assertAlmostEqual(s.analysis.diagnostics['drainage_density'], density)
        self.assertEqual(s.analysis.diagnostics['drainage_density_threshold_m2'], data.threshold)
        qs = closure_quantiles(s.analysis,25,paths=[s.dem_path]*6)
        self.assertEqual((qs['point']['x'],qs['point']['y']),self.click)
        self.assertEqual(qs['flows'],[200.]*6)
        self.assertEqual(closure_quantiles(s.analysis,25,paths={})['flows'],[None]*6)
        with self.assertRaises(InterruptedError):
            calculate(*args,cancelled=lambda:True)

    def test_advanced_morphology_counts_partial_cells_on_the_active_contour(self):
        from caumax_consulta.basin_morphology import calculate
        s = self.source
        geometry = ogr.CreateGeometryFromWkb(bytes(s.analysis.geometry_wkb))
        # A ten metre inset keeps exactly the same cell centres on the 25 m grid.
        inset = geometry.Buffer(-10.)
        analysis = analyze_basin(s.directions_path, s.dem_path, *self.click,
                                 surface_wkb=inset.ExportToWkb())
        data = calculate(analysis,s.dem_path,s.directions_path)
        self.assertAlmostEqual(data.area,580.**2)
        self.assertAlmostEqual(data.connected,data.area)
        for field,key in zip(data.distributions,('zmean_m','tri_m','slope_d8_pct')):
            self.assertAlmostEqual(field.mean,analysis.values[key])
            self.assertAlmostEqual(field.valid_m2,data.area)

    def test_exact_outlet_network_and_cancel(self):
        result = free_basin_products.build_layers(self.source, self.directory)
        self.assertEqual(result.analysis.cell_count, 576)
        ds = ogr.Open(str(result.path))
        self.assertEqual(ds.GetLayerByName('divisoria').GetNextFeature()['area_m2'], 360000)
        point = ds.GetLayerByName('cierre').GetNextFeature()
        self.assertEqual(point.GetGeometryRef().GetPoint()[:2], self.click)
        self.assertNotEqual(point['x_celda'], self.click[0])
        network = ds.GetLayerByName('red_d8')
        self.assertGreater(result.segments, 0)
        self.assertTrue(any(f['area_fin_m2'] == 360000 for f in network))
        ds = None
        with self.assertRaises(InterruptedError):
            free_basin_products.build_layers(self.source, self.directory, cancelled=lambda: True)
        self.assertTrue(result.path.is_file())

    def test_adjust_on_native_2m_grid_preserves_original_and_has_no_network_dependency(self):
        source = self.grid(2)
        first = free_basin_products.build_layers(source, self.directory)
        x, y = self.click
        with patch.object(free_basin, 'discover_resolutions', side_effect=AssertionError):
            moved = free_basin_products.redelineate(first, x, y+4, self.directory/'new',
                                                    lambda: False, lambda *_: None)
            self.assertEqual(moved.analysis.cell_width, 2)
            self.assertEqual(moved.analysis.cell_count, 22*24)
            self.assertEqual(moved.analysis.selected_y, y+4)
            self.assertEqual(first.analysis.cell_count, 576)
            self.assertNotEqual(first.terrain.dem_path, moved.terrain.dem_path)
            with self.assertRaisesRegex(ValueError, 'fuera de la malla'):
                free_basin_products.redelineate(first, x+500, y, self.directory/'outside',
                                                lambda: False, lambda *_: None)

    def test_reposition_outside_25m_dem_extends_at_the_same_resolution(self):
        first = free_basin_products.build_layers(self.source, self.directory)
        point = self.click[0] + 800, self.click[1]
        with patch.object(free_basin_products, 'delineate', return_value=first) as extend:
            moved = free_basin_products.redelineate(first, *point, self.directory/'new',
                                                    lambda: False, lambda *_: None)
        self.assertIs(moved, first)
        self.assertEqual(extend.call_args.args[:2], point)

    def test_coverage_gap_and_mismatched_closure(self):
        option = SimpleNamespace(available=True, resolution_m=25)
        self.source.analysis.diagnostics['tri_excluded_cells'] = 1
        with patch.object(free_basin, 'discover_resolutions', return_value=[option]), \
                patch.object(free_basin, 'download_dem', return_value=self.source.dem_path), \
                patch.object(free_basin, 'analyze_dem', return_value=self.source):
            with self.assertRaisesRegex(ValueError, 'sin cotas'):
                free_basin.build_free_basin(*self.click, self.directory, standalone=True)
        with self.assertRaisesRegex(ValueError, 'otro cierre'):
            free_basin.build_free_basin(400005., 4649382., self.directory, step=5,
                                        reference=self.source.analysis, standalone=True)

    def _wait(self, dialog):
        for _ in range(200):
            QTest.qWait(30)
            if (not dialog._resolution_pending and not dialog._surface_pending
                    and not dialog._smoothing_timer.isActive() and not dialog._basin_hydrology_busy()
                    and not dialog._auto_hydrology_timer.isActive()):
                return
        self.fail(dialog.status.text())

    def _check_consumers(self, plugin, dialog, *, toolbar=False):
        if toolbar:
            plugin._toolbar_tool('clark')
            plugin._toolbar_tool('satellite')
        else:
            dialog.hydrograph_button.click()
            dialog.satellite_button.click()
        self.assertIs(plugin._clark_dialog._context.analysis, dialog.analysis)
        self.assertEqual(plugin._clark_dialog._context.directions, dialog.query.directions_path)
        satellite = plugin._satellite
        self.assertEqual(satellite.boundary.currentData(), dialog._boundary_layers.layers['original'].id())
        self.assertAlmostEqual(satellite._area.basin_km2, dialog.analysis.area_m2 / 1e6)
        self.assertIs(plugin._satellite_basin(dialog._boundary_layers.key, satellite._area), dialog)

    def test_free_morphometry_lists_the_two_course_slopes_and_recovers_old_density(self):
        from caumax_consulta.parameter_schema import morphology_table_value

        plugin, window, held = self._free_analysis_plugin()
        self.addCleanup(lambda: self.project.removeMapLayers(list(set(self.project.mapLayers()) - held)))
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        # Side cells separate basin extrema from the course endpoint elevations.
        dem = gdal.Open(self.source.dem_path, gdal.GA_Update)
        dem.GetRasterBand(1).WriteArray(np.array([[300., 150.]], dtype=np.float32), 1, 24)
        dem = None
        analysis = self.source.analysis = analyze_basin(
            self.source.directions_path, self.source.dem_path, *self.click)
        old_jl = analysis.values['main_course_mean_slope']
        density = analysis.diagnostics.pop('drainage_density')
        threshold = analysis.diagnostics.pop('drainage_density_threshold_m2')
        result = free_basin_products.build_layers(self.source, self.directory, persist_vectors=False)
        dialog = plugin._free_basin_ready(result)
        self._wait(dialog)
        for _ in range(200):
            if dialog._density_recovery_task is None:
                break
            QTest.qWait(20)
        self.assertAlmostEqual(analysis.diagnostics['drainage_density'], density)
        self.assertEqual(analysis.diagnostics['drainage_density_threshold_m2'], threshold)
        self.assertEqual(dialog.table.rowCount(), 23)
        numeric = analysis.values
        diagnostic = analysis.diagnostics
        length = numeric['main_length_km'] * 1000
        closure = diagnostic['main_outlet_z_m']
        self.assertLess(numeric['zmin_m'], closure)
        relief = numeric['zmax_m'] - closure
        j = relief / length
        self.assertEqual(dialog.table.item(3, 1).text(), morphology_table_value('relief_m', relief))
        self.assertEqual(dialog.table.item(5, 0).text(), 'Altitud del cierre · Hmín (m)')
        self.assertEqual(dialog.table.item(5, 1).text(), morphology_table_value('zmin_m', closure))
        endpoint_slope = (diagnostic['main_start_z_m'] - diagnostic['main_outlet_z_m']) / length
        self.assertAlmostEqual(numeric['tc_path_slope'], endpoint_slope)
        self.assertNotAlmostEqual(j, endpoint_slope)

        profile = dialog.course_terrain_widget
        stations = profile.rows[:, 0] * 1000
        cell_slopes = []
        for index in range(len(stations)):
            previous = max(0, index - 1)
            following = min(len(stations) - 1, index + 1)
            cell_slopes.append((profile.heights[following] - profile.heights[previous])
                               / (stations[following] - stations[previous]))
        np.testing.assert_allclose(profile.slopes, cell_slopes)
        jl = np.mean(cell_slopes)
        central_jl = np.mean([slope for station, slope in zip(stations, cell_slopes)
                              if .10 * length <= station <= .85 * length])
        self.assertNotAlmostEqual(old_jl, jl)
        self.assertAlmostEqual(numeric['main_course_mean_slope'], jl)
        self.assertAlmostEqual(numeric['main_course_mean_slope_10_85'], central_jl)
        for index, key in ((2, 'area_km2'), (7, 'main_length_km'),
                           (10, 'main_length_10_85_km'), (15, 'perimeter_km')):
            self.assertEqual(dialog.table.item(index, 1).text(), f'{numeric[key]:.4f}'.replace('.', ','))
        for index, name, key, value in (
                (8, 'Pendiente media curso principal · J (m/m)', 'main_course_relief_slope', j),
                (9, 'Pendiente promedio del curso principal D8 · JL (m/m)', 'main_course_mean_slope', jl),
                (11, 'Pendiente promedio curso principal D8 · J10-85 (m/m)', 'main_course_mean_slope_10_85', central_jl),
                (19, 'Densidad de Drenaje [0,01 km²] · DD (km/km²)', 'drainage_density', density),
                (20, 'Pendiente media de la cuenca [D8] · S (%)', 'slope_d8_pct', numeric['slope_d8_pct'])):
            self.assertEqual(dialog.table.item(index, 0).text(), name)
            self.assertEqual(dialog.table.item(index, 1).text(), morphology_table_value(key, value))
        diagnostic.pop('drainage_density_threshold_m2')
        dialog._update_morphometry_values()
        self.assertEqual(dialog.table.item(19, 0).text(), 'Densidad de Drenaje · DD (km/km²)')
        self.assertEqual(dialog.table.item(19, 1).text(), morphology_table_value('drainage_density', density))

    def test_density_threshold_edit_updates_the_active_grid_and_survives_round_trip(self):
        plugin, window, held = self._free_analysis_plugin()
        self.addCleanup(lambda: self.project.removeMapLayers(list(set(self.project.mapLayers()) - held)))
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        self.source.analysis.diagnostics.update(drainage_density_source='pfafstetter',
                                                drainage_density_threshold_m2=17500.)
        self.density_calibration.side_effect = lambda a,g,s,tree,outlet,cancel: np.flatnonzero(
            (tree >= 0) & (np.arange(tree.size) != outlet))
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)

        def wait_density():
            for _ in range(200):
                if not dialog._density_timer.isActive() and dialog._density_recovery_task is None:
                    break
                QTest.qWait(20)
            self.assertFalse(dialog._density_timer.isActive())
            self.assertIsNone(dialog._density_recovery_task)

        wait_density()
        auto_density = dialog.analysis.diagnostics['drainage_density']
        self.assertIn('[Pafstetter MITECO]', dialog.table.item(19, 0).text())
        self.assertEqual(dialog.analysis.diagnostics['drainage_density_source'], DENSITY_PFAFSTETTER)
        self.assertNotIn('drainage_density_threshold_m2', dialog.analysis.diagnostics)
        self.density_calibration.assert_called_once()
        self.density_calibration.reset_mock()

        def choose(manual_area, *, automatic_before):
            check, threshold = dialog._density_manual, dialog._density_threshold
            self.assertEqual(check.text(), 'Umbral inicio de cauce')
            self.assertEqual(check.isChecked(), not automatic_before)
            self.assertEqual(threshold.isEnabled(), not automatic_before)
            self.assertTrue(check.isEnabled())
            check.click()
            if manual_area is not None:
                threshold.setValue(manual_area / 1e6)
            dialog.analysis_tabs.setCurrentIndex(1)
            wait_density()
            self.assertFalse(check.isVisible())
            self.assertFalse(threshold.isVisible())
            dialog.analysis_tabs.setCurrentIndex(0)
            self.assertTrue(check.isVisible())
            self.assertTrue(threshold.isVisible())
            self.assertEqual(check.isChecked(), manual_area is not None)
            self.assertEqual(threshold.isEnabled(), manual_area is not None)
            if manual_area is not None:
                self.assertAlmostEqual(threshold.value(), manual_area / 1e6)

        choose(40000., automatic_before=True)
        manual_density = dialog.analysis.diagnostics['drainage_density']
        self.assertLess(manual_density, auto_density)
        self.assertIn('[0,04 km²]', dialog.table.item(19, 0).text())
        self.density_calibration.assert_not_called()
        self.density_calibration.side_effect = None
        with patch.object(free_basin, 'build_free_basin', return_value=self.grid(5)):
            dialog.resolution_checkboxes['5'].click()
            self._wait(dialog)
            wait_density()
            self.assertEqual(dialog.analysis.cell_width, 5.)
            self.assertNotIn('drainage_density_manual_m2', dialog.analysis.diagnostics)
            self.assertIn('[0,00 km²]', dialog.table.item(19, 0).text())
            dialog.resolution_checkboxes['25'].click()
            self._wait(dialog)
        self.assertEqual(dialog.analysis.diagnostics['drainage_density'], manual_density)
        self.assertIn('[0,04 km²]', dialog.table.item(19, 0).text())

        dialog.smooth_check.setChecked(True)
        self._wait(dialog)
        self.assertEqual(dialog.analysis.diagnostics['drainage_density_threshold_m2'], 40000.)
        path = dialog.save_project(self.directory / 'densidad.hidrocuenca')
        plugin._close_dialogs()
        self.project.removeMapLayers(list(set(self.project.mapLayers()) - held))
        project = unpack_project(path)
        dialog = open_native_session(plugin, project.saved, project=project)
        self._wait(dialog)
        self.assertEqual(dialog.analysis.diagnostics['drainage_density_manual_m2'], 40000.)
        self.assertIn('[0,04 km²]', dialog.table.item(19, 0).text())
        self.assertEqual(dialog.analysis.diagnostics['drainage_density_source'], 'manual')
        choose(None, automatic_before=False)
        self.assertNotIn('drainage_density_manual_m2', dialog.analysis.diagnostics)
        self.assertIn('[0,01 km²]', dialog.table.item(19, 0).text())
        self.assertEqual(dialog.analysis.diagnostics['drainage_density_source'], DENSITY_RECOMMENDED)

    def test_fill_transparency_and_boundary_controls_are_independent_after_reopening(self):
        from caumax_consulta.boundary_layers import OWNER_PROPERTY

        plugin, window, held = self._free_analysis_plugin()
        self.addCleanup(lambda: self.project.removeMapLayers(list(set(self.project.mapLayers()) - held)))
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        result = free_basin_products.build_layers(self.source, self.directory, persist_vectors=False)
        dialog = plugin._free_basin_ready(result)
        dialog.smooth_check.setChecked(True)
        self._wait(dialog)

        def drawing_alpha(panel):
            return (panel._rubber.fillColor().alpha(), panel._rubber.strokeColor().alpha(),
                    panel._grid.strokeColor().alpha() if panel._grid is not None else None,
                    panel._smooth.strokeColor().alpha() if panel._smooth is not None else None)

        fill, outline, grid, smooth = drawing_alpha(dialog)
        self.assertTrue(all(alpha > 0 for alpha in (fill, outline, grid, smooth)))
        dialog.contour_transparency.setValue(90)
        self.assertEqual(drawing_alpha(dialog), (round(255 * .1), outline, grid, smooth))
        dialog.contour_transparency.setValue(100)
        self.assertEqual(drawing_alpha(dialog), (0, outline, grid, smooth))
        tree = self.project.layerTreeRoot()
        for layer in dialog._boundary_layers.layers.values():
            self.assertEqual(layer.opacity(), 1)
            self.assertTrue(tree.findLayer(layer.id()).isVisible())
        self.assertTrue(dialog._marker.isVisible())

        dialog.contour_transparency.setValue(80)
        with patch.object(dialog, '_start_surface_recalculation') as recalculate:
            dialog.original_check.setChecked(False)
            self._wait(dialog)
            recalculate.assert_not_called()
        self.assertEqual(drawing_alpha(dialog), (fill, 0, grid, smooth))
        original = dialog._boundary_layers.layers['original']
        self.assertFalse(tree.findLayer(original.id()).isVisible())

        dialog.smooth_check.setChecked(False)
        self._wait(dialog)
        self.assertEqual(drawing_alpha(dialog), (fill, 0, grid, None))
        smoothed = dialog._boundary_layers.layers.get('suavizada')
        if smoothed is not None:
            self.assertFalse(tree.findLayer(smoothed.id()).isVisible())
        dialog.original_check.setChecked(True)
        self._wait(dialog)
        self.assertEqual(drawing_alpha(dialog), (fill, outline, grid, None))
        dialog.smooth_check.setChecked(True)
        self._wait(dialog)
        dialog.cell_grid_check.setChecked(False)
        self.assertEqual(drawing_alpha(dialog), (fill, outline, None, smooth))
        dialog.contour_transparency.setValue(100)

        path = dialog.save_project(self.directory / 'transparencia.hidrocuenca')
        plugin._close_dialogs()
        self.project.removeMapLayers(list(set(self.project.mapLayers()) - held))
        project = unpack_project(path)
        # Older versions also saved the outline layers faded by this slider.
        outlines = [layer for layer in project.map_data['layers']
                    if layer['properties'].get(OWNER_PROPERTY)]
        self.assertEqual(len(outlines), 2)
        for layer in outlines:
            layer['opacity'] = 0.
        restored = open_native_session(plugin, project.saved, project=project)
        self._wait(restored)
        self.assertEqual(restored.contour_transparency.value(), 100)
        self.assertTrue(restored.original_check.isChecked())
        self.assertTrue(restored.smooth_check.isChecked())
        self.assertFalse(restored.cell_grid_check.isChecked())
        self.assertEqual(drawing_alpha(restored), (0, outline, None, smooth))
        tree = self.project.layerTreeRoot()
        for layer in restored._boundary_layers.layers.values():
            self.assertEqual(layer.opacity(), 1)
            self.assertTrue(tree.findLayer(layer.id()).isVisible())
        restored.contour_transparency.setValue(80)
        self.assertEqual(drawing_alpha(restored), (fill, outline, None, smooth))
        restored.cell_grid_check.setChecked(True)
        self.assertEqual(drawing_alpha(restored), (fill, outline, grid, smooth))

    def test_hypsometry_button_opens_advanced_morphology_in_3d(self):
        plugin, window, _ = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)
        layer_ids = set(self.project.mapLayers())
        button = dialog.hypsometry_widget.view_3d_button
        self.assertTrue(button.isEnabled())
        button.click()
        advanced = dialog._morphology_dialog
        self.assertTrue(advanced.isVisible())
        self.assertEqual(advanced.windowTitle(), 'HidroCAUMAX · Visor 3D')
        self.assertTrue(all(entry.text() == 'Visor 3D' for entry in (
            dialog.morphology_button, button, dialog.course_terrain_widget.view_3d_button,
            dialog.terrain_raster_panel.view_3d_button)))
        for _ in range(150):
            if advanced.data is not None:
                break
            QTest.qWait(20)
        self.assertIsNotNone(advanced.data, advanced.status.text())
        self.assertEqual(advanced.mode.currentText(), 'Hipsometría')
        self.assertEqual(advanced.view.currentData(), '3d')
        self.assertIsNone(advanced.link)
        self.assertEqual(set(self.project.mapLayers()), layer_ids)

        def verify_map_only():
            self.app.processEvents()
            for control in (advanced.map, advanced.view, advanced.background, advanced.rotate,
                            advanced.mode, advanced.show_contours, advanced.contour_labels,
                            advanced.show_buffer, advanced.pdf):
                self.assertTrue(control.isVisible(), control)
            self.assertAlmostEqual(advanced.pdf.geometry().center().y(),
                                   advanced.view.geometry().center().y(), delta=2)
            self.assertEqual(advanced.pdf.geometry().right(),
                             advanced.rect().right() - advanced.layout().contentsMargins().right())
            labels = {label.text() for label in advanced.findChildren(QLabel) if label.isVisible()}
            self.assertIn('MDT', labels)
            self.assertNotIn('Resolución MDT', labels)
            for key in ('area', 'multidirectional'):
                self.assertEqual(advanced.background.findData(key), -1)
            hipsometry = advanced.mode.currentText() == 'Hipsometría'
            self.assertEqual(advanced.relative.isVisible(), hipsometry)
            for panel in (advanced.results_pane, advanced.results_toggle, advanced.table,
                          advanced.statistics_box, advanced.chart, advanced.interpretation.panel,
                          advanced.plot_metric, advanced.status, advanced.pick, advanced.qgis,
                          advanced.interval, advanced.automatic, advanced.threshold_filter,
                          advanced.start_label, advanced.threshold, advanced.apply,
                          advanced.save_image, advanced.export_excel):
                self.assertFalse(panel.isVisible(), panel)
            self.assertEqual(advanced.map.width(), advanced.split.width())
            self.assertGreater(advanced.map.height(), .85 * advanced.split.height())
            self.assertNotIn('barra', advanced.legend.text())
            self.assertNotIn('fila', advanced.legend.text())
            self.assertFalse(advanced.interpretation._debounce.isActive())
            self.assertIsNone(advanced.interpretation.request)

        verify_map_only()
        advanced.view.setCurrentIndex(0)
        self.assertEqual(advanced.view.currentData(), '2d')
        verify_map_only()
        advanced.hide()
        histogram = dialog.hypsometry_widget.distribution.view_3d_button
        self.assertEqual(histogram.text(), 'Vista 3D')
        self.assertTrue(histogram.isEnabled())
        histogram.click()
        self.assertIs(dialog._morphology_dialog, advanced)
        self.assertTrue(advanced.isVisible())
        self.assertEqual(advanced.mode.currentText(), 'Altimetría')
        self.assertEqual(advanced.view.currentData(), '3d')
        self.assertEqual(set(self.project.mapLayers()), layer_ids)

        verify_map_only()
        advanced.view.setCurrentIndex(0)
        self.assertEqual(advanced.view.currentData(), '2d')
        verify_map_only()
        advanced.view.setCurrentIndex(1)
        verify_map_only()
        advanced.view.setCurrentIndex(0)
        advanced.hide()
        button.click()
        self.assertIs(dialog._morphology_dialog, advanced)
        self.assertEqual(advanced.mode.currentText(), 'Hipsometría')
        self.assertEqual(advanced.view.currentData(), '3d')
        verify_map_only()
        self.assertEqual(set(self.project.mapLayers()), layer_ids)

        # The general advanced entry still links the viewer. Changing the
        # displayed analysis within that viewer updates its automatic layer.
        histogram.click()
        verify_map_only()
        advanced.hide()
        dialog.morphology_button.click()
        self.assertEqual(advanced.mode.currentText(), 'Altimetría')
        self.assertTrue(all(w.isVisible() for w in (advanced.chart, advanced.table, advanced.results_toggle,
                        advanced.statistics_box, advanced.interpretation.panel, advanced.plot_metric,
                        advanced.status, advanced.qgis, advanced.interval, advanced.threshold_filter,
                        advanced.threshold, advanced.apply)))
        self.assertAlmostEqual(advanced.pdf.geometry().center().y(),
                               advanced.results_toggle.geometry().center().y(), delta=2)
        labels = {label.text() for label in advanced.findChildren(QLabel) if label.isVisible()}
        self.assertIn('Resolución MDT', labels)
        for key in ('area', 'multidirectional'):
            self.assertGreaterEqual(advanced.background.findData(key), 0)
        advanced.background.setCurrentIndex(advanced.background.findData('area'))
        link = advanced.link
        self.assertIsNotNone(link)
        layer = self.project.mapLayer(link.layer_id)
        self.addCleanup(lambda: self.project.removeMapLayer(link.layer_id))
        self.assertTrue(link.visible)
        self.assertTrue(advanced.show_contours.isChecked())
        self.assertIsNotNone(advanced.contours)
        interval = format(advanced.contours.interval, 'g').replace('.', ',')
        for mode in ('Altitud', 'Hipsometría'):
            advanced.select_mode(mode)
            name = f'Morfología · {advanced.mode.currentText()} · Curvas cada {interval} m'
            for _ in range(150):
                if layer.name() == name:
                    break
                QTest.qWait(20)
            self.assertEqual(layer.name(), name, advanced.status.text())

        button.click()
        verify_map_only()
        self.assertFalse(link.visible)
        self.assertIs(advanced.link, link)
        advanced.hide()
        dialog.morphology_button.click()
        self.assertTrue(link.visible)
        self.assertEqual(advanced.mode.currentText(), 'Hipsometría')
        self.assertEqual(advanced.background.currentData(), 'area')
        self.assertTrue(all(w.isVisible() for w in (advanced.chart, advanced.table, advanced.results_toggle,
                        advanced.statistics_box, advanced.interpretation.panel, advanced.status)))
        self.assertIs(advanced.link, link)

        # A layer explicitly shown from the general entry survives a chart visit.
        advanced.qgis.click()
        self.assertFalse(link.visible)
        advanced.qgis.click()
        self.assertTrue(link.visible)
        button.click()
        verify_map_only()
        self.assertTrue(link.visible)
        self.assertIs(advanced.link, link)

    def test_switching_raster_stays_at_the_profile_edge_during_and_after_loading(self):
        from threading import Event

        from qgis.PyQt.QtCore import QPoint, QRect, Qt
        from qgis.PyQt.QtWidgets import QAbstractSlider

        from caumax_consulta import terrain_raster_panel

        plugin, window, held = self._free_analysis_plugin()
        self.addCleanup(lambda: self.project.removeMapLayers(list(set(self.project.mapLayers()) - held)))
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        window.show()
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)
        dialog.resize(540, 710)
        self.app.processEvents()
        panel = dialog.terrain_raster_panel
        viewport = dialog.body_scroll.viewport()
        scrollbar = dialog.body_scroll.verticalScrollBar()
        profile = dialog.course_terrain_widget
        frame = QRect(dialog.frameGeometry())

        def wait_for(predicate):
            for _ in range(250):
                QTest.qWait(20)
                if predicate():
                    return
            self.fail(f'Tiempo agotado: {panel.status.text()} {panel.distribution_status.text()}')

        def ready(key):
            return (panel._distribution is not None and panel._distribution.data.key == key
                    and panel.distribution_widget.isVisible())

        def panel_y():
            return panel.mapTo(viewport, QPoint()).y()

        def assert_position(expected):
            self.assertEqual(panel_y(), expected)
            self.assertEqual(dialog.frameGeometry(), frame)
            profile_bottom = profile.mapTo(viewport, QPoint(0, profile.height() - 1)).y()
            self.assertTrue(0 <= profile_bottom < viewport.height())

        self.enterContext(patch.object(terrain_raster_panel, 'results_directory', return_value=self.directory))
        panel.checkboxes['slope'].click()
        wait_for(lambda: ready('slope'))
        panel.distribution_widget.table_button.click()
        self.app.processEvents()
        bottom = profile.mapTo(dialog.body_scroll.widget(), QPoint(0, profile.height() - 1)).y()
        scrollbar.setValue(bottom - 65)
        self.app.processEvents()
        read_distribution = terrain_raster_panel._read_distribution

        for key in ('tri', 'slope'):
            with self.subTest(key=key):
                started, release = Event(), Event()
                self.addCleanup(release.set)

                def delayed(task, *args, **kwargs):
                    started.set()
                    release.wait(5.)
                    return read_distribution(task, *args, **kwargs)

                offset = panel_y()
                assert_position(offset)
                with patch.object(terrain_raster_panel, '_read_distribution', delayed):
                    if key == 'tri':
                        QTest.mouseClick(panel.checkboxes[key], Qt.LeftButton)
                    else:
                        panel.active_raster.setCurrentIndex(panel.active_raster.findData(key))
                    wait_for(started.is_set)
                    self.assertIsNotNone(panel._distribution_task)
                    self.assertTrue(panel.distribution_widget.isHidden())
                    assert_position(offset)
                    if key == 'tri':
                        target = min(scrollbar.maximum(), scrollbar.value() + scrollbar.singleStep())
                        self.assertGreater(target, scrollbar.value())
                        scrollbar.triggerAction(QAbstractSlider.SliderSingleStepAdd)
                        self.assertEqual(scrollbar.value(), target)
                        # Qt can still lay out the loading status before repainting.
                        self.app.processEvents()
                        offset = panel_y()
                    release.set()
                    wait_for(lambda: ready(key))
                assert_position(offset)

    def test_terrain_distributions_filter_qgis_and_keep_the_full_raster_in_the_viewer(self):
        from qgis.PyQt.QtCore import QEvent, QPointF, QRectF, Qt
        from qgis.PyQt.QtGui import QMouseEvent
        from qgis.PyQt.QtWidgets import QApplication
        from qgis.core import QgsCoordinateTransform, QgsMapLayerStyle, QgsPalettedRasterRenderer
        from qgis.gui import QgsMapToolPan

        from caumax_consulta import terrain_raster_panel
        from caumax_consulta.morphology_raster_view import RASTER_MODE

        plugin, window, _ = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        canvas = plugin.iface.mapCanvas()
        window.setCentralWidget(canvas)
        window.resize(590, 490)
        window.show()
        pan = QgsMapToolPan(canvas)
        canvas.setMapTool(pan)
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)
        panel = dialog.terrain_raster_panel
        widget = panel.distribution_widget
        map_crs = QgsCoordinateReferenceSystem('EPSG:3857')
        to_map = QgsCoordinateTransform(self.crs, map_crs, self.project)
        basin = QgsGeometry()
        basin.fromWkb(bytes(dialog.analysis.geometry_wkb))
        extent = to_map.transformBoundingBox(basin.boundingBox())
        extent.scale(1.3)
        canvas.setDestinationCrs(map_crs)
        canvas.setExtent(extent)
        canvas.setRotation(12)
        self.app.processEvents()
        bounds = QgsRectangle(canvas.extent()), canvas.scale(), canvas.rotation(), map_crs

        def wait_for(predicate):
            for _ in range(250):
                if predicate():
                    return
                QTest.qWait(20)
            self.fail(f'Tiempo agotado: {panel.status.text()} {panel.distribution_status.text()}')

        def move_mouse(surface, pixel):
            event = QMouseEvent(QEvent.MouseMove, QPointF(pixel),
                                Qt.NoButton, Qt.NoButton, Qt.NoModifier)
            QApplication.sendEvent(surface, event)

        def renderer_colors(renderer):
            entries = (renderer.classes() if isinstance(renderer, QgsPalettedRasterRenderer)
                       else renderer.shader().rasterShaderFunction().colorRampItemList())
            return [entry.color for entry in entries if entry.color.alpha()]

        def cell_centres(result, index):
            data = result.data
            west, south, east, north = data.extent
            height, width = data.valid.shape
            rows, cols = np.nonzero(result.class_indices() == index + 1)
            for row, col in zip(rows, cols):
                yield QgsPointXY(west + (east - west) * (col + .5) / width,
                                 north - (north - south) * (row + .5) / height)

        def relief_pixel(result, index):
            renderer = viewer.map
            box = QRectF(renderer.rect())
            scale, center = renderer.frame()
            for point in cell_centres(result, index):
                xy = point.x(), point.y()
                if viewer.view.currentData() == '3d':
                    projected = renderer._profile_point(xy, require_visible=True)
                    if projected is None:
                        continue
                else:
                    offset = QPointF(scale * (xy[0] - center[0]), scale * (center[1] - xy[1]))
                    projected = renderer._plan_rotation(box).map(box.center() + offset)
                pixel = projected.toPoint()
                ground = renderer._ground_at(pixel)
                if ground is not None and result.class_at(*ground[:2]) == index:
                    return pixel
            return None

        def assert_highlight(result, index, colors):
            self.assertEqual(widget.active_index, index)
            state = viewer.current_terrain_raster()
            self.assertEqual(state['key'], result.data.key)
            self.assertTrue(viewer.legend.isHidden())
            self.assertTrue(viewer.status.isHidden())
            source = state['layer']
            filtered = source.clone()
            QgsMapLayerStyle(canvas.layerStyleOverrides()[source.id()]).writeToLayer(filtered)
            self.assertEqual(renderer_colors(source.renderer()), colors)
            self.assertEqual(renderer_colors(filtered.renderer()), [colors[index]])

        def verify_raster_layout():
            self.app.processEvents()
            self.assertEqual(viewer.mode.currentText(), RASTER_MODE)
            for control in (viewer.map, viewer.view, viewer.mode, viewer.background, viewer.rotate,
                            viewer.highlight_transparency, viewer.show_contours, viewer.show_buffer,
                            viewer.pdf):
                self.assertTrue(control.isVisible(), control)
            for panel_widget in (viewer.results_toggle, viewer.results_pane, viewer.chart, viewer.table,
                                 viewer.statistics_box, viewer.interpretation.panel, viewer.status,
                                 viewer.legend, viewer.qgis, viewer.interval, viewer.automatic,
                                 viewer.threshold_filter, viewer.start_label, viewer.threshold,
                                 viewer.apply):
                self.assertFalse(panel_widget.isVisible(), panel_widget)
            self.assertAlmostEqual(viewer.pdf.geometry().center().y(),
                                   viewer.view.geometry().center().y(), delta=2)
            for key in ('area', 'multidirectional'):
                self.assertEqual(viewer.background.findData(key), -1)
            self.assertEqual(viewer.map.width(), viewer.split.width())

        with patch.object(terrain_raster_panel, 'results_directory', return_value=self.directory):
            for key, check in panel.checkboxes.items():
                check.setChecked(True)
                wait_for(lambda: panel._distribution is not None and panel._distribution.data.key == key)
                self.assertAlmostEqual(sum(row.percent for row in panel._distribution.rows), 100.)
                self.assertEqual(widget.categorical, key in ('direction', 'geomorphons'))
                self.assertTrue(panel.view_3d_button.isEnabled())
            panel.active_raster.setCurrentIndex(panel.active_raster.findData('slope'))
            wait_for(lambda: panel._distribution is not None and panel._distribution.data.key == 'slope')
            self.assertTrue(widget.automatic_check.isChecked())
            widget.automatic_check.setChecked(False)
            widget.amplitude_spin.setValue(2.)
            wait_for(lambda: panel._distribution is not None and panel._distribution.width == 2.)
            automatically = panel._distribution
            panel.slope_units.setCurrentIndex(1)
            wait_for(lambda: panel._distribution is not None and panel._distribution.data.unit == '°')
            self.assertTrue(widget.automatic_check.isChecked())
            self.assertIsNot(panel._distribution.data, automatically.data)

        panel.active_raster.setCurrentIndex(panel.active_raster.findData('direction'))
        wait_for(lambda: panel._distribution is not None and panel._distribution.data.key == 'direction')
        self.assertEqual(widget.chart_title, 'Distribución · Dirección de flujo (D8)')
        panel.view_3d_button.click()
        viewer = dialog._morphology_dialog
        wait_for(lambda: viewer.data is not None)
        verify_raster_layout()
        self.assertEqual(viewer.view.currentData(), '3d')
        direction_layer_id = panel.active_raster_node().layerId()
        direction_caption = f'{RASTER_MODE} · Dirección de Flujo D8'
        self.assertEqual(viewer.current_terrain_raster()['layer'].id(), direction_layer_id)
        self.assertEqual(viewer.mode.toolTip(), direction_caption)
        for close in (False, True):
            with self.subTest(reopen=close):
                viewer.select_mode('Altitud')
                self.assertEqual(viewer.mode.currentText(), 'Altimetría')
                viewer.view.setCurrentIndex(viewer.view.findData('2d'))
                if close:
                    viewer.close()
                panel.view_3d_button.click()
                self.assertIs(dialog._morphology_dialog, viewer)
                wait_for(lambda: viewer.isVisible() and viewer.data is not None)
                verify_raster_layout()
                self.assertEqual(viewer.view.currentData(), '3d')
                state = viewer.current_terrain_raster()
                self.assertEqual(state['key'], 'direction')
                self.assertEqual(state['layer'].id(), direction_layer_id)
                self.assertEqual(viewer.mode.toolTip(), direction_caption)
        viewer.resize(830, 620)
        viewer.background.setCurrentIndex(viewer.background.findData('basin'))
        widget.table_button.setChecked(True)
        checked = {key: panel._node(key).itemVisibilityChecked() for key in panel.checkboxes}

        for key in panel.checkboxes:
            with self.subTest(product=key):
                previous_source = panel.active_raster_node().layerId()
                choice_changed = key != panel._active_key
                panel.active_raster.setCurrentIndex(panel.active_raster.findData(key))
                wait_for(lambda: panel._distribution is not None and panel._distribution.data.key == key)
                self.assertEqual(viewer.current_terrain_raster()['key'], key)
                self.assertIsNone(panel._pinned_index)
                self.assertIsNone(widget.active_index)
                if choice_changed:
                    self.assertNotIn(previous_source, canvas.layerStyleOverrides())
                self.assertEqual({name: panel._node(name).itemVisibilityChecked()
                                  for name in panel.checkboxes}, checked)
                self.assertTrue(all(check.isChecked() for check in panel.checkboxes.values()))

                result = panel._distribution
                node = panel.active_raster_node()
                self.assertIs(node.parent().children()[0], node)
                renderer = node.layer().renderer()
                colors = renderer_colors(renderer)
                self.assertEqual([color.name() for color in colors],
                                 [widget.color_for_index(index) for index in range(len(result.rows))])
                if key == 'slope':
                    self.assertEqual(widget.chart_title, 'Distribución · Pendiente (D8)')
                    self.assertEqual(widget.axis_label, 'Pendiente')
                if result.categorical:
                    self.assertEqual([entry.value for entry in renderer.classes()],
                                     [row.code for row in result.rows])
                    for index, row in enumerate(result.rows):
                        self.assertEqual(widget.table.item(index, 0).text(), row.label)

                plot = widget.plot
                dialog.body_scroll.ensureWidgetVisible(plot)
                self.app.processEvents()
                box = plot.chart_rect()
                edges = plot._positions(box)
                occupied = [index for index, row in enumerate(result.rows) if row.percent > 0]
                chart_index = max(occupied, key=lambda index: edges[index + 1] - edges[index])
                chart_pos = QPointF((edges[chart_index] + edges[chart_index + 1]) / 2,
                                    box.center().y()).toPoint()
                move_mouse(plot, chart_pos)
                assert_highlight(result, chart_index, colors)
                self.assertIsNone(panel._pinned_index)
                QTest.mouseClick(plot, Qt.LeftButton, pos=chart_pos)
                self.assertEqual(panel._pinned_index, chart_index)

                table_index = next((index for index in occupied if index != chart_index), chart_index)
                cell = widget.table.item(table_index, 0)
                if table_index == chart_index:
                    panel._clear_distribution_selection()
                dialog.body_scroll.ensureWidgetVisible(widget.table)
                widget.table.scrollToItem(cell)
                self.app.processEvents()
                QTest.mouseClick(widget.table.viewport(), Qt.LeftButton,
                                 pos=widget.table.visualItemRect(cell).center())
                self.assertEqual(panel._pinned_index, table_index)
                assert_highlight(result, table_index, colors)
                QTest.keyClick(widget.table, Qt.Key_C, Qt.ControlModifier)
                self.assertEqual(QApplication.clipboard().text(),
                                 '	'.join(widget.table.item(table_index, col).text() for col in range(3)))

                point = next(cell_centres(result, chart_index))
                projected = canvas.mapSettings().mapToPixel().transform(to_map.transform(point))
                map_pixel = QPointF(projected.x(), projected.y()).toPoint()
                self.assertTrue(canvas.viewport().rect().contains(map_pixel))
                move_mouse(canvas.viewport(), map_pixel)
                wait_for(lambda: panel._selection_source == 'map' and widget.active_index == chart_index)
                self.assertEqual(panel._pinned_index, table_index)
                assert_highlight(result, chart_index, colors)
                QApplication.sendEvent(canvas.viewport(), QEvent(QEvent.Leave))
                assert_highlight(result, table_index, colors)
                if chart_index == table_index:
                    panel._clear_distribution_selection()
                QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=map_pixel)
                self.assertEqual(panel._pinned_index, chart_index)

                for camera in ('2d', '3d'):
                    viewer.view.setCurrentIndex(viewer.view.findData(camera))
                    self.app.processEvents()
                    panel._clear_distribution_selection()
                    full_raster = viewer.map.grab().toImage()
                    self.assertFalse(full_raster.isNull())
                    if camera == '3d':
                        self.assertIsNotNone(viewer.map.mesh)
                    QTest.mouseClick(canvas.viewport(), Qt.LeftButton, pos=map_pixel)
                    assert_highlight(result, chart_index, colors)
                    self.assertEqual(viewer.map.grab().toImage(), full_raster)
                    for index in (*[index for index in occupied if index != chart_index], chart_index):
                        pixel = relief_pixel(result, index)
                        if pixel is not None:
                            break
                    self.assertIsNotNone(pixel, (key, camera))
                    move_mouse(viewer.map, pixel)
                    QTest.mouseClick(viewer.map, Qt.LeftButton, pos=pixel)
                    QApplication.sendEvent(viewer.map, QEvent(QEvent.Leave))
                    self.assertEqual(panel._pinned_index, chart_index)
                    self.assertIsNone(panel._selection_source)
                    assert_highlight(result, chart_index, colors)
                    self.assertEqual(viewer.map.grab().toImage(), full_raster)

                self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(),
                                  canvas.mapSettings().destinationCrs()), bounds)
                self.assertIs(canvas.mapTool(), pan)

        dialog.morphology_button.click()
        self.assertIs(dialog._morphology_dialog, viewer)
        self.assertEqual(viewer.mode.currentText(), 'Altimetría')
        self.assertTrue(all(control.isVisible() for control in (viewer.results_toggle, viewer.chart,
                                                                viewer.table, viewer.statistics_box)))
        panel.view_3d_button.click()
        self.assertIs(dialog._morphology_dialog, viewer)
        verify_raster_layout()
        self.assertEqual((canvas.extent(), canvas.scale(), canvas.rotation(),
                          canvas.mapSettings().destinationCrs()), bounds)

    def test_free_viewer_direct_terrain_modes_load_and_follow_the_analysis_raster(self):
        from qgis.gui import QgsLayerTreeMapCanvasBridge

        from caumax_consulta import terrain_raster_panel
        from caumax_consulta.morphology_raster_view import RASTER_MODE

        plugin, window, _ = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        canvas = plugin.iface.mapCanvas()
        bridge = QgsLayerTreeMapCanvasBridge(self.project.layerTreeRoot(), canvas, canvas)
        bridge.setAutoSetupOnFirstLayer(False)
        plugin.iface.setActiveLayer.side_effect = canvas.setCurrentLayer
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)
        panel = dialog.terrain_raster_panel
        self.assertNotIn('hillshade', panel.checkboxes)
        self.assertNotIn('accumulation', panel.checkboxes)
        self.assertFalse(panel.activate_raster('accumulation'))
        self.assertTrue(all(not checkbox.isChecked() for checkbox in panel.checkboxes.values()))

        def wait_for(ready):
            for _ in range(250):
                if ready():
                    return
                QTest.qWait(20)
            self.fail(f'No se completó el cambio de ráster. {panel.status.text()}')

        dialog.morphology_button.click()
        viewer = dialog._morphology_dialog
        wait_for(lambda: viewer.data is not None)
        self.assertEqual(viewer.mode.findData('accumulation'), -1)
        viewer.select_mode('accumulation')
        self.assertEqual(viewer.mode.currentText(), 'Altimetría')
        self.assertTrue(viewer.link.visible)

        def drawn(key):
            raster = viewer.current_terrain_raster()
            return raster is not None and raster['key'] == key and raster['data'] is not None

        layers = {}
        with patch.object(terrain_raster_panel, 'results_directory', return_value=self.directory):
            panel.slope_units.setCurrentIndex(1)
            for key, label in (('slope', 'Pendiente'), ('tri', 'TRI'), ('tpi', 'TPI'),
                               ('geomorphons', 'Geomorphons'), ('direction', 'Dirección flujo D8')):
                with self.subTest(key=key):
                    viewer.mode.setCurrentText(label)
                    self.assertEqual(viewer.raster_product, key)
                    self.assertTrue(viewer.raster_mode)
                    self.assertFalse(viewer.link.visible)
                    self.assertTrue(panel.checkboxes[key].isChecked())
                    self.assertEqual(panel.active_raster_key, key)
                    self.assertEqual(panel.active_raster.currentData(), key)
                    self.assertEqual(panel.active_raster.findData('accumulation'), -1)
                    wait_for(lambda: drawn(key) and canvas.currentLayer() is panel.active_raster_node().layer())
                    raster = viewer.current_terrain_raster()
                    node = panel.active_raster_node()
                    layers[key] = node.layer()
                    self.assertIs(raster['layer'], node.layer())
                    self.assertTrue(node.isVisible())
                    self.assertEqual(node.parent().findLayers()[0].layerId(), node.layerId())
                    plugin.iface.setActiveLayer.assert_called_with(node.layer())
                    widget = panel.distribution_widget
                    self.assertEqual(widget.raster_key, key)
                    self.assertEqual(widget.table.rowCount(), len(panel._distribution.rows))
                    self.assertGreater(widget.table.rowCount(), 0)
                    if key == 'slope':
                        self.assertEqual(raster['unit'], '°')
                    self.assertFalse(viewer.chart.isVisible())
                    self.assertFalse(viewer.results_pane.isVisible())
                    self.assertFalse(viewer.status.isVisible())
                    self.assertFalse(viewer.legend.isVisible())
                    self.assertFalse(viewer.map.grab().isNull())

            slope = self.project.layerTreeRoot().findLayer(layers['slope'].id())
            slope.setItemVisibilityChecked(False)
            viewer.mode.setCurrentText('Pendiente')
            wait_for(lambda: drawn('slope') and canvas.currentLayer() is layers['slope'])
            self.assertTrue(slope.isVisible())
            self.assertIs(viewer.current_terrain_raster()['layer'], layers['slope'])

            panel.active_raster.setCurrentIndex(panel.active_raster.findData('direction'))
            self.assertEqual(viewer.mode_key, RASTER_MODE)
            wait_for(lambda: drawn('direction'))
            viewer.mode.setCurrentText('Altimetría')
            self.assertFalse(viewer.raster_mode)
            self.assertTrue(viewer.link.visible)
            self.assertEqual(viewer.mode_key, 'Altitud')
            self.assertTrue(viewer.chart.isVisible())

    def test_free_basin_precipitation_chart_exports_from_the_context_menu(self):
        from caumax_consulta.basin_hydrology_widget import _fingerprint
        from test_basin_hydrology_widget import PERIODS, result, saved_state

        plugin, window, _ = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
        self._wait(dialog)
        hydrology = dialog.basin_hydrology_widget
        means = (32.8, 42.8, 50.6, 61.07, 77.87, 99.67)
        area = dialog.analysis.area_m2
        rainfall = {str(period): result(mean, area=area) for period, mean in zip(PERIODS, means)}
        hydrology.restore(saved_state(basin_fingerprint=_fingerprint(dialog.analysis),
                                     basin_area_m2=area, p0_result=None, rainfall_results=rainfall))
        dialog.analysis_tabs.setCurrentIndex(1)
        self.app.processEvents()

        export = hydrology.precipitation_export
        self.assertTrue(hydrology.plots.isVisible())
        self.assertFalse(any(button.text() == 'Exportar XLS' for button in export.findChildren(QPushButton)))
        self.assertEqual(hydrology.plots.legend_items(), ())
        self.assertGreaterEqual(hydrology.plots.plot_layout()['qmax'], means[-1])
        _, values, charts = export.dataset()
        self.assertEqual([value for _, value in values], list(means))
        self.assertEqual([chart.title for chart in charts], ['Pd vs. T', 'T vs. Pd'])
        menu = export.menu.build_menu()
        self.addCleanup(menu.deleteLater)
        action = next(item for item in menu.actions() if item.text() == 'Exportar XLS')
        self.assertTrue(action.isEnabled())
        with patch('caumax_consulta.chart_export.QFileDialog.getSaveFileName', return_value=('', '')) as chooser:
            action.trigger()
        chooser.assert_called_once()

    def test_free_scene_opens_the_html_without_loading_morphology_layers(self):
        from caumax_consulta import view3d_controller

        plugin, window, _ = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.addCleanup(plugin._close_dialogs)
        result = free_basin_products.build_layers(self.grid(5), self.directory)
        dialog = plugin._free_basin_ready(result)
        self._wait(dialog)
        layer_ids = set(self.project.mapLayers())
        self.assertTrue(dialog.view3d_button.isEnabled())
        with (patch.object(view3d_controller, 'results_directory', return_value=self.directory / 'VISTA3D'),
              patch.object(view3d_controller.QDesktopServices, 'openUrl', return_value=True) as open_url,
              patch.object(view3d_controller.QMessageBox, 'warning') as warning,
              patch('caumax_consulta.view3d_imagery._reachable', return_value=False)):
            dialog.view3d_button.click()
            for _ in range(250):
                if dialog._view3d.task is None:
                    break
                QTest.qWait(20)
            self.assertIsNone(dialog._view3d.task)
            warning.assert_not_called()
            open_url.assert_called_once()
            html = Path(open_url.call_args.args[0].toLocalFile())
        self.assertTrue(html.is_file())
        self.assertEqual(html.name, 'Vista_3D.html')
        self.assertTrue(html.with_suffix('.json').is_file())
        self.assertEqual(set(self.project.mapLayers()), layer_ids)
        self.assertIsNone(dialog._morphology_dialog)

    def _check_free_tabs(self, dialog):
        tabs = dialog.analysis_tabs
        self.assertEqual(dialog.morphology_button.text(), 'Visor 3D')
        interpretation = dialog.runoff_interpretation
        layout = dialog.table.parentWidget().layout()
        self.assertEqual(interpretation.title(), 'Interpretación IA')
        table_position = layout.indexOf(dialog.table)
        controls = layout.itemAt(table_position + 1).layout()
        self.assertIs(controls.itemAt(0).widget(), dialog._density_manual)
        self.assertIs(controls.itemAt(1).widget(), dialog._density_threshold)
        self.assertEqual(controls.itemAt(2).widget().text(), 'Automático Pfastetter MITECO')
        self.assertIs(layout.itemAt(table_position + 2).widget(), dialog.hypsometry_widget)
        self.assertIs(layout.itemAt(layout.indexOf(dialog.hypsometry_widget) + 1).widget(),
                      dialog.course_terrain_widget)
        hypsometry = dialog.hypsometry_interpretation
        self.assertEqual(hypsometry.title(), 'Interpretación IA')
        hypso_layout = dialog.hypsometry_widget.layout()
        self.assertIs(hypso_layout.itemAt(0).widget(), dialog.hypsometry_widget.distribution)
        self.assertIs(hypso_layout.itemAt(1).widget(), dialog.hypsometry_widget.curve_title)
        self.assertIs(hypso_layout.itemAt(hypso_layout.count() - 1).widget(), hypsometry)
        self.assertIn('Percentil 90', hypsometry.answer.text())
        self.assertIn('Curva adimensional', hypsometry.answer.text())
        rasters = dialog.terrain_raster_panel
        self.assertIs(layout.itemAt(layout.indexOf(dialog.course_terrain_widget) + 1).widget(), interpretation)
        self.assertIs(layout.itemAt(layout.indexOf(interpretation) + 1).widget(), rasters)
        self.assertIs(rasters.interpretation.parentWidget(), rasters)
        self.assertIs(rasters.layout().itemAt(rasters.layout().count() - 1).widget(), rasters.interpretation)
        self.assertTrue(interpretation.isFlat())
        self.assertNotIn('\n', interpretation.answer.text())
        self.assertNotIn('Con un tiempo de concentración L de ', interpretation.answer.text())
        self.assertNotIn('Lectura local ·', interpretation.answer.text())
        self.assertEqual([tabs.tabText(i) for i in range(tabs.count())],
                         ['Morfología', 'Lluvias Máximas (Pd-T)', 'Umbral Po', 'Agroclimático', 'Escorrentía SCS'])
        self.assertTrue(all(tabs.isTabVisible(i) for i in range(tabs.count())))
        hydrology = dialog.basin_hydrology_widget
        with patch.object(dialog._po_auto_preview, 'enter') as preview, \
                patch.object(dialog._vector_map_link, 'clear') as clear, \
                patch.object(dialog._agroclimate_controller, 'enter') as climate:
            for index in (0, 1, 2, 3, 4, 0):
                tabs.setCurrentIndex(index)
                self.assertEqual(dialog.morphology_group.isVisible(), index == 0)
                for position in range(controls.count()):
                    self.assertEqual(controls.itemAt(position).widget().isVisible(), index == 0)
                self.assertEqual(interpretation.isVisible(), index == 0)
                self.assertEqual(hypsometry.isVisible(), index == 0)
                self.assertEqual(hydrology.rainfall_group.isVisible(), index == 1)
                self.assertEqual(hydrology.p0_group.isVisible(), index == 2)
                self.assertEqual(dialog._agroclimate_controller.widget.isVisible(), index == 3)
                self.assertFalse(dialog.rational_frequency_widget.isVisible())
                self.assertEqual(dialog.storm_blocks_widget.isVisible(), index == 4)
                for button in (dialog.free_rational_button, dialog.maximum_button,
                               dialog.satellite_button, dialog.hydrograph_button, dialog.hydraulics_button):
                    self.assertTrue(button.isVisible())
                if index == 2:
                    preview.assert_called_once()
                    clear.reset_mock()
                if index == 3:
                    clear.assert_called_once()
                    climate.assert_called_once()

    def _caumax_network(self, *segments):
        layer = QgsVectorLayer('LineString?crs=EPSG:25830&field=sup:integer', 'Red 10 km²', 'memory')
        features = []
        for category, coordinates in segments:
            feature = QgsFeature(layer.fields())
            feature['sup'] = category
            feature.setGeometry(QgsGeometry.fromWkt(f'LINESTRING ({coordinates})'))
            features.append(feature)
        self.assertTrue(layer.dataProvider().addFeatures(features)[0])
        layer.updateExtents()
        return layer

    def test_caumax_class_uses_the_effective_closure_and_resolves_confluences(self):
        from caumax_consulta.caumax_network import outlet_class

        layer = self._caumax_network((1, '400000 4650000,400300 4650000'),
                                     (2, '400300 4650000,400600 4650000'))
        analysis = SimpleNamespace(crs_wkt=self.crs.toWkt(), cell_width=25, cell_height=25,
                                   outlet_y=4650000, selected_x=400300, selected_y=4650000)
        for x, expected in ((400250, 1), (400300, 2), (400350, 2), (399960, None)):
            with self.subTest(x=x):
                analysis.outlet_x = x
                self.assertEqual(outlet_class(layer, analysis, self.project), expected)

    def _check_free_controls(self, dialog):
        group = dialog.resolution_group
        layout = group.layout()
        self.assertEqual(layout.indexOf(dialog.smoothing_status),
                         layout.indexOf(dialog._resolution_checks_widget) + 3)
        self.assertIs(dialog.contour_transparency.parentWidget(), dialog.original_check.parentWidget())
        self.assertTrue(dialog.smoothing_status.isHidden())
        self.assertEqual(dialog.contour_transparency.maximumWidth(), 42)
        self.assertIsNone(dialog.clear_delineation_button)
        self.assertIsNone(dialog.d8_open_button)
        labels = {button.text() for button in group.findChildren(QPushButton)}
        self.assertIn('Nuevo cierre', labels)
        self.assertTrue(labels.isdisjoint({'Borrar', 'Borrar delineado', 'Exportar D8', 'MDT local…', 'Afinar MDT…'}))
        self.assertEqual(dialog.pin_button.iconSize().width(), 14)
        modules = dialog.maximum_button.parentWidget()
        self.assertEqual(modules.title(), 'Módulos HidroCAUMAX')
        self.assertIs(dialog.free_rational_button.parentWidget(), modules)
        self.assertIs(dialog.satellite_button.parentWidget(), modules)
        self.assertIs(dialog.hydrograph_button.parentWidget(), modules)
        self.assertEqual(dialog.layout().indexOf(modules) + 1,
                         dialog.layout().indexOf(dialog._analysis_report_group))
        view3d = dialog.view3d_button
        mdt2 = dialog.resolution_checkboxes['2']
        self.assertEqual(view3d.text(), 'Escena 3D')
        self.assertIs(mdt2.parentWidget(), view3d.parentWidget())
        self.assertIs(view3d.parentWidget().parentWidget(), dialog._resolution_checks_widget)
        self.assertNotIn(view3d, dialog._resolution_action_buttons)
        original_size = dialog.size()
        principal = (dialog.satellite_button, dialog.hydrograph_button,
                     dialog.free_rational_button, dialog.maximum_button)
        buttons = (*principal, dialog.hydraulics_button)
        self.assertEqual(tuple(button.text() for button in buttons),
                         ('Satélite', 'Hidrograma', 'Método Racional', 'Consulta de máximos', 'Hidráulica'))
        enabled = tuple(button.isEnabled() for button in buttons)
        for width in (550, 430, 380):
            with self.subTest(width=width):
                dialog.resize(width, original_size.height())
                # The free-basin dialog coalesces resize work on an 80 ms timer.
                dialog.layout().activate()
                dialog._fit_rows()
                modules.layout().activate()
                self.assertEqual(dialog.width(), width)
                grid = modules.layout()
                positions = [grid.getItemPosition(grid.indexOf(button))[:2] for button in principal]
                self.assertEqual(positions, sorted(positions))
                if width >= 430:
                    self.assertEqual(positions, [(0, column) for column in range(4)])
                    self.assertEqual(list(button.x() for button in principal),
                                     sorted(button.x() for button in principal))
                    centers = [button.geometry().center().y() for button in principal]
                    self.assertLessEqual(max(centers) - min(centers), 1)
                self.assertGreater(dialog.hydraulics_button.y(), max(button.geometry().bottom() for button in principal))
                self.assertEqual(dialog.hydraulics_button.x(), dialog.satellite_button.x())
                self.assertEqual(tuple(button.isEnabled() for button in buttons), enabled)
                self.assertTrue(all(modules.rect().contains(button.geometry()) for button in buttons))
                for index, button in enumerate(buttons):
                    for following in buttons[index + 1:]:
                        self.assertFalse(button.geometry().intersects(following.geometry()))
        self.assertGreater(view3d.geometry().left(), mdt2.geometry().right())
        self.assertLessEqual(abs(view3d.geometry().center().y() - mdt2.geometry().center().y()), 1)
        self.assertTrue(all(button.width() >= button.minimumSizeHint().width()
                            for button in dialog._module_buttons))
        dialog.resize(original_size)
        with patch.object(dialog, '_new_selection_handler', return_value=True):
            dialog.new_selection_button.click()
        self.assertTrue(dialog.resolution_status.isHidden())

    def test_legacy_outlet_references_are_removed_from_a_reopened_qgis_project(self):
        from caumax_consulta.free_basin_cleanup import remove_legacy_outlet_references
        from caumax_consulta.watershed_layers import map_layers

        project = QgsProject()
        self.addCleanup(project.clear)
        project.setCrs(self.crs)
        results = self.directory / 'results'
        job = results / 'DelineadoCuenca' / 'a1234a1234a1'
        job.mkdir(parents=True)
        product = free_basin_products.build_layers(self.source, job)
        group_name = 'HidroCAUMAX · Referencias del cierre'
        root = project.layerTreeRoot()
        old = root.addGroup(group_name)
        old.setItemVisibilityChecked(False)
        for layer in map_layers(product):
            project.addMapLayer(layer, False)
            old.addLayer(layer)
        generated_ids = {node.layerId() for node in old.findLayers()}

        def private_point(name):
            path = self.directory / (name + '.shp')
            srs = osr.SpatialReference(wkt=self.crs.toWkt())
            dataset = ogr.GetDriverByName('ESRI Shapefile').CreateDataSource(str(path))
            points = dataset.CreateLayer(name, srs, ogr.wkbPoint)
            points.CreateField(ogr.FieldDefn('label', ogr.OFTString))
            feature = ogr.Feature(points.GetLayerDefn())
            feature.SetField('label', 'original')
            geometry = ogr.Geometry(ogr.wkbPoint)
            geometry.AddPoint_2D(*self.click)
            feature.SetGeometry(geometry)
            self.assertEqual(points.CreateFeature(feature), ogr.OGRERR_NONE)
            feature = points = dataset = None
            layer = project.addMapLayer(QgsVectorLayer(str(path), path.stem, 'ogr'), False)
            old.addLayer(layer)
            return layer.id()

        private_id = private_point('Cierre privado')
        edited_id = private_point('Cierre editado')
        shared_id = private_point('Cierre compartido')
        user = project.addMapLayer(QgsVectorLayer('LineString', 'Cauce del usuario', 'memory'), False)
        user_id = user.id()
        old.addLayer(user)
        root.addGroup('Referencias del cierre del usuario')
        old.addGroup('Subgrupo del usuario')
        archive = self.directory / 'legacy.qgz'
        self.assertTrue(project.write(str(archive)))
        project.clear()
        self.assertTrue(project.read(str(archive)))
        root = project.layerTreeRoot()
        edited = project.mapLayer(edited_id)
        self.assertTrue(edited.startEditing())
        feature = next(edited.getFeatures())
        self.assertTrue(edited.changeAttributeValue(feature.id(), 0, 'pendiente'))
        registry = project.layerTreeRegistryBridge()
        registry.setEnabled(False)
        root.addLayer(project.mapLayer(shared_id))
        registry.setEnabled(True)
        sources = {path: path.read_bytes() for path in (*self.directory.glob('*.shp'), product.path)}

        with patch('caumax_consulta.storage_layout.results_root', return_value=results):
            self.assertEqual(remove_legacy_outlet_references(project), 1)
            self.assertEqual(remove_legacy_outlet_references(project), 0)
        self.app.processEvents()
        self.assertIsNone(root.findGroup(group_name))
        self.assertIsNotNone(root.findGroup('Referencias del cierre del usuario'))
        self.assertIsNotNone(root.findGroup('Subgrupo del usuario'))
        self.assertFalse(root.findLayer(user_id).isVisible())
        self.assertIsNone(project.mapLayer(private_id))
        self.assertFalse(generated_ids.intersection(project.mapLayers()))
        self.assertTrue(root.findLayer(shared_id).isVisible())
        self.assertEqual(sum(node.layerId() == shared_id for node in root.findLayers()), 1)
        self.assertEqual(edited.getFeature(feature.id())['label'], 'pendiente')
        self.assertTrue(edited.isModified())
        self.assertEqual({path: path.read_bytes() for path in sources}, sources)
        edited.rollBack()

    def test_clear_and_new_outlet_remove_the_free_basin_work_and_keep_the_map(self):
        from caumax_consulta.basin_dialog import BasinDialog
        from caumax_consulta.boundary_layers import BoundaryLayers, boundary_key
        from caumax_consulta.caumax_bridge import NativeQuery
        from caumax_consulta.free_basin_cleanup import COURSE, remember_work
        from caumax_consulta.free_basin_dialog import ProjectPickerLayers
        from caumax_consulta.watershed_layers import OWNER, map_layers

        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        canvas = QgsMapCanvas(window)
        canvas.setDestinationCrs(self.crs)
        canvas.setExtent(QgsRectangle(399000, 4648000, 401000, 4651000))
        canvas.setRotation(11)
        canvas.freeze(True)
        bar = QgsMessageBar(window)
        iface = SimpleNamespace(mapCanvas=lambda:canvas, mainWindow=lambda:window, messageBar=lambda:bar)
        plugin = NativeCaumaxPlugin(iface)
        plugin._enabled = True
        plugin.free_basin_action = plugin.satellite_action = plugin.clark_action = plugin.hydraulics_action = QAction(window)
        start_layers = set(self.project.mapLayers())
        self.addCleanup(lambda: self.project.removeMapLayers(list(set(self.project.mapLayers()) - start_layers)))
        self.addCleanup(lambda: self.project.removeEntry('HidroCAUMAX', 'delineado/directorios'))
        root = self.directory/'results'
        with (patch('caumax_consulta.storage_layout.results_root', return_value=root),
              patch('caumax_consulta.free_basin_files.results_root', return_value=root),
              patch.object(ProjectPickerLayers, 'set_classification')):
            try:
                plugin._open_free_basin()
                picker = plugin._free_basin_picker
                self.app.processEvents()
                overview = next(button for button in picker.findChildren(QPushButton) if button.text() == 'Vista inicial')
                clear = picker.clear_delineation_button
                self.assertFalse(clear.icon().isNull())
                self.assertEqual(clear.height(), overview.height())
                self.assertGreater(clear.geometry().left(), overview.geometry().right())
                map_before = QgsRectangle(canvas.extent()), canvas.rotation(), canvas.mapSettings().destinationCrs()

                kept = self.project.addMapLayer(QgsVectorLayer('LineString', 'Red ajena', 'memory'))
                kept_id = kept.id()
                for index in range(2):
                    with self.subTest(operation=index):
                        job = root/'DelineadoCuenca'/f'{index+1:012x}'
                        job.mkdir(parents=True)
                        dem = Path(copyfile(self.source.dem_path, job/'mdt.tif'))
                        d8 = Path(copyfile(self.source.directions_path, job/'d8.tif'))
                        source = SimpleNamespace(analysis=self.source.analysis, dem_path=dem,
                                                 directions_path=d8, metadata={})
                        product = free_basin_products.build_layers(source, job)
                        query = NativeQuery(None, None, *self.click, self.crs, str(d8), str(dem),
                                            'Cierre libre', source_kind='free_basin')
                        key = boundary_key(source.analysis, query)
                        root_node = self.project.layerTreeRoot()
                        d8_group = root_node.addGroup('Cuenca hidrográfica · D8 · 25 m')
                        d8_group.setCustomProperty(OWNER, key)
                        d8_group.setItemVisibilityChecked(False)
                        point, _, network = map_layers(product)
                        for layer in (point, network):
                            layer.setCustomProperty(OWNER, key)
                            self.project.addMapLayer(layer, False)
                            d8_group.addLayer(layer)
                        boundary = QgsGeometry()
                        boundary.fromWkb(bytes(source.analysis.geometry_wkb))
                        outlines = BoundaryLayers()
                        outlines.update(source.analysis, query, boundary, None, degree=3,
                                        visibility={'original': True})
                        outline = Path(outlines.layers['original'].source().split('|', 1)[0])
                        self.assertTrue(outline.exists())
                        course_group = root_node.addGroup('HidroCAUMAX · Curso principal [· cierre libre]')
                        course_group.setCustomProperty(COURSE, 'course-' + key)
                        course = self.project.addMapLayer(QgsVectorLayer('LineString', 'Curso principal', 'memory'), False)
                        course.setCustomProperty(COURSE, 'course-' + key)
                        course_group.addLayer(course)
                        previous = root/'DelineadoCuenca'/f'{index+10:012x}'
                        previous.mkdir()
                        old_dem = Path(copyfile(dem, previous/'mdt.tif'))
                        remember_work(SimpleNamespace(), previous)
                        exported = job/'Copia.hidrocuenca'
                        exported.write_bytes(b'archivo guardado')
                        picker.show_reference(product)
                        QTest.qWait(20)
                        picker.x_field.setText('400300')
                        picker._mark(QgsPointXY(*self.click))
                        if index == 0:
                            clear.click()
                        else:
                            with patch.object(BasinDialog, '_start'):
                                analysis_dialog = plugin._show_free_analysis(query, picker_background=True)
                            analysis_dialog.analysis = source.analysis
                            analysis_dialog.new_selection_button.click()
                            self.assertIsNone(plugin._active_free_basin())
                            self.assertTrue(picker.isVisible())
                        self.app.processEvents()
                        self.assertEqual(set(self.project.mapLayers()) - start_layers, {kept_id})
                        self.assertFalse(dem.exists())
                        self.assertFalse(d8.exists())
                        self.assertFalse(product.path.exists())
                        self.assertFalse(outline.exists())
                        self.assertFalse(old_dem.exists())
                        self.assertTrue(exported.exists())
                        self.assertIsNone(picker._reference)
                        self.assertIsNone(picker._marker)
                        self.assertEqual(picker.x_field.text(), '')
                        self.assertIs(canvas.mapTool(), picker._pan_tool)
                        self.assertEqual((canvas.extent(), canvas.rotation(), canvas.mapSettings().destinationCrs()), map_before)
            finally:
                plugin._close_dialogs()

    def _free_analysis_plugin(self):
        from caumax_consulta import native_layers_view
        window = QMainWindow()
        canvas = QgsMapCanvas(window)
        canvas.setDestinationCrs(self.crs)
        canvas.setExtent(QgsRectangle(399000, 4648000, 401000, 4651000))
        bar = QgsMessageBar(window)
        iface = SimpleNamespace(mapCanvas=lambda:canvas, mainWindow=lambda:window,
            messageBar=lambda:bar, activeLayer=lambda:None, setActiveLayer=Mock(), layerTreeView=Mock())
        plugin = NativeCaumaxPlugin(iface)
        plugin._enabled = True
        plugin.free_basin_action = plugin.clark_action = plugin.satellite_action = QAction(window)
        plugin.hydraulics_action = QAction(window)
        held = set(self.project.mapLayers())
        for mock in (patch.object(native_layers_view, 'terrain_background'),
                     patch('caumax_consulta.caumax_network.installed_network', return_value=None),
                     patch('caumax_consulta.igme_hydrogeology_controller.IgmeHydrogeologyController._calculate'),
                     patch('caumax_consulta.clc2000_controller.Clc2000Controller._calculate'),
                     patch.object(SatelliteDialog, '_reset_dates'),
                     patch('caumax_consulta.boundary_layers.storage_directory', return_value=self.directory),
                     patch('caumax_consulta.project_native_restore._native_action',
                           side_effect=AssertionError('unexpected CAUMAX dialog'))):
            mock.start()
            self.addCleanup(mock.stop)
        return plugin, window, held

    def test_legacy_fine_grid_reopens_unchanged_until_a_coarse_grid_is_chosen(self):
        from caumax_consulta.caumax_bridge import NativeQuery
        from caumax_consulta.portable_project import save_saved_basin

        plugin, window, held = self._free_analysis_plugin()
        self.addCleanup(window.close)
        self.enterContext(patch('caumax_consulta.portable_project.results_directory', return_value=self.directory))
        for step, target in ((1, 100), (0.5, 500)):
            with self.subTest(step=step):
                source = self.grid(step)
                query = NativeQuery(None, None, *self.click, self.crs, source.directions_path,
                                    source.dem_path, 'Cierre libre', source_kind='free_basin')
                variant = dict(analysis=source.analysis, query=query,
                               smoothing_state=dict(original_checked=True, smooth_checked=False, degree=3))
                key = str(step)
                option = dict(key=key, resolution=step, label='MDT ' + key, provider='IGN', available=True)
                state = dict(active_key=key, options=[option], variants={key: variant})
                legacy = SimpleNamespace(**variant, resolution_state=state)
                saved = save_saved_basin(legacy, self.directory / f'legacy-{key}.hidrocuenca')
                project = unpack_project(saved)
                try:
                    with patch.object(free_basin, 'build_free_basin', return_value=self.grid(target)) as build:
                        dialog = open_native_session(plugin, project.saved, project=project)
                        self._wait(dialog)
                        build.assert_not_called()
                        self.assertEqual(dialog._active_resolution_key, key)
                        self.assertEqual(dialog.analysis.cell_width, step)
                        self.assertTrue(dialog.cell_grid_check.isChecked())
                        self.assertEqual(tuple(dialog.resolution_checkboxes), ('500', '100', '25', '5', '2'))
                        self.assertIsNone(dialog._resolution_buttons.checkedButton())
                        dialog.resolution_checkboxes[str(target)].click()
                        self._wait(dialog)
                        build.assert_called_once()
                        self.assertEqual(build.call_args.kwargs['step'], target)
                        self.assertEqual(build.call_args.args[:2], self.click)
                        self.assertEqual(dialog.analysis.cell_width, target)
                        self.assertTrue(dialog.resolution_checkboxes[str(target)].isChecked())
                        self.assertTrue(dialog.cell_grid_check.isChecked())
                finally:
                    plugin._close_dialogs()
                    self.project.removeMapLayers(list(set(self.project.mapLayers()) - held))
                    QTest.qWait(80)

    def test_stop_cancels_the_requested_grid_and_its_followup_calculation(self):
        plugin, window, held = self._free_analysis_plugin()
        try:
            dialog = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
            self._wait(dialog)
            controller = dialog._resolution_controller
            cancel = dialog.cancel_delineation_button
            canvas = plugin.iface.mapCanvas()
            original, extent = dialog.analysis, canvas.extent()
            pending = Mock()

            def start_download(*_):
                pending.generation = controller._generation
                controller._task = pending

            with patch.object(controller, '_start_build', side_effect=start_download):
                dialog.resolution_checkboxes['5'].click()
                self.assertTrue(cancel.isEnabled())
                cancel.click()
                pending.cancel.assert_called_once()
                controller._apply_finished(pending, True)
                self.assertTrue(dialog.resolution_checkboxes['25'].isChecked())
                self.assertIs(dialog.analysis, original)

            draft = Mock()
            def start_surface():
                draft.generation = dialog._surface_generation
                dialog._surface_task = draft

            with patch.object(free_basin, 'build_free_basin', return_value=self.grid(5)), \
                    patch.object(dialog, '_start_surface_recalculation', side_effect=start_surface):
                dialog.resolution_checkboxes['5'].click()
                for _ in range(150):
                    if dialog._surface_task is draft:
                        break
                    QTest.qWait(20)
                self.assertIs(dialog._surface_task, draft)
                self.assertEqual(dialog._active_resolution_key, '5')
                self.assertTrue(cancel.isEnabled())
                cancel.click()
                draft.cancel.assert_called_once()
                dialog._surface_finished(draft, True)

            self.assertEqual(controller.active_key, '25')
            self.assertTrue(dialog.resolution_checkboxes['25'].isChecked())
            self.assertEqual(dialog.analysis.geometry_wkb, original.geometry_wkb)
            self.assertTrue(dialog.table.isEnabled())
            self.assertFalse(cancel.isEnabled())
            self.assertTrue(dialog.resolution_progress.isHidden())
            self.assertIn('Delineado cancelado', dialog.resolution_status.text())
            self.assertEqual(canvas.extent(), extent)
        finally:
            plugin._close_dialogs()
            window.close()
            self.project.removeMapLayers(list(set(self.project.mapLayers()) - held))

    def test_active_grid_goes_to_both_tools_and_survives_reopen(self):
        plugin, window, held = self._free_analysis_plugin()
        try:
            d = plugin._free_basin_ready(free_basin_products.build_layers(self.source, self.directory))
            self._wait(d)
            self.assertEqual(d._active_resolution_key, '25')
            self.assertEqual(tuple(d.resolution_checkboxes), ('500', '100', '25', '5', '2'))
            for key in ('500', '100'):
                self.assertTrue(d.resolution_checkboxes[key].isEnabled())
                self.assertEqual(d.resolution_checkboxes[key].text(), f'{key}x{key}m')
            self.assertIsNone(d.findChild(QPushButton, 'HidroCAUMAXAfinarMDT'))
            self.assertIsNone(d.query.flow)
            self._check_free_tabs(d)
            self._check_free_controls(d)
            self.assertFalse(d.maximum_button.isEnabled())
            self.assertFalse(d.free_rational_button.isEnabled())
            self.assertTrue(d.hydraulics_button.isEnabled())
            with patch.object(plugin, '_show_hydraulics') as hydraulics:
                d.hydraulics_button.click()
                hydraulics.assert_called_once_with(preferred=d)
            x, y = d.analysis.outlet_x, d.analysis.outlet_y
            line = f'{x - 100} {y},{x + 100} {y}'
            black = self.project.addMapLayer(self._caumax_network((1, line)), False)
            self.assertTrue(d.free_rational_button.isEnabled())
            self.assertFalse(d.maximum_button.isEnabled())
            self.project.removeMapLayer(black)
            self.assertFalse(d.free_rational_button.isEnabled())
            violet = self.project.addMapLayer(self._caumax_network((2, line)), False)
            violet_id = violet.id()
            self.assertTrue(d.maximum_button.isEnabled())
            self.assertFalse(d.free_rational_button.isEnabled())
            self.assertTrue(d.report_button.isVisible())
            self.assertTrue(d.open_project_button.isVisible())
            from caumax_consulta.basin_hydrology import basin_fingerprint
            climate = dict(period=25., factor=1.1, fingerprint=basin_fingerprint(d.analysis),
                           rcp='RCP4.5', horizon='2041-2070', valid_fraction=1.,
                           sources=[self.source.dem_path]*2)
            self.assertEqual(d._climate_panel._context()[1],25)
            d._climate_panel._apply_handler(climate)
            self.assertEqual(d._free_climate.selection()['factor'],1.1)
            d.basin_hydrology_widget.period_spin.setValue(5)
            self.assertIsNone(d._climate_panel._context())
            self.assertIsNone(d._free_climate.selection())
            with self.assertRaises(ValueError):
                d._free_climate.select(climate)
            d.basin_hydrology_widget.period_spin.setValue(25)
            d.set_free_flow(dict(period=25., flow=3.14))
            self.assertIsNone(d.query.flow)
            self.assertIn('3,14', d.rational_frequency_widget.heading.text())
            d.morphology_button.click()
            morph = d._morphology_dialog
            def wait_for_morphology():
                for _ in range(200):
                    QTest.qWait(20)
                    if morph.task is None:
                        break
                self.assertIsNotNone(morph.data, morph.status.text())
                self.assertIs(morph.analysis,d.analysis)
                self.assertEqual(morph.data.area,d.analysis.area_m2)
            wait_for_morphology()
            morph.table.selectRow(0)
            self.assertEqual(morph.selected,0)
            morph.select_mode('TRI de Riley')
            from caumax_consulta.morphology_charts import export
            for extension in ('pdf','csv'):
                path = self.directory/('morph.'+extension)
                export(path,morph.data,d.analysis)
                self.assertGreater(path.stat().st_size,500)
            with patch('caumax_consulta.basin_maximum._source_paths',return_value=['']*6):
                d.maximum_button.click()
                self.assertEqual(d._maximum_dialog.view.snapshot()['flows'],[None]*6)
                d._maximum_dialog.close()
            self.assertIn('3,14', d.rational_frequency_widget.heading.text())
            from caumax_consulta.reach_sources import sources
            self.assertTrue(any(q.peak == 3.14 and 'Cierre libre' in q.label for q in sources(plugin)))
            self.assertIsNone(d.d8_open_button)
            self._check_consumers(plugin, d)
            self.assertTrue(d.cell_grid_check.isChecked())
            d.cell_grid_check.setChecked(False)
            fine = self.grid(5)
            with patch.object(free_basin, 'build_free_basin', return_value=fine) as build:
                d.resolution_checkboxes['5'].click()
                self._wait(d)
                self.assertEqual(build.call_args.args[:2], self.click)
                self.assertTrue(build.call_args.kwargs['standalone'])
                self.assertEqual(d.analysis.cell_width, 5.)
                self.assertTrue(d.cell_grid_check.isChecked())
                self.assertIsNotNone(d._grid)
                wait_for_morphology()
                self.assertEqual(morph.mode.currentText(), 'TRI')
                morph.close()
                self.assertIsNone(d._free_flow)
                self.assertFalse(any('Cierre libre' in q.label for q in sources(plugin)))
                self._check_consumers(plugin, d, toolbar=True)
                self.assertTrue(d.hypsometry_widget.use_outlet_minimum)
                d.hypsometry_widget.distribution.outlet_minimum_check.click()
                d.resolution_checkboxes['25'].click()
                self._wait(d)
                build.assert_called_once()
                self.assertFalse(d.hypsometry_widget.use_outlet_minimum)
                self.assertFalse(d.cell_grid_check.isChecked())
                self.assertIsNone(d._grid)
            self._check_consumers(plugin, d)
            self.assertEqual(d._free_flow['result']['flow'], 3.14)
            d._free_climate.select(climate)
            from caumax_consulta.hidromet_rainfall import load_package
            station = dict(package=load_package(Path(__file__).parent/'fixtures'/'hidromet.hidromet'),
                           choice='mean', period=25., manual=110.)
            d._saved_hidromet = station
            with patch('caumax_consulta.basin_maximum._sample', side_effect=[None,2.,3.,4.,5.,6.]):
                d.maximum_button.click()
                d._maximum_dialog.view.period_spin.setValue(35)
                d._maximum_dialog.close()
            # Keep the existing .hidrocuenca ID for Umbral Po even though
            # the visible position has moved from fourth to third.
            with patch.object(d._po_auto_preview, 'enter'):
                d.analysis_tabs.setCurrentIndex(2)
            saved = d.save_project(self.directory / 'cuenca.hidrocuenca')
            plugin._release_satellite()
            plugin._close_dialogs()
            self.project.removeMapLayers(list(set(self.project.mapLayers())-held-{violet_id}))
            for path in (self.source.dem_path, self.source.directions_path):
                Path(path).rename(path+'.old')
            project = unpack_project(saved)
            self.assertEqual(project.tab, 3)
            self.assertFalse(project.saved.smoothing_state['hypsometry_outlet_minimum'])
            d = open_native_session(plugin, project.saved, project=project)
            self._wait(d)
            self.assertFalse(d.hypsometry_widget.use_outlet_minimum)
            self.assertFalse(d.cell_grid_check.isChecked())
            self.assertEqual(d.analysis_tabs.currentIndex(), 2)
            self.assertTrue(d.basin_hydrology_widget.p0_group.isVisible())
            self._check_free_tabs(d)
            # Section IDs retain their meaning after tabs are reordered.
            from dataclasses import replace
            with patch('caumax_consulta.portable_project.restore_map'), \
                    patch('caumax_consulta.portable_project.restore_panels'), \
                    patch.object(d._agroclimate_controller, 'enter'):
                for code, position in ((2, 0), (4, 4), (5, 3), (0, 0)):
                    replace(project, tab=code, po_previews=()).restore_view(d)
                    self.assertEqual(d.analysis_tabs.currentIndex(), position)
            self.assertEqual((d.query.x, d.query.y), self.click)
            self.assertTrue(Path(d.query.dem_path).is_file())
            self.assertTrue(Path(d.query.directions_path).is_file())
            from caumax_consulta.watershed_layers import OWNER
            self.assertFalse(any(group.customProperty(OWNER, '') for group in
                                 self.project.layerTreeRoot().findGroups(recursive=True)))
            self.assertEqual(d._free_flow['result']['flow'], 3.14)
            self.assertEqual(d._free_climate.selection()['factor'],1.1)
            self.assertEqual(d._saved_hidromet,station)
            self.assertEqual(d._storm_inputs['precipitation_mm'],110.)
            self.assertIn('HidroMET',d.storm_blocks_widget.source_label.text())
            with patch('caumax_consulta.basin_maximum._sample', return_value=None) as sample:
                d.maximum_button.click()
                sample.assert_not_called()
                self.assertEqual(d._maximum_dialog.view.period_spin.value(),35)
                d._maximum_dialog.refresh.click()
                self.assertEqual(d._maximum_dialog.view.snapshot()['flows'],[None,2.,3.,4.,5.,6.])
                self.assertIn('Sin datos',d._maximum_dialog.header.text())
                d._maximum_dialog.close()
            self.assertTrue(any(q.peak==4. and 'SNCZI' in q.label for q in sources(plugin)))
            self.assertIsNone(d.query.flow)
            self.assertIsNotNone(d.rational_frequency_widget.frequency)
            from caumax_consulta.reports import build_report_html
            html = build_report_html(d.analysis, d.query, smoothing_state=d.get_smoothing_state())
            self.assertIn('CIERRE LIBRE', html)
            self.assertIn('Último cálculo IC-5.2', html)
            self.assertIn('SNCZI · celda del clic',html)
            self.assertNotIn('Caudal CAUMAX original', html)
            self._check_consumers(plugin, d, toolbar=True)
            tables = {layer.customProperty('HidroCAUMAX/free_table'): layer.geometryType()
                      for layer in self.project.mapLayers().values()
                      if layer.customProperty('HidroCAUMAX/free_table')}
            self.assertEqual(tables, {})
        finally:
            plugin._release_satellite()
            plugin._close_dialogs()
            self.project.removeMapLayers(list(set(self.project.mapLayers())-held))
            window.close()
            QTest.qWait(80)
