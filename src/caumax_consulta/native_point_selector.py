"""Shared green map-picker treatment for CAUMAX's native dialogs."""

from pathlib import Path

from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QIcon


POINT_SELECTOR_STYLE = (
    'QPushButton { background-color: #148329; color: white; border: 1px solid #09691D;'
    ' border-radius: 3px; padding: 2px 6px; }'
    'QPushButton:hover { background-color: #107522; }'
    'QPushButton:pressed { background-color: #0B611B; }'
    'QPushButton:disabled { background-color: #DCE7DE; color: #788D7C; }'
)
POINT_SELECTOR_ICON = Path(__file__).parent / 'assets' / 'seleccionar_mapa_mira.svg'


def style_point_selector(button):
    """Apply the common green picker; return the original presentation."""
    previous = button.styleSheet(), button.icon(), button.iconSize()
    button.setStyleSheet(POINT_SELECTOR_STYLE)
    button.setIcon(QIcon(str(POINT_SELECTOR_ICON)))
    button.setIconSize(QSize(15, 15))
    return previous


def restore_point_selector(button, previous):
    if previous is None:
        return
    style, icon, icon_size = previous
    button.setStyleSheet(style)
    button.setIcon(icon)
    button.setIconSize(icon_size)
