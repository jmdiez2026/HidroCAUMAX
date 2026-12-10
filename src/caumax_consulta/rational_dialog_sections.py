"""Compact the native rational form without replacing its controls or signals."""

import math

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt
from qgis.PyQt.QtWidgets import (QBoxLayout, QCheckBox, QGridLayout, QGroupBox,
                               QLabel, QLineEdit, QPushButton, QSizePolicy, QToolButton)


_ATTRIBUTE = '_hidrocaumax_rational_sections'
RIVER_TOGGLE_NAME = 'HidroCAUMAXRiverSearchToggle'

# Texto exclusivo del Método racional; los controles originales no se sustituyen.
_CONTROL_TEXTS = {
    'groupBox_2': 'Periodo de retorno (entre 2 y 500; desplegable o manual)',
    'chkOrdinaryMaxFlood': 'Máxima Crecida Ordinaria (MCO)',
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
        self._footer_heights = []
        self._climate_grid_items = None
        self._climate_controls = None
        self.river_toggle = None
        self._rename_controls()
        self._fold_rivers()
        self._compact_variables()
        self._insert_climate_row()
        self._compact_variable_columns()
        self._enlarge_footer()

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
        field.setAlignment(Qt.AlignRight)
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

    def _compact_variable_columns(self):
        """Constrain presentation columns; the native grid and values remain."""
        group = getattr(self.dialog, 'groupBox_5', None)
        grid = group.layout() if isinstance(group, QGroupBox) else None
        if not isinstance(grid, QGridLayout):
            return
        self._variable_spacing = (grid, grid.horizontalSpacing())
        grid.setHorizontalSpacing(2)
        for label in group.findChildren(QLabel):
            self._label_geometry.append((label, label.wordWrap(),
                                         label.maximumWidth(), label.sizePolicy()))
            label.setWordWrap(True)
            label.setMaximumWidth(155)
            label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        for name in _VARIABLE_FIELDS:
            field = getattr(self.dialog, name, None)
            if not isinstance(field, QLineEdit):
                continue
            self._field_geometry.append((field, field.minimumWidth(),
                                         field.maximumWidth(), field.sizePolicy()))
            field.setMinimumWidth(0)
            field.setMaximumWidth(90)
            field.setMinimumWidth(82)
            field.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        button = getattr(self.dialog, 'btnRecommendedValues', None)
        if isinstance(button, QPushButton):
            self._recommended = (button, button.minimumWidth(), button.maximumWidth())
            readable = button.fontMetrics().horizontalAdvance(button.text()) + 12
            button.setMinimumWidth(0)
            button.setMaximumWidth(max(135, readable))
        grid.invalidate()

    def _enlarge_footer(self):
        for name in ('btnReport', 'btnCalculate', 'btnClose'):
            button = getattr(self.dialog, name, None)
            if not isinstance(button, QPushButton):
                continue
            self._footer_heights.append((button, button.minimumHeight(),
                                         button.maximumHeight()))
            current = max(button.height(), button.sizeHint().height())
            button.setFixedHeight(max(current + 1, math.ceil(current * 1.10)))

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
        button.setAutoRaise(True)
        button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        font = group.font()
        font.setBold(True)
        button.setFont(font)
        button.toggled.connect(self._set_river_expanded)
        self.river_toggle = button
        group.setTitle('')
        root.insertWidget(index, button, 0, Qt.AlignLeft)
        self._set_river_expanded(False)
        button.show()

    def _set_river_expanded(self, expanded):
        if self._disposed or self._river is None:
            return
        self.river_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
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
        for button, minimum, maximum in self._footer_heights:
            if not sip.isdeleted(button):
                button.setMinimumHeight(minimum)
                button.setMaximumHeight(maximum)
        for field, minimum, maximum, policy in self._field_geometry:
            if not sip.isdeleted(field):
                field.setMinimumWidth(0)
                field.setMaximumWidth(maximum)
                field.setMinimumWidth(minimum)
                field.setSizePolicy(policy)
        for label, wrap, maximum, policy in self._label_geometry:
            if not sip.isdeleted(label):
                label.setWordWrap(wrap)
                label.setMaximumWidth(maximum)
                label.setSizePolicy(policy)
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
