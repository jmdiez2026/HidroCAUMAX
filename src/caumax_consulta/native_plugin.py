"""Plugin entry point: extend CAUMAX's own dialog, not QGIS identify."""
from qgis.PyQt.QtCore import QObject, Qt, QStandardPaths, QUrl, QTimer
from qgis.PyQt.QtGui import QDesktopServices, QIcon, QImage, QPixmap
from qgis.PyQt.QtWidgets import (QAction, QDialog, QDialogButtonBox, QFileDialog, QLabel,
                                 QMenu, QMessageBox, QToolButton, QVBoxLayout)
from qgis.core import Qgis, QgsApplication, QgsTask
from pathlib import Path
from .storage_layout import is_soils_preview_profile, results_directory

from .caumax_bridge import CaumaxBridge
from .basin_dialog import BasinDialog
from .native_map_bindings import NativeMapBindings
from .rational_export import RationalExportBridge
from .rational_inputs import RationalInputsBridge
from .rational_layers_bridge import RationalLayersBridge
from .visible_dem import VisibleDemController
from .update_ui import UpdateNotifier
from .delineation_cleanup import clear_delineations
from .clean_layers_ui import CLEAR_TOOLBAR_TOOLTIP, confirm_cleanup
from .map_services import HYSOGS_ORIGINAL_URL, LUCAS_TEXTURE_URL, ReferenceLayerLoader
from .native_application_icon import NativeApplicationIcon
from .native_layers_view import NativeLayersView
from .native_dialog_resize import NativeDialogResize
from .plugin_manager_card import PluginManagerCard
from .locality_search import LocalitySearch
from .caumax_menu_shortcuts import CaumaxMenuShortcut, install_toolbar_shortcut


def _hidrocaumax_icons(path):
    """Retain the original logo and provide a deliberately subdued variant."""
    logo = QPixmap(str(path))
    if logo.isNull():
        return QIcon(str(path)), QIcon(str(path))
    image = logo.toImage().convertToFormat(QImage.Format_ARGB32)
    for y in range(image.height()):
        for x in range(image.width()):
            color = image.pixelColor(x, y)
            if color.alpha() == 0:
                continue
            luminance = round(0.2126 * color.red() + 0.7152 * color.green()
                              + 0.0722 * color.blue())
            grey = round(0.42 * luminance + 0.58 * 180)
            color.setRed(max(0, grey - 8))
            color.setGreen(grey)
            color.setBlue(min(255, grey + 12))
            color.setAlpha(round(color.alpha() * 0.60))
            image.setPixelColor(x, y, color)
    normal, muted = QIcon(logo), QIcon(QPixmap.fromImage(image))
    # QAction remains clickable for 'Restore tools' even when the plugin's
    # tools are stopped. Use an explicit muted icon in that state, and also
    # honor genuine QWidget disabled rendering when Qt requests it.
    normal.addPixmap(QPixmap.fromImage(image), QIcon.Disabled)
    return normal, muted


class NativeCaumaxPlugin(QObject):
    MENU = 'HidroCAUMAX'

    def __init__(self, iface):
        super().__init__(iface.mainWindow())
        self.iface = iface
        self._dialogs = {}
        self._satellite = None
        self._clark_dialog = None
        self._reach_dialog = None
        self._post_update_timer = QTimer(self)
        self._post_update_timer.setSingleShot(True)
        self._free_basin_picker = None
        self._satellite_boundary = None
        self._saved_dialogs = []
        self._query_history = []  # Preserve earlier maximum-flow and rational closure points.
        self._manual = None
        self._about = None
        self._enabled = False
        self._migration_task = None
        self._map_bindings = NativeMapBindings(iface)
        self._bridge = CaumaxBridge(iface, self._open_basin, self._new_query_started)
        self._rational = RationalExportBridge(iface)
        self._rational_inputs = RationalInputsBridge(iface)
        self._rational_layers = RationalLayersBridge(iface, self._open_basin,
            self._new_query_started, self._rational_basin_refined,
            on_open_project=self._open_from_rational)
        self._rational_inputs.calculation_started.connect(self._rational_layers.calculation_started)
        self._rational_inputs.calculation_finished.connect(self._rational_layers.calculation_finished)
        self._visible_dem = VisibleDemController(iface, self)
        self._updates = UpdateNotifier(iface, self)
        self._map_services = ReferenceLayerLoader(iface, self)
        self._native_layers_view = NativeLayersView(iface, self)
        from .layer_hover import LayerHover
        self._layer_hover = LayerHover(iface, self._dialogs.values, self, free_basin=self._active_free_basin)
        self._native_dialog_resize = NativeDialogResize(self, iface=iface)
        self._application_icon = NativeApplicationIcon(iface.mainWindow(), self)
        self._plugin_manager_card = PluginManagerCard(self)

    @staticmethod
    def _tidy_legacy_layers():
        from .improved_layers import remove_improved_folder_group
        from .boundary_layers import deduplicate_boundaries
        from .course_layers import deduplicate_course_groups
        from .drainage_layers import (migrate_drainage_display_names,
                                      adopt_legacy_published_drainage)
        from .terrain_layers import remove_native_terrain
        remove_improved_folder_group()
        deduplicate_boundaries()
        deduplicate_course_groups()
        migrate_drainage_display_names()
        adopt_legacy_published_drainage()
        remove_native_terrain()

    def _prepare_project_layers(self):
        from qgis.core import QgsProject
        from .free_basin_cleanup import remove_legacy_outlet_references, remove_legacy_views

        project = QgsProject.instance()
        remove_legacy_outlet_references(project)
        remove_legacy_views(project, getattr(self.iface, 'mapCanvas', lambda: None)())
        self._tidy_legacy_layers()
        self._map_services.add_bundled_po500_to_existing_group()
        self._map_services.upgrade_reference_catalogue()

    def initGui(self):
        self._application_icon.start()
        self._plugin_manager_card.start()
        from .improved_storage import prepare_export_directory
        try:
            prepare_export_directory(legacy_alias=Path(__file__).resolve().parent.parent.name == 'plugins')
        except OSError as error:
            self.iface.messageBar().pushMessage('HidroCAUMAX',
                'No se ha podido preparar la carpeta de exportación: ' + str(error), level=Qgis.Warning, duration=10)
        try:
            results_directory('VISTA3D', create=True)
        except (OSError, ValueError) as error:
            self.iface.messageBar().pushMessage('HidroCAUMAX',
                'No se pudo preparar VISTA3D. ' + str(error), level=Qgis.Warning, duration=10)
        # Create/merge the renamed application directory at startup as well
        # as when the save/open dialogs are used. Existing JSON files remain
        # protected on conflicts, and all other QGIS profiles are untouched.
        try:
            from .consultation_paths import application_directory
            application_directory()
        except (OSError, ValueError) as error:
            self.iface.messageBar().pushMessage('HidroCAUMAX',
                'No se ha podido migrar Proyectos a IC-5.2 Aplicaciones: ' + str(error),
                level=Qgis.Warning, duration=12)
        # The logo checks for updates and loads both catalogues.
        self.action = QAction('Cargar capas CAUMAX e HidroCAUMAX', self.iface.mainWindow())
        self._map_bindings.bind(self.action.triggered, self._load_native_caumax_layers)
        self.iface.addPluginToMenu(self.MENU, self.action)
        self.restore_action = QAction('Restaurar herramientas HidroCAUMAX',
                                      self.iface.mainWindow())
        self._map_bindings.bind(self.restore_action.triggered, self._activate_tools)
        self.iface.addPluginToMenu(self.MENU, self.restore_action)
        self.open_action = QAction('Abrir proyecto…', self.iface.mainWindow())
        self._map_bindings.bind(self.open_action.triggered, self._open_saved_project)
        self.iface.addPluginToMenu(self.MENU, self.open_action)
        self.layers_action = QAction('Capas', self.iface.mainWindow())
        self._map_bindings.bind(self.layers_action.triggered, self._load_base_layers)
        self.iface.addPluginToMenu(self.MENU, self.layers_action)
        self.migrate_action = QAction('Migrar resultados antiguos a C:\\HidroCAUMAX…',
                                     self.iface.mainWindow())
        self._map_bindings.bind(self.migrate_action.triggered, self._start_results_migration)
        self.iface.addPluginToMenu(self.MENU, self.migrate_action)
        if is_soils_preview_profile():
            self.migrate_action.setEnabled(False)
        self.reference_action = QAction('Cargar o retirar capas HidroCAUMAX', self.iface.mainWindow())
        self.reference_action.setCheckable(True)
        self._map_bindings.bind(self.reference_action.triggered, self._map_services.toggle)
        self._map_services.state_changed.connect(self._sync_reference_action)
        self.iface.addPluginToMenu(self.MENU, self.reference_action)
        self.lucas_texture_action = QAction('Cargar textura LUCAS…', self.iface.mainWindow())
        self._map_bindings.bind(self.lucas_texture_action.triggered, self._load_lucas_texture)
        self.iface.addPluginToMenu(self.MENU, self.lucas_texture_action)
        self.hysogs_original_action = QAction('Cargar HYSOGs250m original…', self.iface.mainWindow())
        self._map_bindings.bind(self.hysogs_original_action.triggered, self._load_hysogs_original)
        self.iface.addPluginToMenu(self.MENU, self.hysogs_original_action)
        self.weather_refresh_action = QAction('Actualizar Meteorología', self.iface.mainWindow())
        self._map_bindings.bind(self.weather_refresh_action.triggered, self._map_services.refresh_weather)
        self.iface.addPluginToMenu(self.MENU, self.weather_refresh_action)
        self.free_basin_action = QAction(QIcon(str(Path(__file__).parent / 'assets' / 'free_basin_1.svg')),
                                         'Cuenca delineado', self.iface.mainWindow())
        self.free_basin_action.setObjectName('HidroCAUMAXFreeBasin')
        self.free_basin_action.setToolTip(
            'Elegir el cierre en el mapa, por coordenadas o desde una capa de puntos. '
            'Calcular la divisoria y la red D8 con el MDT25.')
        self.free_basin_action.setStatusTip(self.free_basin_action.toolTip())
        self._map_bindings.bind(self.free_basin_action.triggered, self._open_free_basin)
        self.iface.addPluginToMenu(self.MENU, self.free_basin_action)
        self.clark_action = QAction('Hidrograma ModClark…', self.iface.mainWindow())
        self._map_bindings.bind(self.clark_action.triggered, lambda: self._toolbar_tool('clark'))
        self.iface.addPluginToMenu(self.MENU, self.clark_action)
        self.satellite_action = QAction('Satélite…', self.iface.mainWindow())
        self._map_bindings.bind(self.satellite_action.triggered, lambda: self._toolbar_tool('satellite'))
        self.iface.addPluginToMenu(self.MENU, self.satellite_action)
        self.open_satellite_action = QAction('Abrir satélite…', self.iface.mainWindow())
        self._map_bindings.bind(self.open_satellite_action.triggered, self._open_satellite_file)
        self.iface.addPluginToMenu(self.MENU, self.open_satellite_action)
        self.hydraulics_action = QAction('13. Hidráulica…', self.iface.mainWindow())
        self._map_bindings.bind(self.hydraulics_action.triggered, self._show_hydraulics)
        self.iface.addPluginToMenu(self.MENU, self.hydraulics_action)
        self.clear_layers_action = QAction('Limpiar capas y archivos conservando los tres mapas base', self.iface.mainWindow())
        self._map_bindings.bind(self.clear_layers_action.triggered, lambda: self._clear_generated_layers(interactive=True))
        self.iface.addPluginToMenu(self.MENU, self.clear_layers_action)
        self.update_action = QAction('Buscar actualizaciones…', self.iface.mainWindow())
        self._map_bindings.bind(self.update_action.triggered, self._check_updates)
        self.iface.addPluginToMenu(self.MENU, self.update_action)
        self._help_menu = QMenu('Ayuda', self.iface.mainWindow())
        manual = self._help_menu.addAction('Manual de Usuario')
        about = self._help_menu.addAction('Acerca de HidroCAUMAX')
        self._map_bindings.bind(manual.triggered, self._show_help)
        self._map_bindings.bind(about.triggered, self._show_about)
        self.help_action = self._help_menu.menuAction()
        self.iface.addPluginToMenu(self.MENU, self.help_action)
        self._create_toolbar()
        self._sync_reference_action()
        self._prepare_project_layers()
        self._legacy_project_signal = getattr(self.iface, 'projectRead', None)
        if self._legacy_project_signal is not None:
            self._legacy_project_signal.connect(self._prepare_project_layers)
        self._map_bindings.start()
        self.set_enabled(True)
        self._schedule_post_update_actions()

    def _sync_reference_action(self):
        loading = self._map_services.busy
        present = self._map_services.has_references
        self.reference_action.setChecked(loading or present)
        tip = ('Cancelar la carga y retirar las capas de referencia HidroCAUMAX' if loading else
               'Retirar de QGIS las capas de referencia HidroCAUMAX' if present else
               'Cargar las capas de referencia HidroCAUMAX')
        self.reference_action.setToolTip(tip)
        self.reference_action.setStatusTip(tip)

    def _load_lucas_texture(self):
        self._load_soil_raster(
            'Textura del suelo LUCAS',
            'ESDAC proporciona el GeoTIFF de textura USDA a 500 m mediante una solicitud '
            'individual. Si ya tienes el archivo, selecciónalo para incorporarlo a las capas '
            'de referencia.',
            LUCAS_TEXTURE_URL, self._map_services.add_lucas_texture)

    def _load_hysogs_original(self):
        self._load_soil_raster(
            'HYSOGs250m original',
            'ORNL DAAC proporciona el GeoTIFF original de grupos hidrológicos del suelo a '
            '250 m. Si ya tienes el archivo, selecciónalo para consultar también los grupos duales.',
            HYSOGS_ORIGINAL_URL, self._map_services.add_hysogs_original)

    def _load_soil_raster(self, title, text, source_url, load):
        parent = self.iface.mainWindow()
        dialog = QDialog(parent)
        dialog.setWindowTitle('HidroCAUMAX · ' + title)
        description = QLabel(text, dialog)
        description.setWordWrap(True)
        description.setMinimumWidth(380)
        buttons = QDialogButtonBox(QDialogButtonBox.Cancel, dialog)
        open_source = buttons.addButton('Descarga oficial', QDialogButtonBox.ActionRole)
        open_source.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(source_url)))
        choose = buttons.addButton('Seleccionar GeoTIFF…', QDialogButtonBox.AcceptRole)
        choose.setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(description)
        layout.addWidget(buttons)
        result = dialog.exec_()
        dialog.deleteLater()
        if result == QDialog.Accepted:
            path, _ = QFileDialog.getOpenFileName(
                parent, 'Seleccionar GeoTIFF · ' + title, '',
                'GeoTIFF (*.tif *.tiff)')
            if path:
                load(path)

    def _create_toolbar(self):
        """Share the menu actions so busy and trigger states agree."""
        create = getattr(self.iface, 'addToolBar', None)
        self._toolbar = (create(self.MENU) if callable(create)
                         else self.iface.mainWindow().addToolBar(self.MENU))
        self._toolbar.setObjectName('HidroCAUMAXToolbar')
        self._toolbar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self._active_icon, self._inactive_icon = _hidrocaumax_icons(
            Path(__file__).parent / 'assets' / 'hidrocaumax.png')
        # This logo is an ordinary command button, not an enabled-state
        # indicator: its appearance remains constant if the tools are off.
        self.action.setIcon(self._active_icon)
        self.open_action.setIcon(QgsApplication.getThemeIcon('/mActionFileOpen.svg'))
        self.reference_action.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'load_reference_layers.svg')))
        self.layers_action.setIcon(self.reference_action.icon())
        self.satellite_action.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'satellite.svg')))
        if hasattr(self, 'open_satellite_action'):
            self.open_satellite_action.setIcon(self.open_action.icon())
        self.hydraulics_action.setIcon(QIcon(str(Path(__file__).parent / 'hydraulics' / 'tool_20.svg')))
        from .clark_plot import hydrograph_icon
        self.clark_action.setIcon(hydrograph_icon())
        self.clear_layers_action.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'clear_generated_layers.svg')))
        self.update_action.setIcon(QgsApplication.getThemeIcon('/mActionRefresh.svg'))
        self.help_action.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'help_manual.svg')))
        for action, caption, tip in (
                (self.action, 'HidroCAUMAX v.1.0',
                 'Actualizar y cargar las capas CAUMAX y las referencias HidroCAUMAX'),
                (self.clark_action, 'Hidrograma ModClark', 'Calcular hidrogramas de avenida con P₀, isocronas y pluviograma de la cuenca activa'),
                (self.satellite_action, 'Satélite', 'Abrir Satélite para consultar imágenes o recuperar un archivo guardado'),
                (self.open_action, 'Abrir',
                 'Limpiar las capas de HidroCAUMAX y abrir una cuenca incluida o un archivo propio. '
                 'Si cancelas, el mapa queda limpio y los archivos se conservan.'),
                (self.layers_action, 'Capas', 'Cargar las capas de CAUMAX y las referencias de HidroCAUMAX'),
                (self.clear_layers_action, 'Limpiar', CLEAR_TOOLBAR_TOOLTIP),
                (self.update_action, 'Actualizar', 'Descargar, verificar e instalar una nueva versión de HidroCAUMAX'),
                (self.help_action, 'Ayuda', 'Manual de Usuario y Acerca de HidroCAUMAX')):
            action.setIconText(caption)
            action.setToolTip(tip)
            action.setStatusTip(tip)
            self._toolbar.addAction(action)
        # Reuse the official actions, including their enabled state and slots.
        if hasattr(self, 'free_basin_action'):
            self._toolbar.insertAction(self.clark_action, self.free_basin_action)
        assets = Path(__file__).parent / 'assets'
        self._max_flow_menu = CaumaxMenuShortcut(
            self.iface, 'Cuenca > 50 km²', 'Mapa de caudales máximos',
            QIcon(str(assets / 'max_shortcut.svg')), self._toolbar,
            basin_entry=(lambda: self._free_menu_entry('maximum')) if hasattr(self, 'free_basin_action') else None)
        self._rational_menu = CaumaxMenuShortcut(
            self.iface, 'Qp · Método Racional', 'Método racional',
            QIcon(str(assets / 'rational_shortcut.svg')), self._toolbar,
            basin_entry=(lambda: self._free_menu_entry('rational')) if hasattr(self, 'free_basin_action') else None,
            highlight_basin=True)
        self.max_flow_action = install_toolbar_shortcut(
            self._toolbar, self.clark_action, self._max_flow_menu,
            'HidroCAUMAXMaxFlowMenu',
            'Consultar caudales máximos naturales e interpolar cuantiles con CAUMAX')
        self.rational_menu_action = install_toolbar_shortcut(
            self._toolbar, self.clark_action, self._rational_menu,
            'HidroCAUMAXRationalMenu',
            'Aplicar el Método Racional y configurar sus capas de cálculo en CAUMAX')
        # Global map navigation, independent of both analysis modes.
        self._locality_search = LocalitySearch(self.iface, self._toolbar)
        self._locality_action = self._toolbar.addWidget(self._locality_search)
        self._locality_action.setObjectName('HidroCAUMAXLocalitySearchAction')
        self._locality_action.setText('Buscar localidad…')
        self._toolbar.widgetForAction(self.help_action).setPopupMode(QToolButton.InstantPopup)
        self._show_toolbar()
        # QGIS can restore a previously hidden toolbar after loading plugins.
        self._toolbar_startup_signal = getattr(self.iface, 'initializationCompleted', None)
        if self._toolbar_startup_signal is not None:
            self._toolbar_startup_signal.connect(self._complete_startup)

    def _load_native_caumax_layers(self, *args):
        """Check for updates and complete both layer catalogues on demand."""
        from .base_layers import ensure_base_layers

        if self.update_action.isEnabled():
            self.update_action.trigger()
        ensure_base_layers(self, initialize_view=True, complete_references=True)

    def _load_base_layers(self, *_):
        from .base_layers import ensure_base_layers

        ensure_base_layers(self, initialize_view=True, complete_references=True)

    def _activate_tools(self, *args):
        # Separate "Restaurar herramientas HidroCAUMAX" menu command only.
        # The toolbar logo never invokes this function.
        self.set_enabled(True)

    def _complete_startup(self):
        self._activate_tools()
        self._show_toolbar()

    def _show_toolbar(self):
        toolbar = getattr(self, '_toolbar', None)
        if toolbar is not None:
            toolbar.show()

    def _remove_toolbar(self):
        signal = getattr(self, '_toolbar_startup_signal', None)
        if signal is not None:
            signal.disconnect(self._complete_startup)
            self._toolbar_startup_signal = None
        toolbar = getattr(self, '_toolbar', None)
        if toolbar is not None:
            for name in ('_max_flow_menu', '_rational_menu'):
                menu = getattr(self, name, None)
                if menu is not None:
                    menu.dispose()
                    setattr(self, name, None)
            self.max_flow_action = None
            self.rational_menu_action = None
            search = getattr(self, '_locality_search', None)
            if search is not None:
                search.dispose()
                self._locality_search = None
                self._locality_action = None
            self._toolbar = None
            self.iface.mainWindow().removeToolBar(toolbar)
            toolbar.clear()
            toolbar.hide()
            toolbar.deleteLater()


    def _open_free_basin(self, *_):
        if not self._enabled:
            return False
        if self._free_basin_picker is None:
            from .free_basin_dialog import FreeBasinDialog
            picker = FreeBasinDialog(self.iface, self._free_basin_ready, project_canvas=True,
                                     on_clear=self._erase_free_delineations,
                                     on_analysis=self._reopen_free_analysis)
            picker.setWindowIcon(self.free_basin_action.icon())
            self._free_basin_picker = picker
            picker.finished.connect(lambda *_: self._forget_free_picker(picker))
        self._sync_free_analysis_button()
        self._free_basin_picker.show()
        self._free_basin_picker.raise_()
        self._free_basin_picker.activateWindow()
        return True

    def _erase_free_delineations(self, *, new=False, expected=None):
        from qgis.core import QgsProject
        from .free_basin_cleanup import apply_delineation_removal, pending_work, plan_delineation_removal

        dialog = self._active_free_basin()
        if expected is not None and dialog is not expected:
            return False
        picker = self._free_basin_picker
        project = QgsProject.instance()
        messages = self.iface.messageBar()
        if ((picker is not None and picker.busy) or pending_work(project)
                or (dialog is not None and (dialog._saving_project or dialog._resolution_pending))):
            messages.pushWarning('Borrar delineado', 'Termina o cancela el cálculo o el guardado en curso.')
            return False

        try:
            plan = plan_delineation_removal(project, dialog)
        except ValueError as error:
            messages.pushWarning('Borrar delineado', str(error))
            return False
        if picker is not None and not picker.reset_delineation():
            return False
        if dialog is not None:
            dialog._delineation_cleared = True
            dialog.dispose()
            dialog.close()
            self._forget('free_basin', dialog)
        failed = apply_delineation_removal(project, self.iface.mapCanvas(), plan)
        if failed:
            messages.pushWarning('Borrar delineado',
                f'{len(failed)} archivos siguen en uso o han cambiado. Puedes volver a pulsar el botón de borrado.')
        elif plan.layer_ids or plan.files.paths:
            messages.pushSuccess('HidroCAUMAX', 'Delineado borrado.')
        self._sync_free_analysis_button()
        return self._open_free_basin() if new else True

    def _forget_free_picker(self, picker):
        if self._free_basin_picker is picker:
            self._free_basin_picker = None

    def _sync_free_analysis_button(self):
        if self._free_basin_picker is not None:
            analysis = self._active_free_basin()
            self._free_basin_picker.set_analysis_available(analysis is not None and analysis.analysis is not None)

    def _reopen_free_analysis(self):
        dialog = self._active_free_basin()
        picker = self._free_basin_picker
        if dialog is None or dialog.analysis is None or picker is None:
            self._sync_free_analysis_button()
            return False
        if dialog.isMinimized() or dialog.isMaximized():
            dialog.showNormal()
        dialog.set_delineation_placement(picker)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return True

    def _free_basin_ready(self, result):
        from qgis.PyQt import sip
        from qgis.core import QgsCoordinateReferenceSystem, QgsProject
        from .boundary_layers import boundary_key
        from .caumax_bridge import NativeQuery
        from .free_basin_cleanup import apply_delineation_removal, pending_work, plan_delineation_removal
        a = result.analysis
        if a.touches_boundary:
            raise ValueError('No se puede publicar una divisoria truncada.')
        query = NativeQuery(None, None, a.selected_x, a.selected_y,
            QgsCoordinateReferenceSystem.fromWkt(a.crs_wkt), result.terrain.directions_path,
            result.terrain.dem_path, 'Cuenca hidrográfica · cierre libre', source_kind='free_basin')
        from .supervised_outlet import validate_basin
        validate_basin(a)
        project = QgsProject.instance()
        previous = self._active_free_basin()
        if (pending_work(project)
                or (previous is not None and (previous._saving_project or previous._resolution_pending))):
            raise ValueError('Termina o cancela el cálculo o el guardado en curso antes de sustituir la cuenca.')
        plan = plan_delineation_removal(project, previous,
            retained_sources=(result.path, query.dem_path, query.directions_path),
            retained_boundary=boundary_key(a, query))
        dialog = self._show_free_analysis(query, result=result, picker_background=True)
        # A new delineation at the same outlet and resolution can reuse its outline.
        boundaries = getattr(dialog._boundary_layers, 'layers', {})
        ids = {layer.id() for layer in boundaries.values() if not sip.isdeleted(layer)}
        failed = apply_delineation_removal(project, self.iface.mapCanvas(), plan, retained_ids=ids)
        if failed:
            self.iface.messageBar().pushWarning('Delineado anterior',
                f'{len(failed)} archivos siguen en uso o han cambiado. Se revisarán en el próximo delineado.')
        return dialog

    def _show_free_analysis(self, query, *, result=None, saved=None, project=None,
                            picker_background=False):
        """One live BasinDialog provides the active resolution to both tools."""
        from qgis.core import QgsProject
        from .native_layers_view import terrain_background
        key = 'free_basin'
        previous = self._dialogs.get(key)
        dialog = BasinDialog(query, self.iface, self.iface.mainWindow(), saved_session=saved,
                             initial_analysis=result.analysis if result else None)
        try:
            dialog.setWindowIcon(self.free_basin_action.icon())
            dialog.set_new_selection_handler(lambda: self._erase_free_delineations(new=True, expected=dialog))
            if not picker_background:
                terrain_background(QgsProject.instance())
            if result is not None:
                dialog._resolution_controller.watersheds[dialog._active_resolution_key] = result
                dialog._free_status()
                dialog.basin_hydrology_widget.period_spin.setValue(25)
                dialog.basin_hydrology_widget.set_po_source('miteco500')
            elif project is not None:
                project.restore_view(dialog)
                from .free_basin_cleanup import remove_legacy_outlet_references
                remove_legacy_outlet_references()
            for button, action, tool in ((dialog.satellite_button, self.satellite_action, 'satellite'),
                                         (dialog.hydrograph_button, self.clark_action, 'clark'),
                                         (dialog.hydraulics_button, self.hydraulics_action, 'hydraulics'),
                                         (dialog.free_rational_button, getattr(self, 'rational_menu_action', None), 'rational')):
                if action is not None and not action.icon().isNull():
                    button.setIcon(action.icon())
                if tool in ('satellite', 'clark'):
                    button.setEnabled(True)
                button.clicked.connect(lambda checked=False, name=tool: self._open_free_tool(dialog, name))
            dialog._refresh_caumax_modules()
            picker = self._free_basin_picker
            if result is not None and picker is not None and picker.isVisible() and not picker.isMinimized():
                dialog.set_delineation_placement(picker)
        except Exception:
            dialog.close()
            raise
        if previous is not None:
            previous.dispose()
            previous.close()
        self._dialogs[key] = dialog
        dialog.retain_free_analysis_on_close()
        dialog.finished.connect(lambda *_: self._forget_free_analysis(dialog))
        dialog.destroyed.connect(lambda *_: self._forget_free_analysis(dialog))
        self._sync_free_analysis_button()
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _forget_free_analysis(self, dialog):
        if self._dialogs.get('free_basin') is dialog:
            self._forget('free_basin', dialog)
            self._sync_free_analysis_button()

    def _active_free_basin(self):
        from qgis.PyQt import sip
        dialog = self._dialogs.get('free_basin')
        if (dialog is not None and not sip.isdeleted(dialog) and not dialog._disposed
                and not dialog._delineation_cleared):
            return dialog

    def _free_menu_entry(self, tool):
        """Only extend HidroCAUMAX's shortcuts. Leave the official menus intact."""
        dialog = self._active_free_basin()
        if dialog is None:
            return
        a = dialog.analysis
        if (a is None or dialog._resolution_pending or dialog._surface_pending
                or not dialog._surface_valid):
            return 'Actualizando la cuenca delineada…', 'Espera a que termine el cálculo.', None
        if tool == 'rational':
            if not 0 < a.area_m2 <= 50e6:
                return
            title = f'Usar cuenca delineada · {a.area_m2 / 1e6:.2f} km² · MDT{a.cell_width:g}m'.replace('.', ',')
            tip = ('La 5.2-IC exige un área inferior a 50 km² para calcular el caudal.' if a.area_m2 == 50e6
                   else 'Método racional con el MDT y el P₀ de la cuenca activa.')
        else:
            area = (f'{a.area_m2 / 1e6:.6f}'.rstrip('0').rstrip('.') + ' km²'
                    if a.area_m2 >= 10000 else f'{a.area_m2:g} m²')
            title = f'Usar cuenca delineada · {area} · MDT {a.cell_width:g} m'.replace('.', ',')
            tip = 'Consultar los datos oficiales en el cierre y a lo largo del curso principal.'

        def use_basin(*_):
            if self._active_free_basin() is dialog and dialog.analysis is a:
                self._open_free_tool(dialog, tool)
        return title, tip, use_basin

    def _toolbar_tool(self, tool):
        """Prefer the live free delineation, including when another layer is selected."""
        dialog = self._active_free_basin()
        if dialog is not None:
            return self._open_free_tool(dialog, tool)
        return self._show_clark() if tool == 'clark' else self._show_satellite()

    def _open_free_tool(self, dialog, tool):
        from qgis.core import QgsProject
        from qgis.PyQt import sip
        if (dialog._disposed or dialog._delineation_cleared or dialog._resolution_pending
                or dialog._surface_pending or not dialog._surface_valid):
            dialog._set_resolution_status_text('Espera a que haya una divisoria activa.')
            return
        if tool == 'maximum':
            dialog._open_free_maximum()
            return
        if tool == 'hydraulics':
            return self._show_hydraulics(preferred=dialog)
        if tool in ('clark', 'rational'):
            if dialog._basin_hydrology_busy() or dialog._internal_po_controller.busy:
                dialog._set_resolution_status_text('Espera a que finalice el cálculo de las variables de la cuenca.')
                return
            if tool == 'clark':
                self._show_clark(preferred=dialog)
            else:
                from .free_basin_rational import open_rational
                try:
                    open_rational(self, dialog)
                except (ValueError, RuntimeError, OSError) as error:
                    QMessageBox.information(dialog, 'Método racional', str(error))
            return
        dialog._sync_boundary_layers()
        layers = getattr(dialog._boundary_layers, 'layers', {})
        layer = layers.get('suavizada' if dialog.smooth_check.isChecked() else 'original')
        if layer is None or sip.isdeleted(layer) or not QgsProject.instance().mapLayer(layer.id()):
            dialog._set_resolution_status_text('No se pudo publicar la divisoria activa en QGIS.')
            return
        satellite = self._satellite
        if satellite is not None:
            from .satellite_basin_link import matches_area
            area = satellite._area
            # A matching project or frozen query can have a different layer
            # ID. Conversely, smoothing can change an outline in place.
            if (area is not None and area.boundary == dialog._boundary_layers.key
                    and matches_area(area, dialog.analysis)):
                self._show_satellite()
                return
            if getattr(satellite._burn_review, '_satellite_owner', None) is satellite:
                QMessageBox.information(dialog, 'Satélite', 'Cierra la reclasificación antes de cambiar de cuenca.')
                return
            if satellite._task is not None and satellite._task.mode != 'search':
                QMessageBox.information(dialog, 'Satélite', 'Espera a que termine la operación de Satélite.')
                return
            if satellite._query_result is not None and QMessageBox.question(
                    dialog, 'Satélite', 'Hay imágenes abiertas de otra divisoria. ¿Cambiar de cuenca y descartar '
                    'los cambios sin guardar?', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self._show_satellite(preferred_id=layer.id())

    def _open_satellite_file(self, *_):
        self._show_satellite()
        self._satellite._open_satellite()

    def _pick_satellite_boundary(self):
        from .satellite_boundary import SatelliteBoundary
        if self._satellite_boundary is None:
            self._satellite_boundary = SatelliteBoundary(self)
        self._satellite_boundary.start()

    def _cancel_satellite_boundary(self):
        launcher = getattr(self, '_satellite_boundary', None)
        if launcher is not None:
            launcher.cancel()

    def _satellite_basin(self, boundary_key, area=None):
        """A restored satellite file may have a different QGIS layer ID."""
        from qgis.PyQt import sip
        from .satellite_basin_link import matches_area
        exact, same_polygon = [], []
        # A HidroCAUMAX boundary key identifies the click, outlet, origin and
        # grid. Only older files or external layers need a polygon-only match.
        managed = (isinstance(boundary_key, str) and len(boundary_key) == 32
                   and all(c in '0123456789abcdef' for c in boundary_key))
        for dialog in [*self._dialogs.values(), *self._saved_dialogs]:
            if ((isinstance(dialog, QObject) and sip.isdeleted(dialog)) or dialog._disposed
                    or getattr(dialog, '_delineation_cleared', False)):
                continue
            boundaries = getattr(dialog, '_boundary_layers', None)
            same_key = getattr(boundaries, 'key', None) == boundary_key
            if managed and not same_key:
                continue
            analysis = getattr(dialog, 'analysis', None)
            if area is not None and analysis is not None:
                free = getattr(getattr(dialog, 'query', None), 'source_kind', '') == 'free_basin'
                base = None if free else getattr(dialog, '_base_geometry_wkb', None)
                if not matches_area(area, analysis, base):
                    continue
                same_polygon.append(dialog)
            if same_key:
                exact.append(dialog)
        candidates = exact or same_polygon
        if len(candidates) == 1:
            return candidates[0]

    def _satellite_cover(self, boundary_key):
        dialog = self._satellite_basin(boundary_key)
        return getattr(getattr(dialog, '_clc2000_controller', None), 'result', None)

    def _show_satellite(self, preferred_id=None):
        from .satellite_dialog import SatelliteDialog
        if self._satellite is None:
            self._satellite = SatelliteDialog(self.iface, preferred_id=preferred_id,
                                              cover_source=self._satellite_cover,
                                              area_source=self._satellite_basin,
                                              pick_boundary=self._pick_satellite_boundary,
                                              cancel_boundary=self._cancel_satellite_boundary)
            self._satellite.setWindowIcon(self.satellite_action.icon())
            self._satellite.finished.connect(self._release_satellite)
        elif preferred_id:
            self._satellite.refresh_boundaries(preferred_id=preferred_id)
        if self._satellite.isMinimized():
            self._satellite.showNormal()
        else:
            self._satellite.show()
        self._satellite.raise_()
        self._satellite.activateWindow()

    def _release_satellite(self, *_):
        dialog, self._satellite = self._satellite, None
        if dialog is not None:
            dialog.dispose()
            dialog.deleteLater()

    def _show_hydraulics(self, *_, preferred=None):
        from .reach_dialog import ReachDialog
        if self._reach_dialog is None:
            self._reach_dialog = ReachDialog(self)
            self._reach_dialog.setWindowIcon(self.hydraulics_action.icon())
        if preferred is not None:
            return self._reach_dialog.open_basin(preferred)
        self._reach_dialog.refresh()
        self._reach_dialog.showNormal()
        self._reach_dialog.raise_()
        self._reach_dialog.activateWindow()

    def _release_hydraulics(self):
        dialog, self._reach_dialog = getattr(self, '_reach_dialog', None), None
        if dialog is not None:
            dialog.dispose()
            dialog.deleteLater()

    def _show_clark(self, *_, preferred=None):
        from .clark_dialog import ClarkDialog
        if self._clark_dialog is None:
            def sources():
                candidates = list(self._dialogs.values()) + list(self._saved_dialogs)
                if preferred in candidates:
                    candidates.remove(preferred)
                    candidates.insert(0, preferred)
                return candidates
            self._clark_dialog = ClarkDialog(self.iface, sources)
            self._clark_dialog.setWindowIcon(self.clark_action.icon())
            self._clark_dialog.finished.connect(self._release_clark)
        elif preferred is not None:
            from .clark_context import capture
            current = self._clark_dialog
            if current._task is not None:
                QMessageBox.information(preferred, 'Hidrograma', 'Espera a que finalice la simulación.')
                return
            try:
                fresh = capture(preferred)
            except ValueError as error:
                QMessageBox.information(preferred, 'Hidrograma', str(error))
                return
            old = current._context
            unchanged = old is not None and old.analysis is fresh.analysis and old == fresh
            if not unchanged:
                manual = (current.storm_mode.currentData() == 'manual'
                          and (current.rain_table.hidden_rain() or any(current.rain_table.manual_values())))
                if (manual or current._result is not None) and QMessageBox.question(
                        preferred, 'Hidrograma', '¿Actualizar la cuenca y sustituir la simulación o el '
                        'pluviograma en curso?', QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                current.refresh_context(preferred=preferred)
        elif self._clark_dialog._result is None:
            # Refreshing reselects the basin's synthetic storm. Leave drafts
            # (including incomplete or temporarily hidden rows) to Actualizar.
            dialog = self._clark_dialog
            manual = (dialog.storm_mode.currentData() == 'manual'
                      and (dialog.rain_table.hidden_rain() or any(dialog.rain_table.manual_values())))
            if not manual:
                dialog.refresh_context()
        self._clark_dialog.showNormal()
        self._clark_dialog.raise_()
        self._clark_dialog.activateWindow()

    def _release_clark(self, *_):
        dialog, self._clark_dialog = getattr(self, '_clark_dialog', None), None
        if dialog is not None:
            dialog.dispose()
            dialog.close()
            dialog.deleteLater()

    def _schedule_post_update_actions(self):
        # The updater belongs to QGIS, not to the unloaded plugin. On the first
        # upgrade from an older version we can observe its verified success too.
        updater = getattr(self.iface, '_hidrocaumax_updater', None)
        if updater is None or not updater.installing:
            return
        attempts = 0

        def after_install():
            nonlocal attempts
            if not self._enabled:
                return
            if updater.installing and attempts < 50:
                attempts += 1
                self._post_update_timer.start(100)
                return
            # A failed install or rollback must never clean layers.
            if updater.installing or not getattr(updater, 'last_detail', '').startswith(
                    'Actualización de HidroCAUMAX completada.'):
                return
            try:
                self._clear_generated_layers()
                self.action.trigger()
            except Exception as error:
                self.iface.messageBar().pushMessage('HidroCAUMAX',
                    'Actualización instalada; no se pudo completar Limpiar → HidroCAUMAX: ' + str(error),
                    level=Qgis.Warning, duration=12)

        self._post_update_timer.timeout.connect(after_install)
        self._post_update_timer.start(100)

    def _check_updates(self, *args):
        self._updates.check(manual=True)

    def _show_help(self, *args):
        if self._manual is None:
            from .manual_dialog import ManualDialog
            self._manual = ManualDialog(self.iface.mainWindow())
        self._manual.show()
        self._manual.raise_()
        self._manual.activateWindow()

    def _show_about(self, *args):
        if self._about is None:
            from .about_dialog import AboutDialog
            self._about = AboutDialog(self.iface.mainWindow())
        self._about.show()
        self._about.raise_()
        self._about.activateWindow()

    def _clear_generated_layers(self, *args, interactive=False):
        def before_clear():
            self._release_clark()
            self._cancel_satellite_boundary()

        self.clear_layers_action.setEnabled(False)
        try:
            message = confirm_cleanup(self.iface.mainWindow(), iface=self.iface,
                                      delete_group_files=interactive, before_clear=before_clear,
                                      toolbar_plugin=self if interactive else None)
            if message:
                self.iface.messageBar().pushMessage(
                    'HidroCAUMAX', message, level=Qgis.Info, duration=10)
        finally:
            self.clear_layers_action.setEnabled(True)
            self._sync_free_analysis_button()

    def _start_results_migration(self):
        """User-initiated, verified copy. No files are removed from old paths."""
        from .automatic_update import work_pending
        from .results_migration import migration_plan, run_migration
        from .storage_layout import results_root
        if self._migration_task is not None or work_pending():
            QMessageBox.information(self.iface.mainWindow(), 'Migración de resultados',
                'Termina primero los cálculos, las descargas o la migración en curso.')
            return
        try:
            entries = migration_plan()
            root = results_root()
        except (OSError, ValueError) as error:
            QMessageBox.warning(self.iface.mainWindow(), 'Migración de resultados', str(error))
            return
        if not entries:
            QMessageBox.information(self.iface.mainWindow(), 'Migración de resultados',
                'No hay resultados antiguos pendientes de examinar.\n'
                'Los nuevos archivos se guardan en: ' + str(root))
            return
        size_gib = sum(item.size for item in entries) / 1024 ** 3
        answer = QMessageBox.question(
            self.iface.mainWindow(), 'Migrar resultados a C:\\HidroCAUMAX',
            f'Se revisarán {len(entries)} archivos ({size_gib:.2f} GiB) y se copiarán '
            f'los que falten en:\n{root}\n\n'
            'Los originales NO se borrarán y ningún archivo diferente '
            'en destino será sobrescrito. El proceso puede tardar '
            'si hay MDT grandes. Antes de continuar, guarda el proyecto '
            'y cierra los diálogos de cálculo.\n\n¿Iniciar la migración?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        self.migrate_action.setEnabled(False)
        self.clear_layers_action.setEnabled(False)
        self.update_action.setEnabled(False)
        self._migration_task = QgsTask.fromFunction(
            'HidroCAUMAX · Migrar resultados a C:\\HidroCAUMAX',
            lambda task: run_migration(cancelled=task.isCanceled,
                                       progress=task.setProgress),
            on_finished=self._results_migration_finished)
        QgsApplication.taskManager().addTask(self._migration_task)
        self.iface.messageBar().pushMessage('HidroCAUMAX',
            'Migración de resultados iniciada. Puedes seguir su progreso en Tareas de QGIS.',
            level=Qgis.Info, duration=12)

    def _results_migration_finished(self, error, report):
        self._migration_task = None
        if hasattr(self, 'migrate_action'):
            self.migrate_action.setEnabled(True)
        if hasattr(self, 'clear_layers_action'):
            self.clear_layers_action.setEnabled(True)
        if hasattr(self, 'update_action'):
            self.update_action.setEnabled(True)
        if error is not None:
            QMessageBox.warning(self.iface.mainWindow(), 'Migración de resultados',
                'Migración interrumpida: ' + str(error) +
                '\nLos originales siguen en sus rutas anteriores.')
            return
        if report is None:
            return
        message = ('Archivos copiados: {copied}\n'
                   'Ya idénticos: {identical}\n'
                   'Conflictos: {conflicts}\n'
                   'Errores: {errors}\n'
                   'Informe: {report}\n\n'
                   'Los originales se han conservado para mantener los '
                   'vínculos de los proyectos antiguos.').format(
                     copied=report.get('copied', 0), identical=report.get('identical', 0),
                     conflicts=len(report.get('conflicts', ())),
                     errors=len(report.get('errors', ())),
                     report=report.get('report', 'sin informe'))
        if report.get('ok'):
            QMessageBox.information(self.iface.mainWindow(), 'Migración finalizada', message)
        else:
            QMessageBox.warning(self.iface.mainWindow(),
                'Migración incompleta o con conflictos', message +
                '\nRevisa el JSON antes de tocar los archivos originales.')

    def _open_from_rational(self, native):
        """Select and validate first; never mix a restored study with basinCalc."""
        if not self._enabled or getattr(self, '_opening_saved_project', False):
            return
        from .storage_layout import results_root
        from .session_store import load_session
        from .project_files import is_portable
        from .project_native_restore import open_native_session
        from .project_session_routing import classify_session
        binding = self._rational_layers._bindings.get(id(native))
        if binding is not None and (binding.calculating or binding.pending_save is not None):
            QMessageBox.information(native, 'Abrir proyecto', 'Espera a que termine el cálculo o el guardado.')
            return
        source, _ = QFileDialog.getOpenFileName(native, 'Abrir proyecto HidroCAUMAX', str(results_root()),
            'Proyectos HidroCAUMAX (*.json *.hidrocuenca);;Consultas (*.json);;Cuenca completa (*.hidrocuenca)')
        if not source:
            return
        project = None
        try:
            if source.lower().endswith('.hidrocuenca'):
                if not is_portable(source):
                    raise ValueError('Este archivo contiene capas de mapa, no un proyecto de cálculo.')
                from .portable_project import unpack_project
                project = unpack_project(source, allow_manual=True)
                saved = project.saved
            else:
                saved = load_session(source, allow_manual=True)
            if not isinstance(saved, dict):
                classify_session(saved)
        except Exception as error:
            QMessageBox.warning(native, 'Abrir proyecto', str(error))
            return
        previous = self._dialogs.get(native)
        if (previous is not None or getattr(native, 'basinCalc', None) is not None
                or (binding is not None and binding.manual_mode.active)):
            answer = QMessageBox.question(native, 'Abrir proyecto',
                'Se cerrará la consulta actual para recuperar el proyecto guardado. '
                'Guarde antes los cambios que quiera conservar. ¿Continuar?',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        # CAUMAX owns the modal calculator and all of its native result objects.
        # Let that event loop finish before opening a fresh native calculator.
        if previous is not None:
            previous.dispose()
            previous.close()
            self._forget(native, previous)
        native.reject()
        def restore():
            try:
                open_native_session(self, saved, project=project)
            except Exception as error:
                QMessageBox.critical(self.iface.mainWindow(), 'Abrir proyecto', str(error))
        QTimer.singleShot(0, restore)

    def _open_saved_project(self):
        """Run the toolbar cleanup before choosing any saved study, even on cancel."""
        if not self.clear_layers_action.isEnabled():
            QMessageBox.information(self.iface.mainWindow(), 'Abrir proyecto',
                                    'Espera a que termine la limpieza o la migración en curso.')
            return
        try:
            self._clear_generated_layers()
        except Exception as error:
            QMessageBox.critical(self.iface.mainWindow(), 'Abrir proyecto',
                                 'No se pudieron limpiar las capas de HidroCAUMAX. ' + str(error))
            return
        self._updates.check()
        from .storage_layout import results_root
        from .consultation_paths import consultation_directory, application_directory
        from .example_projects import choose_project_file
        root = results_root()
        # Preparar y migrar antes de enseñar el selector, nunca por extensión.
        try:
            consultation_directory()
            application_directory()
            root.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self.iface.mainWindow(), 'Abrir proyecto', str(error))
            return
        source = choose_project_file(
            self.iface.mainWindow(), root, 'Proyectos HidroCAUMAX (*.json *.hidrocuenca);;'
            'Consultas SNCZI y aplicaciones IC-5.2 (*.json);;'
            'Cuenca completa HidroCAUMAX (*.hidrocuenca)')
        if not source:
            return
        try:
            if source.lower().endswith('.hidrocuenca'):
                from .project_files import is_portable
                if is_portable(source):
                    from .clark_project import project_has_episode
                    if project_has_episode(source, standalone_only=True):
                        self._show_clark()
                        self._clark_dialog.load_saved_project(source)
                        return
                    from .portable_project import unpack_project
                    from .project_native_restore import open_native_session
                    project = unpack_project(source)
                    open_native_session(self, project.saved, project=project)
                    return
                from .basin_archive import open_complete_basin
                manifest, folder = open_complete_basin(source, iface=self.iface)
                QMessageBox.information(
                    self.iface.mainWindow(), 'Abrir proyecto',
                    'Cuenca recuperada: ' + str(len(manifest['layers'])) +
                    ' capas con sus estilos y ' +
                    str(len(manifest['improved_files'])) +
                    ' archivos de resolución mejorada.\n' +
                    'Datos disponibles en: ' + str(folder))
                return
            if not source.lower().endswith('.json'):
                raise ValueError('Selecciona un JSON de HidroCAUMAX o un archivo .hidrocuenca.')
            from .session_store import load_session
            from .project_native_restore import open_native_session
            saved = load_session(source, allow_manual=True)
            open_native_session(self, saved)
        except Exception as error:
            QMessageBox.critical(self.iface.mainWindow(), 'Abrir proyecto', str(error))


    def _forget_saved(self, dialog):
        if dialog in self._saved_dialogs:
            self._saved_dialogs.remove(dialog)

    def set_enabled(self, enabled):
        enabled = bool(enabled)
        self._enabled = enabled
        if hasattr(self, 'free_basin_action'):
            self.free_basin_action.setEnabled(enabled)
        if not enabled:
            self._layer_hover.stop()
        # The CAUMAX-loader shortcut is independent of HidroCAUMAX's enabled
        # state. Only the dedicated restore command changes that state.
        if enabled:
            self._native_dialog_resize.start()
            self._bridge.start()
            self._rational.start()
            self._rational_inputs.start()
            self._rational_layers.start()
            self._visible_dem.start()
            self._native_layers_view.start()
            self._layer_hover.start()
            self._updates.check()
        else:
            self._updates.cancel()
            self._close_dialogs()
            self._bridge.stop()
            self._rational.stop()
            self._rational_inputs.stop()
            self._rational_layers.stop()
            self._visible_dem.stop()
            self._native_layers_view.stop()
            self._native_dialog_resize.stop()

    @staticmethod
    def _key(query):
        context = getattr(query, 'rational_context', None) or {}
        return (getattr(query, 'source_kind', 'caumax_raster'), context.get('fingerprint'),
                query.x, query.y, query.period, query.flow,
                str(query.directions_path), str(query.dem_path), query.crs.toWkt(),
                (context.get('flow_result') or {}).get('frequency'))

    def _new_query_started(self, native_dialog):
        if getattr(self, '_opening_saved_project', False):
            return  # El enlace inicial no es una consulta nueva.
        # A map pick launched inside HidroCAUMAX must keep the previous basin
        # on screen until CAUMAX confirms a *valid* new Qci query. Invalid
        # clicks leave the original consultation intact.
        bridge = getattr(self, '_bridge', None)
        if (bridge is not None
                and bridge.auto_reselection_pending(native_dialog)):
            return
        if self._enabled:
            self._cancel_satellite_boundary()
            clear_delineations(close_dialogs=True,
                               preserve_published_drainage=True)

    def _open_basin(self, native_dialog, query):
        if not self._enabled:
            return
        history = getattr(self, '_query_history', None)
        if isinstance(history, list):
            history.append(query)
            if len(history) > 40:
                del history[:-40]
        self._updates.check()
        previous = self._dialogs.get(native_dialog)
        if previous is not None:
            try:
                if self._key(getattr(previous, '_native_query', previous.query)) == self._key(query):
                    from .minimized_dialogs import restore_dialog
                    restore_dialog(previous)
                    return
            except RuntimeError:
                self._dialogs.pop(native_dialog, None)
        # Also cover layers from closed dialogs or a restored QGIS project.
        # Dispose live computations before deleting their published results.
        # Cleanup owns only HidroCAUMAX results and MaxFlowDialog's tracked
        # marker. A rational dialog's authoritative rubberBand/basinCalc is
        # deliberately neither registered nor removed here.
        rational = getattr(query, 'source_kind', 'caumax_raster') == 'rational'
        if rational:
            # The native calculator is already the source of this reference.
            # Do not erase its active improved-D8 panel and owned outlines when
            # opening the detailed basin dialog for the *same* native point.
            if previous is not None:
                try:
                    previous.dispose()
                    previous.close()
                except RuntimeError:
                    pass
        else:
            clear_delineations(close_dialogs=True,
                               preserve_published_drainage=True)
        if rational:
            dialog = BasinDialog(query, self.iface, native_dialog,
                rational_d8_handler=lambda: self._rational_layers.open_layers_dialog(native_dialog))
        else:
            dialog = BasinDialog(query, self.iface, native_dialog)
        dialog._native_query = query
        # New selection invokes the original native CAUMAX map tool. Never
        # substitute a locally computed flow for CAUMAX's validated result.
        bridge = getattr(self, '_bridge', None)
        if (getattr(query, 'source_kind', 'caumax_raster') == 'rational'
                and hasattr(dialog, 'set_new_selection_handler')):
            dialog.set_new_selection_handler(
                lambda native=native_dialog: self._start_rational_map_selection(native))
        elif bridge is not None and hasattr(dialog, 'set_new_selection_handler'):
            dialog.set_new_selection_handler(
                lambda native=native_dialog: bridge.start_auto_reselection(native),
                lambda native=native_dialog: bridge.auto_reselection_pending(native))
        self._dialogs[native_dialog] = dialog
        if getattr(query, 'source_kind', None) == 'rational':
            self._link_rational_resolution(native_dialog, dialog)
            binding = self._rational_layers._bindings.get(id(native_dialog))
            basin = getattr(getattr(binding, 'panel', None), '_basin', None)
            if basin is not None:
                dialog.adopt_refined_basin(*basin)
        dialog.finished.connect(lambda result, parent=native_dialog, current=dialog: self._forget(parent, current))
        dialog.destroyed.connect(lambda *args, parent=native_dialog, current=dialog: self._forget(parent, current))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _start_rational_map_selection(self, native_dialog):
        """Use the same native map picker as the rational calculation window."""
        if not self._enabled:
            return False
        return self._rational_layers.start_map_selection(native_dialog)

    def _link_rational_resolution(self, native_dialog, dialog):
        """Synchronize the native canvas outline with the displayed resolution."""
        signal = getattr(dialog, 'active_resolution_changed', None)
        if signal is None:
            return
        self._rational_layers.register_basin_display(native_dialog, dialog)
        signal.connect(lambda key, native=native_dialog:
                       self._rational_layers.set_active_basin_resolution(native, key))
        analysis = getattr(dialog, 'analysis', None)
        if analysis is not None:
            key = f'{min(analysis.cell_width, analysis.cell_height):g}'
            self._rational_layers.set_active_basin_resolution(native_dialog, key)

    def _rational_basin_refined(self, native_dialog, key, analysis, query):
        """Keep an already-open detailed basin window on the panel's MDT."""
        dialog = self._dialogs.get(native_dialog)
        if dialog is not None and getattr(query, 'source_kind', None) == 'rational':
            dialog.adopt_refined_basin(key, analysis, query)

    def _forget(self, parent, dialog):
        if self._dialogs.get(parent) is dialog:
            self._dialogs.pop(parent, None)

    def _close_dialogs(self):
        self._release_hydraulics()
        self._release_clark()
        if self._free_basin_picker is not None:
            self._free_basin_picker.close()
            self._free_basin_picker = None
        dialogs = list(self._dialogs.values()) + list(self._saved_dialogs)
        self._dialogs.clear()
        self._saved_dialogs.clear()
        for dialog in dialogs:
            try:
                dialog.dispose()
                dialog.close()
            except RuntimeError:
                pass

    def unload(self):
        timer = getattr(self, '_post_update_timer', None)
        if timer is not None:
            timer.stop()
        self._release_hydraulics()
        self._release_clark()
        self._cancel_satellite_boundary()
        if self._satellite_boundary is not None:
            self._satellite_boundary.deleteLater()
            self._satellite_boundary = None
        self._release_satellite()
        self._plugin_manager_card.stop()
        self._application_icon.stop()
        self._map_bindings.stop()
        if self._migration_task is not None:
            self._migration_task.cancel()
        signal = getattr(self, '_legacy_project_signal', None)
        if signal is not None:
            signal.disconnect(self._prepare_project_layers)
            self._legacy_project_signal = None
        if self._manual is not None:
            self._manual.close()
            self._manual.deleteLater()
            self._manual = None
        if self._about is not None:
            self._about.close()
            self._about.deleteLater()
            self._about = None
        if getattr(self, '_help_menu', None) is not None:
            self.iface.removePluginMenu(self.MENU, self.help_action)
            self._help_menu.close()
            self._help_menu.deleteLater()
            self._help_menu = None
        from .improved_storage import preserve_exports
        try:
            preserve_exports()
        except OSError as error:
            self.iface.messageBar().pushMessage('HidroCAUMAX',
                'No se ha podido conservar la carpeta ResolucionMejorada: ' + str(error),
                level=Qgis.Warning, duration=10)
        self._enabled = False
        self._layer_hover.stop()
        self._remove_toolbar()
        self._map_services.dispose()
        self._updates.dispose()
        self._close_dialogs()
        self._bridge.stop()
        self._rational.stop()
        self._rational_inputs.stop()
        self._rational_layers.stop()
        self._visible_dem.stop()
        self._native_layers_view.stop()
        self._native_dialog_resize.stop()
        if hasattr(self, 'reference_action'):
            try:
                self._map_services.state_changed.disconnect(self._sync_reference_action)
            except (RuntimeError, TypeError):
                pass
        for attribute in ('action', 'restore_action', 'open_action', 'layers_action', 'migrate_action', 'free_basin_action',
                          'update_action', 'clear_layers_action', 'reference_action', 'satellite_action', 'open_satellite_action', 'clark_action', 'hydraulics_action', 'weather_refresh_action',
                          'lucas_texture_action', 'hysogs_original_action'):
            action = getattr(self, attribute, None)
            if action is not None:
                self.iface.removePluginMenu(self.MENU, action)
                action.deleteLater()
