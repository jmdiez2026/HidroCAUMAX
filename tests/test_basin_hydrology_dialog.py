"""Real Qt dialog lifecycle for basin means; hold only raster task scheduling.

The fixture module is imported as a module, so unittest does not rediscover its
TestCase here. Dialogs, signals, QgsTask bodies and portable sessions are real.
"""
from copy import deepcopy
import json
from dataclasses import replace
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from osgeo import gdal
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsRectangle

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_drainage_dialog as fixture

from caumax_consulta.basin_hydrology import basin_fingerprint, PO_SOURCE_FILES
from caumax_consulta.basin_hydrology_controller import _MeanTask
from caumax_consulta.consultation_paths import (
    CONSULTATION_FILTER, OPEN_PROJECT_FILTER, CONSULTATION_FOLDER, DEFAULT_CONSULTATION_FILENAME,
    REPORT_FOLDER, DEFAULT_REPORT_FILENAME,
    consultation_directory, default_consultation_path,
    report_directory, default_report_path,
)
from caumax_consulta.course_terrain import CENTRAL_SLOPE, MEAN_SLOPE
from caumax_consulta.parameter_schema import (
    MORPHOLOGY_TABLE_METRICS, interpret_value, morphology_table_label, morphology_table_value,
)
from caumax_consulta.session_store import load_session, save_session
from caumax_consulta.terrain import analyze_basin


PERIODS = (2, 5, 10, 25, 100, 500)


class BasinHydrologyDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.DrainageDialogTests.setUpClass.__func__(cls)

    def raster(self, *args, **kwargs):
        return fixture.DrainageDialogTests.raster(self, *args, **kwargs)

    def make_dialog(self, saved=None):
        return fixture.DrainageDialogTests.make_dialog(self, saved)

    def setUp(self):
        fixture.DrainageDialogTests.setUp(self)
        self.manager = SimpleNamespace(tasks=[])
        self.manager.addTask = self.manager.tasks.append
        po_paths = {key: str(self.folder / name) for key, name in PO_SOURCE_FILES.items()}
        self.sources = {'p0': po_paths['adr100'], 'po_sources': po_paths,
                        'rainfall': {str(period): f'rain-{period}.tif' for period in PERIODS}}
        self.task_patch = patch('caumax_consulta.basin_hydrology_controller.QgsApplication.taskManager',
                                return_value=self.manager)
        self.source_patch = patch('caumax_consulta.basin_hydrology.source_paths',
                                  return_value=deepcopy(self.sources))
        self.task_patch.start()
        self.resolve_sources = self.source_patch.start()
        self.addCleanup(self.task_patch.stop)
        self.addCleanup(self.source_patch.stop)

    def tearDown(self):
        fixture.DrainageDialogTests.tearDown(self)

    def stats(self, mean=25.0, *, analysis=None, valid=1.0, covered=1.0, path='mean-source.tif'):
        analysis = self.analysis if analysis is None else analysis
        if mean is None:
            valid = 0.0
        return dict(source_path=path, mean_mm=mean, basin_area_m2=analysis.area_m2,
                    covered_area_m2=analysis.area_m2 * covered,
                    valid_area_m2=analysis.area_m2 * valid,
                    coverage_fraction=covered, valid_fraction=valid, pixel_count=4,
                    status='unavailable' if mean is None else 'partial' if valid < 1 else 'ok',
                    notes=['Promedio sobre el área válida, sin β.'])

    def publish(self, task, side_effect):
        with patch('caumax_consulta.basin_hydrology.basin_raster_mean', side_effect=side_effect) as mean:
            task.finished(task.run())
        return mean

    def seed_results(self, dialog=None, mean=20.0):
        dialog = self.dialog if dialog is None else dialog
        dialog.basin_hydrology_widget.set_result('po_sources', {
            'p0': self.stats(mean, analysis=dialog.analysis, path=self.sources['po_sources']['adr100']),
            'po_miteco': self.stats(mean + 1, analysis=dialog.analysis,
                                    path=self.sources['po_sources']['miteco500'])})
        dialog.basin_hydrology_widget.set_result('rainfall', {
            str(period): self.stats(mean + index, analysis=dialog.analysis)
            for index, period in enumerate(PERIODS)})
        return dialog.basin_hydrology_widget.snapshot()

    def course_fixture(self, resolution, heights):
        directions = np.zeros((5, 5), dtype=np.uint8)
        directions[4, :2] = 1  # Two eastward steps, then two northward steps to the closure.
        directions[3:5, 2] = 64
        elevations = np.full((5, 5), heights[0], dtype=np.float32)
        elevations[2, 2], elevations[3, 2], elevations[4, 2], elevations[4, 1], elevations[4, 0] = heights
        d8 = self.raster(f'course-{resolution}-d8.tif', directions, gdal.GDT_Byte, 255)
        dem = self.raster(f'course-{resolution}-dem.tif', elevations, gdal.GDT_Float32, -9999)
        for path in (d8, dem):
            dataset = gdal.Open(str(path), gdal.GA_Update)
            dataset.SetGeoTransform((self.query.x - 2.5 * resolution, resolution, 0,
                                     self.query.y + 2.5 * resolution, 0, -resolution))
            dataset = None
        query = replace(self.query, directions_path=str(d8), dem_path=str(dem))
        return analyze_basin(d8, dem, query.x, query.y), query

    def test_snczi_morphology_and_linked_terrain_profile_coexist_with_qci(self):
        dialog = self.dialog
        heights = [100, 102, 108, 119, 135]
        dialog.analysis, dialog.query = self.course_fixture(25, heights)
        flows = [12, 24, 36, 48, 60, 72]
        paths = [str(self.raster(f'q{period}.tif', np.full((5, 5), flow), gdal.GDT_Float32, -9999))
                 for period, flow in zip(PERIODS, flows)]
        with patch('caumax_consulta.flow_quantiles._source_paths', return_value=paths):
            dialog._display_analysis()
        dialog.show()
        self.canvas.resize(400, 400)
        x, y = dialog.query.x, dialog.query.y
        self.canvas.setExtent(QgsRectangle(x - 100, y - 100, x + 100, y + 100))
        self.canvas.show()
        self.app.processEvents()

        values = dict(dialog.analysis.values, cell_resolution=(25, 25))
        slopes = [2 / 25, 8 / 50, 17 / np.hypot(25, 25), 27 / 50, 16 / 25]
        self.assertAlmostEqual(values[MEAN_SLOPE], np.mean(slopes))
        self.assertAlmostEqual(values[CENTRAL_SLOPE], np.mean(slopes[1:-1]))
        self.assertEqual(dialog.table.rowCount(), len(MORPHOLOGY_TABLE_METRICS))
        for row, metric in enumerate(MORPHOLOGY_TABLE_METRICS):
            with self.subTest(metric=metric.key):
                self.assertEqual(dialog.table.item(row, 0).text(), morphology_table_label(metric))
                self.assertEqual(dialog.table.item(row, 1).text(),
                                 morphology_table_value(metric.key, values.get(metric.key)))
                self.assertEqual(dialog.table.item(row, 2).text(),
                                 interpret_value(metric.key, values.get(metric.key), values))

        dialog.analysis_tabs.setCurrentIndex(0)
        self.app.processEvents()
        profile = dialog.course_terrain_widget
        self.assertTrue(profile.isVisible())
        np.testing.assert_allclose(profile.rows[:, 0], np.arange(5) * .025)
        np.testing.assert_allclose(profile.heights, heights)
        self.assertEqual(profile.axis_title, 'Altitud (m)')
        altitude_limits = profile.limits[2:]
        self.assertEqual(altitude_limits, (100, 135))
        profile.central_check.click()
        np.testing.assert_allclose(profile.limits[:2], (0, .1))
        np.testing.assert_allclose(profile.central_stations[[0, -1]], (.010, .085))
        self.assertEqual(profile.limits[2:], altitude_limits)
        profile.slope_check.click()
        self.assertTrue(profile.central_check.isChecked())
        self.assertEqual(profile.axis_title, 'Pendiente (m/m)')
        np.testing.assert_allclose(profile.limits[:2], (0., .1))
        np.testing.assert_allclose(profile.slopes, slopes)
        profile.plot.resize(580, 280)
        point = profile.plot.xy(profile.rows[1, 0], profile.values[1]).toPoint()
        QTest.mouseClick(profile.plot, Qt.LeftButton, pos=point)
        self.assertEqual(profile.selected, 1)
        self.assertFalse(profile._marker.childItems())
        self.assertIn('Abscisado 0,025 km', profile.details(profile.selected))
        x, y = profile.rows[3, 1:]
        pixel = self.canvas.getCoordinateTransform().transform(float(x), float(y))
        QTest.mouseClick(self.canvas.viewport(), Qt.LeftButton,
                         pos=QPoint(round(pixel.x()), round(pixel.y())))
        self.assertEqual(profile.selected, 3)

        dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(2))
        self.app.processEvents()
        quantiles = dialog.quantiles_widget
        self.assertTrue(quantiles.table.isVisible())
        self.assertEqual(quantiles.snapshot()['flows'], flows)
        self.assertEqual(quantiles.table.item(4, 1).text(), '60')
        qci_profile = quantiles.course_profile
        self.assertTrue(qci_profile.isVisible())
        task = qci_profile._task
        self.assertIn(task, self.manager.tasks)
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        self.assertEqual(qci_profile._flows, [60] * len(heights))

        from zipfile import ZipFile
        dialog.analysis_tabs.setCurrentIndex(0)
        self.seed_results(dialog)
        dialog.resize(380, 600)
        self.app.processEvents()
        for check, button in ((dialog.hypsometry_widget.dimensionless_check,
                               dialog.hypsometry_widget.export.button),
                              (profile.slope_check, profile.export.button)):
            self.assertIs(button.parentWidget(), check.parentWidget())
            self.assertLess(check.geometry().right(), button.x())
            self.assertLessEqual(abs(button.geometry().center().y()
                                     - check.geometry().center().y()), 1)
            self.assertLessEqual(button.geometry().right(), button.parentWidget().rect().right())
        for control, name, chart_count in (
                (dialog.hypsometry_widget.export, 'Hipsometría', 1),
                (profile.export, 'Perfil', 1),
                (dialog.basin_hydrology_widget.precipitation_export, 'Pd-T', 2)):
            with self.subTest(export=name):
                dialog.analysis_tabs.setCurrentIndex(1 if name == 'Pd-T' else 0)
                self.app.processEvents()
                button = control.button
                self.assertTrue(button.isVisible())
                self.assertTrue(button.isEnabled())
                self.assertEqual(button.text(), 'Exportar XLS')
                path = self.folder / (name + '.xlsx')
                with patch('caumax_consulta.chart_export.QFileDialog.getSaveFileName',
                           return_value=(str(path), 'Libro de Excel (*.xlsx)')), \
                        patch.object(self.manager, 'addTask', return_value=1) as submit:
                    button.click()
                export_task = submit.call_args.args[0]
                self.assertTrue(export_task.run(), export_task.error)
                export_task.finished(True)
                with ZipFile(path) as book:
                    charts = [book.read(part) for part in book.namelist()
                              if part.startswith('xl/charts/chart')]
                    self.assertEqual(len(charts), chart_count)
                    self.assertTrue(all(b'Datos!$' in chart for chart in charts))

    def test_consultation_paths_create_the_qgis_profile_folder_and_exact_qci_filename(self):
        profile_root = self.folder / 'QGIS3' / 'profiles' / 'default'
        destination = default_consultation_path(profile_root)
        expected = profile_root / 'HidroCAUMAX' / 'ConsultaMapasMaximos'
        self.assertEqual(consultation_directory(profile_root), expected)
        self.assertTrue(expected.is_dir())
        self.assertEqual(expected.name, CONSULTATION_FOLDER)
        self.assertEqual(destination.parent, expected)
        self.assertEqual(destination.name,
                         'Consulta_Mapas_Caudales_Máximos_naturales (Qci-n).hidrocuenca')
        self.assertEqual(destination.name, DEFAULT_CONSULTATION_FILENAME)

    def test_save_and_open_consultation_choosers_use_same_default_project_folder(self):
        dialog = self.dialog
        folder = self.folder / 'HidroCAUMAX' / CONSULTATION_FOLDER
        folder.mkdir(parents=True)
        proposed = folder / DEFAULT_CONSULTATION_FILENAME
        with patch('caumax_consulta.basin_dialog.default_consultation_path',
                   return_value=proposed) as default_path, \
             patch('caumax_consulta.basin_dialog.QFileDialog.getSaveFileName',
                   return_value=('', CONSULTATION_FILTER)) as chooser:
            dialog._choose_save_project()
        default_path.assert_called_once_with()
        chooser.assert_called_once_with(
            dialog, 'Guardar Consulta', str(proposed), CONSULTATION_FILTER)
        with patch('caumax_consulta.basin_dialog.consultation_directory',
                   return_value=folder) as directory, \
             patch('caumax_consulta.basin_dialog.QFileDialog.getOpenFileName',
                   return_value=('', CONSULTATION_FILTER)) as chooser:
            dialog._choose_open_project()
        directory.assert_called_once_with()
        chooser.assert_called_once_with(
            dialog, 'Abrir Consulta', str(folder), OPEN_PROJECT_FILTER)
        # A suffixless filename gets the portable extension.
        with patch('caumax_consulta.basin_dialog.default_consultation_path',
                   return_value=proposed), \
             patch('caumax_consulta.basin_dialog.QFileDialog.getSaveFileName',
                   return_value=(str(folder / 'personalizada'), CONSULTATION_FILTER)), \
             patch.object(dialog, 'save_project') as save:
            dialog._choose_save_project()
        save.assert_called_once_with(str(folder / 'personalizada.hidrocuenca'))

    def test_external_means_keep_cedex_on_save_reload_and_delete(self):
        dialog = self.dialog
        original = self.seed_results()
        widget = dialog.basin_hydrology_widget
        widget._edit_rainfall({2: 0., 25: 51.123456, 100: 24.})
        destination = default_consultation_path(self.folder / 'QGIS3' / 'profiles' / 'default')
        save_session(destination, dialog.analysis, dialog.query, dialog.get_smoothing_state())
        restored = load_session(destination).smoothing_state['basin_hydrology']
        self.assertEqual(restored['rainfall_overrides'], {'2': 0., '25': 51.123456, '100': 24.})
        self.assertEqual(restored['rainfall_results'], original['rainfall_results'])
        widget.restore(restored)
        self.assertEqual(widget.rainfall_table.item(0, 4).text(), '0,00')
        self.assertEqual(widget.rainfall_table.item(3, 4).text(), '51,12')
        self.assertEqual(widget.rainfall_table.item(4, 4).text(), '24,00')
        widget.rainfall_table.setCurrentCell(3, 4)
        QTest.keyClick(widget.rainfall_table, Qt.Key_Delete)
        self.assertEqual(widget.rainfall_table.item(3, 4).text(), '')
        self.assertEqual(widget.rainfall_table.item(3, 1).text(), '23,00')

    def test_plain_named_json_retains_full_query_parameters_and_hydrology(self):
        dialog = self.dialog
        seeded = self.seed_results()
        destination = default_consultation_path(self.folder / 'QGIS3' / 'profiles' / 'default')
        state = dialog.get_smoothing_state()
        saved_path = save_session(destination, dialog.analysis, dialog.query, state)
        self.assertEqual(saved_path, destination)
        raw = json.loads(destination.read_text(encoding='utf-8'))
        self.assertEqual(raw['schema'], 'caumax-consulta')
        self.assertIn('values', raw['analysis'])
        self.assertIn('diagnostics', raw['analysis'])
        self.assertIn('main_course_wkb', raw['analysis'])
        self.assertIn('grid_wkb', raw['analysis'])
        self.assertIn('flow_quantiles', raw['smoothing_state'])
        self.assertIn('geometry_wkb', raw['smoothing_state'])
        self.assertIn('basin_hydrology', raw['smoothing_state'])
        restored = load_session(destination)
        self.assertEqual(restored.analysis.values, dialog.analysis.values)
        self.assertEqual(restored.query, dialog.query)
        self.assertEqual(restored.smoothing_state['basin_hydrology'], seeded)

    def test_default_qcin_report_folder_is_created_under_active_qgis_profile(self):
        profile_root = self.folder / 'QGIS3' / 'profiles' / 'default'
        destination = default_report_path(profile_root)
        expected = profile_root / 'HidroCAUMAX' / 'Informes'
        self.assertEqual(report_directory(profile_root), expected)
        self.assertTrue(expected.is_dir())
        self.assertEqual(expected.name, REPORT_FOLDER)
        self.assertEqual(destination.parent, expected)
        self.assertEqual(destination.name,
                         'Informe_Consulta_Máximos_Naturales (Qci-n).pdf')
        self.assertEqual(destination.name, DEFAULT_REPORT_FILENAME)

    def test_informe_pdf_chooser_suggests_qcin_filename_and_keeps_generation(self):
        from caumax_consulta import reports
        profile_root = self.folder / 'QGIS3' / 'profiles' / 'default'
        proposed = default_report_path(profile_root)
        with patch.object(reports, 'default_report_path', return_value=proposed) as path:
            with patch.object(reports.QFileDialog, 'getSaveFileName',
                              return_value=(str(proposed), 'Archivos PDF (*.pdf)')) as chooser:
                with patch.object(reports, 'generate_basin_pdf',
                                  return_value=proposed) as generate:
                    saved = reports.ask_basin_pdf(
                        self.dialog, self.dialog.analysis, self.dialog.query,
                        smoothing_state=self.dialog.get_smoothing_state())
        path.assert_called_once_with()
        chooser.assert_called_once_with(
            self.dialog, 'Informe completo de consulta de caudales SNZI',
            str(proposed), 'Archivos PDF (*.pdf)')
        self.assertEqual(saved, proposed)
        self.assertTrue(generate.call_args.kwargs['open_after'])
        self.assertEqual(generate.call_args.args[0], proposed)

    def test_automatic_rainfall_without_selected_po_publishes_only_current_basin(self):
        dialog = self.dialog
        before_query = dialog.query
        self.assertFalse(hasattr(dialog.basin_hydrology_widget, 'p0_button'))
        self.assertFalse(hasattr(dialog.basin_hydrology_widget, 'rainfall_button'))
        # Simulate the automatic callback scheduled after the native basin is ready.
        dialog._auto_hydrology_timer.start(0)
        QTest.qWait(30)
        # The independent HYSOGs summary also uses the QGIS task manager.
        mean_tasks = [task for task in self.manager.tasks if isinstance(task, _MeanTask)]
        self.assertEqual(len(mean_tasks), 1)
        task = mean_tasks[0]
        self.assertEqual(task.kind, 'rainfall')
        self.assertIs(task.analysis, dialog.analysis)
        self.assertEqual(task.key, basin_fingerprint(dialog.analysis))
        self.assertFalse(dialog.report_button.isEnabled())
        self.assertFalse(dialog.save_project_button.isEnabled())
        self.assertFalse(dialog.drainage_prepare_button.isEnabled())
        self.assertTrue(dialog.basin_hydrology_widget.cancel_button.isVisibleTo(dialog.basin_hydrology_widget))
        paths = []
        def values(analysis, path, **kwargs):
            self.assertIs(analysis, dialog.analysis)
            paths.append(path)
            return self.stats(0. if path == self.sources['p0'] else 10. + len(paths),
                              path=path)
        self.publish(task, values)
        self.assertEqual(paths, [self.sources['rainfall'][str(period)] for period in PERIODS])
        state = dialog.get_smoothing_state()['basin_hydrology']
        self.assertIsNone(state['p0_result'])
        self.assertIsNone(state['po_miteco_result'])
        self.assertEqual(state['po_source'], 'none')
        self.assertEqual(list(state['rainfall_results']), [str(period) for period in PERIODS])
        self.assertTrue(dialog.report_button.isEnabled())
        self.assertTrue(dialog.save_project_button.isEnabled())
        dialog._calculate_auto_basin_hydrology()
        mean_tasks = [task for task in self.manager.tasks if isinstance(task, _MeanTask)]
        self.assertEqual(mean_tasks, [task], 'No duplicate automatic work')
        self.assertEqual(dialog.query, before_query)
        self.assertEqual((dialog.query.flow, dialog.query.period), (12.0, 100))

    def test_busy_blocks_save_report_and_direct_output_without_opening_a_chooser(self):
        dialog = self.dialog
        dialog._calculate_basin_hydrology('both')
        QTest.qWait(30)
        self.assertFalse(dialog.report_button.isEnabled())
        self.assertFalse(dialog.save_project_button.isEnabled())
        with patch('caumax_consulta.basin_dialog.QFileDialog.getSaveFileName') as chooser:
            dialog._choose_save_project()
        chooser.assert_not_called()
        with self.assertRaisesRegex(ValueError, 'P₀|precipitación'):
            dialog._state_for_output()
        self.assertFalse(dialog._saving_project)
        self.assertTrue(dialog._basin_hydrology_busy())

    def test_initial_morphometry_and_no_po_source_until_user_selects(self):
        dialog = self.dialog
        widget = dialog.basin_hydrology_widget
        self.assertEqual(dialog.analysis_tabs.tabText(dialog.analysis_tabs.currentIndex()), 'Morfometría')
        self.seed_results()
        self.assertEqual(widget.selected_po_source(), 'none')
        self.assertEqual(set(widget.po_source_checks), {'adr100', 'miteco500', 'internal', 'siose', 'external'})
        self.assertFalse(any(c.isChecked() for c in widget.po_source_checks.values()))
        self.assertTrue(all(c.isEnabled() for c in widget.po_source_checks.values()))
        self.assertEqual(dialog.rational_p0_input(), (basin_fingerprint(dialog.analysis), 'none', None))
        selected_resolution = dialog._active_resolution_key
        with patch.object(dialog, '_start_official_crop') as crop, patch.object(
                dialog, '_select_resolution') as resolution:
            dialog.analysis_tabs.setCurrentIndex(dialog.analysis_tab_ids.index(3))
            dialog._po_auto_preview.sync()
            crop.assert_not_called()
            resolution.assert_not_called()
        self.assertEqual(dialog._active_resolution_key, selected_resolution)
        self.assertFalse(any(c.isChecked() for c in widget.po_source_checks.values()))
        self.assertTrue(widget.po_edit_header.isHidden())
        self.assertTrue(all(bar.isHidden() for bar in widget._po_action_bars.values()))
        from caumax_consulta.clark_context import capture
        inputs = capture(dialog)
        self.assertIsNone(inputs.po_mean)
        self.assertEqual(inputs.po_path, '')
        state = widget.snapshot()
        self.assertEqual(state['po_source'], 'none')
        filename = save_session(self.folder / 'sin-po.json', dialog.analysis, dialog.query,
                                dialog.get_smoothing_state())
        restored = self.make_dialog(load_session(filename))
        self.assertEqual(restored.analysis_tabs.currentIndex(), 0)
        self.assertEqual(restored.basin_hydrology_widget.selected_po_source(), 'none')
        self.assertFalse(any(c.isChecked() for c in restored.basin_hydrology_widget.po_source_checks.values()))
        widget.set_po_source('adr100')
        self.assertTrue(widget.po_source_checks['adr100'].isChecked())
        self.assertFalse(widget.po_edit_header.isHidden())
        self.assertEqual(dialog.rational_p0_input()[2], state['p0_result']['mean_mm'])
        widget.set_po_source('none')
        self.assertFalse(any(c.isChecked() for c in widget.po_source_checks.values()))
        self.assertFalse(widget._po_source_group.exclusive())

    def test_selected_po_handoff_recalculates_only_the_selected_source(self):
        dialog=self.dialog
        initial=self.seed_results()
        widget=dialog.basin_hydrology_widget
        fingerprint=basin_fingerprint(dialog.analysis)
        widget.po_source_checks['miteco500'].click()
        self.assertEqual(dialog.rational_p0_input(),(fingerprint,'miteco500',None))
        dialog._calculate_auto_basin_hydrology()
        task=[t for t in self.manager.tasks if isinstance(t,_MeanTask)][-1]
        self.assertEqual(task.kind,'po500')
        mean=self.publish(task,lambda analysis,path,**kwargs:self.stats(18.,path=path))
        self.assertEqual([c.args[1] for c in mean.call_args_list],[self.sources['po_sources']['miteco500']])
        self.assertEqual(dialog.rational_p0_input(),(fingerprint,'miteco500',18.))
        widget.po_source_checks['adr100'].click()
        self.assertIsNone(widget.snapshot()['po_miteco_result'])
        self.assertEqual(dialog.rational_p0_input(),(fingerprint,'adr100',None))
        dialog._calculate_auto_basin_hydrology()
        task=[t for t in self.manager.tasks if isinstance(t,_MeanTask)][-1]
        self.assertEqual(task.kind,'p0')
        mean=self.publish(task,lambda analysis,path,**kwargs:self.stats(23.,path=path))
        self.assertEqual([c.args[1] for c in mean.call_args_list],[self.sources['po_sources']['adr100']])
        self.assertEqual(dialog.rational_p0_input(),(fingerprint,'adr100',23.))
        self.assertEqual(widget.snapshot()['rainfall_results'],initial['rainfall_results'])
        widget.po_source_checks['adr100'].click()
        self.assertEqual(dialog.rational_p0_input(),(fingerprint,'none',None))
        self.assertIsNone(widget.snapshot()['p0_result'])
        self.assertFalse(any(c.isChecked() for c in widget.po_source_checks.values()))

    def test_deselect_disposes_registered_crop_not_original_or_user_export(self):
        from qgis.core import QgsProject,QgsRasterLayer
        from caumax_consulta.generated_cleanup import register_dataset
        from caumax_consulta.po_clip import CLIP_PATH_PROPERTY
        dialog=self.dialog; project=QgsProject.instance();widget=dialog.basin_hydrology_widget
        source=self.raster('official-reference.tif',np.full((5,5),18.),gdal.GDT_Float32,-9999)
        crop=self.raster('generated-po.tif',np.full((5,5),18.),gdal.GDT_Float32,-9999)
        export=self.raster('user-export.tif',np.full((5,5),18.),gdal.GDT_Float32,-9999)
        widget.set_po_source('miteco500')
        widget.set_result('po500',self.stats(18.,path=str(source)))
        layer=QgsRasterLayer(str(crop),'Temporary P₀')
        self.assertTrue(layer.isValid())
        layer.setCustomProperty('HidroCAUMAX/hydrology_clipped','po500')
        layer.setCustomProperty(CLIP_PATH_PROPERTY,str(crop))
        project.addMapLayer(layer);lid=layer.id()
        dialog._po500_clip_path=dialog._po500_visible_path=crop
        dialog._po500_clip_fingerprint=basin_fingerprint(dialog.analysis)
        dialog._po500_clip_source=str(source)
        dialog._po_auto_preview.started=True
        register_dataset(crop,project)
        dialog._track_working_crop(crop,layer,project)
        self.assertTrue(crop.exists())
        widget.po_source_checks['miteco500'].click()
        self.assertEqual(widget.selected_po_source(),'none')
        self.assertIsNone(project.mapLayer(lid))
        self.assertFalse(crop.exists())
        self.assertTrue(source.exists());self.assertTrue(export.exists())
        self.assertIsNone(widget.snapshot()['po_miteco_result'])

    def test_selected_po_and_both_alternatives_round_trip_without_opening_rasters(self):
        dialog = self.dialog
        self.seed_results()
        dialog.basin_hydrology_widget.set_po_source('adr100')
        before = dialog.basin_hydrology_widget.snapshot()
        destination = self.folder / 'two-po-sources.json'
        save_session(destination, dialog.analysis, dialog.query, dialog.get_smoothing_state())
        with patch('osgeo.gdal.Open', side_effect=AssertionError('Historical restore must not read rasters')):
            saved = load_session(destination)
        restored = self.make_dialog(saved)
        self.assertEqual(restored.basin_hydrology_widget.snapshot(), before)
        self.assertEqual(restored.rational_p0_input(), (basin_fingerprint(dialog.analysis), 'adr100', 20.))

    def test_rainfall_failure_does_not_publish_partial_series_or_erase_previous_results(self):
        dialog = self.dialog
        previous = self.seed_results()
        dialog._calculate_basin_hydrology('both')
        task = self.manager.tasks[-1]
        calls = []
        def failing(analysis, path, **kwargs):
            calls.append(path)
            if len(calls) == 3:
                raise RuntimeError('Error de lectura controlado')
            return self.stats(999.0, path=path)
        self.publish(task, failing)
        self.assertEqual(len(calls), 3)
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), previous)
        self.assertIn('Error de lectura', dialog.basin_hydrology_widget.status_label.text())
        self.assertTrue(dialog.save_project_button.isEnabled())
        self.assertTrue(dialog.report_button.isEnabled())
        self.assertFalse(dialog._basin_hydrology_busy())

    def test_cancel_and_late_callback_preserve_previous_values_and_allow_a_new_request(self):
        dialog = self.dialog
        previous = self.seed_results()
        dialog._calculate_basin_hydrology('both')
        old = self.manager.tasks[-1]
        dialog.basin_hydrology_widget.cancel_button.click()
        self.assertTrue(old.isCanceled())
        self.assertFalse(dialog._basin_hydrology_busy())
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), previous)
        dialog._calculate_basin_hydrology('both')
        current = self.manager.tasks[-1]
        old.result = self.stats(999.0)
        old.finished(True)
        self.assertTrue(dialog._basin_hydrology_busy())
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), previous)
        self.publish(current, lambda *args, **kwargs: self.stats(42.0))
        self.assertEqual(dialog.basin_hydrology_widget.snapshot()['p0_result']['mean_mm'], 42.0)

    def test_result_with_stale_basin_sha_is_ignored_even_with_the_same_resolution_key(self):
        dialog = self.dialog
        old_fingerprint = basin_fingerprint(dialog.analysis)
        different_crs = fixture.QgsCoordinateReferenceSystem('EPSG:32630').toWkt()
        new = replace(self.analysis, basin=replace(self.analysis.basin, crs_wkt=different_crs))
        dialog.analysis = new
        dialog.basin_hydrology_widget.set_analysis(new)
        previous = dialog.basin_hydrology_widget.snapshot()
        dialog._basin_hydrology_ready(old_fingerprint, 'p0', self.stats(999.0))
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), previous)
        self.assertIsNone(previous['p0_result'])

    def test_closing_dialog_disposes_worker_and_ignores_late_results(self):
        dialog = self.dialog
        previous = self.seed_results()
        dialog._calculate_basin_hydrology('both')
        task = self.manager.tasks[-1]
        dialog.dispose()
        self.assertTrue(task.isCanceled())
        task.result = self.stats(999.0)
        task.finished(True)
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), previous)

    def test_same_basin_taudem_threshold_update_preserves_means_and_interpolation_inputs(self):
        dialog = self.dialog
        self.seed_results()
        widget = dialog.basin_hydrology_widget
        widget.period_spin.setValue(7.25)
        widget.precipitation_spin.setValue(25.5)
        # Extrapolation is retained in project state, not a separate checkbox.
        widget.restore(dict(widget.snapshot(), extrapolate=True))
        previous = widget.snapshot()
        updated = deepcopy(self.state)
        updated['threshold_area_m2'] /= 2
        products = SimpleNamespace(analysis=self.analysis, dem_path=str(self.dem),
                                   caumax_d8_path=str(self.directions))
        dialog._drainage_ready('25', products, updated)
        self.assertEqual(widget.snapshot(), previous)
        self.assertEqual(dialog.get_smoothing_state()['basin_hydrology'], previous)

    def test_saved_variants_restore_distinct_means_offline_and_legacy_stays_uncalculated(self):
        dialog = self.dialog
        self.seed_results(mean=10.0)
        widget=dialog.basin_hydrology_widget
        state=widget.snapshot()
        state.update(po_source='miteco500',p0_result=None)
        widget.restore(state)
        coarse_state=widget.snapshot()
        fine_heights = [200, 202, 205, 210, 221]
        fine, fine_query = self.course_fixture(5, fine_heights)
        profile = dialog.course_terrain_widget
        coarse_rows, coarse_heights = profile.rows.copy(), profile.heights.copy()
        self.assertGreater(len(coarse_rows), 1)
        options = [dict(key=key, resolution=float(key), available=True, provider='Test', label=key+' m')
                   for key in ('25', '5')]
        controller = SimpleNamespace(options=options, requested_key=None, last_errors={},
            variants={'25': dict(analysis=self.analysis, query=self.query, smoothing_state=dialog.get_smoothing_state()),
                      '5': dict(analysis=fine, query=fine_query, smoothing_state=None)}, dispose=lambda:None)
        dialog._resolution_controller = controller

        def select_and_finish(key, analysis, query, mean):
            # Interactive resolution changes deliberately clear the snapshot
            # until the debounced, complete surface transaction has finished.
            # This fixture holds task scheduling, so release the queued worker
            # after Qt has delivered the debounce timer instead of treating the
            # selection callback as synchronous publication.
            dialog._resolution_result(key, analysis, query)
            self.assertTrue(dialog._surface_pending)
            self.assertIsNone(dialog.basin_hydrology_widget.snapshot())
            deadline = time.monotonic()+2
            while dialog._surface_task is None and time.monotonic() < deadline:
                QTest.qWait(10)
            task = dialog._surface_task
            self.assertIsNotNone(task, 'The resolution change did not queue its surface task')
            def result(current, path, **kwargs):
                po_source = path in self.sources['po_sources'].values()
                offset = (0 if path == self.sources['p0'] else 1
                          if path == self.sources['po_sources']['miteco500']
                          else list(self.sources['rainfall'].values()).index(path))
                return self.stats(mean+offset, analysis=current,
                                  path=path if po_source else 'mean-source.tif')
            with patch('caumax_consulta.basin_hydrology.basin_raster_mean', side_effect=result):
                success = task.run()
            self.assertTrue(success, task.error+'\n'+task.trace)
            task.finished(success)
            self.assertFalse(dialog._surface_pending)
            self.assertIsNotNone(dialog.basin_hydrology_widget.snapshot())

        select_and_finish('5', fine, fine_query, 55.0)
        np.testing.assert_allclose(profile.heights, fine_heights)
        np.testing.assert_allclose(profile.rows[:, 0], np.arange(5) * .005)
        select_and_finish('25', self.analysis, self.query, 10.0)
        np.testing.assert_allclose(profile.rows, coarse_rows)
        np.testing.assert_allclose(profile.heights, coarse_heights)
        self.assertEqual(dialog.basin_hydrology_widget.snapshot(), coarse_state)
        state = dialog.get_smoothing_state()
        dialog._cache_variant_state()

        # Model a session moved offline while the open QGIS providers retain their files.
        def offline(query):
            folder = self.folder / 'offline'
            return replace(query, directions_path=str(folder / Path(query.directions_path).name),
                           dem_path=str(folder / Path(query.dem_path).name))

        variants = {key: dict(variant, query=offline(variant['query']))
                    for key, variant in controller.variants.items()}
        resolution = dict(active_key='25', options=options, variants=variants)
        path = self.folder/'hydrology-variants.caumax.json'
        save_session(path, self.analysis, offline(self.query), state, resolution_state=resolution)
        scheduled_tasks = len(self.manager.tasks)
        saved = load_session(path)
        self.assertFalse(Path(saved.query.dem_path).exists())
        restored = self.make_dialog(saved)
        self.assertEqual(restored.basin_hydrology_widget.snapshot(), coarse_state)
        np.testing.assert_allclose(restored.course_terrain_widget.rows, coarse_rows)
        np.testing.assert_allclose(restored.course_terrain_widget.heights, coarse_heights)
        self.assertIsNone(saved.resolution_state['variants']['5']['smoothing_state']['basin_hydrology']['p0_result'])
        self.assertEqual(saved.resolution_state['variants']['5']['smoothing_state']['basin_hydrology']['po_miteco_result']['mean_mm'], 56)
        self.assertIsNone(restored.terrain_raster_panel._interpretation_task)
        self.assertIn('MDT no disponible', restored.terrain_raster_panel.interpretation.text())
        self.assertEqual(len(self.manager.tasks), scheduled_tasks)
        legacy_state = {key:value for key,value in state.items() if key != 'basin_hydrology'}
        legacy = self.make_dialog(replace(saved, smoothing_state=legacy_state, resolution_state=None))
        empty = legacy.basin_hydrology_widget.snapshot()
        self.assertIsNone(empty['p0_result'])
        self.assertEqual(empty['rainfall_results'], {})
        self.assertIn('pendiente de cálculo', legacy.basin_hydrology_widget.p0_label.text().lower())
        self.assertIsNone(legacy.terrain_raster_panel._interpretation_task)
        self.assertEqual(len(self.manager.tasks), scheduled_tasks)

    def test_discovery_failure_does_not_unlock_save_or_pdf_while_mean_task_is_busy(self):
        dialog = self.dialog
        dialog._calculate_basin_hydrology('both')
        self.assertTrue(dialog._basin_hydrology_busy())
        dialog._resolution_discovering = True
        dialog._resolution_error('No se pudo consultar el catálogo de MDT')
        self.assertFalse(dialog.report_button.isEnabled())
        self.assertFalse(dialog.save_project_button.isEnabled())
        self.assertTrue(dialog._basin_hydrology_busy())


if __name__ == '__main__':
    unittest.main()
