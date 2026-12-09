"""Responsive presentation of CAUMAX's existing rational-method controls.

Keep the native widgets, signals and root layout. Only their arrangement changes;
the native action row and HidroCAUMAX tools stay outside the scrolling form.
"""

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QBoxLayout, QComboBox, QFrame, QGridLayout, QGroupBox, QLabel, QLayout,
    QLineEdit, QScrollArea, QSizePolicy, QStyle, QVBoxLayout, QWidget,
)

from .dialog_edge_resize import install_dialog_edge_resize


_ATTRIBUTE = '_hidrocaumax_rational_layout'
_GROUPS = ('groupBox', 'groupBox_2', 'groupBox_3', 'groupBox_5', 'groupBox_4')
_MAXIMUM = 16777215


class RationalDialogLayout(QObject):
    """One reversible layout owner for a single native rational dialog."""

    def __init__(self, dialog, groups):
        super().__init__(dialog)
        self.dialog = dialog
        self._disposed = False
        self._queued = False
        self._updating = False
        self._fitted = False
        self._initial_size = dialog.size()
        self._limits = (dialog.minimumSize(), dialog.maximumSize())
        self._layouts = []
        self._grids = []
        self._labels = []
        self._combos = []
        self._fields = []
        self._spacers = []
        self._gea_rows = []
        self._gea_frames = []
        self._modes = {}
        self._compact_width = None
        self.root = dialog.layout()
        self._root_constraint = self.root.sizeConstraint()
        self._groups = [(self.root.indexOf(group), group) for group in groups]

        self._save_layout(self.root)
        self.root.setContentsMargins(8, 8, 8, 8)
        self.root.setSpacing(3)
        self.root.setSizeConstraint(QLayout.SetDefaultConstraint)
        dialog.setMinimumSize(0, 0)
        dialog.setMaximumSize(_MAXIMUM, _MAXIMUM)

        for group in groups:
            grid = group.layout()
            self._save_layout(grid)
            positions = []
            for index in range(grid.count()):
                item = grid.itemAt(index)
                positions.append((item, grid.getItemPosition(index), item.alignment()))
            self._grids.append((grid, positions,
                                [grid.columnStretch(i) for i in range(grid.columnCount())],
                                [grid.rowStretch(i) for i in range(grid.rowCount())]))
            grid.setContentsMargins(6, 2, 6, 3)
            grid.setHorizontalSpacing(5)
            grid.setVerticalSpacing(1 if group.objectName() == 'groupBox_5' else 3)
            for label in group.findChildren(QLabel):
                self._labels.append((label, label.wordWrap(), label.sizePolicy(), label.minimumHeight()))
                label.setWordWrap(True)
                label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            for field in group.findChildren(QLineEdit):
                # Decimal-comma editors are children of the native QLineEdit;
                # their presentation belongs to NativeDecimalPresentation.
                if isinstance(field.parentWidget(), QLineEdit):
                    continue
                self._fields.append((field, field.minimumWidth(), field.sizePolicy()))
                minimum = (max(110, field.fontMetrics().horizontalAdvance('0000000,00000000') + 16)
                           if field.objectName() in ('txtX', 'txtY') else 68)
                field.setMinimumWidth(min(field.maximumWidth(), minimum))
                field.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            for combo in group.findChildren(QComboBox):
                self._combos.append((combo, combo.sizeAdjustPolicy(),
                                     combo.minimumContentsLength(), combo.sizePolicy(), combo.minimumWidth()))
                combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                combo.setMinimumContentsLength(8 if combo.objectName() == 'comboRiverName' else 3)
                combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                # Qt can retain a minimumSizeHint from a previously selected
                # long river name. An explicit readable floor releases it.
                combo.setMinimumWidth(combo.fontMetrics().horizontalAdvance('M' * combo.minimumContentsLength()) + 26)

        period = dialog.findChild(QGroupBox, 'groupBox_2')
        self._period_title = (period, period.title(), period.toolTip())
        period.setToolTip(period.title())
        period.setTitle('Periodo de retorno')
        combo = dialog.findChild(QComboBox, 'comboReturnPeriod')
        self._period_tip = (combo, combo.toolTip())
        combo.setToolTip('Selecciona un periodo de retorno o escribe uno entre 2 y 500 años.')

        footer = getattr(dialog, 'horizontalLayout_2', None)
        if footer is not None:
            self._save_layout(footer)
            footer.setSpacing(4)
            for i in range(footer.count()):
                spacer = footer.itemAt(i).spacerItem()
                if spacer is not None:
                    self._spacers.append((spacer, spacer.sizeHint(), spacer.sizePolicy()))
                    spacer.changeSize(0, 0, QSizePolicy.Fixed, QSizePolicy.Minimum)

        self.scroll = QScrollArea(dialog)
        self.scroll.setObjectName('HidroCAUMAXRationalFormScroll')
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.scroll.setMinimumHeight(100)
        self.body = QWidget()
        self.body.setObjectName('HidroCAUMAXRationalFormBody')
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(3)
        body_layout.setAlignment(Qt.AlignTop)
        for _, group in self._groups:
            self.root.removeWidget(group)
            body_layout.addWidget(group)
        self.scroll.setWidget(self.body)
        self.root.insertWidget(min(index for index, _ in self._groups), self.scroll, 1)

        variables = dialog.findChild(QGroupBox, 'groupBox_5').layout()
        self._variables = []
        for row in range(1, variables.rowCount()):
            label_item = variables.itemAtPosition(row, 0)
            value_item = variables.itemAtPosition(row, 2)
            if (label_item is not None and value_item is not None
                    and isinstance(label_item.widget(), QLabel)
                    and isinstance(value_item.widget(), QLineEdit)):
                self._variables.append((label_item.widget(), value_item.widget()))
        self._variable_grid = variables
        self._edges = install_dialog_edge_resize(dialog, margin=6)
        dialog.installEventFilter(self)
        self.scroll.viewport().installEventFilter(self)
        self.refresh()

    def _save_layout(self, layout):
        margins = layout.getContentsMargins()
        spacing = ((layout.horizontalSpacing(), layout.verticalSpacing())
                   if isinstance(layout, QGridLayout) else layout.spacing())
        self._layouts.append((layout, margins, spacing))

    @staticmethod
    def _clear_grid(grid):
        # Keep the original QLayoutItems alive for faithful restoration.
        while grid.count():
            grid.takeAt(0)
        for i in range(grid.columnCount()):
            grid.setColumnStretch(i, 0)
        for i in range(grid.rowCount()):
            grid.setRowStretch(i, 0)

    def _grid(self, group_name, mode):
        if self._modes.get(group_name) == mode:
            return None
        self._modes[group_name] = mode
        grid = self.dialog.findChild(QGroupBox, group_name).layout()
        self._clear_grid(grid)
        return grid

    def _widget(self, name):
        return self.dialog.findChild(QWidget, name)

    def _place(self, grid, name, row, column, row_span=1, column_span=1, alignment=Qt.Alignment()):
        widget = self._widget(name)
        if widget is not None:
            grid.addWidget(widget, row, column, row_span, column_span, alignment)

    def refresh(self):
        self._queued = False
        if self._disposed or self._updating or sip.isdeleted(self.dialog):
            return
        self._updating = True
        try:
            # Use actual viewport width after scrollbar changes, including DPI.
            measuring = self._compact_width is None
            width = 1 if measuring else max(1, min(self.scroll.viewport().width(), self.dialog.width() - 16) - 14)
            period_width = sum(self._widget(name).sizeHint().width() for name in
                               ('label_18', 'comboReturnPeriod', 'chkOrdinaryMaxFlood')) + 15
            grid = self._grid('groupBox_2', width >= period_width)
            if grid is not None:
                self._place(grid, 'label_18', 0, 0)
                self._place(grid, 'comboReturnPeriod', 0, 1)
                self._place(grid, 'chkOrdinaryMaxFlood', 0 if width >= period_width else 1,
                            2 if width >= period_width else 0,
                            column_span=1 if width >= period_width else 2)
                grid.setColumnStretch(1, 1)

            coordinate_width = sum(max(self._widget(name).minimumWidth(),
                                       self._widget(name).minimumSizeHint().width())
                                   for name in ('label_3', 'txtX', 'label_4', 'txtY', 'btnGetPoint')) + 24
            pair_width = coordinate_width - self._widget('btnGetPoint').minimumSizeHint().width() - 5
            coordinate_mode = 2 if width >= coordinate_width else (1 if width >= pair_width else 0)
            grid = self._grid('groupBox_3', coordinate_mode)
            if grid is not None:
                self._place(grid, 'label_3', 0, 0)
                self._place(grid, 'txtX', 0, 1)
                self._place(grid, 'label_4', 0 if coordinate_mode else 1, 2 if coordinate_mode else 0)
                self._place(grid, 'txtY', 0 if coordinate_mode else 1, 3 if coordinate_mode else 1)
                self._place(grid, 'btnGetPoint', 0 if coordinate_mode == 2 else (1 if coordinate_mode else 2),
                            4 if coordinate_mode == 2 else 0,
                            column_span=1 if coordinate_mode == 2 else (4 if coordinate_mode else 2))
                grid.setColumnStretch(1, 1)
                if coordinate_mode:
                    grid.setColumnStretch(3, 1)

            # One readable label/value column in compact windows; two at wide
            # sizes reduce height without shrinking the user's font.
            two_columns = width >= max(680, 2 * self.dialog.fontMetrics().horizontalAdvance('Coeficiente corrector') + 250)
            grid = self._grid('groupBox_5', two_columns)
            if grid is not None:
                entries = []
                for label, field in self._variables:
                    entries.append((label, field))
                    if field.objectName() == 'txtP0Corrector':
                        entries.append((None, self._widget('btnRecommendedValues')))
                rows = (len(entries) + 1) // 2 if two_columns else len(entries)
                self._place(grid, 'btnCalculateParameters', 0, 0, column_span=4 if two_columns else 2)
                for index, (label, field) in enumerate(entries):
                    column = 2 * (index // rows) if two_columns else 0
                    row = 1 + index % rows
                    if label is None:
                        grid.addWidget(field, row, column, 1, 2, Qt.AlignRight)
                    else:
                        grid.addWidget(label, row, column)
                        grid.addWidget(field, row, column + 1)
                grid.setColumnStretch(0, 1)
                if two_columns:
                    grid.setColumnStretch(2, 1)

            result_width = sum(self._widget(name).sizeHint().width() for name in
                               ('btnFrequencyLaw', 'btnFitInfo')) + 8
            result_mode = 2 if width >= 620 else (1 if width >= result_width else 0)
            grid = self._grid('groupBox_4', result_mode)
            if grid is not None:
                if result_mode == 2:
                    for column, names in ((0, ('label_5', 'txtResultFlow', 'btnFrequencyLaw')),
                                          (2, ('label_6', 'txtResultReturnPeriod', 'btnFitInfo'))):
                        self._place(grid, names[0], 0, column)
                        self._place(grid, names[1], 0, column + 1)
                        self._place(grid, names[2], 1, column, column_span=2)
                        grid.setColumnStretch(column + 1, 1)
                else:
                    for index, names in enumerate((('label_5', 'txtResultFlow', 'btnFrequencyLaw'),
                                                   ('label_6', 'txtResultReturnPeriod', 'btnFitInfo'))):
                        column = index if result_mode else 0
                        start = 0 if result_mode else 3 * index
                        for row, name in enumerate(names):
                            self._place(grid, name, start + row, column)
                        grid.setColumnStretch(column, 1)

            frame = self.dialog.findChild(QFrame, 'HidroCAUMAXRationalActionFrame')
            if frame is not None:
                row = frame.findChild(QBoxLayout, 'HidroCAUMAXPrimaryActions')
                if row is not None:
                    if not any(saved[0] is row for saved in self._gea_rows):
                        self._gea_rows.append((row, row.direction()))
                    buttons = [row.itemAt(i).widget() for i in range(row.count())
                               if row.itemAt(i).widget() is not None]
                    if not any(saved[0] is frame for saved in self._gea_frames):
                        self._gea_frames.append((frame, frame.minimumWidth()))
                    if isinstance(frame.layout(), QBoxLayout):
                        frame.setMinimumWidth(0)
                        if row.direction() != QBoxLayout.LeftToRight:
                            row.setDirection(QBoxLayout.LeftToRight)
                    else:
                        logo = frame.findChild(QLabel, 'HidroCAUMAXSharedGEALogo')
                        logo_width = logo.sizeHint().width() if logo is not None else 0
                        needed = logo_width + sum(button.sizeHint().width() for button in buttons)
                        needed += max(0, len(buttons) - 1) * row.spacing() + 24
                        frame.setMinimumWidth(logo_width + max((button.sizeHint().width()
                                                              for button in buttons), default=0) + 24)
                        direction = (QBoxLayout.LeftToRight if self.dialog.width() - 16 >= needed
                                     else QBoxLayout.TopToBottom)
                        if row.direction() != direction:
                            row.setDirection(direction)
                    # Propagate the new footer height synchronously before
                    # settling a drag against the opposite window edge.
                    ancestor = frame
                    while ancestor is not self.dialog and ancestor is not None:
                        if ancestor.layout() is not None:
                            ancestor.layout().invalidate()
                            ancestor.layout().activate()
                        ancestor.updateGeometry()
                        ancestor = ancestor.parentWidget()
            for _, group in self._groups:
                group.layout().activate()
                group.updateGeometry()
            # Qt can compress a wrapped label to the line-edit row height at
            # larger fonts. Reserve its actual wrapped height at this width.
            for label, _wrap, _policy, original_minimum in self._labels:
                if label.width() > 0:
                    height = max(original_minimum, label.heightForWidth(label.width()))
                    if height >= 0 and label.minimumHeight() != height:
                        label.setMinimumHeight(height)
            self.body.layout().invalidate()
            self.body.layout().activate()
            if measuring:
                self._compact_width = self.body.minimumSizeHint().width()
                # Reserve the vertical scrollbar even while it is hidden.
                # Derive the hard floor from the compact form, not the current
                # two-column layout, so all eight edges can also shrink it.
                self.scroll.setMinimumWidth(self._compact_width +
                    self.scroll.style().pixelMetric(QStyle.PM_ScrollBarExtent))
                self._queued = True
                QTimer.singleShot(0, self.refresh)
            self.root.invalidate()
            self.root.activate()
            self._edges.layout_updated()
        finally:
            self._updating = False

    def fit_initial_size(self):
        """Fit once on attachment; never undo a later resize or map selection."""
        if self._disposed or self._fitted:
            return
        self._fitted = True
        self.refresh()
        width = self.dialog.width()
        fixed_height = self.root.minimumSize().height() - self.scroll.minimumHeight()
        body_height = self.body.layout().totalHeightForWidth(max(1, width - 32))
        if body_height < 0:
            body_height = self.body.minimumSizeHint().height()
        height = body_height + fixed_height + 4
        screen = self.dialog.screen()
        if screen is not None:
            height = min(height, max(300, screen.availableGeometry().height() - 80))
        self.dialog.resize(width, max(300, min(self._initial_size.height(), height)))

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._compact_width = None
        if event.type() in (QEvent.Resize, QEvent.Show, QEvent.LayoutRequest,
                            QEvent.ChildAdded, QEvent.FontChange, QEvent.StyleChange):
            if not self._queued and not self._disposed and not self._updating:
                self._queued = True
                QTimer.singleShot(0, self.refresh)
        return False

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        if sip.isdeleted(self.dialog):
            return
        self.dialog.removeEventFilter(self)
        self.scroll.viewport().removeEventFilter(self)
        self._edges.dispose()
        for row, direction in self._gea_rows:
            if not sip.isdeleted(row):
                row.setDirection(direction)
        for frame, minimum in self._gea_frames:
            if not sip.isdeleted(frame):
                frame.setMinimumWidth(minimum)
        for grid, positions, columns, rows in self._grids:
            self._clear_grid(grid)
            for item, position, alignment in positions:
                grid.addItem(item, *position, alignment)
            for i, stretch in enumerate(columns):
                grid.setColumnStretch(i, stretch)
            for i, stretch in enumerate(rows):
                grid.setRowStretch(i, stretch)
        for label, wrap, policy, minimum_height in self._labels:
            label.setWordWrap(wrap)
            label.setSizePolicy(policy)
            label.setMinimumHeight(minimum_height)
        for field, minimum, policy in self._fields:
            field.setMinimumWidth(minimum)
            field.setSizePolicy(policy)
        for combo, adjust, length, policy, minimum in self._combos:
            combo.setSizeAdjustPolicy(adjust)
            combo.setMinimumContentsLength(length)
            combo.setSizePolicy(policy)
            combo.setMinimumWidth(minimum)
        group, title, tip = self._period_title
        group.setTitle(title)
        group.setToolTip(tip)
        combo, tip = self._period_tip
        combo.setToolTip(tip)
        for spacer, hint, policy in self._spacers:
            spacer.changeSize(hint.width(), hint.height(), policy.horizontalPolicy(), policy.verticalPolicy())
        self.root.removeWidget(self.scroll)
        for index, group in self._groups:
            self.body.layout().removeWidget(group)
            self.root.insertWidget(index, group)
        self.scroll.takeWidget()
        self.body.deleteLater()
        self.scroll.hide()
        self.scroll.setParent(None)
        self.scroll.deleteLater()
        for layout, margins, spacing in reversed(self._layouts):
            layout.setContentsMargins(*margins)
            if isinstance(spacing, tuple):
                layout.setHorizontalSpacing(spacing[0])
                layout.setVerticalSpacing(spacing[1])
            else:
                layout.setSpacing(spacing)
        self.root.setSizeConstraint(self._root_constraint)
        self.dialog.setMaximumSize(self._limits[1])
        self.dialog.setMinimumSize(self._limits[0])
        setattr(self.dialog, _ATTRIBUTE, None)
        self.root.invalidate()
        self.root.activate()
        self.deleteLater()


def make_rational_dialog_responsive(dialog):
    """Adapt a supported form once; leave partial/foreign forms untouched."""
    controller = getattr(dialog, _ATTRIBUTE, None)
    if controller is not None and not controller._disposed:
        return controller
    groups = [dialog.findChild(QGroupBox, name) for name in _GROUPS]
    if (not isinstance(dialog.layout(), QVBoxLayout)
            or any(group is None or not isinstance(group.layout(), QGridLayout) for group in groups)
            or any(dialog.layout().indexOf(group) < 0 for group in groups)):
        return None
    controller = RationalDialogLayout(dialog, groups)
    setattr(dialog, _ATTRIBUTE, controller)
    return controller
