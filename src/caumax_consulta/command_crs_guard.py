"""Check the working CRS at the entry points of the two QGIS plugins."""

from weakref import WeakSet

from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt
from qgis.PyQt.QtWidgets import (QAbstractButton, QAction, QApplication, QComboBox,
                                 QMenu, QPushButton, QToolBar, QToolButton, QWidget)

from .command_crs import ensure_project_crs


_NATIVE_ACTIONS = {
    'action': 'mostrar_popup',
    'actionLoadProject': 'loadProject',
    'actionMaxFlow': 'maxFlow',
    'actionQuantiles': 'quantiles',
    'actionRational': 'rational',
    'actionLayers': 'configureLayers',
    'actionHelpManual': 'showHelpManual',
    'actionHelpTechDoc': 'showTechDoc',
    'actionHelpAbout': 'showAbout',
}
_POINTER = (QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick)
_ACTIVATION_KEYS = (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_Select)
_TOOL_PROPERTY = 'HidroCAUMAXCommandTool'


def _plugin_object(obj):
    return any(cls.__module__.partition('.')[0] in ('caumax', 'caumax_consulta')
               for cls in type(obj).__mro__)


def _in_plugin_widget(widget):
    while widget is not None:
        if _plugin_object(widget):
            return True
        widget = widget.parentWidget()
    return False


class CommandCrsGuard(QObject):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self._app = None
        self._actions = []
        self._native_slots = []
        self._native_actions = set()
        self._native_buttons = set()
        self._native_signature = None
        self._dialog_buttons = WeakSet()

    def _ensure(self, *_):
        return ensure_project_crs(self.iface)

    def _checked(self, callback, *, check_after=False):
        def guarded(*_):
            if self._ensure():
                result = callback()
                if check_after:
                    self._ensure()
                return result
        return guarded

    def bind(self, signal, callback):
        """Guard a HidroCAUMAX menu action before calling its command."""
        guarded = self._checked(callback)
        signal.connect(guarded)
        self._actions.append((signal, guarded))

    def start(self):
        if self._app is not None:
            return
        self._app = QApplication.instance()
        if self._app is not None:
            self._app.installEventFilter(self)
        self._refresh_native()

    def stop(self):
        if self._app is not None:
            self._app.removeEventFilter(self)
            self._app = None
        for button in self._dialog_buttons:
            try:
                button.pressed.disconnect(self._ensure)
            except (RuntimeError, TypeError):
                pass
        self._dialog_buttons.clear()
        for signal, guarded in self._actions:
            try:
                signal.disconnect(guarded)
            except (RuntimeError, TypeError):
                pass
        self._actions.clear()
        self._restore_native()

    def _restore_native(self):
        for owner, guarded, original in self._native_slots:
            # QGIS may unload CAUMAX first. A bound signal from a deleted
            # toolbar widget can crash Qt on disconnect instead of raising.
            if sip.isdeleted(owner):
                continue
            try:
                signal = owner.triggered if isinstance(owner, QAction) else owner.clicked
                signal.disconnect(guarded)
                if original is not None:
                    signal.connect(original)
            except (RuntimeError, TypeError):
                pass  # The official plugin may already have unloaded the widget.
        self._native_slots.clear()
        self._native_actions.clear()
        self._native_buttons.clear()
        self._native_signature = None

    def _is_native_refresh_widget(self, widget):
        """Only refresh CAUMAX bindings for its own toolbar or main menus.

        The application-wide event filter also sees toolbars created by
        transient CAUMAX dialogs while the official plugin is unloading.
        Refreshing then can try to disconnect signals from widgets already
        being destroyed, which may crash Qt instead of raising RuntimeError.
        """
        if isinstance(widget, QToolBar):
            try:
                from qgis.utils import plugins

                native = plugins.get('caumax')
                return widget is not None and widget is getattr(native, 'toolbar', None)
            except (AttributeError, RuntimeError):
                return False
        if isinstance(widget, QMenu):
            try:
                from qgis.utils import plugins

                native = plugins.get('caumax')
                actions = tuple(getattr(native, name, None) for name in _NATIVE_ACTIONS)
                visibility = tuple(getattr(native, 'actionToggleLayer', {}).values())
                native_actions = {action for action in (*actions, *visibility)
                                  if isinstance(action, QAction)}
                pending = [widget]
                seen = set()
                while pending:
                    menu = pending.pop()
                    if menu in seen:
                        continue
                    seen.add(menu)
                    for action in menu.actions():
                        if action in native_actions:
                            return True
                        child = action.menu()
                        if isinstance(child, QMenu):
                            pending.append(child)
                return False
            except (AttributeError, RuntimeError):
                return False
        return False

    def _wrap_native(self, owner, original, *, check_after=False):
        guarded = self._checked(original, check_after=check_after)
        try:
            signal = owner.triggered if isinstance(owner, QAction) else owner.clicked
            signal.disconnect(original)
        except (RuntimeError, TypeError):
            return  # Keep unknown or already replaced CAUMAX slots intact.
        try:
            signal.connect(guarded)
        except (RuntimeError, TypeError):
            signal.connect(original)
            return
        self._native_slots.append((owner, guarded, original))

    def _refresh_native(self):
        from qgis.utils import plugins

        native = plugins.get('caumax')
        actions = tuple(getattr(native, name, None) for name in _NATIVE_ACTIONS)
        visibility = tuple(getattr(native, 'actionToggleLayer', {}).values())
        toolbar = getattr(native, 'toolbar', None)
        try:
            buttons = toolbar.findChildren(QPushButton) if isinstance(toolbar, QToolBar) else []
        except RuntimeError:
            return  # The toolbar is being destroyed during a CAUMAX reload.
        signature = (native, actions, visibility, tuple(buttons))
        if signature == self._native_signature:
            return
        self._restore_native()
        self._native_signature = signature
        self._native_actions.update(action for action in (*actions, *visibility)
                                    if isinstance(action, QAction))
        self._native_buttons.update(buttons)
        for action, name in zip(actions, _NATIVE_ACTIONS.values()):
            callback = getattr(native, name, None)
            if isinstance(action, QAction) and callable(callback):
                # QGIS may adopt the CRS of the first layer added to an empty project.
                self._wrap_native(action, callback, check_after=name == 'loadProject')
        popup = getattr(native, 'mostrar_popup', None)
        if callable(popup):
            for button in buttons:
                self._wrap_native(button, popup)
        # The six return-period actions use partials that CAUMAX does not keep.
        # Their slots only set visibility. The toolbar checks before the click;
        # this connection also covers programmatic QAction.trigger().
        for action in visibility:
            if isinstance(action, QAction):
                try:
                    signal = action.triggered
                    signal.connect(self._ensure)
                except (RuntimeError, TypeError):
                    continue
                self._native_slots.append((action, self._ensure, None))

    def _on_canvas(self, widget):
        canvas = self.iface.mapCanvas() if hasattr(self.iface, 'mapCanvas') else None
        if canvas is None or not hasattr(canvas, 'viewport'):
            return False
        if widget not in (canvas, canvas.viewport()):
            return False
        tool = canvas.mapTool()
        return isinstance(tool, QObject) and (_plugin_object(tool) or tool.property(_TOOL_PROPERTY))

    def eventFilter(self, watched, event):
        kind = event.type()
        if (kind in (QEvent.Show, QEvent.ActionAdded)
                and self._is_native_refresh_widget(watched)):
            self._refresh_native()  # CAUMAX may have been enabled after HidroCAUMAX.
        if kind == QEvent.Show:
            if (isinstance(watched, QAbstractButton) and watched not in self._dialog_buttons
                    and _in_plugin_widget(watched)):
                watched.pressed.connect(self._ensure)  # Covers a dialog's button.click().
                self._dialog_buttons.add(watched)
            return False
        if kind not in (*_POINTER, QEvent.KeyPress, QEvent.Shortcut, QEvent.Wheel):
            return False
        if isinstance(watched, QAction):
            if kind == QEvent.Shortcut:
                self._refresh_native()
                return watched in self._native_actions and not self._ensure()
            return False
        if not isinstance(watched, QWidget):
            return False
        if kind == QEvent.KeyPress and event.key() not in _ACTIVATION_KEYS:
            return False
        if kind == QEvent.Wheel and not isinstance(watched, QComboBox):
            return False
        if (isinstance(watched, (QMenu, QToolButton, QPushButton))
                and isinstance(watched.parentWidget(), QToolBar)
                and self._is_native_refresh_widget(watched.parentWidget())):
            self._refresh_native()
        if isinstance(watched, QMenu):
            action = watched.actionAt(event.pos()) if kind in _POINTER else watched.activeAction()
            if action in self._native_actions and action.isEnabled():
                return not self._ensure()
        if (isinstance(watched, QToolButton)
                and watched.defaultAction() in self._native_actions and watched.isEnabled()):
            return not self._ensure()
        if watched in self._native_buttons and watched.isEnabled():
            return not self._ensure()
        if _in_plugin_widget(watched) or (kind in _POINTER and self._on_canvas(watched)):
            return not self._ensure()
        return False
