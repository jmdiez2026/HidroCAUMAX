"""Compact the native rational form without replacing its controls or signals."""

import math
from pathlib import Path

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, QSize, Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import (QBoxLayout, QCheckBox, QComboBox, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QStyle, QStyleOptionGroupBox, QToolButton)


_ATTRIBUTE = '_hidrocaumax_rational_sections'
RIVER_TOGGLE_NAME = 'HidroCAUMAXRiverSearchToggle'

# Texto exclusivo del Método racional; los controles originales no se sustituyen.
_CONTROL_TEXTS = {
    'groupBox_2': 'Periodo de retorno (entre 2 y 500; desplegable o manual)',
    'chkOrdinaryMaxFlood': 'Máxima Crecida Ordinaria (MCO)',
    'labelCorrectedRainfall': 'Precipitación corregida Pd-T · FRA · Ccc (mm)',
    'label_12': 'Factor Reductor Área (FRA)',
    'label_19': 'Umbral de Escorrentía Po (mm)',
    'label_20': 'Coeficiente corrector Po por Región (𝛽𝑚)',
    'label_11': 'Coeficiente corrector de Po por Periodo de Retorno (FT)',
    'label_21': "Umbral de Escorrentía Corregido Po' (mm)",
}
_VARIABLE_FIELDS = (
    'txtClimateChangeCcc', 'txtArea', 'txtConcentrationTime', 'txtDistance', 'txtHighest',
    'txtLowest', 'txtRainfall', 'txtRainfallCorrection', 'txtCorrectedRainfall',
    'txtIntensityFactor', 'txtI1Id', 'txtIntensity', 'txtCFactor',
    'txtUniformity', 'txtP0', 'txtP0Corrector',
    'txtP0CorrectorReturnPeriod', 'txtCorrectedP0',
)


class RationalCompactSections(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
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
        self._packed_rows = []
        self._point_style = None
        self._climate_grid_items = None
        self._climate_controls = None
        self.river_toggle = None
        self._rename_controls()
        self._fold_rivers()
        self._compact_variables()
        self._insert_climate_row()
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
        label = QLabel('Tasa de Cambio por Cambio Climático (Ccc)', reference.parentWidget())
        label.setObjectName('labelClimateChangeCcc')
        field = QLineEdit('1,00', reference.parentWidget())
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
        setattr(self.dialog, 'txtClimateChangeCcc', field)
        self._climate_grid_items = (grid, after, row_settings)
        self._climate_controls = (label, field)
        grid.invalidate()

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
                                         label.maximumWidth(), label.sizePolicy(), label.alignment()))
            label.setWordWrap(False)
            label.setMinimumWidth(0)
            label.setMaximumWidth(16777215)
            label.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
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
        for label, *_ in self._label_geometry:
            if sip.isdeleted(label):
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
                width = max(width, label.fontMetrics().horizontalAdvance(
                    'Precipitación Pd-T (mm) [CEDEX] Serie histórica HidroMet ESP ') + icon_width + 6)
            if label.minimumWidth() != width:
                label.setMinimumWidth(width)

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
        coordinates = [getattr(self.dialog, name, None) for name in ('txtX', 'txtY')]
        if all(isinstance(field, QLineEdit) for field in coordinates):
            width = max(self._line_width(field, '9999999,99999999') for field in coordinates)
            for field in coordinates:
                self._remember_size(field)
                field.setFixedWidth(width)
        button = getattr(self.dialog, 'btnGetPoint', None)
        if isinstance(button, QPushButton):
            self._point_style = (button, button.styleSheet(), button.icon(), button.iconSize())
            button.setStyleSheet(
                'QPushButton { background-color: #148329; color: white; border: 1px solid #09691D;'
                ' border-radius: 3px; padding: 2px 6px; }'
                'QPushButton:hover { background-color: #107522; }'
                'QPushButton:pressed { background-color: #0B611B; }'
                'QPushButton:disabled { background-color: #DCE7DE; color: #788D7C; }')
            button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / 'seleccionar_mapa_mira.svg')))
            button.setIconSize(QSize(15, 15))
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
            button.setFixedSize(compact_width if button in (calc, report, close) else width, height)
        for widget in grid_widgets:
            grid.removeWidget(widget)
        for widget in footer_widgets:
            footer.removeWidget(widget)
        rows = []
        for row, widgets in enumerate(((calc, flow_label, flow, period_label, period),
                                       (graph, info, report, close))):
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
            button, style, icon, size = self._point_style
            if not sip.isdeleted(button):
                button.setStyleSheet(style)
                button.setIcon(icon)
                button.setIconSize(size)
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
        for field, minimum, maximum, policy in self._field_geometry:
            if not sip.isdeleted(field):
                field.setMinimumWidth(0)
                field.setMaximumWidth(maximum)
                field.setMinimumWidth(minimum)
                field.setSizePolicy(policy)
        for label, wrap, minimum, maximum, policy, alignment in self._label_geometry:
            if not sip.isdeleted(label):
                label.setMinimumWidth(0)
                label.setMaximumWidth(maximum)
                label.setMinimumWidth(minimum)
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
