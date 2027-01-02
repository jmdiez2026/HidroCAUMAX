"""Exercise the shared CLC panel and vector actions through both QGIS dialogs."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from osgeo import ogr, osr
from qgis.PyQt.QtCore import QPoint, QSettings, Qt
from qgis.PyQt.QtTest import QTest
from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer
from qgis.gui import QgsLayerTreeMapCanvasBridge, QgsMapToolPan, QgsMapToolZoom

import test_basin_analysis_tabs as analysis_fixture
from caumax_consulta.clc2000_controller import Clc2000Controller, _ClipTask, _CODE, _USE, _LOCAL_SOURCE_SETTING
from caumax_consulta.clc2000_source import CLC_DATASET_URL
from caumax_consulta.delineation_cleanup import CLC_OWNER, IGME_OWNER, clear_delineation_layers
from caumax_consulta.igme_hydrogeology import HydrogeologyFeature, HydrogeologyResult, HydrogeologyRow

_CALCULATE_CLC = Clc2000Controller._calculate


class CLCDialogTests(TestCase):
    @classmethod
    def setUpClass(cls):
        analysis_fixture.BasinAnalysisTabTests.setUpClass()

    def setUp(self):
        settings_folder = self.enterContext(TemporaryDirectory(prefix='hidrocaumax_clc_settings_'))
        self.settings = QSettings(str(Path(settings_folder) / 'settings.ini'), QSettings.IniFormat)
        self.enterContext(patch('caumax_consulta.clc2000_controller.QgsSettings', return_value=self.settings))
        self.ui = analysis_fixture.BasinAnalysisTabTests()
        self.ui.setUp()
        self.addCleanup(self.ui.doCleanups)
        self.addCleanup(self.ui.fixture.tearDown)
        self.folder = self.ui.fixture.folder
        self.source = self.folder / 'CLC2000.gpkg'
        source = ogr.GetDriverByName('GPKG').CreateDataSource(str(self.source))
        crs = osr.SpatialReference()
        crs.ImportFromEPSG(25830)
        layer = source.CreateLayer('CLC2000', crs, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn('CODE_00', ogr.OFTString))
        for code, rectangle in (('211', (499000, 4699200, 500075, 4700800)),
                                ('311', (500075, 4699200, 501000, 4700800))):
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetField('CODE_00', code)
            feature.SetGeometry(ogr.CreateGeometryFromWkb(self.wkb(rectangle)))
            self.assertEqual(layer.CreateFeature(feature), 0)
        layer = source = None
        self.ui.fixture.iface.setActiveLayer = lambda layer: None
        self.ui.fixture.iface.showAttributeTable = lambda layer: None

    @staticmethod
    def wkb(rectangle):
        return bytes(QgsGeometry.fromRect(QgsRectangle(*rectangle)).asWkb())

    def calculate(self, dialog, analysis):
        dialog.basin_hydrology_widget.set_analysis(analysis)
        controller = dialog._clc2000_controller
        task = _ClipTask(analysis, self.source, controller._finished)
        controller._task = task
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        return controller

    def publish_hydrogeology(self, dialog):
        controller = dialog._igme_hydrogeology_controller
        features = tuple(HydrogeologyFeature(code, name, '', self.wkb(rectangle))
                         for code, name, rectangle in (
            ('A-1,2', 'Gravas', (500000, 4699800, 500050, 4699900)),
            ('A-1,2', 'Gravas', (500100, 4699800, 500150, 4699900)),
            ('B-2,7', 'Calizas', (500000, 4699900, 500150, 4700000)),
        ))
        rows = (HydrogeologyRow('A-1,2', 'Gravas', '', .01, 100 / 3),
                HydrogeologyRow('B-2,7', 'Calizas', '', .015, 50),
                HydrogeologyRow('', 'Sin datos', '', .005, 50 / 3))
        summary = 'Sustrato calizo.\n\nRecarga potencial en las zonas permeables.'
        result = HydrogeologyResult(rows, summary, features, (), controller.analysis.crs_wkt, .03, .005, 0.)
        task = SimpleNamespace(result=result)
        controller._task = task
        controller._finished(task, True)
        return controller

    @staticmethod
    def selected_code(table):
        selected = table.selectionModel().selectedRows()
        return selected[0].data(Qt.UserRole) if selected else None

    def enable_calculation(self):
        # The shared dialog fixture suppresses automatic vector downloads.
        # Restore this controller only; its task manager still queues without running.
        self.enterContext(patch.object(Clc2000Controller, '_calculate', _CALCULATE_CLC))
        for dialog in self.ui.dialogs:
            dialog._clc2000_controller.set_analysis(dialog.analysis)
            dialog._clc2000_controller._cancel()

    def test_confirmed_basin_uses_official_archive_and_shows_only_the_table(self):
        self.enable_calculation()
        self.enterContext(patch('caumax_consulta.clc2000_national.national_crop', return_value=None))
        self.enterContext(patch('caumax_consulta.clc2000_refinement._siose_records', return_value=[]))
        results, downloads = self.folder / 'CLC2000', self.folder / 'Descargas'
        for folder in (results, downloads):
            folder.mkdir()
        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=results), \
                patch('caumax_consulta.clc2000_controller.QStandardPaths.writableLocation',
                      return_value=str(downloads)), \
                patch('caumax_consulta.clc2000_controller.QFileDialog.getOpenFileName') as choose, \
                patch('caumax_consulta.clc2000_source.fetch_clc2000') as remote:
            for existing, folder in zip(self.ui.dialogs, (results, downloads)):
                with self.subTest(method=existing.query.source_kind, folder=folder.name):
                    self.settings.remove(_LOCAL_SOURCE_SETTING)
                    archive = folder / 'CLC2000_GPKG.ZIP'
                    with ZipFile(archive, 'w') as package:
                        package.write(self.source, 'corine2000/CLC2000.gpkg')
                    self.ui.fixture.query = existing.query
                    dialog = self.ui.fixture.make_dialog()
                    controller = dialog._clc2000_controller
                    basin = replace(dialog.analysis.basin, area_m2=20000,
                                    geometry_wkb=self.wkb((500025, 4699800, 500125, 4700000)))
                    dialog.basin_hydrology_widget.set_analysis(replace(dialog.analysis, basin=basin))
                    self.ui.fixture.app.processEvents()
                    task = controller._task
                    self.assertIsNotNone(task)
                    self.assertIn(task, self.ui.fixture.manager.tasks)
                    self.assertEqual(task.source_path, str(archive))
                    self.assertTrue(task.cnig_archive)
                    self.assertTrue(task.run(), task.error)
                    task.finished(True)
                    table = controller.widget.table
                    self.assertEqual(table.rowCount(), 2)
                    self.assertEqual([(table.item(row, 0).text(), table.item(row, 2).text(),
                                       table.item(row, 3).text()) for row in range(2)],
                                     [('211', '0,01', '50'), ('311', '0,01', '50')])
                    self.assertFalse(any(layer.customProperty(CLC_OWNER)
                                         for layer in controller.project.mapLayers().values()))
                    self.assertEqual(self.settings.value(_LOCAL_SOURCE_SETTING), str(archive))
                    choose.assert_not_called()
                    remote.assert_not_called()
                    controller.clear()
                    archive.unlink()

    def test_service_failure_offers_official_download_and_remembers_a_valid_local_crop(self):
        self.enable_calculation()
        archive = self.folder / 'CLC2000.zip'
        with ZipFile(archive, 'w') as package:
            package.write(self.source, 'CLC2000.gpkg')
        for dialog, source in zip(self.ui.dialogs, (self.source, archive)):
            with self.subTest(method=dialog.query.source_kind, suffix=source.suffix):
                self.settings.remove(_LOCAL_SOURCE_SETTING)
                controller = dialog._clc2000_controller
                controller._cancel()
                self.ui._show(dialog)
                self.ui._select_tab(dialog, dialog.analysis_tab_ids.index(3))
                task = _ClipTask(controller.analysis, None, controller._finished)
                task.error = 'Los servicios CLC2000 no responden.'
                controller._task = task
                task.finished(False)
                widget = controller.widget
                self.assertTrue(widget.download_label.isVisible())
                self.assertIn(CLC_DATASET_URL, widget.download_label.text())
                self.assertTrue(widget.download_label.openExternalLinks())
                self.assertTrue(widget.clip_button.isEnabled())
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getOpenFileName',
                           return_value=(str(source), '')):
                    widget.clip_button.click()
                local_task = controller._task
                self.assertEqual(local_task.source_path, str(source))
                self.assertFalse(self.settings.contains(_LOCAL_SOURCE_SETTING))
                self.assertTrue(local_task.run(), local_task.error)
                local_task.finished(True)
                self.assertEqual(self.settings.value(_LOCAL_SOURCE_SETTING), str(source))
                self.assertTrue(widget.download_label.isHidden())
                self.assertTrue(controller.result.features)
                self.ui.fixture.query = replace(self.ui.fixture.query, source_kind=dialog.query.source_kind)
                reopened_dialog = self.ui.fixture.make_dialog()
                reopened = reopened_dialog._clc2000_controller
                reopened.set_analysis(reopened_dialog.analysis)
                reopened._cancel()
                reopened._calculate()
                self.assertEqual(reopened._task.source_path, str(source))
                reopened._cancel()

    def test_missing_or_broken_remembered_sources_retry_online_in_both_dialogs(self):
        self.enable_calculation()
        broken = self.folder / 'broken.gpkg'
        broken.write_text('This is not a GeoPackage.', encoding='utf-8')
        for dialog in self.ui.dialogs:
            for source in (self.folder / 'missing.gpkg', broken):
                with self.subTest(method=dialog.query.source_kind, source=source.name):
                    self.settings.setValue(_LOCAL_SOURCE_SETTING, str(source))
                    self.ui.fixture.query = replace(self.ui.fixture.query, source_kind=dialog.query.source_kind)
                    reopened = self.ui.fixture.make_dialog()
                    controller = reopened._clc2000_controller
                    controller.set_analysis(reopened.analysis)
                    controller._cancel()
                    controller._calculate()
                    if source.exists():
                        local_task = controller._task
                        self.assertEqual(local_task.source_path, str(source))
                        self.assertFalse(local_task.run())
                        local_task.finished(False)
                    self.assertIsNotNone(controller._task)
                    self.assertIsNone(controller._task.source_path)
                    self.assertFalse(self.settings.contains(_LOCAL_SOURCE_SETTING))
                    online = controller._task
                    online.error = 'El servicio sigue sin responder.'
                    online.finished(False)
                    self.assertIsNone(controller._task)
                    self.assertFalse(controller.widget.download_label.isHidden())

    def test_cancelled_local_crop_does_not_retry_or_forget_the_source(self):
        self.enable_calculation()
        for dialog in self.ui.dialogs:
            with self.subTest(method=dialog.query.source_kind):
                controller = dialog._clc2000_controller
                controller._cancel()
                controller._source_path = str(self.source)
                self.settings.setValue(_LOCAL_SOURCE_SETTING, str(self.source))
                controller._calculate()
                task = controller._task
                queued = len(self.ui.fixture.manager.tasks)
                task.cancel()
                task.finished(False)
                self.assertIsNone(controller._task)
                self.assertEqual(len(self.ui.fixture.manager.tasks), queued)
                self.assertEqual(self.settings.value(_LOCAL_SOURCE_SETTING), str(self.source))
                self.assertTrue(controller.widget.download_label.isHidden())

    def test_valid_local_file_without_basin_coverage_is_not_remembered(self):
        self.enable_calculation()
        for dialog in self.ui.dialogs:
            with self.subTest(method=dialog.query.source_kind):
                controller = dialog._clc2000_controller
                basin = replace(dialog.analysis.basin, area_m2=30000,
                                geometry_wkb=self.wkb((600000, 4599800, 600150, 4600000)))
                controller.set_analysis(replace(dialog.analysis, basin=basin))
                controller._cancel()
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getOpenFileName',
                           return_value=(str(self.source), '')):
                    controller.widget.clip_button.click()
                task = controller._task
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.assertFalse(controller.result.features)
                self.assertFalse(self.settings.contains(_LOCAL_SOURCE_SETTING))
                self.assertTrue(controller.widget.clip_button.isEnabled())
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getOpenFileName',
                           return_value=('', '')) as choose:
                    controller.widget.clip_button.click()
                self.assertTrue(choose.called)

    def test_partial_local_crop_is_kept_only_when_selected_explicitly(self):
        self.enable_calculation()
        for dialog in self.ui.dialogs:
            with self.subTest(method=dialog.query.source_kind):
                controller = dialog._clc2000_controller
                basin = replace(dialog.analysis.basin, area_m2=40000,
                                geometry_wkb=self.wkb((498900, 4699800, 499100, 4700000)))
                partial = replace(dialog.analysis, basin=basin)
                controller.set_analysis(partial)
                controller._cancel()
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getOpenFileName',
                           return_value=(str(self.source), '')):
                    controller.widget.clip_button.click()
                task = controller._task
                self.assertTrue(task.run(), task.error)
                task.finished(True)
                self.assertTrue(controller.result.features)
                self.assertAlmostEqual(controller.result.uncovered_km2, .02)
                self.assertTrue(any(not row.code for row in controller.result.rows))
                self.assertFalse(self.settings.contains(_LOCAL_SOURCE_SETTING))

                self.settings.setValue(_LOCAL_SOURCE_SETTING, str(self.source))
                self.ui.fixture.query = replace(self.ui.fixture.query, source_kind=dialog.query.source_kind)
                reopened = self.ui.fixture.make_dialog()._clc2000_controller
                reopened.set_analysis(partial)
                reopened._cancel()
                reopened._calculate()
                local_task = reopened._task
                self.assertTrue(local_task.run(), local_task.error)
                local_task.finished(True)
                self.assertIsNone(reopened.result)
                self.assertIsNone(reopened._task.source_path)
                self.assertFalse(self.settings.contains(_LOCAL_SOURCE_SETTING))
                reopened._cancel()

    def test_clc_actions_form_a_compact_left_aligned_column(self):
        for dialog in self.ui.dialogs:
            with self.subTest(method=dialog.query.source_kind):
                widget = dialog.basin_hydrology_widget.clc2000_widget
                actions = widget._actions.layout()
                self.assertEqual(
                    [actions.itemAt(i).widget() for i in range(actions.count())],
                    [widget.wms_button, widget.clip_button, widget.buffer_check,
                     widget.palette_button, widget.export_button, widget.edit_button])
                self.assertIn('#16532b', widget.wms_button.styleSheet())
                self.assertFalse(widget.wms_button.icon().isNull())
                for button in (widget.clip_button, widget.palette_button,
                               widget.export_button, widget.edit_button):
                    self.assertIn('text-align: left', button.styleSheet())
                widget.set_rows([('211', 'Tierras de labor en secano', 16.13, 37.96)])
                header = widget.table.horizontalHeader()
                original_mode = header.sectionResizeMode(1)
                header.setSectionResizeMode(1, header.Fixed)
                widget.table.setColumnWidth(1, 300)
                widget._fit_rows()
                self.assertEqual(widget.table.rowHeight(0),
                                 widget.table.fontMetrics().height() + 3)
                header.setSectionResizeMode(1, original_mode)

    def test_wms_default_and_historical_maps_remain_available_without_vector_results(self):
        for dialog in self.ui.dialogs:
            with self.subTest(method=dialog.query.source_kind):
                controller = dialog._clc2000_controller
                controller.set_analysis(None)
                button = controller.widget.wms_button
                self.assertTrue(button.isEnabled())
                self.assertEqual(button.text(), 'Abrir WMS')
                self.assertEqual([action.text() for action in button.menu().actions()],
                                 ['Superficies de cubierta terrestre', 'CORINE 2000'])
                with patch('caumax_consulta.clc2000_wms.add_land_cover_wms_layer') as open_map, \
                        patch.object(controller, '_notify') as notify:
                    button.click()
                    open_map.assert_called_once_with(project=controller.project, historical=False)
                    open_map.reset_mock()
                    button.menu().actions()[1].trigger()
                    open_map.assert_called_once_with(project=controller.project, historical=True)
                    controller.set_analysis(dialog.analysis)
                    controller._cancel()
                    task = _ClipTask(controller.analysis, None, controller._finished)
                    task.error = 'Servicio vectorial no disponible.'
                    controller._task = task
                    task.finished(False)
                    self.assertTrue(button.isEnabled())
                    open_map.side_effect = RuntimeError('El WMS tampoco responde.')
                    button.click()
                    notify.assert_called_once_with('El WMS tampoco responde.')
                    self.assertIsNone(controller.result)
                    self.assertIsNone(controller._task)
                    self.assertEqual(controller.widget.table.rowCount(), 0)

    def test_summary_recalculation_and_vector_controls_in_both_dialogs(self):
        for method, dialog in zip(('SNCZI', 'IC52'), self.ui.dialogs):
            with self.subTest(method=method), patch(
                    'caumax_consulta.clc2000_controller.results_directory', return_value=self.folder):
                self.ui._show(dialog)
                widget = dialog.basin_hydrology_widget.clc2000_widget
                self.ui._select_tab(dialog, 1)
                self.assertFalse(widget.isVisible())
                threshold_tab = dialog.analysis_tab_ids.index(3)
                self.ui._select_tab(dialog, threshold_tab)
                self.assertEqual(dialog.analysis_tabs.tabText(threshold_tab), 'Umbral Po')
                self.assertTrue(widget.isVisible())
                basin_shape = replace(dialog.analysis.basin, area_m2=30000,
                                      geometry_wkb=self.wkb((500000, 4699800, 500150, 4700000)))
                analysis = replace(dialog.analysis, basin=basin_shape)
                controller = self.calculate(dialog, analysis)
                if method == 'SNCZI':
                    controller.result = replace(controller.result, source_name='CLC2000 EEA',
                                                source_url='https://land.copernicus.eu/', attribution='EEA')
                    controller._show_summary(controller.result.rows)
                    self.assertEqual(widget.table.toolTip(), 'Fuente: CLC2000 EEA')
                self.assertEqual([widget.table.item(i, 0).text() for i in range(2)], ['211', '311'])
                self.assertEqual([widget.table.item(i, 3).text() for i in range(2)], ['50', '50'])
                self.assertIsNone(controller._layer('basin'))
                self.assertFalse(widget.buffer_check.isChecked())
                widget.buffer_check.setChecked(True)
                self.assertIsNone(controller._layer('basin'))
                self.assertIsNone(controller._layer('buffer'))
                widget.clip_button.click()
                basin = controller._layer('basin')
                self.assertTrue(basin.isValid())
                self.assertEqual(basin.attributionUrl(), controller.result.source_url or CLC_DATASET_URL)
                if method == 'SNCZI':
                    self.assertEqual(basin.attribution(), 'EEA')
                self.assertEqual({f[_CODE] for f in basin.getFeatures()}, {'211', '311'})
                band = controller._layer('buffer')
                self.assertTrue(band.readOnly())
                for feature in band.getFeatures():
                    self.assertLess(feature.geometry().intersection(
                        QgsGeometry.fromRect(QgsRectangle(500000, 4699800, 500150, 4700000))).area(), .01)
                widget.buffer_check.setChecked(False)
                self.assertFalse(controller.project.layerTreeRoot().findLayer(band.id()).isVisible())
                widget.palette_changed.emit('contraste')
                self.assertEqual(len(basin.renderer().categories()), 2)

                widget.edit_button.click()
                self.assertEqual(widget.edit_button.text(), 'Guardar edición')
                first = next(f for f in basin.getFeatures() if f[_CODE] == '211')
                self.assertTrue(basin.changeAttributeValue(first.id(), basin.fields().indexFromName(_CODE), '311'))
                self.assertTrue(basin.getFeature(first.id())[_USE])
                widget.edit_button.click()
                self.assertFalse(basin.isEditable())
                self.assertEqual(widget.table.rowCount(), 1)
                self.assertEqual(widget.table.item(0, 3).text(), '100')
                if method == 'SNCZI':
                    self.assertEqual(controller.result.source_name, 'CLC2000 EEA')
                    self.assertEqual(controller.result.attribution, 'EEA')

                target = self.folder / f'{method}_CLC2000.shp'
                with patch('caumax_consulta.clc2000_controller.QFileDialog.getSaveFileName',
                           return_value=(str(target), 'Shapefile (*.shp)')):
                    widget.export_button.click()
                exported = QgsVectorLayer(str(target), 'Exportado', 'ogr')
                self.assertTrue(exported.isValid())
                self.assertEqual({f[_CODE] for f in exported.getFeatures()}, {'311'})
                del exported

                widget.clip_button.click()
                self.assertIsNone(controller._basin_layer())
                self.assertTrue(target.is_file())
                widget.clip_button.click()
                basin = controller._basin_layer()
                self.assertEqual({f[_CODE] for f in basin.getFeatures()}, {'311'})
                self.assertEqual(widget.table.item(0, 3).text(), '100')

                fine_shape = replace(basin_shape, cell_width=5, cell_height=5, area_m2=14250,
                                     geometry_wkb=self.wkb((500075, 4699810, 500150, 4700000)))
                fine = replace(analysis, basin=fine_shape)
                old_layer = basin.id()
                self.calculate(dialog, fine)
                self.assertIsNone(controller.project.mapLayer(old_layer))
                self.assertIsNone(controller._layer('basin'))
                self.assertIsNone(controller._layer('buffer'))
                self.assertEqual(widget.table.item(0, 0).text(), '311')
                self.assertEqual(widget.table.item(0, 3).text(), '100')
                widget.clip_button.click()
                self.assertIsNotNone(controller._layer('basin'))
                controller.clear()

    def test_both_vector_tables_link_to_the_canvas_in_each_analysis(self):
        canvas, project = self.ui.fixture.canvas, self.ui.fixture.project
        root = project.layerTreeRoot()
        bridge = QgsLayerTreeMapCanvasBridge(root, canvas)
        bridge.setAutoSetupOnFirstLayer(False)
        canvas.setAttribute(Qt.WA_DontShowOnScreen)
        canvas.resize(360, 360)
        canvas.show()
        extent = QgsRectangle(499970, 4699770, 500180, 4700030)
        pan, zoom = QgsMapToolPan(canvas), QgsMapToolZoom(canvas, False)
        canvas.setMapTool(pan)
        lower_left, lower_right, lower_gap, upper_right = (QgsPointXY(*xy) for xy in (
            (500025, 4699850), (500125, 4699850), (500075, 4699850), (500125, 4699950)))

        def pixel(point):
            location = canvas.getCoordinateTransform().transform(point)
            return QPoint(round(location.x()), round(location.y()))

        def click(point, modifiers=Qt.NoModifier):
            QTest.mouseClick(canvas.viewport(), Qt.LeftButton, modifiers, pixel(point))

        def refresh_canvas_layers():
            self.ui.fixture.app.processEvents()
            bridge.setCanvasLayers()
            self.ui.fixture.app.processEvents()

        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder), \
                patch('caumax_consulta.igme_hydrogeology_controller.results_directory', return_value=self.folder):
            for dialog in self.ui.dialogs:
                with self.subTest(method=dialog.query.source_kind):
                    self.ui._show(dialog)
                    self.ui._select_tab(dialog, dialog.analysis_tab_ids.index(3))
                    canvas.setExtent(extent)
                    basin = replace(dialog.analysis.basin, area_m2=30000,
                                    geometry_wkb=self.wkb((500000, 4699800, 500150, 4700000)))
                    clc = self.calculate(dialog, replace(dialog.analysis, basin=basin))
                    igme = self.publish_hydrogeology(dialog)
                    self.assertTrue(igme.widget.summary_label.isVisible())
                    self.assertIn('\n\n', igme.result.summary)
                    self.assertEqual(igme.widget.summary_label.text(), igme.result.summary.replace('\n\n', '\n'))
                    clc.widget.table.selectRow(0)
                    refresh_canvas_layers()
                    self.assertIsNone(clc._layer('basin'))
                    self.assertIsNone(clc._map_link.selection._highlight)
                    clc.widget.table.clearSelection()
                    clc.widget.clip_button.click()
                    clc.widget.table.selectRow(0)
                    refresh_canvas_layers()
                    clc_layer = clc._layer('basin')
                    self.assertIn(clc_layer, canvas.layers())
                    highlight = clc._map_link.selection._highlight
                    self.assertIsNotNone(highlight)
                    self.assertTrue(highlight.isVisible())
                    self.assertTrue(highlight.asGeometry().contains(QgsGeometry.fromPointXY(lower_left)))
                    self.assertFalse(highlight.asGeometry().contains(QgsGeometry.fromPointXY(lower_right)))

                    igme.widget.table.selectRow(0)
                    refresh_canvas_layers()
                    igme_layer = next(layer for layer in canvas.layers()
                                      if layer.customProperty(IGME_OWNER) == 'basin')
                    self.assertIsNone(clc._map_link.selection._highlight)
                    highlight = igme._map_link.selection._highlight
                    self.assertIsNotNone(highlight)
                    self.assertTrue(highlight.isVisible())
                    geometry = highlight.asGeometry()
                    self.assertTrue(geometry.contains(QgsGeometry.fromPointXY(lower_left)))
                    self.assertTrue(geometry.contains(QgsGeometry.fromPointXY(lower_right)))
                    self.assertFalse(geometry.intersects(QgsGeometry.fromPointXY(lower_gap)))

                    canvas.setCurrentLayer(clc_layer)
                    click(upper_right)
                    self.assertEqual(self.selected_code(clc.widget.table), '311')
                    self.assertNotEqual(self.selected_code(igme.widget.table), 'B-2,7')
                    canvas.setCurrentLayer(igme_layer)
                    click(upper_right)
                    self.assertEqual(self.selected_code(igme.widget.table), 'B-2,7')
                    click(lower_gap)
                    click(lower_left, Qt.ControlModifier)
                    self.assertEqual(self.selected_code(igme.widget.table), 'B-2,7')
                    self.assertFalse(clc_layer.selectedFeatureIds())
                    self.assertFalse(igme_layer.selectedFeatureIds())

                    start = pixel(lower_left)
                    QTest.mousePress(canvas.viewport(), Qt.LeftButton, pos=start)
                    QTest.mouseMove(canvas.viewport(), start + QPoint(14, 0))
                    QTest.mouseRelease(canvas.viewport(), Qt.LeftButton, pos=start + QPoint(14, 0))
                    self.assertEqual(self.selected_code(igme.widget.table), 'B-2,7')
                    canvas.setExtent(extent)
                    canvas.setMapTool(zoom)
                    click(lower_left)
                    self.assertEqual(self.selected_code(igme.widget.table), 'B-2,7')
                    self.assertIs(canvas.mapTool(), zoom)
                    canvas.setMapTool(pan)
                    canvas.setExtent(extent)

                    self.ui._select_tab(dialog, 1)
                    self.assertIsNone(igme._map_link.selection._highlight)
                    previous = self.selected_code(igme.widget.table)
                    click(lower_left)
                    self.assertEqual(self.selected_code(igme.widget.table), previous)
                    self.ui._select_tab(dialog, dialog.analysis_tab_ids.index(3))
                    click(upper_right)
                    self.assertIsNotNone(igme._map_link.selection._highlight)

                    root.findLayer(igme_layer.id()).setItemVisibilityChecked(False)
                    refresh_canvas_layers()
                    self.assertIsNone(igme._map_link.selection._highlight)
                    canvas.setCurrentLayer(clc_layer)
                    click(lower_left)
                    self.assertEqual(self.selected_code(clc.widget.table), '211')
                    project.removeMapLayer(clc_layer.id())
                    refresh_canvas_layers()
                    self.assertIsNone(clc._map_link.selection._highlight)
                    clc.clear()
                    igme.clear()
                    dialog.hide()

    def test_repeat_clip_removes_only_the_selected_vector_and_reuses_summary(self):
        self.enterContext(patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder))
        self.enterContext(patch('caumax_consulta.igme_hydrogeology_controller.results_directory', return_value=self.folder))
        for dialog in self.ui.dialogs:
            clc = self.calculate(dialog, dialog.analysis)
            igme = self.publish_hydrogeology(dialog)
            for controller in (clc, igme):
                with self.subTest(method=dialog.windowTitle(), clip=controller.widget.clip_button.text()):
                    widget = controller.widget
                    result = controller.result
                    rows = widget.table.rowCount()
                    widget.clip_button.click()
                    if widget.buffer_check.isEnabled():
                        widget.buffer_check.setChecked(True)
                    ids = set(controller._layers.values())
                    paths = tuple(controller._paths.values())
                    self.assertTrue(paths)
                    self.assertTrue(all(path.is_file() for path in paths))
                    layers = set(controller.project.mapLayers())
                    widget.clip_button.click()
                    self.assertEqual(set(controller.project.mapLayers()), layers - ids)
                    self.assertFalse(widget.buffer_check.isChecked())
                    self.assertIs(controller.result, result)
                    self.assertEqual(widget.table.rowCount(), rows)
                    for path in paths:
                        self.assertFalse(path.exists(), path)
                    self.assertTrue(self.source.is_file())
                    widget.clip_button.click()
                    self.assertTrue(controller._basin_layer().isValid())
                    self.assertNotIn(controller._paths['basin'], paths)
                    saved = controller._paths['basin']
                    dialog._preserve_working_crops()
                    widget.clip_button.click()
                    self.assertIsNone(controller._basin_layer())
                    self.assertTrue(saved.exists())

    def test_manual_circle_discards_only_unshared_working_files_before_project_save(self):
        from qgis.PyQt.QtXml import QDomDocument
        from caumax_consulta.rational_manual_hydrology import ManualHydrologyWidget
        from caumax_consulta.rational_manual_series import ManualContext

        self.enterContext(patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder))
        manual = ManualHydrologyWidget(iface=self.ui.fixture.iface)
        self.addCleanup(manual.deleteLater)
        self.addCleanup(manual.close)
        self.addCleanup(manual.dispose)
        manual.show_threshold(True)
        manual.show()
        with patch.object(manual._po, 'calculate'):
            manual.update_result(None, ManualContext(500075., 4699900.))
        controller = manual._soil_controllers[1]
        task = _ClipTask(manual.analysis, self.source, controller._finished)
        controller._task = task
        self.assertTrue(task.run(), task.error)
        task.finished(True)
        button = controller.widget.clip_button
        project = controller.project
        for scenario in ('none', 'duplicate', 'project'):
            with self.subTest(scenario=scenario):
                button.click()
                path = controller._paths['basin']
                self.assertTrue(path.exists())
                if scenario == 'duplicate':
                    copy = QgsVectorLayer(str(path), 'Otra capa', 'ogr')
                    self.assertTrue(copy.isValid())
                    project.addMapLayer(copy)
                elif scenario == 'project':
                    project.writeProject.emit(QDomDocument())
                button.click()
                self.assertIsNone(controller._basin_layer())
                self.assertEqual(path.exists(), scenario != 'none')
                if scenario == 'duplicate':
                    self.assertTrue(project.mapLayer(copy.id()).isValid())
                    project.removeMapLayer(copy.id())

    def test_pending_vector_edits_are_kept_when_clearing_delineation(self):
        dialog = self.ui.dialogs[0]
        with patch('caumax_consulta.clc2000_controller.results_directory', return_value=self.folder):
            controller = self.calculate(dialog, dialog.analysis)
            controller.edit()
            layer = controller._layer('basin')
            for feature in layer.getFeatures():
                self.assertTrue(layer.changeAttributeValue(feature.id(), layer.fields().indexFromName(_CODE), '324'))
            self.assertTrue(layer.isModified())
            layer_id = layer.id()
            with patch.object(controller, '_notify') as notify:
                controller.widget.clip_button.click()
            self.assertIn('edición pendiente', notify.call_args.args[0])
            self.assertEqual(controller._basin_layer().id(), layer_id)
            self.assertTrue(layer.isModified())
            controller.clear()
            clear_delineation_layers(controller.project)
            self.assertIsNotNone(controller.project.mapLayer(layer_id))
            self.assertTrue(layer.rollBack())
            controller.project.removeMapLayer(layer_id)
