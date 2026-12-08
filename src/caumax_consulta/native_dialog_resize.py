"""Preserve native rational geometry; keep the other CAUMAX forms adjustable."""

from weakref import WeakSet

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import QApplication, QDialog, QGridLayout, QLayout, QPushButton, QStyle, QStyleOptionButton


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


class NativeRationalLayout(QObject):
    """Keep the original CAUMAX rows and a fixed, naturally fitting size.

Only the long precipitation label uses the adjacent, originally empty cell.
The original fields, calculation/footer layouts and their signals stay intact.
"""
    def __init__(self, dialog, original_size):
        super().__init__(dialog)
        self.dialog = dialog
        self.original_size = QSize(original_size)
        self._limits = (dialog.minimumSize(), dialog.maximumSize())
        self._size_grip = dialog.isSizeGripEnabled()
        self._disposed = self._queued = self._fitting = False
        self._rainfall = None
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
        dialog.setSizeGripEnabled(False)
        dialog.installEventFilter(self)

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
            layout.invalidate()
            layout.activate()
            target = self.original_size.expandedTo(layout.minimumSize())
            height = layout.totalHeightForWidth(target.width())
            if height >= 0:
                target.setHeight(max(target.height(), height))
            # Repeated rich-label/decimal-editor layout events converge on the
            # same intrinsic size; no drag target or responsive reflow exists.
            if dialog.minimumSize() != target or dialog.maximumSize() != target:
                dialog.setFixedSize(target)
        finally:
            self._fitting = False

    def eventFilter(self, watched, event):
        if (not self._disposed and not self._fitting and not self._queued
                and event.type() in (QEvent.Show, QEvent.LayoutRequest,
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
        if self._rainfall is not None:
            grid, label, position, alignment = self._rainfall
            if not sip.isdeleted(label):
                grid.removeWidget(label)
                grid.addWidget(label, *position, alignment)
        dialog.setMaximumSize(self._limits[1])
        dialog.setMinimumSize(self._limits[0])
        dialog.setSizeGripEnabled(self._size_grip)
        dialog.resize(self.original_size)
        if getattr(dialog, _NATIVE_RATIONAL_LAYOUT, None) is self:
            setattr(dialog, _NATIVE_RATIONAL_LAYOUT, None)


def keep_rational_dialog_native(dialog):
    """Retire the optional responsive overlay and keep CAUMAX's original form."""
    controller = getattr(dialog, _NATIVE_RATIONAL_LAYOUT, None)
    if controller is not None and not controller._disposed:
        controller.fit()
        return controller
    original_size = dialog.size()
    responsive = getattr(dialog, '_hidrocaumax_rational_layout', None)
    if responsive is not None:
        original_size = QSize(responsive._initial_size)
        responsive.dispose()
    edges = getattr(dialog, '_hidrocaumax_edge_resize', None)
    if edges is not None:
        edges.dispose()
    controller = NativeRationalLayout(dialog, original_size)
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
