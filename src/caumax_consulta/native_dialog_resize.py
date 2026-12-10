"""Preserve native rational geometry; keep the other CAUMAX forms adjustable."""

from weakref import WeakSet

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QApplication, QBoxLayout, QDialog, QFrame, QGridLayout, QLayout, QPushButton,
    QScrollArea, QSizePolicy, QStyle, QStyleOptionButton,
)


_NATIVE_DIALOGS = {
    ('maxflowdialog', 'MaxFlowDialog'),
    ('interpolatedmaxflowdialog', 'InterpolatedMaxFlowDialog'),
    ('rationalmethoddialog', 'RationalMethodDialog'),
    ('layers', 'LayersDialog'),
}
_MAXIMUM_WIDGET_SIZE = 16777215
_COMPACT_HEIGHT = '_hidrocaumax_original_button_height'
SNZI_FOOTER_HEIGHT = '_hidrocaumax_snzi_footer_height'
_NATIVE_RATIONAL_LAYOUT = '_hidrocaumax_native_rational_layout'


def _is_native_dialog(widget):
    if not isinstance(widget, QDialog):
        return False
    for cls in type(widget).__mro__:
        package, _, module = cls.__module__.rpartition('.')
        if (package.rsplit('.', 1)[-1].lower() == 'caumax'
                and (module, cls.__name__) in _NATIVE_DIALOGS):
            return True
    return False


def _is_rational_dialog(widget):
    return any(cls.__name__ == 'RationalMethodDialog'
               and cls.__module__.endswith('.rationalmethoddialog')
               for cls in type(widget).__mro__)


def _available_geometry(dialog):
    screen = dialog.screen() or QApplication.primaryScreen()
    return screen.availableGeometry() if screen is not None else QRect()


class _NativeVariablesScroll(QScrollArea):
    """Keep the original grid intact while allowing a shorter native window."""
    def minimumSizeHint(self):
        return QSize(240, 100)

    def sizeHint(self):
        content = self.widget()
        return content.sizeHint() if content is not None else super().sizeHint()


class NativeRationalLayout(QObject):
    """Open compact and resize from eight edges without changing native signals.

Only presentation widths/positions change; the native fields and calculator
remain authoritative, including when a user resizes or closes this form.
"""
    def __init__(self, dialog, original_size, *, original_minimum=None,
                 preserve_initial_size=False):
        super().__init__(dialog)
        self.dialog = dialog
        self.original_size = QSize(original_size)
        self._preserve_initial_size = preserve_initial_size
        self._limits = (QSize(original_minimum) if original_minimum is not None else dialog.minimumSize(),
                        dialog.maximumSize())
        self._size_grip = dialog.isSizeGripEnabled()
        self._root_constraint = dialog.layout().sizeConstraint() if dialog.layout() is not None else None
        self._initial_applied = False
        self._disposed = self._queued = self._fitting = False
        self._rainfall = None
        self._variables = None
        self._scroll = None
        self._root_margins = None
        self._root_spacing = None
        self._flow_controls = []
        self._compact_active = None
        self._gea_row = None
        from .rational_dialog_sections import install_compact_rational_sections
        self.sections = install_compact_rational_sections(dialog)
        label = getattr(dialog, 'labelRainfall', None)
        grid = label.parentWidget().layout() if label is not None else None
        if isinstance(grid, QGridLayout):
            index = grid.indexOf(label)
            if index >= 0:
                position = grid.getItemPosition(index)
                alignment = grid.itemAt(index).alignment()
                self._rainfall = (grid, label, position, alignment)
                row, column, rows, columns = position
                if column == 0 and columns == 1:
                    grid.removeWidget(label)
                    grid.addWidget(label, row, column, rows, 2, alignment)
        # Mover únicamente los dos controles que no caben junto a sus
        # entradas cuando el ancho se reduce. Conservar su ubicación nativa.
        for name, compact_position in (
                ('chkOrdinaryMaxFlood', (1, 0, 1, 3)),
                ('btnGetPoint', (1, 0, 1, 5))):
            widget = getattr(dialog, name, None)
            grid = widget.parentWidget().layout() if widget is not None else None
            if isinstance(grid, QGridLayout):
                index = grid.indexOf(widget)
                if index >= 0:
                    self._flow_controls.append((
                        grid, widget, grid.getItemPosition(index),
                        grid.itemAt(index).alignment(), compact_position))
        root = dialog.layout()
        group = getattr(dialog, 'groupBox_5', None)
        if root is not None:
            root.setSizeConstraint(QLayout.SetDefaultConstraint)
            margins = root.contentsMargins()
            self._root_margins = (margins.left(), margins.top(), margins.right(), margins.bottom())
            self._root_spacing = root.spacing()
            root.setContentsMargins(6, 6, 6, 6)
            root.setSpacing(min(3, max(0, root.spacing())))
        if isinstance(root, QBoxLayout) and group is not None and root.indexOf(group) >= 0:
            index = root.indexOf(group)
            item = root.itemAt(index)
            self._variables = (group, index, root.stretch(index), item.alignment(), group.maximumHeight())
            root.removeWidget(group)
            scroll = _NativeVariablesScroll(dialog)
            scroll.setObjectName('HidroCAUMAXNativeVariablesScroll')
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setAlignment(Qt.AlignLeft | Qt.AlignTop)
            scroll.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            scroll.setMinimumHeight(100)
            scroll.setWidget(group)
            root.insertWidget(index, scroll, 1)
            self._scroll = scroll
        dialog.setSizeGripEnabled(False)
        dialog.setMaximumSize(_MAXIMUM_WIDGET_SIZE, _MAXIMUM_WIDGET_SIZE)
        dialog.setMinimumSize(0, 0)
        from .dialog_edge_resize import install_dialog_edge_resize
        # Los ocho tiradores transparentes no cubren campos ni botones.
        self.edges = install_dialog_edge_resize(dialog, margin=6, corners_only=False)
        dialog.installEventFilter(self)

    def _arrange_compact_controls(self, compact):
        if compact == self._compact_active:
            return
        for grid, widget, original, alignment, narrow in self._flow_controls:
            if sip.isdeleted(widget):
                continue
            grid.removeWidget(widget)
            grid.addWidget(widget, *(narrow if compact else original),
                           Qt.AlignLeft if compact else alignment)
            grid.invalidate()
        self._compact_active = compact

    def _arrange_gea(self, width):
        frame = self.dialog.findChild(QFrame, 'HidroCAUMAXRationalActionFrame')
        row = frame.layout() if frame is not None else None
        if (not isinstance(row, QBoxLayout) or row.count() < 4
                or row.itemAt(2).spacerItem() is None):
            return
        if self._gea_row is None:
            # La banda puede nacer ya apilada para evitar que Qt ensanche
            # automáticamente el diálogo; su orientación amplia es horizontal.
            self._gea_row = (row, QBoxLayout.LeftToRight, 1)
        required = sum(row.itemAt(index).sizeHint().width()
                       for index in (0, 1, 3)) + 3 * row.spacing() + 16
        narrow = width < required
        direction = QBoxLayout.TopToBottom if narrow else self._gea_row[1]
        if row.direction() != direction:
            row.setDirection(direction)
        row.setStretch(2, 0 if narrow else self._gea_row[2])
        row.invalidate()

    def fit(self):
        self._queued = False
        if self._disposed or self._fitting or sip.isdeleted(self.dialog):
            return
        self._fitting = True
        try:
            dialog = self.dialog
            layout = dialog.layout()
            if layout is None:
                return
            # Preparamos primero la distribución compacta: medir la versión
            # ancha daría un mínimo que impediría alcanzar aproximadamente
            # el 70 % del ancho inicial.
            width = (self.original_size.width() if self._preserve_initial_size
                     else max(390, round(self.original_size.width() * .70)))
            if self._initial_applied:
                width = dialog.width()
            self._arrange_compact_controls(width < 560)
            self._arrange_gea(width)
            if self._variables is not None:
                # El exceso de altura debe desaparecer; con ventanas pequeñas
                # las variables se desplazan, pero Resultado queda accesible.
                group = self._variables[0]
                group.setMaximumHeight(group.minimumSizeHint().height())
            layout.invalidate()
            layout.activate()
            if not self._initial_applied:
                minimum = layout.minimumSize()
                natural_height = layout.sizeHint().height()
                if self._variables is not None:
                    # Sustituir solo el mínimo del área desplazable por la
                    # altura real de la tabla, sin dejar una franja vacía.
                    natural_height = (minimum.height() - self._scroll.minimumHeight()
                                      + self._variables[0].minimumSizeHint().height())
                target = (self.original_size.expandedTo(minimum)
                          if self._preserve_initial_size else
                          QSize(max(width, minimum.width()),
                                max(minimum.height(), min(self.original_size.height(), natural_height))))
                available = _available_geometry(dialog)
                if available.isValid():
                    frame = dialog.frameGeometry().size() - dialog.size()
                    usable = QSize(max(1, available.width() - max(0, frame.width())),
                                   max(1, available.height() - max(0, frame.height())))
                    target = target.boundedTo(usable).expandedTo(minimum)
                dialog.resize(target)
                if available.isValid():
                    frame = dialog.frameGeometry()
                    x = min(max(frame.left(), available.left()),
                            max(available.left(), available.right() - frame.width() + 1))
                    y = min(max(frame.top(), available.top()),
                            max(available.top(), available.bottom() - frame.height() + 1))
                    dialog.move(x, y)
                self._initial_applied = True
            self.edges.layout_updated()
        finally:
            self._fitting = False

    def eventFilter(self, watched, event):
        if (not self._disposed and not self._fitting and not self._queued
                and event.type() in (QEvent.Show, QEvent.Resize, QEvent.LayoutRequest,
                                     QEvent.FontChange, QEvent.StyleChange)):
            self._queued = True
            QTimer.singleShot(0, self.fit)
        return False

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        dialog = self.dialog
        if sip.isdeleted(dialog):
            return
        dialog.removeEventFilter(self)
        self.edges.dispose()
        self._arrange_compact_controls(False)
        if self._gea_row is not None:
            row, direction, stretch = self._gea_row
            if not sip.isdeleted(row):
                row.setDirection(direction)
                row.setStretch(2, stretch)
        if self._variables is not None:
            group, index, stretch, alignment, maximum = self._variables
            self._scroll.takeWidget()
            dialog.layout().removeWidget(self._scroll)
            self._scroll.setParent(None)
            self._scroll.deleteLater()
            group.setParent(dialog)
            group.setMaximumHeight(maximum)
            dialog.layout().insertWidget(index, group, stretch, alignment)
            group.show()
        self.sections.dispose()
        if self._rainfall is not None:
            grid, label, position, alignment = self._rainfall
            if not sip.isdeleted(label):
                grid.removeWidget(label)
                grid.addWidget(label, *position, alignment)
        if self._root_margins is not None:
            dialog.layout().setContentsMargins(*self._root_margins)
        if self._root_spacing is not None:
            dialog.layout().setSpacing(self._root_spacing)
        if self._root_constraint is not None:
            dialog.layout().setSizeConstraint(self._root_constraint)
        dialog.setMaximumSize(self._limits[1])
        dialog.setMinimumSize(self._limits[0])
        dialog.setSizeGripEnabled(self._size_grip)
        dialog.resize(self.original_size)
        if getattr(dialog, _NATIVE_RATIONAL_LAYOUT, None) is self:
            setattr(dialog, _NATIVE_RATIONAL_LAYOUT, None)


def keep_rational_dialog_native(dialog):
    """Retire the optional responsive overlay and keep CAUMAX's original form."""
    original_size = dialog.size()
    original_minimum = None
    preserve_initial_size = False
    from .rational_export import (BUTTON_NAME, EXPORT_OWNER_PROPERTY,
                                  EXPORT_SIZE_SNAPSHOT_PROPERTY)
    export = dialog.findChild(QPushButton, BUTTON_NAME)
    if export is not None and export.property(EXPORT_OWNER_PROPERTY):
        snapshot = export.property(EXPORT_SIZE_SNAPSHOT_PROPERTY)
        if (isinstance(snapshot, (list, tuple)) and len(snapshot) in (4, 8)
                and all(isinstance(value, int) and 0 < value <= _MAXIMUM_WIDGET_SIZE
                        for value in snapshot[:4])):
            # Si el usuario ya cambió la geometría entre los dos puentes,
            # mantenerla: el 70 % es solo un tamaño inicial predeterminado.
            preserve_initial_size = original_size != QSize(snapshot[2], snapshot[3])
        # Consume only our exporter's one-time geometry record. If the user
        # has resized since that temporary insertion, their size takes priority.
        export.setProperty(EXPORT_SIZE_SNAPSHOT_PROPERTY, None)
        if (isinstance(snapshot, (list, tuple)) and len(snapshot) in (4, 8)
                and all(isinstance(value, int) and 0 < value <= _MAXIMUM_WIDGET_SIZE
                        for value in snapshot[:4])
                and original_size == QSize(snapshot[2], snapshot[3])):
            original_size = QSize(snapshot[0], snapshot[1])
            if (len(snapshot) == 8
                    and all(isinstance(value, int) and 0 <= value <= _MAXIMUM_WIDGET_SIZE
                            for value in snapshot[4:])
                    and dialog.minimumSize() == QSize(snapshot[6], snapshot[7])):
                # Qt's automatic footer minimum must not reintroduce the
                # temporary growth when the native layout is restored later.
                original_minimum = QSize(snapshot[4], snapshot[5])
    controller = getattr(dialog, _NATIVE_RATIONAL_LAYOUT, None)
    if controller is not None and not controller._disposed:
        controller.fit()
        return controller
    responsive = getattr(dialog, '_hidrocaumax_rational_layout', None)
    if responsive is not None:
        original_size = QSize(responsive._initial_size)
        responsive.dispose()
    edges = getattr(dialog, '_hidrocaumax_edge_resize', None)
    if edges is not None:
        edges.dispose()
    controller = NativeRationalLayout(
        dialog, original_size, original_minimum=original_minimum,
        preserve_initial_size=preserve_initial_size)
    setattr(dialog, _NATIVE_RATIONAL_LAYOUT, controller)
    controller.fit()
    return controller


def _compact_button(button):
    if button.property(_COMPACT_HEIGHT) is not None or button.property(SNZI_FOOTER_HEIGHT):
        return
    hint = button.sizeHint()
    option = QStyleOptionButton()
    option.initFrom(button)
    if button.autoDefault():
        option.features |= QStyleOptionButton.AutoDefaultButton
    if button.isDefault():
        option.features |= QStyleOptionButton.DefaultButton
    if button.menu() is not None:
        option.features |= QStyleOptionButton.HasMenu
    option.rect = QRect(QPoint(), hint)
    contents = button.style().subElementRect(QStyle.SE_PushButtonContents, option, button)
    text = button.text()
    text_height = button.fontMetrics().size(Qt.TextShowMnemonic, text).height() if text else 0
    icon_height = button.iconSize().height() if not button.icon().isNull() else 0
    padding = max(2, hint.height() - contents.height())
    height = min(hint.height(), max(text_height, icon_height) + padding)
    if height <= 0 or height >= button.maximumHeight():
        return
    button.setProperty(_COMPACT_HEIGHT, [button.minimumHeight(), button.maximumHeight()])
    if button.minimumHeight() > height:
        button.setMinimumHeight(height)
    button.setMaximumHeight(height)


def make_native_dialog_resizable(dialog):
    """Use the native window frame, with the layout determining the minimum."""
    previous_size = dialog.size()
    layout = dialog.layout()
    for button in dialog.findChildren(QPushButton):
        if button.window() is dialog:
            _compact_button(button)

    if _is_rational_dialog(dialog):
        keep_rational_dialog_native(dialog)
        return

    if layout is not None and layout.sizeConstraint() in (
            QLayout.SetFixedSize, QLayout.SetMaximumSize, QLayout.SetMinAndMaxSize):
        layout.setSizeConstraint(QLayout.SetDefaultConstraint)
    dialog.setMaximumSize(_MAXIMUM_WIDGET_SIZE, _MAXIMUM_WIDGET_SIZE)
    dialog.setMinimumSize(0, 0)
    if layout is not None:
        layout.invalidate()
        layout.activate()

    fixed_flags = Qt.MSWindowsFixedSizeDialogHint | Qt.FramelessWindowHint
    if dialog.windowFlags() & fixed_flags:
        visible = dialog.isVisible()
        position = dialog.pos()
        dialog.setWindowFlags(dialog.windowFlags() & ~fixed_flags)
        dialog.move(position)
        if visible:
            dialog.show()
    dialog.resize(previous_size)


class NativeDialogResize(QObject):
    """Apply the same presentation to the four forms opened by CAUMAX itself."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = False
        self._windows = WeakSet()

    def _prepare(self, dialog):
        self._windows.add(dialog)
        make_native_dialog_resizable(dialog)

    def start(self):
        if self._running:
            return
        app = QApplication.instance()
        if app is None:
            return
        self._running = True
        app.installEventFilter(self)
        for widget in app.topLevelWidgets():
            if widget.isVisible() and _is_native_dialog(widget):
                self._prepare(widget)

    def stop(self):
        if not self._running:
            return
        self._running = False
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        for dialog in self._windows:
            if sip.isdeleted(dialog):
                continue
            responsive = getattr(dialog, '_hidrocaumax_rational_layout', None)
            if responsive is not None:
                responsive.dispose()
            original = getattr(dialog, _NATIVE_RATIONAL_LAYOUT, None)
            if original is not None:
                original.dispose()
            for button in dialog.findChildren(QPushButton):
                saved = button.property(_COMPACT_HEIGHT)
                if saved is not None:
                    minimum, maximum = saved
                    button.setMaximumHeight(maximum)
                    button.setMinimumHeight(minimum)
                    button.setProperty(_COMPACT_HEIGHT, None)
        self._windows.clear()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show:
            if _is_native_dialog(watched):
                self._prepare(watched)
            elif isinstance(watched, QPushButton) and _is_native_dialog(watched.window()):
                _compact_button(watched)
        return False
