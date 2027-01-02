"""Controls and QGIS layer lifecycle for the active basin terrain products."""
from functools import partial
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QRect, QSignalBlocker, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontInfo, QIcon, QPainter, QPalette, QPixmap
from qgis.PyQt.QtWidgets import (QActionGroup, QCheckBox, QComboBox, QFileDialog, QGroupBox, QHBoxLayout,
                                QLabel, QMenu, QPushButton, QSizePolicy, QSlider, QToolButton,
                                QStyle, QStyleOptionButton, QStyleOptionFocusRect, QStylePainter,
                                QVBoxLayout, QWidget)
from qgis.core import (QgsApplication, QgsColorRampShader, QgsLayerTreeLayer, QgsPalettedRasterRenderer,
                       QgsProject, QgsRasterLayer, QgsRasterShader, QgsSingleBandPseudoColorRenderer, QgsTask)

from .delineation_cleanup import TERRAIN_RASTER_OWNER
from .layer_order import (create_result_group, ensure_results_above_official, move_root_node_before,
                          retire_other_result_groups)
from .morphology_viewer import MORPHOLOGY_VIEWER_NAME
from .po_clip import export_clipped_raster
from .storage_layout import results_directory
from .terrain_raster_interpretation import interpret_terrain_rasters
from .terrain_raster_products import PANEL_PRODUCTS, PRODUCTS, write_basin_product
from .terrain_raster_style import (apply_raster_style, category_palette, provisional_raster_gradient,
                                   raster_class_colors, raster_palettes)
from .map_canvas import preserve_view, register_layer


_DIVERGING = {'tpi', 'profile_curvature', 'plan_curvature'}


def _ramp_swatch(colors):
    preview = QPixmap(48, 16)
    preview.fill(Qt.transparent)
    with QPainter(preview) as painter:
        for index, color in enumerate(colors):
            left = index * preview.width() // len(colors)
            right = (index + 1) * preview.width() // len(colors)
            painter.fillRect(QRect(left, 1, right-left, preview.height()-2), QColor(color))
    return QIcon(preview)


def _copy_products(task, sources, directory, resolution):
    written, errors = [], []
    for source, title in sources:
        if task.isCanceled():
            break
        stem = f'{title}_{resolution}'
        target = directory / f'{stem}.tif'
        number = 2
        while target.exists() or target.is_symlink():
            target = directory / f'{stem}_{number}.tif'
            number += 1
        try:
            written.append(export_clipped_raster(source, target, label=title))
        except (OSError, ValueError) as error:
            errors.append(f'{title}. {error}')
    return written, errors


def _read_distribution(task, key, path, analysis, data, amplitude):
    from .terrain_distribution import distribution, load_raster

    if data is None:
        data = load_raster(key, path, analysis, cancelled=task.isCanceled)
    return distribution(data, amplitude, cancelled=task.isCanceled)


def _style(layer, key, low, high, maximum, *, interactive_unit=None, palette=None):
    provider = layer.dataProvider()
    if key in ('direction', 'geomorphons'):
        layer.setRenderer(QgsPalettedRasterRenderer(provider, 1, [
            QgsPalettedRasterRenderer.Class(value, QColor(color), label)
            for value, label, color in category_palette(key, palette=palette)]))
        return
    if key == 'hillshade' and palette in (None, 'default'):
        return  # QGIS's default grey-band renderer displays the relief values.
    if interactive_unit is not None:
        stops = provisional_raster_gradient(key, low, high, maximum, unit=interactive_unit, palette=palette)
    elif key in _DIVERGING:
        limit = max(abs(low), abs(high), 1e-10)
        stops = [(-limit, '#2b6aa2'), (0., '#f8f6ee'), (limit, '#b84b29')]
    elif key == 'accumulation':
        limit = max(2., maximum)
        stops = [(limit ** (index / 4.), color) for index, color in enumerate(
            ('#edf7ff', '#afd9f1', '#5aace0', '#207db9', '#123a78'))]
    else:
        low = 0.
        high = max(high, maximum * .005, 1e-10)
        stops = [(0., '#fbf7da'), (high * .4, '#e6a64c'), (high, '#9d362a')]
    low, high = stops[0][0], stops[-1][0]
    ramp = QgsColorRampShader(low, high)
    ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(value, QColor(color), f'{value:.4g}')
                               for value, color in stops])
    shader = QgsRasterShader(low, high)
    shader.setRasterShaderFunction(ramp)
    renderer = QgsSingleBandPseudoColorRenderer(provider, 1, shader)
    renderer.setClassificationMin(low)
    renderer.setClassificationMax(high)
    layer.setRenderer(renderer)


class TerrainRasterTask(QgsTask):
    def __init__(self, key, analysis, dem_path, direction_path, directory, callback, *, slope_degrees=False):
        super().__init__('HidroCAUMAX · ' + PRODUCTS[key].title, QgsTask.CanCancel)
        self.key = key
        self.slope_degrees = slope_degrees
        self.inputs = (dem_path, direction_path, analysis, directory)
        self.callback = callback
        self.result = None
        self.error = ''

    def run(self):
        try:
            self.result = write_basin_product(self.key, *self.inputs, cancelled=self.isCanceled,
                                              progress=self.setProgress, slope_degrees=self.slope_degrees)
            return not self.isCanceled()
        except InterruptedError:
            return False
        except Exception as error:
            self.error = str(error)
            return False

    def finished(self, success):
        self.callback(self, success)


class TerrainCheckBox(QCheckBox):
    """Use a native indicator above the caption when the panel is narrow."""
    def __init__(self, product, parent):
        caption = product.caption or product.title
        super().__init__(caption, parent)
        self._caption = caption
        self._compact_caption = product.compact or caption
        self.setAccessibleName(caption)
        self.setToolTip(product.tooltip)
        self._compact = False

    def set_compact(self, compact):
        if self._compact == compact:
            return
        self._compact = compact
        self.setText(self._compact_caption if compact else self._caption)
        self.updateGeometry()
        self.update()

    def _indicator_size(self):
        style = self.style()
        return QSize(style.pixelMetric(QStyle.PM_IndicatorWidth, widget=self),
                     style.pixelMetric(QStyle.PM_IndicatorHeight, widget=self))

    def sizeHint(self):
        if not self._compact:
            return super().sizeHint()
        indicator = self._indicator_size()
        metrics = self.fontMetrics()
        lines = self.text().splitlines()
        size = QSize(max(metrics.horizontalAdvance(line) for line in lines),
                     metrics.height() + (len(lines) - 1) * metrics.lineSpacing())
        return QSize(max(size.width(), indicator.width()) + 2, size.height() + indicator.height() + 4)

    def minimumSizeHint(self):
        return self.sizeHint() if self._compact else super().minimumSizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos) if self._compact else super().hitButton(pos)

    def paintEvent(self, event):
        if not self._compact:
            return super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        indicator = self._indicator_size()
        option.rect = QRect((self.width() - indicator.width()) // 2, 1,
                            indicator.width(), indicator.height())
        painter = QStylePainter(self)
        painter.drawPrimitive(QStyle.PE_IndicatorCheckBox, option)
        caption = self.rect().adjusted(0, indicator.height() + 2, 0, 0)
        painter.drawItemText(caption, Qt.AlignHCenter | Qt.AlignTop, option.palette,
                             self.isEnabled(), self.text(), QPalette.WindowText)
        if self.hasFocus() and option.state & QStyle.State_KeyboardFocusChange:
            focus = QStyleOptionFocusRect()
            focus.initFrom(self)
            focus.rect = self.rect().adjusted(0, 0, -1, -1)
            painter.drawPrimitive(QStyle.PE_FrameFocusRect, focus)


class TerrainRasterPanel(QGroupBox):
    raster_3d_changed = pyqtSignal()
    distribution_layout_changing = pyqtSignal()

    def __init__(self, parent=None, *, interactive=False, iface=None):
        super().__init__('Rásteres Morfología y Drenaje', parent)
        self._context = None
        self._task = None
        self._export_task = None
        self._interpretation_task = None
        self._interpreted_context = None
        self._interpretation_active = False
        self._project = QgsProject.instance()
        self._iface = iface
        self._pending_map_key = None
        self._layers = {}
        self._group = None
        self._disposed = False
        self._errors = {}
        self._suspended = False
        self.distribution_widget = None
        self.view_3d_button = None
        self._active_key = None
        self._distribution_task = None
        self._distribution_request = None
        self._distribution_layer_id = None
        self._distribution = None
        self._distribution_colors = ()
        self._amplitudes = {}
        self._palettes = {}
        self._ramp_key = None
        self._selection_index = None
        self._selection_source = None
        self._pinned_index = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 3, 5, 4)
        layout.setSpacing(2)
        self._row = QWidget(self)
        self._row.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._toolbar = QVBoxLayout(self._row)
        self._toolbar.setContentsMargins(0, 0, 0, 0)
        self._toolbar.setSpacing(4)
        self._rows = []
        self.slope_units = QComboBox(self._row)
        self.slope_units.setAccessibleName('Unidad del ráster de pendientes')
        self.slope_units.setToolTip('Unidad de los valores del ráster de pendientes D8.')
        self.slope_units.setFixedHeight(21)
        self.slope_units.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.slope_units.addItem('%', False)
        self.slope_units.addItem('º', True)
        self.checkboxes = {}
        for key in PANEL_PRODUCTS:
            if interactive and key in ('accumulation', 'hillshade'):
                continue
            check = TerrainCheckBox(PRODUCTS[key], self._row)
            check.toggled.connect(lambda checked, item=key: self._toggle(item, checked))
            self.checkboxes[key] = check
        self.transparency_slider = QSlider(Qt.Horizontal, self._row)
        self.transparency_slider.setLayoutDirection(Qt.LeftToRight)
        self.transparency_slider.setAccessibleName('Transparencia de los rásteres marcados')
        self.transparency_slider.setRange(0, 100)
        self.transparency_slider.setFixedWidth(44)
        self.transparency_slider.valueChanged.connect(self._change_transparency)
        self._change_transparency(0)
        self.transparency_label = self.ramp_button = None
        self.export_button = None
        if not interactive:
            self.export_button = QPushButton('Exportar rásteres', self._row)
            self.export_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'exportar_pd_modelo3.svg')))
            self.export_button.setIconSize(QSize(16, 16))
            self.export_button.setFixedHeight(24)
            self.export_button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            self.export_button.setStyleSheet('QPushButton { padding: 1px 5px; min-height: 0px; }')
            self.export_button.setToolTip('Copiar los rásteres marcados a una carpeta como archivos GeoTIFF.')
            self.export_button.setEnabled(False)
            self.export_button.clicked.connect(self._export)
        layout.addWidget(self._row)
        self.status = QLabel(self)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        if interactive:
            from .terrain_distribution_widget import TerrainDistributionWidget
            from .terrain_raster_hover import TerrainRasterHover

            self.transparency_label = QLabel(self.tr('Transp.'), self._row)
            self.transparency_label.setAccessibleName(self.tr('Transparencia'))
            self.transparency_label.setToolTip(self.tr('Transparencia de los rásteres marcados.'))
            self.transparency_label.setBuddy(self.transparency_slider)
            self.ramp_button = QToolButton(self._row)
            self.ramp_button.setText('Rampa')
            self.ramp_button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'rampa_pd_modelo3.svg')))
            self.ramp_button.setIconSize(QSize(16, 16))
            self.ramp_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self.ramp_button.setPopupMode(QToolButton.InstantPopup)
            self.ramp_button.setToolTip('Elegir la rampa de colores del ráster activo.')
            self.ramp_button.setEnabled(False)
            self._ramp_menu = QMenu(self.ramp_button)
            self._ramp_actions = QActionGroup(self._ramp_menu)
            self._ramp_actions.triggered.connect(self._change_ramp)
            self.ramp_button.setMenu(self._ramp_menu)
            self._raster_hover = TerrainRasterHover(self, iface)
            self._distribution_area = QWidget(self)
            diagram = QVBoxLayout(self._distribution_area)
            diagram.setContentsMargins(0, 3, 0, 0)
            diagram.setSpacing(3)
            self.active_raster = QComboBox(self._distribution_area)
            self.active_raster.setAccessibleName(f'Variable del gráfico y del {MORPHOLOGY_VIEWER_NAME}')
            self.active_raster.setToolTip('Elige cuál de los rásteres marcados se analiza.')
            self.active_raster.currentIndexChanged.connect(self._raster_chosen)
            diagram.addWidget(self.active_raster)
            self.distribution_status = QLabel(self._distribution_area)
            self.distribution_status.setTextFormat(Qt.PlainText)
            self.distribution_status.setWordWrap(True)
            self.distribution_status.hide()
            diagram.addWidget(self.distribution_status)
            self.distribution_widget = TerrainDistributionWidget(
                self._distribution_area, controls_parent=self._row, ramp_button=self.ramp_button)
            self.view_3d_button = self.distribution_widget.view_3d_button
            self.distribution_widget.interval_hovered.connect(
                lambda index: self._select_distribution(index, 'chart'))
            self.distribution_widget.interval_clicked.connect(
                lambda index: self._select_distribution(index, 'chart', pin=True))
            self.distribution_widget.amplitude_changed.connect(self._change_amplitude)
            self.distribution_widget.amplitude_visibility_changed.connect(lambda: self.fit_width(self._row.width()))
            self.distribution_widget.amplitude_controls.installEventFilter(self)
            diagram.addWidget(self.distribution_widget)
            self._distribution_area.hide()
            layout.addWidget(self._distribution_area)
        self.interpretation = QLabel(self)
        self.interpretation.setTextFormat(Qt.PlainText)
        self.interpretation.setWordWrap(True)
        self.interpretation.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.interpretation.setStyleSheet('QLabel { background: white; color: #17202A; '
                                          'border: 1px solid #C8CDD2; padding: 5px; }')
        self.interpretation.hide()
        layout.addWidget(self.interpretation)
        self.slope_units.currentIndexChanged.connect(self._change_slope_unit)
        self._row.installEventFilter(self)
        self.fit_width(self._row.width())
        self._project.layersRemoved.connect(self._layers_removed)
        self.setEnabled(False)

    def eventFilter(self, obj, event):
        if obj is self._row and event.type() in (QEvent.Resize, QEvent.FontChange, QEvent.StyleChange):
            self.fit_width(self._row.width())
        elif (event.type() == QEvent.LayoutRequest and self.distribution_widget is not None
              and obj is self.distribution_widget.amplitude_controls):
            self.fit_width(self._row.width())
        return super().eventFilter(obj, event)

    def fit_width(self, width):
        interactive = self.distribution_widget is not None
        groups = [(check, self.slope_units) if not interactive and key == 'slope' else (check,)
                  for key, check in self.checkboxes.items()]
        if interactive:
            font = self._row.font()
            limit = 11 if width < 450 else 12
            if width < 525 and QFontInfo(font).pixelSize() > limit:
                font.setPixelSize(limit)
            widget = self.distribution_widget
            action_row = (self.slope_units, widget.amplitude_controls,
                          self.transparency_label, self.transparency_slider)
            for control in (self.slope_units, widget.amplitude_label, widget.amplitude_spin,
                            widget.automatic_check, self.transparency_label, self.ramp_button):
                control.setFont(font)
        else:
            action_row = self.transparency_slider, self.export_button
            groups.append(action_row)
        gap = self._toolbar.spacing()

        def needed(controls):
            return sum(min(w.sizeHint().width(), w.maximumWidth()) + gap
                       for w in controls if not w.isHidden())

        for compact in (False, True):
            for check in self.checkboxes.values():
                check.set_compact(compact)
            sizes = [needed(group) for group in groups]
            if sum(sizes) - gap <= width:
                break

        rows = [[]]
        used = 0
        raster_sizes = sizes if interactive else sizes[:-1]
        drainage_width = sum(raster_sizes) - gap
        for index, (group, size) in enumerate(zip(groups, sizes)):
            # Prefer keeping the two-line captions together on the next row.
            wrap_drainage = (group[0] is self.checkboxes['direction']
                             and drainage_width > width >= sum(sizes[index:]) - gap)
            if used and (used + size - gap > width or wrap_drainage):
                rows.append([])
                used = 0
            rows[-1].extend(group)
            used += size
        if interactive:
            if needed(action_row) - gap <= width:
                rows.append(list(action_row))
            else:
                rows.extend((list(action_row[:2]), list(action_row[2:])))
        if rows == self._rows:
            return
        self._rows = rows
        while self._toolbar.count():
            self._toolbar.takeAt(0)
        for controls in rows:
            line = QHBoxLayout()
            line.setSpacing(gap)
            for widget in controls:
                if not interactive and widget is self.transparency_slider:
                    line.addStretch()
                line.addWidget(widget, alignment=Qt.AlignVCenter if widget in action_row else Qt.AlignTop)
            if interactive or self.export_button not in controls:
                line.addStretch()
            self._toolbar.addLayout(line)

    def set_context(self, analysis, dem_path='', direction_path=''):
        previous = self._context
        current = (analysis, str(dem_path), str(direction_path)) if analysis is not None else None
        if previous is not None and current is not None and previous[0] is analysis and previous[1:] == current[1:]:
            self.suspend(False)
            return
        self.cancel_map_activation()
        self._context = current
        self._suspended = False
        if self.distribution_widget is not None:
            self._amplitudes.clear()
            self._cancel_distribution()
            self._reset_distribution()
        if self._task is not None:
            self._task.cancel()
        if self._interpretation_task is not None:
            self._interpretation_task.cancel()
        self._interpreted_context = None
        self.interpretation.hide()
        self._remove_layers()
        self._errors.clear()
        self._show_status('')
        self.setEnabled(current is not None)
        self._refresh_raster_choice()
        self._start_next()
        self._start_interpretation()

    def suspend(self, on):
        if self._suspended == on:
            return
        self._suspended = on
        self.setEnabled(self._context is not None and not on)
        self._refresh_export_button()
        if on and self._task is not None:
            self._task.cancel()
        if on and self._interpretation_task is not None:
            self._interpretation_task.cancel()
        if on and self.distribution_widget is not None:
            self.cancel_map_activation()
            self._cancel_distribution()
            self._reset_distribution()
            self._raster_hover.cancel_sample()
        self._refresh_distribution()
        if not on:
            self._start_next()
            self._start_interpretation()

    def clear(self):
        for check in self.checkboxes.values():
            check.blockSignals(True)
            check.setChecked(False)
            check.blockSignals(False)
        self.set_context(None)

    def dispose(self):
        self._disposed = True
        self.cancel_map_activation()
        if self._task is not None:
            self._task.cancel()
        if self._export_task is not None:
            self._export_task.cancel()
        if self._interpretation_task is not None:
            self._interpretation_task.cancel()
        if self.distribution_widget is not None:
            self._cancel_distribution()
            self._raster_hover.dispose()

    def set_interpretation_active(self, active):
        self._interpretation_active = active
        self._start_interpretation()

    def _start_interpretation(self):
        context = self._context
        if (self._disposed or self._suspended or not self._interpretation_active or context is None
                or self._interpretation_task is not None or self._interpreted_context is context):
            return
        analysis, dem_path, direction_path = context
        # Morfometría is now the initial tab. A saved offline basin must
        # keep its stored results without scheduling an impossible raster job.
        # GDAL virtual files are still resolved by the original worker.
        try:
            available = bool(dem_path) and (dem_path.startswith('/vsi') or Path(dem_path).is_file())
        except OSError:
            available = False
        if not available:
            self.interpretation.setText('MDT no disponible. Se conservan los resultados guardados de la cuenca.')
            self.interpretation.show()
            return
        self.interpretation.setText('Calculando el resumen de la cuenca…')
        self.interpretation.show()
        self._interpretation_task = QgsTask.fromFunction('HidroCAUMAX · Interpretación del relieve y drenaje',
            interpret_terrain_rasters, on_finished=partial(self._interpretation_finished, context),
            analysis=analysis, dem_path=dem_path, direction_path=direction_path)
        if QgsApplication.taskManager().addTask(self._interpretation_task) == 0:
            self._interpretation_finished(context, RuntimeError('No se pudo iniciar el cálculo.'))

    def _interpretation_finished(self, context, error, result=None):
        task, self._interpretation_task = self._interpretation_task, None
        if self._disposed:
            return
        if task is not None and self._context is context and not self._suspended:
            self._interpreted_context = context
            self.interpretation.setText(result or str(error or 'Análisis cancelado.'))
            self.interpretation.show()
        self._start_interpretation()

    def _remove_layers(self):
        layers, self._layers = list(self._layers.values()), {}
        if layers:
            self._project.removeMapLayers(layers)
        group, self._group = self._group, None
        if group is not None and not sip.isdeleted(group) and not group.children():
            group.parent().removeChildNode(group)

    def _layers_removed(self, removed):
        if self._disposed:
            return
        keys = [key for key, layer_id in self._layers.items() if layer_id in removed]
        if not keys:
            return
        for key in keys:
            self._layers.pop(key)
        if not self._layers:
            keys = self._checked_keys()
            if self._task is not None:
                self._task.cancel()
        for key in keys:
            check = self.checkboxes[key]
            check.blockSignals(True)
            check.setChecked(False)
            check.blockSignals(False)
        self._refresh_export_button()
        self._refresh_raster_choice()

    def _node(self, key):
        return self._project.layerTreeRoot().findLayer(self._layers.get(key, ''))

    def _checked_keys(self):
        return tuple(key for key, check in self.checkboxes.items() if check.isChecked())

    def checked_layer_ids(self):
        return {self._layers[key] for key in self._checked_keys() if key in self._layers}

    def _slope_degrees(self):
        return bool(self.slope_units.currentData())

    def _raster_title(self, key):
        return 'Pendiente D8' if key == 'slope' else PRODUCTS[key].title

    def _raster_unit(self, key):
        return '°' if key == 'slope' and self._slope_degrees() else PRODUCTS[key].unit

    def _refresh_raster_choice(self, preferred=None):
        if self.distribution_widget is None:
            return
        self.distribution_layout_changing.emit()
        keys = self._checked_keys() if self._context is not None else ()
        current = preferred or self._active_key
        self._active_key = current if current in keys else (keys[-1] if keys else None)
        with QSignalBlocker(self.active_raster):
            self.active_raster.clear()
            for key in keys:
                self.active_raster.addItem(self._raster_title(key), key)
            self.active_raster.setCurrentIndex(self.active_raster.findData(self._active_key))
        self.active_raster.setVisible(len(keys) > 1)
        self._distribution_area.setVisible(bool(keys))
        self._refresh_distribution()

    def _raster_chosen(self):
        self._active_key = self.active_raster.currentData()
        self._refresh_distribution()

    @property
    def active_raster_key(self):
        """Selected product, including one still being calculated."""
        return self._active_key

    def activate_raster(self, key):
        """Select a product from the viewer and focus its QGIS layer once available."""
        self.cancel_map_activation()
        if (self._disposed or self._suspended or self._context is None
                or self.distribution_widget is None or key not in self.checkboxes):
            return False
        self._pending_map_key = key
        check = self.checkboxes[key]
        if not check.isChecked():
            check.setChecked(True)
        elif self._active_key != key:
            index = self.active_raster.findData(key)
            if index < 0:
                self.cancel_map_activation()
                return False
            self.active_raster.setCurrentIndex(index)
        else:
            self._refresh_distribution()
        return self._active_key == key

    def cancel_map_activation(self):
        """Forget a viewer request without interrupting the chart or its raster jobs."""
        self._pending_map_key = None

    def _activate_map_layer(self, node):
        if self._pending_map_key is None:
            return
        if self._pending_map_key != self._active_key:
            self.cancel_map_activation()
            return
        if node is None or node.layer() is None:
            return
        self.cancel_map_activation()
        with preserve_view(self._iface):
            node.setItemVisibilityCheckedParentRecursive(True)
            select = getattr(self._iface, 'setActiveLayer', None)
            if select is not None:
                select(node.layer())

    @property
    def distribution_loading(self):
        return self._task is not None or self._distribution_task is not None

    def active_raster_node(self):
        if self._active_key and self._context is not None and not self._suspended:
            return self._node(self._active_key)
        return None

    def _cancel_distribution(self):
        task, self._distribution_task = self._distribution_task, None
        self._distribution_request = None
        if task is not None:
            task.cancel()

    def _reset_distribution(self, layer_id=None):
        self._distribution = None
        self._distribution_layer_id = layer_id
        self._distribution_colors = ()
        self._clear_distribution_selection()
        self.distribution_widget.hide()
        self.distribution_widget.set_amplitude_available(False)
        self._sync_ramp_choices()
        self.raster_3d_changed.emit()

    def _sync_ramp_choices(self):
        key = self._active_key
        if self._ramp_key != key:
            self._ramp_key = key
            self._ramp_menu.clear()
            if key is not None:
                for code, label, swatches in raster_palettes(key):
                    action = self._ramp_menu.addAction(_ramp_swatch(swatches), label)
                    action.setData(code)
                    action.setCheckable(True)
                    self._ramp_actions.addAction(action)
        chosen = self._palettes.get(key, 'default')
        tooltip = 'Elegir la rampa de colores del ráster activo.'
        for action in self._ramp_actions.actions():
            active = action.data() == chosen
            action.setChecked(active)
            if active:
                tooltip = f'Rampa de colores del ráster activo · {action.text()}'
        self.ramp_button.setToolTip(tooltip)
        self.ramp_button.setEnabled(self._distribution is not None and not self._suspended)

    def _change_ramp(self, action):
        key, result = self._active_key, self._distribution
        node = self.active_raster_node()
        layer = node.layer() if node is not None else None
        if (self._disposed or result is None or layer is None
                or layer.id() != self._distribution_layer_id):
            self._sync_ramp_choices()
            return
        palette = action.data()
        if palette == self._palettes.get(key, 'default'):
            return
        colors = raster_class_colors(key, result.rows, unit=result.data.unit, palette=palette)
        # Refresh the canvas after both its native ramp and its active mask are ready.
        canvas = self._raster_hover.canvas
        freeze = self._raster_hover.viewport is not None and not sip.isdeleted(canvas) and not canvas.isFrozen()
        if freeze:
            canvas.freeze(True)
        try:
            apply_raster_style(layer, result.rows, colors, categorical=result.categorical)
            self._palettes[key] = palette
            self._distribution_colors = colors
            self.distribution_widget.set_interval_colors(colors)
            if self._selection_index is not None:
                self._raster_hover.show(node, self._selection(), result.categorical, color=self._selection_color())
        finally:
            if freeze:
                canvas.freeze(False)
                canvas.refresh()
        self._sync_ramp_choices()
        self.raster_3d_changed.emit()

    def _amplitude_key(self):
        return self._active_key, self._raster_unit(self._active_key)

    def _change_amplitude(self, value):
        if self._active_key is not None:
            self._amplitudes[self._amplitude_key()] = value
            self._refresh_distribution()

    def _refresh_distribution(self):
        if self.distribution_widget is None or self._disposed:
            return
        self.distribution_layout_changing.emit()
        node = self.active_raster_node()
        layer = node.layer() if node is not None else None
        self.view_3d_button.setEnabled(layer is not None)
        layer_id = layer.id() if layer is not None else None
        if layer_id != self._distribution_layer_id:
            self._cancel_distribution()
            self._reset_distribution(layer_id)
        else:
            self._sync_ramp_choices()
            if layer is None:
                # The choice can change between two pending products, or on failure.
                self.raster_3d_changed.emit()
        if node is not None and node.parent() is self._group:
            group = self._group
            first = next(child for child in group.children()
                         if isinstance(child, QgsLayerTreeLayer) and child.layerId() in self._layers.values())
            if first is not node:
                # A checked raster above the active one would obscure its classes.
                move_root_node_before(group, node, first)
                ensure_results_above_official(self._project)
        self._activate_map_layer(node)
        if layer is None:
            self.distribution_status.hide()
            return
        key = self._active_key
        amplitude = self._amplitudes.get(self._amplitude_key(), 0.)
        request = layer_id, amplitude
        if self._distribution_request == request:
            return
        self._cancel_distribution()
        self._clear_distribution_selection()
        self._distribution_request = request
        analysis = self._context[0]
        data = self._distribution.data if self._distribution is not None else None
        self.distribution_status.setText('Calculando la distribución de área…')
        self.distribution_status.show()

        def finish(error, result=None):
            if (sip.isdeleted(self) or task is not self._distribution_task or self._disposed
                    or request != self._distribution_request):
                return
            self.distribution_layout_changing.emit()
            self._distribution_task = None
            if error is not None or result is None:
                self.distribution_status.setText(str(error or 'Cálculo cancelado.'))
                return
            self._clear_distribution_selection()
            self._distribution = result
            self._distribution_colors = raster_class_colors(
                key, result.rows, unit=result.data.unit, palette=self._palettes.get(key))
            apply_raster_style(layer, result.rows, self._distribution_colors, categorical=result.categorical)
            if self._raster_hover.viewport is not None:
                from .hypsometry_map import ChartMapClicks

                ChartMapClicks.bind_raster_distribution(self._raster_hover.canvas, self._raster_hover)
            rows = tuple((row.low, row.high, row.label, row.area_km2, row.percent) for row in result.rows)
            self.distribution_widget.set_distribution(
                self._raster_title(key), result.data.unit, rows,
                categorical=result.categorical, interval=result.width, raster_key=key,
                colors=self._distribution_colors)
            self.distribution_widget.set_amplitude(amplitude)
            policy = self.distribution_widget.sizePolicy()
            if not policy.retainSizeWhenHidden():
                # Keep the chart's slot while the next distribution is calculated.
                policy.setRetainSizeWhenHidden(True)
                self.distribution_widget.setSizePolicy(policy)
            self.distribution_widget.show()
            self.distribution_status.hide()
            self._sync_ramp_choices()
            self.raster_3d_changed.emit()

        task = QgsTask.fromFunction('HidroCAUMAX · Distribución de área', _read_distribution,
                                    on_finished=finish, key=key, path=layer.source(),
                                    analysis=analysis, data=data, amplitude=amplitude)
        self._distribution_task = task
        if not QgsApplication.taskManager().addTask(task):
            finish(RuntimeError('No se pudo iniciar la distribución de área.'))

    def _distribution_point(self, point, source, *, pin=False):
        result = self._distribution
        index = result.class_at(point.x(), point.y()) if result is not None and point is not None else -1
        self._select_distribution(index if index >= 0 else None, source, pin=pin)

    def _selection(self):
        result, index = self._distribution, self._selection_index
        if result is None or index is None:
            return None
        row = result.rows[index]
        if row.code is not None:
            return row.code, row.code, True
        return row.low, row.high, index == len(result.rows) - 1

    def _selection_color(self):
        if self._distribution_colors and self._selection_index is not None:
            return self._distribution_colors[self._selection_index]
        return None

    def _clear_distribution_selection(self):
        self._pinned_index = None
        self._select_distribution(None, self._selection_source)

    def _select_distribution(self, index, source, *, pin=False):
        if index is not None and (self._distribution is None or not 0 <= index < len(self._distribution.rows)):
            index = None
        if pin and index is not None:
            self._pinned_index = None if source == 'chart' and index == self._pinned_index else index
            index = self._pinned_index
            self.distribution_widget.reveal_index(index)
            source = None
        elif index is None:
            if source != self._selection_source:
                return
            index, source = self._pinned_index, None
        previous = self._selection_index
        self._selection_index = index
        self._selection_source = source
        if previous != index:
            self.distribution_widget.set_active_index(index)
            self._raster_hover.show(self.active_raster_node(), self._selection(),
                                    self._distribution is not None and self._distribution.categorical,
                                    color=self._selection_color())

    def raster_3d_data(self):
        node = self.active_raster_node()
        layer = node.layer() if node is not None else None
        if layer is None:
            return None
        key = self._active_key
        result = self._distribution if layer.id() == self._distribution_layer_id else None
        return dict(key=key, layer=layer, selection=self._selection() if result is not None else None,
                    selection_color=self._selection_color() if result is not None else None,
                    title=self._raster_title(key), unit=self._raster_unit(key),
                    data=result.data if result is not None else None)

    def hideEvent(self, event):
        if self.distribution_widget is not None:
            self._raster_hover.cancel_sample()
            self._clear_distribution_selection()
        super().hideEvent(event)

    def _change_slope_unit(self):
        if self._task is not None and self._task.key == 'slope':
            self._task.cancel()
        layer_id = self._layers.pop('slope', '')
        if layer_id:
            self._project.removeMapLayer(layer_id)
        self._errors.pop('slope', None)
        self._refresh_distribution()
        self._start_next()

    def _refresh_export_button(self):
        if self.export_button is None:
            return
        keys = self._checked_keys()
        self.export_button.setEnabled(self._context is not None and not self._suspended
                                      and self._export_task is None and bool(keys)
                                      and all(self._node(key) is not None for key in keys))

    def _change_transparency(self, value):
        self.transparency_slider.setToolTip(f'Transparencia: {value} % · Solo capas marcadas')
        for key in self._checked_keys():
            node = self._node(key)
            if node is not None:
                self._apply_transparency(node.layer())
        if self.distribution_widget is not None:
            self._raster_hover.sync_source_opacity()
            self.raster_3d_changed.emit()

    def _apply_transparency(self, layer):
        renderer = layer.renderer()
        if renderer is not None:
            renderer.setOpacity(1. - self.transparency_slider.value() / 100.)
            layer.triggerRepaint()

    def _export(self):
        self._refresh_export_button()
        if self.export_button is None or not self.export_button.isEnabled():
            return
        context = self._context
        sources = []
        for key in self._checked_keys():
            title = PRODUCTS[key].title
            if key == 'slope':
                title += '_grados' if self._slope_degrees() else '_porcentaje'
            sources.append((self._node(key).layer().source(), title))
        default = results_directory('Capas_Generadas')
        if not default.is_dir():
            default = Path(sources[0][0]).parent
        folder = QFileDialog.getExistingDirectory(self, 'Exportar rásteres', str(default))
        if not folder or self._disposed or self._suspended or self._context is not context:
            return
        analysis = context[0]
        resolution = f'{analysis.cell_width:g}x{analysis.cell_height:g}m'
        self._export_task = QgsTask.fromFunction('HidroCAUMAX · Exportar rásteres', _copy_products,
            on_finished=self._export_finished, sources=sources, directory=Path(folder), resolution=resolution)
        if QgsApplication.taskManager().addTask(self._export_task) == 0:
            self._export_finished(RuntimeError('No se pudo iniciar la exportación.'))
            return
        self._refresh_export_button()
        self._show_status('Exportando rásteres…')

    def _export_finished(self, error, result=None):
        self._export_task = None
        if self._disposed:
            return
        self._refresh_export_button()
        if error is not None:
            self._show_status(f'Exportar rásteres. {error}')
            return
        if result is None:
            self._show_status('Exportación cancelada.')
            return
        written, errors = result
        if written:
            errors.insert(0, f'Archivos GeoTIFF exportados: {len(written)}. Carpeta: {written[0].parent}')
        self._show_status('\n'.join(errors))

    def _toggle(self, key, checked):
        self._errors.pop(key, None)
        node = self._node(key)
        if node is not None:
            node.setItemVisibilityChecked(checked)
            if checked:
                self._apply_transparency(node.layer())
                node.parent().setItemVisibilityChecked(True)
        elif not checked and self._task is not None and self._task.key == key:
            self._task.cancel()
        self._refresh_raster_choice(key if checked else None)
        self._start_next()

    def _show_status(self, message):
        if self.distribution_widget is not None and self.status.text() != message:
            self.distribution_layout_changing.emit()
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _start_next(self):
        if not self._disposed:
            self._refresh_export_button()
        if self._disposed or self._context is None or self._task is not None or self._suspended:
            return
        for key, check in self.checkboxes.items():
            if not check.isChecked() or self._node(key) is not None:
                continue
            try:
                directory = results_directory('Morfologia_Drenaje', create=True)
                self._task = TerrainRasterTask(key, *self._context, directory, self._finished,
                    slope_degrees=key == 'slope' and self._slope_degrees())
                if QgsApplication.taskManager().addTask(self._task) == 0:
                    raise RuntimeError('No se pudo iniciar el cálculo.')
                self._show_status(f'Calculando {PRODUCTS[key].title}…')
                return
            except (OSError, RuntimeError) as error:
                self._task = None
                self._failed(key, str(error))
        self._refresh_export_button()
        if self._export_task is None:
            self._show_status('\n'.join(self._errors.values()))

    def _failed(self, key, message):
        check = self.checkboxes[key]
        check.blockSignals(True)
        check.setChecked(False)
        check.blockSignals(False)
        self._errors[key] = f'{PRODUCTS[key].title}. {message}'
        self._refresh_raster_choice()

    def _finished(self, task, success):
        self._task = None
        if self._disposed:
            return
        key = task.key
        current = self._context
        if current is not None and task.inputs[2] is current[0] and task.inputs[:2] == current[1:]:
            current_unit = key != 'slope' or task.slope_degrees == self._slope_degrees()
            if not task.isCanceled() and current_unit and self.checkboxes[key].isChecked():
                if success:
                    try:
                        self._add_layer(key, *task.result)
                    except (ValueError, RuntimeError) as error:
                        self._failed(key, str(error))
                else:
                    self._failed(key, task.error or 'No se pudo generar el ráster.')
        self._start_next()

    def _add_layer(self, key, path, low, high, maximum):
        analysis = self._context[0]
        title = PRODUCTS[key].title
        if key == 'slope':
            title += ' (º)' if self._slope_degrees() else ' (%)'
        label = f'{title} · {analysis.cell_width:g}×{analysis.cell_height:g} m'
        layer = QgsRasterLayer(str(path), label, 'gdal')
        if not layer.isValid():
            raise ValueError('QGIS no pudo abrir el GeoTIFF generado.')
        unit = self._raster_unit(key) if self.distribution_widget is not None else None
        _style(layer, key, low, high, maximum, interactive_unit=unit, palette=self._palettes.get(key))
        self._apply_transparency(layer)
        layer.setCustomProperty(TERRAIN_RASTER_OWNER, key)
        if self._group is None or sip.isdeleted(self._group):
            self._group = create_result_group(self._project, 'HidroCAUMAX · Rásteres Morfología y Drenaje', 25)
            self._group.setCustomProperty(TERRAIN_RASTER_OWNER, 'group')
        register_layer(self._project, layer, False)
        # Detaching and reinserting the current node would move QGIS selection
        # to a different layer when a background product finishes later.
        active = self.active_raster_node()
        position = (self._group.children().index(active) + 1
                    if active is not None and active.parent() is self._group else 0)
        node = self._group.addLayer(layer) if key == 'hillshade' else self._group.insertLayer(position, layer)
        node.setExpanded(False)
        node.setItemVisibilityChecked(True)
        self._group.setItemVisibilityChecked(True)
        self._layers[key] = layer.id()
        retire_other_result_groups(self._project, self._group, TERRAIN_RASTER_OWNER)
        ensure_results_above_official(self._project)
        self._refresh_distribution()
