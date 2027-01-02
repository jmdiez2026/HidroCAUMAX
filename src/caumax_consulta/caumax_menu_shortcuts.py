"""Live shortcuts to the CAUMAX plugin's existing actions.

The source menus and calculations belong to CAUMAX. HidroCAUMAX supplies two
distinct toolbar labels and icons and can link to an existing delineation.
"""
import unicodedata

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPainter, QPalette
from qgis.PyQt.QtWidgets import QMenu, QStyle, QStyleOptionMenuItem, QToolButton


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
    def __init__(self, iface, title, source_title, icon, parent=None, *, basin_entry=None, highlight_basin=False):
        super().__init__(title, parent)
        self.iface = iface
        self.source_title = source_title
        self.setIcon(icon)
        self.setToolTipsVisible(True)
        self._placeholder = None
        self._basin_entry = basin_entry
        self._highlight_basin = highlight_basin
        self._highlighted_basin_action = None
        self._local_entries = []
        self.aboutToShow.connect(self.refresh)
        self.refresh()

    def _remove_entries(self):
        self._highlighted_basin_action = None
        for action in self.actions():
            self.removeAction(action)
        for action in self._local_entries:
            action.deleteLater()
        self._local_entries.clear()
        if self._placeholder is not None:
            self._placeholder.deleteLater()
            self._placeholder = None

    def refresh(self):
        self._remove_entries()
        entry = self._basin_entry() if self._basin_entry is not None else None
        if entry:
            title, tip, callback = entry
            action = self.addAction(self.icon(), title)
            action.setObjectName('HidroCAUMAXUseActiveBasin')
            action.setToolTip(tip)
            action.setEnabled(callback is not None)
            if callback is not None:
                action.triggered.connect(callback)
                if self._highlight_basin:
                    self._highlighted_basin_action = action
            self._local_entries.extend((action, self.addSeparator()))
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

    def paintEvent(self, event):
        super().paintEvent(event)
        action = self._highlighted_basin_action
        if action is None:
            return
        rect = self.actionGeometry(action)
        if not event.region().intersects(rect):
            return

        # Repaint this row with a green background using the native menu's
        # icon and text layout. The item keeps normal QAction navigation.
        option = QStyleOptionMenuItem()
        self.initStyleOption(option, action)
        option.rect = rect
        selected = self.activeAction() is action
        option.state &= ~QStyle.State_Selected
        background = QColor('#CEE8C4' if selected else '#E4F3DD')
        ink = QColor('#183628')
        for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
            option.palette.setColor(role, ink)
        for role in (QPalette.Button, QPalette.Window, QPalette.Base):
            option.palette.setColor(role, background)
        painter = QPainter(self)
        painter.setClipRect(rect)
        painter.fillRect(rect, background)
        self.style().drawControl(QStyle.CE_MenuItem, option, painter, self)

    def dispose(self):
        self.aboutToShow.disconnect(self.refresh)
        self._basin_entry = None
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
