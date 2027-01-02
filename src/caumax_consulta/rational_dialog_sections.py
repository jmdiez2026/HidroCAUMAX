"""Compact the native rational form without replacing its controls or signals."""

import math
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QStyle, QStyleOptionGroupBox, QToolButton)

from .native_point_selector import POINT_SELECTOR_STYLE, restore_point_selector, style_point_selector
from .rational_precipitation_link import RAINFALL_LABEL
from .rational_storm_inputs import calculation_rainfall_mm


_ATTRIBUTE = '_hidrocaumax_rational_sections'
RIVER_TOGGLE_NAME = 'HidroCAUMAXRiverSearchToggle'

# Captions also used when restoring a saved result before the layout is applied.
VARIABLE_CAPTIONS = {
    'label_2': 'Área: A (km2)',
    'labelCorrectedRainfall': 'Precipitación corregida: Pd-T · FRA · [1+(Ccc/100)] (mm)',
    'label_7': 'Tiempo de concentración: Tc (h)',
    'label_12': 'Factor Reductor Área: FRA (adim.)',
    'label_19': 'Umbral de Escorrentía: Po (mm)',
    'label_13': 'Intensidad diaria: Id-T (mm/h)',
    'label_20': 'Coeficiente corrector Po por Región: βm (adim.)',
    'label_11': 'Coeficiente corrector Po por Periodo de Retorno: FT (adim.)',
    'label_21': "Umbral de Escorrentía Corregido: Po' (mm)",
    'labelIntensity': 'Intensidad de cálculo: I_Tc-T (mm/h)',
    'labelCFactor': 'Coeficiente de escorrentía: C (adim.)',
    'label_17': 'Coeficiente de uniformidad: Kt (adim.)',
}
_CONTROL_TEXTS = {
    'groupBox_2': 'Periodo de retorno (entre 2 y 500; desplegable o manual)',
    'chkOrdinaryMaxFlood': 'Máxima Crecida Ordinaria (MCO)',
    **VARIABLE_CAPTIONS,
}
_VARIABLE_FIELDS = (
    'txtClimateChangeCcc', 'txtComputedRainfall', 'txtArea', 'txtConcentrationTime', 'txtDistance', 'txtHighest',
    'txtLowest', 'txtRainfall', 'txtRainfallCorrection', 'txtCorrectedRainfall',
    'txtIntensityFactor', 'txtI1Id', 'txtIntensity', 'txtCFactor',
    'txtUniformity', 'txtP0', 'txtP0Corrector',
    'txtP0CorrectorReturnPeriod', 'txtCorrectedP0',
)
_WRAPPED_VARIABLE_LABELS = frozenset({
    'labelCorrectedRainfall', 'labelClimateChangeCcc', 'labelComputedRainfall',
    'label_11', 'label_13', 'labelIntensity',
})


_DEFAULT_PERIOD_ATTRIBUTE = '_hidrocaumax_initial_return_period'
DEFAULT_RETURN_PERIOD = '25'


def initialise_return_period(dialog):
    """Set T=25 once on a fresh native rational form; preserve existing studies."""
    combo = getattr(dialog, 'comboReturnPeriod', None)
    if not isinstance(combo, QComboBox) or getattr(dialog, _DEFAULT_PERIOD_ATTRIBUTE, False):
        return
    setattr(dialog, _DEFAULT_PERIOD_ATTRIBUTE, True)
    ordinary = getattr(dialog, 'chkOrdinaryMaxFlood', None)
    if ordinary is not None and ordinary.isChecked():
        return
    # The plugin also attaches to dialogs that were already open when enabled.
    # A calculation or a restored result must never get a different return period.
    if getattr(getattr(dialog, 'basinCalc', None), 'basinCells', None) is not None:
        return
    for name in ('txtArea', 'txtResultFlow'):
        field = getattr(dialog, name, None)
        value = field.text().strip() if field is not None else ''
        if not value:
            continue
        try:
            if float(value.replace(',', '.')) != 0:
                return
        except ValueError:
            return
    if combo.isEditable() and combo.lineEdit().isModified():
        return
    # Use the real native control and its existing signals, not a second value.
    index = combo.findText(DEFAULT_RETURN_PERIOD)
    if index >= 0:
        combo.setCurrentIndex(index)
    elif combo.isEditable():
        combo.setEditText(DEFAULT_RETURN_PERIOD)


class RationalCompactSections(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        initialise_return_period(dialog)
        self._disposed = False
        self._river = None
        self._spacers = []
        self._texts = []
        self._label_geometry = []
        self._field_geometry = []
        self._recommended = None
        self._variable_spacing = None
        self._control_sizes = []
        self._label_spans = []
        self._result = None
        self._interpolation_label = None
        self._consulted_intensity = (False, None)
        self._calculate_style = None
        self._packed_rows = []
        self._coordinates = ()
        self._point_style = None
        self._climate_grid_items = None
        self._climate_controls = None
        self._derived_grid_items = None
        self._derived_controls = None
        self._derived_connections = []
        self._derived_timer = None
        self._caption_timer = QTimer(self)
        self._caption_timer.setSingleShot(True)
        self._caption_timer.timeout.connect(self._fit_wrapped_label_heights)
        self.river_toggle = None
        self._rename_controls()
        self._fold_rivers()
        self._compact_variables()
        self._insert_climate_row()
        self._insert_derived_rainfall_row()
        self._compact_variable_columns()
        self._compact_top_controls()
        self._arrange_results()

    def _rename_controls(self):
        for name, desired in _CONTROL_TEXTS.items():
            widget = getattr(self.dialog, name, None)
            if isinstance(widget, QGroupBox):
                original = widget.title()
                if original != desired:
                    self._texts.append((widget, True, original, desired))
                    widget.setTitle(desired)
            elif isinstance(widget, (QLabel, QCheckBox)):
                original = widget.text()
                if original != desired:
                    self._texts.append((widget, False, original, desired))
                    widget.setText(desired)

    def _insert_climate_row(self):
        """One reversible row after Pd-T; only HidroCAUMAX owns these widgets."""
        reference = getattr(self.dialog, 'txtRainfall', None)
        grid = reference.parentWidget().layout() if reference is not None else None
        if not isinstance(grid, QGridLayout):
            return
        index = grid.indexOf(reference)
        if index < 0:
            return
        after = grid.getItemPosition(index)[0] + 1
        row_settings = [(grid.rowMinimumHeight(row), grid.rowStretch(row))
                        for row in range(after, grid.rowCount())]
        self._shift_rows(grid, after, 1)
        for row, (minimum, stretch) in enumerate(row_settings, after + 1):
            grid.setRowMinimumHeight(row, minimum)
            grid.setRowStretch(row, stretch)
        grid.setRowMinimumHeight(after, 0)
        grid.setRowStretch(after, 0)
        label = QLabel('Tasa de Cambio por Cambio Climático: Ccc (%)', reference.parentWidget())
        label.setObjectName('labelClimateChangeCcc')
        field = QLineEdit('0,00', reference.parentWidget())
        field.setObjectName('txtClimateChangeCcc')
        field.setReadOnly(True)
        field.setAlignment(reference.alignment())
        field.setFont(reference.font())
        field.setTextMargins(5, 0, 3, 0)
        field.setToolTip('Factor adimensional: 1 + cambio porcentual CEDEX / 100. '
                         'Se transfiere exclusivamente desde la alternativa elegida en HidroCAUMAX.')
        field.setAccessibleName('Tasa de cambio por cambio climático Ccc')
        grid.addWidget(label, after, 0)
        grid.addWidget(field, after, 2)
        setattr(self.dialog, 'labelClimateChangeCcc', label)
        setattr(self.dialog, 'txtClimateChangeCcc', field)
        self._climate_grid_items = (grid, after, row_settings)
        self._climate_controls = (label, field)
        grid.invalidate()

    def _insert_derived_rainfall_row(self):
        """Show P_Tc-T as a read-only product of the native I and Tc values."""
        group = getattr(self.dialog, 'groupBox_5', None)
        grid = group.layout() if isinstance(group, QGroupBox) else None
        intensity = getattr(self.dialog, 'txtIntensity', None)
        concentration = getattr(self.dialog, 'txtConcentrationTime', None)
        if (not isinstance(grid, QGridLayout) or intensity is None or concentration is None
                or grid.indexOf(intensity) < 0):
            return
        source_row = grid.getItemPosition(grid.indexOf(intensity))[0]
        row = source_row + 1
        row_settings = [(grid.rowMinimumHeight(index), grid.rowStretch(index))
                        for index in range(row, grid.rowCount())]
        self._shift_rows(grid, row, 1)
        for index, (minimum, stretch) in enumerate(row_settings, row + 1):
            grid.setRowMinimumHeight(index, minimum)
            grid.setRowStretch(index, stretch)
        grid.setRowMinimumHeight(row, 0)
        grid.setRowStretch(row, 0)

        label = QLabel('Precipitación de cálculo: P_Tc-T (mm)', group)
        label.setObjectName('labelComputedRainfall')
        label.setWordWrap(True)
        field = QLineEdit(group)
        field.setObjectName('txtComputedRainfall')
        field.setReadOnly(True)
        field.setFocusPolicy(Qt.NoFocus)
        field.setAlignment(intensity.alignment())
        field.setFont(intensity.font())
        field.setTextMargins(5, 0, 3, 0)
        field.setToolTip('Valor informativo calculado como I_Tc-T [mm/h] × Tc [h]. '
                         'No modifica los datos ni los cálculos nativos de CAUMAX.')
        field.setAccessibleName('Precipitación de cálculo P_Tc-T en milímetros')
        grid.addWidget(label, row, 0)
        grid.addWidget(field, row, 2)
        setattr(self.dialog, 'labelComputedRainfall', label)
        setattr(self.dialog, 'txtComputedRainfall', field)
        self._derived_grid_items = (grid, row, row_settings)
        self._derived_controls = (label, field)
        self._derived_timer = QTimer(self)
        self._derived_timer.setSingleShot(True)
        self._derived_timer.timeout.connect(self.refresh_derived_rainfall)
        for source in (intensity, concentration):
            source.textChanged.connect(self._queue_derived_rainfall)
            self._derived_connections.append((source.textChanged, self._queue_derived_rainfall))
        self.refresh_derived_rainfall()
        grid.invalidate()

    def _queue_derived_rainfall(self, *_unused):
        if (not self._disposed and self._derived_timer is not None
                and not self._derived_timer.isActive()):
            self._derived_timer.start(0)

    def set_consulted_intensity(self, value, *, active):
        current = (active, value)
        if current != self._consulted_intensity:
            self._consulted_intensity = current
            self.refresh_derived_rainfall()

    def refresh_derived_rainfall(self):
        if self._disposed or self._derived_controls is None:
            return
        field = self._derived_controls[1]
        if sip.isdeleted(field):
            return
        intensity = getattr(self.dialog, 'txtIntensity', None)
        concentration = getattr(self.dialog, 'txtConcentrationTime', None)
        active, consulted = self._consulted_intensity
        rate = consulted if active else (intensity.text() if intensity is not None else None)
        value = calculation_rainfall_mm(rate,
                                        concentration.text() if concentration is not None else None)
        field.setText('' if value is None else f'{value:.2f}'.replace('.', ','))

    @staticmethod
    def _shift_rows(grid, first, offset):
        # Do not detach rainfall's own QLayoutItem; the independent native
        # layout controller may replace it when widening its label.
        items = []
        for index in reversed(range(grid.count())):
            row, column, rows, columns = grid.getItemPosition(index)
            if row >= first:
                item = grid.takeAt(index)
                items.append((item, row + offset, column, rows, columns, item.alignment()))
        for item, row, column, rows, columns, alignment in reversed(items):
            grid.addItem(item, row, column, rows, columns, alignment)

    def _remember_size(self, widget):
        self._control_sizes.append((widget, widget.minimumSize(), widget.maximumSize(),
                                    widget.sizePolicy()))

    @staticmethod
    def _line_width(widget, sample):
        return widget.fontMetrics().horizontalAdvance(sample) + 18

    def _fit_coordinates(self):
        for field in self._coordinates:
            # A signed seven-digit UTM value and its two displayed decimals.
            width = self._line_width(field, '-9999999,99')
            if field.minimumWidth() != width or field.maximumWidth() != width:
                field.setFixedWidth(width)

    def _compact_variable_columns(self):
        """One complete caption per row; the original numeric controls stay live."""
        group = getattr(self.dialog, 'groupBox_5', None)
        grid = group.layout() if isinstance(group, QGroupBox) else None
        if not isinstance(grid, QGridLayout):
            return
        self._variable_spacing = (grid, grid.horizontalSpacing())
        grid.setHorizontalSpacing(3)
        recommended = getattr(self.dialog, 'btnRecommendedValues', None)
        recommended_row = (grid.getItemPosition(grid.indexOf(recommended))[0]
                           if recommended is not None and grid.indexOf(recommended) >= 0 else None)
        for label in group.findChildren(QLabel):
            index = grid.indexOf(label)
            if index < 0:
                continue
            position = grid.getItemPosition(index)
            self._label_geometry.append((label, label.wordWrap(), label.minimumWidth(),
                                         label.maximumWidth(), label.sizePolicy(), label.alignment(),
                                         label.minimumHeight()))
            wrap_caption = label.objectName() in _WRAPPED_VARIABLE_LABELS
            label.setWordWrap(wrap_caption)
            label.setMinimumWidth(0)
            label.setMaximumWidth(16777215)
            label.setSizePolicy(QSizePolicy.Ignored if wrap_caption else QSizePolicy.Minimum,
                                QSizePolicy.Preferred if wrap_caption else QSizePolicy.Fixed)
            # Only the regional correction needs its own adjacent button.
            # Other captions use both text columns, including Pd-T and Ccc.
            row, col, rs, cs = position
            if col == 0 and cs == 1 and row != recommended_row:
                alignment = grid.itemAt(index).alignment()
                self._label_spans.append((grid, label, position, alignment))
                grid.removeWidget(label)
                grid.addWidget(label, row, col, rs, 2, alignment)
        fields = [getattr(self.dialog, name, None) for name in _VARIABLE_FIELDS]
        fields = [field for field in fields if isinstance(field, QLineEdit)]
        width = max([64] + [field.fontMetrics().horizontalAdvance('-99999,99') + 12
                           for field in fields])
        for field in fields:
            self._field_geometry.append((field, field.minimumWidth(),
                                         field.maximumWidth(), field.sizePolicy()))
            field.setFixedWidth(width)
            field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        if isinstance(recommended, QPushButton):
            self._recommended = (recommended, recommended.minimumWidth(), recommended.maximumWidth())
            self._remember_size(recommended)
            width = max(recommended.sizeHint().width(),
                        recommended.fontMetrics().horizontalAdvance(recommended.text()) + 12)
            recommended.setFixedSize(round(width * .95), round(recommended.sizeHint().height() * .95))
            label = getattr(self.dialog, 'label_20', None)
            if isinstance(label, QLabel):
                self._pack_row(grid, (label, recommended))
        self.fit_captions()
        grid.invalidate()

    def fit_captions(self):
        """Recheck the live rich label after HidroMet and fonts are installed."""
        self._align_river_title()
        self._fit_coordinates()
        for label, *_ in self._label_geometry:
            if sip.isdeleted(label):
                continue
            if label.objectName() in _WRAPPED_VARIABLE_LABELS:
                if not label.wordWrap():
                    label.setWordWrap(True)
                if label.minimumWidth() != 0:
                    label.setMinimumWidth(0)
                label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
                continue
            if label.objectName() == 'labelRainfall':
                alignment = Qt.AlignLeft | Qt.AlignVCenter
                if label.alignment() != alignment:
                    label.setAlignment(alignment)
            if label.wordWrap():
                label.setWordWrap(False)
            width = label.sizeHint().width()
            if label.objectName() == 'labelRainfall':
                rainfall = getattr(self.dialog, 'txtRainfall', None)
                icon_width = max(24, rainfall.sizeHint().height()) if rainfall is not None else 24
                width = max(width, label.fontMetrics().horizontalAdvance(RAINFALL_LABEL + ' ')
                            + icon_width + 6)
            if label.minimumWidth() != width:
                label.setMinimumWidth(width)
        if not self._disposed:
            self._caption_timer.start(0)

    def _fit_wrapped_label_heights(self):
        """Reserve enough row height for wrapped captions at the live width."""
        if self._disposed or sip.isdeleted(self.dialog):
            return
        group = getattr(self.dialog, 'groupBox_5', None)
        grid = group.layout() if isinstance(group, QGroupBox) else None
        if not isinstance(grid, QGridLayout):
            return
        original_heights = {label: minimum_height
                            for label, _, _, _, _, _, minimum_height in self._label_geometry}
        changed = False
        for label, *_ in self._label_geometry:
            if sip.isdeleted(label) or label.objectName() not in _WRAPPED_VARIABLE_LABELS:
                continue
            nested_in_packed_row = any(owner is grid and line.indexOf(label) >= 0
                                       for owner, line, _ in self._packed_rows)
            if ((grid.indexOf(label) < 0 and not nested_in_packed_row)
                    or label.width() < 40):
                continue
            base_height = original_heights.get(label, 0)
            required_height = label.heightForWidth(label.width())
            minimum_height = max(base_height, required_height)
            if label.minimumHeight() != minimum_height:
                label.setMinimumHeight(minimum_height)
                changed = True
        if changed:
            for owner, line, _ in self._packed_rows:
                if owner is grid:
                    line.invalidate()
            grid.invalidate()
            grid.activate()

    def _align_river_title(self):
        reference = getattr(self.dialog, 'groupBox_2', None)
        if self.river_toggle is None or not isinstance(reference, QGroupBox):
            return
        option = QStyleOptionGroupBox()
        reference.initStyleOption(option)
        inset = max(0, reference.style().subControlRect(
            QStyle.CC_GroupBox, option, QStyle.SC_GroupBoxLabel, reference).left())
        style = f'QToolButton {{ border: 0; padding: 0; padding-left: {inset}px; }}'
        if self.river_toggle.styleSheet() != style:
            self.river_toggle.setStyleSheet(style)

    def _pack_row(self, grid, widgets, *, right=False, last_at_right=False):
        """Keep the native widgets and restore their original grid on unload."""
        if (not isinstance(grid, QGridLayout)
                or any(widget is None or grid.indexOf(widget) < 0 for widget in widgets)):
            return
        positions = [(widget, grid.getItemPosition(grid.indexOf(widget)),
                      grid.itemAt(grid.indexOf(widget)).alignment()) for widget in widgets]
        first_row = min(position[0] for _, position, _ in positions)
        first_col = min(position[1] for _, position, _ in positions)
        last_col = max(position[1] + position[3] for _, position, _ in positions)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(3)
        if right:
            line.addStretch(1)
        for widget in widgets:
            grid.removeWidget(widget)
            if last_at_right and widget is widgets[-1]:
                line.addStretch(1)
            line.addWidget(widget)
        if not right and not last_at_right:
            line.addStretch(1)
        grid.addLayout(line, first_row, first_col, 1, last_col - first_col)
        self._packed_rows.append((grid, line, positions))

    def _compact_top_controls(self):
        combo = getattr(self.dialog, 'comboReturnPeriod', None)
        if isinstance(combo, QComboBox):
            self._remember_size(combo)
            combo.setFixedWidth(max(65, combo.fontMetrics().horizontalAdvance('500') + 38))
        coordinates = tuple(getattr(self.dialog, name, None) for name in ('txtX', 'txtY'))
        if all(isinstance(field, QLineEdit) for field in coordinates):
            self._coordinates = coordinates
            for field in coordinates:
                self._remember_size(field)
            self._fit_coordinates()
        button = getattr(self.dialog, 'btnGetPoint', None)
        if isinstance(button, QPushButton):
            self._point_style = (button, style_point_selector(button))
            self._remember_size(button)
            button.setFixedHeight(round(button.sizeHint().height() * 1.05))
        period_group = getattr(self.dialog, 'groupBox_2', None)
        if isinstance(period_group, QGroupBox):
            labels = period_group.findChildren(QLabel)
            if len(labels) == 1:
                self._pack_row(period_group.layout(),
                               (labels[0], combo, getattr(self.dialog, 'chkOrdinaryMaxFlood', None)))
        point_group = getattr(self.dialog, 'groupBox_3', None)
        if isinstance(point_group, QGroupBox):
            labels = {label.text().strip(): label for label in point_group.findChildren(QLabel)}
            self._pack_row(point_group.layout(),
                           (labels.get('X'), coordinates[0], labels.get('Y'), coordinates[1], button),
                           last_at_right=True)

    def _arrange_results(self):
        """Keep calculation and outputs above the four native action buttons."""
        dialog = self.dialog
        group = getattr(dialog, 'groupBox_4', None)
        grid = group.layout() if isinstance(group, QGroupBox) else None
        footer = getattr(dialog, 'horizontalLayout_2', None)
        names = ('btnCalculate', 'label_5', 'txtResultFlow', 'label_6', 'txtResultReturnPeriod',
                 'btnFrequencyLaw', 'btnFitInfo', 'btnReport', 'btnClose')
        controls = [getattr(dialog, name, None) for name in names]
        if (not isinstance(grid, QGridLayout) or not isinstance(footer, QBoxLayout)
                or any(widget is None for widget in controls)):
            return
        calc, flow_label, flow, period_label, period, graph, info, report, close = controls
        self._calculate_style = calc, calc.styleSheet()
        calc.setStyleSheet(POINT_SELECTOR_STYLE)
        grid_widgets = (flow_label, flow, period_label, period, graph, info)
        footer_widgets = (report, calc, close)
        if (any(grid.indexOf(widget) < 0 for widget in grid_widgets)
                or any(footer.indexOf(widget) < 0 for widget in footer_widgets)):
            return
        grid_positions = [(widget, grid.getItemPosition(grid.indexOf(widget)),
                           grid.itemAt(grid.indexOf(widget)).alignment()) for widget in grid_widgets]
        footer_positions = [(widget, footer.indexOf(widget), footer.stretch(footer.indexOf(widget)),
                             footer.itemAt(footer.indexOf(widget)).alignment()) for widget in footer_widgets]
        spacers = []
        for index in range(footer.count()):
            spacer = footer.itemAt(index).spacerItem()
            if spacer is not None:
                spacers.append((spacer, spacer.sizeHint(), spacer.sizePolicy()))
                spacer.changeSize(0, 0, QSizePolicy.Fixed, QSizePolicy.Fixed)
        # Size only the display; the native values and their precision remain.
        for field, sample in ((flow, '9999,99'), (period, '500')):
            self._remember_size(field)
            field.setFixedWidth(self._line_width(field, sample))
        buttons = (calc, graph, info, report, close)
        height = math.ceil(max(graph.height(), info.height(), graph.sizeHint().height(),
                               info.sizeHint().height()) * 1.10)
        width = max(button.sizeHint().width() for button in buttons)
        height = max(height, max(button.sizeHint().height() for button in buttons))
        for button in buttons:
            self._remember_size(button)
            compact_width = button.fontMetrics().horizontalAdvance(button.text()) + 12
            if button is calc:
                compact_width = round(compact_width * 1.10)
            button.setFixedSize(compact_width if button in (calc, report, close) else width, height)
        for widget in grid_widgets:
            grid.removeWidget(widget)
        for widget in footer_widgets:
            footer.removeWidget(widget)
        note = QLabel(group)
        note.setObjectName('HidroCAUMAXInterpolatedFlowNote')
        note.setStyleSheet('QLabel { color: #176b32; font-weight: bold; }')
        note.setToolTip('Q procede del ajuste nativo de frecuencia de CAUMAX. '
                        'Las variables intermedias interpoladas son estimaciones informativas; '
                        'no se recalcula Q a partir de ellas.')
        note.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        note.setWordWrap(True)
        note.hide()
        grid.addWidget(note, 0, 0, 1, 5)
        self._interpolation_label = note
        rows = []
        for row, widgets in enumerate(((calc, flow_label, flow, period_label, period),
                                       (graph, info, report, close)), start=1):
            line = QHBoxLayout()
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(3)
            for widget in widgets:
                line.addWidget(widget)
            line.addStretch(1)
            grid.addLayout(line, row, 0, 1, 5)
            rows.append(line)
        self._result = (grid, footer, grid_positions, footer_positions, spacers, rows)
        grid.invalidate()
        footer.invalidate()

    def set_interpolated_result(self, period):
        """Mark accepted fitted flows, and remove the note on invalidation."""
        note = self._interpolation_label
        if self._disposed or note is None or sip.isdeleted(note):
            return
        note.setText('' if period is None else
                     f'Caudal interpolado · T = {period:g} años'.replace('.', ','))
        note.setVisible(period is not None)

    def set_result_button_height(self, height):
        """Match the GEA footer after its controls have been attached."""
        if self._disposed or self._result is None:
            return
        for name in ('btnCalculate', 'btnFrequencyLaw', 'btnFitInfo', 'btnReport', 'btnClose'):
            button = getattr(self.dialog, name)
            if button.minimumHeight() != height or button.maximumHeight() != height:
                button.setFixedHeight(height)

    def _restore_results(self):
        if self._result is None:
            return
        grid, footer, grid_positions, footer_positions, spacers, rows = self._result
        if sip.isdeleted(grid) or sip.isdeleted(footer):
            return
        if self._interpolation_label is not None:
            note = self._interpolation_label
            self._interpolation_label = None
            if not sip.isdeleted(note):
                grid.removeWidget(note)
                note.hide()
                note.deleteLater()
        for line in rows:
            while line.count():
                line.takeAt(0)
            grid.removeItem(line)
            line.deleteLater()
        for widget, position, alignment in grid_positions:
            grid.addWidget(widget, *position, alignment)
        for widget, index, stretch, alignment in sorted(footer_positions, key=lambda item: item[1]):
            footer.insertWidget(index, widget, stretch, alignment)
        for spacer, hint, policy in spacers:
            spacer.changeSize(hint.width(), hint.height(), policy.horizontalPolicy(), policy.verticalPolicy())
        grid.invalidate()
        footer.invalidate()

    def _fold_rivers(self):
        group = getattr(self.dialog, 'groupBox', None)
        river = getattr(self.dialog, 'comboRiverName', None)
        root = self.dialog.layout()
        if (not isinstance(group, QGroupBox) or river is None
                or not group.isAncestorOf(river) or not isinstance(root, QBoxLayout)):
            return
        index = root.indexOf(group)
        if index < 0:
            return
        self._river = (group, group.title(), not group.isHidden(), root)
        button = QToolButton(self.dialog)
        button.setObjectName(RIVER_TOGGLE_NAME)
        button.setText('Búsqueda de ríos')
        button.setCheckable(True)
        button.setChecked(False)
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setLayoutDirection(Qt.RightToLeft)
        button.setAutoRaise(True)
        button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        font = group.font()
        font.setBold(True)
        button.setFont(font)
        button.toggled.connect(self._set_river_expanded)
        self.river_toggle = button
        group.setTitle('')
        root.insertWidget(index, button, 0, Qt.AlignLeft | Qt.AlignAbsolute)
        self._set_river_expanded(False)
        button.show()

    def _set_river_expanded(self, expanded):
        if self._disposed or self._river is None:
            return
        # A standard icon follows the RTL placement; QToolButton's arrowType
        # can paint over the text in Qt5 when the button direction is RTL.
        icon = QStyle.SP_ArrowDown if expanded else QStyle.SP_ArrowRight
        self.river_toggle.setIcon(self.river_toggle.style().standardIcon(icon))
        self.river_toggle.setToolTip(
            'Plegar la búsqueda de ríos' if expanded else 'Desplegar Nombre y Zoom')
        self._river[0].setVisible(expanded)

    def _compact_variables(self):
        field = getattr(self.dialog, 'txtCorrectedP0', None)
        if field is None:
            return
        grid = field.parentWidget().layout()
        if not isinstance(grid, QGridLayout):
            return
        field_index = grid.indexOf(field)
        if field_index < 0:
            return
        last_value_row = grid.getItemPosition(field_index)[0]
        for index in range(grid.count()):
            item = grid.itemAt(index)
            spacer = item.spacerItem()
            row = grid.getItemPosition(index)[0]
            if spacer is None or row <= last_value_row:
                continue
            self._spacers.append((grid, spacer, spacer.sizeHint(), spacer.sizePolicy(),
                                  row, grid.rowMinimumHeight(row), grid.rowStretch(row)))
            spacer.changeSize(0, 0, QSizePolicy.Minimum, QSizePolicy.Fixed)
            grid.setRowMinimumHeight(row, 0)
            grid.setRowStretch(row, 0)
        grid.invalidate()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if sip.isdeleted(self.dialog):
            return
        self._restore_results()
        if self._calculate_style is not None:
            button, previous = self._calculate_style
            if not sip.isdeleted(button) and button.styleSheet() == POINT_SELECTOR_STYLE:
                button.setStyleSheet(previous)
        for grid, line, positions in reversed(self._packed_rows):
            if sip.isdeleted(grid):
                continue
            while line.count():
                line.takeAt(0)
            grid.removeItem(line)
            line.deleteLater()
            for widget, position, alignment in positions:
                grid.addWidget(widget, *position, alignment)
        if self._point_style is not None:
            button, previous = self._point_style
            if not sip.isdeleted(button):
                restore_point_selector(button, previous)
        for widget, minimum, maximum, policy in reversed(self._control_sizes):
            if not sip.isdeleted(widget):
                widget.setMinimumSize(0, 0)
                widget.setMaximumSize(maximum)
                widget.setMinimumSize(minimum)
                widget.setSizePolicy(policy)
        for grid, label, position, alignment in self._label_spans:
            if not sip.isdeleted(grid) and not sip.isdeleted(label):
                grid.removeWidget(label)
                grid.addWidget(label, *position, alignment)
        for signal, slot in self._derived_connections:
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self._derived_connections.clear()
        if self._derived_timer is not None:
            self._derived_timer.stop()
            try:
                self._derived_timer.timeout.disconnect(self.refresh_derived_rainfall)
            except (RuntimeError, TypeError):
                pass
        self._caption_timer.stop()
        if self._derived_controls is not None:
            label, field = self._derived_controls
            grid, row, row_settings = self._derived_grid_items
            if not sip.isdeleted(grid):
                for widget in (label, field):
                    grid.removeWidget(widget)
                    widget.setParent(None)
                    widget.deleteLater()
                self._shift_rows(grid, row + 1, -1)
                for index, (minimum, stretch) in enumerate(row_settings, row):
                    grid.setRowMinimumHeight(index, minimum)
                    grid.setRowStretch(index, stretch)
                grid.setRowMinimumHeight(row + len(row_settings), 0)
                grid.setRowStretch(row + len(row_settings), 0)
                grid.invalidate()
            for name in ('labelComputedRainfall', 'txtComputedRainfall'):
                try:
                    delattr(self.dialog, name)
                except AttributeError:
                    pass
        if self._climate_controls is not None:
            label, field = self._climate_controls
            grid, after, row_settings = self._climate_grid_items
            if not sip.isdeleted(grid):
                for widget in (label, field):
                    grid.removeWidget(widget)
                    widget.setParent(None)
                    widget.deleteLater()
                self._shift_rows(grid, after + 1, -1)
                for row, (minimum, stretch) in enumerate(row_settings, after):
                    grid.setRowMinimumHeight(row, minimum)
                    grid.setRowStretch(row, stretch)
                grid.setRowMinimumHeight(after + len(row_settings), 0)
                grid.setRowStretch(after + len(row_settings), 0)
                grid.invalidate()
            try:
                delattr(self.dialog, 'txtClimateChangeCcc')
            except AttributeError:
                pass
            try:
                delattr(self.dialog, 'labelClimateChangeCcc')
            except AttributeError:
                pass
        for field, minimum, maximum, policy in self._field_geometry:
            if not sip.isdeleted(field):
                field.setMinimumWidth(0)
                field.setMaximumWidth(maximum)
                field.setMinimumWidth(minimum)
                field.setSizePolicy(policy)
        for label, wrap, minimum, maximum, policy, alignment, minimum_height in self._label_geometry:
            if not sip.isdeleted(label):
                label.setMinimumWidth(0)
                label.setMaximumWidth(maximum)
                label.setMinimumWidth(minimum)
                label.setMinimumHeight(minimum_height)
                label.setWordWrap(wrap)
                label.setSizePolicy(policy)
                label.setAlignment(alignment)
        if self._recommended is not None:
            button, minimum, maximum = self._recommended
            if not sip.isdeleted(button):
                button.setMinimumWidth(0)
                button.setMaximumWidth(maximum)
                button.setMinimumWidth(minimum)
        if self._variable_spacing is not None:
            grid, spacing = self._variable_spacing
            if not sip.isdeleted(grid):
                grid.setHorizontalSpacing(spacing)
        for widget, is_group, original, desired in reversed(self._texts):
            if not sip.isdeleted(widget):
                if is_group and widget.title() == desired:
                    widget.setTitle(original)
                elif not is_group and widget.text() == desired:
                    widget.setText(original)
        if self._river is not None:
            group, title, visible, root = self._river
            if not sip.isdeleted(group):
                group.setTitle(title)
                group.setVisible(visible)
            if self.river_toggle is not None and not sip.isdeleted(self.river_toggle):
                self.river_toggle.toggled.disconnect(self._set_river_expanded)
                root.removeWidget(self.river_toggle)
                self.river_toggle.hide()
                self.river_toggle.setParent(None)
                self.river_toggle.deleteLater()
        for grid, spacer, hint, policy, row, minimum, stretch in self._spacers:
            if not sip.isdeleted(grid):
                spacer.changeSize(hint.width(), hint.height(),
                                  policy.horizontalPolicy(), policy.verticalPolicy())
                grid.setRowMinimumHeight(row, minimum)
                grid.setRowStretch(row, stretch)
                grid.invalidate()
        self._spacers.clear()
        if getattr(self.dialog, _ATTRIBUTE, None) is self:
            setattr(self.dialog, _ATTRIBUTE, None)


def install_compact_rational_sections(dialog):
    controller = getattr(dialog, _ATTRIBUTE, None)
    if controller is None or controller._disposed:
        controller = RationalCompactSections(dialog)
        setattr(dialog, _ATTRIBUTE, controller)
    return controller
