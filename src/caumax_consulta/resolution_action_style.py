"""Shared appearance for basin-resolution actions and their native shortcuts."""

from pathlib import Path

from qgis.PyQt.QtCore import QSize
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QSizePolicy


D8_ACTION_TEXT = 'Generar capas D8'
D8_ACTION_ICON = 'mejorar_resolucion_mdt_modelo1.svg'
D8_RATIONAL_TOOLTIP = 'Abrir la generación de capas de resolución mejorada del Método Racional.'


def style_resolution_action(button, icon_name):
    """Use the same compact icon, font and colors at every entry point."""
    button.setStyleSheet('QPushButton { background-color: #D9F0FF; '
        'border: 1px solid #7EB4D0; border-radius: 3px; '
        'color: #17374B; padding: 2px 3px; min-height: 0px; }'
        'QPushButton:hover { background-color: #C7E8FF; }'
        'QPushButton:pressed { background-color: #B1DDF6; }'
        'QPushButton:disabled { background-color: #EEF6FB; '
        'color: #8A9EA8; border-color: #C6DAE5; }')
    button.setIcon(QIcon(str(Path(__file__).parent / 'assets' / icon_name)))
    button.setIconSize(QSize(15, 15))
    font = button.font()
    if font.pointSizeF() > 8.5:
        font.setPointSizeF(8.5)
        button.setFont(font)
    button.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
    button.ensurePolished()

