"""Automatic tools and shared toolbar actions, including busy state and unload."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch, sentinel

from qgis.PyQt.QtCore import QEvent, QObject, QPoint, Qt, pyqtSignal
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QMainWindow, QPushButton, QToolBar, QToolButton
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.gui import QgsMapCanvas, QgsRubberBand

from caumax_consulta import native_plugin as native
from caumax_consulta import map_services as maps


class QgisStartup(QObject):
    initializationCompleted = pyqtSignal()


class ToolbarTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QgsApplication.instance() or QgsApplication([], False)
        cls.app.initQgis()

    def setUp(self):
        for name in ('_confirm', 'ensure_base_layers'):
            patcher = patch('caumax_consulta.toolbar_cleanup.' + name, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.storage_mocks = {}
        for name in ('prepare_export_directory', 'restore_exports', 'preserve_exports'):
            storage = patch('caumax_consulta.improved_storage.' + name)
            self.storage_mocks[name] = storage.start(); self.addCleanup(storage.stop)
        project = QgsProject.instance()
        before = set(project.mapLayers())
        self.addCleanup(lambda: project.removeMapLayers(list(set(project.mapLayers()) - before)))
        self.window = QMainWindow()
        self.window.setAttribute(Qt.WA_DontShowOnScreen)
        plugin_menu = self.window.menuBar().addMenu('Complementos')
        caumax_menu = plugin_menu.addMenu('CAUMAX')
        self.load_native_layers = Mock()
        caumax_menu.addAction('CARGAR CAPAS CAUMAX', self.load_native_layers)
        self.startup = QgisStartup()
        self.messages = Mock()
        self.iface = SimpleNamespace(mainWindow=lambda: self.window,
            addToolBar=self.window.addToolBar, addPluginToMenu=Mock(), removePluginMenu=Mock(),
            pluginMenu=lambda: plugin_menu,
            messageBar=lambda: self.messages,
            initializationCompleted=self.startup.initializationCompleted)
        self.services = []
        for name in ('CaumaxBridge', 'RationalExportBridge', 'RationalInputsBridge',
                     'RationalLayersBridge', 'VisibleDemController', 'UpdateNotifier'):
            replacement = patch.object(native, name)
            self.services.append(replacement.start())
            self.addCleanup(replacement.stop)
        self.plugin = native.NativeCaumaxPlugin(self.iface)
        self.plugin.initGui()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.plugin.unload()
        self.window.close()
        self.window.deleteLater()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)

    def test_delineation_shortcuts_keep_official_menu_and_never_switch_basins(self):
        plugin = self.plugin
        root = self.iface.pluginMenu().actions()[0].menu()
        dialog = QDialog(self.window)
        dialog.query = SimpleNamespace(source_kind='free_basin')
        dialog._disposed = dialog._delineation_cleared = dialog._resolution_pending = False
        dialog._surface_valid, dialog._surface_pending = True, False
        grid = SimpleNamespace(area_m2=3_110_000., cell_width=25.)
        plugin._dialogs['free_basin'] = dialog
        try:
            for shortcut, tool in [(plugin._rational_menu,'rational'),(plugin._max_flow_menu,'maximum')]:
                dialog.analysis = grid
                official = root.addMenu(shortcut.source_title)
                action = official.addAction('Consulta original')
                shortcut.refresh()
                active, separator, original = shortcut.actions()
                mdt = 'MDT25m' if tool == 'rational' else 'MDT 25 m'
                self.assertEqual(active.text(), f'Usar cuenca delineada · 3,11 km² · {mdt}')
                self.assertTrue(separator.isSeparator())
                self.assertIs(original,action)
                self.assertEqual(official.actions(),[action])
                with patch.object(plugin,'_open_free_tool') as launch:
                    active.trigger()
                    launch.assert_called_once_with(dialog,tool)
                    dialog.analysis = SimpleNamespace(area_m2=52e6,cell_width=5.)
                    active.trigger()
                    self.assertEqual(launch.call_count,1)
                shortcut.refresh()
                if tool == 'rational':
                    self.assertEqual(shortcut.actions(), [action])
                else:
                    self.assertTrue(shortcut.actions()[0].isEnabled())
        finally:
            plugin._dialogs.pop('free_basin')
        plugin._rational_menu.refresh()
        self.assertEqual(len(plugin._rational_menu.actions()),1)

    def test_rational_shortcut_shows_an_eligible_free_basin_in_green(self):
        plugin = self.plugin
        menu = plugin._rational_menu
        official = self.iface.pluginMenu().actions()[0].menu().addMenu(menu.source_title)
        original = official.addAction('Consulta original')
        menu.refresh()
        self.assertEqual(menu.actions(), [original])

        dialog = QDialog(self.window)
        dialog.dispose = Mock()
        dialog.query = SimpleNamespace(source_kind='free_basin')
        dialog._disposed = dialog._delineation_cleared = dialog._resolution_pending = False
        dialog._surface_valid, dialog._surface_pending = True, False
        plugin._dialogs['free_basin'] = dialog
        dialog.analysis = None
        menu.refresh()
        self.assertIs(menu.actions()[-1], original)
        self.assertIsNone(menu._highlighted_basin_action)
        self.assertFalse(any(action.text().startswith('Usar cuenca delineada') for action in menu.actions()))

        dialog.analysis = SimpleNamespace(area_m2=50_000_001., cell_width=25.)
        menu.refresh()
        self.assertEqual(menu.actions(), [original])

        dialog.analysis = SimpleNamespace(area_m2=50_000_000., cell_width=25.)
        menu.popup(self.window.mapToGlobal(QPoint(10, 55)))
        self.app.processEvents()
        active, separator, native_action = menu.actions()
        self.assertTrue(active.isEnabled())
        self.assertEqual(active.text(), 'Usar cuenca delineada · 50,00 km² · MDT25m')
        self.assertTrue(separator.isSeparator())
        self.assertIs(native_action, original)

        def action_color(action):
            rect = menu.actionGeometry(action)
            point = rect.bottomRight() - QPoint(5, 5)
            image = menu.grab().toImage()
            return image.pixelColor(point * image.devicePixelRatio()).name()

        menu.setActiveAction(None)
        self.assertEqual(action_color(active), '#e4f3dd')
        self.assertNotEqual(action_color(original), '#e4f3dd')
        menu.setActiveAction(active)
        self.assertEqual(action_color(active), '#cee8c4')
        with patch.object(plugin, '_open_free_tool') as launch:
            QTest.keyClick(menu, Qt.Key_Return)
            launch.assert_called_once_with(dialog, 'rational')
        self.assertEqual(official.actions(), [original])

    def test_toolbar_includes_native_shortcuts_and_locality_is_last(self):
        p = self.plugin
        self.assertEqual(p._toolbar.objectName(), 'HidroCAUMAXToolbar')
        expected = [p.action, p.open_action, p.satellite_action, p.clark_action,
                    p.layers_action, p.clear_layers_action, p.update_action, p.help_action]
        self.assertEqual(p._toolbar.toolButtonStyle(), Qt.ToolButtonTextBesideIcon)
        self.assertEqual([a.iconText() for a in expected], ['HidroCAUMAX v.1.0', 'Abrir', 'Satélite',
                         'Hidrograma ModClark', 'Capas', 'Limpiar', 'Actualizar', 'Ayuda'])
        self.assertNotIn(p.hydraulics_action, p._toolbar.actions())
        self.iface.addPluginToMenu.assert_any_call(p.MENU, p.hydraulics_action)
        self.assertNotIn(p.reference_action, p._toolbar.actions())
        self.assertEqual(p.layers_action.icon().cacheKey(), p.reference_action.icon().cacheKey())
        self.assertEqual(p._toolbar.actions(), [
            p.action, p.open_action, p.free_basin_action, p.satellite_action, p.max_flow_action,
            p.rational_menu_action, p.clark_action, p.layers_action, p.clear_layers_action,
            p.update_action, p.help_action, p._locality_action,
        ])
        self.assertEqual(p.free_basin_action.text(), 'Delineado Cuenca')
        self.assertFalse(p.free_basin_action.icon().isNull())
        self.iface.addPluginToMenu.assert_any_call(p.MENU, p.free_basin_action)
        watershed = p._toolbar.widgetForAction(p.free_basin_action)
        self.assertIs(watershed.defaultAction(), p.free_basin_action)
        self.assertEqual(watershed.text(), 'Delineado Cuenca')
        self.assertIsNone(watershed.menu())
        for action, caption in (
                (p.max_flow_action, 'Qci-n · SNCZI'),
                (p.rational_menu_action, 'Qp · Método Racional')):
            self.assertEqual(action.text(), caption)
            self.assertEqual(p._toolbar.widgetForAction(action).text(), caption)
            self.assertFalse(action.icon().isNull())
            self.assertTrue(action.toolTip())
            button = p._toolbar.widgetForAction(action)
            self.assertEqual(button.popupMode(), QToolButton.InstantPopup)
            self.assertEqual(button.toolButtonStyle(), Qt.ToolButtonTextBesideIcon)
        self.assertIs(p._toolbar.widgetForAction(p._locality_action), p._locality_search)
        self.assertEqual(p._locality_search.field.placeholderText(), 'Buscar localidad…')
        self.assertTrue(p._locality_search.field.isEnabled())
        for action in expected:
            self.assertIn(unittest.mock.call('HidroCAUMAX', action), self.iface.addPluginToMenu.call_args_list)
            self.assertFalse(action.icon().isNull(), action.text())
            self.assertTrue(action.toolTip())
            self.assertIs(p._toolbar.widgetForAction(action).defaultAction(), action)

    def test_watershed_action_opens_the_compact_picker_in_pan_mode(self):
        from qgis.gui import QgsMapCanvas, QgsMapToolPan

        plugin = self.plugin
        canvas = QgsMapCanvas(self.window)
        self.iface.mapCanvas = lambda: canvas
        pan = QgsMapToolPan(canvas)
        canvas.setMapTool(pan)
        with patch('caumax_consulta.free_basin_dialog.ProjectPickerLayers.set_classification'):
            plugin.free_basin_action.trigger()
            picker = plugin._free_basin_picker
            self.assertTrue(picker.project_canvas)
            self.assertIs(picker.canvas, canvas)
            self.assertIs(canvas.mapTool(), picker._pan_tool)
            plugin.free_basin_action.trigger()
            self.assertIs(plugin._free_basin_picker,picker)
            picker.close()
            self.assertIs(canvas.mapTool(), pan)

    def test_open_satellite_file_from_menu_does_not_require_a_basin(self):
        from caumax_consulta import satellite_dialog
        p = self.plugin
        self.assertNotIn(p.open_satellite_action, p._toolbar.actions())
        with patch.object(satellite_dialog.QFileDialog, 'getOpenFileName',
                          return_value=('', '')) as choose:
            p.open_satellite_action.trigger()
            self.assertTrue(p._satellite.isVisible())
            choose.assert_called_once()
            self.assertEqual(choose.call_args.args[1], 'Abrir proyecto de Satélite o de cuenca')
            self.assertIsNone(p._satellite._task)

    def test_satellite_toolbar_opens_one_dialog_and_cleans_up(self):
        canvas = self._satellite_canvas()
        original = canvas.mapTool()
        p = self.plugin
        button = p._toolbar.widgetForAction(p.satellite_action)
        QTest.mouseClick(button, Qt.LeftButton)
        self.app.processEvents()
        dialog = p._satellite
        self.assertTrue(dialog.isVisible())
        self.assertIsNone(p._satellite_boundary)
        self.assertIs(canvas.mapTool(), original)
        self.assertIsNone(self.iface.messageBar().currentItem())
        self.assertEqual(dialog.pick_boundary.text(), 'Indicar con ratón (500x500m)')
        self.assertEqual(dialog.open_satellite.text(), 'Abrir proyecto')
        self.assertTrue(dialog.pick_boundary.isEnabled())
        self.assertTrue(dialog.open_satellite.isEnabled())
        self.assertEqual(dialog.buffer.value(), 1.)
        self.assertFalse(dialog._search_timer.isActive())
        self.assertFalse(dialog.save.isEnabled())
        p.satellite_action.trigger()
        self.assertIs(p._satellite, dialog)
        dialog.close()
        self.assertIsNone(p._satellite)
        self.assertTrue(dialog._disposed)
        p.satellite_action.trigger()
        self.assertIsNotNone(p._satellite)
        self.assertIsNot(p._satellite, dialog)

    def _satellite_canvas(self):
        from qgis.core import QgsCoordinateReferenceSystem
        from qgis.gui import QgsMessageBar
        canvas = QgsMapCanvas(self.window)
        canvas.freeze(True)
        canvas.setDestinationCrs(QgsCoordinateReferenceSystem('EPSG:25830'))
        bar = QgsMessageBar(self.window)
        self.iface.mapCanvas = lambda: canvas
        self.iface.messageBar = lambda: bar
        self.plugin._rational_layers._bindings = {}
        self.plugin._bridge._bindings = {}
        return canvas

    def _satellite_boundary(self, name, stamp, *, empty=False):
        from qgis.core import QgsFeature, QgsGeometry
        from caumax_consulta.boundary_layers import OWNER_PROPERTY, UPDATED_PROPERTY
        layer = QgsVectorLayer('Polygon?crs=EPSG:25830', name, 'memory')
        layer.setCustomProperty(OWNER_PROPERTY, name)
        layer.setCustomProperty(UPDATED_PROPERTY, stamp)
        if not empty:
            feature = QgsFeature()
            feature.setGeometry(QgsGeometry.fromWkt(
                'POLYGON((400000 4500000,400200 4500000,400200 4500200,400000 4500200,400000 4500000))'))
            layer.dataProvider().addFeature(feature)
            layer.updateExtents()
        QgsProject.instance().addMapLayer(layer)
        return layer

    def test_satellite_uses_existing_outline_and_keeps_current_session_on_reopen(self):
        self._satellite_canvas()
        p = self.plugin
        with patch('caumax_consulta.satellite_boundary.BasinTask') as task:
            first = self._satellite_boundary('Divisoria 500x500 m', 10)
            self._satellite_boundary('Divisoria vacía', 30, empty=True)
            p.satellite_action.trigger()
            d = p._satellite
            self.assertEqual(d.boundary.currentData(), first.id())
            d.buffer.setValue(0.6)
            self._satellite_boundary('Divisoria 5x5 m', 20)
            d.showMinimized()
            with patch.object(d, 'refresh_boundaries', wraps=d.refresh_boundaries) as refresh:
                p.satellite_action.trigger()
                refresh.assert_not_called()
            self.assertIs(p._satellite, d)
            self.assertFalse(d.isMinimized())
            self.assertEqual(d.boundary.currentData(), first.id())
            self.assertEqual(d._area.buffer_m, 600)
            self.assertIsNone(p._satellite_boundary)
            task.assert_not_called()

    def test_satellite_explicit_pick_restores_map_tool_on_escape_or_click(self):
        from qgis.core import QgsPointXY
        from qgis.gui import QgsMapToolPan
        from caumax_consulta.satellite_boundary import SatelliteBoundary, Outlet
        canvas = self._satellite_canvas()
        bar = self.iface.messageBar()
        original = QgsMapToolPan(canvas)
        canvas.setMapTool(original)
        p = self.plugin
        with patch.object(SatelliteBoundary, '_calculate') as calculate:
            p.satellite_action.trigger()
            dialog = p._satellite
            self.assertIs(canvas.mapTool(), original)
            dialog.pick_boundary.click()
            self.assertTrue(dialog.isMinimized())
            self.assertIsNot(canvas.mapTool(), original)
            self.assertIsNotNone(bar.currentItem())
            QTest.keyClick(canvas, Qt.Key_Escape)
            self.assertFalse(dialog.isMinimized())
            self.assertIs(canvas.mapTool(), original)
            self.assertIsNone(bar.currentItem())
            calculate.assert_not_called()
            dialog.pick_boundary.click()
            canvas.mapTool().canvasClicked.emit(QgsPointXY(400010., 4500003.), Qt.LeftButton)
            calculate.assert_called_once_with(Outlet(400010., 4500003., canvas.mapSettings().destinationCrs()))
            self.assertFalse(dialog.isMinimized())
            self.assertIs(canvas.mapTool(), original)
            self.assertIsNone(bar.currentItem())

    def test_satellite_does_not_start_a_calculation_from_ic52_manual_or_snczi(self):
        from qgis.core import QgsPointXY
        from caumax_consulta.satellite_boundary import SatelliteBoundary
        crs = self._satellite_canvas().mapSettings().destinationCrs()
        p = self.plugin
        dialog = QDialog(self.window)
        dialog.setAttribute(Qt.WA_DontShowOnScreen)
        dialog.show()
        binding = SimpleNamespace(dialog=dialog, manual_mode=None)
        with patch.object(SatelliteBoundary, '_calculate') as calculate:
            p._rational_layers._bindings[id(dialog)] = binding
            p._rational_layers._context.return_value = SimpleNamespace(x=400012., y=4500005., crs=crs)
            p.satellite_action.trigger()
            self.assertTrue(p._satellite.isVisible())
            p._satellite.close()
            binding.manual_mode = SimpleNamespace(active=True, panel=SimpleNamespace(
                point=QgsPointXY(400011., 4500004.), crs=crs))
            p.satellite_action.trigger()
            self.assertTrue(p._satellite.isVisible())
            p._satellite.close()
            p._rational_layers._bindings.clear()
            p._bridge._bindings[id(dialog)] = SimpleNamespace(
                dialog=dialog, query=SimpleNamespace(x=400013., y=4500006., crs=crs))
            p.satellite_action.trigger()
            self.assertTrue(p._satellite.isVisible())
            self.assertIsNone(p._satellite_boundary)
            calculate.assert_not_called()

    def test_satellite_uses_original_500m_pair_once_and_ignores_late_completion(self):
        from qgis.core import QgsPointXY
        from caumax_consulta.satellite_area import boundaries
        from caumax_consulta import satellite_boundary as launcher
        canvas = self._satellite_canvas()
        p = self.plugin
        tasks = []
        manager = SimpleNamespace(addTask=lambda task: tasks.append(task) or len(tasks))
        native_layers = SimpleNamespace()
        with patch('caumax_consulta.project_calculation_settings._native', return_value=native_layers), \
                patch.object(launcher, '_effective_raster_paths', return_value=('mdt.tif', 'dir.tif')) as paths, \
                patch('caumax_consulta.resolution_controller._dem_point', return_value=(400010., 4500003.)), \
                patch.object(QgsApplication, 'taskManager', return_value=manager):
            p.satellite_action.trigger()
            p._satellite.pick_boundary.click()
            canvas.mapTool().canvasClicked.emit(QgsPointXY(400010., 4500003.), Qt.LeftButton)
            p.satellite_action.trigger()
            self.assertEqual(len(tasks), 1)
            task = tasks[0]
            paths.assert_called_once_with(native_layers, 400010., 4500003., canvas.mapSettings().destinationCrs())
            self.assertEqual(task.paths, ('dir.tif', 'mdt.tif'))
            self.assertTrue(p._satellite.isVisible())
            p._satellite.close()
            self.assertTrue(task.isCanceled())
            task.finished(True)
            self.assertFalse(boundaries(QgsProject.instance()))
            self.assertIsNone(p._satellite)

            p.satellite_action.trigger()
            dialog = p._satellite
            dialog.pick_boundary.click()
            canvas.mapTool().canvasClicked.emit(QgsPointXY(400010., 4500003.), Qt.LeftButton)
            pending = tasks[-1]
            with patch.object(native.QFileDialog, 'getOpenFileName', return_value=('otro.hidrosat', '')):
                dialog.open_satellite.click()
            self.assertTrue(pending.isCanceled())
            pending.finished(True)
            self.assertEqual(dialog._task.mode, 'archive_open')
            self.assertFalse(boundaries(QgsProject.instance()))

    def test_satellite_manual_pick_replaces_the_selected_outline_even_if_another_exists(self):
        from qgis.core import QgsPointXY
        from caumax_consulta import satellite_boundary as launcher
        canvas = self._satellite_canvas()
        first = self._satellite_boundary('Divisoria anterior', 10)
        self.plugin.satellite_action.trigger()
        dialog = self.plugin._satellite
        self.assertEqual(dialog.boundary.currentData(), first.id())
        with patch('caumax_consulta.project_calculation_settings._native', return_value=object()), \
                patch.object(launcher, '_effective_raster_paths', return_value=('mdt.tif', 'dir.tif')), \
                patch('caumax_consulta.resolution_controller._dem_point', return_value=(400010., 4500003.)), \
                patch.object(QgsApplication, 'taskManager') as manager:
            dialog.pick_boundary.click()
            canvas.mapTool().canvasClicked.emit(QgsPointXY(400010., 4500003.), Qt.LeftButton)
            task = manager.return_value.addTask.call_args.args[0]
            task.result = SimpleNamespace(cell_width=500., cell_height=500.)
            selected = self._satellite_boundary('Nueva divisoria', 20)
            with patch.object(launcher, '_geometry'), patch.object(launcher, 'BoundaryLayers') as layers:
                layers.return_value.update.return_value = {'original': selected}
                task.finished(True)
        self.assertIs(self.plugin._satellite, dialog)
        self.assertEqual(dialog.boundary.currentData(), selected.id())

    def test_satellite_open_file_and_close_cancel_a_pending_pick(self):
        from qgis.gui import QgsMapToolPan
        canvas = self._satellite_canvas()
        pan = QgsMapToolPan(canvas)
        canvas.setMapTool(pan)
        self.plugin.satellite_action.trigger()
        dialog = self.plugin._satellite
        dialog.pick_boundary.click()
        with patch.object(native.QFileDialog, 'getOpenFileName', return_value=('', '')):
            self.plugin.open_satellite_action.trigger()
        self.assertIs(canvas.mapTool(), pan)
        self.assertIsNone(self.iface.messageBar().currentItem())
        dialog.pick_boundary.click()
        dialog.close()
        self.assertIs(canvas.mapTool(), pan)
        self.assertIsNone(self.plugin._satellite)

    def test_soil_menus_open_official_pages_and_load_selected_geotiffs(self):
        plugin = self.plugin
        actions = [call.args[1] for call in self.iface.addPluginToMenu.call_args_list]
        index = actions.index(plugin.reference_action)
        self.assertEqual(actions[index + 1:index + 3],
                         [plugin.lucas_texture_action, plugin.hysogs_original_action])
        for action, url, method, downloaded in (
                (plugin.lucas_texture_action, maps.LUCAS_TEXTURE_URL,
                 'add_lucas_texture', 'textura-lucas.tif'),
                (plugin.hysogs_original_action, maps.HYSOGS_ORIGINAL_URL,
                 'add_hysogs_original', 'HYSOGs250m.tif')):
            with self.subTest(action=action.text()):
                self.assertNotIn(action, plugin._toolbar.actions())

                def select(dialog):
                    buttons = dialog.findChild(QDialogButtonBox).buttons()
                    next(button for button in buttons if button.text() == 'Descarga oficial').click()
                    self.assertEqual(open_url.call_args.args[0].toString(), url)
                    next(button for button in buttons if button.text() == 'Seleccionar GeoTIFF…').click()
                    return dialog.result()

                with patch.object(native.QDialog, 'exec_', new=select), \
                        patch.object(native.QDesktopServices, 'openUrl') as open_url, \
                        patch.object(native.QFileDialog, 'getOpenFileName', return_value=(downloaded, '')), \
                        patch.object(plugin._map_services, method) as load:
                    action.trigger()
                load.assert_called_once_with(downloaded)

    def test_startup_prepares_the_folder_without_recovering_old_results(self):
        self.storage_mocks['prepare_export_directory'].assert_called_once()
        self.storage_mocks['restore_exports'].assert_not_called()
        self.plugin.unload()
        self.plugin.initGui()
        self.assertEqual(self.storage_mocks['prepare_export_directory'].call_count, 2)
        self.storage_mocks['restore_exports'].assert_not_called()

    def test_delete_button_delegates_to_shared_layer_cleanup(self):
        p = self.plugin
        with patch.object(native, 'confirm_cleanup',
                          return_value='Se han retirado 7 capas de QGIS. '
                                       'Los archivos generados se conservan.') as cleanup:
            QTest.mouseClick(p._toolbar.widgetForAction(p.clear_layers_action), Qt.LeftButton)
        cleanup.assert_called_once_with(self.window, iface=self.iface, delete_group_files=True,
                                        before_clear=unittest.mock.ANY, toolbar_plugin=p)
        self.assertTrue(callable(cleanup.call_args.kwargs['before_clear']))
        self.assertIn('7 capas de QGIS', self.messages.pushMessage.call_args.args[1])
        self.assertEqual(self.messages.pushMessage.call_args.kwargs['duration'], 10)
        self.assertTrue(p.clear_layers_action.isEnabled())

    def test_cancel_toolbar_cleanup_keeps_live_tools(self):
        p = self.plugin
        with patch.object(native, 'confirm_cleanup', return_value=None), \
                patch.object(p, '_release_clark') as release, \
                patch.object(p, '_cancel_satellite_boundary') as cancel:
            p.clear_layers_action.trigger()
        release.assert_not_called()
        cancel.assert_not_called()
        self.assertTrue(p.clear_layers_action.isEnabled())

    def test_open_project_cleans_once_before_chooser_even_on_cancel(self):
        plugin = self.plugin
        project = QgsProject.instance()
        owned = QgsVectorLayer('Point?crs=EPSG:25830', 'Resultado previo', 'memory')
        owned.setCustomProperty('HidroCAUMAX/hydrology_clipped', 'po')
        owned_id = owned.id()
        other = QgsVectorLayer('Point?crs=EPSG:25830', 'Capa del usuario', 'memory')
        project.addMapLayers([owned, other])
        events = []

        def choose(_parent, examples):
            self.assertEqual(tuple(example.key for example in examples), ('basturs', 'berrocal', 'villalobon'))
            events.append(('selector', project.mapLayer(owned_id), project.mapLayer(other.id())))
            return None

        real_cleanup = native.confirm_cleanup
        def clean(*args, **kwargs):
            events.append('limpieza')
            return real_cleanup(*args, **kwargs)

        with TemporaryDirectory() as folder, \
                patch('caumax_consulta.storage_layout.results_root', return_value=Path(folder)), \
                patch('caumax_consulta.consultation_paths.consultation_directory'), \
                patch('caumax_consulta.consultation_paths.application_directory'), \
                patch.object(native, 'confirm_cleanup', side_effect=clean), \
                patch.object(plugin._updates, 'check', side_effect=lambda: events.append('actualizaciones')), \
                patch('caumax_consulta.example_projects.choose_portable_project', side_effect=choose), \
                patch.object(native.QMessageBox, 'critical') as error:
            QTest.mouseClick(plugin._toolbar.widgetForAction(plugin.open_action), Qt.LeftButton)
            error.assert_not_called()
        self.assertEqual(events, ['limpieza', 'actualizaciones', ('selector', None, other)])
        self.assertIsNone(project.mapLayer(owned_id))
        self.assertIs(project.mapLayer(other.id()), other)
        self.assertTrue(plugin.clear_layers_action.isEnabled())

    def test_open_action_stops_if_cleanup_fails_or_is_unavailable(self):
        plugin = self.plugin
        with patch.object(native, 'confirm_cleanup', side_effect=RuntimeError('prueba')) as clean, \
                patch.object(native.QFileDialog, 'getOpenFileName') as choose, \
                patch.object(native.QMessageBox, 'critical') as error, \
                patch.object(native.QMessageBox, 'information') as busy:
            plugin.open_action.trigger()
            error.assert_called_once()
            self.assertTrue(plugin.clear_layers_action.isEnabled())
            plugin.clear_layers_action.setEnabled(False)
            plugin.open_action.trigger()
            busy.assert_called_once()
            self.assertFalse(plugin.clear_layers_action.isEnabled())
            clean.assert_called_once_with(self.window, iface=self.iface, delete_group_files=False,
                                          before_clear=unittest.mock.ANY, toolbar_plugin=None)
            choose.assert_not_called()

    def test_delete_action_removes_all_extra_tree_layers(self):
        from caumax_consulta.delineation_cleanup import OWNER_PROPERTIES
        project = QgsProject.instance()
        before = set(project.mapLayers())
        self.addCleanup(lambda: project.removeMapLayers(list(set(project.mapLayers()) - before)))
        owned = []
        for index, key in enumerate(OWNER_PROPERTIES):
            layer = QgsVectorLayer('Point?crs=EPSG:25830', f'Resultado antiguo {index}', 'memory')
            layer.setCustomProperty(key, f'cuenca-{index}')
            project.addMapLayer(layer)
            owned.append(layer.id())
        foreign = QgsVectorLayer('Point?crs=EPSG:25830', 'HidroCAUMAX · MDT 5 m', 'memory')
        reference = QgsVectorLayer('Point?crs=EPSG:25830', 'Red estaciones AEMET', 'memory')
        reference.setCustomProperty('HidroCAUMAX/service_id', 'aemet')
        for layer in (foreign, reference):
            project.addMapLayer(layer)
        from caumax_consulta.layer_order import add_result_layer
        from caumax_consulta.delineation_cleanup import clear_delineations
        exported = QgsVectorLayer('Point?crs=EPSG:25830', 'Cuenca exportada', 'memory')
        add_result_layer(exported, project)
        exported_id = exported.id()
        clear_delineations()
        self.assertIs(project.mapLayer(exported_id), exported)
        # Restore every owned kind to exercise the full toolbar sweep.
        for index, key in enumerate(OWNER_PROPERTIES):
            layer = QgsVectorLayer('Point?crs=EPSG:25830', f'Resultado {index}', 'memory')
            layer.setCustomProperty(key, f'cuenca-{index}')
            project.addMapLayer(layer)
            owned.append(layer.id())
        owned.extend([foreign.id(), reference.id()])
        self.plugin.clear_layers_action.trigger()
        self.assertTrue(all(project.mapLayer(key) is None for key in owned))
        self.assertIsNone(project.mapLayer(exported_id))
        self.assertIn(f'Capas retiradas de QGIS: {len(OWNER_PROPERTIES) + 3}.', self.messages.pushMessage.call_args.args[1])
        self.plugin.clear_layers_action.trigger()
        self.assertIn('No hay capas', self.messages.pushMessage.call_args.args[1])

    def test_hidrocaumax_logo_changes_with_tool_state_without_disabling_restore(self):
        from qgis.PyQt.QtGui import QIcon
        p = self.plugin
        button = p._toolbar.widgetForAction(p.action)
        active = p.action.icon().pixmap(32, 32, QIcon.Normal).toImage()
        self.assertTrue(p.action.isEnabled())
        p.set_enabled(False)
        muted = p.action.icon().pixmap(32, 32, QIcon.Normal).toImage()
        self.assertTrue(p.action.isEnabled())
        self.assertFalse(active.isNull())
        self.assertFalse(muted.isNull())
        self.assertFalse(any(
            active.pixelColor(x, y).rgba() != muted.pixelColor(x, y).rgba()
            for y in range(min(active.height(), muted.height()))
            for x in range(min(active.width(), muted.width()))))
        with patch.object(p._map_services, 'load') as load:
            QTest.mouseClick(button, Qt.LeftButton)
        load.assert_called_once()
        self.load_native_layers.assert_called_once()
        self.assertFalse(p._enabled)
        self.assertEqual(p.action.icon().pixmap(32, 32, QIcon.Normal).toImage(), muted)
        p.restore_action.trigger()
        self.assertTrue(p._enabled)
        restored = p.action.icon().pixmap(32, 32, QIcon.Normal).toImage()
        self.assertEqual(active, restored)

    def test_logo_triggers_update_before_the_original_caumax_loader(self):
        plugin = self.plugin
        order = []
        plugin._updates.check.side_effect = lambda manual=False: order.append(('actualizar', manual))
        self.load_native_layers.side_effect = lambda *args: order.append('capas')
        button = plugin._toolbar.widgetForAction(plugin.action)
        with patch.object(plugin._map_services, 'load', side_effect=lambda: order.append('referencias')):
            QTest.mouseClick(button, Qt.LeftButton)
            self.assertEqual(order, [('actualizar', True), 'capas', 'referencias'])
            # During results migration the update action is intentionally disabled.
            plugin.update_action.setEnabled(False)
            QTest.mouseClick(button, Qt.LeftButton)
        self.assertEqual(order, [('actualizar', True), 'capas', 'referencias', 'capas', 'referencias'])

    def test_capas_button_completes_both_catalogues_without_starting_an_update(self):
        plugin = self.plugin
        plugin._updates.check.reset_mock()
        project = QgsProject.instance()
        group = project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        self.addCleanup(project.layerTreeRoot().removeChildNode, group)
        reference = QgsVectorLayer('Point?crs=EPSG:25830', 'Referencia existente', 'memory')
        project.addMapLayer(reference, False)
        group.addLayer(reference)
        with patch.object(plugin._map_services, 'load') as load:
            QTest.mouseClick(plugin._toolbar.widgetForAction(plugin.layers_action), Qt.LeftButton)
        self.load_native_layers.assert_called_once()
        load.assert_called_once()
        plugin._updates.check.assert_not_called()
        self.assertIs(project.mapLayer(reference.id()), reference)

    def test_logo_restores_tools_and_repeated_clicks_never_disable_them(self):
        p = self.plugin
        button = p._toolbar.widgetForAction(p.action)
        self.assertFalse(p.action.isCheckable())
        self.assertTrue(p._enabled)
        p.set_enabled(False)
        self.assertFalse(p._enabled)
        p.restore_action.trigger()
        self.assertTrue(p._enabled)
        for _ in range(3):
            p.restore_action.trigger()
            self.assertTrue(p._enabled)
        for service in (p._bridge, p._rational, p._rational_inputs,
                        p._rational_layers, p._visible_dem):
            self.assertTrue(service.start.called)
        p._updates.check.reset_mock()
        QTest.mouseClick(p._toolbar.widgetForAction(p.update_action), Qt.LeftButton)
        p._updates.check.assert_called_once_with(manual=True)

    def test_clean_button_retains_references_and_capas_action(self):
        project = QgsProject.instance()
        group = project.layerTreeRoot().addGroup(maps.ROOT_TITLE)
        group.setCustomProperty(maps.ROOT_PROPERTY, 'v1')
        reference = QgsVectorLayer('Point?crs=EPSG:25830', 'Referencia', 'memory')
        reference.setCustomProperty(maps.SERVICE_PROPERTY, 'aemet')
        reference.setCustomProperty(maps.LAYER_PROPERTY, 'stations')
        project.addMapLayer(reference, False); group.addLayer(reference)
        self.assertTrue(self.plugin.reference_action.isChecked())
        self.plugin.clear_layers_action.trigger()
        self.addCleanup(project.layerTreeRoot().removeChildNode, group)
        self.assertIs(project.mapLayer(reference.id()), reference)
        self.assertTrue(project.layerTreeRoot().findGroup(maps.ROOT_TITLE))
        self.assertTrue(self.plugin.reference_action.isChecked())
        self.assertIn('No hay capas', self.messages.pushMessage.call_args.args[1])

    def test_clean_button_retires_native_outline_and_keeps_calculated_values(self):
        class RationalMethodDialog(QDialog):
            __module__ = 'caumax.rationalmethoddialog'

        canvas = QgsMapCanvas(self.window)
        dialog = RationalMethodDialog(self.window)
        dialog.basinCalc = sentinel.native_calculation
        dialog.txtArea = QLineEdit('17,25', dialog)
        dialog.txtResultFlow = QLineEdit('8,51', dialog)
        dialog.btnCalculate = QPushButton('Calcular', dialog)
        dialog.rubberBand = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)

        self.plugin.clear_layers_action.trigger()

        self.assertIsNone(dialog.rubberBand)
        self.assertIs(dialog.basinCalc, sentinel.native_calculation)
        self.assertEqual(dialog.txtArea.text(), '17,25')
        self.assertEqual(dialog.txtResultFlow.text(), '8,51')
        self.assertTrue(dialog.btnCalculate.isEnabled())

    def test_toolbar_visible_on_load_and_after_qgis_restores_hidden_state(self):
        toolbar = self.plugin._toolbar
        self.assertTrue(toolbar.isVisible())
        toolbar.hide()
        hidden_state = self.window.saveState()
        toolbar.show()
        self.assertTrue(self.window.restoreState(hidden_state))
        self.assertFalse(toolbar.isVisible())
        self.plugin.set_enabled(False)
        self.startup.initializationCompleted.emit()
        self.assertTrue(toolbar.isVisible())
        self.assertTrue(self.plugin._enabled)

    def test_reference_action_tracks_real_project_state_and_external_removals(self):
        p = self.plugin
        button = p.reference_action
        project = QgsProject.instance()
        self.assertTrue(p.reference_action.isCheckable())
        self.assertFalse(p.reference_action.isChecked())
        foreign = QgsVectorLayer('Point?crs=EPSG:25830', 'Google Satellite', 'memory')
        project.addMapLayer(foreign)
        self.assertFalse(p.reference_action.isChecked())
        owned = QgsVectorLayer('Point?crs=EPSG:25830', 'Referencia renombrada', 'memory')
        owned.setCustomProperty(maps.SERVICE_PROPERTY, 'aemet')
        owned.setCustomProperty(maps.LAYER_PROPERTY, 'stations')
        project.addMapLayer(owned)
        self.assertTrue(p.reference_action.isChecked())
        self.assertTrue(button.isChecked())
        self.assertIn('Retirar', button.toolTip())
        project.removeMapLayer(owned.id())
        self.assertFalse(p.reference_action.isChecked())
        self.assertIn('Cargar', button.toolTip())
        # An emitted bool alone must never fabricate a busy or present state.
        p._map_services.busy_changed.emit(True)
        self.assertTrue(button.isEnabled())
        self.assertFalse(button.isChecked())

    def test_reference_menu_can_cancel_then_reload_and_remove(self):
        p = self.plugin
        loader = p._map_services
        button = p.reference_action
        project = QgsProject.instance()
        loader.services = (next(s for s in maps.WMS_SERVICES if s.service_id == 'corine'),)
        loader.layer_factory = Mock(side_effect=lambda uri, title, provider:
            QgsVectorLayer('Point?crs=EPSG:25830', title, 'memory'))
        manager = SimpleNamespace(addTask=Mock())
        with patch.object(maps.QgsApplication, 'taskManager', return_value=manager), patch.object(loader, '_bar', return_value=None):
            button.trigger()
            self.assertTrue(loader.busy)
            self.assertTrue(button.isEnabled())
            self.assertTrue(button.isChecked())
            self.assertIn('Cancelar', button.toolTip())
            canceled = next(iter(loader._tasks))
            button.trigger()
            self.assertTrue(canceled.isCanceled())
            self.assertFalse(loader.busy)
            self.assertFalse(button.isChecked())
            # A retry while the provider is retiring resets the optimistic QAction check.
            button.trigger()
            self.assertEqual(manager.addTask.call_count, 1)
            self.assertFalse(button.isChecked())
            self.assertFalse(canceled.run())
            canceled.finished(False)
            for _ in range(2):
                button.trigger()
                task = next(iter(loader._tasks))
                self.assertTrue(task.run())
                task.finished(True)
                self.assertTrue(button.isChecked())
                self.assertIn('Retirar', button.toolTip())
                self.assertTrue(loader.has_references)
                group = project.layerTreeRoot().findGroup(maps.ROOT_TITLE)
                self.assertIsNotNone(group)
                self.assertFalse(group.isExpanded())
                self.assertTrue(group.itemVisibilityChecked())
                button.trigger()
                self.assertFalse(loader.has_references)
                self.assertFalse(button.isChecked())
                self.assertFalse(project.mapLayers())
        self.assertEqual(loader.layer_factory.call_count, 4)

    def test_unload_removes_toolbar_and_reload_does_not_duplicate_it(self):
        p = self.plugin
        toolbar = p._toolbar
        p.unload()
        self.iface.removePluginMenu.assert_any_call('HidroCAUMAX', p.lucas_texture_action)
        self.iface.removePluginMenu.assert_any_call('HidroCAUMAX', p.hysogs_original_action)
        self.assertIsNone(p._toolbar)
        self.assertFalse(toolbar.isVisible())
        self.assertFalse(toolbar.actions())
        self.assertEqual(self.startup.receivers(self.startup.initializationCompleted), 0)
        self.startup.initializationCompleted.emit()
        self.app.sendPostedEvents(None, QEvent.DeferredDelete)
        self.assertFalse(self.window.findChildren(QToolBar, 'HidroCAUMAXToolbar'))
        self.plugin = native.NativeCaumaxPlugin(self.iface)
        self.plugin.initGui()
        self.assertEqual(len(self.window.findChildren(QToolBar, 'HidroCAUMAXToolbar')), 1)
        self.assertTrue(self.plugin._toolbar.isVisible())
        self.assertTrue(self.plugin._enabled)
        self.assertEqual(self.startup.receivers(self.startup.initializationCompleted), 1)
