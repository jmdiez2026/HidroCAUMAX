"""Live shortcuts to the CAUMAX plugin's existing actions.

The source menus and calculations belong to CAUMAX. HidroCAUMAX supplies two
distinct toolbar labels and icons, and never creates new calculation actions.
"""
import unicodedata

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QMenu, QToolButton


def _normal(text):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', text.replace('&', '').casefold())
                           if not unicodedata.combining(c)).strip().rstrip('.…').split())


def _submenu(menu, title):
    if menu is None:
        return None
    choices = [action.menu() for action in menu.actions()
               if _normal(action.text()) == _normal(title) and action.menu() is not None]
    return choices[0] if len(choices) == 1 else None


class CaumaxMenuShortcut(QMenu):
    """Refresh shared QActions before each opening, including late plugin load."""
    def __init__(self, iface, title, source_title, icon, parent=None):
        super().__init__(title, parent)
        self.iface = iface
        self.source_title = source_title
        self.setIcon(icon)
        self.setToolTipsVisible(True)
        self._placeholder = None
        self.aboutToShow.connect(self.refresh)
        self.refresh()

    def _remove_entries(self):
        for action in self.actions():
            self.removeAction(action)
        if self._placeholder is not None:
            self._placeholder.deleteLater()
            self._placeholder = None

    def refresh(self):
        self._remove_entries()
        try:
            root = _submenu(self.iface.pluginMenu(), 'CAUMAX')
            source = _submenu(root, self.source_title)
            actions = source.actions() if source is not None else []
        except (AttributeError, RuntimeError, TypeError):
            actions = []
        if actions:
            # QAction can have multiple associated widgets. This does not
            # reparent the original action, duplicate its slot, change the
            # checked/enabled state, or affect CAUMAX's own menu.
            for action in actions:
                self.addAction(action)
        else:
            self._placeholder = self.addAction('Activa el complemento oficial CAUMAX para usar este menú.')
            self._placeholder.setEnabled(False)

    def dispose(self):
        self.aboutToShow.disconnect(self.refresh)
        self._remove_entries()


def install_toolbar_shortcut(toolbar, before, menu, name, tip):
    """Install a real immediate-popup button for a live CAUMAX menu."""
    action = menu.menuAction()
    action.setObjectName(name)
    action.setIconText(action.text())
    action.setToolTip(tip)
    action.setStatusTip(tip)
    toolbar.insertAction(before, action)
    button = toolbar.widgetForAction(action)
    # QToolButton uses the menu attached to its default QAction.
    button.setPopupMode(QToolButton.InstantPopup)
    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
    return action
