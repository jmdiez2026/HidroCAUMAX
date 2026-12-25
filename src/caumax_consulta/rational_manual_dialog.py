"""Manual 5.2-IC presentation, isolated from the installed CAUMAX calculator."""
import math
from html import escape
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSignalBlocker, QTimer, Qt, QVariant
from qgis.PyQt.QtGui import QFont
from qgis.PyQt.QtWidgets import (
    QComboBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsFeature,
    QgsField, QgsFields, QgsFillSymbol, QgsPointXY, QgsProcessingUtils, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes,
)
from qgis.gui import QgsMapToolEmitPoint

from .climate_cedex import SCENARIOS, HORIZONS
from .native_point_selector import style_point_selector
from .rational_frequency import PERIODS
from .rational_manual import (
    FIELDS, FORMULAS, FLOW_FORMULA, POINT_FIELDS,
    calculate_manual, number, period_number,
)
from .rational_manual_correctors import query_correctors
from .rational_manual_series import ManualSeries
from .rational_manual_visibility import ManualVisibility
from .rational_manual_point import STUDY_RADIUS_M, query_zone, study_polygon
from .rational_precipitation_link import install_precipitation_link
from .map_canvas import register_layer


MANUAL_PROPERTY = 'HidroCAUMAX/manual_mode'
MANUAL_BUTTON_NAME = 'HidroCAUMAXModoManual'
_MODE_BUTTON_STYLE = (
    'QPushButton { background-color: #16532b; color: %s; '
    'border: 1px solid #0e3c1f; border-radius: 3px; padding: 1px 3px; } '
    'QPushButton:hover { background-color: #246d3c; } '
    'QPushButton:checked { background-color: #0e3c1f; }'
)
MANUAL_STYLE = _MODE_BUTTON_STYLE % '#39ff14'
NORMAL_STYLE = _MODE_BUTTON_STYLE % 'white'
_INPUT_BACKGROUNDS = {**dict.fromkeys(POINT_FIELDS, '#eaf4ff'), 'p0': '#ffe0b2'}
POINT_LAYER_NAME = 'HidroCAUMAX · Círculo de estudio (r = 500 m)'
POINT_OWNER = 'HidroCAUMAX/manual_point'


def _display(value):
    return '' if value is None else f'{value:.2f}'.replace('.', ',')


class _ManualPointTool(QgsMapToolEmitPoint):
    """Own the whole mouse click and take its original unsnapped map coordinate."""

    _button = None

    def canvasPressEvent(self, event):
        # The default tool emits on press, which can pass the release to the
        # restored CAUMAX tool. Restore only after receiving the matching release.
        self._button = event.button()
        event.accept()

    def canvasReleaseEvent(self, event):
        event.accept()
        if event.button() == self._button:
            self._button = None
            self.canvasClicked.emit(event.originalMapPoint(), event.button())


class ManualRationalPanel(QWidget):
    """Manual inputs, study polygon, independent map tool and design storm."""

    def __init__(self, owner, iface, *, initial_period=100, dem_path=''):
        super().__init__(owner)
        self.setObjectName('HidroCAUMAXManualRationalPanel')
        self.owner, self.iface = owner, iface
        self.project = QgsProject.instance()
        self.crs = QgsCoordinateReferenceSystem('EPSG:25830')
        self.dem_path = dem_path
        self.overrides = {}
        # The form owns the series even when the analysis has never been opened.
        self.series = ManualSeries(self)
        self.series.changed.connect(self._series_changed)
        self.sampled = {'ccc': 0.}
        self.sample_notes = {'ccc': 'Sin cambio climático'}
        self._storm = None
        self.visibility = ManualVisibility(self.project, iface)
        self.geometry = None
        self._layer_warning = ''
        self._scenario_index = 0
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

        period_group = QGroupBox('Periodo de retorno y cambio climático', self)
        period_grid = QGridLayout(period_group)
        period_grid.setContentsMargins(5, 6, 5, 3)
        period_grid.setSpacing(3)
        self.period_combo = QComboBox(period_group)
        self.period_combo.setObjectName('HidroCAUMAXManualReturnPeriod')
        self.period_combo.setEditable(True)
        self.period_combo.setInsertPolicy(QComboBox.NoInsert)
        self.period_combo.setToolTip(
            'Selecciona un periodo o escribe un valor entre 2 y 500 años. '
            'Se interpolan Pd del CEDEX, FT y las tasas climáticas disponibles. '
            'HidroMET calcula el cuantil directamente para el periodo indicado.')
        self.period_combo.addItems(['2', '5', '10', '25', '100', '500'])
        try:
            t = period_number(initial_period)
        except ValueError:
            t = 100.
        self.period_combo.setCurrentText(f'{t:g}'.replace('.', ','))
        self.period_combo.setFixedWidth(75)
        period_grid.addWidget(QLabel('Periodo de retorno (años)', period_group), 0, 0)
        period_grid.addWidget(self.period_combo, 0, 1, Qt.AlignLeft)
        period_grid.addWidget(QLabel('Selecciona o escribe un valor de 2 a 500', period_group), 0, 2)
        self.climate_combo = QComboBox(period_group)
        self.climate_combo.setObjectName('HidroCAUMAXManualClimateScenario')
        self.climate_combo.addItem('Sin cambio climático', (None, None))
        for scenario in SCENARIOS:
            for horizon in HORIZONS:
                self.climate_combo.addItem(f'{scenario} · {horizon}', (scenario, horizon))
        self.climate_combo.setCurrentIndex(0)
        self.climate_combo.setToolTip(
            'Escenario y horizonte CEDEX de Ccc. Se consulta automáticamente al seleccionar el punto '
            'o cambiar T o esta alternativa. El valor obtenido sigue siendo editable.')
        period_grid.addWidget(QLabel('Cambio climático (CEDEX)', period_group), 1, 0)
        period_grid.addWidget(self.climate_combo, 1, 1, 1, 2)
        period_grid.setColumnStretch(2, 1)
        root.addWidget(period_group)

        self.point_group = QGroupBox('Punto de estudio · radio de 500 m', self)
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
        self.pick_button.setAutoDefault(False)
        style_point_selector(self.pick_button)
        self.pick_button.setToolTip(
            'La Red 10 km² sirve de referencia visual. El punto se coloca donde pulses, sin ajuste a la red. '
            'Se crea un SHP temporal de 500 m de radio. Introduce el área de la cuenca por separado.')
        self.pick_button.clicked.connect(self.start_pick)
        points.addWidget(self.pick_button, 0, 4)
        self.point_status = QLabel('Selecciona un punto en el mapa o introduce los datos a mano.', self.point_group)
        self.point_status.setWordWrap(True)
        self.point_status.setStyleSheet('color: #506575;')
        points.addWidget(self.point_status, 1, 0, 1, 5)
        root.addWidget(self.point_group)

        self.input_group = QGroupBox('Datos de entrada', self)
        self.input_group.setStyleSheet('QGroupBox, QLabel { color: #000000; }')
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
            edit.setFixedHeight(max(23, edit.fontMetrics().height() + 6))
            edit.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            edit.setTextMargins(3, 0, 2, 0)
            if key in ('area', 'intensity', 'c', 'kt'):
                font = QFont(edit.font())
                font.setBold(True)
                edit.setFont(font)
            label.setBuddy(edit)
            self.fields[key], self.labels[key] = edit, label
            if key == 'pd':
                from .hidromet_controller import make_hidromet_button
                source = QHBoxLayout()
                source.setSpacing(3)
                source.addWidget(label, 1)
                self.hidromet_button = make_hidromet_button(self.input_group)
                self.hidromet_button.setObjectName('HidroCAUMAXManualHidromet')
                self.hidromet_button.setToolTip(
                    'Importar cuantiles de un archivo .hidromet o volver a la precipitación del CEDEX.')
                self.hidromet_button.clicked.connect(self._choose_hidromet)
                source.addWidget(self.hidromet_button)
                grid.addLayout(source, row, 0)
            else:
                grid.addWidget(label, row, 0)
            grid.addWidget(edit, row, 1)
            edit.textChanged.connect(lambda text, k=key: self._edited(k, text))
        self.pd_link = install_precipitation_link(self.labels['pd'], self.fields['pd'])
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
        self.close_button.setAutoDefault(False)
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
        if key == 'ccc':
            self._show_climate_override()
        self.recalculate()
        # A cleared field may immediately recover a computed or sampled value.
        # Let the next keystroke replace it instead of appending to it.
        edit = self.fields[key]
        if not text.strip() and edit.text() and edit.hasFocus():
            edit.selectAll()

    def _series_changed(self):
        # A pasted series or newly available CEDEX anchor also updates an
        # active custom period when its Pd has not been explicitly supplied.
        if self.result is not None and self.result.period not in PERIODS and 'pd' not in self.overrides:
            self.recalculate()

    def _choose_hidromet(self):
        from .hidromet_controller import choose_hidromet
        try:
            period = period_number(self.period_combo.currentText())
            state = choose_hidromet(self, period, self.series.hidromet_state)
            if state is None:
                return
            self._set_hidromet(state)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, 'HidroMET', str(error))
            return
        # A confirmed selection replaces the active override only.
        self._apply_table_rainfall(None)

    def _set_hidromet(self, state):
        self.series.set_hidromet(state)
        self.pd_link.set_source('HidroMET' if self.series.hidromet_pd else 'CEDEX')

    def recalculate(self):
        if self._disposed:
            return
        scenario, horizon = self.climate_combo.itemData(self._scenario_index)
        self.series.set_location(self.point, scenario, horizon, self.dem_path)
        try:
            period = period_number(self.period_combo.currentText())
        except ValueError:
            period = None
        if period in PERIODS and 'pd' in self.sampled:
            self.series.sampled_pd[int(period)] = self.sampled['pd']
        # A saved original is still valid for this point and T, even when
        # switching periods offline or waiting for the current raster read.
        original = self.sampled.get('pd', self.series.cedex().get(period))
        self.series.current_pd = original
        imported = self.series.imported_rainfall(period)
        estimate = imported if imported is not None else self.series.interpolated_rainfall(period)
        pd = original if estimate is None else estimate
        sampled = self.sampled if pd is None else dict(self.sampled, pd=pd)
        result = calculate_manual(self.overrides, sampled, self.period_combo.currentText())
        if estimate is not None and 'pd' not in self.overrides:
            result.origins['pd'] = 'hidromet' if imported is not None else 'calculated'
        self.series.set_rainfall(period, result.values['pd'] if result.origins['pd'] == 'manual' else None)
        self.result = result
        for key, edit in self.fields.items():
            origin = result.origins[key]
            error = result.errors.get(key)
            if origin != 'manual':
                with QSignalBlocker(edit):
                    edit.setText(_display(result.values[key]))
            # Editing a derived value makes it a manual override; clearing it
            # restores the calculation. Raster inputs are replaced at a new point.
            # Keep the basic Po and point inputs highlighted through edits.
            background = _INPUT_BACKGROUNDS.get(key, '#ffffff')
            border = '#b42318' if error else '#a6b0b7'
            marker = f'border: 1px solid {border}; border-radius: 2px;'
            if origin == 'manual' and not error:
                marker += ' border-left: 3px solid #197047;'
            style = f'QLineEdit {{ background-color: {background}; color: #000000; {marker} }}'
            if edit.styleSheet() != style:
                edit.setStyleSheet(style)
            tips = []
            if key in FORMULAS:
                tips.append(FORMULAS[key])
            if key == 'pd' and origin == 'calculated':
                tips.append('Interpolación en ln(T) con las precipitaciones externas disponibles.')
            if origin == 'manual':
                tips.append('Valor introducido por el usuario. Bórralo para recuperar el cálculo automático.')
            elif origin == 'hidromet':
                station = escape(self.series.hidromet_state['package']['station']['name'])
                tips.append(f'HidroMET · {station} · T = {period:g} años. Puedes sustituir la Pd a mano.')
            elif origin == 'raster':
                tips.append(self.sample_notes.get(key, 'Valor obtenido en el punto de estudio.'))
            elif origin == 'calculated':
                tips.append('Calculado automáticamente. Puedes sustituirlo por un valor manual.')
            if key in self.sample_errors and origin not in ('manual', 'hidromet'):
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
            self.status.setText('Introduce el área y Po. Para Tc puedes indicar su valor o la longitud y las dos cotas.')
            self.status.setStyleSheet('color: #506575;')
        else:
            self.status.setText('La marca verde indica un valor manual. Bórralo para recuperar el cálculo.')
            self.status.setStyleSheet('color: #176b32;')

        if self._storm is not None and not sip.isdeleted(self._storm):
            self._refresh_analysis()

    def _refresh_analysis(self):
        scenario, horizon = self.climate_combo.itemData(self._scenario_index)
        self._storm.update_result(self.result, point=self.point, scenario=scenario,
                                  horizon=horizon, dem_path=self.dem_path)

    def _ensure_analysis(self):
        from .rational_manual_storm import ManualStormDialog
        if self._storm is None or sip.isdeleted(self._storm):
            self._storm = ManualStormDialog(self.owner, iface=self.iface, series=self.series)
            self._storm.save_project_button.clicked.connect(self.save_application)
            self._storm.active_rainfall_edited.connect(self._apply_table_rainfall)
        self._refresh_analysis()

    def open_storm(self):
        """Open or raise the five-page manual analysis from the IC-5.2 button."""
        if self._disposed:
            return
        self._ensure_analysis()
        if self._storm.isMinimized():
            self._storm.showNormal()
        self._storm.show()
        self._storm.raise_()
        self._storm.activateWindow()

    def _set_table_rainfall(self, value):
        if value is None:
            self.overrides.pop('pd', None)
        else:
            self.overrides['pd'] = str(value).replace('.', ',')
        with QSignalBlocker(self.fields['pd']):
            self.fields['pd'].setText(self.overrides.get('pd', ''))

    def _apply_table_rainfall(self, value):
        self._set_table_rainfall(value)
        self.recalculate()

    def _period_changed(self, *_):
        try:
            period = period_number(self.period_combo.currentText())
        except ValueError:
            period = None
        if period != self.result.period:
            self._set_table_rainfall(self.series.edits.get(('pd', period)))
        # I1/Id and βm are independent of T. Explicit edits remain authoritative.
        self._queue_point_refresh(('pd', 'ft', 'ccc'))

    def _show_climate_override(self):
        # The combo must never say "Sin cambio climático" while a manually
        # entered positive or negative rate is being applied.
        combo = self.climate_combo
        with QSignalBlocker(combo):
            manual = combo.findText('Ccc manual')
            if 'ccc' in self.overrides:
                if manual < 0:
                    combo.addItem('Ccc manual')
                combo.setCurrentIndex(combo.count() - 1)
            elif manual >= 0:
                combo.setCurrentIndex(self._scenario_index)
                combo.removeItem(manual)

    def _climate_changed(self, index):
        self._scenario_index = index
        self.overrides.pop('ccc', None)
        self._show_climate_override()
        self._queue_point_refresh(('ccc',))

    def _invalidate_point_inputs(self, keys, *, new_point=False):
        for key in keys:
            if new_point:
                self.overrides.pop(key, None)
            self.sampled.pop(key, None)
            self.sample_notes.pop(key, None)
            self.sample_errors.pop(key, None)
        if new_point:
            self._show_climate_override()
        if self._scenario_index == 0:
            self.sampled['ccc'] = 0.
            self.sample_notes['ccc'] = 'Sin cambio climático'
        self.recalculate()

    def _queue_point_refresh(self, keys):
        if self._disposed:
            return
        self._invalidate_point_inputs(keys)
        if self.point is None:
            return
        self._refresh_keys.update(keys)
        if self._scenario_index == 0:
            self._refresh_keys.discard('ccc')
        if not self._refresh_keys:
            self._refresh_timer.stop()
            self._point_summary()
            return
        self.point_status.setText('Consultando los datos del círculo de estudio…')
        self._refresh_timer.start()

    def _refresh_point_inputs(self):
        keys = set(self._refresh_keys)
        self._refresh_keys.clear()
        if self._disposed or self.point is None or not keys:
            return
        self._sample_point(keys)

    def _sample_point(self, keys):
        scenario, horizon = self.climate_combo.itemData(self._scenario_index)
        try:
            period = period_number(self.period_combo.currentText())
        except ValueError:
            period = None
        requested = set(keys)
        if scenario is None:
            requested.discard('ccc')
        zonal = requested.intersection(('pd', 'ccc', 'torrentiality'))
        regional = requested.intersection(('beta', 'ft'))
        for source, args, selection, kw in (
            (query_zone, (self.geometry, self.crs, period, scenario, horizon), zonal,
             dict(project=self.project, dem_path=self.dem_path,
                  rainfall_means=self.series.sampled_pd)),
            (query_correctors, (self.point, period), regional, {}),
        ):
            if not selection:
                continue
            try:
                values, notes, errors = source(*args, keys=selection, **kw)
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError, QgsCsException) as error:
                self.sample_errors.update({k: str(error) for k in selection})
                continue
            self.sampled.update(values)
            self.sample_notes.update(notes)
            self.sample_errors.update(errors)
        self._point_summary()
        self.recalculate()

    def _point_summary(self):
        names = {'pd': 'Pd', 'ccc': 'Ccc', 'torrentiality': 'I1/Id', 'beta': 'βm', 'ft': 'FT'}
        labels = [names[k] for k in ('pd', 'torrentiality', 'ccc')
                  if k in self.sampled and (k != 'ccc' or self._scenario_index)]
        text = 'Media del círculo para ' + ', '.join(labels) if labels else 'Círculo de estudio de 500 m'
        regional = [names[k] for k in ('beta', 'ft') if k in self.sampled]
        if regional:
            text += ' · ' + ' y '.join(regional) + ' de la región del punto'
        missing = [names[k] for k in POINT_FIELDS if k in self.sample_errors]
        if missing:
            text += ' · Sin datos de ' + ', '.join(missing)
        if any('Cobertura parcial' in note for note in self.sample_notes.values()):
            text += ' · Cobertura parcial'
        if 'extensión espacial' in self.sample_notes.get('ccc', ''):
            text += ' · Ccc estimada'
        if self._layer_warning:
            text += ' · ' + self._layer_warning
        self.point_status.setText(text)
        self.point_status.setToolTip('\n'.join(
            [self.sample_notes[k] for k in POINT_FIELDS if k in self.sample_notes]
            + [names[k] + ' · ' + self.sample_errors[k] for k in POINT_FIELDS if k in self.sample_errors]))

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
        """Write an actual polygon SHP in QGIS's per-session processing folder."""
        self._remove_marker()
        fields = QgsFields()
        for name in ('X_UTM', 'Y_UTM', 'RADIO_M'):
            fields.append(QgsField(name, QVariant.Double, len=20, prec=8))
        path = QgsProcessingUtils.generateTempFilename('HidroCAUMAX_estudio_500m.shp')
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = 'ESRI Shapefile'
        options.fileEncoding = 'UTF-8'
        writer = QgsVectorFileWriter.create(path, fields, QgsWkbTypes.Polygon, self.crs,
                                            self.project.transformContext(), options)
        if writer.hasError() != QgsVectorFileWriter.NoError:
            raise RuntimeError(writer.errorMessage())
        feature = QgsFeature(fields)
        feature.setAttributes([self.point.x(), self.point.y(), STUDY_RADIUS_M])
        feature.setGeometry(self.geometry)
        if not writer.addFeature(feature):
            raise RuntimeError(writer.lastError())
        del writer  # Close the files before opening the layer through OGR.
        layer = QgsVectorLayer(path, POINT_LAYER_NAME, 'ogr')
        if not layer.isValid() or layer.featureCount() != 1:
            raise RuntimeError('No se pudo cargar el polígono de estudio.')
        symbol = QgsFillSymbol.createSimple({
            'color': '0,0,0,0', 'style': 'no', 'outline_color': '255,0,0,255',
            'outline_width': '0.65', 'outline_style': 'solid', 'joinstyle': 'round',
        })
        layer.renderer().setSymbol(symbol)
        layer.setCustomProperty(POINT_OWNER, True)
        # The active layer may belong to a hidden CAUMAX group. Always draw
        # the study outline above the relief without moving existing layers.
        register_layer(self.project, layer, False)
        self.point_layer_id = layer.id()
        root = self.project.layerTreeRoot()
        root.insertLayer(0, layer)
        if root.hasCustomLayerOrder():
            root.setCustomLayerOrder([layer] + [item for item in root.customLayerOrder()
                                                if item.id() != layer.id()])

    def select_point(self, point, crs=None):
        """Use the unsnapped click for the polygon and regional correction factors."""
        if self._disposed:
            return
        self._refresh_timer.stop()
        self._refresh_keys.clear()
        transformed = QgsPointXY(point)
        if crs is not None and crs != self.crs:
            transformed = QgsCoordinateTransform(crs, self.crs, self.project).transform(transformed)
        if not all(math.isfinite(value) for value in (transformed.x(), transformed.y())):
            raise ValueError('Las coordenadas no son válidas.')
        same_point = self.point is not None and self.point == transformed
        self._set_study_point(transformed)
        self._invalidate_point_inputs(POINT_FIELDS, new_point=not same_point)
        self._sample_point(POINT_FIELDS)

    def _set_study_point(self, transformed):
        """Recreate the visible circle without necessarily sampling new values."""
        self.geometry = study_polygon(transformed)
        self.point = transformed
        texts = tuple(f'{value:.8f}'.rstrip('0').rstrip('.').replace('.', ',')
                      for value in (transformed.x(), transformed.y()))
        for field, text in zip((self.x, self.y), texts):
            with QSignalBlocker(field):
                field.setText(text)
        self._coordinate_text = texts
        self._layer_warning = ''
        try:
            self._draw_marker()
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            self._layer_warning = 'No se pudo mostrar el polígono. ' + str(error)

    def _coordinates_committed(self):
        if self._disposed:
            return
        texts = (self.x.text(), self.y.text())
        if texts == self._coordinate_text:
            return
        try:
            self.select_point(QgsPointXY(number(texts[0]), number(texts[1])), self.crs)
        except (ValueError, RuntimeError, TypeError, QgsCsException) as error:
            self.point = self.geometry = None
            self._coordinate_text = None
            self._remove_marker()
            self._refresh_timer.stop()
            self._refresh_keys.clear()
            self._invalidate_point_inputs(POINT_FIELDS, new_point=True)
            self.point_status.setText('Coordenadas incompletas o no válidas; consulta puntual no disponible.')
            self.point_status.setToolTip(str(error))
            self.recalculate()

    def save_application(self, *_):
        """Save the same editable manual application from either window."""
        if self._disposed:
            return
        from .consultation_paths import application_directory, CONSULTATION_FILTER, project_filename
        from .rational_manual_session import manual_document
        from .portable_project import save_manual
        title = 'Guardar APLICACIÓN'
        parent = self._storm if self._storm and self._storm.isActiveWindow() else self
        try:
            x, y = self.x.text().strip(), self.y.text().strip()
            if x or y:
                if not x or not y:
                    raise ValueError('Completa las dos coordenadas o deja ambas en blanco.')
                self._coordinates_committed()
                if self.point is None:
                    raise ValueError('Comprueba las coordenadas del punto de estudio.')
            self._refresh_timer.stop()
            self._refresh_point_inputs()
            document = manual_document(self)
            name = 'IC-5.2 Método Racional Manual'
            if self.point is not None:
                name += f'_X{round(self.point.x())}_Y{round(self.point.y())}'
            suggested = application_directory() / (name + '.hidrocuenca')
            path, _ = QFileDialog.getSaveFileName(parent, title, str(suggested), CONSULTATION_FILTER)
            if not path:
                return
            if project_filename(path) != path:
                path = project_filename(path)
                if Path(path).exists() and QMessageBox.question(
                        parent, title, f'Ya existe el archivo:\n{path}\n¿Quieres sustituirlo?',
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
            target = save_manual(self, path, document)
            self.status.setText('Aplicación manual guardada.')
            self.status.setToolTip(str(target))
            if parent is self._storm:
                parent.series_status.setText(self.status.text())
                parent.series_status.setToolTip(str(target))
            return target
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            QMessageBox.warning(parent, title, str(error))

    def restore_application(self, data):
        """Rebuild the form from a validated manual document without re-sampling."""
        self._refresh_timer.stop()
        self._refresh_keys.clear()
        self._dispose_analysis()
        with QSignalBlocker(self.period_combo), QSignalBlocker(self.climate_combo):
            self.period_combo.setCurrentText(data['period'])
            climate = (data['scenario'], data['horizon'])
            self._scenario_index = next(i for i in range(self.climate_combo.count())
                                        if self.climate_combo.itemData(i) == climate)
            self.climate_combo.setCurrentIndex(self._scenario_index)
        self.overrides = dict(data['overrides'])
        self.sampled = dict(data['sampled'])
        self.sample_notes = {key: 'Valor recuperado de la aplicación manual.' for key in self.sampled}
        self.sample_errors = {}
        self._show_climate_override()
        for key, value in self.overrides.items():
            with QSignalBlocker(self.fields[key]):
                self.fields[key].setText(value)
        self._layer_warning = ''
        if data['point_25830'] is not None:
            self._set_study_point(QgsPointXY(*data['point_25830']))
            self.sample_errors = {key: 'Sin dato en la aplicación guardada.'
                                  for key in POINT_FIELDS if key not in self.sampled}
            self._point_summary()
        else:
            self._remove_marker()
            self.point = self.geometry = self._coordinate_text = None
            self.x.clear()
            self.y.clear()
            self.point_status.setText('Selecciona un punto en el mapa o introduce los datos a mano.')
            self.point_status.setToolTip('')
        self.series.deleteLater()
        self.series = ManualSeries(self)
        self.series.changed.connect(self._series_changed)
        self.series.set_location(self.point, *climate, self.dem_path)
        self._set_hidromet(data.get('hidromet'))
        self.series.sampled_pd.update({int(t): pd for t, pd in data.get('pd_cedex', {}).items()})
        self.series.edits = {(key, t): value for key, t, value in data['series_edits']}
        active = period_number(data['period'])
        if 'pd' not in self.overrides and ('pd', active) in self.series.edits:
            self._set_table_rainfall(self.series.edits['pd', active])
        self.recalculate()
        if data['storm_controls'] is not None:
            self._ensure_analysis()
            self._storm.storm_blocks_widget.restore(data['storm_controls'])

    def start_pick(self, *_):
        if self._disposed or self._picking:
            return
        canvas = self.iface.mapCanvas()
        self._previous_tool = canvas.mapTool()
        self._tool = _ManualPointTool(canvas)
        self._tool.canvasClicked.connect(self._clicked)
        self._tool.deactivated.connect(self._picker_deactivated)
        self._picking = True
        canvas.setMapTool(self._tool)
        self.visibility.begin_pick(canvas)
        self.owner.showMinimized()

    def _finish_pick(self, *, restore_dialog=True):
        if not self._picking:
            return
        self._picking = False
        tool, previous = self._tool, self._previous_tool
        self._tool = self._previous_tool = None
        try:
            canvas = self.iface.mapCanvas()
            self.visibility.end_pick(canvas)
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

    def detach_pinned_analysis(self):
        """Transfer this live form and its series to its visible IC-5.2 window."""
        storm = self._storm
        if (storm is None or sip.isdeleted(storm) or not storm.isVisible()
                or not storm.pin_button.isChecked()):
            return None
        self._finish_pick(restore_dialog=False)
        self.visibility.restore()
        # Reparent before Qt deletes the native dialog's children. Keep this
        # form hidden for edits, recalculation and saving precisely this study.
        state = storm.windowState()
        bounds = storm.normalGeometry() if storm.isMaximized() or storm.isMinimized() else storm.geometry()
        storm.setParent(self.iface.mainWindow(), storm.windowFlags())
        self.hide()
        self.setParent(storm)
        self.owner = storm
        storm.finished.connect(self.dispose)
        if bounds.isValid():
            storm.setGeometry(bounds)
        storm.setWindowState(state)
        storm.show()
        return storm

    def _dispose_analysis(self):
        if self._storm is not None and not sip.isdeleted(self._storm):
            self._storm.dispose()
            self._storm.deleteLater()
        self._storm = None

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self._refresh_timer.stop()
        self._dispose_analysis()
        self._finish_pick(restore_dialog=False)
        self._remove_marker()
        self.visibility.restore()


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
        panel.visibility.activate()
        self.button.setText('Modo automático')
        self.button.setStyleSheet(NORMAL_STYLE)
        self.button.setToolTip('Volver a la cuenca y al cálculo georreferenciado anteriores.')
        dialog.setWindowTitle('Método racional · Cálculo Manual')
        panel.show()
        root.invalidate()
        root.activate()

    def deactivate(self, *, destroying=False, keep_pinned=False):
        panel = self.panel
        if panel is None:
            return
        self.panel = None
        pinned = None
        if not sip.isdeleted(panel):
            if keep_pinned:
                pinned = panel.detach_pinned_analysis()
            if pinned is None:
                panel.dispose()
        if destroying or sip.isdeleted(self.dialog):
            return pinned
        dialog = self.dialog
        dialog.setProperty(MANUAL_PROPERTY, False)
        if pinned is None and not sip.isdeleted(panel):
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
        self.button.setStyleSheet(MANUAL_STYLE)
        self.button.setToolTip('Aplicar el Método racional sin delimitar una cuenca; punto opcional.')
        dialog.setWindowTitle(self._title)
        dialog.layout().invalidate()
        dialog.layout().activate()
        dialog.resize(self._size)
        return pinned
