"""Toolbar, calendar windows, changing the watershed, and offline task completion."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QDate, QPoint, QPointF, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QMainWindow, QPushButton, QToolButton, QWidget
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas

from caumax_consulta import satellite_dialog as ui
from caumax_consulta.satellite_area import OWNER_PROPERTY
from caumax_consulta.layer_hover_raster import raster_lines


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        self.canvas = QgsMapCanvas(self.window)
        self.canvas.freeze(True)
        self.project = QgsProject.instance()
        self.previous = set(self.project.mapLayers())
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.iface = SimpleNamespace(mainWindow=lambda: self.window, mapCanvas=lambda: self.canvas)
        self.layer = QgsVectorLayer('Polygon?crs=EPSG:25830', 'Divisoria de ensayo', 'memory')
        self.canvas.setDestinationCrs(self.layer.crs())
        self.layer.setCustomProperty(OWNER_PROPERTY, 'test')
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(
            'POLYGON((400000 4500000,400200 4500000,400200 4500200,400000 4500200,400000 4500000))'))
        self.layer.dataProvider().addFeature(f)
        self.layer.updateExtents()
        self.project.addMapLayer(self.layer)
        self.tasks = []
        def submit(task):
            self.tasks.append(task)
            return len(self.tasks)
        self.enterContext(patch.object(QgsApplication, 'taskManager',
                                        return_value=SimpleNamespace(addTask=submit)))
        self.d = d = ui.SatelliteDialog(self.iface)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        d.folder.setText(self.temp.name)
        self.initial = (d.first.date(), d.last.date(), d.near.isChecked(),
                        d.radius.value(), d.pair.isChecked(), d.load_map.isChecked())
        d.near.setChecked(False)
        d.first.setDate(QDate(2023, 5, 1))
        d.last.setDate(QDate(2023, 5, 10))
        self.app.processEvents()

    def tearDown(self):
        self.d.dispose()
        self.d.close()
        self.project.removeMapLayers(list(set(self.project.mapLayers()) - self.previous))
        self.window.close()
        sip.delete(self.window)

    def test_requested_action_icons(self):
        d=self.d
        visible_actions=[d.save,d.save_satellite,d.open_satellite,d.burn_review]
        self.assertEqual(d.save_satellite.text(), 'Guardar satélite')
        self.assertEqual(d.open_satellite.text(), 'Abrir proyecto')
        self.assertEqual(d.pick_boundary.text(), 'Indicar con ratón (500x500m)')
        self.assertEqual(d.burn_review.text(), 'Clasificar imágenes')
        d.burn_review.show()
        d.expand_view.show()
        self.app.processEvents()
        self.assertLess(d.open_satellite.geometry().bottom(), d.settings.y())
        self.assertEqual(d.save.y(), d.save_satellite.y())
        self.assertLess(d.save.geometry().right(), d.save_satellite.x())
        self.assertLess(d.save_satellite.geometry().right(), d.burn_review.x())
        self.assertLess(d.burn_review.geometry().right(), d.expand_view.x())
        self.assertEqual(d.burn_review.y(), d.save_satellite.y())
        self.assertTrue(d.open_satellite.isEnabled())
        self.assertFalse(d.save_satellite.isEnabled())
        self.assertTrue(all(not b.icon().isNull() for b in visible_actions))
        compare=next(w for w in d.findChildren(ui.SatelliteCompare))
        for mode in ('swipe','diff'):
            self.assertFalse(compare._buttons[mode].icon().isNull())
            self.assertEqual(compare._buttons[mode].toolButtonStyle(),Qt.ToolButtonTextBesideIcon)

    def test_open_basin_from_satellite_without_a_map_layer(self):
        from caumax_consulta import portable_project
        from test_session_store import SessionStoreTests
        f = SessionStoreTests()
        f.setUp()
        self.addCleanup(f.tearDown)
        path = f.folder / 'Proyecto.hidrocuenca'
        d = self.d
        self.project.removeMapLayer(self.layer.id())
        with patch.object(portable_project.settings_api, 'capture_settings', return_value={}), \
                patch.object(portable_project, 'results_directory', return_value=f.folder), \
                patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            portable_project.save_basin(SimpleNamespace(), path, f.analysis, f.query, f.state)
            d.open_satellite.click()
        self.assertIsNotNone(d._area, d.status.text())
        self.assertAlmostEqual(d._area.basin_km2, f.analysis.area_m2 / 1e6)
        self.assertTrue(d._search_timer.isActive())
        d.buffer.setValue(.2)
        d.refresh.click()
        self.assertEqual(d._read_area().buffer_m, 200)
        self.assertIs(d._burn_basin_provider(d._area.boundary).project_basin, d._basin_project)
        self.assertTrue(d._basin_project.dem.is_file())

    def test_product_icons_use_selected_models(self):
        d = self.d
        from qgis.PyQt.QtGui import QIcon
        assets = Path(ui.__file__).parent / 'assets' / 'satellite_products'
        for source_index, model, count in ((0, 'a', 6), (1, 'c', 10), (0, 'a', 6)):
            d.source.setCurrentIndex(source_index)
            self.assertEqual(d.product.count(), count)
            icons = [d.product.itemIcon(i) for i in range(count)]
            self.assertTrue(all(not icon.isNull() for icon in icons))
            self.assertEqual(len({icon.cacheKey() for icon in icons}), count)
            for i, icon in enumerate(icons):
                key = d.product.itemData(i)
                expected = QIcon(str(assets / f'{key}_{model}.svg'))
                self.assertFalse(expected.isNull(), key)
                self.assertEqual(icon.pixmap(32, 32).toImage(),
                                 expected.pixmap(32, 32).toImage(), key)
        self.assertEqual(d.refresh.icon().pixmap(32, 32).toImage(),
                         QIcon(str(assets / 'refresh_basin_b.svg')).pixmap(32, 32).toImage())

    def test_rain_radar_scope_shows_both_icons_and_native_units(self):
        d = self.d
        self.assertTrue(d.radar_timeline.isHidden())
        d.source.setCurrentIndex(2)
        self.assertEqual(d.source.currentText(), 'Lluvia radar')
        self.assertFalse(d.radar_timeline.isHidden())
        self.assertEqual(d.product.count(), 7)
        for key, resolution, unit in (('aemet_ppi', '0,005°', 'dBZ'),
                                      ('opera_rate', '2×2 km', 'mm/h'),
                                      ('euradclim_1h', '2×2 km', 'mm')):
            i = d.product.findData(key)
            self.assertGreaterEqual(i, 0)
            self.assertIn(resolution, d.product.itemText(i))
            self.assertTrue(d.product.itemText(i).endswith(' · ' + unit))
            self.assertEqual(d.product.itemIcon(i).pixmap(130, 23).width(), 130)

    def test_product_labels_keep_base_resolution_when_output_pixel_changes(self):
        d = self.d
        scopes = (
            {'s2_rgb': 10, 's2_ndvi': 10, 's2_ndmi': 20, 's2_nbr': 20, 's2_bsi': 20, 's1_ssm': 1000},
            {'gibs_lst_day': 1000, 'gibs_lst_night': 1000, 'gibs_cloud_fraction': 2000,
             'gibs_cloud_top': 2000, 'gibs_precipitation': 2000, 'gibs_snow': 500, 'h40b': 1000,
             'aemet_ppi': 400, 'aemet_rn1': 400, 'aemet_rnn': 400},
        )
        for scope, products in enumerate(scopes):
            d.source.setCurrentIndex(scope)
            self.assertEqual(d.product.count(), len(products))
            for key, metres in products.items():
                with self.subTest(product=key):
                    index = d.product.findData(key)
                    self.assertGreaterEqual(index, 0)
                    d.product.setCurrentIndex(index)
                    expected = f"{ui._PRODUCTS[key][1]['label']} · {metres}×{metres}m"
                    self.assertEqual(d.product.currentText(), expected)
                    self.assertEqual(d.resolution.currentData(), metres)
                    d.resolution.setCurrentIndex(1)
                    self.assertEqual(d.resolution.currentData(), 2 * metres)
                    self.assertEqual(d.product.currentText(), expected)
                    self.assertEqual(d.product.currentData(), key)

    def test_single_default_day_has_only_scenario_a_and_refresh_icon(self):
        d = self.d
        self.assertEqual(self.initial, (QDate.currentDate(), QDate.currentDate(), True, 10, False, False))
        self.assertEqual(d.buffer.singleStep(), .1)
        self.assertFalse(d.refresh.icon().isNull())
        d.last.setDate(d.first.date())
        d.near.setChecked(True)
        self.wait_search()
        self.assertEqual(self.tasks[-1].params[2], [('2023-04-21', '2023-05-11')])
        self.tasks[-1].result = [[{'date':'2023-04-29'}, {'date':'2023-05-02'}, {'date':'2023-05-06'}]]
        self.tasks[-1].finished(True)
        self.assertEqual(d.date_a.currentData(), '2023-05-02')
        self.assertFalse(d.date_b.isEnabled())
        self.assertFalse(d.pair.isEnabled())
        self.assertFalse(d.pair.isChecked())
        self.assertEqual(d.save.text(), 'Descargar imagen')
        self.assertTrue(d.save.isEnabled())
        d.last.setDate(QDate(2023, 5, 10))
        self.wait_search()
        self.assertEqual(len(self.tasks[-1].params[2]), 2)
        self.tasks[-1].result = [[{'date':'2023-05-01'}], [{'date':'2023-05-10'}]]
        self.tasks[-1].finished(True)
        self.assertTrue(d.pair.isEnabled())
        self.assertTrue(d.pair.isChecked())
        self.assertEqual(d.date_b.currentData(), '2023-05-10')

    def test_burn_review_can_minimize_restore_and_preserve_pending_changes(self):
        d = self.d
        self.assertTrue(d.windowFlags() & Qt.WindowMinimizeButtonHint)
        self.assertFalse(d.isModal())
        d._burn_result = dict(fire_classification=dict(
            classes=np.array([[0, 4], [2, 3]], dtype=np.int8),
            score=np.ones((2, 2)), days=['2026-07-01', '2026-09-01']),
            grid=dict(gt=(400000, 20, 0, 4500000, 0, -20),
                      wkt=self.layer.crs().toWkt()),
            folder=Path(self.temp.name), boundary='test')
        d._review_burn()
        review = d._burn_review
        self.assertIsNotNone(review)
        self.assertFalse(review.isModal())
        self.assertTrue(review.windowFlags() & Qt.WindowMinimizeButtonHint)
        review.review.confirm(np.ones((2, 2), dtype=bool))
        prior = review.review.status.copy()
        review.editor.scale(1.2, 1.2)
        transform = review.editor.transform()
        review.showMinimized()
        self.app.processEvents()
        self.assertTrue(review.isMinimized())
        d._review_burn()
        self.assertIs(review, d._burn_review)
        self.assertFalse(review.isMinimized())
        np.testing.assert_array_equal(review.review.status, prior)
        self.assertEqual(review.editor.transform(), transform)
        with patch.object(ui.QMessageBox, 'question', return_value=ui.QMessageBox.No):
            d.reject()
        self.assertIs(d._burn_review, review)
        d.dispose()
        self.assertIsNone(d._burn_review)
        self.assertEqual(len(list(Path(self.temp.name).glob(
            'revision_incendios/*/clasificacion_supervisada.tif'))), 1)

    def wait_search(self):
        self.assertTrue(self.d._search_timer.isActive())
        QTest.qWait(self.d._search_timer.interval() + 70)
        self.assertFalse(self.d._search_timer.isActive())

    def complete(self):
        task = self.tasks[-1]
        task.finished(task.run())
        self.app.processEvents()
        return task

    def test_search_is_automatic_and_stale_catalogue_cannot_replace_the_latest(self):
        d = self.d
        self.assertNotIn('Buscar fechas', [b.text() for b in d.findChildren(QPushButton)])
        self.wait_search()
        self.assertEqual(len(self.tasks), 1)
        old = self.tasks[-1]
        self.assertTrue(d.search_box.isEnabled())
        self.assertTrue(d.settings.isEnabled())
        self.assertFalse(d.save.isEnabled())
        d.cloud.setValue(20)
        d.cloud.setValue(16)
        d.cloud.setValue(13)
        d.near.setChecked(True)
        d.radius.setValue(20)
        d.product.setCurrentIndex(d.product.findData('s2_nbr'))
        d.buffer.setValue(2.)
        d.resolution.setCurrentIndex(1)
        d.mask.setChecked(False)
        self.assertTrue(old.isCanceled())
        self.assertIsNone(old.callback)
        self.wait_search()
        self.assertEqual(len(self.tasks), 2)
        task = self.tasks[-1]
        self.assertEqual(task.mode, 'search')
        self.assertEqual(task.params, ('s2_nbr', d._area.bounds, [('2023-04-11', '2023-05-21'),
                                                                  ('2023-04-20', '2023-05-30')], 13))
        task.result = [[dict(date='2023-05-01')], [dict(date='2023-05-10')]]
        task.finished(True)
        old.result = [[dict(date='2023-04-30')]]
        old.finished(True)
        self.assertEqual(d.date_a.currentData(), '2023-05-01')
        self.assertEqual(d.date_b.currentData(), '2023-05-10')
        self.assertTrue(d.save.isEnabled())
        d.swap.click()
        self.assertFalse(d._search_timer.isActive())
        d.source.setCurrentIndex(1)
        self.assertTrue(d._search_timer.isActive())
        d.dispose()
        self.assertFalse(d._search_timer.isActive())

    def test_both_date_popups_keep_month_and_year_navigation(self):
        for editor in (self.d.first, self.d.last):
            with self.subTest(editor=editor):
                original = QDate(2023, 1, 15)
                editor.setDate(original)
                QTest.mouseClick(editor, Qt.LeftButton,
                                 pos=QPoint(editor.width() - 7, editor.height() // 2))
                self.app.processEvents()
                calendar = editor.calendarWidget()
                try:
                    self.assertTrue(calendar.isVisible() and calendar.isNavigationBarVisible())
                    bar = calendar.findChild(QWidget, 'qt_calendar_navigationbar')
                    self.assertGreaterEqual(bar.minimumHeight(), bar.fontMetrics().height())
                    month = bar.findChild(QToolButton, 'qt_calendar_monthbutton')
                    year = bar.findChild(QToolButton, 'qt_calendar_yearbutton')
                    for button in (month, year):
                        self.assertTrue(button.isVisible())
                        self.assertGreaterEqual(button.height(), button.fontMetrics().height())
                    self.assertEqual((month.text().lower(), year.text()), ('enero', '2023'))
                    bar.findChild(QToolButton, 'qt_calendar_prevmonth').click()
                    self.assertEqual((month.text().lower(), year.text()), ('diciembre', '2022'))
                    bar.findChild(QToolButton, 'qt_calendar_nextmonth').click()
                    self.assertEqual((month.text().lower(), year.text()), ('enero', '2023'))
                finally:
                    QTest.keyClick(calendar, Qt.Key_Escape)
                self.assertEqual(editor.date(), original)

    def test_calendar_independent_windows_and_centred_dates(self):
        d = self.d
        self.assertEqual(d.buffer.value(), 1)
        self.assertEqual(d._area.buffer_m, 1000)
        self.assertTrue(d._search_timer.isActive())
        d.last.setDate(QDate(2025, 5, 1))
        self.wait_search()
        self.assertFalse(self.tasks)
        d.near.setChecked(True)
        d.radius.setValue(5)
        dates = [[{'date': f'{year}-05-04'}, {'date': f'{year}-04-30'}] for year in (2023, 2025)]
        with patch.object(ui.satellite_sentinel, 'search', side_effect=dates) as search:
            self.wait_search()
            self.assertFalse(d.save.isEnabled())
            self.complete()
            self.assertEqual(search.call_args_list[0].args[2:5], ('2023-04-26','2023-05-06',40))
            self.assertEqual(search.call_args_list[1].args[2:4], ('2025-04-26','2025-05-06'))
        self.assertEqual(d.date_a.currentData(), '2023-04-30')
        self.assertEqual(d.date_b.currentData(), '2025-04-30')
        d.swap.click()
        self.assertEqual(d.date_b.currentData(), '2023-04-30')
        d.buffer.setValue(.5)
        self.assertFalse(d.save.isEnabled())
        self.assertEqual(d._area.buffer_m, 500)
        self.assertIsNone(d.date_a.currentData())

    def test_comparison_outputs_and_hover(self):
        d = self.d
        d.load_map.setChecked(True)
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(0)
        days = [{'date':'2023-05-02'}, {'date':'2023-05-06'}]
        with patch.object(ui.satellite_sentinel, 'search', return_value=days):
            self.wait_search()
            self.complete()
        d.date_b.setCurrentIndex(0)
        self.assertFalse(d.save.isEnabled())
        d.date_b.setCurrentIndex(1)
        self.assertTrue(d.save.isEnabled())
        def read(product, scene, grid, exclude, cancel, progress):
            self.assertTrue(exclude)
            return np.full((grid['height'], grid['width']), .2 if scene == days[0] else .6, np.float32)
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=read):
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
        self.assertEqual(len(list(d._output.glob('*.tif'))), 3)
        self.assertIn('0,4000', d.status.text())
        self.assertTrue(d.compare._buttons['diff'].isEnabled())
        delta = next(l for l in self.project.mapLayers().values() if l.name().startswith('B − A'))
        self.assertEqual(raster_lines(delta, QgsPointXY(400050,4500050)), ['B - A NDVI = 0,4'])
        self.assertTrue(d.save_satellite.isEnabled())

    def _open_fire_review(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_nbr'))
        d.buffer.setValue(.1)
        d._search_timer.stop()
        d._show_dates([[{'date': '2023-05-02'}, {'date': '2023-05-06'}]])

        def fetch(key, scene, grid, *_):
            value = .7 if scene['date'] == '2023-05-02' else .1
            return np.full((grid['height'], grid['width']), value, np.float32)

        def fire(scene, grid, *_):
            return {k: fetch(k, scene, grid) for k in ui.satellite_sentinel.FIRE_KEYS}

        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=fetch), \
                patch.object(ui.satellite_sentinel, 'fetch_fire', side_effect=fire):
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
        d.burn_review.click()
        self.assertIsNotNone(d._burn_review, d.status.text())
        return d._burn_review

    def _save_from_review(self, name):
        d = self.d
        target = Path(self.temp.name) / (name + '.hidrosatelite')
        with patch.object(ui.QMessageBox, 'warning') as warning, \
                patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            d._burn_review.review_buttons[2].click()
            warning.assert_not_called()
        self.assertEqual(d._task.mode, 'archive_save')
        job = self.complete()
        self.assertFalse(job.error, job.error)
        self.assertTrue(target.is_file(), d.status.text())
        self.assertFalse(d._burn_review.has_unsaved_changes())
        return target

    def _reopen_fire(self, path):
        with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
            self.d._burn_review.review_buttons[1].click()
            job = self.complete()
        self.assertEqual(job.mode, 'archive_open')
        self.assertFalse(job.error, job.error)

    def test_perimeter_only_archive_calculates_and_keeps_automatic_po_without_open_basin(self):
        from caumax_consulta import satellite_auto_po
        from caumax_consulta.clc2000 import clipped_edition
        from test_internal_po import InternalPoTests

        view = self._open_fire_review()
        original = view.review.automatic.copy()
        # Save before the first calculation, as in a legacy perimeter-only archive.
        view.po_panel.timer.stop()
        first = self._save_from_review('perimeter')

        # The 200 m square in setUp is entirely conifer forest, soil group C.
        fixture = InternalPoTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.origin = (400000, 4500200)
        fixture.configure(25, width=8, height=8)
        forest = fixture.clc(('31200', fixture.land))
        basin = SimpleNamespace(
            analysis=fixture.analysis, dem=fixture.dem, sources={'hysogs': fixture.soil},
            clc=clipped_edition(forest.features, fixture.analysis.geometry_wkb, fixture.wkt),
            choice={'checked': ['hysogs'], 'active': 'hysogs'}, overrides={})

        sources = SimpleNamespace(hysogs=fixture.soil, clc_path=None, cnig_archive=False)
        with patch.object(satellite_auto_po, 'snapshot_sources', return_value=sources) as snapshot, \
                patch.object(satellite_auto_po, 'prepare_basin', return_value=basin) as prepare:
            self._reopen_fire(first)
            panel = self.d._burn_review.po_panel
            self.assertIsNone(panel.result)
            self.assertIsNotNone(panel.archived.perimeter)
            # Run the scheduled preparation and the real P₀ worker without sleeps.
            for _ in range(2):
                if panel.timer.isActive():
                    panel.timer.start(0)
                    self.app.processEvents()
                self.assertIsNotNone(panel.task, panel.status.text())
                self.assertIs(self.tasks[-1], panel.task)
                job = self.complete()
                self.assertIsNone(job.exception)
            snapshot.assert_called_once()
            prepare.assert_called_once()
            self.assertEqual(prepare.call_args.args, (self.d._area, sources))
            self.assertIsNotNone(panel.result, panel.status.text())
            self.assertFalse(panel.apply_button.isEnabled())
            saved = self._save_from_review('automatic-po')
            self._reopen_fire(saved)

        reopened = self.d._burn_review
        self.assertEqual(reopened.view.currentData(), 'automatic')
        np.testing.assert_array_equal(reopened.review.automatic, original)
        np.testing.assert_array_equal(reopened.review.reviewed, original)
        self.assertFalse(reopened.review.status.any())
        self.assertFalse(reopened.review.history)
        result = reopened.po_panel.result
        self.assertAlmostEqual(result['baseline']['hysogs']['mean_mm'], 31.)
        self.assertAlmostEqual(result['adjusted']['hysogs']['mean_mm'], 6.)
        self.assertFalse(result['scenario']['approved'])
        self.assertTrue(result['rasters'].initial.is_file())
        self.assertTrue(result['rasters'].supervised.is_file())

    def test_save_reopened_review_independent_of_main_button(self):
        d = self.d
        view = self._open_fire_review()
        view.review.confirm_pending()
        first = self._save_from_review('first')
        self._reopen_fire(first)
        view = d._burn_review
        self.assertIsNotNone(view, d.status.text())
        view.review.assign(view.review.status != 0, 3)
        expected = view.review.reviewed.copy()
        d.save_satellite.setEnabled(False)
        second = self._save_from_review('second')
        self._reopen_fire(second)
        np.testing.assert_array_equal(d._burn_review.review.reviewed, expected)
        self.assertTrue(np.any(d._burn_review.review.status != 0))

    def test_save_open_review_after_source_layer_replaced(self):
        d = self.d
        view = self._open_fire_review()
        view.review.confirm_pending()
        area = d._area
        self.project.removeMapLayer(self.layer.id())
        self._save_from_review('frozen')
        self.assertEqual(d._read_area(), area)

    def test_save_review_rechecks_ownership_before_overwriting(self):
        d = self.d
        view = self._open_fire_review()
        view.review.confirm_pending()
        path = self._save_from_review('keep')
        original = path.read_bytes()
        view.review.assign(view.review.status != 0, 3)

        def replace_query(*_):
            d._query_result = dict(d._query_result)
            return ui.QMessageBox.Yes

        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(path), '')), \
                patch.object(ui.QMessageBox, 'question', side_effect=replace_query), \
                patch.object(ui.QMessageBox, 'warning') as warning:
            view.review_buttons[2].click()
            warning.assert_called_once()
        self.assertIsNone(d._task)
        self.assertTrue(view.has_unsaved_changes())
        self.assertEqual(path.read_bytes(), original)

    def test_save_and_open_portable_query_without_original_files_or_layer(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(.1)
        d.load_map.setChecked(False)
        d._show_dates([[{'date': '2023-05-02'}, {'date': '2023-05-06'}]])
        a = np.full((40, 40), .5, np.float32)
        b = a - .3
        b[10:30, 10:30] = .6
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=[a, b]):
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
        d.compare._buttons['diff'].click()
        d.tolerance.setValue(.135)
        d.zone.setCurrentIndex(1)
        d.expand_view.setChecked(True)
        target = Path(self.temp.name) / 'Consulta'
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            d.save_satellite.click()
            job = self.complete()
            self.assertFalse(job.error, job.error)
        archive = target.with_suffix('.hidrosatelite')
        self.assertTrue(archive.is_file(), d.status.text())
        d._output.rename(Path(self.temp.name) / 'sin_originales')
        self.project.removeMapLayer(self.layer.id())
        d.dispose()
        d.close()
        self.d = d = ui.SatelliteDialog(self.iface)
        d.setAttribute(Qt.WA_DontShowOnScreen)
        d.show()
        d.folder.setText(self.temp.name)
        self.assertTrue(d.open_satellite.isEnabled())
        submitted = len(self.tasks)
        with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(str(archive), '')):
            d.open_satellite.click()
            job = self.complete()
            self.assertFalse(job.error, job.error)
        d.refresh.click()
        self.assertIsNotNone(d._query_result, d.status.text())
        self.assertEqual(len(self.tasks), submitted + 1)
        self.assertFalse(d._search_timer.isActive())
        self.assertEqual(d.product.currentData(), 's2_ndvi')
        self.assertEqual(d.first.date(), QDate(2023, 5, 1))
        self.assertEqual(d.last.date(), QDate(2023, 5, 10))
        self.assertEqual(d._area.buffer_m, 100)
        self.assertEqual(d.zone.currentIndex(), 1)
        self.assertAlmostEqual(d.tolerance.value(), .135)
        self.assertTrue(d.expand_view.isChecked())
        self.assertTrue(d.compare._buttons['diff'].isChecked())
        self.assertEqual(len(list(d._output.glob('*.tif'))), 3)
        self.assertTrue(d.save_satellite.isEnabled())
        copy = target.with_name('Copia.hidrosat')
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(copy), '')):
            d.save_satellite.click()
            job = self.complete()
            self.assertFalse(job.error, job.error)
        self.assertTrue(copy.is_file())

    def test_reopen_natural_colour_pair_keeps_qgis_layers_and_curtain(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_rgb'))
        d.buffer.setValue(0)
        d.load_map.setChecked(True)
        d._show_dates([[{'date': '2023-05-02'}, {'date': '2023-05-06'}]])
        def read(product, scene, grid, *_):
            pixels = np.full((4, grid['height'], grid['width']), 255, np.uint8)
            pixels[0] = 60 if scene['date'].endswith('02') else 120
            return pixels
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=read):
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
        before = set(self.project.mapLayers())
        d.compare._viewer.fraction = .36
        path = str(Path(self.temp.name) / 'Comparación.hidrosat')
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(path, '')):
            d.save_satellite.click()
            job = self.complete()
            self.assertFalse(job.error, job.error)
        d.load_map.setChecked(False)
        d.compare._viewer.fraction = .5
        with patch.object(ui.QFileDialog, 'getOpenFileName', return_value=(path, '')):
            d.open_satellite.click()
            job = self.complete()
            self.assertFalse(job.error, job.error)
        self.assertTrue(d.load_map.isChecked(), d.status.text())
        self.assertAlmostEqual(d.compare._viewer.fraction, .36)
        self.assertTrue(before.issubset(self.project.mapLayers()))
        self.assertEqual(len(set(self.project.mapLayers()) - before), 2, d.status.text())

    def test_zone_summary_csv_and_tolerance_are_local(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s2_ndvi'))
        d.buffer.setValue(.1)
        d.load_map.setChecked(False)
        d._show_dates([[{'date':'2023-05-02'}, {'date':'2023-05-06'}]])
        # 200 x 200 m in a 400 x 400 m grid. Exclude one pixel inside the basin.
        a = np.full((40, 40), .5, np.float32)
        b = a - .3
        b[10:30, 10:30] = .6
        b[10, 10] = np.nan
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=[a, b]) as fetch:
            d.save.click()
            task = self.complete()
            self.assertFalse(task.error, task.error)
            self.assertTrue(d.balance.isVisible())
            pending = len(self.tasks)
            self.assertEqual(d.zone.currentText(), 'Cuenca')
            self.assertEqual(d._zones['Cuenca']['valid_cells'], 399)
            self.assertAlmostEqual(d._zones['Cuenca']['gain_ha'], 3.99)
            self.assertIn('3,99', d.balance_labels['gain'].text())
            self.assertTrue(d.emphasize.isVisible())
            d.compare._buttons['diff'].click()
            self.app.processEvents()
            viewer = d.compare._viewer
            self.assertTrue(viewer.outline.contains(QPointF(.5, .5)))
            self.assertFalse(viewer.outline.contains(QPointF(.1, .1)))
            self.assertIsNone(d._map_outline)
            self.assertIsNotNone(viewer.emphasis)
            self.assertEqual(viewer.emphasis.pixelColor(20, 20).red(), 255)
            self.assertLess(viewer.emphasis.pixelColor(20, 2).red(), 100)
            d.zone.setCurrentText('Solo buffer')
            self.assertEqual(viewer.emphasis.pixelColor(20, 2).red(), 255)
            self.assertLess(viewer.emphasis.pixelColor(20, 20).red(), 100)
            self.assertIn('-0,3000', d.status.text())
            self.assertEqual(d._zones['Solo buffer']['loss_pct'], 100.)
            d.emphasize.setChecked(False)
            self.assertIsNone(viewer.emphasis)
            d.tolerance.setValue(.1)
            self.assertIn('100,0', d.balance_labels['loss'].text())
            d.zone.setCurrentText('Cuenca')
            self.assertIn('100,0', d.balance_labels['stable'].text())
            d.zone.setCurrentText('Cuenca y buffer')
            self.assertFalse(d.emphasize.isEnabled())
            self.assertEqual(d._zones['Cuenca y buffer']['valid_cells'], task.result['stats']['valid_cells'])
            self.assertEqual(task.result['stats']['zones']['Cuenca']['threshold'], .05)
            d.expand_view.setChecked(True)
            self.assertTrue(d.settings.isHidden())
            self.assertTrue(d.compare.isVisible())
            self.assertEqual(len(self.tasks), pending)
            self.assertEqual(fetch.call_count, 2)
        path = Path(self.temp.name) / 'comparación.csv'
        with patch.object(ui.QFileDialog, 'getSaveFileName', return_value=(str(path), '')):
            d.export.click()
        lines = path.read_text(encoding='utf-8-sig').splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[1].startswith('Cuenca;NDVI;2023-05-02;2023-05-06;0,100000;'))
        self.assertTrue(lines[2].startswith('Solo buffer;'))
        self.assertTrue(lines[3].startswith('Cuenca y buffer;'))
        d.source.setCurrentIndex(1)
        self.assertTrue(d.settings.isVisible())
        self.assertTrue(d.balance.isHidden())
        self.assertFalse(d._values or d._zones or d._emphasis)
        self.assertIsNone(viewer.emphasis)

    def test_reading_follows_the_zone_tolerance_and_weather_without_reloading_images(self):
        d = self.d
        d.resize(825, 900)
        d.buffer.setValue(.1)
        d.product.setCurrentIndex(d.product.findData('s2_ndmi'))
        d.load_map.setChecked(False)
        d._show_dates([[dict(date='2023-05-02', items=[dict(cloud=9.1)]),
                        dict(date='2023-05-06', items=[dict(cloud=15.5)])]])
        a = np.full((20, 20), .1, np.float32)
        b = a - .3
        b[5:15, 5:15] = .2
        with patch.object(ui.satellite_sentinel, 'fetch', side_effect=[a, b]) as fetch:
            d.save.click()
            self.complete()
            self.app.processEvents()
            panel = d.interpretation
            content = panel.text.toPlainText
            self.assertIn('9,1 %', content())
            self.assertIn('15,5 %', content())
            self.assertIn('+0,1000', content())
            self.assertLessEqual(abs(panel.width() * 2 - d.compare._viewer.width()), 2)
            self.assertEqual(d.compare.scale.width(), d.compare._viewer.width())
            self.assertEqual(panel.text.horizontalScrollBar().maximum(), 0)
            land, rain = self.tasks[-2:]
            with patch('caumax_consulta.satellite_land.land_context', return_value=dict(soil='C', soil_pct=79.)):
                land.finished(land.run())
            with patch('caumax_consulta.satellite_rain.rain_context',
                       return_value={'2023-05-02':dict(mm7=5., mm30=11.)}):
                rain.finished(rain.run())
            self.assertIn('HYSOGs C', content())
            self.assertIn('5,0 mm', content())
            d.zone.setCurrentText('Solo buffer')
            self.assertIn('-0,3000', content())
            d.tolerance.setValue(.4)
            self.assertIn('dentro de la tolerancia', content())
            d.compare.zoom_in.click()
            d.interpretation.weather.setChecked(False)
            self.assertNotIn('NASA POWER', content())
            d.interpretation.weather.setChecked(True)
            pending = self.tasks[-1]
            d.swap.click()
            self.assertTrue(pending.isCanceled())
            self.assertNotIn('HYSOGs C', content())
            self.assertEqual(d.compare._viewer.zoom, 1.)
            self.assertEqual(fetch.call_count, 2)

    def test_one_date_weather_and_no_map(self):
        d = self.d
        d.source.setCurrentIndex(1)
        self.assertTrue(d.mask.isHidden())
        self.assertFalse(d.legend.isHidden())
        d.load_map.setChecked(False)
        with patch.object(ui.satellite_gibs, 'search', return_value=[{'date':'2023-05-02'}]):
            self.wait_search()
            self.complete()
        self.assertFalse(d.pair.isChecked())
        self.assertFalse(d.swap.isEnabled())
        self.assertTrue(d.save.isEnabled())
        count = len(self.project.mapLayers())
        grid = d._grid
        data = np.full((4,grid['height'],grid['width']), 255, np.uint8)
        with patch.object(ui.satellite_gibs, 'fetch', return_value=data):
            d.save.click()
            self.complete()
        self.assertEqual(len(self.project.mapLayers()), count)
        self.assertEqual(len(list(d._output.glob('*.tif'))), 1)
        self.assertFalse(d.compare._buttons['diff'].isEnabled())
        self.assertTrue(d.balance.isHidden())

    def test_multipart_outline_preserves_holes_and_uses_north_up_aligned_grid(self):
        geometry = QgsGeometry.fromWkt(
            'MULTIPOLYGON (((100 205,144 205,144 280,100 280,100 205),'
            '(120 212,136 212,136 230,120 230,120 212)),'
            '((165 260,190 260,190 280,165 280,165 260)))')
        from dataclasses import replace
        area = replace(self.d._area, basin_polygon=bytes(geometry.asWkb()),
                       extent=(94., 199., 196., 286.))
        grid = area.grid(100)
        self.assertEqual((grid['width'], grid['height']), (2, 2))
        path = area.outline(grid)
        self.assertTrue(path.contains(QPointF(.55, .4)))
        self.assertFalse(path.contains(QPointF(.65, .4)))  # interior hole
        self.assertTrue(path.contains(QPointF(.9, .15)))   # separate catchment
        self.assertFalse(path.contains(QPointF(.9, .85)))  # south of the basin

    def test_current_intensities_utc_numeric_and_local_explanation(self):
        from caumax_consulta import satellite_interpretation as panel
        d = self.d
        d.load_map.setChecked(True)
        self.assertEqual(len(ui._PRODUCTS), 20)
        d.source.setCurrentIndex(1)
        for key in ('aemet_ppi', 'aemet_rn1', 'aemet_rnn'):
            d.product.setCurrentIndex(d.product.findData(key))
            self.assertIs(d._provider(), ui.satellite_radar)
            self.assertEqual(d.resolution.currentData(), 400)
        d.product.setCurrentIndex(d.product.findData('h40b'))
        self.assertEqual(d.resolution.currentData(), 1000)
        self.assertTrue(d.cloud.isHidden())
        d.interpretation.weather.setChecked(False)
        times = ['2023-05-04T' + hh + 'Z' for hh in ('08:40', '09:00', '09:10')]
        with patch.object(ui.satellite_rainfall, 'search', return_value=[dict(date=t) for t in times]):
            self.wait_search()
            self.complete()
        self.assertIn('09:00 UTC', d.date_a.currentText())
        self.assertIn('09:10 UTC', d.date_b.currentText())
        shape = (d._grid['height'], d._grid['width'])
        with patch.object(ui.satellite_rainfall, 'fetch',
                          side_effect=[np.full(shape, n) for n in (3., 25.)]):
            d.save.click()
            task = self.complete()
        self.assertFalse(task.error, task.error)
        self.assertAlmostEqual(task.result['stats']['change'], 22.)
        self.assertEqual(len(list(d._output.glob('*.tif'))), 3)
        self.assertIn('Copyright EUMETSAT', d.credit.text())
        self.assertIn('22,00 mm/h', d.interpretation.text.toPlainText())
        text = d.interpretation.text.toPlainText()
        self.assertIn('Media 3,00 mm/h · Máximo 3,00 mm/h · Mínimo 3,00 mm/h', text)
        self.assertIn('Máximo 25,00 mm/h', text)
        self.assertNotIn('Cuenca y buffer', text)
        self.assertIn('en la cuenca', d.status.text())
        self.assertTrue(d._map_outline.isVisible())
        self.assertIsNone(d._rubber)
        d.show_area.setChecked(True)
        self.assertGreater(d._rubber.asGeometry().area(), d._map_outline.asGeometry().area())
        d.show_area.setChecked(False)
        self.assertTrue(d._map_outline.isVisible())
        self.assertTrue(d.compare._buttons['diff'].isEnabled())
        with patch.object(panel.QStandardPaths, 'writableLocation', return_value=self.temp.name), \
                patch.object(panel.QDesktopServices, 'openUrl', return_value=True) as opened:
            d.interpretation.details.click()
            doc = Path(opened.call_args.args[0].toLocalFile()).read_text(encoding='utf-8')
            self.assertIn('Copyright EUMETSAT', doc)
            self.assertIn('09:10', doc)
            self.assertIn('22,00', doc)
            self.assertIn('Estadísticas de la cuenca (mm/h)', doc)
            d.product.setCurrentIndex(d.product.findData('aemet_ppi'))
            self.assertIsNone(d._map_outline)
            self.assertIsNone(d.compare._viewer.outline)
            d.interpretation.details.click()
            doc = Path(opened.call_args.args[0].toLocalFile()).read_text(encoding='utf-8')
            self.assertIn('dBZ', doc)
            self.assertNotIn('09:10 UTC', doc)

    def test_daily_soil_saturation_keeps_percent_values_and_private_token_out_of_files(self):
        d = self.d
        d.product.setCurrentIndex(d.product.findData('s1_ssm'))
        self.assertIs(d._provider(), ui.satellite_ssm)
        self.assertEqual(d.resolution.currentData(), 1000)
        d.interpretation.weather.setChecked(False)
        d._show_dates([[dict(date='2023-05-02'), dict(date='2023-05-03')]])
        shape = d._grid['height'], d._grid['width']
        with patch.object(ui.satellite_ssm, 'available_credentials', return_value=False), \
                patch.object(d, '_choose_ssm_access', return_value=dict(token='test-temporal')), \
                patch.object(ui.satellite_ssm, 'fetch', side_effect=[np.full(shape, n) for n in (54., 48.)]) as fetch:
            d.save.click()
            task = self.complete()
        self.assertFalse(task.error, task.error)
        self.assertEqual(task.access, {})
        self.assertEqual(fetch.call_args.kwargs['token'], 'test-temporal')
        self.assertEqual(task.result['stats']['change'], -6.)
        self.assertIn('puntos porcentuales', d.interpretation.text.toPlainText())
        self.assertNotIn('test-temporal', (d._output / 'consulta.json').read_text(encoding='utf-8'))

    def test_removal_cancels_and_cannot_repopulate_the_study(self):
        d = self.d
        d.show_area.setChecked(True)
        self.assertIsNotNone(d._rubber)
        self.wait_search()
        task = self.tasks[-1]
        self.project.removeMapLayer(self.layer.id())
        self.assertTrue(task.isCanceled())
        self.assertIsNone(d._rubber)
        self.assertIsNone(task.callback)
        self.assertFalse(d._search_timer.isActive())
        task.finished(False)
        self.assertIsNone(d._area)

    def test_error_cancel_and_disposal(self):
        d = self.d
        with patch.object(ui.satellite_sentinel, 'search', side_effect=ValueError('Sin servicio')):
            self.wait_search()
            self.complete()
        self.assertIn('Sin servicio',d.status.text())
        self.assertTrue(d.search_box.isEnabled())
        d.refresh.click()
        self.wait_search()
        d.cancel.click()
        task = self.complete()
        self.assertTrue(task.isCanceled())
        self.assertFalse(d.save.isEnabled())
        d.cloud.setValue(19)
        self.wait_search()
        d.dispose()
        self.assertTrue(self.tasks[-1].isCanceled())
        self.assertFalse(list(Path(self.temp.name).iterdir()))
