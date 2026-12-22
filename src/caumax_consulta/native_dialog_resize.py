"""Preserve native rational geometry; keep the other CAUMAX forms adjustable."""

from weakref import WeakKeyDictionary, WeakSet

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


def _visible_frame(window):
    """Return screen coordinates in Qt units, excluding Windows' transparent resize border."""
    frame = window.frameGeometry()
    if QApplication.platformName() != 'windows' or not window.isVisible():
        return frame
    import ctypes
    from ctypes import wintypes
    try:
        handle = wintypes.HWND(int(window.winId()))
        client, visible = wintypes.POINT(), wintypes.RECT()
        # Some Qt builds already exclude invisible resize borders. Anchor to
        # the client origin instead of subtracting the borders a second time.
        if (ctypes.windll.user32.ClientToScreen(handle, ctypes.byref(client))
                and ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    handle, 9, ctypes.byref(visible), ctypes.sizeof(visible)) == 0):
            scale = window.devicePixelRatioF()
            offset = QPoint(round((visible.left - client.x) / scale),
                            round((visible.top - client.y) / scale))
            size = QSize(round((visible.right - visible.left) / scale),
                         round((visible.bottom - visible.top) / scale))
            if size.isValid() and not size.isEmpty():
                return QRect(window.mapToGlobal(QPoint()) + offset, size)
    except (AttributeError, OSError):
        pass
    return frame


def _place_consultation(dialog, iface):
    """Align the visible title bar with the top of the canvas and right edge of QGIS."""
    window, canvas = iface.mainWindow(), iface.mapCanvas()
    if not window.isVisible() or not canvas.isVisible():
        return
    corner = QPoint(_visible_frame(window).right(), canvas.mapToGlobal(QPoint()).y())
    screen = QApplication.screenAt(corner) or window.screen() or QApplication.primaryScreen()
    work = screen.availableGeometry()
    frame = _visible_frame(dialog)
    top = max(work.top(), corner.y())
    # Short screens use the rational form's existing scroll area. If the
    # layout cannot shrink enough, move up only as far as necessary.
    height = work.bottom() + 1 - top - (frame.height() - dialog.height())
    if height < dialog.height():
        dialog.resize(dialog.width(), max(1, dialog.minimumHeight(), height))
        frame = _visible_frame(dialog)
    target = QPoint(max(work.left(), min(work.right(), corner.x()) + 1 - frame.width()),
                    max(work.top(), min(top, work.bottom() + 1 - frame.height())))
    dialog.move(dialog.pos() + target - frame.topLeft())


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
        self._initial_target = None
        self._gea_fitted = False
        self._variables = None
        self._scroll = None
        self._root_margins = None
        self._root_spacing = None
        from .rational_dialog_sections import install_compact_rational_sections
        self.sections = install_compact_rational_sections(dialog)
        root = dialog.layout()
        group = getattr(dialog, 'groupBox_5', None)
        if root is not None:
            root.setSizeConstraint(QLayout.SetDefaultConstraint)
            margins = root.contentsMargins()
            self._root_margins = (margins.left(), margins.top(), margins.right(), margins.bottom())
            self._root_spacing = root.spacing()
            root.setContentsMargins(6, 6, 6, 6)
            # Keep the extra outlet controls inside the height of the native form.
            root.setSpacing(min(2, max(0, root.spacing())))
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
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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

    def fit(self, *, finalize_initial=False):
        self._queued = False
        if self._disposed or self._fitting or sip.isdeleted(self.dialog):
            return
        self._fitting = True
        try:
            dialog = self.dialog
            layout = dialog.layout()
            if layout is None:
                return
            if dialog.property('HidroCAUMAX/manual_mode'):
                # The manual page owns its scroll and sizing. Never fit the
                # hidden native variables over the independent manual form.
                layout.invalidate()
                layout.activate()
                self.edges.layout_updated()
                return
            self.sections.fit_captions()
            if self._variables is not None:
                group = self._variables[0]
                # The vertical scroll can shorten the window; its width must
                # always accommodate every complete single-line caption.
                group.layout().invalidate()
                group.layout().activate()
                hint = group.minimumSizeHint()
                width = hint.width() + self._scroll.verticalScrollBar().sizeHint().width()
                if self._scroll.minimumWidth() != width:
                    self._scroll.setMinimumWidth(width)
                height = max(100, hint.height())
                if group.maximumHeight() != height:
                    group.setMaximumHeight(height)
                if self._scroll.maximumHeight() != height:
                    self._scroll.setMaximumHeight(height)
            layout.invalidate()
            layout.activate()
            minimum = layout.minimumSize()
            frame_exists = dialog.findChild(QFrame, 'HidroCAUMAXRationalActionFrame') is not None
            # The GEA bridge may arrive after Show. Fit its added rows once,
            # without subsequently resetting any user-selected window size.
            refit_gea = (finalize_initial and frame_exists and not self._gea_fitted and self._initial_applied
                         and not self._preserve_initial_size and self._initial_target is not None
                         and dialog.size() == self._initial_target.expandedTo(minimum))
            if not self._initial_applied or refit_gea:
                width = max(minimum.width(), round(self.original_size.width() * .70))
                natural_height = layout.sizeHint().height()
                if self._variables is not None:
                    # QScrollArea can retain its initial 100 px size hint.
                    # Open with the actual table height, shrinking it only
                    # when the available screen height requires scrolling.
                    natural_height = minimum.height() - self._scroll.minimumHeight() + height
                target = (self.original_size.expandedTo(minimum)
                          if self._preserve_initial_size else
                          QSize(width, max(minimum.height(), natural_height)))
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
                self._initial_target = QSize(dialog.size())
                self._initial_applied = True
            if finalize_initial and frame_exists:
                self._gea_fitted = True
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


def _set_native_window_flags(dialog, flags):
    """Update the frame without closing the existing dialog or losing its state."""
    if dialog.windowFlags() == flags:
        return
    visible, position, state = dialog.isVisible(), dialog.pos(), dialog.windowState()
    dialog.setWindowFlags(flags)
    dialog.move(position)
    dialog.setWindowState(state)
    if visible:
        dialog.show()


def make_native_dialog_resizable(dialog):
    """Use the native window frame, with the layout determining the minimum."""
    previous_size = dialog.size()
    layout = dialog.layout()
    # QDialog normally omits the native minimize button. Add it without
    # changing modality, ownership, the native controls or their connections.
    flags = dialog.windowFlags() | Qt.WindowMinimizeButtonHint | Qt.WindowSystemMenuHint | Qt.WindowCloseButtonHint
    if _is_rational_dialog(dialog):
        _set_native_window_flags(dialog, flags)
        keep_rational_dialog_native(dialog)
        return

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
    _set_native_window_flags(dialog, flags & ~fixed_flags)
    dialog.resize(previous_size)
    from .dialog_edge_resize import install_dialog_edge_resize
    install_dialog_edge_resize(dialog, margin=6, corners_only=False)


class NativeDialogResize(QObject):
    """Apply the same presentation to the four forms opened by CAUMAX itself."""

    def __init__(self, parent=None, *, iface=None):
        super().__init__(parent)
        self._iface = iface
        self._running = False
        self._windows = WeakSet()
        self._opening = WeakKeyDictionary()

    def _align(self, dialog):
        if (not self._running or sip.isdeleted(dialog) or dialog not in self._opening
                or not dialog.isVisible() or dialog.isMinimized() or dialog.isMaximized()):
            return
        timer, previous = self._opening[dialog]
        if previous is not None and dialog.pos() != previous:
            self._opening.pop(dialog, None)  # The user has moved this window.
            return
        try:
            _place_consultation(dialog, self._iface)
            self._opening[dialog] = (timer, dialog.pos())
        except (AttributeError, RuntimeError):
            self._opening.pop(dialog, None)

    def _finished(self):
        dialog = self.sender()
        self._windows.discard(dialog)
        self._opening.pop(dialog, None)
        dialog.finished.disconnect(self._finished)

    def _prepare(self, dialog):
        first = dialog not in self._windows
        self._windows.add(dialog)
        make_native_dialog_resizable(dialog)
        if first and self._iface is not None and any(
                cls.__name__ in ('RationalMethodDialog', 'MaxFlowDialog')
                for cls in type(dialog).__mro__):
            # The two bridges insert their footer rows after the native Show.
            # Respect subsequent moves, map picking and minimize/restore cycles.
            timer = QTimer(self)
            timer.setSingleShot(True)
            def settle():
                if self._opening.get(dialog, (None,))[0] is timer:
                    self._opening.pop(dialog)
                timer.deleteLater()
            timer.timeout.connect(settle)
            # The rational and SNCZI bridges poll every 400 and 250 ms.
            timer.start(700)
            self._opening[dialog] = (timer, None)
            QTimer.singleShot(0, lambda: self._align(dialog))
            dialog.finished.connect(self._finished)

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
            try:
                dialog.finished.disconnect(self._finished)
            except TypeError:
                pass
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
        self._opening.clear()

    def eventFilter(self, watched, event):
        if self._opening and event.type() == QEvent.Resize and watched in self._opening:
            QTimer.singleShot(0, lambda: self._align(watched))
        if event.type() == QEvent.Show:
            if _is_native_dialog(watched):
                self._prepare(watched)
            elif (isinstance(watched, QPushButton) and _is_native_dialog(watched.window())
                    and not _is_rational_dialog(watched.window())):
                _compact_button(watched)
        return False
