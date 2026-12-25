"""Shared immediate cleanup for the toolbar, GEA row and D8 window."""
from pathlib import Path

from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QMessageBox, QPushButton


CLEAR_LAYERS_TOOLTIP = 'Retirar de QGIS los resultados y referencias de HidroCAUMAX. Conserva los archivos generados.'
CLEAR_TOOLBAR_TOOLTIP = ('Conservar CAUMAX_CAPAS, HidroCAUMAX · Capas de referencia y el fondo de inicio. '
                         'Retirar las demás capas y confirmar el borrado de sus archivos en la carpeta de resultados.')


def clean_button(parent):
    button = QPushButton('Limpiar capas', parent)
    button.setIcon(QIcon(str(Path(__file__).parent/'assets'/'clear_generated_layers.svg')))
    button.setStyleSheet('QPushButton { background-color: #FADBD8; border: 1px solid #CF8D89; '
        'border-radius: 3px; padding: 2px 4px; } QPushButton:hover { background-color: #F5B7B1; } '
        'QPushButton:disabled { background-color: #F3E8E7; color: #888888; }')
    button.setToolTip(CLEAR_LAYERS_TOOLTIP)
    return button


def _choose_cleanup(parent, paths):
    question = QMessageBox(parent)
    question.setWindowTitle('HidroCAUMAX · Limpiar')
    question.setIcon(QMessageBox.Warning)
    question.setText('¿Retirar las capas de HidroCAUMAX y borrar también sus archivos de trabajo?')
    question.setInformativeText(
        'Animación Clark-ModClark y Umbral Po · {} archivos. El borrado no se puede deshacer. '
        'Se conservan los originales, el MDT, los archivos compartidos y las exportaciones. '
        'En Detalles puedes consultar las rutas.'.format(len(paths)))
    question.setDetailedText('\n'.join(sorted(map(str, paths))))
    delete = question.addButton('Retirar y borrar del disco', QMessageBox.DestructiveRole)
    unload = question.addButton('Solo retirar de QGIS', QMessageBox.AcceptRole)
    cancel = question.addButton('Cancelar', QMessageBox.RejectRole)
    question.setDefaultButton(unload)
    question.setEscapeButton(cancel)
    question.exec_()
    return {delete: True, unload: False}.get(question.clickedButton())


def confirm_cleanup(parent, iface=None, *, delete_group_files=False, before_clear=None, toolbar_plugin=None):
    """Only explicit toolbar use offers deletion. Opening a project never does."""
    from .generated_cleanup import clear_loaded_layers

    getter = getattr(iface, 'mapCanvas', None)
    canvas = getter() if callable(getter) else None
    if toolbar_plugin is not None and delete_group_files:
        from .toolbar_cleanup import clear_toolbar
        return clear_toolbar(toolbar_plugin, parent, canvas, before_clear)
    plan = None
    delete = False
    if delete_group_files:
        from qgis.core import QgsProject
        from .group_cleanup import GroupCleanup
        project = QgsProject.instance()
        plan = GroupCleanup(project)
        if plan.paths:
            # The modal message box runs its own event loop. Keep the reviewed
            # frame fixed until the user accepts or cancels the operation.
            playing = [store.timer for store in plan.frames if store.timer and store.timer.isActive()]
            for timer in playing:
                timer.stop()
            try:
                delete = _choose_cleanup(parent, plan.paths)
            finally:
                for timer in playing:
                    timer.start()
            if delete is None:
                return None
            if not delete:
                plan.preserve_frames()
        before = set(project.mapLayers())
    if before_clear:
        before_clear()
    if plan:
        clear_loaded_layers(project=project, canvas=canvas, group_plan=plan)
        removed = len(before - set(project.mapLayers()))
        if delete:
            count = plan.delete_files()
            return (f'Capas retiradas de QGIS: {removed}. Archivos borrados: {count}. '
                    f'Archivos conservados por protección o en uso: {len(plan.paths) - count}.')
    else:
        removed = clear_loaded_layers(canvas=canvas)
    if not removed:
        return 'No hay capas de HidroCAUMAX cargadas en QGIS para retirar.'
    if removed == 1:
        return 'Se ha retirado 1 capa de QGIS. Los archivos generados se conservan.'
    return f'Se han retirado {removed} capas de QGIS. Los archivos generados se conservan.'
