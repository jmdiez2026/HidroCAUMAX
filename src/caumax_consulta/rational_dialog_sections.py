"""Compact the native rational form without replacing its controls or signals."""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt
from qgis.PyQt.QtWidgets import QBoxLayout, QGridLayout, QGroupBox, QSizePolicy, QToolButton


_ATTRIBUTE = '_hidrocaumax_rational_sections'
RIVER_TOGGLE_NAME = 'HidroCAUMAXRiverSearchToggle'


class RationalCompactSections(QObject):
    def __init__(self, dialog):
        super().__init__(dialog)
        self.dialog = dialog
        self._disposed = False
        self._river = None
        self._spacers = []
        self.river_toggle = None
        self._fold_rivers()
        self._compact_variables()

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
