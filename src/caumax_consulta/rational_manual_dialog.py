"""Manual 5.2-IC presentation, isolated from the installed CAUMAX calculator."""
import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSignalBlocker, QTimer, Qt
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import (
    QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsFeature,
    QgsGeometry, QgsMarkerSymbol, QgsPointXY, QgsProject, QgsUnitTypes, QgsVectorLayer,
)
from qgis.gui import QgsMapToolEmitPoint

from .climate_cedex import SCENARIOS, HORIZONS
from .native_point_selector import style_point_selector
from .rational_manual import (
    FIELDS, CAPTIONS, FORMULAS, FLOW_FORMULA, POINT_FIELDS,
    calculate_manual, number, period_number,
)
from .rational_manual_point import query_point
from .rational_precipitation_link import install_precipitation_link


MANUAL_PROPERTY = 'HidroCAUMAX/manual_mode'
MANUAL_BUTTON_NAME = 'HidroCAUMAXModoManual'
MANUAL_STYLE = (
    'QPushButton { background-color: #16532b; color: white; '
    'border: 1px solid #0e3c1f; border-radius: 3px; padding: 1px 3px; } '
    'QPushButton:hover { background-color: #246d3c; } '
    'QPushButton:checked { background-color: #0e3c1f; }'
)
POINT_LAYER_NAME = 'HidroCAUMAX · Punto de cálculo manual (r = 500 m)'
POINT_OWNER = 'HidroCAUMAX/manual_point'


def _display(value):
    return '' if value is None else f'{value:.2f}'.replace('.', ',')


class ManualRationalPanel(QWidget):
    """Own only manual widgets, a temporary point marker and its map tool."""

    def __init__(self, owner, iface, *, initial_period=100, dem_path=''):
        super().__init__(owner)
        self.setObjectName('HidroCAUMAXManualRationalPanel')
        self.owner, self.iface = owner, iface
        self.project = QgsProject.instance()
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.dem_path = dem_path
        self.overrides = {}
        self.sampled = {}
        self.sample_notes = {}
        self.sample_errors = {}
        self.result = None
        self.point = None
        self.point_layer_id = None
        self._tool = None
        self._previous_tool = None
        self._picking = False
        self._disposed = False
        self._coordinate_text = None
        self._refresh_keys = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(3)

        period_group = QGroupBox('Periodo de retorno (entre 2 y 500 años)', self)
        period_grid = QGridLayout(period_group)
        period_grid.setContentsMargins(5, 6, 5, 3)
        period_grid.setSpacing(3)
        self.period_combo = QComboBox(period_group)
        self.period_combo.setObjectName('HidroCAUMAXManualReturnPeriod')
        self.period_combo.setEditable(True)
        self.period_combo.addItems(['2', '5', '10', '25', '100', '500'])
        try:
            t = period_number(initial_period)
        except ValueError:
            t = 100.
        self.period_combo.setCurrentText(f'{t:g}'.replace('.', ','))
        self.period_combo.setFixedWidth(75)
        period_grid.addWidget(QLabel('Periodo de retorno', period_group), 0, 0)
        period_grid.addWidget(self.period_combo, 0, 1, Qt.AlignLeft)
        self.climate_combo = QComboBox(period_group)
        self.climate_combo.setObjectName('HidroCAUMAXManualClimateScenario')
        for scenario in SCENARIOS:
            for horizon in HORIZONS:
                self.climate_combo.addItem(f'{scenario} · {horizon}', (scenario, horizon))
        # QVariant comparison of Python tuples in findData varies across Qt
        # bindings. Use the actual catalogue order and verify the default.
        default_index = next((i for i in range(self.climate_combo.count())
                              if tuple(self.climate_combo.itemData(i)) == ('RCP4.5', '2041-2070')), 0)
        self.climate_combo.setCurrentIndex(default_index)
        self.climate_combo.setToolTip(
            'Escenario y horizonte CEDEX de Ccc. Se consulta automáticamente al seleccionar el punto '
            'o cambiar T o esta alternativa. El valor obtenido sigue siendo editable.')
        period_grid.addWidget(QLabel('Cambio climático (CEDEX)', period_group), 1, 0)
        period_grid.addWidget(self.climate_combo, 1, 1, 1, 2)
        period_grid.setColumnStretch(2, 1)
        root.addWidget(period_group)

        self.point_group = QGroupBox('Punto de cálculo (opcional)', self)
        points = QGridLayout(self.point_group)
        points.setContentsMargins(5, 6, 5, 3)
        points.setSpacing(3)
        self.x = QLineEdit(self.point_group)
        self.y = QLineEdit(self.point_group)
        self.x.setObjectName('HidroCAUMAXManualX')
        self.y.setObjectName('HidroCAUMAXManualY')
        for field in (self.x, self.y):
            field.setToolTip('Coordenadas ETRS89 / UTM 30N (EPSG:25830), en metros.')
            field.setMinimumWidth(90)
            field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            field.editingFinished.connect(self._coordinates_committed)
        points.addWidget(QLabel('X', self.point_group), 0, 0)
        points.addWidget(self.x, 0, 1)
        points.addWidget(QLabel('Y', self.point_group), 0, 2)
        points.addWidget(self.y, 0, 3)
        self.pick_button = QPushButton('Seleccionar en mapa', self.point_group)
        self.pick_button.setObjectName('HidroCAUMAXManualPickPoint')
        style_point_selector(self.pick_button)
        self.pick_button.setToolTip('Pulsa una vez en el mapa: se consultan Pd, Ccc e I1/Id sin delimitar cuenca.')
        self.pick_button.clicked.connect(self.start_pick)
        points.addWidget(self.pick_button, 0, 4)
        self.point_status = QLabel('Sin punto: puedes introducir todos los datos manualmente.', self.point_group)
        self.point_status.setWordWrap(True)
        self.point_status.setStyleSheet('color: #506575;')
        points.addWidget(self.point_status, 1, 0, 1, 5)
        root.addWidget(self.point_group)

        self.input_group = QGroupBox('Datos de entrada', self)
        grid = QGridLayout(self.input_group)
        grid.setContentsMargins(5, 6, 5, 3)
        grid.setHorizontalSpacing(5)
        grid.setVerticalSpacing(1)
        grid.setColumnStretch(0, 1)
        self.fields, self.labels = {}, {}
        for row, (key, caption, rule) in enumerate(FIELDS):
            label = QLabel(caption, self.input_group)
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            edit = QLineEdit(self.input_group)
            edit.setObjectName('HidroCAUMAXManual_' + key)
            edit.setAccessibleName(caption)
            edit.setFixedWidth(max(82, edit.fontMetrics().horizontalAdvance('-99999,99') + 14))
            edit.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            edit.setTextMargins(3, 0, 2, 0)
            if key in ('area', 'intensity', 'c', 'kt'):
                font = QFont(edit.font())
                font.setBold(True)
                edit.setFont(font)
            if key == 'ccc':
                label.setStyleSheet('color: #c00000;')
            label.setBuddy(edit)
            self.fields[key], self.labels[key] = edit, label
            grid.addWidget(label, row, 0)
            grid.addWidget(edit, row, 1)
            edit.textChanged.connect(lambda text, k=key: self._edited(k, text))
        install_precipitation_link(self.labels['pd'], self.fields['pd'])
        self.input_scroll = QScrollArea(self)
        self.input_scroll.setFrameShape(QFrame.NoFrame)
        self.input_scroll.setWidgetResizable(True)
        self.input_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.input_scroll.setMinimumHeight(100)
        self.input_scroll.setWidget(self.input_group)
        root.addWidget(self.input_scroll, 1)

        result_group = QGroupBox('Resultado', self)
        result_layout = QVBoxLayout(result_group)
        result_layout.setContentsMargins(5, 6, 5, 3)
        result_layout.setSpacing(3)
        line = QHBoxLayout()
        line.setSpacing(4)
        line.addWidget(QLabel('Caudal (m³/s)', result_group))
        self.flow = QLineEdit(result_group)
        self.flow.setObjectName('HidroCAUMAXManualFlow')
        self.flow.setReadOnly(True)
        self.flow.setFixedWidth(85)
        self.flow.setStyleSheet('QLineEdit { background-color: #e5f4e7; color: black; font-weight: bold; }')
        self.flow.setToolTip(FLOW_FORMULA + ' Cálculo con la precisión de las entradas y resultados internos.')
        line.addWidget(self.flow)
        line.addWidget(QLabel('Periodo de retorno', result_group))
        self.result_period = QLineEdit(result_group)
        self.result_period.setReadOnly(True)
        self.result_period.setFixedWidth(55)
        line.addWidget(self.result_period)
        line.addStretch(1)
        self.close_button = QPushButton('Cerrar', result_group)
        self.close_button.clicked.connect(owner.close)
        line.addWidget(self.close_button)
        result_layout.addLayout(line)
        self.status = QLabel(result_group)
        self.status.setWordWrap(True)
        self.status.setStyleSheet('color: #506575;')
        result_layout.addWidget(self.status)
        root.addWidget(result_group)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(180)
        self._refresh_timer.timeout.connect(self._refresh_point_inputs)
        self.period_combo.currentTextChanged.connect(self._period_changed)
        self.climate_combo.currentIndexChanged.connect(self._climate_changed)
        self.recalculate()

    def _edited(self, key, text):
        if self._disposed:
            return
        if text.strip():
            self.overrides[key] = text
        else:
            self.overrides.pop(key, None)
        self.recalculate()
        # A cleared field may immediately recover a computed or sampled value.
        # Let the next keystroke replace it instead of appending to it.
        edit = self.fields[key]
        if not text.strip() and edit.text() and edit.hasFocus():
            edit.selectAll()

    def recalculate(self):
        if self._disposed:
            return
        result = calculate_manual(self.overrides, self.sampled, self.period_combo.currentText())
        self.result = result
        for key, edit in self.fields.items():
            origin = result.origins[key]
            error = result.errors.get(key)
            if origin != 'manual':
                with QSignalBlocker(edit):
                    edit.setText(_display(result.values[key]))
            # Editing a derived value makes it a manual override; clearing it
            # restores the calculation. Raster inputs are replaced at a new point.
            background = ('#ffe5e5' if error else '#dbeaff' if origin == 'manual'
                          else '#eaf4ff' if origin == 'raster' else '#ffffff')
            color = '#c00000' if key == 'ccc' else '#000000'
            edit.setStyleSheet(f'QLineEdit {{ background-color: {background}; color: {color}; }}')
            tips = []
            if key in FORMULAS:
                tips.append(FORMULAS[key])
            if origin == 'manual':
                tips.append('Valor introducido por el usuario. Bórralo para recuperar el cálculo automático.')
            elif origin == 'raster':
                tips.append(self.sample_notes.get(key, 'Valor de la celda ráster en el punto.'))
            elif origin == 'calculated':
                tips.append('Calculado automáticamente. Puedes sustituirlo por un valor manual.')
            if key in self.sample_errors and origin != 'manual':
                tips.append(self.sample_errors[key])
            if error:
                tips.append(error)
            edit.setToolTip('\n'.join(tips))
        self.flow.setText(_display(result.flow))
        self.result_period.setText('' if result.flow is None else f'{result.period:g}'.replace('.', ','))
        messages = list(dict.fromkeys(result.errors.values()))
        if messages:
            self.status.setText(' · '.join(messages))
            self.status.setStyleSheet('color: #a00000;')
        elif result.flow is None:
            self.status.setText('Introduce los datos necesarios. Azul: dato manual o ráster; blanco: cálculo automático.')
            self.status.setStyleSheet('color: #506575;')
        else:
            self.status.setText('Caudal calculado automáticamente. Los valores manuales prevalecen hasta borrarlos.')
            self.status.setStyleSheet('color: #176b32;')

    def _period_changed(self, *_):
        if self.point is None:
            self.recalculate()
        else:
            self._queue_point_refresh(('pd', 'ccc'))

    def _climate_changed(self, *_):
        self._queue_point_refresh(('ccc',))

    def _invalidate_point_inputs(self, keys):
        # Clear the previous selection immediately. An edit made after this
        # change takes precedence over the pending raster response.
        for key in keys:
            self.overrides.pop(key, None)
            self.sampled.pop(key, None)
            self.sample_notes.pop(key, None)
            self.sample_errors.pop(key, None)
        self.recalculate()

    def _queue_point_refresh(self, keys):
        if self.point is None or self._disposed:
            return
        self._invalidate_point_inputs(keys)
        self._refresh_keys.update(keys)
        self.point_status.setText('Consultando los rásteres en el punto…')
        self._refresh_timer.start()

    def _refresh_point_inputs(self):
        keys = set(self._refresh_keys)
        self._refresh_keys.clear()
        if self._disposed or self.point is None or not keys:
            return
        self._sample_point(keys)

    def _sample_point(self, keys):
        scenario, horizon = self.climate_combo.currentData()
        try:
            period = period_number(self.period_combo.currentText())
        except ValueError:
            # I1/Id is independent of T; allow it to resolve even during a
            # temporary invalid return-period edit, never reuse the old Pd/Ccc.
            period = None
        try:
            values, notes, errors = query_point(
                self.point, self.crs, period, scenario, horizon,
                project=self.project, dem_path=self.dem_path, keys=keys)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as error:
            values, notes, errors = {}, {}, {k: str(error) for k in keys}
        self.sampled.update(values)
        self.sample_notes.update(notes)
        self.sample_errors.update(errors)
        names = {'pd': 'Pd', 'ccc': 'Ccc', 'torrentiality': 'I1/Id'}
        messages = [names[k] for k in POINT_FIELDS if k in self.sampled]
        text = 'Consulta puntual: ' + (', '.join(messages) if messages else 'sin datos válidos') + '.'
        if self.sample_errors:
            text += ' Sin dato: ' + ', '.join(names[k] for k in POINT_FIELDS if k in self.sample_errors) + '.'
        self.point_status.setText(text)
        self.point_status.setToolTip('\n'.join(
            [self.sample_notes[k] for k in POINT_FIELDS if k in self.sample_notes]
            + [names[k] + ': ' + self.sample_errors[k] for k in POINT_FIELDS if k in self.sample_errors]))
        self.recalculate()

    def _remove_marker(self):
        if self.point_layer_id is not None:
            try:
                layer = self.project.mapLayer(self.point_layer_id)
                if layer is not None and layer.customProperty(POINT_OWNER, False):
                    self.project.removeMapLayer(self.point_layer_id)
            except RuntimeError:
                pass
            self.point_layer_id = None

    def _draw_marker(self):
        self._remove_marker()
        layer = QgsVectorLayer('Point?crs=EPSG:25830', POINT_LAYER_NAME, 'memory')
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromPointXY(self.point))
        ok, _ = layer.dataProvider().addFeatures([feature])
        if not ok:
            raise RuntimeError('No se pudo crear el círculo de referencia del punto.')
        symbol = QgsMarkerSymbol.createSimple({
            'name': 'circle', 'color': '0,0,0,0',
            'outline_color': '23,91,46,255', 'outline_width': '0.65',
            'outline_style': 'solid', 'joinstyle': 'round',
        })
        # The marker size is its diameter. Keep the actual sampled point
        # available as the layer geometry at every zoom level.
        symbol.setSizeUnit(QgsUnitTypes.RenderMetersInMapUnits)
        symbol.setSize(1000.)
        layer.renderer().setSymbol(symbol)
        layer.setCustomProperty(POINT_OWNER, True)
        layer.updateExtents()
        self.project.addMapLayer(layer)
        self.point_layer_id = layer.id()

    def select_point(self, point, crs=None):
        """One exact map click automatically replaces the three raster inputs."""
        if self._disposed:
            return
        self._refresh_timer.stop()
        self._refresh_keys.clear()
        transformed = QgsPointXY(point)
        if crs is not None and crs != self.crs:
            transformed = QgsCoordinateTransform(crs, self.crs, self.project).transform(transformed)
        if not all(math.isfinite(value) for value in (transformed.x(), transformed.y())):
            raise ValueError('Las coordenadas no son válidas.')
        self.point = transformed
        texts = tuple(f'{value:.8f}'.rstrip('0').rstrip('.').replace('.', ',')
                      for value in (transformed.x(), transformed.y()))
        for field, text in zip((self.x, self.y), texts):
            with QSignalBlocker(field):
                field.setText(text)
        self._coordinate_text = texts
        self._invalidate_point_inputs(POINT_FIELDS)
        try:
            self._draw_marker()
        except (RuntimeError, ValueError) as error:
            self.point_status.setToolTip(str(error))
        self._sample_point(POINT_FIELDS)

    def _coordinates_committed(self):
        if self._disposed:
            return
        texts = (self.x.text(), self.y.text())
        if texts == self._coordinate_text:
            return
        try:
            self.select_point(QgsPointXY(number(texts[0]), number(texts[1])), self.crs)
        except (ValueError, RuntimeError, TypeError) as error:
            self.point = None
            self._coordinate_text = None
            self._remove_marker()
            self._refresh_timer.stop()
            self._refresh_keys.clear()
            self.sampled.clear()
            self.sample_notes.clear()
            self.sample_errors.clear()
            self.point_status.setText('Coordenadas incompletas o no válidas; consulta puntual no disponible.')
            self.point_status.setToolTip(str(error))
            self.recalculate()

    def start_pick(self, *_):
        if self._disposed or self._picking:
            return
        canvas = self.iface.mapCanvas()
        self._previous_tool = canvas.mapTool()
        self._tool = QgsMapToolEmitPoint(canvas)
        self._tool.canvasClicked.connect(self._clicked)
        self._tool.deactivated.connect(self._picker_deactivated)
        self._picking = True
        canvas.setMapTool(self._tool)
        self.owner.showMinimized()

    def _finish_pick(self, *, restore_dialog=True):
        if not self._picking:
            return
        self._picking = False
        tool, previous = self._tool, self._previous_tool
        self._tool = self._previous_tool = None
        try:
            canvas = self.iface.mapCanvas()
            if tool is not None and canvas.mapTool() is tool:
                if previous is not None and not sip.isdeleted(previous):
                    canvas.setMapTool(previous)
                else:
                    canvas.unsetMapTool(tool)
            if tool is not None and not sip.isdeleted(tool):
                tool.deleteLater()
        except (AttributeError, RuntimeError):
            pass
        if restore_dialog and not sip.isdeleted(self.owner):
            self.owner.showNormal()
            self.owner.raise_()
            self.owner.activateWindow()

    def _picker_deactivated(self):
        self._finish_pick(restore_dialog=not self._disposed)

    def _clicked(self, point, button=Qt.LeftButton):
        if not self._picking:
            return
        canvas = self.iface.mapCanvas()
        crs = QgsCoordinateReferenceSystem(canvas.mapSettings().destinationCrs())
        self._finish_pick()
        if button != Qt.LeftButton:
            return
        try:
            self.select_point(point, crs)
        except (RuntimeError, ValueError, TypeError, QgsCsException) as error:
            self.point_status.setText('No se pudo consultar el punto: ' + str(error))

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._refresh_timer.stop()
        self._finish_pick(restore_dialog=False)
        self._remove_marker()


class RationalManualMode(QObject):
    """Replace only the visible page, then restore the native controls unchanged."""

    def __init__(self, dialog, iface, footer, button):
        super().__init__(dialog)
        self.dialog, self.iface, self.footer, self.button = dialog, iface, footer, button
        self.panel = None
        self._hidden = []
        self._buttons = []
        self._title = None
        self._size = None

    @property
    def active(self):
        return self.panel is not None

    def activate(self, *, dem_path=''):
        if self.active:
            return
        dialog, root = self.dialog, self.dialog.layout()
        combo = getattr(dialog, 'comboReturnPeriod', None)
        period = combo.currentText() if combo is not None else '100'
        panel = ManualRationalPanel(dialog, self.iface, initial_period=period, dem_path=dem_path)
        self._title, self._size = dialog.windowTitle(), dialog.size()
        self._hidden = []
        self._buttons = []
        dialog.setProperty(MANUAL_PROPERTY, True)

        def hide_native(layout):
            for index in range(layout.count()):
                item = layout.itemAt(index)
                widget = item.widget()
                if widget is not None:
                    if widget is not self.footer and widget is not panel:
                        self._hidden.append((widget, not widget.isHidden()))
                        widget.hide()
                elif item.layout() is not None:
                    hide_native(item.layout())

        hide_native(root)
        for control in self.footer.findChildren(QPushButton):
            if control is not self.button:
                self._buttons.append((control, control.isEnabled()))
                control.setEnabled(False)
        index = root.indexOf(self.footer)
        root.insertWidget(index if index >= 0 else root.count(), panel, 1)
        self.panel = panel
        self.button.setText('Modo automático')
        self.button.setToolTip('Volver a la cuenca y al cálculo georreferenciado anteriores.')
        dialog.setWindowTitle('Método racional · Cálculo Manual')
        panel.show()
        root.invalidate()
        root.activate()

    def deactivate(self, *, destroying=False):
        panel = self.panel
        if panel is None:
            return
        self.panel = None
        if not sip.isdeleted(panel):
            panel.dispose()
        if destroying or sip.isdeleted(self.dialog):
            return
        dialog = self.dialog
        dialog.setProperty(MANUAL_PROPERTY, False)
        dialog.layout().removeWidget(panel)
        panel.hide()
        panel.deleteLater()
        for widget, visible in self._hidden:
            if not sip.isdeleted(widget):
                widget.setVisible(visible)
        for button, enabled in self._buttons:
            if not sip.isdeleted(button):
                button.setEnabled(enabled)
        self._hidden.clear()
        self._buttons.clear()
        self.button.setText('Modo Manual')
        self.button.setToolTip('Aplicar el Método racional sin delimitar una cuenca; punto opcional.')
        dialog.setWindowTitle(self._title)
        dialog.layout().invalidate()
        dialog.layout().activate()
        dialog.resize(self._size)
