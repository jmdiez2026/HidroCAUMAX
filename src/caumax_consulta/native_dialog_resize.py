"""Keep the original CAUMAX forms adjustable without replacing their controls."""

from weakref import WeakSet

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, QPoint, QRect, Qt
from qgis.PyQt.QtWidgets import QApplication, QDialog, QLayout, QPushButton, QStyle, QStyleOptionButton


_NATIVE_DIALOGS = {
    ('maxflowdialog', 'MaxFlowDialog'),
    ('interpolatedmaxflowdialog', 'InterpolatedMaxFlowDialog'),
    ('rationalmethoddialog', 'RationalMethodDialog'),
    ('layers', 'LayersDialog'),
}
_MAXIMUM_WIDGET_SIZE = 16777215
_COMPACT_HEIGHT = '_hidrocaumax_original_button_height'
SNZI_FOOTER_HEIGHT = '_hidrocaumax_snzi_footer_height'


def _is_native_dialog(widget):
    if not isinstance(widget, QDialog):
        return False
    for cls in type(widget).__mro__:
        package, _, module = cls.__module__.rpartition('.')
        if (package.rsplit('.', 1)[-1].lower() == 'caumax'
                and (module, cls.__name__) in _NATIVE_DIALOGS):
            return True
    return False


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
    if any(cls.__name__ == 'RationalMethodDialog'
           and cls.__module__.endswith('.rationalmethoddialog')
           for cls in type(dialog).__mro__):
        from .rational_dialog_layout import make_rational_dialog_responsive
        make_rational_dialog_responsive(dialog)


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
