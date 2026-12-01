"""Shared immediate cleanup for the toolbar, GEA row and D8 window."""
from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QPushButton
from qgis.core import Qgis, QgsMessageLog


def clean_button(parent):
    button = QPushButton('Limpiar capas', parent)
    button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'clear_generated_layers.svg')))
    button.setStyleSheet('QPushButton { background-color: #FADBD8; border: 1px solid #CF8D89; '
        'border-radius: 3px; padding: 2px 4px; } QPushButton:hover { background-color: #F5B7B1; } '
        'QPushButton:disabled { background-color: #F3E8E7; color: #888888; }')
    button.setToolTip('Eliminar capas y resultados HidroCAUMAX de QGIS, disco, copias de seguridad y cachés '
                      'temporales sin confirmación. El borrado no se puede deshacer. Conserva los archivos oficiales de referencia y el P0 incluido.')
    return button


def confirm_cleanup(parent, iface=None):
    """Clean immediately; retain the shared entry point for existing callers."""
    from .generated_cleanup import deletion_plan, delete_generated
    plan = deletion_plan()
    if not (plan['layers'] or plan['files'] or plan.get('reference_groups') or plan.get('references_loading')):
        return 'No hay resultados ni referencias de HidroCAUMAX para limpiar.'
    canvas = None
    if iface is not None:
        getter = getattr(iface, 'mapCanvas', None)
        if callable(getter):
            canvas = getter()
    result = delete_generated(plan, canvas=canvas)
    message = (f"Se han retirado {result['layers']} capas y eliminado "
               f"{len(result['removed'])} archivos generados, incluidos los temporales y respaldos.")
    if result['failed']:
        message += f" No se han podido eliminar {len(result['failed'])} archivos."
        QgsMessageLog.logMessage('No se pudieron eliminar estos archivos:\n'
                                 + '\n'.join(result['failed']),
                                 'HidroCAUMAX', Qgis.Warning)
    return message
