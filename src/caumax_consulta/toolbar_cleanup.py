"""Destructive layer-tree reset only for an explicit click on the main Limpiar command."""
from qgis.core import QgsLayerTreeLayer, QgsProject
from qgis.PyQt.QtWidgets import QMessageBox

from .base_layers import protected_nodes, arrange_base_layers, ensure_base_layers
from .cleanup_layer_files import plan_layer_files, remove_layer_files
from .delineation_cleanup import clear_delineations
from .generated_cleanup import (_cancel_plugin_tasks, _clear_native_rational_overlays,
                                _protected_sources, refresh_canvas)
from .storage_layout import results_root


def _protected_ids(project):
    protected=set()
    for entry in protected_nodes(project):
        nodes=[entry] if isinstance(entry,QgsLayerTreeLayer) else entry.findLayers()
        protected.update(layer.layerId() for layer in nodes)
    return protected


def _tree_selection(project):
    tree=project.layerTreeRoot()
    remove={node.layerId() for node in tree.findLayers()} - _protected_ids(project)
    layers=project.mapLayers()
    # Sources in the registry but outside the layer tree are never disposable.
    return ([v for k,v in layers.items() if k in remove],
            [v for k,v in layers.items() if k not in remove])


def _identity(layers):
    return {(layer.id(),layer.source(),layer.isEditable() and layer.isModified()) for layer in layers}


def _confirm(parent, layers, files, root):
    question=QMessageBox(parent)
    question.setWindowTitle('HidroCAUMAX · Limpiar')
    question.setIcon(QMessageBox.Warning)
    question.setText(f'¿Retirar {len(layers)} capas de QGIS y borrar {len(files)} archivos del disco?')
    modified=[layer.name() for layer in layers if layer.isEditable() and layer.isModified()]
    description=('Se conservan CAUMAX_CAPAS, HidroCAUMAX · Capas de referencia y el fondo de inicio. '
                 'Las demás capas se retirarán del árbol, incluidas las que añadiste manualmente. '
                 f'Solo se borrarán los archivos vinculados que se indican en Detalles, dentro de {root}. '
                 'Se perderán las capas temporales y los cambios sin guardar. Esta acción no se puede deshacer.')
    if modified:
        description+=f' Hay {len(modified)} capas con ediciones pendientes.'
    question.setInformativeText(description)
    sections=[]
    if modified:
        sections.append('Ediciones pendientes\n'+'\n'.join(sorted(modified)))
    sections.append('Capas que se retirarán\n'+'\n'.join(sorted(layer.name() for layer in layers)))
    if files:
        sections.append('Archivos que se borrarán\n'+'\n'.join(sorted(map(str,files))))
    question.setDetailedText('\n\n'.join(sections))
    accept=question.addButton('Limpiar y borrar' if files else 'Limpiar',QMessageBox.DestructiveRole)
    cancel=question.addButton('Cancelar',QMessageBox.RejectRole)
    question.setEscapeButton(cancel)
    question.setDefaultButton(cancel)
    question.exec_()
    return question.clickedButton() is accept


def clear_toolbar(plugin, parent, canvas, before_clear):
    project=QgsProject.instance()
    tree=project.layerTreeRoot()
    root=results_root()
    removed,kept=_tree_selection(project)
    identity=_identity(removed),_identity(kept)
    # A running animation could replace the raster being reviewed in the modal dialog.
    from .group_cleanup import GroupCleanup
    groups=GroupCleanup(project)
    playing=[store.timer for store in groups.frames if store.timer and store.timer.isActive()]
    for timer in playing:
        timer.stop()
    accepted=False
    try:
        paths=plan_layer_files(removed,kept,root,protected_paths=_protected_sources(project))
        if removed and not _confirm(parent,removed,paths,root):
            return None
        current,remaining=_tree_selection(project)
        if identity!=(_identity(current),_identity(remaining)):
            return 'Las capas cambiaron durante la confirmación. Vuelve a pulsar Limpiar.'
        accepted=True
    finally:
        if not accepted:
            for timer in playing:
                try:
                    timer.start()
                except RuntimeError:
                    pass

    ids={layer.id() for layer in removed}
    # Release provider references before attempting to delete files on Windows.
    del removed,kept,current,remaining
    arrange_base_layers(project)
    if before_clear:
        # Clark normally removes its own layers on close. A user may have moved
        # an animation layer into a retained group since starting playback.
        panel = getattr(getattr(plugin, '_clark_dialog', None), 'animation', None)
        if panel is not None:
            for field in ('_raster_id', '_point_id'):
                if getattr(panel, field, None) not in ids:
                    setattr(panel, field, None)
        before_clear()
    _cancel_plugin_tasks(preserve_references=True)
    clear_delineations(close_dialogs=True,project=project,preserve_generated_files=True,remove_layers=False)
    _clear_native_rational_overlays()
    if ids:
        project.removeMapLayers(list(ids.intersection(project.mapLayers())))
    bases=protected_nodes(project)
    base_ids=_protected_ids(project)
    for child in list(tree.children()):
        if child in bases:
            continue
        # Never discard layers registered after the confirmation.
        nodes=[child] if isinstance(child,QgsLayerTreeLayer) else child.findLayers()
        if all(node.layer() is None or node.layerId() in base_ids for node in nodes):
            tree.removeChildNode(child)
    if canvas is not None:
        refresh_canvas(canvas)
    if ids.intersection(project.mapLayers()) or _identity(project.mapLayers().values()) - identity[1]:
        return 'El árbol ha cambiado. Por seguridad, se ha omitido el borrado en disco.'
    failed=remove_layer_files(paths,root)
    ensure_base_layers(plugin,warn=False)
    if not ids:
        return 'No hay capas adicionales que retirar.'
    message=f'Capas retiradas de QGIS: {len(ids)}. Archivos borrados: {len(paths)-len(failed)}.'
    if failed:
        message+=f' Archivos en uso o protegidos que se conservaron: {len(failed)}.'
    return message
