"""Shared immediate cleanup for the toolbar, GEA row and D8 window."""
from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QPushButton


CLEAR_LAYERS_TOOLTIP = 'Retirar de QGIS los resultados y referencias de HidroCAUMAX. Conserva los archivos generados.'


def clean_button(parent):
    button = QPushButton('Limpiar capas', parent)
    button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'clear_generated_layers.svg')))
    button.setStyleSheet('QPushButton { background-color: #FADBD8; border: 1px solid #CF8D89; '
        'border-radius: 3px; padding: 2px 4px; } QPushButton:hover { background-color: #F5B7B1; } '
        'QPushButton:disabled { background-color: #F3E8E7; color: #888888; }')
    button.setToolTip(CLEAR_LAYERS_TOOLTIP)
    return button


def confirm_cleanup(parent, iface=None):
    """Unload layers immediately through the shared button entry point."""
    from .generated_cleanup import clear_loaded_layers

    getter = getattr(iface, 'mapCanvas', None)
    removed = clear_loaded_layers(canvas=getter() if callable(getter) else None)
    if not removed:
        return 'No hay capas de HidroCAUMAX cargadas en QGIS para retirar.'
    if removed == 1:
        return 'Se ha retirado 1 capa de QGIS. Los archivos generados se conservan.'
    return f'Se han retirado {removed} capas de QGIS. Los archivos generados se conservan.'
